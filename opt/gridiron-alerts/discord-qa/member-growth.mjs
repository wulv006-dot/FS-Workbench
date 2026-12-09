import {createHmac, randomBytes} from 'node:crypto';

const dayMs = 86400000;
const auditDelay = 120000;
const auditWindow = 15000;
const discordEpoch = 1420070400000n;
const auditTime = id => Number((BigInt(id)>>22n)+discordEpoch);
const record = 'club-member-growth-v1';
export const mainGuild = '1041923524601851914';
const appId = '1569187808864763924';
export const dayOf = ms => new Date(ms + 8 * 3600000).toISOString().slice(0, 10);
const dateMs = date => Date.parse(date + 'T00:00:00Z');
const daysEnding = (date, length) => Array.from({length}, (_, i) =>
  new Date(dateMs(date) - (length - 1 - i) * dayMs).toISOString().slice(0, 10));

export function queryDays(start, end, today) {
  const valid = value => /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    Number.isFinite(dateMs(value)) && new Date(dateMs(value)).toISOString().slice(0, 10) === value;
  end ||= start;
  if (!valid(start) || !valid(end) || start > end || end > today) return null;
  const length = (dateMs(end) - dateMs(start)) / dayMs + 1;
  return length <= 30 ? daysEnding(end, length) : null;
}

