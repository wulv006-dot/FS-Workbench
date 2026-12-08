const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),os=require('node:os'),crypto=require('node:crypto');
const dir=fs.mkdtempSync(path.join(os.tmpdir(),'loot-integration-'));
process.env.LOOT_DATA=dir;process.env.LOOT_KEY=path.join(dir,'key');fs.writeFileSync(process.env.LOOT_KEY,crypto.randomBytes(32));
const A=require('../app.cjs'),coupon=require('../coupon.cjs'),C=require('../core.cjs');
const http=require('node:http'),{once}=require('node:events'),{Store}=require('../store.cjs');
const uid='111111111111111111',ch='1570346273330954270';let now=1800000000000,posts=0,grants=0;
Date.now=()=>now;
A.client.isReady=()=>true;
const m={id:uid,user:{bot:false,createdTimestamp:now-90*86400000},pending:false,joinedTimestamp:now-20*86400000,permissions:{has:()=>true},roles:{cache:new Map()}};
const channel={id:ch,type:0,isTextBased:()=>true,permissionsFor:()=>({has:()=>true}),permissionOverwrites:{cache:new Map([[C.GUILD,{deny:{has:()=>true}}]])}};
A.client.guilds.fetch=async()=>({members:{fetch:async()=>m,fetchMe:async()=>m},channels:{fetch:async()=>channel},roles:{cache:new Map()}});
const snapshot={id:1365,title:'test',fetch_scene:4,status:1,site_id:0,game_id:1367,days:30};coupon.detail=async()=>structuredClone(snapshot);
global.fetch=async(url,opts)=>{assert(url.startsWith('https://discord.com/api/v10/channels/'));if(opts.method==='POST'){posts++;return {ok:true,status:200,json:async()=>({id:String(100+posts)})};}return {ok:true,status:200,json:async()=>[]};};
function raw(){return {title:'Integration',content:'Test activity',channel_id:ch,chat_channel_id:ch,test_only:true,min_account_days:0,mode:'button',start_at:now-1000,end_at:now+20000,draw_at:now+20001,prizes:[{type:'coupon',label:'$5 coupon',quantity:1,coupon_id:1365}]};}
const entrant=()=>({id:uid,bot:false,pending:false,admin:true,roles:[],created_at:now-86400000,joined_at:now-86400000});
test('scheduled → open → drawn persists and never repeats announcements',async()=>{const {campaign}=await A.api('POST','/save',raw());await A.api('POST','/schedule',{id:campaign.id});assert.equal(A.store.data.campaigns[campaign.id].status,'open');assert.equal(posts,1);A.store.update(s=>C.join(s.campaigns[campaign.id],{id:uid,bot:false,pending:false,admin:true,roles:[],created_at:now-86400000,joined_at:now-86400000},now));now+=21000;await A.tick();assert.equal(A.store.data.campaigns[campaign.id].status,'drawn');assert.equal(posts,2);await A.tick();assert.equal(posts,2);});
test('claim has durable admission and duplicate clicks issue only once',async()=>{const cid=Object.keys(A.store.data.campaigns)[0];coupon.grant=async()=>{assert.equal(A.store.read().campaigns[cid].winners[0].state,'dispatching');grants++;await new Promise(r=>setTimeout(r,20));return {state:'confirmed',member_coupon_id:'123',reason:'Issued'};};const results=await Promise.allSettled([A.claim(cid,uid,'test@example.com'),A.claim(cid,uid,'test@example.com')]);assert.equal(grants,1);assert.equal(results.filter(x=>x.status==='fulfilled').length,1);await A.claim(cid,uid,'test@example.com');assert.equal(grants,1);assert.equal(A.store.read().campaigns[cid].winners[0].state,'confirmed');assert(!JSON.stringify(await A.api('GET','/status')).includes('test@example.com'));});
test('timeout / restart marks unknown and never automatically reissues',async()=>{const {campaign}=await A.api('POST','/save',raw());await A.api('POST','/schedule',{id:campaign.id});A.store.update(s=>C.join(s.campaigns[campaign.id],{id:uid,bot:false,pending:false,admin:true,roles:[],created_at:now-86400000,joined_at:now-86400000},now));now+=21000;await A.tick();coupon.grant=async()=>{grants++;throw Error('timeout');};await A.claim(campaign.id,uid,'second@example.com');const before=grants;await A.claim(campaign.id,uid,'second@example.com');assert.equal(grants,before);assert.equal(A.store.data.campaigns[campaign.id].winners[0].state,'unknown');A.store.update(s=>s.campaigns[campaign.id].winners[0].state='dispatching');A.recoverState();assert.equal(A.store.read().campaigns[campaign.id].winners[0].state,'unknown');});
test('expired offline schedule does not send old promotions',async()=>{const {campaign}=await A.api('POST','/save',raw());A.store.update(s=>s.campaigns[campaign.id].status='scheduled');const before=posts;now+=30000;await A.tick();assert.equal(posts,before);assert.equal(A.store.data.campaigns[campaign.id].status,'expired');});
test('scheduled rules freeze and test cannot point to a public channel',async()=>{await assert.rejects(A.api('POST','/save',{...raw(),channel_id:'333333333333333333'}));const {campaign}=await A.api('POST','/save',raw());await A.api('POST','/schedule',{id:campaign.id});await assert.rejects(A.api('POST','/save',{...raw(),id:campaign.id}));});
test('claim template change prevents any financial write',async()=>{const {campaign}=await A.api('POST','/save',raw());await A.api('POST','/schedule',{id:campaign.id});A.store.update(s=>C.join(s.campaigns[campaign.id],{id:uid,bot:false,pending:false,admin:true,roles:[],created_at:now-86400000,joined_at:now-86400000},now));now+=21000;await A.tick();coupon.detail=async()=>({...snapshot,game_id:9999});const before=grants;await assert.rejects(A.claim(campaign.id,uid,'third@example.com'));assert.equal(grants,before);});
test('manual reward email is available only through the explicit admin recipient action',async()=>{const r=raw();r.prizes=[{type:'manual',label:'Game reward',quantity:1}];const {campaign}=await A.api('POST','/save',r);await A.api('POST','/schedule',{id:campaign.id});A.store.update(s=>C.join(s.campaigns[campaign.id],{id:uid,bot:false,pending:false,admin:true,roles:[],created_at:now-86400000,joined_at:now-86400000},now));now+=21000;await A.tick();await A.claim(campaign.id,uid,'manual@example.com');const w=A.store.data.campaigns[campaign.id].winners[0];assert(!JSON.stringify(await A.api('GET','/status')).includes('manual@example.com'));assert.equal((await A.api('POST','/recipient',{id:campaign.id,claim_id:w.claim_id})).email,'manual@example.com');await A.api('POST','/manual',{id:campaign.id,claim_id:w.claim_id});assert.equal(A.store.read().campaigns[campaign.id].winners[0].state,'manual_delivered');const couponCampaign=Object.values(A.store.data.campaigns).find(c=>c.prizes[0].type==='coupon'&&c.winners.length);await assert.rejects(A.api('POST','/recipient',{id:couponCampaign.id,claim_id:couponCampaign.winners[0].claim_id}));});
test('concurrent join clicks immediately qualify once and announce only once, including after restart',async()=>{now+=2000;const {campaign}=await A.api('POST','/save',{...raw(),announce_join:true});await A.api('POST','/schedule',{id:campaign.id});const before=posts;await Promise.all([A.joinCampaign(campaign.id,entrant()),A.joinCampaign(campaign.id,entrant())]);const c=A.store.read().campaigns[campaign.id];assert(C.qualified(c,c.entries[uid]));assert.equal(c.entries[uid].count,0);assert.equal(c.entries[uid].announcement.state,'sent');assert.equal(posts,before+1);A.recoverState();now+=2000;await A.joinCampaign(campaign.id,entrant());assert.equal(posts,before+1);});
test('announcement timeout never removes entry or blindly retries after restart',async()=>{now+=2000;const {campaign}=await A.api('POST','/save',{...raw(),announce_join:true});await A.api('POST','/schedule',{id:campaign.id});const oldFetch=global.fetch;let tries=0;global.fetch=async()=>{tries++;throw Error('timeout');};try{await A.joinCampaign(campaign.id,entrant());assert.equal(A.store.read().campaigns[campaign.id].entries[uid].announcement.state,'unknown');A.recoverState();now+=2000;await A.joinCampaign(campaign.id,entrant());await A.flushAnnouncements();assert.equal(tries,1);assert(C.qualified(A.store.data.campaigns[campaign.id],A.store.data.campaigns[campaign.id].entries[uid]));}finally{global.fetch=oldFetch;}});
test('test broadcasts cannot escape private channel and failed eligibility cannot announce',async()=>{await assert.rejects(A.api('POST','/save',{...raw(),announce_join:true,announcement_channel_id:'444444444444444444'}));const {campaign}=await A.api('POST','/save',{...raw(),announce_join:true});await A.api('POST','/schedule',{id:campaign.id});const before=posts;await assert.rejects(A.joinCampaign(campaign.id,{...entrant(),admin:false}));assert.equal(posts,before);assert.equal(A.store.data.campaigns[campaign.id].entries[uid],undefined);});
test('pinning is explicit and requires only the dedicated pin permission',async()=>{const old=channel.permissionsFor;channel.permissionsFor=()=>({has:bits=>bits!==(1n<<51n)});try{const {campaign}=await A.api('POST','/save',{...raw(),pin_message:true});await assert.rejects(A.api('POST','/schedule',{id:campaign.id}),/置顶/);assert.equal(A.store.data.campaigns[campaign.id].status,'draft');}finally{channel.permissionsFor=old;}const {campaign}=await A.api('POST','/save',{...raw(),pin_message:true});await A.api('POST','/schedule',{id:campaign.id});assert.equal(A.store.data.campaigns[campaign.id].pin_state,'pinned');});
test('message reconciliation uses hidden button identity and never another activity or author',async()=>{const c=Object.values(A.store.data.campaigns).find(x=>x.status==='open');A.store.update(s=>s.campaigns[c.id].start_message={state:'unknown'});const original=global.fetch;global.fetch=async()=>({ok:true,status:200,json:async()=>[{id:'wrong-user',author:{id:'other'},components:[{components:[{custom_id:'ll:join:'+c.id}]}]},{id:'wrong-activity',author:{id:'1570345932699074611'},components:[{components:[{custom_id:'ll:join:other'}]}]},{id:'match',author:{id:'1570345932699074611'},components:[{components:[{custom_id:'ll:join:'+c.id}]}]}]});try{await A.api('POST','/reconcile',{id:c.id});assert.equal(A.store.data.campaigns[c.id].start_message.id,'match');}finally{global.fetch=original;}});

