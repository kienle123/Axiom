import json

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.core.models import Extraction, Knowledge, NodeType
from backend.extraction.duplicates import reconcile_latest_proposals
from backend.extraction.providers import OfflineProvider, extraction_input, validate_provenance
from backend.main import create_app

PROOF = [
    "Lemma 1. For every real x, its square is nonnegative.",
    "Theorem 2. For every real x, adding one to its square produces a positive number.",
    "Proof of Theorem 2. By Lemma 1, the square is nonnegative, and adding one makes it positive.",
]
JOINT = [
    "Lemma 1. The sequence is bounded above by a finite constant.",
    "Lemma 2. The sequence increases monotonically at each step.",
    "Theorem 3. The sequence converges to a finite limit. Proof. Combining Lemmas 1 and 2, we conclude that this sequence converges.",
]
EXPERIMENT = "We perform 245 trials testing the CHSH inequality and we find S = 2.42 with an uncertainty of 0.20 in this experiment."
DERIVATION = "Using the weak coupling approximation, we derive a reduced equation for the system state valid over the stated perturbative regime."


def extract(texts, kind="auto"):
    passages = [{"id": str(i), "page": i + 1, "text": s} for i, s in enumerate(texts)]
    result, raw = OfflineProvider(kind).extract(passages)
    validate_provenance(result, passages)
    assert Extraction.model_validate_json(raw) == result
    assert all(set(n.evaluations.model_dump().values()) == {"unknown"} for n in result.nodes)
    return result, passages


def pdf_bytes(texts):
    with pymupdf.open() as document:
        for text in texts:
            page = document.new_page()
            page.insert_textbox(pymupdf.Rect(50, 50, 560, 700), text, fontsize=12)
        return document.tobytes()


@pytest.fixture
def api(tmp_path):
    return TestClient(create_app(tmp_path / "workspace"))


def proposed(client, texts=PROOF):
    doc = client.post(
        "/api/documents", files={"file": ("structure.pdf", pdf_bytes(texts), "application/pdf")}
    ).json()
    response = client.post(f"/api/documents/{doc['id']}/extract", json={"paper_kind": "auto"})
    assert response.status_code == 200, response.text
    return doc, client.get("/api/graph").json(), response.json()


def knowledge(node):
    return {k: node[k] for k in Knowledge.model_fields}


def test_reextraction_reuses_reviewed_node_and_preserves_new_proof_link(api):
    doc, graph, _ = proposed(api)
    theorem = next(node for node in graph["nodes"] if node["type"] == "theorem")
    uri = f"/api/proposals/{theorem['id']}/review"
    assert api.post(uri, json={"action": "accept", "expected_version": 1}).status_code == 200
    reviewed = next(node for node in api.get("/api/graph").json()["nodes"] if node["id"] == theorem["id"])
    response = api.post(f"/api/documents/{doc['id']}/extract", json={})
    assert response.status_code == 200, response.text
    last = response.json()
    assert last["reused_nodes"] == 1 and last["count"] == 2
    current = api.get("/api/graph").json()
    assert [node for node in current["nodes"] if node["type"] == "theorem"] == [reviewed]
    proof = next(
        edge for edge in current["edges"] if edge["type"] == "proved_by" and edge.get("run_id") == last["id"]
    )
    original_proof = next(edge for edge in graph["edges"] if edge["type"] == "proved_by")
    assert proof["source"] == theorem["id"] and proof["anchors"] == original_proof["anchors"]
    assert (
        api.post(
            f"/api/proposals/{proof['target']}/review", json={"action": "accept", "expected_version": 1}
        ).status_code
        == 200
    )
    assert (
        api.post(
            f"/api/proposals/{proof['id']}/review", json={"action": "accept", "expected_version": 1}
        ).status_code
        == 200
    )


