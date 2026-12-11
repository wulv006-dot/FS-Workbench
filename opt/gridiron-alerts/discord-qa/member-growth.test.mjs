import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {dayOf, queryDays, growthLedger, growthCard, installMemberGrowth, mainGuild, observeInviteGrowth} from './member-growth.mjs';

function memoryFiles(){
  const records=new Map();
  return {read(key){if(!records.has(key))throw Object.assign(new Error(),{code:'ENOENT'});return records.get(key);},write(key,value){records.set(key,value);}};
}
const base=Date.parse('2026-11-30T08:00:00Z');
const today=dayOf(base);
const member=(id, at=base)=>({guild_id:mainGuild,user:{id},joined_at:new Date(at).toISOString()});
test('GTA6 counts only its own invite and same-day exits once, and closes after Beijing midnight',async()=>{
  const files=memoryFiles(), ledger=growthLedger(files);
  const uses={GtaCode:0, OtherCode:0};
  const client={isReady:()=>true,rest:{get:async()=>Object.entries(uses).map(([code,uses])=>({code,uses}))}};
  const tracker=observeInviteGrowth({client,ledger,code:'GtaCode',warn:()=>assert.fail('unexpected warning')});
  const start=Date.parse('2026-11-30T16:00:00Z');
  await tracker.tick(start-30000);
  await tracker.tick(start);
  const join=async(id,code,at)=>{uses[code]++;await tracker.onEvent('GUILD_MEMBER_ADD',member(id,at),at);};
  const leave=(id,at)=>tracker.onEvent('GUILD_MEMBER_REMOVE',member(id),at);
  await join('gta','GtaCode',start+500);
  await leave('gta',start+1000);
  await join('gta','GtaCode',start+1500);
  await leave('gta',start+2000);
  await join('other','OtherCode',start+2500);
  await leave('other',start+3000);
  const gta=ledger.inviteTotals(dayOf(start));
  assert.equal(gta.people,1);
  assert.equal(gta.exits,1);
  const nextDay=start+86400000;
  for (let now=start+60000;now<nextDay;now+=60000) await tracker.tick(now);
  assert.match(growthCard(ledger,[dayOf(start)],nextDay,{gta6:true}).embeds[0].fields[0].value,/2026-12-01 ｜ — ｜ —/);
  await tracker.tick(nextDay);
  await leave('gta',nextDay+1000);
  assert.equal(ledger.inviteTotals(dayOf(nextDay)).exits,0);
  const section=growthCard(ledger,[dayOf(start),dayOf(nextDay)],nextDay,{gta6:true}).embeds[0].fields[0].value;
  assert.match(section,/2026-12-01 ｜ 1 ｜ 1/);
  assert.match(section,/2026-12-02 ｜ 0 ｜ 0/);
});
test('GTA6 drops ambiguous joins and flags unavailable invite permissions',async()=>{
  const ledger=growthLedger(memoryFiles());
  let reads=0, warnings=0;
  const client={isReady:()=>true,rest:{get:async()=>{
    reads++;
    if(reads>2) throw Object.assign(Error('Forbidden'),{status:403});
    return [{code:'GtaCode',uses:reads-1},{code:'OtherCode',uses:reads-1}];
  }}};
  const tracker=observeInviteGrowth({client,ledger,code:'GtaCode',warn:()=>warnings++});
  const start=Date.parse('2026-11-30T16:00:00Z');
  await tracker.tick(start-30000);
  await tracker.tick(start);
  await tracker.onEvent('GUILD_MEMBER_ADD',member('uncertain',start+1000),start+1000);
  assert.equal(ledger.inviteTotals(dayOf(start)).people,0);
  assert.equal(ledger.inviteTotals(dayOf(start)).partial,true);
  await tracker.onEvent('GUILD_MEMBER_ADD',member('forbidden',start+2000),start+2000);
  assert.equal(warnings,1);
});
test('GTA6 uses confirmed joins and FC27 receives all remaining accounts, both deduplicated',async()=>{
  const ledger=growthLedger(memoryFiles());
  const uses={FcCode:0,GtaCode:0,OtherCode:0};
  const client={isReady:()=>true,rest:{get:async()=>Object.entries(uses).map(([code,uses])=>({code,uses}))}};
  const codes={fc27:'FcCode',gta6:'GtaCode'};
  const tracker=observeInviteGrowth({client,ledger,codes,warn:()=>assert.fail('unexpected warning')});
  const start=Date.parse('2026-11-30T16:00:00Z');
  await tracker.tick(start-30000);
  await tracker.tick(start);
  const join=async(id,code,at)=>{
    if (code) uses[code]++;
    ledger.event('GUILD_MEMBER_ADD',member(id,at),at);
    await tracker.onEvent('GUILD_MEMBER_ADD',member(id,at),at);
  };
  const leave=async(id,at)=>{
    ledger.event('GUILD_MEMBER_REMOVE',member(id,at),at);
    await tracker.onEvent('GUILD_MEMBER_REMOVE',member(id,at),at);
  };
  await join('fc','FcCode',start+1000);
  await join('gta','GtaCode',start+2000);
  await leave('gta',start+3000);
  await join('gta','FcCode',start+4000);
  await join('other','OtherCode',start+5000);
  await join('unknown',null,start+6000);
  await leave('unknown',start+7000);
  const fields=growthCard(ledger,[dayOf(start)],start+8000,{inviteGames:Object.keys(codes)}).embeds[0].fields;
  assert.equal(fields[0].name,'FC27 默认归属 · 入群统计');
  assert.match(fields[0].value,/2026-12-01 ｜ 3 ｜ 1/);
  assert.equal(fields[1].name,'GTA6 专用邀请 · 入群统计');
  assert.match(fields[1].value,/2026-12-01 ｜ 1 ｜ 1/);
});
test('Beijing midnight and date validation',()=>{
  assert.equal(dayOf(Date.parse('2026-11-29T16:00:00Z')),today);
  assert.deepEqual(queryDays('2026-11-29','2026-11-30',today),['2026-11-29','2026-11-30']);
  for(const args of [['2026-02-30',''],['2026-10-31',today],['2026-12-01',''],[today,'2026-11-29']])assert.equal(queryDays(...args,today),null);
});

