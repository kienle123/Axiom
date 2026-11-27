import { useState } from 'react';
import { Link2, Trash2 } from 'lucide-react';
import Modal from './Modal';
import { api } from './api';
import { nodeName } from './graphPresentation';
import {
  edgeOrigin,
  edgeOriginLabel,
  humanize,
  relations,
  type Graph,
  type GraphEdge,
  type GraphNode,
} from './types';

export default function LinkEditor({
  edge,
  initial,
  nodes,
  graph,
  onClose,
  onChanged,
}: {
  edge?: GraphEdge;
  initial: { source: string; target: string };
  nodes: GraphNode[];
  graph: Graph;
  onClose: () => void;
  onChanged: () => Promise<unknown>;
}) {
  const [draft, setDraft] = useState({
    source: edge?.source ?? initial.source,
    target: edge?.target ?? initial.target,
    type: edge?.type ?? 'requires',
    rationale: edge?.rationale ?? '',
  });
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(''),
    [deleting, setDeleting] = useState(false);
  const choices = nodes.filter((n) => n.type !== 'source' && (!edge || edge.candidate || !n.candidate));
  const pending = choices.some((n) => [draft.source, draft.target].includes(n.id) && n.candidate);
  async function save() {
    setBusy(true);
    setError('');
    try {
      await api(edge ? `/edges/${edge.id}` : '/edges', {
        method: edge ? 'PATCH' : 'POST',
        body: JSON.stringify({
          ...draft,
          ...(edge
            ? { expected_version: edge.version ?? 1, expected_graph_version: edge.graph_version ?? 0 }
            : {}),
        }),
      });
      await onChanged();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not save the link.');
    } finally {
      setBusy(false);
    }
  }
  async function remove() {
    if (!edge) return;
    setBusy(true);
    setError('');
    try {
      await api(`/graph/edges/${edge.id}`, {
        method: 'DELETE',
        body: JSON.stringify({
          expected_version: edge.version ?? 1,
          expected_graph_version: edge.graph_version ?? 0,
        }),
      });
      await onChanged();
      onClose();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not delete the link.');
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      title={edge ? 'Edit link' : 'Add a link'}
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <p className="modal-description">
        Read the relationship as “From [relationship] To.” The graph places prerequisites before results.
      </p>
      {edge && (
        <p className="link-editor-origin">
          <span className={`edge-origin-pill ${edgeOrigin(edge)}`}>{edgeOriginLabel(edge)}</span>
        </p>
      )}
      <label className="field-label">
        From
        <select
          disabled={busy}
          value={draft.source}
          onChange={(e) => setDraft((d) => ({ ...d, source: e.target.value }))}
        >
          <option value="">Choose a node</option>
          {choices.map((n) => (
            <option key={n.id} value={n.id}>
              {nodeName(n, graph)} · {n.candidate ? 'pending' : 'reviewed'}
            </option>
          ))}
        </select>
      </label>
      <label className="field-label">
        Relationship
        <select
          disabled={busy}
          value={draft.type}
          onChange={(e) => setDraft((d) => ({ ...d, type: e.target.value }))}
        >
          {relations
            .filter((r) => r !== 'reported_in')
            .map((r) => (
              <option key={r} value={r}>
                {humanize(r)}
              </option>
            ))}
        </select>
      </label>
      <label className="field-label">
        To
        <select
          disabled={busy}
          value={draft.target}
          onChange={(e) => setDraft((d) => ({ ...d, target: e.target.value }))}
        >
          <option value="">Choose a node</option>
          {choices.map((n) => (
            <option key={n.id} value={n.id}>
              {nodeName(n, graph)} · {n.candidate ? 'pending' : 'reviewed'}
            </option>
          ))}
        </select>
      </label>
      <label className="field-label">
        Rationale
        <textarea
          disabled={busy}
          rows={3}
          value={draft.rationale}
          onChange={(e) => setDraft((d) => ({ ...d, rationale: e.target.value }))}
        />
      </label>
      <p className="subtle">
        {pending
          ? 'This link stays pending until both nodes and the link are reviewed.'
          : 'This is your recorded interpretation, not automatic scientific validation.'}
        {edge &&
          ' Changing its direction, endpoints or type keeps the original evidence in history and clears it from the corrected link.'}
      </p>
      {error && (
        <p role="alert" className="error-copy">
          {error}
        </p>
      )}
      {deleting && (
        <div className="graph-delete-confirm">
          <p>
            Delete this link from the graph? You can restore it from Deleted items. Its history is retained.
          </p>
          <button className="button danger" disabled={busy} onClick={() => void remove()}>
            Delete link
          </button>
          <button className="button" disabled={busy} onClick={() => setDeleting(false)}>
            Keep link
          </button>
        </div>
      )}
      <div className="modal-footer graph-editor-footer">
        {edge && !deleting && (
          <button className="button danger" disabled={busy} onClick={() => setDeleting(true)}>
            <Trash2 size={14} />
            Delete
          </button>
        )}
        <button className="button" disabled={busy} onClick={onClose}>
          Cancel
        </button>
        <button
          className="button primary"
          disabled={
            busy ||
            !draft.source ||
            !draft.target ||
            draft.source === draft.target ||
            draft.rationale.trim().length < 3
          }
          onClick={() => void save()}
        >
          <Link2 size={14} />
          {busy ? 'Saving…' : 'Save link'}
        </button>
      </div>
    </Modal>
  );
}
