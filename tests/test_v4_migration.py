import hashlib
import importlib.util
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.core.models import (
    SCHEMA_VERSION,
    Anchor,
    EdgeInput,
    Evaluations,
    ExtractedEdge,
    Knowledge,
    PaperNotePayload,
    PaperReadingStatePayload,
    PremiseGroup,
    Relationship,
    map_evaluations_to_r1,
    map_r1_scientific_to_assessment,
)
from backend.core.store import (
    ALL_TABLES,
    DATABASE_VERSION,
    DDL,
    GRAPH_DDL,
    PROJECT_DDL,
    REQUIRED_INDEXES,
    V4_TABLES,
    Store,
    now,
    uid,
)
from backend.extraction.providers import strict_schema
from backend.main import create_app
from backend.workspace import backups
from backend.workspace.migration import inspect_workspace, migrate_workspace, readonly_database
from backend.workspace.visualization_files import visualization_html_relpath

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("axiom_backup_cli_v4", ROOT / "scripts/ops/backup_workspace.py")
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
ACCOUNT = "GoogleDrive-v4test@example.org"


def _make_pdf() -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "Schema v4 fixture paper for migration and backup verification.")
        page.insert_text((40, 90), "Lemma 1. Every bounded monotone sequence converges.")
        page.insert_text((40, 130), "Theorem 1. By Lemma 1, the iteration converges.")
        return pdf.tobytes()


def test_v3_to_v4_migration_creates_snapshot_and_preserves_data(tmp_path):
    root = tmp_path / "legacy-v3"
    (root / "documents").mkdir(parents=True)
    db_path = root / "knowledge.sqlite"
    doc_id = uid()
    ts = now()
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript(
            "BEGIN IMMEDIATE;\n" + DDL + PROJECT_DDL + GRAPH_DDL + "PRAGMA user_version=3;\nCOMMIT;"
        )
        db.execute(
            "INSERT INTO documents VALUES (?,?,?,?,?,?,?,?,?)",
            (doc_id, "0" * 64, "paper.pdf", "Legacy Paper", "Alice", 1, "{}", "[]", ts),
        )
        db.commit()

    store = Store(root)
    assert not (root / "visualizations").exists()
    backups_dir = root / "backups"
    snapshots = list(backups_dir.glob(f"before-schema-{DATABASE_VERSION}-*.sqlite"))
    assert len(snapshots) == 1
    assert snapshots[0].stat().st_mode & 0o777 == 0o600
    with readonly_database(snapshots[0]) as snap_db:
        assert snap_db.execute("PRAGMA user_version").fetchone()[0] == 3
        assert snap_db.execute("SELECT id FROM documents").fetchone()[0] == doc_id

    with store.connect() as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == DATABASE_VERSION == 4
        assert db.execute("SELECT title FROM documents WHERE id=?", (doc_id,)).fetchone()[0] == "Legacy Paper"
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert set(V4_TABLES) <= tables
        indexes = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert REQUIRED_INDEXES <= indexes

        # Verify CHECK constraints on node_visualizations.
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO node_visualizations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    "node-1",
                    doc_id,
                    "invalid_modality",
                    1,
                    "exact_paper",
                    "user",
                    None,
                    "Bad",
                    "{}",
                    None,
                    None,
                    "",
                    1,
                    "unreviewed",
                    0,
                    0,
                    1,
                    ts,
                    ts,
                ),
            )

        # Verify unique partial index on active paper_card per document.
        db.execute(
            "INSERT INTO paper_notes VALUES (?,?,?,?,?,?,?,?,?)",
            (uid(), doc_id, None, "paper_card", "{}", 0, 1, ts, ts),
        )
        with pytest.raises(sqlite3.IntegrityError):
            db.execute(
                "INSERT INTO paper_notes VALUES (?,?,?,?,?,?,?,?,?)",
                (uid(), doc_id, None, "paper_card", "{}", 0, 1, ts, ts),
            )

    # Unsupported future schema version must fail without modifying the DB.
    future_root = tmp_path / "future-v5"
    future_root.mkdir()
    with closing(sqlite3.connect(future_root / "knowledge.sqlite")) as db:
        db.execute("PRAGMA user_version=5")
        db.commit()
    with pytest.raises(RuntimeError, match="schema 5 is not supported"):
        Store(future_root)


