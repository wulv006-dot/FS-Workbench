(() => {
  "use strict";
  const prefix = location.pathname.replace(/\/(?:index|models|updates)\.html$|\/$/, "");
  const $ = id => document.getElementById(id);

  const state = {
    csrf: "",
    owner: "",
    role: "",
    shared: false,
    auth: false,
    canWrite: false,
    schedulerEnabled: false,
    challenge: "",
    config: null,
    linkage: null,
    receipts: [],
    plan: null,
    selectedIds: new Set(),
    filter: "all",
    busy: false,
    pollTimer: null,
  };

  const errorText = {
    CARD_COMPOSED_ADMIN: "已用同卡原图合成",
    CARD_COMPOSED_SOURCE: "已用球员库肖像合成",
    CARD_FIELDS_INCOMPLETE: "合图所需的评分、位置或属性不完整",
    CARD_ART_UNAVAILABLE: "同卡肖像暂不可用，待补图",
    CARD_FONT_UNAVAILABLE: "合图字体不可用",
    CARD_ART_MISMATCH: "合图素材与球员卡身份不一致",
    AWAITING_FULL_CARD: "等待完整卡图，属性和图标均未提交。",
    AUTH_REQUIRED: "请先连接或登录后台账号。",
    WRITE_DISABLED: "当前环境未开启动态更新写入开关或存在停写标记（STOP_WRITES）。",
    PLAN_STALE: "此预览已失效，请重新点击「立即检查变更」。",
    DYNAMIC_CONFIG_CHANGED: "跟踪设置已变更，请重新检查并核对差异。",
    DYNAMIC_SOURCE_CHANGED: "球员库数据已变化，请重新检查。",
    DYNAMIC_MODEL_CHANGED: "后台模型与已核对的差异不一致，请重新检查。",
    PLAN_BLOCKED: "存在未决锁定或阻断项，不能确认执行。",
    DYNAMIC_VERSIONS_EMPTY: "请至少保留一个跟踪版本后再检查变更。",
    DYNAMIC_VERSIONS_INVALID: "版本名称无效或数量超限。",
    DYNAMIC_CONFIG_INVALID: "配置参数无效，请检查时间和开关。",
    PLAYER_DATABASE_UNAVAILABLE: "8001 球员数据站暂不可用，请稍后再试。",
    SOURCE_EXPORT_FAILED: "读取 8001 完整球员属性导出失败，请稍后重试。",
    SOURCE_TRANSPORT_UNVERIFIED: "球员库 HTTP 来源未经批准，已阻断。",
    UNRESOLVED_IMPORT: "存在未完成的同球员写入任务，请先核对原任务。",
    LEGACY_UNRESOLVED: "存在旧端未决任务锁定，请先核对。",
    BACKEND_AUTH_UNAVAILABLE: "FS 后台会话暂不可用，请稍后重新连接。",
  };

  const conflictLabels = {
    FUTBIN_ID_MISSING: "后台模型缺少有效 FUTBIN ID",
    AMBIGUOUS_MODEL_FUTBIN_ID: "后台存在多个相同 FUTBIN ID 模型",
    AMBIGUOUS_SOURCE_FUTBIN_ID: "8001 数据站存在重复 FUTBIN ID",
    SOURCE_CARD_NOT_FOUND: "8001 数据站未找到对应卡片",
    VERSION_MISMATCH: "后台模型 Version 与数据站不一致",
    TITLE_VERSION_MISMATCH: "后台模型标题版本与数据站不一致",
    MODEL_IDENTITY_CHANGED: "后台实时模型身份已变化",
    MODEL_BASEPROP_MISSING: "后台模型缺少属性结构",
  };

  function labelError(code) {
    return errorText[code] || String(code || "请求失败");
  }

  function labelConflict(reason) {
    if (conflictLabels[reason]) return conflictLabels[reason];
    if (String(reason || "").startsWith("UNRESOLVED_ATTRIBUTE:")) {
      return "后台属性下拉缺少选项（" + String(reason).slice("UNRESOLVED_ATTRIBUTE:".length) + "）";
    }
    return reason ? labelError(reason) : "身份核对未通过";
  }

  function node(tag, text, cls) {
    const el = document.createElement(tag);
    if (text !== undefined && text !== null) el.textContent = String(text);
    if (cls) el.className = cls;
    return el;
  }

  function setMsg(id, text, cls = "muted") {
    const el = $(id);
    if (!el) return;
    el.className = cls;
    el.textContent = String(text);
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function fmtTime(iso) {
    if (!iso) return "—";
    try {
      const dt = new Date(iso);
      if (Number.isNaN(dt.getTime())) return String(iso);
      return dt.toLocaleString("zh-CN", { hour12: false });
    } catch {
      return String(iso);
    }
  }

  function planExpired(plan) {
    return !!plan?.expires_at && Date.parse(plan.expires_at) <= Date.now();
  }

  let recovering = null;
  async function recoverSession() {
    if (recovering) return recovering;
    recovering = (async () => {
      const prevOwner = state.owner;
      const data = await api("/api/bootstrap");
      if (prevOwner && prevOwner !== data.owner) throw new Error("登录身份已变化，请刷新页面。");
      applyBootstrap(data);
      if (state.shared && state.role === "admin" && !state.auth) {
        await connectShared();
      }
    })();
    try { await recovering; } finally { recovering = null; }
  }

  async function api(path, method = "GET", body = null, retry = true) {
    const res = await fetch(prefix + path, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": state.csrf },
      body: body === null ? undefined : JSON.stringify(body),
    });
    if (!res.ok) {
      let detail = {};
      try { detail = await res.json(); } catch {}
      if (retry && res.status === 403 && detail.error === "BROWSER_SESSION_REQUIRED") {
        await recoverSession();
        return api(path, method, body, false);
      }
      throw new Error(detail.error || ("请求失败（" + res.status + "）"));
    }
    return res.json();
  }

  function applyBootstrap(data) {
    state.csrf = data.csrf || "";
    state.owner = data.owner || "";
    state.role = data.role || "";
    state.shared = !!data.shared_backend_session;
    state.auth = !!data.backend_authenticated;
    state.canWrite = !!data.dynamic_updates_write_enabled;
    setMsg(
      "identity",
      state.owner + " · " + (state.role === "admin" ? "管理员" : "只读") + " · " + (state.auth ? "后台已登录" : "后台未登录"),
      "pill"
    );
    renderAuth();
    updateButtons();
  }

  function renderAuth() {
    const signedIn = state.auth;
    $("authForm").hidden = signedIn || state.role !== "admin" || state.shared;
    $("sharedAuth").hidden = signedIn || !state.shared || state.role !== "admin";
    $("authSession").hidden = !signedIn;
    setMsg(
      "authState",
      signedIn
        ? (state.shared ? "已连接 FS 默认后台账号" : "P2PAH 后台已登录")
        : state.role === "admin"
          ? (state.shared ? "FS 默认后台账号尚未连接，请点击连接。" : "P2PAH 后台未登录，请在下方登录。")
          : "当前门禁为只读身份，无法操作后台。",
      "auth-state " + (signedIn ? "signed-in" : "signed-out")
    );
  }

  function renderOverview() {
    const cfg = state.config;
    if (cfg) {
      const versions = cfg.tracked_versions || [];
      $("kpiVersions").textContent = String(versions.length);
      $("kpiVersionsSub").textContent = versions.length
        ? versions.join("，")
        : "未配置跟踪版本";
      const timeLabel = pad2(cfg.schedule_hour) + ":" + pad2(cfg.schedule_minute);
      $("scheduleBadge").textContent = cfg.auto_enabled
        ? ("每日 " + timeLabel + " 北京时间" + (cfg.auto_write_enabled ? "直接写回" : "仅检查"))
        : "定时任务已关闭";
      $("scheduleBadge").className = "upd-pill " + (cfg.auto_enabled ? "info" : "warn");
      $("cfgAutoEnabled").checked = !!cfg.auto_enabled;
      $("cfgAutoWrite").checked = !!cfg.auto_write_enabled;
      $("cfgImageRefresh").checked = !!cfg.auto_image_refresh;
      $("cfgHour").value = String(cfg.schedule_hour ?? 3);
      $("cfgMinute").value = String(cfg.schedule_minute ?? 0);
      renderVersionChips();
    }

    const gateEl = $("writeGateBadge");
    if (state.canWrite) {
      gateEl.textContent = "后台写回已开放，卡图自动更新";
      gateEl.className = "upd-pill ok";
    } else {
      gateEl.textContent = "当前仅只读预览（写开关关闭）";
      gateEl.className = "upd-pill warn";
    }

    const link = state.linkage || {};
    $("linkageUrl").href = link.console_url || "/dashboard/fc27-coins.html";
    if (link.status === "available") {
      $("linkageBadge").textContent = link.enabled ? "已开启" : "已关闭";
      $("linkageBadge").className = "upd-pill " + (link.enabled ? "ok" : "warn");
      $("linkageMeta").textContent = link.updated_at
        ? ("上次调整 " + fmtTime(link.updated_at) + "，与本页属性同步互不干扰")
        : "与本页属性同步互不干扰";
    } else {
      $("linkageBadge").textContent = "未挂载策略文件";
      $("linkageBadge").className = "upd-pill info";
      $("linkageMeta").textContent = "如需开关售价跟随，请直接前往金币控制台查看与调整。";
    }

    renderReceipts();
    updateButtons();
  }

  function renderVersionChips() {
    const wrap = $("versionChips");
    wrap.replaceChildren();
    const versions = state.config?.tracked_versions || [];
    const availMap = new Map(
      (state.plan?.available_versions || []).map(v => [v.version.toLowerCase(), v.listed_model_count])
    );
    if (!versions.length) {
      wrap.append(node("span", "暂无跟踪版本，点击右上角「+ 添加跟踪版本」添加。", "muted"));
      return;
    }
    for (const ver of versions) {
      const chip = node("span", null, "upd-ver-chip");
      chip.append(node("span", ver));
      const cnt = availMap.get(ver.toLowerCase());
      if (cnt !== undefined) {
        chip.append(node("span", cnt + " 在售模型", "upd-ver-cnt"));
      }
      if (state.role === "admin") {
        const rm = node("button", "×");
        rm.type = "button";
        rm.title = "移除版本 " + ver;
        rm.setAttribute("aria-label", "移除版本 " + ver);
        rm.onclick = () => removeVersion(ver);
        chip.append(rm);
      }
      wrap.append(chip);
    }
  }

  function renderVersionOptions() {
    const sel = $("versionSelect");
    sel.replaceChildren();
    const available = state.plan?.available_versions || [];
    if (!available.length) {
      const opt = node("option", "点击「立即检查变更」后可从数据站版本选择");
      opt.value = "";
      sel.append(opt);
      return;
    }
    const existing = new Set((state.config?.tracked_versions || []).map(v => v.toLowerCase()));
    const first = node("option", "选择要跟踪的卡种版本…");
    first.value = "";
    sel.append(first);
    for (const item of available) {
      if (existing.has(item.version.toLowerCase())) continue;
      const opt = node("option", item.version + "（在售 " + item.listed_model_count + "，库中 " + item.source_count + "）");
      opt.value = item.version;
      sel.append(opt);
    }
  }

  function renderPlan() {
    const plan = state.plan;
    const list = $("diffList");
    list.replaceChildren();
    if (!plan) {
      $("kpiReady").textContent = "—";
      $("kpiReadySub").textContent = "点击「立即检查变更」比对";
      $("kpiConflicts").textContent = "—";
      $("planMeta").textContent = "尚未检查变更";
      $("unchangedMeta").textContent = "";
      list.append(node("div", "暂无检查结果，点击上方「立即检查变更（只读）」开始比对。", "upd-empty"));
      updateButtons();
      return;
    }
    const s = plan.summary || {};
    $("kpiVersionsSub").textContent = (plan.tracked_versions || []).join("，") + "，命中在售 " + (s.listed_matched ?? 0) + " 张";
    $("kpiReady").textContent = String(s.ready_count ?? 0);
    $("kpiReadySub").textContent = "待写回 " + (s.ready_count ?? 0) + "，自动重采卡图 " + (s.image_refresh_count ?? 0);
    $("kpiConflicts").textContent = String(s.conflict_count ?? 0);
    $("kpiConflictsSub").textContent = (s.conflict_count ?? 0) > 0 ? "身份冲突自动跳过，不写入" : "全部命中模型身份一致";
    $("planMeta").textContent = "快照 " + fmtTime(s.checked_at) + "，扫描在售 " + (s.listed_matched ?? 0) + " 张";
    if (plan.expires_at) {
      const expires = new Date(plan.expires_at).toLocaleString("zh-CN", { hour12: false, timeZone: "Asia/Shanghai" });
      $("planMeta").textContent += " · 可审核至北京时间 " + expires;
    }
    $("unchangedMeta").textContent = "无变化已跳过 " + (s.unchanged_count ?? 0) + " 张";

    renderVersionChips();
    renderVersionOptions();

    const ready = plan.items || [];
    const conflicts = plan.conflicts || [];
    const showReady = state.filter === "all" || state.filter === "ready";
    const showConflicts = state.filter === "all" || state.filter === "conflict";

    let rendered = 0;
    if (showReady) {
      for (const item of ready) {
        rendered++;
        list.append(renderReadyItem(item));
      }
    }
    if (showConflicts) {
      for (const item of conflicts) {
        rendered++;
        list.append(renderConflictItem(item));
      }
    }
    if (!rendered) {
      const emptyMsg = !ready.length && !conflicts.length
        ? "当前跟踪版本下的在售模型全部与 8001 数据站一致，无需更新。"
        : "当前筛选条件下没有记录。";
      list.append(node("div", emptyMsg, "upd-empty"));
    }

    if (planExpired(plan)) {
      setMsg("planMessage", "预览已到审核截止时间，请重新检查变更。", "warn");
    } else if (plan.blockers?.length) {
      setMsg("planMessage", "存在阻断项：" + plan.blockers.map(labelError).join("，") + "，当前不能确认写入。", "error");
    } else if (!ready.length) {
      setMsg("planMessage", "检查完成：没有需要写入后台的属性变更。", "ok");
    } else {
      setMsg("planMessage", "差异清单已保存。可稍后返回，核对并勾选下方确认框后执行。", "ok");
    }
    updateButtons();
  }

  function renderReadyItem(item) {
    const card = node("article", null, "upd-item");
    const top = node("div", null, "upd-item-top");
    const left = node("div", null, "upd-item-left");
    const box = node("input");
    box.type = "checkbox";
    box.checked = state.selectedIds.has(item.model_id);
    box.disabled = state.role !== "admin" || state.busy;
    box.setAttribute("aria-label", "选择模型 " + item.model_id);
    box.onchange = () => {
      if (box.checked) state.selectedIds.add(item.model_id);
      else state.selectedIds.delete(item.model_id);
      $("scopeChecked").checked = false;
      updateButtons();
    };

    const info = node("div");
    const titleLine = node("div", null, "upd-title-line");
    if (item.title_changed) {
      titleLine.append(
        node("span", item.title_before, "upd-title-old"),
        node("span", "→", "muted"),
        node("span", item.title_after)
      );
    } else {
      titleLine.append(node("span", item.title_before));
    }

    const meta = node("div", null, "upd-meta-tags");
    meta.append(
      node("span", item.version, "upd-pill violet"),
      node("span", "Model " + item.model_id, "upd-mono"),
      node("span", "FUTBIN " + item.futbin_id, "upd-mono")
    );
    if (item.image_refresh_planned) {
      if (item.image_ready) {
        meta.append(node("span", "自动重采卡图（PNG）", "upd-pill info"));
      } else {
        meta.append(node("span", "缺 EA 卡号，仅更新属性", "upd-pill warn"));
      }
    }
    info.append(titleLine, meta);
    left.append(box, info);

    const right = node("div", null, "upd-actions");
    right.append(node("span", "就绪可写", "upd-pill ok"));
    const detailBtn = node("button", "属性对比", "secondary");
    detailBtn.type = "button";
    const detail = node("div", null, "upd-detail");
    detail.hidden = true;
    const grid = node("div", null, "upd-attr-grid");
    for (const row of item.full_comparison || []) {
      const cell = node("div", null, "upd-attr-cell" + (row.changed ? " changed" : ""));
      cell.append(
        node("span", row.field),
        node("span", row.changed ? (row.before + " → " + row.after) : row.before)
      );
      grid.append(cell);
    }
    detail.append(grid);
    detailBtn.onclick = () => { detail.hidden = !detail.hidden; };
    right.append(detailBtn);
    top.append(left, right);

    const chips = node("div", null, "upd-chips");
    for (const ch of item.changes || []) {
      if (ch.field === "title") continue;
      const chip = node("span", null, "upd-dchip");
      chip.append(document.createTextNode(ch.field + " "));
      chip.append(node("b", ch.before + " → " + ch.after));
      chips.append(chip);
    }
    card.append(top, chips, detail);
    return card;
  }

  function renderConflictItem(item) {
    const card = node("article", null, "upd-item conflict");
    const top = node("div", null, "upd-item-top");
    const left = node("div", null, "upd-item-left");
    const box = node("input");
    box.type = "checkbox";
    box.disabled = true;

    const info = node("div");
    info.append(node("div", item.title || ("模型 " + item.model_id), "upd-title-line"));
    const meta = node("div", null, "upd-meta-tags");
    if (item.version) meta.append(node("span", item.version, "upd-pill violet"));
    meta.append(
      node("span", "Model " + item.model_id, "upd-mono"),
      node("span", "FUTBIN " + (item.futbin_id || "缺失"), "upd-mono")
    );
    info.append(meta);
    left.append(box, info);

    top.append(left, node("span", "已跳过，不写入", "upd-pill danger"));
    const chips = node("div", null, "upd-chips");
    chips.append(node("span", "阻断原因：" + labelConflict(item.reason), "upd-dchip"));
    card.append(top, chips);
    return card;
  }

  function renderReceipts() {
    const wrap = $("receiptsList");
    wrap.replaceChildren();
    const list = state.receipts || [];
    if (!list.length) {
      $("kpiLastReceipt").textContent = "—";
      $("kpiLastReceiptSub").textContent = "暂无历史回执";
      wrap.append(node("div", "暂无历史回执。", "upd-empty"));
      return;
    }
    const latest = list[0];
    const ls = latest.summary || {};
    const statusMap = {
      completed_readback: ["已读回核验", "ok"],
      no_changes: ["无属性变化", "ok"],
      dry_run_only: ["仅只读检查", "info"],
      partial_readback: ["部分完成", "warn"],
      needs_reconcile: ["需人工对账", "danger"],
      failed: ["执行失败", "danger"],
      stopped: ["已停止", "warn"],
      skipped_no_versions: ["无跟踪版本", "info"],
    };
    const [latestText] = statusMap[latest.status] || [latest.status, "info"];
    $("kpiLastReceipt").textContent = latestText;
    $("kpiLastReceiptSub").textContent = fmtTime(latest.created_at) + "，写入 " + (ls.verified ?? 0) + "，换图 " + (ls.image_updated ?? 0);

    for (const r of list) {
      const box = node("div", null, "upd-receipt");
      const head = node("div", null, "upd-receipt-head");
      const left = node("div", null, "upd-receipt-left");
      const [stText, stKind] = statusMap[r.status] || [r.status, "info"];
      left.append(
        node("span", r.trigger === "scheduled" ? "每日自动" : "手动执行", "upd-pill " + (r.trigger === "scheduled" ? "info" : "")),
        node("strong", fmtTime(r.created_at)),
        node("span", (r.tracked_versions || []).join("，") || "—", "upd-pill violet"),
        node("span", stText, "upd-pill " + stKind)
      );
      const sm = r.summary || {};
      const metrics = node("div", null, "upd-receipt-metrics");
      metrics.append(
        node("span", "扫描 " + (sm.scanned ?? 0)),
        node("span", "写入 " + (sm.verified ?? 0)),
        node("span", "换图 " + (sm.image_updated ?? 0)),
        node("span", "冲突跳过 " + (sm.skipped_conflict ?? 0))
      );
      const detailBtn = node("button", "查看明细", "secondary");
      detailBtn.type = "button";
      const csvLink = node("a", "导出 CSV");
      csvLink.href = prefix + "/api/updates/receipts/" + r.id + "/export.csv";
      csvLink.className = "muted";
      metrics.append(detailBtn, csvLink);
      head.append(left, metrics);

      const detail = node("div", null, "upd-receipt-detail");
      detail.hidden = true;
      detailBtn.onclick = async () => {
        if (!detail.hidden) {
          detail.hidden = true;
          return;
        }
        detail.hidden = false;
        detail.replaceChildren(node("p", "正在读取回执明细…", "muted"));
        try {
          const full = await api("/api/updates/receipts/" + r.id);
          detail.replaceChildren();
          const items = full.items || [];
          if (!items.length) {
            detail.append(node("p", "本轮无变更明细。", "muted"));
            return;
          }
          const tbl = node("table");
          const thead = node("thead");
          const hr = node("tr");
          for (const h of ["模型 ID", "FUTBIN", "标题变化", "状态", "卡图附件", "属性变更与说明"]) {
            hr.append(node("th", h));
          }
          thead.append(hr);
          const tbody = node("tbody");
          for (const it of items) {
            const tr = node("tr");
            const changeSummary = (it.changes || [])
              .filter(c => c.field !== "title")
              .map(c => c.field + ": " + c.before + "→" + c.after)
              .join("；");
            const titleText = it.title_before === it.title_after
              ? (it.title_before || "")
              : ((it.title_before || "") + " → " + (it.title_after || ""));
            const iconText = it.icon_after && String(it.icon_after) !== String(it.icon_before)
              ? ((it.icon_before || "无") + " → " + it.icon_after)
              : (it.icon_before || "—");
            tr.append(
              node("td", it.model_id ?? ""),
              node("td", it.futbin_id ?? ""),
              node("td", titleText),
              node("td", it.status ?? ""),
              node("td", iconText),
              node("td", [changeSummary, it.reason ? labelConflict(it.reason) : "",
                ...(it.image_result?.fetch_events || []).filter(code => it.image_result.status === "fetch_failed" ||
                  String(code).startsWith("CARD_COMPOSED_")).map(code => errorText[code] || code)].filter(Boolean).join("；") || "—")
            );
            tbody.append(tr);
          }
          tbl.append(thead, tbody);
          const wrapTbl = node("div", null, "table-wrap");
          wrapTbl.append(tbl);
          detail.append(wrapTbl);
        } catch (err) {
          detail.replaceChildren(node("p", labelError(err.message), "error"));
        }
      };

      box.append(head, detail);
      wrap.append(box);
    }
  }

  function updateButtons() {
    const isAdmin = state.role === "admin";
    const readyCount = state.selectedIds.size;
    $("checkUpdates").disabled = !isAdmin || !state.auth || state.busy;
    $("toggleAddVersion").disabled = !isAdmin || state.busy;
    $("saveConfig").disabled = !isAdmin || state.busy;
    $("addVersionBtn").disabled = !isAdmin || state.busy;
    $("scopeChecked").disabled = !isAdmin || !state.auth || !state.plan?.plan_id || planExpired(state.plan)
      || readyCount === 0 || !state.canWrite || !!state.plan?.blockers?.length || state.busy;
    if ($("scopeChecked").disabled) $("scopeChecked").checked = false;

    const canConfirm = !$("scopeChecked").disabled && $("scopeChecked").checked;
    const label = readyCount > 0 ? ("确认执行更新 (" + readyCount + ")") : "确认执行更新";
    for (const id of ["confirmTop", "confirmBottom"]) {
      $(id).disabled = !canConfirm;
      $(id).textContent = label;
    }
    for (const id of ["challenge", "login", "logout"]) {
      $(id).disabled = !isAdmin;
    }
  }

  async function loadOverview({ restorePlan = false } = {}) {
    const data = await api("/api/updates/overview");
    state.config = data.config;
    state.linkage = data.linkage;
    state.receipts = data.receipts || [];
    state.canWrite = !!data.dynamic_updates_write_enabled;
    state.schedulerEnabled = !!data.scheduler_enabled;
    renderOverview();
    if (restorePlan && data.latest_plan) {
      showPlan(data.latest_plan);
    }
  }

  async function saveConfigPayload(payload, okMessage) {
    state.busy = true;
    updateButtons();
    try {
      const data = await api("/api/updates/config", "POST", payload);
      state.config = data.config;
      if (state.plan) {
        state.plan = null;
        state.selectedIds.clear();
        renderPlan();
      }
      renderOverview();
      setMsg("configMessage", okMessage || "设置已保存，旧预览已失效。", "ok");
    } catch (err) {
      setMsg("configMessage", labelError(err.message), "error");
    } finally {
      state.busy = false;
      updateButtons();
    }
  }

  async function addVersion() {
    const picked = $("versionSelect").value.trim() || $("versionInput").value.trim();
    if (!picked) {
      setMsg("configMessage", "请选择或输入一个版本名称。", "warn");
      return;
    }
    const next = [...(state.config?.tracked_versions || [])];
    if (!next.some(v => v.toLowerCase() === picked.toLowerCase())) {
      next.push(picked);
    }
    $("versionInput").value = "";
    $("addVersionBox").hidden = true;
    await saveConfigPayload({ tracked_versions: next }, "已添加跟踪版本「" + picked + "」，请重新检查变更。");
  }

  async function removeVersion(ver) {
    const next = (state.config?.tracked_versions || []).filter(v => v.toLowerCase() !== ver.toLowerCase());
    await saveConfigPayload({ tracked_versions: next }, "已移除跟踪版本「" + ver + "」。");
  }

  async function checkUpdates() {
    state.busy = true;
    updateButtons();
    setMsg("planMessage", "正在拉取 8001 球员数据站与后台在售模型并逐字段比对…", "muted");
    try {
      showPlan(await api("/api/updates/plan", "POST", {}));
    } catch (err) {
      setMsg("planMessage", labelError(err.message), "error");
    } finally {
      state.busy = false;
      updateButtons();
    }
  }

  function showPlan(plan) {
    state.plan = plan;
    state.selectedIds = new Set((plan.items || []).map(item => item.model_id));
    $("scopeChecked").checked = false;
    renderPlan();
  }

  async function confirmUpdates() {
    if (!state.plan || !$("scopeChecked").checked || !state.selectedIds.size) return;
    if (planExpired(state.plan)) {
      renderPlan();
      return;
    }
    state.busy = true;
    updateButtons();
    setMsg("planMessage", "正在提交更新任务…", "muted");
    try {
      let targetPlan = state.plan;
      const allIds = (state.plan.items || []).map(item => item.model_id);
      if (state.selectedIds.size !== allIds.length) {
        // 用户取消勾选了部分模型：按精确子集重新冻结只读计划再确认
        targetPlan = await api("/api/updates/plan", "POST", {
          selected_model_ids: [...state.selectedIds],
        });
        if (!targetPlan.plan_id) throw new Error("所选模型已无待更新变更。");
      }
      const confirmed = await api("/api/plans/" + targetPlan.plan_id + "/confirm", "POST", {
        confirmed: true,
        plan_digest: targetPlan.plan_digest,
      });
      setMsg("planMessage", "已提交执行任务 " + confirmed.execution_id.slice(0, 8) + "，正在逐模型写回并重采卡图…", "ok");
      $("scopeChecked").checked = false;
      pollJob(confirmed.execution_id);
    } catch (err) {
      setMsg("planMessage", labelError(err.message), "error");
      state.busy = false;
      updateButtons();
    }
  }

  function pollJob(executionId) {
    if (state.pollTimer) clearTimeout(state.pollTimer);
    const box = $("jobStatusBox");
    box.hidden = false;
    const step = async () => {
      try {
        const job = await api("/api/jobs/" + executionId);
        box.replaceChildren(
          node("h3", "执行进度：" + job.status + "（任务 " + executionId.slice(0, 8) + "）"),
          node("p", "当前阶段：" + (job.step || "—") + "，更新时间 " + fmtTime(job.updated_at))
        );
        const items = job.items || [];
        if (items.length) {
          const done = items.filter(i => i.status === "verified" || i.status === "verified_no_change").length;
          const unk = items.filter(i => i.status === "unknown").length;
          box.append(node("p", "逐模型进度：已完成读回 " + done + " / " + items.length + (unk ? ("，需对账 " + unk) : "")));
        }
        if (job.status === "queued" || job.status === "running") {
          state.pollTimer = setTimeout(step, 1500);
          return;
        }
        state.busy = false;
        state.plan = null;
        state.selectedIds.clear();
        await loadOverview();
        renderPlan();
        setMsg(
          "planMessage",
          job.status === "completed_readback"
            ? "动态球员更新与卡图重采已完成并逐条读回核验，可在下方回执查看明细。"
            : "任务结束（" + job.status + "），请展开下方最新回执核对明细。",
          job.status === "completed_readback" ? "ok" : "warn"
        );
        updateButtons();
      } catch (err) {
        state.busy = false;
        setMsg("planMessage", labelError(err.message), "error");
        updateButtons();
      }
    };
    step();
  }

  async function connectShared() {
    const btn = $("sharedLogin");
    btn.disabled = true;
    btn.textContent = "正在连接…";
    try {
      const data = await api("/api/auth/shared", "POST", {});
      state.csrf = data.csrf;
      state.auth = true;
      renderAuth();
      setMsg("authMessage", "已连接 FS 默认后台账号。", "ok");
      setMsg("identity", state.owner + " · " + (state.role === "admin" ? "管理员" : "只读") + " · 后台已登录", "pill");
      updateButtons();
    } catch (err) {
      setMsg("authMessage", labelError(err.message), "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "连接 FS 默认后台账号";
    }
  }

  async function bootstrap() {
    const boot = await api("/api/bootstrap");
    applyBootstrap(boot);
    $("checkUpdates").onclick = checkUpdates;
    $("confirmTop").onclick = confirmUpdates;
    $("confirmBottom").onclick = confirmUpdates;
    $("scopeChecked").onchange = updateButtons;
    $("toggleAddVersion").onclick = () => { $("addVersionBox").hidden = !$("addVersionBox").hidden; };
    $("addVersionBtn").onclick = addVersion;
    $("saveConfig").onclick = () => {
      const hour = Number($("cfgHour").value);
      const minute = Number($("cfgMinute").value);
      if (!Number.isInteger(hour) || hour < 0 || hour > 23 || !Number.isInteger(minute) || minute < 0 || minute > 59) {
        setMsg("configMessage", "北京时间小时须为 0–23，分钟须为 0–59。", "error");
        return;
      }
      saveConfigPayload({
        auto_enabled: $("cfgAutoEnabled").checked,
        auto_write_enabled: $("cfgAutoWrite").checked,
        auto_image_refresh: $("cfgImageRefresh").checked,
        schedule_hour: hour,
        schedule_minute: minute,
      }, "定时调度与写回策略已保存。");
    };
    $("refreshReceipts").onclick = () => loadOverview().catch(err => setMsg("planMessage", labelError(err.message), "error"));
    document.querySelectorAll(".upd-fpill").forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll(".upd-fpill").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        state.filter = btn.dataset.filter || "all";
        renderPlan();
      };
    });
    $("sharedLogin").onclick = connectShared;
    $("challenge").onclick = async () => {
      try {
        const data = await api("/api/auth/challenge", "POST", {});
        state.challenge = data.challenge_id;
        $("captchaImage").src = prefix + data.image_url;
        $("captchaImage").hidden = false;
        setMsg("authMessage", "请填写后台账号、密码和验证码。");
      } catch (err) {
        setMsg("authMessage", labelError(err.message), "error");
      }
    };
    $("login").onclick = async () => {
      try {
        const data = await api("/api/auth/login", "POST", {
          challenge_id: state.challenge,
          username: $("username").value,
          password: $("password").value,
          captcha: $("captcha").value,
        });
        $("password").value = "";
        $("captcha").value = "";
        $("captchaImage").hidden = true;
        state.challenge = "";
        state.csrf = data.csrf;
        state.auth = true;
        renderAuth();
        updateButtons();
        setMsg("authMessage", "后台登录成功。", "ok");
      } catch (err) {
        $("password").value = "";
        setMsg("authMessage", labelError(err.message), "error");
      }
    };
    $("logout").onclick = async () => {
      try {
        await api("/api/auth/logout", "POST", {});
        state.auth = false;
        state.plan = null;
        state.selectedIds.clear();
        renderAuth();
        renderPlan();
        setMsg("authMessage", "已退出后台。", "ok");
      } catch (err) {
        setMsg("authMessage", labelError(err.message), "error");
      }
    };

    if (state.shared && state.role === "admin" && !state.auth) {
      await connectShared();
    }
    await loadOverview({ restorePlan: true });
  }

  bootstrap().catch(err => setMsg("planMessage", labelError(err.message), "error"));
})();
