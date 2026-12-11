const {chromium}=require('playwright'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),vm=require('node:vm');
(async()=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'operator-dashboard-')),app=path.resolve(__dirname,'..'),real=global.fetch,box={window:{}};
 vm.runInNewContext(fs.readFileSync(path.join(app,'analytics-config.js'),'utf8'),box);
 const {makeStore}=await import('../analytics/store.mjs'),catalog=JSON.parse(fs.readFileSync(path.join(app,'catalog.json'))),store=makeStore(dir,catalog,box.window.FC_ANALYTICS_CONFIG.registry),state=store.read();
 state.registry=state.registry.map(a=>({...a,status:a.id.startsWith('fc27-')&&a.id!=='fc27-matchday'?'active':a.status}));
 const carnivalRegistration=JSON.parse(fs.readFileSync(path.join(app,'analytics/activity-registry.json'),'utf8')).find(a=>a.id==='mmoexp-carnival');
 state.registry.push(carnivalRegistration);
 state.registry.push({id:'mmoexp-seasonal',view:'seasonal',name:'Halloween Mystery Store',path:'/events/seasonal/',origin:'https://www.mmoexp.com',status:'active',type:'commerce',version:'20261030',windowHours:24,matches:[],startAt:'2026-10-26T16:00:00Z',endAt:'2026-11-03T04:59:59Z'});fs.writeFileSync(path.join(dir,'state.json'),JSON.stringify(state));
 const publicDir=path.join(dir,'public');fs.mkdirSync(publicDir);fs.writeFileSync(path.join(publicDir,'current.json'),JSON.stringify({release_id:'campaign-preview-16',config_hash:'a'.repeat(64),pages:[{page_id:'seasonal-vault',activity_id:'mmoexp-seasonal',active:true}],halloween:{status:'configured',starts_at:'2026-10-27T00:00:00+08:00',ends_at:'2026-11-02T23:59:59-05:00',games:[{admin_game_id:'1327',label:'FC27'},{admin_game_id:'456',label:'Diablo IV'},{admin_game_id:'891',label:'Aion2'},{admin_game_id:'1333',label:'MapleStory'}]},products:[{title:'Fixture Entropic Item',product_ref:{game_id:'456',model_id:'43038033',goods_id:'169752973'}}]}));
 fs.writeFileSync(path.join(dir,'posthog-secret.json'),JSON.stringify({key:'fixture-only'}));process.env.CAMPAIGN_DATA=dir;process.env.CAMPAIGN_PUBLIC_RELEASE_DIR=publicDir;
 const keys=['distinct_id','activity_id','activity_visit_id','activity_session_id','source','device','platform','event_id','product_id','product_ids','active_seconds','include_sbc','order_key','currency','activity_paid_minor','match_id','reward_journey_id','game_id','model_id','off_percent','discount_code','slot','release_id','config_hash','server_id','quantity_value','quantity_unit','test_run_id','action','target','complete','confirmed_ids','failed_count','page_id'];
 let queries=[];global.fetch=async(url,options)=>{
  if(String(url).includes(':8895/verify'))return new Response('',{status:200,headers:{'x-auth-user':'fixture','x-auth-role':'admin'}});
  if(String(url).startsWith('https://us.posthog.com/')){queries.push(JSON.parse(options.body).query.query);const specs=[['activity_view',{}],['activity_product_view',{}],['activity_selection',{action:'offer_reveal'}],['activity_selection',{action:'product_select'}],['activity_add_to_cart',{complete:'true',discount_code:'HWD415',product_id:'169752973'}]],results=specs.map(([event,extra],i)=>{const p={distinct_id:'anon',activity_id:'mmoexp-seasonal',activity_visit_id:'visit',activity_session_id:'session',source:'direct',device:'desktop',platform:'unknown',event_id:'operator-'+i,game_id:'456',model_id:'43038033',off_percent:'15',slot:'random-1',release_id:'campaign-preview-16',...extra};return [event,'2026-10-29T07:00:00Z',...keys.map(k=>p[k]??null)];});return {ok:true,json:async()=>({results})};}
  return real(url,options);
 };
 const {server}=await import('../analytics/production-server.mjs');await new Promise(r=>server.listen(0,'127.0.0.1',r));const base='http://127.0.0.1:'+server.address().port+'/dashboard/analytics/campaigns/';
 const browser=await chromium.launch({headless:true,executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE}),page=await browser.newPage(),errors=[],reportRequests=[];page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(new URL(r.url()).pathname.endsWith('/api/report'))reportRequests.push(new URL(r.url()));});
 await page.addInitScript(()=>{const now=Date.now.bind(Date);let offset=0;Date.now=()=>now()+offset;window.__operatorAdvance=()=>{offset+=600000;window.__operatorCheck();};const original=window.setInterval.bind(window);window.setInterval=(fn,ms,...args)=>{if(ms===60000){window.__operatorCheck=fn;return 812;}return original(fn,ms,...args);};});
 const sharedUI=path.resolve(app,'../../../../ui-system');
 await page.route('**/dashboard/workspace-assets/**',route=>{
  const name=path.basename(new URL(route.request().url()).pathname);
  const source={'fs-tokens.css':'tokens/fs-tokens.css','fs-ui.css':'components/fs-ui.css'}[name];
  if(!source)return route.fulfill({status:404});
  return route.fulfill({contentType:'text/css',body:fs.readFileSync(path.join(sharedUI,source),'utf8')});
 });
 let trafficRequests=[],trafficMode='available';
 const googleRequests=[];await page.route('**/analytics/api/google-traffic?**',r=>{const params=new URL(r.request().url()).searchParams;googleRequests.push(params);
  if(params.get('activity')==='mmoexp-carnival'&&params.get('source')==='ga4')return r.fulfill({json:{
   status:'available',source:'ga4',from:params.get('from'),to:params.get('to'),timezone:'Asia/Shanghai',
   reports:{landing_total:{rows:[{metrics:{sessions:10}}]},organic_landing_total:{rows:[{metrics:{sessions:4}}]}}
  }});
  if(params.get('source')==='ga4')return r.fulfill({json:{status:'available',source:'ga4',from:'2026-10-30',to:'2026-10-30',timezone:'Asia/Shanghai',reports:{page_total:{status:'available',rows:[{dimensions:{},metrics:{screenPageViews:10,activeUsers:4}}],quality:{subjectToThresholding:true}}},failures:{}}});
  return r.fulfill({json:params.get('source')==='ads'?{status:'available',source:'ads',from:'2026-10-30',to:'2026-10-30',timezone:'Asia/Hong_Kong',currency:'USD',reports:{landing:{status:'available',truncated:false,rows:[{dimensions:{date:'2026-10-30',campaign:'Fixture',device:'MOBILE'},metrics:{impressions:3,clicks:1,costMicros:2500000}}]}},failures:{}}:{status:'no_rows',source:'gsc',from:'2026-10-30',to:'2026-10-30',timezone:'America/Los_Angeles',reports:{total:{status:'no_rows',rows:[]}},failures:{}}});});
 await page.route('**/analytics/api/origin-traffic?**',r=>{const query=new URL(r.request().url()).searchParams;trafficRequests.push(query);const pageRequests=query.get('activity')==='fc27-season2'?92:1076;return r.fulfill(trafficMode==='error'?{status:502,json:{status:'unavailable'}}:{status:200,json:{status:trafficMode,pageRequests:trafficMode==='available'?pageRequests:null,observedPageRequests:1076,estimatedVisitors:null,successfulRequests:1169,excludedRequests:93,generatedAt:'2026-10-30T08:21:07Z',coverage:{complete:trafficMode==='available',from:'2026-10-29T19:12:01Z',through:'2026-10-30T08:21:07Z'},daily:[{date:'2026-10-30',requests:1076}]}});});
 let revenueRequests=[],revenueFailed=false;
 await page.route('**/analytics/api/discount-revenue?**',r=>{const p=new URL(r.request().url()).searchParams;revenueRequests.push(p);const selected=['all','891'].includes(p.get('game'));return r.fulfill(revenueFailed?{status:502,json:{status:'unavailable',message:'fixture revenue unavailable'}}:{status:200,json:{status:'available',coverage:{complete:true},totals:{paid_orders:selected?2:0,paid_usd_minor:selected?30725:0,refunded_orders:0},daily:selected?[{date:p.get('from'),paid_orders:2}]:[],paid_currencies:selected?[{currency:'USD',amount:'307.25'}]:[],codes:[{game_id:p.get('activity')?.startsWith('fc27-')?'1327':'891',code:p.get('activity')?.startsWith('fc27-')?'FCSCOUT10':'HWAION15',off_percent:15,paid_orders:selected?2:0,paid_usd_minor:selected?30725:0,refunded_orders:0}],generated_at:'2026-10-30T03:52:29Z'}});});
 try{
  await page.goto(base+'analytics/?activity=mmoexp-seasonal');await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('计划汇总已读取'));
  assert.equal(await page.locator('#statistics-scope').inputValue(),'today');assert.match(await page.locator('#statistics-schedule').innerText(),/尚未运行/);assert.match(await page.locator('#metrics').innerText(),/—/);
  assert.equal(reportRequests.length,0);assert.equal(trafficRequests.length,0);assert.equal(revenueRequests.length,0,'Default scheduled view must not invoke source collectors');
  assert.equal(googleRequests.length,0);assert.deepEqual(await page.locator('#google-result .metric strong').allTextContents(),['—','—','—']);assert.match(await page.locator('#google-result').innerText(),/尚未查询/);await page.locator('#google-load').click();await page.waitForFunction(()=>document.getElementById('google-result').textContent.includes('未返回该活动页记录'));assert.equal(googleRequests.length,1);assert.equal(googleRequests[0].get('source'),'gsc');assert.match(await page.locator('#google-result').innerText(),/不能据此认定真实流量为零/);await page.locator('#from').focus();await page.evaluate(()=>window.__operatorCheck());await page.waitForTimeout(100);assert.equal(await page.evaluate(()=>document.activeElement.id),'from','Polling must retain keyboard focus in the moved query form');assert.equal(googleRequests.length,1,'Scheduled display refresh does not recollect Google');
  await page.locator('#google-source').selectOption('ads');await page.locator('#google-load').click();await page.waitForFunction(()=>document.querySelector('#google-result .metric strong')?.textContent==='3');assert.deepEqual(await page.locator('#google-result .metric strong').allTextContents(),['3','1','2.50']);assert.match(await page.locator('#google-load').getAttribute('class'),/fs-btn--primary/);
  await page.locator('#google-source').selectOption('ga4');await page.locator('#google-load').click();await page.waitForFunction(()=>document.querySelector('#google-result .metric strong')?.textContent==='10');assert.deepEqual(await page.locator('#google-result .metric strong').allTextContents(),['10','4']);assert.match(await page.locator('#google-result').innerText(),/汇总报表受阈值/);
  const {runStatisticsRefresh}=await import('../analytics/statistics-refresh.mjs'),published=JSON.parse(fs.readFileSync(path.join(publicDir,'current.json'))),generatedAt=new Date().toISOString(),ids=['1327','891','1333','456'],codes=['HWFC10','HWFC15','HWAION08','HWAION10','HWAION15','HWMAPLE08','HWMAPLE10','HWMAPLE15','HWD408','HWD410','HWD415'];
  await runStatisticsRefresh({directory:path.join(dir,'statistics-refresh'),published,readers:{traffic:async()=>({status:'available',pageRequests:101,observedPageRequests:101,coverage:{complete:true,from:'2026-10-20T00:00:00Z',through:generatedAt}}),behavior:async()=>({status:200,body:{status:'available',generatedAt,report:{visits:5,visitors:3,seasonalTotals:{gameViews:4,revealed:2,selected:2,reviewed:1,cart:1,unconfirmed:0},seasonalGames:[{gameId:'456',visits:5,revealed:2,selected:2,reviewed:1,cart:1,unconfirmed:0}]}}}),revenue:async()=>({status:200,body:{status:'available',generated_at:generatedAt,coverage:{complete:true},totals:{paid_orders:12,paid_usd_minor:1200},paid_currencies:[{currency:'USD',amount:'12.00'}],codes:codes.map((code,i)=>({code,game_id:ids[Math.floor(i/3)],off_percent:[8,10,15][i%3],paid_orders:1,paid_usd_minor:100}))}})}});
  await page.evaluate(()=>window.__operatorCheck());await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('$12.00'));assert.match(await page.locator('#statistics-schedule').innerText(),/下次计划/);assert.match(await page.locator('#metrics').innerText(),/已授权访问批次\s*5/);assert.match(await page.locator('#basic-traffic-report').innerText(),/101/);
  await page.selectOption('#statistics-scope','campaign');await page.waitForFunction(()=>document.querySelector('#from').value==='2026-10-26');
  await page.selectOption('#statistics-scope','yesterday');const utcYesterday=new Date(Date.now()-86400000).toISOString().slice(0,10);await page.waitForFunction(d=>document.querySelector('#from').value===d,utcYesterday);assert.match(await page.locator('#statistics-schedule').innerText(),/不是北京时间昨日/);
  assert.equal(reportRequests.length,0);assert.equal(trafficRequests.length,0);assert.equal(revenueRequests.length,0,'Polling and changing plan scopes only read fixed files');
  assert.equal((await real(base+'analytics/api/statistics-snapshot?kind=today&game=456')).status,400,'Filtered snapshots cannot masquerade as unfiltered totals');
  const statusFile=path.join(dir,'statistics-refresh/status.json'),todayFile=path.join(dir,'statistics-refresh/today.json'),statusValue=JSON.parse(fs.readFileSync(statusFile)),todayValue=JSON.parse(fs.readFileSync(todayFile));statusValue.lastAttempt.status='partial';todayValue.sources.behavior.lastAttempt.status='unavailable';todayValue.sources.traffic.lastSuccess=null;todayValue.sources.traffic.lastAttempt={status:'partial',reason:'LOG_HISTORY_GAP',summary:{observedPageRequests:7}};fs.writeFileSync(statusFile,JSON.stringify(statusValue));fs.writeFileSync(todayFile,JSON.stringify(todayValue));
  await page.selectOption('#statistics-scope','today');await page.waitForFunction(()=>document.querySelector('#statistics-schedule').textContent.includes('部分完成'));assert.match(await page.locator('#metrics').innerText(),/已授权访问批次\s*5/,'Same-window previous success remains visible with explicit failure state');assert.match(await page.locator('#basic-traffic-report').innerText(),/缺测/);assert.match(await page.locator('#basic-traffic-report').innerText(),/7 次/);assert.match(await page.locator('#statistics-schedule').innerText(),/已授权行为：缺测/);
  let snapshotDenied=0;await page.route('**/analytics/api/statistics-snapshot?**',r=>{snapshotDenied++;return r.fulfill({status:403,json:{message:'fixture snapshot denied'}});});await page.evaluate(()=>window.__operatorCheck());await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('fixture snapshot denied'));assert(!/\$12\.00/.test(await page.locator('#discount-revenue').innerText()));await page.evaluate(()=>window.__operatorCheck());await page.waitForTimeout(30);assert.equal(snapshotDenied,1,'Snapshot permission failure stops automatic reads');await page.unroute('**/analytics/api/statistics-snapshot?**');
  await page.selectOption('#statistics-scope','custom');await page.locator('#from').fill('2026-10-24');await page.locator('#to').fill('2026-10-30');await page.locator('#to').blur();await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('尚未查询'));assert.deepEqual(await page.locator('#metrics .metric strong').allTextContents(),['—','—','—','—']);assert.equal(await page.locator('#basic-traffic-report strong').first().innerText(),'—');assert.deepEqual(await page.locator('#google-result .metric strong').allTextContents(),['—','—','—']);await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('查询结果时间')&&document.getElementById('metrics').textContent.includes('1'));
  assert.equal(await page.locator('#activity').inputValue(),'mmoexp-seasonal');assert.equal(await page.locator('#mode').inputValue(),'live');assert.equal(await page.locator('#management').getAttribute('open'),null);assert.equal(await page.locator('#activity option[value=mmoexp-halloween-vault-2026]').count(),0);
  assert.equal(await page.evaluate(()=>getComputedStyle(document.body).backgroundColor),'rgb(241, 245, 249)');
  await page.waitForFunction(()=>document.querySelector('#basic-traffic-report strong').textContent==='1,076');assert.deepEqual(await page.locator('#basic-traffic-report strong').allTextContents(),['1,076','缺测']);assert.match(await page.locator('#basic-traffic-report').innerText(),/不是实际人数/);assert(!trafficRequests.at(-1).has('game'));assert(!trafficRequests.at(-1).has('device'));
  trafficMode='partial';await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#basic-traffic-report').textContent.includes('整期仍缺测'));assert.equal(await page.locator('#basic-traffic-report strong').first().innerText(),'缺测');
  trafficMode='error';await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#basic-traffic-report').textContent.includes('暂不可读取'));assert(!/1,076/.test(await page.locator('#basic-traffic-report').innerText()));trafficMode='available';await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#basic-traffic-report strong').textContent==='1,076');
  assert.match(await page.locator('#metrics').innerText(),/已授权行为访客/);
  assert.equal(await page.locator('#platform').isVisible(),false,'Do not offer a platform filter not carried by the current seasonal events');assert.equal(await page.locator('#open-activity').getAttribute('href'),'https://www.mmoexp.com/events/seasonal/index.html');assert.match(await page.locator('#activity option:checked').innerText(),/已上线/);
  assert.match(await page.locator('#report-title').innerText(),/万圣节/);assert.match(await page.locator('#activity-summary').innerText(),/5 条事件/);assert.match(await page.locator('#activity-summary').innerText(),/逐访客结账、付款回传未接入/);assert(!/\$0\.00/.test(await page.locator('#metrics').innerText()));assert.match(await page.locator('#seasonal-offer-report').innerText(),/Fixture Entropic Item/);assert.match(await page.locator('#seasonal-offer-report').innerText(),/神秘货架一/);assert.equal(await page.locator('#game-report article').count(),4);assert.equal(await page.locator('#template').isVisible(),false);
  await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('$307.25'));assert.match(await page.locator('#discount-revenue').innerText(),/HWAION15/);assert.match(await page.locator('#discount-revenue').innerText(),/退款保留原付款记录/);
  await page.selectOption('#game','891');assert.deepEqual(await page.locator('#metrics .metric strong').allTextContents(),['—','—','—','—']);await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#feedback').textContent.includes('查询结果时间'));assert.deepEqual(await page.locator('#metrics .metric strong').allTextContents(),['0','0','0','0'],'Confirmed empty results retain real zeros');assert.match(await page.locator('#insight').innerText(),/尚无正式事件/);assert(!/Fixture Entropic Item/.test(await page.locator('#seasonal-offer-report').innerText()));
  await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('$307.25'));assert.equal(revenueRequests.at(-1).get('game'),'891');assert.equal(revenueRequests.at(-1).get('refresh'),'1');
  await page.selectOption('#game','all');const trafficBeforeTest=trafficRequests.length;await page.selectOption('#mode','test');await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('查询结果时间'));assert.equal(trafficRequests.length,trafficBeforeTest,'test mode cannot report origin requests as test visitors');assert.match(await page.locator('#mode-notice').innerText(),/不代表正式经营/);assert(queries.some(q=>q.includes("environment = 'test'")));assert(queries.some(q=>q.includes("environment = 'production'")));assert.match(await page.locator('#discount-revenue').innerText(),/测试模式不查询/);assert(!/307\.25/.test(await page.locator('#discount-revenue').innerText()));
  await page.locator('#management summary').first().click();await page.locator('#show-planned').check();assert(await page.locator('#activity option').count()>2);
  await page.selectOption('#activity','fc27-season2');await page.selectOption('#platform','pc');await page.selectOption('#activity','mmoexp-seasonal');await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('查询结果时间'));assert.equal(await page.locator('#platform').inputValue(),'all');assert.equal(reportRequests.at(-1).searchParams.get('platform'),'all');assert.match(await page.locator('#metrics').innerText(),/已授权访问批次\s*1/,'A hidden stale platform must not turn a recorded visit into zero');
  await page.selectOption('#activity','fc27-matchday');await page.locator('#show-planned').uncheck();await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('查询结果时间'));assert.equal(await page.locator('#activity').inputValue(),'mmoexp-seasonal');assert.equal(await page.locator('#template').inputValue(),'commerce');assert.equal(reportRequests.at(-1).searchParams.get('activity'),'mmoexp-seasonal');assert(reportRequests.every(u=>u.searchParams.get('activity')),'No empty-activity query is sent after hiding drafts');assert.match(await page.locator('#metrics').innerText(),/已授权访问批次\s*1/);
  let viewports=0;for(const width of [1440,390])for(const theme of ['light','dark']){await page.setViewportSize({width,height:950});await page.evaluate(t=>document.documentElement.dataset.fsTheme=t,theme);assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'page overflow '+width);
   const heroText=await page.locator('.hero .eyebrow, .hero-side span').evaluateAll(nodes=>nodes.map(n=>getComputedStyle(n).color));
   assert(heroText.length && heroText.every(color=>color===(theme==='dark'?'rgb(15, 23, 42)':'rgb(255, 255, 255)')),'hero text contrast '+theme);
   assert(await page.evaluate(()=>{const r=id=>document.getElementById(id).getBoundingClientRect();return r('filters').top>=r('basic-traffic-report').bottom&&r('google-traffic-report').top>=r('filters').bottom;}),'Query form is between origin visits and Google in DOM and visual order');viewports++;}
  await page.setViewportSize({width:1440,height:1050});await page.evaluate(()=>{document.getElementById('management').open=false;window.scrollTo(0,0)});if(process.env.CAMPAIGN_OPERATOR_SCREENSHOT)await page.screenshot({path:process.env.CAMPAIGN_OPERATOR_SCREENSHOT,fullPage:true});
  await page.selectOption('#mode','live');await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('$307.25'));
  await page.route('**/analytics/api/report?**',r=>r.fulfill({status:502,json:{status:'error',message:'fixture query unavailable'}}));await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('fixture query unavailable'));assert.match(await page.locator('#metrics').innerText(),/—/);await page.waitForFunction(()=>document.querySelector('#basic-traffic-report strong').textContent==='1,076');await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('$307.25'));revenueFailed=true;await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('fixture revenue unavailable'));assert(!/307\.25/.test(await page.locator('#discount-revenue').innerText()));revenueFailed=false;
  await page.unroute('**/analytics/api/report?**');
  const couponRequests=[];let couponFailed=false;await page.route('**/analytics/api/coupon-usage?**',r=>{couponRequests.push(new URL(r.request().url()).searchParams);return r.fulfill(couponFailed?{status:502,json:{status:'unavailable',message:'活动券使用记录读取未完成，请稍后更新；未完成不记为零。'}}:{status:200,json:{status:'available',activity_id:'fc27-season2',coverage:{complete:true,orders_unmatched:1},coupon:{coupon_id:'1395',title:'FC27 Event 10% Coupon',issued_total:16,used_total:4},totals:{used_orders:3,paid_orders:2,refunded_orders:0,unpaid_orders:1,paid_usd_minor:17502,discount_usd_minor:1508,repurchase_orders:1,repurchase_usd_minor:2260,unique_buyers:2},daily:[{date:couponRequests.at(-1).get('from')==='2026-11-10'?'2026-11-10':'2026-11-16',used_orders:3,paid_orders:2,paid_usd_minor:17502}],conversion:{claim_to_use:0.25,paid_per_use:0.666667,issued_in_window:'not_available'},note:'fixture note'}});});
  await page.selectOption('#activity','fc27-season2');await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('FC三页合计用码付款')&&document.querySelector('#discount-revenue').textContent.includes('FCSCOUT10'));
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('已领取券 · 累计'));
  const couponText=await page.locator('#coupon-usage').innerText();for(const part of ['活动券使用与转化','ID 1395','25.0%','66.7%','$175.02','$15.08','用券后90天复购订单','2026-11-16','优惠码（保留）','两者合计','优惠码与优惠券互斥','1 笔订单在订单列表里未找到'])assert(couponText.includes(part),'coupon panel shows '+part);
  assert(couponRequests.length>=1&&couponRequests.every(p=>p.get('mode')==='live'&&p.get('activity')==='fc27-season2'&&!p.has('game')),'coupon read carries only activity, mode and window');
  assert((await page.locator('#discount-revenue').innerText()).includes('FCSCOUT10'),'the dedicated-code revenue stays');
  couponFailed=true;await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('不记为零'));assert(!(await page.locator('#coupon-usage').innerText()).includes('已领取券'),'a failed read never shows old or zero numbers');couponFailed=false;
  await page.selectOption('#activity','mmoexp-seasonal');await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.hidden===true);
  await page.selectOption('#activity','fc27-season2');await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('FC三页合计用码付款'));
  assert.equal(await page.locator('#activity option[value="fc27-season2"]').count(),1);
  assert.match(await page.locator('#metrics .metric').nth(2).innerText(),/订单走势见每日付款订单/);assert(!/付款待接入|待接入/.test(await page.locator('#funnel, #channels, #trend').allTextContents().then(values=>values.join(' '))));assert(!/服务端尚未接入/.test(await page.locator('#metrics .metric').nth(2).innerText()));assert.match(await page.locator('body').innerText(),/实际销量以活动付款订单明细为准/);assert(!/代做实际销量必须等待订单明细接入/.test(await page.locator('body').innerText()));
  assert.equal(await page.locator('#activity option[value="fc27-weekly"],#activity option[value="fc27-trio"],#activity option[value="fc27-sbc"]').count(),0,'Three pages use one aggregate query option');
  assert.equal(revenueRequests.at(-1).get('activity'),'fc27-season2');
  assert.equal((await page.locator('#metrics .metric strong').allTextContents())[2],'—');
  assert.match(await page.locator('#insight').innerText(),/不把点击、加购当作销量/);
  await page.selectOption('#activity','mmoexp-seasonal');await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('HWAION15'));
  const snapshots=[];let snapshotRevenue={paidOrders:2,paidUsdMinor:30725,refundedOrders:0,daily:[{date:'2026-11-10',paid_orders:2}],completed:{orders:1,usd_minor:15300,unknown_orders:1}};const fcReport=require('../analytics/funnel-core.cjs').summarize([],{activity:'fc27-season2',template:'commerce'});
  await page.route('**/analytics/api/statistics-snapshot?**',r=>{const q=new URL(r.request().url()).searchParams;snapshots.push(q);return r.fulfill({json:{activityId:'fc27-season2',window:{from:'2026-11-10',to:'2026-11-10'},nextScheduledAt:null,sources:{behavior:{lastSuccess:{at:generatedAt,summary:{report:fcReport}}},revenue:{lastSuccess:snapshotRevenue?{at:generatedAt,summary:snapshotRevenue}:null}}}});});
  const heavyBefore=reportRequests.length+revenueRequests.length+trafficRequests.length;
  for(const alias of ['fc27-trio','fc27-weekly','fc27-sbc','fc27-season2']){await page.goto(base+'analytics/?activity='+alias+'&mode=live');await page.waitForFunction(()=>document.querySelector('#feedback').textContent.includes('FC27三页统一快照'));assert.equal(await page.locator('#activity').inputValue(),'fc27-season2');assert.equal(snapshots.at(-1).get('activity'),'fc27-season2');assert.equal((await page.locator('#metrics .metric strong').allTextContents())[3],'$307.25');}
  assert.match(await page.locator('#discount-revenue').innerText(),/已完成订单 1 单 · \$153\.00 · 1 单状态待核/);
  await page.waitForFunction(()=>document.querySelector('#fc-payment-trend .day b')?.textContent==='4');
  assert.match(await page.locator('#fc-payment-trend').innerText(),/优惠码 2[\s\S]*优惠券 2/);
  const beforeEarlyTick=snapshots.length;await page.evaluate(()=>window.__operatorCheck());await page.waitForTimeout(30);assert.equal(snapshots.length,beforeEarlyTick,'FC skips the original one-minute tick until ten minutes have elapsed');
  await page.evaluate(()=>window.__operatorAdvance());await page.waitForFunction(()=>document.querySelector('#feedback').textContent.includes('FC27三页统一快照'));assert.equal(reportRequests.length+revenueRequests.length+trafficRequests.length,heavyBefore,'Alias entry and automatic snapshot reads never recollect sources');
  assert.match(await page.locator('#discount-revenue').innerText(),/付款订单行暂不可用/);assert(!/正在读取已付款订单/.test(await page.locator('#discount-revenue').innerText()));
  snapshotRevenue.product_sales={status:'partial',rows_truncated:true,total_products:51,coverage:{complete:false,eligible_paid_orders:2,covered_paid_orders:1},rows:[{product_id:'verified1',title:'<img src=x onerror=alert(1)> Player',platform:'PC',paid_orders:1,quantity:'2',unit:'item',refunded_orders:0,refunded_quantity:null}]};await page.evaluate(()=>window.__operatorAdvance());await page.waitForFunction(()=>document.querySelector('#discount-revenue').textContent.includes('仅部分付款订单'));assert.equal(await page.locator('#discount-revenue img').count(),0,'Product titles are escaped');assert.match(await page.locator('#discount-revenue').innerText(),/2 item/);assert.match(await page.locator('#discount-revenue').innerText(),/1 \/ 2/);assert.match(await page.locator('#discount-revenue').innerText(),/退款订单购买数量/);assert.match(await page.locator('#discount-revenue').innerText(),/非实际退货或退款件数/);assert.match(await page.locator('#discount-revenue').innerText(),/显示前 1 \/ 共 51 个商品/);assert.match(await page.locator('#discount-revenue').innerText(),/未展示的商品不代表无销量/);
  for(const width of [1440,390])for(const theme of ['light','dark']){await page.setViewportSize({width,height:950});await page.evaluate(t=>document.documentElement.dataset.fsTheme=t,theme);assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'FC sales table overflow '+width);if(process.env.CAMPAIGN_FC_SCREENSHOT_DIR)await page.screenshot({path:path.join(process.env.CAMPAIGN_FC_SCREENSHOT_DIR,'fc-sales-'+width+'-'+theme+'.png'),fullPage:true});}
  snapshotRevenue={paidOrders:0,paidUsdMinor:0,refundedOrders:0,product_sales:{status:'available',coverage:{complete:true,eligible_paid_orders:0,covered_paid_orders:0},rows:[]}};await page.evaluate(()=>window.__operatorAdvance());await page.waitForFunction(()=>document.querySelector('#metrics').lastElementChild.querySelector('strong').textContent==='$0.00');
  assert.match(await page.locator('#discount-revenue').innerText(),/活动商品销量为 0/);
  snapshotRevenue=null;await page.evaluate(()=>window.__operatorAdvance());await page.waitForFunction(()=>document.querySelector('#metrics').lastElementChild.querySelector('strong').textContent==='—');assert.match(await page.locator('#discount-revenue').innerText(),/未记为零/);
  await page.locator('#filters button[type=submit]').click();await page.waitForFunction(()=>document.querySelector('#metrics').lastElementChild.querySelector('strong').textContent==='$307.25');assert.equal(revenueRequests.at(-1).get('refresh'),'1');assert.equal(revenueRequests.at(-1).get('activity'),'fc27-season2');assert.equal(trafficRequests.at(-1).get('activity'),'fc27-season2','FC manual refresh must not read Halloween origin traffic');await page.waitForFunction(()=>document.querySelector('#basic-traffic-report .metric strong').textContent==='92');assert.equal(await page.locator('#statistics-scope').inputValue(),'custom','Explicit refresh uses current-window sources rather than old scheduled snapshot');
  await page.goto(base+'analytics/?activity=fc27-season2&from=2026-11-11&to=2026-11-10');
  await page.waitForFunction(()=>document.querySelector('#fc-payment-trend .day b')?.textContent==='4');
  assert.deepEqual(await page.locator('#fc-payment-trend .day b').allTextContents(),['4','0']);
  assert.equal(await page.locator('#from').inputValue(),'2026-11-10');
  couponFailed=true;await page.locator('#filters button[type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#fc-payment-trend')?.textContent.includes('优惠券缺测'));
  assert.deepEqual(await page.locator('#fc-payment-trend .day b').allTextContents(),['2','0']);
  couponFailed=false;
  await page.unroute('**/analytics/api/statistics-snapshot?**');await page.goto(base+'analytics/?activity=mmoexp-seasonal&scope=custom');await page.waitForFunction(()=>document.querySelector('#feedback').textContent.includes('查询结果时间'));
  let deniedReads=0;await page.route('**/analytics/api/report?**',r=>{deniedReads++;return r.fulfill({status:403,json:{status:'error',message:'fixture access denied'}});});await page.selectOption('#mode','live');await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('fixture access denied'));await page.evaluate(()=>window.__operatorCheck());await page.waitForTimeout(50);assert.equal(deniedReads,1,'Permission failures stop automatic polling');
  await page.unroute('**/analytics/api/report?**');
  let carnivalStarted=false,carnivalCoupons=0,carnivalMode='ok',releaseCarnival;
  await page.route('**/analytics/api/statistics-snapshot?**',r=>{
   if(new URL(r.request().url()).searchParams.get('activity')!=='mmoexp-carnival')return r.fallback();
   const context={activityId:'mmoexp-carnival',startsAt:'2026-11-19T05:00:00Z',endsAt:'2026-12-02T05:00:00Z'};
   return r.fulfill({json:{activityId:context.activityId,context,status:carnivalStarted?'available':'not_started',
    window:{from:'2026-11-19',to:'2026-11-19'},nextScheduledAt:'2026-11-19T08:00:00Z',
    sources:carnivalStarted?{behavior:{lastSuccess:{at:'2026-11-19T08:00:00Z',summary:{report:{carnival:{
     steps:{visits:2,mysteryDraw:1},actions:{mystery:{mystery_draw:1}}}}}}}}:{}}});
  });
  await page.route('**/analytics/api/coupon-usage?**',r=>{
   if(new URL(r.request().url()).searchParams.get('activity')!=='mmoexp-carnival')return r.fallback();
   carnivalCoupons++;
   if(carnivalMode==='hold')return new Promise(resolve=>{releaseCarnival=()=>resolve(r.fulfill({status:502,json:{status:'unavailable',message:'模拟券源失败'}}));});
   if(carnivalMode==='denied')return r.fulfill({status:403,contentType:'text/html',body:'forbidden'});if(carnivalMode==='error')return r.fulfill({status:502,json:{status:'unavailable',message:'模拟券源失败'}});
   const modules=['home','mystery','blackFriday','capsule'].map(module=>({module,issued_total:1,used_total:1,
    used_orders:1,paid_orders:1,refunded_orders:0,paid_usd_minor:100,discount_usd_minor:20}));
   const games=[{game_id:'1327',game_name:'FC 27',used_orders:3,paid_orders:3,refunded_orders:0,paid_usd_minor:300,discount_usd_minor:60},
    {game_id:null,game_name:null,used_orders:1,paid_orders:1,refunded_orders:0,paid_usd_minor:100,discount_usd_minor:20}];
   return r.fulfill({json:{status:'available',activity_id:'mmoexp-carnival',generated_at:'2026-11-19T07:35:00Z',coverage:{complete:true,orders_unmatched:1},modules,games}});
  });
  await page.addInitScript(()=>{Date.now=()=>Date.parse('2026-11-18T08:00:00Z');});
  await page.route('**/analytics/api/discount-revenue?**',r=>{
   if(new URL(r.request().url()).searchParams.get('activity')!=='mmoexp-carnival')return r.fallback();
   return r.fulfill({json:{status:'available',activity_id:'mmoexp-carnival',coverage:{complete:true,orders_unmatched:1},
    totals:{paid_orders:2,refunded_orders:0,paid_usd_minor:1000},codes:[],paid_currencies:[],generated_at:'2026-11-19T08:00:00Z'}});
  });
  const beforeCarnivalGoogle=googleRequests.length;
  await page.goto(base+'analytics/');
  await page.waitForFunction(()=>document.querySelector('#statistics-schedule')?.textContent.includes('活动尚未开始'));
  assert.equal(await page.locator('#activity').inputValue(),'mmoexp-carnival');
  assert.equal(await page.locator('#activity option:checked').innerText(),'狂欢盛典 2026');
  assert.equal(await page.locator('#funnel .step').count(),0);
  assert.equal(carnivalCoupons,0);
  assert.equal(await page.locator('#game-filter').isVisible(),false);
  assert.equal(await page.locator('#platform').isVisible(),false);
  assert.equal(await page.locator('#discount-revenue').isVisible(),false);
  assert.match(await page.locator('#google-traffic-report').innerText(),/狂欢盛典页面流量/);
  assert.equal(googleRequests.length,beforeCarnivalGoogle,'Opening the default activity does not collect Google automatically');
  carnivalStarted=true;
  await page.evaluate(()=>{Date.now=()=>Date.parse('2026-11-19T08:00:00Z');window.__operatorCheck();});
  await page.waitForFunction(()=>document.querySelectorAll('#funnel .step').length===2);
  await page.waitForFunction(()=>document.querySelectorAll('#coupon-usage tbody tr').length===6);
  await page.waitForFunction(()=>document.querySelector('#discount-revenue')?.textContent.includes('未关联到订单的用券记录 1 条'));
  assert.equal(await page.locator('#discount-revenue').isVisible(),true);
  const gameTable=page.getByRole('region',{name:'活动券使用 · 游戏'});
  assert.match(await gameTable.innerText(),/FC 27\s+3\s+3\s+0\s+\$3\.00/);
  assert.match(await gameTable.innerText(),/游戏待归类/);
  await page.locator('#google-source').selectOption('ga4');
  await page.locator('#google-load').click();
  await page.waitForFunction(()=>document.querySelector('#google-result')?.textContent.includes('自然搜索入口会话4'));
  assert.equal(googleRequests.at(-1).get('activity'),'mmoexp-carnival');
  assert.equal(googleRequests.at(-1).get('from'),'2026-11-19');
  assert.deepEqual(await page.locator('#funnel .step strong').allTextContents(),['2','1']);
  assert.match(await page.locator('#channels').innerText(),/神秘商店/);
  assert.equal(carnivalCoupons,1);
  const originalCoupon=await page.locator('#coupon-usage').innerText();
  assert.match(originalCoupon,/更新时间.*15:35:00/);
  carnivalMode='hold';releaseCarnival=null;await page.evaluate(()=>window.__operatorCheck());
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('正在更新；保留同一范围上次成功结果'));
  while(!releaseCarnival)await new Promise(resolve=>setTimeout(resolve,10));
  releaseCarnival();await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('更新失败'));
  assert.match(await page.locator('#coupon-usage').innerText(),/FC 27.*15:35:00/s);
  carnivalMode='hold';releaseCarnival=null;await page.selectOption('#statistics-scope','yesterday');
  while(!releaseCarnival)await new Promise(resolve=>setTimeout(resolve,10));
  assert.doesNotMatch(await page.locator('#coupon-usage').innerText(),/FC 27|15:35:00/);
  releaseCarnival();await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('模拟券源失败'));
  carnivalMode='ok';await page.selectOption('#statistics-scope','today');
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('FC 27'));
  carnivalMode='hold';releaseCarnival=null;await page.locator('#filters button[type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('正在更新；保留同一范围上次成功结果'));
  assert.match(await page.locator('#coupon-usage').innerText(),/FC 27/);
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('15:35:00'));
  while(!releaseCarnival)await new Promise(resolve=>setTimeout(resolve,10));
  releaseCarnival();await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('更新失败'));
  assert.match(await page.locator('#coupon-usage').innerText(),/FC 27/);
  assert.match(await page.locator('#coupon-usage').innerText(),/15:35:00/);
  carnivalMode='error';await page.locator('#to').fill('2026-11-20');await page.locator('#filters button[type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('模拟券源失败'));
  assert.doesNotMatch(await page.locator('#coupon-usage').innerText(),/FC 27|15:35:00/);
  await page.locator('#to').fill('2026-11-19');carnivalMode='ok';await page.locator('#filters button[type=submit]').click();
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('FC 27'));
  await page.selectOption('#activity','mmoexp-seasonal');
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.hidden===true);
  await page.selectOption('#activity','mmoexp-carnival');
  await page.waitForFunction(()=>document.querySelector('#coupon-usage')?.textContent.includes('FC 27'));
  carnivalMode='denied';await page.locator('#filters button[type=submit]').click();
  await page.waitForFunction(()=>!document.querySelector('#coupon-usage')?.textContent.includes('FC 27'));
  assert.doesNotMatch(await page.locator('#coupon-usage').innerText(),/FC 27|15:35:00/);
  for(const width of [1440,390])for(const theme of ['light','dark']){
   await page.setViewportSize({width,height:950});
   await page.evaluate(t=>document.documentElement.dataset.fsTheme=t,theme);
   assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Carnival view overflow '+width);
  }
  state.registry=state.registry.map(a=>({...a,status:'draft'}));fs.writeFileSync(path.join(dir,'state.json'),JSON.stringify(state));const beforeEmpty=reportRequests.length;await page.reload();await page.waitForFunction(()=>document.getElementById('feedback').textContent.includes('暂无可查询的已上线活动'));assert.equal(reportRequests.length,beforeEmpty,'No API call is made when there is no eligible published activity');
  assert.deepEqual(errors,[]);console.log('PASS operator dashboard: default published activity, production/test separation, readable names, game filter, empty/error states, Carnival blank/sparse/module states, viewport/theme cases; isolated fixtures only');
 }finally{await browser.close();await new Promise(r=>server.close(r));global.fetch=real;fs.rmSync(dir,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exit(1)});
