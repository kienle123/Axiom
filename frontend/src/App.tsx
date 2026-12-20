import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDownToLine,
  ArrowRight,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  CircleDot,
  Clock3,
  CloudUpload,
  FileText,
  FolderOpen,
  GitBranch,
  Layers3,
  ListTree,
  LoaderCircle,
  Network,
  Plus,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import type { Connection } from '@xyflow/react';
import { api } from './api';
import KnowledgeGraph, { type GraphViewMemory } from './KnowledgeGraph';
import PaperOutline from './PaperOutline';
import { overviewIds, traceIds, updateTrail, type BreadcrumbItem, type GraphMode } from './graphNavigation';
import { nodeName } from './graphPresentation';
import Inspector from './Inspector';
import SourceReader from './SourceReader';
import { MathPreview } from './MathText';
import Modal from './Modal';
import ProjectOverview from './ProjectOverview';
import ZoteroImporter from './ZoteroImporter';
import OfflineAnalysis from './OfflineAnalysis';
import Backups from './Backups';
import LinkEditor from './LinkEditor';
import DeletedGraphItems from './DeletedGraphItems';
import QuickJumpPalette, { type PaletteCommand } from './QuickJumpPalette';
import { CitationContext, CitationViewer } from './Citations';
import WorkspaceSidebar from './components/WorkspaceSidebar';
import { ContextStrip, PaperTopBar } from './components/GraphToolbar';
import LibraryView from './components/LibraryView';
import PaperBrief from './components/PaperBrief';
import ReviewInbox from './components/ReviewInbox';
import ExtractModal, { type PaperStructureKind } from './components/ExtractModal';
import {
  emptyKnowledge,
  RESULT_TYPES,
  ROOT_TRAIL,
  useWorkspace,
  type ModalKind,
  type NavigationPoint,
  type View,
} from './hooks/useWorkspace';
import {
  humanize,
  kinds,
  type GraphEdge,
  type GraphNode,
  type Knowledge,
  type NodePresentation,
  type Paper,
  type PaperNotePayload,
  type PaperNotesResponse,
  type PaperReadingState,
  type PaperReadingStateResponse,
  type Passage,
  type Project,
  type ReadingReviewAxes,
  type SemanticReport,
  type SupportProposalResponse,
} from './types';

