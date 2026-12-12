'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname, '..', name), 'utf8');
const storage = () => {
  const data = new Map();
  return {getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value), removeItem: key => data.delete(key)};
};

async function menuAccess() {
  const sessionStorage = storage();
  const localStorage = storage();
  const source = read('adapters/navigation.js').split('const $=')[0];
  const globals = {sessionStorage, localStorage, addEventListener() {}};
  const context = vm.createContext(globals);
  vm.runInContext(source, context);
  const user = {name: 'sample', role: 'readonly', groups: ['dashboard']};
  let probes = 0;
  const probe = async () => { probes++; return false; };
  vm.runInContext('rememberMenuIdentity', context)(user);
  const check = vm.runInContext('menuAccess', context);
  assert.equal(await check('/private/', 'text/html', probe), false);
  const reload = vm.createContext({...globals});
  vm.runInContext(source, reload);
  vm.runInContext('rememberMenuIdentity', reload)(user);
  assert.equal(await vm.runInContext('menuAccess', reload)('/private/', 'text/html', probe), false);
  assert.equal(probes, 1);
  localStorage.setItem('fs-menu-access-epoch', 'permissions-2');
  vm.runInContext('rememberMenuIdentity', reload)(user);
  await vm.runInContext('menuAccess', reload)('/private/', 'text/html', probe);
  assert.equal(probes, 2);
}

async function heartbeat() {
  const hub = read('modules/navigation-experience/hubnav.live.js');
  const shell = read('modules/native/shell.js');
  const window = {dispatchEvent(event) { events.push(event.detail); }};
  const events = [];
  const timers = new Map();
  let registryReads = 0, ready = 0;
  let serial = 0, calls = 0, renders = 0, denies = 0, authorized = true, user = 'fixture';
  const context = vm.createContext({
    window, AbortSignal, CustomEvent, addEventListener() {},
    document: {hidden: false, dispatchEvent(e) { if (e.type === 'fs-registry-ready') ready++; }},
    async fetchRegistryData() { registryReads++; return {schemaVersion: 1}; },
    setInterval(fn) { const id = ++serial; timers.set(id, fn); return id; },
    clearInterval(id) { timers.delete(id); },
    async fetch() {
      calls++;
      return new Response(null, {status: authorized ? 200 : 403,
        headers: {'X-Auth-User': user, 'X-Auth-Role': 'readonly', 'X-Auth-Groups': 'dashboard'}});
    },
    toggle: {hidden: false}, innerWidth: 1200, REG_CACHE: 'registry', REG_TTL: 10000, ID_CACHE: 'identity',
    readJSON() { return {ts: Date.now(), reg: {schemaVersion: 1}}; },
    writeJSON() {}, closeGate() {}, makeTools() { return []; },
    render() { renders++; }, denied() { denies++; }
  });
  vm.runInContext('let currentUser=null,registry=null,stopped=false;', context);
  vm.runInContext(hub.slice(hub.indexOf('function fetchIdentity('), hub.indexOf('async function fetchRegistryData(')), context);
  vm.runInContext(hub.slice(hub.indexOf('async function refresh('), hub.lastIndexOf('})();')), context);
  vm.runInContext(shell.slice(shell.indexOf('async function verify('), shell.indexOf('const homeShortcuts=')), context);
  await Promise.all([window.fsPortalIdentity.initial, vm.runInContext('verify()', context)]);
  await new Promise(setImmediate);
  assert.equal(calls, 1);
  assert.equal(timers.size, 1);
  assert.equal(registryReads, 1);
  assert.equal(ready, 1);
  assert.equal(renders, 1);
  const beat = [...timers.values()][0];
  beat();
  await new Promise(setImmediate);
  assert.equal(calls, 2);
  assert.equal(registryReads, 1);
  assert.equal(renders, 1);
  user = 'next';
  beat();
  await new Promise(setImmediate);
  assert.equal(renders, 2);
  assert.equal(events.at(-1).user.name, 'next');
  authorized = false;
  beat();
  await new Promise(setImmediate);
  assert.equal(denies, 1);
  assert.equal(events.at(-1).status, 403);
}

async function marketing() {
  const source = read('modules/native/google.js');
  const controller = new AbortController();
  const scope = {signal: controller.signal, rangeGeneration: 0};
  const pending = [];
  let renders = 0;
  const context = vm.createContext({
    scope, AbortSignal, AbortController, container: {},
    fetch(url, {signal}) { return new Promise(resolve => pending.push({resolve, signal})); },
    render() { renders++; }
  });
  const run = code => vm.runInContext(code, context);
  run(source.slice(source.indexOf('function load(container)'), source.indexOf('window.MMOEXPMarketing={render,load}')));
  const first = run('load(container)');
  assert.equal(run('load(container)'), first);
  assert.equal(pending.length, 1);
  pending[0].resolve({ok: true, json: async () => ({})});
  await first;
  assert.equal(renders, 1);
  const unmounted = run('load(container)');
  controller.abort();
  assert.equal(pending[1].signal.aborted, true);
  pending[1].resolve({ok: true, json: async () => ({})});
  await unmounted;
  assert.equal(renders, 1);
}

Promise.all([menuAccess(), heartbeat(), marketing()]).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
