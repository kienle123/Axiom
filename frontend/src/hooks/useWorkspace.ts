import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { graphForRun, type BreadcrumbItem, type GraphMode } from '../graphNavigation';
import type { Citation, Graph, Knowledge, Paper, Passage, Project, Run } from '../types';

export type View = 'graph' | 'reader' | 'review' | 'library' | 'overview' | 'analysis';
export type Health = { model_configured: boolean; model: string; endpoint: string };
export type ModalKind =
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
  | null;
export type NavigationPoint = {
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

export const ROOT_TRAIL: BreadcrumbItem[] = [{ id: null, label: 'Paper overview' }];
export const RESULT_TYPES = new Set(['theorem', 'lemma', 'proposition', 'corollary']);

export const emptyKnowledge: Knowledge = {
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

type UseWorkspaceOptions = {
  onInitialProject?: () => void;
  onPaperReset?: () => void;
  onPaperRemovedFromActiveProject?: () => void;
};

export function useWorkspace({
  onInitialProject,
  onPaperReset,
  onPaperRemovedFromActiveProject,
}: UseWorkspaceOptions = {}) {
  const [papers, setPapers] = useState<Paper[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState<string | null>(() => {
    try {
      return localStorage.getItem('axiom.project');
    } catch {
      return null;
    }
  });
  const [paperId, setPaperId] = useState<string | null>(null);
  const [graph, setGraph] = useState<Graph>({ nodes: [], edges: [] });
  const [passages, setPassages] = useState<Passage[]>([]);
  const [citations, setCitations] = useState<Citation[]>([]);
  const [runHistory, setRunHistory] = useState<{ paperId: string; runs: Run[] } | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const dataEpoch = useRef(0);
  const paperIdRef = useRef(paperId);
  paperIdRef.current = paperId;
  const projectIdRef = useRef(projectId);
  projectIdRef.current = projectId;
  const onInitialProjectRef = useRef(onInitialProject);
  onInitialProjectRef.current = onInitialProject;
  const onPaperResetRef = useRef(onPaperReset);
  onPaperResetRef.current = onPaperReset;
  const onPaperRemovedRef = useRef(onPaperRemovedFromActiveProject);
  onPaperRemovedRef.current = onPaperRemovedFromActiveProject;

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

  const refreshRuns = useCallback(async (id: string) => {
    const epoch = dataEpoch.current;
    const nextRuns = await api<Run[]>(`/documents/${id}/runs`);
    if (epoch === dataEpoch.current) setRunHistory({ paperId: id, runs: nextRuns });
  }, []);

  const refreshCitations = useCallback(async () => {
    const id = paperIdRef.current;
    if (id) setCitations(await api<Citation[]>(`/documents/${id}/citations`));
  }, []);

  const perform = useCallback(
    async (label: string, action: () => Promise<void>, propagate = false) => {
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
    },
    [busy],
  );

  useEffect(() => {
    reload()
      .then(({ ps, prs }) => {
        const savedProjectId = projectIdRef.current;
        if (savedProjectId && prs.some((p) => p.id === savedProjectId)) {
          onInitialProjectRef.current?.();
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
    onPaperResetRef.current?.();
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

  const paper = papers.find((p) => p.id === paperId) ?? null;
  const runs = runHistory?.paperId === paperId ? runHistory.runs : [];
  const activeRun = paperId ? runs.find((run) => run.status === 'complete') : undefined;
  const activeRunId = paperId ? activeRun?.id : null;
  const currentProject = projects.find((p) => p.id === projectId) ?? null;
  const scopePapers = useMemo(
    () => papers.filter((p) => !projectId || p.project_ids.includes(projectId)),
    [papers, projectId],
  );
  const scopedNodes = useMemo(
    () =>
      graph.nodes.filter(
        (n) => !projectId || (n.document_id && scopePapers.some((p) => p.id === n.document_id)),
      ),
    [graph.nodes, projectId, scopePapers],
  );
  const pending = useMemo(() => scopedNodes.filter((n) => n.candidate), [scopedNodes]);
  const totalPending = useMemo(() => scopePapers.reduce((sum, p) => sum + p.candidates, 0), [scopePapers]);
  const accepted = useMemo(
    () => scopedNodes.filter((n) => !n.candidate && n.type !== 'source'),
    [scopedNodes],
  );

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

  const assignPaper = useCallback(
    async (documentId: string, checked: boolean, targetProject = projectIdRef.current) => {
      if (!targetProject) throw new Error('Select a project first');
      await api(`/projects/${targetProject}/papers/${documentId}`, {
        method: checked ? 'PUT' : 'DELETE',
      });
      await reload();
      if (!checked && targetProject === projectIdRef.current && paperIdRef.current === documentId) {
        setPaperId(null);
        onPaperRemovedRef.current?.();
      }
    },
    [reload],
  );

  return {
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
  };
}
