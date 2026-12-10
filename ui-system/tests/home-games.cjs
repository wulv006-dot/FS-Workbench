'use strict';
// Multi-game home overview: adapter table, URL/session parsing, per-game request isolation
// and the one estimate shared by the cards and the goal ring. No network, no DOM.
const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const G = require('../modules/native/g1/home-motion-games.js');

const UI = path.join(__dirname, '..');
// December 2026 published management projects (profile keys only; no business values).
const MANAGEMENT_PROJECTS = ['MAPLESTORY_CLASSIC','COD_MW4','ARC_RAIDERS','MONOPOLY_GO','GTA_5_6','ROB_RUN','FC27','NFL27','CFB27',
  'MLB26','NBA2K27','POE','POE2','SKULL_AND_BONES','LAST_EPOCH','ARCHEAGE_CHRONICLES','D4','D2R','DARK_AND_DARKER','ODIN','WOW_FOREVER','AION2'];
const policy = {
  shift: (d, n) => new Date(Date.parse(d + 'T00:00:00Z') + n * 86400000).toISOString().slice(0, 10),
  selection: (mode, custom, min, max, anchor) => ({start: policy.shift(anchor, -Number(mode)), end: policy.shift(anchor, -1), grain: 'day'})
};

test('adapter table: unique keys, hot games complete, every management project mapped', () => {
  const keys = G.HOME_GAMES.map(g => g.key);
  assert.equal(new Set(keys).size, keys.length);
  assert.equal(G.HOME_GAMES[0].key, 'ALL');
  assert.equal(G.HOME_GAMES[0].profile, 'MMOEXP');
  assert.deepEqual(G.HOME_HOT, ['FC27','POE2','D4','AION2','WOW_FOREVER']);
  for (const key of G.HOME_HOT) {
    const g = G.homeGame(key);
    assert.ok(g?.profile && Number.isInteger(g.adminGameId) && g.name && ['platform','site'].includes(g.split), key);
  }
  for (const g of G.HOME_GAMES.filter(x => x.key !== 'ALL')) {
    assert.ok(G.HOME_TEAMS[g.team], g.key + ' team');
    if (g.profile) assert.ok(Number.isInteger(g.adminGameId) && g.split, g.key + ' live fields');
    else assert.equal(g.split, null, g.key + ' unlinked games have no data split');
  }
  const ids = G.HOME_GAMES.filter(g => g.adminGameId).map(g => g.adminGameId);
  assert.equal(new Set(ids).size, ids.length, 'one Admin game id per adapter');
  for (const project of MANAGEMENT_PROJECTS) assert.ok(G.homeGame(project), project + ' missing from adapter table');
  // Only FC27 has a platform split and the FC shipping trend in this phase.
  assert.deepEqual(G.HOME_GAMES.filter(g => g.split === 'platform').map(g => g.key), ['FC27']);
});

test('adapter tools are registered as shell shortcuts', () => {
  const prepare = fs.readFileSync(path.join(UI, 'prepare_home_motion.py'), 'utf8');
  const shortcuts = prepare.split('SHORTCUTS_NEW = (')[1].split('\n\n')[0];
  for (const id of [...G.HOME_TOOLS.sports, ...G.HOME_TOOLS.rpg, ...G.HOME_TOOLS.base]) assert.ok(shortcuts.includes("['" + id + "'"), id);
});

