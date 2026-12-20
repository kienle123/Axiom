import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  Clipboard,
  Clock3,
  History,
  Save,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import { CitedText } from '../Citations';
import { MathFormula, MathText } from '../MathText';
import { buildPaperBrief, nodeFirstPage } from '../argumentProjection';
import { nodeName } from '../graphPresentation';
import {
  buildTimedRecap,
  EMPTY_PAPER_NOTE_PAYLOAD,
  hasNoteContent,
  MEMORY_PROMPTS,
  normalizeNotePayload,
  type RecapBudget,
} from '../readingMemory';
import {
  humanize,
  type Graph,
  type GraphNode,
  type Paper,
  type PaperNotePayload,
  type Passage,
} from '../types';

type BriefScratch = {
  takeaway: string;
  question: string;
};

function readScratch(paperId: string): BriefScratch {
  try {
    const raw = localStorage.getItem(`axiom.brief.${paperId}`);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<BriefScratch>;
      return {
        takeaway: typeof parsed.takeaway === 'string' ? parsed.takeaway : '',
        question: typeof parsed.question === 'string' ? parsed.question : '',
      };
    }
  } catch {
    // Ignore localStorage failures in restricted environments.
  }
  return { takeaway: '', question: '' };
}

function writeScratch(paperId: string, scratch: BriefScratch) {
  try {
    localStorage.setItem(`axiom.brief.${paperId}`, JSON.stringify(scratch));
  } catch {
    // Ignore localStorage failures in restricted environments.
  }
}

