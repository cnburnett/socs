"""Milestone 4: `socs where "<name>"` - where does this person work?

Usage: socs where "John Doe" [--db data/socs.db] [--all] [--limit 8]

Two or more words are read as first name then last name, and partial words and initials are fine:
  socs where sam o         -> Sam O-something
  socs where s okafor      -> S-something Okafor
  socs where "Okafor, S"   -> the same as s okafor
One word matches either name:  socs where okafor

Looks the name up in the people on the charts (and, for people on no chart, in the older roster), then shows the
current placement: unit, title, status, who they report to, the chain of command, direct reports, and the chart
and date the answer comes from. Several matches give a candidate list instead of a guess.
"""
import argparse
import difflib
import re
import sys
import unicodedata

from socs import config, infer
from socs.db import DEFAULT_DB, connect

STATUS_LABEL = {"active": "active", "vacant": "vacant", "leave": "on leave", "acting": "temporary assignment (TA)",
                "base": "base position (holder is on a temporary assignment)", "retired": "retired", "listed": "listed"}


def stale_before(con):
    """The date from org.toml (next to the database) before which a chart may not reflect the current structure; '' if none."""
    path = config.path_for_connection(con)
    cfg = config.load(path) if path else None
    return cfg.stale_before if cfg else ""


def stale_caution(con, as_of_date):
    """The caution line for a chart dated before the configured date, or None."""
    limit = stale_before(con)
    if limit and as_of_date and as_of_date < limit:
        return f"this chart is dated before {limit}; charts that old may not reflect the current structure"
    return None


def tokens(text):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"\([^)]*\)", " ", text)   # nicknames and markers in parentheses
    return re.sub(r"[^a-z ]", " ", text.lower()).split()


def query_tokens(query):
    """Words of a query in first-to-last order. "Smith, Jane" is read as Jane Smith."""
    if "," in query:
        last, first = query.split(",", 1)
        return tokens(first) + tokens(last)
    return tokens(query)


def _match(q, n):
    """One query word against one name word: 1.0 exact, 0.85 start of the word (a lone letter is an initial),
    0.6 to 0.9 close spelling, 0 no match."""
    if q == n:
        return 1.0
    if n.startswith(q):
        return 0.85
    if len(q) >= 3:
        r = difflib.SequenceMatcher(None, q, n).ratio()
        if r >= 0.82:
            return 0.6 + 0.3 * (r - 0.82) / 0.18
    return 0.0


def score(query_tokens, name_tokens):
    """(tier, score) for how well a name matches the query; tier 0 means no match.

    A single word may match any word of the name (at least two letters).
    Two or more words are read as first name ... last name, in that order: the first word must match the
    first name, the last word the last name, and any words between them the middle names in order.
    "sam o" therefore means Sam O-something, and "s okafor" means S-something Okafor.
    find() also tries the words reversed ("smith ja" finds Jane Smith), but only for proper matches.

    tier 3: every word is exact; tier 2: some word is only the start of a name or an initial; tier 1: a close spelling.
    """
    if not query_tokens or not name_tokens:
        return 0, 0.0
    if len(query_tokens) == 1:
        q = query_tokens[0]
        best = max((_match(q, n) for n in name_tokens), default=0.0) if len(q) >= 2 else 0.0
        parts = [best] if best else []
    else:
        parts = []
        if len(name_tokens) < 2:
            return 0, 0.0
        first = _match(query_tokens[0], name_tokens[0])
        if not first:
            return 0, 0.0
        parts.append(first)
        pos = 1
        for q in query_tokens[1:-1]:                       # middle names, in order
            for i in range(pos, len(name_tokens) - 1):
                m = _match(q, name_tokens[i])
                if m:
                    parts.append(m)
                    pos = i + 1
                    break
            else:
                return 0, 0.0
        last = _match(query_tokens[-1], name_tokens[-1])
        if not last:                                        # a surname of several words: "von hagen"
            later = [_match(query_tokens[-1], name_tokens[i]) for i in range(pos, len(name_tokens) - 1)]
            last = max(later, default=0.0) - 0.05 if any(later) else 0.0
        if not last:
            return 0, 0.0
        parts.append(last)
    if not parts:
        return 0, 0.0
    avg = sum(parts) / len(parts)
    tier = 3 if min(parts) == 1.0 else 2 if min(parts) >= 0.85 else 1
    unmatched = max(0, len(name_tokens) - len(query_tokens))
    return tier, avg - 0.01 * unmatched


