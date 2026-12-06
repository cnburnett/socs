"""Milestone 5: `socs update` - bring newer versions of the charts into the database and say what changed.

Usage: socs update SOURCE [--apply] [--allow-older] [--verbose] [--db data/socs.db]

SOURCE is a folder or zip of PDFs, as for `socs load`. A chart whose content is already loaded is skipped. A chart
that is already in the database under the same file name but with new content is a newer version: the old version is
kept as history (marked superseded, its placements get a valid_to date) and the new one becomes current.

By default nothing is written: the update is applied inside a transaction, the differences are worked out, and the
transaction is rolled back. Add --apply to keep it. The change report lists, in plain language, who joined, left or
moved, vacancies opened and filled, changes of title or status, positions that now report to someone else, and units
that moved or were renamed. With --apply the same changes are stored in the `changes` table for `socs history`.

`socs load` uses the same engine for a first load or for charts not seen before, and refuses changed charts.
"""
import argparse
import collections
import datetime as dt
import sys
import tempfile
from pathlib import Path

from socs import config, extract, manifest
from socs.db import DEFAULT_DB, connect
from socs.extract import RosterUnavailable, load_roster, roster_keys_from_db
from socs.infer import infer_edges
from socs.load import (Loader, clean_name, match_roster, name_key, parent_conflicts, parse_chart, parse_roster,
                       report)

STATUS_WORDS = {"active": "active", "vacant": "vacant", "leave": "on leave", "acting": "on a temporary assignment (TA)",
                "base": "in their base position while someone else acts in it", "retired": "retired", "listed": "listed"}


# ---------------------------------------------------------------- snapshot of the current state
def snapshot(con):
    """The current state (latest non-superseded charts) as plain data, for comparing before and after."""
    placements = []
    for r in con.execute("""
        SELECT cp.person_id, pe.display_name AS name, cp.position_key, cp.role, cp.status, cp.title, cp.class,
               cp.under_review, c.file_name, c.as_of_date, u.name AS unit, u.kind AS ukind, d.name AS division
        FROM current_placements cp JOIN charts c ON c.id = cp.chart_id JOIN units u ON u.id = cp.unit_id
        LEFT JOIN units d ON d.id = u.parent_id LEFT JOIN people pe ON pe.id = cp.person_id"""):
        p = dict(r)
        p["path"] = p["unit"] if p["ukind"] == "division" else f"{p['division']} > {p['unit']}"
        placements.append(p)
    parents = collections.defaultdict(set)
    for r in con.execute("SELECT child_position_key, parent_position_key FROM current_reports_to"):
        parents[r[0]].add(r[1])
    charts = {r["file_name"]: dict(r) for r in con.execute(
        "SELECT file_name, title_printed, head_position_key, as_of_date FROM charts WHERE superseded_by IS NULL")}
    snap = {"placements": placements, "parents": dict(parents), "charts": charts,
            "by_person": collections.defaultdict(list), "main": collections.defaultdict(list)}
    for p in placements:
        if p["person_id"] is not None:
            snap["by_person"][p["person_id"]].append(p)
        if p["role"] == "main":
            snap["main"][p["position_key"]].append(p)
    return snap


def who(snap, key):
    hs = snap["main"].get(key)
    if not hs:
        return f"position {key}"
    return " / ".join(h["name"] or "VACANT" for h in hs)


def title(snap, key):
    hs = snap["main"].get(key)
    return (hs[0]["title"] or "") if hs else ""


def pos_label(snap, key):
    t = title(snap, key)
    return f"{who(snap, key)}" + (f" ({t})" if t else "")


