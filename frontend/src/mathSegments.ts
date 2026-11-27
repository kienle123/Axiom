/** Explicit math boundaries shared by typesetting and citation recognition. */
export type MathSegment =
  { kind: 'text'; source: string } | { kind: 'math'; source: string; latex: string; display: boolean };
const environments = new Set([
  'equation',
  'equation*',
  'align',
  'align*',
  'alignat',
  'alignat*',
  'gather',
  'gather*',
  'aligned',
  'alignedat',
  'gathered',
  'split',
  'cases',
  'matrix',
  'pmatrix',
  'bmatrix',
  'Bmatrix',
  'vmatrix',
  'Vmatrix',
  'CD',
]);
const escaped = (text: string, index: number) => {
  let count = 0;
  while (index > 0 && text[--index] === '\\') count++;
  return count % 2 === 1;
};

export function mathSegments(text: string): MathSegment[] {
  const result: MathSegment[] = [];
  let cursor = 0,
    plain = 0;
  while (cursor < text.length) {
    if (escaped(text, cursor)) {
      cursor++;
      continue;
    }
    const begin = /^\\begin\{([^}]+)\}/.exec(text.slice(cursor));
    let left = '',
      right = '',
      display = false,
      environment = '';
    if (begin && environments.has(begin[1])) {
      left = begin[0];
      environment = begin[1];
      right = `\\end{${environment}}`;
      display = true;
    } else if (text.startsWith('$$', cursor)) {
      left = right = '$$';
      display = true;
    } else if (text.startsWith('\\[', cursor)) {
      left = '\\[';
      right = '\\]';
      display = true;
    } else if (text.startsWith('\\(', cursor)) {
      left = '\\(';
      right = '\\)';
    } else if (text[cursor] === '$') {
      left = right = '$';
    }
    if (!left) {
      cursor++;
      continue;
    }
    let end = cursor + left.length,
      depth = 1;
    while (end < text.length) {
      if (!escaped(text, end)) {
        if (environment && text.startsWith(left, end)) {
          depth++;
          end += left.length;
          continue;
        }
        if (text.startsWith(right, end) && --depth === 0) break;
        // Only matching environment endings alter nesting depth.
        if (text.startsWith(right, end)) {
          end += right.length;
          continue;
        }
      }
      end++;
    }
    if (end >= text.length) {
      cursor += left.length;
      continue;
    }
    if (cursor > plain) result.push({ kind: 'text', source: text.slice(plain, cursor) });
    const source = text.slice(cursor, end + right.length);
    result.push({
      kind: 'math',
      source,
      latex: environment ? source : text.slice(cursor + left.length, end),
      display,
    });
    cursor = end + right.length;
    plain = cursor;
  }
  if (plain < text.length) result.push({ kind: 'text', source: text.slice(plain) });
  return result;
}

export function formulaBody(text: string): string {
  const trimmed = text.trim(),
    parts = mathSegments(trimmed);
  return parts.length === 1 && parts[0].kind === 'math' ? parts[0].latex : trimmed;
}

/** A display fallback only: never infer missing TeX or change the stored text. */
export function needsSourceTypesetting(text: string): boolean {
  return mathSegments(text).some(
    (part) => part.kind === 'text' && /[=≤≥∑∫√∂∇∞±∈∉⊆⊗⟨⟩α-ωΑ-Ω𝐀-𝟿]/u.test(part.source),
  );
}

/** Display math already creates a block; adjacent source newlines add no paragraph. */
export function mathLayoutSegments(text: string): MathSegment[] {
  const parts = mathSegments(text);
  return parts.map((part, index) => {
    if (part.kind === 'math') return part;
    const before = parts[index - 1],
      after = parts[index + 1];
    let source = part.source;
    if (before?.kind === 'math' && before.display) source = source.replace(/^[ \t]*\n[\s\n]*/, '');
    if (after?.kind === 'math' && after.display) source = source.replace(/[\s\n]*\n[ \t]*$/, '');
    return { kind: 'text', source };
  });
}

/** Bound card rendering without ever cutting a formula or changing stored text. */
export function mathExcerpt(text: string, limit = 600): string {
  if (text.length <= limit) return text;
  let output = '';
  for (const part of mathSegments(text)) {
    if (part.source.length + output.length <= limit) {
      output += part.source;
      continue;
    }
    if (part.kind === 'text') {
      const remaining = limit - output.length,
        fragment = part.source.slice(0, remaining);
      const end = fragment.lastIndexOf(' ');
      output += end > remaining / 2 ? fragment.slice(0, end) : fragment;
    }
    return output.trimEnd() ? output.trimEnd() + '…' : 'Open the claim to view this equation.';
  }
  return output;
}
