import { useEffect, useMemo, useRef, useState } from 'react';
import { Command, FileText, Search, X } from 'lucide-react';
import { matchesNodeQuery } from './graphNavigation';
import { nodeName } from './graphPresentation';
import { humanize, type Graph, type GraphNode, type Paper, type Passage } from './types';

export interface PaletteCommand {
  id: string;
  label: string;
  group: string;
  shortcut?: string;
  run: () => void;
}

type PaletteEntry =
  | { kind: 'node'; key: string; node: GraphNode; name: string; page?: number }
  | { kind: 'paper'; key: string; paper: Paper }
  | { kind: 'command'; key: string; command: PaletteCommand };

export default function QuickJumpPalette({
  open,
  onClose,
  nodes,
  graph,
  passages,
  papers,
  activePaperId,
  commands,
  onSelectNode,
  onSelectPaper,
}: {
  open: boolean;
  onClose: () => void;
  nodes: GraphNode[];
  graph: Graph;
  passages: Passage[];
  papers: Paper[];
  activePaperId: string | null;
  commands: PaletteCommand[];
  onSelectNode: (node: GraphNode) => void;
  onSelectPaper: (paper: Paper) => void;
}) {
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setActiveIndex(0);
    const timer = requestAnimationFrame(() => inputRef.current?.focus());
    return () => cancelAnimationFrame(timer);
  }, [open]);

  const entries = useMemo<PaletteEntry[]>(() => {
    const q = query.trim().toLowerCase();
    const list: PaletteEntry[] = [];
    const scientific = nodes.filter((n) => n.type !== 'source');
    for (const node of scientific) {
      const name = nodeName(node, graph);
      const page = passages.find((p) => node.anchors.some((a) => a.passage_id === p.id))?.page;
      if (matchesNodeQuery(node, name, page, query)) {
        list.push({ kind: 'node', key: `node:${node.id}`, node, name, page });
      }
      if (list.length >= 24) break;
    }
    if (papers.length > 1) {
      for (const paper of papers) {
        if (paper.id === activePaperId && !q) continue;
        if (!q || paper.title.toLowerCase().includes(q) || paper.filename.toLowerCase().includes(q)) {
          list.push({ kind: 'paper', key: `paper:${paper.id}`, paper });
        }
      }
    }
    for (const command of commands) {
      if (!q || `${command.label} ${command.group}`.toLowerCase().includes(q)) {
        list.push({ kind: 'command', key: `cmd:${command.id}`, command });
      }
    }
    return list;
  }, [nodes, graph, passages, papers, activePaperId, commands, query]);

  useEffect(() => {
    if (activeIndex >= entries.length) setActiveIndex(0);
  }, [entries.length, activeIndex]);

  if (!open) return null;

  function activate(entry: PaletteEntry | undefined) {
    if (!entry) return;
    onClose();
    if (entry.kind === 'node') onSelectNode(entry.node);
    else if (entry.kind === 'paper') onSelectPaper(entry.paper);
    else entry.command.run();
  }

  return (
    <div
      className="palette-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        className="palette-modal"
        role="dialog"
        aria-modal="true"
        aria-label="Quick jump command palette"
        onKeyDown={(event) => {
          if (event.key === 'Escape') {
            event.preventDefault();
            onClose();
          } else if (event.key === 'ArrowDown' && entries.length) {
            event.preventDefault();
            setActiveIndex((index) => (index + 1) % entries.length);
          } else if (event.key === 'ArrowUp' && entries.length) {
            event.preventDefault();
            setActiveIndex((index) => (index - 1 + entries.length) % entries.length);
          } else if (event.key === 'Enter') {
            event.preventDefault();
            activate(entries[activeIndex]);
          }
        }}
      >
        <div className="palette-input-row">
          <Search size={16} />
          <input
            ref={inputRef}
            aria-label="Jump to node, paper, or command"
            placeholder="Jump to theorem, lemma, page, paper, or command…"
            value={query}
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
          />
          {query && (
            <button
              type="button"
              className="icon-button"
              aria-label="Clear quick jump query"
              onClick={() => setQuery('')}
            >
              <X size={14} />
            </button>
          )}
          <kbd className="palette-kbd">ESC</kbd>
        </div>

        <div className="palette-results" role="listbox" aria-label="Quick jump results">
          {!entries.length ? (
            <p className="palette-empty">No matching nodes, papers, or commands.</p>
          ) : (
            entries.map((entry, index) => {
              const prevKind = index > 0 ? entries[index - 1].kind : null;
              const heading =
                entry.kind !== prevKind
                  ? entry.kind === 'node'
                    ? 'Paper nodes'
                    : entry.kind === 'paper'
                      ? 'Papers'
                      : 'Commands'
                  : null;
              return (
                <div key={entry.key}>
                  {heading && <div className="palette-group-label">{heading}</div>}
                  <button
                    type="button"
                    role="option"
                    aria-selected={index === activeIndex}
                    className={`palette-item ${index === activeIndex ? 'active' : ''}`}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={() => activate(entry)}
                  >
                    {entry.kind === 'node' && (
                      <>
                        <span className={`badge ${entry.node.type}`}>{humanize(entry.node.type)}</span>
                        <span className="palette-item-copy">
                          <strong>{entry.name}</strong>
                          <small>{entry.node.statement}</small>
                        </span>
                        <span className="palette-item-meta">
                          {entry.node.candidate && (
                            <span className="outline-pending" title="Awaiting review" />
                          )}
                          {entry.page ? `p. ${entry.page}` : 'Manual'}
                        </span>
                      </>
                    )}
                    {entry.kind === 'paper' && (
                      <>
                        <FileText size={15} />
                        <span className="palette-item-copy">
                          <strong>{entry.paper.title}</strong>
                          <small>
                            {entry.paper.pages} pages · {entry.paper.reviewed} reviewed
                          </small>
                        </span>
                        <span className="palette-item-meta">Switch paper</span>
                      </>
                    )}
                    {entry.kind === 'command' && (
                      <>
                        <Command size={14} />
                        <span className="palette-item-copy">
                          <strong>{entry.command.label}</strong>
                          <small>{entry.command.group}</small>
                        </span>
                        {entry.command.shortcut && (
                          <kbd className="palette-kbd">{entry.command.shortcut}</kbd>
                        )}
                      </>
                    )}
                  </button>
                </div>
              );
            })
          )}
        </div>

        <div className="palette-footer">
          <span>
            <kbd className="palette-kbd">↑</kbd> <kbd className="palette-kbd">↓</kbd> navigate ·{' '}
            <kbd className="palette-kbd">Enter</kbd> select
          </span>
          <span>
            {nodes.filter((n) => n.type !== 'source').length} nodes · {commands.length} commands
          </span>
        </div>
      </div>
    </div>
  );
}