test('URL parsing: URL first, then session memory, then 全站 · 昨天; range=today falls back to 昨天', () => {
  const stored = JSON.stringify({game: 'AION2', range: 'week'});
  assert.deepEqual(G.HOME_RANGES.map(r => r[0]), ['yesterday','week','month']);
  assert.deepEqual(G.homeParseView('?game=D4', null), {game: 'D4', range: 'yesterday', invalidGame: null});
  assert.deepEqual(G.homeParseView('?game=d4&range=month', stored), {game: 'D4', range: 'month', invalidGame: null});
  assert.deepEqual(G.homeParseView('?game=wow_forever&range=week', null), {game: 'WOW_FOREVER', range: 'week', invalidGame: null});
  assert.deepEqual(G.homeParseView('?game=FC27&range=today', null), {game: 'FC27', range: 'yesterday', invalidGame: null});
  assert.deepEqual(G.homeParseView('', stored), {game: 'AION2', range: 'week', invalidGame: null});
  assert.deepEqual(G.homeParseView('?theme=dark', stored), {game: 'AION2', range: 'week', invalidGame: null});
  assert.deepEqual(G.homeParseView('', null), {game: 'ALL', range: 'yesterday', invalidGame: null});
  assert.deepEqual(G.homeParseView('', '{broken'), {game: 'ALL', range: 'yesterday', invalidGame: null});
  assert.deepEqual(G.homeParseView('', JSON.stringify({game: 'NOPE', range: 'today'})), {game: 'ALL', range: 'yesterday', invalidGame: null});
  assert.deepEqual(G.homeParseView('?game=NOPE&range=week', stored), {game: 'ALL', range: 'week', invalidGame: 'NOPE'});
  assert.deepEqual(G.homeParseView('?game=ROB_RUN', null), {game: 'ALL', range: 'yesterday', invalidGame: 'ROB_RUN'});
  assert.deepEqual(G.homeParseView('?range=forever', stored), {game: 'ALL', range: 'yesterday', invalidGame: null});
  assert.equal(G.homeParseView('?game=' + 'x'.repeat(200), null).invalidGame.length, 40);
  assert.equal(G.homeViewSearch('?theme=dark&game=FC27', {game: 'D4', range: 'month'}), '?theme=dark&game=D4&range=month');
});

test('dates close at yesterday: 昨天 hourly 00:00–23:00, 近 7 天 D-7..D-1, 本月 M-01..D-1, empty on the 1st', () => {
  const day = '2026-12-10';
  const y = G.homeDates('yesterday', day, policy);
  assert.deepEqual(y.dates, {start: '2026-12-09', end: '2026-12-09', grain: 'day'});
  assert.deepEqual(y.fc, {start: '2026-12-09 00:00', end: '2026-12-09 23:00', grain: 'hour'});
  assert.deepEqual(G.homeDates('week', day, policy).dates, {start: '2026-12-03', end: '2026-12-09', grain: 'day'});
  assert.deepEqual(G.homeDates('month', day, policy).dates, {start: '2026-12-01', end: '2026-12-09', grain: 'day'});
  assert.equal(G.homeDates('month', day, policy).period, '12-01 至 12-09');
  const first = G.homeDates('month', '2027-01-01', policy);
  assert.equal(first.empty, true);
  assert.equal(first.previous, '2026-12');
  assert.equal(first.dates, null);
  assert.deepEqual(G.homeDates('yesterday', '2027-01-01', policy).dates, {start: '2026-12-31', end: '2026-12-31', grain: 'day'});
  assert.equal(G.homePreviousMonthHref('D4', '2026-12'),
    '/dashboard/analytics/?mode=business&b_profile=D4&b_range=custom&b_start=2026-12-01&b_end=2026-12-31');
  assert.notEqual(G.homeViewKey('D4', 'week', day), G.homeViewKey('POE2', 'week', day));
  assert.notEqual(G.homeViewKey('D4', 'week', day), G.homeViewKey('D4', 'week', '2026-12-11'));
});

