"""Auto-start, hide to tray, exit, and the rule that the core never outlives Hydroxy.

Nothing here shows a window or a tray icon.
"""
import ctypes
import queue
import subprocess
import sys
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from hydroxy import app, startup, tray
from hydroxy.install import ICON_CHOICES
from tests import test_startup

ROOT = Path(__file__).resolve().parent.parent


class StartAndExitTests(test_startup.WindowBase):
    def running(self, value):
        patch = mock.patch.object(type(self.win.core), "running", new_callable=mock.PropertyMock, return_value=value)
        patch.start()
        self.addCleanup(patch.stop)

    def test_startup_starts_the_core_when_none_is_running(self):
        self.running(False)
        with mock.patch.object(self.win.core, "prepare", return_value="tested config") as prepare, \
                mock.patch.object(self.win.core, "launch", return_value="Core started") as launch:
            self.win._on_startup(startup.Cleanup("", False))
            self.pump(lambda: launch.called)
        prepare.assert_called_once_with()
        launch.assert_called_once_with("tested config")

    def test_startup_leaves_a_running_core_alone(self):
        self.running(True)
        with mock.patch.object(self.win.core, "start") as start:
            self.win._on_startup(startup.Cleanup("", False))
        start.assert_not_called()

    def test_x_hides_the_window_and_keeps_the_core(self):
        self.win.tray = mock.Mock(ok=True)
        with mock.patch.object(self.win.core, "stop") as stop, mock.patch.object(self.win, "destroy") as destroy:
            self.win.close()
            self.win.close()
        stop.assert_not_called()
        destroy.assert_not_called()
        self.assertEqual(self.win.state(), "withdrawn")
        self.win.tray.notice.assert_called_once()   # told once, not every time
        self.win.tray = None

    def test_without_a_tray_x_never_hides_the_window_for_good(self):
        with mock.patch("hydroxy.app.messagebox.askokcancel", return_value=False) as ask, \
                mock.patch.object(self.win, "exit_app") as exit_app:
            self.win.close()
        ask.assert_called_once()
        exit_app.assert_not_called()

    def test_tray_exit_stops_core_clears_our_proxy_and_quits(self):
        calls = []
        with mock.patch.object(self.win, "_proxy_points_here", return_value=True), \
                mock.patch.object(self.win.core, "stop", lambda: calls.append("stop")), \
                mock.patch.object(self.win, "_proxy_off", lambda: calls.append("proxy off")), \
                mock.patch.object(self.win, "destroy", lambda: calls.append("destroy")):
            self.win.tray_events.put("exit")
            self.assertFalse(self.win._read_tray())
        self.assertEqual(calls, ["stop", "proxy off", "destroy"])

    def test_a_proxy_that_could_not_be_switched_off_is_said_once_at_the_next_start(self):
        marker = Path(self.tmp) / app.PROXY_LEFT_ON
        with mock.patch.object(self.win, "_proxy_points_here", return_value=True), \
                mock.patch.object(self.win.core, "stop"), \
                mock.patch.object(self.win, "_proxy_off", side_effect=PermissionError("refused")), \
                mock.patch.object(self.win, "destroy"):
            self.win.exit_app()
        self.win.closed = False
        self.assertTrue(marker.is_file())
        self.running(True)
        self.win._on_startup(startup.Cleanup("An older Hydroxy was closed.", False))
        said = self.win.footer.cget("text")
        self.assertTrue(said.startswith("Hydroxy could not switch the"), said)
        self.assertIn("An older Hydroxy was closed.", said)
        self.assertFalse(marker.exists())
        self.win.footer.configure(text="something later")
        self.win._on_startup(startup.Cleanup("", False))
        self.assertEqual(self.win.footer.cget("text"), "")

    def test_nothing_is_said_at_the_next_start_without_a_failed_switch(self):
        marker = Path(self.tmp) / app.PROXY_LEFT_ON
        self.running(True)
        with mock.patch.object(self.win, "_proxy_points_here", return_value=False), \
                mock.patch.object(self.win.core, "stop"), mock.patch.object(self.win, "_proxy_off") as off, \
                mock.patch.object(self.win, "destroy"):
            self.win.exit_app()
        off.assert_not_called()
        with mock.patch.object(self.win, "_proxy_points_here", return_value=True), \
                mock.patch.object(self.win.core, "stop"), mock.patch.object(self.win, "_proxy_off"), \
                mock.patch.object(self.win, "destroy"):
            self.win.exit_app()
        self.assertFalse(marker.exists())
        self.win.closed = False
        self.win._on_startup(startup.Cleanup("", False))
        self.assertNotIn("could not switch", self.win.footer.cget("text"))

    def test_exit_still_quits_when_a_step_fails(self):
        """A core that will not stop, or a proxy that cannot be cleared, must never leave the window stuck open."""
        calls = []

        def boom(*a):
            raise PermissionError("access denied")
        with mock.patch.object(self.win, "_proxy_points_here", return_value=True),                 mock.patch.object(self.win.core, "stop", boom),                 mock.patch.object(self.win, "_proxy_off", lambda: (calls.append("proxy off"), boom())),                 mock.patch.object(self.win, "destroy", lambda: calls.append("destroy")):
            self.win.tray_events.put("exit")
            self.assertFalse(self.win._read_tray())
        self.assertEqual(calls, ["proxy off", "destroy"])

    def test_a_core_that_will_not_stop_is_killed_and_the_process_still_ends(self):
        calls = []

        def boom(*a):
            raise PermissionError("access denied")
        timers = []

        class FakeTimer:
            def __init__(self, seconds, function):
                timers.append((seconds, function))
                self.daemon = False

            def start(self):
                calls.append("timer started")
        self.win.hard_exit_after = 6.0
        with mock.patch.object(self.win, "_proxy_points_here", return_value=False), \
                mock.patch.object(self.win.core, "stop", boom), \
                mock.patch.object(self.win.core, "force_stop", lambda: calls.append("force stop")), \
                mock.patch("hydroxy.app.threading.Timer", FakeTimer), \
                mock.patch.object(self.win, "destroy", lambda: calls.append("destroy")):
            self.win.exit_app()
        self.assertEqual(calls, ["timer started", "force stop", "destroy"])
        self.assertEqual(timers[0][0], 6.0)
        self.assertEqual(timers[0][1], self.win._hard_exit)

    def test_exit_does_not_arm_the_hard_exit_unless_the_real_app_asked_for_it(self):
        self.assertIsNone(self.win.hard_exit_after)

    def test_tray_exit_leaves_someone_elses_proxy_alone(self):
        with mock.patch.object(self.win, "_proxy_points_here", return_value=False), \
                mock.patch.object(self.win, "_proxy_off") as off, mock.patch.object(self.win, "destroy"):
            self.win.exit_app()
        off.assert_not_called()


