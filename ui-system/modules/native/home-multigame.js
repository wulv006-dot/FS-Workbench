function mountMotionHome({signal, policy, halt}) {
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

  const template = root.innerHTML;
  root.hidden = false;
  const query = new URLSearchParams(location.search);
  let saved = {};
  try { saved = JSON.parse(sessionStorage.getItem('fs-home-view')) || {}; } catch {}
  const selected = query.has('game') || query.has('range') ? Object.fromEntries(query) : saved;
  let view = {game: String(selected.game || HOME_ALL).toUpperCase(), range: HOME_RANGES.some(([key]) => key === selected.range) ? selected.range : 'yesterday'};
  let facts, projects = [], hotOrder = HOME_HOT, extraGame, pending, state = '正在读取…';
  const copy = $('.copy');
  let copyText = '';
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
  const capsule = $('[data-capsule]'), capsuleDetail = $('#home-capsule-detail');
  capsule.addEventListener('click', () => toggle(capsule, capsuleDetail, capsule.getAttribute('aria-expanded') !== 'true'), {signal});
  const metricSpecs = [['销售额','sales'],['订单数','orders'],['预估毛利','profit'],['参考毛利率','rate']];
  const cards = metricSpecs.map(([label,key]) => {
    const box = dom('article',null,'metric'), val = dom('strong'), note = dom('small');
    const heading = dom('h3',label);
    heading.id = 'home-metric-'+key;
    box.setAttribute('aria-labelledby', heading.id);
    box.append(heading,val,note); $('.metrics').append(box);
    return {key, box, value:FSMotion.Odo(val), note};
  });
  /* ---------- game and range switches ---------- */
  const gameSegBox = $('[data-game-seg]');
  let gameSegController = null;
  function gameLabel(key) { return key === HOME_ALL ? '全站' : projects.find(p => p.profile === key)?.name || key; }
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
  function buildMenu() {
    const groups = new Map();
    for (const project of projects.filter(p => !HOME_HOT.includes(p.profile))) {
      const label = project.group || '其他游戏';
      if (!groups.has(label)) groups.set(label, []);
      groups.get(label).push(project);
    }
    menu.replaceChildren(...Array.from(groups, ([label, group]) => [dom('h3', label), ...group.map(p => {
      const b = dom('button', p.name); b.type = 'button'; b.dataset.game = p.profile;
      return b;
    })]).flat());
  }
  buildMenu();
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
    pressGame(b.dataset.game);
  }, {signal});
  document.addEventListener('click', e => { if (!menu.hidden && !e.target.closest('.more')) closeMenu(false); }, {signal});

  /* ---------- quick entries and workspaces live outside the overview ---------- */
  const tools = document.getElementById('tools');
  function arrangeTools() {
    if (!tools) return;
    const group = projects.find(p => p.profile === view.game)?.group;
    const lead = view.game === 'FC27' ? HOME_TOOLS.sports : group === HOME_TEAMS.rpg ? HOME_TOOLS.rpg : [];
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

  const chart = homeMotionChart(root, signal, 'USD', '每日预估毛利（美元，按付款日）');
  const goalNumber = FSMotion.Odo($('[data-goal-percent]'));
  const actualNumber = FSMotion.Odo($('[data-goal-actual]'));
  const ring = new FSMotion.Sp(0, v => $('.arc').style.strokeDashoffset = 100 - Math.max(0, Math.min(100, v)), {k:100,c:19});
  const text = (selector, value) => { $(selector).textContent = value; };
  const WAIT = '数据准备中';
  const MONTH_START = '本月刚开始，昨天属于上月';

  function remember() {
    try { sessionStorage.setItem('fs-home-view', JSON.stringify(view)); } catch {}
    const url = new URL(location.href);
    url.searchParams.set('game', view.game); url.searchParams.set('range', view.range);
    if (url.href !== location.href) history.replaceState(history.state, '', url);
  }
  function select(change) {
    view = {...view, ...change};
    remember();
    paint();
  }
  function paintBoard(period, hasMonth) {
    const elapsed = hasMonth ? period.observed / period.month_days * 100 : null;
    text('[data-board-sub]', hasMonth ? '时间已过 ' + fmt(elapsed,'','%',1) + '，点一行查看该游戏。' : '');
    text('[data-board-status]', hasMonth ? '' : state || (period?.observed === 0 ? MONTH_START : WAIT));
    $('[data-board-rows]').replaceChildren(...(hasMonth ? hotOrder : []).map(key => {
      const p = projects.find(project => project.profile === key);
      const li = dom('li'), button = dom('button'), track = dom('span', null, 'track'), ink = dom('i'), tick = dom('b');
      const percent = p?.completion?.prof, gap = p?.gapPoints?.prof;
      button.type = 'button'; button.addEventListener('click', () => pressGame(key), {signal});
      track.setAttribute('aria-hidden', 'true');
      ink.dataset.slow = String(gap < 0); ink.style.width = Math.max(0, Math.min(100, percent || 0)) + '%';
      tick.style.left = elapsed + '%'; track.append(ink,tick);
      const note = Number.isFinite(gap) ? (gap < 0 ? '落后 ' : '跑赢 ') + fmt(Math.abs(gap),'','',1) + ' 个百分点' : WAIT;
      button.append(dom('span', gameLabel(key), 'name'), track, dom('span', fmt(percent,'','%',1), 'value'), dom('small', note));
      li.append(button); return li;
    }));
  }
  function paint() {
    const all = view.game === HOME_ALL, scopeName = gameLabel(view.game);
    const project = projects.find(p => p.profile === view.game);
    const scope = all ? facts?.platform : project;
    const window = HOME_WINDOWS[view.range], period = facts?.period;
    const end = period?.end, start = !end ? null : view.range === 'week' ? policy.shift(end,-6) : view.range === 'month' ? period.start : end;
    const hasMonth = period?.observed > 0, emptyMonth = period?.observed === 0 && view.range === 'month';
    const message = state || (emptyMonth ? MONTH_START : WAIT);
    const label = emptyMonth ? MONTH_START : end ? (start === end ? end : start + ' 至 ' + end) : '';
    const values = emptyMonth ? null : scope?.[window]?.values;
    const names = ['全部网站已付款','全部网站已付款','美元，按付款日','Order 参考利润率'];
    const metrics = [fmt(values?.rev,'$'),fmt(values?.ord,'','',0),fmt(values?.prof,'$'),fmt(values?.mar,'','%')];
    cards.forEach((c,i) => {
      const missing = metrics[i] === '—';
      c.value.set(metrics[i], missing); c.box.dataset.empty = String(missing);
      c.note.textContent = missing ? message : names[i] + '，' + label;
    });
    $('.overview-grid').dataset.layout = all ? 'management-all' : 'management-game';
    copyText = metrics.some(v => v !== '—') ? scopeName + ' ' + label + '，' + cards.map((c,i) => metricSpecs[i][0] + ' ' + metrics[i]).join('，') : '';
    copy.disabled = !copyText; copy.textContent = '复制摘要';
    text('[data-metrics-explain]', '全部网站已付款销售额和订单。预估毛利与参考利润率取经营管理台同区间，销售额保留付款后退款记录。');
    $('[data-refund]').hidden = !all;
    text('[data-refund]', all ? '全站退款 ' + (Number.isFinite(values?.refund) ? fmt(values.refund,'$') : '—（' + message + '）') : '');
    text('[data-capsule-text]', state || (facts.businessDate !== policy.day() ? '数据截至 ' + end.slice(5) : '已更新至 ' + end.slice(5)));
    capsule.dataset.state = state ? (facts ? 'warn' : state === '正在读取…' ? 'busy' : 'error') :
      facts.businessDate !== policy.day() ? 'warn' : 'ok';
    text('[data-capsule-detail]', state || '北京付款日，经营管理台每日事实，数据截至 ' + end);
    const profile = all ? 'MMOEXP' : view.game;
    $('[data-dashboard]').href = homeAnalyticsLink(profile, start, end);
    const previous = $('[data-goal-prev]');
    previous.hidden = period?.observed !== 0;
    if (!previous.hidden) previous.href = homeAnalyticsLink(profile,end.slice(0,7)+'-01',end);
    const goal = homeMonthGoal(projects, project, all, period);
    if (copyText && hasMonth && Number.isFinite(goal.actual)) copyText += '，本月累计预估毛利 ' + fmt(goal.actual,'$');
    const monthName = facts && facts.targetPeriod !== policy.day().slice(0,7) ? facts.targetPeriod : '本月';
    text('#home-goal-title', scopeName + monthName + '预估毛利（美元）');
    text('#home-board-title', '热门游戏' + monthName + '目标进度');
    text('[data-goal-sub]', all ? '管理台总览，各游戏本月预估毛利合计' : '经营管理台，全部网站');
    actualNumber.set(fmt(hasMonth ? goal.actual : null,'$'), true);
    goalNumber.set(fmt(hasMonth ? goal.percent : null,'','%',1), true);
    ring.jump(hasMonth && Number.isFinite(goal.percent) ? goal.percent : 0);
    const tick = $('.tick');
    tick.toggleAttribute('hidden', !hasMonth);
    if (hasMonth) tick.style.transform = 'rotate(' + (360 * period.observed / period.month_days) + 'deg)';
    text('[data-goal-target]', '本月目标 ' + fmt(goal.target,'$'));
    $('[data-goal-link]').hidden = !facts || Number.isFinite(goal.target);
    text('[data-goal-time]', hasMonth ? '时间已过 ' + fmt(period.observed / period.month_days * 100,'','%',1) : '');
    text('[data-goal-status]', !hasMonth ? (state || (period?.observed === 0 ? MONTH_START : WAIT)) :
      all ? '实绩覆盖 ' + goal.coverage + '，数据截至 ' + end : Number.isFinite(goal.actual) ? '数据截至 ' + end : WAIT);
    text('[data-goal-pace]', Number.isFinite(goal.gap) ? (goal.gap < 0 ? '落后 ' : '跑赢 ') + fmt(Math.abs(goal.gap),'','',1) + ' 个百分点' : '');
    text('[data-goal-explain]', all ? '累计值为管理台各游戏已知本月预估毛利合计。全站经营四卡读取全站原生区间。' : '累计值与本游戏本月预估毛利卡取同一字段。');
    paintBoard(period, hasMonth);
    $('.rank').hidden = !all;
    const ranking = all && facts && !emptyMonth ? homeSalesRanking(projects, facts.platform, window) : [];
    $('[data-rank-rows]').replaceChildren(...(ranking.length ? [bars(ranking.map(r => ({...r,text:fmt(r.value,'$') + ' / ' + fmt(r.share,'','%',1)})),pressGame)] : []));
    text('[data-rank-sub]', label);
    text('[data-rank-status]', ranking.length ? '' : message);
    text('[data-rank-explain]', '占比为该游戏销售额除以同档全站销售额。其他游戏取全站与立项游戏合计的差额，缺数或差额为负时留空。');
    const points = end && !emptyMonth ? homeDailyPoints(scope,view.range,end,start) : [];
    chart(points);
    text('[data-trend-title]', scopeName + '每日预估毛利（美元）');
    text('[data-chart-period]', label ? label + '，按付款日' : '');
    const partialWeek = view.range === 'week' && start < period?.start;
    text('[data-chart-status]', points.some(p => Number.isFinite(p.value))
      ? (partialWeek ? '逐日走势从当月 1 日起，近七日四卡按完整区间读取。' : '') : message);
    const detail = $('[data-fc-detail]'); detail.hidden = view.game !== 'FC27';
    if (!detail.hidden) detail.href = homeAnalyticsLink('FC27',start,end) + '&fc_tab=overview#fc-detail';
    arrangeTools();
  }

  async function load() {
    const month = policy.day().slice(0,7);
    try {
      const response = await fetch('/dashboard/management/config/api/view?period=' + month,
        {credentials:'same-origin',cache:'no-store',redirect:'error',signal});
      if (response.status === 401) { halt(401); return; }
      if (response.status === 403) throw Error('需要经营管理台查看权限');
      if (!response.ok) throw Error('读取失败（HTTP ' + response.status + '）');
      const bundle = await response.json(), next = bundle.facts;
      if (next?.contract !== 'fs-management-daily-v2' || next.dataScope !== 'all-websites-v1' ||
          typeof next.period?.end !== 'string' || typeof next.businessDate !== 'string' || !Array.isArray(next.projects) ||
          bundle.config?.period !== next.targetPeriod || !(await homeTargetVersionMatches(bundle))) throw Error('读取失败（每日事实与目标版本不匹配）');
      if (signal.aborted) return;
      facts = next; projects = next.projects; state = '';
      hotOrder = [...HOME_HOT].sort((a,b) => (projects.find(p => p.profile === b)?.targets?.prof ?? -Infinity) -
        (projects.find(p => p.profile === a)?.targets?.prof ?? -Infinity));
      if (view.game !== HOME_ALL && !projects.some(p => p.profile === view.game)) { view.game = HOME_ALL; extraGame = null; }
      buildGameSeg(); buildMenu(); remember();
    } catch (error) {
      if (signal.aborted) return;
      facts = null; projects = []; state = /^(需要经营管理台查看权限|读取失败)/.test(error.message) ? error.message : '经营数据读取失败';
      buildMenu();
    }
    paint();
  }
  copy.addEventListener('click', async () => {
    const summary = copyText;
    try {await navigator.clipboard.writeText(summary); if (copyText === summary) copy.textContent = '已复制摘要';}
    catch {if (copyText === summary) copy.textContent = '复制失败';}
  }, {signal});
  $('[data-refresh]').addEventListener('click', () => document.getElementById('refresh')?.click(), {signal});
  buildGameSeg(); paint();
  signal.addEventListener('abort', () => {gameSegController?.abort(); ring.stop(); root.hidden = true; root.innerHTML = template;}, {once:true});
  return () => pending ||= load().finally(() => {pending = null;});
}
