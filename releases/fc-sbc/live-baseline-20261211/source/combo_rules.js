// 所有金额都保留源精度，最后一步才按美分四舍五入。JS 与离线预览共用。
const ComboRules = (() => {
  const platforms = ['PS','XBOX','PC'];
  const defaults = () => ({bands:[{below:'2',k:200},{below:'4',k:100}],service:'1',factor:'1',target:10,overrides:{}});
  const scale = 100000000n;
  function fixed(value) {
    const s=String(value);
    if(!/^\d{1,8}(\.\d{1,8})?$/.test(s)) throw Error('请输入有效的正数，最多 8 位小数。');
    const [whole,fraction='']=s.split('.');
    const n=BigInt(whole)*scale+BigInt(fraction.padEnd(8,'0'));
    if(n<=0n) throw Error('价格和系数必须大于零。');
    return n;
  }
  function usd(amount,divisor=scale){
    const cents=(amount*100n+divisor/2n)/divisor;
    if(cents<=0n) throw Error('组合价不足一美分，请核对系数。');
    return (cents/100n)+'.'+String(cents%100n).padStart(2,'0');
  }
  function plan(data,policy,locked={}) {
    if(data.site!==266) throw Error('仅支持 MMOEXP 主站。');
    const service=fixed(policy.service), factor=fixed(policy.factor);
    const available=Object.keys(data.tiers.PS).map(Number).filter(k=>
      platforms.every(p=>Number(data.tiers[p][k])>0)).sort((a,b)=>a-b);
    let lower=0n;
    const bands=policy.bands.map(b=>{
      const ceiling=fixed(b.below);
      if(ceiling<=lower) throw Error('每档上限必须高于上一档。');
      lower=ceiling;
      return {ceiling,k:b.k};
    });
    if(!bands.length) throw Error('请保留至少一档。');
    const anchors={}, standard=[], combos=[], paired=[];
    const rows=data.rows.map((raw,index)=>{
      const id=raw.sid, item={...raw,index,k:0};
      if(raw.issue)return item;
      const highest=platforms.reduce((p,q)=>fixed(raw.prices[p])>=fixed(raw.prices[q])?p:q);
      item.highest=highest;
      const anchor=locked[id]??raw.prices[highest];
      anchors[id]=anchor;
      item.anchor=anchor;
      const automatic=bands.find(b=>fixed(anchor)<b.ceiling)?.k??0;
      item.manual=Object.hasOwn(policy.overrides,id);
      item.k=item.manual?policy.overrides[id]:(raw.trial_k??automatic);
      const single={...item,combo:false,totals:{}};
      for(const p of platforms)single.totals[p]=usd(fixed(raw.prices[p]));
      if(!item.k){standard.push(single);return item}
      if(!available.includes(item.k)){
        item.issue='三平台缺少完整的 '+item.k+'K 实价档';
        standard.push(single);return item;
      }
      const totals={}, savings={};
      for(const p of platforms) {
        const sum=fixed(raw.prices[p])*service+fixed(data.tiers[p][item.k])*scale;
        totals[p]=usd(sum*factor,scale**3n);
        const separate=fixed(usd(fixed(raw.prices[p])+fixed(data.tiers[p][item.k])));
        const saved=separate-fixed(totals[p]);
        savings[p]=saved>0n ? Number(saved*100n/separate) : 0;
      }
      item.totals=totals;
      item.savings=savings;
      paired.push(single);
      const name=item.combo_name||item.title;
      combos.push({...item,combo:true,title:'[SBC + '+item.k+'K Coins] '+name,
        description:'Full completion of '+name+' plus '+(item.k*1000).toLocaleString('en-US')+
          ' additional FC 27 Coins per purchase. The additional coins are yours to keep after the SBC is completed.'});
      return item;
    });
    const shop=[...combos,...standard,...paired];
    shop.forEach((x,i)=>{x.rank=i+1});
    return {rows,combos,standard,shop,anchors,available};
  }
  return {plan,defaults,platforms};
})();
if(typeof module!=='undefined' && module.exports)module.exports=ComboRules;
