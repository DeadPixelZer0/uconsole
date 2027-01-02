"""Custom tactical QPainter visualizations for DARKMESH: Radar, GNSS Skyplot, SNR Bars, Signal Graph."""

from __future__ import annotations

import math
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QRadialGradient,
)
from PyQt6.QtWidgets import QWidget

from gps_worker import GpsState, Satellite, haversine_km_bearing
from theme import COLORS, FONT_MONO


class TacticalRadarWidget(QWidget):
    """Animated DarkSec polar radar plotting mesh nodes relative to local GPS."""

    node_clicked = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self.setMouseTracking(True)
        self._angle = 0.0
        self._range_km = 10.0
        self._my_lat: float | None = None
        self._my_lon: float | None = None
        self._my_heading: float | None = None
        self._my_node_id: str = ""
        self._nodes: dict[str, dict[str, Any]] = {}
        self._aircraft: list[dict[str, Any]] = []
        self._selected_id: str = ""
        self._hit_targets: list[tuple[QPointF, str]] = []
        self._sweep_enabled = True

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(45)

    def set_range_km(self, km: float) -> None:
        self._range_km = max(0.25, float(km))
        self.update()

    def set_sweep_enabled(self, enabled: bool) -> None:
        self._sweep_enabled = enabled
        self.update()

    def set_self_position(
        self, lat: float | None, lon: float | None, heading: float | None = None, node_id: str = ""
    ) -> None:
        self._my_lat = lat
        self._my_lon = lon
        self._my_heading = heading
        if node_id:
            self._my_node_id = node_id
        self.update()

    def set_nodes(self, nodes: dict[str, dict[str, Any]]) -> None:
        self._nodes = nodes
        self.update()

    def set_sky_data(self, aircraft: list[dict[str, Any]], _iss: dict[str, Any] | None = None) -> None:
        self._aircraft = aircraft
        self.update()

    def set_selected_node(self, node_id: str) -> None:
        self._selected_id = node_id
        self.update()

    def _tick(self) -> None:
        if self._sweep_enabled and self.isVisible():
            self._angle = (self._angle + 3.2) % 360.0
            self.update()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        pos = event.position()
        best_id = ""
        best_dist = 18.0
        for pt, nid in self._hit_targets:
            d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
            if d < best_dist:
                best_dist = d
                best_id = nid
        if best_id:
            self._selected_id = best_id
            self.node_clicked.emit(best_id)
            self.update()
        super().mousePressEvent(event)

    def _origin(self) -> tuple[float | None, float | None, bool]:
        if self._my_lat is not None and self._my_lon is not None:
            return self._my_lat, self._my_lon, True
        me = self._nodes.get(self._my_node_id)
        if me and me.get("lat") is not None and me.get("lon") is not None:
            return float(me["lat"]), float(me["lon"]), True
        # Fall back to centroid of positioned nodes if local GPS has no fix yet
        pts = [
            (float(n["lat"]), float(n["lon"]))
            for n in self._nodes.values()
            if n.get("lat") is not None and n.get("lon") is not None
        ]
        if pts:
            return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts), False
        return None, None, False

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(COLORS["bg_deep"]))

        cx, cy = w / 2.0, h / 2.0
        radius = max(40.0, min(w, h) / 2.0 - 30.0)

        # Subtle background radial vignette
        bg = QRadialGradient(cx, cy, radius * 1.15)
        bg.setColorAt(0.0, QColor("#101b27"))
        bg.setColorAt(0.75, QColor("#091019"))
        bg.setColorAt(1.0, QColor("#060a10"))
        p.setBrush(QBrush(bg))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(cx, cy), radius, radius)

        # Animated sweep wedge
        if self._sweep_enabled:
            conical = QConicalGradient(cx, cy, 90.0 - self._angle)
            conical.setColorAt(0.0, QColor(104, 239, 206, 70))
            conical.setColorAt(0.10, QColor(104, 239, 206, 18))
            conical.setColorAt(0.18, QColor(104, 239, 206, 0))
            conical.setColorAt(1.0, QColor(104, 239, 206, 0))
            p.setBrush(QBrush(conical))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(cx, cy), radius, radius)

            rad = math.radians(self._angle - 90.0)
            p.setPen(QPen(QColor(104, 239, 206, 175), 1.6))
            p.drawLine(
                QPointF(cx, cy),
                QPointF(cx + math.cos(rad) * radius, cy + math.sin(rad) * radius),
            )

        # Concentric distance rings
        ring_pen = QPen(QColor("#1e3145"), 1.0)
        p.setPen(ring_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for frac in (0.25, 0.5, 0.75, 1.0):
            r = radius * frac
            p.drawEllipse(QPointF(cx, cy), r, r)

        # Outer crimson tactical rim
        p.setPen(QPen(QColor(COLORS["crimson_dark"]), 1.8))
        p.drawEllipse(QPointF(cx, cy), radius, radius)

        # Crosshairs & diagonal azimuth lines
        p.setPen(QPen(QColor("#1b2c3e"), 1.0, Qt.PenStyle.DashLine))
        for deg in range(0, 180, 30):
            rad = math.radians(deg)
            dx, dy = math.cos(rad) * radius, math.sin(rad) * radius
            p.drawLine(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))

        # Degree ticks & compass labels
        font_sm = QFont(FONT_MONO, 8)
        p.setFont(font_sm)
        for deg in range(0, 360, 15):
            rad = math.radians(deg - 90.0)
            inner = radius - (8.0 if deg % 45 == 0 else 4.0)
            p.setPen(QPen(QColor(COLORS["crimson"] if deg % 90 == 0 else "#2f4760"), 1.2))
            p.drawLine(
                QPointF(cx + math.cos(rad) * inner, cy + math.sin(rad) * inner),
                QPointF(cx + math.cos(rad) * radius, cy + math.sin(rad) * radius),
            )

        p.setFont(QFont(FONT_MONO, 9, QFont.Weight.Bold))
        p.setPen(QColor(COLORS["crimson_soft"]))
        p.drawText(QRectF(cx - 14, cy - radius - 22, 28, 18), Qt.AlignmentFlag.AlignCenter, "N")
        p.setPen(QColor(COLORS["text_dim"]))
        p.drawText(QRectF(cx - 14, cy + radius + 4, 28, 18), Qt.AlignmentFlag.AlignCenter, "S")
        p.drawText(QRectF(cx + radius + 5, cy - 9, 22, 18), Qt.AlignmentFlag.AlignCenter, "E")
        p.drawText(QRectF(cx - radius - 26, cy - 9, 22, 18), Qt.AlignmentFlag.AlignCenter, "W")

        # Ring distance labels
        p.setFont(QFont(FONT_MONO, 8))
        p.setPen(QColor("#52708f"))
        for frac in (0.25, 0.5, 0.75, 1.0):
            dist = self._range_km * frac
            lbl = f"{dist * 1000:.0f}m" if dist < 1.0 else f"{dist:.1f}km"
            p.drawText(QPointF(cx + 4, cy - radius * frac + 12), lbl)

        # Plot nodes
        olat, olon, is_self_origin = self._origin()
        self._hit_targets = []

        # Center self marker
        if is_self_origin:
            p.setPen(QPen(QColor(COLORS["crimson"]), 2.0))
            p.setBrush(QBrush(QColor(COLORS["crimson"])))
            p.drawEllipse(QPointF(cx, cy), 4.5, 4.5)
            if self._my_heading is not None:
                hrad = math.radians(self._my_heading - 90.0)
                p.setPen(QPen(QColor(COLORS["amber"]), 2.0))
                p.drawLine(
                    QPointF(cx, cy),
                    QPointF(cx + math.cos(hrad) * 18, cy + math.sin(hrad) * 18),
                )
        else:
            p.setPen(QPen(QColor(COLORS["amber"]), 1.5))
            p.drawLine(QPointF(cx - 6, cy), QPointF(cx + 6, cy))
            p.drawLine(QPointF(cx, cy - 6), QPointF(cx, cy + 6))

        plotted = 0
        if olat is not None and olon is not None:
            for nid, node in self._nodes.items():
                if nid == self._my_node_id and is_self_origin:
                    continue
                nlat, nlon = node.get("lat"), node.get("lon")
                if nlat is None or nlon is None:
                    continue
                dist_km, brng = haversine_km_bearing(olat, olon, float(nlat), float(nlon))
                clamped = min(1.0, dist_km / self._range_km)
                rad = math.radians(brng - 90.0)
                px = cx + math.cos(rad) * (clamped * (radius - 10.0))
                py = cy + math.sin(rad) * (clamped * (radius - 10.0))
                pt = QPointF(px, py)
                self._hit_targets.append((pt, nid))
                plotted += 1

                selected = nid == self._selected_id
                out_of_range = dist_km > self._range_km
                snr = node.get("snr")
                if selected:
                    col = QColor(COLORS["crimson"])
                elif out_of_range:
                    col = QColor(COLORS["amber"])
                elif snr is not None and float(snr) < -6.0:
                    col = QColor(COLORS["amber"])
                else:
                    col = QColor(COLORS["cyan"])

                # Vector line if selected
                if selected:
                    p.setPen(QPen(QColor(255, 70, 91, 140), 1.2, Qt.PenStyle.DashLine))
                    p.drawLine(QPointF(cx, cy), pt)
                    p.setPen(QPen(QColor(COLORS["crimson"]), 1.6))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(pt, 10.5, 10.5)

                # Outer glow
                glow = QColor(col)
                glow.setAlpha(65)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(glow))
                p.drawEllipse(pt, 8.0, 8.0)

                # Blip core
                p.setBrush(QBrush(col))
                p.drawEllipse(pt, 4.0, 4.0)

                # Label
                label = node.get("short_name") or nid[-4:]
                p.setFont(QFont(FONT_MONO, 8, QFont.Weight.Bold))
                p.setPen(col)
                p.drawText(QPointF(px + 8, py + 3), f"{label} ({dist_km:.1f}k)")

            # Plot SKY-MESH Aircraft within radar range (amber directional chevrons)
            ac_col = QColor(COLORS["amber"])
            p.setFont(QFont(FONT_MONO, 7, QFont.Weight.Bold))
            for a in self._aircraft:
                dkm, brng = haversine_km_bearing(olat, olon, float(a["lat"]), float(a["lon"]))
                if dkm > self._range_km:
                    continue
                rad = math.radians(brng - 90.0)
                px = cx + math.cos(rad) * ((dkm / self._range_km) * (radius - 10.0))
                py = cy + math.sin(rad) * ((dkm / self._range_km) * (radius - 10.0))
                trk = math.radians(float(a.get("track") or 0.0) - 90.0)
                tri = QPolygonF([
                    QPointF(px + math.cos(trk) * 6.5, py + math.sin(trk) * 6.5),
                    QPointF(px + math.cos(trk + 2.4) * 4.5, py + math.sin(trk + 2.4) * 4.5),
                    QPointF(px + math.cos(trk - 2.4) * 4.5, py + math.sin(trk - 2.4) * 4.5),
                ])
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(ac_col))
                p.drawPolygon(tri)
                p.setPen(ac_col)
                p.drawText(QPointF(px + 7, py + 3), a["callsign"])

        # Corner HUD overlays
        p.setFont(QFont(FONT_MONO, 9, QFont.Weight.Bold))
        p.setPen(QColor(COLORS["cyan"]))
        p.drawText(10, 18, f"SCOPE RNG: {self._range_km:.1f} km")
        p.setPen(QColor(COLORS["text_dim"]))
        origin_txt = "ORIGIN: LOCAL GPS" if is_self_origin else ("ORIGIN: MESH CENTROID" if olat is not None else "ORIGIN: AWAITING GPS FIX")
        p.drawText(10, 34, f"{origin_txt} | PLOTTED: {plotted}")

        if olat is None:
            p.setFont(QFont(FONT_MONO, 10, QFont.Weight.Bold))
            p.setPen(QColor(COLORS["amber"]))
            p.drawText(
                QRectF(cx - 130, cy + 16, 260, 24),
                Qt.AlignmentFlag.AlignCenter,
                "ACQUIRING GNSS / MESH FIX...",
            )


