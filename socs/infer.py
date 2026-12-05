"""Reporting lines the charts do not draw, guessed from other evidence and always marked as inferred.

A box on page 2 or later with no connector up from it (for example the top of a continuation page) has no parent in
the data. Two rules fill the gap, both stored in `edges` with a kind starting "inferred" and confidence "low", so a
guess can never be mistaken for a drawn line:

  inferred_roster  the older roster lists a supervisor for this person, and that supervisor is on the same chart
  inferred_head    the box heads a team and has the same band as the people who report to the head of the chart
                   (a continuation page of a leadership team); the head of the chart is taken as the parent

Boxes that match neither rule stay unconnected, and the team view says so. A guess is never made when it would put a
box under one of its own reports.
"""
import collections

INFERRED = "inferred"

REASON = {
    "inferred_roster": "the older roster lists this person's supervisor as {parent}, who is on the same chart",
    "inferred_head": "top of a continuation page, at the same level as the people who report to {parent}, so taken to report to them",
}


def _descendants(kids, key):
    seen, stack = set(), [key]
    while stack:
        for c in kids.get(stack.pop(), ()):
            if c not in seen:
                seen.add(c)
                stack.append(c)
    return seen


def infer_edges(con, chart_ids=None):
    """(Re)compute the inferred edges for current charts (all of them, or the given ids). Returns how many were added."""
    sql = "SELECT id, head_position_key FROM charts WHERE superseded_by IS NULL"
    charts = [c for c in con.execute(sql).fetchall() if chart_ids is None or c["id"] in set(chart_ids)]
    added = 0
    for c in charts:
        cid, head = c["id"], c["head_position_key"]
        con.execute("DELETE FROM edges WHERE chart_id = ? AND kind LIKE 'inferred%'", (cid,))
        place = {}
        for r in con.execute("""SELECT pl.position_key, pl.page, pl.person_id, pl.class FROM placements pl
                                WHERE pl.chart_id = ? AND pl.role = 'main' ORDER BY pl.id""", (cid,)):
            place.setdefault(r["position_key"], r)
        kids, has_parent = collections.defaultdict(list), set()
        for e in con.execute("SELECT parent_position_key p, child_position_key k FROM edges WHERE chart_id = ?", (cid,)):
            kids[e["p"]].append(e["k"])
            has_parent.add(e["k"])
        by_person = {}
        for k, r in place.items():
            if r["person_id"]:
                by_person.setdefault(r["person_id"], k)
        head_bands = {place[k]["class"] for k in kids.get(head, ()) if k in place and (place[k]["class"] or "").startswith("Band")}
        roots = sorted((k for k, r in place.items() if k != head and k not in has_parent and r["page"] >= 2),
                       key=lambda k: (place[k]["page"], k))
        for k in roots:
            parent, kind = None, None
            if place[k]["person_id"]:
                sup = con.execute("""SELECT p.id FROM roster_entries re JOIN people p ON p.name_key = re.supervisor_key
                                     WHERE re.person_id = ? AND re.supervisor_key IS NOT NULL LIMIT 1""",
                                  (place[k]["person_id"],)).fetchone()
                cand = by_person.get(sup["id"]) if sup else None
                if cand and cand != k and cand not in _descendants(kids, k):
                    parent, kind = cand, "inferred_roster"
            if (parent is None and head and head in place and head != k and kids.get(k) and place[k]["class"] in head_bands
                    and head not in _descendants(kids, k)):
                parent, kind = head, "inferred_head"
            if parent:
                con.execute("INSERT OR IGNORE INTO edges(chart_id, page, child_position_key, parent_position_key, kind, confidence)"
                            " VALUES (?,?,?,?,?, 'low')", (cid, place[k]["page"], k, parent, kind))
                kids[parent].append(k)
                added += 1
    return added


def reason(con, child_key, parent_key, kind):
    """A plain-language reason for an inferred edge, naming the parent."""
    row = con.execute("""SELECT COALESCE(p.display_name, 'the vacant ' || pl.title) AS who FROM placements pl
                         LEFT JOIN people p ON p.id = pl.person_id JOIN current_placements cp ON cp.id = pl.id
                         WHERE pl.position_key = ? AND pl.role = 'main' LIMIT 1""", (parent_key,)).fetchone()
    return REASON.get(kind, "inferred").format(parent=row["who"] if row else "the chart head")
