"""The tunnel's core settings. Run: python -B experiments\\tun\\e5\\test_tun_config.py"""
import json
import unittest
from pathlib import Path

import tun_config

CORE = r"C:\Program Files\DroxyTest\mihomo.exe"
ROUTE = {"name": "PI-WARP", "type": "socks5", "server": "127.0.0.1", "port": 1082}
HOME = ["192.168.0.0/16"]


class TunConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = tun_config.build(CORE, ROUTE, [], HOME)

    def test_the_tunnel_adapter(self):
        tun = self.config["tun"]
        self.assertEqual((tun["enable"], tun["stack"], tun["device"]), (True, "gvisor", "Droxy"))
        self.assertTrue(tun["auto-route"] and tun["strict-route"] and tun["auto-detect-interface"])
        self.assertEqual(tun["dns-hijack"], ["any:53", "tcp://any:53"])
        self.assertEqual(tun["route-exclude-address"], HOME)

    def test_nothing_listens(self):
        for key in ("mixed-port", "port", "socks-port", "redir-port", "tproxy-port", "listeners", "tunnels",
                    "external-controller", "external-controller-pipe", "external-controller-unix",
                    "external-controller-tls", "external-ui"):
            self.assertNotIn(key, self.config)
        self.assertNotIn("listen", self.config["dns"])

    def test_names_are_looked_up_only_through_the_route(self):
        dns = self.config["dns"]
        self.assertEqual((dns["enable"], dns["enhanced-mode"], dns["ipv6"]), (True, "fake-ip", False))
        for key in ("nameserver", "default-nameserver", "proxy-server-nameserver"):
            self.assertTrue(dns[key])
            self.assertTrue(all(s.startswith("https://") and s.endswith("#PI-WARP") for s in dns[key]), key)
        self.assertNotIn("fallback", dns)

    def test_udp_is_refused_on_a_route_without_it_and_never_goes_direct(self):
        self.assertEqual(self.config["rules"][-2:], ["NETWORK,udp,REJECT", "MATCH,PI-WARP"])

    def test_wireguard_keeps_udp(self):
        route = {"name": "WG", "type": "wireguard", "server": "192.0.2.5", "port": 51820}
        self.assertNotIn("NETWORK,udp,REJECT", tun_config.build(CORE, route, [], HOME)["rules"])

    def test_direct_programs_come_first(self):
        rules = tun_config.build(CORE, ROUTE, [r"C:\Apps\game.exe"], HOME)["rules"]
        self.assertEqual(rules[:2], [f"PROCESS-PATH,{CORE},DIRECT", r"PROCESS-PATH,C:\Apps\game.exe,DIRECT"])

    def test_bad_input_is_refused(self):
        for kwargs in ({"direct_programs": [r"C:\a,DIRECT\x.exe"]}, {"home_cidrs": ["0.0.0.0/0"]},
                       {"home_cidrs": ["0.0.0.0/1"]}, {"home_cidrs": ["8.8.8.0/24"]},
                       {"route": {**ROUTE, "name": "a,b"}}, {"route": {**ROUTE, "name": "a#b"}},
                       {"route": {**ROUTE, "server": "proxy.example"}}):
            values = {"core_path": CORE, "route": ROUTE, "direct_programs": [], "home_cidrs": HOME, **kwargs}
            with self.assertRaises(ValueError, msg=str(kwargs)):
                tun_config.build(**values)

    def test_the_saved_trial_file_is_what_the_builder_makes(self):
        saved = json.loads((Path(__file__).parent / "trial.json").read_text(encoding="utf-8"))
        self.assertEqual(saved, tun_config.trial())


if __name__ == "__main__":
    unittest.main()