class GnssSkyplotWidget(QWidget):
    """Polar satellite skyplot (elevation 0-90 deg, azimuth 0-360 deg)."""

    CONSTELLATION_COLORS = {
        "GPS": "#68efce",
        "GLO": "#ff465b",
        "GAL": "#a970ff",
        "BDS": "#fbaf58",
        "SBAS": "#7b91ab",
        "QZSS": "#3ee68a",
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(180, 180)
        self._sats: list[Satellite] = []

    def set_satellites(self, sats: list[Satellite]) -> None:
        self._sats = sats
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(COLORS["bg_deep"]))

        cx, cy = w / 2.0, h / 2.0
        radius = max(35.0, min(w, h) / 2.0 - 26.0)

        p.setBrush(QBrush(QColor("#0a121c")))
        p.setPen(QPen(QColor(COLORS["border_hi"]), 1.4))
        p.drawEllipse(QPointF(cx, cy), radius, radius)

        # Elevation rings: 30 deg, 60 deg
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#1e3145"), 1.0, Qt.PenStyle.DashLine))
        p.drawEllipse(QPointF(cx, cy), radius * (60.0 / 90.0), radius * (60.0 / 90.0))
        p.drawEllipse(QPointF(cx, cy), radius * (30.0 / 90.0), radius * (30.0 / 90.0))

        # Crosshairs
        p.drawLine(QPointF(cx - radius, cy), QPointF(cx + radius, cy))
        p.drawLine(QPointF(cx, cy - radius), QPointF(cx, cy + radius))

        # Cardinal labels
        p.setFont(QFont(FONT_MONO, 9, QFont.Weight.Bold))
        p.setPen(QColor(COLORS["crimson"]))
        p.drawText(QRectF(cx - 12, cy - radius - 20, 24, 16), Qt.AlignmentFlag.AlignCenter, "N")
        p.setPen(QColor(COLORS["text_dim"]))
        p.drawText(QRectF(cx - 12, cy + radius + 3, 24, 16), Qt.AlignmentFlag.AlignCenter, "S")
        p.drawText(QRectF(cx + radius + 3, cy - 8, 18, 16), Qt.AlignmentFlag.AlignCenter, "E")
        p.drawText(QRectF(cx - radius - 21, cy - 8, 18, 16), Qt.AlignmentFlag.AlignCenter, "W")

        # Plot satellites
        p.setFont(QFont(FONT_MONO, 8, QFont.Weight.Bold))
        for sat in self._sats:
            el = max(0.0, min(90.0, sat.el))
            r = radius * (1.0 - el / 90.0)
            rad = math.radians(sat.az - 90.0)
            sx = cx + math.cos(rad) * r
            sy = cy + math.sin(rad) * r
            col = QColor(self.CONSTELLATION_COLORS.get(sat.gnss, COLORS["cyan"]))
            if sat.used:
                p.setBrush(QBrush(col))
                p.setPen(QPen(QColor("#ffffff"), 1.2))
                p.drawEllipse(QPointF(sx, sy), 6.5, 6.5)
            else:
                p.setBrush(QBrush(QColor("#101824")))
                p.setPen(QPen(col, 1.5))
                p.drawEllipse(QPointF(sx, sy), 5.5, 5.5)
            p.setPen(col)
            p.drawText(QPointF(sx + 8, sy + 3), f"{sat.gnss[0]}{sat.prn}")

        # Legend
        p.setFont(QFont(FONT_MONO, 8))
        lx = 8
        for name in ("GPS", "GLO", "GAL", "BDS"):
            p.setPen(QColor(self.CONSTELLATION_COLORS[name]))
            p.drawText(lx, h - 6, f"●{name}")
            lx += 44


