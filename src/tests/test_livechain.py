import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from hydroxy import livechain


class Echo(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        body = json.dumps({"asked for": self.path}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Echo)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/json"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_a_proxy_from_the_environment_is_not_used(self):
        proxy = f"http://127.0.0.1:{self.server.server_address[1]}"
        with mock.patch.dict(os.environ, {"http_proxy": proxy, "HTTP_PROXY": proxy, "no_proxy": "", "NO_PROXY": ""}):
            self.assertEqual(livechain._fetch_json(self.url), {"asked for": "/json"})


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def monitor(state="on", answer=None, clock=None):
    calls = []

    def fetch(url):
        calls.append(url)
        if "dnsleak" in url:
            return [{"ip": "198.51.100.1", "mullvad_dns": True}]
        return answer if answer is not None else {"ip": "198.51.100.9", "mullvad_exit_ip": True, "city": "Berlin", "country": "Germany"}
    mon = livechain.Monitor("homerelay@192.168.1.10", "203.0.113.5", "192.168.1.10", clock=clock or Clock(),
                            tunnel_state=lambda: state, fetch=fetch, ping=lambda host: 3.0)
    return mon, calls


class MaskTests(unittest.TestCase):
    def test_masks_every_address_unless_shown(self):
        self.assertEqual(livechain.mask("relay 203.0.113.5 > 198.51.100.9"), "relay 203.•.•.• > 198.•.•.•")
        self.assertEqual(livechain.mask("203.0.113.5", show=True), "203.0.113.5")


class ProbeTests(unittest.TestCase):
    def test_no_outside_check_while_the_tunnel_is_off(self):
        mon, calls = monitor(state="off")
        mon.probe_once(1000.0, {})
        self.assertEqual(calls, [])
        self.assertEqual(mon.hops["pc"].status, "off")

    def test_exit_and_dns_pass_through_the_tunnel(self):
        mon, calls = monitor()
        mon.probe_once(1000.0, {})
        self.assertEqual(mon.hops["internet"].status, "up")
        self.assertTrue(mon.dns_state.startswith("pass"))
        self.assertEqual(len(calls), 2)
        logged = " ".join(text for _, text in mon.events)
        self.assertNotIn("198.51.100.9", livechain.mask(logged))

    def test_exit_on_the_relay_or_not_mullvad_is_a_leak(self):
        mon, _ = monitor(answer={"ip": "203.0.113.5", "mullvad_exit_ip": False})
        mon.probe_once(1000.0, {})
        self.assertEqual(mon.hops["internet"].status, "down")
        self.assertIn("LEAK", mon.hops["internet"].note)
        mon, _ = monitor(answer={"ip": "8.8.8.8", "mullvad_exit_ip": False})
        mon.probe_once(1000.0, {})
        self.assertIn("not Mullvad", mon.hops["internet"].note)


class StreamTests(unittest.TestCase):
    def test_counters_become_rates_and_status(self):
        clock = Clock()
        mon, _ = monitor(clock=clock)
        for line in ("UP 3600", "MVEP 203.0.113.9 51820", "MODE nested", "IF wg0 1000 5000", "IF ss0 0 0",
                     "IF mv0 100 100", "TICK"):
            mon.feed(line)
        clock.t += 1
        for line in ("IF wg0 3000 15000", "IF ss0 4000 2000", "IF mv0 1100 1300", "MVRTT 41.5", "TICK"):
            mon.feed(line)
        self.assertEqual(mon.mode, "nested")
        self.assertEqual(mon.hops["pc"].up[-1], 2000)       # wg0 rx = from this PC
        self.assertEqual(mon.hops["pc"].down[-1], 10000)
        self.assertEqual(mon.hops["exitrelay"].up[-1], 2000)   # ss0 tx = toward relay
        self.assertEqual(mon.hops["exitrelay"].status, "up")
        self.assertEqual(mon.hops["mullvad"].status, "up")
        self.assertEqual(mon.hops["mullvad"].latency_ms, 41.5)
        self.assertEqual(mon.hops["mullvad"].address, "203.0.113.9")

    def test_missing_mullvad_tunnel_is_down_in_nested_mode(self):
        mon, _ = monitor()
        for line in ("MODE nested", "IF mv0 - -", "TICK"):
            mon.feed(line)
        self.assertEqual(mon.hops["mullvad"].status, "down")
        self.assertIn("mv0", mon.hops["mullvad"].note)

    def test_card_rows_are_masked_by_default(self):
        mon, _ = monitor()
        rows = dict(livechain.details(mon, "exitrelay", show=False))
        self.assertEqual(rows["Address"], "203.•.•.•")
        self.assertIn("SEES YOUR SITES", rows["Can see"])
        self.assertEqual(dict(livechain.details(mon, "exitrelay", show=True))["Address"], "203.0.113.5")


if __name__ == "__main__":
    unittest.main()


class ModeVerdictTests(unittest.TestCase):
    def test_no_hole_is_claimed_until_the_gateway_reports_its_mode(self):
        mon, _ = monitor()
        mon.tunnel = "on"
        self.assertTrue(livechain.verdict(mon)[1].startswith("NOT YET KNOWN"))
        mon.feed("MODE separate")
        self.assertTrue(livechain.verdict(mon)[1].startswith("HOLE AT RELAY"))
        mon.feed("MODE nested")
        self.assertNotIn("HOLE", livechain.verdict(mon)[1])

    def test_the_mode_last_set_from_this_pc_is_the_starting_guess(self):
        mon = livechain.Monitor(None, "203.0.113.5", "198.51.100.10", mode="nested")
        self.assertEqual(mon.mode, "nested")
        self.assertFalse(mon.mode_read)
