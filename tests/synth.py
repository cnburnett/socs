"""Synthetic org charts for the tests: tiny PDFs with invented people, drawn with plain PDF operators (no extra library).

A chart is a heading (14 pt, top left), an "As of" line, and boxes (8 pt text: name, title, class, position number)
joined by elbow connectors, which is the layout the parser reads. Nothing here comes from a real organization.
"""
import zipfile
from pathlib import Path

PAGE_W, PAGE_H = 612, 792
BOX_W, BOX_H = 100, 52


def _esc(text):
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class Box:
    """A person box. `lines` are the text lines inside it, top to bottom."""
    def __init__(self, key, x, top, lines):
        self.key, self.x, self.top, self.lines = key, x, top, lines

    @property
    def cx(self):
        return self.x + BOX_W / 2


def person(key, x, top, name, title, pos, cls="Band 3", extra=()):
    """A box with the usual lines: name, title (a list for several lines), class, position number, then `extra`."""
    title = [title] if isinstance(title, str) else list(title)
    return Box(key, x, top, [name, *title, cls, str(pos), *extra])


def _text(x, top, size, text):
    return f"BT /F1 {size} Tf {x:.1f} {PAGE_H - top - size:.1f} Td ({_esc(text)}) Tj ET\n"


def _line(x1, y1, x2, y2):
    return f"{x1:.1f} {PAGE_H - y1:.1f} m {x2:.1f} {PAGE_H - y2:.1f} l S\n"


def page_stream(heading, as_of, boxes, links):
    """Content stream of one page. `links` is a list of (parent key, [child keys]) drawn as elbow connectors."""
    s = "0.5 w\n"
    if heading:
        for i, line in enumerate(heading):
            s += _text(40, 30 + i * 18, 14, line)
    if as_of:
        s += _text(40, 30 + len(heading) * 18, 12, as_of)
    by_key = {b.key: b for b in boxes}
    for b in boxes:
        s += f"{b.x:.1f} {PAGE_H - b.top - BOX_H:.1f} {BOX_W} {BOX_H} re S\n"
        for i, line in enumerate(b.lines):
            s += _text(b.x + 4, b.top + 4 + i * 10, 8, line)
    for parent, kids in links:
        p = by_key[parent]
        kids = [by_key[k] for k in kids]
        mid = (p.top + BOX_H + min(k.top for k in kids)) / 2
        s += _line(p.cx, p.top + BOX_H, p.cx, mid)
        xs = [k.cx for k in kids] + [p.cx]
        if max(xs) > min(xs):
            s += _line(min(xs), mid, max(xs), mid)
        for k in kids:
            s += _line(k.cx, mid, k.cx, k.top)
    return s


def write_pdf(path, pages):
    """Write a PDF. `pages` is a list of content streams (see page_stream)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for stream in pages:
        page_no, content_no = len(objs) + 1, len(objs) + 2
        kids.append(f"{page_no} 0 R")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] /Contents {content_no} 0 R"
                    " /Resources << /Font << /F1 3 0 R >> >> >>")
        objs.append(f"<< /Length {len(stream.encode('latin-1'))} >>\nstream\n{stream}endstream")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = "%PDF-1.4\n", []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{n} 0 obj\n{body}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    Path(path).write_bytes(out.encode("latin-1"))


ORG = "Example Agency"
V1_DATE, V2_DATE = "As of October 2026", "As of December 1, 2026"


def chart(path, heading, as_of, boxes, links, page2=None, org=ORG):
    """One chart PDF. `page2` is an optional (boxes, links) continuation page with no heading."""
    pages = [page_stream(([org] if org else []) + heading, as_of, boxes, links)]
    if page2:
        pages.append(page_stream([], None, *page2))
    write_pdf(path, pages)


def leadership_chart(path, v=1, org=ORG):
    """Division One's leadership team: the executive director over the branch directors."""
    boxes = [person("ed", 250, 130, "Dana Cho", "Executive Director", 900001, "Band 5"),
             person("a", 120, 240, "Alex Rivera", "Director, Alpha Branch", 100001, "Band 4"),
             person("b", 380, 240, "Jordan Ellis", "Director, Bravo Branch", 200001, "Band 4")]
    links = [("ed", ["a", "b"])]
    if v == 2:                     # a new director, and Bravo Branch now reports to her
        boxes[2].top = 350
        boxes.append(person("r", 380, 240, "Robin Hale", "Director, Charlie Branch", 900002, "Band 4"))
        links = [("ed", ["a", "r"]), ("r", ["b"])]
    chart(path, ["Division One", "Leadership Team"], V2_DATE if v == 2 else V1_DATE, boxes, links, org=org)


