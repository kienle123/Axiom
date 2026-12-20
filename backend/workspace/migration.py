"""Verified, atomic publication of a local workspace. The original is never deleted."""

import hashlib
import json
import shutil
import sqlite3
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

from ..core.store import ALL_TABLES, DATABASE_VERSION, Store, now, validated_table
from .visualization_files import (
    copy_visualization_files,
    expected_visualization_files,
    verify_visualization_files,
)

TABLES = ALL_TABLES


def present_tables(db):
    known = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return [table for table in ALL_TABLES if table in known]


def workspace_counts(root: Path):
    with readonly_database(root / "knowledge.sqlite") as db:
        return {
            table: db.execute(f"SELECT count(*) FROM {validated_table(table)}").fetchone()[0]  # noqa: S608
            for table in present_tables(db)
        }


@contextmanager
def readonly_database(path: Path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15)) as db:
        yield db


def file_hash(path: Path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def backup_database(source: Path, destination: Path):
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with readonly_database(source) as original, closing(sqlite3.connect(destination)) as copied:
        original.backup(copied)
    destination.chmod(0o600)


def restore_database(source: Path, destination: Path):
    """Caller owns the workspace and has stopped all application writers."""
    with readonly_database(source) as original, closing(sqlite3.connect(destination)) as restored:
        original.backup(restored)


def inspect_workspace(root: Path):
    database = root / "knowledge.sqlite"
    if database.is_symlink():
        raise RuntimeError("Refusing a symlinked database during migration")
    with readonly_database(database) as db:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("SQLite integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Workspace has dangling database references")
        if db.execute("PRAGMA user_version").fetchone()[0] not in range(1, DATABASE_VERSION + 1):
            raise RuntimeError(f"Migration only supports workspace schemas 1 through {DATABASE_VERSION}")
        counts = {
            table: db.execute(f"SELECT count(*) FROM {validated_table(table)}").fetchone()[0]  # noqa: S608
            for table in present_tables(db)
        }
        for doc_id, expected in db.execute("SELECT id,sha256 FROM documents"):
            if str(uuid.UUID(doc_id)) != doc_id:
                raise RuntimeError("Invalid source document identifier")
            path = root / "documents" / f"{doc_id}.pdf"
            if path.is_symlink() or not path.is_file() or file_hash(path) != expected:
                raise RuntimeError(f"PDF is missing, changed, or symlinked: {doc_id}")
        try:
            verify_visualization_files(root, expected_visualization_files(db))
        except ValueError as exc:
            raise RuntimeError(str(exc)) from exc
    return counts


def migrate_workspace(source: Path, target: Path):
    """Caller must stop writers/take workspace ownership before invoking migration."""
    source, target = source.resolve(), target.resolve()
    if source == target:
        return {"action": "already_selected", "counts": inspect_workspace(target)}
    if source in target.parents or target in source.parents:
        raise RuntimeError("Source and target workspaces must not contain one another")
    if target.exists() and any(target.iterdir()):
        marker = target / "migration.json"
        if marker.is_file() and json.loads(marker.read_text())["source"] == str(source):
            return {"action": "already_migrated", "counts": inspect_workspace(target)}
        raise RuntimeError("Destination already contains data. Refusing to overwrite or combine workspaces.")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stage = target.parent / f".data-migration-{uuid.uuid4().hex}"
    stage.mkdir(mode=0o700)
    try:
        source_db = source / "knowledge.sqlite"
        if source_db.is_file():
            before = inspect_workspace(source)
            # SQLite's backup API includes committed WAL data; copying the .sqlite
            # file alone would lose records if a WAL has not been checkpointed.
            with (
                readonly_database(source_db) as original,
                closing(sqlite3.connect(stage / "knowledge.sqlite")) as copied,
            ):
                original.backup(copied)
                expected_visualizations = expected_visualization_files(original)
            directory = source / "documents"
            if directory.exists():
                if directory.is_symlink() or any(p.is_symlink() for p in directory.rglob("*")):
                    raise RuntimeError("Refusing symlinks in the document archive")
                shutil.copytree(directory, stage / "documents")
            else:
                (stage / "documents").mkdir()
            # Source mathematics is durable evidence, separate from disposable analysis caches.
            sources = source / "math-sources"
            if sources.exists():
                if sources.is_symlink() or any(p.is_symlink() for p in sources.rglob("*")):
                    raise RuntimeError("Refusing symlinks in source mathematics")
                hashes = {
                    str(p.relative_to(sources)): file_hash(p) for p in sources.rglob("*") if p.is_file()
                }
                shutil.copytree(sources, stage / "math-sources")
                if hashes != {
                    str(p.relative_to(stage / "math-sources")): file_hash(p)
                    for p in (stage / "math-sources").rglob("*")
                    if p.is_file()
                }:
                    raise RuntimeError("Source mathematics changed during migration")
            if expected_visualizations:
                try:
                    copy_visualization_files(source, stage, expected_visualizations)
                except ValueError as exc:
                    raise RuntimeError(str(exc)) from exc
        else:
            if source.exists() and any(p.name != ".server.lock" for p in source.iterdir()):
                raise RuntimeError(
                    "The source contains files but no knowledge database; inspect it before migrating"
                )
            Store(stage)
            before = {table: 0 for table in TABLES}
        after = inspect_workspace(stage)
        if before != after:
            raise RuntimeError("Migrated table counts differ from the original workspace")
        for path in stage.rglob("*"):
            path.chmod(0o700 if path.is_dir() else 0o600)
        manifest = {
            "version": 1,
            "source": str(source),
            "created_at": now(),
            "counts_at_migration": after,
            "verification": "SQLite quick_check + foreign keys + table counts + every referenced PDF SHA-256",
        }
        (stage / "migration.json").write_text(json.dumps(manifest, indent=2) + "\n")
        (stage / "migration.json").chmod(0o600)
        if target.exists():
            target.rmdir()  # Only a verified-empty destination is removable.
        stage.rename(target)
        return {"action": "migrated", "counts": after}
    finally:
        if stage.exists():
            shutil.rmtree(stage)
