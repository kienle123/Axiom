import {BookOpen,ChevronDown,LayoutDashboard,ListTree} from 'lucide-react';
import {CitedText} from './Citations';
import {nodeName} from './graphPresentation';
import {outlineGroups,sourceOrder,type GraphMode} from './graphNavigation';
import type {Graph,GraphNode,Passage} from './types';

export default function PaperOutline({graph,passages,selected,mode,onSelect,onOverview,onAll}:{graph:Graph;passages:Passage[];selected:string|null;mode:GraphMode;onSelect:(node:GraphNode)=>void;onOverview:()=>void;onAll:()=>void}) {
 const nodes=sourceOrder(graph.nodes.filter(n=>n.type!=='source'),passages);
 return <nav className="paper-outline" aria-label="Paper outline"><div className="paper-outline-heading"><ListTree size={16}/><strong>Paper outline</strong></div>
 <div className="outline-views"><button className={mode==='overview'?'active':''} aria-pressed={mode==='overview'} onClick={onOverview}><LayoutDashboard size={15}/>Overview</button><button className={mode==='all'?'active':''} aria-pressed={mode==='all'} onClick={onAll}><BookOpen size={15}/>All nodes <span>{nodes.length}</span></button></div>
 {outlineGroups.map(group=>{const members=nodes.filter(n=>group.types.includes(n.type));return members.length>0&&<details key={group.label} open className="outline-group"><summary>{group.label}<span>{members.length}</span><ChevronDown size={12}/></summary><div>{members.map(n=>{const page=passages.find(p=>n.anchors.some(a=>a.passage_id===p.id))?.page;return <button key={n.id} data-node-id={n.id} className={`outline-node ${selected===n.id?'active':''}`} aria-current={selected===n.id?'true':undefined} onClick={()=>onSelect(n)}><span><CitedText text={nodeName(n,graph)}/></span><small>{n.candidate&&<span className="outline-pending" aria-label="Unreviewed"/>}{page?`p. ${page}`:'Manual'}</small></button>;})}</div></details>;})}
 {!nodes.length&&<p className="subtle outline-empty">Extract knowledge or add a node to begin.</p>}
 </nav>;
}