test('ready table: view × range × module, the cells #1549/#1550 publish are ready, the rest waiting', () => {
  const spec = (g, r, m) => G.homeSnapshotSpec(g, r, m);
  assert.deepEqual(spec('ALL', 'yesterday', 'cards'), {part: 'main', profile: 'MMOEXP', period: 'yesterday', route: 'FC27', ready: true, state: 'ready'});
  assert.equal(spec('ALL', 'week', 'cards').ready, true);
  assert.deepEqual(spec('ALL', 'month', 'cards'), {part: 'main', profile: 'MMOEXP', period: 'month-closed', route: 'FC27', ready: true, state: 'ready'});
  assert.equal(spec('ALL', 'week', 'ranking').part, 'main');
  assert.equal(spec('FC27', 'week', 'fc').ready, true);
  assert.equal(spec('FC27', 'yesterday', 'fc').ready, true);
  assert.equal(spec('FC27', 'month', 'fc').period, 'month-closed');
  assert.deepEqual(spec('D4', 'week', 'sites'), {part: 'summary', profile: 'D4', period: 'week', route: 'D4', ready: true, state: 'ready'});
  // view × range × module. Snapshot cells are exactly what home_closed.build_cells publishes
  // (全站 + 5 hot games × 3 ranges, FC detail × 3); goal/board are month-only.
  const want = [];
  for (const [r] of G.HOME_RANGES) {
    want.push('ALL|' + r + '|cards', 'ALL|' + r + '|ranking', 'FC27|' + r + '|cards', 'FC27|' + r + '|trend');
    for (const g of ['POE2','D4','AION2','WOW_FOREVER']) want.push(g + '|' + r + '|cards', g + '|' + r + '|sites');
  }
  want.push('ALL|month|goal', 'ALL|month|board', ...G.HOME_HOT.map(g => g + '|month|goal'));
  assert.deepEqual([...G.HOME_READY.keys()].sort(), want.sort());
  assert.ok([...G.HOME_READY.values()].every(v => v === 'ready'));
  // A cell switched to 准备中 is not read and reports its state.
  G.HOME_READY.set('ALL|week|cards', 'preparing');
  assert.deepEqual(spec('ALL', 'week', 'cards'), {part: 'main', profile: 'MMOEXP', period: 'week', route: 'FC27', ready: false, state: 'preparing'});
  assert.equal(spec('ALL', 'week', 'ranking').ready, true, 'modules switch independently');
  G.HOME_READY.set('ALL|week|cards', 'ready');
  assert.equal(G.homeReady('NFL27', 'week', 'cards'), null);
  for (const g of ['ALL', ...G.HOME_HOT]) for (const [r] of G.HOME_RANGES) assert.equal(spec(g, r, 'cards').ready, true, g + r);
  assert.equal(spec('NFL27', 'week', 'cards').ready, false);
  assert.equal(spec('AION2', 'month', 'days').ready, false);
  assert.equal(spec('AION2', 'month', 'days').part, 'days');
  for (const [g, r, m] of [['ALL', 'week', 'sites'], ['D4', 'week', 'ranking'], ['D4', 'week', 'fc'], ['D4', 'week', 'days'],
    ['ROB_RUN', 'week', 'cards'], ['D4', 'today', 'cards']]) assert.equal(spec(g, r, m), null, [g, r, m].join('|'));
  // No cell reads the retired today range or #1544's month (which includes today).
  for (const g of G.HOME_GAMES) for (const [r] of G.HOME_RANGES) for (const m of ['cards','sites','ranking','fc','days']) {
    const s = spec(g.key, r, m);
    if (s) assert.ok(['yesterday','week','month-closed'].includes(s.period), g.key + r + m);
  }
  assert.equal(G.homeSnapshotQuery(spec('ALL', 'yesterday', 'cards'), '2026-12-10'),
    '/dashboard/fs-home/range.json?mode=fc-detail&profile=FC27&home=yesterday&part=main&anchor=2026-12-10');
  const env = {period: 'week', part: 'main', status: 'available', data: {}, stale: true};
  assert.equal(G.homeEnvelope(env, spec('ALL', 'week', 'cards')), env);
  assert.throws(() => G.homeEnvelope({...env, period: 'month'}, spec('ALL', 'week', 'cards')), /期间不匹配/);
    try { G.homeEnvelope({period: 'week', part: 'main', status: 'not_ready'}, spec('ALL', 'week', 'cards')); assert.fail(); }
  catch (e) { assert.equal(e.notReady, true); }
  // FC27 本月: not_ready or an earlier day's retained package is 「数据准备中」, never shown.
  for (const m of ['cards', 'fc']) {
    const s = spec('FC27', 'month', m);
    for (const e of [{status: 'not_ready'}, {status: 'available', data: {}, stale: true, retained: true, sourceAnchor: '2026-12-09'}]) {
      try { G.homeEnvelope({period: s.period, part: s.part, ...e}, s); assert.fail(m); }
      catch (err) { assert.equal(err.preparing, true, m); assert.equal(err.notReady, true); assert.match(err.message, /^数据准备中/); }
    }
    const ok = {period: s.period, part: s.part, status: 'available', data: {}, retained: false};
    assert.equal(G.homeEnvelope(ok, s), ok);
  }
  // Other cells keep the retention rule: a retained package is passed on.
  const d4 = spec('D4', 'month', 'cards'), kept = {period: d4.period, part: d4.part, status: 'available', data: {}, stale: true, retained: true};
  assert.equal(G.homeEnvelope(kept, d4), kept);
  try { G.homeEnvelope({period: d4.period, part: d4.part, status: 'not_ready'}, d4); assert.fail(); }
  catch (err) { assert.equal(err.preparing, undefined); }
  assert.equal(G.homeSnapshotAge({sourceAgeSeconds: 900, ageSeconds: 480}), '距来源截止 15 分钟，快照发布于 8 分钟前');
});

