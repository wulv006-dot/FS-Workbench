'use strict';
const $=s=>document.querySelector(s),esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let state={},meta={},editing=null;
const labels={draft:'草稿',scheduled:'等待发布',open:'报名中',closed:'等待开奖',drawn:'已开奖',cancelled:'已取消',attention:'需要处理',expired:'已过期'};
const claimLabels={unclaimed:'待领奖',dispatching:'正在发券',pending:'后台处理中',confirmed:'已到账',pending_register:'待邮箱注册',unknown:'待核对，禁止重发',limit:'已达领券上限',rejected:'后台未发放',manual_pending:'待人工发放',manual_delivered:'已人工发放'};
function ask(message,confirmLabel='确认'){return new Promise(resolve=>{const d=document.createElement('dialog');d.className='loot-dialog';const text=document.createElement('p');text.textContent=message;const actions=document.createElement('div');const cancel=document.createElement('button'),ok=document.createElement('button');cancel.textContent='取消';ok.textContent=confirmLabel;actions.append(cancel,ok);d.append(text,actions);const done=value=>{d.close();d.remove();resolve(value);};cancel.onclick=()=>done(false);ok.onclick=()=>done(true);d.oncancel=e=>{e.preventDefault();done(false);};document.body.appendChild(d);d.showModal();});}
function notice(t,error=false){$('#notice').textContent=t;$('#notice').className=error?'error':'success';}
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
function defaults(){const now=Date.now();$('#start_at').value=localTime(now+5*60000);$('#end_at').value=localTime(now+86400000);$('#draw_at').value=localTime(now+86400000);}
function addPrize(p={type:'coupon',label:'$5 Lucky Loot Coupon',quantity:1,coupon_id:1365}){const d=document.createElement('div');d.className='loot-prize';d.innerHTML=`<div class="loot-two"><label>奖励类型<select class="ptype"><option value="coupon">自动发优惠券</option><option value="manual">人工发放其他奖励</option></select></label><label>中奖人数<input class="quantity" required type="number" min="1" max="100" value="${esc(p.quantity)}"></label></div><label>奖励名称<input class="plabel" required maxlength="150" value="${esc(p.label)}"></label><div class="loot-row"><label>优惠券编号<input class="couponId" type="number" min="1" value="${esc(p.coupon_id||1365)}"></label><button type="button" class="checkCoupon">读取券规则</button><button type="button" class="removePrize">移除</button></div><div class="loot-coupon"></div>`;d.querySelector('.ptype').value=p.type;d.querySelector('.removePrize').onclick=()=>{d.remove();livePreview();};d.querySelector('.checkCoupon').onclick=()=>run(async()=>{const {coupon:c}=await api('coupon?id='+Number(d.querySelector('.couponId').value));d.querySelector('.loot-coupon').textContent=`${c.title}\n${Number(c.attain)===0?'无最低消费':'满 $'+c.attain}，${c.mode_type===1?'立减 $'+c.reduce:'折扣值 '+c.reduce}；每邮箱限领 ${c.repeat_qty||'不限'} 次；有效期 ${c.days||'固定日期'} 天\n适用游戏：${c.game_id||'全部'}；站点：${c.site_id||'全部（本活动发至 MMOEXP）'}`;});$('#prizes').appendChild(d);d.addEventListener('change',()=>{prizeUI(d);livePreview();});prizeUI(d);}
function config(){return {id:$('#id').value||undefined,title:$('#title').value,content:$('#content').value,channel_id:$('#channel_id').value,chat_channel_id:$('#chat_channel_id').value,test_only:$('#test_only').checked,announcement_channel_id:$('#announcement_channel_id').value,announce_join:$('#announce_join').checked,join_template:$('#join_template').value,pin_message:$('#pin_message').checked,mode:$('#mode').value,keyword:$('#keyword').value,keyword_requires_mention:$('#keyword_requires_mention').checked,eligible_roles:selected('#eligible_roles'),excluded_roles:selected('#excluded_roles'),mention_roles:selected('#mention_roles'),eligible_users:list('#eligible_users'),mention_users:list('#mention_users'),min_account_days:Number($('#min_account_days').value),min_join_days:Number($('#min_join_days').value),messages_required:Number($('#messages_required').value),cooldown_seconds:Number($('#cooldown_seconds').value),start_at:stamp($('#start_at').value),end_at:stamp($('#end_at').value),draw_at:stamp($('#draw_at').value),claim_hours:Number($('#claim_hours').value),result_content:$('#result_content').value,prizes:[...document.querySelectorAll('.loot-prize')].map(d=>({type:d.querySelector('.ptype').value,label:d.querySelector('.plabel').value,quantity:Number(d.querySelector('.quantity').value),coupon_id:Number(d.querySelector('.couponId').value)}))};}
function load(c,copy=false){editing=copy?null:c.id;for(const k of ['title','content','mode','keyword','min_account_days','min_join_days','messages_required','cooldown_seconds','claim_hours','result_content'])$('#'+k).value=c[k];for(const k of ['channel_id','chat_channel_id','announcement_channel_id'])$('#'+k).value=c[k]||c.channel_id;$('#announce_join').checked=!!c.announce_join;$('#pin_message').checked=!!c.pin_message;$('#join_template').value=c.join_template||'🎉 {user} 已加入活动：MMOEXP NIUBI！';modeUI();for(const k of ['eligible_roles','excluded_roles','mention_roles'])for(const o of $('#'+k).options)o.selected=c[k].includes(o.value);for(const k of ['eligible_users','mention_users'])$('#'+k).value=c[k].join('\n');$('#test_only').checked=c.test_only;$('#keyword_requires_mention').checked=c.keyword_requires_mention;$('#id').value=copy?'':c.id;for(const k of ['start_at','end_at','draw_at'])$('#'+k).value=localTime(c[k]);if(copy)defaults();$('#prizes').innerHTML='';c.prizes.forEach(addPrize);$('#editorTitle').textContent=copy?'复制为新活动':'编辑草稿';showWorkspace("compose");goStep(0);livePreview();}
function renderConnection(){
 const online=state.connected;
 $('#connection').textContent=online?'机器人在线':'待连接';
 $('#connection').className='badge '+(online?'st-run':'st-stop');
 $('#connectionDetail').textContent=`应用 ${state.application_id||''} · ${state.last_error||'数据独立加密保存，活动按北京时间执行'}`;
}
function render(){
 if($('#historyView').hidden)return;
 const key=JSON.stringify([state.campaigns,$('#historySearch').value,$('#historyFilter').value]);
 if(key===historyKey)return;
 $('#campaigns').innerHTML=state.campaigns?.length?'':'<p class="loot-muted">还没有活动。先保存一个测试草稿。</p>';
 renderHistoryStats();for(const c of filteredCampaigns()){const el=document.createElement('article');el.className='loot-campaign';el.innerHTML=`<strong>${esc(c.title)}</strong> <span class="badge">${labels[c.status]||esc(c.status)}</span><p>${c.test_only?'管理员测试 · ':''}合格 ${c.entry_count} / 参与 ${c.joined_count} · 奖励 ${c.prizes.reduce((s,p)=>s+p.quantity,0)} 份</p><p>开奖 ${new Date(c.draw_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})}</p>${c.error?'<p class="loot-coupon">'+esc(c.error)+'</p>':''}<div class="loot-buttons"></div><div class="loot-winners"></div>`;const group=el.querySelector('.loot-buttons');const btn=(name,fn)=>{const b=document.createElement('button');b.textContent=name;b.onclick=()=>run(fn);group.appendChild(b);};if(c.status==='draft'){btn('编辑',async()=>load(c));btn('定时发布',async()=>{if(!await ask(`发布「${c.title}」？\n频道：${meta.channels?.find(x=>x.id===c.channel_id)?.name||c.channel_id}\n${c.prizes.map(p=>p.quantity+' × '+p.label).join('\n')}\n发布后规则锁定，按设定时间自动执行。`))return;await api('schedule',{id:c.id});notice('活动已安排，将按设定时间发布');await refresh();});}if(c.start_message?.id)btn('刷新卡片样式',async()=>{await api('refresh-card',{id:c.id});notice('活动与中奖卡片已更新，开奖结果保持');await refresh();});btn('复制新建',async()=>load(c,true));if(['draft','scheduled','open','closed','attention'].includes(c.status))btn('取消活动',async()=>{if(await ask('取消后停止报名和开奖，保留已有记录。')){await api('cancel',{id:c.id});await refresh();}});if(c.start_message?.state==='unknown'||c.result_message?.state==='unknown')btn('核对消息',async()=>{await api('reconcile',{id:c.id});await refresh();});
  for(const w of c.winners||[]){const row=document.createElement('p');row.textContent=w.user_id+' · '+c.prizes[w.prize_index].label+' · '+(claimLabels[w.state]||w.state);if(w.state==='pending'||w.state==='unknown'){const b=document.createElement('button');b.textContent='核对原发券任务';b.onclick=()=>run(async()=>{await api('reconcile',{id:c.id,claim_id:w.claim_id});await refresh();});row.appendChild(b);}if(w.state==='manual_pending'){const view=document.createElement('button');view.textContent='查看发放邮箱';view.onclick=()=>run(async()=>{const r=await api('recipient',{id:c.id,claim_id:w.claim_id});await ask('人工发奖收件邮箱：'+r.email,'关闭');});row.appendChild(view);const b=document.createElement('button');b.textContent='标记已人工发放';b.onclick=()=>run(async()=>{if(await ask('确认已经实际交付此奖励？')){await api('manual',{id:c.id,claim_id:w.claim_id});await refresh();}});row.appendChild(b);}el.querySelector('.loot-winners').appendChild(row);}$('#campaigns').appendChild(el);}if(!$('#campaigns').children.length)$('#campaigns').innerHTML='<div class="history-empty">没有匹配的活动。试试其他名称或状态。</div>';historyKey=key;}
