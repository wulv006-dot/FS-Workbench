/* Display raw dated points, preserving negative values and gaps. */
function homeMotionChart(root, signal) {
  const plot = root.querySelector('.plot'), svg = plot.querySelector('svg');
  const line = svg.querySelector('.trend-line'), fill = svg.querySelector('.trend-fill');
  const marker = svg.querySelector('.marker'), guide = marker.querySelector('line'), dot = marker.querySelector('circle');
  const readDate = root.querySelector('[data-read-date]'), readValue = FSMotion.Odo(root.querySelector('[data-read-value]'));
  const money = n => Number.isFinite(n) ? '¥' + n.toLocaleString('en-US', {minimumFractionDigits:2,maximumFractionDigits:2}) : '缺失';
  let points = [], knots = [], displayed = [], from = [], to = [], fromAxis = [0,1], targetAxis = [0,1], axis = [0,1], index = 0;
  let width = 0, height = 0;
  const left = 59, right = 13, top = 12, bottom = 24;
  function node(name, attrs) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', name);
    for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
    return el;
  }
  const guides = svg.querySelector('.guides');
  const ticks = [0,0.5,1].map(f => {
    const rule = node('line',{}), label = node('text',{'text-anchor':'end'});
    guides.append(rule,label);
    return {f,rule,label};
  });
  const ends = ['start','end'].map(anchor => {
    const label = node('text',{'text-anchor':anchor}); guides.append(label); return label;
  });
  const X = t => left + t * (width - left - right);
  const Y = v => top + (axis[1] - v) / (axis[1] - axis[0]) * (height - top - bottom);
  const fraction = (i,n) => n > 1 ? i / (n - 1) : 0.5;
  const tickNumber = new Intl.NumberFormat('en-US',{notation:'compact',maximumFractionDigits:1});
  function sample(xs, values, t, smooth = false) {
    const end = xs.findIndex(x => x>=t);
    if (end<0 || t<xs[0]) return null;
    if (xs[end]===t) return values[end];
    const a=values[end-1], b=values[end];
    if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
    const f=(t-xs[end-1])/(xs[end]-xs[end-1]);
    // Smooth without overshooting either reported value or joining across a gap.
    return a+(b-a)*(smooth?f*f*(3-2*f):f);
  }
  function placeMarker() {
    const t = fraction(index,points.length), v = sample(knots,displayed,t);
    const show = points.length && Number.isFinite(v);
    marker.style.display = show ? '' : 'none';
    if (!show) return;
    const x = X(fraction(index,points.length)), y = Y(v);
    guide.setAttribute('x1',x); guide.setAttribute('x2',x);
    guide.setAttribute('y1',top); guide.setAttribute('y2',height-bottom);
    dot.setAttribute('cx',x); dot.setAttribute('cy',y);
  }
  function draw(p) {
    axis = targetAxis.map((v,i) => fromAxis[i] + (v-fromAxis[i])*p);
    displayed = to.map((v,i) => Number.isFinite(v) ? from[i] + (v-from[i])*p : null);
    let curves = '', areas = '', run = '', firstX, lastX;
    function finish() {
      if (!run) return;
      curves += run;
      areas += run + 'L' + lastX + ',' + Y(0) + 'L' + firstX + ',' + Y(0) + 'Z';
      run = '';
    }
    displayed.forEach((v,i) => {
      if (!Number.isFinite(v)) { finish(); return; }
      const x = X(knots[i]).toFixed(1), y = Y(v).toFixed(1);
      if (!run) firstX = x;
      run += (run ? 'L' : 'M') + x + ',' + y;
      // A one-point segment gets a round cap even when its neighbours are missing.
      if (!Number.isFinite(displayed[i-1]) && !Number.isFinite(displayed[i+1])) run += 'l0.01,0';
      lastX = x;
    });
    finish();
    line.setAttribute('d',curves); fill.setAttribute('d',areas);
    const available = displayed.some(Number.isFinite);
    guides.style.display = available ? '' : 'none';
    ticks.forEach(({f,rule,label}) => {
      const v = axis[0] + f*(axis[1]-axis[0]), y = Y(v);
      rule.setAttribute('x1',left); rule.setAttribute('x2',width-right);
      rule.setAttribute('y1',y); rule.setAttribute('y2',y);
      label.setAttribute('x',left-6); label.setAttribute('y',y+3);
      label.textContent = tickNumber.format(v);
    });
    ends.forEach((label,i) => {
      label.setAttribute('x',X(i)); label.setAttribute('y',height-4);
      const pt = i ? points.at(-1) : points[0];
      label.textContent = pt && (!i || points.length>1) ? pt.date.slice(points[0].date.length>10?11:5) : '';
    });
    placeMarker();
  }
  const morph = new FSMotion.Sp(1, draw, {k:150,c:25,precision:0.001});
  function select(i) {
    index = Math.max(0,Math.min(points.length-1,i));
    const row = points[index];
    readDate.textContent = row?.date || '';
    readValue.set(row ? money(row.value) : '—');
    plot.setAttribute('aria-label','发货毛利走势，左右方向键查看。' + (row ? row.date + ' ' + money(row.value) : '暂无数据'));
    placeMarker();
  }
  function pointer(e) {
    const x = e.clientX-plot.getBoundingClientRect().left;
    select(Math.round((x-left)/Math.max(1,width-left-right)*(points.length-1)));
  }
  plot.addEventListener('pointerdown', e => {plot.setPointerCapture(e.pointerId); pointer(e);}, {signal});
  plot.addEventListener('pointermove',pointer,{signal});
  plot.addEventListener('keydown',e => {
    if (['ArrowLeft','ArrowRight'].includes(e.key)) {e.preventDefault();select(index+(e.key==='ArrowLeft'?-1:1));}
  },{signal});
  const observer = new ResizeObserver(() => {
    width = plot.clientWidth; height = plot.clientHeight; draw(morph.x);
  });
  observer.observe(plot);
  signal.addEventListener('abort',()=>{observer.disconnect();morph.stop();},{once:true});
  return rows => {
    const prev = displayed, oldKnots = knots;
    points = rows;
    const positions=rows.map((r,i)=>fraction(i,rows.length)), values=rows.map(r=>r.value);
    const samples=Array.from({length:65},(_,i)=>i/64);
    knots=rows.length?[...new Set([...oldKnots,...positions,...samples])].sort((a,b)=>a-b):[];
    to=knots.map(t=>sample(positions,values,t,true));
    from=to.map((v,i)=>sample(oldKnots,prev,knots[i]) ?? v);
    const known = values.filter(Number.isFinite), lo = Math.min(0,...known), hi = Math.max(0,...known);
    targetAxis = [lo*1.08, hi===lo ? hi+1 : hi*1.08];
    fromAxis = prev.some(Number.isFinite) ? axis : targetAxis;
    index = Math.max(0,rows.length-1);
    if (prev.some(Number.isFinite) && known.length) {morph.jump(0);morph.to(1);}
    else morph.jump(1);
    select(index);
  };
}
