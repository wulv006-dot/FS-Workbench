/* Shared presentation springs. One frame services every active instance. */
(() => {
  'use strict';
  const active = new Set();
  const off = () => document.documentElement.dataset.fsMotion === 'off';
  let frame = 0, previous = null;
  function loop(now) {
    const dt = previous === null ? 0 : Math.min(0.05, (now - previous) / 1000);
    previous = now;
    const steps = Math.max(1, Math.ceil(dt * 240)), h = dt / steps;
    const instant = off();
    for (const s of active) {
      for (let i = 0; i < steps; i++) {
        s.v += (-s.k * (s.x - s.t) - s.c * s.v) * h;
        s.x += s.v * h;
      }
      if (instant || (Math.abs(s.x - s.t) < s.precision && Math.abs(s.v) < s.precision * 8)) {
        s.x = s.t;
        s.v = 0;
        active.delete(s);
      }
      s.render(s.x);
    }
    frame = active.size ? requestAnimationFrame(loop) : 0;
    if (!frame) previous = null;
  }
  class Sp {
    constructor(value, render, {k = 260, c = 28, precision = 0.01} = {}) {
      this.x = this.t = value;
      Object.assign(this, {render, k, c, precision, v: 0});
    }
    to(value) {
      if (off()) return this.jump(value);
      this.t = value;
      if (this.x === value && !this.v) {this.stop();return this;}
      active.add(this);
      if (!frame) frame = requestAnimationFrame(loop);
      return this;
    }
    stop() {
      active.delete(this);
      if (!active.size && frame) {
        cancelAnimationFrame(frame);
        frame = 0;
        previous = null;
      }
    }
    jump(value) {
      this.stop();
      this.x = this.t = value;
      this.v = 0;
      this.render(value);
      return this;
    }
  }
  function springCSS(k = 260, c = 26) {
    let x = 0, v = 0, t = 0;
    const points = [0];
    while (t < 1.6) {
      for (let i = 0; i < 4; i++) {
        v += (-k * (x - 1) - c * v) / 240;
        x += v / 240;
        t += 1 / 240;
      }
      if (Math.abs(x - 1) < 0.002 && Math.abs(v) < 0.02) break;
      points.push(x.toFixed(3));
    }
    points.push(1);
    return {duration: Math.round(t * 1000), easing: globalThis.CSS?.supports('animation-timing-function', 'linear(0,1)')
      ? 'linear(' + points.join(',') + ')' : 'cubic-bezier(.2,.9,.25,1)'};
  }
  const timing = springCSS(), animations = new Set();
  function animate(el, keys, options = timing) {
    if (off() || !el.animate) return;
    const a = el.animate(keys, options);
    animations.add(a);
    a.finished.then(() => animations.delete(a), () => animations.delete(a));
    return a;
  }
  if (typeof MutationObserver !== 'undefined') {
    new MutationObserver(() => {
      if (!off()) return;
      for (const s of Array.from(active)) s.jump(s.t);
      for (const a of animations) a.finish();
    }).observe(document.documentElement, {attributes: true, attributeFilter: ['data-fs-motion']});
  }
  function span(cls, text) {
    const s = document.createElement('span');
    s.className = cls;
    if (text != null) s.textContent = text;
    return s;
  }
  const widths = new WeakMap();
  function fitWidth(el, change, instant = false) {
    const before = el.getBoundingClientRect().width;
    widths.get(el)?.cancel();
    change();
    const after = el.getBoundingClientRect().width;
    if (!instant && before && after && Math.abs(before - after) > 0.5) {
      const a = animate(el, [{width: before + 'px'}, {width: after + 'px'}]);
      if (a) widths.set(el, a);
    }
  }
  function Odo(el) {
    let shape, cols = [];
    el.className += ' fs-odo';
    el.setAttribute('role', 'img');
    function digit(value) {
      const cell = span('fs-digit'), strip = span('fs-digit-strip');
      cell.append(strip);
      for (let n = 0; n < 10; n++) strip.append(span('', n));
      const s = new Sp(value, x => { strip.style.transform = 'translateY(' + (-x * 10) + '%)'; },
        {k: 200, c: 23, precision: 0.002});
      s.jump(value);
      return {cell, s};
    }
    return {set(value, instant = false) {
      const str = String(value), next = str.replace(/\d/g, '#');
      const digits = Array.from(str).filter(x => /\d/.test(x)).map(Number);
      el.setAttribute('aria-label', str);
      if (next !== shape) {
        const first = !cols.length;
        fitWidth(el, () => {
          const offset = cols.length - digits.length;
          for (const col of cols.slice(0, Math.max(0, offset))) col.s.stop();
          cols = digits.map((n, i) => cols[i + offset] || digit(n));
          let i = 0;
          const children = Array.from(str, ch => /\d/.test(ch) ? cols[i++].cell : span('', ch));
          children.forEach(child => child.setAttribute('aria-hidden', 'true'));
          el.replaceChildren(...children);
          shape = next;
        }, instant || first || !digits.length);
      }
      cols.forEach(({s}, i) => instant ? s.jump(digits[i]) : s.to(digits[i]));
    }};
  }
  const heights = new WeakMap();
  function toggleH(el, open) {
    const from = el.hidden ? 0 : el.getBoundingClientRect().height;
    heights.get(el)?.cancel();
    el.hidden = false;
    el.inert = !open;
    el.style.height = open ? 'auto' : '0px';
    const to = open ? el.getBoundingClientRect().height : 0;
    const a = animate(el, [{height: from + 'px'}, {height: to + 'px'}]);
    if (!a) { el.hidden = !open; return; }
    heights.set(el, a);
    a.finished.then(() => { if (heights.get(el) === a) el.hidden = !open; }, () => {});
  }
  function Seg(root, select, signal) {
    const buttons = Array.from(root.querySelectorAll('button')), pill = root.querySelector('.fs-pill');
    const left = new Sp(0, x => pill.style.transform = 'translateX(' + x + 'px)', {k:380,c:30});
    const width = new Sp(0, w => pill.style.width = Math.max(0,w) + 'px', {k:380,c:30});
    function place(button, instant) {
      const op = instant ? 'jump' : 'to';
      left[op](button.offsetLeft);
      width[op](button.offsetWidth);
    }
    const selected = () => buttons.find(b => b.getAttribute('aria-pressed') === 'true');
    buttons.forEach((b, i) => {
      b.addEventListener('click', () => {
        if (b === selected()) return;
        buttons.forEach(item => item.setAttribute('aria-pressed', String(item === b)));
        place(b, false);
        select(b.dataset.range);
      }, {signal});
      b.addEventListener('keydown', e => {
        if (!['ArrowLeft','ArrowRight'].includes(e.key)) return;
        e.preventDefault();
        const next = buttons[(i + (e.key === 'ArrowLeft' ? -1 : 1) + buttons.length) % buttons.length];
        next.focus();
        next.click();
      }, {signal});
    });
    const sync = () => place(selected(), true);
    const observer = new ResizeObserver(sync);
    observer.observe(root, {box:'border-box'});
    buttons.forEach(b => observer.observe(b, {box:'border-box'}));
    sync();
    signal?.addEventListener('abort', () => { observer.disconnect(); left.stop(); width.stop(); }, {once:true});
  }
  // A presentation-only undo window. The caller owns any mutation and its timing.
  const toastWindows = new WeakMap();
  function toast(el, {message, undo, duration = 5000}) {
    toastWindows.get(el)?.();
    const label = el.querySelector('[data-message]'), button = el.querySelector('button');
    const bar = el.querySelector('[data-countdown]');
    let timeout, entry, exit, countdown, visible = true;
    function dispose() {
      visible=false;
      clearTimeout(timeout);
      button.removeEventListener('click', reverse);
      entry?.cancel();exit?.cancel();countdown?.cancel();
    }
    function close() {
      if (!visible) return;
      dispose();
      el.inert = true;
      exit = animate(el, [{transform:'translateY(0)'}, {transform:'translateY(110%)'}]);
      if (exit) exit.finished.then(() => { if (toastWindows.get(el)===dispose) el.hidden = true; }, () => {});
      else el.hidden = true;
    }
    function reverse() { close(); undo(); }
    toastWindows.set(el,dispose);
    el.hidden = false;
    el.inert = false;
    label.textContent = message;
    button.hidden = !undo;
    if (undo) button.addEventListener('click', reverse);
    entry = animate(el, [{transform:'translateY(110%)'}, {transform:'translateY(0)'}]);
    if (bar) {
      bar.style.transform='scaleX(0)';
      countdown=animate(bar, [{transform:'scaleX(1)'},{transform:'scaleX(0)'}], {duration,easing:'linear'});
    }
    timeout = setTimeout(close, duration);
    return close;
  }
  window.FSMotion = {Sp, springCSS, Odo, toggleH, Seg, toast, fitWidth};
})();
