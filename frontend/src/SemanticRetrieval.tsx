import { useEffect, useState } from 'react';
import { ArrowUpRight, Download, Link2, Sparkles } from 'lucide-react';
import { api } from './api';
import { humanize, type SemanticReport } from './types';

type ModelStatus = { model: string; ready: boolean; supported: boolean; download_bytes: number };

export function SemanticSetup({
  enabled,
  onChange,
  disabled,
}: {
  enabled: boolean;
  onChange: (enabled: boolean) => void;
  disabled: boolean;
}) {
  const [status, setStatus] = useState<ModelStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    api<ModelStatus>('/semantic-model')
      .then((result) => {
        if (active) setStatus(result);
      })
      .catch((error) => {
        if (active) setError(error.message);
      });
    return () => {
      active = false;
    };
  }, []);
  async function setup() {
    setBusy(true);
    setError('');
    try {
      setStatus(
        await api<ModelStatus>('/semantic-model', {
          method: 'POST',
          body: JSON.stringify({ allow_download: true }),
        }),
      );
    } catch (error) {
      setError(error instanceof Error ? error.message : 'Model setup failed.');
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="source-math-panel">
      <strong>Semantic passage retrieval</strong>
      <p>
        MiniLM looks for related passages in this paper when a node is isolated or a reference is unresolved.
        Passage matches go to the Review inbox.
      </p>
      {status?.ready ? (
        <label className="consent">
          <input
            type="checkbox"
            checked={enabled}
            onChange={(event) => onChange(event.target.checked)}
            disabled={disabled}
          />
          <span>Use local MiniLM for this extraction</span>
        </label>
      ) : status?.supported ? (
        <>
          <p>
            One-time download from Hugging Face · {(status.download_bytes / 1e6).toFixed(1)} MB. Only model
            files are downloaded.
          </p>
          <button className="button" onClick={() => void setup()} disabled={busy || disabled}>
            <Download size={14} />
            {busy ? 'Downloading MiniLM…' : 'Download MiniLM'}
          </button>
        </>
      ) : status ? (
        <p>MiniLM is unavailable on this runtime. Standard offline extraction is available.</p>
      ) : (
        !error && <p role="status">Checking local model files…</p>
      )}
      {error && (
        <p className="error-copy" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

export function SemanticEvidence({
  report,
  onSource,
  onProposeLink,
  onProposeTopLinks,
  proposing = false,
  title = 'Semantic source candidates',
  defaultOpen = false,
}: {
  report?: SemanticReport;
  onSource: (id: string) => void;
  onProposeLink?: (sourcePassageId: string, targetPassageId: string) => void;
  onProposeTopLinks?: () => void;
  proposing?: boolean;
  title?: string;
  defaultOpen?: boolean;
}) {
  if (!report) return null;
  if (report.status === 'unavailable')
    return <p className="analysis-note">{report.message} Axiom ran standard offline extraction.</p>;
  const count = report.suggestions.reduce((sum, suggestion) => sum + suggestion.matches.length, 0);
  return (
    <details className="semantic-evidence" open={defaultOpen || undefined}>
      <summary>
        {title} · {count}
      </summary>
      {!count ? (
        <p>
          {report.status === 'no_queries'
            ? 'No isolated nodes or unresolved reference cues were available to search.'
            : report.model?.startsWith('offline-meta')
              ? 'No scattered-support candidates exceeded the relevance cutoff.'
              : 'MiniLM found no passages above the relevance cutoff.'}
        </p>
      ) : (
        <>
          <p>
            Compare the source cue and the suggested passages before deciding whether to add a scientific
            connection.
          </p>
          {onProposeTopLinks && (
            <div className="semantic-evidence-actions">
              <button className="button" disabled={proposing} onClick={() => onProposeTopLinks()}>
                <Sparkles size={14} />
                Propose top support links
              </button>
              <span className="subtle">
                Creates pending, unverified <code>requires</code> links (score ≥ 0.65, no cycles) for review.
              </span>
            </div>
          )}
          {report.suggestions.map((suggestion, index) => (
            <article className="semantic-suggestion" key={index}>
              <div className="analysis-result-meta">
                <strong>{humanize(suggestion.reason)}</strong>
                {suggestion.page && <span>p. {suggestion.page}</span>}
              </div>
              <blockquote>{suggestion.anchors[0].quote}</blockquote>
              <button className="text-button" onClick={() => onSource(suggestion.anchors[0].passage_id)}>
                Open source cue <ArrowUpRight size={13} />
              </button>
              {suggestion.matches.map((match) => (
                <div className="semantic-match" key={match.unit_id}>
                  <div className="analysis-result-meta">
                    <strong>
                      {humanize(match.role)} {match.label}
                    </strong>
                    <span>
                      p. {match.page} · similarity {match.score.toFixed(2)}
                      {match.facet ? ` · ${humanize(match.facet)}` : ''}
                      {match.channels?.length ? ` · ${match.channels.join('+')}` : ''}
                    </span>
                  </div>
                  {match.bridge && match.bridge.length > 0 && (
                    <p className="subtle">Bridge path: {match.bridge.join(' → ')}</p>
                  )}
                  {match.cycle_warning && (
                    <p className="subtle">
                      Note: connecting this candidate would form a cycle; inspect goal/premise direction.
                    </p>
                  )}
                  {match.anchors.map((anchor, index) => (
                    <div key={index}>
                      <blockquote>{anchor.quote}</blockquote>
                      <button className="text-button" onClick={() => onSource(anchor.passage_id)}>
                        Open matched passage <ArrowUpRight size={13} />
                      </button>
                    </div>
                  ))}
                  {onProposeLink && suggestion.anchors[0]?.passage_id && match.anchors[0]?.passage_id && (
                    <button
                      className="text-button"
                      onClick={() =>
                        onProposeLink(suggestion.anchors[0].passage_id, match.anchors[0].passage_id)
                      }
                    >
                      <Link2 size={13} /> Link in graph
                    </button>
                  )}
                </div>
              ))}
            </article>
          ))}
        </>
      )}
    </details>
  );
}
