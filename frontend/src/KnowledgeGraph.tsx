import {useEffect, useMemo} from 'react';
import {Background, BackgroundVariant, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, useEdgesState, useNodesState, type Connection, type NodeProps} from '@xyflow/react';
import {BookOpen, Check, ChevronDown, ChevronUp, CircleDashed, GitBranch, Link2} from 'lucide-react';
import type {Graph, GraphEdge, GraphNode} from './types';
import {humanize} from './types';
import {CitedText} from './Citations';
import {nodeName,nodeSummary} from './graphPresentation';

function KnowledgeCard({data, selected}: NodeProps) {
  const item = data.item as GraphNode;
  const source = item.type === 'source';
  const collapsed=!!item.collapsed;
  const name=data.label as string;
  return <div className={`knowledge-card ${item.type} ${selected ? 'is-selected' : ''} ${collapsed?'is-collapsed':''}`}>
    <Handle type="target" id="forward-in" position={Position.Left} style={{top:'65%'}}/><Handle type="source" id="dependency-out" position={Position.Left} style={{top:'35%'}}/>
    <div className="node-top"><span className={`node-kind ${item.type}`}>{source ? <BookOpen size={13}/> : item.type === 'derivation' ? <GitBranch size={13}/> : <span className="type-dot"/>}{humanize(item.type)}</span><span className="node-ref">{item.id.slice(0, 4)}</span>{!source&&<button className="icon-button nodrag nopan node-collapse" disabled={!!data.busy} title={collapsed?'Show summary':'Show name only'} aria-label={`${collapsed?'Expand':'Collapse'} ${name}`} onClick={e=>{e.stopPropagation();(data.toggle as (n:GraphNode)=>void)(item);}}>{collapsed?<ChevronDown size={15}/>:<ChevronUp size={15}/>}</button>}</div>
    <div className="node-name" title={name}><CitedText text={name}/></div>
    {!collapsed&&<div className="node-statement"><CitedText text={nodeSummary(item)}/></div>}
    <div className="node-bottom">{source ? <><BookOpen size={12}/> Source document</> : item.candidate ? <><CircleDashed size={12}/> Awaiting review</> : <><Check size={12}/> Human reviewed</>}<Link2 size={12}/></div>
    <Handle type="source" id="forward-out" position={Position.Right} style={{top:'65%'}}/><Handle type="target" id="dependency-in" position={Position.Right} style={{top:'35%'}}/>
  </div>;
}
const nodeTypes = {knowledge: KnowledgeCard};

export default function KnowledgeGraph({graph, selected, onSelect, onConnect,onSelectEdge,onToggle,busy}: {onToggle:(node:GraphNode)=>void;busy:boolean;onSelectEdge:(edge:GraphEdge)=>void;graph: Graph; selected: string | null; onSelect: (node: GraphNode) => void; onConnect: (connection: Connection) => void}) {
  const baseNodes = useMemo(() => {
    const scientific=graph.edges.filter(e=>e.type!=='reported_in');
    const prerequisites=new Map<string,Set<string>>();
    for(const edge of scientific){
      const [result,input]=edge.type==='supports'?[edge.target,edge.source]:[edge.source,edge.target];
      if(!['requires','derived_from','proved_by','tested_by','measured_by','uses_method','supports'].includes(edge.type))continue;
      if(!prerequisites.has(result))prerequisites.set(result,new Set());
      prerequisites.get(result)!.add(input);
    }
    const levels=new Map<string,number>();
    const level=(id:string,path=new Set<string>()):number=>{
      if(levels.has(id))return levels.get(id)!;
      if(path.has(id))return 0;
      const next=new Set([...path,id]);
      const value=Math.min(8,Math.max(0,...Array.from(prerequisites.get(id)??[]).map(parent=>1+level(parent,next))));
      levels.set(id,value);return value;
    };
    const rows=new Map<number,number>();let index=0;
    return graph.nodes.map(n=>{
      const column=n.type==='source'?-1:scientific.length?level(n.id):index%2;
      if(n.type!=='source')index++;
      const y=rows.get(column)??0;rows.set(column,y+(n.collapsed?170:310));
      return {id:n.id,type:'knowledge',data:{item:n,label:nodeName(n,graph),toggle:onToggle,busy},selected:n.id===selected,position:{x:column*350,y}};
    });
  }, [graph.nodes,graph.edges,onToggle,busy]);
  const baseEdges = useMemo(() => graph.edges.map(e => ({...e,sourceHandle:['requires','derived_from','proved_by','tested_by','measured_by','uses_method'].includes(e.type)?'dependency-out':'forward-out',targetHandle:['requires','derived_from','proved_by','tested_by','measured_by','uses_method'].includes(e.type)?'dependency-in':'forward-in', label: humanize(e.type), type: 'smoothstep',
    style: {stroke: e.type === 'contradicts' ? '#c16956' : '#9aafa8', strokeWidth: e.type==='reported_in'?1:1.8, opacity:e.type==='reported_in'?.4:1, strokeDasharray: e.candidate ? '4 4' : undefined},
    labelStyle: {fontSize: '0.875rem', fill: '#6f817c'}, labelBgStyle: {fill: '#f8f9f6', fillOpacity: 0.95},
    markerEnd: {type: MarkerType.ArrowClosed, color: '#9aafa8', width: 13, height: 13}})), [graph.edges]);
  const [nodes, setNodes, onNodesChange] = useNodesState(baseNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(baseEdges);
  useEffect(() => setNodes(previous=>{const positions=new Map(previous.map(n=>[n.id,n.position]));return baseNodes.map(n=>({...n,position:positions.get(n.id)??n.position}));}), [baseNodes, setNodes]);
  useEffect(() => setEdges(baseEdges), [baseEdges, setEdges]);
  useEffect(() => setNodes(ns => ns.map(n => ({...n, selected: n.id === selected}))), [selected, setNodes]);
  return <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
    onNodeClick={(_, n) => onSelect(n.data.item as GraphNode)} onEdgeClick={(_,e)=>{const edge=graph.edges.find(edge=>edge.id===e.id);if(edge)onSelectEdge(edge);}} onConnect={onConnect}
    deleteKeyCode={null} fitView fitViewOptions={{padding: 0.18, maxZoom: 1}}
    minZoom={0.25} maxZoom={1.6} proOptions={{hideAttribution: true}}>
    <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#d4dcd5"/>
    <Controls showInteractive={false}/><MiniMap pannable zoomable nodeColor={n => n.id === selected ? '#467566' : '#cfdbd5'} maskColor="rgba(247,249,246,.7)"/>
  </ReactFlow>;
}
