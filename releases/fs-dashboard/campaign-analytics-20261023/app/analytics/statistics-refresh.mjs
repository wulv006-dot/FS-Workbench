// Server-side aggregate snapshots. No browser identity, raw event or order rows are persisted.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import {randomUUID,randomBytes} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {retrySource,transientFailure} from './statistics-retry.mjs';
import {carnivalContext} from './report-context.mjs';
import core from './funnel-core.cjs';

const day=ms=>new Date(ms).toISOString().slice(0,10),DAY=86400000;
const defaultSources=['traffic','behavior','revenue'];
const activities=['mmoexp-seasonal','fc27-season2',carnivalContext.activityId];
const games=new Set(['1327','891','456','1333']);
const count=v=>{if(!Number.isSafeInteger(v)||v<0)throw Error('INVALID_AGGREGATE');return v;};
const iso=v=>{if(typeof v!=='string'||!Number.isFinite(Date.parse(v)))throw Error('INVALID_AGGREGATE');return new Date(v).toISOString();};
function windowFor(from,to,kind,at){return {kind,timezone:'UTC',from,to,start:from+'T00:00:00.000Z',endExclusive:new Date(Date.parse(to)+DAY).toISOString(),dateIntervalClosed:Date.parse(to)+DAY<=at};}
export function refreshPlan(published,status={},at=Date.now(),activity='mmoexp-seasonal'){
 if(!activities.includes(activity))throw Error('ACTIVITY_SCOPE_REQUIRED');
 const carnival=activity===carnivalContext.activityId,fc=activity==='fc27-season2',fcPages=(published?.pages||[]).filter(p=>p.activity_id===activity&&['fc27-weekly','fc27-sbc','fc27-trio'].includes(p.page_id));
 const pageStarts=fcPages.map(p=>Date.parse(p.starts_at)).filter(Number.isFinite),registryStarts=(published?.registry||[]).filter(p=>['fc27-season2','fc27-weekly','fc27-sbc','fc27-trio'].includes(p.id)).map(p=>Date.parse(p.startAt)).filter(Number.isFinite);
 const start=carnival?Date.parse(carnivalContext.startsAt):fc?Math.min(...(pageStarts.length?pageStarts:registryStarts)):Date.parse(published?.halloween?.starts_at);
 if(!carnival&&((!fc&&(!Number.isFinite(start)||start>at))||!(fc?fcPages.length===3:published?.pages?.some(p=>p.page_id==='seasonal-vault'&&p.activity_id==='mmoexp-seasonal'))))throw Error('CAMPAIGN_CONTEXT_REQUIRED');
 const knownStart=Number.isFinite(start)&&start<=at;
 const bjt=new Date(at+8*3600000),hour=Math.floor(bjt.getUTCHours()/8)*8,today=day(at),yesterday=day(Date.parse(today)-DAY);
 const slot=day(at+8*3600000)+'T'+String(hour).padStart(2,'0')+':00:00+08:00';
 const end=carnival?Date.parse(carnivalContext.endsAt):Infinity;
 const seasonalEnd=activity==='mmoexp-seasonal'?Date.parse(published?.halloween?.ends_at):NaN;
 if(Number.isFinite(seasonalEnd)&&seasonalEnd<start)throw Error('CAMPAIGN_CONTEXT_REQUIRED');
 const lastDay=Number.isFinite(seasonalEnd)?day(Math.min(at,seasonalEnd)):today;
 const windows=[windowFor(today,today,'today',at),carnival?windowFor(day(start),knownStart?day(Math.min(at,end-1)):day(start),'campaign',at):knownStart?windowFor(day(start),lastDay,'campaign',at):{kind:'campaign',timezone:'UTC',from:null,to:today,reason:'CAMPAIGN_START_UNKNOWN'}];
 // 08:00 is the daily close. A later slot can catch up a missed/incomplete close, never a history sweep.
 if(hour===8||status.lastCompleteDailyDate!==yesterday)windows.push(windowFor(yesterday,yesterday,'yesterday',at));
 if(carnival)for(const w of windows){
  if(!knownStart)w.reason='CAMPAIGN_NOT_STARTED';
  else if(Date.parse(w.endExclusive)<=start||Date.parse(w.start)>=end)w.reason='OUTSIDE_CAMPAIGN_WINDOW';
 }
 return {slot,scheduleTimezone:'Asia/Shanghai',scheduleHours:[0,8,16],metricTimezone:'UTC',campaignStartsAt:carnival||knownStart?new Date(start).toISOString():null,windows};
}
function sourceFailure(error){
 const text=String(error?.message||'');
 const blocked=text==='SOURCE_NOT_CONFIGURED'||/^PostHog query returned (401|403)$/.test(text)||/^[A-Z_]*(?:AUTH|PERMISSION|ACCESS_DENIED)[A-Z_]*$/.test(text);
 const transient=!blocked&&transientFailure(error);if(transient)return {status:'unavailable',...transient,blocked:false};
 return {status:'unavailable',reason:text==='SOURCE_NOT_CONFIGURED'?text:blocked?'SOURCE_ACCESS_DENIED':/^[A-Z_]{3,80}$/.test(text)?text:'SOURCE_READ_FAILED',blocked};
}
export function compactSource(name,value,activity='mmoexp-seasonal'){
 if(name==='traffic'){
  const v=value;if(!['available','partial','unavailable'].includes(v?.status))throw Error('INVALID_AGGREGATE');
  const data={pageRequests:v.status==='available'?count(v.pageRequests):null,observedPageRequests:v.observedPageRequests==null?null:count(v.observedPageRequests),estimatedVisitors:null,visitorReason:'UNVERIFIED_PROXY_CHAIN',source:'existing_origin_access_log'};
  if(v.coverage)data.coverage={complete:v.coverage.complete===true,from:iso(v.coverage.from),through:iso(v.coverage.through)};
  if(v.status==='available'&&data.coverage?.complete!==true)throw Error('INCOMPLETE_AGGREGATE');
  return {status:v.status,reason:/^[A-Z_]{3,80}$/.test(v.reason||'')?v.reason:null,data};
 }
 const v=value?.body;
 if(value?.status!==200||v?.status!=='available'){
  if([401,403].includes(value?.status))return {status:'unavailable',reason:'SOURCE_ACCESS_DENIED',blocked:true};
  if(value?.status===400)return {status:'unavailable',reason:v?.message==='活动未部署到服务端白名单'?'SOURCE_CONFIGURATION_INVALID':'WINDOW_FILTER_INVALID',blocked:v?.message==='活动未部署到服务端白名单'};
  return sourceFailure(Object.assign(Error(v?.status==='not_configured'?'SOURCE_NOT_CONFIGURED':v?.reason||'SOURCE_READ_FAILED'),{retryAfterMs:v?.retryAfterMs}));
 }
 if(name==='behavior'&&activity===carnivalContext.activityId){
  const carnival=v.report?.carnival;
  if(!carnival?.steps)return {status:'unavailable',reason:'CARNIVAL_AGGREGATE_MISSING'};
  const counts=(data,labels)=>Object.fromEntries(Object.keys(labels).filter(k=>Object.hasOwn(data,k)).map(k=>[k,count(data[k])]));
  const report={carnival:{steps:counts(carnival.steps,core.carnivalSteps),actions:Object.fromEntries(
   Object.entries(core.carnivalActions).filter(([k])=>carnival.actions?.[k]).map(([k,labels])=>[k,counts(carnival.actions[k],labels)]))}};
  return {status:'available',data:{source:'opt_in_production_events',generatedAt:iso(v.generatedAt),report}};
 }
 if(name==='behavior'&&activity==='fc27-season2'){
  const r=v.report;
  if(!r||!Array.isArray(r.steps)||r.steps.length>12||!Array.isArray(r.products)||r.products.length>2000)throw Error('INVALID_AGGREGATE');
  const label=(x,max=160)=>{if(typeof x!=='string'||x.length>max)throw Error('INVALID_AGGREGATE');return x;};
  const report={template:'commerce',windowHours:count(r.windowHours),visits:count(r.visits),visitors:count(r.visitors),clickers:count(r.clickers),activeSeconds:r.activeSeconds===null?null:count(r.activeSeconds),reviews:count(r.reviews),sbcSelections:count(r.sbcSelections),couponClaims:count(r.couponClaims??0),couponReused:count(r.couponReused??0),orders:count(r.orders),revenueMinor:count(r.revenueMinor),
   steps:r.steps.map(x=>({event:label(x.event,80),label:label(x.label),count:count(x.count),rate:x.rate===null?null:typeof x.rate==='number'&&Number.isFinite(x.rate)&&x.rate>=0?x.rate:(()=>{throw Error('INVALID_AGGREGATE');})()})),
   products:r.products.slice(0,100).map(x=>({id:label(x.id),exposures:count(x.exposures),selections:count(x.selections)})),sources:(r.sources||[]).slice(0,100).map(x=>({name:label(x.name),visits:count(x.visits),paid:count(x.paid)})),daily:(r.daily||[]).map(x=>{if(!/^\d{4}-\d{2}-\d{2}$/.test(x.date))throw Error('INVALID_AGGREGATE');return {date:x.date,visits:count(x.visits),paid:count(x.paid)};})};
  return {status:'available',data:{source:'opt_in_production_events',generatedAt:iso(v.generatedAt),visits:report.visits,sessionVisitors:report.visitors,report,productsTruncated:r.products.length>100,notAllVisitors:true,lateEventsMayRevise:true}};
 }
 if(name==='behavior'){
  const r=v.report,t=r?.seasonalTotals;
  const keys=['gameViews','revealed','selected','reviewed','cart','unconfirmed'];
  const totals=Object.fromEntries(keys.map(k=>[k,count(t?.[k])]));
  if(!Array.isArray(r?.seasonalGames)||r.seasonalGames.length>4)throw Error('INVALID_AGGREGATE');
  const byGame=r.seasonalGames.map(g=>{if(!games.has(g.gameId))throw Error('INVALID_AGGREGATE');return {gameId:g.gameId,...Object.fromEntries(['visits','revealed','selected','reviewed','cart','unconfirmed'].map(k=>[k,count(g[k])]))};});
  return {status:'available',data:{source:'opt_in_production_events',generatedAt:iso(v.generatedAt),visits:count(r.visits),sessionVisitors:count(r.visitors),totals,byGame,notAllVisitors:true,lateEventsMayRevise:true}};
 }
 const fc=activity==='fc27-season2';
 if(name!=='revenue'||fc&&v.activity_id!=='fc27-season2'||v.coverage?.complete!==true||!Array.isArray(v.codes)||v.codes.length!==(fc?1:11)||!Array.isArray(v.paid_currencies)||v.paid_currencies.length>20)throw Error('INVALID_AGGREGATE');
 const codes=v.codes.map(c=>{if(!games.has(c.game_id)||!(fc?c.code==='FCSCOUT10'&&c.native_id==='6049'&&c.game_id==='1327'&&c.off_percent===10:/^HW[A-Z0-9]{3,17}$/.test(c.code))||![8,10,15].includes(c.off_percent))throw Error('INVALID_AGGREGATE');return {code:c.code,gameId:c.game_id,offPercent:c.off_percent,paidOrders:count(c.paid_orders),paidUsdMinor:count(c.paid_usd_minor)};});
 if(new Set(codes.map(c=>c.code)).size!==(fc?1:11))throw Error('INVALID_AGGREGATE');
 let productSales;
 if(fc&&v.product_sales){
  const p=v.product_sales,c=p.coverage;if(!['available','partial','unavailable'].includes(p.status)||!c||typeof c.complete!=='boolean'||p.rows!==null&&!Array.isArray(p.rows))throw Error('INVALID_AGGREGATE');
  const text=(x,n)=>{if(typeof x!=='string'||x.length>n)throw Error('INVALID_AGGREGATE');return x;},quantity=x=>{if(typeof x!=='string'||!/^\d{1,24}(?:\.\d{1,6})?$/.test(x))throw Error('INVALID_AGGREGATE');return x;};
  productSales={status:p.status,reason:/^[A-Z_]{3,80}$/.test(p.reason||'')?p.reason:null,identity_source:'order',coverage:{complete:c.complete,eligible_paid_orders:count(c.eligible_paid_orders),covered_paid_orders:count(c.covered_paid_orders)},amount_status:'not_allocated',refunds_included:true,total_products:p.rows?.length??null,rows_truncated:(p.rows?.length||0)>50,rows:p.rows===null?null:p.rows.slice(0,50).map(x=>({product_id:text(x.product_id,80),attribute_id:text(x.attribute_id,80),title:text(x.title,500),platform:text(x.platform,80),unit:text(x.unit,40),paid_orders:count(x.paid_orders),quantity:quantity(x.quantity),refunded_orders:count(x.refunded_orders),refunded_quantity:quantity(x.refunded_quantity),line_amounts:[]}))};
 }
 let daily;
 if(fc&&v.daily!==undefined){
  if(!Array.isArray(v.daily)||v.daily.length>31)throw Error('INVALID_AGGREGATE');
  daily=v.daily.map(row=>{
   if(!/^\d{4}-\d{2}-\d{2}$/.test(row?.date))throw Error('INVALID_AGGREGATE');
   return {date:row.date,paid_orders:count(row.paid_orders)};
  });
 }
 const completed=fc&&v.completed?{orders:count(v.completed.orders),usd_minor:count(v.completed.usd_minor),unknown_orders:count(v.completed.unknown_orders)}:null;
 const currencies=v.paid_currencies.map(c=>{if(!/^[A-Z]{3}$/.test(c.currency)||!/^\d{1,15}(?:\.\d{1,6})?$/.test(c.amount))throw Error('INVALID_AGGREGATE');return {currency:c.currency,amount:c.amount};});
 return {status:'available',data:{source:'paid_dedicated_code_orders',generatedAt:iso(v.generated_at),paidOrders:count(v.totals?.paid_orders),paidUsdMinor:count(v.totals?.paid_usd_minor),paidCurrencies:currencies,codes,...(fc?{refundedOrders:count(v.totals?.refunded_orders),completed,...(daily?{daily}:{}),...(productSales?{product_sales:productSales}:{}),attributionLevel:'shared_activity_group',pageAllocation:'not_available'}:{}),refundsNotDeducted:true,notVisitorAttribution:true}};
}
// Source money and product quantities carry up to six decimal places.
function addDecimal(a,b){
 const units=v=>{const [whole,fraction='']=v.split('.');return BigInt(whole)*1000000n+BigInt(fraction.padEnd(6,'0'));};
 const n=units(a)+units(b),fraction=(n%1000000n).toString().padStart(6,'0').replace(/0+$/,'');
 return String(n/1000000n)+(fraction?'.'+fraction:'');
}
function combineRevenue(parts){
 const data=structuredClone(parts[0]);
 const total=(key,rows=parts)=>count(rows.reduce((n,row)=>n+row[key],0));
 for(const k of ['paidOrders','paidUsdMinor','refundedOrders'])data[k]=total(k);
 const codes=parts.map(p=>p.codes[0]);
 for(const k of ['paidOrders','paidUsdMinor'])data.codes[0][k]=total(k,codes);
 const currencies=new Map();
 for(const p of parts)for(const c of p.paidCurrencies)currencies.set(c.currency,addDecimal(currencies.get(c.currency)||'0',c.amount));
 data.paidCurrencies=Array.from(currencies,([currency,amount])=>({currency,amount}));
 data.completed=parts.every(p=>p.completed)?Object.fromEntries(['orders','usd_minor','unknown_orders'].map(k=>[k,total(k,parts.map(p=>p.completed))])):null;
 if(parts.every(p=>p.daily))data.daily=parts.flatMap(p=>p.daily);else delete data.daily;
 data.generatedAt=parts.at(-1).generatedAt;
 const products=parts.map(p=>p.product_sales);
 delete data.product_sales;
 if(products.every(Boolean)){
  const coverage=products.map(p=>p.coverage);
  const complete=coverage.every(c=>c.complete);
  const sales={...products[0],coverage:{complete,eligible_paid_orders:total('eligible_paid_orders',coverage),covered_paid_orders:total('covered_paid_orders',coverage)},rows:null,total_products:null};
  if(products.every(p=>p.status==='available'&&Array.isArray(p.rows)&&!p.rows_truncated)){
   const items=new Map();
   for(const p of products)for(const row of p.rows){
    const key=JSON.stringify([row.product_id,row.attribute_id,row.platform,row.unit]),prior=items.get(key);
    if(!prior){items.set(key,{...row});continue;}
    for(const k of ['quantity','refunded_quantity'])prior[k]=addDecimal(prior[k],row[k]);
    for(const k of ['paid_orders','refunded_orders'])prior[k]=count(prior[k]+row[k]);
   }
   sales.total_products=items.size;sales.rows_truncated=items.size>50;sales.rows=Array.from(items.values()).slice(0,50);
  }else{sales.status='partial';sales.reason='SEGMENT_PRODUCT_DETAIL_INCOMPLETE';sales.rows_truncated=products.some(p=>p.rows_truncated);}
  data.product_sales=sales;
 }
 return data;
}
async function readCampaignSource(name,reader,window,activity,deadline){
 const long=Date.parse(window.to)-Date.parse(window.from)>30*DAY;
 if(!long)return compactSource(name,await reader(window),activity);
 if(activity!=='fc27-season2'||window.kind!=='campaign')return {status:'unavailable',reason:'WINDOW_RANGE_TOO_LARGE'};
 if(name==='behavior')return compactSource(name,await reader(window),activity);
 const parts=[];
 for(let start=Date.parse(window.from);start<=Date.parse(window.to);start+=31*DAY){
  const reserve=name==='revenue'?120000:65000;
  if(Date.now()+reserve>deadline)throw Error('RUN_TIME_BUDGET_EXHAUSTED');
  const segment=windowFor(day(start),day(Math.min(start+30*DAY,Date.parse(window.to))),window.kind,Date.now());
  const result=compactSource(name,await reader(segment),activity);
  if(result.status!=='available')return {...result,data:undefined};
  parts.push(result.data);
 }
 if(name==='revenue')return {status:'available',data:combineRevenue(parts)};
 return {status:'available',data:{...parts[0],pageRequests:count(parts.reduce((n,p)=>n+p.pageRequests,0)),
  observedPageRequests:parts.every(p=>p.observedPageRequests!=null)?count(parts.reduce((n,p)=>n+p.observedPageRequests,0)):null,
  coverage:{complete:true,from:parts[0].coverage.from,through:parts.at(-1).coverage.through}}};
}
const slots=new Set(['status','today','campaign','yesterday']);
function readSlot(dir,name){
 if(!slots.has(name))throw Error('INVALID_SNAPSHOT_SLOT');const file=path.join(dir,name+'.json');
 try{const s=fs.lstatSync(file);if(!s.isFile()||s.isSymbolicLink()||s.size>262144)throw Error('INVALID_SNAPSHOT_FILE');const data=JSON.parse(fs.readFileSync(file,'utf8'));if(data.schemaVersion!==1)throw Error('INVALID_SNAPSHOT_FILE');return data;}catch(e){if(e.code==='ENOENT')return null;throw e;}
}
function prepareDir(dir){
 fs.mkdirSync(dir,{recursive:true,mode:0o700});const s=fs.lstatSync(dir);
 if(s.isSymbolicLink()||!s.isDirectory()||(process.platform!=='win32'&&(s.mode&0o077)!==0))throw Error('INSECURE_SNAPSHOT_DIRECTORY');
}
function writeSlot(dir,name,data){
 if(!slots.has(name))throw Error('INVALID_SNAPSHOT_SLOT');const target=path.join(dir,name+'.json');
 if(fs.existsSync(target)&&fs.lstatSync(target).isSymbolicLink())throw Error('INVALID_SNAPSHOT_FILE');
 const bytes=Buffer.from(JSON.stringify(data)+'\n');if(bytes.length>262144)throw Error('SNAPSHOT_SIZE_LIMIT');
 const temp=target+'.tmp-'+randomBytes(8).toString('hex');let fd;
 try{fd=fs.openSync(temp,'wx',0o600);fs.writeFileSync(fd,bytes);fs.fsyncSync(fd);fs.closeSync(fd);fd=undefined;fs.renameSync(temp,target);if(process.platform!=='win32'){const d=fs.openSync(dir,'r');try{fs.fsyncSync(d);}finally{fs.closeSync(d);}}}
 finally{if(fd!==undefined)fs.closeSync(fd);try{fs.unlinkSync(temp);}catch(e){if(e.code!=='ENOENT')throw e;}}
}
export async function runStatisticsRefresh({directory,published,readers,now=Date.now,runId=randomUUID(),retryBlocked=false,isCurrent=()=>true,activity='mmoexp-seasonal',deadline=Date.now()+360000}={}){
 const carnival=activity===carnivalContext.activityId,sources=carnival?['behavior']:defaultSources;
 if(activity==='fc27-season2'||carnival)directory=path.join(directory,activity);
 if(carnival){
  if(now()<Date.parse(carnivalContext.startsAt))return {status:'not_started',runId};
  published={release_id:carnivalContext.releaseId,config_hash:carnivalContext.configHash};
 }
 prepareDir(directory);const old=readSlot(directory,'status')||{schemaVersion:1,blockedSources:{}},startedAt=new Date(now()).toISOString(),plan=refreshPlan(published,old,now(),activity);
 if(old.lastAttempt?.slot===plan.slot&&old.lastAttempt?.status==='success'&&!retryBlocked)return {status:'already_completed',runId:old.lastAttempt.runId};
 const state={schemaVersion:1,scheduleTimezone:plan.scheduleTimezone,scheduleHours:plan.scheduleHours,metricTimezone:'UTC',lastSuccessfulRunAt:old.lastSuccessfulRunAt||null,lastCompleteDailyDate:old.lastCompleteDailyDate||null,blockedSources:retryBlocked?{}:{...old.blockedSources},lastAttempt:{runId,slot:plan.slot,startedAt,status:'running',windows:[]}};
 writeSlot(directory,'status',state);let anyGood=false,allGood=true;
 for(const window of plan.windows){
  const prior=readSlot(directory,window.kind),priorCompatible=prior?.activityId===activity&&prior.releaseId===published.release_id&&prior.configHash===published.config_hash&&prior.campaignStartsAt===plan.campaignStartsAt,output={schemaVersion:1,activityId:activity,releaseId:published.release_id,configHash:published.config_hash,runId,window,campaignStartsAt:plan.campaignStartsAt,updatedAt:new Date(now()).toISOString(),sources:{}};
  const results=await Promise.all(sources.map(async name=>{
   if(window.reason)return {status:'unavailable',reason:window.reason};
   if(state.blockedSources[name])return {status:'blocked',reason:state.blockedSources[name].reason};
   return retrySource(async()=>{try{return await readCampaignSource(name,readers[name],window,activity,deadline);}catch(error){return sourceFailure(error);}},{deadline,attemptTimeoutMs:({traffic:65000,behavior:15000,revenue:120000})[name],isCurrent});
  }));
  for(let i=0;i<sources.length;i++){
   const name=sources[i],result=results[i],at=new Date(now()).toISOString(),lastSuccess=priorCompatible?prior?.sources?.[name]?.lastSuccess||null:null;
   output.sources[name]={lastAttempt:{runId,at,status:result.status,reason:result.reason||null,...(result.retry?{retry:result.retry}:{}),...(result.data?{summary:result.data}:{})},lastSuccess:result.status==='available'?{runId,at,window,summary:result.data}:lastSuccess};
   if(result.blocked)state.blockedSources[name]={at,reason:result.reason};
   anyGood ||= result.status==='available';allGood &&= result.status==='available'||(carnival&&window.reason==='OUTSIDE_CAMPAIGN_WINDOW');
  }
  writeSlot(directory,window.kind,output);
  const complete=results.every(r=>r.status==='available');if(window.kind==='yesterday'&&complete)state.lastCompleteDailyDate=window.from;
  state.lastAttempt.windows.push({kind:window.kind,from:window.from,to:window.to,status:complete?'success':carnival&&window.reason==='OUTSIDE_CAMPAIGN_WINDOW'?'skipped':'incomplete',sources:Object.fromEntries(sources.map((name,i)=>[name,results[i].status]))});writeSlot(directory,'status',state);
 }
 state.lastAttempt.status=allGood?'success':anyGood?'partial':'failed';state.lastAttempt.finishedAt=new Date(now()).toISOString();if(allGood)state.lastSuccessfulRunAt=state.lastAttempt.finishedAt;writeSlot(directory,'status',state);
 return {status:state.lastAttempt.status,runId,slot:plan.slot,finishedAt:state.lastAttempt.finishedAt,lastSuccessfulRunAt:state.lastSuccessfulRunAt,windows:state.lastAttempt.windows};
}
// Authenticated dashboard consumer: only exact, unfiltered slots; never invoke source readers.
export function readStatisticsSnapshot({directory,published,kind,at=Date.now(),activity='mmoexp-seasonal'}){
 const carnival=activity===carnivalContext.activityId,sources=carnival?['behavior']:defaultSources;
 if(activity==='fc27-season2'||carnival)directory=path.join(directory,activity);
 if(carnival)published={release_id:carnivalContext.releaseId,config_hash:carnivalContext.configHash};
 if(!['today','campaign','yesterday'].includes(kind))throw Error('INVALID_SNAPSHOT_SLOT');
 const plan=refreshPlan(published,{},at,activity),window=plan.windows.find(w=>w.kind===kind),state=readSlot(directory,'status'),snapshot=readSlot(directory,kind);
 const matching=!(carnival&&window.reason)&&snapshot?.activityId===activity&&snapshot.releaseId===published.release_id&&snapshot.configHash===published.config_hash&&snapshot.campaignStartsAt===plan.campaignStartsAt;
 const sameWindow=w=>w?.from===window.from&&w?.to===window.to&&w?.timezone==='UTC';
 const selected=Object.fromEntries(sources.map(name=>{const value=matching?snapshot.sources?.[name]:null,success=value?.lastSuccess;return [name,{lastAttempt:sameWindow(snapshot?.window)?value?.lastAttempt||null:null,lastSuccess:success&&sameWindow(success.window)&&(!carnival||success.summary?.report?.carnival?.steps)?success:null,previousSuccessAt:success?.at||null,previousWindow:success?.window||null}];}));
 return {status:carnival&&window.reason==='CAMPAIGN_NOT_STARTED'?'not_started':matching&&sameWindow(snapshot?.window)&&(!carnival||selected.behavior.lastSuccess)?'available':'not_ready',activityId:activity,kind,window,releaseId:published.release_id,scheduleTimezone:'Asia/Shanghai',metricTimezone:'UTC',scheduleHours:[0,8,16],nextScheduledAt:new Date((Math.floor(at/(8*3600000))+1)*8*3600000).toISOString(),lastSuccessfulRunAt:state?.lastSuccessfulRunAt||null,lastAttempt:state?.lastAttempt||null,sources:selected};
}
async function production(){
 const args=process.argv.slice(2),get=name=>{const i=args.indexOf(name);return i<0?null:args[i+1];},directory=get('--directory'),runId=get('--run-id');
 if(!directory||!runId||!/^[a-f0-9-]{36}$/i.test(runId))throw Error('WRAPPER_ARGUMENTS_REQUIRED');
 const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..'),dataDir='/var/lib/fs-campaign-dashboard',publicDir='/var/lib/fs-campaign-public';
 const [{makeOriginTraffic},{report},{reportContext},{makeDiscountRevenue}]=await Promise.all([import('./origin-traffic.mjs'),import('./server.mjs'),import('./report-context.mjs'),import('./discount-revenue.mjs')]);
 const context={...JSON.parse(fs.readFileSync(path.join(publicDir,'current.json'),'utf8')),registry:JSON.parse(fs.readFileSync(path.join(dataDir,'state.json'),'utf8')).registry},box={window:{}};vm.runInNewContext(fs.readFileSync(path.join(root,'analytics-config.js'),'utf8'),box);
 const traffic=makeOriginTraffic(),revenue=makeDiscountRevenue();
 const readersFor=activity=>({traffic:w=>traffic(new URLSearchParams({activity,from:w.from,to:w.to,refresh:'1'})),
  behavior:w=>{const state=JSON.parse(fs.readFileSync(path.join(dataDir,'state.json'),'utf8'));let secret;try{secret=JSON.parse(fs.readFileSync(path.join(dataDir,'posthog-secret.json'),'utf8')).key;}catch{throw Error('SOURCE_NOT_CONFIGURED');}return report(new URLSearchParams({activity,mode:'live',from:w.from,to:w.to,template:'commerce',windowHours:'24',game:'all',device:'all',platform:'all',source:'all'}),{scheduledCampaign:w.kind==='campaign',deadline,token:secret,project:box.window.FC_ANALYTICS_CONFIG.projectId,registry:state.registry,revision:state.revision,context:reportContext(publicDir,activity)});},
  revenue:w=>revenue(new URLSearchParams({activity,mode:'live',from:w.from,to:w.to,game:'all',refresh:'1'}))});
 const initialDay=day(Date.now()),isCurrent=()=>{try{const p=JSON.parse(fs.readFileSync(path.join(publicDir,'current.json'),'utf8'));return day(Date.now())===initialDay&&p.release_id===context.release_id&&p.config_hash===context.config_hash&&p.halloween?.starts_at===context.halloween?.starts_at;}catch{return false;}};
 const deadline=Date.now()+360000,results=[];for(const activity of activities){
  if(activity===carnivalContext.activityId&&!context.registry.some(a=>a.id===activity&&a.status==='active'))continue;
  try{results.push({activity,...await runStatisticsRefresh({directory,published:context,readers:readersFor(activity),runId,isCurrent:activity===carnivalContext.activityId?()=>day(Date.now())===initialDay:isCurrent,activity,deadline,retryBlocked:args.includes('--retry-blocked')})});}catch(error){results.push({activity,status:'failed',reason:sourceFailure(error).reason});}}
 console.log(JSON.stringify({results}));process.exitCode=results.every(r=>['success','already_completed','not_started'].includes(r.status))?0:results.some(r=>['success','already_completed','partial'].includes(r.status))?2:1;
}
if(process.argv[1]&&path.resolve(process.argv[1])===fileURLToPath(import.meta.url))production().catch(()=>{console.error(JSON.stringify({status:'failed',reason:'STATISTICS_REFRESH_FAILED'}));process.exitCode=1;});
