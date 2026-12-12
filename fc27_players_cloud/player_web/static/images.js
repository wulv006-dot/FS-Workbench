(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  if (!$('modelImages')) return;
  const prefix = location.pathname.replace(/\/(?:index|models)\.html$|\/$/, "");
  let context = {}, selection = [], plan = null, mode = "", busy = false, serial = 0;
  let quickFeedback = null;
  const labels = {
    matched: "待绑定", pending_download: "待下载", unmatched: "未找到对应模型",
    ambiguous_model: "多个模型，需核对", unmatched_card: "未找到对应卡",
    ambiguous_card: "多个候选卡，需核对", invalid_filename: "文件名不是 FUTBIN ID",
    invalid_file: "图片无效", invalid_model: "需核对模型", source_failed: "取图失败",
    existing_image_skipped: "已有图片，已跳过"
  };
  const messages = {
    IMAGE_BATCH_INVALID: "图片范围无效，请重新选择。",
    IMAGE_BATCH_EXPIRED: "图片批次已过期，请重新生成计划。",
    IMAGE_DUPLICATE_FILENAME: "同一 FUTBIN ID 有多个文件，请保留一张。",
    IMAGE_FILE_CHANGED: "图片缺失或内容已变化，请重新生成计划。",
    IMAGE_MODEL_CHANGED: "模型图片已变化，请重新匹配。",
    IMAGE_MODEL_IDENTITY_CHANGED: "球员与模型对应关系已变化，请刷新全部模型。",
    IMAGE_FIELD_UNKNOWN: "后台未返回模型图片字段。",
    IMAGE_NO_MATCHES: "这批没有可绑定的图片。",
    INVALID_IMAGE: "图片格式、内容或尺寸无效，输入单张上限为 2 MiB。",
    IMAGE_OUTPUT_TOO_LARGE: "压缩后仍超过 100 KB。",
    IMAGE_ENCODER_UNAVAILABLE: "服务器的图片编码功能不可用。",
    IMAGE_BATCH_TOO_LARGE: "一次最多 500 张，输入合计上限为 128 MiB。",
    AUTH_REQUIRED: "请先登录 P2PAH 后台。",
    PLAN_STALE: "计划已过期，请重新生成。",
    UNRESOLVED_IMPORT: "球员有未完成任务，请先核对任务结果。",
    LEGACY_UNRESOLVED: "球员有历史未决任务，请先核对。",
    FUTBIN_ID_MISSING: "模型缺少明确 FUTBIN ID。",
    CARD_ID_NOT_FOUND: "球员库没有此 FUTBIN ID。",
    EA_CARD_ID_MISSING: "球员库缺少 EA 球员 ID 或卡 ID。",
    PLAYER_DATABASE_UNAVAILABLE: "球员库暂不可用。",
    SOURCE_PAGE_INCOMPLETE: "球员库目录返回不完整。",
    SOURCE_TRANSPORT_UNVERIFIED: "球员库传输渠道未核实。",
    ADMIN_READ_FAILED: "后台模型读取失败。",
    CARD_COMPOSED_ADMIN: "已用同卡原图合成",
    CARD_COMPOSED_SOURCE: "已用球员库肖像合成",
    CARD_FIELDS_INCOMPLETE: "合图所需的评分、位置或属性不完整",
    CARD_ART_UNAVAILABLE: "同卡肖像暂不可用，待补图",
    CARD_FONT_UNAVAILABLE: "合图字体不可用",
    CARD_ART_MISMATCH: "合图素材与球员卡身份不一致",
    FUTGG_IDENTITY_MISMATCH: "FUT.GG 详情页与 EA 卡身份不一致。",
    FUTGG_CARD_AMBIGUOUS: "FUT.GG 有多张完整卡图，需核对。",
    FUTGG_CARD_NOT_FOUND: "FUT.GG 找不到此卡的完整卡图。",
    FUTGG_PAUSED: "FUT.GG 直连已限流，暂停一分钟。",
    FUTGG_HTTP_ERROR: "FUT.GG 请求失败。",
    FUTGG_RESPONSE_FORMAT: "FUT.GG 返回的内容格式异常。",
    FUTGG_RESPONSE_SIZE: "FUT.GG 返回的内容为空或过大。",
    FUTGG_UNAVAILABLE: "FUT.GG 直连网络请求失败。",
    FUTGG_DIRECT_OK: "FUT.GG 直连成功。",
    FUTGG_DIRECT_BLOCKED: "FUT.GG 直连被拦截。",
    FUTGG_DIRECT_COOLDOWN: "FUT.GG 直连暂在冷却中。",
    FUTGG_RELAY_OK: "已通过中继取图。",
    FUTGG_RELAY_BLOCKED: "中继拒绝请求。",
    FUTGG_RELAY_RATE_LIMITED: "中继已限流。",
    FUTGG_RELAY_PAUSED: "中继暂在冷却中。",
    FUTGG_RELAY_READER_UNAVAILABLE: "页面中继网络请求失败。",
    FUTGG_RELAY_IMAGE_UNAVAILABLE: "图片中继网络请求失败。",
    FUTGG_RELAY_INVALID_IMAGE: "中继图片必须是带透明度且宽度不超过 440 像素的有效 PNG。",
    FUTGG_PROXY_OK: "已通过代理取图。",
    FUTGG_PROXY_BLOCKED: "代理出口被拦截，已自动换线重试。",
    FUTGG_PROXY_RATE_LIMITED: "代理出口限流，已自动换线重试。",
    FUTGG_PROXY_UNAVAILABLE: "代理网络请求失败。"
  };
  function text(id, value, kind = "muted") { $(id).textContent = value; $(id).className = kind; }
  function element(tag, value) {
    const el = document.createElement(tag);
    if (value !== undefined) el.textContent = String(value);
    return el;
  }
  function invalidate() {
    plan = null;
    serial++;
    if (quickFeedback) quickFeedback.textContent = "";
    quickFeedback = null;
    $('imageScopeChecked').checked = false;
    $('imageScopeChecked').disabled = true;
    $('imageConfirm').disabled = true;
    $('imagePreview').hidden = true;
    $('imagePreview').replaceChildren();
  }
  function controls() {
    const canPrepare = !busy && context.auth && context.role === "admin" && context.snapshot;
    $('imagePrepare').disabled = !canPrepare || !folderFiles().length;
    $('imageAutoPrepare').disabled = !canPrepare || !selection.length;
    for (const button of $('modelRows').querySelectorAll('[data-image-quick]')) button.disabled = !canPrepare;
    $('imageConfirm').disabled = !canPrepare || !context.imageWrite || !plan || !!plan.blockers?.length || !$('imageScopeChecked').checked;
    $('imageFolder').disabled = busy;
    $('imageOverwrite').disabled = busy;
  }
  function folderFiles() { return [...$('imageFolder').files].filter(file => /\.(png|webp)$/i.test(file.name)); }
  async function api(path, body, mime = "application/json", retry = true) {
    const response = await fetch(prefix + path, {
      method: "POST", credentials: "same-origin", cache: "no-store",
      headers: {"X-CSRF-Token": context.csrf, "Content-Type": mime},
      body: mime === "application/json" ? JSON.stringify(body) : body
    });
    let value = {};
    try { value = await response.json(); } catch {}
    if (!response.ok) {
      if (retry && response.status === 403 && value.error === 'BROWSER_SESSION_REQUIRED') {
        await window.fc27PlayersRecoverSession();
        return api(path, body, mime, false);
      }
      const error = new Error(messages[value.error] || value.error || `请求失败（${response.status}）`);
      error.code = value.error;
      throw error;
    }
    return value;
  }
  document.addEventListener("fc27players:context", event => {
    const next = event.detail;
    if (context.snapshot !== next.snapshot || context.owner !== next.owner || context.role !== next.role || context.auth && !next.auth) invalidate();
    context = next;
    controls();
  });
  document.addEventListener("fc27players:model-selection", event => {
    if (mode === "auto" && selection.join() !== event.detail.join()) {
      invalidate();
      text('imageMessage', "已选模型有变化，请重新取图。");
    }
    selection = event.detail;
    controls();
  });
  $('imageFolder').onchange = () => {
    invalidate();
    text('imageMessage', `已选择 ${folderFiles().length} 张 PNG 或 WebP。`);
    controls();
  };
  $('imageOverwrite').onchange = () => {
    invalidate();
    text('imageMessage', "覆盖选项已变化，请重新生成图片计划。");
    controls();
  };
  $('imageScopeChecked').onchange = controls;

  function render(batch, imagePlan) {
    const root = $('imagePreview');
    root.hidden = false;
    root.replaceChildren(element('h3', "图片与球员对应关系"));
    if (imagePlan) root.append(element('p', `待绑定 ${imagePlan.items.length} 张 · 有效期至 ${new Date(imagePlan.expires_at).toLocaleString('zh-CN')}`));
    if (imagePlan?.blockers?.length) root.append(element('p', imagePlan.blockers.map(code => messages[code] || code).join("、")));
    const wrap = element('div'), table = element('table'), head = element('thead'), heading = element('tr');
    wrap.className = "table-wrap";
    for (const label of ["图片", "FUTBIN ID", "EA 卡 ID", "模型 ID", "球员或文件名", "体积", "处理结果"]) heading.append(element('th', label));
    head.append(heading);
    const body = element('tbody');
    for (const row of batch.items) {
      const line = element('tr'), thumbnail = element('td');
      if (row.artifact) {
        const img = element('img');
        img.src = `${prefix}/api/image-batches/${batch.batch_id}/preview/${row.model_id}`;
        img.alt = row.title || row.name;
        img.loading = "lazy";
        img.width = 64;
        img.height = 84;
        img.style.objectFit = "contain";
        thumbnail.append(img);
      }
      const size = row.artifact ? `${(row.artifact.size / 1000).toFixed(1)} KB` : "—";
      const codes = [...new Set([...(row.fetch_events || []), row.reason].filter(Boolean))];
      const status = [labels[row.status], ...codes.map(code => messages[code] || code)].join(" · ");
      line.append(thumbnail, ...[row.futbin_id, row.resource_id, row.model_id, row.title || row.name, size, status]
        .map(value => element('td', value || "—")));
      body.append(line);
    }
    table.append(head, body);
    wrap.append(table);
    root.append(wrap);
  }

  function sameScope(attempt) {
    if (attempt !== serial) throw new Error("后台快照、登录或选择状态已变化，请重新生成计划。");
  }
  async function getFolderBatch(files, attempt) {
    const metadata = [];
    for (const file of files) {
      sameScope(attempt);
      text('imageMessage', `正在核验文件 ${metadata.length + 1} / ${files.length}…`);
      let hash = "";
      if (file.size <= 2 * 1024 * 1024) {
        const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
        hash = [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, '0')).join('');
      }
      metadata.push({name: file.name, size: file.size, sha256: hash});
    }
    sameScope(attempt);
    return api('/api/image-batches', {snapshot_id: context.snapshot, files: metadata, overwrite: $('imageOverwrite').checked});
  }
  async function prepare(source, feedback = null) {
    invalidate();
    quickFeedback = feedback;
    if (quickFeedback) quickFeedback.textContent = "已仅选此模型，正在取图…";
    mode = source;
    busy = true;
    controls();
    try {
      const auto = source === "auto", files = auto ? [] : folderFiles(), selected = [...selection];
      if ((auto ? selected.length : files.length) > 500) throw new Error(messages.IMAGE_BATCH_TOO_LARGE);
      text('imageMessage', auto ? "正在核对已选模型与 EA 卡 ID…" : "正在刷新后台模型…");
      if (!auto) await window.fc27PlayersRefreshModels();
      const attempt = serial;
      const batch = auto ? await api('/api/image-batches/auto', {
        snapshot_id: context.snapshot, selected_model_ids: selected, overwrite: $('imageOverwrite').checked
      }) : await getFolderBatch(files, attempt);
      sameScope(attempt);
      render(batch);
      const pending = batch.items.filter(row => row.status === (auto ? 'pending_download' : 'matched'));
      const base = `/api/image-batches/${batch.batch_id}`;
      const byName = new Map(files.map(file => [file.name, file]));
      let processed = 0;
      for (const row of pending) {
        sameScope(attempt);
        text('imageMessage', `${auto ? "正在取图并压缩" : "正在压缩"} ${++processed} / ${pending.length} · ${row.title || row.name}`);
        if (auto) {
          Object.assign(row, await api(`${base}/auto/${row.model_id}`, {}));
        } else {
          const mime = /\.png$/i.test(row.name) ? 'image/png' : 'image/webp';
          try {
            row.artifact = await api(`${base}/files/${encodeURIComponent(row.name)}`, byName.get(row.name), mime);
          } catch (error) {
            if (!['INVALID_IMAGE', 'IMAGE_OUTPUT_TOO_LARGE'].includes(error.code)) throw error;
            row.status = 'invalid_file';
            row.reason = error.code;
          }
        }
      }
      sameScope(attempt);
      render(batch);
      const ready = batch.items.filter(row => row.status === 'matched').length;
      if (!ready) {
        text('imageMessage', messages.IMAGE_NO_MATCHES, 'warn');
        if (quickFeedback) quickFeedback.textContent = labels[batch.items[0]?.status] || messages.IMAGE_NO_MATCHES;
        return;
      }
      const prepared = await api('/api/plans/model-images', {batch_id: batch.batch_id});
      sameScope(attempt);
      plan = prepared;
      render(batch, plan);
      $('imageScopeChecked').disabled = !!plan.blockers?.length;
      text('imageMessage', `待绑定 ${ready} 张，跳过 ${batch.items.length - ready} 张。请核对预览后确认。`, plan.blockers?.length ? "warn" : "ok");
      if (quickFeedback) quickFeedback.textContent = plan.blockers?.length ? "计划有阻断项" : "已生成计划，待核对";
    } catch (error) {
      text('imageMessage', error.message, 'error');
      if (quickFeedback) quickFeedback.textContent = "生成计划失败";
    } finally {
      busy = false;
      controls();
    }
  }
  $('imagePrepare').onclick = () => prepare("folder");
  $('imageAutoPrepare').onclick = () => prepare("auto");
  window.fc27PlayersPrepareModelImage = feedback => {
    if ($('imageAutoPrepare').disabled) return;
    $('modelImagesHeading').focus({preventScroll: true});
    $('modelImages').scrollIntoView({block: 'start'});
    return prepare("auto", feedback);
  };
  $('imageConfirm').onclick = async () => {
    if (!plan || $('imageConfirm').disabled) return;
    busy = true;
    controls();
    try {
      const result = await api(`/api/plans/${plan.plan_id}/confirm`, {confirmed: true, plan_digest: plan.plan_digest});
      plan = null;
      $('imageScopeChecked').checked = false;
      $('imageScopeChecked').disabled = true;
      text('imageResult', `正在读取图片任务 ${result.execution_id}。`);
      await window.fc27PlayersFollowImageJob(result.execution_id);
    } catch (error) {
      text('imageMessage', error.message, 'error');
    } finally {
      busy = false;
      controls();
    }
  };
  controls();
})();
