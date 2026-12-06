"""Milestone 3: load a download (folder or zip of chart PDFs, plus the roster) into the SQLite database.

Usage: .venv/bin/python -m socs load SOURCE [--db data/socs.db] [--rebuild]

Safe by default: a chart already loaded (same content hash) is skipped. A new version of a chart that is
already in the database is refused for now (superseding old placements is milestone 5); use --rebuild to
start the database again from the source.
"""
import argparse
import collections
import datetime as dt
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

from socs import config, manifest
from socs.db import DEFAULT_DB, connect
from socs import extract
from socs.extract import load_roster, pdftotext
from socs.reporting import analyze_pdf

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], 1)}
AS_OF_RE = re.compile(r"(%s)\s+(?:(\d{1,2})(?:st|nd|rd|th)?,?\s+)?(20\d\d)" % "|".join(MONTHS), re.I)
POSITION_RE = re.compile(r"^\d{3,7}$")
TAG_RE = re.compile(r"\((?:retired)\)", re.I)
KIND_RANK = {"direct": 0, "junction": 1, "side": 2, "side_tie": 3, "topmost": 4}


def parse_as_of(raw):
    m = AS_OF_RE.search(raw or "")
    if not m:
        return None, None
    month, day, year = MONTHS[m.group(1).lower()], m.group(2), int(m.group(3))
    return (dt.date(year, month, int(day)).isoformat(), "day") if day else (dt.date(year, month, 1).isoformat(), "month")


def clean_name(n):
    n = TAG_RE.sub("", n or "")
    n = extract.MARKER_RE.sub("", n)
    return re.sub(r"\s+", " ", n).strip(" -")


def name_key(n):
    """first + last name, lower case, accents removed; None if there are fewer than two words."""
    n = unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode()
    n = re.sub(r"\([^)]*\)", " ", n)
    toks = re.sub(r"[^a-z ]", "", n.lower()).split()
    toks = [t for t in toks if t not in ("retired", *extract._CANON_BY_WORD)]
    return f"{toks[0]} {toks[-1]}" if len(toks) >= 2 else None


def status_for(row):
    markers = set(filter(None, row["markers"].split(",")))
    if row["vacant"]:
        return "vacant"
    if "retire" in row["raw_lines"].lower():
        return "retired"
    for m, s in (("LV", "leave"), ("TA", "acting"), ("BASE", "base")):
        if m in markers:
            return s
    return "active"


def parse_also_listed(text):
    """A second person printed after the position number, e.g. 'Sam Okafor (LV)'. -> (name, status) or None."""
    if not text or re.search(r"\d", text):
        return None
    status = "listed"
    for tag, s in (("lv", "leave"), ("ta", "acting"), ("base", "base")):
        if re.search(r"\(\s*%s\s*\)|^\s*%s\s*:" % (tag, tag), text, re.I):  # "(LV)" suffix or "LV:" prefix
            status = s
    name = clean_name(re.sub(r"^\s*(?:LV|TA|Base|AUX)\s*:\s*", "", text, flags=re.I))
    return (name, status) if name_key(name) else None


def parse_roster(path):
    """Roster PDF -> (as_of_date, [dict(name, division, branch, supervisor)]). Uses poppler's pdftotext."""
    text = pdftotext(path)
    m = AS_OF_RE.search(text[:400])
    as_of = dt.date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2) or 1)).isoformat() if m else None
    recs = []
    long_name = None   # a name that fills its column is printed alone, with the other columns on the next line
    for line in text.splitlines():
        if not line.strip() or line.startswith("Name ") or "Legend" in line:
            continue
        if line[0].isspace():
            p = re.split(r"\s{2,}", line.strip())
            if long_name and len(p) >= 2:
                recs.append({"name": long_name, "division": p[0], "branch": p[1], "supervisor": p[2] if len(p) > 2 else ""})
            elif recs and not recs[-1]["supervisor"]:  # wrapped supervisor name on the next line
                recs[-1]["supervisor"] = line.strip()
            long_name = None
            continue
        long_name = None
        p = re.split(r"\s{2,}", line.strip())
        if len(p) >= 3:
            recs.append({"name": p[0], "division": p[1], "branch": p[2], "supervisor": p[3] if len(p) > 3 else ""})
        elif len(p) == 1:
            long_name = p[0]
    return as_of, recs