test('contribution by sales: hot five sorted, the rest last as 其他游戏（N 款）, share of the same Admin total', () => {
  const hot = ['FC27','POE2','D4','AION2','WOW_FOREVER'];
  const games = [{adminGameId: 456, revenueUsd: 5015.74}, {adminGameId: 1327, revenueUsd: 4627.59}, {adminGameId: 506, revenueUsd: 2070.06},
    {adminGameId: 891, revenueUsd: 100}, {adminGameId: 999, revenueUsd: 0}, {adminGameId: 998, revenueUsd: 30}];
  const c = G.homeContribution(games, 11843.39, hot);
  assert.equal(c.complete, true);
  assert.deepEqual(c.rows.map(r => r.key), ['D4','FC27','AION2','POE2','WOW_FOREVER', null]);
  assert.equal(c.rows[5].n, 2, 'zero-sales games are not counted');
  assert.equal(c.rows[5].value, 2100.06);
  assert.equal(c.rows[0].share, 5015.74 / 11843.39 * 100);
  assert.equal(c.rows[3].value, 0);
  assert.equal(c.note, '');
  // The other row stays last even when it is the largest.
  const big = G.homeContribution([{adminGameId: 506, revenueUsd: 9000}, {adminGameId: 456, revenueUsd: 10}], 9010, hot);
  assert.equal(big.rows.at(-1).key, null);
  assert.equal(big.rows[0].key, 'D4');
  const none = G.homeContribution([], 0, hot);
  assert.equal(none.note, '本区间暂无成交');
  assert.ok(none.rows.every(r => r.share === null));
});

test('④ incomplete game rows: unknown stays empty, coverage is stated, cents are kept', () => {
  const hot = ['FC27','POE2','D4','AION2','WOW_FOREVER'];
  // The Admin total is $100.99 but the rows only add up to $15.99.
  const part = G.homeContribution([{adminGameId: 1327, revenueUsd: 15.99}], 100.99, hot);
  assert.equal(part.complete, false);
  assert.equal(part.note, 'incomplete');
  assert.equal(part.covered, 15.99);
  assert.equal(Math.round(part.coverage * 100) / 100, 15.83);
  assert.equal(part.rows.find(r => r.key === 'FC27').value, 15.99);
  assert.ok(part.rows.filter(r => r.key && r.key !== 'FC27').every(r => r.value === null && r.share === null), 'missing hot games are unknown, not $0');
  assert.deepEqual(part.rows.at(-1), {key: null, n: null, value: null, share: null});
  // A row without a value makes the list incomplete even when the rest add up.
  const hole = G.homeContribution([{adminGameId: 1327, revenueUsd: 10}, {adminGameId: 456, revenueUsd: null}], 10, hot);
  assert.equal(hole.complete, false);
  assert.equal(hole.rows.find(r => r.key === 'D4').value, null);
  // Complete rows keep cents: $95.49 and $5.50, not $95 and $6.
  const cents = G.homeContribution([{adminGameId: 1327, revenueUsd: 95.49}, {adminGameId: 998, revenueUsd: 5.5}], 100.99, hot);
  assert.equal(cents.complete, true);
  assert.equal(cents.rows[0].value, 95.49);
  assert.equal(cents.rows.at(-1).value, 5.5);
  const src = fs.readFileSync(path.join(UI, 'modules/native/g1/home-multigame.js'), 'utf8');
  assert.ok(!src.includes("fmt(r.value,'$','',0)"), 'ranking amounts keep cents');
});

