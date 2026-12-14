"""Tests for startup cleanup (which processes count as Hydroxy's) and for the window's buttons."""
import dataclasses
import gc
import json
import os
import shutil
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

from hydroxy import app, startup, ui
from hydroxy.config import Config
from tests.test_checks import healthy_facts

CFG_FILE = Path(r"C:\Users\me\Desktop\Droxy\data\core\config.yaml")
CORE = "verge-mihomo.exe"


def proc(pid, name, cmd):
    return {"pid": pid, "name": name, "cmd": cmd}


PROCS = [
    proc(10, "pythonw.exe", "pythonw  -m hydroxy"),
    proc(11, "pythonw.exe", "pythonw -m hydroxy"),                      # ourselves
    proc(12, "python.exe", "python -m unittest discover -s tests"),
    proc(14, "pythonw.exe", r'"C:\Python312\pythonw.exe" "C:\Users\me\Desktop\Droxy\Droxy.pyzw"'),
    proc(16, "pythonw.exe", r'"C:\Python312\pythonw.exe" "C:\Users\me\Desktop\Droxy\Hydroxy.pyzw"'),   # the new name
    proc(15, "python.exe", r"python C:\tools\notdroxy.pyzw"),
    proc(13, "python.exe", r"python C:\bot\server.py"),
    proc(20, CORE, rf'"C:\Program Files\Clash Verge\{CORE}" -d {CFG_FILE.parent} -f {CFG_FILE}'),
    proc(21, CORE, rf"{CORE} -d C:\Users\me\AppData\Roaming\clash -f C:\Users\me\AppData\Roaming\clash\clash-verge.yaml"),
    proc(22, CORE, ""),                                                   # unreadable command line
    proc(30, "notepad.exe", rf"notepad {CFG_FILE}"),
]


class LeftoverMatchTests(unittest.TestCase):
    def test_only_other_droxy_windows_and_droxy_cores_match(self):
        apps, cores = startup.find_leftovers(PROCS, {11}, CORE, CFG_FILE)
        self.assertEqual(apps, [10, 14, 16])
        self.assertEqual(cores, [20])   # never Clash Verge's own core

    def test_the_python_of_a_virtual_environment_counts_as_a_hydroxy_window(self):
        running = [proc(40, "python", "python -m hydroxy"), proc(41, "python", "python server.py")]
        killed = []
        note = startup.clean_up(CORE, CFG_FILE, set(), lister=lambda names: [p for p in running if p["name"] in names],
                                kill=killed.append)
        self.assertEqual(killed, [40])
        self.assertIn("older Hydroxy window (process 40)", note.message)

    def test_window_is_stopped_before_its_core(self):
        killed = []
        note = startup.clean_up(CORE, CFG_FILE, {11}, lister=lambda names: PROCS, kill=killed.append)
        self.assertEqual(killed, [10, 14, 16, 20])
        self.assertTrue(note.core_was_running)

    def test_nothing_to_stop(self):
        killed = []
        note = startup.clean_up(CORE, CFG_FILE, {11}, lister=lambda names: [], kill=killed.append)
        self.assertEqual((killed, note.core_was_running, note.message), ([], False, ""))


BROKEN_CONFIG_ERRORS = (OSError(13, "Permission denied"), ValueError("Expecting value: line 1 column 1 (char 0)"))


class ConfigRecoveryTests(unittest.TestCase):
    def broken_load(self, error, steps):
        answers = iter([error, "defaults"])

        def load():
            steps.append("load")
            answer = next(answers)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return load

    def test_a_config_that_loads_is_used_without_a_question(self):
        ask, rename = mock.Mock(), mock.Mock()
        self.assertEqual(app._load_config_or_start_over(lambda: "config", ask, rename), "config")
        ask.assert_not_called()
        rename.assert_not_called()

    def test_a_broken_config_is_set_aside_once_then_loaded_again(self):
        for error in BROKEN_CONFIG_ERRORS:
            with self.subTest(error=type(error).__name__):
                steps = []
                ask = lambda: steps.append("ask") or True
                rename = lambda: steps.append("rename")
                loaded = app._load_config_or_start_over(self.broken_load(error, steps), ask, rename)
                self.assertEqual(loaded, "defaults")
                self.assertEqual(steps, ["load", "ask", "rename", "load"])

    def test_no_keeps_the_file_and_gives_no_config(self):
        for error in BROKEN_CONFIG_ERRORS:
            with self.subTest(error=type(error).__name__):
                steps = []
                ask = lambda: steps.append("ask") or False
                rename = lambda: steps.append("rename")
                loaded = app._load_config_or_start_over(self.broken_load(error, steps), ask, rename)
                self.assertIsNone(loaded)
                self.assertEqual(steps, ["load", "ask"])

    def test_a_rename_that_fails_is_not_hidden_and_nothing_is_loaded_again(self):
        steps = []

        def rename():
            steps.append("rename")
            raise OSError(5, "Input/output error")

        with self.assertRaises(OSError):
            app._load_config_or_start_over(self.broken_load(ValueError("broken"), steps), lambda: True, rename)
        self.assertEqual(steps, ["load", "rename"])


class MainTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.folder = Path(self.dir.name)
        self.config = self.folder / "config.json"
        self.ask = self.start_patch(mock.patch("hydroxy.app.messagebox.askokcancel", return_value=True))
        self.window = self.start_patch(mock.patch.object(app, "App"))
        self.start_patch(mock.patch.dict(os.environ, {"PROXY_GUI_CONFIG": str(self.config)}))
        self.start_patch(mock.patch("hydroxy.app.shutil.which", return_value=None))
        self.start_patch(mock.patch.object(app, "_watch_exit_signals"))
        self.addCleanup(os.umask, os.umask(0o022))

    def start_patch(self, patch):
        started = patch.start()
        self.addCleanup(patch.stop)
        return started

    def test_a_good_config_opens_the_window_without_a_question(self):
        self.config.write_text(json.dumps({"socks_port": 1081}), encoding="utf-8")
        self.assertEqual(app.main(), 0)
        self.ask.assert_not_called()
        self.assertEqual(self.window.call_args.args[0].socks_port, 1081)
        self.window.return_value.mainloop.assert_called_once_with()

    def test_yes_sets_a_broken_config_aside_and_the_window_opens_with_defaults(self):
        for broken in ('{"socks_port": 1081', "[]", '{"no_such_key": 1}'):
            with self.subTest(content=broken):
                self.config.write_text(broken, encoding="utf-8")
                self.ask.reset_mock()
                self.assertEqual(app.main(), 0)
                self.ask.assert_called_once()
                self.assertFalse(self.config.exists())
                self.assertEqual((self.folder / "config.json.broken").read_text(encoding="utf-8"), broken)
                self.assertEqual(self.window.call_args.args[0].socks_port, 1080)
                self.window.return_value.core.stop.assert_called_with()

    def test_no_exits_with_an_error_code_and_no_window(self):
        self.config.write_text('{"socks_port": 1081', encoding="utf-8")
        self.ask.return_value = False
        self.assertEqual(app.main(), 1)
        self.ask.assert_called_once()
        self.window.assert_not_called()
        self.assertEqual(self.config.read_text(encoding="utf-8"), '{"socks_port": 1081')
        self.assertEqual([p.name for p in self.folder.iterdir()], ["config.json"])

    def test_a_config_that_cannot_be_renamed_is_reported_and_no_window_opens(self):
        self.config.write_text('{"socks_port": 1081', encoding="utf-8")
        error = self.start_patch(mock.patch("hydroxy.app.messagebox.showerror"))
        self.start_patch(mock.patch("hydroxy.app.os.replace", side_effect=OSError(5, "Input/output error")))
        self.assertEqual(app.main(), 1)
        self.ask.assert_called_once()
        error.assert_called_once()
        self.window.assert_not_called()
        self.assertEqual(self.config.read_text(encoding="utf-8"), '{"socks_port": 1081')


