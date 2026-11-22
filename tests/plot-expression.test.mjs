import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import ts from 'typescript';

const uri=text=>'data:text/javascript;base64,'+Buffer.from(text).toString('base64');
const compile=async file=>ts.transpileModule(
  await readFile(new URL('../frontend/src/'+file+'.ts',import.meta.url),'utf8'),
  {compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}},
).outputText;
const math=uri(await compile('mathSegments'));
const {parsePlotExpression,findPlotExpressions}=await import(uri(
  (await compile('plotExpression')).replace("'./mathSegments'",JSON.stringify(math)),
));

test('evaluates bounded scalar expressions with LaTeX fractions, parameters and signed powers',()=>{
  const plot=parsePlotExpression(String.raw`\[ f(t) = -a t^2 + \frac{1}{2} + \sin(\pi t) \]`);
  assert.equal(plot.variable,'t');
  assert.equal(plot.output,'f');
  assert.deepEqual(plot.parameters,['a']);
  assert.equal(plot.evaluate({t:2,a:3}),-11.5);
  assert.equal(parsePlotExpression('y=x^2^3').evaluate({x:2}),256);
  assert.equal(parsePlotExpression('y=x^-2').evaluate({x:2}),.25);
  assert.equal(parsePlotExpression('y=2pi x').evaluate({x:1}),2*Math.PI);
});

test('rejects source prose, assignments, implicit equations and unknown operations',()=>{
  for(const text of ['We find y = x.','x^2+y^2=1','y=window.alert(x)','y=x;alert(1)','y=foo(x)','y=x ≥ 1',
                           String.raw`y=\sum_{k=1}^n x^k`,'y=x+a+b+c+d','f(x,y)=x+y','y='+ 'x+'.repeat(260)+'x']){
    assert.equal(parsePlotExpression(text),null,text);
  }
});

test('claim plots its own equation or a directly linked equation with a usable expression',()=>{
  const claim={id:'claim',type:'claim',statement:'Choose $a$ to control the response.',latex:null};
  const unusable={id:'unusable',type:'mathematical_relation',statement:'x²+y²=1',latex:null};
  const formula={id:'formula',type:'mathematical_relation',statement:'The modeled response.',latex:'y=a x^2'};
  const graph={nodes:[claim,unusable,formula],edges:[{source:'claim',target:'unusable',type:'requires'}]};
  assert.deepEqual(findPlotExpressions(claim,graph),[]);
  graph.edges.push({source:'formula',target:'claim',type:'supports'});
  assert.equal(findPlotExpressions(claim,graph)[0].equation,formula);
  assert.equal(findPlotExpressions(formula,graph)[0].expression.evaluate({a:2,x:3}),18);
  const own={...claim,statement:'For this result, $y=t^2$.'};
  assert.equal(findPlotExpressions(own,graph)[0].equation,own);
});

test('plots the boxed bound from Theorem E.6 and honors its explicit numeric restrictions',()=>{
  const theorem={type:'theorem',id:'theorem',latex:null,statement:String.raw`Theorem E.6. Fix constants $0 < ϵ , δ < 1 / 2$ and ${'$'}{E}_{0} > 0$. For every $m ≥ 1$ the protocol requires at least

$$S ≥ {2}^{m}  \frac{1 - 2  δ}{ϵ}$$

queries to the signal.`};
  const [plot]=findPlotExpressions(theorem,{nodes:[theorem],edges:[]});
  assert.equal(plot.expression.relation,'≥');
  assert.equal(plot.expression.variable,'m');
  assert.equal(plot.expression.output,'S');
  assert.deepEqual(plot.expression.parameters,['δ','ε']);
  assert.deepEqual(plot.domains,{
    m:{lower:{value:1,inclusive:true}},
    ε:{lower:{value:0,inclusive:false},upper:{value:.5,inclusive:false}},
    δ:{lower:{value:0,inclusive:false},upper:{value:.5,inclusive:false}},
  });
  assert.equal(plot.expression.evaluate({m:3,δ:.25,ε:.25}),16);
  assert.equal(plot.expression.evaluate({m:3,δ:.125,ε:.25}),24);
});

test('offers multiple displayed relations from a statement while skipping inline assumptions',()=>{
  const theorem={type:'theorem',id:'theorem',latex:null,statement:String.raw`Assume $x > 1$. Then \[ y \leq x^2 \] and $$z < \frac{x}{2}$$.`};
  const plots=findPlotExpressions(theorem,{nodes:[theorem],edges:[]});
  assert.deepEqual(plots.map(({expression})=>[expression.output,expression.relation]),[['y','≤'],['z','<']]);
  assert.equal(plots[0].expression.evaluate({x:3}),9);
  assert.deepEqual(plots[0].domains,{x:{lower:{value:1,inclusive:false}}});
  assert.deepEqual(findPlotExpressions({...theorem,statement:'Assume $x > a$.'},{nodes:[theorem],edges:[]}),[]);
  assert.equal(parsePlotExpression('0 < x < 10'),null);
});
