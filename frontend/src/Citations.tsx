import { createContext, useContext, useState } from 'react';
import { ArrowUpRight, ExternalLink, Link2 } from 'lucide-react';
import { api } from './api';
import { MathText } from './MathText';
import { mathSegments, mathLayoutSegments, type MathSegment } from './mathSegments';
import Modal from './Modal';
import type { Citation, Paper } from './types';

interface CitationContextType {
  citations: Citation[];
  open: (labels?: string[]) => void;
}
export const CitationContext = createContext<CitationContextType>({ citations: [], open: () => {} });

/** Never split explicit math delimiters, so matrix brackets aren't mistaken for citations. */
export function CitedText({ text, raw = false }: { text: string; raw?: boolean }) {
  const context = useContext(CitationContext);
  const pieces = (raw ? mathSegments(text) : mathLayoutSegments(text)).flatMap<MathSegment>((part) =>
    part.kind === 'math'
      ? [part]
      : part.source
          .split(/(\[\d+(?:\s*[-–,]\s*\d+)*\])/g)
          .map((source) => ({ kind: 'text' as const, source })),
  );
  // Keep prose, citations and equations in one text flow inside flex/grid cards.
  return (
    <span className={`cited-text${raw ? ' raw-source-text' : ''}`}>
      {pieces.map((part, i) => {
        const piece = part.source;
        if (part.kind === 'math')
          return raw ? <span key={i}>{piece}</span> : <MathText key={i} text={piece} />;
        if (/^\[\d+(?:\s*[-–,]\s*\d+)*\]$/.test(piece)) {
          const labels: string[] = [];
          for (const part of piece.slice(1, -1).split(',')) {
            const range = part.trim().split(/[-–]/).map(Number);
            if (range.length === 2 && range[1] >= range[0] && range[1] - range[0] <= 100)
              for (let n = range[0]; n <= range[1]; n++) labels.push(String(n));
            else if (range.length === 1) labels.push(String(range[0]));
          }
          if (labels.length)
            return (
              <button
                type="button"
                className="citation-marker nodrag nopan"
                key={i}
                onClick={(e) => {
                  e.stopPropagation();
                  context.open(labels);
                }}
                aria-label={`View citation ${piece}`}
              >
                {piece}
              </button>
            );
        }
        return raw ? <span key={i}>{piece}</span> : <MathText key={i} text={piece} />;
      })}
    </span>
  );
}

export function CitationViewer({
  paper,
  papers,
  citations,
  labels,
  onClose,
  onSource,
  onPaper,
  onChanged,
}: {
  paper: Paper;
  papers: Paper[];
  citations: Citation[];
  labels: string[] | null;
  onClose: () => void;
  onSource: (id: string) => void;
  onPaper: (paper: Paper) => void;
  onChanged: () => Promise<void>;
}) {
  const [query, setQuery] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const matches = citations.filter(
    (c) =>
      (!labels || labels.includes(c.label)) &&
      (!query || c.raw_text.toLowerCase().includes(query.toLowerCase()) || c.label === query),
  );
  async function link(c: Citation, id: string) {
    setSaving(true);
    setError('');
    try {
      await api(`/citations/${c.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ expected_version: c.version, linked_document_id: id || null }),
      });
      await onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save citation link');
    } finally {
      setSaving(false);
    }
  }
  return (
    <Modal
      className="citation-viewer"
      title={labels ? `Citation ${labels.map((l) => `[${l}]`).join(', ')}` : 'References'}
      onClose={onClose}
    >
      <p className="modal-description">{paper.title}</p>
      <input
        className="reference-search"
        placeholder="Search references…"
        aria-label="Search references"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      {error && (
        <p role="alert" className="error-copy">
          {error}
        </p>
      )}
      {!matches.length && (
        <div className="citation-empty">
          <p>No parsed reference {labels ? 'matches this marker' : 'is available'}.</p>
          <p className="subtle">
            PDF parsing can miss superscripts, author–year citations, or split bibliography entries. Inspect
            the original PDF; no reference metadata has been invented.
          </p>
          <a className="text-button" href={`/api/documents/${paper.id}/pdf`} target="_blank" rel="noreferrer">
            Open original PDF <ExternalLink size={13} />
          </a>
        </div>
      )}
      <div className="reference-list">
        {matches.map((c) => (
          <article key={c.id} className="reference-card">
            <div className="reference-top">
              <span className="badge source">[{c.label}]</span>
              <span className="subtle">Bibliography · p. {Array.from(new Set(c.pages)).join(', ')}</span>
            </div>
            {citations.filter((other) => other.label === c.label).length > 1 && (
              <p className="citation-ambiguity">
                This label occurs more than once. Check the section and source before choosing a reference.
              </p>
            )}
            <p className="reference-text">{c.raw_text}</p>
            <div className="reference-actions">
              <button
                className="text-button"
                onClick={() => {
                  onSource(c.anchors[0].passage_id);
                  onClose();
                }}
              >
                View bibliography passage <ArrowUpRight size={13} />
              </button>
              {c.url && /^https?:\/\//.test(c.url) && (
                <a className="text-button" href={c.url} target="_blank" rel="noreferrer">
                  {c.doi ? 'Open DOI' : c.arxiv ? 'Open arXiv' : 'Open reference link'}
                  <ExternalLink size={13} />
                </a>
              )}
            </div>
            <label className="field-label">
              <span>
                <Link2 size={12} /> Link to an imported paper (your selection)
              </span>
              <select
                disabled={saving}
                value={c.linked_document_id ?? ''}
                onChange={(e) => void link(c, e.target.value)}
              >
                <option value="">Not linked to a local paper</option>
                {papers
                  .filter((p) => p.id !== paper.id)
                  .map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.title}
                    </option>
                  ))}
              </select>
            </label>
            {c.linked_document_id && (
              <button
                className="button"
                onClick={() => {
                  const target = papers.find((p) => p.id === c.linked_document_id);
                  if (target) {
                    onPaper(target);
                    onClose();
                  }
                }}
              >
                Open cited paper’s knowledge graph <ArrowUpRight size={14} />
              </button>
            )}
          </article>
        ))}
      </div>
      <p className="subtle">
        References are parsed locally from source text. Linking a paper does not validate its claims or imply
        scientific support.
      </p>
    </Modal>
  );
}
