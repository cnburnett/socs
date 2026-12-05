"""Shared test setup: a database loaded from the synthetic charts in tests/synth.py (invented people only)."""
import tempfile
from pathlib import Path

from socs import config, extract, manifest, update
from tests import synth

QUIET = lambda *a, **k: None


def build(folder, stale_before="2026-10-15", version=1):
    """Write the synthetic download and load it into <folder>/socs.db. org.toml is created beside it (with the given
    stale date filled in, as the owner would). Returns the database path."""
    folder = Path(folder)
    download = synth.download(folder / f"download_v{version}", version)
    cfg_path = folder / "org.toml"
    if not cfg_path.exists():
        with tempfile.TemporaryDirectory() as tmp:
            files, _ = manifest.collect_pdfs(download, tmp)
            cfg = config.generate(files)
        cfg.stale_before = stale_before
        config.save(cfg, cfg_path)
    db = folder / "socs.db"
    update.process(download, db, mode="load", apply=True, out=QUIET)
    return db


def reset_conventions():
    extract.configure()
