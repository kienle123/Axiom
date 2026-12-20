import { describe, expect, it } from 'vitest';
import { buildPaperBrief, groupConnectionsByPeer, isIncompleteNodeLabel } from '../argumentProjection';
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
    type: 'claim',
    statement: 'Sample scientific claim statement.',
    original_statement: 'Sample scientific claim statement.',
    domain: 'physics',
    concepts: [],
    assumptions: [],
    conditions: 'unknown',
    parameters: 'unknown',
    units: 'unknown',
    uncertainty: 'unknown',
    latex: null,
    interpretation: 'author_assertion',
    anchors: [{ passage_id: 'p-1', quote: 'Sample quote.' }],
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
  reviewed: 1,
  warnings: [],
  metadata: { page_sizes: [[612, 792]], parser: 'pymupdf' },
  project_ids: [],
};

describe('argumentProjection', () => {
  it('groups parallel relationships between the same two nodes into one prerequisite count', () => {
    const exp = makeNode({ id: 'exp-1', type: 'experiment', name: '1.3 km NV Bell setup' });
    const claim = makeNode({ id: 'clm-1', type: 'experimental_claim', name: 'CHSH Bound S <= 2' });
    const graph: Graph = {
      nodes: [exp, claim],
      edges: [
        {
          id: 'e-1',
          source: 'clm-1',
          target: 'exp-1',
          type: 'measured_by',
          rationale: 'Direct correlator measurement.',
          candidate: false,
        },
        {
          id: 'e-2',
          source: 'clm-1',
          target: 'exp-1',
          type: 'tested_by',
          rationale: 'Tests loophole assumptions simultaneously.',
          candidate: true,
        },
      ],
    };

    const grouped = groupConnectionsByPeer(graph, 'clm-1');
    expect(grouped.prerequisites).toHaveLength(1);
    expect(grouped.prerequisites[0].peerId).toBe('exp-1');
    expect(grouped.prerequisites[0].countLabel).toBe('1 prerequisite · 2 relationships');
    expect(grouped.prerequisites[0].edges).toHaveLength(2);
    expect(grouped.prerequisites[0].hasCandidate).toBe(true);
  });

  it('flags bare structural stubs while allowing real scientific titles', () => {
    expect(isIncompleteNodeLabel('FIG.')).toBe(true);
    expect(isIncompleteNodeLabel('Fig. 1')).toBe(true);
    expect(isIncompleteNodeLabel('Eq.')).toBe(true);
    expect(isIncompleteNodeLabel('..')).toBe(true);
    expect(isIncompleteNodeLabel('CHSH Local Realism Bound (S <= 2)')).toBe(false);
  });

  it('builds Paper Brief with headline results, unlinked nodes, flagged stubs, and MCP JSON', () => {
    const thm = makeNode({ id: 'n-thm', type: 'theorem', name: 'CHSH Bound S <= 2' });
    const figStub = makeNode({
      id: 'n-fig',
      type: 'evidence',
      name: 'FIG.',
      statement: 'FIG.',
      anchors: [{ passage_id: 'p-2', quote: 'FIG.' }],
    });
    const method = makeNode({
      id: 'n-meth',
      type: 'method',
      name: 'Fast QRNG basis choice',
      anchors: [{ passage_id: 'p-2', quote: 'QRNG.' }],
    });
    const passages: Passage[] = [
      { id: 'p-1', page: 1, bbox: [0, 0, 100, 20], text: 'CHSH Bound' },
      { id: 'p-2', page: 2, bbox: [0, 0, 100, 20], text: 'FIG. QRNG.' },
    ];
    const brief = buildPaperBrief(
      samplePaper,
      { nodes: [thm, figStub, method], edges: [] },
      passages,
      'Closing both loopholes',
      'Check sample size sensitivity',
    );

    expect(brief.totalNodes).toBe(3);
    expect(brief.headlineResults[0].id).toBe('n-thm');
    expect(brief.flaggedFragments).toHaveLength(1);
    expect(brief.flaggedFragments[0].label).toBe('FIG.');
    expect(brief.flaggedFragments[0].page).toBe(2);
    expect(brief.unlinkedNodes).toHaveLength(3);
    expect(brief.mcpContext.reader_takeaway).toBe('Closing both loopholes');
    expect(brief.mcpContext.reader_question).toBe('Check sample size sensitivity');
  });
});
