import { useEffect, useMemo, useRef, useState, type DragEvent } from 'react';
import {
  Background,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useNodesState,
  useEdgesState,
  useReactFlow,
  type NodeProps,
  type Connection,
} from '@xyflow/react';
import {
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronRight,
  FileText,
  GripVertical,
  Lightbulb,
  Link2,
  Pencil,
  Plus,
  X,
} from 'lucide-react';
import { api } from './api';
import Modal from './Modal';
import { MathPreview, MathText } from './MathText';
import type { Overview, OverviewNode, OverviewEdge, Paper, Project } from './types';

function Card({ data, selected }: NodeProps) {
  const node = data.item as OverviewNode;
  const open = data.open as (id: string) => void;
  return (
    <div className={`overview-card ${node.kind} ${selected ? 'is-selected' : ''}`}>
      <Handle type="target" position={Position.Left} />
      <div className="overview-card-type">
        {node.kind === 'paper' ? <FileText size={14} /> : <Lightbulb size={14} />}
        <span>{node.kind === 'paper' ? 'PAPER' : 'RESEARCH IDEA'}</span>
        <GripVertical size={14} />
      </div>
      <div className="overview-card-title">
        <MathText text={node.title} />
      </div>
      {node.notes && <p className="overview-card-note">{node.notes}</p>}
      <footer>
        {node.document_id ? (
          <button
            className="text-button nodrag nopan"
            onClick={(e) => {
              e.stopPropagation();
              open(node.document_id!);
            }}
          >
            Open paper graph <ArrowUpRight size={13} />
          </button>
        ) : (
          <span>Connect to papers to trace the idea</span>
        )}
      </footer>
      <Handle type="source" position={Position.Right} />
    </div>
  );
}
const nodeTypes = { overview: Card };
const emptyDraft = { title: '', notes: '', document_id: '' };

