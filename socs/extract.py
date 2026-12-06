"""Parser spike (milestone 1): pull person boxes out of org chart PDFs.

Usage:  .venv/bin/python -m socs.extract FILE.pdf [FILE.pdf ...] [--out data/derived/spike_boxes.csv]

Read-only on the PDFs. Writes a CSV and prints counts and failures. No database yet.
"""
import argparse
import collections
import csv
import re
import subprocess
import sys
from pathlib import Path

import pdfplumber

DEPT_PAT = r"\d{2,3}-\s?\d{3,5}(?:/\d+)?"
DEPT_RE = re.compile(rf"^{DEPT_PAT}$")
POS_RE = re.compile(rf"^(\d{{1,7}}|TBD|TDB)(?:\s+\(([A-Za-z]+)\))?(?:\s+({DEPT_PAT}))?$")
CLASS_RE = re.compile(r"^(Band\s*\d+|[A-Z]{2,5}(?:\s[A-Z]{1,2})?\s?\d{1,2}R?|EXEC\s*ADMIN)$")
UNDER_REVIEW_RE = re.compile(r"under\s+re[a-z]{3,5}\b", re.I)  # includes the typo "Under Reivew"
VACANT_RE = re.compile(r"^\(?vacant\b", re.I)

# The words a chart prints with a name, per meaning. Downstream code only sees the canonical tokens on the right.
CANON = {"acting": "TA", "base": "BASE", "leave": "LV", "auxiliary": "AUX"}
DEFAULT_MARKERS = {"acting": ["TA"], "base": ["Base"], "leave": ["LV"], "auxiliary": ["Aux"]}
HEADER_RE = MARKER_ONLY_RE = PREFIX_RE = MARKER_RE = None
ORGANIZATION = ""
_CANON_BY_WORD = {}


def configure(organization="", markers=None):
    """Set the organization's conventions: the header line to ignore (the organization name printed above a chart's
    heading) and the marker words. Called with the settings from org.toml; the defaults suit charts that print
    (TA), (Base), (LV) and (Aux) after a name."""
    global HEADER_RE, MARKER_ONLY_RE, PREFIX_RE, MARKER_RE, ORGANIZATION, _CANON_BY_WORD
    ORGANIZATION = organization or ""
    markers = {**DEFAULT_MARKERS, **(markers or {})}
    _CANON_BY_WORD = {w.lower(): CANON[k] for k, ws in markers.items() if k in CANON for w in ws}
    words = sorted(_CANON_BY_WORD, key=len, reverse=True)
    word = "|".join(re.escape(w) for w in words) or r"(?!)"
    dash = "|".join(re.escape(w) for w in sorted((w for w, c in _CANON_BY_WORD.items() if c in ("BASE", "TA")), key=len, reverse=True)) or r"(?!)"
    HEADER_RE = re.compile(rf"^{re.escape(organization)}\b", re.I) if organization else re.compile(r"(?!)")
    MARKER_ONLY_RE = re.compile(rf"^\(({word})\)$", re.I)
    PREFIX_RE = re.compile(rf"^({word}):\s*", re.I)   # some charts print "TA: Name" instead of "Name (TA)"
    MARKER_RE = re.compile(rf"\(({word})\)|\s-\s*({dash})\b", re.I)


def canon(word):
    """The canonical marker token (TA, BASE, LV or AUX) for a word as printed on a chart."""
    return _CANON_BY_WORD.get(word.lower(), word.upper())


configure()
DATE_RE = re.compile(
    r"((?:As of|UPDATED:?)?\s*(?:January|February|March|April|May|June|July|August|"
    r"September|October|November|December)\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?20\d\d)", re.I)

FIELDS = ["file", "page", "x0", "top", "x1", "bottom", "name", "name_method", "markers",
          "title", "class", "position_number", "position_note", "dept_id", "also_listed", "vacant", "under_review", "raw_lines"]


def _norm(s):
    return re.sub(r"[^a-z ]", "", s.lower()).strip()


def _roster_key(name):
    """(first, last) lowercase tokens of a roster name, or None when it has fewer than two words."""
    toks = _norm(MARKER_RE.sub("", name).strip()).split()
    return (toks[0], toks[-1]) if len(toks) >= 2 else None


class RosterUnavailable(Exception):
    """The roster PDF cannot be read because poppler's `pdftotext` is not installed."""