export default function PaperBrief({
  paper,
  graph,
  passages,
  pendingCount,
  gapsOpen,
  onSelectNode,
  onOpenReview,
  onOpenReader,
  onToggleGaps,
  onClose,
  resumeAvailable = false,
  resumeSummary = '',
  onResumeInvestigation,
  paperCard,
  paperCardSaving = false,
  paperCardSavedAt = null,
  onSavePaperCard,
  activeQuestion,
  onActiveQuestionChange,
  onJumpToPage,
}: {
  paper: Paper;
  graph: Graph;
  passages: Passage[];
  pendingCount: number;
  gapsOpen: boolean;
  onSelectNode: (node: GraphNode) => void;
  onOpenReview: () => void;
  onOpenReader: () => void;
  onToggleGaps: () => void;
  onClose: () => void;
  resumeAvailable?: boolean;
  resumeSummary?: string;
  onResumeInvestigation?: () => void;
  paperCard?: Partial<PaperNotePayload> | null;
  paperCardSaving?: boolean;
  paperCardSavedAt?: string | null;
  onSavePaperCard?: (payload: PaperNotePayload) => Promise<void> | void;
  activeQuestion?: string;
  onActiveQuestionChange?: (value: string) => void;
  onJumpToPage?: (page: number) => void;
}) {
  const [scratch, setScratch] = useState<BriefScratch>(() => readScratch(paper.id));
  const [cardDraft, setCardDraft] = useState<PaperNotePayload>(() => {
    const normalized = normalizeNotePayload(paperCard);
    if (hasNoteContent(normalized)) return normalized;
    const legacy = readScratch(paper.id);
    return { ...EMPTY_PAPER_NOTE_PAYLOAD, takeaway: legacy.takeaway };
  });
  const [recapBudget, setRecapBudget] = useState<RecapBudget | null>(null);
  const [showMcpJson, setShowMcpJson] = useState(false);
  const [copyStatus, setCopyStatus] = useState('');
  const [saveNotice, setSaveNotice] = useState('');
  const dirtyRef = useRef(false);
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    const legacy = readScratch(paper.id);
    setScratch(legacy);
    const normalized = normalizeNotePayload(paperCard);
    setCardDraft(
      hasNoteContent(normalized) ? normalized : { ...EMPTY_PAPER_NOTE_PAYLOAD, takeaway: legacy.takeaway },
    );
    dirtyRef.current = false;
    setRecapBudget(null);
    setCopyStatus('');
    setSaveNotice('');
    return () => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    };
  }, [paper.id]);

  // Sync SQLite-loaded card into draft when switching/reloading unless user has unsaved local edits.
  useEffect(() => {
    if (dirtyRef.current) return;
    const normalized = normalizeNotePayload(paperCard);
    if (hasNoteContent(normalized)) {
      setCardDraft(normalized);
    }
  }, [paperCard]);

  const effectiveQuestion = activeQuestion !== undefined ? activeQuestion : scratch.question;

  const scheduleCardSave = (next: PaperNotePayload) => {
    if (!onSavePaperCard) return;
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(() => {
      dirtyRef.current = false;
      void onSavePaperCard(next);
    }, 600);
  };

  const updateCard = (patch: Partial<PaperNotePayload>) => {
    setCardDraft((prev) => {
      const next = { ...prev, ...patch };
      dirtyRef.current = true;
      setSaveNotice('');
      if (patch.takeaway !== undefined) {
        const nextScratch = { ...scratch, takeaway: patch.takeaway ?? '' };
        setScratch(nextScratch);
        writeScratch(paper.id, nextScratch);
      }
      scheduleCardSave(next);
      return next;
    });
  };

  const updateQuestion = (value: string) => {
    const nextScratch = { ...scratch, question: value };
    setScratch(nextScratch);
    writeScratch(paper.id, nextScratch);
    onActiveQuestionChange?.(value);
  };

  const flushCardSave = async () => {
    if (!onSavePaperCard) return;
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    dirtyRef.current = false;
    await onSavePaperCard(cardDraft);
    setSaveNotice('Saved memory card.');
  };

  const brief = useMemo(
    () => buildPaperBrief(paper, graph, passages, cardDraft.takeaway ?? '', effectiveQuestion, cardDraft),
    [paper, graph, passages, cardDraft, effectiveQuestion],
  );

  const recap = useMemo(
    () => (recapBudget ? buildTimedRecap(paper, graph, passages, cardDraft, null, effectiveQuestion) : null),
    [recapBudget, paper, graph, passages, cardDraft, effectiveQuestion],
  );

  const mcpJson = useMemo(() => JSON.stringify(brief.mcpContext, null, 2), [brief.mcpContext]);

  async function copyMcpBrief() {
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(mcpJson);
        setCopyStatus('Copied JSON brief for MCP agent.');
      } else {
        setShowMcpJson(true);
        setCopyStatus('Clipboard unavailable; copy from preview below.');
      }
    } catch {
      setShowMcpJson(true);
      setCopyStatus('Clipboard blocked; copy from preview below.');
    }
  }

  const filledPromptCount = MEMORY_PROMPTS.filter((p) => (cardDraft[p.key] ?? '').trim().length > 0).length;

  return (
    <aside className="inspector compact-inspector paper-brief-rail" aria-label="Paper Brief">
      <div className="inspector-heading">
        <span>
          <Sparkles size={14} />
          Paper Brief
        </span>
        <button
          className="icon-button"
          onClick={onClose}
          aria-label="Hide paper brief"
          title="Hide paper brief"
        >
          <X size={17} />
        </button>
      </div>

      <div className="inspector-body">
        {resumeAvailable && onResumeInvestigation && (
          <section className="brief-resume-card" aria-label="Resume investigation">
            <div className="brief-resume-copy">
              <strong>
                <History size={13} />
                Last reading location
              </strong>
              <span>{resumeSummary || 'Restore your previous node, view, and page.'}</span>
            </div>
            <button type="button" className="button primary" onClick={onResumeInvestigation}>
              Resume investigation
            </button>
          </section>
        )}

        {(cardDraft.takeaway ?? '').trim() && (
          <section className="brief-saved-takeaway" aria-label="Saved takeaway">
            <span className="brief-saved-takeaway-label">My takeaway</span>
            <p>{cardDraft.takeaway}</p>
          </section>
        )}

        <div className="brief-status-strip">
          <span>
            {brief.totalNodes} {brief.totalNodes === 1 ? 'statement' : 'statements'} · {brief.totalEdges}{' '}
            {brief.totalEdges === 1 ? 'link' : 'links'}
          </span>
          <span className="subtle">0 mandatory review actions</span>
        </div>

        <div className="brief-quick-actions">
          <button type="button" className="button" onClick={onOpenReader}>
            <BookOpen size={14} />
            Read PDF
          </button>
          <button
            type="button"
            className={`button ${gapsOpen ? 'primary' : ''}`}
            aria-pressed={gapsOpen}
            onClick={onToggleGaps}
          >
            <Search size={14} />
            Inspect gaps
          </button>
          {pendingCount > 0 && (
            <button type="button" className="button" onClick={onOpenReview}>
              <CheckCircle2 size={14} />
              Review ({pendingCount})
            </button>
          )}
        </div>

        <section className="brief-section" aria-label="Remind me">
          <div className="connection-group-title">
            <span>
              <Clock3 size={12} /> Remind me
            </span>
            <div className="recap-budget-pills" role="group" aria-label="Recap reading budget">
              {(['30s', '2m', '5m'] as const).map((budget) => (
                <button
                  key={budget}
                  type="button"
                  className={recapBudget === budget ? 'active' : ''}
                  aria-pressed={recapBudget === budget}
                  onClick={() => setRecapBudget((current) => (current === budget ? null : budget))}
                >
                  {budget}
                </button>
              ))}
            </div>
          </div>

          {recap && recapBudget && (
            <div className="recap-panel" role="region" aria-label={`${recapBudget} recap`}>
              {recap.anchor && (
                <button
                  type="button"
                  className="recap-anchor-btn"
                  onClick={() => onSelectNode(recap.anchor!.node)}
                >
                  <span className={`badge ${recap.anchor.type}`}>{humanize(recap.anchor.type)}</span>
                  <strong>
                    <CitedText text={recap.anchor.label} />
                  </strong>
                  {recap.anchor.page && <span className="subtle">p. {recap.anchor.page}</span>}
                </button>
              )}
              <p className="recap-insight">
                <MathText text={recap.insight} />
              </p>
              <div className={`recap-caveat ${recap.caveatRecorded ? '' : 'missing'}`}>
                <strong>Decisive caveat / condition:</strong> {recap.caveat}
              </div>
              {recap.takeaway && (
                <div className="recap-personal">
                  <strong>My takeaway:</strong> {recap.takeaway}
                </div>
              )}

              {(recapBudget === '2m' || recapBudget === '5m') && (
                <div className="recap-detail-block">
                  {recap.prerequisites.length > 0 && (
                    <div>
                      <span className="recap-subheading">Prerequisites</span>
                      <div className="recap-link-chips">
                        {recap.prerequisites.map((item) => (
                          <button key={item.id} type="button" onClick={() => onSelectNode(item.node)}>
                            {item.label}
                            {item.page ? ` (p. ${item.page})` : ''}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  {recap.consequences.length > 0 && (
                    <div>
                      <span className="recap-subheading">Consequences</span>
                      <div className="recap-link-chips">
                        {recap.consequences.map((item) => (
                          <button key={item.id} type="button" onClick={() => onSelectNode(item.node)}>
                            {item.label}
                            {item.page ? ` (p. ${item.page})` : ''}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  {recap.supporting.length > 0 && (
                    <div>
                      <span className="recap-subheading">Supporting evidence &amp; methods</span>
                      <div className="recap-link-chips">
                        {recap.supporting.map((item) => (
                          <button key={item.id} type="button" onClick={() => onSelectNode(item.node)}>
                            {item.label}
                            {item.page ? ` (p. ${item.page})` : ''}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  {recap.assumptions.length > 0 && (
                    <div>
                      <span className="recap-subheading">Recorded assumptions</span>
                      <ul className="recap-list">
                        {recap.assumptions.map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {recapBudget === '5m' && (
                <div className="recap-detail-block">
                  {recap.equations.length > 0 && (
                    <div>
                      <span className="recap-subheading">Key equations</span>
                      {recap.equations.map((eq) => (
                        <div key={eq.node.id} className="recap-equation">
                          <div className="recap-equation-meta">
                            <button
                              type="button"
                              className="text-button"
                              onClick={() => onSelectNode(eq.node)}
                            >
                              {eq.label}
                            </button>
                            {eq.page && onJumpToPage && (
                              <button
                                type="button"
                                className="text-button"
                                onClick={() => onJumpToPage(eq.page!)}
                              >
                                p. {eq.page}
                              </button>
                            )}
                          </div>
                          <MathFormula latex={eq.latex} />
                        </div>
                      ))}
                    </div>
                  )}
                  {recap.limitations.length > 0 && (
                    <div>
                      <span className="recap-subheading">Parameters, units &amp; uncertainty</span>
                      <ul className="recap-list">
                        {recap.limitations.map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {recap.personalPrompts.length > 0 && (
                    <div>
                      <span className="recap-subheading">Personal memory notes</span>
                      {recap.personalPrompts.map((entry) => (
                        <div key={entry.label} className="recap-personal">
                          <strong>{entry.label}</strong>
                          <p>{entry.answer}</p>
                        </div>
                      ))}
                    </div>
                  )}
                  {recap.activeQuestion && (
                    <div className="recap-personal">
                      <strong>Open question:</strong> {recap.activeQuestion}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </section>

        <section className="brief-section" aria-label="Key results">
          <div className="connection-group-title">
            Key results
            <span>{brief.headlineResults.length}</span>
          </div>
          {brief.headlineResults.length ? (
            <div className="brief-result-list">
              {brief.headlineResults.map((node) => {
                const page = nodeFirstPage(node, passages);
                return (
                  <button
                    type="button"
                    key={node.id}
                    className="brief-result-btn"
                    onClick={() => onSelectNode(node)}
                  >
                    <div className="brief-result-meta">
                      <span className={`badge ${node.type}`}>{humanize(node.type)}</span>
                      {page && <span className="subtle">p. {page}</span>}
                    </div>
                    <strong>
                      <CitedText text={nodeName(node, graph)} />
                    </strong>
                  </button>
                );
              })}
            </div>
          ) : (
            <p className="subtle">Extract knowledge or switch to Read PDF to begin studying this paper.</p>
          )}
        </section>

        {brief.flaggedFragments.length > 0 && (
          <section className="brief-section" aria-label="Flagged incomplete labels">
            <div className="brief-warning-pill" role="status">
              <AlertTriangle size={14} />
              <span>
                {brief.flaggedFragments.length}{' '}
                {brief.flaggedFragments.length === 1 ? 'incomplete label' : 'incomplete labels'} flagged
              </span>
            </div>
            <div className="brief-result-list">
              {brief.flaggedFragments.map(({ node, label, page }) => (
                <button
                  type="button"
                  key={node.id}
                  className="brief-result-btn brief-flagged-item"
                  onClick={() => onSelectNode(node)}
                >
                  <strong>{label}</strong>
                  <span className="subtle">Verify source{page ? ` · p. ${page}` : ''}</span>
                </button>
              ))}
            </div>
          </section>
        )}

        {brief.unlinkedNodes.length > 0 && (
          <details className="inspector-disclosure" key={`unlinked-${paper.id}`}>
            <summary>Unlinked methods &amp; statements · {brief.unlinkedNodes.length}</summary>
            <div className="brief-result-list">
              {brief.unlinkedNodes.slice(0, 12).map((node) => (
                <button
                  type="button"
                  key={node.id}
                  className="brief-result-btn"
                  onClick={() => onSelectNode(node)}
                >
                  <div className="brief-result-meta">
                    <span className={`badge ${node.type}`}>{humanize(node.type)}</span>
                    {nodeFirstPage(node, passages) && (
                      <span className="subtle">p. {nodeFirstPage(node, passages)}</span>
                    )}
                  </div>
                  <span>
                    <CitedText text={nodeName(node, graph)} />
                  </span>
                </button>
              ))}
            </div>
          </details>
        )}

        <section className="brief-section" aria-label="Personal notes and MCP brief">
          <label className="field-label">
            My takeaway {onSavePaperCard ? '(saved locally in workspace)' : '(local browser scratch)'}
            <textarea
              rows={2}
              placeholder="Summarize what this paper establishes in your own words…"
              value={cardDraft.takeaway ?? ''}
              onChange={(event) => updateCard({ takeaway: event.target.value })}
            />
          </label>

          <details className="inspector-disclosure" key={`memory-card-${paper.id}`}>
            <summary>
              Memory card (6 optional prompts)
              {filledPromptCount > 0 ? ` · ${filledPromptCount}/6` : ''}
            </summary>
            <div className="memory-prompt-list">
              {MEMORY_PROMPTS.map((prompt) => (
                <label className="field-label" key={prompt.key}>
                  {prompt.label}
                  <textarea
                    rows={2}
                    placeholder={prompt.placeholder}
                    value={cardDraft[prompt.key] ?? ''}
                    onChange={(event) => updateCard({ [prompt.key]: event.target.value })}
                  />
                </label>
              ))}
            </div>
          </details>

          {onSavePaperCard && (
            <div className="brief-save-row">
              <button
                type="button"
                className="button"
                disabled={paperCardSaving}
                onClick={() => void flushCardSave()}
              >
                <Save size={13} />
                {paperCardSaving ? 'Saving…' : 'Save memory card'}
              </button>
              {(saveNotice || paperCardSavedAt) && (
                <span className="subtle" role="status">
                  {saveNotice || 'Saved in SQLite'}
                </span>
              )}
            </div>
          )}

          <label className="field-label">
            Question for MCP agent
            <textarea
              rows={2}
              placeholder="What do you want your connected agent to explain or check?"
              value={effectiveQuestion}
              onChange={(event) => updateQuestion(event.target.value)}
            />
          </label>
          <div className="brief-mcp-actions">
            <button type="button" className="button primary" onClick={() => void copyMcpBrief()}>
              <Clipboard size={14} />
              Copy Brief for Agent
            </button>
            <button
              type="button"
              className="button"
              aria-expanded={showMcpJson}
              onClick={() => setShowMcpJson((open) => !open)}
            >
              {showMcpJson ? 'Hide MCP JSON' : 'Preview MCP JSON'}
            </button>
          </div>
          {copyStatus && (
            <p className="subtle" role="status">
              {copyStatus}
            </p>
          )}
          {showMcpJson && <pre className="brief-mcp-pre">{mcpJson}</pre>}
        </section>
      </div>
    </aside>
  );
}
