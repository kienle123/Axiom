import { useEffect, useRef, useState } from 'react';
import {
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  Download,
  LoaderCircle,
  RefreshCw,
  Search,
} from 'lucide-react';
import { api } from './api';
import Modal from './Modal';
import type { Project } from './types';

type Item = {
  key: string;
  title: string;
  authors: string;
  date: string;
  doi: string;
  type: string;
  url: string;
  document_ids: string[];
};
type Attachment = { key: string; title: string; filename: string };
type Selection = {
  item: Item;
  attachments: Attachment[];
  attachment: string;
  loading: boolean;
  error: string;
};
type Result = { key: string; title: string; document_id?: string; error?: string };
type Status = {
  connected: boolean;
  message: string;
  setup?: string;
  version?: string;
  server_id?: string | null;
};
type Collection = { key: string; name: string; parent: string | null };

export default function ZoteroImporter({
  projects,
  projectId,
  onClose,
  onImported,
  onOpen,
}: {
  projects: Project[];
  projectId: string | null;
  onClose: () => void;
  onImported: () => Promise<unknown>;
  onOpen: (id: string) => void;
}) {
  const [status, setStatus] = useState<Status | null>(null);
  const [libraries, setLibraries] = useState<{ id: string; name: string }[]>([]);
  const [library, setLibrary] = useState('users/0');
  const [collections, setCollections] = useState<Collection[]>([]);
  const [collection, setCollection] = useState('');
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [start, setStart] = useState(0);
  const [page, setPage] = useState<{ items: Item[]; has_more: boolean }>({ items: [], has_more: false });
  const [selected, setSelected] = useState<Record<string, Selection>>({});
  const [destination, setDestination] = useState(projectId ?? '');
  const [results, setResults] = useState<Result[]>([]);
  const [checking, setChecking] = useState(false);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const stop = useRef(false);
  const epoch = useRef(0);
  const selectionEpoch = useRef(0);
  const count = Object.keys(selected).length;

  async function connect() {
    setChecking(true);
    setError('');
    setStatus(null);
    try {
      const s = await api<Status>('/zotero/status');
      setStatus(s);
      if (s.connected) setLibraries(await api('/zotero/libraries'));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not connect to Zotero');
    } finally {
      setChecking(false);
    }
  }
  useEffect(() => {
    void connect();
  }, []);
  useEffect(() => {
    const current = ++selectionEpoch.current;
    setSelected({});
    setResults([]);
    setCollection('');
    setStart(0);
    setCollections([]);
    if (!status?.connected) return;
    api<Collection[]>(`/zotero/collections?library=${encodeURIComponent(library)}`)
      .then((rows) => {
        if (current === selectionEpoch.current) setCollections(rows);
      })
      .catch((e) => {
        if (current === selectionEpoch.current) setError(e.message);
      });
  }, [library, status?.connected]);
  useEffect(() => {
    const current = ++epoch.current;
    setPage({ items: [], has_more: false });
    if (!status?.connected) return;
    setLoading(true);
    setError('');
    api<{ items: Item[]; has_more: boolean }>(
      `/zotero/items?${new URLSearchParams({ library, collection, q: search, start: String(start) })}`,
    )
      .then((rows) => {
        if (current === epoch.current) setPage(rows);
      })
      .catch((e) => {
        if (current === epoch.current) setError(e.message);
      })
      .finally(() => {
        if (current === epoch.current) setLoading(false);
      });
  }, [library, collection, search, start, status?.connected]);

  async function toggle(item: Item, checked: boolean) {
    if (!checked) {
      setSelected((s) => {
        const next = { ...s };
        delete next[item.key];
        return next;
      });
      return;
    }
    const current = selectionEpoch.current;
    setSelected((s) => ({
      ...s,
      [item.key]: { item, attachments: [], attachment: '', loading: true, error: '' },
    }));
    try {
      const attachments = await api<Attachment[]>(
        `/zotero/items/${item.key}/attachments?library=${encodeURIComponent(library)}`,
      );
      if (current !== selectionEpoch.current) return;
      setSelected((s) =>
        s[item.key]
          ? {
              ...s,
              [item.key]: {
                item,
                attachments,
                attachment: attachments.length === 1 ? attachments[0].key : '',
                loading: false,
                error: attachments.length
                  ? ''
                  : 'No PDF attachment. Attach a PDF in Zotero, then select this paper again.',
              },
            }
          : s,
      );
    } catch (e) {
      if (current === selectionEpoch.current)
        setSelected((s) =>
          s[item.key]
            ? {
                ...s,
                [item.key]: {
                  ...s[item.key],
                  loading: false,
                  error: e instanceof Error ? e.message : 'Could not load attachments',
                },
              }
            : s,
        );
    }
  }
  async function importSelected() {
    stop.current = false;
    setResults([]);
    setError('');
    const choices = Object.values(selected);
    const completed: Result[] = [];
    for (const [i, choice] of choices.entries()) {
      if (stop.current) break;
      setBusy(`Importing ${i + 1} of ${choices.length}…`);
      try {
        const result = await api<{ document_id: string; title: string }>('/zotero/import', {
          method: 'POST',
          body: JSON.stringify({
            library,
            item_key: choice.item.key,
            attachment_key: choice.attachment,
            project_id: destination || null,
            server_id: status?.server_id ?? null,
            expected_title: choice.item.title,
          }),
        });
        completed.push({ key: choice.item.key, title: result.title, document_id: result.document_id });
      } catch (e) {
        completed.push({
          key: choice.item.key,
          title: choice.item.title,
          error: e instanceof Error ? e.message : 'Import failed',
        });
      }
      setResults([...completed]);
    }
    try {
      await onImported();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not refresh the paper library');
    }
    setSelected((s) =>
      Object.fromEntries(
        Object.entries(s).filter(([key]) => !completed.some((r) => r.key === key && r.document_id)),
      ),
    );
    setPage((p) => ({
      ...p,
      items: p.items.map((item) => {
        const result = completed.find((r) => r.key === item.key && r.document_id);
        return result
          ? { ...item, document_ids: Array.from(new Set([...item.document_ids, result.document_id!])) }
          : item;
      }),
    }));
    setBusy('');
  }
  function collectionName(c: Collection) {
    const names = [c.name],
      seen = new Set([c.key]);
    let parent = c.parent;
    while (parent && !seen.has(parent)) {
      seen.add(parent);
      const next = collections.find((p) => p.key === parent);
      if (!next) break;
      names.unshift(next.name);
      parent = next.parent;
    }
    return names.join(' / ');
  }
  return (
    <Modal
      title="Import from Zotero"
      className="zotero-modal"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <p className="modal-description">
        Bring PDFs from Zotero into your research workspace. Your Zotero library stays unchanged; imported
        papers keep a link back to the original item.
      </p>
      <div className={`zotero-status ${status?.connected ? 'connected' : ''}`} role="status">
        <span>
          {checking ? (
            <LoaderCircle size={17} className="spin" />
          ) : status?.connected ? (
            <CheckCircle2 size={17} />
          ) : (
            <BookOpen size={17} />
          )}
        </span>
        <div>
          <strong>
            {checking
              ? 'Connecting to Zotero…'
              : status?.connected
                ? 'Zotero desktop connected'
                : 'Connect Zotero on this Mac'}
          </strong>
          <p>{status?.message ?? 'Checking the local Zotero application.'}</p>
        </div>
        <button className="button" disabled={checking || !!busy} onClick={() => void connect()}>
          <RefreshCw size={14} />
          Retry
        </button>
      </div>
      {error && (
        <p className="error-copy" role="alert">
          {error}
        </p>
      )}
      {status && !status.connected && (
        <div className="zotero-setup">
          <h3>One-time setup</h3>
          <ol>
            <li>Open Zotero.</li>
            <li>
              Go to <strong>Settings → Advanced</strong>.
            </li>
            <li>
              Enable <strong>Allow other applications on this computer to communicate with Zotero</strong>.
            </li>
            <li>
              Return here and choose <strong>Retry</strong>.
            </li>
          </ol>
          <p className="subtle">
            This enables local applications to read your Zotero library. No Zotero password or cloud API key
            is needed.
          </p>
        </div>
      )}
      {status?.connected && (
        <>
          <div className="zotero-filters">
            <label className="field-label">
              Zotero library
              <select value={library} disabled={!!busy} onChange={(e) => setLibrary(e.target.value)}>
                {libraries.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="field-label">
              Collection
              <select
                value={collection}
                disabled={!!busy}
                onChange={(e) => {
                  selectionEpoch.current++;
                  setCollection(e.target.value);
                  setStart(0);
                  setSelected({});
                }}
              >
                <option value="">All collections</option>
                {collections.map((c) => (
                  <option key={c.key} value={c.key}>
                    {collectionName(c)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field-label">
              Import into Axiom
              <select value={destination} disabled={!!busy} onChange={(e) => setDestination(e.target.value)}>
                <option value="">Paper library only</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <form
            className="zotero-search"
            onSubmit={(e) => {
              e.preventDefault();
              setSearch(query.trim());
              setStart(0);
            }}
          >
            <input
              aria-label="Search Zotero papers"
              placeholder="Search titles, authors, or year…"
              value={query}
              disabled={!!busy}
              onChange={(e) => setQuery(e.target.value)}
            />
            <button className="button" type="submit" disabled={!!busy}>
              <Search size={15} />
              Search
            </button>
          </form>
          {count > 0 && (
            <div className="zotero-selection">
              <span>
                {count} selected
                {Object.keys(selected).some((key) => !page.items.some((i) => i.key === key))
                  ? ' across pages'
                  : ''}
              </span>
              <button
                className="text-button"
                disabled={!!busy}
                onClick={() => {
                  selectionEpoch.current++;
                  setSelected({});
                }}
              >
                Clear selection
              </button>
            </div>
          )}
          <div className="zotero-items" aria-busy={loading}>
            {loading ? (
              <p className="subtle" role="status">
                Loading papers…
              </p>
            ) : !page.items.length ? (
              <p className="subtle">No papers found. Try another collection or search.</p>
            ) : (
              page.items.map((item) => (
                <article key={item.key} className="zotero-item">
                  <div className="zotero-item-top">
                    <label>
                      <input
                        type="checkbox"
                        aria-label={`Select ${item.title}`}
                        checked={!!selected[item.key]}
                        disabled={!!busy}
                        onChange={(e) => void toggle(item, e.target.checked)}
                      />
                      <span>
                        <strong>{item.title}</strong>
                        <small>
                          {[item.authors, item.date].filter(Boolean).join(' · ') || item.type}
                          {item.document_ids.length > 0 && (
                            <span className="zotero-imported">In Axiom already</span>
                          )}
                        </small>
                      </span>
                    </label>
                    {/^zotero:\/\/select\//i.test(item.url) && (
                      <a className="text-button" href={item.url} title="Open in Zotero">
                        <ArrowUpRight size={16} />
                        <span className="sr-only">Open in Zotero</span>
                      </a>
                    )}
                  </div>
                  {selected[item.key] && (
                    <div className="zotero-attachment">
                      {selected[item.key].loading ? (
                        <p className="subtle">Finding PDF attachments…</p>
                      ) : selected[item.key].error ? (
                        <p className="error-copy" role="alert">
                          {selected[item.key].error}
                        </p>
                      ) : (
                        <label className="field-label">
                          PDF to import
                          <select
                            aria-label={`PDF for ${item.title}`}
                            value={selected[item.key].attachment}
                            disabled={!!busy}
                            onChange={(e) => {
                              const attachment = e.target.value;
                              setSelected((s) => ({ ...s, [item.key]: { ...s[item.key], attachment } }));
                            }}
                          >
                            <option value="">Choose a PDF attachment</option>
                            {selected[item.key].attachments.map((a) => (
                              <option key={a.key} value={a.key}>
                                {a.title} — {a.filename}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                    </div>
                  )}
                </article>
              ))
            )}
          </div>
          <div className="zotero-pagination">
            <button
              className="button"
              disabled={start === 0 || loading || !!busy}
              onClick={() => setStart((n) => Math.max(0, n - 40))}
            >
              Previous
            </button>
            <span>Page {Math.floor(start / 40) + 1}</span>
            <button
              className="button"
              disabled={!page.has_more || loading || !!busy}
              onClick={() => setStart((n) => n + 40)}
            >
              Next
            </button>
          </div>
          {results.length > 0 && (
            <div className="zotero-results" aria-live="polite">
              <h3>Import results</h3>
              {results.map((r) => (
                <div key={r.key}>
                  <strong>{r.title}</strong>
                  {r.error ? (
                    <p className="error-copy">{r.error}</p>
                  ) : (
                    <button
                      className="text-button"
                      onClick={() => {
                        onOpen(r.document_id!);
                        onClose();
                      }}
                    >
                      Imported · Open paper graph <ArrowUpRight size={14} />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
          <p className="subtle">
            PDFs must be available on this Mac (up to 25 MB / 300 pages). Reimporting an unchanged PDF reuses
            its existing graph. A changed PDF becomes a separate document, preserving previous claims.
          </p>
        </>
      )}
      <div className="modal-footer">
        <button className="button" disabled={!!busy} onClick={onClose}>
          Done
        </button>
        {busy ? (
          <>
            <span role="status">{busy}</span>
            <button
              className="button"
              onClick={() => {
                stop.current = true;
              }}
            >
              Stop after current paper
            </button>
          </>
        ) : (
          status?.connected && (
            <button
              className="button primary"
              disabled={
                !count || Object.values(selected).some((s) => s.loading || !!s.error || !s.attachment)
              }
              onClick={() => void importSelected()}
            >
              <Download size={15} />
              Import {count || ''} selected
            </button>
          )
        )}
      </div>
    </Modal>
  );
}
