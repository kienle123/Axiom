import type { Graph, GraphEdge, GraphNode, Passage } from './types';

export type GraphMode = 'overview' | 'all' | 'prerequisites' | 'consequences' | 'neighborhood';

/** Show the newest machine proposals alongside reviewed records and saved user work. */
export function graphForRun(graph: Graph, runId: string | null | undefined): Graph {
  const inRun = (item: { run_id?: string | null; retained?: boolean }) =>
    item.retained || runId === null || (runId !== undefined && item.run_id === runId);
  const nodes = graph.nodes.filter((node) => !node.candidate || inRun(node));
  const ids = new Set(nodes.map((node) => node.id));
  const edges = graph.edges.filter(
    (edge) =>
      ids.has(edge.source) &&
      ids.has(edge.target) &&
      (!edge.candidate || edge.structural || edge.human_authored || inRun(edge)),
  );
  return { nodes, edges };
}

const backward = new Set([
  'requires',
  'derived_from',
  'proved_by',
  'tested_by',
  'measured_by',
  'uses_method',
]);
/** Stored edges keep their meaning. Only this presentation projection flows input → result. */
export function dependency(edge: GraphEdge): { input: string; result: string } | null {
  if (edge.structural || edge.type === 'reported_in') return null;
  if (backward.has(edge.type)) return { input: edge.target, result: edge.source };
  if (edge.type === 'supports') return { input: edge.source, result: edge.target };
  return null;
}
export function flowLabel(edge: GraphEdge): string {
  return (
    (
      {
        requires: 'required by',
        derived_from: 'used to derive',
        proved_by: 'proves',
        tested_by: 'tests',
        measured_by: 'measures',
        uses_method: 'method for',
      } as Record<string, string>
    )[edge.type] ?? edge.type.replaceAll('_', ' ')
  );
}
export function traceIds(
  graph: Graph,
  root: string,
  direction: 'prerequisites' | 'consequences',
): Set<string> {
  const available = new Set(graph.nodes.filter((n) => n.type !== 'source').map((n) => n.id));
  const ids = new Set<string>(available.has(root) ? [root] : []),
    queue = [...ids];
  const adjacency = new Map<string, string[]>();
  for (const edge of graph.edges) {
    const d = dependency(edge);
    if (!d || !available.has(d.input) || !available.has(d.result)) continue;
    const [from, to] = direction === 'prerequisites' ? [d.result, d.input] : [d.input, d.result];
    adjacency.set(from, [...(adjacency.get(from) ?? []), to]);
  }
  for (let index = 0; index < queue.length; index++)
    for (const id of adjacency.get(queue[index]) ?? [])
      if (!ids.has(id)) {
        ids.add(id);
        queue.push(id);
      }
  return ids;
}
export function connectionGroups(graph: Graph, id: string) {
  const prerequisites: GraphEdge[] = [],
    consequences: GraphEdge[] = [],
    related: GraphEdge[] = [];
  for (const edge of graph.edges) {
    if (edge.structural || edge.type === 'reported_in' || (edge.source !== id && edge.target !== id))
      continue;
    const d = dependency(edge);
    if (!d) related.push(edge);
    else if (d.result === id) prerequisites.push(edge);
    else consequences.push(edge);
  }
  return { prerequisites, consequences, related };
}
export const outlineGroups = [
  {
    label: 'Main results',
    types: ['theorem', 'proposition', 'corollary', 'claim', 'experimental_claim', 'hypothesis'],
  },
  { label: 'Intermediate results', types: ['lemma', 'mathematical_relation'] },
  { label: 'Definitions & assumptions', types: ['concept', 'assumption', 'model', 'method'] },
  { label: 'Proofs & derivations', types: ['proof', 'derivation'] },
  { label: 'Experiments & evidence', types: ['experiment', 'evidence'] },
];
export function sourceOrder(nodes: GraphNode[], passages: Passage[]): GraphNode[] {
  const order = new Map(passages.map((p, i) => [p.id, i]));
  const first = (n: GraphNode) =>
    Math.min(Infinity, ...n.anchors.map((a) => order.get(a.passage_id) ?? Infinity));
  return [...nodes].sort((a, b) => first(a) - first(b));
}
/** A bounded overview chosen from recorded types and topology, never invented importance. */
export function overviewIds(graph: Graph, limit = 12): Set<string> {
  const nodes = graph.nodes.filter((n) => n.type !== 'source'),
    ids = new Set<string>();
  const results = nodes.filter((n) =>
    ['theorem', 'proposition', 'corollary', 'experimental_claim'].includes(n.type),
  );
  const used = new Set(
    graph.edges.flatMap((e) => {
      const d = dependency(e);
      return d ? [d.input] : [];
    }),
  );
  const terminalResults = results.filter((n) => !used.has(n.id));
  const otherResults = results.filter((n) => used.has(n.id));
  const terminal = nodes.filter(
    (n) =>
      !used.has(n.id) &&
      !['proof', 'derivation', 'assumption', 'concept', 'method', 'model'].includes(n.type),
  );
  const seedLimit = Math.min(limit, limit <= 6 ? limit : Math.max(6, Math.floor(limit * 0.42)));
  const orderedSeeds: GraphNode[] = [];
  for (const node of [...terminalResults, ...otherResults, ...terminal, ...nodes]) {
    if (ids.size >= seedLimit) break;
    if (!ids.has(node.id)) {
      ids.add(node.id);
      orderedSeeds.push(node);
    }
  }
  const edgePriority = (e: GraphEdge): number => {
    const rationale = (e.rationale || '').toLowerCase();
    if (e.type === 'derived_from' && rationale.includes('formal')) return 0;
    if (e.origin !== 'scattered_support' && (e.type === 'derived_from' || e.type === 'proved_by')) return 1;
    if (e.origin !== 'scattered_support') return 2;
    return 3;
  };
  const validNodeIds = new Set(nodes.map((n) => n.id));
  const queues = orderedSeeds.map((seed) => {
    const incoming = graph.edges
      .map((e) => ({ edge: e, d: dependency(e) }))
      .filter(({ d }) => d && d.result === seed.id && validNodeIds.has(d.input))
      .sort((a, b) => edgePriority(a.edge) - edgePriority(b.edge));
    return incoming.map(({ d }) => d!.input);
  });
  // Add direct arguments round-robin so every headline theorem retains its formal version and core proof.
  let progress = true;
  while (ids.size < limit && progress) {
    progress = false;
    for (const queue of queues) {
      while (queue.length && ids.has(queue[0])) queue.shift();
      if (queue.length && ids.size < limit) {
        ids.add(queue.shift()!);
        progress = true;
      }
    }
  }
  return ids;
}

export type BreadcrumbItem = { id: string | null; label: string };

export function updateTrail(
  trail: BreadcrumbItem[],
  next: { id: string; label: string },
  maxNodes = 5,
): BreadcrumbItem[] {
  const root: BreadcrumbItem = { id: null, label: 'Paper overview' };
  const items = trail.filter((item) => item.id !== null);
  const existing = items.findIndex((item) => item.id === next.id);
  if (existing >= 0) {
    return [root, ...items.slice(0, existing), { id: next.id, label: next.label }];
  }
  const appended = [...items, { id: next.id, label: next.label }];
  return [root, ...appended.slice(-maxNodes)];
}

export function matchesNodeQuery(
  node: Pick<GraphNode, 'statement' | 'type' | 'concepts'>,
  name: string,
  page: number | undefined,
  query: string,
): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const pageLabel = page ? `p. ${page} p.${page} page ${page}` : 'manual';
  const haystack = [
    name,
    node.statement,
    node.type,
    node.type.replaceAll('_', ' '),
    ...(node.concepts ?? []),
    pageLabel,
  ]
    .join(' ')
    .toLowerCase();
  return q.split(/\s+/).every((token) => haystack.includes(token));
}