test('rapid chat progress coalesces in one async fsync and duplicate messages stay clean',async()=>{
 const {campaign}=await A.api('POST','/save',{
  ...raw(),mode:'chat',messages_required:5,cooldown_seconds:10,end_at:now+60000,draw_at:now+60001
 });
 await A.api('POST','/schedule',{id:campaign.id});
 A.store.update(s=>{s.campaigns[campaign.id].weekly_discount={enabled:true,mode:'fixed8',
  snapshots:[null,null,null,{code:'offline-weekly'}],expires_at:now+90000};});
 const initial=A.store.revision;
 for(let i=0;i<5;i++){
  now+=10000;
  const message={id:String(i),guildId:C.GUILD,channelId:ch,author:m.user,member:m,
   type:0,createdTimestamp:now,content:'',mentions:{users:new Map()}};
  A.client.emit('messageCreate',message);
  A.client.emit('messageCreate',message);
 }
 assert.equal(A.store.revision,initial+5);
 assert.equal(A.store.data.campaigns[campaign.id].entries[uid].count,5);
 assert.equal(A.store.data.campaigns[campaign.id].entries[uid].weekly_discount.percent,8);
 assert.equal(A.store.read().campaigns[campaign.id].entries[uid],undefined);
 let syncs=0,opens=0;
 const open=fs.promises.open;
 fs.promises.open=async(...args)=>{
  const fd=await open(...args);
  const sync=fd.sync.bind(fd);
  opens++;
  fd.sync=()=>{syncs++;return sync();};
  return fd;
 };
 try{
  await new Promise((resolve,reject)=>{
   const onError=A.store.onProgressError;
   const deadline=setTimeout(()=>reject(Error('Progress flush did not run')),5000);
   const flush=A.store.flushProgress.bind(A.store);
   A.store.onProgressError=reject;
   A.store.flushProgress=()=>flush().then(resolve,reject).finally(()=>{
    clearTimeout(deadline);A.store.flushProgress=flush;A.store.onProgressError=onError;
   });
  });
  assert.equal(opens,1);
  assert.equal(syncs,1);
  assert.equal(A.store.read().campaigns[campaign.id].entries[uid].count,5);
 }finally{fs.promises.open=open;}
 await A.api('POST','/cancel',{id:campaign.id});
});

