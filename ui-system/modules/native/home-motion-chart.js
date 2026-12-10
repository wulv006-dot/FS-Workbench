/* Display raw dated points, preserving negative values and gaps. */
function homeChartTicks(values) {
  const low = Math.min(0,...values), high = Math.max(0,...values);
  if (low === high) return [0,1];
  const rough = Math.max(1,(high-low)/4), power = 10 ** Math.floor(Math.log10(rough));
  const step = [1,2,5,10].find(n => n*power >= rough)*power;
  const first = Math.floor(low/step), last = Math.ceil(high/step);
  return Array.from({length:last-first+1},(_,i) => (first+i)*step);
}

function homeMotionChart(root, signal, currencyCode = 'CNY', label = 'FC27 全站发货人民币毛利走势') {
  const plot = root.querySelector('.plot'), svg = plot.querySelector('svg');
  const line = svg.querySelector('.trend-line'), fill = svg.querySelector('.trend-fill');
  const marker = svg.querySelector('.marker'), guide = marker.querySelector('line'), dot = marker.querySelector('circle');
  const readDate = root.querySelector('[data-read-date]'), readValue = FSMotion.Odo(root.querySelector('[data-read-value]'));
  const dollars = new Intl.NumberFormat('en-US', {style:'currency', currency:currencyCode, currencyDisplay:'narrowSymbol'});
  const money = n => Number.isFinite(n) ? dollars.format(n) : '缺失';
  let points = [], knots = [], displayed = [], from = [], to = [], fromAxis = [0,1], targetAxis = [0,1], axis = [0,1], index = 0;
  let width = 0, height = 0, left = 59;
  const right = 13, top = 12, bottom = 24;
  function node(name, attrs) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', name);
    for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
    return el;
  }
  const guides = svg.querySelector('.guides');
  const amounts = node('g',{'class':'amount-ticks'}), dates = node('g',{'class':'date-ticks'});
  guides.append(amounts,dates);
  let ticks = [];
  const X = t => left + t * (width - left - right);
  const Y = v => top + (axis[1] - v) / (axis[1] - axis[0]) * (height - top - bottom);
  const fraction = (i,n) => n > 1 ? i / (n - 1) : 0.5;
  function setTicks(values) {
    const currency = new Intl.NumberFormat('en-US',{style:'currency',currency:currencyCode,currencyDisplay:'narrowSymbol',maximumFractionDigits:0});
    amounts.replaceChildren();
    ticks = values.map(value=>{
      const group=node('g',{}), rule=node('line',{}), label=node('text',{'text-anchor':'end'});
      label.textContent=currency.format(value);
      group.append(rule,label);amounts.append(group);
      return {value,group,rule,label};
    });
    left=Math.max(38,...ticks.map(t=>t.label.getComputedTextLength()+10));
  }
  function setDates() {
    dates.replaceChildren();
    if (!points.length || width<=left+right) return;
    const count=Math.min(points.length,Math.max(2,1+Math.floor((width-left-right)/55)));
    for (let i=0;i<count;i++) {
      const index=count===1?0:Math.round(i*(points.length-1)/(count-1));
      const date=points[index].date;
      const anchor=count===1?'middle':i===0?'start':i===count-1?'end':'middle';
      const label=node('text',{'text-anchor':anchor,x:X(fraction(index,points.length)),y:height-4});
      label.textContent=date.slice(date.length>10?11:5);
      dates.append(label);
    }
    // Rounding sample indices can place two labels only one day apart near an edge.
    const labels=Array.from(dates.children), bounds=labels.map(label=>label.getBBox());
    let previous=bounds[0];
    for (let i=1;i<labels.length-1;i++) {
      const box=bounds[i];
      if (box.x<previous.x+previous.width+5 || box.x+box.width+5>bounds.at(-1).x) labels[i].remove();
      else previous=box;
    }
  }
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
    ticks.forEach(({value,group,rule,label}) => {
      const y = Y(value);
      group.style.display=y<top-0.1 || y>height-bottom+0.1?'none':'';
      rule.setAttribute('x1',left); rule.setAttribute('x2',width-right);
      rule.setAttribute('y1',y); rule.setAttribute('y2',y);
      label.setAttribute('x',left-6); label.setAttribute('y',y+3);
    });
    placeMarker();
  }
  const morph = new FSMotion.Sp(1, draw, {k:150,c:25,precision:0.001});
  function select(i) {
    index = Math.max(0,Math.min(points.length-1,i));
    const row = points[index];
    readDate.textContent = row?.date || '';
    readValue.set(row ? money(row.value) : '—');
    plot.setAttribute('aria-label',label + '，左右方向键查看。' + (row ? row.date + ' ' + money(row.value) : '暂无数据'));
    placeMarker();
  }
  function pointer(e) {
    if (morph.x!==1) morph.jump(1);
    const x = e.clientX-plot.getBoundingClientRect().left;
    select(Math.round((x-left)/Math.max(1,width-left-right)*(points.length-1)));
  }
  plot.addEventListener('pointerdown', e => {plot.setPointerCapture(e.pointerId); pointer(e);}, {signal});
  plot.addEventListener('pointermove',pointer,{signal});
  plot.addEventListener('keydown',e => {
    if (['ArrowLeft','ArrowRight'].includes(e.key)) {
      e.preventDefault();if (morph.x!==1) morph.jump(1);
      select(index+(e.key==='ArrowLeft'?-1:1));
    }
  },{signal});
  const observer = new ResizeObserver(() => {
    width = plot.clientWidth; height = plot.clientHeight; setDates();draw(morph.x);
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
    const known = values.filter(Number.isFinite), grid = homeChartTicks(known);
    guides.style.display=known.length?'':'none';
    setTicks(grid);setDates();
    targetAxis = [grid[0],grid.at(-1)];
    fromAxis = prev.some(Number.isFinite) ? axis : targetAxis;
    index = Math.max(0,rows.length-1);
    if (prev.some(Number.isFinite) && known.length) {morph.jump(0);morph.to(1);}
    else morph.jump(1);
    select(index);
  };
}
