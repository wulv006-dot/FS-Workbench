/* Game adapter table, closed-snapshot contract and pure view helpers for the multi-game
   home overview. No requests, DOM or timers here; the mounted page owns those.
   吴律 12/10: every module closes at yesterday (Beijing). There is no "today" view and no
   intraday read; see docs/planning/fs-home-multigame-20261210/snapshot-contract.md. */
const HOME_RANGES = [['yesterday','昨天'],['week','近 7 天'],['month','本月']];
const HOME_ALL = 'ALL';
const HOME_HOT = ['FC27','POE2','D4','AION2','WOW_FOREVER'];
const HOME_TOOLS = {
  sports: ['coins','weekly'],
  rpg: ['d4','g2g'],
  base: ['management','game-monitor','tasks','unified-business']
};
// key: URL value and management model key; profile: range.json profile; adminGameId:
// Admin games dimension id used by the all-site contribution ranking.
const HOME_GAMES = [
  {key:'ALL',profile:'MMOEXP',name:'全站',team:'mmoexp',adminGameId:null,split:'games'},
  {key:'FC27',profile:'FC27',name:'FC27',team:'sports',adminGameId:1327,split:'platform',trend:'fc'},
  {key:'POE2',profile:'POE2',name:'POE2',team:'rpg',adminGameId:552,split:'site'},
  {key:'D4',profile:'D4',name:'D4',team:'rpg',adminGameId:456,split:'site'},
  {key:'AION2',profile:'AION2',name:'Aion2',team:'rpg',adminGameId:891,split:'site'},
  {key:'WOW_FOREVER',profile:'WOW_FOREVER',name:'WoW Forever',team:'rpg',adminGameId:1367,split:'site'},
  {key:'NFL27',profile:'NFL27',name:'Madden NFL27',team:'sports',adminGameId:1309,split:'site'},
  {key:'CFB27',profile:'CFB27',name:'CFB27',team:'sports',adminGameId:1307,split:'site'},
  {key:'MLB26',profile:'MLB26',name:'MLB26',team:'sports',adminGameId:927,split:'site'},
  {key:'NBA2K27',profile:'NBA2K27',name:'NBA2K27',team:'sports',adminGameId:1329,split:'site'},
  {key:'POE',profile:'POE',name:'Path of Exile',team:'rpg',adminGameId:157,split:'site'},
  {key:'DARK_AND_DARKER',profile:'DARK_AND_DARKER',name:'Dark and Darker',team:'rpg',adminGameId:589,split:'site'},
  {key:'LAST_EPOCH',profile:'LAST_EPOCH',name:'Last Epoch',team:'rpg',adminGameId:655,split:'site'},
  {key:'SKULL_AND_BONES',profile:'SKULL_AND_BONES',name:'Skull and Bones',team:'rpg',adminGameId:641,split:'site'},
  {key:'ARCHEAGE_CHRONICLES',profile:'ARCHEAGE_CHRONICLES',name:'ArcheAge Chronicles',team:'rpg',adminGameId:1373,split:'site'},
  {key:'D2R',profile:'D2R',name:'Diablo II: Resurrected',team:'rpg',adminGameId:530,split:'site'},
  {key:'ODIN',profile:'ODIN',name:'Odin: Valhalla Rising',team:'rpg',adminGameId:548,split:'site'},
  {key:'MAPLESTORY_CLASSIC',profile:'MAPLESTORY_CLASSIC',name:'MapleStory Classic',team:'general',adminGameId:1333,split:'site'},
  {key:'COD_MW4',profile:'COD_MW4',name:'CoD Modern Warfare 4',team:'general',adminGameId:1335,split:'site'},
  {key:'ARC_RAIDERS',profile:'ARC_RAIDERS',name:'ARC Raiders',team:'general',adminGameId:925,split:'site'},
  {key:'MONOPOLY_GO',profile:'MONOPOLY_GO',name:'Monopoly Go',team:'general',adminGameId:743,split:'site'},
  // Management projects without a live range profile open an explanation state.
  {key:'GTA_5_6',profile:null,name:'GTA 5/6',team:'general',adminGameId:null,split:null},
  {key:'ROB_RUN',profile:null,name:'ROB RUN',team:'general',adminGameId:null,split:null}
];
const HOME_TEAMS = {sports:'球类运营组',rpg:'RPG 运营组',general:'综合运营组'};
// Known causes for an abnormal single-day reference rate. A note is shown only after
// the daily read itself flags that day; it never changes a number.
const HOME_RATE_NOTES = {
  'AION2|2026-12-05': {
    main:'Aion2 本月预估毛利偏低：12/05 有两笔采购打款共 ¥64,300 被算成当天成本，这天参考利润率被拉到 −313%。当天实际发货的 62 单毛利率是 +36.85%，生意本身没有亏。数字暂按管理台口径原样显示。',
    detail:'12/05 两笔采购打款销售价为 0，合计 ¥64,300；同期发货口径毛利率 +32.09%。',
    tag:'含采购打款，见提示'
  }
};
const HOME_RATE_LOW = -50, HOME_RATE_HIGH = 100;

