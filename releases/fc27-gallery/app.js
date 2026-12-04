/* Cloud-only UI: no browser login automation or local agent required. */
'use strict';
const $ = id => document.getElementById(id);
const platforms = ['PS', 'XBOX', 'PC'];
const labels = ['500 Tokens', '750 Tokens', '1000 Tokens', '1250 Tokens', 'Lv10'];
let state, dirty = false, submitting = false;
const statusNames = {queued:'等待执行',running:'正在执行',previewed:'计算完成',confirmed:'读回确认成功',failed:'失败，已暂停',uncertain:'结果待核对，已暂停',confirmed_reconciled:'核对完成',reconciled:'中断结果已核对'};
const errorText = value => ({write_uncertain_do_not_replay:'保存结果需要核对',reconcile_other_fields_changed:'商品其他字段发生变化',backend_request_rejected:'后台拒绝请求',worker_interrupted:'任务中断，请核对',scheduler_failed_check_log:'云端任务异常',coin_quote_expired:'金币价已过期，请重新取价',cloud_task_unavailable:'云端取价或后台连接失败',chenchao_session_unavailable:'后台登录暂不可用'}[value]||'参数或后台状态异常，请核对运行记录');
const escape = value => String(value??'').replace(/[&<>"']/g, x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
const beijing = value => value ? new Date(value).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}) : '尚未采集';
const packageName = key => key==='your' ? 'Your Coins' : 'Coins Provided';
function message(text, type=''){ $('message').textContent=text; $('message').className='notice '+type; }
async function api(path, body){
  const response = await fetch('api/'+path,{cache:'no-store',credentials:'same-origin',...(body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
  const data = await response.json();
  if(!response.ok) throw new Error(data.message||data.error||'连接失败');
  return data;
}
function settings(){
  const result = {enabled:$('enabled').checked,interval_minutes:Number($('interval').value),margin_percent:$('margin').value,cny_per_usd:$('fx').value,tiers:[]};
  if(!$('interval').checkValidity()||!$('margin').checkValidity()||!$('fx').checkValidity())throw new Error('请核对间隔、利润率和换算参数。');
  labels.forEach((label,index)=>{
    const row = {label};
    ['cost_cny','coins_k','bonus_min_k','bonus_max_k'].forEach(key=>{
      const input=$(`tier-${index}-${key}`);
      if(!input.value||!input.checkValidity())throw new Error('请完整填写有效档位参数。');
      row[key]=input.value;
    });
    result.tiers.push(row);
  });
  return result;
}
function populateConfig(cfg){
  $('enabled').checked=cfg.enabled;$('interval').value=cfg.interval_minutes;$('margin').value=cfg.margin_percent;$('fx').value=cfg.cny_per_usd;
  $('tiers').innerHTML=cfg.tiers.map((row,index)=>`<tr><td><strong>${escape(row.label)}</strong></td>${['cost_cny','coins_k','bonus_min_k','bonus_max_k'].map(key=>`<td><input aria-label="${escape(row.label+' '+key)}" id="tier-${index}-${key}" type="number" min="${key==='cost_cny'?'0.01':'0'}" max="1000000" step="0.01" value="${escape(row[key])}"></td>`).join('')}</tr>`).join('');
}
function render(data){
  state=data;
  if(!dirty)populateConfig(data.config.settings);
  $('switch-state').textContent=$('enabled').checked?'开启':'关闭';
  const latest=data.latest, recent=data.jobs[0];
  const busy=data.jobs.some(job=>['queued','running'].includes(job.status));
  $('save').disabled=submitting||!data.writer;
  $('preview').disabled=submitting||dirty||busy||data.blocked||!data.writer;
  $('apply').disabled=submitting||dirty||busy||data.blocked||!data.writer;
  $('reconcile').hidden=!data.blocked||busy;
  $('reconcile').disabled=submitting||!data.writer;
  $('schedule').textContent=`云端运行 · ${data.config.settings.interval_minutes} 分钟间隔 · ${data.config.settings.enabled?'自动开启':'自动关闭'}${dirty?' · 参数尚未保存':''}`;
  if(data.blocked&&!busy)message('存在结果待核对的任务，自动改价已暂停。请检查运行记录，确认后台结果后处理。','error');
  else if(recent?.status==='failed'||recent?.status==='uncertain')message(`任务${statusNames[recent.status]}：${errorText(recent.error)}`,'error');
  else if(busy)message('服务器正在取价、计算和核对后台，关闭浏览器后任务仍会继续。');
  else if(dirty)message('参数已修改，保存后云端会重新取价并同步对应售价。');
  else if(recent?.status==='confirmed')message('后台售价已保存并逐页核对，时间保持原值；商品搜索关键词由后台原生生成。','good');
  else message('已连接云端。拉取最新金币价可计算预览，保存参数会自动同步后台。');
  $('rates').innerHTML=platforms.map(platform=>{
    const row=latest?.rates[platform], p=platform==='XBOX'?'Xbox':platform;
    const age=row ? (Date.now()-new Date(row.checked_at).getTime())/60000 : Infinity;
    const stale=age>data.config.settings.interval_minutes;
    return `<div class="card ${platform.toLowerCase()}"><h3>${p}</h3><div class="value">${row?'$'+escape(row.usd_per_k):'待采集'} <small>USD / 1K coins</small></div><p class="detail">${row?'MMOEXP 100K 售价 $'+escape(row.package_usd)+' ÷ 100':'等待 MMOEXP 当前 100K 售价'}</p><p class="detail">${beijing(row?.checked_at)}${row&&stale?' · 上次采集值':''}</p></div>`;
  }).join('');
  const quote=latest?.quote;
  $('prices').innerHTML='<tr class="zero"><td>0</td>'+Array(6).fill('<td>$0.00</td>').join('')+'</tr>'+labels.map((label,index)=>`<tr><td><strong>${escape(label)}</strong></td>${['your','provided'].flatMap(pack=>platforms.map(platform=>`<td class="num">${quote?'$'+escape(quote.prices[pack][platform].split(',')[index+1]):'待计算'}</td>`)).join('')}</tr>`).join('');
  $('price-caption').textContent=latest?`计算时间：${beijing(latest.checked_at)}；配置版本 ${latest.revision}${latest.revision!==data.config.revision?'，与当前设置版本不同，请重新计算。':''}`:'按已保存的云端成本和新采集金币价计算。';
  $('targets').innerHTML=latest?latest.targets.map(row=>{
    const after=quote.prices[row.package][row.platform], step=recent?.steps?.find(x=>x.product_id===row.product_id);
    const delta=Number(after.split(',')[1])-Number(row.prices.split(',')[1]);
    const result=step?({confirmed:'读回确认',unchanged:'价格相同',dispatching:'正在保存',uncertain:'待核对'}[step.status]||step.status):(latest.scope==='coins'&&row.package==='your'?'本轮无需修改':'等待同步');
    return `<tr><td>${packageName(row.package)} / ${row.platform==='XBOX'?'Xbox':row.platform}</td><td class="num">${row.product_id}</td><td class="array">${escape(row.prices)}</td><td class="array ${delta>0?'increase':delta<0?'decrease':''}">${escape(after)}</td><td>${escape(result)}</td></tr>`;
  }).join(''):'<tr><td colspan="5">等待首次云端核对</td></tr>';
  $('arrays').textContent=latest?`等级：${quote.levels}\n`+latest.targets.map(row=>`${packageName(row.package)} / ${row.platform} 时间：${row.hours}`).join('\n'):'';
  $('logs').innerHTML=data.jobs.map(job=>`<tr><td>${beijing(job.created_at)}</td><td>${job.actor==='scheduler'?'定时自动':escape(job.actor)} / ${{preview:'取价计算',reconcile:'只读核对',apply:'同步售价'}[job.kind]||'同步售价'}</td><td>${escape(statusNames[job.status]||job.status)}</td><td>${job.view?(job.view.scope==='full'?'两个套餐 6 页':'Coins Provided 3 页'):''}${job.steps?' · '+job.steps.filter(x=>['confirmed','unchanged'].includes(x.status)).length+' 页核对通过':''}${job.cache_status==='cleared'?' · 已清缓存':''}${job.error?' · '+escape(errorText(job.error)):''}</td></tr>`).join('')||'<tr><td colspan="4">暂无运行记录</td></tr>';
}
async function refresh(){try{render(await api('state'));}catch(error){message(error.message,'error');}}
async function submit(kind){
  if(submitting||!state)return;
  submitting=true;
  let failure;
  try{
    if(kind==='settings')await api('settings',{settings:settings(),expected_revision:state.config.revision,request_id:crypto.randomUUID()});
    else await api(kind,{expected_revision:state.config.revision,request_id:crypto.randomUUID(),scope:$('scope').value});
    dirty=false;await refresh();
  }catch(error){failure=error.message;}finally{submitting=false;if(state)render(state);if(failure)message(failure,'error');}
}
document.addEventListener('input',event=>{if(event.target.matches('input')){dirty=true;$('switch-state').textContent=$('enabled').checked?'开启':'关闭';$('preview').disabled=true;$('apply').disabled=true;message('参数已修改，点击“保存参数并同步售价”后生效。');}});
$('save').addEventListener('click',()=>submit('settings'));
$('preview').addEventListener('click',()=>submit('preview'));
$('apply').addEventListener('click',()=>submit('apply'));
$('reconcile').addEventListener('click',()=>submit('reconcile'));
$('refresh').addEventListener('click',()=>{if(!dirty)refresh();else message('当前有未保存参数，请先保存。');});
refresh();setInterval(refresh,5000);
