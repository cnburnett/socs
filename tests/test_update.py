"""Tests for `socs update`, history and export. Run: .venv/bin/python -m unittest tests.test_update -v

Two downloads of the synthetic charts (tests/synth.py, invented people) are written as real PDFs: version 1 is loaded, then
version 2, the same charts after known edits (a vacancy, a move, a new person, a renamed heading, and so on), is brought in.
"""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from socs import export, history, update, where
from socs.db import connect
from socs.load import parse_chart
from tests import synth
from tests.common import QUIET, build


def counts(db):
    con = sqlite3.connect(db)
    try:
        return {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
                for t in ("batches", "charts", "placements", "edges", "people", "positions", "changes", "load_issues")}
    finally:
        con.close()


def history_text(con, query):
    return where.answer(con, query, person_view=history.show_history)


class UpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        tmp = Path(cls.tmp)
        cls.base = build(tmp)                          # version 1 loaded; org.toml created beside it
        cls.v2 = synth.download(tmp / "download_v2", 2)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def open(self, db):
        con = connect(db)
        self.addCleanup(con.close)
        return con

    def fresh_db(self):
        db = Path(self.tmp) / "copies" / f"{self.id().split('.')[-1]}.db"
        db.parent.mkdir(exist_ok=True)
        shutil.copy(self.base, db)
        shutil.copy(Path(self.tmp) / "org.toml", db.parent / "org.toml")
        return db

    def changes(self):
        r = update.process(self.v2, self.fresh_db(), mode="update", apply=False, out=QUIET)
        return r["changes"]

    def find(self, changes, kind, text):
        return [c for c in changes if c["kind"] == kind and text in c["detail"]]

    def test_first_load_has_no_history(self):
        self.assertEqual(counts(self.base)["changes"], 0)
        self.assertEqual(counts(self.base)["charts"], 4)

    def test_dry_run_reports_changes_but_writes_nothing(self):
        db = self.fresh_db()
        before = counts(db)
        r = update.process(self.v2, db, mode="update", apply=False, out=QUIET)
        self.assertTrue(r["changes"])
        self.assertFalse(r["applied"])
        self.assertEqual(counts(db), before)

    def test_every_kind_of_edit_is_noticed(self):
        kinds = {c["kind"] for c in self.changes()}
        for kind in ("title_changed", "vacancy_opened", "vacancy_filled", "left", "status_changed", "moved", "joined",
                     "reports_to_changed", "unit_renamed", "unit_moved", "position_added", "position_removed"):
            self.assertIn(kind, kinds, kind)

    def test_details_are_in_plain_language(self):
        ch = self.changes()
        self.assertTrue(self.find(ch, "title_changed", "Sam Okafor"))
        self.assertTrue(self.find(ch, "vacancy_opened", "Devon Shaw"))
        self.assertTrue(self.find(ch, "vacancy_filled", "Zed Newcomer"))
        self.assertTrue(self.find(ch, "left", "Devon Shaw"))
        self.assertTrue(self.find(ch, "status_changed", "Priya Nair"))
        self.assertTrue(self.find(ch, "status_changed", "on leave"))
        self.assertTrue(self.find(ch, "joined", "Nova Hart"))
        self.assertTrue(self.find(ch, "reports_to_changed", "Casey Lin"))
        self.assertTrue(self.find(ch, "reports_to_changed", "Morgan Reyes"))
        self.assertTrue(self.find(ch, "unit_renamed", "Bravo Branch Services"))

    def test_a_person_who_changes_unit_is_a_move(self):
        moved = self.find(self.changes(), "moved", "Lee Tran")
        self.assertTrue(moved)
        self.assertIn("Alpha Branch", moved[0]["detail"])
        self.assertIn("Division Two", moved[0]["detail"])

    def test_a_unit_that_reports_to_someone_else_is_a_unit_move_not_a_reporting_change(self):
        ch = self.changes()
        um = self.find(ch, "unit_moved", "Jordan Ellis")
        self.assertTrue(um)
        self.assertIn("Robin Hale", um[0]["detail"])
        self.assertFalse([c for c in ch if c["kind"] == "reports_to_changed" and c["position_key"] == "200001"])

    def test_effective_dates_come_from_the_new_charts(self):
        for c in self.changes():
            self.assertEqual(c["date"], "2026-12-01")

    def test_apply_keeps_history_and_updates_current_state(self):
        db = self.fresh_db()
        r = update.process(self.v2, db, mode="update", apply=True, out=QUIET)
        self.assertTrue(r["applied"])
        con = self.open(db)
        self.assertEqual(con.execute("SELECT count(*) FROM charts WHERE superseded_by IS NOT NULL").fetchone()[0], 4)
        self.assertEqual(con.execute("SELECT count(*) FROM charts WHERE superseded_by IS NULL").fetchone()[0], 4)
        old = con.execute("SELECT count(*) FROM placements pl JOIN charts c ON c.id=pl.chart_id WHERE c.superseded_by IS NOT NULL"
                          " AND pl.valid_to IS NULL").fetchone()[0]
        self.assertEqual(old, 0, "every placement of an older version gets a valid_to date")
        self.assertEqual(con.execute("SELECT DISTINCT valid_to FROM placements WHERE valid_to IS NOT NULL").fetchone()[0], "2026-12-01")
        self.assertEqual(con.execute("SELECT status FROM current_placements WHERE position_key='200007' AND role='main'").fetchone()[0], "vacant")
        self.assertEqual(con.execute("SELECT count(*) FROM current_placements WHERE position_key='100005'").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT count(*) FROM current_placements WHERE position_key='100006'").fetchone()[0], 1)
        casey = con.execute("SELECT parent_position_key FROM current_reports_to WHERE child_position_key='200003'").fetchall()
        self.assertEqual([p[0] for p in casey], ["200002"])
        self.assertEqual(con.execute("SELECT count(*) FROM changes").fetchone()[0], len(r["changes"]))
        self.assertTrue(con.execute("SELECT 1 FROM changes WHERE kind='moved' AND effective_date='2026-12-01'").fetchone())

    def test_where_and_history_show_the_move(self):
        db = self.fresh_db()
        update.process(self.v2, db, mode="update", apply=True, out=QUIET)
        con = self.open(db)
        w = where.answer(con, "Lee Tran")
        self.assertIn("Division Two", w)
        self.assertIn("position 300004", w)
        self.assertIn("Earlier:", w)
        self.assertIn("Alpha Branch", w)
        h = history_text(con, "Lee Tran")
        self.assertIn("moved from", h)
        self.assertIn("2026-12-01", h)
        self.assertIn("older version", h)

    def test_new_bytes_with_the_same_content_are_not_a_change(self):
        db = self.fresh_db()
        same = Path(self.tmp) / "same_content"
        shutil.copytree(Path(self.tmp) / "download_v1", same, dirs_exist_ok=True)
        for pdf in same.glob("*.pdf"):
            with open(pdf, "ab") as fh:                   # different bytes, same drawn content
                fh.write(b"\n% re-saved\n")
        r = update.process(same, db, mode="update", apply=False, out=QUIET)
        self.assertEqual(r["changes"], [])

    def test_running_the_same_update_again_does_nothing(self):
        db = self.fresh_db()
        update.process(self.v2, db, mode="update", apply=True, out=QUIET)
        after_first = counts(db)
        r = update.process(self.v2, db, mode="update", apply=True, out=QUIET)
        self.assertEqual(r["changes"], [])
        self.assertEqual(counts(db), after_first)

    def test_an_older_version_is_refused_unless_allowed(self):
        db = self.fresh_db()
        before = counts(db)

        def older(path, meta, roster_keys):
            parsed = parse_chart(path, meta, roster_keys)
            parsed["as_of"] = "2026-09-01"
            return parsed
        with self.assertRaises(SystemExit) as cm:
            update.process(self.v2, db, mode="update", apply=True, parse=older, out=QUIET)
        self.assertIn("older than the loaded one", str(cm.exception))
        self.assertEqual(counts(db), before)

    def test_load_mode_refuses_a_changed_chart(self):
        db = self.fresh_db()
        with self.assertRaises(SystemExit) as cm:
            update.process(self.v2, db, mode="load", apply=True, out=QUIET)
        self.assertIn("socs update", str(cm.exception))

    def test_failure_midway_leaves_the_database_untouched(self):
        db = self.fresh_db()
        before = counts(db)

        def broken(path, meta, roster_keys):
            parsed = parse_chart(path, meta, roster_keys)
            if parsed["file_name"] == "d2.pdf":
                parsed["rows"][0]["position_number"] = None      # makes the loader fail partway
            return parsed
        with self.assertRaises(Exception):
            update.process(self.v2, db, mode="update", apply=True, parse=broken, out=QUIET)
        self.assertEqual(counts(db), before)

    def test_export_writes_readable_csv_files(self):
        db = self.fresh_db()
        out = Path(self.tmp) / "export"
        n = export.export(self.open(db), out)
        self.assertEqual(n["charts"], 4)
        staff = (out / "current_staff.csv").read_text().splitlines()
        self.assertEqual(staff[0].split(",")[0], "name")
        self.assertTrue(any("Sam Okafor" in line and "Alex Rivera" in line for line in staff))


if __name__ == "__main__":
    unittest.main()
