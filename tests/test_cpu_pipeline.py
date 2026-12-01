import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.core.models import Extraction
from backend.extraction.chunking import retrieval_chunks, structural_units
from backend.extraction.local_nlp import identity
from backend.extraction.pipeline import analyze, fingerprint, references
from backend.extraction.providers import validate_provenance
from backend.main import create_app
from backend.retrieval.cache import AnalysisCache


def passages(*texts):
    return [{"id": f"p{i}", "page": i + 1, "text": s} for i, s in enumerate(texts)]


def result(*texts):
    p = passages(*texts)
    a = analyze(p)
    r = Extraction.model_validate(a["extraction"])
    validate_provenance(r, p)
    return a, r, p


def targets(r, label):
    ns = {n.key: n for n in r.nodes}
    goal = next(n for n in r.nodes if n.statement.startswith(label))
    proof = next((e.target_key for e in r.edges if e.source_key == goal.key and e.type == "proved_by"), None)
    return [
        ns[e.target_key].statement
        for e in r.edges
        if e.source_key == (proof or goal.key) and e.type == "requires"
    ]


def test_proof_chunks_span_pdf_blocks_and_keep_exact_anchor_offsets():
    p = passages(
        "Lemma 1. Every term is bounded above by a finite constant.",
        "Theorem 2. The sequence is bounded.",
        "Proof. By Lemma 1, every term has a finite upper bound.",
        "This establishes the claimed conclusion. ■",
    )
    units, _ = structural_units(p)
    proof = next(u for u in units if u.role == "proof")
    assert len(proof.parts) == 2 and proof.goal == "2"
    for u in units:
        for part in u.parts:
            assert part["quote"] == p[int(part["passage_id"][1:])]["text"][part["start"] : part["end"]]
    a = analyze(p)
    r = Extraction.model_validate(a["extraction"])
    validate_provenance(r, p)
    assert targets(r, "Theorem 2.")[0].startswith("Lemma 1.")


def test_retrieval_children_reassemble_without_losing_structural_parent():
    p = passages("Proof of Theorem 2. " + ("A detailed source argument is given here. " * 150) + " ■")
    units, _ = structural_units(p)
    chunks = retrieval_chunks(units, max_chars=500)
    assert len(chunks) > 3 and len({c["unit_id"] for c in chunks}) == 1
    assert all(len(c["text"]) <= 500 and c["anchors"] for c in chunks)
    assert " ".join(c["text"].strip() for c in chunks) == units[0].text


def test_relative_reference_excludes_proof_goal_and_crosses_blocks():
    a, r, _ = result(
        "Lemma 1. The sequence is nonnegative at every step.",
        "Lemma 2. The sequence is positive at every step.",
        "Proof. From the previous lemma, each term is nonnegative.",
        "Adding a positive constant establishes the assertion. ■",
    )
    assert targets(r, "Lemma 2.") == ["Lemma 1. The sequence is nonnegative at every step."]


@pytest.mark.parametrize(
    "sentence",
    [
        "We do not use Lemma 1 to establish this conclusion.",
        "Unlike Lemma 1, this conclusion applies to another domain.",
        "The proof is similar to Lemma 1, so we only outline a different argument.",
        "See also Lemma 1 for a related result.",
    ],
)
def test_negated_and_comparison_mentions_never_create_dependency(sentence):
    _, r, _ = result(
        "Lemma 1. Every term is bounded above by a finite constant.",
        "Theorem 2. The independent conclusion holds.",
        "Proof. " + sentence + " ■",
    )
    assert not targets(r, "Theorem 2.")


def test_cue_in_another_sentence_does_not_license_a_reference():
    _, r, _ = result(
        "Lemma 1. Every term is bounded above by a finite constant.",
        "Theorem 2. The independent conclusion holds.",
        "Proof. We use a direct construction. For background see Lemma 1. ■",
    )
    assert not targets(r, "Theorem 2.")


def test_external_citation_cannot_resolve_a_matching_local_label():
    _, r, _ = result(
        "Lemma 1. A local statement is available.",
        "Theorem 2. An external result establishes the conclusion.",
        "Proof. By Lemma 1 of [8], the claimed conclusion follows. ■",
    )
    assert not targets(r, "Theorem 2.")


def test_ambiguous_same_scope_labels_abstain():
    a, r, _ = result(
        "Lemma 1. The first section states a boundedness property.",
        "Lemma 1. Another statement has reused the same label.",
        "Theorem 2. A result requiring disambiguation is stated.",
        "Proof. By Lemma 1, the assertion follows. ■",
    )
    assert not targets(r, "Theorem 2.")
    assert any(d["kind"] == "ambiguous_reference" for d in a["diagnostics"])


def test_appendix_scopes_resolve_repeated_local_labels():
    _, r, _ = result(
        "A Appendix about bounded sequences",
        "Lemma 1. The appendix A sequence is bounded above.",
        "B Appendix about positive sequences",
        "Lemma 1. The appendix B sequence is positive.",
        "Theorem 2. The appendix B assertion follows.",
        "Proof. By Lemma 1, the appendix B assertion follows. ■",
    )
    assert targets(r, "Theorem 2.") == ["Lemma 1. The appendix B sequence is positive."]


