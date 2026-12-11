import unittest

from hydroxy import home, livechain, scene, ui, vpn
from tests import test_startup, test_vpn


class DesktopDpiTests(unittest.TestCase):
    def test_a_positive_number_is_the_desktop_dpi(self):
        self.assertEqual([ui.desktop_dpi(resource) for resource in ("96", "192", "144.0")], [96.0, 192.0, 144.0])

    def test_anything_else_is_an_unscaled_desktop(self):
        for resource in ("", None, "garbage", "0", "-96", "inf", "nan"):
            with self.subTest(resource=resource):
                self.assertEqual(ui.desktop_dpi(resource), 96.0)


class MonoFamilyTests(unittest.TestCase):
    def test_each_system_gets_the_monospace_family_it_has(self):
        self.assertEqual(ui.mono_family("win32"), "Consolas")
        self.assertEqual(ui.mono_family("linux"), "DejaVu Sans Mono")

    def test_every_monospace_font_of_the_window_is_made_of_it(self):
        for family in (ui.MONO[0], ui.MONO_BOLD[0], scene.LABEL[0], scene.VALUE[0]):
            self.assertEqual(family, ui.mono_family())

    def test_the_monospace_fonts_set_by_the_other_screens_are_made_of_it_too(self):
        for family in (home.FONT_MONO[0], livechain.MONO[0], livechain.MONO_S[0], livechain.MONO_T[0]):
            self.assertEqual(family, ui.mono_family())


class WindowFontTests(test_startup.WindowBase):
    def family(self, widget):
        return self.win.tk.splitlist(widget.cget("font"))[0]

    def labels(self):
        found, waiting = [], [self.win.inner]
        while waiting:
            widget = waiting.pop()
            waiting += widget.winfo_children()
            if widget.winfo_class() == "Label":
                found.append(widget)
        return found

    def test_the_core_log_is_set_in_it(self):
        self.win.show_tab("core")
        self.assertEqual(self.family(self.win.core_log), ui.mono_family())

    def test_the_vpn_route_line_is_set_in_it(self):
        self.win.extra["vpn"] = vpn.read_state(test_vpn.fake_run)
        self.win.show_tab("vpn")
        route_line = next(w for w in self.labels() if str(w.cget("text")).startswith("Route locations"))
        self.assertEqual(self.family(route_line), ui.mono_family())


if __name__ == "__main__":
    unittest.main()
