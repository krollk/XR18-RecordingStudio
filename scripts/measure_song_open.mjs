// Read-only paired browser measurements on the installed Pi releases.
import assert from 'node:assert/strict';
import {mkdirSync,writeFileSync} from 'node:fs';
const {chromium} = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.STUDIO_URL || 'https://xr18-soundengineer.local:8443';
const label = process.argv[2];
assert.ok(['before','after'].includes(label));
const title = 'Hypersonic Missiles';
const browser = await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH});
try {
  const context = await browser.newContext({ignoreHTTPSErrors:true,viewport:{width:1440,height:1000}});
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error=>errors.push(error.message));
  let requests = [];
  page.on('request', request=>{
    if (request.method() === 'POST' && request.url().endsWith('/api/songs')) {
      const payload = request.postDataJSON();
      requests.push({action:payload.action,view:payload.view});
    }
  });
  await page.addInitScript(songTitle=>{
    const visible = element=>element.getClientRects().length && getComputedStyle(element).visibility!=='hidden';
    const result = window.songOpenMeasure = {list:0,click:0,detail:0};
    document.addEventListener('click', event=>{
      const button = event.target.closest?.('button');
      if (button?.textContent.trim()===songTitle) result.click=performance.now();
    }, true);
    const observer = new MutationObserver(()=>{
      const match = (selector)=>[...document.querySelectorAll(selector)].find(e=>e.textContent.trim()===songTitle && visible(e));
      if (!result.list && match('button')) requestAnimationFrame(()=>{
        if (!result.list && match('button')) result.list=performance.now();
      });
      if (result.click && !result.detail && match('h1,h2,h3')) requestAnimationFrame(()=>{
        if (!result.detail && match('h1,h2,h3')) result.detail=performance.now()-result.click;
      });
    });
    observer.observe(document,{subtree:true,childList:true,characterData:true,attributes:true});
  },title);
  const samples = [];
  for (let i=0;i<6;i++) {
    const status = await (await context.request.get(base+'/api/status')).json();
    assert.equal(status.state,'idle'); assert.ok(!status.armed && !status.active && status.engine_online);
    requests = [];
    await page.goto(base+'/#/songs',{waitUntil:'domcontentloaded'});
    // Hash navigation may reuse the same document after measuring a detail page.
    if (i) await page.reload({waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>window.songOpenMeasure?.list>0);
    const beforeClick = requests.length;
    await page.getByRole('button',{name:title,exact:true}).first().click();
    await page.waitForFunction(()=>window.songOpenMeasure?.detail>0);
    const times = await page.evaluate(()=>window.songOpenMeasure);
    const reads = requests.slice(beforeClick).filter(r=>r.action==='read' || r.action==='read-song');
    assert.deepEqual(reads,[label==='before'?{action:'read',view:undefined}:{action:'read-song',view:undefined}]);
    samples.push({list:times.list,detail:times.detail,reads,release:status.appliance.current});
    console.log(JSON.stringify(samples.at(-1)));
  }
  const link = page.url();
  await page.reload({waitUntil:'domcontentloaded'});
  await page.getByRole('heading',{name:title,exact:true}).waitFor();
  assert.equal(page.url(),link);
  await page.getByRole('button',{name:'Back to songs',exact:true}).click();
  await page.waitForURL(base+'/#/songs');
  await page.reload({waitUntil:'domcontentloaded'});
  const row = page.getByRole('row').filter({has:page.getByRole('button',{name:title,exact:true})});
  const ref = row.getByRole('button',{name:/Open reference alignment: Reference available/});
  const lyrics = row.getByRole('button',{name:/Open lyrics:/});
  await ref.waitFor();
  const indicators = {reference:await ref.getAttribute('title'),referenceClass:await ref.getAttribute('class'),
    lyrics:await lyrics.getAttribute('title'),lyricsClass:await lyrics.getAttribute('class')};
  if (label==='after') {
    assert.match(indicators.reference,/0 of 6 sections checked by ear/);
    assert.match(indicators.referenceClass,/\bready\b/);
    assert.match(indicators.lyrics,/Lyrics reviewed/);
    assert.match(indicators.lyricsClass,/\bverified\b/);
  }
  const revision = (await (await context.request.post(base+'/api/songs',{
    headers:{'X-Studio-Client':'1'},data:{action:'read',view:'catalog'},
  })).json()).revision;
  assert.ok(revision);
  assert.deepEqual(errors,[]);
  const folder='artifacts/xrsm-21-deploy';
  mkdirSync(folder,{recursive:true});
  writeFileSync(`${folder}/${label}.json`,JSON.stringify({samples,indicators,revision,directLinkPassed:true},null,2));
  console.log(JSON.stringify(indicators));
} finally {await browser.close();}
