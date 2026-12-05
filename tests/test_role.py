"""Tests for the job title / classification search. Run: .venv/bin/python -m unittest tests.test_role -v"""
import shutil
import tempfile
import unittest

from socs import role, serve
from socs.db import connect
from tests.common import build


class RoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.con = connect(build(cls.tmp))

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_exact_title_lists_the_people_who_hold_it(self):
        a = role.answer(self.con, "analyst")
        self.assertIn("(job title)", a)
        self.assertIn("Taylor Brooks", a)
        self.assertIn("Devon Shaw", a)
        self.assertNotIn("VACANT", a)                         # a vacancy is not a person
        self.assertNotIn("Alex Rivera", a)
        self.assertIn("Taylor Brooks  -  Analyst (Band 2)  -  ", a)

    def test_classification_with_or_without_a_space_and_in_any_case(self):
        for q in ("Band 4", "band4", "BAND 4"):
            a = role.answer(self.con, q)
            self.assertIn("(classification)", a, q)
            self.assertIn("Alex Rivera", a, q)
            self.assertNotIn("Taylor Brooks", a, q)

    def test_part_of_a_title_lists_the_matching_titles_and_all_lists_everyone(self):
        a = role.answer(self.con, "director")
        self.assertIn("Be more specific", a)
        self.assertIn("Director, Alpha Branch", a)
        every = role.answer(self.con, "director", show_all=True)
        self.assertIn("Alex Rivera", every)
        self.assertIn("Jordan Ellis", every)
        self.assertNotIn("Taylor Brooks", every)

    def test_words_must_match_within_one_field(self):
        self.assertEqual(role.find_roles(self.con, "analyst band"), [])      # title and class are not mixed

    def test_no_match_and_too_short(self):
        self.assertIn("No job title or classification matches", role.answer(self.con, "zzzz"))
        self.assertEqual(role.find_roles(self.con, "a"), [])

    def test_web_search_offers_roles_and_shows_them(self):
        r = serve.search(self.con, "analyst")
        self.assertEqual(r["best"]["kind"], "role")
        self.assertIn("Taylor Brooks", serve.person_text(self.con, r["best"]["kind"], r["best"]["id"], "where"))
        r = serve.search(self.con, "director")
        kinds = {m["kind"] for m in r["matches"]}
        self.assertIn("role", kinds)
        self.assertIsNone(r["best"])
        every = next(m for m in r["matches"] if m["id"].startswith("q:"))
        self.assertIn("Jordan Ellis", serve.person_text(self.con, "role", every["id"], "where"))

    def test_a_name_still_wins_over_roles(self):
        self.assertEqual(serve.search(self.con, "s okafor")["best"]["name"], "Sam Okafor")


if __name__ == "__main__":
    unittest.main()
