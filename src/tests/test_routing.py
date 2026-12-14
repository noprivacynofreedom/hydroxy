"""Tests for the GUI-managed setup: validation, multihop chains, core config and storage."""
import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from hydroxy import routing
from hydroxy.config import Config
from hydroxy.core import CoreManager

BASE = {
    "servers": [
        {"name": "HOME-DIRECT", "type": "socks5", "server": "127.0.0.1", "port": 1080},
        {"name": "HOME-WARP", "type": "socks5", "server": "127.0.0.1", "port": 1082},
        {"name": "Far", "type": "http", "server": "proxy.example.com", "port": 8080},
    ],
    "chains": [{"name": "Double", "hops": ["HOME-DIRECT", "Far"]}],
    "active": "HOME-WARP",
    "direct_rules": ["PROCESS-NAME,steam.exe", "IP-CIDR,192.168.1.0/24"],
}


def setup_with(**changes):
    data = copy.deepcopy(BASE)
    data.update(changes)
    return data


class ValidationTests(unittest.TestCase):
    def assert_bad(self, data):
        with self.assertRaises(ValueError):
            routing.validate(data)

    def test_good_setup_passes(self):
        routing.validate(setup_with())

    def test_bad_server_values(self):
        for field, value in [("name", "DIRECT"), ("name", "a,b"), ("name", ""), ("type", "ssh"),
                             ("server", "bad host!"), ("port", 0), ("port", "80")]:
            data = setup_with()
            data["servers"][2][field] = value
            self.assert_bad(data)

    def test_duplicate_names(self):
        self.assert_bad(setup_with(chains=[{"name": "HOME-WARP", "hops": ["HOME-DIRECT", "Far"]}]))

    def test_chain_needs_two_known_different_hops(self):
        for hops in (["Far"], ["Far", "Nope"], ["Far", "Far"]):
            self.assert_bad(setup_with(chains=[{"name": "C", "hops": hops}]))

    def test_active_must_exist(self):
        self.assert_bad(setup_with(active="Gone"))

    def test_rules_cannot_inject_extra_fields(self):
        for rule in ("PROCESS-NAME,a.exe,REJECT", "MATCH,x", "IP-CIDR,not-an-ip", "DOMAIN-SUFFIX,a\nb"):
            self.assert_bad(setup_with(direct_rules=[rule]))

    def test_a_server_that_is_not_an_entry_is_a_value_error(self):
        for wrong in (1, "Far", None, ["Far"]):
            data = setup_with()
            data["servers"] = [wrong]
            self.assert_bad(data)


class CoreConfigTests(unittest.TestCase):
    def test_chain_links_each_hop_to_the_one_before(self):
        out = json.loads(routing.build_core_config(setup_with(active="Double"), 7897))
        exit_node = next(p for p in out["proxies"] if p["name"] == "Double")
        self.assertEqual((exit_node["server"], exit_node["dialer-proxy"]), ("proxy.example.com", "HOME-DIRECT"))
        self.assertEqual((out["rules"][-1], out["proxy-groups"][0]["proxies"][0]), ("MATCH,ROUTE", "Double"))

    def test_local_only_and_direct_rules_first(self):
        out = json.loads(routing.build_core_config(setup_with(), 7897))
        self.assertEqual((out["mixed-port"], out["bind-address"], out["allow-lan"], out["tun"]["enable"]),
                         (7897, "127.0.0.1", False, False))
        self.assertNotIn("external-controller", out)
        self.assertEqual(out["rules"], ["IP-CIDR,127.0.0.0/8,DIRECT,no-resolve",
                                        "IP-CIDR,169.254.0.0/16,DIRECT,no-resolve", "PROCESS-NAME,steam.exe,DIRECT",
                                        "IP-CIDR,192.168.1.0/24,DIRECT,no-resolve", "MATCH,ROUTE"])

    def test_warns_when_a_later_hop_is_a_local_address(self):
        notes = routing.chain_warnings(setup_with(), ["Far", "HOME-WARP"])
        self.assertEqual(len(notes), 1)
        self.assertIn("HOME-WARP", notes[0])
        self.assertEqual(routing.chain_warnings(setup_with(), ["HOME-DIRECT", "Far"]), [])


