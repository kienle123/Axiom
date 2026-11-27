import { ChevronLeft, ChevronRight, ExternalLink, Maximize2, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Paper, Passage } from './types';

export default function SourceReader({
  paper,
  passages,
  anchor,
  page,
  onPage,
  onPassage,
  compact = false,
  onClose,
  onExpandFull,
}: {
  paper: Paper;
  passages: Passage[];
  anchor: string | null;
  page: number;
  onPage: (page: number) => void;
  onPassage: (passage: Passage) => void;
  compact?: boolean;
  onClose?: () => void;
  onExpandFull?: () => void;
}) {
  const [imageError, setImageError] = useState(false);
  const content = useRef<HTMLDivElement>(null);
  const scrollToAnchor = () => {
    const region = content.current?.querySelector<HTMLElement>('.passage-region.highlighted');
    if (region && content.current) {
      const box = content.current.getBoundingClientRect();
      const target = region.getBoundingClientRect();
      content.current.scrollTop +=
        target.top - box.top - content.current.clientHeight / 2 + target.height / 2;
    }
  };
  useEffect(() => setImageError(false), [page, paper.id]);
  useEffect(() => {
    const id = requestAnimationFrame(scrollToAnchor);
    return () => cancelAnimationFrame(id);
  }, [anchor, page]);
  const size = paper.metadata.page_sizes[page - 1];
  return (
    <div className={`reader reader-single ${compact ? 'reader-split' : ''}`}>
      <div className="reader-toolbar">
        <div>
          <button
            className="icon-button"
            aria-label="Previous page"
            disabled={page <= 1}
            onClick={() => onPage(page - 1)}
          >
            <ChevronLeft size={16} />
          </button>
          <span>
            {compact ? (
              `p. ${page} / ${paper.pages}`
            ) : (
              <>
                Page {page} <span className="subtle">of {paper.pages}</span>
              </>
            )}
          </span>
          <button
            className="icon-button"
            aria-label="Next page"
            disabled={page >= paper.pages}
            onClick={() => onPage(page + 1)}
          >
            <ChevronRight size={16} />
          </button>
        </div>
        <div className="reader-toolbar-actions">
          {compact && onExpandFull && (
            <button
              type="button"
              className="icon-button"
              title="Open full source reader"
              aria-label="Expand full source reader"
              onClick={onExpandFull}
            >
              <Maximize2 size={14} />
            </button>
          )}
          <a
            className="text-button"
            href={`/api/documents/${paper.id}/pdf#page=${page}`}
            target="_blank"
            rel="noreferrer"
          >
            {compact ? 'PDF' : 'Original PDF'} <ExternalLink size={13} />
          </a>
          {compact && onClose && (
            <button
              type="button"
              className="icon-button"
              title="Close split PDF"
              aria-label="Close split PDF"
              onClick={onClose}
            >
              <X size={15} />
            </button>
          )}
        </div>
      </div>
      <div className="reader-content" ref={content}>
        <div className="pdf-page">
          {imageError ? (
            <p role="alert">Page preview could not load. Open the original PDF to inspect it.</p>
          ) : (
            <>
              <img
                src={`/api/documents/${paper.id}/pages/${page}/image`}
                alt={`Page ${page} of ${paper.title}`}
                onLoad={scrollToAnchor}
                onError={() => setImageError(true)}
              />
              {size &&
                passages
                  .filter((p) => p.page === page)
                  .map((p) => (
                    <button
                      key={p.id}
                      className={`passage-region ${p.id === anchor ? 'highlighted' : ''}`}
                      aria-label={`Inspect passage: ${p.text.slice(0, 60)}`}
                      style={{
                        left: `${(p.bbox[0] / size[0]) * 100}%`,
                        top: `${(p.bbox[1] / size[1]) * 100}%`,
                        width: `${((p.bbox[2] - p.bbox[0]) / size[0]) * 100}%`,
                        height: `${((p.bbox[3] - p.bbox[1]) / size[1]) * 100}%`,
                      }}
                      onClick={() => onPassage(p)}
                    />
                  ))}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
