import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import ExtractModal from '../components/ExtractModal';
import type { Paper } from '../types';

vi.mock('../SemanticRetrieval', () => ({
  SemanticSetup: ({ enabled, onChange }: { enabled: boolean; onChange: (v: boolean) => void }) => (
    <label>
      <input type="checkbox" checked={enabled} onChange={(e) => onChange(e.target.checked)} />
      Mock semantic setup
    </label>
  ),
}));

vi.mock('../SourceMath', () => ({
  default: () => <div>Mock source math</div>,
}));

const samplePaper: Paper = {
  id: 'doc-1',
  title: 'Sample Paper',
  authors: 'A. Researcher',
  pages: 12,
  filename: 'sample.pdf',
  candidates: 0,
  reviewed: 0,
  warnings: [],
  metadata: { page_sizes: [[612, 792]], parser: 'pymupdf' },
  project_ids: [],
};

function Harness({ modelConfigured, onExtract }: { modelConfigured: boolean; onExtract: () => void }) {
  const [mode, setMode] = useState<'offline' | 'model'>('offline');
  const [consent, setConsent] = useState(false);
  return (
    <ExtractModal
      paper={samplePaper}
      health={{ model_configured: modelConfigured, model: 'test-model', endpoint: 'http://localhost:11434' }}
      busy={false}
      mode={mode}
      paperKind="auto"
      consent={consent}
      useTex={true}
      useSemantic={false}
      onModeChange={setMode}
      onPaperKindChange={() => {}}
      onConsentChange={setConsent}
      onUseTexChange={() => {}}
      onUseSemanticChange={() => {}}
      onReload={async () => {}}
      onExtract={onExtract}
      onClose={() => {}}
    />
  );
}

describe('ExtractModal', () => {
  it('enables extraction in offline mode and invokes onExtract', async () => {
    const user = userEvent.setup();
    const onExtract = vi.fn();
    render(<Harness modelConfigured={true} onExtract={onExtract} />);

    const submit = screen.getByRole('button', { name: 'Propose knowledge' });
    expect(submit).toBeEnabled();
    await user.click(submit);
    expect(onExtract).toHaveBeenCalledTimes(1);
  });

  it('requires explicit transmission consent in configured model mode', async () => {
    const user = userEvent.setup();
    const onExtract = vi.fn();
    render(<Harness modelConfigured={true} onExtract={onExtract} />);

    await user.click(screen.getByRole('button', { name: /Model-assisted extraction/i }));
    const submit = screen.getByRole('button', { name: 'Propose knowledge' });
    expect(submit).toBeDisabled();

    const consentCheckbox = screen.getByRole('checkbox');
    await user.click(consentCheckbox);
    expect(submit).toBeEnabled();
  });

  it('shows setup guidance and disables submit when model is not configured', async () => {
    const user = userEvent.setup();
    render(<Harness modelConfigured={false} onExtract={() => {}} />);

    await user.click(screen.getByRole('button', { name: /Model-assisted extraction/i }));
    expect(screen.getByText('Configure a model server')).toBeInTheDocument();
    expect(screen.getByText(/AXIOM_MODEL_BASE_URL/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Propose knowledge' })).toBeDisabled();
  });
});
