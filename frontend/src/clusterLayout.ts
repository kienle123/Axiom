import { dependency } from './graphNavigation';
import type { GraphEdge, GraphNode } from './types';

export type ClusterGravityMode = 'flow' | 'hub';
export type GraphViewStyle = 'flow' | 'hub' | 'grid' | 'cards';

export type NodeVisual = {
  id: string;
  tier: 1 | 2 | 3;
  radius: number;
  degree: number;
  inDegree: number;
  outDegree: number;
  depth: number;
  isTerminalResult: boolean;
  labelMinZoom: number;
  color: string;
  fill: string;
};

export type SimNode = {
  id: string;
  x: number;
  y: number;
  vx: number;
  vy: number;
  radius: number;
  depth: number;
  component: number;
  degree: number;
  tier: 1 | 2 | 3;
  isolated: boolean;
  pinned: boolean;
  targetX: number;
  targetY: number;
};

const TIER1_COMMON = new Set<GraphNode['type']>([
  'theorem',
  'proposition',
  'experimental_claim',
  'hypothesis',
]);
const TIER2_COMMON = new Set<GraphNode['type']>(['lemma', 'corollary', 'claim', 'derivation']);
const SCAFFOLD_TYPES = new Set<GraphNode['type']>([
  'proof',
  'derivation',
  'assumption',
  'concept',
  'method',
  'model',
  'source',
]);
const EXP_HEAVY_TYPES = new Set<GraphNode['type']>([
  'experiment',
  'experimental_claim',
  'evidence',
  'method',
]);
const THEORY_HEAVY_TYPES = new Set<GraphNode['type']>([
  'theorem',
  'lemma',
  'proposition',
  'corollary',
  'proof',
  'derivation',
]);

function hash01(input: string, salt = 0): number {
  let h = (2166136261 ^ salt) >>> 0;
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 16777619) >>> 0;
  }
  return (h >>> 0) / 4294967296;
}

export function resolveClusterMode(
  paperKind: string | undefined,
  nodes: Pick<GraphNode, 'type'>[],
): ClusterGravityMode {
  if (paperKind === 'experimental' || paperKind === 'mixed') return 'hub';
  if (paperKind === 'proof' || paperKind === 'derivation') return 'flow';
  let expCount = 0;
  let theoryCount = 0;
  for (const node of nodes) {
    if (EXP_HEAVY_TYPES.has(node.type)) expCount++;
    else if (THEORY_HEAVY_TYPES.has(node.type)) theoryCount++;
  }
  if (expCount >= 2 && expCount >= theoryCount * 0.4) return 'hub';
  return 'flow';
}

export function nodePalette(type: GraphNode['type']): { color: string; fill: string } {
  if (type === 'theorem' || type === 'lemma' || type === 'proposition' || type === 'corollary') {
    return { color: '#685a92', fill: '#e6e1f2' };
  }
  if (type === 'proof' || type === 'derivation') {
    return { color: '#896241', fill: '#f0e4d8' };
  }
  if (type === 'experiment' || type === 'experimental_claim') {
    return { color: '#34747b', fill: '#d8ecef' };
  }
  if (type === 'source') {
    return { color: '#716482', fill: '#e9e5ef' };
  }
  return { color: '#597953', fill: '#e2ecd9' };
}

