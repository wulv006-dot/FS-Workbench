'use strict';
const fs=require('node:fs'),path=require('node:path'),http=require('node:http'),crypto=require('node:crypto');
const {Client,GatewayIntentBits,Partials,PermissionFlagsBits,ModalBuilder,TextInputBuilder,TextInputStyle,ActionRowBuilder,MessageFlags,MessageType}=require('discord.js');
const C=require('./core.cjs'),coupon=require('./coupon.cjs'),{Store}=require('./store.cjs');
const APP='1570345932699074611',TEST_CHANNEL='1570346273330954270';
const DATA=process.env.LOOT_DATA||'/var/lib/mmoexp-lucky-loot',KEY=process.env.LOOT_KEY||'/etc/mmoexp-lucky-loot/data.key',TOKEN=process.env.LOOT_TOKEN||'/etc/mmoexp-lucky-loot/token';
const SOCK=process.env.LOOT_SOCKET||'/run/mmoexp-lucky-loot/control.sock';
const MC=process.env.LOOT_MESSAGE_CONTENT==='1';
const store=new Store(path.join(DATA,'state.enc'),KEY,{onProgressError:e=>{
 lastError='Chat progress could not be saved';
 console.error(lastError,e);
}});
const client=new Client({intents:[GatewayIntentBits.Guilds,GatewayIntentBits.GuildMessages,...(MC?[GatewayIntentBits.MessageContent]:[])],partials:[Partials.Channel],sweepers:{messages:{interval:60,lifetime:60}},allowedMentions:{parse:[]}});
let lastRotation=0,rotationError='';
async function rotateWeekly(){if(Date.now()-lastRotation<60000)return;lastRotation=Date.now();try{await new Promise((resolve,reject)=>require('node:child_process').execFile('/opt/python39/bin/python3.9',[path.join(__dirname,'rotate_discounts.py')],{timeout:150000},err=>err?reject(err):resolve()));rotationError='';}catch(e){rotationError='每周8%折扣轮替失败，请检查rotation-status与原编辑回执，勿盲重试';}}
let token='',busy=false,connecting=false,lastError='',lastTick=0,mutating=false,lastCleanup=0;
const privateFlags=MessageFlags.Ephemeral;
function memberInfo(m){return {id:m.id,bot:m.user.bot,pending:m.pending,admin:m.permissions.has(PermissionFlagsBits.Administrator),roles:[...m.roles.cache.keys()],created_at:m.user.createdTimestamp,joined_at:m.joinedTimestamp};}
async function member(uid){const g=await client.guilds.fetch(C.GUILD);return memberInfo(await g.members.fetch({user:uid,force:true}));}
function activity(cid){const c=store.data.campaigns[cid];C.need(c,'找不到活动');return c;}
function change(cid,fn){return store.update(s=>fn(s.campaigns[cid],s));}
const Cards=require('./cards.cjs'),{card,rules}=Cards,M=require('./metrics.cjs'),WeeklyCode=require('./weekly-code.cjs');
async function currentWeeklyCode(){try{return await WeeklyCode.currentCode(JSON.parse(fs.readFileSync(path.join(DATA,'rotation.json'),'utf8')),rotationStatus());}catch(_){throw Error(WeeklyCode.UNAVAILABLE);}}
async function dc(path,method='GET',body){const r=await fetch('https://discord.com/api/v10'+path,{method,headers:{Authorization:'Bot '+token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(25000),redirect:'error'});C.need(r.ok,'Discord HTTP '+r.status);return r.status===204?null:r.json();}
async function postOnce(cid,key,body){const c=activity(cid);if(c[key]?.state)return;
 const nonce=String(BigInt('0x'+crypto.createHash('sha256').update(cid+key).digest('hex').slice(0,16)));
 change(cid,x=>x[key]={state:'sending',nonce,at:Date.now()});
 try{const msg=await dc('/channels/'+c.channel_id+'/messages','POST',{...body,nonce,enforce_nonce:true});change(cid,x=>x[key]={state:'sent',id:msg.id,nonce,at:Date.now()});}
 catch(e){change(cid,x=>{x[key].state='unknown';x[key].error='发送结果待核对；不会重复发帖';});}
}
async function pinStart(cid){const c=activity(cid);if(!c.pin_message||!c.start_message?.id||c.pin_state)return;
 change(cid,x=>x.pin_state='sending');try{await dc('/channels/'+c.channel_id+'/messages/pins/'+c.start_message.id,'PUT');change(cid,x=>x.pin_state='pinned');}catch(e){change(cid,x=>{x.pin_state='unknown';x.error='活动已发布；置顶未确认，请核对频道权限后刷新卡片';});}}
async function refreshStart(cid){const c=activity(cid);if(!c.start_message?.id)return;const payload=card(c,c.channel_id===M.CHANNEL&&c.status==='drawn');payload.allowed_mentions={parse:[]};try{await dc('/channels/'+c.channel_id+'/messages/'+c.start_message.id,'PATCH',payload);}catch(e){change(cid,x=>x.card_error='活动卡片刷新失败，可在看板重试');}}
async function publishResults(cid){
 const c=activity(cid);if(c.channel_id!==M.CHANNEL)return postOnce(cid,'result_message',card(c,true));
 C.need(c.start_message?.id,'活动卡片不存在，开奖结果待核对');
 if(!c.result_message){const payload=card(c,true);payload.content='';payload.allowed_mentions={parse:[]};await dc('/channels/'+c.channel_id+'/messages/'+c.start_message.id,'PATCH',payload);change(cid,x=>x.result_message={state:'sent',id:x.start_message.id,at:Date.now()});}
 const mentions=card(c,true);await postOnce(cid,'result_notice',{content:mentions.content+' 🎉 The weekly draw is complete! Winners and claims: https://discord.com/channels/'+C.GUILD+'/'+c.channel_id+'/'+c.start_message.id,allowed_mentions:mentions.allowed_mentions});
}
let lastPinnedSchedule='',nextPinnedScheduleAttempt=0;
async function syncPinnedSchedule(){
 const banner=Cards.scheduleCard(Object.values(store.data.campaigns),M.CHANNEL),signature=JSON.stringify(banner);
 if(signature===lastPinnedSchedule||Date.now()<nextPinnedScheduleAttempt)return;
 nextPinnedScheduleAttempt=Date.now()+60000;
 try{
  const message=await dc('/channels/'+M.CHANNEL+'/messages/1571036006860329012');C.need(message.pinned&&message.author?.id===APP,'置顶规则消息不匹配');
  const hints=store.data.settings.pinned_rule_attachments||[],payload=Cards.pinnedSchedulePayload(message,banner,hints);
  await dc('/channels/'+M.CHANNEL+'/messages/1571036006860329012','PATCH',payload);
  const files=[...new Map([...hints,...(message.attachments||[]).map(a=>({id:a.id,filename:a.filename}))].map(a=>[a.id,a])).values()];
  lastPinnedSchedule=signature;store.update(s=>{s.settings.pinned_schedule_error='';s.settings.pinned_rule_attachments=files;});
 }catch(e){store.update(s=>s.settings.pinned_schedule_error='置顶倒计时刷新失败，请检查原规则消息/置顶状态/机器人权限');}
}
const pendingAnnouncements=new Map();
let announceBusy=false,nextAnnounceAt=0,announceTimer=null,shuttingDown=false;
function enqueueAnnouncement(cid,uid){pendingAnnouncements.set(cid+':'+uid,[cid,uid]);}
function scheduleAnnouncements(){
 if(shuttingDown||!pendingAnnouncements.size||announceTimer||!client.isReady())return;
 announceTimer=setTimeout(()=>{
  announceTimer=null;
  flushAnnouncements().catch(()=>{lastError='Join announcement queue failed';});
 },Math.max(0,nextAnnounceAt-Date.now())).unref();
}
async function flushAnnouncements(){
 if(shuttingDown||announceBusy||!pendingAnnouncements.size||!client.isReady())return;
 if(Date.now()<nextAnnounceAt){scheduleAnnouncements();return;}
 announceBusy=true;
 try{for(const [key,[cid,uid]] of pendingAnnouncements){
  const c=store.data.campaigns[cid];
  if(c?.entries[uid]?.announcement?.state!=='pending'){pendingAnnouncements.delete(key);continue;}
  if(c.status!=='open'||Date.now()>=c.end_at){
   change(cid,x=>x.entries[uid].announcement.state='skipped');
   pendingAnnouncements.delete(key);continue;
  }
  const nonce=String(BigInt('0x'+crypto.createHash('sha256').update(c.id+':join:'+uid).digest('hex').slice(0,16)));
  change(c.id,x=>x.entries[uid].announcement={state:'sending',nonce,at:Date.now()});
  pendingAnnouncements.delete(key);nextAnnounceAt=Date.now()+1100;
  try{const msg=await dc('/channels/'+c.announcement_channel_id+'/messages','POST',{...Cards.announcement(c,uid),nonce,enforce_nonce:true});change(c.id,x=>{if(x.entries[uid])x.entries[uid].announcement={state:'sent',id:msg.id,nonce,at:Date.now()};});}
  catch(e){change(c.id,x=>{if(x.entries[uid])x.entries[uid].announcement={state:'unknown',nonce,at:Date.now()};});}
  return;
 }}catch(e){nextAnnounceAt=Date.now()+1100;throw e;}
 finally{announceBusy=false;scheduleAnnouncements();}}
async function joinCampaign(cid,m){let first=false;change(cid,c=>{C.need(Object.keys(c.entries).length<10000||c.entries[m.id],'本活动人数已达上限');first=!c.entries[m.id]?.joined;const e=C.join(c,m,Date.now());C.weeklyAssign(c,m.id);M.event(c,first?'joined':'repeat_join');if(first&&c.announce_join)e.announcement={state:'pending',at:Date.now()};});
 if(first&&activity(cid).announce_join)enqueueAnnouncement(cid,m.id);
 await flushAnnouncements();return first;
}
async function recoverMessage(cid,key){const c=activity(cid);if(!['unknown','sending'].includes(c[key]?.state))return;
 const list=await dc('/channels/'+c.channel_id+'/messages?limit=100');const custom='ll:'+(key==='result_message'?'claim:':'join:')+cid;const hits=list.filter(m=>m.author.id===APP&&(m.components?.some(row=>row.components?.some(b=>b.custom_id===custom))||m.embeds?.some(e=>e.footer?.text==='Lucky Loot · '+cid+(key==='result_message'?' · Results':' · Seed '+c.commitment.slice(0,16)))));
 if(hits.length===1)change(cid,x=>x[key]={...x[key],state:'sent',id:hits[0].id});}
async function validateAudienceRoles(c,guild){
 if(c.audience_mode!=='roles')return;
 await guild.roles.fetch();for(const rid of c.eligible_roles){const role=guild.roles.cache.get(rid);C.need(role&&!role.managed&&C.playerRole(role.name),'只能选择以 player / players 结尾的玩家身份组，请刷新重选');}
}
async function preflight(c){if(c.channel_id===M.CHANNEL){c.announce_join=false;c.pin_message=false;}C.need(client.isReady(),'机器人未连接 Discord');const guild=await client.guilds.fetch(C.GUILD);const me=await guild.members.fetchMe();await validateAudienceRoles(c,guild);let publicationPermissions;
 for(const chId of new Set([c.channel_id,c.chat_channel_id,...(c.announce_join?[c.announcement_channel_id]:[])])){const ch=await guild.channels.fetch(chId);C.need(ch&&ch.isTextBased()&&[0,5].includes(ch.type),'仅支持本服务器的文字或公告频道');const p=ch.permissionsFor(me);if(chId===c.channel_id)publicationPermissions=p;C.need(p?.has([PermissionFlagsBits.ViewChannel,PermissionFlagsBits.ReadMessageHistory]),'机器人无法读取所选频道');if(chId===c.channel_id||c.announce_join&&chId===c.announcement_channel_id)C.need(p.has([PermissionFlagsBits.SendMessages,PermissionFlagsBits.EmbedLinks]),'机器人无法在所选频道发布活动');
  if(c.pin_message&&chId===c.channel_id)C.need(p.has(1n<<51n),'机器人尚无此频道的置顶消息权限');
  if(c.test_only){C.need(chId===TEST_CHANNEL,'测试活动只能使用管理员测试频道');const deny=ch.permissionOverwrites.cache.get(C.GUILD);C.need(deny?.deny.has(PermissionFlagsBits.ViewChannel),'测试频道必须保持私密');}}
 if(c.audience_mode==='everyone')C.need(publicationPermissions?.has(PermissionFlagsBits.MentionEveryone),'机器人在发布频道没有 @everyone 提及权限，请管理员在 Discord 开启后再发布');
 for(const roleId of [...c.eligible_roles,...c.excluded_roles,...c.mention_roles])C.need(guild.roles.cache.has(roleId),'所选身份组已不存在');
 for(const rid of c.mention_roles){const role=guild.roles.cache.get(rid);C.need(role.mentionable||publicationPermissions?.has(PermissionFlagsBits.MentionEveryone),'要提醒的身份组不可被机器人提及，请改选可提及身份组');}
 C.need(c.mode!=='keyword'||c.keyword_requires_mention||MC,'未开启消息正文权限：口令参与请加 @机器人');
 for(const p of c.prizes)if(p.type==='coupon')p.coupon_snapshot=coupon.validate(await coupon.detail(p.coupon_id));
 if(c.weekly_discount?.enabled){const fixed=c.weekly_discount.mode==='fixed8',rows=[];if(fixed){rows.push(null,null,null,coupon.discountValidate(await coupon.discountDetail(c.weekly_discount.discount_ids[0]),8,c.start_at,C.weeklyExpiry(c)));}else{for(let i=0;i<4;i++)rows.push(coupon.discountValidate(await coupon.discountDetail(c.weekly_discount.discount_ids[i]),C.WEEKLY_TIERS[i].percent,c.start_at,C.weeklyExpiry(c)));C.need(new Set(rows.map(x=>x.code.toLowerCase())).size===4,'四档不能使用同一个折扣码');}for(const other of Object.values(store.data.campaigns)){if(other.id===c.id||C.weeklyExpiry(other)===C.weeklyExpiry(c)||fixed)continue;C.need(!(other.weekly_discount?.snapshots||[]).some(old=>old&&rows.some(row=>row&&row.code.toLowerCase()===String(old.code).toLowerCase())),'该码已用于不同有效期的活动，不能延长或改期复用；测试与正式活动共用时应使用相同到期时间');}c.weekly_discount.snapshots=rows;}
}
async function drawCampaign(c,now){
 store.flushProgressSync();
 const blocked=C.recentWeeklyWinners(c,store.data.campaigns);
 const eligible = new Set(Object.keys(c.entries).filter(uid=>!blocked.has(uid)));
 const {entrants,hash}=C.drawOrder(c,eligible),winners=[];
 const count=c.prizes.reduce((total,p)=>total+p.quantity,0);
 const cooling=[...blocked].filter(uid=>C.qualified(c,c.entries[uid]));
 let cooldownExcluded=0;
 if((entrants.length&&count)||cooling.length){
  const guild=await client.guilds.fetch(C.GUILD);
  const stillEligible=async uid=>{
   try{return C.eligible(c,memberInfo(await guild.members.fetch({user:uid,force:true})),now);}
   catch(e){if(e.code===10007)return false;throw Error('成员资格复核失败，开奖暂缓');}
  };
  for(const uid of cooling)if(await stillEligible(uid))cooldownExcluded++;
  for(const uid of entrants){
   if(await stillEligible(uid))winners.push(uid);
   if(winners.length===count)break;
  }
 }
 change(c.id,x=>{
  C.need(winners.every(uid=>C.qualified(x,x.entries[uid])),'参与名单已变化，开奖暂缓');
  C.finishDraw(x,winners,Date.now());
  x.draw_algorithm='shuffle-then-verify-v1';
  x.candidate_hash=hash;
  x.candidate_count=entrants.length;
  if(x.weekly_draw_episode)x.cooldown_excluded_count=cooldownExcluded;
 });
}
async function tick(){if(shuttingDown||busy||!client.isReady())return;busy=true;lastTick=Date.now();try{
 scheduleAnnouncements();
 if(require.main===module)await rotateWeekly();
 for(const cid of Object.keys(store.data.campaigns)){let c=activity(cid),now=Date.now();
  if(c.status==='scheduled'&&now>=c.start_at){if(now>=c.end_at){change(cid,x=>{x.status='expired';x.error='机器人离线期间活动已过期，未发布';});continue;}
   try{await preflight(c);if(activity(cid).status!=='scheduled')continue;change(cid,x=>{x.status='open';});await postOnce(cid,'start_message',card(activity(cid)));await pinStart(cid);}catch(e){change(cid,x=>{if(x.status==='scheduled'){x.status='attention';x.error=e.message;}});}c=activity(cid);}
  if(c.status==='open'&&now>=c.end_at){change(cid,x=>x.status='closed');await refreshStart(cid);}
  c=activity(cid);
   if(['open','closed'].includes(c.status)&&now>=c.draw_at){try{await drawCampaign(c,now);
     await publishResults(cid);await refreshStart(cid);
   }catch(e){change(cid,x=>x.error=e.message);} }
  c=activity(cid);if(c.status==='drawn'&&(!c.result_message||(c.channel_id===M.CHANNEL&&!c.result_notice)))await publishResults(cid);
  for(const w of c.winners||[]){if(w.state==='pending'&&w.job_id){try{await reconcileWinner(cid,w.claim_id);}catch(e){/* retained for explicit review; no re-dispatch */}}}
 }
 if(require.main===module)await syncPinnedSchedule();
 if(Date.now()-lastCleanup>3600000){cleanup();lastCleanup=Date.now();}
}finally{busy=false;}}
function cleanup(){const now=Date.now();store.update(s=>{for(const [cid,c] of Object.entries(s.campaigns)){const expires=(c.claim_deadline||c.draw_at||c.created_at)+30*86400000;if(now>expires&&['drawn','cancelled','expired','draft','attention'].includes(c.status)){M.archive(s,c,now);delete s.campaigns[cid];}}s.audit=s.audit.filter(x=>now-x.at<7*86400000);});}
async function reconcileWinner(cid,wid){const w=activity(cid).winners.find(w=>w.claim_id===wid);C.need(w,'中奖记录不存在');if(!['pending','unknown'].includes(w.state))return;const r=await coupon.reconcile(w);change(cid,c=>Object.assign(c.winners.find(x=>x.claim_id===wid),r,{updated_at:Date.now()}));}
const inFlightClaims=new Set(),emailConfirmations=new Map();
async function claim(cid,uid,address){const c=activity(cid);C.need(c.status==='drawn'&&Date.now()<=c.claim_deadline,'领奖尚未开放或已过期');const w=c.winners.find(x=>x.user_id===uid);C.need(w,'你不是本次中奖者');
 if(w.state!=='unclaimed')return Cards.claimStatus(w);
 C.need(!inFlightClaims.has(w.claim_id),'领奖处理中');inFlightClaims.add(w.claim_id);
 try{const addr=C.email(address),p=c.prizes[w.prize_index];C.need(await member(uid),'请先加入活动服务器');
  C.need(!c.winners.some(x=>x.claim_id!==w.claim_id&&x.email===addr),'此邮箱已用于本次活动的其他奖励');
  if(p.type==='coupon'){const row=coupon.validate(await coupon.detail(p.coupon_id));C.need(JSON.stringify(row)===JSON.stringify(p.coupon_snapshot),'券模板已有变化，需管理员核对后处理');}
  const batch='LL_'+cid.replace(/-/g,'')+'_'+w.claim_id.slice(0,8);
  // Persist admission before any external write; no unknown outcome is ever reissued.
  change(cid,x=>{const record=x.winners.find(r=>r.claim_id===w.claim_id);C.need(record?.state==='unclaimed','已有领取记录');C.need(!x.winners.some(r=>r.claim_id!==w.claim_id&&String(r.email||'').trim().toLowerCase()===addr),'此邮箱已用于本次活动的其他奖励');M.event(x,'claim_admitted');record.email=addr;record.batch=batch;record.state=p.type==='manual'?'manual_pending':'dispatching';record.updated_at=Date.now();record.reason=p.type==='manual'?'已登记，等待管理员发放':'后台正在发放';});
  if(p.type==='manual')return 'Email recorded privately. A moderator will arrange your reward.';
  let result;try{result=await coupon.grant(p.coupon_id,addr,batch);}catch(e){result={state:'unknown',reason:'后台结果待核对，请勿重复领取'};}
  change(cid,x=>{const record=x.winners.find(r=>r.claim_id===w.claim_id);if(record)Object.assign(record,result,{updated_at:Date.now()});});
  return result.state==='confirmed'?'Your coupon has been sent to this MMOEXP account. Sign in to view it.':result.state==='pending_register'?'Coupon delivery is pending for this email. Register an MMOEXP account with this email to receive it. If mistyped, use Edit email.':result.state==='pending'?'Your reward is being processed. Click Claim reward to check your reward.':'Your claim is recorded and requires moderator review. It will not be sent twice.';
 }finally{inFlightClaims.delete(w.claim_id);}}
function requestEmailCorrection(cid,uid,address){
 const addr=C.email(address);return change(cid,c=>{const w=c.winners?.find(x=>x.user_id===uid);
 C.need(c.status==='drawn'&&w?.state==='pending_register'&&!w.member_coupon_id,'Only an unissued, unregistered-email claim can be corrected.');
 C.need(addr!==String(w.email||'').toLowerCase(),'Please enter a different email address.');
 C.need(!c.winners.some(x=>x.claim_id!==w.claim_id&&(String(x.email||'').toLowerCase()===addr||x.email_correction?.email===addr)),'This email is already linked to another claim in this activity.');
 w.email_correction={email:addr,requested_at:Date.now(),state:'pending_verification'};w.updated_at=Date.now();M.event(c,'email_correction');
 return 'Your corrected email is saved for verification. No additional coupon has been sent.';
 });
}
const deleteTokens=new Map();
const privacy='MMOEXP Weekly giveaway ('+APP+') stores activity entry counts, Discord IDs, winner results and privately submitted reward emails. Chat text is not stored. Aggregate activity counts contain no user IDs or emails and may be kept for up to 52 weeks. Data is encrypted; activity records expire within 30 days after the claim deadline (up to 90 days from activity start). Email goes only to MMOEXP coupon delivery. /privacy-delete removes this bot’s local records and withdraws your entries; already-issued coupons and Discord messages remain. Contact a server administrator for MMOEXP account data.';
async function respond(i,content){const payload={...(typeof content==='string'?{content}:content),flags:privateFlags,allowedMentions:{parse:[]}};if(i.deferred||i.replied)return i.followUp(payload);return i.reply(payload);}
client.on('interactionCreate',async i=>{let feedbackCid;try{
 if(i.guildId!==C.GUILD)return;
 const command=i.isChatInputCommand()?i.commandName:null;
 if(command==='privacy'||i.customId?.startsWith('ll:privacy:'))return respond(i,privacy);
 if(command==='privacy-delete'){const k=crypto.randomBytes(18).toString('hex');deleteTokens.set(k,{uid:i.user.id,expires:Date.now()+600000});return i.reply({content:'Delete this bot’s records and withdraw your entries? Delivered coupons and Discord messages remain. Any in-progress delivery must finish first.',flags:privateFlags,components:[{type:1,components:[{type:2,style:4,label:'Delete my data',custom_id:'ll:delete:'+k}]}]});}
 const [prefix,action,cid]=String(i.customId||'').split(':');if(prefix!=='ll')return;
 if(action==='delete'){const d=deleteTokens.get(cid);C.need(d&&d.uid===i.user.id&&d.expires>Date.now(),'Confirmation expired; run /privacy-delete again.');deleteTokens.delete(cid);
  C.need(!Object.values(store.data.campaigns).some(c=>(c.winners||[]).some(w=>w.user_id===i.user.id&&(inFlightClaims.has(w.claim_id)||['dispatching','pending','unknown','pending_register'].includes(w.state)))),'A delivery needs reconciliation before all related records can be removed. Please contact a moderator.');
  store.update(s=>{for(const c of Object.values(s.campaigns)){delete c.entries[i.user.id];c.winners=(c.winners||[]).filter(w=>w.user_id!==i.user.id);}});
  const disk=store.read();C.need(!Object.values(disk.campaigns).some(c=>c.entries[i.user.id]||(c.winners||[]).some(w=>w.user_id===i.user.id)),'Deletion verification failed. Contact a moderator.');return respond(i,'Your local records for MMOEXP Weekly giveaway have been deleted. Discord posts and MMOEXP account/coupon records remain.');}
 if(action==='confirm_email'){const pending=emailConfirmations.get(cid);C.need(pending&&pending.uid===i.user.id&&pending.expires>Date.now(),'Email confirmation expired. Click Claim reward to start again.');emailConfirmations.delete(cid);feedbackCid=pending.cid;await i.deferReply({flags:privateFlags});return i.editReply({content:await claim(pending.cid,i.user.id,pending.address),allowedMentions:{parse:[]}});}
 if(action==='weekly_code'){
  await i.deferReply({flags:privateFlags});
  if(store.data.campaigns[cid])change(cid,x=>M.event(x,'weekly_code'));
  try{return i.editReply({...Cards.currentWeeklyDiscount(await currentWeeklyCode()),allowedMentions:{parse:[]}});}
  catch(_){return i.editReply({content:WeeklyCode.UNAVAILABLE,embeds:[],components:[],allowedMentions:{parse:[]}});}
 }
 const c=activity(cid);C.need(c.guild_id===i.guildId,'Wrong server');feedbackCid=cid;
 if(['join','progress','rules','claim','email'].includes(action))change(cid,x=>M.event(x,action));
 if(action==='rules')return i.reply({...Cards.details(c),flags:privateFlags});
 if(action==='join'){
  await i.deferReply({flags:privateFlags});
  const m=memberInfo(await i.guild.members.fetch({user:i.user.id,force:true}));
  const first=await joinCampaign(cid,m);
  const cooling=C.recentWeeklyWinners(c,store.data.campaigns).has(i.user.id);
  const message=cooling?'You won one of the last two weekly giveaways, so you’ll sit out this prize draw. You can still use the weekly discount.':
   !first?'✅ You’re already signed up!':c.mode==='button'?'✅ You’re in! Good luck! 🍀':`✅ Signed up!\n${Cards.entryHint(c)}`;
  return i.editReply({...Cards.privateDiscount(activity(cid),i.user.id,message),allowedMentions:{parse:[]}});
 }
 if(action==='progress'){if(c.weekly_discount?.enabled){await i.deferReply({flags:privateFlags});const m=await member(i.user.id);C.need(C.eligible(c,m),'You do not meet the eligibility requirements for this giveaway.');change(cid,x=>C.weeklyAssign(x,i.user.id));}const payload=Cards.privateDiscount(activity(cid),i.user.id);return i.deferred?i.editReply({...payload,allowedMentions:{parse:[]}}):respond(i,payload);}
 if(action==='claim'||action==='edit_email'){C.need(c.status==='drawn'&&c.winners.some(w=>w.user_id===i.user.id),'Only winners may claim.');const w=c.winners.find(w=>w.user_id===i.user.id);if(!['unclaimed','pending_register'].includes(w.state))return respond(i,Cards.claimStatus(w));
  const input=new TextInputBuilder().setCustomId('email').setLabel('MMOEXP email — please double-check').setPlaceholder('Issued coupons cannot be changed or reissued.').setStyle(TextInputStyle.Short).setRequired(true).setMaxLength(254);
  return i.showModal(new ModalBuilder().setCustomId('ll:'+(w.state==='pending_register'?'correct_email:':'email:')+cid).setTitle(w.state==='pending_register'?'Correct your email':'Check your email carefully').addComponents(new ActionRowBuilder().addComponents(input)));}
 if(action==='correct_email'&&i.isModalSubmit()){await i.deferReply({flags:privateFlags});const content=requestEmailCorrection(cid,i.user.id,i.fields.getTextInputValue('email'));return i.editReply({content,components:Cards.claimControls(activity(cid),i.user.id),allowedMentions:{parse:[]}});}
 if(action==='email'&&i.isModalSubmit()){await i.deferReply({flags:privateFlags});const result=await claim(cid,i.user.id,i.fields.getTextInputValue('email'));return i.editReply({content:result,components:Cards.claimControls(activity(cid),i.user.id),allowedMentions:{parse:[]}});}
 }catch(e){try{if(i.deferred)await i.editReply({content:Cards.memberError(e.message),components:feedbackCid&&store.data.campaigns[feedbackCid]?Cards.claimControls(activity(feedbackCid),i.user.id):[],allowedMentions:{parse:[]}});else await respond(i,Cards.memberError(e.message));}catch(_){lastError='Interaction response failed';}}});
client.on('messageCreate',m=>{if(m.guildId!==C.GUILD||m.author.bot||m.webhookId||![MessageType.Default,MessageType.Reply].includes(m.type)||!m.member)return;
 try{const info=memberInfo(m.member),event={id:m.id,at:m.createdTimestamp,channel_id:m.channelId,content:m.content,mentioned:m.mentions.users.has(APP)};
  const candidates=Object.values(store.data.campaigns).filter(c=>{
   const entry=c.entries[info.id];
   return c.status==='open'&&((c.chat_channel_id===m.channelId&&c.mode!=='button')||
    (c.weekly_discount?.enabled&&!entry?.weekly_discount&&C.qualified(c,entry)));
  });
  if(!candidates.length)return;
  store.recordProgress(()=>{
   let changed=false;
   const now=Date.now();
   for(const c of candidates){
    if(Object.keys(c.entries).length>=10000&&!c.entries[info.id])continue;
    if(C.message(c,info,event,now))changed=true;
    if(!c.entries[info.id]?.weekly_discount&&C.weeklyAssign(c,info.id,now))changed=true;
   }
   return changed;
  });
 }catch(e){lastError='Chat progress could not be saved';}});
client.on('error',()=>{lastError='Discord connection error';});
client.once('ready',async()=>{lastError='';try{await client.application.commands.set([{name:'privacy',description:'Data use and privacy for MMOEXP Weekly giveaway'},{name:'privacy-delete',description:'Privately delete your Weekly giveaway records'}],C.GUILD);}catch(e){lastError='Privacy command registration failed';}await tick();});
async function connect(value){C.need(!connecting,'正在连接');connecting=true;try{token=value.trim();C.need(/^[A-Za-z0-9_.-]{40,200}$/.test(token),'令牌格式不正确');const who=await dc('/users/@me');C.need(who.id===APP&&who.bot,'令牌不属于本次新机器人');fs.writeFileSync(TOKEN,token,{mode:0o600});await client.login(token);return {hasToken:true};}finally{connecting=false;}}
function nextEpisodeTitle(testOnly){const key=testOnly?'test':'formal';let n=Number(store.data.settings.episode_counters?.[key]||0);for(const c of Object.values(store.data.campaigns)){if(!!c.test_only!==testOnly)continue;const m=/^#(\d+)\s/.exec(c.title);if(m)n=Math.max(n,Number(m[1]));}return '#'+String(n+1).padStart(3,'0')+' Weekly giveaway';}
function rememberEpisode(s,c){const m=/^#(\d+)\s/.exec(c.title);if(!m)return;const n=Number(m[1]),key=c.test_only?'test':'formal';C.need(Number.isSafeInteger(n)&&n>0,'期数必须是正整数');C.need(!Object.values(s.campaigns).some(x=>x.id!==c.id&&!!x.test_only===!!c.test_only&&Number(/^#(\d+)\s/.exec(x.title)?.[1])===n),'本系列期数已使用，请使用下一期');s.settings.episode_counters??={};s.settings.episode_counters[key]=Math.max(s.settings.episode_counters[key]||0,n);}
function rotationStatus(){try{return {...JSON.parse(fs.readFileSync(path.join(DATA,'rotation-status.json'),'utf8')),scheduler_error:rotationError};}catch(e){return {ok:false,error:'轮替尚未配置或未执行'};}}
let cachedCampaigns={revision:-1};
function status(){
 if(cachedCampaigns.revision!==store.revision){
  cachedCampaigns={revision:store.revision,campaigns:Object.values(store.data.campaigns).map(C.publicCampaign).sort((a,b)=>b.created_at-a.created_at)};
 }
return {ok:true,application_id:APP,guild_id:C.GUILD,test_channel_id:TEST_CHANNEL,connected:client.isReady(),hasToken:fs.existsSync(TOKEN),message_content:MC,last_error:lastError,last_tick:lastTick,version:'1.1.0',pinned_schedule_error:store.data.settings.pinned_schedule_error||'',next_episode_titles:{test:nextEpisodeTitle(true),formal:nextEpisodeTitle(false)},policy:privacy,campaigns:cachedCampaigns.campaigns};}
async function api(method,url,b){const u=new URL(url,'http://local');const route=u.pathname;
 if(method==='GET'&&route==='/metrics')return {...M.board(store.data),rotation:rotationStatus()};
 if(method==='GET'&&route==='/status')return status();
 if(method==='GET'&&route==='/coupon'){const n=Number(u.searchParams.get('id'));C.need(Number.isInteger(n)&&n>0,'券编号无效');return {coupon:coupon.validate(await coupon.detail(n))};}
 if(method==='GET'&&route==='/meta'){C.need(client.isReady(),'机器人尚未连接');const g=await client.guilds.fetch(C.GUILD),channels=await g.channels.fetch(),me=await g.members.fetchMe();await g.roles.fetch();return {channels:[...channels.values()].filter(x=>x&&[0,5].includes(x.type)).map(x=>({id:x.id,name:x.name,can_mention_everyone:!!x.permissionsFor(me)?.has(PermissionFlagsBits.MentionEveryone)})),roles:[...g.roles.cache.values()].filter(r=>r.id!==C.GUILD&&!r.managed&&C.playerRole(r.name)).map(r=>({id:r.id,name:r.name})),guild:g.name};}
 if(method==='POST'&&route==='/connect')return connect(b.token);
 if(method==='POST'&&route==='/discount-check'){const id=Number(b.discount_id),percent=Number(b.percent),start=Number(b.start_at);C.need(Number.isSafeInteger(id)&&id>0&&[5,6,7,8].includes(percent)&&Number.isSafeInteger(start),'折扣码参数无效');return {discount:coupon.discountValidate(await coupon.discountDetail(id),percent,start,b.expires_at===undefined?start+7*86400000:Number(b.expires_at))};}
 if(method==='POST'&&route==='/rename'){
  C.need(typeof b.title==='string'&&b.title.trim().length>0&&b.title.trim().length<=100&&!/\p{Script=Han}/u.test(b.title),'活动名称请填写1至100字符英文');
  change(b.id,(c,s)=>{C.need(c,'找不到活动');const old=c.title;c.title=b.title.trim();rememberEpisode(s,c);c.title_changes=(c.title_changes||[]).slice(-19).concat({at:Date.now(),before:old,after:c.title});c.updated_at=Date.now();});
  const c=activity(b.id);if(c.start_message?.id)await refreshStart(c.id);if(c.result_message?.id&&c.result_message.id!==c.start_message?.id){const payload=card(c,true);payload.allowed_mentions={parse:[]};await dc('/channels/'+c.channel_id+'/messages/'+c.result_message.id,'PATCH',payload);}return {campaign:C.publicCampaign(activity(b.id))};
 }
 if(method==='POST'&&route==='/save'){const cfg=C.normalize(b);if(cfg.channel_id===M.CHANNEL){cfg.announce_join=false;cfg.pin_message=false;}const old=b.id?activity(b.id):null;C.need(!old||old.status==='draft','已发布活动规则不能修改，请复制新建');if(cfg.audience_mode==='roles'){C.need(client.isReady(),'机器人尚未连接，无法核对玩家身份组');await validateAudienceRoles(cfg,await client.guilds.fetch(C.GUILD));}const now=Date.now(),cid=old?.id||crypto.randomUUID();
  C.need(!cfg.test_only||(cfg.channel_id===TEST_CHANNEL&&cfg.chat_channel_id===TEST_CHANNEL&&(!cfg.announce_join||cfg.announcement_channel_id===TEST_CHANNEL)),'测试活动必须留在私密测试频道');
  const c={...cfg,id:cid,status:'draft',created_at:old?.created_at||now,updated_at:now,entries:{},winners:[]};store.update(s=>{rememberEpisode(s,c);s.campaigns[cid]=c;});return {campaign:C.publicCampaign(c)};}
 if(method==='POST'&&route==='/schedule'){const c=structuredClone(activity(b.id));C.need(c.status==='draft','活动已提交');C.need(c.draw_at>c.end_at,'奖励公布时间必须晚于报名截止，请编辑草稿');C.need(c.end_at>Date.now()+10000,'活动截止时间太近或已过期');C.publicEnglish({...c,join_template:c.join_template==='🎉 {user} 已加入活动：MMOEXP NIUBI！'?'🎉 {user} has joined {activity}! Good luck! 🍀':c.join_template});await preflight(c);c.seed=crypto.randomBytes(32).toString('hex');c.commitment=C.commitment(c.seed);c.status='scheduled';c.approved_at=Date.now();
  store.update(s=>{C.need(s.campaigns[c.id].status==='draft','活动状态已变化');s.campaigns[c.id]=c;});await tick();return {campaign:C.publicCampaign(activity(c.id))};}
 if(method==='POST'&&route==='/update-time'){
  C.need(!busy,'调度正在处理，请稍后重试');const now=Date.now();
  change(b.id,c=>{C.need(c&&['scheduled','open','closed'].includes(c.status),'仅未开奖且未取消的已提交活动可以调整时间');
   C.need(!c.winners?.length&&!c.result_message,'已有开奖结果，不能修改时间');
   const immediate=b.draw_now===true;C.need(!immediate||['open','closed'].includes(c.status),'活动尚未发布，不能立即开奖');
   const end=immediate?Math.min(c.end_at,now):Number(b.end_at),draw=immediate?now+1000:Number(b.draw_at);
   C.need([end,draw].every(Number.isSafeInteger)&&end>c.start_at&&draw>end,'报名截止必须晚于发布，开奖必须晚于报名截止');
   if(!immediate){C.need(draw%60000===0&&(c.status==='closed'||end%60000===0),'请选择精确到分钟的时间');C.need(draw>now,'开奖时间必须在将来');C.need(c.status!=='closed'?end>now:end===c.end_at,'报名已截止，不能重新开放或修改原截止时间');}
   C.need(draw-c.start_at<=30*86400000,'活动最长30天');C.need(!c.weekly_discount?.enabled||end<=C.weeklyExpiry(c),'报名不能超过该期折扣码的指定到期时间');
   const before={end_at:c.end_at,draw_at:c.draw_at};c.end_at=end;c.draw_at=draw;c.updated_at=now;
   if(c.status==='open'&&now>=end)c.status='closed';
   // Times change only; seed, entries, prizes and claims remain unchanged.
   c.time_changes=(c.time_changes||[]).slice(-19).concat({at:now,before,end_at:end,draw_at:draw,immediate});
  });
  await refreshStart(b.id);return {campaign:C.publicCampaign(activity(b.id)),card_warning:activity(b.id).card_error||null};
 }
 if(method==='POST'&&(route==='/history-delete'||route==='/history-restore')){
  change(b.id,c=>{C.need(c,'找不到活动');if(route==='/history-delete'){C.need(['draft','cancelled','drawn','expired'].includes(c.status),'请先结束或取消正在进行的活动');c.history_deleted_at=c.history_deleted_at||Date.now();}else{delete c.history_deleted_at;}});
  return {ok:true,campaign:C.publicCampaign(activity(b.id))};
 }
 if(method==='POST'&&route==='/cancel'){change(b.id,c=>{C.need(['draft','scheduled','open','closed','attention'].includes(c.status),'已经开奖，不能取消');c.status='cancelled';c.cancelled_at=Date.now();});const c=activity(b.id);if(c.start_message?.id)await dc('/channels/'+c.channel_id+'/messages/'+c.start_message.id,'PATCH',{content:'This giveaway has been cancelled by the organizer.',components:[],embeds:[],allowed_mentions:{parse:[]}});return {ok:true};}
 if(method==='POST'&&route==='/reconcile'){const c=activity(b.id);if(b.claim_id)await reconcileWinner(c.id,b.claim_id);else{await recoverMessage(c.id,'start_message');await recoverMessage(c.id,'result_message');}return {campaign:C.publicCampaign(activity(c.id))};}
 if(method==='POST'&&route==='/refresh-card'){const c=activity(b.id);C.need(c.start_message?.id,'活动尚未发布');await refreshStart(c.id);if(c.result_message?.id){const payload=card(c,true);payload.allowed_mentions={parse:[]};await dc('/channels/'+c.channel_id+'/messages/'+c.result_message.id,'PATCH',payload);}if(c.pin_message){const msg=await dc('/channels/'+c.channel_id+'/messages/'+c.start_message.id);change(c.id,x=>x.pin_state=msg.pinned?'pinned':null);await pinStart(c.id);}return {campaign:C.publicCampaign(activity(c.id))};}
 if(method==='POST'&&route==='/recipient'){const c=activity(b.id),w=c.winners.find(x=>x.claim_id===b.claim_id);if(w?.state==='pending_register'&&w.email_correction)return {kind:'email_correction',email:w.email_correction.email,original_email:w.email,requested_at:w.email_correction.requested_at};C.need(w&&c.prizes[w.prize_index].type==='manual'&&w.email&&['manual_pending','manual_delivered'].includes(w.state),'不是已登记的人工奖励');return {email:w.email};}
 if(method==='POST'&&route==='/manual'){change(b.id,c=>{const w=c.winners.find(w=>w.claim_id===b.claim_id);C.need(w&&c.prizes[w.prize_index].type==='manual'&&w.state==='manual_pending','不是待处理的人工奖励');w.state='manual_delivered';w.reason='管理员已确认发放';w.updated_at=Date.now();});return {ok:true};}
 if(method==='POST'&&route==='/preview'){const c=C.normalize(b);c.id='PREVIEW';c.commitment='preview';c.winners=[{user_id:'preview',prize_index:0}];c.claim_deadline=c.draw_at+c.claim_hours*3600000;return {preview:card(c),result_preview:card(c,true),announcement:c.announce_join?Cards.announcement(c,'preview').content:null};}
 throw Error('未知操作');}
const server=http.createServer(async(req,res)=>{let raw='',ownsMutation=false;try{for await(const part of req){raw+=part.toString('utf8');C.need(raw.length<=100000,'请求过大');}const b=raw?JSON.parse(raw):{};
  C.need(!mutating||req.method==='GET','已有操作处理中，请稍后');if(req.method==='POST'){mutating=true;ownsMutation=true;}
  const result=await api(req.method,req.url,b);
  const headers={'Content-Type':'application/json','Cache-Control':'no-store'};
  if(req.method==='GET'&&new URL(req.url,'http://local').pathname==='/status'){
   // The scheduler heartbeat is diagnostic and does not change the view.
   const {last_tick,...view}=result;
   const tag='"'+crypto.createHash('sha256').update(JSON.stringify(view)).digest('hex')+'"';
   headers.ETag='W/'+tag;
   headers['Cache-Control']='private, no-cache';
   const matches=req.headers['if-none-match']?.split(',').some(value=>{
    const etag=value.trim();
    return etag==='*'||etag.replace(/^W\//,'')===tag;
   });
   if(matches){res.writeHead(304,headers);res.end();return;}
  }
  res.writeHead(200,headers);res.end(JSON.stringify(result));
 }catch(e){res.writeHead(400,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify({ok:false,error:String(e.message).slice(0,500)}));}
 finally{if(ownsMutation)mutating=false;}});
function recoverState(){store.update(s=>{for(const c of Object.values(s.campaigns)){for(const e of Object.values(c.entries))if(e.announcement?.state==='sending')e.announcement.state='unknown';for(const w of c.winners||[])if(w.state==='dispatching'){w.state='unknown';w.reason='服务重启前发券结果未确认，请核对原批次';}}});
 pendingAnnouncements.clear();
 for(const c of Object.values(store.data.campaigns))for(const [uid,e] of Object.entries(c.entries))if(e.announcement?.state==='pending')enqueueAnnouncement(c.id,uid);
 scheduleAnnouncements();
}
if(require.main===module){
 const lock=path.join(DATA,'instance.lock');
 if(fs.existsSync(lock)){const pid=Number(fs.readFileSync(lock,'utf8'));let alive=true;try{process.kill(pid,0);}catch(e){if(e.code==='ESRCH')alive=false;}C.need(!alive,'Another instance is active');fs.unlinkSync(lock);}
 fs.writeFileSync(lock,String(process.pid),{flag:'wx',mode:0o600});
 fs.mkdirSync(path.dirname(SOCK),{recursive:true,mode:0o700});if(fs.existsSync(SOCK))fs.unlinkSync(SOCK);server.listen(SOCK,()=>fs.chmodSync(SOCK,0o600));
 recoverState();
 if(fs.existsSync(TOKEN))connect(fs.readFileSync(TOKEN,'utf8')).catch(()=>{lastError='Discord token could not connect; check installation and token';});
 setInterval(()=>tick().catch(()=>{lastError='Scheduler failed; check campaign status';}),10000).unref();
 setInterval(()=>{const now=Date.now();for(const [k,v] of deleteTokens)if(v.expires<now)deleteTokens.delete(k);for(const [k,v] of emailConfirmations)if(v.expires<now)emailConfirmations.delete(k);},60000).unref();
 const shutdown=()=>{
  if(shuttingDown)return;
  shuttingDown=true;
  clearTimeout(announceTimer);
  client.destroy();
  server.close(()=>{
   try{store.flushProgressSync();}
   catch(e){console.error('Chat progress shutdown flush failed',e);process.exitCode=1;}
   if(fs.existsSync(lock))fs.unlinkSync(lock);
   process.exit(process.exitCode||0);
  });
 };
 process.on('SIGINT',shutdown);
 process.on('SIGTERM',shutdown);
}
module.exports={currentWeeklyCode,requestEmailCorrection,api,tick,claim,store,client,card,recoverState,cleanup,joinCampaign,flushAnnouncements,server};
