/** Presentation-only browser regression: wheel scroll with expanded knowledge details. */
import assert from 'node:assert/strict';
import {writeFile} from 'node:fs/promises';
import {existsSync} from 'node:fs';
const {chromium}=await import(process.argv[2]||'playwright');
const url=process.argv[3]||'http://127.0.0.1:8000';
const diagnose=process.argv.includes('--diagnose');
const browser=await chromium.launch({headless:true,...(existsSync('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')?{executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'}:{})});
try {
 const page=await browser.newPage({viewport:{width:1840,height:1100}}),errors=[],writes=[];
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',route=>{if(['GET','HEAD','OPTIONS'].includes(route.request().method()))return route.continue();writes.push(route.request().method());return route.abort();});
 await page.goto(url);await page.locator('.outline-node').first().click();await page.locator('.inspector-body').waitFor();
 const inspect=async()=>{
  await page.locator('.inspector-disclosure').evaluateAll(elements=>elements.forEach(element=>{element.open=true;}));
  await page.waitForTimeout(200);
  const results=[];
  for(const width of [1840,1440,1024,768,390]){
   await page.setViewportSize({width,height:1100});await page.waitForTimeout(150);
   const body=page.locator('.inspector-body');await body.scrollIntoViewIfNeeded();await body.evaluate(el=>{el.scrollTop=0;});
   const rect=await body.boundingBox();assert.ok(rect);
   const before=await body.evaluate(el=>({clientHeight:el.clientHeight,scrollHeight:el.scrollHeight,scrollTop:el.scrollTop,inspectorHeight:el.parentElement.clientHeight,workspaceHeight:el.closest('.workspace-body').clientHeight,overflow:getComputedStyle(el).overflowY}));
   await page.mouse.move(rect.x+rect.width/2,Math.max(10,Math.min(rect.y+rect.height/2,1000)));await page.mouse.wheel(0,500);await page.waitForTimeout(200);
   const after=await body.evaluate(el=>({scrollTop:el.scrollTop,scrollHeight:el.scrollHeight,clientHeight:el.clientHeight}));
   results.push({width,...before,afterScrollTop:after.scrollTop});
   if(!diagnose){assert.ok(before.scrollHeight>before.clientHeight,JSON.stringify(results.at(-1)));assert.ok(after.scrollTop>0,'Wheel did not scroll '+JSON.stringify(results.at(-1)));}
  }
  return results;
 };
 const graph=await inspect();
 await page.setViewportSize({width:1840,height:1100});
 const source=page.getByRole('button',{name:'View in source',exact:true}).first();
 await source.click();await page.locator('.pdf-page img').waitFor();
 const reader=await inspect();
 assert.deepEqual(writes,[]);assert.deepEqual(errors,[]);
 const report={url,diagnose,graph,reader,apiWrites:writes,browserErrors:errors};
 await writeFile(new URL(`../../output/navigation-audit/inspector-scroll-${diagnose?'before':'after'}.json`,import.meta.url),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));
} finally {await browser.close();}
