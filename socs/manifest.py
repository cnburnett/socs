"""Reading a download (a folder or a zip of PDFs) and checking it against the charts listed in `org.toml`."""
import hashlib
import re
import sys
import tempfile
import zipfile
from pathlib import Path


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def collect_pdfs(source, workdir):
    """PDFs in a folder or a zip, as {file name: path}. Zip members are extracted into workdir.

    Ignores __MACOSX entries and non-PDFs. A second copy of identical content (for example a "name (1).pdf")
    is skipped and reported in `dupes`. Returns (files, dupes).
    """
    source = Path(source)
    paths = []
    if source.is_dir():
        paths = sorted(source.rglob("*.pdf"))
    elif zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as z:
            for info in z.infolist():
                name = info.filename
                if info.is_dir() or "__MACOSX" in name or not name.lower().endswith(".pdf"):
                    continue
                target = Path(workdir) / Path(name).name
                target.write_bytes(z.read(info))
                paths.append(target)
        paths.sort()
    else:
        raise SystemExit(f"{source} is neither a folder nor a zip file")
    # Prefer the original name over a browser copy such as "name (1).pdf" when the content is identical.
    paths.sort(key=lambda p: (bool(re.search(r" \(\d+\)\.pdf$", p.name, re.I)), p.name))
    files, seen, dupes = {}, {}, []
    for p in paths:
        digest = sha256(p)
        if digest in seen:
            dupes.append((p.name, seen[digest]))
            continue
        seen[digest] = p.name
        files[p.name] = p
    return files, dupes


def check(source, cfg):
    """Compare a download with the charts listed in the config. Returns (ok, lines)."""
    with tempfile.TemporaryDirectory() as tmp:
        files, dupes = collect_pdfs(source, tmp)
    want = {c["file"]: c["title"] for c in cfg.charts}
    if cfg.roster_file:
        want[cfg.roster_file] = "roster"
    missing = [f for f in want if f not in files]
    extra = [f for f in files if f not in want]
    lines = [f"expected {len(want)} files ({len(cfg.charts)} charts{' + roster' if cfg.roster_file else ''}); found {len(files)}"]
    for f, original in dupes:
        lines.append(f"duplicate content ignored: {f} (same as {original})")
    for f in missing:
        lines.append(f"MISSING: {want[f]} -> {f}")
    for f in extra:
        lines.append(f"UNEXPECTED: {f} is not listed in the config; add it to org.toml")
    if not missing and not extra:
        lines.append("OK: every expected file is present and nothing unexpected was found")
    return (not missing and not extra), lines


def main(argv=None):
    import argparse
    from socs import config
    ap = argparse.ArgumentParser(description="Check a download (folder or zip) against the charts listed in data/org.toml")
    ap.add_argument("source")
    ap.add_argument("--config", default=str(config.DEFAULT_PATH))
    args = ap.parse_args(argv)
    cfg = config.load(args.config)
    if cfg is None:
        print(f"{args.config} does not exist yet: it is created the first time you run `socs load SOURCE`")
        return 1
    ok, lines = check(args.source, cfg)
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
