"""Sentence-scoped citation linking, calculation pointers, grammatical rules, and claim promotion."""

import re

from ...core.config import get_config as get_core_config
from ..chunking import MATH, SECTION
from ..indices import search_normalize
from ..proof_links import (
    calculation_cases,
    calculation_pointers,
    match_calculation_results,
    statement_parts,
)
from .helpers import CUE, DEFINITION_USE, PREVIOUS, PROOF_INPUT, proof_subjects, references
from .state import PipelineState


def link_scoped_references(state: PipelineState) -> None:
    """Evaluate sentence-by-sentence references and cross-passage calculation pointers."""
    # Reference evidence is evaluated sentence by sentence, not with a cue anywhere in a long proof.
    for unit in state.units:
        if unit.role in ("section", "bibliography"):
            continue
        if state.canonical.get(unit.id, unit.id) != unit.id:
            continue
        bounded_parts = statement_parts(unit) if unit.id in state.copies or unit.role == "definition" else []
        statement_end = len(" ".join(p["quote"] for p in bounded_parts)) if bounded_parts else None
        if len(unit.text) > 2400:
            state.diagnostic(
                "split_unit",
                "This source unit spans bounded parsing chunks. A sentence or dependency crossing a chunk boundary can be missed.",
                unit,
            )
        for sentence in state.nlp.get(unit.id, []):
            if statement_end is not None and sentence["end"] > statement_end:
                continue
            text = sentence["text"]
            refs = references(text)
            prev = list(PREVIOUS.finditer(text))
            if (unit.role in ("proof", "derivation") or CUE.search(text)) and re.search(
                r"\b(?:[A-Z][\w´’–-]+[’']s|[A-Z][\w´’–-]+[–-][A-Z][\w´’–-]+|interlacing|Chernoff)\s+(?:theorem|bound|inequality)\b",
                text,
            ):
                state.diagnostic(
                    "named_result",
                    "A named or unnumbered result was mentioned. Name aliases are not resolved to numbered local results; a dependency may be missing.",
                    unit,
                    unit.anchors(sentence["start"], sentence["end"]),
                    excerpt=text,
                )
            proof_goal_specs = [
                (unit.goal_kind, (unit.goal or "").lower()),
                *[(gk, gl.lower()) for gk, gl in unit.extra_goals],
            ]
            refs = [
                r
                for r in refs
                if not (
                    r["start"] < 20
                    and (
                        (unit.role == r["kind"] and unit.label.lower() == r["label"])
                        or (
                            unit.role == "proof"
                            and any(gk == r["kind"] and gl == r["label"] for gk, gl in proof_goal_specs)
                        )
                    )
                )
            ]
            if not refs and not prev:
                continue
            anchors = unit.anchors(sentence["start"], sentence["end"])
            if anchors and all(a.passage_id in state.lead_ins for a in anchors):
                continue
            if sentence["negated"] or sentence["future"] or sentence["contrast"]:
                state.diagnostic(
                    "blocked_relation",
                    "Negation, proposed future work, comparison or see-also language prevents an automatic dependency.",
                    unit,
                    anchors,
                    excerpt=text,
                )
                continue
            # Numbered result mention alone is not evidence of a dependency.
            reasoning = unit.role in ("proof", "derivation") or unit.id in state.prose_proofs
            subjects = proof_subjects(text, refs) if reasoning else []
            defined = [
                ref
                for ref in refs
                if ref["kind"] == "definition" and DEFINITION_USE.search(text[: ref["start"]])
            ]
            if (
                not CUE.search(text)
                and not subjects
                and not defined
                and not re.search(r"conditions.{0,60}(?:Theorem|Lemma)", text, re.I)
                and not (
                    reasoning
                    and re.search(
                        r"\b(?:as\s+in|hypotheses\s+of|assumptions\s+of|conditions\s+(?:of|in))\b", text, re.I
                    )
                )
            ):
                state.diagnostic(
                    "mention_only",
                    "A result is mentioned without an explicit dependency cue.",
                    unit,
                    anchors,
                    excerpt=text,
                )
                continue
            targets = []
            problems = False
            for ref in refs:
                if ref["external"]:
                    state.diagnostic(
                        "external_reference",
                        "A cited/external result number was not linked to a local result.",
                        unit,
                        anchors,
                        excerpt=text,
                    )
                    continue
                if unit.role == ref["kind"] and unit.label.lower() == ref["label"]:
                    continue
                if unit.role == "proof" and any(
                    gk == ref["kind"] and gl == ref["label"] for gk, gl in proof_goal_specs
                ):
                    continue
                prefix = text[max(0, ref["start"] - 100) : ref["start"]]
                reasoning_prefix = text[max(0, ref["start"] - 280) : ref["start"]]
                suffix = text[ref["end"] :]
                explicit = bool(
                    re.search(
                        r"(?:by|using|applying|from|utilizing|invoking|via|thanks\s+to)\s+(?:the\s+)?(?:(?:items?|parts?)\s+[\w\s,&()-]{1,35}\s+of\s+)?(?:(?:results?|bounds?|proofs?|conclusions?|conditions?|analysis|statements?|guarantees?)\s+(?:of|in|from)\s+)?$",
                        prefix,
                        re.I,
                    )
                    or ref in defined
                    or (
                        reasoning
                        and (
                            ref in subjects
                            or PROOF_INPUT.search(prefix)
                            or bool(
                                re.search(
                                    r"\b(?:as\s+in|hypotheses\s+of|assumptions\s+of|conditions\s+(?:of|in))\s*$",
                                    prefix,
                                    re.I,
                                )
                            )
                        )
                    )
                    or (
                        reasoning
                        and bool(
                            re.search(
                                r"\b(?:make\s+use\s+of|makes?\s+use\s+of|use|apply|invoke|rely\s+on|relies\s+on|relying\s+on)\b[^;]{1,260}\(\s*$",
                                reasoning_prefix,
                                re.I,
                            )
                        )
                    )
                    or re.match(
                        r"\s*(?:then\s+)?(?:shows?|implies?|gives?|establishes?|guarantees?|applies|enables?)\b",
                        suffix,
                        re.I,
                    )
                    or (
                        reasoning
                        and re.match(
                            r"(?:\s*\([^()]{1,120}\))?(?:\s+and\s+[^.;]{1,65}?)?\s*(?:then\s+)?(?:implies?|shows?|gives?|establishes?|guarantees?|states?|asserts?|provides?|yields?|constructs?|applies|enables?)\b",
                            suffix,
                            re.I,
                        )
                    )
                    or (
                        re.search(
                            r"(?:^\s*|^(?:Moreover|Also|Furthermore|Specifically|Indeed|Next|First|Second|Finally|Recall that|Note that),?\s+|;\s+)In\s*$",
                            prefix,
                            re.I,
                        )
                        and re.match(
                            r"\s*,\s*we\s+(?:have\s+)?(?:proved|shown|showed|established|constructed)\b",
                            suffix,
                            re.I,
                        )
                    )
                    or re.search(r"conditions.{0,70}(?:bound|result).{0,20}of\s*$", prefix, re.I)
                    or any(
                        s["start"] <= ref["start"]
                        and ref["end"] <= s["end"]
                        and s["verb"] in ("use", "apply", "combine", "invoke", "require")
                        for s in sentence.get("input_spans", [])
                    )
                )
                if (
                    re.search(r"(?:discussion|after|before)\s*$", prefix, re.I)
                    or re.search(r"\bto\s+(?:prove|derive|obtain|establish)\s*$", prefix, re.I)
                    or (
                        re.search(r"proof\s+of\s*$", prefix, re.I)
                        and not re.search(
                            r"(?:using|apply|applying|by)\s+(?:the\s+)?proof\s+of\s*$", prefix, re.I
                        )
                    )
                ):
                    explicit = False
                if not explicit:
                    state.diagnostic(
                        "context_reference",
                        "The reference supplies context or an unclassified relation, not an established dependency cue.",
                        unit,
                        anchors,
                        excerpt=text,
                    )
                    continue
                target, problem = state.resolve(ref["kind"], ref["label"], unit)
                if problem:
                    problems = True
                    state.diagnostic(
                        problem,
                        f"{ref['kind']} {ref['label']} is missing or not unique.",
                        unit,
                        anchors,
                        excerpt=text,
                    )
                    continue
                if target.id in state.goals.get(unit.id, ()) or target.id == unit.id:
                    continue
                if target not in targets:
                    targets.append(target)
            for match in prev:
                prefix = text[max(0, match.start() - 80) : match.start()]
                if not re.search(
                    r"(?:by|using|applying|from|utilizing|invoking|computed in)\s+(?:the\s+)?(?:(?:results?|bound|proof|analysis)\s+(?:of|in|from)\s+)?$",
                    prefix,
                    re.I,
                ):
                    state.diagnostic(
                        "context_reference",
                        "A relative reference lacks a local dependency cue.",
                        unit,
                        anchors,
                        excerpt=text,
                    )
                    continue
                candidates = [
                    u
                    for u in state.units[: state.unit_index[unit.id]]
                    if u.role == match[1].lower()
                    and u.scope == unit.scope
                    and state.canonical.get(u.id, u.id) not in state.goals.get(unit.id, ())
                ]
                if candidates:
                    target = candidates[-1]
                    # Avoid crossing a top-level section when resolving relative references.
                    a = re.match(r"\d+", target.section)
                    b = re.match(r"\d+", unit.section)
                    if a and b and a[0] != b[0]:
                        target = None
                else:
                    target = None
                if target is None:
                    problems = True
                    state.diagnostic(
                        "unresolved_reference",
                        "Relative reference has no safe preceding local target.",
                        unit,
                        anchors,
                        excerpt=text,
                    )
                elif target not in targets:
                    targets.append(target)
            if not targets or problems:
                continue
            source = state.node_by_unit.get(unit.id)
            if not source and (
                proof_subjects(text, refs)
                or not re.search(r"\b(?:derive|obtain|conclude|deduce|prove|show|establish)\w*\b", text, re.I)
            ):
                state.diagnostic(
                    "context_reference",
                    "A reference in descriptive prose was retained as context rather than promoted to a new conclusion.",
                    unit,
                    anchors,
                    excerpt=text,
                )
                continue
            if not source:
                source = state.add_node(
                    "claim",
                    unit,
                    text=text,
                    anchors=anchors,
                    suffix=f"claim-{sentence['start']}",
                    notes="Claim role follows a source sentence containing an explicit dependency cue.",
                )
            if reasoning:
                for target in targets:
                    state.edge(
                        source,
                        state.target_node(target),
                        "requires",
                        unit,
                        anchors,
                        "Explicit local result used by this reasoning step; premises are jointly required",
                    )
            elif len(targets) == 1:
                state.edge(
                    source,
                    state.target_node(targets[0]),
                    "requires" if unit.role in MATH or targets[0].role == "definition" else "derived_from",
                    unit,
                    anchors,
                    "Explicit local result dependency",
                )
            else:
                step = state.add_node(
                    "derivation",
                    unit,
                    text=text,
                    anchors=anchors,
                    suffix=f"joint-{sentence['start']}",
                    notes="Joint premise set; no single input is asserted sufficient.",
                )
                for target in targets:
                    state.edge(
                        step,
                        state.target_node(target),
                        "requires",
                        unit,
                        anchors,
                        "Explicit co-premise in a joint derivation",
                    )
                state.edge(
                    source, step, "derived_from", unit, anchors, "Conclusion uses the linked premises jointly"
                )

    has_argument = {e.source_key for e in state.edges if e.type in ("proved_by", "derived_from")}
    proof_links = {}
    state.reasoning = {}
    proof_inputs = {}
    for e in state.edges:
        if e.type in ("requires", "proved_by", "derived_from"):
            state.reasoning.setdefault(e.source_key, set()).add(e.target_key)
        if e.type == "proved_by":
            proof_links.setdefault(e.source_key, []).append(e)
        if e.type == "requires":
            proof_inputs.setdefault(e.source_key, {})[e.target_key] = e

    sections = [
        (section, match["number"].lower())
        for section in state.units
        if section.role == "section" and (match := SECTION.fullmatch(section.text))
    ]
    calculation_candidates = []
    sections_by_conclusion = {}
    for unit, ordinal, labels, number, pointer in calculation_pointers(state.units):
        keys = state.resolve_list(labels, unit)
        if not 2 <= len(keys) <= 4 or any(key not in state.node_by_unit for key in keys):
            continue
        for key in keys:
            sections_by_conclusion.setdefault(key, set()).add(number)
        calculation_candidates.append((unit, ordinal, keys, number, pointer))
    for unit, ordinal, keys, number, pointer in calculation_candidates:
        if any(len(sections_by_conclusion[key]) != 1 for key in keys):
            continue
        output_keys = {state.node_by_unit[key].key for key in keys}
        if output_keys & has_argument:
            continue
        candidates = [
            section for section, tag in sections if tag == number and section.parts[0]["ordinal"] > ordinal
        ]
        if len(candidates) != 1:
            continue
        section = candidates[0]
        results = [
            u
            for u in state.units
            if u.role in MATH
            and u.section == section.text
            and u.id in state.node_by_unit
            and len(proof_links.get(state.node_by_unit[u.id].key, ())) == 1
        ]
        matched = match_calculation_results([state.unit_by_id[key] for key in keys], results)
        if not matched:
            continue
        result_keys = [state.node_by_unit[result.id].key for result in matched]
        proofs = [proof_links[key][0] for key in result_keys]
        premises = [proof_inputs.get(proof.target_key, {}) for proof in proofs]
        shared = set.intersection(*(set(inputs) for inputs in premises))
        if not shared or any(state.reaches_output(key, output_keys) for key in result_keys):
            continue
        shared_input = min(shared)
        for key, result, proof, inputs in zip(keys, matched, proofs, premises):
            conclusion = state.unit_by_id[key]
            anchors = [
                pointer,
                section.anchors()[0],
                conclusion.anchors()[0],
                result.anchors()[0],
                proof.anchors[0],
                inputs[shared_input].anchors[0],
                *calculation_cases(conclusion)[:4],
                *calculation_cases(result)[:4],
            ]
            state.edge(
                state.node_by_unit[key],
                state.node_by_unit[result.id],
                "derived_from",
                unit,
                anchors,
                "Inferred across passages from the calculation pointer, matching named topics and case counts, and independently located proof inputs",
                inferred=True,
            )
            state.reasoning.setdefault(state.node_by_unit[key].key, set()).add(
                state.node_by_unit[result.id].key
            )
        has_argument.update(output_keys)


