"""socs command line. Usage: python -m socs {where,history,load,update,export,check} ..."""
import sys

COMMANDS = {
    "where": "socs.where",
    "history": "socs.history",
    "unit": "socs.unit",
    "role": "socs.role",
    "load": "socs.load",
    "update": "socs.update",
    "export": "socs.export",
    "check": "socs.manifest",
    "serve": "socs.serve",
}

USAGE = """usage: socs COMMAND ...
  where NAME [--all]            where does this person work?
  unit NAME [--all]             who is on a team (a branch or division chart), indented by who reports to whom
  role TITLE [--all]            everyone with this job title or classification (part of a title, or e.g. "ISL 27R")
  history NAME                  what has changed for this person, and where they were before
  update SOURCE [--apply]       bring in newer versions of charts and show what changed (dry run unless --apply)
  load SOURCE [--rebuild]       first load of a download (folder or zip), or charts not seen before
  export [--out DIR]            write the database as readable CSV files, for review and backup
  serve [--port 8765]           open a local web page with a search bar (this computer only)
  check SOURCE                  check a download against the charts listed in data/org.toml"""


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(USAGE)
        return 2
    import importlib
    if sys.argv[1] != "serve":  # the web page shows the disclaimer itself
        from . import DISCLAIMER
        print(DISCLAIMER, file=sys.stderr)
    return importlib.import_module(COMMANDS[sys.argv[1]]).main(sys.argv[2:])


if __name__ == "__main__":
    sys.exit(main())
