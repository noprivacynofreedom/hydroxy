import io
import json
import unittest
from datetime import datetime, timezone

from hydroxy import updater


class UpdaterTests(unittest.TestCase):
    def test_reads_the_newest_commit_date_and_title(self):
        body = json.dumps({"commit": {"committer": {"date": "2026-12-14T05:43:50Z"},
                                      "message": "Fix a thing\n\nlonger words"}}).encode()
        asked = []

        def opener(request, timeout):
            asked.append(request.full_url)
            return io.BytesIO(body)
        when, title = updater.latest(opener)
        self.assertEqual(when, datetime(2026, 12, 14, 5, 43, 50, tzinfo=timezone.utc))
        self.assertEqual(title, "Fix a thing")
        self.assertEqual(asked, [updater.API])

    def test_verdict(self):
        new = datetime(2026, 12, 14, tzinfo=timezone.utc)
        old = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.assertTrue(updater.verdict(new, old)[0])
        self.assertFalse(updater.verdict(old, new)[0])
        self.assertIn("git pull", updater.verdict(new, None)[1])

    def test_the_tip_says_it_asks_only_when_pressed_and_installs_nothing(self):
        self.assertIn("only when pressed", updater.TIP)
        self.assertIn("installs nothing", updater.TIP)

    def test_a_source_copy_has_no_build_date(self):
        self.assertIsNone(updater.built_at())


class TunRowTests(unittest.TestCase):
    def test_the_tun_row_offers_install_update_or_nothing(self):
        from hydroxy import editor
        build = object()
        self.assertEqual(editor.tun_update_words(False, build, False)[1], "install")
        self.assertEqual(editor.tun_update_words(True, build, True)[1], "update")
        self.assertIsNone(editor.tun_update_words(True, build, False)[1])
        self.assertIsNone(editor.tun_update_words(True, None, True)[1])


from tests import test_startup  # noqa: E402


class SettingsCardTests(test_startup.WindowBase):
    def test_settings_shows_the_button_with_its_words_under_it(self):
        self.win.show_tab("settings")
        self.win.update()
        texts = []

        def walk(widget):
            for child in widget.winfo_children():
                try:
                    texts.append(child.cget("text"))
                except Exception:
                    pass
                walk(child)
        walk(self.win)
        self.assertIn("Check for updates", texts)
        self.assertIn(updater.TIP, texts)


if __name__ == "__main__":
    unittest.main()
