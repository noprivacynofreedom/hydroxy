"""Tests for the built-in core: config rewrite and test, port conflict, PID-only stop, admin refusal, redaction."""
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from hydroxy.checks import CheckResult  # noqa: F401  (import check keeps module graph honest)
from hydroxy.config import Config
from hydroxy.core import (
    CoreManager, extract_prepend_rules, port_free, prepare_config, redact, SCRUBBED, validate_config,
)

ROOT = Path(__file__).resolve().parent.parent
PROFILE = """proxy-groups:
  - name: PROXY
    type: select
proxies:
  - name: node
    type: ss
    server: 203.0.113.9
    password: hunter2
external-controller: 0.0.0.0:9090
secret: topsecret
mixed-port: 1234
tun:
  enable: true
  stack: system
rules:
  - MATCH,PROXY
"""


class FakeFacts:
    def __init__(self, listeners=(), tcp=False):
        self._l = list(listeners)
        self._tcp = tcp

    def tcp_open(self, host, port):
        return self._tcp

    def listeners(self):
        return self._l


def unused_port() -> int:
    """A free port, so these tests pass while a real core is using 7897."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ConfigRewriteTests(unittest.TestCase):
    def test_local_settings_replaced_and_tun_off(self):
        out = prepare_config(PROFILE)
        self.assertNotIn("external-controller", out)
        self.assertNotIn("topsecret", out)
        self.assertNotIn("mixed-port: 1234", out)
        self.assertIn("mixed-port: 7897", out)
        self.assertIn('bind-address: "127.0.0.1"', out)
        self.assertIn("allow-lan: false", out)
        self.assertIn("  enable: false", out)
        self.assertNotIn("stack: system", out)

    def test_no_other_controller_or_listener_from_the_profile_survives(self):
        # the core's pipe controller takes no password and by default lets any local user in
        risky = ("external-controller-pipe: '\\\\.\\pipe\\x'\n"
                 "external-controller-unix: x.sock\n"
                 "external-controller-tls: 0.0.0.0:9443\n"
                 "'external-controller-pipe': quoted\n"
                 '"external-doh-server": /dns-query\n'
                 "listeners:\n- name: open-door\n  type: socks\n  port: 1999\n"
                 "tunnels:\n  - tcp,0.0.0.0:6553,example.com:80,PROXY\n"
                 "ss-config: ss://open-door\n"
                 "vmess-config: vmess://open-door\n"
                 "tuic-server:\n  enable: true\n  listen: 0.0.0.0:10443\n")
        out = prepare_config(risky + PROFILE)
        for word in ("external-controller", "external-doh", "open-door", "tunnels", "6553", "tuic-server", "10443"):
            self.assertNotIn(word, out)
        self.assertIn("MATCH,PROXY", out)

    def test_merge_key_is_refused(self):
        for lines in ("<<: *shared\n", "dns:\n  <<: *shared\n", '  "<<": *shared\n'):
            with self.assertRaisesRegex(ValueError, "merge"):
                prepare_config(lines + PROFILE)

    def test_listen_setting_is_refused(self):
        for lines in ("dns:\n  enable: true\n  listen: 0.0.0.0:1053\n", "listen: 0.0.0.0:53\n",
                      'dns:\n  "listen": 0.0.0.0:1053\n', "dns: {enable: true, listen: 0.0.0.0:1053}\n",
                      'dns: {"enable": true, "listen": "0.0.0.0:1053"}\n'):
            with self.assertRaisesRegex(ValueError, "listen"):
                prepare_config(lines + PROFILE)

    def test_dns_without_listen_is_accepted(self):
        out = prepare_config("dns:\n  enable: true\n  nameserver:\n    - 1.1.1.1\n" + PROFILE)
        self.assertIn("nameserver:", out)
        self.assertIn("MATCH,PROXY", out)

    def test_proxies_and_rules_kept(self):
        out = prepare_config(PROFILE)
        self.assertIn("proxy-groups:", out)
        self.assertIn("server: 203.0.113.9", out)
        self.assertIn("MATCH,PROXY", out)

    def test_validate_passes_on_zero_exit(self):
        class R:
            returncode, stdout, stderr = 0, "configuration file test is successful", ""
        ok, detail = validate_config(Path("c.exe"), Path("d"), Path("f.yaml"), run=lambda *a, **k: R())
        self.assertTrue(ok)

    def test_validate_fails_and_redacts_output(self):
        class R:
            returncode, stdout, stderr = 1, "", "error: password: hunter2 in node"
        ok, detail = validate_config(Path("c.exe"), Path("d"), Path("f.yaml"), run=lambda *a, **k: R())
        self.assertFalse(ok)
        self.assertNotIn("hunter2", detail)


class RouteAndRuleTests(unittest.TestCase):
    GROUPS = """proxy-groups:
  - name: ROUTE
    type: select
    proxies:
      - DIRECT
      - HOME-DIRECT
      - HOME-WARP

