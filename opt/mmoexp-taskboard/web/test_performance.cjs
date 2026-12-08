'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const elements = new Map();
const document = {
  hidden: false,
  getElementById(id) {
    if (!elements.has(id)) elements.set(id, {});
    return elements.get(id);
  },
  addEventListener() {}
};
const requests = [];
let poll;
let now = '2026-01-01T15:59:00Z';
class TestDate extends Date {
  constructor(...args) { super(...(args.length ? args : [now])); }
}
const payload = {
  viewer: {user: 'qa', role: 'admin'}, serverTime: '2026-01-01T00:00:00Z',
  structure: {groups: [], depts: []}, members: [],
  tasks: [{id: 1, title: 'fixture', status: 'doing', due: '2026-01-01',
    horizon: 'short', assignee: 'qa', ack: true, progress: 50}]
};
const context = vm.createContext({
  document, window: {addEventListener() {}}, AbortSignal, Date: TestDate,
  setInterval(fn) { poll = fn; }, clearInterval() {},
  async fetch(url, options) {
    requests.push({url, options});
    return options.headers['If-None-Match'] === 'W/"first"'
      ? new Response(null, {status: 304})
      : new Response(JSON.stringify(payload), {headers: {ETag: 'W/"first"'}});
  }
});
const source = fs.readFileSync(path.join(__dirname, 'app.js'), 'utf8');
const run = code => vm.runInContext(code, context);
run(source.replace(/\bboot\(\);\s*$/, ''));

(async () => {
  assert.equal(await run('loadBoard()'), true);
  run(`
    renderAll();
    const originalRender = renderAll;
    let redraws = 0;
    renderAll = () => { redraws++; originalRender(); };
    initFilters = refreshMemberDatalist = () => { throw Error("unexpected filter reload"); };
    startPolling();
  `);
  poll();
  await new Promise(setImmediate);
  assert.equal(requests.length, 2);
  assert.equal(requests[1].options.headers['If-None-Match'], 'W/"first"');
  assert.ok(requests[1].options.signal instanceof AbortSignal);
  assert.equal(elements.get('sync-state').className, 'pill live');
  assert.equal(run('redraws'), 0);
  assert.match(elements.get('kpis').innerHTML, /暂无逾期/);

  now = '2026-01-01T16:01:00Z';
  poll();
  await new Promise(setImmediate);
  assert.equal(requests[2].options.headers['If-None-Match'], 'W/"first"');
  assert.equal(run('redraws'), 1);
  assert.match(elements.get('kpis').innerHTML, /1 条已逾期/);
  await run('refreshBoard()');
  assert.equal(run('redraws'), 1);

  const fieldReads = run(`
    let reads = 0;
    GROUPS = [{name:'fixtures', projects:Array.from({length:20},(_,i)=>'P'+i)}];
    PROJECTS = GROUPS[0].projects;
    DEPTS = Array.from({length:10},(_,i)=>'D'+i);
    TASKS = Array.from({length:1000},(_,i)=>({
      get project(){ reads++; return 'P'+i%20; },
      get dept(){ reads++; return 'D'+i%10; },
      assignee:i%2?'alex':'sam', ack:true, title:'task'+i,
      status:i%2?'done':'doing', horizon:i%2?'long':'short', progress:50
    }));
    renderOverview();
    reads;
  `);
  assert.ok(fieldReads <= 5000, 'project and department work grows linearly with task count');
  assert.match(elements.get('project-groups').innerHTML, /P0.*50%/s);
  assert.match(elements.get('people-rows').innerHTML, /sam.*500.*alex/s);
})().catch(error => { console.error(error); process.exitCode = 1; });
