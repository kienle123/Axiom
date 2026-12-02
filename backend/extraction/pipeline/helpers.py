"""Constants and pure reference/graph helpers for the CPU extraction pipeline."""

import re

from ..chunking import LABEL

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
