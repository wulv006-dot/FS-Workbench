/* Reference-faithful management presentation. Reads published facts; never starts model jobs. */
(function(){'use strict';
const CONTRACT='fs-management-daily-v2',N=v=>typeof v==='number'&&Number.isFinite(v),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const today=(now=new Date())=>new Date(now.getTime()+28800000).toISOString().slice(0,10);
const integerMoney=typeof document!=='undefined'&&document.body.dataset.view==='overview';
const fmt=(v,k='rev')=>N(v)?(['rev','prof','aov'].includes(k)?'$':'')+v.toLocaleString('en-US',{maximumFractionDigits:['ord','new','paying'].includes(k)||(integerMoney&&['rev','prof','aov'].includes(k))?0:2})+(['rep','ful','mar'].includes(k)?'%':''):'—';
const pct=v=>N(v)?v.toFixed(1)+'%':'未评估',ratio=(a,t)=>N(a)&&N(t)&&t>0?a/t*100:null;
const sum=xs=>xs.length&&xs.every(N)?xs.reduce((a,b)=>a+b,0):null;
function monthProgress(period,now=new Date()){
 if(!/^\d{4}-(0[1-9]|1[0-2])$/.test(period))return null;
 const [year,month]=period.split('-').map(Number),start=Date.UTC(year,month-1,1)-28800000,end=Date.UTC(year,month,1)-28800000;
 const elapsed=Math.max(0,Math.min(now.getTime()-start,end-start));
 return {percent:elapsed/(end-start)*100,days:(end-start)/86400000,elapsedDays:elapsed/86400000,clock:new Date(now.getTime()+28800000).toISOString().slice(0,16).replace('T',' ')};
}
function subtotal(xs){
 const known=xs.filter(N);
 return {value:known.length?known.reduce((a,b)=>a+b,0):null,count:known.length,total:xs.length,complete:known.length>0&&known.length===xs.length};
}
function overviewProfit(projects,hasCompleteDay){
 const targetProfit=sum(projects.map(project=>project.targets.prof));
 const targetRevenue=sum(projects.map(project=>project.targets.rev));
 const actuals=hasCompleteDay?projects.map(project=>project.month.values):[];
 const profit=subtotal(actuals.map(values=>values.prof));
 const paired=actuals.filter(values=>N(values.prof)&&N(values.rev));
 return {
  targetProfit,targetMargin:ratio(targetProfit,targetRevenue),
  profit:profit.value,profitCount:profit.count,
  margin:ratio(sum(paired.map(values=>values.prof)),sum(paired.map(values=>values.rev))),
  marginCount:paired.length
 };
}
function adviceValid(a,d,now=new Date()){return !!a&&a.status==='succeeded'&&a.snapshotId===d.snapshotId&&a.businessDate===today(now)&&d.businessDate===today(now)&&Number.isFinite(Date.parse(a.validUntil))&&Date.parse(a.validUntil)>now.getTime();}
function validSnapshot(d){return d?.contract===CONTRACT&&d.dataScope==='all-websites-v1'&&/^management-[a-f0-9]{24}$/.test(d.snapshotId||'')&&/^\d{4}-\d{2}-\d{2}$/.test(d.businessDate||'')&&d.timezone==='Asia/Shanghai'&&Array.isArray(d.projects)&&new Set(d.projects.map(x=>x.profile)).size===d.projects.length;}
function health(row,timePercent){const p=ratio(row.month?.values?.rev,row.targets?.rev);return !N(p)||!N(timePercent)?'unknown':p-timePercent>=15?'good':p-timePercent<=-15?'bad':'within';}
function advicePanelTag(view){return view==='game'?'details':'section';}
function metricNote(p,id){return p.month?.notes?.[id]||'未提供来源';}
function monthRange(period){
 if(!/^\d{4}-(0[1-9]|1[0-2])$/.test(period))return null;
 const [year,month]=period.split('-').map(Number);
 const lastDay=new Date(Date.UTC(year,month,0)).getUTCDate();
 return {start:period+'-01',end:period+'-'+lastDay};
}
function periodLink(path,period){
 const [file,query]=path.split('?'),params=new URLSearchParams(query);
 if(period)params.set('period',period);else params.delete('period');
 return file+(params.size?'?'+params:'');
}
function reviewMonthRow(row,range){
 return row&&row.period?.start===range.start&&row.period?.end===range.end&&['available','partial'].includes(row.status)?row:null;
}
function comparableTarget(target){
 return target&&(target.sourceValue==null||target.sourceValue==='')&&N(target.val)?target.val:null;
}
function matchesCurrentPeriod(bundle,period){
 return bundle?.config?.period===period&&bundle.facts?.targetPeriod===period&&bundle.facts?.period?.start===period+'-01';
}
async function reviewBundle(bundle,selected,hash){
 const range=monthRange(selected),config=bundle?.config,facts=bundle?.facts;
 if(!range||config?.period!==selected||!Array.isArray(config.overview?.games)||!config.models)throw Error('未找到 '+selected+' 的正式目标配置。');
 const valid=facts?.contract==='fs-management-monthly-review-v1'&&facts.dataScope==='all-websites-v1'&&facts.timezone==='Asia/Shanghai'&&facts.targetPeriod===selected&&facts.period?.start===range.start&&facts.period?.end===range.end&&Array.isArray(facts.projects)&&new Set(facts.projects.map(p=>p.profile)).size===facts.projects.length;
 if(!valid){
  const end=facts?.period?.end;
  const partial=validSnapshot(facts)&&facts.targetPeriod===selected&&facts.period.start===range.start&&end>=range.start&&end<range.end;
  return {config,facts:null,status:partial?'已读取当月目标，现有快照仅截至 '+end+'，整月实绩待补齐。':'已读取当月目标，整月实绩尚未就绪。'};
 }
 if(await hash(config)!==facts.targetVersion)return {config,facts:null,status:'当月目标与实绩的配置版本不一致，完成情况待核。'};
 return {config,facts,status:'全部网站 · 数据期间 '+range.start+' 至 '+range.end+(facts.generatedAt?' · 生成 '+facts.generatedAt:'')};
}
function reviewMetricTable(title,targets,month){
 if(!targets?.length)return '<h3>'+esc(title)+'</h3><p>该月未设置此级目标。</p>';
 const cells=targets.map(target=>{
  const value=month?.values?.[target.id];
  const raw=target.sourceValue;
  const original=raw!=null&&raw!==''?String(raw):N(target.val)?fmt(target.val,target.id):'未设置';
  const goal=comparableTarget(target);
  let assessment='缺实绩';
  if(raw!=null&&raw!=='')assessment='口径待核';
  else if(goal===null)assessment='未设目标';
  else if(target.dir==='lo'&&N(value))assessment=value<=goal?'已达标':'未达标';
  else if(goal===0)assessment='目标为零';
  else if(N(value))assessment=pct(ratio(value,goal));
  const source=month?.notes?.[target.id];
  return '<tr><th scope="row">'+esc(target.lab)+'</th><td data-label="当月目标">'+esc(original)+'</td><td data-label="整月实际">'+esc(fmt(value,target.id))+'</td><td data-label="完成情况">'+esc(assessment)+'</td><td class="fs-metric-source">'+esc(source||(!N(value)?'缺少整月实绩':'全站月度事实'))+'</td></tr>';
 }).join('');
 return '<h3>'+esc(title)+'</h3><div class="fs-table-scroll"><table><thead><tr><th scope="col">指标</th><th scope="col">当月目标</th><th scope="col">整月实际 / 参考值</th><th scope="col">完成情况</th><th scope="col">来源与口径</th></tr></thead><tbody>'+cells+'</tbody></table></div>';
}
function reviewContent(config,facts,period,gameProfile){
 const range=monthRange(period),games=config.overview.games;
 const projects=new Map((facts?.projects||[]).map(p=>[p.profile,reviewMonthRow(p.month,range)]));
 const heading='<h1>'+esc(period)+' 月度复盘</h1>';
 if(gameProfile){
  const game=games.find(g=>g.profile===gameProfile),model=game&&config.models[gameProfile];
  if(!model)return heading+'<p>该月目标清单未列入此游戏。</p>';
  const month=projects.get(gameProfile);
  return heading+'<h2>'+esc(game.name)+'</h2><p>'+esc(game.grp)+' · '+esc(game.owner)+' · '+range.start+' 至 '+range.end+' · '+(!month?'整月实绩待补齐':month.freshness==='retained'?'含同期间上次已核值':'全部网站')+'</p>'+reviewMetricTable('一级目标',model.l1,month)+reviewMetricTable('二级目标',model.l2,month);
 }
 const other=reviewMonthRow(facts?.otherGames,range)?.values?.rev;
 const actuals=games.map(g=>projects.get(g.profile)?.values?.rev);
 const listed=subtotal(actuals),total=subtotal([...actuals,other]),platform=reviewMonthRow(facts?.platform,range);
 const platformRevenue=platform?.adminGame===''?platform.values?.rev:null;
 const fullActual=N(platformRevenue)?platformRevenue:total.complete?total.value:null;
 const goal=g=>comparableTarget(config.models[g.profile]?.l1?.find(t=>t.id==='rev'));
 const target=sum(games.map(goal));
 const rows=games.map((g,i)=>{
  const file=/^(?:[a-z0-9_]+\.html|game\.html\?game=[A-Z][A-Z0-9_]{1,79})$/.test(g.file)?g.file:'game.html?game='+encodeURIComponent(g.profile);
  const periodHref=esc(periodLink(file,period)),a=actuals[i],t=goal(g);
  return '<tr><th scope="row"><a href="'+periodHref+'">'+esc(g.name)+'</a></th><td class="fs-game-owner">'+esc(g.grp)+' / '+esc(g.owner)+'</td><td data-label="营收目标">'+fmt(t)+'</td><td data-label="实际营收">'+fmt(a)+'</td><td data-label="完成率">'+pct(ratio(a,t))+'</td></tr>';
 }).join('');
 return heading+'<p>'+range.start+' 至 '+range.end+' · 全部网站 · '+listed.count+'/'+games.length+' 款游戏有整月营收</p>'+
  '<div class="fs-review-totals"><div>全盘营收目标<strong>'+fmt(target)+'</strong></div><div>'+(N(fullActual)?'全盘实际营收':'已知营收小计')+'<strong>'+fmt(fullActual??total.value)+'</strong></div><div>全盘完成率<strong>'+pct(ratio(fullActual,target))+'</strong></div><div>目标游戏完成率<strong>'+pct(listed.complete?ratio(listed.value,target):null)+'</strong></div></div>'+
  '<h2>各游戏营收与目标</h2><p>选择游戏可查看当月一级、二级目标和各指标实绩。</p><div class="fs-table-scroll"><table><thead><tr><th scope="col">游戏</th><th scope="col">组别 / 负责人</th><th scope="col">营收目标</th><th scope="col">实际营收</th><th scope="col">完成率</th></tr></thead><tbody>'+rows+
  '<tr><th scope="row">其他游戏</th><td class="fs-game-owner">未单列项目</td><td data-label="营收目标">无单独目标</td><td data-label="实际营收">'+fmt(other)+'</td><td data-label="完成率">—</td></tr></tbody></table></div>';
}
async function ensureTargetVersion(current,currentHash,required,loader,hasher){
 if(current&&currentHash===required)return {config:current,hash:currentHash};
 const candidate=await loader(),hash=await hasher(candidate);
 if(hash!==required)throw Error('每日事实与目标配置版本不一致，等待同版数据，暂不混用目标。');
 return {config:candidate,hash};
}
if(typeof module!=='undefined'&&module.exports){module.exports={monthProgress,N,esc,today,fmt,pct,ratio,sum,subtotal,overviewProfit,adviceValid,validSnapshot,health,ensureTargetVersion,metricNote,advicePanelTag,monthRange,periodLink,reviewBundle,reviewContent,matchesCurrentPeriod};return;}
const $=id=>document.getElementById(id),view=document.body.dataset.view,profile=new URLSearchParams(location.search).get('game')||document.body.dataset.profile;
let sandbox=null,sandboxVersion=null;
let config=null,configHash=null,data=null,statusInfo=null,identity=null,generation=0,controller=null,metric='rev',group='ALL',timer=null,expiryTimer=null;
const root=document.querySelector('.wrap')||document.querySelector('main')||document.body;
const configLink=document.createElement('a');configLink.href='config';configLink.textContent='目标配置';configLink.style.cssText='display:inline-block;margin:0 0 12px;font-weight:650';root.prepend(configLink);
const status=document.createElement('div');status.className='fs-data-status';status.setAttribute('role','status');status.innerHTML='<span>正在读取服务器每日结果…</span><button type="button">检查更新</button>';
const hero=root.querySelector('.hero');if(hero)hero.before(status);else root.prepend(status);
const requested=new URLSearchParams(location.search).get('period');
const openedMonth=today().slice(0,7);
const archive=view!=='sandbox'&&!!requested&&requested!==openedMonth;
const review=document.createElement('section');
if(view==='game'||view==='overview'){
 const now=openedMonth,selected=requested||now;
 const nav=document.createElement('nav');nav.className='fs-review-nav';nav.setAttribute('aria-label','经营月份');
 const here=location.pathname+location.search;
 const monthInput=document.createElement('input');
 monthInput.type='month';monthInput.id='fs-review-period';monthInput.max=now;monthInput.value=selected;
 const label=document.createElement('label');label.htmlFor=monthInput.id;label.textContent='经营月份';
 monthInput.onchange=()=>{if(monthInput.validity.valid&&monthRange(monthInput.value))location.href=periodLink(here,monthInput.value===now?'':monthInput.value);};
 nav.append(label,monthInput);
 function addLink(caption,href){const a=document.createElement('a');a.textContent=caption;a.href=href;nav.append(a);}
 if(archive){
  root.dataset.fsMonthReview='';
  configLink.remove();
  if(view==='game')addLink('月度复盘总览',periodLink('index.html',selected));
  addLink('返回本月',periodLink(here,''));
  review.className='fs-month-review panel';status.after(review);document.title=selected+' 月度复盘 · 经营管理台';
 }else{
  const previousMonth=new Date(now+'-01T00:00:00Z');previousMonth.setUTCMonth(previousMonth.getUTCMonth()-1);
  addLink('上月复盘',periodLink(here,previousMonth.toISOString().slice(0,7)));
 }
 status.before(nav);
}
const ai=document.createElement(advicePanelTag(view));ai.className='fs-ai-panel';ai.id='management-hermes';
if(view==='game'){const summary=document.createElement('summary');summary.textContent='全局 AI 经营建议（展开查看）';ai.append(summary);}
const aiBody=document.createElement('div');aiBody.className='fs-ai-content';ai.append(aiBody);
const before=view==='overview'?$('groupCards'):hero;if(before)before.after(ai);else root.append(ai);
function note(text,error=false){status.querySelector('span').textContent=text;status.dataset.state=error?'error':'ready';}
async function read(path,signal){const r=await fetch(path,{credentials:'same-origin',cache:'no-store',redirect:'error',signal});if(r.status===401||r.status===403){identity=null;data=null;review.replaceChildren();clearViews();throw Error('登录失效或没有该模块权限，请重新登录。');}if(!r.ok){const error=Error('读取失败（'+r.status+'）');error.status=r.status;throw error;}return r;}
async function verify(signal){try{const r=await read('/__auth/verify',signal);const user=r.headers.get('X-Auth-User');if(!user)throw Error('未确认登录身份');if(identity&&identity!==user){data=null;config=null;configHash=null;clearViews();}identity=user;return user;}catch(e){identity=null;data=null;config=null;configHash=null;clearViews();throw e;}}
function clearViews(){$('monthTimeProgress')?.remove();clearTimeout(expiryTimer);sandbox?.destroy();sandbox=null;sandboxVersion=null;if(view==='game')$('hero')?.replaceChildren();for(const id of ['overviewPeriod','timeLegend','dataNote','foot','ovSub','footSrc','topKpis','groupCards','rows','footrow','hbGood','hbBad','chartBox','ovGrid','l1Grid','l2Grid','wkBody','dailyChart','lawList','rhythmList','tb','fAct','fFc','fPub','fMine','fOrd','fProf','export','vTotal','vDiff','vOrd','vProf','warnBox'])if($(id))$(id).replaceChildren();aiBody.replaceChildren();}
const monthEligible=()=>data?.period?.active&&data.targetPeriod===today().slice(0,7)&&data.period.observed>0;
const timeP=()=>monthEligible()?data.period.observed/data.period.month_days*100:null;
const rows=()=>data.projects.filter(x=>group==='ALL'||x.group===group);
const project=key=>data.projects.find(x=>x.profile===key);
const targetModel=key=>config.models[key];
const badges=(pc,tp)=>!N(pc)||!N(tp)?'flat':pc-tp>=15?'good':pc-tp<=-15?'risk':'warn';
function bar(a,t,p){const pc=monthEligible()?ratio(a,t):null,pj=monthEligible()?ratio(p,t):null,tp=timeP();return '<div class="barwrap"><div class="bar">'+(N(pj)?'<i class="proj" style="width:'+Math.max(0,Math.min(pj,100))+'%"></i>':'')+(N(pc)?'<i class="now" style="width:'+Math.max(0,Math.min(pc,100))+'%"></i>':'')+(N(tp)?'<span class="timeline-mark" style="left:'+Math.min(tp,100)+'%"></span>':'')+'</div></div>';}
function renderTimeProgress(){
 let el=$('monthTimeProgress');
 if(!el){el=document.createElement('div');el.id='monthTimeProgress';el.className='fs-month-time';$('overviewPeriod').after(el);}
 const p=monthProgress(data.targetPeriod);
 if(!p){el.textContent='本月时间进度暂不可用';return;}
 el.innerHTML='<div class="fs-month-time-head"><label for="monthTimeBar">本月时间进度 <b>'+pct(p.percent)+'</b></label><span>北京时间 '+esc(p.clock)+'</span></div><progress id="monthTimeBar" max="100" value="'+p.percent+'"></progress><div class="fs-month-time-note">目标周期 '+esc(data.targetPeriod)+' · 已过 '+p.elapsedDays.toFixed(1)+' / '+p.days+' 天 · 业绩对比仍按数据截至日计算</div>';
}
function overview(){
 renderTimeProgress();
 $('overviewPeriod').textContent='三组进度 · 健康度责任到人 · 目标沙盘与经营决策 · 目标周期 '+data.targetPeriod+' · 数据截至 '+data.period.end+' · 已过 '+data.period.observed+'/'+data.period.month_days+' 个完整日';
 $('timeLegend').textContent='时间进度 '+pct(timeP())+'（应到位置）';
 const all=data.projects,scoped=rows(),other=data.otherGames?.values||{};
 const tRev=sum(scoped.map(x=>x.targets.rev)),tOrd=sum(scoped.map(x=>x.targets.ord));
 const profit=overviewProfit(scoped,monthEligible());
 const includeOther=k=>group==='ALL'&&(k==='rev'||k==='ord');
 const total=(projects,k,include)=>subtotal([...projects.map(x=>x.month.values[k]),...(include?[other[k]]:[])]);
 const rev=total(scoped,'rev',includeOther('rev')),ord=total(scoped,'ord',includeOther('ord'));
 const complete=all.filter(x=>N(x.month.values.rev)).length;
 const scopeLabel=group==='ALL'?'全盘':group;
 $('topKpis').innerHTML=[[scopeLabel+'营收目标',fmt(tRev),scoped.length+' 款合计 · '+data.targetPeriod],
  [rev.complete?'当前 MTD 营收':'已知 MTD 营收小计',fmt(rev.value),'项目覆盖 '+rev.count+'/'+rev.total+' · 完成 '+pct(monthEligible()&&rev.complete?ratio(rev.value,tRev):null)+' · 应到 '+pct(timeP())],
  [ord.complete?'MTD 订单':'已知 MTD 订单小计',fmt(ord.value,'ord'),'项目覆盖 '+ord.count+'/'+ord.total+' · 目标 '+fmt(tOrd,'ord')+' 单'],
  ['累计毛利润（预估）',fmt(profit.profit,'prof'),'实绩覆盖 '+profit.profitCount+'/'+scoped.length+' 款',fmt(profit.targetProfit,'prof')],
  ['累计利润率（预估）',fmt(profit.margin,'mar'),'同口径覆盖 '+profit.marginCount+'/'+scoped.length+' 款',fmt(profit.targetMargin,'mar')]
 ].map(([label,value,note,target])=>'<div class="kp"><div class="l">'+esc(label)+'</div><div class="n">'+esc(value)+'</div>'+
  (target===undefined?'':'<div class="s">月目标 <strong>'+esc(target)+'</strong></div>')+
  '<div class="s">'+esc(note)+'</div></div>').join('');
 const groupCards=$('groupCards');
 const focusedGroup=groupCards.contains(document.activeElement)?document.activeElement.dataset.g:null;
 groupCards.innerHTML=config.overview.groups.map(g=>{
  const ps=all.filter(x=>x.group===g.key),known=subtotal(ps.map(x=>x.month.values.rev)),a=known.complete?known.value:null,t=sum(ps.map(x=>x.targets.rev)),p=known.complete?sum(ps.map(x=>x.forecast.rev)):null,pc=monthEligible()?ratio(a,t):null,delta=N(pc)?pc-timeP():null;
  return '<div class="gc'+(group===g.key?' on':'')+'" data-g="'+esc(g.key)+'" role="button" aria-pressed="'+(group===g.key)+'" tabindex="0"><div class="gh"><span class="gn">'+esc(g.key)+'</span><span class="gl">组长 '+esc(g.leader)+' · '+ps.length+' 款</span></div><div class="pct">'+pct(pc)+'</div><div class="vs '+(N(delta)?delta>=0?'ahead':'behind':'flat')+'">'+(N(delta)?(delta>=0?'超前 ':'落后 ')+Math.abs(delta).toFixed(1)+'p（应到 '+pct(timeP())+'）':'数据不足，未评估')+'</div><div class="sub">'+(known.complete?'MTD ':'已知 MTD 小计 ')+fmt(known.value)+' · 项目覆盖 '+known.count+'/'+known.total+' · 目标 '+fmt(t)+' · 月末线性预测 '+(known.complete?fmt(p):'未评估')+'</div><div class="ringwrap"><i style="flex:'+Math.min(pc||0,100)+';background:linear-gradient(90deg,#2f9e7d,#3bb38d)"></i><i style="flex:'+Math.max(0,Math.min(ratio(p,t)||0,100)-Math.min(pc||0,100))+';background:#cdd8e0"></i></div></div>';
 }).join('');
 if(focusedGroup)Array.from(groupCards.children).find(card=>card.dataset.g===focusedGroup)?.focus({preventScroll:true});
 const selected=scoped.slice().sort((a,b)=>(b.targets[metric]||0)-(a.targets[metric]||0));
 $('rows').innerHTML=selected.map((p,i)=>{const original=config.overview.games.find(g=>g.profile===p.profile),a=p.month.values[metric],t=p.targets[metric],pc=monthEligible()?ratio(a,t):null,delta=N(pc)?pc-timeP():null;return '<tr class="clickable" data-file="'+esc(original.file)+'" tabindex="0"><td><span class="rank'+(i<3?' top':'')+'">'+(i+1)+'</span><span class="gname">'+esc(p.name)+' <span class="tag '+esc(original.tier==='长尾'?'long':original.tier)+'">'+esc(original.tier)+'</span></span><div class="gmeta">'+esc(p.group+' · '+p.owner+' · '+original.regime)+'</div></td><td class="barcell">'+bar(a,t,p.forecast[metric])+'</td><td class="num"><span class="badge '+badges(pc,timeP())+'">'+pct(pc)+'</span></td><td class="num nums"><div class="act">'+fmt(a,metric)+'</div><div class="tgt">目标 '+fmt(t,metric)+'</div></td><td class="num nums"><div class="gap '+(N(delta)?delta>=0?'ahead':'behind':'flat')+'">'+(N(delta)?(delta>=0?'超前 ':'落后 ')+Math.abs(delta).toFixed(1)+'p':'未评估')+'</div><div class="tgt">预测达成 '+pct(monthEligible()?ratio(p.forecast[metric],t):null)+'</div></td></tr>';}).join('');
 const showOther=includeOther(metric);
 if(showOther)$('rows').insertAdjacentHTML('beforeend','<tr><td><span class="gname">其他游戏</span><div class="gmeta">未单列游戏 · 计入全盘完成额</div></td><td class="barcell">无单独目标</td><td class="num">—</td><td class="num nums"><div class="act">'+fmt(other[metric],metric)+'</div></td><td class="num nums">'+(N(other[metric])?'—':'待核对')+'</td></tr>');
 const known=total(selected,metric,showOther),a=known.complete?known.value:null,t=sum(selected.map(x=>x.targets[metric])),p=known.complete?sum([...selected.map(x=>x.forecast[metric]),...(showOther?[data.period.observed>0?other[metric]/data.period.observed*data.period.month_days:null]:[])]):null;
 $('footrow').innerHTML='<td>'+esc(group==='ALL'?(showOther?'全盘（含其他游戏）':'单列项目') :group)+(known.complete?' 合计':' 已知小计')+' · 项目覆盖 '+known.count+'/'+known.total+'</td><td>'+bar(a,t,p)+'</td><td class="num">'+pct(monthEligible()?ratio(a,t):null)+'</td><td class="num nums"><div class="act">'+fmt(known.value,metric)+'</div><div class="tgt">目标 '+fmt(t,metric)+'</div></td><td class="num nums">月末线性预测 '+(known.complete?fmt(p,metric):'未评估')+'</td>';
 for(const [kind,id] of [['good','hbGood'],['bad','hbBad']]){const ps=all.filter(x=>health(x,timeP())===kind);$(id).innerHTML=ps.length?ps.map(p=>'<div class="item"><div><span class="nm">'+esc(p.name)+'</span> <span class="ow">'+esc(p.owner)+'</span><div class="ow">完成率 '+pct(ratio(p.month.values.rev,p.targets.rev))+' · 月末线性预测 '+fmt(p.forecast.rev)+'</div></div><span class="vl">'+pct(ratio(p.month.values.rev,p.targets.rev)-timeP())+'</span></div>').join(''):'<div class="empty">当前没有满足该进度条件的已读取项目；缺失项目不算健康。</div>';}
 $('dataNote').textContent='数据截至 '+data.period.end+' · 全站营收可用 '+complete+'/'+all.length+' · 灰色为线性预测，非承诺';
 platformChart();$('foot').textContent=data.profitPolicy+'。正式目标沿用 '+data.targetPeriod+' DY 基线；逐日快照与最新区间统计可能有时间水位差异。';
 $('grpTab').querySelectorAll('button').forEach(b=>{
  const checked=b.dataset.g===group;
  b.classList.toggle('on',checked);
  b.setAttribute('aria-pressed',checked);
 });
}
function platformChart(){const ds=data.platformHistory||[];const valid=ds.filter(x=>N(x.rev));if(!valid.length){$('chartBox').innerHTML='<div class="fs-missing">半年真实营收尚未完整读取；没有使用参考包的旧数值。</div>';return;}const W=1200,H=230,pl=58,pr=58,pt=20,pb=34,n=ds.length,max=Math.max(...valid.map(x=>x.rev),1)*1.12,gap=(W-pl-pr)/n,bw=gap*.56,Y=v=>H-pb-(H-pt-pb)*v/max;let svg='<svg viewBox="0 0 '+W+' '+H+'" preserveAspectRatio="none" aria-label="全部网站近半年营收">';for(let g=0;g<=4;g++)svg+='<line x1="'+pl+'" y1="'+Y(max*g/4)+'" x2="'+(W-pr)+'" y2="'+Y(max*g/4)+'" stroke="#eef2f6"/><text x="'+(pl-8)+'" y="'+(Y(max*g/4)+4)+'" text-anchor="end" font-size="11" fill="#9aa6b8">$'+Math.round(max*g/4000)+'k</text>';ds.forEach((d,i)=>{const x=pl+gap*i+(gap-bw)/2;if(N(d.rev))svg+='<rect x="'+x+'" y="'+Y(d.rev)+'" width="'+bw+'" height="'+(H-pb-Y(d.rev))+'" rx="4" fill="'+(d.mtd?'#9fc8c3':'#1f6f73')+'"><title>'+esc(d.start+' 至 '+d.end+'：'+fmt(d.rev))+'</title></rect><text x="'+(x+bw/2)+'" y="'+(Y(d.rev)-6)+'" text-anchor="middle" font-size="11">'+esc(fmt(d.rev))+'</text>';svg+='<text x="'+(x+bw/2)+'" y="'+(H-pb+18)+'" text-anchor="middle" font-size="11" fill="#74819a">'+esc(d.lab)+(d.mtd?'*':'')+(N(d.rev)?'':' 待读取')+'</text>';});const margins=ds.map(d=>ratio(d.prof,d.rev)),known=margins.filter(N),upper=Math.max(50,...known,1),lower=Math.min(0,...known),MY=v=>H-pb-(H-pt-pb)*(v-lower)/(upper-lower);let previous=null;
 ds.forEach((d,i)=>{const value=margins[i],x=pl+gap*(i+.5);if(N(value)){const y=MY(value);if(previous)svg+='<line x1="'+previous.x+'" y1="'+previous.y+'" x2="'+x+'" y2="'+y+'" stroke="#cf8a2e" stroke-width="2.5"/>';svg+='<circle cx="'+x+'" cy="'+y+'" r="4" fill="#cf8a2e"><title>'+esc(d.lab+'参考利润率 '+pct(value))+'</title></circle>';previous={x,y};}else previous=null;});
 if(known.length)for(const fraction of [0,.5,1]){const v=lower+(upper-lower)*fraction;svg+='<text x="'+(W-pr+8)+'" y="'+(MY(v)+4)+'" font-size="11" fill="#cf8a2e">'+v.toFixed(0)+'%</text>';}
 $('chartBox').innerHTML=svg+'</svg><div class="fs-source-note">Admin 全站营收；金色线为 Order 参考利润率推算，非实结；* 为本月截至昨日。缺失月份留空并断线，不以 0 补齐。</div>';}
function game(){
 const p=project(profile),m=targetModel(profile);if(!p||!m)throw Error('该项目未包含在本次每日结果中');const a=p.month.values,tp=timeP();
 const pace=(l,n,s)=>'<div class="pace"><div class="l">'+esc(l)+'</div><div class="n">'+esc(n)+'</div><div class="s">'+esc(s)+'</div></div>';
 $('hero').innerHTML='<div class="hgrid"></div><div class="in"><div class="kick">'+esc(m.kick)+'</div><h1>'+esc(m.name)+'</h1><div class="who">负责人 <b>'+esc(m.owner)+'</b> · '+esc(m.grp)+' · 数据截至 <b>'+esc(data.period.end)+'</b>（完整日）</div><div class="hero-tags"><span class="htag flat">'+esc(m.grp)+'</span><span class="htag warn">MTD 营收 '+fmt(a.rev)+'</span><span class="htag good">客单价 '+fmt(a.aov,'aov')+'</span></div></div><div class="pace-row">'+pace(data.targetPeriod+' 营收 MTD',fmt(a.rev),fmt(a.ord,'ord')+' 单 · '+data.period.observed+' 个完整日')+pace('月度营收目标',fmt(p.targets.rev),'完成 '+pct(monthEligible()?ratio(a.rev,p.targets.rev):null))+pace('月预估利润目标',fmt(p.targets.prof),'参考利润率目标 '+esc(m.l2.find(t=>t.id==='mar')?.sourceValue||'未设置'))+pace('当前日均水位',fmt(data.period.observed&&N(a.rev)?a.rev/data.period.observed:null),'按已过完整日计算')+'</div>';
 $('ovSub').textContent='完整日统计截至 '+data.period.end+'，时间进度 '+pct(tp)+'（'+data.period.observed+'/'+data.period.month_days+' 天）。';
 $('ovGrid').innerHTML=[['时间进度',tp,'#76839a'],['营收完成',monthEligible()?ratio(a.rev,p.targets.rev):null,'#1f6f73'],['订单完成',monthEligible()?ratio(a.ord,p.targets.ord):null,'#2f9e7d'],['利润完成',monthEligible()?ratio(a.prof,p.targets.prof):null,'#cf8a2e']].map(x=>'<div class="ov"><div class="lab">'+x[0]+'</div><div class="v">'+pct(x[1])+'</div><div class="ring"><div class="rt"><i style="width:'+Math.max(0,Math.min(x[1]||0,100))+'%;background:'+x[2]+'"></i></div><div class="pc" style="color:'+x[2]+'">'+pct(x[1])+'</div></div><div style="margin-top:9px">'+(x[0]==='时间进度'?'目标周期 '+data.targetPeriod:N(x[1])&&N(tp)?(x[1]>=tp?'超前 ':'落后 ')+Math.abs(x[1]-tp).toFixed(1)+'p':'未评估')+'</div></div>').join('');
 function card(t,secondary){const value=a[t.id],pc=secondary?ratio(value,t.val):monthEligible()?ratio(value,t.val):null,cl=!N(pc)?'flat':pc>=100?'good':pc>=92?'warn':'risk';let extra='';if(secondary){const prev=p.previousWeek.values[t.id];extra='<div class="actloop"><button type="button" class="actloop-tg" data-aid="'+esc(t.id)+'">📋 行动闭环 <span class="caret">▾</span></button><div class="actloop-body"><div class="actrow"><span class="alab">上周结果</span><span>'+fmt(prev,t.id)+'</span></div><div class="actrow"><span class="alab">建议与动作</span><span>'+esc(projectAdvice(p.profile,t.id))+'</span></div></div></div>';}
 return '<div class="kpi kpi2 '+cl+'"><div class="ktop"><span class="klab">'+esc(t.lab)+(secondary?' <span style="font-size:10.5px;color:#1f6f73">'+esc(t.grp)+'</span>':'')+'</span><span class="kbadge">'+pct(pc)+'</span></div><div class="kactual">'+fmt(value,t.id)+'<span class="ku"> '+(secondary?'参考实际':'实际')+'</span></div><div class="ktrack"><i style="width:'+Math.max(0,Math.min(pc||0,100))+'%;background:'+({good:'#2f9e7d',warn:'#cf8a2e',risk:'#c0563f',flat:'#c3ccd6'}[cl])+'"></i></div><div class="kfoot"><span>目标</span><b>'+(t.sourceValue!=null?esc(t.sourceValue):fmt(t.val,t.id))+'</b></div><div class="fs-source-note">'+esc(metricNote(p,t.id))+'</div>'+extra+'</div>';}
 $('l1Grid').innerHTML=m.l1.map(t=>card(t,false)).join('');$('l2Grid').innerHTML=m.l2.map(t=>card(t,true)).join('');
 $('wkBody').innerHTML=p.weeks.map(w=>'<tr><td><b>'+esc(w.lab)+'</b></td><td class="wknote">'+esc(w.note)+'<br>'+esc(w.basis||'尚未进入该周')+'</td><td class="r">'+fmt(w.rev)+'</td><td class="r">'+fmt(w.actRev)+' <span class="wknote">('+w.days+'天)</span></td><td><div class="tk"><i style="width:'+Math.max(0,Math.min(ratio(w.actRev,w.rev)||0,100))+'%;background:#1f6f73"></i></div>'+pct(ratio(w.actRev,w.rev))+'</td><td class="r">'+fmt(w.ord,'ord')+'</td><td class="r">'+fmt(w.actOrd,'ord')+'</td></tr>').join('');dailyChart(p.daily);
 const pa=activeAdvice()?.projects?.find(x=>x.profile===p.profile);$('lawList').innerHTML=pa?'<li><span class="ic" style="background:#1f6f73">◎</span><b>Hermes 当日经营判断</b><div class="cap">'+esc(pa.summary)+'</div></li>':'<li>当日 Hermes 分析尚未就绪或已过期。没有套用参考包的历史结论。</li>';
 $('rhythmList').innerHTML=m.rhythms.map(x=>'<li><span class="ic" style="background:#b07a24">⚡</span><b>'+esc(x.d)+'</b> '+esc(x.e)+' <span class="event-tag">原目标规划假设，非已核实实时情报</span></li>').join('');$('footSrc').textContent=data.profitPolicy+' · 快照 '+data.snapshotId+' · 生成 '+data.generatedAt;
}
function dailyChart(ds){const el=$('dailyChart'),W=820,H=270,pl=48,pr=12,pt=16,pb=34,ih=H-pt-pb;if(!ds?.length){el.innerHTML='<div class="fs-missing">逐日真实数据尚未读取，原样例已移除。</div>';return;}const max=Math.max(...ds.filter(d=>N(d.rev)).map(d=>d.rev),1),bw=(W-pl-pr)/ds.length;let s='<svg id="dailySvg" width="'+W+'" height="'+H+'" viewBox="0 0 '+W+' '+H+'">';for(const g of [0,.25,.5,.75,1])s+='<line x1="'+pl+'" y1="'+(pt+ih*(1-g))+'" x2="'+(W-pr)+'" y2="'+(pt+ih*(1-g))+'" stroke="#eef2f5"/><text x="'+(pl-6)+'" y="'+(pt+ih*(1-g)+4)+'" text-anchor="end" font-size="10" fill="#9aa6b8">'+Math.round(max*g/1000)+'k</text>';ds.forEach((d,i)=>{const x=pl+i*bw;if(d.w>=5)s+='<rect x="'+x+'" y="'+pt+'" width="'+bw+'" height="'+ih+'" fill="#f1edf8"/>';if(N(d.rev)){const h=d.rev/max*ih;s+='<rect class="bar" data-i="'+i+'" x="'+(x+bw*.18)+'" y="'+(pt+ih-h)+'" width="'+bw*.64+'" height="'+h+'" rx="2" fill="'+(d.w>=5?'#9b86cf':'#1f6f73')+'"><title>'+esc(d.d+' · 营收 '+fmt(d.rev)+' · 订单 '+fmt(d.ord,'ord'))+'</title></rect>';}else s+='<text x="'+(x+bw/2)+'" y="'+(pt+ih-5)+'" text-anchor="middle" font-size="9" fill="#9aa6b8">缺</text>';if(i%3===0)s+='<text x="'+(x+bw/2)+'" y="'+(H-12)+'" text-anchor="middle" font-size="9.5" fill="#9aa6b8">'+esc(d.d.slice(5))+'</text>';});el.innerHTML=s+'</svg><div class="fs-source-note">逐日 Admin 全站数据；缺失日期留空，未以 0 替代。悬停柱形查看日期、营收和订单。</div>';}
function activeAdvice(){return data&&adviceValid(data.analysis,data)?data.analysis:null;}
function projectAdvice(key,metric){const a=activeAdvice();if(!a)return '当日分析未就绪；不使用过期建议。';const p=a.projects?.find(x=>x.profile===key);return p?.actions?.find(x=>!metric||x.metric===metric)?.action||p?.summary||'当日未给出该指标的专项建议。';}
function renderAI(){const a=activeAdvice();aiBody.innerHTML='<h2>Hermes · 当日经营分析</h2><div class="ai-meta">事实截至 '+esc(data.period.end)+' · 生成 '+esc(data.analysis?.generatedAt||'尚未生成')+' · '+(a?'今日有效，至 '+esc(a.validUntil):'当前无有效当日结论')+'</div>'+(a?'<p class="ai-summary">'+esc(a.summary).split(/\n\s*\n/).join('</p><p class="ai-summary">')+'</p><div class="ai-grid">'+(a.actions||[]).map(x=>'<article class="ai-action"><h3>'+esc(x.priority||'建议')+' · '+esc(x.title||x.project||'经营动作')+'</h3><p>'+esc(x.action)+'</p><p>责任对象：'+esc(x.owner||'项目负责人')+'</p><p>验证条件：'+esc(x.check||x.successCriteria||'需结合执行结果复查')+'</p></article>').join('')+'</div><details><summary>证据范围与限制</summary><ul>'+(a.limitations||[]).map(x=>'<li>'+esc(x)+'</li>').join('')+'</ul></details>':'<p class="ai-summary">'+esc(data.analysis?.status==='needs_review'?'Hermes 已返回，但建议未通过完整性检查，暂不作为当日决策。':data.analysis?.status==='expired'?'昨日建议已过期，等待今日分析。':'服务器夜间汇总昨日数据后只提交一次 Hermes；当前尚未生成可用结果。')+' 页面刷新只检查结果，不重复调用模型。</p>');}
function render(){if(!data||!config)return;if(view==='overview')overview();else if(view==='game')game();else if(view==='sandbox')renderSandbox();renderAI();clearTimeout(expiryTimer);const expiry=Date.parse(data.validUntil);if(Number.isFinite(expiry)&&expiry>Date.now())expiryTimer=setTimeout(()=>{render();note('当日建议已到期，等待新业务日的数据与分析。',true);},Math.min(expiry-Date.now()+20,2147483647));}
function renderSandbox(){
 if(sandboxVersion===data.snapshotId)return;
 sandbox?.destroy();const p=JSON.parse(JSON.stringify(config.sandbox));p.period=data.targetPeriod;p.targetVersion=data.targetVersion;p.snapshotId=data.snapshotId;
 p.games=p.games.map(g=>{const x=project(g.profile);return {...g,act:x?.month.values||{rev:null,ord:null,prof:null},proj:x?.forecast||{rev:null,ord:null,prof:null},aov:x?.month.values.aov??null,mar:x?.month.values.mar??null};});
 sandbox=window.createManagementSandbox(p,identity);sandboxVersion=data.snapshotId;
}

function canonical(v){return Array.isArray(v)?v.map(canonical):v&&typeof v==='object'?Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])])):v;}
async function targetHash(value){const digest=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(canonical(value))));return Array.from(new Uint8Array(digest),x=>x.toString(16).padStart(2,'0')).join('');}
async function readArchive(period,signal){
 try{
  const response=await read('monthly-reviews/'+period+'.json',signal);
  return await response.json();
 }catch(error){
  if(error.status!==404)throw error;
  const response=await read(periodLink('config/api/targets',period),signal);
  return {config:await response.json(),facts:null};
 }
}
async function refresh(){
 if(view!=='sandbox'&&today().slice(0,7)!==openedMonth){location.reload();return;}
 const token=++generation;controller?.abort();controller=new AbortController();
 const signal=controller.signal;status.querySelector('button').disabled=true;
 try{
  if(archive&&(!monthRange(requested)||requested>=today().slice(0,7)))throw Error('请选择已经结束的经营月份。');
  await verify(signal);
  if(archive){
   const bundle=await readArchive(requested,signal);
   const result=await reviewBundle(bundle,requested,targetHash);
   if(token!==generation||signal.aborted)return;
   review.innerHTML=reviewContent(result.config,result.facts,requested,view==='game'?profile:null);
   note(result.status,!result.facts);
   return;
  }
  const r=await read(periodLink('config/api/view',view==='sandbox'?requested:openedMonth),signal);
  const bundle=await r.json();
  if(token!==generation||signal.aborted)return;
  const next=bundle.facts;
  if(!validSnapshot(next))throw Error('每日数据版本尚未就绪，等待服务器生成。');
  if(view!=='sandbox'&&!matchesCurrentPeriod(bundle,openedMonth)){
   data=null;config=null;configHash=null;clearViews();
   throw Error(openedMonth+' 的目标或当月实绩尚未就绪，可进入上月复盘。');
  }
  const matched=await ensureTargetVersion(config,configHash,next.targetVersion,async()=>bundle.config,targetHash);
  if(token!==generation||signal.aborted)return;
  config=matched.config;configHash=matched.hash;data=next;render();
  note('数据截至 '+data.period.end+' · 生成 '+data.generatedAt+' · '+(data.businessDate===today()?'今日版本':'历史版本，等待今日更新')+' · 全部网站 · '+(data.status==='available'?'数据已就绪':'部分来源待更新，保留同期间上次值'),data.businessDate!==today());
 }catch(e){
  if(token!==generation||e.name==='AbortError')return;
  if(!archive&&view!=='sandbox'&&e.status===404){data=null;config=null;configHash=null;clearViews();}
  if(archive)review.replaceChildren();
  else if(data)render();
  else aiBody.innerHTML='<h2>Hermes · 当日经营分析</h2><p>等待同一批真实数据与分析结果，不显示参考包旧数值。</p>';
  note(view!=='sandbox'&&e.status===404?(archive?requested:openedMonth)+' 尚无已发布的月度目标。'+(archive?'':'可进入上月复盘。'):e.message,true);
 }finally{if(token===generation)status.querySelector('button').disabled=false;}
}
status.querySelector('button').onclick=refresh;
root.addEventListener('click',e=>{const b=e.target.closest('#seg button');if(b){metric=b.dataset.k;root.querySelectorAll('#seg button').forEach(x=>x.classList.toggle('on',x===b));if(data)overview();return;}const g=e.target.closest('#grpTab button,.gc[data-g]');if(g){group=g.dataset.g===group?'ALL':g.dataset.g;if(data)overview();return;}const row=e.target.closest('#rows tr[data-file]');if(row&&/^(?:[a-z0-9_]+\.html|game\.html\?game=[A-Z][A-Z0-9_]{1,79})$/.test(row.dataset.file)){location.href=row.dataset.file;return;}const act=e.target.closest('.actloop-tg');if(act)act.parentElement.classList.toggle('on');});
root.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.matches('.gc[data-g],#rows tr[data-file]')){e.preventDefault();e.target.click();}});
addEventListener('visibilitychange',()=>{if(!document.hidden){if(data)render();refresh();}});
function start(){refresh();clearInterval(timer);if(!archive)timer=setInterval(()=>{if(!document.hidden)refresh();},60000);}
start();addEventListener('pagehide',()=>{generation++;controller?.abort();clearInterval(timer);clearTimeout(expiryTimer);});addEventListener('pageshow',e=>{if(e.persisted)start();});
})();
