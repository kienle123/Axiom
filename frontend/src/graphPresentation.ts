import {mathExcerpt,mathSegments} from './mathSegments';
import {humanize,type Graph,type GraphNode} from './types';

/** Labels/excerpts only; never paraphrase or mutate scientific statements. */
export function nodeName(node:Pick<GraphNode,'name'|'statement'|'type'>&Partial<Pick<GraphNode,'id'>>,graph?:Graph):string {
  if(node.name?.trim())return node.name.trim();
  const statement=node.statement.trim();
  if(node.type==='proof'&&node.id&&graph&&!/^Proof\s+(?:of|for)\b/i.test(statement)) {
    const ids=new Set(graph.edges.filter(e=>e.type==='proved_by'&&e.target===node.id).map(e=>e.source));
    const goals=graph.nodes.filter(n=>ids.has(n.id));
    if(goals.length===1)return `Proof of ${nodeName(goals[0])}`;
    if(goals.length>1)return `Proof (${goals.length} results)`;
  }
  const heading=/^(?:(?:Proof\s+(?:of|for)\s+)?(?:Theorem|Lemma|Proposition|Corollary|Definition|Assumption|Conjecture)\s+\(?[A-Z\d][\w.]*(?:\))?|Proof|Derivation|Experiment)\b/i.exec(statement);
  if(heading)return heading[0].replace(/[.:]+$/,'');
  const plain=mathSegments(statement).map(p=>p.kind==='math'?'…':p.source).join('').replace(/\s+/g,' ');
  if(/^[\s.…]*$/.test(plain))return humanize(node.type).replace(/^./,c=>c.toUpperCase())+(node.id?' '+node.id.slice(0,4):'');
  const first=plain.split(/(?<=[.!?])\s/)[0];
  return first.length>72?first.slice(0,69).trimEnd()+'…':first||humanize(node.type);
}

export function nodeSummary(node:Pick<GraphNode,'summary'|'statement'>):string {
  return node.summary?.trim()||mathExcerpt(node.statement,240);
}
