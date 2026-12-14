"""First-run setup: what it saves and which WireGuard files it accepts."""
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        self.path.write_text(json.dumps({"homerelay_host": "192.168.1.9", "clash_mixed_port": 7000}))
        data = firstrun.save(self.path, {"gateway_host": "192.168.1.10"})
        self.assertNotIn("homerelay_host", data)
        self.assertEqual(data["clash_mixed_port"], 7000)

    def test_wrong_values_are_explained_and_nothing_is_written(self):
        for values in ({"gateway_host": "my-homerelay"}, {"gateway_user": "Bad User"}, {"gateway_tunnel_ip": "x"}):
            with self.assertRaises(ValueError):
                firstrun.save(self.path, values)
        self.assertFalse(self.path.exists())

    def test_a_write_that_fails_half_way_leaves_the_old_file_untouched(self):
        self.path.write_text('{"gateway_host": "192.168.1.9"}', encoding="utf-8")
        write = Path.write_text

        def half(file, text, *args, **options):
            write(file, text[:len(text) // 2], *args, **options)
            raise OSError(28, "No space left on device")

        with mock.patch.object(Path, "write_text", half):
            with self.assertRaises(OSError):
                firstrun.save(self.path, {"gateway_host": "192.168.1.10"})
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), {"gateway_host": "192.168.1.9"})

    @unittest.skipUnless(os.name == "posix", "file modes are POSIX")
    def test_a_new_file_is_as_private_as_one_written_directly(self):
        for mask in (0o022, 0o077):
            with self.subTest(umask=oct(mask)):
                saved, direct = (Path(self.dir.name) / f"{name}{mask:o}.json" for name in ("saved", "direct"))
                old = os.umask(mask)
                try:
                    firstrun.save(saved, {"gateway_host": "192.168.1.10"})
                    direct.write_text("{}", encoding="utf-8")
                finally:
                    os.umask(old)
                self.assertEqual(stat.S_IMODE(saved.stat().st_mode), stat.S_IMODE(direct.stat().st_mode))


class WireGuardFileTests(unittest.TestCase):
    def test_only_a_full_tunnel_with_dns_and_one_peer_is_accepted(self):
        self.assertEqual(firstrun.check_wireguard(FULL), [])
        self.assertTrue(firstrun.check_wireguard(FULL.replace("0.0.0.0/0", "10.10.0.1/32")))
        self.assertTrue(firstrun.check_wireguard(FULL.replace("DNS = 1.1.1.1\n", "")))
        self.assertTrue(firstrun.check_wireguard(FULL + "\n[Peer]\nPublicKey = C\nAllowedIPs = 10.0.0.0/8\n"))

    def test_lines_that_run_commands_as_administrator_are_refused(self):
        for key in ("PreUp", "PostUp", "PreDown", "PostDown", "postup"):
            with self.subTest(key=key):
                problems = firstrun.check_wireguard(FULL.replace("DNS = 1.1.1.1\n", f"DNS = 1.1.1.1\n{key} = ip rule add\n"))
                self.assertEqual(len(problems), 1)
                self.assertIn("administrator", problems[0])
        self.assertEqual(firstrun.check_wireguard(FULL), [])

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

    @unittest.skipUnless(os.name == "posix", "file modes are POSIX")
    def test_the_copy_is_private_from_the_moment_it_is_created(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "pc.conf"
            src.write_text(FULL)
            old = os.umask(0)
            try:
                target = firstrun.import_wireguard(src, home=Path(folder))
            finally:
                os.umask(old)
            self.assertEqual((stat.S_IMODE(target.stat().st_mode), target.read_text()), (0o600, FULL))

    @unittest.skipUnless(os.name == "posix", "file modes are POSIX")
    def test_a_chmod_that_fails_leaves_no_key_readable_by_others(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "pc.conf"
            src.write_text(FULL)
            old = os.umask(0)
            try:
                with mock.patch("os.fchmod", side_effect=OSError("chmod failed")), \
                        mock.patch("os.chmod", side_effect=OSError("chmod failed")):
                    with self.assertRaises(OSError):
                        firstrun.import_wireguard(src, home=Path(folder))
            finally:
                os.umask(old)
            target = Path(folder) / "hydroxy-pc.conf"
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertNotIn("AAAA", target.read_text())

    @unittest.skipUnless(os.name == "posix", "file modes are POSIX")
    def test_a_copy_that_already_exists_and_is_readable_is_tightened(self):
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / "pc.conf"
            src.write_text(FULL)
            target = Path(folder) / "hydroxy-pc.conf"
            target.write_text("old")
            target.chmod(0o644)
            self.assertEqual(firstrun.import_wireguard(src, home=Path(folder)), target)
            self.assertEqual((stat.S_IMODE(target.stat().st_mode), target.read_text()), (0o600, FULL))


class DetectAndSetupTests(unittest.TestCase):
    def test_each_hop_says_what_is_in_place(self):
        def closed(*_a, **_k):
            raise OSError("no")
        with tempfile.TemporaryDirectory() as folder:
            rows = firstrun.detect("192.168.1.10", "off", home=Path(folder), connect=closed)
            self.assertEqual([r[1] for r in rows], ["missing", "unknown", "unknown"])
            (Path(folder) / "hydroxy-pc.conf").write_text("x")
            rows = firstrun.detect("192.168.1.10", "on", home=Path(folder), connect=lambda *a, **k: open(os.devnull))
            self.assertEqual([r[1] for r in rows], ["ok", "ok", "ok"])
        self.assertEqual(firstrun.detect("", "off")[0][1], "missing")

    def test_the_setup_plan_runs_the_script_over_ssh_and_fetches_the_file(self):
        plan = firstrun.setup_plan("admin@192.168.1.10", "echo hi", home=Path("H"))
        argv = [step["argv"] for step in plan["steps"]]
        self.assertEqual(argv[0][:3], ["ssh", "-t", "admin@192.168.1.10"])
        self.assertIn("sudo bash", argv[0][3])
        self.assertEqual(argv[1], ["scp", "admin@192.168.1.10:hydroxy-pc.conf", str(Path("H") / "hydroxy-pc.conf")])
        with self.assertRaises(ValueError):
            firstrun.setup_plan("admin@host; rm -rf /", "echo")

    def test_the_gateway_script_travels_with_the_app(self):
        self.assertIn("WireGuard", firstrun.gateway_script() or "")


if __name__ == "__main__":
    unittest.main()
