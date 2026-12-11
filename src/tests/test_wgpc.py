"""The WireGuard tunnel switch: what it reads from Windows, what it launches, and how it sits beside TUN."""
import sys
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hydroxy import wgpc
from tests import test_startup

RUNNING = "SERVICE_NAME: x\n        TYPE : 10\n        STATE              : 4  RUNNING\n"
REPLY = "Reply from 10.10.0.1: bytes=32 time=3ms TTL=64\n"
SH = shutil.which("sh") if os.name != "nt" else None
TUNNEL_SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "pc" / "hydroxy-wg.sh"
ORDINARY_USER = not hasattr(os, "geteuid") or os.geteuid() != 0


def fake(service_code=0, service_text=RUNNING, ping_text=REPLY):
    def run(args, **_):
        if args[0] == "sc.exe":
            return subprocess.CompletedProcess(args, service_code, service_text, "")
        return subprocess.CompletedProcess(args, 0, ping_text, "")
    return run


def linux_fake(link_code=0, ping_code=0):
    def run(args, **_):
        code = {"ip": link_code, "ping": ping_code}[args[0]]
        return subprocess.CompletedProcess(args, code, "", "")
    return run


class ReadTests(unittest.TestCase):
    def test_on_only_when_the_service_runs_and_the_homerelay_answers(self):
        self.assertEqual(wgpc.read(fake(), linux=False)["state"], "on")
        self.assertEqual(wgpc.read(fake(ping_text="Request timed out.\n"), linux=False)["state"], "no-homerelay")

    def test_a_missing_service_is_off(self):
        self.assertEqual(wgpc.read(fake(service_code=1060, service_text=""), linux=False)["state"], "off")

    def test_a_failed_question_is_unknown_not_off(self):
        def broken(*_, **__):
            raise OSError("no sc")
        self.assertEqual(wgpc.read(broken, linux=False)["state"], "unknown")
        self.assertEqual(wgpc.read(fake(service_code=5, service_text=""), linux=False)["state"], "unknown")


class ReadOnLinuxTests(unittest.TestCase):
    def test_on_only_when_the_interface_exists_and_the_homerelay_answers(self):
        self.assertEqual(wgpc.read(linux_fake(), linux=True)["state"], "on")
        self.assertEqual(wgpc.read(linux_fake(ping_code=1), linux=True)["state"], "no-homerelay")

    def test_a_missing_interface_is_off(self):
        self.assertEqual(wgpc.read(linux_fake(link_code=1), linux=True)["state"], "off")

    def test_a_failed_question_is_unknown_not_off(self):
        def broken(*_, **__):
            raise OSError("no ip")
        self.assertEqual(wgpc.read(broken, linux=True)["state"], "unknown")


class LaunchTests(unittest.TestCase):
    def test_asks_windows_for_administrator_with_a_hidden_window(self):
        calls = []
        ok, _ = wgpc.launch("up", Path(r"C:\d o\hydroxy-wg.ps1"), shell=lambda *a: calls.append(a) or 42)
        self.assertTrue(ok)
        _, verb, program, params, _, show = calls[0]
        self.assertEqual((verb, program, show), ("runas", "powershell.exe", 0))
        self.assertIn(r'-File "C:\d o\hydroxy-wg.ps1" up -Gateway 10.10.0.1 -Elevated', params)
        self.assertNotIn("FailOpen", params)

    def test_a_refused_prompt_or_a_missing_script_is_reported(self):
        self.assertFalse(wgpc.launch("up", Path("x.ps1"), shell=lambda *a: 5)[0])
        self.assertFalse(wgpc.launch("up", None, shell=lambda *a: 42)[0])


class RootOwnedTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.file = self.folder / "hydroxy-wg.sh"
        self.file.write_text("#!/bin/sh\n", encoding="utf-8")

    @staticmethod
    def seen_by_stat(mode, uid=0):
        return os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))

    def test_only_a_regular_file_of_root_that_group_and_others_cannot_write_is_root_owned(self):
        for mode in (0o100755, 0o100700, 0o100644):
            with self.subTest(mode=oct(mode)):
                self.assertTrue(wgpc.root_owned(self.file, self.seen_by_stat(mode)))
        refused = ((0o100775, 0, self.file), (0o100757, 0, self.file), (0o100777, 0, self.file),
                   (0o100755, 1000, self.file), (0o40755, 0, self.folder))
        for mode, uid, path in refused:
            with self.subTest(mode=oct(mode), uid=uid, path=path.name):
                self.assertFalse(wgpc.root_owned(path, self.seen_by_stat(mode, uid)))

    @unittest.skipIf(sys.platform == "win32", "making a symbolic link needs a right Windows does not give by default")
    def test_a_link_is_not_root_owned_even_when_it_leads_to_such_a_file(self):
        link = self.folder / "installed.sh"
        link.symlink_to(self.file)
        self.assertFalse(wgpc.root_owned(link, self.seen_by_stat(0o100755)))


