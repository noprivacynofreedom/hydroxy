import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from hydroxy import chainmode

BASH = shutil.which("bash") if os.name != "nt" else None
NFT = shutil.which("nft")
PROBE = "table inet hydroxy_probe {\n chain probe {\n }\n}\n"
KEY = "A" * 43 + "="


def nft_checks_rules():
    if not NFT:
        return False
    try:
        done = subprocess.run([NFT, "-c", "-f", "-"], input=PROBE, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


class PlanTests(unittest.TestCase):
    def test_nested_sets_relay_before_homerelay_and_separate_sets_homerelay_first(self):
        nested = [s["title"] for s in chainmode.plan("nested", "homerelay@192.168.1.10", "ubuntu@203.0.113.5", None)["steps"]]
        self.assertLess(next(i for i, t in enumerate(nested) if t.startswith("Relay")),
                        next(i for i, t in enumerate(nested) if t.startswith("Gateway: start")))
        separate = [s["title"] for s in chainmode.plan("separate", "homerelay@192.168.1.10", "ubuntu@203.0.113.5", None)["steps"]]
        self.assertTrue(separate[0].startswith("Gateway"))
        self.assertTrue(separate[1].startswith("Relay"))
        self.assertEqual(separate[-1], "Leak test from this PC")

    def test_refuses_bad_logins_modes_and_arguments(self):
        for homerelay, relay in (("USER@1.2.3.4", "a@b"), ("a@b; reboot", "a@b"), ("a@b", "-oProxyCommand=x@h")):
            with self.assertRaises(ValueError):
                chainmode.plan("nested", homerelay, relay, None)
        with self.assertRaises(ValueError):
            chainmode.plan("other", "a@b", "c@d", None)
        with self.assertRaises(ValueError):
            chainmode.remote(chainmode.HOME_SCRIPT, "nested; reboot")

    def test_route_exit_label_follows_the_mode(self):
        class Cfg:
            data_dir = tempfile.mkdtemp()
        self.assertEqual(chainmode.exit_label(Cfg), "ROUTE EXIT : not set: your last hop is the exit")
        chainmode.save_settings(Cfg, {"mode": "separate"})
        self.assertEqual(chainmode.exit_label(Cfg), "ROUTE EXIT : VPN exit via the relay")
        chainmode.save_settings(Cfg, {"mode": "nested"})
        self.assertEqual(chainmode.exit_label(Cfg), "ROUTE EXIT : VPN exit via the gateway (nested)")
        shutil.rmtree(Cfg.data_dir)

    def test_separate_warns_that_exitrelay_sees_sites_and_nested_does_not(self):
        sep = " ".join(t for t, level in chainmode.chain_text("separate") if level == "warn")
        nest = dict((t.split(":")[0], level) for t, level in chainmode.chain_text("nested"))
        self.assertIn("Relay: SEES YOUR SITES", sep)
        self.assertEqual(nest["Relay"], "ok")
        self.assertTrue(any("kill switch" in t for t, _ in chainmode.chain_text("nested")))

    def test_relay_ip_is_kept_for_the_leak_test(self):
        self.assertEqual(chainmode.plan("separate", "a@b", "ubuntu@203.0.113.5", None)["relay_ip"], "203.0.113.5")


class NotesFirstLine(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def parse_request(self):
        self.server.asked.append(self.raw_requestline)
        return super().parse_request()


class RunnerProxyTests(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), NotesFirstLine)
        self.server.asked = self.asked
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_the_exit_check_never_goes_through_a_proxy(self):
        proxy = f"http://127.0.0.1:{self.server.server_address[1]}"
        step = {"title": "Leak test from this PC", "argv": [], "pc_check": True}
        with tempfile.TemporaryDirectory() as folder:
            plan = Path(folder) / "plan.json"
            plan.write_text(json.dumps({"steps": [step]}), encoding="utf-8")
            said = self.run_runner(plan, proxy)
        self.assertIn("could not reach am.i.mullvad.net", said)
        self.assertEqual(len(self.asked), 1, self.asked)
        self.assertFalse(self.asked[0].startswith(b"CONNECT"), self.asked)

    def run_runner(self, plan, proxy):
        real = socket.getaddrinfo
        every_name_is_this_server = lambda host, port, *a, **k: real("127.0.0.1", self.server.server_address[1], *a, **k)
        said = io.StringIO()
        with mock.patch.object(sys, "argv", ["runner", str(plan)]), mock.patch("builtins.input", return_value=""), \
                mock.patch("subprocess.run", return_value=mock.Mock(stdout="")), \
                mock.patch.object(socket, "getaddrinfo", every_name_is_this_server), \
                mock.patch.dict(os.environ, {"https_proxy": proxy, "HTTPS_PROXY": proxy, "no_proxy": "", "NO_PROXY": ""}), \
                contextlib.redirect_stdout(said):
            exec(compile(chainmode.RUNNER, "runner", "exec"), {"__name__": "__main__"})
        return said.getvalue()


@unittest.skipIf(sys.platform == "win32", "opens a Linux terminal")
class ConsoleTests(unittest.TestCase):
    KNOWN = ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm")

    def opened(self, installed):
        started = []
        which = mock.patch("shutil.which", side_effect=lambda name: f"/opt/{name}" if name in installed else None)
        popen = mock.patch("subprocess.Popen", side_effect=lambda args, **options: started.append(args))
        with which, popen:
            chainmode.run_in_console({"steps": []})
        self.addCleanup(Path(started[0][-1]).unlink, missing_ok=True)
        return started[0]

    def test_qterminal_and_alacritty_get_the_runner_after_e_and_kitty_without_a_flag(self):
        for terminal, flag in (("qterminal", "-e"), ("alacritty", "-e"), ("kitty", "")):
            with self.subTest(terminal=terminal):
                argv = self.opened({terminal})
                self.assertEqual(argv, [f"/opt/{terminal}", *([flag] if flag else []), sys.executable, "-I", "-c",
                                      chainmode.RUNNER, mock.ANY])
                self.assertEqual(json.loads(Path(argv[-1]).read_text(encoding="utf-8")), {"steps": []})

    def test_the_new_terminals_are_tried_only_after_the_known_ones(self):
        for terminal in self.KNOWN:
            with self.subTest(terminal=terminal):
                self.assertEqual(self.opened({"qterminal", "alacritty", "kitty", terminal})[0], f"/opt/{terminal}")


@unittest.skipUnless(BASH and nft_checks_rules(), "needs bash and a working nft")
class ScriptTests(unittest.TestCase):
    """Run both scripts against a fake root; system commands are stubs, nft -c is the real rule check."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.root = self.tmp / "root"
        bin_ = self.tmp / "bin"
        for d in ("etc/wireguard", "etc/systemd/system", "etc/shadowsocks"):
            (self.root / d).mkdir(parents=True)
        bin_.mkdir()
        (bin_ / "nft").write_text(f'#!/bin/bash\nif [ "$1" = -c ]; then exec {NFT} "$@"; fi\nexit 0\n')
        for name, out in (("systemctl", "active"), ("ip", ""), ("sysctl", ""), ("chown", ""), ("id", "999")):
            (bin_ / name).write_text(f"#!/bin/bash\necho {out}\nexit 0\n")
        for f in bin_.iterdir():
            f.chmod(0o755)
        self.env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "HYDROXY_ROOT": str(self.root)}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(self, script, *args):
        path = self.tmp / "s.sh"
        path.write_text(script)
        return subprocess.run([BASH, str(path), *args], env=self.env, capture_output=True, text=True, timeout=30)

    def test_homerelay_install_nested_and_back(self):
        rules = self.root / "etc/wireguard/doxy-nft.rules"
        rules.write_text("table inet doxy_wg {\n chain input {\n  udp dport 51820 ip saddr != 192.168.1.0/24 drop\n }\n}\n")
        original = rules.read_text()
        conf = self.tmp / "mv.conf"
        conf.write_text(f"[Interface]\nPrivateKey = {KEY}\nAddress = 10.66.1.2/32,fc00::1/128\n[Peer]\n"
                        f"PublicKey = {KEY}\nEndpoint = 203.0.113.9:51820\n")
        r = self.run_script(chainmode.HOME_SCRIPT, "install", str(conf))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(conf.exists())
        self.assertEqual((self.root / "etc/doxy-mv-endpoint").read_text().strip(), "203.0.113.9 51820")
        mv = (self.root / "etc/wireguard/mv0.conf").read_text()
        self.assertIn("Table = off", mv)
        self.assertIn("FwMark = 0x6e", mv)
        self.assertNotIn("fc00", mv)
        r = self.run_script(chainmode.HOME_SCRIPT, "nested")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        nested = rules.read_text()
        self.assertIn('iifname "wg0" oifname != "mv0" drop', nested)
        self.assertIn("dnat ip to 10.64.0.1", nested)
        self.assertIn("192.168.1.0/24", nested)
        r = self.run_script(chainmode.HOME_SCRIPT, "nested")     # again: the saved separate rules must survive
        r = self.run_script(chainmode.HOME_SCRIPT, "separate")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(rules.read_text(), original)

    def test_relay_nested_and_back(self):
        ss = self.root / "etc/shadowsocks/config.json"
        ss.write_text(json.dumps({"server": "0.0.0.0", "outbound_bind_addr": "10.66.0.5", "dns": "10.64.0.1"}))
        original = ss.read_text()
        (self.root / "etc/systemd/system/doxy-mv-fw.service").write_text("[Service]\nExecStart=/usr/sbin/nft -f /etc/doxy-mv.nft\n")
        r = self.run_script(chainmode.EXITRELAY_SCRIPT, "nested", "203.0.113.9", "51820")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("outbound_bind_addr", ss.read_text())
        self.assertIn("ip daddr 203.0.113.9 udp dport 51820 accept", (self.root / "etc/doxy-mv-nested.nft").read_text())
        self.run_script(chainmode.EXITRELAY_SCRIPT, "nested", "203.0.113.9", "51821")
        r = self.run_script(chainmode.EXITRELAY_SCRIPT, "separate")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(ss.read_text(), original)
        self.assertFalse((self.root / "etc/systemd/system/doxy-mv-fw.service.d/nested.conf").exists())

    def test_relay_refuses_bad_endpoint(self):
        r = self.run_script(chainmode.EXITRELAY_SCRIPT, "nested", "1.2.3.4;reboot", "1")
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
