import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.core.store import ALL_TABLES, DATABASE_VERSION, LEGACY_TABLES, PROJECT_TABLES, Store
from backend.main import create_app
from backend.sources.citations import identifiers, parse_references
from backend.workspace.migration import backup_database, restore_database


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "workspace"))


def paper(client):
    result = client.post("/api/demo")
    assert result.status_code == 201, result.text
    return result.json()


def project(client, name="Quantum transport"):
    result = client.post("/api/projects", json={"name": name, "description": "A personal research project"})
    assert result.status_code == 201, result.text
    return result.json()


def add(client, p, d):
    result = client.put(f"/api/projects/{p['id']}/papers/{d['id']}")
    assert result.status_code == 200, result.text
    return result


def overview(client, p):
    return client.get(f"/api/projects/{p['id']}/overview").json()


def test_shared_paper_keeps_one_pdf_and_one_knowledge_graph(client):
    d = paper(client)
    a = project(client, "Quantum networks")
    b = project(client, "Bell tests")
    add(client, a, d)
    add(client, b, d)
    assert not add(client, a, d).json()["added"]
    assert len(client.get("/api/documents").json()) == 1
    assert set(client.get("/api/documents").json()[0]["project_ids"]) == {a["id"], b["id"]}
    assert len(list((client.app.state.store.root / "documents").glob("*.pdf"))) == 1
    assert len(client.get("/api/graph").json()["nodes"]) == 1
    assert overview(client, a)["nodes"][0]["document_id"] == d["id"]
    assert overview(client, b)["nodes"][0]["document_id"] == d["id"]


def test_project_rename_versions_and_validation(client):
    p = project(client)
    url = f"/api/projects/{p['id']}"
    assert (
        client.patch(
            url, json={"name": "New question", "description": "Updated", "expected_version": 1}
        ).status_code
        == 200
    )
    assert client.patch(url, json={"name": "Stale", "expected_version": 1}).status_code == 409
    assert client.post("/api/projects", json={"name": "   "}).status_code == 422
    assert client.get("/api/projects").json()[0]["version"] == 2


def test_project_membership_checks_real_records(client):
    d = paper(client)
    p = project(client)
    assert client.put(f"/api/projects/{p['id']}/papers/missing").status_code == 404
    assert client.put(f"/api/projects/missing/papers/{d['id']}").status_code == 404
    assert client.get("/api/projects/missing/overview").status_code == 404


def test_ideas_do_not_create_scientific_claims(client):
    d = paper(client)
    p = project(client)
    add(client, p, d)
    r = client.post(
        f"/api/projects/{p['id']}/ideas",
        json={
            "title": "Could this mechanism transfer?",
            "notes": "Needs investigation",
            "document_id": d["id"],
        },
    )
    assert r.status_code == 201
    assert r.json()["kind"] == "idea"
    assert len(client.get("/api/graph").json()["nodes"]) == 1
    assert len(overview(client, p)["nodes"]) == 2
    assert client.post(f"/api/projects/{p['id']}/ideas", json={"title": "  "}).status_code == 422


def test_idea_paper_link_must_be_project_member(client):
    d = paper(client)
    p = project(client)
    assert (
        client.post(
            f"/api/projects/{p['id']}/ideas", json={"title": "An idea", "document_id": d["id"]}
        ).status_code
        == 422
    )


def test_positions_persist_without_overwriting_card_edits(client):
    d = paper(client)
    p = project(client)
    add(client, p, d)
    n = overview(client, p)["nodes"][0]
    assert (
        client.put(f"/api/overview/nodes/{n['id']}/position", json={"x": 112.5, "y": -19}).status_code == 200
    )
    assert (
        client.patch(
            f"/api/overview/nodes/{n['id']}",
            json={
                "title": "Paper alias",
                "notes": "Why it matters",
                "document_id": d["id"],
                "expected_version": 1,
            },
        ).status_code
        == 200
    )
    reopened = TestClient(create_app(client.app.state.store.root))
    result = overview(reopened, p)["nodes"][0]
    assert result["x"] == 112.5 and result["y"] == -19 and result["title"] == "Paper alias"
    assert client.put(f"/api/overview/nodes/{n['id']}/position", json={"x": "NaN", "y": 0}).status_code == 422