export function computeNodeVisuals(
  nodes: GraphNode[],
  edges: GraphEdge[],
  mode: ClusterGravityMode,
): Map<string, NodeVisual> {
  const inDegree = new Map<string, number>();
  const outDegree = new Map<string, number>();
  const prerequisites = new Map<string, string[]>();
  const usedAsInput = new Set<string>();

  for (const edge of edges) {
    if (edge.type === 'reported_in') continue;
    const d = dependency(edge);
    if (d) {
      usedAsInput.add(d.input);
      outDegree.set(d.input, (outDegree.get(d.input) ?? 0) + 1);
      inDegree.set(d.result, (inDegree.get(d.result) ?? 0) + 1);
      const list = prerequisites.get(d.result);
      if (list) list.push(d.input);
      else prerequisites.set(d.result, [d.input]);
    } else {
      outDegree.set(edge.source, (outDegree.get(edge.source) ?? 0) + 1);
      inDegree.set(edge.target, (inDegree.get(edge.target) ?? 0) + 1);
    }
  }

  const nodeIds = new Set(nodes.map((n) => n.id));
  const depthCache = new Map<string, number>();
  const computeDepth = (id: string, active = new Set<string>()): number => {
    const cached = depthCache.get(id);
    if (cached !== undefined) return cached;
    if (active.has(id)) return 0;
    const next = new Set(active);
    next.add(id);
    let maxParent = -1;
    for (const parent of prerequisites.get(id) ?? []) {
      if (!nodeIds.has(parent)) continue;
      maxParent = Math.max(maxParent, computeDepth(parent, next));
    }
    const val = Math.min(8, maxParent + 1);
    depthCache.set(id, val);
    return val;
  };

  const visuals = new Map<string, NodeVisual>();
  for (const node of nodes) {
    const inDeg = inDegree.get(node.id) ?? 0;
    const outDeg = outDegree.get(node.id) ?? 0;
    const degree = inDeg + outDeg;
    const depth = node.type === 'source' ? -1 : computeDepth(node.id);
    const isTerminalResult = !usedAsInput.has(node.id) && !SCAFFOLD_TYPES.has(node.type);

    const isTier1 = TIER1_COMMON.has(node.type) || (mode === 'hub' && node.type === 'experiment');
    const isTier2 =
      !isTier1 && (TIER2_COMMON.has(node.type) || (mode === 'flow' && node.type === 'experiment'));
    const tier: 1 | 2 | 3 = isTier1 ? 1 : isTier2 ? 2 : 3;

    let radius: number;
    let labelMinZoom: number;
    if (tier === 1) {
      radius = Math.min(
        28,
        15 + 3.8 * Math.log1p(degree + Math.max(0, depth) * 0.6) + (isTerminalResult ? 2 : 0),
      );
      labelMinZoom = 0.22;
    } else if (tier === 2) {
      radius = Math.min(18, 10 + 2.4 * Math.log1p(degree));
      labelMinZoom = degree >= 5 ? 0.35 : 0.58;
    } else {
      radius = Math.min(12.5, 7 + 1.8 * Math.log1p(degree));
      labelMinZoom = degree >= 6 ? 0.5 : 0.92;
    }

    const { color, fill } = nodePalette(node.type);
    visuals.set(node.id, {
      id: node.id,
      tier,
      radius,
      degree,
      inDegree: inDeg,
      outDegree: outDeg,
      depth: Math.max(0, depth),
      isTerminalResult,
      labelMinZoom,
      color,
      fill,
    });
  }

  return visuals;
}

export function edgeGeometry(
  from: { x: number; y: number },
  to: { x: number; y: number },
  curvature = 0.12,
): { cx: number; cy: number } {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const dist = Math.hypot(dx, dy) || 1;
  const mx = (from.x + to.x) / 2;
  const my = (from.y + to.y) / 2;
  const offset = Math.min(34, dist * curvature);
  return {
    cx: mx - (dy / dist) * offset,
    cy: my + (dx / dist) * offset,
  };
}

function pointToQuadDistSq(
  px: number,
  py: number,
  ax: number,
  ay: number,
  cx: number,
  cy: number,
  bx: number,
  by: number,
): number {
  let minD2 = Infinity;
  const steps = 14;
  for (let i = 0; i <= steps; i++) {
    const t = i / steps;
    const mt = 1 - t;
    const x = mt * mt * ax + 2 * mt * t * cx + t * t * bx;
    const y = mt * mt * ay + 2 * mt * t * cy + t * t * by;
    const d2 = (px - x) * (px - x) + (py - y) * (py - y);
    if (d2 < minD2) minD2 = d2;
  }
  return minD2;
}

