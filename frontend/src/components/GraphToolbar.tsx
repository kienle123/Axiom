import {
  ArrowDownToLine,
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  ChevronRight,
  Clock3,
  CloudUpload,
  Columns2,
  Network,
  Search,
  SlidersHorizontal,
  Sparkles,
  X,
} from 'lucide-react';
import type { BreadcrumbItem, GraphMode } from '../graphNavigation';
import type { View } from '../hooks/useWorkspace';
import { humanize, kinds, type Paper, type Project } from '../types';

type PaperTopBarProps = {
  currentProject: Project | null;
  paper: Paper;
  scopePapers: Paper[];
  view: View;
  paperPendingCount: number;
  busy: boolean;
  onBackToOverview: () => void;
  onSelectPaper: (paper: Paper) => void;
  onSwitchView: (next: 'graph' | 'reader' | 'review') => void;
  onOpenPalette: () => void;
  onOpenCitations: () => void;
  onOpenRuns: () => void;
  onOpenBackups: () => void;
  onOpenExtract: () => void;
};

export function PaperTopBar({
  currentProject,
  paper,
  scopePapers,
  view,
  paperPendingCount,
  busy,
  onBackToOverview,
  onSelectPaper,
  onSwitchView,
  onOpenPalette,
  onOpenCitations,
  onOpenRuns,
  onOpenBackups,
  onOpenExtract,
}: PaperTopBarProps) {
  return (
    <header className="topbar compact-topbar">
      <div className="compact-topbar-left">
        {currentProject && (
          <button type="button" className="text-button project-back-btn" onClick={onBackToOverview}>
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
            if (target) onSelectPaper(target);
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
              { key: 'reader', icon: BookOpen, label: 'Read' },
              { key: 'review', icon: CheckCircle2, label: 'Review' },
            ] as const
          ).map((t) => (
            <button
              key={t.key}
              className={view === t.key ? 'active' : ''}
              onClick={() => onSwitchView(t.key)}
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
        <button type="button" className="quick-jump-btn" aria-label="Quick jump" onClick={onOpenPalette}>
          <Search size={13} />
          <span>Quick jump…</span>
          <kbd>⌘K</kbd>
        </button>
        {paper.metadata.zotero_sources
          ?.filter((s) => /^zotero:\/\/select\//i.test(s.url))
          .map((s) => (
            <a className="text-button zotero-top-link" key={s.url + s.attachment_url} href={s.url}>
              Zotero
            </a>
          ))}
        <button className="icon-button" title="References" aria-label="References" onClick={onOpenCitations}>
          <BookOpen size={16} />
        </button>
        <button
          className="icon-button"
          title="Extraction run records"
          aria-label="Extraction run records"
          onClick={onOpenRuns}
        >
          <Clock3 size={16} />
        </button>
        <button className="icon-button" title="Backups" aria-label="Backups" onClick={onOpenBackups}>
          <CloudUpload size={16} />
        </button>
        <a className="icon-button" title="Export graph" aria-label="Export graph" href="/api/export" download>
          <ArrowDownToLine size={16} />
        </a>
        <button className="button primary compact-extract-btn" disabled={busy} onClick={onOpenExtract}>
          <Sparkles size={14} />
          <span>Extract</span>
        </button>
      </div>
    </header>
  );
}

type ContextStripProps = {
  canGoBack: boolean;
  onBack: () => void;
  trail: BreadcrumbItem[];
  onSelectCrumb: (crumb: BreadcrumbItem, index: number) => void;
  tracing: boolean;
  graphMode: GraphMode;
  view: View;
  hasPaperNodes: boolean;
  hasPaper: boolean;
  query: string;
  kind: string;
  status: string;
  showProvenance: boolean;
  splitPdf: boolean;
  gapsOpen?: boolean;
  briefOpen?: boolean;
  resumeAvailable?: boolean;
  onQueryChange: (value: string) => void;
  onKindChange: (value: string) => void;
  onChipSelect: (chip: 'all' | 'pending' | 'results' | 'proofs') => void;
  onShowProvenanceChange: (checked: boolean) => void;
  onToggleSplitPdf: () => void;
  onToggleGaps?: () => void;
  onToggleBrief?: () => void;
  onBackToGraph?: () => void;
  onResumeInvestigation?: () => void;
};

export function ContextStrip({
  canGoBack,
  onBack,
  trail,
  onSelectCrumb,
  tracing,
  graphMode,
  view,
  hasPaperNodes,
  hasPaper,
  query,
  kind,
  status,
  showProvenance,
  splitPdf,
  gapsOpen = false,
  briefOpen = false,
  resumeAvailable = false,
  onQueryChange,
  onKindChange,
  onChipSelect,
  onShowProvenanceChange,
  onToggleSplitPdf,
  onToggleGaps,
  onToggleBrief,
  onBackToGraph,
  onResumeInvestigation,
}: ContextStripProps) {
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

  return (
    <div className="context-strip">
      <div className="context-strip-left">
        <button type="button" className="context-back-btn" disabled={!canGoBack} onClick={onBack}>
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
                onClick={() => onSelectCrumb(crumb, index)}
              >
                {crumb.label}
              </button>
            </span>
          ))}
          {tracing && <span className="trace-pill">{humanize(graphMode)}</span>}
        </nav>
      </div>

      <div className="context-strip-right">
        {(view === 'graph' || view === 'review') && hasPaperNodes && (
          <>
            <label className="search-box compact-search">
              <Search size={14} />
              <input
                aria-label="Search knowledge"
                placeholder="Filter graph…"
                value={query}
                onChange={(e) => onQueryChange(e.target.value)}
              />
              {query && (
                <button className="icon-button" onClick={() => onQueryChange('')} aria-label="Clear search">
                  <X size={12} />
                </button>
              )}
            </label>
            <div className="quick-chips" role="group" aria-label="Quick filters">
              <button
                type="button"
                className={activeChip === 'all' ? 'active' : ''}
                onClick={() => onChipSelect('all')}
              >
                All
              </button>
              <button
                type="button"
                className={activeChip === 'pending' ? 'active' : ''}
                onClick={() => onChipSelect('pending')}
              >
                Unreviewed
              </button>
              <button
                type="button"
                className={activeChip === 'results' ? 'active' : ''}
                onClick={() => onChipSelect('results')}
              >
                Theorems &amp; Lemmas
              </button>
              <button
                type="button"
                className={activeChip === 'proofs' ? 'active' : ''}
                onClick={() => onChipSelect('proofs')}
              >
                Proofs
              </button>
            </div>
            <div className="filters compact-filters">
              <SlidersHorizontal size={13} />
              <select
                aria-label="Filter node type"
                value={kind}
                onChange={(e) => onKindChange(e.target.value)}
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
                  onChange={(e) => onShowProvenanceChange(e.target.checked)}
                />
                Sources
              </label>
            </div>
          </>
        )}
        {view === 'graph' && hasPaper && onToggleGaps && (
          <button
            type="button"
            className={`split-pdf-toggle ${gapsOpen ? 'active' : ''}`}
            aria-pressed={gapsOpen}
            onClick={onToggleGaps}
          >
            <Search size={14} />
            <span>Gaps</span>
          </button>
        )}
        {view === 'graph' && hasPaper && (
          <button
            type="button"
            className={`split-pdf-toggle ${splitPdf ? 'active' : ''}`}
            aria-pressed={splitPdf}
            onClick={onToggleSplitPdf}
          >
            <Columns2 size={14} />
            <span>Split PDF</span>
          </button>
        )}
        {view === 'reader' && hasPaper && onBackToGraph && (
          <button type="button" className="split-pdf-toggle" onClick={onBackToGraph}>
            <ArrowLeft size={14} />
            <span>Back to Graph</span>
          </button>
        )}
        {hasPaper && resumeAvailable && !briefOpen && onResumeInvestigation && (
          <button type="button" className="split-pdf-toggle" onClick={onResumeInvestigation}>
            <Clock3 size={14} />
            <span>Resume</span>
          </button>
        )}
        {(view === 'graph' || view === 'reader') && hasPaper && onToggleBrief && (
          <button
            type="button"
            className={`split-pdf-toggle ${briefOpen ? 'active' : ''}`}
            aria-pressed={briefOpen}
            onClick={onToggleBrief}
          >
            <Sparkles size={14} />
            <span>Paper Brief</span>
          </button>
        )}
      </div>
    </div>
  );
}
