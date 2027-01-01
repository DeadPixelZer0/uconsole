"""Multi-source Location Worker: USB GNSS (gpsd + serial fallback) -> Fixed Pin -> uConsole Wi-Fi/Network geolocation."""

from __future__ import annotations

import json
import math
import socket
import subprocess
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal


GNSS_NAMES = {
    0: "GPS",
    1: "SBAS",
    2: "GAL",
    3: "BDS",
    4: "IMES",
    5: "QZSS",
    6: "GLO",
    7: "NAVIC",
}


@dataclass
class Satellite:
    prn: int
    gnss: str
    az: float
    el: float
    snr: float
    used: bool


@dataclass
class GpsState:
    # Raw GNSS hardware state
    connected: bool = False
    source: str = "disconnected"
    device_name: str = ""
    mode: int = 0  # 0=unknown, 1=no fix, 2=2D, 3=3D
    gnss_lat: float | None = None
    gnss_lon: float | None = None
    gnss_alt: float | None = None
    speed_mps: float | None = None
    track_deg: float | None = None
    hdop: float | None = None
    vdop: float | None = None
    pdop: float | None = None
    utc_time: str = ""
    sats_visible: int = 0
    sats_used: int = 0
    satellites: list[Satellite] = field(default_factory=list)
    last_raw: str = ""
    last_update: float = 0.0

    # Effective active position (GPS -> FIXED -> WIFI/NET)
    lat: float | None = None
    lon: float | None = None
    alt: float | None = None
    source_type: str = "NONE"  # "GPS", "FIXED", "WIFI", "NONE"
    accuracy_m: float | None = None
    location_label: str = ""

    # Fallback cache metadata
    wifi_lat: float | None = None
    wifi_lon: float | None = None
    wifi_accuracy_m: float | None = None
    wifi_label: str = ""
    wifi_method: str = ""
    wifi_fallback_enabled: bool = True
    fixed_enabled: bool = False

    @property
    def gnss_has_fix(self) -> bool:
        return self.connected and self.mode >= 2 and self.gnss_lat is not None and self.gnss_lon is not None

    @property
    def fix_label(self) -> str:
        if self.source_type == "GPS":
            return {2: "2D FIX", 3: "3D FIX"}.get(self.mode, "GPS FIX")
        if self.source_type == "FIXED":
            return "FIXED PIN"
        if self.source_type == "WIFI":
            return "WIFI LOC"
        if not self.connected:
            return "NO DONGLE"
        return {0: "INIT", 1: "NO FIX", 2: "2D FIX", 3: "3D FIX"}.get(self.mode, "NO FIX")

    @property
    def has_fix(self) -> bool:
        return self.lat is not None and self.lon is not None and self.source_type != "NONE"

    @property
    def maidenhead(self) -> str:
        if self.lat is None or self.lon is None:
            return "------"
        return latlon_to_maidenhead(self.lat, self.lon)