function homeGame(key) {
  const k = String(key ?? '').trim().toUpperCase();
  return HOME_GAMES.find(g => g.key === k) || null;
}

/* URL first, then this tab's session memory, then 全站 · 昨天. An unknown range, including
   the retired range=today, falls back to 昨天. */
function homeParseView(search, stored) {
  const params = new URLSearchParams(search || '');
  const ranges = HOME_RANGES.map(r => r[0]);
  const live = g => g && g.profile ? g.key : null;
  let saved = null;
  try { saved = stored ? JSON.parse(stored) : null; } catch { saved = null; }
  if (params.has('game') || params.has('range')) {
    const raw = params.get('game');
    const game = raw == null ? HOME_ALL : live(homeGame(raw));
    const range = ranges.includes(params.get('range')) ? params.get('range') : 'yesterday';
    return {game: game || HOME_ALL, range, invalidGame: raw != null && !game ? raw.slice(0, 40) : null};
  }
  if (saved && typeof saved === 'object') {
    const game = live(homeGame(saved.game)) || HOME_ALL;
    return {game, range: ranges.includes(saved.range) ? saved.range : 'yesterday', invalidGame: null};
  }
  return {game: HOME_ALL, range: 'yesterday', invalidGame: null};
}

function homeViewSearch(search, view) {
  const params = new URLSearchParams(search || '');
  params.set('game', view.game);
  params.set('range', view.range);
  return '?' + params;
}

/* Requests, retries, last results and target reads are keyed by game|range|day. */
function homeViewKey(game, range, day) { return [game, range, day].join('|'); }

/* Closed Beijing dates for one range, anchored on today's Beijing date `day`.
   昨天 = D-1; 近 7 天 = D-7..D-1; 本月 = M-01..D-1. On the 1st, 本月 has no closed day yet. */
function homeDates(range, day, policy) {
  const month = day.slice(0, 7), yesterday = policy.shift(day, -1);
  if (range === 'month' && yesterday.slice(0, 7) !== month)
    return {range, day, month, empty: true, previous: yesterday.slice(0, 7), dates: null, fc: null, period: '本月'};
  const dates = range === 'week' ? policy.selection('7', null, null, null, day)
    : {start: range === 'month' ? month + '-01' : yesterday, end: yesterday, grain: 'day'};
  // FC shipping trend: 昨天 by hour (24 points, 00:00–23:00), otherwise by shipping day.
  const fc = range === 'yesterday' ? {start: yesterday + ' 00:00', end: yesterday + ' 23:00', grain: 'hour'} : dates;
  const short = d => d.slice(5);
  const period = range === 'yesterday' ? '昨天 ' + yesterday : short(dates.start) + ' 至 ' + short(dates.end);
  return {range, day, month, empty: false, dates, fc, period};
}

/* project_summary rounding: raw percent × sales ÷ 100, ROUND_HALF_UP to cents on the
   decimal string of the binary64 product. Cards and goal rings share this function. */
