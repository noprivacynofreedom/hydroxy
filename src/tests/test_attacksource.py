"""attacksource: the attack-source picker. No real VBoxManage, no real HTTP - vm_route, nic and
the urllib calls are all patched."""
import json
import unittest
from unittest.mock import MagicMock, patch

from hydroxy import attacksource


class HomeModeTests(unittest.TestCase):
    @patch("hydroxy.vm_route.turn_off")
    @patch("hydroxy.vm_route.status", return_value="on")
    def test_home_turns_the_vm_off_when_it_was_on(self, _status, turn_off):
        result = attacksource.set_mode("home")
        turn_off.assert_called_once()
        self.assertEqual(result, {"mode": "home", "vm": "off"})

    @patch("hydroxy.vm_route.turn_off")
    @patch("hydroxy.vm_route.status", return_value="off")
    def test_home_is_a_no_op_when_the_vm_was_already_off(self, _status, turn_off):
        attacksource.set_mode("home")
        turn_off.assert_not_called()


class VmModeTests(unittest.TestCase):
    @patch("hydroxy.vm_route.status", return_value="on")
    @patch("hydroxy.vm_route.turn_on")
    def test_vm_turns_the_cable_on(self, turn_on, _status):
        result = attacksource.set_mode("vm")
        turn_on.assert_called_once()
        self.assertEqual(result, {"mode": "vm", "vm": "on"})


class VmProxyChainModeTests(unittest.TestCase):
    @patch("hydroxy.nic.available", return_value=False)
    def test_refuses_when_nic_is_not_available_on_this_pc(self, _avail):
        with self.assertRaises(attacksource.AttackSourceError):
            attacksource.set_mode("vm_proxy_chain")

    @patch("hydroxy.nic.state", return_value="off")
    @patch("hydroxy.nic.available", return_value=True)
    def test_refuses_rather_than_turning_nic_on_itself(self, _avail, _state):
        with self.assertRaises(attacksource.AttackSourceError) as ctx:
            attacksource.set_mode("vm_proxy_chain")
        self.assertIn("one-time", str(ctx.exception))

    @patch("hydroxy.vm_route.turn_on")
    @patch("hydroxy.vm_route.status", return_value="on")
    @patch("hydroxy.nic.state", return_value="on")
    @patch("hydroxy.nic.available", return_value=True)
    def test_proceeds_when_nic_is_already_on(self, _avail, _state, _status, turn_on):
        result = attacksource.set_mode("vm_proxy_chain")
        turn_on.assert_called_once()
        self.assertEqual(result, {"mode": "vm_proxy_chain", "vm": "on", "nic": "on"})


class SpoofedModeTests(unittest.TestCase):
    @patch("hydroxy.vm_route.turn_on")
    @patch("hydroxy.vm_route.status", return_value="on")
    @patch("hydroxy.nic.state", return_value="on")
    @patch("hydroxy.nic.available", return_value=True)
    def test_refuses_without_a_persona_name(self, _avail, _state, _status, _turn_on):
        with self.assertRaises(attacksource.AttackSourceError):
            attacksource.set_mode("vm_proxy_chain_spoofed")

    @patch("hydroxy.attacksource._post")
    @patch("hydroxy.vm_route.turn_on")
    @patch("hydroxy.vm_route.status", return_value="on")
    @patch("hydroxy.nic.state", return_value="on")
    @patch("hydroxy.nic.available", return_value=True)
    def test_applies_the_named_persona_through_parrhesias_own_api(self, _avail, _state, _status, _turn_on, post):
        post.return_value = {"name": "persona_a", "applied": ["mac_spoof"], "failed": []}
        result = attacksource.set_mode("vm_proxy_chain_spoofed", persona="persona_a")
        post.assert_called_once_with(attacksource.DEFAULT_REDTEAM_URL, "/atlas/persona/apply",
                                      {"name": "persona_a", "operator": "hydroxy"})
        self.assertEqual(result["persona"]["name"], "persona_a")


class PersonasTests(unittest.TestCase):
    @patch("hydroxy.attacksource._get")
    def test_lists_personas_from_parrhesias_own_server(self, get):
        get.return_value = {"personas": ["persona_b", "persona_a"]}
        self.assertEqual(attacksource.personas(), ["persona_a", "persona_b"])

    @patch("urllib.request.urlopen", side_effect=OSError("refused"))
    def test_unreachable_server_raises_a_clear_error(self, _urlopen):
        with self.assertRaises(attacksource.AttackSourceError):
            attacksource.personas()


class CurrentTests(unittest.TestCase):
    @patch("hydroxy.vm_route.status", return_value="on")
    def test_reports_vm_when_the_cable_is_on(self, _status):
        self.assertEqual(attacksource.current(), "vm")

    @patch("hydroxy.vm_route.status", return_value="off")
    def test_reports_home_otherwise(self, _status):
        self.assertEqual(attacksource.current(), "home")


if __name__ == "__main__":
    unittest.main()
