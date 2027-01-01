"""Hardware detection for the uConsole wardriving rig."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KNOWN_USB = {
    "0bda:0811": ("Wi-Fi", "Alfa AWUS036ACS (RTL8811AU/8812AU)"),
    "0bda:8176": ("Wi-Fi", "Realtek RTL8188CUS"),
    "0bda:c811": ("Wi-Fi", "Realtek RTL8821CU"),
    "148f:5370": ("Wi-Fi", "Ralink RT5370"),
    "148f:761a": ("Wi-Fi", "Ralink MT7612U"),
    "1a86:7523": ("GPS/Serial", "CH340 USB Serial (GPS)"),
    "1a86:5512": ("LoRa/Mesh", "CH341 EPP/I2C (LoRa/mesh adapter)"),
    "10c4:ea60": ("GPS/Serial", "Silicon Labs CP210x (GPS)"),
    "067b:2303": ("GPS/Serial", "Prolific PL2303 (GPS)"),
    "239a:": ("LoRa/Mesh", "Adafruit / Meshtastic board"),
    "3030:": ("LoRa/Mesh", "Meshtastic / RAK board"),
}

ALFA_DRIVERS = {"rtl88XXau", "88XXau", "rtw88_8821au", "rtw_8821au"}


@dataclass
class UsbDevice:
    bus: str
    dev: str
    vid_pid: str
    description: str
    category: str = "Other"
    driver: str = ""


@dataclass
class HardwareReport:
    usb: list[UsbDevice] = field(default_factory=list)
    interfaces: list[str] = field(default_factory=list)
    hci: list[str] = field(default_factory=list)
    battery: dict[str, Any] = field(default_factory=dict)
    gps_nodes: list[str] = field(default_factory=list)
    kernel: str = ""

    def by_category(self, category: str) -> list[UsbDevice]:
        return [dev for dev in self.usb if dev.category == category]

    def summary(self) -> dict[str, str]:
        wifi = self.by_category("Wi-Fi")
        gps = self.by_category("GPS/Serial")
        mesh = self.by_category("LoRa/Mesh")
        return {
            "wifi": wifi[0].description if wifi else "none detected",
            "gps": gps[0].description if gps else "none detected",
            "mesh": mesh[0].description if mesh else "none detected",
            "bluetooth": ", ".join(self.hci) or "none detected",
        }


def _run(cmd: list[str], timeout: float = 3.0) -> str:
    try:
        return subprocess.check_output(cmd, text=True, stderr=subprocess.DEVNULL, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""


def detect_hardware() -> HardwareReport:
    report = HardwareReport()
    report.kernel = _run(["uname", "-r"]).strip()

    # USB devices
    for line in _run(["lsusb"]).splitlines():
        match = re.match(r"Bus (\d+) Device (\d+): ID ([0-9a-f]{4}:[0-9a-f]{4})\s*(.*)", line)
        if not match:
            continue
        bus, dev, vid_pid, desc = match.groups()
        category, label = "Other", desc.strip()
        for prefix, (cat, name) in KNOWN_USB.items():
            if vid_pid.startswith(prefix):
                category, label = cat, name
                break
        report.usb.append(UsbDevice(bus, dev, vid_pid, label, category))

    # Bound driver for each USB device (via sysfs)
    sys_usb = Path("/sys/bus/usb/devices")
    if sys_usb.exists():
        for dev in report.usb:
            for path in sys_usb.glob(f"{int(dev.bus)}-{int(dev.dev)}:*/driver"):
                try:
                    dev.driver = path.resolve().name
                    break
                except OSError:
                    pass

    # Network interfaces
    for line in _run(["ip", "-br", "link"]).splitlines():
        parts = line.split()
        if parts:
            report.interfaces.append(parts[0])

    # Bluetooth HCI devices
    hci_out = _run(["bluetoothctl", "list"])
    for line in hci_out.splitlines():
        match = re.search(r"Controller\s+([0-9A-Fa-f:]+)\s+(.*)", line)
        if match:
            report.hci.append(f"hci? {match.group(1)} {match.group(2).strip()}")
    if not report.hci:
        for path in Path("/sys/class/bluetooth").glob("hci*"):
            report.hci.append(path.name)

    # GPS serial nodes
    report.gps_nodes = sorted(str(p) for p in Path("/dev").glob("ttyUSB*")) + sorted(
        str(p) for p in Path("/dev").glob("ttyACM*")
    )

    # Battery from power_supply
    for supply in sorted(Path("/sys/class/power_supply").iterdir()):
        cap = supply / "capacity"
        volt = supply / "voltage_now"
        if cap.exists():
            report.battery = {
                "name": supply.name,
                "capacity": _read_int(cap),
                "voltage": _read_int(volt),
                "status": _read_text(supply / "status"),
            }
            break

    return report


def _read_int(path: Path) -> int | None:
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def _read_text(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def loaded_wifi_modules() -> set[str]:
    try:
        return {line.split()[0] for line in _run(["lsmod"]).splitlines()[1:] if line.split()}
    except Exception:
        return set()
