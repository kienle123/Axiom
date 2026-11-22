import {useEffect, useMemo,useRef,useState,type MouseEvent} from 'react';
import {Background, BackgroundVariant, BaseEdge, Controls, Handle, MarkerType, MiniMap, Position, ReactFlow, useEdgesState, useInternalNode, useNodesState, type Connection, type EdgeProps, type Node,type NodeProps,type ReactFlowInstance,type Viewport} from '@xyflow/react';
import {BookOpen, Check, ChevronDown, ChevronUp, CircleDashed, GitBranch, Link2} from 'lucide-react';
import type {Graph, GraphEdge, GraphNode} from './types';
import {humanize} from './types';
import {CitedText} from './Citations';
import {compactNodeName,nodeName,nodeSummary} from './graphPresentation';
import {dependency,flowLabel} from './graphNavigation';
import {COMPACT_ROW,MARKER_DIAMETER,compactEdgePath,compactPositions} from './compactGraph';

type CanvasMemory={positions?:Record<string,{x:number;y:number}>;viewport?:Viewport};
type Presentation='compact'|'expanded'|'mixed';
export type GraphViewMemory=Partial<Record<Presentation,CanvasMemory>>;

function ConnectionHandles() {
  return <><Handle type="target" id="forward-in" position={Position.Left}/>
    <Handle type="source" id="forward-out" position={Position.Right}/></>;
}

function KnowledgeCard({data, selected}: NodeProps) {
  const item = data.item as GraphNode;
  const source = item.type === 'source';
  const name=data.label as string;
  const toggle=(event:MouseEvent)=>{event.stopPropagation();(data.toggle as (n:GraphNode)=>void)(item);};
  if(data.compact){
    return <div className={`knowledge-marker ${item.type} ${item.candidate?'is-candidate':''} ${selected?'is-selected':''}`}
      style={{width:MARKER_DIAMETER,height:MARKER_DIAMETER}} title={name}>
      {source&&<BookOpen size={13}/>}
      <ConnectionHandles/>
      <span className="marker-label">{compactNodeName(name,item.type,!item.name?.trim())}</span>
      {!source&&<button className="icon-button nodrag nopan marker-expand" disabled={!!data.busy} aria-label={`Expand ${name}`} onClick={toggle}><ChevronDown size={13}/></button>}
    </div>;
  }
  return <div className={`knowledge-card ${item.type} ${selected ? 'is-selected' : ''}`}>
    <div className="node-top"><span className={`node-kind ${item.type}`}>{source ? <BookOpen size={13}/> : item.type === 'derivation' ? <GitBranch size={13}/> : <span className="type-dot"/>}{humanize(item.type)}</span><span className="node-ref">{item.id.slice(0, 4)}</span>{!source&&<button className="icon-button nodrag nopan node-collapse" disabled={!!data.busy} title="Show name only" aria-label={`Collapse ${name}`} onClick={toggle}><ChevronUp size={15}/></button>}</div>
    <div className="node-name" title={name}><CitedText text={name}/></div>
    <div className="node-statement"><CitedText text={nodeSummary(item)}/></div>
    <div className="node-bottom">{source ? <><BookOpen size={12}/> Source document</> : item.candidate ? <><CircleDashed size={12}/> Awaiting review</> : <><Check size={12}/> Human reviewed</>}<Link2 size={12}/></div>
    <ConnectionHandles/>
  </div>;
}
const nodeTypes = {knowledge: KnowledgeCard};
function CompactEdge({id,source,target,data,markerEnd,style,label,labelStyle,labelBgStyle}:EdgeProps){
  const from=useInternalNode(source)?.internals.positionAbsolute;
  const to=useInternalNode(target)?.internals.positionAbsolute;
  if(!from||!to)return null;
  const center=(point:{x:number;y:number})=>({x:point.x+MARKER_DIAMETER/2,y:point.y+MARKER_DIAMETER/2});
  return <BaseEdge id={id} {...compactEdgePath(center(from),center(to),Number(data?.lane??0))}
    markerEnd={markerEnd} style={style} label={label} labelStyle={labelStyle} labelBgStyle={labelBgStyle}/>;
}
const edgeTypes={compact:CompactEdge};

type GraphProps={contextGraph:Graph;onToggle:(node:GraphNode)=>void;busy:boolean;onSelectEdge:(edge:GraphEdge)=>void;graph: Graph; selected: string | null; onSelect: (node: GraphNode) => void; onConnect: (connection: Connection) => void};

export default function KnowledgeGraph({memory,...props}:GraphProps&{memory:GraphViewMemory}){
  const scientific=props.graph.nodes.filter(node=>node.type!=='source');
  const presentation=scientific.some(node=>node.collapsed)
    ? scientific.every(node=>node.collapsed)?'compact':'mixed'
    : 'expanded';
  return <GraphCanvas key={presentation} {...props} presentation={presentation} memory={memory[presentation]??={}}/>;
}

