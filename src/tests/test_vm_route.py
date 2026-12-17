"""vm_route: the VM on/off switch. No real VirtualBox calls - vm_route._run is patched."""
import unittest
import unittest.mock
from unittest.mock import patch

from hydroxy import vm_route


class AvailableTests(unittest.TestCase):
    @patch("hydroxy.vm_route._run")
    def test_true_when_nic1_is_nat(self, run):
        run.return_value = 'nic1="nat"\ncableconnected1="on"\n'
        self.assertTrue(vm_route.available())

    @patch("hydroxy.vm_route._run")
    def test_false_when_nic1_is_bridged_or_hostonly(self, run):
        run.return_value = 'nic1="bridged"\n'
        self.assertFalse(vm_route.available())

    @patch("hydroxy.vm_route._run", side_effect=vm_route.VmRouteError("not found"))
    def test_false_when_vm_or_vbox_missing(self, _run):
        self.assertFalse(vm_route.available())


class StatusTests(unittest.TestCase):
    @patch("hydroxy.vm_route._run")
    def test_on(self, run):
        run.return_value = 'nic1="nat"\ncableconnected1="on"\n'
        self.assertEqual(vm_route.status(), "on")

    @patch("hydroxy.vm_route._run")
    def test_off(self, run):
        run.return_value = 'nic1="nat"\ncableconnected1="off"\n'
        self.assertEqual(vm_route.status(), "off")

    @patch("hydroxy.vm_route._run")
    def test_unavailable_when_not_nat(self, run):
        run.return_value = 'nic1="bridged"\ncableconnected1="on"\n'
        self.assertEqual(vm_route.status(), "unavailable")

    @patch("hydroxy.vm_route._run", side_effect=vm_route.VmRouteError("gone"))
    def test_unavailable_when_vm_missing(self, _run):
        self.assertEqual(vm_route.status(), "unavailable")


class ToggleTests(unittest.TestCase):
    @patch("hydroxy.vm_route._run")
    def test_turn_on_sets_link_state_on(self, run):
        run.return_value = 'nic1="nat"\n'  # available() check inside turn_on
        vm_route.turn_on()
        self.assertEqual(run.call_args_list[-1][0][0], ["controlvm", vm_route.VM_NAME, "setlinkstate1", "on"])

    @patch("hydroxy.vm_route._run")
    def test_turn_off_sets_link_state_off(self, run):
        run.return_value = 'nic1="nat"\n'
        vm_route.turn_off()
        self.assertEqual(run.call_args_list[-1][0][0], ["controlvm", vm_route.VM_NAME, "setlinkstate1", "off"])

    @patch("hydroxy.vm_route._run", side_effect=vm_route.VmRouteError("gone"))
    def test_turn_on_is_a_no_op_when_unavailable(self, run):
        vm_route.turn_on()
        run.assert_called_once()  # only the available() probe, never setlinkstate1

    @patch("hydroxy.vm_route._run")
    def test_never_touches_nic2_or_any_other_nic(self, run):
        run.return_value = 'nic1="nat"\n'
        vm_route.turn_on()
        vm_route.turn_off()
        for call in run.call_args_list:
            args = call[0][0]
            self.assertNotIn("--nic2", args)
            self.assertNotIn("bridged", args)
            self.assertNotIn("hostonly", args)


class NoConsoleWindowTests(unittest.TestCase):
    """Hydroxy runs under pythonw (no console). status() is polled every refresh, so a VBoxManage child
    started without CREATE_NO_WINDOW flashes a new terminal window each time."""

    @patch("hydroxy.vm_route._vbox_path", return_value="VBoxManage")
    @patch("hydroxy.vm_route.subprocess.run")
    def test_vboxmanage_runs_without_a_console_window(self, run, _path):
        run.return_value = unittest.mock.Mock(returncode=0, stdout="", stderr="")
        vm_route._run(["showvminfo", "KaliVM"])
        flags = run.call_args.kwargs.get("creationflags", 0)
        self.assertEqual(flags, getattr(__import__("subprocess"), "CREATE_NO_WINDOW", 0))
        if __import__("sys").platform == "win32":
            self.assertTrue(flags & 0x08000000)


if __name__ == "__main__":
    unittest.main()
