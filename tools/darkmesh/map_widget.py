"""Interactive offline-cached Web Mercator Slippy Tile Map for DARKMESH."""

from __future__ import annotations

import math
import threading
import urllib.request
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PyQt6.QtWidgets import QWidget

from gps_worker import haversine_km_bearing
from theme import COLORS, FONT_MONO


TILE_SIZE = 256
CACHE_DIR = Path.home() / ".cache" / "darkmesh" / "tiles"

MAP_LAYERS = {
    "dark": {
        "label": "DARK",
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        "overlay_url": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        "max_zoom": 16,
    },
    "osm": {
        "label": "STREET",
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}",
        "overlay_url": "",
        "max_zoom": 18,
    },
    "sat": {
        "label": "SAT",
        "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "overlay_url": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        "max_zoom": 18,
    },
}


def latlon_to_world_px(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    lat = max(-85.05112878, min(85.05112878, lat))
    n = float(1 << zoom) * TILE_SIZE
    x = (lon + 180.0) / 360.0 * n
    sin_lat = math.sin(math.radians(lat))
    y = (0.5 - math.log((1.0 + sin_lat) / (1.0 - sin_lat)) / (4.0 * math.pi)) * n
    return x, y


def world_px_to_latlon(wx: float, wy: float, zoom: int) -> tuple[float, float]:
    n = float(1 << zoom) * TILE_SIZE
    lon = wx / n * 360.0 - 180.0
    merc_y = math.pi * (1.0 - 2.0 * wy / n)
    lat = math.degrees(math.atan(math.sinh(merc_y)))
    return max(-85.05112878, min(85.05112878, lat)), ((lon + 180.0) % 360.0) - 180.0


def meters_per_pixel(lat: float, zoom: int) -> float:
    return 156543.03392 * math.cos(math.radians(lat)) / (2 ** zoom)


class TacticalMapWidget(QWidget):
    """Real pan/zoom Web Mercator map plotting Meshtastic nodes + live ownship fix."""

    node_clicked = pyqtSignal(str)
    tile_ready = pyqtSignal(str, int, int, int, bytes)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        self._layer = "dark"
        self._offline_mode = False
        self._zoom = 12
        self._center_lat = 39.8283
        self._center_lon = -98.5795
        self._has_centered_once = False
        self._user_panned = False
        self._centered_on_self = False

        self._my_lat: float | None = None
        self._my_lon: float | None = None
        self._my_heading: float | None = None
        self._my_accuracy_m: float | None = None
        self._my_source_type: str = "NONE"
        self._my_node_id: str = ""
        self._nodes: dict[str, dict[str, Any]] = {}
        self._aircraft: list[dict[str, Any]] = []
        self._iss: dict[str, Any] | None = None
        self._selected_id: str = ""
        self._hit_targets: list[tuple[QPointF, str]] = []

        self._dragging = False
        self._drag_last = QPointF()
        self._drag_moved = False
        self._hover_latlon: tuple[float, float] | None = None

        self._mem_cache: OrderedDict[tuple[str, int, int, int], QPixmap] = OrderedDict()
        self._in_flight: set[tuple[str, int, int, int]] = set()
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="darkmesh-tile")
        self.tile_ready.connect(self._on_tile_ready)

    def set_offline_mode(self, offline: bool) -> None:
        self._offline_mode = bool(offline)
        self.update()

    def set_layer(self, layer: str) -> None:
        if layer in MAP_LAYERS:
            self._layer = layer
            max_z = MAP_LAYERS[layer]["max_zoom"]
            if self._zoom > max_z:
                self._zoom = max_z
            self.update()

    def get_layer(self) -> str:
        return self._layer

    def set_zoom(self, zoom: int) -> None:
        max_z = MAP_LAYERS[self._layer]["max_zoom"]
        self._zoom = max(2, min(max_z, int(zoom)))
        self.update()

    def zoom_in(self) -> None:
        self.set_zoom(self._zoom + 1)

    def zoom_out(self) -> None:
        self.set_zoom(self._zoom - 1)

    def center_on(self, lat: float, lon: float, zoom: int | None = None) -> None:
        self._center_lat = max(-85.0, min(85.0, float(lat)))
        self._center_lon = ((float(lon) + 180.0) % 360.0) - 180.0
        if zoom is not None:
            self.set_zoom(zoom)
        self._has_centered_once = True
        self.update()

    def center_on_me(self) -> bool:
        if self._my_lat is not None and self._my_lon is not None:
            z = 14 if self._my_source_type in ("GPS", "FIXED") else 12
            self.center_on(self._my_lat, self._my_lon, zoom=max(self._zoom, z) if self._has_centered_once else z)
            return True
        me = self._nodes.get(self._my_node_id)
        if me and me.get("lat") is not None and me.get("lon") is not None:
            self.center_on(float(me["lat"]), float(me["lon"]), zoom=13)
            return True
        return False

    def fit_all_nodes(self) -> bool:
        pts: list[tuple[float, float]] = []
        if self._my_lat is not None and self._my_lon is not None:
            pts.append((self._my_lat, self._my_lon))
        for n in self._nodes.values():
            if n.get("lat") is not None and n.get("lon") is not None:
                pts.append((float(n["lat"]), float(n["lon"])))
        if not pts:
            return False
        if len(pts) == 1:
            self.center_on(pts[0][0], pts[0][1], zoom=13)
            return True
        min_lat = min(p[0] for p in pts)
        max_lat = max(p[0] for p in pts)
        min_lon = min(p[1] for p in pts)
        max_lon = max(p[1] for p in pts)
        clat = (min_lat + max_lat) / 2.0
        clon = (min_lon + max_lon) / 2.0
        w = max(120, self.width() - 80)
        h = max(120, self.height() - 80)
        best_z = 3
        for z in range(16, 2, -1):
            x1, y1 = latlon_to_world_px(max_lat, min_lon, z)
            x2, y2 = latlon_to_world_px(min_lat, max_lon, z)
            if abs(x2 - x1) <= w and abs(y2 - y1) <= h:
                best_z = z
                break
        self.center_on(clat, clon, zoom=best_z)
        return True

    def set_self_position(
        self,
        lat: float | None,
        lon: float | None,
        heading: float | None = None,
        node_id: str = "",
        accuracy_m: float | None = None,
        source_type: str = "NONE",
    ) -> None:
        self._my_lat = lat
        self._my_lon = lon
        self._my_heading = heading
        self._my_accuracy_m = accuracy_m
        self._my_source_type = source_type
        if node_id:
            self._my_node_id = node_id
        if not self._user_panned and not self._centered_on_self and lat is not None and lon is not None:
            z = 13 if source_type in ("GPS", "FIXED") else 11
            self._centered_on_self = True
            self.center_on(lat, lon, zoom=z)
        else:
            self.update()

    def set_nodes(self, nodes: dict[str, dict[str, Any]]) -> None:
        self._nodes = nodes
        if not self._has_centered_once:
            for n in nodes.values():
                if n.get("lat") is not None and n.get("lon") is not None:
                    self.center_on(float(n["lat"]), float(n["lon"]), zoom=12)
                    break
        self.update()

    def set_sky_data(self, aircraft: list[dict[str, Any]], iss: dict[str, Any] | None) -> None:
        self._aircraft = aircraft
        self._iss = iss
        self.update()

    def set_selected_node(self, node_id: str, center: bool = False) -> None:
        self._selected_id = node_id
        if center and node_id in self._nodes:
            nd = self._nodes[node_id]
            if nd.get("lat") is not None and nd.get("lon") is not None:
                self.center_on(float(nd["lat"]), float(nd["lon"]), zoom=max(self._zoom, 13))
                return
        self.update()

    # --------------------------------------------------------------- Tile Cache
    def _tile_cache_path(self, layer: str, z: int, x: int, y: int) -> Path:
        return CACHE_DIR / layer / str(z) / str(x) / f"{y}.png"

    def _get_tile(self, layer: str, z: int, x: int, y: int) -> QPixmap | None:
        key = (layer, z, x, y)
        pm = self._mem_cache.get(key)
        if pm is not None:
            self._mem_cache.move_to_end(key)
            return pm

        disk = self._tile_cache_path(layer, z, x, y)
        if disk.exists():
            img = QImage(str(disk))
            if not img.isNull():
                pm = QPixmap.fromImage(img)
                self._put_mem_cache(key, pm)
                return pm

        if self._offline_mode:
            return None

        with self._lock:
            if key in self._in_flight:
                return None
            self._in_flight.add(key)

        self._executor.submit(self._download_tile, layer, z, x, y)
        return None

    def _put_mem_cache(self, key: tuple[str, int, int, int], pm: QPixmap) -> None:
        self._mem_cache[key] = pm
        self._mem_cache.move_to_end(key)
        while len(self._mem_cache) > 256:
            self._mem_cache.popitem(last=False)

    def _download_tile(self, layer: str, z: int, x: int, y: int) -> None:
        key = (layer, z, x, y)
        try:
            cfg = MAP_LAYERS[layer]
            url = cfg["url"].format(z=z, x=x, y=y)
            headers = {"User-Agent": "DARKMESH/1.1 (ClockworkPi uConsole Meshtastic Client)"}
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=7) as resp:
                data = resp.read()
            if not data:
                return

            ov_url = cfg.get("overlay_url") or ""
            if ov_url:
                try:
                    req2 = urllib.request.Request(ov_url.format(z=z, x=x, y=y), headers=headers)
                    with urllib.request.urlopen(req2, timeout=5) as resp2:
                        ov_data = resp2.read()
                    if ov_data:
                        base_img = QImage()
                        ov_img = QImage()
                        if base_img.loadFromData(data) and ov_img.loadFromData(ov_data):
                            comp = base_img.convertToFormat(QImage.Format.Format_ARGB32)
                            cp = QPainter(comp)
                            cp.drawImage(0, 0, ov_img)
                            cp.end()
                            disk = self._tile_cache_path(layer, z, x, y)
                            disk.parent.mkdir(parents=True, exist_ok=True)
                            comp.save(str(disk), "PNG")
                            self.tile_ready.emit(layer, z, x, y, disk.read_bytes())
                            return
                except Exception:
                    pass

            disk = self._tile_cache_path(layer, z, x, y)
            disk.parent.mkdir(parents=True, exist_ok=True)
            disk.write_bytes(data)
            self.tile_ready.emit(layer, z, x, y, data)
        except Exception:
            pass
        finally:
            with self._lock:
                self._in_flight.discard(key)

    def _on_tile_ready(self, layer: str, z: int, x: int, y: int, data: bytes) -> None:
        img = QImage()
        if img.loadFromData(data):
            pm = QPixmap.fromImage(img)
            self._put_mem_cache((layer, z, x, y), pm)
            if layer == self._layer and z == self._zoom:
                self.update()

    # --------------------------------------------------------------- Coordinates
    def _screen_to_latlon(self, sx: float, sy: float) -> tuple[float, float]:
        cx, cy = latlon_to_world_px(self._center_lat, self._center_lon, self._zoom)
        wx = cx + (sx - self.width() / 2.0)
        wy = cy + (sy - self.height() / 2.0)
        return world_px_to_latlon(wx, wy, self._zoom)

    def _latlon_to_screen(self, lat: float, lon: float) -> QPointF:
        cx, cy = latlon_to_world_px(self._center_lat, self._center_lon, self._zoom)
        wx, wy = latlon_to_world_px(lat, lon, self._zoom)
        world_w = float(1 << self._zoom) * TILE_SIZE
        dx = wx - cx
        if dx > world_w / 2.0:
            dx -= world_w
        elif dx < -world_w / 2.0:
            dx += world_w
        return QPointF(self.width() / 2.0 + dx, self.height() / 2.0 + (wy - cy))

    # --------------------------------------------------------------- Mouse Events
    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._drag_moved = False
            self._drag_last = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        pos = event.position()
        self._hover_latlon = self._screen_to_latlon(pos.x(), pos.y())
        if self._dragging:
            dx = pos.x() - self._drag_last.x()
            dy = pos.y() - self._drag_last.y()
            if abs(dx) > 2 or abs(dy) > 2:
                self._drag_moved = True
                self._user_panned = True
            self._drag_last = pos
            cx, cy = latlon_to_world_px(self._center_lat, self._center_lon, self._zoom)
            self._center_lat, self._center_lon = world_px_to_latlon(cx - dx, cy - dy, self._zoom)
            self._has_centered_once = True
            self.update()
        else:
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            if not self._drag_moved:
                pos = event.position()
                best_id = ""
                best_dist = 20.0
                for pt, nid in self._hit_targets:
                    d = math.hypot(pt.x() - pos.x(), pt.y() - pos.y())
                    if d < best_dist:
                        best_dist = d
                        best_id = nid
                if best_id:
                    self._selected_id = best_id
                    self.node_clicked.emit(best_id)
                    self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            lat, lon = self._screen_to_latlon(event.position().x(), event.position().y())
            self.center_on(lat, lon, zoom=self._zoom + 1)
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        delta = event.angleDelta().y()
        if delta == 0:
            return
        pos = event.position()
        before_lat, before_lon = self._screen_to_latlon(pos.x(), pos.y())
        new_z = self._zoom + (1 if delta > 0 else -1)
        max_z = MAP_LAYERS[self._layer]["max_zoom"]
        new_z = max(2, min(max_z, new_z))
        if new_z != self._zoom:
            self._zoom = new_z
            bx, by = latlon_to_world_px(before_lat, before_lon, self._zoom)
            cx = bx - (pos.x() - self.width() / 2.0)
            cy = by - (pos.y() - self.height() / 2.0)
            self._center_lat, self._center_lon = world_px_to_latlon(cx, cy, self._zoom)
            self._has_centered_once = True
            self.update()
        event.accept()

    # --------------------------------------------------------------- Rendering
    def paintEvent(self, _event) -> None:  # type: ignore[override]
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(COLORS["bg_deep"]))

        # 1. Draw visible Slippy Map Tiles
        cx, cy = latlon_to_world_px(self._center_lat, self._center_lon, self._zoom)
        top_left_x = cx - w / 2.0
        top_left_y = cy - h / 2.0
        n_tiles = 1 << self._zoom

        tx_min = int(math.floor(top_left_x / TILE_SIZE))
        tx_max = int(math.floor((top_left_x + w) / TILE_SIZE))
        ty_min = int(math.floor(top_left_y / TILE_SIZE))
        ty_max = int(math.floor((top_left_y + h) / TILE_SIZE))

        grid_pen = QPen(QColor("#152333"), 1.0)
        for ty in range(ty_min, ty_max + 1):
            if ty < 0 or ty >= n_tiles:
                continue
            sy = ty * TILE_SIZE - top_left_y
            for tx in range(tx_min, tx_max + 1):
                sx = tx * TILE_SIZE - top_left_x
                wrapped_tx = tx % n_tiles
                pm = self._get_tile(self._layer, self._zoom, wrapped_tx, ty)
                if pm is not None:
                    p.drawPixmap(int(round(sx)), int(round(sy)), pm)
                else:
                    p.setPen(grid_pen)
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRect(int(round(sx)), int(round(sy)), TILE_SIZE, TILE_SIZE)

        # Subtle dark tint over OSM/SAT so neon cyan/crimson markers pop sharply
        if self._layer in ("osm", "sat"):
            p.fillRect(self.rect(), QColor(7, 11, 17, 62 if self._layer == "osm" else 38))

        # 2. Vector line from ownship to selected remote node
        self._hit_targets = []
        own_pt: QPointF | None = None
        if self._my_lat is not None and self._my_lon is not None:
            own_pt = self._latlon_to_screen(self._my_lat, self._my_lon)

        if own_pt is not None and self._selected_id and self._selected_id in self._nodes:
            sel = self._nodes[self._selected_id]
            if sel.get("lat") is not None and sel.get("lon") is not None and self._selected_id != self._my_node_id:
                tpt = self._latlon_to_screen(float(sel["lat"]), float(sel["lon"]))
                p.setPen(QPen(QColor(COLORS["crimson"]), 2.0, Qt.PenStyle.DashLine))
                p.drawLine(own_pt, tpt)
                dkm, br = haversine_km_bearing(
                    self._my_lat, self._my_lon, float(sel["lat"]), float(sel["lon"])
                )
                mid = QPointF((own_pt.x() + tpt.x()) / 2.0, (own_pt.y() + tpt.y()) / 2.0)
                lbl = f"{dkm * 1000:.0f}m @ {br:.0f}°" if dkm < 1.0 else f"{dkm:.2f}km @ {br:.0f}°"
                self._draw_badge(p, mid, lbl, COLORS["crimson"], "#1b0b12")

        # 3. Draw ownship marker + accuracy circle
        if own_pt is not None and self._my_lat is not None:
            if self._my_accuracy_m and self._my_accuracy_m > 0:
                mpp = meters_per_pixel(self._my_lat, self._zoom)
                acc_px = self._my_accuracy_m / max(0.01, mpp)
                if 10.0 <= acc_px <= max(w, h) * 0.75:
                    p.setPen(QPen(QColor(104, 239, 206, 120), 1.2, Qt.PenStyle.DashLine))
                    p.setBrush(QBrush(QColor(104, 239, 206, 26)))
                    p.drawEllipse(own_pt, acc_px, acc_px)

            # Outer pulsing halo
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(QColor(255, 70, 91, 65)))
            p.drawEllipse(own_pt, 13.0, 13.0)

            # Core crosshair + dot
            p.setPen(QPen(QColor("#ffffff"), 2.0))
            p.setBrush(QBrush(QColor(COLORS["crimson"])))
            p.drawEllipse(own_pt, 6.0, 6.0)
            if self._my_heading is not None:
                hrad = math.radians(self._my_heading - 90.0)
                p.setPen(QPen(QColor(COLORS["amber"]), 2.2))
                p.drawLine(
                    own_pt,
                    QPointF(own_pt.x() + math.cos(hrad) * 18.0, own_pt.y() + math.sin(hrad) * 18.0),
                )
            me_node = self._nodes.get(self._my_node_id, {})
            me_tag = me_node.get("short_name") or "ME"
            self._draw_badge(p, QPointF(own_pt.x() + 12, own_pt.y() - 10), f"★ {me_tag}", COLORS["crimson_soft"], "#1c0b13")

        # 4. Draw Mesh Nodes with GPS coordinates
        plotted = 0
        for nid, nd in self._nodes.items():
            if nid == self._my_node_id and own_pt is not None:
                continue
            nlat, nlon = nd.get("lat"), nd.get("lon")
            if nlat is None or nlon is None:
                continue
            pt = self._latlon_to_screen(float(nlat), float(nlon))
            if pt.x() < -40 or pt.x() > w + 40 or pt.y() < -40 or pt.y() > h + 40:
                continue
            self._hit_targets.append((pt, nid))
            plotted += 1

            selected = nid == self._selected_id
            snr = nd.get("snr")
            if selected:
                col = QColor(COLORS["crimson"])
            elif snr is not None and float(snr) < -6.0:
                col = QColor(COLORS["amber"])
            else:
                col = QColor(COLORS["cyan"])

            # Glow halo
            halo = QColor(col)
            halo.setAlpha(70)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(halo))
            p.drawEllipse(pt, 12.0 if selected else 9.0, 12.0 if selected else 9.0)

            if selected:
                p.setPen(QPen(QColor(COLORS["crimson"]), 2.0))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(pt, 14.0, 14.0)

            p.setPen(QPen(QColor("#070b11"), 1.6))
            p.setBrush(QBrush(col))
            p.drawEllipse(pt, 5.5, 5.5)

            short = nd.get("short_name") or nid[-4:]
            tag = f"{short}"
            if snr is not None:
                tag += f" {float(snr):+.0f}dB"
            self._draw_badge(p, QPointF(pt.x() + 10, pt.y() - 9), tag, col.name(), "#0a131e")

        # 4b. Draw SKY-MESH Live Overhead Aircraft & ISS
        ac_plotted = 0
        if not self._offline_mode:
            ac_col = QColor(COLORS["amber"])
            p.setFont(QFont(FONT_MONO, 7, QFont.Weight.Bold))
            for a in self._aircraft:
                pt = self._latlon_to_screen(a["lat"], a["lon"])
                if pt.x() < -30 or pt.x() > w + 30 or pt.y() < -30 or pt.y() > h + 30:
                    continue
                ac_plotted += 1
                trk = math.radians(float(a.get("track") or 0.0) - 90.0)
                # Heading chevron triangle + velocity vector
                nose = QPointF(pt.x() + math.cos(trk) * 7.5, pt.y() + math.sin(trk) * 7.5)
                left_w = QPointF(pt.x() + math.cos(trk + 2.4) * 5.5, pt.y() + math.sin(trk + 2.4) * 5.5)
                right_w = QPointF(pt.x() + math.cos(trk - 2.4) * 5.5, pt.y() + math.sin(trk - 2.4) * 5.5)
                vec_end = QPointF(pt.x() + math.cos(trk) * 16.0, pt.y() + math.sin(trk) * 16.0)
                p.setPen(QPen(QColor(ac_col.red(), ac_col.green(), ac_col.blue(), 130), 1.0))
                p.drawLine(pt, vec_end)
                p.setPen(QPen(QColor("#070b11"), 1.0))
                p.setBrush(QBrush(ac_col))
                p.drawPolygon(QPolygonF([nose, left_w, right_w]))
                alt_ft = a.get("alt_ft")
                alt_s = f" FL{alt_ft // 100}" if (alt_ft and alt_ft >= 10000) else (f" {alt_ft // 1000}k" if alt_ft else "")
                p.setPen(ac_col)
                p.drawText(QPointF(pt.x() + 9, pt.y() + 3), f"{a['callsign']}{alt_s}")

            if self._iss and self._iss.get("lat") is not None:
                ipt = self._latlon_to_screen(self._iss["lat"], self._iss["lon"])
                if -20 <= ipt.x() <= w + 20 and -20 <= ipt.y() <= h + 20:
                    icol = QColor(COLORS["purple"])
                    p.setPen(QPen(icol, 1.8))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawEllipse(ipt, 9.0, 9.0)
                    p.drawLine(QPointF(ipt.x() - 13, ipt.y()), QPointF(ipt.x() + 13, ipt.y()))
                    p.drawLine(QPointF(ipt.x(), ipt.y() - 13), QPointF(ipt.x(), ipt.y() + 13))
                    self._draw_badge(p, QPointF(ipt.x() + 11, ipt.y() - 10), f"ISS {int(self._iss.get('alt_km', 420))}km", COLORS["purple"], "#140b24")

        # 5. Corner Tactical HUD overlays (Zoom, Scale bar, Cursor Coords)
        layer_lbl = MAP_LAYERS[self._layer]["label"]
        mode_tag = " [OFFLINE CACHE]" if self._offline_mode else (f" | ACFT: {ac_plotted}" if self._aircraft else "")
        self._draw_badge(
            p,
            QPointF(8, 8),
            f"MAP: {layer_lbl}{mode_tag}  Z{self._zoom}  |  NODES: {plotted}",
            COLORS["amber"] if self._offline_mode else COLORS["cyan"],
            "#09101acc",
        )

        # Dynamic Scale bar (bottom-left)
        mpp = meters_per_pixel(self._center_lat, self._zoom)
        target_m = mpp * 100.0
        nice_steps = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1000000]
        scale_m = min(nice_steps, key=lambda s: abs(s - target_m))
        bar_px = max(25.0, min(160.0, scale_m / max(0.01, mpp)))
        scale_txt = f"{scale_m // 1000} km" if scale_m >= 1000 else f"{scale_m} m"

        bx, by = 12.0, h - 18.0
        p.fillRect(QRectF(bx - 4, by - 16, bar_px + 12, 22), QColor(7, 11, 17, 195))
        p.setPen(QPen(QColor(COLORS["cyan"]), 2.0))
        p.drawLine(QPointF(bx, by), QPointF(bx + bar_px, by))
        p.drawLine(QPointF(bx, by - 5), QPointF(bx, by))
        p.drawLine(QPointF(bx + bar_px, by - 5), QPointF(bx + bar_px, by))
        p.setFont(QFont(FONT_MONO, 8, QFont.Weight.Bold))
        p.setPen(QColor(COLORS["text"]))
        p.drawText(QPointF(bx + 4, by - 4), scale_txt)

        # Cursor lat/lon (bottom-right)
        lat_d, lon_d = self._hover_latlon if self._hover_latlon else (self._center_lat, self._center_lon)
        coord_s = f"{lat_d:.5f}, {lon_d:.5f}"
        font = QFont(FONT_MONO, 8, QFont.Weight.Bold)
        p.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(coord_s) + 12
        self._draw_badge(p, QPointF(w - tw - 8, h - 24), coord_s, COLORS["text_dim"], "#09101acc")

    def _draw_badge(self, p: QPainter, pos: QPointF, text: str, fg_hex: str, bg_hex: str) -> None:
        font = QFont(FONT_MONO, 8, QFont.Weight.Bold)
        p.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text) + 10
        th = fm.height() + 4
        rect = QRectF(pos.x(), pos.y(), tw, th)
        p.setPen(QPen(QColor(fg_hex), 1.0))
        p.setBrush(QBrush(QColor(bg_hex)))
        p.drawRoundedRect(rect, 3.0, 3.0)
        p.setPen(QColor(fg_hex))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)