# ---------------------------------------------------------------- the differences
def diff(before, after, new_dates):
    """Differences between two snapshots, as dicts: kind, detail, person_id, position_key, chart_file, old, new, date."""
    changes = []
    fallback = max(new_dates.values(), default=None) if new_dates else None

    def add(kind, detail, person_id=None, position_key=None, chart_file=None, old=None, new=None):
        changes.append({"kind": kind, "detail": detail, "person_id": person_id, "position_key": position_key,
                        "chart_file": chart_file, "old": old, "new": new, "date": new_dates.get(chart_file, fallback)})

    def main_or_any(rows, key):
        mine = [r for r in rows if r["position_key"] == key]
        return next((r for r in mine if r["role"] == "main"), mine[0])

    # ---- units
    for f, a in after["charts"].items():
        b = before["charts"].get(f)
        if b is None:
            add("unit_added", f"New chart on the charts: {a['title_printed'] or f} ({f})", chart_file=f)
            continue
        if (b["title_printed"] or "") != (a["title_printed"] or "") and b["title_printed"] and a["title_printed"]:
            add("unit_renamed", f"Heading of {f} changed from \"{b['title_printed']}\" to \"{a['title_printed']}\"",
                chart_file=f, old=b["title_printed"], new=a["title_printed"])
        head = a["head_position_key"]
        if head and head == b["head_position_key"]:
            pb, pa = before["parents"].get(head, set()), after["parents"].get(head, set())
            if pb != pa and (pb or pa):
                old = ", ".join(sorted(pos_label(before, k) for k in pb)) or "no one on the charts"
                new = ", ".join(sorted(pos_label(after, k) for k in pa)) or "no one on the charts"
                add("unit_moved", f"{a['title_printed'] or f} (headed by {pos_label(after, head)}) now reports to {new}"
                                  f" (previously {old})", position_key=head, chart_file=f, old=old, new=new)

    # ---- people
    for pid in sorted(set(before["by_person"]) | set(after["by_person"]),
                      key=lambda p: ((after["by_person"].get(p) or before["by_person"][p])[0]["name"] or "")):
        b, a = before["by_person"].get(pid, []), after["by_person"].get(pid, [])
        name = (a or b)[0]["name"]
        if not b:
            r = main_or_any(a, a[0]["position_key"])
            add("joined", f"{name} is new on the charts: {r['title'] or 'no title'}, {r['path']}", pid, r["position_key"],
                r["file_name"], new=r["path"])
            continue
        if not a:
            r = main_or_any(b, b[0]["position_key"])
            add("left", f"{name} is no longer on the charts (was {r['title'] or 'no title'}, {r['path']})", pid,
                r["position_key"], r["file_name"], old=r["path"])
            continue
        bk, ak = {r["position_key"] for r in b}, {r["position_key"] for r in a}
        removed, added = sorted(bk - ak), sorted(ak - bk)
        if removed and added:
            rb, ra = main_or_any(b, removed[0]), main_or_any(a, added[0])
            if rb["path"] != ra["path"]:
                add("moved", f"{name} moved from {rb['path']} ({rb['title'] or 'no title'}) to {ra['path']}"
                             f" ({ra['title'] or 'no title'})", pid, ra["position_key"], ra["file_name"], rb["path"], ra["path"])
            else:
                add("changed_position", f"{name} changed position within {ra['path']}: {rb['title'] or 'no title'}"
                                        f" -> {ra['title'] or 'no title'}", pid, ra["position_key"], ra["file_name"],
                    rb["title"], ra["title"])
        elif removed:
            rb = main_or_any(b, removed[0])
            add("position_ended", f"{name} no longer appears in {rb['title'] or 'position ' + rb['position_key']}"
                                  f" ({rb['path']}, {STATUS_WORDS[rb['status']]}); still on the charts elsewhere", pid,
                rb["position_key"], rb["file_name"], rb["path"])
        elif added:
            ra = main_or_any(a, added[0])
            add("position_added_to_person", f"{name} now also appears in {ra['title'] or 'position ' + ra['position_key']}"
                                            f" ({ra['path']}, {STATUS_WORDS[ra['status']]})", pid, ra["position_key"],
                ra["file_name"], new=ra["path"])
        for key in sorted(bk & ak):
            rb, ra = main_or_any(b, key), main_or_any(a, key)
            if rb["path"] != ra["path"]:
                add("moved", f"{name}'s position {key} moved from {rb['path']} to {ra['path']}", pid, key,
                    ra["file_name"], rb["path"], ra["path"])
            if rb["status"] != ra["status"]:
                add("status_changed", f"{name} ({ra['title'] or 'position ' + key}): {STATUS_WORDS[rb['status']]} -> "
                                      f"{STATUS_WORDS[ra['status']]}", pid, key, ra["file_name"], rb["status"], ra["status"])
            if (rb["title"] or "") != (ra["title"] or "") or (rb["class"] or "") != (ra["class"] or ""):
                add("title_changed", f"{name}: {rb['title'] or '-'} ({rb['class'] or '-'}) -> {ra['title'] or '-'}"
                                     f" ({ra['class'] or '-'})", pid, key, ra["file_name"],
                    f"{rb['title']} ({rb['class']})", f"{ra['title']} ({ra['class']})")
            if rb["under_review"] != ra["under_review"]:
                add("review_changed", f"{name}'s position {key} is {'now' if ra['under_review'] else 'no longer'} under review",
                    pid, key, ra["file_name"])

    # ---- positions: occupants, vacancies, new and removed positions, reporting lines
    unit_heads = {a["head_position_key"] for f, a in after["charts"].items() if f in before["charts"]
                  and a["head_position_key"] == before["charts"][f]["head_position_key"]}
    for key in sorted(set(before["main"]) | set(after["main"])):
        bh, ah = before["main"].get(key), after["main"].get(key)
        if bh and not ah:
            add("position_removed", f"Position {key} ({bh[0]['title'] or 'no title'}, {bh[0]['path']}) is no longer on the charts",
                position_key=key, chart_file=bh[0]["file_name"], old=bh[0]["path"])
            continue
        if ah and not bh:
            add("position_added", f"New position {key}: {ah[0]['title'] or 'no title'}, {ah[0]['path']}, held by {who(after, key)}",
                position_key=key, chart_file=ah[0]["file_name"], new=ah[0]["path"])
            continue
        ib, ia = {h["person_id"] for h in bh}, {h["person_id"] for h in ah}
        t, path, f = ah[0]["title"] or "no title", ah[0]["path"], ah[0]["file_name"]
        if ib != ia:
            if None not in ib and ia == {None}:
                add("vacancy_opened", f"{t} (position {key}, {path}) is now vacant; {who(before, key)} was in it",
                    position_key=key, chart_file=f, old=who(before, key), new="VACANT")
            elif ib == {None} and None not in ia:
                add("vacancy_filled", f"{t} (position {key}, {path}) is now filled by {who(after, key)} (it was vacant)",
                    position_key=key, chart_file=f, old="VACANT", new=who(after, key))
            else:
                add("occupant_changed", f"{t} (position {key}, {path}): {who(before, key)} -> {who(after, key)}",
                    position_key=key, chart_file=f, old=who(before, key), new=who(after, key))
        pb, pa = before["parents"].get(key, set()), after["parents"].get(key, set())
        if pb != pa and (pb or pa) and key not in unit_heads:
            old = ", ".join(sorted(who(before, k) for k in pb)) or "no one on the charts"
            new = ", ".join(sorted(who(after, k) for k in pa)) or "no one on the charts"
            add("reports_to_changed", f"{who(after, key)} ({t}, {path}) now reports to {new} (previously {old})",
                position_key=key, chart_file=f, old=old, new=new)
    return changes