def test_colon_appendices_and_adjacent_proofs_keep_reused_labels_distinct():
    a, r, _ = result(
        "Appendix C: Gaussian estimation",
        "1. Conventional Gaussian measurements",
        "Lemma 5. Gaussian conditioning determines the covariance of the first estimator.",
        "Proof. The Schur complement gives the covariance. QED.",
        "Appendix D: Quantum character estimates",
        "Lemma 5. Weyl characters have approximately orthogonal feature amplitudes.",
        "Proof. The Fourier transform bounds the off-diagonal terms. QED.",
        "Lemma 5. Another estimate bounds the nonzero Fourier coefficients.",
        "Proof. Parseval gives the required normalization. QED.",
    )
    assert [u["scope"] for u in a["units"] if u["role"] == "lemma"] == ["C", "D", "D"]
    nodes = {n.key: n for n in r.nodes}
    links = [
        (nodes[e.source_key].anchors[0].passage_id, nodes[e.target_key].anchors[0].passage_id)
        for e in r.edges
        if e.type == "proved_by"
    ]
    assert links == [("p2", "p3"), ("p5", "p6"), ("p7", "p8")]


def test_a_later_local_label_cannot_capture_an_ambiguous_cross_appendix_reference():
    _, r, _ = result(
        "Appendix C: Gaussian estimates",
        "Lemma 11. Gaussian conditioning determines the covariance.",
        "Appendix D: Bounds in the Weyl basis",
        "Theorem 6. The procedure is effective.",
        "Proof. By Lemma 11, we can find the relevant covariance. QED.",
        "Lemma 11. A different inequality bounds a distributional tail.",
    )
    assert targets(r, "Theorem 6.") == []


def test_compact_appendix_equations_and_explicit_definition_use():
    assert references("We use the following definitions and equations.") == []
    _, r, _ = result(
        "Appendix D: Gaussian estimates",
        "Definition 14. A bounded observation has finite variance.",
        "a = b + c (D54)",
        "Lemma 2. A bounded observation, as in Definition 14, admits a stable estimate.",
        "Proof. Using Eq. (D54), we obtain the estimate. QED.",
    )
    by_key = {n.key: n.type.value for n in r.nodes}
    assert {(by_key[e.source_key], by_key[e.target_key]) for e in r.edges if e.type == "requires"} == {
        ("lemma", "concept"),
        ("proof", "mathematical_relation"),
    }


@pytest.mark.parametrize(("repeated", "linked"), [(" as in Theorem 24", True), ("", False)])
def test_joint_lead_in_requires_corroboration_to_recover_a_wrong_result_type(repeated, linked):
    _, r, _ = result(
        "Appendix D: Local measurement bounds",
        "Lemma 24. Every admissible measurement satisfies the stated lower bound.",
        "Theorem D.27. An explicit protocol attains the upper bound.",
        "Putting together Theorems 24 and D.27 leads us to the following fact.",
        f"Corollary 28. In the setting{repeated}, the two bounds match.",
    )
    step = next((n for n in r.nodes if n.type == "derivation"), None)
    assert bool(step) == linked
    if linked:
        edges = [e for e in r.edges if e.source_key == step.key]
        assert len(edges) == 2
        corrected = next(e for e in edges if e.rationale.startswith("Inferred input"))
        assert [a.passage_id for a in corrected.anchors] == ["p3", "p4", "p1"]
        assert any(e.type == "derived_from" and e.target_key == step.key for e in r.edges)


def test_next_result_lead_in_is_not_a_premise_of_the_preceding_proof():
    _, r, _ = result(
        "Appendix E: Resource separations",
        "Theorem E.13. A depth restriction gives the lower bound.",
        "Lemma 18. A finite-depth construction attains the upper bound.",
        "Proof. Start from the vacuum state and apply the controlled displacement.",
        "Finally, by combining Lemma 18 with Theorem E.13, we obtain the full separation.",
        "Corollary 19. The unrestricted class has an advantage over the restricted class.",
    )
    assert targets(r, "Lemma 18.") == []
    step = next(n for n in r.nodes if n.type == "derivation")
    assert len([e for e in r.edges if e.source_key == step.key and e.type == "requires"]) == 2


def test_prose_after_a_complete_definition_cannot_attach_a_premise_to_it():
    _, r, _ = result(
        "Lemma 1. Every expectation is bounded by the maximal eigenvalue.",
        "Definition 2. The response is the expectation of a fixed observable.",
        "For a different example, by Lemma 1 the estimator has bounded expectation.",
    )
    definition = next(n for n in r.nodes if n.type == "concept")
    assert not any(e.source_key == definition.key for e in r.edges)


