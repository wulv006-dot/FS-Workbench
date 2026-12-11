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
    inviteCoverage(now, partial = false, games = ['gta6']) {
      const date = dayOf(now);
      if (games.every(game=>{
        const current = state.days[date]?.[game];
        return current && (!partial || current.partial);
      })) return;
      update(next => {
        for (const game of games) {
          const counts = row(next,date)[game] ??= {people:0, exits:0, members:{}};
          if (partial) counts.partial = true;
        }
      });
    },
    inviteEvent(type, data, now, game = 'gta6') {
      const date = dayOf(now);
      const key = hash(date,data.user.id);
      const daily = state.days[date];
      const previous = daily?.[game]?.members?.[key];
      if (type === 'GUILD_MEMBER_REMOVE' && (!previous || previous.exited || previous.joined > now)) return;
      if (type === 'GUILD_MEMBER_ADD' && (daily?.fc27?.members?.[key] || daily?.gta6?.members?.[key])) return;
      update(next => {
        const counts = row(next,date)[game] ??= {people:0, exits:0, members:{}};
        if (type === 'GUILD_MEMBER_ADD') {
          const exited = daily?.members?.[key]?.sameDayExited === true;
          counts.members[key] = {joined:Date.parse(data.joined_at), exited};
          counts.people++;
          if (exited) counts.exits++;
        } else {
          counts.members[key].exited = true;
          counts.exits++;
        }
      });
    },
    inviteTotals(date, game = 'gta6') { return state.days[date]?.[game]; },
    inviteFinish(date, games = ['gta6']) {
      const open = games.filter(game=>state.days[date]?.[game] && !state.days[date][game].closed);
      if (open.length) update(next=>{for (const game of open) next.days[date][game].closed = true;});
    },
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
            if (members) {
              for (const [key, member] of Object.entries(members)) {
                if (!member.sameDayExitChecks?.length) delete members[key];
              }
              if (!Object.keys(members).length) delete next.days[date].members;
            }
            for (const game of ['gta6','fc27']) {
              if (next.days[date][game]) delete next.days[date][game].members;
            }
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
          if (counts.gta6?.members) delete counts.gta6.members[key];
          if (counts.fc27?.members) delete counts.fc27.members[key];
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
export function growthCard(ledger, dates, now, {shared=false, healthy=true, updateDelayed=false,
    gta6=false, inviteGames=gta6 ? ['gta6'] : []}={}) {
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
  const splitCampaigns = inviteGames.includes('fc27') && inviteGames.includes('gta6');
  const campaignLine = (date, game) => {
    const row = ledger.inviteTotals(date,game);
    if (!splitCampaigns) return row && !row.partial && (date===today || row.closed) ?
      `${date} ｜ ${row.people} ｜ ${row.exits}` : `${date} ｜ — ｜ —`;
    const all = ledger.totals(date);
    const gta = ledger.inviteTotals(date,'gta6');
    if (!all || !gta || gta.people>all.people) return `${date} ｜ — ｜ —`;
    const people = game==='gta6' ? gta.people : all.people-gta.people;
    const exits = game==='gta6' ? gta.exits : all.exitPeople-gta.exits;
    return `${date} ｜ ${people} ｜ ${Number.isInteger(exits) && exits>=0 && exits<=people ? exits : '—'}`;
  };
  return {
    embeds:[{
      title:shared?'📊 MMOEXP Official Club · 成员增长':'📊 成员增长 · '+dates[0]+(dates.length>1?' 至 '+dates.at(-1):''),
      color:healthy?0x5279df:0xd79d39,
      description:summary+'\x60\x60\x60\n日期   入群  加入  当日入群后退出  其中疑似主动\n'+lines.join('\n')+'\n\x60\x60\x60\n* 数据不完整。入群和当日入群后退出分别按账号当天去重。加入次数含名单补回的已知加入。\n疑似主动为审计日志未匹配到管理移除的账号。待核或 + 表示有退出未分类，— 表示缺少去重历史。'+notes,
      ...(shared || inviteGames.length ? {fields:[...(shared ? [{
        name:'历史补录 · 查询时仍在群的人数',
        value:'2026-11-27：60 人 · 11-28：47 人 · 11-29：45 人\n按入群日期统计，查询时间为 2026-11-30 11:06（北京时间）。排除机器人及查询前已退群的成员。此项不参与自动回填。',
      }] : []), ...inviteGames.map(game=>({
        name:splitCampaigns && game==='fc27' ? 'FC27 默认归属 · 入群统计' : game.toUpperCase()+' 专用邀请 · 入群统计',
        value:'日期 ｜ 入群 ｜ 当日入群后退出\n'+dates.map(date=>campaignLine(date,game)).join('\n')+
          (splitCampaigns ? (game==='fc27' ? '\n含其他邀请及来源不明的已记录入群。' : '\n仅含可确认的专用邀请入群。') : '\n— 表示未采集或邀请来源无法完整确认。'),
      }))]} : {}),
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

export function observeInviteGrowth({client, ledger, code, codes={gta6:code}, warn}) {
  const byCode = new Map(Object.entries(codes).map(([game,inviteCode])=>[inviteCode,game]));
  const games = [...byCode.values()];
  const mark = (at, partial) => ledger.inviteCoverage(at,partial,games);
  let baseline, active = false, running = false, generation = 0, overlapping = false;
  let warning = false, lastCheck, pendingJoin;
  const failed = now => {
    baseline = undefined;
    mark(now,true);
    if (!warning) warn('Campaign invite growth: invite counters are unavailable');
    warning = true;
  };
  async function snapshot() {
    const rows = await client.rest.get('/guilds/'+mainGuild+'/invites');
    if (!Array.isArray(rows) || rows.some(row=>typeof row.code!=='string' ||
        !Number.isSafeInteger(row.uses) || row.uses<0)) throw Error('Invalid invite counters');
    const uses = new Map(rows.map(row=>[row.code,row.uses]));
    if ([...byCode.keys()].some(inviteCode=>!uses.has(inviteCode))) throw Error('Configured campaign invite not found');
    return uses;
  }
  return {
    down(now) {
      if (active) mark(now,true);
      active = false;
      baseline = undefined;
      lastCheck = undefined;
      generation++;
    },
    async tick(now) {
      if (!client.isReady()) return;
      if (!active) {
        active = true;
        mark(now,true);
      } else if (baseline && !running) {
        if (lastCheck !== undefined) {
          if (now-lastCheck>75000) {
            mark(lastCheck,true);
            mark(now,true);
          } else if (dayOf(lastCheck)!==dayOf(now)) ledger.inviteFinish(dayOf(lastCheck),games);
        }
        mark(now);
        lastCheck = now;
      }
      if (baseline || running) return;
      running = true;
      overlapping = false;
      const started = generation;
      try {
        const fresh = await snapshot();
        if (generation===started && active && !overlapping) { baseline = fresh; warning = false; lastCheck = now; }
      } catch { if (generation===started && active) failed(now); }
      finally { running = false; }
    },
    async onEvent(type, data, now, {recorded=true, uncertainExitTime=false}={}) {
      if (data.guild_id!==mainGuild || !data.user?.id || data.user.bot) return;
      if (type==='GUILD_MEMBER_REMOVE') {
        if (uncertainExitTime) return;
        if (pendingJoin?.id===data.user.id) pendingJoin.exitAt ??= now;
        else {
          for (const game of games) ledger.inviteEvent(type,data,now,game);
          if (!active || !baseline) mark(now,true);
        }
        return;
      }
      const joined = Date.parse(data.joined_at);
      if (!recorded || running || !active || !baseline || !Number.isFinite(joined) || joined>now || dayOf(joined)!==dayOf(now)) {
        if (running) overlapping = true;
        baseline = undefined;
        mark(now,true);
        return;
      }
      running = true;
      overlapping = false;
      pendingJoin = {id:data.user.id};
      const started = generation;
      try {
        const fresh = await snapshot();
        if (generation!==started || !active) return;
        if (overlapping) {
          baseline = undefined;
          mark(now,true);
          return;
        }
        const previous = baseline;
        baseline = fresh;
        const changed = [...fresh].filter(([key,uses])=>(previous.get(key)??0)!==uses);
        const attributable = changed.length===1 && previous.has(changed[0][0]) &&
          changed[0][1]-previous.get(changed[0][0])===1 &&
          [...previous.keys()].every(key=>fresh.has(key));
        if (!attributable) mark(now,true);
        else if (byCode.has(changed[0][0])) {
          const game = byCode.get(changed[0][0]);
          ledger.inviteEvent(type,data,now,game);
          const {exitAt} = pendingJoin;
          if (exitAt!==undefined && dayOf(exitAt)===dayOf(now)) ledger.inviteEvent('GUILD_MEMBER_REMOVE',data,exitAt,game);
        }
        warning = false;
      } catch { if (generation===started && active) failed(now); }
      finally { running = false; pendingJoin = undefined; }
    },
  };
}

export function installMemberGrowth({client, files, channelId, memberIntent, warn, clock=Date.now,
    gta6InviteCode=process.env.CLUB_GTA6_INVITE_CODE, fc27InviteCode=process.env.CLUB_FC27_INVITE_CODE}) {
  if (!/^\d{17,20}$/.test(channelId||'') || !memberIntent) {
    if(channelId)warn('Member growth disabled: check channel ID and Server Members Intent');
    return;
  }
  let ledger;
  try { ledger = growthLedger(files); }
  catch { warn('Member growth disabled: failed to read encrypted statistics'); return; }
  const codes = Object.fromEntries(Object.entries({gta6:gta6InviteCode,fc27:fc27InviteCode})
    .filter(([,code])=>/^[A-Za-z0-9-]{5,32}$/.test(code || '')));
  const inviteGames = Object.keys(codes);
  const distinctCodes = new Set(Object.values(codes)).size===inviteGames.length;
  if (!distinctCodes) warn('Campaign invite growth disabled: each game needs a distinct invite');
  const inviteGrowth = inviteGames.length && distinctCodes ?
    observeInviteGrowth({client,ledger,codes,warn}) : undefined;
  let started=false, collectionFailed=false, updateDelayed=false, lastEdit=0, timer, busy=false;
  let disconnectedAt, lastReadyAt, recoverySignal, nextSnapshotAttempt=0, snapshotRunning=false;
  let reviewing=false, auditWarning=false;
  const fail=()=>{if(!collectionFailed)warn('Member growth event storage failed');collectionFailed=true;};
  const cardStatus=()=>({healthy:!collectionFailed && disconnectedAt===undefined,updateDelayed,
    inviteGames:inviteGrowth ? inviteGames : []});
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
    void inviteGrowth?.tick(now).catch(fail);
    schedule();
  }
  client.on('raw',packet=>{
    if(!started || !['GUILD_MEMBER_ADD','GUILD_MEMBER_REMOVE'].includes(packet.t))return;
    const now = clock();
    const uncertainExitTime = disconnectedAt!==undefined && dayOf(disconnectedAt)!==dayOf(now);
    try {
      const recorded = ledger.event(packet.t,packet.d,now,{uncertainExitTime,replayed:disconnectedAt!==undefined});
      if (recorded) schedule();
      void inviteGrowth?.onEvent(packet.t,packet.d,now,{recorded,uncertainExitTime}).then(schedule).catch(fail);
    } catch {fail();}
  });
  const disconnect=()=>{
    if (!started) return;
    disconnectedAt ??= lastReadyAt ?? clock();
    try { inviteGrowth?.down(disconnectedAt); } catch { fail(); }
  };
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
