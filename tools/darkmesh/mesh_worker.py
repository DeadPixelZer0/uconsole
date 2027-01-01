"""Background Meshtastic interface worker supporting TCP (meshtasticd) and Serial radios."""

from __future__ import annotations

import base64
import glob
import json
import os
import queue
import socket
import subprocess
import time
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal
from pubsub import pub

import meshtastic
import meshtastic.serial_interface
import meshtastic.tcp_interface
from meshtastic.protobuf import channel_pb2, config_pb2, mesh_pb2, portnums_pb2


REGION_NAMES = [k for k in config_pb2.Config.LoRaConfig.RegionCode.keys() if k != "UNSET"]
PRESET_NAMES = list(config_pb2.Config.LoRaConfig.ModemPreset.keys())
ROLE_NAMES = list(config_pb2.Config.DeviceConfig.Role.keys())

REGION_DEFAULT_FREQ = {
    "US": "906.875 MHz",
    "EU_868": "869.525 MHz",
    "EU_433": "433.875 MHz",
    "ANZ": "916.875 MHz",
    "NZ_865": "864.875 MHz",
    "JP": "920.875 MHz",
    "KR": "921.900 MHz",
    "TW": "923.125 MHz",
    "IN": "865.875 MHz",
    "CN": "470.125 MHz",
    "RU": "868.875 MHz",
    "TH": "920.875 MHz",
    "LORA_24": "2400.0 MHz",
    "UA_433": "433.125 MHz",
    "UA_868": "868.125 MHz",
}


