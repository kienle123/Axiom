import hashlib
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.core.store import ALL_TABLES
from backend.main import create_app

PDF = Path(__file__).resolve().parents[1] / "examples/hensen-2015.pdf"
PARENT = "PAPER001"
ATTACH = "PDF00001"
COLLECTION = "COLL0001"


def item(key=PARENT, **fields):
    return {
        "key": key,
        "version": 3,
        "data": {
            "key": key,
            "itemType": "journalArticle",
            "title": "A Zotero research title",
            "creators": [{"creatorType": "author", "firstName": "Ada", "lastName": "Lovelace"}],
            "date": "2015",
            "DOI": "10.1234/example",
            "collections": [COLLECTION],
            "tags": [{"tag": "quantum"}],
            **fields,
        },
    }


@pytest.fixture
def setup(tmp_path):
    pdf = tmp_path / "PDF with spaces.pdf"
    pdf.write_bytes(PDF.read_bytes())
    state = {
        "items": {
            PARENT: item(),
            ATTACH: item(
                ATTACH,
                itemType="attachment",
                parentItem=PARENT,
                contentType="application/pdf",
                linkMode="imported_file",
                filename=pdf.name,
            ),
        },
        "status": 200,
        "file": pdf.as_uri(),
        "server_id": "test-zotero",
        "requests": [],
    }

    def handle(request):
        state["requests"].append(request)
        assert request.method == "GET"
        assert request.url.host == "127.0.0.1" and request.url.port == 23119
        assert "origin" not in request.headers
        assert request.headers["zotero-api-version"] == "3"
        headers = {"Zotero-Server-ID": state["server_id"], "Zotero-Version": "10.0"}
        path = request.url.path
        if state["status"] != 200:
            return httpx.Response(state["status"], text="Local API is not enabled")
        if path == "/api/":
            return httpx.Response(200, json={"ok": True}, headers=headers)
        if path.endswith("/groups"):
            return httpx.Response(200, json=[{"id": 42, "data": {"name": "Quantum lab"}}], headers=headers)
        if path.endswith("/collections"):
            return httpx.Response(
                200,
                json=[{"key": COLLECTION, "data": {"name": "Quantum research", "parentCollection": False}}],
                headers=headers,
            )
        if path.endswith("/items/top"):
            rows = list(state.get("listing", [state["items"][PARENT]]))
            if request.url.params.get("q"):
                rows = [r for r in rows if request.url.params["q"].lower() in r["data"]["title"].lower()]
            start = int(request.url.params.get("start", 0))
            limit = int(request.url.params.get("limit", 40))
            return httpx.Response(200, json=rows[start : start + limit], headers=headers)
        if path.endswith("/children"):
            return httpx.Response(
                200,
                json=[v for v in state["items"].values() if v["data"].get("parentItem") == PARENT],
                headers=headers,
            )
        if path.endswith("/file"):
            return httpx.Response(302, headers={**headers, "Location": state["file"]})
        key = path.rsplit("/", 1)[-1]
        if key in state["items"]:
            return httpx.Response(200, json=state["items"][key], headers=headers)
        return httpx.Response(404)

    app = create_app(tmp_path / "axiom")
    app.state.zotero_transport = httpx.MockTransport(handle)
    return TestClient(app), app.state.store, state, pdf


def import_pdf(client, **fields):
    return client.post(
        "/api/zotero/import",
        json={"library": "users/0", "item_key": PARENT, "attachment_key": ATTACH, **fields},
    )


def test_connection_setup_and_libraries(setup):
    client, _, state, _ = setup
    assert client.get("/api/zotero/status").json()["connected"]
    assert client.get("/api/zotero/libraries").json() == [
        {"id": "users/0", "name": "My Library"},
        {"id": "groups/42", "name": "Quantum lab"},
    ]
    assert client.get("/api/zotero/collections").json()[0]["name"] == "Quantum research"
    state["status"] = 403
    status = client.get("/api/zotero/status").json()
    assert not status["connected"] and "Settings" in status["message"]
    assert import_pdf(client).status_code == 503


