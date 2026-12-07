'use strict';
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const crypto = require('node:crypto');
const {noticeReceiver} = require('./aoeah-notice');

test('untrusted inputs, binding, batching, stale reads, restart, and a notice arriving during a read', async t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(),'aoeah-notice-test-'));
  t.after(() => fs.rmSync(dir,{recursive:true,force:true}));
  fs.mkdirSync(path.join(dir,'state'));
  const key = crypto.randomBytes(32).toString('hex'), shop = 'c'.repeat(64);
  fs.writeFileSync(path.join(dir,'settings.json'),JSON.stringify({shop,keyHash:crypto.createHash('sha256').update(key).digest('hex')}));
  let current = 10000, bound = shop, reads = 0, tick, during;
  const args = {dir, binding: () => bound, now: () => current,
    timers: {setTimeout(fn) { assert.equal(tick,undefined); tick = fn; return 1; }, clearTimeout() {tick=undefined;}},
    refresh: async () => { reads++; const start=current; during?.(); return {startedAt:reads===1 ? 9000 : start}; }};
  const run = async () => {const fn=tick; tick=undefined; fn(); await new Promise(resolve=>setImmediate(resolve));};
  const file=path.join(dir,'state','state.json'), state=()=>JSON.parse(fs.readFileSync(file));
  let r=noticeReceiver(args);
  assert.equal(r.authorized(key),true);
  for (const value of [null,[key],'x', '1'.repeat(64)]) assert.equal(r.authorized(value),false);
  const row={itemid:'123456789',gamesort:'D4',state:'待交易'};
  assert.equal(r.accept({...row,gamesort:'POE2'}),200);
  assert.equal(r.accept({...row,itemid:'0'}),400);
  assert.equal(tick,undefined);
  bound='different'; assert.equal(r.accept(row),503); bound=shop;
  assert.equal(r.accept(row),200); assert.equal(r.accept(row),200);
  current+=500; await run();
  assert.equal(state().pendingAt,10000); assert.equal(reads,1);
  await r.stop();
  r=noticeReceiver(args);
  during=()=>{current+=1; r.accept(row);}; current+=65000; await run();
  assert.equal(state().pendingAt,current);
  during=undefined; current+=65000; await run();
  assert.equal(state().pendingAt,0); assert.equal(state().count,3);
  assert.equal(tick,undefined); assert.equal(reads,3); await r.stop();
});
