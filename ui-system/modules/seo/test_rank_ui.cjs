// Chromium drives the real FS web handler against a disposable, published SQLite fixture.
const {chromium}=require('playwright'),assert=require('node:assert/strict');
const path=require('node:path'),os=require('node:os'),fs=require('node:fs'),http=require('node:http');
const {once}=require('node:events'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const assets={'fs-tokens.css':'../../tokens/fs-tokens.css','fs-theme.js':'../../adapters/fs-theme.js'};
for(const name of ['index.html','app.mjs','model.mjs','rank-ui.mjs','seo.css','ai.mjs'])assets[name]=name;
(async()=>{
 const temp=fs.mkdtempSync(path.join(os.tmpdir(),'seo-rank-browser-')),origin='https://fs.example',prefix='/dashboard/analytics/seo/';
 const proc=spawn(process.env.SEO_FIXTURE_PYTHON||'python',['-I','-B',path.resolve(__dirname,'../../../mmoexp_google_data/seo/tests/browser_fixture.py'),temp],{stdio:['ignore','pipe','inherit']});
 const exited=once(proc,'exit');let browser;
 try{
  const [line]=await Promise.race([once(createInterface({input:proc.stdout}),'line'),exited.then(([c])=>{throw Error('fixture exited '+c);})]);assert(/^\d+$/.test(line));
  browser=await chromium.launch({headless:true});const context=await browser.newContext({viewport:{width:1440,height:1000}});const page=await context.newPage();page.setDefaultTimeout(4500);
  const errors=[];page.on('pageerror',err=>errors.push(err.message));
  let viewer=false;
  await context.route('**/*',async route=>{const req=route.request(),url=new URL(req.url());assert.equal(url.origin,origin);const name=url.pathname.slice(prefix.length)||'index.html';
   if(name.startsWith('api/v1/')){const reply=await new Promise((resolve,reject)=>{const headers={...req.headers(),host:'fs.example',cookie:'fixture='+(viewer?'viewer':'editor')};const proxy=http.request({hostname:'127.0.0.1',port:Number(line),method:req.method(),path:url.pathname+url.search,headers},res=>{const chunks=[];res.on('data',c=>chunks.push(c));res.on('end',()=>resolve({status:res.statusCode,contentType:res.headers['content-type'],body:Buffer.concat(chunks)}));});proxy.on('error',reject);proxy.end(req.postDataBuffer()||undefined);});return route.fulfill(reply);}
   if(!assets[name])return route.fulfill({status:404,body:''});await route.fulfill({path:path.resolve(__dirname,assets[name]),contentType:name.endsWith('.css')?'text/css':name.endsWith('.html')?'text/html':'application/javascript'});
  });
  await page.goto(origin+prefix);const device=page.getByLabel('排名设备');await page.getByRole('button',{name:/平台词.*1 条失败/}).waitFor();assert.equal(await device.inputValue(),'mobile');
  const heat=page.getByRole('button',{name:/购买词.*移动端/}).first();await heat.focus();await heat.press('Enter');await page.getByRole('table',{name:'两端实际自然名次'}).waitFor();assert.match(await page.locator('.rank-drill').innerText(),/主金币页/);
  await device.selectOption('both');await page.getByRole('button',{name:/购买词.*桌面端/}).first().waitFor();await device.selectOption('mobile');
  async function layout(){assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth&&[...document.querySelectorAll('.rank-card,.heat-cell,#tabs button')].every(e=>e.getBoundingClientRect().right<=innerWidth+1)));}
  async function shot(name){await layout();if(process.env.SEO_RANK_SHOTS){await page.locator('#platform-header span').evaluate(e=>{e.textContent='数据分析 / SEO监控台（离线验收夹具，非生产数据）';});await page.screenshot({path:path.join(process.env.SEO_RANK_SHOTS,name+'.png'),fullPage:true});}}
  await page.getByRole('button',{name:/平台词.*1 条失败/}).waitFor();await page.evaluate(()=>window.FSTheme.set('light'));await shot('light');await page.evaluate(()=>window.FSTheme.set('dark'));await shot('dark');await page.setViewportSize({width:390,height:844});await shot('mobile-390');
  await page.getByRole('tab',{name:'经营全景'}).focus();await page.keyboard.press('ArrowRight');await page.getByRole('table',{name:'逐词对阵'}).waitFor();assert.match(await page.locator('#panel').innerText(),/new.example/);await layout();
  await page.getByRole('tab',{name:'趋势与归因'}).click();await page.getByRole('img',{name:/排名能见度/}).waitFor();assert.equal(await page.locator('.trend-chart').first().locator('.chart-line').count(),2);assert.equal(await page.locator('.trend-chart').count(),2);assert.equal(await page.locator('.event-line').count(),2);assert.equal(await page.getByText(/实线：点击.*虚线：曝光/).count(),1);await page.getByLabel('时间窗口').selectOption('90');await page.getByText('按日核对图中数字').click();assert.equal(await page.locator('tbody tr').count(),90);await layout();
  await page.getByRole('tab',{name:'行动与来源'}).click();await page.getByLabel('国家代码').fill('de');await page.getByLabel('词组（与词二选一）').fill('coins-buy');await page.getByLabel('页面',{exact:true}).fill('/Fc-27/Coins.html');await page.getByLabel('动作类型').fill('更新页面标题');await page.getByLabel('负责人').fill('测试编辑');await page.getByRole('button',{name:'登记动作'}).click();await page.getByText('登记成功，已从控制库读回。').waitFor();
  viewer=true;await page.reload();await page.getByText('当前为只读权限，不能登记。').waitFor();await page.getByRole('cell',{name:'更新页面标题'}).waitFor();assert.equal(await page.getByRole('button',{name:'登记动作'}).count(),0);await layout();assert.deepEqual(errors,[]);
  console.log('PASS: production snapshot + control API, device, drilldown, competitors, aligned gapped trends/calendar, CAS write and read-only refresh, themes/390px/keyboard');
 }finally{if(browser)await browser.close();proc.kill();await exited;fs.rmSync(temp,{recursive:true,force:true,maxRetries:3});}
})().catch(e=>{console.error(e);process.exitCode=1;});
