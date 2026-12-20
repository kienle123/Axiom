import importlib.util
import json
import os
import plistlib
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.core import locations
from backend.core.store import ALL_TABLES, DATABASE_VERSION, Store, now, uid
from backend.main import create_app
from backend.run import log_configuration, workspace_lock
from backend.workspace.migration import file_hash, inspect_workspace, migrate_workspace

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("axiom_service_cli", ROOT / "scripts" / "macos" / "service.py")
service = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = service
spec.loader.exec_module(service)


def populate(root):
    client = TestClient(create_app(root))
    doc = client.post("/api/demo").json()
    assert client.post(f"/api/documents/{doc['id']}/extract", json={}).status_code == 200
    n = next(n for n in client.get("/api/graph").json()["nodes"] if n["candidate"])
    assert (
        client.post(
            f"/api/proposals/{n['id']}/review", json={"action": "accept", "expected_version": 1}
        ).status_code
        == 200
    )
    return doc


def test_default_macos_location_and_explicit_override(tmp_path, monkeypatch):
    monkeypatch.setattr(locations.sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.delenv("AXIOM_DATA_DIR", raising=False)
    assert locations.data_directory() == tmp_path / "Library/Application Support/Axiom/data"
    monkeypatch.setenv("AXIOM_DATA_DIR", str(tmp_path / "configured data"))
    assert locations.data_directory() == tmp_path / "configured data"
    assert locations.data_directory(tmp_path / "explicit") == tmp_path / "explicit"


def test_environment_file_precedence_without_exposing_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(locations, "application_support", lambda: tmp_path / "installed")
    monkeypatch.setattr(locations, "PROJECT_ROOT", tmp_path / "source")
    (tmp_path / "source").mkdir()
    local = tmp_path / "source/.env"
    local.write_text("AXIOM_MODEL_API_KEY=private\n")
    assert locations.environment_file() == local
    installed = tmp_path / "installed/config/.env"
    installed.parent.mkdir(parents=True)
    installed.write_text("AXIOM_MODEL_API_KEY=other-private\n")
    assert locations.environment_file() == installed
    monkeypatch.setenv("AXIOM_ENV_FILE", str(local))
    assert locations.environment_file() == local


def test_importing_api_does_not_initialize_real_workspace(tmp_path):
    target = tmp_path / "must-not-exist"
    env = {**os.environ, "AXIOM_DATA_DIR": str(target)}
    subprocess.run([sys.executable, "-c", "import backend.main"], env=env, cwd=ROOT, check=True)
    assert not target.exists()


def test_workspace_copy_preserves_records_history_pdf_and_original(tmp_path):
    original, target = tmp_path / "source", tmp_path / "Application Support/data"
    doc = populate(original)
    before = inspect_workspace(original)
    result = migrate_workspace(original, target)
    assert result["counts"] == before == inspect_workspace(target) == inspect_workspace(original)
    assert file_hash(original / "documents" / f"{doc['id']}.pdf") == file_hash(
        target / "documents" / f"{doc['id']}.pdf"
    )
    assert json.loads((target / "migration.json").read_text())["source"] == str(original)
    assert (target.stat().st_mode & 0o777) == 0o700
    assert (target / "knowledge.sqlite").stat().st_mode & 0o777 == 0o600
    reopened = TestClient(create_app(target))
    accepted = [
        n for n in reopened.get("/api/graph").json()["nodes"] if not n["candidate"] and n["type"] != "source"
    ]
    assert len(accepted) == 1
    assert len(reopened.get(f"/api/history/{accepted[0]['id']}").json()) == 2


def test_copy_includes_uncheckpointed_wal(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    Store(source)
    db = sqlite3.connect(source / "knowledge.sqlite")
    db.execute("PRAGMA wal_autocheckpoint=0")
    db.execute(
        "INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
        (uid(), "wal-only", "probe", 1, None, "{}", "Committed WAL record", now()),
    )
    db.commit()
    assert (source / "knowledge.sqlite-wal").stat().st_size > 0
    try:
        migrate_workspace(source, target)
        with sqlite3.connect(target / "knowledge.sqlite") as copied:
            assert (
                copied.execute("SELECT note FROM revisions WHERE entity_id='wal-only'").fetchone()[0]
                == "Committed WAL record"
            )
    finally:
        db.close()


def test_repeat_migration_does_not_overwrite_newer_target(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    Store(source)
    migrate_workspace(source, target)
    with Store(target).connect() as db:
        db.execute(
            "INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
            (uid(), "new-target", "probe", 1, None, "{}", "Added after migration", now()),
        )
    result = migrate_workspace(source, target)
    assert result["action"] == "already_migrated" and result["counts"]["revisions"] == 1
    assert inspect_workspace(source)["revisions"] == 0


def test_missing_pdf_fails_without_publishing_or_changing_source(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    doc = populate(source)
    (source / "documents" / f"{doc['id']}.pdf").unlink()
    with pytest.raises(RuntimeError, match="PDF is missing"):
        migrate_workspace(source, target)
    assert (source / "knowledge.sqlite").exists() and not target.exists()
    assert not list(tmp_path.glob(".data-migration-*"))


def test_refuse_unrelated_destination_and_symlinked_document(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    doc = populate(source)
    Store(target)
    with pytest.raises(RuntimeError, match="already contains data"):
        migrate_workspace(source, target)
    pdf = source / "documents" / f"{doc['id']}.pdf"
    original = tmp_path / "original.pdf"
    pdf.rename(original)
    pdf.symlink_to(original)
    with pytest.raises(RuntimeError, match="symlinked"):
        migrate_workspace(source, tmp_path / "other")


def test_fresh_workspace_can_be_initialized_with_ownership_lock(tmp_path):
    source, target = tmp_path / "source", tmp_path / "target"
    with workspace_lock(source):
        result = migrate_workspace(source, target)
    assert result["counts"] == {table: 0 for table in ALL_TABLES}


def test_workspace_lock_prevents_second_owner_and_releases(tmp_path):
    with workspace_lock(tmp_path):
        with pytest.raises(RuntimeError, match="already open"):
            with workspace_lock(tmp_path):
                pass
    with workspace_lock(tmp_path):
        pass


def test_interrupted_run_recovery_preserves_completed_runs_and_graph(tmp_path):
    doc = populate(tmp_path)
    store = Store(tmp_path)
    before = inspect_workspace(tmp_path)
    with store.connect() as db:
        db.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
            (uid(), doc["id"], "model", "running", "{}", "[]", None, None, now()),
        )
    with workspace_lock(tmp_path):
        assert store.recover_interrupted_runs() == 1
        assert store.recover_interrupted_runs() == 0
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM runs WHERE status='complete'").fetchone()[0] == 1
        assert (
            db.execute("SELECT error FROM runs WHERE status='failed'")
            .fetchone()[0]
            .startswith("Extraction was interrupted")
        )
    after = inspect_workspace(tmp_path)
    assert all(after[t] == before[t] for t in before if t != "runs")


def test_future_schema_is_not_silently_downgraded(tmp_path):
    tmp_path.mkdir(exist_ok=True)
    with sqlite3.connect(tmp_path / "knowledge.sqlite") as db:
        db.execute("PRAGMA user_version=999")
    with pytest.raises(RuntimeError, match="not supported"):
        Store(tmp_path)
    with sqlite3.connect(tmp_path / "knowledge.sqlite") as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 999


def test_launch_agent_is_loopback_private_and_independent_of_checkout(tmp_path):
    p = service.Locations(tmp_path / "User With Spaces")
    release = p.base / "releases" / "abc123"
    agent = plistlib.loads(plistlib.dumps(service.launch_agent(p, release, 8123)))
    args = agent["ProgramArguments"]
    assert args[:3] == [str(release / ".venv/bin/python"), "-m", "backend.run"]
    assert str(p.data) in args and str(p.config) in args and "8123" in args
    assert agent["RunAtLoad"] and agent["KeepAlive"] and agent["ThrottleInterval"] >= 10
    assert agent["Umask"] == 0o077 and agent["WorkingDirectory"] == str(release)
    assert str(ROOT) not in plistlib.dumps(agent).decode()
    assert "API_KEY" not in json.dumps(agent)
    script = service.launcher_script(release).decode()
    assert '"$@"' in script
    assert str(release / ".venv/bin/python") in script
    assert subprocess.run(["/bin/sh", "-n"], input=script, text=True, capture_output=True).returncode == 0


def test_rotating_application_and_access_logs_are_bounded(tmp_path):
    config = log_configuration(tmp_path)
    assert set(config["handlers"]) == {"application", "access"}
    for handler in config["handlers"].values():
        assert handler["class"] == "logging.handlers.RotatingFileHandler"
        assert handler["maxBytes"] == 5 * 1024 * 1024 and 0 < handler["backupCount"] <= 5


def test_release_identity_and_payload_exclude_research_and_credentials(tmp_path):
    p = service.Locations(tmp_path)
    paths = list(service.payload_files(ROOT))
    assert not any(path.name == ".env" or ROOT / "data" in path.parents for path in paths)
    assert not any(
        ROOT / "scripts" / folder in path.parents for path in paths for folder in ("qa", "maintenance", "dev")
    )
    assert any(path.name == "run.py" for path in paths)
    assert service.release_path(ROOT, p) == service.release_path(ROOT, p)


def test_takeover_will_not_stop_unknown_port_owner(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "listener_pids", lambda port: [12345])
    monkeypatch.setattr(
        service, "execute", lambda *a, **k: SimpleNamespace(stdout="/some/unrelated/process", returncode=0)
    )
    killed = []
    monkeypatch.setattr(service.os, "kill", lambda *a: killed.append(a))
    with pytest.raises(RuntimeError, match="not a verified"):
        service.stop_legacy(tmp_path, 8000, True)
    assert killed == []


def test_failed_install_restores_old_plist_and_config(tmp_path, monkeypatch):
    p = service.Locations(tmp_path)
    p.config.parent.mkdir(parents=True)
    p.config.write_text("AXIOM_MODEL_API_KEY=private-preserved\n")
    p.agent.parent.mkdir(parents=True)
    old_plist = plistlib.dumps({"Label": service.SERVICE_LABEL, "old": True})
    p.agent.write_bytes(old_plist)
    monkeypatch.setattr(service, "prepare_release", lambda *a: None)
    monkeypatch.setattr(service, "is_loaded", lambda *a: False)
    monkeypatch.setattr(service, "stop_legacy", lambda *a: None)
    monkeypatch.setattr(
        service, "migrate_workspace", lambda *a: (_ for _ in ()).throw(RuntimeError("Simulated copy failure"))
    )
    with pytest.raises(RuntimeError, match="Simulated copy failure"):
        service.install(ROOT, p, explicit_data=tmp_path / "source")
    assert p.agent.read_bytes() == old_plist
    assert p.config.read_text() == "AXIOM_MODEL_API_KEY=private-preserved\n"


def fake_project(root):
    for directory in ("backend", "frontend/dist", "examples", "scripts"):
        (root / directory).mkdir(parents=True)
    (root / "backend/placeholder.py").write_text("# Application payload\n")
    (root / "frontend/dist/index.html").write_text("<html>Axiom</html>")
    (root / "requirements.txt").write_text("")
    (root / "requirements.lock").write_text("")
    (root / ".env").write_text("AXIOM_MODEL_API_KEY=private-test-key\n")
    return root


def test_install_is_repeatable_and_preserves_newer_research(tmp_path, monkeypatch, capsys):
    source = fake_project(tmp_path / "source")
    p = service.Locations(tmp_path / "user")
    loaded = {"value": False}
    commands = []

    def execute(args, **kwargs):
        args = list(map(str, args))
        commands.append(args)
        if "bootstrap" in args:
            loaded["value"] = True
        if "bootout" in args:
            loaded["value"] = False
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    monkeypatch.setattr(service, "execute", execute)
    monkeypatch.setattr(service, "is_loaded", lambda p: loaded["value"])
    monkeypatch.setattr(service, "prepare_release", lambda *a: None)
    monkeypatch.setattr(service, "stop_legacy", lambda *a: None)
    monkeypatch.setattr(service, "wait_port_free", lambda *a: None)
    monkeypatch.setattr(service, "wait_healthy", lambda *a, **k: {"pid": 123})
    service.install(source, p)
    assert p.metadata.is_file() and p.agent.is_file()
    assert service.dotenv_values(p.config)["AXIOM_MODEL_API_KEY"] == "private-test-key"
    assert service.dotenv_values(p.config)["AXIOM_DATA_DIR"] == str(p.data)
    with Store(p.data).connect() as db:
        db.execute(
            "INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
            (uid(), "newer", "probe", 1, None, "{}", "Keep me", now()),
        )
    service.install(source, p)
    assert inspect_workspace(p.data)["revisions"] == 1
    assert "private-test-key" not in p.agent.read_text()
    assert "private-test-key" not in capsys.readouterr().out
    assert any("bootstrap" in args for args in commands) and any("bootout" in args for args in commands)


def test_runner_rejects_duplicate_workspace_before_binding(tmp_path):
    with workspace_lock(tmp_path):
        result = subprocess.run(  # noqa: S603
            [sys.executable, "-m", "backend.run", "--data-dir", str(tmp_path), "--port", "8765"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
    assert result.returncode == 1 and "already open" in result.stderr


def test_failed_activation_restores_pre_upgrade_database_and_service(tmp_path, monkeypatch):
    source = tmp_path / "source"
    fake_project(source)
    p = service.Locations(tmp_path / "user")
    Store(p.data)
    # Model a schema-1 installation containing a committed research revision.
    with sqlite3.connect(p.data / "knowledge.sqlite") as db:
        for table in reversed(ALL_TABLES[7:]):
            db.execute(f"DROP TABLE {table}")
        db.execute("PRAGMA user_version=1")
        db.execute(
            "INSERT INTO revisions VALUES (?,?,?,?,?,?,?,?)",
            (uid(), "retained", "probe", 1, None, "{}", "Keep research", now()),
        )
    p.config.parent.mkdir(parents=True)
    p.config.write_text("AXIOM_MODEL_API_KEY=private-preserved\n")
    p.agent.parent.mkdir(parents=True)
    old_plist = plistlib.dumps({"Label": service.SERVICE_LABEL, "old": True})
    p.agent.write_bytes(old_plist)
    p.metadata.write_text(json.dumps({"port": 8000, "release": "previous"}))
    p.launcher.write_text("old control")
    loaded = {"value": True}

    def execute(args, **kwargs):
        if "bootout" in args:
            loaded["value"] = False
        if "bootstrap" in args:
            loaded["value"] = True
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    def fail_after_upgrade(*args):
        Store(p.data)
        with sqlite3.connect(p.data / "knowledge.sqlite") as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == DATABASE_VERSION
        raise RuntimeError("Simulated post-migration failure")

    monkeypatch.setattr(service, "prepare_release", lambda *a: None)
    monkeypatch.setattr(service, "is_loaded", lambda *a: loaded["value"])
    monkeypatch.setattr(service, "execute", execute)
    monkeypatch.setattr(service, "stop_legacy", lambda *a: None)
    monkeypatch.setattr(service, "wait_port_free", lambda *a: None)
    monkeypatch.setattr(service, "wait_healthy", fail_after_upgrade)
    with pytest.raises(RuntimeError, match="post-migration failure"):
        service.install(source, p, explicit_data=source / "data")
    with sqlite3.connect(p.data / "knowledge.sqlite") as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
        assert db.execute("SELECT note FROM revisions").fetchall() == [("Keep research",)]
        assert not db.execute("SELECT name FROM sqlite_master WHERE name='projects'").fetchall()
    assert loaded["value"] and p.agent.read_bytes() == old_plist
    assert p.launcher.read_text() == "old control"
    assert json.loads(p.metadata.read_text())["release"] == "previous"
    assert p.config.read_text() == "AXIOM_MODEL_API_KEY=private-preserved\n"
    assert len(list((p.data / "backups").glob("failed-service-start-*.sqlite"))) == 1


def test_installer_waits_for_workspace_shutdown_without_retrying_body(monkeypatch):
    from contextlib import contextmanager

    attempts = []

    @contextmanager
    def delayed_lock(root):
        attempts.append(root)
        if len(attempts) == 1:
            raise RuntimeError("This workspace is already open in another Axiom process")
        yield

    monkeypatch.setattr(service, "workspace_lock", delayed_lock)
    monkeypatch.setattr(service.time, "sleep", lambda *a: None)
    with pytest.raises(RuntimeError, match="body failed"):
        with service.wait_workspace_lock(Path("/unused")):
            raise RuntimeError("body failed")
    assert len(attempts) == 2


def test_prune_releases_keeps_active_and_newest_previous(tmp_path):
    p = service.Locations(tmp_path)
    releases_dir = p.base / "releases"
    releases_dir.mkdir(parents=True)
    timestamps = {
        "oldest-active": 1000,
        "stale-a": 2000,
        "stale-b": 3000,
        "newest-previous": 4000,
    }
    for name, ts in timestamps.items():
        directory = releases_dir / name
        directory.mkdir()
        (directory / "marker").write_text(name)
        os.utime(directory, (ts, ts))
    marker_file = releases_dir / "README.txt"
    marker_file.write_text("keep non-directory files")

    removed = service.prune_releases(p, releases_dir / "oldest-active", keep=2)
    assert {path.name for path in removed} == {"stale-a", "stale-b"}
    assert (releases_dir / "oldest-active").is_dir()
    assert (releases_dir / "newest-previous").is_dir()
    assert marker_file.is_file()


def test_prune_update_backups_rotates_only_service_update_snapshots(tmp_path):
    p = service.Locations(tmp_path)
    backups_dir = p.data / "backups"
    backups_dir.mkdir(parents=True)

    for idx in range(7):
        snap = backups_dir / f"before-service-update-{idx}.sqlite"
        snap.write_text(f"snapshot {idx}")
        os.utime(snap, (1000 + idx * 10, 1000 + idx * 10))
        if idx in (0, 1, 6):
            for suffix in ("-wal", "-shm"):
                (backups_dir / f"before-service-update-{idx}.sqlite{suffix}").write_text("sidecar")
    orphan_wal = backups_dir / "before-service-update-orphan.sqlite-wal"
    orphan_wal.write_text("orphan")

    preserved = [
        backups_dir / "before-schema-3-keep.sqlite",
        backups_dir / "before-duplicate-reconciliation-keep.sqlite",
        backups_dir / "failed-service-start-keep.sqlite",
    ]
    for path in preserved:
        path.write_text("preserve")

    removed = service.prune_update_backups(p, keep=5)
    assert {path.name for path in removed} == {
        "before-service-update-0.sqlite",
        "before-service-update-1.sqlite",
    }
    for idx in (0, 1):
        assert not (backups_dir / f"before-service-update-{idx}.sqlite").exists()
        assert not (backups_dir / f"before-service-update-{idx}.sqlite-wal").exists()
        assert not (backups_dir / f"before-service-update-{idx}.sqlite-shm").exists()
    assert not orphan_wal.exists()
    for idx in range(2, 7):
        assert (backups_dir / f"before-service-update-{idx}.sqlite").is_file()
    assert (backups_dir / "before-service-update-6.sqlite-wal").is_file()
    assert (backups_dir / "before-service-update-6.sqlite-shm").is_file()
    for path in preserved:
        assert path.is_file()


def test_install_prunes_stale_releases_and_backups_only_after_healthy_start(tmp_path, monkeypatch, capsys):
    source = fake_project(tmp_path / "source")
    p = service.Locations(tmp_path / "user")
    loaded = {"value": True}

    releases_dir = p.base / "releases"
    releases_dir.mkdir(parents=True)
    for idx, name in enumerate(("old-1", "old-2", "prev-good")):
        d = releases_dir / name
        d.mkdir()
        os.utime(d, (1000 + idx * 10, 1000 + idx * 10))
    current_release = service.release_path(source, p)
    current_release.mkdir(parents=True)

    Store(p.data)
    backups_dir = p.data / "backups"
    backups_dir.mkdir(parents=True)
    for idx in range(7):
        snap = backups_dir / f"before-service-update-{idx}.sqlite"
        snap.write_text(f"snap {idx}")
        os.utime(snap, (1000 + idx * 10, 1000 + idx * 10))
    milestone = backups_dir / "before-schema-3-keep.sqlite"
    milestone.write_text("keep")

    p.config.parent.mkdir(parents=True)
    p.config.write_text("AXIOM_MODEL_API_KEY=private\n")
    p.agent.parent.mkdir(parents=True)
    p.agent.write_bytes(plistlib.dumps(service.launch_agent(p, releases_dir / "prev-good", 8000)))
    p.metadata.write_text(json.dumps({"port": 8000, "release": str(releases_dir / "prev-good")}))

    def execute(args, **kwargs):
        args = list(map(str, args))
        if "bootout" in args:
            loaded["value"] = False
        if "bootstrap" in args:
            loaded["value"] = True
        return SimpleNamespace(stdout="", stderr="", returncode=0)

    monkeypatch.setattr(service, "execute", execute)
    monkeypatch.setattr(service, "is_loaded", lambda *a: loaded["value"])
    monkeypatch.setattr(service, "prepare_release", lambda *a: None)
    monkeypatch.setattr(service, "stop_legacy", lambda *a: None)
    monkeypatch.setattr(service, "wait_port_free", lambda *a: None)

    # Failed health check must roll back without pruning old releases or pre-update backups.
    monkeypatch.setattr(
        service, "wait_healthy", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Startup failed"))
    )
    with pytest.raises(RuntimeError, match="Startup failed"):
        service.install(source, p)
    assert (releases_dir / "old-1").is_dir() and (releases_dir / "old-2").is_dir()
    assert (
        len(list(backups_dir.glob("before-service-update-*.sqlite"))) == 8
    )  # 7 seeded + 1 rollback snapshot
    assert milestone.is_file()

    # Successful install prunes stale releases (keeping active + 1 previous) and rotates update backups to 5.
    monkeypatch.setattr(service, "wait_healthy", lambda *a, **k: {"pid": 456})
    capsys.readouterr()
    service.install(source, p)
    stdout = capsys.readouterr().out
    output = json.loads(stdout[stdout.index("{") :])
    assert output["pruned"] == {"releases": 2, "update_backups": 4}
    assert {d.name for d in releases_dir.iterdir()} == {current_release.name, "prev-good"}
    assert len(list(backups_dir.glob("before-service-update-*.sqlite"))) == 5
    assert milestone.is_file()
    assert service.active_release_path(p) == current_release.resolve()


def test_active_release_path_refuses_mismatched_metadata_and_plist(tmp_path):
    p = service.Locations(tmp_path)
    (p.base / "releases" / "rel-a").mkdir(parents=True)
    (p.base / "releases" / "rel-b").mkdir(parents=True)
    p.agent.parent.mkdir(parents=True)
    p.metadata.write_text(json.dumps({"release": str(p.base / "releases" / "rel-a")}))
    p.agent.write_bytes(plistlib.dumps({"WorkingDirectory": str(p.base / "releases" / "rel-b")}))
    with pytest.raises(RuntimeError, match="different Axiom releases"):
        service.active_release_path(p)