def latlon_to_maidenhead(lat: float, lon: float) -> str:
    adj_lon = lon + 180.0
    adj_lat = lat + 90.0
    a = chr(ord("A") + max(0, min(17, int(adj_lon // 20))))
    b = chr(ord("A") + max(0, min(17, int(adj_lat // 10))))
    c = str(max(0, min(9, int((adj_lon % 20) // 2))))
    d = str(max(0, min(9, int((adj_lat % 10) // 1))))
    e = chr(ord("a") + max(0, min(23, int(((adj_lon % 2) / 2.0) * 24))))
    f = chr(ord("a") + max(0, min(23, int(((adj_lat % 1) / 1.0) * 24))))
    return f"{a}{b}{c}{d}{e}{f}"


def haversine_km_bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float]:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    dist = 2 * r * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    brng = (math.degrees(math.atan2(y, x)) + 360.0) % 360.0
    return dist, brng


def format_dms(val: float | None, is_lat: bool) -> str:
    if val is None:
        return "---°--'--\""
    hemi = ("N" if val >= 0 else "S") if is_lat else ("E" if val >= 0 else "W")
    av = abs(val)
    deg = int(av)
    rem = (av - deg) * 60.0
    mins = int(rem)
    secs = (rem - mins) * 60.0
    return f"{deg:02d}°{mins:02d}'{secs:04.1f}\"{hemi}"


def _parse_nmea_coord(raw: str, hemi: str) -> float | None:
    if not raw or not hemi:
        return None
    try:
        dot = raw.index(".")
        deg_len = dot - 2
        deg = float(raw[:deg_len])
        mins = float(raw[deg_len:])
        val = deg + mins / 60.0
        if hemi in ("S", "W"):
            val = -val
        return val
    except Exception:
        return None


def query_uconsole_wifi_location() -> dict[str, Any] | None:
    """Resolve uConsole location via nearby Wi-Fi BSSIDs (BeaconDB) with IP geolocation fallback."""
    aps: list[dict[str, Any]] = []
    try:
        out = subprocess.check_output(
            ["nmcli", "-t", "-f", "BSSID,SIGNAL", "dev", "wifi", "list", "--rescan", "no"],
            text=True,
            timeout=4,
            stderr=subprocess.DEVNULL,
        )
        for line in out.splitlines():
            clean = line.replace(r"\:", ":")
            parts = clean.rsplit(":", 1)
            if len(parts) == 2 and len(parts[0].strip()) == 17:
                mac = parts[0].strip()
                sig = int(parts[1]) if parts[1].strip().isdigit() else 50
                aps.append({"macAddress": mac, "signalStrength": int(sig / 2 - 100)})
    except Exception:
        pass

    result: dict[str, Any] | None = None

    # 1. BeaconDB Wi-Fi BSSID positioning (street-level when APs are mapped)
    if aps:
        try:
            payload = json.dumps({"wifiAccessPoints": aps[:20]}).encode("utf-8")
            req = urllib.request.Request(
                "https://api.beacondb.net/v1/geolocate",
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "DARKMESH/1.0"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            loc = data.get("location") or {}
            if "lat" in loc and "lng" in loc:
                is_ip_fb = data.get("fallback") == "ipf"
                result = {
                    "lat": float(loc["lat"]),
                    "lon": float(loc["lng"]),
                    "accuracy_m": float(data.get("accuracy", 5000.0)),
                    "method": "Wi-Fi APs (BeaconDB)" if not is_ip_fb else "Wi-Fi/IP (BeaconDB)",
                    "label": f"{len(aps)} Wi-Fi APs" if not is_ip_fb else "IP Geolocation",
                }
        except Exception:
            pass

    # 2. Enrich or fallback via ip-api.com (city/region + coordinates)
    try:
        req = urllib.request.Request(
            "http://ip-api.com/json/?fields=status,lat,lon,city,regionName,country",
            headers={"User-Agent": "DARKMESH/1.0"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            d = json.loads(resp.read().decode("utf-8", errors="replace"))
        if d.get("status") == "success" and d.get("lat") is not None and d.get("lon") is not None:
            place = ", ".join(x for x in (d.get("city"), d.get("regionName")) if x)
            if result is None or result["method"].startswith("Wi-Fi/IP"):
                result = {
                    "lat": float(d["lat"]),
                    "lon": float(d["lon"]),
                    "accuracy_m": 5000.0,
                    "method": "uConsole Wi-Fi/IP",
                    "label": place or "IP Geolocation",
                }
            elif place:
                result["label"] = f"{place} ({result['label']})"
    except Exception:
        pass

    # 3. Secondary HTTPS fallback (ipwho.is)
    if result is None:
        try:
            req = urllib.request.Request("https://ipwho.is/", headers={"User-Agent": "DARKMESH/1.0"})
            with urllib.request.urlopen(req, timeout=5) as resp:
                d = json.loads(resp.read().decode("utf-8", errors="replace"))
            if d.get("success") and d.get("latitude") is not None and d.get("longitude") is not None:
                place = ", ".join(x for x in (d.get("city"), d.get("region")) if x)
                result = {
                    "lat": float(d["latitude"]),
                    "lon": float(d["longitude"]),
                    "accuracy_m": 8000.0,
                    "method": "uConsole Wi-Fi/IP",
                    "label": place or "IP Geolocation",
                }
        except Exception:
            pass

    return result


class GpsWorker(QThread):
    state_updated = pyqtSignal(object)
    raw_line = pyqtSignal(str)
    status_message = pyqtSignal(str, str)

    def __init__(
        self,
        gpsd_host: str = "127.0.0.1",
        gpsd_port: int = 2947,
        serial_fallback: str = "/dev/ttyUSB0",
        serial_baud: int = 9600,
        wifi_fallback_enabled: bool = True,
    ) -> None:
        super().__init__()
        self.gpsd_host = gpsd_host
        self.gpsd_port = gpsd_port
        self.serial_fallback = serial_fallback
        self.serial_baud = serial_baud
        self._running = True
        self._reconnect_req = False
        self._lock = threading.Lock()
        self.state = GpsState(wifi_fallback_enabled=wifi_fallback_enabled)
        self._fixed_lat: float | None = None
        self._fixed_lon: float | None = None
        self._fixed_alt: float | None = None
        self._last_wifi_query = 0.0
        self._wifi_query_busy = False

    def configure(self, host: str, port: int, serial_dev: str) -> None:
        self.gpsd_host = host
        self.gpsd_port = port
        self.serial_fallback = serial_dev
        self._reconnect_req = True

    def set_wifi_fallback(self, enabled: bool) -> None:
        with self._lock:
            self.state.wifi_fallback_enabled = bool(enabled)
        if enabled and not self.state.gnss_has_fix:
            self.refresh_wifi_location(force=True)
        else:
            self._emit_snapshot()

    def set_fixed_location(self, lat: float | None, lon: float | None, alt: float | None = 0.0) -> None:
        with self._lock:
            if lat is not None and lon is not None:
                self._fixed_lat = float(lat)
                self._fixed_lon = float(lon)
                self._fixed_alt = float(alt or 0.0)
                self.state.fixed_enabled = True
            else:
                self._fixed_lat = None
                self._fixed_lon = None
                self._fixed_alt = None
                self.state.fixed_enabled = False
        self._emit_snapshot()

    def refresh_wifi_location(self, force: bool = False) -> None:
        now = time.time()
        if not force and (now - self._last_wifi_query < 120.0):
            return
        if self._wifi_query_busy:
            return
        self._wifi_query_busy = True
        self._last_wifi_query = now

        def _fetch() -> None:
            try:
                res = query_uconsole_wifi_location()
                if res:
                    with self._lock:
                        self.state.wifi_lat = res["lat"]
                        self.state.wifi_lon = res["lon"]
                        self.state.wifi_accuracy_m = res.get("accuracy_m")
                        self.state.wifi_label = res.get("label", "")
                        self.state.wifi_method = res.get("method", "Wi-Fi/IP")
                    self.status_message.emit(
                        "ok",
                        f"uConsole Wi-Fi location: {res['lat']:.5f}, {res['lon']:.5f} ({res.get('label', '')})",
                    )
                    self._emit_snapshot()
                elif force:
                    self.status_message.emit("warn", "Wi-Fi location lookup failed (check internet/Wi-Fi)")
            finally:
                self._wifi_query_busy = False

        threading.Thread(target=_fetch, daemon=True).start()

    def stop(self) -> None:
        self._running = False

    def _compute_effective_position(self) -> None:
        s = self.state
        # Priority 1: Live USB GNSS fix
        if s.connected and s.mode >= 2 and s.gnss_lat is not None and s.gnss_lon is not None:
            s.lat = s.gnss_lat
            s.lon = s.gnss_lon
            s.alt = s.gnss_alt
            s.source_type = "GPS"
            s.accuracy_m = (s.hdop * 4.0) if s.hdop else 8.0
            s.location_label = s.device_name or "USB GNSS"
        # Priority 2: User fixed pin override
        elif s.fixed_enabled and self._fixed_lat is not None and self._fixed_lon is not None:
            s.lat = self._fixed_lat
            s.lon = self._fixed_lon
            s.alt = self._fixed_alt
            s.source_type = "FIXED"
            s.accuracy_m = 5.0
            s.location_label = "Manual Fixed Pin"
        # Priority 3: uConsole Wi-Fi/Network geolocation fallback
        elif s.wifi_fallback_enabled and s.wifi_lat is not None and s.wifi_lon is not None:
            s.lat = s.wifi_lat
            s.lon = s.wifi_lon
            s.alt = s.gnss_alt
            s.source_type = "WIFI"
            s.accuracy_m = s.wifi_accuracy_m
            s.location_label = f"{s.wifi_label} [{s.wifi_method}]".strip()
        else:
            s.lat = None
            s.lon = None
            s.alt = s.gnss_alt
            s.source_type = "NONE"
            s.accuracy_m = None
            s.location_label = ""

    def _emit_snapshot(self) -> None:
        with self._lock:
            self._compute_effective_position()
            s = self.state
            snap = GpsState(
                connected=s.connected,
                source=s.source,
                device_name=s.device_name,
                mode=s.mode,
                gnss_lat=s.gnss_lat,
                gnss_lon=s.gnss_lon,
                gnss_alt=s.gnss_alt,
                speed_mps=s.speed_mps,
                track_deg=s.track_deg,
                hdop=s.hdop,
                vdop=s.vdop,
                pdop=s.pdop,
                utc_time=s.utc_time,
                sats_visible=s.sats_visible,
                sats_used=s.sats_used,
                satellites=list(s.satellites),
                last_raw=s.last_raw,
                last_update=time.time(),
                lat=s.lat,
                lon=s.lon,
                alt=s.alt,
                source_type=s.source_type,
                accuracy_m=s.accuracy_m,
                location_label=s.location_label,
                wifi_lat=s.wifi_lat,
                wifi_lon=s.wifi_lon,
                wifi_accuracy_m=s.wifi_accuracy_m,
                wifi_label=s.wifi_label,
                wifi_method=s.wifi_method,
                wifi_fallback_enabled=s.wifi_fallback_enabled,
                fixed_enabled=s.fixed_enabled,
            )
        self.state_updated.emit(snap)

    def run(self) -> None:
        # Kick off initial uConsole Wi-Fi geolocation right away so indoor/no-dongle mode has location immediately
        if self.state.wifi_fallback_enabled:
            self.refresh_wifi_location(force=False)

        while self._running:
            self._reconnect_req = False
            if self._run_gpsd():
                continue
            if not self._running:
                break
            if self._run_serial_fallback():
                continue
            with self._lock:
                self.state.connected = False
                self.state.source = "disconnected"
                self.state.mode = 0
                self.state.gnss_lat = None
                self.state.gnss_lon = None
            if self.state.wifi_fallback_enabled:
                self.refresh_wifi_location(force=False)
            self._emit_snapshot()
            for _ in range(30):
                if not self._running or self._reconnect_req:
                    break
                time.sleep(0.1)

    def _run_gpsd(self) -> bool:
        sock = None
        try:
            sock = socket.create_connection((self.gpsd_host, self.gpsd_port), timeout=2.5)
            sock.settimeout(1.5)
            sock.sendall(b'?WATCH={"enable":true,"json":true};\n')
            with self._lock:
                self.state.connected = True
                self.state.source = f"gpsd://{self.gpsd_host}:{self.gpsd_port}"
            self._emit_snapshot()
            buf = b""
            last_emit = 0.0
            while self._running and not self._reconnect_req:
                try:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                    while b"\n" in buf:
                        line_b, buf = buf.split(b"\n", 1)
                        line = line_b.decode("utf-8", errors="replace").strip()
                        if not line:
                            continue
                        with self._lock:
                            self.state.last_raw = line
                        self.raw_line.emit(line)
                        self._parse_gpsd_json(line)
                    now = time.time()
                    if now - last_emit >= 0.45:
                        last_emit = now
                        if self.state.wifi_fallback_enabled and not self.state.gnss_has_fix:
                            self.refresh_wifi_location(force=False)
                        self._emit_snapshot()
                except socket.timeout:
                    now = time.time()
                    if now - last_emit >= 1.5:
                        last_emit = now
                        if self.state.wifi_fallback_enabled and not self.state.gnss_has_fix:
                            self.refresh_wifi_location(force=False)
                        self._emit_snapshot()
                    continue
            return True
        except Exception:
            return False
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    def _parse_gpsd_json(self, line: str) -> None:
        try:
            obj: dict[str, Any] = json.loads(line)
        except Exception:
            return
        cls = obj.get("class")
        with self._lock:
            if cls == "DEVICES":
                devs = obj.get("devices") or []
                if devs:
                    d = devs[0]
                    sub = d.get("subtype") or d.get("driver") or d.get("path", "")
                    if "Quectel" in sub:
                        for part in sub.split(","):
                            if "Quectel" in part:
                                sub = part
                                break
                    self.state.device_name = f"{sub} ({d.get('path', '')})".strip()
                else:
                    self.state.device_name = "No USB GPS attached"
                    self.state.mode = 0
                    self.state.gnss_lat = None
                    self.state.gnss_lon = None
            elif cls == "DEVICE":
                if obj.get("activated") == 0:
                    self.state.device_name = "USB GPS detached"
                    self.state.mode = 0
                    self.state.gnss_lat = None
                    self.state.gnss_lon = None
                else:
                    sub = obj.get("subtype") or obj.get("driver") or obj.get("path", "")
                    if sub:
                        self.state.device_name = sub
            elif cls == "TPV":
                mode = obj.get("mode")
                if isinstance(mode, int):
                    self.state.mode = mode
                if "lat" in obj and "lon" in obj and self.state.mode >= 2:
                    self.state.gnss_lat = float(obj["lat"])
                    self.state.gnss_lon = float(obj["lon"])
                elif self.state.mode < 2:
                    self.state.gnss_lat = None
                    self.state.gnss_lon = None
                alt = obj.get("altMSL", obj.get("altHAE", obj.get("alt")))
                if alt is not None:
                    self.state.gnss_alt = float(alt)
                if "speed" in obj:
                    self.state.speed_mps = float(obj["speed"])
                if "track" in obj:
                    self.state.track_deg = float(obj["track"])
                if "time" in obj:
                    self.state.utc_time = str(obj["time"])
            elif cls == "SKY":
                if "hdop" in obj:
                    self.state.hdop = float(obj["hdop"])
                if "vdop" in obj:
                    self.state.vdop = float(obj["vdop"])
                if "pdop" in obj:
                    self.state.pdop = float(obj["pdop"])
                sats_raw = obj.get("satellites")
                if isinstance(sats_raw, list):
                    sats: list[Satellite] = []
                    used_cnt = 0
                    for s in sats_raw:
                        prn = int(s.get("PRN", 0))
                        gnss_id = s.get("gnssid")
                        gnss = GNSS_NAMES.get(gnss_id, "GPS") if gnss_id is not None else "GPS"
                        az = float(s.get("az", 0.0))
                        el = float(s.get("el", 0.0))
                        snr = float(s.get("ss", 0.0))
                        used = bool(s.get("used", False))
                        if used:
                            used_cnt += 1
                        sats.append(Satellite(prn=prn, gnss=gnss, az=az, el=el, snr=snr, used=used))
                    self.state.satellites = sats
                    self.state.sats_visible = len(sats)
                    self.state.sats_used = used_cnt

    def _run_serial_fallback(self) -> bool:
        try:
            import serial
        except Exception:
            return False
        ser = None
        try:
            ser = serial.Serial(self.serial_fallback, self.serial_baud, timeout=1.0)
            with self._lock:
                self.state.connected = True
                self.state.source = f"serial://{self.serial_fallback}"
                self.state.device_name = self.serial_fallback
            self._emit_snapshot()
            last_emit = 0.0
            while self._running and not self._reconnect_req:
                raw = ser.readline().decode("ascii", errors="replace").strip()
                if not raw:
                    continue
                with self._lock:
                    self.state.last_raw = raw
                self.raw_line.emit(raw)
                self._parse_nmea(raw)
                now = time.time()
                if now - last_emit >= 0.6:
                    last_emit = now
                    self._emit_snapshot()
            return True
        except Exception:
            return False
        finally:
            if ser:
                try:
                    ser.close()
                except Exception:
                    pass

    def _parse_nmea(self, line: str) -> None:
        if not line.startswith("$"):
            return
        body = line.split("*")[0]
        parts = body.split(",")
        tag = parts[0][3:] if len(parts[0]) >= 6 else ""
        with self._lock:
            if tag == "RMC" and len(parts) >= 10:
                if parts[2] == "A":
                    self.state.mode = max(self.state.mode, 2)
                    self.state.gnss_lat = _parse_nmea_coord(parts[3], parts[4])
                    self.state.gnss_lon = _parse_nmea_coord(parts[5], parts[6])
                    if parts[7]:
                        try:
                            self.state.speed_mps = float(parts[7]) * 0.514444
                        except Exception:
                            pass
                    if parts[8]:
                        try:
                            self.state.track_deg = float(parts[8])
                        except Exception:
                            pass
                else:
                    self.state.mode = 1
                    self.state.gnss_lat = None
                    self.state.gnss_lon = None
            elif tag == "GGA" and len(parts) >= 10:
                try:
                    fix_q = int(parts[6] or "0")
                    if fix_q > 0:
                        self.state.mode = 3 if parts[9] else 2
                        self.state.gnss_lat = _parse_nmea_coord(parts[2], parts[3])
                        self.state.gnss_lon = _parse_nmea_coord(parts[4], parts[5])
                        if parts[7]:
                            self.state.sats_used = int(parts[7])
                        if parts[8]:
                            self.state.hdop = float(parts[8])
                        if parts[9]:
                            self.state.gnss_alt = float(parts[9])
                    else:
                        self.state.mode = 1
                        self.state.gnss_lat = None
                        self.state.gnss_lon = None
                except Exception:
                    pass