test('critical commit and shutdown flush fence off an older async snapshot',async()=>{
 const store=new Store(path.join(dir,'fence.enc'),process.env.LOOT_KEY);
 store.update(s=>s.settings.count=0);
 store.recordProgress(s=>++s.settings.count);
 const inFlight=store.flushProgress();
 store.recordProgress(s=>++s.settings.count);
 store.update(s=>s.settings.winner='winner');
 assert.deepEqual(store.read().settings,{count:2,winner:'winner'});
 await inFlight;
 assert.deepEqual(store.read().settings,{count:2,winner:'winner'});
 store.recordProgress(s=>++s.settings.count);
 store.flushProgressSync();
 assert.deepEqual(store.read().settings,{count:3,winner:'winner'});
});

test('draw verifies the shuffled prefix only and durably records ordered winners',async()=>{
 const {campaign}=await A.api('POST','/save',{...raw(),prizes:[{type:'manual',label:'Reward',quantity:2}]});
 await A.api('POST','/schedule',{id:campaign.id});
 A.store.update(s=>{
  const c=s.campaigns[campaign.id];
  for(let n=0;n<1000;n++)C.join(c,{...entrant(),id:String(BigInt(uid)+BigInt(n))},now);
 });
 const expected=C.drawOrder(A.store.data.campaigns[campaign.id]);
 const original=A.client.guilds.fetch, lookups=[];
 const guild=await original();
 const target=A.store.data.campaigns[campaign.id];
 guild.members.fetch=async({user,force})=>{
  assert.equal(force,true);
  lookups.push(user);
  if(lookups.length===1)throw Object.assign(Error('left guild'),{code:10007});
  return {...m,id:user};
 };
 // Exclude other scheduled draws from this fixture.
 A.store.update(s=>{for(const c of Object.values(s.campaigns))if(c.id!==campaign.id&&['open','closed'].includes(c.status))c.status='cancelled';});
 A.client.guilds.fetch=async()=>guild;
 now=target.draw_at+1;
 try{await A.tick();}finally{A.client.guilds.fetch=original;}
 assert.deepEqual(lookups,expected.entrants.slice(0,3));
 const drawn=A.store.read().campaigns[campaign.id];
 assert.deepEqual(drawn.winners.map(w=>w.user_id),expected.entrants.slice(1,3));
 assert.equal(drawn.candidate_hash,expected.hash);
 assert.equal(drawn.candidate_count,1000);
});

