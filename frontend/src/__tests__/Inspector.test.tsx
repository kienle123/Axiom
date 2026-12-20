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
    expect(screen.getByText('No connection recorded.')).toBeInTheDocument();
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

  it('groups parallel links into 1 prerequisite count with Why does this follow disclosure', () => {
    const premise: GraphNode = {
      ...sampleNode,
      id: 'node-exp',
      type: 'experiment',
      name: '1.3 km NV Bell setup',
    };
    render(
      <CitationContext.Provider value={{ citations: [], open: () => {} }}>
        <Inspector
          node={sampleNode}
          graph={{
            nodes: [sampleNode, premise],
            edges: [
              {
                id: 'e-1',
                source: 'node-1',
                target: 'node-exp',
                type: 'measured_by',
                rationale: 'Direct correlator measurement.',
              },
              {
                id: 'e-2',
                source: 'node-1',
                target: 'node-exp',
                type: 'tested_by',
                rationale: 'Tests loophole geometry.',
              },
            ],
          }}
          passages={[samplePassage]}
          busy={false}
          onClose={() => {}}
          onSave={async () => {}}
          onReview={async () => {}}
          onSource={() => {}}
          onSelect={() => {}}
          onReviewEdge={async () => {}}
          onEditEdge={() => {}}
          onDelete={() => {}}
          onTrace={() => {}}
        />
      </CitationContext.Provider>,
    );

    expect(screen.getAllByText('1 prerequisite · 2 relationships').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText('Why does this follow?')).toBeInTheDocument();
  });

  it('updates independent R1 reading review axes and saves per-result personal takeaway', async () => {
    const user = userEvent.setup();
    const onUpdateReadingReview = vi.fn(async () => {});
    const onSaveNodeTakeaway = vi.fn(async () => {});

    render(
      <CitationContext.Provider value={{ citations: [], open: () => {} }}>
        <Inspector
          node={{
            ...sampleNode,
            reading_review: {
              extraction_accuracy: 'proposed',
              scientific_assessment: 'unassessed',
              personal_understanding: 'unfamiliar',
            },
          }}
          graph={{ nodes: [sampleNode], edges: [] }}
          passages={[samplePassage]}
          busy={false}
          onClose={() => {}}
          onSave={async () => {}}
          onReview={async () => {}}
          onSource={() => {}}
          onSelect={() => {}}
          onReviewEdge={async () => {}}
          onEditEdge={() => {}}
          onDelete={() => {}}
          onTrace={() => {}}
          nodeTakeaway="Initial note"
          onSaveNodeTakeaway={onSaveNodeTakeaway}
          onUpdateReadingReview={onUpdateReadingReview}
        />
      </CitationContext.Provider>,
    );

    await user.selectOptions(screen.getByLabelText('Extraction accuracy'), 'confirmed');
    expect(onUpdateReadingReview).toHaveBeenCalledWith({ extraction_accuracy: 'confirmed' });

    await user.selectOptions(screen.getByLabelText('Scientific assessment'), 'disputed');
    expect(onUpdateReadingReview).toHaveBeenCalledWith({ scientific_assessment: 'disputed' });

    await user.selectOptions(screen.getByLabelText('Personal understanding'), 'understood');
    expect(onUpdateReadingReview).toHaveBeenCalledWith({ personal_understanding: 'understood' });

    const takeawayBox = screen.getByLabelText('My takeaway for this result');
    await user.clear(takeawayBox);
    await user.type(takeawayBox, 'Needs tighter finite-T check');
    await user.click(screen.getByRole('button', { name: /Save takeaway/i }));
    expect(onSaveNodeTakeaway).toHaveBeenCalledWith('Needs tighter finite-T check');
  });
});