def test_unreachable_zotero_is_actionable(setup):
    client, _, _, _ = setup

    def fail(request):
        raise httpx.ConnectError("not running", request=request)

    client.app.state.zotero_transport = httpx.MockTransport(fail)
    assert "Open Zotero" in client.get("/api/zotero/status").json()["message"]


def test_browse_search_collection_pagination_and_groups(setup):
    client, _, state, _ = setup
    state["listing"] = [item(f"ITEM{i:04d}", title=f"Research {i}") for i in range(41)]
    first = client.get(f"/api/zotero/items?collection={COLLECTION}").json()
    assert len(first["items"]) == 40 and first["has_more"]
    second = client.get("/api/zotero/items?start=40").json()
    assert len(second["items"]) == 1 and not second["has_more"]
    assert len(client.get("/api/zotero/items?q=Research%2040").json()["items"]) == 1
    assert (
        client.get("/api/zotero/items?library=groups/42")
        .json()["items"][0]["url"]
        .startswith("zotero://select/groups/42/")
    )


@pytest.mark.parametrize(
    "query",
    ["library=users/123", "library=https://example.com", "library=groups/../users/0", "collection=../file"],
)
def test_invalid_library_and_keys_never_leave_backend(setup, query):
    client, _, state, _ = setup
    assert client.get("/api/zotero/items?" + query).status_code == 422
    assert state["requests"] == []


def test_attachments_exclude_notes_and_web_links(setup):
    client, _, state, _ = setup
    state["items"]["NOTE0001"] = item("NOTE0001", itemType="note", parentItem=PARENT)
    state["items"]["HTML0001"] = item(
        "HTML0001", itemType="attachment", parentItem=PARENT, contentType="text/html"
    )
    state["items"]["LINK0001"] = item(
        "LINK0001",
        itemType="attachment",
        parentItem=PARENT,
        contentType="application/pdf",
        linkMode="linked_url",
    )
    assert [a["key"] for a in client.get(f"/api/zotero/items/{PARENT}/attachments").json()] == [ATTACH]


def test_import_metadata_source_link_project_and_exact_pdf(setup):
    client, store, state, pdf = setup
    project = client.post("/api/projects", json={"name": "Research"}).json()
    response = import_pdf(client, project_id=project["id"])
    assert response.status_code == 200, response.text
    doc_id = response.json()["document_id"]
    doc = client.get("/api/documents").json()[0]
    assert doc["title"] == "A Zotero research title" and doc["authors"] == "Ada Lovelace"
    assert doc["project_ids"] == [project["id"]]
    source = doc["metadata"]["zotero_sources"][0]
    assert source["doi"] == "10.1234/example" and source["tags"] == ["quantum"]
    assert source["url"] == f"zotero://select/library/items/{PARENT}"
    assert (store.root / "documents" / f"{doc_id}.pdf").read_bytes() == pdf.read_bytes()
    assert client.get("/api/graph").json()["nodes"][0]["statement"] == doc["title"]
    assert not any(r.method != "GET" for r in state["requests"])
    assert set(client.get("/api/export").json()["tables"]) == set(ALL_TABLES)
    assert "zotero_sources" in client.get("/api/export").json()["tables"]["documents"][0]["metadata"]


def test_repeat_import_is_idempotent_and_shares_across_projects(setup):
    client, store, _, _ = setup
    projects = [client.post("/api/projects", json={"name": name}).json() for name in ("A", "B")]
    a = import_pdf(client, project_id=projects[0]["id"]).json()
    with store.connect() as db:
        before = db.execute("SELECT count(*) FROM revisions").fetchone()[0]
    b = import_pdf(client, project_id=projects[1]["id"]).json()
    with store.connect() as db:
        after = db.execute("SELECT count(*) FROM revisions").fetchone()[0]
    assert a["document_id"] == b["document_id"] and after == before + 1
    assert len(list((store.root / "documents").glob("*.pdf"))) == 1
    doc = client.get("/api/documents").json()[0]
    assert len(doc["project_ids"]) == 2 and len(doc["metadata"]["zotero_sources"]) == 1
    before = after
    import_pdf(client, project_id=projects[1]["id"])
    with store.connect() as db:
        assert db.execute("SELECT count(*) FROM revisions").fetchone()[0] == before