class ClickTests(unittest.TestCase):
    def test_mouse_messages(self):
        self.assertEqual([tray.action_for(m) for m in (0x202, 0x203, 0x205, 0x200)], ["show", "show", "menu", ""])


@unittest.skipUnless(sys.platform == "win32" and (ROOT / "icons").is_dir(), "needs Windows and the icons")
class WindowsTrayTests(unittest.TestCase):
    def test_windows_accepts_the_icon_and_clicks_arrive_then_it_stops(self):
        events = queue.Queue()
        icon = ROOT / "icons" / f"droxy-{next(iter(ICON_CHOICES))}.ico"
        item = tray.Tray(icon, events, hidden=True)   # registered, never shown
        if not item.start_and_wait():
            self.skipTest("this session has no notification area")
        try:
            ctypes.windll.user32.PostMessageW(ctypes.c_void_p(item.hwnd), tray.WM_TRAY,
                                              ctypes.c_size_t(1), ctypes.c_ssize_t(tray.WM_LBUTTONUP))
            self.assertEqual(events.get(timeout=3), "show")
            item.set_icon(ROOT / "icons" / "hydroxy-orange.ico")
            item.notice("t", "")
        finally:
            item.stop()
        self.assertFalse(item.is_alive())


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class CoreDiesWithHydroxyTests(unittest.TestCase):
    def test_child_ends_when_the_parent_is_ended_without_cleanup(self):
        parent_code = textwrap.dedent("""
            import os, subprocess, sys, time
            sys.path.insert(0, sys.argv[1])
            from hydroxy import winjob
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=0x08000000)
            print(child.pid, winjob.end_with_this_process(child), flush=True)
            time.sleep(1)
            os._exit(1)   # no cleanup of any kind runs
        """)
        out = subprocess.run([sys.executable, "-c", parent_code, str(ROOT)], capture_output=True, text=True,
                             timeout=30, creationflags=0x08000000).stdout.split()
        pid, tied = int(out[0]), out[1]
        self.assertEqual(tied, "True")
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x00100000, False, pid)  # only to wait for it
        if handle:
            try:
                self.assertEqual(kernel.WaitForSingleObject(ctypes.c_void_p(handle), 5000), 0)
            finally:
                kernel.CloseHandle(ctypes.c_void_p(handle))


if __name__ == "__main__":
    unittest.main()
