import importlib.util
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.workspace import backups

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "axiom_backup_cli_w03", ROOT / "scripts/ops/backup_workspace.py"
)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
ACCOUNT = "GoogleDrive-w03test@example.org"


def _make_pdf() -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 50), "W-03 reading UX fixture paper.")
        page.insert_text((40, 90), "Lemma 1. Every bounded monotone sequence converges.")
        page.insert_text((40, 130), "Theorem 1. By Lemma 1, the iteration converges.")
        page.insert_text((40, 170), "Proof. Apply Lemma 1 directly. QED.")
        return pdf.tobytes()


def test_m1_reading_state_persists_across_restart_conflicts_and_backups(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    client = TestClient(create_app(root))
    doc = client.post("/api/documents", files={"file": ("m1.pdf", _make_pdf(), "application/pdf")}).json()

    assert client.get("/api/documents/missing-doc/reading-state").status_code == 404
    initial = client.get(f"/api/documents/{doc['id']}/reading-state").json()
    assert initial["has_saved_state"] is False
    assert initial["version"] == 0

    payload = {
        "state": {
            "selected_node_id": "thm-1",
            "route_id": "split",
            "dependency_direction": "upstream",
            "dependency_path": ["thm-1", "lem-1"],
            "layout_mode": "prerequisites",
            "pdf_page": 1,
            "active_visualization_id": "viz-1",
            "active_visualization_modality": "quantitative_plot",
            "active_question": "Where does monotonicity enter?",
        },
        "expected_version": 0,
    }
    saved = client.put(f"/api/documents/{doc['id']}/reading-state", json=payload)
    assert saved.status_code == 200, saved.text
    assert saved.json()["has_saved_state"] is True
    assert saved.json()["version"] == 1

    # Optimistic concurrency conflict on stale expected_version.
    conflict = client.put(f"/api/documents/{doc['id']}/reading-state", json=payload)
    assert conflict.status_code == 409

    # Survives app restart.
    reopened = TestClient(create_app(root))
    loaded = reopened.get(f"/api/documents/{doc['id']}/reading-state").json()
    assert loaded["state"]["selected_node_id"] == "thm-1"
    assert loaded["state"]["route_id"] == "split"
    assert loaded["state"]["active_question"] == "Where does monotonicity enter?"
    assert loaded["state"]["active_visualization_id"] == "viz-1"

    # Survives encrypted AXENC1 backup & restore.
    folder = tmp_path / "cloud" / "My Drive" / "Axiom Backups"
    folder.parent.mkdir(parents=True)
    monkeypatch.setattr(
        backups,
        "drive_accounts",
        lambda: [{"id": ACCOUNT, "label": "w03test@example.org", "path": str(folder)}],
    )
    backup_resp = reopened.post("/api/backups", json={"account_id": ACCOUNT})
    assert backup_resp.status_code == 201, backup_resp.text
    restored = tmp_path / "restored"
    cli.extract_verified(Path(backup_resp.json()["path"]), restored, root=root)
    restored_client = TestClient(create_app(restored))
    after_restore = restored_client.get(f"/api/documents/{doc['id']}/reading-state").json()
    assert after_restore["state"] == loaded["state"]


def test_m2_memory_cards_node_takeaways_survive_reextraction_and_backups(tmp_path, monkeypatch):
    root = tmp_path / "workspace"
    client = TestClient(create_app(root))
    doc = client.post("/api/documents", files={"file": ("m2.pdf", _make_pdf(), "application/pdf")}).json()
    assert client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"}).status_code == 200
    nodes = [n for n in client.get("/api/graph").json()["nodes"] if n["type"] != "source"]
    target_node = nodes[0]

    # Save 6-prompt memory card + takeaway.
    card_resp = client.put(
        f"/api/documents/{doc['id']}/notes/paper-card",
        json={
            "payload": {
                "takeaway": "Monotonicity + boundedness yield convergence.",
                "in_own_words": "A classic completeness argument.",
                "clever_step": "Bound before passing to limit.",
                "must_be_true": "Order completeness.",
                "remains_unconvincing": "No quantitative rate given.",
                "why_read": "Needed for iterative proof.",
                "how_to_use": "Reuse in Lemma 3.",
            }
        },
    )
    assert card_resp.status_code == 200, card_resp.text
    assert card_resp.json()["version"] == 1

    # Save per-node takeaway on a pending proposal node.
    node_note = client.put(
        f"/api/documents/{doc['id']}/notes/nodes/{target_node['id']}",
        json={"payload": {"takeaway": "Check compactness hypothesis."}},
    )
    assert node_note.status_code == 200, node_note.text

    # Save selection note with quote and page, then verify archive works cleanly.
    sel = client.post(
        f"/api/documents/{doc['id']}/notes/selections",
        json={
            "entity_id": target_node["id"],
            "payload": {"takeaway": "Key premise", "quote": "bounded monotone sequence", "page": 1},
        },
    )
    assert sel.status_code == 201, sel.text
    sel_id = sel.json()["id"]

    # Re-running offline extraction must NEVER overwrite or remove personal notes.
    assert client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"}).status_code == 200
    notes = client.get(f"/api/documents/{doc['id']}/notes").json()
    assert notes["paper_card"]["payload"]["takeaway"] == "Monotonicity + boundedness yield convergence."
    assert notes["paper_card"]["payload"]["remains_unconvincing"] == "No quantitative rate given."
    assert (
        notes["node_takeaways"][target_node["id"]]["payload"]["takeaway"] == "Check compactness hypothesis."
    )
    assert len(notes["selection_notes"]) == 1

    # Archive selection note.
    assert client.delete(f"/api/documents/{doc['id']}/notes/{sel_id}").status_code == 200
    assert client.delete(f"/api/documents/{doc['id']}/notes/{sel_id}").status_code == 404
    assert client.get(f"/api/documents/{doc['id']}/notes").json()["selection_notes"] == []

    # Backup & restore preserves paper_card and node_takeaways.
    folder = tmp_path / "cloud" / "My Drive" / "Axiom Backups"
    folder.parent.mkdir(parents=True)
    monkeypatch.setattr(
        backups,
        "drive_accounts",
        lambda: [{"id": ACCOUNT, "label": "w03test@example.org", "path": str(folder)}],
    )
    backup_resp = client.post("/api/backups", json={"account_id": ACCOUNT})
    assert backup_resp.status_code == 201, backup_resp.text
    restored = tmp_path / "restored"
    cli.extract_verified(Path(backup_resp.json()["path"]), restored, root=root)
    restored_notes = TestClient(create_app(restored)).get(f"/api/documents/{doc['id']}/notes").json()
    assert restored_notes["paper_card"]["payload"]["clever_step"] == "Bound before passing to limit."
    assert (
        restored_notes["node_takeaways"][target_node["id"]]["payload"]["takeaway"]
        == "Check compactness hypothesis."
    )


def test_r1_three_axis_review_is_independent_and_preserves_node_version(tmp_path):
    root = tmp_path / "workspace"
    client = TestClient(create_app(root))
    doc = client.post("/api/documents", files={"file": ("r1.pdf", _make_pdf(), "application/pdf")}).json()
    assert client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"}).status_code == 200
    graph_nodes = client.get("/api/graph").json()["nodes"]
    source_node = next(n for n in graph_nodes if n["type"] == "source")
    pending_node = next(n for n in graph_nodes if n["type"] != "source")

    # Source nodes do not carry R1 reading review axes.
    assert (
        client.patch(
            f"/api/nodes/{source_node['id']}/reading-review",
            json={"personal_understanding": "understood"},
        ).status_code
        == 422
    )

    # Confirm extraction without touching scientific_assessment or personal_understanding.
    r1 = client.patch(
        f"/api/nodes/{pending_node['id']}/reading-review",
        json={"extraction_accuracy": "confirmed"},
    )
    assert r1.status_code == 200, r1.text
    assert r1.json()["reading_review"] == {
        "extraction_accuracy": "confirmed",
        "scientific_assessment": "unassessed",
        "personal_understanding": "unfamiliar",
    }

    # Dispute scientific interpretation independently.
    r2 = client.patch(
        f"/api/nodes/{pending_node['id']}/reading-review",
        json={"scientific_assessment": "disputed"},
    )
    assert r2.status_code == 200
    assert r2.json()["reading_review"] == {
        "extraction_accuracy": "confirmed",
        "scientific_assessment": "disputed",
        "personal_understanding": "unfamiliar",
    }

    # Mark understood independently.
    r3 = client.patch(
        f"/api/nodes/{pending_node['id']}/reading-review",
        json={"personal_understanding": "understood"},
    )
    assert r3.status_code == 200
    assert r3.json()["reading_review"] == {
        "extraction_accuracy": "confirmed",
        "scientific_assessment": "disputed",
        "personal_understanding": "understood",
    }

    # Underlying node version and legacy evaluations MUST remain untouched (never marks visuals stale).
    updated = next(n for n in client.get("/api/graph").json()["nodes"] if n["id"] == pending_node["id"])
    assert updated["version"] == pending_node["version"]
    assert updated["evaluations"] == pending_node["evaluations"]
    assert updated["reading_review"] == r3.json()["reading_review"]

    # Also verify accepted nodes stay at their exact node.version across R1 changes.
    accepted_resp = client.post(
        f"/api/proposals/{pending_node['id']}/review",
        json={"action": "accept", "expected_version": pending_node["version"]},
    )
    assert accepted_resp.status_code == 200
    accepted = next(n for n in client.get("/api/graph").json()["nodes"] if n["id"] == pending_node["id"])
    r4 = client.patch(
        f"/api/nodes/{accepted['id']}/reading-review",
        json={"personal_understanding": "revisit"},
    )
    assert r4.status_code == 200
    accepted_after = next(n for n in client.get("/api/graph").json()["nodes"] if n["id"] == accepted["id"])
    assert accepted_after["version"] == accepted["version"]
    assert accepted_after["reading_review"]["personal_understanding"] == "revisit"
    assert accepted_after["reading_review"]["scientific_assessment"] == "disputed"
