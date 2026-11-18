import {useEffect, useMemo,useRef,useState} from 'react';
import {Background, BackgroundVariant, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, useEdgesState, useNodesState, type Connection, type Node,type NodeProps,type ReactFlowInstance,type Viewport} from '@xyflow/react';
import {BookOpen, Check, ChevronDown, ChevronUp, CircleDashed, GitBranch, Link2} from 'lucide-react';
import type {Graph, GraphEdge, GraphNode} from './types';
import {humanize} from './types';
import {CitedText} from './Citations';
import {nodeName,nodeSummary} from './graphPresentation';
import {dependency,flowLabel} from './graphNavigation';

export type GraphViewMemory={positions?:Record<string,{x:number;y:number}>;viewport?:Viewport};

function KnowledgeCard({data, selected}: NodeProps) {
  const item = data.item as GraphNode;
  const source = item.type === 'source';
  const collapsed=!!item.collapsed;
  const name=data.label as string;
  return <div className={`knowledge-card ${item.type} ${selected ? 'is-selected' : ''} ${collapsed?'is-collapsed':''}`}>
    <Handle type="target" id="forward-in" position={Position.Left}/>
    <div className="node-top"><span className={`node-kind ${item.type}`}>{source ? <BookOpen size={13}/> : item.type === 'derivation' ? <GitBranch size={13}/> : <span className="type-dot"/>}{humanize(item.type)}</span><span className="node-ref">{item.id.slice(0, 4)}</span>{!source&&<button className="icon-button nodrag nopan node-collapse" disabled={!!data.busy} title={collapsed?'Show summary':'Show name only'} aria-label={`${collapsed?'Expand':'Collapse'} ${name}`} onClick={e=>{e.stopPropagation();(data.toggle as (n:GraphNode)=>void)(item);}}>{collapsed?<ChevronDown size={15}/>:<ChevronUp size={15}/>}</button>}</div>
    <div className="node-name" title={name}><CitedText text={name}/></div>
    {!collapsed&&<div className="node-statement"><CitedText text={nodeSummary(item)}/></div>}
    <div className="node-bottom">{source ? <><BookOpen size={12}/> Source document</> : item.candidate ? <><CircleDashed size={12}/> Awaiting review</> : <><Check size={12}/> Human reviewed</>}<Link2 size={12}/></div>
    <Handle type="source" id="forward-out" position={Position.Right}/>
  </div>;
}
const nodeTypes = {knowledge: KnowledgeCard};

export default function KnowledgeGraph({graph,contextGraph,selected,onSelect,onConnect,onSelectEdge,onToggle,busy,memory}: {memory:GraphViewMemory;contextGraph:Graph;onToggle:(node:GraphNode)=>void;busy:boolean;onSelectEdge:(edge:GraphEdge)=>void;graph: Graph; selected: string | null; onSelect: (node: GraphNode) => void; onConnect: (connection: Connection) => void}) {
  const [instance,setInstance]=useState<Pick<ReactFlowInstance,'fitView'>|null>(null);
  const lastSelected=useRef(selected);
  const container=useRef<HTMLDivElement>(null);
  const currentSelection=useRef(selected);currentSelection.current=selected;
  const baseNodes = useMemo(() => {
    const scientific=graph.edges.filter(e=>e.type!=='reported_in');
    const prerequisites=new Map<string,Set<string>>();
    for(const edge of scientific){
      const relation=dependency(edge);if(!relation)continue;
      const {result,input}=relation;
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
      return {id:n.id,type:'knowledge',data:{item:n,label:nodeName(n,contextGraph),toggle:onToggle,busy},selected:n.id===selected,position:memory.positions?.[n.id]??{x:column*350,y}};
    });
  }, [graph.nodes,graph.edges,contextGraph,onToggle,busy,memory]);
  const baseEdges = useMemo(() => graph.edges.map(e => {const relation=dependency(e);return {...e,source:relation?.input??e.source,target:relation?.result??e.target,sourceHandle:'forward-out',targetHandle:'forward-in', label: flowLabel(e), type: 'smoothstep',
    style: {stroke: e.type === 'contradicts' ? '#c16956' : '#9aafa8', strokeWidth: e.type==='reported_in'?1:1.8, opacity:e.type==='reported_in'?.4:1, strokeDasharray: e.candidate ? '4 4' : undefined},
    labelStyle: {fontSize: '0.875rem', fill: '#6f817c'}, labelBgStyle: {fill: '#f8f9f6', fillOpacity: 0.95},
    markerEnd: {type: MarkerType.ArrowClosed, color: '#9aafa8', width: 13, height: 13}};}), [graph.edges]);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(baseNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(baseEdges);
  useEffect(() => setNodes(baseNodes), [baseNodes, setNodes]);
  useEffect(() => setEdges(baseEdges), [baseEdges, setEdges]);
  useEffect(() => setNodes(ns => ns.map(n => ({...n, selected: n.id === selected}))), [selected, setNodes]);
  useEffect(()=>{if(lastSelected.current===selected)return;lastSelected.current=selected;if(selected&&instance)void instance.fitView({nodes:[{id:selected}],minZoom:.8,maxZoom:1,duration:200});},[selected,instance]);
  useEffect(()=>{const element=container.current;if(!element||!instance)return;let width=element.clientWidth,height=element.clientHeight;const observer=new ResizeObserver(()=>{if(width===element.clientWidth&&height===element.clientHeight)return;width=element.clientWidth;height=element.clientHeight;const id=currentSelection.current;void instance.fitView({...(id?{nodes:[{id}]}:{}),minZoom:id?.8:.6,maxZoom:1});});observer.observe(element);return()=>observer.disconnect();},[instance]);
  return <div className="paper-graph-canvas" ref={container}><ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
    onNodeClick={(_, n) => onSelect(n.data.item as GraphNode)} onEdgeClick={(_,e)=>{const edge=graph.edges.find(edge=>edge.id===e.id);if(edge)onSelectEdge(edge);}} onConnect={onConnect}
    onInit={flow=>{setInstance(flow);if(memory.viewport)void flow.setViewport(memory.viewport);else if(selected)requestAnimationFrame(()=>void flow.fitView({nodes:[{id:selected}],minZoom:.8,maxZoom:1}));}}
    onMoveEnd={(_,viewport)=>{memory.viewport=viewport;}} onNodeDragStop={(_,node)=>{memory.positions={...memory.positions,[node.id]:node.position};}}
    deleteKeyCode={null} defaultViewport={memory.viewport} fitView={!memory.viewport} fitViewOptions={{padding: 0.18, minZoom:.6,maxZoom: 1}}
    minZoom={0.25} maxZoom={1.6} proOptions={{hideAttribution: true}}>
    <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#d4dcd5"/>
    <Controls showInteractive={false}/><MiniMap pannable zoomable nodeColor={n => n.id === selected ? '#467566' : '#cfdbd5'} maskColor="rgba(247,249,246,.7)"/>
  </ReactFlow></div>;
}
