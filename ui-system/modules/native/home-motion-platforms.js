/* The paid-order dimension and shipping profit have different dates and currencies.
   Read per-platform shipping totals with the same filters as the FC dashboard. */
function homeSourcePeriod(data) {
  const period=data.source_period;
  if (!period?.start || !period.end) return '来源截止待核';
  const partial=data.query?.grain==='hour' && /:\d{2}$/.test(period.end) && !period.end.endsWith(':00');
  return period.start+' 至 '+period.end+' 北京时间'+(partial?'（末小时部分覆盖）':'');
}

function homeMotionPlatforms(root, {dom, fmt, toggle, detail, report, signal}) {
  const list=root.querySelector('[data-platform-rows]'), status=root.querySelector('[data-platform-status]');
  const views=new Map(), platforms=['PS','XBOX','PC'];
  function row(key) {
    if (views.has(key)) return views.get(key);
    const box=dom('div',null,'platform-row'), button=dom('button'), panel=dom('div',null,'fs-fold');
    const bar=dom('span',null,'bar'), ink=dom('i'), amount=dom('strong'), note=dom('div',null,'detail-text');
    const id='home-platform-'+views.size;
    bar.setAttribute('aria-hidden','true');bar.append(ink);
    button.type='button';button.setAttribute('aria-expanded','false');button.setAttribute('aria-controls',id);
    button.append(dom('span',key==='unknown'?'未识别平台':key),bar,amount);
    panel.id=id;panel.hidden=true;panel.append(note);box.append(button,panel);
    button.addEventListener('click',()=>toggle(button,panel,button.getAttribute('aria-expanded')!=='true'),{signal});
    const view={box,bar,ink,amount:FSMotion.Odo(amount),note,
      scale:new FSMotion.Sp(0,x=>ink.style.transform='scaleX('+Math.max(0,x)+')',{k:180,c:24,precision:0.002})};
    view.scale.jump(0);
    views.set(key,view);list.append(box);return view;
  }
  const retry=root.querySelector('[data-retry-platform]');
  function clear() {
    retry.hidden=true;retry.onclick=null;
    for (const v of views.values()) {v.box.hidden=true;v.amount.set('—',true);v.scale.jump(0);v.note.textContent='';}
    list.inert=true;
  }
  signal.addEventListener('abort',clear,{once:true});
  function show(base, p, s, denied, busy) {
    const paid=base.dimensions?.platform || [], keys=[...new Set([...platforms,...paid.map(r=>r.key)])];
    const results=new Map(), failures=new Map(), periods=new Map();
    let retrying=false;
    function paint() {
      const waiting=platforms.filter(k=>!results.has(k)&&!failures.has(k));
      const notes=new Set();
      if (base.coverage?.paid_complete!==true) notes.add('付款覆盖待核');
      if (base.fc_dashboard.coverage?.platform_status==='partial') notes.add('存在未识别平台');
      if (base.stale) notes.add('区间快照已过期');
      let max=0,count=0;
      for (const d of results.values()) {
        const value=d.fc_dashboard.totals?.gross_profit_cny;
        if (Number.isFinite(value)) {max=Math.max(max,Math.abs(value));count++;}
      }
      for (const key of keys) {
        const v=row(key), d=results.get(key), t=d?.fc_dashboard.totals, c=d?.fc_dashboard.coverage;
        const value=t?.gross_profit_cny, item=paid.find(r=>r.key===key);
        v.box.hidden=false;v.amount.set(fmt(value,'¥'));
        v.ink.dataset.direction=value<0?'negative':'positive';
        v.scale.to(max && Number.isFinite(value)?Math.abs(value)/max:0);
        if (!d) {
          v.note.textContent=failures.get(key) || (platforms.includes(key)?'正在读取平台发货毛利':
            '此分组未提供独立发货毛利，付款单量 '+fmt(item?.orders,'','',0));
          continue;
        }
        const denom=base.fc_dashboard.totals?.gross_profit_cny, paired=d.snapshot_id===base.snapshot_id;
        const pct=paired && Number.isFinite(value) && Number.isFinite(denom) && denom!==0 ? value/denom*100 : null;
        if (!paired) notes.add(key+' 与全站快照版本不同，占比待核');
        const period=homeSourcePeriod(d);
        periods.set(key,period);
        const coverage=c?.status==='partial'?'发货数据仅部分覆盖':c?.status && c.status!=='available'?'发货覆盖 '+c.status:'';
        const warnings=[d.stale?'已过期':'',d.refreshing?'缓存更新中':'',coverage].filter(Boolean);
        if (!d.source_period?.end) notes.add(key+' 来源截止待核');
        if (warnings.length) notes.add(warnings.join('，'));
        let reason='';
        if (!Number.isFinite(value)) {
          if (c?.financial_basis==='classified_order_join' && c.unmatched_shipping_rows>0)
            reason='部分发货记录未能关联订单，平台归属不完整';
          else if (c?.unknown_platform_shipping_rows>0) reason='部分发货记录的平台未识别';
          else reason='来源未提供该平台发货毛利';
          notes.add(reason);
        }
        v.note.textContent=[reason,'发货毛利率 '+fmt(t?.gross_margin_pct,'','%'),'付款单量 '+fmt(t?.orders,'','',0),
          '占全站 FC27 发货毛利 '+(paired?fmt(pct,'','%',1):'待核'),'付款销售额 '+fmt(t?.revenue_usd,'$'),period,...warnings].filter(Boolean).join('，');
      }
      list.inert=false;
      const distinct=new Set(periods.values());
      const label=periods.size===platforms.length && distinct.size===1 ? [...distinct][0]
        : [...periods].map(([k,v])=>k+' '+v).join('；');
      root.querySelector('[data-platform-period]').textContent=(label||p.period)+'，全站发货毛利（人民币）';
      if (failures.size) notes.add('读取失败：'+[...failures.keys()].join('、'));
      const action=retrying?'正在重试 ':'正在读取 ';
      const text=[waiting.length?action+waiting.join('、')+'，走势已可查看':'','平台毛利有值 '+count+'/'+platforms.length,...notes].filter(Boolean).join('。');
      status.textContent=text;
      report('platform',waiting.length||notes.size||count!==platforms.length?text:'');
      retry.hidden=waiting.length>0 || failures.size===0;
      busy(waiting.length>0);
    }
    function run(batch) {
      for (const k of batch) failures.delete(k);
      paint();
      // Start the next filter when this one returns or reports pending. A direct denial
      // stops the chain. An already pending sibling is cancelled by the cohort signal.
      function next() {
        if (s.aborted || !batch.length) return;
        const k=batch.shift();
        let advanced=false;
        const advance=()=>{if (!advanced) {advanced=true;next();}};
        detail(p.fc,k,s,advance).then(d=>{
          if (s.aborted) return;
          results.set(k,d);paint();advance();
        }).catch(e=>{
          if (s.aborted) return;
          if (e.status===403) {denied(e);return;}
          failures.set(k,e.message);paint();advance();
        });
      }
      next();
    }
    retry.onclick=()=>{retrying=true;run([...failures.keys()]);};
    run([...platforms]);
  }
  return {show,clear};
}
