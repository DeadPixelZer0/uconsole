#!/usr/bin/env python3
"""Wardrive - a Textual TUI for Wi-Fi / Bluetooth / GPS wardriving on the uConsole CM4.

Capture engine: Kismet (802.11 monitor + Linux HCI Bluetooth + NMEA serial GPS).
Exports WiGLE-1.6 CSV (Wi-Fi APs + BLE) for WiGLE and WDGWars uploads.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from rich.markup import escape
from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Horizontal, ScrollableContainer, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button, Checkbox, DataTable, Footer, Header, Input, Label, ProgressBar,
    RichLog, Sparkline, Static, Switch, TabbedContent, TabPane,
)

from wardrive_core.config import Config
from wardrive_core.hardware import HardwareReport, detect_hardware
from wardrive_core.kismet import (
    KISMET_LOG, KismetManager, current_kismetdb, tail_log,
)
from wardrive_core.nmea import GpsReader, GpsState, parse_sentence
from wardrive_core.store import CaptureStore, Device, normalize_device, to_wigle_csv
from wardrive_core.upload import UploadResult, upload_csv

APP_TITLE = "WARDRIVE // uConsole"


class ConfirmScreen(ModalScreen[bool]):
    """Centered yes/no confirmation dialog."""

    CSS = """
    ConfirmScreen { align: center middle; }
    #confirm-box {
        width: 56; height: auto; border: thick $warning;
        background: $surface; padding: 1 2;
    }
    #confirm-msg { margin: 1 0; }
    #confirm-buttons { height: 3; align: center middle; }
    #confirm-buttons Button { margin: 0 2; }
    """

    def __init__(self, message: str) -> None:
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-box"):
            yield Static(escape(self.message), id="confirm-msg")
            with Horizontal(id="confirm-buttons"):
                yield Button("Yes", variant="error", id="yes")
                yield Button("No", variant="primary", id="no")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class HelpScreen(ModalScreen[None]):
    CSS = """
    HelpScreen { align: center middle; }
    #help-box {
        width: 72; height: auto; max-height: 85%; border: thick $primary;
        background: $surface; padding: 1 2;
    }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="help-box"):
            yield Static("[bold $primary]WARDRIVE - shortcuts[/]\n")
            yield Static(
                "[bold]s[/]      Start / stop capture\n"
                "[bold]e[/]      Export WiGLE-1.6 CSV from captured devices\n"
                "[bold]u[/]      Upload panel (WiGLE / WDGWars)\n"
                "[bold]1..8[/]   Switch panels\n"
                "[bold]r[/]      Refresh hardware / captured data\n"
                "[bold]?[/]      This help\n"
                "[bold]q[/]      Quit (capture is stopped automatically)\n\n"
                "In Devices: type to filter, arrows to move, Enter for details.\n"
                "GPS: live NMEA from the USB dongle; Kismet stores GPS with each capture.\n"
                "Mesh: CH341 LoRa/mesh adapters are detected and shown in GPS & Mesh."
            )
            yield Button("Close", variant="primary", id="close-help")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class WardriveApp(App[None]):
    CSS = """
    Screen { background: #080d12; color: #c8f7d4; }
    Header { background: #0d1c24; color: #5ef2a0; height: 2; }
    Footer { background: #0d1c24; color: #7bb89b; }

    #statusbar {
        height: 3; background: #0e222c; border-bottom: solid #1d4b4a;
        padding: 0 1; content-align: left middle;
    }
    #statusbar .rec { color: #ff4d6d; text-style: bold; }
    #statusbar .idle { color: #8aa0a8; text-style: bold; }
    #statusbar .gps { color: #5ef2a0; }
    #statusbar .dim { color: #5c7a84; }
    #statusbar .warn { color: #ffb703; }

    #sidebar {
        width: 23; background: #0b1620; border-right: solid #1d4b4a;
        padding: 1 1;
    }
    #brand {
        color: #5ef2a0; text-style: bold; padding: 0 1 1 1;
        border-bottom: solid #1d4b4a; margin-bottom: 1;
    }
    #nav Button {
        width: 100%; margin: 0 0 1 0; height: 3;
        background: #102430; border: solid #1d4b4a; color: #a9d8c8;
        text-align: left; text-style: none;
    }
    #nav Button:hover { background: #173846; }
    #nav Button.active { background: #1c5d4c; color: #b8ffd2; border: solid #5ef2a0; text-style: bold; }
    #side-hw { margin-top: 1; padding: 0 1; color: #6f9a9e; }
    #side-hw .ok { color: #5ef2a0; }
    #side-hw .bad { color: #ff6b81; }

    #main { width: 1fr; }
    TabbedContent { height: 1fr; }
    TabPane { padding: 1 2; height: 1fr; }
    .panel { height: 100%; }
    .section-title {
        color: #5ef2a0; text-style: bold; margin: 0 0 1 0;
        border-bottom: solid #1d4b4a;
    }
    .sub { color: #6f9a9e; }

    #live-stats { height: 9; }
    .stat-card {
        width: 1fr; height: 8; border: solid #1d4b4a; background: #0e1c24;
        padding: 0 1; margin: 0 1 0 0;
    }
    .stat-card .num { text-style: bold; color: #5ef2a0; }
    .stat-card .lbl { color: #7ca3a8; }
    #live-bottom { height: 1fr; }
    #recent-table, #devices-table, #sessions-table, #hw-table, #mesh-table {
        height: 1fr;
    }
    DataTable { background: #0a141c; border: solid #1d4b4a; }
    DataTable > .datatable--header { background: #102a34; color: #5ef2a0; }
    DataTable > .datatable--cursor { background: #1c4d42; }

    .controls { height: 3; margin: 1 0; }
    .controls Button { margin-right: 1; }
    #filter-row { height: 3; margin-bottom: 1; }
    #filter-input { width: 32; }
    #detail-grid { height: 1fr; }
    #detail-info {
        width: 1fr; border: solid #1d4b4a; background: #0a141c; padding: 1 2;
    }
    #detail-signal {
        width: 28; border: solid #1d4b4a; background: #0a141c; padding: 1;
    }
    #gps-grid { height: 10; }
    #gps-info { width: 1fr; border: solid #1d4b4a; background: #0a141c; padding: 1 2; }
    #nmea-log { width: 1fr; border: solid #1d4b4a; background: #0a141c; }
    #hw-log, #upload-log, #kismet-log { height: 1fr; border: solid #1d4b4a; background: #0a141c; }
    #settings-grid { height: 1fr; }
    .field { margin: 0 1 1 0; height: 3; }
    .field Label { width: 20; color: #8ab4ae; content-align: left middle; }
    .field Input { width: 30; }
    #settings-left, #settings-right { width: 1fr; padding: 0 1; }
    #upload-progress { height: 3; margin: 1 0; }
    .key-label { color: #7ca3a8; }
    """

    BINDINGS = [
        Binding("s", "toggle_capture", "Start/Stop capture", show=True),
        Binding("e", "export_csv", "Export CSV", show=True),
        Binding("u", "switch_panel('upload')", "Upload", show=True),
        Binding("q", "quit", "Quit", show=True),
        Binding("r", "refresh_all", "Refresh", show=True),
        Binding("1", "switch_panel('live')", "Live", show=False),
        Binding("2", "switch_panel('devices')", "Devices", show=False),
        Binding("3", "switch_panel('detail')", "Detail", show=False),
        Binding("4", "switch_panel('hardware')", "GPS & Mesh", show=False),
        Binding("5", "switch_panel('upload')", "Upload", show=False),
        Binding("6", "switch_panel('sessions')", "Sessions", show=False),
        Binding("7", "switch_panel('settings')", "Settings", show=False),
        Binding("8", "switch_panel('logs')", "Logs", show=False),
        Binding("question_mark", "help", "Help", show=True),
        Binding("ctrl+c", "quit", "Quit", show=False),
    ]

    NAV = [
        ("live", "1  LIVE"),
        ("devices", "2  DEVICES"),
        ("detail", "3  DETAIL"),
        ("hardware", "4  GPS & MESH"),
        ("upload", "5  UPLOAD"),
        ("sessions", "6  SESSIONS"),
        ("settings", "7  SETTINGS"),
        ("logs", "8  LOGS"),
    ]

    def __init__(self, cfg: Config | None = None) -> None:
        super().__init__()
        self.cfg = cfg or Config()
        self.store = CaptureStore(self.cfg)
        self.kismet = KismetManager(self.cfg, on_log=self._kismet_log_line)
        self.gps = GpsState()
        self.gps_reader: GpsReader | None = None
        self.hw = HardwareReport()
        self.session_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        self.capturing = False
        self.poll_worker_running = False
        self.signal_history: dict[str, list[float]] = {}
        self.selected_key: str = ""
        self.last_csv: Path | None = None
        self.running = True

    # ------------------------------------------------------------------ compose

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Static("INITIALIZING...", id="statusbar")
        with Horizontal():
            with Vertical(id="sidebar"):
                yield Static("[bold]▓▓ WARDRIVE[/]\n[uConsole CM4][/]", id="brand")
                with Vertical(id="nav"):
                    for panel_id, label in self.NAV:
                        cls = "active" if panel_id == "live" else ""
                        yield Button(label, id=f"nav-{panel_id}", classes=cls)
                yield Static("", id="side-hw")
            with Vertical(id="main"):
                with TabbedContent(initial="live"):
                    # 1. LIVE
                    with TabPane("LIVE", id="live"):
                        with Horizontal(id="live-stats"):
                            yield self._card("wifi-aps", "Wi-Fi APs")
                            yield self._card("wifi-clients", "CLIENTS")
                            yield self._card("ble-devices", "BT / BLE")
                            yield self._card("geolocated", "GPS TAGGED")
                        with Vertical(id="live-bottom"):
                            yield Static("[bold]RECENT CAPTURES[/]", classes="section-title")
                            yield DataTable(id="recent-table")
                    # 2. DEVICES
                    with TabPane("DEVICES", id="devices"):
                        with Horizontal(id="filter-row", classes="controls"):
                            yield Input(placeholder="Filter SSID / MAC / vendor...", id="filter-input")
                            yield Button("All", id="dev-all")
                            yield Button("APs", id="dev-ap")
                            yield Button("BLE", id="dev-ble")
                            yield Button("Export CSV (e)", variant="success", id="dev-export")
                        yield DataTable(id="devices-table")
                    # 3. DETAIL
                    with TabPane("DETAIL", id="detail"):
                        yield Static("[bold]DEVICE INSPECTOR[/]  (select a row in Devices)", classes="section-title")
                        with Horizontal(id="detail-grid"):
                            yield Static("", id="detail-info")
                            with Vertical(id="detail-signal"):
                                yield Static("[bold]SIGNAL HISTORY[/]")
                                yield Sparkline([], id="signal-spark")
                    # 4. GPS & MESH
                    with TabPane("GPS & MESH", id="hardware"):
                        yield Static("[bold]GPS / HARDWARE / MESH[/]", classes="section-title")
                        with Horizontal(id="gps-grid"):
                            yield Static("", id="gps-info")
                            yield RichLog(id="nmea-log", markup=True, wrap=False, max_lines=80)
                        yield Static("[bold]ATTACHED RIG[/]", classes="section-title")
                        yield DataTable(id="hw-table")
                        yield Static("[bold]MESH / BTLE CANDIDATES[/]", classes="section-title")
                        yield DataTable(id="mesh-table")
                    # 5. UPLOAD
                    with TabPane("UPLOAD", id="upload"):
                        yield Static("[bold]UPLOAD TO WIGLE / WDGWARS[/]", classes="section-title")
                        yield Static(
                            "[dim]Keys are stored locally with 0600 permissions in ~/.config/wardrive/config.json[/]",
                            classes="sub",
                        )
                        with Horizontal(classes="controls"):
                            yield Label("WiGLE name", classes="key-label")
                            yield Input(value=str(self.cfg.get("wigle_name")), id="wigle-name", placeholder="API name")
                            yield Label("WiGLE token", classes="key-label")
                            yield Input(
                                value=str(self.cfg.get("wigle_token")), id="wigle-token",
                                placeholder="API token", password=True,
                            )
                        with Horizontal(classes="controls"):
                            yield Label("WDGWars key", classes="key-label")
                            yield Input(
                                value=str(self.cfg.get("wdgwars_key")), id="wdg-key",
                                placeholder="64-char API key", password=True,
                            )
                            yield Button("Save keys", id="save-keys")
                        with Horizontal(classes="controls"):
                            yield Button("Export CSV", variant="primary", id="upload-export")
                            yield Button("Upload WiGLE", variant="success", id="up-wigle")
                            yield Button("Upload WDGWars", variant="success", id="up-wdgwars")
                            yield Button("Upload Both", variant="success", id="up-both")
                        yield ProgressBar(total=100, show_eta=False, id="upload-progress")
                        yield RichLog(id="upload-log", markup=True, max_lines=200)
                    # 6. SESSIONS
                    with TabPane("SESSIONS", id="sessions"):
                        yield Static("[bold]CAPTURE FILES[/]  (KismetDB / WiGLE CSV)", classes="section-title")
                        with Horizontal(classes="controls"):
                            yield Button("Refresh", id="sess-refresh")
                            yield Button("Import KismetDB", variant="primary", id="sess-import")
                            yield Button("Open folder", id="sess-open")
                            yield Button("Delete selected", variant="error", id="sess-delete")
                        yield DataTable(id="sessions-table")
                    # 7. SETTINGS
                    with TabPane("SETTINGS", id="settings"):
                        yield Static("[bold]RIG SETTINGS[/]", classes="section-title")
                        with Horizontal(id="settings-grid"):
                            with Vertical(id="settings-left"):
                                yield self._field("Wi-Fi iface", "set-wifi", self.cfg.get("wifi_interface"))
                                yield self._field("BT iface", "set-bt", self.cfg.get("bt_interface"))
                                yield self._field("GPS device", "set-gps", self.cfg.get("gps_device"))
                                yield self._field("GPS baud", "set-baud", self.cfg.get("gps_baud"))
                                yield self._field("Hop speed", "set-hop", self.cfg.get("hop_speed"))
                                yield self._field("Channels", "set-channels", self.cfg.get("channels"))
                                yield self._field("Log dir", "set-logdir", self.cfg.get("log_dir"))
                            with Vertical(id="settings-right"):
                                yield Checkbox("Capture Wi-Fi", value=bool(self.cfg.get("enable_wifi")), id="set-en-wifi")
                                yield Checkbox("Capture Bluetooth", value=bool(self.cfg.get("enable_bt")), id="set-en-bt")
                                yield Checkbox("Use GPS", value=bool(self.cfg.get("enable_gps")), id="set-en-gps")
                                yield Checkbox("Exclude home radius", value=bool(self.cfg.get("exclude_home")), id="set-ex-home")
                                yield self._field("Home lat", "set-home-lat", self.cfg.get("home_lat"))
                                yield self._field("Home lon", "set-home-lon", self.cfg.get("home_lon"))
                                yield self._field("Radius (m)", "set-home-rad", self.cfg.get("home_radius_m"))
                                yield Button("Save settings", variant="success", id="save-settings")
                                yield Static("[dim]Restart capture to apply source/GPS changes.[/]")
                    # 8. LOGS
                    with TabPane("LOGS", id="logs"):
                        yield Static("[bold]KISMET LOG[/]", classes="section-title")
                        with Horizontal(classes="controls"):
                            yield Button("Refresh log", id="log-refresh")
                            yield Button("Stop Kismet", variant="error", id="log-stop")
                        yield RichLog(id="kismet-log", markup=True, wrap=True, max_lines=500)
        yield Footer()

    def _card(self, widget_id: str, label: str) -> Static:
        card = Static(f"[b]0[/]\n{label}", id=widget_id, classes="stat-card")
        return card

    def _field(self, label: str, input_id: str, value: Any) -> Horizontal:
        row = Horizontal(classes="field")
        row.compose_add_child(Label(label))
        row.compose_add_child(Input(value="" if value is None else str(value), id=input_id))
        return row

    # ------------------------------------------------------------------ lifecycle

    def on_mount(self) -> None:
        self._setup_tables()
        self.hw = detect_hardware()
        self._render_hardware()
        self._load_sessions()
        self._load_devices_into_tables()
        self._update_upload_log()
        self._render_kismet_log()
        self._refresh_statusbar()
        self.set_interval(2.0, self._tick)
        self._log_upload("[dim]Ready. Press [bold]s[/bold] to start capture, [bold]e[/bold] to export CSV.[/]")
        # Auto-detect GPS and start reading NMEA only when Kismet is not using the port
        self._maybe_start_gps_reader()

    def _setup_tables(self) -> None:
        recent = self.query_one("#recent-table", DataTable)
        recent.add_columns("Time", "Type", "SSID / Name", "MAC", "Ch", "RSSI", "Lat", "Lon")
        devices = self.query_one("#devices-table", DataTable)
        devices.add_columns("Last seen", "Type", "SSID / Name", "MAC", "Ch", "RSSI", "Auth", "Vendor", "Lat", "Lon")
        hw = self.query_one("#hw-table", DataTable)
        hw.add_columns("Role", "Device", "USB ID", "Driver / Status")
        mesh = self.query_one("#mesh-table", DataTable)
        mesh.add_columns("First seen", "MAC", "Name / Vendor", "Type", "RSSI")
        sessions = self.query_one("#sessions-table", DataTable)
        sessions.add_columns("Modified (UTC)", "File", "Size", "Type")

    def _maybe_start_gps_reader(self) -> None:
        if self.gps_reader and self.gps_reader.running:
            return
        if self.capturing:
            return
        gps_dev = str(self.cfg.get("gps_device") or "")
        if not gps_dev or not os.path.exists(gps_dev):
            return
        self.gps_reader = GpsReader(
            gps_dev,
            int(self.cfg.get("gps_baud", 9600) or 9600),
            state=self.gps,
            on_sentence=self._on_nmea,
        )
        self.gps_reader.start()
        self.query_one("#nmea-log", RichLog).write("[dim]Reading live NMEA from " + escape(gps_dev) + "[/]")

    def _stop_gps_reader(self) -> None:
        if self.gps_reader:
            self.gps_reader.stop()
            self.gps_reader = None

    def _on_nmea(self, sentence: str) -> None:
        def ui() -> None:
            log = self.query_one("#nmea-log", RichLog)
            log.write(escape(sentence))
            self._refresh_statusbar()
            self._render_gps_info()
        self.call_from_thread(ui)

    def _kismet_log_line(self, line: str) -> None:
        def ui() -> None:
            self.query_one("#kismet-log", RichLog).write(escape(line))
        try:
            self.call_from_thread(ui)
        except Exception:
            pass

    def on_unmount(self) -> None:
        self.running = False
        self._stop_gps_reader()
        if self.capturing:
            self.kismet.stop()

    # ------------------------------------------------------------------ tick / capture

    def _toggle_capture(self) -> None:
        try:
            if self.capturing:
                try:
                    self.kismet.stop()
                finally:
                    self.call_from_thread(self._on_capture_stopped)
            else:
                status = self.kismet.start()
                if status.ready:
                    self.session_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
                    self.call_from_thread(self._on_capture_started)
                else:
                    msg = status.error or "Kismet failed to start; see Logs panel"
                    self.call_from_thread(lambda m=msg: self._log_upload(f"[red]{escape(m)}[/]"))
                    self.call_from_thread(self._refresh_statusbar)
        except Exception as exc:
            self.call_from_thread(lambda e=exc: self._log_upload(f"[red]Capture error: {escape(str(e))}[/]"))
            self.call_from_thread(self._refresh_statusbar)
        finally:
            self.call_from_thread(lambda: setattr(self, "_capture_busy", False))

    def _on_capture_started(self) -> None:
        self.capturing = True
        self._capture_busy = False
        self._stop_gps_reader()
        self._update_nav("s", "STOP CAPTURE")
        self._refresh_statusbar()
        self._log_upload("[bold $success]Capture started[/] (Kismet: Wi-Fi + BT + GPS)")
        try:
            self.query_one("#kismet-log", RichLog).write("[bold $success]=== capture started ===[/]")
        except Exception:
            pass

    def _on_capture_stopped(self) -> None:
        self.capturing = False
        self._capture_busy = False
        self._update_nav("s", "START CAPTURE")
        self._refresh_statusbar()
        self._maybe_start_gps_reader()
        self._log_upload("[yellow]Capture stopped[/]")
        self._load_devices_into_tables()
        self._load_sessions()

    def _update_nav(self, button_id: str, label: str) -> None:
        try:
            self.query_one(f"#nav-{button_id}", Button).label = label
        except Exception:
            pass

    def _tick(self) -> None:
        if self.capturing:
            self.run_worker(self._poll_kismet, exclusive=True, thread=True, group="poll")
        else:
            self._refresh_statusbar()
            self._render_gps_info()

    def _poll_kismet(self) -> None:
        client = self.kismet.client
        try:
            status = client.status()
            raw_devices = client.devices()
            gps_data = client.gps()
            sources = client.datasources()
        except (requests.RequestException, ValueError) as exc:
            self.call_from_thread(
                lambda: self._log_upload(f"[red]Kismet poll error: {escape(str(exc))}[/]")
            )
            return
        devices = [normalize_device(d) for d in raw_devices]
        self.store.upsert(devices, self.session_id)
        for dev in devices:
            if dev.signal is not None:
                hist = self.signal_history.setdefault(dev.key, [])
                hist.append(float(dev.signal))
                if len(hist) > 40:
                    del hist[:-40]
        loc = gps_data.get("kismet.common.location.geopoint") if isinstance(gps_data, dict) else None
        if isinstance(loc, (list, tuple)) and len(loc) >= 2:
            try:
                self.gps.latitude, self.gps.longitude = float(loc[0]), float(loc[1])
                self.gps.last_update = time.time()
            except (TypeError, ValueError):
                pass
        self.call_from_thread(
            lambda: self._update_from_poll(status, devices, sources)
        )

    def _update_from_poll(self, status: dict[str, Any], devices: list[Device], sources: list[dict[str, Any]]) -> None:
        stats = self.store.stats()
        for widget_id, value in (
            ("#wifi-aps", stats["aps"]),
            ("#wifi-clients", stats["clients"]),
            ("#ble-devices", stats["ble"]),
            ("#geolocated", stats["geolocated"]),
        ):
            try:
                self.query_one(widget_id, Static).update(f"[b]{value}[/]\n{widget_id[1:].replace('-', ' ').upper()}")
            except Exception:
                pass
        self._fill_recent(devices)
        self._load_devices_into_tables()
        self._render_gps_info()
        self._render_hw_sources(sources)
        self._refresh_statusbar()

    # ------------------------------------------------------------------ rendering

    def _refresh_statusbar(self) -> None:
        try:
            bar = self.query_one("#statusbar", Static)
        except Exception:
            return
        state = "[bold $error]● REC[/]" if self.capturing else "[dim]○ IDLE[/]"
        if self.gps.has_fix and self.gps.latitude is not None and self.gps.longitude is not None:
            gps_txt = f"[bold $success]GPS FIX[/] {self.gps.latitude:.5f},{self.gps.longitude:.5f} ({self.gps.satellites} sats)"
        elif self.gps.latitude is not None and self.gps.longitude is not None and self.gps.age < 15:
            gps_txt = f"[warn]GPS NO-FIX[/] {self.gps.latitude:.5f},{self.gps.longitude:.5f}"
        else:
            gps_txt = "[dim]GPS: no fix[/]"
        stats = self.store.stats()
        bat = self.hw.battery
        bat_txt = f"BAT {bat.get('capacity', '?')}%" if bat else ""
        up = str(self.cfg.get("wigle_name") or "")
        up_txt = f"WiGLE:{escape(up)}" if up else "[dim]keys: unset[/]"
        bar.update(
            f"{state}  │  {gps_txt}  │  AP {stats['aps']}  BT {stats['ble']}  "
            f"GEO {stats['geolocated']}  │  {bat_txt}  │  {up_txt}"
        )

    def _render_hardware(self) -> None:
        table = self.query_one("#hw-table", DataTable)
        table.clear()
        roles = {
            "Wi-Fi": ("Alfa Wi-Fi", self.cfg.get("wifi_interface"), self.cfg.get("enable_wifi")),
            "GPS/Serial": ("GPS dongle", self.cfg.get("gps_device"), self.cfg.get("enable_gps")),
            "LoRa/Mesh": ("LoRa / Mesh", "-", None),
            "Other": ("Other USB", "-", None),
        }
        for dev in self.hw.usb:
            role, expected, enabled = roles.get(dev.category, ("Other", "-", None))
            status = dev.driver or "no driver"
            if dev.category == "LoRa/Mesh" and not dev.driver:
                status = "CH341 raw (needs mesh driver/firmware)"
            if expected and str(expected) not in dev.description and dev.category != "Other":
                status += " · check config"
            table.add_row(role, dev.description, dev.vid_pid, status, key=dev.vid_pid + dev.bus + dev.dev)
        if not self.hw.usb:
            table.add_row("USB hub", "No external USB devices detected", "-", "plug in extender + Alfa + GPS + mesh", key="none")
        bt_status = ", ".join(self.hw.hci) or "none"
        table.add_row("Bluetooth", "uConsole built-in HCI", "-", bt_status, key="bt")
        table.add_row("Battery", self.hw.battery.get("name", "none"), "-",
                      f"{self.hw.battery.get('capacity', '?')}% ({self.hw.battery.get('voltage', 0) / 1e6:.2f} V)"
                      if self.hw.battery else "n/a", key="bat")

        side = self.query_one("#side-hw", Static)
        wifi_ok = any(u.category == "Wi-Fi" and u.driver.startswith(("rtl88", "88XX")) for u in self.hw.usb)
        gps_ok = any(u.category == "GPS/Serial" for u in self.hw.usb)
        side.update(
            f"[bold]RIG[/]\n"
            f"Alfa:  [{'ok' if wifi_ok else 'bad'}]{'READY' if wifi_ok else 'MISSING'}[/]\n"
            f"GPS:   [{'ok' if gps_ok else 'bad'}]{'READY' if gps_ok else 'MISSING'}[/]\n"
            f"BT:    [ok]{'ON' if self.hw.hci else 'OFF'}[/]\n"
            f"Mesh:  {'[warn]CH341[/]' if any(u.category == 'LoRa/Mesh' for u in self.hw.usb) else '[dim]none[/]'}"
        )
        self._render_gps_info()

    def _render_hw_sources(self, sources: list[dict[str, Any]]) -> None:
        if not sources:
            return
        table = self.query_one("#hw-table", DataTable)
        for src in sources:
            name = src.get("kismet.datasource.name") or src.get("kismet.datasource.source_name") or "?"
            iface = src.get("kismet.datasource.interface") or "?"
            running = src.get("kismet.datasource.running", "?")
            table.add_row("Kismet src", str(name), str(iface), f"running={running}", key=f"src-{name}")

    def _render_gps_info(self) -> None:
        g = self.gps
        try:
            info = self.query_one("#gps-info", Static)
        except Exception:
            return
        fix = "[bold $success]3D FIX[/]" if g.has_fix else "[yellow]NO FIX[/]"
        lines = [
            f"[bold]GPS[/]  {fix}   quality={g.fix_quality}  sats={g.satellites}  hdop={g.hdop}",
            f"Lat: {g.latitude if g.latitude is not None else '--'}   Lon: {g.longitude if g.longitude is not None else '--'}",
            f"Alt: {g.altitude if g.altitude is not None else '--'} m   Speed: {g.speed_kmh if g.speed_kmh is not None else '--'} km/h",
            f"UTC: {g.utc_time} {g.utc_date}   Sentences: {g.sentences}",
            f"Device: {self.cfg.get('gps_device')} @ {self.cfg.get('gps_baud')} baud  ({'live NMEA' if self.gps_reader and self.gps_reader.running else 'via Kismet' if self.capturing else 'idle'})",
        ]
        info.update("\n".join(lines))

    def _fill_recent(self, devices: list[Device]) -> None:
        table = self.query_one("#recent-table", DataTable)
        table.clear()
        for dev in sorted(devices, key=lambda d: d.last_time, reverse=True)[:80]:
            table.add_row(
                datetime.fromtimestamp(dev.last_time, timezone.utc).strftime("%H:%M:%S"),
                dev.wigle_type,
                dev.name or "",
                dev.mac,
                dev.channel,
                str(dev.signal if dev.signal is not None else ""),
                f"{dev.lat:.4f}" if dev.lat is not None else "",
                f"{dev.lon:.4f}" if dev.lon is not None else "",
                key=dev.key,
            )

    def _load_devices_into_tables(self, search: str = "", kind: str = "") -> None:
        try:
            q = self.query_one("#filter-input", Input)
        except Exception:
            q = None
        if search == "" and q is not None and not self._filter_active:
            search = str(q.value)
        devices = self.store.devices(search=search, kind=kind, limit=500)
        table = self.query_one("#devices-table", DataTable)
        table.clear()
        for dev in devices:
            table.add_row(
                datetime.fromtimestamp(dev.last_time, timezone.utc).strftime("%Y-%m-%d %H:%M"),
                dev.kind,
                dev.name,
                dev.mac,
                dev.channel,
                str(dev.signal if dev.signal is not None else ""),
                dev.auth,
                dev.manuf[:26],
                f"{dev.lat:.4f}" if dev.lat is not None else "",
                f"{dev.lon:.4f}" if dev.lon is not None else "",
                key=dev.key,
            )
        mesh = self.query_one("#mesh-table", DataTable)
        mesh.clear()
        for dev in devices:
            text = (dev.name + " " + dev.mac + " " + dev.manuf).lower()
            if dev.is_ble and any(word in text for word in ("mesh", "lora", "t-beam", "rak", "meshtastic")):
                mesh.add_row(
                    dev.first_seen_utc, dev.mac, dev.name or dev.manuf, dev.kind,
                    str(dev.signal if dev.signal is not None else ""), key=dev.key,
                )
        if mesh.row_count == 0:
            for dev in [d for d in devices if d.is_ble][:12]:
                mesh.add_row(
                    dev.first_seen_utc, dev.mac, dev.name or dev.manuf, dev.kind,
                    str(dev.signal if dev.signal is not None else ""), key=dev.key,
                )

    def _show_detail(self, key: str) -> None:
        self.selected_key = key
        dev = self.store.get(key)
        if dev is None:
            return
        info = self.query_one("#detail-info", Static)
        rows = [
            ("SSID / Name", dev.name or "(hidden)"),
            ("MAC", dev.mac),
            ("Type", dev.kind),
            ("Encryption", dev.auth or "open/none"),
            ("Channel / Freq", f"{dev.channel} / {dev.frequency} MHz"),
            ("RSSI", f"{dev.signal} dBm" if dev.signal is not None else "n/a"),
            ("Vendor", dev.manuf or "Unknown"),
            ("First seen (UTC)", dev.first_seen_utc),
            ("Last seen (UTC)", datetime.fromtimestamp(dev.last_time, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
            ("Packets", str(dev.packets)),
            ("Position", f"{dev.lat:.6f}, {dev.lon:.6f}" if dev.lat is not None and dev.lon is not None else "none"),
            ("Kismet key", dev.key),
        ]
        info.update("\n".join(f"[bold $primary]{k:<18}[/] {escape(str(v))}" for k, v in rows))
        spark = self.query_one("#signal-spark", Sparkline)
        spark.data = self.signal_history.get(key, [float(dev.signal or -90)])

    def _render_kismet_log(self) -> None:
        self.query_one("#kismet-log", RichLog).clear()
        for line in tail_log(250).splitlines():
            self.query_one("#kismet-log", RichLog).write(escape(line))

    def _update_upload_log(self) -> None:
        log = self.query_one("#upload-log", RichLog)
        log.clear()
        for row in self.store.uploads(20):
            color = "green" if row["status"] == "OK" else "red"
            log.write(
                f"[dim]{datetime.fromtimestamp(row['ts'], timezone.utc).strftime('%H:%M:%S')}[/] "
                f"[{color}]{escape(row['target'].upper())} {escape(row['status'])}[/] "
                f"{escape(row['filename'])} ({row['rows']} rows): {escape(row['detail'][:120])}"
            )

    # ------------------------------------------------------------------ data files

    def _load_sessions(self) -> None:
        table = self.query_one("#sessions-table", DataTable)
        table.clear()
        self.cfg.log_path.mkdir(parents=True, exist_ok=True)
        files = sorted(
            [p for p in self.cfg.log_path.iterdir() if p.suffix in (".kismet", ".csv", ".wiglecsv")],
            key=lambda p: p.stat().st_mtime, reverse=True,
        )
        for path in files:
            ts = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M")
            table.add_row(ts, path.name, f"{path.stat().st_size / 1024:.1f} KiB", path.suffix, key=str(path))

    def _import_kismetdb(self, path: Path) -> int:
        added = 0
        with sqlite3.connect(path) as con:
            con.row_factory = sqlite3.Row
            for row in con.execute("SELECT device, first_time FROM devices"):
                try:
                    d = json.loads(row["device"])
                    dev = normalize_device(d)
                    if dev.mac and (dev.is_ap or dev.is_ble or dev.is_wifi):
                        if self.store.upsert([dev], "import"):
                            added += 1
                except (ValueError, TypeError):
                    continue
        return added

    # ------------------------------------------------------------------ actions

    def export_csv_worker(self, upload_targets: list[str] | None = None) -> None:
        self.run_worker(lambda: self._export_csv(upload_targets), thread=True, group="export")

    def _export_csv(self, upload_targets: list[str] | None = None) -> None:
        devices = self.store.devices(limit=100000)
        gps_lat = self.gps.latitude
        gps_lon = self.gps.longitude
        csv_text, rows = to_wigle_csv(devices, self.cfg, gps_lat, gps_lon)
        self.cfg.log_path.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        out = self.cfg.log_path / f"wardrive-{ts}.csv"
        out.write_text(csv_text)
        self.last_csv = out
        self.call_from_thread(
            lambda: self._log_upload(f"[bold $success]Exported[/] {escape(out.name)} ({rows} records)")
        )
        self.call_from_thread(self._load_sessions)
        if upload_targets:
            for target in upload_targets:
                result = upload_csv(
                    self.cfg, target, out,
                    on_progress=lambda msg: self.call_from_thread(
                        lambda m=msg: self._log_upload(escape(m))
                    ),
                )
                self.store.log_upload(target, out.name, rows, "OK" if result.ok else "FAIL", result.detail)
                self.call_from_thread(self._update_upload_log)
                self.call_from_thread(
                    lambda r=result: self._log_upload(
                        f"[bold {'green' if r.ok else 'red'}]{r.target.upper()} {'OK' if r.ok else 'FAILED'}[/]: "
                        f"{escape(r.detail[:220])}"
                    )
                )

    def _log_upload(self, markup: str) -> None:
        try:
            self.query_one("#upload-log", RichLog).write(markup)
        except Exception:
            pass

    def action_toggle_capture(self) -> None:
        if getattr(self, "_capture_busy", False) and not self.capturing:
            self._log_upload("[yellow]Capture start already in progress...[/]")
            return
        self._capture_busy = True
        self.query_one("#statusbar", Static).update("Starting/stopping Kismet...")
        # allow stop to run even if a start is in-flight
        self.run_worker(self._toggle_capture, thread=True, exclusive=False, group="capture")

    def action_export_csv(self) -> None:
        self.export_csv_worker()
        self.switch_panel("upload")

    def action_refresh_all(self) -> None:
        self.hw = detect_hardware()
        self._render_hardware()
        self._load_sessions()
        self._load_devices_into_tables()
        self._render_kismet_log()
        self._refresh_statusbar()
        self._log_upload("[dim]Refreshed[/]")

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_switch_panel(self, panel_id: str) -> None:
        try:
            self.query_one(TabbedContent).active = panel_id
        except Exception:
            return
        for pid, _ in self.NAV:
            try:
                btn = self.query_one(f"#nav-{pid}", Button)
                btn.remove_class("active")
            except Exception:
                pass
        try:
            self.query_one(f"#nav-{panel_id}", Button).add_class("active")
        except Exception:
            pass
        if panel_id == "sessions":
            self._load_sessions()
        elif panel_id == "logs":
            self._render_kismet_log()
        elif panel_id == "upload":
            self._update_upload_log()
        elif panel_id == "hardware":
            self.hw = detect_hardware()
            self._render_hardware()

    # ------------------------------------------------------------------ events

    _filter_active = False

    def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid.startswith("nav-"):
            self.action_switch_panel(bid[4:])
        elif bid in ("dev-all", "dev-ap", "dev-ble"):
            kind = "" if bid == "dev-all" else ("ap" if bid == "dev-ap" else "ble")
            self.query_one("#filter-input", Input).value = ""
            self._filter_active = False
            self._load_devices_into_tables(kind=kind)
        elif bid in ("dev-export", "upload-export"):
            self.export_csv_worker()
        elif bid == "save-keys":
            self.cfg.update({
                "wigle_name": self.query_one("#wigle-name", Input).value.strip(),
                "wigle_token": self.query_one("#wigle-token", Input).value.strip(),
                "wdgwars_key": self.query_one("#wdg-key", Input).value.strip(),
            })
            self.cfg.save()
            self._refresh_statusbar()
            self._log_upload("[bold $success]Upload keys saved[/] (0600)")
        elif bid in ("up-wigle", "up-wdgwars", "up-both"):
            targets = {
                "up-wigle": ["wigle"],
                "up-wdgwars": ["wdgwars"],
                "up-both": ["wigle", "wdgwars"],
            }[bid]
            self.export_csv_worker(upload_targets=targets)
        elif bid == "sess-refresh":
            self._load_sessions()
        elif bid == "sess-open":
            subprocess.run(["xdg-open", str(self.cfg.log_path)], check=False)
        elif bid == "sess-import":
            table = self.query_one("#sessions-table", DataTable)
            if table.cursor_row is not None and table.row_count:
                name = str(table.get_row_at(table.cursor_row)[1])
                path = self.cfg.log_path / name
                if path.suffix == ".kismet":
                    count = self._import_kismetdb(path)
                    self._log_upload(f"[success]Imported {count} devices from {escape(name)}[/]")
                    self._load_devices_into_tables()
                else:
                    self._log_upload("[yellow]Only .kismet files can be imported; CSV is already uploadable.[/]")
        elif bid == "sess-delete":
            table = self.query_one("#sessions-table", DataTable)
            if table.cursor_row is not Nonrow_count:
                name = str(table.get_row_at(table.cursor_row)[1])
                path = self.cfg.log_path / name
                self.push_screen(
                    ConfirmScreen(f"Delete {name}?"),
                    lambda yes: self._delete_file(path) if yes else None,
                )
        elif bid == "save-settings":
            self.cfg.update({
                "wifi_interface": self.query_one("#set-wifi", Input).value.strip(),
                "bt_interface": self.query_one("#set-bt", Input).value.strip(),
                "gps_device": self.query_one("#set-gps", Input).value.strip(),
                "gps_baud": int(self.query_one("#set-baud", Input).value.strip() or 9600),
                "hop_speed": self.query_one("#set-hop", Input).value.strip() or "5/sec",
                "channels": self.query_one("#set-channels", Input).value.strip(),
                "log_dir": self.query_one("#set-logdir", Input).value.strip() or str(Path.home() / "wardrive"),
                "enable_wifi": self.query_one("#set-en-wifi", Checkbox).value,
                "enable_bt": self.query_one("#set-en-bt", Checkbox).value,
                "enable_gps": self.query_one("#set-en-gps", Checkbox).value,
                "exclude_home": self.query_one("#set-ex-home", Checkbox).value,
                "home_lat": float(self.query_one("#set-home-lat", Input).value.strip() or 0),
                "home_lon": float(self.query_one("#set-home-lon", Input).value.strip() or 0),
                "home_radius_m": float(self.query_one("#set-home-rad", Input).value.strip() or 0),
            })
            self.cfg.save()
            self.hw = detect_hardware()
            self._render_hardware()
            self._log_upload("[bold $success]Settings saved[/]")
        elif bid == "log-refresh":
            self._render_kismet_log()
        elif bid == "log-stop":
            self.kismet.stop()
            self.capturing = False
            self._update_nav("s", "START CAPTURE")
            self._refresh_statusbar()

    def _delete_file(self, path: Path) -> None:
        if path.exists():
            path.unlink()
            self._log_upload(f"[yellow]Deleted {escape(path.name)}[/]")
            self._load_sessions()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id in ("devices-table", "recent-table"):
            self._show_detail(event.row_key.value)
            if event.data_table.id == "recent-table":
                self.action_switch_panel("detail")

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter-input":
            self._filter_active = bool(event.value)
            self._load_devices_into_tables(search=event.value)


def main() -> None:
    app = WardriveApp()
    app.run()


if __name__ == "__main__":
    main()
