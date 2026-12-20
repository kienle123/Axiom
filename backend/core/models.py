"""Versioned contracts shared by extraction, review, and portable exports."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = "4.0"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NodeType(StrEnum):
    concept = "concept"
    claim = "claim"
    assumption = "assumption"
    relation = "mathematical_relation"
    method = "method"
    model = "model"
    evidence = "evidence"
    source = "source"
    derivation = "derivation"
    hypothesis = "hypothesis"
    theorem = "theorem"
    lemma = "lemma"
    proposition = "proposition"
    corollary = "corollary"
    proof = "proof"
    experiment = "experiment"
    experimental_claim = "experimental_claim"


class Relationship(StrEnum):
    requires = "requires"
    derived_from = "derived_from"
    supports = "supports"
    contradicts = "contradicts"
    generalizes = "generalizes"
    specializes = "specializes"
    approximates = "approximates"
    equivalent_to = "equivalent_to"
    investigates = "investigates"
    uses_method = "uses_method"
    measured_by = "measured_by"
    reported_in = "reported_in"
    proved_by = "proved_by"
    tested_by = "tested_by"


Assessment = Literal["unknown", "supported", "challenged", "not_established"]
ExtractionAccuracy = Literal["proposed", "confirmed", "corrected", "rejected"]
ScientificAssessment = Literal["unassessed", "supported", "questionable", "disputed"]
PersonalUnderstanding = Literal["unfamiliar", "understood", "revisit"]
AnchorRole = Literal["statement", "proof", "application"]
AnchorPrecision = Literal["exact", "paragraph", "caption", "panel", "page"]
PremiseLogic = Literal["joint_and", "alternative_route"]
VisualizationModality = Literal[
    "anatomy", "derivation", "quantitative_plot", "stress_test", "toy_template", "toy_applet"
]
VisualizationEpistemic = Literal["exact_paper", "derived_from_graph", "illustrative_toy"]
VisualizationAuthorSource = Literal["tier0", "mcp", "in_app_llm", "user"]
VisualizationReviewState = Literal["unreviewed", "verified", "flagged"]
PaperNoteKind = Literal["paper_card", "node_takeaway", "selection_note"]


class Evaluations(StrictModel):
    extraction_fidelity: Assessment = "unknown"
    evidence_quality: Assessment = "unknown"
    scientific_validity: Assessment = "unknown"


class ReadingReviewAxes(StrictModel):
    """R1 3-axis reading review view mapped backward-compatibly from Evaluations."""

    extraction_accuracy: ExtractionAccuracy = "proposed"
    scientific_assessment: ScientificAssessment = "unassessed"
    personal_understanding: PersonalUnderstanding = "unfamiliar"


_ASSESSMENT_TO_R1_SCIENTIFIC: dict[Assessment, ScientificAssessment] = {
    "unknown": "unassessed",
    "supported": "supported",
    "not_established": "questionable",
    "challenged": "disputed",
}
_R1_SCIENTIFIC_TO_ASSESSMENT: dict[ScientificAssessment, Assessment] = {
    "unassessed": "unknown",
    "supported": "supported",
    "questionable": "not_established",
    "disputed": "challenged",
}


def map_evaluations_to_r1(
    evaluations: Evaluations,
    *,
    review_status: Literal["pending", "accepted", "rejected"] = "pending",
    corrected: bool = False,
    personal_understanding: PersonalUnderstanding = "unfamiliar",
) -> ReadingReviewAxes:
    """Project legacy Evaluations into independent R1 axes without mutating stored records."""
    if review_status == "rejected":
        accuracy: ExtractionAccuracy = "rejected"
    elif review_status == "accepted":
        accuracy = "corrected" if corrected else "confirmed"
    else:
        accuracy = "proposed"
    return ReadingReviewAxes(
        extraction_accuracy=accuracy,
        scientific_assessment=_ASSESSMENT_TO_R1_SCIENTIFIC[evaluations.scientific_validity],
        personal_understanding=personal_understanding,
    )


def map_r1_scientific_to_assessment(value: ScientificAssessment) -> Assessment:
    """Map an R1 scientific assessment choice back to the legacy Assessment enum."""
    return _R1_SCIENTIFIC_TO_ASSESSMENT[value]


class Anchor(StrictModel):
    passage_id: str
    quote: str = Field(min_length=1, max_length=12000)
    role: AnchorRole | None = None
    precision: AnchorPrecision | None = None


class PremiseGroup(StrictModel):
    group_id: str = Field(min_length=1, max_length=100)
    logic: PremiseLogic = "joint_and"
    label: str = Field(default="", max_length=300)


class Knowledge(StrictModel):
    type: NodeType = NodeType.claim
    statement: str = Field(min_length=3, max_length=12000)
    original_statement: str = Field(default="", max_length=12000)
    domain: str = Field(default="physics", max_length=200)
    concepts: list[str] = Field(default_factory=list, max_length=100)
    assumptions: list[str] = Field(default_factory=list, max_length=100)
    conditions: str = Field(default="unknown", max_length=12000)
    parameters: str = Field(default="unknown", max_length=12000)
    units: str = Field(default="unknown", max_length=1000)
    uncertainty: str = Field(default="unknown", max_length=12000)
    latex: str | None = Field(default=None, max_length=12000)
    interpretation: Literal[
        "author_assertion", "observation", "human_interpretation", "hypothesis", "unknown"
    ] = "unknown"
    anchors: list[Anchor] = Field(default_factory=list, max_length=100)
    evaluations: Evaluations = Field(default_factory=Evaluations)
    notes: str = Field(default="", max_length=12000)


class ExtractedNode(Knowledge):
    key: str = Field(min_length=1, max_length=100)


class ExtractedEdge(StrictModel):
    source_key: str
    target_key: str
    type: Relationship
    rationale: str = Field(min_length=3, max_length=12000)
    anchors: list[Anchor] = Field(min_length=1, max_length=20)
    premise_group: PremiseGroup | None = None


PaperKind = Literal["unknown", "proof", "derivation", "experimental", "mixed"]


def validate_relationship_roles(source, target, relation):
    if relation == "reported_in":
        if source == NodeType.source or target != NodeType.source:
            raise ValueError("reported_in must connect scientific knowledge to its source document")
        return
    if source == NodeType.source or target == NodeType.source:
        raise ValueError("Document provenance is recorded with reported_in, not a scientific dependency")
    if relation == "uses_method" and target != NodeType.method:
        raise ValueError("uses_method must point to a method")
    if relation == "measured_by" and target not in (NodeType.method, NodeType.experiment):
        raise ValueError("measured_by must point to a method or experiment")
    if relation == "proved_by" and (
        source
        not in (NodeType.theorem, NodeType.lemma, NodeType.proposition, NodeType.corollary, NodeType.claim)
        or target != NodeType.proof
    ):
        raise ValueError("proved_by must connect a mathematical claim to a proof")
    if relation == "tested_by" and (source != NodeType.experimental_claim or target != NodeType.experiment):
        raise ValueError("tested_by must connect an experimental claim to a performed experiment")


class Extraction(StrictModel):
    paper_kind: PaperKind = "unknown"
    understanding: str = Field(max_length=12000)
    nodes: list[ExtractedNode] = Field(max_length=200)
    edges: list[ExtractedEdge] = Field(default_factory=list, max_length=600)
    limitations: list[str] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def references(self):
        keys = [n.key for n in self.nodes]
        if len(set(keys)) != len(keys):
            raise ValueError("Duplicate candidate keys")
        for node in self.nodes:
            if node.type == NodeType.source:
                raise ValueError("Sources are created by ingestion, never by the model")
            if not node.anchors or not node.original_statement:
                raise ValueError("Every extracted node needs an original statement and source anchors")
            if node.evaluations != Evaluations():
                raise ValueError("Extraction cannot assign scientific or review assessments")
        node_types = {n.key: n.type for n in self.nodes}
        for edge in self.edges:
            if edge.source_key not in keys or edge.target_key not in keys:
                raise ValueError("Relationship references an unknown candidate")
            if edge.source_key == edge.target_key:
                raise ValueError("Self relationships are not supported")
            validate_relationship_roles(node_types[edge.source_key], node_types[edge.target_key], edge.type)
        return self


class Review(StrictModel):
    action: Literal["accept", "reject"]
    expected_version: int = Field(ge=1)
    knowledge: Knowledge | None = None
    note: str = Field(default="", max_length=12000)


class NodePresentation(StrictModel):
    expected_graph_version: int = Field(default=0, ge=0)
    name: str | None = Field(default=None, max_length=160)
    summary: str | None = Field(default=None, max_length=1200)
    collapsed: bool | None = None


class Edit(StrictModel):
    expected_version: int = Field(ge=1)
    knowledge: Knowledge
    note: str = Field(default="", max_length=12000)
    presentation: NodePresentation | None = None


class ExtractionRequest(StrictModel):
    paper_kind: Literal["auto", "proof", "derivation", "experimental", "mixed"] = "auto"
    mode: Literal["offline", "model"] = "offline"
    allow_transmission: bool = False
    use_tex_references: bool = True
    use_semantic_retrieval: bool = False


class EdgeInput(StrictModel):
    source: str
    target: str
    type: Relationship
    rationale: str = Field(min_length=3, max_length=12000)
    premise_group: PremiseGroup | None = None


class ManualNode(StrictModel):
    document_id: str | None = None
    knowledge: Knowledge
    presentation: NodePresentation | None = None


class PaperReadingStatePayload(StrictModel):
    """Per-paper M1 Resume Investigation state persisted in paper_reading_state."""

    selected_node_id: str | None = Field(default=None, max_length=200)
    route_id: str | None = Field(default=None, max_length=200)
    dependency_direction: Literal["upstream", "downstream", "both"] | None = None
    dependency_path: list[str] = Field(default_factory=list, max_length=100)
    layout_mode: str | None = Field(default=None, max_length=64)
    zoom: float | None = Field(default=None, gt=0, le=20)
    pan_x: float | None = None
    pan_y: float | None = None
    expanded_steps: list[str] = Field(default_factory=list, max_length=200)
    pdf_page: int | None = Field(default=None, ge=1)
    pdf_scroll_top: float | None = Field(default=None, ge=0)
    active_visualization_id: str | None = Field(default=None, max_length=200)
    active_visualization_modality: VisualizationModality | None = None
    active_question: str = Field(default="", max_length=4000)


class PaperNotePayload(StrictModel):
    """M2 personal memory card, per-node takeaway, or selection note payload."""

    in_own_words: str = Field(default="", max_length=12000)
    clever_step: str = Field(default="", max_length=12000)
    must_be_true: str = Field(default="", max_length=12000)
    remains_unconvincing: str = Field(default="", max_length=12000)
    why_read: str = Field(default="", max_length=12000)
    how_to_use: str = Field(default="", max_length=12000)
    takeaway: str = Field(default="", max_length=12000)
    quote: str | None = Field(default=None, max_length=12000)
    page: int | None = Field(default=None, ge=1)
    passage_id: str | None = Field(default=None, max_length=200)
