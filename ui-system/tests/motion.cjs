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
