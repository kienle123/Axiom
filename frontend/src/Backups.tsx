import { useEffect, useState } from 'react';
import { CheckCircle2, CloudUpload, LoaderCircle, RefreshCw } from 'lucide-react';
import { api } from './api';
import Modal from './Modal';

type Backup = {
  created_at: string;
  account_id: string;
  path: string;
  bytes: number;
  verified: boolean;
  cloud_status: string;
  warning?: string;
  counts: Record<string, number>;
};
type Status = {
  accounts: { id: string; label: string; path: string }[];
  running: boolean;
  last_backup: Backup | null;
  cloud_status: string;
};
const size = (bytes: number) =>
  bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / 1024 / 1024).toFixed(1)} MB`;

export default function Backups({ onClose }: { onClose: () => void }) {
  const [status, setStatus] = useState<Status | null>(null);
  const [account, setAccount] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState<Backup | null>(null);
  async function refresh() {
    try {
      const next = await api<Status>('/backups');
      setStatus(next);
      setAccount((current) =>
        next.accounts.some((a) => a.id === current)
          ? current
          : next.accounts.some((a) => a.id === next.last_backup?.account_id)
            ? next.last_backup!.account_id
            : next.accounts.length === 1
              ? next.accounts[0].id
              : '',
      );
    } catch (e) {
      setError(String(e));
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  useEffect(() => {
    if (!status?.running && !busy) return;
    const timer = setInterval(() => void refresh(), 2000);
    return () => clearInterval(timer);
  }, [status?.running, busy]);
  async function backup() {
    setBusy(true);
    setError('');
    setSaved(null);
    try {
      const result = await api<Backup>('/backups', {
        method: 'POST',
        body: JSON.stringify({ account_id: account }),
      });
      setSaved(result);
      await refresh();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  const running = busy || !!status?.running;
  const last = saved ?? status?.last_backup;
  const selected = status?.accounts.find((a) => a.id === account);
  return (
    <Modal title="Back up to Google Drive" onClose={onClose} className="backups-modal">
      <p className="modal-description">
        Save your papers, knowledge graphs, projects, edits and saved math sources in a verified backup. Your
        working library stays on this computer.
      </p>
      <div className="backup-account-row">
        <label className="field-label">
          Google Drive account
          <select
            value={account}
            disabled={running || !status?.accounts.length}
            onChange={(e) => setAccount(e.target.value)}
          >
            <option value="">Choose an account</option>
            {status?.accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.label}
              </option>
            ))}
          </select>
        </label>
        <button
          className="button"
          disabled={running}
          onClick={() => void refresh()}
          aria-label="Refresh Google Drive accounts"
        >
          <RefreshCw size={15} />
          Refresh
        </button>
      </div>
      {status && !status.accounts.length && (
        <p className="backup-note">
          Open Google Drive for desktop and sign in, then refresh. No Google API key is needed.
        </p>
      )}
      {selected && (
        <p className="backup-destination">
          <strong>Save to</strong>
          <span>{selected.path}</span>
        </p>
      )}
      <p className="backup-note">
        Each backup is a full ZIP snapshot and uses additional storage. Previous backups are kept. Model keys,
        logs and rebuildable caches are excluded. Backups contain your research text and PDFs; access follows
        the destination folder’s Google Drive permissions.
      </p>
      {error && (
        <p role="alert" className="error-copy">
          {error}
        </p>
      )}
      {running && (
        <p className="backup-progress" role="status">
          <LoaderCircle size={17} className="spin" />
          Creating and checking the backup. You can continue using Axiom.
        </p>
      )}
      {last && (
        <div className="backup-result" role="status">
          <strong>
            <CheckCircle2 size={17} />
            {saved ? 'Backup saved and verified' : 'Last verified local backup'}
          </strong>
          <p>
            {new Date(last.created_at).toLocaleString()} · {size(last.bytes)} · {last.counts.documents ?? 0}{' '}
            {(last.counts.documents ?? 0) === 1 ? 'paper' : 'papers'}
          </p>
          <p className="backup-path">{last.path}</p>
          <p>Check Google Drive for desktop to confirm the upload has finished.</p>
          {last.warning && <p>{last.warning}</p>}
        </div>
      )}
      <details className="backup-restore">
        <summary>How to restore a backup</summary>
        <p>
          Download the ZIP and verify it with <code>scripts/ops/backup_workspace.py</code>. Extract it into a
          new folder, then follow <code>docs/BACKUPS.md</code> to restore with Axiom stopped. Keep your
          current library until the restored copy has been checked.
        </p>
      </details>
      <div className="modal-footer">
        <button className="button" onClick={onClose}>
          Close
        </button>
        <button className="button primary" disabled={running || !account} onClick={() => void backup()}>
          <CloudUpload size={16} />
          {running ? 'Backing up…' : 'Back up now'}
        </button>
      </div>
    </Modal>
  );
}