test('④ interim management ranking: known projects only, the real denominator, unknown stays empty', () => {
  const hot = ['FC27','POE2','D4','AION2','WOW_FOREVER'];
  const rev = v => ({month: {values: {rev: v}}});
  const facts = {projects: [{profile: 'FC27', ...rev(300)}, {profile: 'D4', ...rev(100)}, {profile: 'AION2', ...rev(null)},
    {profile: 'NFL27', ...rev(50.25)}, {profile: 'ROB_RUN', ...rev(null)}]};
  const r = G.homeProjectRanking(facts, hot);
  assert.equal(r.denominator, 450.25);
  assert.equal(r.known, 3);
  assert.equal(r.total, 5);
  assert.equal(r.rows.find(x => x.key === 'AION2').value, null);
  assert.equal(r.rows.find(x => x.key === 'POE2').value, null, 'not a project this month: unknown, not $0');
  assert.equal(r.rows[0].share, 300 / 450.25 * 100);
  assert.deepEqual({n: r.rows.at(-1).n, known: r.rows.at(-1).known, value: r.rows.at(-1).value}, {n: 2, known: 1, value: 50.25});
  const empty = G.homeProjectRanking({projects: [{profile: 'FC27', ...rev(null)}]}, hot);
  assert.ok(empty.rows.every(x => x.value === null && x.share === null), 'all unknown: no $0 rows');
});

test('③ closed day and currency: a mid-day cutoff or a non-USD source leaves the dollar figures empty', () => {
  const dates = {start: '2026-12-29', end: '2026-12-29'};
  const ok = G.homeSummaryValues(summary('D4', dates.start, dates.end, 1234.56, 25), 'D4', dates, mainSite);
  assert.equal(ok.sales, 1234.56);
  assert.equal(ok.profit, 308.64);
  assert.equal(ok.cutoff, '2026-12-30 00:00');
  const partial = summary('D4', dates.start, dates.end, 1234.56, 25);
  partial.profile.period = {start: '2026-12-29 00:00', end: '2026-12-29 13:00'};
  const p = G.homeSummaryValues(partial, 'D4', dates, mainSite);
  assert.deepEqual([p.sales, p.orders, p.rate, p.profit, p.cutoff, p.closed], [null, null, null, null, null, false]);
  const cny = summary('D4', dates.start, dates.end, 1234.56, 25);
  cny.profile.supplement.currency = 'CNY';
  cny.profile.supplement.metrics.revenueUsd.unit = 'CNY';
  const c = G.homeSummaryValues(cny, 'D4', dates, mainSite);
  assert.deepEqual([c.sales, c.profit, c.usd], [null, null, false]);
  assert.equal(c.orders, 297, 'counts are not money');
});

