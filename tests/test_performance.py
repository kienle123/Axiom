"""Regression tests for Phase 1 query batching, SQLite indexes, and PDF page caching."""

import sqlite3
from contextlib import contextmanager

import pymupdf
from fastapi.testclient import TestClient

from backend.core.store import DATABASE_VERSION, REQUIRED_INDEXES, Store
from backend.main import create_app


def make_pdf(title: str, lines: list[str]) -> bytes:
    with pymupdf.open() as doc:
        page = doc.new_page()
        y = 50
        page.insert_text((48, y), title)
        for line in lines:
            y += 45
            if y > 740:
                page = doc.new_page()
                y = 50
            page.insert_text((48, y), line)
        return doc.tobytes()


@contextmanager
def count_queries(store: Store):
    statements: list[str] = []
    original_connect = store.connect

    @contextmanager
    def traced_connect():
        with original_connect() as db:
            db.set_trace_callback(statements.append)
            try:
                yield db
            finally:
                db.set_trace_callback(None)

    store.connect = traced_connect
    try:
        yield statements
    finally:
        store.connect = original_connect


def non_pragma_count(statements: list[str]) -> int:
    return sum(1 for s in statements if not s.lstrip().upper().startswith("PRAGMA"))


def test_required_indexes_created_on_fresh_and_existing_v3_databases(tmp_path):
    root = tmp_path / "fresh"
    Store(root)
    with sqlite3.connect(root / "knowledge.sqlite") as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == DATABASE_VERSION
        indexes = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert REQUIRED_INDEXES <= indexes

        # Simulate a pre-Phase-1 v3 database missing the new performance indexes.
        for name in REQUIRED_INDEXES:
            db.execute(f"DROP INDEX IF EXISTS {name}")
        db.commit()

    Store(root)
    with sqlite3.connect(root / "knowledge.sqlite") as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == DATABASE_VERSION
        recreated = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert REQUIRED_INDEXES <= recreated


