import type { components } from './api.generated';

export type NodeKind = components['schemas']['NodeType'];
export type RelationKind = components['schemas']['Relationship'];
export type Anchor = components['schemas']['Anchor'];
export type Evaluations = Required<components['schemas']['Evaluations']>;
export type Assessment = Evaluations['extraction_fidelity'];
export type Knowledge = Required<components['schemas']['Knowledge']>;

export type ApiExtractionRequest = components['schemas']['ExtractionRequest'];
export type ApiReview = components['schemas']['Review'];
export type ApiEdit = components['schemas']['Edit'];
export type ApiNodePresentation = components['schemas']['NodePresentation'];

export type ExtractionAccuracy = 'proposed' | 'confirmed' | 'corrected' | 'rejected';
export type ScientificAssessment = 'unassessed' | 'supported' | 'questionable' | 'disputed';
export type PersonalUnderstanding = 'unfamiliar' | 'understood' | 'revisit';

export interface ReadingReviewAxes {
  extraction_accuracy: ExtractionAccuracy;
  scientific_assessment: ScientificAssessment;
  personal_understanding: PersonalUnderstanding;
}

export type PaperReadingState = components['schemas']['PaperReadingStatePayload'];

export interface PaperReadingStateResponse {
  document_id: string;
  state: PaperReadingState;
  version: number;
  updated_at: string | null;
  has_saved_state: boolean;
}

export type PaperNotePayload = components['schemas']['PaperNotePayload'];

export interface PaperNoteRecord {
  id: string;
  document_id: string;
  entity_id: string | null;
  kind: 'paper_card' | 'node_takeaway' | 'selection_note';
  payload: PaperNotePayload;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PaperNotesResponse {
  document_id: string;
  paper_card: PaperNoteRecord | null;
  node_takeaways: Record<string, PaperNoteRecord>;
  selection_notes: PaperNoteRecord[];
}

export interface GraphNode extends Knowledge {
  id: string;
  document_id: string | null;
  version: number;
  candidate: boolean;
  run_id?: string | null;
  retained?: boolean;
  review_status: 'pending' | 'accepted';
  created_at: string;
  name?: string;
  summary?: string;
  collapsed?: boolean;
  graph_version?: number;
  reading_review?: ReadingReviewAxes;
}

export type EdgeOrigin = 'extraction' | 'extraction_inferred' | 'scattered_support' | 'cross_paper' | 'user';

export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  rationale: string;
  candidate?: boolean;
  structural?: boolean;
  origin?: EdgeOrigin;
  inferred?: boolean;
  version?: number;
  graph_version?: number;
  document_id?: string | null;
  run_id?: string | null;
  retained?: boolean;
  human_authored?: boolean;
  anchors?: Anchor[];
  premise_group?: components['schemas']['PremiseGroup'] | null;
}

export function edgeOrigin(edge: Pick<GraphEdge, 'origin' | 'human_authored' | 'rationale'>): EdgeOrigin {
  if (edge.origin) return edge.origin;
  if (edge.human_authored) return 'user';
  const rationale = edge.rationale || '';
  if (rationale.startsWith('Suggested by offline scattered-support retrieval')) return 'scattered_support';
  if (rationale.startsWith('Inferred named-result dependency:')) return 'extraction_inferred';
  if (rationale.startsWith('Cites [')) return 'cross_paper';
  return 'extraction';
}

export function edgeOriginLabel(
  edge: Pick<GraphEdge, 'origin' | 'human_authored' | 'rationale' | 'candidate'>,
): string {
  const origin = edgeOrigin(edge);
  if (origin === 'user') return 'User-added';
  if (origin === 'scattered_support')
    return edge.candidate ? 'Gaps scattered-support proposal' : 'Gaps scattered-support link';
  if (origin === 'cross_paper') return edge.candidate ? 'Cross-paper proposal' : 'Cross-paper link';
  if (origin === 'extraction_inferred')
    return edge.candidate ? 'Inferred alias proposal' : 'Inferred alias link';
  return edge.candidate ? 'Extraction proposal' : 'Extracted link';
}

