"""NIC through Hydroxy's TUN service: settings built from the WireGuard hop, keys handed over, state read."""
import json
import tempfile
import unittest
from pathlib import Path

from hydroxy import nic, tunservice

PUB = "A" * 43 + "="
HOP = {"name": "Home gateway", "protocol": "wireguard", "server": "192.168.1.5", "port": 51820, "ip": "10.10.0.2/32",
       "public_key": PUB, "private_key_protected": "sealed-1", "preshared_key_protected": "sealed-2", "mtu": 1280,
       "detour": "", "enabled": True}


class SettingsTests(unittest.TestCase):
    def test_every_connection_goes_through_the_gateway_hop_with_no_exceptions(self):
        s = nic.tun_settings(HOP)
        self.assertEqual(s["route"], "Home gateway")
        self.assertEqual(s["direct_programs"], [])
        self.assertEqual(s["home_cidrs"], [])
        server = s["servers"][0]
        self.assertEqual((server["type"], server["ip"], server["private_key_file"], server["preshared_key_file"]),
                         ("wireguard", "10.10.0.2", "gateway.key", "gateway.psk"))
        self.assertNotIn("sealed-1", json.dumps(s))

    def test_the_gateway_hop_is_found_by_address_then_by_being_first(self):
        other = dict(HOP, name="Other", server="203.0.113.9")
        relay = dict(HOP, name="Relay", detour="Home gateway", server="192.168.1.5")
        data = {"hops": [other, relay, HOP]}
        self.assertEqual(nic.gateway_hop(data, "192.168.1.5")["name"], "Home gateway")
        self.assertEqual(nic.gateway_hop(data, "")["name"], "Other")
        self.assertIsNone(nic.gateway_hop({"hops": []}))

    def test_keys_are_written_for_the_service_and_forgotten(self):
        with tempfile.TemporaryDirectory() as folder:
            proposal, keys = nic.write_proposal(HOP, Path(folder), unseal=lambda s: "KEY-" + s)
            self.assertEqual(keys[nic.KEY].read_text().strip(), "KEY-sealed-1")
            self.assertEqual(json.loads(proposal.read_text())["route"], "Home gateway")
            nic.forget(proposal)
            self.assertFalse(proposal.parent.exists())

    def test_in_place_and_state(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            wanted = nic.tun_settings(HOP)
            self.assertFalse(nic.in_place(wanted, path))
            path.write_text(json.dumps(wanted))
            self.assertTrue(nic.in_place(wanted, path))
            self.assertTrue(nic.route_is_wireguard(path))
            self.assertEqual(nic.state(read_wg=lambda: {"state": "off"}, read_tun=lambda: {"state": "on"}, path=path), "on")
            self.assertEqual(nic.state(read_wg=lambda: {"state": "off"}, read_tun=lambda: {"state": "route-down"}, path=path), "no-homerelay")
            self.assertEqual(nic.state(read_wg=lambda: {"state": "off"}, read_tun=lambda: {"state": "off"}, path=path), "off")
            path.write_text(json.dumps({"route": "W", "servers": [{"name": "W", "type": "socks5"}]}))
            self.assertEqual(nic.state(read_wg=lambda: {"state": "off"}, read_tun=lambda: {"state": "on"}, path=path), "off")   # TUN, but not WireGuard
            # the plain WireGuard adapter is up: that is NIC too
            self.assertEqual(nic.state(read_wg=lambda: {"state": "on"}, read_tun=lambda: {"state": "off"}, path=path), "on")


class ApplyTests(unittest.TestCase):
    def test_key_files_are_passed_to_the_service(self):
        calls = []
        ok, _ = tunservice.apply_elevated(Path(r"C:\d\s.json"), shell=lambda *a: calls.append(a) or 42,
                                          keys={"gateway.key": Path(r"C:\d\gateway.key")})
        self.assertTrue(ok)
        self.assertIn(r'apply --file "C:\d\s.json" --key "gateway.key=C:\d\gateway.key"', calls[0][3])
        self.assertFalse(tunservice.apply_elevated(Path("x"), shell=lambda *a: 42, keys={"a b": Path("k")})[0])


if __name__ == "__main__":
    unittest.main()
