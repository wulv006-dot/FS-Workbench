const assert = require('node:assert/strict');
const { test } = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
global.window = global;
global.document = { documentElement: { dataset: {} } };
const queue = new Map();
let frame = 0, clock = 0;
global.requestAnimationFrame = callback => { queue.set(++frame, callback); return frame; };
global.cancelAnimationFrame = id => queue.delete(id);
require('../components/fs-motion.js');
function step() {
  const batch = Array.from(queue.values());
  queue.clear();
  clock += 1000 / 60;
  batch.forEach(callback => callback(clock));
}
test('a moving spring retargets in place, lands exactly and releases the shared frame', () => {
  const values = [];
  const spring = new FSMotion.Sp(0, x => values.push(x));
  spring.to(100);
  for (let i = 0; i < 5; i++) step();
  const before = spring.x, velocity = spring.v;
  assert.ok(before > 0 && before < 100 && velocity > 0);
  spring.to(-10);
  assert.equal(spring.x, before);
  assert.equal(spring.v, velocity);
  for (let i = 0; i < 180 && queue.size; i++) step();
  assert.equal(values.at(-1), -10);
  assert.equal(queue.size, 0);
  document.documentElement.dataset.fsMotion = 'off';
  spring.to(37);
  assert.equal(values.at(-1), 37);
  assert.equal(queue.size, 0);
  delete document.documentElement.dataset.fsMotion;
});

test('a reversal before the first frame cancels the obsolete destination', () => {
  const spring = new FSMotion.Sp(7, () => {});
  spring.to(42).to(7);
  for (let i=0;i<180 && queue.size;i++) step();
  assert.equal(spring.x,7);
  assert.equal(queue.size,0);
});

// A small DOM seam for measuring the text exposed to assistive technology.
class Span {
  constructor() { this.children = []; this.style = {}; this.attributes = {}; }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  getBoundingClientRect() { return {width: this.children.length * 8}; }
}
test('Odo preserves currency, sign, decimals and missing values across interrupted format changes', () => {
  document.createElement = () => new Span();
  const host = new Span(), odo = FSMotion.Odo(host);
  odo.set('$999.90');
  odo.set('-$1,010.05');
  assert.equal(host.attributes['aria-label'], '-$1,010.05');
  for (let i=0;i<180 && queue.size;i++) step();
  const visualText=host.children.map(cell=>{
    const strip=cell.children[0];
    if (!strip) return cell.textContent;
    const percent=Number(strip.style.transform.match(/translateY\(([-.\d]+)%\)/)[1]);
    return strip.children[Math.round(-percent/10)].textContent;
  }).join('');
  assert.equal(visualText,'-$1,010.05');
  odo.set('19.7%');
  step();
  odo.set('—');
  assert.equal(host.attributes['aria-label'], '—');
  assert.equal(queue.size, 0);
  odo.set('0.0%');
  assert.equal(host.attributes['aria-label'], '0.0%');
  assert.equal(queue.size, 0);
});

test('replacing a toast leaves only the current undo window actionable', () => {
  const message={}, button=new EventTarget(), el={querySelector: selector =>
    selector==='button' ? button : selector==='[data-message]' ? message : null};
  const fired=[];
  document.documentElement.dataset.fsMotion='off';
  const closeFirst=FSMotion.toast(el,{message:'First',undo:()=>fired.push('first')});
  FSMotion.toast(el,{message:'Second',undo:()=>fired.push('second')});
  closeFirst();
  assert.equal(el.hidden,false);
  button.dispatchEvent(new Event('click'));
  assert.deepEqual(fired,['second']);
  assert.equal(el.hidden,true);
  delete document.documentElement.dataset.fsMotion;
});

function homeFunction(file, name) {
  const source = fs.readFileSync(path.join(__dirname, '../modules/native', file), 'utf8');
  return vm.runInNewContext(source + '\n' + name);
}

