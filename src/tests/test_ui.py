import unittest

from hydroxy import ui


class DesktopDpiTests(unittest.TestCase):
    def test_a_positive_number_is_the_desktop_dpi(self):
        self.assertEqual([ui.desktop_dpi(resource) for resource in ("96", "192", "144.0")], [96.0, 192.0, 144.0])

    def test_anything_else_is_an_unscaled_desktop(self):
        for resource in ("", None, "garbage", "0", "-96", "inf", "nan"):
            with self.subTest(resource=resource):
                self.assertEqual(ui.desktop_dpi(resource), 96.0)


if __name__ == "__main__":
    unittest.main()
