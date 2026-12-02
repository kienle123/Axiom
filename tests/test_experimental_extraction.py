"""Domain-general tests and multi-discipline benchmark for offline experimental extraction (exp-nlp-v2)."""

from pathlib import Path

import pytest

from backend.core.models import Extraction
from backend.core.parsing import parse_pdf
from backend.extraction.chunking import structural_units
from backend.extraction.experimental import (
    classify_experimental_sentence,
    extract_acronyms,
    extract_clause_relations,
    extract_figure_refs,
    extract_quantities,
    fold_with_map,
    map_span,
    quantities_equivalent,
    subfigure_span,
)
from backend.extraction.local_nlp import decompose_facets
from backend.extraction.pipeline import analyze
from backend.extraction.providers import validate_provenance
from backend.retrieval.doc_graph import DocumentGraph
from backend.retrieval.semantic_retrieval import offline_support_evidence


def _passages(*texts: str) -> list[dict]:
    return [{"id": f"p{i}", "page": i + 1, "text": s} for i, s in enumerate(texts)]


def test_no_hensen_overfitting_literals_in_core_rules():
    """Ensure Bell/Hensen-specific literals are stripped from core experimental & facet rules."""
    banned = [
        "topografische",
        "kadaster",
        "bell test",
        "local realist",
        "entanglement swapping",
        "defect centre",
        "event-ready",
        "loophole",
        "two-photon interference",
        "arbitrary memory",
        "fair-sampling",
        "complete analysis",
    ]
    paths = [
        *sorted(Path("backend/extraction/experimental").glob("*.py")),
        Path("backend/extraction/local_nlp.py"),
        Path("backend/extraction/config.toml"),
    ]
    assert paths and len(paths) >= 3
    for path in paths:
        src = path.read_text(encoding="utf-8").lower()
        for literal in banned:
            assert literal not in src, f"Found paper-specific literal {literal!r} in {path}"


def test_ligature_folding_preserves_exact_original_offsets():
    raw = "We \ufb01nd that the readout \ufb01delity is su\ufb03ciently high."
    folded, offsets = fold_with_map(raw)
    assert "find" in folded and "fidelity" in folded and "sufficiently" in folded
    idx = folded.index("fidelity")
    o_start, o_end = map_span(offsets, idx, idx + len("fidelity"))
    assert raw[o_start:o_end] == "\ufb01delity"


def test_si_quantity_canonicalization_and_uncertainty_formats():
    q_km = extract_quantities("Spins separated by 1.3 km.")[0]
    q_m = extract_quantities("A separation of 1280 m defines the window.")[0]
    q_far = extract_quantities("A separation of 500 m was tested.")[0]
    assert q_km["base_dim"] == "length" and q_km["base_value"] == pytest.approx(1300.0)
    assert quantities_equivalent(q_km, q_m) is True
    assert quantities_equivalent(q_km, q_far) is False

    q_std = extract_quantities("We find S = 2.42 ± 0.20.")[0]
    q_bare = extract_quantities("We find S = 2.42 in the test.")[0]
    q_short = extract_quantities("We find S = 2.42(20).")[0]
    q_round = extract_quantities("We find S = 2.42 ± 0.2.")[0]
    assert q_short["uncertainty"] == "±0.20"
    assert quantities_equivalent(q_std, q_bare) is True
    assert quantities_equivalent(q_std, q_short) is True
    assert quantities_equivalent(q_std, q_round) is True

    q_asym = extract_quantities("Coherence time reaches T1 = 125^{+12}_{-8} µs.")[0]
    assert q_asym["uncertainty"] == "+12/-8"
    assert q_asym["base_dim"] == "time"
    assert q_asym["base_value"] == pytest.approx(1.25e-4)

    q_asym2 = extract_quantities("Relaxation time is 125 +12/-8 µs.")[0]
    assert quantities_equivalent(q_asym, q_asym2) is True

    q_sci = extract_quantities("Binding affinity is (3.2 ± 0.4) × 10^-5 M.")[0]
    q_um = extract_quantities("Binding affinity is 32 ± 4 µM.")[0]
    assert q_sci["base_dim"] == "concentration"
    assert q_sci["base_value"] == pytest.approx(3.2e-5)
    assert quantities_equivalent(q_sci, q_um) is True


