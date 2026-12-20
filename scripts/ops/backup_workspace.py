"""Verify an Axiom ZIP and optionally extract it into a new, separate directory.

This never replaces the active workspace. Stop Axiom before selecting a restored
copy; see docs/BACKUPS.md. Source code is not needed to inspect a ZIP manually.
"""

import argparse
import getpass
import hashlib
import json
import sqlite3
import sys
import tempfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import zipfile

from backend.workspace.backup_crypto import decrypt_file, is_encrypted_backup, resolve_backup_key
from backend.workspace.backups import FORMAT, check_source_pointers, verify_archive
from backend.workspace.migration import inspect_workspace, readonly_database


def _extract_zip_verified(archive: Path, target: Path):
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
                if name != "knowledge.sqlite" and relative.parts[0] not in {
                    "documents",
                    "math-sources",
                    "visualizations",
                }:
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


def extract_verified(archive, target, *, key: str | None = None, root: Path | None = None):
    """Decrypt (if needed), verify, and extract a backup archive into a new directory."""
    archive_path = Path(archive)
    if not is_encrypted_backup(archive_path):
        return _extract_zip_verified(archive_path, target)
    if target.exists():
        raise ValueError("Choose a new destination folder; existing folders are never overwritten.")
    resolved_key, _ = (
        (key.strip(), "passphrase") if key is not None else resolve_backup_key(root, create=False)
    )
    with tempfile.TemporaryDirectory(prefix=".axiom-restore-dec-") as temporary:
        decrypted = Path(temporary) / "decrypted.zip"
        decrypt_file(archive_path, decrypted, resolved_key)
        return _extract_zip_verified(decrypted, target)


def _resolve_cli_key(archive: Path, key_file: Path | None, data_dir: Path | None) -> str | None:
    if key_file is not None:
        return key_file.read_text(encoding="utf-8").strip()
    if not is_encrypted_backup(archive):
        return None
    try:
        resolved, _ = resolve_backup_key(data_dir, create=False)
        return resolved
    except ValueError:
        if sys.stdin.isatty():
            return getpass.getpass("Enter Axiom backup passphrase: ").strip()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--extract-to",
        type=Path,
        help="Verify and extract to a NEW folder; never overwrites an existing workspace.",
    )
    parser.add_argument("--data-dir", type=Path, help="Workspace data directory for locating .backup_key")
    parser.add_argument("--key-file", type=Path, help="File containing the backup passphrase or key")
    args = parser.parse_args()
    try:
        key = _resolve_cli_key(args.archive, args.key_file, args.data_dir)
        manifest = (
            extract_verified(args.archive, args.extract_to, key=key, root=args.data_dir)
            if args.extract_to
            else verify_archive(args.archive, key=key, root=args.data_dir)
        )
    except (ValueError, OSError, KeyError, RuntimeError, sqlite3.Error, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Verification failed: {exc}\n")
    print(
        json.dumps(
            {
                "verified": True,
                "encrypted": is_encrypted_backup(args.archive),
                "created_at": manifest["created_at"],
                "counts": manifest["counts"],
                "extracted_to": str(args.extract_to) if args.extract_to else None,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