test('⑤ targets pair with actuals only for the same management target version', async () => {
  const config = {period: '2026-12', models: {D4: {l1: [{id: 'prof', val: 135000}]}}};
  const crypto = require('crypto');
  const version = crypto.createHash('sha256').update(JSON.stringify(G.homeCanonical(config))).digest('hex');
  assert.equal(await G.homeTargetVersionMatches({config, facts: {targetVersion: version}}), true);
  const edited = {...config, models: {D4: {l1: [{id: 'prof', val: 200000}]}}};
  assert.equal(await G.homeTargetVersionMatches({config: edited, facts: {targetVersion: version}}), false);
  assert.equal(await G.homeTargetVersionMatches({config, facts: {}}), false, 'no version: not paired');
  // The real 12-09 readback: config hash equals facts.targetVersion (6f9ffd91…), checked offline.
});

test('⑦ 409 date change: reload only on a new browser date, otherwise a bounded wait, then stop', () => {
  const now = Date.parse('2026-12-31T23:58:00+08:00');
  assert.deepEqual(G.homeDateRetry('2026-12-31', '2027-01-01', 2, now), {action: 'reload', tries: 0});
  assert.deepEqual(G.homeDateRetry('2026-12-31', '2026-12-31', 0, now), {action: 'wait', tries: 1, wait: 60000});
  assert.equal(G.homeDateRetry('2026-12-31', '2026-12-31', 1, Date.parse('2026-12-31T23:59:58+08:00')).wait, 5000);
  assert.deepEqual(G.homeDateRetry('2026-12-31', '2026-12-31', 3, now), {action: 'stop', tries: 3});
});

test('isolation: a late reply from the previous game or generation is discarded and its request aborted', async () => {
  const requests = new G.HomeRequests(null);
  const poe2 = requests.begin({game: 'POE2', range: 'yesterday'});
  const replies = [];
  // POE2 answers late; D4 was selected in between.
  const late = new Promise(resolve => setTimeout(() => resolve('POE2'), 20));
  const d4 = requests.begin({game: 'D4', range: 'yesterday'});
  const fast = Promise.resolve('D4');
  await Promise.all([late.then(g => {if (poe2.accept(g)) replies.push(g);}), fast.then(g => {if (d4.accept(g)) replies.push(g);})]);
  assert.deepEqual(replies, ['D4']);
  assert.equal(poe2.signal.aborted, true);
  assert.equal(d4.signal.aborted, false);
  // Same generation but a reply that claims another game is rejected too.
  assert.equal(d4.accept('POE2'), false);
  // Ten rapid switches leave exactly one live generation.
  const tickets = Array.from({length: 10}, (_, i) => requests.begin({game: G.HOME_HOT[i % 5], range: 'week'}));
  assert.deepEqual(tickets.map(t => t.signal.aborted), [...Array(9).fill(true), false]);
  assert.equal(tickets.filter(t => t.current()).length, 1);
  requests.stop();
  assert.equal(tickets[9].current(), false);
});

