"""Verify an Axiom ZIP and optionally extract it into a new, separate directory.

This never replaces the active workspace. Stop Axiom before selecting a restored
copy; see docs/BACKUPS.md. Source code is not needed to inspect a ZIP manually.
"""

import argparse
import json
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import zipfile

from backend.workspace.backups import check_source_pointers, verify_archive
from backend.workspace.migration import inspect_workspace, readonly_database


def extract_verified(archive, target):
    if target.exists():
        raise ValueError("Choose a new destination folder; existing folders are never overwritten.")
    manifest = verify_archive(archive)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".axiom-restore-", dir=target.parent) as temporary:
        stage = Path(temporary) / "data"
        stage.mkdir(mode=0o700)
        with zipfile.ZipFile(archive) as zipped:
            for name in manifest["files"]:
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with zipped.open(name) as source, path.open("xb") as destination:
                    shutil.copyfileobj(source, destination, length=1024 * 1024)
                path.chmod(0o600)
        if inspect_workspace(stage) != manifest["counts"]:
            raise ValueError("Restored database counts differ from the backup manifest.")
        with readonly_database(stage / "knowledge.sqlite") as db:
            documents = dict(db.execute("SELECT id,sha256 FROM documents"))
        check_source_pointers(stage, documents)
        stage.rename(target)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--extract-to",
        type=Path,
        help="Verify and extract to a NEW folder; never overwrites an existing workspace.",
    )
    args = parser.parse_args()
    try:
        manifest = (
            extract_verified(args.archive, args.extract_to)
            if args.extract_to
            else verify_archive(args.archive)
        )
    except (ValueError, OSError, KeyError, RuntimeError, sqlite3.Error, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Verification failed: {exc}\n")
    print(
        json.dumps(
            {
                "verified": True,
                "created_at": manifest["created_at"],
                "counts": manifest["counts"],
                "extracted_to": str(args.extract_to) if args.extract_to else None,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
