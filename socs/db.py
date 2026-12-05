"""SQLite schema for the org chart database. The .db file is the source of truth.

Identity rule: a position (by position number) is the stable thing; a person occupies it for a period.
Every chart is a dated observation. Nothing is overwritten: later batches add charts and placements, and
views pick the latest observation.
"""
import re
import sqlite3
from pathlib import Path

DEFAULT_DB = Path("data/socs.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    loaded_at TEXT NOT NULL,
    source TEXT NOT NULL,
    note TEXT
);

-- organization > division > branch (one unit per chart; ADMO / SLT charts are their own unit)
CREATE TABLE IF NOT EXISTS units (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('root', 'division', 'branch', 'admo')),
    parent_id INTEGER REFERENCES units(id),
    valid_from TEXT,
    valid_to TEXT,
    UNIQUE (parent_id, name)
);

CREATE TABLE IF NOT EXISTS charts (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    unit_id INTEGER NOT NULL REFERENCES units(id),
    file_name TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    listing_title TEXT,
    category TEXT,
    as_of_raw TEXT,
    as_of_date TEXT,                 -- ISO date; for "As of October 2026" the first of the month
    as_of_precision TEXT,            -- 'day' or 'month'
    pages INTEGER,
    title_printed TEXT,              -- the heading printed at the top of page 1 (to notice a renamed unit)
    head_position_key TEXT,          -- the position at the top of the chart (to notice a unit that moved)
    superseded_by INTEGER REFERENCES charts(id)   -- set when a newer version of this chart is loaded
);

