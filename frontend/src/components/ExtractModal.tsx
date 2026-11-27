import { CircleHelp, ShieldCheck, Sparkles } from 'lucide-react';
import type { Health } from '../hooks/useWorkspace';
import Modal from '../Modal';
import { SemanticSetup } from '../SemanticRetrieval';
import SourceMath from '../SourceMath';
import type { Paper } from '../types';

export type PaperStructureKind = 'auto' | 'proof' | 'derivation' | 'experimental' | 'mixed';

type ExtractModalProps = {
  paper: Paper | null;
  health: Health | null;
  busy: boolean;
  mode: 'offline' | 'model';
  paperKind: PaperStructureKind;
  consent: boolean;
  useTex: boolean;
  useSemantic: boolean;
  onModeChange: (mode: 'offline' | 'model') => void;
  onPaperKindChange: (kind: PaperStructureKind) => void;
  onConsentChange: (consent: boolean) => void;
  onUseTexChange: (useTex: boolean) => void;
  onUseSemanticChange: (useSemantic: boolean) => void;
  onReload: () => Promise<unknown>;
  onExtract: () => void;
  onClose: () => void;
};

export default function ExtractModal({
  paper,
  health,
  busy,
  mode,
  paperKind,
  consent,
  useTex,
  useSemantic,
  onModeChange,
  onPaperKindChange,
  onConsentChange,
  onUseTexChange,
  onUseSemanticChange,
  onReload,
  onExtract,
  onClose,
}: ExtractModalProps) {
  return (
    <Modal
      title="Extract scientific knowledge"
      onClose={() => {
        if (!busy) onClose();
      }}
    >
      <p className="modal-description">
        Create reviewable proposals from {paper ? 'this paper' : 'a local PDF'}. Original passages and
        extraction settings are preserved.
      </p>
      <div className="mode-options">
        <button
          className={mode === 'offline' ? 'selected' : ''}
          onClick={() => {
            onModeChange('offline');
            onConsentChange(false);
          }}
        >
          <ShieldCheck size={21} />
          <strong>Offline suggestions</strong>
          <span>
            Structural chunks, scoped references, spaCy grammar rules and source-backed proposals. Runs on
            your CPU.
          </span>
          <span className="badge">READY TO USE</span>
        </button>
        <button className={mode === 'model' ? 'selected' : ''} onClick={() => onModeChange('model')}>
          <Sparkles size={21} />
          <strong>Model-assisted extraction</strong>
          <span>
            Atomic assertions, conditions, and candidate relationships through your configured provider.
          </span>
          <span className="badge">{health?.model_configured ? 'CONFIGURED' : 'SETUP REQUIRED'}</span>
        </button>
      </div>
      <label className="field-label">
        Paper structure
        <select value={paperKind} onChange={(e) => onPaperKindChange(e.target.value as PaperStructureKind)}>
          <option value="auto">Identify from the source</option>
          <option value="proof">Proof-based theory: theorems, lemmas and proofs</option>
          <option value="derivation">Theory: models, assumptions and derivations</option>
          <option value="experimental">Experimental: performed experiments and reported claims</option>
          <option value="mixed">Mixed theory and experiment</option>
        </select>
      </label>
      <p className="subtle">
        The selected structure guides extraction. Relationships need explicit source evidence; missing
        dependencies remain gaps for review.
      </p>
      {mode === 'model' && (
        <div className="provider-info">
          {health?.model_configured ? (
            <>
              <p>
                <strong>{health.model}</strong>
                <br />
                {health.endpoint}
              </p>
              <label className="consent">
                <input
                  type="checkbox"
                  checked={consent}
                  onChange={(e) => onConsentChange(e.target.checked)}
                />
                <span>
                  Send selected source passages (up to 28,000 characters, including later proof/derivation
                  sections when available) to this endpoint for this extraction.
                </span>
              </label>
            </>
          ) : (
            <>
              <strong>Configure a model server</strong>
              <p>
                Set these environment variables before starting the backend. Compatible local servers and
                remote APIs can use the same adapter.
              </p>
              <pre>
                AXIOM_MODEL_BASE_URL
                <br />
                AXIOM_MODEL
                <br />
                AXIOM_MODEL_API_KEY (if needed)
              </pre>
              <p>See the README for setup. Keys remain on the backend.</p>
            </>
          )}
        </div>
      )}
      {mode === 'offline' && paper && (
        <>
          <SemanticSetup enabled={useSemantic} onChange={onUseSemanticChange} disabled={busy} />
          <SourceMath documentId={paper.id} onChanged={onReload} useTex={useTex} onUseTex={onUseTexChange} />
        </>
      )}
      <div className="modal-note">
        <CircleHelp size={16} />
        <span>
          All proposals start unreviewed, with unknown scientific validity. Offline mode uses cached
          structural units and grammatical cues, with gaps visible under Analysis &amp; gaps. Model mode
          receives a bounded excerpt of up to 28,000 characters. Neither checks proofs or establishes
          scientific validity.
        </span>
      </div>
      <div className="modal-footer">
        <button className="button" disabled={busy} onClick={onClose}>
          Cancel
        </button>
        <button
          className="button primary"
          onClick={onExtract}
          disabled={busy || !paper || (mode === 'model' && (!health?.model_configured || !consent))}
        >
          <Sparkles size={15} />
          Propose knowledge
        </button>
      </div>
    </Modal>
  );
}
