import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { CitationContext } from '../Citations';
import Inspector from '../Inspector';
import type { GraphNode, Knowledge, NodePresentation, Passage } from '../types';

const sampleNode: GraphNode = {
  id: 'node-1',
  document_id: 'doc-1',
  version: 2,
  graph_version: 1,
  candidate: true,
  review_status: 'pending',
  created_at: '2026-11-26T00:00:00Z',
  name: 'Spectral gap bound',
  summary: 'Lower bound on spectral gap.',
  type: 'theorem',
  statement: 'Theorem 1. The spectral gap is at least $\\gamma > 0$.',
  original_statement: 'Theorem 1. The spectral gap is at least gamma > 0.',
  domain: 'mathematics',
  concepts: ['spectral gap'],
  assumptions: ['Ergodicity holds'],
  conditions: 'finite temperature',
  parameters: 'gamma',
  units: '1/s',
  uncertainty: 'unknown',
  latex: null,
  interpretation: 'author_assertion',
  anchors: [{ passage_id: 'p-1', quote: 'Theorem 1. The spectral gap...' }],
  evaluations: {
    extraction_fidelity: 'unknown',
    evidence_quality: 'unknown',
    scientific_validity: 'unknown',
  },
  notes: '',
};

const samplePassage: Passage = {
  id: 'p-1',
  page: 3,
  bbox: [10, 20, 300, 120],
  text: 'Theorem 1. The spectral gap is at least gamma > 0.',
};

describe('Inspector', () => {
  it('renders node metadata, triggers review/source actions, and validates/saves edits', async () => {
    const user = userEvent.setup();
    const onSave = vi.fn<
      (knowledge: Knowledge, note: string, presentation: NodePresentation) => Promise<void>
    >(async () => {});
    const onReview = vi.fn(async () => {});
    const onSource = vi.fn();

    render(
      <CitationContext.Provider value={{ citations: [], open: () => {} }}>
        <Inspector
          node={sampleNode}
          graph={{ nodes: [sampleNode], edges: [] }}
          passages={[samplePassage]}
          busy={false}
          onClose={() => {}}
          onSave={onSave}
          onReview={onReview}
          onSource={onSource}
          onSelect={() => {}}
          onReviewEdge={async () => {}}
          onEditEdge={() => {}}
          onDelete={() => {}}
          onTrace={() => {}}
        />
      </CitationContext.Provider>,
    );

    expect(screen.getByText('Spectral gap bound')).toBeInTheDocument();
    expect(screen.getByText(/Unreviewed · p\. 3/)).toBeInTheDocument();

    await user.click(screen.getAllByRole('button', { name: 'View in source' })[0]);
    expect(onSource).toHaveBeenCalledWith('p-1');

    await user.click(screen.getByRole('button', { name: 'Accept candidate' }));
    expect(onReview).toHaveBeenCalledWith('accept');

    await user.click(screen.getByRole('button', { name: 'Edit knowledge' }));
    const statementBox = screen.getByLabelText('Canonical statement');
    await user.clear(statementBox);
    await user.type(statementBox, 'ab');
    expect(screen.getByRole('button', { name: 'Save changes' })).toBeDisabled();

    await user.clear(statementBox);
    await user.type(statementBox, 'Theorem 1. Updated spectral gap bound.');
    const nameInput = screen.getByLabelText('Node name');
    await user.clear(nameInput);
    await user.type(nameInput, 'Updated bound');

    await user.click(screen.getByRole('button', { name: 'Save changes' }));
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave).toHaveBeenCalledWith(
      expect.objectContaining({ statement: 'Theorem 1. Updated spectral gap bound.' }),
      '',
      {
        name: 'Updated bound',
        summary: 'Lower bound on spectral gap.',
        expected_graph_version: 1,
      },
    );
  });
});