CREATE TABLE IF NOT EXISTS positions (
    position_key TEXT PRIMARY KEY,   -- the position number, or NOPOS:<chart>:<page>:<box> when the chart has none
    position_number TEXT,            -- as printed ('0', 'TBD' and blanks are kept here for the record)
    is_synthetic INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS people (
    id INTEGER PRIMARY KEY,
    display_name TEXT NOT NULL,      -- the fullest spelling seen on a chart
    name_key TEXT NOT NULL UNIQUE    -- first and last name, lower case, accents removed
);

-- One row per chart per position per person: who the chart shows in a position.
CREATE TABLE IF NOT EXISTS placements (
    id INTEGER PRIMARY KEY,
    chart_id INTEGER NOT NULL REFERENCES charts(id),
    page INTEGER NOT NULL,
    unit_id INTEGER NOT NULL REFERENCES units(id),
    position_key TEXT NOT NULL REFERENCES positions(position_key),
    person_id INTEGER REFERENCES people(id),          -- NULL = vacant
    role TEXT NOT NULL DEFAULT 'main' CHECK (role IN ('main', 'also_listed')),
    name_as_printed TEXT,
    title TEXT,
    class TEXT,
    dept_id TEXT,                    -- Department ID printed on some boxes, e.g. 112-5299
    position_note TEXT,              -- e.g. '(DB)' printed after the position number
    status TEXT NOT NULL CHECK (status IN ('active', 'vacant', 'leave', 'acting', 'base', 'retired', 'listed')),
    is_auxiliary INTEGER NOT NULL DEFAULT 0,
    under_review INTEGER NOT NULL DEFAULT 0,
    markers TEXT,
    valid_from TEXT,                 -- the chart's as-of date
    valid_to TEXT,                   -- NULL = still current (set when a later chart supersedes it; milestone 5)
    raw_lines TEXT
);
CREATE INDEX IF NOT EXISTS placements_position ON placements(position_key);
CREATE INDEX IF NOT EXISTS placements_person ON placements(person_id);
CREATE INDEX IF NOT EXISTS placements_chart ON placements(chart_id);

-- Reporting lines read from the connectors, one row per chart per child/parent pair.
CREATE TABLE IF NOT EXISTS edges (
    id INTEGER PRIMARY KEY,
    chart_id INTEGER NOT NULL REFERENCES charts(id),
    page INTEGER NOT NULL,
    child_position_key TEXT NOT NULL REFERENCES positions(position_key),
    parent_position_key TEXT NOT NULL REFERENCES positions(position_key),
    kind TEXT NOT NULL,              -- direct, junction, side, side_tie, topmost
    confidence TEXT NOT NULL,        -- high (direct) or medium
    UNIQUE (chart_id, child_position_key, parent_position_key)
);
CREATE INDEX IF NOT EXISTS edges_child ON edges(child_position_key);

-- The older roster PDF (name, division, branch, supervisor). Cross-checks only; never merged over chart data.
CREATE TABLE IF NOT EXISTS roster_entries (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    name TEXT NOT NULL,
    name_key TEXT,
    division TEXT,
    branch TEXT,
    supervisor TEXT,
    supervisor_key TEXT,
    as_of_date TEXT,
    person_id INTEGER REFERENCES people(id)           -- the person on the charts, when one matches
);
CREATE INDEX IF NOT EXISTS roster_name ON roster_entries(name_key);

-- Things the loader noticed that a person should look at.
CREATE TABLE IF NOT EXISTS load_issues (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    chart_id INTEGER REFERENCES charts(id),
    page INTEGER,
    kind TEXT NOT NULL,
    detail TEXT
);

-- What changed when a newer version of a chart was loaded (written by `socs update --apply`).
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY,
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    effective_date TEXT,             -- the as-of date of the chart that shows the change
    kind TEXT NOT NULL,
    person_id INTEGER REFERENCES people(id),
    position_key TEXT,
    chart_file TEXT,
    old_value TEXT,
    new_value TEXT,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS changes_person ON changes(person_id);
CREATE INDEX IF NOT EXISTS changes_batch ON changes(batch_id);
"""

VIEWS = """
DROP VIEW IF EXISTS current_placements;
DROP VIEW IF EXISTS current_reports_to;

-- Latest current chart per position, then every placement from it. A chart that a newer version replaced is history.
-- When two charts show a position with the same date, the earlier file name wins, so the answer does not depend on
-- the order in which charts were loaded (loading a newer version of one chart must not flip it).
CREATE VIEW current_placements AS
SELECT pl.*
FROM placements pl
JOIN charts c ON c.id = pl.chart_id
WHERE c.superseded_by IS NULL
  AND pl.chart_id = (
    SELECT c2.id FROM placements p2 JOIN charts c2 ON c2.id = p2.chart_id
    WHERE p2.position_key = pl.position_key AND c2.superseded_by IS NULL
    ORDER BY c2.as_of_date DESC, c2.file_name LIMIT 1
);

-- Latest current chart that shows a reporting line for each position. If one chart shows two parents, both rows appear.
CREATE VIEW current_reports_to AS
SELECT e.child_position_key, e.parent_position_key, e.chart_id, c.as_of_date, e.kind, e.confidence
FROM edges e JOIN charts c ON c.id = e.chart_id
WHERE c.superseded_by IS NULL
  AND e.chart_id = (
    SELECT e2.chart_id FROM edges e2 JOIN charts c2 ON c2.id = e2.chart_id
    WHERE e2.child_position_key = e.child_position_key AND c2.superseded_by IS NULL
    ORDER BY c2.as_of_date DESC, c2.file_name LIMIT 1
);
"""


def _migrate(con):
    """Bring a database made by an earlier version up to date (columns added later)."""
    have = {r[1] for r in con.execute("PRAGMA table_info(charts)")}
    for col, decl in (("title_printed", "TEXT"), ("head_position_key", "TEXT"),
                      ("superseded_by", "INTEGER REFERENCES charts(id)")):
        if col not in have:
            con.execute(f"ALTER TABLE charts ADD COLUMN {col} {decl}")


def _sync_views(con):
    """Recreate the views only when they are missing or differ, so a plain lookup does not write to the file."""
    wanted = {m.group(1): m.group(0).rstrip(";").strip()
              for m in re.finditer(r"CREATE VIEW (\w+) AS.*?;", VIEWS, re.S)}
    have = {r[0]: r[1] for r in con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'view'")}
    if have == wanted:
        return
    con.executescript(VIEWS)


def connect(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    _migrate(con)
    _sync_views(con)
    return con
