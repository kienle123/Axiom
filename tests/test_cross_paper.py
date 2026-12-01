"""Tests for alphanumeric bibliography parsing and offline cross-paper result linking."""

import json

import pymupdf
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.sources.citations import parse_references


def _make_pdf(lines: list[str]) -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for i, line in enumerate(lines):
            page.insert_textbox(pymupdf.Rect(40, 40 + i * 65, 550, 100 + i * 65), line, fontsize=10)
        return pdf.tobytes()


def test_alphanumeric_and_numeric_bibliography_parsing():
    blocks = [
        {"id": "p0", "page": 1, "text": "Introduction referencing [KRZSW23]."},
        {"id": "p1", "page": 10, "text": "References"},
        {
            "id": "p2",
            "page": 10,
            "text": "[KRZSW23] King et al. Exponential quantum advantage, 2023. arXiv:2304.01234v2",
        },
        {
            "id": "p3",
            "page": 11,
            "text": "[2] Author Two. Tight differential-root inequalities, 2024. https://doi.org/10.1000/xyz.1",
        },
    ]
    parsed = parse_references(blocks)
    assert [entry["label"] for entry in parsed] == ["KRZSW23", "2"]
    assert parsed[0]["arxiv"] == "2304.01234v2"
    assert parsed[1]["doi"] == "10.1000/xyz.1"


def test_cross_paper_discovery_and_opt_in_proposal_without_auto_mutation(tmp_path):
    app = create_app(tmp_path / "workspace")
    client = TestClient(app)

    cited_pdf = _make_pdf(
        [
            "Streaming quantum interferometry bounds",
            "arXiv:2401.99999v1",
            "Theorem 3.8. Every streaming decoder uses bounded linear query width.",
        ]
    )
    citing_pdf = _make_pdf(
        [
            "Follow-up decoded quantum interferometry analysis",
            "Theorem 1.2 (From [KRZSW23, Theorem 3.8]). Extending the bound holds immediately.",
            "Theorem 1.3. Also follows from Lemma 2 of [2] and an unknown [99, Theorem 1.1].",
            "References",
            "[KRZSW23] Cited Authors. Streaming quantum interferometry bounds, 2024. arXiv:2401.99999v2",
        ]
    )

    cited = client.post("/api/documents", files={"file": ("cited.pdf", cited_pdf, "application/pdf")}).json()
    citing = client.post(
        "/api/documents", files={"file": ("citing.pdf", citing_pdf, "application/pdf")}
    ).json()

    client.post(f"/api/documents/{cited['id']}/extract", json={"mode": "offline"}).raise_for_status()
    client.post(f"/api/documents/{citing['id']}/extract", json={"mode": "offline"}).raise_for_status()

    before_tables = client.get("/api/export").json()["tables"]
    discover = client.get(f"/api/documents/{citing['id']}/cross-paper-links")
    assert discover.status_code == 200
    payload = discover.json()
    assert payload["citations_matched"] == 1
    assert len(payload["matches"]) == 1
    match = payload["matches"][0]
    assert match["target_document_id"] == cited["id"]
    assert match["target_result"] == "Theorem 3.8"
    assert match["match_method"] == "arxiv"
    # GET is strictly read-only.
    assert client.get("/api/export").json()["tables"] == before_tables

    propose = client.post(f"/api/documents/{citing['id']}/cross-paper-links")
    assert propose.status_code == 200
    assert propose.json()["proposed"] == 1

    # Duplicate POST does not create duplicate edge proposals.
    propose_again = client.post(f"/api/documents/{citing['id']}/cross-paper-links")
    assert propose_again.status_code == 200
    assert propose_again.json()["proposed"] == 0
    assert propose_again.json()["skipped"] == 1

    global_graph = client.get("/api/graph").json()
    edge = next(
        (
            e
            for e in global_graph["edges"]
            if e["source"] == match["source_node_id"] and e["target"] == match["target_node_id"]
        ),
        None,
    )
    assert edge is not None and edge["candidate"] and edge["type"] == "requires"
    assert "arXiv" in json.dumps(edge) or "arxiv" in edge["rationale"]
