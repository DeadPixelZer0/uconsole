"""uConsole Wi-Fi Manager (NetworkManager/nmcli) + Meshtastic LAN mDNS Node Discovery."""

from __future__ import annotations

import queue
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal


@dataclass
class WifiStatus:
    connected: bool = False
    device: str = "wlan0"
    ssid: str = ""
    ip_addr: str = ""
    signal: int = 0
    bssid: str = ""
    gateway: str = ""
    internet: bool = False


def _unescape_nmcli(line: str) -> list[str]:
    """Split nmcli -t colon-delimited fields while preserving escaped \\: colons."""
    parts: list[str] = []
    cur: list[str] = []
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "\\" and i + 1 < n and line[i + 1] == ":":
            cur.append(":")
            i += 2
        elif ch == ":":
            parts.append("".join(cur))
            cur = []
            i += 1
        else:
            cur.append(ch)
            i += 1
    parts.append("".join(cur))
    return parts


def get_wifi_status() -> WifiStatus:
    st = WifiStatus()
    try:
        # Active device and SSID
        dev_out = subprocess.check_output(
            ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"],
            text=True,
            timeout=3,
            stderr=subprocess.DEVNULL,
        )
        for line in dev_out.splitlines():
            cols = _unescape_nmcli(line)
            if len(cols) >= 4 and cols[1] == "wifi":
                st.device = cols[0]
                if cols[2] == "connected":
                    st.connected = True
                    st.ssid = cols[3]
                break

        if st.connected:
            # IPv4 & Gateway
            show_out = subprocess.check_output(
                ["nmcli", "-t", "-f", "IP4.ADDRESS,IP4.GATEWAY", "dev", "show", st.device],
                text=True,
                timeout=3,
                stderr=subprocess.DEVNULL,
            )
            for line in show_out.splitlines():
                if line.startswith("IP4.ADDRESS") and ":" in line:
                    ip_cidr = line.split(":", 1)[1].strip()
                    st.ip_addr = ip_cidr.split("/")[0]
                elif line.startswith("IP4.GATEWAY") and ":" in line:
                    st.gateway = line.split(":", 1)[1].strip()

            # Signal & BSSID of active AP
            ap_out = subprocess.check_output(
                ["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,BSSID", "dev", "wifi", "list", "--rescan", "no"],
                text=True,
                timeout=3,
                stderr=subprocess.DEVNULL,
            )
            for line in ap_out.splitlines():
                cols = _unescape_nmcli(line)
                if len(cols) >= 4 and cols[0].strip() == "*":
                    if cols[1]:
                        st.ssid = cols[1]
                    if cols[2].isdigit():
                        st.signal = int(cols[2])
                    st.bssid = cols[3]
                    break

            # Lightweight internet socket reachability probe
            try:
                s = socket.create_connection(("1.1.1.1", 53), timeout=1.2)
                s.close()
                st.internet = True
            except Exception:
                st.internet = False
    except Exception:
        pass
    return st


def scan_wifi_networks(rescan: bool = True) -> list[dict[str, Any]]:
    nets: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    try:
        cmd = [
            "nmcli",
            "-t",
            "-f",
            "IN-USE,SSID,SIGNAL,SECURITY,CHAN,BSSID",
            "dev",
            "wifi",
            "list",
            "--rescan",
            "yes" if rescan else "no",
        ]
        out = subprocess.check_output(cmd, text=True, timeout=12, stderr=subprocess.DEVNULL)
        for line in out.splitlines():
            cols = _unescape_nmcli(line)
            if len(cols) < 6:
                continue
            in_use = cols[0].strip() == "*"
            ssid = cols[1].strip() or "<hidden>"
            sig = int(cols[2]) if cols[2].strip().isdigit() else 0
            sec = cols[3].strip() or "OPEN"
            chan = cols[4].strip()
            bssid = cols[5].strip()
            key = (ssid, bssid)
            if key in seen:
                continue
            seen.add(key)
            nets.append(
                {
                    "in_use": in_use,
                    "ssid": ssid,
                    "signal": sig,
                    "security": sec,
                    "chan": chan,
                    "bssid": bssid,
                }
            )
    except Exception:
        pass
    nets.sort(key=lambda n: (not n["in_use"], -n["signal"], n["ssid"]))
    return nets


