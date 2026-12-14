import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("make_release", ROOT / "tools" / "make_release.py")
make_release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(make_release)


class PrivateWordsTests(unittest.TestCase):
    SAVED = {
        "config.json": json.dumps({"nickname": "someone-at-home"}),
        "data/profiles.json": json.dumps({"hops": [{"name": "Relay", "server": "relay.example"}]}),
        "data/routing.json": json.dumps({"servers": [{"name": "Far", "server": "far.example"}]}),
        "data/exit.json": json.dumps({"ip": "5.6.7.8"}),
        "data/release-private-words.txt": "my-own-word",
    }
    PRIVATE = {"someone-at-home", "relay.example", "far.example", "5.6.7.8", "my-own-word"}

    def saved(self, root, files):
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def test_what_the_unpacked_app_saved_is_private(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.saved(root, self.SAVED)
            words = make_release.private_words(root)
        self.assertLessEqual(self.PRIVATE, words)

    def test_what_a_checkout_running_from_source_saved_is_private(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            self.saved(root / "src", self.SAVED)
            words = make_release.private_words(root)
        self.assertLessEqual(self.PRIVATE, words)


if __name__ == "__main__":
    unittest.main()