function homeEstimatedProfit(sales, rate) {
  if (!Number.isFinite(sales) || sales < 0 || sales >= 1e15 || !Number.isFinite(rate) || Math.abs(rate) >= 1e15) return null;
  const usd = sales * rate / 100;
  if (Math.abs(usd) >= 1e15) return null;
  const cents = new Intl.NumberFormat('en-US', {useGrouping:false, maximumFractionDigits:2, roundingMode:'halfExpand'});
  return Number(cents.format(String(usd)));
}

const HOME_SUMMARY_CONTRACTS = ['admin-paid-order-labelled-supplement-v2','admin-paid-order-labelled-supplement-v3-scope-repeat'];

/* All-website values for one range summary of one profile. Throws when the reply is
   not this profile and range, so a late reply cannot be painted under another title. */
function homeSummaryValues(d, profile, dates, mainSite) {
  if (!['available','stale'].includes(d?.status) || d.profile?.key !== profile ||
      !HOME_SUMMARY_CONTRACTS.includes(d.scopeContractId) ||
      d.query?.start !== dates.start || d.query?.end !== dates.end) throw Error('返回的游戏或区间与所选不一致');
  const {supplement: admin, primary: order} = d.profile;
  const {metrics, period} = mainSite(d.profile, true);
  // A closed range ends exactly at Beijing 00:00 of the day after its last date. Anything
  // else (a mid-day cutoff) is not a closed day: no figure from it is shown.
  const after = new Date(Date.parse(dates.end + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
  const closed = period?.start === dates.start + ' 00:00' && period.end === after + ' 00:00';
  // Dollar figures need a USD source; another currency leaves every dollar value empty.
  const usd = admin?.currency === 'USD' && admin.metrics?.revenueUsd?.unit === 'USD';
  const sourceMatches = closed && usd && admin?.filters?.pay_status === 1 &&
    order?.normalisedScope === 'all-websites' && order.metrics?.profitMarginPct?.unit === 'percent';
  const stale = !!(d.stale || d.status === 'stale' || metrics.profitMarginPct?.stale);
  const sales = closed && usd ? metrics.revenueUsd?.value ?? null : null;
  const rate = closed ? metrics.profitMarginPct?.value ?? null : null;
  const orders = closed ? metrics.orders?.value ?? null : null;
  return {
    sales, orders, rate: sales === 0 ? null : rate,
    profit: sourceMatches ? homeEstimatedProfit(sales, rate) : null,
    stale, cutoff: closed ? period.end : null, sourceMatches, closed, usd,
    // The range the figures really cover, for labels, ranking and copy text.
    dates: {start: d.query.start, end: d.query.end},
    metrics, mainSite: all => mainSite(d.profile, all)
  };
}

/* ---------- closed-snapshot contract (G1 → G0-2) ----------
   GET /dashboard/fs-home/range.json?mode=fc-detail&profile={route}&home={period}&part={part}&anchor={北京日期}
   The #1544 route keeps profile=FC27 for its own parts (main carries MMOEXP). Parts added by
   G0-2 pass the game's own profile. `month-closed` is M-01..D-1; #1544's `month` includes
   today and is not read here.
   module → part:
     cards / sites (single game)  summary  data.profile.{supplement,primary}, supplement.dimensions.channels
     cards / ranking (全站)        main     same, plus supplement.dimensions.games[] for the ranking
     fc (FC27)                    detail   data.{all,PS,XBOX,PC}; 昨天 hourly 00:00–23:00
     days (anomaly prompt)        days     data.days[] {date, revenueUsd, orders, profitMarginPct}
   The 全站 ring and month targets never come from a snapshot: management config/api/view. */
const HOME_SNAPSHOT_PERIOD = {yesterday: 'yesterday', week: 'week', month: 'month-closed'};
/* Ready table: view × range × module → 'ready' | 'preparing'. Key `${game}|${range}|${module}`.
   ready      read the published snapshot (goal/board: their published source)
   preparing  show 「数据准备中」, no request (same state and text as FC27 本月)
   absent     「接入中」, no request; the single-game ring and the 全站本月 ranking fall back to
              the management view
   modules: cards 四卡 · ranking 全站贡献排行 · sites 单游戏站点销售 · trend FC27 走势和平台 ·
            goal 目标环 · board 全站进度板 (goal and board are month figures: range `month` only).
   ranking and sites are painted from the cards' document, so they need cards ready.
   Ready cells are the selectors home_closed.build_cells (#1549) publishes and
   home_closed_store.read (#1550) serves; `days` is not published. */
const HOME_READY = new Map([
  ...HOME_RANGES.flatMap(([range]) => [
    ['ALL|' + range + '|cards', 'ready'], ['ALL|' + range + '|ranking', 'ready'],
    ['FC27|' + range + '|cards', 'ready'], ['FC27|' + range + '|trend', 'ready'],
    ...['POE2','D4','AION2','WOW_FOREVER'].flatMap(g => [[g + '|' + range + '|cards', 'ready'], [g + '|' + range + '|sites', 'ready']])
  ]),
  ['ALL|month|goal', 'ready'], ['ALL|month|board', 'ready'],
  ...['FC27','POE2','D4','AION2','WOW_FOREVER'].map(g => [g + '|month|goal', 'ready'])
]);
function homeReady(game, range, module) { return HOME_READY.get(game + '|' + range + '|' + module) || null; }
function homeSnapshotSpec(game, range, module) {
  const g = homeGame(game), all = g?.key === HOME_ALL;
  if (!g?.profile || !HOME_SNAPSHOT_PERIOD[range]) return null;
  const part = module === 'cards' ? (all ? 'main' : 'summary')
    : module === 'ranking' && all ? 'main'
    : module === 'sites' && !all ? 'summary'
    : module === 'fc' && g.key === 'FC27' ? 'detail'
    : module === 'days' && !all && range === 'month' ? 'days' : null;
  if (!part) return null;
  const state = homeReady(g.key, range, module === 'fc' ? 'trend' : module);
  return {part, profile: g.profile, period: HOME_SNAPSHOT_PERIOD[range],
    route: part === 'main' || part === 'detail' ? 'FC27' : g.profile, ready: state === 'ready', state};
}
function homeSnapshotQuery(spec, day) {
  return '/dashboard/fs-home/range.json?' + new URLSearchParams({mode: 'fc-detail', profile: spec.route,
    home: spec.period, part: spec.part, anchor: day});
}
/* The #1544 envelope. not_ready and missing data raise; stale is kept and reported. */
const HOME_PREPARING = '数据准备中：合格的整段数据到位后自动显示，不用半日或旧数顶替。';
function homeEnvelope(envelope, spec) {
  if (envelope?.period !== spec.period || envelope.part !== spec.part) throw Error('首页快照期间不匹配');
  // FC27 本月 (吴律 12/10): until today's complete M-01..D-1 package is published, show
  // 「数据准备中」, never an earlier day's package or a kept version.
  if (spec.profile === 'FC27' && spec.period === 'month-closed' &&
      (envelope.status === 'not_ready' || envelope.retained === true))
    throw Object.assign(Error(HOME_PREPARING), {notReady: true, preparing: true});
  if (envelope.status === 'not_ready') throw Object.assign(Error(envelope.failure ? '本区间快照生成失败，尚无有效结果' : '本区间快照尚未生成'), {notReady: true});
  if (envelope.status !== 'available' || !envelope.data) throw Error('首页快照不可用');
  return envelope;
}
function homeSnapshotAge(snapshot) {
  return [Number.isFinite(snapshot?.sourceAgeSeconds) ? '距来源截止 ' + Math.floor(snapshot.sourceAgeSeconds / 60) + ' 分钟' : '',
    Number.isFinite(snapshot?.ageSeconds) ? '快照发布于 ' + Math.floor(snapshot.ageSeconds / 60) + ' 分钟前' : ''].filter(Boolean).join('，');
}

/* 全站 contribution by sales (总司令 12/10): share = game sales ÷ all-site sales from the same
   Admin reply. Hot games keep one row each, sorted by sales; the rest form 「其他游戏（N 款）」
   last, unsorted, where N counts non-hot games with sales > 0.
   The game rows must add up to the reply's total to the cent. When they do not, or a row
   has no value, the list is incomplete: a game missing from it is unknown (null), never
   $0, and 「其他游戏」 is unknown. `covered` is the sum of the known rows. */
const homeCents = v => Math.round(v * 100);
function homeContribution(games, total, hot) {
  const N = v => typeof v === 'number' && Number.isFinite(v);
  const rows = (games || []).map(x => ({id: Number(x.adminGameId), value: N(x.revenueUsd) ? x.revenueUsd : null}));
  const known = rows.filter(r => r.value !== null);
  const covered = known.reduce((a, r) => a + homeCents(r.value), 0) / 100;
  const sum = N(total) ? total : null;
  const complete = sum !== null && known.length === rows.length && homeCents(covered) === homeCents(sum);
  const hotIds = new Map(hot.map(key => [homeGame(key)?.adminGameId, key]));
  const hotRows = hot.map((key, i) => {
    const mine = rows.filter(r => r.id === homeGame(key)?.adminGameId);
    const value = mine.length && mine.every(r => r.value !== null)
      ? mine.reduce((a, r) => a + homeCents(r.value), 0) / 100 : complete ? 0 : null;
    return {key, i, value};
  }).sort((a, b) => (b.value ?? -Infinity) - (a.value ?? -Infinity) || a.i - b.i);
  const others = rows.filter(r => !hotIds.has(r.id) && r.value > 0);
  const other = complete
    ? {key: null, n: others.length, value: others.reduce((a, r) => a + homeCents(r.value), 0) / 100}
    : {key: null, n: null, value: null};
  const share = v => sum > 0 && v !== null ? v / sum * 100 : null;
  return {rows: [...hotRows, other].map(r => ({key: r.key, n: r.n, value: r.value, share: share(r.value)})),
    total: sum, covered, complete, coverage: sum > 0 ? covered / sum * 100 : null,
    note: sum === null ? '全站销售额暂缺' : !complete ? 'incomplete' : sum > 0 ? '' : '本区间暂无成交'};
}

/* Interim month ranking from management project sales (before G0-2). This is not the
   all-site total: the denominator is the sum of the projects whose sales are known, and a
   project without a value stays unknown. Projects outside the hot list form one row. */
function homeProjectRanking(facts, hot) {
  const N = v => typeof v === 'number' && Number.isFinite(v);
  const projects = Array.isArray(facts?.projects) ? facts.projects : [];
  const value = p => N(p.month?.values?.rev) ? p.month.values.rev : null;
  const known = projects.filter(p => value(p) !== null);
  const denominator = known.reduce((a, p) => a + homeCents(value(p)), 0) / 100;
  const hotRows = hot.map((key, i) => {
    const p = projects.find(x => x.profile === key);
    return {key, i, value: p ? value(p) : null, listed: !!p};
  }).sort((a, b) => (b.value ?? -Infinity) - (a.value ?? -Infinity) || a.i - b.i);
  const rest = projects.filter(p => !hot.includes(p.profile));
  const restKnown = rest.filter(p => value(p) !== null);
  const other = {key: null, n: rest.length, known: restKnown.length,
    value: restKnown.length ? restKnown.reduce((a, p) => a + homeCents(value(p)), 0) / 100 : null};
  const share = v => denominator > 0 && v !== null ? v / denominator * 100 : null;
  return {rows: [...hotRows, other].map(r => ({...r, share: share(r.value)})),
    denominator, known: known.length, total: projects.length};
}

/* Targets pair with actuals only when the config is the version the facts were built with,
   the same check as the management page (SHA-256 of the canonical config = facts.targetVersion). */
function homeCanonical(v) {
  return Array.isArray(v) ? v.map(homeCanonical)
    : v && typeof v === 'object' ? Object.fromEntries(Object.keys(v).sort().map(k => [k, homeCanonical(v[k])])) : v;
}
async function homeTargetVersionMatches(bundle) {
  const required = bundle?.facts?.targetVersion, subtle = globalThis.crypto?.subtle;
  if (typeof required !== 'string' || !required || !subtle || !bundle.config) return false;
  const digest = await subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify(homeCanonical(bundle.config))));
  return Array.from(new Uint8Array(digest), x => x.toString(16).padStart(2, '0')).join('') === required;
}