class EditTests(unittest.TestCase):
    def test_server_in_use_cannot_be_removed(self):
        for name in ("HOME-WARP", "Far"):   # the active route, and a chain hop
            with self.assertRaises(ValueError):
                routing.remove_server(setup_with(), name)

    def test_rename_follows_into_chains_and_active(self):
        new = {"name": "Gateway A", "type": "socks5", "server": "127.0.0.1", "port": 1080}
        out = routing.put_server(setup_with(active="HOME-DIRECT"), new, old_name="HOME-DIRECT")
        self.assertEqual((out["active"], out["chains"][0]["hops"]), ("Gateway A", ["Gateway A", "Far"]))


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.core = self.tmp / "verge-mihomo.exe"
        self.core.write_bytes(b"MZ")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_save_load_and_invalid_save_keeps_old_file(self):
        path = self.tmp / "routing.json"
        routing.save(path, setup_with())
        with self.assertRaises(ValueError):
            routing.save(path, setup_with(active="Gone"))
        self.assertEqual(routing.load(path), BASE)

    def test_core_uses_gui_setup_without_any_profile_file(self):
        cfg = Config(gateway_host="192.168.1.10", data_dir=str(self.tmp), core_path=str(self.core), clash_mixed_port=47123)
        routing.save(routing.setup_path(cfg), setup_with())

        class Ok:
            returncode, stdout, stderr = 0, "ok", ""

        class Launched(Exception):
            pass

        def popen(*a, **k):
            raise Launched()

        message = CoreManager(cfg, None, popen=popen, run=lambda *a, **k: Ok(),
                              admin_check=lambda: False).start()
        self.assertIn("Launched", message)
        written = json.loads((self.tmp / "core" / "config.yaml").read_text(encoding="utf-8"))
        self.assertEqual(written["mixed-port"], 47123)

    def test_first_setup_matches_the_homerelay_defaults(self):
        rules = self.tmp / "rules.yaml"
        rules.write_text("prepend-rules:\n  - PROCESS-NAME,cs2.exe,DIRECT\n  - IP-CIDR,100.64.0.0/10,DIRECT,no-resolve\n",
                         encoding="utf-8")
        data = routing.first_setup(Config(gateway_host="192.168.1.10", data_dir=str(self.tmp), rules_path=str(rules), route_choice="HOME-WARP", warp_on_gateway=True))
        self.assertEqual([s["name"] for s in data["servers"]], ["HOME-DIRECT", "HOME-WARP"])
        self.assertEqual(data["active"], "HOME-WARP")
        self.assertEqual(data["direct_rules"], ["PROCESS-NAME,cs2.exe", "IP-CIDR,100.64.0.0/10"])

    def test_the_block_list_is_refused_before_any_route(self):
        data = routing.validate({"servers": [], "chains": [], "active": "DIRECT", "direct_rules": ["PROCESS-NAME,game.exe"],
                                 "block_rules": ["DOMAIN-SUFFIX,telemetry.example", "IP-CIDR,203.0.113.0/24"]})
        import json as _json
        built = routing.build_core_config(data, 7890)
        rules = (_json.loads(built) if isinstance(built, str) else built)["rules"]
        block = rules.index("DOMAIN-SUFFIX,telemetry.example,REJECT")
        self.assertLess(block, rules.index("PROCESS-NAME,game.exe,DIRECT"))
        self.assertIn("IP-CIDR,203.0.113.0/24,REJECT,no-resolve", rules)
        with self.assertRaises(ValueError):
            routing.validate({**data, "block_rules": ["NOT-A-KIND,x"]})
        self.assertTrue(all(r.startswith("DOMAIN-SUFFIX,") for r in routing.TELEMETRY))

    def test_warp_is_only_an_optional_hop(self):
        data = routing.first_setup(Config(gateway_host="192.168.1.10", data_dir=str(self.tmp)))
        self.assertEqual([s["name"] for s in data["servers"]], ["HOME-DIRECT"])
        self.assertEqual(data["active"], "HOME-DIRECT")


if __name__ == "__main__":
    unittest.main()
