'use strict';
const {need,grantResult}=require('./core.cjs');
const BASE='http://127.0.0.1:8911'; // Existing chenchaoapi HMAC proxy; credentials never leave its process.
async function request(path,body){
 const r=await fetch(BASE+path,{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(95000),redirect:'error'});
 if(!r.ok)throw Error('优惠券后台 HTTP '+r.status);const raw=await r.text();need(raw.length<2000000,'后台响应过大');const d=JSON.parse(raw);
 need(d.code===1,'优惠券后台未确认本次操作');return d.data;
}
const VERIFY_UNAVAILABLE='Account verification is temporarily unavailable. No coupon was sent. Please try again later.';
function memberResult(d,address){
 const rows=d?.list??d?.rows,total=Number(d?.total);
 if(!Array.isArray(rows)||!Number.isSafeInteger(total)||total<0)throw Error(VERIFY_UNAVAILABLE);
 if(total===0&&rows.length===0)return false;
 if(total!==1||rows.length!==1||String(rows[0].email||'').trim().toLowerCase()!==address||Number(rows[0].site_id)!==266)throw Error(VERIFY_UNAVAILABLE);
 return true;
}
async function registered(address){
 const params=new URLSearchParams({page:'1',limit:'2','search[0][field]':'email','search[0][operator]':'=','search[0][val]':address,'search[1][field]':'site_id','search[1][operator]':'=','search[1][val]':'266'});
 try{return memberResult(await request('/admin/user.Member/index?'+params),address);}catch(e){throw Error(VERIFY_UNAVAILABLE);}
}
const FIELDS=['id','title','type','fetch_scene','status','mode_type','attain','reduce','max_reduce','limit_qty','repeat_qty','time_effect','start_time','end_time','days','site_id','game_id','product_type','goods_id','scope_bindings','is_open'];
async function detail(id){const d=await request('/admin/market.Coupon/edit?id='+id);need(d.row&&Number(d.row.id)===Number(id),'优惠券详情不匹配');return Object.fromEntries(FIELDS.filter(k=>k in d.row).map(k=>[k,d.row[k]]));}
function validate(row){need(row.fetch_scene===4&&row.status===1,'请选择已启用的后台定向券');need([0,266].includes(Number(row.site_id)),'此券不属于 MMOEXP 站点');
 if(row.time_effect===1&&row.end_time&&Date.parse(row.end_time.replace(' ','T')+'+08:00')<Date.now())throw Error('该券已过期');return row;}
async function grant(couponId,address,batch){const d=await request('/admin/market.CouponGrant/import',{site_id:266,coupon_id:couponId,grant_batch_no:batch,emails:address});return grantResult(d,address,batch);}
async function reconcile(w){need(w.job_id,'没有后台任务编号，需人工核对原批次，禁止重发');const d=await request('/admin/market.CouponGrant/jobStatus?job_id='+encodeURIComponent(w.job_id));return grantResult(d,w.email,w.batch,w.job_id);}
async function discountDetail(id){const d=await request('/admin/market.Discount/edit?id='+id);need(d.row&&Number(d.row.id)===Number(id),'折扣码详情不匹配');const row=d.row;return Object.fromEntries(['id','type','code','discount','site_id','timestart','timeend','repeat_qty','uid','status','gid','aid','cid','attain'].filter(k=>k in row).map(k=>[k,row[k]]));}
function discountTime(value){
 if(typeof value==='number'||/^\d+(?:\.0+)?$/.test(String(value)))return Number(value)*1000;
 if(typeof value==='string'&&/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(value))return Date.parse(value.replace(' ','T')+'+08:00');
 return NaN;
}
function discountValidate(row,percent,start,expires=start+7*86400000){
 need(Number(row.type)===1&&Number(row.status)===1,'请选择已启用的百分比折扣码');need([0,266].includes(Number(row.site_id)),'折扣码必须适用于MMOEXP站点');
 need(Number(row.discount)===100-percent,`第${percent}%档后台比例不匹配，应保留${100-percent}%价格`);
 need(!Number(row.uid),'请选择可供参与者共用的折扣码，不能绑定指定会员');
 need(/^[A-Za-z0-9_-]{1,100}$/.test(row.code||''),'折扣码需为字母、数字、下划线或短横线');
 const begins=discountTime(row.timestart),ends=discountTime(row.timeend);need(Number.isSafeInteger(begins)&&begins>=0&&begins<=start&&Number.isSafeInteger(ends)&&ends===expires,'请先在结算后台将该码设为不晚于报名开始生效，并在本期指定截止时间到期');
 return row;
}
module.exports={registered,memberResult,discountTime,discountDetail,discountValidate,detail,validate,grant,reconcile};