def alpha_chart(path, v=1, org=ORG):
    """Alpha Branch: a director over a manager, a manager on a temporary assignment (under review), a vacancy and someone on leave."""
    people = {"sam": ("Sam Okafor", "Manager, Data", 100002), "priya": ("Priya Nair (TA)", ["Manager, Web", "Under Review"], 100003),
              "vac": ("VACANT", "Analyst", 100004), "lee": ("Lee Tran (LV)", "Analyst", 100005)}
    if v == 2:
        people["sam"] = ("Sam Okafor", "Senior Manager, Data", 100002)       # title changed
        people["priya"] = ("Priya Nair (LV)", "Manager, Web", 100003)        # now on leave
        people["vac"] = ("Zed Newcomer", "Analyst", 100004)                  # the vacancy is filled
        del people["lee"]                                                    # Lee moves to Division Two
        people["nova"] = ("Nova Hart", "Analyst", 100006)                    # a new position
    xs = {"sam": 20, "priya": 170, "vac": 320, "lee": 470, "nova": 470}
    boxes = [person("alex", 250, 130, "Alex Rivera", "Director, Alpha Branch", 100001, "Band 4")]
    boxes += [person(k, xs[k], 250, n, t, num, "Band 2") for k, (n, t, num) in people.items()]
    chart(path, ["Division One", "Alpha Branch"], V2_DATE if v == 2 else V1_DATE, boxes, [("alex", list(people))], org=org)


def bravo_chart(path, v=1, org=ORG):
    """Bravo Branch, with a continuation page: a team head with no connector up (the parser infers one) and a loose box."""
    boxes = [person("jordan", 250, 130, "Jordan Ellis", "Director, Bravo Branch", 200001, "Band 4"),
             person("morgan", 100, 250, "Morgan Reyes", "Team Lead", 200002),
             person("casey", 250, 250, "Casey Lin", "Developer", 200003, "Band 2"),
             person("devon", 400, 250, "Devon Shaw", "Analyst", 200007, "Band 2")]
    links = [("jordan", ["morgan", "casey", "devon"])]
    heading = ["Division One", "Bravo Branch"]
    if v == 2:
        heading = ["Division One", "Bravo Branch Services"]                     # the heading is renamed
        boxes[3].lines[0] = "VACANT"                                         # Devon leaves
        boxes[2].top = 360                                                   # Casey now reports to Morgan
        links = [("jordan", ["morgan", "devon"]), ("morgan", ["casey"])]
    page2 = ([person("quinn", 100, 130, "Quinn Abbott", "Team Lead", 200004), person("reese", 100, 250, "Reese Park", "Developer", 200005, "Band 2"),
              person("pat", 350, 130, "Pat Doyle", "Clerk", 200006, "Band 1")], [("quinn", ["reese"])])
    chart(path, heading, V2_DATE if v == 2 else V1_DATE, boxes, links, page2, org=org)


def division_two_chart(path, v=1, org=ORG):
    """A chart that is a division on its own (one heading line)."""
    boxes = [person("riley", 250, 130, "Riley Quinn", "Executive Director", 300001, "Band 5"),
             person("tay", 150, 250, "Taylor Brooks", "Analyst", 300002, "Band 2"),
             person("jamie", 350, 250, "Jamie Lin", "Analyst", 300003, "Band 2")]
    kids = ["tay", "jamie"]
    if v == 2:
        boxes.append(person("lee", 450, 250, "Lee Tran", "Analyst", 300004, "Band 2"))
        boxes[2].x = 300
        boxes[1].x = 150
        kids.append("lee")
    chart(path, ["Division Two"], "As of November 2026" if v == 1 else V2_DATE, boxes, [("riley", kids)], org=org)


def download(folder, v=1, org=ORG):
    """Write one download (a folder of chart PDFs) and return it. v=2 is the later download of the same charts."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    leadership_chart(folder / "d1_leadership.pdf", v, org)
    alpha_chart(folder / "d1_alpha.pdf", v, org)
    bravo_chart(folder / "d1_bravo.pdf", v, org)
    division_two_chart(folder / "d2.pdf", v, org)
    return folder


def zip_of(folder, zip_path):
    with zipfile.ZipFile(zip_path, "w") as z:
        for p in sorted(Path(folder).glob("*.pdf")):
            z.write(p, p.name)
    return Path(zip_path)
