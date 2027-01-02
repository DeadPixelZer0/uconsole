#!/usr/bin/env python3
"""wififu - Arasaka-themed Wi-Fi recon/pentest TUI for uConsole (Kali/Alfa)."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

from rich.markup import escape
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button, DataTable, Footer, Header, RichLog, Static,
)

from wififu_core.actions import ActionResult, run_capture
from wififu_core.models import AccessPoint
from wififu_core.scanner import list_interfaces, scan_iw, scan_nmcli

CAP_DIR = Path.home() / "captures" / "wififu"

# Arasaka palette
RED = "#ff2a2a"
CRIMSON = "#8b0000"
GOLD = "#ffb800"
BONE = "#e8edf0"
STEEL = "#1b222b"
VOID = "#05070a"

ARASAKA_BANNER = (
    f"[{RED}]▓▓[/{RED}] [{GOLD}]ARASAKA CORPORATION[/{GOLD}]  "
    f"[dim]// SEC-OPS WIRELESS DIVISION // AUTHORIZED PERSONNEL ONLY[/]"
)


def panel_title(label: str) -> Static:
    return Static(f"[{RED}]▌[/{RED}] [{GOLD}]{label}[/{GOLD}] [{RED}]▐[/{RED}]", classes="panel-title")


class Confirm(ModalScreen[bool]):
    CSS = f"""
    Confirm {{ align: center middle; }}
    #box {{
        width: 74; height: auto; border: thick {RED};
        background: #0b0507; padding: 1 2;
    }}
    #msg {{ color: {BONE}; margin: 1 0; }}
    #btns {{ height: 3; align: center middle; }}
    #btns Button {{ margin: 0 1; }}
    """

    BINDINGS = [Binding("escape", "abort", "Abort", show=False)]

    def __init__(self, msg: str) -> None:
        super().__init__()
        self.msg = msg

    def action_abort(self) -> None:
        self.dismiss(False)

    def compose(self) -> ComposeResult:
        with Vertical(id="box"):
            yield Static(f"[{RED}]⚠ ARASAKA // OPERATION CONFIRMATION[/{RED}]\n\n" + self.msg, id="msg")
            with Horizontal(id="btns"):
                yield Button("EXECUTE", variant="error", id="yes")
                yield Button("ABORT", variant="primary", id="no")

    def on_button_pressed(self, e: Button.Pressed) -> None:
        self.dismiss(e.button.id == "yes")


class Wififu(App[None]):
    CSS = f"""
    $red: {RED};
    $crimson: {CRIMSON};
    $gold: {GOLD};
    $bone: {BONE};

    Screen {{ background: {VOID}; color: {BONE}; }}
    Header {{
        background: #140508; color: {RED};
        border-bottom: solid {CRIMSON};
    }}
    Footer {{ background: #140508; color: #b98c8c; }}
    Footer .footer--key {{ background: #3a080c; color: {GOLD}; }}

    #top {{
        height: 2; background: #0d0406;
        border-bottom: solid {CRIMSON};
        padding: 0 1; content-align: left middle;
    }}
    #main {{ height: 1fr; }}
    #left {{
        width: 3fr; border-right: solid {CRIMSON};
        padding: 0 1; background: {VOID};
    }}
    #right {{ width: 2fr; padding: 0 1; background: {VOID}; }}

    .panel-title {{ color: {GOLD}; text-style: bold; height: 1; }}
    #graph {{
        height: 11; border: solid {CRIMSON};
        background: #0a0709; padding: 0 1; margin-bottom: 1;
    }}
    #ap-table {{
        height: 1fr; border: solid {CRIMSON};
        background: #090609;
    }}
    DataTable > .datatable--header {{
        background: #2a0608; color: {GOLD};
        text-style: bold;
    }}
    DataTable > .datatable--cursor {{ background: #5c0a10; color: #ffffff; }}
    DataTable > .datatable--highlight {{ background: #26080c; }}

    #details {{
        height: 7; border: solid {CRIMSON};
        background: #0a0709; padding: 1; margin-bottom: 1;
        color: {BONE};
    }}
    #actions {{
        height: auto; border: solid {CRIMSON};
        background: #0a0709; padding: 1; margin-bottom: 1;
    }}
    .action-row {{ height: auto; }}
    Button {{
        height: 3; min-width: 14;
        background: #140b0e; color: {BONE};
        border: solid {CRIMSON};
    }}
    Button:focus {{ border: solid {RED}; background: #38080e; color: #ffffff; }}
    Button.-error {{ background: #5e060c; border: solid {RED}; color: #ffffff; }}
    Button.-error:focus {{ background: {RED}; color: #000000; }}
    Button.-warning {{ background: #3a2404; border: solid {GOLD}; color: {GOLD}; }}
    Button.-warning:focus {{ background: {GOLD}; color: #000000; }}
    Button.-success {{ background: #0b2417; border: solid #1f6b47; color: #7dffbf; }}
    Button.-success:focus {{ background: #1f6b47; color: #ffffff; }}

    #log {{
        height: 1fr; min-height: 3;
        border: solid {CRIMSON};
        background: #080507;
    }}
    """

    BINDINGS = [
        Binding("r", "scan", "Rescan", show=True),
        Binding("m", "toggle_monitor", "Monitor", show=True),
        Binding("i", "cycle_iface", "Iface", show=True),
        Binding("q", "quit", "Quit", show=True),
        Binding("1", "do_action('deauth')", "Deauth", show=True),
        Binding("2", "do_action('capture')", "Capture", show=True),
        Binding("3", "do_action('wps')", "WPS", show=True),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.title = "ARASAKA // WIFIFU"
        self.aps: list[AccessPoint] = []
        self.selected: AccessPoint | None = None
        self.iface = self._default_iface()
        self.scanning = False
        self.monitor_mode = False
        self.monitor_busy = False

    def _default_iface(self) -> str:
        ifaces = list_interfaces()
        for name in ("wlan1", "wlan1mon", "wlan0mon", "wlan0"):
            if name in ifaces:
                return name
        return ifaces[0] if ifaces else "wlan1"

    def _iface_is_monitor(self, iface: str | None = None) -> bool:
        name = iface or self.iface
        txt = ""
        for cmd in (["iw", "dev", name, "info"], ["sudo", "-n", "iw", "dev", name, "info"]):
            try:
                out = subprocess.run(cmd, text=True, capture_output=True, timeout=5)
                txt = (out.stdout or "") + (out.stderr or "")
            except Exception:
                txt = ""
            if txt.strip():
                break
        for line in txt.splitlines():
            line = line.strip().lower()
            if line == "type monitor" or line.startswith("type monitor"):
                return True
        # Some systems report "type monitor" under different spacing/casing only; be defensive.
        if "type monitor" in txt.lower():
            return True
        return name.endswith("mon")

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="top"):
            yield Static(ARASAKA_BANNER, id="status")
        with Horizontal(id="main"):
            with Vertical(id="left"):
                yield panel_title("SIGNAL MATRIX // NEARBY ACCESS POINTS")
                yield Static("Awaiting sweep... press [bold]r[/] to scan.", id="graph")
                yield panel_title("DISCOVERED NETWORKS // SELECT TARGET")
                yield DataTable(id="ap-table")
            with ScrollableContainer(id="right"):
                yield panel_title("TARGET DOSSIER")
                yield Static("No target acquired.", id="details")
                yield panel_title("OFFENSIVE / RECON PROTOCOLS")
                with Vertical(id="actions"):
                    with Horizontal(classes="action-row"):
                        yield Button("DEAUTH x5 [1]", variant="error", id="act-deauth")
                        yield Button("CAPTURE 30s [2]", variant="warning", id="act-capture")
                    with Horizontal(classes="action-row"):
                        yield Button("WPS SCAN [3]", variant="primary", id="act-wps")
                        yield Button("AIRODUMP", variant="primary", id="act-airodump")
                    with Horizontal(classes="action-row"):
                        yield Button("RESCAN [r]", variant="success", id="act-scan")
                        yield Button("MONITOR [m]", id="act-mon")
                yield panel_title("COMMS LOG")
                yield RichLog(id="log", markup=True, wrap=True, max_lines=400)
        yield Footer()

    def on_mount(self) -> None:
        t = self.query_one("#ap-table", DataTable)
        t.add_columns("SSID", "BSSID", "CH", "SIG", "BAR", "SECURITY")
        t.cursor_type = "row"
        t.focus()
        CAP_DIR.mkdir(parents=True, exist_ok=True)
        self.log_msg(f"[{GOLD}]ARASAKA SEC-OPS TERMINAL ONLINE[/]")
        self.log_msg("[dim]Authorized testing only. Select a network to load target dossier.[/]")
        self.run_worker(self.action_scan())

    def log_msg(self, msg: str) -> None:
        self.query_one("#log", RichLog).write(msg)

    def _update_status(self, extra: str = "") -> None:
        mon = self._iface_is_monitor()
        self.monitor_mode = mon
        mode = "MONITOR" if mon else "MANAGED"
        mode_col = GOLD if mon else "#7a8b94"
        self.query_one("#status", Static).update(
            f"{ARASAKA_BANNER}  [{GOLD}]▸[/{GOLD}] iface:[bold {BONE}] {escape(self.iface)}[/] "
            f"[{mode_col}]({mode})[/{mode_col}]  "
            f"targets:[bold {RED}]{len(self.aps):>2}[/]  {escape(extra)}"
        )

    def _render_graph(self) -> None:
        if not self.aps:
            self.query_one("#graph", Static).update(f"[{RED}][ NO SIGNALS DETECTED ][/{RED}]")
            return
        lines = []
        top = self.aps[:10]
        max_name = max(len(a.label[:18]) for a in top)
        for i, ap in enumerate(top, 1):
            sig = ap.signal
            pct = max(0, min(100, 2 * (sig + 100))) if sig <= 0 else min(100, sig)
            bars = int(round(pct / 5))
            color = RED if pct > 60 else (GOLD if pct > 30 else "#7a2b2b")
            name = ap.label[:18].ljust(max_name)
            sel = self.selected and self.selected.key == ap.key
            marker = f"[{GOLD}]▶[/{GOLD}]" if sel else " "
            lines.append(
                f"{marker}[{GOLD}]{i:>2}[/{GOLD}] {escape(name)} "
                f"[{color}]{'█'*bars}[/{color}][dim]{'░'*(20-bars)}[/dim] "
                f"[{GOLD}]{sig:>4}[/{GOLD}] ch{ap.channel:<3} {escape(ap.security[:10])}"
            )
        self.query_one("#graph", Static).update("\n".join(lines))

    def _render_table(self) -> None:
        table = self.query_one("#ap-table", DataTable)
        table.clear()
        for ap in self.aps:
            sig = ap.signal
            pct = max(0, min(100, 2 * (sig + 100))) if sig <= 0 else min(100, sig)
            filled = int(pct / 10)
            bar = f"[{RED}]{'█'*filled}[/{RED}][dim]{'░'*(10-filled)}[/dim]"
            table.add_row(ap.label[:28], ap.bssid, ap.channel, str(sig), bar, ap.security[:18], key=ap.key)
        self._render_graph()

    def _render_details(self) -> None:
        ap = self.selected
        if not ap:
            self.query_one("#details", Static).update(f"[{RED}]NO TARGET ACQUIRED[/]\n[dim]Select a network from the matrix.[/]")
            return
        self.query_one("#details", Static).update(
            f"[{GOLD}]SSID  [/] {escape(ap.label)}\n"
            f"[{GOLD}]BSSID [/] {ap.bssid}\n"
            f"[{GOLD}]CH/FREQ[/] {ap.channel} / {ap.freq}\n"
            f"[{GOLD}]SIGNAL[/] [{RED}]{ap.signal}[/{RED}]  ({ap.signal_bar(14)})\n"
            f"[{GOLD}]AUTH  [/] {escape(ap.security)}"
        )

    def _select_by_key(self, key: str) -> None:
        for ap in self.aps:
            if ap.key == key:
                self.selected = ap
                self._render_details()
                self._render_graph()
                self.log_msg(f"[{GOLD}]TARGET LOCKED[/] {escape(ap.label)} ({ap.bssid}) ch {ap.channel}")
                break

    async def action_scan(self) -> bool:
        if self.scanning:
            return True
        self.scanning = True
        self._update_status(f"[{GOLD}]SWEEPING...[/]")
        self.log_msg(f"[{GOLD}]Sweeping spectrum on {escape(self.iface)}...[/]")
        self.run_worker(self._do_scan, thread=True, exclusive=True, group="scan")
        return True

    def _do_scan(self) -> None:
        iface = self.iface
        aps = scan_nmcli(iface.replace("mon", ""))
        if not aps:
            aps = scan_iw(iface.replace("mon", "") or iface)
        if not aps and iface.endswith("mon"):
            aps = scan_nmcli(iface[:-3])
        self.call_from_thread(self._scan_done, aps)

    def _scan_done(self, aps: list[AccessPoint]) -> None:
        self.scanning = False
        self.aps = aps
        if self.selected:
            for ap in aps:
                if ap.key == self.selected.key:
                    self.selected = ap
                    break
        elif aps:
            self.selected = aps[0]
        self._render_table()
        self._render_details()
        self.monitor_mode = self._iface_is_monitor()
        self._update_status("SWEEP COMPLETE")
        mode = "MONITOR" if self.monitor_mode else "MANAGED"
        self.log_msg(f"[{RED}]{len(aps):>2}[/{RED}] networks acquired. [{GOLD}]iface={escape(self.iface)} mode={mode}[/]")

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self._select_by_key(event.row_key.value)

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        self._select_by_key(event.row_key.value)

    async def action_toggle_monitor(self) -> bool:
        if self.monitor_busy:
            self.log_msg("[yellow]Monitor mode switch already in progress...[/]")
            return True
        self.monitor_busy = True
        self.log_msg(f"[{GOLD}]Switching interface mode for {escape(self.iface)}...[/]")
        self.run_worker(self._do_toggle_monitor, thread=True, group="monitor")
        return True

    async def action_cycle_iface(self) -> bool:
        ifaces = list_interfaces() or ["wlan0", "wlan1"]
        idx = (ifaces.index(self.iface) + 1) % len(ifaces) if self.iface in ifaces else 0
        self.iface = ifaces[idx]
        self.monitor_mode = self.iface.endswith("mon")
        self._update_status("IFACE REASSIGNED")
        self.log_msg(f"[{GOLD}]Interface → {escape(self.iface)}[/]")
        await self.action_scan()
        return True

    def _do_toggle_monitor(self) -> None:
        iface = self.iface
        try:
            mon_now = self._iface_is_monitor(iface)
            if mon_now or iface.endswith("mon"):
                cmds = [
                    ["sudo", "-n", "airmon-ng", "stop", iface],
                    ["sudo", "-n", "ip", "link", "set", iface[:-3] if iface.endswith('mon') else iface, "up"],
                ]
                base = iface[:-3] if iface.endswith("mon") else iface
            else:
                cmds = [["sudo", "-n", "airmon-ng", "start", iface]]
                base = iface + "mon"
            out = []
            ok = True
            for cmd in cmds:
                r = subprocess.run(cmd, text=True, capture_output=True)
                out.append("$ " + " ".join(cmd))
                out.append((r.stdout or "") + (r.stderr or ""))
                if r.returncode != 0:
                    ok = False
            ifaces = list_interfaces()
            # Re-read actual monitor state; some drivers keep the same interface name.
            new_iface = iface
            if base in ifaces:
                new_iface = base
            elif iface in ifaces:
                new_iface = iface
            elif iface.endswith("mon") and iface[:-3] in ifaces:
                new_iface = iface[:-3]
            elif ifaces:
                # prefer a monitor-mode interface, else keep previous
                for cand in ifaces:
                    if self._iface_is_monitor(cand):
                        new_iface = cand
                        break
            self.call_from_thread(self._monitor_done, ok, new_iface, "\n".join(out)[-3000:])
        except Exception as exc:
            self.call_from_thread(self._monitor_done, False, iface, str(exc))

    def _monitor_done(self, ok: bool, iface: str, out: str) -> None:
        self.monitor_busy = False
        self.iface = iface
        self.monitor_mode = self._iface_is_monitor(iface)
        mode = "MONITOR" if self.monitor_mode else "MANAGED"
        self.log_msg(
            (f"[{GOLD}]Interface mode updated[/]" if ok else "[yellow]Monitor command finished with warnings[/]")
            + f" iface={escape(self.iface)} mode={mode}"
        )
        for line in out.strip().splitlines()[-12:]:
            self.log_msg("[dim]" + escape(line) + "[/dim]")
        self._update_status()

    async def action_do_action(self, name: str) -> bool:
        mapping = {"deauth": "act-deauth", "capture": "act-capture", "wps": "act-wps"}
        bid = mapping.get(name)
        if bid:
            self._handle_action(bid)
        return True

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        bid = event.button.id or ""
        if bid == "act-scan":
            await self.action_scan()
            return
        if bid == "act-mon":
            await self.action_toggle_monitor()
            return
        if bid.startswith("act-"):
            self._handle_action(bid)

    def _handle_action(self, bid: str) -> None:
        ap = self.selected
        if not ap:
            self.log_msg(f"[{RED}]NO TARGET SELECTED[/]")
            return
        iface = self.iface
        mon_iface = iface if iface.endswith("mon") else iface + "mon"
        ifaces = list_interfaces()
        if mon_iface not in ifaces:
            # Prefer any interface that is actually in monitor mode.
            for cand in ifaces:
                if self._iface_is_monitor(cand):
                    mon_iface = cand
                    break
            else:
                for cand in ("wlan1mon", "wlan0mon", "wlan1", "wlan0"):
                    if cand in ifaces:
                        mon_iface = cand
                        break

        bssid, ssid = ap.bssid, ap.ssid
        ch = ap.channel or "1"
        safe = bssid.replace(":", "").lower()
        cap_prefix = CAP_DIR / f"{safe}-{time.strftime('%Y%m%d-%H%M%S')}"

        if bid == "act-deauth":
            cmd = ["sudo", "-n", "aireplay-ng", "--deauth", "5", "-a", bssid, mon_iface]
            warn = (
                f"[bold {RED}]TRANSMIT 5 DEAUTH FRAMES[/] to {escape(ssid or bssid)} "
                f"({bssid}) via {escape(mon_iface)}?\n\n"
                "[dim]Disruptive operation — authorized testing only.[/dim]"
            )
        elif bid == "act-capture":
            cmd = [
                "sudo", "-n", "timeout", "30", "airodump-ng",
                "--bssid", bssid, "--channel", ch,
                "-w", str(cap_prefix), "--output-format", "pcap,csv", mon_iface,
            ]
            warn = f"Capture 30s of target traffic from {escape(ssid or bssid)} (ch {ch})?\n[dim]Output: {escape(str(cap_prefix))}.*[/dim]"
        elif bid == "act-wps":
            cmd = ["sudo", "-n", "timeout", "20", "wash", "-i", mon_iface, "-j"]
            warn = f"Run WPS scan (wash, 20s) on {escape(mon_iface)}?"
        elif bid == "act-airodump":
            cmd = ["sudo", "-n", "timeout", "25", "airodump-ng", "--bssid", bssid, "--channel", ch, mon_iface]
            warn = f"Run airodump-ng target view (25s) for {escape(ssid or bssid)}?"
        else:
            return

        # Accept interface if it is actually in monitor mode (name may stay wlan0/wlan1 on some drivers).
        chosen = None
        for cand in (mon_iface, iface, self.iface):
            if cand and self._iface_is_monitor(cand):
                chosen = cand
                break
        if chosen is None:
            # pick any known monitor interface as last resort
            for cand in ifaces:
                if self._iface_is_monitor(cand):
                    chosen = cand
                    break
        if chosen is None:
            self.log_msg(
                f"[{RED}]OPERATION DENIED[/] monitor mode required "
                f"(press [bold]m[/bold]; iface={escape(self.iface)} available={escape(', '.join(ifaces))})."
            )
            return
        mon_iface = chosen
        # rebuild commands with the verified monitor interface
        if bid == "act-deauth":
            cmd = ["sudo", "-n", "aireplay-ng", "--deauth", "5", "-a", bssid, mon_iface]
            warn = (
                f"[bold {RED}]TRANSMIT 5 DEAUTH FRAMES[/] to {escape(ssid or bssid)} "
                f"({bssid}) via {escape(mon_iface)}?\n\n"
                "[dim]Disruptive operation — authorized testing only.[/dim]"
            )
        elif bid == "act-capture":
            cmd = [
                "sudo", "-n", "timeout", "30", "airodump-ng",
                "--bssid", bssid, "--channel", ch,
                "-w", str(cap_prefix), "--output-format", "pcap,csv", mon_iface,
            ]
            warn = f"Capture 30s of target traffic from {escape(ssid or bssid)} (ch {ch}) via {escape(mon_iface)}?\n[dim]Output: {escape(str(cap_prefix))}.*[/dim]"
        elif bid == "act-wps":
            cmd = ["sudo", "-n", "timeout", "20", "wash", "-i", mon_iface, "-j"]
            warn = f"Run WPS scan (wash, 20s) on {escape(mon_iface)}?"
        elif bid == "act-airodump":
            cmd = ["sudo", "-n", "timeout", "25", "airodump-ng", "--bssid", bssid, "--channel", ch, mon_iface]
            warn = f"Run airodump-ng target view (25s) for {escape(ssid or bssid)} via {escape(mon_iface)}?"

        def go(yes: bool | None) -> None:
            if yes:
                self.log_msg(f"[{GOLD}]$ {' '.join(cmd)}[/]")
                self.start_action(cmd, bid)

        self.push_screen(Confirm(warn), go)

    def start_action(self, cmd: list[str], name: str) -> None:
        self.run_worker(lambda: self._execute_action(cmd, name), thread=True, group="action")

    def _execute_action(self, cmd: list[str], name: str) -> None:
        res = run_capture(cmd, name, timeout=60)
        self.call_from_thread(self._action_done, res)

    def _action_done(self, res: ActionResult) -> None:
        color = GOLD if res.ok else RED
        self.log_msg(f"[{color}]Operation '{escape(res.title)}' complete (ok={res.ok}).[/]")
        if res.log_path:
            self.log_msg(f"[dim]log: {escape(str(res.log_path))}[/]")
        tail = "\n".join(res.output.strip().splitlines()[-30:])
        if tail.strip():
            self.log_msg("[dim]" + escape(tail) + "[/]")


def main() -> None:
    Wififu().run()


if __name__ == "__main__":
    main()
