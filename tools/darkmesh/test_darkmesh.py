#!/usr/bin/env python3
"""Quick self-test for DARKMESH modules, profiles, storage, Web Mercator math, and headless UI."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from config_store import ProfileStore
from gps_worker import format_dms, haversine_km_bearing, latlon_to_maidenhead
from map_widget import latlon_to_world_px, world_px_to_latlon
from storage import MeshStorage
from theme import THEMES, apply_theme_palette


class DarkMeshTests(unittest.TestCase):
    def test_geo_math(self) -> None:
        grid = latlon_to_maidenhead(27.1415, -80.2018)
        self.assertEqual(len(grid), 6)
        self.assertEqual(grid[:4], "EL97")

        dist_km, brng = haversine_km_bearing(27.0, -80.0, 28.0, -80.0)
        self.assertAlmostEqual(dist_km, 111.19, delta=0.5)
        self.assertAlmostEqual(brng, 0.0, delta=0.5)
        self.assertIn("N", format_dms(27.1415, True))
        self.assertIn("W", format_dms(-80.2018, False))

    def test_web_mercator_roundtrip(self) -> None:
        wx, wy = latlon_to_world_px(27.1415, -80.2018, 12)
        lat, lon = world_px_to_latlon(wx, wy, 12)
        self.assertAlmostEqual(lat, 27.1415, places=5)
        self.assertAlmostEqual(lon, -80.2018, places=5)

    def test_profile_store_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "profiles.json"
            store = ProfileStore(p)
            self.assertEqual(store.active_name, "default")
            self.assertTrue(store.create_profile("operator1"))
            store.update({"long_name": "DeadPixel", "short_name": "pixl", "theme": "matrix", "region": "US"})

            reloaded = ProfileStore(p)
            self.assertEqual(reloaded.active_name, "operator1")
            self.assertEqual(reloaded.get("long_name"), "DeadPixel")
            self.assertEqual(reloaded.get("short_name"), "pixl")
            self.assertEqual(reloaded.get("theme"), "matrix")
            self.assertTrue(reloaded.delete_profile("operator1"))
            self.assertEqual(reloaded.active_name, "default")

    def test_sqlite_storage(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            st = MeshStorage(Path(td) / "mesh.db")
            st.save_message("ch:0", "tx", "!12345678", "pixl", "^all", 0, "hello mesh", packet_id=42, ack_status="TX")
            st.update_ack(42, "ACK")
            msgs = st.get_messages("ch:0")
            self.assertEqual(len(msgs), 1)
            self.assertEqual(msgs[0]["ack_status"], "ACK")
            st.close()

    def test_themes(self) -> None:
        for key in THEMES:
            qss = apply_theme_palette(key)
            self.assertIn("QFrame#cyberRail", qss)
        apply_theme_palette("darksec")

    def test_headless_widgets(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from holo_globe import HoloGlobeWidget
        from map_widget import TacticalMapWidget
        from spectral_widget import NodeSigilWidget, SpectralCoreWidget
        from widgets import GnssSkyplotWidget, RfSparklineWidget, SnrBarGraphWidget, TacticalRadarWidget

        app = QApplication.instance() or QApplication([])
        m = TacticalMapWidget()
        m.set_self_position(27.1415, -80.2018, source_type="WIFI")
        r = TacticalRadarWidget()
        h = HoloGlobeWidget()
        h.set_self_position(27.1415, -80.2018, node_id="!14eb49b2")
        sc = SpectralCoreWidget()
        sc.ingest_packet({"from_id": "!14eb49b2", "portnum": "TEXT_MESSAGE_APP", "raw_hex": "0801"}, "pixl")
        ns = NodeSigilWidget()
        ns.set_seed("!14eb49b2")
        s = GnssSkyplotWidget()
        b = SnrBarGraphWidget()
        g = RfSparklineWidget()
        g.add_sample(-95, 7.5)
        for w in (m, r, h, sc, ns, s, b, g):
            w.resize(300, 300)
            w.grab()
        m.shutdown()
        app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