def find(con, query, limit=8):
    """Matches as dicts: kind ('person' or 'roster'), id, name, tier, score. Best first."""
    qt = query_tokens(query)
    # Without a comma, also try the words in reverse ("smith ja" finds Jane Smith). Only a proper match
    # (exact or the start of a name) counts that way round, so it never beats a better forward reading by a typo.
    orders = [qt] + ([qt[::-1]] if "," not in query and len(qt) >= 2 else [])

    def best(name_tokens):
        results = []
        for i, order in enumerate(orders):
            tier, sc = score(order, name_tokens)
            if i and tier < 2:
                continue
            results.append((tier, sc - 0.02 * i))
        return max(results, default=(0, 0.0))

    found = []
    for r in con.execute("SELECT id, display_name FROM people"):
        tier, s = best(tokens(r["display_name"]))
        if tier:
            found.append({"kind": "person", "id": r["id"], "name": r["display_name"], "tier": tier, "score": s})
    for r in con.execute("SELECT id, name, division, branch FROM roster_entries WHERE person_id IS NULL"):
        tier, s = best(tokens(r["name"]))
        if tier:
            found.append({"kind": "roster", "id": r["id"], "name": r["name"], "tier": tier, "score": s})
    if any(m["tier"] >= 2 for m in found):  # close spellings only count when nothing matches properly
        found = [m for m in found if m["tier"] >= 2]
    found.sort(key=lambda m: (-m["tier"], -m["score"], m["name"]))
    return found


def unit_path(row):
    return row["unit"] if row["ukind"] == "division" else f"{row['division']} > {row['unit']}"


PLACEMENT_SQL = """
SELECT cp.*, c.file_name, c.as_of_date, c.as_of_raw, u.name AS unit, u.kind AS ukind, d.name AS division
FROM {src} cp JOIN charts c ON c.id = cp.chart_id JOIN units u ON u.id = cp.unit_id LEFT JOIN units d ON d.id = u.parent_id
"""


def holders(con, position_key):
    """Who the latest chart shows in a position: [(name or 'VACANT', placement row)]."""
    rows = con.execute(PLACEMENT_SQL.format(src="current_placements") + " WHERE cp.position_key=? AND cp.role='main'",
                       (position_key,)).fetchall()
    out = []
    for r in rows:
        name = con.execute("SELECT display_name FROM people WHERE id=?", (r["person_id"],)).fetchone() if r["person_id"] else None
        out.append((name[0] if name else "VACANT", r))
    return out


def label(con, position_key):
    hs = holders(con, position_key)
    if not hs:
        return f"(position {position_key}, not on a chart)"
    return " / ".join(n for n, _ in hs)


def parents(con, position_key):
    return [r[0] for r in con.execute("SELECT parent_position_key FROM current_reports_to WHERE child_position_key=?", (position_key,))]


def chain(con, position_key, limit=12):
    names, seen, key = [], set(), position_key
    while key and key not in seen and len(names) < limit:
        seen.add(key)
        names.append(label(con, key))
        ps = parents(con, key)
        key = ps[0] if ps else None
    return names


def is_head(con, chart_id, position_key):
    """True when this position is the box at the top of the chart (the person leads that team)."""
    return con.execute("SELECT 1 FROM charts WHERE id=? AND head_position_key=?", (chart_id, position_key)).fetchone() is not None


def other_charts(con, r):
    """The same position on other current charts, as placement rows with unit info: a branch head is on their branch
    chart and also on the division's ADMO chart. Only one of them is the "latest" for the Where line."""
    return con.execute(PLACEMENT_SQL.format(src="placements") + """
        WHERE cp.position_key=? AND cp.role='main' AND cp.chart_id != ? AND c.superseded_by IS NULL
        ORDER BY c.as_of_date DESC, c.file_name""", (r["position_key"], r["chart_id"])).fetchall()