export type NodePresentation = {
  name?: string;
  summary?: string;
  collapsed?: boolean;
  expected_graph_version: number;
};

export interface Paper {
  id: string;
  title: string;
  authors: string;
  pages: number;
  filename: string;
  candidates: number;
  reviewed: number;
  warnings: string[];
  metadata: {
    page_sizes: [number, number][];
    parser: string;
    zotero_sources?: { title: string; url: string; doi: string; attachment_url: string }[];
  };
  project_ids: string[];
}

export interface Passage {
  id: string;
  page: number;
  bbox: [number, number, number, number];
  text: string;
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface SemanticReport {
  status: 'complete' | 'unavailable' | 'no_queries';
  model?: string;
  message?: string;
  suggestions: {
    reason: string;
    page?: number;
    anchors: Knowledge['anchors'];
    matches: {
      unit_id: string;
      role: string;
      label: string;
      page: number;
      score: number;
      anchors: Knowledge['anchors'];
      facet?: string;
      channels?: string[];
      bridge?: string[];
      ppr_score?: number;
      cycle_warning?: boolean;
    }[];
  }[];
}

export interface SupportProposalResponse {
  proposed: number;
  skipped: number;
  min_score: number;
  proposals: {
    id: string;
    source: string;
    target: string;
    type: string;
    score: number;
  }[];
}

export interface Run {
  id: string;
  mode: string;
  status: string;
  created_at: string;
  error?: string;
  config: {
    coverage: string;
    passage_count: number;
    total_passages: number;
    model: string;
    paper_kind?: string;
    relationship_count?: number;
    use_tex_references?: boolean;
    source_tex?: {
      edges_added?: number;
      references_considered?: number;
      skipped?: Record<string, number>;
      error?: string;
    };
    semantic?: SemanticReport;
  };
  output: string | null;
}

export interface Revision {
  id: string;
  action: string;
  version: number;
  note: string;
  created_at: string;
  before: Knowledge | null;
  after: Knowledge;
}

export interface Project {
  id: string;
  name: string;
  description: string;
  version: number;
  document_ids: string[];
}

export interface OverviewNode {
  id: string;
  project_id: string;
  kind: 'paper' | 'idea';
  document_id: string | null;
  title: string;
  notes: string;
  x: number;
  y: number;
  version: number;
}

export interface OverviewEdge {
  id: string;
  project_id: string;
  source: string;
  target: string;
  label: string;
  notes: string;
  version: number;
  archived: number;
}

export interface Overview {
  project: Project;
  nodes: OverviewNode[];
  edges: OverviewEdge[];
}

export interface Citation {
  id: string;
  document_id: string;
  label: string;
  raw_text: string;
  anchors: Anchor[];
  pages: number[];
  doi: string | null;
  arxiv: string | null;
  url: string | null;
  linked_document_id: string | null;
  version: number;
}

export const kinds: NodeKind[] = [
  'claim',
  'concept',
  'assumption',
  'mathematical_relation',
  'method',
  'model',
  'evidence',
  'derivation',
  'hypothesis',
  'theorem',
  'lemma',
  'proposition',
  'corollary',
  'proof',
  'experiment',
  'experimental_claim',
];

export const relations: RelationKind[] = [
  'requires',
  'derived_from',
  'supports',
  'contradicts',
  'generalizes',
  'specializes',
  'approximates',
  'equivalent_to',
  'investigates',
  'uses_method',
  'measured_by',
  'proved_by',
  'tested_by',
  'reported_in',
];

export const humanize = (s: string) => s.replaceAll('_', ' ');

export function toKnowledge(node: GraphNode): Knowledge {
  const {
    type,
    statement,
    original_statement,
    domain,
    concepts,
    assumptions,
    conditions,
    parameters,
    units,
    uncertainty,
    latex,
    interpretation,
    anchors,
    evaluations,
    notes,
  } = node;
  return {
    type,
    statement,
    original_statement,
    domain,
    concepts,
    assumptions,
    conditions,
    parameters,
    units,
    uncertainty,
    latex,
    interpretation,
    anchors,
    evaluations,
    notes,
  };
}
