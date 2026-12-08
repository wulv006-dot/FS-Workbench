'use strict';
const C=require('./core.cjs');
const CHANNEL='1571036002049589259';
function event(c,key){c.telemetry??={since:Date.now(),counts:{}};c.telemetry.counts[key]=(c.telemetry.counts[key]||0)+1;}
function summary(c,now=Date.now()){
 const entries=Object.values(c.entries||{}),w=c.winners||[],states={};for(const x of w)states[x.state]=(states[x.state]||0)+1;
 const qualified=entries.filter(e=>C.qualified(c,e)).length,discounts=[5,6,7,8].map(percent=>({percent,count:entries.filter(e=>e.weekly_discount?.percent===percent).length}));
 const alerts=[];if(w.some(x=>x.email_correction))alerts.push('存在邮箱更正待核验，原发券批次需先核对');if(c.error)alerts.push(c.error);if(c.card_error)alerts.push(c.card_error);
 for(const key of ['start_message','result_message','result_notice'])if(['unknown','sending'].includes(c[key]?.state))alerts.push(key+'发送待核对，禁止重复发送');
 if(c.status==='scheduled'&&now>c.start_at+60000)alerts.push('活动发布延迟');if(['open','closed'].includes(c.status)&&now>c.draw_at+60000)alerts.push('开奖延迟');
 if(w.some(x=>['unknown','rejected','limit'].includes(x.state)))alerts.push('存在待处理奖券');
 return {id:c.id,title:c.title,status:c.status,start_at:c.start_at,end_at:c.end_at,draw_at:c.draw_at,joined:entries.length,qualified,discounts,assigned:discounts.reduce((s,x)=>s+x.count,0),winners:w.length,claimed:w.filter(x=>x.state!=='unclaimed').length,issued:states.confirmed||0,states,face_value:c.prizes.reduce((s,p)=>s+(p.type==='coupon'&&Number(p.coupon_snapshot?.mode_type)===1?Number(p.coupon_snapshot.reduce)*p.quantity:0),0),issued_face_value:w.reduce((s,x)=>s+(x.state==='confirmed'&&Number(c.prizes[x.prize_index]?.coupon_snapshot?.mode_type)===1?Number(c.prizes[x.prize_index].coupon_snapshot.reduce):0),0),telemetry:c.telemetry||null,alerts};
}
function board(data,now=Date.now()){
 const live=Object.values(data.campaigns).filter(c=>c.channel_id===CHANNEL&&!c.test_only).map(c=>summary(c,now)),ids=new Set(live.map(x=>x.id));
 const rows=[...live,...Object.values(data.settings.weekly_archive||{}).filter(x=>!ids.has(x.id))].sort((a,b)=>b.start_at-a.start_at);
 return {ok:true,channel_id:CHANNEL,generated_at:now,rows,totals:rows.reduce((t,r)=>{for(const k of ['joined','qualified','assigned','winners','claimed','issued','face_value','issued_face_value'])t[k]=(t[k]||0)+r[k];return t;},{}),limits:['报名数为各期人次，跨期不去重；非频道曝光人数。','事件次数从本次上线开始采集；历史未埋点不补造。','券面额为发放价值，不是实际成本、销售额或收入。','实际核销、订单与收入尚未接入；原四个通用码跨测试及正式活动共用，不能独立归因。','明细随现有隐私清理变化；清理后保留不含用户和邮箱的每期聚合摘要，最多52周。']};
}
function archive(data,c,now){if(c.channel_id===CHANNEL&&!c.test_only){data.settings.weekly_archive??={};data.settings.weekly_archive[c.id]={...summary(c,now),archived:true};}for(const [id,r] of Object.entries(data.settings.weekly_archive||{}))if(now-r.start_at>364*86400000)delete data.settings.weekly_archive[id];}
module.exports={CHANNEL,event,summary,board,archive};
