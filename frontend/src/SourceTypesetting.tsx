import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { ArrowUpRight, ChevronLeft, ChevronRight, Maximize2 } from 'lucide-react';
import Modal from './Modal';
import type { GraphNode, Paper, Passage } from './types';
import PdfExcerpt from './PdfExcerpt';
import { needsSourceTypesetting } from './mathSegments';

/** Read the original glyphs instead of guessing LaTeX from flattened PDF text. */
export default function SourceTypesetting({
  node,
  paper,
  passages,
  onSource,
}: {
  node: GraphNode;
  paper: Paper | undefined;
  passages: Passage[];
  onSource: (id: string) => void;
}) {
  const [index, setIndex] = useState(0),
    [expanded, setExpanded] = useState(false);
  const [open, setOpen] = useState(() => needsSourceTypesetting(node.statement));
  const sources = node.anchors
    .map((a) => passages.find((p) => p.id === a.passage_id))
    .filter((p): p is Passage => !!p);
  useEffect(() => {
    setIndex(0);
    setExpanded(false);
    setOpen(needsSourceTypesetting(node.statement));
  }, [node.id, node.statement]);
  if (!node.document_id || !sources.length) return null;
  const passage = sources[Math.min(index, sources.length - 1)],
    size = paper?.metadata.page_sizes[passage.page - 1];
  if (!size) return null;
  const image = <PdfExcerpt documentId={node.document_id} passage={passage} size={size} />;
  return (
    <details className="source-typesetting" open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        Read original typesetting <span>PDF</span>
      </summary>
      <p className="subtle">
        Original PDF glyphs preserve fractions, roots and scripts that text extraction can lose. The extracted
        statement remains available below.
      </p>
      <div className="source-typesetting-controls">
        <button
          className="icon-button"
          disabled={index === 0}
          aria-label="Previous source excerpt"
          onClick={() => setIndex((i) => i - 1)}
        >
          <ChevronLeft size={15} />
        </button>
        <span>
          Excerpt {index + 1} of {sources.length} · p. {passage.page}
        </span>
        <button
          className="icon-button"
          disabled={index === sources.length - 1}
          aria-label="Next source excerpt"
          onClick={() => setIndex((i) => i + 1)}
        >
          <ChevronRight size={15} />
        </button>
        <button className="icon-button" aria-label="Enlarge source excerpt" onClick={() => setExpanded(true)}>
          <Maximize2 size={15} />
        </button>
      </div>
      {image}
      <button className="text-button" onClick={() => onSource(passage.id)}>
        Open source page <ArrowUpRight size={13} />
      </button>
      {expanded &&
        createPortal(
          <Modal
            className="source-typesetting-modal"
            title={`Original typesetting · page ${passage.page}`}
            onClose={() => setExpanded(false)}
          >
            {image}
            <p className="subtle">Exact source excerpt. The original PDF and stored text remain unchanged.</p>
          </Modal>,
          document.body,
        )}
    </details>
  );
}