export default function App() {
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem('axiom.sidebar') === 'collapsed';
    } catch {
      return false;
    }
  });
  const [outlineOpen, setOutlineOpen] = useState(true);
  const [outlineAutoHidden, setOutlineAutoHidden] = useState(false);
  const [briefOpen, setBriefOpen] = useState(true);
  const [gapsOpen, setGapsOpen] = useState(false);
  const [splitPdf, setSplitPdf] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [trail, setTrail] = useState<BreadcrumbItem[]>(ROOT_TRAIL);

  const [editingProject, setEditingProject] = useState<Project | null>(null);
  const [projectDraft, setProjectDraft] = useState({ name: '', description: '' });
  const [membershipPaperId, setMembershipPaperId] = useState<string | null>(null);
  const [citationSelection, setCitationSelection] = useState<string[] | null | undefined>(undefined);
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
  const [modal, setModal] = useState<ModalKind>(null);
  const [paperKind, setPaperKind] = useState<PaperStructureKind>('auto');
  const [showProvenance, setShowProvenance] = useState(false);
  const [mode, setMode] = useState<'offline' | 'model'>('offline');
  const [reviewLimit, setReviewLimit] = useState(40);
  const [edgeReviewLimit, setEdgeReviewLimit] = useState(40);
  const [consent, setConsent] = useState(false);
  const [useTex, setUseTex] = useState(true);
  const [useSemantic, setUseSemantic] = useState(false);
  const [supportCache, setSupportCache] = useState<{
    paperId: string;
    report: SemanticReport | null;
  } | null>(null);
  const [supportLoading, setSupportLoading] = useState(false);
  const [readingState, setReadingState] = useState<PaperReadingStateResponse | null>(null);
  const [paperNotes, setPaperNotes] = useState<PaperNotesResponse | null>(null);
  const [paperCardSaving, setPaperCardSaving] = useState(false);
  const [activeQuestion, setActiveQuestion] = useState('');
  const [resumeDismissedPaperId, setResumeDismissedPaperId] = useState<string | null>(null);
  const hasUserNavigatedPaperRef = useRef(false);
  const readingSaveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latestReadingRef = useRef<{
    paperId: string | null;
    state: PaperReadingState;
  }>({ paperId: null, state: { active_question: '' } });
  const [edgeDraft, setEdgeDraft] = useState({ source: '', target: '' });
  const [editedEdge, setEditedEdge] = useState<GraphEdge | null>(null);
  const [newName, setNewName] = useState('');
  const [newSummary, setNewSummary] = useState('');
  const [newNode, setNewNode] = useState({ ...emptyKnowledge });
  const uploadRef = useRef<HTMLInputElement>(null);

  const resetNavigationForPaper = useCallback(() => {
    setCitationSelection(undefined);
    setSourceAnchor(null);
    setShowAll(false);
    setGraphMode('overview');
    setTraceRoot(null);
    setReaderPage(1);
    setNavigation([]);
    setTrail(ROOT_TRAIL);
    setGapsOpen(false);
    setOutlineAutoHidden(false);
  }, []);

  const handlePaperRemoved = useCallback(() => {
    setSelectedId(null);
    setView('overview');
  }, []);

  const {
    papers,
    projects,
    setProjects,
    projectId,
    setProjectId,
    paperId,
    setPaperId,
    graph,
    passages,
    citations,
    runs,
    activeRun,
    activeRunId,
    health,
    busy,
    error,
    setError,
    notice,
    setNotice,
    paper,
    currentProject,
    scopePapers,
    scopedNodes,
    pending,
    totalPending,
    accepted,
    paperGraph,
    paperNodes,
    reload,
    refreshPaperGraph,
    refreshRuns,
    refreshCitations,
    perform,
    assignPaper,
  } = useWorkspace({
    onInitialProject: () => setView('overview'),
    onPaperReset: resetNavigationForPaper,
    onPaperRemovedFromActiveProject: handlePaperRemoved,
  });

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

  const selected = paperNodes.find((n) => n.id === selectedId) ?? null;

  useEffect(() => {
    hasUserNavigatedPaperRef.current = false;
    if (readingSaveTimerRef.current) {
      clearTimeout(readingSaveTimerRef.current);
      readingSaveTimerRef.current = null;
    }
    setReadingState(null);
    setPaperNotes(null);
    setActiveQuestion('');
    setResumeDismissedPaperId(null);
    if (!paper?.id) return;
    let live = true;
    const currentPaperId = paper.id;
    api<PaperReadingStateResponse>(`/documents/${currentPaperId}/reading-state`)
      .then((res) => {
        if (!live) return;
        setReadingState(res);
        if (res.has_saved_state && res.state.active_question) {
          setActiveQuestion(res.state.active_question);
        }
      })
      .catch(() => {
        if (live) setReadingState(null);
      });
    api<PaperNotesResponse>(`/documents/${currentPaperId}/notes`)
      .then((res) => {
        if (live) setPaperNotes(res);
      })
      .catch(() => {
        if (live) setPaperNotes(null);
      });
    return () => {
      live = false;
      if (readingSaveTimerRef.current) {
        clearTimeout(readingSaveTimerRef.current);
        readingSaveTimerRef.current = null;
      }
    };
  }, [paper?.id]);

  useEffect(() => {
    latestReadingRef.current = {
      paperId: paper?.id ?? null,
      state: {
        selected_node_id: selectedId,
        route_id: splitPdf ? 'split' : view === 'reader' ? 'reader' : 'graph',
        dependency_direction:
          graphMode === 'prerequisites'
            ? 'upstream'
            : graphMode === 'consequences'
              ? 'downstream'
              : graphMode === 'neighborhood'
                ? 'both'
                : null,
        dependency_path: traceRoot ? [traceRoot] : [],
        layout_mode: graphMode,
        expanded_steps: [],
        pdf_page: readerPage >= 1 ? readerPage : 1,
        active_question: activeQuestion,
      },
    };
  }, [paper?.id, selectedId, splitPdf, view, graphMode, traceRoot, readerPage, activeQuestion]);

  const scheduleReadingSave = useCallback((override?: Partial<PaperReadingState>) => {
    hasUserNavigatedPaperRef.current = true;
    const targetPaperId = latestReadingRef.current.paperId;
    if (!targetPaperId) return;
    setResumeDismissedPaperId(targetPaperId);
    if (readingSaveTimerRef.current) clearTimeout(readingSaveTimerRef.current);
    readingSaveTimerRef.current = setTimeout(() => {
      const current = latestReadingRef.current;
      if (!current.paperId || current.paperId !== targetPaperId) return;
      const merged: PaperReadingState = { ...current.state, ...override };
      void api<PaperReadingStateResponse>(`/documents/${targetPaperId}/reading-state`, {
        method: 'PUT',
        body: JSON.stringify({ state: merged }),
      })
        .then((saved) => {
          setReadingState((prev) => (prev && prev.document_id !== targetPaperId ? prev : saved));
        })
        .catch(() => {
          // Best-effort reading position persistence.
        });
    }, 500);
  }, []);

  const activeSemantic = activeRun?.config.semantic;
  useEffect(() => {
    if (!paper || activeSemantic?.status === 'complete') {
      setSupportLoading(false);
      return;
    }
    const needsSupport =
      (view === 'graph' && gapsOpen) ||
      view === 'analysis' ||
      Boolean(selected && selected.type !== 'source');
    if (!needsSupport || supportCache?.paperId === paper.id) return;
    let live = true;
    setSupportLoading(true);
    api<SemanticReport>(`/documents/${paper.id}/analysis/support`)
      .then((report) => {
        if (live) setSupportCache({ paperId: paper.id, report });
      })
      .catch(() => {
        if (live) setSupportCache({ paperId: paper.id, report: null });
      })
      .finally(() => {
        if (live) setSupportLoading(false);
      });
    return () => {
      live = false;
    };
  }, [paper, view, gapsOpen, selected, activeSemantic, supportCache]);

  const effectiveSupportReport =
    activeSemantic?.status === 'complete'
      ? activeSemantic
      : supportCache && paper && supportCache.paperId === paper.id
        ? (supportCache.report ?? activeSemantic)
        : activeSemantic;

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
        ? overviewIds(paperGraph, 24)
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
    const limit = scope ? ns.length : showAll ? ns.length : 250;
    let visible = ns.slice(0, limit);
    if (!scope && !showAll && ns.length > limit) {
      const visibleIds = new Set(visible.map((n) => n.id));
      const allowedIds = new Set(ns.map((n) => n.id));
      const formalTargets: GraphNode[] = [];
      for (const e of paperGraph.edges) {
        if (e.type !== 'derived_from') continue;
        if (visibleIds.has(e.source) && !visibleIds.has(e.target) && allowedIds.has(e.target)) {
          const targetNode = ns.find((n) => n.id === e.target);
          if (targetNode) {
            formalTargets.push(targetNode);
            visibleIds.add(targetNode.id);
          }
        }
      }
      if (formalTargets.length) {
        visible = [...visible, ...formalTargets];
      }
    }
    if (selected && ns.some((n) => n.id === selected.id) && !visible.some((n) => n.id === selected.id)) {
      visible = [...visible.slice(0, limit - 1), selected];
    }
    const ids = new Set(visible.map((n) => n.id));
    return {
      nodes: visible,
      edges: paperGraph.edges.filter((e) => ids.has(e.source) && ids.has(e.target)),
    };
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
    scheduleReadingSave({ selected_node_id: node.id });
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
    scheduleReadingSave({
      selected_node_id: node.id,
      layout_mode: 'neighborhood',
      dependency_direction: 'both',
      dependency_path: [node.id],
    });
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
    scheduleReadingSave({
      route_id: splitPdf ? 'split' : 'graph',
      layout_mode: nextMode,
      dependency_path: [],
    });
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
    scheduleReadingSave({
      selected_node_id: selected.id,
      layout_mode: direction,
      dependency_direction:
        direction === 'prerequisites' ? 'upstream' : direction === 'consequences' ? 'downstream' : 'both',
      dependency_path: [selected.id],
    });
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
      if (typeof window !== 'undefined' && window.innerWidth <= 1360) {
        if (outlineOpen) {
          setOutlineOpen(false);
          setOutlineAutoHidden(true);
        }
        if (!sidebarCollapsed) setSidebarCollapsed(true);
      }
      setGapsOpen(false);
      setSplitPdf(true);
    } else {
      setView('reader');
    }
    scheduleReadingSave({
      selected_node_id: matched?.id ?? null,
      pdf_page: p?.page ?? readerPage,
      route_id: view === 'graph' ? 'split' : 'reader',
    });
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
        if (typeof window !== 'undefined' && window.innerWidth <= 1360) {
          if (outlineOpen) {
            setOutlineOpen(false);
            setOutlineAutoHidden(true);
          }
          if (!sidebarCollapsed) setSidebarCollapsed(true);
        }
        if (selected) syncReaderToNode(selected);
        setGapsOpen(false);
        if (view !== 'graph') setView('graph');
      } else if (outlineAutoHidden) {
        setOutlineOpen(true);
        setOutlineAutoHidden(false);
      }
      scheduleReadingSave({ route_id: next ? 'split' : 'graph' });
      return next;
    });
  }

  function resumeInvestigation() {
    if (!paper || !readingState?.has_saved_state) return;
    const saved = readingState.state;
    setResumeDismissedPaperId(paper.id);
    setGapsOpen(false);
    if (saved.pdf_page && saved.pdf_page >= 1) {
      setReaderPage(Math.min(saved.pdf_page, paper.pages));
    }
    if (saved.active_question) {
      setActiveQuestion(saved.active_question);
    }
    const validModes: GraphMode[] = ['overview', 'all', 'prerequisites', 'consequences', 'neighborhood'];
    const targetMode =
      saved.layout_mode && validModes.includes(saved.layout_mode as GraphMode)
        ? (saved.layout_mode as GraphMode)
        : 'overview';
    if (saved.route_id === 'reader') {
      setSplitPdf(false);
      setView('reader');
    } else if (saved.route_id === 'split') {
      setView('graph');
      setSplitPdf(true);
    } else {
      setSplitPdf(false);
      setView('graph');
    }
    if (saved.selected_node_id) {
      const target = paperNodes.find((n) => n.id === saved.selected_node_id);
      if (target) {
        setSelectedId(target.id);
        setGraphMode(targetMode);
        setTraceRoot(
          saved.dependency_path?.[0] && paperNodes.some((n) => n.id === saved.dependency_path?.[0])
            ? saved.dependency_path[0]
            : targetMode !== 'overview' && targetMode !== 'all'
              ? target.id
              : null,
        );
        setTrail(updateTrail(ROOT_TRAIL, { id: target.id, label: nodeName(target, paperGraph) }));
        if (saved.route_id === 'split' || saved.route_id === 'reader') {
          syncReaderToNode(target);
        }
        setNotice(`Resumed investigation at ${nodeName(target, paperGraph)}.`);
      } else {
        setSelectedId(null);
        setGraphMode('overview');
        setTraceRoot(null);
        if (saved.pdf_page) {
          setReaderPage(Math.min(saved.pdf_page, paper.pages));
          setView('reader');
        }
        setNotice(
          'Your previously selected item is no longer present after re-extraction. Restored your last PDF page; personal notes were preserved.',
        );
      }
    } else {
      setSelectedId(null);
      setGraphMode(targetMode);
      setTraceRoot(null);
      setNotice(`Resumed reading at p. ${saved.pdf_page ?? 1}.`);
    }
  }

  async function savePaperCard(payload: PaperNotePayload) {
    if (!paper) return;
    setPaperCardSaving(true);
    try {
      const saved = await api<{
        id: string;
        document_id: string;
        entity_id: string | null;
        kind: 'paper_card';
        payload: PaperNotePayload;
        version: number;
        created_at: string;
        updated_at: string;
      }>(`/documents/${paper.id}/notes/paper-card`, {
        method: 'PUT',
        body: JSON.stringify({ payload }),
      });
      setPaperNotes((prev) => ({
        document_id: paper.id,
        paper_card: saved,
        node_takeaways: prev?.node_takeaways ?? {},
        selection_notes: prev?.selection_notes ?? [],
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setPaperCardSaving(false);
    }
  }

  async function saveNodeTakeaway(text: string) {
    if (!paper || !selected) return;
    try {
      const saved = await api<{
        id: string;
        document_id: string;
        entity_id: string | null;
        kind: 'node_takeaway';
        payload: PaperNotePayload;
        version: number;
        created_at: string;
        updated_at: string;
      }>(`/documents/${paper.id}/notes/nodes/${selected.id}`, {
        method: 'PUT',
        body: JSON.stringify({ payload: { takeaway: text } }),
      });
      setPaperNotes((prev) => ({
        document_id: paper.id,
        paper_card: prev?.paper_card ?? null,
        node_takeaways: {
          ...(prev?.node_takeaways ?? {}),
          [selected.id]: saved,
        },
        selection_notes: prev?.selection_notes ?? [],
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }

  async function updateReadingReview(patch: Partial<ReadingReviewAxes>) {
    if (!selected || selected.type === 'source') return;
    await perform(
      'Saving reading review',
      async () => {
        await api(`/nodes/${selected.id}/reading-review`, {
          method: 'PATCH',
          body: JSON.stringify(patch),
        });
        await refreshPaperGraph(selected.document_id ?? paper?.id ?? null);
      },
      true,
    );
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
      await reload();
      await refreshRuns(paper.id);
      setSupportCache(null);
      setModal(null);
      setView('graph');
      setGraphMode('overview');
      setTraceRoot(null);
      setNavigation([]);
      setTrail(ROOT_TRAIL);
      setSelectedId(null);
      setBriefOpen(true);
      setGapsOpen(false);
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
      if (action === 'reject') {
        setSelectedId(paperNodes.find((n) => n.candidate && n.id !== selected.id)?.id ?? null);
      }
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

  function proposeLinkFromPassages(sourcePassageId: string, targetPassageId: string) {
    const findNodeForPassage = (passageId: string) =>
      paperNodes.find((n) => n.type !== 'source' && n.anchors.some((a) => a.passage_id === passageId)) ??
      null;
    const sourceNode = findNodeForPassage(sourcePassageId);
    const targetNode = findNodeForPassage(targetPassageId);
    if (sourceNode && targetNode && sourceNode.id !== targetNode.id) {
      setEditedEdge(null);
      setEdgeDraft({ source: sourceNode.id, target: targetNode.id });
      setModal('edge');
      return;
    }
    openSource(targetPassageId);
    setNotice(
      sourceNode && targetNode
        ? 'Both passages resolve to the same node; inspect the source passage to confirm.'
        : 'Both passages need graph nodes before linking; opened the matched passage in Source.',
    );
  }

  async function proposeTopSupportLinks(sourceNodeId?: string) {
    if (!paper) return;
    await perform('Proposing support links', async () => {
      const res = await api<SupportProposalResponse>(`/documents/${paper.id}/analysis/support/propose`, {
        method: 'POST',
        body: JSON.stringify({ source_node_id: sourceNodeId ?? null }),
      });
      await reload();
      const skippedNote = res.skipped ? ` (${res.skipped} already linked or cyclic skipped)` : '';
      setNotice(
        res.proposed
          ? `Proposed ${res.proposed} pending support ${res.proposed === 1 ? 'link' : 'links'} for review.${skippedNote}`
          : `No new support links proposed.${skippedNote}`,
      );
    });
  }

  function openExtractModal() {
    setConsent(false);
    setModal('extract');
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
  const tracing = ['prerequisites', 'consequences', 'neighborhood'].includes(graphMode) && !!traceRoot;
  const reviewNodes = filtered.filter((n) => n.candidate);
  const reviewEdges = paperGraph.edges.filter((e) => e.candidate && !e.structural);
  const paperPendingCount = paperNodes.filter((n) => n.candidate).length;
  const canAddLink = paperNodes.filter((n) => n.type !== 'source').length >= 2;

  useEffect(() => {
    setReviewLimit(40);
    setEdgeReviewLimit(40);
  }, [paperId, projectId, activeRunId, query, kind, status]);

  const actionsRef = useRef({
    graphOverview,
    collapseNodes,
    toggleSplitPdf,
    toggleSidebar,
    openNewNodeModal,
    openNewEdgeModal,
    openExtractModal,
    resumeInvestigation,
  });
  actionsRef.current = {
    graphOverview,
    collapseNodes,
    toggleSplitPdf,
    toggleSidebar,
    openNewNodeModal,
    openNewEdgeModal,
    openExtractModal,
    resumeInvestigation,
  };

  const resumeAvailable = Boolean(
    paper &&
    readingState?.has_saved_state &&
    readingState.document_id === paper.id &&
    resumeDismissedPaperId !== paper.id,
  );

  const resumeSummary = useMemo(() => {
    if (!readingState?.has_saved_state) return '';
    const saved = readingState.state;
    const parts: string[] = [];
    if (saved.selected_node_id) {
      const target = paperNodes.find((n) => n.id === saved.selected_node_id);
      parts.push(target ? nodeName(target, paperGraph) : 'Removed item (page preserved)');
    }
    if (saved.pdf_page) parts.push(`p. ${saved.pdf_page}`);
    if (saved.route_id === 'split') parts.push('Split PDF');
    else if (saved.route_id === 'reader') parts.push('Read');
    return parts.join(' · ');
  }, [readingState, paperNodes, paperGraph]);

  const paletteCommands = useMemo<PaletteCommand[]>(() => {
    const cmds: PaletteCommand[] = [
      ...(resumeAvailable
        ? [
            {
              id: 'resume',
              label: 'Resume investigation',
              group: 'Workspace',
              run: () => actionsRef.current.resumeInvestigation(),
            },
          ]
        : []),
      {
        id: 'overview',
        label: 'Show Paper overview',
        group: 'Graph view',
        run: () => actionsRef.current.graphOverview('overview'),
      },
      {
        id: 'all',
        label: 'Show All nodes',
        group: 'Graph view',
        run: () => actionsRef.current.graphOverview('all'),
      },
      {
        id: 'collapse',
        label: 'Collapse all cards to compact markers',
        group: 'Density',
        run: () => void actionsRef.current.collapseNodes(true),
      },
      {
        id: 'expand',
        label: 'Expand all cards',
        group: 'Density',
        run: () => void actionsRef.current.collapseNodes(false),
      },
      {
        id: 'split',
        label: splitPdf ? 'Close Split PDF peek' : 'Open Split PDF peek',
        group: 'Reader',
        run: () => actionsRef.current.toggleSplitPdf(),
      },
      {
        id: 'rail',
        label: sidebarCollapsed ? 'Expand global sidebar' : 'Collapse sidebar to icon rail',
        group: 'Workspace',
        run: () => actionsRef.current.toggleSidebar(),
      },
      {
        id: 'outline',
        label: outlineOpen ? 'Hide paper outline' : 'Show paper outline',
        group: 'Workspace',
        run: () => setOutlineOpen((v) => !v),
      },
      {
        id: 'brief',
        label: 'Show Paper Brief',
        group: 'Workspace',
        run: () => {
          setSelectedId(null);
          setBriefOpen(true);
        },
      },
      {
        id: 'gaps',
        label: gapsOpen ? 'Close Gaps overlay' : 'Inspect Gaps & scattered support',
        group: 'Graph view',
        run: () => {
          setView('graph');
          setGapsOpen((v) => !v);
        },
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
      {
        id: 'add-node',
        label: 'Add manual node',
        group: 'Edit',
        run: () => actionsRef.current.openNewNodeModal(),
      },
      { id: 'deleted', label: 'View deleted graph items', group: 'Edit', run: () => setModal('deleted') },
      {
        id: 'extract',
        label: 'Extract knowledge from paper',
        group: 'Extraction',
        run: () => actionsRef.current.openExtractModal(),
      },
    ];
    if (canAddLink) {
      cmds.push({
        id: 'add-link',
        label: 'Add link between nodes',
        group: 'Edit',
        run: () => actionsRef.current.openNewEdgeModal(),
      });
    }
    return cmds;
  }, [splitPdf, sidebarCollapsed, outlineOpen, gapsOpen, canAddLink, resumeAvailable]);

  const showSplitPane = view === 'graph' && splitPdf && !!paper && !gapsOpen;
  const showPaperBrief = Boolean(
    paper &&
    !selected &&
    briefOpen &&
    !gapsOpen &&
    view !== 'library' &&
    view !== 'overview' &&
    view !== 'review' &&
    !(view === 'reader' && sourceAnchor),
  );
  const hasActiveFilter = Boolean(query.trim() || kind !== 'all' || status !== 'all');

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

        <WorkspaceSidebar
          sidebarCollapsed={sidebarCollapsed}
          onToggleSidebar={toggleSidebar}
          currentProject={currentProject}
          projectId={projectId}
          projects={projects}
          papersCount={papers.length}
          scopePapers={scopePapers}
          paperId={paperId}
          view={view}
          totalPending={totalPending}
          busy={!!busy}
          onGoHome={() => {
            setView(projectId ? 'overview' : 'library');
            setSelectedId(null);
          }}
          onSetView={setView}
          onShowPaperGraph={showPaperGraph}
          onChooseProject={chooseProject}
          onEditProject={editProject}
          onChoosePaper={choosePaper}
          onUploadClick={() => uploadRef.current?.click()}
          onOpenZotero={() => setModal('zotero')}
          onOpenHelp={() => setModal('help')}
          onOpenExtract={() => setModal('extract')}
        />

        <div className="main-shell">
          {inPaperWorkspace && paper ? (
            <PaperTopBar
              currentProject={currentProject}
              paper={paper}
              scopePapers={scopePapers}
              view={view}
              paperPendingCount={paperPendingCount}
              busy={!!busy}
              onBackToOverview={() => setView('overview')}
              onSelectPaper={choosePaper}
              onSwitchView={(next) => {
                if (view !== next) rememberNavigation();
                setGapsOpen(false);
                setView(next);
                if (next === 'graph' || next === 'reader') {
                  scheduleReadingSave({
                    route_id: next === 'reader' ? 'reader' : splitPdf ? 'split' : 'graph',
                  });
                }
              }}
              onOpenPalette={() => setPaletteOpen(true)}
              onOpenCitations={() => setCitationSelection(null)}
              onOpenRuns={() => setModal('runs')}
              onOpenBackups={() => setModal('backups')}
              onOpenExtract={openExtractModal}
            />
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
                      else openExtractModal();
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
                              { key: 'graph', icon: Network, label: 'Graph' },
                              { key: 'reader', icon: BookOpen, label: 'Read' },
                              { key: 'review', icon: CheckCircle2, label: 'Review' },
                            ] as const
                          ).map((t) => (
                            <button
                              key={t.key}
                              className={view === t.key ? 'active' : ''}
                              disabled={t.key === 'reader' && !paper}
                              onClick={() => {
                                if (view !== t.key) rememberNavigation();
                                setGapsOpen(false);
                                setView(t.key);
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
                    <ContextStrip
                      canGoBack={navigation.length > 0}
                      onBack={back}
                      trail={trail}
                      onSelectCrumb={(crumb, index) => {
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
                      tracing={tracing}
                      graphMode={graphMode}
                      view={view}
                      hasPaperNodes={paperNodes.length > 0}
                      hasPaper={!!paper}
                      query={query}
                      kind={kind}
                      status={status}
                      showProvenance={showProvenance}
                      splitPdf={splitPdf}
                      gapsOpen={gapsOpen}
                      briefOpen={showPaperBrief}
                      resumeAvailable={resumeAvailable}
                      onQueryChange={(value) => {
                        setQuery(value);
                        if (value) setGraphMode('all');
                      }}
                      onKindChange={(value) => {
                        setKind(value);
                        setGraphMode('all');
                      }}
                      onChipSelect={(chip) => {
                        if (chip === 'all') {
                          setKind('all');
                          setStatus('all');
                        } else if (chip === 'pending') {
                          setStatus('pending');
                          setKind('all');
                          setGraphMode('all');
                        } else if (chip === 'results') {
                          setKind('theorems_lemmas');
                          setStatus('all');
                          setGraphMode('all');
                        } else if (chip === 'proofs') {
                          setKind('proof');
                          setStatus('all');
                          setGraphMode('all');
                        }
                      }}
                      onShowProvenanceChange={setShowProvenance}
                      onToggleSplitPdf={toggleSplitPdf}
                      onToggleGaps={() => {
                        setGapsOpen((v) => !v);
                        if (view !== 'graph') setView('graph');
                      }}
                      onToggleBrief={() => {
                        if (selected) {
                          setSelectedId(null);
                          setBriefOpen(true);
                        } else {
                          setBriefOpen((v) => !v);
                        }
                      }}
                      onBackToGraph={() => {
                        rememberNavigation();
                        setView('graph');
                        scheduleReadingSave({ route_id: splitPdf ? 'split' : 'graph' });
                      }}
                      onResumeInvestigation={resumeInvestigation}
                    />
                  )}

                  <div
                    className={`workspace-body ${
                      (selected && view !== 'library' && view !== 'analysis') ||
                      showPaperBrief ||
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
                        <LibraryView
                          currentProject={currentProject}
                          scopePapers={scopePapers}
                          projects={projects}
                          busy={!!busy}
                          onOpenZotero={() => setModal('zotero')}
                          onUploadClick={() => uploadRef.current?.click()}
                          onChoosePaper={choosePaper}
                          onEditMembership={(id) => {
                            setMembershipPaperId(id);
                            setModal('membership');
                          }}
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
                            scheduleReadingSave({ pdf_page: page, route_id: 'reader' });
                          }}
                          onPassage={(passage) => openSource(passage.id)}
                        />
                      ) : paper && !paperNodes.length && view === 'graph' ? (
                        <div className="empty-workspace">
                          <span className="eyebrow">FIRST READ · UNEXTRACTED PAPER</span>
                          <h2>{paper.title}</h2>
                          <p>
                            Read the PDF directly right now, or run <strong>Extract knowledge</strong> to
                            propose statements, assumptions, and dependency links for inspection in the graph.
                            Nothing is marked verified automatically.
                          </p>
                          <div>
                            <button
                              type="button"
                              className="button primary"
                              onClick={openExtractModal}
                              disabled={!!busy}
                            >
                              <Sparkles size={15} />
                              Extract knowledge
                            </button>
                            <button
                              type="button"
                              className="button"
                              onClick={() => setView('reader')}
                              disabled={!!busy}
                            >
                              <BookOpen size={15} />
                              Read PDF
                            </button>
                          </div>
                          <span className="empty-footnote">
                            <ShieldCheck size={13} />
                            Local storage · Explicit review · Preserved provenance
                          </span>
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
                      ) : ((gapsOpen && view === 'graph') || view === 'analysis') && paper ? (
                        <div className="gaps-overlay-wrap">
                          <div className="gaps-overlay-bar">
                            <span>
                              <strong>Scattered support &amp; gaps</strong> · Provisional candidates only
                            </span>
                            <button
                              type="button"
                              className="button"
                              onClick={() => {
                                setGapsOpen(false);
                                if (view === 'analysis') setView('graph');
                              }}
                            >
                              Back to Graph
                            </button>
                          </div>
                          <OfflineAnalysis
                            onChanged={reload}
                            key={paper.id}
                            documentId={paper.id}
                            onSource={openSource}
                            onProposeLink={proposeLinkFromPassages}
                            onProposeTopLinks={() => void proposeTopSupportLinks()}
                            proposing={!!busy}
                            semantic={activeRun?.config.semantic}
                            supportReport={effectiveSupportReport}
                            supportLoading={supportLoading}
                          />
                        </div>
                      ) : view === 'review' ? (
                        <ReviewInbox
                          reviewNodes={reviewNodes}
                          reviewEdges={reviewEdges}
                          allNodes={graph.nodes}
                          hasAnyCandidates={paperNodes.some((n) => n.candidate)}
                          selectedId={selectedId}
                          reviewLimit={reviewLimit}
                          edgeReviewLimit={edgeReviewLimit}
                          semantic={activeRun?.config.semantic}
                          busy={!!busy}
                          onSelectNode={setSelectedId}
                          onSource={openSource}
                          onProposeLink={proposeLinkFromPassages}
                          onReviewEdge={reviewRelationship}
                          onShowMoreNodes={() => setReviewLimit((n) => n + 40)}
                          onShowMoreEdges={() => setEdgeReviewLimit((n) => n + 40)}
                        />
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
                              paperKind={activeRun?.config.paper_kind}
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
                              <p>
                                {hasActiveFilter
                                  ? 'Try another term or clear the filters.'
                                  : 'Switch graph scope or open Paper Brief to review extracted items.'}
                              </p>
                              {hasActiveFilter && (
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
                              )}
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
                            scheduleReadingSave({ pdf_page: page, route_id: 'split' });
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
                        onBackToBrief={() => {
                          setSelectedId(null);
                          setBriefOpen(true);
                        }}
                        onInspectGaps={() => {
                          setSelectedId(null);
                          setView('graph');
                          setGapsOpen(true);
                        }}
                        onSave={save}
                        onReview={review}
                        onSource={openSource}
                        supportReport={effectiveSupportReport}
                        supportLoading={supportLoading}
                        onProposeLink={proposeLinkFromPassages}
                        onProposeSupportLinks={(nodeId) => void proposeTopSupportLinks(nodeId)}
                        nodeTakeaway={paperNotes?.node_takeaways[selected.id]?.payload.takeaway ?? ''}
                        onSaveNodeTakeaway={saveNodeTakeaway}
                        onUpdateReadingReview={updateReadingReview}
                      />
                    )}

                    {showPaperBrief && paper && (
                      <PaperBrief
                        paper={paper}
                        graph={paperGraph}
                        passages={passages}
                        pendingCount={paperPendingCount}
                        gapsOpen={gapsOpen}
                        resumeAvailable={resumeAvailable}
                        resumeSummary={resumeSummary}
                        onResumeInvestigation={resumeInvestigation}
                        paperCard={paperNotes?.paper_card?.payload ?? null}
                        paperCardSaving={paperCardSaving}
                        paperCardSavedAt={paperNotes?.paper_card?.updated_at ?? null}
                        onSavePaperCard={savePaperCard}
                        activeQuestion={activeQuestion}
                        onActiveQuestionChange={(value) => {
                          setActiveQuestion(value);
                          scheduleReadingSave({ active_question: value });
                        }}
                        onJumpToPage={(targetPage) => {
                          setReaderPage(Math.min(targetPage, paper.pages));
                          setView('reader');
                          scheduleReadingSave({ pdf_page: targetPage, route_id: 'reader' });
                        }}
                        onSelectNode={(n) => {
                          selectKnowledge(n);
                          if (view === 'reader') setView('graph');
                        }}
                        onOpenReview={() => {
                          rememberNavigation();
                          setView('review');
                        }}
                        onOpenReader={() => {
                          rememberNavigation();
                          setView('reader');
                        }}
                        onToggleGaps={() => {
                          setView('graph');
                          setGapsOpen((v) => !v);
                        }}
                        onClose={() => setBriefOpen(false)}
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
          <ExtractModal
            paper={paper}
            health={health}
            busy={!!busy}
            mode={mode}
            paperKind={paperKind}
            consent={consent}
            useTex={useTex}
            useSemantic={useSemantic}
            onModeChange={setMode}
            onPaperKindChange={setPaperKind}
            onConsentChange={setConsent}
            onUseTexChange={setUseTex}
            onUseSemanticChange={setUseSemantic}
            onReload={reload}
            onExtract={() => void extract()}
            onClose={() => setModal(null)}
          />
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
