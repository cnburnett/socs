"""Tests for the config file (org.toml) that is created from the PDFs. Run: .venv/bin/python -m unittest tests.test_config -v"""
import shutil
import tempfile
import unittest
from pathlib import Path

from socs import config, extract, manifest, update, where
from socs.db import connect
from tests import synth
from tests.common import QUIET, build, reset_conventions


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(reset_conventions)

    def files(self, version=1, org=synth.ORG):
        d = synth.download(self.tmp / f"dl{version}{bool(org)}", version, org)
        wd = self.tmp / "work"
        wd.mkdir(exist_ok=True)
        files, _ = manifest.collect_pdfs(d, wd)
        return d, files

    def test_generated_from_what_the_pdfs_show(self):
        _, files = self.files()
        cfg = config.generate(files)
        self.assertEqual(cfg.organization, "Example Agency")
        by_file = {c["file"]: c for c in cfg.charts}
        self.assertEqual(len(by_file), 4)
        self.assertEqual((by_file["d1_alpha.pdf"]["division"], by_file["d1_alpha.pdf"]["title"]), ("Division One", "Alpha Branch"))
        self.assertEqual(by_file["d1_leadership.pdf"]["kind"], "admo")
        self.assertEqual(by_file["d1_alpha.pdf"]["kind"], "chart")
        # a chart with one heading line is a division on its own
        self.assertEqual((by_file["d2.pdf"]["division"], by_file["d2.pdf"]["title"]), ("Division Two", "Division Two"))
        self.assertEqual(cfg.stale_before, "")       # not in the PDFs, so left for the owner

    def test_organization_is_not_guessed_when_charts_do_not_share_a_first_line(self):
        _, files = self.files(org="")
        self.assertEqual(config.generate(files).organization, "")

    def test_first_load_creates_the_file_and_later_runs_keep_edits(self):
        d, _ = self.files()
        db = self.tmp / "socs.db"
        update.process(d, db, mode="load", apply=True, out=QUIET)
        path = self.tmp / "org.toml"
        self.assertTrue(path.exists())
        text = path.read_text().replace('stale_before = ""', 'stale_before = "2026-11-01"')
        path.write_text(text)
        d2, _ = self.files(2)
        update.process(d2, db, mode="update", apply=True, out=QUIET)
        self.assertEqual(config.load(path).stale_before, "2026-11-01")      # edits survive, the file is not regenerated

    def test_a_dry_run_does_not_create_the_file(self):
        d, _ = self.files()
        update.process(d, self.tmp / "socs.db", mode="update", apply=False, out=QUIET)
        self.assertFalse((self.tmp / "org.toml").exists())

    def test_the_file_round_trips(self):
        _, files = self.files()
        cfg = config.generate(files)
        cfg.stale_before = "2026-01-02"
        config.save(cfg, self.tmp / "x.toml")
        again = config.load(self.tmp / "x.toml")
        self.assertEqual((again.organization, again.stale_before, again.charts, again.markers),
                         (cfg.organization, "2026-01-02", cfg.charts, cfg.markers))

    def test_bad_kind_is_refused(self):
        (self.tmp / "bad.toml").write_text('[[charts]]\nfile = "a.pdf"\nkind = "other"\n')
        with self.assertRaises(SystemExit):
            config.load(self.tmp / "bad.toml")

    def test_organization_line_is_dropped_from_headings_and_names_the_root_unit(self):
        db = build(self.tmp)
        con = connect(db)
        self.addCleanup(con.close)
        titles = {r[0] for r in con.execute("SELECT title_printed FROM charts")}
        self.assertIn("Division One / Alpha Branch", titles)
        root = con.execute("SELECT name FROM units WHERE kind = 'root'").fetchone()[0]
        self.assertEqual(root, "Example Agency")

    def test_without_an_organization_name_the_first_line_stays_in_the_heading(self):
        d, _ = self.files(org="")
        update.process(d, self.tmp / "socs.db", mode="load", apply=True, out=QUIET)
        con = connect(self.tmp / "socs.db")
        self.addCleanup(con.close)
        self.assertIn("Division One / Alpha Branch", {r[0] for r in con.execute("SELECT title_printed FROM charts")})

    def test_stale_caution_comes_from_the_config(self):
        db = build(self.tmp, stale_before="2026-10-15")
        con = connect(db)
        self.addCleanup(con.close)
        self.assertIn("dated before 2026-10-15", where.answer(con, "Sam Okafor"))
        self.assertNotIn("Caution", where.answer(con, "Taylor Brooks"))          # dated November
        path = self.tmp / "org.toml"
        path.write_text(path.read_text().replace('stale_before = "2026-10-15"', 'stale_before = ""'))
        self.assertNotIn("Caution", where.answer(con, "Sam Okafor"))

    def test_check_lists_missing_and_unexpected_files(self):
        d, files = self.files()
        cfg = config.generate(files)
        ok, lines = manifest.check(d, cfg)
        self.assertTrue(ok, lines)
        (d / "d2.pdf").unlink()
        shutil.copy(d / "d1_alpha.pdf", d / "extra.pdf")
        (d / "extra.pdf").write_bytes((d / "extra.pdf").read_bytes() + b"\n% different\n")
        ok, lines = manifest.check(d, cfg)
        self.assertFalse(ok)
        self.assertTrue(any(l.startswith("MISSING") and "d2.pdf" in l for l in lines))
        self.assertTrue(any(l.startswith("UNEXPECTED") and "extra.pdf" in l for l in lines))

    def test_a_chart_not_in_the_config_is_skipped_and_suggested(self):
        d, _ = self.files()
        db = self.tmp / "socs.db"
        update.process(d, db, mode="load", apply=True, out=QUIET)
        extra = self.tmp / "dl_extra"
        synth.download(extra)
        synth.division_two_chart(extra / "d3.pdf", 2)
        lines = []
        update.process(extra, db, mode="load", apply=True, out=lines.append)
        self.assertTrue(any("d3.pdf" in l and "[[charts]]" in l for l in lines), lines)
        con = connect(db)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT count(*) FROM charts WHERE file_name = 'd3.pdf'").fetchone()[0], 0)