SECTIONS = [
    ("Units", ["unit_added", "unit_renamed", "unit_moved"]),
    ("People", ["joined", "left", "moved", "changed_position", "position_ended", "position_added_to_person",
                "status_changed", "title_changed", "review_changed"]),
    ("Positions", ["vacancy_opened", "vacancy_filled", "occupant_changed", "position_added", "position_removed"]),
    ("Reporting lines", ["reports_to_changed"]),
]
KIND_TITLE = {"unit_added": "new charts", "unit_renamed": "renamed units", "unit_moved": "units that moved",
              "joined": "new on the charts", "left": "no longer on the charts", "moved": "moved to another unit",
              "changed_position": "changed position within a unit", "position_ended": "left one of their positions",
              "position_added_to_person": "gained another position (for example a temporary assignment)",
              "status_changed": "status changes", "title_changed": "title or class changes",
              "review_changed": "position review flag changes", "vacancy_opened": "vacancies opened",
              "vacancy_filled": "vacancies filled", "occupant_changed": "different person in a position",
              "position_added": "new positions", "position_removed": "positions no longer on the charts",
              "reports_to_changed": "positions that now report to someone else"}


def format_report(changes, verbose=False, cap=10):
    if not changes:
        return ["No differences from what is already in the database."]
    out = [f"{len(changes)} changes:"]
    by_kind = collections.defaultdict(list)
    for c in changes:
        by_kind[c["kind"]].append(c)
    for section, kinds in SECTIONS:
        present = [k for k in kinds if by_kind.get(k)]
        if not present:
            continue
        out.append(f"\n{section.upper()}")
        for kind in present:
            items = by_kind[kind]
            out.append(f"  {KIND_TITLE[kind]}: {len(items)}")
            if kind == "reports_to_changed" and not verbose:     # group: many positions moving to the same new parent
                groups = collections.defaultdict(list)
                for c in items:
                    groups[(c["old"], c["new"])].append(c)
                for (old, new), g in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:cap]:
                    out.append(f"    {len(g)} now report to {new} (previously {old})" if len(g) > 1 else f"    {g[0]['detail']}")
                continue
            for c in items if verbose else items[:cap]:
                out.append(f"    - {c['detail']}")
            if not verbose and len(items) > cap:
                out.append(f"    ... and {len(items) - cap} more (use --verbose, or `socs history` after --apply)")
    return out


