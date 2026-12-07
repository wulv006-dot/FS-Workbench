'use strict';
const el = id => document.getElementById(id);
const labels = {recent:'近期',silent:'沉默',lost:'流失',long_lost:'长期流失',unverified:'待核',
  ultra:'超高价值',high:'高价值',other:'普通',claimed:'开始跟进',contacted:'已联系',replied:'客户已回复',closed:'已结束'};
const games = {'456':'Diablo 4','552':'PoE2'};
const money = value => new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(Number(value));
const stamp = value => value ? value.slice(0,16).replace('T',' ') : '—';
const list = {game:'456',page:1};
let version = 0, retry, active, pending, saving = false, appliedFilters = null;
function node(tag,text,cls){
  const n = document.createElement(tag);
  if(text !== undefined)n.textContent = text;
  if(cls)n.className = cls;
  return n;
}
async function api(action,fields){
  const res = await fetch('/dashboard/fs-home/advisor.json',{method:'POST',cache:'no-store',credentials:'same-origin',
    headers:{'Content-Type':'application/json','X-FS-Advisor-Action':'submit'},
    body:JSON.stringify({kind:'hermes_customer_tracking',action,...fields}),signal:AbortSignal.timeout(20000)});
  if(res.status===401 || res.status===403 || res.redirected)throw Error('请使用有客户维护权限的 FS 管理员账号登录。');
  const data = await res.json();
  if(!res.ok){
    if(String(data.error).includes('rpg_note_changed'))throw Error('此客户已有新的跟进记录。请关闭详情后重新打开，核对后再保存。');
    if(String(data.error).includes('rpg_email_suppression_unavailable'))throw Error('暂时无法核对邮件拒收名单，请稍后重新导出。');
    throw Error('请求未完成，请重试。');
  }
  return data;
}
function status(message){el('status').textContent=message;}
function resetResults(){
  el('export-mail').disabled=el('issue').disabled=true;appliedFilters=null;
  el('rows').replaceChildren();el('prev').disabled=el('next').disabled=true;el('page').textContent='—';
  document.querySelectorAll('.stats strong').forEach(n=>n.textContent='—');
}
async function load(){
  clearTimeout(retry);
  const id=++version;
  resetResults();
  status('正在读取客户名单…');
  el('cutoff').textContent='MMOEXP 主站有效订单 · 北京时间';
  document.querySelectorAll('[data-queue]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.queue===el('queue').value)));
  try{
    const filters={game:list.game,q:el('q').value.trim(),stage:el('stage').value,tier:el('tier').value,queue:el('queue').value};
    const data=await api('rpg_list',{...filters,page:list.page});
    if(id!==version)return;
    if(data.state!=='ready'){
      status(data.state==='loading'?'正在汇总已关账订单，名单会自动显示。':'暂时无法读取订单，正在等待更新。');
      retry=setTimeout(load, data.state==='loading'?3500:16000);return;
    }
    ['total','due','contacted','repurchased'].forEach((s,i)=>document.querySelectorAll('.stats strong')[i].textContent=data.stats[s].toLocaleString());
    appliedFilters=filters;el('export-mail').disabled=el('issue').disabled=data.stale || !data.total || el('q').value.trim()!==filters.q;
    el('cutoff').textContent='MMOEXP 主站 · 订单截至 '+data.day+'（北京时间）'+(data.stale?' · 更新延迟，显示上次已核数据':'');
    for(const row of data.items){
      const tr=node('tr'), th=node('th'), open=node('button',row.email||row.id,'link');
      th.scope='row';open.type='button';open.onclick=()=>show(row.id);th.append(open);tr.append(th);
      for(const [name,text] of [['客户阶段',labels[row.stage]],['累计消费',money(row.amount)+(row.unknown?'（部分）':'')],
        ['最近购买',row.last.slice(0,10)],['跟进记录',row.outcome?labels[row.outcome]+' · '+row.owner:'未跟进'],['下次跟进',row.due||'—']]){
        const td=node('td',text);td.dataset.label=name;tr.append(td);
      }
      el('rows').append(tr);
    }
    list.page=data.page;el('prev').disabled=data.page<=1;el('next').disabled=data.page>=data.pages;
    el('page').textContent=data.page+' / '+data.pages;
    status(data.total?'共 '+data.total.toLocaleString()+' 位客户，优先显示到期跟进。':'没有符合条件的客户。');
  }catch(e){if(id===version)status(e.message.includes('FS')?e.message:'读取失败，请点击刷新重试。');}
}
function pair(dl,key,value){dl.append(node('dt',key),node('dd',value));}
function paintDetail(data){
  if(data.state!=='ready')throw Error('订单正在更新，请稍后重新打开详情。');
  const m=data.customer, effect=data.effect;
  active.previous=data.notes[0]?.seq||0;
  const dl=node('dl',undefined,'facts');
  pair(dl,'客户',m.email||m.id);pair(dl,'客户编号',m.id);pair(dl,'游戏',games[active.game]);
  pair(dl,'阶段与价值',labels[m.stage]+' · '+labels[m.tier]);
  pair(dl,'累计有效订单',m.count+' 笔 · '+money(m.amount)+(m.unknown?'（另有 '+m.unknown+' 笔金额待核）':''));
  pair(dl,'首次 / 最近购买',stamp(m.first)+' / '+stamp(m.last));
  pair(dl,'联系后复购',effect.contact ? (effect.count+' 笔 · '+money(effect.amount)+(effect.unknown?'（部分金额待核）':'')+(effect.covered?'':' · 观察期尚未完整覆盖')):'尚无联系记录');
  if(effect.contact)pair(dl,'首次人工联系',stamp(effect.contact));
  el('detail-info').replaceChildren(dl);
  const log=el('history');log.replaceChildren(node('h3','跟进历史'));
  if(!data.notes.length)log.append(node('p','尚未记录跟进。','meta'));
  for(const item of data.notes){
    const p=node('div',undefined,'entry');
    p.append(node('b',labels[item.outcome]),node('div',stamp(item.at)+' · '+item.actor+(item.due?' · 下次 '+item.due:''),'meta'),node('p',item.note));
    log.append(p);
  }
  const orders=node('details');orders.append(node('summary','最近有效订单（'+data.orders.length+' 笔）'));
  for(const [at,no,amount] of data.orders)orders.append(node('p',stamp(at)+' · '+no+' · '+(amount===null?'金额待核':money(amount)),'entry'));
  log.append(orders);el('note').hidden=false;
}
async function show(id){
  const context={game:list.game,id};active=context;pending=null;
  el('detail-info').replaceChildren();el('history').replaceChildren();el('note').hidden=true;el('note').reset();
  el('due').disabled=false;el('detail-status').textContent='正在读取客户详情…';el('detail').showModal();
  try{const data=await api('rpg_detail',context);if(active!==context)return;paintDetail(data);el('detail-status').textContent='';}
  catch(e){if(active===context)el('detail-status').textContent=e.message;}
}
el('note').onsubmit=async e=>{
  e.preventDefault();if(saving||!active)return;
  const note=el('comment').value.trim();
  if(!note){el('comment').focus();return;}
  const fields={game:active.game,id:active.id,previous:active.previous,outcome:el('outcome').value,note,due:el('due').value};
  const signature=JSON.stringify(fields);
  if(!pending || pending.signature!==signature)pending={signature,request:crypto.randomUUID().replaceAll('-','')};
  saving=true;el('note').querySelectorAll('button,input,select,textarea').forEach(c=>c.disabled=true);el('close').disabled=true;
  el('detail-status').textContent='正在保存…';
  try{
    const data=await api('rpg_followup',{...fields,request:pending.request});
    paintDetail(data);pending=null;el('note').reset();el('detail-status').textContent='已保存跟进记录。';load();
  }catch(err){el('detail-status').textContent=err.message.includes('此客户')?err.message:'保存结果待核，请保留原内容并点击保存重试。';}
  finally{saving=false;el('note').querySelectorAll('button,input,select,textarea').forEach(c=>c.disabled=false);
    el('due').disabled=el('outcome').value==='closed';el('close').disabled=false;}
};
el('outcome').onchange=()=>{el('due').disabled=el('outcome').value==='closed';if(el('due').disabled)el('due').value='';};
el('close').onclick=()=>el('detail').close();
el('detail').oncancel=e=>{if(saving)e.preventDefault();};
el('detail').onclose=()=>{active=null;pending=null;};
document.querySelectorAll('[data-game]').forEach(b=>b.onclick=()=>{
  list.game=b.dataset.game;list.page=1;document.querySelectorAll('[data-game]').forEach(x=>x.setAttribute('aria-pressed',String(b===x)));load();
});
document.querySelectorAll('[data-queue]').forEach(b=>b.onclick=()=>{el('queue').value=b.dataset.queue;list.page=1;load();});
el('filters').onsubmit=e=>{e.preventDefault();list.page=1;load();};
el('q').oninput=()=>{el('export-mail').disabled=el('issue').disabled=true;};
for(const id of ['stage','tier','queue'])el(id).onchange=()=>{list.page=1;load();};
el('prev').onclick=()=>{list.page--;load();};el('next').onclick=()=>{list.page++;load();};
el('refresh').onclick=load;load();
