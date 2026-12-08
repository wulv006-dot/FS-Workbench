'use strict';

const {randomUUID, createHash} = require('node:crypto');
const cards=require('./reward-card.cjs');
const DAY = 86400000;
const GUILD = '1041923524601851914';
const APP = '1559819072168796240';
const check = (ok, message) => { if (!ok) throw new Error(message); };
const digest = value => createHash('sha256').update(value).digest('hex');
const STATES = {
  confirmed: 'Your coupon was delivered. Sign in to your MMOEXP account to view it.',
  pending_register: 'Your coupon is reserved. Register an MMOEXP account with the email you submitted to receive it.',
  pending: 'MMOEXP is processing your coupon. Use this button again to check delivery.',
  limit: 'This account has reached the coupon limit.',
  rejected: 'MMOEXP did not issue this coupon. Please contact a moderator with your claim reference.',
  unknown: 'We are checking delivery. Please contact a moderator with your claim reference.',
  dispatching: 'Your claim is recorded. Check back here for delivery status.'
};

function settings(b, now, old) {
  const text = (value, limit) => typeof value === 'string' && value.trim().length > 0 && value.trim().length <= limit;
  const chosen=old?.status==='sent' || !Object.hasOwn(b,'layout')?(old||{}):b;
  const only=cards.isCodeOnly(chosen.layout);
  const code = String(b.code || '').trim(), coupon = only?null:Number(b.coupon);
  check(/^[a-zA-Z0-9_-]{1,100}$/.test(code), '折扣码可用 1–100 位字母、数字、短横线和下划线');
  if(!only)check(Number.isSafeInteger(coupon) && coupon > 0, '请填写有效的优惠券模板编号');
  if (old?.status === 'sent') return {code, coupon};
  check(text(b.title, 150) && text(b.body, 1500), '请填写通知标题（最多 150 字）和正文（最多 1500 字）');
  check(/^\d{17,20}$/.test(b.channel) && /^\d{17,20}$/.test(b.role) && b.role !== GUILD, '请选择频道和具体身份组');
  const layout=cards.fields(chosen);
  const start = b.start, monthly=cards.isCard(layout.layout);
  const end = b.end || (monthly?cards.monthEnd(start):start+7*DAY);
  check(Number.isSafeInteger(start) && start > now, '发送时间须晚于当前时间');
  check(Number.isSafeInteger(end) && end > start && (end-start<=30*DAY || (monthly && end===cards.monthEnd(start))), '请检查截止时间，应在发送后 30 天内，或使用月末福利模板的默认月底');
  return {title:b.title.trim(), body:b.body.trim(), channel:b.channel, role:b.role, start, end, code, coupon,...layout};
}

function announcement(c) {
  if(cards.isCard(c.layout))return cards.card(c);
  return {content:'<@&'+c.role+'>', allowed_mentions:{parse:[], roles:[c.role]},
    embeds:[{title:c.title, description:c.body+'\n\nClaim by <t:'+Math.floor(c.end/1000)+':f>.', color:0xe38b24}],
    components:[{type:1,components:[
      {type:2,style:2,label:'Get discount code',custom_id:'reward:code:'+c.id},
      {type:2,style:1,label:'Claim coupon',custom_id:'reward:coupon:'+c.id}
    ]}], nonce:c.id.replaceAll('-','').slice(0,24), enforce_nonce:true};
}

