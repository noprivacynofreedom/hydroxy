import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hydroxy import chainmode, mullvadlist

KEY_A, KEY_B = "A" * 43 + "=", "B" * 43 + "="


def relay(name, ip, key, port, provider="hostA", **extra):
    return {"hostname": name, "ipv4_addr_in": ip, "pubkey": key, "multihop_port": port, "provider": provider,
            "owned": False, "city_name": "City", "country_name": "Country", "active": True, **extra}


class ListTests(unittest.TestCase):
    def test_parse_keeps_only_usable_active_servers(self):
        data = [relay("xx-aaa-wg-001", "203.0.113.3", KEY_A, 3214),
                relay("xx-bbb-wg-002", "203.0.113.4", KEY_B, 3307, provider="hostB"),
                relay("au-off-wg-001", "203.0.113.5", KEY_A, 3001, active=False),
                relay("bad name", "203.0.113.6", KEY_A, 3002),
                relay("au-v6x-wg-001", "2001:db8::1", KEY_A, 3003),
                relay("au-key-wg-001", "203.0.113.7", "short", 3004),
                relay("au-prt-wg-001", "203.0.113.8", KEY_A, "3005"),
                "not a dict"]
        self.assertEqual([s.hostname for s in mullvadlist.parse(data)], ["xx-aaa-wg-001", "xx-bbb-wg-002"])
        self.assertEqual(mullvadlist.parse({"not": "a list"}), [])

    def test_multihop_uses_the_entry_address_and_the_exits_port_and_key(self):
        entry, exit_ = mullvadlist.parse([relay("xx-aaa-wg-001", "203.0.113.3", KEY_A, 3214),
                                          relay("xx-bbb-wg-002", "203.0.113.4", KEY_B, 3307, provider="hostB")])
        self.assertEqual(mullvadlist.endpoint(exit_, entry), (KEY_B, "203.0.113.3", 3307))
        self.assertEqual(mullvadlist.endpoint(exit_), (KEY_B, "203.0.113.4", 51820))
        self.assertEqual(mullvadlist.endpoint(exit_, exit_), (KEY_B, "203.0.113.4", 51820))
        self.assertTrue(mullvadlist.different_hosts(entry, exit_))
        self.assertFalse(mullvadlist.different_hosts(entry, exit_._replace(hostname="x", provider=entry.provider)))


class ServerPlanTests(unittest.TestCase):
    def steps(self):
        return chainmode.plan("nested", "homerelay@192.0.2.10", "ubuntu@203.0.113.5", None,
                              server=(KEY_B, "203.0.113.3", 3307))["steps"]

    def test_relay_allows_both_before_the_switch_and_narrows_only_after_a_pass(self):
        steps = self.steps()
        titles = [s["title"] for s in steps]
        widen = next(i for i, t in enumerate(titles) if t.startswith("Relay: allow the new and the old"))
        start = next(i for i, t in enumerate(titles) if t.startswith("Gateway: start Mullvad on the new"))
        self.assertLess(widen, start)
        self.assertIn("{ENDPOINT} {OLD_ENDPOINT}", steps[widen]["argv"][-1])
        narrow = next(s for s in steps if s["title"].startswith("Relay: allow only the new"))
        self.assertEqual(narrow["only_if"], "ok")
        self.assertNotIn("OLD_ENDPOINT", narrow["argv"][-1])
        undo = next(s for s in steps if s.get("only_if") == "failed")
        self.assertIn("undo-server", undo["argv"][-1])
        self.assertIn(f"server {KEY_B} 203.0.113.3 3307", " ".join(s["argv"][-1] for s in steps if s["argv"]))

    def test_refuses_a_bad_server(self):
        for server in (("bad key", "203.0.113.3", 3307), (KEY_B, "not an ip", 3307), (KEY_B, "203.0.113.3", 0)):
            with self.assertRaises(ValueError):
                chainmode.plan("nested", "homerelay@192.0.2.10", "ubuntu@203.0.113.5", None, server=server)