/* 409 date_changed: the server's Beijing date moved on. Reload at once only when this
   browser's date has moved too; otherwise wait (until local midnight, 5–60 s) and stop
   after three tries on the same date, so one date is never re-requested in a loop. */
function homeDateRetry(requestDay, browserDay, tries, nowMs) {
  if (browserDay !== requestDay) return {action: 'reload', tries: 0};
  if (tries >= 3) return {action: 'stop', tries};
  const midnight = Date.parse(requestDay + 'T00:00:00+08:00') + 86400000;
  return {action: 'wait', tries: tries + 1, wait: Math.min(60000, Math.max(5000, midnight - nowMs + 1000))};
}

/* Same subtotal as the management overview card: known month profits summed, counted
   against every project; target is the sum of all project profit targets. */
function homeOverview(bundle, month, today) {
  const facts = bundle?.facts, config = bundle?.config, N = v => typeof v === 'number' && Number.isFinite(v);
  const projects = facts?.projects;
  const valid = config?.period === month && facts?.contract === 'fs-management-daily-v2' &&
    facts.dataScope === 'all-websites-v1' && facts.targetPeriod === month && facts.period?.start === month + '-01' &&
    Array.isArray(projects) && new Set(projects.map(p => p.profile)).size === projects.length;
  if (!valid) return null;
  const eligible = !!(facts.period.active && facts.targetPeriod === today.slice(0, 7) && facts.period.observed > 0);
  const targets = projects.map(p => p.targets?.prof);
  const target = targets.length && targets.every(N) ? targets.reduce((a, b) => a + b, 0) : null;
  const known = eligible ? projects.map(p => p.month?.values?.prof).filter(N) : [];
  const profit = known.length ? known.reduce((a, b) => a + b, 0) : null;
  const timePercent = eligible ? facts.period.observed / facts.period.month_days * 100 : null;
  const rows = projects.map(p => {
    const actual = eligible && N(p.month?.values?.prof) ? p.month.values.prof : null, goal = p.targets?.prof;
    const percent = N(actual) && N(goal) && goal > 0 ? actual / goal * 100 : null;
    return {key: p.profile, name: p.name, group: p.group, actual, target: goal, percent,
      gap: percent !== null && timePercent !== null ? percent - timePercent : null};
  });
  return {profit, count: known.length, total: projects.length, target, end: facts.period.end,
    observed: facts.period.observed, monthDays: facts.period.month_days, timePercent, rows};
}