def write_changes(con, batch_id, changes):
    for c in changes:
        con.execute("INSERT INTO changes(batch_id, effective_date, kind, person_id, position_key, chart_file, old_value,"
                    " new_value, detail) VALUES (?,?,?,?,?,?,?,?,?)",
                    (batch_id, c["date"], c["kind"], c["person_id"], c["position_key"], c["chart_file"], c["old"], c["new"],
                     c["detail"]))


# ---------------------------------------------------------------- the engine shared by `load` and `update`
def process(source, db_path=DEFAULT_DB, mode="update", apply=False, rebuild=False, allow_older=False, verbose=False,
            parse=parse_chart, out=print, config_path=None):
    """Ingest a download. mode 'load': first load or new charts, refuses changed ones, always saved.
    mode 'update': newer versions supersede older ones; saved only with apply=True. Returns a dict for callers/tests.
    The organization's settings are read from `org.toml` next to the database (config_path overrides); the first run
    creates that file from what the PDFs show."""
    db_path = Path(db_path)
    if rebuild and mode == "load" and db_path.exists():
        db_path.unlink()
    con = connect(db_path)
    try:
        return _process(con, source, mode, apply, allow_older, verbose, parse, out,
                        Path(config_path) if config_path else config.path_for_db(db_path))
    finally:
        con.close()


