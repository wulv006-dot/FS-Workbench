'use strict';
(() => {
  const dialog = el('coupon-dialog'), content = el('coupon-content'), message = el('coupon-status');
  const root = '/dashboard/modules/marketing/api/coupons/';
  const stateNames = {draft:'待发放',pending:'后台处理中',done:'已完成',report:'已完成，请核对报告',unknown:'结果待核对',denied:'后台拒绝'};
  let sequence = 0, pollTimer, posting = false;
  async function workbench(action, body) {
    const res = await fetch(root+action, {method:body?'POST':'GET', credentials:'same-origin', cache:'no-store',
      headers:body?{'Content-Type':'application/json','X-FS-Coupon-Request':'1'}:{},
      body:body?JSON.stringify(body):undefined, signal:AbortSignal.timeout(95000)});
    if(res.redirected || res.status===401 || res.status===403)throw Error('请使用有优惠券工作台权限的 FS 账号。');
    const data=await res.json();
    if(!res.ok || data.error)throw Error(data.error||'优惠券工作台暂时无法读取。');
    return data;
  }
  function begin(title) {
    clearTimeout(pollTimer);
    el('coupon-title').textContent=title;content.replaceChildren();message.textContent='正在读取…';
    if(!dialog.open)dialog.showModal();
    return ++sequence;
  }
  function button(text, click, cls) {
    const b=node('button',text,cls);b.type='button';b.onclick=click;return b;
  }
  function textError(e) {
    return e instanceof TypeError || e.name==='TimeoutError'?'连接未完成。请重新打开并核对原批次。':e.message;
  }
  function available(c, game) {
    const now=Date.now();
    return c.backendId && c.state==='enabled' && c.scene==='后台定向' &&
      [0,266].includes(c.siteId) && [0,Number(game)].includes(c.gameId) &&
      (c.validity==='relative' || c.validity==='absolute' && (!c.start || Date.parse(c.start)<=now) && (!c.end || now<=Date.parse(c.end)));
  }
  function filterText(f) {
    const parts=[games[f.game],f.stage&&labels[f.stage],f.tier&&labels[f.tier],
      f.queue&&({open:'跟进中',due:'到期跟进',contacted:'已联系',repurchased:'联系后复购'})[f.queue],
      f.q&&'查找「'+f.q+'」'];
    return parts.filter(Boolean).join(' / ')+(parts.slice(1).some(Boolean)?'':' / 全部客户');
  }
  function templateText(c) {
    return c.name+'（#'+c.backendId+'）';
  }
  let exportVersion=0;
  const mailDialog=el('mail-dialog'), mailFiles=el('mail-files'), mailStatus=el('mail-status');
  const fileUrls=[];
  function fileLink(name, ext, type, contents, filename) {
    const link=node('a',name);
    link.href=URL.createObjectURL(new Blob(contents,{type}));
    fileUrls.push(link.href);link.download=filename+'.'+ext;mailFiles.append(link);
  }
  async function exportEmails(filters, expectedFingerprint) {
    const request=++exportVersion;
    el('mail-filters').textContent=filterText(filters);
    mailStatus.textContent='正在核对全部匹配邮箱和邮件拒收记录…';
    mailDialog.showModal();
    try {
      const plan=await api('rpg_email_export',filters);
      if(request!==exportVersion || !mailDialog.open)return;
      if(plan.state!=='ready' || plan.stale)throw Error('客户名单正在更新，请稍后重新导出。');
      if(expectedFingerprint && expectedFingerprint!==plan.audienceFingerprint)throw Error('名单已有变化，请关闭并重新打开人群预览。');
      mailStatus.textContent='入选 '+plan.matched.toLocaleString()+' 位客户，可导出 '+plan.count.toLocaleString()+' 个邮箱。'
        +'已排除重复 '+plan.duplicates+'、无效 '+plan.invalid+'、邮件拒收 '+plan.suppressed+'。';
      if(!plan.count)return;
      const scope=[filters.game==='456'?'D4':'PoE2',labels[filters.stage],labels[filters.tier],
        filters.queue,filters.q?'查询结果':'',plan.day,plan.count+'邮箱'].filter(Boolean).join('-');
      // Preserve addresses exactly for import. Formula-like cells are safe in plain text.
      if(plan.members.some(v=>/^[\s\u200b\ufeff]*[=+@\-＝＋＠－]/u.test(v))){
        mailStatus.textContent+=' 名单含表格会识别为公式的开头字符，请使用 TXT 保留原地址。';
      } else {
        const csv=plan.members.map(v=>'"'+v.replaceAll('"','""')+'"').join('\r\n');
        fileLink('下载 CSV（邮件平台导入）','csv','text/csv;charset=utf-8',['\uFEFFEmail\r\n',csv,'\r\n'],scope);
      }
      fileLink('下载 TXT（每行一个邮箱）','txt','text/plain;charset=utf-8',[plan.members.join('\r\n'),'\r\n'],scope);
    } catch(e) {
      if(request===exportVersion && mailDialog.open)
        mailStatus.textContent=e instanceof TypeError || e.name==='TimeoutError'?'导出连接中断，请关闭后重试。':e.message;
    }
  }
  el('export-mail').onclick=()=>{if(appliedFilters && !el('export-mail').disabled)exportEmails({...appliedFilters});};
  el('mail-close').onclick=()=>mailDialog.close();
  mailDialog.onclose=()=>{
    exportVersion++;mailFiles.replaceChildren();
    fileUrls.splice(0).forEach(url=>URL.revokeObjectURL(url));
  };
  function templateTerms(c) {
    const benefit=c.type==='fixed'?'减 '+money(c.value):c.type==='percent'?'按原价的 '+c.value+'% 结算':'按模板规则抵扣';
    return [benefit,c.type==='percent' && Number(c.cap)>0?'最多减 '+money(c.cap):'',c.gameId?c.game:'全部游戏',c.category,c.product && c.product!=='0' && c.product!=='不限'?'商品 '+c.product:'',
      Number(c.minimum)>0?'满 '+money(c.minimum)+' 可用':'无最低消费',c.validity==='relative'?'领取后 '+c.days+' 天有效':
      (c.end?'有效至 '+stamp(c.end):'固定有效期')].filter(Boolean).join(' · ');
  }
  async function operationFor(plan,coupon,actor,game) {
    const key=JSON.stringify(['rpg-coupon-v1',actor,game,String(coupon),plan.businessDay,plan.fingerprint]);
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(key))))
      .map(v=>v.toString(16).padStart(2,'0')).join('');
    return [hash.slice(0,8),hash.slice(8,12),'5'+hash.slice(13,16),'8'+hash.slice(17,20),hash.slice(20,32)].join('-');
  }
  function recipients(plan) {
    const details=node('details');details.append(node('summary','核对收券邮箱（'+plan.count.toLocaleString()+'）'));
    const label=node('label','按邮箱查找'), search=node('input');search.type='search';label.append(search);
    const list=node('div',undefined,'recipient-list'), count=node('p',undefined,'meta');
    function draw() {
      const q=search.value.trim().toLowerCase(), filtered=plan.members.filter(v=>v.includes(q));
      list.replaceChildren(...filtered.slice(0,50).map(v=>node('div',v)));
      count.textContent='匹配 '+filtered.length.toLocaleString()+' 个，显示前 '+Math.min(50,filtered.length)+' 个。';
    }
    search.oninput=draw;draw();details.append(label,count,list);return details;
  }
  async function preview() {
    if(!appliedFilters || el('issue').disabled)return;
    const filters={...appliedFilters}, seq=begin('给筛选人群发券');
    try {
      const [plan, home]=await Promise.all([api('rpg_audience',filters),workbench('home')]);
      if(seq!==sequence)return;
      if(plan.state!=='ready' || plan.stale)throw Error('客户名单正在更新，请稍后重试。');
      const choices=home.coupons.filter(c=>available(c,filters.game));
      const facts=node('dl',undefined,'facts');
      pair(facts,'筛选范围',filterText(filters));pair(facts,'订单截至',plan.day);
      pair(facts,'入选客户',plan.matched.toLocaleString()+' 位');
      pair(facts,'实际收券',plan.count.toLocaleString()+' 个邮箱');
      if(plan.invalid || plan.duplicates)pair(facts,'已排除','无效邮箱 '+plan.invalid+'，重复邮箱 '+plan.duplicates);
      content.append(facts,recipients(plan));
      if(plan.count)content.append(button('导出邮箱',()=>exportEmails(filters,plan.fingerprint)));
      if(!plan.count || plan.count>50000 || !choices.length){
        message.textContent=!choices.length?'暂无适用于本游戏和 MMOEXP 主站的有效定向券。':
          plan.count?'人数超过原工作台单批 50,000 个邮箱的上限，请缩小筛选范围。':'没有可发券的有效邮箱。';return;
      }
      message.textContent='包含全部匹配客户。同一操作人当天向本游戏的相同名单发同一张券，会沿用原批次。';
      const choose=node('label','优惠券模板'), select=node('select'), first=node('option','请选择优惠券');
      first.value='';select.append(first);
      for(const c of choices){
        const opt=node('option',templateText(c));opt.value=String(c.backendId);select.append(opt);
      }
      choose.append(select);
      const terms=node('p',undefined,'meta'), btn=button('确认发券',submit,'primary');btn.disabled=true;
      function change(){
        const c=choices.find(v=>String(v.backendId)===select.value);
        terms.textContent=c?templateTerms(c):'';btn.disabled=!c;btn.textContent='确认向 '+plan.count.toLocaleString()+' 个邮箱发券';
      }
      select.onchange=change;content.append(choose,terms,btn);
      async function submit() {
        if(posting || btn.disabled)return;
        const c=choices.find(v=>String(v.backendId)===select.value);
        if(!c || !available(c,filters.game)){message.textContent='模板已失效，请重新打开预览。';return;}
        posting=true;btn.disabled=true;select.disabled=true;el('coupon-close').disabled=true;
        let id;
        try {
          const op=await operationFor(plan,c.backendId,home.actor.id,filters.game);
          id='B-'+op;
          const name='RPG-'+(filters.game==='456'?'D4':'POE2')+'-'+plan.businessDay.replaceAll('-','')+'-'+op.replaceAll('-','');
          message.textContent='正在提交已确认的名单…';
          const draft=await workbench('batch',{operation:op,name,couponId:c.backendId,siteId:266,site:'MMOEXP',members:plan.members,
            importInfo:{source:'RPG客户追踪 / '+filterText(filters),invalid:plan.invalid,duplicates:plan.duplicates,rows:plan.count}});
          if(draft.id!==id)throw Error('工作台返回的批次不一致。');
          const result=await workbench('run',{id});
          if(result.batch?.id!==id)throw Error('工作台返回的回执与原批次不符。');
          renderReceipt(result.batch,seq);
        } catch(e) {
          message.textContent=textError(e)+' 请按原批次核对，再决定是否继续。';
          if(id)content.append(button('核对原批次',()=>readReceipt(id,seq)));
          if(id)btn.textContent='按原批次重试';
          btn.disabled=false;
        } finally {posting=false;el('coupon-close').disabled=false;}
      }
    } catch(e) {if(seq===sequence)message.textContent=textError(e);}
  }
  function renderReceipt(b,seq) {
    if(seq!==sequence)return;
    clearTimeout(pollTimer);content.replaceChildren();
    el('coupon-title').textContent='发券结果';message.textContent=stateNames[b.state]||'状态待核对';
    const dl=node('dl',undefined,'facts');pair(dl,'工作台批次',b.name);pair(dl,'模板','#'+b.couponId);
    pair(dl,'收券邮箱',String(b.count??b.members?.length??'待核'));
    pair(dl,'成功 / 失败',String(b.success??'待核')+' / '+String(b.failed??'待核'));
    if(b.pendingRegister!=null)pair(dl,'待注册',String(b.pendingRegister));
    if(b.skipped!=null)pair(dl,'跳过',String(b.skipped));
    if(b.job)pair(dl,'后台任务',String(b.job));content.append(dl);
    if(b.state==='unknown')content.append(node('p','后台尚无最终回执。请保留原批次核对。'));
    if(b.state==='draft')content.append(node('p','此批次尚未发放，可在原预览中继续，或到优惠券工作台核对后发放。'));
    if(b.results?.length){
      const details=node('details');details.append(node('summary','收券明细（显示前 100 条）'));
      for(const r of b.results.slice(0,100))details.append(node('p',r.member+' · '+r.reason));content.append(details);
    }
    content.append(button('刷新原批次结果',()=>readReceipt(b.id,seq)));
    if(b.state==='pending')pollTimer=setTimeout(()=>readReceipt(b.id,seq),5000);
  }
  async function readReceipt(id,seq){
    try{const data=await workbench('poll',{id});if(data.batch?.id!==id)throw Error('回执不匹配。');renderReceipt(data.batch,seq);}
    catch(e){if(seq===sequence)message.textContent=textError(e);}
  }
  async function history(){
    const game=list.game,seq=begin('发券记录');
    try{
      const home=await workbench('home');if(seq!==sequence)return;
      const prefix='RPG-'+(game==='456'?'D4':'POE2')+'-';
      const rows=home.batches.filter(b=>b.name.startsWith(prefix)&&b.importInfo?.source?.startsWith('RPG客户追踪 / '));
      message.textContent=games[game]+' · '+(rows.length?'共 '+rows.length+' 个发券批次。':'暂无发券批次。');
      for(const b of rows){
        const section=node('div',undefined,'receipt');
        section.append(node('strong',b.name),node('p',stamp(b.createdAt)+' · '+b.creator+' · '+b.count+' 个邮箱 · '+(stateNames[b.state]||b.state)),
          button('查看回执',()=>readReceipt(b.id,seq)));content.append(section);
      }
    }catch(e){if(seq===sequence)message.textContent=textError(e);}
  }
  el('issue').onclick=preview;el('batch-history').onclick=history;
  el('coupon-close').onclick=()=>dialog.close();dialog.oncancel=e=>{if(posting)e.preventDefault();};
  dialog.onclose=()=>{sequence++;clearTimeout(pollTimer);content.replaceChildren();};
})();
