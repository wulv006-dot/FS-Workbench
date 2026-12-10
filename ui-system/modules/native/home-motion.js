// Compare both progress measures at the estimate's Beijing cutoff, including partial days.
function homeGoalProgress(month, cutoff, actualUsd, targetUsd) {
  const percent = Number.isFinite(actualUsd) && Number.isFinite(targetUsd) && targetUsd > 0
    ? actualUsd / targetUsd * 100 : null;
  const shortfallUsd = percent === null ? null : Math.max(0,targetUsd - actualUsd);
  const start = Date.parse(month + '-01T00:00:00+08:00');
  const next = new Date(month + '-01T00:00:00Z');
  next.setUTCMonth(next.getUTCMonth() + 1);
  const end = next.getTime() - 8 * 3600000;
  const at = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$/.test(cutoff)
    ? Date.parse(cutoff.replace(' ', 'T') + '+08:00') : NaN;
  const timed = at >= start && at <= end;
  const remainingDays = timed ? (end - at) / 86400000 : null;
  const timePercent = timed ? (at - start) / (end - start) * 100 : null;
  const gap = timed && percent !== null ? percent - timePercent : null;
  let dailyUsd = null;
  if (gap !== null) {
    if (shortfallUsd === 0) dailyUsd = 0;
    else if (remainingDays > 0) dailyUsd = shortfallUsd / remainingDays;
  }
  return {percent, remainingDays, timePercent, gap, shortfallUsd, dailyUsd};
}

function homeMonthlyEstimate(d, dates, mainSite) {
  if (!['available','stale'].includes(d.status) || d.profile?.key!=='FC27' ||
      !['admin-paid-order-labelled-supplement-v2','admin-paid-order-labelled-supplement-v3-scope-repeat'].includes(d.scopeContractId) ||
      d.query?.start!==dates.start || d.query?.end!==dates.end) throw Error('FC27 全部网站预计毛利润区间或来源待核');
  const {supplement:admin,primary:order}=d.profile;
  const {metrics,period}=mainSite(d.profile,true);
  const after=new Date(Date.parse(dates.end+'T00:00:00Z')+86400000).toISOString().slice(0,10);
  const inPeriod=period?.start===dates.start+' 00:00' &&
    (period.end?.slice(0,10)===dates.end || period.end===after+' 00:00');
  const sourceMatches=inPeriod && admin.filters?.pay_status===1 && admin.metrics?.revenueUsd?.unit==='USD' &&
    order?.normalisedScope==='all-websites' && order.metrics?.profitMarginPct?.unit==='percent';
  const stale=!!(d.stale || d.status==='stale' || metrics.estimatedProfitUsd.stale);
  const sales=metrics.revenueUsd.value, rate=metrics.profitMarginPct.value;
  let profit=null;
  // Match project_summary: multiply by the raw percent, divide by 100, then
  // apply ROUND_HALF_UP to the decimal string of the final binary64 result.
  if (sourceMatches && !stale && Number.isFinite(sales) && sales>=0 && sales<1e15 &&
      Number.isFinite(rate) && Math.abs(rate)<1e15) {
    const usd=sales*rate/100;
    if (Math.abs(usd)<1e15) {
      const cents=new Intl.NumberFormat('en-US',{useGrouping:false,maximumFractionDigits:2,roundingMode:'halfExpand'});
      profit=Number(cents.format(String(usd)));
    }
  }
  return {profit,stale,cutoff:inPeriod?period.end:null};
}

function homeSnapshotPath(period, part, day) {
  return '/dashboard/fs-home/range.json?'+new URLSearchParams({mode:'fc-detail',profile:'FC27',home:period,part,anchor:day});
}

function homePublished(envelope, period, part) {
  if (envelope.period!==period || envelope.part!==part) throw Error('首页快照期间不匹配');
  if (envelope.status==='not_ready') throw Error(envelope.failure?'本区间快照生成失败，尚无有效结果':
    period==='today'&&part==='detail'?'今日首份快照尚未生成，请等待后台更新':'本区间快照尚未生成');
  if (envelope.status!=='available' || !envelope.data) throw Error('首页快照不可用');
  return envelope;
}