class RunnerUndoTests(unittest.TestCase):
    def run_plan(self, codes):
        """Run RUNNER with each step a fake command; codes[title] is its exit code."""
        ran = []

        def fake_run(argv, *a, **k):
            title = argv[0]
            ran.append(title)
            if title.startswith("read"):
                return mock.Mock(stdout="203.0.113.9 51820\n" if title == "read old" else "203.0.113.3 3307\n",
                                 stderr="", returncode=0)
            return mock.Mock(returncode=codes.get(title, 0))
        steps = [{"title": "read old", "capture": True, "argv": ["read old"]},
                 {"title": "set", "argv": ["set"]},
                 {"title": "read new", "capture": True, "argv": ["read new"]},
                 {"title": "widen", "argv": ["widen", "{ENDPOINT} {OLD_ENDPOINT}"]},
                 {"title": "check", "argv": ["check"], "stop_on_fail": False},
                 {"title": "narrow", "argv": ["narrow"], "only_if": "ok"},
                 {"title": "undo", "argv": ["undo"], "only_if": "failed"}]
        with tempfile.TemporaryDirectory() as folder:
            plan = Path(folder) / "plan.json"
            plan.write_text(json.dumps({"steps": steps}), encoding="utf-8")
            said = io.StringIO()
            with mock.patch.object(sys, "argv", ["runner", str(plan)]), mock.patch("builtins.input", return_value=""), \
                    mock.patch("subprocess.run", side_effect=fake_run), contextlib.redirect_stdout(said):
                exec(compile(chainmode.RUNNER, "runner", "exec"), {"__name__": "__main__"})
        return ran, said.getvalue()

    def test_a_pass_narrows_the_relay_and_never_undoes(self):
        ran, said = self.run_plan({})
        self.assertIn("narrow", ran)
        self.assertNotIn("undo", ran)
        self.assertIn("RESULT: PASS", said)

    def test_a_failed_check_undoes_and_leaves_the_relay_open_to_the_old_server(self):
        ran, said = self.run_plan({"check": 1})
        self.assertIn("undo", ran)
        self.assertNotIn("narrow", ran)
        self.assertIn("RESULT: FAIL", said)

    def test_a_failed_step_skips_the_rest_but_still_undoes(self):
        ran, _ = self.run_plan({"widen": 1})
        self.assertNotIn("check", ran)
        self.assertEqual(ran[-1], "undo")


class WindowTests(unittest.TestCase):
    def test_the_chain_window_opens_with_the_server_pickers(self):
        import tkinter as tk
        import types
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no display: {exc}")
        self.addCleanup(root.destroy)
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        root.cfg = types.SimpleNamespace(data_dir=folder, gateway_user="", gateway_host="192.0.2.10", relay_hop="")
        root.footer = tk.Label(root)
        chainmode.open_window(root)
        root.update()
        window = next(c for c in root.winfo_children() if isinstance(c, tk.Toplevel))
        texts = []

        def walk(widget):
            for child in widget.winfo_children():
                try:
                    texts.append(child.cget("text"))
                except tk.TclError:
                    pass
                walk(child)
        walk(window)
        self.assertIn("Load servers", texts)
        self.assertIn("Mullvad entry and exit", texts)


BASH = shutil.which("bash")


@unittest.skipUnless(BASH, "needs bash")
class GatewayServerScriptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "etc" / "wireguard").mkdir(parents=True)
        self.conf = self.root / "etc" / "wireguard" / "mv0.conf"
        self.conf.write_text(f"[Interface]\nPrivateKey = {'P' * 43}=\nAddress = 10.1.2.3/32\n\n[Peer]\n"
                             f"PublicKey = {KEY_A}\nEndpoint = 203.0.113.9:51820\n", newline="\n")
        (self.root / "etc" / "doxy-mv-endpoint").write_text("203.0.113.9 51820\n", newline="\n")
        self.script = self.root / "homerelay.sh"
        self.script.write_text(chainmode.HOME_SCRIPT, newline="\n")

    def run_script(self, *args):
        env = {**os.environ, "HYDROXY_ROOT": self.root.as_posix()}
        return subprocess.run([BASH, self.script.as_posix(), *args], capture_output=True, text=True, env=env)

    def test_server_switches_and_undo_puts_the_old_one_back(self):
        self.assertEqual(self.run_script("server", KEY_B, "203.0.113.3", "3307").returncode, 0)
        text = self.conf.read_text()
        self.assertIn("Endpoint = 203.0.113.3:3307", text)
        self.assertIn(f"PublicKey = {KEY_B}", text)
        self.assertIn("PrivateKey = " + "P" * 43, text)
        self.assertEqual(self.run_script("endpoint").stdout.strip(), "203.0.113.3 3307")
        self.assertEqual(self.run_script("undo-server").returncode, 0)
        self.assertIn("Endpoint = 203.0.113.9:51820", self.conf.read_text())
        self.assertEqual((self.root / "etc" / "doxy-mv-endpoint").read_text().strip(), "203.0.113.9 51820")

    def test_server_refuses_bad_values_and_changes_nothing(self):
        before = self.conf.read_text()
        for args in (("bad", "203.0.113.3", "3307"), (KEY_B, "203.0.113.x", "3307"), (KEY_B, "203.0.113.3", "70000x")):
            self.assertNotEqual(self.run_script("server", *args).returncode, 0)
        self.assertEqual(self.conf.read_text(), before)


if __name__ == "__main__":
    unittest.main()
