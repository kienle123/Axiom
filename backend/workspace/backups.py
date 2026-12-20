"""Verified full research snapshots, published to Google Drive for desktop.

The working SQLite database never lives in the sync folder. Cloud upload status
belongs to Drive for desktop; a successful local write is not an upload receipt.
"""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import uuid
import zipfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..core.store import now
from .backup_crypto import (
    ENCRYPTION_LABEL,
    backup_key_source,
    decrypt_file,
    encrypt_file,
    is_encrypted_backup,
    resolve_backup_key,
)
from .migration import backup_database, file_hash, inspect_workspace, readonly_database
from .visualization_files import (
    copy_visualization_files,
    expected_visualization_files,
    verify_visualization_files,
)

FORMAT = "axiom-workspace-backup"


def drive_accounts():
    cloud = Path.home() / "Library/CloudStorage"
    return [
        {
            "id": path.name,
            "label": path.name.removeprefix("GoogleDrive-"),
            "path": str(path / "My Drive" / "Axiom Backups"),
        }
        for path in sorted(cloud.glob("GoogleDrive-*"))
        if not path.is_symlink() and (path / "My Drive").is_dir()
    ]


def drive_destination(account_id, workspace):
    account = next((a for a in drive_accounts() if a["id"] == account_id), None)
    if not account:
        raise ValueError("Google Drive account is unavailable. Open Drive for desktop, then refresh.")
    path = Path(account["path"])
    if path.is_symlink():
        raise ValueError("The backup folder must not be a symlink.")
    root, target = workspace.resolve(), path.resolve()
    if root == target or root in target.parents or target in root.parents:
        raise ValueError("The backup folder must be separate from the working data directory.")
    return path


def source_files(root, document_ids):
    """Only durable math sources belonging to documents in the database snapshot."""
    directory = root / "math-sources"
    if directory.is_symlink():
        raise ValueError("Source mathematics must not be symlinked.")
    files = {}
    for doc_id in document_ids:
        folder = directory / doc_id
        if folder.is_symlink():
            raise ValueError("Source mathematics must not contain symlinks.")
        if not folder.exists():
            continue
        for path in sorted(folder.rglob("*")):
            if path.is_symlink():
                raise ValueError("Source mathematics must not contain symlinks.")
            if path.is_file() and not path.name.startswith(".source-"):
                files[path.relative_to(root).as_posix()] = file_hash(path)
    return files


def check_source_pointers(root, documents):
    for doc_id, pdf_hash in documents.items():
        folder = root / "math-sources" / doc_id
        tex = folder / "tex-current.json"
        if tex.exists():
            record = json.loads(tex.read_text())
            digest = record.get("sha256", "")
            if not re.fullmatch("[a-f0-9]{64}", digest):
                raise ValueError("Invalid TeX source pointer in the workspace.")
            if record.get("pdf_sha256") != pdf_hash:
                raise ValueError("TeX source belongs to a different PDF.")
            if file_hash(folder / (digest + ".tex-source")) != digest:
                raise ValueError("TeX source checksum failed.")
        pointer = folder / "current.json"
        if not pointer.exists():
            continue
        data = json.loads(pointer.read_text())
        digest = data.get("sha256", "")
        if not re.fullmatch("[a-f0-9]{64}", digest):
            raise ValueError("Invalid source-math pointer in the workspace.")
        index = folder / (digest + ".json")
        if file_hash(folder / (digest + ".html")) != digest:
            raise ValueError("Source-math HTML checksum failed.")
        if data.get("index_sha256") and file_hash(index) != data["index_sha256"]:
            raise ValueError("Source-math index checksum failed.")
        if json.loads(index.read_text())["pdf_sha256"] != pdf_hash:
            raise ValueError("Source mathematics belongs to a different PDF.")


