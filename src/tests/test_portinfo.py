"""Open ports: what each is for, grouped by program, and firewall commands that only block from the internet."""
import unittest

from hydroxy import portinfo


def row(port, proto, process, flagged=True):
    return {"port": port, "proto": proto, "process": process, "flagged": flagged, "address": "0.0.0.0"}


class PortInfoTests(unittest.TestCase):
    def test_known_ports_get_plain_words(self):
        self.assertIn("mDNS", portinfo.describe("svchost.exe", 5353).what)
        self.assertEqual(portinfo.describe("System", 445).verdict, portinfo.CLOSE)
        self.assertEqual(portinfo.describe("mystery.exe", 1234).verdict, portinfo.UNKNOWN)

    def test_ports_are_grouped_by_program_with_the_worst_first(self):
        groups = portinfo.grouped([row(5353, "UDP", "svchost.exe"), row(3702, "UDP", "svchost.exe"),
                                   row(445, "TCP", "System"), row(135, "TCP", "svchost.exe", flagged=False)])
        self.assertEqual([g.program for g in groups], ["System", "svchost.exe"])
        self.assertEqual(len(groups[1].ports), 3)
        self.assertEqual(len(groups[1].open_wide), 2)

    def test_limit_blocks_only_from_the_internet_and_one_group_undoes_it(self):
        groups = portinfo.grouped([row(2179, "TCP", "vmms.exe"), row(135, "TCP", "svchost.exe", flagged=False)])
        lines = portinfo.limit_script(groups)
        self.assertEqual(len(lines), 1)
        self.assertIn("-RemoteAddress Internet", lines[0])
        self.assertIn("-Action Block", lines[0])
        self.assertIn(portinfo.GROUP, lines[0])
        self.assertIn(portinfo.GROUP, portinfo.undo_script()[0])

    def test_odd_program_names_cannot_break_the_command(self):
        groups = portinfo.grouped([row(9999, "TCP", "evil'; Remove-Item C:\\ -Recurse; '.exe")])
        line = portinfo.limit_script(groups)[0]
        self.assertEqual(line.count("'"), 4)        # only the command's own quotes: the name cannot end one
        self.assertNotIn(";", line)


if __name__ == "__main__":
    unittest.main()
