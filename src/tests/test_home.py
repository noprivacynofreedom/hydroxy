"""Live dashboard tests: controller calls, speeds, verdict, hidden IP and in-place updates.

A small server on 127.0.0.1 stands in for the core. Nothing leaves this PC.
"""
import json
import threading
import tkinter as tk
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from proxy_gui import api, home
from proxy_gui.core import redact
from tests import test_startup

PROXIES = {"ROUTE": {"type": "Selector", "now": "PI-WARP", "all": ["PI-WARP", "PI-DIRECT", "DIRECT"]}}
CONNECTIONS = {"downloadTotal": 5000, "uploadTotal": 1000, "memory": 2048, "connections": [
    {"id": "a1", "download": 4096, "upload": 100, "chains": ["PI-WARP", "ROUTE"], "rule": "Match", "rulePayload": "",
     "metadata": {"process": "app.exe", "host": "example.com", "destinationPort": "443"}}]}


class FakeCore(BaseHTTPRequestHandler):
    calls: list = []

    def log_message(self, *args):
        pass

    def answer(self, status, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_any(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        type(self).calls.append((self.command, self.path, body))
        if self.path.startswith("http://"):          # used as a web proxy by site_test
            return self.answer(502 if "bad" in self.path else 403)
        if self.headers.get("Authorization") != "Bearer right":
            return self.answer(401, {})
        if "/delay" in self.path:
            return self.answer(200, {"delay": 42}) if "PI-WARP" in self.path else self.answer(504, {})
        if self.command == "GET":
            replies = {"/connections": CONNECTIONS, "/configs": {"mode": "Rule"}, "/proxies": {"proxies": PROXIES}}
            return self.answer(200, replies[self.path])
        self.answer(204)

    do_GET = do_PUT = do_PATCH = handle_any


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeCore)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.port = cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeCore.calls.clear()
        self.core = api.Controller(self.port, "right")

    def test_snapshot_and_wrong_password(self):
        self.assertEqual(self.core.snapshot()["mode"], "rule")
        with self.assertRaises(OSError):
            api.Controller(self.port, "wrong").snapshot()

    def test_ping_value_and_failure(self):
        self.assertEqual(self.core.delay("PI-WARP"), 42)
        self.assertIsNone(self.core.delay("PI-DIRECT"))

    def test_global_mode_points_global_at_the_route_first(self):
        self.core.set_mode("global", "PI-WARP")
        self.assertEqual(FakeCore.calls, [("PUT", "/proxies/GLOBAL", {"name": "PI-WARP"}),
                                          ("PATCH", "/configs", {"mode": "global"})])

    def test_site_answer_counts_as_reached_but_proxy_error_does_not(self):
        self.assertTrue(api.site_test("http://site.test/", self.port)["ok"])
        self.assertFalse(api.site_test("http://bad.test/", self.port)["ok"])

    def test_new_password_every_start(self):
        self.assertNotEqual(api.new_controller_credentials()[1], api.new_controller_credentials()[1])
        self.assertNotIn("abc123", redact('"secret": "abc123"'))


class MeterTests(unittest.TestCase):
    def test_speed_from_totals_and_never_negative_after_restart(self):
        meter = api.TrafficMeter()
        meter.update({"downloadTotal": 1000, "uploadTotal": 0}, now=10.0)
        meter.update({"downloadTotal": 5000, "uploadTotal": 200}, now=12.0)
        self.assertEqual((meter.down, meter.up), (2000.0, 100.0))
        meter.update({"downloadTotal": 0, "uploadTotal": 0}, now=13.0)
        self.assertEqual((meter.down, meter.up), (0.0, 0.0))


class VerdictTests(unittest.TestCase):
    def state(self, **sites):
        live = home.LiveState()
        live.updated, live.proxies = 1.0, PROXIES
        live.sites = {name: {"ok": ok} for name, ok in sites.items()}
        return live

    def test_never_says_working_without_a_real_test(self):
        self.assertNotIn("Working", home.verdict(True, self.state())[0])
        self.assertEqual(home.verdict(True, self.state(a=True, b=True))[0], "Working end to end")
        self.assertEqual(home.verdict(True, self.state(a=True, b=False))[0], "Partly working")
        self.assertEqual(home.verdict(True, self.state(a=False))[0], "Not getting through")
        self.assertEqual(home.verdict(False, self.state(a=True))[0], "Not connected")


class DashboardTests(test_startup.WindowBase):
    def setUp(self):
        super().setUp()
        running = mock.patch.object(type(self.win.core), "running", new_callable=mock.PropertyMock, return_value=True)
        running.start()
        self.addCleanup(running.stop)
        self.win.render()

    def snapshot(self):
        home.apply_snapshot(self.win, {"connections": CONNECTIONS, "mode": "rule", "proxies": PROXIES})
        self.win.update()

    def test_live_update_keeps_buttons_and_lists_proxies(self):
        button = self.win.check_btn
        self.snapshot()
        self.snapshot()
        self.assertTrue(button.winfo_exists())
        self.assertEqual(list(self.win.view.route_widgets), ["PI-WARP", "PI-DIRECT", "DIRECT"])
        self.assertEqual(self.win.view.route_widgets["PI-WARP"][0].cget("text"), "In use")
        self.assertEqual(self.win.view.stats["active"].cget("text"), "1")

    def test_ip_is_hidden_until_revealed(self):
        self.win.live.ip = {"ip": "203.0.113.7", "loc": "NZ", "colo": "AKL", "warp": "on"}
        self.win.view.refresh()
        self.assertNotIn("203.0.113.7", self.win.view.ip_text.cget("text"))
        self.win.view.toggle_ip()
        self.assertIn("203.0.113.7", self.win.view.ip_text.cget("text"))

    def test_connections_tab_updates_rows_in_place(self):
        self.snapshot()
        self.win.show_tab("connections")
        table = self.win.view.table
        self.snapshot()
        self.assertTrue(table.winfo_exists())
        self.assertEqual(table.item("a1")["values"][:3], ["app.exe", "example.com:443", "ROUTE > PI-WARP"])


if __name__ == "__main__":
    unittest.main()
