"""A local web page with a search bar. Usage: socs serve [--port 8765] [--db data/socs.db]

Runs only on this computer (127.0.0.1), only reads people and charts from the database (it never changes them), and sends nothing anywhere else.
"""
import argparse
import json
import re
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import DISCLAIMER, history, role, unit, where
from .db import DEFAULT_DB, connect

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Simple Org Chart Search (SOCS)</title>
<style>
:root { color-scheme: light dark; --bg:#fff; --fg:#1d2733; --muted:#5d6b7a; --line:#d5dbe2; --accent:#0b5cad; --card:#f5f7fa; }
@media (prefers-color-scheme: dark) { :root { --bg:#14181d; --fg:#e6ebf0; --muted:#9aa7b4; --line:#2c343d; --accent:#6db3f2; --card:#1c222a; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:16px/1.5 system-ui, sans-serif; }
main { max-width:52rem; margin:0 auto; padding:2rem 1rem 4rem; }
h1 { font-size:1.25rem; margin:0 0 .25rem; }
.sub { color:var(--muted); margin:0 0 1.25rem; font-size:.9rem; }
input { width:100%; padding:.75rem 1rem; font:inherit; color:inherit; background:var(--card); border:1px solid var(--line); border-radius:8px; }
input:focus { outline:2px solid var(--accent); border-color:transparent; }
.hint { color:var(--muted); font-size:.85rem; margin:.4rem 0 1rem; }
.list { display:flex; flex-direction:column; gap:.4rem; margin:1rem 0; }
.cand { text-align:left; padding:.6rem .9rem; background:var(--card); color:inherit; border:1px solid var(--line); border-radius:8px; font:inherit; cursor:pointer; }
.cand:hover, .cand.on { border-color:var(--accent); }
.cand b { display:block; } .cand span { color:var(--muted); font-size:.9rem; }
.tabs { display:flex; gap:.5rem; margin:1rem 0 .5rem; }
.tabs button { padding:.3rem .8rem; border:1px solid var(--line); background:none; color:inherit; border-radius:99px; font:inherit; cursor:pointer; }
.tabs button.on { background:var(--accent); border-color:var(--accent); color:#fff; }
hr { border:0; border-top:1px solid var(--line); margin:2.5rem 0 1.5rem; }
h2 { font-size:1.1rem; margin:0 0 .5rem; }

.more { font-size:.9rem; }
.more a { color:var(--accent); }
.about ol, .about ul { padding-left:1.25rem; } .about li { margin:.4rem 0; }
.about code { font:13px ui-monospace, Menlo, monospace; background:var(--card); border:1px solid var(--line); border-radius:4px; padding:.1rem .35rem; }
button.toggle { all:unset; font:inherit; font-weight:600; color:var(--accent); cursor:pointer; }
button.toggle:hover { text-decoration:underline; }
button.toggle:focus-visible { outline:2px solid var(--accent); outline-offset:2px; border-radius:3px; }
a.plink { color:var(--accent); text-decoration:underline dotted; text-underline-offset:3px; cursor:pointer; }
a.plink:hover { text-decoration:underline; }
pre { white-space:pre-wrap; background:var(--card); border:1px solid var(--line); border-radius:8px; padding:1rem; font:14px/1.5 ui-monospace, Menlo, monospace; margin:0; }
</style></head><body><main>
<h1>Simple Org Chart Search (SOCS)</h1>
<p class="sub">Search the loaded charts by name, team, job title or classification. Runs on this computer only.</p>
<p class="sub disclaimer">__DISCLAIMER__</p>
<input id="q" type="search" placeholder="Name, team, job title or classification, e.g. Jane Smith, part of a team name, business analyst, ISL 27R" autofocus autocomplete="off">
<div class="hint">First then last name (initials are fine). For last name first, use a comma. One word searches either name. A team name (or part of one) lists everyone on that team's chart. A job title or classification (e.g. <i>business analyst</i>, <i>ISL 27R</i>) lists everyone who holds it.</div>
<div id="list" class="list"></div>
<div id="tabs" class="tabs" hidden><button id="tw" class="on">Where</button><button id="th">History</button></div>
<pre id="out" hidden></pre>
<hr>
<section class="about">
<h2><button type="button" class="toggle" aria-expanded="false" aria-controls="d-about">About</button></h2>
<p>A local search tool for org charts published as PDFs, built from the chart PDFs you download, that shows where each person works, who they report to, and how relationships have changed.</p>
<div id="d-about" class="more" hidden>
<p><b>To load a new set of PDFs (as a zip):</b></p>
<ol>
<li>Download the charts as a zip, and save it in the project's <code>data &gt; source</code> folder (for example <code>data/source/MY-ORG-CHARTS-20##-##-##.zip</code>). The zip is not unpacked; the tool reads it directly.</li>
<li>Open a terminal in the project folder. Check the download: <code>bin/socs check data/source/MY-ORG-CHARTS-20##-##-##.zip</code></li>
<li>Preview what changed (this saves nothing): <code>bin/socs update data/source/MY-ORG-CHARTS-20##-##-##.zip</code></li>
<li>If the report looks right, save it: <code>bin/socs update data/source/MY-ORG-CHARTS-20##-##-##.zip --apply</code></li>
<li>Reload this page. Data from older uploads stay in the database, so the History tab can show what changed between downloads.</li>
</ol>
</div>
</section>
<section class="about" style="margin-top:1.5rem">
<h2><button type="button" class="toggle" aria-expanded="false" aria-controls="d-app">App</button></h2>
<p>A small Python program that reads the chart PDFs into a local SQLite database and answers questions from it. Queryable via command line and this local web page, with no outside services.</p>
<div id="d-app" class="more" hidden>
<ul>
<li><b><a href="https://github.com/jsvine/pdfplumber#readme" target="_blank" rel="noopener">pdfplumber</a></b> (our <code>extract</code> and <code>reporting</code> code): reads each chart PDF to find the person boxes and the connector lines that show who reports to whom. The older roster PDF is read with <a href="https://poppler.freedesktop.org/" target="_blank" rel="noopener">poppler</a>'s <code>pdftotext</code>.</li>
<li><b><a href="https://docs.python.org/3/library/sqlite3.html" target="_blank" rel="noopener">sqlite3</a></b> (our <code>load</code> and <code>update</code> code): puts the charts into the database, keeps older versions, and works out what changed.</li>
<li><b><a href="https://sqlite.org/docs.html" target="_blank" rel="noopener">SQLite</a></b> (<code>data/socs.db</code>): the database file holding charts, positions, people, placements, reporting lines and the change history.</li>
<li><b><a href="https://docs.python.org/3/library/difflib.html" target="_blank" rel="noopener">difflib</a></b> (our <code>where</code>, <code>history</code> and <code>unit</code> code): matches typed names, including initials, reversed order and small typos, and finds teams by part of their name, using <a href="https://docs.python.org/3/library/re.html" target="_blank" rel="noopener">re</a> and <a href="https://docs.python.org/3/library/unicodedata.html" target="_blank" rel="noopener">unicodedata</a> to ignore accents and punctuation.</li>
<li><b><a href="https://docs.python.org/3/library/http.server.html" target="_blank" rel="noopener">http.server</a></b> (our <code>serve</code> code): Python's built-in web server, which runs this page only on this computer.</li>
<li><b><a href="https://docs.python.org/3/library/argparse.html" target="_blank" rel="noopener">argparse</a></b> (<code>bin/socs</code>): runs the commands above, plus <code>export</code> (CSV copies, written with <a href="https://docs.python.org/3/library/csv.html" target="_blank" rel="noopener">csv</a>) and <code>check</code> (compares a download with the expected list).</li>
</ul>
</div>
</section>
<script>
const q = document.getElementById('q'), list = document.getElementById('list'), out = document.getElementById('out'), tabs = document.getElementById('tabs');
const tw = document.getElementById('tw'), th = document.getElementById('th');
let cur = null, view = 'where', timer = 0, seq = 0;
const get = async (path, params) => (await fetch(path + '?' + new URLSearchParams(params))).json();
function show(text, links) {
  out.hidden = !text; out.textContent = '';
  if (!text) return;
  const names = Object.keys(links || {}).sort((a, b) => b.length - a.length);
  const nl = text.indexOf('\n'), head = nl < 0 ? text : text.slice(0, nl + 1), body = nl < 0 ? '' : text.slice(nl + 1);
  out.append(head);                                   // the person's own name is not a link
  if (!names.length) { out.append(body); return; }
  const esc = n => [...n].map(c => '.*+?^${}()|[]\\'.includes(c) ? '\\' + c : c).join('');
  const re = new RegExp('(?<![\\p{L}])(' + names.map(esc).join('|') + ')(?![\\p{L}])', 'gu');
  let last = 0, m;
  while ((m = re.exec(body))) {
    out.append(body.slice(last, m.index));
    const a = document.createElement('a'); a.className = 'plink'; a.href = '#'; a.textContent = m[0];
    const t = links[m[0]]; a.onclick = e => { e.preventDefault(); go(t); };
    out.append(a); last = m.index + m[0].length;
  }
  out.append(body.slice(last));
}
function go(m) { list.innerHTML = ''; q.value = m.name; seq++; pick(m); window.scrollTo({top: 0}); }
function setView(v) { view = v; tw.classList.toggle('on', v === 'where'); th.classList.toggle('on', v === 'history'); if (cur) pick(cur, true); }
tw.onclick = () => setView('where'); th.onclick = () => setView('history');
async function pick(m, keep) {
  cur = m; tabs.hidden = m.kind === 'unit' || m.kind === 'role';          // Where / History are for people
  [...list.children].forEach(b => b.classList.toggle('on', b.dataset.id === m.kind + m.id));
  const r = await get('/api/person', {kind: m.kind, id: m.id, view});
  show(r.text, r.links);
}
async function search() {
  const text = q.value.trim(), mine = ++seq;
  if (!text) { list.innerHTML = ''; tabs.hidden = true; show(''); cur = null; return; }
  const r = await get('/api/search', {q: text});
  if (mine !== seq) return;
  list.innerHTML = ''; cur = null;
  if (r.matches.length > 1) for (const m of r.matches) {
    const b = document.createElement('button'); b.className = 'cand'; b.dataset.id = m.kind + m.id;
    const n = document.createElement('b'); n.textContent = m.name;
    const s = document.createElement('span'); s.textContent = m.detail;
    b.append(n, s); b.onclick = () => pick(m); list.append(b);
  }
  if (r.matches.length === 1 || r.best) { tabs.hidden = false; await pick(r.best || r.matches[0]); }
  else { tabs.hidden = true; show(r.text); }
}
document.querySelectorAll('button.toggle').forEach(b => b.onclick = () => {
  const d = document.getElementById(b.getAttribute('aria-controls')), open = d.hidden;
  d.hidden = !open; b.setAttribute('aria-expanded', open);
});
q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(search, 200); });
</script></main></body></html>
"""
PAGE = PAGE.replace("__DISCLAIMER__", DISCLAIMER)


def make_handler(db_path):
    local = threading.local()

    def con():
        if not hasattr(local, "con"):
            local.con = connect(db_path)
        return local.con

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):  # no request log: queries are names of people
            pass

        def send(self, code, body, ctype):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def json(self, obj):
            self.send(200, json.dumps(obj), "application/json; charset=utf-8")

        def do_GET(self):
            u = urlparse(self.path)
            p = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/":
                    return self.send(200, PAGE, "text/html; charset=utf-8")
                if u.path == "/api/search":
                    return self.json(search(con(), p.get("q", "")))
                if u.path == "/api/person":
                    text = person_text(con(), p.get("kind"), p.get("id"), p.get("view"))
                    return self.json({"text": text, "links": name_links(con(), text)})
            except (sqlite3.Error, ValueError, KeyError) as e:
                return self.send(500, json.dumps({"error": str(e)}), "application/json")
            self.send(404, "not found", "text/plain")

    return Handler


def search(con, q):
    q = q.strip()
    matches = where.find(con, q)
    teams = unit.find_units(con, q)
    roles = role.find_roles(con, q)
    text = where.answer(con, q) if matches or not (teams or roles) else ""
    people = [{"kind": m["kind"], "id": m["id"], "name": m["name"],
               "detail": where.candidate_line(con, m).split("  -  ", 1)[-1] if "  -  " in where.candidate_line(con, m) else ""}
              for m in matches[:12]]
    out = [{"kind": "unit", "id": u["id"], "name": unit.path(u), "detail": f"team, {u['people']} people"} for u in teams[:12]]
    out += [{"kind": "role", "id": r["id"], "name": r["name"], "detail": f"{r['what']}, {r['count']} {'person' if r['count'] == 1 else 'people'}"}
            for r in roles[:12]] + people
    if len(roles) > 1:                      # one entry for everyone under all the matching titles
        out.insert(len(teams[:12]), {"kind": "role", "id": "q:" + q, "name": f'Everyone matching "{q}"',
                                     "detail": f"all {len(roles)} matching titles and classifications"})
    best = None
    named = len(teams[:12]) + len(people)           # roles are a fallback when a name or team also matches
    if named == 1:
        one = next(m for m in out if m["kind"] != "role")
        best = {k: one[k] for k in ("kind", "id", "name")}
    elif named == 0 and roles and roles[0]["exact"] and not (len(roles) > 1 and roles[1]["exact"]):
        best = {"kind": "role", "id": roles[0]["id"], "name": roles[0]["name"]}
    elif matches and not teams:
        top = matches[0]
        exact = [m for m in matches if m["tier"] == 3]
        if top["tier"] == 3 and len(exact) == 1:
            best = {"kind": top["kind"], "id": top["id"], "name": top["name"]}
    return {"matches": out, "best": best, "text": text}


def name_links(con, text):
    """People and teams whose names appear in the text, as {name: {kind, id, name}}, so the page can link them."""
    names = {}
    for r in con.execute("SELECT id, display_name FROM people"):
        n = (r["display_name"] or "").strip()
        if len(n) >= 5:
            names[n] = ("person", r["id"])
    for u in unit.chart_units(con):          # a team's full name, e.g. "Service BC > Partnerships"
        names[unit.path(u)] = ("unit", u["id"])
    if not names:
        return {}
    pat = re.compile(r"(?<![^\W\d_])(" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")(?![^\W\d_])")
    return {n: {"kind": names[n][0], "id": names[n][1], "name": n} for n in {m.group(1) for m in pat.finditer(text)}}


def person_text(con, kind, ident, view):
    out = []
    if kind == "role":
        role.show_role(con, ident, out)
        return "\n".join(out)
    ident = int(ident)
    if kind == "unit":
        unit.show_unit(con, ident, out)
    elif kind == "roster":
        where.show_roster_only(con, ident, out)
    elif view == "history":
        history.show_history(con, ident, out)
    else:
        where.show_person(con, ident, out)
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    args = ap.parse_args(argv)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(args.db))
    print(f"Simple Org Chart Search (SOCS): http://127.0.0.1:{args.port}/  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    return 0
