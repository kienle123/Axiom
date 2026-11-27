export type NodeKind =
  | 'claim'
  | 'concept'
  | 'assumption'
  | 'mathematical_relation'
  | 'method'
  | 'model'
  | 'evidence'
  | 'source'
  | 'derivation'
  | 'hypothesis'
  | 'theorem'
  | 'lemma'
  | 'proposition'
  | 'corollary'
  | 'proof'
  | 'experiment'
  | 'experimental_claim';
export type Assessment = 'unknown' | 'supported' | 'challenged' | 'not_established';
export interface Knowledge {
  type: NodeKind;
  statement: string;
  original_statement: string;
  domain: string;
  concepts: string[];
  assumptions: string[];
  conditions: string;
  parameters: string;
  units: string;
  uncertainty: string;
  latex: string | null;
  interpretation: 'author_assertion' | 'observation' | 'human_interpretation' | 'hypothesis' | 'unknown';
  anchors: { passage_id: string; quote: string }[];
  evaluations: {
    extraction_fidelity: Assessment;
    evidence_quality: Assessment;
    scientific_validity: Assessment;
  };
  notes: string;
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
}
export interface GraphEdge {
  id: string;
  source: string;
  target: string;
  type: string;
  rationale: string;
  candidate?: boolean;
  structural?: boolean;
  version?: number;
  graph_version?: number;
  document_id?: string | null;
  run_id?: string | null;
  retained?: boolean;
  human_authored?: boolean;
  anchors?: { passage_id: string; quote: string }[];
}
export interface NodePresentation {
  name?: string;
  summary?: string;
  collapsed?: boolean;
  expected_graph_version: number;
}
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
    }[];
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
  anchors: { passage_id: string; quote: string }[];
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
export const relations = [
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