def test_r1_mapping_anchor_metadata_and_strict_schema():
    legacy = Evaluations(scientific_validity="challenged")
    r1 = map_evaluations_to_r1(
        legacy, review_status="accepted", corrected=True, personal_understanding="understood"
    )
    assert r1.extraction_accuracy == "corrected"
    assert r1.scientific_assessment == "disputed"
    assert r1.personal_understanding == "understood"
    assert legacy == Evaluations(scientific_validity="challenged")

    assert map_evaluations_to_r1(Evaluations(), review_status="pending").extraction_accuracy == "proposed"
    assert map_evaluations_to_r1(Evaluations(), review_status="accepted").extraction_accuracy == "confirmed"
    assert map_evaluations_to_r1(Evaluations(), review_status="rejected").extraction_accuracy == "rejected"
    assert map_r1_scientific_to_assessment("unassessed") == "unknown"
    assert map_r1_scientific_to_assessment("supported") == "supported"
    assert map_r1_scientific_to_assessment("questionable") == "not_established"
    assert map_r1_scientific_to_assessment("disputed") == "challenged"

    anchor_legacy = Anchor(passage_id="p1", quote="verbatim text")
    assert anchor_legacy.role is None and anchor_legacy.precision is None
    anchor_rich = Anchor(passage_id="p1", quote="verbatim text", role="proof", precision="caption")
    assert anchor_rich.role == "proof" and anchor_rich.precision == "caption"
    with pytest.raises(ValidationError):
        Anchor(passage_id="p1", quote="verbatim text", precision="guessed")

    edge = ExtractedEdge(
        source_key="a",
        target_key="b",
        type=Relationship.requires,
        rationale="Co-premise used jointly",
        anchors=[anchor_rich],
        premise_group=PremiseGroup(group_id="g1", logic="joint_and", label="Joint lemma bound"),
    )
    assert edge.premise_group is not None and edge.premise_group.logic == "joint_and"

    schema = strict_schema()
    anchor_schema = schema["$defs"]["Anchor"]
    assert set(anchor_schema["required"]) == {"passage_id", "quote", "role", "precision"}
    assert anchor_schema["additionalProperties"] is False
    edge_schema = schema["$defs"]["ExtractedEdge"]
    assert "premise_group" in edge_schema["required"]


def test_premise_group_persistence_health_and_v4_export(tmp_path):
    root = tmp_path / "workspace"
    client = TestClient(create_app(root))
    doc = client.post("/api/documents", files={"file": ("v4.pdf", _make_pdf(), "application/pdf")}).json()

    n1 = client.post(
        "/api/nodes",
        json={
            "document_id": doc["id"],
            "knowledge": Knowledge(type="lemma", statement="Lemma A bounded.").model_dump(mode="json"),
        },
    ).json()
    n2 = client.post(
        "/api/nodes",
        json={
            "document_id": doc["id"],
            "knowledge": Knowledge(type="theorem", statement="Theorem B converges.").model_dump(mode="json"),
        },
    ).json()
    n3 = client.post(
        "/api/nodes",
        json={
            "document_id": doc["id"],
            "knowledge": Knowledge(type="claim", statement="Claim C follows too.").model_dump(mode="json"),
        },
    ).json()

    group = {"group_id": "route-1", "logic": "alternative_route", "label": "Direct route"}
    created = client.post(
        "/api/edges",
        json=EdgeInput(
            source=n2["id"],
            target=n1["id"],
            type=Relationship.requires,
            rationale="Uses Lemma A in direct route",
            premise_group=PremiseGroup(**group),
        ).model_dump(mode="json"),
    )
    assert created.status_code == 201, created.text
    edge_id = created.json()["id"]

    graph_edge = next(e for e in client.get("/api/graph").json()["edges"] if e["id"] == edge_id)
    assert graph_edge["premise_group"] == group

    # Retargeting an edge without passing premise_group clears stale group metadata.
    edited = client.patch(
        f"/api/edges/{edge_id}",
        json={
            "source": n3["id"],
            "target": n1["id"],
            "type": "requires",
            "rationale": "Retargeted without prior group",
            "expected_version": graph_edge["version"],
            "expected_graph_version": graph_edge["graph_version"],
        },
    )
    assert edited.status_code == 200, edited.text
    updated_edge = next(e for e in client.get("/api/graph").json()["edges"] if e["id"] == edge_id)
    assert updated_edge["premise_group"] is None

    health = client.get("/api/health").json()
    assert health["schema_version"] == SCHEMA_VERSION == "4.0"
    assert health["database_schema_version"] == DATABASE_VERSION == 4

    exported = client.get("/api/export").json()
    assert exported["schema_version"] == "4.0"
    assert exported["visualization_files_included"] is False
    assert set(exported["tables"]) == set(ALL_TABLES)


def _write_viz_html(root: Path, document_id: str | None, viz_id: str, html: bytes) -> tuple[str, str]:
    digest = hashlib.sha256(html).hexdigest()
    rel = visualization_html_relpath(document_id, viz_id, digest)
    dest = root / rel
    dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    dest.write_bytes(html)
    dest.chmod(0o600)
    return rel.as_posix(), digest


