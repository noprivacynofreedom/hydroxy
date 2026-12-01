"""The 3D map must only show what is true: tested results and bytes that really moved."""
import math
import unittest

from proxy_gui import api, home, scene
from tests import test_startup

PROXIES = {"ROUTE": {"type": "Selector", "now": "PI-WARP", "all": ["PI-WARP"]}}


def conn(key, exit_name, down, up=0):
    return {"id": key, "chains": [exit_name, "ROUTE"], "download": down, "upload": up}


class LaneTests(unittest.TestCase):
    def test_bytes_are_split_by_where_they_left(self):
        meter = api.TrafficMeter()
        meter.update({"connections": [conn("a", "PI-WARP", 100), conn("b", "DIRECT", 100)]}, now=1.0)
        meter.update({"connections": [conn("a", "PI-WARP", 2100, 50), conn("b", "DIRECT", 100)]}, now=2.0)
        self.assertEqual(meter.lanes["proxy"], (2000.0, 50.0, 1))
        self.assertEqual(meter.lanes["direct"], (0.0, 0.0, 1))


class MapStateTests(unittest.TestCase):
    def live(self, **sites):
        live = home.LiveState()
        live.proxies, live.updated = PROXIES, 1.0
        live.sites = {name: {"ok": ok} for name, ok in sites.items()}
        return live

    def proxy_links(self, links):
        return {link.status for link in links if link.lane == "proxy" and link.a != "pc"}

    def test_untested_is_never_shown_as_working(self):
        nodes, links = scene.build_state(True, self.live(), ["PI-WARP"])
        self.assertEqual(self.proxy_links(links), {"unknown"})
        self.assertEqual(links[-1].status, "unknown")   # direct lane: nothing has come back

    def test_results_colour_the_whole_proxy_path(self):
        for sites, expected in (({"a": True}, "ok"), ({"a": True, "b": False}, "warn"), ({"a": False}, "bad")):
            _, links = scene.build_state(True, self.live(**sites), ["One", "Two"])
            self.assertEqual(self.proxy_links(links), {expected})

    def test_direct_lane_works_only_when_data_comes_back(self):
        live = self.live()
        live.meter.lanes = {"direct": (0.0, 500.0, 3)}
        self.assertEqual(scene.build_state(True, live, [])[1][-1].status, "unknown")
        live.meter.lanes = {"direct": (900.0, 0.0, 3)}
        self.assertEqual(scene.build_state(True, live, [])[1][-1].status, "ok")

    def test_stopped_core_is_all_off(self):
        nodes, links = scene.build_state(False, self.live(a=True), ["PI-WARP"])
        self.assertEqual({link.status for link in links}, {"off"})

    def test_no_bytes_no_dots_and_more_bytes_more_dots(self):
        self.assertEqual(scene.dots_for(0), 0)
        self.assertTrue(0 < scene.dots_for(1_000) < scene.dots_for(5_000_000) <= 9)

    def test_farther_is_higher_and_smaller(self):
        near, far = (scene.project((2, 0, z), 0.0, 1000, 300, 70) for z in (-2, 2))
        self.assertLess(far[1], near[1])
        self.assertLess(abs(far[0] - 500), abs(near[0] - 500))


class FitTests(unittest.TestCase):
    def test_shapes_stay_clear_of_labels_and_inside_the_map_at_any_width(self):
        nodes = [scene.Node(k, k if k != "hop0" else "hop", k, "", "ok") for k in ("pc", "core", "hop0", "net")]
        direct = scene.Link("core", "net", "direct", "ok")
        height = scene.HEIGHT
        for width in (900, 1000, 1400, 1900, 3800):
            scale, stretch = scene.fit(width, height)
            where = scene.positions(nodes, stretch)
            see = lambda p: scene.project(p, 0.0, width, height, scale)
            for node in nodes:
                ox, oy, oz = where[node.key]
                for turn in (0.0, 0.8):
                    c, s = math.cos(turn), math.sin(turn)
                    for x, y, z in scene.shape(node.kind)[0]:
                        sx, sy, _ = see((ox + x * c - z * s, oy + y, oz + x * s + z * c))
                        self.assertTrue(56 < sy < height - 4 and 0 < sx < width, (width, node.kind, sx, sy))
            for point in scene.lane_path(direct, where):
                self.assertLess(see(point)[1], height - 12, width)


class MapWindowTests(test_startup.WindowBase):
    def test_animation_moves_items_without_creating_new_ones(self):
        view = self.win.view.scene
        count = len(view.find_all())
        for _ in range(50):
            view.clock += 0.033
            view._move()
        self.assertEqual(len(view.find_all()), count)

    def test_detail_screens_sit_under_diagnostics(self):
        self.assertEqual(self.win.sub_bar.winfo_manager(), "")
        self.win.diag_button.invoke()
        self.assertEqual((self.win.tab, self.win.sub_bar.winfo_manager()), ("status", "pack"))


if __name__ == "__main__":
    unittest.main()