def test_schwartz_hearst_acronyms_including_hyphenated():
    units = [
        {
            "id": "u1",
            "role": "paragraph",
            "label": "",
            "page": 1,
            "text": (
                "We evaluate randomized benchmarking (RB) on a superconducting transmon qubit (STQ) "
                "coupled to a nitrogen-vacancy (NV) sensor with a random number generator (RNG)."
            ),
            "parts": [{"passage_id": "p0", "quote": "We evaluate randomized benchmarking (RB)."}],
        }
    ]
    acronyms = {a["acronym"]: a["expansion"] for a in extract_acronyms(units)}
    assert "RB" in acronyms and "randomized benchmarking" in acronyms["RB"].lower()
    assert "STQ" in acronyms
    assert "NV" in acronyms and "nitrogen-vacancy" in acronyms["NV"].lower()
    assert "RNG" in acronyms


def test_figure_table_chunking_and_numbered_bibliography():
    p = _passages(
        "FIG. 1. Experimental setup schematic. (a) Optical layout. (b) Cryostat arrangement.",
        "FIG. 2. Measured coherence results. (a) Decay curves with error",
        "bars of 1.4 ± 0.2 %. (b) Statistical analysis yielding p = 0.039.",
        "Results paragraph citing Fig. 1a and Fig. 2b.",
        "1. Einstein, A., Podolsky, B. & Rosen, N. Quantum description. Phys. Rev. 47, 777 (1935).",
        "2. Bell, J. S. On the Einstein Podolsky Rosen paradox. Physics 1, 195 (1964).",
    )
    p[2]["page"] = p[1]["page"]
    units, _ = structural_units(p)
    roles = [(u.role, u.label) for u in units]
    assert ("figure", "1") in roles and ("figure", "2") in roles
    fig2 = next(u for u in units if u.role == "figure" and u.label == "2")
    assert len(fig2.parts) == 2 and "p = 0.039" in fig2.text
    assert subfigure_span(fig2.text, "b") is not None
    assert len([u for u in units if u.role == "bibliography"]) == 2

    refs = extract_figure_refs("See Fig. 1a, Figs. 2a,b, Extended Data Fig. 3, and Table 1.")
    assert {(r["kind"], r["label"], r["panel"]) for r in refs} == {
        ("figure", "1", "a"),
        ("figure", "2", "a"),
        ("figure", "2", "b"),
        ("figure", "ed3", ""),
        ("table", "1", ""),
    }


def test_local_nlp_emits_all_four_experimental_facet_pillars():
    text = (
        "Using the superconducting cryostat protocol (see 'Gate calibration' in Methods), "
        "we obtain a gate fidelity of 99.42(15)% (Fig. 2b) after dark counts calibration."
    )
    facets = decompose_facets(text)
    kinds = {f["kind"] for f in facets}
    assert {"figure_evidence", "quantity_metric", "method_apparatus", "control_assumption"} <= kinds


def test_spacy_dependency_binds_comparative_clauses_precisely():
    bindings = extract_clause_relations(
        "Our measured coherence time outperforms Model-A while agreeing with Model-B."
    )
    rel_map = dict(bindings)
    assert "contradicts" in rel_map and "Model-A" in rel_map["contradicts"]
    assert "Model-B" not in rel_map["contradicts"]
    assert "supports" in rel_map and "Model-B" in rel_map["supports"]
    assert "Model-A" not in rel_map["supports"]