/* One game's month-to-yesterday values from the same management facts as the overview card
   (已付款销售额 × Order 参考利润率, project_summary rounding). Used for single-game rings until
   the closed `summary` snapshot is live; same definition, so the switch does not jump. */
function homeProjectMonth(bundle, key, month, today) {
  const facts = bundle?.facts, N = v => typeof v === 'number' && Number.isFinite(v);
  if (facts?.contract !== 'fs-management-daily-v2' || facts.dataScope !== 'all-websites-v1' || facts.targetPeriod !== month ||
      facts.period?.start !== month + '-01' || !facts.period.active || today.slice(0, 7) !== month) return null;
  const project = (facts.projects || []).find(p => p.profile === key);
  const values = project?.month?.values;
  if (!values || project.month.dataScope !== 'all-websites-v1') return null;
  const end = facts.period.end, after = new Date(Date.parse(end + 'T00:00:00Z') + 86400000).toISOString().slice(0, 10);
  return {profit: N(values.prof) ? values.prof : null, sales: N(values.rev) ? values.rev : null, rate: N(values.mar) ? values.mar : null,
    orders: N(values.ord) ? values.ord : null, end, cutoff: after + ' 00:00', source: 'management'};
}

/* Hot games in descending month profit target order from the published config. */
function homeHotOrder(config) {
  const target = key => {
    const rows = config?.models?.[key]?.l1?.filter(t => t.id === 'prof') || [];
    return rows.length === 1 && Number.isFinite(rows[0].val) ? rows[0].val : -Infinity;
  };
  return HOME_HOT.map((key, i) => ({key, i, t: target(key)})).sort((a, b) => b.t - a.t || a.i - b.i).map(x => x.key);
}