export class ClusterSimulation {
  readonly nodes: SimNode[] = [];
  readonly byId = new Map<string, SimNode>();
  readonly edges: { source: SimNode; target: SimNode }[] = [];
  readonly mode: ClusterGravityMode;
  private dragId: string | null = null;
  alpha = 1;

  constructor(
    graphNodes: GraphNode[],
    graphEdges: GraphEdge[],
    visuals: Map<string, NodeVisual>,
    mode: ClusterGravityMode,
    savedPositions?: Record<string, { x: number; y: number }>,
  ) {
    this.mode = mode;
    const activeIds = new Set(graphNodes.map((n) => n.id));
    const sciEdges = graphEdges.filter(
      (e) =>
        e.type !== 'reported_in' &&
        e.source !== e.target &&
        activeIds.has(e.source) &&
        activeIds.has(e.target),
    );

    const adj = new Map<string, Set<string>>();
    for (const e of sciEdges) {
      if (!adj.has(e.source)) adj.set(e.source, new Set());
      if (!adj.has(e.target)) adj.set(e.target, new Set());
      adj.get(e.source)!.add(e.target);
      adj.get(e.target)!.add(e.source);
    }

    // Label connected components.
    const compOf = new Map<string, number>();
    const components: string[][] = [];
    for (const n of graphNodes) {
      if (compOf.has(n.id)) continue;
      if (!adj.has(n.id) || n.type === 'source') continue;
      const cid = components.length;
      const members: string[] = [];
      const queue = [n.id];
      compOf.set(n.id, cid);
      for (let i = 0; i < queue.length; i++) {
        const cur = queue[i];
        members.push(cur);
        for (const nxt of adj.get(cur) ?? []) {
          if (!compOf.has(nxt)) {
            compOf.set(nxt, cid);
            queue.push(nxt);
          }
        }
      }
      components.push(members);
    }

    // Order connected components largest first so the primary argument anchors near center.
    const orderIdx = components
      .map((members, idx) => ({ idx, size: members.length }))
      .sort((a, b) => b.size - a.size)
      .map((x) => x.idx);
    const remapComp = new Map<number, number>(orderIdx.map((oldIdx, newIdx) => [oldIdx, newIdx]));
    const orderedComponents = orderIdx.map((i) => components[i]);

    let depthSum = 0;
    let depthCount = 0;
    for (const n of graphNodes) {
      if (n.type !== 'source' && adj.has(n.id)) {
        depthSum += visuals.get(n.id)?.depth ?? 0;
        depthCount++;
      }
    }
    const meanDepth = depthCount ? depthSum / depthCount : 0;

    // Assign clean initial centroids per component.
    const compCenter = new Map<number, { x: number; y: number }>();
    if (mode === 'flow') {
      const bandOffsets: number[] = [];
      for (let i = 0; i < orderedComponents.length; i++) {
        if (i === 0) bandOffsets.push(0);
        else {
          const sign = i % 2 === 1 ? -1 : 1;
          const step = Math.ceil(i / 2);
          bandOffsets.push(sign * step * 155);
        }
      }
      orderedComponents.forEach((_, cid) => compCenter.set(cid, { x: 0, y: bandOffsets[cid] }));
    } else {
      const ringRadius = Math.max(250, orderedComponents.length * 85);
      orderedComponents.forEach((members, cid) => {
        if (cid === 0) {
          compCenter.set(cid, { x: 0, y: 0 });
        } else {
          const angle = ((cid - 1) / Math.max(1, orderedComponents.length - 1)) * Math.PI * 2 - Math.PI / 2;
          const r = ringRadius + Math.sqrt(members.length) * 18;
          compCenter.set(cid, { x: Math.cos(angle) * r, y: Math.sin(angle) * r });
        }
      });
    }

    // Track component hub ranking in hub mode.
    const compRank = new Map<string, number>();
    orderedComponents.forEach((members) => {
      const sorted = [...members].sort((a, b) => {
        const va = visuals.get(a);
        const vb = visuals.get(b);
        const tierDiff = (va?.tier ?? 3) - (vb?.tier ?? 3);
        if (tierDiff !== 0) return tierDiff;
        return (vb?.degree ?? 0) - (va?.degree ?? 0);
      });
      sorted.forEach((id, idx) => compRank.set(id, idx));
    });

    const isolatedNodes = graphNodes.filter((n) => n.type !== 'source' && !adj.has(n.id));
    const maxFlowY =
      mode === 'flow'
        ? Math.max(180, Math.ceil(orderedComponents.length / 2) * 165 + 140)
        : Math.max(320, orderedComponents.length * 95 + 180);

    let isoIdx = 0;
    const isoCols = Math.max(4, Math.ceil(Math.sqrt(Math.max(1, isolatedNodes.length)) * 1.6));

    for (const node of graphNodes) {
      const vis = visuals.get(node.id);
      const radius = vis?.radius ?? 14;
      const depth = vis?.depth ?? 0;
      const degree = vis?.degree ?? 0;
      const tier = vis?.tier ?? 3;
      const isolated = node.type === 'source' || !adj.has(node.id);
      const oldCid = compOf.get(node.id);
      const cid = oldCid !== undefined ? (remapComp.get(oldCid) ?? -1) : -1;

      const jx = (hash01(node.id, 1) - 0.5) * 46;
      const jy = (hash01(node.id, 2) - 0.5) * 46;

      let targetX: number;
      let targetY: number;
      if (node.type === 'source') {
        targetX = -380;
        targetY = 0;
      } else if (isolated) {
        if (mode === 'flow') {
          const col = isoIdx % isoCols;
          const row = Math.floor(isoIdx / isoCols);
          targetX = (col - (isoCols - 1) / 2) * 115 + jx * 0.25;
          targetY = maxFlowY + row * 72 + jy * 0.2;
        } else {
          const angle = (isoIdx / Math.max(1, isolatedNodes.length)) * Math.PI * 2;
          const r = maxFlowY + 60 + Math.floor(isoIdx / 18) * 58;
          targetX = Math.cos(angle) * r;
          targetY = Math.sin(angle) * r;
        }
        isoIdx++;
      } else {
        const center = compCenter.get(cid) ?? { x: 0, y: 0 };
        if (mode === 'flow') {
          targetX = (depth - meanDepth) * 155;
          targetY = center.y;
        } else {
          const rank = compRank.get(node.id) ?? 0;
          if (rank === 0) {
            targetX = center.x;
            targetY = center.y;
          } else {
            const angle = hash01(node.id, 3) * Math.PI * 2;
            const orbit = 58 + Math.sqrt(rank) * 26;
            targetX = center.x + Math.cos(angle) * orbit;
            targetY = center.y + Math.sin(angle) * orbit;
          }
        }
      }

      const saved = savedPositions?.[node.id];
      const simNode: SimNode = {
        id: node.id,
        x: saved ? saved.x : targetX + jx,
        y: saved ? saved.y : targetY + jy,
        vx: 0,
        vy: 0,
        radius,
        depth,
        component: cid,
        degree,
        tier,
        isolated,
        pinned: false,
        targetX,
        targetY,
      };
      this.nodes.push(simNode);
      this.byId.set(node.id, simNode);
    }

    for (const e of sciEdges) {
      const source = this.byId.get(e.source);
      const target = this.byId.get(e.target);
      if (source && target) this.edges.push({ source, target });
    }

    if (savedPositions && Object.keys(savedPositions).length >= Math.max(1, this.nodes.length - 1)) {
      this.alpha = 0.01;
    }
  }