def header_title(pdf):
    """The heading printed at the top left of page 1, without the organization line and the date."""
    org = extract.ORGANIZATION.lower()
    lines = [l for l in config.heading_lines(pdf) if not org or l.lower() != org]
    return " / ".join(lines[:4])


def parse_chart(path, meta, roster_keys):
    """Read one chart PDF into plain data (no database): boxes, reporting edges, dates and heading."""
    import pdfplumber
    rows, edges, flags, as_of_raw = analyze_pdf(path, roster_keys)
    as_of, precision = parse_as_of(as_of_raw)
    with pdfplumber.open(path) as pdf:
        pages, title = len(pdf.pages), header_title(pdf)
    return {"meta": meta, "file_name": Path(path).name, "sha256": manifest.sha256(path), "rows": rows, "edges": edges,
            "flags": flags, "as_of_raw": as_of_raw, "as_of": as_of, "precision": precision, "pages": pages,
            "title_printed": title}


def synthetic_key(file_name, row, taken):
    """Key for a box without a usable position number. Built from the chart file and the box's content, so the same
    box in a newer version of the chart gets the same key (a chart id would change with every version)."""
    who = name_key(row["name"]) or ("vacant" if row["vacant"] else "unnamed")
    what = re.sub(r"[^a-z0-9]+", "-", (row["title"] or "").lower()).strip("-")[:40]
    base = f"NOPOS:{Path(file_name).stem}:{who.replace(' ', '-')}:{what}"
    key, n = base, 1
    while key in taken:
        n += 1
        key = f"{base}#{n}"
    taken.add(key)
    return key


