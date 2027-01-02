"""SKY-MESH Background Worker: Live ADS-B overhead aircraft + ISS orbital tracking."""

from __future__ import annotations

import json
import time
import urllib.request
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal


def fetch_aircraft(lat: float, lon: float, dist_nm: int = 65) -> list[dict[str, Any]]:
    urls = [
        f"https://api.adsb.lol/v2/lat/{lat:.4f}/lon/{lon:.4f}/dist/{dist_nm}",
        f"https://opendata.adsb.fi/api/v2/lat/{lat:.4f}/lon/{lon:.4f}/dist/{dist_nm}",
    ]
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "DARKMESH/3.0"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            raw = data.get("ac") or data.get("aircraft") or []
            out: list[dict[str, Any]] = []
            for a in raw:
                alat, alon = a.get("lat"), a.get("lon")
                if alat is None or alon is None:
                    continue
                alt = a.get("alt_baro", a.get("alt_geom"))
                if alt == "ground":
                    alt_ft = 0
                else:
                    try:
                        alt_ft = int(float(alt)) if alt is not None else None
                    except Exception:
                        alt_ft = None
                cs = str(a.get("flight") or a.get("r") or a.get("hex") or "ACFT").strip()
                out.append(
                    {
                        "hex": str(a.get("hex") or ""),
                        "callsign": cs,
                        "lat": float(alat),
                        "lon": float(alon),
                        "alt_ft": alt_ft,
                        "gs_kts": float(a["gs"]) if a.get("gs") is not None else None,
                        "track": float(a["track"]) if a.get("track") is not None else 0.0,
                        "type": str(a.get("t") or ""),
                        "squawk": str(a.get("squawk") or ""),
                    }
                )
            return out
        except Exception:
            continue
    return []


def fetch_iss() -> dict[str, Any] | None:
    try:
        req = urllib.request.Request(
            "https://api.wheretheiss.at/v1/satellites/25544",
            headers={"User-Agent": "DARKMESH/3.0"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            d = json.loads(resp.read().decode("utf-8", errors="replace"))
        if d.get("latitude") is not None and d.get("longitude") is not None:
            return {
                "name": "ISS (ZARYA)",
                "lat": float(d["latitude"]),
                "lon": float(d["longitude"]),
                "alt_km": float(d.get("altitude", 420.0)),
                "vel_kmh": float(d.get("velocity", 27600.0)),
                "vis": str(d.get("visibility", "")),
            }
    except Exception:
        pass
    return None


class SkyWorker(QThread):
    sky_updated = pyqtSignal(list, object)  # (aircraft_list, iss_dict_or_none)

    def __init__(self, enabled: bool = True, dist_nm: int = 65) -> None:
        super().__init__()
        self._enabled = bool(enabled)
        self._offgrid = False
        self._dist_nm = dist_nm
        self._lat: float | None = None
        self._lon: float | None = None
        self._running = True
        self._force_poll = False

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if self._enabled and not self._offgrid:
            self._force_poll = True
        else:
            self.sky_updated.emit([], None)

    def set_offgrid(self, offgrid: bool) -> None:
        self._offgrid = bool(offgrid)
        if self._offgrid:
            self.sky_updated.emit([], None)
        elif self._enabled:
            self._force_poll = True

    def set_center(self, lat: float | None, lon: float | None) -> None:
        changed = (
            lat is not None
            and lon is not None
            and (self._lat is None or abs(lat - self._lat) > 0.25 or abs(lon - self._lon) > 0.25)
        )
        self._lat = lat
        self._lon = lon
        if changed and self._enabled and not self._offgrid:
            self._force_poll = True

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        last_poll = 0.0
        while self._running:
            now = time.time()
            active = self._enabled and not self._offgrid
            if active and (self._force_poll or (now - last_poll >= 14.0)):
                self._force_poll = False
                last_poll = now
                ac: list[dict[str, Any]] = []
                if self._lat is not None and self._lon is not None:
                    ac = fetch_aircraft(self._lat, self._lon, dist_nm=self._dist_nm)
                iss = fetch_iss()
                if self._running and self._enabled and not self._offgrid:
                    self.sky_updated.emit(ac, iss)
            for _ in range(5):
                if not self._running or self._force_poll:
                    break
                time.sleep(0.15)
