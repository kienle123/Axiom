"""Strict path, symlink, size, and SHA-256 verification for saved visualization HTML artifacts."""

from __future__ import annotations

import hashlib
import re
import shutil
import sqlite3
import uuid
from pathlib import Path, PurePosixPath

VISUALIZATION_DIR = "visualizations"
STANDALONE_BUCKET = "_standalone"
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


def _file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _validate_uuid(value: str, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Invalid {label} identifier in visualization record")
    if str(uuid.UUID(value)) != value:
        raise ValueError(f"Non-canonical {label} identifier in visualization record")
    return value


def visualization_html_relpath(document_id: str | None, viz_id: str, html_sha256: str) -> PurePosixPath:
    """Return the canonical relative POSIX path for a saved visualization HTML artifact."""
    checked_viz_id = _validate_uuid(viz_id, "visualization")
    bucket = STANDALONE_BUCKET if document_id is None else _validate_uuid(document_id, "document")
    if not isinstance(html_sha256, str) or not _SHA256_RE.fullmatch(html_sha256):
        raise ValueError("Invalid visualization HTML SHA-256 digest")
    return PurePosixPath(VISUALIZATION_DIR) / bucket / checked_viz_id / f"{html_sha256}.html"


def expected_visualization_files(db: sqlite3.Connection) -> dict[str, tuple[str, int | None]]:
    """Map every DB-referenced visualization HTML relpath to (sha256, html_bytes)."""
    has_table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='node_visualizations'"
    ).fetchone()
    if not has_table:
        return {}
    expected: dict[str, tuple[str, int | None]] = {}
    rows = db.execute(
        "SELECT id, document_id, html_sha256, html_bytes FROM node_visualizations WHERE html_sha256 IS NOT NULL"
    )
    for viz_id, document_id, html_sha256, html_bytes in rows:
        if html_bytes is not None and (not isinstance(html_bytes, int) or html_bytes < 0):
            raise ValueError(f"Invalid html_bytes for visualization {viz_id}")
        rel = visualization_html_relpath(document_id, viz_id, html_sha256).as_posix()
        previous = expected.get(rel)
        if previous is not None and previous != (html_sha256, html_bytes):
            raise ValueError(f"Conflicting metadata for visualization artifact: {rel}")
        expected[rel] = (html_sha256, html_bytes)
    return dict(sorted(expected.items()))


def _check_no_symlinks(root: Path, relative: PurePosixPath) -> Path:
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Refusing symlink in visualization storage: {relative.as_posix()}")
    return current


def verify_visualization_files(root: Path, expected: dict[str, tuple[str, int | None]]) -> dict[str, str]:
    """Verify every expected visualization HTML file exists without symlinks and matches SHA-256/size."""
    base = root / VISUALIZATION_DIR
    if base.is_symlink():
        raise ValueError("Visualization storage must not be symlinked.")
    verified: dict[str, str] = {}
    for rel_str, (expected_sha, expected_bytes) in sorted(expected.items()):
        relative = PurePosixPath(rel_str)
        if (
            relative.is_absolute()
            or ".." in relative.parts
            or not relative.parts
            or relative.parts[0] != VISUALIZATION_DIR
        ):
            raise ValueError(f"Unsafe visualization path: {rel_str}")
        target = _check_no_symlinks(root, relative)
        if not target.is_file():
            raise ValueError(f"Visualization HTML artifact is missing: {rel_str}")
        actual_size = target.stat().st_size
        if expected_bytes is not None and actual_size != expected_bytes:
            raise ValueError(f"Visualization HTML size mismatch: {rel_str}")
        actual_sha = _file_hash(target)
        if actual_sha != expected_sha:
            raise ValueError(f"Visualization HTML checksum failed: {rel_str}")
        verified[rel_str] = actual_sha
    return verified


def copy_visualization_files(
    source: Path, target: Path, expected: dict[str, tuple[str, int | None]]
) -> dict[str, str]:
    """Copy only DB-referenced visualization HTML artifacts with strict permissions and checksum verification."""
    verified = verify_visualization_files(source, expected)
    for rel_str in sorted(verified):
        relative = PurePosixPath(rel_str)
        src_path = source / relative
        dst_path = target / relative
        parent = target
        for part in relative.parts[:-1]:
            parent = parent / part
            parent.mkdir(exist_ok=True, mode=0o700)
            parent.chmod(0o700)
        shutil.copyfile(src_path, dst_path)
        dst_path.chmod(0o600)
    return verify_visualization_files(target, expected)