class Loader:
    def __init__(self, con, batch_id, organization=""):
        self.con, self.batch_id = con, batch_id
        self.organization = organization or "Organization"
        self.people = {}            # name_key -> person id
        self.display = {}           # person id -> display name
        self.issues = collections.Counter()
        for r in con.execute("SELECT id, display_name, name_key FROM people"):
            self.people[r["name_key"]] = r["id"]
            self.display[r["id"]] = r["display_name"]

    def issue(self, kind, detail, chart_id=None, page=None):
        self.issues[kind] += 1
        self.con.execute("INSERT INTO load_issues(batch_id, chart_id, page, kind, detail) VALUES (?,?,?,?,?)",
                         (self.batch_id, chart_id, page, kind, detail[:500]))

    def unit(self, name, kind, parent_id):
        row = self.con.execute("SELECT id FROM units WHERE name=? AND parent_id IS ?", (name, parent_id)).fetchone()
        if row:
            return row["id"]
        return self.con.execute("INSERT INTO units(name, kind, parent_id) VALUES (?,?,?)", (name, kind, parent_id)).lastrowid

    def person(self, printed):
        key = name_key(printed)
        if not key:
            return None
        pid = self.people.get(key)
        if pid is None:
            pid = self.con.execute("INSERT INTO people(display_name, name_key) VALUES (?,?)", (printed, key)).lastrowid
            self.people[key], self.display[pid] = pid, printed
        elif len(printed) > len(self.display[pid]):
            self.display[pid] = printed
            self.con.execute("UPDATE people SET display_name=? WHERE id=?", (printed, pid))
        return pid

    def position(self, key, number, synthetic):
        self.con.execute("INSERT OR IGNORE INTO positions(position_key, position_number, is_synthetic) VALUES (?,?,?)",
                         (key, number, int(synthetic)))

    def load_chart(self, path, meta, roster_keys):
        """Parse and store one chart (used for a first load)."""
        return self.insert_chart(parse_chart(path, meta, roster_keys))

    def insert_chart(self, parsed, supersedes=None):
        """Store a parsed chart. `supersedes` is the id of the older version of the same chart, which becomes history."""
        con = self.con
        meta, name = parsed["meta"], parsed["file_name"]
        rows, edges, flags = parsed["rows"], parsed["edges"], parsed["flags"]
        as_of, precision, as_of_raw = parsed["as_of"], parsed["precision"], parsed["as_of_raw"]
        division_unit = self.unit(meta["division"], "division", self.unit(self.organization, "root", None))
        title = meta["listing_title"]
        if meta["division"] == title:                      # a chart whose division is its own title is a division itself
            unit_id, kind = division_unit, "division"
        elif meta["kind"] == "admo":
            unit_id, kind = self.unit("ADMO / SLT", "admo", division_unit), "admo"
        else:
            unit_id, kind = self.unit(title, "branch", division_unit), "branch"
        chart_id = con.execute(
            "INSERT INTO charts(batch_id, unit_id, file_name, sha256, listing_title, category, as_of_raw, as_of_date,"
            " as_of_precision, pages, title_printed) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (self.batch_id, unit_id, name, parsed["sha256"], title, meta["category"], as_of_raw, as_of, precision,
             parsed["pages"], parsed["title_printed"])
        ).lastrowid
        if supersedes:
            con.execute("UPDATE charts SET superseded_by=? WHERE id=?", (chart_id, supersedes))
            con.execute("UPDATE placements SET valid_to=? WHERE chart_id=? AND valid_to IS NULL", (as_of, supersedes))
        if not as_of:
            self.issue("no_as_of_date", f"{name}: no as-of date found", chart_id)
        for f in flags:
            self.issue("unresolved_connectors", f"{f[2]} p{f[1]}: " + "; ".join(f[3])[:300], chart_id, f[1])

        # Position keys for every box.
        keys, taken = [], set()
        for i, r in enumerate(rows):
            num = r["position_number"]
            if POSITION_RE.match(num) and int(num) > 0:
                keys.append(num)
                self.position(num, num, False)
            else:
                k = synthetic_key(name, r, taken)
                keys.append(k)
                self.position(k, num or None, True)
                self.issue("placeholder_position_number" if num else "no_position_number",
                           f"p{r['page']}: {r['raw_lines'][:120]}", chart_id, r["page"])

        # Placements, one per (position, person, role): the same person appears on several pages of a chart.
        seen = {}
        def add(pkey, page, person_id, role, printed, row, status, markers=None):
            markers = row["markers"] if markers is None else markers
            k = (pkey, person_id, role)
            if k in seen:
                return
            seen[k] = con.execute(
                "INSERT INTO placements(chart_id, page, unit_id, position_key, person_id, role, name_as_printed, title,"
                " class, dept_id, position_note, status, is_auxiliary, under_review, markers, valid_from, raw_lines)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (chart_id, page, unit_id, pkey, person_id, role, printed, row["title"], row["class"], row["dept_id"],
                 row["position_note"] if "position_note" in row else "", status,
                 int("AUX" in markers), int(bool(row["under_review"])), markers, as_of, row["raw_lines"])).lastrowid
        for i, r in enumerate(rows):
            printed = clean_name(r["name"])
            person_id = None if r["vacant"] else self.person(printed)
            if not r["vacant"] and person_id is None:
                self.issue("name_not_parsed", f"p{r['page']}: {r['raw_lines'][:120]}", chart_id, r["page"])
            add(keys[i], r["page"], person_id, "main", printed, r, status_for(r))
            extra = parse_also_listed(r["also_listed"])
            if extra:
                add(keys[i], r["page"], self.person(extra[0]), "also_listed", extra[0], r, extra[1],
                    {"leave": "LV", "acting": "TA", "base": "BASE"}.get(extra[1], ""))
            elif r["also_listed"]:
                self.issue("also_listed_not_parsed", f"p{r['page']}: {r['also_listed'][:120]}", chart_id, r["page"])
        # Two different people printed with the same position number in one chart.
        per_pos = collections.defaultdict(set)
        for (pkey, pid, role) in seen:
            if role == "main" and pid is not None and not pkey.startswith("NOPOS"):
                per_pos[pkey].add(pid)
        for pkey, pids in per_pos.items():
            if len(pids) > 1:
                self.issue("shared_position_number", f"{pkey}: " + ", ".join(sorted(self.display[p] for p in pids)), chart_id)

        # Edges, de-duplicated per chart; self-parents and multiple parents are recorded as issues.
        best = {}
        for e in edges:
            c, p = keys[e["child"]], keys[e["parent"]]
            if c == p:
                self.issue("self_parent", f"{c} on p{e['page']} ({rows[e['child']]['name']} under {rows[e['parent']]['name']})",
                           chart_id, e["page"])
                continue
            k = (c, p)
            if k not in best or KIND_RANK[e["kind"]] < KIND_RANK[best[k]["kind"]]:
                best[k] = e
        parents = collections.defaultdict(set)
        for (c, p), e in best.items():
            con.execute("INSERT INTO edges(chart_id, page, child_position_key, parent_position_key, kind, confidence)"
                        " VALUES (?,?,?,?,?,?)", (chart_id, e["page"], c, p, e["kind"], "high" if e["kind"] == "direct" else "medium"))
            parents[c].add(p)
        for c, ps in parents.items():
            if len(ps) > 1:
                self.issue("multi_parent_in_chart", f"{c} has parents {sorted(ps)}", chart_id)
        # The head of the chart: the box at the top of page 1 that no connector on that page leads to.
        led_to = {e["child"] for e in edges if e["page"] == 1}
        tops = [(rows[i]["top"], rows[i]["x0"], i) for i in range(len(rows)) if rows[i]["page"] == 1 and i not in led_to]
        if tops:
            con.execute("UPDATE charts SET head_position_key=? WHERE id=?", (keys[min(tops)[2]], chart_id))
        return chart_id, len(rows), len(seen), len(best)


