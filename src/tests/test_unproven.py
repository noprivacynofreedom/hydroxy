"""Amber lightning: a step reached over a link nobody has checked is shown, not left quiet."""
import unittest

from hydroxy import mapcard
from hydroxy.scene import Link, Node


class UnprovenTests(unittest.TestCase):
    def test_an_unchecked_step_is_named_and_a_checked_one_is_not(self):
        nodes = [Node("pc", "pc", "This PC", "", "ok"), Node("hop0", "hop", "Gateway", "on", "ok"),
                 Node("net", "net", "Internet", "", "ok")]
        links = [Link("pc", "hop0", "proxy", "ok", tag="NOT PROVEN", tag_state="unknown", lock=""),
                 Link("hop0", "net", "proxy", "ok", tag="EXIT", tag_state="hidden", lock="locked")]
        self.assertEqual(mapcard.unproven_nodes(nodes, links), ["hop0"])
        links[0] = Link("pc", "hop0", "proxy", "ok", tag="SEALED", tag_state="hidden", lock="locked")
        self.assertEqual(mapcard.unproven_nodes(nodes, links), [])

    def test_a_switched_off_link_is_not_flagged(self):
        nodes = [Node("pc", "pc", "This PC", "", "ok"), Node("hop0", "hop", "Gateway", "", "off")]
        links = [Link("pc", "hop0", "proxy", "off", tag="", tag_state="unknown", lock="")]
        self.assertEqual(mapcard.unproven_nodes(nodes, links), [])


if __name__ == "__main__":
    unittest.main()
