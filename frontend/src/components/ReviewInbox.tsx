import { ArrowRight, Clock3, Link2, ShieldCheck, Sparkles } from 'lucide-react';
import { CitedText } from '../Citations';
import { mathExcerpt } from '../mathSegments';
import { MathText } from '../MathText';
import { SemanticEvidence } from '../SemanticRetrieval';
import { edgeOrigin, humanize, type GraphEdge, type GraphNode, type SemanticReport } from '../types';

type ReviewInboxProps = {
  reviewNodes: GraphNode[];
  reviewEdges: GraphEdge[];
  allNodes: GraphNode[];
  hasAnyCandidates: boolean;
  selectedId: string | null;
  reviewLimit: number;
  edgeReviewLimit: number;
  semantic?: SemanticReport;
  busy: boolean;
  onSelectNode: (id: string) => void;
  onSource: (passageId: string) => void;
  onProposeLink?: (sourcePassageId: string, targetPassageId: string) => void;
  onReviewEdge: (edge: GraphEdge, action: 'accept' | 'reject') => Promise<void>;
  onShowMoreNodes: () => void;
  onShowMoreEdges: () => void;
};

export default function ReviewInbox({
  reviewNodes,
  reviewEdges,
  allNodes,
  hasAnyCandidates,
  selectedId,
  reviewLimit,
  edgeReviewLimit,
  semantic,
  busy,
  onSelectNode,
  onSource,
  onProposeLink,
  onReviewEdge,
  onShowMoreNodes,
  onShowMoreEdges,
}: ReviewInboxProps) {
  return (
    <div className="review-view">
      <div className="review-intro">
        <div>
          <span className="eyebrow">THE HUMAN CHECKPOINT</span>
          <h2>{reviewNodes.length} candidates to consider</h2>
        </div>
        <span className="badge claim">No automatic promotion</span>
      </div>
      <p className="subtle">Cards show excerpts. Select a claim for its full statement and equations.</p>
      <SemanticEvidence report={semantic} onSource={onSource} onProposeLink={onProposeLink} />
      {reviewNodes.length ? (
        reviewNodes.slice(0, reviewLimit).map((n) => (
          <article
            tabIndex={0}
            role="group"
            aria-label="Select candidate"
            onKeyDown={(e) => {
              if (e.key === 'Enter' && e.target === e.currentTarget) onSelectNode(n.id);
            }}
            key={n.id}
            className={`review-item ${selectedId === n.id ? 'selected' : ''}`}
            onClick={() => onSelectNode(n.id)}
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
          <h3>{hasAnyCandidates ? 'No candidates match your filters.' : 'No candidates in this view.'}</h3>
          <p>Accepted records and rejected proposals remain in the audit history.</p>
        </div>
      )}
      {reviewNodes.length > reviewLimit && (
        <button className="button" onClick={onShowMoreNodes}>
          Show more claims ({reviewLimit} of {reviewNodes.length})
        </button>
      )}
      {reviewEdges.length > 0 && (
        <h3 className="review-connections-title">Connection proposals · {reviewEdges.length}</h3>
      )}
      {reviewEdges.slice(0, edgeReviewLimit).map((e) => {
        const origin = edgeOrigin(e);
        return (
          <article className="edge-review" key={e.id}>
            <div className="edge-review-head">
              <strong>{humanize(e.type)}</strong>
              {origin === 'scattered_support' ? (
                <span className="edge-origin-pill scattered_support">
                  <Sparkles size={11} />
                  Gaps suggestion
                </span>
              ) : origin === 'extraction_inferred' ? (
                <span className="edge-origin-pill extraction_inferred">Inferred alias</span>
              ) : origin === 'cross_paper' ? (
                <span className="edge-origin-pill cross_paper">Cross-paper</span>
              ) : origin === 'user' ? (
                <span className="edge-origin-pill user">User-added</span>
              ) : (
                <span className="edge-origin-pill extraction">Extract</span>
              )}
            </div>
            <p>
              <button
                className="edge-endpoint"
                aria-label="Inspect first relationship claim"
                onClick={() => onSelectNode(e.source)}
              >
                <MathText text={mathExcerpt(allNodes.find((n) => n.id === e.source)?.statement ?? '', 400)} />
              </button>{' '}
              →{' '}
              <button
                className="edge-endpoint"
                aria-label="Inspect second relationship claim"
                onClick={() => onSelectNode(e.target)}
              >
                <MathText text={mathExcerpt(allNodes.find((n) => n.id === e.target)?.statement ?? '', 400)} />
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
                  disabled={busy}
                  onClick={() => void onReviewEdge(e, action)}
                >
                  {humanize(action)}
                </button>
              ))}
            </div>
          </article>
        );
      })}
      {reviewEdges.length > edgeReviewLimit && (
        <button className="button" onClick={onShowMoreEdges}>
          Show more connections ({edgeReviewLimit} of {reviewEdges.length})
        </button>
      )}
    </div>
  );
}