class ScriptPathTests(unittest.TestCase):
    def chosen(self, uid=0, mode=0o100755, is_link=False):
        with tempfile.TemporaryDirectory() as folder:
            mine = Path(folder) / "tools" / "pc" / wgpc.SCRIPT
            mine.parent.mkdir(parents=True)
            mine.write_text("beside the app", encoding="utf-8")
            seen = mock.patch.multiple(Path, stat=mock.Mock(return_value=os.stat_result((mode, 0, 0, 1, uid, 0, 0, 0, 0, 0))),
                                       is_symlink=mock.Mock(return_value=is_link))
            with seen, mock.patch.object(wgpc, "WINDOWS", False):
                return wgpc.script_path(Path(folder)), mine

    def test_the_copy_that_only_root_can_change_is_preferred(self):
        self.assertEqual(self.chosen()[0], wgpc.ROOT_SCRIPT)
        for uid, mode, is_link in ((0, 0o100775, False), (0, 0o100757, False), (1000, 0o100755, False), (0, 0o100755, True)):
            with self.subTest(uid=uid, mode=oct(mode), is_link=is_link):
                chosen, mine = self.chosen(uid, mode, is_link)
                self.assertEqual(chosen, mine)


def write_log(folder, *lines):
    log = Path(folder) / "hydroxy-wg.log"
    log.write_text("".join(f"t {line}{chr(10)}" for line in lines), encoding="utf-8")
    return log


class OutcomeTests(unittest.TestCase):
    def test_reads_only_this_run(self):
        with tempfile.TemporaryDirectory() as folder:
            log = write_log(folder, "start: cmd=up", "FAIL: old", "start: cmd=up", "PRE-FLIGHT FAILED: no handshake")
            when = os.path.getmtime(log)
            self.assertEqual(wgpc.outcome(when - 5, log), "PRE-FLIGHT FAILED: no handshake")
            self.assertEqual(wgpc.outcome(when + 5, log), "")
            self.assertEqual(wgpc.outcome(0, write_log(folder, "start: cmd=up", "UP. Whole PC")), "up")


@unittest.skipIf(sys.platform == "win32", "Windows keeps the log in the user's folder")
class LogOnLinuxTests(unittest.TestCase):
    def test_the_log_is_a_file_only_root_can_write(self):
        self.assertEqual(wgpc.LOG, Path("/var/log/hydroxy/hydroxy-wg.log"))


class TunnelTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.now = [1000.0]
        self.homerelay = wgpc.Tunnel(self.folder.name, clock=lambda: self.now[0])
        self.log = Path(self.folder.name) / "hydroxy-wg.log"

    def test_not_on_until_the_script_has_tested_the_tunnel(self):
        self.homerelay.ask("on")
        self.homerelay.update("on", self.log)
        self.assertEqual(self.homerelay.words(), ("starting", "STARTING"))
        write_log(self.folder.name, "start: cmd=up", "UP. Whole PC")
        self.homerelay.update("on", self.log)
        self.assertEqual(self.homerelay.words(), ("on", "ON"))

    def test_a_homerelay_that_drops_after_a_good_start_is_not_a_failed_start(self):
        self.homerelay.ask("on")
        write_log(self.folder.name, "start: cmd=up", "UP. Whole PC")
        self.assertEqual(self.homerelay.update("no-homerelay", self.log), "")
        self.assertEqual(self.homerelay.words(), ("bad", "GATEWAY NOT ANSWERING"))

    def test_a_rollback_is_reported(self):
        self.homerelay.ask("on")
        write_log(self.folder.name, "start: cmd=up", "TUNNEL TEST FAILED (no internet)")
        self.assertIn("TEST FAILED", self.homerelay.update("off", self.log))
        self.assertEqual(self.homerelay.words(), ("bad", "DID NOT START"))

    def test_a_stopped_tunnel_is_never_shown_as_off(self):
        self.homerelay.update("stopped", self.log)
        self.assertEqual(self.homerelay.words(), ("bad", "NOT PROTECTED"))
        self.assertTrue(self.homerelay.busy())

    def test_what_was_taken_down_survives_a_restart(self):
        self.homerelay.ask("on")
        self.homerelay.took.add("vpn")
        self.homerelay.save()
        again = wgpc.Tunnel(self.folder.name)
        self.assertEqual((again.want, again.took), ("on", {"vpn"}))