@pytest.mark.parametrize("scope_changed", [False, True])
def test_reextraction_uses_original_proposal_to_identify_a_saved_rewording(api, scope_changed):
    doc, graph, _ = proposed(api)
    theorem = next(node for node in graph["nodes"] if node["type"] == "theorem")
    edit = knowledge(theorem)
    edit["statement"] = "Theorem 2. A real square plus one is always positive."
    if scope_changed:
        edit["conditions"] = "Applies only to the specified compact interval."
    response = api.patch(f"/api/nodes/{theorem['id']}", json={"expected_version": 1, "knowledge": edit})
    assert response.status_code == 200, response.text
    response = api.post(f"/api/documents/{doc['id']}/extract", json={})
    assert response.status_code == 200, response.text
    latest = response.json()
    current = api.get("/api/graph").json()
    theorems = [node for node in current["nodes"] if node["type"] == "theorem"]
    assert len(theorems) == (2 if scope_changed else 1)
    saved = next(node for node in theorems if node["id"] == theorem["id"])
    assert (
        saved["retained"]
        and saved["statement"] == edit["statement"]
        and saved["anchors"] == theorem["anchors"]
    )
    link = next(
        edge
        for edge in current["edges"]
        if edge["type"] == "proved_by" and edge.get("run_id") == latest["id"]
    )
    assert (link["source"] == theorem["id"]) is not scope_changed
    assert latest["reused_nodes"] == (0 if scope_changed else 1)


def test_reconcile_existing_proposals_keeps_edits_and_reconnects_evidence(api, monkeypatch):
    monkeypatch.setattr("backend.api.extraction.discard_superseded_extractions", lambda *args: None)
    doc, original, _ = proposed(api)
    last = api.post(f"/api/documents/{doc['id']}/extract", json={}).json()["id"]
    current = api.get("/api/graph").json()
    theorem = next(node for node in original["nodes"] if node["type"] == "theorem")
    lemma = next(node for node in original["nodes"] if node["type"] == "lemma")
    corrected = knowledge(theorem)
    corrected["statement"] = "Theorem 2. Adding one to any real square gives a positive number."
    assert (
        api.post(
            f"/api/proposals/{theorem['id']}/review",
            json={"action": "accept", "expected_version": 1, "knowledge": corrected},
        ).status_code
        == 200
    )
    assert (
        api.post(
            f"/api/proposals/{lemma['id']}/review", json={"action": "accept", "expected_version": 1}
        ).status_code
        == 200
    )
    recent = {node["type"]: node for node in current["nodes"] if node.get("run_id") == last}
    edit = knowledge(recent["lemma"])
    edit["conditions"] = "Only on the compact interval."
    assert (
        api.patch(
            f"/api/nodes/{recent['lemma']['id']}", json={"expected_version": 1, "knowledge": edit}
        ).status_code
        == 200
    )
    link = next(
        edge for edge in current["edges"] if edge.get("run_id") == last and edge["type"] == "proved_by"
    )
    with api.app.state.store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        report = reconcile_latest_proposals(db, apply=True)
        assert report == {"nodes": 1, "reconnected_links": 1, "redundant_links": 0, "papers": 1}
        assert reconcile_latest_proposals(db)["nodes"] == 0
        assert (
            db.execute("SELECT status FROM proposals WHERE id=?", (recent["theorem"]["id"],)).fetchone()[0]
            == "pending"
        )
    repaired = api.get("/api/graph").json()
    assert any(
        node["id"] == recent["lemma"]["id"] and node["conditions"] == edit["conditions"]
        for node in repaired["nodes"]
    )
    assert not any(node["id"] == recent["theorem"]["id"] for node in repaired["nodes"])
    assert (
        next(node for node in repaired["nodes"] if node["id"] == theorem["id"])["statement"]
        == corrected["statement"]
    )
    new_link = next(edge for edge in repaired["edges"] if edge["id"] == link["id"])
    assert new_link["source"] == theorem["id"] and new_link["anchors"] == link["anchors"]


def test_replacing_extraction_preserves_saved_edits_and_authored_link_endpoints(api):
    doc, graph, first = proposed(api)
    theorem = next(node for node in graph["nodes"] if node["type"] == "theorem")
    lemma = next(node for node in graph["nodes"] if node["type"] == "lemma")
    proof = next(node for node in graph["nodes"] if node["type"] == "proof")
    assert (
        api.patch(
            f"/api/graph/nodes/{theorem['id']}/presentation",
            json={"expected_graph_version": 0, "name": "Saved theorem name"},
        ).status_code
        == 200
    )
    link = api.post(
        "/api/edges",
        json={
            "source": theorem["id"],
            "target": lemma["id"],
            "type": "requires",
            "rationale": "A personally recorded dependency.",
        },
    )
    assert link.status_code == 201, link.text
    assert api.post(f"/api/documents/{doc['id']}/extract", json={}).status_code == 200
    current = api.get("/api/graph").json()
    by_id = {node["id"]: node for node in current["nodes"]}
    assert by_id[theorem["id"]]["name"] == "Saved theorem name" and by_id[theorem["id"]]["retained"]
    assert by_id[lemma["id"]]["retained"] and proof["id"] not in by_id
    assert next(edge for edge in current["edges"] if edge["id"] == link.json()["id"])["retained"]
    assert len([node for node in current["nodes"] if node["type"] == "theorem"]) == 1
    assert len([node for node in current["nodes"] if node["type"] == "lemma"]) == 1
    with api.app.state.store.connect() as db:
        assert tuple(
            db.execute("SELECT status,input,output FROM runs WHERE id=?", (first["id"],)).fetchone()
        ) == ("superseded", "[]", None)
    assert len(api.get(f"/api/documents/{doc['id']}/runs").json()) == 1


