import { useState } from 'react';
import { BookOpen, ChevronDown, ChevronLeft, LayoutDashboard, ListTree, Search, X } from 'lucide-react';
import { CitedText } from './Citations';
import { nodeName } from './graphPresentation';
import { matchesNodeQuery, outlineGroups, sourceOrder, type GraphMode } from './graphNavigation';
import type { Graph, GraphNode, Passage } from './types';

export default function PaperOutline({
  graph,
  passages,
  selected,
  mode,
  onSelect,
  onOverview,
  onAll,
  onCollapse,
}: {
  graph: Graph;
  passages: Passage[];
  selected: string | null;
  mode: GraphMode;
  onSelect: (node: GraphNode) => void;
  onOverview: () => void;
  onAll: () => void;
  onCollapse?: () => void;
}) {
  const [filter, setFilter] = useState('');
  const allNodes = sourceOrder(
    graph.nodes.filter((n) => n.type !== 'source'),
    passages,
  );
  const pageFor = (node: GraphNode) =>
    passages.find((p) => node.anchors.some((a) => a.passage_id === p.id))?.page;
  const nodes = filter.trim()
    ? allNodes.filter((n) => matchesNodeQuery(n, nodeName(n, graph), pageFor(n), filter))
    : allNodes;

  return (
    <nav className="paper-outline" aria-label="Paper outline">
      <div className="paper-outline-heading">
        <ListTree size={16} />
        <strong>Paper outline</strong>
        {onCollapse && (
          <button
            type="button"
            className="icon-button outline-collapse-btn"
            aria-label="Hide paper outline"
            title="Hide outline"
            onClick={onCollapse}
          >
            <ChevronLeft size={15} />
          </button>
        )}
      </div>

      <div className="outline-views">
        <button
          className={mode === 'overview' ? 'active' : ''}
          aria-pressed={mode === 'overview'}
          onClick={onOverview}
        >
          <LayoutDashboard size={15} />
          Overview
        </button>
        <button className={mode === 'all' ? 'active' : ''} aria-pressed={mode === 'all'} onClick={onAll}>
          <BookOpen size={15} />
          All nodes <span>{allNodes.length}</span>
        </button>
      </div>

      <label className="outline-search">
        <Search size={13} />
        <input
          aria-label="Filter paper outline"
          placeholder="Filter outline…"
          value={filter}
          onChange={(event) => setFilter(event.target.value)}
        />
        {filter && (
          <button
            type="button"
            className="icon-button"
            aria-label="Clear outline filter"
            onClick={() => setFilter('')}
          >
            <X size={12} />
          </button>
        )}
      </label>

      {outlineGroups.map((group) => {
        const members = nodes.filter((n) => group.types.includes(n.type));
        return (
          members.length > 0 && (
            <details key={group.label} open className="outline-group">
              <summary>
                {group.label}
                <span>{members.length}</span>
                <ChevronDown size={12} />
              </summary>
              <div>
                {members.map((n) => {
                  const page = pageFor(n);
                  return (
                    <button
                      key={n.id}
                      data-node-id={n.id}
                      className={`outline-node ${selected === n.id ? 'active' : ''}`}
                      aria-current={selected === n.id ? 'true' : undefined}
                      onClick={() => onSelect(n)}
                    >
                      <span>
                        <CitedText text={nodeName(n, graph)} />
                      </span>
                      <small>
                        {n.candidate && <span className="outline-pending" aria-label="Unreviewed" />}
                        {page ? `p. ${page}` : 'Manual'}
                      </small>
                    </button>
                  );
                })}
              </div>
            </details>
          )
        );
      })}

      {!allNodes.length && <p className="subtle outline-empty">Extract knowledge or add a node to begin.</p>}
      {allNodes.length > 0 && !nodes.length && (
        <p className="subtle outline-empty">No outline items match “{filter.trim()}”.</p>
      )}
    </nav>
  );
}
