'use strict';

const $ = id => document.getElementById(id);
const platforms = { PS: 'PS', XBOX: 'Xbox', PC: 'PC' };
const packages = { provided: 'Coins Provided', your: 'Your Coins' };
const parameterNames = ['cny_per_token', 'usd_per_cny', 'multiplier'];
const jobNames = { preview: '预览', apply: '同步售价', reconcile: '只读核对' };
const statusNames = {
  queued: '等待执行', running: '正在执行', previewed: '预览完成', confirmed: '读回确认',
  failed: '失败', uncertain: '结果待核对', confirmed_reconciled: '核对完成', reconciled: '已核对'
};
const timeFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', dateStyle: 'short', timeStyle: 'medium'
});
const currencyFormat = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
const rateFormat = new Intl.NumberFormat('en-US', { minimumFractionDigits: 4, maximumFractionDigits: 8 });
let state, editRevision, sending = false, fetching = false, unconfirmedRequest;

function beijing(value) {
  const stamp = Date.parse(value);
  return Number.isFinite(stamp) ? timeFormat.format(stamp) : '尚未读取';
}

function dollars(value) {
  return value != null && Number.isFinite(Number(value)) ? currencyFormat.format(value) : '—';
}

function message(text, type = '') {
  $('message').className = ('notice ' + type).trim();
  if ($('message').textContent !== text) $('message').textContent = text;
}

async function api(path, body) {
  const options = { cache: 'no-store', credentials: 'same-origin' };
  if (body) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(body);
  }
  const response = await fetch('api/' + path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.message || data.error || '连接失败');
    error.definitive = response.status < 500;
    throw error;
  }
  return data;
}

function tableRow(cells, useRowHeader = false) {
  const row = document.createElement('tr');
  cells.forEach((value, index) => {
    const heading = useRowHeader && index === 0;
    const cell = document.createElement(heading ? 'th' : 'td');
    if (heading) cell.scope = 'row';
    cell.textContent = value;
    row.append(cell);
  });
  return row;
}

function fillTable(id, rows, columns, fallback, rowHeader = false) {
  const elements = rows.map(row => tableRow(row, rowHeader));
  if (!elements.length) {
    const empty = tableRow([fallback]);
    empty.firstChild.colSpan = columns;
    elements.push(empty);
  }
  $(id).replaceChildren(...elements);
}

function currentQuote() {
  return state?.latest?.quote?.details?.[0]?.tokens === 0 ? state.latest : null;
}

function renderPrices() {
  const latest = currentQuote();
  const platform = $('platform').value;
  const packageName = $('package').value;
  const plan = latest?.plan.find(row => row.platform === platform && row.package === packageName);
  const storefront = latest?.storefront?.find(row => row.platform === platform && row.package === packageName);
  const previewRows = latest?.quote.details ?? [];
  const max = previewRows.at(-1)?.platforms[platform];
  $('conclusion').textContent = max
    ? `${platforms[platform]} 购买 2000 代币，Coins Provided ${dollars(max.provided)}，Your Coins ${dollars(max.your)}。`
    : '等待首次预览。';
  fillTable('prices', previewRows.map(row => [
    row.tokens, dollars(row.token_usd), dollars(row.platforms[platform].coins_usd),
    dollars(row.platforms[platform].provided), dollars(row.platforms[platform].your)
  ]), 5, '暂无报价', true);

  const totals = $('price-mode').value === 'total';
  const before = (totals ? plan?.before_total : plan?.before)?.split(',');
  const after = (totals ? plan?.after_total : plan?.after)?.split(',');
  const actual = (totals ? storefront?.total : storefront?.prices)?.split(',');
  const comparison = storefront ? (storefront.matches_admin ? '主站读回与 ALL 一致' : '主站读回与 ALL 有差异') : (latest?.storefront_status === 'unavailable' ? '主站暂时不可达' : '主站尚未读回');
  const stale = latest && latest.revision !== state.config.revision ? '这是旧版本报价，请重新预览。' : '';
  $('plan-context').textContent = plan
    ? `${platforms[platform]} ${packages[packageName]}，ALL 商品 ${plan.product_id}，${plan.changed ? '有价格变化' : '价格相同'}。${comparison}。${stale}`
    : '等待本次报价和主站读回。';
  fillTable('plan', plan ? previewRows.map((row, i) => [
    row.tokens, dollars(before?.[i]), dollars(after?.[i]), dollars(actual?.[i])
  ]) : [], 4, '暂无计划', true);
}