def test_condensed_matter_multi_experiment_scoping_and_methods_resolution():
    """Held-out Benchmark 1: Superconducting qubits with 2 distinct experiments, Methods pointers, and comparative claims."""
    p = _passages(
        "Abstract",
        "We characterize superconducting transmon qubits (STQ) in a dilution cryostat at 15 mK and demonstrate high-fidelity gates.",
        "1. Coherence measurements",
        "Model-A predicts that surface dielectric loss limits relaxation below 60 µs. Model-B predicts that tantalum electrodes allow relaxation exceeding 100 µs.",
        "FIG. 1. Coherence measurements. (a) Energy relaxation decay curve yielding T1 = 125^{+12}_{-8} µs.",
        "We fabricate tantalum resonators on sapphire substrates using an ultrahigh-vacuum sputtering protocol.",
        "We perform energy relaxation measurements across 120 runs and observe T1 = 125^{+12}_{-8} µs (Fig. 1a). Our measured coherence time outperforms Model-A while agreeing with Model-B.",
        "2. Gate benchmarking",
        "FIG. 2. Randomized benchmarking results. (a) Clifford decay yields gate fidelity 99.42(15)%.",
        "We implement interleaved microwave control pulses tuned via a closed-loop flux bias protocol (see 'Gate calibration' in Methods).",
        "We conduct randomized benchmarking (RB) trials over 500 runs and measure a single-qubit gate fidelity of 99.42(15)% (Fig. 2a).",
        "Methods",
        "Gate calibration. Flux bias pulses are calibrated using Ramsey interferometry at 15 mK with systematic drift corrected every 10 min.",
    )
    analysis = analyze(p, "auto")
    ext = Extraction.model_validate(analysis["extraction"])
    validate_provenance(ext, p)

    assert analysis["experimental"]["active"] is True
    assert analysis["experimental"]["methods_links"] >= 1

    by_key = {n.key: n for n in ext.nodes}
    # Verify comparative sentence bound contradicts -> Model-A and supports -> Model-B without cross-product noise.
    contradicts_targets = [by_key[e.target_key].statement for e in ext.edges if e.type.value == "contradicts"]
    supports_models = [
        by_key[e.target_key].statement
        for e in ext.edges
        if e.type.value == "supports" and by_key[e.target_key].type.value == "model"
    ]
    assert any("Model-A" in s for s in contradicts_targets)
    assert not any("Model-B" in s for s in contradicts_targets)
    assert any("Model-B" in s for s in supports_models)
    assert not any("Model-A" in s for s in supports_models)

    # Verify Methods pointer resolved to a real uses_method edge AND DocumentGraph link.
    methods_edges = [
        e
        for e in ext.edges
        if e.type.value == "uses_method" and "Gate calibration" in by_key[e.target_key].statement
    ]
    assert len(methods_edges) >= 1

    graph = DocumentGraph(
        analysis["units"],
        ext.edges,
        analysis["alias_index"],
        analysis["definition_glossary"],
        node_units=analysis["node_units"],
        acronym_index=analysis["acronym_index"],
        quantity_index=analysis["quantity_index"],
    )
    rb_unit = next(
        u["id"] for u in analysis["units"] if "Gate calibration" in u["text"] and "see" in u["text"]
    )
    meth_unit = next(u["id"] for u in analysis["units"] if u["text"].startswith("Gate calibration."))
    ppr = graph.personalized_pagerank({f"u:{rb_unit}": 1.0})
    assert ppr.get(meth_unit, 0.0) > 0.1

    # Verify multi-experiment scoping: RB experiment does NOT hijack the sputtering method from Section 1.
    rb_exp = next(
        (
            n
            for n in ext.nodes
            if n.type.value == "experiment" and "randomized benchmarking" in n.statement.lower()
        ),
        None,
    )
    if rb_exp is not None:
        rb_methods = [
            by_key[e.target_key].statement
            for e in ext.edges
            if e.source_key == rb_exp.key and e.type.value == "uses_method"
        ]
        assert not any("sputtering" in m.lower() for m in rb_methods)


def test_biology_crispr_consolidation_and_methods_pointer():
    """Held-out Benchmark 2: Molecular biology paper with Abstract/Results/Discussion consolidation & Methods resolution."""
    p = _passages(
        "Abstract",
        "We report that CRISPR-Cas9 base editing reduces mutant transcript levels with binding affinity (3.2 ± 0.4) × 10^-5 M and p < 0.001 across 48 samples.",
        "Results",
        "Table 1. Quantitative RT-PCR summary across 48 samples showing affinity 32 ± 4 µM and p < 0.001 relative to sham controls.",
        "We performed quantitative reverse-transcription PCR assays across 48 samples and observed mutant transcript knockdown with affinity 32 ± 4 µM and p < 0.001 (Table 1) (see 'Statistical analysis' in Methods).",
        "A blinded sham control cohort was processed in parallel to rule out off-target toxicity and background noise.",
        "Discussion",
        "Our results demonstrate that CRISPR-Cas9 base editing reduces mutant transcript levels with affinity (3.2 ± 0.4) × 10^-5 M (p < 0.001) across 48 samples.",
        "Methods",
        "Statistical analysis. Two-sided Mann-Whitney U-tests with Bonferroni correction were applied to normalized transcript counts across all 48 samples.",
    )
    analysis = analyze(p, "auto")
    ext = Extraction.model_validate(analysis["extraction"])
    validate_provenance(ext, p)

    assert analysis["experimental"]["active"] is True
    # Duplicate headline finding across Abstract/Results/Discussion consolidated into multi-anchor claim.
    assert analysis["experimental"]["consolidated_claims"] >= 1
    assert any(n.type.value == "experimental_claim" and len(n.anchors) >= 2 for n in ext.nodes)
    # Claim hierarchy populated.
    tiers = set(analysis["experimental"]["node_tiers"].values())
    assert {"headline", "evidence_hub"} <= tiers
    # Methods pointer resolved to explicit uses_method edge.
    assert analysis["experimental"]["methods_links"] >= 1