class WindowBase(unittest.TestCase):
    def setUp(self):
        # a window test must never run the real VPN command-line tool on this PC
        quiet = mock.patch.object(app.vpnview, "reload")
        quiet.start()
        self.addCleanup(quiet.stop)
        # ...and must not depend on whether this PC has Hydroxy's TUN service installed or running
        self.tun_state = {"state": "off", "detail": "", "route": "", "age": 0.0}
        tun = mock.patch("hydroxy.tunservice.read", side_effect=lambda *a, **k: dict(self.tun_state))
        tun.start()
        self.addCleanup(tun.stop)
        # ...nor on whether the WireGuard tunnel is up here
        self.homerelay_state = {"state": "off"}
        homerelay = mock.patch("hydroxy.wgpc.read", side_effect=lambda *a, **k: dict(self.homerelay_state))
        homerelay.start()
        self.addCleanup(homerelay.stop)
        # ...nor on whether Hydroxy's TUN service is installed here (NIC then uses it)
        nic = mock.patch("hydroxy.nic.available", return_value=False)
        nic.start()
        self.addCleanup(nic.stop)
        # ...and a window test must never find (or stop) the real programs running here
        quit_find = mock.patch("hydroxy.shutdown.find",
                               return_value={"tun": False, "homerelay": False, "tunnel": False, "verge": False})
        self.find = quit_find.start()
        self.addCleanup(quit_find.stop)
        scale = mock.patch("hydroxy.app.use_desktop_scale")
        scale.start()
        self.addCleanup(scale.stop)
        self.tmp = tempfile.mkdtemp()
        self.cfg = dataclasses.replace(Config(gateway_host="192.168.1.10"), data_dir=self.tmp)
        self.build_window()

    def build_window(self):
        try:
            self.win = app.App(self.cfg, facts=healthy_facts(self.cfg))
        except tk.TclError:
            self.skipTest("no display")
        self.win.withdraw()
        self.win.attributes("-alpha", 0.0)   # invisible even if something maps it
        self.win.geometry("1060x800-4000-4000")
        self.pump(lambda: bool(self.win.data))

    def tearDown(self):
        self.pump(lambda: not self.win.busy)   # let background reads finish first
        self.win.destroy()
        self.win = None
        gc.collect()   # free the closed window here, not later on a background thread
        shutil.rmtree(self.tmp, ignore_errors=True)

    def pump(self, done, seconds=5.0):
        end = time.time() + seconds
        while time.time() < end and not done():
            self.win.update()
            time.sleep(0.02)

    def buttons(self, root=None):
        for child in (root or self.win.inner).winfo_children():
            if isinstance(child, tk.Button):
                yield child
            yield from self.buttons(child)


@unittest.skipIf(sys.platform == "win32", "Windows keeps Tk's own scale")
class DesktopScaleTests(WindowBase):
    def window_scaled_by(self, dpi):
        self.pump(lambda: not self.win.busy)
        self.win.destroy()
        self.win = None
        gc.collect()
        with mock.patch("hydroxy.app.use_desktop_scale", ui.use_desktop_scale), \
                mock.patch.object(tk.Tk, "option_get", return_value=dpi):
            self.build_window()

    def test_without_a_desktop_dpi_the_window_is_scaled_for_96(self):
        self.window_scaled_by("")
        self.assertAlmostEqual(self.win.tk.call("tk", "scaling"), 96 / 72, delta=0.02)

    def test_the_desktop_dpi_sets_the_scale_of_the_window(self):
        self.window_scaled_by("192")
        self.assertAlmostEqual(self.win.tk.call("tk", "scaling"), 192 / 72, delta=0.04)


class WindowTests(WindowBase):
    def test_control_tab_loads_router_details(self):
        self.win.show_tab("control")
        self.pump(lambda: "router" in self.win.extra)
        self.assertIn("router", self.win.extra)

    def test_redraw_without_changes_keeps_buttons(self):
        self.win.show_tab("control")
        self.pump(lambda: "router" in self.win.extra)
        button = next(self.buttons())
        self.win.render()
        self.assertTrue(button.winfo_exists())

    def test_core_tick_keeps_button_when_only_log_changes(self):
        self.win.show_tab("core")
        button = next(self.buttons())
        self.win.core.lines.append("new log line")
        self.win._supervise_tick()
        self.assertTrue(button.winfo_exists())
        self.assertIn("new log line", self.win.core_log.get("1.0", "end"))


@unittest.skipIf(sys.platform == "win32", "Windows runs the firewall commands")
class PortsOnLinuxTests(WindowBase):
    def setUp(self):
        super().setUp()
        for name in ("askokcancel", "askyesno", "showwarning", "showerror"):
            patch = mock.patch(f"hydroxy.app.messagebox.{name}", side_effect=AssertionError(f"{name} is a dialog"))
            patch.start()
            self.addCleanup(patch.stop)
        info = mock.patch("hydroxy.app.messagebox.showinfo")
        self.info = info.start()
        self.addCleanup(info.stop)

    def test_port_blocks_say_they_are_for_windows_only(self):
        self.assertFalse(self.win._run_firewall("Block from the internet", ["x"]))
        self.info.assert_called_once_with("Block from the internet", mock.ANY)
        self.assertIn("Windows only", self.info.call_args.args[1])
        self.assertFalse((Path(self.tmp) / "port_limits.ps1").exists())

    def test_the_undo_button_changes_nothing(self):
        self.win.footer.configure(text="before")
        self.win._unlimit_ports()
        self.info.assert_called_once()
        self.assertEqual(self.win.footer.cget("text"), "before")
        self.assertFalse(self.win._port_limits_file().exists())


if __name__ == "__main__":
    unittest.main()