def pdftotext(path):
    """The text of a PDF in layout mode, read with poppler's `pdftotext` (needed only for the optional roster PDF)."""
    try:
        return subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout
    except FileNotFoundError:
        raise RosterUnavailable("poppler's `pdftotext` was not found on your PATH (install poppler: macOS `brew install poppler`, "
                                "Windows: a poppler build from https://github.com/oschwartz10612/poppler-windows, then open a new terminal)") from None


def load_roster(path=None):
    """Set of (first, last) lowercase tokens from the roster PDF, used to resolve wrapped names.

    Empty when there is no path or the file does not exist (the roster is optional).
    """
    keys = set()
    if path is None or not Path(path).exists():
        return keys
    text = pdftotext(path)
    for line in text.splitlines():
        if not line or line[0].isspace() or line.startswith("Name ") or "Org Chart Legend" in line:
            continue
        key = _roster_key(re.split(r"\s{2,}", line.strip())[0])
        if key:
            keys.add(key)
    return keys


def roster_keys_from_db(con):
    """The same name keys, from the roster stored in the database (the roster PDF may be gone from newer downloads)."""
    return {k for (n,) in con.execute("SELECT name FROM roster_entries") if (k := _roster_key(n))}


def default_roster(db_path="data/socs.db"):
    """Roster keys for the spike commands: from the database if there is one, otherwise none."""
    if not Path(db_path).exists():
        return set()
    import sqlite3
    con = sqlite3.connect(db_path)
    try:
        return roster_keys_from_db(con)
    except sqlite3.Error:
        return set()
    finally:
        con.close()


def _lines(chars, tol=2.5):
    """Group chars into text lines by vertical position."""
    rows = []
    for ch in sorted(chars, key=lambda c: (c["top"], c["x0"])):
        if rows and abs(rows[-1][0] - ch["top"]) <= tol:
            rows[-1][1].append(ch)
        else:
            rows.append([ch["top"], [ch]])
    out = []
    for _, chs in rows:
        chs.sort(key=lambda c: c["x0"])
        text = "".join(c["text"] for c in chs)
        text = re.sub(r"\s+", " ", text).strip()
        if text:
            out.append(text)
    return out


def _split_name_title(lines, roster):
    """Return (name, method, title_lines). Name may wrap over two lines."""
    if not lines:
        return "", "none", []
    first = lines[0]
    if VACANT_RE.match(first):
        return "", "vacant", lines[1:]
    if len(lines) >= 2 and roster:
        for n in (1, 2):
            cand = " ".join(lines[:n])
            toks = _norm(MARKER_RE.sub("", cand)).split()
            if len(toks) >= 2 and (toks[0], toks[-1]) in roster:
                return " ".join(lines[:n]), f"roster{n}", lines[n:]
    # Wrapped name that is not in the roster: a lone word or one ending in an initial continues on line 2.
    words = re.sub(r"\([^)]*\)", " ", first).split()  # a nickname in parentheses is not a word of the name
    if len(lines) >= 2 and (len(words) == 1 or first.rstrip().endswith(".")):
        return f"{first} {lines[1]}", "wrap_heuristic", lines[2:]
    return first, "first_line", lines[1:]


