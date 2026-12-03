import hashlib
import importlib.util
import json
import sqlite3
import zipfile
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.core.store import ALL_TABLES, now, uid
from backend.main import create_app
from backend.workspace import backups
from backend.workspace.backup_crypto import ENCRYPTION_MAGIC
from backend.workspace.migration import inspect_workspace, readonly_database

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("axiom_backup_cli", ROOT / "scripts/ops/backup_workspace.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
ACCOUNT = "GoogleDrive-test@example.org"


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    app = create_app(root)
    client = TestClient(app)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "An engineering fixture for testing complete research backups")
        page.insert_text((40, 90), "Theorem 1. Every term in the sequence is bounded.")
        page.insert_text((40, 130), "Proof. Every term is at most one by construction. QED.")
        content = pdf.tobytes()
    doc = client.post("/api/documents", files={"file": ("fixture.pdf", content, "application/pdf")}).json()
    assert client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"}).status_code == 200
    project = client.post("/api/projects", json={"name": "Backup fixture"}).json()
    assert client.put(f"/api/projects/{project['id']}/papers/{doc['id']}").status_code == 200
    folder = tmp_path / "cloud" / "My Drive" / "Axiom Backups"
    folder.parent.mkdir(parents=True)
    monkeypatch.setattr(
        backups, "drive_accounts", lambda: [{"id": ACCOUNT, "label": "test@example.org", "path": str(folder)}]
    )
    return app, client, root, folder, doc


def table_rows(root):
    with readonly_database(root / "knowledge.sqlite") as db:
        return {
            table: db.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()  # noqa: S608
            for table in ALL_TABLES
        }


def test_full_backup_restores_graph_pdfs_math_and_history_without_secrets(fixture, tmp_path):
    app, client, root, folder, doc = fixture
    # Include a valid checksummed source pointer and immutable source pair.
    source = root / "math-sources" / doc["id"]
    source.mkdir(parents=True)
    html = b"<html>A saved source snapshot</html>"
    digest = hashlib.sha256(html).hexdigest()
    index = json.dumps({"pdf_sha256": doc["sha256"]}).encode()
    (source / (digest + ".html")).write_bytes(html)
    (source / (digest + ".json")).write_bytes(index)
    (source / "current.json").write_text(
        json.dumps({"sha256": digest, "index_sha256": hashlib.sha256(index).hexdigest()})
    )
    for name in (".env", "cache/analysis-cache.sqlite", "backups/old.sqlite", "logs/application.log"):
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("private fixture secret")
    before = table_rows(root)
    response = client.post("/api/backups", json={"account_id": ACCOUNT})
    assert response.status_code == 201, response.text
    result = response.json()
    archive = Path(result["path"])
    assert archive.parent == folder and archive.is_file() and result["verified"]
    assert archive.name.endswith(".zip.enc") and result["encrypted"] is True
    assert archive.stat().st_mode & 0o777 == 0o600
    raw_bytes = archive.read_bytes()
    assert raw_bytes.startswith(ENCRYPTION_MAGIC)
    assert b"PK\x03\x04" not in raw_bytes and b"SQLite format 3" not in raw_bytes
    assert "not confirmed" in result["cloud_status"]
    manifest = backups.verify_archive(archive, root=root)
    assert set(manifest["files"]) == {
        "knowledge.sqlite",
        f"documents/{doc['id']}.pdf",
        *[f"math-sources/{doc['id']}/{p.name}" for p in source.iterdir()],
    }
    assert not any("-wal" in name or "-shm" in name for name in manifest["files"])
    restored = tmp_path / "restored"
    cli.extract_verified(archive, restored, root=root)
    assert table_rows(restored) == before == table_rows(root)
    assert inspect_workspace(restored) == manifest["counts"]
    assert (restored / "documents" / (doc["id"] + ".pdf")).read_bytes() == (
        root / "documents" / (doc["id"] + ".pdf")
    ).read_bytes()
    assert (restored / "math-sources" / doc["id"] / "current.json").read_bytes() == (
        source / "current.json"
    ).read_bytes()
    assert client.get("/api/backups").json()["last_backup"]["path"] == str(archive)
    assert backups.BackupManager(root).status()["last_backup"]["verified"]