def test_connections_are_personal_and_versioned_with_archive_restore(client):
    d = paper(client)
    p = project(client)
    add(client, p, d)
    a = overview(client, p)["nodes"][0]
    b = client.post(f"/api/projects/{p['id']}/ideas", json={"title": "A follow-up idea"}).json()
    body = {"source": a["id"], "target": b["id"], "label": "inspires", "notes": "A possible direction"}
    edge = client.post(f"/api/projects/{p['id']}/connections", json=body)
    assert edge.status_code == 201, edge.text
    e = edge.json()
    url = f"/api/overview/connections/{e['id']}"
    assert client.post(f"/api/projects/{p['id']}/connections", json=body).status_code == 409
    assert (
        client.patch(
            url, json={"expected_version": 1, "label": "inspires", "notes": "Revised", "archived": True}
        ).status_code
        == 200
    )
    assert overview(client, p)["edges"][0]["archived"] == 1
    assert client.patch(url, json={"expected_version": 1, "label": "stale"}).status_code == 409
    assert (
        client.patch(url, json={"expected_version": 2, "label": "inspires", "archived": False}).status_code
        == 200
    )
    assert client.get("/api/graph").json()["edges"] == []
    assert len(client.get(f"/api/history/{e['id']}").json()) == 3


def test_connection_endpoints_cannot_cross_projects_or_self_link(client):
    p = project(client, "A")
    q = project(client, "B")
    a = client.post(f"/api/projects/{p['id']}/ideas", json={"title": "A"}).json()
    b = client.post(f"/api/projects/{q['id']}/ideas", json={"title": "B"}).json()
    url = f"/api/projects/{p['id']}/connections"
    assert (
        client.post(url, json={"source": a["id"], "target": b["id"], "label": "related"}).status_code == 422
    )
    assert (
        client.post(url, json={"source": a["id"], "target": a["id"], "label": "related"}).status_code == 422
    )
    assert (
        client.post(url, json={"source": a["id"], "target": "missing", "label": "related"}).status_code == 404
    )


def test_removing_project_paper_keeps_pdf_claims_positions_and_connections(client):
    d = paper(client)
    p = project(client)
    add(client, p, d)
    a = overview(client, p)["nodes"][0]
    b = client.post(
        f"/api/projects/{p['id']}/ideas", json={"title": "Keep the idea", "document_id": d["id"]}
    ).json()
    client.post(
        f"/api/projects/{p['id']}/connections",
        json={"source": a["id"], "target": b["id"], "label": "relates"},
    )
    client.put(f"/api/overview/nodes/{a['id']}/position", json={"x": 333, "y": 444})
    assert client.delete(f"/api/projects/{p['id']}/papers/{d['id']}").status_code == 200
    assert (
        len(overview(client, p)["nodes"]) == 1 and overview(client, p)["nodes"][0]["document_id"] == d["id"]
    )
    assert client.get(f"/api/documents/{d['id']}/pdf").status_code == 200
    add(client, p, d)
    restored = overview(client, p)
    assert len(restored["nodes"]) == 2 and len(restored["edges"]) == 1
    assert next(n for n in restored["nodes"] if n["id"] == a["id"])["x"] == 333


def test_real_pdf_references_have_source_anchors_and_identifiers(client):
    d = paper(client)
    refs = client.get(f"/api/documents/{d['id']}/citations").json()
    assert len(refs) >= 25
    passages = {p["id"]: p for p in client.get(f"/api/documents/{d['id']}/passages").json()}
    for c in refs:
        assert c["anchors"] and c["pages"]
        for a in c["anchors"]:
            assert a["quote"] in passages[a["passage_id"]]["text"]
    assert any(c["arxiv"] == "1506.02712" for c in refs)
    before = {c["id"] for c in refs}
    reopened = TestClient(create_app(client.app.state.store.root))
    assert {c["id"] for c in reopened.get(f"/api/documents/{d['id']}/citations").json()} == before


