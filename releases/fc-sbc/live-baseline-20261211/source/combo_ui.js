(() => {
  const $=id=>document.getElementById('cc-'+id);
  const {plan,defaults,platforms}=ComboRules;
  const offline=window.comboSnapshot;
  const esc=s=>String(s).replace(/[&<>"']/g,x=>'&#'+x.charCodeAt(0)+';');
  const label=p=>p==='XBOX'?'Xbox':p;
  const time=s=>s.slice(0,16).replace('T',' ');
  const all=fn=>platforms.map(fn).join('');
  const fmt=k=>k?k+'K':'仅单卖';
  let policy=defaults(), data, view, tab='combos', busy=false;
  if(!offline) document.addEventListener('sbc-schedule',({detail:s})=>{
    const line=$('schedule'), last=s.last_combo;
    line.hidden=false;
    const state=s.running==='combo'?'组合维护中':s.settings?.enabled?'下次跟价 '+s.next_combo:'自动维护已关闭';
    const recent=last?'上轮 '+last.finished_at+' '+(last.ok?'完成':'待核对')+' · '+(last.steps?.[0]?.detail||''):'暂无运行记录';
    line.textContent=[state,s.settings?.delist_enabled?'到期自动下架':'自动下架已关闭',recent].join('  |  ');
  });
  const images=new Map();
  function loadImg(src){
    if(!images.has(src)){
      const img=new Image();
      img.src=src;
      images.set(src,img.decode().then(()=>img).catch(err=>{images.delete(src);throw err}));
    }
    return images.get(src);
  }
  // 只使用原商品成图和已有的金币素材。换档时图片不含数量，保持可复用。
  async function draw(box,r,square=false){
    try{
      const [art,coins]=await Promise.all([loadImg(r.image),loadImg('__COIN_ART__')]);
      const c=document.createElement('canvas'), w=c.width=990,h=c.height=square?990:600;
      c.setAttribute('aria-label',r.title+' · SBC + Coins');
      c.setAttribute('role','img');
      const ctx=c.getContext('2d');
      const bg=ctx.createLinearGradient(0,0,w,h);
      bg.addColorStop(0,'#113c50');bg.addColorStop(.52,'#101932');bg.addColorStop(1,'#372063');
      ctx.fillStyle=bg;ctx.fillRect(0,0,w,h);
      for(const [x,y,radius,color] of [[210,h*.45,440,'#17e4d549'],[770,h*.53,380,'#973dff66']]){
        const light=ctx.createRadialGradient(x,y,0,x,y,radius);
        light.addColorStop(0,color);light.addColorStop(1,'transparent');
        ctx.fillStyle=light;ctx.fillRect(0,0,w,h);
      }
      ctx.strokeStyle='#c6f5ff19';ctx.lineWidth=2;
      for(let x=0;x<w+h;x+=55){
        ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x-h*.62,h);ctx.stroke();
      }
      const center=square?452:257;
      const size=Math.min(490/art.width,(square?600:475)/art.height);
      ctx.drawImage(art,245-art.width*size/2,center-art.height*size/2,art.width*size,art.height*size);
      ctx.drawImage(coins,536,center-112,449,225);
      ctx.fillStyle='#fff';ctx.shadowColor='#5ae4ed';ctx.shadowBlur=28;
      ctx.fillRect(449,center-9,85,18);ctx.fillRect(482,center-42,18,84);ctx.shadowBlur=0;
      ctx.font='italic 900 58px Arial';ctx.textAlign='center';
      ctx.fillText('SBC',352,h-(square?115:47));
      ctx.fillStyle='#ffe086';ctx.fillText('+ COINS',580,h-(square?115:47));
      box.replaceChildren(c);
    }catch{box.textContent='合成失败，请检查原图';box.dataset.error='1'}
  }
  function art(box,r){
    if(r.combo) return draw(box,r);
    if(!r.image){box.textContent='缺少商品图';return}
    const img=new Image();
    img.alt=r.title;
    img.onerror=()=>box.replaceChildren('原图加载失败');
    img.src=r.image;box.replaceChildren(img);
  }
  function price(r,p){
    const saved=r.savings?.[p];
    return '<div><span>'+label(p)+'</span><b>$'+r.totals[p]+'</b>'+
      (saved>=policy.target?'<small>省 '+saved+'%</small>':'')+'</div>';
  }
  function metrics(){
    const m=data.report?.[$('period').value]||{};
    const fields=[['实付销售额',m.usd,'$'],['订单数',m.orders,''],['客单价',m.average,'$'],
      ['额外金币（K）',m.coins,''],['发货毛利',m.gross,'¥']];
    $('metrics').innerHTML=fields.map(([title,x,prefix])=>'<span>'+title+'<b>'+
      (x==null?'—':prefix+esc(x))+'</b></span>').join('');
    $('gaps').textContent=m.orders==null?'组合订单统计尚未接入。试算价不计入实际销售额。':
      '按北京时间统计，实付与发货分别按付款和交易时间归集。'+(m.gaps?'缺少 '+m.gaps+' 条完整发货金额或成本。':'');
  }
  $('period').onchange=metrics;
  function render(){
    const v=view, issues=v.rows.filter(x=>x.issue);
    const options={combos:['组合商品',v.combos],standard:['仅单卖',v.standard],shop:['商城排序',v.shop],issues:['待核对',issues]};
    $('meta').textContent='MMOEXP 主站  ·  北京时间 '+time(data.at)+'  ·  '+(offline?'离线快照':'只读取数')+'，调整仅本页有效';
    const trials=data.trials||[];
    $('live').hidden=!trials.length;
    const expanded=$('live').querySelector('details')?.open??(trials.length<=3);
    $('live').innerHTML='<details'+(expanded?' open':'')+'><summary>在售组合 · '+trials.length+' 款 · 查看 Admin 实价</summary><p>下方调整只改变试算结果，不会修改这些商品。</p>'+
      trials.map(x=>'<div class="cc-line"><b>'+esc(x.title)+'</b><span>'+platforms.map(p=>
        label(p)+' '+(x.prices[p]?'$'+esc(x.prices[p]):'待核对')).join('　')+'</span></div>').join('')+'</details>';
    const levels=[...new Set(v.combos.map(x=>x.k))].sort((a,b)=>b-a);
    $('tiers').innerHTML='<span>本次核对 <b>'+v.rows.length+'</b> 款 SBC　策略试算 <strong>'+v.combos.length+' 款组合</strong> · '+v.combos.length*3+' 条平台商品</span><div class="cc-actions">'+
      levels.map(k=>'<small>'+k+'K × '+v.combos.filter(x=>x.k===k).length+'</small>').join('')+'</div>';
    $('range').innerHTML='<b>档位</b>'+all(p=>'<b>'+label(p)+'</b>')+levels.map(k=>
      '<span>'+k+'K</span>'+all(p=>{
        const rates=v.combos.filter(r=>r.k===k).map(r=>Number(r.totals[p]));
        const lo=Math.min(...rates),hi=Math.max(...rates);
        return '<span>$'+lo.toFixed(2)+(lo===hi?'':' – $'+hi.toFixed(2))+'</span>';
      })).join('');
    metrics();
    $('tabs').innerHTML=Object.entries(options).map(([k,[name,rows]])=>
      '<button data-tab="'+k+'" aria-pressed="'+(tab===k)+'">'+name+' '+rows.length+'</button>').join('');
    $('hint').textContent=({
      combos:'按 PS 普通版价格分档，低于 $1 只卖组合。已上架组合锁定金币数，三平台独立计价。',
      standard:'保留普通商品，可在详情中为本期单独指定金币数量。',
      shop:'模拟展示顺序为组合优先，其次是仅单卖的商品，最后是组合对应的普通版。同组沿用源列表顺序。',
      issues:'资料不全、已截止或档位缺价的商品不会生成组合。'
    })[tab];
    const query=$('query').value.trim().toLowerCase();
    const rows=options[tab][1].filter(x=>(x.title+' '+x.sid).toLowerCase().includes(query));
    const grid=$('grid');
    grid.replaceChildren();
    if(!rows.length) grid.textContent=query?'没有符合搜索条件的商品。':tab==='issues'?'本次没有待核对项。':'当前没有商品。';
    for(const r of rows){
      const el=document.createElement('article');
      el.innerHTML='<div class="cc-art"></div><div class="cc-body"><div class="cc-name">'+esc(r.title)+'</div>'+
        (r.issue?'<p>'+esc(r.issue)+'</p>':'<div class="cc-price">'+all(p=>price(r,p))+'</div>')+
        '<div class="cc-line"><span class="cc-rank">'+(tab==='shop'?'#'+r.rank+'　':'')+
        (r.combo?'<small>'+r.k+'K'+(r.comboOnly?' · 仅售组合':'')+'</small>':r.issue?'待核对':'普通版')+(r.manual?' 人工指定':r.trial_k?' 本期锁档':'')+' · Set '+esc(r.sid||'—')+
        '</span><button data-index="'+r.index+'" data-original="'+(!r.combo)+'">查看详情</button></div></div>';
      grid.append(el);art(el.firstChild,r);
    }
  }
  function modal(name,body){
    $('content').oninput=null;
    $('heading').textContent=name;
    $('content').innerHTML=body;
    if(!$('dialog').open)$('dialog').showModal();
    $('dialog').scrollTop=0;
  }
  function choices(k){
    const amounts=[...new Set([...view.available,...(k?[k]:[])])].sort((a,b)=>a-b);
    return amounts.map(q=>'<option value="'+q+'" '+(q===k?'selected':'')+'>'+q+'K'+
      (view.available.includes(q)?'':' 缺价')+'</option>').join('');
  }
  function detail(index,original){
    const row=view.rows[index], combo=view.combos.find(x=>x.index===index);
    const r=(!original&&combo)||view.shop.find(x=>x.index===index&&!x.combo)||row;
    const meta='<p>Set '+esc(row.sid||'—')+' · 原模型 '+row.mid+(row.expires?' · 截止 '+time(row.expires)+' 北京时间':'')+'</p>';
    const valid=!data.rows[index].issue;
    modal(r.title,'<div class="cc-art" id="cc-picture"></div>'+meta+
      (row.issue?'<p>'+esc(row.issue)+'</p>':'')+
      (r.combo?'<p lang="en">'+esc(r.description)+'</p><p>每份额外交付 '+r.k+'K 金币，多份按件数累加。'+(row.comboOnly?'仅售组合，普通版后台留存价用于计算服务费。':'普通版与组合可分别销售。')+'</p>':'')+
      (valid?'<p>当前 PS 普通版价格为 $'+esc(row.prices.PS)+'。'+(row.trial_k?'本期沿用已上架的 '+row.trial_k+'K。':'预览分档基准为 $'+esc(row.anchor)+'。')+'</p>'+
        '<div class="cc-table"><span>USD</span>'+all(p=>'<b>'+label(p)+'</b>')+
        '<span>SBC 服务价</span>'+all(p=>'<span>$'+row.prices[p]+(row.ordinary_status?.[p]===0?'（留存）':'')+'</span>')+
        (combo?'<span>'+row.k+'K 金币</span>'+all(p=>'<span>$'+data.tiers[p][row.k]+'</span>')+
        '<span>组合售价</span>'+all(p=>'<b>$'+combo.totals[p]+'</b>'):'')+'</div>'+
        (combo?'<p>（原 SBC × '+policy.service+' ＋ 金币）× '+policy.factor+'，最后四舍五入到美分。</p>':'')+
        '<div class="cc-line"><label>本期选择 <select id="cc-manual"><option value="">'+(row.trial_k?'沿用在售 '+row.trial_k+'K':'跟随策略')+'</option><option value="0">取消捆绑</option>'+
        choices(row.k)+'</select></label><button class="cc-primary" id="cc-save">应用到预览</button></div>':'')+
      (r.combo?'<div class="cc-actions"><button id="cc-original">查看原商品</button>'+(offline?'<button id="cc-artfile">下载方形商品图</button>':'')+'</div>':combo?'<button id="cc-pair">查看对应组合</button>':'')+'<p id="cc-info" role="status"></p>');
    art($('picture'),r);
    if($('original'))$('original').onclick=()=>detail(index,true);
    if($('pair'))$('pair').onclick=()=>detail(index,false);
    if($('artfile'))$('artfile').onclick=async()=>{
      const box=document.createElement('div');await draw(box,r,true);
      try{
        const link=document.createElement('a');
        link.href=box.firstChild.toDataURL('image/png');link.download='SBC-'+r.sid+'-Coins.png';link.click();
      }catch{$('info').textContent='无法导出图片，请检查原图访问权限。'}
    };
    if(!valid)return;
    $('manual').value=row.manual?String(row.k):'';
    $('save').onclick=()=>{
      const overrides={...policy.overrides}, value=$('manual').value;
      if(!value)delete overrides[row.sid];else overrides[row.sid]=Number(value);
      try{
        const next={...policy,overrides}, result=plan(data,next,view.anchors);
        if(result.rows[index].issue)throw Error(result.rows[index].issue);
        policy=next;view=result;tab=view.rows[index].k?'combos':'standard';
        $('query').value='';render();detail(index,false);
        $('info').textContent='已更新本页预览，换期后恢复跟随策略。';
      }catch(e){$('info').textContent=e.message}
    };
  }
  function settings(){
    modal('调整组合策略',
      '<p>按 PS 普通版价格，从上到下匹配第一条满足的规则。大于或等于最后一档上限时仅单卖。本期人工选择优先。</p>'+
      '<div id="cc-bands"></div><button id="cc-add">＋ 新增档位</button>'+
      '<details><summary>价格系数与优惠</summary><p>（原 SBC 售价 × 服务系数 ＋ 金币档位售价）× 组合系数</p>'+
      '<div class="cc-actions"><label>服务系数 <input id="cc-service" inputmode="decimal"></label>'+
      '<label>组合系数 <input id="cc-factor" inputmode="decimal"></label></div>'+
      '<p><label>优惠展示门槛 <input id="cc-target" inputmode="numeric"> %</label></p>'+
      '<p>只在组合比分开购买实际便宜达到门槛时标记节省比例。门槛本身不改价。</p></details>'+
      '<div id="cc-diff" role="status"></div><div class="cc-actions"><button id="cc-reset">恢复默认</button>'+
      '<button class="cc-primary" id="cc-apply">应用到全部预览</button></div>');
    function add(b){
      const line=document.createElement('div');
      line.className='cc-rule';
      line.innerHTML='<label>低于 $ <input inputmode="decimal"></label> 配 <select aria-label="金币数量">'+choices(b.k)+'</select> <button>移除</button>';
      line.querySelector('input').value=b.below;
      line.querySelector('button').onclick=()=>{line.remove();compare()};
      $('bands').append(line);
    }
    function compare(){
      $('apply').disabled=true;
      try{
        const bands=[...$('bands').children].map(line=>({below:line.querySelector('input').value.trim(),k:Number(line.querySelector('select').value)}));
        const next={bands,service:$('service').value.trim(),factor:$('factor').value.trim(),target:Number($('target').value),overrides:policy.overrides};
        if(!Number.isInteger(next.target)||next.target<1||next.target>99)throw Error('请输入 1 到 99 的整数百分比。');
        const result=plan(data,next,view.anchors);
        if(bands.some(b=>!result.available.includes(b.k)))throw Error('所选数量缺少三平台真实报价，请更换档位。');
        const changes=[];
        for(const x of result.rows){
          const before=view.rows[x.index];
          if(before.k!==x.k||JSON.stringify(before.totals)!==JSON.stringify(x.totals)){
            changes.push('<p>'+esc(x.title)+' · '+fmt(before.k)+' → '+fmt(x.k)+
              (x.totals?' · PS $'+x.totals.PS+' / Xbox $'+x.totals.XBOX+' / PC $'+x.totals.PC:'')+'</p>');
          }
        }
        $('diff').innerHTML='<b>预计 '+result.combos.length+' 款组合，'+changes.length+' 款数量或售价变化</b>'+changes.join('');
        $('apply').disabled=false;
        $('apply').onclick=()=>{
          policy=next;view=result;tab='combos';$('query').value='';render();$('dialog').close();
        };
      }catch(e){$('diff').textContent=e.message}
    }
    function fill(p){
      $('bands').replaceChildren();p.bands.forEach(add);
      for(const key of ['service','factor','target'])$(key).value=p[key];
      compare();
    }
    $('reset').onclick=()=>fill(defaults());
    $('add').onclick=()=>{add({below:'',k:100});compare()};
    $('content').oninput=compare;
    fill(policy);
  }
  function csv(){
    const rows=[['北京时间','排序','类型','Set ID','原模型','标题','每份额外金币 K','PS USD','Xbox USD','PC USD','英文描述','到期北京时间']];
    for(const r of view.shop)rows.push([time(data.at),r.rank,r.combo?'组合':'单卖',r.sid,r.mid,r.title,
      r.combo?r.k:'',...platforms.map(p=>r.combo?r.totals[p]:r.prices[p]),r.description||'',time(r.expires)]);
    const quote=x=>'"'+String(x).replace(/^[\s]*[=+@-]/,"'$&").replaceAll('"','""')+'"';
    const content=rows.map(row=>row.map(quote).join(',')).join('\r\n');
    const a=document.createElement('a');
    a.href=URL.createObjectURL(new Blob(['\ufeff',content],{type:'text/csv;charset=utf-8'}));
    a.download='SBC-Coins.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  async function load(){
    if(busy)return;
    busy=true;
    $('status').textContent='正在核对在售商品和金币档位…';
    $('refresh').disabled=$('csv').disabled=$('policy').disabled=true;
    $('loaded').hidden=true;
    try{
      const next=offline||await fetch(BASE+'/api/sbc-combo-preview',{cache:'no-store'}).then(r=>r.json());
      if(!next.ok)throw Error(next.error||'未取得商品数据。');
      const result=plan(next,policy,view?.anchors);
      data=next;view=result;images.clear();
      render();$('status').textContent='';$('loaded').hidden=false;
      $('csv').disabled=$('policy').disabled=false;
    }catch(e){$('status').textContent='预览加载失败 · '+e.message}
    finally{busy=false;$('refresh').disabled=false}
  }
  $('tabs').onclick=e=>{if(e.target.dataset.tab){tab=e.target.dataset.tab;$('query').value='';render()}};
  $('grid').onclick=e=>{
    const {index,original}=e.target.dataset;
    if(index!==undefined)detail(Number(index),original==='true');
  };
  $('query').oninput=render;
  $('refresh').onclick=load;
  $('policy').onclick=settings;
  $('csv').onclick=csv;
  $('close').onclick=()=>$('dialog').close();
  $('refresh').hidden=!!offline;
  if(offline){document.getElementById('coins').hidden=false;load()}
  else document.addEventListener('show-combo',()=>{if(!data)load()});
})();
