import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import ClusterCanvas from '../ClusterCanvas';
import { ClusterSimulation, computeNodeVisuals, resolveClusterMode } from '../clusterLayout';
import type { GraphEdge, GraphNode } from '../types';

function makeNode(id: string, type: GraphNode['type'], statement = id): GraphNode {
  return {
    id,
    document_id: 'doc-1',
    version: 1,
    candidate: false,
    review_status: 'accepted',
    created_at: '2026-11-27T00:00:00Z',
    type,
    statement,
    original_statement: statement,
    domain: 'physics',
    concepts: [],
    assumptions: [],
    conditions: 'unknown',
    parameters: 'unknown',
    units: 'unknown',
    uncertainty: 'unknown',
    latex: null,
    interpretation: 'author_assertion',
    anchors: [{ passage_id: `p-${id}`, quote: statement }],
    evaluations: {
      extraction_fidelity: 'unknown',
      evidence_quality: 'unknown',
      scientific_validity: 'unknown',
    },
    notes: '',
  };
}

describe('clusterLayout & ClusterCanvas', () => {
  it('selects flow gravity for theory papers and topic hub gravity for experimental/mixed papers', () => {
    const theoryNodes = [
      makeNode('t1', 'theorem', 'Theorem 1.'),
      makeNode('l1', 'lemma', 'Lemma 1.'),
      makeNode('p1', 'proof', 'Proof.'),
    ];
    const expNodes = [
      makeNode('e1', 'experiment', 'Bell test experiment.'),
      makeNode('ec1', 'experimental_claim', 'Observed CHSH violation.'),
      makeNode('ev1', 'evidence', 'Fig. 1 counts.'),
      makeNode('m1', 'method', 'Photon coincidence counting.'),
    ];

    expect(resolveClusterMode('proof', theoryNodes)).toBe('flow');
    expect(resolveClusterMode('derivation', theoryNodes)).toBe('flow');
    expect(resolveClusterMode('experimental', theoryNodes)).toBe('hub');
    expect(resolveClusterMode('mixed', theoryNodes)).toBe('hub');
    expect(resolveClusterMode('auto', theoryNodes)).toBe('flow');
    expect(resolveClusterMode('auto', expNodes)).toBe('hub');
  });

  it('sizes major results larger than supporting lemmas and scaffolding, and simulates flow/hub physics deterministically', () => {
    const thm = makeNode('thm', 'theorem', 'Theorem 1. Main bound.');
    const lem1 = makeNode('lem1', 'lemma', 'Lemma 1. Helper.');
    const lem2 = makeNode('lem2', 'lemma', 'Lemma 2. Second helper.');
    const prf = makeNode('prf', 'proof', 'Proof of Theorem 1.');
    const iso = makeNode('iso', 'concept', 'Definition 1. Background term.');
    const nodes = [thm, lem1, lem2, prf, iso];
    const edges: GraphEdge[] = [
      { id: 'e1', source: 'thm', target: 'lem1', type: 'requires', rationale: 'explicit' },
      { id: 'e2', source: 'thm', target: 'lem2', type: 'requires', rationale: 'explicit' },
      { id: 'e3', source: 'lem1', target: 'prf', type: 'proved_by', rationale: 'explicit' },
    ];

    const visuals = computeNodeVisuals(nodes, edges, 'flow');
    expect(visuals.get('thm')!.tier).toBe(1);
    expect(visuals.get('lem1')!.tier).toBe(2);
    expect(visuals.get('prf')!.tier).toBe(3);
    expect(visuals.get('thm')!.radius).toBeGreaterThan(visuals.get('lem1')!.radius);
    expect(visuals.get('lem1')!.radius).toBeGreaterThan(visuals.get('prf')!.radius);

    // Flow simulation places prerequisites upstream (smaller x) of major conclusions deterministically.
    const simFlow = new ClusterSimulation(nodes, edges, visuals, 'flow');
    simFlow.warm(120);
    const thmPos = simFlow.byId.get('thm')!;
    const lem1Pos = simFlow.byId.get('lem1')!;
    const prfPos = simFlow.byId.get('prf')!;
    expect(thmPos.x).toBeGreaterThan(lem1Pos.x);
    expect(lem1Pos.x).toBeGreaterThan(prfPos.x);

    // Elastic pin/drag pulls position cleanly, pulls connected neighbors on step(), and supports hit testing.
    const startX = thmPos.x;
    const startY = thmPos.y;
    const lemStartX = lem1Pos.x;
    expect(simFlow.nodeAt(startX, startY)?.id).toBe('thm');
    simFlow.pin('thm', startX + 80, startY - 30);
    simFlow.movePin('thm', startX + 120, startY - 40);
    expect(simFlow.byId.get('thm')!.x).toBeCloseTo(startX + 120);
    simFlow.step();
    expect(simFlow.byId.get('lem1')!.x).toBeGreaterThan(lemStartX);
    simFlow.unpin('thm');

    // Topic hub mode also converges cleanly.
    const hubVisuals = computeNodeVisuals(nodes, edges, 'hub');
    const simHub = new ClusterSimulation(nodes, edges, hubVisuals, 'hub');
    simHub.warm(100);
    expect(Number.isFinite(simHub.byId.get('thm')!.x)).toBe(true);
    expect(Number.isFinite(simHub.byId.get('iso')!.y)).toBe(true);
  });

  it('mounts ClusterCanvas gracefully in jsdom without throwing when 2D context is unavailable', () => {
    const n1 = makeNode('n1', 'theorem', 'Theorem 1.');
    const n2 = makeNode('n2', 'lemma', 'Lemma 1.');
    render(
      <ClusterCanvas
        graph={{
          nodes: [n1, n2],
          edges: [{ id: 'e1', source: 'n1', target: 'n2', type: 'requires', rationale: 'explicit' }],
        }}
        contextGraph={{ nodes: [n1, n2], edges: [] }}
        selected="n1"
        mode="flow"
        memory={{}}
        onSelect={vi.fn()}
        onSelectEdge={vi.fn()}
      />,
    );

    expect(screen.getByLabelText('Interactive knowledge cluster canvas')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Zoom in' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Center selected node' })).toBeInTheDocument();
  });
});