def test_a_failed_replacement_keeps_the_last_graph(api, monkeypatch):
    doc, graph, first = proposed(api)

    def fail(*args):
        raise ValueError("Extraction failed before validation.")

    monkeypatch.setattr(OfflineProvider, "extract", fail)
    assert api.post(f"/api/documents/{doc['id']}/extract", json={}).status_code == 422
    assert api.get("/api/graph").json() == graph
    runs = api.get(f"/api/documents/{doc['id']}/runs").json()
    assert [(run["id"], run["status"]) for run in runs if run["status"] == "complete"] == [
        (first["id"], "complete")
    ]


def test_theorem_proof_lemma_dependency_has_no_circular_goal():
    result, _ = extract(PROOF)
    nodes = {n.type: n for n in result.nodes}
    assert result.paper_kind == "proof"
    edges = {(e.source_key, e.type.value, e.target_key) for e in result.edges}
    assert (nodes[NodeType.theorem].key, "proved_by", nodes[NodeType.proof].key) in edges
    assert (nodes[NodeType.proof].key, "requires", nodes[NodeType.lemma].key) in edges
    assert (nodes[NodeType.proof].key, "requires", nodes[NodeType.theorem].key) not in edges


def test_joint_premises_are_not_separate_implications():
    result, _ = extract(JOINT)
    proof = next(n for n in result.nodes if n.type == NodeType.proof)
    lemmas = {n.key for n in result.nodes if n.type == NodeType.lemma}
    assert {
        e.target_key for e in result.edges if e.source_key == proof.key and e.type == "requires"
    } == lemmas
    assert not any(e.type == "derived_from" and e.target_key in lemmas for e in result.edges)


def test_nonproof_derivation_preserves_the_explicit_approximation():
    result, _ = extract([DERIVATION], "derivation")
    nodes = {n.type: n for n in result.nodes}
    assert nodes[NodeType.assumption].statement == "the weak coupling approximation"
    assert {(e.source_key, e.type.value, e.target_key) for e in result.edges} == {
        (nodes[NodeType.derivation].key, "requires", nodes[NodeType.assumption].key),
        (nodes[NodeType.claim].key, "derived_from", nodes[NodeType.derivation].key),
    }


def test_experiment_and_outcome_are_distinct_and_anchored():
    result, _ = extract([EXPERIMENT], "experimental")
    nodes = {n.type: n for n in result.nodes}
    assert (
        nodes[NodeType.experiment].original_statement == "We perform 245 trials testing the CHSH inequality"
    )
    assert nodes[NodeType.experimental_claim].original_statement.startswith("find S = 2.42")
    assert {e.type.value for e in result.edges} == {"tested_by", "supports"}
    assert all(e.anchors[0].quote == EXPERIMENT for e in result.edges)


def test_independent_sentences_do_not_get_invented_dependencies():
    result, _ = extract(
        [
            "We report a measured frequency of 10 GHz under the explicitly stated laboratory conditions.",
            "We observe an independent signal while using a different device in another experiment.",
        ]
    )
    assert result.nodes and result.edges == []


def test_duplicate_or_external_labels_are_not_resolved_as_local_proof_inputs():
    result, _ = extract(
        [*PROOF, "Lemma 1. A different section uses the same number for a different proposition."]
    )
    assert not any(e.type == "requires" for e in result.edges)
    result, _ = extract(
        [
            PROOF[0],
            "We show a new consequence by using Lemma 1 of [8], which was proved in a different paper with different assumptions.",
        ]
    )
    assert result.edges == []