def test_existing_scientific_graph_and_source_title_remain_unchanged(setup):
    client, store, _, _ = setup
    doc = client.post("/api/demo").json()
    client.post(f"/api/documents/{doc['id']}/extract", json={})
    before = client.get("/api/graph").json()
    result = import_pdf(client).json()
    assert result["document_id"] == doc["id"]
    assert client.get("/api/graph").json() == before
    assert client.get("/api/documents").json()[0]["title"] == doc["title"]


def test_pdf_change_creates_separate_document_without_overwriting_graph(setup):
    import pymupdf

    client, store, _, pdf = setup
    first = import_pdf(client).json()["document_id"]
    source = client.get("/api/graph").json()["nodes"][0]
    with pymupdf.open(pdf) as document:
        document.set_metadata({"title": "Changed PDF"})
        data = document.tobytes()
    pdf.write_bytes(data)
    second = import_pdf(client).json()["document_id"]
    assert first != second and len(client.get("/api/documents").json()) == 2
    assert source in client.get("/api/graph").json()["nodes"]
    assert (
        hashlib.sha256((store.root / "documents" / f"{first}.pdf").read_bytes()).digest()
        == hashlib.sha256(PDF.read_bytes()).digest()
    )


@pytest.mark.parametrize(
    "location",
    [
        "https://example.com/paper.pdf",
        "file://remote-host/paper.pdf",
        "file:///private/tmp/secret.txt",
        "file:///private/tmp/missing.pdf",
    ],
)
def test_import_rejects_remote_unsafe_and_missing_files(setup, location):
    client, store, state, _ = setup
    state["file"] = location
    assert import_pdf(client).status_code == 422
    assert client.get("/api/documents").json() == []


def test_foreign_attachment_or_invalid_project_is_not_imported(setup):
    client, _, state, _ = setup
    state["items"][ATTACH]["data"]["parentItem"] = "OTHER001"
    assert import_pdf(client).status_code == 422
    state["requests"] = []
    assert import_pdf(client, project_id="missing").status_code == 404
    assert state["requests"] == []
    assert client.get("/api/documents").json() == []


def test_invalid_pdf_and_size_limit(setup):
    client, _, _, pdf = setup
    pdf.write_bytes(b"not PDF")
    assert import_pdf(client).status_code == 422
    with pdf.open("wb") as handle:
        handle.truncate(25 * 1024 * 1024 + 1)
    assert import_pdf(client).status_code == 413
    assert client.get("/api/documents").json() == []


def test_standalone_pdf_and_server_identity_partition(setup):
    client, _, state, _ = setup
    state["items"][ATTACH]["data"].pop("parentItem")
    response = import_pdf(client, item_key=ATTACH)
    assert response.status_code == 200, response.text
    state["listing"] = [state["items"][ATTACH]]
    assert client.get("/api/zotero/items").json()["items"][0]["document_ids"]
    state["server_id"] = "different-zotero"
    assert client.get("/api/zotero/items").json()["items"][0]["document_ids"] == []


def test_changed_selection_title_is_rejected_before_pdf_import(setup):
    client, _, _, _ = setup
    response = import_pdf(client, expected_title="A different paper")
    assert response.status_code == 409
    assert client.get("/api/documents").json() == []


def test_import_pins_selected_zotero_instance(setup):
    client, _, state, _ = setup
    import_pdf(client, server_id=state["server_id"])
    assert all(r.headers.get("Zotero-Server-ID") == state["server_id"] for r in state["requests"])
