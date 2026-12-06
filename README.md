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

You only do this once. It takes about five minutes. You will type a few commands into a **terminal**, a window where you type instructions instead of clicking.

**What you need**
- **Python 3.11 or newer.** The steps below show how to check.
- **The socs files.** Either download them (green **Code** button at the top of this page, then **Download ZIP**, then unzip it) or, if you use Git, `git clone https://github.com/cnburnett/socs.git`.
- **Optional: poppler**, which lets socs read the older "roster" PDF. Without it everything else works; you only get a warning when you load charts (see the end of this section).

The only Python add-on socs installs is [pdfplumber](https://github.com/jsvine/pdfplumber), and the steps below do that for you.

### For Mac / Linux

1. **Open a terminal.** On a Mac: press Cmd+Space, type `Terminal`, press Enter.
2. **Check that Python is installed:**
   ```sh
   python3 --version
   ```
   You should see something like `Python 3.13.2`. If the number is 3.11 or higher, go on. If you see "command not found" or a lower number, install Python from <https://www.python.org/downloads/> (on a Mac, `brew install python` also works), then open a new terminal and check again.
3. **Go to the socs folder.** Type `cd ` (with a space), then drag the socs folder onto the terminal window and press Enter. Or type the path yourself, for example `cd ~/Code/socs`.
4. **Set up socs** (creates a private Python environment in a folder called `.venv`, then installs pdfplumber into it):
   ```sh
   python3 -m venv .venv
   ```
   ```sh
   .venv/bin/pip install -r requirements.txt
   ```
5. **Check that it works** (draws small test charts with invented people; no real data needed):
   ```sh
   .venv/bin/python -m unittest discover -s tests -t . -v
   ```
   The last lines should say `OK`. Then go to **Use (Mac / Linux)** below. On Mac / Linux, type `bin/socs` for every command in this README.

### For Windows

1. **Open PowerShell.** Press the Windows key, type `PowerShell`, press Enter.
2. **Check that Python is installed:**
   ```powershell
   py --version
   ```
   You should see something like `Python 3.13.2`. If the number is 3.11 or higher, go on. If you see "not recognized" or a lower number, install Python from <https://www.python.org/downloads/>, then close PowerShell, open it again, and check again.
3. **Go to the socs folder.** Type `cd ` (with a space), then the folder's path, for example `cd ~/Code/socs` or `cd C:\Users\YourName\Downloads\socs-main`. Tip: in File Explorer, open the socs folder, click the address bar, copy the path, and paste it after `cd `.
4. **Set up socs** (one line at a time):
   ```powershell
   py -3 -m venv .venv
   ```
   ```powershell
   .\.venv\Scripts\pip install -r requirements.txt
   ```
5. **Check that it works:**
   ```powershell
   .\.venv\Scripts\python -m unittest discover -s tests -t . -v
   ```
   The last lines should say `OK`. Then go to **Use (Windows)** below.
6. **How to type commands from now on.** The launcher `bin/socs` is a Mac / Linux script and does not run on Windows. For Windows, everywhere this README says `bin/socs COMMAND`, type this instead:
   ```powershell
   .\.venv\Scripts\python -m socs COMMAND
   ```
   For example, `bin/socs load data/source/YOUR-DOWNLOAD.zip` becomes `.\.venv\Scripts\python -m socs load data\source\YOUR-DOWNLOAD.zip`.

### If something goes wrong
- **You see `>>>` at the start of the line, or a `SyntaxError`.** You are inside Python, not the terminal. Type `exit()` and press Enter, then run the command again.
- **`py` or `python3` is "not recognized" / "command not found".** Python is not installed, or the terminal was open before you installed it. Close the terminal, open a new one, and try again.
- **PowerShell says running scripts is disabled.** The commands above do not use scripts, so do not "activate" the environment; type them exactly as shown.

### Optional: poppler (for the roster PDF)
The roster is an older PDF that some downloads include. Reading it needs [poppler](https://poppler.freedesktop.org/). If poppler is missing, socs prints a warning and loads everything else; a few names that wrap across lines may be read slightly differently. To add it later: on a Mac, `brew install poppler`; on Windows, download a [poppler build](https://github.com/oschwartz10612/poppler-windows/releases), unzip it, add its `Library\bin` folder to your PATH, and open a new terminal. Then run `load` or `update` again.

## Use (Mac / Linux)

Run everything through the launcher, which uses the project's `.venv` and works from any folder:

```sh
bin/socs COMMAND ...
```

**1. Load your charts.** Put the downloaded zip (or a folder of PDFs) in `data/source/`, then:

```sh
bin/socs load data/source/YOUR-DOWNLOAD.zip
```

The first time, this also creates `data/org.toml` from what the charts show (see below), then builds `data/socs.db`. Loading is safe to repeat: a chart already loaded is skipped, and a changed chart is never overwritten silently. Use `--rebuild` to start over.

**2. Ask questions.** One command at a time:

Where does she work? (partial and misspelled names are fine)

```sh
bin/socs where "Jane Smith"
```

List every close match in full.

```sh
bin/socs where "Smith J" --all
```

Everyone on a team, indented by reporting line.

```sh
bin/socs unit "alpha branch"
```

Everyone with a job title or classification (e.g. "ISL 27R"); --all for partial matches.

```sh
bin/socs role "business analyst"
```

What changed for her, and where she was before.

```sh
bin/socs history "Jane Smith"
```

Web page with a search bar: http://127.0.0.1:8765/

```sh
bin/socs serve
```

**3. Bring in newer charts later.**

Dry run: shows what changed, writes nothing.

```sh
bin/socs update data/source/NEWER-DOWNLOAD.zip
```

Save it; older versions are kept as history.

```sh
bin/socs update data/source/NEWER-DOWNLOAD.zip --apply
```

Read the dry-run report before applying it. A chart dated earlier than the version you already have is refused unless you pass `--allow-older`.

**Other commands**

Readable CSV copies of the database in data/export/ (for diffs and backup).

```sh
bin/socs export
```

Compare a download against the charts listed in data/org.toml.

```sh
bin/socs check SOURCE
```

## Use (Windows)

Run everything with the command below, from the socs folder in PowerShell. Where another part of this README says `bin/socs COMMAND`, this is what you type instead.

```powershell
.\.venv\Scripts\python -m socs COMMAND ...
```

**1. Load your charts.** Put the downloaded zip (or a folder of PDFs) in `data/source/`, then:

```powershell
.\.venv\Scripts\python -m socs load data\source\YOUR-DOWNLOAD.zip
```

The first time, this also creates `data/org.toml` from what the charts show (see below), then builds `data/socs.db`. Loading is safe to repeat: a chart already loaded is skipped, and a changed chart is never overwritten silently. Use `--rebuild` to start over.

**2. Ask questions.** One command at a time:

Where does she work? (partial and misspelled names are fine)

```powershell
.\.venv\Scripts\python -m socs where "Jane Smith"
```

List every close match in full.

```powershell
.\.venv\Scripts\python -m socs where "Smith J" --all
```

Everyone on a team, indented by reporting line.

```powershell
.\.venv\Scripts\python -m socs unit "alpha branch"
```

Everyone with a job title or classification (e.g. "ISL 27R"); --all for partial matches.

```powershell
.\.venv\Scripts\python -m socs role "business analyst"
```

What changed for her, and where she was before.

```powershell
.\.venv\Scripts\python -m socs history "Jane Smith"
```

Web page with a search bar: http://127.0.0.1:8765/

```powershell
.\.venv\Scripts\python -m socs serve
```

**3. Bring in newer charts later.**

Dry run: shows what changed, writes nothing.

```powershell
.\.venv\Scripts\python -m socs update data\source\NEWER-DOWNLOAD.zip
```

Save it; older versions are kept as history.

```powershell
.\.venv\Scripts\python -m socs update data\source\NEWER-DOWNLOAD.zip --apply
```

Read the dry-run report before applying it. A chart dated earlier than the version you already have is refused unless you pass `--allow-older`.

**Other commands**

Readable CSV copies of the database in data\export\ (for diffs and backup).

```powershell
.\.venv\Scripts\python -m socs export
```

Compare a download against the charts listed in data\org.toml.

```powershell
.\.venv\Scripts\python -m socs check SOURCE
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
