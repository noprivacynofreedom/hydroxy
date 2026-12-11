"""Tests for startup cleanup (which processes count as Hydroxy's) and for the window's buttons."""
import dataclasses
import gc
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

    def test_window_is_stopped_before_its_core(self):
        killed = []
        note = startup.clean_up(CORE, CFG_FILE, {11}, lister=lambda names: PROCS, kill=killed.append)
        self.assertEqual(killed, [10, 14, 16, 20])
        self.assertTrue(note.core_was_running)

    def test_nothing_to_stop(self):
        killed = []
        note = startup.clean_up(CORE, CFG_FILE, {11}, lister=lambda names: [], kill=killed.append)
        self.assertEqual((killed, note.core_was_running, note.message), ([], False, ""))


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
