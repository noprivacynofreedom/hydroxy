"""TUN service state is never claimed without a fresh answer, and nothing is started through a shell."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from hydroxy import tunservice


def snapshot(directory, **fields):
    path = Path(directory) / "snapshot.json"
    path.write_text(json.dumps({"version": 1, "state": "on", "route": "HOME-WARP", "adapter_up": True, "detail": "",
                                **fields}), encoding="utf-8")
    return path


class StateTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.exe = Path(self.dir.name) / "droxy-tun.exe"
        self.exe.write_bytes(b"x")

    def state(self, path, now=1000.0):
        return tunservice.read(now, path, self.exe)

    def test_not_installed(self):
        self.assertEqual(tunservice.read(1.0, Path(self.dir.name) / "none.json", Path(self.dir.name) / "no.exe")["state"],
                         "not-installed")

    def test_installed_but_never_started_is_off(self):
        self.assertEqual(self.state(Path(self.dir.name) / "none.json")["state"], "off")

    def test_a_fresh_on_with_the_adapter_up_is_on(self):
        self.assertEqual(self.state(snapshot(self.dir.name, time=999.0))["state"], "on")

    def test_on_without_the_adapter_is_only_starting(self):
        self.assertEqual(self.state(snapshot(self.dir.name, time=999.5, adapter_up=False))["state"], "starting")

    def test_an_old_answer_is_unknown_never_on(self):
        for state in ("on", "starting", "core-down", "error"):
            path = snapshot(self.dir.name, time=990.0, state=state)
            self.assertEqual(self.state(path)["state"], "unknown", state)

    def test_an_old_off_stays_off(self):
        self.assertEqual(self.state(snapshot(self.dir.name, time=1.0, state="off"))["state"], "off")

    def test_junk_and_unknown_words_never_show_on(self):
        path = Path(self.dir.name) / "snapshot.json"
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.state(path)["state"], "unknown")      # a file is there but unreadable: not "off"
        self.assertEqual(self.state(snapshot(self.dir.name, time=999.9, state="rocket"))["state"], "unknown")
        path.write_text(json.dumps({"state": "on", "time": "soon"}), encoding="utf-8")
        self.assertEqual(self.state(path)["state"], "unknown")

    def test_numbers_are_passed_on_only_when_the_counters_answered(self):
        counted = self.state(snapshot(self.dir.name, time=999.5, controller="ok", active=4, down_rate=1500.0,
                                      up_rate=0.0, down_total=9, up_total=3, tcp=3, udp=1))
        self.assertEqual((counted["active"], counted["down_rate"], counted["udp"]), (4, 1500.0, 1))
        silent = self.state(snapshot(self.dir.name, time=999.5, controller="unreachable", active=4, down_rate=1500.0))
        self.assertNotIn("down_rate", silent)
        junk = self.state(snapshot(self.dir.name, time=999.5, controller="ok", active="many", down_rate=-5, up_rate=True))
        self.assertTrue(all(key not in junk for key in ("active", "down_rate", "up_rate")))

    def test_a_time_in_the_future_is_never_fresh(self):
        self.assertEqual(self.state(snapshot(self.dir.name, time=5000.0))["state"], "unknown")

    def test_a_route_that_is_down_is_shown_as_a_problem(self):
        result = self.state(snapshot(self.dir.name, time=999.5, state="route-down", detail="the route is not answering"))
        self.assertEqual((result["state"], result["detail"]), ("route-down", "the route is not answering"))


class ActionTests(unittest.TestCase):
    def test_start_uses_a_list_without_a_shell(self):
        seen = {}

        def run(args, **options):
            seen.update(args=args, **options)
            return SimpleNamespace(returncode=0, stdout="")
        self.assertTrue(tunservice.start(run)[0])
        self.assertEqual(seen["args"], ["sc.exe", "start", tunservice.SERVICE])
        self.assertNotIn("shell", seen)

    def test_start_reports_refusal_and_already_running(self):
        refuse = lambda *a, **k: SimpleNamespace(returncode=5, stdout="[SC] StartService FAILED 5:\n\nAccess is denied.\n")
        again = lambda *a, **k: SimpleNamespace(returncode=1056, stdout="")
        self.assertEqual(tunservice.start(refuse)[0], False)
        self.assertEqual(tunservice.start(again)[0], True)

        def broken(*a, **k):
            raise subprocess.TimeoutExpired("sc", 20)
        self.assertEqual(tunservice.start(broken)[0], False)

    def test_stop_asks_for_the_administrator_prompt(self):
        calls = []
        shell = lambda *a: calls.append(a) or 42
        self.assertTrue(tunservice.stop_elevated(shell)[0])
        self.assertEqual(calls[0][1], "runas")
        self.assertEqual(calls[0][3], "stop")
        self.assertFalse(tunservice.stop_elevated(lambda *a: 5)[0])


if __name__ == "__main__":
    unittest.main()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        (self.folder / "tun" / "dist").mkdir(parents=True)
        self.build = self.folder / "tun" / "dist" / "hydroxy-tun.release.exe"
        self.build.write_bytes(b"new build")
        (self.folder / "tun" / "manage.ps1").write_text("# manage", encoding="utf-8")
        self.installed = self.folder / "installed.exe"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_finds_the_build_beside_the_app_or_one_level_up(self):
        self.assertEqual(tunservice.bundled(self.folder), self.build)
        self.assertEqual(tunservice.bundled(self.folder / "src"), self.build)
        self.assertIsNone(tunservice.bundled(self.folder / "a" / "b"))

    def test_an_update_is_needed_only_when_both_exist_and_differ(self):
        self.assertFalse(tunservice.needs_update(self.installed, self.build))
        self.installed.write_bytes(b"new build")
        self.assertFalse(tunservice.needs_update(self.installed, self.build))
        self.installed.write_bytes(b"old build")
        self.assertTrue(tunservice.needs_update(self.installed, self.build))

    def test_manage_runs_only_install_or_update_in_its_own_window(self):
        calls = []
        done, _ = tunservice.manage_in_console("update", self.build, popen=lambda argv, **k: calls.append(argv))
        self.assertTrue(done)
        self.assertEqual(calls[0][-2:], ["-Action", "update"])
        self.assertIn(str(self.folder / "tun" / "manage.ps1"), calls[0])
        with self.assertRaises(ValueError):
            tunservice.manage_in_console("uninstall", self.build, popen=lambda *a, **k: None)
        self.assertFalse(tunservice.manage_in_console("install", self.folder / "x" / "y.exe",
                                                      popen=lambda *a, **k: None)[0])