export function growthLedger(files) {
  let state;
  try { state = JSON.parse(files.read(record)); }
  catch (error) {
    if (error.code !== 'ENOENT') throw error;
    state = {days:{}, salt:randomBytes(32).toString('hex')};
  }
  const update = fn => {
    const next = structuredClone(state);
    fn(next);
    files.write(record, JSON.stringify(next));
    state = next;
  };
  const hash = (date,id) => createHmac('sha256',state.salt).update(date+':'+id).digest('hex');
  const row = (next,date) => next.days[date] ??= {people:0, joins:0, leaves:0, members:{}};
  const startExitCounts = counts => {
    if (counts.sameDayExitPeople !== undefined) return;
    counts.sameDayExitPeople = 0;
    counts.sameDayLikelyVoluntary = 0;
    counts.legacySameDayExits = counts.leaves > 0;
  };
  const markCoverage = (next,from,to,reason,complete) => {
    for (const date of daysEnding(dayOf(to),30).filter(day=>day>=dayOf(from))) {
      const counts = row(next,date);
      if (!complete) counts.partial = true;
      const start = dateMs(date)-8*3600000;
      const entry = {from:Math.max(start,from),to:Math.min(start+dayMs,to),reason};
      counts.coverage = [...(counts.coverage ?? []).slice(-4),entry];
    }
  };
  return {
    tick(now, ready, gap = false, resumed = false) {
      update(next => {
        const today = dayOf(now);
        const retained = daysEnding(today,30);
        if (ready || next.lastReady) {
          const counts = row(next,today);
          counts.reconcilable ??= counts.people===0;
          startExitCounts(counts);
        }
        if (resumed && !gap && next.lastReady) {
          markCoverage(next,next.lastReady,now,'重连事件已补发',true);
        } else if (ready && (!next.lastReady || gap || now-next.lastReady > 75000)) {
          const from = next.lastReady ?? dateMs(today)-8*3600000;
          markCoverage(next,from,now,next.lastReady ? '事件覆盖待核' : '首次启动前无记录',false);
        }
        if (ready) next.lastReady = now;
        for (const date of Object.keys(next.days)) {
          if (!retained.includes(date)) delete next.days[date];
          else if (date < daysEnding(today,2)[0]) {
            const members = next.days[date].members;
            if (!members) continue;
            for (const [key, member] of Object.entries(members)) {
              if (!member.sameDayExitChecks?.length) delete members[key];
            }
            if (!Object.keys(members).length) delete next.days[date].members;
          }
        }
      });
    },
    event(type, data, now, {uncertainExitTime=false, replayed=false}={}) {
      if (data.guild_id !== mainGuild || !data.user?.id || data.user.bot) return false;
      if (!['GUILD_MEMBER_ADD','GUILD_MEMBER_REMOVE'].includes(type)) return false;
      const joined = Date.parse(data.joined_at);
      const today = dayOf(now);
      const date = type==='GUILD_MEMBER_ADD' && Number.isFinite(joined) ? dayOf(joined) : today;
      if (type==='GUILD_MEMBER_ADD' && (!Number.isFinite(joined) || joined>now ||
          !daysEnding(today,2).includes(date) ||
          (date!==today && state.days[date] && !state.days[date].members))) return false;
      const key = hash(date,data.user.id);
      const previous = state.days[date]?.members?.[key];
      if (type === 'GUILD_MEMBER_ADD' ? (previous?.joined ?? -1)>=joined : previous?.left) return false;
      update(next => {
        const counts = row(next,date);
        counts.reconcilable ??= counts.people===0;
        const member = (counts.members ??= {})[key] ??= {};
        if (type === 'GUILD_MEMBER_ADD') {
          if (member.snapshot) {
            delete member.snapshot;
            counts.snapshotAdded--;
          } else if (!member.joined) counts.people++;
          member.joined = joined;
          member.left = false;
          counts.joins++;
        } else {
          startExitCounts(counts);
          member.left = true;
          if (uncertainExitTime) {
            counts.partial = true;
            counts.exitDateUncertain = true;
            row(next,daysEnding(today,2)[0]).partial = true;
          } else if (member.joined !== undefined && member.joined <= now) {
            if (!member.sameDayExited) counts.sameDayExitPeople++;
            member.sameDayExited = true;
            // A replay gives us the day but not the original time for audit matching.
            if (replayed) counts.uncertainSameDayExits = true;
            else (member.sameDayExitChecks ??= []).push(now);
          }
          counts.leaves++;
        }
      });
      return true;
    },
    needsSnapshot(date) {
      const counts = state.days[date];
      return !!(counts?.reconcilable && counts.members && !counts.snapshotAt);
    },
    reconcile(date, accounts, now) {
      if (!this.needsSnapshot(date)) return;
      update(next=>{
        const counts = next.days[date];
        counts.snapshotAdded ??= 0;
        for (const id of accounts) {
          const key = hash(date,id);
          const member = counts.members[key] ??= {};
          if (member.joined || member.snapshot) continue;
          member.snapshot = true;
          counts.snapshotAdded++;
          counts.people++;
        }
        counts.snapshotAt = now;
      });
    },
    pendingExits(now) {
      return Object.entries(state.days).flatMap(([date,counts])=>
        Object.entries(counts.members ?? {}).flatMap(([key,member])=>
          (member.sameDayExitChecks ?? []).filter(at=>at<=now-auditDelay).map(at=>({date,key,at}))));
    },
    resolveExits(pending, auditEntries) {
      if (!pending.length) return;
      const interventions = auditEntries
        ?.filter(entry=>[20,21,22].includes(entry.action_type))
        .map(entry=>({
          type:entry.action_type,
          target:entry.target_id,
          at:auditTime(entry.id),
        }));
      update(next=>{
        for (const {date,key,at} of pending) {
          const counts = next.days[date];
          const member = counts?.members?.[key];
          if (!member?.sameDayExitChecks?.includes(at)) continue;
          member.sameDayExitChecks = member.sameDayExitChecks.filter(time=>time!==at);
          const near = interventions?.filter(entry=>Math.abs(entry.at-at)<=auditWindow);
          if (near?.some(entry=>entry.target && hash(date,entry.target)===key)) continue;
          if (!near || near.some(entry=>entry.type===21)) {
            counts.uncertainSameDayExits = true;
          } else if (!member.sameDayLikelyVoluntary) {
            member.sameDayLikelyVoluntary = true;
            counts.sameDayLikelyVoluntary++;
          }
        }
      });
    },
    erase(id) {
      update(next => {
        for (const [date, counts] of Object.entries(next.days)) {
          const key = hash(date, id);
          const member = counts.members?.[key];
          if (!member) continue;
          // The aggregate survives erasure, so a later snapshot cannot safely deduplicate this day.
          if (member.joined !== undefined || member.snapshot) counts.reconcilable = false;
          if (member.sameDayExitChecks?.length) counts.uncertainSameDayExits = true;
          delete counts.members[key];
        }
      });
    },
    totals(date) {
      const counts = state.days[date];
      return counts && {
        people:counts.people, joins:counts.joins, leaves:counts.leaves, partial:counts.partial,
        coverage:counts.coverage ?? [],
        snapshotAdded:counts.snapshotAdded ?? 0,
        snapshotAt:counts.snapshotAt,
        exitDateUncertain:counts.exitDateUncertain === true,
        exitPeople:counts.legacySameDayExits ? undefined : counts.sameDayExitPeople,
        likelyVoluntary:counts.legacySameDayExits ? undefined : counts.sameDayLikelyVoluntary,
        exitReviewOpen:counts.uncertainSameDayExits === true || Object.values(counts.members ?? {}).some(member=>member.sameDayExitChecks?.length),
      };
    },
    messageId:()=>state.messageId,
    saveMessage:id=>update(next=>{next.messageId=id;}),
  };
}

