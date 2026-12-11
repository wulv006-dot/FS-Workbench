// The real business renderer; every API value is fictional and all routes are local.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('playwright');
// This CI entry also verifies the real independently maintained shell state paths.
if(!process.env.RS_VARIANT)require('node:child_process').execFileSync(process.execPath,[path.join(__dirname,'test_fc_shell.cjs')],{stdio:'inherit',timeout:20000});
const {start,server}=require('./test_browser.cjs');
const repo=path.resolve(__dirname,'../../../..');
const vm=require('node:vm');
for(const variant of ['business.js','home-business.js','legacy-business.js']){
 const source=fs.readFileSync(path.join(__dirname,'../source',variant),'utf8'),begin=source.indexOf('function fcRing('),end=source.indexOf('function fcLine(',begin);
 assert.ok(begin>=0&&end>begin,variant);
 const render=records=>vm.runInNewContext(source.match(/^const fcKnown=.*$/m)[0]+'\n'+source.slice(begin,end)+'\nfcRing(records,"revenue_usd","USD销售额")',{
  records,esc:v=>String(v),fcName:v=>v,fcMoney:v=>'$'+v.toFixed(2),fmtN:String,fcPalette:['teal','blue']
 });
 const complete=[{key:'Coins',label:'金币',revenue_usd:100},{key:'Players',label:'球员卡',revenue_usd:100}];
 assert.equal((render(complete).match(/50\.0%/g)||[]).length,2,variant+' complete revenue shares');
 assert.doesNotMatch(render(complete),/data-fc-incomplete-chart|已知USD销售额/);
 const incomplete=[complete[0],{...complete[1],revenue_usd:null,known_revenue_usd:100}];
 const known=render(incomplete);
 assert.match(known,/data-fc-incomplete-chart/,variant+' missing revenue must be disclosed');
 assert.match(known,/已知USD销售额（子集）/);
 assert.match(known,/不代表完整销售额占比/);
 assert.equal((known.match(/50\.0%/g)||[]).length,2,variant+' both known amounts remain in denominator');
 assert.match(known,/\$200\.00/);
 const unavailable=render([complete[0],{...complete[1],revenue_usd:null}]);
 assert.match(unavailable,/球员卡/);assert.match(unavailable,/已知USD销售额（子集）/);
 assert.match(unavailable,/不代表完整销售额占比/);
 const empty=render([{...complete[1],revenue_usd:null}]);
 assert.match(empty,/data-fc-incomplete-chart/);assert.doesNotMatch(empty,/class="fc-donut"|100\.0%/);
}
console.log('FC ring: complete, known-subset, missing-subtotal and all-missing cases passed for three actual renderers');
let deny=false,revision=0,partial=false,failRefresh=false,missingMoney=false,exportConflict=false;
function fixture(q){
 const product=q.product||'all',n=product==='Other'?0:product==='all'?10:product==='Coins'?7:3;
 const row={orders:n,revenue_usd:n*20,shipping_sales_cny:null,cost_cny:null,gross_profit_cny:null,gross_margin_pct:null};
 const categories=(product==='all'?['Coins','Players']:[product]).map((key,i)=>({key,label:key==='Coins'?'金币':'球员卡',...row,orders:product==='all'?(i?3:7):n,revenue_usd:product==='all'?(i?60:140):n*20}));
 if(missingMoney&&product==='all'){Object.assign(categories[0],{revenue_usd:100,known_revenue_usd:100});Object.assign(categories[1],{revenue_usd:null,known_revenue_usd:100});Object.assign(row,{revenue_usd:null,known_revenue_usd:200});}
 const trend=q.grain==='hour'?[0,1,2].map((i)=>{const date=new Date(Date.parse(q.start.replace(' ','T')+':00Z')+i*3600000).toISOString().slice(0,16).replace('T',' ');const parts=categories.map(c=>({...c,orders:i===0?c.orders-2*Math.floor(c.orders/3):Math.floor(c.orders/3),revenue_usd:(i===0?c.orders-2*Math.floor(c.orders/3):Math.floor(c.orders/3))*20}));return {...row,date,orders:parts.reduce((n,c)=>n+c.orders,0),revenue_usd:parts.reduce((n,c)=>n+c.revenue_usd,0),categories:parts};}):[{date:q.start,...row,categories}];
 const buckets=[{key:'20-40',label:'20–40',orders:n,revenue_usd:n*20,new:0,returning:0,unknown:n,issues:1}];
 return {contractId:'fc27-detail-analytics-v1',query:{...q},snapshot_id:'fictional-'+product+'-'+revision,as_of:'2026-10-24T08:00:00Z',refreshSeconds:900,scope_label:'模拟 FC27',data_status:partial?'partial':'complete',customer_status:'unavailable',customer_basis:'站内客户ID；历史首次购买未验证',orders_without_customer_id:1,coverage:{paid_complete:!partial,missing_days:partial?['2026-10-22']:[],backlog_status:'complete'},totals:{...row,new:0,returning:0,unknown:n,unpriced_orders:0,issues:1,unfinished:2,funding:1},site_groups:[{key:'main',orders:n,revenue_usd:n*20},{key:'satellite',orders:0,revenue_usd:0}],signals:[],buckets,user_buckets:[{key:'20-40',label:'20–40',users:2,revenue_usd:60}],dimensions:{platform:[{key:'PS',...row,issues:1}],product:categories},backlog_summary:{orders:2,issues:1,unfinished:2,funding:1,revenue_usd:40},slow_orders:1,trend,orders:[{id:'fictional-1',site_id:'266',site_group:'main',platform:'PS',product:'Items',category:product,amount_usd:20,customer:'unknown',age_hours:1,status:'处理中',reason:'待确认'}],page:1,list_total:1,fc_dashboard:{contractId:'fc-dashboard-category-v1-20261106',categories,trend,totals:{...row,...(partial?{orders:null,revenue_usd:null}:{}),paying_customers:2,new_customers:null,repeat_rate_pct:null,new_customer_share_pct:null},coverage:{classification_status:partial?'partial':'complete'}}};
}
(async()=>{
 const url=await start(),browser=await chromium.launch({headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],queries=[];
  page.on('pageerror',e=>{errors.push(e.stack);console.error(e.stack);});
  await page.addInitScript(()=>{const OriginalDate=Date;window.Date=class extends OriginalDate{constructor(...args){super(...(args.length?args:['2026-10-24T08:00:00Z']));}static now(){return new OriginalDate('2026-10-24T08:00:00Z').getTime();}};});
  await page.route('**/business.css',route=>route.fulfill({contentType:'text/css',body:fs.readFileSync(path.join(repo,'ui-system/modules/native/business.css'),'utf8')}));
  let coinReads=0;
  await page.route('**/dashboard/channel-effects/data.json?**', route=>{
   const q=new URL(route.request().url()).searchParams;
   if(q.get('mode')!=='profit')return route.continue();
   assert.equal(q.get('gid'),'1327');
   const refreshing=++coinReads===1;
   return route.fulfill({json:{actualContract:'same-order-actual-profit-v1',period:{start:q.get('start'),end:q.get('end')},refreshing,
    trend:[{key:q.get('start'),coinsK:refreshing?null:5200,coinsKSource:'estimated',coinsMissingOrders:refreshing?1:0,
      coinsProfitCoveredK:refreshing?null:5200,profitCnyPer100k:refreshing?null:12.35}]}});
  });
  await page.route('**/dashboard/fs-home/range.json?**',async route=>{
   const q=Object.fromEntries(new URL(route.request().url()).searchParams);
   if(q.mode!=='fc-detail')return route.continue();queries.push(q);
   if(deny)return route.fulfill({status:403,json:{error:'denied'}});
   if(failRefresh)return route.fulfill({status:503,json:{error:'temporary_unavailable'}});
   const data=fixture(q);if(q.product==='Coins')await new Promise(r=>setTimeout(r,150));
   if(q.format==='csv'&&(exportConflict||q.snapshot_id!==data.snapshot_id))return route.fulfill({status:409,json:{error:'fc_export_snapshot_changed'}});
   return route.fulfill({json:q.format==='csv'?{...data,csv:'product,orders\n'+q.product+',1'}:data});
  });
  await page.goto(url);await page.waitForFunction(()=>window.api&&window.lastState?.b_profile==='MMOEXP');
  await page.evaluate(()=>window.api.apply({b_site:'mmoexp',b_profile:'FC27',b_group:'sports',b_grain:'day',b_range:'yesterday'}));
  const host=page.locator('#fc-detail'),product=host.locator('[data-fc-filter=product]');
  await host.locator('.fc-donut').first().waitFor();
  const coinProfit=host.locator('#fc-panel-trend [data-coin-profit]');
  await coinProfit.getByText('¥12.35',{exact:true}).waitFor({timeout:10000});
  assert.ok(coinReads>=2);
  assert.equal(await coinProfit.locator('[data-coin-volume]').innerText(),'5,200 K');
  assert.equal(await coinProfit.locator('[data-coin-volume-basis]').innerText(),'含成本单价推算');
  assert.match(await coinProfit.innerText(),/币价下跌时.*每 100K 毛利/);
  await page.setViewportSize({width:390,height:844});
  assert.equal(await coinProfit.evaluate(el=>el.scrollWidth<=el.clientWidth),true);
  await page.setViewportSize({width:1440,height:1000});
  assert.equal(await host.locator('[role=tablist]').count(),0);
  assert.deepEqual(await product.locator('option').allTextContents(),['全部商品','金币','球员卡','SBC','Packs','其他']);
  assert.equal(await host.locator('#fc-panel-structure').isVisible(),true);assert.equal(await host.locator('#fc-panel-consumption').isVisible(),true);
  assert.equal(await page.locator('#crossSec').isVisible(),true);
  assert.equal(await page.locator('[data-metric=orders] strong').innerText(),'10');
  assert.equal(await page.locator('[data-metric=profitCny] strong').innerText(),'暂缺');
  missingMoney=true;revision++;await host.locator('[data-fc-retry]').click();
  await page.waitForFunction(()=>document.querySelector('#app').shadowRoot.querySelector('[data-metric=revenueUsd] strong')?.textContent==='暂缺');
  const revenueCard=host.locator('[data-fc-content=structure] .card').first();
  assert.match(await revenueCard.locator('[data-fc-incomplete-chart]').innerText(),/球员卡.*不代表完整销售额占比/);
  assert.deepEqual(await revenueCard.locator('.fc-chart-legend small').allTextContents(),['50.0%','50.0%']);
  assert.match(await revenueCard.locator('.fc-donut').innerText(),/\$200\.00.*已知USD销售额（子集）/s);
  if(process.env.FC_DASHBOARD_EVIDENCE){fs.mkdirSync(process.env.FC_DASHBOARD_EVIDENCE,{recursive:true});await revenueCard.screenshot({path:path.join(process.env.FC_DASHBOARD_EVIDENCE,'fc-incomplete-revenue-simulated.png')});}
  missingMoney=false;revision++;await host.locator('[data-fc-retry]').click();
  await page.waitForFunction(()=>document.querySelector('#app').shadowRoot.querySelector('[data-metric=revenueUsd] strong')?.textContent==='$200.00');
  await product.selectOption('Coins');await product.selectOption('Players');
  await page.waitForFunction(()=>document.querySelector('#app').shadowRoot.querySelector('[data-metric=orders] strong')?.textContent==='3');
  await page.waitForTimeout(250);assert.equal(await page.locator('[data-metric=orders] strong').innerText(),'3');
  assert.equal(await page.locator('#crossSec').isVisible(),false);
  assert.equal(await coinProfit.count(),0);
  assert.deepEqual(await host.locator('[data-fc-content=structure] [data-fc-chart-dimension=product]').evaluateAll(nodes=>nodes.map(node=>node.dataset.fcChartKey)),['Players']);
  const exportButton=host.locator('[data-fc-csv]');
  const [download]=await Promise.all([page.waitForEvent('download'),exportButton.click()]);
  assert.equal(queries.at(-1).snapshot_id,'fictional-Players-'+revision);
  assert.equal(queries.at(-1).product,'Players');
  assert.match(download.suggestedFilename(),/fictional-Players-/);
  assert.match(fs.readFileSync(await download.path(),'utf8'),/Players,1/);
  exportConflict=true;
  const [conflict]=await Promise.all([page.waitForResponse(r=>r.url().includes('format=csv'),{timeout:5000}),exportButton.click()]);
  assert.equal(conflict.status(),409);
  await host.locator('[data-fc-export-status]').filter({hasText:'导出快照已变化'}).waitFor({timeout:5000});
  exportConflict=false;
  await host.locator('[data-fc-view=user]').click();assert.match(await host.locator('[data-fc-content=consumption]').innerText(),/用户累计消费/);
  await host.locator('[data-fc-view=order]').click();await host.locator('[data-fc-drill]').first().click();
  await host.locator('.fc-drawer-content [data-fc-order]').waitFor();assert.equal(queries.at(-1).product,'Players');
  await host.locator('[data-fc-order]').click();await host.locator('[data-fc-return]').click();assert.equal(await host.locator('[data-fc-order]').count(),1);await host.locator('[data-fc-close]').click();
  await page.evaluate(()=>window.api.apply({...window.api.state(),b_fc_product:'Coins',b_fc_platform:'PC'}));
  await page.waitForFunction(()=>document.querySelector('#app').shadowRoot.querySelector('[data-metric=orders] strong')?.textContent==='7');
  assert.equal(await product.inputValue(),'Coins');assert.equal(queries.at(-1).platform,'PC');
  await page.evaluate(()=>window.api.apply({...window.api.state(),b_fc_product:'all',b_fc_platform:'all',b_grain:'hour',b_range:'24'}));
  await page.waitForFunction(()=>document.querySelector('#app').shadowRoot.querySelector('[data-metric=orders] strong')?.textContent==='10');
  assert.equal(queries.at(-1).grain,'hour');assert.match(queries.at(-1).start,/ \d\d:00$/);
  const themeColors=[];for(const theme of ['light','dark']){await page.locator('#app').evaluate((e,t)=>{e.dataset.theme=t;e.dataset.fsTheme=t;e.ownerDocument.documentElement.dataset.theme=t;e.ownerDocument.documentElement.dataset.fsTheme=t;},theme);assert.equal(await host.locator('.fc-donut').first().isVisible(),true);themeColors.push(await host.locator('[data-fc-content=structure] .card').first().evaluate(e=>[getComputedStyle(e).backgroundColor,getComputedStyle(e).color]));}assert.notDeepEqual(themeColors[0],themeColors[1]);
  if(process.env.FC_DASHBOARD_EVIDENCE){
   const dir=process.env.FC_DASHBOARD_EVIDENCE;fs.mkdirSync(dir,{recursive:true});
   for(const theme of ['light','dark']){await page.locator('#app').evaluate((e,t)=>{e.dataset.theme=t;e.dataset.fsTheme=t;e.ownerDocument.documentElement.dataset.theme=t;e.ownerDocument.documentElement.dataset.fsTheme=t;},theme);for(const section of ['structure','consumption']){const box=host.locator('#fc-panel-'+section);await box.locator('h2').evaluate(e=>{e.querySelector('[data-fixture]')?.remove();const note=document.createElement('span');note.dataset.fixture='true';note.textContent='模拟数据 · 本地行为验收';note.style.cssText='font-size:11px;font-weight:400;margin-left:auto';e.append(note);});await box.screenshot({path:path.join(dir,`fc-${theme}-desktop-${section}-simulated.png`)});}}
  }
  await page.setViewportSize({width:390,height:844});await host.locator('.fc-more-filters summary').click();
  assert.ok(await host.locator('.fc-more').evaluate(e=>{const r=e.getBoundingClientRect();return r.left>=10&&r.right<=innerWidth-10;}));
  await host.locator('.fc-more-filters summary').press('Escape');assert.ok(await host.locator('.fc-line svg text').first().evaluate(e=>parseFloat(getComputedStyle(e).fontSize)*e.getScreenCTM().a>=10));assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  if(process.env.FC_DASHBOARD_EVIDENCE)for(const section of ['structure','consumption'])await host.locator('#fc-panel-'+section).screenshot({path:path.join(process.env.FC_DASHBOARD_EVIDENCE,`fc-dark-390-${section}-simulated.png`)});
  partial=true;revision++;await host.locator('[data-fc-retry]').click();await page.waitForFunction(()=>document.querySelector('#app').shadowRoot.querySelector('[data-metric=orders] strong')?.textContent==='暂缺');
  assert.match(await host.locator('.fc-state').innerText(),/分类未完整/);assert.match(await host.locator('[data-fc-content=consumption]').innerText(),/已知子集/);
  partial=false;revision++;await host.locator('[data-fc-retry]').click();await page.waitForFunction(()=>document.querySelector('#app').shadowRoot.querySelector('[data-metric=orders] strong')?.textContent==='10');
  failRefresh=true;await host.locator('[data-fc-retry]').click();await page.waitForFunction(()=>document.querySelector('#app').shadowRoot.querySelector('.fc-state')?.textContent.includes('FC明细暂不可用'));assert.equal(await page.locator('[data-metric=orders] strong').innerText(),'10');failRefresh=false;
  deny=true;await host.locator('[data-fc-retry]').click();await page.waitForFunction(()=>!document.querySelector('#app').shadowRoot.querySelector('#fc-detail .fc-donut'));
  assert.equal(await host.locator('.fc-donut').count(),0);assert.deepEqual(errors,[]);
  console.log('FC continuous dashboard: filters, race, scoped cards, missing CNY, consumption/drill return, state restore, hourly precision, themes, narrow screen and permission clearing passed');
 }catch(error){console.error(error);throw error;}finally{await browser.close();server.closeAllConnections();server.close();}
})().catch(e=>{console.error(e);server.close();process.exitCode=1;});
