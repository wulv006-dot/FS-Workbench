const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.checked = false;
    this.hidden = false;
    this.disabled = false;
    this.value = '';
    this.textContent = '';
    this.className = '';
    this.dataset = {};
    this.style = {};
    this.href = '';
    this.title = '';
  }
  setAttribute() {}
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  click() { if (!this.disabled && typeof this.onclick === 'function') return this.onclick(); }
}

async function check() {
  const dir = path.join(__dirname, '../player_web/static');
  for (const page of ['index.html', 'models.html', 'updates.html']) {
    const html = fs.readFileSync(path.join(dir, page), 'utf8');
    assert.match(html, /href="index\.html"/, `${page} missing index nav`);
    assert.match(html, /href="models\.html"/, `${page} missing models nav`);
    assert.match(html, /href="updates\.html"/, `${page} missing updates nav`);
  }

  const html = fs.readFileSync(path.join(dir, 'updates.html'), 'utf8');
  const script = fs.readFileSync(path.join(dir, 'updates.js'), 'utf8');
  const elements = Object.fromEntries(
    [...html.matchAll(/<(\w+)[^>]*\bid="([^"]+)"/g)].map(([, tag, id]) => [id, new Element(tag)])
  );
  const filterButtons = ['all', 'ready', 'conflict'].map(kind => {
    const el = new Element('button');
    el.dataset.filter = kind;
    el.classList = { remove() {}, add() {} };
    return el;
  });

  const calls = [];
  const replies = {
    'GET /api/bootstrap': {
      owner: 'wulv', role: 'admin', csrf: 'csrf-1', shared_backend_session: true,
      backend_authenticated: true, dynamic_updates_write_enabled: true,
    },
    'GET /api/updates/overview': {
      config: {
        tracked_versions: ['Thunderstruck'], auto_enabled: true,
        auto_write_enabled: true, auto_image_refresh: true,
        schedule_hour: 3, schedule_minute: 0, revision: 1,
      },
      linkage: { status: 'available', enabled: true, updated_at: '2026-12-11T10:00:00Z', console_url: '/dashboard/fc27-coins.html' },
      receipts: [{
        id: 'a'.repeat(32), trigger: 'scheduled', created_at: '2026-12-11T03:02:00+08:00',
        status: 'completed_readback', tracked_versions: ['Thunderstruck'],
        summary: { scanned: 42, verified: 3, image_updated: 3, skipped_conflict: 1 },
      }],
      dynamic_updates_write_enabled: true,
      scheduler_enabled: true,
    },
    'POST /api/updates/plan': {
      plan_id: 'p'.repeat(32),
      plan_digest: 'd'.repeat(64),
      config_revision: 1,
      expires_at: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
      tracked_versions: ['Thunderstruck'],
      summary: { listed_matched: 42, ready_count: 1, conflict_count: 1, unchanged_count: 40, image_refresh_count: 1, checked_at: '2026-12-11T12:00:00Z' },
      items: [{
        model_id: 5001, futbin_id: '24633', version: 'Thunderstruck',
        title_before: 'Mohamed Salah/90/RM/Thunderstruck',
        title_after: 'Mohamed Salah/91/RW/Thunderstruck',
        title_changed: true, image_refresh_planned: true, image_ready: true,
        changes: [{ field: 'title', before: '90', after: '91' }, { field: 'Rating', before: '90', after: '91' }],
        full_comparison: [{ field: 'Rating', before: '90', after: '91', changed: true }],
      }],
      conflicts: [{ model_id: 5003, futbin_id: '24635', version: 'Thunderstruck', title: 'Bad Card', reason: 'VERSION_MISMATCH' }],
      blockers: [],
      available_versions: [{ version: 'Thunderstruck', listed_model_count: 42, source_count: 80 }, { version: 'RTTF', listed_model_count: 10, source_count: 30 }],
    },
    [`POST /api/plans/${'p'.repeat(32)}/confirm`]: { execution_id: 'e'.repeat(32), status: 'queued' },
    [`GET /api/jobs/${'e'.repeat(32)}`]: { id: 'e'.repeat(32), status: 'completed_readback', step: 'dynamic_update_finished', updated_at: '2026-12-11T12:01:00Z', items: [{ status: 'verified' }] },
  };

  const context = vm.createContext({
    document: {
      getElementById: id => elements[id],
      createElement: tag => new Element(tag),
      createTextNode: text => ({ textContent: String(text) }),
      querySelectorAll: () => filterButtons,
    },
    location: { pathname: '/tools/fc27-players/updates.html' },
    setTimeout: fn => { fn(); return 1; },
    clearTimeout() {},
    Date,
    async fetch(url, opts = {}) {
      const key = `${opts.method || 'GET'} ${url.replace('/tools/fc27-players', '')}`;
      calls.push(key);
      assert.ok(replies[key], `Unexpected fetch: ${key}`);
      return { ok: true, json: async () => structuredClone(replies[key]) };
    },
  });

  vm.runInContext(script, context);
  await new Promise(resolve => setImmediate(resolve));

  assert.equal(elements.kpiVersions.textContent, '1');
  assert.equal(elements.linkageBadge.textContent, '已开启');
  assert.equal(elements.confirmBottom.disabled, true);

  await elements.checkUpdates.click();
  assert.equal(elements.kpiReady.textContent, '1');
  assert.equal(elements.kpiConflicts.textContent, '1');
  assert.equal(elements.scopeChecked.disabled, false);
  assert.equal(elements.confirmBottom.disabled, true);
  assert.match(elements.planMeta.textContent, /可审核至北京时间/);

  // Reopen the tab and resume the same saved preview without sending another scan.
  replies['GET /api/updates/overview'].latest_plan = replies['POST /api/updates/plan'];
  vm.runInContext(script, context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(elements.kpiReady.textContent, '1');
  assert.equal(elements.scopeChecked.disabled, false);
  assert.equal(calls.filter(key => key === 'POST /api/updates/plan').length, 1);

  elements.scopeChecked.checked = true;
  elements.scopeChecked.onchange();
  assert.equal(elements.confirmBottom.disabled, false);

  await elements.confirmBottom.click();
  await new Promise(resolve => setImmediate(resolve));
  assert.ok(calls.includes(`POST /api/plans/${'p'.repeat(32)}/confirm`));
  assert.ok(calls.includes(`GET /api/jobs/${'e'.repeat(32)}`));
}

check().then(() => console.log('updates tab navigation and interactive flow passed')).catch(err => {
  console.error(err);
  process.exitCode = 1;
});
