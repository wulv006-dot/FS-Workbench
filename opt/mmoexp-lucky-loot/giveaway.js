'use strict';
const $=s=>document.querySelector(s),esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let historyPage=1,historyFilterKey="";
let state={},meta={},editing=null,titleSuggested=false;
function nextEpisodeTitle(testOnly=$('#test_only').checked){return state.next_episode_titles?.[testOnly?'test':'formal']||'#001 Weekly giveaway';}
const labels={draft:'草稿',scheduled:'待发布',open:'已发布 · 报名中',closed:'已发布 · 等待开奖',drawn:'已开奖',cancelled:'已取消',attention:'需要处理',expired:'已过期'};
const claimLabels={unclaimed:'待领奖',dispatching:'正在发券',pending:'后台处理中',confirmed:'已到账',pending_register:'待邮箱注册',unknown:'待核对，禁止重发',limit:'已达领券上限',rejected:'后台未发放',manual_pending:'待人工发放',manual_delivered:'已人工发放'};
function ask(message,confirmLabel='确认'){return new Promise(resolve=>{const d=document.createElement('dialog');d.className='loot-dialog';const text=document.createElement('p');text.textContent=message;const actions=document.createElement('div');const cancel=document.createElement('button'),ok=document.createElement('button');cancel.textContent='取消';ok.textContent=confirmLabel;actions.append(cancel,ok);d.append(text,actions);const done=value=>{d.close();d.remove();resolve(value);};cancel.onclick=()=>done(false);ok.onclick=()=>done(true);d.oncancel=e=>{e.preventDefault();done(false);};document.body.appendChild(d);d.showModal();});}
function notice(t,error=false){$('#notice').textContent=t;$('#notice').className=error?'error':'success';const feedback=$('#editorFeedback');if(feedback)feedback.textContent=error?t:'';}
let statusTag='',statusRequest=null,historyKey=null;
async function api(path,body){
 const headers=body?{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest'}:{};
 if(path==='status'&&statusTag)headers['If-None-Match']=statusTag;
 const controller=new AbortController();
 const timer=setTimeout(()=>controller.abort(),body?115000:15000);
 try{
  const r=await fetch('api/loot/'+path,{method:body?'POST':'GET',headers,body:body?JSON.stringify(body):undefined,
   credentials:'same-origin',cache:'no-store',signal:controller.signal});
  if(r.status===304&&path==='status')return null;
  const d=await r.json().catch(()=>null);
  if(controller.signal.aborted)throw Error('请求超时，请稍后重试');
  if(!r.ok||!d||d.ok===false)throw Error(d?.error||'请求失败（HTTP '+r.status+'）');
  if(path==='status')statusTag=r.headers.get('ETag')||'';
  return d;
 }catch(e){if(controller.signal.aborted)throw Error('请求超时，请稍后重试');throw e;}
 finally{clearTimeout(timer);}
}
const selected=id=>[...$(id).selectedOptions].map(x=>x.value);
const list=id=>$(id).value.split(/[\s,，]+/).filter(Boolean);
const localTime=ms=>new Date(ms+8*3600000).toISOString().slice(0,16);
const stamp=v=>Date.parse(v+':00+08:00');
function defaults(){const now=Date.now();$('#start_at').value=localTime(now+5*60000);$('#end_at').value=localTime(now+86400000);$('#draw_at').value=localTime(now+90000000);syncTimeValidity();}
function prizeSummary(){
 const rows=[...document.querySelectorAll('.loot-prize')],total=rows.reduce((n,d)=>n+Number(d.querySelector('.quantity').value||0),0);
 $('#prizeSummary').textContent=`${rows.length} / 10 项奖励 · 共 ${total} 份`+(total>100?'，总份数不能超过100':'');
 $('#prizeSummary').classList.toggle('prize-over-limit',total>100);
 $('#addPrize').disabled=rows.length>=10;
 $('#addPrize').textContent=rows.length>=10?'已达10项上限':'＋ 添加一项奖励';
 rows.forEach((d,i)=>{d.querySelector('.prize-number').textContent=`奖励 ${i+1}`;const remove=d.querySelector('.removePrize');remove.disabled=rows.length===1;remove.title=rows.length===1?'至少保留一项奖励':'';remove.setAttribute('aria-label',`移除奖励 ${i+1}`);});
}
function addPrize(p={type:'coupon',label:'$5 Weekly giveaway Coupon',quantity:1,coupon_id:1365}){
 if($('#prizes').children.length>=10)return;
 const d=document.createElement('div');d.className='loot-prize';
 d.innerHTML=`<div class="prize-heading"><strong class="prize-number"></strong><button type="button" class="removePrize">移除奖励</button></div><div class="loot-two"><label>奖励类型<select class="ptype"><option value="coupon">自动发优惠券</option><option value="manual">人工发放其他奖励</option></select></label><label>中奖人数 / 奖励份数<input class="quantity" required type="number" min="1" max="100" value="${esc(p.quantity)}"></label></div><label>奖励名称<input class="plabel" required maxlength="150" placeholder="例如 一等奖 · $10 优惠券" value="${esc(p.label)}"></label><div class="loot-row"><label>优惠券编号<input class="couponId" type="number" min="1" max="100000000" placeholder="填写后台定向优惠券编号" value="${esc(p.coupon_id??'')}"></label><button type="button" class="checkCoupon">读取券规则</button></div><div class="loot-coupon"></div>`;
 d.querySelector('.ptype').value=p.type;
 d.querySelector('.removePrize').onclick=()=>{if($('#prizes').children.length<=1)return;d.remove();prizeSummary();livePreview();};
 d.querySelector('.checkCoupon').onclick=()=>run(async()=>{const field=d.querySelector('.couponId');if(!field.reportValidity())return;const value=field.value;const {coupon:c}=await api('coupon?id='+Number(value));if(field.value!==value||!d.isConnected)return;d.querySelector('.loot-coupon').textContent=`${c.title}\n${Number(c.attain)===0?'无最低消费':'满 $'+c.attain}，${c.mode_type===1?'立减 $'+c.reduce:'折扣值 '+c.reduce}；每邮箱限领 ${c.repeat_qty||'不限'} 次；有效期 ${c.days||'固定日期'} 天\n适用游戏：${c.game_id||'全部'}；站点：${c.site_id||'全部（本活动发至 MMOEXP）'}`;});
 d.querySelector('.couponId').addEventListener('input',()=>d.querySelector('.loot-coupon').textContent='');
 $('#prizes').appendChild(d);d.addEventListener('change',()=>{prizeUI(d);livePreview();});prizeUI(d);prizeSummary();
}

const isPlayerRole=name=>/(?:players?|palyers?)$/i.test(String(name).trim());
const audienceMode=()=>document.querySelector('[name="audience_mode"]:checked')?.value;
const chosenPlayerRoles=()=>[...document.querySelectorAll('#playerRoles input:checked')].map(x=>x.value);
function renderPlayerRoles(chosen=chosenPlayerRoles()){
 const roles=(meta.roles||[]).filter(r=>isPlayerRole(r.name));
 $('#playerRoles').innerHTML=roles.length?roles.map(r=>`<label class="player-role"><input type="checkbox" value="${esc(r.id)}" ${chosen.includes(r.id)?'checked':''}><span>${esc(r.name)}</span></label>`).join(''):'<p class="hint">'+(state.connected?'未找到符合后缀的玩家身份组，请刷新状态后重试。':'机器人连接后会加载玩家身份组。')+'</p>';
 audienceUI();
}
function audienceUI(){
 const mode=audienceMode(),roles=chosenPlayerRoles();$('#playerRoleBox').hidden=mode!=='roles';$('#roleSelectionCount').textContent=`已选 ${roles.length} 个`;
 $('#clearPlayerRoles').disabled=!roles.length;
 $('#audienceHint').textContent=mode==='everyone'?'发布时 @everyone；所有可访问活动频道且符合条件的成员均可参加。':mode==='roles'?'仅持有所选身份组之一的成员可以参加；选中身份组也会收到发布提醒。':'请重新选择参与模式，旧草稿不会自动扩大参与范围。';
 const channel=meta.channels?.find(c=>c.id===$('#channel_id').value);
 $('#audienceWarning').textContent=mode==='everyone'&&channel?.can_mention_everyone===false?'当前频道机器人尚无 @everyone 提及权限，发布前需由管理员在 Discord 开启；不会自动修改频道权限。':'';
}
function loadAudience(c){
 const roleIds=c.eligible_roles||[],validIds=new Set((meta.roles||[]).filter(r=>isPlayerRole(r.name)).map(r=>r.id));
 const legacy=!(c.eligible_users||[]).length&&!(c.excluded_roles||[]).length&&!(c.mention_users||[]).length&&roleIds.every(id=>validIds.has(id))&&(c.mention_roles||[]).every(id=>roleIds.includes(id));
 const mode=c.audience_mode||(legacy?(roleIds.length?'roles':'everyone'):null);
 for(const radio of document.querySelectorAll('[name="audience_mode"]'))radio.checked=radio.value===mode;
 renderPlayerRoles(roleIds);if(mode===null)notice('旧草稿含自定义参与人群，请在“参与人群”中重新选择两种模式之一。',true);
}
function config(){return {weekly_discount:$('#weeklyEnabled').checked?{enabled:true,mode:$('#weeklyMode').value,expires_at:stamp($('#weeklyExpiry').value),discount_ids:($('#weeklyMode').value==='fixed8'?[8]:[5,6,7,8]).map(n=>Number($('#weeklyCode'+n).value))}:undefined,id:$('#id').value||undefined,title:$('#title').value,content:$('#content').value,channel_id:$('#channel_id').value,chat_channel_id:$('#chat_channel_id').value,test_only:$('#test_only').checked,announcement_channel_id:$('#announcement_channel_id').value,announce_join:$('#announce_join').checked,join_template:$('#join_template').value,pin_message:$('#pin_message').checked,mode:$('#mode').value,keyword:$('#keyword').value,keyword_requires_mention:$('#keyword_requires_mention').checked,audience_mode:audienceMode(),eligible_roles:audienceMode()==='roles'?chosenPlayerRoles():[],excluded_roles:[],mention_roles:audienceMode()==='roles'?chosenPlayerRoles():[],eligible_users:[],mention_users:[],min_account_days:Number($('#min_account_days').value),min_join_days:Number($('#min_join_days').value),messages_required:Number($('#messages_required').value),cooldown_seconds:Number($('#cooldown_seconds').value),start_at:stamp($('#start_at').value),end_at:stamp($('#end_at').value),draw_at:stamp($('#draw_at').value),claim_hours:Number($('#claim_hours').value),result_content:$('#result_content').value,prizes:[...document.querySelectorAll('.loot-prize')].map(d=>({type:d.querySelector('.ptype').value,label:d.querySelector('.plabel').value,quantity:Number(d.querySelector('.quantity').value),coupon_id:Number(d.querySelector('.couponId').value)}))};}
function load(c,copy=false){for(const n of [5,6,7,8])$('#weeklyCheck'+n).textContent='';$('#weeklyExpiry').value=copy?'':localTime(c.weekly_discount?.expires_at??c.start_at+7*86400000);$('#weeklyEnabled').checked=!!c.weekly_discount?.enabled;$('#weeklyMode').value=c.weekly_discount?.mode||'random';for(const [i,n] of [5,6,7,8].entries())$('#weeklyCode'+n).value=copy?'':c.weekly_discount?.discount_ids?.[c.weekly_discount.mode==='fixed8'?(n===8?0:99):i]||'';weeklyUI();editing=copy?null:c.id;for(const k of ['title','content','mode','keyword','min_account_days','min_join_days','messages_required','cooldown_seconds','claim_hours','result_content'])$('#'+k).value=c[k];for(const k of ['channel_id','chat_channel_id','announcement_channel_id'])$('#'+k).value=c[k]||c.channel_id;$('#announce_join').checked=!!c.announce_join;$('#pin_message').checked=!!c.pin_message;$('#join_template').value=copy&&/\p{Script=Han}/u.test(c.join_template||'')?'🎉 {user} has joined {activity}! Good luck! 🍀':c.join_template||'🎉 {user} has joined {activity}! Good luck! 🍀';modeUI();loadAudience(c);$('#test_only').checked=c.test_only;$('#keyword_requires_mention').checked=c.keyword_requires_mention;$('#id').value=copy?'':c.id;for(const k of ['start_at','end_at','draw_at'])$('#'+k).value=localTime(c[k]);if(copy){$('#title').value=nextEpisodeTitle(!!c.test_only);defaults();}else syncTimeValidity();notice(copy&&/\p{Script=Han}/u.test(c.join_template||'')?'已复制为新活动：旧版中文报名播报已换为英文，时间已重设，请检查后保存。':copy?'已复制为新活动，时间已重设，请检查后保存。':'已载入草稿。');$('#prizes').innerHTML='';c.prizes.forEach(addPrize);$('#editorTitle').textContent=copy?'复制为新活动':'编辑草稿';if(copy)$('#weeklyExpiry').value='';showWorkspace("compose");goStep(0);livePreview();}
function renderConnection(){const online=state.connected;$('#connection').textContent=online?'机器人在线':'待连接';$('#connection').className='badge '+(online?'st-run':'st-stop');$('#connectionDetail').textContent=`应用 ${state.application_id||''} · ${state.last_error||'数据独立加密保存，活动按北京时间执行'}`;}
function render(){
 if($('#historyView').hidden)return;
 const key=JSON.stringify([state.campaigns,historyPage,...['historySearch','historyFilter','historyFrom','historyTo','historyVisibility'].map(id=>$('#'+id).value)]);
 if(key===historyKey)return;
 $('#campaigns').innerHTML=state.campaigns?.length?'':'<p class="loot-muted">还没有活动。先保存一个测试草稿。</p>';
 renderHistoryStats();for(const c of pagedCampaigns()){const el=document.createElement('article');el.className='loot-campaign status-'+(['draft','scheduled','open','closed','drawn','cancelled','attention','expired'].includes(c.status)?c.status:'attention');el.innerHTML=`<strong>${esc(c.title)}</strong> <span class="badge">${labels[c.status]||esc(c.status)}</span><p>${c.test_only?'管理员测试 · ':''}合格 ${c.entry_count} / 参与 ${c.joined_count} · 奖励 ${c.prizes.reduce((s,p)=>s+p.quantity,0)} 份</p><p>发布 ${new Date(c.start_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})} · 报名截止 ${new Date(c.end_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})}</p><p>奖励公布 ${new Date(c.draw_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})}</p>${c.error?'<p class="loot-coupon">'+esc(c.error)+'</p>':''}<div class="loot-buttons"></div><div class="loot-winners"></div>`;const group=el.querySelector('.loot-buttons');const btn=(name,fn)=>{const b=document.createElement('button');b.textContent=name;b.onclick=()=>run(fn);group.appendChild(b);};if(c.history_deleted_at)btn('恢复到活动列表',async()=>{await api('history-restore',{id:c.id});notice('活动已恢复');await refresh();});else if(['draft','cancelled','drawn','expired'].includes(c.status))btn('删除历史活动',async()=>{if(await ask('从活动列表删除「'+c.title+'」？报名和发奖记录会保留，可在“已删除”中恢复。','删除')){await api('history-delete',{id:c.id});notice('已从列表删除，记录保留，可恢复');await refresh();}});if(c.status==='draft'&&!c.history_deleted_at){btn('编辑',async()=>load(c));btn('定时发布',async()=>{if(!await ask(`发布「${c.title}」？\n频道：${meta.channels?.find(x=>x.id===c.channel_id)?.name||c.channel_id}\n${c.prizes.map(p=>p.quantity+' × '+p.label).join('\n')}\n发布后规则锁定，按设定时间自动执行。`))return;await api('schedule',{id:c.id});notice('活动已安排，将按设定时间发布');await refresh();});}if(['scheduled','open','closed'].includes(c.status))btn('调整开奖时间',async()=>editDrawTime(c));if(c.start_message?.id)btn('刷新卡片样式',async()=>{await api('refresh-card',{id:c.id});notice('活动与中奖卡片已更新，开奖结果保持');await refresh();});btn('复制新建',async()=>load(c,true));if(['draft','scheduled','open','closed','attention'].includes(c.status))btn('取消活动',async()=>{if(await ask('取消后停止报名和开奖，保留已有记录。')){await api('cancel',{id:c.id});await refresh();}});if(c.start_message?.state==='unknown'||c.result_message?.state==='unknown')btn('核对消息',async()=>{await api('reconcile',{id:c.id});await refresh();});
  for(const w of c.winners||[]){const row=document.createElement('p');row.textContent=w.user_id+' · '+c.prizes[w.prize_index].label+' · '+(claimLabels[w.state]||w.state);if(w.state==='pending'||w.state==='unknown'){const b=document.createElement('button');b.textContent='核对原发券任务';b.onclick=()=>run(async()=>{await api('reconcile',{id:c.id,claim_id:w.claim_id});await refresh();});row.appendChild(b);}if(w.email_correction_pending){const view=document.createElement('button');view.textContent='查看邮箱更正（待核验）';view.onclick=()=>run(async()=>{const r=await api('recipient',{id:c.id,claim_id:w.claim_id});await ask('原待发邮箱：'+r.original_email+'\n更正邮箱：'+r.email+'\n尚未核验或补发，请先解决原后台待发记录。','关闭');});row.appendChild(view);}if(w.state==='manual_pending'){const view=document.createElement('button');view.textContent='查看发放邮箱';view.onclick=()=>run(async()=>{const r=await api('recipient',{id:c.id,claim_id:w.claim_id});await ask('人工发奖收件邮箱：'+r.email,'关闭');});row.appendChild(view);const b=document.createElement('button');b.textContent='标记已人工发放';b.onclick=()=>run(async()=>{if(await ask('确认已经实际交付此奖励？')){await api('manual',{id:c.id,claim_id:w.claim_id});await refresh();}});row.appendChild(b);}el.querySelector('.loot-winners').appendChild(row);}$('#campaigns').appendChild(el);}if(!$('#campaigns').children.length)$('#campaigns').innerHTML='<div class="history-empty">没有匹配的活动。试试其他名称、状态或发布时间。</div>';historyKey=key;}
async function loadStatus(){const next=await api('status');if(next){if(!state.application_id)$('#connectionBox').open=!next.hasToken;state=next;renderConnection();}if(!titleSuggested){if($('#title').value==='#001 Weekly giveaway')$('#title').value=nextEpisodeTitle();titleSuggested=true;}if(next)render();if(state.connected&&!meta.channels){meta=await api('meta');for(const k of ['channel_id','chat_channel_id','announcement_channel_id']){$('#'+k).innerHTML=meta.channels.map(c=>`<option value="${c.id}"># ${esc(c.name)}</option>`).join('');$('#'+k).value=state.test_channel_id;}renderPlayerRoles();livePreview();}if(!state.connected&&!$('#channel_id').options.length){for(const k of ['channel_id','chat_channel_id','announcement_channel_id'])$('#'+k).innerHTML=`<option value="${state.test_channel_id}">🧪・weekly-giveaway-test</option>`;}}
async function refresh(force=true){
 if(statusRequest){
  if(!force)return statusRequest;
  await statusRequest.catch(()=>{});
  return refresh();
 }
 statusRequest=loadStatus().finally(()=>{statusRequest=null;});
 return statusRequest;
}
let pollTimer;
async function poll(){
 clearTimeout(pollTimer);
 if(document.hidden)return;
 await run(()=>refresh(false));
 if(!document.hidden&&activeWorkspace==='metrics')await run(loadMetrics);
 if(!document.hidden){
  clearTimeout(pollTimer);
  pollTimer=setTimeout(poll,30000);
 }
}
document.addEventListener('visibilitychange',()=>{clearTimeout(pollTimer);if(!document.hidden)poll();});

async function run(fn){try{await fn();}catch(e){notice(e.message,true);}}
$('#connect').onclick=()=>run(async()=>{const value=$('#token').value;$('#token').value='';await api('connect',{token:value});notice('令牌已保存，正在连接 Discord');await refresh();});
$('#refresh').onclick=()=>run(async()=>{const chosen=chosenPlayerRoles(),channels=Object.fromEntries(['channel_id','chat_channel_id','announcement_channel_id'].map(k=>[k,$('#'+k).value]));meta={};await refresh();for(const [k,v] of Object.entries(channels))if([...$('#'+k).options].some(o=>o.value===v))$('#'+k).value=v;renderPlayerRoles(chosen);livePreview();});$('#addPrize').onclick=()=>{if($('#prizes').children.length>=10)return;addPrize({type:'coupon',label:'',quantity:1,coupon_id:''});livePreview();const row=$('#prizes').lastElementChild;row.scrollIntoView({block:'nearest',behavior:'smooth'});row.querySelector('.plabel').focus({preventScroll:true});};$('#new').onclick=()=>{document.querySelector('#editor').reset();for(const k of ['channel_id','chat_channel_id','announcement_channel_id'])if(state.test_channel_id)$('#'+k).value=state.test_channel_id;$('#id').value='';editing=null;$('#title').value=nextEpisodeTitle();$('#editorTitle').textContent='新建活动';$('#prizes').innerHTML='';addPrize();defaults();modeUI();renderPlayerRoles([]);showWorkspace('compose');goStep(0);livePreview();};
$('#test_only').onchange=()=>{if(!editing&&/^#\d+ Weekly giveaway$/.test($('#title').value))$('#title').value=nextEpisodeTitle();if($('#test_only').checked)for(const k of ['channel_id','chat_channel_id','announcement_channel_id'])$('#'+k).value=state.test_channel_id;};
$('#editor').onsubmit=e=>{e.preventDefault();if(!validateAll())return;run(async()=>{const save=$('#saveDraft');if(save.disabled)return;save.disabled=true;save.textContent='正在保存…';try{const {campaign}=await api('save',config());$('#id').value=campaign.id;editing=campaign.id;notice('草稿已保存。可在活动记录中定时发布。');await refresh();showWorkspace('history');}finally{save.disabled=false;save.textContent='保存草稿';}});};
function previewText(value){return esc(value).replace(/&lt;@preview&gt;/g,'@中奖成员').replace(/&lt;#(\d+)&gt;/g,(_,id)=>'#'+esc(meta.channels?.find(c=>c.id===id)?.name||'活动频道')).replace(/&lt;t:(\d+):[A-Za-z]&gt;/g,(_,sec)=>esc(new Date(Number(sec)*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}))).replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>');}
function previewCard(payload){const e=payload.embeds[0];return `<strong>${previewText(e.title)}</strong><p>${previewText(e.description)}</p>`+e.fields.map(f=>`<h3>${previewText(f.name)}</h3><p>${previewText(f.value)}</p>`).join('')+'<div class="loot-preview-buttons">'+payload.components[0].components.map(b=>`<span>${esc(b.label)}</span>`).join('')+'</div>';}
$('#previewBtn').onclick=()=>run(async()=>{const d=await api('preview',config());$('#preview').innerHTML=previewCard(d.preview);$('#resultPreview').innerHTML=previewCard(d.result_preview);$('#joinPreview').textContent=d.announcement?.replaceAll('<@preview>','@报名成员')||'本活动不公开播报报名消息';});
function modeUI(){const mode=$('#mode').value,chat=['chat','button_chat'].includes(mode);$('#chatSettings').hidden=!chat;$('#chatChannelLabel').hidden=mode==='button';$('#keywordLabel').hidden=mode!=='keyword';$('#keyword').required=mode==='keyword';$('#keyword').required=mode==='keyword';$('#keywordMentionLabel').hidden=mode!=='keyword';$('#announceSettings').hidden=!$('#announce_join').checked;$('#modeHelp').textContent=mode==='button'?'点击即获得一次抽奖资格，无需额外发言。':'达到条件后每人只有一次抽奖资格，额外消息不增加中奖率。';}
$('#mode').onchange=modeUI;$('#announce_join').onchange=modeUI;

let currentStep=0;
const panels=[...document.querySelectorAll('.wizard-panel')];
let activeWorkspace='compose',metricsData=null;
function showWorkspace(view){
 activeWorkspace=view;window.scrollTo({top:0,behavior:'instant'});
 for(const key of ['compose','history','metrics']){$('#'+key+'View').hidden=key!==view;$('#'+key+'Tab').setAttribute('aria-selected',String(key===view));}
 if(view==='metrics')run(loadMetrics);
 if(view==='history')render();
}
async function loadMetrics(){
 const d=await api('metrics');metricsData=d;
 $('#metricsUpdated').textContent='每30秒自动刷新 · '+new Date(d.generated_at).toLocaleString('zh-CN')+' · 仅每周活动频道';
 const t=d.totals,items=[['累计报名人次',t.joined],['合格报名人次',t.qualified],['参与奖分配',t.assigned],['中奖人数',t.winners],['奖券已到账',t.issued],['已发券面额','$'+(t.issued_face_value||0).toFixed(2)]];
 $('#metricTotals').innerHTML=items.map(([k,v])=>`<div><span>${esc(k)}</span><strong>${esc(v||0)}</strong></div>`).join('');
 $('#metricLimits').innerHTML=(d.rotation?'<p><strong>每周8%码轮替：'+(d.rotation.ok?'正常 · 当前/待启用 '+esc(d.rotation.active_code||''):'待处理 · '+esc(d.rotation.error||''))+'</strong></p>':'')+d.limits.map(x=>`<p>${esc(x)}</p>`).join('');
 $('#metricRows').innerHTML=d.rows.map(r=>`<tr><td><strong>${esc(r.title)}</strong><br>${esc(labels[r.status]||r.status)} · ${esc(new Date(r.start_at).toLocaleDateString('zh-CN'))}${r.archived?' · 聚合存档':''}</td><td>${r.joined} / ${r.qualified}</td><td>${r.discounts.map(x=>x.count).join(' / ')}</td><td>${r.winners} / ${r.claimed} / ${r.issued}</td><td>${r.winners?(r.issued/r.winners*100).toFixed(1)+'%':'—'}</td><td>$${r.issued_face_value.toFixed(2)} / $${r.face_value.toFixed(2)}<br>到账 / 计划</td><td>${r.telemetry?Object.entries(r.telemetry.counts).map(([k,v])=>esc(({join:'报名点击',progress:'查看本人',rules:'查看规则',claim:'打开领奖',email:'邮箱提交',claim_admitted:'申请受理',joined:'首次报名',repeat_join:'重复报名'})[k]||k)+': '+v).join('<br>'):'尚未采集'}</td><td>${r.alerts.length?r.alerts.map(esc).join('<br>'):'正常'}</td></tr>`).join('')||'<tr><td colspan="8">暂无周活动数据</td></tr>';
}
$('#metricsTab').onclick=()=>showWorkspace('metrics');$('#metricsRefresh').onclick=()=>run(loadMetrics);
$('#metricsExport').onclick=()=>{if(!metricsData)return;const b=new Blob([JSON.stringify(metricsData,null,2)],{type:'application/json'}),u=URL.createObjectURL(b),a=document.createElement('a');a.href=u;a.download='weekly-giveaway-metrics.json';a.click();URL.revokeObjectURL(u);};


function goStep(index){
 currentStep=Math.max(0,Math.min(panels.length-1,index));panels[currentStep].scrollTop=0;
 panels.forEach((p,i)=>p.hidden=i!==currentStep);
 document.querySelectorAll('[data-go-step]').forEach((b,i)=>{b.setAttribute('aria-current',i===currentStep?'step':'false');b.classList.toggle('visited',i<currentStep);});
 $('#prevStep').hidden=currentStep===0;$('#nextStep').hidden=currentStep===panels.length-1;$('#saveDraft').hidden=currentStep!==panels.length-1;
 $('#stepProgress').textContent=`步骤 ${currentStep+1} / ${panels.length}`;
}
function invalidField(panel){return [...panel.querySelectorAll('input,select,textarea')].find(el=>!el.disabled&&el.willValidate&&!el.checkValidity());}
function validateStep(index){if(index===3){syncTimeValidity();}if(index===2&&(!audienceMode()||(audienceMode()==='roles'&&(!chosenPlayerRoles().length||chosenPlayerRoles().length>20)))){goStep(2);notice('请选择参与模式；身份组模式需勾选1至20个玩家身份组。',true);return false;}const field=invalidField(panels[index]);if(!field)return true;goStep(index);notice('请检查“'+(field.closest('label')?.childNodes[0]?.textContent.trim()||'当前字段')+'”：'+field.validationMessage,true);const visible=field._picker?.querySelector('input')||field;visible.focus();if(!field._picker)field.reportValidity();return false;}
function validateAll(){if($('#weeklyEnabled').checked&&($('#weeklyMode').value==='fixed8'?[8]:[5,6,7,8]).some(n=>!Number.isSafeInteger(Number($('#weeklyCode'+n).value))||Number($('#weeklyCode'+n).value)<=0)){goStep(4);notice('请填写四档后台折扣码编号，并核对该期指定到期时间。',true);return false;}const fields=[['#title',0],['#content',0],['#join_template',1],['#result_content',4],...[...document.querySelectorAll('.plabel')].map(el=>[el,4])];for(const [selector,step] of fields){const field=typeof selector==='string'?$(selector):selector;if(/\p{Script=Han}/u.test(field.value)){goStep(step);notice('成员可见的活动标题、内容、奖励名称和播报文案请填写英文。',true);field.focus();return false;}}for(let i=0;i<panels.length;i++)if(!validateStep(i))return false;const prizes=config().prizes;if(!prizes.length||prizes.length>10){goStep(4);notice('请配置1至10项奖励。',true);return false;}if(prizes.reduce((n,p)=>n+p.quantity,0)>100){goStep(4);notice('奖励总份数不能超过100，请调整中奖人数。',true);return false;}return true;}
function prizeUI(d){const coupon=d.querySelector('.ptype').value==='coupon';const field=d.querySelector('.couponId');field.required=coupon;field.disabled=!coupon;field.closest('label').hidden=!coupon;d.querySelector('.checkCoupon').hidden=!coupon;d.querySelector('.loot-coupon').hidden=!coupon;}
function syncTimeValidity(){
 const start=$('#start_at'),end=$('#end_at'),draw=$('#draw_at');
 end.min=start.value?localTime(stamp(start.value)+60000):'';
 draw.min=end.value?localTime(stamp(end.value)+60000):'';
 end.setCustomValidity(end.value&&start.value&&stamp(end.value)<=stamp(start.value)?'报名截止必须晚于发布时间':'');
 draw.setCustomValidity(draw.value&&end.value&&stamp(draw.value)<=stamp(end.value)?'奖励公布必须晚于报名截止时间':'');syncPickerViews();
}
function filteredCampaigns(){const q=$('#historySearch').value.trim().toLowerCase(),f=$('#historyFilter').value,from=$('#historyFrom').value,to=$('#historyTo').value;$('#historyTo').min=from;$('#historyTo').setCustomValidity(from&&to&&from>to?'结束日期不能早于开始日期':'');return (state.campaigns||[]).filter(c=>(Boolean(c.history_deleted_at)===($('#historyVisibility').value==='deleted'))&&(!from||c.start_at>=Date.parse(from+'T00:00:00+08:00'))&&(!to||c.start_at<Date.parse(to+'T00:00:00+08:00')+86400000)&&c.title.toLowerCase().includes(q)&&(f==='all'||c.status===f||(f==='active'&&['scheduled','open','closed'].includes(c.status))||(f==='ended'&&['cancelled','expired'].includes(c.status))));}
function renderHistoryStats(){
 const all=(state.campaigns||[]).filter(c=>!c.history_deleted_at);$('#historyCount').textContent=all.length;
 const values=[['全部活动',all.length],['进行中',all.filter(c=>['scheduled','open','closed'].includes(c.status)).length],['已开奖',all.filter(c=>c.status==='drawn').length],['奖励已发放',all.reduce((n,c)=>n+(c.winners||[]).filter(w=>['confirmed','manual_delivered'].includes(w.state)).length,0)]];
 $('#historyStats').innerHTML=values.map(([label,n])=>`<div><span>${label}</span><strong>${n}</strong></div>`).join('');
}
let previewTimer;
function livePreview(){clearTimeout(previewTimer);previewTimer=setTimeout(renderPreview,100);}
function renderPreview(){
 weeklyUI();prizeSummary();audienceUI();const c=config(),prizes=c.prizes.filter(p=>p.label.trim()),total=c.prizes.reduce((n,p)=>n+(p.quantity||0),0);
 const safeText=value=>esc(value).replace(/\n/g,'<br>');
 const prizeLines=prizes.length?prizes.map(p=>`<p>🎁 ${safeText(p.label)} <b>× ${p.quantity||0}</b></p>`).join(''):'<p class="loot-muted">添加奖品后将在这里展示</p>';
 const draw=Number.isFinite(c.draw_at)?new Date(c.draw_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'等待设置';
 const buttons=names=>'<div class="loot-preview-buttons">'+names.map(n=>`<span>${n}</span>`).join('')+'</div>';
 $('#preview').innerHTML=`<strong>🎉 ${safeText(c.title||'你的下一场 Weekly giveaway')}</strong><p>${safeText(c.content||'用一句话邀请大家参与这次活动。')}</p><h3>🎁 PRIZES</h3>${prizeLines}<h3>⏰ DRAW</h3><p>${esc(draw)}</p><p>${c.mode==='button'?'👇 Click Join giveaway. You’re in! 🍀':'🍀 满足活动条件，即可获得抽奖资格。'}</p>`+buttons(['🎉 Join giveaway','🎟️ Weekly code','📜 Rules','Privacy ↗']);
 $('#resultPreview').innerHTML=`<strong>🏆 ${safeText(c.title||'Weekly giveaway')} · Winners</strong><p>${safeText(c.result_content||'GG, winners! Your reward is ready. 🍀')}</p>${prizeLines}<p>🎊 @中奖成员</p>`+buttons(['🎁 Claim reward','🎟️ Weekly code','📜 Rules','Privacy ↗']);
 $('#joinPreview').textContent=c.announce_join?(c.join_template||'🎉 {user} 已加入活动！').replaceAll('{user}','@报名成员').replaceAll('{activity}',c.title||'Weekly giveaway'):'本活动未开启公开报名播报';
 const channel=meta.channels?.find(x=>x.id===c.channel_id)?.name||'活动频道';
 $('#previewContext').textContent=`# ${channel} · ${c.test_only?'管理员测试':'正式活动'}`;
 $('#previewSummary').innerHTML=`<div><span>参与方式</span><b>${esc($('#mode').selectedOptions[0]?.textContent.split('（')[0]||'一键报名')}</b></div><div><span>奖励配置</span><b>${c.prizes.length} 项 · ${total} 份</b></div><div><span>参与人群</span><b>${c.test_only?'管理员测试 · ':''}${c.audience_mode==='everyone'?'所有成员 · @everyone':c.audience_mode==='roles'?'玩家身份组 '+c.eligible_roles.length+' 个':'待选择'}</b></div>`;
}
$('#clearPlayerRoles').onclick=()=>{for(const input of document.querySelectorAll('#playerRoles input'))input.checked=false;livePreview();};
$('#composeTab').onclick=()=>showWorkspace('compose');$('#historyTab').onclick=()=>showWorkspace('history');
$('#historyNew').onclick=()=>$('#new').click();
$('#prevStep').onclick=()=>goStep(currentStep-1);$('#nextStep').onclick=()=>{if(validateStep(currentStep)){goStep(currentStep+1);panels[currentStep].querySelector('h2').scrollIntoView({block:'nearest',behavior:'smooth'});}};
document.querySelectorAll('[data-go-step]').forEach(b=>b.onclick=()=>goStep(Number(b.dataset.goStep)));
document.querySelectorAll('[data-preview]').forEach(b=>b.onclick=()=>{document.querySelectorAll('[data-preview]').forEach(t=>t.setAttribute('aria-selected',String(t===b)));for(const id of ['preview','resultPreview','joinPreview'])$('#'+id).hidden=id!==b.dataset.preview;});
$('#historyFrom').onchange=()=>{render();$('#historyTo').reportValidity();};$('#historyTo').onchange=()=>{render();$('#historyTo').reportValidity();};$('#historyReset').onclick=()=>{for(const id of ['historySearch','historyFrom','historyTo'])$('#'+id).value='';$('#historyFilter').value='all';render();};$('#historyVisibility').onchange=render;$('#historyPrev').onclick=()=>{historyPage--;render();};$('#historyNext').onclick=()=>{historyPage++;render();};$('#historySearch').oninput=render;$('#historyFilter').onchange=render;
$('#editor').addEventListener('input',()=>{modeUI();syncTimeValidity();livePreview();});$('#editor').addEventListener('change',()=>{modeUI();syncTimeValidity();livePreview();});
$('#editor').addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.tagName==='INPUT'&&currentStep<4){e.preventDefault();$('#nextStep').click();}});
setupTimePickers();defaults();addPrize();modeUI();goStep(0);livePreview();poll();

function syncPickerViews(){for(const field of document.querySelectorAll('[data-minute-picker]')){const box=field._picker;if(!box)continue;const [date,time='00:00']=field.value.split('T');const [hour,minute]=time.split(':');box.querySelector('.picker-date').value=date||'';box.querySelector('.picker-hour').value=hour;box.querySelector('.picker-minute').value=minute;box.querySelector('.picker-date').min=field.min?.slice(0,10)||'';}}
function minutePicker(field){
 field.dataset.minutePicker='true';field.hidden=true;field.step='60';
 const box=document.createElement('div');box.className='minute-picker';field.after(box);field._picker=box;box.addEventListener('input',e=>e.stopPropagation());
 const name=field.getAttribute('aria-label')||field.parentElement.firstChild.textContent.trim();
 box.innerHTML=`<div class="minute-controls"><input type="date" class="picker-date" aria-label="${esc(name)}日期"><select class="picker-hour" aria-label="${esc(name)}小时">${Array.from({length:24},(_,h)=>`<option value="${String(h).padStart(2,'0')}">${String(h).padStart(2,'0')}</option>`).join('')}</select><span>:</span><input class="picker-minute" aria-label="${esc(name)}分钟" type="number" min="0" max="59" step="1" placeholder="00"></div><div class="time-shortcuts"></div>`;
 const apply=()=>{const date=box.querySelector('.picker-date').value,hour=box.querySelector('.picker-hour').value,minute=box.querySelector('.picker-minute');minute.setCustomValidity(minute.value!==''&&Number.isInteger(Number(minute.value))&&Number(minute.value)>=0&&Number(minute.value)<=59?'':'请输入0至59分钟');field.value=date&&minute.checkValidity()?date+'T'+hour+':'+String(Number(minute.value)).padStart(2,'0'):'';field.dispatchEvent(new Event('input',{bubbles:true}));};
 box.querySelectorAll('input,select').forEach(el=>el.addEventListener('change',apply));
 const quick=(label,fn)=>{const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=()=>{field.value=localTime(fn());field.dispatchEvent(new Event('input',{bubbles:true}));syncPickerViews();};box.querySelector('.time-shortcuts').append(b);};
 quick('今天',()=>stamp(localTime(Date.now()).slice(0,10)+'T'+(field.value.split('T')[1]||'20:00')));quick('明天',()=>stamp(localTime(Date.now()+86400000).slice(0,10)+'T'+(field.value.split('T')[1]||'20:00')));
 quick('+15分钟',()=>stamp(field.value||localTime(Date.now()))+900000);quick('+1小时',()=>stamp(field.value||localTime(Date.now()))+3600000);
}
function setupTimePickers(){for(const id of ['start_at','end_at','draw_at','weeklyExpiry'])minutePicker($('#'+id));}
async function editDrawTime(c){
 const d=document.createElement('dialog');d.className='loot-dialog time-dialog';
 d.innerHTML=`<h2>调整开奖时间</h2><p>${esc(c.title)}</p><p class="hint">北京时间，精确到分钟。开奖必须晚于报名截止；已截止的报名不会重新开放。</p><label>报名截止<input id="adjustEnd" type="datetime-local" aria-label="报名截止"></label><label>开奖时间<input id="adjustDraw" type="datetime-local" aria-label="开奖时间"></label><p class="time-error" role="alert"></p><div class="time-dialog-actions"><button type="button" class="close-time">取消</button>${['open','closed'].includes(c.status)?'<button type="button" class="draw-now">结束报名并立即开奖</button>':''}<button type="button" class="save-time">保存时间</button></div>`;
 document.body.append(d);const end=d.querySelector('#adjustEnd'),draw=d.querySelector('#adjustDraw');end.value=localTime(c.end_at);draw.value=localTime(c.draw_at);minutePicker(end);minutePicker(draw);syncPickerViews();
 if(c.status==='closed'){end.disabled=true;end._picker.querySelectorAll('input,select,button').forEach(x=>x.disabled=true);}
 const close=()=>{d.close();d.remove();};d.querySelector('.close-time').onclick=close;d.addEventListener('cancel',e=>{e.preventDefault();close();});
 const save=async immediate=>{const error=d.querySelector('.time-error');error.textContent='';let endAt=c.status==='closed'?c.end_at:stamp(end.value),drawAt=stamp(draw.value);
  if(!immediate&&(!Number.isFinite(endAt)||!Number.isFinite(drawAt)||drawAt<=endAt||drawAt<=Date.now()||c.status!=='closed'&&endAt<=Date.now())){error.textContent='请选择将来的开奖时间，且必须晚于报名截止；报名中的截止时间也必须在将来。';return;}
  if(!await ask(immediate?'确认结束报名并立即开奖？将按现有规则抽取，结果产生后不能重抽。':`确认修改时间？\n报名截止：${localTime(endAt).replace('T',' ')}\n开奖时间：${localTime(drawAt).replace('T',' ')}\n现有报名、奖励及抽奖规则保持。`,immediate?'确认立即开奖':'确认修改'))return;
  const buttons=[...d.querySelectorAll('button')];buttons.forEach(b=>b.disabled=true);
  try{const result=await api('update-time',{id:c.id,end_at:endAt,draw_at:drawAt,draw_now:immediate});close();notice(result.card_warning?'时间已保存，但Discord卡片更新失败，请稍后刷新卡片。':immediate?'已结束报名，机器人将在下一次检查时开奖。':'开奖时间已更新。');await refresh();}catch(e){error.textContent=e.message;buttons.forEach(b=>b.disabled=false);if(c.status==='closed')end._picker.querySelectorAll('button').forEach(b=>b.disabled=true);}
 };
 d.querySelector('.save-time').onclick=()=>save(false);if(d.querySelector('.draw-now'))d.querySelector('.draw-now').onclick=()=>save(true);d.showModal();
}

function weeklyUI(){const enabled=$('#weeklyEnabled').checked;$('#weeklySettings').hidden=!enabled;for(const n of [5,6,7,8]){const use=enabled&&($('#weeklyMode').value!=='fixed8'||n===8);$('#weeklyCode'+n).disabled=!use;$('#weeklyCode'+n).required=use;$('#weeklyCode'+n).closest('.weekly-code-row').hidden=enabled&&!use;if(n===8)$('#weeklyCode'+n).closest('.weekly-code-row').querySelector('strong').innerHTML=$('#weeklyMode').value==='fixed8'?'8% OFF <small>本周统一</small>':'8% OFF <small>概率 10%</small>';}const field=$('#weeklyExpiry'),start=stamp($('#start_at').value);if(!field.value&&Number.isFinite(start))field.value=localTime(start+7*86400000);field.disabled=!enabled;field.required=enabled;field._picker?.querySelectorAll('input,select,button').forEach(x=>x.disabled=!enabled);const expires=stamp(field.value);$('#weeklyWindow').textContent=Number.isFinite(expires)?'本期折扣码统一到期（北京时间）：'+localTime(expires).replace('T',' ')+'。晚参加不会延长；测试与正式活动共用时，使用相同到期时间。':'';syncPickerViews();}
document.querySelectorAll('[data-check-weekly]').forEach(button=>button.onclick=()=>run(async()=>{const percent=Number(button.dataset.checkWeekly),id=Number($('#weeklyCode'+percent).value),start=stamp($('#start_at').value);if(!id){notice('请先填写后台折扣码编号。',true);return;}const result=await api('discount-check',{discount_id:id,percent,start_at:start,expires_at:stamp($('#weeklyExpiry').value)});$('#weeklyCheck'+percent).textContent=result.discount.code+' · '+percent+'% OFF · 指定到期时间匹配';}));

for(const n of [5,6,7,8])$('#weeklyCode'+n).addEventListener('input',()=>$('#weeklyCheck'+n).textContent='');
$('#start_at').addEventListener('input',()=>{for(const n of [5,6,7,8])$('#weeklyCheck'+n).textContent='';});
$('#weeklyEnabled').addEventListener('change',()=>{for(const n of [5,6,7,8])$('#weeklyCheck'+n).textContent='';});

$('#weeklyExpiry').addEventListener('input',()=>{for(const n of [5,6,7,8])$('#weeklyCheck'+n).textContent='';});

$('#weeklyMode').onchange=weeklyUI;


function pagedCampaigns(){
 const key=['historySearch','historyFilter','historyFrom','historyTo','historyVisibility'].map(id=>$('#'+id).value).join('|');
 if(key!==historyFilterKey){historyPage=1;historyFilterKey=key;}
 const all=filteredCampaigns(),pages=Math.max(1,Math.ceil(all.length/5));historyPage=Math.max(1,Math.min(historyPage,pages));
 $('#historyPageInfo').textContent='第 '+historyPage+' / '+pages+' 页 · 共 '+all.length+' 个活动 · 每页最多 5 个';
 $('#historyPrev').disabled=historyPage===1;$('#historyNext').disabled=historyPage===pages;
 return all.slice((historyPage-1)*5,historyPage*5);
}
