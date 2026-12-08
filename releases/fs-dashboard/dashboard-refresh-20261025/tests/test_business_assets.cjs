const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = path.join(__dirname, '../source');
const js = fs.readFileSync(path.join(source, 'business.js'), 'utf8');
const literal = (code, name) => code.match(new RegExp('^const '+name+' = (.*);$', 'm'))[1];
const assets = path.join(source, 'business-assets');
const mapping = JSON.parse(literal(js, 'LOGOS'));
const sha = data => createHash('sha256').update(data).digest('hex');
// Decoded inline bytes matched on all three 187 modules before the split.
const oldLogoHashes = {
  CFB27: '1658d44e75f140981b83173defe576936903b00b253af5eb66ce9723c79a24e6',
  D4: 'a0d0398d83eaf2f0a5e815f1ac79a21874c176dd845bc8ba069e96bf54b79405',
  DnD: '7b57f2e8f88401750e4a22697087c5c005dee261178e330b4ee1270f4a1ab93f',
  FC26: '85e5a970d5d7e726e8dbb047bd426e48c4b40076097cd8bdc183827e04dde36e',
  FC27: '85e5a970d5d7e726e8dbb047bd426e48c4b40076097cd8bdc183827e04dde36e',
  MLB26: '60e8a797e4c89f1aae3f7188f0966608315d00bda64e5ad167c143926e2e870b',
  MMOEXP: '1feb08f30927f4b3c263524bfed831de7b3c6ea3bbce01939da4598cbe0ec7e1',
  NBA2K27: 'cbf4fec0595cc8c22207b641b6ff7ae59eed23774d57e6ea4a926a0fa26b0f24',
  NFL27: '187c4a0ec999e37baf1fbb3d02a4300671503562635893e62ce3d75a20549de3',
  POE2: '654d2669585237e2e96555629c66d0f442e00f42101000306584a8023370e938',
};
assert.deepEqual(Object.keys(mapping), Object.keys(oldLogoHashes));
assert.equal(mapping.FC26, mapping.FC27);
assert.equal(new Set(Object.values(mapping)).size, Object.keys(mapping).length - 1);
for (const [key, expected] of Object.entries(oldLogoHashes)) {
  assert.equal(sha(fs.readFileSync(path.join(assets, mapping[key]))), expected);
}
const mapFile = fs.readFileSync(path.join(assets, 'world.json'), 'utf8');
assert.equal(sha(mapFile.trimEnd()), '80ca4c98ffe1d3d4e93c17dab934b26e6dd32cfc66bbe1781ef73b905b208525');
for (const name of ['business.js', 'home-business.js', 'legacy-business.js']) {
  const code = fs.readFileSync(path.join(source, name), 'utf8');
  assert.deepEqual(JSON.parse(literal(code, 'LOGOS')), mapping);
  assert.doesNotMatch(code, /data:image\/png;base64,|"paths":\{"FJ"/);
  assert.match(code, /assetURL\('world\.json'\)/);
}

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