def test_empirical_ml_benchmark_and_ablation_control():
    """Held-out Benchmark 3: Empirical ML paper with main benchmark, ablation control, and comparative claim."""
    p = _passages(
        "Abstract",
        "We introduce Sparse Routing Attention (SRA) and evaluate it on image classification benchmarks.",
        "1. Main evaluation",
        "Baseline-A predicts dense quadratic attention is required above 91% accuracy. Scaling-Law-B predicts logarithmic error decay with compute.",
        "Table 1. Benchmark accuracy across 1200 samples: SRA achieves 94.2 ± 0.3% versus Baseline-A at 91.8 ± 0.4%.",
        "We perform benchmark evaluation over 1200 samples and achieve 94.2 ± 0.3% accuracy (Table 1). Our architecture surpasses Baseline-A while remaining consistent with Scaling-Law-B.",
        "2. Ablation study",
        "We run an ablation study removing sparse routing to calibrate the contribution of each module and verify systematic variance.",
    )
    analysis = analyze(p, "auto")
    ext = Extraction.model_validate(analysis["extraction"])
    validate_provenance(ext, p)

    assert analysis["experimental"]["active"] is True
    by_key = {n.key: n for n in ext.nodes}
    assert any(a["acronym"] == "SRA" for a in analysis["acronym_index"])
    assert any(
        e.type.value == "contradicts" and "Baseline-A" in by_key[e.target_key].statement for e in ext.edges
    )
    assert any(
        e.type.value == "supports" and "Scaling-Law-B" in by_key[e.target_key].statement for e in ext.edges
    )


def test_mixed_theory_and_experiment_paper_activates_in_auto_profile():
    """Held-out Benchmark 4: Mixed paper with >= 3 formal theorem/lemma/proof units AND empirical verification."""
    p = _passages(
        "Lemma 1. Every contractive operator on a compact domain has a unique fixed point.",
        "Theorem 2. The iterative estimator converges exponentially to the true phase.",
        "Proof of Theorem 2. By Lemma 1, the iteration map is a contraction and converges to a unique fixed point. ■",
        "Proposition 3. The asymptotic variance scales inversely with the number of trials.",
        "Proof of Proposition 3. Using Theorem 2, the Fisher information lower bound is attained. ■",
        "Experimental Verification",
        "FIG. 1. Measured estimator variance across 300 trials achieving phase error 0.042 ± 0.005 rad.",
        "We conduct interferometric phase estimation over 300 trials and measure a phase error of 0.042 ± 0.005 rad with p = 0.004 (Fig. 1).",
        "Methods",
        "Optical calibration was performed with dark counts subtracted using a stabilized reference laser.",
    )
    analysis = analyze(p, "auto")
    ext = Extraction.model_validate(analysis["extraction"])
    validate_provenance(ext, p)

    assert analysis["experimental"]["active"] is True
    assert ext.paper_kind == "mixed"
    edge_types = {e.type.value for e in ext.edges}
    assert "proved_by" in edge_types and "requires" in edge_types  # Formal theory intact
    assert "supports" in edge_types  # Empirical figure/experiment edges also extracted