def test_duplicate_reference_numbers_are_not_silently_merged():
    blocks = [
        {"id": "a", "page": 1, "raw_text": "[1] A. Author. First result. Journal (2020)."},
        {"id": "b", "page": 2, "raw_text": "[1] B. Author. Different supplementary result. Journal (2021)."},
    ]
    refs = parse_references(blocks)
    assert len(refs) == 2 and refs[0]["label"] == refs[1]["label"] == "1"
    assert refs[0]["anchors"][0]["passage_id"] != refs[1]["anchors"][0]["passage_id"]


def test_reference_identifier_links_are_grounded_in_text():
    doi, arxiv, url = identifiers("A. Author (2020). https://doi.org/10.1234/example.42.")
    assert doi == "10.1234/example.42" and url == "https://doi.org/10.1234/example.42"
    doi, arxiv, url = identifiers("A. Author, arXiv:quant-ph/1234567 (2001).")
    assert arxiv == "quant-ph/1234567" and url.endswith(arxiv)
    assert identifiers("A reference without identifiers (2020).") == (None, None, None)


def test_citation_user_link_keeps_original_reference_and_history(client):
    d = paper(client)
    c = client.get(f"/api/documents/{d['id']}/citations").json()[0]
    url = f"/api/citations/{c['id']}"
    assert client.patch(url, json={"linked_document_id": "missing", "expected_version": 1}).status_code == 404
    assert client.patch(url, json={"linked_document_id": d["id"], "expected_version": 1}).status_code == 200
    assert client.patch(url, json={"linked_document_id": None, "expected_version": 1}).status_code == 409
    edited = client.get(f"/api/documents/{d['id']}/citations").json()[0]
    assert edited["raw_text"] == c["raw_text"] and edited["anchors"] == c["anchors"]
    assert len(client.get(f"/api/history/{c['id']}").json()) == 1


def test_schema_upgrade_is_backed_up_and_preserves_scientific_records(tmp_path):
    root = tmp_path / "legacy"
    client = TestClient(create_app(root))
    d = paper(client)
    assert client.post(f"/api/documents/{d['id']}/extract", json={}).status_code == 200
    with sqlite3.connect(root / "knowledge.sqlite") as db:
        before = {
            t: db.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()  # noqa: S608
            for t in LEGACY_TABLES
        }
        for table in reversed(PROJECT_TABLES):
            db.execute(f"DROP TABLE {table}")
        db.execute("PRAGMA user_version=1")
    reopened = TestClient(create_app(root))
    assert reopened.get("/api/health").json()["database_schema_version"] == DATABASE_VERSION
    backups = list((root / "backups").glob(f"before-schema-{DATABASE_VERSION}-*.sqlite"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 1
    with sqlite3.connect(root / "knowledge.sqlite") as db:
        assert {
            t: db.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall()  # noqa: S608
            for t in LEGACY_TABLES
        } == before
    TestClient(create_app(root))
    assert len(list((root / "backups").glob(f"before-schema-{DATABASE_VERSION}-*.sqlite"))) == 1


def test_database_snapshot_can_restore_previous_schema(tmp_path):
    root = tmp_path / "data"
    Store(root)
    file = root / "knowledge.sqlite"
    snapshot = tmp_path / "rollback.sqlite"
    backup_database(file, snapshot)
    with sqlite3.connect(file) as db:
        db.execute("CREATE TABLE upgrade_probe (id TEXT)")
        db.execute(f"PRAGMA user_version={DATABASE_VERSION + 1}")
    restore_database(snapshot, file)
    with sqlite3.connect(file) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == DATABASE_VERSION
        assert not db.execute("SELECT name FROM sqlite_master WHERE name='upgrade_probe'").fetchone()


def test_project_and_citation_records_are_portable_in_export(client):
    d = paper(client)
    p = project(client)
    add(client, p, d)
    result = client.get("/api/export").json()
    assert result["schema_version"] == "4.0" and set(result["tables"]) == set(ALL_TABLES)
    assert result["tables"]["projects"][0]["id"] == p["id"]
    assert len(result["tables"]["citations"]) >= 25
