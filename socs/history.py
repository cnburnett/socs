"""`socs history NAME`: what has changed for a person, and where they were before.

Usage: socs history "Jane Smith" [--all] [--db data/socs.db]

Names are matched the same way as for `socs where` (first name then last name; initials and partial words are fine).
Shows the changes recorded by `socs update --apply`, every placement on the charts loaded so far (newest first, with
the dates a chart version covered), and the older roster. With only one version of each chart loaded there is no
recorded history yet, and the answer says so.
"""
import argparse
import sys

from socs import where
from socs.db import DEFAULT_DB, connect


def show_history(con, person_id, out):
    person = con.execute("SELECT display_name FROM people WHERE id=?", (person_id,)).fetchone()
    out.append(person["display_name"])
    changes = con.execute("SELECT * FROM changes WHERE person_id=? ORDER BY effective_date DESC, id DESC", (person_id,)).fetchall()
    out.append("  Changes recorded:")
    if changes:
        for c in changes:
            out.append(f"    {c['effective_date'] or 'unknown date'}  {c['detail']}")
    else:
        versions = con.execute("SELECT count(*) FROM charts WHERE superseded_by IS NOT NULL").fetchone()[0]
        out.append("    none" + ("" if versions else " (only one version of each chart has been loaded so far, so there is nothing to compare)"))
    rows = con.execute("""
        SELECT pl.*, c.file_name, c.as_of_date, c.superseded_by, u.name AS unit, u.kind AS ukind, d.name AS division,
               (SELECT 1 FROM current_placements cp WHERE cp.id = pl.id) AS is_current
        FROM placements pl JOIN charts c ON c.id = pl.chart_id JOIN units u ON u.id = pl.unit_id
        LEFT JOIN units d ON d.id = u.parent_id
        WHERE pl.person_id = ? ORDER BY c.as_of_date DESC, pl.id""", (person_id,)).fetchall()
    out.append("  On the charts (newest first):")
    for r in rows:
        where_ = r["unit"] if r["ukind"] == "division" else f"{r['division']} > {r['unit']}"
        span = f"{r['as_of_date'] or '?'}" + (" to now" if r["is_current"] else (f" until {r['valid_to']}" if r["valid_to"] else ""))
        flag = "current" if r["is_current"] else ("older version" if r["superseded_by"] else "also shown on a chart")
        pos = "" if r["position_key"].startswith("NOPOS") else f" (position {r['position_key']})"
        out.append(f"    {span:24s} {where_}, {r['title'] or 'no title'}{pos}; {where.STATUS_LABEL.get(r['status'], r['status'])}"
                   f" [{flag}; {r['file_name']}]")
    for r in con.execute("SELECT * FROM roster_entries WHERE person_id=?", (person_id,)):
        out.append(f"  Roster ({r['as_of_date']}, older): {r['division']} / {r['branch']}, supervisor {r['supervisor'] or 'none listed'}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="+")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=8)
    args = ap.parse_args(argv)
    con = connect(args.db)
    print(where.answer(con, " ".join(args.name), args.all, args.limit, person_view=show_history))


if __name__ == "__main__":
    sys.exit(main())