  reheat(targetAlpha = 0.35): void {
    this.alpha = Math.max(this.alpha, targetAlpha);
  }

  pin(id: string, x: number, y: number): void {
    const node = this.byId.get(id);
    if (!node) return;
    this.dragId = id;
    node.pinned = true;
    node.x = x;
    node.y = y;
    node.vx = 0;
    node.vy = 0;
    this.reheat(0.45);
  }

  movePin(id: string, x: number, y: number): void {
    const node = this.byId.get(id);
    if (!node || !node.pinned) return;
    node.x = x;
    node.y = y;
    node.vx = 0;
    node.vy = 0;
    this.reheat(0.32);
  }

  unpin(id: string): void {
    const node = this.byId.get(id);
    if (node) node.pinned = false;
    if (this.dragId === id) this.dragId = null;
    this.reheat(0.18);
  }

  warm(ticks = 115): void {
    for (let i = 0; i < ticks; i++) {
      this.step();
      if (this.alpha < 0.004) break;
    }
  }

  step(): boolean {
    if (this.alpha < 0.004 && !this.dragId) return false;
    const ns = this.nodes;
    const len = ns.length;
    if (!len) return false;

    const fx = new Float64Array(len);
    const fy = new Float64Array(len);
    const indexById = new Map<string, number>();
    for (let i = 0; i < len; i++) indexById.set(ns[i].id, i);

    // Pairwise Coulomb repulsion + soft non-overlap collision force.
    const repulseK = this.mode === 'hub' ? 1850 : 1650;
    for (let i = 0; i < len; i++) {
      const a = ns[i];
      for (let j = i + 1; j < len; j++) {
        const b = ns[j];
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let d2 = dx * dx + dy * dy;
        if (d2 < 0.01) {
          dx = 0.5;
          dy = 0.5;
          d2 = 0.5;
        }
        const dist = Math.sqrt(d2);
        const ux = dx / dist;
        const uy = dy / dist;

        // Connected components repel slightly less internally so clusters stay recognizable.
        const sameCluster = !a.isolated && a.component >= 0 && a.component === b.component;
        const charge = (sameCluster ? 0.85 : 1.05) * repulseK;
        const maxDist = 420;
        let force = dist < maxDist ? charge / (d2 + 120) : 0;

        const minSep = a.radius + b.radius + (a.isolated && b.isolated ? 38 : 30);
        if (dist < minSep) {
          force += (minSep - dist) * 0.48;
        }

        fx[i] -= ux * force;
        fy[i] -= uy * force;
        fx[j] += ux * force;
        fy[j] += uy * force;
      }
    }

    // Spring attraction along semantic edges (elastic Obsidian drag behavior).
    const restBase = this.mode === 'hub' ? 68 : 78;
    const springK = 0.092;
    for (const edge of this.edges) {
      const i = indexById.get(edge.source.id);
      const j = indexById.get(edge.target.id);
      if (i === undefined || j === undefined) continue;
      const a = ns[i];
      const b = ns[j];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.hypot(dx, dy) || 1;
      const rest = restBase + a.radius + b.radius;
      const pull = (dist - rest) * springK;
      const ux = dx / dist;
      const uy = dy / dist;
      fx[i] += ux * pull;
      fy[i] += uy * pull;
      fx[j] -= ux * pull;
      fy[j] -= uy * pull;
    }

    // Component centroids for hub cohesion.
    const compSumX = new Map<number, number>();
    const compSumY = new Map<number, number>();
    const compCount = new Map<number, number>();
    for (const n of ns) {
      if (n.isolated || n.component < 0) continue;
      compSumX.set(n.component, (compSumX.get(n.component) ?? 0) + n.x);
      compSumY.set(n.component, (compSumY.get(n.component) ?? 0) + n.y);
      compCount.set(n.component, (compCount.get(n.component) ?? 0) + 1);
    }

    // Mode-specific gravity.
    for (let i = 0; i < len; i++) {
      const n = ns[i];
      if (n.isolated) {
        fx[i] += (n.targetX - n.x) * 0.04;
        fy[i] += (n.targetY - n.y) * 0.04;
        continue;
      }
      if (this.mode === 'flow') {
        fx[i] += (n.targetX - n.x) * 0.045;
        fy[i] += (n.targetY - n.y) * 0.012;
      } else {
        const count = compCount.get(n.component) ?? 1;
        const cx = (compSumX.get(n.component) ?? 0) / count;
        const cy = (compSumY.get(n.component) ?? 0) / count;
        const cohesion = n.tier === 1 ? 0.032 : n.tier === 2 ? 0.019 : 0.012;
        fx[i] += (cx - n.x) * cohesion + -n.x * 0.008;
        fy[i] += (cy - n.y) * cohesion + -n.y * 0.008;
      }
    }

    const damping = 0.84;
    const stepScale = Math.max(0.22, Math.min(1, this.alpha * 1.45));
    for (let i = 0; i < len; i++) {
      const n = ns[i];
      if (n.pinned) continue;
      n.vx = (n.vx + fx[i] * stepScale) * damping;
      n.vy = (n.vy + fy[i] * stepScale) * damping;
      const speed = Math.hypot(n.vx, n.vy);
      if (speed > 26) {
        const ratio = 26 / speed;
        n.vx *= ratio;
        n.vy *= ratio;
      }
      n.x += n.vx;
      n.y += n.vy;
    }

    if (this.dragId) {
      this.alpha = Math.max(this.alpha * 0.992, 0.24);
    } else {
      this.alpha *= 0.984;
    }
    return this.alpha >= 0.004 || Boolean(this.dragId);
  }