function service({read, write, provider, discord, now=Date.now}) {
  const mutate = fn => { const data=read(); const result=fn(data); write(data); return result; };
  const find = (d,id) => { const c=d.events.find(x=>x.id===id); check(c,'活动不存在'); return c; };
  function status(c) {return now()>=c.end && !['closed','failed','review'].includes(c.status) ? 'expired' : c.status;}
  function view(c) {
    const {claims, salt, ...fields}=c;
    return {...fields, status:status(c), claims_count:Object.keys(claims).length,
      review:Object.values(claims).filter(w=>['dispatching','unknown','rejected'].includes(w.state)).map(w=>({batch:w.batch,state:w.state}))};
  }
  async function save(b) {
    check(typeof b.id==='string' && /^[\da-f]{8}-(?:[\da-f]{4}-){3}[\da-f]{12}$/.test(b.id),'活动编号无效');
    const before=read().events.find(c=>c.id===b.id);
    // Repeated browser submissions use the same id. Revision checks also protect two editors.
    check((before?.version || 0)===b.version,'活动已更新，请刷新列表后重试');
    check(!before || ['scheduled','failed','sent'].includes(status(before)),'此活动不能修改');
    const fields=settings(b,now(),before);
    await discord.target(before?.status==='sent'?before:fields);
    const snapshot=fields.coupon===null?null:provider.validate(await provider.detail(fields.coupon));
    return mutate(d=>{
      const old=d.events.find(c=>c.id===b.id);
      check((old?.version || 0)===b.version && (!old || status(old)===status(before)), '活动状态已变化，请刷新');
      if(old?.status!=='sent') settings(b,now(),old);
      const c=old || {id:b.id,version:0,claims:{},salt:randomUUID()};
      Object.assign(c,fields,{snapshot,version:c.version+1,status:old?.status==='sent'?'sent':'scheduled',error:''});
      if(!old) d.events.push(c);
      return view(c);
    });
  }
  function close(b) {
    return mutate(d=>{const c=find(d,b.id);check(c.version===b.version && !['sending','closed'].includes(c.status),'请刷新活动状态后重试');
      c.status='closed'; c.version++; return view(c);});
  }
  let ticking=false, lastPrune=0;
  const nextCheck=new Map();
  function original(message,c){
    function descendants(items){return (items||[]).flatMap(x=>[x,...descendants(x.components)]);}
    const buttons=descendants(message?.components);
    const actions=cards.isCodeOnly(c.layout)?['code']:['code','coupon'];
    return message?.author?.id===APP && actions.every(a=>buttons.some(b=>(b.custom_id || b.customId)==='reward:'+a+':'+c.id));
  }
  function recordPost(c,message){
    return mutate(d=>{const x=find(d,c.id);
      if(['sending','review'].includes(x.status)){x.message=message.id;x.status='sent';x.error='';x.version++;}
      return x;});
  }
  async function tick() {
    if(ticking)return;
    ticking=true;
    try {
      if(now()-lastPrune>=3600000){
        const d=read(), rows=d.events.filter(c=>now()<c.end+30*DAY);
        let changed=rows.length!==d.events.length;
        for(const c of rows) for(const [key,w] of Object.entries(c.claims)){
          if(now()-w.at>=30*DAY){delete c.claims[key];changed=true;}
        }
        if(changed)write({events:rows});lastPrune=now();
      }
      for(const item of read().events) {
        if(item.status==='review' && item.end>now() && (nextCheck.get(item.id)||0)<=now() && discord.recent){
          nextCheck.set(item.id,now()+300000);
          try{
            const messages=await discord.recent(item.channel);
            const hits=messages.filter(m=>original(m,item));
            if(hits.length===1)recordPost(item,hits[0]);
          }catch{ /* An uncertain send is never repeated. */ }
        }
        if(item.status!=='scheduled'||item.start>now()||item.end<=now())continue;
        let c;
        try {
          const channel=await discord.target(item);
          c=mutate(d=>{const x=find(d,item.id);
            if(x.status!=='scheduled'||x.version!==item.version||x.end<=now())return null;
            x.status='sending';x.version++;return {...x};});
          if(!c)continue;
          const result=await discord.post(channel,announcement(c),c.layout?cards.bannerFile(c.banner):null);
          check(/^\d{17,20}$/.test(result?.id),'未取得 Discord 消息编号');
          recordPost(c,result);
        } catch(e) {
          mutate(d=>{const x=find(d,item.id);
            if(!c && (x.status!=='scheduled'||x.version!==item.version)) return;
            const uncertain=c && ![400,401,403,404].includes(e.status);
            x.status=uncertain?'review':'failed';x.error=uncertain?'Discord 发送结果待核对，请查看目标频道':c?'Discord 拒绝发送，请检查频道权限后重新排期':String(e.message).slice(0,180);x.version++;
          });
        }
      }
    } finally {ticking=false;}
  }
  function recover(){
    const d=read();let changed=false;
    for(const c of d.events) {
      if(c.status==='sending'){c.status='review';c.error='发送中服务重启，请核对原通知';c.version++;changed=true;}
      for(const w of Object.values(c.claims))if(w.state==='dispatching'){w.state='unknown';changed=true;}
    }
    if(changed)write(d);
  }
  function access(d,i,id) {
    const c=d.events.find(e=>e.id===id);
    check(c && c.status==='sent' && now()>=c.start && now()<c.end,'This reward is closed or unavailable.');
    check(i.guildId===GUILD && i.channelId===c.channel && i.message?.id===c.message,'Open the original reward announcement to claim.');
    const roles=i.member?.roles;
    check(roles?.cache?.has(c.role) || (Array.isArray(roles)&&roles.includes(c.role)), 'This reward is for members of the role tagged in this announcement.');
    return c;
  }
  const privateReply = content=>({content,flags:64,allowedMentions:{parse:[]}});
  const report = w => (STATES[w.state]||STATES.unknown)+(['unknown','rejected','dispatching'].includes(w.state)?' Reference: '+w.batch:'');
  async function lookup(c,uid,w){
    if(w.state!=='pending'||!w.job_id)return w;
    let result;
    try{result=await provider.reconcile(w);}catch{return w;}
    return mutate(d=>{const row=find(d,c.id).claims[uid];
      if(!row || row.batch!==w.batch || row.state!=='pending')return row || w;
      Object.assign(row,result); if(row.state!=='pending')delete row.email;return row;});
  }
  async function handle(i) {
    const [prefix,action,id]=String(i.customId||'').split(':');
    if(prefix!=='reward')return;
    try{
      if(id==='preview' || id==='preview-code') {
        check(i.guildId===GUILD && i.channelId===cards.PREVIEW_CHANNEL,'Open the sample in the private event test channel.');
        if(i.isButton() && action==='code')return await i.reply(privateReply('Preview only · Your sample discount code is `D4-PREVIEW`.'));
        if(id==='preview-code')return await i.reply(privateReply('This event offers a discount code only.'));
        if(i.isButton() && action==='coupon')return await i.showModal(emailModal(id));
        if(i.isModalSubmit() && action==='email')return await i.reply(privateReply('Preview complete. No coupon was issued.'));
        return;
      }
      const event=read().events.find(e=>e.id===id);
      if(event?.status==='review' && i.guildId===GUILD && i.channelId===event.channel && original(i.message,event))recordPost(event,i.message);
      const c=access(read(),i,id),uid=i.user.id;
      if(i.isButton() && action==='code')return await i.reply(privateReply('Your exclusive MMOEXP discount code: `'+c.code+'`'));
      if(cards.isCodeOnly(c.layout))return await i.reply(privateReply('This event offers a discount code only.'));
      if(i.isButton() && action==='coupon' && !c.claims[uid]) {
        return await i.showModal(emailModal(id));
      }
      if(!(i.isButton()&&action==='coupon') && !(i.isModalSubmit()&&action==='email'))return;
      await i.deferReply({flags:64});
      if(c.claims[uid])return await i.editReply(report(await lookup(c,uid,c.claims[uid])));
      const email=provider.email(String(i.fields.getTextInputValue('email')).trim());
      let snap;
      try{snap=provider.validate(await provider.detail(c.coupon));}catch{throw Error('This coupon is currently unavailable. Please contact a moderator.');}
      check(JSON.stringify(snap)===JSON.stringify(c.snapshot),'The coupon terms changed. Please try again after a moderator updates this reward.');
      const reservation=mutate(d=>{
        const current=access(d,i,id);
        if(current.claims[uid])return {existing:current.claims[uid]};
        check(current.coupon===c.coupon && JSON.stringify(current.snapshot)===JSON.stringify(snap),'The reward changed. Open the coupon button again.');
        const emailKey=digest(current.salt+email);
        check(!Object.values(current.claims).some(w=>w.emailKey===emailKey),'This email already claimed a coupon from this event.');
        const batch='RN_'+digest(id+':'+uid).slice(0,32);
        current.claims[uid]={batch,state:'dispatching',at:now(),coupon:c.coupon,emailKey};
        return {batch};
      });
      if(reservation.existing)return await i.editReply(report(reservation.existing));
      let result;
      try{result=await provider.grant(c.coupon,email,reservation.batch);}catch{result={state:'unknown'};}
      const w=mutate(d=>{const row=find(d,id).claims[uid];if(!row || row.batch!==reservation.batch)return null;
        Object.assign(row,result); if(result.state==='pending')row.email=email; return row;});
      return await i.editReply(w?report(w):'Check delivery in your MMOEXP account.');
    }catch(e){
      const msg=e.message || 'Unable to process your request. Please try again.';
      if(i.deferred || i.replied)await i.editReply({content:msg,allowedMentions:{parse:[]}}).catch(()=>{});
      else await i.reply(privateReply(msg)).catch(()=>{});
    }
  }
  return {save,close,tick,handle,recover,list:()=>read().events.map(view).reverse()};
}
function emailModal(id){
  return {title:'Claim your MMOEXP coupon',custom_id:'reward:email:'+id,
    components:[{type:1,components:[{type:4,custom_id:'email',label:'MMOEXP account email',style:1,required:true,max_length:254,placeholder:id==='preview'?'Use a sample email for this test':'Use the email for your MMOEXP account'}]}]};
}
module.exports={APP,GUILD,DAY,service,announcement};
