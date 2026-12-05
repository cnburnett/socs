"""Tests for `socs where`. Run: .venv/bin/python -m unittest tests.test_where -v

The matching tests need no database. The answer tests load the synthetic charts in tests/synth.py (invented people).
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from socs import where
from socs.db import connect
from tests.common import build

class MatchingTests(unittest.TestCase):
    def test_tokens_ignore_accents_punctuation_and_parentheses(self):
        self.assertEqual(where.tokens("Mei (Lin) Tan"), ["mei", "tan"])
        self.assertEqual(where.tokens("René O'Brien"), ["rene", "o", "brien"])

    def test_comma_form_reads_last_name_first(self):
        self.assertEqual(where.query_tokens("Smith, Jane"), ["jane", "smith"])
        self.assertEqual(where.query_tokens("Okafor, S"), ["s", "okafor"])

    def test_two_words_are_first_then_last_name(self):
        name = where.tokens("Sam Okafor")
        self.assertEqual(where.score(where.tokens("sam okafor"), name)[0], 3)
        self.assertEqual(where.score(where.tokens("sam o"), name)[0], 2)          # Sam O-something
        self.assertEqual(where.score(where.tokens("s okafor"), name)[0], 2)      # S-something Okafor
        self.assertEqual(where.score(where.tokens("s o"), name)[0], 2)
        # the same words in the other order are not a match: "sam o" does not mean "O... Sam"
        self.assertEqual(where.score(where.tokens("sam o"), where.tokens("Olive Sam"))[0], 0)
        self.assertEqual(where.score(where.tokens("okafor sam"), name)[0], 0)

    def test_middle_names_are_optional_but_must_fit_if_given(self):
        name = where.tokens("Drew N Hartley")
        self.assertEqual(where.score(where.tokens("drew hartley"), name)[0], 3)
        self.assertEqual(where.score(where.tokens("drew n hartley"), name)[0], 3)
        self.assertEqual(where.score(where.tokens("drew h"), name)[0], 2)
        self.assertEqual(where.score(where.tokens("drew x hartley"), name)[0], 0)

    def test_surname_of_several_words(self):
        self.assertGreater(where.score(where.tokens("noel van"), where.tokens("Noel Van Horn"))[0], 0)
        self.assertEqual(where.score(where.tokens("noel horn"), where.tokens("Noel Van Horn"))[0], 3)

    def test_one_word_matches_either_name_but_needs_two_letters(self):
        name = where.tokens("Sam Okafor")
        self.assertGreater(where.score(["okafor"], name)[0], 0)
        self.assertGreater(where.score(["sam"], name)[0], 0)
        self.assertEqual(where.score(["s"], name)[0], 0)

    def test_prefix_and_typo_tiers(self):
        self.assertEqual(where.score(where.tokens("smit"), where.tokens("Jane Smithson"))[0], 2)
        self.assertEqual(where.score(where.tokens("Jan Smithsen"), where.tokens("Jane Smithson"))[0], 1)
        self.assertEqual(where.score(where.tokens("John Doe"), where.tokens("Jane Smithson"))[0], 0)

    def test_every_query_word_must_match(self):
        self.assertEqual(where.score(where.tokens("Jane Brown"), where.tokens("Jane Smithson"))[0], 0)


class AnswerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.con = connect(build(cls.tmp, stale_before="2026-10-15"))
        cls.con.execute("INSERT INTO batches(loaded_at, source) VALUES ('2026-05-12T00:00:00', 'roster')")
        cls.con.execute("INSERT INTO roster_entries(batch_id, name, name_key, division, branch, supervisor, supervisor_key, as_of_date)"
                        " VALUES (last_insert_rowid(), 'Brook Nowhere', 'brook nowhere', 'Division Nine', 'Old Branch', 'Dana Cho', 'dana cho', '2026-05-12')")

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def ask(self, q, **kw):
        return where.answer(self.con, q, **kw)

    def test_last_name_first_without_a_comma(self):
        for q in ("rivera a", "Rivera Al...", "rivera alex"):
            self.assertTrue(self.ask(q).startswith("Alex Rivera"), q)

    def test_a_full_answer(self):
        a = self.ask("Sam Okafor")
        self.assertIn("position 100002", a)
        self.assertIn("Where:     Division One > Alpha Branch", a)
        self.assertIn("Reports to: Alex Rivera", a)
        self.assertIn("Chain:     Sam Okafor > Alex Rivera > Dana Cho", a)
        self.assertIn("d1_alpha.pdf", a)

    def test_direct_reports_are_listed(self):
        self.assertIn("Direct reports (4): Sam Okafor, Priya Nair, VACANT, Lee Tran", self.ask("alex rivera"))

    def test_typo_and_reversed_order_find_the_same_person(self):
        for q in ("Sam Okafur", "Okafor, Sam", "okafor sam"):
            self.assertIn("position 100002", self.ask(q), q)

    def test_last_name_with_several_people_lists_candidates(self):
        a = self.ask("lin")
        self.assertIn("2 people match", a)
        self.assertIn("Casey Lin", a)
        self.assertIn("Jamie Lin", a)

    def test_unique_last_name_gives_the_answer(self):
        self.assertIn("position 100002", self.ask("okafor"))

    def test_on_leave_person_chain_starts_with_their_own_name(self):
        a = self.ask("Lee Tran")
        self.assertIn("on leave", a)
        self.assertIn("Chain:     Lee Tran >", a)
        self.assertNotIn("Chain:     VACANT", a)

    def test_temporary_assignment_shows_status_and_under_review(self):
        a = self.ask("Priya Nair")
        self.assertIn("temporary assignment (TA)", a)
        self.assertIn("position under review", a)

    def test_roster_only_person(self):
        a = self.ask("Brook Nowhere")
        self.assertIn("Not on any current chart", a)
        self.assertIn("Division Nine / Old Branch", a)

    def test_no_match(self):
        a = self.ask("John Doe")
        self.assertIn("No one matches", a)
        self.assertIn("first name then last name", a)

    def test_first_name_and_last_initial_only_returns_that_first_name(self):
        a = self.ask("sam o")
        self.assertIn("Sam Okafor", a)
        self.assertNotIn("Priya", a)

    def test_first_initial_and_last_name(self):
        a = self.ask("s okafor")
        self.assertIn("Sam Okafor", a)
        self.assertIn("position 100002", a)

    def test_initials_for_both_names_list_only_matching_people(self):
        a = self.ask("j lin")
        self.assertIn("Jamie Lin", a)
        self.assertNotIn("Casey", a)

    def test_stale_chart_caution_follows_the_configured_date(self):
        self.assertIn("dated before 2026-10-15", self.ask("Sam Okafor"))
        self.assertNotIn("Caution", self.ask("Taylor Brooks"))            # that chart is dated November


if __name__ == "__main__":
    unittest.main()