def test_model_selection_includes_late_proof_within_original_budget():
    passages = [
        {
            "id": str(i),
            "page": i + 1,
            "text": "General background discussion with no explicit dependencies. " * 120,
        }
        for i in range(15)
    ]
    passages += [
        {"id": "late-lemma", "page": 16, "text": PROOF[0]},
        {"id": "late-proof", "page": 17, "text": PROOF[2]},
    ]
    supplied = extraction_input(passages)
    assert {"late-lemma", "late-proof"} <= {p["id"] for p in supplied}
    assert sum(len(p["text"]) for p in supplied) <= 28000
    assert [p["page"] for p in supplied] == sorted(p["page"] for p in supplied)


def test_fabricated_relationship_evidence_rejects_batch():
    result, passages = extract(PROOF)
    result.edges[0].anchors[0].quote = "A fabricated relationship statement"
    with pytest.raises(ValueError, match="Relationship evidence"):
        validate_provenance(result, passages)


def test_relationship_types_validate_scientific_roles():
    result, _ = extract(PROOF)
    data = result.model_dump(mode="json")
    edge = data["edges"][0]
    edge["type"] = "tested_by"
    with pytest.raises(ValidationError, match="performed experiment"):
        Extraction.model_validate(data)
    data = result.model_dump(mode="json")
    data["edges"][0]["anchors"] = []
    with pytest.raises(ValidationError):
        Extraction.model_validate(data)


def test_pending_claim_save_does_not_accept_and_survives_reopen(api):
    doc, graph, _ = proposed(api)
    node = next(n for n in graph["nodes"] if n["type"] == "theorem")
    edited = knowledge(node)
    edited["statement"] = "Theorem 2. A corrected canonical interpretation with scoped conditions."
    response = api.patch(f"/api/nodes/{node['id']}", json={"expected_version": 1, "knowledge": edited})
    assert response.status_code == 200, response.text
    assert response.json()["candidate"] and response.json()["version"] == 2
    reopened = TestClient(create_app(api.app.state.store.root))
    after = next(n for n in reopened.get("/api/graph").json()["nodes"] if n["id"] == node["id"])
    assert after["candidate"] and after["statement"] == edited["statement"]
    assert after["original_statement"] == node["original_statement"] and after["anchors"] == node["anchors"]
    with api.app.state.store.connect() as db:
        assert not db.execute("SELECT id FROM nodes WHERE id=?", (node["id"],)).fetchone()
        assert db.execute("SELECT status FROM proposals WHERE id=?", (node["id"],)).fetchone()[0] == "pending"
    assert (
        api.patch(f"/api/nodes/{node['id']}", json={"expected_version": 1, "knowledge": edited}).status_code
        == 409
    )
    history = reopened.get(f"/api/history/{node['id']}").json()
    assert [r["action"] for r in history] == ["propose", "edit_proposal"]
    assert history[0]["after"]["statement"] == node["statement"] and history[1]["note"]


def test_accept_after_several_draft_edits_uses_actual_version_and_content(api):
    _, graph, _ = proposed(api)
    node = next(n for n in graph["nodes"] if n["type"] == "lemma")
    edited = knowledge(node)
    for version in (1, 2):
        edited["notes"] = f"Draft edit {version}"
        assert (
            api.patch(
                f"/api/nodes/{node['id']}", json={"expected_version": version, "knowledge": edited}
            ).status_code
            == 200
        )
    assert (
        api.post(
            f"/api/proposals/{node['id']}/review", json={"action": "accept", "expected_version": 3}
        ).status_code
        == 200
    )
    after = next(n for n in api.get("/api/graph").json()["nodes"] if n["id"] == node["id"])
    assert not after["candidate"] and after["version"] == 4 and after["notes"] == "Draft edit 2"
    assert [r["version"] for r in api.get(f"/api/history/{node['id']}").json()] == [1, 2, 3, 4]
    edited["notes"] = "Edited after review"
    assert (
        api.patch(f"/api/nodes/{node['id']}", json={"expected_version": 4, "knowledge": edited}).status_code
        == 200
    )


