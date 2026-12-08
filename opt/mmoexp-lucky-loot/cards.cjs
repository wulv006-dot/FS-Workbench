'use strict';
const C=require('./core.cjs');
const APP='1570345932699074611',POLICY='https://47.85.224.112/lucky-loot/privacy';
const stamp=t=>`<t:${Math.floor(t/1000)}:R>`;
const cooldownRule='If you win a weekly prize, you sit out the next two weekly prize draws, even if you don’t claim it. You can still use the weekly discount.';

const claimMessages={unclaimed:'You won! Click Claim reward and enter your own registered MMOEXP account email. One coupon per email per activity. Rewards cannot be transferred.',dispatching:'Your reward is being processed. Click Claim reward to check your reward.',pending:'Your reward is being processed. Click Claim reward to check your reward.',confirmed:'Your coupon has been issued to your MMOEXP account.',pending_register:'This email was not registered. If it was mistyped, click Edit email. If it is correct, create an MMOEXP account with that email.',unknown:'Your claim requires moderator review. Please do not submit it again.',limit:'This email has reached the claim limit for this coupon.',rejected:'Your reward could not be issued. Please contact a moderator.',manual_pending:'Your email was recorded privately. A moderator will arrange your reward.',manual_delivered:'A moderator has marked your reward as delivered.'};
function claimStatus(w){if(w.state==='pending_register'&&w.email_correction)return 'Your corrected email is saved for verification. No additional coupon has been sent.';return claimMessages[w.state]||'Please contact a moderator to check your reward.';}
function claimControls(c,uid){const w=c.winners?.find(x=>x.user_id===uid);if(!w||!['unclaimed','pending_register'].includes(w.state))return [];return [{type:1,components:[{type:2,style:1,label:w.state==='pending_register'?'Edit email':'Enter email again',custom_id:'ll:'+(w.state==='pending_register'?'edit_email:':'claim:')+c.id}]}];}
const memberErrors={"报名尚未开始或已经截止":"Registration has not started or has already closed.","你不符合本次活动的参与条件":"You do not meet the eligibility requirements for this giveaway.","请填写一个有效的注册邮箱":"Please enter one valid MMOEXP account email address.","找不到活动":"This giveaway is no longer available.","本活动人数已达上限":"This giveaway has reached its entry limit.","领奖尚未开放或已过期":"Reward claiming is not open or the claim deadline has passed.","你不是本次中奖者":"Only winners of this giveaway may claim a reward.","领奖处理中":"Your claim is being processed. Click Claim reward to check your reward.","请先加入活动服务器":"Please join the giveaway server first.","此邮箱已用于本次活动的其他奖励":"This email has already been used for another reward in this giveaway.","券模板已有变化，需管理员核对后处理":"The coupon settings have changed. Please contact a moderator.","已有领取记录":"A claim has already been recorded. Click Claim reward to check your reward."};
function memberError(message){const value=String(message);return memberErrors[value]||Object.values(memberErrors).find(x=>x===value)||(['Only an unissued, unregistered-email claim can be corrected.','Please enter a different email address.','This email is already linked to another claim in this activity.','No MMOEXP account was found for this email. Register at MMOEXP, then click Claim reward to submit again.','Account verification is temporarily unavailable. No coupon was sent. Please try again later.','Email confirmation expired. Click Claim reward to start again.','Only winners may claim.','Wrong server','Confirmation expired; run /privacy-delete again.','Deletion verification failed. Contact a moderator.','A delivery needs reconciliation before all related records can be removed. Please contact a moderator.'].includes(value)?value:'We could not complete your request. Please try again later or contact a moderator.');}

