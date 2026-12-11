import unittest

from hydroxy import scene, ui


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


if __name__ == "__main__":
    unittest.main()