def test_repeated_theorem_connects_its_early_statement_to_a_late_proof():
    statement = "Theorem 1.2. Every trajectory of the finite system has a bounded score."
    _, r, _ = result(
        "1 Main results",
        statement,
        "Lemma 2.1. A uniform upper bound applies to each term.",
        "4 Separate construction",
        statement,
        "4.1 Completing the construction",
        "Proof of Theorem 1.2. Apply Lemma 2.1 to each term of the trajectory. QED.",
    )
    (theorem,) = [n for n in r.nodes if n.type == "theorem"]
    assert [anchor.passage_id for anchor in theorem.anchors] == ["p1", "p4"]
    assert targets(r, "Theorem 1.2.") == ["Lemma 2.1. A uniform upper bound applies to each term."]
    assert any(
        e.source_key == theorem.key and e.type == "proved_by" and e.anchors[0].passage_id == "p6"
        for e in r.edges
    )


def test_distinct_statements_with_the_same_label_do_not_share_a_proof():
    a, r, _ = result(
        "1 Main results",
        "Theorem 2. Every trajectory of the finite system has a bounded score.",
        "4 A separate construction",
        "Theorem 2. Every trajectory of the finite system has an unbounded score.",
        "Proof of Theorem 2. The explicit construction establishes the conclusion. QED.",
    )
    assert len([n for n in r.nodes if n.type == "theorem"]) == 2
    assert not any(e.type == "proved_by" for e in r.edges)
    assert any(d["kind"] == "ambiguous_reference" for d in a["diagnostics"])


@pytest.mark.parametrize(
    "locator,proposes_proof",
    [
        ("We prove Theorem 2 in Appendix D.", True),
        ("Theorem 2, proved in Appendix D, has an application.", True),
        ("We give a sketch of Theorem 2 in Appendix D.", False),
        ("We do not prove Theorem 2 in Appendix D.", False),
    ],
)
def test_explicit_appendix_proof_location_with_restatement(locator, proposes_proof):
    statement = "Theorem 2. Every trajectory of the finite system has a bounded score."
    _, r, _ = result(
        "1 Main results",
        locator,
        statement,
        "References",
        "D Bounds from the construction",
        statement,
        "Choose a finite partition of the state space and apply the bound to each part separately.",
    )
    links = [e for e in r.edges if e.type == "proved_by"]
    assert bool(links) == proposes_proof
    if links:
        assert [anchor.passage_id for anchor in links[0].anchors] == ["p1", "p4", "p6"]


def test_explicit_specialization_connects_the_named_conclusions_jointly():
    _, r, _ = result(
        "Theorem 1. The first advertised space bound holds at the stated ratio.",
        "Theorem 2. The second advertised space bound holds at the stated ratio.",
        "Lemma 3. The finite-system construction bounds the quantum space.",
        "Lemma 4. The communication argument bounds the classical space.",
        "A Calculations for the main results",
        "We specialize Lemma 3 and Lemma 4 to prove Theorem 1 and Theorem 2.",
    )
    (step,) = [n for n in r.nodes if n.type == "derivation"]
    by_key = {n.key: n.type for n in r.nodes}
    assert sorted(
        by_key[e.source_key] for e in r.edges if e.target_key == step.key and e.type == "derived_from"
    ) == ["theorem", "theorem"]
    assert sorted(
        by_key[e.target_key] for e in r.edges if e.source_key == step.key and e.type == "requires"
    ) == ["lemma", "lemma"]


@pytest.mark.parametrize(
    ("pointer", "second_topic", "inferred"),
    [
        (
            "Combining the intermediate bounds gives the headline results Theorems 1.1 and 1.2. We present these calculations in Appendix A.",
            "weighted membership",
            True,
        ),
        (
            "The appendix discusses related bounds. See Appendix A for background.",
            "weighted membership",
            False,
        ),
        (
            "Combining the intermediate bounds does not give the headline results Theorems 1.1 and 1.2. We present these calculations in Appendix A.",
            "weighted membership",
            False,
        ),
        (
            "Combining the intermediate bounds gives the headline results Theorems 1.1 and 1.2. We present these calculations in Appendix A.",
            "membership",
            False,
        ),
    ],
)
def test_calculation_links_need_a_locator_unique_topics_and_proof_evidence(pointer, second_topic, inferred):
    _, graph, p = result(
        "1 Main results",
        "Theorem 1.1 (Bounds for membership). The algorithm has two resource guarantees.",
        "• The procedure uses a single pass.",
        "• The memory usage is bounded.",
        "Theorem 1.2 (Bounds for weighted membership). The algorithm has two resource guarantees.",
        "• The weighted procedure uses a single pass.",
        "• The weighted memory usage is bounded.",
        "Lemma 3. The partition theorem supplies a common counting inequality.",
        pointer,
        "A Calculations for the main results",
        "Theorem A.1. For membership, the algorithm has two resource guarantees.",
        "1. The procedure uses a single pass.",
        "2. The memory usage is bounded.",
        "Proof. By Lemma 3, both resource guarantees follow. QED.",
        f"Theorem A.2. For {second_topic}, the algorithm has two resource guarantees.",
        "1. The procedure uses a single pass.",
        "2. The memory usage is bounded.",
        "Proof. By Lemma 3, both resource guarantees follow. QED.",
    )
    inferred_edges = [edge for edge in graph.edges if edge.rationale.startswith("Inferred across passages")]
    if not inferred:
        assert not inferred_edges
        return
    names = {
        node.key: node.original_statement.split()[1].rstrip(".")
        for node in graph.nodes
        if node.type == "theorem"
    }
    assert {(names[edge.source_key], names[edge.target_key]) for edge in inferred_edges} == {
        ("1.1", "A.1"),
        ("1.2", "A.2"),
    }
    assert all(
        edge.type == "derived_from" and len({anchor.passage_id for anchor in edge.anchors}) >= 7
        for edge in inferred_edges
    )
    assert all(
        edge.anchors[0].quote == pointer and edge.anchors[1].passage_id == p[9]["id"]
        for edge in inferred_edges
    )