def inferred_links(con, position_key, limit=12):
    """Links on the way up from a position that the charts do not draw but socs guessed: [(child key, parent key, kind)]."""
    found, seen, key = [], set(), position_key
    while key and key not in seen and len(seen) < limit:
        seen.add(key)
        rows = con.execute("SELECT parent_position_key AS p, kind FROM current_reports_to WHERE child_position_key=?", (key,)).fetchall()
        if rows and rows[0]["kind"].startswith("inferred"):
            found.append((key, rows[0]["p"], rows[0]["kind"]))
        key = rows[0]["p"] if rows else None
    return found


def show_person(con, person_id, out):
    person = con.execute("SELECT display_name FROM people WHERE id=?", (person_id,)).fetchone()
    out.append(person["display_name"])
    cur = con.execute(PLACEMENT_SQL.format(src="current_placements") + " WHERE cp.person_id=? ORDER BY cp.role, cp.page", (person_id,)).fetchall()
    current_positions = {r["position_key"] for r in cur}
    for r in cur:
        pos = r["position_key"] if not r["position_key"].startswith("NOPOS") else "no number on the chart"
        line = f"  {r['title'] or '(no title)'}" + (f" ({r['class']})" if r["class"] else "")
        out.append(line + f" - position {pos}")
        out.append(f"    Where:     {unit_path(r)}" + (" (heads this team's chart)" if is_head(con, r["chart_id"], r["position_key"]) else ""))
        for o in other_charts(con, r):
            out.append(f"    Also on:   {unit_path(o)}" + (" (heads this team's chart)" if is_head(con, o["chart_id"], o["position_key"]) else ""))
        status = {"active": "active", "vacant": "vacant", "leave": "on leave", "acting": "temporary assignment (TA)",
                  "base": "base position (holder is on a temporary assignment)", "retired": "retired", "listed": "listed"}[r["status"]]
        if r["is_auxiliary"]:
            status += ", auxiliary"
        if r["under_review"]:
            status += ", position under review"
        out.append(f"    Status:    {status}")
        if r["role"] == "also_listed":
            others = [n for n, _ in holders(con, r["position_key"])]
            out.append(f"    Note:      shown on the chart beside {', '.join(others) or 'the position'} in the same box")
        ps = parents(con, r["position_key"])
        if ps:
            out.append("    Reports to: " + "; ".join(
                f"{label(con, p)}" + (f" ({holders(con, p)[0][1]['title']})" if holders(con, p) and holders(con, p)[0][1]["title"] else "")
                for p in ps) + ("   [more than one parent on the chart]" if len(ps) > 1 else ""))
            if len(ps) == 1:
                up = chain(con, r["position_key"])
                if r["role"] == "also_listed":
                    up[0] = person["display_name"]
                if len(up) > 2:
                    out.append("    Chain:     " + " > ".join(up))
                for child, parent, kind in inferred_links(con, r["position_key"]):
                    out.append(f"    Inferred:  {label(con, child)} > {label(con, parent)} is not drawn on the chart; "
                               + infer.reason(con, child, parent, kind))
        else:
            out.append("    Reports to: not linked to anyone on the charts (top of a chart, or the line was not found)")
        kids = [k[0] for k in con.execute("SELECT child_position_key FROM current_reports_to WHERE parent_position_key=?", (r["position_key"],))]
        if kids:
            names = [label(con, k) for k in kids]
            shown = ", ".join(names[:10]) + (f", and {len(names) - 10} more" if len(names) > 10 else "")
            out.append(f"    Direct reports ({len(names)}): {shown}")
        if r["dept_id"]:
            out.append(f"    Department ID: {r['dept_id']}")
        src = f"    Source:    {r['file_name']}, page {r['page']}, as of {r['as_of_date'] or r['as_of_raw'] or 'unknown date'}"
        out.append(src)
        if caution := stale_caution(con, r["as_of_date"]):
            out.append(f"    Caution:   {caution}")
    # Earlier locations: other charts that show the person in a different position.
    past = con.execute(PLACEMENT_SQL.format(src="placements") + " WHERE cp.person_id=? ORDER BY c.as_of_date DESC", (person_id,)).fetchall()
    earlier = [r for r in past if r["position_key"] not in current_positions]
    for r in earlier:
        out.append(f"  Earlier:   {unit_path(r)}, {r['title'] or ''} (position {r['position_key']}), chart as of {r['as_of_date']}")
    if not cur:
        out.append("  No current placement: the latest chart for their position does not list them.")
    # The older roster, which records where people worked in May.
    ros = con.execute("SELECT * FROM roster_entries WHERE person_id=?", (person_id,)).fetchall()
    for r in ros:
        same = ""
        if r["supervisor_key"] and cur:
            ps = parents(con, cur[0]["position_key"])
            rk = set(tokens(r["supervisor"]))
            def same_person(a, b):  # "Jane Marie Smith" and "Marie Smith" are the same person
                return bool(a) and bool(b) and (a <= b or b <= a or (len(a & b) >= 2))
            ok = any(same_person(rk, set(tokens(label(con, p)))) for p in ps)
            same = "  (same supervisor as on the chart)" if ok else "  (a different supervisor than on the chart)"
        out.append(f"  Roster ({r['as_of_date']}, older): {r['division']} / {r['branch']}, supervisor {r['supervisor'] or 'none listed'}{same}")


