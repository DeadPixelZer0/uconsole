"""HOLO-MESH 3D: Interactive 60fps 3D holographic wireframe Earth with live ballistic signal arcs."""

from __future__ import annotations

import math
import time
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt6.QtWidgets import QWidget

from theme import COLORS, FONT_MONO


# Compact simplified world continent outlines (lat, lon) for zero-dependency 3D hologram
CONTINENTS: list[list[tuple[float, float]]] = [
    # North America
    [(68, -165), (70, -140), (62, -110), (58, -78), (52, -55), (44, -64), (40, -74), (35, -75),
     (30, -81), (25, -80), (26, -82), (30, -88), (28, -97), (21, -97), (21, -87), (15, -83),
     (9, -79), (15, -93), (20, -105), (24, -110), (32, -117), (38, -123), (48, -125), (58, -137),
     (60, -150), (55, -162), (62, -166), (68, -165)],
    # Greenland
    [(60, -44), (66, -37), (76, -20), (82, -32), (78, -68), (68, -54), (60, -44)],
    # South America
    [(11, -74), (10, -62), (5, -52), (0, -49), (-6, -35), (-15, -39), (-23, -43), (-34, -53),
     (-46, -66), (-55, -67), (-52, -74), (-40, -74), (-20, -71), (-5, -81), (5, -77), (11, -74)],
    # Europe
    [(36, -9), (43, -9), (48, -4), (51, 2), (54, 9), (58, 6), (64, 10), (70, 20), (68, 38),
     (60, 30), (55, 20), (46, 30), (41, 28), (37, 23), (40, 18), (44, 12), (43, 5), (36, -5), (36, -9)],
    # UK / Ireland
    [(50, -5), (54, -3), (58, -5), (57, -2), (52, 2), (50, -5)],
    # Africa
    [(35, -6), (37, 10), (32, 15), (31, 32), (22, 37), (12, 44), (11, 51), (2, 45), (-10, 40),
     (-25, 33), (-34, 20), (-34, 18), (-22, 14), (-6, 12), (4, 9), (5, -4), (15, -17), (28, -13), (35, -6)],
    # Madagascar
    [(-13, 49), (-16, 50), (-25, 47), (-25, 44), (-16, 44), (-13, 49)],
    # Asia
    [(42, 28), (46, 40), (55, 60), (68, 68), (73, 105), (70, 140), (66, 175), (60, 164),
     (53, 141), (42, 131), (35, 129), (38, 121), (31, 122), (22, 114), (16, 108), (10, 105),
     (1, 104), (15, 97), (22, 90), (8, 77), (22, 69), (25, 57), (29, 49), (13, 44), (28, 34),
     (37, 36), (42, 28)],
    # Japan
    [(31, 131), (35, 140), (41, 141), (45, 144), (42, 140), (36, 136), (33, 130), (31, 131)],
    # Australia
    [(-12, 131), (-12, 142), (-20, 149), (-28, 153), (-38, 149), (-38, 140), (-34, 135),
     (-32, 128), (-35, 116), (-22, 114), (-16, 123), (-12, 131)],
    # New Zealand
    [(-35, 173), (-38, 178), (-46, 168), (-44, 166), (-35, 173)],
]


def _latlon_to_xyz(lat_deg: float, lon_deg: float, r: float = 1.0) -> tuple[float, float, float]:
    lat = math.radians(lat_deg)
    lon = math.radians(lon_deg)
    clat = math.cos(lat)
    return (r * clat * math.sin(lon), r * math.sin(lat), r * clat * math.cos(lon))


