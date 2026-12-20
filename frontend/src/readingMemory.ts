import { connectionGroups, sourceOrder, traceIds } from './graphNavigation';
import { nodeName } from './graphPresentation';
import { nodeFirstPage } from './argumentProjection';
import type {
  Graph,
  GraphNode,
  Paper,
  PaperNotePayload,
  Passage,
  ReadingReviewAxes,
  ScientificAssessment,
} from './types';

export type RecapBudget = '30s' | '2m' | '5m';

export const MEMORY_PROMPTS: ReadonlyArray<{
  key: 'in_own_words' | 'clever_step' | 'must_be_true' | 'remains_unconvincing' | 'why_read' | 'how_to_use';
  label: string;
  placeholder: string;
}> = [
  {
    key: 'in_own_words',
    label: 'What is the paper saying in my own words?',
    placeholder: 'State the core claim without jargon…',
  },
  {
    key: 'clever_step',
    label: 'What is the clever step?',
    placeholder: 'Which trick, construction, or control makes it work?',
  },
  {
    key: 'must_be_true',
    label: 'What must be true for it to work?',
    placeholder: 'Regime, assumption, or hidden hypothesis…',
  },
  {
    key: 'remains_unconvincing',
    label: 'What remains unconvincing?',
    placeholder: 'Gaps, edge cases, or unverified steps…',
  },
  {
    key: 'why_read',
    label: 'Why did I read this paper?',
    placeholder: 'Question or project context that led here…',
  },
  {
    key: 'how_to_use',
    label: 'How could I use it?',
    placeholder: 'Next idea, comparison, or proof step…',
  },
];

export const EMPTY_PAPER_NOTE_PAYLOAD: PaperNotePayload = {
  in_own_words: '',
  clever_step: '',
  must_be_true: '',
  remains_unconvincing: '',
  why_read: '',
  how_to_use: '',
  takeaway: '',
  quote: null,
  page: null,
  passage_id: null,
};

export function normalizeNotePayload(payload?: Partial<PaperNotePayload> | null): PaperNotePayload {
  return {
    in_own_words: typeof payload?.in_own_words === 'string' ? payload.in_own_words : '',
    clever_step: typeof payload?.clever_step === 'string' ? payload.clever_step : '',
    must_be_true: typeof payload?.must_be_true === 'string' ? payload.must_be_true : '',
    remains_unconvincing:
      typeof payload?.remains_unconvincing === 'string' ? payload.remains_unconvincing : '',
    why_read: typeof payload?.why_read === 'string' ? payload.why_read : '',
    how_to_use: typeof payload?.how_to_use === 'string' ? payload.how_to_use : '',
    takeaway: typeof payload?.takeaway === 'string' ? payload.takeaway : '',
    quote: typeof payload?.quote === 'string' ? payload.quote : null,
    page: typeof payload?.page === 'number' ? payload.page : null,
    passage_id: typeof payload?.passage_id === 'string' ? payload.passage_id : null,
  };
}

export function hasNoteContent(payload?: PaperNotePayload | null): boolean {
  if (!payload) return false;
  return Boolean(
    payload.takeaway?.trim() ||
    payload.in_own_words?.trim() ||
    payload.clever_step?.trim() ||
    payload.must_be_true?.trim() ||
    payload.remains_unconvincing?.trim() ||
    payload.why_read?.trim() ||
    payload.how_to_use?.trim() ||
    payload.quote?.trim(),
  );
}

const SCIENTIFIC_MAP: Record<GraphNode['evaluations']['scientific_validity'], ScientificAssessment> = {
  unknown: 'unassessed',
  supported: 'supported',
  not_established: 'questionable',
  challenged: 'disputed',
};

/** Fallback matching backend map_evaluations_to_r1 when node.reading_review is omitted. */
export function resolveNodeReadingReview(node: GraphNode): ReadingReviewAxes {
  if (node.reading_review) return node.reading_review;
  const accuracy = node.candidate ? 'proposed' : node.version > 2 ? 'corrected' : 'confirmed';
  return {
    extraction_accuracy: accuracy,
    scientific_assessment: SCIENTIFIC_MAP[node.evaluations.scientific_validity] ?? 'unassessed',
    personal_understanding: 'unfamiliar',
  };
}

export type RecapNodeLink = {
  id: string;
  label: string;
  type: GraphNode['type'];
  page?: number;
  node: GraphNode;
};

export type TimedRecap = {
  anchor: RecapNodeLink | null;
  insight: string;
  caveat: string;
  caveatRecorded: boolean;
  takeaway: string;
  prerequisites: RecapNodeLink[];
  consequences: RecapNodeLink[];
  supporting: RecapNodeLink[];
  assumptions: string[];
  traceNodes: RecapNodeLink[];
  equations: Array<{ label: string; latex: string; page?: number; node: GraphNode }>;
  limitations: string[];
  personalPrompts: Array<{ label: string; answer: string }>;
  activeQuestion: string;
};

const HEADLINE_TYPES = new Set<GraphNode['type']>([
  'theorem',
  'proposition',
  'corollary',
  'experimental_claim',
  'hypothesis',
  'claim',
]);
const SUPPORTING_TYPES = new Set<GraphNode['type']>(['evidence', 'experiment', 'method', 'proof']);

function isRecorded(value?: string | null): value is string {
  const trimmed = (value ?? '').trim();
  return Boolean(trimmed && trimmed.toLowerCase() !== 'unknown');
}