def test_numbered_claims_are_proved_and_can_jointly_bound_a_quantity():
    _, r, _ = result(
        "Claim 4.1. The initialization failure probability is small.",
        "Proof. Apply the direct estimate for initialization. QED.",
        "Claim 4.2. The decoding failure probability is small.",
        "Proof. Apply the direct estimate for decoding. QED.",
        "Theorem 5. The algorithm succeeds with high probability.",
        "Proof. Claim 4.1 and Claim 4.2 bound the total failure probability. QED.",
    )
    assert len([e for e in r.edges if e.type == "proved_by"]) == 3
    assert targets(r, "Theorem 5.") == [
        "Claim 4.1. The initialization failure probability is small.",
        "Claim 4.2. The decoding failure probability is small.",
    ]


def test_bibliography_entries_end_a_proof_when_pdf_loses_heading():
    p = passages(
        "Theorem 1. Every trajectory stays in a bounded region.",
        "Proof. Every update lies in a fixed compact region by construction.",
        "[XYZ26] Example Authors. First reference, 2026.",
        "[ZZZ26] Example Authors. Second reference, 2026.",
        "A Deferred estimates",
    )
    units, _ = structural_units(p)
    assert [u.role for u in units] == ["theorem", "proof", "bibliography", "bibliography", "section"]
    assert units[1].text == p[1]["text"]


def test_joint_premises_are_preserved_without_pairwise_sufficiency():
    _, r, _ = result(
        "Lemma 1. The sequence is increasing.",
        "Lemma 2. The sequence is bounded above.",
        "Theorem 3. The sequence converges.",
        "Proof. Combining Lemmas 1 and 2, the claim follows. ■",
    )
    assert len(targets(r, "Theorem 3.")) == 2
    assert not any(e.type == "derived_from" for e in r.edges)


def test_conditional_hypothesis_stays_unproved_and_condition_excludes_conclusion():
    a, r, _ = result(
        "Conjecture 1 (Anderson transition). A delocalized phase exists above dimension two.",
        "Corollary 2. Assuming the Anderson transition occurs at d >= 3, the graph family exhibits a speedup.",
    )
    hypothesis = next(n for n in r.nodes if n.type == "hypothesis")
    cor = next(n for n in r.nodes if n.type == "corollary")
    assert (
        hypothesis.interpretation == "hypothesis" and hypothesis.evaluations.scientific_validity == "unknown"
    )
    assert "speedup" not in cor.conditions and cor.conditions.endswith("d >= 3")
    assert any(d["kind"] == "conditional_statement" for d in a["diagnostics"])
    assert targets(r, "Corollary 2.") == [
        "Conjecture 1 (Anderson transition). A delocalized phase exists above dimension two."
    ]
    inferred_edges = [e for e in r.edges if e.source_key == cor.key and e.type == "requires"]
    assert inferred_edges and "Inferred named-result dependency" in inferred_edges[0].rationale


def test_result_statement_does_not_absorb_following_discussion():
    p = passages(
        "Corollary 1. A conditional result holds in the specified regime.",
        "This result follows from a separate argument discussed below.",
        "We now discuss a distinct possible extension.",
    )
    units, _ = structural_units(p)
    assert next(u for u in units if u.role == "corollary").text == p[0]["text"]


def test_equation_child_does_not_interrupt_its_proof():
    _, r, _ = result(
        "Theorem 1. The explicit equation establishes the bound.",
        "Proof. We first derive a suitable equation.",
        "a = b + c (7)",
        "Using Equation 7, the desired claim follows. ■",
    )
    assert any(n.type == "mathematical_relation" for n in r.nodes)
    assert targets(r, "Theorem 1.") == ["a = b + c (7)"]


def test_math_gap_is_reported_instead_of_reconstructed():
    a, r, _ = result("Lemma 1. The gap satisfies Delta >= exp for a sufficiently large parameter.")
    assert any(d["kind"] == "math_text_gap" for d in a["diagnostics"])
    assert "exp for" in r.nodes[0].statement