function entryHint(c){
 if(['closed','drawn','cancelled','expired','attention'].includes(c.status)||Date.now()>=c.end_at)return '🔒 Entries for this giveaway are closed. See the results card for any available claims, or watch this channel for the next giveaway.';
 if(c.status==='scheduled'&&Date.now()<c.start_at)return '⏳ Entries open <t:'+Math.floor(c.start_at/1000)+':F>. Use the activity card when registration opens.';
 if(c.mode==='button')return '🎟️ Click **Join giveaway** below — you’re in!';
 if(c.mode==='button_chat')return `🎟️ Join below, then send ${c.messages_required} message${c.messages_required===1?'':'s'} in <#${c.chat_channel_id}>.`;
 if(c.mode==='chat')return `💬 Send ${c.messages_required} message${c.messages_required===1?'':'s'} in <#${c.chat_channel_id}> to enter.`;
 return `💬 Send ${c.keyword_requires_mention?'<@'+APP+'> ':''}**${c.keyword}** in <#${c.chat_channel_id}>.`;
}
function rules(c){
 const lines=[entryHint(c),'🎫 One entry per person. Free to enter; no purchase needed.','📧 Winners must use their own registered MMOEXP account email. Create an account before claiming if needed.','🔒 One prize coupon per email per activity. Coupons and participation codes are for personal use only. No sharing or transfers.'];
 if(['chat','button_chat'].includes(c.mode))lines.push(`Messages count once every ${c.cooldown_seconds}s. Extra messages do not improve your odds.`);
 if(c.weekly_draw_episode)lines.push(cooldownRule);
 if(c.test_only)lines.push('🧪 Administrator-only test.');
 if(c.eligible_roles.length)lines.push('Eligible roles: '+c.eligible_roles.map(x=>'<@&'+x+'>').join(', '));
 if(c.eligible_users.length)lines.push(c.eligible_roles.length?'Selected members may also enter.':'Selected members only.');
 if(c.excluded_roles.length)lines.push('Excluded roles: '+c.excluded_roles.map(x=>'<@&'+x+'>').join(', '));
 if(c.min_account_days)lines.push(`Account age: ${c.min_account_days}+ days.`);
 if(c.min_join_days)lines.push(`Server membership: ${c.min_join_days}+ days.`);
 lines.push(`Entry closes <t:${Math.floor(c.end_at/1000)}:F> · Draw <t:${Math.floor(c.draw_at/1000)}:F>.`);
 if(c.weekly_discount?.mode==='fixed8')lines.push('Weekly discount: 8% OFF. Click Weekly code to view the current code privately. No giveaway entry is required. The code rotates weekly and expires at the stated time. Missed entry? Contact <@1037677694487384104> for an exclusive mystery discount code.');
 else if(c.weekly_discount?.enabled)lines.push('Weekly participation discount: 5% / 6% / 7% / 8% off with 50% / 25% / 15% / 10% odds. One random code per qualified participant, per activity. Codes expire at the participation discount deadline. Joining later does not extend validity. View your code privately with My entry.');
 lines.push(`Random draw; one prize per person. Claim within ${c.claim_hours} hours. If there are fewer eligible entries, fewer prizes are awarded.`);
 return lines.join('\n');
}
function rewardRules(c){return c.prizes.map(p=>{
 const s=p.coupon_snapshot;if(!s)return `**${p.label}** · ${p.quantity} winner${p.quantity===1?'':'s'}`;
 return `**${p.label}** · ${p.quantity} winner${p.quantity===1?'':'s'}\n${Number(s.attain)===0?'No minimum spend':'Minimum spend $'+s.attain} · ${s.mode_type===1?'$'+s.reduce+' off':'discount '+s.reduce} · ${s.days?s.days+' days validity':'fixed validity'} · ${s.repeat_qty||'unlimited'} per account\n${s.game_id?'Game restriction: '+s.game_id:'All games'} · MMOEXP account delivery`;
}).join('\n\n');}
function details(c){return {embeds:[{title:'📋 Activity rules',description:rules(c).slice(0,4096),color:0x7c6cf0,fields:[{name:'🎁 Reward details',value:rewardRules(c).slice(0,1024)}]}],components:[{type:1,components:[{type:2,style:5,label:'🔒 Privacy policy',url:POLICY}]}],allowedMentions:{parse:[]}};}
function buttons(c,drawn=false){
 const closed=['closed','drawn','cancelled','expired','attention'].includes(c.status)||Date.now()>=c.end_at;
 const scheduled=c.status==='scheduled'&&Date.now()<c.start_at;
 const primary=drawn?{label:'🎁 Claim reward',custom_id:'ll:claim:'+c.id,style:3,disabled:!(c.winners||[]).length}:{label:closed?'🔒 Entry closed':scheduled?'⏳ Entry not open yet':'🎟️ Join giveaway',custom_id:'ll:join:'+c.id,style:1,disabled:closed||scheduled||c.mode==='chat'||c.mode==='keyword'};
 return [{type:1,components:[{type:2,...primary},{type:2,style:2,label:'🎟️ Weekly code',custom_id:'ll:weekly_code:'+c.id},{type:2,style:2,label:'📋 Rules',custom_id:'ll:rules:'+c.id},{type:2,style:5,label:'🔒 Privacy',url:POLICY}]}];
}
function footer(c,drawn){return drawn?'MMOEXP · Thanks for playing! 🍀':'MMOEXP · One entry, one chance 🍀';}
function card(c,drawn=false){
 const empty=drawn&&!(c.winners||[]).length;
 const fields=[];let description;
 if(drawn){
  const copy=c.result_content==='Congratulations to our winners! Click Claim reward to enter your email privately.'?'GG, winners! Your reward is ready. 🍀':c.result_content;
  description=empty?'🌙 No eligible entries this time. Catch the next giveaway!':(copy||'GG, winners! Your reward is ready.').slice(0,700)+'\n\n🎁 Winners: click **Claim reward** and enter your own registered MMOEXP account email. Create an MMOEXP account first if needed.\n🔒 One coupon per email per activity. No transfers.';
  for(let p=0;p<c.prizes.length;p++){const users=c.winners.filter(w=>w.prize_index===p).map(w=>'<@'+w.user_id+'>');for(let j=0;j<users.length;j+=30)fields.push({name:'🏆 '+c.prizes[p].label,value:users.slice(j,j+30).join(' ')});}
  if(!empty)fields.push({name:'⏳ Claim deadline',value:stamp(c.claim_deadline)});if(c.weekly_discount?.mode==='fixed8')fields.push({name:'Missed this week’s entry?',value:'Contact <@1037677694487384104> for an exclusive mystery discount code.'});
 }else{
  const fixed=c.weekly_discount?.mode==='fixed8';
  description=fixed?entryHint(c):c.content.replaceAll('MMOEXP_CC','<@1037677694487384104>').slice(0,450);
  if(c.weekly_draw_episode)description+='\n'+cooldownRule;
  if(['closed','drawn'].includes(c.status)&&!fixed)description+='\n🔒 Entries are closed.';else if(!fixed)description+='\n'+entryHint(c);
  fields.push({name:'🎁 Prizes',value:c.prizes.map(p=>`**${p.quantity} × ${p.label}**`).join(' · ').slice(0,1024)});
  fields.push({name:'⏰ Entry closes',value:stamp(c.end_at),inline:true},{name:'🎲 Draw',value:stamp(c.draw_at),inline:true});
  if(c.weekly_discount?.enabled)fields.push({name:fixed?'🎟️ This week’s discount · 8% OFF':'🎟️ Participation reward',value:fixed?'Click Weekly code to view the current code privately. No entry required.':'Your participation code is shown privately after joining.'});
  if(fixed)fields.push({name:'Missed entry?',value:'Contact <@1037677694487384104> for a mystery discount code.'});
 }
 const everyone=c.audience_mode==='everyone';
 const mentions=c.mention_roles.map(x=>'<@&'+x+'>').concat(c.mention_users.map(x=>'<@'+x+'>'));
 return {content:(everyone?['@everyone']:mentions).join(' '),embeds:[{title:(c.test_only?'🧪 ':'')+(drawn?'🎉 Winners — ':'🎁 ')+c.title,color:drawn?0x42d6a4:0x8b6cef,description,fields,footer:{text:footer(c,drawn)}}],components:buttons(c,drawn),allowed_mentions:{parse:everyone?['everyone']:[],roles:c.mention_roles,users:drawn?[...new Set([...c.mention_users,...c.winners.map(w=>w.user_id)])]:c.mention_users,replied_user:false}};
}
function announcement(c,uid){const template=c.join_template&&!/\p{Script=Han}/u.test(c.join_template)?c.join_template:'🎉 {user} has joined {activity}! Good luck! 🍀';return {content:template.replaceAll('{user}','<@'+uid+'>').replaceAll('{activity}',c.title).slice(0,1800),allowed_mentions:{parse:[],users:[uid],roles:[],replied_user:false}};}
function baseProgress(c,uid){const e=c.entries[uid],w=c.winners?.find(w=>w.user_id===uid);if(w)return `🏆 **${c.prizes[w.prize_index].label}**\n${claimStatus(w)}`;if(C.qualified(c,e))return '✅ You’re entered. Good luck! 🍀';if(c.mode==='button')return entryHint(c);return `💬 Progress: ${e?.count||0}/${c.messages_required}\n${entryHint(c)}`;}
function progress(c,uid){return baseProgress(c,uid)+C.weeklyText(c,uid);}
function privateDiscount(c,uid,content=baseProgress(c,uid),now=Date.now()){
 const controls=claimControls(c,uid),extra=controls.length?{components:controls}:{};
 const assigned=c.entries[uid]?.weekly_discount,row=c.weekly_discount?.snapshots?.[assigned?.tier];
 if(!c.weekly_discount?.enabled||!assigned||!row||now>=C.weeklyExpiry(c))return {content:content+C.weeklyText(c,uid,now),embeds:[],...extra};
 const expires=new Intl.DateTimeFormat('en-US',{timeZone:'Asia/Shanghai',month:'short',day:'numeric',year:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(assigned.expires_at);
 return {content,...extra,embeds:[{color:0x197b83,title:`🎟️ ${assigned.percent}% OFF · Participation reward`,description:'# '+row.code,fields:[{name:'Use by',value:expires+' (UTC+8)',inline:false}],footer:{text:'MMOEXP checkout • Prize draw is separate'}}]};
}
function currentWeeklyDiscount(discount){
 const time=Math.floor(discount.expires_at/1000);
 return {content:'',embeds:[{color:0x197b83,title:'🎟️ This week’s discount · 8% OFF',description:'# '+discount.code,fields:[{name:'Valid until',value:'<t:'+time+':F> · <t:'+time+':R>'}],footer:{text:'MMOEXP checkout • Personal use only • No sharing or transfers'}}],components:[]};
}
function scheduleCard(campaigns,channel,now=Date.now()){
 const rows=campaigns.filter(c=>c.channel_id===channel&&!c.test_only);
 const live=rows.filter(c=>['open','closed'].includes(c.status)).sort((a,b)=>b.start_at-a.start_at)[0];
 const next=rows.filter(c=>c.status==='scheduled').sort((a,b)=>a.start_at-b.start_at)[0];
 const footer={text:'MMOEXP · Live schedule'},color=0x197b83;
 if(live){
  const url=live.start_message?.id?'https://discord.com/channels/'+C.GUILD+'/'+channel+'/'+live.start_message.id:null;
  if(live.start_message?.state!=='sent')return {title:'⏳ '+live.title,description:'The activity announcement is being checked. Please check back soon.',color,footer};
  if(now<live.end_at&&live.status==='open')return {title:'🟢 Entries open · '+live.title,description:'Closes <t:'+Math.floor(live.end_at/1000)+':R>\n'+(url?'[Join on the activity card]('+url+')':'See the newest activity card.'),color,footer};
  if(now<live.draw_at)return {title:'🎲 Draw countdown · '+live.title,description:'# <t:'+Math.floor(live.draw_at/1000)+':R>\n<t:'+Math.floor(live.draw_at/1000)+':F>',color,footer};
  return {title:'🎲 '+live.title,description:'The draw is being processed. Check the activity card for results.',color,footer};
 }
 if(next){if(now>=next.start_at)return {title:'⏳ '+next.title,description:'The activity is starting soon. Watch for the new entry card.',color,footer};const t=Math.floor(next.start_at/1000);return {title:'⏳ Next giveaway · '+next.title,description:'# <t:'+t+':R>\n<t:'+t+':F>',color,footer};}
 return {title:'🎁 Next Weekly giveaway',description:'No giveaway is open right now. The next draw has not been announced yet.\nUse **Weekly code** to check this week’s discount privately — no giveaway entry required.',color,footer};
}
function pinnedSchedulePayload(message,banner,hints=[]){
 const attachments=[...(message.attachments||[]),...hints];
 const rules=message.embeds.filter(e=>e.footer?.text!=='MMOEXP · Live schedule').map(e=>{
  const out={};for(const k of ['title','description','color','fields','url'])if(e[k]!==undefined)out[k]=e[k];
  if(e.image?.url){const file=attachments.find(a=>e.image.url.includes('/'+a.id+'/'));out.image={url:file?'attachment://'+file.filename:e.image.url};}
  if(e.footer?.text)out.footer={text:e.footer.text};return out;
 });
 C.need(rules.length>0&&rules.length<10,'规则卡片缺失或数量超限');
 return {embeds:[...rules,banner],allowed_mentions:{parse:[]}};
}
module.exports={currentWeeklyDiscount,pinnedSchedulePayload,scheduleCard,claimControls,privateDiscount,claimStatus,memberError,card,buttons,entryHint,rules,details,announcement,progress,footer};
