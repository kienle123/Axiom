import { dependency } from './graphNavigation';
import type { GraphEdge, GraphNode } from './types';

export type ClusterGravityMode = 'flow' | 'hub';
export type GraphViewStyle = 'flow' | 'hub' | 'grid' | 'cards';

export type ClusterForceSettings = {
  separation: number;
  linkLength: number;
  centerGravity: number;
  flowBias: number;
};

export const DEFAULT_CLUSTER_FORCES: ClusterForceSettings = {
  separation: 1.25,
  linkLength: 145,
  centerGravity: 0.35,
  flowBias: 0.45,
};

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
  candidateFill: string;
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
  componentSize: number;
  degree: number;
  tier: 1 | 2 | 3;
  isolated: boolean;
  pinned: boolean;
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

const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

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

export function nodePalette(type: GraphNode['type']): { color: string; fill: string; candidateFill: string } {
  if (type === 'theorem' || type === 'lemma' || type === 'proposition' || type === 'corollary') {
    return { color: '#4e3d82', fill: '#cfc4ea', candidateFill: '#ece6f8' };
  }
  if (type === 'proof' || type === 'derivation') {
    return { color: '#734a26', fill: '#e6cfb7', candidateFill: '#f5eadf' };
  }
  if (type === 'experiment' || type === 'experimental_claim') {
    return { color: '#1e5f68', fill: '#b8dfe4', candidateFill: '#dff1f4' };
  }
  if (type === 'source') {
    return { color: '#57486b', fill: '#d9d2e4', candidateFill: '#eeeaf4' };
  }
  return { color: '#3c6137', fill: '#c8dfba', candidateFill: '#e6f0df' };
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

    const { color, fill, candidateFill } = nodePalette(node.type);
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
      candidateFill,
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
  private forces: ClusterForceSettings;
  private meanDepth: number;
  private dragId: string | null = null;
  alpha = 1;

  constructor(
    graphNodes: GraphNode[],
    graphEdges: GraphEdge[],
    visuals: Map<string, NodeVisual>,
    mode: ClusterGravityMode,
    savedPositions?: Record<string, { x: number; y: number }>,
    forces: ClusterForceSettings = DEFAULT_CLUSTER_FORCES,
  ) {
    this.mode = mode;
    this.forces = { ...forces };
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

    // Order connected components largest first so major clusters anchor the center.
    const orderIdx = components
      .map((members, idx) => ({ idx, size: members.length }))
      .sort((a, b) => b.size - a.size)
      .map((x) => x.idx);
    const remapComp = new Map<number, number>(orderIdx.map((oldIdx, newIdx) => [oldIdx, newIdx]));
    const orderedComponents = orderIdx.map((i) => components[i]);

    let depthSum = 0;
    let depthCount = 0;
    for (const n of graphNodes) {
      const cidOld = compOf.get(n.id);
      const cidNew = cidOld !== undefined ? remapComp.get(cidOld) : undefined;
      if (cidNew !== undefined && orderedComponents[cidNew].length >= 3) {
        depthSum += visuals.get(n.id)?.depth ?? 0;
        depthCount++;
      }
    }
    this.meanDepth = depthCount ? depthSum / depthCount : 0;

    // Seed component centroids: main clusters near center, short islands wrapped radially outside.
    const mainComponents = orderedComponents.filter((m, idx) => m.length >= 4 || idx === 0);
    const coreRadius = Math.max(240, Math.sqrt(mainComponents.reduce((s, m) => s + m.length, 0)) * 78);
    const compCenter = new Map<number, { x: number; y: number }>();

    let spiralSlot = 0;
    orderedComponents.forEach((members, cid) => {
      const isMain = members.length >= 4 || cid === 0;
      if (isMain) {
        if (cid === 0) {
          compCenter.set(cid, { x: 0, y: 0 });
        } else {
          const angle = ((cid - 1) / Math.max(1, mainComponents.length - 1)) * Math.PI * 2 - Math.PI / 2;
          const r = 170 + Math.sqrt(members.length) * 32;
          compCenter.set(cid, { x: Math.cos(angle) * r, y: Math.sin(angle) * r });
        }
      } else {
        const angle = spiralSlot * GOLDEN_ANGLE;
        const r = coreRadius + 55 + Math.sqrt(spiralSlot) * 58;
        compCenter.set(cid, { x: Math.cos(angle) * r, y: Math.sin(angle) * r });
        spiralSlot++;
      }
    });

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

    for (const node of graphNodes) {
      const vis = visuals.get(node.id);
      const radius = vis?.radius ?? 14;
      const depth = vis?.depth ?? 0;
      const degree = vis?.degree ?? 0;
      const tier = vis?.tier ?? 3;
      const isolated = node.type === 'source' || !adj.has(node.id);
      const oldCid = compOf.get(node.id);
      const cid = oldCid !== undefined ? (remapComp.get(oldCid) ?? -1) : -1;
      const componentSize = cid >= 0 ? orderedComponents[cid].length : 1;

      const jx = (hash01(node.id, 1) - 0.5) * 48;
      const jy = (hash01(node.id, 2) - 0.5) * 48;

      let initX: number;
      let initY: number;
      if (isolated) {
        const angle = spiralSlot * GOLDEN_ANGLE;
        const r = coreRadius + 75 + Math.sqrt(spiralSlot) * 54;
        initX = Math.cos(angle) * r + jx * 0.4;
        initY = Math.sin(angle) * r + jy * 0.4;
        spiralSlot++;
      } else {
        const center = compCenter.get(cid) ?? { x: 0, y: 0 };
        if (componentSize <= 3) {
          const angle = hash01(node.id, 3) * Math.PI * 2;
          const localOrbit = 28 + (compRank.get(node.id) ?? 0) * 26;
          initX = center.x + Math.cos(angle) * localOrbit;
          initY = center.y + Math.sin(angle) * localOrbit;
        } else if (mode === 'flow') {
          initX = center.x + (depth - this.meanDepth) * (this.forces.linkLength * 1.15) + jx;
          initY = center.y + jy * 2.2;
        } else {
          const rank = compRank.get(node.id) ?? 0;
          const angle = hash01(node.id, 3) * Math.PI * 2;
          const orbit = rank === 0 ? 12 : 64 + Math.sqrt(rank) * 34;
          initX = center.x + Math.cos(angle) * orbit;
          initY = center.y + Math.sin(angle) * orbit;
        }
      }

      const saved = savedPositions?.[node.id];
      const simNode: SimNode = {
        id: node.id,
        x: saved ? saved.x : initX,
        y: saved ? saved.y : initY,
        vx: 0,
        vy: 0,
        radius,
        depth,
        component: cid,
        componentSize,
        degree,
        tier,
        isolated,
        pinned: false,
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

  setForces(next: ClusterForceSettings): void {
    this.forces = { ...next };
    this.reheat(0.45);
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

  warm(ticks = 130): void {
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

    // Pairwise Coulomb repulsion + soft collision separation scaled by separation slider.
    const sep = Math.max(0.4, this.forces.separation);
    const repulseK = 4600 * sep;
    const maxDist = 680 * Math.sqrt(sep);
    const minSepPad = 42 * sep;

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

        const sameCluster = !a.isolated && a.component >= 0 && a.component === b.component;
        const charge = (sameCluster ? 0.92 : 1.05) * repulseK;
        let force = dist < maxDist ? charge / (d2 + 160) : 0;

        const minSep = a.radius + b.radius + minSepPad;
        if (dist < minSep) {
          force += (minSep - dist) * 0.42;
        }

        fx[i] -= ux * force;
        fy[i] -= uy * force;
        fx[j] += ux * force;
        fy[j] += uy * force;
      }
    }

    // Spring attraction along semantic edges governed by linkLength slider.
    const springK = 0.058;
    for (const edge of this.edges) {
      const i = indexById.get(edge.source.id);
      const j = indexById.get(edge.target.id);
      if (i === undefined || j === undefined) continue;
      const a = ns[i];
      const b = ns[j];
      const dx = b.x - a.x;
      const dy = b.y - a.y;
      const dist = Math.hypot(dx, dy) || 1;
      const rest = this.forces.linkLength + a.radius + b.radius;
      const pull = (dist - rest) * springK;
      const ux = dx / dist;
      const uy = dy / dist;
      fx[i] += ux * pull;
      fy[i] += uy * pull;
      fx[j] -= ux * pull;
      fy[j] -= uy * pull;
    }

    // Component centroids for cohesive clusters (both main hubs and short islands).
    const compSumX = new Map<number, number>();
    const compSumY = new Map<number, number>();
    const compCount = new Map<number, number>();
    for (const n of ns) {
      if (n.isolated || n.component < 0) continue;
      compSumX.set(n.component, (compSumX.get(n.component) ?? 0) + n.x);
      compSumY.set(n.component, (compSumY.get(n.component) ?? 0) + n.y);
      compCount.set(n.component, (compCount.get(n.component) ?? 0) + 1);
    }

    // Universal Obsidian-style radial gravity + optional flow bias for connected arguments.
    const grav = this.forces.centerGravity;
    const flowBias = this.forces.flowBias;

    for (let i = 0; i < len; i++) {
      const n = ns[i];
      if (n.isolated) {
        // Isolated singletons orbit freely around the main graph via gentle radial gravity + repulsion.
        const gIso = 0.01 * grav;
        fx[i] += -n.x * gIso;
        fy[i] += -n.y * gIso;
        continue;
      }

      const count = compCount.get(n.component) ?? 1;
      const cx = (compSumX.get(n.component) ?? 0) / count;
      const cy = (compSumY.get(n.component) ?? 0) / count;

      if (n.componentSize <= 3) {
        // Short islands stay tight internally and wrap smoothly around the main graph without rigid lanes.
        const gShort = 0.013 * grav;
        fx[i] += (cx - n.x) * 0.012 + -n.x * gShort;
        fy[i] += (cy - n.y) * 0.012 + -n.y * gShort;
        continue;
      }

      if (this.mode === 'flow') {
        const gMain = 0.015 * grav;
        const targetX = (n.depth - this.meanDepth) * (this.forces.linkLength * 1.15);
        fx[i] += (targetX - n.x) * (0.042 * flowBias) + -n.x * gMain;
        fy[i] += (cy - n.y) * 0.008 + -n.y * gMain;
      } else {
        const gHub = (n.tier === 1 ? 0.026 : 0.018) * grav;
        const cohesion = n.tier === 1 ? 0.024 : 0.014;
        fx[i] += (cx - n.x) * cohesion + -n.x * gHub;
        fy[i] += (cy - n.y) * cohesion + -n.y * gHub;
      }
    }

    const damping = 0.84;
    const stepScale = Math.max(0.25, Math.min(1, this.alpha * 1.5));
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
      this.alpha *= 0.985;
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
      minX = Math.min(minX, n.x - n.radius - 54);
      maxX = Math.max(maxX, n.x + n.radius + 54);
      minY = Math.min(minY, n.y - n.radius - 40);
      maxY = Math.max(maxY, n.y + n.radius + 52);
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
