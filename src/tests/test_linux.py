"""The Linux parsers and the no-gateway setup a new user starts with. Pure: runs on any system."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from hydroxy import linux, routing
from hydroxy.config import Config
from hydroxy.services import local_checks
from tests.test_checks import healthy_facts


class ParserTests(unittest.TestCase):
    def test_listeners(self):
        found = linux.parse_listeners(
            'tcp LISTEN 0 4096 127.0.0.1:7897 0.0.0.0:* users:(("mihomo",pid=12,fd=3))\n'
            "udp UNCONN 0 0 127.0.0.53%lo:53 0.0.0.0:*\n"
            "tcp LISTEN 0 128 [::]:22 [::]:*\n"
            "tcp LISTEN 0 128 *:8080 *:*\n"
            "nonsense\n")
        self.assertEqual([(l.proto, l.address, l.port, l.pid, l.process) for l in found],
                         [("TCP", "127.0.0.1", 7897, 12, "mihomo"), ("UDP", "127.0.0.53", 53, 0, "unknown"),
                          ("TCP", "::", 22, 0, "unknown"), ("TCP", "0.0.0.0", 8080, 0, "unknown")])

    def test_established(self):
        conns, names = linux.parse_established(
            '0 0 192.168.1.50:50001 127.0.0.1:7897 users:(("firefox",pid=100,fd=9))\n'
            "0 0 192.168.1.50:50002 203.0.113.5:443\n")
        self.assertEqual([(c.pid, c.remote_addr, c.remote_port) for c in conns],
                         [(100, "127.0.0.1", 7897), (0, "203.0.113.5", 443)])
        self.assertEqual(names, {100: "firefox"})

    def test_dns(self):
        self.assertEqual(linux.parse_dns("Global:\nLink 2 (eth0): 192.168.1.1 192.168.1.1 fe80::1%eth0\n"),
                         ["192.168.1.1", "fe80::1"])
        self.assertEqual(linux.parse_dns("# nameserver 9.9.9.9\nsearch lan\nnameserver 192.0.2.53\n"), ["192.0.2.53"])

    def test_command_lines_matches_any_python3(self):
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root, True)
        (root / "41").mkdir()
        (root / "41" / "cmdline").write_bytes(b"/usr/bin/python3.12\0/opt/doxy/Hydroxy.pyzw\0")
        (root / "self").mkdir()
        self.assertEqual(linux.command_lines({"python3"}, root),
                         [{"pid": 41, "name": "python3", "cmd": "/usr/bin/python3.12 /opt/doxy/Hydroxy.pyzw"}])

    def test_service_state(self):
        answer = lambda text: lambda args: text
        self.assertEqual(linux.service_state("x", answer("LoadState=loaded\nActiveState=active\n")), "RUNNING")
        self.assertEqual(linux.service_state("x", answer("LoadState=loaded\nActiveState=inactive\n")), "STOPPED")
        self.assertIsNone(linux.service_state("x", answer("LoadState=not-found\n")))
        self.assertIsNone(linux.service_state("Two Words", answer("")))


class ProxyTests(unittest.TestCase):
    def test_set_proxy_points_at_this_computer_then_turns_manual_on(self):
        calls = []
        linux.set_proxy(7897, runner=lambda args, **kw: calls.append(args) or SimpleNamespace(returncode=0),
                        desktop="GNOME")
        self.assertIn(["gsettings", "set", "org.gnome.system.proxy.socks", "port", "7897"], calls)
        self.assertEqual(calls[-1], ["gsettings", "set", "org.gnome.system.proxy", "mode", "manual"])

    def test_a_desktop_without_the_setting_is_told(self):
        with self.assertRaisesRegex(RuntimeError, "by hand"):
            linux.clear_proxy(runner=lambda args, **kw: SimpleNamespace(returncode=1))

    def test_read_proxy(self):
        values = {"mode": "'manual'\n", "host": "'127.0.0.1'\n", "port": "7897\n"}
        self.assertEqual(linux.read_proxy(lambda args: values[args[-1]], desktop="GNOME"), (True, "127.0.0.1:7897"))
        self.assertEqual(linux.read_proxy(lambda args: "", desktop="GNOME"), (False, ""))


class DesktopProxyTests(unittest.TestCase):
    FOLLOWING = ("GNOME", "ubuntu:GNOME", "pop:GNOME", "Zorin:GNOME", "ubuntu:GNOME-Flashback:Flashback",
                 "X-Cinnamon", "Budgie:GNOME", "ubuntu:Unity", "Pantheon", "MATE")

    def test_desktops_on_the_gnome_setting_are_followed(self):
        for desktop in self.FOLLOWING:
            with self.subTest(desktop=desktop):
                self.assertTrue(linux.follows_gnome_proxy(desktop))

    def test_desktops_with_their_own_settings_are_not(self):
        for desktop in ("KDE", "XFCE", "LXQt", "Hyprland", "sway"):
            with self.subTest(desktop=desktop):
                self.assertFalse(linux.follows_gnome_proxy(desktop))

    def test_an_unknown_desktop_keeps_the_gnome_setting(self):
        self.assertTrue(linux.follows_gnome_proxy(None))
        self.assertTrue(linux.follows_gnome_proxy(""))

    def test_the_desktop_of_the_session_decides(self):
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "LXQt"}):
            self.assertEqual(linux.read_proxy(lambda args: self.fail("gsettings was asked")), (False, ""))

    def test_the_proxy_is_not_set_where_it_would_be_ignored(self):
        calls = []
        with self.assertRaisesRegex(RuntimeError, "does not follow"):
            linux.set_proxy(7897, runner=lambda args, **kw: calls.append(args) or SimpleNamespace(returncode=0),
                            desktop="LXQt")
        self.assertEqual(calls, [])

    def test_the_proxy_is_not_reported_where_it_would_be_ignored(self):
        values = {"mode": "'manual'\n", "host": "'127.0.0.1'\n", "port": "7897\n"}
        self.assertEqual(linux.read_proxy(lambda args: values[args[-1]], desktop="LXQt"), (False, ""))


class MenuEntryTests(unittest.TestCase):
    def test_paths_with_spaces_are_quoted(self):
        text = linux.desktop_entry("/usr/bin/python3", "/home/me/My Apps/Hydroxy.pyzw", "/home/me/My Apps", "")
        self.assertIn('Exec="/usr/bin/python3" "/home/me/My Apps/Hydroxy.pyzw"\n', text)
        self.assertNotIn("Icon=", text)


class NewUserTests(unittest.TestCase):
    """What a first start looks like: nothing about anyone's home network, and no gateway."""

    def test_defaults_have_no_homerelay_or_tunnel(self):
        cfg = Config().validate()
        self.assertEqual((cfg.has_gateway, cfg.tunnel_task, cfg.tunnel_watchdog_task, cfg.tunnel_scripts, cfg.allowed_dns),
                         (False, "", "", [], []))

    def test_first_setup_is_direct_only(self):
        setup = routing.first_setup(Config().validate())
        self.assertEqual((setup["servers"], setup["active"]), ([], "DIRECT"))

    def test_no_homerelay_checks_are_shown(self):
        cfg = Config(data_dir=tempfile.gettempdir()).validate()
        ids = [r.id for r in local_checks(cfg, healthy_facts(cfg))]
        self.assertNotIn("warp_route", ids)
        self.assertNotIn("ssh_tunnel", ids)

    def test_clash_verge_service_is_never_checked(self):
        cfg = Config(data_dir=tempfile.gettempdir()).validate()
        self.assertNotIn("clash_service", [r.id for r in local_checks(cfg, healthy_facts(cfg))])


if __name__ == "__main__":
    unittest.main()
