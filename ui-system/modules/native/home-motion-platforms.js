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
  function clear() {
    for (const v of views.values()) {v.box.hidden=true;v.amount.set('—',true);v.scale.jump(0);v.note.textContent='';}
  }
  signal.addEventListener('abort',clear,{once:true});
  async function show(base, p, s) {
    const paid=base.dimensions?.platform || [], keys=[...new Set([...platforms,...paid.map(r=>r.key)])];
    const amounts=new Map(), descriptions=new Map(), notes=new Set(), periods=new Map();
    if (base.coverage?.paid_complete!==true) notes.add('付款覆盖待核');
    if (base.fc_dashboard.coverage?.platform_status==='partial') notes.add('存在未识别平台');
    if (base.stale) notes.add('区间快照已过期');
    const denominator=base.fc_dashboard.totals?.gross_profit_cny;
    status.textContent='正在读取 '+p.period+' 的平台发货毛利…';
    // Keep the old figures under their own dates until the new cohort is ready.
    // Sequential queries reuse the range service's underlying date cache.
    for (const key of platforms) {
      if (s.aborted) return;
      try {
        const d=await detail(p.fc,key,s);
        if (s.aborted) return;
        const t=d.fc_dashboard.totals, c=d.fc_dashboard.coverage;
        const sourcePeriod=homeSourcePeriod(d);
        periods.set(key,sourcePeriod);
        const value=t?.gross_profit_cny;
        if (Number.isFinite(value)) amounts.set(key,value);
        const paired=d.snapshot_id===base.snapshot_id;
        const pct=paired && Number.isFinite(value)&&Number.isFinite(denominator)&&denominator!==0 ? value/denominator*100 : null;
        if (!paired) notes.add(key+' 与全站快照版本不同，占比待核');
        if (!d.source_period?.end) notes.add(key+' 来源截止待核');
        const warning=[d.stale?'已过期':'',d.refreshing?'缓存更新中':'',c?.status && c.status!=='available'?'发货覆盖 '+c.status:''].filter(Boolean).join('，');
        if (warning) notes.add(key+' '+warning);
        descriptions.set(key,'发货毛利率 '+fmt(t?.gross_margin_pct,'','%')+'，付款单量 '+fmt(t?.orders,'','',0)+
          '，占全站 FC27 发货毛利 '+(paired?fmt(pct,'','%',1):'待核')+'，付款销售额 '+fmt(t?.revenue_usd,'$')+
          '，'+sourcePeriod+(warning?'，'+warning:''));
      } catch (e) {
        if (s.aborted) return;
        if (e.status===403) throw e;
        descriptions.set(key,e.message);notes.add(key+' '+e.message);
      }
    }
    const max=Math.max(0,...Array.from(amounts.values(),Math.abs));
    for (const [key,v] of views) v.box.hidden=!keys.includes(key);
    for (const key of keys) {
      const v=row(key), value=amounts.get(key), item=paid.find(r=>r.key===key);
      v.box.hidden=false;v.amount.set(fmt(value,'¥'));
      v.ink.dataset.direction=value<0?'negative':'positive';
      v.scale.to(max && Number.isFinite(value)?Math.abs(value)/max:0);
      v.note.textContent=descriptions.get(key) ?? ('此分组未提供独立发货毛利，付款单量 '+fmt(item?.orders,'','',0));
    }
    list.inert=false;
    const distinct=new Set(periods.values());
    const label=distinct.size===1?[...distinct][0]:[...periods].map(([k,v])=>k+' '+v).join('；');
    root.querySelector('[data-platform-period]').textContent=(label||'来源截止待核')+'，全站发货毛利（人民币）';
    const text=['平台毛利有值 '+amounts.size+'/'+platforms.length,...notes].join('，');
    status.textContent=text;
    report('platform',amounts.size!==platforms.length||notes.size?text:'');
  }
  return {show,clear};
}
