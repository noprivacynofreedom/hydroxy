"""NIC through Hydroxy's TUN service: settings built from the WireGuard hop, keys handed over, state read."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from hydroxy import nic, tunservice
from tests import test_startup

PUB = "A" * 43 + "="
HOP = {"name": "Home gateway", "protocol": "wireguard", "server": "192.168.1.5", "port": 51820, "ip": "10.10.0.2/32",
       "public_key": PUB, "private_key_protected": "sealed-1", "preshared_key_protected": "sealed-2", "mtu": 1280,
       "detour": "", "enabled": True}
CAN_REFUSE_REMOVAL = os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() != 0


def unseal(sealed):
    return "KEY-" + sealed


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

    @unittest.skipUnless(CAN_REFUSE_REMOVAL, "needs POSIX file permissions")
    def test_files_that_cannot_be_removed_are_returned(self):
        with tempfile.TemporaryDirectory() as folder:
            proposal, keys = nic.write_proposal(HOP, Path(folder), unseal=unseal)
            kept = proposal.parent
            os.chmod(kept, 0o500)
            try:
                left = nic.forget(proposal)
            finally:
                os.chmod(kept, 0o700)
            self.assertEqual(sorted(left), sorted([proposal, keys[nic.KEY], keys[nic.PSK]]))
            self.assertEqual(sorted(p.name for p in kept.iterdir()),
                             sorted([proposal.name, nic.KEY, nic.PSK]))
            self.assertNotIn("KEY-sealed-1", keys[nic.KEY].read_text())
            self.assertEqual(nic.forget(proposal), [])
            self.assertFalse(kept.exists())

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


@unittest.skipUnless(CAN_REFUSE_REMOVAL, "needs POSIX file permissions")
class LeftoverKeyTests(test_startup.WindowBase):
    def setUp(self):
        super().setUp()
        for name, answer in (("askokcancel", True), ("showerror", None)):
            patch = mock.patch(f"hydroxy.app.messagebox.{name}", return_value=answer)
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)
        self.win.show_tab("home")
        self.view = self.win.view

    def hand_over(self, proposal, keys):
        return mock.patch.multiple("hydroxy.nic", available=mock.Mock(return_value=True),
                                   in_place=mock.Mock(return_value=False),
                                   write_proposal=mock.Mock(return_value=(proposal, keys)))

    def test_key_copies_that_cannot_be_removed_are_named_in_the_footer_once(self):
        proposal, keys = nic.write_proposal(HOP, Path(self.tmp) / "nic", unseal=unseal)
        kept = proposal.parent
        os.chmod(kept, 0o500)
        wanted = nic.tun_settings(HOP)
        try:
            with self.hand_over(proposal, keys), \
                    mock.patch("hydroxy.tunservice.apply_elevated",
                               return_value=(False, "The service did not answer.")), \
                    mock.patch("hydroxy.hops.load", return_value={"hops": [HOP]}):
                self.view.toggle_nic()
                self.showerror.assert_called_once_with("NIC", "The service did not answer.")
                self.assertIn(f"could not remove the copies of the WireGuard key in {kept}", self.win.footer.cget("text"))
                self.win.footer.configure(text="unchanged")
                self.win._nic_wait = (proposal, wanted, time.time() - 301)
                self.view._nic_poll()
                self.assertIn(str(kept), self.win.footer.cget("text"))
                self.win.footer.configure(text="unchanged")
                self.win._nic_wait = (proposal, wanted, time.time())
                with mock.patch("hydroxy.nic.in_place", return_value=True), \
                        mock.patch.object(self.view, "toggle_tun") as tun:
                    self.view._nic_poll()
                tun.assert_called_once_with(via_nic=True)
                self.assertIn(str(kept), self.win.footer.cget("text"))
        finally:
            os.chmod(kept, 0o700)

    def test_nothing_is_said_when_every_key_copy_is_gone(self):
        proposal, keys = nic.write_proposal(HOP, Path(self.tmp) / "nic", unseal=unseal)
        self.win.footer.configure(text="unchanged")
        with self.hand_over(proposal, keys), \
                mock.patch("hydroxy.tunservice.apply_elevated", return_value=(False, "The service did not answer.")), \
                mock.patch("hydroxy.hops.load", return_value={"hops": [HOP]}):
            self.view.toggle_nic()
        self.assertFalse(proposal.parent.exists())
        self.assertEqual(self.win.footer.cget("text"), "unchanged")


if __name__ == "__main__":
    unittest.main()
