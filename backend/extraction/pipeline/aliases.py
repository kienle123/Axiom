"""Promote unambiguous header-named result aliases into inferred dependency edges."""

import re

from ..chunking import MATH
from ..indices import search_normalize
from ..proof_links import statement_parts
from .helpers import CUE
from .state import PipelineState


def promote_alias_dependencies(state: PipelineState, alias_index: list[dict]) -> None:
    """Promote unambiguous header-named result aliases (e.g., Theorem 3.5 (Kotowski-Virag)) as inferred edges."""
    generic_alias_keys = {"informal", "main theorem", "main result", "formal statement", "restatement"}
    alias_buckets = {}
    for entry in alias_index:
        if not entry.get("from_header") or entry["role"] not in (*MATH, "conjecture"):
            continue
        key = entry["key"]
        if len(key) < 8 or (len(key.split()) < 2 and "-" not in key) or key in generic_alias_keys:
            continue
        uid_target = state.canonical.get(entry["unit_id"], entry["unit_id"])
        if uid_target in state.node_by_unit:
            alias_buckets.setdefault(key, {})[uid_target] = entry["title"]
    unique_aliases = [
        (
            key,
            re.compile(rf"\b{re.escape(key)}\b"),
            next(iter(targets.items()))[0],
            next(iter(targets.items()))[1],
        )
        for key, targets in alias_buckets.items()
        if len(targets) == 1
    ]
    if not unique_aliases:
        return

    alias_cond_re = re.compile(
        r"^\s*(?:[^.;]{0,60}?,\s+)?\b(?:Assuming|Under|Provided(?:\s+that)?)\b([^.;]{3,220})",
        re.I,
    )
    for unit in state.units:
        unit_canon = state.canonical.get(unit.id, unit.id)
        if unit_canon != unit.id or unit.id not in state.node_by_unit:
            continue
        source = state.node_by_unit[unit.id]
        in_reasoning = unit.role in ("proof", "derivation") or unit.id in state.prose_proofs
        if not in_reasoning and unit.role not in (*MATH, "conjecture"):
            continue
        bounded_parts = statement_parts(unit) if unit.id in state.copies else []
        statement_end = len(" ".join(p["quote"] for p in bounded_parts)) if bounded_parts else None
        for sentence in state.nlp.get(unit.id, []):
            if statement_end is not None and sentence["end"] > statement_end:
                continue
            if sentence["negated"] or sentence["future"] or sentence["contrast"]:
                continue
            text = sentence["text"]
            if in_reasoning:
                if not CUE.search(text):
                    continue
                scope_norm = search_normalize(text)
            else:
                cond_match = alias_cond_re.match(text)
                if not cond_match:
                    continue
                scope_norm = search_normalize(cond_match.group(1).split(",")[0])
            anchors = unit.anchors(sentence["start"], sentence["end"])
            if not anchors:
                continue
            for _, pat, target_id, title in unique_aliases:
                if target_id == unit.id or target_id in state.goals.get(unit.id, ()):
                    continue
                if not pat.search(scope_norm):
                    continue
                target = state.unit_by_id[target_id]
                t_node = state.target_node(target)
                if not t_node or state.reaches_output(t_node.key, {source.key}):
                    continue
                state.edge(
                    source,
                    t_node,
                    "requires",
                    unit,
                    anchors + target.anchors()[:1],
                    f"Inferred named-result dependency: '{title}' uniquely identifies this local statement",
                    inferred=True,
                )
                state.reasoning.setdefault(source.key, set()).add(t_node.key)
