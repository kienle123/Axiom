import { describe, expect, it } from 'vitest';
import { buildTimedRecap, MEMORY_PROMPTS, resolveNodeReadingReview } from '../readingMemory';
import type { Graph, GraphNode, Paper, Passage } from '../types';

function makeNode(overrides: Partial<GraphNode>): GraphNode {
  return {
    id: 'n-1',
    document_id: 'doc-1',
    version: 1,
    graph_version: 0,
    candidate: true,
    review_status: 'pending',
    created_at: '2026-12-19T00:00:00Z',
    type: 'theorem',
    statement: 'CHSH parameter satisfies S <= 2 under local realism.',
    original_statement: 'CHSH parameter satisfies S <= 2 under local realism.',
    domain: 'physics',
    concepts: [],
    assumptions: ['Fair sampling holds'],
    conditions: 'Spacelike separation over 1.3 km',
    parameters: 'S, eta',
    units: 'dimensionless',
    uncertainty: 'p = 0.039',
    latex: 'S \\le 2',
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
  title: 'Bell test',
  authors: 'Hensen et al.',
  pages: 8,
  filename: 'bell.pdf',
  candidates: 2,
  reviewed: 0,
  warnings: [],
  metadata: { page_sizes: [[612, 792]], parser: 'pymupdf' },
  project_ids: [],
};

const passages: Passage[] = [
  { id: 'p-1', page: 2, bbox: [0, 0, 10, 10], text: 'S <= 2' },
  { id: 'p-2', page: 4, bbox: [0, 0, 10, 10], text: 'Lemma A' },
];

describe('readingMemory', () => {
  it('exposes the 6 optional M2 memory-card prompts', () => {
    expect(MEMORY_PROMPTS).toHaveLength(6);
    expect(MEMORY_PROMPTS.map((p) => p.key)).toEqual([
      'in_own_words',
      'clever_step',
      'must_be_true',
      'remains_unconvincing',
      'why_read',
      'how_to_use',
    ]);
  });

  it('retains decisive caveats even in 30s recap and surfaces equations/notes in full recap', () => {
    const thm = makeNode({ id: 'thm-1', name: 'CHSH Bound' });
    const lemma = makeNode({
      id: 'lem-1',
      type: 'lemma',
      name: 'Locality Lemma',
      statement: 'No signaling across spacelike separation.',
      conditions: 'unknown',
      assumptions: [],
      latex: null,
      anchors: [{ passage_id: 'p-2', quote: 'Lemma A' }],
    });
    const graph: Graph = {
      nodes: [thm, lemma],
      edges: [
        {
          id: 'e-1',
          source: 'thm-1',
          target: 'lem-1',
          type: 'requires',
          rationale: 'Depends on locality lemma.',
        },
      ],
    };

    const recap = buildTimedRecap(
      samplePaper,
      graph,
      passages,
      { takeaway: 'Main result verified.', clever_step: 'Event-ready heralding' },
      thm,
      'How tight is the loophole margin?',
    );
    expect(recap.caveatRecorded).toBe(true);
    expect(recap.caveat).toContain('Spacelike separation over 1.3 km');
    expect(recap.caveat).toContain('Fair sampling holds');
    expect(recap.takeaway).toBe('Main result verified.');
    expect(recap.prerequisites.map((p) => p.id)).toEqual(['lem-1']);
    expect(recap.equations[0]?.latex).toBe('S \\le 2');
    expect(recap.personalPrompts).toEqual([
      { label: 'What is the clever step?', answer: 'Event-ready heralding' },
    ]);
    expect(recap.activeQuestion).toBe('How tight is the loophole margin?');

    const missingRecap = buildTimedRecap(samplePaper, { nodes: [lemma], edges: [] }, passages, null, lemma);
    expect(missingRecap.caveatRecorded).toBe(false);
    expect(missingRecap.caveat).toMatch(/No condition recorded/i);
  });

  it('maps legacy Evaluations cleanly into R1 fallback axes', () => {
    const pending = makeNode({ candidate: true, version: 1 });
    expect(resolveNodeReadingReview(pending)).toEqual({
      extraction_accuracy: 'proposed',
      scientific_assessment: 'unassessed',
      personal_understanding: 'unfamiliar',
    });
    const disputed = makeNode({
      candidate: false,
      version: 3,
      evaluations: {
        extraction_fidelity: 'supported',
        evidence_quality: 'unknown',
        scientific_validity: 'challenged',
      },
    });
    expect(resolveNodeReadingReview(disputed)).toEqual({
      extraction_accuracy: 'corrected',
      scientific_assessment: 'disputed',
      personal_understanding: 'unfamiliar',
    });
  });
});
