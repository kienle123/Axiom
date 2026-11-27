import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { SemanticEvidence } from '../SemanticRetrieval';
import type { SemanticReport } from '../types';

describe('SemanticEvidence', () => {
  it('renders facet, channels, bridge path, cycle warning, and triggers onSource', async () => {
    const user = userEvent.setup();
    const onSource = vi.fn();
    const onProposeLink = vi.fn();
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
  });
});
