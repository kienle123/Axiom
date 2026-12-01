import copy
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.core.models import Extraction, Knowledge
from backend.core.parsing import parse_pdf
from backend.extraction.providers import OfflineProvider, strict_schema
from backend.main import create_app

PDF = Path(__file__).resolve().parents[1] / "examples" / "hensen-2015.pdf"


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "workspace"))


def imported(client):
    response = client.post(
        "/api/documents", files={"file": ("paper.pdf", PDF.read_bytes(), "application/pdf")}
    )
    assert response.status_code == 201, response.text
    return response.json()


def extracted(client):
    doc = imported(client)
    response = client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "offline"})
    assert response.status_code == 200, response.text
    nodes = client.get("/api/graph").json()["nodes"]
    return doc, [n for n in nodes if n["candidate"]]


def knowledge(node):
    return Knowledge.model_validate({k: node[k] for k in Knowledge.model_fields}).model_dump(mode="json")


def accept(client, node, data=None):
    return client.post(
        f"/api/proposals/{node['id']}/review",
        json={"action": "accept", "expected_version": node["version"], "knowledge": data},
    )


def test_real_pdf_parses_locations_and_original_blocks():
    parsed = parse_pdf(PDF.read_bytes(), "paper.pdf")
    assert parsed["pages"] == 8
    assert len(parsed["passages"]) > 50
    assert parsed["warnings"]
    for p in parsed["passages"]:
        assert 1 <= p["page"] <= parsed["pages"]
        assert p["bbox"][0] < p["bbox"][2] and p["bbox"][1] < p["bbox"][3]
        assert p["raw_text"]


def test_import_deduplicates_content_and_preserves_pdf(client):
    doc = imported(client)
    again = imported(client)
    assert doc["id"] == again["id"]
    assert len(client.get("/api/documents").json()) == 1
    assert client.get(f"/api/documents/{doc['id']}/pdf").content == PDF.read_bytes()
    image = client.get(f"/api/documents/{doc['id']}/pages/1/image")
    assert image.status_code == 200 and image.content.startswith(b"\x89PNG")
    assert client.get(f"/api/documents/{doc['id']}/pages/999/image").status_code == 404


def test_invalid_upload_and_missing_document(client):
    assert client.post("/api/documents", files={"file": ("bad.pdf", b"not a PDF")}).status_code == 422
    assert client.get("/api/documents/missing/pdf").status_code == 404
    assert client.post("/api/documents/missing/extract", json={}).status_code == 404
    assert client.get("/api/documents").json() == []


def test_candidates_are_separate_and_source_grounded(client):
    doc, nodes = extracted(client)
    passages = {p["id"]: p for p in client.get(f"/api/documents/{doc['id']}/passages").json()}
    assert 2 <= len(nodes) <= 200
    assert all(n["review_status"] == "pending" for n in nodes)
    assert all(set(n["evaluations"].values()) == {"unknown"} for n in nodes)
    for n in nodes:
        assert n["anchors"] and n["original_statement"]
        for a in n["anchors"]:
            assert a["quote"] in passages[a["passage_id"]]["text"]
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT count(*) FROM nodes").fetchone()[0] == 1  # structural source only
        assert db.execute("SELECT count(*) FROM edges").fetchone()[0] == 0


def test_review_accept_does_not_establish_validity_and_stale_writes_conflict(client):
    _, nodes = extracted(client)
    n = nodes[0]
    assert accept(client, n).status_code == 200
    assert accept(client, n).status_code == 409
    updated = next(x for x in client.get("/api/graph").json()["nodes"] if x["id"] == n["id"])
    assert not updated["candidate"] and updated["version"] == 2
    assert updated["evaluations"]["scientific_validity"] == "unknown"
    assert updated["original_statement"] == n["original_statement"]


def test_correction_preserves_extraction_and_revisions(client):
    _, nodes = extracted(client)
    n = nodes[0]
    edited = knowledge(n)
    edited["statement"] = "A researcher interpretation with explicitly bounded scope."
    edited["conditions"] = "Only under the conditions in the cited source."
    assert accept(client, n, edited).status_code == 200
    newer = copy.deepcopy(edited)
    newer["notes"] = "Checked the cited passage; mathematical validity not evaluated."
    endpoint = f"/api/nodes/{n['id']}"
    assert (
        client.patch(
            endpoint, json={"expected_version": 2, "knowledge": newer, "note": "Clarify interpretation"}
        ).status_code
        == 200
    )
    assert (
        client.patch(
            endpoint, json={"expected_version": 2, "knowledge": newer, "note": "Stale edit"}
        ).status_code
        == 409
    )
    history = client.get(f"/api/history/{n['id']}").json()
    assert [r["action"] for r in history] == ["propose", "accept", "edit"]
    assert history[0]["after"]["statement"] == n["statement"]
    assert history[1]["after"]["statement"] == edited["statement"]
    assert history[2]["after"]["original_statement"] == n["original_statement"]


