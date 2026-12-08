'use strict';

const fs=require('node:fs');
const path=require('node:path');
const http=require('node:http');
const {APP,GUILD,service}=require('./rewards.cjs');
const cards=require('./reward-card.cjs');
const SOCKET='/run/mmoexp-reward-notices/control.sock';
const textChannel=c=>[0,5].includes(c.type);

function discordAdapter(client) {
  function guild(){
    const g=client.guilds.cache.get(GUILD);
    if(!client.isReady() || client.user?.id!==APP || !g?.members.me)throw Error('MMOEXP_Bot 尚未连接官方服务器，请稍后刷新');
    return g;
  }
  function target(c){
    const g=guild(), ch=g.channels.cache.get(c.channel), r=g.roles.cache.get(c.role);
    if(!ch || !textChannel(ch) || !r || r.id===GUILD || r.managed)throw Error('频道或身份组已不可用，请重新选择');
    const perms=ch.permissionsFor(g.members.me);
    if(!perms?.has(['ViewChannel','SendMessages','EmbedLinks']))throw Error('机器人在所选频道需要查看、发送消息与嵌入链接权限');
    if(c.layout && !perms.has('AttachFiles'))throw Error('机器人在所选频道需要附加文件权限才能发送横幅');
    if(!r.mentionable && !perms.has('MentionEveryone'))throw Error('机器人在此频道无法提醒该身份组，请选择可提及的身份组或检查频道权限');
    return ch;
  }
  function options(){
    const g=guild();
    const channels=[...g.channels.cache.values()].filter(textChannel).filter(c=>c.permissionsFor(g.members.me)?.has(['ViewChannel','SendMessages','EmbedLinks'])).sort((a,b)=>a.rawPosition-b.rawPosition).map(c=>({id:c.id,name:(c.parent?.name?c.parent.name+' / ':'')+'#'+c.name,mention_all:c.permissionsFor(g.members.me).has('MentionEveryone')}));
    const roles=[...g.roles.cache.values()].filter(r=>r.id!==GUILD&&!r.managed).sort((a,b)=>b.position-a.position).map(r=>({id:r.id,name:r.name,mentionable:r.mentionable}));
    return {channels,roles};
  }
  async function post(ch,body,file){
    const files=file?[{name:file.name,data:await fs.promises.readFile(file.path)}]:undefined;
    return client.rest.post('/channels/'+ch.id+'/messages',{body,files});
  }
  async function preview(b){
    const g=guild(), ch=g.channels.cache.get(cards.PREVIEW_CHANNEL);
    const rules=ch?.permissionOverwrites.cache;
    if(!ch || ch.type!==0 || ch.parentId!==cards.PREVIEW_CATEGORY || !rules?.get(GUILD)?.deny.has('ViewChannel') ||
      rules.some(r=>r.allow.has('ViewChannel') && r.id!==APP && !g.roles.cache.get(r.id)?.permissions.has('Administrator')))
      throw Error('测试频道的私密权限有变化，请核对后重试');
    if(!ch.permissionsFor(g.members.me)?.has(['ViewChannel','SendMessages','AttachFiles','EmbedLinks']))throw Error('机器人缺少在测试频道发送横幅的权限');
    if(!/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(b.id) ||
      !cards.isCard(b.layout) || typeof b.title!=='string' || !b.title.trim() || b.title.length>150 ||
      typeof b.body!=='string' || !b.body.trim() || b.body.length>1500)throw Error('请先填写样卡标题和正文');
    const end=b.end??cards.monthEnd(Date.now());
    if(!Number.isSafeInteger(end) || end<=0 || end>8640000000000000)throw Error('截止时间无效');
    const draft={...cards.fields(b),id:b.id,title:b.title.trim(),body:b.body.trim(),end};
    const m=await post(ch,cards.card(draft,true),cards.bannerFile(draft.banner));
    return {message:m.id,channel:ch.id};
  }
  return {target,options,post,preview,
    recent:id=>client.rest.get('/channels/'+id+'/messages',{query:new URLSearchParams({limit:'100'})})};
}

function serve(engine,discord){
  const dir=path.dirname(SOCKET);
  fs.mkdirSync(dir,{recursive:true,mode:0o700});
  if(fs.existsSync(SOCKET))fs.unlinkSync(SOCKET);
  const control=http.createServer(async(req,res)=>{
    const send=(status,data)=>{res.writeHead(status,{'Content-Type':'application/json','Cache-Control':'no-store'});res.end(JSON.stringify(data));};
    try{
      if(req.url!=='/rewards')return send(404,{error:'未知操作'});
      if(req.method==='GET')return send(200,{ok:true,events:engine.list(),template:cards.preset,codeTemplate:cards.codeTemplate,...discord.options()});
      if(req.method!=='POST')return send(405,{error:'未知操作'});
      let body='';
      for await(const part of req){body+=part;if(body.length>16000)throw Error('表单内容过长');}
      const b=JSON.parse(body);
      if(b.action==='preview')return send(200,{ok:true,...await discord.preview(b)});
      let event;
      if(b.action==='save')event=await engine.save(b);
      else if(b.action==='close')event=engine.close(b);
      else throw Error('未知操作');
      return send(200,{ok:true,event});
    }catch(e){send(400,{ok:false,error:String(e.message).slice(0,220)});}
  });
  control.listen(SOCKET,()=>fs.chmodSync(SOCKET,0o600));
  return control;
}
function install(client){
  const storage=require('/opt/mmoexp-guardbot/secure-storage.js');
  const coupons=require('/opt/mmoexp-lucky-loot/coupon.cjs');
  const {email}=require('/opt/mmoexp-lucky-loot/core.cjs');
  const file=path.join(storage.root,'reward-notices.json');
  const read=()=>fs.existsSync(file)?JSON.parse(storage.readFileSync(file,'utf8')):{events:[]};
  const write=data=>storage.writeFileSync(file,JSON.stringify(data));
  const discord=discordAdapter(client);
  const engine=service({read,write,provider:{...coupons,email},discord});
  engine.recover();
  serve(engine,discord);
  client.on('interactionCreate',i=>{if(i.customId?.startsWith('reward:'))void engine.handle(i);});
  const tick=()=>{if(client.isReady())engine.tick().catch(()=>console.error('Reward scheduler needs review'));};
  setInterval(tick,5000).unref();
  client.once('clientReady',tick);
}
module.exports={install,discordAdapter,SOCKET};
