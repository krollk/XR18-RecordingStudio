// Read-only installed-browser comparison. Run identically before/after deployment.
import assert from 'node:assert/strict';
import {mkdirSync, writeFileSync} from 'node:fs';
const {chromium}=await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base=process.env.STUDIO_URL || 'https://xr18-soundengineer.local:8443';
const label=process.argv[2] || 'sample';
assert.match(label,/^[a-z0-9-]+$/);
const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH});
const context=await browser.newContext({ignoreHTTPSErrors:true,viewport:{width:1440,height:1000}});
const page=await context.newPage();page.setDefaultTimeout(30000);
const errors=[];page.on('pageerror',error=>errors.push(error.message));
// This observer timestamps a visible song row inside the browser, independent
// of the latency of the automation's wait/response transport.
await page.addInitScript(()=>{
  const visible=(e)=>e.getClientRects().length && getComputedStyle(e).visibility!=='hidden';
  const observer=new MutationObserver(()=>{
    const row=[...document.querySelectorAll('button')].find(e=>e.textContent.trim()==='Caroline' && visible(e));
    if(row && !window.songRowMs)requestAnimationFrame(()=>{
      if(!window.songRowMs && visible(row)){window.songRowMs=performance.now();observer.disconnect();}
    });
  });
  observer.observe(document,{childList:true,subtree:true,attributes:true});
});
const samples=[];
try {
  for(let i=0;i<6;i++){
    const status=await (await context.request.get(base+'/api/status')).json();
    assert.equal(status.state,'idle');assert.ok(!status.armed && !status.active);
    if(i===0)await page.goto(base+'/#/songs',{waitUntil:'domcontentloaded'});
    else await page.reload({waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>window.songRowMs>0);
    await page.waitForTimeout(1200);
    samples.push(await page.evaluate(()=>({row_ms:window.songRowMs,
      navigation:performance.getEntriesByType('navigation')[0].toJSON(),
      songs_requests:performance.getEntriesByType('resource').filter(e=>e.name.endsWith('/api/songs')).map(e=>({duration:e.duration,bytes:e.decodedBodySize,transfer:e.transferSize}))})));
  }
  const started=performance.now();
  await page.getByRole('button',{name:'Whiskey In The Jar',exact:true}).first().click();
  await page.getByRole('heading',{name:'Whiskey In The Jar',exact:true}).waitFor();
  const detail_ms=performance.now()-started;
  await page.getByRole('button',{name:'Back to songs',exact:true}).click();
  await page.getByRole('textbox',{name:'Search song library'}).fill('Caroline');
  await page.getByRole('button',{name:'Caroline',exact:true}).first().waitFor();
  await page.setViewportSize({width:390,height:844});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert.deepEqual(errors,[]);
  mkdirSync('artifacts/xrsm-18-deploy',{recursive:true});
  await page.screenshot({path:`artifacts/xrsm-18-deploy/${label}-mobile.png`});
  const report={label,samples,detail_ms_including_automation:detail_ms,errors,search_and_mobile:true};
  writeFileSync(`artifacts/xrsm-18-deploy/${label}.json`,JSON.stringify(report,null,2));
  console.log(JSON.stringify({label,row_ms:samples.map(s=>s.row_ms),detail_ms,errors}));
} finally {await browser.close();}
