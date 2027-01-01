"""Normalize Kismet device records, persist captures to SQLite, export WiGLE 1.6 CSV."""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .config import Config

DB_PATH = Path.home() / ".config" / "wardrive" / "captures.db"

WIGLE_HEADER = (
    "WigleWifi-1.6,appRelease=1.0,model={model},release=wardrive,"
    "device={device},display=uConsole,board=CM4,brand=ClockworkPi,"
    "status=ACTIVE,gpsLatitude={lat},gpsLongitude={lon}"
)
WIGLE_COLUMNS = [
    "MAC", "SSID", "AuthMode", "FirstSeen", "Channel",
    "Frequency", "RSSI", "CurrentLatitude", "CurrentLongitude",
    "AltitudeMeters", "AccuracyMeters", "Type",
]


@dataclass
class Device:
    mac: str
    name: str = ""
    kind: str = ""            # Wi-Fi AP, Wi-Fi Client, BTLE, Bluetooth ...
    auth: str = ""
    channel: str = ""
    frequency: int = 0        # MHz
    signal: int | None = None
    manuf: str = ""
    first_time: float = 0.0
    last_time: float = 0.0
    packets: int = 0
    lat: float | None = None
    lon: float | None = None
    alt: float | None = None
    key: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def is_ap(self) -> bool:
        return self.kind == "Wi-Fi AP"

    @property
    def is_wifi(self) -> bool:
        return "Wi-Fi" in self.kind or "802.11" in self.kind

    @property
    def is_ble(self) -> bool:
        return "BTLE" in self.kind or "Bluetooth" in self.kind

    @property
    def wigle_type(self) -> str:
        return "BLE" if self.is_ble else "WIFI"

    @property
    def first_seen_utc(self) -> str:
        return datetime.fromtimestamp(self.first_time, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _get(d: dict[str, Any], path: str, default: Any = None) -> Any:
    cur: Any = d
    for part in path.split("/"):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def normalize_device(d: dict[str, Any]) -> Device:
    """Convert a Kismet REST / KismetDB device blob into a Device."""
    base = "kismet.device.base."
    dot11 = d.get("dot11.device", {}) or {}
    sig = d.get(base + "signal", {}) or {}
    loc = d.get(base + "location", {}) or {}
    avg = loc.get("kismet.common.location.avg_loc", {}) or {}
    geopoint = avg.get("kismet.common.location.geopoint") or loc.get("kismet.common.location.geopoint")

    lat = lon = alt = None
    if isinstance(geopoint, (list, tuple)) and len(geopoint) >= 2:
        try:
            lat, lon = float(geopoint[0]), float(geopoint[1])
        except (TypeError, ValueError):
            pass
    if isinstance(avg.get("kismet.common.location.alt"), (int, float)):
        alt = float(avg["kismet.common.location.alt"])

    name = str(d.get(base + "name") or "")
    if not name and isinstance(dot11, dict):
        rec = dot11.get("dot11.device.last_beaconed_ssid_record") or {}
        if isinstance(rec, dict):
            name = str(rec.get("dot11.advertisedssid.ssid") or "")
        if not name:
            ssids = dot11.get("dot11.device.advertised_ssid_map") or []
            if ssids and isinstance(ssids[0], dict):
                name = str(ssids[0].get("dot11.advertisedssid.ssid") or "")
    if not name and "bluetooth.device" in d:
        bt = d["bluetooth.device"] or {}
        name = str(bt.get("bluetooth.device.name") or bt.get("bluetooth.device.friendly_name") or "")

    freq = d.get(base + "frequency") or 0
    try:
        freq = int(freq)
    except (TypeError, ValueError):
        freq = 0

    signal = None
    for key in ("kismet.common.signal.last_signal", "kismet.common.signal.max_signal"):
        val = sig.get(key)
        if isinstance(val, (int, float)) and val != 0:
            signal = int(val)
            break

    return Device(
        mac=str(d.get(base + "macaddr") or ""),
        name=name,
        kind=str(d.get(base + "type") or ""),
        auth=str(d.get(base + "crypt") or ""),
        channel=str(d.get(base + "channel") or ""),
        frequency=int(freq / 1000) if freq > 10000 else freq,
        signal=signal,
        manuf=str(d.get(base + "manuf") or ""),
        first_time=float(d.get(base + "first_time") or 0),
        last_time=float(d.get(base + "last_time") or 0),
        packets=int(_get(d, base + "packets.total", 0) or 0),
        lat=lat,
        lon=lon,
        alt=alt,
        key=str(d.get(base + "key") or ""),
        raw=d,
    )


class CaptureStore:
    """SQLite store of all observations seen across sessions."""

    def __init__(self, cfg: Config, path: Path | None = None) -> None:
        self.cfg = cfg
        self.path = path or DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    def _init_db(self) -> None:
        with self._connect() as con:
            con.execute(
                """CREATE TABLE IF NOT EXISTS devices (
                    key TEXT PRIMARY KEY,
                    mac TEXT NOT NULL,
                    name TEXT,
                    kind TEXT,
                    auth TEXT,
                    channel TEXT,
                    frequency INT,
                    signal INT,
                    manuf TEXT,
                    first_time REAL,
                    last_time REAL,
                    packets INT,
                    lat REAL,
                    lon REAL,
                    alt REAL,
                    session TEXT,
                    raw TEXT
                )"""
            )
            con.execute("CREATE INDEX IF NOT EXISTS idx_devices_mac ON devices(mac)")
            con.execute("CREATE INDEX IF NOT EXISTS idx_devices_name ON devices(name)")
            con.execute(
                """CREATE TABLE IF NOT EXISTS uploads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL,
                    target TEXT,
                    filename TEXT,
                    rows INT,
                    status TEXT,
                    detail TEXT
                )"""
            )
            con.execute(
                """CREATE TABLE IF NOT EXISTS nmea (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL,
                    sentence TEXT,
                    session TEXT
                )"""
            )

    def upsert(self, devices: Iterable[Device], session: str) -> int:
        rows = [
            (
                dev.key or f"{session}_{dev.mac}", dev.mac, dev.name, dev.kind, dev.auth,
                dev.channel, dev.frequency, dev.signal, dev.manuf, dev.first_time,
                dev.last_time, dev.packets, dev.lat, dev.lon, dev.alt, session,
                json.dumps(dev.raw, default=str),
            )
            for dev in devices
            if dev.mac and (dev.is_ap or dev.is_ble or dev.is_wifi)
        ]
        if not rows:
            return 0
        with self._connect() as con:
            con.executemany(
                """INSERT INTO devices (
                    key, mac, name, kind, auth, channel, frequency, signal, manuf,
                    first_time, last_time, packets, lat, lon, alt, session, raw
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(key) DO UPDATE SET
                    name=excluded.name, kind=excluded.kind, auth=excluded.auth,
                    channel=excluded.channel, frequency=excluded.frequency,
                    signal=excluded.signal, manuf=excluded.manuf,
                    first_time=MIN(devices.first_time, excluded.first_time),
                    last_time=MAX(devices.last_time, excluded.last_time),
                    packets=MAX(devices.packets, excluded.packets),
                    lat=COALESCE(excluded.lat, devices.lat),
                    lon=COALESCE(excluded.lon, devices.lon),
                    alt=COALESCE(excluded.alt, devices.alt),
                    raw=excluded.raw""",
                rows,
            )
        return len(rows)

    def devices(self, search: str = "", kind: str = "", limit: int = 5000) -> list[Device]:
        clauses, args = [], []
        if search:
            clauses.append("(mac LIKE ? OR name LIKE ? OR manuf LIKE ?)")
            pattern = f"%{search}%"
            args.extend([pattern, pattern, pattern])
        if kind == "wifi":
            clauses.append("(kind LIKE 'Wi-Fi%')")
        elif kind == "ap":
            clauses.append("kind='Wi-Fi AP'")
        elif kind == "ble":
            clauses.append("(kind LIKE 'BTLE%' OR kind LIKE 'Bluetooth%')")
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        args.append(limit)
        with self._connect() as con:
            cur = con.execute(
                f"SELECT * FROM devices{where} ORDER BY last_time DESC LIMIT ?", args
            )
            return [_device_from_row(row) for row in cur]

    def get(self, key: str) -> Device | None:
        with self._connect() as con:
            row = con.execute("SELECT * FROM devices WHERE key=?", (key,)).fetchone()
            return _device_from_row(row) if row else None

    def stats(self) -> dict[str, int]:
        with self._connect() as con:
            row = con.execute(
                """SELECT
                    COUNT(*) AS total,
                    SUM(CASE WHEN kind='Wi-Fi AP' THEN 1 ELSE 0 END) AS aps,
                    SUM(CASE WHEN kind LIKE 'Wi-Fi Client%' THEN 1 ELSE 0 END) AS clients,
                    SUM(CASE WHEN kind LIKE 'BTLE%' OR kind LIKE 'Bluetooth%' THEN 1 ELSE 0 END) AS ble,
                    SUM(CASE WHEN lat IS NOT NULL AND lon IS NOT NULL THEN 1 ELSE 0 END) AS geolocated
                   FROM devices"""
            ).fetchone()
            return {k: int(row[k] or 0) for k in row.keys()}

    def log_nmea(self, sentence: str, session: str) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO nmea (ts, sentence, session) VALUES (?,?,?)",
                (time.time(), sentence, session),
            )

    def log_upload(self, target: str, filename: str, rows: int, status: str, detail: str) -> None:
        with self._connect() as con:
            con.execute(
                "INSERT INTO uploads (ts, target, filename, rows, status, detail) VALUES (?,?,?,?,?,?)",
                (time.time(), target, filename, rows, status, detail[:1000]),
            )

    def uploads(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as con:
            return [dict(r) for r in con.execute("SELECT * FROM uploads ORDER BY id DESC LIMIT ?", (limit,))]


def _device_from_row(row: sqlite3.Row) -> Device:
    try:
        raw = json.loads(row["raw"]) if row["raw"] else {}
    except ValueError:
        raw = {}
    return Device(
        mac=row["mac"], name=row["name"] or "", kind=row["kind"] or "",
        auth=row["auth"] or "", channel=row["channel"] or "",
        frequency=row["frequency"] or 0, signal=row["signal"],
        manuf=row["manuf"] or "", first_time=row["first_time"] or 0,
        last_time=row["last_time"] or 0, packets=row["packets"] or 0,
        lat=row["lat"], lon=row["lon"], alt=row["alt"],
        key=row["key"], raw=raw,
    )


def to_wigle_csv(
    devices: Iterable[Device],
    cfg: Config,
    current_lat: float | None = None,
    current_lon: float | None = None,
    exclude_home: bool | None = None,
) -> tuple[str, int]:
    """Build a WiGLE 1.6 CSV (Wi-Fi APs + BLE) accepted by WiGLE and WDGWars."""
    excluded = cfg.get("exclude_home", False) if exclude_home is None else exclude_home
    hlat = float(cfg.get("home_lat") or 0)
    hlon = float(cfg.get("home_lon") or 0)
    radius = float(cfg.get("home_radius_m") or 0)

    def in_home(lat: float, lon: float) -> bool:
        if not excluded or not radius:
            return False
        import math
        dy = (lat - hlat) * 111_320.0
        dx = (lon - hlon) * 111_320.0 * math.cos(math.radians(hlat))
        return (dx * dx + dy * dy) <= radius * radius

    out = io.StringIO()
    out.write(
        WIGLE_HEADER.format(
            model=cfg.get("app_model", "uConsole CM4"),
            device=cfg.get("app_device", "Alfa AWUS036ACS"),
            lat=f"{current_lat:.6f}" if current_lat is not None else "0.000000",
            lon=f"{current_lon:.6f}" if current_lon is not None else "0.000000",
        )
        + "\n"
    )
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(WIGLE_COLUMNS)
    count = 0
    for dev in devices:
        if not (dev.is_ap or dev.is_ble):
            continue
        lat = dev.lat if dev.lat is not None else current_lat
        lon = dev.lon if dev.lon is not None else current_lon
        if lat is not None and lon is not None and in_home(lat, lon):
            continue
        # WiGLE requires coordinates; skip unlocated records unless both are 0/0
        if lat is None or lon is None:
            lat, lon = 0.0, 0.0
        freq = dev.frequency or (2412 if str(dev.channel).isdigit() and int(dev.channel) <= 14 else 5180)
        writer.writerow([
            dev.mac,
            dev.name,
            dev.auth if not dev.is_ble else "",
            datetime.fromtimestamp(dev.first_time or time.time(), timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            dev.channel,
            freq,
            dev.signal if dev.signal is not None else "",
            f"{lat:.6f}",
            f"{lon:.6f}",
            f"{dev.alt:.1f}" if dev.alt is not None else "",
            "",
            dev.wigle_type,
        ])
        count += 1
    return out.getvalue(), count
