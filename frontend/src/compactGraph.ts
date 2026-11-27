import type { GraphEdge, GraphNode } from './types';

export const MARKER_DIAMETER = 28;
export const COMPACT_COLUMN = 176;
export const COMPACT_ROW = 88;
type Point = { x: number; y: number };

/** Keep connected results in dependency columns. Pack unrelated nodes below the arguments. */
export function compactPositions(
  nodes: GraphNode[],
  edges: GraphEdge[],
  column: (id: string) => number,
): Map<string, Point> {
  const neighbors = new Map<string, Set<string>>();
  for (const edge of edges) {
    if (edge.type === 'reported_in') continue;
    for (const [id, peer] of [
      [edge.source, edge.target],
      [edge.target, edge.source],
    ]) {
      if (!neighbors.has(id)) neighbors.set(id, new Set());
      neighbors.get(id)!.add(peer);
    }
  }
  const columns = new Map<number, string[]>();
  const isolated: string[] = [];
  const positions = new Map<string, Point>();
  for (const node of nodes) {
    if (node.type === 'source') {
      positions.set(node.id, { x: -COMPACT_COLUMN, y: 0 });
    } else if (!neighbors.has(node.id)) {
      isolated.push(node.id);
    } else {
      const rank = column(node.id);
      if (!columns.has(rank)) columns.set(rank, []);
      columns.get(rank)!.push(node.id);
    }
  }
  const ranks = [...columns.keys()].sort((a, b) => a - b);
  const order = new Map<string, number>();
  for (const ids of columns.values()) ids.forEach((id, index) => order.set(id, index));
  // Sweep in both directions so nodes sharing a premise or consequence tend to stay near it.
  for (const sweep of [ranks, [...ranks].reverse(), ranks]) {
    for (const rank of sweep) {
      const ids = columns.get(rank)!;
      const average = (id: string) => {
        const rows = [...neighbors.get(id)!]
          .filter((peer) => order.has(peer) && column(peer) !== rank)
          .map((peer) => order.get(peer)!);
        return rows.length ? rows.reduce((sum, row) => sum + row, 0) / rows.length : order.get(id)!;
      };
      const desired = new Map(ids.map((id) => [id, average(id)]));
      ids.sort((a, b) => desired.get(a)! - desired.get(b)! || order.get(a)! - order.get(b)!);
      ids.forEach((id, index) => order.set(id, index));
    }
  }
  let rows = 0;
  for (const [rank, ids] of columns) {
    rows = Math.max(rows, ids.length);
    ids.forEach((id, index) => positions.set(id, { x: rank * COMPACT_COLUMN, y: index * COMPACT_ROW }));
  }
  const shelfWidth = Math.min(6, Math.max(3, (ranks.at(-1) ?? 0) + 1, Math.ceil(Math.sqrt(isolated.length))));
  isolated.forEach((id, i) =>
    positions.set(id, {
      x: (i % shelfWidth) * COMPACT_COLUMN,
      y: (rows + Math.floor(i / shelfWidth)) * COMPACT_ROW,
    }),
  );
  return positions;
}

/** Route long jumps through the gap between rows and vertical runs between labels. */
export function compactEdgePath(source: Point, target: Point, lane: number) {
  const distance = target.x - source.x;
  const sameColumn = Math.abs(distance) < COMPACT_COLUMN / 2;
  const direction = distance < 0 ? -1 : 1;
  const start = { x: source.x + (sameColumn ? 1 : direction) * (MARKER_DIAMETER / 2 + 1), y: source.y };
  const end = { x: target.x + (sameColumn ? 1 : -direction) * (MARKER_DIAMETER / 2 + 1), y: target.y };
  const channel = COMPACT_COLUMN / 2 - 6 + lane * 2.5;
  // Drags can bring nodes closer than a grid cell. Keep the detour outside both markers.
  if (sameColumn) {
    const x = Math.max(source.x, target.x) + channel;
    return {
      path: `M ${start.x},${start.y} H ${x} V ${end.y} H ${end.x}`,
      labelX: x,
      labelY: (start.y + end.y) / 2,
    };
  }
  if (Math.abs(distance) <= COMPACT_COLUMN * 1.4) {
    const x = (source.x + target.x) / 2 + lane * 2.5;
    return {
      path: `M ${start.x},${start.y} H ${x} V ${end.y} H ${end.x}`,
      labelX: x,
      labelY: (start.y + end.y) / 2,
    };
  }
  const from = source.x + direction * channel;
  const to = target.x - direction * channel;
  const y = source.y + 61 + lane * 2.5;
  return {
    path: `M ${start.x},${start.y} H ${from} V ${y} H ${to} V ${end.y} H ${end.x}`,
    labelX: (from + to) / 2,
    labelY: y,
  };
}
