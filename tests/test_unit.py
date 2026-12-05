"""Tests for the team view. Run: .venv/bin/python -m unittest tests.test_unit -v   (loads the synthetic charts in tests/synth.py)"""
import shutil
import tempfile
import unittest
from pathlib import Path

from socs import infer, serve, unit, where
from socs.db import connect
from socs.load import match_roster, Loader
from tests.common import build


class UnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.db = build(cls.tmp, stale_before="2026-10-15")
        cls.con = connect(cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_part_of_a_name_finds_one_team(self):
        self.assertEqual([unit.path(u) for u in unit.find_units(self.con, "alpha")], ["Division One > Alpha Branch"])

    def test_a_division_name_lists_all_its_teams(self):
        paths = [unit.path(u) for u in unit.find_units(self.con, "division one")]
        self.assertEqual(paths, ["Division One > ADMO / SLT", "Division One > Alpha Branch", "Division One > Bravo Branch"])

    def test_a_chart_that_is_a_division_on_its_own(self):
        self.assertEqual([unit.path(u) for u in unit.find_units(self.con, "division two")], ["Division Two"])

    def test_no_match_and_too_short(self):
        self.assertIn("No team matches", unit.answer(self.con, "zzzz"))
        self.assertEqual(unit.find_units(self.con, "r"), [])

    def test_team_lists_everyone_once_indented_by_reporting_line(self):
        a = unit.answer(self.con, "alpha")
        lines = a.splitlines()
        indent = lambda name: next(len(l) - len(l.lstrip()) for l in lines if l.strip().startswith(name))
        self.assertLess(indent("Alex Rivera"), indent("Sam Okafor"))
        self.assertEqual(indent("Sam Okafor"), indent("Priya Nair"))          # both report to Alex
        n = self.con.execute("""SELECT count(DISTINCT pl.position_key) FROM placements pl JOIN charts c ON c.id = pl.chart_id
                                JOIN units u ON u.id = c.unit_id WHERE u.name = 'Alpha Branch'
                                AND c.superseded_by IS NULL AND pl.role = 'main'""").fetchone()[0]
        self.assertEqual(sum(1 for l in lines if "  -  " in l), n)
        self.assertIn("1 vacant position", a)
        self.assertIn("[on leave]", a)
        self.assertIn("[TA, under review]", a)
        self.assertIn("dated before 2026-10-15", a)

    def test_boxes_with_no_line_up_and_no_evidence_are_set_apart(self):
        a = unit.answer(self.con, "bravo")
        top, loose = a.split("Not connected to the top of the chart")
        self.assertNotIn("Pat Doyle", top)
        self.assertIn("Pat Doyle", loose)

    def test_continuation_page_head_is_inferred_and_labelled(self):
        a = unit.answer(self.con, "bravo")
        quinn = next(l for l in a.splitlines() if l.strip().startswith("Quinn Abbott"))
        self.assertIn("reporting line inferred", quinn)
        morgan = next(l for l in a.splitlines() if "Morgan Reyes" in l)
        self.assertEqual(len(quinn) - len(quinn.lstrip()), len(morgan) - len(morgan.lstrip()))   # same level as the other leads
        p = where.answer(self.con, "quinn abbott")
        self.assertIn("Chain:     Quinn Abbott > Jordan Ellis > Dana Cho", p)
        self.assertIn("Inferred:  Quinn Abbott > Jordan Ellis is not drawn on the chart", p)

    def test_a_branch_head_shows_both_teams(self):
        a = where.answer(self.con, "alex rivera")
        self.assertIn("Division One > Alpha Branch (heads this team's chart)", a)
        self.assertIn("Also on:   Division One > ADMO / SLT", a)
        links = serve.name_links(self.con, a)
        self.assertEqual(sum(1 for k, v in links.items() if v["kind"] == "unit"), 2)
        self.assertNotIn("Also on:", where.answer(self.con, "sam okafor"))     # one chart only

    def test_roster_supervisor_inference_and_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "copy.db"
            shutil.copy(self.db, db)
            con = connect(db)
            try:
                con.execute("INSERT INTO batches(loaded_at, source) VALUES ('2026-05-12T00:00:00', 'roster')")
                con.execute("INSERT INTO roster_entries(batch_id, name, name_key, division, branch, supervisor, supervisor_key, as_of_date)"
                            " VALUES (last_insert_rowid(), 'Pat Doyle', 'pat doyle', 'Division One', 'Bravo', 'Casey Lin', 'casey lin', '2026-05-12')")
                match_roster(con, Loader(con, 1))
                infer.infer_edges(con)
                p = where.answer(con, "pat doyle")
                self.assertIn("Reports to: Casey Lin", p)
                self.assertIn("the older roster lists this person's supervisor", p)
            finally:
                con.close()

    def test_inferred_edges_are_marked_low_confidence_and_drawn_ones_untouched(self):
        kinds = dict(self.con.execute("SELECT kind, count(*) FROM edges GROUP BY kind"))
        self.assertEqual({k: v for k, v in kinds.items() if k.startswith("inferred")}, {"inferred_head": 1})
        self.assertEqual(self.con.execute("SELECT count(*) FROM edges WHERE kind LIKE 'inferred%' AND confidence != 'low'").fetchone()[0], 0)
        self.assertEqual(sum(v for k, v in kinds.items() if not k.startswith("inferred")), 12)

    def test_inferring_again_gives_the_same_edges(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "copy.db"
            shutil.copy(self.db, db)
            con = connect(db)
            try:
                sql = "SELECT chart_id, child_position_key, parent_position_key, kind FROM edges WHERE kind LIKE 'inferred%'"
                before = sorted(tuple(r) for r in con.execute(sql))
                self.assertEqual(infer.infer_edges(con), len(before))
                self.assertEqual(before, sorted(tuple(r) for r in con.execute(sql)))
            finally:
                con.close()

    def test_web_search_and_links(self):
        r = serve.search(self.con, "alpha")
        self.assertEqual(r["best"]["kind"], "unit")
        self.assertEqual(r["text"], "")
        links = serve.name_links(self.con, "Where:     Division One > Alpha Branch\nReports to: Alex Rivera")
        self.assertEqual({v["kind"] for v in links.values()}, {"unit", "person"})
        self.assertEqual(serve.search(self.con, "s okafor")["best"]["name"], "Sam Okafor")

    def test_team_view_through_the_web_handler(self):
        uid = unit.find_units(self.con, "alpha")[0]["id"]
        self.assertIn("Sam Okafor", serve.person_text(self.con, "unit", str(uid), "where"))


if __name__ == "__main__":
    unittest.main()