def test_source_provenance_cannot_be_overwritten(client):
    _, nodes = extracted(client)
    n = nodes[0]
    forged = knowledge(n)
    forged["anchors"][0]["quote"] = "Fabricated provenance"
    assert accept(client, n, forged).status_code == 422
    forged = knowledge(n)
    forged["original_statement"] = "Misquoted source"
    assert accept(client, n, forged).status_code == 422
    assert accept(client, n).status_code == 200
    assert (
        client.patch(
            f"/api/nodes/{n['id']}",
            json={"expected_version": 2, "knowledge": forged, "note": "Attempt provenance change"},
        ).status_code
        == 422
    )


def test_reject_retains_audit_record(client):
    _, nodes = extracted(client)
    n = nodes[0]
    response = client.post(
        f"/api/proposals/{n['id']}/review",
        json={"action": "reject", "expected_version": 1, "note": "Sentence is not atomic"},
    )
    assert response.status_code == 200
    assert n["id"] not in [x["id"] for x in client.get("/api/graph").json()["nodes"]]
    exported = client.get("/api/export").json()
    assert next(p for p in exported["tables"]["proposals"] if p["id"] == n["id"])["status"] == "rejected"
    assert client.get(f"/api/history/{n['id']}").json()[-1]["note"] == "Sentence is not atomic"


def test_persistence_survives_reopen_and_export_has_no_api_keys(client):
    doc, nodes = extracted(client)
    assert accept(client, nodes[0]).status_code == 200
    reopened = TestClient(create_app(client.app.state.store.root))
    assert len(reopened.get("/api/graph").json()["nodes"]) == len(nodes) + 1
    exported = reopened.get("/api/export")
    assert exported.status_code == 200
    assert exported.json()["schema_version"] == "3.0"
    assert not exported.json()["documents_included"]
    assert len(exported.json()["tables"]["runs"]) == 1
    run = exported.json()["tables"]["runs"][0]
    assert json.loads(run["config"])["coverage"] == "all_text_blocks"
    assert json.loads(run["input"])[0]["id"]
    assert json.loads(run["output"])["nodes"]


def test_invalid_model_quote_rolls_back_entire_batch(client, monkeypatch):
    doc = imported(client)
    original = OfflineProvider.extract

    def fabricated(self, passages):
        result, _ = original(self, passages)
        result.nodes[-1].anchors[0].quote = "This quote never appeared in the PDF"
        return result, result.model_dump_json()

    monkeypatch.setattr(OfflineProvider, "extract", fabricated)
    response = client.post(f"/api/documents/{doc['id']}/extract", json={})
    assert response.status_code == 422
    assert len(client.get("/api/graph").json()["nodes"]) == 1
    run = client.get(f"/api/documents/{doc['id']}/runs").json()[0]
    assert run["status"] == "failed" and run["output"]


def test_model_requires_explicit_transmission_consent(client):
    doc = imported(client)
    response = client.post(f"/api/documents/{doc['id']}/extract", json={"mode": "model"})
    assert response.status_code == 422
    assert client.get(f"/api/documents/{doc['id']}/runs").json() == []


def test_compatible_provider_validates_response_and_persists_raw_failure(client, monkeypatch):
    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "https://model.example/v1")
    monkeypatch.setenv("AXIOM_MODEL", "test-model")
    monkeypatch.setenv("AXIOM_MODEL_API_KEY", "secret-not-for-export")
    requests = []

    def server(request):
        requests.append(json.loads(request.content))
        assert request.headers["authorization"] == "Bearer secret-not-for-export"
        return httpx.Response(200, json={"choices": [{"message": {"content": "malformed scientific JSON"}}]})

    real_client = httpx.Client
    monkeypatch.setattr(
        "backend.extraction.providers.httpx.Client",
        lambda **kw: real_client(transport=httpx.MockTransport(server), **kw),
    )
    doc = imported(client)
    response = client.post(
        f"/api/documents/{doc['id']}/extract", json={"mode": "model", "allow_transmission": True}
    )
    assert response.status_code == 422
    assert requests[0]["response_format"]["type"] == "json_schema"
    exported = client.get("/api/export")
    assert "secret-not-for-export" not in exported.text
    run = exported.json()["tables"]["runs"][0]
    assert run["output"] == "malformed scientific JSON" and run["status"] == "failed"
    assert len(client.get("/api/graph").json()["nodes"]) == 1


def test_extraction_cannot_validate_science_or_fabricate_edges(client):
    doc = imported(client)
    passages = client.get(f"/api/documents/{doc['id']}/passages").json()
    result, _ = OfflineProvider().extract(passages)
    invalid = json.loads(result.model_dump_json())
    invalid["nodes"][0]["evaluations"]["scientific_validity"] = "supported"
    with pytest.raises(ValidationError):
        Extraction.model_validate(invalid)
    invalid = json.loads(result.model_dump_json())
    invalid["edges"] = [
        {"source_key": "n0", "target_key": "invented", "type": "supports", "rationale": "Invented endpoint"}
    ]
    with pytest.raises(ValidationError):
        Extraction.model_validate(invalid)


