function fsPeriodPolicy(){
 const day=(now=Date.now())=>new Date(now+8*3600000).toISOString().slice(0,10);
 const shift=(d,n)=>new Date(Date.parse(d+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
 const selection=(mode,custom,min,max,anchor=day())=>custom?{...custom,grain:'day'}:mode==='today'?{start:anchor,end:anchor,grain:'day'}:mode==='yesterday'?{start:shift(anchor,-1),end:shift(anchor,-1),grain:'day'}:+mode>0?{start:shift(anchor,-Number(mode)),end:shift(anchor,-1),grain:'day'}:{start:min,end:max<anchor?max:shift(anchor,-1),grain:'day'};
 const active=(s,now=Date.now())=>!!s?.end&&s.end.slice(0,10)>=day(now);
 return {day,shift,selection,active,ttl:(s,now=Date.now())=>active(s,now)?600:604800};
}
export function mount(scope){
const {window,document,fetch,URL,setTimeout,setInterval,clearTimeout,clearInterval,requestAnimationFrame,cancelAnimationFrame,MutationObserver,ResizeObserver,addEventListener,matchMedia}=scope;
const globalThis=window;
let fcPermissionDenied=false;
let fcDetailState={key:'',data:null,error:'',tab:scope.seed?.fc_tab||'overview'};
// User-approved 2026-10-09: Admin main-site values; labelled Order supplements and estimated profit.
function fsProcurementProjection(data, selection) {
 if(data?.status!=='available'||data.actualContract!=='same-order-actual-profit-v1'||data.currency!=='CNY'||data.revenueBasis!=='admin_order_cny'||data.sources?.orders?.status!=='complete'||data.period?.start!==selection.start||data.period?.end!==selection.end||!['profile','grain','rs_site','rs_category','rs_server','profit_site'].every(k=>(selection[k]??null)===(data.selection?.[k]??null)))throw Error('逐单毛利来源或筛选范围不一致');
 const metric=m=>{
  if(!m||!['orders','completedOrders','coveredOrders','missingCostOrders','legacyRevenueOrders','pendingOrders'].every(k=>Number.isSafeInteger(m[k])&&m[k]>=0)||m.coveredOrders+m.missingCostOrders!==m.completedOrders||m.completedOrders+m.pendingOrders!==m.orders||m.legacyRevenueOrders)throw Error('逐单毛利覆盖合同错误');
  if(m.coveredOrders&&(!['saleCny','costCny','profitCny'].every(k=>Number.isFinite(m[k]))||m.saleCny<0||m.costCny<0||Math.abs(m.saleCny-m.costCny-m.profitCny)>0.011||(m.saleCny? !Number.isFinite(m.margin)||Math.abs(m.profitCny/m.saleCny-m.margin)>0.000001:m.margin!==null)))throw Error('逐单毛利金额合同错误');
  if(!m.coveredOrders&&['saleCny','costCny','profitCny'].some(k=>m.orders===0?m[k]!==0:m[k]!==null))throw Error('缺成本不得推算金额');
  return {...m,profitCny:m.coveredOrders?m.profitCny:m.orders===0?0:null,margin:m.coveredOrders?m.margin:null};
 };
 const total=metric(data.denominator),days=data.trend;
 const dayStart=Date.parse(selection.start.slice(0,10)),dayEnd=Date.parse(selection.end.slice(0,10));
 if(!Array.isArray(days)||days.length!==(dayEnd-dayStart)/86400000+1||days.some((d,i)=>d.key!==new Date(dayStart+i*86400000).toISOString().slice(0,10)))throw Error('逐日毛利覆盖不完整');
 if(!Array.isArray(days)||!days.length||new Set(days.map(d=>d.key)).size!==days.length||days.some(d=>!/^\d{4}-\d{2}-\d{2}$/.test(d.key)||d.key<selection.start.slice(0,10)||d.key>selection.end.slice(0,10)))throw Error('逐日毛利日期合同错误');
 const daily=days.map(d=>({...metric(d),day:d.key}));
 for(const k of ['orders','completedOrders','coveredOrders','missingCostOrders','pendingOrders','saleCny','costCny','profitCny'])if(Math.abs(daily.reduce((n,d)=>n+(d[k]??0),0)-(total[k]??0))>0.011)throw Error('区间与逐日毛利不一致');
 return {...total,daily,capturedAt:data.sources.orders.generatedAt||data.generatedAt,costCapturedAt:data.sources?.cost?.generatedAt||null,refreshing:!!data.refreshing,stale:!!data.stale,costError:!!data.costError,sourceError:!!data.sourceError};
}
let procurementRead=null,procurementForce=false;
function fsProcurementQuery(profile,all,selection){
 if(!profile?.key||!selection.start||!selection.end)return null;
 if(profile.key==='FC27'&&Object.entries(fcFilters).some(([key,value])=>value!==(key==='site_group'?(all?'all':'main'):'all')))return null;
 return {mode:'actual-profit',profile:profile.key,start:selection.start,end:selection.end,grain:selection.grain||'day',...(profile.key==='RS'?rsChecked(selection):{profit_site:all?'all':'main',profit_category:'-1'})};
}
function fsActualMetrics(profile,all=false){
 const q=fsProcurementQuery(profile,all,currentSelection()),state=q&&procurementRead?.id===JSON.stringify([profile.key,q])?procurementRead:null,m=state?.data;
 const scopeLabel='Admin同订单人民币收入 − Order实际采购成本；付款时间；已核完成单；非净利润';
 const make=(value,status)=>({value:value??null,status:status||(value==null?'not_provided':'available'),source:'Admin / Order逐单核对',scope:scopeLabel,stale:!!m?.stale,pendingPhase:state?.phase||'not_provided'});
 return {profitCny:make(m?.profitCny),profitMarginPct:make(m?.margin==null?null:m.margin*100,m&&m.profitCny!==null&&m.saleCny===0?'not_applicable':null),coveredOrders:make(m?m.coveredOrders+'/'+m.completedOrders+(m.completedOrders?' · '+(m.coveredOrders/m.completedOrders*100).toFixed(1)+'%':''):null),missingCostOrders:make(m?.missingCostOrders),pendingOrders:make(m?.pendingOrders)};
}
function fsProcurementNote(state){
 if(!state?.data)return state?.phase==='denied'?'逐单成本来源无权访问；毛利暂不可用，未填零。':state?.phase==='failed'?'逐单采购毛利读取失败；可用更新视图重试，未填零。':'正在复用原日归档核对逐单收入和实际成本…';
 const m=state.data;
 return '实际成本口径：已付且未退款。已完成覆盖 '+m.coveredOrders+'/'+m.completedOrders+' 单；'+(m.missingCostOrders?'收入或成本待补 '+m.missingCostOrders+' 单；':'')+'未完成 '+m.pendingOrders+' 单暂不核利润。'+(m.coveredOrders?'覆盖单收入 ¥'+m.saleCny+'；实际成本 ¥'+m.costCny+'。':m.orders?'暂无可核完成单。':'本期无经营订单。')+'Admin订单读取 '+m.capturedAt+'；成本读取 '+(m.costCapturedAt||'见原逐单回执')+(state.phase==='failed'?'；本次补核等待未完成，保留已核值，可更新视图重试':m.refreshing?'；原来源正在补核':m.costError?'；成本补核失败，保留已核值':m.stale?'；保留来源读取时点':'')+'。';
}
let procurementTimer;
function fsClearProcurement(force=false){clearTimeout(procurementTimer);procurementRead?.abort.abort();procurementRead=null;procurementForce=force;}
function fsRefreshProcurement(force=false){clearTimeout(procurementTimer);procurementRead?.abort.abort();if(procurementRead){procurementRead.loading=false;procurementRead.expiresAt=0;}procurementForce=force;}
function fsEnsureProcurement(profile,all=false){
 const selection=currentSelection(),query=fsProcurementQuery(profile,all,selection);
 if(!query){fsClearProcurement();return null;}
 const id=JSON.stringify([profile.key,query]),now=Date.now();
 if(procurementRead?.id===id&&(procurementRead.loading||now<procurementRead.expiresAt))return procurementRead;
 const previous=procurementRead?.id===id?procurementRead.data:null;
 procurementRead?.abort.abort();
 const abort=new AbortController(),state={id,abort,loading:true,phase:'reading',data:previous,expiresAt:now+600000};procurementRead=state;
 const force=procurementForce;procurementForce=false;
 (async()=>{
  let timer;
  try{
   timer=setTimeout(()=>abort.abort(),600000);
   const params=new URLSearchParams(query);if(force)params.set('refresh','1');
   while(!abort.signal.aborted){
    const response=await fetch('/dashboard/channel-effects/data.json?'+params,{credentials:'same-origin',cache:'no-store',redirect:'error',signal:abort.signal});
    if(procurementRead!==state||abort.signal.aborted)return;
    if(response.status===401||response.status===403){state.data=null;state.phase='denied';return;}
    const data=await response.json();
    if(procurementRead!==state||abort.signal.aborted)return;
    if(response.status!==429)params.delete('refresh');
    if(response.status===202||response.status===429){await fcWait(3000,abort.signal);continue;}
    if(!response.ok)throw Error('逐单采购毛利读取失败');
    state.data=fsProcurementProjection(data,query);state.phase='available';
    kpiCards();renderProfit();fcDetailShow();
    if(!data.refreshing)return;
    await fcWait(5000,abort.signal);
   }
  }catch(error){if(procurementRead===state){state.phase='failed';state.error=error.message;}}
  finally{
   clearTimeout(timer);state.loading=false;
   if(procurementRead===state&&!scope.signal.aborted){
     state.expiresAt=Date.now()+(state.phase==='failed'||state.data?.costError||state.data?.sourceError?30000:600000);
     clearTimeout(procurementTimer);procurementTimer=setTimeout(()=>{if(!document.hidden&&!scope.signal.aborted){fsRefreshProcurement();kpiCards();}},state.expiresAt-Date.now()+50);
     kpiCards();renderProfit();fcDetailShow();
    }
  }
 })();
 return state;
}
scope.signal.addEventListener('abort',()=>fsClearProcurement(),{once:true});
window.addEventListener('fs-exact-permission-denied',()=>fsClearProcurement(),{signal:scope.signal});

const rsOptions={rs_site:[['all','全部网站'],['rsorders','RSOrders'],['rsmalls','RSMalls'],['rsfast','RSFast'],['mmoexp','MMOEXP']],rs_server:[['all','全部区服'],['rs3','Runescape 3'],['oldschool','Old School']],rs_category:[['all','全部类目'],['currency','货币'],['package','代练包'],['items','物品']]};
let rsFilters=rsChecked(scope.seed||{}),rsMoreOpen=false;
function rsChecked(values){return Object.fromEntries(Object.entries(rsOptions).map(([key,options])=>{const value=values['b_'+key]??values[key];return [key,options.some(([v])=>v===value)?value:'all'];}));}
function rsScope(values=rsFilters){return Object.entries(rsOptions).map(([key,options])=>options.find(([v])=>v===values[key])?.[1]||'全部').join(' · ');}
function rsSelection(key,s){return key==='RS'?{...s,...rsFilters}:s;}
function rsSame(a,b){return Object.keys(rsOptions).every(key=>(a?.[key]||'all')===(b?.[key]||'all'));}
let rsBacklogState=null,rsBacklogTimer;
scope.signal.addEventListener('abort',()=>{clearTimeout(rsBacklogTimer);rsBacklogState?.abort.abort();},{once:true});
function rsBacklogDraw(){
 let box=document.getElementById('rs-current-backlog');if(!box){box=document.createElement('details');box.id='rs-current-backlog';box.className='source-details';box.innerHTML='<summary></summary><p class="fsi-note"></p>';document.getElementById('supplement-insights')?.after(box);}
 box.hidden=KEY!=='RS';if(box.hidden)return;
 const state=rsBacklogState,data=state?.data;
 const count=key=>data?.metrics[key]?.status==='available'?data.metrics[key].value.toLocaleString('en-US'):state?.loading?'读取中':'暂不可用';
 fcSetText(box.querySelector('summary'),'当前积压 · 问题单 '+count('issues')+' · 待支付 '+count('unpaid'));
 fcSetText(box.querySelector('p'),'跟随网站、类目和区服；不按所选支付日期截断。问题单为后台“问题订单”；待支付只统计经明细核实的未付款订单，已付款未完成单不计入。'+(data?'读取 '+new Date(data.asOf).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})+' 北京时间。':'')+(state?.loading?'刷新中。':state?.phase==='denied'?'当前账号无权读取。':state?.phase==='failed'?'本次读取失败，可点更新视图重试。':data?.metrics.unpaid.status==='unavailable'?'待支付来源的筛选与返回状态不符，暂不展示未经核实的数量。':''));
}
function rsBacklogSync(force=false){
 if(exactPermissionDenied()){clearTimeout(rsBacklogTimer);rsBacklogState?.abort.abort();if(rsBacklogState){rsBacklogState.data=null;rsBacklogState.loading=false;rsBacklogState.phase='denied';}rsBacklogDraw();return;}
 if(KEY!=='RS'){clearTimeout(rsBacklogTimer);rsBacklogState?.abort.abort();if(rsBacklogState)rsBacklogState.loading=false;const box=document.getElementById('rs-current-backlog');if(box)box.hidden=true;return;}
 const selected={...rsFilters},id=JSON.stringify(selected),old=rsBacklogState;
 if(!force&&old?.id===id&&(old.loading||Date.now()<old.expiresAt)){rsBacklogDraw();return;}
 clearTimeout(rsBacklogTimer);old?.abort.abort();
 const abort=new AbortController(),state={id,abort,loading:true,data:old?.id===id?old.data:null,expiresAt:Infinity};rsBacklogState=state;rsBacklogDraw();
 (async()=>{let timer;try{
  timer=setTimeout(()=>abort.abort(),120000);
  const params=new URLSearchParams({mode:'rs-backlog',profile:'RS',...selected});if(force)params.set('refresh','true');
  while(!abort.signal.aborted){
   const response=await fetch('/dashboard/fs-home/range.json?'+params,{credentials:'same-origin',cache:'no-store',redirect:'error',signal:abort.signal});
   if(rsBacklogState!==state||abort.signal.aborted)return;
   if(response.status===401||response.status===403){state.data=null;state.phase='denied';return;}
   if(response.status!==429)params.delete('refresh');
   if(response.status===202||response.status===429){await fcWait(3000,abort.signal);continue;}
   if(!response.ok)throw Error('rs_backlog_read_failed');const value=await response.json();
   if(value.contractId!=='rs-current-backlog-v1'||value.basis!=='current_no_payment_date_filter'||!rsSame(value.selection,selected)||!Number.isFinite(Date.parse(value.asOf))||!['issues','unpaid'].every(k=>value.metrics?.[k]?.status==='available'?Number.isSafeInteger(value.metrics[k].value)&&value.metrics[k].value>=0:value.metrics?.[k]?.status==='unavailable'&&value.metrics[k].value===null))throw Error('rs_backlog_contract');
   state.data=value;state.phase=value.refreshError?'failed':'available';rsBacklogDraw();if(!value.refreshing)return;await fcWait(3000,abort.signal);
  }
 }catch(e){if(rsBacklogState===state)state.phase='failed';}
 finally{clearTimeout(timer);state.loading=false;if(rsBacklogState===state&&!scope.signal.aborted){state.expiresAt=Date.now()+(state.phase==='failed'?30000:300000);rsBacklogDraw();rsBacklogTimer=setTimeout(()=>{if(!document.hidden&&!scope.signal.aborted)rsBacklogSync();},state.expiresAt-Date.now()+50);}}
 })();
}

function rsPositionMore(more){
 if(!more?.open)return;const panel=more.querySelector('.fc-more');panel.style.left='0';panel.style.right='auto';
 const rect=panel.getBoundingClientRect();panel.style.left=Math.max(12-rect.left,Math.min(0,window.innerWidth-12-rect.right))+'px';
}
addEventListener('resize',()=>rsPositionMore(document.querySelector('#rs-filters details[open]')),{signal:scope.signal});
function rsRenderFilters(){
 let box=document.getElementById('rs-filters');if(!box){box=document.createElement('div');box.id='rs-filters';box.className='toolbar';box.style.flexBasis='100%';box.setAttribute('role','group');box.setAttribute('aria-label','RS 分析范围');document.getElementById('rangeBar').after(box);}
 box.hidden=KEY!=='RS';if(box.hidden)return;
 box.replaceChildren();
 const more=document.createElement('details'),summary=document.createElement('summary'),panel=document.createElement('div');more.className='fc-more-filters';panel.className='fc-more';panel.style.width='min(260px, calc(100vw - 24px))';summary.textContent='更多筛选'+(rsFilters.rs_server!=='all'?' · '+rsOptions.rs_server.find(([v])=>v===rsFilters.rs_server)[1]:'');more.append(summary,panel);more.open=rsMoreOpen;more.ontoggle=()=>{rsMoreOpen=more.open;rsPositionMore(more);};more.addEventListener('keydown',e=>{if(e.key==='Escape'){more.open=false;summary.focus();}});
 for(const [key,title] of [['rs_category','商品类目'],['rs_server','游戏区服']]){
  const options=rsOptions[key],label=document.createElement('label');label.className='scope-select';label.style.whiteSpace='nowrap';label.textContent=title+' ';
  const select=document.createElement('select');select.name=key;select.id=key;if(key==='rs_server'){label.style.display='grid';label.style.gap='6px';select.style.width='100%';select.style.minWidth='0';select.style.maxWidth='100%';}
  for(const [value,title] of options){const option=document.createElement('option');option.value=value;option.textContent=title;select.append(option);}select.value=rsFilters[key];label.htmlFor=key;label.append(select);(key==='rs_server'?panel:box).append(label);
  select.onchange=()=>{rsFilters={...rsFilters,[key]:select.value};window.FSExactRange.force();workspaceClearRanges();renderAll();workspaceSync();document.getElementById(key)?.focus();};
 }box.append(more);
 const note=document.createElement('span');note.className='hint';note.style.flexBasis='100%';note.textContent='卡片、销售趋势、国家、支付方式和设备使用同一筛选；参考指标逐项标注范围。';box.append(note);
}
function rsProjection(profile){
 const admin=profile?.supplement,order=profile?.primary,selection=admin?.rsSelection||rsFilters,scopeLabel=admin?.scopeLabel||rsScope(selection),metrics={};
 const same=admin?.period?.start===order?.period?.start&&admin?.period?.end===order?.period?.end;
 for(const key of ['orders','revenueUsd','newCustomers','payingCustomers','newCustomerRevenueUsd','repeatRatePct','newCustomerSharePct','pureSalesUsd','refundAmountUsd','refundOrders','fulfillmentRatePct','paymentSuccessRatePct','averageOrderUsd','averageCustomerUsd','minOrderAmountUsd','maxOrderAmountUsd']){
  const a=admin?.status==='available'?admin.metrics?.[key]:null,o=same&&order?.status==='available'?order.metrics?.[key]:null;
  const valid=v=>v?.status==='available'&&typeof v.value==='number'&&Number.isFinite(v.value);
  metrics[key]=valid(a)?{...a,source:a.source==='Admin订单明细'?a.source:'Admin',scope:a.scope||scopeLabel}:valid(o)?{...o,source:'Order',scope:order.scopeLabel||'Order 全部网站参考'}:{value:null,status:'not_provided',source:'Admin / Order',scope:scopeLabel,pendingPhase:order?.readPhase||'not_provided'};
 }
 Object.assign(metrics,shippingMetrics(profile,true));
 metrics.averageOrderUsd=fsPaidOrderAverage(metrics);
 return {metrics,period:admin?.period||profile?.period,adminCapturedAt:admin?.capturedAt,orderCapturedAt:order?.capturedAt,onlyMain:true,site:scopeLabel,policy:'rs-three-dimensions-v1'};
}
function rsShippingDays(history,start,end){
 const rows=new Map((history.daily||[]).filter(r=>r.profileKey==='RS'&&r.sourceContract==='order-shipping-rs-v1'&&r.currency==='CNY'&&r.scope?.sites===(rsFilters.rs_site==='all'?'all-websites':'www.'+rsFilters.rs_site+'.com')&&r.scope.orderProductType===({all:'-1',currency:'1',package:'4',items:'2'})[rsFilters.rs_category]&&r.scope.orderGameId==='506'&&r.scope.orderStatus==='-1'&&r.scope.orderAreaId===({all:'0',rs3:'12370',oldschool:'12368'})[rsFilters.rs_server]).map(r=>[r.date,r]));
 const out=[],a=Date.parse(start+'T00:00:00Z'),b=Date.parse(end+'T00:00:00Z');if(!Number.isFinite(a)||!Number.isFinite(b)||b<a||b-a>366*86400000)return [];
 for(let ts=a;ts<=b;ts+=86400000){const day=new Date(ts).toISOString().slice(0,10),r=rows.get(day);out.push({day,rate:r?.profitMarginPct??null,orders:r?.orders??null,sales:r?.salesCny??null,profit:r?.profitCny??null,capturedAt:r?.capturedAt,stale:!!r?.stale,latestAttemptAt:r?.latestAttemptAt});}return out;
}

const shippingCategories=[['-1','全部类目'],['0','混合'],['1','货币'],['2','物品'],['3','账号'],['4','代练'],['5','CD keys'],['6','Coaching'],['7','Top Up'],['8','Skins'],['9','Gift cards']];
let shippingCategory='-1';
const businessSites=[['all','全部站点'],['mmoexp','MMOEXP'],['rsorders','RSOrders'],['rsmalls','RSMalls'],['rsfast','RSFast']];
function businessRestoreSite(s){
 if(businessSites.some(([value])=>value===s.b_site))return s.b_site;
 if(s.b_profile==='RS'&&rsOptions.rs_site.some(([value])=>value===s.b_rs_site))return s.b_rs_site;
 return s.b_profit_site==='main'?'mmoexp':'all';
}
let businessSite=businessRestoreSite(scope.seed||{});
scope.referenceScope=businessSite==='all'?'all':'main';
function businessApplySite(){
 scope.referenceScope=businessSite==='all'?'all':'main';rsFilters={...rsFilters,rs_site:businessSite};
 if(!['all','mmoexp'].includes(businessSite)){KEY='RS';GROUP=GROUPS.find(g=>g.profiles.includes('RS'))?.key||'general';}
}
function shippingFields(key,s){return key==='RS'?{}:{profit_site:s.profit_site||'main',profit_category:s.profit_category||'-1'};}
function shippingSame(key,a,b){return key==='RS'?rsSame(a,b):a?.profit_site===b?.profit_site&&a?.profit_category===b?.profit_category;}
function shippingSelection(key,s){return key==='RS'?s:{...s,profit_site:['all','combined'].includes(scope.referenceScope)?'all':'main',profit_category:shippingCategory};}
function shippingRenderFilters(){document.getElementById('shipping-filters')?.remove();}
function shippingMetrics(profile,all=false){
 const rs=profile?.key==='RS',s=rs?profile?.primary:profile?.shipping,period=profile?.supplement?.period,query=currentSelection(),site=all?'all':'main';
 const scopeMatches=rs?s?.sourceContract==='order-shipping-rs-v1'&&rsSame(s.rsSelection,query):s?.sourceContract==='order-shipping-v1'&&s.profileKey===profile?.key&&s.shippingSelection?.site===site&&s.shippingSelection?.cid===query.profit_category;
 const detailMatches=profile?.key!=='FC27'||Object.entries(fcFilters).every(([key,value])=>value===(key==='site_group'?(all?'all':'main'):'all'));
 const valid=detailMatches&&scopeMatches&&s?.status==='available'&&s.currency==='CNY'&&s.period?.start===period?.start&&s.period?.end===period?.end;
 const out={},scopeLabel=s?.scopeLabel||(rs?rsScope():all?'全部网站':'MMOEXP主站');
 for(const key of ['profitCny','profitMarginPct','shippingSalesCny','shippingCostCny']){const m=valid?s.metrics?.[key]:null;out[key]=m?.status==='available'&&Number.isFinite(m.value)||m?.status==='not_applicable'?{...m,source:'Order发货统计',scope:scopeLabel+' · 交易时间',stale:!!s.stale,pendingPhase:s.readPhase}:{value:null,status:'not_provided',source:'Order发货统计',scope:detailMatches?scopeLabel:'当前细分暂无发货统计',pendingPhase:detailMatches?s?.readPhase||'reading':'not_provided'};}return out;
}
function shippingDailyDays(history,start,end){
 const q=currentSelection(),rows=new Map((history.daily||[]).filter(r=>r.profileKey===KEY&&r.sourceContract==='order-shipping-v1'&&r.currency==='CNY'&&r.scope?.sites===(q.profit_site==='all'?'all-websites':'www.mmoexp.com')&&r.scope.orderProductType===q.profit_category&&r.scope.orderStatus==='-1'&&r.scope.orderAreaId==='0').map(r=>[r.date,r]));
 const out=[],a=Date.parse(start+'T00:00:00Z'),b=Date.parse(end+'T00:00:00Z');if(!Number.isFinite(a)||!Number.isFinite(b)||b<a||b-a>366*86400000)return [];
 for(let ts=a;ts<=b;ts+=86400000){const day=new Date(ts).toISOString().slice(0,10),r=rows.get(day);out.push({day,rate:r?.profitMarginPct??null,notApplicable:!!r&&r.salesCny===0,orders:r?.orders??null,sales:r?.salesCny??null,profit:r?.profitCny??null,capturedAt:r?.capturedAt,stale:!!r?.stale,latestAttemptAt:r?.latestAttemptAt});}return out;
}

function fsMainSite(profile,all=false){
 if(profile?.key==='RS')return rsProjection(profile);
 const numeric=v=>typeof v==='number'&&Number.isFinite(v);
 const missing=(source,scope)=>({value:null,status:'not_provided',source,scope});
 const take=(m,source,scope)=>m?.status==='available'&&numeric(m.value)?{...m,source,scope}:missing(source,scope);
 const admin=profile?.supplement,order=profile?.primary;
 const rows=admin?.dimensions?.channels;
 const same=admin?.period?.start===order?.period?.start&&admin?.period?.end===order?.period?.end;
 const available=admin?.status==='available'&&!!admin?.period?.start&&(!all||(admin.normalisedScope==='all-websites'&&['',0,'0'].includes(admin.filters?.site)));
 const main=!all&&available&&Array.isArray(rows)?rows.filter(r=>(r.code||r.name)==='www.mmoexp.com'):[];
 const mainRow=main.length===1?main[0]:null;
 const onlyMain=admin?.normalisedScope==='main-website'&&String(admin?.filters?.site)==='266'||!!mainRow&&rows.length===1;
 const mainMetrics={};
 for(const key of ['orders','revenueUsd','newCustomers','payingCustomers','newCustomerRevenueUsd','repeatRatePct','newCustomerSharePct','pureSalesUsd','refundAmountUsd','refundOrders','fulfillmentRatePct','paymentSuccessRatePct','averageOrderUsd','averageCustomerUsd','minOrderAmountUsd','maxOrderAmountUsd']){
  mainMetrics[key]=available?take(admin.metrics?.[key],'Admin',all?'全部网站':onlyMain?'MMOEXP':'后台原统计范围（含其他站点），仅参考'):missing('Admin',all?'全部网站':'MMOEXP');
 }
 if(!all){
 for(const key of ['orders','revenueUsd'])mainMetrics[key]=missing('Admin','MMOEXP');
 for(const key of ['orders','revenueUsd'])if(mainRow&&numeric(mainRow[key])&&(key!=='orders'||Number.isSafeInteger(mainRow[key])&&mainRow[key]>=0))mainMetrics[key]={value:mainRow[key],status:'available',source:'Admin',scope:'MMOEXP'};
 // A zero-only response can omit site ranks. Nonzero values are never treated as site-specific without a rank.
 if(available&&(!rows||rows.length===0)&&admin.metrics?.orders?.value===0&&admin.metrics?.revenueUsd?.value===0){
  for(const key of ['orders','revenueUsd'])mainMetrics[key]={value:0,status:'available',source:'Admin',scope:'MMOEXP'};
 }
 }else if(mainMetrics.orders.value!==null&&(!Number.isSafeInteger(mainMetrics.orders.value)||mainMetrics.orders.value<0)){mainMetrics.orders=missing('Admin','全部网站');}
 for(const key of ['profitMarginPct','averageOrderUsd','averageCustomerUsd','minOrderAmountUsd','maxOrderAmountUsd','fulfillmentRatePct']){
  if(mainMetrics[key]?.value!=null||['orders','revenueUsd','newCustomers','payingCustomers','repeatRatePct','newCustomerSharePct','averageCustomerUsd'].includes(key))continue;
  mainMetrics[key]=same&&order?.status==='available'&&order.currency==='USD'?take(order.metrics?.[key],'Order',(String(order.filters?.status)==='3'?'已完成订单 · ':'')+(all?'后台全部网站参考；与 Admin 网站集合可能不同':'后台全站参考；与 Admin 主站口径不同')):missing('Order','后台全站参考');
 }
 if(profile?.key==='FC27'&&fcDetailState.data?.coverage.paid_complete&&fcDetailState.data.query.start===currentSelection().start&&fcDetailState.data.query.end===currentSelection().end){
  const t=fcDetailState.data.totals;for(const [key,value]of [['orders',t.orders],['revenueUsd',t.unpriced_orders?null:t.revenue_usd]])mainMetrics[key]={value,status:value===null?'not_provided':'available',source:'Admin订单明细',scope:fcDetailState.data.scope_label+' · 当前筛选',stale:fcDetailState.data.stale};
 }
 Object.assign(mainMetrics,shippingMetrics(profile,all));
 mainMetrics.averageOrderUsd=fsPaidOrderAverage(mainMetrics);
 mainMetrics.estimatedProfitUsd={value:null,status:'not_provided',source:'Order发货统计',scope:'利润使用人民币原值'};
 return {metrics:mainMetrics,period:admin?.period,adminCapturedAt:admin?.capturedAt,orderCapturedAt:order?.capturedAt,onlyMain,
  site:all?'全部网站':'MMOEXP',policy:'admin-paid-order-labelled-supplement-v2'};
}

function fsPaidOrderAverage(metrics){
 const revenue=metrics.revenueUsd,orders=metrics.orders;
 const known=m=>m?.status==='available'&&typeof m.value==='number'&&Number.isFinite(m.value)&&String(m.source).startsWith('Admin');
 const same=known(revenue)&&known(orders)&&revenue.scope===orders.scope&&Number.isSafeInteger(orders.value)&&orders.value>=0;
 return {value:same&&orders.value>0?revenue.value/orders.value:null,status:same?(orders.value>0?'available':'not_computable'):'not_provided',source:'Admin',scope:revenue?.scope||orders?.scope,unit:'USD',field:'amount / total',definition:'同范围已付款销售额 ÷ 已付款订单数；退款另列',stale:!!(revenue?.stale||orders?.stale)};
}

function fsOrderLabel(source){return ({available:'读取完成',queued:'排队中',reading:'读取中',deferred:'采集繁忙，稍后重试',failed:'读取失败',pending:'读取中',unavailable:'读取失败'}[source?.phase||source?.status]||'尚未读取')+(source?.stale&&source?.capturedAt?' · 已过期':'');}
const fsRepeatReasons={
 rs_not_supported:'RS 范围',main_site_required:'仅支持 MMOEXP 主站',country_filter_not_supported:'含国家筛选',
 full_days_required:'需要完整自然日',product_filter_not_supported:'当前为商品细分',
 user_scope_denied:'无用户分析权限',publication_period_incomplete:'订单覆盖未齐',
 publication_scope_unverified:'游戏范围无法核实',local_repeat_busy:'本地取数繁忙',
 publication_unavailable:'用户分析结果尚未发布',publication_read_unavailable:'本地订单读取失败',
 bounded_revision_unavailable:'本地订单版本不可读'
};
function fsPeriodRepeat(profile,all=false,selection={}){
 const local=profile?.supplement?.local_repeat_rate;
 let reason=profile?.key==='RS'?'rs_not_supported':all?'main_site_required':
  selection.country_code?'country_filter_not_supported':selection.grain&&selection.grain!=='day'?'full_days_required':
  ['product','platform','customer','bucket'].some(key=>selection[key]&&selection[key]!=='all')?'product_filter_not_supported':local?.reason;
 if(!reason&&local?.definition==='period_first_plus_24h_within_selected_period'){
  if(local.status==='available'&&Number.isFinite(local.value))return {...local,source:'用户分析',scope:'MMOEXP 主站'};
  if(local.status==='not_applicable'&&local.denominator===0)reason='无期间有效购买客户';
 }
 return {value:null,status:'not_applicable',source:'用户分析',scope:'MMOEXP 主站',reason:fsRepeatReasons[reason]||reason||'本地结果暂缺'};
}
function fsNativeRepeat(profile){
 const source=profile?.supplement;
 const metric=source?.native_repeat_rate||source?.metrics?.repeatRatePct;
 return {value:Number.isFinite(metric?.value)?metric.value:null,source:'Admin',scope:'原生公式未公开'};
}
function fsRepeatDetail(item){
 return item.status==='available'?'用户分析 · '+item.numerator+' / '+item.denominator+' 人 · 首单后至少 24 小时':
  '不适用 · '+item.reason;
}

function fsSetRepeatDetail(card,item){
 const label=card.querySelector('small');
 const details=card.querySelector('details');
 const text=fsRepeatDetail(item);
 if(label.textContent!==text)label.textContent=text;
 if(item.status==='available'&&!details){
  const fold=document.createElement('details'),title=document.createElement('summary');
  title.textContent='查看分子与分母';fold.append(title,label);card.append(fold);
 }else if(item.status!=='available'&&details){details.replaceWith(label);}
}
function fsMetricText(item,format){
 if(item?.field==='amount / total'&&item?.status==='not_computable')return '无订单，不计算';
 if(item?.status==='not_applicable')return '不适用（无销售额）';
 if(item?.value!=null)return format(item.value);
 return {queued:'Order 排队中',reading:'Order 读取中',deferred:'Order 暂忙，稍后重试',failed:'Order 读取失败','period-mismatch':'Order 日期待对齐'}[item?.pendingPhase]||'源未提供';
}


/* Preparation contract: shared transaction version check; no upstream collection. */
window.FSBusinessSnapshots=class {
 constructor(base,onUpdate,onState){this.update=onUpdate;this.state=onState;this.current=null;this.pending=null;}
 check(){if(this.pending)return this.pending;this.pending=(async()=>{try{
  const r=await fetch('/dashboard/fs-home/range.json?mode=catalog',{credentials:'same-origin',cache:'no-store',redirect:'error',signal:AbortSignal.timeout(20000)});
  if(r.status===401||r.status===403){window.dispatchEvent(new CustomEvent('fs-exact-permission-denied',{detail:{status:r.status}}));throw Error('catalog_denied');}
  if(!r.ok)throw Error('catalog_unavailable');const data=await r.json();
  if(data.schemaVersion!==2||!/^catalog-[a-f0-9]{16}$/.test(data.catalogId)||data.snapshotId!==data.catalogId||data.scopeContractId!=='all-websites-order-primary-admin-supplement-v1')throw Error('catalog_contract');
  if(this.current?.catalogId!==data.catalogId){this.current=data;this.update(data);}
  this.state({status:'fresh',catalogId:data.catalogId,generatedAt:data.generatedAt,timezone:data.timezone,snapshotId:data.catalogId});
 }catch{this.state({status:'unavailable',catalogId:this.current?.catalogId});}})().finally(()=>{this.pending=null;});return this.pending;}
 start(){this.check();}stop(){}
};

const FSBusinessSnapshots=window.FSBusinessSnapshots;
(function(root){'use strict';
const day=s=>String(s||'').slice(0,10);
const shift=(s,n)=>new Date(Date.parse(day(s)+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
const missing=()=>({value:null,status:'range_unavailable',definition:'该区间未提供准确聚合；不累加每日人数或百分比'});
function matches(period,range){return range.grain!=='hour'&&period&&day(period.start)===day(range.start)&&
 (period.end.endsWith('00:00')?shift(period.end,-1):day(period.end))===day(range.end);}
function select(data,range){
 if(!range)return data;
 const profiles={};
 for(const [key,p] of Object.entries(data.profiles||{})){
  const series=data.dashboard?.profiles?.[key]?.series||[];
  const points=range.grain==='hour'?(data.dashboard?.profiles?.[key]?.hourly||[]).map(r=>({...r,date:r.ts})):series;
  const rows=points.filter(r=>r.date>=range.start&&r.date<=range.end);
  const covered=rows.length>0&&range.start>=(points[0]?.date||'')&&range.end<=(points.at(-1)?.date||'');
  const hist=data.rangeMeta?.[key]?.primaryHistory;
  const exact=matches(p.period,range)?p.primary:matches(hist?.period,range)?hist:null;
  const metrics=Object.fromEntries(Object.keys(p.metrics||{}).map(k=>[k,missing()]));
  if(exact){Object.assign(metrics,exact.metrics||{});metrics.orders={value:exact.orders,source:'primary'};metrics.revenueUsd={value:exact.revenueUsd,source:'primary'};}
  else if(covered){metrics.orders={value:rows.reduce((a,r)=>a+r.orders,0),source:'primary',definition:'Order所选区间订单桶合计'};
   metrics.revenueUsd={value:Math.round(rows.reduce((a,r)=>a+r.amount,0)*100)/100,source:'primary',definition:'Order所选区间销售额桶合计'};}
  const sameSupplement=matches(p.supplement?.period,range);
  const supplement=sameSupplement?p.supplement:{...p.supplement,period:{start:range.start,end:range.end},metrics:Object.fromEntries(Object.keys(p.supplement?.metrics||{}).map(k=>[k,missing()])),dimensions:{}};
  profiles[key]={...p,period:{start:range.start,end:range.end},metrics,supplement,dimensions:matches(p.period,range)?p.dimensions:{},rangeSelected:true,rangeExact:!!exact,rangeCovered:!!exact||covered};
 }
 return {...data,profiles,selectedRange:range};
}
function tableWindow(rows,range,days){if(!range?.start||!range?.end)return {rows:[],remaining:0};const selected=rows.filter(r=>r.d>=range.start&&r.d<=range.end);const lo=shift(range.end,-(days-1));return {rows:selected.filter(r=>r.d>=lo),remaining:selected.filter(r=>r.d<lo).length};}
root.FSBusinessRange={select,matches,shift,tableWindow};
})(typeof window!=='undefined'?window:globalThis);

const FSBusinessRange=window.FSBusinessRange;

(function(root){'use strict';
const nf=new Intl.NumberFormat('en-US'),usd=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'});
const text=(tag,value,cls)=>{const e=document.createElement(tag);if(value!=null)e.textContent=value;if(cls)e.className=cls;return e;};
const value=(m,key)=>m?.[key]?.value??null;
const count=n=>Number.isFinite(n)?nf.format(n):'未提供';
const money=n=>Number.isFinite(n)?usd.format(n):'未提供';
const pct=n=>Number.isFinite(n)?n.toFixed(2)+'%':'未提供';
function metricCard(label,number,detail,key){const e=text('article',null,'fsi-metric');if(key)e.dataset.metric=key;e.append(text('span',label),text('strong',number),text('small',detail));return e;}
function render(host,data,key='MMOEXP',selection=null,readState=null){
 data=root.FSBusinessRange?.select(data,selection)||data;
 if(!host)return;host.classList.add('fsi');host.replaceChildren();const p=data?.profiles?.[key];if(!p){host.append(text('p','经营数据未提供','fsi-empty'));return;}
 const phase=['loading','error'].includes(readState)?readState:null,placeholder=phase==='loading'?'待读取':'读取失败';host.dataset.rangeReadState=phase||'available';
 const combined=key==='RS'||['all','combined'].includes(scope.referenceScope);
 const projected=fsMainSite(p,combined),m=projected.metrics,period=projected.period,shown={...m};
 const head=text('div',null,'fsi-heading');head.append(text('h3',key==='RS'?'RS · '+projected.site:combined?'全部网站':'MMOEXP 主站经营'),text('p',(key==='MMOEXP'?'MMOEXP':p.name||key)+' · '+(period?.start||'—')+' 至 '+(period?.end||'—')+' · 北京时间','fsi-note'));host.append(head);
 const cards=text('div',null,'fsi-metrics');
 shown.local_repeat_rate=fsPeriodRepeat(p,combined,selection||{});
 shown.native_repeat_rate=fsNativeRepeat(p);
 const fields=[['订单数','orders',count],['销售额','revenueUsd',money],['毛利（¥）','profitCny',v=>'¥'+Number(v).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})],['毛利率','profitMarginPct',pct],['新客人数','newCustomers',count],['付款人数','payingCustomers',count],['新客付款金额','newCustomerRevenueUsd',money],['期间复购率','local_repeat_rate',pct],['Admin 原生复购率','native_repeat_rate',pct],['新客占比','newCustomerSharePct',pct],['纯销售额','pureSalesUsd',money],['退款金额','refundAmountUsd',money],['退款订单','refundOrders',count],['发货完成率','fulfillmentRatePct',pct],['支付成功率','paymentSuccessRatePct',pct],['客单价','averageOrderUsd',money],['付费客户均额（ARPU）','averageCustomerUsd',money]];
 for(const [label,k,format] of fields){
  const item=shown[k],local=k==='local_repeat_rate',native=k==='native_repeat_rate';
  const number=phase?placeholder:local?(item.value==null?'不适用':format(item.value)):native?(item.value==null?'未知':format(item.value)):fsMetricText(item,format);
  const detail=local?fsRepeatDetail(item):'来源：'+item.source+' · '+item.scope+(k==='averageOrderUsd'?' · 付款销售额÷付款订单数':'');
  const card=metricCard(label,number,detail,k);
  if(local)fsSetRepeatDetail(card,item);
  cards.append(card);
 }
 host.append(cards);
 if(!combined&&!projected.onlyMain)host.append(text('p','新客采用 Admin 原统计范围，可能包含其他站点。','fsi-note'));

 host.append(text('p','Admin 取数：'+(projected.adminCapturedAt||'未提供')+'；Order 取数：'+(projected.orderCapturedAt||'未提供'),'fsi-note'));
 if(key==='RS'){host.append(text('p','RS：'+projected.site+'。指定区服订单、销售及结构来自完整Admin订单列表；其他指标来源见各卡片。毛利按相同筛选下付款订单的Admin人民币收入减Order实际成本，区间和每日为同一批订单；仅已核完成单，非净利润。','fsi-note'));return;}

}

root.FSSupplementInsights={render};
})(window);

const FSSupplementInsights=window.FSSupplementInsights;
(function(root){'use strict';
const refreshKeys=new Set(),cache=new Map(),states=new WeakMap(),hosts=new Set(),requests=new Set();let deniedStatus=0,permissionEpoch=0;const endpoint='/dashboard/fs-home/range.json';let renderBase;
const keyOf=(d,key,s)=>JSON.stringify([key,s.start,s.end,s.grain||'day',key==='RS'?rsChecked(s):shippingFields(key,s)]);
const same=(a,b)=>a&&b&&a.start===b.start&&a.end===b.end&&(a.grain||'day')===(b.grain||'day')&&(!('rs_site' in a)||rsSame(a,b))&&(!('profit_site' in a)||shippingSame('',a,b));
function peek(d,key,s){const v=!deniedStatus&&s?cache.get(keyOf(d,key,s)):null;const held=scope.summary;return v||(!deniedStatus&&held?.profile?.key===key&&same(held.query,s)?held:null);}
function selected(d,key,s,result){const v=FSBusinessRange.select(d,s),profiles={...v.profiles};
 for(const pkey of Object.keys(profiles)){const exact=pkey===key?result:peek(d,pkey,s);if(exact)profiles[pkey]={...exact.profile,rangeSelected:true,rangeExact:true,rangeCovered:true,exactRangeGeneration:exact.rangeId};}
 if(result)profiles[key]={...result.profile,rangeSelected:true,rangeExact:true,rangeCovered:true};return {...v,profiles,exactRange:result};}
function renderExact(host,d,key,s,result){scope.summary=result;scheduleSummaryRefresh(result);renderBase(host,selected(d,key,s,result),key);const label=host.querySelector('.fsi-heading p');if(label)label.textContent=(result.profile.name||key)+' · '+s.start+' 至 '+s.end+' · 北京时间（所选结束日包含在内）';const hint=[...host.querySelectorAll('.fsi-note')].find(e=>e.textContent.startsWith('所选区间：订单和金额'));if(hint)hint.textContent='订单与美元销售取Admin已付款全部订单（含未完成）；主展示为同批已核完成订单人民币收入减实际采购成本及加权毛利率。缺成本、未完成单单列，非净利润。';}
function note(host,state,result){const p=document.createElement('p');p.className=state==='loading'?'fsi-note':'fsi-empty';p.dataset.exactRangeStatus=state;
 p.textContent=state==='loading'?(result?.message||'正在读取后台准确区间聚合…'):state==='available'?'准确区间聚合 · Admin 主站 / Order 补充参考 · 支付时间截至 '+result.profile.period.end+'（结束边界不含） · 数据生成 '+new Date(result.generatedAt).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})+' 北京时间 · 目录版本 '+result.baseSnapshotId:
 '准确区间读取失败，可重试；不会按日估算人数或利润率。'+(result?.message||'可切换区间或检查新版本后重试。');if(state==='available'&&result.sources){p.textContent=(result.stale&&result.cachePolicy!=='historical'?'⚠ 已过期故障兜底 · ':'')+'Admin主站/Order补充 · 查询截至 '+result.profile.period.end+' 北京时间 · Admin读取 '+result.sources.Admin.capturedAt+' · 上游统计水位 '+(result.sources.Admin.sourceDataAsOf||'未提供')+' · Order '+fsOrderLabel({...result.sources.Order,stale:result.cachePolicy!=='historical'&&result.sources.Order.stale})+' · 共享缓存 '+(result.refreshSeconds||fsPeriodPolicy().ttl(result.query))+'秒';}if(state==='available'&&result.profile.primary.seriesGranularity==='upstream-undated')p.textContent+=' · 按日图表仍采用已发布日数据，区间指标采用后台准确汇总。';host.prepend(p);}
function pause(ms,signal){return new Promise((resolve,reject)=>{const abort=()=>{clearTimeout(id);reject(new DOMException('Aborted','AbortError'));},id=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve();},ms);signal.addEventListener('abort',abort,{once:true});if(signal.aborted)abort();});}
function rangeError(status){const error=Error(status===401?'登录已失效，请重新登录后重试。':status===403?'当前账号无权读取该区间。':status===409?'基础快照已更新，等待页面检查新版本后重试。':status===422?'所选区间超出已发布日期范围。':'服务器未能完成该区间读取，请稍后重试。');error.httpStatus=status;return error;}
function invalidatePermission(status){
 deniedStatus=status;permissionEpoch++;cache.clear();
 for(const request of requests){request.status=status;request.controller.abort();}
 for(const host of hosts){const state=states.get(host);if(!state)continue;
  state.abort.abort();state.loading=false;state.result=null;state.resultData=null;state.error=rangeError(status).message;
  if(host.isConnected)draw(host,state.data,state.key,state.selection,state);else hosts.delete(host);
 }
 root.dispatchEvent(new CustomEvent('fs-exact-permission-denied',{detail:{status}}));
}
function waitReason(status,data,snapshotId){
 const pinned=data?.schemaVersion===1&&data.baseSnapshotId===snapshotId&&/^[a-f0-9]{64}$/.test(data.rangeId||'');
 if(status===202&&data?.status==='pending')return '准确区间正在读取';
 if(status===429&&data?.status==='busy')return '服务器读取队列繁忙';
 if(status===503&&pinned&&data.status==='unavailable'&&['scheduled_collection_due','collector_busy'].includes(data.error))return data.error==='scheduled_collection_due'?'服务器正在更新统一快照':'服务器采集繁忙';
 return null;
}
async function requestRange(query,signal,budgetMs,onWait){
 const started=Date.now(),deadline=started+budgetMs,controller=new AbortController();let waitSeen=false,timedOut=false;const request={controller,status:0,epoch:permissionEpoch};requests.add(request);
 const timeout=()=>{timedOut=true;controller.abort();},abort=()=>controller.abort();
 const timer=setTimeout(timeout,budgetMs);signal.addEventListener('abort',abort,{once:true});if(signal.aborted)abort();
 try{
  while(Date.now()<deadline){
   if(request.status||request.epoch!==permissionEpoch)throw rangeError(request.status||deniedStatus);
   if(signal.aborted)throw new DOMException('Aborted','AbortError');
   const r=await fetch(endpoint+'?'+query,{credentials:'same-origin',cache:'no-store',redirect:'error',signal:controller.signal});
   // A fetch adapter may still resolve after cancellation; never notify or use that reply.
   if(request.status||request.epoch!==permissionEpoch)throw rangeError(request.status||deniedStatus);
   if(signal.aborted)throw new DOMException('Aborted','AbortError');
   if(timedOut||Date.now()>=deadline)break;
   if(r.status===401||r.status===403){invalidatePermission(r.status);throw rangeError(r.status);}
   let data;try{data=await r.json();}catch(e){if(signal.aborted||timedOut)throw e;throw Error('区间响应不是有效数据，请稍后重试。');}
   if(request.status||request.epoch!==permissionEpoch)throw rangeError(request.status||deniedStatus);
   if(signal.aborted)throw new DOMException('Aborted','AbortError');
   if(timedOut||Date.now()>=deadline)break;
   const reason=waitReason(r.status,data,query.get('snapshotId'));
   if(reason){
    waitSeen=true;onWait?.(reason+'，已等待 '+Math.floor((Date.now()-started)/1000)+' 秒；读取有时间上限，可稍后重试。');
    const raw=data.retryAfter,seconds=typeof raw==='number'&&Number.isFinite(raw)&&raw>0?Math.min(60,raw):2;
    await pause(Math.min(seconds*1000,deadline-Date.now()),controller.signal);continue;
   }
   if(r.status!==429)query.delete('refresh');
   if(!r.ok)throw rangeError(r.status);
   return data;
  }
  throw Error(waitSeen?'服务器仍在采集或读取队列繁忙，本次等待已到上限；请稍后重试。':'区间读取超时，请稍后重试。');
 }catch(e){
  if(e.status===401||e.status===403)invalidatePermission(e.status);
  if(request.status||request.epoch!==permissionEpoch)throw rangeError(request.status||deniedStatus);
   if(signal.aborted)throw new DOMException('Aborted','AbortError');
  if(timedOut)throw Error(waitSeen?'服务器仍在采集或读取队列繁忙，本次等待已到上限；请稍后重试。':'区间读取超时，请稍后重试。');
  throw e;
 }finally{requests.delete(request);clearTimeout(timer);signal.removeEventListener('abort',abort);controller.abort();}
}
async function load(d,key,s,signal,onWait,onResult,followOrder=true){
 const query=new URLSearchParams({profile:key,start:s.start,end:s.end,grain:s.grain||'day',mode:'summary',profit_basis:'shipping',...(key==='RS'?rsChecked(s):shippingFields(key,s))}),started=Date.now();
 do {
  const data=await requestRange(query,signal,Math.max(1,100000-(Date.now()-started)),onWait);if(signal.aborted)throw new DOMException('Aborted','AbortError');
  if(!['available','stale'].includes(data.status)||!['admin-paid-order-labelled-supplement-v2','admin-paid-order-labelled-supplement-v3-scope-repeat'].includes(data.scopeContractId)||data.profile?.key!==key||!same(data.query,s)||key==='RS'&&!Object.keys(rsOptions).every(k=>data.query?.[k]===s[k])||key!=='RS'&&!shippingSame(key,data.query,s))throw Error('汇总数据合同错误');
  const pending=data.sources?.Admin?.status==='pending'||followOrder&&[data.sources?.Order,data.sources?.Shipping].some(s=>s?.status==='pending');
  // A deferred Order read is temporary contention, not a completed source omission.
  // Follow it only inside this explicit read's existing 100-second budget. Closed
  // history revalidates on its seven-day bound; the shared backend lock is untouched.
  const order=data.sources?.Order;
  const deferred=followOrder&&[order,data.sources?.Shipping].some(s=>s?.phase==='deferred'&&['collector_busy','scheduled_collection_due','source_capacity_busy'].includes(s.error));
  const delay=pending?2000:30000;
  data.clientExpiresAt=Date.now()+Math.min(pending?2:fsPeriodPolicy().ttl(s),Math.max(0,data.expiresInSeconds||0))*1000;deniedStatus=0;onResult(data);
  if((!pending&&!deferred)||Date.now()-started+delay>=100000)return data;
  await pause(delay,signal);
 }while(Date.now()-started<100000);
}

