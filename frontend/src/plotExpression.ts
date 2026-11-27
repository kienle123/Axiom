import { formulaBody, mathSegments } from './mathSegments';
import type { Graph, GraphNode } from './types';

type Variables = Readonly<Record<string, number>>;
type Evaluate = (variables: Variables) => number;
export type PlotRelation = '=' | '≤' | '≥' | '<' | '>';
type Limit = { value: number; inclusive: boolean };
type Domain = { lower?: Limit; upper?: Limit };
export type PlotDomains = Record<string, Domain>;
export type PlotExpression = {
  formula: string;
  variable: string;
  output: string;
  relation: PlotRelation;
  parameters: string[];
  evaluate: Evaluate;
};

const greek = {
  alpha: 'α',
  beta: 'β',
  gamma: 'γ',
  delta: 'δ',
  Delta: 'Δ',
  epsilon: 'ε',
  eta: 'η',
  theta: 'θ',
  kappa: 'κ',
  lambda: 'λ',
  mu: 'μ',
  nu: 'ν',
  rho: 'ρ',
  sigma: 'σ',
  tau: 'τ',
  phi: 'φ',
  omega: 'ω',
  pi: 'π',
};
const symbol = /^[A-Za-zαβγδΔεηθκλμνρστυφωπ]$/u;
const functions = new Map<string, (value: number) => number>([
  ['sin', Math.sin],
  ['cos', Math.cos],
  ['tan', Math.tan],
  ['exp', Math.exp],
  ['ln', Math.log],
  ['log10', Math.log10],
  ['sqrt', Math.sqrt],
  ['abs', Math.abs],
]);
const comparison: Record<string, string> = {
  '\\le': '≤',
  '\\leq': '≤',
  '\\ge': '≥',
  '\\geq': '≥',
  '\\lt': '<',
  '\\gt': '>',
  '<=': '≤',
  '>=': '≥',
};
const opposite: Record<string, string> = { '<': '>', '>': '<', '≤': '≥', '≥': '≤' };
const minimum = (relation: string) => relation === '>' || relation === '≥';

function notation(formula: string): string {
  return formulaBody(formula)
    .replace(/^\\begin\{(equation\*?)\}([\s\S]*)\\end\{\1\}$/, '$2')
    .replace(/\\tag\{[A-Za-z\d.]+\}\s*$/, '')
    .replace(/\\(?:left|right)\b/g, '')
    .replace(/\\[,;!]|\\(?:quad|qquad)\b/g, ' ')
    .replace(/\\(?:cdot|times)\b|[·×]/g, '*')
    .replace(/−/g, '-')
    .replace(/\\(?:leq?|geq?|lt|gt)\b|<=|>=/g, (relation) => comparison[relation])
    .replace(/ϵ|\\varepsilon\b/g, 'ε')
    .replace(/\\dfrac\b|\\tfrac\b/g, '\\frac')
    .replace(/\\([A-Za-z]+)\b/g, (match, name: string) => {
      if (Object.hasOwn(greek, name)) return greek[name as keyof typeof greek];
      return functions.has(name) || name === 'frac' ? name : match;
    })
    .replaceAll('{', '(')
    .replaceAll('}', ')')
    .trim();
}

