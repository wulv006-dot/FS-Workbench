const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = path.join(__dirname, '../source');
const js = fs.readFileSync(path.join(source, 'business.js'), 'utf8');
const baseline = fs.readFileSync(path.join(source, 'home-business.js'), 'utf8');
const literal = (code, name) => code.match(new RegExp('^const '+name+' = (.*);$', 'm'))[1];
const assets = path.join(source, 'business-assets');
const mapping = JSON.parse(literal(js, 'LOGOS'));
const oldLogos = JSON.parse(literal(baseline, 'LOGOS'));
assert.deepEqual(Object.keys(mapping), Object.keys(oldLogos));
assert.equal(mapping.FC26, mapping.FC27);
assert.equal(new Set(Object.values(mapping)).size, Object.keys(mapping).length - 1);
for (const [key, image] of Object.entries(oldLogos)) {
  assert.deepEqual(fs.readFileSync(path.join(assets, mapping[key])), Buffer.from(image.split(',')[1], 'base64'));
}
const mapFile = fs.readFileSync(path.join(assets, 'world.json'), 'utf8');
assert.equal(mapFile.trimEnd(), literal(baseline, 'WORLD'));
assert.doesNotMatch(js, /data:image\/png;base64,|"paths":\{"FJ"/);

async function checkRendering() {
  const moduleURL = 'https://example.test/dashboard/workspace-assets/release-test/business.js';
  const box = { isConnected: true, querySelectorAll: () => [] };
  const elements = { worldMap: box, wmLegend: {} };
  let handleLogoError, finish, requests = 0;
  const context = vm.createContext({
    URL, KEY: 'FC27', esc: String, fmtK: String,
    document: {
      getElementById: key => elements[key],
      addEventListener: (event, callback, capture) => {
        assert.equal(event, 'error');
        assert.equal(capture, true);
        handleLogoError = callback;
      },
    },
    fetch: url => {
      assert.equal(url, new URL('business-assets/world.json', moduleURL).href);
      requests++;
      return new Promise(resolve => { finish = resolve; });
    },
  });
  const run = code => vm.runInContext(code, context);
  run(js.slice(js.indexOf('const LOGOS = '), js.indexOf('/* ---------------- icons'))
    .replace('import.meta.url', JSON.stringify(moduleURL)));
  run(js.slice(js.indexOf('function logoImg'), js.indexOf('/* 宽松解析')));
  run(js.slice(js.indexOf('function loadWorldMap'), js.indexOf('/* ---------------- 按日维度排行')));
  const logo = run("logoImg('FC26', 'glogo big', 'FC')");
  assert.ok(logo.includes(new URL('business-assets/fc.png', moduleURL).href));
  assert.ok(logo.includes('loading="lazy"'));
  assert.equal(run("logoImg('other', '', 'OT')"), '<span>OT</span>');
  const img = { matches: () => true, style: {}, nextElementSibling: { hidden: true } };
  handleLogoError({ target: img });
  assert.equal(img.style.display, 'none');
  assert.equal(img.nextElementSibling.hidden, false);
  assert.equal(requests, 0);

  const settle = () => new Promise(resolve => setImmediate(resolve));
  run('renderWorldMap([], [])');
  run("renderWorldMap([], [{code:'US', orders:3, amount:10}])");
  assert.equal(requests, 1);
  finish({ ok: false, status: 404 });
  await settle();
  assert.match(box.textContent, /暂不可用/);
  run('renderWorldMap([], [])');
  run("renderWorldMap([], [{code:'US', orders:3, amount:10}])");
  assert.equal(requests, 2);
  finish({ ok: true, json: async () => JSON.parse(mapFile) });
  await settle();
  assert.match(box.innerHTML, /<svg.*data-c="US"/);
  run("renderWorldMap([], [{code:'GB', orders:2, amount:8}])");
  assert.match(box.innerHTML, /<svg.*data-c="GB"/);
  assert.equal(requests, 2);
}
checkRendering().then(() => {
  console.log('PASS: all PNGs and map match the original bytes, logos resolve and fall back, world fetch is lazy, deduplicated and retryable.');
}).catch(error => { console.error(error); process.exitCode = 1; });
