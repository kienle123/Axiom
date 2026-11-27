import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { CitationContext } from '../Citations';
import Inspector from '../Inspector';
import { SemanticEvidence } from '../SemanticRetrieval';
import type { GraphNode, Passage, SemanticReport } from '../types';

function makeNode(overrides: Partial<GraphNode>): GraphNode {
  return {
    id: 'n-1',
    document_id: 'doc-1',
    version: 1,
    graph_version: 0,
    candidate: true,
    review_status: 'pending',
    created_at: '2026-11-27T00:00:00Z',
    type: 'theorem',
    statement: 'Corollary 2. Isolated statement.',
    original_statement: 'Corollary 2. Isolated statement.',
    domain: 'mathematics',
    concepts: [],
    assumptions: [],
    conditions: 'unknown',
    parameters: 'unknown',
    units: 'unknown',
    uncertainty: 'unknown',
    latex: null,
    interpretation: 'author_assertion',
    anchors: [{ passage_id: 'p-cue', quote: 'By the Kotowski–Virág theorem...' }],
    evaluations: {
      extraction_fidelity: 'unknown',
      evidence_quality: 'unknown',
      scientific_validity: 'unknown',
    },
    notes: '',
    ...overrides,
  };
}

describe('SemanticEvidence', () => {
  it('renders facet, channels, bridge path, cycle warning, and triggers onSource & propose actions', async () => {
    const user = userEvent.setup();
    const onSource = vi.fn();
    const onProposeLink = vi.fn();
    const onProposeTopLinks = vi.fn();
    const report: SemanticReport = {
      status: 'complete',
      model: 'offline-meta-v2',
      suggestions: [
        {
          reason: 'named_result',
          page: 21,
          anchors: [{ passage_id: 'p-cue', quote: 'By the Kotowski–Virág theorem...' }],
          matches: [
            {
              unit_id: 'u-1',
              role: 'theorem',
              label: '3.5',
              page: 14,
              score: 0.92,
              anchors: [{ passage_id: 'p-match', quote: 'Theorem 3.5 (Kotowski–Virág).' }],
              facet: 'alias',
              channels: ['alias', 'ppr', 'bridge'],
              bridge: ['[KW15]', 'Transfer Matrix Bound'],
              cycle_warning: true,
            },
          ],
        },
      ],
    };

    render(
      <SemanticEvidence
        report={report}
        title="Offline scattered-support candidates"
        defaultOpen={true}
        onSource={onSource}
        onProposeLink={onProposeLink}
        onProposeTopLinks={onProposeTopLinks}
      />,
    );

    expect(screen.getByText('Offline scattered-support candidates · 1')).toBeInTheDocument();
    expect(screen.getByText(/p\. 14 · similarity 0\.92 · alias · alias\+ppr\+bridge/)).toBeInTheDocument();
    expect(screen.getByText('Bridge path: [KW15] → Transfer Matrix Bound')).toBeInTheDocument();
    expect(
      screen.getByText(/connecting this candidate would form a cycle; inspect goal\/premise direction/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Open matched passage/i }));
    expect(onSource).toHaveBeenCalledWith('p-match');

    await user.click(screen.getByRole('button', { name: /Link in graph/i }));
    expect(onProposeLink).toHaveBeenCalledWith('p-cue', 'p-match');

    await user.click(screen.getByRole('button', { name: /Propose top support links/i }));
    expect(onProposeTopLinks).toHaveBeenCalledTimes(1);
  });

  it('surfaces scattered support in Inspector, filters connected peers, and wires Link in graph & Propose top links', async () => {
    const user = userEvent.setup();
    const onProposeLink = vi.fn();
    const onProposeSupportLinks = vi.fn();

    const isoNode = makeNode({ id: 'n-iso', anchors: [{ passage_id: 'p-cue', quote: 'Isolated cue' }] });
    const linkedPeer = makeNode({
      id: 'n-linked',
      statement: 'Definition 1. Already linked.',
      anchors: [{ passage_id: 'p-linked', quote: 'Definition 1. Already linked.' }],
    });
    const newPeer = makeNode({
      id: 'n-new',
      statement: 'Theorem 3.5. Suggested premise.',
      anchors: [{ passage_id: 'p-match', quote: 'Theorem 3.5. Suggested premise.' }],
    });

    const passages: Passage[] = [
      { id: 'p-cue', page: 5, bbox: [0, 0, 100, 50], text: 'Isolated cue' },
      { id: 'p-linked', page: 2, bbox: [0, 0, 100, 50], text: 'Definition 1. Already linked.' },
      { id: 'p-match', page: 3, bbox: [0, 0, 100, 50], text: 'Theorem 3.5. Suggested premise.' },
    ];

    const report: SemanticReport = {
      status: 'complete',
      model: 'offline-meta-v2',
      suggestions: [
        {
          reason: 'isolated_node',
          page: 5,
          anchors: [{ passage_id: 'p-cue', quote: 'Isolated cue' }],
          matches: [
            {
              unit_id: 'u-linked',
              role: 'definition',
              label: '1',
              page: 2,
              score: 0.88,
              anchors: [{ passage_id: 'p-linked', quote: 'Definition 1. Already linked.' }],
              channels: ['glossary'],
            },
            {
              unit_id: 'u-new',
              role: 'theorem',
              label: '3.5',
              page: 3,
              score: 0.81,
              anchors: [{ passage_id: 'p-match', quote: 'Theorem 3.5. Suggested premise.' }],
              facet: 'alias',
              channels: ['bm25', 'ppr'],
            },
          ],
        },
      ],
    };

    render(
      <CitationContext.Provider value={{ citations: [], open: () => {} }}>
        <Inspector
          node={isoNode}
          graph={{
            nodes: [isoNode, linkedPeer, newPeer],
            edges: [
              {
                id: 'e-1',
                source: 'n-iso',
                target: 'n-linked',
                type: 'requires',
                origin: 'scattered_support',
                inferred: true,
                candidate: true,
                rationale: 'Suggested by offline scattered-support retrieval (score 0.88).',
              },
            ],
          }}
          passages={passages}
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
          supportReport={report}
          onProposeLink={onProposeLink}
          onProposeSupportLinks={onProposeSupportLinks}
        />
      </CitationContext.Provider>,
    );

    expect(screen.getByText('Gaps suggestion')).toBeInTheDocument();
    expect(screen.getByText('Gaps scattered-support proposal · requires')).toBeInTheDocument();
    expect(screen.getByText('Suggested scattered support · 1')).toBeInTheDocument();
    expect(screen.queryByText('Definition 1. Already linked.')).not.toBeInTheDocument();
    expect(screen.getByText('Theorem 3.5. Suggested premise.')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /Link in graph/i }));
    expect(onProposeLink).toHaveBeenCalledWith('p-cue', 'p-match');

    await user.click(screen.getByRole('button', { name: /Propose top links/i }));
    expect(onProposeSupportLinks).toHaveBeenCalledWith('n-iso');
  });
});