test('monthly FC27 estimate uses all paid sites, the matched percent rate and the management rounding', () => {
  const project = homeFunction('home-motion.js', 'homeMonthlyEstimate');
  const shell = fs.readFileSync(path.join(__dirname, '../modules/native/shell.js'), 'utf8');
  const mainSite = vm.runInNewContext(shell.slice(shell.indexOf('function fsMainSite('), shell.indexOf('function fsOrderLabel(')) + '\nfsMainSite');
  const dates = {start:'2026-12-01', end:'2026-12-16'};
  const period = {start:dates.start+' 00:00', end:dates.end+' 12:00'};
  const metric=(value,unit)=>({value,unit,status:'available'});
  const summary={status:'available', scopeContractId:'admin-paid-order-labelled-supplement-v3-scope-repeat', query:dates,
    profile:{key:'FC27', supplement:{status:'available',normalisedScope:'all-websites',period,filters:{site:'',pay_status:1},
      metrics:{revenueUsd:metric(901.29,'USD')},dimensions:{channels:[{code:'www.mmoexp.com',revenueUsd:100}]}},
    primary:{status:'available',normalisedScope:'all-websites',period,currency:'USD',metrics:{profitMarginPct:metric(14.237,'percent')}},
    shipping:{metrics:{profitCny:metric(425.30,'CNY')}}}};
  const estimate = () => project(summary, dates, mainSite).profit;
  assert.equal(estimate(),128.32);
  assert.equal(mainSite(summary.profile).metrics.estimatedProfitUsd.value,14.24);
  summary.stale=true;assert.equal(estimate(),null);summary.stale=false;
  const {primary,supplement} = summary.profile;
  primary.period={...period,end:dates.end+' 10:00'};assert.equal(estimate(),null);primary.period=period;
  primary.metrics.profitMarginPct.value=0;assert.equal(estimate(),0);
  primary.metrics.profitMarginPct.value=null;assert.equal(estimate(),null);
  primary.metrics.profitMarginPct=metric(14.237,'fraction');assert.equal(estimate(),null);
  primary.metrics.profitMarginPct=metric(14.237,'percent');
  supplement.filters.site='main';assert.equal(estimate(),null);supplement.filters.site='';
  supplement.metrics.revenueUsd.value=0;assert.equal(estimate(),0);
  supplement.metrics.revenueUsd.value=null;assert.equal(estimate(),null);

  // project_summary rounds the decimal string of the final floating-point product only.
  for (const [sales, rate, expectedUsd] of [
    [74550, 19.99, 14902.54],
    [100.50, -1, -1.01],
    [100.50, 1, 1.01],
    [1000000, 14.237, 142370],
  ]) {
    supplement.metrics.revenueUsd.value=sales;
    primary.metrics.profitMarginPct.value=rate;
    assert.equal(estimate(),expectedUsd);
  }
  period.end='2026-12-17 00:00';
  const actual=project(summary,dates,mainSite);
  const progress=homeFunction('home-motion.js','homeGoalProgress');
  const below=progress('2026-12',actual.cutoff,actual.profit,142385);
  assert.equal(below.remainingDays,15);
  assert.ok(below.percent<100);
  assert.equal(below.shortfallUsd,15);
  assert.equal(below.dailyUsd,1);
  const met=progress('2026-12',actual.cutoff,actual.profit,142370);
  assert.equal(met.percent,100);
  assert.equal(met.shortfallUsd,0);
  assert.equal(met.dailyUsd,0);
});

test('goal compares cumulative estimated USD against the configured target at the same Beijing cutoff', () => {
  const progress = homeFunction('home-motion.js', 'homeGoalProgress');
  const half = '2026-12-16 12:00';
  const equal = progress('2026-12', half, 100, 200);
  assert.equal(equal.percent, 50);
  assert.equal(equal.timePercent, 50);
  assert.equal(equal.remainingDays, 15.5);
  assert.equal(equal.gap, 0);
  assert.equal(equal.dailyUsd, 100 / 15.5);
  assert.equal(progress('2026-12', half, 150, 200).gap, 25);
  assert.equal(progress('2026-12', half, 50, 200).gap, -25);
  assert.equal(progress('2026-12', half, 0, 200).percent, 0);
  assert.equal(progress('2026-12', half, 2010, 200).dailyUsd, 0);
});

test('month close and missing target, numerator or cutoff keep their independent states', () => {
  const progress = homeFunction('home-motion.js', 'homeGoalProgress');
  const end = '2027-01-01 00:00';
  const missed = progress('2026-12', end, 100, 200);
  assert.equal(missed.remainingDays, 0);
  assert.equal(missed.dailyUsd, null);
  assert.equal(missed.gap, -50);
  assert.equal(progress('2026-12', end, 200, 200).dailyUsd, 0);
  assert.equal(progress('2026-12', end, null, 200).percent, null);
  assert.equal(progress('2026-12', end, 100, null).percent, null);
  assert.equal(progress('2026-12', end, 100, 0).dailyUsd, null);
  for (const cutoff of [null, 'invalid', '2026-11-30 23:59', '2027-01-02 00:00']) {
    const data = progress('2026-12', cutoff, 100, 200);
    assert.equal(data.percent, 50);
    assert.equal(data.timePercent, null);
    assert.equal(data.dailyUsd, null);
  }
});

test('chart currency ticks are distinct integers covering the raw values and zero', () => {
  const ticks = homeFunction('home-motion-chart.js', 'homeChartTicks');
  for (const values of [[0], [0.1, 0.8], [-0.6], [-1333, 2244], [15, 19000]]) {
    const scale = Array.from(ticks(values));
    assert.ok(scale.length >= 2 && scale.length <= 6);
    assert.ok(scale.every((v,i) => Number.isInteger(v) && (!i || v > scale[i - 1])));
    assert.ok(scale.includes(0));
    assert.ok(scale[0] <= Math.min(...values) && scale.at(-1) >= Math.max(...values));
  }
});

test('hourly shipping coverage reports the snapshot cutoff, including an incomplete final hour', () => {
  const label=homeFunction('home-motion-platforms.js','homeSourcePeriod');
  const d={query:{grain:'hour',end:'2026-12-10 10:00'},source_period:{start:'2026-12-10 00:00',end:'2026-12-10 10:26'}};
  assert.match(label(d),/10:26.*末小时部分覆盖/);
  d.source_period.end='2026-12-10 11:00';
  assert.doesNotMatch(label(d),/部分覆盖/);
  delete d.source_period;
  assert.equal(label(d),'来源截止待核');
});