const prefix = 'membergrowth:';
const button = {type:1,components:[{type:2,style:1,custom_id:prefix+'date',label:'选日期'}]};
const shown = value => value ?? '—';
const voluntaryShown = row => row.likelyVoluntary === undefined ? '—' :
  row.exitReviewOpen ? (row.likelyVoluntary ? row.likelyVoluntary+'+' : '待核') : row.likelyVoluntary;
const shortTime = time=>new Date(time+8*3600000).toISOString().slice(11,16);
export function growthCard(ledger, dates, now, {shared=false, healthy=true, updateDelayed=false}={}) {
  const today = dayOf(now);
  const current = ledger.totals(today);
  const lines = dates.map(date=>{
    const row=ledger.totals(date);
    return row ? `${date.slice(5)}  ${row.people}  ${row.joins+row.snapshotAdded}  ${shown(row.exitPeople)}  ${voluntaryShown(row)}${row.partial?'  *':''}` : `${date.slice(5)}  无记录`;
  });
  const summary = shared && current
    ? `**今日入群 ${current.people} 人　｜　当日入群后退出 ${shown(current.exitPeople)} 人　｜　其中疑似主动 ${voluntaryShown(current)}**\n\n` : '';
  const details = dates.flatMap(date=>{
    const row = ledger.totals(date);
    if (!row) return [];
    const check = row.snapshotAt ? `名单对账补回 ${row.snapshotAdded} 人，事件记录 ${row.people-row.snapshotAdded} 人` : '';
    const coverage = row.coverage.map(({from,to,reason})=>`${shortTime(from)}–${dayOf(to)!==date?'24:00':shortTime(to)} ${reason}`).join('，');
    const uncertainty = row.exitDateUncertain ? '有跨日补发退出，归属日期待核' : '';
    return check || coverage || uncertainty ? [date.slice(5)+' '+[check,coverage,uncertainty].filter(Boolean).join(' · ')] : [];
  });
  const notes = details.length ? '\n\n**覆盖与对账**\n'+details.join('\n').slice(0,1650) : '';
  return {
    embeds:[{
      title:shared?'📊 MMOEXP Official Club · 成员增长':'📊 成员增长 · '+dates[0]+(dates.length>1?' 至 '+dates.at(-1):''),
      color:healthy?0x5279df:0xd79d39,
      description:summary+'\x60\x60\x60\n日期   入群  加入  当日入群后退出  其中疑似主动\n'+lines.join('\n')+'\n\x60\x60\x60\n* 数据不完整。入群和当日入群后退出分别按账号当天去重。加入次数含名单补回的已知加入。\n疑似主动为审计日志未匹配到管理移除的账号。待核或 + 表示有退出未分类，— 表示缺少去重历史。'+notes,
      ...(shared ? {fields:[{
        name:'历史补录 · 查询时仍在群的人数',
        value:'2026-11-27：60 人 · 11-28：47 人 · 11-29：45 人\n按入群日期统计，查询时间为 2026-11-30 11:06（北京时间）。排除机器人及查询前已退群的成员。此项不参与自动回填。',
      }]} : {}),
      footer:{text:'北京时间 UTC+8 · '+(updateDelayed?'卡片刷新曾延迟 · ':'')+(healthy?'更新于 ':'采集待核 · 检查于 ')+new Date(now).toLocaleString('sv-SE',{timeZone:'Asia/Shanghai'})},
    }],
    components:shared?[button]:[],
    allowed_mentions:{parse:[]},
  };
}

