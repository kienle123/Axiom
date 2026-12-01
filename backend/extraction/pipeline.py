"""CPU-first scientific structure extraction with explicit uncertainty and provenance."""

import hashlib
import json
import re
import time

from ..core.config import config_digest as core_config_digest
from ..core.config import get_config as get_core_config
from ..core.models import ExtractedEdge, ExtractedNode, Extraction, NodeType
from ..retrieval.config import config_digest as retrieval_config_digest
from ..retrieval.doc_graph import GRAPH_VERSION
from .chunking import CHUNK_VERSION, LABEL, MATH, SECTION, retrieval_chunks, structural_units
from .config import config_digest as extraction_config_digest
from .experimental import EXPERIMENTAL_VERSION, extract_experimental_structure
from .indices import INDICES_VERSION, build_alias_index, build_definition_glossary, search_normalize
from .local_nlp import identity, sentences
from .proof_links import (
    adjacent_derivations,
    appendix_proof_pointers,
    calculation_cases,
    calculation_pointers,
    formalizations,
    implication_links,
    inline_prose_proofs,
    match_calculation_results,
    proof_locations,
    result_copies,
    statement_parts,
    syntheses,
)

PIPELINE_VERSION = "cpu-structure-v16"
REFERENCE = re.compile(
    r"\b(?P<kind>Theorems?|Lemmas?|Propositions?|Corollar(?:y|ies)|Claims?|Definitions?|Assumptions?|Equations?|Eqns?\.|Eqs?\.)(?:\s+\(?|\s*\()(?P<label>"
    + LABEL
    + r")\)?(?=\s|[.,;:)]|$)",
    re.I,
)
PREVIOUS = re.compile(
    r"\b(?:the\s+)?(?:previous|preceding)\s+(lemma|theorem|proposition|corollary|claim)\b", re.I
)
CUE = re.compile(
    r"\b(?:by|using|use|uses|used|applying|apply|combine|combining|from|require|requires|invoking|invoke|proved?|proven|follows?|utilizing|via|states?|asserts?|provides?|shown|showed|rely|relying|relies|constructs?|impl(?:y|ies)|shows?|gives?|establishes?|guarantees?|applies|enables?|thanks\s+to)\b",
    re.I,
)
PROOF_INPUT = re.compile(r"(?:^|(?<=[.!?])\s+|\bwe\s+)(?:use|apply|invoke)\s+(?:the\s+)?$", re.I)
DEFINITION_USE = re.compile(r"\b(?:as (?:defined )?in|defined in|in the sense of)\s*$", re.I)
RESULT_VERB = re.compile(r"\s+(?:bound|imply|establish|guarantee|give|yield)s?\b", re.I)
KINDS = {"definition": "concept", "equation": "mathematical_relation", "conjecture": "hypothesis"}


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


def canonical_kind(kind):
    kind = kind.lower().rstrip(".")
    return {
        "eq": "equation",
        "eqs": "equation",
        "corollaries": "corollary",
        "eqn": "equation",
        "eqns": "equation",
    }.get(kind, kind[:-1] if kind.endswith("s") else kind)


def references(text):
    output = []
    for match in REFERENCE.finditer(text):
        # Bracketed citations can contain another paper's theorem number.
        external = text.rfind("[", 0, match.start()) > text.rfind("]", 0, match.start())
        labels = [match["label"]]
        end = match.end()
        while more := re.match(r"\s*(?:,|and|&)\s*\(?(" + LABEL + r")\)?(?=\s|[.,;:)]|$)", text[end:], re.I):
            labels.append(more[1])
            end += more.end()
        if re.match(r"\s*(?:of|from|in)\s+(?:\[|Ref\b|[A-Z][a-z]+\s+et\b)", text[end:]):
            external = True
        for label in labels:
            output.append(
                {
                    "kind": canonical_kind(match["kind"]),
                    "label": label.lower(),
                    "start": match.start(),
                    "end": end,
                    "external": external,
                }
            )
    return output


def proof_subjects(text, refs):
    """Identify a leading group of numbered results acting as premises."""
    end = 0
    subjects = []
    for ref in refs:
        if ref["external"] or (
            ref["end"] != end
            and not re.fullmatch(r"\s*(?:,?\s*and\s+|,\s*)?", text[end : ref["start"]], re.I)
        ):
            break
        subjects.append(ref)
        end = ref["end"]
    return subjects if subjects and RESULT_VERB.match(text[end:]) else []