def parse_box(lines, roster):
    row = {k: "" for k in FIELDS}
    if HEADER_RE.match(lines[0]):
        row["name_method"] = "header"
        row["raw_lines"] = " | ".join(lines)
        return row
    rest = list(lines)
    # Position number: scan from the bottom. Anything after it is an extra person (e.g. someone on leave).
    for i in range(len(rest) - 1, -1, -1):
        if i == len(rest) - 1 and DEPT_RE.match(rest[i]) and i > 0 and POS_RE.match(rest[i - 1]):
            continue
        if (m := POS_RE.match(rest[i])):
            row["position_number"] = m.group(1).upper().replace("TDB", "TBD")
            row["position_note"] = m.group(2) or ""
            row["dept_id"] = m.group(3) or (rest[i + 1] if i + 1 < len(rest) and DEPT_RE.match(rest[i + 1]) else "")
            tail = rest[i + 1:]
            if tail and DEPT_RE.match(tail[0]):
                tail = tail[1:]
            row["also_listed"] = " ".join(tail)
            rest = rest[:i]
            break
    if rest and CLASS_RE.match(rest[-1]):
        row["class"] = rest.pop()
    markers = []
    if len(rest) > 1 and MARKER_ONLY_RE.match(rest[1]):  # marker on its own line after the name
        markers.append(canon(MARKER_ONLY_RE.match(rest[1]).group(1)))
        rest.pop(1)
    if len(rest) > 1 and rest[0].endswith("-"):  # hyphenated surname wrapped onto the next line
        rest[0:2] = [rest[0] + rest[1]]
    if rest and (m := PREFIX_RE.match(rest[0])):
        markers.append(canon(m.group(1)))
        rest[0] = rest[0][m.end():]
    name, method, title = _split_name_title(rest, roster)
    markers += [canon(m.group(1) or m.group(2)) for m in MARKER_RE.finditer(name)]
    row["markers"] = ",".join(markers)
    row["name"] = MARKER_RE.sub("", name).strip()
    row["name_method"] = method
    row["title"] = re.sub(r"\s+", " ", UNDER_REVIEW_RE.sub("", " ".join(title))).strip()
    row["vacant"] = "1" if method == "vacant" else ""
    row["under_review"] = "1" if UNDER_REVIEW_RE.search(" ".join(lines)) else ""
    row["raw_lines"] = " | ".join(lines)
    return row


def person_boxes(page):
    """Distinct rectangles of person-box size (charts draw each box more than once)."""
    seen, boxes = set(), []
    for r in page.rects:
        k = tuple(round(v) for v in (r["x0"], r["top"], r["x1"], r["bottom"]))
        w, h = k[2] - k[0], k[3] - k[1]
        if k in seen or not (60 < w < 200 and h > 30):
            continue
        seen.add(k)
        boxes.append(k)
    return boxes


def extract_pdf(path, roster):
    rows, header = [], ""
    with pdfplumber.open(path) as pdf:
        for pn, page in enumerate(pdf.pages, 1):
            page = page.dedupe_chars()
            if pn == 1:
                m = DATE_RE.search(page.extract_text() or "")
                header = m.group(1).strip() if m else ""
            for k in person_boxes(page):
                crop = page.crop(k, strict=False)
                lines = _lines(crop.chars)
                if not lines:
                    continue
                row = parse_box(lines, roster)
                row.update(file=Path(path).name, page=pn, x0=k[0], top=k[1], x1=k[2], bottom=k[3])
                rows.append(row)
    return rows, header


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdfs", nargs="+")
    ap.add_argument("--out", default="data/derived/spike_boxes.csv")
    ap.add_argument("--drop-headers", action="store_true", default=True)
    ap.add_argument("--show", type=int, default=6, help="sample no-position-number boxes to print per file")
    args = ap.parse_args(argv)

    roster = default_roster()
    print(f"roster name keys: {len(roster)}")
    all_rows = []
    for p in args.pdfs:
        rows, header = extract_pdf(p, roster)
        all_rows += rows
        n = len(rows)
        pos = sum(1 for r in rows if r["position_number"])
        vac = sum(1 for r in rows if r["vacant"])
        nopos = [r for r in rows if not r["position_number"]]
        meth = collections.Counter(r["name_method"] for r in rows)
        print(f"\n== {Path(p).name}  as-of: {header or '(none found)'}")
        print(f"   boxes={n} with_pos#={pos} vacant={vac} no_pos#={len(nopos)} name_methods={dict(meth)}")
        for r in nopos[: args.show]:
            print(f"   no-pos p{r['page']}: {r['raw_lines']}")
    all_rows = [r for r in all_rows if r["name_method"] != "header"] if args.drop_headers else all_rows
    n = len(all_rows)
    pos = sum(1 for r in all_rows if r["position_number"])
    print(f"\nTOTAL boxes={n} with_pos#={pos} ({100*pos//max(n,1)}%) vacant={sum(1 for r in all_rows if r['vacant'])} "
          f"no_pos#={n-pos} placeholder_pos#={sum(1 for r in all_rows if r['position_number'] in ('0','TBD'))} "
          f"under_review={sum(1 for r in all_rows if r['under_review'])} name_methods={dict(collections.Counter(r['name_method'] for r in all_rows))}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(all_rows)
    print(f"\nwrote {len(all_rows)} rows to {args.out}")


if __name__ == "__main__":
    sys.exit(main())