def apply_grammatical_rules(state: PipelineState) -> list:
    """Apply local grammatical derivation and procedure/result rules; return generic candidates."""
    # Local grammatical rules for explicit derivation and procedure/result sentences.
    candidates = []
    for unit in state.units:
        if unit.role not in ("paragraph",):
            continue
        for sentence in state.nlp.get(unit.id, []):
            text = sentence["text"]
            if len(text) < 30:
                continue
            evidence = unit.anchors(sentence["start"], sentence["end"])
            if not evidence:
                continue
            if sentence["future"]:
                if re.search(r"\bwe\s+(?:propose|plan|intend|aim)", text, re.I):
                    state.add_node(
                        "hypothesis",
                        unit,
                        text=text,
                        anchors=evidence,
                        suffix=f"future-{sentence['start']}",
                        notes="Proposed future work, not an experiment already performed.",
                    )
                if re.search(r"\bexperiment|measur", text, re.I):
                    state.diagnostic(
                        "future_work",
                        "Proposed work is not represented as a performed experiment.",
                        unit,
                        evidence,
                        excerpt=text,
                    )
                continue
            if sentence["negated"]:
                if len(text) >= 75 and re.search(
                    r"\bwe\s+(?:show|prove|derive|report|observe|measure|find|demonstrate)\w*", text, re.I
                ):
                    candidates.append((unit, sentence, evidence))
                if CUE.search(text):
                    state.diagnostic(
                        "blocked_relation",
                        "Negated reasoning was retained in source but no positive dependency was inferred.",
                        unit,
                        evidence,
                        excerpt=text,
                    )
                continue
            using = re.match(
                r"(?:Using|Assuming)\s+(?P<input>[^.!?]{3,650}?),\s*(?:we\s+)?(?P<result>(?:derive|obtain|deduce|find|show)\b.+)",
                text,
                re.I,
            )
            procedure = re.search(
                r"(?P<procedure>\bWe\s+(?:perform|conduct|carry out)\b.{8,650}?)\s+(?:and|,\s*and)\s+(?:we\s+)?(?P<result>(?:find|ﬁnd|observe|measure|record)\b.+)",
                text,
                re.I,
            )
            if using and sentence["dependency_matches"] and not references(using["input"]):
                premise_anchors = unit.anchors(
                    sentence["start"] + using.start("input"), sentence["start"] + using.end("input")
                )
                premise = state.add_node(
                    "assumption"
                    if re.search(r"approximation|assum|condition", using["input"], re.I)
                    or text.lower().startswith("assuming")
                    else "model",
                    unit,
                    text=using["input"],
                    anchors=premise_anchors,
                    suffix=f"input-{sentence['start']}",
                    notes="Explicit input phrase located using local grammatical parsing.",
                )
                step = state.add_node(
                    "derivation", unit, text=text, anchors=evidence, suffix=f"step-{sentence['start']}"
                )
                result_anchors = unit.anchors(sentence["start"] + using.start("result"), sentence["end"])
                claim = state.add_node(
                    "claim",
                    unit,
                    text=using["result"],
                    anchors=result_anchors,
                    suffix=f"result-{sentence['start']}",
                )
                state.edge(
                    step,
                    premise,
                    "requires",
                    unit,
                    evidence,
                    "spaCy grammatical pattern plus an explicit input clause",
                )
                state.edge(
                    claim,
                    step,
                    "derived_from",
                    unit,
                    evidence,
                    "Source states a conclusion of this derivation step",
                )
            elif procedure:
                exp = state.add_node(
                    "experiment",
                    unit,
                    text=procedure["procedure"],
                    anchors=unit.anchors(
                        sentence["start"] + procedure.start("procedure"),
                        sentence["start"] + procedure.end("procedure"),
                    ),
                    suffix=f"exp-{sentence['start']}",
                )
                claim = state.add_node(
                    "experimental_claim",
                    unit,
                    text=procedure["result"],
                    anchors=unit.anchors(sentence["start"] + procedure.start("result"), sentence["end"]),
                    suffix=f"exp-result-{sentence['start']}",
                )
                state.edge(
                    claim,
                    exp,
                    "tested_by",
                    unit,
                    evidence,
                    "Explicitly performed procedure paired with its reported result",
                )
                state.edge(
                    exp,
                    claim,
                    "supports",
                    unit,
                    evidence,
                    "The performed experiment supplies the reported outcome",
                )
            elif len(text) >= 75 and re.search(
                r"\bwe\s+(?:show|prove|derive|report|observe|measure|find|demonstrate)\w*", text, re.I
            ):
                candidates.append((unit, sentence, evidence))
    return candidates


