"""Zero-dependency synthesized cyberdeck audio cues for DARKMESH."""

from __future__ import annotations

import math
import shutil
import struct
import subprocess
import threading
import time
import wave
from pathlib import Path


SFX_CACHE_DIR = Path.home() / ".cache" / "darkmesh" / "sfx"
SAMPLE_RATE = 22050


def _synth_segments(segments: list[tuple[float, float, float, float]], gain: float = 0.28) -> bytes:
    """Synthesize smooth sci-fi tones: list of (f_start_hz, f_end_hz, duration_s, pause_after_s)."""
    samples: list[int] = []
    for f0, f1, dur, pause in segments:
        n = max(1, int(SAMPLE_RATE * dur))
        phase = 0.0
        for i in range(n):
            t = i / float(n)
            freq = f0 + (f1 - f0) * t
            phase += 2.0 * math.pi * freq / SAMPLE_RATE
            # Smooth attack & exponential decay envelope (no harsh clicks)
            attack = min(1.0, i / max(1.0, SAMPLE_RATE * 0.008))
            decay = math.exp(-3.4 * t)
            env = attack * decay
            # Pure fundamental + subtle 2nd harmonic for crisp cyberdeck chime
            val = (0.82 * math.sin(phase) + 0.18 * math.sin(2.0 * phase)) * env * gain
            samples.append(max(-32767, min(32767, int(val * 32767))))
        if pause > 0:
            samples.extend([0] * int(SAMPLE_RATE * pause))
    return struct.pack(f"<{len(samples)}h", *samples)


def _write_wav(path: Path, pcm: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)


SOUND_SPECS: dict[str, list[tuple[float, float, float, float]]] = {
    # Crisp rising RF transmit chirp
    "tx": [(760.0, 1280.0, 0.075, 0.0)],
    # Sleek two-note cyan message chime
    "rx_msg": [(987.77, 987.77, 0.065, 0.015), (1479.98, 1520.0, 0.095, 0.0)],
    # Distinct triple-note direct message ping
    "rx_dm": [(1174.66, 1174.66, 0.055, 0.015), (1567.98, 1567.98, 0.055, 0.015), (2093.0, 2120.0, 0.11, 0.0)],
    # Subtle low sonar blip for new mesh node
    "node_new": [(480.0, 620.0, 0.095, 0.0)],
    # Tiny crisp ACK tick
    "ack": [(1760.0, 1980.0, 0.045, 0.0)],
    # Urgent crimson watchword / SOS alert
    "alert": [
        (1040.0, 880.0, 0.085, 0.025),
        (1040.0, 880.0, 0.085, 0.025),
        (1320.0, 980.0, 0.14, 0.0),
    ],
    # Soft radar/GPS lock chime
    "lock": [(660.0, 880.0, 0.07, 0.015), (1320.0, 1320.0, 0.10, 0.0)],
}

COOLDOWNS: dict[str, float] = {
    "node_new": 4.0,
    "rx_msg": 0.4,
    "rx_dm": 0.3,
    "tx": 0.15,
    "ack": 0.25,
    "alert": 1.0,
    "lock": 2.0,
}


class CyberSoundFX:
    """Non-blocking synthesized sound effects player with mute and anti-spam cooldowns."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = bool(enabled)
        self._player = self._detect_player()
        self._files: dict[str, Path] = {}
        self._last_played: dict[str, float] = {}
        self._lock = threading.Lock()
        self._ensure_wavs()

    @staticmethod
    def _detect_player() -> list[str] | None:
        for cmd in (["pw-play"], ["paplay"], ["aplay", "-q"]):
            if shutil.which(cmd[0]):
                return cmd
        return None

    def _ensure_wavs(self) -> None:
        try:
            SFX_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            for name, spec in SOUND_SPECS.items():
                p = SFX_CACHE_DIR / f"{name}_v1.wav"
                if not p.exists():
                    gain = 0.34 if name == "alert" else (0.18 if name == "node_new" else 0.26)
                    _write_wav(p, _synth_segments(spec, gain=gain))
                self._files[name] = p
        except Exception:
            pass

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)

    def play(self, name: str, force: bool = False) -> None:
        if not self.enabled or not self._player:
            return
        wav = self._files.get(name)
        if not wav or not wav.exists():
            return
        now = time.time()
        with self._lock:
            cd = COOLDOWNS.get(name, 0.2)
            if not force and (now - self._last_played.get(name, 0.0) < cd):
                return
            self._last_played[name] = now

        cmd = self._player + [str(wav)]

        def _run() -> None:
            try:
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()
