import { useLayoutEffect, useRef, useState } from 'react';
import katex, { type KatexOptions } from 'katex';
import { formulaBody, mathLayoutSegments } from './mathSegments';

const options: KatexOptions = {
  trust: false,
  throwOnError: true,
  strict: 'ignore',
  maxExpand: 1000,
  maxSize: 20,
  output: 'htmlAndMathml',
};

/** Typeset explicit notation; flattened PDF text requires its source typesetting. */
export function MathText({ text, className = '' }: { text: string; className?: string }) {
  const element = useRef<HTMLSpanElement>(null);
  const [failed, setFailed] = useState(false);
  useLayoutEffect(() => {
    if (!element.current) return;
    const fragment = document.createDocumentFragment();
    let invalid = false;
    for (const part of mathLayoutSegments(text)) {
      if (part.kind === 'text') {
        fragment.append(document.createTextNode(part.source));
        continue;
      }
      const span = document.createElement('span');
      span.className = `math-expression ${part.display ? 'math-display' : 'math-inline'}`;
      try {
        katex.render(part.latex, span, { ...options, displayMode: part.display, macros: {} });
      } catch {
        span.textContent = part.source;
        invalid = true;
      }
      fragment.append(span);
    }
    element.current.replaceChildren(fragment);
    setFailed(invalid);
  }, [text]);
  return (
    <span
      ref={element}
      className={`math-text ${className}`}
      data-math-error={failed || undefined}
      title={failed ? 'Some notation could not be rendered. The original text is shown.' : undefined}
    />
  );
}

/** Standalone formulas accept either a LaTeX body or matching outer delimiters. */
export function MathFormula({ latex }: { latex: string }) {
  const element = useRef<HTMLSpanElement>(null);
  const [failed, setFailed] = useState(false);
  useLayoutEffect(() => {
    if (!element.current) return;
    try {
      katex.render(formulaBody(latex), element.current, { ...options, displayMode: true, macros: {} });
      setFailed(false);
    } catch {
      element.current.textContent = latex;
      setFailed(true);
    }
  }, [latex]);
  return (
    <span className="formula">
      <span ref={element} />
      {failed && (
        <span className="math-error-note">Unable to typeset this notation; original LaTeX shown.</span>
      )}
    </span>
  );
}

export function MathPreview({ text }: { text: string }) {
  return (
    <div className="math-preview">
      <span className="math-preview-label">Live preview</span>
      <MathText text={text || 'Your statement will appear here.'} />
      <span className="math-hint">
        {
          'Math: $…$ or \\(…\\) inline; $$…$$ or \\[…\\] for display equations. LaTeX equation/align environments are also supported.'
        }
      </span>
    </div>
  );
}