async function loadStatus(){
 const next=await api('status');
 if(next){
  if(!state.application_id)$('#connectionBox').open=!next.hasToken;
  state=next;
  renderConnection();
  render();
 }
 if(state.connected&&!meta.channels){
  meta=await api('meta');
  for(const k of ['channel_id','chat_channel_id','announcement_channel_id']){
   $('#'+k).innerHTML=meta.channels.map(c=>`<option value="${c.id}"># ${esc(c.name)}</option>`).join('');
   $('#'+k).value=state.test_channel_id;
  }
  for(const k of ['eligible_roles','excluded_roles','mention_roles'])$('#'+k).innerHTML=meta.roles.map(r=>`<option value="${r.id}">${esc(r.name)}</option>`).join('');
  livePreview();
 }
 if(!state.connected&&!$('#channel_id').options.length){
  for(const k of ['channel_id','chat_channel_id','announcement_channel_id'])$('#'+k).innerHTML=`<option value="${state.test_channel_id}">🧪・lucky-loot-test</option>`;
 }
}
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
 if(!document.hidden){
  clearTimeout(pollTimer);
  pollTimer=setTimeout(poll,30000);
 }
}
document.addEventListener('visibilitychange',()=>{clearTimeout(pollTimer);if(!document.hidden)poll();});
async function run(fn){try{await fn();}catch(e){notice(e.message,true);}}
$('#connect').onclick=()=>run(async()=>{const value=$('#token').value;$('#token').value='';await api('connect',{token:value});notice('令牌已保存，正在连接 Discord');await refresh();});
$('#refresh').onclick=()=>run(refresh);$('#addPrize').onclick=()=>{addPrize();livePreview();};$('#new').onclick=()=>{document.querySelector('#editor').reset();for(const k of ['channel_id','chat_channel_id','announcement_channel_id'])if(state.test_channel_id)$('#'+k).value=state.test_channel_id;$('#id').value='';editing=null;$('#editorTitle').textContent='新建活动';$('#prizes').innerHTML='';addPrize();defaults();modeUI();showWorkspace('compose');goStep(0);livePreview();};
$('#test_only').onchange=()=>{if($('#test_only').checked)for(const k of ['channel_id','chat_channel_id','announcement_channel_id'])$('#'+k).value=state.test_channel_id;};
$('#editor').onsubmit=e=>{e.preventDefault();if(!validateAll())return;run(async()=>{const {campaign}=await api('save',config());$('#id').value=campaign.id;editing=campaign.id;notice('草稿已保存。可在活动记录中定时发布。');await refresh();showWorkspace('history');});};
function previewText(value){return esc(value).replace(/&lt;@preview&gt;/g,'@中奖成员').replace(/&lt;#(\d+)&gt;/g,(_,id)=>'#'+esc(meta.channels?.find(c=>c.id===id)?.name||'活动频道')).replace(/&lt;t:(\d+):[A-Za-z]&gt;/g,(_,sec)=>esc(new Date(Number(sec)*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}))).replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>');}
function previewCard(payload){const e=payload.embeds[0];return `<strong>${previewText(e.title)}</strong><p>${previewText(e.description)}</p>`+e.fields.map(f=>`<h3>${previewText(f.name)}</h3><p>${previewText(f.value)}</p>`).join('')+'<div class="loot-preview-buttons">'+payload.components[0].components.map(b=>`<span>${esc(b.label)}</span>`).join('')+'</div>';}
$('#previewBtn').onclick=()=>run(async()=>{const d=await api('preview',config());clearTimeout(previewTimer);$('#preview').innerHTML=previewCard(d.preview);$('#resultPreview').innerHTML=previewCard(d.result_preview);$('#joinPreview').textContent=d.announcement?.replaceAll('<@preview>','@报名成员')||'本活动不公开播报报名消息';});
function modeUI(){const mode=$('#mode').value,chat=['chat','button_chat'].includes(mode);$('#chatSettings').hidden=!chat;$('#chatChannelLabel').hidden=mode==='button';$('#keywordLabel').hidden=mode!=='keyword';$('#keyword').required=mode==='keyword';$('#keyword').required=mode==='keyword';$('#keywordMentionLabel').hidden=mode!=='keyword';$('#announceSettings').hidden=!$('#announce_join').checked;$('#modeHelp').textContent=mode==='button'?'点击即获得一次抽奖资格，无需额外发言。':'达到条件后每人只有一次抽奖资格，额外消息不增加中奖率。';}
$('#mode').onchange=modeUI;$('#announce_join').onchange=modeUI;

let currentStep=0;
const panels=[...document.querySelectorAll('.wizard-panel')];
function showWorkspace(view){
 window.scrollTo({top:0,behavior:'instant'});const compose=view==='compose';$('#composeView').hidden=!compose;$('#historyView').hidden=compose;
 $('#composeTab').setAttribute('aria-selected',String(compose));$('#historyTab').setAttribute('aria-selected',String(!compose));if(!compose)render();
}
function goStep(index){
 currentStep=Math.max(0,Math.min(panels.length-1,index));panels[currentStep].scrollTop=0;
 panels.forEach((p,i)=>p.hidden=i!==currentStep);
 document.querySelectorAll('[data-go-step]').forEach((b,i)=>{b.setAttribute('aria-current',i===currentStep?'step':'false');b.classList.toggle('visited',i<currentStep);});
 $('#prevStep').hidden=currentStep===0;$('#nextStep').hidden=currentStep===panels.length-1;$('#saveDraft').hidden=currentStep!==panels.length-1;
 $('#stepProgress').textContent=`步骤 ${currentStep+1} / ${panels.length}`;
}
function invalidField(panel){return [...panel.querySelectorAll('input,select,textarea')].find(el=>!el.disabled&&el.willValidate&&!el.checkValidity());}
function validateStep(index){const field=invalidField(panels[index]);if(!field)return true;goStep(index);field.reportValidity();field.focus();return false;}
function validateAll(){for(let i=0;i<panels.length;i++)if(!validateStep(i))return false;if(!$('#prizes').children.length){goStep(4);notice('请至少添加一档奖励。',true);return false;}return true;}
function prizeUI(d){const coupon=d.querySelector('.ptype').value==='coupon';d.querySelector('.couponId').closest('label').hidden=!coupon;d.querySelector('.checkCoupon').hidden=!coupon;d.querySelector('.loot-coupon').hidden=!coupon;}
function filteredCampaigns(){const q=$('#historySearch').value.trim().toLowerCase(),f=$('#historyFilter').value;return (state.campaigns||[]).filter(c=>c.title.toLowerCase().includes(q)&&(f==='all'||c.status===f||(f==='active'&&['scheduled','open','closed'].includes(c.status))||(f==='ended'&&['cancelled','expired'].includes(c.status))));}
function renderHistoryStats(){
 const all=state.campaigns||[];$('#historyCount').textContent=all.length;
 const values=[['全部活动',all.length],['进行中',all.filter(c=>['scheduled','open','closed'].includes(c.status)).length],['已开奖',all.filter(c=>c.status==='drawn').length],['奖励已发放',all.reduce((n,c)=>n+(c.winners||[]).filter(w=>['confirmed','manual_delivered'].includes(w.state)).length,0)]];
 $('#historyStats').innerHTML=values.map(([label,n])=>`<div><span>${label}</span><strong>${n}</strong></div>`).join('');
}
let previewTimer;
function livePreview(){clearTimeout(previewTimer);previewTimer=setTimeout(renderPreview,100);}
function renderPreview(){
 const c=config(),prizes=c.prizes.filter(p=>p.label.trim()),total=prizes.reduce((n,p)=>n+(p.quantity||0),0);
 const safeText=value=>esc(value).replace(/\n/g,'<br>');
 const prizeLines=prizes.length?prizes.map(p=>`<p>🎁 ${safeText(p.label)} <b>× ${p.quantity||0}</b></p>`).join(''):'<p class="loot-muted">添加奖品后将在这里展示</p>';
 const draw=Number.isFinite(c.draw_at)?new Date(c.draw_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}):'等待设置';
 const buttons=names=>'<div class="loot-preview-buttons">'+names.map(n=>`<span>${n}</span>`).join('')+'</div>';
 $('#preview').innerHTML=`<strong>🎉 ${safeText(c.title||'你的下一场 Lucky Loot')}</strong><p>${safeText(c.content||'用一句话邀请大家参与这次活动。')}</p><h3>🎁 PRIZES</h3>${prizeLines}<h3>⏰ DRAW</h3><p>${esc(draw)}</p><p>${c.mode==='button'?'👇 Click Join giveaway. You’re in! 🍀':'🍀 满足活动条件，即可获得抽奖资格。'}</p>`+buttons(['🎉 Join giveaway','My entry','📜 Rules','Privacy ↗']);
 $('#resultPreview').innerHTML=`<strong>🏆 ${safeText(c.title||'Lucky Loot')} · Winners</strong><p>${safeText(c.result_content||'GG, winners! Your loot is ready. 🍀')}</p>${prizeLines}<p>🎊 @中奖成员</p>`+buttons(['🎁 Claim reward','My status','📜 Rules','Privacy ↗']);
 $('#joinPreview').textContent=c.announce_join?(c.join_template||'🎉 {user} 已加入活动！').replaceAll('{user}','@报名成员').replaceAll('{activity}',c.title||'Lucky Loot'):'本活动未开启公开报名播报';
 const channel=meta.channels?.find(x=>x.id===c.channel_id)?.name||'活动频道';
 $('#previewContext').textContent=`# ${channel} · ${c.test_only?'管理员测试':'正式活动'}`;
 $('#previewSummary').innerHTML=`<div><span>参与方式</span><b>${esc($('#mode').selectedOptions[0]?.textContent.split('（')[0]||'一键报名')}</b></div><div><span>奖品份数</span><b>${total} 份</b></div><div><span>活动范围</span><b>${c.test_only?'管理员测试':'按配置人群'}</b></div>`;
}
$('#composeTab').onclick=()=>showWorkspace('compose');$('#historyTab').onclick=()=>showWorkspace('history');
$('#historyNew').onclick=()=>$('#new').click();
$('#prevStep').onclick=()=>goStep(currentStep-1);$('#nextStep').onclick=()=>{if(validateStep(currentStep)){goStep(currentStep+1);panels[currentStep].querySelector('h2').scrollIntoView({block:'nearest',behavior:'smooth'});}};
document.querySelectorAll('[data-go-step]').forEach(b=>b.onclick=()=>goStep(Number(b.dataset.goStep)));
document.querySelectorAll('[data-preview]').forEach(b=>b.onclick=()=>{document.querySelectorAll('[data-preview]').forEach(t=>t.setAttribute('aria-selected',String(t===b)));for(const id of ['preview','resultPreview','joinPreview'])$('#'+id).hidden=id!==b.dataset.preview;});
$('#historySearch').oninput=render;$('#historyFilter').onchange=render;
$('#editor').addEventListener('input',()=>{modeUI();livePreview();});$('#editor').addEventListener('change',()=>{modeUI();livePreview();});
$('#editor').addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.tagName==='INPUT'&&currentStep<4){e.preventDefault();$('#nextStep').click();}});
defaults();addPrize();modeUI();goStep(0);livePreview();poll();