def match_roster(con, loader):
    """Link roster entries to people on the charts: exact first+last name, else a unique near match."""
    by_last = collections.defaultdict(list)
    for key, pid in loader.people.items():
        first, last = key.split(" ", 1)
        by_last[last].append((first, pid))
    matched = 0
    for r in con.execute("SELECT id, name_key FROM roster_entries WHERE name_key IS NOT NULL"):
        pid = loader.people.get(r["name_key"])
        if pid is None:
            first, last = r["name_key"].split(" ", 1)
            cands = {p for f, p in by_last.get(last, []) if f[0] == first[0] and (f.startswith(first[:3]) or first.startswith(f[:3]))}
            pid = cands.pop() if len(cands) == 1 else None
        if pid:
            con.execute("UPDATE roster_entries SET person_id=? WHERE id=?", (pid, r["id"]))
            matched += 1
    return matched


def parent_conflicts(con, loader):
    """Positions whose parent differs between charts. Informational: real changes or data problems."""
    rows = con.execute("""
        SELECT e.child_position_key k, group_concat(DISTINCT e.parent_position_key) ps,
               group_concat(c.file_name || ' (' || COALESCE(c.as_of_date,'?') || ')', '; ') charts
        FROM edges e JOIN charts c ON c.id=e.chart_id WHERE c.superseded_by IS NULL
        GROUP BY e.child_position_key HAVING count(DISTINCT e.parent_position_key) > 1""").fetchall()
    for r in rows:
        loader.issue("parent_differs_between_charts", f"{r['k']} -> parents {r['ps']}: {r['charts']}")
    return len(rows)


def run(source, db_path=DEFAULT_DB, rebuild=False):
    """Load a download into the database (first load, or new files). The work is done by socs.update.process."""
    from socs import update
    return update.process(source, db_path, mode="load", apply=True, rebuild=rebuild)


def report(con, totals, loader, out=print):
    out("\nLOAD REPORT")
    for k in ("charts", "boxes", "placements", "edges", "inferred_edges", "roster_entries", "roster_matched"):
        if k in totals:
            out(f"  {k:16s} {totals[k]}")
    q = lambda sql: con.execute(sql).fetchone()[0]
    out(f"  {'positions':16s} {q('SELECT count(*) FROM positions')} ({q('SELECT count(*) FROM positions WHERE is_synthetic=1')} without a usable number)")
    out(f"  {'people':16s} {q('SELECT count(*) FROM people')}")
    out("  issues:", dict(loader.issues) or "none")
    fk = con.execute("PRAGMA foreign_key_check").fetchall()
    out("  foreign key check:", "OK" if not fk else f"{len(fk)} problems")
    orphan = q("SELECT count(*) FROM edges e LEFT JOIN positions p ON p.position_key=e.child_position_key WHERE p.position_key IS NULL")
    out("  edges with unknown position:", orphan)
    if fk or orphan:
        out("\nThe checks above found problems, so look at them before using the data.")
        return
    cmd = r".\.venv\Scripts\python -m socs" if sys.platform == "win32" else "bin/socs"
    out("\nDONE. The database is ready. Next:")
    out(f'  Query it:        {cmd} where "Jane Smith"   (use a name from your charts)')
    out(f"  Start web page:  {cmd} serve")
    out("                   then open http://127.0.0.1:8765/ in your browser (leave this terminal open; Ctrl+C stops it)")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="folder or zip with the chart PDFs and the roster PDF")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--rebuild", action="store_true", help="delete the database and load again from the source")
    args = ap.parse_args(argv)
    run(args.source, args.db, args.rebuild)


if __name__ == "__main__":
    sys.exit(main())
