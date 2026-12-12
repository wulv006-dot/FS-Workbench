// 使用原 Bundle 服务的同源路由。配置版本、并发锁、试算、写价与回执均由原服务管理。
(() => {
  const el=byId, platforms=['ps','xbox','pc'], names=['PS','Xbox','PC'], aids=[21587,21585,21589];
  const form=el('bundle-form'), editor=el('bundle-editor'), list=el('bundle-list');
  const note=text=>el('bundle-note').textContent=text;
  let state, inventory, removable=new Set(), busy=false, dirty=false;
  async function request(path,body) {
    const res=await fetch('/dashboard/fc27-bundles-api/api/'+path,body===undefined?{cache:'no-store'}:
      {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const d=await res.json().catch(()=>null);
    if(!res.ok||!d||d.ok===false)throw Error(({
      revision_conflict:'配置已被其他人更新，请刷新状态后重新核对。',
      write_in_progress_or_maintenance:'正在改价或维护，本次未启动。',
      write_in_progress:'已有改价任务，本次未启动。',
      refresh_in_progress:'正在采集，本次未重复启动。'
    })[d?.error]||d?.error||'Bundle 服务返回异常，HTTP '+res.status);
    return d;
  }
  async function run(task) {
    if(busy)return;
    if(el('bundle-note').closest('section').dataset.admin!=='yes'){
      note('需管理员权限。身份加载后可点击刷新状态。');return;
    }
    busy=true;
    const section=el('bundle-note').closest('section');
    section.setAttribute('aria-busy','true');
    section.inert=true;
    try{await task()}catch(e){note(e.message);alert(e.message)}
    finally{busy=false;section.inert=false;section.removeAttribute('aria-busy')}
  }
  function logs(s){
    const labels={planned:'试算',skip:'无需调整',written:'已写入',skipped_incomplete:'报价不全',needs_review:'需对账',mismatch:'回读不符',error:'失败'};
    el('bundle-log').innerHTML=[...(s.write.log||[])].reverse().slice(0,10).map(entry=>{
      const results=entry.results||[],counts={};
      for(const r of results){const label=labels[r.action]||r.action||'失败';counts[label]=(counts[label]||0)+1}
      return '<details><summary>'+esc(entry.time)+'　'+(entry.actor==='auto'?'自动':'手动')+(entry.dry_run?'试算':'改价')+'　'+
        esc(Object.entries(counts).map(([k,n])=>k+' '+n).join('，')||entry.error||'无明细')+'</summary>'+
        results.map(r=>'<p>'+esc([r.bundle,r.platform,r.product_id,labels[r.action]||r.action,
          r.target?.unit_price?'目标单价 $'+r.target.unit_price:'',r.error||r.detail].filter(Boolean).join(' · '))+'</p>').join('')+'</details>';
    }).join('')||'<p>还没有执行记录。</p>';
  }
  function render(s) {
    state=s;dirty=false;form.inert=false;editor.replaceChildren();
    const sw=s.write, cfg=s.settings;
    for(const key of ['bundle_sale_factor','interval_hours'])form.elements[key].value=cfg[key];
    for(const key of ['enabled','auto','dry_run'])form.elements['write_'+key].checked=sw[key];
    el('bundle-config').hidden=el('bundle-prices').hidden=el('bundle-new').disabled=false;
    el('bundle-policy').textContent='　售价 × '+cfg.bundle_sale_factor+'　每 '+cfg.interval_hours+' 小时采集　'+
      (!sw.enabled?'改价已关闭':(sw.auto?'自动':'手动')+(sw.dry_run?'试算':'改价'));
    el('bundle-formula').textContent='组合包售价 = 本平台球员划线价合计 × 售价系数。组合包划线价 = 售价 ÷ '+cfg.bundle_orig_divisor+'。保存会影响后续自动任务。';
    el('bundle-preview').disabled=!sw.enabled;
    el('bundle-write').disabled=!sw.enabled||sw.dry_run;
    let total=0,live=0;
    list.innerHTML=s.bundles.map((b,i)=>{
      const lines=platforms.map((p,j)=>{
        const id=b.products?.[p], g=inventory?.[id], q=b[p];
        if(id)total++;
        const matched=g&&g.aid===aids[j];
        if(matched&&g.live)live++;
        const status=!id?'未绑定':!inventory?'在售状态未知':!g?'未查到商品':!matched?'平台不符':g.live?'在售':'停售';
        return '<div><b>'+names[j]+'</b>　'+status+'<small>'+esc(id||'—')+(matched&&g.live?'　现售 '+money(g.price):'')+'</small>'+
          (q&&q.players_counted===q.players_expected?'预计售价 '+money(q.sale)+'<small>划线价 '+money(q.orig)+'</small>':'<small>缺少完整报价</small>')+'</div>';
      }).join('');
      const disabled=!sw.enabled||!Object.values(b.products||{}).some(Boolean);
      const remove=removable.has(b.id)?'<button class="danger" data-op="remove">删除</button>':'';
      return '<div class="bundle-row" data-index="'+i+'"><div><b>'+esc(b.title)+'</b><small>'+b.players.length+' 名球员</small></div>'+lines+
        '<div class="actions"><button data-op="edit">编辑</button><button data-op="preview" '+(disabled?'disabled':'')+'>试算</button>'+
        '<button data-op="write" '+(disabled||sw.dry_run?'disabled':'')+'>改价</button>'+remove+'</div></div>';
    }).join('')||'<p>暂无组合包。</p>';
    el('bundle-summary').textContent=s.bundles.length+' 个组合包，已绑定 '+total+' 条平台商品'+(inventory?'，其中 '+live+' 条在售':'，Admin 在售状态未知')+
      '。最近采集 '+(s.last_refresh?.finished_at||'暂无记录')+'。';
    logs(s);
  }
  async function load(){
    if((dirty||editor.children.length)&&!confirm('刷新会放弃未保存的改动，继续吗？'))return;
    note('正在读取组合包和在售状态…');
    const s=await request('state');
    const d=await fetch(BASE+'/api/bundle-inventory',{cache:'no-store'}).then(r=>r.json()).catch(()=>null);
    inventory=d?.ok?d.products:null;
    removable=new Set(inventory&&d.revision===s.revision?d.removable:[]);
    render(s);
    note(inventory?'':d?.error||'未能核对 Admin 在售状态。');
  }
  async function save(patch,removedId){
    const saved=await request('config',{expected_revision:state.revision,...patch});
    const current=await request('state');
    if(current.revision!==saved.revision||Object.entries(patch.settings||{}).some(([k,v])=>current.settings[k]!==v))throw Error('保存后配置版本发生变化，请刷新并核对。');
    if(removedId){
      const ids=new Set(current.bundles.map(b=>b.id));
      if(ids.has(removedId)||ids.size!==patch.bundles.length||patch.bundles.some(b=>!ids.has(b.id)))
        throw Error('删除结果与预期不符，勿重复提交。');
      removable.delete(removedId);
    }else if(patch.bundles){
      // 编辑后旧的停售状态不适用于新绑定，刷新在售状态后再显示删除。
      removable.clear();
    }
    render(current);note('已保存并读回 Bundle 配置。');
  }
  form.oninput=()=>{dirty=true};
  form.onsubmit=e=>{
    e.preventDefault();
    const settings={bundle_sale_factor:form.elements.bundle_sale_factor.value,interval_hours:Number(form.elements.interval_hours.value)};
    for(const k of ['write_enabled','write_auto','write_dry_run'])settings[k]=form.elements[k].checked;
    const real=settings.write_enabled&&!settings.write_dry_run;
    if(confirm('保存全部组合包设置？售价系数 '+settings.bundle_sale_factor+'，每 '+settings.interval_hours+' 小时采集。'+
      (real?(settings.write_auto?'采集后自动写入 Admin。':'允许手动写入 Admin。'):settings.write_enabled?'仅试算。':'改价已关闭。')))
      run(()=>save({settings}));
  };
  function edit(b){
    if(dirty)return alert('请先保存上方的配置或刷新状态。');
    if(editor.children.length&&!confirm('放弃当前未保存的组合包编辑？'))return;
    form.closest('details').open=false;
    form.inert=true;
    editor.innerHTML='<form class="divider"><div class="line"><h2>'+(b?'编辑组合包':'新建组合包')+'</h2><button type="button" id="bundle-cancel">取消</button></div>'+
      '<div class="fields"><label>组合包名称<input name="title" required maxlength="120"></label>'+
      platforms.map((p,j)=>'<label>'+names[j]+' 商品 ID<input type="number" min="1" name="'+p+'"></label>').join('')+
      '<button id="bundle-match" type="button">按名称匹配商品</button></div>'+
      '<p>选择 2 至 50 名球员。留空的平台不绑定商品，也不会改价。</p><div id="bundle-players"></div>'+
      '<div class="actions"><button type="button" id="bundle-add">添加球员</button><button class="primary">保存球员与绑定</button></div></form>';
    const f=editor.firstChild;
    f.elements.title.value=b?.title||'';
    for(const p of platforms)f.elements[p].value=b?.products?.[p]||'';
    function append(player){
      const row=document.createElement('div');row.className='fields';
      row.innerHTML='<label>FUTBIN ID<input type="number" required min="1" name="fid"></label><label>位置<input name="pos" maxlength="8"></label>'+
        '<span></span><button type="button">移除</button>';
      const [fid,pos]=row.querySelectorAll('input');
      fid.value=player?.futbin_id||'';pos.value=player?.position||'';
      row.querySelector('span').textContent=player?.name||'';
      fid.oninput=()=>{row.querySelector('span').textContent=''};
      row.querySelector('button').onclick=()=>row.remove();
      el('bundle-players').append(row);
    }
    (b?.players||[null,null]).forEach(append);
    el('bundle-add').onclick=()=>append();
    el('bundle-cancel').onclick=()=>{editor.replaceChildren();form.inert=false};
    el('bundle-match').onclick=()=>run(async()=>{
      const title=f.elements.title.value.trim();
      if(!title)throw Error('请先填写名称。');
      const d=await request('discover-products',{bundle_id:b?.id,title});
      if(!Object.values(d.matched||{}).some(Boolean))throw Error('没有匹配的商品。');
      for(const p of platforms)f.elements[p].value=d.matched[p]||'';
      note('请核对商品 ID。未匹配的平台已留空，保存后会解除这些绑定。');
    });
    f.onsubmit=e=>{
      e.preventDefault();
      const title=f.elements.title.value.trim(), products={};
      for(const p of platforms)if(f.elements[p].value)products[p]=Number(f.elements[p].value);
      const players=Array.from(el('bundle-players').children,row=>({
        futbin_id:Number(row.querySelector('[name=fid]').value),position:row.querySelector('[name=pos]').value.trim()}));
      if(!title||players.length<2||players.length>50||new Set(players.map(p=>p.futbin_id)).size!==players.length)
        return alert('请填写名称和 2 至 50 个不同的 FUTBIN ID。');
      const bundles=state.bundles.map(x=>({id:x.id,title:x.title,products:x.products,
        players:x.players.map(({futbin_id,position})=>({futbin_id,position}))}));
      if(new Set(Object.values(products)).size!==Object.keys(products).length||
        bundles.some(x=>x.id!==b?.id&&Object.values(x.products||{}).some(id=>id&&Object.values(products).includes(id))))
        return alert('同一商品 ID 不能重复绑定。');
      const item={id:b?.id||'bundle-'+Date.now(),title,products,players};
      if(b)bundles[state.bundles.indexOf(b)]=item;else bundles.push(item);
      if(confirm('保存 '+title+' 的 '+players.length+' 名球员与 '+Object.keys(products).length+' 个平台绑定？后续自动任务会使用新配置。'))
        run(async()=>{await save({bundles});form.inert=false;note('已读回新配置，刷新状态可重新核对在售情况。')});
    };
    editor.scrollIntoView({block:'start'});
  }
  function removeBundle(b){
    if(dirty||editor.children.length)return alert('请先保存或取消未提交的编辑。');
    if(!removable.has(b.id)||!confirm('删除「'+b.title+'」的维护配置和商品绑定？\n删除后不再采集或自动改价。Admin 商品和历史记录会保留。'))return;
    run(async()=>{
      const res=await fetch(BASE+'/api/bundle-inventory?remove='+encodeURIComponent(b.id),{cache:'no-store'});
      const d=await res.json();
      if(!res.ok||!d.ok)throw Error(d.error||'无法核对在售状态，本次未删除。');
      if(d.revision!==state.revision)throw Error('配置已更新，请刷新后重新核对。');
      const keep=state.bundles.filter(x=>x.id!==b.id);
      if(!Array.isArray(d.remaining)||d.remaining.length!==keep.length||keep.some((x,i)=>d.remaining[i].id!==x.id)){
        inventory=d.products;
        removable=new Set(d.removable);
        render(state);
        throw Error('未能确认所有绑定均已停售，本次未删除。');
      }
      try{
        await save({bundles:d.remaining},b.id);
      }catch(e){throw Error(e.message+' 请刷新状态核对结果。')}
      note('已删除「'+b.title+'」的维护配置和绑定。Admin 商品和历史记录已保留。');
    });
  }
  function submit(b,dry){
    if(dirty||editor.children.length)return alert('请先保存或取消未提交的编辑。');
    const scope=b?[b]:state.bundles;
    const plan=scope.map(x=>x.title+'　'+platforms.map((p,i)=>x.products?.[p]?names[i]+' #'+x.products[p]+' '+(x[p]?.players_counted===x.players.length?money(x[p].orig):'缺报价'):'').filter(Boolean).join('，')).join('\n');
    if(!confirm((dry?'仅试算，不写入 Admin。':'将实际写入 Admin，包含所选组合包的全部绑定，按执行时最新报价核算。')+
      '\n以下为当前预计划线价。\n\n'+plan))return;
    run(async()=>{
      const check=await request('state');
      if(check.revision!==state.revision)throw Error('配置发生变化，请刷新后重新核对。');
      if(!check.write.enabled||(!dry&&check.write.dry_run))throw Error('当前开关不允许此次操作。');
      try{
        const ack=await request('write-prices',{bundle_id:b?.id,dry_run:dry});
        if(ack.status!=='started')throw Error('任务状态未知。');
      }catch(e){throw Error(e.message+' 请先核对改价记录，避免重复提交。')}
      note((dry?'试算':'改价')+'任务已受理，请在下方刷新记录核对结果。');
      setTimeout(()=>request('state').then(logs).catch(()=>note('记录读取失败，请手动刷新记录。')),5000);
    });
  }
  list.onclick=e=>{
    const op=e.target.dataset.op;if(!op)return;
    const b=state.bundles[Number(e.target.closest('[data-index]').dataset.index)];
    if(op==='edit')edit(b);
    else if(op==='remove')removeBundle(b);
    else if(op==='preview'||op==='write')submit(b,op==='preview');
  };
  el('bundle-reload').onclick=()=>run(load);
  el('bundle-log-load').onclick=()=>run(async()=>logs(await request('state')));
  el('bundle-new').onclick=()=>edit();
  el('bundle-preview').onclick=()=>submit(null,true);
  el('bundle-write').onclick=()=>submit(null,false);
  el('bundle-refresh').onclick=()=>run(async()=>{
    if(dirty||editor.children.length)throw Error('请先保存或取消未提交的编辑。');
    const current=await request('state');
    const real=current.write.enabled&&current.write.auto&&!current.write.dry_run;
    if(!confirm('采集全部组合包的球员报价？'+(real?'采集后将自动执行真实改价。':'')))return;
    await request('refresh',{});note('已提交采集，请稍后刷新状态。');
  });
  document.addEventListener('show-bundles',()=>{if(!state)run(load)});
})();
