'use strict';
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');

// The supplier documents JSON status notices but no sender signature. Only a
// successful read through our own bound supplier account may change inventory.
function noticeReceiver({dir, binding, refresh, now = Date.now, timers = globalThis}) {
  const settings = JSON.parse(fs.readFileSync(path.join(dir, 'settings.json'), 'utf8'));
  if (!/^[a-f0-9]{64}$/.test(settings.keyHash) || !/^[a-f0-9]{64}$/.test(settings.shop)) {
    throw Error('Invalid AOEAH notice configuration');
  }
  const filename = path.join(dir, 'state', 'state.json');
  let state = {count: 0, pendingAt: 0, checkedAt: 0, lastAt: 0};
  try { state = JSON.parse(fs.readFileSync(filename, 'utf8')); }
  catch (err) { if (err.code !== 'ENOENT') throw err; }
  let timer, running, stopped = false, nextAttempt = 0;

  function save(next) {
    fs.writeFileSync(filename + '.tmp', JSON.stringify(next), {mode: 0o600, flush: true});
    fs.renameSync(filename + '.tmp', filename);
    state = next;
  }
  function schedule() {
    if (stopped || running || timer || !state.pendingAt) return;
    timer = timers.setTimeout(() => {
      timer = null;
      running = processPending().catch(() => {}).finally(() => { running = null; schedule(); });
    }, Math.max(250, nextAttempt - now()));
    timer.unref?.();
  }
  async function processPending() {
    nextAttempt = now() + 65000;
    if (binding() !== settings.shop) return;
    const result = await refresh(settings.shop, state.pendingAt);
    if (result?.retryAfterMs > 0) {
      nextAttempt = now() + Math.min(65000, Math.max(500,result.retryAfterMs));
      return;
    }
    const startedAt = result?.startedAt;
    if (!Number.isSafeInteger(startedAt) || startedAt <= state.pendingAt || binding() !== settings.shop) return;
    save({...state, pendingAt: 0, checkedAt: now()});
  }
  schedule();
  return {
    authorized(key) {
      if (typeof key !== 'string' || !/^[a-f0-9]{64}$/.test(key)) return false;
      return crypto.timingSafeEqual(crypto.createHash('sha256').update(key).digest(), Buffer.from(settings.keyHash,'hex'));
    },
    accept(body) {
      if (!body || typeof body !== 'object' || Array.isArray(body) || typeof body.gamesort !== 'string') return 400;
      if (body.gamesort.trim().toUpperCase() !== 'D4') return 200;
      const id = body.itemid;
      if (!(typeof id === 'string' || Number.isSafeInteger(id)) || !/^[0-9]{1,24}$/.test(String(id)) ||
          !/[1-9]/.test(String(id)) || typeof body.state !== 'string' || !body.state.trim() || body.state.length > 64) return 400;
      if (binding() !== settings.shop) return 503;
      const at = now();
      save({...state, count: state.count + 1, pendingAt: Math.max(state.pendingAt, at), lastAt: at});
      schedule();
      return 200;
    },
    stop() {
      stopped = true;
      if (timer) timers.clearTimeout(timer);
      return running;
    }
  };
}
module.exports = {noticeReceiver};
