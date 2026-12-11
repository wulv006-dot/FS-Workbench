const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.files = [];
    this.checked = false;
    this.style = {};
  }
  setAttribute() {}
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  click() { if (!this.disabled) return this.onclick(); }
  focus() { this.focused = true; }
  scrollIntoView() { this.scrolled = true; }
  querySelectorAll(selector) {
    const matches = el => selector === 'input[type="checkbox"]'
      ? el.tag === 'input' && el.type === 'checkbox'
      : selector === '[data-image-quick]' && el.dataset.imageQuick !== undefined;
    return this.children.flatMap(el => [ ...(matches(el) ? [el] : []), ...el.querySelectorAll(selector) ]);
  }
  dataset = {};
}

async function check() {
  const directory = path.join(__dirname, '../player_web/static');
  const app = fs.readFileSync(path.join(directory, 'app.js'), 'utf8');
  const html = fs.readFileSync(path.join(directory, 'models.html'), 'utf8');
  assert.match(html, /要批量换图，请勾选模型后到页面底部「球员模型图片」点自动取图/);
  const elements = Object.fromEntries([...html.matchAll(/<(\w+)[^>]*\bid="([^"]+)"/g)]
    .map(([, tag, id]) => [id, new Element(tag)]));
  elements.imageOverwrite.checked = false;
  const get = id => elements[id];
  const listeners = {};
  const document = {
    getElementById: get,
    createElement: tag => new Element(tag),
    addEventListener(name, listener) { listeners[name] = listener; },
    dispatchEvent(event) { listeners[event.type]?.(event); },
  };
  const state = {snapshot: 'snapshot-1', modelSelected: new Set([300000]), plan: {}, modelPage: 1, pageSize: 20,
    modelResult: {items: [{model_id: 300000, futbin_id: '400000'}, {model_id: 300001, futbin_id: '400001'}],
      filtered_model_ids: [300000, 300001], filtered_total: 2}};
  const calls = [];
  const source = '/api/image-batches';
  const replies = {
    [`${source}/auto`]: {batch_id: 'batch', items: [{model_id: 300001, status: 'pending_download'}]},
    [`${source}/batch/auto/300001`]: {status: 'matched', artifact: {size: 50000}},
    '/api/plans/model-images': {plan_id: 'plan', plan_digest: 'digest', items: [{}], blockers: []},
    '/api/plans/plan/confirm': {execution_id: 'execution'},
  };
  let resolveBatch;
  let pauseBatch = true;
  const context = vm.createContext({state, document, $: get, location: {pathname: '/models.html'},
    CustomEvent: class { constructor(type, options) { this.type = type; this.detail = options.detail; } },
    window: {fc27PlayersFollowImageJob: async id => assert.equal(id, 'execution')},
    async fetch(url, request) {
      calls.push([url, JSON.parse(request.body)]);
      if (url === `${source}/auto` && pauseBatch) await new Promise(resolve => { resolveBatch = resolve; });
      assert.ok(replies[url], url);
      return {ok: true, json: async () => structuredClone(replies[url])};
    },
  });
  const read = (from, to) => app.slice(app.indexOf(from), app.indexOf(to));
  vm.runInContext(read('  function msg(', '  function renderAuth(') + read('  function node(', '  let recovering') +
    read('  function takeModelImage(', '  async function refreshModelSnapshot('), context);
  vm.runInContext(fs.readFileSync(path.join(directory, 'images.js'), 'utf8'), context);
  const publish = (role, auth = true) => document.dispatchEvent({type: 'fc27players:context',
    detail: {snapshot: state.snapshot, role, auth, imageWrite: true}});
  publish('readonly');
  vm.runInContext('renderModels()', context);
  const shortcuts = get('modelRows').querySelectorAll('[data-image-quick]');
  assert.equal(shortcuts.length, 2);
  assert.equal(shortcuts[1].disabled, true);
  publish('admin');
  const prepare = shortcuts[1].click();
  assert.equal(shortcuts[0].disabled, true);
  assert.equal(get('modelImages').scrolled, true);
  assert.equal(get('modelImagesHeading').focused, true);
  assert.deepEqual([...state.modelSelected], [300001]);
  assert.deepEqual(get('modelRows').querySelectorAll('input[type="checkbox"]').map(box => box.checked), [false, true]);
  assert.equal(state.plan, null);
  assert.deepEqual(calls, [[`${source}/auto`, {snapshot_id: 'snapshot-1', selected_model_ids: [300001], overwrite: false}]]);
  resolveBatch();
  await prepare;
  assert.deepEqual(calls.map(([url]) => url), [`${source}/auto`, `${source}/batch/auto/300001`, '/api/plans/model-images']);
  assert.match(get('modelRows').children[1].children.at(-1).children[1].textContent, /已生成计划/);
  assert.equal(get('imageConfirm').disabled, true);
  get('imageScopeChecked').checked = true;
  get('imageScopeChecked').onchange();
  await get('imageConfirm').click();
  assert.equal(calls.filter(([url]) => url.endsWith('/confirm')).length, 1);

  pauseBatch = false;
  replies[`${source}/auto`].items[0].status = 'existing_image_skipped';
  await shortcuts[1].click();
  assert.match(get('modelRows').children[1].children.at(-1).children[1].textContent, /已有图片，已跳过/);
  assert.equal(get('imageConfirm').disabled, true);
  assert.equal(get('imageScopeChecked').checked, false);
}

check().then(() => console.log('model image shortcut and manual confirmation passed')).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