def test_snapshot_includes_committed_wal_records(fixture, tmp_path):
    _, client, root, _, _ = fixture
    connection = sqlite3.connect(root / "knowledge.sqlite")
    connection.execute("PRAGMA wal_autocheckpoint=0")
    connection.execute(
        "INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
        (uid(), "wal-probe", "test", 1, None, "{}", "Committed WAL content", now()),
    )
    connection.commit()
    try:
        assert (root / "knowledge.sqlite-wal").stat().st_size > 0
        result = client.post("/api/backups", json={"account_id": ACCOUNT}).json()
        target = tmp_path / "restored"
        cli.extract_verified(Path(result["path"]), target, root=root)
        with readonly_database(target / "knowledge.sqlite") as db:
            assert (
                db.execute("SELECT note FROM revisions WHERE entity_id='wal-probe'").fetchone()[0]
                == "Committed WAL content"
            )
    finally:
        connection.close()


def test_database_edits_during_asset_copy_do_not_change_snapshot(fixture, tmp_path, monkeypatch):
    app, client, root, _, _ = fixture
    before = table_rows(root)
    original = backups.backup_database

    def snapshot_then_edit(source, destination):
        original(source, destination)
        with app.state.store.connect() as db:
            db.execute(
                "INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
                (uid(), "later-edit", "test", 1, None, "{}", "After snapshot", now()),
            )

    monkeypatch.setattr(backups, "backup_database", snapshot_then_edit)
    response = client.post("/api/backups", json={"account_id": ACCOUNT})
    assert response.status_code == 201, response.text
    restored = tmp_path / "restored"
    cli.extract_verified(Path(response.json()["path"]), restored, root=root)
    assert table_rows(restored) == before
    assert len(table_rows(root)["revisions"]) == len(before["revisions"]) + 1


def test_bad_pdf_does_not_publish_or_replace_previous_backup(fixture):
    _, client, root, folder, doc = fixture
    first = client.post("/api/backups", json={"account_id": ACCOUNT}).json()
    previous = Path(first["path"]).read_bytes()
    (root / "documents" / (doc["id"] + ".pdf")).write_bytes(b"changed")
    response = client.post("/api/backups", json={"account_id": ACCOUNT})
    assert response.status_code == 422
    assert list(folder.iterdir()) == [Path(first["path"])]
    assert Path(first["path"]).read_bytes() == previous
    assert client.get("/api/backups").json()["last_backup"] == first


def test_unavailable_or_arbitrary_destination_is_rejected(fixture, tmp_path):
    _, client, _, folder, _ = fixture
    for account in ("missing", "../../outside", str(tmp_path / "outside")):
        assert client.post("/api/backups", json={"account_id": account}).status_code == 422
    assert not folder.exists() and not (tmp_path / "outside").exists()


def test_concurrent_backup_is_rejected_and_status_reports_running(fixture):
    app, client, _, _, _ = fixture
    with app.state.backups.lock:
        assert client.get("/api/backups").json()["running"]
        assert client.post("/api/backups", json={"account_id": ACCOUNT}).status_code == 409
    assert not client.get("/api/backups").json()["running"]


def test_symlinked_destination_or_pdf_is_rejected(fixture, tmp_path):
    _, client, root, folder, doc = fixture
    other = tmp_path / "other"
    other.mkdir()
    folder.symlink_to(other, target_is_directory=True)
    assert client.post("/api/backups", json={"account_id": ACCOUNT}).status_code == 422
    folder.unlink()
    pdf = root / "documents" / (doc["id"] + ".pdf")
    pdf.rename(other / "original.pdf")
    pdf.symlink_to(other / "original.pdf")
    assert client.post("/api/backups", json={"account_id": ACCOUNT}).status_code == 422
    assert not folder.exists()


def test_copy_failure_cleans_partial_archive(fixture, monkeypatch):
    _, client, _, folder, _ = fixture
    original = backups.shutil.copyfileobj

    def fail_on_drive(source, destination, *args, **kwargs):
        if str(getattr(destination, "name", "")).endswith(".partial"):
            destination.write(b"partial")
            raise OSError("Drive unavailable")
        return original(source, destination, *args, **kwargs)

    monkeypatch.setattr(backups.shutil, "copyfileobj", fail_on_drive)
    assert client.post("/api/backups", json={"account_id": ACCOUNT}).status_code == 422
    assert folder.exists() and not list(folder.iterdir())


