"""Milestone 2: infer reports-to from the connector lines and curves on each chart page.

Each connector is a straight line or an elbow curve. One end touches the bottom edge of the parent box;
the other end touches the top edge (or the left/right edge, for stacked lists) of the child box.
Connectors that share a free end point (a junction) are grouped into one component. A component with
exactly one parent box gives one edge per child; anything else is flagged, not guessed.

Usage: .venv/bin/python -m socs.reporting FILE.pdf [FILE.pdf ...] [--out data/derived/edges.csv]
"""
import argparse
import collections
import csv
import sys
from pathlib import Path

import pdfplumber

from socs.extract import default_roster, extract_pdf, person_boxes

TOL = 4.0  # points: how close an end point must be to a box edge
JOIN = 2.5  # points: junction merge distance

EDGE_FIELDS = ["file", "page", "child_pos", "child_name", "parent_pos", "parent_name", "kind", "confidence", "note"]


def _touch(pt, box):
    """Which edge of box (x0, top, x1, bottom) the point touches, or None."""
    x, y = pt
    x0, t, x1, b = box
    inside_x = x0 - TOL <= x <= x1 + TOL
    inside_y = t - TOL <= y <= b + TOL
    if inside_x and abs(y - b) <= TOL:
        return "bottom"
    if inside_x and abs(y - t) <= TOL:
        return "top"
    if inside_y and abs(x - x0) <= TOL:
        return "left"
    if inside_y and abs(x - x1) <= TOL:
        return "right"
    return None


def _inside(pt, box):
    """True when pt is strictly inside the box, clear of its edges."""
    x, y = pt
    x0, t, x1, b = box
    return x0 + TOL < x < x1 - TOL and t + TOL < y < b - TOL


def _end_role(walk, boxes):
    """Role of the box at the start of this polyline: (box_idx, 'bottom') for a parent, (box_idx, edge) for a child.

    The end point must touch or sit inside a box. Then follow the path to the first point clear of that box:
    leaving below the box means the connector hangs from it (parent); leaving above or beside means the
    connector arrives at it from there (child).
    """
    pt = walk[0]
    for bi, box in enumerate(boxes):
        if not (_touch(pt, box) or _inside(pt, box)):
            continue
        x0, t, x1, b = box
        for q in walk:
            if q[1] > b + TOL:
                return bi, "bottom"
            if q[1] < t - TOL:
                return bi, "top"
            if q[0] < x0 - TOL:
                return bi, "left"
            if q[0] > x1 + TOL:
                return bi, "right"
        return bi, _touch(pt, box) or "inside"
    return None


def _arrow_tips(page):
    """Filled arrowhead triangles: small fill-only shapes. Returns their vertex lists."""
    tris = []
    for c in page.curves:
        pts = [tuple(p) for p in (c.get("pts") or [])]
        if c.get("fill") and not c.get("stroke", True) and 3 <= len(pts) <= 4 and \
                (c["x1"] - c["x0"]) <= 12 and (c["bottom"] - c["top"]) <= 12:
            tris.append(pts)
    return tris


def connectors(page):
    """Every line and curve on the page as a polyline (list of points), de-duplicated.

    Where an arrowhead sits at an end, the end is extended to the arrow tip (the line stops short of the box).
    """
    tris = _arrow_tips(page)
    out, seen = [], set()
    for obj in list(page.lines) + list(page.curves):
        if obj.get("fill") and not obj.get("stroke", True):
            continue
        pts = [tuple(p) for p in (obj.get("pts") or [])]
        if len(pts) < 2:
            continue
        key = tuple((round(x), round(y)) for x, y in pts)
        if key in seen or key[0] == key[-1]:
            continue
        seen.add(key)
        for end in (0, -1):
            e = pts[end]
            for tri in tris:
                if any(abs(v[0] - e[0]) <= 4 and abs(v[1] - e[1]) <= 4 for v in tri):
                    tip = max(tri, key=lambda v: (v[0] - e[0]) ** 2 + (v[1] - e[1]) ** 2)
                    if end == 0:
                        pts.insert(0, tip)
                    else:
                        pts.append(tip)
                    break
        out.append(pts)
    return out


def _dist_to_segment(pt, a, b):
    (px, py), (ax, ay), (bx, by) = pt, a, b
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    cx, cy = ax + t * dx, ay + t * dy
    return ((px - cx) ** 2 + (py - cy) ** 2) ** 0.5


def _on_polyline(pt, poly):
    return any(_dist_to_segment(pt, poly[i], poly[i + 1]) <= JOIN for i in range(len(poly) - 1))


