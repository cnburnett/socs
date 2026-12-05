"""The organization's settings: a local file (`org.toml`, next to the database) created the first time a set of charts is loaded.

What the tool finds in the PDFs goes into the file (the organization name, each chart's heading, its division and
kind, a roster PDF if there is one). What cannot be found in a PDF is left for the owner to edit (the "stale before"
date, the words a chart uses for markers). Later runs read the file and never overwrite it.

    [organization]
    name = "Example Agency"          # printed above every chart's heading; dropped from headings
    [settings]
    stale_before = ""                # ISO date; a chart dated earlier gets a caution. Empty means no caution
    roster_file = ""                 # file name of an older roster PDF, if the download has one
    [markers]                        # the words a chart prints after a name, per meaning (case does not matter)
    acting = ["TA"]
    base = ["Base"]
    leave = ["LV"]
    auxiliary = ["Aux"]
    [[charts]]
    file = "branch_a.pdf"
    title = "Branch A"
    division = "Division One"
    category = "Division One"
    kind = "chart"                   # "chart", or "admo" for a leadership-team chart
"""
import collections
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_PATH = Path("data/org.toml")
DEFAULT_MARKERS = {"acting": ["TA"], "base": ["Base"], "leave": ["LV"], "auxiliary": ["Aux"]}
LEADERSHIP_RE = re.compile(r"\bADMO\b|\bSLT\b|leadership team", re.I)
DATE_LINE_RE = re.compile(r"^(as of|updated)\b|^(january|february|march|april|may|june|july|august|september|october|"
                          r"november|december)\b.*\b20\d\d", re.I)
KINDS = ("chart", "admo")


@dataclass
class Config:
    organization: str = ""
    stale_before: str = ""
    roster_file: str = ""
    markers: dict = field(default_factory=lambda: {k: list(v) for k, v in DEFAULT_MARKERS.items()})
    charts: list = field(default_factory=list)       # dicts: file, title, division, category, kind
    path: Path = None

    def expected(self):
        """{file name: dict(kind, category, division, listing_title, file_name)}, the shape the loader uses for a chart."""
        return {c["file"]: {"kind": c["kind"], "category": c["category"], "division": c["division"],
                            "listing_title": c["title"], "file_name": c["file"]} for c in self.charts}


def path_for_db(db_path):
    """The config file that goes with a database: `org.toml` in the same folder."""
    return Path(db_path).parent / "org.toml"


def path_for_connection(con):
    """The config file that goes with an open SQLite connection (None for an in-memory database)."""
    for _, name, file in con.execute("PRAGMA database_list"):
        if name == "main" and file:
            return path_for_db(file)
    return None


def load(path=DEFAULT_PATH):
    """Read the config file; None when it does not exist yet."""
    path = Path(path) if path else None
    if path is None or not path.exists():
        return None
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    org, st = data.get("organization", {}), data.get("settings", {})
    markers = {k: list(v) for k, v in DEFAULT_MARKERS.items()}
    for k, v in (data.get("markers") or {}).items():
        if k in markers:
            markers[k] = [str(x) for x in v]
    charts = []
    for c in data.get("charts", []):
        kind = c.get("kind", "chart")
        if kind not in KINDS:
            raise SystemExit(f"{path}: chart {c.get('file')!r} has kind {kind!r}; use one of {KINDS}")
        division = c.get("division") or c.get("title") or Path(c["file"]).stem
        charts.append({"file": c["file"], "title": c.get("title") or division, "division": division,
                       "category": c.get("category") or division, "kind": kind})
    return Config(organization=org.get("name", ""), stale_before=st.get("stale_before", ""),
                  roster_file=st.get("roster_file", ""), markers=markers, charts=charts, path=path)


def _q(value):
    return json.dumps(str(value), ensure_ascii=False)


def dumps(cfg):
    out = ["# Settings for this organization. Created by `socs load` from the charts it found; edit freely, it is read on every run.",
           "# Charts are grouped into divisions by the `division` field: fix any guess that grouped them wrongly.", "",
           "[organization]", f"name = {_q(cfg.organization)}   # printed above every chart's heading; empty if none was found", "",
           "[settings]",
           f"stale_before = {_q(cfg.stale_before)}   # YYYY-MM-DD; a chart dated earlier gets a caution. Empty means none",
           f"roster_file = {_q(cfg.roster_file)}   # file name of an older roster PDF, if the download has one", "",
           "[markers]   # the words a chart prints with a name; case does not matter"]
    for k, v in cfg.markers.items():
        out.append(f"{k} = [{', '.join(_q(x) for x in v)}]")
    for c in cfg.charts:
        out += ["", _chart_toml(c)]
    return "\n".join(out) + "\n"


def _chart_toml(c):
    return "\n".join(["[[charts]]", f"file = {_q(c['file'])}", f"title = {_q(c['title'])}", f"division = {_q(c['division'])}",
                      f"category = {_q(c['category'])}", f"kind = {_q(c['kind'])}", ""])


def save(cfg, path=None):
    path = Path(path or cfg.path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps(cfg), encoding="utf-8")
    cfg.path = path
    return path


def heading_lines(pdf):
    """The heading printed at the top left of page 1 (14 pt text; the person boxes use 8 pt), up to the date line."""
    page = pdf.pages[0]
    box = page.crop((0, 0, page.width * 0.45, page.height * 0.25), strict=False)
    box = box.filter(lambda o: o["object_type"] != "char" or o.get("size", 0) >= 11)
    lines = []
    for line in (box.extract_text() or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if DATE_LINE_RE.match(line):
            break
        lines.append(line)
    return lines


def is_roster(pdf):
    """A roster is a list, not a chart: no person boxes, and a Name / Division / Branch / Supervisor table."""
    from socs.extract import person_boxes
    page = pdf.pages[0]
    text = page.extract_text() or ""
    return not person_boxes(page) and all(w in text for w in ("Name", "Division", "Branch", "Supervisor"))


def guess_chart(file_name, lines, organization):
    """One [[charts]] entry guessed from a chart's heading lines: organization, division, then the unit."""
    rest = [l for l in lines if not (organization and l.lower() == organization.lower())][:4]
    if len(rest) >= 2:
        division, title = rest[0], " / ".join(rest[1:])
    elif rest:
        division = title = rest[0]
    else:
        division = title = Path(file_name).stem
    kind = "admo" if LEADERSHIP_RE.search(title) else "chart"
    return {"file": file_name, "title": title, "division": division, "category": division, "kind": kind}


def generate(files):
    """A new Config from {file name: path} of a download: what the PDFs show, with a guess at the grouping."""
    import pdfplumber
    headings, roster = {}, ""
    for name, path in sorted(files.items()):
        with pdfplumber.open(path) as pdf:
            if is_roster(pdf):
                roster = roster or name
            else:
                headings[name] = heading_lines(pdf)
    firsts = collections.Counter(l[0] for l in headings.values() if l)
    organization = ""
    if firsts:
        top, n = firsts.most_common(1)[0]
        if n >= 2 and n == len(headings):      # printed above every chart, so it is the organization, not a division
            organization = top
    cfg = Config(organization=organization, roster_file=roster)
    cfg.charts = [guess_chart(n, l, organization) for n, l in headings.items()]
    return cfg


def suggest_entries(files):
    """TOML text for charts in a later download that the config does not list yet (to paste into the file)."""
    return "\n".join(_chart_toml(c) for c in generate(files).charts)