def test_bm25_is_scoped_and_does_not_mutate_graph(tmp_path):
    cache = AnalysisCache(tmp_path / "cache.sqlite")
    p = passages("Lemma 1. The spectral gap determines the evolution timescale.")
    a, info = cache.get_or_build("one", lambda: analyze(p))
    before = json.dumps(a["extraction"], sort_keys=True)
    cache.get_or_build(
        "two", lambda: analyze(passages("Lemma 1. A different document also discusses the spectral gap."))
    )
    hits = cache.search("one", "spectral gap")
    assert hits and all(h["entry_key"] == "one" for h in hits)
    assert json.dumps(cache.get_or_build("one", lambda: None)[0]["extraction"], sort_keys=True) == before
    assert cache.search("one", '" OR * ; DROP TABLE chunks; --') == []


def test_cache_hit_deleted_cache_rebuild_and_model_version_fingerprint(tmp_path, monkeypatch):
    p = passages("Lemma 1. The sequence is bounded above.")
    cache = AnalysisCache(tmp_path / "cache.sqlite")
    calls = []

    def build():
        calls.append(1)
        return analyze(p)

    key = fingerprint(p, "auto")
    a, cold = cache.get_or_build(key, build)
    b, warm = cache.get_or_build(key, build)
    assert not cold["hit"] and warm["hit"] and len(calls) == 1 and a == b
    cache.path.unlink()
    rebuilt, _ = cache.get_or_build(key, build)
    assert rebuilt["extraction"] == a["extraction"] and len(calls) == 2
    monkeypatch.setattr(
        "backend.extraction.pipeline.identity", lambda: {**identity(), "model_version": "other"}
    )
    assert fingerprint(p, "auto") != key


def test_cache_payload_damage_is_rebuilt_without_canonical_database_changes(tmp_path):
    cache = AnalysisCache(tmp_path / "cache.sqlite")
    p = passages("Lemma 1. The bounded sequence has finite terms.")
    a, _ = cache.get_or_build("one", lambda: analyze(p))
    with sqlite3.connect(cache.path) as db:
        db.execute("UPDATE entries SET payload='broken' WHERE key='one'")
    b, info = cache.get_or_build("one", lambda: analyze(p))
    assert not info["hit"] and b["extraction"] == a["extraction"]
    assert len(cache.search("one", "sequence")) == 1


def test_analysis_preview_and_search_do_not_create_scientific_proposals(tmp_path):
    app = create_app(tmp_path / "workspace")
    client = TestClient(app)
    doc = client.post("/api/demo").json()
    before = client.get("/api/export").json()["tables"]
    a = client.get(f"/api/documents/{doc['id']}/analysis")
    assert a.status_code == 200, a.text
    assert a.json()["nlp"]["model"] == "en_core_web_sm" and not a.json()["cache"]["hit"]
    b = client.get(f"/api/documents/{doc['id']}/analysis")
    assert b.json()["cache"]["hit"]
    hits = client.get(f"/api/documents/{doc['id']}/analysis/search?q=Bell%20inequality").json()["results"]
    assert hits
    assert client.get("/api/export").json()["tables"] == before


def test_extraction_persists_manifest_and_diagnostics_in_audit_history(tmp_path):
    client = TestClient(create_app(tmp_path / "workspace"))
    doc = client.post("/api/demo").json()
    r = client.post(f"/api/documents/{doc['id']}/extract", json={})
    assert r.status_code == 200, r.text
    run = client.get(f"/api/documents/{doc['id']}/runs").json()[0]
    assert (
        run["config"]["analysis"]["manifest"]
        and run["config"]["analysis"]["nlp"]["model"] == "en_core_web_sm"
    )
    assert run["config"]["analysis"]["manifest"][0]["parts"][0]["passage_id"]


def test_circular_proof_paths_are_flagged_but_experimental_evidence_is_not():
    a, r, _ = result(
        "Lemma 1. The first statement holds.",
        "Proof. By Lemma 2, the result follows. QED.",
        "Lemma 2. The second statement holds.",
        "Proof. By Lemma 1, the result follows. QED.",
    )
    assert any(d["kind"] == "dependency_cycle" for d in a["diagnostics"])
    a, r, _ = result(
        "We perform a controlled optical experiment and observe a reproducible increase in detector counts."
    )
    assert any(e.type == "tested_by" for e in r.edges)
    assert not any(d["kind"] == "dependency_cycle" for d in a["diagnostics"])


def test_relative_context_does_not_borrow_an_unrelated_cue():
    a, r, _ = result(
        "Lemma 1. The first statement holds.",
        "Lemma 2. The second statement holds.",
        "Proof. We use a different construction and discuss the previous lemma for context. QED.",
    )
    assert not targets(r, "Lemma 2.")


def test_source_content_and_profile_invalidate_analysis_cache():
    p = passages("Lemma 1. The sequence remains bounded above.")
    changed = [{**p[0], "text": p[0]["text"] + " Assume positivity."}]
    assert fingerprint(p, "auto") != fingerprint(changed, "auto")
    assert fingerprint(p, "auto") != fingerprint(p, "experimental")


def test_damaged_cache_file_fails_actionably_without_deleting_it(tmp_path):
    path = tmp_path / "cache.sqlite"
    path.write_bytes(b"not a sqlite database")
    with pytest.raises(ValueError, match="disposable cache"):
        AnalysisCache(path).get_or_build("one", lambda: None)
    assert path.read_bytes() == b"not a sqlite database"


