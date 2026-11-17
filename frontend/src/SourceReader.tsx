import {mathExcerpt} from './mathSegments';
import {ChevronLeft, ChevronRight, ExternalLink, Link2} from 'lucide-react';
import {useEffect, useState} from 'react';
import type {GraphNode, Paper, Passage} from './types';
import {CitedText} from './Citations';
import PdfExcerpt from './PdfExcerpt';

export default function SourceReader({paper, passages, nodes, anchor, onSelect}: {paper: Paper; passages: Passage[]; nodes: GraphNode[]; anchor: string | null; onSelect: (n: GraphNode) => void}) {
  const [page, setPage] = useState(1);
  const [imageError, setImageError] = useState(false);
  const [active, setActive] = useState(anchor);
  const current = passages.find(p=>p.id===active);
  useEffect(()=>{setPage(1);setActive(null);},[paper.id]);
  useEffect(()=>{setActive(anchor);const p=passages.find(p=>p.id===anchor);if(p)setPage(p.page);},[anchor,passages]);
  useEffect(()=>setImageError(false),[page,paper.id]);
  const size = paper.metadata.page_sizes[page-1];
  return <div className="reader">
    <div className="reader-toolbar"><div><button className="icon-button" aria-label="Previous page" disabled={page===1} onClick={()=>setPage(p=>p-1)}><ChevronLeft size={16}/></button><span>Page {page} <span className="subtle">of {paper.pages}</span></span><button className="icon-button" aria-label="Next page" disabled={page===paper.pages} onClick={()=>setPage(p=>p+1)}><ChevronRight size={16}/></button></div><a className="text-button" href={`/api/documents/${paper.id}/pdf#page=${page}`} target="_blank" rel="noreferrer">Original PDF <ExternalLink size={13}/></a></div>
    <div className="reader-content"><div className="pdf-page">{imageError ? <p role="alert">Page preview could not load. Open the original PDF to inspect it.</p>:<><img src={`/api/documents/${paper.id}/pages/${page}/image`} alt={`Page ${page} of ${paper.title}`} onError={()=>setImageError(true)}/>{passages.filter(p=>p.page===page).map(p=><button key={p.id} className={`passage-region ${p.id===active?'highlighted':''}`} aria-label={`Inspect passage: ${p.text.slice(0,60)}`} title="Inspect this source passage" style={{left:`${p.bbox[0]/size[0]*100}%`,top:`${p.bbox[1]/size[1]*100}%`,width:`${(p.bbox[2]-p.bbox[0])/size[0]*100}%`,height:`${(p.bbox[3]-p.bbox[1])/size[1]*100}%`}} onClick={()=>setActive(p.id)}/>)}</>}</div>
    <div className="reader-passages"><span className="eyebrow">Passage → knowledge</span><h3>{current?'Linked assertions':'Inspect the source'}</h3><p className="subtle">Select a text block on the page to see its extracted knowledge.</p>{current&&<div className="reader-source" key={current.id}><span className="source-block-label">Original PDF block · p. {current.page}</span><PdfExcerpt documentId={paper.id} passage={current} size={paper.metadata.page_sizes[current.page-1]}/><details className="extracted-source-text"><summary>Extracted text</summary><blockquote><CitedText text={current.text} raw/></blockquote></details></div>}{current && nodes.filter(n=>n.anchors.some(a=>a.passage_id===current.id)).map(n=><article className="linked-claim" tabIndex={0} role="group" aria-label="Select linked claim" onKeyDown={e=>{if(e.key==='Enter'&&e.target===e.currentTarget)onSelect(n);}} key={n.id} onClick={()=>onSelect(n)}><Link2 size={14}/><CitedText text={mathExcerpt(n.statement)}/></article>)}{current&&!nodes.some(n=>n.anchors.some(a=>a.passage_id===current.id))&&<p className="subtle">No knowledge is linked to this passage yet.</p>}</div></div>
  </div>;
}