function homeTarget(config, key, month, id='prof') {
  const rows = config?.models?.[key]?.l1?.filter(t => t.id === id) || [];
  const t = rows.length === 1 ? rows[0] : null;
  return config?.period === month && t && (t.sourceValue == null || t.sourceValue === '') && Number.isFinite(t.val) && t.val > 0 ? t.val : null;
}

/* Days whose reference rate leaves the plausible band. Only prompts; never edits.
   Input: the `days` snapshot rows (Order all-website daily reference rate). */
function homeRateAnomalies(game, days) {
  const known = days.filter(d => Number.isFinite(d.rate));
  const flagged = known.filter(d => d.rate < HOME_RATE_LOW || d.rate > HOME_RATE_HIGH);
  const normal = known.filter(d => !flagged.includes(d)).map(d => d.rate);
  const band = normal.length ? [Math.min(...normal), Math.max(...normal)] : null;
  return flagged.map(d => ({...d, band, note: HOME_RATE_NOTES[game + '|' + d.date] || null}));
}
/* Until the `days` snapshot is live, only notes 吴律 has confirmed are shown, and only
   when the selected range covers that day. */
function homeCuratedNotes(game, dates) {
  if (!dates) return [];
  return Object.entries(HOME_RATE_NOTES).filter(([k]) => {
    const [g, d] = k.split('|');
    return g === game && d >= dates.start && d <= dates.end;
  }).map(([k, note]) => ({date: k.split('|')[1], ...note}));
}

