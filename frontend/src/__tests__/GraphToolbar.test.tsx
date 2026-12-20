import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ContextStrip, PaperTopBar } from '../components/GraphToolbar';
import type { Paper } from '../types';

const papers: Paper[] = [
  {
    id: 'p1',
    title: 'First Paper',
    authors: 'Author A',
    pages: 10,
    filename: 'first.pdf',
    candidates: 3,
    reviewed: 1,
    warnings: [],
    metadata: { page_sizes: [[612, 792]], parser: 'pymupdf' },
    project_ids: [],
  },
  {
    id: 'p2',
    title: 'Second Paper',
    authors: 'Author B',
    pages: 20,
    filename: 'second.pdf',
    candidates: 0,
    reviewed: 5,
    warnings: [],
    metadata: { page_sizes: [[612, 792]], parser: 'pymupdf' },
    project_ids: [],
  },
];

describe('GraphToolbar', () => {
  it('switches papers, changes segmented views, and triggers quick jump', async () => {
    const user = userEvent.setup();
    const onSelectPaper = vi.fn();
    const onSwitchView = vi.fn();
    const onOpenPalette = vi.fn();

    render(
      <PaperTopBar
        currentProject={null}
        paper={papers[0]}
        scopePapers={papers}
        view="graph"
        paperPendingCount={4}
        busy={false}
        onBackToOverview={() => {}}
        onSelectPaper={onSelectPaper}
        onSwitchView={onSwitchView}
        onOpenPalette={onOpenPalette}
        onOpenCitations={() => {}}
        onOpenRuns={() => {}}
        onOpenBackups={() => {}}
        onOpenExtract={() => {}}
      />,
    );

    expect(screen.getByText('4')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Graph$/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Read$/i })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Gaps$/i })).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('Switch active paper'), 'p2');
    expect(onSelectPaper).toHaveBeenCalledWith(papers[1]);

    await user.click(screen.getByRole('button', { name: /Review/i }));
    expect(onSwitchView).toHaveBeenCalledWith('review');

    await user.click(screen.getByRole('button', { name: 'Read' }));
    expect(onSwitchView).toHaveBeenCalledWith('reader');

    await user.click(screen.getByRole('button', { name: 'Quick jump' }));
    expect(onOpenPalette).toHaveBeenCalledTimes(1);
  });

  it('handles breadcrumb selection, quick filter chips, Gaps, and split PDF toggle', async () => {
    const user = userEvent.setup();
    const onSelectCrumb = vi.fn();
    const onChipSelect = vi.fn();
    const onToggleSplitPdf = vi.fn();
    const onToggleGaps = vi.fn();

    const trail = [
      { id: null, label: 'Paper overview' },
      { id: 'n1', label: 'Theorem 1' },
    ];

    render(
      <ContextStrip
        canGoBack={true}
        onBack={() => {}}
        trail={trail}
        onSelectCrumb={onSelectCrumb}
        tracing={false}
        graphMode="overview"
        view="graph"
        hasPaperNodes={true}
        hasPaper={true}
        query=""
        kind="all"
        status="all"
        showProvenance={false}
        splitPdf={false}
        gapsOpen={false}
        onQueryChange={() => {}}
        onKindChange={() => {}}
        onChipSelect={onChipSelect}
        onShowProvenanceChange={() => {}}
        onToggleSplitPdf={onToggleSplitPdf}
        onToggleGaps={onToggleGaps}
      />,
    );

    await user.click(screen.getByRole('button', { name: 'Paper overview' }));
    expect(onSelectCrumb).toHaveBeenCalledWith(trail[0], 0);

    await user.click(screen.getByRole('button', { name: 'Unreviewed' }));
    expect(onChipSelect).toHaveBeenCalledWith('pending');

    await user.click(screen.getByRole('button', { name: /^Gaps$/i }));
    expect(onToggleGaps).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole('button', { name: /Split PDF/i }));
    expect(onToggleSplitPdf).toHaveBeenCalledTimes(1);
  });
});