async function readExitAudit(client, pending, now) {
  const start = pending.reduce((min,exit)=>Math.min(min,exit.at),now)-auditWindow;
  let before = ((BigInt(now+1)-discordEpoch)<<22n).toString();
  const entries = [];
  for (let page=0;page<5;page++) {
    const query = new URLSearchParams({limit:'100',before});
    const result = await client.rest.get('/guilds/'+mainGuild+'/audit-logs',{query});
    const batch = result.audit_log_entries;
    if (!Array.isArray(batch)) throw Error('Invalid Discord audit log response');
    entries.push(...batch.filter(entry=>auditTime(entry.id)>=start));
    if (batch.length<100 || auditTime(batch.at(-1).id)<start) return entries;
    before = batch.at(-1).id;
  }
  throw Error('Discord audit log window could not be covered');
}

async function snapshotAccounts(client, date) {
  const accounts = new Set();
  let after = '0';
  for (;;) {
    const query = new URLSearchParams({limit:'1000',after});
    const members = await client.rest.get('/guilds/'+mainGuild+'/members',{query});
    if (!Array.isArray(members) || members.some(member=>!member.user?.id)) throw Error('Invalid Discord member list');
    for (const {user,joined_at} of members) {
      const joined = Date.parse(joined_at);
      if (!user.bot && Number.isFinite(joined) && dayOf(joined)===date) accounts.add(user.id);
    }
    if (members.length<1000) return accounts;
    const cursor = members.at(-1).user.id;
    if (BigInt(cursor)<=BigInt(after)) throw Error('Discord member list cursor did not advance');
    after = cursor;
  }
}