function draw(host,d,key,s,state){
 scope.summaryRefreshing=!!state.loading;scope.summaryError=state.error||'';
 if(state.result){renderExact(host,state.resultData,key,s,state.result);note(host,'available',state.result);}
 else renderBase(host,d,key,s,state.loading?'loading':state.error?'error':null);
 if(state.loading)note(host,'loading',{message:state.waitMessage});
 else if(state.error){note(host,'error',{message:state.error});retry(host,d,key,s);}
}
function retry(host,d,key,s){const b=document.createElement('button');b.type='button';b.dataset.rangeRetry='true';b.textContent='重试该区间';b.onclick=()=>{scope.summary=null;if(s)cache.delete(keyOf(d,key,s));const previous=states.get(host);if(previous){previous.id=null;previous.error=null;}render(host,d,key,s);};host.prepend(b);}
function render(host,d,key='MMOEXP',s=null){if(!host)return;hosts.add(host);
 const id=s?keyOf(d,key,s):null,previous=states.get(host);if(previous?.id===id&&(previous.loading||previous.polling||previous.result&&Date.now()<previous.result.clientExpiresAt)){draw(host,d,key,s,previous);return;}
 previous?.abort.abort();if(previous?.result)previous.result={...previous.result,stale:true};const abort=new AbortController(),state={id,key,data:d,abort,loading:false,result:previous?.key===key&&same(previous?.selection,s)?previous?.result:null,resultData:previous?.resultData,selection:s};states.set(host,state);
 const result=peek(d,key,s);if(result)renderExact(host,d,key,s,result);else renderBase(host,d,key,s,deniedStatus?'error':null);
 if(!s||!s.start||!s.end){if(deniedStatus){state.error=rangeError(deniedStatus).message;draw(host,d,key,s,state);}return;}
 if(result){state.result=result;state.resultData=d;if(Date.now()<result.clientExpiresAt){scope.summaryRefreshing=false;note(host,'available',result);return;}}
 state.loading=true;state.polling=true;scope.summaryPolling=true;draw(host,d,key,s,state);
 const publish=result=>{if(states.get(host)!==state||abort.signal.aborted)return;
  scope.summaryRefreshing=!!result.refreshing||Object.values(result.sources||{}).some(x=>x.status==='pending');scope.summaryError='';cache.set(id,result);if(cache.size>80)cache.delete(cache.keys().next().value);state.loading=false;state.result=result;state.resultData=d;
  renderExact(host,d,key,s,result);note(host,'available',result);
  root.dispatchEvent(new CustomEvent('fs-exact-range',{detail:{key,selection:s,result}}));
 };
 (async()=>{try{await pause(250,abort.signal);await load(d,key,s,abort.signal,message=>{if(states.get(host)===state&&!abort.signal.aborted){state.waitMessage=message;draw(host,d,key,s,state);}},publish);
 }catch(e){if(abort.signal.aborted||states.get(host)!==state)return;state.loading=false;state.error=e.message;if(e.httpStatus===401||e.httpStatus===403){state.result=null;state.resultData=null;}draw(host,d,key,s,state);
 }finally{state.polling=false;if(states.get(host)===state){scope.summaryPolling=false;if(state.result)scheduleSummaryRefresh(state.result);}}})();
}
root.FSExactRange={peek,render,requestRange,force:(explicit=false)=>{const key=keyOf(null,KEY,currentSelection());const held=cache.get(key);if(held)held.clientExpiresAt=0;if(scope.summary&&same(scope.summary.query,currentSelection()))scope.summary.clientExpiresAt=0;if(explicit)refreshKeys.add(key);fsRefreshProcurement(explicit);for(const host of hosts){const state=states.get(host);if(state)state.id=null;}},readSummary:async(key,s,signal,onWait)=>{const fresh=cache.get(keyOf(null,key,s));if(fresh&&Date.now()<fresh.clientExpiresAt)return fresh;return load(null,key,s,signal,onWait,data=>cache.set(keyOf(null,key,s),data),false);},permissionStatus:()=>deniedStatus};
renderBase=root.FSSupplementInsights.render;root.FSSupplementInsights.render=render;
root.dispatchEvent(new Event('fs-exact-ready'));
})(window);

const DATA = {profiles:{},groups:[]};let INSIGHTS_SNAPSHOT=null;
const PROFIT = {profiles:{}};
const LOGOS = {"CFB27":"cfb27.png","D4":"d4.png","DnD":"dnd.png","FC26":"fc.png","FC27":"fc.png","MLB26":"mlb26.png","MMOEXP":"mmoexp.png","NBA2K27":"nba2k27.png","NFL27":"nfl27.png","POE2":"poe2.png"};
const assetURL = name => new URL('business-assets/'+name, import.meta.url).href;
let worldData, worldRequest, mapRender = 0;

/* ---------------- icons (inline SVG, self-contained) ---------------- */
const IC = {
  gamepad:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 7h11a4.5 4.5 0 0 1 4.4 5.4l-.9 4.2a3 3 0 0 1-5.3 1.5L14 16h-4l-1.7 2.1A3 3 0 0 1 3 16.6l-.9-4.2A4.5 4.5 0 0 1 6.5 7Z"/><path d="M8 10.5v3M6.5 12h3"/><circle cx="15.5" cy="11" r=".4" fill="currentColor"/><circle cx="17.5" cy="13" r=".4" fill="currentColor"/></svg>',
  globe:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.6 2.5 4 5.6 4 9s-1.4 6.5-4 9c-2.6-2.5-4-5.6-4-9s1.4-6.5 4-9Z"/></svg>',
  orb:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M7 14.5c2.8 1.8 7.2 1.6 9.8-1M8.5 8.5c2-1.2 4.8-1 6.5.6"/><circle cx="12" cy="12" r="2.2"/></svg>',
  ball:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 3v18M3 12h18M5.6 5.6c3.6 3 9.2 3 12.8 0M5.6 18.4c3.6-3 9.2-3 12.8 0"/></svg>',
  trophy:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M7 4h10v5a5 5 0 0 1-10 0V4Z"/><path d="M7 5H4.5A1.5 1.5 0 0 0 3 6.5C3 9 4.8 10.5 7 10.5M17 5h2.5A1.5 1.5 0 0 1 21 6.5c0 2.5-1.8 4-4 4"/><path d="M12 14v3.5M8.5 20.5h7M12 17.5c-1.6 0-2.5 1.2-2.7 3h5.4c-.2-1.8-1.1-3-2.7-3Z"/></svg>',
  users:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="9" cy="8.5" r="3.5"/><path d="M3.5 19.5c.6-3.2 2.8-5 5.5-5s4.9 1.8 5.5 5"/><circle cx="17" cy="9.5" r="2.6"/><path d="M15.8 14.6c2.4.2 4.1 1.7 4.7 4.4"/></svg>',
  chart:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M4 4v15.5a.5.5 0 0 0 .5.5H20"/><path d="M7.5 15v-3.5M12 15V8M16.5 15v-5"/></svg>',
  calendar:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><rect x="3.5" y="5" width="17" height="15.5" rx="2"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/></svg>',
  swap:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 4 3.5 7.5 7 11M3.5 7.5H16a4 4 0 0 1 4 4v.5M17 13l3.5 3.5L17 20M20.5 16.5H8a4 4 0 0 1-4-4V12"/></svg>'
};
const GROUP_ICON = {mmoexp:'globe', rpg:'orb', sports:'trophy'};

/* ---------------- helpers ---------------- */
const fmtN = n => (n==null?'-':Number(n).toLocaleString('en-US'));
const fmtM = n => (n==null?'-':'$'+Number(n).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}));
const fmtP = n => (n==null?'-':Number(n).toFixed(2)+'%');
const WD = ['周日','周一','周二','周三','周四','周五','周六'];
const pad = n => String(n).padStart(2,'0');
function weekdayOf(ds){ const p=ds.split('-').map(Number); return new Date(p[0],p[1]-1,p[2]).getDay(); }
function esc(s){ return String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])); }
const PROFILES = DATA.profiles || {};
const GROUPS = DATA.groups || [];
function logoImg(k, cls, fallback=''){
  return Object.hasOwn(LOGOS, k)
    ? `<img class="${cls}" src="${assetURL(LOGOS[k])}" alt="" loading="lazy" data-game-logo>${fallback ? `<span hidden>${fallback}</span>` : ''}`
    : fallback ? `<span>${fallback}</span>` : '';
}
document.addEventListener('error', event => {
  const img = event.target;
  if(!img.matches?.('img[data-game-logo]')) return;
  img.style.display = 'none';
  if(img.nextElementSibling?.hidden) img.nextElementSibling.hidden = false;
}, true);

/* 宽松解析手动输入的日期/时间：2026-09-15 / 2026/9/5 / 20260915 / 2026-09-15 08 / 2026-09-15 08:00 均可
   带时间部分的返回 'YYYY-MM-DD HH:00'，仅日期的返回 'YYYY-MM-DD' */
function sourceParseDateInput(v){
  if(!v) return null;
  v = String(v).trim().replace(/\s+/g,' ');
  let m = v.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})[ T](\d{1,2})(?::(\d{1,2}))?$/);
  if(m) return m[1]+'-'+pad(+m[2])+'-'+pad(+m[3])+' '+pad(+m[4])+':00';
  m = v.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/);
  if(m) return m[1]+'-'+pad(+m[2])+'-'+pad(+m[3]);
  m = v.match(/^(\d{4})(\d{2})(\d{2})$/);
  if(m) return m[1]+'-'+m[2]+'-'+m[3];
  return null;
}
/* 'YYYY-MM-DD HH:00' 级别的时间运算 */
function hourMs(s){ return new Date(+s.slice(0,4), +s.slice(5,7)-1, +s.slice(8,10), +s.slice(11,13)).getTime(); }
function shiftHour(s, n){
  const d = new Date(hourMs(s) + n*3600000);
  return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate())+' '+pad(d.getHours())+':00';
}
function hoursBetween(a,b){ return Math.round((hourMs(b)-hourMs(a))/3600000); }
/* 自定义输入里的小时下拉（按小时粒度时出现） */
function hourOpts(v){
  const hh = v && v.length>=13 ? +v.slice(11,13) : null;
  let o='';
  for(let i=0;i<24;i++) o += `<option value="${pad(i)}"${hh===i?' selected':''}>${pad(i)}</option>`;
  return o;
}

/* ---------------- state ---------------- */
let GROUP = GROUPS.length ? GROUPS[0].key : '';
let KEY = (GROUPS.length ? GROUPS[0].profiles[0] : '');
let GRAIN = 'day';                 // 'day' = 按天粒度，'hour' = 按小时粒度
let RANGE = 30, CUSTOM = null, selectionAnchor=fsPeriodPolicy().day();     // 按天粒度的区间
let HRANGE = 72, HCUSTOM = null;   // 按小时粒度的区间（与「分时卡」共用）
let HALIGN = true;                 // 小时是否对齐「销售日历」口径
let SORT = {k:'date', dir:-1};

function P(){ return PROFILES[KEY] || {}; }
function series(){return queriedRows(false);}
function hourlyAll(){return queriedRows(true);}
function isHour(){ return GRAIN==='hour'; }

/* 小时点归一化成与按天序列同形的行，便于同一套 KPI/图表/表格复用：
   date = 当前口径下的「显示时间」（对齐口径时为 所属日 00:00~23:00） */
function hourRows(){
  return hourlyAll().map(r=>{
    const day = hourDayOf(r.ts), idx = hourIdxOf(r.ts);
    return {date: day + ' ' + pad(idx) + ':00', day, idx, ts: r.ts,
            orders: r.orders, amount: r.amount};
  });
}
function allRows(){ return isHour() ? hourRows() : series(); }
function curCustom(){ return isHour() ? HCUSTOM : CUSTOM; }
function curRange(){ return isHour() ? HRANGE : RANGE; }
function dataMin(){ const s=allRows(); return s.length ? s[0].date : ''; }
function dataMax(){ const s=allRows(); return s.length ? s[s.length-1].date : ''; }
function dayMin(){ return ''; }
function dayMax(){ return todayStr(); }
function todayStr(){return new Date(Date.now()+8*3600000).toISOString().slice(0,10);}
function shiftDate(ds, days){ const p=ds.split('-').map(Number); const d=new Date(p[0],p[1]-1,p[2]);
  d.setDate(d.getDate()+days); return d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate()); }
function yesterdayStr(){ return shiftDate(todayStr(), -1); }

/* 切换项目 / 粒度时保留已选区间：仅当与新数据范围有交集时做夹取 */
function clampCustom(){ /* 保留用户所选区间；空区间不能回退旧数据。 */ }

function currentSelection(){return shippingSelection(KEY,rsSelection(KEY,baseSelection()));}
function baseSelection(){
 if(!isHour())return fsPeriodPolicy().selection(RANGE,CUSTOM,P().coverage?.from||shiftDate(todayStr(),-365),P().coverage?.to||todayStr(),selectionAnchor);
 if(HCUSTOM)return {...HCUSTOM,grain:'hour'};
 const end=new Date(Date.now()+8*3600000).toISOString().slice(0,13).replace('T',' ')+':00';
 return {start:shiftHour(end,-((HRANGE||24)-1)),end,grain:'hour'};
}
function queriedRows(hour){
 const r=scope.summary,q=currentSelection(),p=r?.profile?.supplement;
 if(exactPermissionDenied()||KEY==='RS'&&!rsSame(r?.query,q)||r?.profile?.key!==KEY||!['start','end','grain'].every(k=>r.query?.[k]===q[k])||p?.status!=='available'||p.seriesGranularity!=='day-or-hour'||p.labelsVerified!==true)return [];
 const rows=new Map();
 for(const row of p.rows||[]){
  if(typeof row.date!=='string'||!/^\d{4}-\d{2}-\d{2}( \d{2}:00)?$/.test(row.date)||!Number.isSafeInteger(row.orders)||row.orders<0||typeof row.amount!=='number'||!Number.isFinite(row.amount))return [];
  const stamp=row.date.length===10?row.date+' 00:00':row.date;
  if(stamp<p.period.start||stamp>=p.period.end){if(row.orders===0&&row.amount===0)continue;return [];}
  if(hour&&row.date.length!==16)return [];
  const key=hour?row.date:row.date.slice(0,10),target=rows.get(key)||{date:key,ts:key,orders:0,amount:0};target.orders+=row.orders;target.amount+=row.amount;rows.set(key,target);
 }
 return [...rows.values()].sort((a,b)=>a.date.localeCompare(b.date)).map(r=>({...r,amount:Math.round(r.amount*100)/100}));
}


