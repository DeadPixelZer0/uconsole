"""Upload WiGLE-1.6 CSV captures to WiGLE and WDGWars."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

from .config import Config

Progress = Callable[[str], None]


@dataclass
class UploadResult:
    target: str
    ok: bool
    status: int
    detail: str


def upload_csv(
    cfg: Config,
    target: str,
    csv_path: Path,
    on_progress: Progress | None = None,
    timeout: float = 90.0,
) -> UploadResult:
    """POST a WiGLE-1.6 CSV file to 'wigle' or 'wdgwars'."""
    def report(msg: str) -> None:
        if on_progress:
            on_progress(msg)

    target = target.lower()
    if not csv_path.exists():
        return UploadResult(target, False, 0, f"File not found: {csv_path}")
    size = csv_path.stat().st_size
    if size == 0:
        return UploadResult(target, False, 0, "Empty CSV")

    if target == "wigle":
        name = str(cfg.get("wigle_name") or "")
        token = str(cfg.get("wigle_token") or "")
        if not name or not token:
            return UploadResult(target, False, 0, "Set WiGLE API name and token in Upload/Settings")
        url = str(cfg.get("wigle_upload_url"))
        auth = (name, token)
        headers = {"User-Agent": "uConsole-Wardrive/1.0"}
    elif target == "wdgwars":
        key = str(cfg.get("wdgwars_key") or "").strip()
        if not key:
            return UploadResult(target, False, 0, "Set WDGWars API key in Upload/Settings")
        url = str(cfg.get("wdgwars_upload_url"))
        auth = None
        headers = {"X-API-Key": key, "User-Agent": "uConsole-Wardrive/1.0"}
    else:
        return UploadResult(target, False, 0, f"Unknown target: {target}")

    report(f"[{target}] uploading {csv_path.name} ({size} bytes)...")
    try:
        with csv_path.open("rb") as fh:
            resp = requests.post(
                url,
                files={"file": (csv_path.name, fh, "text/csv")},
                auth=auth,
                headers=headers,
                timeout=timeout,
                allow_redirects=False,
            )
    except requests.RequestException as exc:
        return UploadResult(target, False, 0, f"Network error: {exc}")

    body = resp.text.strip()
    short = body[:400]
    ok = resp.status_code in (200, 201, 202) and (
        '"success":true' in body.replace(" ", "").lower()
        or '"ok":true' in body.replace(" ", "").lower()
        or '"success": "true"' in body.lower()
        or "upload" in body.lower()
        or not body
    )
    if resp.status_code == 429:
        short = "Rate limited by service; try again later. " + short
    report(f"[{target}] HTTP {resp.status_code}: {short[:160]}")
    return UploadResult(target, ok, resp.status_code, short)
