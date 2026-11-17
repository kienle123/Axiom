import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import ts from 'typescript';
import katex from 'katex';
const source=await readFile(new URL('../frontend/src/mathSegments.ts',import.meta.url),'utf8');
const compiled=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {mathSegments,formulaBody,mathLayoutSegments,mathExcerpt,needsSourceTypesetting}=await import('data:text/javascript;base64,'+Buffer.from(compiled).toString('base64'));
const render=latex=>katex.renderToString(latex,{displayMode:true,throwOnError:true,trust:false,maxExpand:1000,maxSize:20});

test('all explicit delimiters preserve source and correct display mode',()=>{
 const text=String.raw`Given $\bar n=M/\log M$, use \(J_Q\) and $$\frac{x}{y}$$ or \[\sqrt{M}\].`;
 const parts=mathSegments(text);assert.equal(parts.map(p=>p.source).join(''),text);
 const math=parts.filter(p=>p.kind==='math');assert.deepEqual(math.map(p=>p.display),[false,false,true,true]);
 for(const p of math)assert.match(render(p.latex),/katex-mathml/);
});

test('multiline environments stay intact including numeric matrix brackets',()=>{
 const text=String.raw`See [4]. \begin{align}A &= [1] + x \\ B &= \frac{1}{2}\end{align} See [5].`;
 const parts=mathSegments(text);assert.equal(parts.length,3);
 assert.equal(parts[1].kind,'math');assert.match(parts[1].source,/\[1\]/);assert.match(render(parts[1].latex),/katex-mathml/);
 assert.deepEqual(parts.filter(p=>p.kind==='text').flatMap(p=>p.source.match(/\[\d+\]/g)||[]),['[4]','[5]']);
});

test('nested same-name environments are not cut at their first ending',()=>{
 const text=String.raw`\begin{matrix}a & \begin{matrix}b & c\end{matrix}\end{matrix}`;
 const parts=mathSegments(text);assert.equal(parts.length,1);assert.equal(parts[0].source,text);assert.match(render(parts[0].latex),/katex-mathml/);
});

test('escaped dollars and escaped closing delimiters preserve their literal boundaries',()=>{
 const text=String.raw`Cost \$5. Use $x+\$1$ then \(a+\text{literal}\).`;
 const parts=mathSegments(text);assert.equal(parts.map(p=>p.source).join(''),text);assert.equal(parts.filter(p=>p.kind==='math').length,2);assert.equal(parts[0].source,String.raw`Cost \$5. Use `);
});

test('an unclosed delimiter remains available verbatim',()=>{
 for(const text of [String.raw`A $\frac{1}{2}`,String.raw`B \[x`,String.raw`C \begin{align}x`])assert.equal(mathSegments(text).map(p=>p.source).join(''),text);
});

test('flattened source math is not converted into invented notation',()=>{
 const text='Theorem 1. Given ¯n = M/ log(M), J SV Q = Ω(M 3/2/';
 assert.deepEqual(mathSegments(text),[{kind:'text',source:text}]);
});

test('standalone formula field tolerates matching outer delimiters',()=>{
 const body=String.raw`\frac{M^{3/2}}{\sqrt{\log M}}`;
 for(const wrapped of [body,`$${body}$`,`$$${body}$$`,String.raw`\(${body}\)`,String.raw`\[${body}\]`])assert.equal(formulaBody(wrapped),body);
});

test('unsupported notation fails without expanding trusted HTML commands',()=>{
 assert.throws(()=>render(String.raw`\notARealCommand{1}`));
 const html=render(String.raw`\href{javascript:alert(1)}{x}`);assert.doesNotMatch(html,/<a\s|<script|href="javascript:/);
});


test('display equations do not multiply surrounding blank lines',()=>{
 const source='Specifically,\n\n$$x=1$$\n\nand\n\n$$y=2$$\n\nThen another paragraph.\n\nStill prose.';
 const parts=mathLayoutSegments(source);
 assert.equal(parts[0].source,'Specifically,');assert.equal(parts[2].source,'and');
 assert.equal(parts[4].source,'Then another paragraph.\n\nStill prose.');
 assert.equal(mathSegments(source).map(p=>p.source).join(''),source);
});


test('card excerpts keep small equations whole and skip oversized equations',()=>{
 const text='A bound $x=1$ follows. '+('Detailed prose continues. '.repeat(80));
 const short=mathExcerpt(text,80);assert.ok(short.includes('$x=1$'));assert.ok(short.endsWith('…'));assert.ok(short.length<=81);
 const huge='$$'+String.raw`\begin{matrix}`+'a&'.repeat(500)+String.raw`b\end{matrix}`+'$$';
 assert.equal(mathExcerpt(huge,100),'Open the claim to view this equation.');
 assert.equal(mathExcerpt('Proof. '+huge,100),'Proof.…');
 assert.equal(mathExcerpt('$x=1$',100),'$x=1$');
});

test('PDF fallback identifies unformatted notation without rewriting it',()=>{
 for(const text of ['Theorem. Let θ ≥ 0 and r ∈ R.', 'The value satisfies x = 1.', '𝑉 is positive.']) {
  assert.equal(needsSourceTypesetting(text),true);
  assert.equal(mathSegments(text).map(p=>p.source).join(''),text);
 }
 assert.equal(needsSourceTypesetting('A purely verbal claim about a bounded sequence.'),false);
 assert.equal(needsSourceTypesetting(String.raw`The bound $x\geq 1$ follows from \(r=0\).`),false);
 assert.equal(needsSourceTypesetting(String.raw`The bound $x=1$ holds for θ ≥ 0.`),true);
});

const geometrySource=await readFile(new URL('../frontend/src/sourceGeometry.ts',import.meta.url),'utf8');
const geometryCompiled=ts.transpileModule(geometrySource,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText;
const {sourceCrop}=await import('data:text/javascript;base64,'+Buffer.from(geometryCompiled).toString('base64'));

test('PDF excerpt geometry preserves source coordinates and clips padding at page edges',()=>{
 assert.deepEqual(sourceCrop([20,30,200,100],[600,800]),{x:16,y:24,width:188,height:86});
 assert.deepEqual(sourceCrop([0,0,600,800],[600,800]),{x:0,y:0,width:600,height:800});
 assert.deepEqual(sourceCrop([-5,-5,30,40],[600,800]),{x:0,y:0,width:34,height:50});
});

test('invalid PDF excerpt rectangles abstain instead of stretching unrelated source',()=>{
 for(const box of [[20,30,10,100],[0,0,0,10],[600,0,620,10],[0,800,10,820],[NaN,0,10,10],[0,0,Infinity,10]])assert.equal(sourceCrop(box,[600,800]),null);
 assert.equal(sourceCrop([0,0,10,10],[0,800]),null);
 assert.equal(sourceCrop([0,0,10],[600,800]),null);
});
