from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass
class ActionResult:
    ok: bool
    title: str
    command: list[str]
    output: str
    log_path: Path | None = None


def run_capture(cmd: list[str], name: str, timeout: int = 45) -> ActionResult:
    log_dir = Path.home() / ".local" / "share" / "wififu" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    safe = "".join(c for c in name if c.isalnum() or c in "-_.")[:60] or "action"
    log_path = log_dir / f"{safe}.log"
    try:
        proc = subprocess.run(cmd, text=True, capture_output=True, timeout=timeout)
        out = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
        log_path.write_text(out)
        return ActionResult(proc.returncode == 0, name, cmd, out[-8000:], log_path)
    except subprocess.TimeoutExpired as e:
        out = ((e.stdout or "") if isinstance(e.stdout, str) else "") + "\n[timeout]"
        log_path.write_text(out)
        return ActionResult(False, name, cmd, out[-8000:], log_path)
    except Exception as e:
        return ActionResult(False, name, cmd, str(e), None)


def build_actions(ap_bssid: str, ap_ssid: str, channel: str, iface: str) -> dict[str, list[str]]:
    bssid = ap_bssid
    essid = ap_ssid
    ch = channel or "1"
    mon = iface
    return {
        "Scan details (iw)": ["sudo", "-n", "iw", "dev", iface.replace("mon", ""), "scan"],
        "Airodump (target, 20s)": ["sudo", "-n", "timeout", "20", "airodump-ng", "--bssid", bssid, "--channel", ch, "-w", f"/tmp/wififu-{bssid.replace(':','')}", "--output-format", "csv", mon],
        "Deauth burst (aireplay-ng x5)": ["sudo", "-n", "aireplay-ng", "--deauth", "5", "-a", bssid, mon],
        "Probe clients (aireplay-ng fakeauth)": ["sudo", "-n", "timeout", "20", "aireplay-ng", "--fakeauth", "0", "-a", bssid, mon],
        "Beacon/probe info (mdk4/aireplay check)": ["sudo", "-n", "aireplay-ng", "--test", "-a", bssid, mon],
        "WPS scan (wash 15s)": ["sudo", "-n", "timeout", "15", "wash", "-i", mon, "-j"],
    }