function homeSnapshotAge(snapshot) {
  return [Number.isFinite(snapshot?.sourceAgeSeconds)?'距来源截止 '+Math.floor(snapshot.sourceAgeSeconds/60)+' 分钟':'',
    Number.isFinite(snapshot?.ageSeconds)?'快照发布于 '+Math.floor(snapshot.ageSeconds/60)+' 分钟前':''].filter(Boolean).join('，');
}

async function homeAccessError(response) {
  const body=await response.json().catch(()=>null);
  const sourceDenied=body?.status==='denied';
  const message=sourceDenied && body.reason==='order_login_lost'?'Order 来源登录已失效，需要重新登录。':'当前账号无此来源权限';
  return Object.assign(Error(message),{status:403,homeSourceDenied:sourceDenied});
}

async function homeYesterdayResponse(day, read, verify) {
  let published;
  try {
    const response=await read(homeSnapshotPath('yesterday','main',day));
    if (response.status===401) return response;
    if (response.status===403) throw await homeAccessError(response);
    if (!response.ok) throw Error('经营快照读取失败');
    published=homePublished(await response.json(),'yesterday','main');
  } catch (error) {
    if (error.name!=='AbortError' && !error.status) await verify();
    throw error;
  }
  return new Response(JSON.stringify({...published.data,stale:published.stale,
    status:published.stale?'stale':'available', expiresInSeconds:900, refreshSeconds:3600}),
    {headers:{'Content-Type':'application/json'}});
}

