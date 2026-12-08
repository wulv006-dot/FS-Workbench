'use strict';
const Coupon=require('./coupon.cjs');
const UNAVAILABLE='This week’s discount code is updating or temporarily unavailable. Please try again shortly.';
const WEEK=7*86400000;
function currentSlot(config,status,now){
 if(!config?.enabled||!Number.isSafeInteger(config.anchor)||!Array.isArray(config.codes)||config.codes.length!==4||now<config.anchor*1000)throw Error(UNAVAILABLE);
 const week=Math.floor((now-config.anchor*1000)/WEEK),index=week%4,start=config.anchor*1000+week*WEEK,end=start+WEEK,item=config.codes[index];
 if(!item||!Number.isSafeInteger(item.id)||!status?.ok||status.week!==week||status.index!==index||status.start*1000!==start||status.end*1000!==end||status.active_id!==item.id||status.active_code!==item.code)throw Error(UNAVAILABLE);
 return {week,index,start,end,item};
}
async function currentCode(config,status,{readDetail=Coupon.discountDetail,clock=Date.now}={}){
 try{
  const slot=currentSlot(config,status,clock()),row=await readDetail(slot.item.id);
  const current=currentSlot(config,status,clock());
  if(current.week!==slot.week||row.code!==slot.item.code)throw Error(UNAVAILABLE);
  Coupon.discountValidate(row,8,slot.start,slot.end);
  if(Coupon.discountTime(row.timestart)!==slot.start)throw Error(UNAVAILABLE);
  return {code:row.code,percent:8,expires_at:slot.end};
 }catch(_){throw Error(UNAVAILABLE);}
}
module.exports={UNAVAILABLE,currentSlot,currentCode};