function toNodeLink(node: GraphNode, graph: Graph, passages: Passage[]): RecapNodeLink {
  return {
    id: node.id,
    label: nodeName(node, graph),
    type: node.type,
    page: nodeFirstPage(node, passages),
    node,
  };
}

/**
 * Build deterministic 30s / 2m / 5m recaps strictly from recorded graph data,
 * passages, and personal notes without inventing claims or hiding caveats.
 */
export function buildTimedRecap(
  _paper: Paper,
  graph: Graph,
  passages: Passage[],
  paperCard?: Partial<PaperNotePayload> | null,
  selectedNode?: GraphNode | null,
  activeQuestion = '',
): TimedRecap {
  const normalizedCard = normalizeNotePayload(paperCard);
  const scientific = sourceOrder(
    graph.nodes.filter((n) => n.type !== 'source'),
    passages,
  );
  const anchorNode =
    (selectedNode && selectedNode.type !== 'source' ? selectedNode : null) ??
    scientific.find((n) => HEADLINE_TYPES.has(n.type)) ??
    scientific[0] ??
    null;

  const anchor = anchorNode ? toNodeLink(anchorNode, graph, passages) : null;
  const insight = anchorNode
    ? anchorNode.statement
    : 'No extracted statements yet. Open Read PDF or run Extract knowledge to begin.';

  const caveatParts: string[] = [];
  if (anchorNode) {
    if (isRecorded(anchorNode.conditions)) caveatParts.push(anchorNode.conditions.trim());
    if (anchorNode.assumptions.length) caveatParts.push(`Assumes: ${anchorNode.assumptions.join('; ')}`);
  }
  const caveatRecorded = caveatParts.length > 0;
  const caveat = caveatRecorded
    ? caveatParts.join(' · ')
    : 'No condition recorded — verify scope directly in the source PDF.';

  const groups = anchorNode
    ? connectionGroups(graph, anchorNode.id)
    : { prerequisites: [], consequences: [], related: [] };
  const nodeById = new Map(graph.nodes.map((n) => [n.id, n]));
  const peerLinks = (edges: typeof groups.prerequisites): RecapNodeLink[] => {
    const seen = new Set<string>();
    const out: RecapNodeLink[] = [];
    for (const edge of edges) {
      const peerId = edge.source === anchorNode?.id ? edge.target : edge.source;
      if (seen.has(peerId)) continue;
      const peer = nodeById.get(peerId);
      if (!peer || peer.type === 'source') continue;
      seen.add(peerId);
      out.push(toNodeLink(peer, graph, passages));
    }
    return out;
  };

  const prerequisites = peerLinks(groups.prerequisites);
  const consequences = peerLinks(groups.consequences);
  const supporting = scientific
    .filter((n) => SUPPORTING_TYPES.has(n.type))
    .slice(0, 6)
    .map((n) => toNodeLink(n, graph, passages));

  const assumptions = anchorNode
    ? Array.from(
        new Set(
          [
            ...anchorNode.assumptions,
            ...(isRecorded(anchorNode.conditions) ? [anchorNode.conditions.trim()] : []),
          ].filter(Boolean),
        ),
      )
    : [];

  const traceSet = anchorNode
    ? new Set([
        ...traceIds(graph, anchorNode.id, 'prerequisites'),
        ...traceIds(graph, anchorNode.id, 'consequences'),
      ])
    : new Set<string>();
  const traceNodes = scientific
    .filter((n) => traceSet.has(n.id))
    .slice(0, 14)
    .map((n) => toNodeLink(n, graph, passages));

  const equationPool = anchorNode ? [anchorNode, ...traceNodes.map((t) => t.node)] : scientific;
  const seenEq = new Set<string>();
  const equations: TimedRecap['equations'] = [];
  for (const n of equationPool) {
    if (seenEq.has(n.id) || !n.latex?.trim()) continue;
    seenEq.add(n.id);
    equations.push({
      label: nodeName(n, graph),
      latex: n.latex.trim(),
      page: nodeFirstPage(n, passages),
      node: n,
    });
    if (equations.length >= 6) break;
  }

  const limitations: string[] = [];
  if (anchorNode) {
    if (isRecorded(anchorNode.uncertainty)) limitations.push(`Uncertainty: ${anchorNode.uncertainty.trim()}`);
    if (isRecorded(anchorNode.parameters)) limitations.push(`Parameters: ${anchorNode.parameters.trim()}`);
    if (isRecorded(anchorNode.units)) limitations.push(`Units: ${anchorNode.units.trim()}`);
  }
  for (const n of scientific) {
    if (n.id === anchorNode?.id) continue;
    if (isRecorded(n.uncertainty)) {
      limitations.push(`${nodeName(n, graph)}: ${n.uncertainty.trim()}`);
    }
    if (limitations.length >= 6) break;
  }

  const personalPrompts = MEMORY_PROMPTS.map((prompt) => ({
    label: prompt.label,
    answer: (normalizedCard[prompt.key] ?? '').trim(),
  })).filter((entry) => entry.answer.length > 0);

  return {
    anchor,
    insight,
    caveat,
    caveatRecorded,
    takeaway: (normalizedCard.takeaway ?? '').trim(),
    prerequisites,
    consequences,
    supporting,
    assumptions,
    traceNodes,
    equations,
    limitations,
    personalPrompts,
    activeQuestion: activeQuestion.trim(),
  };
}
