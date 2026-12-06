"""The roster PDF is optional: without poppler's pdftotext the tool says so instead of crashing."""
import os
import tempfile
import unittest
from unittest import mock

from socs import extract


class MissingPdftotextTests(unittest.TestCase):
    def test_a_missing_pdftotext_gives_a_clear_error(self):
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f, mock.patch.dict(os.environ, {"PATH": ""}):
            with self.assertRaises(extract.RosterUnavailable) as cm:
                extract.load_roster(f.name)
        self.assertIn("pdftotext", str(cm.exception))
        self.assertIn("poppler", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
