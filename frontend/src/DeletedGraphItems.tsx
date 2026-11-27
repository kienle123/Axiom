import { useEffect, useState } from 'react';
import { RotateCcw } from 'lucide-react';
import Modal from './Modal';
import { api } from './api';

type DeletedItem = {
  id: string;
  kind: 'node' | 'edge';
  document_id: string | null;
  name: string;
  version: number;
  graph_version: number;
  deleted_at: string;
  blocked_by: string[];
};
export default function DeletedGraphItems({
  documentId,
  onClose,
  onChanged,
}: {
  documentId: string | null;
  onClose: () => void;
  onChanged: () => Promise<unknown>;
}) {
  const [items, setItems] = useState<DeletedItem[]>([]),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [loaded, setLoaded] = useState(false);
  async function load() {
    try {
      setItems(
        await api<DeletedItem[]>(
          `/graph/deleted${documentId ? '?document_id=' + encodeURIComponent(documentId) : ''}`,
        ),
      );
      setLoaded(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not load deleted items.');
    }
  }
  useEffect(() => {
    void load();
  }, [documentId]);
  async function restore(item: DeletedItem) {
    setBusy(true);
    setError('');
    try {
      await api(`/graph/deleted/${item.kind}/${item.id}/restore`, {
        method: 'POST',
        body: JSON.stringify({ expected_version: item.version, expected_graph_version: item.graph_version }),
      });
      await onChanged();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not restore the item.');
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title="Deleted graph items"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <p className="modal-description">
        Deleting a node hides its connected links. Restoring it brings those links back, except links you
        deleted separately. Original papers and extraction history are retained.
      </p>
      {error && (
        <p role="alert" className="error-copy">
          {error}
        </p>
      )}
      {loaded && !items.length && (
        <p className="subtle">No deleted items {documentId ? 'in this paper' : 'in this workspace'}.</p>
      )}
      <div className="deleted-graph-list">
        {items.map((item) => (
          <article key={item.id}>
            <div>
              <span className="eyebrow">{item.kind === 'node' ? 'Node' : 'Link'}</span>
              <strong>{item.name}</strong>
              <small>{new Date(item.deleted_at).toLocaleString()}</small>
              {!!item.blocked_by.length && <p className="subtle">Restore its connected nodes first.</p>}
            </div>
            <button
              className="button"
              disabled={busy || !!item.blocked_by.length}
              onClick={() => void restore(item)}
            >
              <RotateCcw size={14} />
              Restore
            </button>
          </article>
        ))}
      </div>
      <div className="modal-footer">
        <button className="button" disabled={busy} onClick={onClose}>
          Done
        </button>
      </div>
    </Modal>
  );
}
