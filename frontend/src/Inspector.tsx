import {mathExcerpt} from './mathSegments';
import {useEffect, useRef, useState} from 'react';
import {ArrowUpRight, BookOpen, Check, ChevronDown, Clock3, FileText, History, Pencil, Save, ShieldCheck, Trash2, X} from 'lucide-react';
import {api} from './api';
import {MathFormula, MathPreview, MathText} from './MathText';
import {CitedText} from './Citations';
import SourceTypesetting from './SourceTypesetting';
import PdfExcerpt from './PdfExcerpt';
import {nodeName,nodeSummary} from './graphPresentation';
import {humanize, kinds, toKnowledge, type Assessment, type Graph, type GraphEdge, type GraphNode, type Knowledge, type NodePresentation, type Paper, type Passage, type Revision} from './types';

export default function Inspector({node, paper, graph, passages, busy, onClose, onSave, onReview, onSource, onSelect, onReviewEdge,onEditEdge,onDelete}: {
  paper?:Paper;
  node: GraphNode; graph:Graph; onSelect:(node:GraphNode)=>void; onReviewEdge:(edge:GraphEdge,action:'accept'|'reject')=>Promise<void>; passages: Passage[]; busy: boolean; onClose: () => void;
  onSave: (knowledge: Knowledge, note: string, presentation:NodePresentation) => Promise<void>;
  onEditEdge:(edge:GraphEdge)=>void;onDelete:()=>void;
  onReview: (action: 'accept' | 'reject', knowledge?: Knowledge, note?: string) => Promise<void>;
  onSource: (id: string) => void;
}) {
  const [saveError,setSaveError]=useState('');
  const relationships=graph.edges.filter(e=>e.type!=='reported_in'&&(e.source===node.id||e.target===node.id));
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(toKnowledge(node));
  const [note, setNote] = useState('');
  const [name,setName]=useState(node.name??''),[summary,setSummary]=useState(node.summary??'');
  const [tab, setTab] = useState<'details' | 'history'>('details');
  const [history, setHistory] = useState<Revision[]>([]);
  const [historyError, setHistoryError] = useState('');
  const body=useRef<HTMLDivElement>(null);
  useEffect(()=>{if(body.current)body.current.scrollTop=0;},[node.id,tab]);
  useEffect(() => {setDraft(toKnowledge(node)); setName(node.name??'');setSummary(node.summary??'');setEditing(false); setNote('');setSaveError(''); setTab('details');}, [node.id, node.version]);
  useEffect(() => {
    let live = true;
    api<Revision[]>(`/history/${node.id}`).then(r => {if(live) {setHistory(r); setHistoryError('');}}).catch(e => {if(live)setHistoryError(e.message);});
    return () => {live = false;};
  }, [node.id, node.version,node.graph_version]);
  const field = <K extends keyof Knowledge>(key: K, value: Knowledge[K]) => setDraft(d => ({...d, [key]:value}));
  return <aside className="inspector">
    <div className="inspector-heading"><span><span className="type-dot"/> Knowledge details</span><button className="icon-button" onClick={onClose} aria-label="Close details"><X size={17}/></button></div>
    <div className="inspector-tabs"><button className={tab==='details'?'active':''} onClick={()=>setTab('details')}>Details</button><button className={tab==='history'?'active':''} onClick={()=>setTab('history')}><History size={13}/> History <span>{history.length}</span></button></div>
    <div className="inspector-body" ref={body}>
      {tab === 'history' ? <div className="history-list">{historyError && <p role="alert">{historyError}</p>}{history.map(r => <article key={r.id}><div><Clock3 size={14}/><strong>{humanize(r.action)}</strong><span>{r.action.includes('_graph_')?'view v':'v'}{r.version}</span></div><time>{new Date(r.created_at).toLocaleString()}</time>{r.note && <p>{r.note}</p>}<details><summary>Inspect stored revision</summary><pre>{JSON.stringify({before:r.before, after:r.after},null,2)}</pre></details></article>)}</div> : <>
        <div className="inspector-meta"><span className={`badge ${node.type}`}>{humanize(node.type)}</span><span className="mono">{node.id.slice(0,8)} · v{node.version}</span></div>
        {!editing&&<SourceTypesetting key={node.id} node={node} paper={paper} passages={passages} onSource={onSource}/>}
        {editing ? <><label className="field-label">Node name<input value={name} maxLength={160} placeholder={nodeName({...node,name:''},graph)} onChange={e=>setName(e.target.value)}/></label><label className="field-label">Card summary<textarea rows={3} value={summary} maxLength={1200} placeholder={nodeSummary({...node,summary:''})} onChange={e=>setSummary(e.target.value)}/></label><p className="subtle">The name appears when collapsed. Leave either field empty to use an excerpt from the statement.</p><label className="field-label">Node type<select value={draft.type} onChange={e=>field('type',e.target.value as Knowledge['type'])}>{kinds.map(k=><option key={k} value={k}>{humanize(k)}</option>)}</select></label><label className="field-label">Canonical statement<textarea rows={5} value={draft.statement} onChange={e=>field('statement',e.target.value)}/></label><MathPreview text={draft.statement}/></> : <h2 className="claim-title"><CitedText text={node.statement}/></h2>}
        <div className={`review-pill ${node.candidate?'pending':'reviewed'}`}>{node.candidate?<Clock3 size={13}/>:<ShieldCheck size={13}/>} {node.type==='source'?'Source record':node.candidate?'Awaiting human review':'Human reviewed'}<span>·</span>{humanize(node.interpretation)}</div>
        {node.type !== 'source' && <div className="scientific-note"><ShieldCheck size={15}/><p>Review records your interpretation. Scientific validity is assessed separately.</p></div>}
        {!editing&&node.type!=='source'&&<section className="detail-section dependencies"><div className="section-title"><span>Scientific connections</span><span className="small-count">{relationships.length}</span></div>{!relationships.length?<p className="subtle">No scientific dependencies are recorded for this node. Source links only locate the paper.</p>:relationships.map(edge=>{const other=graph.nodes.find(n=>n.id===(edge.source===node.id?edge.target:edge.source));const ready=[edge.source,edge.target].every(id=>graph.nodes.some(n=>n.id===id&&!n.candidate));return <article key={edge.id}><div className="dependency-direction"><strong>{humanize(edge.type)}</strong><span>{edge.source===node.id?'This node → connected node':'Connected node → this node'}</span> {edge.candidate&&<span>Awaiting review</span>}</div>{other&&<button className="dependency-node" onClick={()=>onSelect(other)}><span className={`badge ${other.type}`}>{humanize(other.type)}</span><span><MathText text={mathExcerpt(other.statement,400)}/></span><ArrowUpRight size={14}/></button>}<p><CitedText text={edge.rationale}/></p><button className="text-button" onClick={()=>onEditEdge(edge)}><Pencil size={12}/>Edit link</button>{edge.anchors?.map((a,i)=><button className="text-button" key={i} onClick={()=>onSource(a.passage_id)}>View relationship evidence <ArrowUpRight size={12}/></button>)}{edge.candidate&&<><div className="dependency-review"><button className="button" disabled={busy||!ready} onClick={()=>void onReviewEdge(edge,'accept')}>Accept connection</button><button className="button" disabled={busy} onClick={()=>void onReviewEdge(edge,'reject')}>Reject</button></div>{!ready&&<p className="subtle">Review both connected nodes before accepting this connection.</p>}</>}</article>;})}</section>}
        {node.type !== 'source' && <section className="detail-section"><div className="section-title"><span>Assessment</span><span className="subtle">Independent dimensions</span></div>{Object.entries(draft.evaluations).map(([key, value])=><div className="assessment-row" key={key}><span>{humanize(key)}</span>{editing?<select aria-label={humanize(key)} value={value} onChange={e=>field('evaluations',{...draft.evaluations,[key]:e.target.value as Assessment})}>{['unknown','supported','challenged','not_established'].map(v=><option key={v} value={v}>{humanize(v)}</option>)}</select>:<span className={`assessment ${value}`}><span/>{humanize(value)}</span>}</div>)}</section>}
        <section className="detail-section"><div className="section-title"><span><BookOpen size={14}/> Source provenance</span>{node.anchors.length>0&&<span className="small-count">{node.anchors.length}</span>}</div>{node.anchors.length ? node.anchors.map((a,i)=>{
          const passage = passages.find(p=>p.id===a.passage_id);
          return <div className="source-quote" key={i}><div><FileText size={13}/><span>Original PDF block</span><span>p. {passage?.page ?? '?'}</span></div>{passage&&node.document_id&&<PdfExcerpt documentId={node.document_id} passage={passage} size={paper?.metadata.page_sizes[passage.page-1]}/>}<details className="extracted-source-text" open={!passage}><summary>Extracted quotation</summary><blockquote><CitedText text={a.quote} raw/></blockquote></details><button className="text-button" onClick={()=>onSource(a.passage_id)}>View in source <ArrowUpRight size={13}/></button></div>;
        }): <p className="subtle">{node.type==='source'?'Imported PDF stored locally.':'No source anchor recorded.'}</p>}{node.original_statement && <details className="original"><summary>Original source statement <ChevronDown size={12}/></summary><p>{node.original_statement}</p></details>}</section>
        {node.type !== 'source' && <section className="detail-section"><div className="section-title"><span>Conditions & assumptions</span></div>{editing ? <><label className="field-label">Required assumptions (one per line)<textarea rows={2} value={draft.assumptions.join('\n')} onChange={e=>field('assumptions',e.target.value.split('\n').filter(Boolean))}/></label>{(['conditions','parameters','units','uncertainty'] as const).map(k=><label className="field-label" key={k}>{humanize(k)}<textarea rows={2} value={draft[k]} onChange={e=>field(k,e.target.value)}/></label>)}</>:<><dl className="conditions"><dt>Assumptions</dt><dd><MathText text={node.assumptions.length?node.assumptions.join('; '):'Not established'}/></dd><dt>Conditions</dt><dd><MathText text={node.conditions}/></dd><dt>Parameters</dt><dd><MathText text={node.parameters}/></dd><dt>Units</dt><dd><MathText text={node.units}/></dd><dt>Uncertainty</dt><dd><MathText text={node.uncertainty}/></dd></dl></>}</section>}
        {(node.latex || editing) && <section className="detail-section"><div className="section-title">Mathematical relation</div>{editing?<textarea aria-label="LaTeX" value={draft.latex ?? ''} onChange={e=>field('latex',e.target.value || null)}/>:<MathFormula latex={node.latex!}/>}<p className="subtle">Notation must be checked against the PDF.</p>{editing&&draft.latex&&<MathFormula latex={draft.latex}/>}</section>}
        {(node.notes || editing) && <section className="detail-section"><div className="section-title">Research notes</div>{editing?<textarea aria-label="Research notes" value={draft.notes} rows={4} onChange={e=>field('notes',e.target.value)}/>:<p className="notes-copy"><MathText text={node.notes}/></p>}</section>}
        {editing&&<label className="field-label">Revision note (optional)<textarea value={note} onChange={e=>setNote(e.target.value)} rows={2} placeholder="Optional context for this change"/></label>}
      </>}
    </div>
    {editing&&<div className="save-guidance"><span>{node.candidate?'Saving keeps this proposal awaiting review.':'Changes are saved with revision history.'}</span>{saveError&&<p role="alert">{saveError}</p>}</div>}
    {node.type !== 'source' && <div className="inspector-actions">{editing ? <><button className="button primary" disabled={busy || draft.statement.trim().length<3} onClick={async()=>{setSaveError('');try{await onSave(draft,note,{name,summary,expected_graph_version:node.graph_version??0});}catch(e){setSaveError(e instanceof Error?e.message:'Could not save this claim');}}}><Save size={15}/>{busy?'Saving…':'Save changes'}</button><button className="button" onClick={()=>{setDraft(toKnowledge(node));setEditing(false);}}>Cancel</button></>:<>{node.candidate?<><button className="button primary" disabled={busy} onClick={()=>onReview('accept')}><Check size={15}/>Accept candidate</button><button className="button reject" disabled={busy} onClick={()=>onReview('reject')} aria-label="Reject candidate"><X size={15}/></button></>:null}<button className="button" onClick={()=>{setTab('details');setEditing(true);}} aria-label="Edit knowledge"><Pencil size={14}/>Edit</button><button className="button danger node-delete-button" disabled={busy} onClick={onDelete} aria-label="Delete node"><Trash2 size={14}/></button></>}</div>}
  </aside>;
}
