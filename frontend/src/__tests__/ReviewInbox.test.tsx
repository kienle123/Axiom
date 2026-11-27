import { fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { CitationContext } from '../Citations';
import ReviewInbox from '../components/ReviewInbox';
import type { GraphEdge, GraphNode } from '../types';

function makeNode(id: string, statement: string, candidate = true): GraphNode {
  return {
    id,
    document_id: 'doc-1',
    version: 1,
    candidate,
    review_status: candidate ? 'pending' : 'accepted',
    created_at: '2026-11-26T00:00:00Z',
    type: 'theorem',
    statement,
    original_statement: statement,
    domain: 'mathematics',
    concepts: [],
    assumptions: [],
    conditions: 'unknown',
    parameters: 'unknown',
    units: 'unknown',
    uncertainty: 'unknown',
    latex: null,
    interpretation: 'author_assertion',
    anchors: [{ passage_id: 'p-1', quote: statement }],
    evaluations: {
      extraction_fidelity: 'unknown',
      evidence_quality: 'unknown',
      scientific_validity: 'unknown',
    },
    notes: '',
  };
}

describe('ReviewInbox', () => {
  it('renders candidates with No automatic promotion badge and supports click/Enter selection', async () => {
    const user = userEvent.setup();
    const onSelectNode = vi.fn();
    const n1 = makeNode('n1', 'Theorem 1. Every bounded walk converges.');
    const n2 = makeNode('n2', 'Lemma 2. Gap remains strictly positive.');

    render(
      <CitationContext.Provider value={{ citations: [], open: () => {} }}>
        <ReviewInbox
          reviewNodes={[n1, n2]}
          reviewEdges={[]}
          allNodes={[n1, n2]}
          hasAnyCandidates={true}
          selectedId={null}
          reviewLimit={40}
          edgeReviewLimit={40}
          busy={false}
          onSelectNode={onSelectNode}
          onSource={() => {}}
          onReviewEdge={async () => {}}
          onShowMoreNodes={() => {}}
          onShowMoreEdges={() => {}}
        />
      </CitationContext.Provider>,
    );

    expect(screen.getByText('No automatic promotion')).toBeInTheDocument();
    expect(screen.getByText('2 candidates to consider')).toBeInTheDocument();

    const cards = screen.getAllByRole('group', { name: 'Select candidate' });
    await user.click(cards[0]);
    expect(onSelectNode).toHaveBeenCalledWith('n1');

    fireEvent.keyDown(cards[1], { key: 'Enter' });
    expect(onSelectNode).toHaveBeenCalledWith('n2');
  });

  it('shows filtered empty state and invokes onReviewEdge for connection proposals', async () => {
    const user = userEvent.setup();
    const onReviewEdge = vi.fn(async () => {});
    const n1 = makeNode('n1', 'Theorem 1.', false);
    const n2 = makeNode('n2', 'Proof 1.', false);
    const edge: GraphEdge = {
      id: 'e1',
      source: 'n1',
      target: 'n2',
      type: 'proved_by',
      origin: 'extraction',
      rationale: 'Explicit proof header.',
      candidate: true,
      version: 1,
    };
    const gapsEdge: GraphEdge = {
      id: 'e2',
      source: 'n1',
      target: 'n2',
      type: 'requires',
      origin: 'scattered_support',
      inferred: true,
      rationale: 'Suggested by offline scattered-support retrieval (score 0.82; channels: bm25).',
      candidate: true,
      version: 1,
    };

    render(
      <CitationContext.Provider value={{ citations: [], open: () => {} }}>
        <ReviewInbox
          reviewNodes={[]}
          reviewEdges={[edge, gapsEdge]}
          allNodes={[n1, n2]}
          hasAnyCandidates={true}
          selectedId={null}
          reviewLimit={40}
          edgeReviewLimit={40}
          busy={false}
          onSelectNode={() => {}}
          onSource={() => {}}
          onReviewEdge={onReviewEdge}
          onShowMoreNodes={() => {}}
          onShowMoreEdges={() => {}}
        />
      </CitationContext.Provider>,
    );

    expect(screen.getByText('No candidates match your filters.')).toBeInTheDocument();
    expect(screen.getByText('Extract')).toBeInTheDocument();
    expect(screen.getByText('Gaps suggestion')).toBeInTheDocument();
    await user.click(screen.getAllByRole('button', { name: 'accept' })[0]);
    expect(onReviewEdge).toHaveBeenCalledWith(edge, 'accept');
    await user.click(screen.getAllByRole('button', { name: 'reject' })[0]);
    expect(onReviewEdge).toHaveBeenCalledWith(edge, 'reject');
  });
});