function exactPermissionDenied(){return fcPermissionDenied||!!window.FSExactRange?.permissionStatus?.();}
function renderExactPermissionFailure(){
 const message='读取失败 · 登录或访问权限失效，请重新登录后重试。';
 for(const id of ['kpisRange','chartMain']){const e=document.getElementById(id);if(e)e.innerHTML='<div class="empty" data-exact-permission-error>'+message+'</div>';}
 for(const id of ['mainLegend','mainHint','mainNote','trendDesc','gameRank','gameImgs','geoRank','payStyleList','payDevBox','worldMap','wmLegend']){const e=document.getElementById(id);if(e)e.textContent='';}
 const tbody=document.querySelector('#tbl tbody');if(tbody)tbody.innerHTML='';
 const tip=document.getElementById('tip');if(tip){tip.innerHTML='';tip.classList.remove('on');}
 renderProfit();
}
function currentExact(){return !exactPermissionDenied()&&INSIGHTS_SNAPSHOT?window.FSExactRange?.peek(INSIGHTS_SNAPSHOT,KEY,currentSelection()):null;}
function rowsInRange(){
 if(KEY==='FC27'){const d=fcDetailState.data;if(exactPermissionDenied()||!fcSameQuery(d?.query,fcQuery())||!d?.coverage.paid_complete)return [];return (d.fc_dashboard?.trend||d.trend||[]).map(r=>({date:r.date,ts:r.date,orders:r.orders,amount:r.revenue_usd}));}
 if(KEY==='FC27'&&fcDetailState.data?.coverage.paid_complete&&GRAIN==='day'&&fcDetailState.data.query.start===currentSelection().start&&fcDetailState.data.query.end===currentSelection().end&&fcDetailState.data.query.site_group===fcQuery().site_group)return fcDetailState.data.trend.map(r=>({date:r.date,ts:r.date,orders:r.orders,amount:r.revenue_usd}));
  if(exactPermissionDenied())return [];

  const selection=currentSelection();return allRows().filter(r=>r.date>=selection.start&&r.date<=selection.end);
}

/* ---------------- 分时（小时）口径 ----------------
   实测（2026-09-21，用 MMOEXP 反证 3 天窗口，单量与金额逐日精确吻合）：
     · 小时桶的标签是**北京时间整点**（00:00 ~ 23:00）
     · 日粒度桶的标签是**UTC 日**，即日桶 D 实际覆盖北京 [D 08:00, D+1 07:59]
   所以要把分时和对得上的「销售日历」对齐，需把整点 -8h 归档：
     北京 hh>=08 归入日 D=当天；hh<08 归入日 D=前一天；组内序号 =(hh-8+24)%24。
   勾掉「对齐」即按后台原始整点展示（与后台界面一致）。 */
function hourDayOf(ts){return ts.slice(0,10);}
function hourIdxOf(ts){return +ts.slice(11,13);}
function hourLabel(ts){ return hourDayOf(ts) + ' ' + pad(hourIdxOf(ts)) + ':00'; }
/* 按「小时跨度」取窗口（k=0 表示全部）；稀疏小时目标也按真实时间切 */
function hourWindow(k){
  const q=currentSelection(),a=hourlyAll().filter(r=>r.ts.slice(0,10)>=q.start.slice(0,10)&&r.ts.slice(0,10)<=q.end.slice(0,10));
  if(!a.length || k===0) return a;
  const lo = shiftHour(a[a.length-1].ts, -(k-1));
  return a.filter(r => r.ts >= lo);
}
function hourlyRows(){ return hourWindow(HRANGE); }

/* ---------------- header ---------------- */
function renderHeader(){
 const referenceIds=['trendCard','calCard','secDetail','secCross','secStruct'];for(const id of referenceIds){const box=document.getElementById(id);if(box&&!box.querySelector('.order-reference-label')){const note=document.createElement('p');note.className='hint order-reference-label';note.textContent=KEY==='RS'?'RS所选范围：Admin订单与销售趋势、国家、支付方式、设备；利润金额及利润率来自同网站/类目/区服的Order发货统计，采用交易时间和人民币。':id==='secStruct'?'结构为 Admin / Order 各自原范围参考，不计入主站考核。':'历史趋势及明细为 Order 参考；组内订单/金额为 Admin 主站，新客/复购率为 Admin 原统计范围参考。';if(['secDetail','secCross','secStruct'].includes(id))box.append(note);else box.prepend(note);}}
 const q=currentSelection(),r=currentExact();
 document.getElementById('meta').innerHTML='按所选日期读取后台 · '+esc(q.start)+' ~ '+esc(q.end)
  +'<br>来源读取：'+esc(r?.generatedAt||'等待返回')+' · 目录版本：'+esc(INSIGHTS_SNAPSHOT?.catalogId||'—');
}

/* ---------------- kpi ---------------- */
function kpiCards(){
 for(const note of document.querySelectorAll('.order-reference-label'))note.remove();
 const d=INSIGHTS_SNAPSHOT||{profiles:{},dashboard:{profiles:{}}};const s=INSIGHTS_SNAPSHOT?currentSelection():{start:todayStr(),end:todayStr(),grain:'day'};FSSupplementInsights.render(document.getElementById('supplement-insights'),d,KEY||'MMOEXP',s);if(KEY==='FC27')fcUpdateMetrics();
 workspaceSync();
}

function pfNode(key){ return (PROFIT.profiles || {})[key || KEY] || null; }
function monthEnd(ms){ const q=ms.split('-').map(Number); return ms+'-'+pad(new Date(q[0],q[1],0).getDate()); }
function profitReady(){ return !!(PROFIT.profiles && Object.keys(PROFIT.profiles).length); }

/* 区间内的利润率聚合：[a,b] 为 YYYY-MM-DD；daySet 非空时按「日期集合」取（小时粒度用）
   ⚠ 带 z 标记的桶 = 后台那天「利润率 0% + 货款 0」= 缺成本数据，不是真的 0% 利润，
     必须从「率的分子分母」里剔除（金额仍然照算，因为它确实是当天的销售额）。 */
function profitAgg(key, a, b, daySet){
  const n = pfNode(key);
  if(!n) return null;
  const dl = n.daily||[], ml = n.monthly||[];
  const o = {rate:null, amt:0, amtR:0, ord:0, wsum:0, nb:0, skip:0, months:0, partial:false,
             covA:null, covB:null};
  const dmin = dl.length ? dl[0].d : null, dmax = dl.length ? dl[dl.length-1].d : null;
  const use = x => {
    const A = x.a||0;
    o.amt += A; o.nb++;
    /* 记录「真正纳入计算」的桶覆盖范围：早于逐日窗口的区间会被月桶规则挡掉，
       副标题据此提示「实际自 X 起」，避免静默少算 */
    const bA = x.d || (x.m ? x.m+'-01' : null);
    const bB = x.d || (x.m ? monthEnd(x.m) : null);
    if(bA && (!o.covA || bA < o.covA)) o.covA = bA;
    if(bB && (!o.covB || bB > o.covB)) o.covB = bB;
    if(x.z){ o.skip++; return; }
    o.amtR += A; o.ord += (x.o||0); o.wsum += A*(x.r||0);
  };
  if(daySet){ dl.forEach(x=>{ if(daySet.has(x.d)) use(x); }); }
  else      { dl.forEach(x=>{ if(x.d>=a && x.d<=b) use(x); }); }
  ml.forEach(x=>{
    const ms = x.m+'-01', me = monthEnd(x.m);
    if(me<a || ms>b) return;                                    /* 完全不相交 */
    if(dmin && dmax && !(me<dmin || ms>dmax)) return;            /* 与逐日窗口重叠 → 交给逐日，避免重复计数 */
    if(ms<a || me>b){ o.partial = true; return; }                /* 只覆盖部分月 → 无法拆分，标注但不计入 */
    use(x); o.months++;
  });
  o.rate = o.amtR ? o.wsum/o.amtR : null;
  return o;
}

/* 预设区间（今日 / 近7 / 近14 / 近30）后台自己算的原值 —— 比加权推算准，优先用 */
function profitExact(a, b){
  const n = pfNode();
  if(!n || !n.ranges) return null;
  for(const k in n.ranges){
    const x = n.ranges[k];
    if(x && x.s===a && x.e===b && x.r!=null) return x;
  }
  return null;
}

/* 当前区间的聚合 + 上一等长区间（用于环比） */
function profitCtx(){
 const q=currentSelection();if(!q.start||!q.end||q.grain==='hour')return null;
 const a=q.start,b=q.end,cur=profitAgg(KEY,a,b,null);
 return {a,b,span:Math.round((Date.parse(b)-Date.parse(a))/86400000)+1,daySet:null,cur,prev:null,totalAmt:null};
}

function profitSeriesInRange(ctx){
  const n = pfNode(); if(!n) return [];
  const dl = n.daily||[], ml = n.monthly||[];
  const dmin = dl.length ? dl[0].d : null, dmax = dl.length ? dl[dl.length-1].d : null;
  const pick = [];
  if(ctx.daySet){ dl.forEach(x=>{ if(ctx.daySet.has(x.d)) pick.push({k:x.d,lab:x.d.slice(5),o:x.o,a:x.a,r:x.r,z:x.z,u:'日'}); }); }
  else         { dl.forEach(x=>{ if(x.d>=ctx.a && x.d<=ctx.b) pick.push({k:x.d,lab:x.d.slice(5),o:x.o,a:x.a,r:x.r,z:x.z,u:'日'}); }); }
  ml.forEach(x=>{
    const ms = x.m+'-01', me = monthEnd(x.m);
    if(me<ctx.a || ms>ctx.b) return;
    if(dmin && dmax && !(me<dmin || ms>dmax)) return;
    if(ms<ctx.a || me>ctx.b) return;
    pick.push({k:ms, lab:x.m, o:x.o, a:x.a, r:x.r, z:x.z, u:'月'});
  });
  pick.sort((p,q)=> p.k<q.k ? -1 : (p.k>q.k ? 1 : 0));
  return pick;
}

/* Separate profit-history candidate; original exact range metrics stay unchanged. */
function publishedProfitDays(snapshot,key,start,end){
 const q=currentSelection(),state=dailyQuery;
 const h=state?.key===key&&state.query.start===start&&state.query.end===end?state.history:null,p=snapshot?.profiles?.[key]?.primary;
 if(!h||h.contractId!=='order-native-daily-margin-v2'||h.snapshotId!==snapshot.snapshotId||!p)return null;
 if(key==='RS')return rsShippingDays(h,start,end);
 return shippingDailyDays(h,start,end);
}

function renderPublishedProfitHistory(rateIn){
 const q=currentSelection();if(q.grain==='hour'&&KEY!=='FC27')return false;
 const fd=KEY==='FC27'&&!exactPermissionDenied()&&fcSameQuery(fcDetailState.data?.query,fcQuery())?fcDetailState.data:null;
 const pts=KEY==='FC27'?(fd?.fc_dashboard?.trend||[]).map(r=>({day:r.date,rate:Number.isFinite(r.gross_margin_pct)?r.gross_margin_pct:null,sales:r.shipping_sales_cny,orders:null,profit:r.gross_profit_cny})):publishedProfitDays(INSIGHTS_SNAPSHOT,KEY,q.start,q.end);if(pts===null)return false;
 const wrap=document.getElementById('profitWrap'),pane=document.getElementById('pfPane'),div=document.getElementById('pfDiv'),el=document.getElementById('chartProfit'),hint=document.getElementById('profitHint'),legend=document.getElementById('profitLegend'),label=document.getElementById('lblProfit');
 if(wrap)wrap.style.display='none';if(pane)pane.style.display='';if(div)div.style.display='';if(!el)return true;
 if(KEY==='FC27'&&pts.length===1){hint.textContent='Order发货统计 · 同一筛选 · '+(q.grain==='hour'?'小时':'单日');label.textContent='发货毛利率';legend.innerHTML='';el.innerHTML='<div class="empty">'+(pts[0].rate==null?'毛利率暂缺':esc(pts[0].rate.toFixed(2)+'%'))+(q.grain==='hour'?' · 单小时汇总':' · 单日汇总')+'</div>';return true;}
 const noSales=pts.filter(p=>p.notApplicable).length;
 const known=pts.filter(p=>p.rate!==null),fresh=known.filter(p=>!p.stale),stale=known.length-fresh.length;
 hint.textContent=KEY==='FC27'?`Order发货统计 · 同一筛选 · ${q.grain==='hour'?'小时':'自然日'} · ${known.length}/${pts.length} 已提供，缺失不补零`:`所选 ${pts.length} 日 · 已提供 ${known.length} 日 · ${dailyQuery?.pending?'其余日期按需读取中':'缺失 '+(pts.length-known.length-noSales)+' 日'+(noSales?' · '+noSales+' 日无销售额，利润率不适用':'')}${dailyQuery?.error?' · '+dailyQuery.error:''}${stale?' · '+stale+' 日保留旧值（过期）':''} · 完整北京自然日；今日未结束不计入完整日利润`;
 label.innerHTML=IC.chart+'发货毛利率走势<span class="sl-hint">'+'Order发货统计 · 交易时间 · 人民币'+' · '+esc(KEY==='RS'?rsScope():KEY)+' · 按所选日期查询'+'</span>';
 if(!pts.length){legend.innerHTML='';el.innerHTML='<div class="empty">'+(KEY==='FC27'?'同筛选发货毛利率暂缺':'该日期区间无完整日数据')+'</div>';return true;}
 /* 轴取整到 10 的倍数（刻度才是整数），并留出顶部余量放柱顶数值 */
 const rawMax=Math.max(0,Number.isFinite(rateIn)?rateIn*100:0,...known.map(p=>p.rate)),rawMin=Math.min(0,Number.isFinite(rateIn)?rateIn*100:0,...known.map(p=>p.rate));
 const hi=Math.max(10,Math.ceil(rawMax*1.05/10)*10),lo=rawMin<0?Math.floor(rawMin*1.05/10)*10:0;
 const W=KEY==='FC27'?Math.max(560,el.clientWidth||560):1320,H=KEY==='FC27'?220:310,PL=64,PR=28,PT=34,PB=36,iw=W-PL-PR,ih=H-PT-PB;
 const step=iw/pts.length,bw=Math.min(42,step*.6);
 const y=v=>PT+ih-(v-lo)/(hi-lo)*ih,px=i=>PL+step*i+step/2;
 const rate=Number.isFinite(rateIn)?rateIn:null;
 let g='';
 for(let i=0;i<=4;i++){const v=lo+(hi-lo)*i/4,gy=y(v);
  g+=`<line x1="${PL}" y1="${gy}" x2="${W-PR}" y2="${gy}" stroke="currentColor" opacity=".12"/>`;
  g+=`<text x="${PL-8}" y="${gy+4}" text-anchor="end" font-size="11" fill="currentColor" opacity=".55">${v.toFixed(0)}%</text>`;}
 if(rate!=null){const ya=y(rate*100);
  g+=`<line x1="${PL}" y1="${ya}" x2="${W-PR}" y2="${ya}" stroke="#ff9500" stroke-width="1.5" stroke-dasharray="6 5"/>`;
  g+=`<text x="${W-PR}" y="${ya-6}" text-anchor="end" font-size="11" font-weight="600" fill="#ff9500">Order所选区间原值 ${fmtP(rate*100)}</text>`;}
 pts.forEach((p,i)=>{const cx=px(i);
  if(p.rate!==null){const by=Math.min(y(p.rate),y(0)),bh=Math.max(1,Math.abs(y(p.rate)-y(0)));
   g+=`<rect data-profit-day="${p.day}" x="${cx-bw/2}" y="${by}" width="${bw}" height="${bh}" rx="2" fill="${p.rate<0?'#d63a48':'#1a9e57'}" opacity="${p.stale?.45:.9}"/>`;
   g+=`<text data-profit-value="${p.day}" x="${cx}" y="${by-6}" text-anchor="middle" font-size="10" font-weight="600" fill="currentColor" opacity=".8">${p.rate.toFixed(1)}%</text>`;}
  else g+=`<text data-profit-missing="${p.day}" x="${cx}" y="${H-PB-4}" text-anchor="middle" fill="currentColor" opacity=".5" font-size="10">${p.notApplicable?'无销售':'缺失'}</text>`;
  if(i%Math.ceil(pts.length/12)===0||i===pts.length-1)g+=`<text x="${cx}" y="${H-10}" text-anchor="middle" font-size="10" fill="currentColor">${p.day.slice(5)}</text>`;});
 pts.forEach((p,i)=>{g+=`<rect x="${PL+step*i}" y="${PT}" width="${step}" height="${ih}" fill="transparent" class="pzh" data-i="${i}"/>`;});
 el.innerHTML=`<svg role="img" aria-label="${KEY==='FC27'&&q.grain==='hour'?'每小时':'每日'}发货毛利率" viewBox="0 0 ${W} ${H}" height="310" preserveAspectRatio="none">${g}</svg>`;
 const gone=pts.length-known.length-noSales;
 legend.innerHTML='<span><i style="background:#1a9e57"></i>'+(KEY==='FC27'&&q.grain==='hour'?'当小时':'当日')+'发货毛利率</span>'
  +(rate!=null?'<span><i style="background:#ff9500"></i>所选区间原值</span>':'')
  +(stale?'<span><i style="background:#1a9e57;opacity:.45"></i>'+stale+' 日保留旧值（过期）</span>':'')
  +(gone?'<span><i style="background:#d5d9df"></i>'+gone+(KEY==='FC27'&&q.grain==='hour'?' 小时缺失':' 日缺失')+'</span>':'')
  +'<span>'+(KEY==='FC27'?'原始利润率，缺失留空；悬停查看发货统计人民币销售额和采购毛利。':'每日原始利润率，缺日留空；不平均每日比例。悬停查看人民币销售额、采购毛利和订单数。')+'</span>';
 bindProfitTip(el,pts.map(p=>({k:p.day,u:KEY==='FC27'&&q.grain==='hour'?'小时':'日',r:p.rate==null?null:p.rate/100,a:p.sales,currency:'CNY',o:p.orders,z:false,
  extra:('来源：Order发货统计 · '+esc(KEY==='RS'?rsScope():KEY==='FC27'?fcName(fcQuery().site_group):(currentSelection().profit_site==='all'?'全部网站':'MMOEXP主站'))+'<br>利润 ¥'+esc(p.profit??'—'))+'<br>采集 '+esc(p.capturedAt||'—')+(p.stale?'<br><span style="color:#f5c26b">⚠ 该日保留旧值（采集已过期），最新尝试 '+esc(p.latestAttemptAt||'—')+'</span>':'')})),px,W);
 return true;
}


function renderProfit(){
 const wrap=document.getElementById('profitWrap'),pane=document.getElementById('pfPane'),div=document.getElementById('pfDiv'),chart=document.getElementById('chartProfit'),legend=document.getElementById('profitLegend'),hint=document.getElementById('profitHint');
 if(!wrap||!chart)return;
 wrap.style.display='none';if(pane)pane.style.display='';if(div)div.style.display='';
 document.getElementById('kpisProfit').replaceChildren();
 const title='发货毛利率走势';document.getElementById('lblProfit').textContent=title;
 const paneTitle=pane?.querySelector('.pane-ttl');if(paneTitle){const node=[...paneTitle.childNodes].find(n=>n.nodeType===3&&n.textContent.trim());if(node)node.textContent=title+' ';}
 const q=currentSelection(),profile=currentExact()?.profile||INSIGHTS_SNAPSHOT?.profiles?.[KEY],all=['all','combined'].includes(scope.referenceScope),supported=!!fsProcurementQuery(profile,all,q);
 const rate=shippingMetrics(profile,all).profitMarginPct.value;
 if(KEY==='FC27'){if(!exactPermissionDenied()&&renderPublishedProfitHistory(null))return;hint.textContent='同一筛选 · 暂缺';legend.replaceChildren();chart.innerHTML='<div class="empty">'+(exactPermissionDenied()?'登录或来源权限失效':q.grain==='hour'?'小时发货毛利率未提供':'数据待读取')+'</div>';return;}
 if(!exactPermissionDenied()&&supported&&renderPublishedProfitHistory(rate==null?null:rate/100))return;
 hint.textContent='Order发货统计 · 交易时间';legend.replaceChildren();
 const empty=document.createElement('div');empty.className='empty';empty.textContent=exactPermissionDenied()?'登录或来源权限失效':!supported?'当前细分暂无发货统计':q.grain==='hour'?'小时区间毛利见上方卡片':'正在读取每日发货统计…';chart.replaceChildren(empty);
}

function bindProfitTip(el, pts, x, W){
  const tip = document.getElementById('tip');
  el.querySelectorAll('.pzh').forEach(hz=>{
    hz.addEventListener('mousemove', ev=>{
      const i = +hz.dataset.i, p = pts[i];
      const prev = i>0 ? pts[i-1] : null;
      const dd = (prev && p.r!=null && prev.r!=null) ? (p.r-prev.r)*100 : null;
      tip.innerHTML = '<b>' + esc(p.k) + '</b> 按' + p.u + '<br>'
        + (p.z ? '<span style="color:#f5c26b">该天后台无成本数据，利润率不参与区间计算</span><br>'
               : ('利润率：<b style="color:#1a9e57">' + (p.r==null?'-':fmtP(p.r*100)) + '</b>'
                  + (dd!=null ? ' <span class="' + (dd>=0?'up':'down') + '">(' + (dd>=0?'+':'') + dd.toFixed(2) + ' pp)</span>' : '')
                  + '<br>'))
        + '后台销售额：' + (p.currency==='CNY'?(p.a==null?'—':'¥'+Number(p.a).toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2})):fmtM(p.a))
        + '<br>订单数：' + (p.o==null?'暂缺':fmtN(p.o))
        + (p.extra ? '<br>' + p.extra : '');
      const rect = el.getBoundingClientRect();
      tip.style.left = Math.min(window.innerWidth-230, rect.left + (x(i)/W)*rect.width + 12) + 'px';
      tip.style.top = (rect.top + 60) + 'px';
      tip.classList.add('on');
    });
    hz.addEventListener('mouseleave', ()=>tip.classList.remove('on'));
  });
}

/* ---------------- main chart ---------------- */
function renderMain(){
  if(exactPermissionDenied()){renderExactPermissionFailure();return;}
  const fd=KEY==='FC27'&&fcSameQuery(fcDetailState.data?.query,fcQuery())?fcDetailState.data:null;
  const sales=fcSalesProjection(fd),raw=sales.rows;
  const IH = KEY==='FC27'?sales.grain==='hour':isHour();
  const rows = KEY==='FC27'?(raw.every(r=>Number.isFinite(r.orders)&&Number.isFinite(r.revenue_usd))?raw.map(r=>({...r,orders:r.orders,amount:r.revenue_usd,...(IH?{day:r.date.slice(0,10),idx:Number(r.date.slice(11,13))}:{})})):[]):rowsInRange();
  const el = document.getElementById('chartMain');
  const hint = document.getElementById('mainHint');
  const title = document.getElementById('mainTitle');
  const note = document.getElementById('mainNote');
  const leg = document.getElementById('mainLegend');
  if(!rows.length){
    if(KEY==='FC27'&&sales.automatic){title.textContent='每小时订单量与销售额';hint.textContent=sales.cutoffLabel;leg.innerHTML='';note.style.display='none';el.innerHTML='<div class="empty">小时订单与销售趋势暂缺或部分小时缺失；缺失不补零。</div>';return;}
    el.innerHTML='<div class="empty">'+(KEY==='FC27'?'同筛选趋势待读取或部分数据缺失，缺失不补零':scope.summary?.profile?.primary?.status==='available'&&scope.summary.profile.primary.seriesGranularity!=='day-or-hour'?'上游未提供带实际日期的逐日/小时序列，区间汇总见上方。':'该区间未提供日期序列。')+'</div>'; hint.textContent='';
    note.style.display='none'; return;
  }
  if(KEY==='FC27'&&raw.length===1&&!sales.automatic){title.textContent=IH?'单小时订单量与销售额':'当日订单量与销售额';hint.textContent=raw[0].date;leg.innerHTML='';note.style.display='none';el.innerHTML='<div class="empty">订单 '+(Number.isFinite(raw[0].orders)?fmtN(raw[0].orders):'暂缺')+' · 销售额 '+fcMoney(raw[0].revenue_usd)+(IH?' · 单小时汇总':' · 可切换小时查看明细')+'</div>';return;}
  const meta = P().hourlyMeta || {};
  const lastIsNow = sales.automatic?sales.partialHour:IH && !!meta.incompleteHour;
  title.textContent = IH ? '每小时订单量与销售额' : '每日订单量与销售额';
  hint.textContent = `${rows[0].date} ~ ${rows[rows.length-1].date}，共 ${rows.length} ${IH?'小时':'天'}`+(sales.automatic&&sales.cutoffLabel?' · '+sales.cutoffLabel:'');
  const tdesc = document.getElementById('trendDesc');
  if(tdesc) tdesc.textContent = IH ? '按小时粒度' : '按天粒度';
  leg.innerHTML = `<span><i style="background:#0071e3"></i>订单量（左轴）</span>`
    + `<span><i style="background:#ff9500"></i>销售额 USD（右轴）</span>`
    + (lastIsNow ? `<span><i style="background:#f5a623"></i>当前未过完的小时</span>` : '');
  note.style.display = IH ? '' : 'none';
  if(IH){
    note.innerHTML = `虚线为日界线；柱子之间的空档表示该整点无订单。`
      + (lastIsNow ? ` <span class="warn">最后一根是尚未过完的小时，数值仍会增长。</span>` : '');
  }

  if(sales.automatic){note.innerHTML=sales.cutoffLabel?esc(sales.cutoffLabel):'';note.style.display=sales.cutoffLabel?'':'none';}
  const W=KEY==='FC27'?Math.max(560,el.clientWidth||560):1320,H=KEY==='FC27'?240:340,PL=64,PR=74,PT=16,PB=IH?52:42;
  const iw=W-PL-PR, ih=H-PT-PB;
  const maxO=Math.max(...rows.map(r=>r.orders),1);
  const maxA=Math.max(...rows.map(r=>r.amount),1);
  const bw=Math.max(IH?1.5:3,Math.min(IH?18:26,iw/rows.length*0.62));
  const step=iw/rows.length, x=i=>PL+step*i+step/2;
  let g='';
  for(let i=0;i<=4;i++){
    const y=PT+ih-ih*i/4;
    g+=`<line x1="${PL}" y1="${y}" x2="${W-PR}" y2="${y}" stroke="#e8ebef" stroke-width="1"/>`;
    g+=`<text x="${PL-9}" y="${y+4}" text-anchor="end" font-size="11" fill="#86868b">${fmtN(Math.round(maxO*i/4))}</text>`;
    g+=`<text x="${W-PR+9}" y="${y+4}" font-size="11" fill="#86868b">$${Math.round(maxA*i/4).toLocaleString()}</text>`;
  }
  const tdy=todayStr();
  rows.forEach((r,i)=>{
    const h=ih*r.orders/maxO, yy=PT+ih-h;
    const hi = IH ? (lastIsNow && i===rows.length-1) : (r.date===tdy);
    g+=`<rect x="${x(i)-bw/2}" y="${yy}" width="${bw}" height="${Math.max(0,h)}" rx="2"
         fill="${hi?'url(#gbt)':'url(#gb)'}" data-i="${i}"/>`;
  });
  g+=`<polyline points="${rows.map((r,i)=>`${x(i)},${PT+ih-ih*r.amount/maxA}`).join(' ')}" fill="none" stroke="#ff9500" stroke-width="2" stroke-linejoin="round"/>`;
  rows.forEach((r,i)=>{ g+=`<circle cx="${x(i)}" cy="${PT+ih-ih*r.amount/maxA}" r="${IH?(step<4?1.4:2):2.6}" fill="#ff9500" data-i="${i}"/>`; });
  rows.forEach((r,i)=>{ g+=`<rect x="${PL+step*i}" y="${PT}" width="${step}" height="${ih}" fill="transparent" class="hz" data-i="${i}"/>`; });
  if(IH){
    /* 日界线 + 每日居中日期；点数少时再补每 3 小时刻度 */
    const groups=[];
    rows.forEach((r,i)=>{
      if(!groups.length || groups[groups.length-1].d!==r.day) groups.push({d:r.day, s:i, e:i});
      else groups[groups.length-1].e=i;
    });
    groups.forEach((gr,i)=>{
      if(i>0){ const bx=PL+step*gr.s;
        g+=`<line x1="${bx}" y1="${PT}" x2="${bx}" y2="${PT+ih}" stroke="#b9bec7" stroke-width="1" stroke-dasharray="3 3"/>`; }
      if(groups.length<=20 || i%2===0 || i===groups.length-1){
        const cx=PL+step*(gr.s+gr.e)/2+step/2;
        g+=`<text x="${cx}" y="${H-PB+17}" text-anchor="middle" font-size="10.5" fill="#86868b">${gr.d.slice(5)}</text>`;
      }
    });
    if(rows.length<=96){
      rows.forEach((r,i)=>{ if(r.idx%3===0)
        g+=`<text x="${x(i)}" y="${H-PB+31}" text-anchor="middle" font-size="9.5" fill="#b9bec7">${pad(r.idx)}</text>`; });
    }
  } else {
    const every=Math.ceil(rows.length/14);
    rows.forEach((r,i)=>{ if(i%every===0||i===rows.length-1)
      g+=`<text x="${x(i)}" y="${H-PB+18}" text-anchor="middle" font-size="10.5" fill="#86868b">${r.date.slice(5)}</text>`; });
  }
  el.innerHTML=`<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" height="340">
    <defs>
      <linearGradient id="gb" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#0071e3" stop-opacity=".95"/><stop offset="100%" stop-color="#0071e3" stop-opacity=".35"/></linearGradient>
      <linearGradient id="gbt" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#f5a623" stop-opacity=".95"/><stop offset="100%" stop-color="#f5a623" stop-opacity=".35"/></linearGradient>
    </defs>${g}</svg>`;
  bindTip(el, rows, x, W, KEY==='FC27'?lastIsNow:undefined);
}

function bindTip(el, rows, x, W, lastIncomplete){
  const tip=document.getElementById('tip');
  el.querySelectorAll('.hz').forEach(hz=>{
    hz.addEventListener('mousemove',ev=>{
      const i=+hz.dataset.i, r=rows[i];
      const prev=i>0?rows[i-1]:null;
      const dod=prev&&prev.orders?((r.orders-prev.orders)/prev.orders*100):null;
      const prov = !r.day && r.date===todayStr() ? ' <span class="pill warn">当日进行中</span>' : '';
      const now = r.day && (lastIncomplete===undefined?(P().hourlyMeta||{}).incompleteHour:lastIncomplete) && i===rows.length-1
                ? ' <span class="pill warn">未过完</span>' : '';
      const unitTxt = r.day ? '环比上一小时' : '';
      tip.innerHTML=`<b>${esc(r.date)}</b> ${WD[weekdayOf(r.day||r.date)]}${prov}${now}<br>`+
        `订单量：<b style="color:#0071e3">${fmtN(r.orders)}</b>`+
        (dod!=null?` <span class="${dod>=0?'up':'down'}">(${dod>=0?'+':''}${dod.toFixed(1)}%${unitTxt?' '+unitTxt:''})</span>`:'')+
        `<br>销售额：<b style="color:#ff9500">${fmtM(r.amount)}</b>`+
        `<br>客单价：${fmtM(r.orders? r.amount/r.orders:0)}`;
      const rect=el.getBoundingClientRect();
      tip.style.left=Math.min(window.innerWidth-220, rect.left+(x(i)/W)*rect.width+12)+'px';
      tip.style.top=(rect.top+60)+'px';
      tip.classList.add('on');
    });
    hz.addEventListener('mouseleave',()=>tip.classList.remove('on'));
  });
}

/* ---------------- 分时图（按天粒度下的下钻视图） ---------------- */
const HRANGES = [{k:24,l:'近24小时'},{k:72,l:'近3天'},{k:168,l:'近7天'},{k:336,l:'近14天'},
                 {k:720,l:'近30天'},{k:0,l:'全部'}];
