'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { randomBytes } = require('node:crypto');
const { test } = require('node:test');
const { Events } = require('discord.js');
const { createStorage, MAGIC } = require('./secure-storage');

const source = fs.readFileSync(path.join(__dirname, 'index.js'), 'utf8');

function fixture(t) {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'guardbot-offline-'));
  const config = path.join(directory, 'config.json');
  const keyFile = path.join(directory, 'key');
  fs.writeFileSync(keyFile, randomBytes(32), { mode: 0o600 });
  const storage = createStorage({ root: directory, keyFile, enforce: true });
  storage.writeFileSync(config, '{"brandPattern":"^fixture([a-z0-9]*)$","sample":true}');
  const localRequire = (name) => name === './secure-storage' ? storage : require(name);
  const module = { exports: {} };
  let regexBuilds = 0;
  vm.runInNewContext(source, { module, require: localRequire, __dirname: directory, console, process: {
    env: {}, on() {}, exit() { throw new Error('Unexpected process exit'); },
  }, RegExp: function (...args) { regexBuilds++; return new RegExp(...args); } });
  const guard = module.exports;
  guard.loadConfig();
  t.after(async () => {
    await guard.client.destroy();
    fs.rmSync(directory, { recursive: true, force: true });
  });
  return { guard, directory, config, storage, regexBuilds: () => regexBuilds };
}

test('configured brand pattern compiles once and decisions still use it', (t) => {
  const { guard, regexBuilds } = fixture(t);
  const before = regexBuilds();
  for (let i = 0; i < 10; i++) {
    assert.ok(guard.classify('fixture support'));
    assert.equal(guard.classify('ordinary-player'), null);
  }
  assert.equal(regexBuilds(), before);
  guard.persistConfig({ brandPattern: '^another([a-z0-9]*)$' });
  assert.equal(guard.classify('fixture support'), null);
  assert.ok(guard.classify('another support'));
  assert.ok(regexBuilds() > before);
  const recompiled = regexBuilds();
  assert.ok(guard.classify('another support'));
  assert.equal(regexBuilds(), recompiled);
});

test('the live multi-brand matcher retains official and competitor identities', (t) => {
  const { guard, regexBuilds } = fixture(t);
  guard.persistConfig({ brandList: [
    { label: 'MMOEXP', core: 'mmoexp', official: true },
    { label: 'IGGM', core: 'iggm' },
  ] });
  assert.equal(guard.classify('mmoexp-support').official, true);
  assert.equal(guard.classify('player-iggm').brand, 'IGGM');
  assert.equal(guard.classify('biggmike'), null);
  const compiled = regexBuilds();
  assert.equal(guard.classify('iggm-support').brand, 'IGGM');
  assert.equal(regexBuilds(), compiled);
});

test('both JSON writes use same-directory rename and preserve old config on failure', (t) => {
  const { guard, directory, config, storage } = fixture(t);
  const paths = [];
  const rename = fs.renameSync;
  t.mock.method(fs, 'renameSync', (src, dst) => {
    assert.equal(path.dirname(src), directory);
    assert.ok(fs.readFileSync(src, 'utf8').startsWith(MAGIC));
    paths.push(path.basename(dst));
    rename(src, dst);
  });
  guard.persistConfig({ dryRun: true });
  guard.saveWhitelist();
  assert.deepEqual(paths, ['config.json', 'whitelist.json']);
  assert.equal(JSON.parse(storage.readFileSync(config, 'utf8')).sample, true);
  fs.renameSync.mock.mockImplementation(() => { throw new Error('rename failed'); });
  assert.throws(() => guard.persistConfig({ dryRun: false }), /rename failed/);
  assert.equal(guard.state.config.dryRun, true);
  assert.equal(JSON.parse(storage.readFileSync(config, 'utf8')).dryRun, true);
  assert.deepEqual(fs.readdirSync(directory).sort(), ['config.json', 'key', 'whitelist.json']);
});

test('cache limits and sweepers keep self and users linked to cached members', (t) => {
  const { guard } = fixture(t);
  const { client } = guard;
  const { makeCache, sweepers } = client.options;
  const cache = (name) => makeCache({ name }, null, { name });
  for (const name of ['MessageManager', 'ThreadManager']) {
    const collection = cache(name);
    collection.set('ignored', {});
    assert.equal(collection.size, 0);
  }
  assert.equal(cache('GuildMemberManager').maxSize, 512);
  assert.equal(cache('UserManager').maxSize, 4096);
  const mock = { user: { id: 'self' }, guilds: { cache: [{ members: { cache: new Map([['cached', {}]]) } }] } };
  assert.equal(sweepers.guildMembers.filter()({ id: 'self', client: mock }), false);
  assert.equal(sweepers.guildMembers.filter()({ id: 'ordinary', client: mock }), true);
  assert.equal(sweepers.users.filter()({ id: 'cached', client: mock }), false);
  assert.equal(sweepers.users.filter()({ id: 'evicted', client: mock }), true);
  assert.equal(client.listenerCount(Events.GuildMemberAvailable), 1);
  assert.equal(client.listenerCount(Events.GuildMemberUpdate), 1);
  assert.equal(client.listenerCount(Events.UserUpdate), 1);
});

test('an evicted member is checked and the role whitelist still applies', async (t) => {
  const { guard } = fixture(t);
  const name = 'fixture support';
  const member = { id: 'renamed', nickname: name, client: { user: { id: 'self' } },
    guild: { members: { me: null } },
    user: { username: 'ordinary', tag: 'ordinary', createdTimestamp: 0 },
    roles: { cache: new Map([['staff', {}]]) } };
  const [check] = guard.client.listeners(Events.GuildMemberAvailable);
  guard.state.whitelist.roleIds = ['staff'];
  await check(member);
  assert.equal(guard.state.stats.flagged, 0);
  guard.state.whitelist.roleIds = [];
  await check(member);
  assert.equal(guard.state.stats.flagged, 1);
  assert.equal(guard.state.stats.lastHit.value, name);
});
