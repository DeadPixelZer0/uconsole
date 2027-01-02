"""SPECTRAL CORE: Procedural Node Cyber-Sigils + Living RF Oscilloscope, Shockwaves & Matrix Hex Rain."""

from __future__ import annotations

import hashlib
import math
import random
import time
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import QWidget

from theme import COLORS, FONT_MONO


def draw_cyber_sigil(p: QPainter, rect: QRectF, seed_str: str) -> None:
    """Deterministically paint a unique neon geometric cyber-sigil hashed from node ID/pubkey."""
    digest = hashlib.sha256((seed_str or "DARKMESH").encode("utf-8")).digest()
    cx, cy = rect.center().x(), rect.center().y()
    rad = min(rect.width(), rect.height()) * 0.44

    primary = QColor(COLORS["cyan"])
    accent = QColor(COLORS["crimson"])
    amber = QColor(COLORS["amber"])

    # Dark core background glow
    g = QRadialGradient(cx, cy, rad * 1.15)
    g.setColorAt(0.0, QColor(accent.red(), accent.green(), accent.blue(), 42))
    g.setColorAt(0.7, QColor(primary.red(), primary.green(), primary.blue(), 18))
    g.setColorAt(1.0, QColor(6, 9, 15, 0))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(cx, cy), rad * 1.15, rad * 1.15)

    sides = 5 + (digest[0] % 4)  # 5..8 sided outer cyber polygon
    rot0 = (digest[1] / 255.0) * math.pi
    outer_pts: list[QPointF] = []
    inner_pts: list[QPointF] = []
    inner_r = rad * (0.42 + (digest[2] % 25) * 0.01)

    for i in range(sides):
        a = rot0 + (2.0 * math.pi * i / sides)
        outer_pts.append(QPointF(cx + math.cos(a) * rad, cy + math.sin(a) * rad))
        a2 = a + math.pi / sides
        inner_pts.append(QPointF(cx + math.cos(a2) * inner_r, cy + math.sin(a2) * inner_r))

    # Outer polygon + faint ring
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor(primary.red(), primary.green(), primary.blue(), 90), 1.0, Qt.PenStyle.DashLine))
    p.drawEllipse(QPointF(cx, cy), rad, rad)
    p.setPen(QPen(primary, 1.8))
    p.drawPolygon(QPolygonF(outer_pts))

    # Star / circuit chord connections derived from hash bits
    p.setPen(QPen(QColor(primary.red(), primary.green(), primary.blue(), 190), 1.3))
    step = 2 + (digest[3] % max(1, sides - 3))
    for i in range(sides):
        if digest[4 + (i % 8)] & 0x01:
            p.drawLine(outer_pts[i], outer_pts[(i + step) % sides])
        if digest[4 + (i % 8)] & 0x02:
            p.drawLine(outer_pts[i], inner_pts[i])
        if digest[4 + (i % 8)] & 0x04:
            p.drawLine(inner_pts[i], inner_pts[(i + 1) % sides])

    # Inner crimson rune polygon
    p.setPen(QPen(accent, 1.6))
    p.setBrush(QBrush(QColor(accent.red(), accent.green(), accent.blue(), 36)))
    p.drawPolygon(QPolygonF(inner_pts))

    # Vertex accent dots
    for i, pt in enumerate(outer_pts):
        col = accent if (digest[12 + (i % 8)] & 1) else (amber if (digest[12 + (i % 8)] & 2) else primary)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(pt, 2.7, 2.7)

    # Center node diamond
    p.setPen(QPen(QColor("#ffffff"), 1.0))
    p.setBrush(QBrush(accent))
    p.drawEllipse(QPointF(cx, cy), 3.4, 3.4)