function GraphCanvas({graph,contextGraph,selected,onSelect,onConnect,onSelectEdge,onToggle,busy,memory,presentation}:GraphProps&{memory:CanvasMemory;presentation:Presentation}) {
  const [instance,setInstance]=useState<Pick<ReactFlowInstance,'fitView'|'setViewport'>|null>(null);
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
    const positions=presentation==='compact'?compactPositions(graph.nodes,scientific,level):null;
    const rows=new Map<number,number>();let index=0;
    return graph.nodes.map(n=>{
      const column=n.type==='source'?-1:scientific.length?level(n.id):index%2;
      if(n.type!=='source')index++;
      const compact=presentation==='compact'||(n.type!=='source'&&!!n.collapsed);
      const y=rows.get(column)??0;rows.set(column,y+(compact?COMPACT_ROW:310));
      const label=nodeName(n,contextGraph);
      return {id:n.id,type:'knowledge',ariaLabel:label,data:{item:n,label,toggle:onToggle,busy,compact},
        selected:n.id===selected,position:memory.positions?.[n.id]??positions?.get(n.id)??{x:column*350,y}};
    });
  }, [graph.nodes,graph.edges,contextGraph,onToggle,busy,memory,presentation]);
  const baseEdges = useMemo(() => graph.edges.map((e,index) => {
    const relation=dependency(e);
    const compact=presentation==='compact';
    const color=compact?(e.type==='contradicts'?'#98604d':'#547469'):'#9aafa8';
    const incident=selected===e.source||selected===e.target;
    return {...e,source:relation?.input??e.source,target:relation?.result??e.target,sourceHandle:'forward-out',targetHandle:'forward-in',
      label:flowLabel(e),ariaLabel:flowLabel(e),type:compact?'compact':'smoothstep',className:compact?'compact-graph-edge':undefined,
      data:{lane:index%5-2},interactionWidth:compact?12:20,
      style:{stroke:e.type==='contradicts'?(compact?color:'#c16956'):color,strokeWidth:e.type==='reported_in'?1:compact&&incident?2.6:1.8,
        opacity:e.type==='reported_in' ? .4 : compact&&selected&&!incident ? .55 : 1,strokeDasharray:e.candidate?'4 4':undefined},
      labelStyle:{fontSize:'0.875rem',fill:compact?'#536d63':'#6f817c'},labelBgStyle:{fill:'#f8f9f6',fillOpacity:.95},
      markerEnd:{type:MarkerType.ArrowClosed,color,width:compact?10:13,height:compact?10:13}};
  }), [graph.edges,presentation,selected]);
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>(baseNodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(baseEdges);
  useEffect(() => setNodes(baseNodes), [baseNodes, setNodes]);
  useEffect(() => setEdges(baseEdges), [baseEdges, setEdges]);
  useEffect(() => setNodes(ns => ns.map(n => ({...n, selected: n.id === selected}))), [selected, setNodes]);
  useEffect(()=>{if(lastSelected.current===selected)return;lastSelected.current=selected;if(selected&&instance)void instance.fitView({nodes:[{id:selected}],minZoom:.8,maxZoom:1,duration:200});},[selected,instance]);
  function frameCompact(flow:Pick<ReactFlowInstance,'setViewport'>){
    if(!container.current||!baseNodes.length)return;
    const boxes=baseNodes.map(node=>node.position);
    const left=Math.min(...boxes.map(p=>p.x))-55;
    const right=Math.max(...boxes.map(p=>p.x))+83;
    const top=Math.min(...boxes.map(p=>p.y));
    const bottom=Math.max(...boxes.map(p=>p.y))+72;
    const width=container.current.clientWidth,height=container.current.clientHeight;
    const zoom=Math.max(.86,Math.min(1,(width-48)/(right-left),(height-110)/(bottom-top)));
    void flow.setViewport({
      x:Math.max(24,(width-(right-left)*zoom)/2)-left*zoom,
      y:Math.max(49,(height-(bottom-top)*zoom)/2)-top*zoom,
      zoom,
    });
  }
  const frameRef=useRef(frameCompact);frameRef.current=frameCompact;
  useEffect(()=>{
    const element=container.current;
    if(!element||!instance)return;
    let width=element.clientWidth,height=element.clientHeight;
    const observer=new ResizeObserver(()=>{
      if(width===element.clientWidth&&height===element.clientHeight)return;
      width=element.clientWidth;height=element.clientHeight;
      const id=currentSelection.current;
      if(presentation==='compact'&&!id)frameRef.current(instance);
      else void instance.fitView({...(id?{nodes:[{id}]}:{}),minZoom:id?.8:.6,maxZoom:1});
    });
    observer.observe(element);return()=>observer.disconnect();
  },[instance,presentation]);
  return <div className="paper-graph-canvas" ref={container}><ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange}
    onNodeClick={(_, n) => onSelect(n.data.item as GraphNode)} onEdgeClick={(_,e)=>{const edge=graph.edges.find(edge=>edge.id===e.id);if(edge)onSelectEdge(edge);}} onConnect={onConnect}
    onInit={flow=>{setInstance(flow);if(memory.viewport)void flow.setViewport(memory.viewport);else if(selected)requestAnimationFrame(()=>void flow.fitView({nodes:[{id:selected}],minZoom:.8,maxZoom:1}));else if(presentation==='compact')frameCompact(flow);}}
    onMoveEnd={(_,viewport)=>{memory.viewport=viewport;}} onNodeDragStop={(_,node)=>{memory.positions={...memory.positions,[node.id]:node.position};}}
    deleteKeyCode={null} defaultViewport={memory.viewport} fitView={!memory.viewport&&presentation!=='compact'} fitViewOptions={{padding: 0.18, minZoom:presentation==='compact'?.25:.6,maxZoom: 1}}
    minZoom={0.25} maxZoom={1.6} proOptions={{hideAttribution: true}}>
    <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="#d4dcd5"/>
    <Controls showInteractive={false}/><MiniMap pannable zoomable nodeBorderRadius={presentation==='compact'?MARKER_DIAMETER/2:5} nodeColor={n => n.id === selected ? '#467566' : '#cfdbd5'} maskColor="rgba(247,249,246,.7)"/>
  </ReactFlow></div>;
}
