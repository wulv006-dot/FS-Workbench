const HOME_RANGES = [['yesterday','昨天'],['week','近 7 天'],['month','本月']];
const HOME_ALL = 'ALL';
const HOME_HOT = ['FC27','POE2','D4','AION2','WOW_FOREVER'];
const HOME_TOOLS = {
  sports: ['coins','weekly'],
  rpg: ['d4','g2g'],
  base: ['management','game-monitor','tasks','unified-business']
};
const HOME_TEAMS = {sports:'球类运营组',rpg:'RPG 运营组',general:'综合运营组'};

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


const HOME_WINDOWS = {yesterday:'yesterday', week:'last7', month:'month'};
const homeMoney = value => Math.round(value * 100);

function homeSalesRanking(projects, platform, window) {
  const total = platform?.[window]?.values?.rev;
  const rows = projects.map(project => ({
    key:project.profile, label:project.name, value:project[window]?.values?.rev
  })).sort((a,b) => (b.value ?? -Infinity) - (a.value ?? -Infinity));
  const covered = rows.length && rows.every(row => Number.isFinite(row.value));
  const difference = covered && Number.isFinite(total)
    ? homeMoney(total) - rows.reduce((sum, row) => sum + homeMoney(row.value), 0) : null;
  rows.push({key:null, label:'其他游戏', value:difference !== null && difference >= 0 ? difference / 100 : null});
  return rows.map(row => ({...row, share:Number.isFinite(row.value) && total > 0 ? row.value / total * 100 : null}));
}

function homeMonthGoal(projects, project, all, period) {
  if (!all) return {actual:project?.month?.values?.prof, target:project?.targets?.prof,
    percent:project?.completion?.prof, gap:project?.gapPoints?.prof, daily:project?.remainingDaily?.prof};
  const goals = projects.map(p => p.targets?.prof);
  const target = goals.length && goals.every(Number.isFinite) ? goals.reduce((a,b) => a+b, 0) : null;
  const values = period?.observed > 0 ? projects.map(p => p.month?.values?.prof).filter(Number.isFinite) : [];
  const actual = values.length ? values.reduce((a,b) => a+b, 0) : null;
  return {actual, target, percent:actual !== null && target > 0 ? actual / target * 100 : null,
    coverage:values.length + '/' + projects.length + ' 款'};
}

function homeDailyPoints(scope, range, end, start) {
  if (range === 'yesterday') {
    const yesterday = scope?.yesterday;
    const date = yesterday?.period?.end;
    return date ? [{date, value:yesterday.values?.prof}] : [];
  }
  return (scope?.daily || []).filter(row => row.d >= start && row.d <= end)
    .map(row => ({date:row.d, value:row.prof}));
}

function homeAnalyticsLink(profile, start, end) {
  const q = new URLSearchParams({mode:'business', b_profile:profile});
  if (start && end) { q.set('b_range','custom'); q.set('b_start',start); q.set('b_end',end); }
  return '/dashboard/analytics/?' + q;
}

if (typeof module !== 'undefined') module.exports = {homeSalesRanking, homeMonthGoal, homeDailyPoints};
