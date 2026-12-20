import importlib.util
import sqlite3
from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.core.models import Knowledge
from backend.core.store import ALL_TABLES, DATABASE_VERSION, GRAPH_TABLES
from backend.main import create_app
from backend.workspace.backups import build_archive


@pytest.fixture
def workspace(tmp_path):
    app = create_app(tmp_path / "data")
    client = TestClient(app)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 40), "A graph editing engineering fixture")
        page.insert_text((40, 90), "Lemma 1. Each element in the sequence is bounded above by one.")
        page.insert_text((40, 140), "Theorem 2. The sequence remains bounded at each finite time.")
        page.insert_text((40, 190), "Proof. By Lemma 1, the desired upper bound follows. QED.")
        data = pdf.tobytes()
    doc = client.post("/api/documents", files={"file": ("fixture.pdf", data, "application/pdf")}).json()
    response = client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"})
    assert response.status_code == 200, response.text
    return app, client, doc


def graph(client):
    return client.get("/api/graph").json()


def node(client, identity):
    return next(n for n in graph(client)["nodes"] if n["id"] == identity)


def edge(client, identity):
    return next(e for e in graph(client)["edges"] if e["id"] == identity)


def knowledge(item):
    return {k: item[k] for k in Knowledge.model_fields}


def tokens(item):
    return {"expected_version": item["version"], "expected_graph_version": item.get("graph_version", 0)}


def mutation(client, kind, item):
    return client.request("DELETE", f"/api/graph/{kind}s/{item['id']}", json=tokens(item))


def deleted(client, identity):
    return next(x for x in client.get("/api/graph/deleted").json() if x["id"] == identity)


def restore(client, item):
    return client.post(f"/api/graph/deleted/{item['kind']}/{item['id']}/restore", json=tokens(item))


def manual(client, doc_id, kind="claim", name=""):
    response = client.post(
        "/api/nodes",
        json={
            "document_id": doc_id,
            "knowledge": {
                "type": kind,
                "statement": "A human-created engineering assertion with explicit scope.",
            },
            "presentation": {"name": name},
        },
    )
    assert response.status_code == 201, response.text
    return node(client, response.json()["id"])


def accept(client, item):
    return client.post(
        f"/api/proposals/{item['id']}/review", json={"action": "accept", "expected_version": item["version"]}
    )


def test_names_summaries_and_collapse_survive_reload_without_mutating_science(workspace):
    app, client, _ = workspace
    original = next(n for n in graph(client)["nodes"] if n["type"] == "theorem")
    before = knowledge(original)
    response = client.patch(
        f"/api/graph/nodes/{original['id']}/presentation",
        json={
            "name": "Uniform bound",
            "summary": "A bound under the stated assumptions.",
            "collapsed": True,
            "expected_graph_version": 0,
        },
    )
    assert response.status_code == 200, response.text
    current = node(client, original["id"])
    assert current["name"] == "Uniform bound" and current["collapsed"] and current["graph_version"] == 1
    assert knowledge(current) == before and current["version"] == original["version"]
    reopened = TestClient(create_app(app.state.store.root))
    assert node(reopened, original["id"])["summary"] == "A bound under the stated assumptions."
    assert reopened.get("/api/export").json()["tables"]["graph_customizations"]


def test_node_edit_and_presentation_save_are_atomic_and_source_is_immutable(workspace):
    _, client, _ = workspace
    original = next(n for n in graph(client)["nodes"] if n["type"] == "theorem")
    payload = knowledge(original)
    payload["statement"] = "A clarified statement under bounded-input conditions."
    request = {
        "expected_version": original["version"],
        "knowledge": payload,
        "presentation": {
            "name": "Clarified bound",
            "summary": "A scoped conclusion.",
            "expected_graph_version": 0,
        },
    }
    assert client.patch(f"/api/nodes/{original['id']}", json=request).status_code == 200
    current = node(client, original["id"])
    assert (
        current["name"] == "Clarified bound"
        and current["statement"] == payload["statement"]
        and current["candidate"]
    )
    assert (
        current["original_statement"] == original["original_statement"]
        and current["anchors"] == original["anchors"]
    )
    bad = {
        **request,
        "expected_version": current["version"],
        "knowledge": {**payload, "statement": "This must roll back."},
    }
    assert client.patch(f"/api/nodes/{original['id']}", json=bad).status_code == 409
    assert node(client, original["id"])["statement"] == payload["statement"]