def test_formalization_headers_connect_main_theorems_and_reject_hedges():
    _, r, _ = result(
        "1 Main results",
        "Theorem 1 (Solving linear systems; formalized in Theorem F.3). A quantum speedup exists.",
        "Theorem 7 (Oracle sketching; formalized in Theorems D.16 and D.23). Sketching reduces space.",
        "Theorem 8 (Efficient readout; formalized in Lemma F.16 and Theorems F.13 and F.23). Readout is fast.",
        "Theorem 10 (Speculative note; see also Theorem F.3). Contextual mention only.",
        "Theorem 11 (Negative note; not proved in Theorem F.3). Negated mention only.",
        "Appendix D: Sketching",
        "Theorem D.16. Formal first sketching bound.",
        "Theorem D.23. Formal second sketching bound.",
        "Appendix F: Main proofs",
        "Theorem F.3. Formal linear systems statement.",
        "Theorem F.13. Formal readout theorem.",
        "Lemma F.16. Formal readout lemma.",
        "Theorem F.23. Formal projection theorem.",
    )
    nodes = {n.key: n for n in r.nodes}
    derived = {
        (
            nodes[e.source_key].statement.split("(")[0].strip(),
            nodes[e.target_key].statement.split(". ")[0].strip(),
        )
        for e in r.edges
        if e.type == "derived_from"
    }
    assert ("Theorem 1", "Theorem F.3") in derived
    assert ("Theorem 7", "Theorem D.16") in derived
    assert ("Theorem 7", "Theorem D.23") in derived
    assert ("Theorem 8", "Lemma F.16") in derived
    assert ("Theorem 8", "Theorem F.13") in derived
    assert ("Theorem 8", "Theorem F.23") in derived
    assert not any(src in ("Theorem 10", "Theorem 11") for src, _ in derived)


def test_implications_anaphora_and_together_with_composition():
    _, r, _ = result(
        "Appendix F: Detailed proofs",
        "Theorem F.3. Formal linear systems theorem.",
        "Theorem F.4. Formal dynamic linear systems theorem.",
        "Theorem F.5. Quantum algorithm guarantee for linear systems.",
        "Theorem F.21. Non-dynamic dimension reduction theorem.",
        "Theorem F.23. Quantum algorithm guarantee for projection.",
        "Theorem F.26. Classical hardness lower bound for dimension reduction.",
        "Proof of Theorem F.26. By standard reduction, hardness holds. This completes the proof of Theorem F.26. ■",
        "Together with the quantum algorithm result Theorem F.23, this proves the quantum advantage claim in non-dynamic dimension reduction (Theorem F.21).",
        "We note that Theorem F.5 immediately implies the quantum algorithm part of Theorem F.3 by definition. It also proves the quantum algorithm part of Theorem F.4.",
    )
    nodes = {n.key: n for n in r.nodes}
    derived = {
        (nodes[e.source_key].statement.split(". ")[0], nodes[e.target_key].statement.split(". ")[0])
        for e in r.edges
        if e.type == "derived_from"
    }
    assert ("Theorem F.3", "Theorem F.5") in derived
    assert ("Theorem F.4", "Theorem F.5") in derived
    assert ("Theorem F.21", "Theorem F.23") in derived
    assert ("Theorem F.21", "Theorem F.26") in derived


def test_plural_proof_heading_and_proof_premise_cues():
    _, r, _ = result(
        "Appendix E: Lower bounds",
        "Theorem E.26. First sample-space lower bound.",
        "Theorem E.27. Second sample-space lower bound.",
        "Lemma E.28. Distributional sample-space lower bound.",
        "Lemma E.29. Learning XOR lemma.",
        "Lemma E.42. Itemized helper bound.",
        "Theorem D.23. Auxiliary sketching statement.",
        "Proof of Theorems E.26 and E.27. We will make use of the distributional sample-space lower bound (Lemma E.28), the learning XOR lemma (Lemma E.29). The transition bound holds via Lemma E.42 and follows directly from Items 1 and 6 of Theorem D.23. In Theorem D.23, we have shown convexity. QED.",
    )
    nodes = {n.key: n for n in r.nodes}
    proved_goals = {nodes[e.source_key].statement.split(". ")[0] for e in r.edges if e.type == "proved_by"}
    assert proved_goals == {"Theorem E.26", "Theorem E.27"}
    t26 = next(n for n in r.nodes if n.statement.startswith("Theorem E.26"))
    proof = next(nodes[e.target_key] for e in r.edges if e.source_key == t26.key and e.type == "proved_by")
    deps = {
        nodes[e.target_key].statement.split(". ")[0]
        for e in r.edges
        if e.source_key == proof.key and e.type == "requires"
    }
    assert deps == {"Lemma E.28", "Lemma E.29", "Lemma E.42", "Theorem D.23"}


