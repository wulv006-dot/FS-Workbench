// Multi-game home overview (G1). Built only with prepare_home_motion.py --multigame.
// Every module reads closed, published data up to yesterday (Beijing); nothing is computed
// on request. The snapshot contract lives in home-motion-games.js and
// docs/planning/fs-home-multigame-20261210/snapshot-contract.md.

// Compare both progress measures at the estimate's Beijing cutoff, including partial days.
function homeGoalProgress(month, cutoff, actualUsd, targetUsd) {
  const percent = Number.isFinite(actualUsd) && Number.isFinite(targetUsd) && targetUsd > 0
    ? actualUsd / targetUsd * 100 : null;
  const shortfallUsd = percent === null ? null : Math.max(0,targetUsd - actualUsd);
  const start = Date.parse(month + '-01T00:00:00+08:00');
  const next = new Date(month + '-01T00:00:00Z');
  next.setUTCMonth(next.getUTCMonth() + 1);
  const end = next.getTime() - 8 * 3600000;
  const at = /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$/.test(cutoff || '')
    ? Date.parse(cutoff.replace(' ', 'T') + '+08:00') : NaN;
  const timed = at >= start && at <= end;
  const remainingDays = timed ? (end - at) / 86400000 : null;
  const timePercent = timed ? (at - start) / (end - start) * 100 : null;
  const gap = timed && percent !== null ? percent - timePercent : null;
  let dailyUsd = null;
  if (gap !== null) {
    if (shortfallUsd === 0) dailyUsd = 0;
    else if (remainingDays > 0) dailyUsd = shortfallUsd / remainingDays;
  }
  return {percent, remainingDays, timePercent, gap, shortfallUsd, dailyUsd};
}

// Same 403 reading as #1544: a withdrawn Order login is a source denial, not a dashboard one.
async function homeAccessError(response) {
  const body = await response.json().catch(() => null);
  const sourceDenied = body?.status === 'denied';
  const message = sourceDenied && body.reason === 'order_login_lost' ? 'Order 来源登录已失效，需要重新登录。' : '当前账号无此来源权限';
  return Object.assign(Error(message), {status:403, homeSourceDenied:sourceDenied});
}

// The shell's hidden 昨日经营 watcher reads the same closed `main` snapshot (#1544 behaviour).
async function homeYesterdayResponse(day, read, verify) {
  const spec = homeSnapshotSpec(HOME_ALL, 'yesterday', 'cards');
  let published;
  try {
    const response = await read(homeSnapshotQuery(spec, day));
    if (response.status === 401) return response;
    if (response.status === 403) throw await homeAccessError(response);
    if (!response.ok) throw Error('经营快照读取失败');
    published = homeEnvelope(await response.json(), spec);
  } catch (error) {
    if (error.name !== 'AbortError' && !error.status) await verify();
    throw error;
  }
  return new Response(JSON.stringify({...published.data, stale:published.stale,
    status:published.stale ? 'stale' : 'available', expiresInSeconds:900, refreshSeconds:3600}),
    {headers:{'Content-Type':'application/json'}});
}

