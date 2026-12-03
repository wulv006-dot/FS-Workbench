import {backendRead} from './backend-client.mjs';
import {transientFailure} from './statistics-retry.mjs';
import {cacheReportWindows} from './report-cache.mjs';
import core from './funnel-core.cjs';

// One cache for authoritative orders, independent from browser events and their consent state.
export function makeDiscountRevenue(read=backendRead,clock=Date.now){
 const query = cacheReportWindows(async request => {
  try {
   const body = await read(request);
   if (body?.status !== 'available' || body.coverage?.complete !== true) throw Error('INCOMPLETE_ORDER_REVENUE');
   return {status:200, body};
  } catch (error) {
   return {status:502,body:{status:'unavailable',message:'活动码付款订单读取未完成，请稍后更新；未完成不记为零。',...(transientFailure(error)||{reason:/^[A-Z_]{3,100}$/.test(error.message)?error.message:'ORDER_SOURCE_UNAVAILABLE'})}};
  }
 }, clock, '活动码收入正在查询，请稍后更新');
 return async function(params){
  const filter=Object.fromEntries(params),allowed=new Set(['activity','mode','from','to','game','refresh']);
  const activity = core.canonicalActivity(filter.activity);
  const fc = activity === 'fc27-season2';
  const validDate=v=>/^\d{4}-\d{2}-\d{2}$/.test(v||'')&&Number.isFinite(Date.parse(v))&&new Date(v).toISOString().slice(0,10)===v;
  if(Object.keys(filter).some(k=>!allowed.has(k))||(!fc&&!['mmoexp-seasonal','mmoexp-carnival'].includes(filter.activity))||filter.mode!=='live'||!validDate(filter.from)||!validDate(filter.to)||filter.from>filter.to||Date.parse(filter.to)-Date.parse(filter.from)>30*86400000||!['all','1327','891','1333','456'].includes(filter.game||'all')||fc&&!['all','1327'].includes(filter.game||'all')||filter.refresh&&!['0','1'].includes(filter.refresh))return {status:400,body:{status:'invalid',message:'活动码收入筛选无效'}};
  const request={action:'discount_revenue',site_id:'266',from:filter.from,to:filter.to,game:filter.game||'all',...(fc||activity==='mmoexp-carnival'?{activity}:{})};
  return query(request, filter.refresh === '1');
 };
}