export function installMemberGrowth({client, files, channelId, memberIntent, warn, clock=Date.now}) {
  if (!/^\d{17,20}$/.test(channelId||'') || !memberIntent) {
    if(channelId)warn('Member growth disabled: check channel ID and Server Members Intent');
    return;
  }
  let ledger;
  try { ledger = growthLedger(files); }
  catch { warn('Member growth disabled: failed to read encrypted statistics'); return; }
  let started=false, collectionFailed=false, updateDelayed=false, lastEdit=0, timer, busy=false;
  let disconnectedAt, lastReadyAt, recoverySignal, nextSnapshotAttempt=0, snapshotRunning=false;
  let reviewing=false, auditWarning=false;
  const fail=()=>{if(!collectionFailed)warn('Member growth event storage failed');collectionFailed=true;};
  const cardStatus=()=>({healthy:!collectionFailed && disconnectedAt===undefined,updateDelayed});
  async function reconcileYesterday() {
    const now = clock();
    const [yesterday,today] = daysEnding(dayOf(now),2);
    const midnight = dateMs(today)-8*3600000;
    if (snapshotRunning || now<nextSnapshotAttempt || now-midnight<300000 || !ledger.needsSnapshot(yesterday)) return;
    snapshotRunning=true;
    nextSnapshotAttempt=now+900000;
    try {
      const accounts = await snapshotAccounts(client,yesterday);
      ledger.reconcile(yesterday,accounts,clock());
      schedule();
    } catch {
      warn('Member growth: member snapshot could not be reconciled');
    } finally {
      snapshotRunning=false;
    }
  }
  async function classifyExits() {
    if (reviewing || !client.isReady()) return;
    const now = clock();
    const pending = ledger.pendingExits(now);
    if (!pending.length) return;
    reviewing=true;
    try {
      ledger.resolveExits(pending,await readExitAudit(client,pending,now));
      auditWarning=false;
    } catch (error) {
      const forbidden = error.status===403 || Number(error.code)===50013;
      const unresolved = forbidden ? pending : pending.filter(exit=>now-exit.at>=600000);
      try { ledger.resolveExits(unresolved,null); } catch { fail(); }
      if (forbidden && !auditWarning) {
        warn('Member growth: View Audit Log unavailable; exit reasons left unclassified');
        auditWarning=true;
      }
    } finally {
      reviewing=false;
      schedule();
    }
  }
  async function refresh() {
    if(busy || !started || !client.isReady())return;
    busy=true;
    try {
      const channel=await client.rest.get('/channels/'+channelId);
      const everyone=channel.permission_overwrites?.find(item=>item.id===mainGuild && item.type===0);
      if(channel.guild_id!==mainGuild || channel.type!==0 || !(BigInt(everyone?.deny||0)&1024n))
        throw Error('Growth channel must deny View Channel to everyone');
      const now=clock();
      const payload=growthCard(ledger,daysEnding(dayOf(now),7),now,{shared:true,...cardStatus()});
      const collection='/channels/'+channelId+'/messages';
      let message;
      const id=ledger.messageId();
      if(id)try { message=await client.rest.patch(collection+'/'+id,{body:payload}); }
      catch(error){if(Number(error.code)!==10008)throw error;}
      if(!message){
        message=await client.rest.post(collection,{body:{...payload,nonce:'growth-'+channelId.slice(-14),enforce_nonce:true}});
        ledger.saveMessage(message.id);
      }
      if(!message.pinned)await client.rest.put('/channels/'+channelId+'/pins/'+message.id);
      lastEdit=clock();
      updateDelayed=false;
    } catch {
      if (!updateDelayed) warn('Member growth card refresh failed');
      updateDelayed=true;
    }
    finally {busy=false;}
  }
  function schedule(){
    if(timer)return;
    timer=setTimeout(()=>{timer=null;void refresh();},Math.max(1000,5000-(clock()-lastEdit)));
    timer.unref?.();
  }
  function heartbeat(recovery){
    if(!started)return;
    recoverySignal = recovery ?? recoverySignal;
    const ready = client.isReady();
    const now = clock();
    if (!ready || (disconnectedAt!==undefined && !recoverySignal)) return;
    try {
      ledger.tick(now,true,recoverySignal==='fresh'||collectionFailed,recoverySignal==='resumed');
      lastReadyAt=now;
      disconnectedAt=undefined;
      recoverySignal=undefined;
      collectionFailed=false;
    } catch {fail();}
    void classifyExits();
    void reconcileYesterday();
    schedule();
  }
  client.on('raw',packet=>{
    if(!started || !['GUILD_MEMBER_ADD','GUILD_MEMBER_REMOVE'].includes(packet.t))return;
    const now = clock();
    const uncertainExitTime = disconnectedAt!==undefined && dayOf(disconnectedAt)!==dayOf(now);
    try {if(ledger.event(packet.t,packet.d,now,{uncertainExitTime,replayed:disconnectedAt!==undefined}))schedule();}catch{fail();}
  });
  const disconnect=()=>{if(started)disconnectedAt ??= lastReadyAt ?? clock();};
  client.on('shardDisconnect',disconnect);
  client.on('shardReconnecting',disconnect);
  client.on('invalidated',disconnect);
  client.on('shardResume',()=>heartbeat('resumed'));
  client.on('shardReady',()=>{if(disconnectedAt!==undefined)heartbeat('fresh');});
  client.on('clientReady',()=>{
    if(client.user.id!==appId)return;
    started=true;
    heartbeat('fresh');
  });
  setInterval(heartbeat,30000).unref?.();
  return {
    erase:ledger.erase,
    async handle(i) {
      if(!i.customId?.startsWith(prefix))return false;
      if(i.guildId!==mainGuild || i.channelId!==channelId || !started)return true;
      if(i.isButton() && i.customId===prefix+'date'){
        await i.showModal({custom_id:prefix+'submit',title:'查询成员增长 · 北京时间',components:[
          {type:1,components:[{type:4,custom_id:'start',label:'日期或开始日期（YYYY-MM-DD）',style:1,max_length:10,required:true}]},
          {type:1,components:[{type:4,custom_id:'end',label:'结束日期（查单日可留空）',style:1,max_length:10,required:false}]},
        ]});
      } else if(i.isModalSubmit() && i.customId===prefix+'submit'){
        const now=clock();
        const dates=queryDays(i.fields.getTextInputValue('start').trim(),i.fields.getTextInputValue('end').trim(),dayOf(now));
        await i.reply({...(dates?growthCard(ledger,dates,now,cardStatus()):{content:'请输入有效日期，范围最多 30 天，结束日期不能晚于今天。'}),flags:64});
      }
      return true;
    },
  };
}