/* Only mounted by the verified home shell. The shell still owns identity and refresh. */
function mountMotionHome({signal, policy, mainSite, halt}) {
  const root = document.querySelector('#fs-overview');
  if (!root || signal.aborted) return;
  const $ = selector => root.querySelector(selector);
  const dom = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text != null) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const fmt = (v, symbol='', suffix='', digits=2) => {
    if (!Number.isFinite(v)) return '—';
    const text = Math.abs(v).toLocaleString('en-US',{minimumFractionDigits:digits,maximumFractionDigits:digits});
    return (v < 0 && text.replace(/[0.,]/g,'') ? '-' : '') + symbol + text + suffix;
  };
  // A closed cutoff 'D 00:00' reads as "收口至 D-1".
  const closedDay = cutoff => /^\d{4}-\d{2}-\d{2} 00:00$/.test(cutoff || '') ? policy.shift(cutoff.slice(0,10), -1) : cutoff?.slice(0,16) || null;
  const template = root.innerHTML;
  root.hidden = false;
  const STORE = 'fs-home-view';
  const store = {
    get() { try { return sessionStorage.getItem(STORE); } catch { return null; } },
    set(v) { try { sessionStorage.setItem(STORE, JSON.stringify(v)); } catch {} }
  };
  let view = homeParseView(location.search, store.get());
  const invalidGame = view.invalidGame;
  view = {game: view.game, range: view.range};
  const requests = new HomeRequests(signal);
  let ticket = null, goalTicket = null, painted = null, copyTimer, copyEpoch = 0, midnightTimer;
  // Copy text is tagged with the view it describes; a late reply can never leak into another game.
  let copyCards = null, copyGoal = null;
  let bundleCache = null, hotOrder = [...HOME_HOT], extraGame = null, docs = new Map();
  // Last good values per game|range|module, kept for errors and unclosed days. Never shared across games.
  const last = new Map();
  const copy = $('.copy');

  /* ---------- hint line: plain words first, source details on demand ---------- */
  const hints = new Map();
  const hintBox = $('[data-hint]'), hintToggle = $('.hint-toggle'), hintDetail = $('#home-hint-detail');
  function hint(part, main='', detail='') {
    if (main) hints.set(part, {main, detail}); else hints.delete(part);
    const items = [...hints.values()];
    hintBox.hidden = !items.length;
    $('[data-hint-text]').textContent = items.slice(0,2).map(x => x.main).join(' ');
    $('[data-hint-detail]').replaceChildren(...items.map(x => dom('li', x.detail || x.main)));
    hintToggle.hidden = !items.some(x => x.detail);
    if (!items.length && hintToggle.getAttribute('aria-expanded') === 'true') toggle(hintToggle, hintDetail, false);
  }
  // Platform module reports technical states; keep waiting states in the card.
  function report(part, message='') {
    if (!message || /正在读取|正在重试|复核中|等待/.test(message) && !/失败|超过|待核|登录/.test(message)) {hint(part); return;}
    if (part === 'platform') hint(part, 'PS / XBOX / PC 平台毛利暂未全部显示，原因见详情。', message);
    else hint(part, message);
  }
  function toggle(button, panel, open) {
    button.setAttribute('aria-expanded', String(open));
    FSMotion.toggleH(panel, open);
  }
  root.querySelectorAll('.explain').forEach((b,i) => {
    const panel = b.nextElementSibling;
    panel.id = 'home-explain-'+i;
    b.setAttribute('aria-controls', panel.id);
    b.addEventListener('click', () => toggle(b, panel, b.getAttribute('aria-expanded') !== 'true'), {signal});
  });
  hintToggle.addEventListener('click', () => toggle(hintToggle, hintDetail, hintToggle.getAttribute('aria-expanded') !== 'true'), {signal});
  const capsule = $('[data-capsule]'), capsuleDetail = $('#home-capsule-detail');
  capsule.addEventListener('click', () => toggle(capsule, capsuleDetail, capsule.getAttribute('aria-expanded') !== 'true'), {signal});
  function setCapsule(text, detail, state='ok') {
    $('[data-capsule-text]').textContent = text;
    capsule.dataset.state = state;
    $('[data-capsule-detail]').textContent = detail || text;
  }

  /* ---------- four cards ---------- */
  const metricSpecs = [['销售额','sales'],['订单数','orders'],['预估毛利','profit'],['参考毛利率','rate']];
  const cards = metricSpecs.map(([label,key]) => {
    const box = dom('article',null,'metric'), val = dom('strong'), note = dom('small');
    const heading = dom('h3',label);
    heading.id = 'home-metric-'+key;
    box.setAttribute('aria-labelledby', heading.id);
    box.append(heading,val,note); $('.metrics').append(box);
    return {key, box, value:FSMotion.Odo(val), note};
  });
  function showCards(values, scope, label, viewKey) {
    const text = {sales:fmt(values?.sales,'$'), orders:fmt(values?.orders,'','',0), profit:fmt(values?.profit,'$'), rate:fmt(values?.rate,'','%')};
    const notes = {sales:scope+'，全部网站，Admin 已付款', orders:scope+'，全部网站',
      profit:values?.profit != null ? '按参考利润率估算，非实结' : '暂无',
      rate:values?.sales === 0 ? '该时段暂无已付款订单' : values?.rate != null ? 'Order 全部网站参考' : '暂无'};
    for (const c of cards) {
      c.value.set(text[c.key]);
      c.note.textContent = notes[c.key] + (values?.stale && c.key !== 'orders' ? '，已过期' : '');
      c.box.dataset.empty = String(text[c.key] === '—');
    }
    const tag = curatedTag(view.game);
    if (tag && values?.rate != null) cards[3].note.textContent = tag;
    const count = Object.values(text).filter(x => x !== '—').length;
    copyCards = count ? {key:viewKey, text:label + '：销售额 ' + text.sales + '，订单 ' + text.orders + ' 笔，预估毛利 ' + text.profit + '，参考毛利率 ' + text.rate + '。'} : null;
    copy.disabled = !copyCards;
  }
  function clearCards(waiting) {
    for (const c of cards) {c.value.set('—', true); c.note.textContent = waiting; c.box.dataset.empty = 'true';}
    copyEpoch++; clearTimeout(copyTimer); copy.textContent = '复制摘要'; delete copy.dataset.state; copy.disabled = true; copyCards = null;
  }

  /* ---------- goal ring ---------- */
  const goalNumber = FSMotion.Odo($('[data-goal-percent]')), actualNumber = FSMotion.Odo($('[data-goal-actual]'));
  const ring = new FSMotion.Sp(0, v => $('.arc').style.strokeDashoffset = 100 - Math.max(0, Math.min(100, v)), {k:100,c:19,precision:0.005});
  function clearGoal(title, sub, waiting) {
    $('#home-goal-title').textContent = title;
    $('[data-goal-sub]').textContent = sub;
    $('.tick').setAttribute('hidden','');
    goalNumber.set('—', true); actualNumber.set('—', true); ring.jump(0); $('.arc').style.visibility = 'hidden';
    $('[data-goal-target]').textContent = '';
    $('[data-goal-time]').textContent = '';
    $('[data-goal-pace]').textContent = '';
    $('[data-goal-status]').textContent = waiting;
    $('[data-goal-tag]').hidden = true;
    $('[data-goal-link]').hidden = true;
    $('[data-goal-prev]').hidden = true;
    root.querySelector('.goal').dataset.mode = 'ring';
    copyGoal = null;
  }
  function describePace({gap, dailyUsd, remainingDays, shortfallUsd}) {
    if (gap === null || shortfallUsd === 0) return '';
    const days = fmt(remainingDays,'','',1);
    if (remainingDays === 0) return '本月已收口，最终差目标 ' + fmt(shortfallUsd,'$') + '。';
    const points = Math.abs(gap) < 0.05 ? '不足 0.1' : fmt(Math.abs(gap),'','',1);
    return gap >= 0
      ? '跑赢时间进度 ' + points + ' 个百分点；本月还剩 ' + days + ' 天，日均再赚 ' + fmt(dailyUsd,'$') + ' 就达标。'
      : '落后时间进度 ' + points + ' 个百分点；本月还剩 ' + days + ' 天，接下来日均需赚 ' + fmt(dailyUsd,'$') + '。';
  }
  function paintRing({month, actual, target, cutoff, targetLabel, status, explain}) {
    const progress = homeGoalProgress(month, cutoff, actual, target);
    const {percent, timePercent} = progress;
    const rounded = fmt(percent,'','%',1);
    actualNumber.set(fmt(actual,'$'));
    $('[data-goal-target]').textContent = targetLabel;
    if (percent !== null) {
      $('.arc').style.visibility = 'visible'; ring.to(Math.max(0, percent));
      goalNumber.set(actual < 0 ? '0.0%' : progress.shortfallUsd > 0 && rounded === '100.0%' ? '<100%' : rounded);
    } else {goalNumber.set('—'); ring.jump(0); $('.arc').style.visibility = 'hidden';}
    if (timePercent !== null) {
      $('.tick').removeAttribute('hidden'); $('.tick').style.transform = 'rotate(' + 3.6 * timePercent + 'deg)';
      $('[data-goal-time]').textContent = '时间已过 ' + fmt(timePercent,'','%',1);
    } else $('[data-goal-time]').textContent = '';
    let pace = actual < 0 ? '本月目前亏损 ' + fmt(-actual,'$') + '。' : describePace(progress);
    if (progress.shortfallUsd === 0 && Number.isFinite(actual) && Number.isFinite(target)) pace = '本月目标已提前达成，当前超额 ' + fmt(actual - target,'$') + '。';
    $('[data-goal-pace]').textContent = pace;
    $('[data-goal-status]').textContent = status;
    if (explain) $('[data-goal-explain]').textContent = explain;
    return pace;
  }

  /* ---------- requests: published, closed snapshots only ---------- */
  async function read(path, s) {
    const r = await fetch(path, {method:'GET', credentials:'same-origin', cache:'no-store', redirect:'error',
      signal:AbortSignal.any([s, AbortSignal.timeout(65000)])});
    if (r.status === 401) {halt(401); throw Error('登录已失效');}
    if (r.status === 403) throw await homeAccessError(r);
    if (r.status === 409) throw Object.assign(Error('北京日期已变化'), {dateChanged:true});
    if (!r.ok) throw Object.assign(Error('读取失败（HTTP ' + r.status + '）'), {status:r.status});
    return r;
  }
  // One read per snapshot document per load; cards, sites, ranking and the ring share it.
  function snapshot(spec, day, s) {
    const path = homeSnapshotQuery(spec, day);
    if (!docs.has(path)) {
      const promise = read(path, s).then(r => r.json()).then(e => homeEnvelope(e, spec));
      docs.set(path, promise);
      promise.catch(() => { if (docs.get(path) === promise) docs.delete(path); });
    }
    return docs.get(path);
  }
  // FC27 platform projections share one published document (#1544).
  const bundles = new WeakMap();
  async function detail(p, platform, s) {
    const spec = homeSnapshotSpec('FC27', p.range, 'fc');
    if (!bundles.has(p)) bundles.set(p, snapshot(spec, p.day, s));
    const published = await bundles.get(p), d = published.data[platform], q = d?.query, dates = p.fc;
    if (d?.contractId !== 'fc27-detail-analytics-v1' || !d.snapshot_id || q?.end !== dates.end ||
        d.fc_dashboard?.contractId !== 'fc-dashboard-category-v1-20261106' || q?.profile !== 'FC27' ||
        q.start !== dates.start || q.grain !== dates.grain || q.platform !== platform ||
        q.site_group !== 'all' || q.customer !== 'all' || q.product !== 'all' || q.bucket !== 'all' || q.pool !== 'paid')
      throw Error('返回区间或明细版本不一致');
    return {...d, stale:published.stale, ageSeconds:published.ageSeconds, sourceAgeSeconds:published.sourceAgeSeconds,
      publishedAt:published.publishedAt};
  }
  // Published targets and management facts for one month; shared by every view. The shared
  // request lives as long as the page, not a single game's goal ticket: a game switch must
  // not hand the next game an aborted promise. Callers drop stale results themselves.
  async function managementView(month, refresh) {
    if (!refresh && bundleCache?.month === month && Date.now() - bundleCache.at < 300000) return bundleCache.promise;
    const promise = read('/dashboard/management/config/api/view?period=' + month, signal).then(r => r.json());
    bundleCache = {month, at: Date.now(), promise};
    promise.catch(() => { if (bundleCache?.promise === promise) bundleCache = null; });
    return promise;
  }

  /* ---------- game and range switches ---------- */
  const gameSegBox = $('[data-game-seg]');
  let gameSegController = null;
  function gameLabel(key) { return homeGame(key)?.name || key; }
  // `target` is the game about to be shown: a linked or restored non-hot game (?game=NFL27),
  // or the one just picked from 更多游戏. It takes the single extra slot.
  function buildGameSeg(target = view.game) {
    gameSegController?.abort();
    gameSegController = new AbortController();
    if (target !== HOME_ALL && !hotOrder.includes(target)) extraGame = target;
    const keys = [HOME_ALL, ...hotOrder, ...(extraGame ? [extraGame] : [])];
    const pressed = keys.includes(view.game) ? view.game : target;
    const pill = dom('i', null, 'fs-pill'); pill.setAttribute('aria-hidden','true');
    gameSegBox.replaceChildren(pill, ...keys.map(key => {
      const b = dom('button', gameLabel(key));
      b.type = 'button'; b.dataset.range = key; b.setAttribute('aria-pressed', String(key === pressed));
      return b;
    }));
    FSMotion.Seg(gameSegBox, key => select({game:key}), AbortSignal.any([signal, gameSegController.signal]));
  }
  function pressGame(key) {
    if (key === view.game) return;
    const button = () => gameSegBox.querySelector('[data-range="' + CSS.escape(key) + '"]');
    if (!button()) buildGameSeg(key);
    // A rebuilt selector already shows the new extra game pressed; select it directly.
    if (button().getAttribute('aria-pressed') === 'true') select({game:key}); else button().click();
  }
  // Home/End complete the arrow keys that FSMotion.Seg already provides.
  for (const group of [gameSegBox, $('[data-range-seg]')]) {
    group.addEventListener('keydown', e => {
      if (!['Home','End'].includes(e.key)) return;
      const buttons = [...group.querySelectorAll('button')], target = e.key === 'Home' ? buttons[0] : buttons.at(-1);
      e.preventDefault(); target.focus(); target.click();
    }, {signal});
  }
  for (const b of root.querySelectorAll('[data-range-seg] button')) b.setAttribute('aria-pressed', String(b.dataset.range === view.range));
  FSMotion.Seg($('[data-range-seg]'), range => select({range}), signal);
  const more = $('[data-more]'), menu = $('[data-more-menu]');
  function closeMenu(focus) { menu.hidden = true; more.setAttribute('aria-expanded','false'); if (focus) more.focus(); }
  function buildMenu(facts) {
    const groups = new Map();
    const live = HOME_GAMES.filter(g => g.key !== HOME_ALL && !HOME_HOT.includes(g.key));
    for (const g of live) {
      const project = facts?.projects?.find(p => p.profile === g.key);
      const label = g.profile ? project?.group || HOME_TEAMS[g.team] : '暂未接入实时数据';
      if (!groups.has(label)) groups.set(label, []);
      groups.get(label).push(g);
    }
    const order = ['球类运营组','RPG 运营组','综合运营组'];
    const labels = [...groups.keys()].sort((a,b) => (a === '暂未接入实时数据') - (b === '暂未接入实时数据') ||
      (order.indexOf(a) + 1 || 9) - (order.indexOf(b) + 1 || 9));
    menu.replaceChildren(...labels.flatMap(label => [dom('h3', label), ...groups.get(label).map(g => {
      const b = dom('button', g.name); b.type = 'button'; b.dataset.game = g.key;
      if (!g.profile) b.append(dom('em', '未接入'));
      return b;
    })]));
  }
  buildMenu(null);
  more.addEventListener('click', () => {
    const open = menu.hidden;
    menu.hidden = !open; more.setAttribute('aria-expanded', String(open));
    if (open) menu.querySelector('button')?.focus();
  }, {signal});
  more.addEventListener('keydown', e => { if (e.key === 'ArrowDown' && menu.hidden) {e.preventDefault(); more.click();} }, {signal});
  menu.addEventListener('keydown', e => {
    const buttons = [...menu.querySelectorAll('button')], i = buttons.indexOf(document.activeElement);
    if (e.key === 'Escape') {e.preventDefault(); closeMenu(true);}
    else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {e.preventDefault(); (buttons[i + (e.key === 'ArrowDown' ? 1 : -1)] || buttons[i]).focus();}
  }, {signal});
  menu.addEventListener('click', e => {
    const b = e.target.closest('button[data-game]');
    if (!b) return;
    closeMenu(true);
    const g = homeGame(b.dataset.game);
    if (!g.profile) {showUnlinked(g); return;}
    pressGame(g.key);
  }, {signal});
  document.addEventListener('click', e => { if (!menu.hidden && !e.target.closest('.more')) closeMenu(false); }, {signal});

  /* ---------- quick entries and workspaces live outside the overview ---------- */
  const tools = document.getElementById('tools');
  function arrangeTools() {
    if (!tools) return;
    const g = homeGame(view.game), lead = HOME_TOOLS[g?.team === 'sports' && g.key !== 'FC27' ? 'none' : g?.team] || [];
    const order = [...lead, ...HOME_TOOLS.base];
    for (const a of tools.querySelectorAll('a[data-tool]')) {
      const i = order.indexOf(a.dataset.tool);
      a.style.order = String(i < 0 ? 99 : i);
      a.classList.toggle('lead', lead.includes(a.dataset.tool));
      if (a.dataset.tool === 'unified-business' && a.dataset.access === 'available') a.href = $('[data-dashboard]').href;
    }
  }
  if (tools) {
    const observer = new MutationObserver(arrangeTools);
    observer.observe(tools, {childList:true});
    signal.addEventListener('abort', () => observer.disconnect(), {once:true});
  }
  const grid = document.getElementById('workspaces'), wsToggle = document.querySelector('[data-workspace-toggle]');
  function countWorkspaces() {
    if (!grid || !wsToggle) return;
    const n = [...grid.children].filter(card => getComputedStyle(card).display !== 'none').length;
    wsToggle.hidden = !n;
    wsToggle.textContent = grid.classList.contains('open') ? '收起工作区' : '展开全部工作区（' + n + '）';
  }
  if (grid && wsToggle) {
    const observer = new MutationObserver(countWorkspaces);
    observer.observe(grid, {childList:true});
    wsToggle.addEventListener('click', () => {
      const open = grid.classList.toggle('open');
      wsToggle.setAttribute('aria-expanded', String(open));
      countWorkspaces();
    }, {signal});
    countWorkspaces();
    signal.addEventListener('abort', () => observer.disconnect(), {once:true});
  }

  /* ---------- single-day reference rate (prompt only) ----------
     The `days` snapshot is not live yet. Until then only notes 吴律 confirmed are shown,
     for the range that covers that day. No daily request is made. */
  function curatedTag(game) {
    const p = projection();
    return homeCuratedNotes(game, p.dates)[0]?.tag || '';
  }
  function rateHint(game, p) {
    const notes = homeCuratedNotes(game, p.dates);
    if (!notes.length) {hint('rate'); return;}
    hint('rate', notes[0].main, notes.map(x => x.date.slice(5) + '：' + x.detail).join('；'));
    if (view.game === game) {$('[data-goal-tag]').textContent = notes[0].tag; $('[data-goal-tag]').hidden = false;}
  }

  /* ---------- per-view loaders ---------- */
  const chart = homeMotionChart(root, signal);
  const platforms = homeMotionPlatforms(root, {dom, fmt, toggle, detail, report, signal, retryDetail});
  function projection() {
    const day = policy.day(Date.now());
    return homeDates(view.range, day, policy);
  }
  function scopeName() { return view.game === HOME_ALL ? '全站' : gameLabel(view.game); }
  function layoutFor(game) { return game === HOME_ALL ? 'all' : homeGame(game)?.split === 'platform' ? 'fc' : 'site'; }
  const WAITING = '该游戏／区间的后台快照接入中（G0-2）';
  const memo = (game, module) => game + '|' + view.range + '|' + module;

  function loadCards(t, p) {
    const g = homeGame(view.game), scope = scopeName(), rangeName = HOME_RANGES.find(r => r[0] === view.range)[1];
    const label = scope + ' ' + rangeName + '（' + p.period + '）', spec = homeSnapshotSpec(g.key, view.range, 'cards');
    const key = memo(g.key, 'cards');
    hint('cards');
    if (!spec?.ready) {
      clearCards(WAITING);
      setCapsule('快照接入中', scope + rangeName + '的收口快照还没上线，首页不现算，接上后自动显示。', 'busy');
      paintSplitWaiting();
      return;
    }
    const accept = (values, data, note) => {
      if (!t.accept(g.key)) return;
      showCards(values, scope, label, t.key);
      const through = closedDay(values.cutoff);
      setCapsule((values.stale ? '已过期 · ' : '') + '收口至 ' + (through?.slice(5) || '时间待确认'),
        [scope + ' ' + p.period + '，北京时间，截至 ' + (values.cutoff || '待确认'), values.age, note].filter(Boolean).join('，') + '。',
        values.stale ? 'warn' : 'ok');
      $('[data-metrics-main]').textContent = values.main || '';
      if (view.game === HOME_ALL) paintRanking(data?.profile?.supplement, t, values);
      else paintSites(data?.profile?.supplement?.dimensions?.channels, t);
      if (view.range === 'month' && view.game !== HOME_ALL) feedGoal(values, p);
    };
    snapshot(spec, p.day, t.signal).then(published => {
      if (!t.accept(g.key)) return;
      const d = published.data, v = homeSummaryValues(d, g.profile, p.dates, mainSite);
      const main = view.game === HOME_ALL ? v.mainSite(false)?.metrics : null;
      const values = {sales:v.sales, orders:v.orders, rate:v.rate, profit:v.profit, cutoff:v.cutoff, sourceMatches:v.sourceMatches,
        stale:v.stale || !!published.stale, age:homeSnapshotAge(published), dates:p.dates,
        main: main ? '其中 MMOEXP 主站：销售额 ' + fmt(main.revenueUsd?.value,'$') + '，订单 ' + fmt(main.orders?.value,'','',0) +
          ' 笔，预估毛利 ' + fmt(homeEstimatedProfit(main.revenueUsd?.value, main.profitMarginPct?.value),'$') + '。' : ''};
      last.set(key, {values, data:d});
      if (values.stale) hint('cards', '后台还在更新，当前显示收口至 ' + (closedDay(values.cutoff) || '上次') + ' 的数据。');
      accept(values, d);
    }).catch(e => {
      if (!t.current()) return;
      if (e.dateChanged) {load(true); return;}
      if (e.homeSourceDenied || e.status === 403) {
        // Order login lost or source denied: clear this game's old values and ask to log in again.
        last.delete(key);
        clearCards(e.message); paintSplitWaiting(e.message);
        hint('cards', e.message);
        setCapsule(e.homeSourceDenied ? '需重新登录' : '无权限', e.message, 'error');
        return;
      }
      const prev = last.get(key);
      if (prev) {
        // 503, timeout or an unclosed day: same game and range only, with its own cutoff.
        const values = {...prev.values, stale:true};
        hint('cards', '暂时没读到最新快照，先显示收口至 ' + (closedDay(values.cutoff) || '上次') + ' 的上一版。', e.message);
        accept(values, prev.data, '上一版');
        return;
      }
      clearCards(e.notReady ? e.message : '暂无数据'); paintSplitWaiting(e.notReady ? e.message : '暂无数据');
      hint('cards', e.notReady ? scope + '本区间快照尚未生成，生成后自动显示。' : '暂时没拉到' + scope + '数据，点右上角「刷新」重试。', e.message);
      setCapsule(e.notReady ? '等待收口' : '更新失败', e.message, e.notReady ? 'busy' : 'error');
    });
  }
  function paintSplitWaiting(text=WAITING) {
    $('[data-rank-rows]').replaceChildren();
    $('[data-rank-sub]').textContent = projection().period || '';
    $('[data-rank-status]').textContent = text;
  }

  function bars(rows, onPick) {
    const box = dom('div', null, 'rows');
    const max = Math.max(0, ...rows.map(r => Math.abs(r.value) || 0));
    for (const r of rows) {
      const row = dom(r.key && onPick ? 'button' : 'div', null, 'bar-row');
      if (row.tagName === 'BUTTON') {row.type = 'button'; row.addEventListener('click', () => onPick(r.key), {signal});}
      const bar = dom('span', null, 'bar'), ink = dom('i');
      bar.setAttribute('aria-hidden','true'); bar.append(ink);
      row.append(dom('span', r.label, 'name'), bar, dom('span', r.text, 'value'));
      box.append(row);
      const width = new FSMotion.Sp(0, x => ink.style.transform = 'scaleX(' + Math.max(0, x) + ')', {k:170,c:22,precision:0.002});
      width.jump(0); width.to(max ? Math.abs(r.value) / max : 0);
    }
    return box;
  }
  function paintContribution(result, sub) {
    const rows = result.rows.map(r => ({key:r.key, value:r.value,
      label: r.key ? gameLabel(r.key) : '其他游戏（' + r.n + ' 款）',
      text: fmt(r.value,'$','',0) + (r.share != null ? ' · ' + fmt(r.share,'','%',0) : '')}));
    $('[data-rank-rows]').replaceChildren(bars(rows, key => pressGame(key)));
    const top = result.rows.find(r => r.key) || null;
    $('[data-rank-sub]').textContent = result.total > 0 && top?.share != null
      ? sub + '，' + gameLabel(top.key) + ' 销售额最高，占全站 ' + fmt(top.share,'','%',0) + '。点任意游戏看详情。' : sub;
    $('[data-rank-status]').textContent = result.note;
  }
  function paintRanking(supplement, t) {
    if (!t.accept(HOME_ALL)) return;
    const games = supplement?.dimensions?.games;
    if (!Array.isArray(games)) {paintSplitWaiting('分游戏销售额接入中（main 快照待补 games 维度，G0-2）'); return;}
    paintContribution(homeContribution(games, supplement.metrics?.revenueUsd?.value, hotOrder), projection().period);
  }
  // Month ranking before G0-2: management month sales of the published projects (协调方 12/10).
  function paintManagementRanking(b, p) {
    const facts = b?.facts, N = v => typeof v === 'number' && Number.isFinite(v);
    if (facts?.targetPeriod !== p.month || !Array.isArray(facts.projects)) return;
    const games = facts.projects.filter(x => N(x.month?.values?.rev))
      .map(x => ({adminGameId:homeGame(x.profile)?.adminGameId ?? 'p:' + x.profile, revenueUsd:x.month.values.rev}));
    const total = games.reduce((a, x) => a + x.revenueUsd, 0);
    paintContribution(homeContribution(games, total, hotOrder), p.period);
    $('[data-rank-status]').textContent = '暂按经营管理台 ' + facts.projects.length + ' 个立项游戏计，截至 ' + facts.period.end.slice(5) + '。';
  }
  function paintSites(channels, t) {
    if (!t.accept(view.game) || view.game === HOME_ALL) return;
    if (!Array.isArray(channels)) {paintSplitWaiting('站点拆分暂缺'); return;}
    const rows = channels.map(s => ({label:s.name || s.code, value:Number(s.revenueUsd) || 0})).sort((a,b) => b.value - a.value);
    const total = rows.reduce((s,r) => s + r.value, 0);
    for (const r of rows) r.text = fmt(r.value,'$');
    $('[data-rank-rows]').replaceChildren(bars(rows));
    $('[data-rank-sub]').textContent = rows.length && total > 0 ? projection().period + '，' + rows[0].label + ' 占 ' + fmt(rows[0].value / total * 100,'','%',0) : projection().period;
    $('[data-rank-status]').textContent = rows.length ? '' : '本区间暂无已付款订单。';
  }

  /* Goal ring: keyed by game|month|day so a range switch keeps it; a game switch cancels it. */
  let goalState = null;
  function feedGoal(values, p) {
    // The closed month cards and the ring read the same summary document; identical to the cent.
    if (!goalState || goalState.game !== view.game || goalState.month !== p.month || goalState.source !== 'snapshot') return;
    goalState.values = values;
    renderGoal();
  }
  function renderGoal() {
    const s = goalState, g = homeGame(s.game);
    if (!s.configDone) return;
    const box = root.querySelector('.goal'), name = g.name;
    box.dataset.mode = 'ring';
    $('[data-goal-link]').hidden = true;
    $('#home-goal-title').textContent = name + ' 本月预计毛利（美元）';
    $('[data-goal-sub]').textContent = s.source === 'management' ? '管理台口径，截至 ' + (s.values?.end?.slice(5) || '昨天') : '全部网站口径，截至昨天，北京时间';
    const actual = s.values?.profit ?? null, target = s.target, sales = s.values?.sales ?? null;
    const status = () => [s.values?.cutoff ? '收口至 ' + closedDay(s.values.cutoff) : '', s.values?.stale ? '已过期' : '',
      s.error || '', !s.values && !s.error ? '正在读取本月累计预计毛利…' : ''].filter(Boolean).join('，');
    const tag = {key:s.game + '|' + s.month};
    if (s.mode === 'sales' || (target == null && s.salesTarget != null)) {
      $('#home-goal-title').textContent = name + ' 本月销售额进度（美元）';
      const pace = paintRing({month:s.month, actual:sales, target:s.salesTarget, cutoff:s.values?.cutoff,
        targetLabel:'本月目标 ' + fmt(s.salesTarget,'$'), status:status(), explain:'只配了销售额目标，这里按全部网站已付款销售额对比。'});
      copyGoal = {...tag, text:name + ' 本月销售额 ' + fmt(sales,'$') + '，' + pace};
      return;
    }
    if (target == null) {
      box.dataset.mode = 'summary';
      $('[data-goal-link]').textContent = '去经营管理台设置 →';
      $('#home-goal-title').textContent = name + ' 本月累计表现';
      actualNumber.set(fmt(actual,'$'));
      $('[data-goal-target]').textContent = s.denied ? s.error : '经营管理台还没有设置本月目标';
      $('[data-goal-pace]').textContent = '本月销售额 ' + fmt(sales,'$') + '，参考毛利率 ' + fmt(s.values?.rate,'','%') + '。';
      $('[data-goal-status]').textContent = status();
      $('[data-goal-link]').hidden = !!s.denied;
      copyGoal = {...tag, text:name + ' 本月预计毛利 ' + fmt(actual,'$')};
      return;
    }
    const explain = s.source === 'management'
      ? '先用经营管理台的同一份每日数据：' + name + ' 全部网站已付款销售额乘以 Order 参考利润率，算到昨天为止，再和月目标比较。口径和以后的首页快照相同，只是截止时间以管理台为准。环上的黑刻度是时间走到哪了，进度越过刻度说明跑赢时间。'
      : '拿 ' + name + ' 全部网站的付款销售额，乘以同期 Order 参考利润率，算到昨天为止，再和经营管理台的月目标比较。本月预计毛利和右侧选「本月」时的预估毛利是同一个数。环上的黑刻度是时间走到哪了，进度越过刻度说明跑赢时间。';
    const pace = paintRing({month:s.month, actual, target, cutoff:s.values?.cutoff, targetLabel:'本月目标 ' + fmt(target,'$'), status:status(), explain});
    copyGoal = {...tag, text:s.month + ' ' + name + ' 全部网站预计毛利（美元）' + fmt(actual,'$') + '，本月目标 ' + fmt(target,'$') + '，' + pace};
  }
  function loadGoal(p, refresh) {
    const game = view.game, key = homeViewKey(game, 'goal', p.day);
    if (goalTicket?.key === key && (goalTicket.pending || !refresh)) return;
    goalTicket?.controller.abort();
    const controller = new AbortController(), s = AbortSignal.any([signal, controller.signal]);
    const job = {key, controller, pending:true};
    goalTicket = job;
    const current = () => !s.aborted && goalTicket === job && view.game === game;
    const month = homeDates('month', p.day, policy);
    if (month.empty) {job.pending = false; return monthEmpty(month);}
    if (game === HOME_ALL) return loadOverview(month, refresh, job, s, current);
    const g = homeGame(game), spec = homeSnapshotSpec(game, 'month', 'cards');
    const source = spec?.ready ? 'snapshot' : 'management';
    goalState = {game, month:month.month, values:null, target:null, salesTarget:null, source};
    clearGoal(g.name + ' 本月预计毛利（美元）', '全部网站口径，截至昨天，北京时间', '正在读取本月目标与累计进度…');
    const config = managementView(month.month, refresh).then(b => {
      if (!current()) return;
      goalState.target = homeTarget(b.config, game, month.month);
      goalState.salesTarget = goalState.target == null ? homeTarget(b.config, game, month.month, 'rev') : null;
      if (source === 'management') {
        goalState.values = homeProjectMonth(b, game, month.month, p.day);
        if (!goalState.values) goalState.error = '经营管理台本月还没有 ' + g.name + ' 的累计数据';
      }
      adoptConfig(b);
    }).catch(e => {
      if (!current()) return;
      goalState.error = e.status === 403 ? '当前账号暂无经营管理台查看权限，目标暂不显示' : '本月目标暂时没读到';
      goalState.denied = e.status === 403;
    }).finally(() => { if (current()) {goalState.configDone = true; renderGoal();} });
    const estimate = source === 'snapshot' ? snapshot(spec, p.day, s).then(published => {
      if (!current()) return;
      const v = homeSummaryValues(published.data, g.profile, month.dates, mainSite);
      goalState.values = {...v, stale:v.stale || !!published.stale};
      renderGoal();
    }).catch(e => {
      if (!current()) return;
      if (e.homeSourceDenied) {goalState.values = null; goalState.error = e.message;}
      else goalState.error = goalState.error || '累计预计毛利暂时没读到：' + e.message;
    }) : Promise.resolve();
    Promise.allSettled([config, estimate]).then(() => {
      if (!current()) return;
      job.pending = false;
      renderGoal();
      rateHint(game, projection());
    });
  }
  function adoptConfig(b) {
    const order = homeHotOrder(b.config);
    buildMenu(b.facts);
    if (order.join() !== hotOrder.join()) {hotOrder = order; buildGameSeg();}
  }
  function loadOverview(p, refresh, job, s, current) {
    goalState = null;
    clearGoal('全站本月预计毛利（美元）', '管理台口径：各游戏预计毛利合计', '正在读取本月目标与累计进度…');
    $('[data-board-rows]').replaceChildren();
    $('[data-board-status]').textContent = '正在读取各游戏本月进度…';
    managementView(p.month, refresh).then(b => {
      if (!current()) return;
      job.pending = false;
      adoptConfig(b);
      const o = homeOverview(b, p.month, p.day);
      if (!o) throw Error('经营管理台本月数据尚未就绪');
      const cutoff = policy.shift(o.end, 1) + ' 00:00';
      const missing = o.total - o.count;
      const status = '实绩覆盖 ' + o.count + '/' + o.total + ' 款 · 数据截至 ' + o.end.slice(5) + (missing > 0 ? '。还有 ' + missing + ' 款本月暂无实绩，未计入' : '') + '。与右侧四卡口径不同，见「这块怎么读」。';
      const pace = paintRing({month:p.month, actual:o.profit, target:o.target, cutoff, targetLabel:'本月目标 ' + fmt(o.target,'$'), status,
        explain:'这里和经营管理台首页总览卡是同一组数：每个游戏用自己的全部网站销售额乘以自己的 Order 参考利润率，再把各游戏加起来，算到昨天为止。右侧四卡的预估毛利是全站销售额整体乘以全站整体参考利润率，并按所选区间计算，所以两边数字不同。'});
      copyGoal = {key:HOME_ALL + '|' + p.month, text:p.month + ' 全站预计毛利（管理台口径）' + fmt(o.profit,'$') + '，本月目标 ' + fmt(o.target,'$') + '，' + pace};
      paintBoard(o);
      const notes = hotOrder.flatMap(k => homeCuratedNotes(k, {start:p.month + '-01', end:o.end}).map(n => ({...n, key:k})));
      if (notes.length) hint('rate', notes[0].main, notes.map(n => gameLabel(n.key) + ' ' + n.date.slice(5) + '：' + n.detail).join('；'));
      else hint('rate');
    }).catch(e => {
      if (!current()) return;
      job.pending = false;
      const text = e.status === 403 ? '当前账号暂无经营管理台查看权限，全站目标暂不显示。' : '全站目标暂时没读到：' + e.message;
      $('[data-goal-status]').textContent = text;
      $('[data-board-status]').textContent = text;
    });
  }
  function paintBoard(o) {
    const rows = hotOrder.map(key => o.rows.find(r => r.key === key)).filter(Boolean);
    $('[data-board-sub]').textContent = '竖线是时间已过 ' + fmt(o.timePercent,'','%',1) + '，数据截至 ' + o.end.slice(5) + '；条越过竖线说明跑赢时间。点一行看该游戏。';
    $('[data-board-rows]').replaceChildren(...rows.map(r => {
      const li = dom('li'), b = dom('button'), track = dom('span', null, 'track'), ink = dom('i'), tickMark = dom('b');
      b.type = 'button';
      track.setAttribute('aria-hidden','true');
      if (Number.isFinite(o.timePercent)) tickMark.style.left = o.timePercent + '%';
      ink.dataset.slow = String(r.gap !== null && r.gap < 0);
      track.append(ink, tickMark);
      const tag = homeCuratedNotes(r.key, {start:o.end.slice(0, 8) + '01', end:o.end})[0]?.tag;
      const value = r.actual !== null && r.actual < 0 ? '亏损' : fmt(r.percent,'','%',1);
      const note = (tag ? tag + '，' : r.gap === null ? '' : (r.gap >= 0 ? '跑赢 ' : '落后 ') + fmt(Math.abs(r.gap),'','',1) + ' 个百分点，') + '目标 ' + fmt(r.target,'$','',0);
      b.append(dom('span', gameLabel(r.key), 'name'), track, dom('span', value, 'value'), dom('small', note));
      b.addEventListener('click', () => pressGame(r.key), {signal});
      li.append(b);
      const width = new FSMotion.Sp(0, x => ink.style.width = Math.max(0, Math.min(1, x)) * 100 + '%', {k:170,c:22,precision:0.002});
      width.jump(0); width.to(Math.max(0, (r.percent || 0) / 100));
      return li;
    }));
    $('[data-board-status]').textContent = '';
  }
  // On the 1st, 本月 has no closed day yet: yesterday belongs to last month.
  function monthEmpty(m) {
    clearGoal((view.game === HOME_ALL ? '全站' : gameLabel(view.game)) + ' 本月预计毛利（美元）', '本月刚开始，昨天属于上月', '本月刚开始，昨天属于上月。');
    $('[data-goal-prev]').href = homePreviousMonthHref(view.game, m.previous);
    $('[data-goal-prev]').hidden = false;
    $('[data-board-rows]').replaceChildren();
    $('[data-board-status]').textContent = '本月刚开始，昨天属于上月。';
  }
  function showUnlinked(g) {
    requests.stop(); goalTicket?.controller.abort(); goalTicket = null;
    root.querySelector('.overview-grid').dataset.layout = 'unlinked';
    clearCards('未接入');
    clearGoal(g.name + ' 暂未接入首页实时看板', '这款游戏还没有接通 Admin / Order 自动取数', '首页暂时看不到销售额和毛利，可先去经营管理台看立项信息。');
    root.querySelector('.goal').dataset.mode = 'summary';
    $('[data-goal-link]').textContent = '去经营管理台看立项信息 →'; $('[data-goal-link]').hidden = false;
    for (const b of gameSegBox.querySelectorAll('button')) b.setAttribute('aria-pressed','false');
    hints.clear(); hint('');
    painted = null; ticket = null;
  }

  /* ---------- FC27 trend and platforms ---------- */
  function showDetail(d) {
    const fc = d.fc_dashboard, rows = fc.trend || [];
    const points = rows.map(row => ({date:row.date, value:Number.isFinite(row.gross_profit_cny) ? row.gross_profit_cny : null}));
    chart(points);
    const n = points.filter(row => row.value !== null).length;
    const coverage = fc.coverage || {};
    const missing = d.coverage?.missing_days || [];
    const details = ['走势时点 ' + n + '/' + points.length, homeSnapshotAge(d), d.stale ? '已过期' : '',
      coverage.status === 'partial' ? '发货统计为部分覆盖' : '', coverage.reconciliation_status === 'mismatch' ? 'Order 发货汇总对账存在差异' : '',
      missing.length ? '缺日 ' + missing.join('、') : '', !d.source_period?.end ? '接口未返回有效截止时间' : ''].filter(Boolean).join('，');
    let main = '';
    if (d.stale) main = '发货毛利还在后台更新，当前显示收口至 ' + (closedDay(d.source_period?.end) || '上次') + ' 的数据。';
    else if (missing.length) main = '有 ' + missing.length + ' 天（' + missing.map(x => x.slice(5)).join('、') + '）暂缺发货毛利，曲线已在缺口处断开。';
    else if (coverage.reconciliation_status === 'mismatch') main = '发货毛利与总单数略有出入，仅供参考，详细核对请进数据看板。';
    else if (n !== points.length && points.length) main = '有 ' + (points.length - n) + ' 个时点暂缺发货毛利，曲线已在缺口处断开。';
    // Every range is closed, so nothing here is marked 盘中.
    $('[data-chart-status]').textContent = d.stale ? '已过期，收口至 ' + (closedDay(d.source_period?.end) || '上次') : '';
    hint('chart', main, details);
  }
  let fcJob;
  const retryFc = $('[data-retry-fc]');
  function loadFc(p, retry=false) {
    const key = 'FC27|' + view.range + '|' + p.day;
    if (fcJob?.key === key && fcJob.pending) return;
    fcJob?.controller.abort();
    const spec = homeSnapshotSpec('FC27', view.range, 'fc');
    const beginReview = fcJob?.key === key && fcJob.beginPlatformReview;
    const job = {key, controller:new AbortController(), pending:true};
    fcJob = job;
    const s = AbortSignal.any([signal, job.controller.signal]);
    retryFc.hidden = true;
    hint('chart'); hint('platform');
    if (p.empty || !spec?.ready) {
      job.pending = false;
      chart([]); platforms.clear();
      $('[data-chart-period]').textContent = p.period;
      $('[data-platform-period]').textContent = p.period;
      $('[data-chart-status]').textContent = p.empty ? '本月刚开始，昨天属于上月。' : WAITING;
      $('[data-platform-status]').textContent = p.empty ? '' : WAITING;
      return;
    }
    if (!beginReview) {
      chart([]); platforms.clear();
      $('[data-chart-period]').textContent = p.period;
      $('[data-platform-period]').textContent = p.period;
    } else beginReview();
    $('[data-chart-status]').textContent = beginReview ? '正在复核发货走势，仍可查看上次读取的同区间数据。' : (retry ? '正在重试' : '正在读取') + ' FC27 发货走势，四卡和月目标独立更新。';
    $('[data-platform-status]').textContent = beginReview ? '正在复核本区间的平台明细，保留的上次读数已标为复核中。' : '正在读取本区间的 FC 发货快照与平台明细。';
    function fail(error) {
      if (s.aborted) return;
      if (error.dateChanged) {load(true); return;}
      job.controller.abort();
      job.pending = false; job.beginPlatformReview = null;
      chart([]); platforms.clear();
      $('[data-chart-period]').textContent = p.period;
      $('[data-platform-period]').textContent = p.period;
      $('[data-chart-status]').textContent = error.message;
      $('[data-platform-status]').textContent = '平台明细未取得：' + error.message;
      hint('chart', error.homeSourceDenied ? error.message : '暂时没拉到 FC27 发货毛利，可点卡片里的「重试发货数据」。', '发货走势：' + error.message);
      hint('platform');
      retryFc.hidden = error.status === 403;
    }
    detail(p, 'all', s).then(d => {
      if (s.aborted) return;
      $('[data-chart-period]').textContent = homeSourcePeriod(d) + (p.fc.grain === 'hour' ? '，按小时统计' : '，按发货日统计');
      showDetail(d);
      job.beginPlatformReview = platforms.show(d, p, s, fail, busy => {job.pending = busy;});
    }).catch(fail);
  }
  function stopFc() { fcJob?.controller.abort(); fcJob = null; chart([]); platforms.clear(); hint('chart'); hint('platform'); }
  function retryDetail() {
    docs = new Map();
    loadFc(projection(), true);
  }
  retryFc.addEventListener('click', retryDetail, {signal});

  /* ---------- selection ---------- */
  function remember() {
    store.set(view);
    try {
      const search = homeViewSearch(location.search, view);
      if (search !== location.search) history.replaceState(history.state, '', location.pathname + search + location.hash);
    } catch {}
  }
  function select(change) {
    view = {...view, ...change};
    remember();
    load(false);
  }
  function load(refresh) {
    const q = projection(), key = homeViewKey(view.game, view.range, q.day);
    const gameChanged = painted !== view.game;
    docs = new Map();
    clearTimeout(midnightTimer);
    // At Beijing midnight yesterday moves on; reload against the new anchor date.
    const midnight = Date.parse(q.day + 'T00:00:00+08:00') + 86400000;
    midnightTimer = setTimeout(() => load(true), Math.max(1, midnight - Date.now()));
    if (!ticket || ticket.key !== key || refresh) {
      ticket = requests.begin({...view});
      ticket.key = key;
      copyCards = null; copy.disabled = true;
      if (gameChanged) {
        clearCards('正在读取…');
        hints.clear(); hint('');
        $('[data-rank-rows]').replaceChildren(); $('[data-rank-sub]').textContent = '';
        setCapsule('正在读取…', '正在读取所选游戏的收口数据。', 'busy');
      } else for (const c of cards) c.note.textContent = '正在切换至' + (q.period || '本月');
    }
    painted = view.game;
    const layout = layoutFor(view.game), g = homeGame(view.game);
    root.querySelector('.overview-grid').dataset.layout = layout;
    $('[data-dashboard]').href = q.empty ? homePreviousMonthHref(view.game, q.previous) : homeDashboardHref(view.game, view.range, q.dates);
    $('.metrics').setAttribute('aria-label', scopeName() + ' 全部网站经营指标');
    $('[data-metrics-explain]').textContent = '四个数都是' + scopeName() + '全部网站的口径，全部截至昨天、已收口：销售额和订单数取 Admin 已付款订单，参考毛利率取 Order 同期参考利润率，预估毛利 = 销售额 × 参考毛利率，四舍五入到美分，不是实结利润。随上方时间切换。';
    if (layout === 'all') {
      $('[data-rank-title]').textContent = '热门游戏贡献排行（销售额）';
      $('[data-rank-explain]').textContent = '按 Admin 全部网站已付款销售额排，占比 = 该游戏销售额 ÷ 同一次读取的全站销售额。热门 5 款各一行，其余合并为「其他游戏」放在最后，只数有销售的游戏。点一行切到该游戏。';
      $('[data-rank-note]').hidden = false; $('[data-rank-note]').textContent = '全站毛利走势接入中（第二期），可先去数据看板查看。';
    } else if (layout === 'site') {
      $('[data-rank-title]').textContent = g.name + ' 各站点销售额（美元）';
      $('[data-rank-explain]').textContent = '按 Admin 付款站点统计销售额，不按主机平台拆分。';
      $('[data-rank-note]').hidden = false; $('[data-rank-note]').textContent = '该游戏毛利走势接入中，可先去数据看板查看 →';
    } else {$('[data-rank-note]').hidden = true; $('[data-trend-title]').textContent = g.name + ' 发货毛利走势（人民币）';}
    if (invalidGame && !hints.has('url')) hint('url', '链接里的游戏「' + invalidGame + '」不在首页列表，已回到全站。', '可选游戏：' + HOME_GAMES.filter(x => x.profile).map(x => x.name).join('、') + '。');
    arrangeTools();
    if (q.empty) {
      clearCards('本月刚开始，昨天属于上月');
      setCapsule('本月刚开始', '本月还没有收口的日子，昨天属于上月。', 'ok');
      paintSplitWaiting('本月刚开始，昨天属于上月。');
      hint('cards', '本月刚开始，昨天属于上月；可点右上角「进入数据看板」看上月。');
    } else loadCards(ticket, q);
    loadGoal(q, refresh);
    // Month ranking before G0-2 comes from the management bundle on every switch to 本月,
    // not only when the overview reloads (a range switch keeps the same goal ticket).
    if (view.game === HOME_ALL && view.range === 'month' && !q.empty && !homeSnapshotSpec(HOME_ALL, 'month', 'ranking')?.ready) {
      const t = ticket;
      managementView(q.month, false).then(b => { if (t.current() && t.accept(HOME_ALL)) paintManagementRanking(b, projection()); }).catch(() => {});
    }
    if (layout === 'fc') loadFc(q); else if (fcJob) stopFc();
    if (view.game !== HOME_ALL) rateHint(view.game, q);
  }

  copy.addEventListener('click', async () => {
    // Only text describing the selection on screen right now; a previous game's figures never leak in.
    const cardsKey = homeViewKey(view.game, view.range, projection().day);
    const parts = [copyCards?.key === cardsKey ? copyCards.text : '',
      copyGoal?.key === view.game + '|' + projection().month ? copyGoal.text : ''];
    const text = parts.filter(Boolean).join(' '), seq = ++copyEpoch;
    if (!parts[0]) return;
    let ok = true;
    try {await navigator.clipboard.writeText(text);} catch {ok = false;}
    if (signal.aborted || seq !== copyEpoch) return;
    clearTimeout(copyTimer);
    FSMotion.fitWidth(copy, () => {copy.textContent = ok ? '已复制摘要' : '复制失败，请重试'; copy.dataset.state = ok ? 'done' : 'error';});
    copyTimer = setTimeout(() => FSMotion.fitWidth(copy, () => {copy.textContent = '复制摘要'; delete copy.dataset.state;}), 1800);
  }, {signal});
  // The shell's own refresh re-verifies identity before it calls back into this view.
  $('[data-refresh]').addEventListener('click', () => {
    const legacy = document.getElementById('refresh');
    if (legacy && !legacy.disabled) legacy.click(); else load(true);
  }, {signal});

  buildGameSeg();
  remember();
  signal.addEventListener('abort', () => {
    requests.stop(); goalTicket?.controller.abort(); fcJob?.controller.abort(); gameSegController?.abort();
    copyEpoch++; clearTimeout(copyTimer); clearTimeout(midnightTimer); ring.stop();
    root.hidden = true; root.innerHTML = template;
  }, {once:true});
  // Like P1, the shell's first summary check performs the first load.
  return () => load(true);
}