def test_bulk_collapse_rolls_back_all_changes_on_stale_version(workspace):
    _, client, _ = workspace
    items = [n for n in graph(client)["nodes"] if n["type"] != "source"]
    client.patch(f"/api/graph/nodes/{items[-1]['id']}/presentation", json={"name": "Changed elsewhere"})
    response = client.patch(
        "/api/graph/presentation",
        json={"collapsed": True, "nodes": [{"id": n["id"], "expected_graph_version": 0} for n in items]},
    )
    assert response.status_code == 409
    assert not any(n["collapsed"] for n in graph(client)["nodes"])


def test_pending_node_deletion_hides_incident_links_and_restores_without_new_proposals(workspace):
    app, client, doc = workspace
    original = next(n for n in graph(client)["nodes"] if n["type"] == "proof")
    before = graph(client)
    incident = {e["id"] for e in before["edges"] if original["id"] in (e["source"], e["target"])}
    with app.state.store.connect() as db:
        count = db.execute("SELECT count(*) FROM proposals").fetchone()[0]
    assert mutation(client, "node", original).status_code == 200
    assert original["id"] not in {n["id"] for n in graph(client)["nodes"]}
    assert not incident & {e["id"] for e in graph(client)["edges"]}
    assert client.get(f"/api/documents/{doc['id']}/pdf").status_code == 200
    assert accept(client, original).status_code == 409
    assert (
        client.patch(
            f"/api/nodes/{original['id']}",
            json={"expected_version": original["version"], "knowledge": knowledge(original)},
        ).status_code
        == 409
    )
    assert restore(client, deleted(client, original["id"])).status_code == 200
    assert incident <= {e["id"] for e in graph(client)["edges"]}
    assert knowledge(node(client, original["id"])) == knowledge(original)
    with app.state.store.connect() as db:
        assert db.execute("SELECT count(*) FROM proposals").fetchone()[0] == count


def test_explicit_link_deletion_stays_deleted_when_node_is_restored(workspace):
    _, client, _ = workspace
    link = next(e for e in graph(client)["edges"] if e["type"] == "requires")
    endpoint = node(client, link["source"])
    assert mutation(client, "edge", link).status_code == 200
    assert mutation(client, "node", endpoint).status_code == 200
    link_deleted = deleted(client, link["id"])
    assert link_deleted["blocked_by"] == [endpoint["id"]]
    assert restore(client, link_deleted).status_code == 409
    assert restore(client, deleted(client, endpoint["id"])).status_code == 200
    assert link["id"] not in {e["id"] for e in graph(client)["edges"]}
    assert restore(client, deleted(client, link["id"])).status_code == 200
    assert edge(client, link["id"])["rationale"] == link["rationale"]


def test_delete_stale_tokens_and_source_records_are_protected(workspace):
    _, client, doc = workspace
    source = node(client, doc["id"])
    assert mutation(client, "node", source).status_code == 422
    item = next(n for n in graph(client)["nodes"] if n["type"] == "proof")
    client.patch(f"/api/graph/nodes/{item['id']}/presentation", json={"collapsed": True})
    assert mutation(client, "node", item).status_code == 409
    assert node(client, item["id"])["collapsed"]


def test_manual_pending_link_does_not_accept_its_endpoints(workspace):
    _, client, _ = workspace
    a, b = [n for n in graph(client)["nodes"] if n["type"] in ("lemma", "theorem")]
    response = client.post(
        "/api/edges",
        json={
            "source": a["id"],
            "target": b["id"],
            "type": "supports",
            "rationale": "A proposed human interpretation of this connection.",
        },
    )
    assert response.status_code == 201 and response.json()["candidate"]
    link = edge(client, response.json()["id"])
    assert link["human_authored"] and not link["anchors"]
    assert node(client, a["id"])["candidate"] and node(client, b["id"])["candidate"]
    assert accept(client, link).status_code == 422
    assert accept(client, a).status_code == 200 and accept(client, b).status_code == 200
    assert accept(client, link).status_code == 200
    assert not edge(client, link["id"])["candidate"]


def test_pending_link_retargeting_clears_current_evidence_but_preserves_history(workspace):
    _, client, _ = workspace
    link = next(e for e in graph(client)["edges"] if e["type"] == "requires")
    assert link["anchors"]
    response = client.patch(
        f"/api/edges/{link['id']}",
        json={
            **tokens(link),
            "source": link["target"],
            "target": link["source"],
            "type": "supports",
            "rationale": "A corrected human interpretation with the opposite direction.",
        },
    )
    assert response.status_code == 200, response.text
    current = edge(client, link["id"])
    assert (
        current["candidate"]
        and current["version"] == link["version"] + 1
        and not current["anchors"]
        and current["human_authored"]
    )
    history = client.get(f"/api/history/{link['id']}").json()
    assert history[-1]["before"]["anchors"] == link["anchors"]
    assert (
        client.patch(
            f"/api/edges/{link['id']}",
            json={
                **tokens(link),
                "source": link["source"],
                "target": link["target"],
                "type": "requires",
                "rationale": "Stale changes must not replace the corrected edge.",
            },
        ).status_code
        == 409
    )


