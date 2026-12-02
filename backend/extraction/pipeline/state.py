"""Shared mutable state and node/edge/resolution builders for CPU extraction."""

import re

from ...core.config import get_config as get_core_config
from ...core.models import ExtractedEdge, ExtractedNode, NodeType
from ..chunking import MATH
from .helpers import KINDS, PIPELINE_VERSION, references


class PipelineState:
    """Holds per-run extraction artifacts, symbol tables, and node/edge mutation helpers."""

    def __init__(self, passages, units, diagnostics, copies, canonical, nlp):
        self.passages = passages
        self.units = units
        self.diagnostics = diagnostics
        self.copies = copies
        self.canonical = canonical
        self.nlp = nlp
        self.unit_by_id = {u.id: u for u in units}
        self.unit_index = {u.id: i for i, u in enumerate(units)}
        self.nodes: list[ExtractedNode] = []
        self.edges: list[ExtractedEdge] = []
        self.node_by_unit: dict[str, ExtractedNode] = {}
        self.node_units: dict[str, str] = {}
        self.seen_nodes: dict[tuple, ExtractedNode] = {}
        self.seen_edges: set[tuple[str, str, str]] = set()
        self.definitions: dict[tuple[str, str], list] = {}
        self.goals: dict[str, set[str]] = {}
        self.proved: set[str] = set()
        self.lead_ins: set[str] = set()
        self.prose_proofs: set[str] = set()
        self.reasoning: dict[str, set[str]] = {}
        self.selection_omissions: list[str] = []

    def diagnostic(self, kind, message, unit, anchors=None, **extra):
        self.diagnostics.append(
            {
                "kind": kind,
                "message": message,
                "unit_id": unit.id,
                "page": unit.page,
                "anchors": [a.model_dump() for a in (anchors or unit.anchors()[:1])],
                **extra,
            }
        )

    def add_node(self, kind, unit, text=None, anchors=None, suffix="", notes=""):
        pipeline_cfg = get_core_config().pipeline
        text = text or unit.text
        identity = (kind, unit.id, suffix)
        if identity in self.seen_nodes:
            return self.seen_nodes[identity]
        if len(self.nodes) >= pipeline_cfg.max_nodes:
            self.selection_omissions.append(unit.id)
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
            key=f"u{len(self.nodes)}",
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
        self.nodes.append(node)
        self.seen_nodes[identity] = node
        self.node_units[node.key] = unit.id
        if math_gap:
            self.diagnostic(
                "math_text_gap",
                "A mathematical expression appears incomplete in the stored text. The source PDF must be checked; no expression was reconstructed.",
                unit,
                evidence[:2],
            )
        if conditions and unit.role in MATH | {"conjecture"}:
            self.diagnostic(
                "conditional_statement",
                "This statement has explicit conditions; those conditions are retained but may not be linked to separate assumption/hypothesis nodes.",
                unit,
                evidence[:1],
            )
        if truncated:
            self.diagnostic(
                "truncated_node",
                "The displayed node is an excerpt of a longer source unit.",
                unit,
                evidence[:1],
            )
        return node

    def edge(self, source, target, kind, unit, anchors, rule, *, inferred=False):
        pipeline_cfg = get_core_config().pipeline
        if not source or not target or source.key == target.key:
            return
        token = (source.key, target.key, kind)
        if token in self.seen_edges:
            return
        if len(self.edges) >= pipeline_cfg.max_edges:
            self.diagnostic(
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
        self.edges.append(
            ExtractedEdge(
                source_key=source.key,
                target_key=target.key,
                type=kind,
                rationale=rule + "." + qualifier,
                anchors=[a.model_copy(deep=True) for a in anchors[:20]],
            )
        )
        self.seen_edges.add(token)

    def target_node(self, unit):
        unit = self.unit_by_id[self.canonical.get(unit.id, unit.id)]
        if unit.id not in self.node_by_unit:
            self.node_by_unit[unit.id] = self.add_node(
                KINDS.get(unit.role, unit.role),
                unit,
                notes="Explicitly referenced source object; equation-label recovery remains heuristic.",
            )
        return self.node_by_unit.get(unit.id)

    def resolve(self, kind, label, source):
        candidates = self.definitions.get((kind, label.lower()), [])
        same = [u for u in candidates if u.scope == source.scope]
        # A similarly numbered result introduced later in this appendix is not
        # sufficient to disambiguate an unqualified cross-appendix reference.
        if same and (
            len(candidates) == len(same)
            or any(u.parts[0]["ordinal"] <= source.parts[0]["ordinal"] for u in same)
        ):
            candidates = same
        candidates = list(dict.fromkeys(self.canonical.get(u.id, u.id) for u in candidates))
        if len(candidates) == 1:
            return self.unit_by_id[candidates[0]], None
        return None, "ambiguous_reference" if candidates else "unresolved_reference"

    def resolve_list(self, text, source):
        refs = references(text)
        if not refs or any(ref["external"] for ref in refs):
            return []
        targets = [self.resolve(ref["kind"], ref["label"], source)[0] for ref in refs]
        return list(dict.fromkeys(target.id if target else None for target in targets))

    def joint_derivation(self, unit, offset, text, anchors, inputs, outputs, corrections=None):
        if not inputs or not outputs or any(key not in self.node_by_unit for key in inputs + outputs):
            return False
        if set(inputs) & set(outputs):
            return False
        step = self.add_node(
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
            self.edge(
                step,
                self.node_by_unit[source],
                "requires",
                unit,
                anchors,
                rationale,
                inferred=bool(correction),
            )
        for output in outputs:
            self.edge(
                self.node_by_unit[output],
                step,
                "derived_from",
                unit,
                anchors,
                "The paper names this result as a conclusion of the joint derivation",
            )
        return True

    def reaches_output(self, start, output_keys):
        stack = [start]
        visited = set()
        while stack:
            key = stack.pop()
            if key in output_keys:
                return True
            if key in visited:
                continue
            visited.add(key)
            stack.extend(self.reasoning.get(key, ()))
        return False
