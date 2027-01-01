"""Persistent configuration for Wardrive (0600 JSON in ~/.config/wardrive)."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any

CONFIG_DIR = Path.home() / ".config" / "wardrive"
CONFIG_FILE = CONFIG_DIR / "config.json"

DEFAULTS: dict[str, Any] = {
    "wifi_interface": "wlan1",
    "bt_interface": "hci0",
    "gps_device": "/dev/ttyUSB0",
    "gps_baud": 9600,
    "hop_speed": "5/sec",
    "channels": "",
    "log_dir": str(Path.home() / "wardrive"),
    "kismet_url": "http://127.0.0.1:2501",
    "kismet_user": "",
    "kismet_password": "",
    "wigle_name": "",
    "wigle_token": "",
    "wdgwars_key": "",
    "wigle_upload_url": "https://api.wigle.net/api/v2/file/upload",
    "wdgwars_upload_url": "https://wdgwars.pl/api/upload-csv",
    "exclude_home": False,
    "home_lat": 0.0,
    "home_lon": 0.0,
    "home_radius_m": 200,
    "app_model": "uConsole CM4",
    "app_device": "Alfa AWUS036ACS",
    "enable_wifi": True,
    "enable_bt": True,
    "enable_gps": True,
}


class Config:
    """Small JSON-backed settings store with secret-aware masking."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or CONFIG_FILE
        self.data = deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text())
                if isinstance(saved, dict):
                    for key in DEFAULTS:
                        if key in saved:
                            self.data[key] = saved[key]
            except (OSError, ValueError):
                pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, sort_keys=True) + "\n")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)
        os.chmod(self.path, 0o600)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        if key in DEFAULTS:
            self.data[key] = value

    def update(self, values: dict[str, Any]) -> None:
        for key, value in values.items():
            if key in DEFAULTS:
                self.data[key] = value

    @property
    def log_path(self) -> Path:
        return Path(str(self.data["log_dir"])).expanduser()

    @property
    def has_wigle(self) -> bool:
        return bool(self.data["wigle_name"] and self.data["wigle_token"])

    @property
    def has_wdgwars(self) -> bool:
        return bool(self.data["wdgwars_key"])

    def mask(self, value: str) -> str:
        if not value:
            return ""
        if len(value) <= 6:
            return "*" * len(value)
        return value[:3] + "*" * (len(value) - 6) + value[-3:]
