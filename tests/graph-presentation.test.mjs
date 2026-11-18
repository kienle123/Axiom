import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import ts from 'typescript';
const encode=text=>'data:text/javascript;base64,'+Buffer.from(text).toString('base64');
const compile=async name=>ts.transpileModule(await readFile(new URL('../frontend/src/'+name,import.meta.url),'utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const math=encode(await compile('mathSegments.ts')),types=encode(await compile('types.ts'));
const source=(await compile('graphPresentation.ts')).replaceAll("'./mathSegments'",JSON.stringify(math)).replaceAll("'./types'",JSON.stringify(types));
const {nodeName,nodeSummary}=await import(encode(source));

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
