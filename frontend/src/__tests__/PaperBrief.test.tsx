import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { CitationContext } from '../Citations';
import PaperBrief from '../components/PaperBrief';
import type { Graph, GraphNode, Paper, Passage } from '../types';

function makeNode(overrides: Partial<GraphNode>): GraphNode {
  return {
    id: 'n-1',
    document_id: 'doc-1',
    version: 1,
    graph_version: 1,
    candidate: true,
    review_status: 'pending',
    created_at: '2026-12-16T00:00:00Z',
    type: 'theorem',
    statement: 'CHSH local realism bound S <= 2.',
    original_statement: 'CHSH local realism bound S <= 2.',
    domain: 'physics',
    concepts: [],
    assumptions: [],
    conditions: 'unknown',
    parameters: 'unknown',
    units: 'unknown',
    uncertainty: 'unknown',
    latex: null,
    interpretation: 'author_assertion',
    anchors: [{ passage_id: 'p-1', quote: 'S <= 2' }],
    evaluations: {
      extraction_fidelity: 'unknown',
      evidence_quality: 'unknown',
      scientific_validity: 'unknown',
    },
    notes: '',
    ...overrides,
  };
}

const samplePaper: Paper = {
  id: 'doc-1',
  title: 'Loophole-free Bell test',
  authors: 'Hensen et al.',
  pages: 8,
  filename: 'hensen-2015.pdf',
  candidates: 2,
  reviewed: 0,
  warnings: [],
  metadata: { page_sizes: [[612, 792]], parser: 'pymupdf' },
  project_ids: [],
};

const passages: Passage[] = [
  { id: 'p-1', page: 1, bbox: [0, 0, 100, 20], text: 'S <= 2' },
  { id: 'p-2', page: 2, bbox: [0, 0, 100, 20], text: 'FIG.' },
];

describe('PaperBrief', () => {
  it('renders headline results, flagged incomplete label warnings, quick actions, and live MCP JSON preview', async () => {
    const user = userEvent.setup();
    const thm = makeNode({ id: 'n-1', name: 'CHSH Bound' });
    const stub = makeNode({
      id: 'n-2',
      type: 'evidence',
      name: 'FIG.',
      statement: 'FIG.',
      anchors: [{ passage_id: 'p-2', quote: 'FIG.' }],
    });
    const graph: Graph = { nodes: [thm, stub], edges: [] };
    const onSelectNode = vi.fn();
    const onOpenReview = vi.fn();
    const onToggleGaps = vi.fn();

    render(
      <CitationContext.Provider value={{ citations: [], open: () => {} }}>
        <PaperBrief
          paper={samplePaper}
          graph={graph}
          passages={passages}
          pendingCount={2}
          gapsOpen={false}
          onSelectNode={onSelectNode}
          onOpenReview={onOpenReview}
          onOpenReader={() => {}}
          onToggleGaps={onToggleGaps}
          onClose={() => {}}
        />
      </CitationContext.Provider>,
    );

    expect(screen.getByText('Paper Brief')).toBeInTheDocument();
    expect(screen.getByText(/1 incomplete label flagged/i)).toBeInTheDocument();

    const keyResults = screen.getByRole('region', { name: 'Key results' });
    await user.click(within(keyResults).getByRole('button', { name: /CHSH Bound/i }));
    expect(onSelectNode).toHaveBeenCalledWith(thm);

    await user.click(screen.getByRole('button', { name: /Inspect gaps/i }));
    expect(onToggleGaps).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole('button', { name: /Review \(2\)/i }));
    expect(onOpenReview).toHaveBeenCalledTimes(1);

    const takeaway = screen.getByLabelText(/My takeaway/i);
    await user.type(takeaway, 'Closing loopholes at 1.3 km');
    await user.click(screen.getByRole('button', { name: /Preview MCP JSON/i }));
    expect(screen.getByText(/"reader_takeaway": "Closing loopholes at 1\.3 km"/)).toBeInTheDocument();
  });

  it('supports Resume investigation, timed Remind me recaps, and saving 6-prompt memory cards', async () => {
    const user = userEvent.setup();
    const thm = makeNode({
      id: 'n-1',
      name: 'CHSH Bound',
      conditions: 'Spacelike separation',
      assumptions: ['No superdeterminism'],
      latex: 'S \\le 2',
    });
    const onSelectNode = vi.fn();
    const onResume = vi.fn();
    const onSaveCard = vi.fn(async () => {});

    render(
      <CitationContext.Provider value={{ citations: [], open: () => {} }}>
        <PaperBrief
          paper={samplePaper}
          graph={{ nodes: [thm], edges: [] }}
          passages={passages}
          pendingCount={1}
          gapsOpen={false}
          resumeAvailable
          resumeSummary="CHSH Bound · p. 1 · Split PDF"
          onResumeInvestigation={onResume}
          paperCard={{ takeaway: 'Saved summary', clever_step: 'Heralded entanglement' }}
          onSavePaperCard={onSaveCard}
          onSelectNode={onSelectNode}
          onOpenReview={() => {}}
          onOpenReader={() => {}}
          onToggleGaps={() => {}}
          onClose={() => {}}
        />
      </CitationContext.Provider>,
    );

    expect(screen.getByText('CHSH Bound · p. 1 · Split PDF')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Resume investigation' }));
    expect(onResume).toHaveBeenCalledTimes(1);

    expect(screen.getByRole('region', { name: 'Saved takeaway' })).toHaveTextContent('Saved summary');

    await user.click(screen.getByRole('button', { name: '30s' }));
    const recap30 = screen.getByRole('region', { name: '30s recap' });
    expect(recap30).toHaveTextContent('Spacelike separation');
    expect(recap30).toHaveTextContent('Saved summary');

    await user.click(screen.getByRole('button', { name: '5m' }));
    expect(screen.getByRole('region', { name: '5m recap' })).toHaveTextContent('Heralded entanglement');

    await user.click(screen.getByText(/Memory card \(6 optional prompts\)/i));
    const whyBox = screen.getByLabelText('Why did I read this paper?');
    await user.type(whyBox, 'Loophole-free reference');
    await user.click(screen.getByRole('button', { name: /Save memory card/i }));
    expect(onSaveCard).toHaveBeenCalledWith(
      expect.objectContaining({
        takeaway: 'Saved summary',
        clever_step: 'Heralded entanglement',
        why_read: 'Loophole-free reference',
      }),
    );
  });
});