def show_roster_only(con, roster_id, out):
    r = con.execute("SELECT * FROM roster_entries WHERE id=?", (roster_id,)).fetchone()
    out.append(r["name"])
    out.append(f"  Not on any current chart. The older roster ({r['as_of_date']}) lists: {r['division']} / {r['branch']},"
               f" supervisor {r['supervisor'] or 'none listed'}.")
    out.append("  This is a snapshot from before the charts, so the person may have moved, left, or belong to a group"
               " that has no chart in the download (Policy Direction, Corporate Services, GCIO Assoc. DMO).")


def candidate_line(con, m):
    if m["kind"] == "roster":
        r = con.execute("SELECT * FROM roster_entries WHERE id=?", (m["id"],)).fetchone()
        return f"{m['name']}  -  roster only: {r['division']} / {r['branch']}"
    cur = con.execute(PLACEMENT_SQL.format(src="current_placements") + " WHERE cp.person_id=? AND cp.role='main' LIMIT 1", (m["id"],)).fetchone()
    if not cur:
        cur = con.execute(PLACEMENT_SQL.format(src="placements") + " WHERE cp.person_id=? LIMIT 1", (m["id"],)).fetchone()
    return f"{m['name']}  -  {unit_path(cur)}, {cur['title'] or ''}" if cur else m["name"]


def answer(con, query, show_all=False, limit=8, person_view=None):
    matches = find(con, query)
    out = []
    if not matches:
        out.append(f'No one matches "{query}".')
        out.append("  Two or more words are read as first name then last name (an initial or the start of a name is fine:"
                   ' "sam o", "s okafor"). For last name first, use a comma: "Okafor, Sam". One word searches either name.')
        return "\n".join(out)
    top = matches[0]
    best = [m for m in matches if (m["tier"], round(m["score"], 3)) == (top["tier"], round(top["score"], 3))]
    exact_unique = top["tier"] == 3 and len([m for m in matches if m["tier"] == 3]) == 1
    if show_all:
        chosen = matches[:limit]
    elif exact_unique or len(matches) == 1:
        chosen = [top]
    elif top["tier"] == 3 and len(best) == 1:
        chosen = [top]
    else:
        chosen = []
    if chosen:
        for i, m in enumerate(chosen):
            if i:
                out.append("")
            (person_view or show_person if m["kind"] == "person" else show_roster_only)(con, m["id"], out)
        rest = [m for m in matches if m not in chosen][:5]
        if rest and not show_all:
            out.append("")
            out.append("Other close matches: " + "; ".join(m["name"] for m in rest))
    else:
        out.append(f'{len(matches)} people match "{query}". Be more specific (a first and last name), or use --all:')
        for n, m in enumerate(matches[:limit], 1):
            out.append(f"  {n}. {candidate_line(con, m)}")
        if len(matches) > limit:
            out.append(f"  ... and {len(matches) - limit} more")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="+", help='a name: "Jane Smith", "jane s", "j smith", "Smith, Jane" or just "smith"')
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--all", action="store_true", help="show the full answer for every match, not only a clear best one")
    ap.add_argument("--limit", type=int, default=8)
    args = ap.parse_args(argv)
    con = connect(args.db)
    print(answer(con, " ".join(args.name), args.all, args.limit))


if __name__ == "__main__":
    sys.exit(main())
