import { mathExcerpt } from './mathSegments';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  Beaker,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  CircleDot,
  CircleHelp,
  Clock3,
  CloudUpload,
  Columns2,
  FileText,
  FolderOpen,
  GitBranch,
  Layers3,
  Link2,
  ListTree,
  LoaderCircle,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import type { Connection } from '@xyflow/react';
import { api } from './api';
import KnowledgeGraph, { type GraphViewMemory } from './KnowledgeGraph';
import PaperOutline from './PaperOutline';
import {
  graphForRun,
  overviewIds,
  traceIds,
  updateTrail,
  type BreadcrumbItem,
  type GraphMode,
} from './graphNavigation';
import { nodeName } from './graphPresentation';
import Inspector from './Inspector';
import SourceMath from './SourceMath';
import { SemanticEvidence, SemanticSetup } from './SemanticRetrieval';
import SourceReader from './SourceReader';
import { MathPreview, MathText } from './MathText';
import Modal from './Modal';
import ProjectOverview from './ProjectOverview';
import ZoteroImporter from './ZoteroImporter';
import OfflineAnalysis from './OfflineAnalysis';
import Backups from './Backups';
import LinkEditor from './LinkEditor';
import DeletedGraphItems from './DeletedGraphItems';
import QuickJumpPalette, { type PaletteCommand } from './QuickJumpPalette';
import { CitationContext, CitationViewer, CitedText } from './Citations';
import {
  humanize,
  kinds,
  type Citation,
  type Graph,
  type GraphEdge,
  type GraphNode,
  type Knowledge,
  type NodePresentation,
  type Paper,
  type Passage,
  type Project,
  type Run,
} from './types';

type View = 'graph' | 'reader' | 'review' | 'library' | 'overview' | 'analysis';
type Health = { model_configured: boolean; model: string; endpoint: string };
type NavigationPoint = {
  selectedId: string | null;
  view: View;
  graphMode: GraphMode;
  traceRoot: string | null;
  sourceAnchor: string | null;
  readerPage: number;
  query: string;
  kind: string;
  status: string;
  showAll: boolean;
  showProvenance: boolean;
  splitPdf: boolean;
  trail: BreadcrumbItem[];
};

const emptyKnowledge: Knowledge = {
  type: 'claim',
  statement: '',
  original_statement: '',
  domain: 'physics',
  concepts: [],
  assumptions: [],
  conditions: 'unknown',
  parameters: 'unknown',
  units: 'unknown',
  uncertainty: 'unknown',
  latex: null,
  interpretation: 'human_interpretation',
  anchors: [],
  evaluations: {
    extraction_fidelity: 'unknown',
    evidence_quality: 'unknown',
    scientific_validity: 'unknown',
  },
  notes: '',
};

const ROOT_TRAIL: BreadcrumbItem[] = [{ id: null, label: 'Paper overview' }];
const RESULT_TYPES = new Set(['theorem', 'lemma', 'proposition', 'corollary']);

