export const GAMES = ['FC27', 'D4', 'AION2', 'WOW_FOREVER'];
export class SnapshotClient {
  #pages = new Map();
  constructor(read = globalThis.fetch.bind(globalThis)) { this.fetch = read; }
  async get(path, options = {}) {
    const response = await this.fetch('/dashboard/analytics/seo/api/v1/' + path, {credentials: 'same-origin', cache: 'no-store', redirect: 'error', ...options});
    if (!response.ok) throw Error(({401: '请重新登录', 403: '没有当前范围的权限', 404: '尚无已发布数据', 410: '该历史版本已过期', 409: '设置已被其他成员更新，请重新读取'})[response.status] || '读取暂不可用');
    return response.json();
  }
  async init(id) {
    if (id && !/^seo-\d{4}-\d{2}-\d{2}(?:-manual-[a-f0-9]{12})?$/.test(id)) throw Error('快照版本无效');
    this.meta = await this.get(id ? `snapshots/${id}/manifest` : 'snapshots/current');
    this.id = this.meta.snapshot_id;
    this.#pages.clear();
    return this.meta;
  }
  async all(kind, game, filters = {}) {
    const meta = this.meta;
    let cursor = 0;
    const rows = [];
    do {
      const page = await this.load(kind, game, cursor, filters);
      if (meta !== this.meta) throw Error('数据版本不一致，请重新打开当前视图');
      rows.push(...page.rows);
      cursor = page.next_cursor;
    } while (cursor != null);
    return rows;
  }
  async load(kind, game, cursor = 0, filters = {}) {
    if (!this.id || !this.meta.games.includes(game)) throw Error('游戏范围不可用');
    const meta = this.meta, id = this.id;
    const params = new URLSearchParams({...filters, game, cursor});
    params.sort();
    const path = `snapshots/${id}/${kind}?${params}`;
    // Frozen pages can be shared in this tab. Live reads and writes still go through get().
    const cached = this.#pages.get(path);
    if (cached) return cached;
    const pending = this.get(path).then(result => {
      if (this.meta !== meta || result.snapshot_id !== id || result.facts_hash !== meta.facts_hash) {
        throw Error('数据版本不一致，请重新打开当前视图');
      }
      return result;
    }).catch(error => {
      if (this.#pages.get(path) === pending) this.#pages.delete(path);
      throw error;
    });
    this.#pages.set(path, pending);
    if (this.#pages.size > 64) this.#pages.delete(this.#pages.keys().next().value);
    return pending;
  }
  exportURL(game) {
    if (!this.id || !this.meta.games.includes(game)) throw Error('游戏范围不可用');
    return `/dashboard/analytics/seo/api/v1/snapshots/${this.id}/export.csv?` + new URLSearchParams({game});
  }
}
export const value = (input, percentage = false) => input == null ? '—' : percentage ? `${(Number(input) * 100).toFixed(1)}%` : Number(input).toLocaleString('zh-CN', {maximumFractionDigits: 2});

export const brandBoard=(rows,metric)=>rows.filter(r=>r[metric]!=null).sort((a,b)=>b[metric]-a[metric]||a.brand.localeCompare(b.brand));
export function rankLabel(r) {
  if(r?.state==='failed')return '采集失败';
  if(r?.state!=='valid')return '缺样本';
  return r.rank!=null?'#'+r.rank:r.effective_depth?'未在前'+r.effective_depth+'名':'无自然结果';
}
export function landingCheck(r) {
  if(r?.url_kind!=='exact'||!r.url||r.state==='failed'||!r.group?.startsWith('coins-'))return '无法判断';
  try {const path=new URL(r.url).pathname;return /^\/(?:[a-z]{2}\/)?fc-27\/coins(?:\.html)?\/?$/i.test(path)?'主金币页':'偏离主金币页';}catch{return '无法判断';}
}
export const latestRow = (rows, source) => [...rows].reverse().find(row => row.metrics[source] != null);
export const latestEstimate = rows => rows.findLast(row => row.estimate?.revenue_usd != null);

export function chartSegments(rows, extract) {
  const segments = []; let current;
  rows.forEach((row, index) => {
    const raw = extract(row), number = raw == null || raw === '' ? NaN : Number(raw);
    if (!Number.isFinite(number)) {current = null; return;}
    if (!current) {current = []; segments.push(current);}
    current.push({index, value: number});
  });
  return segments;
}