function render() {
  if (!state) return;
  const cfg = state.config.settings;
  const dirty = editRevision !== undefined;
  const busy = state.jobs.some(job => ['queued', 'running'].includes(job.status));
  const latest = currentQuote();
  const recent = state.jobs[0];
  if (!dirty) {
    $('enabled').checked = cfg.enabled;
    parameterNames.forEach(key => { $(key).value = cfg[key]; });
  }
  parameterNames.forEach(key => { $(key).disabled = sending || !state.writer || busy || state.blocked; });
  $('enabled').disabled = sending || !state.writer || ((busy || state.blocked) && !cfg.enabled);
  $('save').disabled = sending || !state.writer || !dirty || ((busy || state.blocked) && $('enabled').checked);
  $('preview').disabled = $('apply').disabled = sending || !state.writer || dirty || busy || state.blocked;
  $('reconcile').hidden = !state.blocked || busy;
  $('reconcile').disabled = sending || !state.writer;
  $('schedule').textContent = cfg.enabled
    ? '自动运行已开启。每小时等待 FC 金币轮完成后取价。'
    : '自动运行已关闭。';

  if (state.blocked && !busy) message('有任务的写入结果待核对。', 'error');
  else if (busy) message('服务器正在处理本次任务。');
  else if (dirty) message('参数尚未保存。');
  else if (recent && ['failed', 'uncertain'].includes(recent.status)) message('最近任务失败，请查看历史任务。', 'error');
  else if (latest) {
    const changed = latest.plan.filter(row => row.changed).length;
    const label = latest.applied_at
      ? (changed ? `已核对 ${changed} 个改价商品的主站结果` : '六个商品价格已核对，本轮无变化')
      : `预览完成，六个商品中有 ${changed} 个价格变化`;
    message(`${label}。取价时间 ${beijing(latest.checked_at)}。`, 'good');
  } else message('系统已连接。');

  $('rates').replaceChildren(...Object.entries(platforms).map(([key, platform]) => {
    const rate = latest?.rates[key];
    const card = document.createElement('article');
    card.className = 'card';
    const heading = document.createElement('h3');
    heading.textContent = platform;
    const value = document.createElement('p');
    value.className = 'value';
    value.textContent = rate ? '$' + rateFormat.format(rate.usd_per_k) + ' ' : '待取价';
    const source = document.createElement('small');
    source.textContent = 'USD / 1K';
    if (rate) value.append(source);
    const date = document.createElement('p');
    date.className = 'muted';
    date.textContent = beijing(rate?.checked_at);
    card.append(heading, value, date);
    return card;
  }));
  renderPrices();
  fillTable('history', state.jobs.map(job => [
    beijing(job.created_at),
    job.actor === 'scheduler' ? '自动运行' : (jobNames[job.kind] ?? job.kind),
    statusNames[job.status] ?? job.status,
    job.error ?? (job.view?.plan
      ? `${job.view.plan.filter(row => row.changed).length} 个价格变化，${cacheLabel(job.cache_status)}`
      : '—')
  ]), 4, '暂无任务');
}

function cacheLabel(status) {
  if (status === 'cleared') return '已清缓存';
  if (status === 'cache_clear_pending') return '价格已确认，待补清缓存';
  return '无清缓存记录';
}

async function refresh() {
  if (fetching) return;
  fetching = true;
  try {
    state = await api('state');
    render();
  } catch {
    message('暂时无法读取服务器状态。', 'error');
  } finally {
    fetching = false;
  }
}

async function submit(kind) {
  if (sending || !state) return;
  if (unconfirmedRequest && unconfirmedRequest.kind !== kind) {
    message('上次请求未收到回执，请重试同一操作以核对原请求。', 'error');
    return;
  }
  const saving = kind === 'settings';
  const emergencyStop = saving && state.config.settings.enabled && !$('enabled').checked
    && parameterNames.every(key => Number($(key).value) === Number(state.config.settings[key]));
  if (!unconfirmedRequest && (kind === 'apply' || (saving && !emergencyStop))
      && !window.confirm(saving ? '保存参数会按新设置同步后台售价。确认继续？' : '立即运行会写入有变化的后台售价。确认继续？')) return;

  const parameters = Object.fromEntries(parameterNames.map(key => [key, $(key).value]));
  const body = unconfirmedRequest?.body ?? {
    expected_revision: saving ? editRevision : state.config.revision,
    request_id: crypto.randomUUID(),
    ...(saving ? { settings: { ...parameters, interval_minutes: 60, enabled: $('enabled').checked } } : { scope: 'full' })
  };
  sending = true;
  render();
  let error;
  try {
    await api(kind, body);
    editRevision = undefined;
    unconfirmedRequest = undefined;
    await refresh();
  } catch (problem) {
    error = problem.definitive ? problem.message : '未收到请求回执。再次点击同一操作将核对原请求。';
    unconfirmedRequest = problem.definitive ? undefined : { kind, body };
  } finally {
    sending = false;
    render();
    if (error) message(error, 'error');
  }
}

$('config').addEventListener('input', () => {
  editRevision ??= state.config.revision;
  render();
});
$('config').addEventListener('submit', event => { event.preventDefault(); submit('settings'); });
for (const kind of ['preview', 'apply', 'reconcile']) {
  $(kind).addEventListener('click', () => submit(kind));
}
for (const id of ['platform', 'package', 'price-mode']) {
  $(id).addEventListener('change', renderPrices);
}
refresh();
setInterval(refresh, 5000);