test('status responds with an empty 304 and changes ETag after a mutation',async()=>{
 A.server.listen(0,'127.0.0.1');
 await once(A.server,'listening');
 const status=etag=>new Promise((resolve,reject)=>{
  http.get({host:'127.0.0.1',port:A.server.address().port,path:'/status',
   headers:etag?{'If-None-Match':etag}:{}},res=>{
    let body='';res.on('data',chunk=>body+=chunk);
    res.on('end',()=>resolve({code:res.statusCode,headers:res.headers,body}));
   }).on('error',reject);
 });
 try{
  const first=await status();
  assert.equal(first.code,200);
  assert.ok(first.headers.etag);
  now+=10000;await A.tick();
  const same=await status(first.headers.etag);
  assert.equal(same.code,304);
  assert.equal(same.body,'');
  assert.equal(same.headers.etag,first.headers.etag);
  await A.api('POST','/save',raw());
  const changed=await status(first.headers.etag);
  assert.equal(changed.code,200);
  assert.notEqual(changed.headers.etag,first.headers.etag);
 }finally{await new Promise(resolve=>A.server.close(resolve));}
});

test('weekly draw excludes recent winners while verifying only the shuffled prefix',async()=>{
 const weeklyChannel=require('../metrics.cjs').CHANNEL;
 const active={...C.normalize({...raw(),title:'#003 Weekly giveaway',channel_id:weeklyChannel,
  test_only:false},now),id:'weekly-three',status:'closed',seed:'offline-seed',entries:{},winners:[],
  start_message:{state:'sent',id:'123'}};
 const recent={...active,id:'weekly-two',weekly_draw_episode:2,status:'drawn',
  result_message:{state:'sent'},result_notice:{state:'sent'},winners:[{user_id:uid,state:'confirmed'}]};
 for(let n=0;n<300;n++)active.entries[String(BigInt(uid)+BigInt(n))]={joined:true};
 const candidates=new Set(Object.keys(active.entries).filter(id=>id!==uid));
 const expected=C.drawOrder(active,candidates);
 A.store.update(s=>{for(const c of Object.values(s.campaigns))if(['open','closed'].includes(c.status))c.status='cancelled';
  s.campaigns[recent.id]=recent;s.campaigns[active.id]=active;});
 const original=A.client.guilds.fetch,lookups=[],guild=await original();
 guild.members.fetch=async({user})=>{lookups.push(user);return {...m,id:user};};
 A.client.guilds.fetch=async()=>guild;
 now=active.draw_at+1;
 try{await A.tick();}finally{A.client.guilds.fetch=original;}
 const drawn=A.store.read().campaigns[active.id];
 assert.deepEqual(lookups,[uid,expected.entrants[0]]);
 assert.equal(drawn.winners[0].user_id,expected.entrants[0]);
 assert.equal(drawn.candidate_count,299);
 assert.equal(drawn.cooldown_excluded_count,1);
});