function ProjectMap({
  project,
  papers,
  onOpenPaper,
  onMembershipChanged,
  onEditProject,
}: {
  project: Project;
  papers: Paper[];
  onOpenPaper: (paper: Paper) => void;
  onMembershipChanged: (id: string, selected: boolean) => Promise<void>;
  onEditProject: () => void;
}) {
  const [map, setMap] = useState<Overview | null>(null);
  const [nodes, setNodes, onNodesChange] = useNodesState<{
    id: string;
    type: string;
    data: { item: OverviewNode; open: (id: string) => void };
    position: { x: number; y: number };
    selected: boolean;
  }>([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState<{
    id: string;
    source: string;
    target: string;
    label: string;
    markerEnd: { type: MarkerType; color: string };
    style: { stroke: string };
    data: { item: OverviewEdge };
  }>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [modal, setModal] = useState<'idea' | 'node' | 'edge' | null>(null);
  const [draft, setDraft] = useState(emptyDraft);
  const [edgeDraft, setEdgeDraft] = useState({ source: '', target: '', label: 'related to', notes: '' });
  const [editEdge, setEditEdge] = useState<OverviewEdge | null>(null);
  const [library, setLibrary] = useState(false);
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(0);
  const [showArchived, setShowArchived] = useState(false);
  const saves = useRef(new Map<string, Promise<void>>());
  const { screenToFlowPosition } = useReactFlow();
  const active = map?.nodes.find((n) => n.id === selectedId);

  function openPaper(id: string) {
    const paper = papers.find((p) => p.id === id);
    if (paper) onOpenPaper(paper);
  }
  async function reload() {
    const result = await api<Overview>(`/projects/${project.id}/overview`);
    setMap(result);
    return result;
  }
  useEffect(() => {
    let live = true;
    setMap(null);
    setSelectedId(null);
    setError('');
    api<Overview>(`/projects/${project.id}/overview`)
      .then((r) => {
        if (live) setMap(r);
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [project.id]);
  useEffect(() => {
    if (!map) return;
    setNodes(
      map.nodes.map((n) => ({
        id: n.id,
        type: 'overview',
        data: { item: n, open: openPaper },
        position: { x: n.x, y: n.y },
        selected: n.id === selectedId,
      })),
    );
  }, [map, selectedId, papers]);
  useEffect(() => {
    if (!map) return;
    setEdges(
      map.edges
        .filter((e) => !e.archived)
        .map((e) => ({
          id: e.id,
          source: e.source,
          target: e.target,
          label: e.label,
          markerEnd: { type: MarkerType.ArrowClosed, color: '#9bad93' },
          style: { stroke: '#91a984' },
          data: { item: e },
        })),
    );
  }, [map]);

  async function mutate(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save project map');
    } finally {
      setBusy(false);
    }
  }
  function connect(c: Connection) {
    if (!c.source || !c.target || c.source === c.target) return;
    setEditEdge(null);
    setEdgeDraft({ source: c.source, target: c.target, label: 'related to', notes: '' });
    setModal('edge');
  }
  function savePosition(id: string, x: number, y: number) {
    setSaving((n) => n + 1);
    setMap((m) => (m ? { ...m, nodes: m.nodes.map((n) => (n.id === id ? { ...n, x, y } : n)) } : m));
    const previous = saves.current.get(id) ?? Promise.resolve();
    const next = previous
      .catch(() => {})
      .then(async () => {
        try {
          await api(`/overview/nodes/${id}/position`, { method: 'PUT', body: JSON.stringify({ x, y }) });
        } catch (e) {
          setError(e instanceof Error ? e.message : 'Position was not saved');
        } finally {
          setSaving((n) => n - 1);
        }
      });
    saves.current.set(id, next);
  }
  async function addPaper(id: string, position?: { x: number; y: number }) {
    await onMembershipChanged(id, true);
    const updated = await reload();
    const n = updated.nodes.find((n) => n.kind === 'paper' && n.document_id === id);
    if (n && position) {
      await api(`/overview/nodes/${n.id}/position`, { method: 'PUT', body: JSON.stringify(position) });
      await reload();
    }
  }
  function drop(e: DragEvent) {
    e.preventDefault();
    const id = e.dataTransfer.getData('application/x-axiom-paper');
    if (!papers.some((p) => p.id === id)) return;
    const position = screenToFlowPosition({ x: e.clientX, y: e.clientY });
    void mutate(() => addPaper(id, position));
  }
  const connectedPapers = useMemo(() => {
    if (!active || !map) return [];
    const ids = new Set([
      active.id,
      ...map.edges
        .filter((e) => !e.archived && (e.source === active.id || e.target === active.id))
        .flatMap((e) => [e.source, e.target]),
    ]);
    const documentIds = new Set(
      map.nodes.filter((n) => ids.has(n.id) && n.document_id).map((n) => n.document_id),
    );
    return papers.filter((p) => documentIds.has(p.id));
  }, [active, map, papers]);

  return (
    <div className="project-overview">
      <div className="project-map-heading">
        <div>
          <span className="eyebrow">PROJECT OVERVIEW</span>
          <h2>{project.name}</h2>
          <p>{project.description || 'Connect papers and ideas, then follow them into the evidence.'}</p>
        </div>
        <div>
          <button className="button" onClick={() => setLibrary((v) => !v)}>
            <BookOpen size={14} />
            Add papers
          </button>
          <button
            className="button"
            onClick={() => {
              setDraft(emptyDraft);
              setModal('idea');
            }}
          >
            <Plus size={14} />
            Add idea
          </button>
          <button className="button" onClick={onEditProject}>
            <Pencil size={14} />
            Rename project
          </button>
        </div>
      </div>
      {error && (
        <div role="alert" className="alert error">
          {error}
          <button className="icon-button" aria-label="Dismiss map error" onClick={() => setError('')}>
            <X size={14} />
          </button>
        </div>
      )}
      <div className="project-map-tools">
        <span>
          <span className="local-dot" /> {map?.nodes.filter((n) => n.kind === 'paper').length ?? 0} papers ·{' '}
          {map?.nodes.filter((n) => n.kind === 'idea').length ?? 0} ideas
        </span>
        <div>
          <button
            className="text-button"
            disabled={(map?.nodes.length ?? 0) < 2}
            onClick={() => {
              setEditEdge(null);
              setEdgeDraft({
                source: map?.nodes[0]?.id ?? '',
                target: map?.nodes[1]?.id ?? '',
                label: 'related to',
                notes: '',
              });
              setModal('edge');
            }}
          >
            <Link2 size={13} />
            Add connection
          </button>
          <span>
            {saving ? (
              'Saving positions…'
            ) : (
              <>
                <Check size={12} />
                Positions saved
              </>
            )}
          </span>
        </div>
      </div>
      <div className="project-map-body">
        <div
          className="project-map-canvas"
          onDragOver={(e) => {
            e.preventDefault();
            e.dataTransfer.dropEffect = 'copy';
          }}
          onDrop={drop}
        >
          {map && map.nodes.length > 0 ? (
            <ReactFlow
              nodes={nodes}
              edges={edges}
              nodeTypes={nodeTypes}
              onNodesChange={onNodesChange}
              onEdgesChange={onEdgesChange}
              onNodeClick={(_, n) => setSelectedId(n.id)}
              onNodeDoubleClick={(_, n) => {
                if (n.data.item.document_id) openPaper(n.data.item.document_id);
              }}
              onConnect={connect}
              onNodeDragStop={(_, n) => savePosition(n.id, n.position.x, n.position.y)}
              onEdgeClick={(_, e) => {
                setEditEdge(e.data!.item);
                setEdgeDraft(e.data!.item);
                setModal('edge');
              }}
              deleteKeyCode={null}
              fitView
              fitViewOptions={{ padding: 0.22, maxZoom: 1 }}
              minZoom={0.2}
              maxZoom={1.5}
              proOptions={{ hideAttribution: true }}
            >
              <Background gap={22} size={1} color="#d5decd" />
              <Controls showInteractive={false} />
              <MiniMap nodeColor="#bdd0ad" pannable zoomable />
            </ReactFlow>
          ) : (
            <div className="project-map-empty">
              <Link2 size={35} />
              <h3>Give your research a bigger picture.</h3>
              <p>
                Add papers from your library or drop them onto this canvas.
                <br />
                Create an idea, draw a connection, and follow it back to the source.
              </p>
              <button className="button primary" onClick={() => setLibrary(true)}>
                <Plus size={14} />
                Add your first papers
              </button>
            </div>
          )}
          <div className="map-help">
            Drag cards to arrange · Drag between handles to connect · Double-click a linked card to open its
            paper graph
          </div>
        </div>
        {library ? (
          <aside className="map-side-panel">
            <div className="map-side-heading">
              <h3>Paper library</h3>
              <button
                className="icon-button"
                onClick={() => setLibrary(false)}
                aria-label="Close map library"
              >
                <X size={16} />
              </button>
            </div>
            <p className="subtle">
              Drag a paper to the canvas or add it below. A shared paper keeps one PDF and one knowledge
              graph.
            </p>
            <input
              aria-label="Find papers for project"
              placeholder="Find a paper…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            {papers
              .filter((p) => p.title.toLowerCase().includes(query.toLowerCase()))
              .map((p) => (
                <div
                  key={p.id}
                  className="map-library-paper"
                  draggable
                  onDragStart={(e) => {
                    e.dataTransfer.setData('application/x-axiom-paper', p.id);
                    e.dataTransfer.effectAllowed = 'copy';
                  }}
                >
                  <FileText size={16} />
                  <div>
                    <strong>{p.title}</strong>
                    <small>{p.pages} pages</small>
                  </div>
                  <button
                    className="icon-button"
                    disabled={busy || project.document_ids.includes(p.id)}
                    aria-label={`Add ${p.title} to project`}
                    onClick={() => void mutate(() => addPaper(p.id))}
                  >
                    {project.document_ids.includes(p.id) ? <Check size={15} /> : <Plus size={15} />}
                  </button>
                </div>
              ))}
            {!papers.length && <p className="subtle">Import a PDF using the sidebar first.</p>}
          </aside>
        ) : active ? (
          <aside className="map-side-panel">
            <div className="map-side-heading">
              <span className={`badge ${active.kind === 'paper' ? 'source' : 'hypothesis'}`}>
                {active.kind}
              </span>
              <button
                className="icon-button"
                onClick={() => setSelectedId(null)}
                aria-label="Close overview card"
              >
                <X size={16} />
              </button>
            </div>
            <h3 className="overview-detail-title">
              <MathText text={active.title} />
            </h3>
            <p className="subtle">
              {active.notes || 'Add your notes to record why this belongs in the project.'}
            </p>
            <button
              className="button"
              onClick={() => {
                setDraft({ title: active.title, notes: active.notes, document_id: active.document_id ?? '' });
                setModal('node');
              }}
            >
              Edit card & notes
            </button>
            <div className="map-linked-papers">
              <span className="eyebrow">LINKED PAPER GRAPHS</span>
              {connectedPapers.length ? (
                connectedPapers.map((p) => (
                  <button key={p.id} onClick={() => onOpenPaper(p)}>
                    <FileText size={14} />
                    <span>{p.title}</span>
                    <ChevronRight size={14} />
                  </button>
                ))
              ) : (
                <p className="subtle">Link this idea to a paper or connect it to a paper card.</p>
              )}
            </div>
            <p className="scientific-note">
              Overview connections record your research interpretation; they do not validate a claim.
            </p>
          </aside>
        ) : null}
      </div>
      {map && map.edges.some((e) => e.archived > 0) && (
        <div className="archived-connections">
          <button className="text-button" onClick={() => setShowArchived((v) => !v)}>
            {showArchived ? 'Hide' : 'Show'} archived connections
          </button>
          {showArchived &&
            map.edges
              .filter((e) => e.archived)
              .map((e) => (
                <div key={e.id}>
                  <span>
                    {map.nodes.find((n) => n.id === e.source)?.title.slice(0, 35)} → {e.label} →{' '}
                    {map.nodes.find((n) => n.id === e.target)?.title.slice(0, 35)}
                  </span>
                  <button
                    className="text-button"
                    disabled={busy}
                    onClick={() =>
                      void mutate(async () => {
                        await api(`/overview/connections/${e.id}`, {
                          method: 'PATCH',
                          body: JSON.stringify({
                            expected_version: e.version,
                            label: e.label,
                            notes: e.notes,
                            archived: false,
                          }),
                        });
                        await reload();
                      })
                    }
                  >
                    Restore
                  </button>
                </div>
              ))}
        </div>
      )}
      {(modal === 'idea' || modal === 'node') && (
        <Modal
          title={modal === 'idea' ? 'Add a research idea' : 'Edit overview card'}
          onClose={() => setModal(null)}
        >
          <p className="modal-description">
            This project card is a research note. Scientific claims and their review status remain in each
            paper’s knowledge graph.
          </p>
          <label className="field-label">
            Title
            <textarea
              rows={3}
              value={draft.title}
              onChange={(e) => setDraft((d) => ({ ...d, title: e.target.value }))}
            />
          </label>
          <MathPreview text={draft.title} />
          <label className="field-label">
            Research notes
            <textarea
              rows={4}
              value={draft.notes}
              onChange={(e) => setDraft((d) => ({ ...d, notes: e.target.value }))}
            />
          </label>
          {(modal === 'idea' || active?.kind === 'idea') && (
            <label className="field-label">
              Link to a paper graph (optional)
              <select
                value={draft.document_id}
                onChange={(e) => setDraft((d) => ({ ...d, document_id: e.target.value }))}
              >
                <option value="">Connect to papers on the map instead</option>
                {papers
                  .filter((p) => project.document_ids.includes(p.id) || p.id === draft.document_id)
                  .map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.title}
                    </option>
                  ))}
              </select>
            </label>
          )}
          <div className="modal-footer">
            <button className="button" onClick={() => setModal(null)}>
              Cancel
            </button>
            <button
              className="button primary"
              disabled={busy || !draft.title.trim()}
              onClick={() =>
                void mutate(async () => {
                  if (modal === 'idea') {
                    const n = await api<OverviewNode>(`/projects/${project.id}/ideas`, {
                      method: 'POST',
                      body: JSON.stringify({ ...draft, document_id: draft.document_id || null }),
                    });
                    setSelectedId(n.id);
                  } else if (active)
                    await api(`/overview/nodes/${active.id}`, {
                      method: 'PATCH',
                      body: JSON.stringify({
                        ...draft,
                        document_id: draft.document_id || null,
                        expected_version: active.version,
                      }),
                    });
                  await reload();
                  setModal(null);
                })
              }
            >
              {modal === 'idea' ? 'Add idea' : 'Save card'}
            </button>
          </div>
        </Modal>
      )}
      {modal === 'edge' && (
        <Modal
          title={editEdge ? 'Edit research connection' : 'Connect papers and ideas'}
          onClose={() => setModal(null)}
        >
          <p className="modal-description">
            Choose a direction and describe the connection. The label is your interpretation, independent of
            scientific validation.
          </p>
          {(['source', 'target'] as const).map((key) => (
            <label className="field-label" key={key}>
              {key === 'source' ? 'From' : 'To'}
              <select
                disabled={!!editEdge}
                value={edgeDraft[key]}
                onChange={(e) => setEdgeDraft((d) => ({ ...d, [key]: e.target.value }))}
              >
                <option value="">Choose a card</option>
                {map?.nodes.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.title}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <label className="field-label">
            Connection label
            <input
              value={edgeDraft.label}
              maxLength={80}
              onChange={(e) => setEdgeDraft((d) => ({ ...d, label: e.target.value }))}
              placeholder="e.g. inspires, uses a shared method"
            />
          </label>
          <label className="field-label">
            Why are these connected?
            <textarea
              rows={4}
              value={edgeDraft.notes}
              onChange={(e) => setEdgeDraft((d) => ({ ...d, notes: e.target.value }))}
            />
          </label>
          <div className="modal-footer">
            {editEdge && (
              <button
                className="button"
                disabled={busy}
                onClick={() =>
                  void mutate(async () => {
                    await api(`/overview/connections/${editEdge.id}`, {
                      method: 'PATCH',
                      body: JSON.stringify({
                        expected_version: editEdge.version,
                        label: edgeDraft.label,
                        notes: edgeDraft.notes,
                        archived: true,
                      }),
                    });
                    await reload();
                    setModal(null);
                  })
                }
              >
                Archive connection
              </button>
            )}
            <button
              className="button primary"
              disabled={
                busy ||
                !edgeDraft.label.trim() ||
                !edgeDraft.source ||
                !edgeDraft.target ||
                edgeDraft.source === edgeDraft.target
              }
              onClick={() =>
                void mutate(async () => {
                  if (editEdge)
                    await api(`/overview/connections/${editEdge.id}`, {
                      method: 'PATCH',
                      body: JSON.stringify({
                        expected_version: editEdge.version,
                        label: edgeDraft.label,
                        notes: edgeDraft.notes,
                        archived: false,
                      }),
                    });
                  else
                    await api(`/projects/${project.id}/connections`, {
                      method: 'POST',
                      body: JSON.stringify(edgeDraft),
                    });
                  await reload();
                  setModal(null);
                })
              }
            >
              Save connection
            </button>
          </div>
        </Modal>
      )}
    </div>
  );
}

export default function ProjectOverview(props: Parameters<typeof ProjectMap>[0]) {
  return (
    <ReactFlowProvider>
      <ProjectMap {...props} />
    </ReactFlowProvider>
  );
}