def test_toc_revtex_sections_and_proof_steps_preserve_scopes_and_proofs():
    a, r, _ = result(
        "I. INTRODUCTION",
        "A Calculations for the headline theorems 35",
        "A. Experimental setup and problem statement",
        "Lemma 2.1. First main-body Gaussian bound.",
        "Theorem 3. Main estimation guarantee.",
        "Proof. Start with an algorithm step.",
        "7 Lift each cell to the refinement set.",
        "1. For Q in Q, the degree is bounded. Hence",
        "Applying Lemma 2.1 yields the claim. QED.",
        "Appendix A: Formal proofs",
        "Lemma 2.1. First appendix-scoped estimate.",
    )
    lemmas = [u for u in a["units"] if u["role"] == "lemma"]
    assert [u["scope"] for u in lemmas] == ["main", "A"]
    assert "Main estimation guarantee" in targets(r, "Theorem 3.") or targets(r, "Theorem 3.") == [
        "Lemma 2.1. First main-body Gaussian bound."
    ]


def test_inline_parenthetical_invocation_does_not_duplicate_result_node():
    _, r, _ = result(
        "Appendix E: Hardness",
        "Lemma E.16. Variant of Vazirani's lemma in min-entropy.",
        "Theorem E.17. Main hardness theorem.",
        "Proof of Theorem E.17. Lemma E.16 (taking m = |I|) then implies that the bias is small. QED.",
    )
    e16_nodes = [n for n in r.nodes if n.statement.startswith("Lemma E.16")]
    assert len(e16_nodes) == 1
    assert targets(r, "Theorem E.17.") == ["Lemma E.16. Variant of Vazirani's lemma in min-entropy."]


def test_informal_reverse_formal_appendix_pointers_and_prose_proofs():
    _, r, _ = result(
        "Theorem 1.1 (Informal; see also Theorem 3.9, Corollary 5.5). First informal result.",
        "Theorem G.1 (Theorem 2, Exponential advantage). Restated result.",
        "Theorem G.5 (Superpolynomial advantage). Second informal result.",
        "Theorem 2 (Exponential advantage of quantum probes). Formal version of G.1.",
        "Theorem 3.9. First walk speedup.",
        "Corollary 5.5. Second walk speedup.",
        "Lemma 2. Normal mode decomposition bound.",
        "Theorem 1 (Sensing with squeezing). Main sensing theorem.",
        "The full proof of Theorem 1 is given in the Appendix; see Corollary 16 for parity and Corollary 21 for testing.",
        "Proposition C.1 (Adapted from [Jer26, Proposition 3.7]). External result must stay unlinked.",
        "Corollary 16 (CV Learning Parity). First corollary.",
        "Proof. Thanks to Lemma 2, the parity bound holds. QED.",
        "Corollary 17 (Phase estimation, formal version of Theorem G.5). Reverse formal statement.",
        "Corollary 21 (CV Hypothesis Testing). Second corollary.",
        "Theorem 4. Estimator theorem without explicit Proof header.",
        "We prove Theorem 4 for the estimator in Eq. (10). Applying Lemma 2 establishes the error bound across all modes and bins.",
    )
    nodes = {n.key: n for n in r.nodes}
    derived = {
        (
            nodes[e.source_key].statement.split("(")[0].strip().split(".")[0],
            nodes[e.target_key].statement.split("(")[0].strip().split(".")[0],
        )
        for e in r.edges
        if e.type == "derived_from"
    }
    assert ("Theorem 1.1", "Theorem 3") in derived or any(
        nodes[e.source_key].statement.startswith("Theorem 1.1")
        and nodes[e.target_key].statement.startswith("Theorem 3.9")
        for e in r.edges
        if e.type == "derived_from"
    )
    assert any(
        nodes[e.source_key].statement.startswith("Theorem 1.1")
        and nodes[e.target_key].statement.startswith("Corollary 5.5")
        for e in r.edges
        if e.type == "derived_from"
    )
    assert any(
        nodes[e.source_key].statement.startswith("Theorem G.1")
        and nodes[e.target_key].statement.startswith("Theorem 2 ")
        for e in r.edges
        if e.type == "derived_from"
    )
    assert any(
        nodes[e.source_key].statement.startswith("Theorem G.5")
        and nodes[e.target_key].statement.startswith("Corollary 17")
        for e in r.edges
        if e.type == "derived_from"
    )
    assert any(
        nodes[e.source_key].statement.startswith("Theorem 1 ")
        and nodes[e.target_key].statement.startswith("Corollary 16")
        for e in r.edges
        if e.type == "derived_from"
    )
    assert any(
        nodes[e.source_key].statement.startswith("Theorem 1 ")
        and nodes[e.target_key].statement.startswith("Corollary 21")
        for e in r.edges
        if e.type == "derived_from"
    )
    assert not any(nodes[e.source_key].statement.startswith("Proposition C.1") for e in r.edges)
    assert targets(r, "Corollary 16") == ["Lemma 2. Normal mode decomposition bound."]
    assert targets(r, "Theorem 4.") == ["Lemma 2. Normal mode decomposition bound."]