class SnrBarGraphWidget(QWidget):
    """Live per-satellite C/N0 SNR bar chart."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(88)
        self._sats: list[Satellite] = []

    def set_satellites(self, sats: list[Satellite]) -> None:
        self._sats = sorted(sats, key=lambda s: (-int(s.used), -s.snr, s.prn))[:18]
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(COLORS["bg_deep"]))

        pad_l, pad_r, pad_t, pad_b = 28, 10, 14, 24
        chart_w = max(20, w - pad_l - pad_r)
        chart_h = max(20, h - pad_t - pad_b)

        # Horizontal grid lines (0, 25, 50 dB-Hz)
        p.setFont(QFont(FONT_MONO, 7))
        for val in (0, 25, 50):
            y = pad_t + chart_h * (1.0 - val / 55.0)
            p.setPen(QPen(QColor("#1c2b3d"), 1.0))
            p.drawLine(QPointF(pad_l, y), QPointF(w - pad_r, y))
            p.setPen(QColor(COLORS["text_muted"]))
            p.drawText(2, int(y + 3), f"{val}")

        if not self._sats:
            p.setFont(QFont(FONT_MONO, 9))
            p.setPen(QColor(COLORS["text_dim"]))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "NO SATELLITES IN VIEW YET")
            return

        n = len(self._sats)
        slot = chart_w / max(1, n)
        bar_w = max(6.0, min(22.0, slot - 4.0))

        for i, sat in enumerate(self._sats):
            x = pad_l + i * slot + (slot - bar_w) / 2.0
            frac = max(0.0, min(1.0, sat.snr / 55.0))
            bh = frac * chart_h
            y = pad_t + chart_h - bh
            col = QColor(COLORS["cyan"] if sat.used else (COLORS["amber"] if sat.snr > 0 else COLORS["border_hi"]))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(col))
            p.drawRoundedRect(QRectF(x, y, bar_w, max(2.0, bh)), 2.0, 2.0)

            p.setFont(QFont(FONT_MONO, 7))
            p.setPen(QColor(COLORS["text"] if sat.used else COLORS["text_dim"]))
            p.drawText(QRectF(x - 6, h - pad_b + 3, bar_w + 12, 16), Qt.AlignmentFlag.AlignCenter, f"{sat.prn}")
            if sat.snr > 0:
                p.drawText(QRectF(x - 6, max(2.0, y - 12), bar_w + 12, 12), Qt.AlignmentFlag.AlignCenter, f"{int(sat.snr)}")


class RfSparklineWidget(QWidget):
    """Live scrolling RSSI/SNR history sparkline for RF telemetry."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(68)
        self._samples: list[tuple[float, float]] = []  # (rssi, snr)

    def add_sample(self, rssi: float | None, snr: float | None) -> None:
        if rssi is None and snr is None:
            return
        self._samples.append((float(rssi if rssi is not None else -120.0), float(snr if snr is not None else 0.0)))
        if len(self._samples) > 60:
            self._samples = self._samples[-60:]
        self.update()

    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(COLORS["bg_deep"]))
        p.setPen(QPen(QColor(COLORS["border"]), 1.0))
        p.drawRect(0, 0, w - 1, h - 1)

        # Grid
        p.setPen(QPen(QColor("#172332"), 1.0))
        for frac in (0.25, 0.5, 0.75):
            y = h * frac
            p.drawLine(QPointF(0, y), QPointF(w, y))

        p.setFont(QFont(FONT_MONO, 8, QFont.Weight.Bold))
        p.setPen(QColor(COLORS["cyan"]))
        p.drawText(8, 14, "SNR (dB)")
        p.setPen(QColor(COLORS["crimson_soft"]))
        p.drawText(76, 14, "RSSI (dBm)")

        if len(self._samples) < 2:
            p.setPen(QColor(COLORS["text_muted"]))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "AWAITING RF PACKETS...")
            return

        pad_t, pad_b = 20.0, 8.0
        gh = max(10.0, h - pad_t - pad_b)
        step = (w - 16.0) / max(1, len(self._samples) - 1)

        snr_path = QPainterPath()
        rssi_path = QPainterPath()
        for i, (rssi, snr) in enumerate(self._samples):
            x = 8.0 + i * step
            snr_norm = max(0.0, min(1.0, (snr + 20.0) / 35.0))
            rssi_norm = max(0.0, min(1.0, (rssi + 130.0) / 90.0))
            ys = pad_t + gh * (1.0 - snr_norm)
            yr = pad_t + gh * (1.0 - rssi_norm)
            if i == 0:
                snr_path.moveTo(x, ys)
                rssi_path.moveTo(x, yr)
            else:
                snr_path.lineTo(x, ys)
                rssi_path.lineTo(x, yr)

        p.setPen(QPen(QColor(COLORS["crimson"]), 1.6))
        p.drawPath(rssi_path)
        p.setPen(QPen(QColor(COLORS["cyan"]), 1.8))
        p.drawPath(snr_path)
