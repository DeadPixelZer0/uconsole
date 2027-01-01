"""Minimal NMEA-0183 parser and live GPS reader (no gpsd required)."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import serial

SENTENCE_RE = re.compile(r"^\$(GP|GN|GA|GL|GB|GQ)[A-Z0-9]{3},")


def _coord(value: str, ref: str) -> float | None:
    if not value or len(value) < 4:
        return None
    try:
        deg = float(value[:2]) if "." in value and value.find(".") == 4 else float(value[:3])
        minutes_index = 2 if "." in value and value.find(".") == 4 else 3
        minutes = float(value[minutes_index:])
        result = deg + minutes / 60.0
        if ref in ("S", "W"):
            result = -result
        return result
    except ValueError:
        return None


@dataclass
class GpsState:
    latitude: float | None = None
    longitude: float | None = None
    altitude: float | None = None       # metres
    speed_kmh: float | None = None
    course: float | None = None
    satellites: int = 0
    fix_quality: int = 0                # GGA 0=none, 1=GPS, 2=DGPS
    fix_status: str = "V"               # RMC V=invalid, A=active
    hdop: float | None = None
    utc_time: str = ""
    utc_date: str = ""
    sentences: int = 0
    last_sentence: str = ""
    last_update: float = field(default_factory=time.time)

    @property
    def has_fix(self) -> bool:
        return (
            self.fix_status == "A"
            and self.fix_quality > 0
            and self.latitude is not None
            and self.longitude is not None
        )

    @property
    def age(self) -> float:
        return time.time() - self.last_update


def parse_sentence(sentence: str, state: GpsState) -> bool:
    """Update GpsState from one NMEA sentence. Returns True if the sentence is valid."""
    sentence = sentence.strip()
    if not SENTENCE_RE.match(sentence):
        return False
    body = sentence[1:].split("*")[0]
    parts = body.split(",")
    talker = parts[0]
    kind = talker[-3:]
    fields = parts[1:]
    state.sentences += 1
    state.last_sentence = sentence
    state.last_update = time.time()

    if kind == "GGA" and len(fields) >= 9:
        try:
            state.utc_time = fields[0]
            lat = _coord(fields[1], fields[2])
            lon = _coord(fields[3], fields[4])
            if lat is not None and lon is not None:
                state.latitude, state.longitude = lat, lon
            state.fix_quality = int(fields[5] or 0)
            state.satellites = int(fields[6] or 0)
            state.hdop = float(fields[7]) if fields[7] else None
            state.altitude = float(fields[8]) if fields[8] else None
        except ValueError:
            return False
    elif kind == "RMC" and len(fields) >= 8:
        state.fix_status = fields[1] or "V"
        lat = _coord(fields[2], fields[3])
        lon = _coord(fields[4], fields[5])
        if lat is not None and lon is not None and state.fix_status == "A":
            state.latitude, state.longitude = lat, lon
        try:
            knots = float(fields[6]) if fields[6] else 0.0
            state.speed_kmh = knots * 1.852
            state.course = float(fields[7]) if fields[7] else None
        except ValueError:
            pass
        state.utc_date = fields[8] if len(fields) > 8 else ""
    elif kind == "GSV" and len(fields) >= 3:
        # Satellites in view: total is field 2 of the first GSV message; use GGA count primarily.
        try:
            in_view = int(fields[2] or 0)
            if in_view:
                state.satellites = max(state.satellites, in_view) if not state.has_fix else state.satellites
        except ValueError:
            pass
    return True


class GpsReader:
    """Background thread reading NMEA from a serial device."""

    def __init__(
        self,
        device: str,
        baud: int = 9600,
        state: GpsState | None = None,
        on_sentence: Callable[[str], None] | None = None,
    ) -> None:
        self.device = device
        self.baud = baud
        self.state = state or GpsState()
        self.on_sentence = on_sentence
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: str = ""

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gps-reader", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _run(self) -> None:
        try:
            with serial.Serial(self.device, self.baud, timeout=1) as port:
                while not self._stop.is_set():
                    try:
                        raw = port.readline().decode("ascii", errors="ignore").strip()
                    except serial.SerialException as exc:
                        self.error = str(exc)
                        break
                    if raw and parse_sentence(raw, self.state) and self.on_sentence:
                        self.on_sentence(raw)
        except (OSError, serial.SerialException) as exc:
            self.error = str(exc)