  positionsSnapshot(): Record<string, { x: number; y: number }> {
    const out: Record<string, { x: number; y: number }> = {};
    for (const n of this.nodes) out[n.id] = { x: n.x, y: n.y };
    return out;
  }

  bounds(): { minX: number; maxX: number; minY: number; maxY: number } {
    if (!this.nodes.length) return { minX: -200, maxX: 200, minY: -200, maxY: 200 };
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    for (const n of this.nodes) {
      minX = Math.min(minX, n.x - n.radius - 50);
      maxX = Math.max(maxX, n.x + n.radius + 50);
      minY = Math.min(minY, n.y - n.radius - 36);
      maxY = Math.max(maxY, n.y + n.radius + 48);
    }
    return { minX, maxX, minY, maxY };
  }

  nodeAt(worldX: number, worldY: number, zoom = 1): SimNode | null {
    const pad = Math.max(5, 8 / Math.max(0.4, zoom));
    for (let i = this.nodes.length - 1; i >= 0; i--) {
      const n = this.nodes[i];
      const hitRadius = n.radius + pad;
      const dx = worldX - n.x;
      const dy = worldY - n.y;
      if (dx * dx + dy * dy <= hitRadius * hitRadius) return n;
    }
    return null;
  }

  edgeAt(worldX: number, worldY: number, graphEdges: GraphEdge[], zoom = 1): GraphEdge | null {
    const threshold = Math.max(7, 10 / Math.max(0.4, zoom));
    const maxD2 = threshold * threshold;
    let best: GraphEdge | null = null;
    let bestD2 = maxD2;
    for (const edge of graphEdges) {
      const rel = dependency(edge);
      const from = this.byId.get(rel?.input ?? edge.source);
      const to = this.byId.get(rel?.result ?? edge.target);
      if (!from || !to || from === to) continue;
      const { cx, cy } = edgeGeometry(from, to);
      const d2 = pointToQuadDistSq(worldX, worldY, from.x, from.y, cx, cy, to.x, to.y);
      if (d2 < bestD2) {
        bestD2 = d2;
        best = edge;
      }
    }
    return best;
  }
}