def _safe_jsonable(obj: Any) -> Any:
    if isinstance(obj, bytes):
        return {"_hex": obj.hex(), "_b64": base64.b64encode(obj).decode("ascii")}
    if isinstance(obj, dict):
        return {str(k): _safe_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_safe_jsonable(v) for v in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


def _node_num_to_id(num: int | None) -> str:
    if num is None:
        return ""
    return f"!{int(num) & 0xFFFFFFFF:08x}"


KNOWN_SERIAL_MESH_VIDS = {
    "303a": "ESP32-S3 Meshtastic",
    "10c4": "CP210x Meshtastic",
    "239a": "Adafruit/nRF52 Meshtastic",
    "1915": "Nordic nRF52 Meshtastic",
    "2886": "Seeed Meshtastic",
}


def detect_mesh_dongles() -> list[dict[str, str]]:
    """Detect attached USB Meshtastic dongles (CH341 SX1262 SPI + Serial LoRa boards)."""
    found: list[dict[str, str]] = []
    for dev in sorted(glob.glob("/sys/bus/usb/devices/*")):
        try:
            vid_p = os.path.join(dev, "idVendor")
            pid_p = os.path.join(dev, "idProduct")
            if not (os.path.exists(vid_p) and os.path.exists(pid_p)):
                continue
            vid = open(vid_p).read().strip().lower()
            pid = open(pid_p).read().strip().lower()
            bus = open(os.path.join(dev, "busnum")).read().strip()
            num = open(os.path.join(dev, "devnum")).read().strip()
            if vid == "1a86" and pid == "5512":
                found.append(
                    {
                        "type": "ch341_lora",
                        "label": f"CH341 SX1262 USB LoRa (Bus {bus} Dev {num})",
                        "usb_id": f"{bus}:{num}",
                        "mode": "tcp",
                        "host": "127.0.0.1",
                        "port": "4403",
                        "serial_dev": "",
                    }
                )
            elif vid in KNOWN_SERIAL_MESH_VIDS or (vid == "1a86" and pid == "55d4"):
                # Locate tty child under this USB device
                ttys = glob.glob(os.path.join(dev, "*", "tty*")) + glob.glob(os.path.join(dev, "*", "tty", "tty*"))
                tty_path = ""
                for t in ttys:
                    base = os.path.basename(t)
                    cand = f"/dev/{base}"
                    if os.path.exists(cand):
                        tty_path = cand
                        break
                if tty_path:
                    name = KNOWN_SERIAL_MESH_VIDS.get(vid, "CH9102 Meshtastic")
                    found.append(
                        {
                            "type": "serial_mesh",
                            "label": f"{name} ({tty_path})",
                            "usb_id": f"{bus}:{num}",
                            "mode": "serial",
                            "host": "",
                            "port": "",
                            "serial_dev": tty_path,
                        }
                    )
        except Exception:
            continue
    return found


def _tcp_port_open(host: str, port: int, timeout: float = 0.8) -> bool:
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        s.close()
        return True
    except Exception:
        return False


def restart_local_meshtasticd() -> tuple[bool, str]:
    """Reset CH341 USB FIFO and restart meshtasticd via the passwordless helper."""
    try:
        proc = subprocess.run(
            ["sudo", "-n", "/usr/local/sbin/darkmesh-radio-helper"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode == 0:
            return True, "meshtasticd restarted"
        return False, (proc.stderr or proc.stdout).strip() or "helper failed"
    except Exception as exc:
        return False, str(exc)


def _format_hex_dump(raw: bytes) -> str:
    if not raw:
        return "(no raw payload bytes)"
    lines = []
    for off in range(0, len(raw), 16):
        chunk = raw[off : off + 16]
        hex_part = " ".join(f"{b:02x}" for b in chunk)
        asc_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{off:04x}:  {hex_part:<47}  |{asc_part}|")
    return "\n".join(lines)


class MeshWorker(QThread):
    connection_changed = pyqtSignal(bool, str)
    dongle_detected = pyqtSignal(str)
    radio_info_updated = pyqtSignal(dict)
    mqtt_config_updated = pyqtSignal(dict)
    nodes_updated = pyqtSignal(dict)
    channels_updated = pyqtSignal(list)
    message_received = pyqtSignal(dict)
    ack_received = pyqtSignal(int, str)
    packet_received = pyqtSignal(dict)
    traceroute_received = pyqtSignal(str)
    status_message = pyqtSignal(str, str)  # (level, text)

    def __init__(self, mode: str = "tcp", host: str = "127.0.0.1", port: int = 4403, serial_dev: str = "") -> None:
        super().__init__()
        self.mode = mode
        self.host = host
        self.port = port
        self.serial_dev = serial_dev
        self._running = True
        self._reconnect_flag = False
        self._cmd_q: queue.Queue[tuple[str, dict[str, Any]]] = queue.Queue()
        self.iface: Any = None
        self.connected = False
        self.my_node_id = ""
        self.my_node_num = 0
        self._subscribed = False
        self._last_ch341_usb_id: str | None = None
        self._auto_detect_req = False

    def enqueue(self, action: str, **kwargs: Any) -> None:
        self._cmd_q.put((action, kwargs))

    def request_auto_detect(self) -> None:
        self._auto_detect_req = True
        self._reconnect_flag = True

    def configure_connection(self, mode: str, host: str, port: int, serial_dev: str) -> None:
        self.mode = mode
        self.host = host
        self.port = port
        self.serial_dev = serial_dev
        self._reconnect_flag = True

    def request_reconnect(self) -> None:
        self._reconnect_flag = True

    def stop(self) -> None:
        self._running = False
        self._cmd_q.put(("_stop", {}))

    def _subscribe_pubsub(self) -> None:
        if self._subscribed:
            return
        pub.subscribe(self._on_receive, "meshtastic.receive")
        pub.subscribe(self._on_connection_established, "meshtastic.connection.established")
        pub.subscribe(self._on_connection_lost, "meshtastic.connection.lost")
        pub.subscribe(self._on_node_updated, "meshtastic.node.updated")
        self._subscribed = True

    def _unsubscribe_pubsub(self) -> None:
        if not self._subscribed:
            return
        for topic, fn in (
            ("meshtastic.receive", self._on_receive),
            ("meshtastic.connection.established", self._on_connection_established),
            ("meshtastic.connection.lost", self._on_connection_lost),
            ("meshtastic.node.updated", self._on_node_updated),
        ):
            try:
                pub.unsubscribe(fn, topic)
            except Exception:
                pass
        self._subscribed = False

    def _close_iface(self) -> None:
        if self.iface is not None:
            try:
                self.iface.close()
            except Exception:
                pass
            self.iface = None
        self.connected = False

    def _auto_detect_dongle(self, force_restart: bool = False) -> None:
        dongles = detect_mesh_dongles()
        if not dongles:
            self.dongle_detected.emit("No USB LoRa dongle detected")
            if force_restart:
                self.status_message.emit(
                    "warn", "No USB Meshtastic dongle found — plug in LoRa stick or pick a Wi-Fi node"
                )
            return

        # Prefer CH341 SX1262 USB LoRa stick
        ch341 = next((d for d in dongles if d["type"] == "ch341_lora"), None)
        if ch341:
            self._last_ch341_usb_id = ch341["usb_id"]
            self.dongle_detected.emit(ch341["label"])
            self.mode = "tcp"
            self.host = "127.0.0.1"
            self.port = 4403
            if force_restart or not _tcp_port_open("127.0.0.1", 4403):
                self.status_message.emit("info", f"Detected {ch341['label']} — resetting & starting meshtasticd...")
                ok, msg = restart_local_meshtasticd()
                if ok:
                    for _ in range(25):
                        if _tcp_port_open("127.0.0.1", 4403):
                            break
                        time.sleep(0.2)
                else:
                    self.status_message.emit("warn", f"Daemon helper warning: {msg}")
            else:
                self.status_message.emit("ok", f"Detected {ch341['label']} (meshtasticd ready)")
            return

        # Otherwise use detected serial Meshtastic dongle
        ser = dongles[0]
        self.dongle_detected.emit(ser["label"])
        self.mode = "serial"
        self.serial_dev = ser["serial_dev"]
        self.status_message.emit("ok", f"Detected {ser['label']} — connecting over serial...")

    def run(self) -> None:
        self._subscribe_pubsub()
        try:
            # Initial USB dongle discovery
            dongles = detect_mesh_dongles()
            ch341 = next((d for d in dongles if d["type"] == "ch341_lora"), None)
            if ch341:
                self._last_ch341_usb_id = ch341["usb_id"]
                self.dongle_detected.emit(ch341["label"])
                if self.mode == "tcp" and self.host in ("127.0.0.1", "localhost") and not _tcp_port_open("127.0.0.1", self.port):
                    self._auto_detect_dongle(force_restart=True)
            elif dongles:
                self.dongle_detected.emit(dongles[0]["label"])
                if self.mode == "tcp" and self.host in ("127.0.0.1", "localhost") and not _tcp_port_open("127.0.0.1", self.port):
                    self._auto_detect_dongle(force_restart=False)
            else:
                self.dongle_detected.emit("No USB LoRa dongle detected")

            while self._running:
                if self._auto_detect_req:
                    self._auto_detect_req = False
                    self._auto_detect_dongle(force_restart=True)

                self._reconnect_flag = False
                self._connect_once()
                if not self.connected:
                    self.connection_changed.emit(False, "OFFLINE")
                    # While disconnected, check every 2.5s if a USB dongle was plugged in
                    for i in range(30):
                        if not self._running or self._reconnect_flag:
                            break
                        if i == 15:
                            dongles = detect_mesh_dongles()
                            ch341 = next((d for d in dongles if d["type"] == "ch341_lora"), None)
                            if ch341 and ch341["usb_id"] != self._last_ch341_usb_id:
                                self._auto_detect_dongle(force_restart=True)
                                break
                            elif ch341 and self.mode == "tcp" and self.host in ("127.0.0.1", "localhost") and not _tcp_port_open("127.0.0.1", self.port):
                                self._auto_detect_dongle(force_restart=True)
                                break
                            elif dongles and not ch341 and self.mode == "tcp" and self.host in ("127.0.0.1", "localhost") and not _tcp_port_open("127.0.0.1", self.port):
                                self._auto_detect_dongle(force_restart=False)
                                break
                        time.sleep(0.1)
                    continue

                last_sync = time.time()
                last_usb_check = time.time()
                while self._running and self.connected and not self._reconnect_flag:
                    try:
                        action, kwargs = self._cmd_q.get(timeout=0.25)
                        if action == "_stop":
                            break
                        self._handle_command(action, kwargs)
                    except queue.Empty:
                        pass
                    now = time.time()
                    if now - last_sync >= 5.0:
                        last_sync = now
                        self._emit_nodes_and_info(only_nodes=True)
                    if now - last_usb_check >= 2.5:
                        last_usb_check = now
                        dongles = detect_mesh_dongles()
                        ch341 = next((d for d in dongles if d["type"] == "ch341_lora"), None)
                        if ch341:
                            self.dongle_detected.emit(ch341["label"])
                            if self._last_ch341_usb_id and ch341["usb_id"] != self._last_ch341_usb_id:
                                # USB dongle was replugged!
                                self._last_ch341_usb_id = ch341["usb_id"]
                                if self.mode == "tcp" and self.host in ("127.0.0.1", "localhost"):
                                    self._auto_detect_req = True
                                    self._reconnect_flag = True
                                    break
                            self._last_ch341_usb_id = ch341["usb_id"]
                        elif dongles:
                            self.dongle_detected.emit(dongles[0]["label"])
                        else:
                            self.dongle_detected.emit("No USB LoRa dongle detected")

                self._close_iface()
                if self._running:
                    self.connection_changed.emit(False, "LINKING")
                    time.sleep(0.4)
        finally:
            self._close_iface()
            self._unsubscribe_pubsub()

    def _connect_once(self) -> None:
        self._close_iface()
        target = f"{self.host}:{self.port}" if self.mode == "tcp" else (self.serial_dev or "auto-serial")
        self.status_message.emit("info", f"Connecting to Meshtastic ({self.mode.upper()} {target})...")
        try:
            if self.mode == "tcp":
                self.iface = meshtastic.tcp_interface.TCPInterface(
                    hostname=self.host, portNumber=int(self.port), timeout=15
                )
            else:
                dev = self.serial_dev.strip() or None
                self.iface = meshtastic.serial_interface.SerialInterface(devPath=dev)
            self.connected = True
            self.connection_changed.emit(True, f"{self.mode.upper()}://{target}")
            self._emit_nodes_and_info(only_nodes=False)
            self.status_message.emit("ok", f"Linked to radio via {self.mode.upper()}://{target}")
        except Exception as exc:
            self.connected = False
            self.iface = None
            self.status_message.emit("err", f"Radio connect failed ({target}): {exc}")

    def _emit_nodes_and_info(self, only_nodes: bool = False) -> None:
        if not self.iface or not self.connected:
            return
        try:
            nodes_out: dict[str, dict[str, Any]] = {}
            my_info = getattr(self.iface, "myInfo", None)
            if my_info is not None:
                self.my_node_num = int(getattr(my_info, "my_node_num", 0) or 0)
                if self.my_node_num:
                    self.my_node_id = _node_num_to_id(self.my_node_num)

            raw_nodes = getattr(self.iface, "nodes", None) or {}
            for nid, nd in list(raw_nodes.items()):
                user = nd.get("user") or {}
                pos = nd.get("position") or {}
                metrics = nd.get("deviceMetrics") or {}
                lat = pos.get("latitude")
                lon = pos.get("longitude")
                if lat is None and pos.get("latitudeI"):
                    lat = pos["latitudeI"] * 1e-7
                if lon is None and pos.get("longitudeI"):
                    lon = pos["longitudeI"] * 1e-7
                if lat == 0 and lon == 0:
                    lat, lon = None, None
                nodes_out[str(nid)] = {
                    "id": str(nid),
                    "num": nd.get("num"),
                    "long_name": user.get("longName") or str(nid),
                    "short_name": user.get("shortName") or str(nid)[-4:],
                    "hw_model": user.get("hwModel") or "UNKNOWN",
                    "role": user.get("role") or "CLIENT",
                    "snr": nd.get("snr"),
                    "rssi": nd.get("rssi"),
                    "hops_away": nd.get("hopsAway"),
                    "last_heard": nd.get("lastHeard"),
                    "battery": metrics.get("batteryLevel"),
                    "voltage": metrics.get("voltage"),
                    "ch_util": metrics.get("channelUtilization"),
                    "air_util": metrics.get("airUtilTx"),
                    "lat": lat,
                    "lon": lon,
                    "alt": pos.get("altitude"),
                    "via_mqtt": bool(nd.get("viaMqtt", False)),
                    "is_local": str(nid) == self.my_node_id,
                }
            self.nodes_updated.emit(nodes_out)

            if only_nodes:
                return

            local_node = getattr(self.iface, "localNode", None)
            meta = getattr(self.iface, "metadata", None)
            region_str = "US"
            preset_str = "LONG_FAST"
            hop_limit = 3
            tx_power = 22
            tx_enabled = True
            channel_num = 0
            role_str = "CLIENT"
            channels_list: list[dict[str, Any]] = []

            if local_node is not None:
                lc = getattr(local_node, "localConfig", None)
                if lc is not None:
                    lora = getattr(lc, "lora", None)
                    if lora is not None:
                        try:
                            region_str = config_pb2.Config.LoRaConfig.RegionCode.Name(lora.region)
                        except Exception:
                            pass
                        try:
                            preset_str = config_pb2.Config.LoRaConfig.ModemPreset.Name(lora.modem_preset)
                        except Exception:
                            pass
                        hop_limit = int(getattr(lora, "hop_limit", 3) or 3)
                        tx_power = int(getattr(lora, "tx_power", 0) or 0)
                        tx_enabled = bool(getattr(lora, "tx_enabled", True))
                        channel_num = int(getattr(lora, "channel_num", 0) or 0)
                    dev_cfg = getattr(lc, "device", None)
                    if dev_cfg is not None:
                        try:
                            role_str = config_pb2.Config.DeviceConfig.Role.Name(dev_cfg.role)
                        except Exception:
                            pass

                raw_chs = getattr(local_node, "channels", None) or []
                ch0_uplink = False
                ch0_downlink = False
                for idx, ch in enumerate(raw_chs):
                    role_val = int(getattr(ch, "role", 0))
                    role_name = channel_pb2.Channel.Role.Name(role_val)
                    settings = getattr(ch, "settings", None)
                    ch_name = getattr(settings, "name", "") if settings else ""
                    psk_b = getattr(settings, "psk", b"") if settings else b""
                    up = bool(getattr(settings, "uplink_enabled", False)) if settings else False
                    dn = bool(getattr(settings, "downlink_enabled", False)) if settings else False
                    if idx == 0:
                        ch0_uplink = up
                        ch0_downlink = dn
                    if role_name == "PRIMARY" and not ch_name:
                        ch_name = preset_str.replace("_", " ").title().replace(" ", "")
                    channels_list.append(
                        {
                            "index": idx,
                            "role": role_name,
                            "name": ch_name or f"CH-{idx}",
                            "raw_name": getattr(settings, "name", "") if settings else "",
                            "psk_b64": base64.b64encode(psk_b).decode("ascii") if psk_b else "",
                            "uplink_enabled": up,
                            "downlink_enabled": dn,
                        }
                    )

                mc = getattr(local_node, "moduleConfig", None)
                if mc is not None and hasattr(mc, "mqtt"):
                    mq = mc.mqtt
                    self.mqtt_config_updated.emit(
                        {
                            "enabled": bool(getattr(mq, "enabled", False)),
                            "address": str(getattr(mq, "address", "") or "mqtt.meshtastic.org"),
                            "username": str(getattr(mq, "username", "") or "meshdev"),
                            "password": str(getattr(mq, "password", "") or "large4cats"),
                            "root": str(getattr(mq, "root", "") or "msh/US"),
                            "encryption_enabled": bool(getattr(mq, "encryption_enabled", True)),
                            "tls_enabled": bool(getattr(mq, "tls_enabled", False)),
                            "proxy_to_client_enabled": bool(getattr(mq, "proxy_to_client_enabled", False)),
                            "map_reporting_enabled": bool(getattr(mq, "map_reporting_enabled", False)),
                            "ch0_uplink": ch0_uplink,
                            "ch0_downlink": ch0_downlink,
                        }
                    )

            me = nodes_out.get(self.my_node_id, {})
            info = {
                "my_node_id": self.my_node_id or "UNKNOWN",
                "my_node_num": self.my_node_num,
                "long_name": me.get("long_name", "Local Node"),
                "short_name": me.get("short_name", "NODE"),
                "hw_model": getattr(meta, "hw_model", None) or me.get("hw_model", "PORTDUINO"),
                "firmware": getattr(meta, "firmware_version", "") or "",
                "region": region_str,
                "freq_label": REGION_DEFAULT_FREQ.get(region_str, "LoRa ISM"),
                "modem_preset": preset_str,
                "hop_limit": hop_limit,
                "tx_power": tx_power,
                "tx_enabled": tx_enabled,
                "channel_num": channel_num,
                "role": role_str,
            }
            self.radio_info_updated.emit(info)
            if channels_list:
                self.channels_updated.emit(channels_list)
        except Exception as exc:
            self.status_message.emit("warn", f"NodeDB sync warning: {exc}")

    # Pubsub callbacks (invoked from meshtastic reader thread)
    def _on_connection_established(self, interface: Any = None, topic: Any = None) -> None:
        if interface is self.iface:
            self.connected = True
            self._emit_nodes_and_info(only_nodes=False)

    def _on_connection_lost(self, interface: Any = None, topic: Any = None) -> None:
        if interface is self.iface:
            self.connected = False
            self.connection_changed.emit(False, "LINK LOST")
            self.status_message.emit("err", "Lost connection to Meshtastic daemon — reconnecting...")

    def _on_node_updated(self, node: Any = None, interface: Any = None) -> None:
        if interface is self.iface:
            self._emit_nodes_and_info(only_nodes=True)

    def _on_receive(self, packet: dict[str, Any], interface: Any = None) -> None:
        if interface is not self.iface:
            return
        try:
            now = time.time()
            from_id = str(packet.get("fromId") or _node_num_to_id(packet.get("from")))
            to_id = str(packet.get("toId") or _node_num_to_id(packet.get("to")))
            if to_id == "!ffffffff":
                to_id = "^all"
            ch = int(packet.get("channel", 0) or 0)
            pkt_id = packet.get("id")
            rssi = packet.get("rxRssi")
            snr = packet.get("rxSnr")
            hop_start = packet.get("hopStart")
            hop_limit = packet.get("hopLimit")
            hops = None
            if hop_start is not None and hop_limit is not None:
                hops = max(0, int(hop_start) - int(hop_limit))

            decoded = packet.get("decoded") or {}
            portnum = str(decoded.get("portnum") or ("ENCRYPTED" if packet.get("encrypted") else "UNKNOWN"))
            raw_bytes = decoded.get("payload")
            if not isinstance(raw_bytes, (bytes, bytearray)):
                raw_bytes = packet.get("encrypted") if isinstance(packet.get("encrypted"), (bytes, bytearray)) else b""
            raw_bytes = bytes(raw_bytes)

            pkt_record = {
                "ts": now,
                "packet_id": pkt_id,
                "from_id": from_id,
                "to_id": to_id,
                "channel": ch,
                "portnum": portnum,
                "hops": hops,
                "rssi": rssi,
                "snr": snr,
                "size": len(raw_bytes),
                "raw_hex": raw_bytes.hex(),
                "hex_dump": _format_hex_dump(raw_bytes),
                "decoded_json": json.dumps(_safe_jsonable(packet), indent=2),
            }
            self.packet_received.emit(pkt_record)

            # Text message handling
            if portnum == "TEXT_MESSAGE_APP":
                text = decoded.get("text")
                if text is None and raw_bytes:
                    text = raw_bytes.decode("utf-8", errors="replace")
                if text is not None:
                    is_broadcast = to_id in ("^all", "!ffffffff", "")
                    chat_key = f"ch:{ch}" if is_broadcast else f"dm:{from_id}"
                    self.message_received.emit(
                        {
                            "ts": now,
                            "chat_key": chat_key,
                            "direction": "rx",
                            "sender_id": from_id,
                            "to_id": to_id,
                            "channel": ch,
                            "text": str(text),
                            "rssi": rssi,
                            "snr": snr,
                            "hops": hops,
                            "packet_id": pkt_id,
                        }
                    )

            # Routing ACK/NAK handling
            elif portnum == "ROUTING_APP":
                routing = decoded.get("routing") or {}
                req_id = decoded.get("requestId")
                err_reason = routing.get("errorReason", "NONE")
                if req_id:
                    status = "ACK" if str(err_reason) in ("NONE", "0", "") else f"ERR:{err_reason}"
                    self.ack_received.emit(int(req_id), status)

            # Traceroute handling
            elif portnum == "TRACEROUTE_APP":
                tr = decoded.get("traceroute") or {}
                route = [_node_num_to_id(n) for n in (tr.get("route") or [])]
                snr_towards = [round(s / 4.0, 1) for s in (tr.get("snrTowards") or [])]
                route_back = [_node_num_to_id(n) for n in (tr.get("routeBack") or [])]
                snr_back = [round(s / 4.0, 1) for s in (tr.get("snrBack") or [])]
                hops_fwd = " -> ".join([self.my_node_id] + route + [from_id])
                hops_rev = " -> ".join([from_id] + route_back + [self.my_node_id])
                msg = (
                    f"TRACEROUTE {from_id}\n"
                    f"  FWD: {hops_fwd}  SNR: {snr_towards}\n"
                    f"  REV: {hops_rev}  SNR: {snr_back}"
                )
                self.traceroute_received.emit(msg)

            # Update node DB on position/nodeinfo/telemetry
            if portnum in ("POSITION_APP", "NODEINFO_APP", "TELEMETRY_APP"):
                self._emit_nodes_and_info(only_nodes=True)

        except Exception as exc:
            self.status_message.emit("warn", f"Packet decode warning: {exc}")

    # Active command execution
    def _handle_command(self, action: str, kw: dict[str, Any]) -> None:
        if not self.iface or not self.connected:
            self.status_message.emit("err", f"Cannot execute '{action}': radio offline")
            return
        try:
            if action == "send_text":
                text = kw["text"]
                dest = kw.get("destination", "^all")
                ch = int(kw.get("channel", 0))
                want_ack = bool(kw.get("want_ack", True))
                pkt = self.iface.sendText(
                    text,
                    destinationId=dest,
                    wantAck=want_ack,
                    channelIndex=ch,
                )
                pkt_id = getattr(pkt, "id", None) if pkt is not None else None
                chat_key = f"ch:{ch}" if dest == "^all" else f"dm:{dest}"
                self.message_received.emit(
                    {
                        "ts": time.time(),
                        "chat_key": chat_key,
                        "direction": "tx",
                        "sender_id": self.my_node_id or "LOCAL",
                        "to_id": dest,
                        "channel": ch,
                        "text": text,
                        "rssi": None,
                        "snr": None,
                        "hops": 0,
                        "packet_id": pkt_id,
                        "ack_status": "TX..." if want_ack else "SENT",
                    }
                )
                self.status_message.emit("ok", f"TX [{dest} ch{ch}]: {text[:40]}")

            elif action == "send_position":
                lat = float(kw["lat"])
                lon = float(kw["lon"])
                alt = int(round(float(kw.get("alt") or 0)))
                ch = int(kw.get("channel", 0))
                self.iface.sendPosition(
                    latitude=lat,
                    longitude=lon,
                    altitude=alt,
                    channelIndex=ch,
                )
                self.status_message.emit("ok", f"Broadcast GPS fix ({lat:.5f}, {lon:.5f}, {alt}m) on CH {ch}")

            elif action == "traceroute":
                dest = kw["destination"]
                hop_limit = int(kw.get("hop_limit", 3))
                self.status_message.emit("info", f"Sending traceroute to {dest} (max {hop_limit} hops)...")
                r = mesh_pb2.RouteDiscovery()
                self.iface.sendData(
                    r,
                    destinationId=dest,
                    portNum=portnums_pb2.PortNum.TRACEROUTE_APP,
                    wantResponse=True,
                    hopLimit=hop_limit,
                )

            elif action == "request_telemetry":
                dest = kw["destination"]
                self.iface.sendTelemetry(destinationId=dest, wantResponse=True)
                self.status_message.emit("info", f"Requested telemetry from {dest}")

            elif action == "request_position":
                dest = kw["destination"]
                self.iface.sendPosition(destinationId=dest, wantResponse=True)
                self.status_message.emit("info", f"Requested position from {dest}")

            elif action == "apply_lora_config":
                node = self.iface.localNode
                lora = node.localConfig.lora
                lora.region = config_pb2.Config.LoRaConfig.RegionCode.Value(kw["region"])
                lora.modem_preset = config_pb2.Config.LoRaConfig.ModemPreset.Value(kw["modem_preset"])
                lora.hop_limit = int(kw["hop_limit"])
                lora.tx_power = int(kw["tx_power"])
                lora.tx_enabled = bool(kw["tx_enabled"])
                lora.channel_num = int(kw.get("channel_num", 0))
                node.writeConfig("lora")
                self.status_message.emit(
                    "ok",
                    f"LoRa config written: {kw['region']} / {kw['modem_preset']} / {kw['tx_power']}dBm (node may reboot)",
                )
                time.sleep(1.5)
                self._emit_nodes_and_info(only_nodes=False)

            elif action == "apply_identity":
                node = self.iface.localNode
                long_name = str(kw.get("long_name", "")).strip()
                short_name = str(kw.get("short_name", "")).strip()[:4]
                if long_name or short_name:
                    node.setOwner(
                        long_name=long_name if long_name else None,
                        short_name=short_name if short_name else None,
                    )
                    # Immediately reflect updated names in local NodeDB cache
                    raw_nodes = getattr(self.iface, "nodes", None)
                    if isinstance(raw_nodes, dict) and self.my_node_id in raw_nodes:
                        usr = raw_nodes[self.my_node_id].setdefault("user", {})
                        if long_name:
                            usr["longName"] = long_name
                        if short_name:
                            usr["shortName"] = short_name

                role_name = kw.get("role")
                role_changed = False
                if role_name and role_name in ROLE_NAMES:
                    new_role_val = config_pb2.Config.DeviceConfig.Role.Value(role_name)
                    cur_role_val = getattr(node.localConfig.device, "role", None)
                    if cur_role_val != new_role_val:
                        node.localConfig.device.role = new_role_val
                        node.writeConfig("device")
                        role_changed = True

                msg = f"Saved identity: {long_name or '(unchanged)'} [{short_name or '----'}]"
                if role_changed:
                    msg += f" ({role_name} — node rebooting)"
                self.status_message.emit("ok", msg)
                self._emit_nodes_and_info(only_nodes=False)

            elif action == "apply_channel":
                idx = int(kw["index"])
                name = kw.get("name", "")
                psk_b64 = kw.get("psk_b64", "").strip()
                role_name = kw.get("role", "SECONDARY" if idx > 0 else "PRIMARY")
                node = self.iface.localNode
                ch = node.channels[idx]
                ch.role = channel_pb2.Channel.Role.Value(role_name)
                ch.settings.name = name
                if psk_b64:
                    ch.settings.psk = base64.b64decode(psk_b64)
                else:
                    ch.settings.psk = b""
                node.writeChannel(idx)
                self.status_message.emit("ok", f"Updated channel #{idx} ({name or 'Default'})")
                time.sleep(0.8)
                self._emit_nodes_and_info(only_nodes=False)

            elif action == "apply_mqtt_config":
                node = self.iface.localNode
                mq = node.moduleConfig.mqtt
                mq.enabled = bool(kw.get("enabled", False))
                mq.address = str(kw.get("address", "mqtt.meshtastic.org")).strip()
                mq.username = str(kw.get("username", "meshdev")).strip()
                mq.password = str(kw.get("password", "large4cats"))
                mq.root = str(kw.get("root", "msh/US")).strip() or "msh/US"
                mq.encryption_enabled = bool(kw.get("encryption_enabled", True))
                mq.tls_enabled = bool(kw.get("tls_enabled", False))
                mq.proxy_to_client_enabled = False
                mq.map_reporting_enabled = bool(kw.get("map_reporting_enabled", False))
                node.writeConfig("mqtt")

                # Ensure LoRa OK-to-MQTT flag matches when MQTT is enabled
                if mq.enabled:
                    lora = node.localConfig.lora
                    if not getattr(lora, "config_ok_to_mqtt", False) or getattr(lora, "ignore_mqtt", False):
                        lora.config_ok_to_mqtt = True
                        lora.ignore_mqtt = False
                        node.writeConfig("lora")

                # Update primary channel uplink/downlink so LoRa <-> Wi-Fi MQTT bridging works
                if node.channels:
                    ch0 = node.channels[0]
                    ch0.settings.uplink_enabled = bool(kw.get("ch0_uplink", False))
                    ch0.settings.downlink_enabled = bool(kw.get("ch0_downlink", False))
                    if getattr(ch0.settings.module_settings, "position_precision", 0) == 0:
                        ch0.settings.module_settings.position_precision = 14
                    node.writeChannel(0)

                state_s = "ENABLED" if mq.enabled else "DISABLED"
                self.status_message.emit(
                    "ok",
                    f"MQTT-over-Wi-Fi {state_s} ({mq.address} / {mq.root} | UP:{kw.get('ch0_uplink')} DN:{kw.get('ch0_downlink')})",
                )
                time.sleep(1.0)
                self._emit_nodes_and_info(only_nodes=False)

            elif action == "set_offgrid_mode":
                offgrid = bool(kw.get("offgrid", False))
                node = self.iface.localNode
                mq = node.moduleConfig.mqtt
                lora = node.localConfig.lora

                if offgrid:
                    mq.enabled = False
                    node.writeConfig("mqtt")
                    lora.ignore_mqtt = True
                    lora.config_ok_to_mqtt = False
                    node.writeConfig("lora")
                    if node.channels:
                        ch0 = node.channels[0]
                        ch0.settings.uplink_enabled = False
                        ch0.settings.downlink_enabled = False
                        node.writeChannel(0)
                    self.status_message.emit(
                        "warn", "OFF-GRID RF ONLY: MQTT disabled, pure LoRa radio mode active"
                    )
                else:
                    mq.enabled = True
                    if kw.get("address"):
                        mq.address = str(kw["address"]).strip()
                    if kw.get("root"):
                        mq.root = str(kw["root"]).strip()
                    if kw.get("username"):
                        mq.username = str(kw["username"]).strip()
                    if kw.get("password"):
                        mq.password = str(kw["password"])
                    mq.encryption_enabled = bool(kw.get("encryption_enabled", True))
                    mq.tls_enabled = bool(kw.get("tls_enabled", False))
                    mq.proxy_to_client_enabled = False
                    node.writeConfig("mqtt")
                    lora.ignore_mqtt = False
                    lora.config_ok_to_mqtt = True
                    node.writeConfig("lora")
                    if node.channels:
                        ch0 = node.channels[0]
                        ch0.settings.uplink_enabled = bool(kw.get("ch0_uplink", True))
                        ch0.settings.downlink_enabled = bool(kw.get("ch0_downlink", True))
                        if getattr(ch0.settings.module_settings, "position_precision", 0) == 0:
                            ch0.settings.module_settings.position_precision = 14
                        node.writeChannel(0)
                    self.status_message.emit(
                        "ok", f"RF + WI-FI MODE: MQTT bridge active ({mq.address} / {mq.root})"
                    )
                time.sleep(0.8)
                self._emit_nodes_and_info(only_nodes=False)

            elif action == "sync":
                self._emit_nodes_and_info(only_nodes=False)

        except Exception as exc:
            self.status_message.emit("err", f"Command '{action}' failed: {exc}")


def generate_random_psk_b64() -> str:
    return base64.b64encode(os.urandom(32)).decode("ascii")
