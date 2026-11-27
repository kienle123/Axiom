import { useEffect, useState } from 'react';
import { sourceCrop } from './sourceGeometry';
import type { Passage } from './types';

/** The original PDF supplies all notation, including unsupported/scanned glyphs. */
export default function PdfExcerpt({
  documentId,
  passage,
  size,
}: {
  documentId: string;
  passage: Passage;
  size: readonly number[] | undefined;
}) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [documentId, passage.id]);
  const crop = size && sourceCrop(passage.bbox, size);
  if (!crop)
    return <p className="subtle">Source crop unavailable. Open the original PDF to inspect this passage.</p>;
  const { x, y, width, height } = crop;
  return (
    <figure className="pdf-excerpt">
      <div className="pdf-excerpt-viewport">
        {failed ? (
          <p role="alert" className="subtle">
            Could not load the excerpt. Open the original PDF to inspect it.
          </p>
        ) : (
          <svg
            role="img"
            aria-label={`Original PDF notation, page ${passage.page}`}
            viewBox={`${x} ${y} ${width} ${height}`}
            width={width}
            height={height}
          >
            <title>{`Original source block · page ${passage.page}`}</title>
            <image
              href={`/api/documents/${documentId}/pages/${passage.page}/image`}
              width={size![0]}
              height={size![1]}
              onError={() => setFailed(true)}
            />
          </svg>
        )}
      </div>
    </figure>
  );
}