class NodeSigilWidget(QWidget):
    """Compact widget displaying a node's unique procedural cyber-sigil."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(78, 78)
        self._seed = "DARKMESH"

    def set_seed(self, seed: str) -> None:
        self._seed = seed or "DARKMESH"
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(COLORS["bg_deep"]))
        p.setPen(QPen(QColor(COLORS["border"]), 1.0))
        p.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 5, 5)
        draw_cyber_sigil(p, QRectF(4, 4, self.width() - 8, self.height() - 8), self._seed)


class SpectralCoreWidget(QWidget):
    """Living RF Signal Visualizer: Matrix Hex Rain + Reactive Dual Oscilloscope + Shockwaves + Node Sigil."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(320, 260)
        self._phase = 0.0
        self._energy = 0.18
        self._wave_samples: list[float] = [0.0] * 140
        self._shockwaves: list[dict[str, Any]] = []
        self._rain_cols: list[dict[str, Any]] = []
        self._last_pkt: dict[str, Any] = {}
        self._last_sender_seed = "DARKMESH"
        self._last_sender_label = "AWAITING RF / MESH FRAMES"
        self._pkt_times: list[float] = []
        self._recent_hex: list[str] = ["A5", "3C", "9F", "14", "EB", "49", "B2", "08", "12", "FF"]
        self._sys_temp = "--°C"
        self._sys_batt = "--%"
        self._last_sys_poll = 0.0

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(36)

    def ingest_packet(self, pkt: dict[str, Any], sender_name: str = "") -> None:
        now = time.time()
        self._pkt_times.append(now)
        self._pkt_times = [t for t in self._pkt_times if now - t <= 60.0]
        self._last_pkt = pkt
        fid = str(pkt.get("from_id") or "UNKNOWN")
        self._last_sender_seed = fid
        port = str(pkt.get("portnum") or "UNKNOWN")
        self._last_sender_label = f"{sender_name or fid}  ·  {port}"

        raw_hex = str(pkt.get("raw_hex") or "")
        if len(raw_hex) >= 2:
            pairs = [raw_hex[i : i + 2].upper() for i in range(0, min(len(raw_hex), 64), 2)]
            self._recent_hex = (pairs + self._recent_hex)[:48]

        # Spike waveform amplitude & spawn expanding shockwave ring
        self._energy = min(1.0, self._energy + 0.55)
        col = COLORS["crimson"] if "TEXT" in port else (COLORS["amber"] if "TELEM" in port else COLORS["cyan"])
        self._shockwaves.append({"t0": now, "dur": 1.6, "color": col})
        if len(self._shockwaves) > 10:
            self._shockwaves = self._shockwaves[-10:]

        # Inject packet byte entropy right into the oscilloscope buffer
        if raw_hex:
            for i in range(0, min(len(raw_hex), 28), 2):
                b = int(raw_hex[i : i + 2], 16)
                val = ((b / 127.5) - 1.0) * 0.85
                self._wave_samples.append(val)
            self._wave_samples = self._wave_samples[-140:]

    def _ensure_rain(self, w: int, h: int) -> None:
        col_w = 24
        needed = max(10, w // col_w)
        if len(self._rain_cols) != needed:
            self._rain_cols = [
                {
                    "x": i * col_w + 6,
                    "y": random.uniform(-h, h),
                    "spd": random.uniform(1.4, 3.6),
                    "len": random.randint(6, 14),
                }
                for i in range(needed)
            ]

    def _poll_sys(self) -> None:
        now = time.time()
        if now - self._last_sys_poll < 3.0:
            return
        self._last_sys_poll = now
        try:
            t_raw = Path("/sys/class/thermal/thermal_zone0/temp").read_text().strip()
            self._sys_temp = f"{int(t_raw) / 1000.0:.1f}°C"
        except Exception:
            pass
        for bp in (
            Path("/sys/class/power_supply/axp20x-battery/capacity"),
            Path("/sys/class/power_supply/BAT0/capacity"),
        ):
            if bp.exists():
                try:
                    self._sys_batt = f"{bp.read_text().strip()}%"
                    break
                except Exception:
                    pass

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self._poll_sys()
        self._phase += 0.14
        self._energy = max(0.14, self._energy * 0.945)

        # Shift live oscilloscope with organic carrier + energy modulation
        s = (
            math.sin(self._phase * 1.7) * 0.45
            + math.sin(self._phase * 3.9) * 0.25
            + random.uniform(-0.18, 0.18)
        ) * self._energy
        self._wave_samples.append(s)
        if len(self._wave_samples) > 140:
            self._wave_samples = self._wave_samples[-140:]

        now = time.time()
        self._shockwaves = [sw for sw in self._shockwaves if (now - sw["t0"]) < sw["dur"]]
        h = max(200, self.height())
        for col in self._rain_cols:
            col["y"] += col["spd"] * (1.0 + self._energy * 1.8)
            if col["y"] - col["len"] * 15 > h:
                col["y"] = random.uniform(-140, -10)
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(COLORS["bg_deep"]))
        self._ensure_rain(w, h)

        c_cyan = QColor(COLORS["cyan"])
        c_crim = QColor(COLORS["crimson"])
        c_amb = QColor(COLORS["amber"])

        # 1. Matrix Hex Decode Rain Background
        p.setFont(QFont(FONT_MONO, 9))
        n_hex = max(1, len(self._recent_hex))
        for ci, col in enumerate(self._rain_cols):
            for k in range(col["len"]):
                yy = col["y"] - k * 14
                if -14 <= yy <= h + 14:
                    alpha = int(max(10, (1.0 - k / float(col["len"])) * (65 + self._energy * 75)))
                    if k == 0:
                        p.setPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), min(210, alpha + 80)))
                    else:
                        p.setPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), alpha))
                    byte_txt = self._recent_hex[(ci * 3 + k) % n_hex]
                    p.drawText(int(col["x"]), int(yy), byte_txt)

        cx, cy = w * 0.5, h * 0.52

        # 2. Expanding Packet Shockwave Rings
        now = time.time()
        max_r = max(w, h) * 0.45
        p.setBrush(Qt.BrushStyle.NoBrush)
        for sw in self._shockwaves:
            prog = max(0.0, min(1.0, (now - sw["t0"]) / sw["dur"]))
            r = 22.0 + prog * max_r
            col = QColor(sw["color"])
            col.setAlpha(max(0, min(255, int((1.0 - prog) * 195))))
            p.setPen(QPen(col, max(1.0, 3.0 * (1.0 - prog))))
            p.drawEllipse(QPointF(cx, cy), r, r)

        # 3. Center Horizon & Dual Reactive RF Oscilloscope
        p.setPen(QPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 40), 1.0, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(16, cy), QPointF(w - 16, cy))

        amp_h = h * 0.28
        step_x = (w - 32.0) / max(1, len(self._wave_samples) - 1)
        path_main = QPainterPath()
        path_echo = QPainterPath()
        for i, val in enumerate(self._wave_samples):
            x = 16.0 + i * step_x
            # Taper at edges for cyber-visor framing
            env = math.sin(math.pi * (i / max(1.0, len(self._wave_samples) - 1)))
            y1 = cy - val * amp_h * env
            y2 = cy + val * amp_h * 0.55 * env
            if i == 0:
                path_main.moveTo(x, y1)
                path_echo.moveTo(x, y2)
            else:
                path_main.lineTo(x, y1)
                path_echo.lineTo(x, y2)

        # Multi-pass phosphor glow
        p.setPen(QPen(QColor(c_crim.red(), c_crim.green(), c_crim.blue(), 55), 5.0))
        p.drawPath(path_echo)
        p.setPen(QPen(c_crim, 1.5))
        p.drawPath(path_echo)

        p.setPen(QPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 55), 6.0))
        p.drawPath(path_main)
        p.setPen(QPen(c_cyan, 2.0))
        p.drawPath(path_main)

        # 4. Central Floating Procedural Cyber-Sigil of Latest Active Node
        sig_size = min(136.0, min(w, h) * 0.28)
        sig_rect = QRectF(cx - sig_size / 2.0, cy - sig_size / 2.0, sig_size, sig_size)
        p.setPen(QPen(QColor(c_crim.red(), c_crim.green(), c_crim.blue(), 130), 1.4))
        p.setBrush(QBrush(QColor(7, 11, 18, 215)))
        p.drawEllipse(sig_rect.adjusted(-8, -8, 8, 8))
        draw_cyber_sigil(p, sig_rect, self._last_sender_seed)

        # 5. Corner Tactical Telemetry HUD Overlays
        p.fillRect(QRectF(12, 10, 390, 48), QColor(7, 11, 18, 205))
        p.setPen(QPen(c_crim, 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(12, 10, 390, 48), 5, 5)
        p.setFont(QFont(FONT_MONO, 10, QFont.Weight.Bold))
        p.setPen(c_cyan)
        p.drawText(22, 30, "SPECTRAL CORE  //  LIVE RF MATRIX")
        p.setFont(QFont(FONT_MONO, 9))
        p.setPen(QColor(COLORS["text"]))
        p.drawText(22, 48, f"LAST: {self._last_sender_label[:44]}")

        # Top-right uConsole + RF rate card
        rate = len([t for t in self._pkt_times if now - t <= 60.0])
        rssi = self._last_pkt.get("rssi", "--")
        snr = self._last_pkt.get("snr", "--")
        rbox = QRectF(w - 318, 10, 306, 48)
        p.fillRect(rbox, QColor(7, 11, 18, 205))
        p.setPen(QPen(c_cyan, 1.2))
        p.drawRoundedRect(rbox, 5, 5)
        p.setFont(QFont(FONT_MONO, 9, QFont.Weight.Bold))
        p.setPen(c_amb)
        p.drawText(int(rbox.left() + 10), 30, f"RATE:{rate}/m  RSSI:{rssi}  SNR:{snr}")
        p.setPen(QColor(COLORS["text_dim"]))
        p.drawText(int(rbox.left() + 10), 48, f"uCONSOLE CM4: {self._sys_temp}   BATT: {self._sys_batt}")
