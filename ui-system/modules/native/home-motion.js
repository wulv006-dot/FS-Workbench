/* Only mounted by the verified home shell. The shell still owns identity and refresh. */
function mountMotionHome({signal, policy, mainSite, LiveSummary, halt}) {
  const root = document.querySelector('#fs-overview');
  if (!root || signal.aborted) return;
  const $ = selector => root.querySelector(selector);
  const dom = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const fmt = (v, symbol='', suffix='', digits=2) => Number.isFinite(v)
    ? symbol + v.toLocaleString('en-US',{minimumFractionDigits:digits,maximumFractionDigits:digits}) + suffix : '—';
  const template = root.innerHTML;
  root.hidden = false;
  let selection = 'today', generation = 0, fetchRange, summary, goalController, goalKey, copyTimer, copyEpoch = 0;
  let issueMap = new Map(), copyText = '';
  const copy = $('.copy');
  const report = (part, message='') => {
    if (message) issueMap.set(part,message); else issueMap.delete(part);
    const messages = [...issueMap.values()];
    $('[data-attention]').replaceChildren(...(messages.length ? messages : ['已读取的来源没有待核提示。']).map(m=>dom('li',m)));
  };
  const metricSpecs = [
    ['预估利润','estimatedProfitUsd','$','',2],['主站销售额','revenueUsd','$','',2],
    ['参考利润率','profitMarginPct','','%',2],['主站订单数','orders','','',0]
  ];
  const cards = metricSpecs.map(([label]) => {
    const box = dom('article',null,'metric'), val = dom('strong'), note = dom('small');
    box.append(dom('h3',label),val,note); $('.metrics').append(box);
    return {value:FSMotion.Odo(val),note};
  });
  const chart = homeMotionChart(root,signal);
  const goalNumber = FSMotion.Odo($('[data-goal-percent]')), actualNumber = FSMotion.Odo($('[data-goal-actual]'));
  const ring = new FSMotion.Sp(0,v=>$('.arc').style.strokeDashoffset = 100-Math.max(0,Math.min(100,v)),
    {k:100,c:19,precision:0.005});
  function projection(range) {
    const now = new Date(), day = policy.day(now.getTime()), month = day.slice(0,7);
    const dates = range==='week' ? policy.selection('7',null,null,null,day)
      : {start:range==='month'?month+'-01':day,end:day,grain:'day'};
    const hour = new Date(now.getTime()+8*3600000).toISOString().slice(11,13);
    const fc = range==='today' ? {start:day+' 00:00',end:day+' '+hour+':00',grain:'hour'} : dates;
    return {dates,fc,day,month,period:dates.start===dates.end ? day : dates.start+' 至 '+dates.end};
  }
  async function read(path, requestSignal) {
    const r = await fetch(path,{method:'GET',credentials:'same-origin',cache:'no-store',redirect:'error',
      signal:AbortSignal.any([requestSignal,AbortSignal.timeout(65000)])});
    if (r.status===401) {halt(401);throw Error('登录已失效');}
    if (r.status===403) throw Object.assign(Error('当前账号无此来源权限'),{status:403});
    if (!r.ok && r.status!==429) throw Error('读取失败（HTTP '+r.status+'）');
    return r;
  }
  function pause(ms,s) {
    return new Promise((resolve,reject) => {
      s.throwIfAborted();
      const abort = () => {clearTimeout(id);reject(s.reason);};
      const id = setTimeout(()=>{s.removeEventListener('abort',abort);resolve();},ms);
      s.addEventListener('abort',abort,{once:true});
    });
  }
  async function readRange(query, s) {
    const path = '/dashboard/fs-home/range.json?'+new URLSearchParams(query);
    const deadline = Date.now()+920000;
    while (Date.now()<deadline) {
      const r = await read(path,s), d = await r.json();
      if (r.status===202 || r.status===429) {await pause(Math.max(3,Math.min(30,Number(d.retryAfter)||3))*1000,s);continue;}
      return d;
    }
    throw Error('区间明细读取超时');
  }
  async function detail(dates, platform, s) {
    const query = {mode:'fc-detail',profile:'FC27',...dates,platform,site_group:'all',customer:'all',product:'all',bucket:'all',pool:'paid'};
    const d = await readRange(query,s);
    const keys = ['start','end','platform','site_group','customer','product','bucket','pool','grain'];
    if (d.contractId!=='fc27-detail-analytics-v1' || !d.snapshot_id ||
        d.fc_dashboard?.contractId!=='fc-dashboard-category-v1-20261106' ||
        !keys.every(k=>(d.query?.[k]??(k==='grain'?'day':'all'))===query[k])) throw Error('返回区间或明细版本不一致');
    return d;
  }
  async function monthlyShipping(dates,s) {
    const d=await readRange({mode:'summary',profile:'FC27',...dates,profit_site:'all',profit_category:'-1'},s);
    const ship=d.profile?.shipping, period=d.profile?.supplement?.period;
    if (!['available','stale'].includes(d.status) || d.profile?.key!=='FC27' ||
        !['admin-paid-order-labelled-supplement-v2','admin-paid-order-labelled-supplement-v3-scope-repeat'].includes(d.scopeContractId) ||
        d.query?.start!==dates.start || d.query?.end!==dates.end || ship?.sourceContract!=='order-shipping-v1' ||
        ship.profileKey!=='FC27' || ship.shippingSelection?.site!=='all' || ship.shippingSelection?.cid!=='-1' ||
        ship.status!=='available' || ship.currency!=='CNY' || !period?.start || !period.end ||
        ship.period?.start!==period.start || ship.period?.end!==period.end) throw Error('全站发货毛利范围或来源待核');
    const metric=ship.metrics?.profitCny;
    return {profit:metric?.status==='available'?metric.value:null,stale:!!(ship.stale || d.stale),cutoff:period.end};
  }
  function toggle(button, panel, open) {
    button.setAttribute('aria-expanded',String(open));
    FSMotion.toggleH(panel,open);
  }
  root.querySelectorAll('.explain').forEach((b,i)=>{
    const panel = b.nextElementSibling;
    panel.id = 'home-explain-'+i;
    b.setAttribute('aria-controls',panel.id);
    b.addEventListener('click',()=>toggle(b,panel,b.getAttribute('aria-expanded')!=='true'),{signal});
  });
  const platforms=homeMotionPlatforms(root,{dom,fmt,toggle,detail,report,signal});
  let goalSummary = '';
  async function goal(p) {
    goalController?.abort();
    goalController = new AbortController();
    const s = AbortSignal.any([signal,goalController.signal]);
    const first = p.month+'-01', dates={start:first,end:p.day,grain:'day'};
    const now = Date.now(), start = Date.parse(first+'T00:00:00+08:00');
    const next = new Date(first+'T00:00:00Z'); next.setUTCMonth(next.getUTCMonth()+1);
    const elapsed = (now-start)/(next.getTime()-28800000-start);
    const tick = $('.tick'); tick.removeAttribute('hidden');tick.style.transform='rotate('+360*elapsed+'deg)';
    $('[data-goal-time]').textContent='时间进度 '+fmt(elapsed*100,'','%',1);
    function missing() {goalNumber.set('—',true);actualNumber.set('—',true);ring.jump(0);$('.arc').style.visibility='hidden';goalSummary='';}
    missing();
    $('[data-goal-target]').textContent='正在读取 '+p.month+' 目标';
    $('[data-goal-status]').textContent='正在核对累计发货毛利…';
    const configPromise = read('/dashboard/management/config/api/targets?period='+p.month,s).then(r=>r.json());
    const [config, result] = await Promise.allSettled([configPromise, monthlyShipping(dates,s)]);
    if (s.aborted) return;
    const cfg=config.value;
    const targets=cfg?.models?.FC27?.l1?.filter(t=>t.id==='prof') || [];
    const target=cfg?.period===p.month && targets.length===1 && !targets[0].sourceValue ? targets[0].val : null;
    $('[data-goal-target]').textContent=Number.isFinite(target) && target>0 ? '目标 '+fmt(target,'$') : '当月目标缺失';
    const data=result.value, total=data?.profit;
    actualNumber.set(fmt(total,'¥'));
    // December's approved FC27 assessment uses 6.7 CNY/USD. Future periods need their own approved rate.
    const fx=p.month==='2026-12'?6.7:null;
    const reason=[config.reason?.message,result.reason?.message,!fx?'当月换算汇率待确认':'',
      !(Number.isFinite(target)&&target>0)?'当月目标尚未核实':'',!Number.isFinite(total)?'累计发货毛利缺失':''].filter(Boolean);
    if (!reason.length) {
      const pct=total/(target*fx)*100;
      $('.arc').style.visibility='visible';ring.to(pct);goalNumber.set(fmt(pct,'','%',1));
      goalSummary=p.month+' FC27 全站发货毛利 '+fmt(total,'¥')+'，目标完成 '+fmt(pct,'','%',1);
    }
    const state = data?.stale?'过期快照':'';
    const msg=reason.join('，') || ('截至 '+data.cutoff+'，按 '+fx+' 元人民币兑 1 美元');
    $('[data-goal-status]').textContent=[msg,state].filter(Boolean).join('，');
    report('goal',reason.length||state?'月度目标：'+[msg,state].filter(Boolean).join('，'):'');
  }
  function showMetrics(metrics, period, note, warn='') {
    const summaryLines=[];
    metricSpecs.forEach(([label,key,symbol,suffix,digits],i)=>{
      const item=metrics?.[key], value=fmt(item?.value,symbol,suffix,digits);
      cards[i].value.set(value);
      cards[i].note.textContent=item?.value!=null ? [item.source,item.stale?'已过期':(key==='profitMarginPct'?item.scope:'')].filter(Boolean).join('，') : fsMetricText(item,()=> '—');
      summaryLines.push(label+' '+value);
    });
    const count=metricSpecs.filter(x=>Number.isFinite(metrics?.[x[1]]?.value)).length;
    copyText=count ? period+'，'+summaryLines.join('，')+'。'+note : '';
    copy.disabled=!count;
    $('[data-period]').textContent=period+' 北京时间，'+note;
    report('metrics',[count<4?'经营指标可用 '+count+'/4':'',warn].filter(Boolean).join('，'));
  }
  function showDetail(d, p, s) {
    const fc=d.fc_dashboard, rows=fc.trend || [];
    const points=rows.map(row=>({date:row.date,value:Number.isFinite(row.gross_profit_cny)?row.gross_profit_cny:null}));
    chart(points);
    const n=points.filter(row=>row.value!==null).length;
    const coverage=fc.coverage || {};
    const caveats=[d.stale?'已过期':'',d.refreshing?'缓存更新中':'',coverage.status && coverage.status!=='available'?'发货覆盖 '+coverage.status:'',
      coverage.reconciliation_status==='mismatch'?'发货对账不一致':'', d.coverage?.missing_days?.length?'缺失 '+d.coverage.missing_days.join('、'):''].filter(Boolean);
    const countText='毛利有值 '+n+'/'+points.length+' 个时点';
    $('[data-chart-status]').textContent=[countText,...caveats].join('，');
    report('chart',!n||n!==points.length||caveats.length?[countText,...caveats].join('，'):'');
    platforms.show(d,p,s);
  }
  function load(key) {
    selection=key; const p=projection(key), token=++generation;
    fetchRange?.abort();summary?.stop();
    fetchRange=new AbortController();
    const s=AbortSignal.any([signal,fetchRange.signal]);
    copyEpoch++;clearTimeout(copyTimer);copy.textContent='复制摘要';delete copy.dataset.state;copy.disabled=true;copyText='';
    const current=()=>!s.aborted && token===generation;
    // While waiting, the old figures retain their own dates. Copy is enabled only for fresh selection.
    const previous=$('[data-period]').dataset.period;
    $('[data-period]').textContent='正在读取 '+p.period+(previous?'，指标仍为 '+previous:'');
    const oldChart=$('[data-chart-period]').textContent, oldPlatform=$('[data-platform-period]').textContent;
    $('[data-chart-status]').textContent='正在读取 '+p.period;
    $('[data-platform-status]').textContent='正在读取 '+p.period;
    $('[data-platform-rows]').inert=true;
    report('metrics','正在核对所选区间');report('chart','正在核对走势');report('platform','正在核对平台明细');
    const accept=(m,note,warn='')=>{
      if (!current()) return;
      $('[data-period]').dataset.period=p.period;
      showMetrics(m,p.period,note,warn);
    };
    if (key==='today') {
      read('/dashboard/fs-home/today.json',s).then(r=>r.json()).then(d=>{
        if (d.date!==p.day || d.currency!=='USD' || d.metricScope!=='ALL_WEBSITES' || d.timezone!=='Asia/Shanghai' ||
            !['available','partial','stale'].includes(d.status) || d.period?.start?.slice(0,10)!==p.day ||
            d.period?.end?.slice(0,10)!==p.day) throw Error('今日快照的日期或口径不匹配');
        const matches=source=>source?.period?.start===d.period.start && source?.period?.end===d.period.end;
        const m=mainSite({supplement:matches(d.supplement)?d.supplement:null,primary:matches(d.source)?d.source:null}).metrics;
        accept(m,'今日快照截至 '+d.period.end+(d.stale?'，已过期':''), d.stale?'今日快照已过期':d.status==='partial'?'今日快照部分覆盖':'');
      }).catch(e=>accept(null,e.message));
    } else {
      summary=new LiveSummary(()=>({profile:'MMOEXP',...p.dates}),d=>{
        const m=mainSite(d.profile).metrics, sources=d.sources || {};
        accept(m,'Admin 主站，读取 '+(sources.Admin?.capturedAt||'时间未知')+'，Order '+fsOrderLabel(sources.Order)+(d.stale?'，已过期':''),
          d.stale?'区间快照已过期':'');
      },state=>{
        if (!current()) return;
        if (state.status===401) halt(401);
        else if (['denied','unavailable'].includes(state.phase)) accept(null,state.message);
        else if (state.phase==='stale') report('metrics',state.message);
      });
      summary.read=path=>read(path,s);summary.check();
    }
    const detailPromise=detail(p.fc,'all',s);
    detailPromise.then(d=>{
      if (!current()) return;
      $('[data-chart-period]').textContent=p.fc.start+' 至 '+p.fc.end+'，全站 CNY';
      showDetail(d,p,s);
    }).catch(e=>{
      if (!current()) return;
      chart([]);platforms.clear();
      $('[data-chart-period]').textContent=p.period;$('[data-platform-period]').textContent=p.period;
      $('[data-chart-status]').textContent=e.message;$('[data-platform-status]').textContent=e.message;
      report('chart','发货走势：'+e.message);report('platform','平台明细：'+e.message);
    });
    if (!oldChart) $('[data-chart-period]').textContent=p.period;
    if (!oldPlatform) $('[data-platform-period]').textContent=p.period;
    if (goalKey!==p.day) {goalKey=p.day;goal(p);}
  }
  FSMotion.Seg($('.fs-seg'),load,signal);
  copy.addEventListener('click',async()=>{
    const text=[copyText,goalSummary].filter(Boolean).join('。'), seq=++copyEpoch;
    if (!copyText) return;
    let ok=true;
    try {await navigator.clipboard.writeText(text);} catch {ok=false;}
    if (signal.aborted || seq!==copyEpoch) return;
    clearTimeout(copyTimer);
    FSMotion.fitWidth(copy,()=>{copy.textContent=ok?'已复制':'复制失败';copy.dataset.state=ok?'done':'error';});
    copyTimer=setTimeout(()=>FSMotion.fitWidth(copy,()=>{copy.textContent='复制摘要';delete copy.dataset.state;}),1800);
  },{signal});
  signal.addEventListener('abort',()=>{
    generation++;copyEpoch++;clearTimeout(copyTimer);fetchRange?.abort();summary?.stop();goalController?.abort();ring.stop();
    root.hidden=true;root.innerHTML=template;
  },{once:true});
  load(selection);
  return () => {goalKey=null;load(selection);};
}
