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
  const moneyFormat = new Intl.NumberFormat('en-US', {style: 'currency', currency: 'USD'});
  const numberFormat = new Intl.NumberFormat('zh-CN');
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
    ultra: '超高', high: '高', recent: '近期', silent: '沉默', lost: '流失', long_lost: '长期流失',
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
    manual_coupon: '手动发券', whatsapp: 'WhatsApp', email: 'Email', other: '其他'
  };
  const label = value => labels[value] || value || '—';
  let offset = 0;
  let next = null;
  let windowDays = 30;
  let sequence = 0;
  let pending = false;
  const view = () => manual ? 'manual' : get('phase-view').value;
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
  async function read(name, fields = {}) {
    const args = new URLSearchParams({mode: 'hermes', structure: 'customer_tracking', view: 'phase_' + name, ...fields});
    return fetchJson(API + '?' + args);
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
  function table(headings, rows, name = headings.join('、'), rowHeaders = false) {
    if (!rows.length) return node('p', '暂无条目', 'hint');
    const wrapper = node('div', undefined, 'phase-table');
    wrapper.tabIndex = 0;
    wrapper.setAttribute('role', 'region');
    wrapper.setAttribute('aria-label', name);
    const grid = node('table');
    const thead = node('thead');
    const header = node('tr');
    for (const title of headings) {
      const th = node('th', title);
      th.scope = 'col';
      header.append(th);
    }
    thead.append(header);
    const body = node('tbody');
    for (const row of rows) {
      const tr = node('tr');
      for (const [index, value] of row.entries()) {
        const td = node(rowHeaders && index === 0 ? 'th' : 'td');
        if (td.tagName === 'TH') td.scope = 'row';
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
  function kpi(title, value, note) {
    const card = node('div', undefined, 'phase-kpi');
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
        '沉默或流失 ' + count(membership(tier, row => ['silent', 'lost', 'long_lost'].includes(row.stage))) + ' 人')),
      kpi('待你确认', ready, '当前待发区 · 发放前会再次核验'));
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
        return [open, label(row.override_tier || row.tier), label(row.stage), label(row.customer_type),
          '$' + row.amount_usd + (row.unknown_amount_orders ? ' · ' + row.unknown_amount_orders + ' 笔金额未知' : ''),
          row.case_status === 'pending_identity' ? '身份待核' : row.owner || '未分配',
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
      return [...names, open];
    });
    content.replaceChildren(table(['价值档', '阶段', '新老客', '人数'], groups, '分组名单'), results);
    showPage(data);
  }
  async function customer(id, target = content.querySelector('.phase-detail')) {
    target.dataset.customer = id;
    const active = sequence;
    try {
      const data = await read('customer', {id});
      if (active !== sequence || !target.isConnected || target.dataset.customer !== id) return;
      const row = data.customer;
      const refresh = () => customer(id, target);
      target.replaceChildren(node('h3', row.email || row.customer_id),
        table(['事件时间', '阶段', '配置', '状态'], data.timeline.map(e =>
          [e.at, label(e.stage), 'v' + e.config_version, e.status])),
        table(['记录时间', '操作人', '联系渠道', '跟进记录'], data.contacts.map(e =>
          [e.at, e.actor, e.channel ? label(e.channel) : '—', e.notes || e.reason || label(e.event)])));
      if (row.email && data.viewer) target.append(manualGrantForm(row, data.manual_coupons || [], data.viewer));
      const c = data.case;
      if (c?.case_id) {
        const form = node('form', undefined, 'phase-form');
        const owner = control(form, '负责人账号', 'owner', 'text', c.owner);
        owner.maxLength = 64;
        formRun(form, '改派', submit => write(submit, 'owner',
          {request_id: requestId(), customer_id: id, expected: c.owner, value: owner.value.trim() || null},
          refresh));
        target.append(form);
        const follow = node('form', undefined, 'phase-form');
        const notes = control(follow, '跟进备注', 'notes', 'text', '');
        notes.required = true;
        notes.maxLength = 1000;
        const touched = control(follow, '已联系客户', 'contacted', 'checkbox', false);
        const channel = control(follow, '联系渠道', 'channel', 'text', 'other',
          [['whatsapp', 'WhatsApp'], ['email', 'Email'], ['other', '其他']]);
        channel.disabled = true;
        touched.addEventListener('change', () => { channel.disabled = !touched.checked; });
        formRun(follow, '保存跟进', submit => write(submit, 'feedback', {
          request_id: requestId(), customer_id: id, case_id: c.case_id, notes: notes.value,
          event: touched.checked ? 'contacted' : 'feedback',
          ...(touched.checked ? {contacted_at: new Date().toISOString(), channel: channel.value} : {})
        }, async () => {
          if (target.id === 'phase-outreach-detail' && touched.checked) {
            get('phase-outreach-rows').replaceChildren();
            outreachStatus.textContent = '已记录联系。请重新查看名单。';
          }
          const groups = await read('groups');
          if (active === sequence) whatsappToday(groups.whatsapp_today);
          await refresh();
        }));
        target.append(follow, button('领取给我', event => write(event.currentTarget, 'feedback', {
          request_id: requestId(), customer_id: id, case_id: c.case_id, event: 'claim'
        }, refresh)));
      } else if (row.email_conflict) {
        target.append(node('p', '多个客户记录共用同一邮箱，身份待核。', 'phase-alert'));
      } else if (c?.status === 'pending_identity' || (c?.status === 'unlinked' && Number(row.amount_usd) >= 500)) {
        if (c.status === 'pending_identity') target.append(node('p', '案件归属待核，联系证据缺失。', 'phase-alert'));
        const form = node('form', undefined, 'phase-form');
        const choices = data.matching_cases.length ? data.matching_cases.map(value => [value, value]) : [['', '为已核邮箱新建案件']];
        const selection = control(form, '按已核邮箱选择案件', 'case', 'text', choices[0][0], choices);
        formRun(form, c.status === 'unlinked' ? '开启跟进' : '确认案件归属', submit => write(submit, 'case', {
          request_id: requestId(), customer_id: id, case_id: selection.value || null
        }, refresh));
        target.append(form);
      }
      const tier = node('form', undefined, 'phase-form');
      const value = control(tier, '名单展示档位', 'tier', 'text', data.display_tier || '',
        [['', '使用系统档位'], ['high', '高'], ['ultra', '超高']]);
      formRun(tier, '保存展示档位', submit => write(submit, 'tier', {
        request_id: requestId(), customer_id: id, expected: data.display_tier, value: value.value || null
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
  function pageQueue(data) {
    const current = view();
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
      let state = label(display.state || row.state);
      if (row.identity_status === 'pending_identity') {
        state += ' · ' + label(row.identity_status);
        if (row.identity_reason) state += '：' + label(row.identity_reason);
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
      const source = row.source === 'manual' ? [label('manual_coupon'), row.actor].filter(Boolean).join(' · ')
        : '规则 ' + row.rule_id;
      return [row.email, source, state, decision || '尚无审核记录', display.review_day || '—', receipt, row.batch || '—', evidence, actions];
    });
    content.replaceChildren(table(['收件邮箱', '发券来源', '当前状态', '最近审核决定及原因', '最早重审日', '原任务登记（北京时间）', '原批次', '复核依据', '操作'], rows));
  }
  function ruleForm(rule = {}) {
    const form = node('form', undefined, 'phase-form');
    const ident = control(form, '规则 ID', 'id', 'text', rule.id || '');
    ident.required = true;
    ident.readOnly = Boolean(rule.id);
    ident.maxLength = 128;
    const tier = control(form, '价值档', 'tier', 'text', rule.tier || 'high',
      [['high', '高'], ['ultra', '超高']]);
    const stage = control(form, '阶段', 'stage', 'text', rule.stage || 'silent',
      [['silent', '沉默'], ['lost', '流失'], ['long_lost', '长期流失']]);
    const type = control(form, '新老客条件', 'type', 'text', rule.customer_type || '',
      [['', '不限'], ['new', '新客'], ['old', '老客']]);
    const priority = control(form, '优先级', 'priority', 'number', rule.priority ?? 100);
    const quota = control(form, '每日额度', 'daily_quota', 'number', rule.daily_quota ?? 1);
    const coupon = control(form, '定向券 ID', 'coupon_id', 'number', rule.coupon_id || '');
    const owner = control(form, '规则分配账号', 'owner', 'text', rule.owner || '');
    const alert = control(form, '待跟进预警', 'alert', 'checkbox', rule.alert || false);
    const enabled = control(form, '启用规则', 'enabled', 'checkbox', rule.enabled || false);
    priority.min = '0';
    quota.min = '1';
    coupon.min = '1';
    owner.maxLength = 64;
    formRun(form, '保存规则', submit => write(submit, 'rule', {
      id: ident.value.trim(), expected_version: rule.version ?? 0, tier: tier.value, stage: stage.value,
      customer_type: type.value || null, priority: Number(priority.value), daily_quota: Number(quota.value),
      coupon_id: coupon.value ? Number(coupon.value) : null, owner: owner.value.trim() || null,
      alert: alert.checked, enabled: enabled.checked
    }));
    return form;
  }
  function pageRules(data) {
    status.textContent = data.dispatch_enabled ? '派发器运行已启用' : '派发器尚未启用';
    const list = data.items.map(rule => {
      const card = node('details', undefined, 'phase-rule');
      card.append(node('summary', rule.id + ' · ' + label(rule.tier) + '/' + label(rule.stage)
        + (rule.enabled ? ' · 启用' : ' · 停用')), ruleForm(rule));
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
    section.append(...list, create);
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
    get('phase-view').disabled = get('phase-refresh').disabled = true;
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
      get('phase-view').disabled = get('phase-refresh').disabled = false;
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
    const headers = ['邮箱', '派发状态', '登记状态', '派发时间（北京时间）', '价值档',
      '优惠券', '优惠', '有效期', '原批次', '原任务号', '账本条目'];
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
    get('phase-scope').addEventListener('click', () => {
      if (get('phase-panel').hidden) clear();
      refreshToday();
    });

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
        const previewRows = rows.map(([email, dispatched, registration, ...details]) => {
          const recipient = node('div');
          recipient.append(node('span', email), node('div', dispatched + '，' + registration, 'hint'));
          return [recipient, ...details];
        });
        results.replaceChildren(table(['邮箱与状态', ...headers.slice(3)], previewRows, day + ' 已派发客户名单', true));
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
    const list = items.map(row => {
      const phone = node('div');
      phone.append(node('span', row.phone || phoneLabels[row.phone_status] || '—'));
      if (row.phone) {
        if (row.phone_status === 'needs_review') phone.append(node('p', phoneLabels.needs_review, 'hint'));
        phone.append(button('复制号码', copyContact(row.phone, '已复制号码。')));
      }
      const message = node('div');
      if (row.wait_for_coupon) message.textContent = '等待发券回执';
      else if (row.body && row.body !== '暂无文案') {
        const details = node('details');
        details.append(node('summary', '查看文案'));
        if (row.subject) details.append(node('p', row.subject));
        details.append(node('p', row.body, 'phase-outreach-body'));
        message.append(details, button('复制文案', copyContact(
          [row.subject, row.body].filter(Boolean).join('\n\n'), '已复制文案。')));
      } else message.textContent = '暂无文案';
      return [button(row.email, () => customer(row.customer_id, detail)), phone, row.country,
        localTime(row), label(row.channel), row.strategy_zh, message, couponStatus(row),
        row.owner, row.last_contact_date];
    });
    delete detail.dataset.customer;
    detail.replaceChildren();
    get('phase-outreach-rows').replaceChildren(...(list.length ? [
      table(['邮箱', '手机号', '国家', '客户当地时间', '推荐渠道', '召回策略', '文案', '券状态',
        '负责人', '上次联系日'], list, '人工触达名单', true)
    ] : []));
  }
  async function exportOutreach(control, download = true) {
    control.disabled = true;
    const active = sequence;
    const feedback = download ? status : outreachStatus;
    if (!download) {
      outreach.hidden = false;
      outreach.setAttribute('aria-busy', 'true');
      renderOutreach([]);
    }
    feedback.textContent = '正在核对本周联系名单…';
    try {
      const data = await post('outreach_export', {limit: outreachLimit === 'all' ? 'all' : Number(outreachLimit)});
      if (active !== sequence || document.hidden || get('app').hidden || get('phase-panel').hidden) return;
      const headers = ['档位', '阶段', '新老客', '档内排名', '推荐分', '理由', '邮箱', 'FC27 累计消费 USD',
        '购买日数', '距末单天数', '末单时间（北京时间）', '拟发券', '状态', '负责人', '上次联系日', '来源',
        '手机号（E.164 或待核）', '号码状态', '国家', '客户当地时间', '推荐渠道', '召回策略', '邮件标题', '文案', '券状态'];
      if (!download) {
        renderOutreach(data.items);
        feedback.textContent = data.items.length ? '共 ' + count(data.items.length) + ' 人。' : '暂无符合条件的客户。';
        return;
      }
      const sources = {recommendation: '规则推荐', stock: '存量重点', decision: '需你判断', granted: '原发券回执'};
      const rows = data.items.map(row => [label(row.tier), label(row.stage), label(row.customer_type), row.rank,
        row.score, row.reason, row.email, row.amount_usd, row.purchase_days, row.days_since_last_paid,
        shanghaiTime(row.last_paid_at), couponText(row.coupon), row.state === 'stock' ? '尚未入队' : label(row.state),
        row.owner, row.last_contact_date, sources[row.source], row.phone, phoneLabels[row.phone_status] || '已核',
        row.country, localTime(row), label(row.channel), row.strategy_zh, row.wait_for_coupon ? '' : row.subject,
        row.wait_for_coupon ? '等待发券回执' : row.body, couponStatus(row)]);
      window.fsTrackingDownloadCsv(headers, rows, 'FC27-人工触达-' + data.week + '.csv');
      status.textContent = '已导出 ' + count(rows.length) + ' 人。';
    } catch {
      if (active === sequence) feedback.textContent = '暂时无法核对人工触达名单，请稍后重试。';
    } finally {
      control.disabled = false;
      if (!download && active === sequence) outreach.setAttribute('aria-busy', 'false');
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
    const csvSize = control(filters, '人工触达每档', 'outreach-limit', 'text', outreachLimit,
      [['10', '前 10 人'], ['20', '前 20 人'], ['all', '全部']]);
    csvSize.onchange = () => { outreachLimit = csvSize.value; };
    const preview = button('查看人工触达名单', event => exportOutreach(event.currentTarget, false));
    const csv = button('导出本周人工触达 CSV', event => exportOutreach(event.currentTarget));
    filters.append(preview, csv);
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
          return [customer, label(row.tier), label(row.stage), spend, evidence, couponDetails(row.coupon, row.rule_id), timing];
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
  async function load() {
    if (!manual && (document.hidden || get('app').hidden || get('phase-panel').hidden)) return;
    const request = ++sequence;
    const current = view();
    const paged = ['groups', 'review', 'manual', 'delivery'].includes(current);
    const fields = paged ? {offset} : current === 'effect' ? {days: windowDays} : {};
    clearInterval(readyTimer);
    pending = true;
    more.disabled = true;
    more.hidden = true;
    status.textContent = '正在读取…';
    content.replaceChildren();
    if (overview) overview.setAttribute('aria-busy', 'true');
    if (recommendations) {
      recommendations.setAttribute('aria-busy', 'true');
      recommendations.replaceChildren(node('p', '正在读取四档推荐…', 'hint'));
      const limit = recommendationLimit === 'all' ? 'all' : Number(recommendationLimit);
      post('recommendations', {limit}).then(data => {
        if (request === sequence) renderRecommendations(data);
      }).catch(() => {
        if (request === sequence) recommendations.replaceChildren(node('p', '四档推荐暂不可用，请刷新。', 'phase-alert'));
      }).finally(() => {
        if (request === sequence) recommendations.setAttribute('aria-busy', 'false');
      });
    }
    const main = current === 'ready' ? readReady() : read(current, fields);
    const related = manual ? [] : [
      current === 'groups' ? main : read('groups'),
      current === 'rules' ? main : read('rules'),
      current === 'config' ? main : read('config'),
    ];
    try {
      const [res, ...parts] = await Promise.allSettled([main, ...related]);
      if (request !== sequence) return;
      status.textContent = '';
      if (overview) {
        const [groups, rules, config] = parts.map(part => part.value);
        const coupons = await readMatrixCoupons(rules?.items ?? [], current === 'ready' ? res : null);
        if (request !== sequence) return;
        renderOverview(groups, rules, config, coupons);
        overview.setAttribute('aria-busy', 'false');
      }
      if (res.status === 'rejected') throw res.reason;
      const data = res.value;
      if (current === 'groups') pageGroups(data);
      else if (current === 'config') pageConfig(data);
      else if (current === 'rules') pageRules(data);
      else if (current === 'effect') pageEffect(data);
      else if (current === 'ready') pageReady(data);
      else pageQueue(data);
      next = data.next_offset ?? null;
      more.hidden = current === 'groups' || next === null;
      if (parts.some(part => part.status === 'rejected')) {
        status.textContent = [status.textContent, '概览有资料未能读取，请刷新。'].filter(Boolean).join(' ');
      }
    } catch (error) {
      if (request === sequence) status.textContent = '读取失败。' + error.message;
    } finally {
      if (request === sequence) {
        pending = false;
        more.disabled = false;
        if (overview) overview.setAttribute('aria-busy', 'false');
      }
    }
  }
  get('phase-refresh').addEventListener('click', () => { if (!bulkPending) { offset = 0; load(); } });
  more.addEventListener('click', () => { if (!pending && next !== null) { offset = next; load(); } });
  if (manual) load();
  else {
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
      outreach.hidden = true;
      outreach.removeAttribute('aria-busy');
      outreachStatus.textContent = '';
      renderOutreach([]);
      grantRequests.clear();
      recommendations.replaceChildren();
      overview.replaceChildren();
      content.replaceChildren();
      status.textContent = '';
    });
    get('phase-view').addEventListener('change', () => { offset = 0; load(); });
    get('phase-scope').addEventListener('click', () => {
      if (bulkPending) return;
      get('vip-week-panel').hidden = true;
      get('phase-panel').hidden = false;
      get('app').classList.add('phase-current');
      for (const item of get('vip-scopes').querySelectorAll('button')) {
        item.setAttribute('aria-pressed', String(item === get('phase-scope')));
      }
      offset = 0;
      load();
    });
  }
})();
