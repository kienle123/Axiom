"""CPU-first scientific structure extraction with explicit uncertainty and provenance."""

import hashlib
import json
import time

from ...core.config import config_digest as core_config_digest
from ...core.config import get_config as get_core_config
from ...core.models import Extraction
from ...retrieval.config import config_digest as retrieval_config_digest
from ...retrieval.doc_graph import GRAPH_VERSION
from ..chunking import CHUNK_VERSION, MATH, retrieval_chunks, structural_units
from ..config import config_digest as extraction_config_digest
from ..experimental import EXPERIMENTAL_VERSION, extract_experimental_structure
from ..indices import INDICES_VERSION, build_alias_index, build_definition_glossary
from ..local_nlp import identity, sentences
from ..proof_links import result_copies
from .aliases import promote_alias_dependencies
from .helpers import PIPELINE_VERSION, canonical_kind, dependency_cycles, proof_subjects, references
from .links import apply_grammatical_rules, link_scoped_references, promote_generic_claims
from .state import PipelineState
from .structure import promote_structural_nodes

__all__ = [
    "PIPELINE_VERSION",
    "analyze",
    "canonical_kind",
    "dependency_cycles",
    "fingerprint",
    "proof_subjects",
    "references",
]


def fingerprint(passages, profile):
    config = {
        "pipeline": PIPELINE_VERSION,
        "chunks": CHUNK_VERSION,
        "indices": INDICES_VERSION,
        "graph": GRAPH_VERSION,
        "experimental": EXPERIMENTAL_VERSION,
        "core_config": core_config_digest(),
        "extraction_config": extraction_config_digest(),
        "retrieval_config": retrieval_config_digest(),
        "nlp": identity(),
        "profile": profile,
        "passages": [(p["id"], p["text"], p["page"]) for p in passages],
    }
    return hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def analyze(passages, profile="auto"):
    started = time.perf_counter()
    units, diagnostics = structural_units(passages)
    chunks = retrieval_chunks(units)
    copies, canonical = result_copies(units)
    parsed = sentences([c["text"] for c in chunks if c["role"] not in ("bibliography", "section")])
    nlp = {}
    j = 0
    for chunk in chunks:
        if chunk["role"] in ("bibliography", "section"):
            continue
        data = parsed[j]
        j += 1
        for sentence in data["sentences"]:
            sentence = {
                **sentence,
                "start": sentence["start"] + chunk["start"],
                "end": sentence["end"] + chunk["start"],
            }
            nlp.setdefault(chunk["unit_id"], []).append(sentence)

    state = PipelineState(passages, units, diagnostics, copies, canonical, nlp)
    promote_structural_nodes(state)
    link_scoped_references(state)
    candidates = apply_grammatical_rules(state)
    exp_summary = extract_experimental_structure(
        units,
        nlp,
        state.nodes,
        state.edges,
        state.add_node,
        state.edge,
        state.diagnostic,
        state.node_units,
        profile=profile,
    )
    promote_generic_claims(state, candidates, exp_summary, profile=profile)

    unit_records = [u.record() for u in units]
    alias_index = build_alias_index(unit_records)
    definition_glossary = build_definition_glossary(unit_records)
    promote_alias_dependencies(state, alias_index)

    for cycle in dependency_cycles(state.nodes, state.edges):
        diagnostics.append(
            {
                "kind": "dependency_cycle",
                "message": "A circular reasoning path was proposed. Inspect for mistaken references, goal/premise confusion or an explicitly joint proof; the pipeline does not validate it.",
                "node_keys": cycle,
                "anchors": [
                    a.model_dump() for a in next(n for n in state.nodes if n.key == cycle[0]).anchors[:1]
                ],
            }
        )
    pipeline_cfg = get_core_config().pipeline
    if state.selection_omissions:
        diagnostics.append(
            {
                "kind": "node_cap",
                "message": f"{len(set(state.selection_omissions))} source units omitted by the {pipeline_cfg.max_nodes}-node proposal cap.",
                "unit_ids": sorted(set(state.selection_omissions)),
                "anchors": [],
            }
        )
    roles = {n.type.value for n in state.nodes}
    proof = bool(roles & MATH or "proof" in roles)
    experimental = bool(roles & {"experiment", "experimental_claim"})
    kind = (
        profile
        if profile != "auto"
        else "mixed"
        if proof and experimental
        else "proof"
        if proof
        else "experimental"
        if experimental
        else "derivation"
        if "derivation" in roles
        else "unknown"
    )
    limitations = [
        "Local CPU heuristics and grammatical parsing; no proof checking or semantic entailment validation.",
        "Reading order and mathematical symbols inherit PDF text-layer errors; no OCR or formula reconstruction.",
        "Indirect references, equation labels, negation scope, analogy and implicit assumptions can remain unresolved.",
        "BM25 retrieves candidate context only; retrieval similarity never creates scientific edges.",
        f"At most {pipeline_cfg.max_nodes} nodes and {pipeline_cfg.max_edges} relationships are proposed; coverage diagnostics expose omissions.",
    ]
    result = Extraction(
        paper_kind=kind,
        understanding="Structural units, scoped references, local spaCy rules and BM25-indexable chunks. All scientific content remains unreviewed.",
        nodes=state.nodes,
        edges=state.edges,
        limitations=limitations,
    )
    counts = {}
    for d in diagnostics:
        counts[d["kind"]] = counts.get(d["kind"], 0) + 1
    return {
        "version": PIPELINE_VERSION,
        "nlp": identity(),
        "units": unit_records,
        "alias_index": alias_index,
        "definition_glossary": definition_glossary,
        "acronym_index": exp_summary["acronyms"],
        "quantity_index": exp_summary["quantities"],
        "experimental": {
            "active": exp_summary["active"],
            "version": exp_summary["version"],
            "figures": exp_summary["figures"],
            "methods_links": exp_summary["methods_links"],
            "consolidated_claims": exp_summary["consolidated_claims"],
            "node_tiers": exp_summary["node_tiers"],
            "nodes": exp_summary["experimental_nodes"],
            "edges": exp_summary["experimental_edges"],
        },
        "node_units": state.node_units,
        "chunks": chunks,
        "diagnostics": diagnostics,
        "stats": {
            "passages": len(passages),
            "units": len(units),
            "chunks": len(chunks),
            "nodes": len(state.nodes),
            "edges": len(state.edges),
            "tokens": sum(d["tokens"] for d in parsed),
            "diagnostic_counts": counts,
            "analysis_seconds": round(time.perf_counter() - started, 4),
        },
        "extraction": result.model_dump(mode="json"),
    }