def test_reviewed_link_can_be_modified_deleted_and_restored(workspace):
    _, client, doc = workspace
    a, b, c = [manual(client, doc["id"], name=n) for n in ["Input", "Conclusion", "Alternative"]]
    result = client.post(
        "/api/edges",
        json={
            "source": a["id"],
            "target": b["id"],
            "type": "requires",
            "rationale": "The input is explicitly required by this interpretation.",
        },
    ).json()
    link = edge(client, result["id"])
    assert not link["candidate"]
    response = client.patch(
        f"/api/edges/{link['id']}",
        json={
            **tokens(link),
            "source": c["id"],
            "target": b["id"],
            "type": "supports",
            "rationale": "A revised support relationship from the alternative input.",
        },
    )
    assert response.status_code == 200, response.text
    current = edge(client, link["id"])
    assert current["source"] == c["id"] and current["type"] == "supports" and current["version"] == 2
    assert mutation(client, "edge", current).status_code == 200
    assert restore(client, deleted(client, link["id"])).status_code == 200
    assert edge(client, link["id"])["source"] == c["id"]


def test_paper_scope_invalid_roles_self_links_and_duplicates_are_rejected(workspace):
    _, client, doc = workspace
    a, b = [manual(client, doc["id"]) for _ in range(2)]
    other = manual(client, None)
    body = {
        "source": a["id"],
        "target": b["id"],
        "type": "supports",
        "rationale": "A documented connection between two assertions.",
    }
    assert client.post("/api/edges", json={**body, "target": other["id"]}).status_code == 422
    assert client.post("/api/edges", json={**body, "target": a["id"]}).status_code == 422
    assert client.post("/api/edges", json={**body, "type": "proved_by"}).status_code == 422
    first = client.post("/api/edges", json=body).json()
    assert client.post("/api/edges", json=body).status_code == 409
    assert mutation(client, "edge", edge(client, first["id"])).status_code == 200
    assert "Deleted items" in client.post("/api/edges", json=body).text


def test_reviewed_links_cannot_be_retargeted_to_pending_nodes(workspace):
    _, client, doc = workspace
    a, b = [manual(client, doc["id"]) for _ in range(2)]
    pending = next(n for n in graph(client)["nodes"] if n["candidate"])
    identity = client.post(
        "/api/edges",
        json={
            "source": a["id"],
            "target": b["id"],
            "type": "supports",
            "rationale": "A human interpretation.",
        },
    ).json()["id"]
    link = edge(client, identity)
    assert (
        client.patch(
            f"/api/edges/{identity}",
            json={
                **tokens(link),
                "source": pending["id"],
                "target": b["id"],
                "type": "supports",
                "rationale": "This must remain a pending proposal.",
            },
        ).status_code
        == 422
    )


def test_schema_two_upgrade_preserves_every_old_row_and_creates_one_backup(workspace):
    app, client, _ = workspace
    root = app.state.store.root
    with sqlite3.connect(root / "knowledge.sqlite") as db:
        old = {
            t: db.execute(f'SELECT * FROM "{t}" ORDER BY rowid').fetchall()  # noqa: S608
            for t in ALL_TABLES
            if t not in GRAPH_TABLES
        }
        db.execute("DROP TABLE graph_customizations")
        db.execute("PRAGMA user_version=2")
    reopened = TestClient(create_app(root))
    assert reopened.get("/api/health").json()["database_schema_version"] == DATABASE_VERSION
    with sqlite3.connect(root / "knowledge.sqlite") as db:
        assert {
            t: db.execute(f'SELECT * FROM "{t}" ORDER BY rowid').fetchall()  # noqa: S608
            for t in old
        } == old
        assert db.execute("SELECT count(*) FROM graph_customizations").fetchone()[0] == 0
    assert len(list((root / "backups").glob(f"before-schema-{DATABASE_VERSION}-*.sqlite"))) == 1
    TestClient(create_app(root))
    assert len(list((root / "backups").glob(f"before-schema-{DATABASE_VERSION}-*.sqlite"))) == 1


