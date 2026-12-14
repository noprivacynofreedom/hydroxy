import subprocess
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from hydroxy import app, startup
from hydroxy.core import SCRUBBED
from tests import test_core, test_startup

PROFILE = "rules:\n  - MATCH,DIRECT\n"
WITH_KEY = "proxies:\n  - name: node\n    type: ss\n    password: abc-123\nrules:\n  - MATCH,DIRECT\n"
FAKE_PROC = dict(pid=5, stdout=iter(()), poll=lambda: None, spec=["pid", "stdout", "poll", "terminate", "wait"])


def fake_proc():
    options = dict(FAKE_PROC, stdout=iter(()))
    return mock.Mock(**options)


class ConfigTest:
    def __init__(self, code=0, block=True):
        self.code = code
        self.block = block
        self.entered = threading.Event()
        self.release = threading.Event()
        self.threads = []

    def __call__(self, argv, **options):
        self.threads.append(threading.current_thread())
        self.entered.set()
        if self.block:
            self.release.wait(10)
        return subprocess.CompletedProcess(argv, self.code, "", "" if self.code == 0 else "bad rule")


class CoreStartTests(test_startup.WindowBase):
    def setUp(self):
        super().setUp()
        for name in ("askokcancel", "askyesno", "showinfo", "showwarning", "showerror"):
            patch = mock.patch(f"hydroxy.app.messagebox.{name}", return_value=True)
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)
        acted = mock.patch("hydroxy.actions.run_action", return_value={"ok": True, "message": "ok"})
        acted.start()
        self.addCleanup(acted.stop)
        core = Path(self.tmp) / "core.bin"
        core.write_bytes(b"MZ")
        self.profile = Path(self.tmp) / "profile.yaml"
        self.profile.write_text(PROFILE, encoding="utf-8")
        self.win.cfg.core_path, self.win.cfg.profile_path = str(core), str(self.profile)
        self.win.cfg.clash_mixed_port = test_core.unused_port()
        self.win.data["mullvad"] = "disconnected"
        self.core = self.win.core
        self.core.admin_check = lambda: False
        self.started_on = []

    def popen(self, argv, **options):
        self.started_on.append(threading.current_thread())
        return fake_proc()

    def written_config(self):
        return (Path(self.tmp) / "core" / "config.yaml").read_text(encoding="utf-8")

    def restart_due(self):
        self.core.want_running = True
        self.core.proc = mock.Mock(poll=lambda: 1, spec=["pid", "poll"])
        self.core.next_retry = time.monotonic() - 1
        self.win._supervise_tick()

    def sites(self):
        return [
            ("the Start core button", self.win._core_toggle),
            ("a connection mode that needs the core", lambda: self.win.set_connection_mode("proxy")),
            ("startup", lambda: self.win._on_startup(startup.Cleanup("", False))),
            ("applying a setup", self.win.restart_core),
            ("the restart after the core exited", self.restart_due),
        ]

    def test_the_config_test_runs_off_the_window_thread_and_the_core_starts_on_it(self):
        for site, start in self.sites():
            with self.subTest(site=site):
                self.core.stop()
                self.started_on = []
                test = ConfigTest()
                self.core.run, self.core.popen = test, self.popen
                window_thread = threading.current_thread()
                start()
                try:
                    self.pump(lambda: test.entered.is_set())
                    self.assertNotIn(window_thread, test.threads)
                    ticks = []
                    self.win.after(10, ticks.append, "ran while the config test was pending")
                    self.pump(lambda: ticks)
                    self.assertEqual(ticks, ["ran while the config test was pending"])
                    self.assertEqual(self.started_on, [])
                    test.release.set()
                    self.pump(lambda: self.started_on)
                finally:
                    test.release.set()
                    self.pump(lambda: not self.win.busy)
                self.assertEqual(self.started_on, [window_thread])
                self.assertTrue(self.core.running)

    def test_the_button_says_why_the_core_did_not_start(self):
        self.core.run, self.core.popen = ConfigTest(code=1, block=False), self.popen
        self.win._core_toggle()
        self.pump(lambda: "Config test failed" in self.win.footer.cget("text"))
        self.showwarning.assert_called_once_with("Core not started", "Config test failed: bad rule")
        self.assertEqual(self.win.footer.cget("text"), "Config test failed: bad rule")
        self.assertEqual(self.started_on, [])
        self.assertFalse(self.core.want_running)

    def test_a_mode_switch_goes_on_only_when_the_core_runs(self):
        for code in (0, 1):
            with self.subTest(config_test_exit=code):
                self.core.stop()
                self.askokcancel.reset_mock()
                self.showwarning.reset_mock()
                self.core.run, self.core.popen = ConfigTest(code=code, block=False), self.popen
                with mock.patch.object(app.modes, "run", return_value=(True, "")) as run:
                    self.win.set_connection_mode("proxy")
                    self.pump(lambda: run.called or self.showwarning.called)
                    self.pump(lambda: not self.win.busy)
                if code == 0:
                    run.assert_called_once()
                    self.assertEqual(run.call_args.args[0], ["proxy_on"])
                    self.showwarning.assert_not_called()
                else:
                    run.assert_not_called()
                    self.showwarning.assert_called_once_with("Core not started", mock.ANY)
                    self.assertIn("Nothing else was changed", self.showwarning.call_args.args[1])

    def test_a_core_that_does_not_come_back_is_not_started_again(self):
        self.core.run, self.core.popen = ConfigTest(code=1, block=False), self.popen
        self.core.want_running = True
        self.core.proc = mock.Mock(poll=lambda: 1, spec=["pid", "poll"])
        self.win._supervise_tick()
        self.assertEqual((self.core.restarts, self.started_on), (1, []))
        self.core.next_retry = time.monotonic() - 1
        self.win._supervise_tick()
        self.pump(lambda: "Config test failed" in self.win.footer.cget("text"))
        self.assertFalse(self.core.want_running)
        self.win._supervise_tick()
        self.assertEqual((self.started_on, self.core.restarts), ([], 1))

    def test_stop_withdraws_a_start_whose_config_test_is_still_running(self):
        self.profile.write_text(WITH_KEY, encoding="utf-8")
        test = ConfigTest()
        self.core.run, self.core.popen = test, self.popen
        self.win._core_toggle()
        self.pump(lambda: test.entered.is_set())
        self.assertIn("abc-123", self.written_config())
        self.assertEqual(self.win.core_btn.cget("text"), "Stop core")
        self.askokcancel.reset_mock()
        try:
            self.win._core_toggle()
        finally:
            test.release.set()
        self.assertEqual(self.askokcancel.call_args.args[0], "Stop the core")
        self.pump(lambda: not self.win.busy)
        self.assertEqual(self.started_on, [])
        self.assertFalse(self.core.want_running)
        self.assertEqual(self.written_config(), SCRUBBED)
        self.assertEqual(self.win.core_btn.cget("text"), "Start core")

    def test_stop_while_a_config_with_keys_is_being_written_still_wipes_the_keys(self):
        self.profile.write_text(WITH_KEY, encoding="utf-8")
        writing, proceed = threading.Event(), threading.Event()
        write = Path.write_text

        def slow_write(path, text, *args, **options):
            if path.name == "config.yaml":
                writing.set()
                proceed.wait(10)
            return write(path, text, *args, **options)

        test = ConfigTest()
        self.core.run, self.core.popen = test, self.popen
        with mock.patch.object(Path, "write_text", slow_write):
            self.win._core_toggle()
            self.pump(lambda: writing.is_set())
            threading.Timer(0.4, proceed.set).start()
            self.win._core_toggle()
        test.release.set()
        self.pump(lambda: not self.win.busy)
        self.assertEqual((self.started_on, self.written_config()), ([], SCRUBBED))

    def test_nothing_new_is_started_while_a_withdrawn_config_test_is_still_running(self):
        test = ConfigTest()
        self.core.run, self.core.popen = test, self.popen
        self.win._core_toggle()
        try:
            self.pump(lambda: test.entered.is_set())
            self.win._core_toggle()
            self.assertEqual(self.win.footer.cget("text"), "Core is not running.")
            self.askokcancel.reset_mock()
            with mock.patch.object(app.modes, "run") as run:
                self.win._core_toggle()
                self.win.set_connection_mode("proxy")
                self.win.restart_core()
            self.askokcancel.assert_not_called()
            run.assert_not_called()
            self.assertIn("still being tested", self.win.footer.cget("text"))
        finally:
            test.release.set()
        self.pump(lambda: not self.win.busy)
        self.assertEqual(self.started_on, [])

    def test_a_setup_is_not_applied_while_the_config_test_of_a_restart_is_still_running(self):
        test = ConfigTest()
        self.core.run, self.core.popen = test, self.popen
        self.restart_due()
        try:
            self.pump(lambda: test.entered.is_set())
            self.askokcancel.reset_mock()
            self.win.restart_core()
            self.askokcancel.assert_not_called()
            self.assertIn("still being tested", self.win.footer.cget("text"))
            self.assertTrue(self.core.want_running)
        finally:
            test.release.set()
        self.pump(lambda: self.started_on)
        self.assertEqual(self.started_on, [threading.main_thread()])
        self.assertIn("Core started", self.win.footer.cget("text"))

    def test_a_start_pending_while_quitting_never_reaches_the_core(self):
        test = ConfigTest()
        self.core.run, self.core.popen = test, self.popen
        self.win.restart_core()
        try:
            self.pump(lambda: test.entered.is_set())
            self.win.quitting = True
            test.release.set()
            self.pump(lambda: not self.win.busy)
        finally:
            test.release.set()
            self.win.quitting = False
        self.assertEqual(self.started_on, [])


if __name__ == "__main__":
    unittest.main()
