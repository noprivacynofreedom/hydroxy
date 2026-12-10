"""First-run setup: what it saves and which WireGuard files it accepts."""
import json
import tempfile
import unittest
from pathlib import Path

from hydroxy import firstrun

FULL = ("[Interface]\nPrivateKey = AAAA\nAddress = 10.10.0.2/32\nDNS = 1.1.1.1\n\n"
        "[Peer]\nPublicKey = BBBB\nEndpoint = 192.0.2.5:51820\nAllowedIPs = 0.0.0.0/0\n")


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "config.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_first_start_is_seen_and_the_settings_are_written(self):
        self.assertTrue(firstrun.needed(self.path))
        firstrun.save(self.path, {"gateway_host": "192.168.1.10", "gateway_user": "admin", "gateway_tunnel_ip": ""})
        self.assertFalse(firstrun.needed(self.path))
        self.assertEqual(json.loads(self.path.read_text())["gateway_host"], "192.168.1.10")

    def test_old_names_are_replaced_and_other_settings_kept(self):
        self.path.write_text(json.dumps({"pi_host": "192.168.1.9", "clash_mixed_port": 7000}))
        data = firstrun.save(self.path, {"gateway_host": "192.168.1.10"})
        self.assertNotIn("pi_host", data)
        self.assertEqual(data["clash_mixed_port"], 7000)

    def test_wrong_values_are_explained_and_nothing_is_written(self):
        for values in ({"gateway_host": "my-pi"}, {"gateway_user": "Bad User"}, {"gateway_tunnel_ip": "x"}):
            with self.assertRaises(ValueError):
                firstrun.save(self.path, values)
        self.assertFalse(self.path.exists())


class WireGuardFileTests(unittest.TestCase):
    def test_only_a_full_tunnel_with_dns_and_one_peer_is_accepted(self):
        self.assertEqual(firstrun.check_wireguard(FULL), [])
        self.assertTrue(firstrun.check_wireguard(FULL.replace("0.0.0.0/0", "10.10.0.1/32")))
        self.assertTrue(firstrun.check_wireguard(FULL.replace("DNS = 1.1.1.1\n", "")))
        self.assertTrue(firstrun.check_wireguard(FULL + "\n[Peer]\nPublicKey = C\nAllowedIPs = 10.0.0.0/8\n"))

    def test_a_problem_never_shows_the_key(self):
        bad = FULL.replace("0.0.0.0/0", "10.10.0.1/32")
        self.assertNotIn("AAAA", " ".join(firstrun.check_wireguard(bad)))

    def test_import_copies_the_file_for_the_tunnel_script(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "pc.conf"
            src.write_text(FULL)
            target = firstrun.import_wireguard(src, home=Path(folder))
            self.assertEqual(target.name, "hydroxy-pc.conf")
            self.assertEqual(target.read_text(), FULL)
            src.write_text("hello")
            with self.assertRaises(ValueError):
                firstrun.import_wireguard(src, home=Path(folder))


if __name__ == "__main__":
    unittest.main()