function renderHourly(){
  const card = document.getElementById('hourlyCard');
  const all = hourlyAll();
  const meta = P().hourlyMeta || {};
  const hint = document.getElementById('hourlyHint');
  const note = document.getElementById('hourlyNote');
  const rb = document.getElementById('hourlyRanges');
  const box = document.getElementById('chartHourly');
  /* 切到「按小时」粒度时主视图本身就是小时级，本卡隐藏，避免两处重复 */
  if(isHour()){ card.style.display='none'; return; }
  card.style.display='';
  if(!all.length){
    rb.innerHTML=''; hint.textContent='';
    box.innerHTML = '<div class="empty">暂无分时数据'+
      (meta.error ? '（本次抓取失败：'+esc(meta.error)+'）' : '（该目标未开启小时粒度）')+'</div>';
    note.innerHTML='';
    return;
  }
  const spanH = all.length ? hoursBetween(all[0].ts, all[all.length-1].ts)+1 : 0;
  const disOf = r => r.k!==0 && r.k > 366*24;
  rb.innerHTML = HRANGES.map(r=>{
    const dis = disOf(r);
    return `<div class="subtab ${r.k===HRANGE&&!dis?'on':''}" data-h="${r.k}"`+
           `${dis?' style="opacity:.38" title="该目标可用小时跨度不足"':''}>${r.l}</div>`;
  }).join('');
  rb.querySelectorAll('.subtab').forEach(el=>{
    el.onclick = ()=>{ const k=+el.dataset.h;
      if(k!==0 && k > 366*24) return;
      HRANGE=k; renderHourly(); };
  });

  const rows = hourlyRows();
  if(!rows.length){ box.innerHTML='<div class="empty">区间内没有小时数据</div>'; return; }
  const lastIsNow = !!meta.incompleteHour;
  hint.textContent = `${hourLabel(rows[0].ts)} ~ ${hourLabel(rows[rows.length-1].ts)}，共 ${rows.length} 小时`;

  const W=1320,H=300,PL=64,PR=74,PT=16,PB=44;
  const iw=W-PL-PR, ih=H-PT-PB;
  const maxO=Math.max(...rows.map(r=>r.orders),1);
  const maxA=Math.max(...rows.map(r=>r.amount),1);
  const step=iw/rows.length, x=i=>PL+step*i+step/2;
  const bw=Math.max(1.3,Math.min(15,step*0.68));
  let g='';
  for(let i=0;i<=4;i++){
    const y=PT+ih-ih*i/4;
    g+=`<line x1="${PL}" y1="${y}" x2="${W-PR}" y2="${y}" stroke="#e8ebef" stroke-width="1"/>`;
    g+=`<text x="${PL-9}" y="${y+4}" text-anchor="end" font-size="11" fill="#86868b">${fmtN(Math.round(maxO*i/4))}</text>`;
    g+=`<text x="${W-PR+9}" y="${y+4}" font-size="11" fill="#86868b">$${Math.round(maxA*i/4).toLocaleString()}</text>`;
  }
  /* 按天分组：交界画虚线，组内在轴下居中打日期 */
  const groups=[];
  rows.forEach((r,i)=>{
    const d=hourDayOf(r.ts);
    if(!groups.length || groups[groups.length-1].d!==d) groups.push({d, s:i, e:i});
    else groups[groups.length-1].e=i;
  });
  groups.forEach((gr,i)=>{
    if(i>0){
      const bx=PL+step*gr.s;
      g+=`<line x1="${bx}" y1="${PT}" x2="${bx}" y2="${PT+ih}" stroke="#b9bec7" stroke-width="1" stroke-dasharray="3 3"/>`;
    }
  });
  rows.forEach((r,i)=>{
    const h=ih*r.orders/maxO, yy=PT+ih-h;
    const isNow = lastIsNow && i===rows.length-1;
    const fill = isNow ? 'url(#ght)' : 'url(#gh)';
    g+=`<rect x="${x(i)-bw/2}" y="${yy}" width="${bw}" height="${Math.max(0,h)}" rx="1.5" fill="${fill}" data-i="${i}"/>`;
  });
  g+=`<polyline points="${rows.map((r,i)=>`${x(i)},${PT+ih-ih*r.amount/maxA}`).join(' ')}" fill="none" stroke="#ff9500" stroke-width="1.6" stroke-linejoin="round" opacity=".95"/>`;
  rows.forEach((r,i)=>{ g+=`<rect x="${PL+step*i}" y="${PT}" width="${step}" height="${ih}" fill="transparent" class="hz" data-i="${i}"/>`; });
  groups.forEach(gr=>{
    const cx=PL+step*(gr.s+gr.e)/2+step/2;
    g+=`<text x="${cx}" y="${H-PB+17}" text-anchor="middle" font-size="10.5" fill="#86868b">${gr.d.slice(5)}</text>`;
  });
  if(rows.length<=96){
    const ev=6;
    rows.forEach((r,i)=>{ if(hourIdxOf(r.ts)%ev===0)
      g+=`<text x="${x(i)}" y="${H-PB+31}" text-anchor="middle" font-size="9.5" fill="#b9bec7">${pad(hourIdxOf(r.ts))}</text>`; });
  }
  box.innerHTML=`<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" height="300">
    <defs>
      <linearGradient id="gh" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#34a853" stop-opacity=".95"/><stop offset="100%" stop-color="#34a853" stop-opacity=".3"/></linearGradient>
      <linearGradient id="ght" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#f5a623" stop-opacity=".95"/><stop offset="100%" stop-color="#f5a623" stop-opacity=".3"/></linearGradient>
    </defs>${g}</svg>`;
  bindHourTip(box, rows, x, W);

  const dayCnt = groups.length;
  note.innerHTML =
    `本卡 ${rows.length} 小时 / ${dayCnt} 天（后台原始整点）。`
    + (lastIsNow ? ` <span class="warn">最后这个小时尚未过完，数值会继续增长。</span>` : '')
    + `<br>口径：小时桶按北京时间整点切，日粒度桶按 UTC 日切，两者相差 8 小时；`
    + (HALIGN ? `勾选「对齐」时分组小计与销售日历一致。` : `未勾选「对齐」时按后台原始整点合计。`);
}
function bindHourTip(el, rows, x, W){
  const tip=document.getElementById('tip');
  el.querySelectorAll('.hz').forEach(hz=>{
    hz.addEventListener('mousemove',ev=>{
      const i=+hz.dataset.i, r=rows[i];
      const now = rows[rows.length-1]===r && (P().hourlyMeta||{}).incompleteHour;
      tip.innerHTML=`<b>${esc(r.ts)}</b> <span style="color:#86868b">北京时间整点</span>`+
        (now?' <span class="pill warn">未过完</span>':'')+
        `<br>口径内归属：<b>${esc(hourLabel(r.ts))}</b>`+
        `<br>订单量：<b style="color:#34a853">${fmtN(r.orders)}</b>`+
        `<br>销售额：<b style="color:#ff9500">${fmtM(r.amount)}</b>`+
        `<br>客单价：${fmtM(r.orders? r.amount/r.orders:0)}`;
      const rect=el.getBoundingClientRect();
      tip.style.left=Math.min(window.innerWidth-240, rect.left+(x(i)/W)*rect.width+12)+'px';
      tip.style.top=(rect.top+60)+'px';
      tip.classList.add('on');
    });
    hz.addEventListener('mouseleave',()=>tip.classList.remove('on'));
  });
}

/* ================= 结构分析：游戏 / 国家 / 支付 ================= */
const PAY_NAME = {paypal:'PayPal',applepay:'Apple Pay',googlepay:'Google Pay',awgooglepay:'Google Pay (AW)',
  cardpay:'信用卡 / 借记卡',creditcard:'信用卡',pix:'Pix',payssion:'Payssion',stripe:'Stripe',
  amazonpay:'Amazon Pay',venmo:'Venmo',cashapp:'Cash App',klarna:'Klarna',afterpay:'Afterpay',
  sezzle:'Sezzle',webmoney:'WebMoney',qiwi:'QIWI',yoomoney:'YooMoney',ideal:'iDEAL',sofort:'Sofort',
  giropay:'giropay',bancontact:'Bancontact',eps:'EPS',p24:'Przelewy24',blik:'BLIK',momo:'MoMo',
  alipay:'支付宝',wechat:'微信支付',unionpay:'银联',oxxo:'OXXO',boleto:'Boleto',mercadopago:'Mercado Pago',
  skrill:'Skrill',neteller:'Neteller',interac:'Interac',trustly:'Trustly',twint:'TWINT',vipps:'Vipps',
  apix:'APIX',airwallex:'Airwallex',brcards:'巴西本地卡',mxcards:'墨西哥本地卡',
  alipayplus:'Alipay+',picpay:'PicPay',activities_chest:'活动礼包',sepatransfer:'SEPA 转账',
  instaph:'InstaPay',multibanco:'Multibanco',p24:'Przelewy24',blik:'BLIK'};
function prettyPay(n){
  const k=String(n==null?'':n).trim(), lk=k.toLowerCase();
  if(PAY_NAME[lk]) return PAY_NAME[lk];
  if(!k) return '-';
  return k.charAt(0).toUpperCase()+k.slice(1);
}
/* 国家名（中国港/澳/台按规范写法） */
const CN_NAME = {US:'美国',BR:'巴西',GB:'英国',UK:'英国',DE:'德国',CA:'加拿大',FR:'法国',AU:'澳大利亚',
  ES:'西班牙',NL:'荷兰',MX:'墨西哥',BE:'比利时',PL:'波兰',SG:'新加坡',IT:'意大利',IE:'爱尔兰',CH:'瑞士',
  AT:'奥地利',BG:'保加利亚',SE:'瑞典',NO:'挪威',DK:'丹麦',FI:'芬兰',JP:'日本',PT:'葡萄牙',NZ:'新西兰',
  AR:'阿根廷',CL:'智利',CO:'哥伦比亚',PE:'秘鲁',ZA:'南非',AE:'阿联酋',SA:'沙特',IL:'以色列',TR:'土耳其',
  RU:'俄罗斯',UA:'乌克兰',CZ:'捷克',HU:'匈牙利',RO:'罗马尼亚',GR:'希腊',HR:'克罗地亚',SK:'斯洛伐克',
  LT:'立陶宛',LV:'拉脱维亚',EE:'爱沙尼亚',KR:'韩国',IN:'印度',TH:'泰国',MY:'马来西亚',PH:'菲律宾',
  VN:'越南',ID:'印度尼西亚',PK:'巴基斯坦',BD:'孟加拉国',EG:'埃及',NG:'尼日利亚',MA:'摩洛哥',KE:'肯尼亚',
  TW:'中国台湾',HK:'中国香港',MO:'中国澳门',CN:'中国',LU:'卢森堡',SI:'斯洛文尼亚',RS:'塞尔维亚',
  IS:'冰岛',CY:'塞浦路斯',MT:'马耳他',GE:'格鲁吉亚',AM:'亚美尼亚',AZ:'阿塞拜疆',KZ:'哈萨克斯坦',
  UY:'乌拉圭',EC:'厄瓜多尔',GT:'危地马拉',CR:'哥斯达黎加',PA:'巴拿马',DO:'多米尼加',PR:'波多黎各',
  MK:'北马其顿',BA:'波黑',AL:'阿尔巴尼亚',MD:'摩尔多瓦',BY:'白俄罗斯',MN:'蒙古',NP:'尼泊尔',LK:'斯里兰卡'};
function cname(x){
  const c=String((x&&x.code)||'').toUpperCase();
  if(CN_NAME[c]) return CN_NAME[c];
  const k=c+' '+String((x&&x.name)||'');
  if(/TAIWAN/.test(k)) return '中国台湾';
  if(/HONG\s*KONG/.test(k)) return '中国香港';
  if(/MACA[UO]/.test(k)) return '中国澳门';
  return (x&&x.name) || c;
}
const fmtK = n => { n=+n||0;
  if(Math.abs(n)>=1e6) return '$'+(n/1e6).toFixed(2)+'M';
  if(Math.abs(n)>=1e3) return '$'+(n/1e3).toFixed(1)+'K';
  return '$'+n.toFixed(0); };

/* 通用排行列表：labelFn 决定名称渲染，valFn 决定右侧数值渲染 */
function rankList(arr, n, labelFn, valFn){
  if(!arr || !arr.length) return '';
  const top = arr.slice(0, n);
  const max = Math.max(...top.map(x=>x.orders||0),1);
  return top.map((x,i)=>{
    const name = labelFn ? labelFn(x) : esc(x.name||'');
    const val  = valFn ? valFn(x) : (fmtN(x.orders)+' 单'+(x.amount!=null?'<i>'+fmtM(x.amount)+'</i>':''));
    return `<div class="ritem">
      <span class="rpos ${i<3?'p'+(i+1):''}">${i+1}</span>
      <span class="rname" title="${esc(x.name||'')}">${name}</span>
      <span class="rval">${val}</span>
      <span class="rbar"><span style="width:${((x.orders||0)/max*100).toFixed(1)}%"></span></span>
    </div>`;
  }).join('');
}

/* 游戏名 → 发布包游戏标识 */
const GAME_LOGO = {
  'diablo 4':'D4','diablo iv':'D4','暗黑4':'D4','暗黑破坏神4':'D4',
  'fc 26':'FC26','fc26':'FC26','ea sports fc 26':'FC26','ea sports fc26':'FC26',
  'fc 27':'FC27','fc27':'FC27','ea sports fc 27':'FC27','ea sports fc27':'FC27',
  'poe2':'POE2','path of exile 2':'POE2','流放之路2':'POE2',
  'mlb 26':'MLB26','mlb26':'MLB26','mlb the show 26':'MLB26',
  'nba 2k27':'NBA2K27','nba2k27':'NBA2K27','nba 2k 27':'NBA2K27',
  'madden nfl 27':'NFL27','nfl 27':'NFL27','nfl27':'NFL27',
  'college football 27':'CFB27','cfb 27':'CFB27','cfb27':'CFB27',
  'dark and darker':'DnD','越来越黑':'DnD',
  'mmoexp':'MMOEXP'};
function gameLogoKey(x){
  const n=String((x&&x.name)||'').trim().toLowerCase();
  const cn=String((x&&x.cnName)||'').trim();
  if(GAME_LOGO[n]) return GAME_LOGO[n];
  if(GAME_LOGO[cn]) return GAME_LOGO[cn];
  if(/暗黑4|暗黑破坏神4/.test(cn)) return 'D4';   /* 只认 4 代，别把暗黑2重制版套上 D4 的标 */
  if(cn.indexOf('足球')>=0) return /27/.test(n+cn)?'FC27':'FC26';
  if(cn.indexOf('棒球')>=0) return 'MLB26';
  if(cn.indexOf('橄榄球')>=0) return /college/i.test(n)?'CFB27':'NFL27';
  if(cn.indexOf('篮球')>=0) return 'NBA2K27';
  if(/poe\s*2|poe2|流放之路\s*2|流放之路2/i.test(n+cn)) return 'POE2';
  return '';   /* POE 一代等没有素材的走首字母占位，不再误用 POE2 的标 */
}
function gameLabel(x){
  const cn=String((x&&x.cnName)||'').trim(), en=String((x&&x.name)||'').trim();
  if(cn && en && cn!==en && cn.toLowerCase().indexOf(en.toLowerCase())<0) return esc(cn)+'<em>'+esc(en)+'</em>';
  return esc(cn||en);
}

/* ---------------- 世界地图 ---------------- */
function loadWorldMap(){
  if(!worldRequest){
    worldRequest = fetch(assetURL('world.json')).then(response => {
      if(!response.ok) throw Error('world map HTTP '+response.status);
      return response.json();
    }).then(world => {
      if(!world?.paths || !world.cent || !Number.isFinite(world.w) || !Number.isFinite(world.h)) throw Error('invalid world map');
      worldData = world;
      return world;
    }).finally(() => { worldRequest = null; });
  }
  return worldRequest;
}
function renderWorldMap(topArr, allArr){
  const renderId = ++mapRender;
  const box = document.getElementById('worldMap');
  if(!box) return;
  if(worldData){ drawWorldMap(box, worldData, topArr, allArr); return; }
  box.textContent = '世界地图加载中…';
  loadWorldMap().then(world => {
    if(renderId === mapRender && box.isConnected) drawWorldMap(box, world, topArr, allArr);
  }).catch(() => {
    if(renderId === mapRender && box.isConnected) box.textContent = '世界地图暂不可用，请查看国家 / 地区排行。';
  });
}
function drawWorldMap(box, world, topArr, allArr){
  const PTH=world.paths, CEN=world.cent;
  const by={};
  allArr.forEach(x=>{ const c=String(x.code||'').toUpperCase(); if(c) by[c]=x; });
  const maxA=Math.max(...allArr.map(x=>x.amount||0),1);
  const maxO=Math.max(...allArr.map(x=>x.orders||0),1);
  const ramp = t => t>=.5?'#0071e3':t>=.18?'#3d8fe6':t>=.06?'#79b4ec':t>=.015?'#b3d5f4':t>=.004?'#d8e8fb':'#ecf4fd';
  let land='', hi='';
  for(const c in PTH){
    if(by[c]) hi += `<path class="wm-c" d="${PTH[c]}" fill="${by[c].amount==null?'#d5d9df':ramp(by[c].amount/maxA)}" data-c="${c}"/>`;
    else land += PTH[c];
  }
  const bub=[];
  topArr.forEach((x,i)=>{
    const c=String(x.code||'').toUpperCase();
    const pt=CEN[c]; if(!pt) return;
    const r=4+17*Math.sqrt((x.orders||0)/maxO);
    bub.push(`<circle class="wm-b" cx="${pt[0]}" cy="${pt[1]}" r="${r.toFixed(1)}" data-c="${c}"/>`);
    if(r>=11){
      /* 大圆圈：代码写在圆内，金额写在圆下方 */
      bub.push(`<text class="wm-t" x="${pt[0]}" y="${(pt[1]+5).toFixed(1)}" text-anchor="middle">${esc(c)}</text>`);
      if(i<5) bub.push(`<text class="wm-t2" x="${pt[0]}" y="${(pt[1]+r+14).toFixed(1)}" text-anchor="middle">${x.amount==null?'暂缺':fmtK(x.amount)}</text>`);
    } else {
      bub.push(`<text class="wm-t2" x="${(pt[0]+r+3).toFixed(1)}" y="${(pt[1]+4).toFixed(1)}">${esc(c)}</text>`);
    }
  });
  box.innerHTML = `<svg class="wm-svg" viewBox="0 0 ${world.w} ${world.h}" preserveAspectRatio="xMidYMid meet">`
    + `<path class="wm-l" d="${land}"/>${hi}${bub.join('')}</svg>`;
  document.getElementById('wmLegend').innerHTML =
    `<span>销售额 低</span><span class="wm-ramp">`
    + ['#ecf4fd','#d8e8fb','#b3d5f4','#79b4ec','#3d8fe6','#0071e3'].map(c=>`<i style="background:${c}"></i>`).join('')
    + `</span><span>高</span>`
    + `<span style="margin-left:auto">圆圈＝订单量，共 ${allArr.length} 个国家 / 地区有订单${KEY==='FC27'?' · 灰色为金额暂缺':''}</span>`;
  const tip=document.getElementById('tip');
  box.querySelectorAll('[data-c]').forEach(el=>{
    el.addEventListener('mouseenter',ev=>{
      const x=by[el.dataset.c]; if(!x) return;
      tip.innerHTML=`<b>${esc(cname(x))}</b> <span style="color:#b9bec7">${esc(String(x.code).toUpperCase())}</span><br>`
        + `订单量：<b>${x.orders==null?'暂缺':fmtN(x.orders)}</b><br>销售额：<b>${x.amount==null?'暂缺':fmtM(x.amount)}</b>`;
      tip.classList.add('on');
    });
    el.addEventListener('mousemove',ev=>{
      tip.style.left=Math.min(window.innerWidth-210, ev.clientX+14)+'px';
      tip.style.top=(ev.clientY+16)+'px';
    });
    el.addEventListener('mouseleave',()=>tip.classList.remove('on'));
  });
}

/* ---------------- 按日维度排行 → 按所选区间求和 ----------------
   dim-daily.js（由 build_dashboard.py 从 data/dim/dim_daily.json 生成）里
   存的是「每一天单独查询后台」得到的维度排行；实测在任意区间上逐日相加
   与后台按该区间直接查询的结果**逐项完全相等**，所以这四个模块可以精确跟随筛选。
   若该文件缺失（例如只拿走 dashboard.html），退回内嵌的全期快照并给出提示。 */
const DIM = (typeof window !== 'undefined' && window.DIM_DAILY) ? window.DIM_DAILY : null;

function dimAgg(){
 if(KEY==='FC27'){const d=!exactPermissionDenied()&&fcSameQuery(fcDetailState.data?.query,fcQuery())?fcDetailState.data:null;if(!d)return null;const q=d.query,rows=k=>(d.dimensions?.[k]||[]).map(x=>({name:fcName(x.key),code:String(x.key||'').trim().toUpperCase(),orders:fcKnown(x,'orders'),amount:fcKnown(x,'revenue_usd'),incomplete:!Number.isFinite(x.orders)||!Number.isFinite(x.revenue_usd)})).sort((a,b)=>(b.orders||0)-(a.orders||0));return {days:Math.round((Date.parse(q.end.slice(0,10))-Date.parse(q.start.slice(0,10)))/86400000)+1,grain:q.grain,hours:q.grain==='hour'?Math.round((Date.parse(q.end.replace(' ','T')+':00Z')-Date.parse(q.start.replace(' ','T')+':00Z'))/3600000)+1:null,from:q.start,to:q.end,country:rows('country'),payStyle:rows('payment'),payDevice:rows('device'),gameRank:[],category:[]};}
 const q=currentSelection(),native=currentExact()?.profile;
 const same=FSBusinessRange.matches(INSIGHTS_SNAPSHOT?.profiles?.[KEY]?.supplement?.period,q);
 const p=exactPermissionDenied()?null:native||(same?INSIGHTS_SNAPSHOT.profiles[KEY]:null);if(!p)return null;
 const d=p.supplement?.dimensions||{},primary=p.dimensions||{};
 const rows=(a)=>Array.isArray(a)?a.map(x=>({...x,amount:x.revenueUsd??x.amount??null,orders:x.orders??null})):[];
 return {days:Math.round((Date.parse(q.end)-Date.parse(q.start))/86400000)+1,from:q.start,to:q.end,
  country:rows(d.countries).map(x=>({...x,code:x.code||x.countryCode||x.name,name:x.name||x.code})),
  gameRank:KEY==='RS'?[]:rows(primary.games),category:KEY==='RS'?[]:rows(primary.productTypes),payStyle:rows(d.payments),payDevice:rows(d.devices)};
}


function renderStructure(){
  if(exactPermissionDenied()){renderExactPermissionFailure();return;}
  const agg = dimAgg();
  const devTitle=document.querySelector('#payDevCard h2');if(devTitle&&devTitle.firstChild)devTitle.firstChild.textContent=KEY==='FC27'?'访问设备':'支付设备';
  const r = agg || {};
  /* 口径提示：四个模块统一跟随上方所选区间 */
  const rg = agg ? (agg.from===agg.to ? agg.from.slice(5) : agg.from.slice(5)+' ~ '+agg.to.slice(5)) : '';
  const hint = agg ? (rg+' · '+(KEY==='FC27'&&agg.grain==='hour'?agg.hours+' 小时':agg.days+' 天')+(KEY==='FC27'&&(!fcPaidComplete(fcDetailState.data)||[...(agg.country||[]),...(agg.payStyle||[]),...(agg.payDevice||[])].some(x=>x.incomplete))?' · 已知子集，来源有缺口':'')) : (document.getElementById('supplement-insights')?.dataset.rangeReadState==='loading'?'待读取':'未提供');
  const sd = document.getElementById('structDesc');
  if(sd) sd.textContent = agg
    ? '跟随所选区间 · '+agg.from+' ~ '+agg.to+'（'+agg.days+' 天）'
    : '跟随所选区间 · 维度待读取或未提供，不沿用全期数据';
  ['gameHint','geoHint','payStyleHint','payDevHint'].forEach(id=>{
    const e=document.getElementById(id); if(e) e.textContent = hint;
  });

  /* ① 游戏 / 品类排行 */
  const gr=(r.gameRank||[]).slice(), cat=r.category||[];
  const glist = gr.length>=2 ? gr : (cat.length>=2 ? cat : gr);
  const cardG=document.getElementById('gameCard');
  if(!glist.length){ cardG.style.display='none'; }
  else{
    cardG.style.display='';
    document.getElementById('gameCardTtl').textContent = gr.length>=2 ? '游戏排行' : '品类排行';
    document.getElementById('gameRank').innerHTML = rankList(glist,10,gameLabel);
    const top = gr.slice().sort((a,b)=>(b.amount||0)-(a.amount||0)).slice(0,10);
    const mx = Math.max(...top.map(x=>x.amount||0),1);
    document.getElementById('gameImgs').innerHTML = top.map(x=>{
      const k=gameLogoKey(x);
      const mon=(String(x.name||'').replace(/[^A-Za-z0-9]/g,'').slice(0,2)||'?').toUpperCase();
      return `<div class="gcard" title="${esc((x.cnName?x.cnName+' ':'')+(x.name||''))} · ${fmtM(x.amount)}">
        <div class="gm">${logoImg(k, '', mon)}</div>
        <div class="gn">${esc(x.cnName||x.name||'')}</div>
        <div class="ga">${fmtM(x.amount)}</div>
        <div class="gs">${fmtN(x.orders)} 单</div>
        <div class="gbar"><span style="width:${((x.amount||0)/mx*100).toFixed(1)}%"></span></div>
      </div>`;
    }).join('') || '<div class="empty" style="grid-column:1/-1">暂无数据</div>';
  }

  /* ② 国家 / 地区 + 世界地图 */
  const arr=(r.country||[]).filter(x=>x && x.code);
  const cardGeo=document.getElementById('geoCard');
  if(!arr.length){ ++mapRender; cardGeo.style.display='none'; }
  else{
    cardGeo.style.display='';
    document.getElementById('geoRank').innerHTML =
      rankList(arr,8,x=>`${esc(cname(x))}<em>${esc(String(x.code).toUpperCase())}</em>`,KEY==='FC27'?x=>`${x.orders==null?'暂缺':fmtN(x.orders)+' 单'}<i>${x.amount==null?'金额暂缺':fcMoney(x.amount)}</i>`:undefined);
    const top=arr.slice().sort((a,b)=>b.orders-a.orders).slice(0,8);
    renderWorldMap(top, arr);
  }

  /* ③ 支付方式 / 支付设备 */
  const ps=r.payStyle||[], pd=r.payDevice||[];
  const c1=document.getElementById('payStyleCard'), c2=document.getElementById('payDevCard');
  if(!ps.length){ c1.style.display='none'; }
  else{
    c1.style.display='';
    const tot=ps.reduce((a,b)=>a+(b.orders||0),0)||1;
    document.getElementById('payStyleList').innerHTML = rankList(ps,8,
      x=>esc(prettyPay(x.name)),
      x=>`${x.orders==null?'暂缺':fmtN(x.orders)+' 单'}<i>${x.orders==null?'占比暂缺':((x.orders||0)/tot*100).toFixed(1)+'%'} · ${KEY==='FC27'?fcMoney(x.amount):fmtM(x.amount)}</i>`);
  }
  if(!pd.length){ c2.style.display='none'; }
  else{
    c2.style.display='';
    const tot=pd.reduce((a,b)=>a+(b.orders||0),0)||1;
    /* 设备占比配色：色相拉开（蓝 / 橙 / 青 / 品红），避免相邻色相在小占比条上难以分辨 */
    const cols=['#0071e3','#e8700c','#0aa2a2','#c6439c'];
    document.getElementById('payDevBox').innerHTML =
      `<div class="devbar">`+pd.map((x,i)=>
        `<span style="width:${((x.orders||0)/tot*100).toFixed(1)}%;background:${cols[i%cols.length]}">${((x.orders||0)/tot*100).toFixed(1)}%</span>`
      ).join('')+`</div><div class="devgrid">`+pd.map((x,i)=>{
        const pc=((x.orders||0)/tot*100).toFixed(1), col=cols[i%cols.length];
        return `<div class="devtile"><div class="dk">${esc(x.name||'-')}</div>
          <div class="dv">${x.orders==null?'暂缺':fmtN(x.orders)}</div>
          <div class="ds">${KEY==='FC27'?'占已展示订单':'占全部订单'} ${x.orders==null?'暂缺':pc+'%'}（合计 ${fmtN(tot)} 单）</div>
          <div class="dbar"><span style="width:${pc}%;background:${col}"></span></div></div>`;
      }).join('')+`</div>`;
  }
}

/* ================= 销售日历 =================
   标注三类节点：
     · 美国常用节日（联邦假日 + 主流消费节日，按年自动推算）
     · 游戏节点（版本 / 赛季更新，可在 CAL_GAME_NODES 里增删）
     · 销量爆发（当日订单 ≥ 前 7 日均量 × 1.8 且 ≥ 30 单，自动识别）
--------------------------------------------------- */
const CAL_GAME_NODES = [
  {d:'2026-09-05', t:'PoE2 更新', p:'POE2 新版本，9/5 起连续 5 天放量（约 4~5 倍）'},
  {d:'2026-07-02', t:'暗黑4 赛季', p:'暗黑4 新赛季，7/2~7/5 订单约 4~6 倍'},
  {d:'2026-09-16', t:'暗黑4 赛季', p:'暗黑4 新赛季，9/16~9/19 订单约 4~9 倍'}
];
function nthDow(y,m,dow,n){            /* 第 n 个星期 dow（n=5 表示最后一个） */
  if(n===5){ let d=new Date(y,m,0).getDate(); while(new Date(y,m-1,d).getDay()!==dow) d--; return d; }
  const first=new Date(y,m-1,1).getDay();
  return 1+((dow-first+7)%7)+(n-1)*7;
}
function easterDate(y){                /* Meeus/Jones/Butcher 算法 */
  const a=y%19,b=Math.floor(y/100),c=y%100,d=Math.floor(b/4),e=b%4,f=Math.floor((b+8)/25),
    g=Math.floor((b-f+1)/3),h=(19*a+b-d-g+15)%30,i=Math.floor(c/4),k=c%4,
    l=(32+2*e+2*i-h-k)%7,m=Math.floor((a+11*h+22*l)/451);
  return [Math.floor((h+l-7*m+114)/31), ((h+l-7*m+114)%31)+1];
}
function isoOf(dt){ return dt.getFullYear()+'-'+pad(dt.getMonth()+1)+'-'+pad(dt.getDate()); }
function usHolidays(y){
  const H={};
  const add=(m,d,t)=>{ H[isoOf(new Date(y,m-1,d))]=t; };
  const off=(m,d,n,t)=>{ H[isoOf(new Date(y,m-1,d+n))]=t; };
  add(1,1,'元旦');           off(1,1,-1,'跨年');
  add(1,nthDow(y,1,1,3),'马丁金');
  add(2,14,'情人节');        add(2,nthDow(y,2,1,3),'总统日');
  add(3,17,'圣帕节');
  const e=easterDate(y);     add(e[0],e[1],'复活节');
  add(5,nthDow(y,5,0,2),'母亲节');  add(5,nthDow(y,5,1,5),'阵亡日');
  add(6,nthDow(y,6,0,3),'父亲节');  add(6,19,'六月节');
  add(7,4,'独立日');
  add(9,nthDow(y,9,1,1),'劳工节');
  add(10,nthDow(y,10,1,2),'哥伦布');
  add(10,31,'万圣节');
  add(11,11,'退伍日');
  const tg=nthDow(y,11,4,4);
  add(11,tg,'感恩节'); off(11,tg,1,'黑五'); off(11,tg,4,'网一');
  add(12,24,'平安夜'); add(12,25,'圣诞节');
  return H;
}
const HEAT = t => t<=0 ? 'var(--surface-2)'
  : t>=.8 ? '#cfe4fb' : t>=.6 ? '#dcecfe' : t>=.4 ? '#e8f3ff' : t>=.2 ? '#f1f8ff' : '#f8fbff';

/* ---------------- 销售日历 · 月份区间（默认最近 6 个月，可自由筛选） ---------------- */
const CAL_PRESETS=[['6','近 6 个月'],['12','近 12 个月'],['ytd','今年'],['all','全部']];
let CAL_RANGE={from:'',to:''}, CAL_OWNER=null;

function shiftMonth(ym,k){
  let y=+ym.slice(0,4), m=+ym.slice(5,7)+k;
  y+=Math.floor((m-1)/12); m=((m-1)%12+12)%12+1;
  return y+'-'+pad(m);
}
const maxM=(a,b)=>a>b?a:b;
/* 数据首尾月之间的「连续」月份列表（不缺月，便于下拉里自由挑区间） */
function calMonthList(){
  const s=rowsInRange(); if(!s.length) return [];
  const lo=s[0].date.slice(0,7), hi=s[s.length-1].date.slice(0,7);
  const out=[]; let ym=lo, guard=0;
  while(ym<=hi && guard++<480){ out.push(ym); ym=shiftMonth(ym,1); }
  return out;
}
function calRange(){
  const all=calMonthList(); if(!all.length) return null;
  const lo=all[0], hi=all[all.length-1];
  let f=CAL_RANGE.from, t=CAL_RANGE.to;
  if(!f && !t){ t=hi; f=shiftMonth(hi,-5); }        /* 默认：最近 6 个月 */
  else if(!f){ f=shiftMonth(t,-5); }                /* 只给了结束月 → 往前推 6 个月 */
  else if(!t){ t=hi; }                              /* 只给了起始月 → 一直到最新 */
  if(f>t){ const x=f; f=t; t=x; }                    /* 填反了自动换过来 */
  if(f<lo) f=lo;
  if(t>hi) t=hi;
  if(f>t) return null;
  const months=all.filter(m=>m>=f && m<=t);
  return {lo, hi, from:f, to:t, months, all};
}
function renderCalBar(){
  const bar=document.getElementById('calBar'); if(!bar) return;
  const r=calRange();
  if(!r){ bar.innerHTML=''; return; }
  const isAll=(r.from===r.lo && r.to===r.hi);
  const atHi=(r.to===r.hi);
  const nearK=k=>atHi && !isAll && r.from===maxM(r.lo, shiftMonth(r.hi,-(k-1)));
  const isYtd=atHi && r.from===maxM(r.lo, r.hi.slice(0,4)+'-01');
  const opt=(v,sel)=>`<option value="${v}"${sel?' selected':''}>${v.slice(0,4)} 年 ${+v.slice(5,7)} 月</option>`;
  bar.innerHTML =
    `<span class="blbl">月份区间</span>`
    + `<select class="hsel msel" id="calFromSel">${r.all.map(v=>opt(v,v===r.from)).join('')}</select>`
    + `<span class="btilde">~</span>`
    + `<select class="hsel msel" id="calToSel">${r.all.map(v=>opt(v,v===r.to)).join('')}</select>`
    + `<span class="bnull"></span>`
    + CAL_PRESETS.map(([k,lb])=>{
        const on = k==='all' ? isAll
          : k==='ytd' ? (isYtd && !isAll)
          : nearK(+k);
        return `<button class="preset${on?' on':''}" data-cp="${k}">${lb}</button>`;
      }).join('')
    + `<span class="binfo">共 ${r.months.length} 个月 · ${r.from} ~ ${r.to}</span>`;
  const fs=document.getElementById('calFromSel'), ts=document.getElementById('calToSel');
  const apply=()=>{ CAL_RANGE={from:fs.value, to:ts.value}; renderCalendar(); };
  fs.onchange=apply; ts.onchange=apply;
  bar.querySelectorAll('[data-cp]').forEach(btn=>{
    btn.onclick=()=>{
      const k=btn.dataset.cp;
      if(k==='all')      CAL_RANGE={from:r.lo, to:r.hi};
      else if(k==='ytd') CAL_RANGE={from:maxM(r.lo, r.hi.slice(0,4)+'-01'), to:r.hi};
      else               CAL_RANGE={from:maxM(r.lo, shiftMonth(r.hi,-(+k-1))), to:r.hi};
      renderCalendar();
    };
  });
}