function summary(profile, start, end, sales, rate, extra = {}) {
  const next = new Date(Date.parse(end + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
  const period = {start: start + ' 00:00', end: next + ' 00:00'};
  return {status: 'available', scopeContractId: 'admin-paid-order-labelled-supplement-v3-scope-repeat', query: {start, end},
    profile: {key: profile, period,
      supplement: {currency: 'USD', filters: {pay_status: 1}, metrics: {revenueUsd: {unit: 'USD', value: sales}, orders: {value: 297}}},
      primary: {normalisedScope: 'all-websites', metrics: {profitMarginPct: {unit: 'percent', value: rate}}}}, ...extra};
}
const mainSite = profile => ({period: profile.period, metrics: {
  revenueUsd: {value: profile.supplement.metrics.revenueUsd.value}, orders: {value: profile.supplement.metrics.orders.value},
  profitMarginPct: {value: profile.primary.metrics.profitMarginPct.value}}});

test('cards and goal ring share one estimate, rounded half-up to the cent like project_summary', () => {
  const dates = {start: '2026-12-01', end: '2026-12-09'};
  const d = summary('AION2', dates.start, dates.end, 14828.30, -28.85);
  const card = G.homeSummaryValues(d, 'AION2', dates, mainSite);
  const ring = G.homeSummaryValues(d, 'AION2', dates, mainSite);
  assert.equal(card.profit, -4277.96);
  assert.equal(card.profit, ring.profit);
  assert.equal(G.homeEstimatedProfit(0.125, 100), 0.13);
  assert.equal(G.homeEstimatedProfit(1.005, 100), 1.01);
  assert.equal(G.homeEstimatedProfit(1.005, -100), -1.01);
  assert.equal(G.homeEstimatedProfit(-1, 10), null, "negative paid sales are refused");
  assert.equal(G.homeEstimatedProfit(NaN, 10), null);
  // Zero paid sales show the margin as —, never 0%.
  const zero = G.homeSummaryValues(summary('D4', '2026-12-09', '2026-12-09', 0, 51), 'D4', {start: '2026-12-09', end: '2026-12-09'}, mainSite);
  assert.equal(zero.rate, null);
  assert.equal(zero.profit, 0);
  // A reply for another game or another range is refused before anything is painted.
  assert.throws(() => G.homeSummaryValues(d, 'D4', dates, mainSite), /不一致/);
  assert.throws(() => G.homeSummaryValues(d, 'AION2', {start: '2026-12-02', end: '2026-12-09'}, mainSite), /不一致/);
});

test('home-multigame.js: one profit formula, closed snapshots only, copy text tagged with its view', () => {
  const src = fs.readFileSync(path.join(UI, 'modules/native/g1/home-multigame.js'), 'utf8');
  assert.ok(!/sales\s*\*\s*rate/.test(src), 'no second profit formula in the page');
  assert.ok(src.includes('homeSummaryValues(d, g.profile, publishedPeriod(published, p).dates, mainSite)'), 'cards');
  assert.ok(src.includes('homeSummaryValues(published.data, g.profile, publishedPeriod(published, month).dates, mainSite)'), 'goal ring');
  assert.ok(src.includes('feedGoal(values, p)'), 'month cards feed the same document to the ring');
  for (const banned of ['today.json', "mode:'summary'", 'mode=summary', 'readReady', 'pollSummary', "data-range=\"today\""])
    assert.ok(!src.includes(banned), banned + ' must not be read by the multi-game page');
  assert.ok(src.includes('copyCards?.key === cardsKey') && src.includes("copyGoal?.key === view.game + '|'"), 'copy guard');
  const html = fs.readFileSync(path.join(UI, 'modules/native/g1/home-multigame.html'), 'utf8');
  assert.ok(!html.includes('data-range="today"'));
  assert.ok(html.includes('data-range="yesterday" aria-pressed="true"'));
});

test('overview card: known month profits summed, counted against every project', () => {
  const project = (profile, prof, target) => ({profile, name: profile, group: 'g', targets: {prof: target}, month: {values: {prof}}});
  const bundle = {config: {period: '2026-12'}, facts: {contract: 'fs-management-daily-v2', dataScope: 'all-websites-v1', targetPeriod: '2026-12',
    period: {start: '2026-12-01', end: '2026-12-09', active: true, observed: 9, month_days: 31},
    projects: [project('FC27', 40670.55, 235600), project('AION2', -4277.96, 25000), project('ROB_RUN', null, 3500)]}};
  const o = G.homeOverview(bundle, '2026-12', '2026-12-10');
  assert.equal(o.count, 2);
  assert.equal(o.total, 3);
  assert.equal(o.target, 264100);
  assert.equal(Math.round(o.profit * 100), 3639259);
  assert.equal(o.end, '2026-12-09');
  assert.equal(o.timePercent, 9 / 31 * 100);
  assert.equal(G.homeOverview({...bundle, config: {period: '2026-11'}}, '2026-12', '2026-12-10'), null);
  const closed = G.homeOverview(bundle, '2026-12', '2027-01-02');
  assert.equal(closed.profit, null, 'a past month is not counted as the live month');
});

test('hot order follows the published month profit target', () => {
  const l1 = val => ({l1: [{id: 'prof', val}]});
  const config = {models: {FC27: l1(235600), POE2: l1(165600), D4: l1(135000), AION2: l1(25000), WOW_FOREVER: l1(9000)}};
  assert.deepEqual(G.homeHotOrder(config), ['FC27','POE2','D4','AION2','WOW_FOREVER']);
  config.models.WOW_FOREVER = l1(300000);
  assert.deepEqual(G.homeHotOrder(config), ['WOW_FOREVER','FC27','POE2','D4','AION2']);
  assert.deepEqual(G.homeHotOrder(null), G.HOME_HOT);
  assert.equal(G.homeTarget({period: '2026-12', models: {D4: l1(135000)}}, 'D4', '2026-12'), 135000);
  assert.equal(G.homeTarget({period: '2026-12', models: {D4: {l1: [{id: 'prof', val: 1, sourceValue: 'x'}]}}}, 'D4', '2026-12'), null);
});

test('single-day reference rates outside -50%..100% are flagged, never changed; curated notes follow the range', () => {
  const days = [['2026-12-01', 25.83], ['2026-12-05', -313.46], ['2026-12-08', 37.9], ['2026-12-09', null]].map(([date, rate]) => ({date, rate}));
  const flagged = G.homeRateAnomalies('AION2', days);
  assert.equal(flagged.length, 1);
  assert.equal(flagged[0].rate, -313.46);
  assert.deepEqual(flagged[0].band, [25.83, 37.9]);
  assert.ok(flagged[0].note.main.includes('采购打款'));
  assert.equal(G.homeRateAnomalies('D4', [{date: '2026-12-02', rate: 120}])[0].note, null);
  assert.deepEqual(G.homeRateAnomalies('D4', [{date: '2026-12-02', rate: 100}, {date: '2026-12-03', rate: -50}]), []);
  assert.equal(G.homeCuratedNotes('AION2', {start: '2026-12-03', end: '2026-12-09'}).length, 1);
  assert.equal(G.homeCuratedNotes('AION2', {start: '2026-12-09', end: '2026-12-09'}).length, 0);
  assert.equal(G.homeCuratedNotes('D4', {start: '2026-12-01', end: '2026-12-09'}).length, 0);
  assert.deepEqual(G.homeCuratedNotes('AION2', null), []);
});

test('single-game ring before G0-2: the management month value, same definition as the cards', () => {
  const facts = {contract: 'fs-management-daily-v2', dataScope: 'all-websites-v1', targetPeriod: '2026-12',
    period: {start: '2026-12-01', end: '2026-12-09', active: true},
    projects: [{profile: 'AION2', month: {dataScope: 'all-websites-v1', values: {rev: 14828.3, mar: -28.85, ord: 297, prof: -4277.96}}}]};
  const m = G.homeProjectMonth({facts}, 'AION2', '2026-12', '2026-12-10');
  assert.deepEqual(m, {profit: -4277.96, sales: 14828.3, rate: -28.85, orders: 297, end: '2026-12-09', cutoff: '2026-12-10 00:00', source: 'management'});
  // The management figure is project_summary of the same closed month: sales × rate, half-up to the cent.
  assert.equal(G.homeEstimatedProfit(m.sales, m.rate), m.profit);
  assert.equal(G.homeProjectMonth({facts}, 'D4', '2026-12', '2026-12-10'), null);
  assert.equal(G.homeProjectMonth({facts}, 'AION2', '2026-12', '2027-01-01'), null);
});

test('data dashboard link carries the selected game and range', () => {
  assert.equal(G.homeDashboardHref('D4', 'week', {}), '/dashboard/analytics/?mode=business&b_profile=D4&b_range=7');
  assert.equal(G.homeDashboardHref('FC27', 'yesterday', {}), '/dashboard/analytics/?mode=business&b_profile=FC27&b_range=yesterday');
  assert.equal(G.homeDashboardHref('ALL', 'month', {start: '2026-12-01', end: '2026-12-09'}),
    '/dashboard/analytics/?mode=business&b_profile=MMOEXP&b_range=custom&b_start=2026-12-01&b_end=2026-12-09');
});