def test_v4_visualizations_backup_restore_migration_and_tamper_guards(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    app = create_app(root)
    client = TestClient(app)
    doc = client.post("/api/documents", files={"file": ("viz.pdf", _make_pdf(), "application/pdf")}).json()
    ts = now()

    json_viz_id = uid()
    paper_viz_id = uid()
    standalone_viz_id = uid()
    paper_html = b"<!doctype html><title>Paper Visual</title><p>Exact plot</p>"
    standalone_html = b"<!doctype html><title>Standalone Visual</title><p>Toy model</p>"
    paper_rel, paper_sha = _write_viz_html(root, doc["id"], paper_viz_id, paper_html)
    standalone_rel, standalone_sha = _write_viz_html(root, None, standalone_viz_id, standalone_html)

    # Unreferenced orphan file must be excluded from backups and migrations.
    orphan_rel, _ = _write_viz_html(root, doc["id"], uid(), b"<html>orphan preview</html>")

    reading_payload = PaperReadingStatePayload(
        selected_node_id="n-1",
        pdf_page=1,
        active_visualization_id=paper_viz_id,
        active_visualization_modality="quantitative_plot",
        active_question="Why does Lemma 1 apply?",
    )
    note_payload = PaperNotePayload(in_own_words="Bounded monotone convergence.", takeaway="Core step.")

    with app.state.store.connect() as db:
        db.execute(
            "INSERT INTO node_visualizations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                json_viz_id,
                "entity-1",
                doc["id"],
                "anatomy",
                0,
                "exact_paper",
                "tier0",
                None,
                "Equation Anatomy",
                json.dumps({"kind": "anatomy"}),
                None,
                None,
                "",
                1,
                "unreviewed",
                1,
                0,
                1,
                ts,
                ts,
            ),
        )
        db.execute(
            "INSERT INTO node_visualizations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                paper_viz_id,
                "entity-1",
                doc["id"],
                "toy_applet",
                2,
                "exact_paper",
                "mcp",
                "test-model",
                "Paper Plot",
                json.dumps({"kind": "applet"}),
                paper_sha,
                len(paper_html),
                "Generated via MCP",
                1,
                "verified",
                0,
                0,
                1,
                ts,
                ts,
            ),
        )
        db.execute(
            "INSERT INTO node_visualizations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                standalone_viz_id,
                "manual-node",
                None,
                "toy_applet",
                2,
                "illustrative_toy",
                "user",
                None,
                "Standalone Applet",
                json.dumps({"kind": "applet"}),
                standalone_sha,
                len(standalone_html),
                "",
                1,
                "unreviewed",
                0,
                1,
                1,
                ts,
                ts,
            ),
        )
        db.execute(
            "INSERT INTO paper_reading_state VALUES (?,?,?,?)",
            (doc["id"], reading_payload.model_dump_json(), 1, ts),
        )
        db.execute(
            "INSERT INTO paper_notes VALUES (?,?,?,?,?,?,?,?,?)",
            (uid(), doc["id"], None, "paper_card", note_payload.model_dump_json(), 0, 1, ts, ts),
        )

    folder = tmp_path / "cloud" / "My Drive" / "Axiom Backups"
    folder.parent.mkdir(parents=True)
    monkeypatch.setattr(
        backups,
        "drive_accounts",
        lambda: [{"id": ACCOUNT, "label": "v4test@example.org", "path": str(folder)}],
    )

    resp = client.post("/api/backups", json={"account_id": ACCOUNT})
    assert resp.status_code == 201, resp.text
    archive = Path(resp.json()["path"])
    manifest = backups.verify_archive(archive, root=root)
    assert paper_rel in manifest["files"]
    assert standalone_rel in manifest["files"]
    assert orphan_rel not in manifest["files"]
    assert manifest["counts"]["node_visualizations"] == 3
    assert manifest["counts"]["paper_reading_state"] == 1
    assert manifest["counts"]["paper_notes"] == 1

    restored = tmp_path / "restored"
    cli.extract_verified(archive, restored, root=root)
    assert (restored / paper_rel).read_bytes() == paper_html
    assert (restored / standalone_rel).read_bytes() == standalone_html
    assert not (restored / orphan_rel).exists()
    assert inspect_workspace(restored) == manifest["counts"]

    # Workspace migration carries only referenced artifacts and enforces private permissions.
    migrated = tmp_path / "migrated"
    migration_result = migrate_workspace(root, migrated)
    assert migration_result["action"] == "migrated"
    assert (migrated / paper_rel).read_bytes() == paper_html
    assert (migrated / standalone_rel).read_bytes() == standalone_html
    assert not (migrated / orphan_rel).exists()
    assert (migrated / paper_rel).stat().st_mode & 0o777 == 0o600
    assert (migrated / paper_rel).parent.stat().st_mode & 0o777 == 0o700

    # Tampered HTML bytes must be rejected by inspect_workspace, backups, and migration.
    (root / paper_rel).write_bytes(b"tampered")
    with pytest.raises(RuntimeError, match="size mismatch|checksum failed"):
        inspect_workspace(root)
    assert client.post("/api/backups", json={"account_id": ACCOUNT}).status_code == 422
    with pytest.raises(RuntimeError, match="size mismatch|checksum failed"):
        migrate_workspace(root, tmp_path / "migrated-bad")

    # Symlinks inside visualizations/ must be rejected by Store and inspect_workspace.
    symlink_root = tmp_path / "symlink-ws"
    Store(symlink_root)
    target_outside = tmp_path / "outside.html"
    target_outside.write_text("x")
    (symlink_root / "visualizations").symlink_to(target_outside)
    with pytest.raises(RuntimeError, match="symlink"):
        Store(symlink_root)
    with pytest.raises(RuntimeError, match="symlink"):
        inspect_workspace(symlink_root)