def test_proof_implication_and_hypothesis_cues():
    _, r, _ = result(
        "Lemma D.4. Trace distance bound.",
        "Lemma D.9. Polynomial threshold bound.",
        "Theorem D.5. Main concentration theorem.",
        "Proof of Theorem D.5. In particular, Lemma D.9 implies small degree. Lemma D.4 and the operational meaning then implies convergence. Moreover, as in Lemma D.9, the error stays bounded. The hypotheses of Lemma D.4 hold. QED.",
    )
    deps = set(targets(r, "Theorem D.5."))
    assert deps == {"Lemma D.4. Trace distance bound.", "Lemma D.9. Polynomial threshold bound."}


def test_synthesis_combination_roadmap_avoids_proof_lemma_cycle():
    a, r, _ = result(
        "Appendix D: Sketching",
        "Theorem D.23. Block encodings bound.",
        "Appendix F: Applications",
        "Theorem F.5. Linear systems solver speedup.",
        "Lemma F.6 (Quantum linear system solver [94]). Let V be a solver unitary.",
        "In particular, we combine Lemma F.6 with Theorem D.23 to prove Theorem F.5.",
        "Proof of Theorem F.5. Lemma F.6 states that V approximates the solution. QED.",
    )
    assert not any(d["kind"] == "dependency_cycle" for d in a["diagnostics"])
    f5 = next(n for n in r.nodes if n.statement.startswith("Theorem F.5"))
    step = next(n for n in r.nodes if n.type == "derivation")
    nodes = {n.key: n for n in r.nodes}
    assert any(
        e.source_key == f5.key and e.target_key == step.key and e.type == "derived_from" for e in r.edges
    )
    step_reqs = {
        nodes[e.target_key].statement.split("(")[0].strip().split(".")[0]
        for e in r.edges
        if e.source_key == step.key and e.type == "requires"
    }
    assert "Lemma F" in "".join(step_reqs) or any(
        nodes[e.target_key].statement.startswith("Lemma F.6")
        for e in r.edges
        if e.source_key == step.key and e.type == "requires"
    )


def test_stub_proof_heading_deduplication_sentence_chunks_and_proving_composition():
    _, r, _ = result(
        "Appendix E: Lower bounds",
        "Theorem E.2. Space lower bound.",
        "Proof of Theorem E.2 Finally, we are ready to prove Theorem E.2.",
        "Proof of Theorem E.2. Let L be any randomized algorithm. The bound follows directly. QED.",
        "Appendix F: Dimension reduction",
        "Theorem F.22. Dynamic dimension reduction separation.",
        "Theorem F.23. Quantum projection algorithm.",
        "Theorem F.25. Classical hardness bound for projection.",
        "Proof of Theorem F.25. Reducing from communication complexity, proving Theorem F.25. ■",
        "Together with the quantum algorithm result Theorem F.23, this proves the claim in Theorem F.22.",
    )
    e2 = next(n for n in r.nodes if n.statement.startswith("Theorem E.2"))
    assert len([e for e in r.edges if e.source_key == e2.key and e.type == "proved_by"]) == 1
    f22 = next(n for n in r.nodes if n.statement.startswith("Theorem F.22"))
    nodes = {n.key: n for n in r.nodes}
    f22_deps = {
        nodes[e.target_key].statement.split(". ")[0]
        for e in r.edges
        if e.source_key == f22.key and e.type == "derived_from"
    }
    assert "Theorem F.23" in f22_deps and "Theorem F.25" in f22_deps

    long_proof = (
        "Proof of Theorem E.2. " + ("First sentence has a detailed bound. " * 45) + "Last sentence. QED."
    )
    units, _ = structural_units(passages(long_proof))
    chunks = retrieval_chunks(units, max_chars=500)
    assert len(chunks) > 2
    assert all(c["text"].endswith(("bound.", "QED.")) for c in chunks)


def test_math_results_prioritized_over_definitions_near_node_cap():
    items = [f"Definition {i}. Auxiliary notation symbol number {i} is fixed." for i in range(1, 206)]
    items.extend(
        [
            "Lemma 900. Important final appendix lemma bound.",
            "Theorem 901. Final headline theorem conclusion.",
            "Proof of Theorem 901. By Lemma 900, the conclusion follows. QED.",
        ]
    )
    a, r, _ = result(*items)
    assert len(r.nodes) == 200
    assert any(n.statement.startswith("Theorem 901") for n in r.nodes)
    assert any(n.statement.startswith("Lemma 900") for n in r.nodes)
    assert any(d["kind"] == "node_cap" for d in a["diagnostics"])


def test_unique_alias_promoted_and_ambiguous_or_negated_alias_abstain():
    _, r, _ = result(
        "Theorem 3.5 (Kotowski–Virág). Correlations decay radially above threshold.",
        "Theorem 4.1 (Generic Bound). First generic statement.",
        "Theorem 4.2 (Generic Bound). Second generic statement.",
        "Theorem 5.0. Target theorem.",
        "Proof. By the Kotowski-Virag theorem, decay holds. We do not use the Kotowski-Virag theorem elsewhere. Unlike the Generic Bound, decay works here. Using the Generic Bound gives nothing unique. QED.",
    )
    assert targets(r, "Theorem 5.0.") == [
        "Theorem 3.5 (Kotowski–Virág). Correlations decay radially above threshold."
    ]