/* ---------------- 销售日历 · 悬浮弹窗（可钉住） ----------------
   日历是「只读查看」工具：悬停显示当天详情，点击把弹窗钉住（再点 / 点别处取消）。
   两个动作都不改任何筛选状态 —— 结构分析等模块只跟随最上方的日期区间。 */
let CAL_PIN = null;
function calTipEl(){ return document.getElementById('calTip'); }
function calUnpin(){
  CAL_PIN = null;
  const t = calTipEl(); if(t) t.classList.remove('on');
  document.querySelectorAll('.cal-cell.pinned').forEach(n=>n.classList.remove('pinned'));
}
function calShowTip(el, ds, tip){
  const t = calTipEl(); if(!t || !el) return;
  t.innerHTML = tip || '';
  t.classList.add('on');
  const b = el.getBoundingClientRect();
  const w = t.offsetWidth||240, h = t.offsetHeight||120;
  let x = b.right + 10, y = b.top + 4;
  if(x + w > window.innerWidth - 12) x = Math.max(8, b.left - w - 10);
  if(y + h > window.innerHeight - 12) y = Math.max(8, window.innerHeight - h - 12);
  t.style.left = x + 'px'; t.style.top = y + 'px';
}

function renderCalendar(){
  const cal=document.getElementById('calCard'), tblc=document.getElementById('tblCard');
  const secD=document.getElementById('secDetail');
  if(isHour()){
    cal.style.display='none'; tblc.style.display='';
    if(secD) secD.style.display='';
    return;
  }
  cal.style.display=''; tblc.style.display='none';
  if(secD) secD.style.display='none';   /* 日历已在 02 区，按天模式下 04 区没有内容 */
  if(!series().length){ cal.style.display='none'; return; }
  const monthsBox=document.getElementById('calMonths');
  /* 销售日历的「取数」与上方筛选完全脱钩（始终全量），但「呈现」受日历自己的
     月份区间筛选约束；默认展开最近 6 个月，切换目标时复位为默认 */
  if(CAL_OWNER!==KEY){ CAL_OWNER=KEY; CAL_RANGE={from:'',to:''}; }
  const allSeries=rowsInRange();
  document.getElementById('calLegend').innerHTML =
    `<span class="lg">销售额热度</span><span class="wm-ramp">`
    + ['#f8fbff','#f1f8ff','#e8f3ff','#dcecfe','#cfe4fb'].map(c=>`<i style="background:${c};border:1px solid var(--line)"></i>`).join('')
    + `</span>`
    + `<span class="lg"><i class="sw" style="background:#fbf4f6;border-color:var(--line)"></i>周末</span>`
    + `<span class="lg"><i class="dot" style="background:var(--pt-hol)"></i>节日</span>`
    + `<span class="lg"><i class="dot" style="background:var(--pt-node)"></i>游戏节点</span>`
    + `<span class="lg"><i class="dot" style="background:var(--pt-peak)"></i>销量爆发</span>`
    + `<span class="lg" style="color:var(--tx3)">格子内大字＝销售额，小字＝订单量</span>`;
  if(!allSeries.length){
    monthsBox.innerHTML='<div class="empty">暂无数据</div>';
    document.getElementById('calHint').textContent='';
    document.getElementById('calNote').textContent='';
    return;
  }
  /* 日历按「整月」呈现；by 保留全部数据，只渲染所选月份区间内的整月 */
  const tdy=todayStr();
  const range=calRange();
  renderCalBar();
  if(!range) return;
  const by={}; allSeries.forEach(r=>{ by[r.date]=r; });
  const all=allSeries, peak={};
  for(let i=7;i<all.length;i++){
    const m=all.slice(i-7,i).reduce((s,q)=>s+q.orders,0)/7;
    if(m>0 && all[i].orders>=30 && all[i].orders/m>=1.8) peak[all[i].date]=+(all[i].orders/m).toFixed(1);
  }
  /* 热度刻度按「当前所选月份区间」内的最大值，保证区间内对比度 */
  const mset={}; range.months.forEach(m=>{ mset[m]=1; });
  let maxA=1;
  for(const ds in by){ if(mset[ds.slice(0,7)] && by[ds].amount>maxA) maxA=by[ds].amount; }
  const holCache={};
  const CAL_TIP={};               /* 每格的悬浮弹窗内容 */
  const holOf=ds=>{ const y=+ds.slice(0,4); if(!holCache[y]) holCache[y]=usHolidays(y); return holCache[y][ds]; };
  const nodeOf=ds=>{ for(let i=0;i<CAL_GAME_NODES.length;i++) if(CAL_GAME_NODES[i].d===ds) return CAL_GAME_NODES[i]; return null; };

  /* 需要渲染的月份：所选月份区间内的整月 */
  const months=range.months.map(ym=>[+ym.slice(0,4), +ym.slice(5,7)]);

  let html='', cnt=0, holCnt=0, ndCnt=0, pkCnt=0;
  months.forEach(([y,m])=>{
    const days=new Date(y,m,0).getDate(), first=new Date(y,m-1,1).getDay();
    let mO=0, mD=0, cells='';
    for(let i=0;i<first;i++) cells+='<div class="cal-cell pad"></div>';
    for(let d=1;d<=days;d++){
      const ds=y+'-'+pad(m)+'-'+pad(d), wd=new Date(y,m-1,d).getDay();
      const wknd=(wd===0||wd===6), r=by[ds], hol=holOf(ds), node=nodeOf(ds), pk=peak[ds];
      if(r){ mO+=r.orders; mD+=r.amount; cnt++; }
      if(hol) holCnt++;
      if(node) ndCnt++;
      if(pk) pkCnt++;
      const t=r ? r.amount/maxA : 0;
      const cls=['cal-cell'];
      if(wknd) cls.push('wknd');
      if(!r) cls.push('nodata');
      if(pk) cls.push('haspeak');
      if(ds===tdy) cls.push('today');   /* 只标今天；日历不再反映上方筛选 */
      /* 标记只用右上角小圆点，避免文字盖住日期 */
      const dots=[];
      if(pk) dots.push('var(--pt-peak)');
      if(node) dots.push('var(--pt-node)');
      if(hol) dots.push('var(--pt-hol)');
      /* 悬浮小弹窗内容 */
      let tip='<b>'+ds+'</b> <span class="tmuted">'+WD[wd]+(wknd?' · 周末':'')+'</span>';
      if(hol) tip+='<div class="trow"><i style="background:var(--pt-hol)"></i>节日 '+esc(hol)+'</div>';
      if(node) tip+='<div class="trow"><i style="background:var(--pt-node)"></i>游戏节点 '+esc(node.t)+'</div>'
        + '<div class="tsub" style="padding-left:13px">'+esc(node.p)+'</div>';
      if(pk) tip+='<div class="trow"><i style="background:var(--pt-peak)"></i>销量爆发 · 前 7 日均量的 '+pk+' 倍</div>';
      if(r) tip+='<div class="tbig">'+fmtM(r.amount)+'</div><div class="tsub">'
        + fmtN(r.orders)+' 单 · 客单价 '+fmtM(r.orders?r.amount/r.orders:0)+'</div>';
      else tip+='<div class="tsub" style="margin-top:6px">当日无订单</div>';
      tip+='<div class="tsub tdim">点击可钉住弹窗（不影响筛选）</div>';
      CAL_TIP[ds]=tip;
      const bg = r ? HEAT(t) : '';
      cells+=`<div class="${cls.join(' ')}" data-d="${ds}" style="${bg?`background:${bg};`:''}">
        <div class="cd">${d}</div>
        ${dots.length?`<div class="cnodes">${dots.map(c=>`<i style="background:${c}"></i>`).join('')}</div>`:''}
        <div class="cs">${r?fmtK(r.amount):'—'}</div>
        <div class="co">${r?fmtN(r.orders)+' 单':''}</div>
      </div>`;
    }
    const tail=(first+days)%7; if(tail) for(let i=tail;i<7;i++) cells+='<div class="cal-cell pad"></div>';
    html+=`<div class="cal-month">
      <div class="cal-mt">${y} 年 ${m} 月<i>合计 ${fmtN(mO)} 单 · ${fmtK(mD)}</i></div>
      <div class="cal-grid">${['日','一','二','三','四','五','六'].map((w,i)=>
        `<div class="cal-dow ${i===0||i===6?'wknd':''}">${w}</div>`).join('')}${cells}</div>
    </div>`;
  });
  monthsBox.innerHTML=html;
  document.getElementById('calHint').textContent=`${range.from} ~ ${range.to} · ${cnt} 天有订单（所选日期 ${currentSelection().start} 至 ${currentSelection().end}）`;
  document.getElementById('calNote').innerHTML =
    `标注说明：右上角圆点 —— <i class="dot" style="background:var(--pt-hol);margin:0 3px"></i><b>节日</b>＝美国联邦假日 + 主流消费节日（含黑五 / 网一，跨年自动推算，共 ${holCnt} 天）；`
    + `<i class="dot" style="background:var(--pt-node);margin:0 3px"></i><b>游戏节点</b>＝版本 / 赛季更新（${ndCnt} 天）；`
    + `<i class="dot" style="background:var(--pt-peak);margin:0 3px"></i><b>爆发</b>＝当日订单 ≥ 前 7 日均量 × 1.8 且 ≥ 30 单（${pkCnt} 天）。`
    + `日历数据受顶部所选日期约束，月份控件只调整这段数据的呈现；鼠标悬停看当天详情，点击可把弹窗钉住 —— <b>日历、曲线及组内对比均采用顶部日期范围</b>，四个结构模块只跟随最上方的日期区间。`;
  /* 悬停 → 悬浮小弹窗（替代原生 title）；点击 → 钉住 / 取消钉住。
     ⚠ 关键：点格子**不改动任何筛选状态**（旧版会把 CUSTOM 改成当天并 refresh，
     导致「结构分析」跟着日历走）。结构分析只跟随最上方的日期区间。 */
  monthsBox.querySelectorAll('[data-d]').forEach(el=>{
    const ds=el.dataset.d;
    if(CAL_PIN===ds) el.classList.add('pinned');
    el.onmouseenter=()=>{ if(CAL_PIN) return; calShowTip(el, ds, CAL_TIP[ds]); };
    el.onmousemove=ev=>{
      if(CAL_PIN) return;
      const t=calTipEl(); if(!t) return;
      const w=t.offsetWidth||240, h=t.offsetHeight||120;
      let x=ev.clientX+16, y=ev.clientY+16;
      if(x+w>window.innerWidth-12) x=ev.clientX-w-16;
      if(y+h>window.innerHeight-12) y=ev.clientY-h-16;
      t.style.left=Math.max(8,x)+'px'; t.style.top=Math.max(8,y)+'px';
    };
    el.onmouseleave=()=>{ if(CAL_PIN) return; const t=calTipEl(); if(t) t.classList.remove('on'); };
    el.onclick=ev=>{
      ev.stopPropagation();
      if(CAL_PIN===ds){ calUnpin(); return; }
      calUnpin();
      CAL_PIN=ds; el.classList.add('pinned'); calShowTip(el, ds, CAL_TIP[ds]);
    };
  });
  /* 重渲染后恢复仍然存在的钉住项（该月被月份筛选排除则自动取消） */
  if(CAL_PIN){
    const pe=monthsBox.querySelector('.cal-cell[data-d="'+CAL_PIN+'"]');
    if(pe) calShowTip(pe, CAL_PIN, CAL_TIP[CAL_PIN]); else calUnpin();
  }
}

/* ---------------- 组内项目对比表（组内多项目时展示） ---------------- */
function renderCross(){
  const sec = document.getElementById('crossSec');
  const g = GROUPS.find(x=>x.key===GROUP);
  if(!g || (g.profiles||[]).length < 2){ sec.style.display='none'; return; }
  sec.style.display='';
  const compareKeys=(g.profiles||[]).filter(k=>k!=='FC26');
  const range=workspaceCrossRange(compareKeys);
  const rows = compareKeys.map(k=>{
    const p = PROFILES[k]; if(!p) return null;
    const row=(p.series||[]).find(x=>x.date===range.selection.end.slice(0,10)),ld=row?{orders:row.orders,revenueUsd:row.amount,hasData:true}:{},wk=range.values.get(k)||{},cov=p.coverage||{};
    const miss = (cov.missing||[]).length;
    let pill = '<span class="pill ok">正常</span>';
    if((p.errors||[]).length) pill='<span class="pill warn">本次异常</span>';
    else if(miss) pill=`<span class="pill warn">缺 ${miss} 天</span>`;
    if(p.lifecycle==='stopped') pill='<span class="pill stop">已停服</span>';
    else if(p.lifecycle==='planned') pill='<span class="pill warn">筹备/预售</span>';
    return {key:k, name:p.name, lifecycle:p.lifecycle, coverage:cov.to,
      dayOrders:ld.orders, dayRevenue:ld.revenueUsd,
      weekOrders:wk.orders, weekRevenue:wk.revenueUsd,
      weekNew:wk.newCustomers, weekRepeat:wk.local_repeat_rate, rangeMessage:range.messages.get(k)||(!range.values.has(k)?'正在读取准确区间':''),
      hasData:ld.hasData, raw:pill};
  }).filter(Boolean);
  const LC = {active:'运营中', planned:'筹备/预售', stopped:'已停服', macro:'全站'};
  document.getElementById('crossHint').textContent = `所选日期 ${range.selection.start} 至 ${range.selection.end}（北京时间） · Admin主站区间原值；所选末日为Order历史参考`;;
  const heads={dayOrders:'末日订单（Order参考）',dayRevenue:'末日金额（Order参考）',weekOrders:'所选区间订单',weekRevenue:'所选区间金额',weekNew:'区间新客（Admin参考）',weekRepeat:'期间复购率（用户分析）'};for(const [key,label] of Object.entries(heads)){const th=document.querySelector('#crossTbl th[data-k="'+key+'"]');if(th)th.textContent=label;}document.querySelector('#crossCard > h2').textContent='所选末日及区间项目对比';
  document.querySelector('#crossTbl tbody').innerHTML = rows.map(r=>`<tr>
      <td>${logoImg(r.key,'glogo big')}${esc(r.name)}</td>
      <td style="text-align:right"><span class="pill">${LC[r.lifecycle]||r.lifecycle||'-'}</span></td>
      <td>${r.hasData===false?'<span style="color:#a1a1a6">当日无数据</span>':fmtN(r.dayOrders)}</td>
      <td style="color:#c16a00">${fmtM(r.dayRevenue)}</td>
      <td>${r.weekOrders==null?'未提供':fmtN(r.weekOrders)}</td>
      <td style="color:#c16a00">${r.weekRevenue==null?'未提供':fmtM(r.weekRevenue)}</td>
      <td>${r.weekNew==null?'未提供':fmtN(r.weekNew)}</td>
      <td>${r.weekRepeat?.value==null?'不适用':fmtP(r.weekRepeat.value)}</td>
      <td style="text-align:right">${r.raw} <span style="color:#a1a1a6">${esc(r.coverage||'')}</span>${r.rangeMessage?'<small class="hint"> · '+esc(r.rangeMessage)+'</small>':''}</td>
    </tr>`).join('') || '<tr><td colspan="9" class="empty">暂无数据</td></tr>';
}

/* ---------------- detail table（按天 / 按小时共用） ---------------- */
const TBL_COLS = {
  day: [{k:'date',l:'日期'},{k:'weekday',l:'星期'},{k:'orders',l:'订单量'},{k:'amount',l:'销售额'},
        {k:'aov',l:'客单价'},{k:'dod',l:'环比'},{k:'ma7',l:'7日均量'}],
  hour:[{k:'date',l:'时间'},{k:'idx',l:'时段'},{k:'orders',l:'订单量'},{k:'amount',l:'销售额'},
        {k:'aov',l:'客单价'},{k:'dod',l:'环比'},{k:'ma7',l:'24小时均量'}]
};
function renderTable(){
  if(exactPermissionDenied()){renderExactPermissionFailure();return;}
  const fd=KEY==='FC27'&&fcSameQuery(fcDetailState.data?.query,fcQuery())?fcDetailState.data:null;
  const raw=fd?.fc_dashboard?.trend||[];
  const IH = isHour();
  const rows = KEY==='FC27'?(raw.every(r=>Number.isFinite(r.orders)&&Number.isFinite(r.revenue_usd))?raw.map(r=>({...r,orders:r.orders,amount:r.revenue_usd,...(IH?{day:r.date.slice(0,10),idx:Number(r.date.slice(11,13))}:{})})):[]):rowsInRange();
  const tb = document.querySelector('#tbl tbody');
  document.getElementById('tblTitle').textContent = IH ? '按小时明细' : '销售日历';
  const cols = TBL_COLS[IH?'hour':'day'];
  document.getElementById('tblHead').innerHTML = '<tr>' +
    cols.map(c=>`<th data-k="${c.k}">${c.l}</th>`).join('') + '</tr>';
  if(!rows.length){ tb.innerHTML='<tr><td colspan="7" class="empty">暂无数据</td></tr>'; return; }
  const tdy = todayStr();
  const lastIsNow = IH && !!(P().hourlyMeta||{}).incompleteHour;
  const nBack = IH ? 23 : 6;                       // 滚动均量口径：小时看近 24 点，按天看近 7 天
  const data = rows.map((r,i)=>{
    const prev = i>0?rows[i-1]:null;
    const dod = prev&&prev.orders ? ((r.orders-prev.orders)/prev.orders*100) : null;
    const a = rows.slice(Math.max(0,i-nBack),i+1);
    const wk = WD[weekdayOf(r.day||r.date)];
    return {...r, weekday:wk, aov:r.orders?r.amount/r.orders:0, dod,
            ma7:a.reduce((s,q)=>s+q.orders,0)/a.length,
            provision: IH ? (lastIsNow && i===rows.length-1) : (r.date===tdy)};
  });
  data.sort((x,y)=>{ const a=x[SORT.k], b=y[SORT.k];
    if(typeof a==='number'&&typeof b==='number') return (a-b)*SORT.dir;
    return String(a).localeCompare(String(b))*SORT.dir; });
  tb.innerHTML = data.map(r=>{
    const w=weekdayOf(r.day||r.date);
    const dc = r.dod==null?'flat':(r.dod>0?'up':(r.dod<0?'down':'flat'));
    const dtxt = r.dod==null?'-':(r.dod>0?'+':'')+r.dod.toFixed(1)+'%';
    const tag = r.provision ? (IH?' <span class="pill warn">未过完</span>':' <span class="pill warn">进行中</span>') : '';
    const c2 = IH ? `<td class="${w===0||w===6?'we':'wk'}">${pad(r.idx)}:00</td>`
                  : `<td class="${w===0||w===6?'we':'wk'}">${r.weekday}</td>`;
    return `<tr>
      <td>${esc(r.date)}${tag}</td>
      ${c2}
      <td>${fmtN(r.orders)}</td>
      <td style="color:#ff9500">${fmtM(r.amount)}</td>
      <td>${fmtM(r.aov)}</td>
      <td class="${dc}">${dtxt}</td>
      <td>${r.ma7.toFixed(1)}</td>
    </tr>`;
  }).join('');
  document.querySelectorAll('#tbl th').forEach(th=>{
    th.onclick = ()=>{ const k=th.dataset.k;
      SORT = (SORT.k===k) ? {k, dir:-SORT.dir} : {k, dir:-1};
      renderTable();
      document.querySelectorAll('#tbl th').forEach(t=>t.style.color='');
      th.style.color='#0071e3';
    };
  });
}

/* ---------------- toolbar ---------------- */
const RANGES = [{k:'today',l:'今日数据'},{k:'yesterday',l:'昨日'},{k:7,l:'近7天'},{k:14,l:'近14天'},{k:30,l:'近30天'},
                {k:180,l:'近半年'},{k:365,l:'近一年'},{k:0,l:'全部'}];
const HOUR_RANGES = [{k:24,l:'近24小时'},{k:48,l:'近48小时'},{k:72,l:'近3天'},{k:168,l:'近7天'},
                     {k:336,l:'近14天'},{k:720,l:'近30天'},{k:0,l:'全部'}];
function renderToolbar(){
  rsRenderFilters();shippingRenderFilters();
  const bar = document.getElementById('rangeBar');
  const IH = isHour();
  const mn = dayMin(), mx = dayMax();                 // 日历控件只认日期部分
  const hp = IH ? hourRows() : [];
  const spanH = hp.length ? hoursBetween(hp[0].date, hp[hp.length-1].date)+1 : 0;
  const cst = curCustom(), display=currentSelection(), curK = curRange();

  const grain = `<div class="grain">`
    + `<button data-g="day" class="${IH?'':'on'}">按天</button>`
    + `<button data-g="hour" class="${IH?'on':''}">按小时</button></div><div class="gbar"></div>`;

  const isOn=r=>!cst&&String(r.k)===String(curK);
  /* 小时档位：跨度不够就置灰（留 24h 容差，避免「近30天」因为首日不足整天永远点不动） */
  const isOff = r => IH && r.k!==0 && r.k > 366*24;
  const list = IH ? HOUR_RANGES : RANGES;
  const presets='<label>期间 <select id="business-period">'+list.map(r=>
    '<option value="'+r.k+'"'+(isOn(r)?' selected':'')+(isOff(r)?' disabled':'')+'>'+r.l+'</option>').join('')+
    '<option value="custom"'+(cst?' selected':'')+'>自定义</option></select></label>';
  const align = IH
    ? `<label class="hchk" title="对齐后每组 00:00 即「销售日历」里同一天的开头"><input type="checkbox" id="barAlign"${HALIGN?' checked':''}>对齐「销售日历」口径</label>`
    : '';

  bar.innerHTML = grain + presets + align
    + `<div class="tright">`
    + `<input class="dinput" id="dStart" placeholder="${IH?'YYYY-MM-DD HH':'YYYY-MM-DD'}" value="${display.start||''}">`
    + `<span class="calbtn" title="日历选择">${IC.calendar}<input type="date" id="pickStart" min="${mn}" max="${mx}"></span>`
    + (IH ? `<select class="hsel" id="hStart" title="小时">${hourOpts(cst?cst.start:'')}</select>` : '')
    + `<span class="dtsep">~</span>`
    + `<input class="dinput" id="dEnd" placeholder="${IH?'YYYY-MM-DD HH':'YYYY-MM-DD'}" value="${display.end||''}">`
    + `<span class="calbtn" title="日历选择">${IC.calendar}<input type="date" id="pickEnd" min="${mn}" max="${mx}"></span>`
    + (IH ? `<select class="hsel" id="hEnd" title="小时">${hourOpts(cst?cst.end:'')}</select>` : '')
    + `<button class="applybtn" id="btnApply">应用区间</button>`
    + (IH ? '' : `<button class="preset cmp" id="btnCompareOpen">${IC.swap}区间对比</button>`)
    + `<button class="ghostbtn" id="btnCsv">导出 CSV</button>`
    + `</div>`;

  /* 粒度切换 */
  bar.querySelectorAll('.grain button').forEach(b=>{
    b.onclick = ()=>{
      const g = b.dataset.g;
      if(g===GRAIN) return;
      GRAIN = g; SORT = {k:'date', dir:-1};
      refresh(); renderToolbar();
    };
  });
  /* 预设区间 */
  const period=document.getElementById('business-period');
  period.onchange=()=>{const k=period.value;if(k==='custom'){document.getElementById('dStart').focus();return;}
   selectionAnchor=todayStr();window.FSExactRange.force();workspaceClearRanges();if(IH){HCUSTOM=null;HRANGE=+k;}else{CUSTOM=null;RANGE=['today','yesterday'].includes(k)?k:+k;}
   refresh();renderToolbar();workspaceSync();};
  const ha = document.getElementById('barAlign');
  if(ha) ha.onchange = ()=>{ HALIGN = ha.checked; renderAll(); };

  const ds=document.getElementById('dStart'), de=document.getElementById('dEnd');
  const ps=document.getElementById('pickStart'), pe=document.getElementById('pickEnd');
  const hs=document.getElementById('hStart'), he=document.getElementById('hEnd');
  if(ps) ps.addEventListener('change',()=>{ if(ps.value) ds.value = IH ? ps.value+' '+(hs?hs.value:'00') : ps.value; });
  if(pe) pe.addEventListener('change',()=>{ if(pe.value) de.value = IH ? pe.value+' '+(he?he.value:'23') : pe.value; });
  const apply = ()=>{
    let s=parseDateInput(ds.value), e=parseDateInput(de.value);
    if(IH){                                            // 补上小时（用户没手写时间时用下拉）
      if(s) s = s.length>=13 ? s : s+' '+(hs?hs.value:'00')+':00';
      if(e) e = e.length>=13 ? e : e+' '+(he?he.value:'23')+':00';
    } else {
      if(s) s = s.slice(0,10);
      if(e) e = e.slice(0,10);
    }
    if(!s||!e){
      alert(IH ? '请按 YYYY-MM-DD HH 填写（例：2026-09-20 08，也可只写日期）'
               : '请按 YYYY-MM-DD 格式填写开始与结束日期（也支持 2026/9/5、20260905）');
      return;
    }
    if(s>e){ const t=s; s=e; e=t; }
    const lo='', hi=IH?new Date(Date.now()+8*3600000).toISOString().slice(0,13).replace('T',' ')+':00':todayStr();
    if(lo && s<lo) s=lo;
    if(hi && e>hi) e=hi;
    selectionAnchor=todayStr();window.FSExactRange.force();workspaceClearRanges();if(IH) HCUSTOM={start:s,end:e}; else CUSTOM={start:s,end:e};
    refresh(); renderToolbar();
  };
  document.getElementById('btnApply').onclick = apply;
  [ds,de].forEach(el=>{ if(el) el.addEventListener('keydown',ev=>{ if(ev.key==='Enter') apply(); }); });
  if(!IH) document.getElementById('btnCompareOpen').onclick = openCompare;
  document.getElementById('btnCsv').onclick = ()=>{
    const rows = rowsInRange();
    if(!rows.length){ alert('当前区间没有数据'); return; }
    const csv = '\ufeff' + (IH?'time,orders,amount\n':'date,orders,amount\n')
      + rows.map(r=>`${r.date},${r.orders},${r.amount.toFixed(2)}`).join('\n');
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv],{type:'text/csv'}));
    a.download = IH
      ? `${KEY}_hourly_${rows[0].date.replace(/[: ]/g,'')}_${rows[rows.length-1].date.replace(/[: ]/g,'')}.csv`
      : `${KEY}_${rows[0].date}_${rows[rows.length-1].date}.csv`;
    a.click();
  };
}

/* ---------------- tabs ---------------- */
function renderTabs(){
 const select=document.getElementById('business-scope'),label=select.closest('label');
 label.firstChild.textContent='游戏 ';label.htmlFor=select.id;label.style.whiteSpace='nowrap';select.setAttribute('aria-label','游戏');
 let site=document.getElementById('business-site');
 if(!site){const field=document.createElement('label');field.className='scope-select';field.style.whiteSpace='nowrap';field.htmlFor='business-site';field.append('范围 ');site=document.createElement('select');site.id='business-site';site.style.minWidth='155px';
  for(const [value,name] of businessSites){const option=document.createElement('option');option.value=value;option.textContent=name;site.append(option);}field.append(site);label.before(field);
  site.onchange=()=>{businessSite=site.value;fcFilters.site_group=businessSite==='mmoexp'?'main':'all';businessApplySite();window.FSExactRange.force();workspaceClearRanges();renderTabs();renderAll();workspaceSync();site.focus();};}
 businessApplySite();site.value=businessSite;
 select.replaceChildren();
 if(PROFILES.MMOEXP){const all=document.createElement('option');all.value='MMOEXP';all.textContent='全部';select.append(all);}
 for(const groupKey of ['sports','rpg','general']){const g=GROUPS.find(g=>g.key===groupKey);if(!g)continue;const group=document.createElement('optgroup');group.label=({sports:'球类',rpg:'RPG',general:'综合'})[groupKey];
  for(const key of g.profiles){if(key==='FC26'&&KEY!==key)continue;const option=document.createElement('option');option.value=key;option.textContent=({'FC27_COINS':'金币','FC27_ITEMS':'物品','FC27_BOOSTING':'代练'}[key]||PROFILES[key]?.name||key)+(key==='FC26'?' · 历史':PROFILES[key]?.lifecycle==='stopped'?' · 停服':'');group.append(option);}if(group.children.length)select.append(group);}
 const locked=!['all','mmoexp'].includes(businessSite);select.value=KEY;select.disabled=locked;select.title=locked?'所选网站仅展示 RS；切换范围后可选择其他游戏':'';
 select.onchange=()=>{if(locked)return;KEY=select.value;GROUP=GROUPS.find(g=>g.profiles.includes(KEY)).key;
  window.FSExactRange.force();workspaceClearRanges();clampCustom();renderTabs();renderAll();workspaceSync();select.focus();};
}

/* ---------------- compare modal ---------------- */
function rangeStats(s, e){
  const rows = series().filter(r => r.date >= s && r.date <= e);
  const tot = rows.reduce((a,b)=>a+b.orders,0);
  const amt = rows.reduce((a,b)=>a+b.amount,0);
  let peak = null, best = null;
  rows.forEach(r=>{ if(!peak||r.orders>peak.orders) peak=r; if(!best||r.amount>best.amount) best=r; });
  return {n:rows.length, tot, amt, aov:tot?amt/tot:null,
    dO:rows.length?tot/rows.length:null, dA:rows.length?amt/rows.length:null,
    peak, best, from:rows.length?rows[0].date:null, to:rows.length?rows[rows.length-1].date:null};
}
function cmpFillPreset(sel, startEl, endEl){
  const v = sel.value;
  if(v==='custom') return;
  const mx = dataMax() || todayStr();
  const e = mx, s = shiftDate(mx, -(+v-1));
  startEl.value = s; endEl.value = e;
}
function setupCompare(){
  const ov = document.getElementById('cmpOverlay');
  document.getElementById('cmpIcon').innerHTML = IC.swap;
  const A={sel:document.getElementById('cmpPresetA'), s:document.getElementById('cmpAStart'), e:document.getElementById('cmpAEnd')};
  const B={sel:document.getElementById('cmpPresetB'), s:document.getElementById('cmpBStart'), e:document.getElementById('cmpBEnd')};
  [A,B].forEach(x=> x.sel.addEventListener('change',()=>cmpFillPreset(x.sel,x.s,x.e)));
  cmpFillPreset(B.sel,B.s,B.e);
  A.sel.value='custom';
  if(B.s.value){ A.s.value=shiftDate(B.s.value,-30); A.e.value=shiftDate(B.e.value,-30); }
  document.getElementById('btnCompareRun').onclick = ()=>{
    const as=parseDateInput(A.s.value), ae=parseDateInput(A.e.value);
    const bs=parseDateInput(B.s.value), be=parseDateInput(B.e.value);
    if(!as||!ae||!bs||!be){ alert('四个日期都要按 YYYY-MM-DD 格式填写'); return; }
    runCompare(as,ae,bs,be);
  };
  document.getElementById('btnCompareClose').onclick = ()=>ov.classList.remove('on');
  ov.addEventListener('click',ev=>{ if(ev.target===ov) ov.classList.remove('on'); });
  document.addEventListener('keydown',ev=>{ if(ev.key==='Escape') ov.classList.remove('on'); });
}
function openCompare(){
  document.getElementById('cmpTitle').innerHTML = `${logoImg(KEY,'glogo big')}区间对比 · ${esc(P().name||KEY)}`;
  document.getElementById('cmpOverlay').classList.add('on');
  document.getElementById('btnCompareRun').click();
}
function runCompare(as,ae,bs,be){
  const A = rangeStats(as,ae), B = rangeStats(bs,be);
  const box = document.getElementById('cmpResult');
  if(!A.n && !B.n){ box.innerHTML='<div class="empty">两个区间都没有数据</div>'; return; }
  const delta = (a,b)=>{
    if(a==null||b==null||a===0) return '<span class="flat">-</span>';
    const d=(b-a)/Math.abs(a)*100;
    const cls=d>0?'up':(d<0?'down':'flat');
    return `<span class="${cls}">${d>0?'+':''}${d.toFixed(1)}%</span>`;
  };
  const wd = r => r ? `${esc(r.date)} · ${WD[weekdayOf(r.date)]}` : '-';
  const row = (name, av, bv, d) =>
    `<tr><td>${name}</td><td>${av}</td><td>${bv}</td><td>${d}</td></tr>`;
  box.innerHTML = `<div class="tblwrap"><table><thead><tr>
      <th>指标</th><th><span class="cmp-tagA">区间 A</span> ${as} ~ ${ae}</th>
      <th><span class="cmp-tagB">区间 B</span> ${bs} ~ ${be}</th><th>变化（B vs A）</th></tr></thead>
    <tbody>`
    + row('覆盖天数', A.n+' 天', B.n+' 天', '<span class="flat">-</span>')
    + row('订单总量', fmtN(A.tot), fmtN(B.tot), delta(A.tot,B.tot))
    + row('销售额', fmtM(A.amt), fmtM(B.amt), delta(A.amt,B.amt))
    + row('客单价', fmtM(A.aov), fmtM(B.aov), delta(A.aov,B.aov))
    + row('日均订单', A.dO==null?'-':A.dO.toFixed(1), B.dO==null?'-':B.dO.toFixed(1), delta(A.dO,B.dO))
    + row('日均销售额', fmtM(A.dA), fmtM(B.dA), delta(A.dA,B.dA))
    + row('订单峰值日', A.peak?fmtN(A.peak.orders)+' 单<br><span style="color:#86868b;font-size:11px">'+wd(A.peak)+'</span>':'-',
                     B.peak?fmtN(B.peak.orders)+' 单<br><span style="color:#86868b;font-size:11px">'+wd(B.peak)+'</span>':'-',
                     delta(A.peak?A.peak.orders:null, B.peak?B.peak.orders:null))
    + row('销售额峰值日', A.best?fmtM(A.best.amount)+'<br><span style="color:#86868b;font-size:11px">'+wd(A.best)+'</span>':'-',
                      B.best?fmtM(B.best.amount)+'<br><span style="color:#86868b;font-size:11px">'+wd(B.best)+'</span>':'-',
                      delta(A.best?A.best.amount:null, B.best?B.best.amount:null))
    + `</tbody></table></div>`;
}