def test_valid_model_batch_and_relationship_review_are_atomic(client, monkeypatch):
    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.setenv("AXIOM_MODEL", "mock-model")

    def server(request):
        supplied = json.loads(json.loads(request.content)["messages"][1]["content"])["passages"]
        result, _ = OfflineProvider().extract(supplied)
        result.nodes = result.nodes[:2]
        data = result.model_dump(mode="json")
        data["edges"] = [
            {
                "source_key": result.nodes[0].key,
                "target_key": result.nodes[1].key,
                "type": "supports",
                "rationale": "A candidate interpretation that needs human assessment.",
                "anchors": [result.nodes[0].anchors[0].model_dump()],
            }
        ]
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(data)}}]})

    real_client = httpx.Client
    monkeypatch.setattr(
        "backend.extraction.providers.httpx.Client",
        lambda **kw: real_client(transport=httpx.MockTransport(server), **kw),
    )
    doc = imported(client)
    result = client.post(
        f"/api/documents/{doc['id']}/extract", json={"mode": "model", "allow_transmission": True}
    )
    assert result.status_code == 200 and result.json()["edges"] == 1
    graph = client.get("/api/graph").json()
    edge = next(e for e in graph["edges"] if e["type"] == "supports")
    endpoint = f"/api/proposals/{edge['id']}/review"
    body = {"action": "accept", "expected_version": 1}
    assert client.post(endpoint, json=body).status_code == 422
    for n in graph["nodes"]:
        if n["candidate"]:
            assert accept(client, n).status_code == 200
    assert client.post(endpoint, json=body).status_code == 200
    final = client.get("/api/graph").json()
    assert not next(e for e in final["edges"] if e["id"] == edge["id"]).get("candidate", False)
    assert client.get(f"/api/history/{edge['id']}").json()[-1]["action"] == "accept"


def test_strict_schema_requires_all_fields_without_permitting_extras():
    schema = strict_schema()
    for definition in [schema, *schema["$defs"].values()]:
        if definition.get("type") == "object":
            assert set(definition["required"]) == set(definition["properties"])
            assert definition["additionalProperties"] is False


def test_graph_relationship_integrity(client):
    _, nodes = extracted(client)
    body = {
        "source": nodes[0]["id"],
        "target": nodes[1]["id"],
        "type": "requires",
        "rationale": "A human interpretation to be evaluated.",
    }
    pending = client.post("/api/edges", json=body)
    assert pending.status_code == 201 and pending.json()["candidate"]
    assert accept(client, nodes[0]).status_code == 200
    assert accept(client, nodes[1]).status_code == 200
    assert (
        client.post(
            f"/api/proposals/{pending.json()['id']}/review", json={"action": "accept", "expected_version": 1}
        ).status_code
        == 200
    )
    assert client.post("/api/edges", json=body).status_code == 409
    assert client.post("/api/edges", json={**body, "target": body["source"]}).status_code == 422
    assert client.post("/api/edges", json={**body, "type": "reported_in"}).status_code == 422
    assert client.post("/api/edges", json={**body, "type": "semantically_similar"}).status_code == 422


def test_new_extraction_replaces_untouched_proposals_and_removes_old_snapshot(client):
    doc, original_nodes = extracted(client)
    old_run = original_nodes[0]["run_id"]
    response = client.post(f"/api/documents/{doc['id']}/extract", json={})
    assert response.status_code == 200
    graph = client.get("/api/graph").json()
    pending = [n for n in graph["nodes"] if n["candidate"]]
    assert len(pending) == len(original_nodes)
    assert {node["run_id"] for node in pending} == {response.json()["id"]}
    with client.app.state.store.connect() as db:
        assert not db.execute("SELECT id FROM runs WHERE id=?", (old_run,)).fetchone()
        assert not db.execute(
            "SELECT id FROM revisions WHERE entity_id=?", (original_nodes[0]["id"],)
        ).fetchone()


def test_manual_hypothesis_does_not_gain_validation(client):
    data = Knowledge(
        type="hypothesis", statement="A hypothetical mechanism worth testing.", interpretation="hypothesis"
    ).model_dump(mode="json")
    response = client.post("/api/nodes", json={"knowledge": data})
    assert response.status_code == 201
    node = client.get("/api/graph").json()["nodes"][0]
    assert node["type"] == "hypothesis" and node["evaluations"]["scientific_validity"] == "unknown"
    assert node["anchors"] == []


def test_local_api_rejects_foreign_origins_and_hosts(client):
    assert client.post("/api/demo", headers={"Origin": "https://unrelated.example"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "unrelated.example"}).status_code == 403
    assert client.get("/api/health", headers={"Origin": "http://testserver"}).status_code == 200