export default function App() {
  const [papers, setPapers] = useState<Paper[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState<string | null>(() => {
    try {
      return localStorage.getItem('axiom.project');
    } catch {
      return null;
    }
  });
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem('axiom.sidebar') === 'collapsed';
    } catch {
      return false;
    }
  });
  const [outlineOpen, setOutlineOpen] = useState(true);
  const [splitPdf, setSplitPdf] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [trail, setTrail] = useState<BreadcrumbItem[]>(ROOT_TRAIL);

  const [editingProject, setEditingProject] = useState<Project | null>(null);
  const [projectDraft, setProjectDraft] = useState({ name: '', description: '' });
  const [membershipPaperId, setMembershipPaperId] = useState<string | null>(null);
  const [citations, setCitations] = useState<Citation[]>([]);
  const [citationSelection, setCitationSelection] = useState<string[] | null | undefined>(undefined);
  const [paperId, setPaperId] = useState<string | null>(null);
  const [graph, setGraph] = useState<Graph>({ nodes: [], edges: [] });
  const [passages, setPassages] = useState<Passage[]>([]);
  const [runHistory, setRunHistory] = useState<{ paperId: string; runs: Run[] } | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [view, setView] = useState<View>('graph');
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [sourceAnchor, setSourceAnchor] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [kind, setKind] = useState('all');
  const [status, setStatus] = useState('all');
  const [graphMode, setGraphMode] = useState<GraphMode>('overview');
  const [traceRoot, setTraceRoot] = useState<string | null>(null);
  const [readerPage, setReaderPage] = useState(1);
  const [navigation, setNavigation] = useState<NavigationPoint[]>([]);
  const graphViews = useRef(new Map<string, GraphViewMemory>());
  const [showAll, setShowAll] = useState(false);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [modal, setModal] = useState<
    | 'extract'
    | 'help'
    | 'edge'
    | 'node'
    | 'runs'
    | 'project'
    | 'membership'
    | 'zotero'
    | 'backups'
    | 'deleted'
    | 'delete-node'
    | null
  >(null);
  const [paperKind, setPaperKind] = useState<'auto' | 'proof' | 'derivation' | 'experimental' | 'mixed'>(
    'auto',
  );
  const [showProvenance, setShowProvenance] = useState(false);
  const [mode, setMode] = useState<'offline' | 'model'>('offline');
  const [reviewLimit, setReviewLimit] = useState(40);
  const [edgeReviewLimit, setEdgeReviewLimit] = useState(40);
  const [consent, setConsent] = useState(false);
  const [useTex, setUseTex] = useState(true);
  const [useSemantic, setUseSemantic] = useState(false);
  const [edgeDraft, setEdgeDraft] = useState({ source: '', target: '' });
  const [editedEdge, setEditedEdge] = useState<GraphEdge | null>(null);
  const [newName, setNewName] = useState('');
  const [newSummary, setNewSummary] = useState('');
  const [newNode, setNewNode] = useState({ ...emptyKnowledge });
  const uploadRef = useRef<HTMLInputElement>(null);

  const paper = papers.find((p) => p.id === paperId) ?? null;
  const runs = runHistory?.paperId === paperId ? runHistory.runs : [];
  const activeRun = paperId ? runs.find((run) => run.status === 'complete') : undefined;
  const activeRunId = paperId ? activeRun?.id : null;
  const currentProject = projects.find((p) => p.id === projectId) ?? null;
  const scopePapers = papers.filter((p) => !projectId || p.project_ids.includes(projectId));
  const scopedNodes = graph.nodes.filter(
    (n) => !projectId || (n.document_id && scopePapers.some((p) => p.id === n.document_id)),
  );
  const pending = scopedNodes.filter((n) => n.candidate);
  const totalPending = scopePapers.reduce((sum, p) => sum + p.candidates, 0);
  const accepted = scopedNodes.filter((n) => !n.candidate && n.type !== 'source');
  const dataEpoch = useRef(0);
  const paperIdRef = useRef(paperId);
  paperIdRef.current = paperId;

  const inPaperWorkspace = Boolean(
    paper && (view === 'graph' || view === 'reader' || view === 'review' || view === 'analysis'),
  );

  const toggleSidebar = useCallback(() => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('axiom.sidebar', next ? 'collapsed' : 'expanded');
      } catch {
        // Ignore storage restrictions.
      }
      return next;
    });
  }, []);

  const reload = useCallback(async (targetPaperId?: string | null) => {
    const scopeId = targetPaperId !== undefined ? targetPaperId : paperIdRef.current;
    const graphPath = scopeId ? `/graph?document_id=${encodeURIComponent(scopeId)}` : '/graph';
    const [ps, g, h, prs] = await Promise.all([
      api<Paper[]>('/documents'),
      api<Graph>(graphPath),
      api<Health>('/health'),
      api<Project[]>('/projects'),
    ]);
    setPapers(ps);
    setGraph(g);
    setHealth(h);
    setProjects(prs);
    return { ps, g, prs };
  }, []);

  const refreshPaperGraph = useCallback(async (targetPaperId?: string | null) => {
    const scopeId = targetPaperId !== undefined ? targetPaperId : paperIdRef.current;
    const graphPath = scopeId ? `/graph?document_id=${encodeURIComponent(scopeId)}` : '/graph';
    const g = await api<Graph>(graphPath);
    setGraph(g);
    return g;
  }, []);

  useEffect(() => {
    reload()
      .then(({ ps, prs }) => {
        if (projectId && prs.some((p) => p.id === projectId)) {
          setView('overview');
        } else {
          setProjectId(null);
          if (ps.length) setPaperId(ps[0].id);
        }
      })
      .catch((e) => setError(e.message));
  }, [reload]);

  useEffect(() => {
    const epoch = ++dataEpoch.current;
    setPassages([]);
    setRunHistory(null);
    setCitations([]);
    setCitationSelection(undefined);
    setSourceAnchor(null);
    setShowAll(false);
    setGraphMode('overview');
    setTraceRoot(null);
    setReaderPage(1);
    setNavigation([]);
    setTrail(ROOT_TRAIL);
    if (!paperId) {
      api<Graph>('/graph')
        .then((g) => {
          if (epoch === dataEpoch.current) setGraph(g);
        })
        .catch((e) => {
          if (epoch === dataEpoch.current) setError(e.message);
        });
      return;
    }
    api<Graph>(`/graph?document_id=${encodeURIComponent(paperId)}`)
      .then((g) => {
        if (epoch === dataEpoch.current) setGraph(g);
      })
      .catch((e) => {
        if (epoch === dataEpoch.current) setError(e.message);
      });
    api<Run[]>(`/documents/${paperId}/runs`)
      .then((r) => {
        if (epoch === dataEpoch.current) setRunHistory({ paperId, runs: r });
      })
      .catch((e) => {
        if (epoch === dataEpoch.current) setError(e.message);
      });
    Promise.all([
      api<Passage[]>(`/documents/${paperId}/passages`),
      api<Citation[]>(`/documents/${paperId}/citations`),
    ])
      .then(([p, c]) => {
        if (epoch === dataEpoch.current) {
          setPassages(p);
          setCitations(c);
        }
      })
      .catch((e) => {
        if (epoch === dataEpoch.current) setError(e.message);
      });
  }, [paperId]);

  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(''), 6500);
    return () => clearTimeout(t);
  }, [notice]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        setPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  async function perform(label: string, action: () => Promise<void>, propagate = false) {
    if (busy) return;
    setBusy(label);
    setError('');
    try {
      await action();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Something went wrong');
      if (propagate) throw e;
    } finally {
      setBusy('');
    }
  }

  async function refreshRuns(id: string) {
    const epoch = dataEpoch.current;
    const runs = await api<Run[]>(`/documents/${id}/runs`);
    if (epoch === dataEpoch.current) setRunHistory({ paperId: id, runs });
  }

  const paperGraph = useMemo(() => {
    const nodes = graph.nodes.filter(
      (n) =>
        (!paperId || n.document_id === paperId) &&
        (!projectId ||
          (n.document_id && papers.some((p) => p.id === n.document_id && p.project_ids.includes(projectId)))),
    );
    return graphForRun({ nodes, edges: graph.edges }, activeRunId);
  }, [graph, paperId, projectId, papers, activeRunId]);

  const paperNodes = paperGraph.nodes;
  const selected = paperNodes.find((n) => n.id === selectedId) ?? null;

  const filtered = useMemo(
    () =>
      paperNodes.filter((n) => {
        const typeMatch =
          kind === 'all' || (kind === 'theorems_lemmas' ? RESULT_TYPES.has(n.type) : n.type === kind);
        const statusMatch = status === 'all' || (status === 'pending' ? n.candidate : !n.candidate);
        const queryMatch =
          !query ||
          [nodeName(n, paperGraph), n.summary ?? '', n.statement, n.original_statement, n.type, ...n.concepts]
            .join(' ')
            .toLowerCase()
            .includes(query.toLowerCase());
        return typeMatch && statusMatch && queryMatch;
      }),
    [paperGraph, paperNodes, kind, status, query],
  );

  const scientificCount = filtered.filter((n) => n.type !== 'source').length;
  const viewCount = showProvenance || !scientificCount ? filtered.length : scientificCount;

  const visibleGraph = useMemo(() => {
    const scientific = filtered.filter((n) => n.type !== 'source');
    let ns = showProvenance || !scientific.length ? filtered : scientific;
    const scope =
      graphMode === 'overview' && !query && kind === 'all' && status === 'all' && !showProvenance
        ? overviewIds(paperGraph)
        : traceRoot && graphMode === 'prerequisites'
          ? traceIds(paperGraph, traceRoot, 'prerequisites')
          : traceRoot && graphMode === 'consequences'
            ? traceIds(paperGraph, traceRoot, 'consequences')
            : traceRoot && graphMode === 'neighborhood'
              ? new Set([
                  ...traceIds(paperGraph, traceRoot, 'prerequisites'),
                  ...traceIds(paperGraph, traceRoot, 'consequences'),
                ])
              : null;
    if (scope) ns = ns.filter((n) => scope.has(n.id) || (showProvenance && n.type === 'source'));
    const limit = scope ? ns.length : showAll ? ns.length : 100;
    let visible = ns.slice(0, limit);
    if (selected && ns.some((n) => n.id === selected.id) && !visible.some((n) => n.id === selected.id)) {
      visible = [...visible.slice(0, limit - 1), selected];
    }
    const ids = new Set(visible.map((n) => n.id));
    return { nodes: visible, edges: paperGraph.edges.filter((e) => ids.has(e.source) && ids.has(e.target)) };
  }, [filtered, graphMode, traceRoot, paperGraph, query, kind, status, showAll, selected, showProvenance]);

  function rememberNavigation() {
    setNavigation((items) => [
      ...items.slice(-39),
      {
        selectedId,
        view,
        graphMode,
        traceRoot,
        sourceAnchor,
        readerPage,
        query,
        kind,
        status,
        showAll,
        showProvenance,
        splitPdf,
        trail,
      },
    ]);
  }

  function syncReaderToNode(node: GraphNode) {
    const anchor = node.anchors.find((a) => passages.some((p) => p.id === a.passage_id));
    if (anchor) {
      setSourceAnchor(anchor.passage_id);
      const passage = passages.find((p) => p.id === anchor.passage_id);
      if (passage) setReaderPage(passage.page);
    }
  }

  function selectKnowledge(node: GraphNode) {
    if (node.id === selectedId) return;
    rememberNavigation();
    setSelectedId(node.id);
    if (node.type !== 'source') {
      setTrail((prev) => updateTrail(prev, { id: node.id, label: nodeName(node, paperGraph) }));
    }
    if ((view === 'reader' || splitPdf) && !node.anchors.some((a) => a.passage_id === sourceAnchor)) {
      syncReaderToNode(node);
    } else if (view === 'graph' && !visibleGraph.nodes.some((n) => n.id === node.id)) {
      setGraphMode('neighborhood');
      setTraceRoot(node.id);
      setQuery('');
      setKind('all');
      setStatus('all');
    }
  }

  function outlineSelect(node: GraphNode) {
    rememberNavigation();
    setSelectedId(node.id);
    setTrail((prev) => updateTrail(prev, { id: node.id, label: nodeName(node, paperGraph) }));
    setView('graph');
    setGraphMode('neighborhood');
    setTraceRoot(node.id);
    setQuery('');
    setKind('all');
    setStatus('all');
    if (splitPdf) syncReaderToNode(node);
  }

  function graphOverview(nextMode: 'overview' | 'all' = 'overview') {
    rememberNavigation();
    setView('graph');
    setGraphMode(nextMode);
    setTraceRoot(null);
    setQuery('');
    setKind('all');
    setStatus('all');
    setShowAll(false);
    if (nextMode === 'overview') setTrail(ROOT_TRAIL);
  }

  function trace(direction: 'prerequisites' | 'consequences' | 'neighborhood') {
    if (!selected) return;
    rememberNavigation();
    setView('graph');
    setGraphMode(direction);
    setTraceRoot(selected.id);
    setQuery('');
    setKind('all');
    setStatus('all');
  }

  function openSource(id: string) {
    rememberNavigation();
    setSourceAnchor(id);
    const p = passages.find((item) => item.id === id);
    if (p) setReaderPage(p.page);
    const matches = paperNodes.filter(
      (n) => n.type !== 'source' && n.anchors.some((a) => a.passage_id === id),
    );
    const matched = matches.find((n) => n.id === selectedId) ?? matches[0] ?? null;
    setSelectedId(matched?.id ?? null);
    if (matched) {
      setTrail((prev) => updateTrail(prev, { id: matched.id, label: nodeName(matched, paperGraph) }));
    }
    if (view === 'graph') {
      if (typeof window !== 'undefined' && window.innerWidth <= 1280) setOutlineOpen(false);
      setSplitPdf(true);
    } else {
      setView('reader');
    }
  }

  function handleSplitPassage(passage: Passage) {
    rememberNavigation();
    setSourceAnchor(passage.id);
    setReaderPage(passage.page);
    const matches = paperNodes.filter(
      (n) => n.type !== 'source' && n.anchors.some((a) => a.passage_id === passage.id),
    );
    const matched = matches.find((n) => n.id === selectedId) ?? matches[0] ?? null;
    if (matched) {
      setSelectedId(matched.id);
      setTrail((prev) => updateTrail(prev, { id: matched.id, label: nodeName(matched, paperGraph) }));
    }
  }

  function toggleSplitPdf() {
    setSplitPdf((prev) => {
      const next = !prev;
      if (next) {
        if (typeof window !== 'undefined' && window.innerWidth <= 1280) setOutlineOpen(false);
        if (selected) syncReaderToNode(selected);
        if (view !== 'graph') setView('graph');
      }
      return next;
    });
  }

  function back() {
    const point = navigation[navigation.length - 1];
    if (!point) return;
    setNavigation((items) => items.slice(0, -1));
    setSelectedId(graph.nodes.some((n) => n.id === point.selectedId) ? point.selectedId : null);
    setView(point.view);
    setGraphMode(point.graphMode);
    setTraceRoot(point.traceRoot);
    setSourceAnchor(point.sourceAnchor);
    setReaderPage(point.readerPage);
    setQuery(point.query);
    setKind(point.kind);
    setStatus(point.status);
    setShowAll(point.showAll);
    setShowProvenance(point.showProvenance);
    setSplitPdf(point.splitPdf);
    setTrail(point.trail);
  }

  function chooseProject(id: string | null) {
    setProjectId(id);
    setPaperId(null);
    setSelectedId(null);
    setSplitPdf(false);
    setQuery('');
    setView(id ? 'overview' : 'library');
    try {
      if (id) localStorage.setItem('axiom.project', id);
      else localStorage.removeItem('axiom.project');
    } catch {
      // Ignore storage restrictions.
    }
  }

  function choosePaper(p: Paper) {
    if (projectId && !p.project_ids.includes(projectId)) {
      setProjectId(null);
      try {
        localStorage.removeItem('axiom.project');
      } catch {
        // Ignore storage restrictions.
      }
    }
    setPaperId(p.id);
    setSelectedId(null);
    setView('graph');
    setQuery('');
    setKind('all');
    setStatus('all');
    setTrail(ROOT_TRAIL);
  }

  function showPaperGraph() {
    if (!paperId && scopePapers.length) choosePaper(scopePapers[0]);
    else setView(paperId ? 'graph' : 'library');
  }

  function editProject(project: Project | null) {
    setEditingProject(project);
    setProjectDraft({ name: project?.name ?? '', description: project?.description ?? '' });
    setModal('project');
  }

  async function saveProject() {
    if (!projectDraft.name.trim()) return;
    await perform('Saving project', async () => {
      if (editingProject) {
        const { id, name, description, version } = await api<Omit<Project, 'document_ids'>>(
          `/projects/${editingProject.id}`,
          {
            method: 'PATCH',
            body: JSON.stringify({ ...projectDraft, expected_version: editingProject.version }),
          },
        );
        setProjects((current) =>
          current.map((project) =>
            project.id === id ? { ...project, name, description, version } : project,
          ),
        );
      } else {
        const { id } = await api<Omit<Project, 'document_ids'>>('/projects', {
          method: 'POST',
          body: JSON.stringify(projectDraft),
        });
        await reload();
        chooseProject(id);
      }
      setModal(null);
    });
  }

  async function assignPaper(documentId: string, checked: boolean, targetProject = projectId) {
    if (!targetProject) throw new Error('Select a project first');
    await api(`/projects/${targetProject}/papers/${documentId}`, { method: checked ? 'PUT' : 'DELETE' });
    await reload();
    if (!checked && targetProject === projectId && paperId === documentId) {
      setPaperId(null);
      setSelectedId(null);
      setView('overview');
    }
  }

  async function refreshCitations() {
    if (paperId) setCitations(await api<Citation[]>(`/documents/${paperId}/citations`));
  }

  async function importPaper(file: File) {
    await perform('Importing PDF', async () => {
      const body = new FormData();
      body.append('file', file);
      const doc = await api<Paper>('/documents', { method: 'POST', body });
      if (projectId) await api(`/projects/${projectId}/papers/${doc.id}`, { method: 'PUT' });
      const { ps } = await reload(doc.id);
      choosePaper(ps.find((p) => p.id === doc.id)!);
      setNotice('PDF imported locally. Run extraction to propose knowledge.');
    });
  }

  async function loadExample() {
    await perform('Preparing example', async () => {
      const doc = await api<Paper>('/demo', { method: 'POST' });
      if (doc.candidates === 0 && doc.reviewed === 0) {
        await api(`/documents/${doc.id}/extract`, {
          method: 'POST',
          body: JSON.stringify({ mode: 'offline' }),
        });
      }
      if (projectId) await api(`/projects/${projectId}/papers/${doc.id}`, { method: 'PUT' });
      const { g, ps } = await reload(doc.id);
      const target = g.nodes.find((n) => n.document_id === doc.id && n.candidate)?.id ?? null;
      choosePaper(ps.find((p) => p.id === doc.id)!);
      setSelectedId(target);
      await refreshRuns(doc.id);
      setNotice(
        'Example ready. These are offline source-structure suggestions; scientific assessments remain unknown.',
      );
    });
  }

  async function extract() {
    if (!paper) return;
    await perform('Extracting candidates', async () => {
      const result = await api<{
        id: string;
        count: number;
        edges: number;
        reused_nodes?: number;
        coverage: string;
        source_tex?: { edges_added?: number; error?: string };
        semantic?: { status: string; message?: string };
      }>(`/documents/${paper.id}/extract`, {
        method: 'POST',
        body: JSON.stringify({
          mode,
          paper_kind: paperKind,
          allow_transmission: consent,
          use_tex_references: useTex,
          use_semantic_retrieval: mode === 'offline' && useSemantic,
        }),
      });
      const { g } = await reload();
      await refreshRuns(paper.id);
      setModal(null);
      setView('review');
      setGraphMode('overview');
      setTraceRoot(null);
      setNavigation([]);
      setTrail(ROOT_TRAIL);
      setSelectedId(g.nodes.find((n) => n.run_id === result.id && n.candidate)?.id ?? null);
      const tex = result.source_tex;
      const sourceNote = tex?.error
        ? ' ' + tex.error
        : tex?.edges_added !== undefined
          ? ` TeX added ${tex.edges_added} links.`
          : '';
      const reuseNote = result.reused_nodes
        ? ` Reused ${result.reused_nodes} saved ${result.reused_nodes === 1 ? 'node' : 'nodes'}.`
        : '';
      const coverageNote = result.coverage === 'partial' ? ' The model received a bounded excerpt.' : '';
      const semanticNote =
        result.semantic?.status === 'complete'
          ? ' Semantic passage matches are in the Review inbox.'
          : result.semantic?.status === 'unavailable'
            ? ' Semantic retrieval was unavailable. Standard offline extraction completed.'
            : '';
      setNotice(
        `${result.count} nodes and ${result.edges} relationships proposed.${reuseNote}${sourceNote}${coverageNote}${semanticNote}`,
      );
    });
  }

  async function review(action: 'accept' | 'reject', knowledge?: Knowledge, note = '') {
    if (!selected) return;
    await perform(action === 'accept' ? 'Accepting candidate' : 'Rejecting candidate', async () => {
      await api(`/proposals/${selected.id}/review`, {
        method: 'POST',
        body: JSON.stringify({ action, expected_version: selected.version, knowledge, note }),
      });
      await reload();
      if (action === 'reject')
        setSelectedId(paperNodes.find((n) => n.candidate && n.id !== selected.id)?.id ?? null);
      setNotice(
        action === 'accept'
          ? 'Candidate accepted. Scientific assessments retain their recorded values.'
          : 'Candidate rejected. Its extraction record and history are preserved.',
      );
    });
  }

  async function save(knowledge: Knowledge, note: string, presentation: NodePresentation) {
    if (!selected) return;
    await perform(
      'Saving revision',
      async () => {
        await api(`/nodes/${selected.id}`, {
          method: 'PATCH',
          body: JSON.stringify({ expected_version: selected.version, knowledge, note, presentation }),
        });
        await reload();
        setNotice(
          selected.candidate
            ? 'Changes saved. This claim is still awaiting review.'
            : 'Changes saved with revision history.',
        );
      },
      true,
    );
  }

  async function reviewRelationship(edge: GraphEdge, action: 'accept' | 'reject') {
    await perform('Reviewing relationship', async () => {
      await api(`/proposals/${edge.id}/review`, {
        method: 'POST',
        body: JSON.stringify({ action, expected_version: edge.version ?? 1 }),
      });
      await reload();
    });
  }

  function connect(connection: Connection) {
    if (!connection.source || !connection.target) return;
    setEditedEdge(null);
    setEdgeDraft({ source: connection.source, target: connection.target });
    setModal('edge');
  }

  function editEdge(edge: GraphEdge) {
    if (edge.structural || edge.type === 'reported_in') return;
    setEditedEdge(edge);
    setEdgeDraft({ source: edge.source, target: edge.target });
    setModal('edge');
  }

  async function toggleNode(node: GraphNode) {
    await perform('Updating card', async () => {
      await api(`/graph/nodes/${node.id}/presentation`, {
        method: 'PATCH',
        body: JSON.stringify({ expected_graph_version: node.graph_version ?? 0, collapsed: !node.collapsed }),
      });
      await refreshPaperGraph();
    });
  }

  async function collapseNodes(collapsed: boolean) {
    const nodes = paperNodes.filter((n) => n.type !== 'source' && !!n.collapsed !== collapsed);
    if (!nodes.length) return;
    await perform('Updating graph view', async () => {
      await api('/graph/presentation', {
        method: 'PATCH',
        body: JSON.stringify({
          collapsed,
          nodes: nodes.map((n) => ({ id: n.id, expected_graph_version: n.graph_version ?? 0 })),
        }),
      });
      await refreshPaperGraph();
    });
  }

  async function deleteNode() {
    if (!selected) return;
    await perform('Deleting node', async () => {
      await api(`/graph/nodes/${selected.id}`, {
        method: 'DELETE',
        body: JSON.stringify({
          expected_version: selected.version,
          expected_graph_version: selected.graph_version ?? 0,
        }),
      });
      await reload();
      setSelectedId(null);
      setModal(null);
      setNotice('Node deleted from the graph. Restore it and its connected links from Deleted items.');
    });
  }

  function openNewNodeModal() {
    setNewNode({ ...emptyKnowledge });
    setNewName('');
    setNewSummary('');
    setModal('node');
  }

  function openNewEdgeModal() {
    setEditedEdge(null);
    setEdgeDraft({
      source:
        selected?.type !== 'source' && selected
          ? selected.id
          : (paperNodes.find((n) => n.type !== 'source')?.id ?? ''),
      target: '',
    });
    setModal('edge');
  }

  const graphViewKey = JSON.stringify([
    paperId,
    projectId,
    activeRunId,
    graphMode,
    traceRoot,
    query,
    kind,
    status,
    showAll,
    showProvenance,
  ]);
  if (!graphViews.current.has(graphViewKey)) {
    if (graphViews.current.size > 100) graphViews.current.delete(graphViews.current.keys().next().value!);
    graphViews.current.set(graphViewKey, {});
  }
  const linkedPassageNodes =
    (view === 'reader' || splitPdf) && sourceAnchor
      ? paperNodes.filter((n) => n.type !== 'source' && n.anchors.some((a) => a.passage_id === sourceAnchor))
      : [];
  const tracing = ['prerequisites', 'consequences', 'neighborhood'].includes(graphMode) && traceRoot;
  const traceNode = paperNodes.find((n) => n.id === traceRoot);
  const reviewNodes = filtered.filter((n) => n.candidate);
  const reviewEdges = paperGraph.edges.filter((e) => e.candidate && !e.structural);
  const paperPendingCount = paperNodes.filter((n) => n.candidate).length;
  const canAddLink = paperNodes.filter((n) => n.type !== 'source').length >= 2;

  useEffect(() => {
    setReviewLimit(40);
    setEdgeReviewLimit(40);
  }, [paperId, projectId, activeRunId, query, kind, status]);

  const paletteCommands = useMemo<PaletteCommand[]>(() => {
    const cmds: PaletteCommand[] = [
      {
        id: 'overview',
        label: 'Show Paper overview',
        group: 'Graph view',
        run: () => graphOverview('overview'),
      },
      { id: 'all', label: 'Show All nodes', group: 'Graph view', run: () => graphOverview('all') },
      {
        id: 'collapse',
        label: 'Collapse all cards to compact markers',
        group: 'Density',
        run: () => void collapseNodes(true),
      },
      { id: 'expand', label: 'Expand all cards', group: 'Density', run: () => void collapseNodes(false) },
      {
        id: 'split',
        label: splitPdf ? 'Close Split PDF peek' : 'Open Split PDF peek',
        group: 'Reader',
        run: toggleSplitPdf,
      },
      {
        id: 'rail',
        label: sidebarCollapsed ? 'Expand global sidebar' : 'Collapse sidebar to icon rail',
        group: 'Workspace',
        run: toggleSidebar,
      },
      {
        id: 'outline',
        label: outlineOpen ? 'Hide paper outline' : 'Show paper outline',
        group: 'Workspace',
        run: () => setOutlineOpen((v) => !v),
      },
      {
        id: 'pending',
        label: 'Filter: Unreviewed candidates only',
        group: 'Filters',
        run: () => {
          setView('graph');
          setStatus('pending');
          setKind('all');
          setGraphMode('all');
        },
      },
      {
        id: 'clear',
        label: 'Clear all filters',
        group: 'Filters',
        run: () => {
          setQuery('');
          setKind('all');
          setStatus('all');
        },
      },
      { id: 'add-node', label: 'Add manual node', group: 'Edit', run: openNewNodeModal },
      { id: 'deleted', label: 'View deleted graph items', group: 'Edit', run: () => setModal('deleted') },
      {
        id: 'extract',
        label: 'Extract knowledge from paper',
        group: 'Extraction',
        run: () => {
          setConsent(false);
          setModal('extract');
        },
      },
    ];
    if (canAddLink)
      cmds.push({ id: 'add-link', label: 'Add link between nodes', group: 'Edit', run: openNewEdgeModal });
    return cmds;
  }, [splitPdf, sidebarCollapsed, outlineOpen, canAddLink, paperNodes, selected]);

  const activeChip =
    status === 'pending' && kind === 'all'
      ? 'pending'
      : kind === 'theorems_lemmas' && status === 'all'
        ? 'results'
        : kind === 'proof' && status === 'all'
          ? 'proofs'
          : kind === 'all' && status === 'all'
            ? 'all'
            : '';

  const showSplitPane = view === 'graph' && splitPdf && !!paper;

  return (
    <CitationContext.Provider
      value={{
        citations,
        open: (labels) => {
          if (paper) setCitationSelection(labels ?? null);
        },
      }}
    >
      <div className={`app-shell ${sidebarCollapsed ? 'sidebar-collapsed' : ''}`}>
        <input
          type="file"
          accept="application/pdf,.pdf"
          ref={uploadRef}
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) void importPaper(f);
            e.target.value = '';
          }}
        />

        <aside className="sidebar" aria-label="Workspace sidebar">
          <div className="sidebar-brand-row">
            <button
              className="brand"
              onClick={() => {
                setView(projectId ? 'overview' : 'library');
                setSelectedId(null);
              }}
              aria-label="Axiom home"
            >
              <span className="brand-mark">
                <Network size={22} />
              </span>
              <span className="brand-word">
                axiom<span className="brand-period">.</span>
              </span>
              <span className="alpha">LOCAL</span>
            </button>
            <button
              type="button"
              className="icon-button sidebar-rail-toggle"
              onClick={toggleSidebar}
              aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
              title={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            >
              {sidebarCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
            </button>
          </div>

          <div className="workspace-label">
            <span className="workspace-avatar">K</span>
            <div>
              {currentProject?.name ?? 'Research workspace'}
              <span>{currentProject ? 'Project workspace' : 'Personal knowledge graph'}</span>
            </div>
            {currentProject && (
              <button
                className="icon-button"
                onClick={() => editProject(currentProject)}
                aria-label="Rename current project"
                title="Rename project"
              >
                <Pencil size={15} />
              </button>
            )}
          </div>

          <div className="sidebar-section-label">WORKSPACE</div>
          <nav className="main-nav" aria-label="Workspace">
            <button
              className={view === 'overview' ? 'active' : ''}
              title="Project map"
              onClick={() => setView('overview')}
            >
              <Layers3 size={17} />
              <span>Project map</span>
              <ChevronRight size={13} />
            </button>
            <button
              className={view === 'graph' || view === 'reader' ? 'active' : ''}
              title="Paper graph"
              onClick={showPaperGraph}
            >
              <Network size={17} />
              <span>Paper graph</span>
              <ChevronRight size={13} />
            </button>
            <button
              className={view === 'library' ? 'active' : ''}
              title="Paper library"
              onClick={() => setView('library')}
            >
              <BookOpen size={17} />
              <span>Paper library</span>
              <span className="nav-count">{scopePapers.length}</span>
            </button>
            <button
              className={view === 'review' ? 'active' : ''}
              title="Review inbox"
              onClick={() => setView('review')}
            >
              <CheckCircle2 size={17} />
              <span>Review inbox</span>
              {totalPending > 0 && <span className="nav-count pending-count">{totalPending}</span>}
            </button>
          </nav>

          <div className="project-nav">
            <div className="library-heading">
              <span className="sidebar-section-label">PROJECTS</span>
              <button className="icon-button" onClick={() => editProject(null)} aria-label="Create project">
                <Plus size={15} />
              </button>
            </div>
            <button className={!projectId ? 'selected' : ''} onClick={() => chooseProject(null)}>
              <FolderOpen size={14} />
              <span>All papers</span>
              <small>{papers.length}</small>
            </button>
            {projects.map((p) => (
              <button
                key={p.id}
                className={projectId === p.id ? 'selected' : ''}
                onClick={() => chooseProject(p.id)}
              >
                <span className="project-dot">{p.name.slice(0, 1).toUpperCase()}</span>
                <span>{p.name}</span>
                <small>{p.document_ids.length}</small>
              </button>
            ))}
          </div>

          <div className="library-heading">
            <span className="sidebar-section-label">YOUR PAPERS</span>
            <button
              className="icon-button"
              onClick={() => uploadRef.current?.click()}
              disabled={!!busy}
              aria-label="Import a paper"
            >
              <Plus size={16} />
            </button>
          </div>
          <div className="paper-list">
            {scopePapers.length ? (
              scopePapers.map((p) => (
                <button
                  key={p.id}
                  className={`paper-item ${p.id === paperId ? 'selected' : ''}`}
                  onClick={() => choosePaper(p)}
                >
                  <span className="paper-icon">
                    <FileText size={15} />
                  </span>
                  <span className="paper-copy">
                    <span>{p.title}</span>
                    <small>
                      {p.pages} pages · {p.reviewed} reviewed
                    </small>
                  </span>
                </button>
              ))
            ) : (
              <div className="library-empty">
                <FolderOpen size={22} />
                <p>Your research starts here.</p>
                <span>Import a paper to build its knowledge graph.</span>
              </div>
            )}
          </div>
          <button
            className="import-button"
            onClick={() => uploadRef.current?.click()}
            disabled={!!busy}
            title="Import PDF"
          >
            <Plus size={16} />
            <span>Import a paper</span>
            <span className="import-tag">PDF</span>
          </button>
          <button
            className="import-button"
            onClick={() => setModal('zotero')}
            disabled={!!busy}
            title="Import from Zotero"
          >
            <BookOpen size={16} />
            <span>Import from Zotero</span>
          </button>

          <div className="sidebar-bottom">
            <div className="local-card">
              <span className="local-dot" />
              <div>
                Local by default<span>Your papers. Your knowledge.</span>
              </div>
              <ShieldCheck size={16} />
            </div>
            <button onClick={() => setModal('help')} className="help-button">
              <CircleHelp size={16} />
              <span>Workspace guide</span>
              <ArrowRight size={14} />
            </button>
            <div className="user-card">
              <div className="user-avatar">
                <Beaker size={17} />
              </div>
              <span>
                Personal workspace<small>Axiom · prototype 0.1</small>
              </span>
              <button
                className="icon-button"
                aria-label="Model and extraction settings"
                onClick={() => setModal('extract')}
              >
                <Settings2 size={16} />
              </button>
            </div>
          </div>
        </aside>

        <div className="main-shell">
          {inPaperWorkspace && paper ? (
            <header className="topbar compact-topbar">
              <div className="compact-topbar-left">
                {currentProject && (
                  <button
                    type="button"
                    className="text-button project-back-btn"
                    onClick={() => setView('overview')}
                  >
                    {currentProject.name}
                    <ChevronRight size={13} />
                  </button>
                )}
                <select
                  className="paper-switcher"
                  aria-label="Switch active paper"
                  title={paper.title}
                  value={paper.id}
                  onChange={(event) => {
                    const target = scopePapers.find((p) => p.id === event.target.value);
                    if (target) choosePaper(target);
                  }}
                >
                  {scopePapers.map((p) => {
                    const shortTitle = p.title.length > 46 ? `${p.title.slice(0, 44).trimEnd()}…` : p.title;
                    return (
                      <option key={p.id} value={p.id}>
                        {shortTitle} ({p.pages} pp)
                      </option>
                    );
                  })}
                </select>

                <nav className="segmented-tabs" aria-label="Paper views">
                  {(
                    [
                      { key: 'graph', icon: Network, label: 'Graph' },
                      { key: 'reader', icon: BookOpen, label: 'Source' },
                      { key: 'review', icon: CheckCircle2, label: 'Review' },
                      { key: 'analysis', icon: Search, label: 'Gaps' },
                    ] as const
                  ).map((t) => (
                    <button
                      key={t.key}
                      className={view === t.key ? 'active' : ''}
                      onClick={() => {
                        if (view !== t.key) rememberNavigation();
                        setView(t.key);
                        if (t.key === 'analysis') setSelectedId(null);
                      }}
                    >
                      <t.icon size={14} />
                      <span>{t.label}</span>
                      {t.key === 'review' && paperPendingCount > 0 && (
                        <span className="tab-badge">{paperPendingCount}</span>
                      )}
                    </button>
                  ))}
                </nav>
              </div>

              <div className="compact-topbar-right">
                <button
                  type="button"
                  className="quick-jump-btn"
                  aria-label="Quick jump"
                  onClick={() => setPaletteOpen(true)}
                >
                  <Search size={13} />
                  <span>Quick jump…</span>
                  <kbd>⌘K</kbd>
                </button>
                {paper.metadata.zotero_sources?.map((s) => (
                  <a className="text-button zotero-top-link" key={s.url + s.attachment_url} href={s.url}>
                    Zotero
                  </a>
                ))}
                <button
                  className="icon-button"
                  title="References"
                  aria-label="References"
                  onClick={() => setCitationSelection(null)}
                >
                  <BookOpen size={16} />
                </button>
                <button
                  className="icon-button"
                  title="Extraction run records"
                  aria-label="Extraction run records"
                  onClick={() => setModal('runs')}
                >
                  <Clock3 size={16} />
                </button>
                <button
                  className="icon-button"
                  title="Backups"
                  aria-label="Backups"
                  onClick={() => setModal('backups')}
                >
                  <CloudUpload size={16} />
                </button>
                <a
                  className="icon-button"
                  title="Export graph"
                  aria-label="Export graph"
                  href="/api/export"
                  download
                >
                  <ArrowDownToLine size={16} />
                </a>
                <button
                  className="button primary compact-extract-btn"
                  disabled={!!busy}
                  onClick={() => {
                    setConsent(false);
                    setModal('extract');
                  }}
                >
                  <Sparkles size={14} />
                  <span>Extract</span>
                </button>
              </div>
            </header>
          ) : (
            <header className="topbar">
              <div className="breadcrumb">
                <span>Workspace</span>
                <ChevronRight size={13} />
                <strong>
                  {view === 'overview'
                    ? 'Project map'
                    : view === 'library'
                      ? 'Paper library'
                      : view === 'review'
                        ? 'Review inbox'
                        : 'Paper graph'}
                </strong>
              </div>
              <div className="topbar-right">
                <button
                  type="button"
                  className="quick-jump-btn"
                  aria-label="Quick jump"
                  onClick={() => setPaletteOpen(true)}
                >
                  <Search size={13} />
                  <span>Quick jump…</span>
                  <kbd>⌘K</kbd>
                </button>
                <span className="local-status">
                  <span />
                  Local storage
                </span>
                <button className="button" onClick={() => setModal('backups')}>
                  <CloudUpload size={14} />
                  Backups
                </button>
                <a className="button export-button" href="/api/export" download>
                  <ArrowDownToLine size={14} />
                  Export graph
                </a>
              </div>
            </header>
          )}

          <main
            className={`main-content ${inPaperWorkspace ? 'paper-workspace compact-paper-workspace' : ''}`}
          >
            {!inPaperWorkspace && (
              <>
                <div className="page-heading">
                  <div>
                    <div className="eyebrow">
                      <span />
                      THE RESEARCH WORKSPACE
                    </div>
                    <h1>
                      {view === 'overview'
                        ? 'The bigger picture.'
                        : view === 'library'
                          ? 'Your research, collected.'
                          : view === 'review'
                            ? 'From extraction to understanding.'
                            : 'Ideas, in context.'}
                    </h1>
                    <p>
                      {view === 'overview'
                        ? 'Connect papers and ideas across your research projects.'
                        : view === 'library'
                          ? 'Keep the source close. Let the knowledge grow.'
                          : view === 'review'
                            ? 'Inspect the source. Refine the claim. Make the judgment explicit.'
                            : 'Trace the claims, assumptions, and evidence behind your research.'}
                    </p>
                  </div>
                  <button
                    className="button primary"
                    disabled={!!busy}
                    onClick={() => {
                      if (!paper) uploadRef.current?.click();
                      else {
                        setConsent(false);
                        setModal('extract');
                      }
                    }}
                  >
                    <Sparkles size={16} />
                    {paper
                      ? 'Extract knowledge'
                      : papers.length
                        ? 'Import a paper'
                        : 'Import your first paper'}
                  </button>
                </div>
                <div className="overview-strip">
                  <div>
                    <span className="overview-icon sage">
                      <Layers3 size={18} />
                    </span>
                    <strong>{scopedNodes.filter((n) => n.type !== 'source').length}</strong>
                    <span>Knowledge nodes</span>
                  </div>
                  <div>
                    <span className="overview-icon purple">
                      <GitBranch size={18} />
                    </span>
                    <strong>
                      {
                        graph.edges.filter(
                          (e) =>
                            !e.structural &&
                            e.type !== 'reported_in' &&
                            scopedNodes.some((n) => n.id === e.source) &&
                            scopedNodes.some((n) => n.id === e.target),
                        ).length
                      }
                    </strong>
                    <span>Scientific relationships</span>
                  </div>
                  <div>
                    <span className="overview-icon peach">
                      <Clock3 size={18} />
                    </span>
                    <strong>{pending.length}</strong>
                    <span>Awaiting review</span>
                  </div>
                  <div>
                    <span className="overview-icon blue">
                      <ShieldCheck size={18} />
                    </span>
                    <strong>{accepted.length}</strong>
                    <span>Human reviewed</span>
                  </div>
                </div>
              </>
            )}

            {error && (
              <div role="alert" className="alert error">
                <span>{error}</span>
                <button className="icon-button" aria-label="Dismiss error" onClick={() => setError('')}>
                  <X size={15} />
                </button>
              </div>
            )}
            {notice && (
              <div role="status" className="alert success">
                <CheckCircle2 size={15} />
                <span>{notice}</span>
                <button
                  className="icon-button"
                  aria-label="Dismiss notification"
                  onClick={() => setNotice('')}
                >
                  <X size={15} />
                </button>
              </div>
            )}

            <section className={`workspace-panel ${view === 'overview' ? 'overview-workspace' : ''}`}>
              {view === 'overview' ? (
                currentProject ? (
                  <ProjectOverview
                    key={currentProject.id}
                    project={currentProject}
                    papers={papers}
                    onOpenPaper={choosePaper}
                    onMembershipChanged={assignPaper}
                    onEditProject={() => editProject(currentProject)}
                  />
                ) : (
                  <div className="projects-landing">
                    <Layers3 size={35} />
                    <h2>Your research has more than one thread.</h2>
                    <p>
                      Create a project to organize shared papers and build a map of the ideas connecting them.
                    </p>
                    <button className="button primary" onClick={() => editProject(null)}>
                      <Plus size={15} />
                      Create project
                    </button>
                    {projects.map((p) => (
                      <button className="project-landing-card" key={p.id} onClick={() => chooseProject(p.id)}>
                        <FolderOpen size={20} />
                        <span>
                          <strong>{p.name}</strong>
                          <small>
                            {p.document_ids.length} papers · {p.description || 'Open project map'}
                          </small>
                        </span>
                        <ArrowRight size={16} />
                      </button>
                    ))}
                  </div>
                )
              ) : (
                <>
                  {!inPaperWorkspace && (
                    <>
                      <div className="panel-top">
                        <div className="paper-breadcrumb">
                          {currentProject && (
                            <button className="text-button" onClick={() => setView('overview')}>
                              {currentProject.name}
                              <ChevronRight size={13} />
                            </button>
                          )}
                          <FileText size={15} />
                          <span>{paper ? paper.title : (currentProject?.name ?? 'All research')}</span>
                        </div>
                        <div className="panel-actions">
                          <button
                            className="icon-button"
                            title="Extraction run records"
                            aria-label="Extraction run records"
                            onClick={() => setModal('runs')}
                          >
                            <Clock3 size={16} />
                          </button>
                          <span className="small-divider" />
                          <span className="draft-label">{paper ? 'SOURCE LINKED' : 'LOCAL WORKSPACE'}</span>
                        </div>
                      </div>
                      <div className="workspace-tabs">
                        <div>
                          {(
                            [
                              { key: 'graph', icon: Network, label: 'Knowledge graph' },
                              { key: 'reader', icon: BookOpen, label: 'Source reader' },
                              { key: 'review', icon: CheckCircle2, label: 'Review inbox' },
                              { key: 'analysis', icon: Search, label: 'Analysis & gaps' },
                            ] as const
                          ).map((t) => (
                            <button
                              key={t.key}
                              className={view === t.key ? 'active' : ''}
                              disabled={(t.key === 'reader' || t.key === 'analysis') && !paper}
                              onClick={() => {
                                if (view !== t.key) rememberNavigation();
                                setView(t.key);
                                if (t.key === 'analysis') setSelectedId(null);
                              }}
                            >
                              <t.icon size={15} />
                              {t.label}
                              {t.key === 'review' && paperPendingCount > 0 && (
                                <span>{paperPendingCount}</span>
                              )}
                            </button>
                          ))}
                        </div>
                        <button className="text-button add-node" onClick={openNewNodeModal}>
                          <Plus size={14} />
                          New assertion
                        </button>
                      </div>
                    </>
                  )}

                  {inPaperWorkspace && (view === 'graph' || view === 'reader' || view === 'review') && (
                    <div className="context-strip">
                      <div className="context-strip-left">
                        <button
                          type="button"
                          className="context-back-btn"
                          disabled={!navigation.length}
                          onClick={back}
                        >
                          <ArrowLeft size={13} />
                          Back
                        </button>
                        <nav className="breadcrumb-trail" aria-label="Graph navigation trail">
                          {trail.map((crumb, index) => (
                            <span key={`${crumb.id ?? 'root'}-${index}`} className="breadcrumb-segment">
                              {index > 0 && <ChevronRight size={12} className="breadcrumb-sep" />}
                              <button
                                type="button"
                                className={index === trail.length - 1 ? 'active' : ''}
                                onClick={() => {
                                  if (crumb.id === null) {
                                    graphOverview('overview');
                                    return;
                                  }
                                  const target = paperNodes.find((n) => n.id === crumb.id);
                                  if (target) {
                                    rememberNavigation();
                                    setSelectedId(target.id);
                                    setTrail((prev) => prev.slice(0, index + 1));
                                    if (view !== 'graph') setView('graph');
                                    if (splitPdf) syncReaderToNode(target);
                                  }
                                }}
                              >
                                {crumb.label}
                              </button>
                            </span>
                          ))}
                          {tracing && traceNode && <span className="trace-pill">{humanize(graphMode)}</span>}
                        </nav>
                      </div>

                      <div className="context-strip-right">
                        {(view === 'graph' || view === 'review') && paperNodes.length > 0 && (
                          <>
                            <label className="search-box compact-search">
                              <Search size={14} />
                              <input
                                aria-label="Search knowledge"
                                placeholder="Filter graph…"
                                value={query}
                                onChange={(e) => {
                                  setQuery(e.target.value);
                                  setGraphMode('all');
                                }}
                              />
                              {query && (
                                <button
                                  className="icon-button"
                                  onClick={() => setQuery('')}
                                  aria-label="Clear search"
                                >
                                  <X size={12} />
                                </button>
                              )}
                            </label>
                            <div className="quick-chips" role="group" aria-label="Quick filters">
                              <button
                                type="button"
                                className={activeChip === 'all' ? 'active' : ''}
                                onClick={() => {
                                  setKind('all');
                                  setStatus('all');
                                }}
                              >
                                All
                              </button>
                              <button
                                type="button"
                                className={activeChip === 'pending' ? 'active' : ''}
                                onClick={() => {
                                  setStatus('pending');
                                  setKind('all');
                                  setGraphMode('all');
                                }}
                              >
                                Unreviewed
                              </button>
                              <button
                                type="button"
                                className={activeChip === 'results' ? 'active' : ''}
                                onClick={() => {
                                  setKind('theorems_lemmas');
                                  setStatus('all');
                                  setGraphMode('all');
                                }}
                              >
                                Theorems &amp; Lemmas
                              </button>
                              <button
                                type="button"
                                className={activeChip === 'proofs' ? 'active' : ''}
                                onClick={() => {
                                  setKind('proof');
                                  setStatus('all');
                                  setGraphMode('all');
                                }}
                              >
                                Proofs
                              </button>
                            </div>
                            <div className="filters compact-filters">
                              <SlidersHorizontal size={13} />
                              <select
                                aria-label="Filter node type"
                                value={kind}
                                onChange={(e) => {
                                  setKind(e.target.value);
                                  setGraphMode('all');
                                }}
                              >
                                <option value="all">All types</option>
                                <option value="theorems_lemmas">Theorems &amp; lemmas</option>
                                {['source', ...kinds].map((k) => (
                                  <option key={k} value={k}>
                                    {humanize(k)}
                                  </option>
                                ))}
                              </select>
                              <label className="provenance-toggle">
                                <input
                                  type="checkbox"
                                  checked={showProvenance}
                                  onChange={(e) => setShowProvenance(e.target.checked)}
                                />
                                Sources
                              </label>
                            </div>
                          </>
                        )}
                        {view === 'graph' && paper && (
                          <button
                            type="button"
                            className={`split-pdf-toggle ${splitPdf ? 'active' : ''}`}
                            aria-pressed={splitPdf}
                            onClick={toggleSplitPdf}
                          >
                            <Columns2 size={14} />
                            <span>Split PDF</span>
                          </button>
                        )}
                      </div>
                    </div>
                  )}

                  <div
                    className={`workspace-body ${
                      (selected && view !== 'library' && view !== 'analysis') ||
                      (view === 'reader' && sourceAnchor)
                        ? 'with-inspector'
                        : ''
                    } ${paper && (view === 'graph' || view === 'reader') && outlineOpen ? 'with-outline' : ''} ${
                      showSplitPane ? 'with-split-pdf' : ''
                    }`}
                  >
                    {paper && (view === 'graph' || view === 'reader') && outlineOpen && (
                      <PaperOutline
                        graph={paperGraph}
                        passages={passages}
                        selected={selectedId}
                        mode={graphMode}
                        onSelect={outlineSelect}
                        onOverview={() => graphOverview()}
                        onAll={() => graphOverview('all')}
                        onCollapse={() => setOutlineOpen(false)}
                      />
                    )}
                    <div className="canvas-area">
                      {paper && (view === 'graph' || view === 'reader') && !outlineOpen && (
                        <button
                          type="button"
                          className="outline-reopen-btn"
                          aria-label="Show paper outline"
                          onClick={() => setOutlineOpen(true)}
                        >
                          <ListTree size={14} />
                          <span>Outline</span>
                        </button>
                      )}

                      {view === 'library' ? (
                        <div className="library-view">
                          <div className="library-view-heading">
                            <h2>
                              {currentProject?.name ?? 'Paper library'} <span>{scopePapers.length}</span>
                            </h2>
                            <div className="library-import-actions">
                              <button className="button" disabled={!!busy} onClick={() => setModal('zotero')}>
                                <BookOpen size={15} />
                                From Zotero
                              </button>
                              <button
                                className="button"
                                disabled={!!busy}
                                onClick={() => uploadRef.current?.click()}
                              >
                                <Upload size={15} />
                                Import PDF
                              </button>
                            </div>
                          </div>
                          {scopePapers.length ? (
                            scopePapers.map((p) => (
                              <div className="library-paper" key={p.id}>
                                <button className="library-paper-main" onClick={() => choosePaper(p)}>
                                  <span className="library-paper-icon">
                                    <FileText size={25} />
                                  </span>
                                  <span>
                                    <strong>{p.title}</strong>
                                    <small>
                                      {p.filename} · {p.pages} pages
                                    </small>
                                    <span>
                                      {p.candidates} candidates · {p.reviewed} reviewed
                                    </span>
                                    <span className="paper-project-tags">
                                      {p.project_ids.map((id) => (
                                        <span key={id}>{projects.find((pr) => pr.id === id)?.name}</span>
                                      ))}
                                    </span>
                                  </span>
                                  <ArrowRight size={18} />
                                </button>
                                <button
                                  className="button"
                                  onClick={() => {
                                    setMembershipPaperId(p.id);
                                    setModal('membership');
                                  }}
                                >
                                  <FolderOpen size={13} />
                                  Projects
                                </button>
                              </div>
                            ))
                          ) : (
                            <p className="subtle">Your imported papers will appear here.</p>
                          )}
                        </div>
                      ) : !paperNodes.length ? (
                        <div className="empty-workspace">
                          <div className="empty-graph-art">
                            <div className="art-line one" />
                            <div className="art-line two" />
                            <span className="art-node n1">
                              <FileText size={20} />
                            </span>
                            <span className="art-node n2">
                              <CircleDot size={20} />
                            </span>
                            <span className="art-node n3">
                              <GitBranch size={20} />
                            </span>
                            <span className="art-tiny" />
                          </div>
                          <span className="eyebrow">FROM PAPERS TO CONNECTED KNOWLEDGE</span>
                          <h2>A place for your next insight.</h2>
                          <p>
                            Turn a research paper into source-linked assertions.
                            <br />
                            Inspect, refine, and connect what you discover.
                          </p>
                          <div>
                            <button
                              className="button primary"
                              onClick={() => uploadRef.current?.click()}
                              disabled={!!busy}
                            >
                              <Upload size={15} />
                              Import a research PDF
                            </button>
                            <button className="button" onClick={() => void loadExample()} disabled={!!busy}>
                              Explore an example
                              <ArrowRight size={15} />
                            </button>
                          </div>
                          <span className="empty-footnote">
                            <ShieldCheck size={13} />
                            Local storage · Explicit review · Preserved provenance
                          </span>
                        </div>
                      ) : view === 'analysis' && paper ? (
                        <OfflineAnalysis
                          onChanged={reload}
                          key={paper.id}
                          documentId={paper.id}
                          onSource={openSource}
                          semantic={activeRun?.config.semantic}
                        />
                      ) : view === 'reader' && paper ? (
                        <SourceReader
                          paper={paper}
                          passages={passages}
                          anchor={sourceAnchor}
                          page={readerPage}
                          onPage={(page) => {
                            setReaderPage(page);
                            setSourceAnchor(null);
                          }}
                          onPassage={(passage) => openSource(passage.id)}
                        />
                      ) : view === 'review' ? (
                        <div className="review-view">
                          <div className="review-intro">
                            <div>
                              <span className="eyebrow">THE HUMAN CHECKPOINT</span>
                              <h2>{reviewNodes.length} candidates to consider</h2>
                            </div>
                            <span className="badge claim">No automatic promotion</span>
                          </div>
                          <p className="subtle">
                            Cards show excerpts. Select a claim for its full statement and equations.
                          </p>
                          <SemanticEvidence report={activeRun?.config.semantic} onSource={openSource} />
                          {reviewNodes.length ? (
                            reviewNodes.slice(0, reviewLimit).map((n) => (
                              <article
                                tabIndex={0}
                                role="group"
                                aria-label="Select candidate"
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter' && e.target === e.currentTarget) setSelectedId(n.id);
                                }}
                                key={n.id}
                                className={`review-item ${selectedId === n.id ? 'selected' : ''}`}
                                onClick={() => setSelectedId(n.id)}
                              >
                                <div>
                                  <span className={`badge ${n.type}`}>{humanize(n.type)}</span>
                                  <span>
                                    <Clock3 size={12} />
                                    Unreviewed
                                  </span>
                                </div>
                                <p>
                                  <CitedText text={mathExcerpt(n.statement)} />
                                </p>
                                <footer>
                                  <Link2 size={12} />
                                  {n.anchors.length} source {n.anchors.length === 1 ? 'anchor' : 'anchors'}
                                  <ArrowRight size={15} />
                                </footer>
                              </article>
                            ))
                          ) : (
                            <div className="review-complete">
                              <ShieldCheck size={35} />
                              <h3>
                                {paperNodes.some((n) => n.candidate)
                                  ? 'No candidates match your filters.'
                                  : 'No candidates in this view.'}
                              </h3>
                              <p>Accepted records and rejected proposals remain in the audit history.</p>
                            </div>
                          )}
                          {reviewNodes.length > reviewLimit && (
                            <button className="button" onClick={() => setReviewLimit((n) => n + 40)}>
                              Show more claims ({reviewLimit} of {reviewNodes.length})
                            </button>
                          )}
                          {reviewEdges.length > 0 && (
                            <h3 className="review-connections-title">
                              Connection proposals · {reviewEdges.length}
                            </h3>
                          )}
                          {reviewEdges.slice(0, edgeReviewLimit).map((e) => (
                            <article className="edge-review" key={e.id}>
                              <strong>{humanize(e.type)}</strong>
                              <p>
                                <button
                                  className="edge-endpoint"
                                  aria-label="Inspect first relationship claim"
                                  onClick={() => setSelectedId(e.source)}
                                >
                                  <MathText
                                    text={mathExcerpt(
                                      graph.nodes.find((n) => n.id === e.source)?.statement ?? '',
                                      400,
                                    )}
                                  />
                                </button>{' '}
                                →{' '}
                                <button
                                  className="edge-endpoint"
                                  aria-label="Inspect second relationship claim"
                                  onClick={() => setSelectedId(e.target)}
                                >
                                  <MathText
                                    text={mathExcerpt(
                                      graph.nodes.find((n) => n.id === e.target)?.statement ?? '',
                                      400,
                                    )}
                                  />
                                </button>
                              </p>
                              <p>
                                <MathText text={e.rationale} />
                              </p>
                              <div>
                                {(['accept', 'reject'] as const).map((action) => (
                                  <button
                                    className="button"
                                    key={action}
                                    disabled={!!busy}
                                    onClick={() =>
                                      void perform('Reviewing relationship', async () => {
                                        await api(`/proposals/${e.id}/review`, {
                                          method: 'POST',
                                          body: JSON.stringify({ action, expected_version: e.version ?? 1 }),
                                        });
                                        await reload();
                                      })
                                    }
                                  >
                                    {humanize(action)}
                                  </button>
                                ))}
                              </div>
                            </article>
                          ))}
                          {reviewEdges.length > edgeReviewLimit && (
                            <button className="button" onClick={() => setEdgeReviewLimit((n) => n + 40)}>
                              Show more connections ({edgeReviewLimit} of {reviewEdges.length})
                            </button>
                          )}
                        </div>
                      ) : (
                        <>
                          <div className={`canvas-context ${!outlineOpen ? 'with-reopen-offset' : ''}`}>
                            <span className="canvas-context-dot" />
                            <span>
                              {tracing
                                ? humanize(graphMode)
                                : graphMode === 'all'
                                  ? 'All nodes'
                                  : 'Paper overview'}
                            </span>
                            <span>·</span>
                            <span>
                              {visibleGraph.nodes.length} of {viewCount} nodes
                            </span>
                          </div>
                          {visibleGraph.nodes.length ? (
                            <KnowledgeGraph
                              key={graphViewKey}
                              memory={graphViews.current.get(graphViewKey)!}
                              contextGraph={paperGraph}
                              onSelectEdge={editEdge}
                              onToggle={(n) => void toggleNode(n)}
                              busy={!!busy}
                              graph={visibleGraph}
                              selected={selectedId}
                              onSelect={selectKnowledge}
                              onConnect={connect}
                              dock={{
                                graphMode,
                                canTrace: !!selected && selected.type !== 'source',
                                viewCount,
                                showAll,
                                canAddLink,
                                onOverview: () => graphOverview('overview'),
                                onAll: () => graphOverview('all'),
                                onTrace: (dir) => trace(dir),
                                onCollapseAll: (collapsed) => void collapseNodes(collapsed),
                                onAddNode: openNewNodeModal,
                                onAddLink: openNewEdgeModal,
                                onDeleted: () => setModal('deleted'),
                                onToggleShowAll: () => setShowAll((v) => !v),
                              }}
                            />
                          ) : (
                            <div className="no-results">
                              <Search size={26} />
                              <h3>No matching knowledge</h3>
                              <p>Try another term or clear the filters.</p>
                              <button
                                className="button"
                                onClick={() => {
                                  setQuery('');
                                  setKind('all');
                                  setStatus('all');
                                }}
                              >
                                Clear filters
                              </button>
                            </div>
                          )}
                        </>
                      )}
                    </div>

                    {showSplitPane && paper && (
                      <aside className="split-pdf-pane" aria-label="Split source PDF reader">
                        <SourceReader
                          compact
                          paper={paper}
                          passages={passages}
                          anchor={sourceAnchor}
                          page={readerPage}
                          onPage={(page) => {
                            setReaderPage(page);
                            setSourceAnchor(null);
                          }}
                          onPassage={handleSplitPassage}
                          onClose={() => setSplitPdf(false)}
                          onExpandFull={() => {
                            setSplitPdf(false);
                            setView('reader');
                          }}
                        />
                      </aside>
                    )}

                    {selected && view !== 'library' && view !== 'analysis' && (
                      <Inspector
                        onEditEdge={editEdge}
                        onDelete={() => setModal('delete-node')}
                        paper={papers.find((p) => p.id === selected.document_id)}
                        graph={paperGraph}
                        onSelect={selectKnowledge}
                        onTrace={trace}
                        linkedNodes={linkedPassageNodes}
                        onReviewEdge={reviewRelationship}
                        node={selected}
                        passages={passages}
                        busy={!!busy}
                        onClose={() => setSelectedId(null)}
                        onSave={save}
                        onReview={review}
                        onSource={openSource}
                      />
                    )}

                    {!selected && view === 'reader' && sourceAnchor && (
                      <aside className="inspector compact-inspector" aria-label="Knowledge details">
                        <div className="inspector-heading">
                          <span>Knowledge details</span>
                          <button
                            className="icon-button"
                            aria-label="Close details"
                            onClick={() => setSourceAnchor(null)}
                          >
                            <X size={17} />
                          </button>
                        </div>
                        <div className="inspector-body">
                          <h3>No linked knowledge</h3>
                          <p className="subtle">
                            No node is linked to this passage. Select another passage or add a node to the
                            paper graph.
                          </p>
                        </div>
                      </aside>
                    )}
                  </div>

                  <div className="workspace-footer">
                    <span>
                      <ShieldCheck size={13} />
                      Accepted does not mean scientifically verified.
                    </span>
                    <button className="text-button" onClick={() => setModal('help')}>
                      How Axiom handles knowledge
                      <ArrowUpRightIcon />
                    </button>
                  </div>
                </>
              )}
            </section>

            {view !== 'overview' && runs[0] && (
              <div className="run-status">
                <span>
                  <span className={`run-dot ${runs[0].status === 'failed' ? 'failed' : ''}`} />
                  {runs[0].mode === 'offline' ? 'Offline structure suggestions' : 'Model-assisted extraction'}
                  <span className="subtle">
                    · {runs[0].status} ·{' '}
                    {runs[0].config.coverage === 'partial'
                      ? 'partial document coverage'
                      : 'all parsed text supplied'}
                  </span>
                </span>
                <button className="text-button" onClick={() => setModal('runs')}>
                  Inspect run
                  <ArrowRight size={13} />
                </button>
              </div>
            )}
          </main>
        </div>

        <QuickJumpPalette
          open={paletteOpen}
          onClose={() => setPaletteOpen(false)}
          nodes={paperNodes}
          graph={paperGraph}
          passages={passages}
          papers={scopePapers}
          activePaperId={paperId}
          commands={paletteCommands}
          onSelectNode={(node) => {
            if (view !== 'graph') setView('graph');
            selectKnowledge(node);
          }}
          onSelectPaper={choosePaper}
        />

        {busy && (
          <div className="busy-indicator" role="status">
            <LoaderCircle size={17} className="spinning" />
            {busy}…
          </div>
        )}

        {modal === 'extract' && (
          <Modal
            title="Extract scientific knowledge"
            onClose={() => {
              if (!busy) setModal(null);
            }}
          >
            <p className="modal-description">
              Create reviewable proposals from {paper ? 'this paper' : 'a local PDF'}. Original passages and
              extraction settings are preserved.
            </p>
            <div className="mode-options">
              <button
                className={mode === 'offline' ? 'selected' : ''}
                onClick={() => {
                  setMode('offline');
                  setConsent(false);
                }}
              >
                <ShieldCheck size={21} />
                <strong>Offline suggestions</strong>
                <span>
                  Structural chunks, scoped references, spaCy grammar rules and source-backed proposals. Runs
                  on your CPU.
                </span>
                <span className="badge">READY TO USE</span>
              </button>
              <button className={mode === 'model' ? 'selected' : ''} onClick={() => setMode('model')}>
                <Sparkles size={21} />
                <strong>Model-assisted extraction</strong>
                <span>
                  Atomic assertions, conditions, and candidate relationships through your configured provider.
                </span>
                <span className="badge">{health?.model_configured ? 'CONFIGURED' : 'SETUP REQUIRED'}</span>
              </button>
            </div>
            <label className="field-label">
              Paper structure
              <select value={paperKind} onChange={(e) => setPaperKind(e.target.value as typeof paperKind)}>
                <option value="auto">Identify from the source</option>
                <option value="proof">Proof-based theory: theorems, lemmas and proofs</option>
                <option value="derivation">Theory: models, assumptions and derivations</option>
                <option value="experimental">Experimental: performed experiments and reported claims</option>
                <option value="mixed">Mixed theory and experiment</option>
              </select>
            </label>
            <p className="subtle">
              The selected structure guides extraction. Relationships need explicit source evidence; missing
              dependencies remain gaps for review.
            </p>
            {mode === 'model' && (
              <div className="provider-info">
                {health?.model_configured ? (
                  <>
                    <p>
                      <strong>{health.model}</strong>
                      <br />
                      {health.endpoint}
                    </p>
                    <label className="consent">
                      <input
                        type="checkbox"
                        checked={consent}
                        onChange={(e) => setConsent(e.target.checked)}
                      />
                      <span>
                        Send selected source passages (up to 28,000 characters, including later
                        proof/derivation sections when available) to this endpoint for this extraction.
                      </span>
                    </label>
                  </>
                ) : (
                  <>
                    <strong>Configure a model server</strong>
                    <p>
                      Set these environment variables before starting the backend. Compatible local servers
                      and remote APIs can use the same adapter.
                    </p>
                    <pre>
                      AXIOM_MODEL_BASE_URL
                      <br />
                      AXIOM_MODEL
                      <br />
                      AXIOM_MODEL_API_KEY (if needed)
                    </pre>
                    <p>See the README for setup. Keys remain on the backend.</p>
                  </>
                )}
              </div>
            )}
            {mode === 'offline' && paper && (
              <>
                <SemanticSetup enabled={useSemantic} onChange={setUseSemantic} disabled={!!busy} />
                <SourceMath documentId={paper.id} onChanged={reload} useTex={useTex} onUseTex={setUseTex} />
              </>
            )}
            <div className="modal-note">
              <CircleHelp size={16} />
              <span>
                All proposals start unreviewed, with unknown scientific validity. Offline mode uses cached
                structural units and grammatical cues, with gaps visible under Analysis &amp; gaps. Model mode
                receives a bounded excerpt of up to 28,000 characters. Neither checks proofs or establishes
                scientific validity.
              </span>
            </div>
            <div className="modal-footer">
              <button className="button" disabled={!!busy} onClick={() => setModal(null)}>
                Cancel
              </button>
              <button
                className="button primary"
                onClick={() => void extract()}
                disabled={!!busy || !paper || (mode === 'model' && (!health?.model_configured || !consent))}
              >
                <Sparkles size={15} />
                Propose knowledge
              </button>
            </div>
          </Modal>
        )}

        {modal === 'help' && (
          <Modal title="A scientific memory you can inspect" onClose={() => setModal(null)}>
            <div className="guide">
              <p>Axiom keeps the source, the normalized assertion, and your interpretation separate.</p>
              <ol>
                <li>
                  <strong>Import a paper.</strong> PDF text and location anchors are parsed locally. Scan-only
                  documents need external OCR first.
                </li>
                <li>
                  <strong>Propose knowledge.</strong> Offline mode suggests source sentences. Model mode
                  requires configuration and explicit transmission consent.
                </li>
                <li>
                  <strong>Review the source.</strong> Select a node, inspect its assumptions, and open its
                  cited passage in the Source reader.
                </li>
                <li>
                  <strong>Make the judgment explicit.</strong> Accept, reject, or correct each candidate.
                  Acceptance records review; it does not establish scientific truth.
                </li>
                <li>
                  <strong>Connect the ideas.</strong> Drag between handles on accepted nodes to propose a
                  typed, human-authored relationship with a rationale.
                </li>
              </ol>
              <div className="scientific-note">
                <ShieldCheck size={18} />
                <p>
                  Extraction fidelity, evidence quality, and scientific validity have independent assessments.
                  Hypotheses remain explicitly typed.
                </p>
              </div>
              <p className="subtle">
                The prototype has no research chatbot, cross-paper semantic matching, OCR, equation
                recognition, or automatic scientific verification.
              </p>
            </div>
          </Modal>
        )}

        {modal === 'edge' && (
          <LinkEditor
            key={editedEdge?.id ?? `${edgeDraft.source}:${edgeDraft.target}`}
            edge={editedEdge ?? undefined}
            graph={graph}
            initial={edgeDraft}
            nodes={
              paperId
                ? paperNodes
                : graph.nodes.filter(
                    (n) =>
                      n.document_id ===
                      (editedEdge?.document_id ??
                        graph.nodes.find((item) => item.id === edgeDraft.source)?.document_id ??
                        null),
                  )
            }
            onClose={() => setModal(null)}
            onChanged={reload}
          />
        )}

        {modal === 'deleted' && (
          <DeletedGraphItems documentId={paperId} onClose={() => setModal(null)} onChanged={reload} />
        )}

        {modal === 'delete-node' && selected && (
          <Modal
            title="Delete node from this graph?"
            onClose={() => {
              if (!busy) setModal(null);
            }}
          >
            <p className="modal-description">
              This hides the node and its{' '}
              {
                graph.edges.filter(
                  (e) => e.type !== 'reported_in' && (e.source === selected.id || e.target === selected.id),
                ).length
              }{' '}
              connected links. Its paper, source quotations and history are retained. You can restore it from
              Deleted items.
            </p>
            <div className="modal-footer">
              <button className="button" disabled={!!busy} onClick={() => setModal(null)}>
                Keep node
              </button>
              <button className="button danger" disabled={!!busy} onClick={() => void deleteNode()}>
                <Trash2 size={14} />
                Delete node
              </button>
            </div>
          </Modal>
        )}

        {modal === 'node' && (
          <Modal title="Create an assertion" onClose={() => setModal(null)}>
            <p className="modal-description">
              Add your own interpretation or hypothesis. Source provenance is left empty; no evidence is
              inferred.
            </p>
            <label className="field-label">
              Node type
              <select
                value={newNode.type}
                onChange={(e) =>
                  setNewNode((n) => ({
                    ...n,
                    type: e.target.value as Knowledge['type'],
                    interpretation: e.target.value === 'hypothesis' ? 'hypothesis' : 'human_interpretation',
                  }))
                }
              >
                {kinds.map((k) => (
                  <option key={k} value={k}>
                    {humanize(k)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field-label">
              Node name
              <input
                value={newName}
                maxLength={160}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. Main convergence result"
              />
            </label>
            <label className="field-label">
              Card summary
              <textarea
                rows={2}
                value={newSummary}
                maxLength={1200}
                onChange={(e) => setNewSummary(e.target.value)}
                placeholder="Optional short summary for the expanded card"
              />
            </label>
            <label className="field-label">
              Scientific statement
              <textarea
                rows={5}
                value={newNode.statement}
                onChange={(e) => setNewNode((n) => ({ ...n, statement: e.target.value }))}
                placeholder="One meaningful proposition, with its scope…"
              />
            </label>
            <MathPreview text={newNode.statement} />
            <label className="field-label">
              Conditions / scope
              <textarea
                rows={2}
                value={newNode.conditions}
                onChange={(e) => setNewNode((n) => ({ ...n, conditions: e.target.value }))}
              />
            </label>
            <div className="modal-footer">
              <button className="button" onClick={() => setModal(null)}>
                Cancel
              </button>
              <button
                className="button primary"
                disabled={!!busy || newNode.statement.trim().length < 3}
                onClick={() =>
                  void perform('Creating assertion', async () => {
                    const result = await api<{ id: string }>('/nodes', {
                      method: 'POST',
                      body: JSON.stringify({
                        document_id: paperId,
                        knowledge: newNode,
                        presentation: { name: newName, summary: newSummary, expected_graph_version: 0 },
                      }),
                    });
                    await reload();
                    setSelectedId(result.id);
                    setView('graph');
                    setModal(null);
                  })
                }
              >
                <Plus size={15} />
                Create assertion
              </button>
            </div>
          </Modal>
        )}

        {modal === 'backups' && <Backups onClose={() => setModal(null)} />}

        {modal === 'zotero' && (
          <ZoteroImporter
            projects={projects}
            projectId={projectId}
            onClose={() => setModal(null)}
            onImported={reload}
            onOpen={(id) => {
              const p = papers.find((item) => item.id === id);
              if (p) choosePaper(p);
            }}
          />
        )}

        {modal === 'project' && (
          <Modal
            title={editingProject ? 'Rename project' : 'Create a research project'}
            onClose={() => {
              if (!busy) setModal(null);
            }}
          >
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void saveProject();
              }}
            >
              <label className="field-label">
                Project name
                <input
                  required
                  value={projectDraft.name}
                  maxLength={120}
                  onChange={(e) => setProjectDraft((d) => ({ ...d, name: e.target.value }))}
                  placeholder="e.g. Quantum transport"
                />
              </label>
              <label className="field-label">
                Project description
                <textarea
                  rows={3}
                  maxLength={4000}
                  value={projectDraft.description}
                  onChange={(e) => setProjectDraft((d) => ({ ...d, description: e.target.value }))}
                />
              </label>
              <div className="modal-footer">
                <button type="button" className="button" disabled={!!busy} onClick={() => setModal(null)}>
                  Cancel
                </button>
                <button
                  type="submit"
                  className="button primary"
                  disabled={!!busy || !projectDraft.name.trim()}
                >
                  {editingProject ? 'Save project' : 'Create project'}
                </button>
              </div>
            </form>
          </Modal>
        )}

        {modal === 'membership' && (
          <Modal title="Organize paper by project" onClose={() => setModal(null)}>
            <p className="modal-description">{papers.find((p) => p.id === membershipPaperId)?.title}</p>
            <p className="subtle">
              Select every project where this paper belongs. Removing it from a project keeps its PDF and
              knowledge graph.
            </p>
            <div className="project-memberships">
              {projects.map((p) => (
                <label key={p.id}>
                  <input
                    type="checkbox"
                    disabled={!!busy}
                    checked={p.document_ids.includes(membershipPaperId ?? '')}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      if (membershipPaperId)
                        void perform('Updating projects', () =>
                          assignPaper(membershipPaperId, checked, p.id),
                        );
                    }}
                  />
                  <span>
                    <strong>{p.name}</strong>
                    <small>{p.description || `${p.document_ids.length} papers`}</small>
                  </span>
                </label>
              ))}
            </div>
            <div className="modal-footer">
              <button className="button" onClick={() => editProject(null)}>
                <Plus size={14} />
                New project
              </button>
              <button className="button primary" onClick={() => setModal(null)}>
                Done
              </button>
            </div>
          </Modal>
        )}

        {citationSelection !== undefined && paper && (
          <CitationViewer
            paper={paper}
            papers={papers}
            citations={citations}
            labels={citationSelection}
            onClose={() => setCitationSelection(undefined)}
            onSource={openSource}
            onPaper={choosePaper}
            onChanged={refreshCitations}
          />
        )}

        {modal === 'runs' && (
          <Modal title="Current extraction" onClose={() => setModal(null)}>
            <p className="modal-description">
              The newest successful extraction supplies the graph proposals. Reviewed records and saved edits
              remain available after a new extraction.
            </p>
            <div className="runs-list">
              {runs.length ? (
                runs.map((r) => (
                  <article key={r.id}>
                    <div>
                      <strong>{r.mode === 'offline' ? 'Offline suggestions' : r.config.model}</strong>
                      <span className={`badge ${r.status === 'failed' ? 'hypothesis' : 'claim'}`}>
                        {r.status}
                      </span>
                    </div>
                    <p>
                      {r.config.passage_count} of {r.config.total_passages} parsed blocks ·{' '}
                      {humanize(r.config.coverage)}
                    </p>
                    {r.config.relationship_count !== undefined && (
                      <p>
                        {r.config.relationship_count} links
                        {r.config.source_tex?.edges_added !== undefined
                          ? ' · ' + r.config.source_tex.edges_added + ' added by TeX'
                          : r.config.use_tex_references === false
                            ? ' · TeX off'
                            : ''}
                      </p>
                    )}
                    {r.config.source_tex?.error && <p className="error-copy">{r.config.source_tex.error}</p>}
                    {r.error && <p className="error-copy">{r.error}</p>}
                    {r.output && (
                      <details>
                        <summary>Inspect raw output</summary>
                        <pre>{r.output}</pre>
                      </details>
                    )}
                  </article>
                ))
              ) : (
                <p className="subtle">No extraction runs for this paper yet.</p>
              )}
            </div>
          </Modal>
        )}
      </div>
    </CitationContext.Provider>
  );
}

function ArrowUpRightIcon() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
      <path d="M7 17 17 7M7 7h10v10" />
    </svg>
  );
}