function compile(expression: string): { evaluate: Evaluate; symbols: string[] } {
  // Tokenize the complete expression. Paper content never becomes executable code.
  const pieces =
    expression.match(/(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|[A-Za-z][A-Za-z\d]*|[^\s]/gu) ?? [];
  const used = new Set<string>();
  let at = 0;
  const peek = () => pieces[at];
  const take = (token: string) => {
    if (peek() !== token) throw new Error('Unexpected token');
    at++;
  };
  const operand = (token: string | undefined) =>
    token !== undefined &&
    (token === '(' ||
      token === 'frac' ||
      token === 'pi' ||
      functions.has(token) ||
      symbol.test(token) ||
      /^(?:\d|\.\d)/.test(token));
  function group(): Evaluate {
    take('(');
    const evaluate = sum();
    take(')');
    return evaluate;
  }
  function primary(): Evaluate {
    if (peek() === '(') return group();
    const token = pieces[at++];
    if (token === 'frac') {
      const numerator = group(),
        denominator = group();
      return (values) => numerator(values) / denominator(values);
    }
    const operation = functions.get(token);
    if (operation) {
      const argument = group();
      return (values) => operation(argument(values));
    }
    if (token === 'e') return () => Math.E;
    if (token === 'pi' || token === 'π') return () => Math.PI;
    if (symbol.test(token ?? '')) {
      used.add(token);
      return (values) => values[token];
    }
    if (/^(?:\d|\.\d)/.test(token ?? '') && Number.isFinite(Number(token))) return () => Number(token);
    throw new Error('Unsupported symbol');
  }
  function signed(): Evaluate {
    const sign = peek();
    if (sign === '+' || sign === '-') {
      at++;
      const value = signed();
      return sign === '-' ? (values) => -value(values) : value;
    }
    const base = primary();
    if (peek() !== '^') return base;
    at++;
    const exponent = signed();
    return (values) => Math.pow(base(values), exponent(values));
  }
  function product(): Evaluate {
    let result = signed();
    while (peek() === '*' || peek() === '/' || operand(peek())) {
      const op = peek();
      if (op === '*' || op === '/') at++;
      const left = result,
        right = signed();
      result =
        op === '/' ? (values) => left(values) / right(values) : (values) => left(values) * right(values);
    }
    return result;
  }
  function sum(): Evaluate {
    let result = product();
    while (peek() === '+' || peek() === '-') {
      const op = pieces[at++];
      const left = result,
        right = product();
      result =
        op === '+' ? (values) => left(values) + right(values) : (values) => left(values) - right(values);
    }
    return result;
  }
  const evaluate = sum();
  if (at !== pieces.length) throw new Error('Incomplete expression');
  return { evaluate, symbols: [...used] };
}

export function parsePlotExpression(
  formula: string,
  { requireEquation = false, allowBounds = true } = {},
): PlotExpression | null {
  if (!formula.trim() || formula.length > 500) return null;
  const text = notation(formula);
  const parts = text.split(allowBounds ? /([=≤≥<>])/ : /(=)/);
  if (parts.length > 3 || (requireEquation && parts.length !== 3)) return null;
  const left = parts.length === 3 ? parts[0].trim() : '';
  const relation = (parts.length === 3 ? parts[1] : '=') as PlotRelation;
  const named = /^([\p{L}])\s*\(\s*([\p{L}])\s*\)$/u.exec(left);
  if (parts.length === 3 && !symbol.test(left) && !(named && symbol.test(named[1]) && symbol.test(named[2])))
    return null;
  try {
    const { evaluate, symbols } = compile(parts.at(-1)!);
    const output = named?.[1] || left || 'y';
    if (!symbols.length || symbols.includes(output)) return null;
    const variable = named?.[2] ?? ['x', 't'].find((name) => symbols.includes(name)) ?? symbols[0];
    if (!symbols.includes(variable)) return null;
    const parameters = symbols.filter((name) => name !== variable);
    if (parameters.length > 3) return null;
    return { formula, variable, output, relation, parameters, evaluate };
  } catch {
    return null;
  }
}

export function canVisualize(node: GraphNode): boolean {
  return [
    'claim',
    'experimental_claim',
    'hypothesis',
    'theorem',
    'lemma',
    'proposition',
    'corollary',
    'mathematical_relation',
  ].includes(node.type);
}

function readLimit(text: string): number | undefined {
  try {
    const { evaluate, symbols } = compile(text);
    const value = symbols.length ? NaN : evaluate({});
    return Number.isFinite(value) ? value : undefined;
  } catch {
    return undefined;
  }
}

/** Recover numeric restrictions only from explicit assumption phrases in the same statement. */
function statedDomains(segments: ReturnType<typeof mathSegments>): PlotDomains {
  const domains: PlotDomains = {};
  const cue =
    /\b(?:(?:fix|assume|take)(?:\s+(?:the\s+)?(?:constants?|parameters?|variables?))?|for\s+(?:all|every|each)|where)\s*$/i;
  const record = (names: string, relation: string, value: number | undefined) => {
    const symbols = names.split(',').map((name) => name.trim());
    if (value === undefined || !symbols.every((name) => symbol.test(name))) return;
    const side = minimum(relation) ? 'lower' : 'upper';
    const inclusive = relation === '≥' || relation === '≤';
    for (const name of symbols) {
      const domain = (domains[name] ??= {});
      const previous = domain[side];
      if (
        !previous ||
        (value === previous.value && !inclusive) ||
        (side === 'lower' ? value > previous.value : value < previous.value)
      )
        domain[side] = { value, inclusive };
    }
  };
  segments.forEach((part, index) => {
    const prefix = segments[index - 1];
    if (
      part.kind !== 'math' ||
      part.display ||
      part.latex.length > 500 ||
      prefix?.kind !== 'text' ||
      !cue.test(prefix.source)
    )
      return;
    const pieces = notation(part.latex).split(/([<>≥≤])/);
    if (pieces.length === 5) {
      const left = readLimit(pieces[0]),
        right = readLimit(pieces[4]);
      if (left === undefined || right === undefined || minimum(opposite[pieces[1]]) === minimum(pieces[3]))
        return;
      record(pieces[2], opposite[pieces[1]], left);
      record(pieces[2], pieces[3], right);
    } else if (pieces.length === 3) {
      record(pieces[0], pieces[1], readLimit(pieces[2]));
      record(pieces[2], opposite[pieces[1]], readLimit(pieces[0]));
    }
  });
  for (const [name, { lower, upper }] of Object.entries(domains)) {
    if (lower && upper && lower.value >= upper.value) delete domains[name];
  }
  return domains;
}

export function findPlotExpressions(
  node: GraphNode,
  graph: Graph,
): { expression: PlotExpression; domains: PlotDomains; equation: GraphNode }[] {
  const linked = new Set(
    graph.edges
      .filter((edge) => !edge.structural && edge.type !== 'reported_in')
      .flatMap((edge) =>
        edge.source === node.id ? [edge.target] : edge.target === node.id ? [edge.source] : [],
      ),
  );
  const choices = (equation: GraphNode) => {
    const relationNode = equation.type === 'mathematical_relation';
    const segments = mathSegments(equation.statement);
    const spans = segments.filter((part) => part.kind === 'math');
    const displays = spans.filter((part) => part.display);
    const domains = statedDomains(segments);
    const candidates = [
      ...(equation.latex ? [parsePlotExpression(equation.latex)] : []),
      ...displays.map((part) => parsePlotExpression(part.latex, { requireEquation: true })),
    ];
    if (!candidates.some(Boolean)) {
      candidates.push(
        ...spans
          .filter((part) => !part.display)
          .map((part) =>
            parsePlotExpression(part.latex, {
              requireEquation: !relationNode,
              allowBounds: relationNode,
            }),
          ),
      );
      if (!spans.length && relationNode)
        candidates.push(parsePlotExpression(equation.statement, { requireEquation: true }));
    }
    const unique = new Set<string>();
    return candidates.flatMap((expression) => {
      if (!expression) return [];
      const key = notation(expression.formula).replace(/\s/g, '');
      if (unique.has(key)) return [];
      unique.add(key);
      return [{ expression, domains, equation }];
    });
  };
  const own = choices(node);
  return (
    own.length
      ? own
      : graph.nodes
          .filter((peer) => peer.type === 'mathematical_relation' && linked.has(peer.id))
          .flatMap(choices)
  ).slice(0, 32);
}
