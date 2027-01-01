"""Loopback server for the local UI and receive-only audio bridge."""

import json
import os
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"
import numpy as np

from receiver import Radio
from gps import area, fix

HOST = "127.0.0.1:18764"
ROOT = Path(__file__).resolve().parent / "www"
lock = threading.Lock()
radio = None
last = 0
retry = 0
axis = np.arange(2048) * 2400000 / 2048 - 900000
screen = np.linspace(-900000, 900000, 768, endpoint=False)


def halt():
    global radio
    if radio:
        radio.stop.set()
        radio.join(2)
        if radio.is_alive():
            raise RuntimeError("Waiting for receiver shutdown")
        radio = None


def watchdog():
    while True:
        time.sleep(1)
        with lock:
            if time.monotonic() - last > 9:
                try:
                    halt()
                except RuntimeError:
                    continue


def validate(d):
    if not isinstance(d, dict):
        raise ValueError
    values = d.get("config")
    if not isinstance(values, list) or len(values) != 5:
        raise ValueError
    f, m, l, g, v = values
    sql = d.get("sql", 0)
    if any(type(n) != int for n in (f, l, g, v, sql)):
        raise ValueError
    if not (
        1000000 <= f <= 5999700000
        and m in ["WFM", "NFM", "AM", "USB", "LSB"]
        and l in range(0, 41, 8)
        and g in range(0, 63, 2)
        and 0 <= v <= 100
        and 0 <= sql <= 100
    ):
        raise ValueError
    return (f, m, l, g), v, sql


def handle(d):
    global last, radio, retry
    if isinstance(d, dict) and d.get("stop") is True:
        halt()
        return {}
    config, volume, sql = validate(d)
    last = time.monotonic()
    if not radio or radio.config != config or (not radio.is_alive() and last >= retry):
        halt()
        radio = Radio(config)
        radio.volume = volume
        radio.sql = 0 if sql else -100
        radio.start()
        retry = last + 6
    radio.volume = volume
    ans = dict(
        error=radio.error or radio.audioerror,
        blocks=radio.blocks,
        dry=radio.underruns,
        peak=round(radio.peak, 3),
    )
    while not radio.messages.empty():
        db, p = radio.messages.get()
        bins = np.interp(screen, axis, db)
        span = 43 if config[1] == "WFM" else 3
        sn = max(
            0, round(float(np.max(bins[384 - span : 385 + span]) - np.median(bins)))
        )
        radio.sql = 0 if sn < sql else -100
        ans.update(db=bins.astype(int).tolist(), sn=sn, power=round(float(p), 1))
    return ans


class Handler(SimpleHTTPRequestHandler):
    def do_POST(self):
        if (
            self.path != "/native"
            or self.headers.get("Origin") != "http://" + HOST
            or self.headers.get("Host") != HOST
        ):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size < 256:
                raise ValueError
            self.connection.settimeout(3)
            d = json.loads(self.rfile.read(size))
            if d == {"gps": True}:
                res = json.dumps(fix()).encode()
            elif d == {"area": True}:
                res = json.dumps(area()).encode()
            else:
                with lock:
                    res = json.dumps(handle(d)).encode()
        except (ValueError, TimeoutError):
            return self.send_error(400)
        except RuntimeError as error:
            res = json.dumps(dict(error=str(error))).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(res)))
        self.end_headers()
        self.wfile.write(res)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    os.chdir(ROOT)
    threading.Thread(target=watchdog, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", 18764), Handler).serve_forever()
