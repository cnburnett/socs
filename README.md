## SOCS: Simple Org Chart Search

---
Search and report on an organization's org charts when they are published as PDFs. SOCS reads a folder or zip of chart PDFs, works out who sits where and who reports to whom, and stores it all in a SQLite file on your computer.

## Features

- **Where does this person work?** Division, branch and team, supervisor, the chain up to the top, direct reports, the chart and date it came from, and where they were before.
- **Who is on this team?** Everyone on a branch or division chart, indented by reporting line.
- **What changed?** Load newer charts later and SOCS shows who joined, left or moved, and keeps the older versions as history.
- **Two ways to ask:** a command line, and a small web page with a search bar that runs only on your computer.

### Privacy

Everything stays on your computer. The database, the web page (bound to `127.0.0.1`, no request log) and the exports are all local, and SOCS sends nothing anywhere. Org charts hold names and roles, which are personal information: do not commit your database, your PDFs or your exports to a public repository (the supplied `.gitignore` covers `data/source/`, `data/derived/` and `data/org.toml`; add `data/socs.db` and `data/export/` for a public fork).

## Project Status

This project is under development. SOCS began as a tool for one organization's charts and is being generalized to work with any organization that publishes org charts as PDFs. What depends on the organization now lives in a config file that SOCS creates the first time you load a set of charts (see [The config file](#the-config-file)); it has only been tried on one real set of charts and on the synthetic charts used by the tests.

SOCS expects charts that look like this:

- text and vector PDFs (no scans; there is no OCR)
- one box per person containing a name, a title, a band or class, and a position number (and optionally a department ID)
- reporting lines drawn as connector lines between boxes
- an "As of <date>" line on each chart

Charts that are laid out differently may need changes to the parser.

## Contents by Directory

#### [socs/](./socs/)
The package: `extract` (read the PDFs), `reporting` (follow the connector lines), `load` and `update` (write the database), `where`, `unit` and `history` (the questions), `export`, `serve` (the web page), `config` (the organization's settings) and `db`.

#### [bin/](./bin/)
`socs`, a launcher that uses the project's `.venv` and works from any folder.

#### [tests/](./tests/)
Unit tests, which draw small synthetic charts with invented people (`synth.py`) and load them into a temporary database, so they need no real data. Run them with `.venv/bin/python -m unittest discover -s tests -t . -v`.

#### data/ (created on first use, not committed)
`source/` holds your downloaded zips, `socs.db` is the database (the source of truth), `org.toml` is the organization's settings, `export/` holds CSV copies for review.

## Install

Needs Python 3.11 or newer (the config file is read with the standard `tomllib`) and [poppler](https://poppler.freedesktop.org/) (`pdftotext`) for the optional roster PDF.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

The only Python dependency (tests included) is [pdfplumber](https://github.com/jsvine/pdfplumber).

**On Windows (PowerShell)** the launcher `bin/socs` is a shell script and does not run; call Python directly. Everywhere this README says `bin/socs COMMAND`, use:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python -m socs COMMAND ...
```

For example `.\.venv\Scripts\python -m socs load data\source\YOUR-DOWNLOAD.zip`, then `.\.venv\Scripts\python -m socs serve`. Run the tests with `.\.venv\Scripts\python -m unittest discover -s tests -t . -v`. Without poppler on your PATH the roster PDF is skipped with a warning and everything else works.

## Use

Run everything through the launcher, which uses the project's `.venv` and works from any folder:

```sh
bin/socs COMMAND ...
```

**1. Load your charts.** Put the downloaded zip (or a folder of PDFs) in `data/source/`, then:

```sh
bin/socs load data/source/YOUR-DOWNLOAD.zip
```

The first time, this also creates `data/org.toml` from what the charts show (see below), then builds `data/socs.db`. Loading is safe to repeat: a chart already loaded is skipped, and a changed chart is never overwritten silently. Use `--rebuild` to start over.

**2. Ask questions.**

```sh
bin/socs where "Jane Smith"       # where does she work? (partial and misspelled names are fine)
bin/socs where "Smith J" --all    # list every close match in full
bin/socs unit "alpha branch"      # everyone on a team, indented by reporting line
bin/socs role "business analyst"  # everyone with a job title or classification (e.g. "ISL 27R"); --all for partial matches
bin/socs history "Jane Smith"     # what changed for her, and where she was before
bin/socs serve                    # web page with a search bar: http://127.0.0.1:8765/
```

**3. Bring in newer charts later.**

```sh
bin/socs update data/source/NEWER-DOWNLOAD.zip           # dry run: shows what changed, writes nothing
bin/socs update data/source/NEWER-DOWNLOAD.zip --apply   # save it; older versions are kept as history
```

Read the dry-run report before applying it. A chart dated earlier than the version you already have is refused unless you pass `--allow-older`.

**Other commands**

```sh
bin/socs export    # readable CSV copies of the database in data/export/ (for diffs and backup)
bin/socs check SOURCE   # compare a download against the charts listed in data/org.toml
```

## The config file

The first `socs load` writes `data/org.toml` next to the database, from the PDFs it finds. It is read on every later run and never overwritten, so edit it freely:

- **`[organization] name`**: the line printed above every chart's heading (found when every chart starts with the same line). It is dropped from headings and names the top unit.
- **`[settings] stale_before`**: a date (`YYYY-MM-DD`). A chart dated earlier gets a caution in answers. Left empty; set it if your organization says older charts are out of date.
- **`[settings] roster_file`**: the file name of an older roster PDF, if the download has one (a table with Name, Division, Branch and Supervisor).
- **`[markers]`**: the words a chart prints after a name for a temporary assignment (`acting`), a base position (`base`), leave (`leave`) and an auxiliary position (`auxiliary`). Case does not matter.
- **`[[charts]]`**: one entry per chart: `file`, `title`, `division`, `category` and `kind` (`chart`, or `admo` for a leadership-team chart). The division and title are a guess from the heading lines (first line after the organization = division, the rest = title), so check them: charts of one division must spell the division the same way.

A chart that is in a later download but not in the file is skipped, and SOCS prints an entry you can paste in.

## How it works

1. **Extract:** `pdfplumber` reads each chart's text and drawn shapes and finds the person boxes.
2. **Reporting lines:** the connector lines and curves are followed from box to box. Where a chart does not draw a line (for example the top of a continuation page), SOCS may guess from other evidence and always labels the guess as inferred.
3. **Store:** positions, people, units, charts, placements over time and reporting edges go into SQLite. A position (by position number) is the stable key, and people occupy positions over time. The `.db` file is the source of truth.
4. **Query:** the command line and the web page read the same database.

Source layout: `socs/` is the package (`extract`, `reporting`, `config`, `load`, `update`, `where`, `unit`, `history`, `export`, `serve`, `db`), `tests/` holds the tests, and `bin/socs` is the launcher.

## License

Copyright 2026 Charles Burnett

Licensed under the Apache License, Version 2.0 (the "License"); you may not use this file except in compliance with the License. You may obtain a copy of the License at

http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the specific language governing permissions and limitations under the License.

The full text is in [LICENSE](LICENSE).