def test_backup_restore_retains_names_collapse_and_deleted_items(workspace, tmp_path):
    app, client, _ = workspace
    a, b = [n for n in graph(client)["nodes"] if n["type"] != "source"][:2]
    client.patch(
        f"/api/graph/nodes/{a['id']}/presentation", json={"name": "Preserved alias", "collapsed": True}
    )
    mutation(client, "node", b)
    archive = tmp_path / "backup.zip"
    manifest = build_archive(app.state.store.root, archive)
    assert manifest["database_schema"] == DATABASE_VERSION and manifest["counts"]["graph_customizations"] == 2
    script = Path(__file__).resolve().parents[1] / "scripts/ops/backup_workspace.py"
    spec = importlib.util.spec_from_file_location("restore_graph_fixture", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.extract_verified(archive, tmp_path / "restored")
    restored = TestClient(create_app(tmp_path / "restored"))
    assert node(restored, a["id"])["name"] == "Preserved alias" and node(restored, a["id"])["collapsed"]
    assert deleted(restored, b["id"])["id"] == b["id"]


def test_pending_node_role_change_checks_active_extracted_links(workspace):
    _, client, _ = workspace
    proof = next(n for n in graph(client)["nodes"] if n["type"] == "proof")
    payload = {**knowledge(proof), "type": "claim"}
    assert (
        client.patch(
            f"/api/nodes/{proof['id']}", json={"expected_version": proof["version"], "knowledge": payload}
        ).status_code
        == 422
    )


def test_deleted_list_is_scoped_and_empty_when_all_restored(workspace):
    _, client, doc = workspace
    item = manual(client, doc["id"], name="A named node")
    assert mutation(client, "node", item).status_code == 200
    assert client.get("/api/graph/deleted", params={"document_id": "other-paper"}).json() == []
    current = deleted(client, item["id"])
    assert current["name"] == "A named node"
    assert restore(client, current).status_code == 200
    assert client.get("/api/graph/deleted").json() == []


def test_link_version_remains_monotonic_after_pending_edit_and_review(workspace):
    _, client, _ = workspace
    link = next(e for e in graph(client)["edges"] if e["type"] == "requires")
    body = {
        **tokens(link),
        "source": link["source"],
        "target": link["target"],
        "type": link["type"],
        "rationale": "A clarified rationale for the same required input.",
    }
    assert client.patch(f"/api/edges/{link['id']}", json=body).status_code == 200
    edited = edge(client, link["id"])
    for identity in (edited["source"], edited["target"]):
        item = node(client, identity)
        if item["candidate"]:
            assert accept(client, item).status_code == 200
    assert accept(client, edited).status_code == 200
    reviewed = edge(client, link["id"])
    assert reviewed["version"] > edited["version"] and not reviewed["candidate"]
    assert (
        client.patch(
            f"/api/edges/{link['id']}",
            json={
                **tokens(reviewed),
                "source": reviewed["source"],
                "target": reviewed["target"],
                "type": reviewed["type"],
                "rationale": "A further reviewed clarification of the same link.",
            },
        ).status_code
        == 200
    )
    assert edge(client, link["id"])["version"] > reviewed["version"]


def test_restore_revalidates_link_roles_after_other_node_changes_type(workspace):
    _, client, _ = workspace
    link = next(e for e in graph(client)["edges"] if e["type"] == "proved_by")
    proof = node(client, link["target"])
    assert mutation(client, "edge", link).status_code == 200
    assert (
        client.patch(
            f"/api/nodes/{proof['id']}",
            json={"expected_version": proof["version"], "knowledge": {**knowledge(proof), "type": "claim"}},
        ).status_code
        == 200
    )
    assert restore(client, deleted(client, link["id"])).status_code == 422
    assert link["id"] not in {e["id"] for e in graph(client)["edges"]}


def test_presentation_survives_acceptance_and_reviewed_node_deletion(workspace):
    _, client, _ = workspace
    item = next(n for n in graph(client)["nodes"] if n["type"] == "theorem")
    assert (
        client.patch(
            f"/api/graph/nodes/{item['id']}/presentation",
            json={"name": "Reviewed bound", "summary": "A user-maintained card summary.", "collapsed": True},
        ).status_code
        == 200
    )
    assert accept(client, item).status_code == 200
    reviewed = node(client, item["id"])
    assert not reviewed["candidate"] and reviewed["name"] == "Reviewed bound" and reviewed["collapsed"]
    assert mutation(client, "node", reviewed).status_code == 200
    assert restore(client, deleted(client, item["id"])).status_code == 200
    restored = node(client, item["id"])
    assert not restored["candidate"] and restored["name"] == "Reviewed bound" and restored["collapsed"]
    assert (
        restored["original_statement"] == item["original_statement"]
        and restored["anchors"] == item["anchors"]
    )
