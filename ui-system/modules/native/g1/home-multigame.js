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
    if (response.status === 403) {
      const error = await homeAccessError(response);
      // The same source backs the visible overview: tell it, so it withdraws its kept
      // figures for every range (the backend withdraws 昨天, 周 and 月 of `main` together).
      if (error.homeSourceDenied) document.dispatchEvent(new CustomEvent('fs-home-source-withdrawn', {detail:{message:error.message}}));
      throw error;
    }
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
  // Every figure that belongs to the cards' range goes together: values, the explanation
  // line with the main-site split, and the copy text.
  function clearCards(waiting) {
    for (const c of cards) {c.value.set('—', true); c.note.textContent = waiting; c.box.dataset.empty = 'true';}
    $('[data-metrics-main]').textContent = '';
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
  function publishedPeriod(published, requested) {
    if (published.retained !== true) return requested;
    const day = published.sourceAnchor;
    if (published.stale !== true || !/^\d{4}-\d{2}-\d{2}$/.test(day) || day >= requested.day ||
        published.sourceCutoff !== day + ' 00:00' ||
        requested.range === 'month' && day.slice(0, 7) !== requested.month)
      throw Error('上一版快照的收口日期无效');
    const actual = homeDates(requested.range, day, policy);
    if (actual.empty) throw Error('本月暂无已收口日期');
    return actual;
  }
  // FC27 platform projections share one published document (#1544). The last success for
  // the same range and cutoff stays on screen through an ordinary 503 or timeout, marked
  // stale with its own cutoff; a source denial or another cutoff never reuses it.
  const bundles = new WeakMap();
  // Kept FC versions, one per range and closed cutoff (FC27|range|start|end).
  const fcKept = new Map();
  const fcKey = p => ['FC27', p.range, p.dates.start, p.dates.end].join('|');
  // A closed FC period runs from the first day 00:00 to the day after the last day 00:00.
  const fcClosed = p => ({start:p.dates.start + ' 00:00', end:policy.shift(p.dates.end, 1) + ' 00:00'});
  function checkClosed(period, p) {
    const want = fcClosed(p);
    if (period?.start !== want.start || period?.end !== want.end)
      throw Object.assign(Error('发货快照的来源截止为 ' + (period?.end || '未知') + '，不是收口时刻 ' + want.end + '，本区间暂不显示'), {notClosed:true});
  }
  async function detail(p, platform, s) {
    const spec = homeSnapshotSpec('FC27', p.range, 'fc');
    if (!bundles.has(p)) bundles.set(p, snapshot(spec, p.day, s).then(published => {
      checkClosed(published.data?.all?.source_period, publishedPeriod(published, p));
      return published;
    }).then(published => {
      fcKept.set(fcKey(publishedPeriod(published, p)), published);
      return published;
    }, error => {
      const ordinary = !error.preparing && !error.homeSourceDenied && error.status !== 403 && error.status !== 401 && !error.dateChanged && error.name !== 'AbortError';
      const kept = fcKept.get(fcKey(p));
      if (ordinary && kept) return {...kept, stale:true, retained:error.message};
      throw error;
    }));
    const published = await bundles.get(p), actual = publishedPeriod(published, p);
    const d = published.data[platform], q = d?.query, dates = actual.fc;
    checkClosed(d?.source_period, actual);
    if (d?.contractId !== 'fc27-detail-analytics-v1' || !d.snapshot_id || q?.end !== dates.end ||
        d.fc_dashboard?.contractId !== 'fc-dashboard-category-v1-20261106' || q?.profile !== 'FC27' ||
        q.start !== dates.start || q.grain !== dates.grain || q.platform !== platform ||
        q.site_group !== 'all' || q.customer !== 'all' || q.product !== 'all' || q.bucket !== 'all' || q.pool !== 'paid')
      throw Error('返回区间或明细版本不一致');
    return {...d, stale:published.stale, retained:published.retained, ageSeconds:published.ageSeconds,
      sourceAgeSeconds:published.sourceAgeSeconds, publishedAt:published.publishedAt};
  }
  // Published targets and management facts for one month; shared by every view. The shared
  // request lives as long as the page, not a single game's goal ticket: a game switch must
  // not hand the next game an aborted promise. Callers drop stale results themselves.
  async function managementView(month, refresh) {
    if (!refresh && bundleCache?.month === month && Date.now() - bundleCache.at < 300000) return bundleCache.promise;
    const promise = read('/dashboard/management/config/api/view?period=' + month, signal).then(r => r.json())
      .then(async b => ({...b, versionMatches: await homeTargetVersionMatches(b)}));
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
  const sameDates = (a, b) => !!a && !!b && a.start === b.start && a.end === b.end;
  // The text for the range a version really covers; the current selection's wording only
  // when it is the current range.
  function periodText(dates, p) {
    if (sameDates(dates, p.dates)) return p.period;
    return dates.start === dates.end ? dates.start : dates.start.slice(5) + ' 至 ' + dates.end.slice(5);
  }
  // Source denied (Order login lost or no right): every figure from that source goes, in
  // every range and game, together with kept versions and the FC trend.
  function withdraw(message, denied) {
    last.clear(); fcKept.clear(); docs = new Map(); copyGoal = null;
    requests.stop(); ticket = null;
    if (goalState?.source === 'snapshot') {
      goalTicket?.controller.abort(); goalTicket = null; goalState = null;
      clearGoal(gameLabel(view.game) + ' 本月预计毛利（美元）', '', message);
    }
    clearCards(message); paintSplitWaiting(message);
    hint('cards', message);
    setCapsule(denied ? '需重新登录' : '无权限', message, 'error');
    if (fcJob) stopFc();
  }
  document.addEventListener('fs-home-source-withdrawn', e => withdraw(e.detail?.message || 'Order 来源登录已失效，需要重新登录。', true), {signal});
  // ⑦ 409 date_changed: re-read on the new date, or wait for this browser's date with a cap.
  let dateWait = {day:null, tries:0, timer:null};
  function dateChanged(requestDay) {
    if (dateWait.timer) return;
    const next = homeDateRetry(requestDay, policy.day(Date.now()), dateWait.day === requestDay ? dateWait.tries : 0, Date.now());
    dateWait = {day:requestDay, tries:next.tries, timer:null};
    if (next.action === 'reload') {load(true); return;}
    if (next.action === 'stop') {
      hint('date', '服务器的北京日期和本机不一致，已停止自动重读。请检查本机时间后点「刷新」。');
      setCapsule('日期不一致', '服务器已进入新的北京日期，本机日期仍是 ' + requestDay + '。', 'error');
      return;
    }
    hint('date', '北京日期刚变化，约 ' + Math.ceil(next.wait / 1000) + ' 秒后按新日期重读。');
    dateWait.timer = setTimeout(() => {dateWait.timer = null; load(true);}, next.wait);
  }

  function loadCards(t, p) {
    const g = homeGame(view.game), scope = scopeName(), rangeName = HOME_RANGES.find(r => r[0] === view.range)[1];
    const spec = homeSnapshotSpec(g.key, view.range, 'cards');
    const key = [g.key, p.range, p.range === 'month' ? p.month : ''].join('|');
    hint('cards');
    if (spec?.state === 'preparing') {
      clearCards(HOME_PREPARING); paintSplitWaiting(HOME_PREPARING);
      if (view.range === 'month' && view.game !== HOME_ALL) feedGoal(null, p);
      setCapsule('数据准备中', scope + rangeName + '：' + HOME_PREPARING, 'busy');
      return;
    }
    if (!spec?.ready) {
      clearCards(WAITING);
      setCapsule('快照接入中', scope + rangeName + '的收口快照还没上线，首页不现算，接上后自动显示。', 'busy');
      paintSplitWaiting();
      return;
    }
    const accept = (values, data, note) => {
      if (!t.accept(g.key)) return;
      const text = periodText(values.dates, p);
      showCards(values, scope, scope + ' ' + rangeName + '（' + text + '）', t.key);
      const through = closedDay(values.cutoff);
      setCapsule((values.stale ? '已过期 · ' : '') + '收口至 ' + (through?.slice(5) || '时间待确认'),
        [scope + ' ' + text + '，北京时间，截至 ' + (values.cutoff || '待确认'), values.age, note].filter(Boolean).join('，') + '。',
        values.stale ? 'warn' : 'ok');
      $('[data-metrics-main]').textContent = values.main || '';
      if (view.game === HOME_ALL) paintRanking(data?.profile?.supplement, t, text, values);
      else paintSites(data?.profile?.supplement, t, text, values);
      if (view.range === 'month' && view.game !== HOME_ALL) feedGoal(values, p);
    };
    snapshot(spec, p.day, t.signal).then(published => {
      if (!t.accept(g.key)) return;
      const d = published.data, v = homeSummaryValues(d, g.profile, publishedPeriod(published, p).dates, mainSite);
      const main = view.game === HOME_ALL && v.sales !== null ? v.mainSite(false)?.metrics : null;
      const values = {sales:v.sales, orders:v.orders, rate:v.rate, profit:v.profit, cutoff:v.cutoff, sourceMatches:v.sourceMatches,
        stale:v.stale || !!published.stale, age:homeSnapshotAge(published), dates:v.dates, usd:v.usd, closed:v.closed,
        main: main ? '其中 MMOEXP 主站（' + periodText(v.dates, p) + '）：销售额 ' + fmt(main.revenueUsd?.value,'$') + '，订单 ' + fmt(main.orders?.value,'','',0) +
          ' 笔，预估毛利 ' + fmt(homeEstimatedProfit(main.revenueUsd?.value, main.profitMarginPct?.value),'$') + '。' : ''};
      if (!v.closed) hint('cards', '快照的来源截止不是收口时刻（应为 ' + p.dates.end + ' 次日 00:00），本区间数字暂不显示。');
      else if (!v.usd) hint('cards', '快照金额不是美元，销售额和预估毛利暂不显示。');
      else if (values.stale) hint('cards', '后台还在更新，当前显示收口至 ' + (closedDay(values.cutoff) || '上次') + ' 的数据。');
      if (v.closed && v.usd) last.set(key, {values, data:d});
      accept(values, d);
    }).catch(e => {
      if (!t.current()) return;
      if (e.dateChanged) {dateChanged(p.day); return;}
      if (e.homeSourceDenied || e.status === 403) {withdraw(e.message, e.homeSourceDenied); return;}
      const prev = last.get(key);
      // Waiting for closure: the previous closed version, with its own dates. Any other
      // failure: only a version with the same dates (the same cutoff).
      // FC27 本月 「数据准备中」 never falls back to a kept version.
      if (prev && !e.preparing && (e.notReady || sameDates(prev.values.dates, p.dates))) {
        const values = {...prev.values, stale:true};
        hint('cards', (e.notReady ? scope + periodText(p.dates, p) + '还在等待收口，先显示 ' : '暂时没读到最新快照，先显示 ') +
          periodText(values.dates, p) + '（收口至 ' + (closedDay(values.cutoff) || '上次') + '）的上一版。', e.message);
        accept(values, prev.data, '上一版');
        return;
      }
      clearCards(e.notReady ? e.message : '暂无数据'); paintSplitWaiting(e.notReady ? e.message : '暂无数据');
      if (view.range === 'month' && view.game !== HOME_ALL) feedGoal(null, p);
      hint('cards', e.preparing ? e.message : e.notReady ? scope + '本区间快照尚未生成，生成后自动显示。' : '暂时没拉到' + scope + '数据，点右上角「刷新」重试。', e.message);
      setCapsule(e.preparing ? '数据准备中' : e.notReady ? '等待收口' : '更新失败', e.message, e.notReady ? 'busy' : 'error');
    });
  }
  function paintSplitWaiting(text=WAITING, sub) {
    $('[data-rank-rows]').replaceChildren();
    $('[data-rank-sub]').textContent = sub ?? projection().period ?? '';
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
  // Amounts keep cents. An unknown value shows 「—」 and draws no bar.
  function paintContribution(rows, sub, status) {
    $('[data-rank-rows]').replaceChildren(bars(rows.map(r => ({...r, value:r.value ?? 0,
      text: fmt(r.value,'$') + (r.share != null ? ' · ' + fmt(r.share,'','%',1) : '')})), key => pressGame(key)));
    $('[data-rank-sub]').textContent = sub;
    $('[data-rank-status]').textContent = status;
  }
  const ADMIN_RANK_EXPLAIN = '按 Admin 全部网站已付款销售额排，占比 = 该游戏销售额 ÷ 同一次读取的全站销售额。热门 5 款各一行，其余合并为「其他游戏」放在最后，只数有销售的游戏。点一行切到该游戏。';
  function paintRanking(supplement, t, text, values) {
    if (!t.accept(HOME_ALL)) return;
    $('[data-rank-explain]').textContent = ADMIN_RANK_EXPLAIN;
    const games = supplement?.dimensions?.games, state = homeReady(HOME_ALL, view.range, 'ranking');
    // Absent on 本月: the management ranking paints instead.
    if (!state && view.range === 'month') return;
    if (state !== 'ready') {paintSplitWaiting(state === 'preparing' ? HOME_PREPARING : WAITING, text); return;}
    if (!values.usd || values.sales === null) {paintSplitWaiting('本区间全站销售额暂缺，排行不显示。', text); return;}
    // No games rows in this reply (an older version): 数据准备中, never an empty list or rows
    // from another version. 「本区间暂无成交」 is only for a zero total.
    if (!Array.isArray(games) || (!games.length && values.sales !== 0)) {paintSplitWaiting(HOME_PREPARING, text); return;}
    const c = homeContribution(games, values.sales, hotOrder);
    const rows = c.rows.map(r => ({key:r.key, value:r.value, share:r.share,
      label: r.key ? gameLabel(r.key) : c.complete ? '其他游戏（' + r.n + ' 款）' : '其他游戏（明细不完整）'}));
    const top = c.complete ? c.rows.find(r => r.key && r.share != null) : null;
    const sub = text + '，分母为同一次 Admin 读取的全站销售额 ' + fmt(c.total,'$') +
      (top && c.total > 0 ? '；' + gameLabel(top.key) + ' 销售额最高，占全站 ' + fmt(top.share,'','%',1) + '。点任意游戏看详情。' : '。');
    const status = c.note === 'incomplete'
      ? '分游戏明细不完整：明细合计 ' + fmt(c.covered,'$') + '，占全站 ' + fmt(c.coverage,'','%',1) + '；明细里没有的游戏和「其他游戏」留空。'
      : c.note;
    paintContribution(rows, sub, status);
  }
  // Month ranking before G0-2: management month sales of the published projects (协调方 12/10).
  // The denominator is what it really is: the known project sales, not the all-site total.
  function paintManagementRanking(b, p) {
    const facts = b?.facts;
    if (facts?.targetPeriod !== p.month || !Array.isArray(facts.projects)) return;
    const r = homeProjectRanking(facts, hotOrder);
    const rows = r.rows.map(x => ({key:x.key, value:x.value, share:x.share,
      label: x.key ? gameLabel(x.key) : '其他立项游戏（' + x.known + '/' + x.n + ' 款有值）'}));
    // Subtitle and footnote use the facts' own period, not the selection's.
    const span = facts.period.start.slice(5) + ' 至 ' + facts.period.end.slice(5);
    paintContribution(rows,
      span + '，占比 = 项目销售额 ÷ 已知项目销售小计 ' + fmt(r.denominator,'$') + '（经营管理台 ' + r.known + '/' + r.total + ' 个立项游戏有值），不是全站销售额。',
      '暂按经营管理台立项游戏计，截至 ' + facts.period.end.slice(5) + '；没有本月销售额的项目留空。');
    $('[data-rank-explain]').textContent = '本月先用经营管理台各立项游戏的本月已付款销售额（截至 ' + facts.period.end.slice(5) + '）排，占比 = 项目销售额 ÷ 已知项目销售小计；不在立项清单里的游戏不计入，所以不是全站销售额占比。G0-2 接上全站分游戏快照后改为同一次 Admin 全站销售额。';
  }
  function paintSites(supplement, t, text, values) {
    if (!t.accept(view.game) || view.game === HOME_ALL) return;
    const channels = supplement?.dimensions?.channels, state = homeReady(view.game, view.range, 'sites');
    if (state !== 'ready') {paintSplitWaiting(state === 'preparing' ? HOME_PREPARING : WAITING, text); return;}
    if (!values.closed) {paintSplitWaiting('快照的来源截止不是收口时刻，站点销售额不显示。', text); return;}
    if (!values.usd) {paintSplitWaiting('快照金额不是美元，站点销售额不显示。', text); return;}
    if (!Array.isArray(channels)) {paintSplitWaiting('站点拆分暂缺', text); return;}
    const N = v => typeof v === 'number' && Number.isFinite(v);
    const rows = channels.map(s => ({label:s.name || s.code, value:N(s.revenueUsd) ? s.revenueUsd : null}))
      .sort((a,b) => (b.value ?? -Infinity) - (a.value ?? -Infinity));
    const known = rows.filter(r => r.value !== null);
    const covered = known.reduce((a, r) => a + Math.round(r.value * 100), 0) / 100;
    // Shares are of this game's sales from the same reply (the card's sales), never of the
    // known-site subtotal.
    const game = values.sales;
    $('[data-rank-rows]').replaceChildren(bars(rows.map(r => ({...r, value:r.value ?? 0, text:fmt(r.value,'$')}))));
    $('[data-rank-sub]').textContent = known.length && game > 0
      ? text + '，' + known[0].label + ' 占该游戏销售额 ' + fmt(known[0].value / game * 100,'','%',1) + '（分母 ' + fmt(game,'$') + '）' : text;
    const missing = rows.length - known.length;
    $('[data-rank-status]').textContent = !rows.length ? '本区间暂无已付款订单。'
      : missing || Math.round(covered * 100) !== Math.round((game ?? 0) * 100)
        ? '站点明细合计 ' + fmt(covered,'$') + (game > 0 ? '，占该游戏销售额 ' + fmt(covered / game * 100,'','%',1) : '') + (missing ? '；' + missing + ' 个站点金额暂缺，留空' : '') + '。'
        : '';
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
    $('[data-goal-sub]').textContent = s.source === 'management' ? '管理台口径，截至 ' + (s.values?.end?.slice(5) || '昨天')
      : s.values?.stale && s.values.cutoff ? '全部网站口径，收口至 ' + closedDay(s.values.cutoff) + '，北京时间' : '全部网站口径，截至昨天，北京时间';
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
      $('[data-goal-target]').textContent = s.denied ? s.error : s.versionMismatch
        ? '目标与实绩的配置版本不一致，等待同版数据，暂不计算进度' : '经营管理台还没有设置本月目标';
      $('[data-goal-pace]').textContent = '本月销售额 ' + fmt(sales,'$') + '，参考毛利率 ' + fmt(s.values?.rate,'','%') + '。';
      $('[data-goal-status]').textContent = status();
      $('[data-goal-link]').hidden = !!s.denied || !!s.versionMismatch;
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
    const g = homeGame(game), spec = homeSnapshotSpec(game, 'month', 'cards'), state = homeReady(game, 'month', 'goal');
    if (state === 'preparing') {
      job.pending = false; goalState = null;
      return clearGoal(g.name + ' 本月预计毛利（美元）', '全部网站口径，截至昨天，北京时间', HOME_PREPARING);
    }
    const source = state === 'ready' && spec ? 'snapshot' : 'management';
    goalState = {game, month:month.month, values:null, target:null, salesTarget:null, source};
    clearGoal(g.name + ' 本月预计毛利（美元）', '全部网站口径，截至昨天，北京时间', '正在读取本月目标与累计进度…');
    const config = managementView(month.month, refresh).then(b => {
      if (!current()) return;
      // Progress needs the target from the config version the facts were built with.
      goalState.versionMismatch = !b.versionMatches;
      goalState.target = b.versionMatches ? homeTarget(b.config, game, month.month) : null;
      goalState.salesTarget = b.versionMatches && goalState.target == null ? homeTarget(b.config, game, month.month, 'rev') : null;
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
    // The month document may be shared with the cards' request; a range switch aborts that one.
    // The ring outlives it, so it reads again under its own signal once (Codex #1553).
    const monthDoc = () => snapshot(spec, p.day, s).catch(e => {
      if (e.name !== 'AbortError' || s.aborted) throw e;
      return snapshot(spec, p.day, s);
    });
    const estimate = source === 'snapshot' ? monthDoc().then(published => {
      if (!current()) return;
      const v = homeSummaryValues(published.data, g.profile, publishedPeriod(published, month).dates, mainSite);
      goalState.values = {...v, stale:v.stale || !!published.stale};
      renderGoal();
    }).catch(e => {
      if (!current()) return;
      if (e.dateChanged) {dateChanged(p.day); return;}
      if (e.homeSourceDenied || e.status === 403) {withdraw(e.message, e.homeSourceDenied); return;}
      // On the month tab the cards apply the retention rule to this same shared response.
      if (e.preparing) goalState.error = e.message;
      else if (!(view.range === 'month' && e.notReady)) goalState.error = goalState.error || '累计预计毛利暂时没读到：' + e.message;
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
    const ringState = homeReady(HOME_ALL, 'month', 'goal'), boardState = homeReady(HOME_ALL, 'month', 'board');
    // The management view is still read for the hot order and the menu; a module that is not
    // ready keeps its 准备中／接入中 text instead of figures.
    const off = state => state === 'preparing' ? HOME_PREPARING : WAITING;
    clearGoal('全站本月预计毛利（美元）', '管理台口径：各游戏预计毛利合计', ringState === 'ready' ? '正在读取本月目标与累计进度…' : off(ringState));
    $('[data-board-rows]').replaceChildren();
    $('[data-board-status]').textContent = boardState === 'ready' ? '正在读取各游戏本月进度…' : off(boardState);
    managementView(p.month, refresh).then(b => {
      if (!current()) return;
      job.pending = false;
      adoptConfig(b);
      const o = homeOverview(b, p.month, p.day);
      if (!o) throw Error('经营管理台本月数据尚未就绪');
      const cutoff = policy.shift(o.end, 1) + ' 00:00';
      const missing = o.total - o.count;
      const status = '实绩覆盖 ' + o.count + '/' + o.total + ' 款 · 数据截至 ' + o.end.slice(5) + (missing > 0 ? '。还有 ' + missing + ' 款本月暂无实绩，未计入' : '') + '。与右侧四卡口径不同，见「这块怎么读」。';
      if (ringState === 'ready') {
        const pace = paintRing({month:p.month, actual:o.profit, target:o.target, cutoff, targetLabel:'本月目标 ' + fmt(o.target,'$'), status,
          explain:'这里和经营管理台首页总览卡是同一组数：每个游戏用自己的全部网站销售额乘以自己的 Order 参考利润率，再把各游戏加起来，算到昨天为止。右侧四卡的预估毛利是全站销售额整体乘以全站整体参考利润率，并按所选区间计算，所以两边数字不同。'});
        copyGoal = {key:HOME_ALL + '|' + p.month, text:p.month + ' 全站预计毛利（管理台口径）' + fmt(o.profit,'$') + '，本月目标 ' + fmt(o.target,'$') + '，' + pace};
      }
      if (boardState === 'ready') paintBoard(o);
      const notes = hotOrder.flatMap(k => homeCuratedNotes(k, {start:p.month + '-01', end:o.end}).map(n => ({...n, key:k})));
      if (notes.length) hint('rate', notes[0].main, notes.map(n => gameLabel(n.key) + ' ' + n.date.slice(5) + '：' + n.detail).join('；'));
      else hint('rate');
    }).catch(e => {
      if (!current()) return;
      job.pending = false;
      const text = e.status === 403 ? '当前账号暂无经营管理台查看权限，全站目标暂不显示。' : '全站目标暂时没读到：' + e.message;
      if (ringState === 'ready') $('[data-goal-status]').textContent = text;
      if (boardState === 'ready') $('[data-board-status]').textContent = text;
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
    goalState = null;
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
    if (d.retained) main = '暂时没读到最新发货快照，先显示同区间收口至 ' + (closedDay(d.source_period?.end) || '上次') + ' 的上一版（已过期）。';
    else if (d.stale) main = '发货毛利还在后台更新，当前显示收口至 ' + (closedDay(d.source_period?.end) || '上次') + ' 的数据。';
    else if (missing.length) main = '有 ' + missing.length + ' 天（' + missing.map(x => x.slice(5)).join('、') + '）暂缺发货毛利，曲线已在缺口处断开。';
    else if (coverage.reconciliation_status === 'mismatch') main = '发货毛利与总单数略有出入，仅供参考，详细核对请进数据看板。';
    else if (n !== points.length && points.length) main = '有 ' + (points.length - n) + ' 个时点暂缺发货毛利，曲线已在缺口处断开。';
    // Every range is closed, so nothing here is marked 盘中.
    $('[data-chart-status]').textContent = d.stale ? '已过期，收口至 ' + (closedDay(d.source_period?.end) || '上次') : '';
    hint('chart', main, [details, typeof d.retained === 'string' ? '本次读取：' + d.retained : ''].filter(Boolean).join('，'));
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
      const waiting = spec?.state === 'preparing' ? HOME_PREPARING : WAITING;
      $('[data-chart-status]').textContent = p.empty ? '本月刚开始，昨天属于上月。' : waiting;
      $('[data-platform-status]').textContent = p.empty ? '' : waiting;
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
      if (error.dateChanged) {
        // Release this job: the bounded wait and a manual refresh must be able to start again.
        job.controller.abort(); job.pending = false; job.beginPlatformReview = null;
        $('[data-chart-status]').textContent = '北京日期刚变化，等待按新日期重读发货走势。';
        $('[data-platform-status]').textContent = '';
        dateChanged(p.day);
        return;
      }
      if (error.homeSourceDenied || error.status === 403) fcKept.clear();
      job.controller.abort();
      job.pending = false; job.beginPlatformReview = null;
      chart([]); platforms.clear();
      $('[data-chart-period]').textContent = p.period;
      $('[data-platform-period]').textContent = p.period;
      $('[data-chart-status]').textContent = error.message;
      $('[data-platform-status]').textContent = error.preparing ? error.message : '平台明细未取得：' + error.message;
      // 准备中 is already said by the cards' hint and the card itself; nothing to retry.
      if (error.preparing) hint('chart');
      else hint('chart', error.homeSourceDenied ? error.message : '暂时没拉到 FC27 发货毛利，可点卡片里的「重试发货数据」。', '发货走势：' + error.message);
      hint('platform');
      retryFc.hidden = error.status === 403 || !!error.preparing;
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
      // The previous range's or game's amounts never stay under the new selection.
      clearCards(gameChanged ? '正在读取…' : '正在切换至' + (q.period || '本月'));
      $('[data-rank-rows]').replaceChildren(); $('[data-rank-sub]').textContent = ''; $('[data-rank-status]').textContent = '';
      if (gameChanged) {hints.clear(); hint('');}
      setCapsule('正在读取…', '正在读取所选范围的收口数据。', 'busy');
    }
    if (dateWait.day && dateWait.day !== q.day) {clearTimeout(dateWait.timer); dateWait = {day:null, tries:0, timer:null}; hint('date');}
    painted = view.game;
    const layout = layoutFor(view.game), g = homeGame(view.game);
    root.querySelector('.overview-grid').dataset.layout = layout;
    $('[data-dashboard]').href = q.empty ? homePreviousMonthHref(view.game, q.previous) : homeDashboardHref(view.game, view.range, q.dates);
    $('.metrics').setAttribute('aria-label', scopeName() + ' 全部网站经营指标');
    $('[data-metrics-explain]').textContent = '四个数都是' + scopeName() + '全部网站的口径，全部截至昨天、已收口：销售额和订单数取 Admin 已付款订单，参考毛利率取 Order 同期参考利润率，预估毛利 = 销售额 × 参考毛利率，四舍五入到美分，不是实结利润。随上方时间切换。';
    if (layout === 'all') {
      $('[data-rank-title]').textContent = '热门游戏贡献排行（销售额）';
      $('[data-rank-explain]').textContent = ADMIN_RANK_EXPLAIN;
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
    if (view.game === HOME_ALL && view.range === 'month' && !q.empty && !homeReady(HOME_ALL, 'month', 'ranking')) {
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
    clearTimeout(dateWait.timer); dateWait = {day:null, tries:0, timer:null}; hint('date');
    if (legacy && !legacy.disabled) legacy.click(); else load(true);
  }, {signal});

  buildGameSeg();
  remember();
  signal.addEventListener('abort', () => {
    requests.stop(); goalTicket?.controller.abort(); fcJob?.controller.abort(); gameSegController?.abort();
    copyEpoch++; clearTimeout(copyTimer); clearTimeout(midnightTimer); clearTimeout(dateWait.timer); ring.stop();
    root.hidden = true; root.innerHTML = template;
  }, {once:true});
  // Like P1, the shell's first summary check performs the first load.
  return () => load(true);
}