/* ---------------- 折叠面板（默认全部收起，点标题展开） ---------------- */
const FOLD_KEYS=['trend','cal','struct','detail','cross'];
const FOLD={trend:0, cal:1, struct:1, detail:1, cross:1};   /* 1 = 已收起；利润率与销售趋势默认展开 */
const CHEV='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" '
  + 'stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>';
function bindFold(sel,k){
  const h=document.querySelector(sel);
  if(!h || h.dataset.fold) return;
  h.dataset.fold=k; h.classList.add('fold-h');
  const sp=document.createElement('span'); sp.className='fchev'; sp.innerHTML=CHEV;
  h.appendChild(sp);
  h.onclick=ev=>{ if(ev.target.closest('a,button,input,select')) return; toggleFold(k); };
}
function toggleFold(k){ FOLD[k]=FOLD[k]?0:1; applyFold();if(k==='cross')renderCross(); }
function foldAll(v){ FOLD_KEYS.forEach(k=>{ FOLD[k]=v?1:0; }); applyFold();if(!v)renderCross(); }
function applyFold(){
  const cl=document.body.classList;
  FOLD_KEYS.forEach(k=>cl.toggle('f-'+k, !!FOLD[k]));
  document.querySelectorAll('.fold-h').forEach(h=>{
    const k=h.dataset.fold; if(!k) return;
    h.classList.toggle('folded', !!FOLD[k]);
    h.setAttribute('aria-expanded', FOLD[k]?'false':'true');
    h.title = FOLD[k] ? '点击展开' : '点击收起';
  });
  syncNav();
}
function initFold(){
  bindFold('#trendCard > h2','trend');
  bindFold('#calCard > h2','cal');
  bindFold('#secStruct','struct');
  bindFold('#secDetail','detail');
  bindFold('#secCross','cross');
  applyFold();
}

/* ---------------- 左侧快捷导航 ---------------- */
const NAV=[['概览','secOverview'],['利润率','pfPane'],['趋势','trendCard'],
           ['日历','calCard'],['结构','secStruct'],['明细','secDetail'],['对比','secCross']];
const NAV_FOLD={pfPane:'trend',trendCard:'trend', calCard:'cal', secStruct:'struct', secDetail:'detail', secCross:'cross'};
const NAV_OFFTIP={calCard:'切到「按天」粒度才有销售日历', secDetail:'切到「按小时」粒度才有明细'};
function anchorOn(id){
  const el=document.getElementById(id);
  return !!(el && el.offsetParent!==null);
}
function renderNav(){
  const nav=document.getElementById('sideNav'); if(!nav) return;
  nav.innerHTML=''
    + NAV.map(([t,id])=>'<button class="navit" data-t="'+id+'"><i></i><span>'+t+'</span></button>').join('')
    + '<div class="navsep"></div>'
    + '<button class="navact" data-all="0">展开全部</button>'
    + '<button class="navact" data-all="1">收起全部</button>';
  nav.querySelectorAll('.navit').forEach(b=>{ b.onclick=()=>navGo(b.dataset.t); });
  nav.querySelectorAll('.navact').forEach(b=>{ b.onclick=()=>foldAll(b.dataset.all==='1'); });
  syncNav();
}
function syncNav(){
  const nav=document.getElementById('sideNav'); if(!nav) return;
  nav.querySelectorAll('.navit').forEach(b=>{
    const id=b.dataset.t, on=anchorOn(id);
    b.classList.toggle('off', !on);
    b.title = on ? (NAV_FOLD[id] && FOLD[id] ? '已收起 · 点击展开并定位' : '') : (NAV_OFFTIP[id] || '当前不可用');
  });
  const y=window.scrollY+140;
  let cur=null;
  NAV.forEach(([,id])=>{
    const el=document.getElementById(id);
    if(el && el.offsetParent!==null && (el.getBoundingClientRect().top+window.scrollY)<=y) cur=id;
  });
  nav.querySelectorAll('.navit').forEach(b=>b.classList.toggle('on', b.dataset.t===cur));
}
function navGo(id){
  if(!anchorOn(id)) return;
  const u=NAV_FOLD[id];
  if(u && FOLD[u]){ FOLD[u]=0; applyFold(); }        /* 收起的先展开再定位 */
  const el=document.getElementById(id);
  requestAnimationFrame(()=>{
    const top=el.getBoundingClientRect().top+window.scrollY-72;
    window.scrollTo({top:Math.max(0,top), behavior:'smooth'});
  });
}
let NAV_TICK=false;
window.addEventListener('scroll', ()=>{
  if(NAV_TICK) return; NAV_TICK=true;
  requestAnimationFrame(()=>{ NAV_TICK=false; syncNav(); });
}, {passive:true});

function renderAll(){
  renderHeader(); renderToolbar();
  kpiCards(); renderProfit(); renderMain();
  renderStructure(); renderCross(); renderTable(); renderCalendar(); renderHourly();
  syncNav();
}
function refresh(){
  renderHeader(); kpiCards(); renderProfit(); renderMain(); renderStructure(); renderCross();
  renderTable(); renderCalendar(); renderHourly();
  syncNav();
}

function init(){
  if(!Object.keys(PROFILES).length){
    document.getElementById('supplement-insights').textContent='尚未取得经营快照，缺失不按零处理。';
    return;
  }
  
  setupCompare();
  const ha = document.getElementById('hourlyAlign');
  if(ha){ha.closest('label').style.display='none';HALIGN=false;}
  renderTabs();
  renderAll();
  renderNav();
  initFold();
  /* 点日历以外的区域 → 取消钉住的弹窗 */
  document.addEventListener('click', ev=>{
    if(CAL_PIN && !ev.target.closest('.cal-cell')) calUnpin();
  });
}
let transactionInitialised=false;let dailyQuery=null;
scope.signal.addEventListener('abort',()=>dailyQuery?.abort.abort(),{once:true});
const transactionWatcher=new FSBusinessSnapshots('/dashboard/fs-home/transactions/',data=>{
 INSIGHTS_SNAPSHOT=data;Object.keys(PROFILES).forEach(k=>delete PROFILES[k]);Object.assign(PROFILES,data.dashboard.profiles);if(PROFILES.MMOEXP)PROFILES.MMOEXP={...PROFILES.MMOEXP,name:'MMOEXP主站'};
 GROUPS.splice(0,GROUPS.length,...data.dashboard.groups.map(g=>g.key==='rpg'?{...g,label:'RPG'}:g));Object.assign(DATA,{snapshotId:data.snapshotId,generatedAt:data.generatedAtShanghai});
 // Registered entries share date queries; the catalog contains no business values.
 for(const [key,name,group] of [["RS","RS","general"],["MAPLESTORY_CLASSIC","MapleStory Classic World","general"],["ARC_RAIDERS","ARC Raiders","general"],["DARK_AND_DARKER","Dark and Darker","rpg"],["WOW_FOREVER","WoW Forever","rpg"],["ARENA_BREAKOUT_INFINITE","暗区突围无限","general"],["COD_BO7","CoD BO7","general"]]) {
  if(!PROFILES[key])PROFILES[key]={name,series:[],hourly:[]};
  let g=GROUPS.find(g=>g.key===group);if(!g){g={key:group,label:group==='general'?'综合游戏 · 全部状态':'RPG',profiles:[]};GROUPS.push(g);}
  if(!g.profiles.includes(key))g.profiles.push(key);
 }
 if(!transactionInitialised){GROUP=GROUPS[0].key;KEY=GROUPS[0].profiles[0];transactionInitialised=true;init();}else if(fsPeriodPolicy().active(currentSelection())){renderTabs();renderAll();}
},state=>{
 const meta=document.getElementById('meta');
 const note=document.getElementById('transaction-status')||document.createElement('div');note.id='transaction-status';note.textContent=(state.status==='fresh'?'':'⚠ 数据过期/不可用 · ')+
  '按需查询 · 今日缓存10分钟，历史区间缓存2小时；历史页面进入或重查时检查 · 读取时间见各来源 · 目录 '+(state.catalogId||'—');
 meta.append(note);scope.snapshotState=state;scope.checkedAt=new Date().toISOString();workspaceSync();
});transactionWatcher.start();let summaryRefreshTimer;function refreshTodayAnchor(){if(RANGE==='today'&&!CUSTOM&&selectionAnchor!==todayStr()){selectionAnchor=todayStr();return true;}return false;}function scheduleSummaryRefresh(data){clearTimeout(summaryRefreshTimer);if(scope.summaryPolling)return;const pending=Object.values(data.sources||{}).some(x=>x.status==='pending');const seconds=pending?30:Math.max(1,((data.clientExpiresAt||Date.now()+900000)-Date.now())/1000+1);summaryRefreshTimer=setTimeout(()=>{if(document.hidden||scope.signal.aborted)return;refreshTodayAnchor();window.FSExactRange.force();workspaceClearRanges();renderAll();},seconds*1000);}scope.signal.addEventListener('abort',()=>clearTimeout(summaryRefreshTimer),{once:true});
window.addEventListener('fs-exact-permission-denied',()=>{
 fcPermissionDenied=true;fcAbort?.abort();fcDrawerAbort?.abort();clearTimeout(fcDetailTimer);fcDetailPending=false;fcDetailState.data=null;fcDrawerData=null;fcDetailState.error='登录或来源权限失效';dailyAbort?.abort();dailyData=null;dailyHost()?.replaceChildren();
 if(fcHost){fcHost.querySelector('dialog')?.close();fcHost.querySelector('.fc-drawer-content')?.replaceChildren();fcDetailDraw();}
 renderExactPermissionFailure();
},{signal:scope.signal});
window.addEventListener('fs-exact-ready',()=>{if(INSIGHTS_SNAPSHOT)refresh();});
window.addEventListener('fs-exact-range',e=>{if(e.detail.key===KEY)refresh();});
window.addEventListener('pageshow', e=>{ if(e.persisted){ location.reload(); } });
/* Aion2 consumes the existing authenticated atomic snapshot and exact-range client. */
(function(root){
 'use strict';
 function classify(key,phase,record,selection){
  if(key!=='AION2')return {state:'hidden',text:''};
  if(phase==='loading')return {state:'loading',text:'Aion2 所选区间正在读取，请稍候。'};
  if(phase==='error')return {state:'error',text:'Aion2 所选区间读取失败，请使用现有重试按钮重试。'};
  const p=record?.supplement,f=p?.filters;
  if(!record||!p||p.status!=='available')return {state:'unavailable',text:'Aion2 所选区间数据尚不可用。'};
  if(p.system!=='admin.p2pah.cn'||String(f?.game)!=='891'||String(f?.pay_status)!=='1'||f?.order_status!=='')
   return {state:'unverified',text:'Aion2 数据来源核验未通过，请稍后重试。'};
  const s=p.period,selectedStart=selection?.start?.slice(0,10),selectedEnd=selection?.end?.slice(0,10);
  if(!s||s.start.slice(0,10)!==selectedStart||s.end.slice(0,10)<selectedEnd)return {state:'loading',text:'Aion2 所选区间正在读取，请稍候。'};
  if(!Number.isFinite(p.metrics?.orders?.value)||!Number.isFinite(p.metrics?.revenueUsd?.value))return {state:'unavailable',text:'Aion2 所选区间数据尚不可用。'};
  const scope=(String(f.site)==='266'?'MMOEXP 主站':'全部网站')+' · 已付款全部订单 · Admin 游戏 891';
  if(p.metrics.orders.value===0&&p.metrics.revenueUsd.value===0)return {state:'empty',text:'所选区间暂无 Aion2 已付款交易。'+scope+'；缺失指标显示“未提供”。'};
  return {state:'available',text:scope+' · 支付时间 '+s.start+' 至 '+s.end+'（结束边界不含）'};
 }
 root.FSAion2Status={classify};
 if(typeof document==='undefined')return;
 const style=document.createElement('style');
 style.textContent='#profileTabs [data-k="AION2"]>svg{width:22px;height:22px;flex:0 0 22px;vertical-align:middle}';
 document.head.append(style);
 let queued=false;
 function render(){
  queued=false;if(typeof KEY==='undefined'||typeof INSIGHTS_SNAPSHOT==='undefined')return;
  let box=document.getElementById('aion2-source-state');
  if(!box){const host=document.getElementById('profileTabs');if(!host)return;box=document.createElement('p');box.id='aion2-source-state';box.className='hint';box.setAttribute('role','status');box.setAttribute('aria-live','polite');box.style.cssText='margin:10px 0;line-height:1.6;overflow-wrap:anywhere;white-space:normal;max-width:100%;min-width:0;box-sizing:border-box';host.after(box);}
  const q=currentSelection(),phase=document.getElementById('supplement-insights')?.dataset.rangeReadState;
  const native=currentExact()?.profile;
  const base=INSIGHTS_SNAPSHOT?.profiles?.[KEY];
  const record=native||(root.FSBusinessRange?.matches(base?.period,q)?base:null);
  const state=classify(KEY,phase,record,q);
  box.hidden=state.state==='hidden';
  if(box.dataset.state!==state.state)box.dataset.state=state.state;
  if(box.textContent!==state.text)box.textContent=state.text;
 }
 function schedule(){if(!queued){queued=true;requestAnimationFrame(render);}}
 new MutationObserver(schedule).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['data-range-read-state']});
 addEventListener('fs-exact-range',schedule);addEventListener('fs-exact-ready',schedule);schedule();
})(typeof window==='undefined'?globalThis:window);
// Only presentation and valid view selections; source math remains untouched.
let workspaceQueued=false,workspaceRestoring=false;
function workspaceValidDate(s){
 if(!/^\d{4}-\d{2}-\d{2}( \d{2}:00)?$/.test(s||''))return false;
 const [y,m,d,h=0]=s.match(/\d+/g).map(Number),v=new Date(0);v.setUTCFullYear(y,m-1,d);v.setUTCHours(h,0,0,0);
 return v.getUTCFullYear()===y&&v.getUTCMonth()===m-1&&v.getUTCDate()===d&&v.getUTCHours()===h;
}
function parseDateInput(v){const s=sourceParseDateInput(v);return workspaceValidDate(s)?s:null;}
// Range views share the existing bounded, authenticated read service.
const workspaceRangeViews={cache:new Map(),fc:null,cross:null};
const workspaceDayShift=(day,n)=>new Date(Date.parse(day+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
const workspaceSamePeriod=(a,b)=>!!a&&!!b&&a.start===b.start&&a.end===b.end;
function workspaceMetric(m,key,unstated=false){const item=m?.[key];if(!item||(Object.hasOwn(item,'status')?item.status!=='available':!unstated))return null;return typeof item.value==='number'&&Number.isFinite(item.value)?item.value:null;}
function workspacePrimaryMetric(p,key){return fsMainSite(p).metrics[key]?.value??null;}
function workspaceRangePeriod(key,s,complete=false){
 if(s.grain!=='day'||!workspaceValidDate(s.start)||!workspaceValidDate(s.end)||s.start.length!==10||s.end.length!==10||s.start>s.end)return null;
 const start=s.start+' 00:00',end=workspaceDayShift(s.end,1)+' 00:00',cutoff=currentExact()?.profile?.key===key?currentExact().profile.period.end:null;
 if(!cutoff||start>=cutoff||(complete&&end>cutoff))return null;
 return {start,end:end<cutoff?end:cutoff};
}
function workspaceRangeLive(state){return !scope.signal.aborted&&!exactPermissionDenied()&&state.snapshotId===INSIGHTS_SNAPSHOT?.snapshotId&&!state.abort.signal.aborted;}
function workspaceRangePause(signal){return new Promise(resolve=>{const finish=()=>{clearTimeout(timer);signal.removeEventListener('abort',finish);resolve();},timer=setTimeout(finish,250);signal.addEventListener('abort',finish,{once:true});if(signal.aborted)finish();});}
async function workspaceRangeRead(key,s,analysis,period,state,onWait){
 const id=JSON.stringify([state.snapshotId,key,s.start,s.end,s.grain,analysis||'']);
 if(workspaceRangeViews.cache.has(id))return workspaceRangeViews.cache.get(id);
 const query=new URLSearchParams({profile:key,start:s.start,end:s.end,grain:s.grain,snapshotId:state.snapshotId});if(analysis){query.set('analysis',analysis);query.set('until',period.end);}
 const data=await window.FSExactRange.requestRange(query,state.abort.signal,240000,onWait);
 if(!workspaceRangeLive(state))throw new DOMException('Aborted','AbortError');
 const q=data?.query;
 if(data.schemaVersion!==1||data.status!=='available'||data.baseSnapshotId!==state.snapshotId||data.timezone!=='Asia/Shanghai'||data.currency!=='USD'||data.consistentPeriod!==true||q?.baseSnapshotId!==state.snapshotId||q.profile!==key||q.start!==s.start||q.end!==s.end||q.grain!==s.grain||q.analysis!==(analysis||undefined)||!workspaceSamePeriod(q.period,period))throw Error('区间数据合同不符');
 if(analysis){const a=data.fc27Analytics;if(a?.contractId!=='fc27-order-types-v1'||a.scope!=='all-websites'||a.timezone!=='Asia/Shanghai'||a.currency!=='USD'||!workspaceSamePeriod(a.period,period))throw Error('分类区间合同不符');}
 else {const p=data.profile;if(data.scopeContractId!=='all-websites-order-primary-admin-supplement-v1'||p?.key!==key||!workspaceSamePeriod(p.period,period)||!workspaceSamePeriod(p.primary?.period,period)||!workspaceSamePeriod(p.supplement?.period,period))throw Error('项目区间合同不符');}
 workspaceRangeViews.cache.set(id,data);if(workspaceRangeViews.cache.size>80)workspaceRangeViews.cache.delete(workspaceRangeViews.cache.keys().next().value);return data;
}
function workspaceClearRanges(){
 fcDetailState.key='';
 dailyQuery?.abort.abort();dailyQuery=null;
 workspaceRangeViews.fc?.abort.abort();workspaceRangeViews.cross?.abort.abort();workspaceRangeViews.cache.clear();workspaceRangeViews.fc=null;workspaceRangeViews.cross=null;workspaceRangeViews.crossSeed=null;
}
function workspaceRetryFailedViews(){
 if(scope.signal.aborted||exactPermissionDenied())return;
 const fc=workspaceRangeViews.fc,cross=workspaceRangeViews.cross;
 if(fc?.failed){fc.abort.abort();workspaceRangeViews.fc=null;}
 if(cross?.failed?.size){cross.abort.abort();workspaceRangeViews.crossSeed=cross;workspaceRangeViews.cross=null;}
 workspaceFCTypes();renderCross();
}
scope.root.addEventListener('click',e=>{if(e.target.closest?.('#btnApply,[data-range-retry="true"],[data-workspace-range-retry]'))workspaceRetryFailedViews();});
addEventListener('click',e=>{if(e.target?.id==='refresh')workspaceRetryFailedViews();});
scope.signal.addEventListener('abort',workspaceClearRanges,{once:true});
addEventListener('fs-exact-permission-denied',()=>{workspaceClearRanges();workspaceFCTypes();renderCross();});
function workspaceRecentSeven(){const end=workspaceDayShift(todayStr(),-1);return {start:workspaceDayShift(end,-6),end,grain:'day'};}
function workspaceCrossRange(keys){
 const selection=currentSelection(),snapshotId=INSIGHTS_SNAPSHOT?.snapshotId,id=JSON.stringify([GROUP,selection,keys]);
 if(workspaceRangeViews.cross?.id===id&&(workspaceRangeViews.cross.started||FOLD.cross))return workspaceRangeViews.cross;
 workspaceRangeViews.cross?.abort.abort();
 const seed=workspaceRangeViews.crossSeed;workspaceRangeViews.crossSeed=null;
 const state={id,snapshotId,abort:new AbortController(),selection,values:seed?.id===id?new Map(seed.values):new Map(),messages:new Map(),failed:new Set()};workspaceRangeViews.cross=state;
 if(!snapshotId||exactPermissionDenied()||scope.signal.aborted||FOLD.cross)return state;state.started=true;
 (async()=>{await workspaceRangePause(state.abort.signal);for(const key of keys){
  if(!workspaceRangeLive(state)||workspaceRangeViews.cross!==state)return;
  if(state.values.has(key))continue;
   try{const data=await window.FSExactRange.readSummary(key,selection,state.abort.signal,message=>{if(workspaceRangeLive(state)&&workspaceRangeViews.cross===state){state.messages.set(key,message);renderCross();}});
   if(!workspaceRangeLive(state)||workspaceRangeViews.cross!==state)return;
   const p=data.profile;state.values.set(key,{orders:workspacePrimaryMetric(p,'orders'),revenueUsd:workspacePrimaryMetric(p,'revenueUsd'),newCustomers:fsMainSite(p).metrics.newCustomers.value,local_repeat_rate:fsPeriodRepeat(p,['all','combined'].includes(scope.referenceScope),selection)});state.messages.set(key,data.sources?.Admin?.status==='unavailable'?'Admin读取失败，保留可用参考；见读取时间':data.sources?.Admin?.status==='pending'?'Admin读取中':'');
  }catch(e){if(!workspaceRangeLive(state)||workspaceRangeViews.cross!==state)return;state.failed.add(key);state.messages.set(key,e.message||'读取失败');}
  renderCross();
 }})();return state;
}
function workspaceFCTypes(){
 if(KEY==='FC27'){workspaceRangeViews.fc?.abort.abort();workspaceRangeViews.fc=null;return;}
 let section=document.getElementById('fc-types');if(!section){section=document.createElement('section');section.id='fc-types';document.getElementById('supplement-insights').after(section);}
 const s=currentSelection(),snapshotId=INSIGHTS_SNAPSHOT?.snapshotId,id=JSON.stringify([KEY,snapshotId,s,workspaceRangePeriod(KEY,s)]);
 let state=workspaceRangeViews.fc;
 if(state?.id===id)return;
 state?.abort.abort();state={id,snapshotId,selection:s,abort:new AbortController(),result:null};workspaceRangeViews.fc=state;
 const add=(parent,tag,text)=>{const e=document.createElement(tag);e.textContent=text;parent.append(e);return e;};
 function draw(message){
  if(workspaceRangeViews.fc!==state||scope.signal.aborted)return;
  section.replaceChildren();section.hidden=KEY!=='FC27';if(section.hidden)return;
  add(section,'h2','FC27 分类');
  add(section,'p','所选日期 '+s.start+' 至 '+s.end+' · 北京时间（所选结束日包含在内）');
  const a=state.result;
  if(!a){section.dataset.rangeState=message==='正在读取所选日期分类…'?'loading':'unavailable';add(section,'p',message);if(state.failed){const retry=add(section,'button','重试分类区间');retry.type='button';retry.dataset.workspaceRangeRetry='true';}return;}
  section.dataset.rangeState='available';add(section,'p','Order 原值 · '+a.period.start+' 至 '+a.period.end+'（末端不含，北京时间）');
  const cards=document.createElement('div');cards.className='fc-type-cards';section.append(cards);
  for(const [key,label] of [['coins','金币'],['items','物品'],['boosting','代练']]){
   const c=Array.isArray(a.categories)?a.categories.find(v=>v?.key===key):null,ok=c?.status==='available'&&workspaceSamePeriod(c.period,a.period),valid=v=>typeof v==='number'&&Number.isFinite(v);
   if(key==='boosting'&&(!ok||!valid(c.orders)&&!valid(c.revenueUsd)))continue;
   const card=document.createElement('article');card.dataset.fcType=key;cards.append(card);add(card,'h3',label);
   add(card,'strong',ok&&valid(c.revenueUsd)?'$'+c.revenueUsd.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}):'未提供');
   add(card,'p','订单数 '+(ok&&valid(c.orders)?c.orders.toLocaleString('en-US'):'未提供')+' · 订单数不是商品数量');
  }
 }
 if(KEY!=='FC27'){draw('');return;}
 if(exactPermissionDenied()){draw('读取失败 · 登录或访问权限失效，请重新登录。');return;}
 const period=workspaceRangePeriod('FC27',s);
 if(!period){draw(s.grain==='hour'?'分类准确区间暂只提供按日数据，请切换按天查看。':'所选日期分类未提供，未使用今日快照。');return;}
 const base=INSIGHTS_SNAPSHOT?.fc27Analytics;
 if(base?.contractId==='fc27-order-types-v1'&&base.scope==='all-websites'&&base.timezone==='Asia/Shanghai'&&base.currency==='USD'&&workspaceSamePeriod(base.period,period)){state.result=base;draw();return;}
 draw('正在读取所选日期分类…');
 (async()=>{try{await workspaceRangePause(state.abort.signal);if(!workspaceRangeLive(state)||workspaceRangeViews.fc!==state)return;const data=await workspaceRangeRead('FC27',s,'fc27-categories',period,state,message=>{if(workspaceRangeLive(state)&&workspaceRangeViews.fc===state)draw(message);});
  if(!workspaceRangeLive(state)||workspaceRangeViews.fc!==state)return;state.result=data.fc27Analytics;draw();
 }catch(e){if(!workspaceRangeLive(state)||workspaceRangeViews.fc!==state)return;state.failed=true;draw('所选日期分类读取失败：'+e.message);}})();
}
// Runs in the existing FC mount; no new route, identity, or frontend model secret.
let dailyDate='',dailyData=null,dailyError='',dailyAbort=null,dailyTimer=null,dailyRequest='';
const dailyStateNames={pending:'等待生成',running:'生成中',completed:'已完成',degraded:'已生成事实报告 · AI 或部分数据待补',failed:'生成失败，保留上一版'};
const dailyAINames={configuration_missing:'服务端模型配置未就绪',configuration_invalid:'服务端模型配置无效',succeeded:'DeepSeek 解读已生成',skipped_incomplete_data:'数据不全，未调用模型',unknown_transport:'模型请求结果不确定，未自动重试',unknown_previous_attempt:'前次模型请求结果不确定，未重复调用',unknown_model_error:'模型结果不确定',http_rejected:'模型服务拒绝请求',invalid_response:'模型回复未通过校验',daily_model_limit:'已达当日模型调用上限'};
const dailyErrorNames={source_timeout:'读取源数据超时',source_unavailable:'源数据暂不可用',paid_data_incomplete:'支付日数据不完整',source_snapshot_changed:'生成时数据版本变化，请稍后重试',source_period_mismatch:'源数据统计区间不匹配',process_interrupted:'服务重启中断了本次生成',report_generation_failed:'报告生成失败',another_report_running:'另一份日报正在生成',generation_limit:'生成频率或当日次数已达上限',admin_required:'只有管理员可以重生成',same_origin_required:'请求来源校验未通过',complete_day_required:'请选择过去一年内的完整自然日'};

function dailyHost(){return fcHost?.querySelector('#fc-daily-report');}
function dailyMount(){
 if(exactPermissionDenied())return;
 const review=fcHost?.querySelector('[data-fc-content=review]');if(!review||dailyHost())return;
 const host=document.createElement('article');host.id='fc-daily-report';host.className='fc-card';review.prepend(host);
 host.addEventListener('change',e=>{if(e.target.matches('[data-daily-date],[data-daily-history]')){dailyDate=e.target.value;dailyData=null;dailyLoad();}if(e.target.matches('[data-daily-version]'))dailyLoad(false,e.target.value);});
 host.addEventListener('click',e=>{if(e.target.closest('[data-daily-refresh]'))dailyLoad();});
 if(!dailyDate)dailyDate=new Date(Date.now()+8*3600000-86400000).toISOString().slice(0,10);
 dailyRender();if(!dailyData&&!dailyAbort)dailyLoad();
}
function dailyRender(){
 const host=dailyHost();if(!host)return;const data=dailyData,r=data?.report,a=data?.last_attempt;
 const row=(label,f)=>`<tr><td>${esc(label)}</td><td>${f?.orders??'—'}</td><td>${fcMoney(f?.revenue_usd)}</td><td>${f?.issues??'—'}</td></tr>`;
 host.innerHTML=`<h3>运营报告</h3><p><a href="/dashboard/fs-home/brain/index.html?report_kind=daily#reports">LV决策大脑·日报/周报/月报</a></p><h4>历史日报归档</h4><p>以下为旧系统已保存内容，仅供历史查阅；新报告由 Hermes 生成。</p><div class="fc-actions"><label>日报日期 <input data-daily-date type="date" value="${esc(dailyDate)}" max="${new Date(Date.now()+8*3600000-86400000).toISOString().slice(0,10)}"></label><label>历史日报 <select data-daily-history><option value="${esc(dailyDate)}">选择日期</option>${(data?.history||[]).map(v=>`<option value="${v.day}" ${v.day===dailyDate?'selected':''}>${v.day}</option>`).join('')}</select></label><button type="button" data-daily-refresh>查看状态</button></div><p role="status">${esc(dailyError||(a?dailyStateNames[a.state]||a.state:'该日期没有历史日报'))}${a?.error?'：'+esc(dailyErrorNames[a.error]||'生成暂不可用'):''}</p>${r?`<label>已保存版本 <select data-daily-version>${data.versions.map(v=>`<option value="${v.revision}" ${v.revision===r.revision?'selected':''}>版本 ${v.revision}</option>`).join('')}</select></label><h4>${esc(r.date)} · FC27 经营日报</h4><p>统计：${esc(r.period.start)} 至 ${esc(r.period.end)}（右边界不含，北京时间）<br>数据读取：${esc(r.data_as_of)}；报告生成：${esc(r.generated_at)}<br>来源：${esc(r.source)} · 快照 ${esc(r.snapshot_id)}</p>${fcTable(['范围','订单数','USD 销售额','当前问题标记'],[row('MMOEXP 主站',r.main),row('卫星子站合计',r.satellite),row('总计',r.totals)])}<p>主站客单价：${fcMoney(r.analysis.average_order_usd)}；问题标记占比：${r.analysis.issue_share_pct===null?'暂缺':r.analysis.issue_share_pct+'%'}。${r.comparison?'与前一日日报相比，销售额变化 '+fcMoney(r.comparison.revenue_delta)+'，订单变化 '+r.comparison.orders_delta+'。':'同口径环比暂缺。'}</p>${Object.entries(r.dimensions).map(([key,rows])=>`<h4>主站${key==='platform'?'平台':'产品'}结构</h4>${fcTable(['类别','订单数','USD 销售额','问题标记'],rows.map(v=>row(v.key,v)))}`).join('')}<h4>历史模型解读（归档）</h4><p>${esc(dailyAINames[r.ai.status]||'模型暂不可用')}。${r.ai.status==='succeeded'?esc(r.ai.explanation)+'<br>建议：'+esc(r.ai.next_step)+'<br>依据：'+esc(r.ai.evidence_ref):'本页保留已核算的事实，不生成无依据结论。'}</p><h4>当前履约池</h4><p>${r.backlog?'读取时未结案 '+r.backlog.orders+' 单，涉及 '+fcMoney(r.backlog.revenue_usd)+'；不按日报支付日期截断。':'当前履约池数据不完整，暂不汇总。'}</p><details open><summary>数据范围与待核查事项</summary><ul>${r.warnings.map(w=>`<li>${esc(w)}</li>`).join('')}</ul></details><p>报告编号 ${esc(r.report_id)}；本页只读分析，不执行调价或订单操作。</p>`:''}`;
}
async function dailyLoad(run=false,revision=''){
 dailyAbort?.abort();clearTimeout(dailyTimer);const controller=new AbortController();dailyAbort=controller;dailyError='';
 const query={mode:'fc-daily',date:dailyDate};if(revision)query.revision=revision;
 
 try{const response=await fetch('/dashboard/fs-home/range.json?'+new URLSearchParams(query),{signal:controller.signal,credentials:'same-origin',cache:'no-store'});const data=await response.json();if(!response.ok)throw Error(dailyErrorNames[data.error]||`日报暂不可用（${response.status}）`);if(data.contractId!=='fc-daily-v1'||data.date!==dailyDate)throw Error('日报返回区间不一致');dailyData=data;dailyRender();if(['pending','running'].includes(data.last_attempt?.state))dailyTimer=setTimeout(()=>dailyLoad(),5000);
 }catch(error){if(error.name!=='AbortError'){dailyError=error.message;dailyRender();}}
 finally{if(dailyAbort===controller)dailyAbort=null;}
}
scope.signal.addEventListener('abort',()=>{dailyAbort?.abort();clearTimeout(dailyTimer);},{once:true});

