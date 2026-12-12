(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const content = get('phase-content');
  if (!content) return;
  const manual = Boolean(get('phase-manual'));
  const status = get('phase-status');
  const overview = get('phase-overview');
  const recommendations = get('phase-recommendations');
  const outreach = get('phase-outreach');
  const outreachStatus = get('phase-outreach-status');
  const grantRequests = new Map();
  let recommendationLimit = '5';
  let outreachLimit = '10';
  let outreachFilter = 'whatsapp_72h';
  let outreachRequest = 0;
  const moneyFormat = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
  const numberFormat = new Intl.NumberFormat('zh-CN');
  const mailRateFormat = new Intl.NumberFormat('zh-CN', {style: 'percent', maximumFractionDigits: 2});
  const dateFormat = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    hourCycle: 'h23'
  });
  const amount = value => value == null || value === '' ? '—' : moneyFormat.format(Number(value));
  const count = value => value == null ? '—' : numberFormat.format(value);
  const tiers = ['ultra', 'high'];
  const stages = ['recent', 'silent', 'lost', 'long_lost', 'unverified'];
  const queueFilter = {tier: '', stage: ''};
  let readyTimer;
  let bulkPending = false;
  const unresolvedDecisions = new Map();
  let decisionViewer = null;
  const more = get('phase-more');
  const API = '/dashboard/fs-home/advisor.json';
  const busy = new Set();
  const labels = {
    ultra: '超高', high: '高', mid: 'mid（$100–499.99）', recent: '近期', silent: '沉默', lost: '流失', long_lost: '长期流失',
    new: '新客', old: '老客', unverified: '待核', reviewing: '待复核', held: '硬拦截',
    needs_decision: '需你判断', skipped: '已跳过',
    ready: '待发区', confirmed: '已确认', auto_confirmed: '超时自动确认', expired: '已过期',
    removed: '已剔除', void: '已作废', deferred: '顺延', recheck_failed: '重验未过',
    dispatching: '派发中', issued: '已发放', limited: '限额', rejected: '已拒绝',
    unknown: 'UNKNOWN', pending_register: '待登记', dispatched: '已派送', first_review: '待首审', review_again: '回到审核',
    pass: '通过', hold: '拦截', defer: '延后', skip: '跳过', manually_closed: '已人工结清',
    paid_after_event: '阶段事件后已有 FC27 新付款', historical_refund: '有历史退款，之后已有正常 FC27 复购',
    review_retry_exhausted: '当天复核读取已失败 6 次', exceptions: '售后、退款或问题单', automatic: '30 天内已有自动券',
    manual_coupons: '30 天内已有人工券', contacts: '已联系',
    tier_changed: '当前价值档不符', customer_type_changed: '当前新老客条件不符', stage_changed: '当前阶段不符',
    recipient_changed: '收件邮箱变化', rule_changed: '规则已变更', template_changed: '券模板已变更或过期',
    event_invalid: '原末购已失效', pending_identity: '身份待核',
    email_conflict: '邮箱与其他客户冲突', case_binding_pending: '案件归属待确认',
    invalid_email: '收件邮箱无效', uid_case_conflict: '案件归属待核：UID 关联到另一未结案件',
    email_case_conflict: '案件归属待核：邮箱关联到另一未结案件',
    multiple_open_cases: '案件归属待核：同一邮箱存在多个未结案件',
    customer_quota: '客户 30 天内已占用额度', daily_quota: '当日规则额度已满',
    owner_conflict: '当前负责人已变化',
    manual_confirmed: '待复核派发', manual_daily_quota: '手动发券日额度已满',
    manual_coupon: '手动发券', whatsapp: 'WhatsApp', email: 'Email', email_auto: '自动邮件',
    unavailable: '暂无可用渠道', other: '其他'
  };
  const label = value => labels[value] || value || '—';
  let offset = 0;
  let next = null;
  let windowDays = 30;
  let midPeriod = 'realized';
  let midDate = '';
  let deliverySource = '';
  let sequence = 0;
  let pending = false;
  const zoneModes = {overview: 'overview', grants: 'ready', outreach: 'outreach',
    email: 'email', campaigns: 'campaigns', effects: 'contact_effect', customers: 'groups', settings: 'rules'};
  let zone = 'overview';
  const view = () => manual ? 'manual' : zoneModes[zone];
  const node = (tag, text, className) => {
    const item = document.createElement(tag);
    if (text !== undefined) item.textContent = text;
    if (className) item.className = className;
    return item;
  };
  function button(text, on, className = 'fs-btn') {
    const item = node('button', text, className);
    item.type = 'button';
    item.addEventListener('click', on);
    return item;
  }
  function requestId() {
    return crypto.randomUUID().replace(/-/g, '');
  }
  async function read(name, fields = {}, options = {}) {
    const args = new URLSearchParams({mode: 'hermes', structure: 'customer_tracking', view: 'phase_' + name, ...fields});
    return fetchJson(API + '?' + args, options);
  }
  async function fetchJson(url, options = {}) {
    const answer = await fetch(url, {cache: 'no-store', redirect: 'error', credentials: 'same-origin',
      signal: AbortSignal.timeout(35000), ...options});
    const data = await answer.json();
    if (!answer.ok) throw Object.assign(Error(data.error || 'maintenance_request_failed'), {httpStatus: answer.status});
    return data;
  }
  function post(action, fields, options = {}) {
    return fetchJson(API, {method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-FS-Advisor-Action': 'submit'},
      body: JSON.stringify({kind: 'hermes_customer_tracking', action: 'phase_' + action, ...fields}), ...options});
  }
  async function write(control, action, fields, after = load) {
    if (busy.size) return;
    busy.add(control);
    control.disabled = true;
    try {
      status.textContent = '正在保存…';
      await post(action, fields);
      status.textContent = '已保存';
      await after();
    } catch (error) {
      status.textContent = '保存结果待核，请刷新核对当前状态。' + (error.message ? ' ' + error.message : '');
    } finally {
      busy.delete(control);
      control.disabled = false;
    }
  }
  function table(headings, rows, name = headings.join('、'), rowHeaders = false, layout = '') {
    if (!rows.length) return node('p', '暂无条目', 'hint');
    const wrapper = node('div', undefined, 'phase-table');
    wrapper.tabIndex = 0;
    wrapper.setAttribute('role', 'region');
    wrapper.setAttribute('aria-label', name);
    const grid = node('table');
    if (layout) grid.className = layout;
    const cardLayout = layout === 'zone-outreach-table';
    const thead = node('thead');
    const header = node('tr');
    for (const title of headings) {
      const th = node('th', title);
      th.scope = 'col';
      header.append(th);
    }
    thead.append(header);
    const body = node('tbody');
    if (cardLayout) {
      grid.setAttribute('role', 'table');
      thead.setAttribute('role', 'rowgroup');
      body.setAttribute('role', 'rowgroup');
      header.setAttribute('role', 'row');
    }
    for (const row of rows) {
      const tr = node('tr');
      if (cardLayout) tr.setAttribute('role', 'row');
      for (const [index, value] of row.entries()) {
        const td = node(rowHeaders && index === 0 ? 'th' : 'td');
        if (td.tagName === 'TH') td.scope = 'row';
        if (cardLayout) {
          td.dataset.label = headings[index];
          td.setAttribute('role', index === 0 ? 'rowheader' : 'cell');
        }
        if (value instanceof Node && value.classList.contains('phase-cell')) td.className = 'phase-' + value.dataset.stage;
        td.append(value instanceof Node ? value : String(value ?? '—'));
        tr.append(td);
      }
      body.append(tr);
    }
    grid.append(thead, body);
    wrapper.append(grid);
    return wrapper;
  }
  function rowExcerpt(preview, full = preview) {
    if (!preview) return '—';
    const snippet = node('span', preview, 'phase-excerpt-preview');
    if (preview === full && preview.length <= 18) return snippet;
    const details = node('details', undefined, 'phase-excerpt');
    const summary = node('summary');
    snippet.setAttribute('aria-hidden', 'true');
    summary.append(snippet, node('span', '展开全文', 'phase-expand-open'), node('span', '收起全文', 'phase-expand-close'));
    details.append(summary, full);
    return details;
  }
  const shortCell = value => node('span', value ?? '—', 'phase-short');
  function receiptDisclosure(title, content) {
    if (!content.childNodes.length) return '—';
    const details = node('details', undefined, 'phase-receipt');
    details.append(node('summary', title), content);
    return details;
  }
  function control(form, title, name, kind, val, options = []) {
    const label = node('label', title);
    const input = node(options.length ? 'select' : 'input');
    if (options.length) {
      for (const [value, text] of options) input.add(new Option(text, value));
    } else input.type = kind;
    input.name = name;
    if (kind === 'checkbox') input.checked = val;
    else input.value = val ?? '';
    label.append(input);
    form.append(label);
    return input;
  }
  function formRun(form, submitText, handler) {
    const submit = node('button', submitText, 'fs-btn fs-btn--primary');
    submit.type = 'submit';
    form.append(submit);
    form.addEventListener('submit', event => {
      event.preventDefault();
      handler(submit);
    });
  }
  function board(title, description, className = '') {
    const host = node('section', undefined, 'phase-board ' + className);
    host.append(node('h3', title), node('p', description, 'hint'));
    return host;
  }
  function kpi(title, value, note, tone = 'brand') {
    const card = node('div', undefined, 'phase-kpi');
    card.dataset.tone = tone;
    card.append(node('span', title), node('strong', count(value)), node('small', note));
    return card;
  }
  function renderOverview(groups, rules, config, coupons) {
    whatsappToday(groups?.whatsapp_today);
    const snapshot = groups?.last_run;
    const stamp = groups?.status === 'waiting'
      ? '等待 ' + groups.waiting_for + ' 日数据' + (snapshot ? '，当前显示 ' + snapshot.day : '')
      : snapshot ? '观察日 ' + snapshot.day + ' · 配置 v' + snapshot.config_version : '观察日及配置不可用';
    const activeRules = rules?.items?.filter(rule => rule.enabled);
    const matchingConfig = snapshot && snapshot.config_version === config?.version ? config : null;
    const thresholds = matchingConfig?.stages;
    const membership = (tier, filter = () => true) => snapshot && groups?.groups
      ? groups.groups.filter(row => (tier == null || row.tier === tier) && filter(row))
          .reduce((sum, row) => sum + row.count, 0)
      : null;
    const queue = groups?.queue_counts;
    const stateCount = (...states) => queue ? states.reduce((sum, state) => sum + (queue[state] ?? 0), 0) : null;
    const ready = stateCount('ready');
    const kpis = node('div', undefined, 'phase-kpis');
    kpis.append(kpi('维护池', membership(null), matchingConfig ? 'FC27 累计有效消费 ≥ ' + amount(matchingConfig.tiers.high) : '按最近一次日更入池'),
      ...tiers.map(tier => kpi(label(tier) + '价值', membership(tier),
        '沉默或流失 ' + count(membership(tier, row => ['silent', 'lost', 'long_lost'].includes(row.stage))) + ' 人', {mid: 'sky', high: 'ok', ultra: 'violet'}[tier])),
      kpi('待你确认', ready, '当前待发区 · 发放前会再次核验', 'amber'));
    const flow = board('每天怎么运转', '启用规则筛选新进入阶段的客户，由程序复核。待发区需要管理员确认或剔除。');
    const steps = node('ol', undefined, 'phase-flow');
    for (const [index, [name, value, note]] of [
      ['规则挑人', activeRules?.length, '启用中的规则'],
      ['程序复核', stateCount('reviewing', 'needs_decision'), '当前待复核和需判断条目'],
      ['进入待发区', ready, '当前复核通过待确认'],
      ['确认或剔除', stateCount('confirmed', 'auto_confirmed', 'deferred'), '当前已确认、自动确认或顺延'],
      ['发券并对账', stateCount('dispatching', 'unknown', 'pending_register'), '累计已发 ' + count(groups?.sent?.total) + ' 条（账本已发 ' + count(groups?.sent?.issued) + '，已派送待登记 ' + count(groups?.sent?.dispatched) + '）'],
    ].entries()) {
      const item = node('li', undefined, index === 3 ? 'phase-you' : '');
      item.append(node('span', '第 ' + (index + 1) + ' 步 · ' + (index === 3 ? '你' : '自动')),
        node('strong', name), node('b', value == null ? '—' : count(value) + ' 条'), node('small', note));
      steps.append(item);
    }
    flow.append(steps);
    const matrix = board('客户分层与对应动作', '各格显示名单人数与启用规则。仅新进入阶段且满足规则条件的客户可触发动作。');
    const windows = thresholds ? ['<' + thresholds[0], thresholds[0] + '–<' + thresholds[1],
      thresholds[1] + '–<' + thresholds[2], '≥' + thresholds[2]] : [];
    const displayStages = stages.slice(0, 4);
    if (membership(null, row => row.stage === 'unverified')) displayStages.push('unverified');
    const matrixTable = table(['价值档', ...displayStages.map((stage, i) => label(stage) + (windows[i] ? '（' + windows[i] + ' 天）' : ''))],
      tiers.map(tier => [
        label(tier) + '价值',
        ...displayStages.map(stage => {
          const cell = node('div', undefined, 'phase-cell');
          cell.dataset.stage = stage;
          const total = node('div', undefined, 'phase-count');
          total.append(node('strong', count(membership(tier, row => row.stage === stage))), node('span', '人'));
          cell.append(total);
          const matches = activeRules?.filter(rule => rule.tier === tier && rule.stage === stage);
          if (matches?.length) {
            for (const rule of matches) {
              if (rule.coupon_id) {
                const terms = coupons.get(rule);
                const offer = node('div', undefined, terms ? 'phase-offer' : 'phase-offer phase-offer-missing');
                offer.title = '券 #' + rule.coupon_id;
                if (terms) offer.append(node('strong', terms.headline), node('span', terms.detail));
                else offer.append(node('strong', '发券'), node('span', '条款读取失败'));
                cell.append(offer);
              }
              const chips = node('div', undefined, 'phase-chips');
              if (rule.customer_type) chips.append(node('span', '仅' + label(rule.customer_type), 'phase-chip'));
              if (rule.alert) chips.append(node('span', '预警', 'phase-chip phase-chip-alert'));
              if (rule.owner) chips.append(node('span', '分配 ' + rule.owner, 'phase-chip'));
              if (!rule.coupon_id && !rule.alert && !rule.owner) chips.append(node('span', '无配置动作', 'phase-chip'));
              cell.append(chips);
            }
          } else {
            const text = stage === 'recent' ? '近期观察' : stage === 'unverified' ? '等待覆盖核对' :
              matches ? '暂无启用规则' : '规则暂不可用';
            cell.append(node('small', text));
          }
          return cell;
        }),
      ]), '客户分层与对应动作', true);
    matrixTable.classList.add('phase-matrix');
    matrix.append(node('p', '向右滚动可查看其余阶段。', 'hint phase-scroll-hint'), matrixTable);
    const guide = node('details', undefined, 'phase-guide');
    const example = displayStages.filter(stage => stage !== 'recent').map(stage => [stage, membership('ultra', row => row.stage === stage)]).find(([, value]) => value > 0);
    guide.append(node('summary', '这块怎么读？'),
      node('p', '价值档按 FC27 累计有效消费分层，阶段按末次有效购买后的天数划分。名单可能包含人工展示档位。'),
      node('p', example ? '当前名单中有 ' + count(example[1]) + ' 位超高价值客户处于' + label(example[0]) + '阶段。可展开分组名单查看。' : '当前没有可用的分层示例。'));
    matrix.append(guide);
    overview.replaceChildren(node('p', stamp, 'phase-meta'), kpis, flow, matrix);
  }
  function pageGroups(data) {
    const results = node('section');
    const groupStatus = node('p', '', 'hint');
    groupStatus.setAttribute('role', 'status');
    const listHost = node('div');
    results.append(groupStatus, listHost);
    let group = {};
    let request = 0;

    function showPage(page, focus = false) {
      const title = Object.keys(group).length
        ? [group.tier, group.stage, group.customer_type].map(label).join('、')
        : '待跟进名单';
      const current = Math.floor(page.offset / page.page_size) + 1;
      const last = Math.max(1, Math.ceil(page.total / page.page_size));
      groupStatus.textContent = title + '，共 ' + count(page.total) + ' 人' +
        (page.total ? '，第 ' + current + ' / ' + last + ' 页' : '');
      const list = page.items.map(row => {
        const open = button(row.email || row.customer_id, () => customer(row.customer_id));
        return [open, shortCell(label(row.override_tier || row.tier)), shortCell(label(row.stage)), shortCell(label(row.customer_type)),
          '$' + row.amount_usd + (row.unknown_amount_orders ? ' · ' + row.unknown_amount_orders + ' 笔金额未知' : ''),
          shortCell(row.case_status === 'pending_identity' ? '身份待核' : row.owner || '未分配'),
          row.alert ? node('span', '待跟进', 'phase-alert') : '—'];
      });
      const heading = node('h3', title);
      heading.tabIndex = -1;
      listHost.replaceChildren(heading, list.length
        ? table(['客户邮箱', '名单档位', '阶段', '新老客', '有效消费', '负责人', '提醒'], list, title)
        : node('p', '当前页没有符合条件的客户。', 'empty'));
      if (Object.keys(group).length) {
        listHost.append(button('返回待跟进名单', () => fetchPage({}, 1)));
      }
      let active;
      if (last > 1) {
        const pager = node('nav', undefined, 'phase-pagination');
        pager.setAttribute('aria-label', '客户名单分页');
        const pageButton = (text, selected) => {
          const item = button(text, () => fetchPage(group, selected));
          item.setAttribute('aria-label', /^\d+$/.test(text) ? '第 ' + selected + ' 页'
            : text + '，第 ' + selected + ' 页');
          return item;
        };
        if (current > 1) pager.append(pageButton('上一页', current - 1));
        const pages = [...new Set([1, current - 1, current, current + 1, last])]
          .filter(number => number >= 1 && number <= last).sort((a, b) => a - b);
        let previous = 0;
        for (const number of pages) {
          if (previous && number > previous + 1) pager.append(node('span', '…'));
          const item = pageButton(String(number), number);
          if (number === current) {
            item.setAttribute('aria-current', 'page');
            active = item;
          }
          pager.append(item);
          previous = number;
        }
        if (current < last) pager.append(pageButton('下一页', current + 1));
        listHost.append(pager);
      }
      listHost.append(node('div', undefined, 'phase-detail'));
      if (focus) (active || heading).focus();
    }

    async function fetchPage(filter, requested) {
      const id = ++request;
      const offsetFor = number => (number - 1) * data.page_size;
      groupStatus.textContent = '正在读取名单…';
      listHost.setAttribute('aria-busy', 'true');
      try {
        let page = await read('groups', {...filter, offset: offsetFor(requested)});
        if (id !== request || !results.isConnected) return;
        const last = Math.max(1, Math.ceil(page.total / page.page_size));
        if (requested > last) page = await read('groups', {...filter, offset: offsetFor(last)});
        if (id !== request || !results.isConnected) return;
        group = filter;
        showPage(page, true);
      } catch (error) {
        if (id === request && results.isConnected) groupStatus.textContent = '名单读取失败。' + error.message;
      } finally {
        if (id === request) listHost.removeAttribute('aria-busy');
      }
    }

    const groups = data.groups.map(({tier, stage, customer_type, count: total}) => {
      const names = [tier, stage, customer_type].map(label);
      const open = button(count(total), () => fetchPage({tier, stage, customer_type}, 1), 'fs-btn phase-group-count');
      open.setAttribute('aria-label', names.join('、') + '，查看 ' + count(total) + ' 人名单');
      return [tierChip(tier), stageChip(stage), label(customer_type), open];
    });
    content.replaceChildren(table(['价值档', '阶段', '新老客', '人数'], groups, '分组名单'), results);
    showPage(data);
  }
  async function customer(id, target = content.querySelector('.phase-detail'), purpose = '', sources = []) {
    target.dataset.customer = id;
    const active = sequence;
    try {
      const data = await read('customer', sources.length ? {id, sources: sources.join(',')} : {id});
      if (active !== sequence || !target.isConnected || target.dataset.customer !== id) return;
      const row = data.customer;
      const refresh = () => customer(id, target, purpose, sources);
      target.replaceChildren(node('h3', row.email || row.customer_id),
        table(['事件时间', '阶段', '配置', '状态'], data.timeline.map(e =>
          [shortCell(e.at), shortCell(label(e.stage)), 'v' + e.config_version, shortCell(e.status)])),
        table(['记录时间', '操作人', '联系渠道', '跟进记录'], data.contacts.map(e =>
          [shortCell(e.at), shortCell(e.actor), e.channel ? label(e.channel) : '—', e.notes || e.reason || label(e.event)])));
      if (row.email && data.viewer && !row.email_conflict) {
        target.append(button('登记全渠道拒收', event => {
          if (confirm('客户已明确要求停止联系？登记后将从邮件、WhatsApp 和 Mamba 活动名单中排除。')) {
            write(event.currentTarget, 'stop_contact', {customer_id: id, expected_email: row.email, sources}, () => {
              get('phase-outreach-rows').replaceChildren();
              target.replaceChildren(node('p', '已登记全渠道拒收，请弃用旧名单。'));
            });
          }
        }));
      }
      if (row.email && data.viewer && purpose !== 'contact' && !data.whatsapp_followup) {
        const options = data.manual_coupons || [];
        target.append(manualGrantForm(row, options, data.viewer));
        if (purpose === 'grant' && !options.length) target.append(node('p', '此客户暂无符合条件的手动发券模板。', 'hint'));
      }
      if (purpose === 'grant') {
        target.scrollIntoView({block: 'nearest'});
        return;
      }
      const c = data.case;
      const sourceFields = sources.length ? {sources} : {};
      if (c?.case_id) {
        const form = node('form', undefined, 'phase-form');
        const owner = control(form, '负责人账号', 'owner', 'text', c.owner);
        owner.maxLength = 64;
        formRun(form, '改派', submit => write(submit, 'owner',
          {request_id: requestId(), customer_id: id, expected: c.owner, value: owner.value.trim() || null, ...sourceFields},
          refresh));
        target.append(form);
        const follow = node('form', undefined, 'phase-form');
        const notes = control(follow, '跟进备注', 'notes', 'text', '');
        notes.maxLength = 1000;
        const reason = control(follow, '跟进原因', 'reason', 'text', '');
        reason.maxLength = 100;
        const nextReview = control(follow, '下次复核日', 'next_review_day', 'date', '');
        const touched = control(follow, '已联系客户', 'contacted', 'checkbox', purpose === 'contact');
        const channel = control(follow, '联系渠道', 'channel', 'text', data.whatsapp_followup ? 'whatsapp' : 'other',
          [['whatsapp', 'WhatsApp'], ['email', 'Email'], ['other', '其他']]);
        const time = control(follow, '实际联系时间（北京时间）', 'contacted_at', 'datetime-local', '');
        const toggle = () => { channel.disabled = time.disabled = !touched.checked; };
        toggle();
        touched.addEventListener('change', toggle);
        formRun(follow, purpose === 'contact' ? '确认记录已联系' : '保存跟进', submit => write(submit, 'feedback', {
          request_id: requestId(), customer_id: id, case_id: c.case_id, ...sourceFields,
          ...(notes.value.trim() ? {notes: notes.value.trim()} : {}),
          ...(reason.value.trim() ? {reason: reason.value.trim()} : {}),
          ...(nextReview.value ? {next_review_day: nextReview.value} : {}),
          event: touched.checked ? 'contacted' : 'feedback',
          ...(touched.checked ? {contacted_at: time.value ? time.value + ':00+08:00' : new Date().toISOString(),
            channel: channel.value} : {})
        }, async () => {
          if (target.id === 'phase-outreach-detail' && touched.checked) {
            get('phase-outreach-rows').replaceChildren();
            outreachStatus.textContent = '已记录联系。请重新查看名单。';
          }
          const summary = await backgroundTask('zone', {});
          if (active === sequence) updateTodo(summary);
          await refresh();
        }));
        target.append(follow, button('领取给我', event => write(event.currentTarget, 'feedback', {
          request_id: requestId(), customer_id: id, case_id: c.case_id, event: 'claim', ...sourceFields
        }, refresh)));
        if (c.owner === data.viewer) {
          const close = node('details');
          close.append(node('summary', '结案'));
          const finish = node('form', undefined, 'phase-form');
          const closeReason = control(finish, '结案原因', 'reason', 'text', '');
          closeReason.required = true;
          closeReason.maxLength = 100;
          formRun(finish, '确认结案', submit => write(submit, 'feedback', {
            request_id: requestId(), customer_id: id, case_id: c.case_id, event: 'close',
            reason: closeReason.value.trim(), ...sourceFields
          }, refresh));
          close.append(finish);
          target.append(close);
        }
      } else if (row.email_conflict) {
        target.append(node('p', '多个客户记录共用同一邮箱，身份待核。', 'phase-alert'));
      } else if (c?.status === 'pending_identity' || (c?.status === 'unlinked' && (Number(row.amount_usd) >= 500 || sources.length || data.whatsapp_followup))) {
        if (c.status === 'pending_identity') target.append(node('p', '案件归属待核，联系证据缺失。', 'phase-alert'));
        const form = node('form', undefined, 'phase-form');
        const choices = data.matching_cases.length ? data.matching_cases.map(value => [value, value]) : [['', '为已核邮箱新建案件']];
        const selection = control(form, '按已核邮箱选择案件', 'case', 'text', choices[0][0], choices);
        formRun(form, c.status === 'unlinked' ? '开启跟进' : '确认案件归属', submit => write(submit, 'case', {
          request_id: requestId(), customer_id: id, case_id: selection.value || null, ...sourceFields
        }, refresh));
        target.append(form);
      }
      const tier = node('form', undefined, 'phase-form');
      const value = control(tier, '名单展示档位', 'tier', 'text', data.display_tier || '',
        [['', '使用系统档位'], ['high', '高'], ['ultra', '超高']]);
      formRun(tier, '保存展示档位', submit => write(submit, 'tier', {
        request_id: requestId(), customer_id: id, expected: data.display_tier, value: value.value || null, ...sourceFields
      }, refresh));
      target.append(tier);
      target.scrollIntoView({block: 'nearest'});
    } catch (error) {
      status.textContent = '客户详情读取失败。' + error.message;
    }
  }
  function manualGrantForm(row, options, viewer) {
    const slot = node('div');
    const form = node('form', undefined, 'phase-form');
    const feedback = node('p');
    feedback.setAttribute('role', 'status');
    const key = 'fs-maintenance-manual:' + viewer + ':' + row.customer_id;
    let previous = grantRequests.get(key);
    try { previous ||= JSON.parse(sessionStorage.getItem(key)); } catch { /* in-page recovery */ }
    function remember(request) {
      if (request) grantRequests.set(key, request);
      else grantRequests.delete(key);
      try {
        if (request) sessionStorage.setItem(key, JSON.stringify(request));
        else sessionStorage.removeItem(key);
      } catch { /* in-page recovery */ }
      previous = request;
    }
    const recover = button('核对上次发券', async () => submitGrant(previous, true));
    recover.hidden = !previous;
    const select = options.length ? control(form, '维护券', 'manual_coupon', 'text', String(options[0].id),
      options.map(offer => [String(offer.id), (offer.title || '券 ' + offer.id) + '（' + couponText(offer.coupon) + '）'])) : null;
    if (select) formRun(form, '发券', () => {
      if (busy.size || previous) return;
      const offer = options.find(item => String(item.id) === select.value);
      const dialog = get('phase-grant-dialog');
      get('phase-grant-copy').textContent = row.email + '，' + (offer.title || '券 ' + offer.id)
        + '（' + couponText(offer.coupon) + '）';
      dialog.returnValue = '';
      dialog.onclose = () => {
        if (dialog.returnValue === 'grant') submitGrant({
          customer_id: row.customer_id, coupon_id: offer.id,
          template_revision: offer.template_revision, request_id: requestId()
        });
        get('phase-grant-copy').textContent = '';
      };
      dialog.showModal();
    });
    const controls = [...form.elements];
    for (const item of controls) item.disabled = Boolean(previous);
    async function submitGrant(request, recoverFirst = false) {
      if (!request || busy.size) return;
      busy.add(recover);
      remember(request);
      for (const item of [...controls, recover]) item.disabled = true;
      feedback.textContent = '正在核对发券请求…';
      try {
        let result = recoverFirst ? await post('manual_grant_receipt', {request_id: request.request_id}) : null;
        if (!result || result.status === 'missing' || result.state === 'manual_confirmed') {
          result = await post('manual_grant', request, {signal: AbortSignal.timeout(180000)});
        }
        if (result.state !== 'manual_confirmed') remember(null);
        feedback.textContent = result.state === 'manual_confirmed' ? '复核数据暂不可用，可通过原请求继续核对。'
          : [label(result.state), result.reason && label(result.reason), result.batch].filter(Boolean).join(' · ');
        if (result.batch) {
          get('phase-outreach-rows').replaceChildren();
          outreachStatus.textContent = '发券状态已更新。请重新查看名单。';
        }
      } catch (error) {
        if (error.httpStatus && error.httpStatus < 500) remember(null);
        feedback.textContent = previous ? '结果待核，请核对上次发券。' : '无法提交发券，请刷新客户详情再试。';
      } finally {
        busy.delete(recover);
        recover.disabled = false;
        recover.hidden = !previous;
        for (const item of controls) item.disabled = Boolean(previous);
      }
    }
    if (select || previous) slot.append(form, recover, feedback);
    return slot;
  }
  function reviewDecisionForm(row) {
    const form = node('form', undefined, 'phase-form');
    const reason = control(form, '处理理由', 'reason', 'text', '');
    reason.required = true;
    reason.maxLength = 300;
    for (const [decision, text] of [['ready', '放行'], ['removed', '剔除']]) {
      const submit = node('button', text, decision === 'ready' ? 'fs-btn fs-btn--primary' : 'fs-btn phase-danger');
      submit.type = 'submit';
      submit.value = decision;
      form.append(submit);
    }
    const requests = new Map();
    form.addEventListener('submit', async event => {
      event.preventDefault();
      const text = reason.value.trim();
      if (busy.size || pending || !event.submitter || !text) {
        if (!text) reason.focus();
        return;
      }
      const decision = event.submitter.value;
      const intent = JSON.stringify([decision, text]);
      if (!requests.has(intent)) requests.set(intent, requestId());
      const controls = [...form.elements];
      for (const item of controls) item.disabled = true;
      await write(event.submitter, 'review_decide', {
        id: row.id, decision, reason: text, review_digest: row.result.digest, request_id: requests.get(intent),
      });
      for (const item of controls) item.disabled = false;
    });
    return form;
  }
  function stateChip(text, tone) {
    const chip = node('span', text, 'phase-chip');
    chip.dataset.tone = tone;
    return chip;
  }
  function tierChip(tier) {
    return stateChip(label(tier), {ultra: 'violet', high: 'sky', mid: 'ok'}[tier] || 'neutral');
  }
  function stageChip(stage) {
    return stateChip(label(stage), {recent: 'ok', silent: 'amber', lost: 'danger', long_lost: 'danger'}[stage] || 'neutral');
  }
  function pageQueue(data) {
    const current = view();
    const showActions = current !== 'delivery';
    const rows = data.items.map(row => {
      const evidence = node('div');
      if (row.review?.manual_coupon_notice) evidence.append(node('div', row.review.manual_coupon_notice));
      const reasons = new Set([...(row.review?.reasons || []), ...(row.review?.notices || [])].map(label));
      if (row.result?.decision && row.result.reason) reasons.add(label(row.result.reason));
      else if (row.result?.reason && !row.result.evidence) reasons.add(label(row.result.reason));
      if (row.result?.error_code) reasons.add(row.result.error_code);
      if (row.result?.identity_conflicts?.length) {
        reasons.add('回执身份冲突（' + row.result.identity_conflicts.join('、') + '）');
      }
      if (reasons.size) evidence.append(node('div', [...reasons].join('、')));
      const actions = node('div', undefined, 'phase-actions');
      if (current === 'review' && row.state === 'needs_decision') actions.append(reviewDecisionForm(row));
      if (current === 'manual') {
        const form = node('form', undefined, 'phase-form');
        const nextState = control(form, 'Admin 核对结果', 'state', 'text', 'issued',
          [['issued', '已发放'], ['rejected', '已拒绝'], ['manually_closed', '已人工结清']]);
        const proof = control(form, '核对依据', 'evidence', 'text', '');
        proof.required = true;
        proof.maxLength = 300;
        formRun(form, '登记结果', submit => write(submit, 'result',
          {id: row.id, batch: row.batch, state: nextState.value, evidence: proof.value}));
        actions.append(form);
      }
      const display = row.display || {};
      const state = node('div', undefined, 'phase-queue-state');
      const receiptState = display.state || row.state;
      state.append(stateChip(label(receiptState), {issued: 'ok', confirmed: 'ok', pending_register: 'amber',
        ready: 'amber', unknown: 'danger', failed: 'danger'}[receiptState] || 'neutral'));
      if (row.identity_status === 'pending_identity') {
        state.append(node('span', label(row.identity_status), 'phase-chip phase-chip-alert'));
        if (row.identity_reason) evidence.prepend(node('div', label(row.identity_status) + '：' + label(row.identity_reason)));
        if (current === 'review' && row.identity_checked_at) {
          const shown = new Date(row.identity_checked_at).toLocaleString('zh-CN',
            {timeZone: 'Asia/Shanghai', hour12: false});
          const checked = node('time', '检查时间 ' + shown + '（北京时间）');
          checked.dateTime = row.identity_checked_at;
          evidence.append(checked);
        }
      }
      const decision = [display.decision && label(display.decision), ...(display.reasons || []).map(label)].filter(Boolean).join(' · ');
      const receipt = node('div');
      if (row.batch) receipt.append(node('div', '原批次 ' + row.batch));
      if (row.job_id) receipt.append(node('div', '原任务 ' + row.job_id));
      if (display.receipt?.state) receipt.append(node('div', '登记回执 ' + label(display.receipt.state)));
      const timestamp = t => new Date(t).toLocaleString('zh-CN', {timeZone:'Asia/Shanghai', hour12:false});
      if (display.receipt?.at) receipt.append(node('div', '回执时间 ' + timestamp(display.receipt.at)));
      if (row.job_id) {
        const checked = node('div', display.checked_at ? '上次有留档的对账 ' + timestamp(display.checked_at) : '暂无留档的对账时间');
        const lookup = button('查验原任务', async () => {
          lookup.disabled = true;
          try {
            const result = await read('job_receipt', {id: row.id});
            checked.textContent = '本次查验 ' + timestamp(result.checked_at) + ' · ' + label(result.state)
              + (result.error_code ? ' · ' + result.error_code : '');
          } catch (error) {
            checked.textContent = '本次查验失败 · ' + error.message;
          } finally {
            lookup.disabled = false;
          }
        });
        receipt.append(checked, lookup);
      }
      const source = node('div', row.source === 'manual' ? label('manual_coupon') : '规则 ' + row.rule_id);
      if (row.source === 'manual' && row.actor) source.append(node('small', row.actor, 'hint'));
      const preview = [...evidence.children].map(item => item.textContent).join(' · ');
      return [row.email, source, state, rowExcerpt(decision || '尚无审核记录'), display.review_day || '—',
        rowExcerpt(preview, evidence), receiptDisclosure('原任务与批次', receipt), ...(showActions ? [actions] : [])];
    });
    const listing = table(['收件邮箱', '发券来源', '当前状态', '最近审核决定及原因', '最早重审日',
      '复核依据', '详情', ...(showActions ? ['操作'] : [])], rows, undefined, true, 'phase-queue-table');
    if (current === 'delivery') {
      const filters = node('div', undefined, 'phase-form zone-modes');
      const source = control(filters, '发券来源', 'source', 'text', deliverySource,
        [['', '全部'], ['rule', '规则发券'], ['manual', '手动发券']]);
      source.onchange = () => { deliverySource = source.value; offset = 0; load(); };
      content.replaceChildren(filters, listing);
    } else content.replaceChildren(listing);
  }
  function ruleForm(rule = {}) {
    const form = node('form', undefined, 'phase-form');
    const ident = control(form, '规则 ID', 'id', 'text', rule.id || '');
    ident.required = true;
    ident.readOnly = Boolean(rule.id);
    ident.maxLength = 128;
    const mid = rule.tier === 'mid';
    const tier = control(form, '价值档', 'tier', 'text', rule.tier || 'high',
      mid ? [['mid', label('mid')]] : [['high', '高'], ['ultra', '超高']]);
    const stage = control(form, '阶段', 'stage', 'text', rule.stage || 'silent',
      mid ? [[rule.stage, label(rule.stage)]] : [['silent', '沉默'], ['lost', '流失'], ['long_lost', '长期流失']]);
    const type = !mid && control(form, '新老客条件', 'type', 'text', rule.customer_type || '',
      [['', '不限'], ['new', '新客'], ['old', '老客']]);
    const priority = control(form, '优先级', 'priority', 'number', rule.priority ?? 100);
    const quota = control(form, '每日额度', 'daily_quota', 'number', rule.daily_quota ?? 1);
    const coupon = control(form, '定向券 ID', 'coupon_id', 'number', rule.coupon_id || '');
    const owner = !mid && control(form, '规则分配账号', 'owner', 'text', rule.owner || '');
    const alert = !mid && control(form, '待跟进预警', 'alert', 'checkbox', rule.alert || false);
    const enabled = control(form, '启用规则', 'enabled', 'checkbox', rule.enabled || false);
    priority.min = '0';
    quota.min = '1';
    coupon.min = '1';
    if (mid) coupon.required = true;
    else owner.maxLength = 64;
    formRun(form, '保存规则', submit => write(submit, 'rule', {
      id: ident.value.trim(), expected_version: rule.version ?? 0, tier: tier.value, stage: stage.value,
      customer_type: type?.value || null, priority: Number(priority.value), daily_quota: Number(quota.value),
      coupon_id: coupon.value ? Number(coupon.value) : null, owner: owner ? owner.value.trim() || null : null,
      alert: Boolean(alert && alert.checked), enabled: enabled.checked
    }));
    return form;
  }
  function pageRules(data) {
    status.textContent = data.dispatch_enabled ? '派发器运行已启用' : '派发器尚未启用';
    const list = data.items.map(rule => {
      const card = node('details', undefined, 'phase-rule');
      card.append(node('summary', rule.id + ' · ' + label(rule.tier) + '/' + label(rule.stage)
        + (rule.enabled ? ' · 启用' : ' · 停用')), ruleForm(rule));
      if (rule.tier === 'mid') return card;
      const auto = button(rule.auto_enabled ? '关闭 72 小时自动确认' : '开启 72 小时自动确认', event => {
        if (rule.auto_enabled || window.confirm('开启后，到期时仍待发的条目将自动确认。确认开启？')) {
          write(event.currentTarget, 'auto', {id: rule.id, enabled: !rule.auto_enabled});
        }
      });
      card.append(auto);
      return card;
    });
    const create = node('details', undefined, 'phase-rule');
    create.append(node('summary', '新建维护规则'), ruleForm());
    const section = board('维护规则', '展开规则查看或编辑匹配人群、发券模板、日额度及负责人。');
    const midRules = [['mid-lost', 'lost', '6% off，无减免上限，7 天'], ['mid-long-lost', 'long_lost', '7% off，无减免上限，14 天']];
    const missing = midRules.filter(([id]) => !data.items.some(row => row.id === id)).map(([id, stage, terms]) => {
      const card = node('details', undefined, 'phase-rule');
      card.append(node('summary', '配置 mid ' + label(stage)), node('p', terms, 'hint'),
        ruleForm({id, stage, tier: 'mid', daily_quota: 300}));
      return card;
    });
    section.append(...list, create, ...missing);
    content.replaceChildren(section);
  }
  function pageConfig(data) {
    const form = node('form', undefined, 'phase-form');
    const ticks = ['沉默起始天数', '流失起始天数', '长期流失起始天数'].map((text, index) =>
      control(form, text, 'day' + index, 'number', data.stages[index]));
    const high = control(form, '高价值门槛（USD）', 'high', 'number', data.tiers.high);
    const ultra = control(form, '超高价值门槛（USD）', 'ultra', 'number', data.tiers.ultra);
    for (const item of [...ticks, high, ultra]) {
      item.required = true;
      item.min = '1';
    }
    high.step = ultra.step = '.01';
    formRun(form, '保存门槛', submit => write(submit, 'config', {
      expected_version: data.version, stages: ticks.map(x => Number(x.value)), high: high.value, ultra: ultra.value
    }));
    status.textContent = '配置 v' + data.version + '，下一次完整日更新时生效。';
    content.replaceChildren(form);
  }
  function pageEffect(data) {
    const form = node('div', undefined, 'phase-form');
    const days = control(form, '观察窗口', 'days', 'text', String(windowDays),
      [['7', '7 天'], ['30', '30 天'], ['60', '60 天']]);
    days.addEventListener('change', () => { windowDays = Number(days.value); load(); });
    const percent = n => n == null ? '待核' : (n * 100).toFixed(1) + '%';
    status.textContent = data.status === 'waiting' ? '等待读取规则效果' :
      (data.season || '') + ' · ' + (data.season_note || '') + (data.status === 'partial' ? ' · 用券记录暂不可用' : '');
    content.replaceChildren(form, table(['规则', '成熟触发条目', '触发回购率', '成熟发放条目', '发放回购率',
      '归属回购订单', '用券', '用券并付款', '基准回购率', 'UNKNOWN', '顺延'], data.items.map(row =>
      [label(row.rule_id), row.trigger_events, percent(row.trigger_rate), row.issued_events, percent(row.issued_rate),
        row.issued_orders, row.coupon_uses, row.coupon_paid_uses, percent(row.baseline?.rate), row.unknown, row.deferred])));
  }
  const validNumber = value => (typeof value === 'number' || (typeof value === 'string' && value.trim())) &&
    Number.isFinite(Number(value));
  const compactAmount = value => amount(value).replace(/\.00$/, '');
  function shanghaiTime(value) {
    const milliseconds = Date.parse(value);
    return Number.isFinite(milliseconds) ? dateFormat.format(milliseconds) : '—';
  }
  function couponTerms(coupon, formatAmount = amount) {
    const mode = validNumber(coupon?.mode_type) ? Number(coupon.mode_type) : null;
    const value = Number(coupon?.reduce);
    let discount;
    if (validNumber(coupon?.reduce) && value >= 0) {
      if (mode === 1) discount = formatAmount(value);
      if (mode === 2 && value <= 100) discount = numberFormat.format(100 - value) + '%';
    }
    const max = Number(coupon?.max_reduce);
    const cap = mode === 1 && discount ? '最多减 ' + discount
      : validNumber(coupon?.max_reduce) && max > 0 ? '最多减 ' + formatAmount(max)
      : validNumber(coupon?.max_reduce) && max === 0 ? '无封顶金额' : null;
    const date = raw => typeof raw === 'string' && raw
      ? shanghaiTime(raw.replace(' ', 'T') + (/([+-]\d\d:\d\d|Z)$/i.test(raw) ? '' : '+08:00')) : '—';
    const timeEffect = validNumber(coupon?.time_effect) ? Number(coupon.time_effect) : null;
    const days = validNumber(coupon?.days) ? Number(coupon.days) : null;
    let validity;
    if (timeEffect === 2 && Number.isInteger(days) && days > 0) {
      validity = count(days) + ' 天有效';
    } else if (timeEffect === 1) {
      const start = date(coupon.start_time);
      const end = date(coupon.end_time);
      if (end !== '—') validity = (start === '—' ? '有效期至 ' : '有效期 ' + start + ' 至 ') + end + '（北京时间）';
    }
    return {mode, discount, cap, validity};
  }
  function couponDetails(coupon, ruleId) {
    const host = node('div');
    const {mode, discount, cap, validity} = couponTerms(coupon);
    host.className = discount ? 'phase-offer' : 'phase-offer phase-offer-missing';
    host.title = '规则 ' + ruleId;
    host.append(node('strong', discount ? (mode === 1 ? '立减 ' + discount : discount + ' OFF') : '折扣待核'),
      node('span', (cap || '封顶金额待核') + '，' + (validity || '有效期待核')));
    return host;
  }
  function matrixCoupon(coupon) {
    const {mode, discount, cap, validity} = couponTerms(coupon, compactAmount);
    if (discount && cap && validity) {
      return {headline: mode === 1 ? '立减 ' + discount : discount + ' OFF', detail: cap + '，' + validity};
    }
    return null;
  }
  async function readMatrixCoupons(rules, readyResult) {
    const coupons = new Map();
    const missing = [];
    for (const rule of rules) {
      if (!rule.enabled || !rule.coupon_id) continue;
      const summary = matrixCoupon(rule.template);
      if (summary) coupons.set(rule, summary);
      else if (Number.isInteger(rule.version)) missing.push(rule);
    }
    if (!missing.length) return coupons;

    const ready = readyResult ? readyResult.value : await readReady().catch(() => null);
    for (const row of ready?.items ?? []) {
      const rule = missing.find(rule => rule.id === row.rule_id && rule.version === row.rule_version);
      if (!rule || coupons.has(rule)) continue;
      const summary = matrixCoupon(row.coupon);
      if (summary) coupons.set(rule, summary);
    }
    return coupons;
  }
  function updateCountdown(row, clock, at = Date.now()) {
    const remaining = Date.parse(row.ready_at) + 72 * 60 * 60 * 1000 - at;
    const minutes = Math.ceil(remaining / 60000);
    clock.textContent = !Number.isFinite(minutes) ? '到期时间待核' : remaining <= 0 ? '已到期 · 待处理'
      : '剩 ' + Math.floor(minutes / 60) + ' 小时 ' + minutes % 60 + ' 分';
  }
  async function readReady() {
    const items = new Map();
    let pageOffset = 0;
    let viewer;
    while (pageOffset !== null) {
      const data = await read('ready', {offset: pageOffset});
      viewer ??= data.viewer;
      if (data.viewer !== viewer) throw Error('maintenance_decision_actor');
      for (const row of data.items) items.set(row.id, row);
      const following = data.next_offset ?? null;
      if (following !== null && (!Number.isInteger(following) || following <= pageOffset)) {
        throw Error('maintenance_queue_pagination');
      }
      pageOffset = following;
    }
    return {items: [...items.values()], viewer};
  }
  function verifyDecision(receipt, ids) {
    if (!Array.isArray(receipt?.changed) || !Number.isInteger(receipt.skipped) || receipt.skipped < 0 ||
        new Set(receipt.changed).size !== receipt.changed.length ||
        !receipt.changed.every(id => ids.includes(id)) || receipt.changed.length + receipt.skipped !== ids.length) {
      throw Error('maintenance_decision_receipt');
    }
    return receipt;
  }
  function pendingDecision(viewer) {
    if (!viewer) return null;
    if (unresolvedDecisions.has(viewer)) return unresolvedDecisions.get(viewer);
    try {
      const stored = JSON.parse(sessionStorage.getItem('fs-phase-pending:' + viewer));
      return stored?.viewer === viewer && Array.isArray(stored.ids) && stored.request_id ? stored : null;
    } catch {
      return null;
    }
  }
  function storeDecision(viewer, request) {
    if (request) unresolvedDecisions.set(viewer, request);
    else unresolvedDecisions.delete(viewer);
    try {
      const key = 'fs-phase-pending:' + viewer;
      if (request) sessionStorage.setItem(key, JSON.stringify(request));
      else sessionStorage.removeItem(key);
    } catch {
      // The in-page receipt lookup remains available when storage is disabled.
    }
  }
  async function recoverDecision(event) {
    const request = pendingDecision(decisionViewer);
    if (!request || bulkPending || busy.size) return;
    const control = event.currentTarget;
    bulkPending = control.disabled = true;
    try {
      const value = await post('decision_receipt', {request_id: request.request_id, viewer: request.viewer});
      const receipt = verifyDecision(value.status === 'unknown' ? await post('decide', request) : value.receipt, request.ids);
      storeDecision(request.viewer, null);
      showDecisionRecovery(decisionViewer);
      await load();
      status.textContent = '上次请求已核对，处理 ' + count(receipt.changed.length) + ' 条，跳过 ' + count(receipt.skipped) + ' 条。';
    } catch {
      status.textContent = '上次请求的结果仍待核对。';
    } finally {
      bulkPending = control.disabled = false;
    }
  }
  function showDecisionRecovery(viewer) {
    decisionViewer = viewer;
    get('phase-decision-recovery').hidden = !pendingDecision(viewer);
  }
  async function decideSelected(ids, decision, setDisabled, viewer) {
    if (!ids.length || !viewer || decisionViewer !== viewer || bulkPending || busy.size) return;
    if (pendingDecision(viewer)) {
      status.textContent = '请先核对上次请求。';
      get('phase-decision-recovery').focus();
      return;
    }
    bulkPending = true;
    setDisabled();
    get('phase-refresh').disabled = true;
    status.textContent = '正在处理所选条目…';
    let changed = 0;
    let skipped = 0;
    let request;
    try {
      for (let start = 0; start < ids.length; start += 100) {
        const batch = ids.slice(start, start + 100);
        request = {ids: batch, decision, request_id: requestId(), viewer};
        storeDecision(viewer, request);
        const receipt = verifyDecision(await post('decide', request), batch);
        storeDecision(viewer, null);
        changed += receipt.changed.length;
        skipped += receipt.skipped;
      }
      if (!get('phase-panel').hidden) {
        await load();
        const result = '已' + (decision === 'removed' ? '剔除' : '确认') + ' ' + count(changed) + ' 条' +
          (skipped ? '，' + count(skipped) + ' 条状态已变更' : '') + '。';
        status.textContent = [result, status.textContent].filter(Boolean).join(' ');
      }
    } catch (error) {
      if (error.httpStatus && error.httpStatus < 500) storeDecision(viewer, null);
      showDecisionRecovery(decisionViewer);
      if (!get('phase-panel').hidden) {
        await load();
        status.textContent = '已核到 ' + count(changed) + ' 条。' + (pendingDecision(viewer)
          ? '请先核对上次请求，其余批次已停止提交。' : '该批未接受，其余批次已停止提交。');
      }
    } finally {
      bulkPending = false;
      get('phase-refresh').disabled = false;
    }
  }
  function bandName(band) {
    return label(band.tier) + '价值 × ' + label(band.stage);
  }
  function couponText(offer) {
    const terms = couponTerms(offer);
    const discount = terms.discount && (terms.mode === 1 ? '立减 ' + terms.discount : terms.discount + ' OFF');
    return [discount || '折扣待核', terms.cap || '封顶金额待核', terms.validity || '有效期待核'].join('，');
  }
  function setupDispatchedList() {
    const form = get('phase-dispatched-form');
    const dayInput = get('phase-dispatched-day');
    const preview = get('phase-dispatched-preview');
    const download = get('phase-dispatched-export');
    const feedback = get('phase-dispatched-status');
    const results = get('phase-dispatched-results');
    const displayHeaders = ['派发时间（北京时间）', '价值档', '优惠券', '优惠', '有效期'];
    const receiptHeaders = ['原批次', '原任务号', '账本条目'];
    const headers = ['邮箱', '派发状态', '登记状态', ...displayHeaders, ...receiptHeaders];
    let revision = 0;

    function clear() {
      revision++;
      preview.disabled = download.disabled = false;
      feedback.textContent = '';
      results.replaceChildren();
    }
    function refreshToday() {
      const parts = dateFormat.formatToParts(Date.now());
      const field = type => parts.find(part => part.type === type).value;
      const today = [field('year'), field('month'), field('day')].join('-');
      if (dayInput.value === dayInput.max && dayInput.max !== today) {
        dayInput.value = today;
        clear();
      }
      dayInput.max = today;
    }
    refreshToday();
    dayInput.addEventListener('focus', refreshToday);
    dayInput.addEventListener('input', clear);
    document.addEventListener('fs-tracking-private-clear', clear);

    form.addEventListener('submit', async event => {
      event.preventDefault();
      if (preview.disabled) return;
      const day = dayInput.value;
      const active = ++revision;
      preview.disabled = download.disabled = true;
      feedback.textContent = '正在读取已派发名单…';
      results.replaceChildren();
      try {
        const data = await post('dispatched', {day});
        if (active !== revision || document.hidden || get('app').hidden || get('phase-panel').hidden) return;
        if (data.day !== day) throw Error('maintenance_dispatch_day');
        const rows = data.items.map(row => {
          const {mode, discount, cap, validity} = couponTerms(row.coupon);
          const offer = discount ? (mode === 1 ? '立减 ' + discount : discount + ' OFF') : '优惠待核';
          const issued = row.state === 'issued';
          const title = row.coupon_title || (row.coupon_id ? '券 ID ' + row.coupon_id : '券名待核');
          return [row.email, issued ? '已发放' : '已派送', issued ? '已登记' : '待登记',
            row.dispatch_at, label(row.tier), title,
            [offer, mode === 2 ? cap : null].filter(Boolean).join('，'), validity || '有效期待核',
            row.batch, row.job_id, row.id];
        });
        if (!rows.length) {
          feedback.textContent = day + ' 暂无已派发记录。';
          return;
        }
        const previewRows = rows.map(([email, dispatched, registration, date, tier, title, offer, validity, ...references]) => {
          const recipient = node('div');
          recipient.append(node('div', email), node('span', dispatched + '，' + registration, 'phase-chip'));
          const receipt = node('div');
          for (const [index, value] of references.entries()) {
            if (value) receipt.append(node('div', receiptHeaders[index] + ' ' + value));
          }
          return [recipient, shortCell(date), shortCell(tier), title, offer, shortCell(validity),
            receiptDisclosure('派发详情', receipt)];
        });
        results.replaceChildren(table(['邮箱与状态', ...displayHeaders, '详情'], previewRows,
          day + ' 已派发客户名单', true));
        if (event.submitter === download) {
          window.fsTrackingDownloadCsv(headers, rows, 'FC27-已派发-' + day + '.csv');
          feedback.textContent = '已导出 ' + day + ' 的 ' + count(rows.length) + ' 条记录。';
        } else {
          feedback.textContent = day + ' 共 ' + count(rows.length) + ' 条已派发记录。';
        }
      } catch {
        if (active === revision) feedback.textContent = '暂时无法读取已派发名单，请稍后重试。';
      } finally {
        if (active === revision) preview.disabled = download.disabled = false;
      }
    });
  }
  function confirmRecommendations(bands, disable, viewer) {
    const ids = bands.flatMap(band => band.items.map(row => row.id));
    if (!ids.length || bulkPending || busy.size) return;
    const dialog = get('phase-confirm-dialog');
    const offers = get('phase-confirm-offers');
    offers.replaceChildren();
    dialog.returnValue = '';
    for (const band of bands) {
      const terms = new Map();
      for (const row of band.items) {
        const text = couponText(row.coupon);
        terms.set(text, (terms.get(text) || 0) + 1);
      }
      if (!terms.size) continue;
      const item = node('li');
      item.append(node('strong', bandName(band) + '，' + count(band.items.length) + ' 人'));
      for (const [text, quantity] of terms) item.append(node('p', count(quantity) + ' 人，' + text, 'hint'));
      offers.append(item);
    }
    dialog.onclose = () => {
      const confirmed = dialog.returnValue === 'confirm';
      dialog.returnValue = '';
      if (confirmed && !document.hidden && !get('app').hidden) decideSelected(ids, 'confirmed', disable, viewer);
    };
    dialog.showModal();
  }
  function removeSelection(ids, disable, viewer) {
    const dialog = get('phase-remove-dialog');
    dialog.returnValue = '';
    get('phase-remove-copy').textContent = count(ids.length) + ' 条将标为已剔除，操作无法撤回。';
    dialog.onclose = () => {
      const confirmed = dialog.returnValue === 'remove';
      dialog.returnValue = '';
      if (confirmed && !document.hidden && !get('app').hidden) decideSelected(ids, 'removed', disable, viewer);
    };
    dialog.showModal();
  }
  const phoneLabels = {no_consent: '未授权', conflict: '号码待核', needs_review: '号码需核', unavailable: '号码未取到'};
  const couponLabels = {confirmed: '已到账', pending_register: '待注册', none: '无', unknown: '结果不明'};
  function couponStatus(row) {
    const validity = {expired: '已过期', not_started: '未生效', unverified: '有效期待核'}[row.coupon_validity];
    return [couponLabels[row.coupon_status], validity].filter(Boolean).join('，');
  }
  function whatsappToday(value) {
    const target = get('phase-whatsapp-today');
    if (!target || !value) return;
    const exceeded = value.count > value.limit;
    target.textContent = '今日 WhatsApp 已联系 ' + count(value.count) + ' / ' + count(value.limit)
      + (exceeded ? '，已超过每日联系上限' : '');
    target.classList.toggle('phase-alert', exceeded);
    const compact = get('zone-whatsapp');
    if (compact) {
      compact.textContent = target.textContent.replace('今日 ', '');
      compact.classList.toggle('phase-alert', exceeded);
      const pill = compact.closest('button');
      pill.dataset.tone = exceeded ? 'danger' : pill.dataset.pending === 'true' ? 'amber' : 'neutral';
    }
  }
  function localTime(row) {
    return row.local_time ? (row.local_time_approximate ? '约 ' : '') + row.local_time.replace('T', ' ') : '';
  }
  function copyContact(text, success) {
    return async () => {
      try {
        await navigator.clipboard.writeText(text);
        if (!outreach.hidden) outreachStatus.textContent = success;
      } catch {
        if (!outreach.hidden) outreachStatus.textContent = '无法访问剪贴板，请选中文字手动复制。';
      }
    };
  }
  function renderOutreach(items) {
    const detail = get('phase-outreach-detail');
    const list = items.map((row, index) => {
      const phone = node('div', undefined, 'zone-phone');
      const number = node('div', undefined, 'zone-button-group');
      number.append(node('span', row.phone || phoneLabels[row.phone_status] || '—'));
      if (row.phone) {
        const copy = button('', copyContact(row.phone, '已复制号码。'), 'fs-btn zone-copy-number');
        copy.setAttribute('aria-label', '复制号码');
        copy.title = '复制号码';
        number.append(copy);
      }
      phone.append(number);
      if (row.phone_status === 'needs_review' && row.phone) phone.append(node('small', phoneLabels.needs_review, 'hint'));
      const location = [row.country, localTime(row)].filter(Boolean).join(' · ');
      if (location) phone.append(node('small', location, 'hint'));
      const message = node('div');
      const actions = node('div', undefined, 'zone-button-group');
      const verified = row.channel === 'whatsapp' && /^\+[1-9][0-9]{6,14}$/.test(row.phone || '');
      const unavailable = row.channel === 'unavailable';
      const hasCopy = Boolean(row.body && row.body !== '暂无文案');
      const story = node('div', undefined, 'zone-message');
      story.id = 'outreach-message-' + index;
      story.hidden = true;
      const show = button('查看文案', () => toggleMessage(story.hidden));
      show.setAttribute('aria-controls', story.id);
      show.setAttribute('aria-expanded', 'false');
      function toggleMessage(open) {
        story.hidden = !open;
        show.textContent = open ? '收起文案' : '查看文案';
        show.setAttribute('aria-expanded', String(open));
      }
      const directLabel = verified ? '打开 WhatsApp' : '查看 Email 文案';
      if (verified && !row.wait_for_coupon && hasCopy) {
        const link = node('a', directLabel, 'fs-btn fs-btn--primary');
        link.href = 'https://wa.me/' + row.phone.slice(1) + '?text=' + encodeURIComponent(row.body);
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        actions.append(link);
      } else if (!unavailable) {
        const open = button(directLabel, () => {
          toggleMessage(true);
          show.focus();
        });
        open.disabled = row.wait_for_coupon || !hasCopy;
        actions.append(open);
      }
      if (unavailable) message.textContent = label(row.channel);
      else if (row.wait_for_coupon) message.textContent = '等待发券回执';
      else if (hasCopy) {
        if (row.subject) story.append(node('strong', row.subject));
        story.append(node('p', row.body));
        const controls = node('div', undefined, 'zone-button-group');
        controls.append(show, button('复制文案', copyContact(
          [row.subject, row.body].filter(Boolean).join('\n\n'), '已复制文案。')));
        message.append(controls, story);
      } else message.textContent = '暂无文案';
      const sources = row.sources || [];
      const contact = button('记录已联系', () => customer(row.customer_id, detail, 'contact', sources));
      const grant = button('发券', () => customer(row.customer_id, detail, 'grant', sources));
      grant.disabled = row.wait_for_coupon || row.manual_eligible === false;
      actions.append(contact);
      if (!row.expires_at) actions.append(grant);
      const person = node('div');
      person.append(button(row.email, () => customer(row.customer_id, detail, '', sources), 'zone-person'),
        node('small', [label(row.tier), label(row.stage), label(row.customer_type)].join(' / '), 'hint'),
        ...sources.map(source => node('small', sourceLabels[source], 'phase-chip')));
      if (row.owner) person.append(node('small', '负责人 ' + row.owner, 'hint'));
      if (row.last_contact_date) person.append(node('small', '上次联系 ' + row.last_contact_date, 'hint'));
      const coupon = couponStatus(row) + (row.expires_at ? ' · 到期 ' + shanghaiTime(row.expires_at) : '');
      const strategy = node('div', undefined, 'zone-outreach-strategy');
      strategy.append(rowExcerpt(row.strategy_zh), message);
      actions.classList.add('zone-outreach-actions');
      if (!unavailable) phone.append(node('small', '推荐 ' + label(row.channel), 'hint'));
      return [person, amount(row.amount_usd), outreachMailStatus(row.email_auto),
        coupon ? node('span', coupon, 'phase-chip') : '—', phone, strategy, actions];
    });
    delete detail.dataset.customer;
    detail.replaceChildren();
    get('phase-outreach-rows').replaceChildren(...(list.length ? [
      table(['客户', 'FC27 累计消费', '自动邮件动态', '券状态', '号码与当地时间', '召回策略与文案',
        '触达操作'], list, '人工触达名单', true, 'zone-outreach-table')
    ] : []));
  }
  function outreachMailStatus(mail) {
    const box = node('div', undefined, 'zone-mail-status');
    const [title, tone] = {
      sent: ['原券通知已发', 'info'], not_sent: ['未发', 'neutral'], sent_unopened: ['已发未开', 'warn'],
      opened: ['已打开', 'info'], clicked: ['已点击', 'ok'], unsubscribed: ['邮箱已退订', 'danger'],
      bounced: ['邮件退信', 'warn'], complained: ['邮件投诉', 'danger'], blacklisted: ['Mamba 黑名单', 'danger']
    }[mail?.status] || ['状态待核', 'neutral'];
    const badge = node('span', title, 'phase-chip');
    badge.dataset.tone = tone;
    box.append(badge);
    if (mail?.priority_reason) {
      const note = mail.priority_reason === 'unopened_48h' ? '满 48 小时未打开' : '发券邮件满 72 小时未下单';
      box.append(node('small', note, 'zone-priority-reason'));
    }
    if (mail?.sent_at) {
      const time = node('time', shanghaiTime(mail.sent_at), 'hint');
      time.dateTime = mail.sent_at;
      box.append(time);
    }
    return box;
  }
  async function exportOutreach(control, download = true) {
    control.disabled = true;
    const active = sequence;
    const request = download ? null : ++outreachRequest;
    const current = () => active === sequence && (download || request === outreachRequest);
    const feedback = outreachStatus;
    if (!download) {
      outreach.hidden = false;
      outreach.setAttribute('aria-busy', 'true');
      renderOutreach([]);
    }
    feedback.textContent = '正在核对人工触达名单…';
    try {
      const filters = outreachQuery();
      const data = await backgroundTask(download ? 'outreach_export' : 'outreach_list', {
        limit: outreachLimit === 'all' ? 'all' : Number(outreachLimit),
        ...filters
      }, current);
      if (!data || !current() || document.hidden || get('app').hidden || get('phase-panel').hidden) return;
      if (!data.email_auto_available) {
        feedback.textContent = '暂时无法读取自动邮件状态，请稍后重试。';
        return;
      }
      const headers = ['档位', '阶段', '新老客', '档内排名', '推荐分', '理由', '邮箱', 'FC27 累计消费 USD',
        '购买日数', '距末单天数', '末单时间（北京时间）', '拟发券', '状态', '负责人', '上次联系日', '来源',
        '手机号（E.164 或待核）', '号码状态', '国家', '客户当地时间', '推荐渠道', '召回策略', '邮件标题', '文案', '券状态', '原券预计到期（北京时间）'];
      if (!download) {
        renderOutreach(data.items);
        feedback.textContent = data.items.length ? '共 ' + count(data.items.length) + ' 人。' : '暂无符合条件的客户。';
        return;
      }
      const sources = {recommendation: '规则推荐', stock: '存量重点', decision: '需你判断', granted: '原发券回执'};
      const rows = data.items.map(row => [label(row.tier), label(row.stage), label(row.customer_type), row.rank,
        row.score, row.reason, row.email, row.amount_usd, row.purchase_days, row.days_since_last_paid,
        shanghaiTime(row.last_paid_at), couponText(row.coupon), row.state === 'stock' ? '尚未入队' : label(row.state),
        row.owner, row.last_contact_date, (row.sources || []).map(source => sourceLabels[source]).join(' / ') || sources[row.source],
        row.phone, phoneLabels[row.phone_status] || '已核',
        row.country, localTime(row), label(row.channel), row.strategy_zh,
        row.channel === 'email' && !row.wait_for_coupon ? row.subject : '',
        row.channel === 'unavailable' ? '' : row.wait_for_coupon ? '等待发券回执' : row.body, couponStatus(row), row.expires_at ? shanghaiTime(row.expires_at) : '']);
      window.fsTrackingDownloadCsv(headers, rows, 'FC27-人工触达-' + (data.day || data.week) + '.csv');
      feedback.textContent = '已导出 ' + count(rows.length) + ' 人。';
    } catch {
      if (current()) feedback.textContent = '暂时无法核对人工触达名单，请稍后重试。';
    } finally {
      control.disabled = false;
      if (!download && current()) outreach.setAttribute('aria-busy', 'false');
    }
  }
  function renderRecommendations(data) {
    showDecisionRecovery(data.viewer);
    whatsappToday(data.whatsapp_today);
    const banner = node('a', undefined, 'phase-rec-banner');
    banner.href = '#phase-rec-grid';
    banner.append(node('span', '今天待你确认 ' + count(data.ready_count) + ' 人'),
      node('span', '需你判断 ' + count(data.decision_count) + ' 人', 'phase-chip phase-chip-alert'));
    const panel = board('四档重点推荐', '每档按累计消费、购买日数和流失时间排序。', 'phase-rec-panel');
    const filters = node('div', undefined, 'phase-actions');
    const size = control(filters, '每档显示', 'recommendation-limit', 'text', recommendationLimit,
      [['5', '前 5 人'], ['10', '前 10 人'], ['all', '全部']]);
    size.onchange = () => {
      recommendationLimit = size.value;
      load();
    };
    const shown = data.bands.reduce((total, band) => total + band.items.length, 0);
    const disable = () => {
      for (const item of panel.querySelectorAll('button, select')) item.disabled = true;
    };
    const confirm = button('一键确认四档 ' + count(shown) + ' 人',
      () => confirmRecommendations(data.bands, disable, data.viewer), 'fs-btn fs-btn--primary');
    confirm.disabled = !shown;
    filters.append(confirm);
    if (data.coupon_verification === 'unavailable') {
      panel.append(node('p', '暂时无法核对近期发券记录，四档确认已暂停。', 'phase-alert'));
    }
    const grid = node('div', undefined, 'phase-rec-grid');
    grid.id = 'phase-rec-grid';
    grid.tabIndex = -1;
    for (const band of data.bands) {
      const card = node('article', undefined, 'phase-rec-card');
      const head = node('header', undefined, 'phase-rec-card-head');
      const chips = node('div', undefined, 'phase-chips');
      chips.append(node('span', label(band.stage), 'phase-chip phase-rec-' + band.stage),
        node('span', '维护池 ' + count(band.pool_count) + ' 人', 'phase-chip'),
        node('span', '需你判断 ' + count(band.decision_count) + ' 人', 'phase-chip'));
      const main = node('p', undefined, 'phase-rec-count');
      main.append(node('strong', count(band.ready_count)), node('span', '人待确认', 'hint'));
      head.append(node('h4', bandName(band)), main, chips);
      for (const rule of band.rules) {
        const offer = node('div', undefined, 'phase-rec-rule');
        offer.append(node('span', label(rule.customer_type), 'phase-chip'),
          couponDetails(rule.coupon, rule.rule_id),
          node('span', '今日配额 ' + count(rule.used) + '/' + count(rule.limit), 'phase-chip'));
        head.append(offer);
      }
      if (!band.rules.length) head.append(node('p', '暂无启用的发券规则。', 'hint'));
      const rows = node('ul', undefined, 'phase-rec-rows');
      for (const row of band.items) {
        const person = node('li', undefined, 'phase-rec-person');
        const identity = node('div');
        identity.append(node('strong', row.email, 'phase-rec-email'), node('span', amount(row.amount_usd), 'phase-rec-spend'));
        if (row.unknown_amount_orders) {
          identity.append(node('span', count(row.unknown_amount_orders) + ' 笔金额待核', 'phase-chip phase-chip-alert'));
        }
        const reason = node('p', row.reason, 'hint');
        const offer = couponDetails(row.coupon, row.rule_id);
        const remove = button('剔除', () => removeSelection([row.id], disable, data.viewer), 'fs-btn phase-danger');
        remove.setAttribute('aria-label', '剔除 ' + row.email);
        person.append(identity, reason, offer, remove);
        rows.append(person);
      }
      const footer = node('footer');
      const action = button('确认本档 ' + count(band.items.length) + ' 人',
        () => confirmRecommendations([band], disable, data.viewer), 'fs-btn fs-btn--primary');
      action.disabled = !band.items.length;
      footer.append(action);
      card.append(head, band.items.length ? rows : node('p',
        band.ready_count == null ? '本档待确认人数待核。' : '本档暂无符合条件的待确认客户。', 'hint'), footer);
      grid.append(card);
    }
    const review = board('需你判断', '核对订单和复核原因后，再决定是否放行。', 'phase-rec-review');
    if (!data.decisions.length) review.append(node('p', '暂无需要人工判断的条目。', 'hint'));
    for (const row of data.decisions) {
      const item = node('article', undefined, 'phase-rec-decision');
      const chips = node('div', undefined, 'phase-chips');
      for (const reason of row.result.reasons) chips.append(node('span', label(reason), 'phase-chip phase-chip-alert'));
      const orders = node('div', undefined, 'phase-actions');
      for (const key of row.order_keys) {
        if (key.startsWith('admin:266:')) window.fsTrackingOrderReview(orders, key.slice('admin:266:'.length));
      }
      item.append(node('h4', row.email, 'phase-rec-email'), node('p', bandName(row), 'hint'), chips, orders,
        reviewDecisionForm(row));
      review.append(item);
    }
    panel.append(filters, grid);
    recommendations.replaceChildren(banner, panel, review);
  }
  function pageReady(data) {
    showDecisionRecovery(data.viewer);
    const rows = data.items;
    const selected = new Set();
    const section = board('待发区', '在当前筛选范围内勾选客户。确认后进入发放前重验，剔除为终态。', 'phase-ready');
    const filters = node('div', undefined, 'phase-form');
    const tier = control(filters, '待发价值档', 'tier', 'text', queueFilter.tier,
      [['', '全部'], ...tiers.map(item => [item, label(item) + '价值'])]);
    const stage = control(filters, '待发阶段', 'stage', 'text', queueFilter.stage,
      [['', '全部'], ...[...new Set(rows.map(row => row.stage).filter(Boolean))].map(item => [item, label(item)])]);
    if (queueFilter.stage && !stage.value) {
      stage.add(new Option(label(queueFilter.stage), queueFilter.stage));
      stage.value = queueFilter.stage;
    }
    const actions = node('div', undefined, 'phase-actions');
    const selector = node('label', undefined);
    const selectAll = node('input');
    selectAll.type = 'checkbox';
    selector.append(selectAll, '全选当前筛选');
    const confirm = button('确认所选', () => decideSelected([...selected], 'confirmed', disable, data.viewer), 'fs-btn fs-btn--primary');
    const remove = button('剔除所选', () => removeSelection([...selected], disable, data.viewer), 'fs-btn phase-danger');
    actions.append(selector, confirm, remove);
    const counter = node('p', undefined, 'hint');
    counter.setAttribute('role', 'status');
    const listing = node('div');
    let boxes = [];
    let countdowns = [];
    function syncSelection() {
      selectAll.disabled = !boxes.length;
      selectAll.checked = boxes.length > 0 && selected.size === boxes.length;
      selectAll.indeterminate = selected.size > 0 && selected.size < boxes.length;
      confirm.disabled = remove.disabled = !selected.size;
      counter.textContent = '符合筛选 ' + count(boxes.length) + ' 条，已选 ' + count(selected.size) + ' 条';
    }
    function disable() {
      for (const control of [confirm, remove, selectAll, tier, stage, ...boxes.map(([, checkbox]) => checkbox)]) {
        control.disabled = true;
      }
    }
    function updateClocks() {
      const now = Date.now();
      for (const [row, clock] of countdowns) updateCountdown(row, clock, now);
    }
    function renderList() {
      selected.clear();
      boxes = [];
      countdowns = [];
      const filtered = rows.filter(row => (!tier.value || row.tier === tier.value) && (!stage.value || row.stage === stage.value));
      scrollHint.hidden = !filtered.length;
      listing.replaceChildren(filtered.length ? table(
        ['选择与客户邮箱', '价值档', '触发阶段', 'FC27 累计消费', '复核结论', '拟发优惠券', '进入待发区及倒计时'],
        filtered.map(row => {
          const customer = node('label', undefined);
          const checkbox = node('input');
          checkbox.type = 'checkbox';
          checkbox.setAttribute('aria-label', '选择 ' + (row.email || row.id));
          customer.append(checkbox, row.email || '邮箱待核');
          boxes.push([row, checkbox]);
          checkbox.onchange = () => {
            if (checkbox.checked) selected.add(row.id);
            else selected.delete(row.id);
            syncSelection();
          };
          const evidence = node('div');
          const review = row.review;
          evidence.append(node('strong', row.result?.evidence ? '已人工放行' :
            review?.decision === 'pass' ? '复核通过' : '复核结论待核'));
          for (const notice of review?.notices || []) evidence.append(node('small', label(notice), 'hint'));
          if (review?.manual_coupon_notice) evidence.append(node('small', review.manual_coupon_notice, 'hint'));
          if (row.identity_status === 'pending_identity') {
            evidence.append(node('small', '身份待核 · ' + label(row.identity_reason), 'phase-alert'));
          }
          const timing = node('div');
          const date = node('time', shanghaiTime(row.ready_at));
          if (row.ready_at) date.dateTime = row.ready_at;
          const clock = node('small');
          countdowns.push([row, clock]);
          timing.append(date, clock);
          const spend = amount(row.amount_usd) + (row.unknown_amount_orders ? ' · 含 ' + count(row.unknown_amount_orders) + ' 笔金额未知' : '');
          return [customer, tierChip(row.tier), stageChip(row.stage), spend,
            evidence, couponDetails(row.coupon, row.rule_id), timing];
        }), '待发区客户名单', true) : node('p', rows.length ? '当前筛选暂无条目。' : '暂无条目。复核通过的客户将出现在这里。', 'hint'));
      syncSelection();
      updateClocks();
    }
    tier.onchange = stage.onchange = () => {
      queueFilter.tier = tier.value;
      queueFilter.stage = stage.value;
      renderList();
    };
    selectAll.onchange = () => {
      selected.clear();
      for (const [row, checkbox] of boxes) {
        checkbox.checked = selectAll.checked;
        if (checkbox.checked) selected.add(row.id);
      }
      syncSelection();
    };
    const scrollHint = node('p', '向右滚动可查看复核、优惠券和倒计时。', 'hint phase-scroll-hint');
    section.append(filters, actions, counter, scrollHint, listing);
    content.replaceChildren(section);
    renderList();
    if (rows.length) readyTimer = setInterval(() => {
      if (get('phase-panel').hidden) clearInterval(readyTimer);
      else updateClocks();
    }, 15000);
  }
  const sourceLabels = {uk_us: '英美单笔 ≥ $300', global_preferred: '全国家优选'};
  function sourcePicker(host) {
    const fields = node('fieldset', undefined, 'zone-sources');
    fields.append(node('legend', '名单来源'));
    for (const [name, title] of Object.entries(sourceLabels)) control(fields, title, name, 'checkbox', false);
    host.append(fields);
    return () => [...fields.querySelectorAll('input:checked')].map(input => input.name);
  }
  let outreachQuery, loadOutreach, selectOutreachFilter;
  function setupOutreach() {
    const host = get('phase-outreach-filters');
    const filters = [
      control(host, '渠道', 'channel', 'text', '', [['', '全部'], ['whatsapp', 'WhatsApp'], ['email', 'Email']]),
      control(host, '档位', 'tier', 'text', '', [['', '全部'], ['ultra', '超高'], ['high', '高'], ['mid', '中档'], ['unverified', '未入阶段池']]),
      control(host, '阶段', 'stage', 'text', '', [['', '全部'], ...stages.slice(1, 4).map(stage => [stage, label(stage)])]),
      control(host, '券状态', 'coupon_status', 'text', '', [['', '全部'], ...Object.entries(couponLabels)]),
    ];
    const size = control(host, '每档取回', 'outreach_limit', 'text', outreachLimit,
      [['10', '前 10 人'], ['20', '前 20 人'], ['all', '全部']]);
    size.onchange = () => { outreachLimit = size.value; };
    const sources = sourcePicker(host);
    const quick = get('phase-outreach-quick');
    quick.before(node('p', '今日 WhatsApp 跟进按北京时间每天最多 20 人，优先超高档、原券快到期的客户。发券邮件受理满 72 小时未下单，只提醒同一张券。客户拒收请点邮箱登记全渠道拒收。', 'hint'));
    selectOutreachFilter = value => {
      outreachFilter = value;
      for (const control of quick.querySelectorAll('button')) {
        control.setAttribute('aria-pressed', String(control.dataset.filter === value));
      }
    };
    for (const [value, title] of [['whatsapp_72h', '今日 WhatsApp 跟进'], ['', '全部待联系'], ['priority', '邮件未打开'], ['clicked', '邮件已点击']]) {
      const choice = button(title, event => {
        selectOutreachFilter(value);
        exportOutreach(event.currentTarget, false);
      });
      choice.dataset.filter = value;
      choice.setAttribute('aria-pressed', String(value === outreachFilter));
      quick.append(choice);
    }
    outreachQuery = () => {
      const fields = Object.fromEntries(filters.filter(input => input.value).map(input => [input.name, input.value]));
      if (outreachFilter) fields.email_auto_filter = outreachFilter;
      const selected = sources();
      if (selected.length) fields.sources = selected;
      return fields;
    };
    host.onchange = () => {
      sequence++;
      outreach.removeAttribute('aria-busy');
      renderOutreach([]);
      outreachStatus.textContent = '筛选已更新，请查看名单。';
    };
    const refresh = button('查看人工触达名单', event => exportOutreach(event.currentTarget, false), 'fs-btn fs-btn--primary');
    loadOutreach = () => exportOutreach(refresh, false);
    host.append(refresh,
      button('导出 CSV', event => exportOutreach(event.currentTarget)));
  }
  function updateTodo(data) {
    for (const [id, value] of [['zone-ready', data.ready], ['zone-contact', data.pending], ['zone-manual', data.manual]]) {
      const number = get(id);
      number.textContent = count(value);
      const pill = number.closest('button');
      if (id === 'zone-contact') pill.dataset.pending = String(value > 0);
      pill.dataset.tone = value > 0 ? 'amber' : 'neutral';
    }
    whatsappToday(data.whatsapp_today);
  }
  function searchCustomers(host, purpose = '') {
    const form = node('form', undefined, 'phase-form zone-search');
    const query = control(form, '客户查询', 'query', 'search', '');
    query.placeholder = '精确邮箱或客户 ID';
    query.maxLength = 180;
    query.required = purpose === 'grant';
    const sources = purpose ? () => [] : sourcePicker(form);
    const results = node('div');
    const detail = node('div', undefined, 'phase-detail');
    formRun(form, purpose ? '查找发券客户' : '查询', async submit => {
      const active = sequence;
      submit.disabled = true;
      detail.replaceChildren();
      results.replaceChildren(node('p', '正在查询…', 'hint'));
      try {
        const scopes = sources();
        const data = await backgroundTask('customer_search', {query: query.value.trim(), sources: scopes});
        if (active !== sequence) return;
        if (purpose && data.items.length === 1) await customer(data.items[0].customer_id, detail, purpose);
        results.replaceChildren(node('p', data.total ? '匹配 ' + count(data.total) + ' 人，最多显示 20 人。' : '未找到符合条件的客户。', 'hint'),
          ...data.items.map(row => button(row.email || row.customer_id,
            () => customer(row.customer_id, detail, purpose, scopes))));
      } catch (error) {
        if (active === sequence) results.replaceChildren(node('p', '客户查询失败。' + error.message, 'phase-alert'));
      } finally { submit.disabled = false; }
    });
    host.replaceChildren(form, results, detail);
  }
  function showTemplates(rules) {
    const panel = board('模板与文案预览', '券条款取自已启用规则保存的模板。');
    panel.append(table(['规则', '券模板', '条款'], rules.items.filter(rule => rule.coupon_id).map(rule =>
      [rule.id, String(rule.coupon_id), couponDetails(rule.template, rule.id)])));
    const form = node('form', undefined, 'phase-form');
    control(form, '档位', 'tier', 'text', 'high', tiers.map(tier => [tier, label(tier)]));
    control(form, '阶段', 'stage', 'text', 'silent', stages.slice(1, 4).map(stage => [stage, label(stage)]));
    control(form, '渠道', 'channel', 'text', 'whatsapp', [['whatsapp', 'WhatsApp'], ['email', 'Email']]);
    control(form, '券状态', 'coupon', 'text', 'none', [['none', '无券'], ['granted', '已派券']]);
    const result = node('div');
    result.setAttribute('role', 'status');
    formRun(form, '预览文案', async submit => {
      submit.disabled = true;
      try {
        const data = await post('outreach_template_preview', Object.fromEntries(new FormData(form)));
        result.replaceChildren(node('p', data.strategy_zh), node('p', data.subject),
          node('pre', data.body, 'zone-message'));
      } catch (error) { result.textContent = '文案暂不可用。' + error.message; }
      finally { submit.disabled = false; }
    });
    panel.append(form, result);
    content.replaceChildren(panel);
  }
  const percent = value => value == null ? '—' : (100 * value).toFixed(1) + '%';
  const metricState = row => row.missing ? '数据待齐' : row.observing ? '观察中' : '—';
  const ratio = (value, numerator, denominator, missing = '—') =>
    value == null ? missing : percent(value) + '（' + count(numerator) + '/' + count(denominator) + '）';
  function effectTrend(weeks, metric) {
    const ns = 'http://www.w3.org/2000/svg';
    const element = (name, attrs, value) => {
      const item = document.createElementNS(ns, name);
      for (const [key, data] of Object.entries(attrs)) item.setAttribute(key, data);
      if (value !== undefined) item.textContent = value;
      return item;
    };
    const graph = element('svg', {viewBox: '0 0 640 172', class: 'zone-chart', role: 'img',
      'aria-label': '按联系周趋势，逐周分母与覆盖状态见下表'});
    const values = weeks.map(week => week[metric] == null ? null : Number(week[metric]));
    const reference = weeks.map(week => metric === 'return_rate' ? week.baseline.rate : null);
    const top = Math.max(...values, ...reference, metric === 'paid_usd' ? 1 : .1);
    const x = i => 58 + i * 548 / Math.max(1, weeks.length - 1);
    const y = value => 130 - value * 108 / top;
    for (const fraction of [0, .5, 1]) {
      const tick = y(fraction * top);
      graph.append(element('line', {x1: 57, y1: tick, x2: 611, y2: tick, class: 'zone-chart-grid'}),
        element('text', {x: 50, y: tick + 4, 'text-anchor': 'end'},
          metric === 'paid_usd' ? amount(fraction * top) : percent(fraction * top)));
    }
    for (const [series, css] of [[values, 'main'], [reference, 'reference']]) {
      for (const [i, value] of series.entries()) {
        if (i > 0 && value != null && series[i - 1] != null) graph.append(element('line', {
          x1: x(i - 1), y1: y(series[i - 1]), x2: x(i), y2: y(value), class: 'zone-chart-' + css,
        }));
        if (value != null || css === 'main') {
          const point = element('circle', {cx: x(i), cy: value == null ? y(0) : y(value), r: 4,
            class: 'zone-chart-' + css + (value == null ? ' zone-chart-open' : '')});
          point.append(element('title', {}, weeks[i].week + ' / ' + (value == null ? metricState(weeks[i]) :
            metric === 'paid_usd' ? amount(value) : percent(value))));
          graph.append(point);
        }
      }
    }
    weeks.forEach((week, i) => graph.append(element('text', {x: x(i), y: 154, 'text-anchor': 'middle'}, week.week.slice(5))));
    return graph;
  }
  const circuitReasons = {
    circuit_open: '邮件通道已熔断，请查看近 7 天回执。',
    circuit_bounce: '退信触发熔断，请查看近 7 天回执。',
    circuit_complaint: '投诉触发熔断，请查看近 7 天回执。',
    circuit_unavailable: '回执无法读取，自动邮件已熔断。'
  };
  const circuitStopped = config => config?.enabled === false && config.actor === 'mamba-circuit' &&
    Object.hasOwn(circuitReasons, config.reason);

  function pendingRecovery(config) {
    const names = circuitStopped(config) ? ['券到账通知'] : [];
    for (const [kind, [title]] of Object.entries(reminderKinds)) {
      if (circuitStopped(config?.reminders?.[kind])) names.push(title);
    }
    return names.join('、');
  }

  function confirmRecovery(config, enabled, title) {
    return !enabled || !circuitStopped(config) || window.confirm('确认恢复「' + title + '」自动发送？');
  }

  const alertLabels = {configured: '已配置', unconfigured: '未配置', failed: '最近一次发送失败'};
  const alertStatus = config => config?.alerts_status ?? (config?.alerts_configured ? 'configured' : 'unconfigured');
  const mailRate = (metrics, status) => metrics?.accepted
    ? mailRateFormat.format((metrics[status] || 0) / metrics.accepted) : '—';

  function showHealth(config, receipts, sync) {
    const list = get('zone-health');
    const item = (title, state, tone, detail, action, navigate) => {
      const row = node('li');
      row.dataset.tone = tone;
      row.append(node('strong', title), node('span', state, 'zone-health-state'));
      if (detail) row.append(node('small', detail));
      if (tone === 'alert') row.append(button(action, navigate));
      return row;
    };
    const circuit = pendingRecovery(config);
    const mailIssue = circuit || !config || !receipts?.available;
    const mail = item('自动邮件', circuit ? '熔断' : mailIssue ? '回执待核' : config.enabled ? '正常' : '未启用',
      mailIssue ? 'alert' : config.enabled ? 'ok' : 'neutral',
      [circuit && '熔断待恢复：' + circuit, receipts?.available && '近 7 天退信率 ' + mailRate(receipts.recent, 'bounce') +
        ' / 投诉率 ' + mailRate(receipts.recent, 'spam_complaint')].filter(Boolean).join('。'),
      '查看邮件回执', () => selectZone('email', 'email', true));
    const syncIssue = !sync || sync.health === 'anomaly';
    const syncState = !sync ? '读取失败' : syncIssue ? '同步异常' :
      !sync.enabled ? '仅模拟' : sync.health === 'ready' ? '正常' : '等待首轮';
    const mamba = item('Mamba 周同步', syncState, syncIssue ? 'alert' : sync.health === 'ready' ? 'ok' : 'neutral',
      sync?.last_success_at ? '上次成功 ' + shanghaiTime(sync.last_success_at) : '',
      '查看同步历史', () => selectZone('settings', 'mamba_sync', true));
    const alertState = alertStatus(config);
    const alerts = item('钉钉告警', config ? alertLabels[alertState] : '读取失败',
      !config || alertState === 'failed' ? 'alert' : alertState === 'configured' ? 'ok' : 'neutral', '', '查看告警配置',
      () => selectZone('email', 'email', true));
    list.replaceChildren(mail, mamba, alerts);
    list.hidden = false;
  }

  const contactChannels = [['whatsapp', 'WhatsApp（人工）'], ['email_auto', '自动邮件'], ['email', '人工邮件'],
    ['email_history', '人工邮件（未接入系统记录）']];
  const contactNames = Object.fromEntries(contactChannels);
  const mailStages = [['accepted', '受理', '封'], ['delivered', '送达', '封'], ['opened', '打开', '人'],
    ['clicked', '点击', '人'], ['coupon_paid', '用券付款', '张券']];

  function onlyMidMail(data) {
    return data.coupon_paid_excluded_mid > 0 && data.coupon_paid_excluded_mid === data.counts.accepted;
  }

  function emailFunnelChart(data, compact) {
    const steps = node('ol', undefined, 'zone-mail-funnel' + (compact ? ' zone-mail-funnel-compact' : ''));
    const maximum = Math.max(1, ...mailStages.map(([key]) => data.counts[key]));
    for (const [key, label, unit] of mailStages) {
      const value = data.counts[key];
      const partial = key === 'coupon_paid' && data.coupon_paid_missing;
      const text = key === 'coupon_paid' && onlyMidMail(data) ? '未纳入' :
        partial ? (value ? '≥ ' + count(value) + ' ' + unit : '待核') : count(value) + ' ' + unit;
      const step = node('li');
      step.dataset.step = key;
      const bar = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      bar.setAttribute('viewBox', '0 0 100 100');
      bar.setAttribute('preserveAspectRatio', 'none');
      bar.setAttribute('aria-hidden', 'true');
      const scale = value / maximum * 100;
      for (const [name, width, height, y] of [['track', 100, 100, 0],
        ['vertical', 100, scale, 100 - scale], ['horizontal', scale, 100, 0]]) {
        const rectangle = document.createElementNS(bar.namespaceURI, 'rect');
        for (const [attr, val] of Object.entries({width, height, y})) rectangle.setAttribute(attr, val);
        rectangle.classList.add('zone-mail-bar-' + name);
        bar.append(rectangle);
      }
      step.append(node('span', label), bar, node('strong', text));
      steps.append(step);
    }
    return steps;
  }

  function emailFunnel(data, compact = false) {
    const title = compact ? '自动邮件本周漏斗' : '自动邮件转化漏斗';
    const description = compact ? (data?.week ? data.week + ' 起（北京时间），统计本周受理邮件截至当前的进度。' : '') :
      (data ? '受理后 ' + data.days + ' 天已满窗邮件。' : '');
    const panel = board(title, description, 'zone-email-funnel');
    panel.setAttribute('aria-label', title);
    if (!data || data.status === 'unavailable') {
      panel.append(node('p', '邮件回执证据缺口，自动邮件统计待核。', 'hint'));
      return panel;
    }
    if (data.email_receipts_missing) {
      panel.append(node('p', '邮件回执证据缺口，显示上次缓存统计（' +
        shanghaiTime(data.email_receipts_as_of) + '，北京时间）。中档邮件回执待核。', 'hint'));
    }
    const layout = node('div', undefined, compact ? 'zone-email-funnel-compact' : 'zone-email-funnel-layout');
    layout.append(emailFunnelChart(data, compact));
    if (compact) {
      panel.append(layout, button('查看完整漏斗', () => focusEffectChannel('email_auto')));
    } else {
      const side = node('aside', undefined, 'zone-funnel-side');
      const {pending_register: pending, registered} = data.counts;
      const registration = node('section', undefined, 'zone-funnel-stat');
      registration.append(node('h4', '待注册 → 已注册'), node('strong', count(registered) + ' / ' + count(pending)),
        node('p', pending ? '待注册邮件中已到账 ' + percent(registered / pending) : '该范围内没有待注册邮件', 'hint'));
      side.append(registration);
      if (!onlyMidMail(data)) {
        const followup = node('section', undefined, 'zone-funnel-stat');
        followup.append(node('h4', '邮件后补打'), node('strong', count(data.email_auto_whatsapp_followup)),
          node('p', '同一末购周期内，邮件后有人工 WhatsApp 登记的客户。', 'hint'));
        side.append(followup);
      }
      layout.append(side);
      panel.append(layout);
      if (data.by_mode) {
        const labels = {maintenance_coupon: '券到账通知', maintenance_reminder_register: '待注册提醒',
          maintenance_reminder_expiry: '券到期提醒'};
        panel.append(table(['邮件类型', '受理', '送达', '打开', '点击', '转注册', '用券付款'],
          Object.entries(data.by_mode).map(([mode, item]) => {
            const stats = item.counts;
            return [labels[mode] || mode, count(stats.accepted), count(stats.delivered), count(stats.opened),
              count(stats.clicked), count(stats.registered), onlyMidMail(item) ? '未纳入' : item.coupon_paid_missing ?
                count(stats.coupon_paid) + '（部分待核）' : count(stats.coupon_paid)];
          }), '分邮件类型的转化', true, 'zone-mail-kind-table'));
      }
    }
    if (data.mid_counts?.accepted) {
      const paymentNote = data.coupon_paid_excluded_mid ? '中档用券付款另见实验追踪。' : '';
      panel.append(node('p', '含中档 ' + count(data.mid_counts.accepted) + ' 封。' + paymentNote, 'hint'));
    }
    if (data.observing && !compact) panel.append(node('p', count(data.observing) + ' 封尚未满窗。', 'hint'));
    if (data.coupon_paid_through && compact) {
      panel.append(node('p', '付款数据截至 ' + shanghaiTime(data.coupon_paid_through) + '（北京时间）', 'hint'));
    }
    if (!compact) panel.append(node('p', '用券付款按每封邮件关联的原券批次统计。同一次用券可能进入多封邮件的观察窗。', 'hint'));
    if (data.coupon_paid_missing) {
      panel.append(node('p', count(data.coupon_paid_missing) + ' 封的用券付款证据待核。', 'hint'));
    }
    return panel;
  }

  function netEffect(rate, profit, size, random = false) {
    const group = random ? '对照组' : '同档参考组';
    const points = rate == null ? '回购率差待核' : rate === 0 ? '回购率与' + group + '持平'
      : '回购率比' + group + (rate > 0 ? '多 ' : '少 ') + Math.abs(rate * 100).toFixed(2) + ' 个百分点';
    const money = profit == null ? '待核' : (Number(profit) > 0 ? '+' : '') + amount(profit);
    return '净效果估计  ' + points + '，人均毛利差 ' + money + '。' + group + ' ' + count(size) + ' 人。' +
      (random ? '' : '非随机，仅供参考。') + (size < 30 ? '样本还少，仅供参考。' : '');
  }
  function contactNet(row) {
    const rate = row.return_rate == null || row.baseline.rate == null ? null : row.return_rate - row.baseline.rate;
    return netEffect(rate, row.gross_usd_per_member_difference, row.baseline.eligible);
  }
  function realizedCards(row, people, description) {
    const metrics = node('div', undefined, 'zone-grid zone-effect-kpis');
    for (const [title, text, note, tone] of [
      ['维护后下单人数', people ? count(row.returned) : '—', description + ' ' + count(people) + ' 人', 'brand'],
      ['实付金额', amount(row.paid_usd), count(row.orders) + ' 笔有效订单', 'ok'],
      [row.missing_cost_orders ? '已核毛利' : '订单毛利', amount(row.gross_usd),
        row.missing_cost_orders ? count(row.missing_cost_orders) + ' 单成本待核' : '同单实付减采购成本', 'violet'],
      ['回购率', people ? percent(row.returned / people) : '—', '下单人数 ÷ ' + description + '人数', 'sky']
    ]) {
      const card = node('div', undefined, 'phase-kpi');
      card.dataset.tone = tone;
      card.append(node('span', title), node('strong', text), node('small', note));
      metrics.append(card);
    }
    return metrics;
  }
  function grossLabel(row) {
    return (row?.missing_cost_orders && row.gross_usd != null ? '仅已核 ' : '') + amount(row?.gross_usd);
  }
  function compareContactChannels(data) {
    const section = node('section', undefined, 'zone-channel-comparison');
    section.append(node('h4', '分渠道横比'));
    const cards = node('div', undefined, 'zone-grid zone-channel-grid');
    const channels = new Map((data.channels || []).map(row => [row.channel, row]));
    for (const [channel, title] of contactChannels) {
      const row = channels.get(channel);
      const reach = data.reach?.[channel];
      const card = node('article', undefined, 'zone-channel-card');
      card.dataset.selected = String(effectChannel === channel);
      card.append(node('h5', title));
      const facts = node('dl');
      for (const [name, value] of [
        [channel === 'email_auto' ? '累计受理人数' : channel === 'email_history' ? '审批发券人数' : '累计触达人数', count(reach?.people)],
        ['已覆盖人数', count(row?.measured)],
        ['维护后下单人数', row?.measured ? count(row.returned) : '—'],
        ['订单毛利', grossLabel(row)],
        ['回购率', row ? ratio(row.return_rate, row.returned, row.measured, metricState(row)) : '—'],
        ['用券率', row ? ratio(row.coupon_rate, row.coupon_used, row.coupon_eligible) : '—'],
        ['首次联系后用券付款（人数）', count(row?.coupon_paid)],
        ['回购实付 USD', amount(row?.paid_usd)],
        ['未联系同档参考', percent(row?.baseline.rate)]
      ]) {
        const metric = node('div');
        metric.append(node('dt', name), node('dd', value));
        facts.append(metric);
      }
      card.append(facts);
      if (row) card.append(node('p', contactNet(row), 'hint'));
      card.append(button(channel === 'email_auto' ? '查看邮件漏斗' : '聚焦' + title,
        () => focusEffectChannel(channel)));
      cards.append(card);
    }
    section.append(cards);
    return section;
  }

  function overviewCards(data, effect, funnel) {
    const contacts = board('本周联系用了哪些渠道？', data.week + ' 起，每个渠道分别按客户去重。');
    const contactStats = node('div', undefined, 'zone-overview-metrics');
    for (const [channel, value] of Object.entries(data.contacts || {})) contactStats.append(kpi(label(channel), value, '位客户', {whatsapp: 'ok', email: 'sky', other: 'amber'}[channel]));
    const automatic = funnel?.week === data.week ? funnel.accepted_people : null;
    contactStats.prepend(kpi('自动邮件', automatic, automatic == null ? '回执待核' : '位受理客户', 'brand'));
    contacts.append(contactStats, button('今日 WhatsApp 跟进', () => {
      selectOutreachFilter('whatsapp_72h');
      selectZone('outreach', 'outreach', true);
    }));
    const grants = board('本周发券到哪一步？', data.week + ' 起，按原发券账本。');
    const grantStats = node('div', undefined, 'zone-overview-metrics');
    for (const [state, title, tone] of [['issued', '已到账', 'ok'], ['pending_register', '待注册', 'amber'], ['unknown', '结果待核', 'danger']]) {
      grantStats.append(kpi(title, data.dispatch?.[state] ?? 0, '张券', tone));
    }
    grants.append(grantStats);
    const returned = board('联系后的客户回来了吗？', '累计订单截至 ' + shanghaiTime(effect?.orders_through) + '（北京）。');
    returned.classList.add('zone-return-card');
    returned.dataset.tone = 'violet';
    const row = effect?.summary;
    returned.append(node('p', row && effect.status !== 'waiting' ?
      ratio(row.return_rate, row.returned, row.measured, metricState(row)) : '数据待核', 'zone-return-value'));
    if (effect?.email_receipts_missing) returned.append(node('p', '邮件回执证据缺口。', 'hint'));
    if (row?.measured) returned.append(node('p', '实付 ' + amount(row.paid_usd) + '，毛利 ' + grossLabel(row)),
      node('p', contactNet(row), 'hint'));
    returned.append(button('查看追踪', () => selectZone('effects', 'contact_effect', true)));
    get('zone-overview-cards').replaceChildren(emailFunnel(funnel, true), contacts, grants, returned);
  }
  function showContactEffects(data, funnel) {
    const mature = effectPeriod === 'mature';
    if (mature) data = {...data, ...data.mature_view};
    const row = data.summary;
    const panel = board('联系后，客户回来了吗？',
      (mature ? '仅统计联系后满 ' + data.days + ' 天的完整窗口' : '从首次联系起累计') +
      '，订单截至 ' + shanghaiTime(data.orders_through) + '（北京时间）。', 'zone-contact-report');
    if (data.email_receipts_missing) {
      panel.append(node('p', data.status === 'waiting' ? '邮件回执证据缺口，联系效果待核。' :
        '邮件回执证据缺口，显示上次完整的联系效果。', 'zone-callout'));
      if (data.status === 'waiting') {
        if (effectChannel === 'email_auto') panel.append(emailFunnel(funnel));
        content.replaceChildren(overallCard(data), panel);
        return;
      }
    }
    const focus = effectChannel ? contactNames[effectChannel] || label(effectChannel) : '全部渠道';
    const reach = data.reach?.[effectChannel];
    if (data.reach?.email_history) panel.append(node('p',
      '这批人工邮件因故障中断，业绩从 2026 年 11 月 30 日至 12 月 5 日的原审批发券时间起算，补发邮件只按实际受理回执计数。', 'hint'));
    if (reach) {
      const detail = effectChannel === 'email_auto'
        ? '自动邮件累计受理 ' + count(reach.people) + ' 人，其中券通知 ' + count(reach.coupon_people) +
          ' 人、提醒 ' + count(reach.reminder_people) + ' 人，同一人可能收到两种邮件。中档另见随机试验。'
        : effectChannel === 'email_history' ? '原审批发券 ' + count(reach.people) + ' 人。'
        : focus + '累计触达 ' + count(reach.people) + ' 人。';
      panel.append(node('p', detail, 'hint'));
    }
    const conclusion = row.measured ? focus + '联系后已覆盖 ' + count(row.measured) + ' 人，其中 ' +
      count(row.returned) + ' 人下单，实付 ' + amount(row.paid_usd) + '。' :
      mature ? '暂无完整的满窗样本，可切回截至目前查看已实现结果。' :
        reach ? '当前没有该渠道订单已覆盖的样本。' : '暂无订单快照已覆盖的联系。';
    panel.append(node('p', conclusion, 'zone-callout'), realizedCards(row, row.measured, '已覆盖'),
      node('p', contactNet(row), 'hint'));
    const guide = node('details', undefined, 'phase-guide');
    guide.append(node('summary', '这块怎么读？'), node('p', '各渠道从本渠道在末购周期内首次联系起算。累计触达按各渠道分别去重，同一人可在多个渠道出现，不能相加。自动邮件按受理回执计，含提醒。回购按有效 FC27 订单计算，不限用券。累计统计到订单快照截止，满窗只统计所选天数内的订单。参考组取同档同阶段未联系客户，无法排除人群差异。'),
      node('p', '渠道卡按用券付款人数统计，同一客户可出现在多个渠道。邮件漏斗按邮件对应的原券批次统计。'),
      node('p', '漏斗的受理和送达按封计，打开和点击按客户去重。各步使用实际回执，付款也可直接在商城完成。'));
    if (mature && funnel?.counts?.accepted) {
      guide.append(node('p', '当前范围内，' + count(funnel.counts.accepted) + ' 封已满窗邮件中，有 ' +
        count(funnel.counts.pending_register) + ' 封发给待注册客户，' + count(funnel.counts.registered) + ' 封对应的券已到账。'));
      const automatic = data.channels?.find(row => row.channel === 'email_auto');
      if (automatic && !funnel.coupon_paid_missing && !automatic.coupon_missing) {
        guide.append(node('p', '当前邮件漏斗有 ' + count(funnel.counts.coupon_paid) +
          ' 张券付款，自动邮件渠道卡有 ' + count(automatic.coupon_paid) + ' 位客户用券付款。'));
      }
    }
    panel.append(node('p', '用券率 ' + ratio(row.coupon_rate, row.coupon_used, row.coupon_eligible) +
      ' / 用券并付款 ' + count(row.coupon_paid) + ' 人 / ' + data.days + ' 天内仍在观察 ' + count(row.observing) + ' / 数据待齐 ' + count(row.missing) +
      ' / 用券数据待核 ' + count(row.coupon_missing) + ' / 金额未知 ' + count(row.unknown_amount_orders) + ' 单', 'hint'),
      node('p', '未联系同档参考（非随机） ' + ratio(row.baseline.rate, row.baseline.returned, row.baseline.eligible, '数据待齐')),
      compareContactChannels(data));
    if (effectChannel === 'email_auto') panel.append(emailFunnel(funnel));
    panel.append(guide);
    const columns = [mature ? '成熟样本' : '已覆盖', '下单人数', '回购率', '未联系同档（非随机）', '用券率', '用券并付款', '回购实付 USD', '毛利 USD', '覆盖状态'];
    const stats = item => [count(item.measured), item.measured ? count(item.returned) : '—', ratio(item.return_rate, item.returned, item.measured, metricState(item)),
      ratio(item.baseline.rate, item.baseline.returned, item.baseline.eligible), percent(item.coupon_rate),
      item.coupon_eligible ? count(item.coupon_paid) : '—', amount(item.paid_usd), grossLabel(item),
      [item.observing ? '观察中 ' + count(item.observing) : '', item.missing ? '数据待齐 ' + count(item.missing) : ''].filter(Boolean).join(' / ') || '—'];
    const weekly = board('按联系周追踪', '联系周从北京时间周一开始。');
    if (data.weeks.length) {
      const controls = node('div', undefined, 'phase-form');
      const series = control(controls, '趋势指标', 'metric', 'text', 'return_rate',
        [['return_rate', '回购率'], ['coupon_rate', '用券率'], ['paid_usd', '回购实付 USD']]);
      const chart = node('div');
      const render = () => chart.replaceChildren(effectTrend(data.weeks.slice(-6), series.value));
      series.onchange = render;
      render();
      weekly.append(controls, chart, node('p', '虚线为未联系同档参考（非随机）。空心点表示观察中或数据待齐。', 'hint'));
    }
    weekly.append(table(['联系周', ...columns], data.weeks.map(item => [shortCell(item.week), ...stats(item)])));
    const breakdown = board('渠道与档位明细', '');
    breakdown.append(table(['实际渠道', '档位', ...columns], data.items.map(item =>
      [shortCell(contactNames[item.channel] || label(item.channel)), shortCell(label(item.tier)), ...stats(item)])));
    content.replaceChildren(overallCard(data), panel, weekly, breakdown);
  }
  function overallCard(data) {
    const overall = data.overall;
    const total = board('整体效果', '各渠道允许重复，整体按人去重。订单截至 ' +
      shanghaiTime(data.orders_through) + '（北京时间）。');
    if (overall) {
      total.append(node('h4', '累计维护 ' + count(overall.people) + ' 人'),
        realizedCards(overall, overall.people, '累计维护'),
        node('p', '按首次发券或联系起的有效 FC27 订单统计，含中档发券和待注册，不含中档对照组。此处不随下方筛选变化，成交包含自然回购。', 'hint'));
      if (overall.awaiting || overall.incomplete) total.append(node('p',
        count(overall.awaiting) + ' 人首次维护尚未进入订单快照，' + count(overall.incomplete) + ' 人订单覆盖不全。', 'hint'));
      if (data.email_receipts_missing) total.append(node('p', '邮件回执暂不可用，显示上次完整快照。', 'hint'));
    } else total.append(node('p', '等待整体效果更新。', 'hint'));
    return total;
  }
  let effectChannel = '';
  let effectPeriod = 'realized';
  let effectFields = () => ({days: 14});
  let selectEffectChannel;
  function focusEffectChannel(channel) {
    const choice = selectEffectChannel(channel);
    if (view() === 'contact_effect') {
      choice.focus();
      load();
    } else selectZone('effects', 'contact_effect', true);
  }
  function setupEffects() {
    const form = node('form', undefined, 'phase-form phase-board');
    const period = control(form, '统计方式', 'period', 'text', effectPeriod,
      [['realized', '截至目前'], ['mature', '仅看满窗']]);
    period.onchange = () => load();
    control(form, '满窗与漏斗天数', 'days', 'text', '14', [7, 14, 30].map(days => [String(days), days + ' 天']));
    const tier = control(form, '价值档', 'tier', 'text', '',
      [['', '全部'], ...tiers.map(key => [key, label(key)]), ['mid', '中档（$100–499.99）'], ['unverified', label('unverified')]]);
    const midTier = tier.querySelector('option[value="mid"]');
    midTier.disabled = effectChannel !== 'email_auto';
    control(form, '起始联系周（周一）', 'start_week', 'date', '');
    control(form, '结束联系周（周一）', 'end_week', 'date', '');
    const choices = node('div', undefined, 'phase-actions zone-choices');
    choices.setAttribute('role', 'group');
    choices.setAttribute('aria-label', '聚焦渠道');
    const choicesByChannel = new Map();
    for (const [channel, title] of [['', '全部渠道'], ...contactChannels, ['other', '其他']]) {
      const choice = button(title, () => focusEffectChannel(channel));
      choice.setAttribute('aria-pressed', String(!channel));
      choices.append(choice);
      choicesByChannel.set(channel, choice);
    }
    selectEffectChannel = channel => {
      effectChannel = channel;
      midTier.disabled = channel !== 'email_auto';
      if (midTier.disabled && tier.value === 'mid') tier.value = '';
      for (const [key, control] of choicesByChannel) control.setAttribute('aria-pressed', String(key === channel));
      return choicesByChannel.get(channel);
    };
    effectFields = () => {
      effectPeriod = period.value;
      const fields = Object.fromEntries([...new FormData(form)].filter(([name, value]) => name !== 'period' && value !== ''));
      if (effectChannel) fields.channel = effectChannel;
      return fields;
    };
    formRun(form, '查询', () => load());
    get('zone-effect-filters').replaceChildren(form, choices);
  }
  function emailMessage(host, message, state) {
    const title = {issued: '已到账', pending_register: '待注册', none: '无券'}[state];
    const box = node('details', undefined, 'zone-email-preview');
    box.append(node('summary', title + ' / ' + message.subject));
    const frame = node('iframe');
    frame.title = title + '邮件预览';
    frame.setAttribute('sandbox', '');
    frame.setAttribute('referrerpolicy', 'no-referrer');
    // The preview CSP permits the same-origin activity assets. Sent emails use public URLs.
    frame.srcdoc = message.html.replace(
      /(<img src=")https:\/\/www\.mmoexp\.com(?=\/events\/assets\/edm-7-1-(?:mmoexp-logo-darkbg|max-mascot)\.png")/g, '$1');
    const text = node('details');
    text.append(node('summary', '纯文本'), node('pre', message.text, 'zone-message'));
    box.append(frame, text);
    host.append(box);
  }
  const reminderKinds = {
    register: ['待注册提醒', '发券满 48 小时、尚未注册且券仍有效。', 'pending_register'],
    expiry: ['券到期提醒', '券已到账、未使用，距到期还有 36–48 小时。', 'issued']
  };
  const mailExclusions = {
    too_soon: '发券未满 48 小时', outside_expiry_window: '超出到期提醒窗口', coupon_inactive: '券已失效',
    customer_ineligible: '客户资格不符', already_processed: '原批次已处理', suppressed: '拉黑名单',
    frequency_72h: '72 小时频率上限', frequency_30d: '30 天频率上限', quiet_hours: '当地静默时段',
    ordered: '发券后已下单', coupon_used: '已用券', registered: '已注册', duplicate_mailbox: '同邮箱已有候选',
    recheck_unavailable: '实时状态待核', template_unavailable: '模板资料待核',
    mail_ledger_unavailable: '邮件账本待核'
  };
  const mailStatuses = [['accepted', '已受理'], ['delivery', '送达'], ['open', '打开'], ['click', '点击'], ['bounce', '退信'],
    ['spam_complaint', '投诉'], ['unsubscribe', '退订'], ['rejected', '拒绝'], ['unknown', '结果待核']];

  function renderMailFailures(card, failures) {
    if (!failures?.length) return;
    const failed = node('details', undefined, 'phase-guide');
    failed.append(node('summary', '查看近 7 天拒绝或待核原因（' + failures.length + ' 笔）'),
      node('p', '原因取自 Mamba 返回的状态和说明，邮箱已隐去。此前的记录未保存原因，显示为“未记录”。'),
      table(['时间', '结果', 'HTTP', '原因'], failures.map(item =>
        [String(item.at || ''), item.state === 'rejected' ? '拒绝' : '结果待核',
          item.http == null ? '—' : String(item.http), item.reason ? String(item.reason) : '未记录']), '拒绝原因', true));
    card.append(failed);
  }

  function reminderCard(kind, config, receipts) {
    const [title, description, state] = reminderKinds[kind];
    const card = board(title, description, 'zone-reminder');
    card.setAttribute('aria-label', title);
    const edit = node('form', undefined, 'phase-form');
    const flag = control(edit, '启用' + title, 'enabled', 'checkbox', config.enabled);
    formRun(edit, '保存设置', submit => {
      if (confirmRecovery(config, flag.checked, title)) {
        return write(submit, 'reminder_config', {kind_name: kind, expected_revision: config.revision, enabled: flag.checked});
      }
    });
    const result = node('div');
    const progress = node('p', undefined, 'hint');
    progress.setAttribute('role', 'status');
    const simulate = button('模拟预览', async event => {
      const submit = event.currentTarget;
      submit.disabled = true;
      result.replaceChildren();
      progress.textContent = '正在计算候选人数…';
      try {
        const data = await backgroundTask('reminder_preview', {kind_name: kind}, () => card.isConnected);
        if (!data) return;
        const {candidates, ...exclusions} = data.counts;
        progress.textContent = data.available ? '候选 ' + count(candidates || 0) + ' 人。' : '邮件账本待核，候选数暂不可用。';
        if (Object.keys(exclusions).length) {
          result.append(table(['排除原因', '数量'], Object.entries(exclusions).map(([key, value]) =>
            [mailExclusions[key] || key, count(value)]), '模拟排除原因', true));
        }
        if (data.preview) emailMessage(result, data.preview, state);
      } catch (error) {
        progress.textContent = error.message === 'campaign_task_wait' ? '预览仍在计算，请稍后重试。' : '预览失败，请重试。';
      } finally { submit.disabled = false; }
    });
    card.append(stateChip(config.enabled ? '已启用' : '未启用', config.enabled ? 'ok' : 'neutral'));
    if (circuitStopped(config)) card.append(node('p', circuitReasons[config.reason], 'phase-alert'));
    card.append(edit, simulate, progress, result, node('h4', '近 7 天发送回执'));
    if (receipts?.available) {
      card.append(table(['回执', '数量'], mailStatuses.map(([key, label]) =>
        [label, count(receipts.recent[key] || 0)]), title + '近 7 天回执', true));
      renderMailFailures(card, receipts.failures);
    } else {
      card.append(node('p', '回执数据待齐。', 'hint'));
    }
    return card;
  }

  const midBand = band => band === '100-199' ? '$100–199.99' : '$200–499.99';

  function midSettings(config) {
    const card = board('mid 自动维护', '流失和长期流失客户按累计消费从高到低入组，约 20% 留作随机对照。');
    const edit = node('form', undefined, 'phase-form');
    const enabled = control(edit, '启用 mid 自动发券和邮件', 'enabled', 'checkbox', config.enabled);
    const reason = control(edit, '操作原因', 'reason', 'text', '');
    reason.required = true;
    reason.maxLength = 300;
    formRun(edit, '保存 mid 设置', submit => write(submit, 'mid_config', {
      expected_revision: config.revision, enabled: enabled.checked, reason: reason.value.trim()
    }));
    const result = node('div');
    const progress = node('p', undefined, 'hint');
    progress.setAttribute('role', 'status');
    const simulate = node('form', undefined, 'phase-form');
    simulate.setAttribute('aria-label', 'mid 模拟设置');
    const limit = control(simulate, '拟上线日上限', 'daily_limit', 'number', 120);
    limit.min = '1';
    limit.max = '300';
    limit.step = '1';
    limit.required = true;
    formRun(simulate, '记录今日模拟', async submit => {
      submit.disabled = true;
      progress.textContent = '正在核对候选和邮件账本…';
      try {
        const data = await backgroundTask('mid_simulate', {daily_limit: limit.valueAsNumber}, () => card.isConnected);
        if (!data) return;
        result.replaceChildren(...data.days.map(day => {
          const detail = node('details', undefined, 'phase-guide');
          detail.open = day.day === data.days.at(-1).day;
          detail.append(node('summary', day.day + (day.status === 'unobserved' ? ' 尚未模拟' : '')));
          if (!day.rows) return detail;
          if (day.simulated_daily_limit != null) detail.append(node('p',
            '现行总上限 ' + count(day.current_daily_limit) + ' 封，模拟总上限 ' + count(day.simulated_daily_limit) + ' 封。', 'hint'));
          detail.append(node('p', day.mail_available ? '模拟 mid 邮件剩余 ' + count(day.remaining) + ' 封。'
            : '邮件账本暂不可用，后续筛选人数待核。', 'hint'));
          const columns = [
            ['in_stage', '在阶段'], ['order_eligible', '订单条件'], ['unique_email', '邮箱唯一有效'],
            ['after_guards', '拉黑和频控后'], ['enrollment', '预计入组'], ['control', '对照'], ['treatment', '发送组'],
            ['subscribed', '已订阅'], ['unsubscribed', '未订阅'], ['missing', '无联系人'], ['unknown', '订阅待核']
          ];
          detail.append(table(['子档与阶段', ...columns.map(([, title]) => title)], day.rows.map(row =>
            [midBand(row.band) + ' ' + label(row.stage), ...columns.map(([key]) =>
              day.mail_available || key === 'in_stage' ? count(row[key]) : '—')]), day.day + '逐级数量', true));
          return detail;
        }));
        progress.textContent = '已记录今日模拟。过去 7 个上海自然日按实际模拟记录显示。';
      } catch (error) { progress.textContent = '模拟暂不可用。' + error.message; }
      finally { submit.disabled = false; }
    });
    card.append(stateChip(config.enabled ? '已启用' : '未启用', config.enabled ? 'ok' : 'neutral'), edit,
      node('p', '上线前连续记录 7 天。预计入组按客户跨日去重，每人计入首次预计入组的日期。', 'hint'),
      simulate, progress, result);
    if (config.changed_at) card.append(node('p', shanghaiTime(config.changed_at) + ' ' +
      config.actor + ' · ' + config.reason, 'hint'));
    return card;
  }

  function showMidEffects(data) {
    const card = board('mid 随机试验', '按首次入组的子档和组别统计。');
    const form = node('form', undefined, 'phase-form');
    const cutoff = control(form, '截至日期（上海）', 'as_of', 'date', data.as_of);
    const period = control(form, '观察窗口', 'period', 'text', data.period,
      [['realized', '截至该日累计'], ['mature', '满 30 天窗口']]);
    formRun(form, '更新结果', () => {
      midDate = cutoff.value;
      midPeriod = period.value;
      load();
    });
    const action = data.contacted;
    const treatment = data.groups[0];
    const controlGroup = data.groups[1];
    const net = (diff, group) => netEffect(diff.repurchase_rate_difference, diff.gross_usd_per_member_difference,
      group.enrolled, true);
    const conclusion = action.enrolled ? '已发券或待注册的 ' + count(action.enrolled) + ' 人中，' +
      count(action.returned) + ' 人在发券后下单，实付 ' + amount(action.paid_usd) + '。'
      : '当前范围暂无可统计的发券记录。';
    const guide = node('details', undefined, 'phase-guide');
    guide.append(node('summary', '这块怎么读？'), node('p',
      '主卡从发券动作算起，不限用券。小字从随机入组算起，按原发送组和对照组比较，保留未发券和发券前已下单的人。' +
      '累计统计到截止时间，满窗只看入组后完整的前 30 天。送达按 Mamba 回执。缺成本只展示已核毛利，人均毛利差待核。'));
    card.append(form, node('p', '订单截至 ' + shanghaiTime(data.orders_through) + '（北京时间）', 'hint'),
      node('p', conclusion, 'zone-callout'), realizedCards(action, action.enrolled, '已发券或待注册'),
      node('p', net(data.difference, controlGroup), 'hint'),
      node('p', '随机入组后，发送组 ' + count(treatment.returned) + '/' + count(treatment.enrolled) +
        ' 人下单，对照组 ' + count(controlGroup.returned) + '/' + count(controlGroup.enrolled) + ' 人下单。' +
        '订单窗口覆盖不全 ' + count(treatment.window_unavailable + controlGroup.window_unavailable) + ' 人。'), guide);
    for (const diff of data.differences) {
      const rows = data.items.filter(row => row.band === diff.band);
      card.append(node('h4', midBand(diff.band)), node('p', net(diff, rows.find(row => row.arm === 'control')), 'hint'),
        table(['组别', '入组人数', '下单人数', '实付金额', '毛利', '回购率', '人均毛利', '送达', '用券且付款', '缺成本订单', '成本覆盖'],
          rows.map(row => [row.arm === 'control' ? '对照' : '发送', count(row.enrolled), count(row.returned),
            amount(row.paid_usd), grossLabel(row), percent(row.repurchase_rate),
            row.gross_usd_per_member == null && row.covered_gross_usd_per_member != null
              ? '仅已核 ' + amount(row.covered_gross_usd_per_member) : amount(row.gross_usd_per_member),
            count(row.delivered), count(row.paid_coupon_orders), count(row.missing_cost_orders), percent(row.cost_coverage)]),
          midBand(diff.band) + ' 入组和效果', true),
        node('p', '按发送组人数折算毛利差 ' + amount(diff.realized_gross_usd_difference), 'hint'));
    }
    content.replaceChildren(card);
  }

  function showEmail(config, receipts) {
    const host = get('zone-email-settings');
    const card = board('券到账通知', '高与超高优先，上海自然日保留 30 封。mid 的券到账通知和提醒使用剩余额度。');
    const policy = stateChip(config.enabled ? '已启用' : '未启用', config.enabled ? 'ok' : 'neutral');
    const edit = node('form', undefined, 'phase-form');
    const limit = control(edit, '自动邮件上海自然日总上限', 'daily_limit', 'number', config.daily_limit);
    limit.min = 1;
    limit.max = 300;
    limit.required = true;
    const reason = control(edit, '调整日上限的原因', 'reason', 'text', '');
    reason.maxLength = 300;
    limit.addEventListener('input', () => { reason.required = Number(limit.value) !== config.daily_limit; });
    const flag = control(edit, '启用自动发送', 'enabled', 'checkbox', config.enabled);
    formRun(edit, '保存设置', submit => {
      if (confirmRecovery(config, flag.checked, '券到账通知')) {
        return write(submit, 'email_config', {expected_revision: config.revision, enabled: flag.checked,
          daily_limit: Number(limit.value), reason: reason.value.trim() || null});
      }
    });
    card.append(policy);
    if (circuitStopped(config)) card.append(node('p', circuitReasons[config.reason], 'phase-alert'));
    else if (config.changed_at) card.append(node('p', shanghaiTime(config.changed_at) + ' ' +
      config.actor + (config.reason ? ' · ' + config.reason : ''), 'hint'));
    const alertState = alertStatus(config);
    card.append(edit, node('p', '近 7 天退信至少 3 封且退信率达到 5%，或投诉至少 1 封且投诉率达到 0.1%，即熔断。' +
      '苹果邮箱（iCloud）暂停自动邮件，其退信不计入。', 'hint'),
      node('p', '钉钉告警 ' + alertLabels[alertState], alertState === 'failed' ? 'phase-alert' : 'hint'));
    card.append(node('p', '每个邮箱过去 72 小时最多 1 封，过去 30 天最多 4 封。自动邮件与活动名单共用额度。', 'hint'));
    const simulate = board('高档到账通知模拟', '可查看高与超高的收件人数及渲染结果。');
    const simulation = node('div');
    simulation.setAttribute('role', 'status');
    simulate.append(button('生成模拟结果', async event => {
      const submit = event.currentTarget;
      submit.disabled = true;
      simulation.textContent = '正在生成模拟结果…';
      try {
        const result = await backgroundTask('email_simulate', {}, () => simulate.isConnected);
        if (!result) return;
        const stats = result.counts;
        simulation.replaceChildren(node('p', '符合条件 ' + count((stats.issued || 0) + (stats.pending_register || 0)) +
          ' 人 / 已到账 ' + count(stats.issued || 0) + ' / 待注册 ' + count(stats.pending_register || 0) +
          ' / 抑制 ' + count(stats.suppressed || 0) + ' / 已处理 ' + count(stats.already_processed || 0) +
          ' / 模板待核 ' + count(stats.template_unavailable || 0)));
        if (stats.frequency_72h || stats.frequency_30d) simulation.append(node('p',
          '频率排除 ' + count((stats.frequency_72h || 0) + (stats.frequency_30d || 0))));
        if (stats.quiet_hours) simulation.append(node('p', '静默时段排除 ' + count(stats.quiet_hours)));
        if (!result.available) simulation.append(node('p', '通道回执未读取，抑制及去重结果待核。', 'phase-alert'));
        for (const [state, message] of Object.entries(result.previews)) emailMessage(simulation, message, state);
      } catch (error) { simulation.textContent = '模拟结果暂不可用。' + error.message; }
      finally { submit.disabled = false; }
    }, 'fs-btn fs-btn--primary'), simulation);
    const templates = board('模板预览', '模板预览使用示例券条款。');
    const preview = node('form', undefined, 'phase-form');
    const tier = control(preview, '价值档', 'tier', 'text', 'high', [...tiers, 'mid'].map(key => [key, label(key)]));
    const stage = control(preview, '阶段', 'stage', 'text', 'silent', stages.slice(1, 4).map(key => [key, label(key)]));
    const couponState = control(preview, '券状态', 'state', 'text', 'issued',
      [['issued', '已到账'], ['pending_register', '待注册'], ['none', '无券']]);
    tier.onchange = () => {
      const mid = tier.value === 'mid';
      stage.querySelector('[value="silent"]').disabled = mid;
      couponState.querySelector('[value="none"]').disabled = mid;
      if (mid && stage.value === 'silent') stage.value = 'lost';
      if (mid && couponState.value === 'none') couponState.value = 'issued';
    };
    const template = node('div');
    formRun(preview, '预览', async submit => {
      submit.disabled = true;
      const fields = Object.fromEntries(new FormData(preview));
      try {
        const message = await post('email_template_preview', fields);
        template.replaceChildren();
        emailMessage(template, message, fields.state);
        template.querySelector('details').open = true;
      } catch (error) { template.textContent = '模板暂不可用。' + error.message; }
      finally { submit.disabled = false; }
    });
    templates.append(preview, template);
    host.replaceChildren(card, simulate, templates);
    const pending = pendingRecovery(config);
    if (pending) host.prepend(node('p', '熔断待恢复：' + pending, 'phase-alert'));
    if (config.mid) host.append(midSettings(config.mid));
    if (config.reminders) {
      const grid = node('div', undefined, 'phase-rec-grid');
      grid.append(...Object.keys(reminderKinds).map(kind => reminderCard(kind, config.reminders[kind], receipts?.reminders?.[kind])));
      host.append(node('p', '自动邮件避开客户当地 00:00–07:00。美国等多时区国家按多个主要时区判断，国家未知时使用 UTC。', 'hint'), grid);
    }
    const results = board('Mamba 发送回执', receipts?.available
      ? '按通知批次去重。送达、打开、点击和退信率均以同期已受理通知为分母。' : '回执数据待齐');
    if (receipts?.available) {
      const rateStatuses = new Set(['delivery', 'open', 'click', 'bounce']);
      const receiptValue = (metrics, key) => count(metrics[key] || 0) +
        (rateStatuses.has(key) ? '（' + mailRate(metrics, key) + '）' : '');
      results.append(table(['回执', '累计', '近 7 天'],
        mailStatuses.map(([key, title]) => [title, receiptValue(receipts.counts, key), receiptValue(receipts.recent, key)]),
        '发送回执', true));
      const blocks = board('拉黑名单', '按来源或原因统计去重邮箱数，同一邮箱可计入多项。');
      const sources = [['fs_unsubscribe', 'FS 退订'], ['mamba_unsubscribe', 'Mamba 退订'],
        ['mamba_blacklist', 'Mamba 黑名单'], ['complaint', '投诉'], ['bounce', '退信']];
      blocks.append(table(['来源或原因', '邮箱数'],
        sources.map(([key, title]) => [title, count(receipts.suppression_counts?.[key])]), '拉黑名单来源', true));
      const callbacks = node('details', undefined, 'phase-guide');
      callbacks.append(node('summary', '查看回调每日计数'),
        node('p', '只统计到达回调应用的请求，按北京时间归类。混合请求优先计入拉黑，其次计入受理。'),
        table(['日期', '受理', '忽略', '拉黑', '拒收'], (receipts.callback_daily || []).map(({day, counts}) =>
          [day, count(counts.accepted), count(counts.ignored), count(counts.blocked), count(counts.rejected)]),
          '回调每日计数', true));
      results.append(callbacks);
      renderMailFailures(results, receipts.failures);
      get('zone-email-receipts').replaceChildren(results, blocks);
    } else {
      get('zone-email-receipts').replaceChildren(results);
    }
  }
  function showMambaSync(data) {
    const panel = board('Mamba 每周同步', '按上一个完整北京时间周同步新买家，以及价值档、阶段、平台或国家标签有变化的已有买家。');
    panel.append(node('p', data.enabled ? '已启用' : '仅模拟，写入未启用', 'phase-chip'));
    const actions = node('div', undefined, 'phase-actions zone-modes');
    actions.append(button('运行 dry-run', event => write(event.currentTarget, 'mamba_sync_preview', {})),
      button('刷新运行记录', () => load()));
    const settings = node('form', undefined, 'phase-form');
    const enabled = control(settings, '启用每周同步', 'enabled', 'checkbox', data.enabled);
    formRun(settings, '保存同步设置', submit => write(submit, 'mamba_sync_config',
      {expected_revision: data.revision, enabled: enabled.checked}));
    const manualGuide = node('details', undefined, 'phase-guide');
    manualGuide.append(node('summary', '待导入 CSV 怎么处理？'),
      node('p', '按邮箱打开 Mamba 联系人资料，在「标签」里移除 CSV 目标标签中没有的原受管标签。保留活动标签和其它标签。'),
      node('p', '受管标签包括 FC27-ultra、FC27-high、FC27-other，FC27-active、FC27-silent、FC27-churn、FC27-longchurn，FC27-PS、FC27-XBOX、FC27-PC，以及 CTRY- 两位国家码。'),
      node('p', '按目标标签覆盖导入并叠加标签，关闭「设置为订阅」。导入后核对，确保每人只保留 CSV 列出的受管标签。'));
    panel.append(actions, settings, node('p', '保留订阅状态，跳过 Mamba 自动流程。', 'hint'), manualGuide);
    const states = {queued:'排队中', running:'执行中', ready:'完成', unavailable:'读取失败',
      needs_review:'部分完成，需核对', stopped:'已停止', interrupted:'中断，待核对'};
    const listing = table(['开始周', '截止日', '模式', '状态', '新增', '更新', '跳过', '提交', '更新时间'],
      data.runs.map(item => {
        const state = node('div');
        if (states[item.state]) state.append(node('span', states[item.state], 'phase-chip'));
        if (item.reason) state.append(node('div', item.reason));
        if (item.counts?.deferred) state.append(node('p',
          '超过单周 ' + count(item.update_limit) + ' 条上限，延后 ' + count(item.counts.deferred) + ' 条。'));
        if (item.counts?.manual) state.append(button('下载待导入 CSV', event =>
          campaignAction(event.currentTarget, async () => {
            const result = await post('mamba_sync_export', {week: item.week, mode: item.mode});
            downloadMambaTags(result.items, 'FC27-' + item.week + '-待导入.csv');
          })));
        if (item.pending_requests?.length) {
          const pending = node('details');
          pending.append(node('summary', '待核原请求'));
          const requests = node('ul');
          for (const request of item.pending_requests) requests.append(node('li', request.source_id));
          pending.append(requests);
          state.append(pending);
        }
        const newBuyers = node('div', count(item.counts?.new));
        if (item.counts?.carried) newBuyers.append(node('small', '含上周延后 ' + count(item.counts.carried)));
        const changes = node('div', count(item.counts?.update));
        if (item.counts?.upgrade != null) changes.append(node('small',
          '升档 ' + count(item.counts.upgrade) + '，改阶段 ' + count(item.counts.stage_change)));
        if (item.counts?.carried_updates) changes.append(node('small', '含上周延后 ' + count(item.counts.carried_updates)));
        const skips = node('div', count(item.counts?.skip));
        if (item.exclusions && Object.keys(item.exclusions).length) {
          const details = node('details');
          details.append(node('summary', '查看原因'));
          for (const [reason, total] of Object.entries(item.exclusions)) {
            details.append(node('div', (syncReasons[reason] ?? reason) + ' ' + count(total)));
          }
          skips.append(details);
        }
        return [shortCell(item.week), shortCell(item.end), item.mode === 'live' ? '正式' : 'dry-run', state,
          newBuyers, changes, skips, count(item.counts?.written),
          shortCell(shanghaiTime(item.updated_at))];
      }));
    const history = board('同步历史', 'dry-run 计数供启用前核对。');
    history.append(listing);
    content.replaceChildren(panel, history, blacklistPanel());
  }
  const syncReasons = {
    new_customer_unverified: '首购身份待核', identity_unverified: '邮箱身份待核', stage_unverified: '阶段数据缺失',
    absent_existing_buyer: '既有买家未在 Mamba 找到', audience_identity_unverified: 'Mamba 联系人身份待核',
    already_tagged: '标签一致', missing_origin_id: '缺少 originId', event_412: 'Mamba 拒绝（412）'
  };
  const campaignStates = {queued: '等待处理', importing: '正在处理', ready: '名单已准备', attention: '导入待核对', void: '已作废'};
  const campaignReceipts = [['delivered','送达'], ['opened','打开'], ['clicked','点击'],
    ['unsubscribed','退订'], ['bounced','退信']];
  const campaignReasons = {identity_unverified: '邮箱身份待核', blacklisted: '在拉黑名单',
    recent_auto_email: '近 7 天已收自动邮件', not_engaged: '近 90 天未见互动',
    frequency_72h: '72 小时频率上限', frequency_30d: '30 天频率上限'};
  function downloadMambaTags(items, filename) {
    if (items.length) window.fsTrackingDownloadCsv(['Email', 'Tags'],
      items.map(item => [item.email, item.tags.join(',')]), filename);
    status.textContent = items.length ? '已导出 ' + count(items.length) + ' 人。' : '当前没有可导出的联系人。';
  }
  function downloadMambaWorkbook(file) {
    if (file.count) {
      const bytes = Uint8Array.from(atob(file.xlsx), char => char.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], {
        type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
      }));
      const link = node('a');
      link.href = url;
      link.download = file.filename;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 0);
    }
    status.textContent = file.count ? '已导出 ' + count(file.count) + ' 人。' : '当前没有可导出的联系人。';
  }
  async function backgroundTask(action, fields, current = () => true, view = 'read_task') {
    const accepted = await post(action, fields, {signal: AbortSignal.timeout(8000)});
    if (!accepted.task_id) throw Error(accepted.error || 'campaign_task_failed');
    const deadline = performance.now() + 120000;
    let delay = view === 'campaign_task';
    while (performance.now() < deadline) {
      if (delay) await new Promise(resolve => setTimeout(resolve, 2000));
      delay = true;
      if (!current()) return null;
      const answer = await read(view, {task_id: accepted.task_id}, {signal: AbortSignal.timeout(8000)});
      if (!current()) return null;
      if (answer.state === 'ready') return answer.result;
      if (answer.state === 'expired') throw Error('campaign_task_expired');
      if (answer.state === 'failed') throw Error(answer.error || 'campaign_task_failed');
    }
    throw Error('campaign_task_wait');
  }
  async function campaignTask(action, fields, message, current) {
    status.textContent = message;
    try {
      return await backgroundTask(action, fields, current, 'campaign_task');
    } finally {
      if (status.textContent === message) status.textContent = '';
    }
  }
  async function campaignAction(control, action) {
    if (busy.size) return;
    busy.add(control);
    control.disabled = true;
    status.textContent = '正在处理…';
    try {
      await action();
      if (status.textContent === '正在处理…') status.textContent = '';
    } catch (error) {
      status.textContent = ({
        campaign_preview_changed: '名单已变化，请重新预览人数。',
        campaign_tag_exists: '同一天已有这个活动标签，请核对活动账。',
        campaign_sent_count: '实发人数应为非负整数，且不超过候选人数。',
        campaign_paid_window: '请填写有效的购买起始日和截止日。',
        campaign_paid_coverage_missing: 'FS 付款归档尚未完整覆盖购买日期，请调整日期后重试。',
        campaign_receipt_counts: '请填写 Mamba 的去重人数，单项人数不得超过实发人数。',
        campaign_receipt_links: '请逐行填入链接和去重点击人数，中间用空格或制表符隔开。',
        campaign_email_ledger_unavailable: '邮件回执暂时不可用，无法排除近 7 天收件人。',
        campaign_void_unavailable: '活动正在导入或已回填实发，请刷新活动账核对。',
        campaign_task_failed: '活动任务计算失败，请重试。',
        campaign_task_expired: '任务结果已过期，请重新提交。',
        campaign_task_busy: '当前待处理任务较多，请稍后重试。',
        campaign_task_wait: '任务仍在后台处理。可以重试查询，准备导入请先核对活动账。',
        invalid_tracking_request: '请求条件或状态有误，请核对表单和活动记录。',
        mamba_blacklist_csv: 'CSV 格式或单行大小超出限制。'
      })[error.message] || (error.name === 'TimeoutError' ? '查询任务状态超时，请重试。' : '处理失败。请核对当前状态后重试。');
    } finally {
      busy.delete(control);
      control.disabled = false;
    }
  }
  function decodeBlacklist(bytes) {
    try {
      const utf8 = new TextDecoder('utf-8', {fatal: true}).decode(bytes);
      const header = utf8.split(/[\r\n]/, 1)[0].split(',');
      if (header.some(cell => ['email', '邮箱', '电子邮件', '邮箱地址'].includes(
        cell.trim().replace(/^"|"$/g, '').trim().toLowerCase()))) return utf8;
    } catch (error) {
      if (!(error instanceof TypeError)) throw error;
    }
    return new TextDecoder('gb18030').decode(bytes);
  }
  function blacklistPanel() {
    const panel = board('导入 Mamba 黑名单', '选择后台导出的黑名单 CSV。文件需包含 Email 或邮箱列，已有记录会保留。');
    const form = node('form', undefined, 'phase-form phase-campaign-form');
    const file = control(form, '黑名单 CSV', 'file', 'file');
    file.accept = '.csv,text/csv';
    file.required = true;
    formRun(form, '加入 FS 拉黑名单', submit => campaignAction(submit, async () => {
      const source = decodeBlacklist(await file.files[0].arrayBuffer()).replace(/^\uFEFF/, '');
      const records = Array.from(source.matchAll(/(?:"(?:[^"]|"")*"|[^"\r\n])*(?:\r\n|\n|\r|$)/gy), match => match[0]);
      if (records.join('') !== source) throw Error('mamba_blacklist_csv');
      const header = records.shift();
      if (!header) throw Error('mamba_blacklist_csv');
      const encoder = new TextEncoder();
      const size = text => encoder.encode(JSON.stringify({kind: 'hermes_customer_tracking',
        action: 'phase_mamba_blacklist_import', csv: text})).length;
      const chunks = [];
      let batch = header;
      for (const line of records.filter(Boolean)) {
        if (size(batch + line) > 12000) {
          if (batch === header || size(header + line) > 12000) throw Error('mamba_blacklist_csv');
          chunks.push(batch);
          batch = header;
        }
        batch += line;
      }
      chunks.push(batch);
      let added = 0;
      let skipped = 0;
      let done = 0;
      try {
        for (const csv of chunks) {
          const result = await post('mamba_blacklist_import', {csv});
          added += result.added;
          skipped += result.skipped;
          done += 1;
        }
      } catch {
        status.textContent = '已完成 ' + count(done) + ' / ' + count(chunks.length) + ' 批，新增 ' +
          count(added) + ' 人。可用原文件重试。';
        return;
      }
      status.textContent = '已新增 ' + count(added) + ' 人，跳过 ' + count(skipped) + ' 行。';
      form.reset();
    }));
    panel.append(form);
    return panel;
  }
  function showCampaignReview(outcome, report, activeWindowDays = 7) {
    const pct = value => value == null ? '未取得' : mailRateFormat.format(value);
    const cny = new Intl.NumberFormat('zh-CN', {style: 'currency', currency: 'CNY'});
    const makeCell = (title, value, detail, tone) => {
      const cell = node('div', undefined, 'camp-cell phase-kpi');
      cell.append(node('div', title, 'camp-cell-k'));
      const strong = node('strong', value, 'camp-cell-v');
      if (tone) strong.dataset.tone = tone;
      cell.append(strong);
      if (detail) cell.append(node('div', detail, 'camp-cell-d'));
      return cell;
    };
    const mamba = report.mamba;
    const sent = mamba.sent;
    const ev = mamba.events || {};
    const delivered = ev.delivered ?? {};
    const opened = ev.opened ?? {};
    const clicked = ev.clicked ?? {};
    const unsubscribed = ev.unsubscribed ?? {};
    const bounced = ev.bounced ?? {};
    const ga4Reasons = {
      GA4_READER_NOT_INSTALLED: '现有 GA4 读取组件未安装。',
      GA4_READER_TIMEOUT: '现有 GA4 读取通道超时。',
      GA4_INCOMPLETE_REPORT: 'GA4 返回了采样、阈值限制或不完整的数据。',
      GA4_INVALID_RESPONSE: 'GA4 返回的字段、币种或时区不符合口径。',
      HTTP_401: 'GA4 读取凭据未通过认证。', HTTP_403: 'GA4 拒绝读取该属性。'
    };

    const windows = report.windows || [];
    let currentDays = windows.some(w => w.days === activeWindowDays) ? activeWindowDays : (windows[0]?.days ?? 7);

    const buildFunnel = (win) => {
      const steps = [];
      if (sent != null) steps.push({key: 'sent', name: '实发', pct: 100, note: count(sent) + ' 封'});
      if (delivered.count != null) steps.push({key: 'delivered', name: '送达', pct: (delivered.rate ?? 0) * 100, note: count(delivered.count) + ' (' + pct(delivered.rate) + ')'});
      if (opened.count != null) steps.push({key: 'opened', name: '打开', pct: (opened.rate ?? 0) * 100, note: count(opened.count) + ' (' + pct(opened.rate) + ')'});
      if (clicked.count != null) steps.push({key: 'clicked', name: '点击', pct: (clicked.rate ?? 0) * 100, note: count(clicked.count) + ' (' + pct(clicked.rate) + ')'});
      if (win?.ga4 && (win.ga4.state === 'ready' || win.ga4.state === 'no_rows')) {
        const ratePct = sent ? (win.ga4.sessions / sent) * 100 : 0;
        steps.push({key: 'ga4', name: 'GA4进站', pct: ratePct, note: count(win.ga4.sessions) + ' 会话'});
      }
      if (!steps.length) return null;
      const box = node('div', undefined, 'camp-funnel');
      const head = node('div', undefined, 'camp-funnel-head');
      head.append(node('strong', '触达与进站漏斗'));
      if (win) head.append(node('span', '窗口：' + shanghaiTime(report.start) + ' 至 ' + shanghaiTime(win.end) + '（北京时间）'));
      const ns = 'http://www.w3.org/2000/svg';
      const rowH = 26;
      const height = steps.length * rowH + 6;
      const maxBar = 300;
      const svg = document.createElementNS(ns, 'svg');
      svg.setAttribute('viewBox', '0 0 530 ' + height);
      svg.setAttribute('role', 'img');
      svg.setAttribute('aria-label', '活动触达与进站漏斗');
      steps.forEach((step, idx) => {
        const g = document.createElementNS(ns, 'g');
        g.setAttribute('transform', 'translate(0,' + (idx * rowH + 3) + ')');
        const labelEl = document.createElementNS(ns, 'text');
        labelEl.setAttribute('x', '0');
        labelEl.setAttribute('y', '15');
        labelEl.setAttribute('class', 'camp-funnel-label');
        labelEl.textContent = step.name;
        const track = document.createElementNS(ns, 'rect');
        track.setAttribute('x', '62');
        track.setAttribute('y', '4');
        track.setAttribute('width', String(maxBar));
        track.setAttribute('height', '14');
        track.setAttribute('rx', '7');
        track.setAttribute('class', 'camp-funnel-track');
        const width = step.pct >= 100 ? maxBar : Math.max(step.pct > 0 ? 10 : 0, Math.round(Math.log10(step.pct + 1) / Math.log10(101) * maxBar));
        const bar = document.createElementNS(ns, 'rect');
        bar.setAttribute('x', '62');
        bar.setAttribute('y', '4');
        bar.setAttribute('width', String(width));
        bar.setAttribute('height', '14');
        bar.setAttribute('rx', '7');
        bar.setAttribute('class', 'camp-funnel-bar');
        bar.dataset.step = step.key;
        const noteEl = document.createElementNS(ns, 'text');
        noteEl.setAttribute('x', '374');
        noteEl.setAttribute('y', '15');
        noteEl.setAttribute('class', 'camp-funnel-note');
        noteEl.textContent = step.note;
        g.append(labelEl, track, bar, noteEl);
        svg.append(g);
      });
      box.append(head, svg);
      return box;
    };

    const renderBody = () => {
      outcome.replaceChildren();
      const win = windows.find(w => w.days === currentDays) || windows[0];
      if (windows.length > 1) {
        const switcherRow = node('div', undefined, 'camp-head');
        const winTitle = node('div');
        winTitle.append(node('h4', '实发后 ' + currentDays + ' 天复盘'));
        if (win) winTitle.append(node('p', shanghaiTime(report.start) + ' 至 ' + shanghaiTime(win.end) + '（北京时间）', 'hint'));
        const seg = node('div', undefined, 'camp-seg');
        seg.setAttribute('role', 'group');
        seg.setAttribute('aria-label', '复盘时间窗口');
        for (const w of windows) {
          const btn = button(w.days + ' 天窗口', () => {
            currentDays = w.days;
            renderBody();
          }, '');
          btn.setAttribute('aria-pressed', String(w.days === currentDays));
          seg.append(btn);
        }
        switcherRow.append(winTitle, seg);
        outcome.append(switcherRow);
      }

      const clickSummary = clicked.count == null
        ? '实发 ' + count(sent) + ' 人，等待补录 Mamba 互动回执。'
        : '实发 ' + count(sent) + ' 人，点击 ' + count(clicked.count) + ' 人（点击率 ' + pct(clicked.rate) + '）。';
      const winSummary = !win ? ''
        : win.state === 'ready'
          ? ' 实发后 ' + win.days + ' 天名单内有效订单 ' + count(win.outcomes.orders) + ' 单、销售额 ' + amount(win.outcomes.amount_usd) + '。'
          : (win.state === 'observing' ? ' 实发后 ' + win.days + ' 天窗口尚未结束。' : ' FS 订单归档尚未完整覆盖该窗口。');
      const verdict = node('div', undefined, 'camp-verdict');
      verdict.append(node('strong', '结论：'), document.createTextNode(clickSummary + winSummary));
      outcome.append(verdict);

      const funnel = buildFunnel(win);
      if (funnel) outcome.append(funnel);

      const dual = node('div', undefined, 'camp-dual');
      // 左栏：Mamba 回执 & GA4 直接归因
      const left = node('section', undefined, 'camp-subpanel');
      const leftHead = node('div', undefined, 'camp-subpanel-head');
      const leftTitle = node('h4');
      const leftDot = node('span', undefined, 'camp-dot');
      leftDot.dataset.tone = 'sky';
      leftTitle.append(leftDot, document.createTextNode('Mamba 回执与 GA4 直接归因'));
      leftHead.append(leftTitle, node('span', mamba.as_of ? '最近回填 ' + shanghaiTime(mamba.as_of) + '（北京时间）' : 'Mamba 回执尚未补录'));
      const leftCells = node('div', undefined, 'camp-cells');
      leftCells.append(
        makeCell('送达人数', delivered.count == null ? '未取得' : count(delivered.count),
          '送达率 ' + pct(delivered.rate) + (bounced.count != null ? '，退信 ' + count(bounced.count) : ''), 'ok'),
        makeCell('打开人数', opened.count == null ? '未取得' : count(opened.count),
          '打开率 ' + pct(opened.rate) + (unsubscribed.count != null ? '，退订 ' + count(unsubscribed.count) : ''), 'sky'),
        makeCell('点击人数', clicked.count == null ? '未取得' : count(clicked.count),
          '点击率 ' + pct(clicked.rate), 'amber')
      );
      if (win?.ga4 && (win.ga4.state === 'ready' || win.ga4.state === 'no_rows')) {
        leftCells.append(
          makeCell('GA4 会话', count(win.ga4.sessions),
            win.ga4.state === 'no_rows' ? 'GA4 无数据' : 'mamba / mambasend', 'sky'),
          makeCell('GA4 购买', count(win.ga4.purchases), '直接归因购买事件', 'violet'),
          makeCell('GA4 购买收入', amount(win.ga4.revenue_usd), 'USD 扣退款', 'violet')
        );
      } else if (win?.ga4 && win.ga4.state === 'observing') {
        leftCells.append(makeCell('GA4 归因', '观察中', '窗口结束后统计', 'sky'));
      } else if (win?.ga4) {
        leftCells.append(makeCell('GA4 暂缺', '未取得', ga4Reasons[win.ga4.reason] || '现有读取通道暂不可用。', 'amber'));
      }
      left.append(leftHead, leftCells);
      if (win?.ga4?.state === 'no_rows') {
        left.append(node('p', 'GA4 无数据。该窗口无匹配活动标签的报表行。', 'hint'));
      }
      if (win?.ga4?.from_date && win?.ga4?.through_date) {
        left.append(node('p', 'GA4 按北京时间自然日 ' + win.ga4.from_date + ' 至 ' + win.ga4.through_date + '，数据可能回补。', 'hint'));
      }

      // 右栏：FS 名单后续成交
      const right = node('section', undefined, 'camp-subpanel');
      const rightHead = node('div', undefined, 'camp-subpanel-head');
      const rightTitle = node('h4');
      const rightDot = node('span', undefined, 'camp-dot');
      rightDot.dataset.tone = 'violet';
      rightTitle.append(rightDot, document.createTextNode('FS 名单后续成交（' + (win ? win.days + ' 天' : '') + '）'));
      rightHead.append(rightTitle, node('span', '已交接名单 ' + count(report.listed_recipients) + ' 人' +
        (report.pending_members ? '，另有 ' + count(report.pending_members) + ' 人待核' : '')));
      const rightCells = node('div', undefined, 'camp-cells');
      if (win && win.state === 'ready') {
        const v = win.outcomes;
        rightCells.append(
          makeCell('有效订单', count(v.orders), count(v.buyers) + ' 人下单'),
          makeCell('金币购买量', v.coins_k == null ? '未取得' : count(v.coins_k) + ' K',
            v.unknown_coins_orders ? count(v.unknown_coins_orders) + ' 单无数量记录' : '按原订单记录', 'sky'),
          makeCell('销售额', amount(v.amount_usd),
            v.unknown_amount_orders ? count(v.unknown_amount_orders) + ' 单金额缺失' : 'USD 实付', 'amber'),
          makeCell('同单毛利', v.gross_cny == null ? '缺失' : cny.format(Number(v.gross_cny)),
            v.unknown_gross_orders ? count(v.unknown_gross_orders) + ' 单缺实际毛利' : 'CNY', 'violet')
        );
      } else {
        const waitText = win?.state === 'observing' ? '该窗口尚未结束。' : 'FS 订单归档尚未完整覆盖该窗口。';
        rightCells.append(
          makeCell('有效订单', win?.state === 'observing' ? '观察中' : '暂缺', waitText),
          makeCell('同单毛利', '—', '满窗后按同单实付减采购成本计算', 'violet')
        );
      }
      right.append(rightHead, rightCells);
      if (win?.days === 7 && report.coupon_scope === 'campaign_coupon') {
        right.append(node('p', '已核 7 天活动券订单 ' + count(report.coupon_orders) + ' 单。', 'hint'));
      }

      dual.append(left, right);
      outcome.append(dual);

      if (mamba.links && Object.keys(mamba.links).length) {
        const linksBox = node('div', undefined, 'camp-drawer');
        linksBox.append(node('h4', '各链接去重点击'));
        const list = node('ul', undefined, 'phase-campaign-links');
        for (const [url, value] of Object.entries(mamba.links)) {
          const item = node('li');
          item.append(node('span', url), node('span', count(value.count) + ' 人，' + pct(value.rate)));
          list.append(item);
        }
        linksBox.append(list);
        outcome.append(linksBox);
      }

      const how = node('details', undefined, 'phase-guide');
      how.append(
        node('summary', '这块怎么读？'),
        node('p', 'Mamba 各项均用实发人数作分母，同一人可点击多个链接。GA4 按活动标签统计来源为 mamba 或 mambasend、媒介为 email 的会话、购买事件和扣退款后的购买收入。FS 按已导入或导出的名单统计付款后续，供同期观察。')
      );
      outcome.append(how);
    };
    renderBody();
  }

  function showCampaigns(data) {
    const all = options => [['', '不限'], ...options];
    const shell = node('div', undefined, 'camp-shell');
    const makeBadge = (text, tone, mono = false) => {
      const el = node('span', text, 'camp-badge' + (mono ? ' camp-badge-mono' : ''));
      if (tone) el.dataset.tone = tone;
      return el;
    };
    const makeUtmStrip = (utm) => {
      const strip = node('div', undefined, 'camp-utm');
      const left = node('span', '活动站内链接统一加上 ');
      left.append(node('code', utm));
      const copyBtn = button('复制 UTM', async () => {
        try {
          if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(utm);
          status.textContent = '已复制 UTM 参数。';
        } catch {
          status.textContent = '请手动复制上方 UTM 参数。';
        }
      });
      strip.append(left, copyBtn);
      return strip;
    };

    let currentItems = data.items || [];
    let selectedTag = currentItems[0]?.tag || null;
    let wizardOpen = !currentItems.length;
    let receiptDrawerTag = null;
    let customReviewTag = null;
    const reviewCache = new Map();

    // 1. 顶部操作栏：标题 + 按标签查任意活动 + 主按钮「+ 新建活动」
    const actionBar = node('section', undefined, 'camp-action-bar');
    const barLeft = node('div');
    barLeft.append(node('h2', '活动群发'), node('p', '先看已发活动与 7/14 天效果，需要发新活动时点右侧新建。'));
    const barRight = node('div', undefined, 'camp-bar-right');
    const quickForm = node('form', undefined, 'camp-tag-search');
    const quickInput = node('input');
    quickInput.type = 'text';
    quickInput.name = 'tag';
    quickInput.placeholder = '按标签查任意活动…';
    quickInput.setAttribute('aria-label', '按标签查任意活动');
    const quickSubmit = node('button', '查询复盘', 'fs-btn');
    quickSubmit.type = 'submit';
    quickForm.append(quickInput, quickSubmit);
    const toggleWizardBtn = button(wizardOpen ? '收起新建' : '+ 新建活动', () => {
      wizardOpen = !wizardOpen;
      wizardCard.hidden = !wizardOpen;
      toggleWizardBtn.textContent = wizardOpen ? '收起新建' : '+ 新建活动';
    }, 'fs-btn fs-btn--primary');
    barRight.append(quickForm, toggleWizardBtn);
    actionBar.append(barLeft, barRight);

    // 2. 顶部 4 张多色语义 KPI 卡
    const kpiGrid = node('section', undefined, 'camp-kpi-grid');
    kpiGrid.setAttribute('aria-label', '活动群发核心概览');
    const renderTopKpis = () => {
      kpiGrid.replaceChildren();
      const latestSent = currentItems.find(it => it.actual_at);
      const latestAny = latestSent || currentItems[0];
      const addKpi = (labelText, valueText, noteText, tone, dotTone) => {
        const card = node('article', undefined, 'camp-kpi');
        if (tone) card.dataset.tone = tone;
        const lbl = node('span', undefined, 'camp-kpi-label');
        if (dotTone) {
          const d = node('span', undefined, 'camp-dot');
          d.dataset.tone = dotTone;
          lbl.append(d);
        }
        lbl.append(document.createTextNode(labelText));
        card.append(lbl, node('strong', valueText, 'camp-kpi-val'), node('span', noteText, 'camp-kpi-note'));
        kpiGrid.append(card);
      };
      if (!latestAny) {
        addKpi('活动记录', '0', '点击右上角「+ 新建活动」圈人导出', 'hero');
        addKpi('Mamba 送达率', '—', '发送并回填后显示', 'ok', 'ok');
        addKpi('最近打开人数', '—', '支持随时补录去重回执', 'amber', 'amber');
        addKpi('效果追踪', '就绪', '支持 GA4 与 7/14 天同单毛利', 'violet', 'violet');
        return;
      }
      if (latestSent) {
        const rec = latestSent.receipts || {};
        const delivRate = rec.delivered != null && latestSent.sent_count ? mailRateFormat.format(rec.delivered / latestSent.sent_count) : '未回填';
        const openVal = rec.opened != null ? count(rec.opened) : '未回填';
        const openNote = rec.opened != null
          ? '打开率 ' + mailRateFormat.format(rec.opened / latestSent.sent_count) + (rec.clicked != null ? '，点击 ' + count(rec.clicked) + ' 人' : '')
          : '发送 24 小时后可补录回执';
        addKpi('最近实发（' + shanghaiTime(latestSent.actual_at) + '）', count(latestSent.sent_count),
          '候选 ' + count(latestSent.count) + ' 人，' + latestSent.tag, 'hero');
        addKpi('Mamba 送达率', delivRate,
          rec.delivered != null ? '送达 ' + count(rec.delivered) + (rec.bounced != null ? '，退信 ' + count(rec.bounced) : '') : '等待补录 Mamba 送达人数', 'ok', 'ok');
        addKpi('最近打开人数', openVal, openNote, 'amber', 'amber');
        addKpi('累计已发活动', count(currentItems.filter(it => it.actual_at).length),
          '共 ' + count(currentItems.length) + ' 条活动账记录', 'violet', 'violet');
      } else {
        addKpi('待发送活动', count(latestAny.count), latestAny.name + '（' + campaignStates[latestAny.state] + '）', 'hero');
        addKpi('已导入或导出', count(latestAny.final_count), '手工名单 ' + count(latestAny.manual), 'ok', 'ok');
        addKpi('待回填实发', '未发送', 'Mamba 发出后在下方回填人数', 'amber', 'amber');
        addKpi('活动账总数', count(currentItems.length), '尚无已发送记录', 'violet', 'violet');
      }
    };

    // 3. 可折叠「+ 新建活动」三步工作流面板
    const wizardCard = node('section', undefined, 'camp-surface camp-wizard');
    wizardCard.hidden = !wizardOpen;
    const wizHead = node('div', undefined, 'camp-head');
    const wizTitle = node('div');
    wizTitle.append(node('h3', '活动名单'), node('p', '预览符合条件的 FC27 买家，排除 FS 拉黑名单及近 7 天已收到自动邮件的人。'));
    wizHead.append(wizTitle, button('收起', () => {
      wizardOpen = false;
      wizardCard.hidden = true;
      toggleWizardBtn.textContent = '+ 新建活动';
    }));

    const filters = node('form', undefined, 'phase-form phase-campaign-form');
    const paidFrom = control(filters, '买过 FC27（起始日）', 'paid_from', 'date');
    const paidThrough = control(filters, '买过 FC27（截止日）', 'paid_through', 'date');
    const engaged = control(filters, '仅含近 90 天有互动的人', 'engaged', 'checkbox', true);
    engaged.parentElement.prepend(engaged);
    engaged.parentElement.classList.add('phase-campaign-check');

    const advDetails = node('details', undefined, 'camp-adv phase-campaign-receipts');
    advDetails.append(node('summary', '展开更多筛选（价值档、阶段、平台、国家、消费额）'));
    const advGrid = node('div', undefined, 'phase-form phase-campaign-form');
    const tier = control(advGrid, '价值档', 'tier', 'select', '', all([['high','高'],['ultra','超高'],['other','其他']]));
    const phase = control(advGrid, '阶段', 'stage', 'select', '', all(stages.slice(0, 4).map(key => [key, label(key)])));
    const platform = control(advGrid, '最近一单平台', 'platform', 'select', '', all(['PS','XBOX','PC'].map(key => [key,key])));
    const country = control(advGrid, '最近一单国家或地区代码', 'country', 'text');
    country.maxLength = 2;
    country.pattern = '[A-Za-z]{2}';
    country.placeholder = '例如 GB';
    const minDays = control(advGrid, '距末购至少（天）', 'min_days', 'number');
    const maxDays = control(advGrid, '距末购至多（天）', 'max_days', 'number');
    const spend = control(advGrid, '最低累计实付（USD）', 'min_spend', 'number');
    for (const input of [minDays, maxDays, spend]) input.min = '0';
    minDays.max = maxDays.max = '10000';
    spend.step = '0.01';
    advDetails.append(advGrid);
    filters.append(advDetails);

    const result = node('div', undefined, 'phase-campaign-result');
    result.setAttribute('aria-live', 'polite');

    const details = node('form', undefined, 'phase-form phase-campaign-form');
    details.hidden = true;
    const name = control(details, '活动名称', 'name', 'text');
    name.required = true;
    name.maxLength = 120;
    const slug = control(details, '标签后缀', 'slug', 'text');
    slug.required = true;
    slug.maxLength = 36;
    slug.pattern = '[a-z0-9]+(?:-[a-z0-9]+)*';
    slug.placeholder = '例如 winter-sale';
    const planned = control(details, '计划发送（北京时间）', 'planned_at', 'datetime-local');
    planned.required = true;
    const method = control(details, '导入方式', 'method', 'select', 'events',
      [['events','Events API + 手工补充'],['csv','全部手工导入']]);

    const guide = node('details', undefined, 'phase-guide');
    const steps = node('ol');
    for (const step of [
      '下载 Mamba 导入表（xlsx），在 Mamba 后台的「绑定标签」选择「活动」下的该活动标签。',
      '开启「覆盖导入」，选择「叠加标签」。',
      '关闭「设置为订阅」。',
      '关闭「导入后同步生成用户分组」。'
    ]) steps.append(node('li', step));
    guide.append(node('summary', 'Mamba 导入步骤'), steps, node('p',
      '导入表只填邮箱。Mamba 中原本没有的联系人会被建成「未订阅」，收不到群发。', 'hint'));

    wizardCard.append(wizHead, filters, result, details, guide);

    // 4. 活动账列表卡片
    const ledgerCard = node('section', undefined, 'camp-surface');
    const ledgerHead = node('div', undefined, 'camp-head');
    const ledgerTitle = node('div');
    ledgerTitle.append(node('h3', '活动账'), node('p', '点选卡片在下方查看回执与复盘；Mamba 发送时可按需叠加「近 90 天打开/点击」分组。'));
    const history = node('div', undefined, 'camp-list');
    ledgerHead.append(ledgerTitle, button('刷新活动账', event => campaignAction(event.currentTarget, refresh)));
    ledgerCard.append(ledgerHead, history);

    // 5. 一体化活动详情 & 复盘工作台
    const workspace = node('section', undefined, 'camp-surface');
    workspace.setAttribute('aria-live', 'polite');

    const renderLegacyOrRichReview = (outcomeEl, report) => {
      outcomeEl.replaceChildren();
      if (report.windows) {
        showCampaignReview(outcomeEl, report);
        return;
      }
      const stateText = {unsent: '待回填实际发送时间。', observing: '发送后 7 天还未结束。',
        coverage_missing: 'FS 订单数据尚未完整覆盖这 7 天。'};
      if (report.pending_members) outcomeEl.append(node('p',
        count(report.pending_members) + ' 人待核，未计入复盘。', 'hint'));
      if (report.state !== 'ready') {
        outcomeEl.append(node('p', stateText[report.state] || '复盘暂未就绪。', 'hint'));
        return;
      }
      outcomeEl.append(node('p', shanghaiTime(report.start) + ' 至 ' + shanghaiTime(report.end) + '（北京时间）', 'hint'));
      const metrics = node('div', undefined, 'camp-cells');
      const isCampaignCoupon = report.coupon_scope === 'campaign_coupon';
      const couponNote = isCampaignCoupon
        ? (report.coupon_orders == null ? '活动券核销数据未取得' : '按活动券核销与有效订单核对')
        : (report.unknown_coupon_orders ? '另有 ' + count(report.unknown_coupon_orders) + ' 单用券数据缺失。' : '') +
          '不可归因到本活动';
      const mk = (k, v, d, tone) => {
        const c = node('div', undefined, 'camp-cell phase-kpi');
        c.append(node('div', k, 'camp-cell-k'));
        const s = node('strong', v, 'camp-cell-v');
        if (tone) s.dataset.tone = tone;
        c.append(s, node('div', d, 'camp-cell-d'));
        return c;
      };
      metrics.append(
        mk('有效订单', count(report.orders), '名单内 FC27 订单'),
        mk('实付', amount(report.amount_usd), report.unknown_amount_orders ? '另有 ' + count(report.unknown_amount_orders) + ' 单金额缺失' : '有效订单', 'amber'),
        mk(isCampaignCoupon ? '使用活动券的订单' : '名单内使用任意券的订单', report.coupon_orders == null ? '未取得' : count(report.coupon_orders), couponNote, 'violet')
      );
      outcomeEl.append(metrics, node('p', report.utm_scope + '，按名单与时间窗口统计。', 'hint'));
      if (report.post_send_suppressed) outcomeEl.append(node('p',
        '发送后拉黑 ' + count(report.post_send_suppressed) + ' 人，已从复盘排除。', 'hint'));
    };

    const runReviewForTag = async (tag, triggerBtn, outcomeEl) => {
      const report = await campaignTask('campaign_review', {tag}, '正在计算活动复盘…');
      reviewCache.set(tag, report);
      renderLegacyOrRichReview(outcomeEl, report);
    };

    const renderWorkspace = () => {
      workspace.replaceChildren();
      const activeTag = customReviewTag || selectedTag;
      const item = currentItems.find(it => it.tag === activeTag) || null;

      if (!item && !customReviewTag) {
        workspace.append(node('h3', '活动工作台'), node('p', '暂无活动记录。点击上方「+ 新建活动」开始圈选人群，或在右上角按标签查询历史活动。', 'hint'));
        return;
      }

      if (!item && customReviewTag) {
        const head = node('div', undefined, 'camp-head');
        const info = node('div');
        info.append(node('h3', '按标签查询复盘'), node('div', undefined, 'camp-badges'));
        info.lastChild.append(makeBadge(customReviewTag, 'violet', true));
        const outcomeEl = node('div', undefined, 'phase-campaign-result');
        const refreshBtn = button('重新查询', event => campaignAction(event.currentTarget, () => runReviewForTag(customReviewTag, event.currentTarget, outcomeEl)), 'fs-btn fs-btn--primary');
        head.append(info, refreshBtn);
        workspace.append(head, outcomeEl);
        if (reviewCache.has(customReviewTag)) renderLegacyOrRichReview(outcomeEl, reviewCache.get(customReviewTag));
        return;
      }

      const head = node('div', undefined, 'camp-head');
      const titleBox = node('div');
      titleBox.append(node('h3', (item.actual_at ? '活动复盘 · ' : '待发活动 · ') + item.name));
      const badges = node('div', undefined, 'camp-badges');
      const tone = item.state === 'void' ? 'danger' : item.actual_at ? 'ok' : (item.state === 'attention' ? 'amber' : 'sky');
      badges.append(
        makeBadge(item.actual_at ? '已发送 ' + shanghaiTime(item.actual_at) : campaignStates[item.state], tone),
        makeBadge(item.tag, '', true),
        makeBadge(item.coupon_id || item.coupon_batch ? '带活动券' : '不带券')
      );
      if (item.mamba_id) badges.append(makeBadge('Mamba ' + item.mamba_id, 'violet', true));
      titleBox.append(badges);
      const actions = node('div', undefined, 'camp-bar-right');
      head.append(titleBox, actions);
      workspace.append(head);

      // 状态补充信息
      const summaryLine = node('p',
        '候选 ' + count(item.count) + ' 人，已导入或导出 ' + count(item.final_count) + ' 人，实发 ' +
        (item.sent_count == null ? '未回填' : count(item.sent_count) + ' 人') +
        '；API 已受理 ' + count(item.accepted) + '，手工名单 ' + count(item.manual) + '，排除 ' + count(item.excluded) +
        (item.unresolved ? '，待核原请求 ' + count(item.unresolved) : ''), 'hint');
      workspace.append(summaryLine);

      if (item.coupon_id || item.coupon_batch) {
        const couponRow = node('div', undefined, 'camp-badges');
        if (item.coupon_id) couponRow.append(makeBadge('活动券 ID ' + item.coupon_id, 'violet', true));
        if (item.coupon_batch) couponRow.append(makeBadge('活动券批次 ' + item.coupon_batch, 'violet', true));
        workspace.append(couponRow);
      }

      if (item.pending_requests?.length) {
        const pending = node('details', undefined, 'phase-guide');
        const ids = node('ul');
        for (const req of item.pending_requests) ids.append(node('li', req.source_id));
        pending.append(node('summary', '查看待核原请求'), ids);
        workspace.append(pending);
      }

      if (item.state === 'attention' && (!item.actual_at || item.unresolved)) {
        const isSent = Boolean(item.actual_at);
        const attn = node('div', undefined, 'camp-drawer');
        attn.append(
          node('p', isSent ? '实发后可只读核对 Mamba 原联系人标签。' : '继续时会先核对 Mamba 的原联系人和原请求。', 'hint'),
          button(isSent ? '只读核对原请求' : '继续核对与导入', event => campaignAction(event.currentTarget, async () => {
            await post('campaign_retry', {tag: item.tag});
            reviewCache.delete(item.tag);
            await refresh();
            status.textContent = '已加入队列，请刷新活动账查看结果。';
          }))
        );
        workspace.append(attn);
      }

      // 情况 A：未发送活动 -> 导出、UTM、回填发送结果、作废
      if (!item.actual_at) {
        if (item.state !== 'void' && item.utm_query) workspace.append(makeUtmStrip(item.utm_query));
        if (['ready', 'attention'].includes(item.state)) {
          if (item.manual) {
            for (const [format, title] of [['xlsx', '下载 Mamba 导入表（xlsx）'], ['csv', '下载待导入 CSV']]) {
              actions.append(button(title, event => campaignAction(event.currentTarget, async () => {
                const response = await post('campaign_export', {tag: item.tag, format});
                if (format === 'xlsx') downloadMambaWorkbook(response);
                else downloadMambaTags(response.items, item.tag + '.csv');
                if (response.filtered_count) status.textContent += ' 本次过滤 ' + count(response.filtered_count) + ' 人。';
                await refresh();
              })));
            }
          }
          const sentDrawer = node('div', undefined, 'camp-drawer');
          sentDrawer.append(node('h4', '回填发送结果'), node('p', 'Mamba 正式发出后填写，保存后立即开启 7 天和 14 天效果复盘。', 'hint'));
          const sentForm = node('form', undefined, 'phase-form phase-campaign-form');
          const actual = control(sentForm, '实际发送（北京时间）', 'actual_at', 'datetime-local');
          actual.required = true;
          const mambaInput = control(sentForm, 'Mamba 活动 ID（选填）', 'mamba_id', 'text');
          mambaInput.maxLength = 128;
          const sentCount = control(sentForm, '实发人数', 'sent_count', 'number');
          sentCount.required = true;
          sentCount.max = String(item.count);
          const couponId = control(sentForm, '活动券 ID（选填）', 'coupon_id', 'text');
          couponId.pattern = '[1-9][0-9]{0,19}';
          couponId.inputMode = 'numeric';
          const couponBatch = control(sentForm, '活动券批次（选填）', 'coupon_batch', 'text');
          couponBatch.maxLength = 128;
          const receiptPanel = node('details', undefined, 'phase-guide phase-campaign-receipts');
          receiptPanel.append(node('summary', '回填 Mamba 活动回执（选填）'));
          const receiptFields = node('div', undefined, 'phase-form phase-campaign-form');
          const inputs = campaignReceipts.map(([key, title]) => control(receiptFields, title + '（选填）', key, 'number'));
          for (const field of [sentCount, ...inputs]) field.min = '0';
          receiptPanel.append(receiptFields);
          sentForm.append(receiptPanel);
          formRun(sentForm, '回填发送结果', submit => campaignAction(submit, async () => {
            const receipts = Object.fromEntries(inputs.filter(input => input.value !== '')
              .map(input => [input.name, input.valueAsNumber]));
            await post('campaign_sent', {
              tag: item.tag, actual_at: actual.value + '+08:00',
              mamba_id: mambaInput.value.trim() || null, sent_count: sentCount.valueAsNumber,
              coupon_id: couponId.value.trim() || null, coupon_batch: couponBatch.value.trim() || null, receipts
            });
            reviewCache.delete(item.tag);
            await refresh();
          }));
          sentDrawer.append(sentForm);
          workspace.append(sentDrawer);
        }
        if (['queued', 'ready', 'attention'].includes(item.state)) {
          actions.append(button('作废未发活动', event => {
            if (!window.confirm('请确认已取消 Mamba 中的发送。作废 FS 活动将释放本场活动占用的邮件频率额度。')) return;
            return campaignAction(event.currentTarget, async () => {
              await post('campaign_void', {tag: item.tag});
              await refresh();
              status.textContent = '活动已作废，邮件频率额度已释放。';
            });
          }, 'fs-btn phase-danger'));
        }
        return;
      }

      // 情况 B：已发送活动 -> 补录 Mamba 回执抽屉 + 一体化复盘展示
      const outcomeEl = node('div', undefined, 'phase-campaign-result');
      const reviewBtn = button('复盘此活动', event => campaignAction(event.currentTarget, () => runReviewForTag(item.tag, event.currentTarget, outcomeEl)), 'fs-btn fs-btn--primary');
      const toggleReceiptBtn = button(receiptDrawerTag === item.tag ? '收起回执' : '补录 Mamba 回执', () => {
        receiptDrawerTag = receiptDrawerTag === item.tag ? null : item.tag;
        renderWorkspace();
      });
      actions.append(reviewBtn, toggleReceiptBtn);

      // 补录 Mamba 回执抽屉
      const receiptDrawer = node('div', undefined, 'camp-drawer');
      receiptDrawer.hidden = receiptDrawerTag !== item.tag;
      receiptDrawer.append(node('h4', '补录 Mamba 回执'), node('p', '按去重人数填写，五项比例自动除以实发人数 ' + count(item.sent_count) + '。', 'hint'));
      const recForm = node('form', undefined, 'phase-form phase-campaign-form');
      const fields = campaignReceipts.map(([key, title]) => {
        const field = control(recForm, title + '去重人数', key, 'number');
        field.min = '0';
        field.max = String(item.sent_count);
        if (item.receipts?.[key] != null) field.value = item.receipts[key];
        return field;
      });
      const linksLabel = node('label', '链接去重点击（选填，每行填链接和人数）');
      const links = node('textarea');
      links.rows = 3;
      links.placeholder = '/Fc-27/Coins.html 12';
      links.value = Object.entries(item.link_clicks ?? {}).map(([url, people]) => url + '\t' + people).join('\n');
      linksLabel.append(links);
      recForm.append(linksLabel);
      formRun(recForm, '保存 Mamba 回执', submit => campaignAction(submit, async () => {
        const receipts = Object.fromEntries(fields.filter(field => field.value !== '')
          .map(field => [field.name, field.valueAsNumber]));
        const lines = links.value.trim().split(/\r?\n/).filter(line => line.trim());
        const entries = lines.map(line => /^(.+?)\s+([0-9]+)$/.exec(line.trim()));
        if (entries.some(entry => !entry) || new Set(entries.map(entry => entry[1])).size !== entries.length)
          throw Error('campaign_receipt_links');
        const body = {tag: item.tag, receipts};
        if (lines.length || item.link_clicks != null)
          body.link_clicks = Object.fromEntries(entries.map(([, url, total]) => [url, Number(total)]));
        await post('campaign_receipts', body);
        receiptDrawerTag = null;
        reviewCache.delete(item.tag);
        await refresh();
        status.textContent = '已更新 Mamba 回执。';
      }));
      receiptDrawer.append(recForm);
      workspace.append(receiptDrawer);

      // 当前已录 Mamba 回执快览（未点复盘前也能直接看到最新回执状态）
      if (!reviewCache.has(item.tag)) {
        const snap = node('div', undefined, 'camp-cells');
        for (const [key, title] of campaignReceipts) {
          const val = item.receipts?.[key];
          const cell = node('div', undefined, 'camp-cell');
          cell.append(node('div', title, 'camp-cell-k'),
            node('strong', val == null ? '未取得' : count(val), 'camp-cell-v'));
          snap.append(cell);
        }
        outcomeEl.append(snap, node('p', '点击右上角「复盘此活动」拉取最新 GA4 进站与 7/14 天成交毛利。', 'hint'));
      } else {
        renderLegacyOrRichReview(outcomeEl, reviewCache.get(item.tag));
      }

      workspace.append(outcomeEl);
      if (item.utm_query) workspace.append(makeUtmStrip(item.utm_query));
    };

    const renderLedger = (items) => {
      currentItems = items || [];
      if (!currentItems.some(it => it.tag === selectedTag)) selectedTag = currentItems[0]?.tag || null;
      renderTopKpis();
      history.replaceChildren();
      if (!currentItems.length) {
        history.append(node('p', '暂无活动记录。', 'empty'));
        renderWorkspace();
        return;
      }
      for (const item of currentItems) {
        const isSelected = !customReviewTag && item.tag === selectedTag;
        const card = node('article', undefined, 'camp-card phase-campaign-entry');
        card.dataset.selected = String(isSelected);
        card.tabIndex = 0;
        const top = node('div', undefined, 'camp-card-top');
        const left = node('div');
        left.append(node('h4', item.name, 'camp-card-title'));
        const badges = node('div', undefined, 'camp-badges');
        const tone = item.state === 'void' ? 'danger' : item.actual_at ? 'ok' : (item.state === 'attention' ? 'amber' : 'sky');
        badges.append(
          makeBadge(item.actual_at ? '已发送' : campaignStates[item.state], tone),
          makeBadge(item.tag, '', true),
          makeBadge(item.actual_at ? '实发 ' + shanghaiTime(item.actual_at) : '计划 ' + shanghaiTime(item.planned_at))
        );
        left.append(badges);
        top.append(left, node('span', isSelected ? '● 当前查看' : '查看 ›', 'camp-card-ind'));

        const grid = node('div', undefined, 'camp-card-grid');
        const mkMini = (lbl, val, valTone) => {
          const m = node('div', undefined, 'camp-mini');
          m.append(node('span', lbl));
          const s = node('strong', val);
          if (valTone) s.dataset.tone = valTone;
          m.append(s);
          return m;
        };
        const deliv = item.receipts?.delivered;
        const opened = item.receipts?.opened;
        grid.append(
          mkMini('冻结名单', count(item.final_count) + ' / ' + count(item.count)),
          mkMini('Mamba 实发', item.sent_count == null ? '未回填' : count(item.sent_count) + ' 人'),
          mkMini(item.actual_at ? '送达率' : '当前状态',
            item.actual_at
              ? (deliv != null && item.sent_count ? mailRateFormat.format(deliv / item.sent_count) : '未取得')
              : campaignStates[item.state],
            item.actual_at && deliv != null ? 'ok' : ''),
          mkMini(item.actual_at ? '打开人数' : '导入方式',
            item.actual_at ? (opened == null ? '未取得' : count(opened)) : (item.manual ? '手工导出' : 'API'),
            item.actual_at && opened != null ? 'amber' : '')
        );
        card.append(top, grid);
        const activate = () => {
          customReviewTag = null;
          selectedTag = item.tag;
          quickInput.value = item.tag;
          renderLedger(currentItems);
        };
        card.addEventListener('click', activate);
        card.addEventListener('keydown', event => {
          if (event.key === 'Enter' || event.key === ' ') {
            event.preventDefault();
            activate();
          }
        });
        history.append(card);
      }
      renderWorkspace();
    };

    const refresh = async () => renderLedger((await read('campaigns')).items);

    quickForm.addEventListener('submit', event => {
      event.preventDefault();
      const tag = quickInput.value.trim();
      if (!tag) return;
      const hit = currentItems.find(it => it.tag === tag);
      if (hit) {
        customReviewTag = null;
        selectedTag = hit.tag;
      } else {
        customReviewTag = tag;
      }
      campaignAction(quickSubmit, async () => {
        const report = await campaignTask('campaign_review', {tag}, '正在计算活动复盘…');
        reviewCache.set(tag, report);
        renderLedger(currentItems);
      });
    });

    let preview = null;
    let filterVersion = 0;
    const filtersChanged = () => {
      filterVersion += 1;
      preview = null;
      details.hidden = true;
      result.replaceChildren();
    };
    filters.addEventListener('input', filtersChanged);
    formRun(filters, '预览人数', submit => campaignAction(submit, async () => {
      filtersChanged();
      const selection = {engaged: engaged.checked};
      for (const [key, input] of Object.entries({tier, stage: phase, platform, country, min_days: minDays,
        max_days: maxDays, min_spend: spend, paid_from: paidFrom, paid_through: paidThrough})) {
        if (input.value === '') continue;
        if (key === 'country') selection[key] = input.value.toUpperCase();
        else if (key === 'min_days' || key === 'max_days') selection[key] = input.valueAsNumber;
        else selection[key] = input.value;
      }
      if ('min_days' in selection && 'max_days' in selection && selection.min_days > selection.max_days) {
        status.textContent = '距末购至少天数应小于或等于至多天数。';
        return;
      }
      const version = filterVersion;
      const answer = await campaignTask('campaign_preview', {filters: selection}, '正在计算候选人数…',
        () => version === filterVersion);
      if (!answer || version !== filterVersion) return;
      preview = {selection, fingerprint: answer.fingerprint};
      const box = node('div', undefined, 'camp-preview-box');
      box.append(
        node('h4', '候选人数 ' + count(answer.count) + ' 人'),
        node('div', count(answer.count) + ' 人', 'camp-preview-num'),
        node('p', '订单数据截止 ' + shanghaiTime(answer.as_of) + '（北京时间）', 'hint')
      );
      if (answer.engagement) box.append(node('p', 'FS 互动近似口径为' + answer.engagement + '。', 'hint'));
      const reasons = Object.entries(answer.excluded);
      if (reasons.length) {
        const chips = node('div', undefined, 'camp-badges');
        for (const [reason, total] of reasons) {
          chips.append(makeBadge((campaignReasons[reason] ?? reason) + ' ' + count(total) + ' 人'));
        }
        box.append(chips);
      }
      result.append(box);
      details.hidden = !answer.count;
    }));
    formRun(details, '准备导入名单', submit => campaignAction(submit, async () => {
      if (!preview) return;
      const created = await campaignTask('campaign_prepare', {name: name.value, slug: slug.value, planned_at: planned.value + '+08:00',
        method: method.value, filters: preview.selection, fingerprint: preview.fingerprint}, '正在核对导入名单…');
      details.reset();
      filtersChanged();
      if (created?.tag) selectedTag = created.tag;
      wizardOpen = false;
      wizardCard.hidden = true;
      toggleWizardBtn.textContent = '+ 新建活动';
      await refresh();
      status.textContent = '已加入队列。可刷新活动账查看处理结果。';
    }));

    renderLedger(currentItems);
    shell.append(actionBar, kpiGrid, wizardCard, ledgerCard, workspace);
    content.replaceChildren(shell);
  }
  function selectZone(key, mode, focus = false) {
    if (key === 'review') {
      key = 'grants';
      if (!mode) mode = 'ready';
    }
    if (!(key in zoneModes) || bulkPending || busy.size) return;
    zone = key;
    if (mode) zoneModes[key] = mode;
    const panel = get('zone-' + key);
    for (const tab of document.querySelectorAll('[data-zone-tab]')) {
      const selected = tab.dataset.zoneTab === zone;
      tab.setAttribute('aria-selected', String(selected));
      tab.tabIndex = selected ? 0 : -1;
      get(tab.getAttribute('aria-controls')).hidden = !selected;
      if (selected && tab.scrollIntoView) tab.scrollIntoView({inline: 'nearest', block: 'nearest'});
    }
    const selected = view();
    for (const tab of panel.querySelectorAll('.zone-modes button')) {
      tab.setAttribute('aria-pressed', String(tab.dataset.zoneMode === selected));
    }
    get('phase-dispatched-form').closest('section').hidden = selected !== 'dispatched';
    get('phase-recommendations').hidden = selected !== 'ready';
    get('zone-effect-filters').hidden = selected !== 'contact_effect';
    get('config-form').closest('section').hidden = selected !== 'candidate_config';
    (panel.querySelector('[data-zone-host]') || get('zone-view-pool')).append(get('zone-shared-view'));
    if (focus) panel.focus();
    offset = 0;
    load();
  }
  async function load() {
    if (!manual && (document.hidden || get('app').hidden)) return;
    const request = ++sequence;
    const current = view();
    const paged = ['groups', 'review', 'manual', 'delivery'].includes(current);
    const fields = paged ? {offset} : current === 'effect' ? {days: windowDays} :
      current === 'contact_effect' ? effectFields() : {};
    if (current === 'delivery' && deliverySource) fields.source = deliverySource;
    clearInterval(readyTimer);
    pending = true;
    more.disabled = true;
    more.hidden = true;
    status.textContent = '正在读取…';
    content.replaceChildren();
    if (current === 'overview') overview.setAttribute('aria-busy', 'true');
    if (current === 'overview') {
      Promise.allSettled([read('email_config'), read('email_records'), read('mamba_sync')]).then(items => {
        if (request === sequence) showHealth(...items.map(item => item.value));
      });
    }
    if (current === 'ready') {
      recommendations.setAttribute('aria-busy', 'true');
      recommendations.replaceChildren(node('p', '正在读取四档推荐…', 'hint'));
      const limit = recommendationLimit === 'all' ? 'all' : Number(recommendationLimit);
      backgroundTask('recommendations', {limit}, () => request === sequence).then(data => {
        if (data && request === sequence) renderRecommendations(data);
      }).catch(() => {
        if (request === sequence) recommendations.replaceChildren(node('p', '四档推荐暂不可用，请刷新。', 'phase-alert'));
      }).finally(() => {
        if (request === sequence) recommendations.setAttribute('aria-busy', 'false');
      });
    }
    if (!manual) {
      backgroundTask('zone', {}, () => request === sequence).then(data => {
        if (!data || request !== sequence) return;
        updateTodo(data);
        if (current === 'overview') return Promise.all([
          read('contact_effect', {days: 14}).catch(() => null),
          read('email_funnel', {days: 7, period: 'week'}).catch(() => null)
        ]).then(([effect, funnel]) => {
          if (request === sequence) overviewCards(data, effect, funnel);
        });
      }).catch(() => {});
    }
    try {
      if (current === 'overview') {
        const parts = await Promise.allSettled([read('groups'), read('rules'), read('config')]);
        const [groups, rules, config] = parts.map(part => part.value);
        const coupons = await readMatrixCoupons(rules?.items ?? [], null);
        if (request !== sequence) return;
        renderOverview(groups, rules, config, coupons);
        status.textContent = parts.some(part => part.status === 'rejected') ? '部分概览资料读取失败，请刷新。' : '';
        return;
      }
      if (current === 'email') {
        const [config, receipts] = await Promise.all([read('email_config'), read('email_records').catch(() => null)]);
        if (request === sequence) {
          showEmail(config, receipts);
          status.textContent = '';
        }
        return;
      }
      if (current === 'mid_effects') {
        const data = await backgroundTask('mid_effects', {as_of: midDate, period: midPeriod}, () => request === sequence);
        if (data && request === sequence) {
          showMidEffects(data);
          status.textContent = '';
        }
        return;
      }
      if (['dispatched', 'outreach', 'candidate_config', 'manual_grant'].includes(current)) {
        if (current === 'manual_grant') searchCustomers(content, 'grant');
        if (current === 'outreach') loadOutreach();
        status.textContent = '';
        return;
      }
      let funnel = null;
      if (current === 'contact_effect' && fields.channel === 'email_auto') {
        const {channel, ...window} = fields;
        funnel = read('email_funnel', window).catch(() => null);
        if (window.tier === 'mid') {
          const [email, all] = await Promise.all([funnel, read('contact_effect', {days: fields.days})]);
          if (request === sequence) {
            content.replaceChildren(overallCard(all), emailFunnel(email));
            status.textContent = '';
          }
          return;
        }
      }
      const [data, email] = await Promise.all([
        current === 'ready' ? readReady() : read(current === 'templates' ? 'rules' : current, fields), funnel
      ]);
      if (request !== sequence) return;
      status.textContent = '';
      if (current === 'groups') pageGroups(data);
      else if (current === 'config') pageConfig(data);
      else if (current === 'rules') pageRules(data);
      else if (current === 'effect') pageEffect(data);
      else if (current === 'contact_effect') showContactEffects(data, email);
      else if (current === 'mamba_sync') showMambaSync(data);
      else if (current === 'campaigns') showCampaigns(data);
      else if (current === 'templates') showTemplates(data);
      else if (current === 'ready') pageReady(data);
      else pageQueue(data);
      next = data.next_offset ?? null;
      more.hidden = current === 'groups' || next === null;
    } catch (error) {
      if (request === sequence) status.textContent = '读取失败。' + error.message;
    } finally {
      if (request === sequence) {
        pending = false;
        more.disabled = false;
        if (current === 'overview') overview.setAttribute('aria-busy', 'false');
      }
    }
  }
  get('phase-refresh').addEventListener('click', () => { if (!bulkPending) { offset = 0; load(); } });
  more.addEventListener('click', () => { if (!pending && next !== null) { offset = next; load(); } });
  if (manual) load();
  else {
    setupOutreach();
    setupEffects();
    searchCustomers(get('zone-customer-search'));
    setupDispatchedList();
    get('phase-decision-recovery').addEventListener('click', recoverDecision);
    document.addEventListener('fs-tracking-private-clear', () => {
      sequence++;
      showDecisionRecovery(null);
      clearInterval(readyTimer);
      for (const id of ['phase-confirm-dialog', 'phase-remove-dialog', 'phase-grant-dialog']) {
        const dialog = get(id);
        dialog.onclose = null;
        if (dialog.open) dialog.close();
      }
      get('phase-confirm-offers').replaceChildren();
      get('phase-grant-copy').textContent = '';
      get('phase-whatsapp-today').textContent = '';
      outreach.removeAttribute('aria-busy');
      outreachStatus.textContent = '';
      renderOutreach([]);
      grantRequests.clear();
      recommendations.replaceChildren();
      overview.replaceChildren();
      get('zone-health').replaceChildren();
      get('zone-health').hidden = true;
      get('zone-overview-cards').replaceChildren();
      get('zone-email-settings').replaceChildren();
      get('zone-email-receipts').replaceChildren();
      searchCustomers(get('zone-customer-search'));
      updateTodo({ready: null, pending: null, manual: null, whatsapp_today: {count: null, limit: 20}});
      content.replaceChildren();
      status.textContent = '';
    });
    document.addEventListener('fs-tracking-private-ready', () => selectZone(zone));
    const tabs = [...document.querySelectorAll('[data-zone-tab]')];
    for (const tab of tabs) tab.onclick = () => selectZone(tab.dataset.zoneTab);
    document.querySelector('.zone-tabs').addEventListener('keydown', event => {
      const index = tabs.indexOf(document.activeElement);
      const nextTab = {Home: 0, End: tabs.length - 1, ArrowLeft: (index + tabs.length - 1) % tabs.length,
        ArrowRight: (index + 1) % tabs.length}[event.key];
      if (nextTab === undefined) return;
      event.preventDefault();
      tabs[nextTab].focus();
    });
    document.querySelectorAll('[data-zone-jump]').forEach(control => {
      control.onclick = () => selectZone(control.dataset.zoneJump, control.dataset.zoneMode, true);
    });
    document.querySelectorAll('.zone-modes [data-zone-mode]').forEach(control => {
      control.onclick = () => selectZone(zone, control.dataset.zoneMode);
    });
    if (['#vip-performance', '#vip-history'].includes(location.hash)) {
      zone = 'customers';
      get('vip-history').open = true;
    }
  }
})();
