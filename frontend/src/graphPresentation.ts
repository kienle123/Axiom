import { mathExcerpt, mathSegments } from './mathSegments';
import { humanize, type Graph, type GraphNode } from './types';

const resultHeading =
  /^(?:Proof\s+(?:of|for)\s+)?(?:Theorem|Lemma|Proposition|Corollary|Claim|Definition|Assumption|Conjecture)\s+\(?(?:\d+(?:\.\d+)*[a-z]?|[A-Z](?:\.\d+)*|[IVXLCDM]{2,})\)?(?=\s|[.,:;–—(]|$)/i;
const topicKinds = new Set<GraphNode['type']>([
  'claim',
  'experimental_claim',
  'hypothesis',
  'model',
  'evidence',
  'method',
]);
const introductoryClause =
  /^(?:In this (?:paper|section|work),\s*|Consequently,\s*|Therefore,\s*|This motivates (?:our )?(?:first |next )?question:\s*)/i;

function titleCaseStart(text: string): string {
  return text.replace(/^\p{Ll}/u, (letter) => letter.toUpperCase());
}

function statementTopic(statement: string): string {
  const text = statement.replace(introductoryClause, '');
  // Extract the stated topic from common author framing. Keep clauses with
  // conditions or qualifiers intact when there is no clear topic boundary.
  const construction =
    /^We (?:prove|derive|establish|obtain)\s+(?:the\s+)?(.{6,65}?)(?=\s+(?:using|by)\b|[.?!]$|$)/i.exec(text);
  if (
    construction &&
    !/^that\b/i.test(construction[1]) &&
    !/^\(?[A-Z]\b/.test(construction[1]) &&
    !resultHeading.test(construction[1])
  ) {
    return titleCaseStart(construction[1]);
  }
  const question = /^Does [A-Z][A-Z0-9-]+ (?:yield|provide|offer) ([^?,]{5,58})(?=,\s*and\b|\?)/.exec(text);
  if (question) return titleCaseStart(question[1]) + '?';
  return titleCaseStart(text.replace(/^We (?:show|find|observe|report|prove|demonstrate) that\s+/i, ''));
}

function derivationTitle(id: string, graph: Graph): string | null {
  const outputs = new Set(
    graph.edges
      .filter((edge) => edge.type === 'derived_from' && edge.target === id)
      .map((edge) => edge.source),
  );
  if (!outputs.size) return null;
  const headings = graph.nodes
    .filter((node) => outputs.has(node.id))
    .map((node) => resultHeading.exec(node.statement.trim())?.[0]);
  if (headings.length !== outputs.size || headings.some((heading) => !heading || /^proof\b/i.test(heading)))
    return null;
  const results = [...new Set(headings as string[])];
  const [kind] = results[0].split(' ');
  if (results.length > 1 && results.every((result) => result.startsWith(kind + ' '))) {
    const plural = kind === 'Corollary' ? 'Corollaries' : kind + 's';
    return `Derives ${plural} ${results.map((result) => result.slice(kind.length + 1)).join(', ')}`;
  }
  return `Derives ${results.join(', ')}`;
}

/** Labels/excerpts only; never paraphrase or mutate scientific statements. */
export function nodeName(
  node: Pick<GraphNode, 'name' | 'statement' | 'type'> & Partial<Pick<GraphNode, 'id'>>,
  graph?: Graph,
): string {
  if (node.name?.trim()) return node.name.trim();
  const statement = node.statement.trim();
  if (node.type === 'proof' && node.id && graph && !/^Proof\s+(?:of|for)\b/i.test(statement)) {
    const ids = new Set(
      graph.edges.filter((e) => e.type === 'proved_by' && e.target === node.id).map((e) => e.source),
    );
    const goals = graph.nodes.filter((n) => ids.has(n.id));
    if (goals.length === 1) {
      const goal = goals[0];
      return `Proof of ${goal.name?.trim() || resultHeading.exec(goal.statement.trim())?.[0] || nodeName(goal)}`;
    }
    if (goals.length > 1) return `Proof (${goals.length} results)`;
  }
  const heading = resultHeading.exec(statement);
  if (heading) {
    const subject = /^\s*\(([^()]{3,36})\)\s*(?=[.:–—]|$)/.exec(statement.slice(heading[0].length))?.[1];
    if (subject && !/[[$\]\\]/.test(subject)) {
      if (node.type === 'concept') return subject;
      if (!/^proof\b/i.test(heading[0])) return `${heading[0]} · ${subject}`;
    }
    return heading[0];
  }
  if (node.type === 'derivation' && node.id && graph) {
    const title = derivationTitle(node.id, graph);
    if (title && title.length <= 72) return title;
  }
  const plain = mathSegments(statement)
    .map((p) => (p.kind === 'math' ? '…' : p.source))
    .join('')
    .replace(/\s+/g, ' ');
  if (/^[\s.…]*$/.test(plain))
    return (
      humanize(node.type).replace(/^./, (c) => c.toUpperCase()) + (node.id ? ' ' + node.id.slice(0, 4) : '')
    );
  const first = plain.split(/(?<=[.!?])\s/)[0];
  const topic = topicKinds.has(node.type)
    ? statementTopic(first)
    : first.replace(/^(Proof|Derivation|Experiment)[.:–—]$/i, '$1');
  return topic.length > 72 ? topic.slice(0, 69).trimEnd() + '…' : topic || first || humanize(node.type);
}

export function nodeSummary(node: Pick<GraphNode, 'summary' | 'statement'>): string {
  return node.summary?.trim() || mathExcerpt(node.statement, 240);
}

export function compactNodeName(name: string, type: GraphNode['type'], shortenHeading = false): string {
  let plain = mathSegments(name)
    .map((part) => (part.kind === 'math' ? '…' : part.source))
    .join('')
    .trim()
    .replace(/\s+/g, ' ');
  const heading = resultHeading.exec(plain);
  if (
    shortenHeading &&
    heading &&
    plain.slice(heading[0].length).startsWith(' · ') &&
    !/^proof\b/i.test(heading[0])
  ) {
    // The marker's color and the inspector carry the kind; give its caption the space.
    plain = plain.slice(plain.indexOf(' ') + 1);
  }
  if (!plain || /^[.…\s]+$/.test(plain))
    return humanize(type).replace(/^./, (letter) => letter.toUpperCase());
  const chars = Array.from(plain);
  if (chars.length <= 34) return plain;
  const excerpt = chars.slice(0, 33).join('');
  const end = excerpt.lastIndexOf(' ');
  return (end > 23 ? excerpt.slice(0, end) : excerpt.trimEnd()) + '…';
}