def discover_lan_meshtastic_nodes() -> list[dict[str, Any]]:
    """Discover Meshtastic TCP nodes on the local Wi-Fi LAN via Avahi mDNS (_meshtastic._tcp)."""
    found: dict[tuple[str, int], dict[str, Any]] = {}
    try:
        out = subprocess.check_output(
            ["avahi-browse", "-r", "-t", "-p", "_meshtastic._tcp"],
            text=True,
            timeout=5,
            stderr=subprocess.DEVNULL,
        )
        for line in out.splitlines():
            if not line.startswith("="):
                continue
            parts = line.split(";")
            if len(parts) < 9:
                continue
            proto = parts[2]
            if proto != "IPv4":
                continue
            name = parts[3]
            hostname = parts[6]
            ip = parts[7]
            port = int(parts[8]) if parts[8].isdigit() else 4403
            txt = parts[9] if len(parts) > 9 else ""
            short = ""
            m = re.search(r"shortname=([^\"\s]+)", txt)
            if m:
                short = m.group(1)
            found[(ip, port)] = {
                "name": name,
                "hostname": hostname,
                "ip": ip,
                "port": port,
                "short": short,
                "txt": txt,
            }
    except Exception:
        pass
    return list(found.values())


class WifiWorker(QThread):
    status_updated = pyqtSignal(object)
    networks_scanned = pyqtSignal(list)
    lan_nodes_found = pyqtSignal(list)
    action_feedback = pyqtSignal(str, str)  # (level, message)

    def __init__(self) -> None:
        super().__init__()
        self._running = True
        self._cmd_q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()

    def enqueue(self, action: str, **kwargs: Any) -> None:
        self._cmd_q.put((action, kwargs))

    def stop(self) -> None:
        self._running = False
        self._cmd_q.put(("_stop", {}))

    def run(self) -> None:
        last_poll = 0.0
        # Initial cached scan on startup
        self.status_updated.emit(get_wifi_status())
        self.networks_scanned.emit(scan_wifi_networks(rescan=False))
        self.lan_nodes_found.emit(discover_lan_meshtastic_nodes())
        last_poll = time.time()

        while self._running:
            try:
                action, kw = self._cmd_q.get(timeout=0.5)
                if action == "_stop":
                    break
                self._handle(action, kw)
            except queue.Empty:
                pass
            if time.time() - last_poll >= 6.0:
                last_poll = time.time()
                self.status_updated.emit(get_wifi_status())

    def _handle(self, action: str, kw: dict[str, Any]) -> None:
        if action == "scan_wifi":
            self.action_feedback.emit("info", "Scanning Wi-Fi networks...")
            nets = scan_wifi_networks(rescan=True)
            self.networks_scanned.emit(nets)
            self.status_updated.emit(get_wifi_status())
            self.action_feedback.emit("ok", f"Wi-Fi scan complete: {len(nets)} APs found")

        elif action == "connect_wifi":
            ssid = kw.get("ssid", "").strip()
            pw = kw.get("password", "")
            if not ssid:
                return
            self.action_feedback.emit("info", f"Connecting Wi-Fi to '{ssid}'...")
            try:
                cmd = ["nmcli", "dev", "wifi", "connect", ssid]
                if pw:
                    cmd += ["password", pw]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
                if proc.returncode == 0:
                    self.action_feedback.emit("ok", f"Connected to Wi-Fi '{ssid}'")
                else:
                    err = (proc.stderr or proc.stdout).strip()
                    self.action_feedback.emit("err", f"Wi-Fi connect failed: {err}")
            except Exception as exc:
                self.action_feedback.emit("err", f"Wi-Fi error: {exc}")
            self.status_updated.emit(get_wifi_status())
            self.networks_scanned.emit(scan_wifi_networks(rescan=False))

        elif action == "disconnect_wifi":
            dev = kw.get("device", "wlan0")
            try:
                subprocess.run(["nmcli", "dev", "disconnect", dev], capture_output=True, text=True, timeout=10)
                self.action_feedback.emit("warn", f"Disconnected Wi-Fi ({dev})")
            except Exception as exc:
                self.action_feedback.emit("err", f"Disconnect error: {exc}")
            self.status_updated.emit(get_wifi_status())

        elif action == "scan_lan_mesh":
            self.action_feedback.emit("info", "Scanning Wi-Fi LAN for Meshtastic nodes (_meshtastic._tcp)...")
            nodes = discover_lan_meshtastic_nodes()
            self.lan_nodes_found.emit(nodes)
            self.action_feedback.emit("ok", f"LAN mDNS scan complete: {len(nodes)} Meshtastic node(s) found")
