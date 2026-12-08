const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('node:assert/strict');
const root = __dirname;
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const js = fs.readFileSync(path.join(root, 'monitor.js'), 'utf8');
const monitor = new vm.Script(js);
const guide = JSON.parse(fs.readFileSync(path.join(root, 'game-guide.json'), 'utf8'));
assert.deepEqual([...html.matchAll(/<script defer src="([^"]+)"><\/script>/g)].map(x => x[1]),
  ['monitor.js', 'fs-integration.js', 'daily.js']);
assert.equal([...html.matchAll(/<script\b/g)].length, 3);
assert.ok(Buffer.byteLength(html) < 350000);
const canonicalShim=path.join(root, '../game-monitor-autopublish-20261022/tests/shim.json');
const shim=fs.existsSync(canonicalShim)?canonicalShim:path.join(root, '../game_monitor_static_fill_20261022/compat/tests/shim.json');
const rows = JSON.parse(fs.readFileSync(path.join(root, 'calendar.json'), 'utf8')).events;
const sourceURL = 'http://local/dashboard/workspace-assets/release-test/game-monitor/monitor.js';

function start(hidden) {
  const context = vm.createContext({console});
  vm.runInContext(JSON.parse(fs.readFileSync(shim, 'utf8')), context);
  context.URL = URL;
  context.addEventListener = () => {};
  context.document.currentScript = {src: sourceURL};
  context.document.hidden = hidden;
  const callbacks = new Map();
  let nextTimer = 0, visibility, finish, requests = 0;
  context.document.addEventListener = (event, callback) => {
    if (event === 'visibilitychange') visibility = callback;
  };
  context.setInterval = (run, delay) => { callbacks.set(++nextTimer, {run, delay}); return nextTimer; };
  context.clearInterval = id => { callbacks.delete(id); };
  context.fetch = url => {
    assert.equal(url.href, new URL('game-guide.json', sourceURL).href);
    requests++;
    return new Promise(resolve => { finish = resolve; });
  };
  monitor.runInContext(context, {timeout: 10000});
  return {context, callbacks, setHidden(value) { context.document.hidden = value; visibility(); },
    count: () => requests, resolve: response => finish(response)};
}

async function checkDrawer() {
  const page = start(true);
  const {context, callbacks} = page;
  const run = code => vm.runInContext(code, context);
  assert.equal(page.count(), 0);
  assert.equal(callbacks.size, 0);
  const refreshed = [];
  context.recordRefresh = name => refreshed.push(name);
  run('gameTimerTasks.forEach(task=>{const original=task.run;task.run=()=>{recordRefresh(original.name);original();};})');
  page.setHidden(false);
  assert.deepEqual(refreshed, ['tickNav', 'tickClock', 'tickCd', 'render']);
  assert.deepEqual([...callbacks.values()].map(item => item.delay), [3000, 1000, 30000, 60000]);
  page.setHidden(true);
  assert.equal(callbacks.size, 0);
  page.setHidden(false);
  assert.equal(callbacks.size, 4);
  assert.equal(refreshed.length, 8);

  const close = {}, drawer = {innerHTML: '', querySelector: () => drawer,
    insertAdjacentHTML(position, html) { this.innerHTML += html; }};
  const bg = {classList: new Set(), querySelector: selector => selector === '.gv-close' ? close : bg,
    addEventListener() {}};
  bg.classList.contains = value => bg.classList.has(value);
  bg.classList.remove = value => bg.classList.delete(value);
  const find = context.document.getElementById;
  context.document.getElementById = id => id === 'gv' ? drawer : id === 'gvBg' ? bg : find(id);
  const open = key => run(`openGameDetail(DATA.find(g=>g.key==="${key}")._id)`);
  const first = open('ea-sports-fc');
  const latest = open('diablo4');
  assert.equal(page.count(), 1);
  assert.match(drawer.innerHTML, /攻略加载中/);
  page.resolve({ok: false, status: 404});
  await Promise.all([first, latest]);
  assert.match(drawer.innerHTML, /暗黑破坏神4|Diablo IV/);
  assert.match(drawer.innerHTML, /攻略资料暂不可用/);
  const closing = open('ea-sports-fc');
  close.onclick();
  page.resolve({ok: true, json: () => guide});
  await closing;
  assert.equal(bg.classList.has('open'), false);
  await open('ea-sports-fc');
  assert.equal(page.count(), 2);
  assert.match(drawer.innerHTML, /FC27 活动日历/);
  assert.match(drawer.innerHTML, /职业介绍/);

  for (const mode of ['current', 'history']) {
    context.calendarMode = mode;
    const rendered = run('window.FS_GAME_DAILY_MODE=calendarMode; gvRender(window.GAME_TIMELINE_DATA.games.find(g=>g.key==="ea-sports-fc"))');
    for (const row of rows) assert.ok(rendered.includes(row[1]), mode + ': missing ' + row[1]);
    assert.ok(rendered.includes('社区追踪') && rendered.includes('原表标注'));
    assert.ok(!/\[object Object\]|undefined/.test(rendered));
    for (const pane of ['ov','biz','intel','tool','cls','play','terms','eco','ops','dept']) assert.ok(rendered.includes('data-pane="'+pane+'"'));
  }
  run('window.dispatchEvent=function(){};window.fsApplyGameDaily({status:"succeeded",events:[],coverage:{covered_games:["ea-sports-fc"]}},null)');
  const daily = run('gvRender(DATA.find(g=>g.key==="ea-sports-fc"))');
  for (const row of rows) assert.ok(daily.includes(row[1]), 'daily refresh hides ' + row[1]);
}
checkDrawer().then(() => {
  console.log('PASS: deferred script compiles; guide loads on drawer open; drawer races, fallbacks, 4 visible timers, 18 FC events and 10 panes verified.');
}).catch(error => { console.error(error); process.exitCode = 1; });
