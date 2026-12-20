import { useEffect, useMemo, useRef, useState, type MouseEvent } from 'react';
import {
  Background,
  BackgroundVariant,
  BaseEdge,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  useEdgesState,
  useInternalNode,
  useNodesState,
  type Connection,
  type EdgeProps,
  type Node,
  type NodeProps,
  type ReactFlowInstance,
  type Viewport,
} from '@xyflow/react';
import {
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  CircleDashed,
  GitBranch,
  Link2,
  Plus,
  Trash2,
} from 'lucide-react';
import type { Graph, GraphEdge, GraphNode } from './types';
import { edgeOrigin, humanize } from './types';
import { CitedText } from './Citations';
import { compactNodeName, nodeName, nodeSummary } from './graphPresentation';
import { dependency, flowLabel, type GraphMode } from './graphNavigation';
import { COMPACT_ROW, MARKER_DIAMETER, compactEdgePath, compactPositions } from './compactGraph';
import ClusterCanvas, { type ClusterCanvasMemory } from './ClusterCanvas';
import { resolveClusterMode, type GraphViewStyle } from './clusterLayout';

type CanvasMemory = { positions?: Record<string, { x: number; y: number }>; viewport?: Viewport };
type Presentation = 'compact' | 'expanded' | 'mixed';
export type GraphViewMemory = Partial<
  Record<Presentation | 'flow' | 'hub' | 'grid' | 'cards', CanvasMemory>
> & {
  flow?: ClusterCanvasMemory;
  hub?: ClusterCanvasMemory;
  style?: 'auto' | GraphViewStyle;
};

export type GraphDockProps = {
  graphMode: GraphMode;
  canTrace: boolean;
  viewCount: number;
  showAll: boolean;
  canAddLink: boolean;
  onOverview: () => void;
  onAll: () => void;
  onTrace: (direction: 'prerequisites' | 'consequences' | 'neighborhood') => void;
  onCollapseAll: (collapsed: boolean) => void;
  onAddNode: () => void;
  onAddLink: () => void;
  onDeleted: () => void;
  onToggleShowAll: () => void;
};

function ConnectionHandles() {
  return (
    <>
      <Handle type="target" id="forward-in" position={Position.Left} />
      <Handle type="source" id="forward-out" position={Position.Right} />
    </>
  );
}

function KnowledgeCard({ data, selected }: NodeProps) {
  const item = data.item as GraphNode;
  const source = item.type === 'source';
  const name = data.label as string;
  const toggle = (event: MouseEvent) => {
    event.stopPropagation();
    (data.toggle as (n: GraphNode) => void)(item);
  };
  if (data.compact) {
    return (
      <div
        className={`knowledge-marker ${item.type} ${item.candidate ? 'is-candidate' : ''} ${selected ? 'is-selected' : ''}`}
        style={{ width: MARKER_DIAMETER, height: MARKER_DIAMETER }}
        title={name}
      >
        {source && <BookOpen size={13} />}
        <ConnectionHandles />
        <span className="marker-label">{compactNodeName(name, item.type, !item.name?.trim())}</span>
        {!source && (
          <button
            className="icon-button nodrag nopan marker-expand"
            disabled={!!data.busy}
            aria-label={`Expand ${name}`}
            onClick={toggle}
          >
            <ChevronDown size={13} />
          </button>
        )}
      </div>
    );
  }
  return (
    <div className={`knowledge-card ${item.type} ${selected ? 'is-selected' : ''}`}>
      <div className="node-top">
        <span className={`node-kind ${item.type}`}>
          {source ? (
            <BookOpen size={13} />
          ) : item.type === 'derivation' ? (
            <GitBranch size={13} />
          ) : (
            <span className="type-dot" />
          )}
          {humanize(item.type)}
        </span>
        <span className="node-ref">{item.id.slice(0, 4)}</span>
        {!source && (
          <button
            className="icon-button nodrag nopan node-collapse"
            disabled={!!data.busy}
            title="Show name only"
            aria-label={`Collapse ${name}`}
            onClick={toggle}
          >
            <ChevronUp size={15} />
          </button>
        )}
      </div>
      <div className="node-name" title={name}>
        <CitedText text={name} />
      </div>
      <div className="node-statement">
        <CitedText text={nodeSummary(item)} />
      </div>
      <div className="node-bottom">
        {source ? (
          <>
            <BookOpen size={12} /> Source document
          </>
        ) : item.candidate ? (
          <>
            <CircleDashed size={12} /> Awaiting review
          </>
        ) : (
          <>
            <Check size={12} /> Human reviewed
          </>
        )}
        <Link2 size={12} />
      </div>
      <ConnectionHandles />
    </div>
  );
}
const nodeTypes = { knowledge: KnowledgeCard };
function CompactEdge({
  id,
  source,
  target,
  data,
  markerEnd,
  style,
  label,
  labelStyle,
  labelBgStyle,
}: EdgeProps) {
  const from = useInternalNode(source)?.internals.positionAbsolute;
  const to = useInternalNode(target)?.internals.positionAbsolute;
  if (!from || !to) return null;
  const center = (point: { x: number; y: number }) => ({
    x: point.x + MARKER_DIAMETER / 2,
    y: point.y + MARKER_DIAMETER / 2,
  });
  return (
    <BaseEdge
      id={id}
      {...compactEdgePath(center(from), center(to), Number(data?.lane ?? 0))}
      markerEnd={markerEnd}
      style={style}
      label={label}
      labelStyle={labelStyle}
      labelBgStyle={labelBgStyle}
    />
  );
}
const edgeTypes = { compact: CompactEdge };

