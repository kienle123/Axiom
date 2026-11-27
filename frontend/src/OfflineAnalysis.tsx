import { useEffect, useState } from 'react';
import { ArrowUpRight, Search, ShieldCheck } from 'lucide-react';
import { api } from './api';
import SourceMath from './SourceMath';
import { humanize, type SemanticReport } from './types';
import { SemanticEvidence } from './SemanticRetrieval';
type Issue = {
  kind: string;
  message: string;
  page?: number;
  excerpt?: string;
  anchors: { passage_id: string; quote: string }[];
};
type Preview = {
  version: string;
  nlp: { model: string; model_version: string; spacy: string };
  stats: {
    passages: number;
    units: number;
    chunks: number;
    nodes: number;
    edges: number;
    tokens: number;
    analysis_seconds: number;
    diagnostic_counts: Record<string, number>;
  };
  cache: { hit: boolean; seconds: number; database_bytes: number; path: string };
  limitations: string[];
  diagnostics: Issue[];
  total_diagnostics: number;
};
type Hit = {
  id: number;
  role: string;
  label: string;
  section: string;
  page: number;
  text: string;
  rank: number;
  anchors: { passage_id: string; quote: string }[];
};
export default function OfflineAnalysis({
  documentId,
  onSource,
  onProposeLink,
  onProposeTopLinks,
  proposing = false,
  onChanged,
  semantic,
  supportReport: externalSupportReport,
  supportLoading: externalSupportLoading,
}: {
  documentId: string;
  onSource: (id: string) => void;
  onProposeLink?: (sourcePassageId: string, targetPassageId: string) => void;
  onProposeTopLinks?: () => void;
  proposing?: boolean;
  onChanged?: () => Promise<unknown>;
  semantic?: SemanticReport;
  supportReport?: SemanticReport;
  supportLoading?: boolean;
}) {
  const [data, setData] = useState<Preview | null>(null),
    [error, setError] = useState(''),
    [loading, setLoading] = useState(true),
    [limit, setLimit] = useState(50),
    [query, setQuery] = useState(''),
    [hits, setHits] = useState<Hit[] | null>(null),
    [searching, setSearching] = useState(false),
    [localSupportReport, setLocalSupportReport] = useState<SemanticReport | null>(null),
    [localSupportLoading, setLocalSupportLoading] = useState(false);
  const usingExternalSupport = externalSupportReport !== undefined || externalSupportLoading !== undefined;
  useEffect(() => {
    let live = true;
    setLoading(true);
    setError('');
    api<Preview>(`/documents/${documentId}/analysis?limit=${limit}`)
      .then((d) => {
        if (live) setData(d);
      })
      .catch((e) => {
        if (live) setError(e.message);
      })
      .finally(() => {
        if (live) setLoading(false);
      });
    return () => {
      live = false;
    };
  }, [documentId, limit]);
  useEffect(() => {
    if (usingExternalSupport || semantic?.status === 'complete') {
      setLocalSupportReport(null);
      setLocalSupportLoading(false);
      return;
    }
    let live = true;
    setLocalSupportLoading(true);
    api<SemanticReport>(`/documents/${documentId}/analysis/support`)
      .then((r) => {
        if (live) setLocalSupportReport(r);
      })
      .catch(() => {
        if (live) setLocalSupportReport(null);
      })
      .finally(() => {
        if (live) setLocalSupportLoading(false);
      });
    return () => {
      live = false;
    };
  }, [documentId, semantic, usingExternalSupport]);
  useEffect(() => {
    setHits(null);
    setQuery('');
    setData(null);
    setLimit(50);
    setLocalSupportReport(null);
  }, [documentId]);
  const effectiveSupport =
    semantic?.status === 'complete' ? semantic : (externalSupportReport ?? localSupportReport ?? semantic);
  const effectiveSupportLoading = externalSupportLoading ?? localSupportLoading;
  async function search() {
    setSearching(true);
    setError('');
    try {
      const r = await api<{ results: Hit[] }>(
        `/documents/${documentId}/analysis/search?q=${encodeURIComponent(query)}`,
      );
      setHits(r.results);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Search failed');
    } finally {
      setSearching(false);
    }
  }
  return (
    <div className="offline-analysis">
      <div className="analysis-heading">
        <div>
          <span className="eyebrow">CPU SOURCE ANALYSIS</span>
          <h2>Inspect the gaps.</h2>
          <p>
            Check source structure, unresolved references and withheld connections. Preview and save
            source-math formatting below; scientific validity remains unassessed.
          </p>
        </div>
        <ShieldCheck size={25} />
      </div>
      {effectiveSupportLoading && !effectiveSupport && (
        <p role="status" className="subtle">
          Computing offline scattered-support bundles…
        </p>
      )}
      <SemanticEvidence
        report={effectiveSupport}
        title={
          semantic?.status === 'complete'
            ? 'Semantic + scattered-support candidates'
            : 'Offline scattered-support candidates'
        }
        defaultOpen={true}
        onSource={onSource}
        onProposeLink={onProposeLink}
        onProposeTopLinks={onProposeTopLinks}
        proposing={proposing}
      />
      <SourceMath documentId={documentId} onChanged={onChanged} />
      {error && (
        <p role="alert" className="error-copy">
          {error}
        </p>
      )}
      {loading && !data && (
        <p role="status" className="subtle">
          Analyzing locally with structural rules and spaCy…
        </p>
      )}
      {data && (
        <>
          <div className="analysis-stats">
            <div>
              <strong>{data.stats.units}</strong>
              <span>Structural units</span>
            </div>
            <div>
              <strong>{data.stats.chunks}</strong>
              <span>Search chunks</span>
            </div>
            <div>
              <strong>{data.stats.edges}</strong>
              <span>PDF-rule connections</span>
            </div>
            <div>
              <strong>{data.total_diagnostics}</strong>
              <span>Review notices</span>
            </div>
          </div>
          <div className="analysis-note">
            A source quote confirms where a connection came from. It does not establish that the reasoning is
            correct. Unreported implicit dependencies may still be missing.
          </div>
          <form
            className="analysis-search"
            onSubmit={(e) => {
              e.preventDefault();
              if (query.trim()) void search();
            }}
          >
            <input
              aria-label="Search source context"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Find an assumption, theorem or equation…"
            />
            <button className="button" disabled={searching || !query.trim()}>
              <Search size={15} />
              {searching ? 'Searching…' : 'Search source'}
            </button>
          </form>
          <p className="subtle">
            BM25 retrieves relevant context. Search rankings never create scientific edges.
          </p>
          {hits && (
            <section className="analysis-results">
              <h3>Source context</h3>
              {!hits.length ? (
                <p className="subtle">No matching source chunks.</p>
              ) : (
                hits.map((hit) => (
                  <article key={hit.id}>
                    <div className="analysis-result-meta">
                      <strong>
                        {humanize(hit.role)} {hit.label}
                      </strong>
                      <span>
                        p. {hit.page}
                        {hit.section ? ` · ${hit.section}` : ''}
                      </span>
                    </div>
                    <p>{hit.text}</p>
                    {hit.anchors[0] && (
                      <button className="text-button" onClick={() => onSource(hit.anchors[0].passage_id)}>
                        View in source <ArrowUpRight size={13} />
                      </button>
                    )}
                  </article>
                ))
              )}
            </section>
          )}
          <section className="analysis-issues">
            <h3>Rules, ambiguities and omissions</h3>
            <div className="analysis-counts">
              {Object.entries(data.stats.diagnostic_counts).map(([kind, count]) => (
                <span key={kind}>
                  {humanize(kind)} · {count}
                </span>
              ))}
            </div>
            {!data.diagnostics.length && (
              <p className="subtle">
                No rule notices were generated. This is not a guarantee of a complete or correct graph.
              </p>
            )}
            {data.diagnostics.map((issue, i) => (
              <article key={i}>
                <strong>
                  {humanize(issue.kind)}
                  {issue.page ? ` · p. ${issue.page}` : ''}
                </strong>
                <p>{issue.message}</p>
                {issue.excerpt && <blockquote>{issue.excerpt}</blockquote>}
                {issue.anchors[0] && (
                  <button className="text-button" onClick={() => onSource(issue.anchors[0].passage_id)}>
                    Inspect source cue <ArrowUpRight size={13} />
                  </button>
                )}
              </article>
            ))}
            {data.total_diagnostics > data.diagnostics.length && (
              <button
                className="button"
                disabled={loading || limit >= 300}
                onClick={() => setLimit((n) => Math.min(300, n + 100))}
              >
                Show more notices ({data.diagnostics.length} of {data.total_diagnostics})
              </button>
            )}
          </section>
          <details className="analysis-details">
            <summary>Processing details and limitations</summary>
            <p>
              {data.version} · spaCy {data.nlp.spacy} · {data.nlp.model} {data.nlp.model_version}
            </p>
            <p>
              {data.stats.passages} source blocks · {data.stats.tokens.toLocaleString()} parsed tokens ·{' '}
              {data.stats.analysis_seconds.toFixed(2)}s analysis ·{' '}
              {data.cache.hit ? 'Reused cached analysis' : 'Built cache'} in {data.cache.seconds.toFixed(2)}s
            </p>
            <p>
              Analysis cache file: <code>{data.cache.path}</code> ·{' '}
              {(data.cache.database_bytes / 1024 / 1024).toFixed(2)} MB allocated across cached papers and
              versions.
            </p>
            <ul>
              {data.limitations.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ul>
          </details>
        </>
      )}
    </div>
  );
}