def _process(con, source, mode, apply, allow_older, verbose, parse, out, config_path):
    result = {"changes": [], "applied": False, "added": [], "updated": []}
    with tempfile.TemporaryDirectory() as tmp:
        files, dupes = manifest.collect_pdfs(source, tmp)
        out(f"source: {source}  ({len(files)} PDFs, {len(dupes)} duplicate copies ignored)")
        cfg = config.load(config_path)
        if cfg is None:
            cfg = config.generate(files)
            if apply or mode == "load":
                config.save(cfg, config_path)
                out(f"created {config_path} from the {len(cfg.charts)} charts found"
                    f" (organization: {cfg.organization or 'not found'}). Check the division of each chart and edit the file if needed.")
            else:
                out(f"no {config_path} yet: it will be created from the {len(cfg.charts)} charts found when you apply")
        extract.configure(cfg.organization, cfg.markers)
        expected = cfg.expected()
        roster_name = cfg.roster_file
        ok, lines = manifest.check(source, cfg)
        out("\n".join("  " + l for l in lines))
        unlisted = {n: p for n, p in files.items() if n not in expected and n != roster_name}
        if unlisted:
            out(f"  {len(unlisted)} file(s) are not listed in {config_path}, so they were skipped. To include them, add:\n"
                + config.suggest_entries(unlisted))
        known = {r["sha256"]: r["file_name"] for r in con.execute("SELECT sha256, file_name FROM charts")}
        latest = {r["file_name"]: dict(r) for r in con.execute(
            "SELECT id, file_name, as_of_date FROM charts WHERE superseded_by IS NULL")}
        new_files, changed_files, same = [], [], 0
        for name, path in files.items():
            if name not in expected:
                continue
            digest = manifest.sha256(path)
            if digest in known:
                same += 1
            elif name in latest:
                changed_files.append(name)
            else:
                new_files.append(name)
        if changed_files and mode == "load":
            raise SystemExit(f"{changed_files[0]} is already in the database with different content. Use `socs update` to load"
                             " a newer version (it shows what changed first), or --rebuild to start the database again.")
        roster_pending = (bool(roster_name) and roster_name in files
                          and con.execute("SELECT 1 FROM roster_entries LIMIT 1").fetchone() is None)
        out(f"  {same} chart(s) unchanged, {len(changed_files)} newer version(s), {len(new_files)} new chart(s)")
        if not new_files and not changed_files and not roster_pending:
            out("nothing new to load")
            return result
        # the roster PDF is read when this download has it; otherwise the roster already stored in the database is used
        roster_ok = True
        try:
            roster_keys = (load_roster(files[roster_name]) if roster_name in files
                           else roster_keys_from_db(con))
        except RosterUnavailable as e:        # the roster is optional: carry on without it, and say so
            out(f"WARNING: the roster PDF was not read: {e}.\n  Charts are loaded without it (a few names that wrap across"
                " lines may be read differently, and roster cross-checks are skipped). Install poppler and run `socs update` again to add it.")
            roster_keys, roster_ok = roster_keys_from_db(con), False
        todo = [n for n in expected if n in new_files or n in changed_files]
        parsed = {}
        for n in todo:
            out(f"  reading {n} ...")
            parsed[n] = parse(files[n], expected[n], roster_keys)

        problems = []
        for n in changed_files:
            old, new = latest[n], parsed[n]
            if not new["as_of"]:
                problems.append(f"{n}: no as-of date found in the new version, so it cannot be placed in time")
            elif old["as_of_date"] and new["as_of"] < old["as_of_date"] and not allow_older:
                problems.append(f"{n}: the new version is dated {new['as_of']}, older than the loaded one ({old['as_of_date']});"
                                " use --allow-older to load it anyway")
            elif old["as_of_date"] and new["as_of"] == old["as_of_date"]:
                out(f"  note: {n} has new content but the same as-of date ({new['as_of']})")
        if problems:
            raise SystemExit("not loaded:\n  " + "\n  ".join(problems))

        initial = not known
        before = snapshot(con) if mode == "update" and not initial else None
        batch_id = con.execute("INSERT INTO batches(loaded_at, source, note) VALUES (?,?,?)",
                               (dt.datetime.now().isoformat(timespec="seconds"), str(source),
                                "initial load" if initial else ("update" if changed_files else "additional files"))).lastrowid
        loader = Loader(con, batch_id, cfg.organization)
        totals = collections.Counter()
        try:
            new_chart_ids = []
            for n in todo:
                prior = latest.get(n)
                chart_id, boxes, plc, edges = loader.insert_chart(parsed[n], supersedes=prior["id"] if prior else None)
                new_chart_ids.append(chart_id)
                totals.update(boxes=boxes, placements=plc, edges=edges, charts=1)
                (result["updated"] if prior else result["added"]).append(n)
            for name in unlisted:
                loader.issue("file_not_in_expected_list", name)
            for name in expected:
                if name not in files and name not in latest:
                    loader.issue("expected_chart_missing", name)
            if roster_pending and roster_ok:
                as_of, recs = parse_roster(files[roster_name])
                for r in recs:
                    con.execute("INSERT INTO roster_entries(batch_id, name, name_key, division, branch, supervisor,"
                                " supervisor_key, as_of_date) VALUES (?,?,?,?,?,?,?,?)",
                                (batch_id, clean_name(r["name"]), name_key(r["name"]), r["division"], r["branch"],
                                 r["supervisor"], name_key(r["supervisor"]), as_of))
                totals["roster_entries"] = len(recs)
            totals["roster_matched"] = match_roster(con, loader)
            totals["inferred_edges"] = infer_edges(con, new_chart_ids)   # needs the roster, so it runs after the matching
            totals["parent_conflicts"] = parent_conflicts(con, loader)
            if before is not None:
                new_dates = {n: parsed[n]["as_of"] for n in todo}
                result["changes"] = diff(before, snapshot(con), new_dates)
                out("\nCHANGE REPORT")
                out("\n".join("  " + l for l in format_report(result["changes"], verbose)))
            if apply or mode == "load":
                if before is not None:
                    write_changes(con, batch_id, result["changes"])
                con.commit()
                result["applied"] = True
            else:
                con.rollback()
                out("\nDRY RUN: nothing was written. Run again with --apply to record these changes.")
        except BaseException:
            con.rollback()
            raise
    if mode == "load" or initial:
        report(con, totals, loader, out)
    elif result["applied"]:
        out(f"\nApplied: {len(result['updated'])} chart(s) updated, {len(result['added'])} added, "
            f"{len(result['changes'])} changes recorded. Older versions are kept as history.")
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="folder or zip with the chart PDFs (and the roster PDF)")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--apply", action="store_true", help="keep the update (without it nothing is written)")
    ap.add_argument("--allow-older", action="store_true", help="accept a version dated earlier than the one loaded")
    ap.add_argument("--verbose", action="store_true", help="list every change, not only the first few of each kind")
    args = ap.parse_args(argv)
    process(args.source, args.db, mode="update", apply=args.apply, allow_older=args.allow_older, verbose=args.verbose)


if __name__ == "__main__":
    sys.exit(main())
