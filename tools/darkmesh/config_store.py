"""Persistent per-user profiles and full application settings store for DARKMESH."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any


CONFIG_DIR = Path.home() / ".local" / "share" / "darkmesh"
PROFILES_PATH = CONFIG_DIR / "profiles.json"

DEFAULT_PROFILE: dict[str, Any] = {
    # UI & Theme
    "theme": "darksec",  # darksec | matrix | amber | cyber
    "offgrid_mode": False,  # True = pure LoRa RF only (no Wi-Fi/MQTT/online tiles)
    "sfx_enabled": True,
    "watchwords": "SOS, HELP, MAYDAY",
    "macros": [
        {"label": "PING", "text": "PING // {CALL} RF check [{TIME}]", "confirm": False, "danger": False},
        {"label": "CHECK-IN", "text": "CHECK-IN {CALL} @ {LOC} [{GRID}]", "confirm": False, "danger": False},
        {"label": "STATUS", "text": "{CALL} ONLINE | {MODE} | {FREQ} | BATT {BATT} | {NODES} nodes", "confirm": False, "danger": False},
        {"label": "SOS", "text": "SOS ALERT {CALL} @ {LOC} [{GRID}] — please respond!", "confirm": True, "danger": True},
    ],
    "last_tab": 0,
    "fullscreen": False,
    "want_ack": True,
    "wiretap_filter": "ALL",
    # Map & Radar
    "map_mode": "dark",  # dark | osm | sat | radar | holo
    "sky_overlay": True,
    "map_zoom": 11,
    "map_lat": None,
    "map_lon": None,
    "radar_range_km": 10.0,
    "radar_sweep": True,
    # Location
    "wifi_loc_fallback": True,
    "fixed_lat": "",
    "fixed_lon": "",
    # SHADOW AI (Offline Ollama LoRa Responder)
    "ai_enabled": False,
    "ai_scope": "dm_and_ch",  # dm_only | dm_and_ch | all_dm
    "ai_trigger": "@ai",
    "ai_url": "http://127.0.0.1:11434",
    "ai_model": "qwen2.5:0.5b",
    "ai_cooldown": 15,
    "ai_system_prompt": (
        "You are SHADOW AI, a concise off-grid tactical radio assistant running locally on a ClockworkPi uConsole "
        "over Meshtastic LoRa. Reply in plain text ONLY (no markdown, no asterisks, no emojis). "
        "Keep every reply under 175 characters (1 to 2 crisp sentences max) so it fits in a single LoRa packet."
    ),
    # Hardware & Daemon Links
    "mesh_mode": "tcp",
    "mesh_host": "127.0.0.1",
    "mesh_port": 4403,
    "mesh_serial": "",
    "gpsd_host": "127.0.0.1",
    "gpsd_port": 2947,
    "gps_serial": "/dev/ttyUSB0",
    # Identity & LoRa Radio Preferences
    "long_name": "",
    "short_name": "",
    "role": "CLIENT",
    "region": "US",
    "modem_preset": "LONG_FAST",
    "hop_limit": 3,
    "tx_power": 22,
    "channel_num": 0,
    "tx_enabled": True,
    # Primary Channel & MQTT over Wi-Fi
    "mqtt_enabled": False,
    "mqtt_address": "mqtt.meshtastic.org",
    "mqtt_root": "msh/US",
    "mqtt_user": "meshdev",
    "mqtt_pass": "large4cats",
    "mqtt_ch0_up": True,
    "mqtt_ch0_dn": True,
    "mqtt_enc": True,
    "mqtt_tls": False,
    "mqtt_map": False,
}


class ProfileStore:
    """Manages named user profiles with immediate JSON persistence."""

    def __init__(self, path: Path = PROFILES_PATH) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data: dict[str, Any] = {
            "active_profile": "default",
            "profiles": {"default": copy.deepcopy(DEFAULT_PROFILE)},
        }
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.save()
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("profiles"), dict) and raw["profiles"]:
                profiles: dict[str, dict[str, Any]] = {}
                for name, vals in raw["profiles"].items():
                    merged = copy.deepcopy(DEFAULT_PROFILE)
                    if isinstance(vals, dict):
                        merged.update(vals)
                    profiles[str(name)] = merged
                active = str(raw.get("active_profile") or "default")
                if active not in profiles:
                    active = next(iter(profiles.keys()))
                self._data = {"active_profile": active, "profiles": profiles}
        except Exception:
            self.save()

    def save(self) -> None:
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except Exception:
            pass

    @property
    def active_name(self) -> str:
        return str(self._data["active_profile"])

    def profile_names(self) -> list[str]:
        return list(self._data["profiles"].keys())

    def active(self) -> dict[str, Any]:
        return self._data["profiles"][self.active_name]

    def get(self, key: str, default: Any = None) -> Any:
        prof = self.active()
        if key in prof:
            return prof[key]
        return DEFAULT_PROFILE.get(key, default)

    def set(self, key: str, value: Any, save_now: bool = True) -> None:
        self.active()[key] = value
        if save_now:
            self.save()

    def update(self, mapping: dict[str, Any], save_now: bool = True) -> None:
        self.active().update(mapping)
        if save_now:
            self.save()

    def switch_profile(self, name: str) -> bool:
        if name in self._data["profiles"]:
            self._data["active_profile"] = name
            self.save()
            return True
        return False

    def create_profile(self, name: str, clone_current: bool = True) -> bool:
        clean = name.strip()
        if not clean or clean in self._data["profiles"]:
            return False
        base = copy.deepcopy(self.active() if clone_current else DEFAULT_PROFILE)
        self._data["profiles"][clean] = base
        self._data["active_profile"] = clean
        self.save()
        return True

    def delete_profile(self, name: str) -> bool:
        if name not in self._data["profiles"] or len(self._data["profiles"]) <= 1:
            return False
        del self._data["profiles"][name]
        if self._data["active_profile"] == name:
            self._data["active_profile"] = next(iter(self._data["profiles"].keys()))
        self.save()
        return True
