import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowDownRight,
  ArrowLeft,
  ArrowUpRight,
  BookOpen,
  Check,
  Clock3,
  FileText,
  GitBranch,
  History,
  Link2,
  Pencil,
  Save,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { api } from './api';
import { MathFormula, MathPreview, MathText } from './MathText';
import { CitedText } from './Citations';
import SourceTypesetting from './SourceTypesetting';
import PdfExcerpt from './PdfExcerpt';
import NodeVisualization from './NodeVisualization';
import { groupConnectionsByPeer, isIncompleteNodeLabel, type GroupedConnection } from './argumentProjection';
import { nodeName, nodeSummary } from './graphPresentation';
import { dependency, flowLabel } from './graphNavigation';
import { canVisualize } from './plotExpression';
import { resolveNodeReadingReview } from './readingMemory';
import {
  edgeOrigin,
  edgeOriginLabel,
  humanize,
  kinds,
  toKnowledge,
  type Assessment,
  type ExtractionAccuracy,
  type Graph,
  type GraphEdge,
  type GraphNode,
  type Knowledge,
  type NodePresentation,
  type Paper,
  type Passage,
  type PersonalUnderstanding,
  type ReadingReviewAxes,
  type Revision,
  type ScientificAssessment,
  type SemanticReport,
} from './types';