def promote_generic_claims(
    state: PipelineState, candidates: list, exp_summary: dict, *, profile: str
) -> None:
    """Keep generic introductory claims bounded, after labeled results and actual reasoning structures."""
    pipeline_cfg = get_core_config().pipeline
    claim_cap = pipeline_cfg.generic_claim_cap
    existing_norm_quotes = {
        search_normalize(q)
        for n in state.nodes
        for q in (n.original_statement, *(a.quote for a in n.anchors))
    }
    for unit, sentence, evidence in candidates[:claim_cap]:
        ev_norm = search_normalize(evidence[0].quote)
        if any(n.original_statement == evidence[0].quote for n in state.nodes) or any(
            ev_norm == q or (len(ev_norm) > 40 and ev_norm in q) or (len(q) > 40 and q in ev_norm)
            for q in existing_norm_quotes
        ):
            continue
        experimental = (
            profile == "experimental"
            or exp_summary["active"]
            or bool(re.search(r"\bexperiment|measurement|detector|trials\b", sentence["text"], re.I))
        )
        added = state.add_node(
            "experimental_claim" if experimental else "claim",
            unit,
            text=sentence["text"],
            anchors=evidence,
            suffix=f"sentence-{sentence['start']}",
            notes="Generic reported-claim classification remains heuristic.",
        )
        if added is not None:
            existing_norm_quotes.add(ev_norm)
    if len(candidates) > claim_cap:
        state.diagnostic(
            "generic_claim_cap",
            f"{len(candidates) - claim_cap} additional generic claim sentences were omitted by the {claim_cap}-sentence selection limit.",
            candidates[claim_cap][0],
            candidates[claim_cap][2],
        )
