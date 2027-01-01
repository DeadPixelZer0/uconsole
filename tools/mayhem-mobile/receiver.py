import ctypes as ct
import queue
import select
import subprocess
import threading
from pathlib import Path

import numpy as np
import sounddevice as sd
from scipy import signal

lib = ct.CDLL(str(Path(__file__).with_name("channel.so")))
lib.channel.argtypes = [ct.c_char_p, ct.c_int, ct.c_void_p]
lib.channel.restype = None
N = 48000


class DSP:
    def __init__(self, mode):
        self.mode = mode
        self.tail = bytes(200)
        self.last = 1
        self.filters = {}
        self.level = 0.12

    def filt(self, key, x, cut, fs, kind="lowpass", order=6):
        if key not in self.filters:
            b = signal.butter(order, cut, fs=fs, btype=kind, output="sos").astype("f")
            self.filters[key] = (b, np.zeros((len(b), 2), x.dtype))
        b, z = self.filters[key]
        y, z = signal.sosfilt(b, x, zi=z)
        self.filters[key] = (b, z)
        return y

    def demod(self, data):
        if len(data) != 2 * N:
            raise ValueError("Expected one complete I/Q block")
        x = np.empty(N // 10, "complex64")
        lib.channel(self.tail + data, N, x.ctypes.data)
        self.tail = data[-200:]
        m = self.mode
        if m != "WFM":
            x = self.filt("dec", x, 13500, 240000, order=8)[::5]
            if m in ["USB", "LSB"]:
                ph = np.exp(
                    (1j if m == "LSB" else -1j)
                    * 2
                    * np.pi
                    * 1600
                    * np.arange(len(x))
                    / 48000
                ).astype("complex64")
                x = self.filt("ssb", x * ph, 1350, 48000) * ph.conj()
            else:
                x = self.filt("chan", x, 6500 if m == "NFM" else 4800, 48000)
        power = 10 * np.log10(np.mean(abs(x) ** 2) + 1e-14)
        if m.endswith("FM"):
            y = np.angle(x * np.conj(np.r_[np.complex64(self.last), x[:-1]]))
            self.last = x[-1]
            if m == "WFM":
                y = self.filt("dec", y, 15000, 240000, order=8)[::5]
                y = self.filt("de", y, 2400, 48000, order=1)
            else:
                y = self.filt("voice", y, 3200, 48000)
        else:
            y = abs(x) if m == "AM" else x.real
        y = self.filt("dc", y, 65, 48000, "highpass", 2)
        self.level = max(0.0001, self.level * 0.973, float(np.std(y)))
        return np.clip(y * (0.18 / self.level), -1, 1), power


class Radio(threading.Thread):
    def __init__(self, config):
        super().__init__(daemon=True)
        self.config = config
        self.stop = threading.Event()
        self.messages = queue.SimpleQueue()
        self.volume = 0
        self.sql = -100
        self.error = ""
        self.audioerror = ""
        self.audio = None
        self.blocks = 0
        self.underruns = 0
        self.peak = 0.0
        self.fifo = queue.Queue(18)
        self.primed = False

    def output(self, out, frames, stamp, status):
        if status.output_underflow:
            self.underruns += 1
        if not self.primed and self.fifo.qsize() < 10:
            out.fill(0)
            return
        self.primed = True
        try:
            out[:, 0] = self.fifo.get_nowait()
        except queue.Empty:
            out.fill(0)
            self.primed = False
            self.underruns += 1

    def run(self):
        try:
            for attempt in range(3):
                try:
                    self.receive()
                    break
                except RuntimeError:
                    if attempt == 2:
                        raise
                    if self.stop.wait(0.45):
                        break
        except queue.Full:
            self.error = "Audio output stalled"
        except Exception as e:
            self.error = str(e) or "Receiver stopped"
        finally:
            if self.audio:
                self.audio.close()

    def receive(self):
        f, m, l, g = self.config
        cmd = [
            "hackrf_transfer",
            "-r",
            "-",
            "-s",
            "2400000",
            "-f",
            str(f + 300000),
            "-l",
            str(l),
            "-g",
            str(g),
            "-b",
            "2500000",
        ]
        dsp = DSP(m)
        win = np.hanning(2048).astype("f")
        log = Path.home() / ".cache/mayhem-mobile-rx.log"
        log.parent.mkdir(exist_ok=True, parents=True)
        with (
            log.open("w") as err,
            subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err) as proc,
        ):
            try:
                n = 0
                while not self.stop.is_set():
                    if not select.select([proc.stdout], [], [], 1.5)[0]:
                        raise RuntimeError("USB read timed out")
                    data = proc.stdout.read(2 * N)
                    if len(data) != 2 * N:
                        raise RuntimeError(
                            "USB stream stopped. Check HackRF mode, cable and other SDR apps."
                        )
                    y, power = dsp.demod(data)
                    if power < self.sql:
                        y *= 0
                    if self.volume and not self.audio and not self.audioerror:
                        try:
                            self.audio = sd.OutputStream(
                                samplerate=48000,
                                channels=1,
                                dtype="float32",
                                latency=0.085,
                                blocksize=960,
                                callback=self.output,
                            )
                            self.audio.start()
                        except Exception as e:
                            self.audioerror = str(e)
                            self.audio = None
                    self.blocks += 1
                    if self.audio:
                        chunk = (y * (self.volume / 100)).astype("f")
                        self.peak = max(self.peak, float(np.max(abs(chunk))))
                        self.fifo.put(chunk, timeout=0.3)
                    n += 1
                    if n % 5 == 0:
                        x = (
                            np.frombuffer(data, "i1", 16384)
                            .astype("f")
                            .view("complex64")
                            .reshape(-1, 2048)
                        )
                        x -= x.mean(axis=1, keepdims=True)
                        z = np.fft.fft(x * win, axis=1) / (128 * win.sum())
                        db = 10 * np.log10(
                            np.fft.fftshift(np.mean(abs(z) ** 2, axis=0)) + 1e-13
                        )
                        if self.messages.qsize() >= 3:
                            try:
                                self.messages.get_nowait()
                            except queue.Empty:
                                pass
                        self.messages.put((db, power))
            finally:
                proc.terminate()
                try:
                    proc.wait(1)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
