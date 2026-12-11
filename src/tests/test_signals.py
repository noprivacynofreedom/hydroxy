import os
import select
import signal
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from hydroxy import app
from tests import test_startup

ROOT = Path(__file__).resolve().parent.parent

SIGNALLED_APP = textwrap.dedent("""
    import shutil
    import sys
    from unittest import mock

    sys.path.insert(0, sys.argv[1])
    from hydroxy import app
    from tests import test_startup

    case = test_startup.WindowBase()
    case.setUp()
    window = case.win
    stopped, dialogs = [], []
    actions = mock.patch("hydroxy.actions.run_action").start()
    mock.patch.object(window.core, "stop", side_effect=lambda: stopped.append("stop")).start()
    for name in ("showinfo", "showwarning", "showerror", "askokcancel", "askyesno", "askquestion"):
        mock.patch(f"hydroxy.app.messagebox.{name}", side_effect=lambda *a, **k: dialogs.append(name)).start()
    window.hard_exit_after = 6.0
    app._watch_exit_signals(window)
    print("ready", flush=True)
    window.mainloop()
    shutil.rmtree(case.tmp, ignore_errors=True)
    print("stopped", len(stopped), "dialogs", len(dialogs), "actions", [c.args[0] for c in actions.call_args_list],
          flush=True)
    sys.exit(0 if stopped and not dialogs else 3)
""")


@unittest.skipIf(sys.platform == "win32", "POSIX signals")
class SignalHandlerTests(unittest.TestCase):
    class Window:
        exit_requested = False

    def test_the_handler_only_records_the_request(self):
        window = self.Window()
        app._exit_on_signal(window)
        self.assertTrue(window.exit_requested)

    def test_each_termination_signal_the_platform_has_gets_the_handler(self):
        window = self.Window()
        installed = {}
        signals = SimpleNamespace(SIGTERM=15, SIGINT=2,
                                  signal=lambda number, handler: installed.__setitem__(number, handler))
        with mock.patch("hydroxy.app.signal", signals):
            app._watch_exit_signals(window, install=signals.signal)
        self.assertEqual(sorted(installed), [2, 15])
        for handler in installed.values():
            handler(15, None)
        self.assertTrue(window.exit_requested)


class ExitRequestTests(test_startup.WindowBase):
    def test_a_recorded_request_exits_at_the_next_poll(self):
        self.win.exit_requested = True
        try:
            with mock.patch.object(self.win, "exit_app") as exit_app:
                self.pump(lambda: exit_app.called)
        finally:
            self.win.exit_requested = False
        exit_app.assert_called_once_with()


@unittest.skipIf(sys.platform == "win32", "POSIX signals")
class SignalledAppTests(unittest.TestCase):
    def test_sigterm_makes_the_window_exit_and_stop_its_core(self):
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            self.skipTest("no display")
        script = subprocess.Popen([sys.executable, "-c", SIGNALLED_APP, str(ROOT)], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True)
        self.addCleanup(script.kill)
        self.assertTrue(select.select([script.stdout], [], [], 60)[0], "the window never came up")
        self.assertEqual(script.stdout.readline().strip(), "ready")
        script.send_signal(signal.SIGTERM)
        out, err = script.communicate(timeout=15)
        self.assertEqual(script.returncode, 0, err)
        self.assertIn("stopped 1 dialogs 0 actions ['clear_system_proxy']", out)


if __name__ == "__main__":
    unittest.main()
