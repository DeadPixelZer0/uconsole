from __future__ import annotations

import re
import subprocess
from typing import List

from .models import AccessPoint


def _run(cmd: list[str], timeout: float = 15) -> str:
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=timeout)
    except Exception:
        return ""


def list_interfaces() -> list[str]:
    out = _run(["ip", "-br", "link"])
    res = []
    for line in out.splitlines():
        parts = line.split()
        if not parts:
            continue
        name = parts[0]
        if name.startswith("wl") or name.startswith("mon"):
            res.append(name)
    # common monitor names
    for extra in ("wlan1mon", "wlan0mon"):
        if extra not in res and PathExists(f"/sys/class/net/{extra}"):
            res.append(extra)
    return res


def PathExists(p: str) -> bool:
    try:
        from pathlib import Path
        return Path(p).exists()
    except Exception:
        return False


def scan_nmcli(iface: str | None = None) -> list[AccessPoint]:
    base = ["nmcli", "-t", "-f", "BSSID,SSID,CHAN,FREQ,SIGNAL,SECURITY", "dev", "wifi", "list"]
    attempts = [base + ["--rescan", "yes"], base]
    if iface:
        attempts = [a + ["ifname", iface] for a in attempts] + attempts
    out = ""
    for cmd in attempts:
        out = _run(cmd, timeout=20)
        if out.strip():
            break
    aps: list[AccessPoint] = []
    for line in out.splitlines():
        # nmcli -t escapes ':' as '\:'
        parts = re.split(r'(?<!\\):', line)
        parts = [p.replace('\\:', ':') for p in parts]
        if len(parts) < 6:
            continue
        bssid, ssid, chan, freq, signal, sec = parts[:6]
        try:
            sig = int(float(signal))
        except ValueError:
            sig = -100
        try:
            freq_i = int(float(freq))
        except ValueError:
            freq_i = 0
        aps.append(AccessPoint(
            bssid=bssid.strip(),
            ssid=ssid.strip(),
            channel=chan.strip(),
            freq=freq_i,
            signal=sig,
            security=sec.strip() or "OPEN",
        ))
    # dedupe by bssid keeping strongest
    by: dict[str, AccessPoint] = {}
    for ap in aps:
        k = ap.key
        if not k or k == "--":
            continue
        if k not in by or ap.signal > by[k].signal:
            by[k] = ap
    return sorted(by.values(), key=lambda a: a.signal, reverse=True)


def scan_iw(iface: str) -> list[AccessPoint]:
    out = _run(["sudo", "-n", "iw", "dev", iface, "scan"], timeout=25)
    aps: list[AccessPoint] = []
    cur: dict[str, str] = {}
    def flush():
        if not cur.get("bssid"):
            return
        try:
            sig = int(float(cur.get("signal", "-100").split()[0]))
        except Exception:
            sig = -100
        try:
            freq = int(cur.get("freq", "0"))
        except Exception:
            freq = 0
        aps.append(AccessPoint(
            bssid=cur.get("bssid", ""),
            ssid=cur.get("ssid", ""),
            channel=cur.get("channel", ""),
            freq=freq,
            signal=sig,
            security=cur.get("security", "OPEN"),
        ))
    for line in out.splitlines():
        line = line.rstrip()
        m = re.match(r"^BSS ([0-9a-f:]{17})", line)
        if m:
            flush(); cur = {"bssid": m.group(1).upper()}; continue
        line_s = line.strip()
        if line_s.startswith("SSID:"):
            cur["ssid"] = line_s[5:].strip()
        elif line_s.startswith("freq:"):
            cur["freq"] = line_s[5:].strip()
        elif line_s.startswith("signal:"):
            cur["signal"] = line_s[7:].strip()
        elif line_s.startswith("DS Parameter set: channel"):
            cur["channel"] = line_s.split("channel")[-1].strip()
        elif "WPA:" in line_s or "RSN:" in line_s:
            cur["security"] = "WPA/WPA2"
        elif "capability" in line_s.lower() and "Privacy" in line_s and cur.get("security") is None:
            cur["security"] = "WEP"
    flush()
    by = {a.key: a for a in sorted(aps, key=lambda a: a.signal)}
    return sorted(by.values(), key=lambda a: a.signal, reverse=True)