type GraphProps = {
  contextGraph: Graph;
  paperKind?: string;
  onToggle: (node: GraphNode) => void;
  busy: boolean;
  onSelectEdge: (edge: GraphEdge) => void;
  graph: Graph;
  selected: string | null;
  onSelect: (node: GraphNode) => void;
  onConnect: (connection: Connection) => void;
  dock?: GraphDockProps;
};

export default function KnowledgeGraph({
  memory,
  paperKind,
  ...props
}: GraphProps & { memory: GraphViewMemory }) {
  const [stylePref, setStylePref] = useState<'auto' | GraphViewStyle>(() => memory.style ?? 'auto');
  useEffect(() => {
    setStylePref(memory.style ?? 'auto');
  }, [memory]);

  const scientific = props.graph.nodes.filter((node) => node.type !== 'source');
  const cardsPresentation: Presentation = scientific.some((node) => node.collapsed)
    ? scientific.every((node) => node.collapsed)
      ? 'compact'
      : 'mixed'
    : 'expanded';

  const autoMode = useMemo(
    () => resolveClusterMode(paperKind, props.graph.nodes),
    [paperKind, props.graph.nodes],
  );
  const smallPathDefault: GraphViewStyle =
    scientific.length > 0 && scientific.length <= 5 ? 'cards' : autoMode;
  const effectiveStyle: GraphViewStyle = stylePref === 'auto' ? smallPathDefault : stylePref;
  const hasScatteredEdges = props.graph.edges.some((e) => edgeOrigin(e) === 'scattered_support');
  const { dock, busy, graph, contextGraph, selected, onSelect, onSelectEdge } = props;

  const chooseStyle = (next: GraphViewStyle) => {
    memory.style = next;
    setStylePref(next);
    if (next === 'cards' && cardsPresentation === 'compact') {
      dock?.onCollapseAll(false);
    }
  };

  return (
    <div className="paper-graph-canvas">
      <div className="paper-graph-stage">
        {effectiveStyle === 'flow' || effectiveStyle === 'hub' ? (
          <ClusterCanvas
            key={effectiveStyle}
            graph={graph}
            contextGraph={contextGraph}
            selected={selected}
            mode={effectiveStyle}
            memory={(memory[effectiveStyle] ??= {})}
            onSelect={onSelect}
            onSelectEdge={onSelectEdge}
          />
        ) : (
          <GraphCanvas
            key={effectiveStyle === 'grid' ? 'grid' : cardsPresentation}
            {...props}
            presentation={effectiveStyle === 'grid' ? 'compact' : cardsPresentation}
            memory={(memory[effectiveStyle === 'grid' ? 'grid' : cardsPresentation] ??= {})}
          />
        )}
        {hasScatteredEdges && (
          <div className="canvas-edge-legend" aria-label="Edge origin legend">
            <span>
              <i className="edge-swatch" />
              Extract
            </span>
            <span>
              <i className="edge-swatch scattered" />
              Gaps support
            </span>
          </div>
        )}
      </div>
      {dock && (
        <div className="canvas-dock" role="toolbar" aria-label="Graph canvas controls">
          <div className="dock-group" role="group" aria-label="Graph scope">
            <button
              type="button"
              className={dock.graphMode === 'overview' ? 'active' : ''}
              onClick={dock.onOverview}
            >
              Overview
            </button>
            <button type="button" className={dock.graphMode === 'all' ? 'active' : ''} onClick={dock.onAll}>
              All
            </button>
            {dock.canTrace && (
              <>
                <button
                  type="button"
                  className={dock.graphMode === 'prerequisites' ? 'active' : ''}
                  onClick={() => dock.onTrace('prerequisites')}
                >
                  Prereqs
                </button>
                <button
                  type="button"
                  className={dock.graphMode === 'consequences' ? 'active' : ''}
                  onClick={() => dock.onTrace('consequences')}
                >
                  Conseq
                </button>
                <button
                  type="button"
                  className={dock.graphMode === 'neighborhood' ? 'active' : ''}
                  onClick={() => dock.onTrace('neighborhood')}
                >
                  Neighbors
                </button>
              </>
            )}
          </div>
          <span className="dock-divider" aria-hidden="true" />
          <div className="dock-group" role="group" aria-label="Graph layout style">
            <button
              type="button"
              className={effectiveStyle === 'flow' ? 'active' : ''}
              title={
                autoMode === 'flow'
                  ? 'Flow-biased cluster (recommended for theory papers)'
                  : 'Flow-biased dependency cluster'
              }
              onClick={() => chooseStyle('flow')}
            >
              Flow
            </button>
            <button
              type="button"
              className={effectiveStyle === 'hub' ? 'active' : ''}
              title={
                autoMode === 'hub'
                  ? 'Topic-hub cluster (recommended for experimental/mixed papers)'
                  : 'Topic-hub cluster'
              }
              onClick={() => chooseStyle('hub')}
            >
              Hub
            </button>
            <button
              type="button"
              className={effectiveStyle === 'grid' ? 'active' : ''}
              title="Strict dependency column grid"
              onClick={() => chooseStyle('grid')}
            >
              Grid
            </button>
            <button
              type="button"
              className={effectiveStyle === 'cards' ? 'active' : ''}
              disabled={busy}
              title="Detailed node cards"
              onClick={() => chooseStyle('cards')}
            >
              Cards
            </button>
            {effectiveStyle === 'cards' && cardsPresentation === 'mixed' && (
              <span className="dock-mixed-badge" title="Some cards collapsed individually">
                Mixed
              </span>
            )}
          </div>
          <span className="dock-divider" aria-hidden="true" />
          <div className="dock-group" role="group" aria-label="Graph edits">
            <button type="button" disabled={busy} onClick={dock.onAddNode}>
              <Plus size={13} />
              Node
            </button>
            <button type="button" disabled={busy || !dock.canAddLink} onClick={dock.onAddLink}>
              <Link2 size={13} />
              Link
            </button>
            <button type="button" onClick={dock.onDeleted}>
              <Trash2 size={13} />
              Deleted
            </button>
          </div>
          {dock.graphMode === 'all' && dock.viewCount > 250 && (
            <>
              <span className="dock-divider" aria-hidden="true" />
              <button type="button" className="dock-extra-btn" onClick={dock.onToggleShowAll}>
                {dock.showAll ? 'First 250' : `Show all ${dock.viewCount}`}
              </button>
            </>
          )}
        </div>
      )}
    </div>
  );
}