def _verify_zip_archive(path: Path):
    """Stream checksums without extracting potentially unsafe archive paths."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or "manifest.json" not in names:
            raise ValueError("Invalid or duplicate backup entries.")
        if archive.getinfo("manifest.json").file_size > 16 * 1024 * 1024:
            raise ValueError("Backup manifest is too large.")
        manifest = json.loads(archive.read("manifest.json"))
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
            digest = hashlib.sha256()
            size = 0
            with archive.open(name) as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
                    size += len(block)
            if size != expected["bytes"] or digest.hexdigest() != expected["sha256"]:
                raise ValueError(f"Backup checksum failed: {name}")
    return manifest


def verify_archive(path, *, key: str | None = None, root: Path | None = None):
    """Verify either a plaintext backup ZIP or an encrypted Axiom backup archive."""
    archive_path = Path(path)
    if not is_encrypted_backup(archive_path):
        return _verify_zip_archive(archive_path)
    resolved_key, _ = (
        (key.strip(), "passphrase") if key is not None else resolve_backup_key(root, create=False)
    )
    with tempfile.TemporaryDirectory(prefix=".axiom-verify-") as temporary:
        decrypted = Path(temporary) / "decrypted.zip"
        decrypt_file(archive_path, decrypted, resolved_key)
        return _verify_zip_archive(decrypted)


def build_archive(workspace, destination):
    """Snapshot SQLite first, then copy exactly its immutable paper archive."""
    if (workspace / "knowledge.sqlite").is_symlink() or (workspace / "documents").is_symlink():
        raise ValueError("The database and document archive must not be symlinked.")
    with tempfile.TemporaryDirectory(prefix="axiom-snapshot-") as temporary:
        stage = Path(temporary)
        backup_database(workspace / "knowledge.sqlite", stage / "knowledge.sqlite")
        # A completed backup is a standalone database, without WAL/SHM companions.
        with closing(sqlite3.connect(stage / "knowledge.sqlite")) as copied_db:
            copied_db.execute("PRAGMA journal_mode=DELETE")
        with readonly_database(stage / "knowledge.sqlite") as db:
            documents = dict(db.execute("SELECT id,sha256 FROM documents"))
            expected_visualizations = expected_visualization_files(db)
            database_schema = db.execute("PRAGMA user_version").fetchone()[0]
        (stage / "documents").mkdir(mode=0o700)
        for doc_id, expected in documents.items():
            if str(uuid.UUID(doc_id)) != doc_id:
                raise ValueError("Invalid document identifier in snapshot.")
            source = workspace / "documents" / (doc_id + ".pdf")
            if source.is_symlink():
                raise ValueError("A source PDF is symlinked.")
            copied = stage / "documents" / source.name
            shutil.copyfile(source, copied)
            if file_hash(copied) != expected:
                raise ValueError("A source PDF is missing or changed; backup was not published.")
        sources = source_files(workspace, documents)
        for name, expected in sources.items():
            copied = stage / name
            copied.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            shutil.copyfile(workspace / name, copied)
            if file_hash(copied) != expected:
                raise ValueError("Source mathematics changed during backup. Retry when imports finish.")
        if source_files(workspace, documents) != sources:
            raise ValueError("Source mathematics changed during backup. Retry when imports finish.")
        if expected_visualizations:
            copied_visualizations = copy_visualization_files(workspace, stage, expected_visualizations)
            if verify_visualization_files(workspace, expected_visualizations) != copied_visualizations:
                raise ValueError("Visualizations changed during backup. Retry when saves finish.")
        check_source_pointers(stage, documents)
        counts = inspect_workspace(stage)
        files = {
            p.relative_to(stage).as_posix(): {"sha256": file_hash(p), "bytes": p.stat().st_size}
            for p in sorted(stage.rglob("*"))
            if p.is_file()
        }
        manifest = {
            "format": FORMAT,
            "version": 1,
            "created_at": now(),
            "database_schema": database_schema,
            "counts": counts,
            "files": files,
            "excluded": [
                "credentials",
                "application runtime",
                "logs",
                "analysis cache",
                "older database backups",
            ],
            "note": "A full research snapshot. Local archive verification does not confirm Google Drive upload.",
        }
        with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
            for name in files:
                archive.write(stage / name, name)
            archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
        verify_archive(destination)
        return manifest


class BackupManager:
    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()

    def status(self):
        last = None
        try:
            last = json.loads((self.root / "backup-status.json").read_text())
        except (OSError, ValueError):
            pass
        return {
            "accounts": drive_accounts(),
            "running": self.lock.locked(),
            "last_backup": last,
            "cloud_status": "Check Google Drive for desktop to confirm upload.",
            "encrypted": True,
            "key_source": backup_key_source(self.root),
        }

    def create(self, account_id, *, passphrase: str | None = None):
        if not self.lock.acquire(blocking=False):
            raise HTTPException(409, "An Axiom backup is already running.")
        try:
            key, key_source = resolve_backup_key(self.root, passphrase=passphrase, create=True)
            target = drive_destination(account_id, self.root)
            with tempfile.TemporaryDirectory(prefix="axiom-backup-") as temporary:
                archive = Path(temporary) / "backup.zip"
                encrypted_archive = Path(temporary) / "backup.zip.enc"
                manifest = build_archive(self.root, archive)
                encrypt_file(archive, encrypted_archive, key)
                # Recheck the account is mounted before creating any destination folders.
                if drive_destination(account_id, self.root) != target:
                    raise ValueError("Google Drive destination changed during backup.")
                target.mkdir(exist_ok=True, mode=0o700)
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                name = f"axiom-{stamp}-{uuid.uuid4().hex[:8]}.zip.enc"
                partial = target / ("." + name + ".partial")
                final = target / name
                try:
                    with encrypted_archive.open("rb") as source, partial.open("xb") as copied:
                        os.chmod(partial, 0o600)
                        shutil.copyfileobj(source, copied, length=1024 * 1024)
                        copied.flush()
                        os.fsync(copied.fileno())
                    if file_hash(partial) != file_hash(encrypted_archive):
                        raise ValueError("Backup destination checksum failed.")
                    partial.rename(final)
                finally:
                    partial.unlink(missing_ok=True)
                result = {
                    "created_at": manifest["created_at"],
                    "account_id": account_id,
                    "path": str(final),
                    "bytes": final.stat().st_size,
                    "sha256": file_hash(encrypted_archive),
                    "counts": manifest["counts"],
                    "verified": True,
                    "encrypted": True,
                    "encryption_format": ENCRYPTION_LABEL,
                    "key_source": key_source,
                    "cloud_status": "Upload managed by Google Drive for desktop; not confirmed by Axiom.",
                }
                # The completed archive is authoritative if local status persistence fails.
                try:
                    from ..sources.math_html import atomic

                    atomic(self.root / "backup-status.json", json.dumps(result).encode())
                except OSError:
                    result["warning"] = "Backup saved, but Axiom could not save its last-backup status."
                return result
        finally:
            self.lock.release()


class BackupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: str = Field(min_length=1, max_length=250)
    passphrase: str | None = Field(default=None, min_length=12, max_length=256)


def register_backups(app, store):
    manager = BackupManager(store.root)
    app.state.backups = manager

    @app.get("/api/backups")
    def status():
        return manager.status()

    @app.post("/api/backups", status_code=201)
    def create(body: BackupRequest):
        try:
            return manager.create(body.account_id, passphrase=body.passphrase)
        except (ValueError, OSError, RuntimeError, sqlite3.Error, zipfile.BadZipFile, KeyError) as exc:
            raise HTTPException(422, f"Backup could not be completed: {exc}") from exc