def test_graph_documents_and_citations_avoid_n_plus_one_queries(tmp_path):
    app = create_app(tmp_path)
    client = TestClient(app)

    lines_a = []
    for i in range(1, 13):
        lines_a.append(f"Lemma {i}. Sequence term {i} is bounded above by constant M_{i}.")
    lines_a.append(
        "Theorem 13. Combining Lemma 1, Lemma 2, and Lemma 3 yields convergence of the full scheme."
    )
    lines_a.append(
        "Proof of Theorem 13. By Lemma 1, Lemma 2, and Lemma 3, the stated convergence holds. QED."
    )
    lines_a.append("References")
    for i in range(1, 13):
        lines_a.append(f"[{i}] Author {i}. Paper title {i} on quantum bounds. Journal {2010 + i}.")

    lines_b = [
        "Lemma 1. Local step bound holds for all finite dimensions.",
        "Theorem 2. Mixing holds in polynomial time.",
        "Proof of Theorem 2. By Lemma 1, the mixing bound follows directly. QED.",
    ]

    doc_a = client.post(
        "/api/documents",
        files={"file": ("paper-a.pdf", make_pdf("Paper Alpha", lines_a), "application/pdf")},
    ).json()
    doc_b = client.post(
        "/api/documents",
        files={"file": ("paper-b.pdf", make_pdf("Paper Beta", lines_b), "application/pdf")},
    ).json()

    proj = client.post("/api/projects", json={"name": "Perf", "description": ""}).json()
    client.put(f"/api/projects/{proj['id']}/papers/{doc_a['id']}")
    client.put(f"/api/projects/{proj['id']}/papers/{doc_b['id']}")

    assert client.post(f"/api/documents/{doc_a['id']}/extract", json={"mode": "offline"}).status_code == 200
    assert client.post(f"/api/documents/{doc_b['id']}/extract", json={"mode": "offline"}).status_code == 200

    # Accept 2 nodes and an edge, customize presentation, and delete 1 node to exercise all batch paths.
    full_a = client.get("/api/graph", params={"document_id": doc_a["id"]}).json()
    candidates = [n for n in full_a["nodes"] if n["candidate"]]
    assert len(candidates) >= 12
    assert len(full_a["edges"]) >= 6

    for node in candidates[:2]:
        assert (
            client.post(
                f"/api/proposals/{node['id']}/review",
                json={"action": "accept", "expected_version": node["version"]},
            ).status_code
            == 200
        )

    assert (
        client.patch(
            f"/api/graph/nodes/{candidates[2]['id']}/presentation",
            json={
                "name": "Custom Lemma",
                "summary": "Short summary",
                "collapsed": True,
                "expected_graph_version": 0,
            },
        ).status_code
        == 200
    )

    assert (
        client.request(
            "DELETE",
            f"/api/graph/nodes/{candidates[-1]['id']}",
            json={"expected_version": candidates[-1]["version"], "expected_graph_version": 0},
        ).status_code
        == 200
    )

    with count_queries(app.state.store) as stmts:
        res_scoped = client.get("/api/graph", params={"document_id": doc_a["id"]})
    assert res_scoped.status_code == 200
    assert non_pragma_count(stmts) < 10
    scoped = res_scoped.json()
    assert all(n["document_id"] == doc_a["id"] for n in scoped["nodes"])
    assert candidates[-1]["id"] not in {n["id"] for n in scoped["nodes"]}
    assert not any(
        e["source"] == candidates[-1]["id"] or e["target"] == candidates[-1]["id"] for e in scoped["edges"]
    )
    customized = next(n for n in scoped["nodes"] if n["id"] == candidates[2]["id"])
    assert customized["name"] == "Custom Lemma"
    assert customized["collapsed"] is True
    assert customized["graph_version"] == 1

    with count_queries(app.state.store) as stmts_all:
        res_all = client.get("/api/graph")
    assert res_all.status_code == 200
    assert non_pragma_count(stmts_all) < 10
    assert len(res_all.json()["nodes"]) > len(scoped["nodes"])

    with count_queries(app.state.store) as stmts_docs:
        res_docs = client.get("/api/documents")
    assert res_docs.status_code == 200
    assert non_pragma_count(stmts_docs) < 6
    docs_by_id = {d["id"]: d for d in res_docs.json()}
    assert docs_by_id[doc_a["id"]]["project_ids"] == [proj["id"]]
    assert docs_by_id[doc_a["id"]]["reviewed"] == 2

    with count_queries(app.state.store) as stmts_cites:
        res_cites = client.get(f"/api/documents/{doc_a['id']}/citations")
    assert res_cites.status_code == 200
    assert non_pragma_count(stmts_cites) < 5
    cites = res_cites.json()
    assert len(cites) >= 10
    assert all(c["pages"] and isinstance(c["pages"][0], int) for c in cites)


def test_page_image_sets_immutable_etag_and_uses_lru_cache(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    client = TestClient(app)

    doc = client.post(
        "/api/documents",
        files={
            "file": (
                "cached.pdf",
                make_pdf("Cached Paper", ["Lemma 1. A short test bound."]),
                "application/pdf",
            )
        },
    ).json()

    from backend.api import documents as api_documents

    render_calls = 0
    real_render = api_documents.run_render_page

    def tracked_render(*args, **kwargs):
        nonlocal render_calls
        render_calls += 1
        return real_render(*args, **kwargs)

    monkeypatch.setattr(api_documents, "run_render_page", tracked_render)

    first = client.get(f"/api/documents/{doc['id']}/pages/1/image")
    assert first.status_code == 200
    assert first.headers["cache-control"] == "private, max-age=31536000, immutable"
    etag = first.headers["etag"]
    assert doc["sha256"] in etag
    assert render_calls == 1

    # Conditional request returns 304 without rendering.
    not_modified = client.get(f"/api/documents/{doc['id']}/pages/1/image", headers={"If-None-Match": etag})
    assert not_modified.status_code == 304
    assert not_modified.content == b""
    assert render_calls == 1

    # Unconditional repeat hits in-process LRU cache without rendering in a worker again.
    second = client.get(f"/api/documents/{doc['id']}/pages/1/image")
    assert second.status_code == 200
    assert second.content == first.content
    assert second.headers["etag"] == etag
    assert render_calls == 1
