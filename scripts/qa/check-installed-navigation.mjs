/** Read-only UI smoke check. No writes, extraction, review, or settings changes. */
import assert from 'node:assert/strict';
import {readFile,writeFile} from 'node:fs/promises';
import {existsSync} from 'node:fs';
const {chromium}=await import(process.argv[2]||'playwright');
const browser=await chromium.launch({headless:true,...(existsSync('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')?{executablePath:'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'}:{})});
const output=new URL('../../output/navigation-audit/',import.meta.url);
try {
 const page=await browser.newPage({viewport:{width:1840,height:1200}}),errors=[],writes=[];
 page.on('pageerror',error=>errors.push(error.message));
 await page.route('**/api/**',route=>{if(['GET','HEAD','OPTIONS'].includes(route.request().method()))return route.continue();writes.push(route.request().method()+' '+route.request().url());return route.abort();});
 await page.goto('http://127.0.0.1:8000');await page.getByRole('navigation',{name:'Paper outline',exact:true}).waitFor();
 const before=await (await page.request.get('http://127.0.0.1:8000/api/graph')).json();
 const id=await page.locator('.outline-node').first().getAttribute('data-node-id');
 await page.locator('.outline-node').first().click();await page.locator('.inspector-node-name').waitFor();
 assert.equal(await page.locator('.inspector-disclosure[open]').count(),0);
 await page.getByRole('button',{name:'Prerequisites',exact:true}).click();
 await page.locator('.graph-navigation strong').filter({hasText:'prerequisites'}).waitFor();
 const source=page.getByRole('button',{name:'View in source',exact:true}).first();
 let sourceChecked=false;
 if(await source.count()) {await source.click();await page.locator('.pdf-page img').waitFor();await page.waitForFunction(()=>{const image=document.querySelector('.pdf-page img');return image?.complete&&image.naturalWidth>0;});assert.equal(await page.locator('.reader-passages').count(),0);assert.ok(await page.locator('.passage-region.highlighted').count());sourceChecked=true;await page.locator('.graph-navigation').getByRole('button',{name:'Back',exact:true}).click();}
 await page.locator('.workspace-panel').screenshot({path:new URL('installed-workspace.png',output).pathname});
 const after=await (await page.request.get('http://127.0.0.1:8000/api/graph')).json();assert.deepEqual(after,before);assert.deepEqual(writes,[]);assert.deepEqual(errors,[]);
 const report={passed:true,outline:true,compactInspector:true,prerequisiteNavigation:true,sourceChecked,graphUnchanged:true,apiWrites:writes,browserErrors:errors};
 await writeFile(new URL('installed-browser-checks.json',output),JSON.stringify(report,null,2)+'\n');console.log(JSON.stringify(report,null,2));
} finally {await browser.close();}
