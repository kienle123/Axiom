"""Tests for Stages 0-5 of the offline scattered-support meta-algorithm."""

import pymupdf
from fastapi.testclient import TestClient

from backend.analysis_cache import AnalysisCache
from backend.doc_graph import DocumentGraph
from backend.local_nlp import decompose_facets
from backend.main import create_app
from backend.models import Extraction
from backend.offline_indices import (
    build_alias_index,
    build_definition_glossary,
    lookup_deterministic_matches,
    search_normalize,
)
from backend.offline_pipeline import analyze
from backend.semantic_retrieval import offline_support_evidence


def test_search_normalization_and_alias_glossary_indices(tmp_path):
    assert search_normalize("Theorem 3.5 (Kotowski–Virág ﬁnding)") == "theorem 3.5 (kotowski-virag finding)"

    passages = [
        {
            "id": "p1",
            "page": 1,
            "text": "Definition 1.2. We define spectral mixing as exponential decay of correlations [KW15].",
        },
        {
            "id": "p2",
            "page": 4,
            "text": "Theorem 3.5 (Kotowski–Virág). Under uniform ergodicity, correlations decay radially [KW15].",
        },
        {
            "id": "p3",
            "page": 9,
            "text": "Corollary 7.5. Assuming spectral mixing, the Kotowski–Virág estimate extends to boundary modes.",
        },
    ]
    analysis = analyze(passages, "proof")
    aliases = build_alias_index(analysis["units"])
    glossary = build_definition_glossary(analysis["units"])

    assert any(entry["key"] == "kotowski-virag" for entry in aliases)
    assert any(entry["key"] == "spectral mixing" for entry in glossary)

    # Search cache folds diacritics/dashes without mutating stored quotes.
    cache = AnalysisCache(tmp_path / "cache.sqlite")
    analysis_cached, info = cache.get_or_build("k1", lambda: analysis)
    hits = cache.search("k1", "Kotowski–Virág")
    assert hits
    assert any("Theorem 3.5 (Kotowski–Virág)" in hit["text"] for hit in hits)
    assert any("Theorem 3.5 (Kotowski–Virág)" in hit["anchors"][0]["quote"] for hit in hits)

    matches = lookup_deterministic_matches("Kotowski-Virag", "alias", aliases, glossary)
    assert matches and matches[0]["role"] == "theorem"


def test_facet_decomposition_document_graph_ppr_and_bridge():
    passages = [
        {
            "id": "p0",
            "page": 1,
            "text": "Theorem 3.5 (Kotowski–Virág). The boundary correlation satisfies the spatial bound [KW15].",
        },
        {
            "id": "p1",
            "page": 5,
            "text": "2. Background and Renormalization",
        },
        {
            "id": "p2",
            "page": 5,
            "text": "Earlier multiscale renormalization arguments [KW15] yield uniform bounds.",
        },
        {
            "id": "p3",
            "page": 11,
            "text": "3. Main Convergence Proof",
        },
        {
            "id": "p4",
            "page": 12,
            "text": "Proof. By the Kotowski-Virag theorem and Theorem 99, uniform contraction follows. QED.",
        },
    ]
    analysis = analyze(passages, "proof")
    facets = decompose_facets(
        "Corollary 7.5. Assuming spectral ergodicity, the Kotowski-Virág contraction holds."
    )
    kinds = {f["kind"] for f in facets}
    assert "condition" in kinds
    assert "alias" in kinds
    assert "claim" in kinds

    graph = DocumentGraph(
        analysis["units"],
        [],
        analysis["alias_index"],
        analysis["definition_glossary"],
    )
    proof_unit = next(u for u in analysis["units"] if u["role"] == "proof")
    thm_unit = next(u for u in analysis["units"] if u["role"] == "theorem")
    remark_unit = next(u for u in analysis["units"] if u["role"] == "paragraph")

    scores = graph.personalized_pagerank({f"u:{proof_unit['id']}": 1.0})
    assert thm_unit["id"] in scores and scores[thm_unit["id"]] > 0
    bridge = graph.shortest_bridge_path(remark_unit["id"], proof_unit["id"])
    assert len(bridge) >= 1


def test_submodular_coverage_and_guardrails():
    # Proof has an unresolved reference ("Theorem 99"), and paper contains:
    # - Theorem 3.5 (Kotowski–Virág) [should surface via alias facet]
    # - Definition 1.1 (Anderson transition) [should surface via condition/definition facet]
    # - Negative control: contrast/analogy sentence ("along the same lines") [must be filtered]
    passages = [
        {
            "id": "p1",
            "page": 2,
            "text": "Definition 1.1. We define the Anderson transition as delocalization across critical disorder.",
        },
        {
            "id": "p2",
            "page": 6,
            "text": "Theorem 3.5 (Kotowski–Virág). Spectral decay holds above threshold.",
        },
        {
            "id": "p3",
            "page": 7,
            "text": "Lemma 4.13. Along the same lines, a heuristic analogy compares unrelated operators.",
        },
        {
            "id": "p4",
            "page": 10,
            "text": "Corollary 7.5. Assuming the Anderson transition, the Kotowski-Virag bound yields Theorem 99.",
        },
    ]
    analysis = analyze(passages, "proof")
    extraction = Extraction.model_validate(analysis["extraction"])
    report = offline_support_evidence(analysis, extraction)
    assert report["status"] == "complete"
    assert report["suggestions"]

    matched_units = {m["unit_id"]: m for s in report["suggestions"] for m in s["matches"]}
    lemma413_id = next(u["id"] for u in analysis["units"] if u["role"] == "lemma")
    assert lemma413_id not in matched_units

    thm35_id = next(u["id"] for u in analysis["units"] if u["role"] == "theorem")
    def11_id = next(u["id"] for u in analysis["units"] if u["role"] == "definition")
    assert thm35_id in matched_units
    assert def11_id in matched_units
    for match in matched_units.values():
        assert match["anchors"]
        # Provenance: every quote is an unmodified substring of an immutable passage.
        by_id = {p["id"]: p["text"] for p in passages}
        for a in match["anchors"]:
            assert a["quote"] in by_id[a["passage_id"]]


def test_analysis_support_endpoint(tmp_path):
    app = create_app(tmp_path / "data")
    client = TestClient(app)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 60), "Definition 1.1. We define uniform ergodicity as exponential mixing.")
        page.insert_text((40, 140), "Theorem 2.1 (Spectral Bound). Uniform ergodicity implies positive gap.")
        page.insert_text(
            (40, 220), "Proof. Applying the Spectral Bound and Lemma 99 yields convergence. QED."
        )
        data = pdf.tobytes()

    doc = client.post("/api/documents", files={"file": ("support.pdf", data, "application/pdf")})
    doc.raise_for_status()
    doc_id = doc.json()["id"]

    resp = client.get(f"/api/documents/{doc_id}/analysis/support")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["status"] in ("complete", "no_queries")
    assert payload["cached"] is False
    assert "notice" in payload

    resp_cached = client.get(f"/api/documents/{doc_id}/analysis/support")
    assert resp_cached.status_code == 200
    assert resp_cached.json()["cached"] is True
    assert resp_cached.json()["suggestions"] == payload["suggestions"]


def test_offline_benchmark_cli_metrics():
    import json
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, str(root / "scripts/qa/verify.py"), "benchmark-offline"],
        capture_output=True,
        text=True,
        check=True,
    )
    metrics = json.loads(proc.stdout)
    assert metrics["scattered_support_recall"] >= 0.75
    assert metrics["negative_control_specificity"] == 1.0
    assert metrics["multi_hop_bridge_recall"] >= 1.0
