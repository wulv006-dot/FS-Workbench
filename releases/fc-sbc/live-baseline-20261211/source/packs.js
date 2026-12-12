// 手动上架只覆盖本次。持久化参数从同一份定时设置读取。
const stepLabel = name => ({
  '③ 上架（含补 set_id）':'③ 上架与更新期次',
  '④ 拉取后台各区现价':'④ 读取各平台售价',
  '⑤ 一键添加水印':'⑤ 新商品添加水印',
  '⑥ 按 MMOEXP 取回最新每金币价':'⑥ 获取各平台金币价',
  '⑦ 用采集的金币价':'⑦ 匹配商品金币数',
  '⑧ 改价':'⑧ 更新 Packs 价格'
})[name] || name;
const byId = id => document.getElementById(id);
let listingDefaults = null;
function useDefaults() {
  if (!listingDefaults) return;
  for (const key of ['markup','pack_markup','base_fee']) byId(key).value = listingDefaults[key];
  updateExample();
}
function updateExample() {
  const value = key => byId(key).value || listingDefaults?.[key] || '';
  const sbc = value('markup'), pack = value('pack_markup'), fee = value('base_fee');
  byId('price-example').textContent = 'SBC 上架价 =（金币折算金额 + $' + fee + '）× ' + sbc +
    '　　Packs 上架价 = 金币折算金额 × ' + pack;
}
async function saveListingDefaults() {
  const msg = byId('defaults-state');
  const patch = {markup:byId('auto_markup').value,pack_markup:byId('auto_pack_markup').value,fee:byId('auto_fee').value};
  if (!(Number(patch.markup)>0 && Number(patch.pack_markup)>0 && patch.fee!=='' && Number(patch.fee)>=0)) {
    msg.textContent='系数应大于零，固定费用不能为负。'; return;
  }
  if (!autoLoadedOk) { msg.textContent='请重新读取自动维护设置。'; return; }
  const d = await api('/api/auto/save',patch);
  if (!d.ok) { msg.textContent=d.error||'保存失败'; return; }
  autoRender(d);
  listingDefaults = {markup:d.settings.markup,pack_markup:d.settings.pack_markup,base_fee:d.settings.fee};
  useDefaults();
  msg.textContent='已保存，手动上架页也已同步。';
}
function scheduleSummary(data) {
  const s = data.settings;
  byId('schedule-text').textContent='每天从 '+s.schedule_anchor+' 开始，每 '+s.schedule_interval_hours+' 小时一次';
  byId('listing-summary').textContent='SBC × '+(s.markup||listingDefaults?.markup||'默认')+
    '　固定费用 $'+(s.fee||listingDefaults?.base_fee||'默认')+'　Packs × '+(s.pack_markup||listingDefaults?.pack_markup||'默认');
}
document.addEventListener('sbc-schedule',e=>scheduleSummary(e.detail));
document.querySelectorAll('.price-fields input').forEach(n=>n.addEventListener('input',updateExample));