// This fragment runs inside the existing business mount and shares its date/auth lifecycle.
const fcTabs=[['overview','概览'],['trend','利润率与销售趋势'],['structure','结构分析'],['consumption','用户与消费']];
const fcProducts=[['all','全部商品'],['Coins','金币'],['Players','球员卡'],['SBC','SBC'],['Packs','Packs'],['Other','其他']];
const fcPalette=['var(--ac)','#77a5ae','#a68ad7','#d49a50','#d76f86','#8291a7'];
let fcStructureMetric='revenue_usd',fcMoreOpen=false;
const fcLabels={main:'MMOEXP主站',satellite:'卫星子站',new:'新客',returning:'老客',unknown:'未知',Coins:'金币',Players:'球员卡',Other:'其他',all:'全部'};
let fcHost=null,fcAbort=null,fcDrawerAbort=null,fcDrawerQuery=null,fcDrawerData=null,fcUserView=false,fcDimension='platform',fcPool='paid',fcNote='',fcDetailTimer=null,fcDetailPending=false,fcDetailNextCheck=0;
const fcSetText=(node,text)=>{if(node&&node.textContent!==text)node.textContent=text;};
const fcWait=(ms,signal)=>new Promise((resolve,reject)=>{const cancel=()=>{clearTimeout(timer);reject(new DOMException('Aborted','AbortError'));};const timer=setTimeout(()=>{signal.removeEventListener('abort',cancel);resolve();},ms);if(signal.aborted)cancel();else signal.addEventListener('abort',cancel,{once:true});});
const fcFilters={platform:'all',site_group:businessSite==='mmoexp'?'main':'all',customer:'all',product:'all',bucket:'all'};
for(const [key,values] of Object.entries({platform:['all','PS','XBOX','PC','unknown'],site_group:['all','main','satellite'],customer:['all','new','returning','unknown'],product:fcProducts.map(r=>r[0])})){const v=scope.seed?.['b_fc_'+key];if(values.includes(v))fcFilters[key]=v;}
const fcMoney=v=>v==null?'暂缺':'$'+v.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
const fcName=v=>fcLabels[v]||v;
const fcPaidComplete=d=>!!d?.coverage?.paid_complete&&d.data_status!=='partial';
const fcKnown=(r,k)=>Number.isFinite(r?.[k])?r[k]:Number.isFinite(r?.['known_'+k])?r['known_'+k]:null;
function fcNativeAdminMetrics(query){
 if(exactPermissionDenied()||['platform','product','customer','bucket'].some(k=>query[k]!=='all')||query.pool!=='paid')return null;
 const exact=currentExact(),profile=exact?.profile,admin=profile?.supplement,selection=currentSelection(),filters=admin?.filters;
 if(profile?.key!=='FC27'||admin?.status!=='available'||admin.system!=='admin.p2pah.cn'||admin.currency!=='USD'||!String(admin.endpoint||'').endsWith('/orderStaticsDetailByEs')||!filters)return null;
 if(String(filters.game)!=='1327'||String(filters.pay_status)!=='1'||filters.order_status!==''||['cid','product_type','client','country_code','pay_type','discount_code'].some(k=>filters[k]!=null&&filters[k]!==''))return null;
 if(!['start','end','grain'].every(k=>exact.query?.[k]===selection[k]&&selection[k]===query[k]))return null;
 if(query.grain==='hour'){
  const stamp=v=>{
   if(typeof v!=='string'||!/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(v))return NaN;
   const value=Date.parse(v.replace(' ','T')+':00Z');
   return Number.isFinite(value)&&new Date(value).toISOString().slice(0,16).replace('T',' ')===v?value:NaN;
  };
  if(admin.period?.start!==profile.period?.start||admin.period?.end!==profile.period?.end)return null;
  const start=stamp(query.start),last=stamp(query.end),from=stamp(admin.period?.start),to=stamp(admin.period?.end),limit=last+3600000;
  if(![start,last,from,to].every(Number.isFinite)||!query.start.endsWith(':00')||!query.end.endsWith(':00')||last<start||from!==start||to<=from||to>limit)return null;
  const requested=exact.query?.period;
  if(requested!=null){
   const requestStart=stamp(requested.start),requestEnd=stamp(requested.end);
   if(![requestStart,requestEnd].every(Number.isFinite)||requestStart!==start||requestEnd<=requestStart||requestEnd>limit||to>requestEnd)return null;
  }else if(to!==limit)return null;
 }else if(!FSBusinessRange.matches(admin.period,query))return null;
 let site;
 if(query.site_group==='all'&&selection.profit_site==='all'&&admin.normalisedScope==='all-websites'&&['',0,'0'].includes(filters.site))site='全部网站';
 else if(query.site_group==='main'&&selection.profit_site==='main'&&admin.normalisedScope==='main-website'&&String(filters.site)==='266'){
  const channels=admin.dimensions?.channels;
  if(!Array.isArray(channels)||(channels.length?channels.length!==1||(channels[0].code||channels[0].name)!=='www.mmoexp.com':admin.metrics?.orders?.value!==0))return null;
  site='MMOEXP主站';
 }else return null;
 return {metrics:admin.metrics||{},site,cutoff:admin.period?.end,capturedAt:admin.capturedAt,stale:!!(admin.stale||exact.stale||exact.sources?.Admin?.stale)};
}
function fcUpdateMetrics(){
 if(KEY!=='FC27')return;
 const denied=exactPermissionDenied();
 const d=!denied&&fcSameQuery(fcDetailState.data?.query,fcQuery())?fcDetailState.data:null,t=d?.fc_dashboard?.totals;
 const metric={revenueUsd:t?.revenue_usd,orders:t?.orders,profitCny:t?.gross_profit_cny,profitMarginPct:t?.gross_margin_pct,averageOrderUsd:t?.orders>0&&Number.isFinite(t.revenue_usd)?t.revenue_usd/t.orders:null};
 const query=fcQuery(),native=fcNativeAdminMetrics(query),nativeKeys=['newCustomers','payingCustomers','newCustomerRevenueUsd','newCustomerSharePct','pureSalesUsd','refundAmountUsd','refundOrders','fulfillmentRatePct','paymentSuccessRatePct','averageCustomerUsd'];
 const exact=currentExact()?.profile;
 const localRepeat=fsPeriodRepeat(exact,query.site_group!=='main',query);
 const nativeRepeat=fsNativeRepeat(native?exact:null);
 if(native){
  for(const key of ['orders','revenueUsd'])metric[key]=native.metrics[key]?.status==='available'?native.metrics[key].value:null;
  metric.averageOrderUsd=metric.orders>0&&Number.isFinite(metric.revenueUsd)?metric.revenueUsd/metric.orders:null;
  const shipping=shippingMetrics(currentExact()?.profile,fcQuery().site_group==='all');
  for(const key of ['profitCny','profitMarginPct'])metric[key]=shipping[key]?.status==='available'?shipping[key].value:null;
 }
 for(const card of document.querySelectorAll('#supplement-insights .fsi-metric')){
  if(denied){
   const label=card.querySelector('small');
   card.querySelector('details')?.replaceWith(label);
   fcSetText(card.querySelector('strong'),'读取失败');
   fcSetText(label,'当前登录或访问权限已失效');
   continue;
  }
  if(card.dataset.metric==='local_repeat_rate'){
   fcSetText(card.querySelector('strong'),localRepeat.value==null?'不适用':localRepeat.value.toFixed(2)+'%');
   fsSetRepeatDetail(card,localRepeat);
   continue;
  }
  if(card.dataset.metric==='native_repeat_rate'){
   fcSetText(card.querySelector('strong'),nativeRepeat.value==null?'未知':nativeRepeat.value.toFixed(2)+'%');
   fcSetText(card.querySelector('small'),'Admin 原生公式未公开'+(native?.cutoff?' · 统计截至 '+native.cutoff:''));
   continue;
  }
  const key=card.dataset.metric,isNative=nativeKeys.includes(key),item=isNative?native?.metrics[key]:null,v=isNative?(item?.status==='available'?item.value:null):metric[key],known=Number.isFinite(v),profit=['profitCny','profitMarginPct'].includes(key),label=card.querySelector('small');
  const formatted=known?(key==='profitCny'?'¥'+v.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2}):key.endsWith('Pct')?v.toFixed(2)+'%':key.endsWith('Usd')?fcMoney(v):fmtN(v)):fcDetailState.error?'读取失败':isNative&&scope.summaryPolling||fcDetailPending&&!d?'待读取':'暂缺';
  fcSetText(card.querySelector('strong'),formatted);
  fcSetText(label,isNative?'Admin原生汇总 · '+(native?native.site+(native.cutoff?' · 统计截至 '+native.cutoff:'')+(native.stale||item?.stale?' · 缓存旧值':'')+(!known?' · 该指标未提供':''):'当前筛选未提供'):profit?'Order发货统计 · 交易时间 · 人民币 · 同一筛选'+(!known?' · 当前细分未提供':''):native?'Admin原生汇总 · '+native.site+' · 统计截至 '+native.cutoff+(native.stale?' · 缓存旧值':''):'Admin已付款订单 · USD · 同一筛选');
 }
 const head=document.querySelector('#supplement-insights .fsi-heading h3');fcSetText(head,'FC27 · '+fcName(fcFilters.product)+' · '+fcName(fcQuery().site_group));
}
function fcRing(records,metric,label,dimension='product'){
 const incomplete=records.filter(r=>!Number.isFinite(r[metric])),unit=metric==='revenue_usd'?'金额':'数量',chartLabel=incomplete.length&&!label.includes('已知')?'已知'+label+'（子集）':label;
 const hint=incomplete.length?`<p class="hint" data-fc-incomplete-chart>缺少完整${unit}：${incomplete.map(r=>esc(r.label||fcName(r.key))).join('、')}。以下仅按已知${unit}计算占比，不代表完整${metric==='revenue_usd'?'销售额':'数量'}占比。</p>`:'';
 const rows=records.map(r=>({...r,[metric]:fcKnown(r,metric)})).filter(r=>Number.isFinite(r[metric])&&r[metric]>0),total=rows.reduce((n,r)=>n+r[metric],0);if(!total)return hint+'<div class="empty">当前范围暂无可展示的'+esc(chartLabel)+'</div>';
 let offset=0;const slices=rows.map((r,i)=>{const start=offset;offset+=r[metric]/total*100;return `${fcPalette[i%fcPalette.length]} ${start}% ${offset}%`;});
 const tag=dimension==='user'?'div':'button',attrs=dimension==='user'?'class="fc-chart-item"':'type="button"';
 return `${hint}<div class="fc-donut-grid"><div class="fc-donut" role="img" aria-label="${esc(chartLabel)}，合计 ${esc(metric==='revenue_usd'?fcMoney(total):fmtN(total))}" style="background:conic-gradient(${slices.join(',')})"><span>${metric==='revenue_usd'?fcMoney(total):fmtN(total)}<small>${esc(chartLabel)}</small></span></div><div class="fc-chart-legend">${rows.map((r,i)=>`<${tag} ${attrs} data-fc-chart-dimension="${dimension}" data-fc-chart-key="${esc(r.key)}"><i style="background:${fcPalette[i%fcPalette.length]}"></i><span>${esc(r.label||fcName(r.key))}</span><b>${metric==='revenue_usd'?fcMoney(r[metric]):fmtN(r[metric])}</b><small>${(r[metric]/total*100).toFixed(1)}%</small></${tag}>`).join('')}</div></div>`;
}
function fcLine(rows,series,label,format=fmtN){
 const container=fcHost?.querySelector('[data-fc-content=structure]'),available=container?.clientWidth||560;const W=Math.max(560,innerWidth>1080?(available-14)/2-40:available-40),H=270,L=70,R=20,T=25,B=40,iw=W-L-R,ih=H-T-B;
 const known=rows.flatMap(r=>series.map(s=>s.get(r))).filter(Number.isFinite);if(!rows.length||!known.length)return '<div class="empty">当前范围暂无'+esc(label)+'；缺失保留为空。</div>';
 const lo=Math.min(0,...known),hi=Math.max(1,...known),span=hi-lo||1,x=i=>L+iw*(rows.length===1?.5:i/(rows.length-1)),y=v=>T+ih-(v-lo)/span*ih;
 let out='';for(let i=0;i<=4;i++){const v=lo+span*i/4,py=y(v);out+=`<line x1="${L}" y1="${py}" x2="${W-R}" y2="${py}" stroke="currentColor" opacity=".12"/><text x="${L-10}" y="${py+4}" text-anchor="end" fill="currentColor" font-size="11">${esc(format(v))}</text>`;}
 for(const [index,s] of series.entries()){let path='';rows.forEach((r,i)=>{const v=s.get(r);if(!Number.isFinite(v)){path='';return;}const point=`${x(i)},${y(v)}`;if(path)out+=`<line x1="${path.split(',')[0]}" y1="${path.split(',')[1]}" x2="${x(i)}" y2="${y(v)}" stroke="${fcPalette[index%fcPalette.length]}" stroke-width="2"/>`;path=point;out+=`<circle cx="${x(i)}" cy="${y(v)}" r="3" fill="${fcPalette[index%fcPalette.length]}"><title>${esc(r.date)} · ${esc(s.label)} ${esc(format(v))}</title></circle>`;});}
 rows.forEach((r,i)=>{if(i%Math.ceil(rows.length/8)===0||i===rows.length-1)out+=`<text x="${x(i)}" y="${H-12}" text-anchor="middle" fill="currentColor" font-size="11">${esc(rows[0]?.date.slice(0,10)===rows[rows.length-1]?.date.slice(0,10)&&r.date.length>10?r.date.slice(11):r.date.slice(5))}</text>`;});
 return `<div class="fc-line"><svg role="img" aria-label="${esc(label)}" viewBox="0 0 ${W} ${H}">${out}</svg></div><div class="fc-line-legend">${series.map((s,i)=>`<span><i style="background:${fcPalette[i%fcPalette.length]}"></i>${esc(s.label)}</span>`).join('')}</div><details class="fc-chart-values"><summary>查看${esc(label)}数据</summary>${fcTable(['日期',...series.map(s=>s.label)],rows.map(r=>`<tr><td>${esc(r.date)}</td>${series.map(s=>`<td>${Number.isFinite(s.get(r))?esc(format(s.get(r))):'暂缺'}</td>`).join('')}</tr>`))}</details>`;
}
// Display-only projection: the selected query and daily financial totals stay intact.
function fcSalesProjection(d){
 const q=d?.query,automatic=q?.grain==='day'&&/^\d{4}-\d{2}-\d{2}$/.test(q.start||'')&&q.start===q.end;
 const rows=automatic?d?.fc_dashboard?.hourly_trend:d?.fc_dashboard?.trend,points=Array.isArray(rows)?rows:[];
 const cutoff=automatic?(d?.source_period?.end||q?.period?.end):null,validCutoff=typeof cutoff==='string'&&/^\d{4}-\d{2}-\d{2} (?:[01]\d|2[0-3]):[0-5]\d$/.test(cutoff);
 const partialHour=validCutoff&&!cutoff.endsWith(':00')&&points[points.length-1]?.date===cutoff.slice(0,13)+':00';
 const cutoffLabel=validCutoff?'统计截至 '+cutoff+(!cutoff.endsWith(':00')?'；最后小时未完整':''):'';
 return {rows:points,grain:automatic?'hour':q?.grain||(isHour()?'hour':'day'),automatic,partialHour,cutoffLabel};
}
function fcDashboardDraw(d){
 const dashboard=d.fc_dashboard,sales=fcSalesProjection(d),rows=sales.rows,categories=(dashboard?.categories||[]).filter(c=>fcFilters.product==='all'||c.key===fcFilters.product),metric=fcStructureMetric,label=metric==='orders'?'订单数':'USD销售额';
 const state=fcHost.querySelector('.fc-state');let classificationNote=state.querySelector('[data-fc-classification-note]');if(dashboard?.coverage?.classification_status==='partial'){if(!classificationNote){classificationNote=document.createElement('span');classificationNote.dataset.fcClassificationNote='';state.append(classificationNote);}classificationNote.textContent=' · 商品身份或完整性待核，分类未完整';}else classificationNote?.remove();
 const structure=fcHost.querySelector('[data-fc-content=structure]');
 const incomplete=categories.some(c=>!Number.isFinite(c[metric]))||rows.some(r=>(r.categories||[]).some(c=>!Number.isFinite(c[metric])))||!fcPaidComplete(d);
 structure.innerHTML=`<div class="row2 eq"><article class="card"><h3>商品分类结构</h3><div class="fc-actions">${[['revenue_usd','销售额'],['orders','订单数']].map(([key,title])=>`<button type="button" data-fc-metric="${key}" aria-pressed="${metric===key}">${title}</button>`).join('')}</div>${fcRing(categories,metric,incomplete?'已知'+label+'（子集）':label)}<p class="hint">每单唯一归属；未识别项保留未知。</p></article><article class="card"><h3>分类${incomplete?'已知':''}${label}趋势${incomplete?'（子集）':''}</h3><p class="hint">跟随当前日期与粒度 · Admin付款时间${incomplete?' · 缺失分类或日期不补零':''}</p>${!rows.length&&sales.automatic?'<div class="empty">小时分类趋势暂缺；未提供可验证的小时数据，缺失不补零。</div>':rows.length===1&&!sales.automatic?'<div class="empty">'+(isHour()?'单小时分类汇总见分类结构。':'单日分类汇总见分类结构；可切换小时查看趋势。')+'</div>':fcLine(rows,categories.map(c=>({label:c.label||fcName(c.key),get:r=>d.coverage?.missing_days?.includes(r.date.slice(0,10))?null:fcKnown(r.categories?.find(v=>v.key===c.key),metric)})),'分类'+label+'趋势',metric==='orders'?fmtN:fcMoney)}</article></div>`;
 if(sales.automatic)structure.querySelector('.row2 > article:last-child .hint')?.prepend('小时趋势 · '+(sales.cutoffLabel?sales.cutoffLabel+' · ':''));
 fcUpdateMetrics();renderProfit();renderMain();renderStructure();
}

function fcRiskOverview(d){
 const r=d.current_risks,ready=r&&['available','partial'].includes(r.status);
 const count=v=>Number.isSafeInteger(v)&&v>=0?String(v):'暂缺';
 const amount=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0?fcMoney(v):'金额暂缺';
 const summary=m=>!ready||!m?'合计暂缺':`${m.orders==null?'已知 ':''}${count(m.orders??m.known_orders)} 单 · ${amount(m.amount_usd??m.known_amount_usd)}${m.amount_usd==null&&m.known_amount_usd!=null?'（已知金额）':''}`;
 const missing=m=>'涉及订单额，不是损失'+(ready&&m&&m.missing_amount_orders>0?`；缺金额 ${count(m.missing_amount_orders)} 单`:'');
 const high=typeof r?.high_amount_usd==='number'&&Number.isFinite(r.high_amount_usd)?`高金额未结案（≥${fcMoney(r.high_amount_usd)}）`:'高金额未结案';
 const waitingNote=['按付款时间起算，非 SLA 判定'];
 if(ready&&r.waiting24?.missing_amount_orders>0)waitingNote.push(`缺金额 ${count(r.waiting24.missing_amount_orders)} 单`);
 if(ready&&r.aging?.unknown_time>0)waitingNote.push(`时间暂缺 ${count(r.aging.unknown_time)} 单，未判定账龄`);
 const groups=[['当前问题单',r?.issues,missing(r?.issues)],['待交付 · 等待至少24小时',r?.waiting24,waitingNote.join('；')],[high,r?.high_amount,ready&&r.high_amount?.unknown_selection_orders>0?`另有 ${count(r.high_amount.unknown_selection_orders)} 单缺金额，未判定是否高金额`:'包含当前资金待处理状态']];
 const rows=groups.map(([label,m,note])=>`<div><b>${esc(label)}</b><span>${esc(summary(m))}</span></div><p class="fc-subtle">${esc(note)}</p>`).join('');
 const aging=ready&&r.aging?`<p class="fc-subtle">待交付账龄：&lt;24h ${count(r.aging.under24)} 单 · 24–72h ${count(r.aging['24to72'])} 单 · ≥72h ${count(r.aging.at_least72)} 单 · 时间暂缺 ${count(r.aging.unknown_time)} 单；其中 ${count(r.aging.created_time_fallback)} 单回退下单时间。</p>`:'';
 const captured=Number.isFinite(Date.parse(r?.as_of))?new Date(r.as_of).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'}):'时点暂缺';
 return `<div class="fc-site-groups" data-fc-current-risks>${rows}</div>${aging}<p class="fc-subtle">${ready?'Admin 当前运营状态 · 读取 '+esc(captured):'当前池完整性或新汇总暂缺'}；不受所选支付日期限制。三组可重叠，不相加。</p><button type="button" data-fc-backlog>查看当前待跟进订单 →</button>`;
}
const fcTable=(heads,rows)=>`<div class="fc-table-wrap"><table><thead><tr>${heads.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.join('')||`<tr><td colspan="${heads.length}">当前筛选暂无记录。</td></tr>`}</tbody></table></div>`;
const fcQuery=(extra={})=>{const q=baseSelection();return {mode:'fc-detail',profile:'FC27',...q,start:q.start,end:q.end,...fcFilters,site_group:businessSite==='mmoexp'?'main':fcFilters.site_group,pool:fcPool,...extra};};
function fcSameQuery(a,b){return !!a&&['start','end','platform','site_group','customer','product','bucket','pool'].every(k=>(a[k]||'all')===(b[k]||'all'))&&(a.grain||'day')===(b.grain||'day');}
const fcDownload=(name,content,type)=>{const a=document.createElement('a'),url=URL.createObjectURL(new Blob([content],{type}));a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};

function fcDetailInit(){
 if(fcHost)return;
 fcHost=document.createElement('section');fcHost.id='fc-detail';document.getElementById('supplement-insights').after(fcHost);
 fcHost.innerHTML=`<div class="fc-toolbar toolbar" role="group" aria-label="FC 分析范围"><label class="scope-select">商品类目 <select data-fc-filter="product" aria-label="FC商品分类">${fcProducts.map(([value,label])=>`<option value="${value}">${label}</option>`).join('')}</select></label><details class="fc-more-filters"><summary>更多筛选</summary><div class="fc-more"><label>游戏区服 <select data-fc-filter="platform" aria-label="FC游戏区服"><option value="all">全部区服</option><option value="PS">PS</option><option value="XBOX">Xbox</option><option value="PC">PC</option><option value="unknown">未知</option></select></label><label class="fc-scope-filter">站点 <select data-fc-filter="site_group" aria-label="FC站点范围"><option value="all">主站 + 卫星子站</option><option value="main">MMOEXP主站</option><option value="satellite">卫星子站合计</option></select></label><label>客户 <select data-fc-filter="customer" aria-label="FC客户类型"><option value="all">全部</option><option value="new">新客</option><option value="returning">老客</option><option value="unknown">未知</option></select></label><label>金额档 <select data-fc-filter="bucket" aria-label="FC金额档"><option value="all">全部</option></select></label></div></details><div class="fc-toolbar-actions"><button type="button" data-fc-retry>更新明细</button><button type="button" data-fc-csv>导出明细</button><button type="button" data-fc-backlog>当前履约订单</button><a href="/dashboard/fs-home/brain/index.html?report_kind=daily#reports">报告中心</a></div><span class="hint">卡片、趋势、结构、消费和订单共用筛选。</span></div><p class="fc-state" role="status" aria-live="polite"></p><div class="fc-filter-tags"></div><div class="fc-panels">${fcTabs.map(([key,label],i)=>`<section id="fc-panel-${key}" aria-label="${label}"><h2 class="sec-head"><span class="sec-num">${String(i+1).padStart(2,'0')}</span><span class="sec-title">${label}</span></h2><div data-fc-content="${key}"></div></section>`).join('')}</div><dialog class="fc-drawer" aria-label="FC订单下钻"><header><h2>订单下钻</h2><button type="button" data-fc-close aria-label="关闭订单抽屉">关闭</button></header><div class="fc-drawer-content"></div></dialog>`;
 const more=fcHost.querySelector('.fc-more-filters');more.open=fcMoreOpen;more.ontoggle=()=>{fcMoreOpen=more.open;rsPositionMore(more);};more.addEventListener('keydown',e=>{if(e.key==='Escape'){more.open=false;more.querySelector('summary').focus();}});
 let fcResizeFrame=0;addEventListener('resize',()=>{rsPositionMore(more);if(KEY==='FC27'){cancelAnimationFrame(fcResizeFrame);fcResizeFrame=requestAnimationFrame(()=>{if(KEY==='FC27'&&!scope.signal.aborted){const d=fcDetailState.data;if(d&&fcSameQuery(d.query,fcQuery()))fcDashboardDraw(d);else{renderProfit();renderMain();}}});}},{signal:scope.signal});
 fcHost.addEventListener('change',e=>{const key=e.target.dataset.fcFilter;if(key){fcFilters[key]=e.target.value;fcDrawerAbort?.abort();fcHost.querySelector('dialog').close();fcDetailState.key='';fcDetailSync();workspaceSync();}});
 fcHost.addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b)return;
  if(b.dataset.fcTab){fcDetailState.tab=b.dataset.fcTab;fcHost.querySelector('#fc-panel-'+b.dataset.fcTab)?.scrollIntoView({behavior:'smooth',block:'start'});workspaceSync();}
  if(b.dataset.fcChartKey&&b.dataset.fcChartDimension!=='user')fcDrill({[b.dataset.fcChartDimension]:b.dataset.fcChartKey,pool:'paid'});
  if(b.dataset.fcMetric){fcStructureMetric=b.dataset.fcMetric;fcDetailDraw();}
  if(b.hasAttribute('data-fc-yesterday')){GRAIN='day';RANGE='yesterday';CUSTOM=null;selectionAnchor=todayStr();renderTabs();renderToolbar();renderAll();fcDetailState.tab='overview';fcDetailState.key='';fcDetailSync();workspaceSync();}
  if(b.dataset.fcDrill!==undefined)fcDrill({bucket:b.dataset.fcDrill,issue:b.dataset.fcIssue||'false',pool:'paid'});
  if(b.hasAttribute('data-fc-backlog'))fcDrill({pool:'current',list:'orders'});
  if(b.dataset.fcOrder!==undefined)fcOrder(b.dataset.fcOrder);
  if(b.hasAttribute('data-fc-return'))fcDrawerRender();
  if(b.hasAttribute('data-fc-close'))fcHost.querySelector('dialog').close();
  if(b.dataset.fcPage)fcDrill({...fcDrawerQuery,page:b.dataset.fcPage});
  if(b.dataset.fcPool){fcPool=b.dataset.fcPool;fcDetailState.key='';fcDetailSync();}
  if(b.dataset.fcView){fcUserView=b.dataset.fcView==='user';fcDetailDraw();}
  if(b.dataset.fcDimension){fcDimension=b.dataset.fcDimension;fcDetailDraw();}
  if(b.dataset.fcSlice)fcDrill({[fcDimension]:b.dataset.fcSlice,pool:'paid'});
  if(b.hasAttribute('data-fc-csv'))fcExportCsv();
  if(b.hasAttribute('data-fc-report'))fcReport();
  if(b.hasAttribute('data-fc-retry')){fcDetailState.key='';fcDetailSync(true);requestCoinProfit(true);}
  if(b.dataset.fcClear){fcFilters[b.dataset.fcClear]='all';fcHost.querySelector(`[data-fc-filter="${b.dataset.fcClear}"]`).value='all';fcDetailState.key='';fcDetailSync();}
 });
 fcHost.querySelector('dialog').addEventListener('close',()=>{fcDrawerAbort?.abort();fcHost.querySelector('[data-fc-retry]')?.focus();});
 const exportStatus=document.createElement('p');
 exportStatus.className='hint';exportStatus.dataset.fcExportStatus='';
 exportStatus.setAttribute('role','status');exportStatus.hidden=true;
 fcHost.querySelector('.fc-state').after(exportStatus);
 exportStatus.dataset.snapshot='';
 scope.signal.addEventListener('abort',()=>{clearTimeout(fcDetailTimer);fcAbort?.abort();fcDrawerAbort?.abort();fcDetailState.data=null;fcDrawerData=null;fcHost?.replaceChildren();},{once:true});
 for(const [key,value]of Object.entries(fcFilters))fcHost.querySelector(`[data-fc-filter="${key}"]`).value=value;
}

function fcDetailShow(){
 if(!fcHost)return;
 const on=KEY==='FC27';fcHost.hidden=!on;
 const body=fcHost.closest('.native-body');body?.classList.toggle('fc-view',on);
 if(!on){clearTimeout(fcDetailTimer);fcAbort?.abort();fcDrawerAbort?.abort();fcDetailPending=false;fcDetailState.key='';fcHost.querySelector('dialog').close();}
 const move=(id,target)=>{const node=document.getElementById(id);if(!node)return;let mark=document.getElementById('fc-origin-'+id);if(on){if(!mark){mark=document.createElement('span');mark.id='fc-origin-'+id;mark.hidden=true;node.before(mark);}if(target&&node.parentNode!==target){if(id==='supplement-insights')target.insertBefore(node,target.querySelector('[data-fc-content]'));else target.append(node);}}else if(mark){mark.after(node);mark.remove();}};
 for(const id of ['sideNav','secStruct','gameCard','secDetail','tblCard','profitWrap','calCard','fc-types','secTrend']){const node=document.getElementById(id);if(node){if(on&&node.dataset.fcPreviousHidden===undefined)node.dataset.fcPreviousHidden=String(node.hidden);node.hidden=on?true:node.dataset.fcPreviousHidden==='true';if(!on)delete node.dataset.fcPreviousHidden;}}
 move('supplement-insights',fcHost.querySelector('#fc-panel-overview'));
 move('trendCard',fcHost.querySelector('#fc-panel-trend'));
 move('geoCard',fcHost.querySelector('#fc-panel-structure'));
 move('payRow',fcHost.querySelector('#fc-panel-structure'));
 move('crossSec',fcHost.querySelector('.fc-panels'));
 const compare=on&&fcFilters.product==='all';for(const id of ['secCross','crossCard','crossSec']){const node=document.getElementById(id);if(node)node.hidden=on&&!compare;}
 if(on)fcUpdateMetrics();
}

async function fcRead(query,signal,onSnapshot){
 const q={...query};
 const deadline=Date.now()+920000;
 do{if(signal.aborted)throw new DOMException('Aborted','AbortError');let r,d;try{r=await fetch('/dashboard/fs-home/range.json?'+new URLSearchParams(q),{signal:AbortSignal.any([signal,AbortSignal.timeout(Math.max(1,Math.min(20000,deadline-Date.now())))]),credentials:'same-origin',cache:'no-store'});if(r.status===401||r.status===403||r.redirected)throw Object.assign(Error('session_denied'),{status:r.status===401?401:403});d=await r.json();}catch(e){if(e.message==='session_denied'||e.message==='protected_read_redirected'){window.dispatchEvent(new CustomEvent('fs-exact-permission-denied',{detail:{status:e.status||403}}));throw e;}if(q.snapshot_id&&e.message==='protected_read_failed_409')throw Error('导出快照已变化，请更新明细后重试。');if(signal.aborted||scope.signal.aborted||q.snapshot_id)throw e;await fcWait(3000,signal);continue;}
  delete q.refresh;
  if(r.status===202||r.status===429){await fcWait(Math.min(30,Math.max(3,d.retryAfter||3))*1000,signal);continue;}
  if(r.status===401||r.status===403){window.dispatchEvent(new CustomEvent('fs-exact-permission-denied',{detail:{status:r.status}}));throw Error('登录或来源权限失效');}
  if(q.snapshot_id&&(r.status===409||r.ok&&d.snapshot_id!==q.snapshot_id))throw Error('导出快照已变化，请更新明细后重试。');
  if(!r.ok||!fcSameQuery(d.query,q)||d.contractId!=='fc27-detail-analytics-v1'||d.query?.start!==q.start||d.query?.end!==q.end||!d.snapshot_id)throw Error('FC明细暂不可用，未将失败显示成零。');
  // Cached data is usable during refresh; only the visible dashboard follows the refresh.
  if(onSnapshot)onSnapshot(d);
  if(onSnapshot&&d.refreshing){await fcWait(10000,signal);continue;}
  return d;
 }while(Date.now()<deadline&&!signal.aborted);throw Error('FC明细读取超时，保留已取得的快照。');
}

function fcDetailSync(refresh=false){
 if(scope.signal.aborted)return;
 if(KEY!=='FC27'){fcDetailShow();return;}
 if(exactPermissionDenied()){fcAbort?.abort();fcDrawerAbort?.abort();fcDetailState.data=null;dailyAbort?.abort();dailyData=null;dailyHost()?.replaceChildren();fcDetailState.error='登录或来源权限失效';fcDetailPending=false;fcDetailDraw();return;}
 fcDetailInit();fcDetailShow();const q=fcQuery(),key=JSON.stringify(q);
 const site=fcHost.querySelector('[data-fc-filter=site_group]');site.value=q.site_group;site.disabled=businessSite==='mmoexp';site.title=site.disabled?'范围已限定为 MMOEXP；切换到全部站点后可细分网站':'';
 if(fcDetailState.key===key&&!refresh&&(fcDetailPending||Date.now()<fcDetailNextCheck))return;
 if(refresh)q.refresh='true';
 clearTimeout(fcDetailTimer);fcAbort?.abort();fcAbort=new AbortController();fcDetailPending=true;fcDetailState.key=key;fcDetailState.error='';kpiCards();renderProfit();
 if(!fcSameQuery(fcDetailState.data?.query,q))fcDetailState.data=null;
 fcDetailDraw();
 const controller=fcAbort;
 const present=d=>{if(scope.signal.aborted||controller!==fcAbort||controller.signal.aborted)return;const previous=fcDetailState.data;fcDetailState.data=d;if(previous?.snapshot_id===d.snapshot_id&&previous.stale===d.stale&&previous.refreshing===d.refreshing&&previous.refresh_error===d.refresh_error&&previous.refresh_phase===d.refresh_phase)return;fcDetailDraw();kpiCards();renderMain();fcDetailShow();workspaceSync();};
 (async()=>{try{await fcRead(q,controller.signal,present);}catch(e){if(scope.signal.aborted||controller!==fcAbort||controller.signal.aborted)return;fcDetailState.error=e.message;if(fcDetailState.data)fcDetailState.data={...fcDetailState.data,stale:true};fcDetailDraw();}finally{if(scope.signal.aborted||controller!==fcAbort||controller.signal.aborted)return;fcDetailPending=false;fcDetailDraw();const d=fcDetailState.data,seconds=fcDetailState.error||d?.refresh_error?60:d?.stale?10:Math.max(1,(Date.parse(d?.as_of)+(d?.refreshSeconds||900)*1000-Date.now())/1000);fcDetailNextCheck=Date.now()+seconds*1000;fcDetailTimer=setTimeout(()=>{if(!document.hidden&&KEY==='FC27')fcDetailSync();},seconds*1000);}})();
}

