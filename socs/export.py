"""`socs export`: write the database as readable CSV files, for review (in git diffs) and backup.

Usage: socs export [--out data/export] [--db data/socs.db]

Output only: the .db stays the source of truth and the CSV files are never read back. One file per table and view
(sorted so that diffs show real changes), plus current_staff.csv with one readable line per person now on the charts.
"""
import argparse
import csv
import sys
from pathlib import Path

from socs.db import DEFAULT_DB, connect

TABLES = ["batches", "units", "charts", "positions", "people", "placements", "edges", "roster_entries", "load_issues",
          "changes"]
VIEWS = ["current_placements", "current_reports_to"]

STAFF_SQL = """
SELECT COALESCE(pe.display_name, 'VACANT') AS name, cp.role, cp.status, cp.title, cp.class AS class, cp.position_key,
       CASE u.kind WHEN 'division' THEN u.name ELSE d.name || ' > ' || u.name END AS unit,
       (SELECT group_concat(COALESCE(pp.display_name, 'VACANT'), ' / ')
          FROM current_reports_to rt JOIN current_placements ph ON ph.position_key = rt.parent_position_key AND ph.role = 'main'
          LEFT JOIN people pp ON pp.id = ph.person_id WHERE rt.child_position_key = cp.position_key) AS reports_to,
       cp.dept_id, c.file_name AS chart, c.as_of_date
FROM current_placements cp JOIN charts c ON c.id = cp.chart_id JOIN units u ON u.id = cp.unit_id
LEFT JOIN units d ON d.id = u.parent_id LEFT JOIN people pe ON pe.id = cp.person_id
ORDER BY unit, name, cp.position_key"""


def write(con, path, sql):
    cur = con.execute(sql)
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow([c[0] for c in cur.description])
        n = 0
        for row in cur:
            w.writerow(["" if v is None else v for v in row])
            n += 1
    return n


def export(con, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    counts = {}
    for t in TABLES:
        counts[t] = write(con, out_dir / f"{t}.csv", f"SELECT * FROM {t} ORDER BY 1")
    for v in VIEWS:
        counts[v] = write(con, out_dir / f"{v}.csv", f"SELECT * FROM {v} ORDER BY 1, 2")
    counts["current_staff"] = write(con, out_dir / "current_staff.csv", STAFF_SQL)
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="data/export")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    args = ap.parse_args(argv)
    counts = export(connect(args.db), args.out)
    print(f"wrote {len(counts)} files to {args.out}/")
    for k, v in counts.items():
        print(f"  {k + '.csv':26s} {v} rows")


if __name__ == "__main__":
    sys.exit(main())
