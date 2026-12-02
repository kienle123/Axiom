"""Structural unit promotion, proof goal linking, syntheses, formalizations, and prose proofs."""

import re

from ..chunking import MATH
from ..proof_links import (
    adjacent_derivations,
    appendix_proof_pointers,
    formalizations,
    implication_links,
    inline_prose_proofs,
    proof_locations,
    statement_parts,
    syntheses,
)
from .helpers import KINDS, references
from .state import PipelineState


def promote_structural_nodes(state: PipelineState) -> None:
    """Run Pass 1 structural node creation and explicit structural proof/synthesis linking."""
    # Pass 1: Prioritize labeled results, proofs, derivations, and experiments under the 200-node cap.
    primary_roles = (*MATH, "conjecture", "proof", "derivation", "experiment")
    secondary_roles = ("definition", "assumption")
    for allowed_roles in (primary_roles, secondary_roles):
        for unit in state.units:
            if unit.role in allowed_roles and state.canonical.get(unit.id, unit.id) == unit.id:
                notes = "Role follows an explicit source heading."
                text = None
                anchors = None
                if unit.id in state.copies:
                    text = " ".join(p["quote"] for p in statement_parts(unit))
                    anchors = unit.anchors(end=len(text)) + [
                        copy.anchors()[0] for copy in state.copies[unit.id][1:]
                    ]
                    notes += " Matching restatements are linked as additional source passages."
                node = state.add_node(
                    KINDS.get(unit.role, unit.role), unit, text=text, anchors=anchors, notes=notes
                )
                if node:
                    state.node_by_unit[unit.id] = node
            if allowed_roles is primary_roles and unit.label:
                state.definitions.setdefault((unit.role, unit.label.lower()), []).append(unit)

    # A proof's stated goal is not one of its premises.
    for unit in state.units:
        if unit.role != "proof" or (not unit.goal and not unit.extra_goals):
            continue
        goal_specs = []
        if unit.goal:
            goal_specs.append((unit.goal_kind, unit.goal, unit.goal_unit_id))
        for gk, gl in unit.extra_goals:
            goal_specs.append((gk, gl, None))
        for g_kind, g_label, g_unit_id in goal_specs:
            if g_unit_id:
                goal = state.unit_by_id[state.canonical.get(g_unit_id, g_unit_id)]
                anchors = unit.anchors()[:2] + state.unit_by_id[g_unit_id].anchors()[:1]
            else:
                goal, problem = state.resolve(g_kind, g_label, unit)
                if problem:
                    state.diagnostic(
                        problem, f"Proof goal {g_kind} {g_label} could not be resolved uniquely.", unit
                    )
                    continue
                anchors = unit.anchors()[:2]
            state.goals.setdefault(unit.id, set()).add(goal.id)
            state.proved.add(goal.id)
            state.edge(
                state.node_by_unit.get(goal.id),
                state.node_by_unit.get(unit.id),
                "proved_by",
                unit,
                anchors,
                "Proof heading or adjacent mathematical statement identifies the proof goal",
            )

    # Some authors give the proof as section prose following a restatement.
    for key, repeat, number, heading, locator, arguments in proof_locations(
        state.passages, state.units, state.copies
    ):
        if key in state.proved or key not in state.node_by_unit:
            continue
        goal = state.unit_by_id[key]
        title = f"Proof of {goal.role.title()} {goal.label} in Section {number}"
        excerpt = " ".join(a.quote for a in arguments)
        evidence = arguments + [heading, locator, repeat.anchors()[0]]
        proof = state.add_node(
            "proof",
            repeat,
            text=f"{title}. {excerpt}",
            anchors=evidence,
            suffix="section-proof",
            notes="The paper identifies this section as the proof. This node shows the opening argument; follow the source to read the section.",
        )
        state.edge(
            state.node_by_unit[key],
            proof,
            "proved_by",
            repeat,
            [locator, heading, arguments[0]],
            "The paper explicitly locates the proof in this section, which restates the same result and begins its argument",
        )
        if proof:
            state.proved.add(key)

    for unit, offset, text, anchors, premises, conclusions in syntheses(state.units):
        state.joint_derivation(
            unit,
            offset,
            text,
            anchors,
            state.resolve_list(premises, unit),
            state.resolve_list(conclusions, unit),
        )

    for unit, text, anchors, premises in adjacent_derivations(state.passages, state.units):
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
            target, problem = state.resolve(kind, label, unit)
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
                    state.canonical.get(other.id, other.id)
                    for role in MATH
                    for other in state.definitions.get((role, label), [])
                    if other.scope == unit.scope
                }
                if len(local) == 1:
                    candidate = state.unit_by_id[next(iter(local))]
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
        if len(inputs) > 1 and state.joint_derivation(
            unit, "preceding", text, anchors, inputs, [state.canonical.get(unit.id, unit.id)], corrections
        ):
            state.lead_ins.add(anchors[0].passage_id)

    for unit, targets_text, header_anchors, reverse in formalizations(state.units):
        if state.canonical.get(unit.id, unit.id) != unit.id:
            continue
        unit_node = state.node_by_unit.get(unit.id)
        if not unit_node:
            continue
        refs = references(targets_text)
        if not refs or any(ref["external"] for ref in refs):
            continue
        for ref in refs:
            target, problem = state.resolve(ref["kind"], ref["label"], unit)
            if problem or target is None or target.id == unit.id:
                continue
            if reverse:
                state.edge(
                    state.target_node(target),
                    unit_node,
                    "derived_from",
                    unit,
                    header_anchors + target.anchors()[:1],
                    "Formal result header explicitly names the informal result it formalizes",
                )
            else:
                state.edge(
                    unit_node,
                    state.target_node(target),
                    "derived_from",
                    unit,
                    header_anchors + target.anchors()[:1],
                    "Result header explicitly points to its formal or proved statement",
                )

    for unit, goal_text, targets_text, anchors, rationale in appendix_proof_pointers(
        state.units, state.nlp, canonical=state.canonical
    ):
        goal_refs = references(goal_text)
        target_refs = references(targets_text)
        if len(goal_refs) != 1 or not target_refs or any(r["external"] for r in [*goal_refs, *target_refs]):
            continue
        goal_unit, goal_prob = state.resolve(goal_refs[0]["kind"], goal_refs[0]["label"], unit)
        if goal_prob or goal_unit is None:
            continue
        goal_id = state.canonical.get(goal_unit.id, goal_unit.id)
        source = state.node_by_unit.get(goal_id)
        if not source:
            continue
        for ref in target_refs:
            target, problem = state.resolve(ref["kind"], ref["label"], unit)
            if problem or target is None or state.canonical.get(target.id, target.id) == goal_id:
                continue
            state.edge(
                source,
                state.target_node(target),
                "derived_from",
                unit,
                anchors + target.anchors()[:1],
                rationale,
            )

    for unit, goal_text, prose_anchors in inline_prose_proofs(state.units, canonical=state.canonical):
        goal_refs = references(goal_text)
        if len(goal_refs) != 1 or goal_refs[0]["external"]:
            continue
        goal_unit, goal_prob = state.resolve(goal_refs[0]["kind"], goal_refs[0]["label"], unit)
        if goal_prob or goal_unit is None:
            continue
        goal_id = state.canonical.get(goal_unit.id, goal_unit.id)
        if goal_id in state.proved or goal_id not in state.node_by_unit or unit.id in state.node_by_unit:
            continue
        proof_node = state.add_node(
            "proof",
            unit,
            notes="Prose section explicitly begins by proving this result.",
        )
        if not proof_node:
            continue
        state.node_by_unit[unit.id] = proof_node
        state.prose_proofs.add(unit.id)
        state.goals.setdefault(unit.id, set()).add(goal_id)
        state.proved.add(goal_id)
        state.edge(
            state.node_by_unit[goal_id],
            proof_node,
            "proved_by",
            unit,
            prose_anchors + goal_unit.anchors()[:1],
            "The prose block explicitly opens by proving this result",
        )

    for unit, inputs_text, outputs_text, anchors, rationale in implication_links(
        state.units, state.nlp, canonical=state.canonical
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
            target, problem = state.resolve(r["kind"], r["label"], unit)
            if not problem and target is not None and target not in in_units:
                in_units.append(target)
        out_units = []
        for r in out_refs:
            target, problem = state.resolve(r["kind"], r["label"], unit)
            if not problem and target is not None and target not in out_units:
                out_units.append(target)
        for out_u in out_units:
            out_id = state.canonical.get(out_u.id, out_u.id)
            source = state.node_by_unit.get(out_id)
            if not source:
                continue
            for in_u in in_units:
                if state.canonical.get(in_u.id, in_u.id) == out_id:
                    continue
                state.edge(
                    source,
                    state.target_node(in_u),
                    "derived_from",
                    unit,
                    anchors + out_u.anchors()[:1],
                    rationale,
                )
