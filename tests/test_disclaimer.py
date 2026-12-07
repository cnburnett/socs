import subprocess
import sys
import unittest

from socs import DISCLAIMER
from socs.serve import PAGE


class DisclaimerTests(unittest.TestCase):
    def test_web_page_shows_it(self):
        self.assertIn(DISCLAIMER, PAGE)
        self.assertNotIn("__DISCLAIMER__", PAGE)

    def test_terminal_prints_it_to_stderr(self):
        r = subprocess.run([sys.executable, "-m", "socs", "check"], capture_output=True, text=True)
        self.assertIn(DISCLAIMER, r.stderr)
        self.assertNotIn(DISCLAIMER, r.stdout)


if __name__ == "__main__":
    unittest.main()