@unittest.skipUnless(SH and ORDINARY_USER and TUNNEL_SCRIPT.is_file(), "runs the Linux tunnel script as an ordinary user")
class TunnelScriptOnLinuxTests(unittest.TestCase):
    def run_script(self, log):
        return subprocess.run([SH, str(TUNNEL_SCRIPT), "status", "10.10.0.1", log], capture_output=True, text=True,
                              timeout=20)

    def test_a_log_outside_var_log_hydroxy_is_refused_before_anything_is_done(self):
        with tempfile.TemporaryDirectory() as folder:
            asked = (str(Path(folder) / "hydroxy-wg.log"), str(Path.home() / "hydroxy-wg.log"), "/var/log/hydroxy",
                     "/var/log/hydroxy/../hydroxy-wg.log", "/var/log/hydroxy/../../etc/passwd", "hydroxy-wg.log")
            for log in asked:
                with self.subTest(log=log):
                    done = self.run_script(log)
                    output = done.stdout + done.stderr
                    self.assertEqual(done.returncode, 2)
                    self.assertIn("refused", output)
            self.assertEqual(os.listdir(folder), [])

    def test_an_allowed_log_gets_as_far_as_the_root_check(self):
        for log in ("/var/log/hydroxy/hydroxy-wg.log", "/dev/null"):
            with self.subTest(log=log):
                done = self.run_script(log)
                output = done.stdout + done.stderr
                self.assertEqual(done.returncode, 1)
                self.assertIn("run as root", output)


@unittest.skipUnless(sys.platform == "win32", "the PC to WireGuard tunnel switch is Windows only")
class SwitchTests(test_startup.WindowBase):
    def setUp(self):
        super().setUp()
        self.view = self.win.view
        self.lockdown = ["Block traffic when the VPN is disconnected: off"]
        tool = mock.patch("hydroxy.vpn.run", side_effect=lambda *a, **k: (True, self.lockdown[0]))
        tool.start()
        self.addCleanup(tool.stop)
        for name in ("askyesno", "showinfo", "showerror"):
            patch = mock.patch(f"hydroxy.home.messagebox.{name}", return_value=True)
            setattr(self, name, patch.start())
            self.addCleanup(patch.stop)
        for target, value in (("hydroxy.wgpc.launch", (True, "ok")), ("hydroxy.tunservice.start", (True, "ok"))):
            patch = mock.patch(target, return_value=value)
            setattr(self, target.split(".")[-1], patch.start())
            self.addCleanup(patch.stop)

    def read_now(self, state):
        self.homerelay_state["state"] = state
        self.pump(lambda: not self.win.busy)
        self.win.read_homerelay()
        self.pump(lambda: not self.win.busy)

    def test_refused_while_the_vpn_kill_switch_is_on(self):
        self.read_now("off")
        self.win.cfg.mullvad_enabled = True
        self.lockdown[0] = "Block traffic when the VPN is disconnected: on"
        self.view.toggle_homerelay()
        self.launch.assert_not_called()

    def show_another_screen(self):
        self.win.show_tab("settings")
        self.win.show_tab("home")
        self.win.update()
        self.view = self.win.view

    def test_the_vpn_and_proxy_are_refused_while_the_tunnel_is_on(self):
        self.read_now("on")
        self.assertTrue(self.win.homerelay_blocks("The VPN app", quiet=True))
        with mock.patch("hydroxy.app.messagebox.showinfo"), mock.patch("hydroxy.actions.run_action") as act:
            self.win.do_action("set_system_proxy_clash")
        act.assert_not_called()

    def test_turning_on_launches_up_and_waits(self):
        self.read_now("off")
        self.view.toggle_homerelay()
        self.assertEqual(self.launch.call_args.args[0], "up")
        self.assertEqual(self.win.homerelay.want, "on")

    def test_turning_off_launches_down_even_with_no_homerelay(self):
        self.read_now("no-homerelay")
        self.view.toggle_homerelay()
        self.assertEqual(self.launch.call_args.args[0], "down")

    def test_refused_while_tun_is_on(self):
        self.read_now("off")
        self.tun_state["state"] = "on"
        self.view.toggle_homerelay()
        self.launch.assert_not_called()

    def test_tun_is_refused_while_the_homerelay_tunnel_is_on(self):
        self.read_now("on")
        self.view.toggle_tun()
        self.start.assert_not_called()

    def test_the_vpn_and_proxy_come_back_only_after_the_tunnel_is_off(self):
        self.read_now("off")
        self.win.data["mullvad"] = "connected"
        ours = f"127.0.0.1:{self.win.cfg.clash_mixed_port}"
        self.win.proxy_state = (True, ours)
        asked = []

        def act(action, *_):
            asked.append(action)
            if action == "clear_system_proxy":
                self.win.proxy_state = (False, "")
            return {"ok": True}

        running = mock.patch.object(type(self.win.core), "running", new_callable=mock.PropertyMock, return_value=True)
        with running, mock.patch("hydroxy.actions.run_action", side_effect=act),                 mock.patch.object(self.win, "_read_proxy"):
            self.view.toggle_homerelay()
            self.read_now("off")        # still starting: nothing handed back, and the proxy still works
            self.assertEqual(asked, ["mullvad_disconnect"])
            with mock.patch("hydroxy.wgpc.outcome", return_value="up"):
                self.read_now("on")     # proven: now the proxy comes off
            took = ["mullvad_disconnect", "clear_system_proxy"]
            self.assertEqual(asked, took)
            self.show_another_screen()
            self.view.toggle_homerelay()
            self.read_now("off")
            self.assertEqual(asked, took + ["mullvad_connect", "set_system_proxy_clash"])


if __name__ == "__main__":
    unittest.main()
