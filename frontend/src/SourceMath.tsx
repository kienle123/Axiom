import { useEffect, useState } from 'react';
import { Download, CheckCircle2, FileCode2 } from 'lucide-react';
import { api } from './api';
import { MathText } from './MathText';
type Plan = { id: string; version: number; before: string; after: string; math_count: number };
type Status = {
  source_error?: string;
  arxiv_id: string | null;
  ready: boolean;
  source: { sha256: string; url: string; unit_count: number; math_count: number } | null;
  plan: Plan[];
  report: {
    applied: { key: string }[];
    skipped: { key: string; reason: string }[];
    protected_nodes: number;
  } | null;
  tex?: { source: { arxiv_id: string; labels: number; uses: number } | null; error: string | null };
};
export default function SourceMath({
  documentId,
  onChanged,
  useTex,
  onUseTex,
}: {
  documentId: string;
  onChanged?: () => Promise<unknown>;
  useTex?: boolean;
  onUseTex?: (value: boolean) => void;
}) {
  const [data, setData] = useState<Status | null>(null),
    [busy, setBusy] = useState(''),
    [error, setError] = useState(''),
    [notice, setNotice] = useState('');
  async function refresh() {
    setData(await api<Status>(`/documents/${documentId}/source-math`));
  }
  useEffect(() => {
    let live = true;
    setData(null);
    setError('');
    setNotice('');
    api<Status>(`/documents/${documentId}/source-math`)
      .then((d) => {
        if (live) setData(d);
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [documentId]);
  async function download() {
    setBusy('Downloading source…');
    setError('');
    try {
      await api(`/documents/${documentId}/source-math`, {
        method: 'POST',
        body: JSON.stringify({ allow_download: true }),
      });
      await refresh();
      setNotice('Source saved. Future offline extractions will reuse its mathematical notation.');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy('');
    }
  }
  async function downloadTex() {
    setBusy('Downloading TeX…');
    setError('');
    setNotice('');
    try {
      await api(`/documents/${documentId}/source-tex`, {
        method: 'POST',
        body: JSON.stringify({ allow_download: true }),
      });
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy('');
    }
  }
  async function apply() {
    if (!data?.source) return;
    setBusy('Saving formatting…');
    setError('');
    try {
      const result = await api<{ formatted: number }>(`/documents/${documentId}/source-math/apply`, {
        method: 'POST',
        body: JSON.stringify({ source_sha256: data.source.sha256, node_ids: data.plan.map((p) => p.id) }),
      });
      await refresh();
      await onChanged?.();
      setNotice(
        `Formatted ${result.formatted} pending claims with revision history. Originals and review status are preserved.`,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy('');
    }
  }
  return (
    <section className="source-math-panel">
      <div className="source-math-title">
        <FileCode2 size={17} />
        <strong>Recover source mathematics</strong>
        {data?.ready && <span className="badge claim">SAVED LOCALLY</span>}
      </div>
      <p>
        PDF text can lose fractions, roots and scripts. Version-matched arXiv source supplies structured
        notation that Axiom can reuse offline.
      </p>
      {(error || data?.source_error) && (
        <p role="alert" className="error-copy">
          {error || data?.source_error}
        </p>
      )}
      {!data && !error && <p className="subtle">Checking local source availability…</p>}
      {data &&
        !data.ready &&
        (data.arxiv_id ? (
          <>
            <p className="subtle">
              Detected arXiv:{data.arxiv_id}. This one-time download requests its public HTML; your PDF is not
              uploaded.
            </p>
            <button className="button" disabled={!!busy} onClick={() => void download()}>
              <Download size={14} />
              {busy || 'Download original math'}
            </button>
          </>
        ) : (
          <p className="subtle">
            No unique versioned arXiv ID was found. Use “Read original typesetting” to inspect this PDF;
            automatic source recovery is unavailable.
          </p>
        ))}
      {data?.ready && (
        <>
          <p>
            <CheckCircle2 size={14} />{' '}
            {/^https:\/\/arxiv\.org\//i.test(data.source!.url) ? (
              <a href={data.source!.url} target="_blank" rel="noreferrer">
                arXiv:{data.arxiv_id}
              </a>
            ) : (
              <span>arXiv:{data.arxiv_id}</span>
            )}{' '}
            · {data.source!.unit_count} source units · {data.source!.math_count} math expressions
          </p>
          <p className="subtle">
            New offline extractions use this snapshot automatically. Existing edited and accepted claims stay
            as written.
          </p>
          {data.plan.length > 0 ? (
            <>
              <details className="source-math-plan">
                <summary>Preview formatting for {data.plan.length} untouched pending claims</summary>
                <p className="subtle">
                  Three examples are shown. Saving applies all {data.plan.length} eligible changes with
                  history. Original quotes, anchors, scientific assessments and relationships are preserved.
                </p>
                {data.plan.slice(0, 3).map((p) => (
                  <article key={p.id}>
                    <span className="eyebrow">FORMATTED SOURCE · {p.math_count} EXPRESSIONS</span>
                    <div>
                      <MathText text={p.after} />
                    </div>
                    <details>
                      <summary>Current extracted text</summary>
                      <p>{p.before}</p>
                    </details>
                  </article>
                ))}
              </details>
              <button className="button" disabled={!!busy} onClick={() => void apply()}>
                {busy || `Format ${data.plan.length} pending claims`}
              </button>
            </>
          ) : (
            <p className="subtle">No untouched pending claims are eligible for formatting.</p>
          )}
          {!!data.report?.skipped.length && (
            <p className="subtle">
              {data.report.skipped.length} pending nodes have no safe source match or contain unsupported
              structure. Their extracted text remains available for review.
            </p>
          )}
        </>
      )}
      {notice && (
        <p role="status" className="source-math-notice">
          {notice}
        </p>
      )}
      {data?.arxiv_id && (
        <div className="source-math-limit">
          <strong>TeX references</strong>
          {data.tex?.error && <p role="alert">{data.tex.error}</p>}
          {data.tex?.source ? (
            <p>
              {data.tex.source.labels} labeled results · {data.tex.source.uses} explicit reference cues ready
              for offline extraction.
            </p>
          ) : (
            <>
              <p>
                Download this arXiv version’s public TeX once to help resolve explicit references locally.
              </p>
              <button className="button" disabled={!!busy} onClick={() => void downloadTex()}>
                <Download size={14} />
                {busy === 'Downloading TeX…' ? busy : 'Download TeX references'}
              </button>
            </>
          )}
          {data.tex?.source && onUseTex && (
            <label className="consent">
              <input type="checkbox" checked={useTex} onChange={(event) => onUseTex(event.target.checked)} />
              <span>Use saved TeX references for this extraction</span>
            </label>
          )}
        </div>
      )}
    </section>
  );
}