class HoloGlobeWidget(QWidget):
    """Interactive 3D holographic wireframe globe with Meshtastic nodes, arcs, ISS & aircraft."""

    node_clicked = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        # Default camera facing Americas / Florida
        self._rot_lon = math.radians(80.0)
        self._rot_lat = math.radians(24.0)
        self._zoom = 1.15
        self._auto_spin = True

        self._dragging = False
        self._drag_last = QPointF()
        self._drag_moved = False

        self._my_lat: float | None = None
        self._my_lon: float | None = None
        self._my_node_id: str = ""
        self._nodes: dict[str, dict[str, Any]] = {}
        self._selected_id: str = ""
        self._aircraft: list[dict[str, Any]] = []
        self._iss: dict[str, Any] | None = None
        self._iss_trail: list[tuple[float, float]] = []
        self._arcs: list[dict[str, Any]] = []  # animated 3D ballistic signal arcs
        self._hit_targets: list[tuple[QPointF, str]] = []

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(36)

    def set_auto_spin(self, enabled: bool) -> None:
        self._auto_spin = bool(enabled)

    def zoom_in(self) -> None:
        self._zoom = min(2.8, self._zoom * 1.18)
        self.update()

    def zoom_out(self) -> None:
        self._zoom = max(0.65, self._zoom / 1.18)
        self.update()

    def center_on(self, lat: float, lon: float) -> None:
        self._rot_lon = math.radians(-lon)
        self._rot_lat = math.radians(max(-75.0, min(75.0, lat)))
        self.update()

    def center_on_me(self) -> bool:
        if self._my_lat is not None and self._my_lon is not None:
            self.center_on(self._my_lat, self._my_lon)
            return True
        return False

    def set_self_position(self, lat: float | None, lon: float | None, node_id: str = "") -> None:
        first = self._my_lat is None and lat is not None
        self._my_lat = lat
        self._my_lon = lon
        if node_id:
            self._my_node_id = node_id
        if first and lat is not None and lon is not None:
            self.center_on(lat, lon)
        self.update()

    def set_nodes(self, nodes: dict[str, dict[str, Any]]) -> None:
        self._nodes = nodes
        self.update()

    def set_selected_node(self, node_id: str) -> None:
        self._selected_id = node_id
        self.update()

    def set_sky_data(self, aircraft: list[dict[str, Any]], iss: dict[str, Any] | None) -> None:
        self._aircraft = aircraft
        self._iss = iss
        if iss and iss.get("lat") is not None and iss.get("lon") is not None:
            pt = (float(iss["lat"]), float(iss["lon"]))
            if not self._iss_trail or abs(self._iss_trail[-1][0] - pt[0]) + abs(self._iss_trail[-1][1] - pt[1]) > 0.05:
                self._iss_trail.append(pt)
                if len(self._iss_trail) > 40:
                    self._iss_trail = self._iss_trail[-40:]
        self.update()

    def fire_signal_arc(self, from_id: str, portnum: str = "") -> None:
        """Spawn a glowing 3D ballistic signal arc from sender node to ownship."""
        if self._my_lat is None or self._my_lon is None:
            return
        nd = self._nodes.get(from_id)
        if not nd or nd.get("lat") is None or nd.get("lon") is None:
            return
        if from_id == self._my_node_id:
            return
        color = COLORS["crimson"] if "TEXT" in portnum else (COLORS["amber"] if "TELEM" in portnum else COLORS["cyan"])
        self._arcs.append(
            {
                "lat1": float(nd["lat"]),
                "lon1": float(nd["lon"]),
                "lat2": self._my_lat,
                "lon2": self._my_lon,
                "t0": time.time(),
                "dur": 2.4,
                "color": color,
            }
        )
        if len(self._arcs) > 16:
            self._arcs = self._arcs[-16:]

    def _tick(self) -> None:
        if not self.isVisible():
            return
        if self._auto_spin and not self._dragging:
            self._rot_lon += 0.0055
        now = time.time()
        self._arcs = [a for a in self._arcs if (now - a["t0"]) < a["dur"]]
        self.update()

    # --------------------------------------------------------------- Projection
    def _project(self, x: float, y: float, z: float, cx: float, cy: float, R: float) -> tuple[float, float, float]:
        # Rotate around Y (longitude)
        cl, sl = math.cos(self._rot_lon), math.sin(self._rot_lon)
        x1 = x * cl + z * sl
        z1 = -x * sl + z * cl
        # Rotate around X (latitude tilt)
        cp, sp = math.cos(self._rot_lat), math.sin(self._rot_lat)
        y2 = y * cp - z1 * sp
        z2 = y * sp + z1 * cp
        return cx + x1 * R, cy - y2 * R, z2

    def _project_ll(self, lat: float, lon: float, cx: float, cy: float, R: float, alt_scale: float = 1.0) -> tuple[float, float, float]:
        x, y, z = _latlon_to_xyz(lat, lon, alt_scale)
        return self._project(x, y, z, cx, cy, R)

    # --------------------------------------------------------------- Mouse
    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_last = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if self._dragging:
            pos = event.position()
            dx = pos.x() - self._drag_last.x()
            dy = pos.y() - self._drag_last.y()
            if abs(dx) > 2 or abs(dy) > 2:
                self._drag_moved = True
            self._drag_last = pos
            self._rot_lon += dx * 0.0085
            self._rot_lat = max(-1.35, min(1.35, self._rot_lat + dy * 0.0085))
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if not self._drag_moved:
                pos = event.position()
                best_id, best_d = "", 18.0
                for pt, nid in self._hit_targets:
                    d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
                    if d < best_d:
                        best_d, best_id = d, nid
                if best_id:
                    self._selected_id = best_id
                    self.node_clicked.emit(best_id)
                    self.update()
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        if event.angleDelta().y() > 0:
            self.zoom_in()
        elif event.angleDelta().y() < 0:
            self.zoom_out()
        event.accept()

    # --------------------------------------------------------------- Paint
    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(COLORS["bg_deep"]))

        cx, cy = w / 2.0, h / 2.0
        R = max(60.0, (min(w, h) / 2.0 - 24.0) * self._zoom)

        # Atmospheric holographic outer glow
        glow = QRadialGradient(cx, cy, R * 1.25)
        c_cyan = QColor(COLORS["cyan"])
        glow.setColorAt(0.0, QColor(14, 30, 46, 210))
        glow.setColorAt(0.75, QColor(8, 17, 29, 230))
        glow.setColorAt(0.84, QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 42))
        glow.setColorAt(1.0, QColor(6, 9, 15, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), R * 1.25, R * 1.25)

        # Subtle tilted orbital halo ring
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(COLORS["crimson_dark"]), 1.2, Qt.PenStyle.DashLine))
        p.drawEllipse(QPointF(cx, cy), R * 1.07, R * 1.07)

        # 1. Wireframe Lat/Lon Graticule
        back_pen = QPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 22), 0.8)
        front_pen = QPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 58), 0.9)

        # Latitude rings
        for lat in range(-60, 75, 30):
            prev = None
            for lon in range(-180, 185, 10):
                sx, sy, sz = self._project_ll(lat, lon, cx, cy, R)
                if prev is not None:
                    p.setPen(front_pen if (sz >= 0 and prev[2] >= 0) else back_pen)
                    p.drawLine(QPointF(prev[0], prev[1]), QPointF(sx, sy))
                prev = (sx, sy, sz)

        # Longitude meridians
        for lon in range(-180, 180, 30):
            prev = None
            for lat in range(-80, 85, 10):
                sx, sy, sz = self._project_ll(lat, lon, cx, cy, R)
                if prev is not None:
                    p.setPen(front_pen if (sz >= 0 and prev[2] >= 0) else back_pen)
                    p.drawLine(QPointF(prev[0], prev[1]), QPointF(sx, sy))
                prev = (sx, sy, sz)

        # 2. Holographic Continent Outlines
        land_back = QPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 42), 1.0)
        land_front = QPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 195), 1.5)
        for poly in CONTINENTS:
            prev = None
            for lat, lon in poly:
                sx, sy, sz = self._project_ll(lat, lon, cx, cy, R)
                if prev is not None:
                    p.setPen(land_front if (sz >= -0.05 and prev[2] >= -0.05) else land_back)
                    p.drawLine(QPointF(prev[0], prev[1]), QPointF(sx, sy))
                prev = (sx, sy, sz)

        # Crisp sphere horizon rim
        p.setPen(QPen(QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 145), 1.6))
        p.drawEllipse(QPointF(cx, cy), R, R)

        # 3. Persistent subtle links from positioned nodes to ownship + live animated ballistic arcs
        now = time.time()
        if self._my_lat is not None and self._my_lon is not None:
            for nid, nd in self._nodes.items():
                if nid == self._my_node_id or nd.get("lat") is None or nd.get("lon") is None:
                    continue
                self._draw_3d_arc(
                    p, float(nd["lat"]), float(nd["lon"]), self._my_lat, self._my_lon,
                    cx, cy, R, QColor(c_cyan.red(), c_cyan.green(), c_cyan.blue(), 68),
                    progress=None, width=1.0,
                )
            for arc in self._arcs:
                prog = min(1.0, (now - arc["t0"]) / arc["dur"])
                self._draw_3d_arc(
                    p, arc["lat1"], arc["lon1"], arc["lat2"], arc["lon2"],
                    cx, cy, R, QColor(arc["color"]), progress=prog, width=2.2,
                )

        # 4. Plot SKY-MESH Aircraft (amber chevrons slightly above globe)
        ac_col = QColor(COLORS["amber"])
        for a in self._aircraft[:60]:
            sx, sy, sz = self._project_ll(a["lat"], a["lon"], cx, cy, R, alt_scale=1.015)
            if sz > 0.0:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(ac_col))
                p.drawEllipse(QPointF(sx, sy), 2.3, 2.3)

        # 5. Plot Live ISS in Orbit
        if self._iss and self._iss.get("lat") is not None:
            isx, isy, isz = self._project_ll(self._iss["lat"], self._iss["lon"], cx, cy, R, alt_scale=1.10)
            if isz > -0.1:
                gsx, gsy, _ = self._project_ll(self._iss["lat"], self._iss["lon"], cx, cy, R, alt_scale=1.0)
                p.setPen(QPen(QColor(COLORS["purple"]), 1.0, Qt.PenStyle.DotLine))
                p.drawLine(QPointF(gsx, gsy), QPointF(isx, isy))
                p.setPen(QPen(QColor("#ffffff"), 1.3))
                p.setBrush(QBrush(QColor(COLORS["purple"])))
                p.drawEllipse(QPointF(isx, isy), 4.8, 4.8)
                p.setFont(QFont(FONT_MONO, 8, QFont.Weight.Bold))
                p.setPen(QColor(COLORS["purple"]))
                p.drawText(QPointF(isx + 8, isy + 3), f"ISS {int(self._iss.get('alt_km', 420))}km")

        # 6. Plot Meshtastic Nodes on 3D Globe
        self._hit_targets = []
        plotted = 0
        p.setFont(QFont(FONT_MONO, 8, QFont.Weight.Bold))
        for nid, nd in self._nodes.items():
            if nid == self._my_node_id:
                continue
            nlat, nlon = nd.get("lat"), nd.get("lon")
            if nlat is None or nlon is None:
                continue
            sx, sy, sz = self._project_ll(float(nlat), float(nlon), cx, cy, R)
            plotted += 1
            sel = nid == self._selected_id
            col = QColor(COLORS["crimson"] if sel else COLORS["cyan"])
            if sz < 0:
                col.setAlpha(45)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(col))
                p.drawEllipse(QPointF(sx, sy), 2.5, 2.5)
            else:
                pt = QPointF(sx, sy)
                self._hit_targets.append((pt, nid))
                halo = QColor(col)
                halo.setAlpha(75)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(halo))
                p.drawEllipse(pt, 9.0 if sel else 6.5, 9.0 if sel else 6.5)
                p.setBrush(QBrush(col))
                p.drawEllipse(pt, 3.8 if sel else 3.0, 3.8 if sel else 3.0)
                if sel or len(self._nodes) <= 25:
                    p.setPen(col)
                    p.drawText(QPointF(sx + 7, sy + 3), nd.get("short_name") or nid[-4:])

        # 7. Ownship 3D Pin (glowing crimson)
        if self._my_lat is not None and self._my_lon is not None:
            mx, my, mz = self._project_ll(self._my_lat, self._my_lon, cx, cy, R, alt_scale=1.005)
            if mz >= -0.05:
                mpt = QPointF(mx, my)
                pulse = 9.0 + 4.0 * math.sin(now * 4.5)
                p.setPen(QPen(QColor(COLORS["crimson"]), 1.4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(mpt, pulse, pulse)
                p.setPen(QPen(QColor("#ffffff"), 1.6))
                p.setBrush(QBrush(QColor(COLORS["crimson"])))
                p.drawEllipse(mpt, 4.8, 4.8)
                me_short = self._nodes.get(self._my_node_id, {}).get("short_name", "ME")
                p.setPen(QColor(COLORS["crimson_soft"]))
                p.drawText(QPointF(mx + 10, my + 3), f"★ {me_short}")

        # Corner HUD overlay
        p.setFont(QFont(FONT_MONO, 8, QFont.Weight.Bold))
        p.setPen(QColor(COLORS["cyan"]))
        p.drawText(10, 18, f"HOLO-MESH 3D  |  NODES: {plotted}  |  ACFT: {len(self._aircraft)}  |  ARCS: {len(self._arcs)}")
        p.setPen(QColor(COLORS["text_dim"]))
        p.drawText(10, h - 10, "DRAG TO SPIN  ·  WHEEL TO ZOOM  ·  CLICK NODE TO LOCK")

    def _draw_3d_arc(
        self,
        p: QPainter,
        lat1: float,
        lon1: float,
        lat2: float,
        lon2: float,
        cx: float,
        cy: float,
        R: float,
        color: QColor,
        progress: float | None,
        width: float,
    ) -> None:
        v1 = _latlon_to_xyz(lat1, lon1, 1.0)
        v2 = _latlon_to_xyz(lat2, lon2, 1.0)
        dot = max(-1.0, min(1.0, v1[0] * v2[0] + v1[1] * v2[1] + v1[2] * v2[2]))
        ang = math.acos(dot)
        peak = 0.08 + min(0.32, ang * 0.18)
        steps = 20
        pts: list[tuple[float, float, float]] = []
        for i in range(steps + 1):
            t = i / float(steps)
            # Linear blend normalized to sphere + parabolic altitude arc
            x = v1[0] * (1.0 - t) + v2[0] * t
            y = v1[1] * (1.0 - t) + v2[1] * t
            z = v1[2] * (1.0 - t) + v2[2] * t
            mag = max(1e-6, math.sqrt(x * x + y * y + z * z))
            alt = 1.0 + peak * math.sin(math.pi * t)
            pts.append(self._project(x / mag * alt, y / mag * alt, z / mag * alt, cx, cy, R))

        p.setPen(QPen(color, width))
        for i in range(steps):
            a, b = pts[i], pts[i + 1]
            if a[2] > -0.15 and b[2] > -0.15:
                p.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))

        if progress is not None:
            idx = min(steps, max(0, int(progress * steps)))
            hx, hy, hz = pts[idx]
            if hz > -0.15:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QBrush(QColor("#ffffff")))
                p.drawEllipse(QPointF(hx, hy), 3.6, 3.6)
