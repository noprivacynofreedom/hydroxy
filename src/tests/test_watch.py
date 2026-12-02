"""Router exposure check, the kill switch on the map, and the quiet timed leak test."""
import tempfile
import unittest
from unittest import mock

from proxy_gui import exposure, hoptest, layouts, routercheck
from tests import test_home
from tests.test_tun_map import tun

DESCRIPTION = """<root xmlns="urn:schemas-upnp-org:device-1-0"><device><serviceList><service>
<serviceType>urn:schemas-upnp-org:service:WANIPConnection:1</serviceType><controlURL>/ctl/IPConn</controlURL>
</service></serviceList></device></root>"""


def answer(proto="TCP", ext="3306", to="192.168.1.69", internal="3306", on="1"):
    return ('<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><u:GetGenericPortMappingEntryResponse '
            'xmlns:u="x"><NewExternalPort>%s</NewExternalPort><NewProtocol>%s</NewProtocol><NewInternalPort>%s</NewInternalPort>'
            '<NewInternalClient>%s</NewInternalClient><NewEnabled>%s</NewEnabled><NewPortMappingDescription>db'
            '</NewPortMappingDescription></u:GetGenericPortMappingEntryResponse></s:Body></s:Envelope>'
            % (ext, proto, internal, to, on))


class RouterParseTests(unittest.TestCase):
    def test_only_private_http_addresses_are_ever_contacted(self):
        self.assertTrue(routercheck.private_url("http://192.168.1.254:37215/rootDesc.xml"))
        for bad in ("http://8.8.8.8/x", "https://192.168.1.1/x", "http://router.example.com/x", "file:///c:/x", ""):
            self.assertFalse(routercheck.private_url(bad), bad)
        self.assertEqual(routercheck.parse_location("HTTP/1.1 200 OK\r\nLOCATION: http://8.8.8.8/d.xml\r\n"), "")
        self.assertEqual(routercheck.parse_location("HTTP/1.1 200 OK\r\nLocation: http://192.168.1.254:80/d.xml\r\n"),
                         "http://192.168.1.254:80/d.xml")

    def test_control_url_comes_from_the_wan_service_and_stays_on_the_router(self):
        url, kind = routercheck.parse_control(DESCRIPTION, "http://192.168.1.254:80/d.xml")
        self.assertEqual((url, kind), ("http://192.168.1.254:80/ctl/IPConn", "urn:schemas-upnp-org:service:WANIPConnection:1"))
        hostile = DESCRIPTION.replace("/ctl/IPConn", "http://8.8.8.8/steal")
        self.assertEqual(routercheck.parse_control(hostile, "http://192.168.1.254:80/d.xml"), ("", ""))
        self.assertEqual(routercheck.parse_control("<broken", "http://192.168.1.254/"), ("", ""))

    def test_a_mapping_is_read_and_an_error_answer_is_not(self):
        got = routercheck.parse_mapping(answer())
        self.assertEqual((got["proto"], got["external"], got["to"], got["on"]), ("TCP", "3306", "192.168.1.69", True))
        self.assertEqual(routercheck.parse_mapping("<s:Envelope xmlns:s='x'><s:Body><s:Fault/></s:Body></s:Envelope>"), {})
        self.assertEqual(routercheck.parse_mapping("not xml"), {})

    def test_reading_stops_at_the_first_error_answer(self):
        replies = [DESCRIPTION, answer(), answer(ext="25565", internal="25565"), "error"]
        seen = []

        def fetch(url, data=None, headers=None, timeout=4.0):
            seen.append(url)
            return replies.pop(0)
        entries, reason = routercheck.read_mappings(fetch=fetch, find=lambda: "http://192.168.1.254:80/d.xml")
        self.assertEqual([e["external"] for e in entries], ["3306", "25565"])
        self.assertEqual(reason, "")
        self.assertTrue(all(u.startswith("http://192.168.1.254") for u in seen))

    def test_no_answer_is_not_a_failure(self):
        entries, reason = routercheck.read_mappings(fetch=lambda *a, **k: "", find=lambda: "")
        self.assertIsNone(entries)
        self.assertEqual(routercheck.judge(entries, reason, [])[0].status, "info")


class RouterJudgeTests(unittest.TestCase):
    def entry(self, **k):
        return routercheck.parse_mapping(answer(**k))

    def test_a_forward_you_did_not_accept_fails_and_an_accepted_one_passes(self):
        e = self.entry()
        self.assertEqual(routercheck.judge([e], "", [])[0].status, "fail")
        self.assertEqual(routercheck.judge([e], "", [routercheck.key(e)])[0].status, "ok")
        self.assertEqual(routercheck.judge([], "", [])[0].status, "ok")
        off = self.entry(on="0")
        self.assertEqual(routercheck.judge([off], "", [])[0].status, "ok")      # a switched-off forward exposes nothing

    def test_the_result_says_what_it_cannot_see(self):
        self.assertIn("Firewall", routercheck.judge([], "", [])[1].title)

    def test_accepted_list_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            e = self.entry()
            routercheck.save(folder, [e])
            self.assertEqual(routercheck.load(folder), [routercheck.key(e)])
            self.assertEqual(routercheck.load(folder + "-missing"), [])


class MapTests(unittest.TestCase):
    def test_kill_switch_is_named_when_on_and_flagged_when_not_confirmed(self):
        on = layouts.tun_live(tun("on"), ["PI-WARP"], {})[1]
        self.assertTrue(any("KILL SWITCH ON" in link.tag for link in on))
        unsure = layouts.tun_live(tun("unknown"), ["PI-WARP"], {})[1]
        self.assertTrue(any("KILL SWITCH UNSURE" in link.tag for link in unsure))

    def test_a_router_failure_does_not_paint_the_exit_as_a_leak(self):
        facts = exposure.Facts(True, False, True, "on", leaks=(("Port forwards (UPnP)", "fail", "x"),))
        self.assertNotIn("LEAK FOUND", exposure.link_tags(facts)["exit"][0])
        facts = exposure.Facts(True, False, True, "on", leaks=(("UDP / WebRTC leak", "fail", "x"),))
        self.assertIn("LEAK FOUND", exposure.link_tags(facts)["exit"][0])

    def test_a_new_run_replaces_the_same_test_only(self):
        a, b = hoptest.Result("This PC", "UDP", "fail", "x"), hoptest.Result("This PC", "DNS", "ok", "y")
        merged = hoptest.merge([a, b], [hoptest.Result("This PC", "UDP", "ok", "fixed")])
        self.assertEqual([(r.title, r.status) for r in merged], [("DNS", "ok"), ("UDP", "ok")])


class TimerTests(test_home.DashboardTests):
    def test_the_quiet_test_runs_only_with_a_known_exit_and_not_while_playing(self):
        win = self.win
        with mock.patch.object(win, "after"), mock.patch.object(win, "_run") as run:
            win.lite, win.live.ip = False, {"ip": "203.0.113.5"}
            win._auto_leak_tick()
            self.assertEqual(run.call_count, 1)
            win.lite = True
            win._auto_leak_tick()
            win.lite, win.live.ip = False, {}
            win._auto_leak_tick()
            self.assertEqual(run.call_count, 1)

    def test_a_failed_quiet_test_reaches_the_map_facts(self):
        win = self.win
        with mock.patch.object(win, "render"):
            win.merge_hop_results([hoptest.Result("This PC", "UDP / WebRTC leak", "fail", "leaks")])
        self.assertEqual(win.hop_leaks[0][0], "UDP / WebRTC leak")


if __name__ == "__main__":
    unittest.main()