function GraphCanvas({
  graph,
  contextGraph,
  selected,
  onSelect,
  onConnect,
  onSelectEdge,
  onToggle,
  busy,
  memory,
  presentation,
}: Omit<GraphProps, 'dock' | 'paperKind'> & { memory: CanvasMemory; presentation: Presentation }) {
  const [instance, setInstance] = useState<Pick<ReactFlowInstance, 'fitView' | 'setViewport'> | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const currentSelection = useRef(selected);
  currentSelection.current = selected;

  const hoverNeighborhood = useMemo(() => {
    if (!hoveredId) return null;
    const nodes = new Set<string>([hoveredId]);
    const edges = new Set<string>();
    for (const edge of graph.edges) {
      if (edge.source === hoveredId || edge.target === hoveredId) {
        edges.add(edge.id);
        nodes.add(edge.source);
        nodes.add(edge.target);
      }
    }
    return { nodes, edges };
  }, [hoveredId, graph.edges]);

  const baseNodes = useMemo(() => {
    const scientific = graph.edges.filter((e) => e.type !== 'reported_in');
    const prerequisites = new Map<string, Set<string>>();
    for (const edge of scientific) {
      const relation = dependency(edge);
      if (!relation) continue;
      const { result, input } = relation;
      if (!prerequisites.has(result)) prerequisites.set(result, new Set());
      prerequisites.get(result)!.add(input);
    }
    const levels = new Map<string, number>();
    const level = (id: string, path = new Set<string>()): number => {
      if (levels.has(id)) return levels.get(id)!;
      if (path.has(id)) return 0;
      const next = new Set([...path, id]);
      const value = Math.min(
        8,
        Math.max(0, ...Array.from(prerequisites.get(id) ?? []).map((parent) => 1 + level(parent, next))),
      );
      levels.set(id, value);
      return value;
    };
    const positions = presentation === 'compact' ? compactPositions(graph.nodes, scientific, level) : null;
    const rows = new Map<number, number>();
    let index = 0;
    return graph.nodes.map((n) => {
      const column = n.type === 'source' ? -1 : scientific.length ? level(n.id) : index % 2;
      if (n.type !== 'source') index++;
      const compact = presentation === 'compact' || (n.type !== 'source' && !!n.collapsed);
      const y = rows.get(column) ?? 0;
      rows.set(column, y + (compact ? COMPACT_ROW : 310));
      const label = nodeName(n, contextGraph);
      const dimmed = hoverNeighborhood && !hoverNeighborhood.nodes.has(n.id);
      return {
        id: n.id,
        type: 'knowledge',
        ariaLabel: label,
        data: { item: n, label, toggle: onToggle, busy, compact },
        style: dimmed ? { opacity: 0.35 } : undefined,
        selected: n.id === selected,
        position: memory.positions?.[n.id] ?? positions?.get(n.id) ?? { x: column * 350, y },
      };
    });
  }, [
    graph.nodes,
    graph.edges,
    contextGraph,
    onToggle,
    busy,
    memory,
    presentation,
    hoverNeighborhood,
    selected,
  ]);
  const baseEdges = useMemo(
    () =>
      graph.edges.map((e, index) => {
        const relation = dependency(e);
        const compact = presentation === 'compact';
        const origin = edgeOrigin(e);
        const scattered = origin === 'scattered_support';
        const color = scattered
          ? compact
            ? '#b7791f'
            : '#c48a2c'
          : compact
            ? e.type === 'contradicts'
              ? '#98604d'
              : '#547469'
            : '#9aafa8';
        const hoverActive = hoverNeighborhood?.edges.has(e.id);
        const hoverDim = hoverNeighborhood && !hoverActive;
        const incident = hoverActive || selected === e.source || selected === e.target;
        const baseOpacity = e.type === 'reported_in' ? 0.4 : compact && selected && !incident ? 0.55 : 1;
        return {
          ...e,
          source: relation?.input ?? e.source,
          target: relation?.result ?? e.target,
          sourceHandle: 'forward-out',
          targetHandle: 'forward-in',
          label: flowLabel(e),
          ariaLabel: flowLabel(e),
          type: compact ? 'compact' : 'smoothstep',
          className: compact ? 'compact-graph-edge' : undefined,
          data: { lane: (index % 5) - 2 },
          interactionWidth: compact ? 12 : 20,
          style: {
            stroke:
              e.type === 'contradicts'
                ? compact
                  ? color
                  : '#c16956'
                : hoverActive
                  ? scattered
                    ? '#975a16'
                    : '#355d48'
                  : color,
            strokeWidth: hoverActive ? 2.5 : e.type === 'reported_in' ? 1 : compact && incident ? 2.6 : 1.8,
            opacity: hoverDim ? 0.18 : baseOpacity,
            strokeDasharray: e.candidate ? (scattered ? '2 4' : '4 4') : undefined,
          },
          labelStyle: {
            fontSize: '0.875rem',
            fill: scattered ? '#8c5a12' : compact ? '#536d63' : '#6f817c',
            opacity: hoverDim ? 0.2 : 1,
          },
          labelBgStyle: { fill: '#f8f9f6', fillOpacity: 0.95 },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            color: hoverActive ? (scattered ? '#975a16' : '#355d48') : color,
            width: compact ? 10 : 13,
            height: compact ? 10 : 13,
          },
        };
      }),
    [graph.edges, presentation, selected, hoverNeighborhood],
  );
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(baseNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(baseEdges);
  useEffect(() => setNodes(baseNodes), [baseNodes, setNodes]);
  useEffect(() => setEdges(baseEdges), [baseEdges, setEdges]);
  useEffect(
    () => setNodes((ns) => ns.map((n) => ({ ...n, selected: n.id === selected }))),
    [selected, setNodes],
  );
  function frameCompact(flow: Pick<ReactFlowInstance, 'setViewport'>) {
    if (!container.current || !baseNodes.length) return;
    const boxes = baseNodes.map((node) => node.position);
    const left = Math.min(...boxes.map((p) => p.x)) - 55;
    const right = Math.max(...boxes.map((p) => p.x)) + 83;
    const top = Math.min(...boxes.map((p) => p.y));
    const bottom = Math.max(...boxes.map((p) => p.y)) + 72;
    const width = container.current.clientWidth,
      height = container.current.clientHeight;
    const zoom = Math.max(0.86, Math.min(1, (width - 48) / (right - left), (height - 110) / (bottom - top)));
    void flow.setViewport({
      x: Math.max(24, (width - (right - left) * zoom) / 2) - left * zoom,
      y: Math.max(49, (height - (bottom - top) * zoom) / 2) - top * zoom,
      zoom,
    });
  }
  const frameRef = useRef(frameCompact);
  frameRef.current = frameCompact;
  useEffect(() => {
    const element = container.current;
    if (!element || !instance) return;
    let width = element.clientWidth,
      height = element.clientHeight;
    let raf = 0;
    const observer = new ResizeObserver(() => {
      if (width === element.clientWidth && height === element.clientHeight) return;
      width = element.clientWidth;
      height = element.clientHeight;
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const id = currentSelection.current;
        if (presentation === 'compact' && !id) frameRef.current(instance);
        else
          void instance.fitView({ ...(id ? { nodes: [{ id }] } : {}), minZoom: id ? 0.8 : 0.6, maxZoom: 1 });
      });
    });
    observer.observe(element);
    return () => {
      cancelAnimationFrame(raf);
      observer.disconnect();
    };
  }, [instance, presentation]);
  return (
    <div className="reactflow-wrap" ref={container}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        onNodesChange={onNodesChange}
        onEdgesChange={onEdgesChange}
        onNodeClick={(_, n) => onSelect(n.data.item as GraphNode)}
        onNodeMouseEnter={(_, n) => setHoveredId(n.id)}
        onNodeMouseLeave={() => setHoveredId(null)}
        onEdgeClick={(_, e) => {
          const edge = graph.edges.find((edge) => edge.id === e.id);
          if (edge) onSelectEdge(edge);
        }}
        onConnect={onConnect}
        onInit={(flow) => {
          setInstance(flow);
          if (memory.viewport) void flow.setViewport(memory.viewport);
          else if (selected)
            requestAnimationFrame(
              () => void flow.fitView({ nodes: [{ id: selected }], minZoom: 0.8, maxZoom: 1 }),
            );
          else if (presentation === 'compact') frameCompact(flow);
        }}
        onMoveEnd={(_, viewport) => {
          memory.viewport = viewport;
        }}
        onNodeDragStop={(_, node) => {
          memory.positions = { ...memory.positions, [node.id]: node.position };
        }}
        deleteKeyCode={null}
        defaultViewport={memory.viewport}
        fitView={!memory.viewport && presentation !== 'compact'}
        fitViewOptions={{ padding: 0.18, minZoom: presentation === 'compact' ? 0.25 : 0.6, maxZoom: 1 }}
        minZoom={0.25}
        maxZoom={1.6}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#d4dcd5" />
        <Controls showInteractive={false} />
        <MiniMap
          pannable
          zoomable
          nodeBorderRadius={presentation === 'compact' ? MARKER_DIAMETER / 2 : 5}
          nodeColor={(n) => (n.id === selected ? '#467566' : '#cfdbd5')}
          maskColor="rgba(247,249,246,.7)"
        />
      </ReactFlow>
    </div>
  );
}