def test_tampered_or_unsafe_archives_fail_and_restore_never_overwrites(fixture, tmp_path):
    _, client, root, _, _ = fixture
    result = client.post("/api/backups", json={"account_id": ACCOUNT}).json()
    path = Path(result["path"])
    target = tmp_path / "existing"
    target.mkdir()
    with pytest.raises(ValueError, match="never overwritten"):
        cli.extract_verified(path, target, root=root)

    tampered_enc = tmp_path / "tampered.zip.enc"
    raw = bytearray(path.read_bytes())
    raw[len(ENCRYPTION_MAGIC) + 40] ^= 0xFF
    tampered_enc.write_bytes(bytes(raw))
    with pytest.raises(ValueError, match="wrong key or tampered"):
        backups.verify_archive(tampered_enc, root=root)
    with pytest.raises(ValueError, match="wrong key or tampered"):
        backups.verify_archive(path, key="wrong-passphrase-123")

    plain = tmp_path / "plain.zip"
    backups.build_archive(root, plain)
    broken = tmp_path / "broken.zip"
    with zipfile.ZipFile(plain) as original, zipfile.ZipFile(broken, "w") as archive:
        for name in original.namelist():
            archive.writestr(name, b"changed" if name == "knowledge.sqlite" else original.read(name))
    with pytest.raises(ValueError, match="checksum"):
        backups.verify_archive(broken)
    unsafe = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(unsafe, "w") as archive:
        data = b"escape"
        archive.writestr("../escape", data)
        archive.writestr("knowledge.sqlite", b"")
        archive.writestr(
            "manifest.json",
            json.dumps(
                {
                    "format": backups.FORMAT,
                    "version": 1,
                    "files": {
                        "../escape": {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
                        "knowledge.sqlite": {"bytes": 0, "sha256": hashlib.sha256(b"").hexdigest()},
                    },
                }
            ),
        )
    with pytest.raises(ValueError, match="Unsafe"):
        cli.extract_verified(unsafe, tmp_path / "rejected")
    assert not (tmp_path / "escape").exists() and not (tmp_path / "rejected").exists()


def test_changing_source_import_aborts_before_publication(fixture, monkeypatch):
    _, client, _, folder, _ = fixture
    snapshots = iter([{}, {"new-import.html": "changed"}])
    monkeypatch.setattr(backups, "source_files", lambda *_: next(snapshots))
    response = client.post("/api/backups", json={"account_id": ACCOUNT})
    assert response.status_code == 422 and "changed during backup" in response.text
    assert not folder.exists()


def test_drive_disconnect_after_build_does_not_create_local_fake_mount(fixture, monkeypatch):
    _, client, root, folder, _ = fixture
    original = backups.build_archive

    def build_and_disconnect(*args):
        result = original(*args)
        monkeypatch.setattr(backups, "drive_accounts", lambda: [])
        return result

    monkeypatch.setattr(backups, "build_archive", build_and_disconnect)
    response = client.post("/api/backups", json={"account_id": ACCOUNT})
    assert response.status_code == 422 and "unavailable" in response.text
    assert not folder.exists() and not (root / "backup-status.json").exists()


def test_repeated_backups_keep_distinct_complete_archives(fixture):
    _, client, root, folder, _ = fixture
    first = client.post("/api/backups", json={"account_id": ACCOUNT}).json()
    second = client.post("/api/backups", json={"account_id": ACCOUNT}).json()
    assert first["path"] != second["path"] and len(list(folder.glob("*.zip.enc"))) == 2
    assert backups.verify_archive(Path(first["path"]), root=root)["counts"] == second["counts"]


def test_passphrase_backup_encrypts_with_explicit_secret(fixture, tmp_path):
    _, client, root, _, _ = fixture
    passphrase = "my-strong-research-passphrase"  # noqa: S105
    response = client.post("/api/backups", json={"account_id": ACCOUNT, "passphrase": passphrase})
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["encrypted"] is True and result["key_source"] == "passphrase"
    archive = Path(result["path"])
    manifest = backups.verify_archive(archive, key=passphrase)
    restored = tmp_path / "restored-passphrase"
    cli.extract_verified(archive, restored, key=passphrase)
    assert inspect_workspace(restored) == manifest["counts"]
    with pytest.raises(ValueError, match="not found|wrong key"):
        backups.verify_archive(archive, root=root)


def test_account_discovery_uses_only_available_google_drive_mounts(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    cloud = tmp_path / "Library/CloudStorage"
    (cloud / "GoogleDrive-present@example.org/My Drive").mkdir(parents=True)
    (cloud / "GoogleDrive-not-mounted@example.org").mkdir()
    (cloud / "Unrelated/My Drive").mkdir(parents=True)
    accounts = backups.drive_accounts()
    assert [a["id"] for a in accounts] == ["GoogleDrive-present@example.org"]