// 商品级覆盖与后台按模型保存的范围一致。现价、折扣和提交选择按站点及平台区分。
const isPack = () => byId('rp_mode').value==='pack';
let visiblePacks = [], packLoading = false;
const modelKey = r => r.model_id || 'goods-'+r.goods_id;
const platform = r => ({21587:'PS',21585:'Xbox',21589:'PC'})[r.aid] || r.area;
const money = v => v==null || v==='' ? '—' : '$'+esc(v);
function rpMarkupOf(r) { return r.markup_own ? r.markup : byId('rp_pack_markup').value; }
function rpRecalcOne(r) {
  r.target='';
  if (r.kind!=='Packs' || !r.live || r.bundle || !r.coins || !r.rate) return;
  const values=[r.coins,r.rate,rpMarkupOf(r)].map(v=>String(v).trim());
  if (!values.every(v=>/^\d+(\.\d+)?$/.test(v)&&Number(v)>0&&Number.isFinite(Number(v)))) return;
  // 与 repricer.compute_target 相同，十进制相乘后四舍五入到美分。
  let amount=100n, divisor=1n;
  for(const v of values) {
    amount*=BigInt(v.replace('.',''));
    divisor*=10n**BigInt((v.split('.')[1]||'').length);
  }
  const cents=(amount+divisor/2n)/divisor;
  if(cents>0n)r.target=String(cents/100n)+'.'+String(cents%100n).padStart(2,'0');
}
function changedPack(r) {return !!r.target && Number(r.unit_price)!==Number(r.target);}
function perCoin(value) {
  const [whole,part='']=String(value).split('.');
  const digits=whole.padStart(4,'0');
  return digits.slice(0,-3)+'.'+digits.slice(-3)+part;
}
function changeModel(id,field,value) {
  const selected=GGOODS.find(r=>r.goods_id===id);
  if(!selected)return;
  if(value!=='' && (!/^\d+(\.\d+)?$/.test(value)||!(Number(value)>0)||!Number.isFinite(Number(value))||
      (field==='coins'&&!Number.isInteger(Number(value))))) {
    alert('请输入正数，金币数必须为整数。');renderRp();return;
  }
  for (const r of GGOODS.filter(x=>modelKey(x)===modelKey(selected))) {
    r[field+'_edited']=true;
    if(field==='rate'){
      r.rate_own=!!value;
      r.rate=value?perCoin(value):r.platform_rate;
    } else {
      r[field]=value;
      if(field==='markup')r.markup_own=!!value;
    }
  }
  renderRp();
}
function filterPacks(){RP_SEL.clear();renderRp();}
function rpSelectAll(on) {
  RP_SEL.clear();
  if(on)visiblePacks.forEach(r=>RP_SEL.add(r.goods_id));
  renderRp();
}
function rpToggle(id,on) {
  if(on)RP_SEL.add(id);else RP_SEL.delete(id);
  rpPlan();
}
function rpPlan() {
  const selected=visiblePacks.filter(r=>RP_SEL.has(r.goods_id)), n=selected.filter(changedPack).length;
  byId('rp_all').checked=selected.length>0&&selected.length===visiblePacks.length;
  byId('rp_all').indeterminate=selected.length>0&&selected.length<visiblePacks.length;
  byId('rp_plan').textContent=selected.length?'已选 '+selected.length+' 条平台记录'+(isPack()?'，其中 '+n+' 条价格会改变。':'。'):'';
  byId('pack-apply').disabled=!n||packLoading;
}
function renderRp() {
  const search=byId('pack-query').value.trim().toLowerCase(), area=byId('pack-area').value, f=byId('pack-filter').value;
  GGOODS.forEach(rpRecalcOne);
  visiblePacks=GGOODS.filter(r=>(!isPack()||!r.bundle) && (!area||String(r.aid)===area) && r.title.toLowerCase().includes(search) &&
    (!isPack()||!f||(f==='changed'?changedPack(r):f==='own'?r.markup_own:!r.target)));
  const ids=new Set(visiblePacks.map(r=>r.goods_id));
  RP_SEL.forEach(id=>{if(!ids.has(id))RP_SEL.delete(id)});
  byId('rp_counts').textContent=new Set(visiblePacks.map(modelKey)).size+' 个商品，'+visiblePacks.length+' 条平台记录'+(isPack()?'，已排除 '+GGOODS.filter(r=>r.bundle).length+' 条 Bundle 绑定':'');
  byId('pack-formula').textContent='目标单价 = 金币数 ÷ 1,000 × 每千金币价格 × 系数。系数 1 表示按原价，1.1 表示加价 10%。';
  const cells=visiblePacks.map(r=>{
    const info=RP_ICON[r.model_id], id=r.goods_id;
    const thumb=info?.url?'<img class="rp-pic" loading="lazy" alt="" src="'+esc(info.url)+'">':'';
    const tag=info?.watermarked?'已加水印':'';
    const base='<tr><td><input type="checkbox" aria-label="选择 '+esc(r.title)+' '+esc(platform(r))+'" '+(RP_SEL.has(id)?'checked':'')+' onchange="rpToggle('+id+',this.checked)"></td>'+
      '<td><div class="pack-name">'+thumb+'<div><b>'+esc(r.title)+'</b><small>模型 '+esc(r.model_id)+'　'+tag+' '+rpProtectCell(r)+'</small></div></div></td>'+
      '<td>'+esc(platform(r))+'<small>'+(Number(r.site_id)===0?'全站模板':'站点 '+esc(r.site_id))+'</small></td>';
    if(!isPack())return base+'<td colspan="6">价格由 Admin 维护</td></tr>';
    const input=(key,value,label)=>'<input type="number" step="any" min="0" aria-label="'+label+' '+esc(r.title)+'" value="'+esc(value??'')+'" onchange="changeModel('+id+',\''+key+'\',this.value)">';
    const rate=r.rate?String(Number((Number(r.rate)*1000).toFixed(10))):'';
    return base+'<td>'+money(r.unit_price)+'</td><td>'+money(r.price)+'<small>按 '+esc(r.discount??'—')+'% 出售</small></td>'+
      '<td>'+input('coins',r.coins,'金币数')+'</td><td>'+input('rate',rate,'每千金币美元价')+'<small>'+(r.rate_own?'单品覆盖':'平台默认')+'</small></td>'+
      '<td>'+input('markup',rpMarkupOf(r),'价格系数')+'<small>'+(r.markup_own?'单品覆盖':'默认系数')+'</small></td>'+
      '<td><b class="'+(changedPack(r)?'price-change':'')+'">'+money(r.target)+'</b><small>'+(!r.target?'缺计价参数':changedPack(r)?'待调整':'无需调整')+'</small></td></tr>';
  });
  byId('rp_rows').innerHTML=cells.join('')||'<tr><td colspan="9">'+(GGOODS.length?'没有符合筛选条件的商品':'请先读取在售商品。')+'</td></tr>';
  const labels=Array.from(byId('pack-table').querySelectorAll('th'),n=>n.textContent);
  byId('rp_rows').querySelectorAll('tr').forEach(tr=>Array.from(tr.cells).forEach((td,i)=>{
    if(i>=3&&isPack())td.dataset.label=labels[i];
  }));
  rpPlan();
}
function resetPackScope(){
  GGOODS=[];RP_SEL.clear();
  for (const id of ['pack-control','pack-filter','pack-apply'])byId(id).hidden=!isPack();
  byId('pack-title').textContent=isPack()?'Packs 在售价格':byId('rp_mode').value==='sbc'?'SBC 在售图片':'Packs 和 Bundle 在售图片';
  byId('pack-intro').textContent=isPack()?'只调整折扣前的单价，Admin 保留原折扣。没有金币数的商品不会自动计价。':'商品图片在所有平台共用。SBC 由 Admin 调价，组合包在 Bundle 页调价。';
  byId('pack-table').classList.toggle('image-only',!isPack());
  renderRp();
}
byId('rp_site').onchange=byId('rp_mode').onchange=resetPackScope;
async function rpLoad(){
  if(packLoading)return;
  packLoading=true;
  const controls=['rp_site','rp_mode','rp_load'].map(byId);
  controls.forEach(b=>b.disabled=true);
  byId('rp_load').textContent='读取中…';
  try{
    resetPackScope();
    const d=await api('/api/goods',{kind:byId('rp_mode').value==='sbc'?'sbc':'pack',site:byId('rp_site').value});
    if(!d.ok)throw Error(d.error||'在售商品读取失败');
    GGOODS=d.rows||[];
    renderRp();
    rpLoadIcons(visiblePacks.map(r=>r.model_id),{fresh:true});
  }catch(err){byId('rp_plan').textContent=err.message}
  finally{controls.forEach(b=>b.disabled=false);packLoading=false;byId('rp_load').textContent='读取在售商品'}
}
async function rpFetchRates(){
  if(!GGOODS.length)return alert('请先读取在售商品。');
  const overwrite=GGOODS.some(r=>!r.bundle&&r.rate_own)&&confirm('同时将本次读取的所有普通 Packs 恢复为平台金币价？确定后会立即清除单品金币价。取消只刷新行情。');
  const d=await api('/api/rates',{force:true,overwrite_own:overwrite});
  if(!d.ok)return alert(d.error||'获取平台金币价失败');
  for(const r of GGOODS){
    const fresh=d.rates.find(x=>Number(x.aid)===r.aid)?.per_coin;
    if(!fresh)continue;
    r.platform_rate=fresh;
    if(!r.rate_own||overwrite){r.rate=fresh;r.rate_own=false;r.rate_edited=false;}
  }
  renderRp();
  alert(d.from_cache?'未能获取最新行情，当前使用缓存。':(d.warning||'已更新平台金币价。'));
}
async function rpFillCoins(){
  const d=await fetch(BASE+'/api/rows').then(r=>r.json());
  if(!d.ok||!d.rows?.length)return alert('请先在「采集与上架」读取或采集商品。');
  const costs=new Map();
  for(const r of d.rows.filter(r=>r.coins&&[9629,10255].includes(Number(r.cid)))){
    const key=normTitle(r.title);
    costs.set(key,costs.has(key)?null:r.coins);
  }
  let count=0;
  for(const r of GGOODS){
    const coins=costs.get(normTitle(r.title));
    if(!r.bundle&&coins){r.coins=coins;r.coins_edited=true;count++;}
  }
  renderRp();alert('已匹配 '+count+' 条平台记录。保存参数后生效。');
}
async function rpSaveSettings(){
  const pack_markup=byId('rp_pack_markup').value;
  if(!isPack()||!(Number(pack_markup)>0))return alert('请填写大于零的 Packs 系数。');
  const edits=new Map();
  for(const r of GGOODS.filter(r=>!r.bundle && r.kind==='Packs')){
    const it={model_id:r.model_id,title:r.title};
    if(r.coins_edited)it.coins=r.coins;
    if(r.rate_edited)it.rate=r.rate_own?r.rate:'';
    if(r.markup_edited)it.markup=r.markup_own?r.markup:'';
    if(Object.keys(it).length>2)edits.set(modelKey(r),it);
  }
  const d=await api('/api/settings/save',{pack_markup,items:[...edits.values()]});
  if(!d.ok)return alert(d.error||'保存失败');
  GGOODS.forEach(r=>{r.rate_edited=r.coins_edited=r.markup_edited=false});
  alert('已保存在售 Packs 系数和 '+edits.size+' 个商品的设置。没有提交改价。');
}
async function rpApply(){
  if(packLoading||!isPack())return;
  const sel=visiblePacks.filter(r=>RP_SEL.has(r.goods_id)&&changedPack(r));
  if(!sel.length)return;
  const lines=sel.map(r=>r.title+' / '+platform(r)+' / 站点 '+r.site_id+'　$'+r.unit_price+' → $'+r.target);
  if(!confirm('提交 '+sel.length+' 条 Packs 折扣前单价？原折扣不变。\n\n'+lines.join('\n')))return;
  byId('pack-apply').disabled=true;
  try{
    const d=await api('/api/reprice',{items:sel.map(r=>({goods_id:r.goods_id,price:r.target}))});
    if(!d.ok)return alert(d.error||'部分提交未确认，请到运行记录核查，勿重复提交。');
    alert('后台接受 '+d.changed+' 条改价，跳过 '+(d.skipped?.length||0)+' 条。将重新读取在售价。');
    await rpLoad();
  }catch(e){alert('请求结果未确认。请先重新读取在售价。')}
}