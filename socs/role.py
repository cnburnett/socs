"""Who has this job title or classification? Lists every person whose current position matches.

Usage: socs role "business analyst" [--db data/socs.db] [--all]
       socs role "ISL 27R"

A query is one or more words. Each word must be the start of a word in the job title or in the classification
(case and spacing are ignored: "isl27r" finds "ISL 27R"). When the query matches one title or classification
exactly, the people holding it are listed; when it matches several (for example "analyst"), the matching titles and
classifications are listed with their head counts, and --all lists every person under all of them.
"""
import argparse
import re
import unicodedata

from .db import DEFAULT_DB, connect
from .unit import path
from .where import stale_caution

SHORT_STATUS = {"leave": "on leave", "acting": "TA", "base": "base position, holder on a TA", "retired": "retired"}
MAX_CANDIDATES = 12

ROWS_SQL = """
SELECT pl.id, pl.person_id, pl.title, pl.class, pl.status, pl.is_auxiliary, p.display_name,
       u.name AS name, u.kind AS kind, d.name AS division, c.as_of_date
FROM current_placements pl JOIN people p ON p.id = pl.person_id
JOIN charts c ON c.id = pl.chart_id JOIN units u ON u.id = pl.unit_id LEFT JOIN units d ON d.id = u.parent_id
WHERE pl.role = 'main'"""


def words(text):
    """Lower-case words and digits of a text, accents removed: "ISL 27R" -> ['isl', '27r']."""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z0-9]+", text)


def matches(query_words, *fields):
    """True when every query word starts a word of the title, or of the classification, or the query run together
    ("isl27") starts one of them with its spaces removed."""
    if not query_words:
        return False
    joined = "".join(query_words)
    for f in fields:                      # all the words must be found in the same field
        pool = words(f)
        if pool and all(any(w.startswith(q) for w in pool) for q in query_words):
            return True
        if len(joined) >= 3 and "".join(pool).startswith(joined):
            return True
    return False


def current_people(con):
    return con.execute(ROWS_SQL + " ORDER BY d.name, u.name, p.display_name").fetchall()


def find_roles(con, query):
    """Matching job titles and classifications as dicts: kind 'role', id ('t:Title', 'c:CLASS'), name, count (people).
    Exact matches come first, then the rest by head count."""
    qw = words(query)
    if not qw or all(len(q) < 2 for q in qw):
        return []
    people = current_people(con)
    found = {}
    for r in people:
        for tag, value in (("t", r["title"]), ("c", r["class"])):
            if not value:
                continue
            key = f"{tag}:{value}"
            if key in found:
                found[key]["count"] += 1
            elif matches(qw, value):
                found[key] = {"kind": "role", "id": key, "name": value, "count": 1,
                              "what": "job title" if tag == "t" else "classification",
                              "exact": value.strip().lower() == query.strip().lower()
                                       or (tag == "c" and "".join(words(value)) == "".join(qw))}
            else:
                found[key] = {"count": 0, "skip": True}
    out = [v for v in found.values() if not v.get("skip")]
    out.sort(key=lambda v: (not v["exact"], -v["count"], v["name"]))
    return out


def people_for(con, role_id):
    """Rows for one 't:Title' / 'c:CLASS' id, or for every match of 'q:query'."""
    tag, _, value = role_id.partition(":")
    rows = current_people(con)
    if tag == "t":
        return [r for r in rows if r["title"] == value]
    if tag == "c":
        return [r for r in rows if r["class"] == value]
    qw = words(value)
    return [r for r in rows if matches(qw, r["title"], r["class"])]


def show_role(con, role_id, out):
    tag, _, value = role_id.partition(":")
    rows = people_for(con, role_id)
    what = {"t": "job title", "c": "classification"}.get(tag, "matching")
    out.append(f"{value}  ({what})" if tag in "tc" else f'Everyone whose job title or classification matches "{value}"')
    if not rows:
        out.append("  Nobody holds this on the current charts.")
        return
    n = len({r["person_id"] for r in rows})
    out.append(f"  {n} {'person' if n == 1 else 'people'} on the current charts")
    dates = sorted({r["as_of_date"] for r in rows if r["as_of_date"]})
    if dates and (caution := stale_caution(con, dates[0])):
        out.append(f"  Caution:   {caution}")
    out.append("")
    for r in rows:
        flags = [SHORT_STATUS[r["status"]]] if r["status"] in SHORT_STATUS else []
        if r["is_auxiliary"]:
            flags.append("auxiliary")
        detail = r["title"] or "(no title)"
        if r["class"]:
            detail += f" ({r['class']})"
        out.append(f"{r['display_name']}  -  {detail}  -  {path(r)}" + (f"  [{', '.join(flags)}]" if flags else ""))


def answer(con, query, show_all=False):
    roles = find_roles(con, query)
    if not roles:
        return f'No job title or classification matches "{query}". Use part of a title ("analyst") or a classification ("ISL 27R").'
    out = []
    if not show_all and (len(roles) == 1 or roles[0]["exact"] and not roles[1]["exact"]):
        show_role(con, roles[0]["id"], out)
        if len(roles) > 1:
            out.append("")
            out.append(f"{len(roles) - 1} other job title(s) or classification(s) also match \"{query}\" (add --all to list everyone).")
    elif show_all:
        show_role(con, "q:" + query, out)
    else:
        out.append(f'{len(roles)} job titles or classifications match "{query}". Be more specific, or add --all to list everyone:')
        for n, r in enumerate(roles[:MAX_CANDIDATES], 1):
            out.append(f"  {n}. {r['name']}  ({r['what']}, {r['count']} {'person' if r['count'] == 1 else 'people'})")
        if len(roles) > MAX_CANDIDATES:
            out.append(f"  ... and {len(roles) - MAX_CANDIDATES} more")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="+", help='part of a job title or a classification: "business analyst", "ISL 27R"')
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--all", action="store_true", help="when several titles match, list everyone under all of them")
    args = ap.parse_args(argv)
    print(answer(connect(args.db), " ".join(args.name), args.all))


if __name__ == "__main__":
    main()