function homePreviousMonthHref(game, month) {
  const g = homeGame(game), start = month + '-01';
  const end = new Date(Date.parse(start + 'T00:00:00Z'));
  end.setUTCMonth(end.getUTCMonth() + 1); end.setUTCDate(0);
  return '/dashboard/analytics/?' + new URLSearchParams({mode: 'business', b_profile: g?.profile || 'MMOEXP', b_range: 'custom',
    b_start: start, b_end: end.toISOString().slice(0, 10)});
}

function homeDashboardHref(game, range, dates) {
  const g = homeGame(game);
  const params = new URLSearchParams({mode: 'business', b_profile: g?.profile || 'MMOEXP'});
  if (range === 'yesterday') params.set('b_range', range);
  else if (range === 'week') params.set('b_range', '7');
  else {params.set('b_range', 'custom'); params.set('b_start', dates.start); params.set('b_end', dates.end);}
  return '/dashboard/analytics/?' + params;
}

/* One generation per selection. A reply is accepted only while its generation is the
   newest and the game it claims matches the game it was requested for. */
class HomeRequests {
  constructor(parent) { this.parent = parent; this.generation = 0; this.controller = null; this.view = null; }
  begin(view) {
    this.controller?.abort();
    const token = ++this.generation, controller = new AbortController();
    this.controller = controller; this.view = view;
    const signal = this.parent ? AbortSignal.any([this.parent, controller.signal]) : controller.signal;
    const current = () => !signal.aborted && token === this.generation;
    return {token, signal, view, current, accept: game => current() && game === view.game};
  }
  stop() { this.generation++; this.controller?.abort(); }
}

if (typeof module !== 'undefined') module.exports = {HOME_GAMES, HOME_HOT, HOME_RANGES, HOME_TOOLS, HOME_TEAMS, HOME_RATE_NOTES,
  HOME_READY, HOME_PREPARING, homeReady, homeGame, homeProjectRanking, homeTargetVersionMatches, homeCanonical, homeDateRetry, homeParseView, homeViewSearch, homeViewKey, homeDates, homeEstimatedProfit, homeSummaryValues,
  homeSnapshotSpec, homeSnapshotQuery, homeEnvelope, homeSnapshotAge, homeContribution, homeOverview, homeHotOrder, homeTarget,
  homeRateAnomalies, homeCuratedNotes, homeProjectMonth, homePreviousMonthHref, homeDashboardHref, HomeRequests};
