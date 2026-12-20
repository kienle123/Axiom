import { connectionGroups, dependency, overviewIds, sourceOrder } from './graphNavigation';
import { nodeName } from './graphPresentation';
import {
  edgeOrigin,
  type Graph,
  type GraphEdge,
  type GraphNode,
  type Paper,
  type PaperNotePayload,
  type Passage,
} from './types';

export type ConnectionDirection = 'prerequisite' | 'consequence' | 'related';

export type GroupedConnection = {
  peerId: string;
  peer: GraphNode | undefined;
  direction: ConnectionDirection;
  edges: GraphEdge[];
  countLabel: string;
  hasCandidate: boolean;
  hasScattered: boolean;
};

const HEADLINE_TYPES = new Set<GraphNode['type']>([
  'theorem',
  'proposition',
  'corollary',
  'experimental_claim',
  'hypothesis',
  'claim',
]);

const INCOMPLETE_STUB_RE =
  /^(?:fig\.?|figure|eq\.?|equation|sec\.?|section|tab\.?|table|ref\.?)\s*\d*[.:]?$/i;

function groupDirectionEdges(
  graph: Graph,
  nodeId: string,
  direction: ConnectionDirection,
  edges: GraphEdge[],
): GroupedConnection[] {
  const byPeer = new Map<string, GraphEdge[]>();
  for (const edge of edges) {
    const peerId = edge.source === nodeId ? edge.target : edge.source;
    const existing = byPeer.get(peerId);
    if (existing) existing.push(edge);
    else byPeer.set(peerId, [edge]);
  }
  const nodesById = new Map(graph.nodes.map((node) => [node.id, node]));
  const result: GroupedConnection[] = [];
  for (const [peerId, peerEdges] of byPeer.entries()) {
    const noun = peerEdges.length === 1 ? 'relationship' : 'relationships';
    result.push({
      peerId,
      peer: nodesById.get(peerId),
      direction,
      edges: peerEdges,
      countLabel: `1 ${direction} · ${peerEdges.length} ${noun}`,
      hasCandidate: peerEdges.some((edge) => !!edge.candidate),
      hasScattered: peerEdges.some((edge) => edgeOrigin(edge) === 'scattered_support'),
    });
  }
  return result;
}

/**
 * Group parallel scientific edges sharing the same peer and dependency direction
 * so repeated relationships between two items never look like independent evidence.
 */
export function groupConnectionsByPeer(
  graph: Graph,
  nodeId: string,
): {
  prerequisites: GroupedConnection[];
  consequences: GroupedConnection[];
  related: GroupedConnection[];
} {
  const { prerequisites, consequences, related } = connectionGroups(graph, nodeId);
  return {
    prerequisites: groupDirectionEdges(graph, nodeId, 'prerequisite', prerequisites),
    consequences: groupDirectionEdges(graph, nodeId, 'consequence', consequences),
    related: groupDirectionEdges(graph, nodeId, 'related', related),
  };
}

/** Detect extracted stub titles such as "FIG." or "Eq." that need source verification. */
export function isIncompleteNodeLabel(label: string): boolean {
  const trimmed = label.trim();
  if (!trimmed) return true;
  if (INCOMPLETE_STUB_RE.test(trimmed)) return true;
  const alnum = trimmed.replace(/[^a-zA-Z0-9]/g, '');
  return alnum.length < 3;
}

export function nodeFirstPage(node: GraphNode, passages: Passage[]): number | undefined {
  for (const anchor of node.anchors) {
    const passage = passages.find((p) => p.id === anchor.passage_id);
    if (passage) return passage.page;
  }
  return undefined;
}

export type PaperBriefData = {
  headlineResults: GraphNode[];
  totalNodes: number;
  totalEdges: number;
  pendingNodes: number;
  pendingEdges: number;
  unlinkedNodes: GraphNode[];
  flaggedFragments: Array<{ node: GraphNode; label: string; page?: number }>;
  mcpContext: Record<string, unknown>;
};

/**
 * Derive a deterministic, non-invented Paper Brief summary and structured MCP handoff
 * from the paper's recorded graph and passages.
 */
export function buildPaperBrief(
  paper: Paper,
  graph: Graph,
  passages: Passage[],
  userTakeaway = '',
  userQuestion = '',
  memoryCard?: PaperNotePayload | null,
): PaperBriefData {
  const scientific = sourceOrder(
    graph.nodes.filter((node) => node.type !== 'source'),
    passages,
  );
  const scientificIds = new Set(scientific.map((node) => node.id));
  const scientificEdges = graph.edges.filter(
    (edge) =>
      !edge.structural &&
      edge.type !== 'reported_in' &&
      scientificIds.has(edge.source) &&
      scientificIds.has(edge.target),
  );

  const overviewSet = overviewIds(graph, 12);
  const headlinePool = scientific.filter((node) => HEADLINE_TYPES.has(node.type));
  const preferred = headlinePool.filter((node) => overviewSet.has(node.id));
  const fallback = headlinePool.filter((node) => !overviewSet.has(node.id));
  const headlineResults = [
    ...preferred,
    ...fallback,
    ...scientific.filter((n) => !HEADLINE_TYPES.has(n.type)),
  ].slice(0, 6);

  const connectedIds = new Set<string>();
  for (const edge of scientificEdges) {
    const dep = dependency(edge);
    if (dep) {
      connectedIds.add(dep.input);
      connectedIds.add(dep.result);
    } else {
      connectedIds.add(edge.source);
      connectedIds.add(edge.target);
    }
  }
  const unlinkedNodes = scientific.filter((node) => !connectedIds.has(node.id));

  const flaggedFragments = scientific
    .map((node) => ({
      node,
      label: nodeName(node, graph),
      page: nodeFirstPage(node, passages),
    }))
    .filter((entry) => isIncompleteNodeLabel(entry.label));

  const pendingNodes = scientific.filter((node) => node.candidate).length;
  const pendingEdges = scientificEdges.filter((edge) => edge.candidate).length;

  const mcpContext: Record<string, unknown> = {
    paper_id: paper.id,
    title: paper.title,
    authors: paper.authors,
    pages: paper.pages,
    counts: {
      statements: scientific.length,
      relationships: scientificEdges.length,
      pending_statements: pendingNodes,
      pending_relationships: pendingEdges,
      unlinked_statements: unlinkedNodes.length,
    },
    headline_results: headlineResults.map((node) => ({
      id: node.id,
      type: node.type,
      label: nodeName(node, graph),
      page: nodeFirstPage(node, passages) ?? null,
      review_status: node.review_status,
      statement: node.statement,
    })),
    flagged_incomplete_labels: flaggedFragments.map((item) => ({
      id: item.node.id,
      label: item.label,
      page: item.page ?? null,
    })),
    reader_takeaway: userTakeaway.trim() || null,
    reader_question: userQuestion.trim() || null,
    ...(memoryCard
      ? {
          memory_card: Object.fromEntries(
            Object.entries({
              in_own_words: memoryCard.in_own_words?.trim(),
              clever_step: memoryCard.clever_step?.trim(),
              must_be_true: memoryCard.must_be_true?.trim(),
              remains_unconvincing: memoryCard.remains_unconvincing?.trim(),
              why_read: memoryCard.why_read?.trim(),
              how_to_use: memoryCard.how_to_use?.trim(),
            }).filter(([, value]) => Boolean(value)),
          ),
        }
      : {}),
  };

  return {
    headlineResults,
    totalNodes: scientific.length,
    totalEdges: scientificEdges.length,
    pendingNodes,
    pendingEdges,
    unlinkedNodes,
    flaggedFragments,
    mcpContext,
  };
}
