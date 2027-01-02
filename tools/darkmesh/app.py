#!/usr/bin/env python3
"""DARKMESH v2 — Cyberdeck Meshtastic & GNSS Tactical Console for uConsole."""

from __future__ import annotations

import html
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ai_worker import DEFAULT_SYSTEM_PROMPT, ShadowAiWorker
from config_store import ProfileStore
from gps_worker import GpsState, GpsWorker, format_dms, haversine_km_bearing
from holo_globe import HoloGlobeWidget
from map_widget import TacticalMapWidget
from mesh_worker import (
    PRESET_NAMES,
    REGION_NAMES,
    ROLE_NAMES,
    MeshWorker,
    generate_random_psk_b64,
)
from sky_worker import SkyWorker
from sound_fx import CyberSoundFX
from spectral_widget import NodeSigilWidget, SpectralCoreWidget
from storage import MeshStorage
from theme import COLORS, THEMES, apply_theme_palette
from widgets import (
    GnssSkyplotWidget,
    RfSparklineWidget,
    SnrBarGraphWidget,
    TacticalRadarWidget,
)
from wifi_worker import WifiStatus, WifiWorker


APP_DIR = Path(__file__).resolve().parent


def _fmt_time(ts: float | None) -> str:
    if not ts:
        return "--:--:--"
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def _fmt_age(ts: float | None) -> str:
    if not ts:
        return "never"
    diff = max(0, int(time.time() - ts))
    if diff < 60:
        return f"{diff}s"
    if diff < 3600:
        return f"{diff // 60}m"
    if diff < 86400:
        return f"{diff // 3600}h"
    return f"{diff // 86400}d"


def _signal_bars(snr: float | None, rssi: int | None = None) -> str:
    if snr is None and rssi is None:
        return "····"
    if snr is not None:
        if snr >= 6.0:
            return "▂▄▆█"
        if snr >= 0.0:
            return "▂▄▆·"
        if snr >= -7.0:
            return "▂▄··"
        return "▂···"
    if rssi is not None:
        if rssi >= -85:
            return "▂▄▆█"
        if rssi >= -100:
            return "▂▄▆·"
        if rssi >= -115:
            return "▂▄··"
        return "▂···"
    return "····"


def _wifi_bars(sig: int) -> str:
    if sig >= 75:
        return "▂▄▆█"
    if sig >= 50:
        return "▂▄▆·"
    if sig >= 25:
        return "▂▄··"
    return "▂···"


def _set_pill(lbl: QLabel, state: str, text: str) -> None:
    lbl.setText(text)
    lbl.setProperty("pill", state)
    lbl.style().unpolish(lbl)
    lbl.style().polish(lbl)


class DarkMeshWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DARKMESH v2  //  Tactical Meshtastic + GNSS")
        self.setMinimumSize(640, 440)
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.resize(min(avail.width(), 1260), min(avail.height() - 28, 650))
        else:
            self.resize(1240, 640)

        icon_png = APP_DIR / "darkmesh.png"
        icon_svg = APP_DIR / "darkmesh.svg"
        if icon_png.exists():
            self.setWindowIcon(QIcon(str(icon_png)))
        elif icon_svg.exists():
            self.setWindowIcon(QIcon(str(icon_svg)))

        self.profiles = ProfileStore()
        self.storage = MeshStorage()
        self.gps_state = GpsState()
        self.wifi_status = WifiStatus()
        self.wifi_networks: list[dict[str, Any]] = []
        self.lan_mesh_nodes: list[dict[str, Any]] = []
        self.nodes: dict[str, dict[str, Any]] = {}
        self.channels: list[dict[str, Any]] = [
            {"index": 0, "role": "PRIMARY", "name": "LongFast", "raw_name": "", "psk_b64": "AQ=="}
        ]
        self.radio_info: dict[str, Any] = {
            "my_node_id": "CONNECTING",
            "long_name": str(self.profiles.get("long_name") or "Local Node"),
            "short_name": str(self.profiles.get("short_name") or "----"),
            "region": str(self.profiles.get("region") or "US"),
            "freq_label": "906.875 MHz",
            "modem_preset": str(self.profiles.get("modem_preset") or "LONG_FAST"),
            "hop_limit": int(self.profiles.get("hop_limit", 3)),
            "tx_power": int(self.profiles.get("tx_power", 22)),
            "tx_enabled": bool(self.profiles.get("tx_enabled", True)),
            "channel_num": int(self.profiles.get("channel_num", 0)),
            "role": str(self.profiles.get("role") or "CLIENT"),
        }
        self.current_chat_key = "ch:0"
        self.unread_counts: dict[str, int] = {}
        self.selected_node_id = ""
        self.packets: list[dict[str, Any]] = []
        self.rx_count = 0
        self.tx_count = 0
        self.wiretap_paused = False
        self.gnss_raw_paused = False
        self._loading_profile = False
        self.offgrid_mode = bool(self.profiles.get("offgrid_mode", False))
        self.sky_overlay_enabled = bool(self.profiles.get("sky_overlay", True))
        self.aircraft_list: list[dict[str, Any]] = []
        self.iss_info: dict[str, Any] | None = None
        self.sfx = CyberSoundFX(enabled=bool(self.profiles.get("sfx_enabled", True)))
        self._known_node_ids: set[str] = set()
        self._initial_nodes_loaded = False

        # Apply saved theme immediately
        self._apply_theme(str(self.profiles.get("theme", "darksec")), save=False)

        self._build_ui()
        self._bind_shortcuts()
        self._apply_profile_to_ui()
        self._load_initial_history()

        # Start background workers with saved profile hardware settings
        self.gps_worker = GpsWorker(
            gpsd_host=str(self.profiles.get("gpsd_host", "127.0.0.1")),
            gpsd_port=int(self.profiles.get("gpsd_port", 2947)),
            serial_fallback=str(self.profiles.get("gps_serial", "/dev/ttyUSB0")),
            wifi_fallback_enabled=(False if self.offgrid_mode else bool(self.profiles.get("wifi_loc_fallback", True))),
        )
        self._sync_fixed_pin_to_worker()
        self.gps_worker.state_updated.connect(self._on_gps_updated)
        self.gps_worker.raw_line.connect(self._on_gps_raw)
        self.gps_worker.status_message.connect(self._set_status)
        self.gps_worker.start()

        self.wifi_worker = WifiWorker()
        self.wifi_worker.status_updated.connect(self._on_wifi_status_updated)
        self.wifi_worker.networks_scanned.connect(self._on_wifi_networks_scanned)
        self.wifi_worker.lan_nodes_found.connect(self._on_lan_nodes_found)
        self.wifi_worker.action_feedback.connect(self._set_status)
        self.wifi_worker.start()

        self.sky_worker = SkyWorker(enabled=self.sky_overlay_enabled, dist_nm=65)
        self.sky_worker.set_offgrid(self.offgrid_mode)
        if self.profiles.get("map_lat") is not None and self.profiles.get("map_lon") is not None:
            self.sky_worker.set_center(float(self.profiles.get("map_lat")), float(self.profiles.get("map_lon")))
        self.sky_worker.sky_updated.connect(self._on_sky_updated)
        self.sky_worker.start()

        self.ai_worker = ShadowAiWorker(
            base_url=str(self.profiles.get("ai_url", "http://127.0.0.1:11434")),
            model=str(self.profiles.get("ai_model", "qwen2.5:0.5b")),
            system_prompt=str(self.profiles.get("ai_system_prompt", DEFAULT_SYSTEM_PROMPT)),
        )
        self.ai_worker.cooldown_secs = float(self.profiles.get("ai_cooldown", 15))
        self.ai_worker.status_changed.connect(self._on_ai_status_changed)
        self.ai_worker.thinking_changed.connect(self._on_ai_thinking_changed)
        self.ai_worker.reply_ready.connect(self._on_ai_reply_ready)
        self.ai_worker.log_event.connect(self._on_ai_log)
        self.ai_worker.start()

        self.mesh_worker = MeshWorker(
            mode=str(self.profiles.get("mesh_mode", "tcp")),
            host=str(self.profiles.get("mesh_host", "127.0.0.1")),
            port=int(self.profiles.get("mesh_port", 4403)),
            serial_dev=str(self.profiles.get("mesh_serial", "")),
        )
        self.mesh_worker.connection_changed.connect(self._on_mesh_conn_changed)
        self.mesh_worker.dongle_detected.connect(self._on_dongle_detected)
        self.mesh_worker.radio_info_updated.connect(self._on_radio_info_updated)
        self.mesh_worker.mqtt_config_updated.connect(self._on_mqtt_config_updated)
        self.mesh_worker.nodes_updated.connect(self._on_nodes_updated)
        self.mesh_worker.channels_updated.connect(self._on_channels_updated)
        self.mesh_worker.message_received.connect(self._on_message_received)
        self.mesh_worker.ack_received.connect(self._on_ack_received)
        self.mesh_worker.packet_received.connect(self._on_packet_received)
        self.mesh_worker.traceroute_received.connect(self._on_traceroute_received)
        self.mesh_worker.status_message.connect(self._set_status)
        self.mesh_worker.start()

        self._ui_timer = QTimer(self)
        self._ui_timer.timeout.connect(self._on_tick)
        self._ui_timer.start(1000)

    # ------------------------------------------------------------ Theme & Profile
    def _apply_theme(self, theme_key: str, save: bool = True) -> None:
        qss = apply_theme_palette(theme_key)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(qss)
        if save:
            self.profiles.set("theme", theme_key)
        # Repaint custom QPainter widgets if already built
        for attr in ("tactical_map", "radar", "holo_globe", "spectral_core", "node_sigil", "skyplot", "snr_bars", "rf_sparkline"):
            wdg = getattr(self, attr, None)
            if wdg is not None:
                wdg.update()

    def _sync_fixed_pin_to_worker(self) -> None:
        fl = str(self.profiles.get("fixed_lat", "")).strip()
        fn = str(self.profiles.get("fixed_lon", "")).strip()
        if fl and fn:
            try:
                self.gps_worker.set_fixed_location(float(fl), float(fn))
                return
            except Exception:
                pass
        self.gps_worker.set_fixed_location(None, None)

    def _apply_profile_to_ui(self) -> None:
        self._loading_profile = True
        try:
            p = self.profiles.active()
            self.lbl_rail_profile.setText(self.profiles.active_name[:8].upper())

            # Profile & Theme selectors
            self.cfg_profile_combo.blockSignals(True)
            self.cfg_profile_combo.clear()
            self.cfg_profile_combo.addItems(self.profiles.profile_names())
            self.cfg_profile_combo.setCurrentText(self.profiles.active_name)
            self.cfg_profile_combo.blockSignals(False)

            theme_key = str(p.get("theme", "darksec"))
            self.cfg_theme_combo.blockSignals(True)
            idx_t = self.cfg_theme_combo.findData(theme_key)
            if idx_t >= 0:
                self.cfg_theme_combo.setCurrentIndex(idx_t)
            self.cfg_theme_combo.blockSignals(False)
            self._apply_theme(theme_key, save=False)

            # UI prefs
            self.offgrid_mode = bool(p.get("offgrid_mode", False))
            self._sync_offgrid_button()
            self.tactical_map.set_offline_mode(self.offgrid_mode)
            sfx_on = bool(p.get("sfx_enabled", True))
            self.sfx.set_enabled(sfx_on)
            self._sync_sfx_button()
            self._refresh_macro_bar()
            self.chk_want_ack.setChecked(bool(p.get("want_ack", True)))
            self.wt_port_filter.setCurrentText(str(p.get("wiretap_filter", "ALL")))
            self.chk_wifi_loc.setChecked(bool(p.get("wifi_loc_fallback", True)))
            self.input_fix_lat.setText(str(p.get("fixed_lat", "")))
            self.input_fix_lon.setText(str(p.get("fixed_lon", "")))

            # Map & Radar prefs
            self.sky_overlay_enabled = bool(p.get("sky_overlay", True))
            self.btn_sky_toggle.blockSignals(True)
            self.btn_sky_toggle.setChecked(self.sky_overlay_enabled)
            self.btn_sky_toggle.blockSignals(False)
            self._set_map_mode(str(p.get("map_mode", "dark")), save=False)
            self._set_radar_range(float(p.get("radar_range_km", 10.0)), save=False)
            self.chk_sweep.setChecked(bool(p.get("radar_sweep", True)))
            if p.get("map_lat") is not None and p.get("map_lon") is not None:
                self.tactical_map.center_on(float(p["map_lat"]), float(p["map_lon"]), zoom=int(p.get("map_zoom", 11)))

            # Radio & Identity prefs
            reg = str(p.get("region", "US"))
            if reg in REGION_NAMES:
                self.cfg_region.setCurrentText(reg)
            pre = str(p.get("modem_preset", "LONG_FAST"))
            if pre in PRESET_NAMES:
                self.cfg_preset.setCurrentText(pre)
            self.cfg_hops.setValue(int(p.get("hop_limit", 3)))
            self.cfg_tx_power.setValue(int(p.get("tx_power", 22)))
            self.cfg_slot.setValue(int(p.get("channel_num", 0)))
            self.cfg_tx_enabled.setChecked(bool(p.get("tx_enabled", True)))
            if p.get("long_name"):
                self.cfg_long_name.setText(str(p["long_name"]))
            if p.get("short_name"):
                self.cfg_short_name.setText(str(p["short_name"]))
            role = str(p.get("role", "CLIENT"))
            if role in ROLE_NAMES:
                self.cfg_role.setCurrentText(role)

            # Hardware prefs
            self.cfg_mesh_mode.setCurrentText(str(p.get("mesh_mode", "tcp")))
            self.cfg_mesh_host.setText(str(p.get("mesh_host", "127.0.0.1")))
            self.cfg_mesh_port.setValue(int(p.get("mesh_port", 4403)))
            self.cfg_mesh_serial.setText(str(p.get("mesh_serial", "")))
            self.cfg_gpsd_host.setText(str(p.get("gpsd_host", "127.0.0.1")))
            self.cfg_gps_serial.setText(str(p.get("gps_serial", "/dev/ttyUSB0")))

            # MQTT prefs
            self.mqtt_enabled.setChecked(bool(p.get("mqtt_enabled", False)))
            self.mqtt_address.setText(str(p.get("mqtt_address", "mqtt.meshtastic.org")))
            self.mqtt_root.setText(str(p.get("mqtt_root", "msh/US")))
            self.mqtt_user.setText(str(p.get("mqtt_user", "meshdev")))
            self.mqtt_pass.setText(str(p.get("mqtt_pass", "large4cats")))
            self.mqtt_ch0_up.setChecked(bool(p.get("mqtt_ch0_up", True)))
            self.mqtt_ch0_dn.setChecked(bool(p.get("mqtt_ch0_dn", True)))
            self.mqtt_enc.setChecked(bool(p.get("mqtt_enc", True)))
            self.mqtt_tls.setChecked(bool(p.get("mqtt_tls", False)))
            self.mqtt_map.setChecked(bool(p.get("mqtt_map", False)))

            # SHADOW AI prefs
            ai_on = bool(p.get("ai_enabled", False))
            self.ai_chk_enable.setChecked(ai_on)
            self.btn_ai_quick.blockSignals(True)
            self.btn_ai_quick.setChecked(ai_on)
            self.btn_ai_quick.setText("AI AUTO-REPLY: ON" if ai_on else "AI AUTO-REPLY: OFF")
            self.btn_ai_quick.blockSignals(False)
            scope_key = str(p.get("ai_scope", "dm_and_ch"))
            sidx = self.ai_scope_combo.findData(scope_key)
            if sidx >= 0:
                self.ai_scope_combo.setCurrentIndex(sidx)
            self.ai_trigger_input.setText(str(p.get("ai_trigger", "@ai")))
            self.ai_url_input.setText(str(p.get("ai_url", "http://127.0.0.1:11434")))
            self.ai_cooldown_spin.setValue(int(p.get("ai_cooldown", 15)))
            self.ai_sys_prompt.setPlainText(str(p.get("ai_system_prompt", DEFAULT_SYSTEM_PROMPT)))
            saved_model = str(p.get("ai_model", "qwen2.5:0.5b"))
            if self.ai_model_combo.findText(saved_model) < 0 and saved_model:
                self.ai_model_combo.addItem(saved_model)
            self.ai_model_combo.setCurrentText(saved_model)

            # Last active page
            last_tab = max(0, min(7, int(p.get("last_tab", 0))))
            self._switch_page(last_tab, save=False)
        finally:
            self._loading_profile = False

    # ------------------------------------------------------------------ UI Build
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        outer.addWidget(self._build_header())

        mid = QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)

        mid.addWidget(self._build_cyber_rail())

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_comms_page())     # 0
        self.pages.addWidget(self._build_nodes_page())     # 1
        self.pages.addWidget(self._build_map_page())       # 2
        self.pages.addWidget(self._build_gnss_page())      # 3
        self.pages.addWidget(self._build_wiretap_page())   # 4
        self.pages.addWidget(self._build_spectral_page())  # 5
        self.pages.addWidget(self._build_wifi_page())      # 6
        self.pages.addWidget(self._build_config_page())    # 7

        page_wrap = QWidget()
        pwl = QVBoxLayout(page_wrap)
        pwl.setContentsMargins(6, 5, 6, 5)
        pwl.setSpacing(0)
        pwl.addWidget(self.pages, 1)
        mid.addWidget(page_wrap, 1)

        outer.addLayout(mid, 1)
        outer.addWidget(self._build_footer())

    def _build_cyber_rail(self) -> QFrame:
        rail = QFrame()
        rail.setObjectName("cyberRail")
        rail.setFixedWidth(68)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(0, 6, 0, 6)
        lay.setSpacing(2)

        # Custom glowing emblem at top of rail
        logo = QLabel()
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet("background: transparent; padding-bottom: 4px;")
        icon_png = APP_DIR / "darkmesh.png"
        if icon_png.exists():
            pm = QPixmap(str(icon_png)).scaled(
                36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            logo.setPixmap(pm)
        else:
            logo.setText("◈")
        lay.addWidget(logo)

        self.rail_group = QButtonGroup(self)
        self.rail_group.setExclusive(True)
        self.rail_buttons: list[QPushButton] = []

        items = [
            ("◈\nCOMMS", "Encrypted Mesh Chat (Ctrl+1)"),
            ("◉\nNODES", "Mesh Directory & Cyber-Sigils (Ctrl+2)"),
            ("⊕\nMAP", "Map, 3D Holo-Globe, SKY-MESH & Radar (Ctrl+3)"),
            ("◎\nGNSS", "USB GPS & Wi-Fi Location (Ctrl+4)"),
            ("▤\nTAP", "Live Packet Wiretap (Ctrl+5)"),
            ("✦\nCORE", "Spectral Core RF Visualizer & Matrix Rain (Ctrl+6)"),
            ("⚡\nWIFI", "uConsole Wi-Fi, mDNS & MQTT (Ctrl+7)"),
            ("⚙\nCFG", "Profiles, Themes & Radio Config (Ctrl+8)"),
        ]
        for idx, (text, tip) in enumerate(items):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setProperty("rail", True)
            b.setToolTip(tip)
            b.setMinimumHeight(44)
            b.clicked.connect(lambda _c, i=idx: self._switch_page(i))
            self.rail_group.addButton(b, idx)
            self.rail_buttons.append(b)
            lay.addWidget(b)

        lay.addStretch(1)

        self.lbl_rail_profile = QLabel("DEFAULT")
        self.lbl_rail_profile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_rail_profile.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9px; background: transparent;")
        self.lbl_rail_profile.setToolTip("Active operator profile (switch in CFG)")
        lay.addWidget(self.lbl_rail_profile)

        self.btn_sfx = QPushButton("♪\nSFX")
        self.btn_sfx.setCheckable(True)
        self.btn_sfx.setProperty("rail", True)
        self.btn_sfx.setToolTip("Toggle cyberdeck sound FX (mute/unmute)")
        self.btn_sfx.clicked.connect(self._toggle_sfx)
        lay.addWidget(self.btn_sfx)

        btn_full = QPushButton("▣\nFULL")
        btn_full.setProperty("rail", True)
        btn_full.setToolTip("Toggle fullscreen (F11)")
        btn_full.clicked.connect(self._toggle_fullscreen)
        lay.addWidget(btn_full)
        return rail

    def _switch_page(self, idx: int, save: bool = True) -> None:
        idx = max(0, min(7, int(idx)))
        self.pages.setCurrentIndex(idx)
        if 0 <= idx < len(self.rail_buttons):
            self.rail_buttons[idx].setChecked(True)
        if save and not self._loading_profile:
            self.profiles.set("last_tab", idx)

    def _build_header(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("hudHeader")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 5, 10, 5)
        lay.setSpacing(6)

        title = QLabel("DARKMESH")
        title.setObjectName("brandTitle")
        ver = QLabel("// v3")
        ver.setObjectName("brandVer")
        lay.addWidget(title)
        lay.addWidget(ver)
        lay.addSpacing(6)

        self.pill_link = QLabel("● RF ...")
        _set_pill(self.pill_link, "warn", "● RF ...")
        self.pill_freq = QLabel("US · 906.875")
        _set_pill(self.pill_freq, "info", "US · 906.875")

        self.btn_node_id = QPushButton("---- ✎")
        self.btn_node_id.setObjectName("callsignBtn")
        self.btn_node_id.setToolTip("Click to edit your Meshtastic Long Name & Short Name")
        self.btn_node_id.clicked.connect(self._open_rename_dialog)

        self.pill_gps = QLabel("● LOC ...")
        _set_pill(self.pill_gps, "warn", "● LOC ...")
        self.pill_wifi = QLabel("● WIFI ...")
        _set_pill(self.pill_wifi, "info", "● WIFI ...")

        for p in (self.pill_link, self.pill_freq, self.btn_node_id, self.pill_gps, self.pill_wifi):
            lay.addWidget(p)

        lay.addStretch(1)

        self.btn_offgrid = QPushButton("RF + WIFI")
        self.btn_offgrid.setCheckable(True)
        self.btn_offgrid.setToolTip(
            "Toggle between pure OFF-GRID LoRa RF ONLY (no Wi-Fi/MQTT/internet) and RF + WI-FI hybrid mode"
        )
        self.btn_offgrid.clicked.connect(self._toggle_offgrid_mode)

        self.btn_detect = QPushButton("⟳ DETECT")
        self.btn_detect.setObjectName("cyanBtn")
        self.btn_detect.setToolTip("Auto-detect & connect USB Meshtastic dongle")
        self.btn_detect.clicked.connect(self._auto_detect_dongle)

        self.btn_tx_gps = QPushButton("⊕ TX POS")
        self.btn_tx_gps.setObjectName("primaryBtn")
        self.btn_tx_gps.setToolTip("Broadcast active position to the mesh (Ctrl+G)")
        self.btn_tx_gps.clicked.connect(self._broadcast_gps_position)

        lay.addWidget(self.btn_offgrid)
        lay.addWidget(self.btn_detect)
        lay.addWidget(self.btn_tx_gps)
        return bar

    def _build_footer(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("hudFooter")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 3, 10, 3)
        lay.setSpacing(12)

        self.lbl_status = QLabel("[BOOT] DARKMESH v2 online.")
        self.lbl_status.setStyleSheet(f"color: {COLORS['cyan']}; background: transparent;")
        lay.addWidget(self.lbl_status, 1)

        self.lbl_counters = QLabel("RX 0  ·  TX 0  ·  NODES 0")
        self.lbl_counters.setObjectName("dimLabel")
        lay.addWidget(self.lbl_counters)

        self.lbl_clock = QLabel("00:00:00 UTC")
        self.lbl_clock.setStyleSheet(f"color: {COLORS['crimson_soft']}; font-weight: bold; background: transparent;")
        lay.addWidget(self.lbl_clock)
        return bar

    # ------------------------------------------------------------ Page 0: COMMS
    def _build_comms_page(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(splitter)

        left = QFrame()
        left.setObjectName("panelCard")
        left.setMinimumWidth(185)
        left.setMaximumWidth(265)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(7, 7, 7, 7)
        ll.setSpacing(5)

        lbl_ch = QLabel("CHANNELS")
        lbl_ch.setObjectName("sectionTitle")
        ll.addWidget(lbl_ch)

        self.list_channels = QListWidget()
        self.list_channels.setMaximumHeight(145)
        self.list_channels.itemClicked.connect(self._on_chat_selected)
        ll.addWidget(self.list_channels)

        lbl_dm = QLabel("DIRECT NODES")
        lbl_dm.setObjectName("sectionTitle")
        ll.addWidget(lbl_dm)

        self.dm_search = QLineEdit()
        self.dm_search.setPlaceholderText("Filter nodes...")
        self.dm_search.textChanged.connect(self._refresh_chat_lists)
        ll.addWidget(self.dm_search)

        self.list_dms = QListWidget()
        self.list_dms.itemClicked.connect(self._on_chat_selected)
        ll.addWidget(self.list_dms, 1)

        splitter.addWidget(left)

        right = QFrame()
        right.setObjectName("panelCardAccent")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 7, 8, 7)
        rl.setSpacing(6)

        hdr = QHBoxLayout()
        self.lbl_chat_header = QLabel("#0 LONGFAST  //  ENCRYPTED MESH BROADCAST")
        self.lbl_chat_header.setObjectName("sectionTitle")
        hdr.addWidget(self.lbl_chat_header, 1)

        self.chk_want_ack = QCheckBox("REQ ACK")
        self.chk_want_ack.toggled.connect(lambda v: not self._loading_profile and self.profiles.set("want_ack", v))
        hdr.addWidget(self.chk_want_ack)

        btn_clear_view = QPushButton("CLEAR")
        btn_clear_view.clicked.connect(lambda: self.chat_view.clear())
        hdr.addWidget(btn_clear_view)
        rl.addLayout(hdr)

        self.chat_view = QTextBrowser()
        self.chat_view.setOpenExternalLinks(False)
        rl.addWidget(self.chat_view, 1)

        # Tactical Quick-Macro Bar
        macro_row = QHBoxLayout()
        macro_row.setSpacing(4)
        lbl_m = QLabel("MACROS:")
        lbl_m.setObjectName("dimLabel")
        macro_row.addWidget(lbl_m)
        self.macro_buttons: list[QPushButton] = []
        for mi in range(4):
            mb = QPushButton(f"M{mi + 1}")
            mb.clicked.connect(lambda _c, idx=mi: self._trigger_macro(idx))
            macro_row.addWidget(mb)
            self.macro_buttons.append(mb)
        macro_row.addStretch(1)
        btn_edit_macros = QPushButton("⚙ EDIT")
        btn_edit_macros.setToolTip("Customize tactical quick-macros and watchword alerts")
        btn_edit_macros.clicked.connect(self._open_macros_dialog)
        macro_row.addWidget(btn_edit_macros)
        rl.addLayout(macro_row)

        tx_bar = QHBoxLayout()
        tx_bar.setSpacing(5)

        btn_ins_gps = QPushButton("+LOC")
        btn_ins_gps.setObjectName("cyanBtn")
        btn_ins_gps.setToolTip("Insert active coordinates & Maidenhead grid")
        btn_ins_gps.clicked.connect(self._insert_gps_into_chat)
        tx_bar.addWidget(btn_ins_gps)

        self.input_msg = QLineEdit()
        self.input_msg.setPlaceholderText("Transmit encrypted LoRa payload... (Enter to send)")
        self.input_msg.setMaxLength(225)
        self.input_msg.returnPressed.connect(self._send_chat_message)
        tx_bar.addWidget(self.input_msg, 1)

        self.lbl_char_cnt = QLabel("0/225")
        self.lbl_char_cnt.setObjectName("dimLabel")
        self.input_msg.textChanged.connect(lambda t: self.lbl_char_cnt.setText(f"{len(t)}/225"))
        tx_bar.addWidget(self.lbl_char_cnt)

        btn_send = QPushButton("SEND ▸")
        btn_send.setObjectName("primaryBtn")
        btn_send.clicked.connect(self._send_chat_message)
        tx_bar.addWidget(btn_send)

        rl.addLayout(tx_bar)
        splitter.addWidget(right)
        splitter.setSizes([230, 950])
        return w

    # ------------------------------------------------------------ Page 1: NODES
    def _build_nodes_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        # Top Mesh KPI Strip
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(6)

        def make_kpi(title: str, card_id: str, metric_id: str) -> tuple[QFrame, QLabel]:
            f = QFrame()
            f.setObjectName(card_id)
            fl = QHBoxLayout(f)
            fl.setContentsMargins(10, 5, 10, 5)
            t = QLabel(title)
            t.setObjectName("dimLabel")
            v = QLabel("0")
            v.setObjectName(metric_id)
            fl.addWidget(t)
            fl.addStretch(1)
            fl.addWidget(v)
            return f, v

        k1, self.kpi_total = make_kpi("TOTAL NODES", "kpiCard", "bigMetric")
        k2, self.kpi_direct = make_kpi("DIRECT 0-HOP", "kpiCardCrimson", "bigMetricCrimson")
        k3, self.kpi_gps = make_kpi("MAPPED GPS", "kpiCard", "bigMetric")
        k4, self.kpi_snr = make_kpi("BEST SNR", "kpiCardAmber", "bigMetricAmber")
        for k in (k1, k2, k3, k4):
            kpi_row.addWidget(k, 1)
        lay.addLayout(kpi_row)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(splitter, 1)

        left = QFrame()
        left.setObjectName("panelCard")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(7, 7, 7, 7)
        ll.setSpacing(5)

        flt_row = QHBoxLayout()
        self.node_filter = QLineEdit()
        self.node_filter.setPlaceholderText("Filter directory by callsign, node ID, hardware, or role...")
        self.node_filter.textChanged.connect(self._refresh_nodes_table)
        flt_row.addWidget(self.node_filter, 1)
        btn_sync = QPushButton("⟳ SYNC")
        btn_sync.clicked.connect(lambda: self.mesh_worker.enqueue("sync"))
        flt_row.addWidget(btn_sync)
        ll.addLayout(flt_row)

        cols = ["CALL", "LONG NAME", "NODE ID", "SIG", "SNR", "RSSI", "HOPS", "DIST", "BATT", "HEARD"]
        self.node_table = QTableWidget(0, len(cols))
        self.node_table.setHorizontalHeaderLabels(cols)
        self.node_table.setAlternatingRowColors(True)
        self.node_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.node_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.node_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.node_table.verticalHeader().setVisible(False)
        self.node_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.node_table.horizontalHeader().setStretchLastSection(True)
        for ci, cw in enumerate((56, 155, 88, 48, 52, 52, 44, 64, 48, 56)):
            self.node_table.setColumnWidth(ci, cw)
        self.node_table.itemSelectionChanged.connect(self._on_node_row_selected)
        ll.addWidget(self.node_table, 1)
        splitter.addWidget(left)

        right = QFrame()
        right.setObjectName("panelCardAccent")
        right.setMinimumWidth(250)
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 7, 8, 7)
        rl.setSpacing(5)

        self.lbl_dossier_title = QLabel("TARGET DOSSIER")
        self.lbl_dossier_title.setObjectName("sectionTitle")
        rl.addWidget(self.lbl_dossier_title)

        dos_top = QHBoxLayout()
        dos_top.setSpacing(6)
        self.node_sigil = NodeSigilWidget()
        self.node_sigil.setToolTip("Unique procedural cyber-sigil hashed from node ID / public key")
        dos_top.addWidget(self.node_sigil)

        self.node_detail = QPlainTextEdit()
        self.node_detail.setReadOnly(True)
        self.node_detail.setMaximumHeight(126)
        self.node_detail.setPlainText("Select any node in the directory to inspect telemetry & cyber-sigil.")
        dos_top.addWidget(self.node_detail, 1)
        rl.addLayout(dos_top)

        act_grid = QGridLayout()
        act_grid.setSpacing(4)
        for r, c, label, obj, fn in (
            (0, 0, "DIRECT MSG", "primaryBtn", self._open_dm_selected_node),
            (0, 1, "TRACEROUTE", "cyanBtn", self._traceroute_selected_node),
            (1, 0, "REQ POS", "", self._req_pos_selected_node),
            (1, 1, "REQ TELEM", "", self._req_telem_selected_node),
            (2, 0, "SHOW ON MAP", "", self._focus_radar_selected_node),
            (2, 1, "COPY ID", "", self._copy_selected_node_id),
        ):
            b = QPushButton(label)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(fn)
            act_grid.addWidget(b, r, c)
        rl.addLayout(act_grid)

        lbl_sig = QLabel("RF SIGNAL TELEMETRY")
        lbl_sig.setObjectName("sectionTitle")
        rl.addWidget(lbl_sig)
        self.rf_sparkline = RfSparklineWidget()
        rl.addWidget(self.rf_sparkline)

        lbl_tr = QLabel("TRACEROUTE LOG")
        lbl_tr.setObjectName("sectionTitle")
        rl.addWidget(lbl_tr)
        self.traceroute_log = QPlainTextEdit()
        self.traceroute_log.setReadOnly(True)
        self.traceroute_log.setPlaceholderText("Hop-by-hop traceroute responses...")
        rl.addWidget(self.traceroute_log, 1)

        splitter.addWidget(right)
        splitter.setSizes([820, 350])
        return w

    # ------------------------------------------------------------ Page 2: MAP
    def _build_map_page(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        scope_card = QFrame()
        scope_card.setObjectName("panelCard")
        sl = QVBoxLayout(scope_card)
        sl.setContentsMargins(5, 5, 5, 5)
        sl.setSpacing(5)

        mbar = QHBoxLayout()
        mbar.setSpacing(4)
        self._map_mode_btns: dict[str, QPushButton] = {}
        for key, lbl in (("dark", "DARK"), ("osm", "STREET"), ("sat", "SAT"), ("radar", "RADAR"), ("holo", "HOLO 3D")):
            b = QPushButton(lbl)
            b.setCheckable(True)
            b.clicked.connect(lambda _c, k=key: self._set_map_mode(k))
            mbar.addWidget(b)
            self._map_mode_btns[key] = b

        self.btn_sky_toggle = QPushButton("✈ SKY")
        self.btn_sky_toggle.setCheckable(True)
        self.btn_sky_toggle.setToolTip("Toggle SKY-MESH NORAD fusion (live ADS-B aircraft + ISS)")
        self.btn_sky_toggle.clicked.connect(self._toggle_sky_overlay)
        mbar.addWidget(self.btn_sky_toggle)

        mbar.addStretch(1)

        btn_zout = QPushButton("−")
        btn_zout.setMaximumWidth(28)
        btn_zout.clicked.connect(self._map_zoom_out)
        btn_zin = QPushButton("+")
        btn_zin.setMaximumWidth(28)
        btn_zin.clicked.connect(self._map_zoom_in)
        btn_center = QPushButton("⊕ ME")
        btn_center.setObjectName("cyanBtn")
        btn_center.clicked.connect(self._center_map_on_me)
        btn_fit = QPushButton("⤢ FIT")
        btn_fit.clicked.connect(self._fit_map_nodes)
        for b in (btn_zout, btn_zin, btn_center, btn_fit):
            mbar.addWidget(b)
        sl.addLayout(mbar)

        self.map_stack = QStackedWidget()
        self.tactical_map = TacticalMapWidget()
        self.tactical_map.node_clicked.connect(self._on_radar_node_clicked)
        self.radar = TacticalRadarWidget()
        self.radar.node_clicked.connect(self._on_radar_node_clicked)
        self.holo_globe = HoloGlobeWidget()
        self.holo_globe.node_clicked.connect(self._on_radar_node_clicked)
        self.map_stack.addWidget(self.tactical_map)
        self.map_stack.addWidget(self.radar)
        self.map_stack.addWidget(self.holo_globe)
        sl.addWidget(self.map_stack, 1)
        lay.addWidget(scope_card, 3)

        ctrl = QFrame()
        ctrl.setObjectName("panelCardAccent")
        ctrl.setMinimumWidth(240)
        ctrl.setMaximumWidth(315)
        cl = QVBoxLayout(ctrl)
        cl.setContentsMargins(7, 7, 7, 7)
        cl.setSpacing(5)

        self.radar_ctrl_box = QWidget()
        rcl = QVBoxLayout(self.radar_ctrl_box)
        rcl.setContentsMargins(0, 0, 0, 0)
        rcl.setSpacing(4)
        lbl_rng = QLabel("RADAR RANGE")
        lbl_rng.setObjectName("sectionTitle")
        rcl.addWidget(lbl_rng)

        rng_row = QHBoxLayout()
        rng_row.setSpacing(3)
        self._rng_buttons: list[tuple[float, QPushButton]] = []
        for km, label in ((0.5, "500m"), (2.0, "2km"), (10.0, "10km"), (50.0, "50km"), (200.0, "200k")):
            b = QPushButton(label)
            b.setCheckable(True)
            b.clicked.connect(lambda _c, k=km: self._set_radar_range(k))
            rng_row.addWidget(b)
            self._rng_buttons.append((km, b))
        rcl.addLayout(rng_row)

        self.chk_sweep = QCheckBox("SWEEP BEAM")
        self.chk_sweep.toggled.connect(self._on_radar_sweep_toggled)
        rcl.addWidget(self.chk_sweep)
        self.radar_ctrl_box.setVisible(False)
        cl.addWidget(self.radar_ctrl_box)

        lbl_own = QLabel("OWNSHIP POSITION")
        lbl_own.setObjectName("sectionTitle")
        cl.addWidget(lbl_own)

        self.lbl_radar_own = QPlainTextEdit()
        self.lbl_radar_own.setReadOnly(True)
        self.lbl_radar_own.setMaximumHeight(94)
        self.lbl_radar_own.setPlainText("Awaiting live GPS or uConsole Wi-Fi fix...")
        cl.addWidget(self.lbl_radar_own)

        btn_bcast = QPushButton("⊕ BROADCAST MY POSITION")
        btn_bcast.setObjectName("cyanBtn")
        btn_bcast.clicked.connect(self._broadcast_gps_position)
        cl.addWidget(btn_bcast)

        self.lbl_sky_status = QLabel("SKY-MESH: standby")
        self.lbl_sky_status.setObjectName("dimLabel")
        cl.addWidget(self.lbl_sky_status)

        lbl_tgt = QLabel("TARGET LOCK")
        lbl_tgt.setObjectName("sectionTitle")
        cl.addWidget(lbl_tgt)

        self.lbl_radar_target = QPlainTextEdit()
        self.lbl_radar_target.setReadOnly(True)
        self.lbl_radar_target.setPlainText("Click any node pin on the map to lock telemetry.")
        cl.addWidget(self.lbl_radar_target, 1)

        tgt_btns = QHBoxLayout()
        tgt_btns.setSpacing(4)
        b_dm = QPushButton("MSG")
        b_dm.setObjectName("primaryBtn")
        b_dm.clicked.connect(self._open_dm_selected_node)
        b_tr = QPushButton("TRACE")
        b_tr.setObjectName("cyanBtn")
        b_tr.clicked.connect(self._traceroute_selected_node)
        tgt_btns.addWidget(b_dm)
        tgt_btns.addWidget(b_tr)
        cl.addLayout(tgt_btns)
        lay.addWidget(ctrl, 1)
        return w

    # ------------------------------------------------------------ Page 3: GNSS
    def _build_gnss_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        cards_row = QHBoxLayout()
        cards_row.setSpacing(6)

        def make_card(title: str, card_id: str, big_id: str) -> tuple[QFrame, QLabel, QLabel]:
            f = QFrame()
            f.setObjectName(card_id)
            fl = QVBoxLayout(f)
            fl.setContentsMargins(9, 6, 9, 6)
            fl.setSpacing(1)
            t = QLabel(title)
            t.setObjectName("sectionTitle")
            m = QLabel("---")
            m.setObjectName(big_id)
            s = QLabel("---")
            s.setObjectName("dimLabel")
            fl.addWidget(t)
            fl.addWidget(m)
            fl.addWidget(s)
            return f, m, s

        c1, self.gps_m_fix, self.gps_s_fix = make_card("LOCATION SOURCE", "kpiCardCrimson", "bigMetricCrimson")
        c2, self.gps_m_coord, self.gps_s_coord = make_card("COORDINATES", "kpiCard", "bigMetric")
        c3, self.gps_m_kin, self.gps_s_kin = make_card("ALT / SPEED", "kpiCard", "bigMetric")
        c4, self.gps_m_dop, self.gps_s_dop = make_card("GRID / ACCURACY", "kpiCardAmber", "bigMetricAmber")
        for c in (c1, c2, c3, c4):
            cards_row.addWidget(c, 1)
        lay.addLayout(cards_row)

        fb_bar = QFrame()
        fb_bar.setObjectName("panelCard")
        fbl = QHBoxLayout(fb_bar)
        fbl.setContentsMargins(8, 5, 8, 5)
        fbl.setSpacing(6)

        self.chk_wifi_loc = QCheckBox("AUTO WIFI FALLBACK")
        self.chk_wifi_loc.toggled.connect(self._on_wifi_loc_fallback_toggled)
        fbl.addWidget(self.chk_wifi_loc)

        btn_ref = QPushButton("⟳ REFRESH")
        btn_ref.setObjectName("cyanBtn")
        btn_ref.clicked.connect(lambda: self.gps_worker.refresh_wifi_location(force=True))
        fbl.addWidget(btn_ref)

        fbl.addSpacing(6)
        fbl.addWidget(QLabel("FIXED PIN:"))
        self.input_fix_lat = QLineEdit()
        self.input_fix_lat.setPlaceholderText("Lat")
        self.input_fix_lat.setMaximumWidth(86)
        self.input_fix_lon = QLineEdit()
        self.input_fix_lon.setPlaceholderText("Lon")
        self.input_fix_lon.setMaximumWidth(86)
        btn_pin = QPushButton("PIN")
        btn_pin.setObjectName("primaryBtn")
        btn_pin.clicked.connect(self._apply_fixed_pin)
        btn_clr = QPushButton("CLR")
        btn_clr.clicked.connect(self._clear_fixed_pin)
        for wdg in (self.input_fix_lat, self.input_fix_lon, btn_pin, btn_clr):
            fbl.addWidget(wdg)
        fbl.addStretch(1)

        btn_push = QPushButton("⊕ PUSH TO MESH")
        btn_push.setObjectName("cyanBtn")
        btn_push.clicked.connect(self._broadcast_gps_position)
        fbl.addWidget(btn_push)
        lay.addWidget(fb_bar)

        mid = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(mid, 1)

        sky_card = QFrame()
        sky_card.setObjectName("panelCard")
        skyl = QVBoxLayout(sky_card)
        skyl.setContentsMargins(7, 7, 7, 7)
        lbl_sky = QLabel("SATELLITE SKYPLOT")
        lbl_sky.setObjectName("sectionTitle")
        skyl.addWidget(lbl_sky)
        self.skyplot = GnssSkyplotWidget()
        skyl.addWidget(self.skyplot, 1)
        mid.addWidget(sky_card)

        right_col = QFrame()
        right_col.setObjectName("panelCard")
        rcl = QVBoxLayout(right_col)
        rcl.setContentsMargins(7, 7, 7, 7)
        rcl.setSpacing(5)

        lbl_snr = QLabel("SATELLITE SIGNAL STRENGTH (C/N0 dB-Hz)")
        lbl_snr.setObjectName("sectionTitle")
        rcl.addWidget(lbl_snr)
        self.snr_bars = SnrBarGraphWidget()
        rcl.addWidget(self.snr_bars, 1)

        raw_hdr = QHBoxLayout()
        lbl_raw = QLabel("LIVE GPSD / NMEA STREAM")
        lbl_raw.setObjectName("sectionTitle")
        raw_hdr.addWidget(lbl_raw, 1)
        self.btn_pause_gps = QPushButton("PAUSE")
        self.btn_pause_gps.setCheckable(True)
        self.btn_pause_gps.toggled.connect(lambda v: setattr(self, "gnss_raw_paused", v))
        raw_hdr.addWidget(self.btn_pause_gps)
        rcl.addLayout(raw_hdr)

        self.gps_raw_log = QPlainTextEdit()
        self.gps_raw_log.setReadOnly(True)
        self.gps_raw_log.setMaximumBlockCount(120)
        rcl.addWidget(self.gps_raw_log, 1)

        mid.addWidget(right_col)
        mid.setSizes([350, 820])
        return w

    # ------------------------------------------------------------ Page 4: WIRETAP
    def _build_wiretap_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        bar = QFrame()
        bar.setObjectName("panelCard")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(8, 5, 8, 5)
        bl.setSpacing(6)
        bl.addWidget(QLabel("PORT:"))
        self.wt_port_filter = QComboBox()
        self.wt_port_filter.addItems(
            [
                "ALL",
                "TEXT_MESSAGE_APP",
                "POSITION_APP",
                "NODEINFO_APP",
                "TELEMETRY_APP",
                "TRACEROUTE_APP",
                "ROUTING_APP",
                "NEIGHBORINFO_APP",
                "ENCRYPTED",
            ]
        )
        self.wt_port_filter.currentTextChanged.connect(self._on_wiretap_filter_changed)
        bl.addWidget(self.wt_port_filter)

        self.wt_search = QLineEdit()
        self.wt_search.setPlaceholderText("Search packet from/to/payload...")
        self.wt_search.textChanged.connect(self._refresh_wiretap_table)
        bl.addWidget(self.wt_search, 1)

        self.btn_wt_pause = QPushButton("PAUSE")
        self.btn_wt_pause.setCheckable(True)
        self.btn_wt_pause.toggled.connect(lambda v: setattr(self, "wiretap_paused", v))
        bl.addWidget(self.btn_wt_pause)

        btn_clr = QPushButton("CLEAR")
        btn_clr.clicked.connect(self._clear_wiretap)
        bl.addWidget(btn_clr)

        btn_exp = QPushButton("EXPORT JSON")
        btn_exp.setObjectName("cyanBtn")
        btn_exp.clicked.connect(self._export_packets)
        bl.addWidget(btn_exp)
        lay.addWidget(bar)

        vsplit = QSplitter(Qt.Orientation.Vertical)
        lay.addWidget(vsplit, 1)

        cols = ["TIME", "FROM", "TO", "CH", "PORTNUM", "HOPS", "RSSI", "SNR", "BYTES"]
        self.wt_table = QTableWidget(0, len(cols))
        self.wt_table.setHorizontalHeaderLabels(cols)
        self.wt_table.setAlternatingRowColors(True)
        self.wt_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.wt_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.wt_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.wt_table.verticalHeader().setVisible(False)
        self.wt_table.horizontalHeader().setStretchLastSection(True)
        self.wt_table.itemSelectionChanged.connect(self._on_wiretap_selected)
        vsplit.addWidget(self.wt_table)

        hsplit = QSplitter(Qt.Orientation.Horizontal)
        self.wt_hex = QPlainTextEdit()
        self.wt_hex.setReadOnly(True)
        self.wt_hex.setPlaceholderText("Raw payload hex + ASCII dump...")
        self.wt_json = QPlainTextEdit()
        self.wt_json.setReadOnly(True)
        self.wt_json.setPlaceholderText("Decoded Meshtastic protobuf JSON...")
        hsplit.addWidget(self.wt_hex)
        hsplit.addWidget(self.wt_json)
        vsplit.addWidget(hsplit)
        vsplit.setSizes([280, 210])
        return w

    # ------------------------------------------------------------ Page 5: SPECTRAL CORE + SHADOW AI
    def _build_spectral_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)

        # Top mode switcher bar
        bar = QFrame()
        bar.setObjectName("panelCard")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(7, 4, 7, 4)
        bl.setSpacing(5)

        self.btn_core_matrix = QPushButton("✦ SPECTRAL MATRIX")
        self.btn_core_matrix.setCheckable(True)
        self.btn_core_matrix.setChecked(True)
        self.btn_core_matrix.clicked.connect(lambda: self._set_core_mode(0))

        self.btn_core_ai = QPushButton("◈ SHADOW AI (OFFLINE LLM)")
        self.btn_core_ai.setCheckable(True)
        self.btn_core_ai.clicked.connect(lambda: self._set_core_mode(1))

        bl.addWidget(self.btn_core_matrix)
        bl.addWidget(self.btn_core_ai)
        bl.addStretch(1)

        self.pill_ai_state = QLabel("● AI: PROBING...")
        _set_pill(self.pill_ai_state, "info", "● AI: PROBING...")
        bl.addWidget(self.pill_ai_state)

        self.btn_ai_quick = QPushButton("AI AUTO-REPLY: OFF")
        self.btn_ai_quick.setCheckable(True)
        self.btn_ai_quick.setToolTip("Toggle automatic offline Ollama responses to @ai mesh messages")
        self.btn_ai_quick.clicked.connect(self._toggle_ai_quick)
        bl.addWidget(self.btn_ai_quick)
        lay.addWidget(bar)

        self.core_stack = QStackedWidget()

        # Subpage 0: Living Spectral RF Matrix
        mcard = QFrame()
        mcard.setObjectName("panelCardAccent")
        mcl = QVBoxLayout(mcard)
        mcl.setContentsMargins(4, 4, 4, 4)
        self.spectral_core = SpectralCoreWidget()
        mcl.addWidget(self.spectral_core, 1)
        self.core_stack.addWidget(mcard)

        # Subpage 1: SHADOW AI Offline Neural Relay Console
        ai_wrap = QWidget()
        ail = QHBoxLayout(ai_wrap)
        ail.setContentsMargins(0, 0, 0, 0)
        ail.setSpacing(6)

        # Left: Neural transcript + local prompt tester
        ai_left = QFrame()
        ai_left.setObjectName("panelCardAccent")
        allay = QVBoxLayout(ai_left)
        allay.setContentsMargins(8, 7, 8, 7)
        allay.setSpacing(5)

        ahdr = QHBoxLayout()
        lbl_at = QLabel("SHADOW AI  //  OFFLINE NEURAL RELAY CONSOLE")
        lbl_at.setObjectName("sectionTitle")
        ahdr.addWidget(lbl_at, 1)
        self.lbl_ai_thinking = QLabel("STANDBY")
        self.lbl_ai_thinking.setObjectName("dimLabel")
        ahdr.addWidget(self.lbl_ai_thinking)
        btn_clr_ai = QPushButton("CLEAR")
        btn_clr_ai.clicked.connect(lambda: self.ai_log_view.clear())
        ahdr.addWidget(btn_clr_ai)
        allay.addLayout(ahdr)

        self.ai_log_view = QTextBrowser()
        self.ai_log_view.setOpenExternalLinks(False)
        self.ai_log_view.setHtml(
            f"<div style='color:{COLORS['text_muted']};padding:14px;'>"
            f"◈ SHADOW AI READY — 100% OFFLINE LOCAL OLLAMA ENGINE ◈<br>"
            f"<span style='font-size:10px;'>Ask anything locally below, or enable AUTO-REPLY so nearby LoRa nodes can query <b>@ai &lt;question&gt;</b> over pure RF.</span></div>"
        )
        allay.addWidget(self.ai_log_view, 1)

        aprompt = QHBoxLayout()
        aprompt.setSpacing(5)
        self.ai_local_input = QLineEdit()
        self.ai_local_input.setPlaceholderText("Ask SHADOW AI offline... (Enter = local test)")
        self.ai_local_input.returnPressed.connect(lambda: self._run_local_ai_prompt(broadcast=False))
        btn_ask_local = QPushButton("ASK OFFLINE")
        btn_ask_local.setObjectName("cyanBtn")
        btn_ask_local.clicked.connect(lambda: self._run_local_ai_prompt(broadcast=False))
        btn_ask_tx = QPushButton("ASK + TX MESH")
        btn_ask_tx.setObjectName("primaryBtn")
        btn_ask_tx.setToolTip("Generate an offline AI answer and transmit it to the active chat channel/DM")
        btn_ask_tx.clicked.connect(lambda: self._run_local_ai_prompt(broadcast=True))
        aprompt.addWidget(self.ai_local_input, 1)
        aprompt.addWidget(btn_ask_local)
        aprompt.addWidget(btn_ask_tx)
        allay.addLayout(aprompt)
        ail.addWidget(ai_left, 3)

        # Right: SHADOW AI Config Card
        ai_right = QFrame()
        ai_right.setObjectName("panelCard")
        ai_right.setMinimumWidth(290)
        ai_right.setMaximumWidth(370)
        arl = QFormLayout(ai_right)
        arl.setAlignment(Qt.AlignmentFlag.AlignTop)
        arl.setContentsMargins(9, 8, 9, 8)
        arl.setSpacing(6)

        lbl_acfg = QLabel("NEURAL RELAY SETTINGS")
        lbl_acfg.setObjectName("sectionTitle")
        arl.addRow(lbl_acfg)

        self.ai_chk_enable = QCheckBox("Enable Auto-Reply on Mesh")
        self.ai_chk_enable.toggled.connect(self._on_ai_enable_chk)
        arl.addRow("", self.ai_chk_enable)

        self.ai_scope_combo = QComboBox()
        self.ai_scope_combo.addItem("DM + Channels (@ai)", "dm_and_ch")
        self.ai_scope_combo.addItem("DMs Only (@ai)", "dm_only")
        self.ai_scope_combo.addItem("All DMs (no prefix)", "all_dm")
        arl.addRow("Trigger Scope:", self.ai_scope_combo)

        trig_row = QHBoxLayout()
        self.ai_trigger_input = QLineEdit("@ai")
        self.ai_cooldown_spin = QSpinBox()
        self.ai_cooldown_spin.setRange(3, 300)
        self.ai_cooldown_spin.setSuffix("s cd")
        trig_row.addWidget(self.ai_trigger_input, 1)
        trig_row.addWidget(self.ai_cooldown_spin)
        arl.addRow("Prefix / CD:", trig_row)

        mod_row = QHBoxLayout()
        self.ai_model_combo = QComboBox()
        self.ai_model_combo.setEditable(True)
        btn_ref_mod = QPushButton("⟳")
        btn_ref_mod.setMaximumWidth(30)
        btn_ref_mod.setToolTip("Refresh local Ollama models")
        btn_ref_mod.clicked.connect(lambda: self.ai_worker.request_probe())
        mod_row.addWidget(self.ai_model_combo, 1)
        mod_row.addWidget(btn_ref_mod)
        arl.addRow("Ollama Model:", mod_row)

        self.ai_url_input = QLineEdit("http://127.0.0.1:11434")
        arl.addRow("Ollama URL:", self.ai_url_input)

        self.ai_sys_prompt = QPlainTextEdit()
        self.ai_sys_prompt.setMaximumHeight(95)
        arl.addRow("Persona:", self.ai_sys_prompt)

        btn_save_ai = QPushButton("SAVE AI CONFIG")
        btn_save_ai.setObjectName("primaryBtn")
        btn_save_ai.clicked.connect(self._save_ai_config)
        arl.addRow(btn_save_ai)

        ail.addWidget(ai_right, 2)
        self.core_stack.addWidget(ai_wrap)
        lay.addWidget(self.core_stack, 1)
        return w

    # ------------------------------------------------------------ Page 5: WIFI
    def _build_wifi_page(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        lay.addWidget(splitter)

        left = QFrame()
        left.setObjectName("panelCardAccent")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(8, 7, 8, 7)
        ll.setSpacing(6)

        whdr = QHBoxLayout()
        lbl_w = QLabel("uCONSOLE WI-FI INTERFACE")
        lbl_w.setObjectName("sectionTitle")
        whdr.addWidget(lbl_w, 1)
        self.lbl_wifi_wan = QLabel("WAN: ...")
        _set_pill(self.lbl_wifi_wan, "info", "WAN: ...")
        whdr.addWidget(self.lbl_wifi_wan)
        ll.addLayout(whdr)

        self.wifi_sig_bar = QProgressBar()
        self.wifi_sig_bar.setRange(0, 100)
        self.wifi_sig_bar.setValue(0)
        self.wifi_sig_bar.setFormat("SIGNAL: %p%")
        ll.addWidget(self.wifi_sig_bar)

        self.lbl_wifi_summary = QPlainTextEdit()
        self.lbl_wifi_summary.setReadOnly(True)
        self.lbl_wifi_summary.setMaximumHeight(74)
        self.lbl_wifi_summary.setPlainText("Probing uConsole Wi-Fi interface...")
        ll.addWidget(self.lbl_wifi_summary)

        w_btns = QHBoxLayout()
        btn_scan = QPushButton("⟳ SCAN")
        btn_scan.setObjectName("cyanBtn")
        btn_scan.clicked.connect(lambda: self.wifi_worker.enqueue("scan_wifi"))
        btn_conn = QPushButton("CONNECT")
        btn_conn.setObjectName("primaryBtn")
        btn_conn.clicked.connect(self._connect_selected_wifi)
        btn_disc = QPushButton("DISCONNECT")
        btn_disc.clicked.connect(
            lambda: self.wifi_worker.enqueue("disconnect_wifi", device=self.wifi_status.device)
        )
        for b in (btn_scan, btn_conn, btn_disc):
            w_btns.addWidget(b)
        ll.addLayout(w_btns)

        wcols = ["ACT", "SSID", "BARS", "SIG", "SECURITY", "CH", "BSSID"]
        self.wifi_table = QTableWidget(0, len(wcols))
        self.wifi_table.setHorizontalHeaderLabels(wcols)
        self.wifi_table.setAlternatingRowColors(True)
        self.wifi_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.wifi_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.wifi_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.wifi_table.verticalHeader().setVisible(False)
        self.wifi_table.horizontalHeader().setStretchLastSection(True)
        for ci, cw in enumerate((34, 150, 46, 44, 72, 34, 118)):
            self.wifi_table.setColumnWidth(ci, cw)
        self.wifi_table.cellDoubleClicked.connect(lambda _r, _c: self._connect_selected_wifi())
        ll.addWidget(self.wifi_table, 1)
        splitter.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(6)

        lan_card = QFrame()
        lan_card.setObjectName("panelCard")
        lcl = QVBoxLayout(lan_card)
        lcl.setContentsMargins(8, 7, 8, 7)
        lcl.setSpacing(5)

        lhdr = QHBoxLayout()
        lbl_lan = QLabel("MESHTASTIC LAN NODES (mDNS)")
        lbl_lan.setObjectName("sectionTitle")
        lhdr.addWidget(lbl_lan, 1)
        btn_lscan = QPushButton("⟳ LAN")
        btn_lscan.setObjectName("cyanBtn")
        btn_lscan.clicked.connect(lambda: self.wifi_worker.enqueue("scan_lan_mesh"))
        btn_lconn = QPushButton("CONNECT")
        btn_lconn.setObjectName("primaryBtn")
        btn_lconn.clicked.connect(self._connect_selected_lan_node)
        btn_local = QPushButton("USB LOCAL")
        btn_local.clicked.connect(self._connect_local_meshtasticd)
        for b in (btn_lscan, btn_lconn, btn_local):
            lhdr.addWidget(b)
        lcl.addLayout(lhdr)

        self.lan_table = QTableWidget(0, 4)
        self.lan_table.setHorizontalHeaderLabels(["NODE", "CALL", "IP ADDRESS", "PORT"])
        self.lan_table.setAlternatingRowColors(True)
        self.lan_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.lan_table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.lan_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.lan_table.verticalHeader().setVisible(False)
        self.lan_table.horizontalHeader().setStretchLastSection(True)
        self.lan_table.setMaximumHeight(130)
        self.lan_table.cellDoubleClicked.connect(lambda _r, _c: self._connect_selected_lan_node())
        lcl.addWidget(self.lan_table)
        rl.addWidget(lan_card)

        mq_card = QGroupBox("MESHTASTIC MQTT-OVER-WI-FI BRIDGE")
        mq_lay = QFormLayout(mq_card)
        mq_lay.setSpacing(5)

        self.mqtt_enabled = QCheckBox("Enable MQTT Bridge via uConsole Wi-Fi")
        mq_lay.addRow("", self.mqtt_enabled)

        self.mqtt_address = QLineEdit()
        mq_lay.addRow("Server:", self.mqtt_address)

        self.mqtt_root = QLineEdit()
        mq_lay.addRow("Root Topic:", self.mqtt_root)

        cred_row = QHBoxLayout()
        self.mqtt_user = QLineEdit()
        self.mqtt_pass = QLineEdit()
        self.mqtt_pass.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        cred_row.addWidget(self.mqtt_user, 1)
        cred_row.addWidget(self.mqtt_pass, 1)
        mq_lay.addRow("User / Pass:", cred_row)

        opt1 = QHBoxLayout()
        self.mqtt_ch0_up = QCheckBox("CH0 Uplink")
        self.mqtt_ch0_dn = QCheckBox("CH0 Downlink")
        self.mqtt_enc = QCheckBox("Encrypt")
        opt1.addWidget(self.mqtt_ch0_up)
        opt1.addWidget(self.mqtt_ch0_dn)
        opt1.addWidget(self.mqtt_enc)
        mq_lay.addRow("Bridge:", opt1)

        opt2 = QHBoxLayout()
        self.mqtt_tls = QCheckBox("TLS")
        self.mqtt_map = QCheckBox("Map Reporting")
        opt2.addWidget(self.mqtt_tls)
        opt2.addWidget(self.mqtt_map)
        opt2.addStretch(1)
        mq_lay.addRow("Options:", opt2)

        btn_mqtt = QPushButton("SAVE + APPLY MQTT BRIDGE")
        btn_mqtt.setObjectName("primaryBtn")
        btn_mqtt.clicked.connect(self._apply_mqtt_config)
        mq_lay.addRow(btn_mqtt)
        rl.addWidget(mq_card, 1)

        splitter.addWidget(right)
        splitter.setSizes([575, 595])
        return w

    # ------------------------------------------------------------ Page 6: CFG / PROFILES
    def _build_config_page(self) -> QWidget:
        root_w = QWidget()
        root_l = QVBoxLayout(root_w)
        root_l.setContentsMargins(0, 0, 0, 0)
        root_l.setSpacing(6)

        # Top User Profile + Theme Switcher Bar
        prof_bar = QFrame()
        prof_bar.setObjectName("panelCardAccent")
        pl = QHBoxLayout(prof_bar)
        pl.setContentsMargins(8, 5, 8, 5)
        pl.setSpacing(6)

        lbl_p = QLabel("OPERATOR PROFILE:")
        lbl_p.setObjectName("sectionTitle")
        pl.addWidget(lbl_p)

        self.cfg_profile_combo = QComboBox()
        self.cfg_profile_combo.setMinimumWidth(130)
        self.cfg_profile_combo.currentTextChanged.connect(self._on_profile_selected)
        pl.addWidget(self.cfg_profile_combo)

        btn_new_p = QPushButton("+ NEW")
        btn_new_p.setObjectName("cyanBtn")
        btn_new_p.clicked.connect(self._create_new_profile)
        btn_del_p = QPushButton("DEL")
        btn_del_p.clicked.connect(self._delete_current_profile)
        btn_push_p = QPushButton("SYNC PROFILE -> RADIO")
        btn_push_p.setObjectName("primaryBtn")
        btn_push_p.setToolTip("Push this profile's saved identity, LoRa region/preset, and MQTT settings to the connected dongle")
        btn_push_p.clicked.connect(self._push_profile_to_radio)
        pl.addWidget(btn_new_p)
        pl.addWidget(btn_del_p)
        pl.addWidget(btn_push_p)

        pl.addStretch(1)

        lbl_t = QLabel("THEME:")
        lbl_t.setObjectName("sectionTitle")
        pl.addWidget(lbl_t)

        self.cfg_theme_combo = QComboBox()
        for k, td in THEMES.items():
            self.cfg_theme_combo.addItem(td["label"], k)
        self.cfg_theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        pl.addWidget(self.cfg_theme_combo)

        root_l.addWidget(prof_bar)

        # 2x2 Settings Grid
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        container = QWidget()
        grid = QGridLayout(container)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)

        # 1. LoRa Radio
        g_lora = QGroupBox("LORA RADIO + REGION")
        fl = QFormLayout(g_lora)
        fl.setSpacing(4)

        self.cfg_region = QComboBox()
        self.cfg_region.addItems(REGION_NAMES)
        fl.addRow("Region:", self.cfg_region)

        self.cfg_preset = QComboBox()
        self.cfg_preset.addItems(PRESET_NAMES)
        fl.addRow("Preset:", self.cfg_preset)

        hp_row = QHBoxLayout()
        self.cfg_hops = QSpinBox()
        self.cfg_hops.setRange(0, 7)
        self.cfg_hops.setPrefix("Hops ")
        self.cfg_tx_power = QSpinBox()
        self.cfg_tx_power.setRange(0, 30)
        self.cfg_tx_power.setSuffix(" dBm")
        self.cfg_slot = QSpinBox()
        self.cfg_slot.setRange(0, 104)
        self.cfg_slot.setPrefix("Slot ")
        hp_row.addWidget(self.cfg_hops)
        hp_row.addWidget(self.cfg_tx_power)
        hp_row.addWidget(self.cfg_slot)
        fl.addRow("RF Params:", hp_row)

        self.cfg_tx_enabled = QCheckBox("Enable RF Transmission (TX)")
        fl.addRow("", self.cfg_tx_enabled)

        btn_lora = QPushButton("SAVE + WRITE LORA CONFIG")
        btn_lora.setObjectName("primaryBtn")
        btn_lora.clicked.connect(self._apply_lora_config)
        fl.addRow(btn_lora)
        grid.addWidget(g_lora, 0, 0)

        # 2. Node Identity
        g_id = QGroupBox("NODE IDENTITY + ROLE")
        fi = QFormLayout(g_id)
        fi.setSpacing(4)

        self.cfg_long_name = QLineEdit()
        self.cfg_long_name.setMaxLength(39)
        self.cfg_long_name.setPlaceholderText("e.g. DarkSec uConsole")
        fi.addRow("Long Name:", self.cfg_long_name)

        self.cfg_short_name = QLineEdit()
        self.cfg_short_name.setMaxLength(4)
        self.cfg_short_name.setPlaceholderText("4 chars")
        fi.addRow("Short Name:", self.cfg_short_name)

        self.cfg_role = QComboBox()
        self.cfg_role.addItems(ROLE_NAMES)
        fi.addRow("Role:", self.cfg_role)

        btn_id = QPushButton("SAVE + APPLY IDENTITY")
        btn_id.setObjectName("cyanBtn")
        btn_id.clicked.connect(self._apply_identity)
        fi.addRow(btn_id)
        grid.addWidget(g_id, 0, 1)

        # 3. Channels
        g_ch = QGroupBox("ENCRYPTED CHANNELS (AES-256)")
        fc = QFormLayout(g_ch)
        fc.setSpacing(4)

        slot_row = QHBoxLayout()
        self.cfg_ch_idx = QComboBox()
        self.cfg_ch_idx.addItems([f"CH {i}" for i in range(8)])
        self.cfg_ch_idx.currentIndexChanged.connect(self._load_channel_into_editor)
        self.cfg_ch_role = QComboBox()
        self.cfg_ch_role.addItems(["PRIMARY", "SECONDARY", "DISABLED"])
        slot_row.addWidget(self.cfg_ch_idx)
        slot_row.addWidget(self.cfg_ch_role, 1)
        fc.addRow("Slot / Role:", slot_row)

        self.cfg_ch_name = QLineEdit()
        self.cfg_ch_name.setPlaceholderText("Empty = default preset name")
        fc.addRow("Name:", self.cfg_ch_name)

        psk_row = QHBoxLayout()
        self.cfg_ch_psk = QLineEdit()
        self.cfg_ch_psk.setPlaceholderText("Base64 key (AQ== = default)")
        btn_gen = QPushButton("GEN 256")
        btn_gen.setObjectName("cyanBtn")
        btn_gen.clicked.connect(lambda: self.cfg_ch_psk.setText(generate_random_psk_b64()))
        btn_def = QPushButton("DEF")
        btn_def.clicked.connect(lambda: self.cfg_ch_psk.setText("AQ=="))
        psk_row.addWidget(self.cfg_ch_psk, 1)
        psk_row.addWidget(btn_gen)
        psk_row.addWidget(btn_def)
        fc.addRow("PSK:", psk_row)

        btn_ch = QPushButton("WRITE CHANNEL")
        btn_ch.setObjectName("primaryBtn")
        btn_ch.clicked.connect(self._apply_channel)
        fc.addRow(btn_ch)
        grid.addWidget(g_ch, 1, 0)

        # 4. Hardware + USB Auto-Detect
        g_conn = QGroupBox("HARDWARE + USB AUTO-DETECT")
        fn = QFormLayout(g_conn)
        fn.setSpacing(4)

        self.lbl_dongle_hw = QLabel("Scanning USB bus...")
        self.lbl_dongle_hw.setStyleSheet(f"color: {COLORS['cyan']}; font-weight: bold;")
        fn.addRow("USB Dongle:", self.lbl_dongle_hw)

        mode_row = QHBoxLayout()
        self.cfg_mesh_mode = QComboBox()
        self.cfg_mesh_mode.addItems(["tcp", "serial"])
        self.cfg_mesh_host = QLineEdit()
        self.cfg_mesh_port = QSpinBox()
        self.cfg_mesh_port.setRange(1, 65535)
        self.cfg_mesh_port.setMaximumWidth(74)
        mode_row.addWidget(self.cfg_mesh_mode)
        mode_row.addWidget(self.cfg_mesh_host, 1)
        mode_row.addWidget(self.cfg_mesh_port)
        fn.addRow("Radio Link:", mode_row)

        self.cfg_mesh_serial = QLineEdit()
        self.cfg_mesh_serial.setPlaceholderText("Optional serial port (/dev/ttyACM0)")
        fn.addRow("Serial Dev:", self.cfg_mesh_serial)

        gps_row = QHBoxLayout()
        self.cfg_gpsd_host = QLineEdit()
        self.cfg_gps_serial = QLineEdit()
        gps_row.addWidget(self.cfg_gpsd_host, 1)
        gps_row.addWidget(self.cfg_gps_serial, 1)
        fn.addRow("GPSD / Dev:", gps_row)

        cbtns = QHBoxLayout()
        btn_auto = QPushButton("⟳ AUTO-DETECT")
        btn_auto.setObjectName("primaryBtn")
        btn_auto.clicked.connect(self._auto_detect_dongle)
        btn_save = QPushButton("SAVE + RECONNECT")
        btn_save.setObjectName("cyanBtn")
        btn_save.clicked.connect(self._save_connection_settings)
        cbtns.addWidget(btn_auto)
        cbtns.addWidget(btn_save)
        fn.addRow(cbtns)
        grid.addWidget(g_conn, 1, 1)

        grid.setRowStretch(2, 1)
        scroll.setWidget(container)
        root_l.addWidget(scroll, 1)
        return root_w

    # ------------------------------------------------------------ Shortcuts & Init
    def _bind_shortcuts(self) -> None:
        for i in range(8):
            QShortcut(QKeySequence(f"Ctrl+{i + 1}"), self, activated=lambda idx=i: self._switch_page(idx))
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence("Ctrl+G"), self, activated=self._broadcast_gps_position)

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showMaximized()
            self.profiles.set("fullscreen", False)
        else:
            self.showFullScreen()
            self.profiles.set("fullscreen", True)

    def _load_initial_history(self) -> None:
        self._refresh_chat_lists()
        self._render_current_chat()
        saved_pkts = self.storage.get_recent_packets(limit=120)
        for p in saved_pkts:
            raw_b = bytes.fromhex(p.get("raw_hex") or "") if p.get("raw_hex") else b""
            lines = []
            for off in range(0, len(raw_b), 16):
                chunk = raw_b[off : off + 16]
                hx = " ".join(f"{b:02x}" for b in chunk)
                ac = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
                lines.append(f"{off:04x}:  {hx:<47}  |{ac}|")
            p["size"] = len(raw_b)
            p["hex_dump"] = "\n".join(lines) if lines else "(no raw payload bytes)"
            self.packets.append(p)
        self._refresh_wiretap_table()

    # ------------------------------------------------------------ Profile Handlers
    def _on_profile_selected(self, name: str) -> None:
        if self._loading_profile or not name:
            return
        if self.profiles.switch_profile(name):
            self._apply_profile_to_ui()
            self._sync_fixed_pin_to_worker()
            self.gps_worker.set_wifi_fallback(bool(self.profiles.get("wifi_loc_fallback", True)))
            self.gps_worker.configure(
                str(self.profiles.get("gpsd_host", "127.0.0.1")),
                int(self.profiles.get("gpsd_port", 2947)),
                str(self.profiles.get("gps_serial", "/dev/ttyUSB0")),
            )
            self.mesh_worker.configure_connection(
                str(self.profiles.get("mesh_mode", "tcp")),
                str(self.profiles.get("mesh_host", "127.0.0.1")),
                int(self.profiles.get("mesh_port", 4403)),
                str(self.profiles.get("mesh_serial", "")),
            )
            self._set_status("ok", f"Switched to profile '{name}' (click SYNC PROFILE -> RADIO to push radio prefs)")

    def _create_new_profile(self) -> None:
        name, ok = QInputDialog.getText(self, "New Operator Profile", "Enter profile name (e.g. field, home, kali):")
        if not ok or not name.strip():
            return
        clean = name.strip()
        if not self.profiles.create_profile(clean, clone_current=True):
            self._set_status("warn", f"Profile '{clean}' already exists or is invalid")
            return
        self._apply_profile_to_ui()
        self._set_status("ok", f"Created & activated operator profile '{clean}'")

    def _delete_current_profile(self) -> None:
        cur = self.profiles.active_name
        if not self.profiles.delete_profile(cur):
            self._set_status("warn", "Cannot delete the only remaining profile")
            return
        self._apply_profile_to_ui()
        self._set_status("warn", f"Deleted profile '{cur}' — switched to '{self.profiles.active_name}'")

    def _push_profile_to_radio(self) -> None:
        p = self.profiles.active()
        if p.get("long_name") or p.get("short_name"):
            self.mesh_worker.enqueue(
                "apply_identity",
                long_name=str(p.get("long_name") or ""),
                short_name=str(p.get("short_name") or ""),
                role=str(p.get("role") or "CLIENT"),
            )
        self.mesh_worker.enqueue(
            "apply_lora_config",
            region=str(p.get("region") or "US"),
            modem_preset=str(p.get("modem_preset") or "LONG_FAST"),
            hop_limit=int(p.get("hop_limit", 3)),
            tx_power=int(p.get("tx_power", 22)),
            channel_num=int(p.get("channel_num", 0)),
            tx_enabled=bool(p.get("tx_enabled", True)),
        )
        self.mesh_worker.enqueue(
            "apply_mqtt_config",
            enabled=bool(p.get("mqtt_enabled", False)),
            address=str(p.get("mqtt_address", "mqtt.meshtastic.org")),
            root=str(p.get("mqtt_root", "msh/US")),
            username=str(p.get("mqtt_user", "meshdev")),
            password=str(p.get("mqtt_pass", "large4cats")),
            encryption_enabled=bool(p.get("mqtt_enc", True)),
            tls_enabled=bool(p.get("mqtt_tls", False)),
            map_reporting_enabled=bool(p.get("mqtt_map", False)),
            ch0_uplink=bool(p.get("mqtt_ch0_up", True)),
            ch0_downlink=bool(p.get("mqtt_ch0_dn", True)),
        )
        self._set_status("info", f"Pushing profile '{self.profiles.active_name}' settings to radio...")

    def _on_theme_changed(self, idx: int) -> None:
        if self._loading_profile:
            return
        key = self.cfg_theme_combo.itemData(idx)
        if key:
            self._apply_theme(str(key), save=True)
            self._render_current_chat()
            self._set_status("ok", f"Switched theme to {THEMES[str(key)]['label']}")

    def _sync_offgrid_button(self) -> None:
        self.btn_offgrid.blockSignals(True)
        self.btn_offgrid.setChecked(self.offgrid_mode)
        if self.offgrid_mode:
            self.btn_offgrid.setText("RF ONLY")
            self.btn_offgrid.setObjectName("primaryBtn")
        else:
            self.btn_offgrid.setText("RF + WIFI")
            self.btn_offgrid.setObjectName("cyanBtn")
        self.btn_offgrid.style().unpolish(self.btn_offgrid)
        self.btn_offgrid.style().polish(self.btn_offgrid)
        self.btn_offgrid.blockSignals(False)

    def _visible_nodes(self) -> dict[str, dict[str, Any]]:
        if not self.offgrid_mode:
            return self.nodes
        return {
            nid: nd
            for nid, nd in self.nodes.items()
            if nd.get("is_local") or not nd.get("via_mqtt", False)
        }

    def _toggle_offgrid_mode(self) -> None:
        self.offgrid_mode = bool(self.btn_offgrid.isChecked())
        self.profiles.set("offgrid_mode", self.offgrid_mode)
        self._sync_offgrid_button()

        # Offline map tiles + disable Wi-Fi geolocation & SKY-MESH in RF-only mode
        self.tactical_map.set_offline_mode(self.offgrid_mode)
        self.sky_worker.set_offgrid(self.offgrid_mode)
        if self.offgrid_mode:
            self.gps_worker.set_wifi_fallback(False)
        else:
            self.gps_worker.set_wifi_fallback(bool(self.profiles.get("wifi_loc_fallback", True)))

        # Toggle MQTT + ignore_mqtt on meshtasticd cleanly
        self.mesh_worker.enqueue(
            "set_offgrid_mode",
            offgrid=self.offgrid_mode,
            address=str(self.profiles.get("mqtt_address", "mqtt.meshtastic.org")),
            root=str(self.profiles.get("mqtt_root", "msh/US/FL")),
            username=str(self.profiles.get("mqtt_user", "meshdev")),
            password=str(self.profiles.get("mqtt_pass", "large4cats")),
            encryption_enabled=bool(self.profiles.get("mqtt_enc", True)),
            tls_enabled=bool(self.profiles.get("mqtt_tls", False)),
            ch0_uplink=bool(self.profiles.get("mqtt_ch0_up", True)),
            ch0_downlink=bool(self.profiles.get("mqtt_ch0_dn", True)),
        )

        # Immediately filter nodes/map/radar view
        vis = self._visible_nodes()
        self.radar.set_nodes(vis)
        self.tactical_map.set_nodes(vis)
        self.holo_globe.set_nodes(vis)
        self._refresh_nodes_table()
        self._refresh_chat_lists()
        self.rail_buttons[1].setText(f"◉\n{len(vis)} ND")
        if self.offgrid_mode:
            self._set_status("warn", "Switched to RF ONLY (Off-Grid Pure LoRa Mesh — no Wi-Fi/MQTT)")
        else:
            self._set_status("ok", "Switched to RF + WI-FI (Hybrid LoRa + MQTT + Online Maps)")

    # ------------------------------------------------------------ Live Signal Handlers
    def _set_status(self, level: str, text: str) -> None:
        color = {
            "ok": COLORS["cyan_bright"],
            "info": COLORS["text"],
            "warn": COLORS["amber"],
            "err": COLORS["crimson_soft"],
        }.get(level, COLORS["text"])
        self.lbl_status.setStyleSheet(f"color: {color}; background: transparent;")
        self.lbl_status.setText(f"[{_fmt_time(time.time())}] {text}")

    def _on_tick(self) -> None:
        self.lbl_clock.setText(datetime.now(timezone.utc).strftime("%H:%M:%S UTC"))
        mode_s = "  ·  OFF-GRID" if self.offgrid_mode else ""
        self.lbl_counters.setText(
            f"RX {self.rx_count}  ·  TX {self.tx_count}  ·  NODES {len(self._visible_nodes())}{mode_s}"
        )

    def _on_mesh_conn_changed(self, connected: bool, label: str) -> None:
        if connected:
            _set_pill(self.pill_link, "ok", "● RF ON")
            self.pill_link.setToolTip(f"Connected: {label}")
        else:
            _set_pill(self.pill_link, "err", f"● RF {label}")
            self.pill_link.setToolTip(f"Radio status: {label}")

    def _on_dongle_detected(self, label: str) -> None:
        self.lbl_dongle_hw.setText(label)
        self.btn_detect.setToolTip(f"USB Hardware: {label}\nClick to auto-detect & connect dongle")

    def _auto_detect_dongle(self) -> None:
        self._set_status("info", "Auto-detecting Meshtastic USB dongle...")
        self.mesh_worker.request_auto_detect()

    def _on_radio_info_updated(self, info: dict[str, Any]) -> None:
        self.radio_info.update(info)
        reg = str(info.get("region", "US"))
        freq = str(info.get("freq_label", ""))
        preset = str(info.get("modem_preset", "LONG_FAST"))
        _set_pill(self.pill_freq, "info", f"{reg} · {freq.replace(' MHz', '')}")
        self.pill_freq.setToolTip(f"{reg} • {freq} • {preset}")

        short_nm = str(info.get("short_name") or "----")
        long_nm = str(info.get("long_name") or "Local Node")
        nid = str(info.get("my_node_id") or "!----")
        self.btn_node_id.setText(f"{short_nm} ✎")
        self.btn_node_id.setToolTip(f"{long_nm} [{short_nm}] ({nid})\nClick to change Long & Short Name")

        # Keep active profile synced with verified radio values when not actively editing
        self.profiles.update(
            {
                "long_name": long_nm,
                "short_name": short_nm,
                "region": reg,
                "modem_preset": preset,
                "hop_limit": int(info.get("hop_limit", 3)),
                "tx_power": int(info.get("tx_power", 22)),
                "channel_num": int(info.get("channel_num", 0)),
                "tx_enabled": bool(info.get("tx_enabled", True)),
                "role": str(info.get("role", "CLIENT")),
            }
        )

        if reg in REGION_NAMES and not self.cfg_region.hasFocus():
            self.cfg_region.setCurrentText(reg)
        if preset in PRESET_NAMES and not self.cfg_preset.hasFocus():
            self.cfg_preset.setCurrentText(preset)
        if not self.cfg_hops.hasFocus():
            self.cfg_hops.setValue(int(info.get("hop_limit", 3)))
        if not self.cfg_tx_power.hasFocus():
            self.cfg_tx_power.setValue(int(info.get("tx_power", 22)))
        if not self.cfg_slot.hasFocus():
            self.cfg_slot.setValue(int(info.get("channel_num", 0)))
        self.cfg_tx_enabled.setChecked(bool(info.get("tx_enabled", True)))
        if not self.cfg_long_name.hasFocus():
            self.cfg_long_name.setText(long_nm)
        if not self.cfg_short_name.hasFocus():
            self.cfg_short_name.setText(short_nm)
        role = str(info.get("role", "CLIENT"))
        if role in ROLE_NAMES and not self.cfg_role.hasFocus():
            self.cfg_role.setCurrentText(role)

        self.radar.set_self_position(self.gps_state.lat, self.gps_state.lon, self.gps_state.track_deg, node_id=nid)
        self.holo_globe.set_self_position(self.gps_state.lat, self.gps_state.lon, node_id=nid)
        self.tactical_map.set_self_position(
            self.gps_state.lat,
            self.gps_state.lon,
            self.gps_state.track_deg,
            node_id=nid,
            accuracy_m=self.gps_state.accuracy_m,
            source_type=self.gps_state.source_type,
        )

    def _on_mqtt_config_updated(self, mq: dict[str, Any]) -> None:
        self.mqtt_enabled.setChecked(bool(mq.get("enabled", False)))
        if mq.get("address"):
            self.mqtt_address.setText(str(mq["address"]))
        if mq.get("root"):
            self.mqtt_root.setText(str(mq["root"]))
        if mq.get("username"):
            self.mqtt_user.setText(str(mq["username"]))
        if mq.get("password"):
            self.mqtt_pass.setText(str(mq["password"]))
        self.mqtt_enc.setChecked(bool(mq.get("encryption_enabled", True)))
        self.mqtt_tls.setChecked(bool(mq.get("tls_enabled", False)))
        self.mqtt_map.setChecked(bool(mq.get("map_reporting_enabled", False)))
        self.mqtt_ch0_up.setChecked(bool(mq.get("ch0_uplink", False)))
        self.mqtt_ch0_dn.setChecked(bool(mq.get("ch0_downlink", False)))
        self.profiles.update(
            {
                "mqtt_enabled": bool(mq.get("enabled", False)),
                "mqtt_address": str(mq.get("address", "mqtt.meshtastic.org")),
                "mqtt_root": str(mq.get("root", "msh/US")),
                "mqtt_user": str(mq.get("username", "meshdev")),
                "mqtt_pass": str(mq.get("password", "large4cats")),
                "mqtt_enc": bool(mq.get("encryption_enabled", True)),
                "mqtt_tls": bool(mq.get("tls_enabled", False)),
                "mqtt_map": bool(mq.get("map_reporting_enabled", False)),
                "mqtt_ch0_up": bool(mq.get("ch0_uplink", False)),
                "mqtt_ch0_dn": bool(mq.get("ch0_downlink", False)),
            }
        )

    def _open_rename_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Edit Node Identity")
        dlg.setMinimumWidth(340)
        lay = QFormLayout(dlg)
        lay.setSpacing(8)

        cur_long = str(self.radio_info.get("long_name") or self.profiles.get("long_name") or "")
        cur_short = str(self.radio_info.get("short_name") or self.profiles.get("short_name") or "")
        nid = str(self.radio_info.get("my_node_id") or "")

        lbl_id = QLabel(f"NODE ID: {nid}  |  PROFILE: {self.profiles.active_name}")
        lbl_id.setObjectName("sectionTitle")
        lay.addRow(lbl_id)

        ed_long = QLineEdit(cur_long)
        ed_long.setMaxLength(39)
        ed_long.setPlaceholderText("e.g. DarkSec uConsole")
        lay.addRow("Long Name:", ed_long)

        ed_short = QLineEdit(cur_short)
        ed_short.setMaxLength(4)
        ed_short.setPlaceholderText("Max 4 chars (e.g. pixl)")
        lay.addRow("Short Name:", ed_short)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addRow(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_long = ed_long.text().strip()
            new_short = ed_short.text().strip()[:4]
            if not new_long and not new_short:
                self._set_status("warn", "Enter a Long Name or Short Name to save")
                return
            self.profiles.update({"long_name": new_long or cur_long, "short_name": new_short or cur_short})
            self.cfg_long_name.setText(new_long or cur_long)
            self.cfg_short_name.setText(new_short or cur_short)
            self.mesh_worker.enqueue(
                "apply_identity",
                long_name=new_long,
                short_name=new_short,
                role=self.radio_info.get("role", "CLIENT"),
            )

    def _on_channels_updated(self, channels: list[dict[str, Any]]) -> None:
        self.channels = channels
        self._refresh_chat_lists()
        self._load_channel_into_editor(self.cfg_ch_idx.currentIndex())

    def _on_nodes_updated(self, nodes: dict[str, dict[str, Any]]) -> None:
        new_ids = set(nodes.keys()) - self._known_node_ids
        if self._initial_nodes_loaded and new_ids:
            # Play subtle sonar blip only when a genuinely new visible node appears
            vis_new = [nid for nid in new_ids if (not self.offgrid_mode) or (not nodes[nid].get("via_mqtt", False))]
            if vis_new:
                self.sfx.play("node_new")
        self._known_node_ids.update(nodes.keys())
        if nodes:
            self._initial_nodes_loaded = True

        self.nodes = nodes
        vis = self._visible_nodes()
        self._refresh_nodes_table()
        self._refresh_chat_lists()
        self.radar.set_nodes(vis)
        self.tactical_map.set_nodes(vis)
        self.holo_globe.set_nodes(vis)
        self.rail_buttons[1].setText(f"◉\n{len(vis)} ND")
        if self.selected_node_id and self.selected_node_id in nodes:
            self._update_node_inspector(self.selected_node_id)

    def _on_gps_updated(self, state: GpsState) -> None:
        self.gps_state = state
        if state.source_type == "GPS":
            _set_pill(self.pill_gps, "ok", f"● GPS {state.fix_label} ({state.sats_used})")
            self.pill_gps.setToolTip(f"{state.lat:.5f}, {state.lon:.5f} • {state.sats_used}/{state.sats_visible} sats")
        elif state.source_type == "FIXED":
            _set_pill(self.pill_gps, "ok", "● LOC PIN")
            self.pill_gps.setToolTip(f"Fixed Pin: {state.lat:.5f}, {state.lon:.5f}")
        elif state.source_type == "WIFI":
            _set_pill(self.pill_gps, "ok", "● LOC WIFI")
            self.pill_gps.setToolTip(f"uConsole Wi-Fi Loc: {state.location_label} ({state.lat:.5f}, {state.lon:.5f})")
        elif state.connected:
            _set_pill(self.pill_gps, "warn", f"● GPS {state.fix_label}")
            self.pill_gps.setToolTip(f"{state.device_name} • {state.sats_used}/{state.sats_visible} sats")
        else:
            _set_pill(self.pill_gps, "err", "● LOC OFF")
            self.pill_gps.setToolTip("No GPS dongle or Wi-Fi location")

        if state.source_type == "GPS":
            self.gps_m_fix.setText(f"{state.fix_label} ({state.sats_used}/{state.sats_visible})")
            self.gps_s_fix.setText(state.device_name or state.source)
        elif state.source_type == "WIFI":
            self.gps_m_fix.setText("uCONSOLE WIFI LOC")
            self.gps_s_fix.setText(f"{state.location_label} · GPS: {state.sats_used} sat")
        elif state.source_type == "FIXED":
            self.gps_m_fix.setText("FIXED PIN ACTIVE")
            self.gps_s_fix.setText(f"Manual pin · GPS: {state.device_name or 'unplugged'}")
        else:
            self.gps_m_fix.setText(f"{state.fix_label} ({state.sats_used}/{state.sats_visible})")
            self.gps_s_fix.setText(state.device_name or "No USB GPS attached")

        self.gps_m_fix.setObjectName("bigMetric" if state.has_fix else "bigMetricCrimson")
        self.gps_m_fix.style().unpolish(self.gps_m_fix)
        self.gps_m_fix.style().polish(self.gps_m_fix)

        if state.lat is not None and state.lon is not None:
            self.gps_m_coord.setText(f"{state.lat:.5f}, {state.lon:.5f}")
            self.gps_s_coord.setText(f"{format_dms(state.lat, True)}  {format_dms(state.lon, False)}")
        else:
            self.gps_m_coord.setText("ACQUIRING...")
            self.gps_s_coord.setText("Enable Wi-Fi fallback or connect GPS dongle")

        alt_s = f"{state.alt:.1f}m" if state.alt is not None else "---m"
        spd_s = f"{state.speed_mps * 3.6:.1f} km/h" if state.speed_mps is not None else "--.- km/h"
        hdg_s = f"HDG {state.track_deg:.0f}°" if state.track_deg is not None else "HDG ---°"
        self.gps_m_kin.setText(f"{alt_s}  |  {spd_s}")
        self.gps_s_kin.setText(f"{hdg_s} · UTC {state.utc_time or '--'}")

        hdop_s = f"{state.hdop:.2f}" if state.hdop is not None else "--"
        acc_s = (
            f"~{state.accuracy_m / 1000:.1f}km"
            if (state.accuracy_m and state.accuracy_m >= 1000)
            else (f"~{int(state.accuracy_m)}m" if state.accuracy_m else "--")
        )
        self.gps_m_dop.setText(f"GRID {state.maidenhead}")
        self.gps_s_dop.setText(f"ACC {acc_s} · HDOP {hdop_s}")

        self.skyplot.set_satellites(state.satellites)
        self.snr_bars.set_satellites(state.satellites)
        nid = str(self.radio_info.get("my_node_id", ""))
        self.radar.set_self_position(state.lat, state.lon, state.track_deg, node_id=nid)
        self.holo_globe.set_self_position(state.lat, state.lon, node_id=nid)
        if state.lat is not None and state.lon is not None:
            self.sky_worker.set_center(state.lat, state.lon)
        self.tactical_map.set_self_position(
            state.lat,
            state.lon,
            state.track_deg,
            node_id=nid,
            accuracy_m=state.accuracy_m,
            source_type=state.source_type,
        )

        if state.has_fix:
            src_line = (
                f"SRC : USB GPS {state.fix_label} ({state.sats_used}/{state.sats_visible})"
                if state.source_type == "GPS"
                else f"SRC : {state.fix_label} ({state.location_label})"
            )
            self.lbl_radar_own.setPlainText(
                f"{src_line}\n"
                f"LAT : {state.lat:.6f} ({format_dms(state.lat, True)})\n"
                f"LON : {state.lon:.6f} ({format_dms(state.lon, False)})\n"
                f"ALT : {alt_s}   GRID: {state.maidenhead}"
            )
        else:
            self.lbl_radar_own.setPlainText(
                f"STATUS: {state.fix_label}\nDEVICE: {state.device_name or state.source}\nWaiting for fix..."
            )

    def _on_gps_raw(self, line: str) -> None:
        if not self.gnss_raw_paused:
            self.gps_raw_log.appendPlainText(line)

    def _on_wifi_status_updated(self, st: WifiStatus) -> None:
        self.wifi_status = st
        if st.connected:
            state = "ok" if st.internet else "warn"
            _set_pill(self.pill_wifi, state, f"● WIFI {st.signal}%")
            self.pill_wifi.setToolTip(f"{st.ssid} ({st.ip_addr})")
            _set_pill(self.lbl_wifi_wan, state, "WAN: ONLINE" if st.internet else "LAN ONLY")
            self.wifi_sig_bar.setValue(max(0, min(100, st.signal)))
            self.wifi_sig_bar.setFormat(f"{st.ssid}  ·  SIGNAL {st.signal}%")
            self.lbl_wifi_summary.setPlainText(
                f"DEV     : {st.device}   BSSID: {st.bssid or '--'}\n"
                f"IPv4    : {st.ip_addr or '--'}   GW: {st.gateway or '--'}\n"
                f"LAN API : {st.ip_addr or '127.0.0.1'}:4403 (TCP for mobile/PC clients)"
            )
            if self.profiles.get("wifi_loc_fallback", True) and not self.gps_state.gnss_has_fix and self.gps_state.wifi_lat is None:
                self.gps_worker.refresh_wifi_location(force=False)
        else:
            _set_pill(self.pill_wifi, "err", "● WIFI OFF")
            _set_pill(self.lbl_wifi_wan, "err", "OFFLINE")
            self.wifi_sig_bar.setValue(0)
            self.wifi_sig_bar.setFormat("DISCONNECTED")
            self.lbl_wifi_summary.setPlainText("Wi-Fi disconnected. Scan and connect to a network below.")

    def _on_wifi_networks_scanned(self, nets: list[dict[str, Any]]) -> None:
        self.wifi_networks = nets
        self.wifi_table.setRowCount(len(nets))
        for r, n in enumerate(nets):
            vals = [
                "★" if n["in_use"] else "",
                str(n["ssid"]),
                _wifi_bars(n["signal"]),
                f"{n['signal']}%",
                str(n["security"]),
                str(n["chan"]),
                str(n["bssid"]),
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if n["in_use"]:
                    it.setForeground(QColor(COLORS["cyan_bright"]))
                elif c in (2, 3):
                    it.setForeground(
                        QColor(COLORS["cyan"] if n["signal"] >= 60 else (COLORS["amber"] if n["signal"] >= 35 else COLORS["crimson_soft"]))
                    )
                self.wifi_table.setItem(r, c, it)

    def _on_lan_nodes_found(self, nodes: list[dict[str, Any]]) -> None:
        self.lan_mesh_nodes = nodes
        self.lan_table.setRowCount(len(nodes))
        for r, n in enumerate(nodes):
            vals = [str(n.get("name") or n.get("hostname")), str(n.get("short", "")), str(n["ip"]), str(n["port"])]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 2:
                    it.setForeground(QColor(COLORS["cyan"]))
                self.lan_table.setItem(r, c, it)

    def _on_message_received(self, msg: dict[str, Any]) -> None:
        sender_id = msg.get("sender_id", "")
        node = self.nodes.get(sender_id) or {}
        sender_name = node.get("long_name") or node.get("short_name") or sender_id
        msg["sender_name"] = sender_name
        if msg.get("direction") == "tx":
            self.tx_count += 1
            self.sfx.play("tx")
        else:
            self.rx_count += 1
            txt_up = str(msg.get("text") or "").upper()
            ww_raw = str(self.profiles.get("watchwords", "SOS, HELP, MAYDAY"))
            watchwords = [w.strip().upper() for w in ww_raw.split(",") if w.strip()]
            my_short = str(self.radio_info.get("short_name") or "").strip().upper()
            if my_short and len(my_short) >= 2:
                watchwords.append(my_short)
            hit = next((w for w in watchwords if w in txt_up), None)
            if hit:
                self.sfx.play("alert", force=True)
                self._set_status("err", f"⚠ WATCHWORD [{hit}] from {sender_name}: {str(msg.get('text', ''))[:55]}")
            elif str(msg.get("chat_key", "")).startswith("dm:"):
                self.sfx.play("rx_dm")
            else:
                self.sfx.play("rx_msg")

            # SHADOW AI automatic offline responder check
            self._maybe_trigger_shadow_ai(msg, sender_name)

        self.storage.save_message(
            chat_key=msg["chat_key"],
            direction=msg["direction"],
            sender_id=sender_id,
            sender_name=sender_name,
            to_id=msg.get("to_id", "^all"),
            channel=int(msg.get("channel", 0)),
            text=msg.get("text", ""),
            rssi=msg.get("rssi"),
            snr=msg.get("snr"),
            hops=msg.get("hops"),
            packet_id=msg.get("packet_id"),
            ack_status=msg.get("ack_status", ""),
            ts=msg.get("ts"),
        )

        if msg["chat_key"] == self.current_chat_key:
            self._append_message_html(msg)
        else:
            self.unread_counts[msg["chat_key"]] = self.unread_counts.get(msg["chat_key"], 0) + 1
            self._refresh_chat_lists()
        self._update_comms_badge()

    def _update_comms_badge(self) -> None:
        tot = sum(self.unread_counts.values())
        self.rail_buttons[0].setText(f"◈\nMSG({tot})" if tot > 0 else "◈\nCOMMS")

    def _on_ack_received(self, packet_id: int, status: str) -> None:
        self.storage.update_ack(packet_id, status)
        self._render_current_chat()
        if status == "ACK":
            self.sfx.play("ack")
        self._set_status("ok" if status == "ACK" else "warn", f"Packet #{packet_id}: {status}")

    def _on_packet_received(self, pkt: dict[str, Any]) -> None:
        self.rx_count += 1
        self.rf_sparkline.add_sample(pkt.get("rssi"), pkt.get("snr"))
        fid = str(pkt.get("from_id") or "")
        nd = self.nodes.get(fid) or {}
        sname = nd.get("short_name") or nd.get("long_name") or fid
        self.spectral_core.ingest_packet(pkt, sender_name=sname)
        self.holo_globe.fire_signal_arc(fid, portnum=str(pkt.get("portnum") or ""))
        self.storage.save_packet(pkt)
        self.packets.append(pkt)
        if len(self.packets) > 400:
            self.packets = self.packets[-400:]
        if not self.wiretap_paused:
            self._refresh_wiretap_table(auto_scroll=True)

    def _on_sky_updated(self, aircraft: list[dict[str, Any]], iss: dict[str, Any] | None) -> None:
        self.aircraft_list = aircraft
        self.iss_info = iss
        self.tactical_map.set_sky_data(aircraft, iss)
        self.radar.set_sky_data(aircraft, iss)
        self.holo_globe.set_sky_data(aircraft, iss)
        if self.offgrid_mode:
            self.lbl_sky_status.setText("SKY-MESH: paused (RF ONLY)")
        elif not self.sky_overlay_enabled:
            self.lbl_sky_status.setText("SKY-MESH: off")
        else:
            iss_s = f" · ISS {iss['lat']:.1f},{iss['lon']:.1f}" if iss else ""
            self.lbl_sky_status.setText(f"SKY-MESH: ✈ {len(aircraft)} acft{iss_s}")

    def _toggle_sky_overlay(self) -> None:
        self.sky_overlay_enabled = bool(self.btn_sky_toggle.isChecked())
        self.profiles.set("sky_overlay", self.sky_overlay_enabled)
        self.sky_worker.set_enabled(self.sky_overlay_enabled)
        self._set_status("ok" if self.sky_overlay_enabled else "info", f"SKY-MESH air+space fusion {'ON' if self.sky_overlay_enabled else 'OFF'}")

    # ------------------------------------------------------------ SHADOW AI Handlers
    def _set_core_mode(self, idx: int) -> None:
        self.core_stack.setCurrentIndex(idx)
        self.btn_core_matrix.setChecked(idx == 0)
        self.btn_core_ai.setChecked(idx == 1)

    def _toggle_ai_quick(self) -> None:
        on = bool(self.btn_ai_quick.isChecked())
        self.ai_chk_enable.setChecked(on)

    def _on_ai_enable_chk(self, on: bool) -> None:
        self.btn_ai_quick.blockSignals(True)
        self.btn_ai_quick.setChecked(on)
        self.btn_ai_quick.setText("AI AUTO-REPLY: ON" if on else "AI AUTO-REPLY: OFF")
        self.btn_ai_quick.blockSignals(False)
        if not self._loading_profile:
            self.profiles.set("ai_enabled", on)
            self._set_status("ok" if on else "info", f"SHADOW AI mesh auto-responder {'ENABLED' if on else 'DISABLED'}")

    def _save_ai_config(self) -> None:
        vals = {
            "ai_enabled": self.ai_chk_enable.isChecked(),
            "ai_scope": str(self.ai_scope_combo.currentData() or "dm_and_ch"),
            "ai_trigger": self.ai_trigger_input.text().strip() or "@ai",
            "ai_url": self.ai_url_input.text().strip() or "http://127.0.0.1:11434",
            "ai_model": self.ai_model_combo.currentText().strip() or "qwen2.5:0.5b",
            "ai_cooldown": int(self.ai_cooldown_spin.value()),
            "ai_system_prompt": self.ai_sys_prompt.toPlainText().strip() or DEFAULT_SYSTEM_PROMPT,
        }
        self.profiles.update(vals)
        self.ai_worker.configure(vals["ai_url"], vals["ai_model"], vals["ai_system_prompt"], vals["ai_cooldown"])
        self.ai_worker.request_probe()
        self._set_status("ok", f"Saved SHADOW AI config ({vals['ai_model']} · {vals['ai_trigger']})")

    def _on_ai_status_changed(self, online: bool, models: list[str]) -> None:
        if online:
            cur = self.ai_model_combo.currentText().strip() or str(self.profiles.get("ai_model", "qwen2.5:0.5b"))
            self.ai_model_combo.blockSignals(True)
            self.ai_model_combo.clear()
            for m in models:
                self.ai_model_combo.addItem(m)
            if cur and self.ai_model_combo.findText(cur) < 0:
                self.ai_model_combo.addItem(cur)
            if cur:
                self.ai_model_combo.setCurrentText(cur)
            elif models:
                self.ai_model_combo.setCurrentIndex(0)
            self.ai_model_combo.blockSignals(False)
            active_m = self.ai_model_combo.currentText()
            self.ai_worker.model = active_m
            _set_pill(self.pill_ai_state, "ok", f"● OLLAMA: {active_m}")
        else:
            _set_pill(self.pill_ai_state, "err", "● OLLAMA: OFFLINE")

    def _on_ai_thinking_changed(self, thinking: bool, label: str) -> None:
        self.lbl_ai_thinking.setText(label)
        if thinking:
            _set_pill(self.pill_ai_state, "warn", f"● {label[:26]}")
            self.spectral_core.ingest_packet(
                {"from_id": "SHADOW_AI", "portnum": "TEXT_MESSAGE_APP", "raw_hex": "a154a10ff11a"},
                sender_name="SHADOW AI",
            )
        else:
            _set_pill(self.pill_ai_state, "ok", f"● OLLAMA: {self.ai_worker.model}")

    def _on_ai_log(self, level: str, text: str) -> None:
        self._set_status(level, text)
        self.ai_log_view.append(
            f"<div style='color:{COLORS['amber']};font-size:10px;'>[{_fmt_time(time.time())}] {html.escape(text)}</div>"
        )

    def _ai_context_note(self) -> str:
        return (
            f"Node={self.radio_info.get('short_name', 'NODE')}, "
            f"Region={self.radio_info.get('region', 'US')}, "
            f"Mode={'RF-ONLY' if self.offgrid_mode else 'RF+WIFI'}, "
            f"Nodes={len(self._visible_nodes())}, "
            f"Batt={self._read_uconsole_batt()}, "
            f"UTC={datetime.now(timezone.utc).strftime('%H:%M')}"
        )

    def _run_local_ai_prompt(self, broadcast: bool = False) -> None:
        prompt = self.ai_local_input.text().strip()
        if not prompt:
            return
        self.ai_local_input.clear()
        if self.current_chat_key.startswith("ch:"):
            ch_idx = int(self.current_chat_key.split(":")[1])
            dest = "^all"
        else:
            ch_idx = 0
            dest = self.current_chat_key.split(":", 1)[1]
        self.ai_worker.submit_prompt(
            prompt=prompt,
            source="local",
            sender_id="LOCAL",
            sender_name=str(self.radio_info.get("short_name") or "LOCAL"),
            destination=dest,
            channel=ch_idx,
            broadcast_mesh=broadcast,
            context_note=self._ai_context_note(),
        )

    def _maybe_trigger_shadow_ai(self, msg: dict[str, Any], sender_name: str) -> None:
        if not self.ai_chk_enable.isChecked():
            return
        sid = str(msg.get("sender_id") or "")
        if not sid or sid == self.radio_info.get("my_node_id"):
            return
        text = str(msg.get("text") or "").strip()
        if not text or text.startswith("[AI]"):
            return

        is_dm = str(msg.get("chat_key", "")).startswith("dm:")
        scope = str(self.ai_scope_combo.currentData() or "dm_and_ch")
        trig = (self.ai_trigger_input.text().strip() or "@ai").lower()
        low = text.lower()

        prompt = ""
        if low.startswith(trig):
            prompt = text[len(trig) :].strip(" :,-")
        elif low.startswith("!ai"):
            prompt = text[3:].strip(" :,-")
        elif scope == "all_dm" and is_dm:
            prompt = text
        else:
            return

        if scope == "dm_only" and not is_dm:
            return
        if not prompt:
            prompt = "Give a brief status greeting."

        dest = sid if is_dm else "^all"
        ch = 0 if is_dm else int(msg.get("channel", 0))
        self.ai_worker.submit_prompt(
            prompt=prompt,
            source="mesh",
            sender_id=sid,
            sender_name=sender_name,
            destination=dest,
            channel=ch,
            broadcast_mesh=True,
            context_note=self._ai_context_note(),
        )

    def _on_ai_reply_ready(self, res: dict[str, Any]) -> None:
        ts = _fmt_time(time.time())
        sender = html.escape(str(res.get("sender_name") or "LOCAL"))
        prompt = html.escape(str(res.get("prompt") or ""))
        reply = str(res.get("reply") or "")
        elapsed = float(res.get("elapsed") or 0.0)
        bcast = bool(res.get("broadcast_mesh"))
        tag = f"TX -> {res.get('destination')} ch{res.get('channel')}" if bcast else "LOCAL ONLY"
        card = (
            f"<div style='margin:5px 2px;padding:6px 9px;border-left:3px solid {COLORS['purple']};background:{COLORS['bg_panel']};'>"
            f"<span style='color:{COLORS['cyan']};font-weight:bold;'>◂ {sender}</span> "
            f"<span style='color:{COLORS['text_muted']};font-size:10px;'>{ts} · {elapsed:.1f}s · {tag}</span><br>"
            f"<span style='color:{COLORS['text_dim']};'>Q: {prompt}</span><br>"
            f"<span style='color:{COLORS['text']};font-weight:bold;'>AI: {html.escape(reply)}</span></div>"
        )
        self.ai_log_view.append(card)
        self.sfx.play("lock")

        if bcast:
            tx_text = f"[AI] {reply}"[:220]
            self.mesh_worker.enqueue(
                "send_text",
                text=tx_text,
                destination=str(res.get("destination") or "^all"),
                channel=int(res.get("channel") or 0),
                want_ack=False,
            )

    def _on_traceroute_received(self, text: str) -> None:
        self.traceroute_log.appendPlainText(f"[{_fmt_time(time.time())}] {text}\n")
        self._set_status("ok", "Traceroute response received!")

    # ------------------------------------------------------------ Chat Helpers
    def _refresh_chat_lists(self) -> None:
        self.list_channels.clear()
        for ch in self.channels:
            if ch.get("role") == "DISABLED":
                continue
            idx = ch["index"]
            key = f"ch:{idx}"
            unread = self.unread_counts.get(key, 0)
            badge = f"  [{unread}]" if unread else ""
            item = QListWidgetItem(f"#{idx}  {ch['name']}{badge}")
            item.setData(Qt.ItemDataRole.UserRole, key)
            if key == self.current_chat_key:
                item.setForeground(QColor(COLORS["cyan_bright"]))
            self.list_channels.addItem(item)

        self.list_dms.clear()
        flt = self.dm_search.text().strip().lower() if hasattr(self, "dm_search") else ""
        my_id = self.radio_info.get("my_node_id")
        ordered = sorted(
            [n for n in self._visible_nodes().values() if n["id"] != my_id],
            key=lambda n: -(n.get("last_heard") or 0),
        )
        for nd in ordered:
            hay = f"{nd['short_name']} {nd['long_name']} {nd['id']}".lower()
            if flt and flt not in hay:
                continue
            nid = nd["id"]
            key = f"dm:{nid}"
            unread = self.unread_counts.get(key, 0)
            bars = _signal_bars(nd.get("snr"), nd.get("rssi"))
            badge = f" [{unread}]" if unread else ""
            item = QListWidgetItem(f"{bars} {nd['short_name']:<4} {nd['long_name']}{badge}")
            item.setData(Qt.ItemDataRole.UserRole, key)
            self.list_dms.addItem(item)

    def _on_chat_selected(self, item: QListWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        if not key:
            return
        self.current_chat_key = str(key)
        self.unread_counts.pop(self.current_chat_key, None)
        self._update_comms_badge()
        self._refresh_chat_lists()
        self._render_current_chat()

    def _render_current_chat(self) -> None:
        if self.current_chat_key.startswith("ch:"):
            ch_idx = int(self.current_chat_key.split(":")[1])
            ch_name = next((c["name"] for c in self.channels if c["index"] == ch_idx), f"CH-{ch_idx}")
            self.lbl_chat_header.setText(f"#{ch_idx} {ch_name.upper()}  //  ENCRYPTED BROADCAST")
        else:
            nid = self.current_chat_key.split(":", 1)[1]
            nd = self.nodes.get(nid, {})
            self.lbl_chat_header.setText(f"DIRECT  ▸  {nd.get('long_name', nid)} ({nid})")

        self.chat_view.clear()
        msgs = self.storage.get_messages(self.current_chat_key, limit=200)
        if not msgs:
            self.chat_view.setHtml(
                f"<div style='color:{COLORS['text_muted']};padding:18px;text-align:center;'>"
                f"◈ CHANNEL QUIET — NO TRANSMISSIONS YET ◈<br>"
                f"<span style='font-size:10px;'>Type below and press Enter to broadcast over LoRa / MQTT</span></div>"
            )
            return
        for m in msgs:
            self._append_message_html(m)

    def _append_message_html(self, m: dict[str, Any]) -> None:
        ts = _fmt_time(m.get("ts"))
        is_tx = m.get("direction") == "tx"
        sender = html.escape(str(m.get("sender_name") or m.get("sender_id") or "?"))
        sid = html.escape(str(m.get("sender_id") or ""))
        text = html.escape(str(m.get("text") or "")).replace("\n", "<br>")
        chips = []
        if m.get("snr") is not None:
            chips.append(f"SNR {float(m['snr']):+.1f}dB")
        if m.get("rssi") is not None:
            chips.append(f"RSSI {m['rssi']}")
        if m.get("hops") is not None and not is_tx:
            chips.append(f"{m['hops']}h")
        ack = str(m.get("ack_status") or "")
        if ack:
            chips.append("✓ ACK" if ack == "ACK" else ack)
        meta = (
            f" <span style='color:{COLORS['text_muted']};font-size:10px;'>[{' · '.join(chips)}]</span>"
            if chips
            else ""
        )
        accent = COLORS["crimson"] if is_tx else COLORS["cyan"]
        bg = COLORS["bg_elevated"] if is_tx else COLORS["bg_panel"]
        tag = "TX ▸" if is_tx else "◂ RX"
        card = (
            f"<div style='margin:5px 2px;padding:6px 9px;"
            f"border-left:3px solid {accent};background:{bg};'>"
            f"<span style='color:{accent};font-weight:bold;'>{tag} {sender}</span> "
            f"<span style='color:{COLORS['text_muted']};font-size:10px;'>{sid} · {ts}</span>{meta}"
            f"<div style='color:{COLORS['text']};margin-top:3px;font-size:12px;'>{text}</div></div>"
        )
        self.chat_view.append(card)

    def _send_chat_message(self) -> None:
        text = self.input_msg.text().strip()
        if not text:
            return
        self.input_msg.clear()
        if self.current_chat_key.startswith("ch:"):
            ch_idx = int(self.current_chat_key.split(":")[1])
            dest = "^all"
        else:
            ch_idx = 0
            dest = self.current_chat_key.split(":", 1)[1]
        self.mesh_worker.enqueue(
            "send_text",
            text=text,
            destination=dest,
            channel=ch_idx,
            want_ack=self.chk_want_ack.isChecked(),
        )

    def _insert_gps_into_chat(self) -> None:
        if self.gps_state.has_fix and self.gps_state.lat is not None and self.gps_state.lon is not None:
            snippet = f"LOC {self.gps_state.lat:.5f},{self.gps_state.lon:.5f} [{self.gps_state.maidenhead}]"
            cur = self.input_msg.text()
            self.input_msg.setText((cur + " " + snippet).strip())
            self.input_msg.setFocus()
        else:
            self._set_status("warn", "No active location fix yet")

    # ------------------------------------------------------------ Sound FX & Macros
    def _sync_sfx_button(self) -> None:
        self.btn_sfx.blockSignals(True)
        self.btn_sfx.setChecked(self.sfx.enabled)
        self.btn_sfx.setText("♪\nSFX" if self.sfx.enabled else "×\nMUTE")
        self.btn_sfx.blockSignals(False)

    def _toggle_sfx(self) -> None:
        enabled = bool(self.btn_sfx.isChecked())
        self.sfx.set_enabled(enabled)
        self.profiles.set("sfx_enabled", enabled)
        self._sync_sfx_button()
        if enabled:
            self.sfx.play("lock", force=True)
            self._set_status("ok", "Cyberdeck sound FX enabled")
        else:
            self._set_status("info", "Cyberdeck sound FX muted")

    @staticmethod
    def _read_uconsole_batt() -> str:
        for p in (
            Path("/sys/class/power_supply/axp20x-battery/capacity"),
            Path("/sys/class/power_supply/BAT0/capacity"),
            Path("/sys/class/power_supply/battery/capacity"),
        ):
            if p.exists():
                try:
                    return f"{p.read_text().strip()}%"
                except Exception:
                    pass
        return "USB"

    def _get_macros(self) -> list[dict[str, Any]]:
        raw = self.profiles.get("macros")
        if isinstance(raw, list) and len(raw) >= 4:
            return raw[:4]
        return [
            {"label": "PING", "text": "PING // {CALL} RF check [{TIME}]", "confirm": False, "danger": False},
            {"label": "CHECK-IN", "text": "CHECK-IN {CALL} @ {LOC} [{GRID}]", "confirm": False, "danger": False},
            {"label": "STATUS", "text": "{CALL} ONLINE | {MODE} | {FREQ} | BATT {BATT} | {NODES} nodes", "confirm": False, "danger": False},
            {"label": "SOS", "text": "SOS ALERT {CALL} @ {LOC} [{GRID}] — please respond!", "confirm": True, "danger": True},
        ]

    def _refresh_macro_bar(self) -> None:
        macros = self._get_macros()
        for idx, btn in enumerate(self.macro_buttons):
            m = macros[idx]
            btn.setText(str(m.get("label") or f"M{idx + 1}")[:12])
            btn.setObjectName("primaryBtn" if m.get("danger") else ("cyanBtn" if idx == 0 else ""))
            btn.setToolTip(f"Macro: {m.get('text', '')}")
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def _expand_macro_text(self, template: str) -> str:
        loc_s = (
            f"{self.gps_state.lat:.5f},{self.gps_state.lon:.5f}"
            if (self.gps_state.has_fix and self.gps_state.lat is not None and self.gps_state.lon is not None)
            else "NO-FIX"
        )
        mapping = {
            "{CALL}": str(self.radio_info.get("short_name") or "NODE"),
            "{NAME}": str(self.radio_info.get("long_name") or "Local"),
            "{LOC}": loc_s,
            "{GRID}": self.gps_state.maidenhead,
            "{TIME}": datetime.now(timezone.utc).strftime("%H:%MZ"),
            "{FREQ}": f"{self.radio_info.get('region', 'US')} {str(self.radio_info.get('freq_label', '')).replace(' MHz', '')}".strip(),
            "{MODE}": "RF-ONLY" if self.offgrid_mode else "RF+WIFI",
            "{NODES}": str(len(self._visible_nodes())),
            "{BATT}": self._read_uconsole_batt(),
        }
        out = template
        for k, v in mapping.items():
            out = out.replace(k, v)
        return out[:225]

    def _trigger_macro(self, idx: int) -> None:
        macros = self._get_macros()
        if not (0 <= idx < len(macros)):
            return
        m = macros[idx]
        expanded = self._expand_macro_text(str(m.get("text") or ""))
        if not expanded.strip():
            return
        if m.get("confirm"):
            res = QMessageBox.question(
                self,
                f"Confirm Macro — {m.get('label', 'SEND')}",
                f"Transmit to current chat?\n\n{expanded}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if res != QMessageBox.StandardButton.Yes:
                return
        if self.current_chat_key.startswith("ch:"):
            ch_idx = int(self.current_chat_key.split(":")[1])
            dest = "^all"
        else:
            ch_idx = 0
            dest = self.current_chat_key.split(":", 1)[1]
        self.mesh_worker.enqueue(
            "send_text",
            text=expanded,
            destination=dest,
            channel=ch_idx,
            want_ack=self.chk_want_ack.isChecked(),
        )

    def _open_macros_dialog(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Tactical Quick-Macros & Watchword Alerts")
        dlg.setMinimumWidth(560)
        lay = QVBoxLayout(dlg)
        lay.setSpacing(6)

        hint = QLabel("Variables: {CALL} {NAME} {LOC} {GRID} {TIME} {FREQ} {MODE} {NODES} {BATT}")
        hint.setObjectName("dimLabel")
        lay.addWidget(hint)

        macros = self._get_macros()
        editors: list[tuple[QLineEdit, QLineEdit, QCheckBox, bool]] = []
        grid = QGridLayout()
        grid.setSpacing(5)
        grid.addWidget(QLabel("LABEL"), 0, 0)
        grid.addWidget(QLabel("PAYLOAD TEMPLATE"), 0, 1)
        grid.addWidget(QLabel("CONFIRM"), 0, 2)

        for i, m in enumerate(macros):
            e_lbl = QLineEdit(str(m.get("label", f"M{i + 1}")))
            e_lbl.setMaximumWidth(95)
            e_txt = QLineEdit(str(m.get("text", "")))
            c_cfm = QCheckBox()
            c_cfm.setChecked(bool(m.get("confirm", False)))
            grid.addWidget(e_lbl, i + 1, 0)
            grid.addWidget(e_txt, i + 1, 1)
            grid.addWidget(c_cfm, i + 1, 2, Qt.AlignmentFlag.AlignCenter)
            editors.append((e_lbl, e_txt, c_cfm, bool(m.get("danger", i == 3))))
        lay.addLayout(grid)

        ww_row = QHBoxLayout()
        ww_row.addWidget(QLabel("Watchwords (alert sound):"))
        e_ww = QLineEdit(str(self.profiles.get("watchwords", "SOS, HELP, MAYDAY")))
        e_ww.setPlaceholderText("Comma-separated trigger words (e.g. SOS, HELP, rally)")
        ww_row.addWidget(e_ww, 1)
        lay.addLayout(ww_row)

        btn_row = QHBoxLayout()
        btn_test_sfx = QPushButton("♪ TEST ALERT SOUND")
        btn_test_sfx.setObjectName("cyanBtn")
        btn_test_sfx.clicked.connect(lambda: self.sfx.play("alert", force=True))
        btn_row.addWidget(btn_test_sfx)
        btn_row.addStretch(1)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        btn_row.addWidget(btns)
        lay.addLayout(btn_row)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            updated = []
            for e_lbl, e_txt, c_cfm, danger in editors:
                updated.append(
                    {
                        "label": e_lbl.text().strip() or "MACRO",
                        "text": e_txt.text().strip(),
                        "confirm": c_cfm.isChecked(),
                        "danger": danger,
                    }
                )
            self.profiles.update({"macros": updated, "watchwords": e_ww.text().strip()})
            self._refresh_macro_bar()
            self._set_status("ok", "Saved tactical macros & watchwords to profile")

    # ------------------------------------------------------------ Nodes & Map
    def _refresh_nodes_table(self) -> None:
        flt = self.node_filter.text().strip().lower()
        all_nodes = list(self._visible_nodes().values())
        direct_cnt = sum(1 for n in all_nodes if not n.get("is_local") and n.get("hops_away") == 0)
        gps_cnt = sum(1 for n in all_nodes if n.get("lat") is not None and n.get("lon") is not None)
        snrs = [float(n["snr"]) for n in all_nodes if n.get("snr") is not None]
        self.kpi_total.setText(str(len(all_nodes)))
        self.kpi_direct.setText(str(direct_cnt))
        self.kpi_gps.setText(str(gps_cnt))
        self.kpi_snr.setText(f"{max(snrs):+.1f}dB" if snrs else "--")

        rows = []
        for nd in all_nodes:
            hay = f"{nd['short_name']} {nd['long_name']} {nd['id']} {nd['hw_model']} {nd['role']}".lower()
            if flt and flt not in hay:
                continue
            rows.append(nd)
        rows.sort(key=lambda n: (not n.get("is_local"), -(n.get("last_heard") or 0)))

        self.node_table.setRowCount(len(rows))
        for r, nd in enumerate(rows):
            dist_s = "--"
            if (
                self.gps_state.has_fix
                and self.gps_state.lat is not None
                and self.gps_state.lon is not None
                and nd.get("lat") is not None
                and nd.get("lon") is not None
                and not nd.get("is_local")
            ):
                dkm, _br = haversine_km_bearing(
                    self.gps_state.lat, self.gps_state.lon, float(nd["lat"]), float(nd["lon"])
                )
                dist_s = f"{dkm * 1000:.0f}m" if dkm < 1.0 else f"{dkm:.1f}km"

            batt = nd.get("battery")
            batt_s = "PWR" if batt and int(batt) > 100 else (f"{batt}%" if batt is not None else "--")
            vals = [
                str(nd["short_name"]),
                str(nd["long_name"]) + (" ★" if nd.get("is_local") else ""),
                str(nd["id"]),
                _signal_bars(nd.get("snr"), nd.get("rssi")),
                f"{nd['snr']:+.1f}" if nd.get("snr") is not None else "--",
                str(nd["rssi"]) if nd.get("rssi") is not None else "--",
                str(nd["hops_away"]) if nd.get("hops_away") is not None else ("0" if nd.get("is_local") else "--"),
                dist_s,
                batt_s,
                _fmt_age(nd.get("last_heard")),
            ]
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, nd["id"])
                if nd.get("is_local"):
                    item.setForeground(QColor(COLORS["crimson_soft"]))
                elif c in (3, 4) and nd.get("snr") is not None:
                    item.setForeground(QColor(COLORS["cyan"] if float(nd["snr"]) >= 0 else COLORS["amber"]))
                self.node_table.setItem(r, c, item)

    def _on_node_row_selected(self) -> None:
        items = self.node_table.selectedItems()
        if not items:
            return
        first = self.node_table.item(items[0].row(), 0)
        if not first:
            return
        nid = str(first.data(Qt.ItemDataRole.UserRole) or "")
        if nid:
            self.selected_node_id = nid
            self._update_node_inspector(nid)
            self.radar.set_selected_node(nid)
            self.holo_globe.set_selected_node(nid)
            self.tactical_map.set_selected_node(nid, center=False)

    def _on_radar_node_clicked(self, nid: str) -> None:
        self.selected_node_id = nid
        self._update_node_inspector(nid)

    def _update_node_inspector(self, nid: str) -> None:
        nd = self.nodes.get(nid)
        if not nd:
            return
        self.lbl_dossier_title.setText(f"DOSSIER  ▸  [{nd['short_name']}] {nd['id']}")
        self.node_sigil.set_seed(f"{nd['id']}:{nd['long_name']}")
        pos_s = "No GPS fix"
        vec_s = ""
        if nd.get("lat") is not None and nd.get("lon") is not None:
            pos_s = f"{float(nd['lat']):.5f}, {float(nd['lon']):.5f} ({nd.get('alt', '--')}m)"
            if self.gps_state.has_fix and self.gps_state.lat is not None and self.gps_state.lon is not None:
                dkm, br = haversine_km_bearing(
                    self.gps_state.lat, self.gps_state.lon, float(nd["lat"]), float(nd["lon"])
                )
                vec_s = f"\nVECTOR : {dkm:.2f} km @ {br:.1f}°"
        txt = (
            f"NAME   : {nd['long_name']} [{nd['short_name']}]\n"
            f"HW     : {nd['hw_model']}  ·  ROLE: {nd['role']}\n"
            f"SIGNAL : {_signal_bars(nd.get('snr'), nd.get('rssi'))}  RSSI {nd.get('rssi', '--')} dBm · SNR {nd.get('snr', '--')} dB · {nd.get('hops_away', '--')}h\n"
            f"POWER  : Batt {nd.get('battery', '--')}% ({nd.get('voltage', '--')}V) · ChUtil {nd.get('ch_util', '--')}%\n"
            f"POS    : {pos_s}{vec_s}\n"
            f"HEARD  : {_fmt_age(nd.get('last_heard'))} ago"
        )
        self.node_detail.setPlainText(txt)
        self.lbl_radar_target.setPlainText(txt)

    def _set_map_mode(self, mode: str, save: bool = True) -> None:
        for k, b in self._map_mode_btns.items():
            b.setChecked(k == mode)
        if mode == "radar":
            self.map_stack.setCurrentIndex(1)
            self.radar_ctrl_box.setVisible(True)
        elif mode == "holo":
            self.map_stack.setCurrentIndex(2)
            self.radar_ctrl_box.setVisible(False)
        else:
            self.tactical_map.set_layer(mode)
            self.map_stack.setCurrentIndex(0)
            self.radar_ctrl_box.setVisible(False)
        if save and not self._loading_profile:
            self.profiles.set("map_mode", mode)

    def _map_zoom_in(self) -> None:
        if self.map_stack.currentIndex() == 2:
            self.holo_globe.zoom_in()
            return
        self.tactical_map.zoom_in()
        self.profiles.set("map_zoom", self.tactical_map._zoom)

    def _map_zoom_out(self) -> None:
        if self.map_stack.currentIndex() == 2:
            self.holo_globe.zoom_out()
            return
        self.tactical_map.zoom_out()
        self.profiles.set("map_zoom", self.tactical_map._zoom)

    def _center_map_on_me(self) -> None:
        if self.map_stack.currentIndex() == 2:
            if not self.holo_globe.center_on_me():
                self._set_status("warn", "No active location fix yet")
            return
        if not self.tactical_map.center_on_me():
            self._set_status("warn", "No active location fix to center on yet")

    def _fit_map_nodes(self) -> None:
        if not self.tactical_map.fit_all_nodes():
            self._set_status("warn", "No positioned mesh nodes yet")

    def _set_radar_range(self, km: float, save: bool = True) -> None:
        self.radar.set_range_km(km)
        for k, b in self._rng_buttons:
            b.setChecked(abs(k - km) < 1e-6)
        if save and not self._loading_profile:
            self.profiles.set("radar_range_km", km)

    def _on_radar_sweep_toggled(self, v: bool) -> None:
        self.radar.set_sweep_enabled(v)
        if not self._loading_profile:
            self.profiles.set("radar_sweep", v)

    def _open_dm_selected_node(self) -> None:
        if not self.selected_node_id:
            self._set_status("warn", "Select a node first")
            return
        self.current_chat_key = f"dm:{self.selected_node_id}"
        self.unread_counts.pop(self.current_chat_key, None)
        self._update_comms_badge()
        self._refresh_chat_lists()
        self._render_current_chat()
        self._switch_page(0)
        self.input_msg.setFocus()

    def _traceroute_selected_node(self) -> None:
        if not self.selected_node_id or self.selected_node_id == self.radio_info.get("my_node_id"):
            self._set_status("warn", "Select a remote node for traceroute")
            return
        self.mesh_worker.enqueue("traceroute", destination=self.selected_node_id, hop_limit=self.cfg_hops.value())

    def _req_pos_selected_node(self) -> None:
        if self.selected_node_id:
            self.mesh_worker.enqueue("request_position", destination=self.selected_node_id)

    def _req_telem_selected_node(self) -> None:
        if self.selected_node_id:
            self.mesh_worker.enqueue("request_telemetry", destination=self.selected_node_id)

    def _focus_radar_selected_node(self) -> None:
        if self.selected_node_id:
            self.radar.set_selected_node(self.selected_node_id)
            self.tactical_map.set_selected_node(self.selected_node_id, center=True)
            self._update_node_inspector(self.selected_node_id)
            self._switch_page(2)

    def _copy_selected_node_id(self) -> None:
        if self.selected_node_id:
            QApplication.clipboard().setText(self.selected_node_id)
            self._set_status("ok", f"Copied node ID {self.selected_node_id}")

    def _broadcast_gps_position(self) -> None:
        if not self.gps_state.has_fix or self.gps_state.lat is None or self.gps_state.lon is None:
            self._set_status("warn", "Cannot broadcast: no active GPS or Wi-Fi fix")
            return
        self.mesh_worker.enqueue(
            "send_position",
            lat=self.gps_state.lat,
            lon=self.gps_state.lon,
            alt=self.gps_state.alt or 0.0,
            channel=0,
        )

    # ------------------------------------------------------------ Location & Wi-Fi Actions
    def _on_wifi_loc_fallback_toggled(self, checked: bool) -> None:
        if self._loading_profile:
            return
        self.profiles.set("wifi_loc_fallback", checked)
        self.gps_worker.set_wifi_fallback(checked)

    def _apply_fixed_pin(self) -> None:
        try:
            lat = float(self.input_fix_lat.text().strip())
            lon = float(self.input_fix_lon.text().strip())
            if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
                raise ValueError("Out of range")
        except Exception:
            self._set_status("err", "Invalid fixed pin coordinates")
            return
        self.profiles.update({"fixed_lat": f"{lat:.6f}", "fixed_lon": f"{lon:.6f}"})
        self.gps_worker.set_fixed_location(lat, lon)
        self._set_status("ok", f"Pinned fixed location: {lat:.5f}, {lon:.5f}")

    def _clear_fixed_pin(self) -> None:
        self.input_fix_lat.clear()
        self.input_fix_lon.clear()
        self.profiles.update({"fixed_lat": "", "fixed_lon": ""})
        self.gps_worker.set_fixed_location(None, None)
        self._set_status("info", "Cleared fixed pin")

    def _connect_selected_wifi(self) -> None:
        items = self.wifi_table.selectedItems()
        if not items:
            self._set_status("warn", "Select a Wi-Fi network first")
            return
        row = items[0].row()
        if not (0 <= row < len(self.wifi_networks)):
            return
        net = self.wifi_networks[row]
        ssid, sec = net["ssid"], net["security"]
        pw = ""
        if sec and sec.upper() != "OPEN" and sec != "--":
            text, ok = QInputDialog.getText(
                self,
                f"Wi-Fi Password — {ssid}",
                f"Enter password for '{ssid}' ({sec})\n(Blank = use saved password):",
                QLineEdit.EchoMode.Password,
            )
            if not ok:
                return
            pw = text
        self.wifi_worker.enqueue("connect_wifi", ssid=ssid, password=pw)

    def _connect_selected_lan_node(self) -> None:
        items = self.lan_table.selectedItems()
        if not items:
            self._set_status("warn", "Select a discovered LAN node first")
            return
        row = items[0].row()
        if not (0 <= row < len(self.lan_mesh_nodes)):
            return
        nd = self.lan_mesh_nodes[row]
        host, port = nd["ip"], int(nd["port"])
        self.profiles.update({"mesh_mode": "tcp", "mesh_host": host, "mesh_port": port})
        self.cfg_mesh_mode.setCurrentText("tcp")
        self.cfg_mesh_host.setText(host)
        self.cfg_mesh_port.setValue(port)
        self.mesh_worker.configure_connection("tcp", host, port, str(self.profiles.get("mesh_serial", "")))
        self._set_status("info", f"Connecting to Wi-Fi node {host}:{port}...")

    def _connect_local_meshtasticd(self) -> None:
        self.profiles.update({"mesh_mode": "tcp", "mesh_host": "127.0.0.1", "mesh_port": 4403})
        self.cfg_mesh_mode.setCurrentText("tcp")
        self.cfg_mesh_host.setText("127.0.0.1")
        self.cfg_mesh_port.setValue(4403)
        self.mesh_worker.configure_connection("tcp", "127.0.0.1", 4403, "")
        self._set_status("info", "Switching back to local USB LoRa (127.0.0.1:4403)...")

    def _apply_mqtt_config(self) -> None:
        vals = {
            "mqtt_enabled": self.mqtt_enabled.isChecked(),
            "mqtt_address": self.mqtt_address.text().strip() or "mqtt.meshtastic.org",
            "mqtt_root": self.mqtt_root.text().strip() or "msh/US",
            "mqtt_user": self.mqtt_user.text().strip(),
            "mqtt_pass": self.mqtt_pass.text(),
            "mqtt_enc": self.mqtt_enc.isChecked(),
            "mqtt_tls": self.mqtt_tls.isChecked(),
            "mqtt_map": self.mqtt_map.isChecked(),
            "mqtt_ch0_up": self.mqtt_ch0_up.isChecked(),
            "mqtt_ch0_dn": self.mqtt_ch0_dn.isChecked(),
        }
        self.profiles.update(vals)
        self.mesh_worker.enqueue(
            "apply_mqtt_config",
            enabled=vals["mqtt_enabled"],
            address=vals["mqtt_address"],
            root=vals["mqtt_root"],
            username=vals["mqtt_user"],
            password=vals["mqtt_pass"],
            encryption_enabled=vals["mqtt_enc"],
            tls_enabled=vals["mqtt_tls"],
            map_reporting_enabled=vals["mqtt_map"],
            ch0_uplink=vals["mqtt_ch0_up"],
            ch0_downlink=vals["mqtt_ch0_dn"],
        )

    # ------------------------------------------------------------ Wiretap
    def _on_wiretap_filter_changed(self, text: str) -> None:
        if not self._loading_profile:
            self.profiles.set("wiretap_filter", text)
        self._refresh_wiretap_table()

    def _refresh_wiretap_table(self, auto_scroll: bool = False) -> None:
        pf = self.wt_port_filter.currentText()
        q = self.wt_search.text().strip().lower()
        filtered = []
        for p in self.packets:
            if pf != "ALL" and p.get("portnum") != pf:
                continue
            if q:
                hay = f"{p.get('from_id')} {p.get('to_id')} {p.get('portnum')} {p.get('decoded_json')}".lower()
                if q not in hay:
                    continue
            filtered.append(p)
        self._wt_filtered = filtered
        self.wt_table.setRowCount(len(filtered))
        for r, p in enumerate(filtered):
            vals = [
                _fmt_time(p.get("ts")),
                str(p.get("from_id", "")),
                str(p.get("to_id", "")),
                str(p.get("channel", 0)),
                str(p.get("portnum", "UNKNOWN")),
                str(p.get("hops")) if p.get("hops") is not None else "--",
                str(p.get("rssi")) if p.get("rssi") is not None else "--",
                f"{p['snr']:+.1f}" if p.get("snr") is not None else "--",
                str(p.get("size", 0)),
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 4:
                    col = COLORS["crimson_soft"] if "ENCRYPTED" in v else (
                        COLORS["cyan"] if "TEXT" in v else COLORS["amber"]
                    )
                    it.setForeground(QColor(col))
                self.wt_table.setItem(r, c, it)
        if auto_scroll and filtered:
            self.wt_table.scrollToBottom()

    def _on_wiretap_selected(self) -> None:
        items = self.wt_table.selectedItems()
        if not items:
            return
        row = items[0].row()
        if 0 <= row < len(getattr(self, "_wt_filtered", [])):
            p = self._wt_filtered[row]
            self.wt_hex.setPlainText(p.get("hex_dump", ""))
            self.wt_json.setPlainText(p.get("decoded_json", "{}"))

    def _clear_wiretap(self) -> None:
        self.packets.clear()
        self.wt_table.setRowCount(0)
        self.wt_hex.clear()
        self.wt_json.clear()

    def _export_packets(self) -> None:
        default_name = f"darkmesh-capture-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Wiretap Packets", str(Path.home() / "captures" / default_name), "JSON (*.json)"
        )
        if path:
            out = Path(path)
            out.parent.mkdir(parents=True, exist_ok=True)
            cnt = self.storage.export_packets_json(out)
            self._set_status("ok", f"Exported {cnt} packets to {out}")

    # ------------------------------------------------------------ Radio Config
    def _load_channel_into_editor(self, idx: int) -> None:
        ch = next((c for c in self.channels if c["index"] == idx), None)
        if ch:
            self.cfg_ch_role.setCurrentText(ch.get("role", "DISABLED"))
            self.cfg_ch_name.setText(ch.get("raw_name", ""))
            self.cfg_ch_psk.setText(ch.get("psk_b64", ""))
        else:
            self.cfg_ch_role.setCurrentText("DISABLED")
            self.cfg_ch_name.clear()
            self.cfg_ch_psk.clear()

    def _apply_lora_config(self) -> None:
        vals = {
            "region": self.cfg_region.currentText(),
            "modem_preset": self.cfg_preset.currentText(),
            "hop_limit": self.cfg_hops.value(),
            "tx_power": self.cfg_tx_power.value(),
            "channel_num": self.cfg_slot.value(),
            "tx_enabled": self.cfg_tx_enabled.isChecked(),
        }
        self.profiles.update(vals)
        self.mesh_worker.enqueue("apply_lora_config", **vals)

    def _apply_identity(self) -> None:
        ln = self.cfg_long_name.text().strip()
        sn = self.cfg_short_name.text().strip()[:4]
        rl = self.cfg_role.currentText()
        self.profiles.update({"long_name": ln, "short_name": sn, "role": rl})
        self.mesh_worker.enqueue("apply_identity", long_name=ln, short_name=sn, role=rl)

    def _apply_channel(self) -> None:
        self.mesh_worker.enqueue(
            "apply_channel",
            index=self.cfg_ch_idx.currentIndex(),
            role=self.cfg_ch_role.currentText(),
            name=self.cfg_ch_name.text(),
            psk_b64=self.cfg_ch_psk.text(),
        )

    def _save_connection_settings(self) -> None:
        mode = self.cfg_mesh_mode.currentText()
        host = self.cfg_mesh_host.text().strip() or "127.0.0.1"
        port = int(self.cfg_mesh_port.value())
        ser = self.cfg_mesh_serial.text().strip()
        ghost = self.cfg_gpsd_host.text().strip() or "127.0.0.1"
        gser = self.cfg_gps_serial.text().strip() or "/dev/ttyUSB0"
        self.profiles.update(
            {
                "mesh_mode": mode,
                "mesh_host": host,
                "mesh_port": port,
                "mesh_serial": ser,
                "gpsd_host": ghost,
                "gps_serial": gser,
            }
        )
        self.mesh_worker.configure_connection(mode, host, port, ser)
        self.gps_worker.configure(ghost, int(self.profiles.get("gpsd_port", 2947)), gser)
        self._set_status("ok", "Saved hardware links to profile — reconnecting...")

    def closeEvent(self, event) -> None:  # type: ignore[override]
        # Persist latest map viewport cleanly on exit
        if self.tactical_map._has_centered_once:
            self.profiles.update(
                {
                    "map_lat": round(self.tactical_map._center_lat, 6),
                    "map_lon": round(self.tactical_map._center_lon, 6),
                    "map_zoom": int(self.tactical_map._zoom),
                }
            )
        self.tactical_map.shutdown()
        self.ai_worker.stop()
        self.sky_worker.stop()
        self.gps_worker.stop()
        self.wifi_worker.stop()
        self.mesh_worker.stop()
        self.ai_worker.wait(1500)
        self.sky_worker.wait(1500)
        self.gps_worker.wait(1500)
        self.wifi_worker.wait(1500)
        self.mesh_worker.wait(1500)
        self.storage.close()
        super().closeEvent(event)


def main() -> int:
    os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "0")
    app = QApplication(sys.argv)
    app.setApplicationName("DARKMESH")
    app.setOrganizationName("darksecklabz")

    win = DarkMeshWindow()
    if win.profiles.get("fullscreen", False):
        win.showFullScreen()
    else:
        win.showMaximized()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