rules:
  - MATCH,ROUTE
"""
    MERGE = """prepend-rules:
  # Steam
  - PROCESS-NAME,steam.exe,DIRECT
  - IP-CIDR,192.168.1.0/24,DIRECT,no-resolve

tun:
  dns-hijack:
    - any:53
"""

    def test_chosen_route_becomes_first(self):
        out = prepare_config(self.GROUPS, "HOME-WARP")
        self.assertIn("    proxies:\n      - HOME-WARP\n      - DIRECT\n      - HOME-DIRECT\n", out)

    def test_unknown_route_is_refused(self):
        with self.assertRaises(ValueError):
            prepare_config(self.GROUPS, "NOPE")

    def test_only_prepend_rules_are_read(self):
        self.assertEqual(extract_prepend_rules(self.MERGE),
                         ["PROCESS-NAME,steam.exe,DIRECT", "IP-CIDR,192.168.1.0/24,DIRECT,no-resolve"])

    def test_direct_rules_go_before_match(self):
        out = prepare_config(self.GROUPS, "", extract_prepend_rules(self.MERGE))
        self.assertLess(out.index("steam.exe,DIRECT"), out.index("MATCH,ROUTE"))
        self.assertNotIn("any:53", out)


class RedactionTests(unittest.TestCase):
    def test_secret_values_hidden(self):
        self.assertNotIn("hunter2", redact('password: "hunter2"'))
        self.assertNotIn("abc-123", redact("uuid: abc-123"))
        self.assertIn("[redacted]", redact("secret: topsecret"))

    def test_url_query_hidden(self):
        out = redact("fetching https://example.com/sub?token=ABCDEF&x=1")
        self.assertNotIn("ABCDEF", out)
        self.assertIn("https://example.com/sub?[redacted]", out)

    def test_normal_lines_untouched(self):
        self.assertEqual(redact("listening on 127.0.0.1:7897"), "listening on 127.0.0.1:7897")

    def test_auth_str_values_hidden(self):
        for line in ("auth_str = abc-123", "auth_str: abc-123", 'auth-str = "abc-123"', "AUTH_STR=abc-123"):
            self.assertNotIn("abc-123", redact(line), line)
        self.assertEqual(redact("auth_str = abc-123"), "auth_str = [redacted]")

    def test_proxy_links_hidden(self):
        for scheme in ("vmess", "vless", "trojan", "ss"):
            link = f"{scheme}://secret@host:443?token=abc"
            self.assertEqual(redact(f"added {link} and more"), "added [redacted] and more")
            self.assertEqual(redact(link), "[redacted]")
        self.assertEqual(redact("node ss://YWVzLTEyOC1nY206cGFzc3dvcmQ"), "node [redacted]")
        self.assertEqual(redact("not a link: class://keep and address://keep"), "not a link: class://keep and address://keep")


class PortTests(unittest.TestCase):
    def test_port_in_use_is_detected(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        port = s.getsockname()[1]
        try:
            self.assertFalse(port_free(port))
        finally:
            s.close()
        self.assertTrue(port_free(port))


class StopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cfg = Config(gateway_host="192.168.1.10", data_dir=self.tmp)
        self.others = []

    def tearDown(self):
        for p in self.others:
            p.kill()
            p.wait(timeout=5)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def sleeper(self):
        return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])

    def test_stop_ends_only_droxy_process(self):
        mgr = CoreManager(self.cfg, FakeFacts())
        mine = self.sleeper()
        unrelated = self.sleeper()
        self.others.extend([mine, unrelated])
        mgr.proc = mine
        mgr.want_running = True
        msg = mgr.stop()
        self.assertIn(str(mine.pid), msg)
        self.assertIsNotNone(mine.poll())          # our process ended
        self.assertIsNone(unrelated.poll())        # someone else's process untouched
        self.assertFalse(mgr.want_running)

    def test_stop_when_nothing_running(self):
        mgr = CoreManager(self.cfg, FakeFacts())
        self.assertEqual(mgr.stop(), "Core is not running.")

    def key_file(self, mgr):
        written = mgr.work_dir / "config.yaml"
        written.parent.mkdir(parents=True)
        written.write_text('{"secret": "controller-key", "private-key": "vpn-key"}\n', encoding="utf-8")
        mgr.secret_file = written
        return written

    def test_stop_wipes_the_key_file_when_the_core_already_exited(self):
        mgr = CoreManager(self.cfg, FakeFacts())
        gone = subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"])
        gone.wait(timeout=10)
        written = self.key_file(mgr)
        mgr.proc = gone
        self.assertEqual(mgr.stop(), "Core is not running.")
        self.assertEqual(written.read_text(encoding="utf-8"), SCRUBBED)
        self.assertIsNone(mgr.secret_file)

    def test_stop_wipes_the_key_file_when_no_core_is_left(self):
        mgr = CoreManager(self.cfg, FakeFacts())
        written = self.key_file(mgr)
        self.assertEqual(mgr.stop(), "Core is not running.")
        self.assertEqual(written.read_text(encoding="utf-8"), SCRUBBED)
        self.assertIsNone(mgr.secret_file)


class StartGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.core = self.tmp / "verge-mihomo.exe"
        self.core.write_bytes(b"MZ")
        self.profile = self.tmp / "profile.yaml"
        self.profile.write_text(PROFILE, encoding="utf-8")
        self.cfg = Config(gateway_host="192.168.1.10", data_dir=str(self.tmp / "data"), core_path=str(self.core),
                          profile_path=str(self.profile), clash_mixed_port=unused_port())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def spawn_spy(self):
        calls = []
        def popen(*a, **k):
            calls.append(a)
            raise AssertionError("core must not start in this test")
        return popen, calls

    def test_refuses_when_admin(self):
        popen, calls = self.spy = self.spawn_spy()
        mgr = CoreManager(self.cfg, FakeFacts(), popen=popen, admin_check=lambda: True)
        self.assertIn("administrator", mgr.start())
        self.assertEqual(calls, [])

    def test_missing_profile_is_explained(self):
        cfg = Config(gateway_host="192.168.1.10", data_dir=self.cfg.data_dir, core_path=str(self.core), profile_path="",
                     clash_mixed_port=self.cfg.clash_mixed_port)
        mgr = CoreManager(cfg, FakeFacts(), admin_check=lambda: False)
        self.assertIn("profile_path", mgr.start())

    def test_port_conflict_blocks_start_and_names_owner(self):
        from hydroxy.audit import Listener
        popen, calls = self.spawn_spy()
        listener = Listener("TCP", "127.0.0.1", self.cfg.clash_mixed_port, 42, "verge-mihomo.exe")
        mgr = CoreManager(self.cfg, FakeFacts(listeners=[listener]), popen=popen, admin_check=lambda: False)
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.bind(("127.0.0.1", self.cfg.clash_mixed_port))
        s.listen(1)
        try:
            msg = mgr.start()
        finally:
            s.close()
        self.assertIn("already in use by verge-mihomo.exe", msg)
        self.assertEqual(calls, [])

    def log_text(self):
        return (Path(self.cfg.data_dir) / "core.log").read_text(encoding="utf-8")

    def test_refusal_is_saved_to_log(self):
        mgr = CoreManager(self.cfg, FakeFacts(), admin_check=lambda: True)
        mgr.start()
        self.assertIn("administrator", self.log_text())
        self.assertIn("administrator", "\n".join(mgr.log_lines()))

    def test_unexpected_error_is_shown_saved_and_redacted(self):
        def broken(*a, **k):
            raise PermissionError("blocked password: hunter2")
        mgr = CoreManager(self.cfg, FakeFacts(), run=broken, admin_check=lambda: False)
        msg = mgr.start()
        self.assertIn("Core not started. PermissionError", msg)
        self.assertIn("PermissionError", self.log_text())
        self.assertNotIn("hunter2", msg + self.log_text())
        self.assertFalse(mgr.running)

    def test_config_test_failure_blocks_start(self):
        class R:
            returncode, stdout, stderr = 1, "", "bad rule"
        popen, calls = self.spawn_spy()
        mgr = CoreManager(self.cfg, FakeFacts(), popen=popen, run=lambda *a, **k: R(),
                          admin_check=lambda: False)
        self.assertIn("Config test failed", mgr.start())
        self.assertEqual(calls, [])

    def written_config(self):
        return (Path(self.cfg.data_dir) / "core" / "config.yaml").read_text(encoding="utf-8")

    def test_config_file_holds_no_keys_when_the_config_test_fails(self):
        class R:
            returncode, stdout, stderr = 1, "", "bad rule"
        popen, calls = self.spawn_spy()
        mgr = CoreManager(self.cfg, FakeFacts(), popen=popen, run=lambda *a, **k: R(),
                          admin_check=lambda: False)
        self.assertIn("Config test failed", mgr.start())
        self.assertEqual(calls, [])
        self.assertEqual(self.written_config(), SCRUBBED)

    def test_a_profile_with_credentials_has_its_key_file_wiped_once_the_core_listens(self):
        class R:
            returncode, stdout, stderr = 0, "ok", ""
        for key in ("password", "uuid", "private-key"):
            with self.subTest(key=key):
                self.profile.write_text(f"proxies:\n  - name: node\n    type: ss\n    {key}: abc-123\n"
                                        "rules:\n  - MATCH,DIRECT\n", encoding="utf-8")
                proc = mock.Mock(pid=5, stdout=iter(()), poll=lambda: None,
                                 spec=["pid", "stdout", "poll", "terminate", "wait"])
                mgr = CoreManager(self.cfg, FakeFacts(), popen=lambda *a, **k: proc, run=lambda *a, **k: R(),
                                  admin_check=lambda: False)
                self.assertIn("Core started", mgr.start())
                self.assertIn("abc-123", self.written_config())
                with mock.patch.object(mgr, "health_ok", return_value=True):
                    mgr.supervise()
                self.assertEqual(self.written_config(), SCRUBBED)

    def test_a_profile_without_credentials_keeps_its_config_on_disk(self):
        class R:
            returncode, stdout, stderr = 0, "ok", ""
        proc = mock.Mock(pid=5, stdout=iter(()), poll=lambda: None, spec=["pid", "stdout", "poll", "terminate", "wait"])
        mgr = CoreManager(self.cfg, FakeFacts(), popen=lambda *a, **k: proc, run=lambda *a, **k: R(),
                          admin_check=lambda: False)
        self.profile.write_text("rules:\n  - MATCH,DIRECT\n", encoding="utf-8")
        self.assertIn("Core started", mgr.start())
        with mock.patch.object(mgr, "health_ok", return_value=True):
            mgr.supervise()
        self.assertIn("MATCH,DIRECT", self.written_config())

    def test_a_profile_with_a_merge_key_is_explained(self):
        self.profile.write_text("<<: *shared\nrules:\n  - MATCH,DIRECT\n", encoding="utf-8")
        mgr = CoreManager(self.cfg, FakeFacts(), admin_check=lambda: False)
        self.assertIn("Core not started. The profile uses a YAML merge key", mgr.start())

    def test_prepare_tests_the_config_and_launch_starts_what_was_tested(self):
        class R:
            returncode, stdout, stderr = 0, "ok", ""
        started = []

        def popen(argv, **options):
            started.append(argv)
            return mock.Mock(pid=5, stdout=iter(()), poll=lambda: None,
                             spec=["pid", "stdout", "poll", "terminate", "wait"])
        mgr = CoreManager(self.cfg, FakeFacts(), popen=popen, run=lambda *a, **k: R(), admin_check=lambda: False)
        prepared = mgr.prepare()
        self.assertEqual(started, [])
        self.assertEqual(prepared, (Path(self.cfg.core_path), mgr.work_dir / "config.yaml", prepared.link))
        self.assertIn("Core started", mgr.launch(prepared))
        self.assertEqual(started, [[str(prepared.core), "-d", str(mgr.work_dir), "-f", str(prepared.config)]])

    def test_launch_without_a_tested_config_says_why_and_starts_nothing(self):
        class R:
            returncode, stdout, stderr = 1, "", "bad rule"
        popen, calls = self.spawn_spy()
        mgr = CoreManager(self.cfg, FakeFacts(), popen=popen, run=lambda *a, **k: R(), admin_check=lambda: False)
        self.assertIsNone(mgr.prepare())
        self.assertIn("Config test failed", mgr.launch(None))
        self.assertEqual(calls, [])
        self.assertEqual(self.log_text().count("Config test failed"), 1)

    def test_a_start_stopped_before_the_config_is_tested_leaves_no_keys(self):
        class R:
            returncode, stdout, stderr = 0, "ok", ""
        popen, calls = self.spawn_spy()
        mgr = CoreManager(self.cfg, FakeFacts(), popen=popen, run=lambda *a, **k: R(), admin_check=lambda: False)
        mgr.request_start()
        mgr.stop()
        self.assertIsNone(mgr.prepare())
        self.assertEqual((mgr.work_dir / "config.yaml").read_text(encoding="utf-8"), SCRUBBED)
        self.assertFalse(mgr.want_running)
        self.assertEqual(calls, [])

    def test_a_stop_during_the_config_test_cancels_the_start(self):
        entered, release, box = threading.Event(), threading.Event(), {}

        class R:
            returncode, stdout, stderr = 0, "ok", ""

        def run(*args, **options):
            entered.set()
            release.wait(10)
            return R()

        popen, calls = self.spawn_spy()
        mgr = CoreManager(self.cfg, FakeFacts(), popen=popen, run=run, admin_check=lambda: False)
        mgr.request_start()
        worker = threading.Thread(target=lambda: box.update(prepared=mgr.prepare()), daemon=True)
        worker.start()
        self.assertTrue(entered.wait(5))
        mgr.stop()
        release.set()
        worker.join(10)
        self.assertIsNone(box["prepared"])
        self.assertEqual((mgr.work_dir / "config.yaml").read_text(encoding="utf-8"), SCRUBBED)
        self.assertEqual(calls, [])

    def test_supervise_hands_the_restart_over_or_does_it_itself(self):
        class R:
            returncode, stdout, stderr = 0, "ok", ""
        handed = []
        mgr = CoreManager(self.cfg, FakeFacts(), popen=lambda *a, **k: None, run=lambda *a, **k: R(),
                          admin_check=lambda: False)
        mgr.want_running, mgr.next_retry = True, 0.0
        mgr.proc = mock.Mock(poll=lambda: 1, spec=["pid", "poll"])
        self.assertIsNone(mgr.supervise(now=1.0, restart=lambda: handed.append(1)))
        self.assertEqual((handed, mgr.proc, mgr.want_running), ([1], None, True))
        refused = mock.Mock(side_effect=OSError("no launch in tests"))
        mgr.popen = refused
        mgr.proc = mock.Mock(poll=lambda: 1, spec=["pid", "poll"])
        mgr.next_retry = 0.0
        self.assertIn("Core not started. OSError: no launch in tests", mgr.supervise(now=1.0))
        refused.assert_called_once()
        self.assertFalse(mgr.want_running)


class ForceStopTests(unittest.TestCase):
    def test_force_stop_kills_the_process_and_falls_back_to_taskkill(self):
        ran = []

        class Proc:
            pid = 4242

            def __init__(self, fail):
                self.fail = fail
                self.killed = False

            def poll(self):
                return None

            def kill(self):
                if self.fail:
                    raise PermissionError("access denied")
                self.killed = True
        for fail in (False, True):
            mgr = CoreManager(Config(gateway_host="192.168.1.10", data_dir=tempfile.mkdtemp()), None, run=lambda args, **k: ran.append(args))
            mgr.proc = proc = Proc(fail)
            mgr.force_stop()
            self.assertIsNone(mgr.proc)
            self.assertEqual(proc.killed, not fail)
        self.assertEqual(ran, [["taskkill.exe", "/PID", "4242", "/T", "/F"]])


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.mgr = CoreManager(Config(gateway_host="192.168.1.10", data_dir=str(self.tmp)), FakeFacts())
        self.children = []

    def tearDown(self):
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)
            child.stdout.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def talker(self, count):
        code = f"for i in range({count}): print('core line', i, flush=True)"
        child = subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        self.children.append(child)
        return child

    def core_lines(self, limit=200):
        return [line for line in self.mgr.log_lines(limit) if not line.startswith("Hydroxy:")]

    def notes(self):
        return [line for line in self.mgr.log_lines() if line.startswith("Hydroxy:")]

    def test_the_log_is_written_and_nothing_is_reported(self):
        self.mgr.log_error = "OSError"
        self.mgr._reader(self.talker(3))
        self.assertIsNone(self.mgr.log_error)
        self.assertEqual(self.notes(), [])
        self.assertEqual(self.core_lines(), ["core line 0", "core line 1", "core line 2"])
        self.assertEqual(self.mgr.log_file.read_text(encoding="utf-8"), "core line 0\ncore line 1\ncore line 2\n")

    def test_output_is_kept_when_the_log_cannot_be_opened(self):
        self.mgr.log_file.mkdir()
        with self.assertRaises(OSError) as refused:
            self.mgr.log_file.open("a", encoding="utf-8")
        self.mgr._reader(self.talker(3))
        self.assertEqual(self.mgr.log_error, type(refused.exception).__name__)
        self.assertEqual(len(self.notes()), 1)
        self.assertIn("not being written", self.notes()[0])
        self.assertIn(self.mgr.log_error, self.notes()[0])
        self.assertEqual(self.core_lines(), ["core line 0", "core line 1", "core line 2"])

    def test_a_talkative_core_is_not_blocked_when_the_log_cannot_be_opened(self):
        self.mgr.log_file.mkdir()
        count = 20000
        child = self.talker(count)
        self.mgr._reader(child)
        self.assertEqual(child.wait(timeout=30), 0)
        self.assertIsNotNone(self.mgr.log_error)
        self.assertEqual(self.core_lines(1000), [f"core line {i}" for i in range(count - 500, count)])

    def test_output_is_kept_when_a_write_to_the_log_fails(self):
        class Full:
            def __init__(self):
                self.written = []
                self.closed = False

            def write(self, text):
                if self.written:
                    raise OSError(28, "No space left on device")
                self.written.append(text)

            def close(self):
                self.closed = True
        full = Full()
        real_open = Path.open

        def open_full(path, mode="r", *args, **options):
            return full if "a" in mode else real_open(path, mode, *args, **options)

        with mock.patch.object(Path, "open", open_full):
            self.mgr._reader(self.talker(4))
        self.assertEqual(full.written, ["core line 0\n"])
        self.assertTrue(full.closed)
        self.assertEqual(self.mgr.log_error, "OSError")
        self.assertEqual(len(self.notes()), 1)
        self.assertEqual(self.core_lines(), [f"core line {i}" for i in range(4)])


def still_running(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return False
    return state != "Z"


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux ends a child when the thread that started it ends")
class CoreDiesWithHydroxyTests(unittest.TestCase):
    def end_leftovers(self, *pids):
        for pid in pids:
            if still_running(pid):
                os.kill(pid, signal.SIGKILL)

    def test_the_core_ends_when_hydroxy_is_killed_without_cleanup(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        fake = folder / "core"
        fake.write_text('#!/bin/sh\n[ "$1" = -t ] && exit 0\ntrap \'echo TERM > "$0.ended"; exit 0\' TERM\n'
                        'while :; do sleep 1; done\n')
        fake.chmod(0o755)
        (folder / "profile.yaml").write_text("rules:\n  - MATCH,DIRECT\n", encoding="utf-8")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        parent_code = textwrap.dedent("""
            import subprocess, sys, threading, time
            from pathlib import Path
            sys.path.insert(0, sys.argv[1])
            from hydroxy import core
            from hydroxy.config import Config
            folder = Path(sys.argv[2])

            class Facts:
                def tcp_open(self, host, port):
                    return False

                def listeners(self):
                    return []

            def spin():
                total = 0
                while True:
                    total = sum(i * i for i in range(2000)) + total

            def chatter():
                while True:
                    sys.stderr.write("." * 200 + "\\n")

            for work in (spin, spin, spin, spin, chatter):
                threading.Thread(target=work, daemon=True).start()
            time.sleep(0.2)
            cfg = Config(gateway_host="192.168.1.10", data_dir=str(folder / "data"), core_path=str(folder / "core"),
                         profile_path=str(folder / "profile.yaml"), clash_mixed_port=int(sys.argv[3]))
            manager = core.CoreManager(cfg, Facts())
            message = manager.start()
            plain = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print(manager.pid, plain.pid, manager.running, message, flush=True)
            time.sleep(60)
        """)
        parent = subprocess.Popen([sys.executable, "-c", parent_code, str(ROOT), str(folder), str(port)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(parent.kill)
        self.assertTrue(select.select([parent.stdout], [], [], 60)[0], "the parent never started a core")
        line = parent.stdout.readline().strip()
        if not line:
            self.fail(parent.stderr.read())
        core_pid, plain_pid, running = line.split()[:3]
        self.assertEqual(running, "True", line)
        self.addCleanup(self.end_leftovers, int(core_pid), int(plain_pid))
        parent.kill()
        parent.wait(timeout=10)
        end = time.time() + 5
        while time.time() < end and still_running(int(core_pid)):
            time.sleep(0.05)
        parent.communicate(timeout=10)
        self.assertFalse(still_running(int(core_pid)), "the core outlived Hydroxy")
        self.assertTrue(still_running(int(plain_pid)), "the check itself is broken: an untied child died too")
        report = folder / "core.ended"
        self.assertEqual(report.read_text().strip() if report.exists() else "nothing", "TERM")
        self.end_leftovers(int(core_pid), int(plain_pid))


if __name__ == "__main__":
    unittest.main()
