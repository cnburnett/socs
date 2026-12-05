"""Who is in a team? Lists everyone on a unit's current chart, indented by who reports to whom.

Usage: socs unit "Alpha Branch" [--db data/socs.db] [--all]

A "unit" is one chart: a branch, a division's ADMO / SLT chart, or a chart that is a division on its own.
Charts are indexed by what they print; a person shown on two charts (the head of a branch is also on the ADMO
chart) appears in both units.
"""
import argparse

from .db import DEFAULT_DB, connect
from .where import stale_caution, tokens

SHORT_STATUS = {"leave": "on leave", "acting": "TA", "base": "base position", "retired": "retired"}


def path(row):
    """"Division One > Alpha Branch"; a division's own chart is just its name."""
    return row["name"] if row["kind"] == "division" else f"{row['division']} > {row['name']}"


def chart_units(con):
    """Units that have a current chart, as rows with name, kind, division, and the number of people on the chart."""
    return con.execute("""
        SELECT u.id, u.name, u.kind, d.name AS division,
               (SELECT count(*) FROM placements pl JOIN charts c ON c.id = pl.chart_id
                 WHERE c.unit_id = u.id AND c.superseded_by IS NULL AND pl.role = 'main'
                   AND pl.person_id IS NOT NULL) AS people
        FROM units u LEFT JOIN units d ON d.id = u.parent_id
        WHERE EXISTS (SELECT 1 FROM charts c WHERE c.unit_id = u.id AND c.superseded_by IS NULL)
        ORDER BY d.name, u.name""").fetchall()


def find_units(con, query):
    """Units whose division and name contain every word of the query (each word may be the start of a word).
    A word of at least two letters is needed; best matches (fewest extra words) first."""
    qt = tokens(query)
    if not qt or any(len(q) < 2 for q in qt):
        return []
    found = []
    for u in chart_units(con):
        words = tokens(path(u))
        if all(any(w == q or w.startswith(q) for w in words) for q in qt):
            found.append((len(words) - len(qt), path(u), u))
    found.sort(key=lambda t: (t[0], t[1]))
    return [u for _, _, u in found]


def show_unit(con, unit_id, out):
    u = con.execute("SELECT u.id, u.name, u.kind, d.name AS division FROM units u LEFT JOIN units d ON d.id = u.parent_id"
                    " WHERE u.id = ?", (unit_id,)).fetchone()
    charts = con.execute("SELECT * FROM charts WHERE unit_id = ? AND superseded_by IS NULL ORDER BY file_name", (unit_id,)).fetchall()
    out.append(path(u))
    if not charts:
        out.append("  No current chart for this unit.")
        return
    rows, edges = [], []
    for c in charts:
        rows += con.execute("""SELECT pl.*, p.display_name FROM placements pl LEFT JOIN people p ON p.id = pl.person_id
                               WHERE pl.chart_id = ? AND pl.role = 'main' ORDER BY pl.page, pl.id""", (c["id"],)).fetchall()
        edges += con.execute("SELECT parent_position_key, child_position_key, kind FROM edges WHERE chart_id = ?", (c["id"],)).fetchall()
    by_pos = {}
    for r in rows:
        by_pos.setdefault(r["position_key"], r)
    kids, has_parent, guessed = {}, set(), {}
    for e in edges:
        if e["parent_position_key"] in by_pos and e["child_position_key"] in by_pos and e["parent_position_key"] != e["child_position_key"]:
            kids.setdefault(e["parent_position_key"], []).append(e["child_position_key"])
            has_parent.add(e["child_position_key"])
            if e["kind"].startswith("inferred"):
                guessed[e["child_position_key"]] = e["kind"]

    def sort_key(k):
        r = by_pos[k]
        return (r["page"], (r["display_name"] or "~vacant").lower())

    people = sum(1 for r in by_pos.values() if r["person_id"])
    vacant = sum(1 for r in by_pos.values() if not r["person_id"])
    c0 = charts[0]
    out.append(f"  {people} people{f', {vacant} vacant position' + ('s' if vacant != 1 else '') if vacant else ''}"
               f" on the chart as of {c0['as_of_date'] or c0['as_of_raw'] or 'an unknown date'}  ({c0['file_name']})")
    if caution := stale_caution(con, c0["as_of_date"]):
        out.append(f"  Caution:   {caution}")
    if guessed:
        out.append(f"  Inferred:  {len(guessed)} reporting line(s) are guessed because the chart does not draw them; they are marked in the list.")
    out.append("")

    head = c0["head_position_key"]
    roots = sorted((k for k in by_pos if k not in has_parent), key=lambda k: (k != head,) + sort_key(k))
    seen = set()

    def walk(key, depth):
        stack = [(key, depth)]
        while stack:
            k, d = stack.pop()
            if k in seen:
                continue
            seen.add(k)
            r = by_pos[k]
            who = r["display_name"] or "VACANT"
            bits = [r["title"] or "(no title)"]
            if r["class"]:
                bits[0] += f" ({r['class']})"
            flags = [SHORT_STATUS[r["status"]]] if r["status"] in SHORT_STATUS else []
            if r["is_auxiliary"]:
                flags.append("auxiliary")
            if r["under_review"]:
                flags.append("under review")
            if k in guessed:
                flags.append("reporting line inferred, not drawn on the chart")
            out.append("   " * d + who + "  -  " + bits[0] + (f"  [{', '.join(flags)}]" if flags else ""))
            for child in sorted(kids.get(k, []), key=sort_key, reverse=True):   # reversed: the stack pops the first last
                stack.append((child, d + 1))

    if roots:
        walk(roots[0], 0)
    loose = [k for k in roots[1:] if k not in seen]
    if loose:
        out.append("")
        out.append("Not connected to the top of the chart (no reporting line is drawn up from these boxes, for example"
                   " the top of a continuation page, so who they report to is not on the chart):")
        for root in loose:
            if root not in seen:
                walk(root, 0)
    for k in sorted(by_pos, key=sort_key):          # anything in a loop of reporting lines, so nobody is left out
        if k not in seen:
            walk(k, 0)


def answer(con, query, limit=12):
    units = find_units(con, query)
    if not units:
        return f'No team matches "{query}". Use part of a branch or division name, e.g. "alpha branch".'
    out = []
    if len(units) == 1:
        show_unit(con, units[0]["id"], out)
    else:
        out.append(f'{len(units)} teams match "{query}". Be more specific:')
        for n, u in enumerate(units[:limit], 1):
            out.append(f"  {n}. {path(u)}  ({u['people']} people)")
        if len(units) > limit:
            out.append(f"  ... and {len(units) - limit} more")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="+", help='part of a branch or division name: "alpha branch", "division one"')
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--all", action="store_true", help="when several teams match, show every one in full")
    args = ap.parse_args(argv)
    con = connect(args.db)
    query = " ".join(args.name)
    if args.all:
        for u in find_units(con, query):
            out = []
            show_unit(con, u["id"], out)
            print("\n".join(out) + "\n")
    else:
        print(answer(con, query))


if __name__ == "__main__":
    main()