test('a confirmed rejoin carries a previously recorded same-day exit into the same campaign', () => {
  const ledger=growthLedger(memoryFiles());
  ledger.tick(base,true);
  const who=member('returning');
  ledger.event('GUILD_MEMBER_ADD',who,base);
  ledger.event('GUILD_MEMBER_REMOVE',who,base+1000);
  const again=member('returning',base+2000);
  ledger.event('GUILD_MEMBER_ADD',again,base+2000);
  ledger.inviteEvent('GUILD_MEMBER_ADD',again,base+2000,'gta6');
  ledger.inviteEvent('GUILD_MEMBER_REMOVE',again,base+3000,'gta6');
  assert.equal(ledger.inviteTotals(today).people,1);
  assert.equal(ledger.inviteTotals(today).exits,1);
});

test('overlapping joins invalidate the counter baseline before attributing later events',async()=>{
  const ledger=growthLedger(memoryFiles());
  let uses=0, finishRead;
  const counters=()=>[{code:'GtaCode',uses}];
  const client={isReady:()=>true,rest:{get:async()=>counters()}};
  const tracker=observeInviteGrowth({client,ledger,code:'GtaCode',warn:()=>assert.fail('unexpected warning')});
  await tracker.tick(base);
  client.rest.get=()=>new Promise(resolve=>{finishRead=resolve;});
  const first=tracker.onEvent('GUILD_MEMBER_ADD',member('first'),base);
  await tracker.onEvent('GUILD_MEMBER_ADD',member('second'),base+100);
  finishRead(counters());
  await first;
  uses++;
  client.rest.get=async()=>counters();
  await tracker.onEvent('GUILD_MEMBER_ADD',member('unrelated'),base+200);
  assert.equal(ledger.inviteTotals(today).people,0);
  await tracker.tick(base+300);
  uses++;
  await tracker.onEvent('GUILD_MEMBER_ADD',member('confirmed'),base+400);
  assert.equal(ledger.inviteTotals(today).people,1);
});
test('same day rejoin, duplicate join, bot, other guild, and persistence',()=>{
  const files=memoryFiles(),ledger=growthLedger(files);
  ledger.tick(base,true);
  const add=data=>ledger.event('GUILD_MEMBER_ADD',data,base+500);
  assert.equal(add(member('a')),true);
  assert.equal(add(member('a')),false);
  assert.equal(add({...member('b'),guild_id:'elsewhere'}),false);
  assert.equal(add({...member('b'),user:{id:'b',bot:true}}),false);
  ledger.event('GUILD_MEMBER_REMOVE',member('a'),base+1);
  assert.equal(ledger.event('GUILD_MEMBER_REMOVE',member('a'),base+2),false);
  assert.equal(add(member('a',base+3)),true);
  const {coverage,snapshotAdded,snapshotAt,exitDateUncertain,...totals} = growthLedger(files).totals(today);
  assert.deepEqual(totals,{
    people:1,joins:2,leaves:1,partial:true,exitPeople:1,likelyVoluntary:0,exitReviewOpen:true,
  });
  assert.equal(coverage[0].reason,'首次启动前无记录');
  assert.equal(snapshotAdded,0);
  assert.equal(snapshotAt,undefined);
  assert.equal(exitDateUncertain,false);
});
test('cross-midnight join replay follows joined_at and reconciled members are not counted twice',()=>{
  const ledger=growthLedger(memoryFiles());
  const midnight=Date.parse('2026-11-30T16:00:00Z');
  ledger.tick(midnight-2000,true);
  ledger.event('GUILD_MEMBER_ADD',member('already-seen',midnight-1000),midnight-1000);
  ledger.tick(midnight+1000,true,false,true);
  ledger.reconcile(today,new Set(['already-seen','snapshot-only','delayed']),midnight+300000);
  assert.equal(ledger.totals(today).people,3);
  assert.equal(ledger.totals(today).snapshotAdded,2);
  assert.equal(ledger.event('GUILD_MEMBER_ADD',member('delayed',midnight-500),midnight+310000),true);
  assert.equal(ledger.event('GUILD_MEMBER_ADD',member('delayed',midnight-500),midnight+311000),false);
  assert.equal(ledger.totals(today).people,3);
  assert.equal(ledger.totals(today).joins,2);
  assert.equal(ledger.totals(today).snapshotAdded,1);
  assert.equal(ledger.totals(dayOf(midnight)).people,0);
  assert.match(growthCard(ledger,[today],midnight+311000).embeds[0].description,/名单对账补回 1 人，事件记录 2 人/);
});
test('recovered gateway session is recorded without marking a new day incomplete',()=>{
  const ledger=growthLedger(memoryFiles());
  const midnight=Date.parse('2026-11-30T16:00:00Z');
  ledger.tick(midnight-30000,true);
  ledger.tick(midnight+100000,true,false,true);
  const recovered=ledger.totals(dayOf(midnight));
  assert.equal(recovered.partial,undefined);
  assert.equal(recovered.coverage[0].reason,'重连事件已补发');
  ledger.event('GUILD_MEMBER_REMOVE',member('late-exit'),midnight+100001,{uncertainExitTime:true});
  assert.equal(ledger.totals(dayOf(midnight)).exitDateUncertain,true);
  assert.equal(ledger.totals(dayOf(midnight)).exitPeople,0);
  assert.equal(ledger.pendingExits(midnight+400000).length,0);
});
test('exit and likely voluntary counts each count an account once per Beijing day',()=>{
  const files=memoryFiles();
  const first=growthLedger(files);
  first.tick(base,true);
  const firstExit=base+1000;
  const secondExit=base+61000;
  first.event('GUILD_MEMBER_ADD',member('same'),base);
  first.event('GUILD_MEMBER_REMOVE',member('same'),firstExit);
  first.event('GUILD_MEMBER_ADD',member('same',base+30000),base+30000);
  first.event('GUILD_MEMBER_REMOVE',member('same'),secondExit);
  first.event('GUILD_MEMBER_ADD',member('kicked'),base);
  first.event('GUILD_MEMBER_REMOVE',member('kicked'),secondExit);
  const ledger=growthLedger(files);
  assert.equal(ledger.totals(today).leaves,3);
  assert.equal(ledger.totals(today).exitPeople,2);
  assert.equal(ledger.pendingExits(base+2000).length,0);
  const kickId=((BigInt(secondExit)-1420070400000n)<<22n).toString();
  ledger.resolveExits(ledger.pendingExits(base+240000),[{id:kickId,action_type:20,target_id:'kicked'}]);
  assert.equal(ledger.totals(today).likelyVoluntary,1);
  const tomorrow=base+86400000;
  ledger.tick(tomorrow,true);
  ledger.event('GUILD_MEMBER_REMOVE',member('same'),tomorrow+1000);
  assert.equal(ledger.totals(dayOf(tomorrow)).exitPeople,0);
});
test('a member leaving for the first time the next day stays out of both days’ cohort exit counts',()=>{
  const ledger=growthLedger(memoryFiles());
  const midnight=Date.parse('2026-11-30T16:00:00Z');
  ledger.tick(midnight-3000,true);
  ledger.event('GUILD_MEMBER_ADD',member('overnight',midnight-1000),midnight-1000);
  ledger.tick(midnight+1000,true);
  ledger.event('GUILD_MEMBER_REMOVE',member('overnight',midnight-1000),midnight+2000);
  assert.equal(ledger.totals(dayOf(midnight-1)).exitPeople,0);
  assert.equal(ledger.totals(dayOf(midnight)).exitPeople,0);
  assert.equal(ledger.pendingExits(midnight+300000).length,0);
});
test('missing audit access and prune leave exit reasons unknown',()=>{
  const ledger=growthLedger(memoryFiles());
  ledger.tick(base,true);
  ledger.event('GUILD_MEMBER_ADD',member('a'),base);
  ledger.event('GUILD_MEMBER_ADD',member('b'),base);
  ledger.event('GUILD_MEMBER_REMOVE',member('a'),base+1000);
  ledger.resolveExits(ledger.pendingExits(base+121000),null);
  ledger.event('GUILD_MEMBER_REMOVE',member('b'),base+122000);
  const pruneId=((BigInt(base+122000)-1420070400000n)<<22n).toString();
  ledger.resolveExits(ledger.pendingExits(base+242001),[{id:pruneId,action_type:21,target_id:null}]);
  assert.equal(ledger.totals(today).exitPeople,2);
  assert.equal(ledger.totals(today).likelyVoluntary,0);
  assert.match(growthCard(ledger,[today],base).embeds[0].description,/待核/);
});
test('legacy exit event totals remain visible without inventing historical unique counts',()=>{
  const files=memoryFiles();
  files.write('club-member-growth-v1',JSON.stringify({
    salt:'legacy',lastReady:base,days:{[today]:{people:2,joins:2,leaves:4,members:{}}},
  }));
  const ledger=growthLedger(files);
  ledger.tick(base,true);
  assert.equal(ledger.totals(today).leaves,4);
  assert.equal(ledger.totals(today).exitPeople,undefined);
  assert.equal(ledger.totals(today).likelyVoluntary,undefined);
});
test('outage across midnight, no historical fabrication, and 30-day expiry',()=>{
  const ledger=growthLedger(memoryFiles());
  ledger.tick(base,true);
  assert.equal(ledger.totals('2026-11-29'),undefined);
  ledger.tick(base+dayOffset(2),true,true);
  assert.equal(ledger.totals('2026-12-01').partial,true);
  assert.equal(ledger.totals('2026-12-02').partial,true);
  ledger.tick(base+dayOffset(30),true);
  assert.equal(ledger.totals(today),undefined);
});
function dayOffset(days){return 86400000*days;}
test('shared card retains date selector and private history displays missing days',()=>{
  const ledger=growthLedger(memoryFiles());
  ledger.tick(base,true);
  const shared=growthCard(ledger,['2026-11-27','2026-11-28','2026-11-29',today],base,{shared:true});
  assert.equal(shared.components[0].components[0].custom_id,'membergrowth:date');
  assert.match(shared.embeds[0].fields[0].value,/11-27：60 人 · 11-28：47 人 · 11-29：45 人/);
  for(const date of ['11-27','11-28','11-29'])assert.match(shared.embeds[0].description,new RegExp(date+'  无记录'));
  const history=growthCard(ledger,['2026-11-29',today],base);
  assert.match(history.embeds[0].description,/无记录/);
  assert.deepEqual(history.components,[]);
});
test('gateway event reaches private date query and wrong channel cannot query',async()=>{
  const client=new EventEmitter();
  client.user={id:'1569187808864763924'};
  client.isReady=()=>true;
  const channelId='1518795532598907041';
  const feature=installMemberGrowth({client,files:memoryFiles(),channelId,memberIntent:true,clock:()=>base,warn:()=>{}});
  client.emit('clientReady');
  client.emit('raw',{t:'GUILD_MEMBER_ADD',d:member('one')});
  let reply;
  const i={customId:'membergrowth:submit',guildId:mainGuild,channelId,isButton:()=>false,isModalSubmit:()=>true,
    fields:{getTextInputValue:key=>key==='start'?today:''},reply:async body=>{reply=body;}};
  await feature.handle({...i,channelId:'unrelated'});
  assert.equal(reply,undefined);
  await feature.handle(i);
  assert.equal(reply.flags,64);
  assert.match(reply.embeds[0].description,/11-30  1  1  0  0/);
});
test('pins the shared message and edits the same message after restart',async()=>{
  const files=memoryFiles(), channelId='1518795532598907041';
  const calls=[];
  const boot=()=>{
    const client=new EventEmitter();
    client.user={id:'1569187808864763924'};
    client.isReady=()=>true;
    client.rest={
      get:async()=>({type:0,guild_id:mainGuild,permission_overwrites:[{id:mainGuild,type:0,deny:'1024'}]}),
      post:async path=>{calls.push(['post',path]);return{id:'message',pinned:false};},
      put:async path=>{calls.push(['put',path]);},
      patch:async path=>{calls.push(['patch',path]);return{id:'message',pinned:true};},
    };
    installMemberGrowth({client,files,channelId,memberIntent:true,clock:()=>base,warn:()=>{}});
    client.emit('clientReady');
  };
  boot();
  await new Promise(resolve=>setTimeout(resolve,1100));
  boot();
  await new Promise(resolve=>setTimeout(resolve,1100));
  assert.deepEqual(calls.map(([method])=>method),['post','put','patch']);
  assert.ok(calls.at(-1)[1].endsWith('/messages/message'));
});

