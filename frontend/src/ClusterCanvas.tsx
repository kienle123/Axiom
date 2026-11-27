import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { Viewport } from '@xyflow/react';
import { Crosshair, Maximize2, Minus, Plus, RotateCcw, SlidersHorizontal } from 'lucide-react';
import {
  ClusterSimulation,
  computeNodeVisuals,
  DEFAULT_CLUSTER_FORCES,
  edgeGeometry,
  type ClusterForceSettings,
  type ClusterGravityMode,
} from './clusterLayout';
import { dependency, flowLabel } from './graphNavigation';
import { compactNodeName, nodeName } from './graphPresentation';
import { edgeOrigin, type Graph, type GraphEdge, type GraphNode } from './types';

export type ClusterCanvasMemory = {
  positions?: Record<string, { x: number; y: number }>;
  viewport?: Viewport;
};

type ClusterCanvasProps = {
  graph: Graph;
  contextGraph: Graph;
  selected: string | null;
  mode: ClusterGravityMode;
  memory: ClusterCanvasMemory;
  onSelect: (node: GraphNode) => void;
  onSelectEdge: (edge: GraphEdge) => void;
};

type Camera = { x: number; y: number; zoom: number };

const FORCES_STORAGE_KEY = 'axiom.cluster.forces';

function loadForces(): ClusterForceSettings {
  try {
    const raw = localStorage.getItem(FORCES_STORAGE_KEY);
    if (!raw) return DEFAULT_CLUSTER_FORCES;
    const parsed = JSON.parse(raw) as Partial<ClusterForceSettings>;
    return {
      separation:
        typeof parsed.separation === 'number'
          ? Math.max(0.4, Math.min(3.0, parsed.separation))
          : DEFAULT_CLUSTER_FORCES.separation,
      linkLength:
        typeof parsed.linkLength === 'number'
          ? Math.max(60, Math.min(300, parsed.linkLength))
          : DEFAULT_CLUSTER_FORCES.linkLength,
      centerGravity:
        typeof parsed.centerGravity === 'number'
          ? Math.max(0.05, Math.min(1.0, parsed.centerGravity))
          : DEFAULT_CLUSTER_FORCES.centerGravity,
      flowBias:
        typeof parsed.flowBias === 'number'
          ? Math.max(0, Math.min(1.0, parsed.flowBias))
          : DEFAULT_CLUSTER_FORCES.flowBias,
    };
  } catch {
    return DEFAULT_CLUSTER_FORCES;
  }
}

function clampZoom(z: number): number {
  return Math.max(0.22, Math.min(2.6, z));
}

function fitCamera(
  bounds: { minX: number; maxX: number; minY: number; maxY: number },
  width: number,
  height: number,
): Camera {
  const w = Math.max(240, width);
  const h = Math.max(240, height);
  const bw = Math.max(120, bounds.maxX - bounds.minX);
  const bh = Math.max(120, bounds.maxY - bounds.minY);
  const padX = 56;
  const padTop = 54;
  const padBottom = 68;
  const zoom = Math.max(0.28, Math.min(1.15, (w - padX * 2) / bw, (h - padTop - padBottom) / bh));
  const cx = (bounds.minX + bounds.maxX) / 2;
  const cy = (bounds.minY + bounds.maxY) / 2;
  return {
    x: w / 2 - cx * zoom,
    y: (h - padBottom + padTop) / 2 - cy * zoom,
    zoom,
  };
}

function wrapWords(text: string, maxLen = 22): string[] {
  const words = text.split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const lines: string[] = [];
  let line = '';
  for (const w of words) {
    if (!line) line = w;
    else if (line.length + 1 + w.length <= maxLen) line += ' ' + w;
    else {
      lines.push(line);
      line = w;
      if (lines.length === 2) break;
    }
  }
  if (lines.length < 2 && line) lines.push(line);
  if (lines.length === 2 && words.join(' ').length > lines.join(' ').length + 2) {
    lines[1] = lines[1].slice(0, Math.max(4, maxLen - 1)).trimEnd() + '…';
  }
  return lines;
}

