import {
  ArrowRight,
  Beaker,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  FileText,
  FolderOpen,
  Layers3,
  Network,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Settings2,
  ShieldCheck,
} from 'lucide-react';
import type { View } from '../hooks/useWorkspace';
import type { Paper, Project } from '../types';

type WorkspaceSidebarProps = {
  sidebarCollapsed: boolean;
  onToggleSidebar: () => void;
  currentProject: Project | null;
  projectId: string | null;
  projects: Project[];
  papersCount: number;
  scopePapers: Paper[];
  paperId: string | null;
  view: View;
  totalPending: number;
  busy: boolean;
  onGoHome: () => void;
  onSetView: (view: View) => void;
  onShowPaperGraph: () => void;
  onChooseProject: (id: string | null) => void;
  onEditProject: (project: Project | null) => void;
  onChoosePaper: (paper: Paper) => void;
  onUploadClick: () => void;
  onOpenZotero: () => void;
  onOpenHelp: () => void;
  onOpenExtract: () => void;
};

export default function WorkspaceSidebar({
  sidebarCollapsed,
  onToggleSidebar,
  currentProject,
  projectId,
  projects,
  papersCount,
  scopePapers,
  paperId,
  view,
  totalPending,
  busy,
  onGoHome,
  onSetView,
  onShowPaperGraph,
  onChooseProject,
  onEditProject,
  onChoosePaper,
  onUploadClick,
  onOpenZotero,
  onOpenHelp,
  onOpenExtract,
}: WorkspaceSidebarProps) {
  return (
    <aside className="sidebar" aria-label="Workspace sidebar">
      <div className="sidebar-brand-row">
        <button className="brand" onClick={onGoHome} aria-label="Axiom home">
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
          onClick={onToggleSidebar}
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
            onClick={() => onEditProject(currentProject)}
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
          onClick={() => onSetView('overview')}
        >
          <Layers3 size={17} />
          <span>Project map</span>
          <ChevronRight size={13} />
        </button>
        <button
          className={view === 'graph' || view === 'reader' ? 'active' : ''}
          title="Paper graph"
          onClick={onShowPaperGraph}
        >
          <Network size={17} />
          <span>Paper graph</span>
          <ChevronRight size={13} />
        </button>
        <button
          className={view === 'library' ? 'active' : ''}
          title="Paper library"
          onClick={() => onSetView('library')}
        >
          <BookOpen size={17} />
          <span>Paper library</span>
          <span className="nav-count">{scopePapers.length}</span>
        </button>
        <button
          className={view === 'review' ? 'active' : ''}
          title="Review inbox"
          onClick={() => onSetView('review')}
        >
          <CheckCircle2 size={17} />
          <span>Review inbox</span>
          {totalPending > 0 && <span className="nav-count pending-count">{totalPending}</span>}
        </button>
      </nav>

      <div className="project-nav">
        <div className="library-heading">
          <span className="sidebar-section-label">PROJECTS</span>
          <button className="icon-button" onClick={() => onEditProject(null)} aria-label="Create project">
            <Plus size={15} />
          </button>
        </div>
        <button className={!projectId ? 'selected' : ''} onClick={() => onChooseProject(null)}>
          <FolderOpen size={14} />
          <span>All papers</span>
          <small>{papersCount}</small>
        </button>
        {projects.map((p) => (
          <button
            key={p.id}
            className={projectId === p.id ? 'selected' : ''}
            onClick={() => onChooseProject(p.id)}
          >
            <span className="project-dot">{p.name.slice(0, 1).toUpperCase()}</span>
            <span>{p.name}</span>
            <small>{p.document_ids.length}</small>
          </button>
        ))}
      </div>

      <div className="library-heading">
        <span className="sidebar-section-label">YOUR PAPERS</span>
        <button className="icon-button" onClick={onUploadClick} disabled={busy} aria-label="Import a paper">
          <Plus size={16} />
        </button>
      </div>
      <div className="paper-list">
        {scopePapers.length ? (
          scopePapers.map((p) => (
            <button
              key={p.id}
              className={`paper-item ${p.id === paperId ? 'selected' : ''}`}
              onClick={() => onChoosePaper(p)}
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
      <button className="import-button" onClick={onUploadClick} disabled={busy} title="Import PDF">
        <Plus size={16} />
        <span>Import a paper</span>
        <span className="import-tag">PDF</span>
      </button>
      <button className="import-button" onClick={onOpenZotero} disabled={busy} title="Import from Zotero">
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
        <button onClick={onOpenHelp} className="help-button">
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
          <button className="icon-button" aria-label="Model and extraction settings" onClick={onOpenExtract}>
            <Settings2 size={16} />
          </button>
        </div>
      </div>
    </aside>
  );
}
