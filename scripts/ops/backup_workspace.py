"""Verify an Axiom ZIP and optionally extract it into a new, separate directory.

This never replaces the active workspace. Stop Axiom before selecting a restored
copy; see docs/BACKUPS.md. Source code is not needed to inspect a ZIP manually.
"""

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import zipfile

from backend.workspace.backups import FORMAT, check_source_pointers, verify_archive
from backend.workspace.migration import inspect_workspace, readonly_database


def extract_verified(archive, target):
    if target.exists():
        raise ValueError("Choose a new destination folder; existing folders are never overwritten.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".axiom-restore-", dir=target.parent) as temporary:
        stage = Path(temporary) / "data"
        stage.mkdir(mode=0o700)
        # Open the ZIP once and verify entry paths, byte sizes, and SHA-256 digests in a single pass.
        with zipfile.ZipFile(archive) as zipped:
            names = zipped.namelist()
            if len(names) != len(set(names)) or "manifest.json" not in names:
                raise ValueError("Invalid or duplicate backup entries.")
            if zipped.getinfo("manifest.json").file_size > 16 * 1024 * 1024:
                raise ValueError("Backup manifest is too large.")
            manifest = json.loads(zipped.read("manifest.json"))
            if manifest.get("format") != FORMAT or manifest.get("version") != 1:
                raise ValueError("Unsupported Axiom backup format.")
            files = manifest["files"]
            if set(names) != set(files) | {"manifest.json"} or "knowledge.sqlite" not in files:
                raise ValueError("Backup contents differ from the manifest.")
            for name, expected in files.items():
                relative = PurePosixPath(name)
                if relative.is_absolute() or ".." in relative.parts or "\\" in name:
                    raise ValueError("Unsafe archive entry.")
                if name != "knowledge.sqlite" and relative.parts[0] not in {"documents", "math-sources"}:
                    raise ValueError("Unexpected backup asset.")
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                digest = hashlib.sha256()
                size = 0
                with zipped.open(name) as source, path.open("xb") as destination:
                    for block in iter(lambda: source.read(1024 * 1024), b""):
                        digest.update(block)
                        size += len(block)
                        destination.write(block)
                path.chmod(0o600)
                if size != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
                    raise ValueError(f"Backup checksum failed: {name}")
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
