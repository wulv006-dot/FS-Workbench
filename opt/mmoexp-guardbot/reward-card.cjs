'use strict';
const path=require('node:path');
const fs=require('node:fs');
const PREVIEW_CHANNEL='1572871084410150953';
const PREVIEW_CATEGORY='1572870572608852039';
const preset=Object.freeze({
  key:'d4-cache-v1',
  title:'Channel-Exclusive Rewards for Diablo IV S16 & the Next PoE2 League',
  body:"Still pushing the Pit in Season 16? Already picking a league starter for Path of Exile 2? We've set aside two perks just for members of this channel. Claim your discount code and account coupon below.",
  tool:'https://www.mmoexp.com/events/D4-Build-Shop.html'
});
const codeTemplate=Object.freeze({
  key:'d4-code-10-v1',title:preset.title,tool:preset.tool,
  body:"Still pushing the Pit in Season 16? Already picking a league starter for Path of Exile 2? Members of this channel can take 10% off eligible MMOEXP orders. Tap the tag below to reveal your code privately."
});
const isCodeOnly=layout=>layout===codeTemplate.key;
const isCard=layout=>layout===preset.key || isCodeOnly(layout);
function monthEnd(start) {
  const beijing=new Date(start+8*3600000);
  return Date.UTC(beijing.getUTCFullYear(),beijing.getUTCMonth()+1,1)-8*3600000;
}
function bannerPath(key) {
  if(key==='default')return path.join(__dirname,'d4-channel-banner.png');
  if(!/^[a-f0-9]{64}$/.test(key) || typeof key!=='string')throw Error('请重新上传活动横幅');
  return path.join('/opt/bot-console/data/reward-banners',key+'.jpg');
}
function bannerFile(key) {
  const filename=key==='default'?'d4-channel-banner.png':'channel-banner.jpg';
  return {name:filename,path:bannerPath(key)};
}
function fields(b) {
  if(!b.layout)return {layout:'',banner:''};
  if(!isCard(b.layout))throw Error('未知卡片模板');
  const banner=b.banner || 'default';
  if(!fs.existsSync(bannerPath(banner)))throw Error('找不到横幅，请重新上传');
  return {layout:b.layout,banner};
}
const display=content=>({type:10,content});
function card(c,preview=false) {
  const only=isCodeOnly(c.layout);
  const id=preview?(only?'preview-code':'preview'):c.id, file=bannerFile(c.banner);
  const deadline=Math.floor((c.end-1)/1000);
  const row={type:1,components:[
    {type:2,style:1,emoji:{name:'🏷️'},label:only?'Get My 10% Off Code':'Get My Code',custom_id:'reward:code:'+id},
    ...(only?[]:[{type:2,style:3,emoji:{name:'🎟️'},label:'Claim My Coupon',custom_id:'reward:coupon:'+id}]),
    {type:2,style:5,emoji:{name:'🛠️'},label:'D4 Build Shop',url:preset.tool}
  ]};
  const group={type:17,accent_color:0xD0A365,components:[
    display('-# MMOEXP  /  COMMUNITY REWARDS\n# '+c.title.replace(/\s+/g,' ')),
    {type:12,items:[{media:{url:'attachment://'+file.name},description:'Diablo IV channel event banner'}]},
    display(c.body),
    {type:14,divider:true,spacing:1},
    display(only?'**How to use your code**\nEnter it at MMOEXP checkout to apply your 10% member discount.':'**Member discount code**\nReveal your code in a private reply, then enter it at MMOEXP checkout.\n\n**Account coupon**\nEnter the email linked to your MMOEXP account to claim your coupon.'),
    display('-# For Diablo IV gear and affixes, see the D4 Build Shop below.'),
    display((only?'**Use your code by**':'**Both rewards are available through**')+' <t:'+deadline+':F>.'),
    row
  ]};
  return {flags:32768,components:preview?[group]:[display('<@&'+c.role+'>'),group],
    allowed_mentions:preview?{parse:[]}:{parse:[],roles:[c.role]},
    attachments:[{id:'0',filename:file.name,description:'Diablo IV channel event banner'}],
    nonce:c.id.replaceAll('-','').slice(0,24),enforce_nonce:true};
}
module.exports={preset,codeTemplate,isCard,isCodeOnly,PREVIEW_CHANNEL,PREVIEW_CATEGORY,monthEnd,bannerFile,fields,card};