def dependency_cycles(nodes, edges):
    # Only reasoning directions: an experiment's paired supports/tested_by edges
    # deliberately form a cycle and are not a circular proof.
    graph = {n.key: [] for n in nodes}
    for e in edges:
        if e.type.value in ("requires", "derived_from", "proved_by"):
            graph[e.source_key].append(e.target_key)
    active = []
    done = set()
    cycles = []

    def visit(key):
        if key in active:
            cycle = active[active.index(key) :]
            if not any(set(cycle) == set(c) for c in cycles):
                cycles.append(cycle)
            return
        if key in done:
            return
        active.append(key)
        for target in graph[key]:
            visit(target)
        active.pop()
        done.add(key)

    for key in graph:
        visit(key)
    return cycles


def analyze(passages, profile="auto"):
    started = time.perf_counter()
    units, diagnostics = structural_units(passages)
    chunks = retrieval_chunks(units)
    unit_by_id = {u.id: u for u in units}
    unit_index = {u.id: i for i, u in enumerate(units)}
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
    nodes = []
    edges = []
    node_by_unit = {}
    node_units = {}
    seen_nodes = {}
    seen_edges = set()
    definitions = {}
    goals = {}
    selection_omissions = []

    def diagnostic(kind, message, unit, anchors=None, **extra):
        diagnostics.append(
            {
                "kind": kind,
                "message": message,
                "unit_id": unit.id,
                "page": unit.page,
                "anchors": [a.model_dump() for a in (anchors or unit.anchors()[:1])],
                **extra,
            }
        )

    def add_node(kind, unit, text=None, anchors=None, suffix="", notes=""):
        pipeline_cfg = get_core_config().pipeline
        text = text or unit.text
        identity = (kind, unit.id, suffix)
        if identity in seen_nodes:
            return seen_nodes[identity]
        if len(nodes) >= pipeline_cfg.max_nodes:
            selection_omissions.append(unit.id)
            return None
        evidence = anchors or unit.anchors()
        if not evidence:
            return None
        # Keep the displayed interpretation bounded; full structural units remain in the run manifest.
        truncated = len(text) > 5000 or len(evidence) > 20
        statement = text[:5000].rstrip()
        source = evidence[0].quote[:12000]
        if len(statement) < 3 or len(source) < 3:
            return None
        conditions = []
        for match in re.finditer(r"\b(?:Assum(?:e|ing)|Suppose|Under)\b[^.!?]{5,600}", text):
            clause = re.split(r",\s+(?=(?:we|the|this|there|it|a|an)\b)", match[0], maxsplit=1, flags=re.I)[0]
            conditions.append(clause)
        math_gap = bool(re.search(r"\b(?:exp|log|sqrt)\s+(?:for|where|if|with)\b", text, re.I))
        node = ExtractedNode(
            key=f"u{len(nodes)}",
            type=NodeType(kind),
            statement=statement,
            original_statement=source,
            anchors=evidence[:20],
            interpretation="hypothesis" if kind == "hypothesis" else "author_assertion",
            conditions="; ".join(conditions) or "unknown",
            assumptions=conditions,
            notes=f"CPU source-structure proposal ({PIPELINE_VERSION}); no proof or scientific validity check. "
            + notes
            + (
                " Displayed excerpt/source anchors are truncated; inspect the full structural unit."
                if truncated
                else ""
            )
            + (
                " A mathematical expression appears incomplete in stored PDF text; inspect the original page."
                if math_gap
                else ""
            )
            + (
                " Proof end marker was not recovered; completeness is unknown."
                if unit.role == "proof" and unit.incomplete
                else ""
            ),
        )
        nodes.append(node)
        seen_nodes[identity] = node
        node_units[node.key] = unit.id
        if math_gap:
            diagnostic(
                "math_text_gap",
                "A mathematical expression appears incomplete in the stored text. The source PDF must be checked; no expression was reconstructed.",
                unit,
                evidence[:2],
            )
        if conditions and unit.role in MATH | {"conjecture"}:
            diagnostic(
                "conditional_statement",
                "This statement has explicit conditions; those conditions are retained but may not be linked to separate assumption/hypothesis nodes.",
                unit,
                evidence[:1],
            )
        if truncated:
            diagnostic(
                "truncated_node",
                "The displayed node is an excerpt of a longer source unit.",
                unit,
                evidence[:1],
            )
        return node

    def edge(source, target, kind, unit, anchors, rule, *, inferred=False):
        pipeline_cfg = get_core_config().pipeline
        if not source or not target or source.key == target.key:
            return
        token = (source.key, target.key, kind)
        if token in seen_edges:
            return
        if len(edges) >= pipeline_cfg.max_edges:
            diagnostic(
                "edge_cap",
                f"The {pipeline_cfg.max_edges}-relationship proposal cap was reached.",
                unit,
                anchors,
            )
            return
        qualifier = (
            " Review the match and parameter conditions."
            if inferred
            else " This records an explicit source cue, not checked entailment."
        )
        edges.append(
            ExtractedEdge(
                source_key=source.key,
                target_key=target.key,
                type=kind,
                rationale=rule + "." + qualifier,
                anchors=[a.model_copy(deep=True) for a in anchors[:20]],
            )
        )
        seen_edges.add(token)

    def target_node(unit):
        unit = unit_by_id[canonical.get(unit.id, unit.id)]
        if unit.id not in node_by_unit:
            node_by_unit[unit.id] = add_node(
                KINDS.get(unit.role, unit.role),
                unit,
                notes="Explicitly referenced source object; equation-label recovery remains heuristic.",
            )
        return node_by_unit.get(unit.id)

    def resolve(kind, label, source):
        candidates = definitions.get((kind, label.lower()), [])
        same = [u for u in candidates if u.scope == source.scope]
        # A similarly numbered result introduced later in this appendix is not
        # sufficient to disambiguate an unqualified cross-appendix reference.
        if same and (
            len(candidates) == len(same)
            or any(u.parts[0]["ordinal"] <= source.parts[0]["ordinal"] for u in same)
        ):
            candidates = same
        candidates = list(dict.fromkeys(canonical.get(u.id, u.id) for u in candidates))
        if len(candidates) == 1:
            return unit_by_id[candidates[0]], None
        return None, "ambiguous_reference" if candidates else "unresolved_reference"

    def resolve_list(text, source):
        refs = references(text)
        if not refs or any(ref["external"] for ref in refs):
            return []
        targets = [resolve(ref["kind"], ref["label"], source)[0] for ref in refs]
        return list(dict.fromkeys(target.id if target else None for target in targets))

    # Pass 1: Prioritize labeled results, proofs, derivations, and experiments under the 200-node cap.
    primary_roles = (*MATH, "conjecture", "proof", "derivation", "experiment")
    secondary_roles = ("definition", "assumption")
    for allowed_roles in (primary_roles, secondary_roles):
        for unit in units:
            if unit.role in allowed_roles and canonical.get(unit.id, unit.id) == unit.id:
                notes = "Role follows an explicit source heading."
                text = None
                anchors = None
                if unit.id in copies:
                    text = " ".join(p["quote"] for p in statement_parts(unit))
                    anchors = unit.anchors(end=len(text)) + [
                        copy.anchors()[0] for copy in copies[unit.id][1:]
                    ]
                    notes += " Matching restatements are linked as additional source passages."
                node = add_node(
                    KINDS.get(unit.role, unit.role), unit, text=text, anchors=anchors, notes=notes
                )
                if node:
                    node_by_unit[unit.id] = node
            if allowed_roles is primary_roles and unit.label:
                definitions.setdefault((unit.role, unit.label.lower()), []).append(unit)
    # A proof's stated goal is not one of its premises.
    proved = set()
    for unit in units:
        if unit.role != "proof" or (not unit.goal and not unit.extra_goals):
            continue
        goal_specs = []
        if unit.goal:
            goal_specs.append((unit.goal_kind, unit.goal, unit.goal_unit_id))
        for gk, gl in unit.extra_goals:
            goal_specs.append((gk, gl, None))
        for g_kind, g_label, g_unit_id in goal_specs:
            if g_unit_id:
                goal = unit_by_id[canonical.get(g_unit_id, g_unit_id)]
                anchors = unit.anchors()[:2] + unit_by_id[g_unit_id].anchors()[:1]
            else:
                goal, problem = resolve(g_kind, g_label, unit)
                if problem:
                    diagnostic(
                        problem, f"Proof goal {g_kind} {g_label} could not be resolved uniquely.", unit
                    )
                    continue
                anchors = unit.anchors()[:2]
            goals.setdefault(unit.id, set()).add(goal.id)
            proved.add(goal.id)
            edge(
                node_by_unit.get(goal.id),
                node_by_unit.get(unit.id),
                "proved_by",
                unit,
                anchors,
                "Proof heading or adjacent mathematical statement identifies the proof goal",
            )
    # Some authors give the proof as section prose following a restatement.
    for key, repeat, number, heading, locator, arguments in proof_locations(passages, units, copies):
        if key in proved or key not in node_by_unit:
            continue
        goal = unit_by_id[key]
        title = f"Proof of {goal.role.title()} {goal.label} in Section {number}"
        excerpt = " ".join(a.quote for a in arguments)
        evidence = arguments + [heading, locator, repeat.anchors()[0]]
        proof = add_node(
            "proof",
            repeat,
            text=f"{title}. {excerpt}",
            anchors=evidence,
            suffix="section-proof",
            notes="The paper identifies this section as the proof. This node shows the opening argument; follow the source to read the section.",
        )
        edge(
            node_by_unit[key],
            proof,
            "proved_by",
            repeat,
            [locator, heading, arguments[0]],
            "The paper explicitly locates the proof in this section, which restates the same result and begins its argument",
        )
        if proof:
            proved.add(key)

    def joint_derivation(unit, offset, text, anchors, inputs, outputs, corrections=None):
        if not inputs or not outputs or any(key not in node_by_unit for key in inputs + outputs):
            return False
        if set(inputs) & set(outputs):
            return False
        step = add_node(
            "derivation",
            unit,
            text=text,
            anchors=anchors,
            suffix=f"synthesis-{offset}",
            notes="The authors state that these results are combined or specialized jointly.",
        )
        if step is None:
            return False
        for source in inputs:
            correction = (corrections or {}).get(source)
            rationale = (
                f"Inferred input of the joint derivation: {correction}"
                if correction
                else "Explicit input of the joint derivation"
            )
            edge(step, node_by_unit[source], "requires", unit, anchors, rationale, inferred=bool(correction))
        for output in outputs:
            edge(
                node_by_unit[output],
                step,
                "derived_from",
                unit,
                anchors,
                "The paper names this result as a conclusion of the joint derivation",
            )
        return True

    for unit, offset, text, anchors, premises, conclusions in syntheses(units):
        joint_derivation(
            unit, offset, text, anchors, resolve_list(premises, unit), resolve_list(conclusions, unit)
        )
    lead_ins = set()
    for unit, text, anchors, premises in adjacent_derivations(passages, units):
        inputs = []
        corrections = {}
        refs = references(premises)
        if any(ref["external"] for ref in refs):
            continue
        repeated = {
            (ref["kind"], ref["label"]) for ref in references(unit.parts[0]["quote"]) if not ref["external"]
        }
        for ref in refs:
            kind, label = ref["kind"], ref["label"]
            target, problem = resolve(kind, label, unit)
            # Some authors switch between "theorem" and "lemma" for the same number.
            # A missing type alone is too weak. Require a local numbered result and a
            # second mention of the mismatched label in the resulting statement.
            alternate = {"theorem": "lemma", "lemma": "theorem"}.get(kind)
            if (
                problem == "unresolved_reference"
                and alternate
                and re.fullmatch(r"[A-Z]", unit.scope)
                and (kind, label) in repeated
            ):
                local = {
                    canonical.get(other.id, other.id)
                    for role in MATH
                    for other in definitions.get((role, label), [])
                    if other.scope == unit.scope
                }
                if len(local) == 1:
                    candidate = unit_by_id[next(iter(local))]
                    if (
                        candidate.role == alternate
                        and candidate.parts[0]["ordinal"] < unit.parts[0]["ordinal"]
                    ):
                        target = candidate
                        anchors.extend(candidate.anchors()[:1])
                        corrections[target.id] = (
                            f"the text cites {kind} {label}, and the only result with that number in this appendix is {alternate} {label}"
                        )
            if target is None:
                inputs = []
                break
            if target.id not in inputs:
                inputs.append(target.id)
        if len(inputs) > 1 and joint_derivation(
            unit, "preceding", text, anchors, inputs, [canonical.get(unit.id, unit.id)], corrections
        ):
            lead_ins.add(anchors[0].passage_id)
    for unit, targets_text, header_anchors, reverse in formalizations(units):
        if canonical.get(unit.id, unit.id) != unit.id:
            continue
        unit_node = node_by_unit.get(unit.id)
        if not unit_node:
            continue
        refs = references(targets_text)
        if not refs or any(ref["external"] for ref in refs):
            continue
        for ref in refs:
            target, problem = resolve(ref["kind"], ref["label"], unit)
            if problem or target is None or target.id == unit.id:
                continue
            if reverse:
                edge(
                    target_node(target),
                    unit_node,
                    "derived_from",
                    unit,
                    header_anchors + target.anchors()[:1],
                    "Formal result header explicitly names the informal result it formalizes",
                )
            else:
                edge(
                    unit_node,
                    target_node(target),
                    "derived_from",
                    unit,
                    header_anchors + target.anchors()[:1],
                    "Result header explicitly points to its formal or proved statement",
                )
    for unit, goal_text, targets_text, anchors, rationale in appendix_proof_pointers(
        units, nlp, canonical=canonical
    ):
        goal_refs = references(goal_text)
        target_refs = references(targets_text)
        if len(goal_refs) != 1 or not target_refs or any(r["external"] for r in [*goal_refs, *target_refs]):
            continue
        goal_unit, goal_prob = resolve(goal_refs[0]["kind"], goal_refs[0]["label"], unit)
        if goal_prob or goal_unit is None:
            continue
        goal_id = canonical.get(goal_unit.id, goal_unit.id)
        source = node_by_unit.get(goal_id)
        if not source:
            continue
        for ref in target_refs:
            target, problem = resolve(ref["kind"], ref["label"], unit)
            if problem or target is None or canonical.get(target.id, target.id) == goal_id:
                continue
            edge(source, target_node(target), "derived_from", unit, anchors + target.anchors()[:1], rationale)
    prose_proofs = set()
    for unit, goal_text, prose_anchors in inline_prose_proofs(units, canonical=canonical):
        goal_refs = references(goal_text)
        if len(goal_refs) != 1 or goal_refs[0]["external"]:
            continue
        goal_unit, goal_prob = resolve(goal_refs[0]["kind"], goal_refs[0]["label"], unit)
        if goal_prob or goal_unit is None:
            continue
        goal_id = canonical.get(goal_unit.id, goal_unit.id)
        if goal_id in proved or goal_id not in node_by_unit or unit.id in node_by_unit:
            continue
        proof_node = add_node(
            "proof",
            unit,
            notes="Prose section explicitly begins by proving this result.",
        )
        if not proof_node:
            continue
        node_by_unit[unit.id] = proof_node
        prose_proofs.add(unit.id)
        goals.setdefault(unit.id, set()).add(goal_id)
        proved.add(goal_id)
        edge(
            node_by_unit[goal_id],
            proof_node,
            "proved_by",
            unit,
            prose_anchors + goal_unit.anchors()[:1],
            "The prose block explicitly opens by proving this result",
        )
    for unit, inputs_text, outputs_text, anchors, rationale in implication_links(
        units, nlp, canonical=canonical
    ):
        in_refs = references(inputs_text)
        out_refs = references(outputs_text)
        if (
            not in_refs
            or not out_refs
            or any(r["external"] for r in in_refs)
            or any(r["external"] for r in out_refs)
        ):
            continue
        in_units = []
        for r in in_refs:
            target, problem = resolve(r["kind"], r["label"], unit)
            if not problem and target is not None and target not in in_units:
                in_units.append(target)
        out_units = []
        for r in out_refs:
            target, problem = resolve(r["kind"], r["label"], unit)
            if not problem and target is not None and target not in out_units:
                out_units.append(target)
        for out_u in out_units:
            out_id = canonical.get(out_u.id, out_u.id)
            source = node_by_unit.get(out_id)
            if not source:
                continue
            for in_u in in_units:
                if canonical.get(in_u.id, in_u.id) == out_id:
                    continue
                edge(
                    source,
                    target_node(in_u),
                    "derived_from",
                    unit,
                    anchors + out_u.anchors()[:1],
                    rationale,
                )
    # Reference evidence is evaluated sentence by sentence, not with a cue anywhere in a long proof.
    for unit in units:
        if unit.role in ("section", "bibliography"):
            continue
        if canonical.get(unit.id, unit.id) != unit.id:
            continue
        bounded_parts = statement_parts(unit) if unit.id in copies or unit.role == "definition" else []
        statement_end = len(" ".join(p["quote"] for p in bounded_parts)) if bounded_parts else None
        if len(unit.text) > 2400:
            diagnostic(
                "split_unit",
                "This source unit spans bounded parsing chunks. A sentence or dependency crossing a chunk boundary can be missed.",
                unit,
            )
        for sentence in nlp.get(unit.id, []):
            if statement_end is not None and sentence["end"] > statement_end:
                continue
            text = sentence["text"]
            refs = references(text)
            prev = list(PREVIOUS.finditer(text))
            if (unit.role in ("proof", "derivation") or CUE.search(text)) and re.search(
                r"\b(?:[A-Z][\w´’–-]+[’']s|[A-Z][\w´’–-]+[–-][A-Z][\w´’–-]+|interlacing|Chernoff)\s+(?:theorem|bound|inequality)\b",
                text,
            ):
                diagnostic(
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
            if anchors and all(a.passage_id in lead_ins for a in anchors):
                continue
            if sentence["negated"] or sentence["future"] or sentence["contrast"]:
                diagnostic(
                    "blocked_relation",
                    "Negation, proposed future work, comparison or see-also language prevents an automatic dependency.",
                    unit,
                    anchors,
                    excerpt=text,
                )
                continue
            # Numbered result mention alone is not evidence of a dependency.
            reasoning = unit.role in ("proof", "derivation") or unit.id in prose_proofs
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
                diagnostic(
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
                    diagnostic(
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
                    diagnostic(
                        "context_reference",
                        "The reference supplies context or an unclassified relation, not an established dependency cue.",
                        unit,
                        anchors,
                        excerpt=text,
                    )
                    continue
                target, problem = resolve(ref["kind"], ref["label"], unit)
                if problem:
                    problems = True
                    diagnostic(
                        problem,
                        f"{ref['kind']} {ref['label']} is missing or not unique.",
                        unit,
                        anchors,
                        excerpt=text,
                    )
                    continue
                if target.id in goals.get(unit.id, ()) or target.id == unit.id:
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
                    diagnostic(
                        "context_reference",
                        "A relative reference lacks a local dependency cue.",
                        unit,
                        anchors,
                        excerpt=text,
                    )
                    continue
                candidates = [
                    u
                    for u in units[: unit_index[unit.id]]
                    if u.role == match[1].lower()
                    and u.scope == unit.scope
                    and canonical.get(u.id, u.id) not in goals.get(unit.id, ())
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
                    diagnostic(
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
            source = node_by_unit.get(unit.id)
            if not source and (
                proof_subjects(text, refs)
                or not re.search(r"\b(?:derive|obtain|conclude|deduce|prove|show|establish)\w*\b", text, re.I)
            ):
                diagnostic(
                    "context_reference",
                    "A reference in descriptive prose was retained as context rather than promoted to a new conclusion.",
                    unit,
                    anchors,
                    excerpt=text,
                )
                continue
            if not source:
                source = add_node(
                    "claim",
                    unit,
                    text=text,
                    anchors=anchors,
                    suffix=f"claim-{sentence['start']}",
                    notes="Claim role follows a source sentence containing an explicit dependency cue.",
                )
            if reasoning:
                for target in targets:
                    edge(
                        source,
                        target_node(target),
                        "requires",
                        unit,
                        anchors,
                        "Explicit local result used by this reasoning step; premises are jointly required",
                    )
            elif len(targets) == 1:
                edge(
                    source,
                    target_node(targets[0]),
                    "requires" if unit.role in MATH or targets[0].role == "definition" else "derived_from",
                    unit,
                    anchors,
                    "Explicit local result dependency",
                )
            else:
                step = add_node(
                    "derivation",
                    unit,
                    text=text,
                    anchors=anchors,
                    suffix=f"joint-{sentence['start']}",
                    notes="Joint premise set; no single input is asserted sufficient.",
                )
                for target in targets:
                    edge(
                        step,
                        target_node(target),
                        "requires",
                        unit,
                        anchors,
                        "Explicit co-premise in a joint derivation",
                    )
                edge(
                    source, step, "derived_from", unit, anchors, "Conclusion uses the linked premises jointly"
                )
    has_argument = {e.source_key for e in edges if e.type in ("proved_by", "derived_from")}
    proof_links = {}
    reasoning = {}
    proof_inputs = {}
    for e in edges:
        if e.type in ("requires", "proved_by", "derived_from"):
            reasoning.setdefault(e.source_key, set()).add(e.target_key)
        if e.type == "proved_by":
            proof_links.setdefault(e.source_key, []).append(e)
        if e.type == "requires":
            proof_inputs.setdefault(e.source_key, {})[e.target_key] = e

    def reaches_output(start, output_keys):
        stack = [start]
        visited = set()
        while stack:
            key = stack.pop()
            if key in output_keys:
                return True
            if key in visited:
                continue
            visited.add(key)
            stack.extend(reasoning.get(key, ()))
        return False

    sections = [
        (section, match["number"].lower())
        for section in units
        if section.role == "section" and (match := SECTION.fullmatch(section.text))
    ]
    calculation_candidates = []
    sections_by_conclusion = {}
    for unit, ordinal, labels, number, pointer in calculation_pointers(units):
        keys = resolve_list(labels, unit)
        if not 2 <= len(keys) <= 4 or any(key not in node_by_unit for key in keys):
            continue
        for key in keys:
            sections_by_conclusion.setdefault(key, set()).add(number)
        calculation_candidates.append((unit, ordinal, keys, number, pointer))
    for unit, ordinal, keys, number, pointer in calculation_candidates:
        if any(len(sections_by_conclusion[key]) != 1 for key in keys):
            continue
        output_keys = {node_by_unit[key].key for key in keys}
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
            for u in units
            if u.role in MATH
            and u.section == section.text
            and u.id in node_by_unit
            and len(proof_links.get(node_by_unit[u.id].key, ())) == 1
        ]
        matched = match_calculation_results([unit_by_id[key] for key in keys], results)
        if not matched:
            continue
        result_keys = [node_by_unit[result.id].key for result in matched]
        proofs = [proof_links[key][0] for key in result_keys]
        premises = [proof_inputs.get(proof.target_key, {}) for proof in proofs]
        shared = set.intersection(*(set(inputs) for inputs in premises))
        if not shared or any(reaches_output(key, output_keys) for key in result_keys):
            continue
        shared_input = min(shared)
        for key, result, proof, inputs in zip(keys, matched, proofs, premises):
            conclusion = unit_by_id[key]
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
            edge(
                node_by_unit[key],
                node_by_unit[result.id],
                "derived_from",
                unit,
                anchors,
                "Inferred across passages from the calculation pointer, matching named topics and case counts, and independently located proof inputs",
                inferred=True,
            )
            reasoning.setdefault(node_by_unit[key].key, set()).add(node_by_unit[result.id].key)
        has_argument.update(output_keys)
    # Local grammatical rules for explicit derivation and procedure/result sentences.
    candidates = []
    for unit in units:
        if unit.role not in ("paragraph",):
            continue
        for sentence in nlp.get(unit.id, []):
            text = sentence["text"]
            if len(text) < 30:
                continue
            evidence = unit.anchors(sentence["start"], sentence["end"])
            if not evidence:
                continue
            if sentence["future"]:
                if re.search(r"\bwe\s+(?:propose|plan|intend|aim)", text, re.I):
                    add_node(
                        "hypothesis",
                        unit,
                        text=text,
                        anchors=evidence,
                        suffix=f"future-{sentence['start']}",
                        notes="Proposed future work, not an experiment already performed.",
                    )
                if re.search(r"\bexperiment|measur", text, re.I):
                    diagnostic(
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
                    diagnostic(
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
                premise = add_node(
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
                step = add_node(
                    "derivation", unit, text=text, anchors=evidence, suffix=f"step-{sentence['start']}"
                )
                result_anchors = unit.anchors(sentence["start"] + using.start("result"), sentence["end"])
                claim = add_node(
                    "claim",
                    unit,
                    text=using["result"],
                    anchors=result_anchors,
                    suffix=f"result-{sentence['start']}",
                )
                edge(
                    step,
                    premise,
                    "requires",
                    unit,
                    evidence,
                    "spaCy grammatical pattern plus an explicit input clause",
                )
                edge(
                    claim,
                    step,
                    "derived_from",
                    unit,
                    evidence,
                    "Source states a conclusion of this derivation step",
                )
            elif procedure:
                exp = add_node(
                    "experiment",
                    unit,
                    text=procedure["procedure"],
                    anchors=unit.anchors(
                        sentence["start"] + procedure.start("procedure"),
                        sentence["start"] + procedure.end("procedure"),
                    ),
                    suffix=f"exp-{sentence['start']}",
                )
                claim = add_node(
                    "experimental_claim",
                    unit,
                    text=procedure["result"],
                    anchors=unit.anchors(sentence["start"] + procedure.start("result"), sentence["end"]),
                    suffix=f"exp-result-{sentence['start']}",
                )
                edge(
                    claim,
                    exp,
                    "tested_by",
                    unit,
                    evidence,
                    "Explicitly performed procedure paired with its reported result",
                )
                edge(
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
    exp_summary = extract_experimental_structure(
        units,
        nlp,
        nodes,
        edges,
        add_node,
        edge,
        diagnostic,
        node_units,
        profile=profile,
    )
    # Keep generic introductory claims bounded, after labeled results and actual reasoning structures.
    pipeline_cfg = get_core_config().pipeline
    claim_cap = pipeline_cfg.generic_claim_cap
    existing_norm_quotes = {
        search_normalize(q) for n in nodes for q in (n.original_statement, *(a.quote for a in n.anchors))
    }
    for unit, sentence, evidence in candidates[:claim_cap]:
        ev_norm = search_normalize(evidence[0].quote)
        if any(n.original_statement == evidence[0].quote for n in nodes) or any(
            ev_norm == q or (len(ev_norm) > 40 and ev_norm in q) or (len(q) > 40 and q in ev_norm)
            for q in existing_norm_quotes
        ):
            continue
        experimental = (
            profile == "experimental"
            or exp_summary["active"]
            or bool(re.search(r"\bexperiment|measurement|detector|trials\b", sentence["text"], re.I))
        )
        added = add_node(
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
        diagnostic(
            "generic_claim_cap",
            f"{len(candidates) - claim_cap} additional generic claim sentences were omitted by the {claim_cap}-sentence selection limit.",
            candidates[claim_cap][0],
            candidates[claim_cap][2],
        )
    unit_records = [u.record() for u in units]
    alias_index = build_alias_index(unit_records)
    definition_glossary = build_definition_glossary(unit_records)

    # Promote unambiguous header-named result aliases (e.g., "Theorem 3.5 (Kotowski-Virag)") as inferred edges.
    generic_alias_keys = {"informal", "main theorem", "main result", "formal statement", "restatement"}
    alias_buckets = {}
    for entry in alias_index:
        if not entry.get("from_header") or entry["role"] not in (*MATH, "conjecture"):
            continue
        key = entry["key"]
        if len(key) < 8 or (len(key.split()) < 2 and "-" not in key) or key in generic_alias_keys:
            continue
        uid_target = canonical.get(entry["unit_id"], entry["unit_id"])
        if uid_target in node_by_unit:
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
    if unique_aliases:
        alias_cond_re = re.compile(
            r"^\s*(?:[^.;]{0,60}?,\s+)?\b(?:Assuming|Under|Provided(?:\s+that)?)\b([^.;]{3,220})",
            re.I,
        )
        for unit in units:
            unit_canon = canonical.get(unit.id, unit.id)
            if unit_canon != unit.id or unit.id not in node_by_unit:
                continue
            source = node_by_unit[unit.id]
            in_reasoning = unit.role in ("proof", "derivation") or unit.id in prose_proofs
            if not in_reasoning and unit.role not in (*MATH, "conjecture"):
                continue
            bounded_parts = statement_parts(unit) if unit.id in copies else []
            statement_end = len(" ".join(p["quote"] for p in bounded_parts)) if bounded_parts else None
            for sentence in nlp.get(unit.id, []):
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
                    if target_id == unit.id or target_id in goals.get(unit.id, ()):
                        continue
                    if not pat.search(scope_norm):
                        continue
                    target = unit_by_id[target_id]
                    t_node = target_node(target)
                    if not t_node or reaches_output(t_node.key, {source.key}):
                        continue
                    edge(
                        source,
                        t_node,
                        "requires",
                        unit,
                        anchors + target.anchors()[:1],
                        f"Inferred named-result dependency: '{title}' uniquely identifies this local statement",
                        inferred=True,
                    )
                    reasoning.setdefault(source.key, set()).add(t_node.key)

    for cycle in dependency_cycles(nodes, edges):
        diagnostics.append(
            {
                "kind": "dependency_cycle",
                "message": "A circular reasoning path was proposed. Inspect for mistaken references, goal/premise confusion or an explicitly joint proof; the pipeline does not validate it.",
                "node_keys": cycle,
                "anchors": [a.model_dump() for a in next(n for n in nodes if n.key == cycle[0]).anchors[:1]],
            }
        )
    if selection_omissions:
        diagnostics.append(
            {
                "kind": "node_cap",
                "message": f"{len(set(selection_omissions))} source units omitted by the {pipeline_cfg.max_nodes}-node proposal cap.",
                "unit_ids": sorted(set(selection_omissions)),
                "anchors": [],
            }
        )
    roles = {n.type.value for n in nodes}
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
        nodes=nodes,
        edges=edges,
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
        "node_units": node_units,
        "chunks": chunks,
        "diagnostics": diagnostics,
        "stats": {
            "passages": len(passages),
            "units": len(units),
            "chunks": len(chunks),
            "nodes": len(nodes),
            "edges": len(edges),
            "tokens": sum(d["tokens"] for d in parsed),
            "diagnostic_counts": counts,
            "analysis_seconds": round(time.perf_counter() - started, 4),
        },
        "extraction": result.model_dump(mode="json"),
    }
