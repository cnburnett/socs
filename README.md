## SOCS: Simple Org Chart Search

---
Search and report on an organization's org charts when they are published as PDFs. SOCS reads a folder or zip of chart PDFs, works out who sits where and who reports to whom, and stores it all in a SQLite file on your computer.

> **Disclaimer:** By using SOCS you acknowledge the limitations of an org chart search system that treats PDF charts as the truth. Charts may be inconsistent, incomplete and may have different updated dates.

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

## Getting started

Pick the instructions for your computer: [Windows](#instructions-windows) or [Mac / Linux](#instructions-mac--linux). Installing only needs doing once. It takes about five minutes. You will type a few commands into a **terminal**, a window where you type instructions instead of clicking.

**What you need**
- **Python 3.11 or newer.** The steps below show how to check.
- **The socs files.** The first steps below get them, either with Git or as a zip download.
- **Optional: poppler**, which lets socs read the older "roster" PDF. Without it everything else works; you only get a warning when you load charts (see the end of the Install section).

The only Python add-on socs installs is [pdfplumber](https://github.com/jsvine/pdfplumber), and the steps below do that for you.

# Instructions (Windows)

## Install

1. **Open PowerShell.** Press the Windows key, type `PowerShell`, press Enter.
2. **Check that Python is installed:**
   ```powershell
   py --version
   ```
   You should see something like `Python 3.13.2`. If the number is 3.11 or higher, go on. If you see "not recognized" or a lower number, install Python from <https://www.python.org/downloads/>, then close PowerShell, open it again, and check again.
3. **Get the socs files** and go into the folder. Pick one:
   - *With Git* (this creates a `socs` folder inside the folder you are in):
     ```powershell
     git clone https://github.com/cnburnett/socs.git
     ```
     ```powershell
     cd socs
     ```
   - *Without Git:* on this page click the green **Code** button, then **Download ZIP**, and unzip it. Then type `cd ` (with a space) and the unzipped folder's path, for example `cd C:\Users\YourName\Downloads\socs-main`. Tip: in File Explorer, open the folder, click the address bar, copy the path, and paste it after `cd `.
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
   The last lines should say `OK`.
6. **Create the folder for your downloaded charts** (inside the socs folder):
   ```powershell
   New-Item -ItemType Directory -Force data\source
   ```
7. **Load your charts and start the web page.** Put your downloaded zip in the `data\source` folder, then load it (replace `<YOUR-DOWNLOAD-FILE>` with the real file name, and leave out the `<` and `>`):
   ```powershell
   .\.venv\Scripts\python -m socs load data\source\<YOUR-DOWNLOAD-FILE>.zip
   ```
   When the report ends with **DONE**, start the web page:
   ```powershell
   .\.venv\Scripts\python -m socs serve
   ```
   Leave the window open (the page only works while this command runs), and open <http://127.0.0.1:8765/> in your browser. Type a name, a team or a job title in the search bar. Press Ctrl+C in the window to stop it. **Use** below has more commands.

### If something goes wrong
- **You see `>>>` at the start of the line, or a `SyntaxError`.** You are inside Python, not PowerShell. Type `exit()` and press Enter, then run the command again.
- **`py` is "not recognized".** Python is not installed, or PowerShell was open before you installed it. Close PowerShell, open it again, and try again.
- **PowerShell says running scripts is disabled.** The commands above do not use scripts, so do not "activate" the environment; type them exactly as shown.
- **The web page says "This site can't be reached".** The `serve` command is not running. Start it and leave the window open.

### Optional: poppler (for the roster PDF)
The roster is an older PDF that some downloads include. Reading it needs [poppler](https://poppler.freedesktop.org/). If poppler is missing, socs prints a warning and loads everything else; a few names that wrap across lines may be read slightly differently. To add it later, download a [poppler build](https://github.com/oschwartz10612/poppler-windows/releases), unzip it, add its `Library\bin` folder to your PATH, and open a new PowerShell window. Then run `load` or `update` again.

## Use

### Web page

Start it with the command below, leave the PowerShell window open, and open <http://127.0.0.1:8765/> in your browser:

```powershell
.\.venv\Scripts\python -m socs serve
```

Type in the search bar:
- **A person's name**, first then last (initials are fine; for last name first, use a comma). Partial and misspelled names work. You get where they work, who they report to, the chain up to the top, their direct reports, and the chart and date it came from.
- **A team name**, or part of one, to list everyone on that team's chart, indented by reporting line.
- **A job title or classification**, such as `business analyst` or `ISL 27R`, to list everyone who holds it.

When several things match, pick one from the list. Names inside an answer are links: click one to see that person. The **Where** and **History** tabs switch between where someone works now and what has changed for them. The **About** and **App** sections at the bottom of the page explain how to load new charts and how the program works. Press Ctrl+C in the PowerShell window to stop the page.

### Command line

Run everything with the command below, from the socs folder in PowerShell. Where the config file section or the program says `bin/socs COMMAND`, this is what you type instead.

```powershell
.\.venv\Scripts\python -m socs COMMAND ...
```

**1. Ask questions.** One command at a time:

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

**2. Bring in newer charts later.**

Dry run: shows what changed, writes nothing.

```powershell
.\.venv\Scripts\python -m socs update data\source\<NEWER-DOWNLOAD-FILE>.zip
```

Save it; older versions are kept as history.

```powershell
.\.venv\Scripts\python -m socs update data\source\<NEWER-DOWNLOAD-FILE>.zip --apply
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

# Instructions (Mac / Linux)

## Install

1. **Open a terminal.** On a Mac: press Cmd+Space, type `Terminal`, press Enter.
2. **Check that Python is installed:**
   ```sh
   python3 --version
   ```
   You should see something like `Python 3.13.2`. If the number is 3.11 or higher, go on. If you see "command not found" or a lower number, install Python from <https://www.python.org/downloads/> (on a Mac, `brew install python` also works), then open a new terminal and check again.
3. **Get the socs files** and go into the folder. Pick one:
   - *With Git* (this creates a `socs` folder inside the folder you are in):
     ```sh
     git clone https://github.com/cnburnett/socs.git
     ```
     ```sh
     cd socs
     ```
   - *Without Git:* on this page click the green **Code** button, then **Download ZIP**, and unzip it. Then in the terminal type `cd ` (with a space), drag the unzipped folder onto the terminal window and press Enter. Or type the path yourself, for example `cd ~/Downloads/socs-main`.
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
   The last lines should say `OK`.
6. **Create the folder for your downloaded charts** (inside the socs folder):
   ```sh
   mkdir -p data/source
   ```
   For every command from now on, type `bin/socs` and then the command.
7. **Load your charts and start the web page.** Put your downloaded zip in the `data/source` folder, then load it (replace `<YOUR-DOWNLOAD-FILE>` with the real file name, and leave out the `<` and `>`):
   ```sh
   bin/socs load data/source/<YOUR-DOWNLOAD-FILE>.zip
   ```
   When the report ends with **DONE**, start the web page:
   ```sh
   bin/socs serve
   ```
   Leave the terminal window open (the page only works while this command runs), and open <http://127.0.0.1:8765/> in your browser. Type a name, a team or a job title in the search bar. Press Ctrl+C in the terminal to stop it. **Use** below has more commands.

### If something goes wrong
- **You see `>>>` at the start of the line, or a `SyntaxError`.** You are inside Python, not the terminal. Type `exit()` and press Enter, then run the command again.
- **`python3` says "command not found".** Python is not installed, or the terminal was open before you installed it. Close the terminal, open a new one, and try again.
- **The web page says "This site can't be reached".** `bin/socs serve` is not running. Start it and leave the terminal open.

### Optional: poppler (for the roster PDF)
The roster is an older PDF that some downloads include. Reading it needs [poppler](https://poppler.freedesktop.org/). If poppler is missing, socs prints a warning and loads everything else; a few names that wrap across lines may be read slightly differently. To add it later, run `brew install poppler`, then run `load` or `update` again.

## Use

### Web page

Start it with the command below, leave the terminal window open, and open <http://127.0.0.1:8765/> in your browser:

```sh
bin/socs serve
```

Type in the search bar:
- **A person's name**, first then last (initials are fine; for last name first, use a comma). Partial and misspelled names work. You get where they work, who they report to, the chain up to the top, their direct reports, and the chart and date it came from.
- **A team name**, or part of one, to list everyone on that team's chart, indented by reporting line.
- **A job title or classification**, such as `business analyst` or `ISL 27R`, to list everyone who holds it.

When several things match, pick one from the list. Names inside an answer are links: click one to see that person. The **Where** and **History** tabs switch between where someone works now and what has changed for them. The **About** and **App** sections at the bottom of the page explain how to load new charts and how the program works. Press Ctrl+C in the terminal window to stop the page.

### Command line

Run everything through the launcher, which uses the project's `.venv` and works from any folder:

```sh
bin/socs COMMAND ...
```

**1. Ask questions.** One command at a time:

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

**2. Bring in newer charts later.**

Dry run: shows what changed, writes nothing.

```sh
bin/socs update data/source/<NEWER-DOWNLOAD-FILE>.zip
```

Save it; older versions are kept as history.

```sh
bin/socs update data/source/<NEWER-DOWNLOAD-FILE>.zip --apply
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

# The config file

The first `socs load` writes `data/org.toml` next to the database, from the PDFs it finds. It is read on every later run and never overwritten, so edit it freely:

- **`[organization] name`**: the line printed above every chart's heading (found when every chart starts with the same line). It is dropped from headings and names the top unit.
- **`[settings] stale_before`**: a date (`YYYY-MM-DD`). A chart dated earlier gets a caution in answers. Left empty; set it if your organization says older charts are out of date.
- **`[settings] roster_file`**: the file name of an older roster PDF, if the download has one (a table with Name, Division, Branch and Supervisor).
- **`[markers]`**: the words a chart prints after a name for a temporary assignment (`acting`), a base position (`base`), leave (`leave`) and an auxiliary position (`auxiliary`). Case does not matter.
- **`[[charts]]`**: one entry per chart: `file`, `title`, `division`, `category` and `kind` (`chart`, or `admo` for a leadership-team chart). The division and title are a guess from the heading lines (first line after the organization = division, the rest = title), so check them: charts of one division must spell the division the same way.

A chart that is in a later download but not in the file is skipped, and SOCS prints an entry you can paste in.

# How it works

1. **Extract:** `pdfplumber` reads each chart's text and drawn shapes and finds the person boxes.
2. **Reporting lines:** the connector lines and curves are followed from box to box. Where a chart does not draw a line (for example the top of a continuation page), SOCS may guess from other evidence and always labels the guess as inferred.
3. **Store:** positions, people, units, charts, placements over time and reporting edges go into SQLite. A position (by position number) is the stable key, and people occupy positions over time. The `.db` file is the source of truth.
4. **Query:** the command line and the web page read the same database.

Source layout: `socs/` is the package (`extract`, `reporting`, `config`, `load`, `update`, `where`, `unit`, `history`, `export`, `serve`, `db`), `tests/` holds the tests, and `bin/socs` is the launcher.

# License

Copyright 2026 Charles Burnett

Licensed under the Apache License, Version 2.0 (the "License"); you may not use this file except in compliance with the License. You may obtain a copy of the License at

http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the specific language governing permissions and limitations under the License.

The full text is in [LICENSE](LICENSE).