export default function ClusterCanvas({
  graph,
  contextGraph,
  selected,
  mode,
  memory,
  onSelect,
  onSelectEdge,
}: ClusterCanvasProps) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [forces, setForces] = useState<ClusterForceSettings>(loadForces);
  const [forcesOpen, setForcesOpen] = useState(false);
  const forcesRef = useRef(forces);
  forcesRef.current = forces;

  const visuals = useMemo(
    () => computeNodeVisuals(graph.nodes, graph.edges, mode),
    [graph.nodes, graph.edges, mode],
  );

  const labels = useMemo(() => {
    const map = new Map<string, string>();
    for (const node of graph.nodes) {
      const full = nodeName(node, contextGraph);
      map.set(node.id, compactNodeName(full, node.type, !node.name?.trim()));
    }
    return map;
  }, [graph.nodes, contextGraph]);

  const nodesById = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph.nodes]);

  const adjacency = useMemo(() => {
    const map = new Map<string, { neighbors: Set<string>; edges: Set<string> }>();
    const touch = (id: string) => {
      let item = map.get(id);
      if (!item) {
        item = { neighbors: new Set([id]), edges: new Set() };
        map.set(id, item);
      }
      return item;
    };
    for (const e of graph.edges) {
      if (e.type === 'reported_in') continue;
      const a = touch(e.source);
      const b = touch(e.target);
      a.neighbors.add(e.target);
      a.edges.add(e.id);
      b.neighbors.add(e.source);
      b.edges.add(e.id);
    }
    return map;
  }, [graph.edges]);

  const simRef = useRef<ClusterSimulation | null>(null);
  const camRef = useRef<Camera>(memory.viewport ? { ...memory.viewport } : { x: 400, y: 260, zoom: 0.9 });
  const targetCamRef = useRef<Camera | null>(null);
  const hoverNodeRef = useRef<string | null>(null);
  const hoverEdgeRef = useRef<string | null>(null);
  const dragRef = useRef<
    | { kind: 'node'; id: string; startX: number; startY: number; moved: boolean }
    | { kind: 'pan'; startX: number; startY: number; camStartX: number; camStartY: number; moved: boolean }
    | null
  >(null);
  const rafRef = useRef<number>(0);

  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const graphRef = useRef(graph);
  graphRef.current = graph;
  const visualsRef = useRef(visuals);
  visualsRef.current = visuals;
  const labelsRef = useRef(labels);
  labelsRef.current = labels;
  const adjacencyRef = useRef(adjacency);
  adjacencyRef.current = adjacency;
  const memoryRef = useRef(memory);
  memoryRef.current = memory;
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  const onSelectEdgeRef = useRef(onSelectEdge);
  onSelectEdgeRef.current = onSelectEdge;
  const nodesByIdRef = useRef(nodesById);
  nodesByIdRef.current = nodesById;

  const scheduleDraw = useCallback(() => {
    if (rafRef.current) return;
    const tick = () => {
      rafRef.current = 0;
      const canvas = canvasRef.current;
      const sim = simRef.current;
      if (!canvas || !sim) return;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;

      const moving = sim.step();
      if (moving) {
        memoryRef.current.positions = sim.positionsSnapshot();
      }

      let camAnimating = false;
      const tCam = targetCamRef.current;
      if (tCam) {
        const cam = camRef.current;
        cam.x += (tCam.x - cam.x) * 0.22;
        cam.y += (tCam.y - cam.y) * 0.22;
        cam.zoom += (tCam.zoom - cam.zoom) * 0.22;
        if (
          Math.abs(tCam.x - cam.x) < 0.5 &&
          Math.abs(tCam.y - cam.y) < 0.5 &&
          Math.abs(tCam.zoom - cam.zoom) < 0.002
        ) {
          camRef.current = { ...tCam };
          targetCamRef.current = null;
        } else {
          camAnimating = true;
        }
        memoryRef.current.viewport = { ...camRef.current };
      }

      const dpr = Math.min(2.5, window.devicePixelRatio || 1);
      const cssW = canvas.width / dpr;
      const cssH = canvas.height / dpr;
      const cam = camRef.current;

      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = '#f2f5ee';
      ctx.fillRect(0, 0, cssW, cssH);

      // Subtle Obsidian-like dot background synced with pan/zoom.
      const step = 28 * cam.zoom;
      if (step >= 9) {
        const startX = ((cam.x % step) + step) % step;
        const startY = ((cam.y % step) + step) % step;
        ctx.fillStyle = '#cdd7c8';
        for (let gx = startX; gx < cssW; gx += step) {
          for (let gy = startY; gy < cssH; gy += step) {
            ctx.fillRect(gx - 0.75, gy - 0.75, 1.5, 1.5);
          }
        }
      }

      ctx.save();
      ctx.translate(cam.x, cam.y);
      ctx.scale(cam.zoom, cam.zoom);

      const focusId = hoverNodeRef.current ?? selectedRef.current;
      const focusAdj = focusId ? adjacencyRef.current.get(focusId) : undefined;
      const litNodes = focusAdj?.neighbors ?? (focusId ? new Set([focusId]) : null);
      const litEdges = focusAdj?.edges ?? null;
      const hoveredEdgeId = hoverEdgeRef.current;
      const curEdges = graphRef.current.edges;
      const curVisuals = visualsRef.current;
      const curNodesById = nodesByIdRef.current;
      const curLabels = labelsRef.current;

      const drawEdge = (edge: GraphEdge, isLit: boolean) => {
        const rel = dependency(edge);
        const fromId = rel?.input ?? edge.source;
        const toId = rel?.result ?? edge.target;
        const a = sim.byId.get(fromId);
        const b = sim.byId.get(toId);
        if (!a || !b || a === b) return;

        const origin = edgeOrigin(edge);
        const scattered = origin === 'scattered_support';
        const contra = edge.type === 'contradicts';
        const hasFocus = Boolean(focusId || hoveredEdgeId);

        const baseStroke = contra
          ? '#8d4834'
          : scattered
            ? isLit
              ? '#874e06'
              : '#b57312'
            : isLit
              ? '#1f4b3b'
              : '#4a675c';
        const alpha =
          edge.type === 'reported_in' ? (isLit ? 0.65 : 0.18) : hasFocus ? (isLit ? 0.98 : 0.15) : 0.84;

        const { cx, cy } = edgeGeometry(a, b);
        const targetDist = Math.hypot(b.x - cx, b.y - cy) || 1;
        const endPad = b.radius + 3;
        const ex = b.x - ((b.x - cx) / targetDist) * endPad;
        const ey = b.y - ((b.y - cy) / targetDist) * endPad;

        ctx.save();
        ctx.globalAlpha = alpha;
        ctx.strokeStyle = baseStroke;
        ctx.lineWidth =
          (isLit ? 2.5 : edge.type === 'reported_in' ? 1 : 1.7) / Math.max(0.55, Math.sqrt(cam.zoom));
        if (edge.candidate) {
          ctx.setLineDash(scattered ? [3, 4] : [5, 4]);
        }
        ctx.beginPath();
        ctx.moveTo(a.x, a.y);
        ctx.quadraticCurveTo(cx, cy, ex, ey);
        ctx.stroke();

        // Directional arrowhead.
        ctx.setLineDash([]);
        const angle = Math.atan2(ey - cy, ex - cx);
        const headLen = isLit ? 9.5 : 7.5;
        ctx.fillStyle = baseStroke;
        ctx.beginPath();
        ctx.moveTo(ex, ey);
        ctx.lineTo(
          ex - headLen * Math.cos(angle - Math.PI / 7),
          ey - headLen * Math.sin(angle - Math.PI / 7),
        );
        ctx.lineTo(
          ex - headLen * Math.cos(angle + Math.PI / 7),
          ey - headLen * Math.sin(angle + Math.PI / 7),
        );
        ctx.closePath();
        ctx.fill();
        ctx.restore();

        // Reveal relationship labels cleanly only on lit/hovered edges so clusters stay uncluttered.
        if (isLit && cam.zoom >= 0.42 && edge.type !== 'reported_in') {
          const lx = 0.25 * a.x + 0.5 * cx + 0.25 * b.x;
          const ly = 0.25 * a.y + 0.5 * cy + 0.25 * b.y;
          const text = flowLabel(edge);
          const fontSize = Math.max(9.5, 11 / Math.max(0.7, Math.sqrt(cam.zoom)));
          ctx.save();
          ctx.font = `500 ${fontSize}px "DM Sans Variable", -apple-system, sans-serif`;
          const tw = ctx.measureText(text).width;
          const pw = tw + 10;
          const ph = fontSize + 6;
          ctx.fillStyle = scattered ? 'rgba(253, 245, 230, 0.96)' : 'rgba(249, 250, 246, 0.94)';
          ctx.strokeStyle = scattered ? '#e8c888' : '#d7e2d1';
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.roundRect(lx - pw / 2, ly - ph / 2, pw, ph, 4);
          ctx.fill();
          ctx.stroke();
          ctx.fillStyle = scattered ? '#8c5a12' : '#4a6457';
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';
          ctx.fillText(text, lx, ly + 0.5);
          ctx.restore();
        }
      };

      // Draw non-lit edges underneath lit edges.
      for (const edge of curEdges) {
        const isLit = Boolean(edge.id === hoveredEdgeId || litEdges?.has(edge.id));
        if (!isLit) drawEdge(edge, false);
      }
      for (const edge of curEdges) {
        const isLit = Boolean(edge.id === hoveredEdgeId || litEdges?.has(edge.id));
        if (isLit) drawEdge(edge, true);
      }

      // Draw nodes sorted so smaller tiers sit beneath major headline nodes.
      const drawOrder = [...sim.nodes].sort((a, b) => b.tier - a.tier);
      const hasFocus = Boolean(focusId || hoveredEdgeId);
      const edgeEndpoints = hoveredEdgeId ? curEdges.find((e) => e.id === hoveredEdgeId) : undefined;

      for (const s of drawOrder) {
        const node = curNodesById.get(s.id);
        const vis = curVisuals.get(s.id);
        if (!node || !vis) continue;

        const isSelected = s.id === selectedRef.current;
        const isHovered = s.id === hoverNodeRef.current;
        const isLit = Boolean(
          isSelected ||
          isHovered ||
          litNodes?.has(s.id) ||
          (edgeEndpoints && (edgeEndpoints.source === s.id || edgeEndpoints.target === s.id)),
        );
        const dim = hasFocus && !isLit;

        ctx.save();
        ctx.globalAlpha = dim ? 0.22 : 1;

        // Luminous outer ring for Tier 1 major results, hovered nodes, or selected node.
        if (vis.tier === 1 && !dim) {
          ctx.fillStyle = vis.color + '26';
          ctx.beginPath();
          ctx.arc(s.x, s.y, s.radius + 7, 0, Math.PI * 2);
          ctx.fill();
        }
        if (isSelected) {
          ctx.strokeStyle = '#23523a';
          ctx.lineWidth = 2.8;
          ctx.beginPath();
          ctx.arc(s.x, s.y, s.radius + 4.5, 0, Math.PI * 2);
          ctx.stroke();
        } else if (isHovered) {
          ctx.fillStyle = vis.color + '2e';
          ctx.beginPath();
          ctx.arc(s.x, s.y, s.radius + 7.5, 0, Math.PI * 2);
          ctx.fill();
        }

        // Main node circle with subtle lift shadow and distinct candidate/reviewed fill.
        if (!dim) {
          ctx.shadowColor = 'rgba(20, 36, 27, 0.14)';
          ctx.shadowBlur = vis.tier === 1 ? 10 : 5;
          ctx.shadowOffsetY = 2;
        }
        ctx.fillStyle = node.candidate ? vis.candidateFill : vis.fill;
        ctx.strokeStyle = vis.color;
        ctx.lineWidth = vis.tier === 1 ? 2.8 : vis.tier === 2 ? 2.2 : 1.8;
        if (node.candidate) ctx.setLineDash([4.5, 3]);
        ctx.beginPath();
        ctx.arc(s.x, s.y, s.radius, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowColor = 'transparent';
        ctx.shadowBlur = 0;
        ctx.shadowOffsetY = 0;
        ctx.stroke();
        ctx.setLineDash([]);

        // Center dot accent on major Tier-1 candidates so big headline claims stand out even unreviewed.
        if (vis.tier === 1 && node.candidate) {
          ctx.fillStyle = vis.color + '55';
          ctx.beginPath();
          ctx.arc(s.x, s.y, Math.max(4, s.radius * 0.42), 0, Math.PI * 2);
          ctx.fill();
        }

        // Label with semantic zoom + always-on visibility for lit neighborhood & major results.
        const showLabel = isLit || isSelected || cam.zoom >= vis.labelMinZoom;
        if (showLabel) {
          const text = curLabels.get(s.id) ?? node.type;
          const lines = wrapWords(text, vis.tier === 1 ? 26 : 22);
          const fontSize = vis.tier === 1 ? 13 : vis.tier === 2 ? 11.5 : 10.5;
          const weight = vis.tier === 1 ? 650 : 550;
          ctx.font = `${weight} ${fontSize}px "Manrope Variable", "DM Sans Variable", -apple-system, sans-serif`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'top';
          const lineHeight = fontSize + 3;
          let ty = s.y + s.radius + 6;
          for (const line of lines) {
            ctx.lineWidth = 4;
            ctx.strokeStyle = isSelected ? '#cfe4d3' : 'rgba(242, 245, 238, 0.96)';
            ctx.strokeText(line, s.x, ty);
            ctx.fillStyle = isSelected
              ? '#143824'
              : vis.tier === 1
                ? '#112018'
                : vis.tier === 2
                  ? '#1e3328'
                  : '#32473c';
            ctx.fillText(line, s.x, ty);
            ty += lineHeight;
          }
        }

        ctx.restore();
      }

      ctx.restore();

      if (moving || camAnimating) scheduleDraw();
    };
    rafRef.current = requestAnimationFrame(tick);
  }, []);

  // Rebuild simulation cleanly when graph topology or gravity mode changes.
  useEffect(() => {
    const sim = new ClusterSimulation(
      graph.nodes,
      graph.edges,
      visuals,
      mode,
      memoryRef.current.positions,
      forcesRef.current,
    );
    sim.warm(memoryRef.current.positions ? 8 : 130);
    simRef.current = sim;
    memoryRef.current.positions = sim.positionsSnapshot();

    const canvas = canvasRef.current;
    if (!memoryRef.current.viewport && canvas) {
      const dpr = Math.min(2.5, window.devicePixelRatio || 1);
      camRef.current = fitCamera(sim.bounds(), canvas.width / dpr || 800, canvas.height / dpr || 540);
      memoryRef.current.viewport = { ...camRef.current };
    } else if (memoryRef.current.viewport) {
      camRef.current = { ...memoryRef.current.viewport };
    }
    targetCamRef.current = null;
    scheduleDraw();
  }, [graph.nodes, graph.edges, visuals, mode, scheduleDraw]);

  // Redraw when spotlight/selection changes without rebuilding positions or snapping camera.
  useEffect(() => {
    scheduleDraw();
  }, [selected, labels, scheduleDraw]);

  // ResizeObserver for crisp HiDPI canvas sizing.
  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;
    const resize = () => {
      const rect = wrap.getBoundingClientRect();
      const width = Math.max(100, Math.round(rect.width));
      const height = Math.max(100, Math.round(rect.height));
      const dpr = Math.min(2.5, window.devicePixelRatio || 1);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      if (!memoryRef.current.viewport && simRef.current) {
        camRef.current = fitCamera(simRef.current.bounds(), width, height);
        memoryRef.current.viewport = { ...camRef.current };
      }
      scheduleDraw();
    };
    resize();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(resize);
    observer.observe(wrap);
    return () => observer.disconnect();
  }, [scheduleDraw]);

  // Native non-passive wheel listener for smooth cursor-anchored zooming.
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      targetCamRef.current = null;
      const rect = canvas.getBoundingClientRect();
      const sx = event.clientX - rect.left;
      const sy = event.clientY - rect.top;
      const cam = camRef.current;
      const factor = Math.exp(-event.deltaY * 0.0016);
      const nextZoom = clampZoom(cam.zoom * factor);
      const worldX = (sx - cam.x) / cam.zoom;
      const worldY = (sy - cam.y) / cam.zoom;
      camRef.current = {
        x: sx - worldX * nextZoom,
        y: sy - worldY * nextZoom,
        zoom: nextZoom,
      };
      memoryRef.current.viewport = { ...camRef.current };
      scheduleDraw();
    };
    canvas.addEventListener('wheel', onWheel, { passive: false });
    return () => canvas.removeEventListener('wheel', onWheel);
  }, [scheduleDraw]);

  useEffect(() => {
    return () => {
      if (rafRef.current) cancelAnimationFrame(rafRef.current);
    };
  }, []);

  const toWorld = (clientX: number, clientY: number) => {
    const canvas = canvasRef.current!;
    const rect = canvas.getBoundingClientRect();
    const sx = clientX - rect.left;
    const sy = clientY - rect.top;
    const cam = camRef.current;
    return { sx, sy, wx: (sx - cam.x) / cam.zoom, wy: (sy - cam.y) / cam.zoom };
  };

  const handlePointerDown = (event: React.PointerEvent<HTMLCanvasElement>) => {
    if (event.button !== 0 || !simRef.current || !canvasRef.current) return;
    targetCamRef.current = null;
    const { sx, sy, wx, wy } = toWorld(event.clientX, event.clientY);
    const hit = simRef.current.nodeAt(wx, wy, camRef.current.zoom);
    canvasRef.current.setPointerCapture(event.pointerId);
    if (hit) {
      dragRef.current = { kind: 'node', id: hit.id, startX: sx, startY: sy, moved: false };
      simRef.current.pin(hit.id, wx, wy);
      canvasRef.current.style.cursor = 'grabbing';
      scheduleDraw();
    } else {
      dragRef.current = {
        kind: 'pan',
        startX: sx,
        startY: sy,
        camStartX: camRef.current.x,
        camStartY: camRef.current.y,
        moved: false,
      };
      canvasRef.current.style.cursor = 'grabbing';
    }
  };

  const handlePointerMove = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const sim = simRef.current;
    if (!canvas || !sim) return;
    const { sx, sy, wx, wy } = toWorld(event.clientX, event.clientY);
    const drag = dragRef.current;
    if (drag) {
      if (!drag.moved && Math.hypot(sx - drag.startX, sy - drag.startY) > 3.5) {
        drag.moved = true;
      }
      if (drag.kind === 'node') {
        sim.movePin(drag.id, wx, wy);
        scheduleDraw();
      } else {
        camRef.current = {
          ...camRef.current,
          x: drag.camStartX + (sx - drag.startX),
          y: drag.camStartY + (sy - drag.startY),
        };
        memoryRef.current.viewport = { ...camRef.current };
        scheduleDraw();
      }
      return;
    }

    const hitNode = sim.nodeAt(wx, wy, camRef.current.zoom);
    const nextNodeId = hitNode?.id ?? null;
    const nextEdge = hitNode ? null : sim.edgeAt(wx, wy, graphRef.current.edges, camRef.current.zoom);
    const nextEdgeId = nextEdge?.id ?? null;
    canvas.style.cursor = hitNode || nextEdge ? 'pointer' : 'grab';
    if (nextNodeId !== hoverNodeRef.current || nextEdgeId !== hoverEdgeRef.current) {
      hoverNodeRef.current = nextNodeId;
      hoverEdgeRef.current = nextEdgeId;
      scheduleDraw();
    }
  };

  const handlePointerUp = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const sim = simRef.current;
    const drag = dragRef.current;
    dragRef.current = null;
    if (canvas?.hasPointerCapture(event.pointerId)) {
      canvas.releasePointerCapture(event.pointerId);
    }
    if (!sim || !drag) return;
    if (drag.kind === 'node') {
      sim.unpin(drag.id);
      memoryRef.current.positions = sim.positionsSnapshot();
      if (!drag.moved) {
        const node = nodesByIdRef.current.get(drag.id);
        if (node) onSelectRef.current(node);
      }
      scheduleDraw();
    } else if (!drag.moved) {
      const { wx, wy } = toWorld(event.clientX, event.clientY);
      const hitEdge = sim.edgeAt(wx, wy, graphRef.current.edges, camRef.current.zoom);
      if (hitEdge) onSelectEdgeRef.current(hitEdge);
    }
    if (canvas) canvas.style.cursor = hoverNodeRef.current || hoverEdgeRef.current ? 'pointer' : 'grab';
  };

  const handleDoubleClick = (event: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    const sim = simRef.current;
    if (!canvas || !sim) return;
    const { wx, wy } = toWorld(event.clientX, event.clientY);
    const hit = sim.nodeAt(wx, wy, camRef.current.zoom);
    if (!hit) return;
    const dpr = Math.min(2.5, window.devicePixelRatio || 1);
    const w = canvas.width / dpr;
    const h = canvas.height / dpr;
    const zoom = Math.max(0.85, camRef.current.zoom);
    targetCamRef.current = { x: w / 2 - hit.x * zoom, y: h / 2 - hit.y * zoom, zoom };
    scheduleDraw();
  };

  const zoomBy = (factor: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = Math.min(2.5, window.devicePixelRatio || 1);
    const cx = canvas.width / (2 * dpr);
    const cy = canvas.height / (2 * dpr);
    const cam = camRef.current;
    const nextZoom = clampZoom(cam.zoom * factor);
    const wx = (cx - cam.x) / cam.zoom;
    const wy = (cy - cam.y) / cam.zoom;
    targetCamRef.current = { x: cx - wx * nextZoom, y: cy - wy * nextZoom, zoom: nextZoom };
    scheduleDraw();
  };

  const handleFit = () => {
    const canvas = canvasRef.current;
    const sim = simRef.current;
    if (!canvas || !sim) return;
    const dpr = Math.min(2.5, window.devicePixelRatio || 1);
    targetCamRef.current = fitCamera(sim.bounds(), canvas.width / dpr, canvas.height / dpr);
    scheduleDraw();
  };

  const handleCenterSelected = () => {
    const canvas = canvasRef.current;
    const sim = simRef.current;
    const id = selectedRef.current;
    if (!canvas || !sim || !id) return;
    const node = sim.byId.get(id);
    if (!node) return;
    const dpr = Math.min(2.5, window.devicePixelRatio || 1);
    const w = canvas.width / dpr;
    const h = canvas.height / dpr;
    const zoom = Math.max(0.85, camRef.current.zoom);
    targetCamRef.current = { x: w / 2 - node.x * zoom, y: h / 2 - node.y * zoom, zoom };
    scheduleDraw();
  };

  const updateForces = (patch: Partial<ClusterForceSettings>) => {
    setForces((prev) => {
      const next = { ...prev, ...patch };
      try {
        localStorage.setItem(FORCES_STORAGE_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage restrictions.
      }
      simRef.current?.setForces(next);
      scheduleDraw();
      return next;
    });
  };

  return (
    <div className="cluster-canvas-wrap" ref={wrapRef}>
      <canvas
        ref={canvasRef}
        className="cluster-canvas"
        aria-label="Interactive knowledge cluster canvas"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerLeave={() => {
          if (hoverNodeRef.current || hoverEdgeRef.current) {
            hoverNodeRef.current = null;
            hoverEdgeRef.current = null;
            scheduleDraw();
          }
        }}
        onDoubleClick={handleDoubleClick}
      />
      <div className="cluster-controls" role="group" aria-label="Zoom controls">
        <button type="button" onClick={() => zoomBy(1.28)} title="Zoom in" aria-label="Zoom in">
          <Plus size={14} />
        </button>
        <button type="button" onClick={() => zoomBy(1 / 1.28)} title="Zoom out" aria-label="Zoom out">
          <Minus size={14} />
        </button>
        <button type="button" onClick={handleFit} title="Fit graph" aria-label="Fit graph">
          <Maximize2 size={13} />
        </button>
        {selected && (
          <button
            type="button"
            onClick={handleCenterSelected}
            title="Center selected node"
            aria-label="Center selected node"
          >
            <Crosshair size={13} />
          </button>
        )}
        <button
          type="button"
          className={forcesOpen ? 'active' : ''}
          aria-expanded={forcesOpen}
          onClick={() => setForcesOpen((open) => !open)}
          title="Graph physics settings"
          aria-label="Graph physics settings"
        >
          <SlidersHorizontal size={13} />
        </button>
      </div>
      {forcesOpen && (
        <div className="cluster-forces-popover" role="region" aria-label="Graph force controls">
          <div className="cluster-forces-head">
            <strong>Cluster forces</strong>
            <button
              type="button"
              className="text-button"
              onClick={() => updateForces(DEFAULT_CLUSTER_FORCES)}
              title="Reset force settings"
            >
              <RotateCcw size={11} />
              Reset
            </button>
          </div>
          <label className="cluster-force-row">
            <span>
              Node separation <strong>{forces.separation.toFixed(2)}×</strong>
            </span>
            <input
              type="range"
              aria-label="Node separation"
              min={0.4}
              max={3.0}
              step={0.05}
              value={forces.separation}
              onChange={(e) => updateForces({ separation: Number(e.target.value) })}
            />
          </label>
          <label className="cluster-force-row">
            <span>
              Link length <strong>{Math.round(forces.linkLength)} px</strong>
            </span>
            <input
              type="range"
              aria-label="Link length"
              min={60}
              max={300}
              step={5}
              value={forces.linkLength}
              onChange={(e) => updateForces({ linkLength: Number(e.target.value) })}
            />
          </label>
          <label className="cluster-force-row">
            <span>
              Center gravity <strong>{forces.centerGravity.toFixed(2)}</strong>
            </span>
            <input
              type="range"
              aria-label="Center gravity"
              min={0.05}
              max={1.0}
              step={0.05}
              value={forces.centerGravity}
              onChange={(e) => updateForces({ centerGravity: Number(e.target.value) })}
            />
          </label>
          {mode === 'flow' && (
            <label className="cluster-force-row">
              <span>
                Flow bias <strong>{forces.flowBias.toFixed(2)}</strong>
              </span>
              <input
                type="range"
                aria-label="Flow bias"
                min={0}
                max={1.0}
                step={0.05}
                value={forces.flowBias}
                onChange={(e) => updateForces({ flowBias: Number(e.target.value) })}
              />
            </label>
          )}
        </div>
      )}
    </div>
  );
}