def find_edges(page, boxes):
    """Return (edges, notes). edges: list of (parent_idx, child_idx, kind); boxes: list of (x0, top, x1, bottom).

    Connectors are polylines. Two connectors belong together when an end point of one lies on the path of
    the other (T-junctions on a trunk line included). Each group of connectors is then read as one tree:
    the box touched at its bottom edge is the parent, every other box touched is a child.
    """
    conns = connectors(page)
    n = len(conns)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        ends = (conns[i][0], conns[i][-1])
        for j in range(n):
            if i != j and any(_on_polyline(e, conns[j]) for e in ends):
                parent[find(i)] = find(j)

    comps = collections.defaultdict(list)
    for ci in range(n):
        comps[find(ci)].append(ci)

    edges, notes = [], []
    for members in comps.values():
        parents, children = {}, {}
        for ci in members:
            poly = conns[ci]
            for walk in (poly, poly[::-1]):
                hit = _end_role(walk, boxes)
                if hit:
                    bi, role = hit
                    (parents if role == "bottom" else children)[bi] = role
        for bi in set(parents) & set(children):
            children.pop(bi)
        touched = set(parents) | set(children)
        if len(touched) < 2:
            continue
        kind = "direct" if len(members) == 1 else "junction"
        found = None
        if len(parents) == 1 and children:
            (p,) = parents
            # Sanity: a child may sit beside its parent (same height, e.g. an assistant) but never above it.
            # If one does, the direction was read wrong.
            if any(boxes[c][1] < boxes[p][1] - TOL for c in children):
                found = None
            else:
                found = [(p, c, kind if boxes[c][1] - boxes[p][1] > TOL else "side") for c in children]
        if found is None and not (len(parents) == 1 and children and len(members) == 1 and False):
            # Fallback: the box that sits clearly above every other touched box is the parent.
            top = min(touched, key=lambda bi: boxes[bi][1])
            others = [bi for bi in touched if bi != top]
            if others and all(boxes[bi][1] - boxes[top][1] > TOL for bi in others):
                found = [(top, c, "side" if len(members) == 1 else "topmost") for c in others]
        if found:
            edges.extend(found)
        else:
            what = "multi_parent" if len(parents) > 1 else ("no_parent" if not parents else "no_child")
            notes.append((what, sorted(touched), members))
    # Tie-break for boxes side by side at the same height (e.g. an assistant beside an executive): the box that is
    # already a parent elsewhere on the page is the parent.
    already_parents = {pb for pb, _c, _k in edges}
    still = []
    for what, touched, members in notes:
        cands = [bi for bi in touched if bi in already_parents]
        if what in ("no_parent", "multi_parent") and len(cands) == 1:
            edges.extend((cands[0], c, "side_tie") for c in touched if c != cands[0])
        else:
            still.append((what, touched, members))
    return edges, still


def analyze_pdf(path, roster):
    """Person boxes, reporting edges and flags for one chart.

    Returns (rows, edges, flags, as_of_raw). rows: person boxes (headers removed), each with its page.
    edges: dicts {page, parent, child, kind} where parent and child are indexes into rows.
    """
    all_rows, as_of = extract_pdf(path, roster)
    rows = [r for r in all_rows if r["name_method"] != "header"]
    by_page = collections.defaultdict(list)  # page -> [row index]
    for i, r in enumerate(rows):
        by_page[r["page"]].append(i)
    edges, flags = [], []
    with pdfplumber.open(path) as pdf:
        for pn, page in enumerate(pdf.pages, 1):
            idx = by_page.get(pn, [])
            if not idx:
                continue
            boxes = [(rows[i]["x0"], rows[i]["top"], rows[i]["x1"], rows[i]["bottom"]) for i in idx]
            found, notes = find_edges(page, boxes)
            for p_, c_, kind in found:
                edges.append({"page": pn, "parent": idx[p_], "child": idx[c_], "kind": kind})
            for what, touched, _m in notes:
                flags.append((Path(path).name, pn, what, [rows[idx[i]]["raw_lines"][:50] for i in touched]))
    return rows, edges, flags, as_of


def _label(r):
    return r["name"] or ("VACANT" if r["vacant"] else "")


def reporting_for_pdf(path, roster):
    rows, edges, flags, _ = analyze_pdf(path, roster)
    name = Path(path).name
    out, has_parent = [], set()
    for e in edges:
        rp, rc = rows[e["parent"]], rows[e["child"]]
        has_parent.add(e["child"])
        out.append({"file": name, "page": e["page"], "child_pos": rc["position_number"], "child_name": _label(rc),
                    "parent_pos": rp["position_number"], "parent_name": _label(rp), "kind": e["kind"],
                    "confidence": "high" if e["kind"] == "direct" else "medium", "note": ""})
    for i, r in enumerate(rows):
        if i not in has_parent:  # page roots: their parent is on another page or chart, or the line was missed
            out.append({"file": name, "page": r["page"], "child_pos": r["position_number"], "child_name": _label(r),
                        "parent_pos": "", "parent_name": "", "kind": "root", "confidence": "",
                        "note": "no incoming connector on this page"})
    return out, flags


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdfs", nargs="+")
    ap.add_argument("--out", default="data/derived/edges.csv")
    args = ap.parse_args(argv)
    roster = default_roster()
    allrows, allflags = [], []
    for p in args.pdfs:
        rows, flags = reporting_for_pdf(p, roster)
        allrows += rows
        allflags += flags
        e = sum(1 for r in rows if r["kind"] != "root")
        rt = sum(1 for r in rows if r["kind"] == "root")
        print(f"{Path(p).name:55s} edges={e:4d} page_roots={rt:3d} flags={len(flags)}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=EDGE_FIELDS)
        w.writeheader()
        w.writerows(allrows)
    print(f"\nTOTAL edges={sum(1 for r in allrows if r['kind'] != 'root')} page_roots={sum(1 for r in allrows if r['kind']=='root')} flags={len(allflags)}")
    kinds = collections.Counter(f[2] for f in allflags)
    print("flag types:", dict(kinds))
    for f in allflags[:12]:
        print("  flag:", f)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    sys.exit(main())