export default function Inspector({
  node,
  paper,
  graph,
  passages,
  busy,
  onClose,
  onSave,
  onReview,
  onSource,
  onSelect,
  onReviewEdge,
  onEditEdge,
  onDelete,
  onTrace,
  linkedNodes = [],
  supportReport,
  supportLoading = false,
  onProposeLink,
  onProposeSupportLinks,
  onBackToBrief,
  onInspectGaps,
  nodeTakeaway = '',
  onSaveNodeTakeaway,
  onUpdateReadingReview,
}: {
  node: GraphNode;
  paper?: Paper;
  graph: Graph;
  passages: Passage[];
  busy: boolean;
  onClose: () => void;
  onSave: (knowledge: Knowledge, note: string, presentation: NodePresentation) => Promise<void>;
  onReview: (action: 'accept' | 'reject', knowledge?: Knowledge, note?: string) => Promise<void>;
  onSource: (id: string) => void;
  onSelect: (node: GraphNode) => void;
  onReviewEdge: (edge: GraphEdge, action: 'accept' | 'reject') => Promise<void>;
  onEditEdge: (edge: GraphEdge) => void;
  onDelete: () => void;
  onTrace: (direction: 'prerequisites' | 'consequences') => void;
  linkedNodes?: GraphNode[];
  supportReport?: SemanticReport;
  supportLoading?: boolean;
  onProposeLink?: (sourcePassageId: string, targetPassageId: string) => void;
  onProposeSupportLinks?: (nodeId: string) => void;
  onBackToBrief?: () => void;
  onInspectGaps?: () => void;
  nodeTakeaway?: string;
  onSaveNodeTakeaway?: (text: string) => Promise<void> | void;
  onUpdateReadingReview?: (patch: Partial<ReadingReviewAxes>) => Promise<void> | void;
}) {
  const [editing, setEditing] = useState(false),
    [draft, setDraft] = useState(toKnowledge(node)),
    [note, setNote] = useState(''),
    [saveError, setSaveError] = useState('');
  const [name, setName] = useState(node.name ?? ''),
    [summary, setSummary] = useState(node.summary ?? '');
  const [takeawayDraft, setTakeawayDraft] = useState(nodeTakeaway),
    [takeawayStatus, setTakeawayStatus] = useState('');
  const [historyOpen, setHistoryOpen] = useState(false),
    [history, setHistory] = useState<Revision[]>([]),
    [historyError, setHistoryError] = useState('');
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    body.current?.scrollTo(0, 0);
    setEditing(false);
    setDraft(toKnowledge(node));
    setName(node.name ?? '');
    setSummary(node.summary ?? '');
    setNote('');
    setSaveError('');
    setHistoryOpen(false);
    setHistory([]);
    setHistoryError('');
  }, [node.id, node.version]);
  useEffect(() => {
    setTakeawayDraft(nodeTakeaway);
    setTakeawayStatus('');
  }, [node.id, nodeTakeaway]);
  useEffect(() => {
    if (!editing) {
      setName(node.name ?? '');
      setSummary(node.summary ?? '');
    }
  }, [node.name, node.summary, editing]);
  useEffect(() => {
    if (!historyOpen) return;
    let live = true;
    api<Revision[]>(`/history/${node.id}`)
      .then((r) => {
        if (live) {
          setHistory(r);
          setHistoryError('');
        }
      })
      .catch((e) => {
        if (live) setHistoryError(e.message);
      });
    return () => {
      live = false;
    };
  }, [historyOpen, node.id, node.version, node.graph_version]);
  const field = <K extends keyof Knowledge>(key: K, value: Knowledge[K]) =>
    setDraft((d) => ({ ...d, [key]: value }));
  const {
    prerequisites: incoming,
    consequences: outgoing,
    related: other,
  } = groupConnectionsByPeer(graph, node.id);
  const isIsolated = incoming.length === 0 && outgoing.length === 0 && other.length === 0;
  const nodePassages = new Set(node.anchors.map((a) => a.passage_id));
  const connectedIds = new Set([
    node.id,
    ...incoming.map((g) => g.peerId),
    ...outgoing.map((g) => g.peerId),
    ...other.map((g) => g.peerId),
  ]);
  const seenMatchUnits = new Set<string>();
  const nodeSupportMatches: {
    sourcePassageId: string;
    match: SemanticReport['suggestions'][number]['matches'][number];
  }[] = [];
  if (node.type !== 'source' && supportReport?.status === 'complete') {
    for (const suggestion of supportReport.suggestions) {
      const overlappingAnchor = suggestion.anchors.find((a) => nodePassages.has(a.passage_id)) ?? null;
      if (!overlappingAnchor) continue;
      for (const match of suggestion.matches) {
        if (seenMatchUnits.has(match.unit_id)) continue;
        const targetPassageId = match.anchors[0]?.passage_id;
        if (targetPassageId) {
          const peer = graph.nodes.find(
            (n) => n.type !== 'source' && n.anchors.some((a) => a.passage_id === targetPassageId),
          );
          if (peer && connectedIds.has(peer.id)) continue;
        }
        seenMatchUnits.add(match.unit_id);
        nodeSupportMatches.push({
          sourcePassageId: overlappingAnchor.passage_id,
          match,
        });
      }
    }
  }
  const hasPromotable = nodeSupportMatches.some(
    (item) => item.match.score >= 0.65 && !item.match.cycle_warning,
  );
  const firstPassage = passages.find((p) => node.anchors.some((a) => a.passage_id === p.id));
  const challenged = Object.values(node.evaluations).includes('challenged');
  const labelFlagged = node.type !== 'source' && isIncompleteNodeLabel(nodeName(node, graph));
  const readingReview = resolveNodeReadingReview(node);

  const renderEdgeDetails = (edge: GraphEdge) => {
    const origin = edgeOrigin(edge);
    const ready = [edge.source, edge.target].every((id) =>
      graph.nodes.some((n) => n.id === id && !n.candidate),
    );
    return (
      <div className="grouped-edge-entry" key={edge.id}>
        <div className="grouped-edge-header">
          <span className="grouped-edge-type">{flowLabel(edge)}</span>
          {edge.candidate && (
            <span className="connection-pending">
              <Clock3 size={11} />
              Unreviewed link
            </span>
          )}
          {origin === 'scattered_support' && (
            <span className="connection-origin-badge scattered_support">
              <Sparkles size={11} />
              {edge.candidate ? 'Gaps suggestion' : 'Gaps support'}
            </span>
          )}
          {origin === 'extraction_inferred' && (
            <span className="connection-origin-badge extraction_inferred">Inferred alias</span>
          )}
          {origin === 'cross_paper' && (
            <span className="connection-origin-badge cross_paper">Cross-paper</span>
          )}
        </div>
        <p>
          <CitedText text={edge.rationale || 'No justification recorded.'} />
        </p>
        <span className="subtle">
          {edgeOriginLabel(edge)} · {humanize(edge.type)}
        </span>
        <div>
          <button className="text-button" onClick={() => onEditEdge(edge)}>
            <Pencil size={12} />
            Edit link
          </button>
          {edge.anchors?.map((a, i) => (
            <button className="text-button" key={i} onClick={() => onSource(a.passage_id)}>
              Evidence
              <ArrowUpRight size={12} />
            </button>
          ))}
        </div>
        {edge.candidate && (
          <>
            <div className="dependency-review">
              <button
                className="button"
                disabled={busy || !ready}
                onClick={() => void onReviewEdge(edge, 'accept')}
              >
                Accept connection
              </button>
              <button className="button" disabled={busy} onClick={() => void onReviewEdge(edge, 'reject')}>
                Reject
              </button>
            </div>
            {!ready && <p className="subtle">Review both nodes before accepting the link.</p>}
          </>
        )}
      </div>
    );
  };

  const connection = (group: GroupedConnection) => {
    const firstEdge = group.edges[0];
    const hasInferred = group.edges.some((e) => edgeOrigin(e) === 'extraction_inferred');
    const hasCrossPaper = group.edges.some((e) => edgeOrigin(e) === 'cross_paper');
    return (
      <article className="compact-connection" key={`${group.direction}:${group.peerId}`}>
        <button
          className="connection-peer"
          onClick={() => group.peer && onSelect(group.peer)}
          disabled={!group.peer}
        >
          <span>
            <strong>{group.peer ? nodeName(group.peer, graph) : 'Unavailable node'}</strong>
            <small>
              {group.edges.length > 1 ? group.countLabel : flowLabel(firstEdge)}
              {group.edges.length === 1 && !dependency(firstEdge)
                ? firstEdge.source === node.id
                  ? ' · outgoing'
                  : ' · incoming'
                : ''}
            </small>
          </span>
          <ArrowUpRight size={14} />
        </button>
        {(group.edges.length > 1 ||
          group.hasCandidate ||
          group.hasScattered ||
          hasInferred ||
          hasCrossPaper) && (
          <div className="connection-badges">
            {group.edges.length > 1 && <span className="connection-count-pill">{group.countLabel}</span>}
            {group.hasCandidate && (
              <span className="connection-pending">
                <Clock3 size={11} />
                Unreviewed link
              </span>
            )}
            {group.hasScattered && (
              <span className="connection-origin-badge scattered_support">
                <Sparkles size={11} />
                Gaps support
              </span>
            )}
            {hasInferred && (
              <span className="connection-origin-badge extraction_inferred">Inferred alias</span>
            )}
            {hasCrossPaper && <span className="connection-origin-badge cross_paper">Cross-paper</span>}
          </div>
        )}
        <details className="connection-more">
          <summary>Why does this follow?</summary>
          {group.edges.map(renderEdgeDetails)}
        </details>
      </article>
    );
  };
  const connections = (label: string, groups: GroupedConnection[]) => (
    <div className="connection-group" key={label}>
      <div className="connection-group-title">
        {label}
        <span>{groups.length}</span>
      </div>
      {groups.length ? groups.slice(0, 4).map(connection) : <p className="subtle">None recorded.</p>}
      {groups.length > 4 && (
        <details className="connections-overflow">
          <summary>Show {groups.length - 4} more</summary>
          {groups.slice(4).map(connection)}
        </details>
      )}
    </div>
  );
  return (
    <aside className="inspector compact-inspector" aria-label="Knowledge details">
      <div className="inspector-heading">
        <span>
          {onBackToBrief ? (
            <button type="button" className="text-button inspector-brief-back" onClick={onBackToBrief}>
              <ArrowLeft size={13} />
              Paper Brief
            </button>
          ) : (
            <>
              <span className="type-dot" />
              Knowledge details
            </>
          )}
        </span>
        <button className="icon-button" onClick={onClose} aria-label="Close details">
          <X size={17} />
        </button>
      </div>
      <div className="inspector-body" ref={body}>
        {linkedNodes.length > 1 && (
          <label className="field-label passage-node-picker">
            Linked knowledge · {linkedNodes.length}
            <select
              value={node.id}
              onChange={(e) => {
                const next = linkedNodes.find((n) => n.id === e.target.value);
                if (next) onSelect(next);
              }}
            >
              {linkedNodes.map((n) => (
                <option value={n.id} key={n.id}>
                  {nodeName(n, graph)}
                </option>
              ))}
            </select>
          </label>
        )}
        <div className="inspector-meta">
          <span className={`badge ${node.type}`}>{humanize(node.type)}</span>
          <span className="compact-review-status">
            {node.type === 'source'
              ? 'Source'
              : node.retained
                ? 'Saved draft'
                : node.candidate
                  ? 'Unreviewed'
                  : 'Reviewed'}
            {firstPassage && ` · p. ${firstPassage.page}`}
          </span>
        </div>
        {editing ? (
          <>
            <label className="field-label">
              Node name
              <input
                value={name}
                maxLength={160}
                placeholder={nodeName({ ...node, name: '' }, graph)}
                onChange={(e) => setName(e.target.value)}
              />
            </label>
            <label className="field-label">
              Card summary
              <textarea
                aria-label="Card summary"
                rows={3}
                value={summary}
                maxLength={1200}
                placeholder={nodeSummary({ ...node, summary: '' })}
                onChange={(e) => setSummary(e.target.value)}
              />
            </label>
            <label className="field-label">
              Node type
              <select value={draft.type} onChange={(e) => field('type', e.target.value as Knowledge['type'])}>
                {kinds.map((k) => (
                  <option key={k} value={k}>
                    {humanize(k)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field-label">
              Canonical statement
              <textarea
                aria-label="Canonical statement"
                rows={6}
                value={draft.statement}
                onChange={(e) => field('statement', e.target.value)}
              />
            </label>
            <MathPreview text={draft.statement} />
          </>
        ) : (
          <>
            <h2 className="inspector-node-name">
              <CitedText text={nodeName(node, graph)} />
            </h2>
            {labelFlagged && (
              <p className="incomplete-label-banner" role="status">
                <AlertTriangle size={13} />
                Incomplete label — verify against source
              </p>
            )}
            <div className="inspector-summary">
              <span className="summary-caption">
                {node.summary?.trim() ? 'Summary' : 'Statement excerpt'}
              </span>
              <CitedText text={nodeSummary(node)} />
            </div>
            {challenged && (
              <p className="assessment-warning" role="status">
                An assessment is marked challenged.
              </p>
            )}
            {node.type !== 'source' && (
              <>
                <div className="inspector-trace">
                  <button className="button primary" onClick={() => onTrace('prerequisites')}>
                    <GitBranch size={14} />
                    Prerequisites
                  </button>
                  <button className="button" onClick={() => onTrace('consequences')}>
                    <ArrowDownRight size={14} />
                    Consequences
                  </button>
                  {canVisualize(node) && <NodeVisualization node={node} graph={graph} />}
                </div>
                <section className="inspector-connections" aria-label="Scientific connections">
                  {isIsolated && (
                    <div className="no-connection-banner" role="status">
                      <span>No connection recorded.</span>
                      {onInspectGaps && (
                        <button type="button" className="text-button" onClick={onInspectGaps}>
                          Inspect gaps
                        </button>
                      )}
                    </div>
                  )}
                  {connections('Prerequisites', incoming)}
                  {connections('Consequences', outgoing)}
                  {other.length > 0 && connections('Other connections', other)}
                </section>
                {(nodeSupportMatches.length > 0 || (supportLoading && isIsolated)) && (
                  <details
                    className="inspector-disclosure inspector-support"
                    key={`support-${node.id}`}
                    open={isIsolated || undefined}
                  >
                    <summary>
                      {supportLoading && !nodeSupportMatches.length
                        ? 'Checking scattered support…'
                        : `Suggested scattered support · ${nodeSupportMatches.length}`}
                    </summary>
                    {supportLoading && !nodeSupportMatches.length ? (
                      <p className="subtle">Searching related passages across this paper…</p>
                    ) : (
                      <>
                        {hasPromotable && onProposeSupportLinks && (
                          <div className="inspector-support-actions">
                            <button
                              className="button"
                              disabled={busy}
                              onClick={() => onProposeSupportLinks(node.id)}
                            >
                              <Sparkles size={13} />
                              Propose top links
                            </button>
                          </div>
                        )}
                        {nodeSupportMatches.map(({ sourcePassageId, match }) => (
                          <div className="inspector-support-item" key={match.unit_id}>
                            <div className="analysis-result-meta">
                              <strong>
                                {humanize(match.role)} {match.label}
                              </strong>
                              <span>
                                p. {match.page} · {match.score.toFixed(2)}
                                {match.facet ? ` · ${humanize(match.facet)}` : ''}
                                {match.channels?.length ? ` · ${match.channels.join('+')}` : ''}
                              </span>
                            </div>
                            {match.bridge && match.bridge.length > 0 && (
                              <p className="subtle">Bridge path: {match.bridge.join(' → ')}</p>
                            )}
                            {match.cycle_warning && (
                              <p className="subtle">
                                Note: connecting this candidate would form a cycle; inspect direction.
                              </p>
                            )}
                            {match.anchors[0] && <blockquote>{match.anchors[0].quote}</blockquote>}
                            <div className="inspector-support-links">
                              {match.anchors[0] && (
                                <button
                                  className="text-button"
                                  onClick={() => onSource(match.anchors[0].passage_id)}
                                >
                                  Open passage <ArrowUpRight size={12} />
                                </button>
                              )}
                              {onProposeLink && match.anchors[0]?.passage_id && (
                                <button
                                  className="text-button"
                                  onClick={() => onProposeLink(sourcePassageId, match.anchors[0].passage_id)}
                                >
                                  <Link2 size={12} />
                                  Link in graph
                                </button>
                              )}
                            </div>
                          </div>
                        ))}
                      </>
                    )}
                  </details>
                )}
              </>
            )}
            {node.anchors[0] && (
              <button
                className="button inspector-source-link"
                onClick={() => onSource(node.anchors[0].passage_id)}
              >
                <BookOpen size={15} />
                View in source
                <ArrowUpRight size={13} />
              </button>
            )}
            <details className="inspector-disclosure" key={`statement-${node.id}`}>
              <summary>Full statement{node.latex ? ' & equation' : ''}</summary>
              <div className="full-statement">
                <CitedText text={node.statement} />
              </div>
              {node.latex && <MathFormula latex={node.latex} />}
              <SourceTypesetting node={node} paper={paper} passages={passages} onSource={onSource} />
            </details>
          </>
        )}
        {node.type !== 'source' &&
          (editing ? (
            <section className="detail-section">
              <div className="section-title">Conditions & assumptions</div>
              <label className="field-label">
                Required assumptions (one per line)
                <textarea
                  rows={2}
                  value={draft.assumptions.join('\n')}
                  onChange={(e) => field('assumptions', e.target.value.split('\n').filter(Boolean))}
                />
              </label>
              {(['conditions', 'parameters', 'units', 'uncertainty'] as const).map((k) => (
                <label className="field-label" key={k}>
                  {humanize(k)}
                  <textarea rows={2} value={draft[k]} onChange={(e) => field(k, e.target.value)} />
                </label>
              ))}
            </section>
          ) : (
            <details className="inspector-disclosure" key={`conditions-${node.id}`}>
              <summary>Conditions & assumptions</summary>
              <dl className="conditions">
                <dt>Assumptions</dt>
                <dd>
                  <MathText text={node.assumptions.join('; ') || 'Not established'} />
                </dd>
                {(['conditions', 'parameters', 'units', 'uncertainty'] as const).map((k) => (
                  <div key={k}>
                    <dt>{humanize(k)}</dt>
                    <dd>
                      <MathText text={node[k] || 'Not established'} />
                    </dd>
                  </div>
                ))}
              </dl>
            </details>
          ))}
        {editing && (
          <section className="detail-section">
            <div className="section-title">Mathematical relation</div>
            <textarea
              aria-label="LaTeX"
              value={draft.latex ?? ''}
              onChange={(e) => field('latex', e.target.value || null)}
            />
            {draft.latex && <MathFormula latex={draft.latex} />}
          </section>
        )}
        {(node.notes || editing) &&
          (editing ? (
            <label className="field-label">
              Research notes
              <textarea value={draft.notes} rows={4} onChange={(e) => field('notes', e.target.value)} />
            </label>
          ) : (
            <details className="inspector-disclosure" key={`notes-${node.id}`}>
              <summary>Research notes</summary>
              <p className="notes-copy">
                <MathText text={node.notes} />
              </p>
            </details>
          ))}
        {node.type !== 'source' && (
          <section className="reading-review-card" aria-label="Reading review">
            <div className="connection-group-title">
              Reading review
              <span className="subtle">3 independent axes</span>
            </div>
            <div className="reading-review-row">
              <span>Extraction accuracy</span>
              {onUpdateReadingReview ? (
                <select
                  aria-label="Extraction accuracy"
                  disabled={busy}
                  value={readingReview.extraction_accuracy}
                  onChange={(e) =>
                    void onUpdateReadingReview({
                      extraction_accuracy: e.target.value as ExtractionAccuracy,
                    })
                  }
                >
                  <option value="proposed">Proposed</option>
                  <option value="confirmed">Confirmed</option>
                  <option value="corrected">Corrected</option>
                  <option value="rejected">Rejected</option>
                </select>
              ) : (
                <span className="r1-pill">{humanize(readingReview.extraction_accuracy)}</span>
              )}
            </div>
            <div className="reading-review-row">
              <span>Scientific assessment</span>
              {onUpdateReadingReview ? (
                <select
                  aria-label="Scientific assessment"
                  disabled={busy}
                  value={readingReview.scientific_assessment}
                  onChange={(e) =>
                    void onUpdateReadingReview({
                      scientific_assessment: e.target.value as ScientificAssessment,
                    })
                  }
                >
                  <option value="unassessed">Unassessed</option>
                  <option value="supported">Supported</option>
                  <option value="questionable">Questionable</option>
                  <option value="disputed">Disputed</option>
                </select>
              ) : (
                <span className="r1-pill">{humanize(readingReview.scientific_assessment)}</span>
              )}
            </div>
            <div className="reading-review-row">
              <span>Personal understanding</span>
              {onUpdateReadingReview ? (
                <select
                  aria-label="Personal understanding"
                  disabled={busy}
                  value={readingReview.personal_understanding}
                  onChange={(e) =>
                    void onUpdateReadingReview({
                      personal_understanding: e.target.value as PersonalUnderstanding,
                    })
                  }
                >
                  <option value="unfamiliar">Unfamiliar</option>
                  <option value="understood">Understood</option>
                  <option value="revisit">Revisit</option>
                </select>
              ) : (
                <span className="r1-pill">{humanize(readingReview.personal_understanding)}</span>
              )}
            </div>
          </section>
        )}
        {node.type !== 'source' && onSaveNodeTakeaway && (
          <section className="node-takeaway-card" aria-label="Personal takeaway">
            <label className="field-label">
              My takeaway for this result
              <textarea
                rows={2}
                placeholder="Personal note kept separate from extracted source text…"
                value={takeawayDraft}
                onChange={(e) => {
                  setTakeawayDraft(e.target.value);
                  setTakeawayStatus('');
                }}
              />
            </label>
            <div className="brief-save-row">
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={async () => {
                  await onSaveNodeTakeaway(takeawayDraft);
                  setTakeawayStatus('Saved takeaway.');
                }}
              >
                <Save size={13} />
                Save takeaway
              </button>
              {takeawayStatus && (
                <span className="subtle" role="status">
                  {takeawayStatus}
                </span>
              )}
            </div>
          </section>
        )}
        {node.type !== 'source' && (
          <details
            className="inspector-disclosure"
            open={editing || undefined}
            key={`assessments-${node.id}-${editing}`}
          >
            <summary>Assessments{challenged ? ' · challenged' : ''}</summary>
            {Object.entries(draft.evaluations).map(([key, value]) => (
              <div className="assessment-row" key={key}>
                <span>{humanize(key)}</span>
                {editing ? (
                  <select
                    aria-label={humanize(key)}
                    value={value}
                    onChange={(e) =>
                      field('evaluations', { ...draft.evaluations, [key]: e.target.value as Assessment })
                    }
                  >
                    {['unknown', 'supported', 'challenged', 'not_established'].map((v) => (
                      <option key={v} value={v}>
                        {humanize(v)}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className={`assessment ${value}`}>
                    <span />
                    {humanize(value)}
                  </span>
                )}
              </div>
            ))}
          </details>
        )}
        <details className="inspector-disclosure" key={`provenance-${node.id}`}>
          <summary>
            Source provenance · {node.anchors.length} {node.anchors.length === 1 ? 'anchor' : 'anchors'}
          </summary>
          {node.anchors.map((a, i) => {
            const passage = passages.find((p) => p.id === a.passage_id);
            return (
              <div className="source-quote" key={i}>
                <div>
                  <FileText size={13} />
                  <span>Original PDF block</span>
                  <span>p. {passage?.page ?? '?'}</span>
                </div>
                {passage && node.document_id && (
                  <PdfExcerpt
                    documentId={node.document_id}
                    passage={passage}
                    size={paper?.metadata.page_sizes[passage.page - 1]}
                  />
                )}
                <details className="extracted-source-text">
                  <summary>Extracted quotation</summary>
                  <blockquote>
                    <CitedText text={a.quote} raw />
                  </blockquote>
                </details>
                <button className="text-button" onClick={() => onSource(a.passage_id)}>
                  View in source
                  <ArrowUpRight size={13} />
                </button>
              </div>
            );
          })}
          {!node.anchors.length && <p className="subtle">No source anchor recorded.</p>}
          {node.original_statement && (
            <details className="original">
              <summary>Original source statement</summary>
              <p>
                <CitedText text={node.original_statement} raw />
              </p>
            </details>
          )}
        </details>
        <details
          className="inspector-disclosure"
          key={`history-${node.id}`}
          onToggle={(e) => setHistoryOpen(e.currentTarget.open)}
        >
          <summary>
            <History size={13} />
            History & extraction details
          </summary>
          <p className="subtle">
            {node.id.slice(0, 8)} · v{node.version} · {humanize(node.interpretation)}
          </p>
          {historyError && <p role="alert">{historyError}</p>}
          <div className="history-list">
            {history.map((r) => (
              <article key={r.id}>
                <div>
                  <Clock3 size={14} />
                  <strong>{humanize(r.action)}</strong>
                  <span>
                    {r.action.includes('_graph_') ? 'view v' : 'v'}
                    {r.version}
                  </span>
                </div>
                <time>{new Date(r.created_at).toLocaleString()}</time>
                {r.note && <p>{r.note}</p>}
                <details>
                  <summary>Inspect stored revision</summary>
                  <pre>{JSON.stringify({ before: r.before, after: r.after }, null, 2)}</pre>
                </details>
              </article>
            ))}
          </div>
        </details>
        {editing && (
          <label className="field-label">
            Revision note (optional)
            <textarea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
        )}
      </div>
      {editing && (
        <div className="save-guidance">
          <span>
            {node.candidate
              ? 'Saving keeps this proposal awaiting review.'
              : 'Changes are saved with revision history.'}
          </span>
          {saveError && <p role="alert">{saveError}</p>}
        </div>
      )}
      {node.type !== 'source' && (
        <div className="inspector-actions">
          {editing ? (
            <>
              <button
                className="button primary"
                disabled={busy || draft.statement.trim().length < 3}
                onClick={async () => {
                  setSaveError('');
                  try {
                    await onSave(draft, note, {
                      name,
                      summary,
                      expected_graph_version: node.graph_version ?? 0,
                    });
                  } catch (e) {
                    setSaveError(e instanceof Error ? e.message : 'Could not save this claim');
                  }
                }}
              >
                <Save size={15} />
                {busy ? 'Saving…' : 'Save changes'}
              </button>
              <button
                className="button"
                onClick={() => {
                  setDraft(toKnowledge(node));
                  setEditing(false);
                }}
              >
                Cancel
              </button>
            </>
          ) : (
            <>
              {node.candidate && (
                <>
                  <button className="button primary" disabled={busy} onClick={() => void onReview('accept')}>
                    <Check size={15} />
                    Accept candidate
                  </button>
                  <button
                    className="button reject"
                    disabled={busy}
                    onClick={() => void onReview('reject')}
                    aria-label="Reject candidate"
                  >
                    <X size={15} />
                  </button>
                </>
              )}
              <button
                className="button"
                disabled={busy}
                onClick={() => setEditing(true)}
                aria-label="Edit knowledge"
              >
                <Pencil size={14} />
                Edit
              </button>
              <button
                className="button danger node-delete-button"
                disabled={busy}
                onClick={onDelete}
                aria-label="Delete node"
              >
                <Trash2 size={14} />
              </button>
            </>
          )}
        </div>
      )}
    </aside>
  );
}