/* Only mounted by the verified home shell. The shell still owns identity and refresh. */
function mountMotionHome({signal, policy, mainSite, halt}) {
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
  let selection = 'today', generation = 0, fetchRange, goalController, goalKey, copyTimer, copyEpoch = 0;
  let issueMap = new Map(), copyText = '';
  const copy = $('.copy');
  const report = (part, message='') => {
    if (message) issueMap.set(part,message); else issueMap.delete(part);
    const messages = [...issueMap.values()];
    $('[data-attention]').replaceChildren(...(messages.length ? messages : ['已读取的来源没有待核提示。']).map(m=>dom('li',m)));
  };
  const metricSpecs = [
    ['主站预估利润','estimatedProfitUsd','$','',2],['主站销售额','revenueUsd','$','',2],
    ['参考利润率','profitMarginPct','','%',2],['主站订单数','orders','','',0]
  ];
  const cards = metricSpecs.map(([label,key]) => {
    const box = dom('article',null,'metric'), val = dom('strong'), note = dom('small');
    const heading = dom('h3',label);
    heading.id='home-metric-'+key;
    box.setAttribute('aria-labelledby',heading.id);
    box.append(heading,val,note); $('.metrics').append(box);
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
    return {range,dates,fc,day,month,period:dates.start===dates.end ? day : dates.start+' 至 '+dates.end};
  }
  async function read(path, requestSignal) {
    const r = await fetch(path,{method:'GET',credentials:'same-origin',cache:'no-store',redirect:'error',
      signal:AbortSignal.any([requestSignal,AbortSignal.timeout(65000)])});
    if (r.status===401) {halt(401);throw Error('登录已失效');}
    if (r.status===403) throw await homeAccessError(r);
    if (!r.ok && r.status!==429) throw Error('读取失败（HTTP '+r.status+'）');
    return r;
  }
  async function snapshot(period,part,day,s) {
    const response=await read(homeSnapshotPath(period,part,day),s);
    return homePublished(await response.json(),period,part);
  }
  // All four projections come from one atomically published document.
  const bundles=new WeakMap();
  async function detail(p, platform, s) {
    if (!bundles.has(p)) bundles.set(p,snapshot(p.range,'detail',p.day,s));
    const published=await bundles.get(p), d=published.data[platform], q=d?.query;
    const dates=p.fc, end=d?.source_period?.end;
    const sameEnd=p.range==='today' ? end?.slice(0,10)===p.day && q?.end===end.slice(0,13)+':00' : q?.end===dates.end;
    if (d?.contractId!=='fc27-detail-analytics-v1' || !d.snapshot_id || !sameEnd ||
        d.fc_dashboard?.contractId!=='fc-dashboard-category-v1-20261106' || q?.profile!=='FC27' ||
        q.start!==dates.start || q.grain!==dates.grain || q.platform!==platform ||
        q.site_group!=='all' || q.customer!=='all' || q.product!=='all' || q.bucket!=='all' || q.pool!=='paid')
      throw Error('返回区间或明细版本不一致');
    return {...d,stale:published.stale,ageSeconds:published.ageSeconds,sourceAgeSeconds:published.sourceAgeSeconds,
      publishedAt:published.publishedAt};
  }
  async function monthlyEstimate(dates,s) {
    const published=await snapshot('month','goal',dates.end,s);
    const result=homeMonthlyEstimate(published.data,dates,mainSite);
    return {...result,stale:result.stale||published.stale,ageSeconds:published.ageSeconds,sourceAgeSeconds:published.sourceAgeSeconds};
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
  const platforms=homeMotionPlatforms(root,{dom,fmt,toggle,detail,report,signal,retryDetail});
  let goalSummary = '', goalPending=false;
  function describePace({gap, dailyUsd, remainingDays, shortfallUsd}) {
    if (gap === null) return '进度判断缺失。';
    const magnitude = Math.abs(gap);
    const difference = magnitude < 1e-9 ? '与同期时间进度持平'
      : '比同期时间进度' + (gap > 0 ? '快 ' : '慢 ') +
        (magnitude < 0.05 ? '不足 0.1' : fmt(magnitude,'','',1)) + ' 个百分点';
    const days = remainingDays > 0 && remainingDays < 0.005 ? '不足 0.01' : fmt(remainingDays,'','',2);
    let need;
    if (shortfallUsd === 0) need = '已达标，每天还需 $0.00';
    else if (remainingDays === 0) need = '本月已结束，未达标';
    else need = '未达标，尚差 ' + fmt(shortfallUsd,'$') + '，平均每天还需 ' + fmt(dailyUsd,'$');
    return difference + '。剩余 ' + days + ' 天，' + need + '。';
  }
  async function goal(p, refresh) {
    if (goalKey===p.day && (goalPending || !refresh)) return;
    goalKey=p.day;goalPending=true;
    goalController?.abort();
    goalController = new AbortController();
    const s = AbortSignal.any([signal,goalController.signal]);
    const first = p.month+'-01', dates={start:first,end:p.day,grain:'day'};
    const tick = $('.tick');
    tick.setAttribute('hidden','');
    goalNumber.set('—',true);actualNumber.set('—',true);ring.jump(0);$('.arc').style.visibility='hidden';
    goalSummary=p.month+' FC27 全部网站预计毛利润（美元）及月目标正在读取';
    $('[data-goal-time]').textContent='';
    $('[data-goal-pace]').textContent='';
    $('[data-goal-target]').textContent='正在读取 '+p.month+' 目标';
    $('[data-goal-status]').textContent='正在核对全站累计预计毛利润…';
    const configPromise = read('/dashboard/management/config/api/targets?period='+p.month,s).then(r=>r.json()).then(cfg=>{
        const targets=cfg?.models?.FC27?.l1?.filter(t=>t.id==='prof') || [];
        const t=targets.length===1?targets[0]:null;
        const target=cfg?.period===p.month && t && (t.sourceValue==null || t.sourceValue==='') ? t.val : null;
        if (!s.aborted) $('[data-goal-target]').textContent=targetLabel(target);
        return target;
      });
    const estimatePromise=monthlyEstimate(dates,s).then(data=>{
      if (!s.aborted) {
        actualNumber.set(fmt(data.profit,'$'));
        $('[data-goal-status]').textContent=(data.cutoff?'北京时间截至 '+data.cutoff+'，':'')+'正在核对月目标';
      }
      return data;
    });
    function targetLabel(target) {return Number.isFinite(target) && target>0 ? '月目标 '+fmt(target,'$') : '当月目标缺失';}
    const [config, result] = await Promise.allSettled([configPromise, estimatePromise]);
    if (s.aborted) return;
    goalPending=false;
    const target=config.value, targetText=targetLabel(target);
    $('[data-goal-target]').textContent=targetText;
    const data=result.value, actualUsd=data?.profit;
    const progress=homeGoalProgress(p.month,data?.cutoff,actualUsd,target);
    const {percent,timePercent}=progress;
    const roundedPercent=fmt(percent,'','%',1);
    const completion=progress.shortfallUsd>0 && roundedPercent==='100.0%'?'<100%':roundedPercent;
    actualNumber.set(fmt(actualUsd,'$'));
    const reason=[config.reason?.message,result.reason?.message,
      data && timePercent===null?'北京时间截止待核':'',
      !(Number.isFinite(target)&&target>0)?'当月目标尚未核实':'',!Number.isFinite(actualUsd)?'累计预计毛利润缺失':''].filter(Boolean);
    if (percent!==null) {
      $('.arc').style.visibility='visible';ring.to(percent);goalNumber.set(completion);
    }
    if (timePercent!==null) {
      tick.removeAttribute('hidden');tick.style.transform='rotate('+3.6*timePercent+'deg)';
    }
    const time='时间进度 '+fmt(timePercent,'','%',1);
    $('[data-goal-time]').textContent=time;
    const pace=describePace(progress);
    $('[data-goal-pace]').textContent=pace;
    const status=[data?.cutoff?'北京时间截至 '+data.cutoff:'',
      homeSnapshotAge(data),
      ...reason,data?.stale?'过期快照':''].filter(Boolean).join('，');
    $('[data-goal-status]').textContent=status;
    goalSummary=[p.month+' FC27 全部网站预计毛利润（美元） '+fmt(actualUsd,'$'),targetText,'完成率 '+completion,
      time,pace,status].join('，');
    report('goal',reason.length||data?.stale?'月度目标：'+status:'');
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
  let sourceTimer, midnightTimer;
  function showDetail(d) {
    const fc=d.fc_dashboard, rows=fc.trend || [];
    const points=rows.map(row=>({date:row.date,value:Number.isFinite(row.gross_profit_cny)?row.gross_profit_cny:null}));
    chart(points);
    const n=points.filter(row=>row.value!==null).length;
    const coverage=fc.coverage || {};
    const coverageNote=coverage.status==='partial'?'发货数据仅部分覆盖':coverage.status && coverage.status!=='available'?'发货覆盖 '+coverage.status:'';
    const caveats=[!d.source_period?.end?'来源截止待核':'',d.stale?'已过期':'',d.refreshing?'缓存更新中':'',coverageNote,
      coverage.reconciliation_status==='mismatch'?'发货对账不一致':'', d.coverage?.missing_days?.length?'缺失 '+d.coverage.missing_days.join('、'):''].filter(Boolean);
    const countText='毛利有值 '+n+'/'+points.length+' 个时点';
    const cutoff=Date.parse((d.source_period?.end || '').replace(' ','T')+'+08:00');
    function paintStatus() {
      const now=Date.now();
      const hourly=d.query.grain==='hour';
      const tooOld=hourly && now-cutoff>90*60000;
      const age=homeSnapshotAge({sourceAgeSeconds:Math.max(0,(now-cutoff)/1000),
        ageSeconds:Math.max(0,(now-Date.parse(d.publishedAt))/1000)});
      const notes=[...caveats,...(tooOld?['数据较旧，正在更新']:[])];
      $('[data-chart-status]').textContent=[countText,age,...notes].filter(Boolean).join('，');
      report('chart',!n||n!==points.length||notes.length?[countText,...notes].join('，'):'');
      if (hourly && !tooOld && Number.isFinite(cutoff))
        sourceTimer=setTimeout(paintStatus,cutoff+90*60000+1-now);
    }
    paintStatus();
  }
  let fcJob;
  const retryFc=$('[data-retry-fc]');
  function loadFc(p, retry=false) {
    const key=JSON.stringify(p.fc);
    if (fcJob?.key===key && fcJob.pending) return;
    clearTimeout(sourceTimer);
    fcJob?.controller.abort();
    const beginReview=fcJob?.key===key && fcJob.beginPlatformReview;
    const job={key,controller:new AbortController(),pending:true};
    fcJob=job;
    const s=AbortSignal.any([signal,job.controller.signal]);
    retryFc.hidden=true;
    if (!beginReview) {
      chart([]);platforms.clear();
      $('[data-chart-period]').textContent=p.period;
      $('[data-platform-period]').textContent=p.period;
    } else {
      beginReview();
    }
    const action=retry?'正在重试':'正在读取';
    $('[data-chart-status]').textContent=beginReview?'正在复核全站发货走势，仍可查看上次读取的同区间数据。':action+'全站 FC27 发货走势，主站指标和月目标独立更新。';
    $('[data-platform-status]').textContent=beginReview?'正在复核本区间的平台明细，保留的上次读数已标为复核中。':'正在读取本区间的 FC 发货快照与平台明细。';
    report('chart','正在读取全站发货走势');report('platform','平台明细等待发货快照');
    function fail(error) {
      if (s.aborted) return;
      job.controller.abort();
      job.pending=false;job.beginPlatformReview=null;
      chart([]);platforms.clear();
      $('[data-chart-period]').textContent=p.period;
      $('[data-platform-period]').textContent=p.period;
      $('[data-chart-status]').textContent=error.message;
      $('[data-platform-status]').textContent='平台明细未取得：'+error.message;
      report('chart','发货走势：'+error.message);report('platform','平台明细：'+error.message);
      retryFc.hidden=error.status===403;
    }
    detail(p,'all',s).then(d=>{
      if (s.aborted) return;
      $('[data-chart-period]').textContent=homeSourcePeriod(d)+'，全站发货毛利（人民币）';
      showDetail(d);
      job.beginPlatformReview=platforms.show(d,p,s,fail,busy=>{job.pending=busy;});
    }).catch(fail);
  }
  function retryDetail() {
    const p=projection(selection);
    if (fcJob?.key===JSON.stringify(p.fc)) loadFc(p,true);
    else load(selection,true);
  }
  retryFc.addEventListener('click',retryDetail,{signal});
  let mainKey='', mainPending=false;
  function loadMain(key,p) {
    const requested=key+p.period;
    if (mainPending && mainKey===requested) return;
    mainKey=requested;mainPending=true;
    const token=++generation;
    fetchRange?.abort();
    fetchRange=new AbortController();
    const s=AbortSignal.any([signal,fetchRange.signal]);
    copyEpoch++;clearTimeout(copyTimer);copy.textContent='复制摘要';delete copy.dataset.state;copy.disabled=true;copyText='';
    const current=()=>!s.aborted && token===generation;
    const periodLabel=$('[data-period]');
    if (periodLabel.dataset.period!==p.period) {
      cards.forEach(card=>{card.value.set('—',true);card.note.textContent='';});
      periodLabel.dataset.period='';
    }
    periodLabel.textContent='正在读取 '+p.period;
    report('metrics','正在核对所选区间');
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
      }).catch(e=>accept(null,e.message)).finally(()=>{if (current()) mainPending=false;});
    } else {
      snapshot(key,'main',p.day,s).then(published=>{
        const d=published.data, src=d.profile;
        if (src?.key!=='MMOEXP' || d.query?.start!==p.dates.start || d.query?.end!==p.dates.end)
          throw Error('经营快照区间不匹配');
        accept(mainSite(src).metrics,['主站数据截至 '+src.period.end+'，北京时间',homeSnapshotAge(published),published.stale?'已过期':''].filter(Boolean).join('，'),
          published.stale?'区间快照已过期':'');
      }).catch(e=>accept(null,e.message)).finally(()=>{if (current()) mainPending=false;});
    }
  }
  function load(key, refresh=false) {
    selection=key;
    const p=projection(key);
    clearTimeout(midnightTimer);
    const midnight=Date.parse(p.day+'T00:00:00+08:00')+86400000;
    midnightTimer=setTimeout(()=>load(selection,true),Math.max(1,midnight-Date.now()));
    loadMain(key,p);loadFc(p);goal(p,refresh);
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
    generation++;copyEpoch++;clearTimeout(copyTimer);clearTimeout(sourceTimer);clearTimeout(midnightTimer);
    fetchRange?.abort();goalController?.abort();ring.stop();
    root.hidden=true;root.innerHTML=template;
  },{once:true});
  return () => load(selection,true);
}