test('delayed removal on the same day counts the person while leaving the reason open', () => {
  const ledger = growthLedger(memoryFiles());
  ledger.tick(base, true);
  ledger.event('GUILD_MEMBER_ADD', member('replay'), base);
  ledger.event('GUILD_MEMBER_REMOVE', member('replay'), base + 60000, {replayed: true});
  assert.equal(ledger.totals(today).exitPeople, 1);
  assert.equal(ledger.totals(today).exitReviewOpen, true);
  assert.deepEqual(ledger.pendingExits(base + 240000), []);
});

test('unfinished review only retains the account whose audit is pending', () => {
  const files = memoryFiles();
  const ledger = growthLedger(files);
  ledger.tick(base, true);
  for (const id of ['open', 'unrelated']) ledger.event('GUILD_MEMBER_ADD', member(id), base);
  ledger.event('GUILD_MEMBER_REMOVE', member('open'), base + 1000);
  ledger.tick(base + 2 * 86400000, true);
  const stored = () => JSON.parse(files.read('club-member-growth-v1')).days[today].members;
  assert.equal(Object.keys(stored()).length, 1);
  ledger.resolveExits(ledger.pendingExits(base + 2 * 86400000), null);
  ledger.tick(base + 2 * 86400000 + 30000, true);
  assert.equal(stored(), undefined);
});

test('an erased join cannot be counted again by the next snapshot', () => {
  const ledger = growthLedger(memoryFiles());
  ledger.tick(base, true);
  ledger.event('GUILD_MEMBER_ADD', member('deleted'), base);
  ledger.erase('deleted');
  ledger.reconcile(today, new Set(['deleted']), base + dayOffset(1));
  assert.equal(ledger.totals(today).people, 1);
});