def test_prose_theory_paper_with_schematic_figures_not_experimental():
    """Negative control: prose-style theory paper with schematic figures must NOT trigger experimental mode."""
    p = _passages(
        "Abstract",
        "We develop a conceptual algebraic framework for categorical dualities in topological field theory.",
        "FIG. 1. Schematic diagram illustrating the functorial mapping between categories A and B.",
        "In this framework, morphisms preserve braided monoidal structure as illustrated in Fig. 1.",
        "FIG. 2. Conceptual layout of the dual cobordism hierarchy.",
        "The dual construction generalizes classical Tannakian reconstruction without requiring finite dimensionality (Fig. 2).",
    )
    analysis = analyze(p, "auto")
    ext = Extraction.model_validate(analysis["extraction"])
    validate_provenance(ext, p)
    assert analysis["experimental"]["active"] is False


def test_demonstrative_coreference_does_not_skip_intermediate_sentences():
    """Strict adjacency prevents demonstrative coreference from skipping over an intermediate sentence."""
    p = _passages(
        "FIG. 1. Measured results across 200 samples with p = 0.01.",
        (
            "We implement a cryostat-mounted optical spectrometer for spectral acquisition. "
            "Several historical reviews have discussed alternative geometries over the past decade. "
            "In this case, we find a spectral peak at 532 ± 1 nm with p = 0.01 (Fig. 1)."
        ),
    )
    analysis = analyze(p, "auto")
    ext = Extraction.model_validate(analysis["extraction"])
    validate_provenance(ext, p)
    demo_edges = [e for e in ext.edges if "Adjacent demonstrative reference" in e.rationale]
    assert demo_edges == []


def test_section_balanced_selection_preserves_later_methods_and_experiments():
    """Long early Results section must not starve later Methods or Experiment 2 sentences."""
    early_results = [
        f"We measure sample variant {i} and obtain conductivity {10 + i}.5 ± 0.2 mS (p = 0.01) across 100 runs."
        for i in range(28)
    ]
    p = _passages(
        "Results",
        *early_results,
        "FIG. 1. Conductivity measurements across sample variants with error bars of ±0.2 mS.",
        "Methods",
        "Samples were fabricated by molecular beam epitaxy at 450 K and calibrated against a four-probe cryostat standard to rule out contact resistance.",
        "Statistical significance was evaluated via two-sided permutation tests with Bonferroni correction across 100 runs.",
    )
    analysis = analyze(p, "auto")
    ext = Extraction.model_validate(analysis["extraction"])
    validate_provenance(ext, p)
    assert any("molecular beam epitaxy" in n.statement.lower() for n in ext.nodes)


def test_rhetorical_zone_guardrails_distinguish_future_and_metadata():
    zone_meta, score_meta, _ = classify_experimental_sentence(
        "Department of Physics, Harvard University, Cambridge, Massachusetts 02138, USA"
    )
    assert zone_meta == "background" and score_meta == 0.0

    zone_fut, _, sigs = classify_experimental_sentence(
        "We propose to perform a future experiment using optical cavities to increase the rate."
    )
    assert zone_fut == "future_or_prospect" and sigs.get("future") is True


def test_hensen_2015_real_pdf_experimental_extraction():
    pdf_path = Path("examples/hensen-2015.pdf")
    if not pdf_path.exists():
        pytest.skip("Optional example fixture examples/hensen-2015.pdf not downloaded")
    parsed = parse_pdf(pdf_path.read_bytes(), pdf_path.name)
    analysis = analyze(parsed["passages"], "auto")
    ext = Extraction.model_validate(analysis["extraction"])
    validate_provenance(ext, parsed["passages"])

    assert ext.paper_kind == "experimental"
    assert analysis["experimental"]["active"] is True
    assert analysis["experimental"]["figures"] == 4
    assert analysis["experimental"]["consolidated_claims"] >= 1
    assert len(ext.nodes) >= 18
    assert len(ext.edges) >= 18
    assert {a["acronym"] for a in analysis["acronym_index"]} >= {"CHSH", "NV", "RNG"}

    # Ensure no arXiv stamp leaked and no orphaned "(Fig 2c);" standalone node exists.
    assert not any("[quant-ph]" in n.statement or "arXiv:" in n.statement for n in ext.nodes)
    assert not any(n.statement.strip().startswith("(Fig") for n in ext.nodes)

    support = offline_support_evidence(analysis, ext)
    assert support["status"] in ("complete", "no_queries")
