import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import ts from 'typescript';
const compiled=ts.transpileModule(await readFile(new URL('../frontend/src/graphNavigation.ts',import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {dependency,flowLabel,traceIds,connectionGroups,overviewIds,sourceOrder,outlineGroups,graphForRun,updateTrail,matchesNodeQuery}=await import('data:text/javascript;base64,'+Buffer.from(compiled).toString('base64'));
const node=(id,type='claim',anchors=[])=>({id,type,anchors});
const edge=(source,target,type,extra={})=>({id:source+'-'+target+'-'+type,source,target,type,...extra});
const g={nodes:[node('a','assumption'),node('l','lemma'),node('p','proof'),node('t','theorem'),node('c','corollary'),node('e','experiment'),node('q','claim'),node('s','source')],edges:[edge('l','a','requires'),edge('p','l','requires'),edge('t','p','proved_by'),edge('c','t','derived_from'),edge('e','t','supports',{candidate:true}),edge('t','q','contradicts'),edge('q','a','equivalent_to'),edge('t','s','reported_in',{structural:true})]};
const sorted=ids=>[...ids].sort();
test('paper view shows one extraction alongside reviewed knowledge and saved drafts',()=>{
 const old={candidate:true,run_id:'old'};
 const latest={candidate:true,run_id:'latest'};
 const graph={
  nodes:[node('reviewed','theorem'),node('manual','claim'),{...node('old-proof','proof'),...old},{...node('new-proof','proof'),...latest},{...node('saved'),...old,retained:true}],
  edges:[edge('reviewed','old-proof','proved_by',old),edge('reviewed','new-proof','proved_by',latest),
         edge('reviewed','manual','requires',old),edge('reviewed','manual','supports',{...old,human_authored:true})],
 };
 const current=graphForRun(graph,'latest');
 assert.deepEqual(current.nodes.map(n=>n.id),['reviewed','manual','new-proof','saved']);
 assert.deepEqual(current.edges.map(e=>e.id),['reviewed-new-proof-proved_by','reviewed-manual-supports']);
 assert.deepEqual(graphForRun(graph,'old').edges.map(e=>e.id),['reviewed-old-proof-proved_by','reviewed-manual-requires','reviewed-manual-supports']);
 assert.deepEqual(graphForRun(graph,null),graph);
 assert.deepEqual(graphForRun(graph,undefined).nodes.map(n=>n.id),['reviewed','manual','saved']);
});
test('stored scientific relations project to consistent input-to-result flow without mutation',()=>{
 for(const type of ['requires','derived_from','proved_by','tested_by','measured_by','uses_method']){const e=edge('result','input',type);assert.deepEqual(dependency(e),{input:'input',result:'result'});assert.equal(e.source,'result');}
 assert.deepEqual(dependency(edge('evidence','claim','supports')),{input:'evidence',result:'claim'});
 assert.equal(flowLabel(edge('t','p','proved_by')),'proves');
 assert.equal(dependency(edge('a','b','requires',{structural:true})),null);
});
test('prerequisites and consequences traverse multiple hops with correct supports direction',()=>{
 assert.deepEqual(sorted(traceIds(g,'t','prerequisites')),['a','e','l','p','t']);
 assert.deepEqual(sorted(traceIds(g,'l','consequences')),['c','l','p','t']);
 assert.deepEqual(sorted(traceIds(g,'t','consequences')),['c','t']);
});
test('relatedness, contradiction, and document membership are not prerequisites',()=>{
 assert.deepEqual(sorted(traceIds(g,'q','prerequisites')),['q']);
 assert.deepEqual(sorted(traceIds(g,'s','consequences')),[]);
 const grouped=connectionGroups(g,'t');
 assert.equal(grouped.prerequisites.length,2);assert.equal(grouped.consequences.length,1);assert.deepEqual(grouped.related.map(e=>e.type),['contradicts']);
});
test('cycles and dangling or missing nodes terminate without inventing nodes',()=>{
 const graph={nodes:[node('a'),node('b')],edges:[edge('a','b','requires'),edge('b','a','requires'),edge('a','missing','requires')]};
 assert.deepEqual(sorted(traceIds(graph,'a','prerequisites')),['a','b']);assert.deepEqual([...traceIds(graph,'missing','prerequisites')],[]);
});
test('traces are not truncated by the overview or former seven-node limit',()=>{
 const graph={nodes:Array.from({length:160},(_,i)=>node(String(i))),edges:Array.from({length:159},(_,i)=>edge(String(i+1),String(i),'requires'))};
 assert.equal(traceIds(graph,'159','prerequisites').size,160);
});
test('overview includes recorded results and their direct arguments with a visible cap',()=>{
 const ids=overviewIds(g);assert.ok(ids.has('t')&&ids.has('c')&&ids.has('p'));assert.ok(!ids.has('s'));assert.ok(ids.size<=12);assert.equal(overviewIds(g,2).size,2);
});
test('outline covers every scientific type once and orders anchors by source location',()=>{
 const types=outlineGroups.flatMap(g=>g.types);assert.equal(new Set(types).size,16);assert.equal(types.length,16);assert.equal(types.includes('source'),false);
 const nodes=[node('manual'),node('late','claim',[{passage_id:'p2'}]),node('early','lemma',[{passage_id:'p1'}])];
 assert.deepEqual(sourceOrder(nodes,[{id:'p1'},{id:'p2'}]).map(n=>n.id),['early','late','manual']);assert.equal(nodes[0].id,'manual');
});
test('breadcrumb trail keeps overview root, truncates on revisit, and caps history',()=>{
 let trail=[{id:null,label:'Paper overview'}];
 trail=updateTrail(trail,{id:'n1',label:'Theorem 1'},3);
 trail=updateTrail(trail,{id:'n2',label:'Proof of Theorem 1'},3);
 trail=updateTrail(trail,{id:'n3',label:'Lemma 1'},3);
 assert.deepEqual(trail.map(i=>i.id),[null,'n1','n2','n3']);
 trail=updateTrail(trail,{id:'n4',label:'Assumption 1'},3);
 assert.deepEqual(trail.map(i=>i.id),[null,'n2','n3','n4']);
 trail=updateTrail(trail,{id:'n2',label:'Proof of Theorem 1'},3);
 assert.deepEqual(trail.map(i=>i.id),[null,'n2']);
});
test('node query matcher checks name, statement, type, concepts, and page',()=>{
 const item={statement:'Every stationary walk mixes rapidly.',type:'experimental_claim',concepts:['quantum walk']};
 assert.equal(matchesNodeQuery(item,'Theorem 3.9',22,'thm'),false);
 assert.equal(matchesNodeQuery(item,'Theorem 3.9',22,'theorem 22'),true);
 assert.equal(matchesNodeQuery(item,'Theorem 3.9',22,'experimental claim'),true);
 assert.equal(matchesNodeQuery(item,'Theorem 3.9',22,'p.22'),true);
 assert.equal(matchesNodeQuery(item,'Theorem 3.9',22,'quantum'),true);
});
test('overview prioritizes formal theorem links round-robin so every headline theorem connects to its formal statement',()=>{
 const main=Array.from({length:9},(_,i)=>node(`thm-${i+1}`,'theorem'));
 const filler=Array.from({length:140},(_,i)=>node(`lem-${i}`,'lemma'));
 const formal=Array.from({length:9},(_,i)=>node(`thm-f-${i+1}`,'theorem'));
 const edges=[
  ...main.flatMap((m,i)=>[
   edge(m.id,filler[i].id,'requires',{rationale:'Earlier helper lemma'}),
   edge(m.id,filler[20+i].id,'requires',{origin:'scattered_support',rationale:'Suggested by offline scattered-support retrieval'}),
   edge(m.id,formal[i].id,'derived_from',{rationale:'Result header explicitly points to its formal or proved statement'}),
  ]),
 ];
 const ids=overviewIds({nodes:[...main,...filler,...formal],edges},24);
 for(let i=1;i<=9;i++){
  assert.ok(ids.has(`thm-${i}`),`missing main theorem ${i}`);
  assert.ok(ids.has(`thm-f-${i}`),`missing formal version ${i}`);
 }
});
