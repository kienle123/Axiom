import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import ts from 'typescript';
const encode=text=>'data:text/javascript;base64,'+Buffer.from(text).toString('base64');
const compile=async name=>ts.transpileModule(await readFile(new URL('../frontend/src/'+name,import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const math=encode(await compile('mathSegments.ts')),types=encode(await compile('types.ts'));
const source=(await compile('graphPresentation.ts')).replaceAll("'./mathSegments'",JSON.stringify(math)).replaceAll("'./types'",JSON.stringify(types));
const {nodeName,nodeSummary,compactNodeName}=await import(encode(source));
const {compactEdgePath,compactPositions,COMPACT_COLUMN,COMPACT_ROW}=await import(encode(await compile('compactGraph.ts')));

test('collapsed names preserve explicit local result labels and editable aliases',()=>{
 assert.equal(nodeName({type:'theorem',statement:'Theorem 3.9. A longer result follows.'}),'Theorem 3.9');
 assert.equal(nodeName({type:'proof',statement:'Proof of Lemma 2.1. By the preceding bound…'}),'Proof of Lemma 2.1');
 assert.equal(nodeName({type:'claim',name:'  A custom bound  ',statement:'Original statement.'}),'A custom bound');
});
test('unnamed claims have bounded source-based labels rather than paraphrases',()=>{
 const statement='The sequence remains bounded. A second sentence supplies context.';
 assert.equal(nodeName({type:'claim',statement}),'The sequence remains bounded.');
 const label=nodeName({type:'claim',statement:'A detailed source statement '.repeat(20)});
 assert.ok(label.length<=72&&label.endsWith('…'));
 assert.equal(nodeName({type:'claim',statement:'The value $x=1$ remains bounded.'}),'The value … remains bounded.');
});
test('expanded summaries use user text or a formula-safe source excerpt',()=>{
 assert.equal(nodeSummary({summary:'An edited summary $x=1$.',statement:'Original.'}),'An edited summary $x=1$.');
 const statement='A bounded result $x=1$. '+('Source context continues. '.repeat(40));
 const summary=nodeSummary({statement});assert.ok(summary.includes('$x=1$'));assert.ok(summary.endsWith('…'));
 assert.ok(summary.length<=241);
});
test('generic proofs use their unique explicit graph goal and abstain on multiple goals',()=>{
 const proof={id:'p',type:'proof',statement:'Proof. The upper bound follows.'};
 const goal={id:'t',type:'theorem',statement:'Theorem 2. The sequence remains bounded.'};
 const graph={nodes:[proof,goal],edges:[{source:'t',target:'p',type:'proved_by'}]};
 assert.equal(nodeName(proof,graph),'Proof of Theorem 2');
 assert.equal(nodeName({...proof,name:'My named argument'},graph),'My named argument');
 graph.nodes.push({id:'l',type:'lemma',statement:'Lemma 1. A related bound.'});graph.edges.push({source:'l',target:'p',type:'proved_by'});
 assert.equal(nodeName(proof,graph),'Proof (2 results)');
});
test('math-only statements get a usable type label instead of an ellipsis',()=>{
 assert.equal(nodeName({id:'abc01234',type:'mathematical_relation',statement:'$$x^2+y^2=1$$'}),'Mathematical relation abc0');
 assert.equal(nodeName({type:'claim',statement:'$x=1$.'}),'Claim');
});

test('markers retain short result names and shorten longer labels on a word boundary',()=>{
 assert.equal(compactNodeName('Proof of Theorem 3.4','proof'),'Proof of Theorem 3.4');
 assert.equal(compactNodeName('A uniform space bound for the streaming algorithm','claim'),'A uniform space bound for the…');
 assert.equal(compactNodeName('$x=1$','claim'),'Claim');
});

test('automatic names preserve result numbers, prefer author titles and skip prose framing',()=>{
 const namedTheorem=nodeName({type:'theorem',statement:'Theorem 1.1 (Quantum advantage for OPI). A longer result follows.'});
 assert.equal(namedTheorem,'Theorem 1.1 · Quantum advantage for OPI');
 assert.equal(compactNodeName(namedTheorem,'theorem',true),'1.1 · Quantum advantage for OPI');
 assert.equal(nodeName({type:'claim',statement:'Claim 5.4. The probability of failure is small.'}),'Claim 5.4');
 assert.equal(nodeName({type:'concept',statement:'Definition 2.1 (List recovery). A family of codes has the property.'}),'List recovery');
 assert.equal(nodeName({type:'claim',statement:'We prove the streaming lower bound using multi-party communication complexity.'}),'Streaming lower bound');
 assert.equal(nodeName({type:'claim',statement:'This motivates our first question: Does DQI yield quantum space advantage, and can we prove it?' }),'Quantum space advantage?');
 assert.equal(nodeName({type:'claim',statement:'We observe that the projection does not preserve all states.'}),'The projection does not preserve all states.');
 assert.equal(nodeName({type:'claim',name:'Saved heading',statement:'Claim 4.1. The condition holds.'}),'Saved heading');
});

test('joint derivation names use the results named by recorded graph links',()=>{
 const step={id:'step',type:'derivation',statement:'We combine the lower and upper bounds to obtain the claimed results.'};
 const theorem1={id:'t1',type:'theorem',statement:'Theorem 1.1. An upper bound.'};
 const theorem2={id:'t2',type:'theorem',statement:'Theorem 1.2. A matching lower bound.'};
 const graph={nodes:[step,theorem1,theorem2],edges:[{source:'t1',target:'step',type:'derived_from'},{source:'t2',target:'step',type:'derived_from'}]};
 assert.equal(nodeName(step,graph),'Derives Theorems 1.1, 1.2');
 assert.equal(nodeName({...step,name:'Custom synthesis'},graph),'Custom synthesis');
});

test('compact layout reserves label rows and packs disconnected nodes below connected columns',()=>{
 const nodes=['proof','theorem','other-proof','other-theorem','isolated-one','isolated-two'].map(id=>({id,type:'claim'}));
 const edges=[{source:'theorem',target:'proof',type:'proved_by'},{source:'other-theorem',target:'other-proof',type:'proved_by'}];
 const positions=compactPositions(nodes,edges,id=>id.endsWith('theorem')?1:0);
 assert.equal(positions.get('theorem').x-positions.get('proof').x,COMPACT_COLUMN);
 assert.equal(positions.get('theorem').y,positions.get('proof').y);
 assert.equal(positions.get('other-proof').y-positions.get('proof').y,COMPACT_ROW);
 assert.equal(positions.get('isolated-one').y,2*COMPACT_ROW);
 assert.equal(positions.get('isolated-two').x,COMPACT_COLUMN);
});

test('compact routes dock outside the circle and cross intervening columns in a row gap',()=>{
 const source={x:14,y:14},target={x:14+2*COMPACT_COLUMN,y:14+COMPACT_ROW};
 const forward=compactEdgePath(source,target,0);
 assert.match(forward.path,/^M 29,14 .* H 351$/);
 assert.ok(forward.labelY>source.y+54&&forward.labelY<source.y+COMPACT_ROW-14);
 assert.match(compactEdgePath(target,source,0).path,/^M 351,102 .* H 29$/);
 assert.match(compactEdgePath(source,{x:14,y:102},0).path,/^M 29,14 H 96 V 102 H 29$/);
});