class MarkerTests(unittest.TestCase):
    def tearDown(self):
        reset_conventions()

    def test_default_markers(self):
        extract.configure()
        row = extract.parse_box(["Pat Example (TA)", "Analyst", "Band 2", "123456"], set())
        self.assertEqual((row["name"], row["markers"]), ("Pat Example", "TA"))
        row = extract.parse_box(["Pat Example - Base", "Analyst", "Band 2", "123456"], set())
        self.assertEqual((row["name"], row["markers"]), ("Pat Example", "BASE"))

    def test_the_words_a_chart_uses_can_be_set(self):
        extract.configure("", {"leave": ["On Leave"], "acting": ["Acting"]})
        row = extract.parse_box(["Pat Example (On Leave)", "Analyst", "Band 2", "123456"], set())
        self.assertEqual((row["name"], row["markers"]), ("Pat Example", "LV"))
        row = extract.parse_box(["Acting: Sam Example", "Analyst", "Band 2", "123457"], set())
        self.assertEqual((row["name"], row["markers"]), ("Sam Example", "TA"))
        # a word that is no longer a marker is just part of the name
        row = extract.parse_box(["Pat Example (LV)", "Analyst", "Band 2", "123456"], set())
        self.assertEqual(row["markers"], "")

    def test_the_header_line_is_the_organization_name(self):
        extract.configure("Example Agency")
        self.assertEqual(extract.parse_box(["Example Agency", "Division One"], set())["name_method"], "header")
        extract.configure("")
        self.assertNotEqual(extract.parse_box(["Example Agency", "Division One"], set())["name_method"], "header")


if __name__ == "__main__":
    unittest.main()
