import sys
import unittest

from hydroxy import system


class RunTests(unittest.TestCase):
    def test_output_that_is_not_utf_8_is_read_with_the_bad_bytes_replaced(self):
        program = "import sys; sys.stdout.buffer.write(b'caf\\xff')"
        self.assertEqual(system._run([sys.executable, "-c", program]), "caf\ufffd")


if __name__ == "__main__":
    unittest.main()