function fcDetailDraw(){
 if(!fcHost)return;const d=!exactPermissionDenied()&&fcSameQuery(fcDetailState.data?.query,fcQuery())?fcDetailState.data:null;
 fcHost.querySelector('[data-fc-csv]').disabled=!d?.snapshot_id;
 const exportStatus=fcHost.querySelector('[data-fc-export-status]');
 if(exportStatus.dataset.snapshot!==(d?.snapshot_id||'')){exportStatus.hidden=true;exportStatus.textContent='';}
 fcHost.querySelector('.fc-state').textContent=fcDetailState.error||(d?`${d.scope_label} · ${d.query.start} 至 ${d.query.end} · 读取 ${new Date(d.as_of).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})} 北京时间${d.stale?(d.refreshing?(d.refresh_phase==='queued'?' · 显示上次快照，后台排队中':' · 显示上次快照，后台更新中'): ' · 上次快照，尚未更新'):''}${d.data_status==='partial'?' · 部分可用，缺失日不补零':''}${d.refresh_error?' · 最近刷新失败，保留原快照':''}`:'首次读取这个范围，正在读取订单；各分析区块共用同一范围。');
 fcHost.querySelector('.fc-filter-tags').innerHTML=Object.entries(fcFilters).filter(([k,v])=>v!=='all'&&!['platform','site_group'].includes(k)).map(([k,v])=>`<button type="button" data-fc-clear="${k}">${esc(fcName(v))} ×</button>`).join('');
 if(!d){fcUpdateMetrics();for(const [key]of fcTabs.filter(([key])=>key!=='trend'))fcHost.querySelector('[data-fc-content='+key+']').innerHTML=fcDetailState.error?'<button type="button" data-fc-retry>重试 FC 明细</button>':'';renderProfit();renderMain();renderStructure();dailyMount();return;}
 const bucketSelect=fcHost.querySelector('[data-fc-filter=bucket]');if(bucketSelect.options.length===1){for(const b of d.buckets){const option=document.createElement('option');option.value=b.key;option.textContent=b.label;bucketSelect.append(option);}}bucketSelect.value=fcFilters.bucket; // Missing options remain unselected; never silently reset the active query to all.
 for(const option of fcHost.querySelectorAll('[data-fc-filter=customer] option'))if(['new','returning'].includes(option.value))option.disabled=d.customer_status!=='available';
 fcHost.querySelector('[data-fc-content=overview]').innerHTML=`<details class="fc-explanation"><summary>FC明细的数据说明与缺口</summary><p>${esc(d.customer_basis)}；用户按站内客户 ID 去重。</p><p>缺金额 ${d.totals.unpriced_orders} 单；分类按唯一归属统计。</p><p>缺失日期：${esc(d.coverage.missing_days?.join('、')||'无')}；当前未结案池：${d.coverage.backlog_status==='partial'?'部分可用，合计暂缺':'分页读取完成'}。</p><p>当前覆盖 Admin 网站订单，独立分销店铺标识尚未取得。</p></details>`;
 const total=fcPaidComplete(d)?d.totals.orders:null;
 const bucketRows=d.buckets.map(b=>`<tr><td><button type="button" data-fc-drill="${b.key}">${b.key==='unpriced'?'':'$'}${esc(b.label)}</button></td><td>${b.orders==null?'已知 ':''}${fmtN(fcKnown(b,'orders'))}</td><td>${total?(b.orders/total*100).toFixed(1)+'%':'—'}</td>${d.customer_status==='available'?`<td>${b.new}</td><td>${b.returning}</td><td>${b.unknown}</td>`:''}<td>${fcMoney(fcKnown(b,'revenue_usd'))}</td><td><button type="button" data-fc-drill="${b.key}" data-fc-issue="true">${b.issues}</button></td></tr>`);
 const chart=d.buckets.filter(b=>b.key!=='unpriced'&&Number.isFinite(fcKnown(b,'orders'))).map(b=>{const max=Math.max(...d.buckets.map(r=>fcKnown(r,'orders')||0),1);return `<div class="fc-bar-row"><button type="button" data-fc-drill="${b.key}">$${esc(b.label)}</button><div class="fc-bar-track">${d.customer_status==='available'?[['new','新客'],['returning','老客'],['unknown','未知']].map(([key,label])=>`<span data-customer="${key}" style="width:${b[key]/max*100}%" title="${label} ${b[key]} 单"></span>`).join(''):`<span data-customer="unknown" style="width:${fcKnown(b,'orders')/max*100}%" title="订单数 ${fcKnown(b,'orders')}；新老客未验证"></span>`}</div><span>${b.orders==null?'已知 ':''}${fmtN(fcKnown(b,'orders'))}</span></div>`;}).join('');
 const userRows=d.user_buckets.map(b=>`<tr><td>$${esc(b.label)}</td><td>${b.users}</td><td>${fcMoney(fcKnown(b,'revenue_usd'))}</td></tr>`);
 const userBars=d.user_buckets.map(b=>{const max=Math.max(...d.user_buckets.map(x=>x.users||0),1);return `<div class="fc-bar-row"><span>$${esc(b.label)}</span><div class="fc-bar-track"><span style="width:${(b.users||0)/max*100}%" data-customer="new"></span></div><span>${fmtN(b.users)}</span></div>`;}).join('');
 const ring=fcUserView?fcRing(d.user_buckets.map(b=>({...b,key:b.key||b.label,orders:b.users})), 'orders','可识别用户数','user'):fcRing(d.buckets,'orders',fcPaidComplete(d)?'订单数':'已知订单数（子集）','bucket');
 fcHost.querySelector('[data-fc-content=consumption]').innerHTML=`<div class="fc-actions"><button type="button" data-fc-view="order" aria-pressed="${!fcUserView}">按订单金额</button><button type="button" data-fc-view="user" aria-pressed="${fcUserView}">按用户累计</button></div><article class="card"><h3>${fcUserView?'用户累计消费':'订单金额分布'}${fcPaidComplete(d)?'':' · 已知子集'}</h3><p class="fc-subtle">${esc(d.customer_basis)}</p><div class="fc-consumption-grid"><div class="fc-bars">${fcUserView?userBars:chart}${!fcUserView&&d.customer_status==='available'?'<div class="fc-consumption-legend"><span data-customer="new">新客</span><span data-customer="returning">老客</span><span data-customer="unknown">未知</span></div>':''}</div>${ring}</div><details><summary>查看明细表</summary>${fcUserView?fcTable(['累计金额档','可识别用户数','金额小计'],userRows):fcTable(['金额档','订单数','占比',...(d.customer_status==='available'?['新客','老客','未知']:[]),'USD','问题单'],bucketRows)}</details><p>${fcPaidComplete(d)?'':'当前仅已读取订单小计；缺失日期不补零，未提供完整区间占比。'}${fcUserView?`按站内 ID 去重；${d.orders_without_customer_id} 单没有可用客户 ID，跨站同人可能重复。`:'$20 进入 20–40 档。'}</p></article>`;
 fcDashboardDraw(d);
 dailyMount();
 fcDetailShow();
}

async function fcDrill(extra={}){
 fcDrawerAbort?.abort();const controller=fcDrawerAbort=new AbortController();fcDrawerQuery=fcQuery({page:'1',...extra});const dialog=fcHost.querySelector('dialog');if(!dialog.open)dialog.showModal();
 fcHost.querySelector('.fc-drawer-content').textContent='正在读取同一范围的订单…';
 try{const d=await fcRead(fcDrawerQuery,controller.signal);if(!scope.signal.aborted&&!controller.signal.aborted){fcDrawerData=d;fcDrawerRender();}}catch(e){if(!scope.signal.aborted&&!controller.signal.aborted)fcHost.querySelector('.fc-drawer-content').textContent=e.message;}
}
function fcDrawerRender(){
 const d=fcDrawerData;if(!d)return;
 const rows=d.orders.map((r,index)=>`<tr><td><button type="button" data-fc-order="${index}">${esc(r.id)}</button></td><td>${esc(fcName(r.site_group))} / ${esc(r.platform)}<br>${esc(fcName(r.category||r.product))}</td><td>${fcMoney(r.amount_usd)}</td><td>${esc(fcName(r.customer))}</td><td>${r.age_hours==null?'—':r.age_hours+' 小时'}<br>${esc(r.age_basis||'')}</td><td>${esc(r.status)}<br>${esc(r.reason)}</td></tr>`);
 fcHost.querySelector('.fc-drawer-content').innerHTML=`<p>${d.stale?'上次快照 · ':''}${new Date(d.as_of).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})} 北京时间<br>${esc(d.query.start)} 至 ${esc(d.query.end)} · ${d.query.pool==='current'?'当前全部未结案（日期不截断）':'支付日订单'} · ${esc(fcName(d.query.platform))} · ${esc(fcName(d.query.customer))} · 金额档 ${esc(d.query.bucket||'all')}</p>${fcTable(['订单','范围 / 商品','USD','客户','等待','当前状态'],rows)}<div class="fc-pagination"><button type="button" data-fc-page="${d.page-1}" ${d.page===1?'disabled':''}>上一页</button><span>第 ${d.page} 页 · ${d.list_total==null?'已知 '+d.list_known_total+' 单 · 完整总数暂缺':d.list_total+' 单'} · 10 条/页</span><button type="button" data-fc-page="${d.page+1}" ${d.page*10>=(d.list_total??d.list_known_total)?'disabled':''}>下一页</button></div>`;
}
function fcOrder(id){const r=fcDrawerData?.orders[Number(id)];if(!r)return;fcHost.querySelector('.fc-drawer-content').innerHTML=`<button type="button" data-fc-return>← 返回订单列表</button><h3>${esc(r.id)}</h3><dl>${[['范围',fcName(r.site_group)],['平台',r.platform],['商品',fcName(r.category||r.product)],['USD',fcMoney(r.amount_usd)],['客户',fcName(r.customer)],['支付时间',r.paid_at||'暂缺'],['当前状态',r.status],['原因',r.reason],['等待时长',r.age_hours==null?'暂缺':r.age_hours+' 小时'],['优先关注',(r.attention||[]).join('、')||'无已命中规则']].map(([k,v])=>`<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl><a href="/dashboard/tasks/" target="_blank" rel="noopener">到已有任务台记录跟进</a><p>看板跟进不改变订单后台状态。</p>`;}
async function fcExportCsv(){
 const visible=fcDetailState.data,q=fcQuery();
 if(!fcSameQuery(visible?.query,q)||!visible.snapshot_id||exactPermissionDenied())return;
 const status=fcHost.querySelector('[data-fc-export-status]');
 status.textContent='';status.hidden=true;status.dataset.snapshot=visible.snapshot_id;
 try{
  const d=await fcRead({...q,format:'csv',snapshot_id:visible.snapshot_id},scope.signal);
  if(!fcSameQuery(q,fcQuery())||fcDetailState.data?.snapshot_id!==d.snapshot_id||exactPermissionDenied())throw Error('当前范围或快照已变化，请重新导出。');
  const filename=`${d.query.start}_${d.query.end}_${d.snapshot_id}.csv`;
  fcDownload('FC27_'+filename,d.csv,'text/csv;charset=utf-8');
  if(d.dashboard_csv)fcDownload('FC27分类趋势_'+filename,d.dashboard_csv,'text/csv;charset=utf-8');
 }catch(e){if(!scope.signal.aborted&&!exactPermissionDenied()){status.textContent=e.message;status.hidden=false;}}
}
async function fcReport(){
 const reportQuery=fcQuery({mode:'fc-report',page:'1',format:'json'}),reportFilters={...fcFilters};
 const cards=[...document.querySelectorAll('#supplement-insights .fsi-metric')];
 const metricRows=keys=>fcTable(['指标','值','来源与口径'],cards.filter(c=>keys.includes(c.dataset.metric)).map(c=>
  `<tr>${['span','strong','small'].map(tag=>`<td>${esc(c.querySelector(tag).textContent)}</td>`).join('')}</tr>`));
 const core=metricRows(['revenueUsd','orders','profitCny','profitMarginPct','newCustomers','local_repeat_rate','newCustomerSharePct','averageOrderUsd']);
 const supplemental=metricRows(['native_repeat_rate']);
 const status=fcHost.querySelector('.fc-report-status');status.textContent='正在保存同一快照的事实日报…';
 try{const d=await fcRead(reportQuery,scope.signal),r=d.report;
  if(!fcSameQuery(reportQuery,fcQuery())||exactPermissionDenied())throw Error('当前范围或访问权限已变化，请重新导出。');

  const section=(title,records,keyLabel)=>`<h2>${esc(title)}</h2>${fcTable([keyLabel,'数量','USD','问题单'],records.map(x=>`<tr><td>${esc(fcName(x.key||x.label))}</td><td>${x.orders??x.users}</td><td>${fcMoney(x.revenue_usd)}</td><td>${x.issues??'—'}</td></tr>`))}`;
  const text=`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>FC27事实日报 ${esc(r.query.start)}</title><style>body{font:15px system-ui;max-width:1080px;margin:32px auto;padding:0 20px;color:#202a35}table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:9px;border-bottom:1px solid #ddd}h2{margin-top:30px}p{line-height:1.7}pre{white-space:pre-wrap}</style><h1>FC27 · 事实日报</h1><p>${esc(r.query.start)} 至 ${esc(r.query.end)} · ${esc(r.scope_label)}<br>数据读取 ${esc(r.as_of)} · 报告生成 ${esc(r.generated_at)} · 版本 ${esc(r.report_id)}</p><p>当前筛选：${esc(JSON.stringify(reportFilters))}</p><h2>00 核心指标与来源参考</h2>${core}<h3>补充指标</h3>${supplemental}<p>订单 ${r.totals.orders} · USD ${fcMoney(r.totals.revenue_usd)} · 问题 ${r.totals.issues} · 新 / 老 / 未知 ${r.customer_status==='available'?r.totals.new:'待接通'} / ${r.customer_status==='available'?r.totals.returning:'待接通'} / ${r.totals.unknown}</p>${section('01 主站与卫星子站',r.site_groups,'范围')}${section('02 订单金额分档',r.buckets.map(b=>({...b,key:b.label})),'金额档')}${section('02B 用户累计消费',r.user_buckets.map(b=>({...b,key:b.label})),'累计金额档')}<h2>03 当前未结案池</h2><p>${r.backlog_summary?.orders??'暂缺'} 单；涉及 ${fcMoney(r.backlog_summary?.revenue_usd)}，资金待处理 ${r.backlog_summary?.funding??'暂缺'} 单；等待超过 24 小时 ${r.slow_orders??'暂缺'} 单；不按所选支付日期截断。</p>${Object.entries(r.dimensions).map(([key,rows])=>section('结构 · '+key,rows,key)).join('')}<h2>运营备注与跟进</h2><pre>${esc(fcNote||'未填写；不代运营确认。')}</pre><h2>数据说明</h2><p>状态 ${esc(r.data_status)}；缺失日期 ${esc(r.coverage.missing_days?.join('、')||'无')}；积压池 ${esc(r.coverage.backlog_status||'未验证')}。</p><p>${esc(r.customer_basis)}；按站内客户 ID 去重，访客缺标识不造人数。缺 USD ${r.totals.unpriced_orders} 单。原始联系方式、EA 资料及客服备注未导出。当前原因保留待确认。Admin 网站订单按用户本轮口径分主站与卫星子站；独立分销店铺字段未取得，不声称已完整排除。此为规则事实日报，AI未开启。</p></html>`;
  fcDownload(`FC27事实日报_${r.query.start}_${r.report_id}.html`,text,'text/html;charset=utf-8');status.textContent='服务器规则日报已保存 · '+r.report_id+'；已导出含本次人工备注的 HTML。';
 }catch(e){status.textContent=e.message;}
}

function workspaceState(){
 const phase=document.getElementById('supplement-insights')?.dataset.rangeReadState;
 const snapshot=INSIGHTS_SNAPSHOT,selection=currentSelection();
 return {b_site:businessSite,b_group:GROUP,b_profile:KEY,b_grain:GRAIN,b_align:String(HALIGN),b_range:curCustom()?'custom':String(curRange()),b_start:curCustom()?.start||'',b_end:curCustom()?.end||'',
  b_profit_category:shippingCategory,b_profit_site:['all','combined'].includes(scope.referenceScope)?'all':'main',...Object.fromEntries(Object.entries(rsFilters).map(([k,v])=>['b_'+k,v])),fc_tab:KEY==='FC27'?fcDetailState.tab:'',...Object.fromEntries(Object.entries(fcFilters).map(([k,v])=>['b_fc_'+k,v])),b_section:scope.section||'overview',b_metrics:scope.metrics?'all':'core',snapshotId:snapshot?.snapshotId,
  generatedAt:currentExact()?.generatedAt,businessUntil:currentExact()?.profile.period.end,checkedAt:scope.checkedAt,
  phase:phase==='error'?'error':currentExact()?(currentExact().stale?'stale':'available'):phase==='loading'?'loading':scope.snapshotState?.status==='stale'?'stale':scope.snapshotState?.status==='unavailable'?'unavailable':phase||'loading',
  period:selection,details:(currentExact()?'当前指标采用Admin按需读取；上游水位未提供，详情见指标来源。历史图表仍读已发布快照。 · ':'')+document.getElementById('meta')?.textContent};
}
function workspaceApply(s){
 if(!Object.keys(PROFILES).length)return false;
 shippingCategory='-1';businessSite=businessRestoreSite(s);fcFilters.site_group=businessSite==='mmoexp'?'main':'all';rsFilters=rsChecked(s);for(const key of Object.keys(fcFilters)){const v=s['b_fc_'+key]||'all';const options={product:fcProducts.map(r=>r[0]),platform:['all','PS','XBOX','PC','unknown'],site_group:['all','main','satellite'],customer:['all','new','returning','unknown']};fcFilters[key]=key==='bucket'?(/^[a-zA-Z0-9_.-]{1,40}$/.test(v)?v:'all'):(options[key]?.includes(v)?v:'all');}if(fcHost)for(const [k,v]of Object.entries(fcFilters))fcHost.querySelector('[data-fc-filter='+k+']').value=v;workspaceRestoring=true;fcDetailState.tab=fcTabs.some(r=>r[0]===s.fc_tab)?s.fc_tab:'overview';
 const group=GROUPS.find(g=>g.key===s.b_group),p=PROFILES[s.b_profile];
 if(p){KEY=s.b_profile;GROUP=GROUPS.find(g=>g.profiles.includes(KEY))?.key||GROUP;}
 else if(group){GROUP=group.key;KEY=group.profiles[0];}
 businessApplySite();
 if(['day','hour'].includes(s.b_grain))GRAIN=s.b_grain;
 if(['true','false'].includes(s.b_align))HALIGN=s.b_align==='true';
 const list=GRAIN==='hour'?HOUR_RANGES:RANGES,r=s.b_range;
 selectionAnchor=todayStr();if(list.some(x=>String(x.k)===r)){if(GRAIN==='hour')HRANGE=+r;else RANGE=['today','yesterday'].includes(r)?r:+r;CUSTOM=null;}
 
 const valid=workspaceValidDate;
 if((r==='custom'||!list.some(x=>String(x.k)===r))&&valid(s.b_start)&&valid(s.b_end)&&s.b_start<=s.b_end){const q={start:s.b_start,end:s.b_end};if(GRAIN==='hour')HCUSTOM=q;else CUSTOM=q;}
 scope.section=['overview','profit','trend','calendar','structure','detail','compare'].includes(s.b_section)?s.b_section:'overview';scope.metrics=false;
 renderTabs();renderAll();renderToolbar();workspaceRestoring=false;workspaceSync();return true;
}
function requestDailyProfit(){
 if(!INSIGHTS_SNAPSHOT)return;const q=currentSelection(),catalogId=INSIGHTS_SNAPSHOT.catalogId,id=JSON.stringify([KEY,q,catalogId]);
 if(dailyQuery?.id===id)return;dailyQuery?.abort.abort();
 if(q.grain!=='day'||exactPermissionDenied()||!fsProcurementQuery({key:KEY},['all','combined'].includes(scope.referenceScope),q)){dailyQuery=null;return;}
 const state=dailyQuery={id,key:KEY,query:q,abort:new AbortController(),pending:true,history:{schemaVersion:2,contractId:'order-native-daily-margin-v2',snapshotId:catalogId,daily:[]}};
 (async()=>{const deadline=Date.now()+900000;try{
  do{const response=await fetch('/dashboard/fs-home/range.json?'+new URLSearchParams({...q,profile:state.key,mode:'profit-history'}),{credentials:'same-origin',cache:'no-store',redirect:'error',signal:state.abort.signal});
   if(state!==dailyQuery||scope.signal.aborted)return;
   if(response.status===401||response.status===403){state.history.daily=[];window.dispatchEvent(new CustomEvent('fs-exact-permission-denied',{detail:{status:response.status}}));throw Error('登录或来源权限失效');}
   const data=await response.json();
   if(response.status===429){await new Promise(resolve=>setTimeout(resolve,Math.min(10,data.retryAfter||2)*1000));continue;}
   if(!response.ok||data.schemaVersion!==1||data.catalogId!==catalogId||data.query?.profile!==state.key||data.query?.start!==q.start||data.query?.end!==q.end||data.history?.contractId!=='order-native-daily-margin-v2'||!shippingSame(state.key,data.query,q))throw Error('逐日利润读取失败');
   state.history=data.history;state.pending=data.status==='pending';state.error=data.lastError?'部分日期读取失败，缺项保留为空':'';renderProfit();
   if(!state.pending)return;await new Promise(resolve=>setTimeout(resolve,2000));
  }while(Date.now()<deadline&&!state.abort.signal.aborted);
  if(!state.abort.signal.aborted)throw Error('逐日利润读取达到等待上限');
 }catch(e){if(state!==dailyQuery||state.abort.signal.aborted||scope.signal.aborted)return;state.pending=false;state.error=e.message;renderProfit();}})();
}

let coinProfitRead;
function renderCoinProfit(host, state, platform) {
 const status=host.querySelector('[role=status]'), date=host.querySelector('select');
 const rows=state.rows||[];
 const selected=date.value||rows.at(-1)?.key;
 date.replaceChildren(...rows.map(row=>new Option(row.key,row.key)));
 date.disabled=!rows.length;
 if(selected)date.value=selected;
 const day=rows.find(row=>row.key===date.value);
 const row=platform==='all'?day:day?.platform?.find(item=>item.key===platform);
 const volume=host.querySelector('[data-coin-volume]'),profit=host.querySelector('[data-coin-unit-profit]');
 volume.textContent=Number.isFinite(row?.coinsK)?row.coinsK.toLocaleString('zh-CN')+' K':'暂缺';
 profit.textContent=Number.isFinite(row?.profitCnyPer100k)?'¥'+row.profitCnyPer100k.toFixed(2):'暂缺';
 const volumeBasis=host.querySelector('[data-coin-volume-basis]');
 volumeBasis.textContent=row?.coinsKSource==='estimated'?'含成本单价推算':row?.coinsKSource==='actual'?'Order 已完成单实发':'发货数量待核';
 const partial=row?.coinsMissingOrders>0||row?.coinsProfitCoveredK<row?.coinsK;
 const missing=state.missing?.length?'缺订单归档 '+state.missing.join('、'):'';
 status.textContent=state.denied?'同单毛利没有读取权限':state.error?missing||(rows.length?'本次补核未完成，保留已读数据':'读取失败，可重试'):state.pending?'正在读取同单毛利…':partial?'部分已完成单的数量或毛利待核':'';
 host.querySelector('button').hidden=!state.error;
}
function requestCoinProfit(retry=false) {
 const host=fcHost?.querySelector('[data-fc-content=trend]');
 if(KEY!=='FC27'||exactPermissionDenied()){coinProfitRead?.abort.abort();coinProfitRead=null;host?.querySelector('[data-coin-profit]')?.remove();return;}
 if(!host)return;
 const q=fcQuery();
 const supported=q.grain==='day'&&q.site_group!=='satellite'&&q.customer==='all'&&q.bucket==='all'&&q.pool==='paid'&&['all','Coins'].includes(q.product);
 let card=host.querySelector('[data-coin-profit]');
 if(!supported){coinProfitRead?.abort.abort();coinProfitRead=null;card?.remove();return;}
 if(!card){
  host.innerHTML='<article class="card" data-coin-profit aria-label="FC27 金币同单毛利"><h3>FC27 金币同单毛利</h3><p class="hint">MMOEXP 主站，按北京时间付款日</p><label class="scope-select"><span style="flex:none">日期</span> <select style="width:auto;min-width:0" disabled></select></label><div class="row2 eq"><div class="fsi-metric"><span>金币量</span><strong data-coin-volume>暂缺</strong><small data-coin-volume-basis>发货数量待核</small></div><div class="fsi-metric"><span>每 100K 毛利</span><strong data-coin-unit-profit>暂缺</strong><small>按数量和毛利均已核的订单计算</small></div></div><p class="hint">这块怎么读：币价下跌时，同时看发货金币量和每 100K 毛利，再解读美元销售额。</p><p class="hint" role="status"></p><button type="button" hidden>重试同单毛利</button></article>';
  card=host.firstElementChild;
  card.querySelector('select').addEventListener('change',()=>renderCoinProfit(card,coinProfitRead,fcQuery().platform));
  card.querySelector('button').addEventListener('click',()=>requestCoinProfit(true));
 }
 const id=q.start+'/'+q.end;
 const same=coinProfitRead?.id===id;
 if(same&&!retry&&(coinProfitRead.pending||Date.now()<coinProfitRead.expiresAt)){
  if(coinProfitRead.platform!==q.platform){coinProfitRead.platform=q.platform;renderCoinProfit(card,coinProfitRead,q.platform);}
  return;
 }
 coinProfitRead?.abort.abort();
 const state=coinProfitRead={id,rows:same?coinProfitRead.rows:null,abort:new AbortController(),pending:true,platform:q.platform};
 renderCoinProfit(card,state,state.platform);
 const query=new URLSearchParams({start:q.start,end:q.end,gid:'1327',mode:'profit'});
 const signal=AbortSignal.any([state.abort.signal,AbortSignal.timeout(120000)]);
 (async()=>{
  try{
   while(!signal.aborted){
    const response=await fetch('/dashboard/channel-effects/data.json?'+query,{credentials:'same-origin',cache:'no-store',redirect:'error',signal});
    if(response.status===401||response.status===403){state.rows=null;state.denied=true;return;}
    const data=await response.json();
    if(!response.ok||data.actualContract!=='same-order-actual-profit-v1'||data.period?.start!==q.start||data.period?.end!==q.end||!Array.isArray(data.trend)){
     state.missing=data.missingDays;
     throw Error('coin_profit_unavailable');
    }
    state.rows=data.trend;
    if(!data.refreshing){state.error=!!data.costError;return;}
    if(coinProfitRead===state)renderCoinProfit(card,state,state.platform);
    await fcWait(3000,signal);
   }
  }catch(error){state.error=true;}
  finally{
   if(coinProfitRead===state&&!scope.signal.aborted){
    state.pending=false;
    state.expiresAt=q.end===todayStr()&&!state.error&&!state.denied?Date.now()+600000:Infinity;
    renderCoinProfit(card,state,state.platform);
   }
  }
 })();
}
scope.signal.addEventListener('abort',()=>coinProfitRead?.abort.abort(),{once:true});
window.addEventListener('fs-exact-permission-denied',()=>requestCoinProfit(),{signal:scope.signal});

function workspaceSync(){if(scope.signal.aborted||workspaceQueued)return;workspaceQueued=true;requestAnimationFrame(()=>{
 workspaceQueued=false;if(workspaceRestoring)return;
 const root=scope.root;
 requestDailyProfit();workspaceFCTypes();fcDetailSync();requestCoinProfit();rsBacklogSync();
 const grid=root.querySelector('.fsi-metrics');
 const insights=root.getElementById('supplement-insights');
  if(insights&&grid){
   let status=root.getElementById('business-refresh-status');if(!status){status=document.createElement('p');status.id='business-refresh-status';status.className='fsi-note';status.setAttribute('role','status');status.setAttribute('aria-live','polite');insights.before(status);}
   if(status.nextSibling!==insights)insights.before(status);
   const failed=KEY==='FC27'&&fcDetailState.error||scope.summaryError||scope.summary?.sources?.Admin?.status==='unavailable'||procurementRead?.phase==='failed'||procurementRead?.data?.costError||procurementRead?.data?.sourceError;
   const refreshing=KEY==='FC27'&&fcDetailPending||scope.summaryRefreshing||procurementRead?.loading||procurementRead?.data?.refreshing;
   fcSetText(status,refreshing?'刷新中…':failed?(scope.summary||procurementRead?.data?'本次刷新未完成，保留上次读取值；可点更新视图重试。':'本次读取未完成，可点更新视图重试。'):'');
  }
 if(insights&&grid&&!insights.querySelector('.metric-audit')){const audit=document.createElement('details');audit.className='source-details metric-audit';audit.append(document.createElement('summary'));audit.firstChild.textContent='所选区间、指标来源与口径';
  for(const note of insights.querySelectorAll(':scope > p.fsi-note,:scope > [data-exact-range-status]'))audit.append(note);insights.append(audit);
 }
 if(grid){
  if(!root.getElementById('all-metrics')){const button=document.createElement('button');button.id='all-metrics';button.className='metrics-toggle';button.onclick=()=>{scope.metrics=!scope.metrics;workspaceSync();};grid.before(button);}
  const button=root.getElementById('all-metrics');fcSetText(button,scope.metrics?'收起补充指标':'展开补充指标');button.setAttribute('aria-expanded',String(!!scope.metrics));
  const cards=[...grid.children],primary=['revenueUsd','orders','profitCny','profitMarginPct','newCustomers','local_repeat_rate','newCustomerSharePct','averageOrderUsd'];
  for(const [i,c] of cards.entries()){const n=primary.indexOf(c.dataset.metric);if(n>=0)fcSetText(c.querySelector('span'),['销售额','订单数','毛利（¥）','毛利率','新客人数','期间复购率','新客占比','客单价'][n]);c.style.order=n<0?primary.length+i:n;c.hidden=!scope.metrics&&n<0;}
  for(let i=0;i<primary.length;i++){const card=cards.find(c=>c.dataset.metric===primary[i]);if(card&&grid.children[i]!==card)grid.insertBefore(card,grid.children[i]||null);}

 }
 for(const h of root.querySelectorAll('.fold-h')){if(!h.hasAttribute('role')){h.setAttribute('role','button');h.tabIndex=0;h.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();h.click();}});}}
 const dialog=root.getElementById('cmpOverlay');if(dialog){
  if(!dialog.dataset.bound){dialog.dataset.bound='true';dialog.addEventListener('cancel',()=>dialog.classList.remove('on'));dialog.addEventListener('close',()=>{dialog.classList.remove('on');root.getElementById('btnCompareOpen')?.focus();});}
  if(dialog.classList.contains('on')&&!dialog.open)dialog.showModal();if(!dialog.classList.contains('on')&&dialog.open)dialog.close();
 }
 const tabs=root.querySelectorAll('#sideNav .navit');for(const t of tabs){t.type='button';if(!t.dataset.bound){t.dataset.bound='true';t.addEventListener('click',()=>{scope.section={secOverview:'overview',pfPane:'profit',trendCard:'trend',calCard:'calendar',secStruct:'structure',secDetail:'detail',secCross:'compare'}[t.dataset.t];workspaceSync();});}}
 const q=workspaceState();scope.changed(q);
});}
new MutationObserver(workspaceSync).observe(scope.root,{childList:true,subtree:true,attributes:true,attributeFilter:['data-range-read-state','class']});
scope.root.addEventListener('change',workspaceSync);scope.root.addEventListener('click',workspaceSync);
scope.root.addEventListener('keydown',e=>{const t=e.target;if(t.matches('.navit')&&['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const tabs=[...rootTabs()];const i=tabs.indexOf(t),next=e.key==='Home'?0:e.key==='End'?tabs.length-1:(i+(e.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;tabs[next].focus();}});
function rootTabs(){return scope.root.querySelectorAll('#sideNav .navit');}
workspaceSync();kpiCards();

return {state:workspaceState,apply:workspaceApply,resume:()=>{rsBacklogSync();if(procurementRead&&Date.now()>=procurementRead.expiresAt)fsRefreshProcurement();if(KEY==='FC27')fcDetailSync();if(refreshTodayAnchor()){window.FSExactRange.force();workspaceClearRanges();renderAll();}else if(!scope.summary||Date.now()>=scope.summary.clientExpiresAt){window.FSExactRange.force();kpiCards();}},update:async()=>{selectionAnchor=todayStr();window.FSExactRange.force(true);workspaceClearRanges();await transactionWatcher.check();renderAll();rsBacklogSync(true);if(KEY==='FC27'){fcDetailSync(true);requestCoinProfit(true);}}};
}