def test_draft_save_preserves_immutable_sources_and_rejected_proposals(api):
    _, graph, _ = proposed(api)
    node = next(n for n in graph["nodes"] if n["candidate"])
    forged = knowledge(node)
    forged["original_statement"] = "Changed source"
    assert (
        api.patch(f"/api/nodes/{node['id']}", json={"expected_version": 1, "knowledge": forged}).status_code
        == 422
    )
    assert (
        api.post(
            f"/api/proposals/{node['id']}/review", json={"action": "reject", "expected_version": 1}
        ).status_code
        == 200
    )
    assert (
        api.patch(
            f"/api/nodes/{node['id']}", json={"expected_version": 2, "knowledge": knowledge(node)}
        ).status_code
        == 404
    )


def test_relationship_quotes_survive_acceptance_and_export(api):
    doc, graph, result = proposed(api)
    assert result["edges"] == 2 and result["paper_kind"] == "proof"
    run = api.get(f"/api/documents/{doc['id']}/runs").json()[0]
    assert run["config"]["paper_kind"] == "proof" and run["config"]["relationship_count"] == 2
    edges = [e for e in graph["edges"] if not e.get("structural")]
    assert all(e["anchors"] for e in edges)
    for node in graph["nodes"]:
        if node["candidate"]:
            assert (
                api.post(
                    f"/api/proposals/{node['id']}/review",
                    json={"action": "accept", "expected_version": node["version"]},
                ).status_code
                == 200
            )
    for edge in edges:
        response = api.post(
            f"/api/proposals/{edge['id']}/review", json={"action": "accept", "expected_version": 1}
        )
        assert response.status_code == 200, response.text
    accepted = [e for e in api.get("/api/graph").json()["edges"] if e["type"] != "reported_in"]
    assert all(e["anchors"] and not e.get("candidate") for e in accepted)
    assert all(
        "anchors" in json.loads(r["payload"])
        for r in api.get("/api/export").json()["tables"]["proposals"]
        if r["kind"] == "edge"
    )


def test_model_receives_profile_and_new_roles_with_edge_evidence(api, monkeypatch):
    monkeypatch.setenv("AXIOM_MODEL_BASE_URL", "http://127.0.0.1:1234/v1")
    monkeypatch.setenv("AXIOM_MODEL", "fixture")
    requests = []

    def server(request):
        payload = json.loads(request.content)
        requests.append(payload)
        data = json.loads(payload["messages"][1]["content"])
        result, _ = OfflineProvider("proof").extract(data["passages"])
        return httpx.Response(200, json={"choices": [{"message": {"content": result.model_dump_json()}}]})

    real = httpx.Client
    monkeypatch.setattr(
        "backend.extraction.providers.httpx.Client",
        lambda **kw: real(transport=httpx.MockTransport(server), **kw),
    )
    doc = api.post(
        "/api/documents", files={"file": ("theory.pdf", pdf_bytes(PROOF), "application/pdf")}
    ).json()
    response = api.post(
        f"/api/documents/{doc['id']}/extract",
        json={"mode": "model", "paper_kind": "proof", "allow_transmission": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["edges"] == 2
    assert json.loads(requests[0]["messages"][1]["content"])["paper_kind_requested"] == "proof"
    schema = requests[0]["response_format"]["json_schema"]["schema"]
    assert "experiment" in schema["$defs"]["NodeType"]["enum"]
    assert "anchors" in schema["$defs"]["ExtractedEdge"]["required"]


def test_proposed_future_experiment_is_not_a_performed_experiment():
    result, _ = extract(
        [
            "We propose to measure the emitted photons in a future experiment and report the outcome once the device is available."
        ],
        "experimental",
    )
    assert result.nodes and not any(
        n.type in (NodeType.experiment, NodeType.experimental_claim) for n in result.nodes
    )
    assert result.edges == []


def test_type_edits_cannot_break_reviewed_relationship_roles(api):
    _, graph, _ = proposed(api)
    for node in graph["nodes"]:
        if node["candidate"]:
            api.post(f"/api/proposals/{node['id']}/review", json={"action": "accept", "expected_version": 1})
    edge = next(e for e in graph["edges"] if e["type"] == "proved_by")
    assert (
        api.post(
            f"/api/proposals/{edge['id']}/review", json={"action": "accept", "expected_version": 1}
        ).status_code
        == 200
    )
    proof = next(n for n in api.get("/api/graph").json()["nodes"] if n["type"] == "proof")
    edited = knowledge(proof)
    edited["type"] = "experiment"
    response = api.patch(
        f"/api/nodes/{proof['id']}", json={"expected_version": proof["version"], "knowledge": edited}
    )
    assert response.status_code == 422 and "existing proved_by connection" in response.json()["detail"]
