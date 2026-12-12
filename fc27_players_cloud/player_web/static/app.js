(() => {
  "use strict";
  const page = document.body.dataset.page;
  const prefix = location.pathname.replace(/\/(?:index|models|updates)\.html$|\/$/, "");
  const $ = id => document.getElementById(id);
  const state = {csrf:"", role:"", write:false, auth:false, plan:null, challenge:"", collection:"", snapshot:"", rows:[], selected:{upload:new Set(),tags:new Set(),recommend:new Set()}, modelSelected:new Set(), modelResult:null, modelPage:1, candidatePage:1, pageSize:20, filter:{}, querySerial:0, candidateSerial:0};
  function msg(id,value,kind="muted") { const el=$(id); el.className=kind; el.textContent=String(value); }
  function renderAuth() {
    const signedIn=state.auth;
    $("authForm").hidden=signedIn||state.role!=="admin"||state.shared;
    $("sharedAuth").hidden=signedIn||!state.shared||state.role!=="admin";
    $("authSession").hidden=!signedIn;
    msg("authState",signedIn?(state.shared?"已连接 FS 默认后台账号":"P2PAH 后台已登录"):state.role==="admin"?(state.shared?"FS 默认后台账号尚未连接，请点击连接。":"P2PAH 后台未登录，请在下方登录。") :"当前门禁为只读身份，无法登录后台。","auth-state "+(signedIn?"signed-in":"signed-out"));
  }
  function node(tag,text,cls) { const el=document.createElement(tag); if(text!==undefined)el.textContent=String(text); if(cls)el.className=cls; return el; }
  function cell(value) { return node("td",value ?? ""); }
  function button(label,fn) { const el=node("button",label,"secondary"); el.type="button"; el.onclick=fn; return el; }
  function clearPlan(reason="选择或动作已变更，请重新生成计划。") { state.plan=null; $("confirm").disabled=true; $("scopeChecked").checked=false; $("planPreview").hidden=true; msg("planMessage",reason); }
  let recovering = null;
  async function recoverSession() {
    if(recovering)return recovering;
    recovering=(async()=>{const previousOwner=state.owner; const data=await api('/api/bootstrap'); if(previousOwner&&previousOwner!==data.owner)throw new Error('登录身份已变化，请刷新页面。');state.csrf=data.csrf;state.role=data.role;state.owner=data.owner;state.shared=!!data.shared_backend_session;state.auth=!!data.backend_authenticated;if(state.shared&&state.role==='admin')await connectShared();else await status();})();
    try{await recovering;}finally{recovering=null;}
  }
  window.fc27PlayersRecoverSession=recoverSession;
  async function api(path,method="GET",body=null,raw=false,retry=true) {
    const response=await fetch(prefix+path,{method,credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json","X-CSRF-Token":state.csrf},body:body===null?undefined:JSON.stringify(body)});
    if(!response.ok){let detail={};try{detail=await response.json();}catch{}if(retry&&response.status===403&&detail.error==='BROWSER_SESSION_REQUIRED'){await recoverSession();return api(path,method,body,raw,false);}throw new Error(detail.error||"请求失败（"+response.status+"）");}
    return raw ? response : response.json();
  }
  async function status() {
    const data=await api("/api/status"); state.write=page==="new"?!!data.new_card_write_enabled:!!data.write_enabled; state.recommendWrite=!!data.existing_recommend_write_enabled; state.addTagsWrite=!!data.existing_add_tags_write_enabled;
    const latest=data.last_successful_collection;
    const sourceLabel=data.source_transport==="http_explicitly_approved"?"现有数据库（已批准只读使用）":data.source_transport==="http_unverified"?"来源未批准，上新被阻断":"HTTPS 数据库";
    msg("status","采集 "+(data.collector_enabled?"已启用":"关闭")+" · "+(page==="new"?"手动上新 ":"模型维护写入 ")+(state.write?"已开放":"关闭")+(page==="models"&&state.addTagsWrite?" · 手动添加标签已开放":"")+(page==="models"&&state.recommendWrite?" · 手动开启推荐已开放":"")+(page==="models"&&data.model_image_write_enabled?" · 图片绑定已开放":"")+" · "+sourceLabel+" · 后台 "+(data.backend_authenticated?"已登录":"未登录")+" · 最新候选 "+(latest?.total??"—")+" 条");
    const wasAuthenticated=state.auth;
    state.auth=!!data.backend_authenticated;
    updateConfirm();
    renderAuth();
    document.dispatchEvent(new CustomEvent("fc27players:context",{detail:{csrf:state.csrf,owner:state.owner,role:state.role,auth:state.auth,snapshot:data.latest_model_snapshot?.snapshot_id||"",imageWrite:!!data.model_image_write_enabled}}));
    if(wasAuthenticated&&!state.auth)msg("authMessage","后台会话已结束，请重新登录。","warn");
    if(state.owner)msg("identity",state.owner+" · "+(state.role==="admin"?"管理员":"只读")+" · "+(state.auth?"后台已登录":"后台未登录"),"pill");
    if(page==="models"&&state.auth&&!$("tagCatalog").options.length)await loadTagCatalog();
    if(page==="models"&&!state.auth)$("tagCatalog").replaceChildren();
    return data;
  }
  async function bootstrap() {
    const data=await api("/api/bootstrap"); state.csrf=data.csrf; state.role=data.role; state.owner=data.owner; state.write=!!data.write_enabled; state.auth=!!data.backend_authenticated; state.shared=!!data.shared_backend_session;
    msg("identity",data.owner+" · "+(data.role==="admin"?"管理员":"只读")+" · "+(state.auth?"后台已登录":"后台未登录"),"pill");
    renderAuth();
    for(const id of ["challenge","login","logout","prepare"]){$(id).disabled=data.role!=="admin";}
    $("scopeChecked").onchange=updateConfirm;
    $("confirm").onclick=confirmPlan;
    $("jobsRefresh").onclick=async()=>{
      try{await loadJobs();if(state.activeJobId)await showJob(state.activeJobId);}
      catch(error){msg("jobsList",error.message,"error");}
    };
    $("challenge").onclick=challenge;
    $("login").onclick=login;
    $("logout").onclick=logout;
    $("sharedLogin").onclick=()=>connectShared().catch(e=>msg("authMessage",e.message,"error"));
    if(state.shared&&state.role==="admin"&&!state.auth){try{await connectShared();}catch(e){msg("authMessage",e.message,"error");}}
    const current=await status();
    if(page==="new")await startNew(current);else await startModels(current);
    await loadJobs();
  }
  async function connectShared() {
    const button=$("sharedLogin"); button.disabled=true; button.textContent="正在连接…";
    try{const data=await api("/api/auth/shared","POST",{});state.csrf=data.csrf;state.auth=true;await status();msg("authMessage","已连接 FS 默认后台账号，写入仍须预览并人工确认。","ok");}
    catch(e){throw new Error(e.message==="BACKEND_AUTH_UNAVAILABLE"?"FS 后台会话暂不可用，请稍后重新连接。":e.message);}
    finally{button.disabled=false;button.textContent="连接 FS 默认后台账号";}
  }
  async function challenge() { try {const data=await api("/api/auth/challenge","POST",{});state.challenge=data.challenge_id;$("captchaImage").src=prefix+data.image_url;$("captchaImage").hidden=false;msg("authMessage","请填写后台账号、密码和验证码。");}catch(e){msg("authMessage",e.message,"error");} }
  async function login() { try {const data=await api("/api/auth/login","POST",{challenge_id:state.challenge,username:$("username").value,password:$("password").value,captcha:$("captcha").value});$("password").value="";$("captcha").value="";$("captchaImage").hidden=true;state.challenge="";state.csrf=data.csrf;msg("authMessage","后台登录成功。","ok");await status();if(page==="new")await loadCandidates();else await loadModels();}catch(e){$("password").value="";msg("authMessage",e.message,"error");} }
  async function logout() { try {await api("/api/auth/logout","POST",{});state.auth=false;$("password").value="";$("captcha").value="";$("captchaImage").hidden=true;state.challenge="";clearPlan("后台已退出；计划需重新生成。");await status();msg("authMessage","已退出后台。","ok");}catch(e){msg("authMessage",e.message,"error");} }
  function updateConfirm() {
    const plan=state.plan,canWrite=state.write||(page==="models"&&plan?.kind==="existing_action"&&((plan.action==="recommend_enable"&&state.recommendWrite)||(plan.action==="add_tags"&&state.addTagsWrite)));
    const reason=!plan?"请先生成完整计划。":state.role!=="admin"?"当前身份只读。":!state.auth?"请先登录 P2PAH 后台。":!canWrite?"当前动作尚未开放写入。":plan.blockers?.length?"计划有阻断项；不能确认。":Date.parse(plan.expires_at)<=Date.now()?"计划已过期，请重新预览生成。":!$("scopeChecked").checked?"请勾选已核对完整范围和动作。":"";
    $("confirm").disabled=!!reason; $("confirm").title=reason;
    if(plan&&$("scopeChecked").checked&&reason)msg("planMessage",reason,"warn");
  }
  async function confirmPlan() {
    if(!state.plan||!$("scopeChecked").checked)return;
    try {const data=await api("/api/plans/"+state.plan.plan_id+"/confirm","POST",{confirmed:true,plan_digest:state.plan.plan_digest});msg("planMessage","已创建持久任务 "+data.execution_id+"；请核对逐模型回读。","ok");$("confirm").disabled=true;await loadJobs();await showJob(data.execution_id);}catch(e){msg("planMessage",e.message,"error");}
  }
  function previewBase(plan,scopeLabel) {
    const root=$("planPreview");root.replaceChildren();root.hidden=false;
    root.append(node("h3","完整计划预览"),node("p","计划 ID："+plan.plan_id+" · "+scopeLabel+"："+(plan.scope_ids||[]).length+" · 有效期至 "+plan.expires_at));
    if(plan.blockers?.length)root.append(node("p","阻断项："+plan.blockers.map(code=>code==="UNRESOLVED_IMPORT"?"所选球员有未完成或结果未知的原任务":code).join("、"),"error"));
    if(plan.active_conflicts?.length){const ids=plan.active_conflicts.map(row=>row.futbin_id),jobs=[...new Set(plan.active_conflicts.map(row=>row.execution_id))];root.append(node("p","需先核对 "+ids.length+" 人："+ids.join("、")+"。原任务："+jobs.join("、")+"；请勿重复上新。仅给已建模型加标签时，请取消上架选择，并只勾选已有模型的标签。","warn"));for(const id of jobs)root.append(button("查看原任务 "+id.slice(0,8),()=>showJob(id).catch(e=>msg("planMessage",e.message,"error"))));}
    root.append(node("p","计划摘要："+plan.plan_digest,"muted"));
    return root;
  }
  function table(parent,headers,items) {const table=node("table"),head=node("thead"),tr=node("tr"),body=node("tbody");for(const title of headers)tr.append(node("th",title));head.append(tr);for(const values of items){const row=node("tr");for(const value of values)row.append(cell(value));body.append(row);}table.append(head,body);parent.append(table);}
  function parseTags(id) {const raw=$(id).value.trim();if(!raw)return [];const parts=raw.split(/[\s,，]+/).filter(Boolean);if(parts.some(x=>!/^\d+$/.test(x)||Number(x)<1))throw new Error("标签 ID 必须是正整数");return [...new Set(parts.map(Number))];}
  function ratingThreshold() {const value=Number($("ratingThreshold").value);if(!Number.isInteger(value)||value<40||value>99)throw new Error("评分阈值须为 40–99");return value;}
  function visibleCandidates() {const q=$("search").value.trim().toLocaleLowerCase(),threshold=Number($("ratingThreshold").value)||85;return state.rows.filter(row=>{const rating=row.rating==null||row.rating===""?NaN:Number(row.rating);if($("hideLow").checked&&Number.isFinite(rating)&&rating<threshold)return false;return !q||(String(row.futbin_id)+" "+(row.name||"")+" "+(row.common_name||"")).toLocaleLowerCase().includes(q);});}
  function candidateEligible(row,action) {return row.identity_status!=="ambiguous_futbin_id"&&(action!=="upload"||row.backend_status==="new");}
  function newSelectedSummary() {const visible=new Set(visibleCandidates().map(x=>String(x.futbin_id))),all=new Set([...state.selected.upload,...state.selected.tags,...state.selected.recommend]);const hidden=[...all].filter(id=>!visible.has(id)).length;msg("selectionSummary","已选 上架 "+state.selected.upload.size+" / 标签 "+state.selected.tags.size+" / 推荐 "+state.selected.recommend.size+"；当前筛选外 "+hidden);$("selectedList").textContent=["上架："+[...state.selected.upload].join(", "),"标签："+[...state.selected.tags].join(", "),"推荐："+[...state.selected.recommend].join(", ")].join("\n");}
  function renderCandidates() {
    const matched=visibleCandidates(),pages=Math.max(1,Math.ceil(matched.length/state.pageSize));state.candidatePage=Math.min(state.candidatePage,pages);
    const first=(state.candidatePage-1)*state.pageSize,items=matched.slice(first,first+state.pageSize),tbody=$("candidateRows");tbody.replaceChildren();
    for(const row of items){const id=String(row.futbin_id),tr=node("tr");tr.append(cell(row.name||row.common_name||""),cell(row.rating??"—"),cell(row.position||""),cell(id),cell(row.backend_status==="existing"?"已有 "+row.model_id:row.backend_status==="new"?"未建模型":"未核对"),cell(row.identity_status==="ambiguous_futbin_id"?"FUTBIN 冲突":"明确"));
      for(const action of ["upload","tags","recommend"]){const td=node("td"),box=node("input");box.type="checkbox";box.checked=state.selected[action].has(id);box.disabled=state.role!=="admin"||!candidateEligible(row,action);box.setAttribute("aria-label",action+" "+id);box.onchange=()=>{box.checked?state.selected[action].add(id):state.selected[action].delete(id);clearPlan();newSelectedSummary();};td.append(box);tr.append(td);}tbody.append(tr);}
    msg("candidateSummary","显示 "+items.length+" / 筛选 "+matched.length+" / 完整快照 "+state.rows.length);
    msg("pageInfo","第 "+state.candidatePage+" / "+pages+" 页");$("prev").disabled=state.candidatePage<=1;$("next").disabled=state.candidatePage>=pages;newSelectedSummary();
  }
  async function loadCandidates(requestedId="") {const serial=++state.candidateSerial,data=await api("/api/candidates"+(requestedId?"?collection_id="+encodeURIComponent(requestedId):""));if(serial!==state.candidateSerial)return;const id=data.collection?.id||"";if(state.collection&&id!==state.collection){for(const set of Object.values(state.selected))set.clear();clearPlan("候选快照已切换；旧快照选择已清空。请重新选择。");}state.collection=id;state.rows=data.items||[];state.candidatePage=1;if(data.collection?.filters_json){try{$("daysNew").value=String(JSON.parse(data.collection.filters_json).days_new);}catch{}}msg("collectionInfo",id?"快照 "+id.slice(0,8)+" · 完整读取 "+(data.collection?.read_count??data.total)+"/"+data.total+" · 来源更新时刻待核实":"尚无完整快照");renderCandidates();}
  async function startNew(current) {for(const id of ["collect","refresh","selectPage","selectFiltered","clearSelection"]){$(id).disabled=state.role!=="admin";}$("collect").onclick=async()=>{try{$("collect").disabled=true;const days=Number($("daysNew").value),data=await api("/api/collections","POST",{days_new:days});await loadCandidates(data.collection_id);msg("collectionInfo",days+" 天查询完整读取 "+data.read_count+"/"+data.total+" · 快照 "+data.collection_id.slice(0,8),"ok");await status();}catch(e){msg("candidateSummary",e.message,"error");}finally{$("collect").disabled=false;}};$("refresh").onclick=()=>loadCandidates(state.collection).catch(e=>msg("candidateSummary",e.message,"error"));$("search").oninput=()=>{state.candidatePage=1;renderCandidates();};$("hideLow").onchange=()=>{state.candidatePage=1;renderCandidates();};$("prev").onclick=()=>{state.candidatePage--;renderCandidates();};$("next").onclick=()=>{state.candidatePage++;renderCandidates();};$("selectPage").onclick=()=>selectCandidates(false);$("selectFiltered").onclick=()=>selectCandidates(true);$("clearSelection").onclick=()=>{state.selected[$("activeAction").value].clear();clearPlan();renderCandidates();};$("activeAction").onchange=newSelectedSummary;$("tagIds").oninput=()=>clearPlan();$("prepare").onclick=prepareNew;await loadCandidates(current.last_successful_collection?.id||"");}
  function selectCandidates(all){const action=$("activeAction").value,source=all?visibleCandidates():visibleCandidates().slice((state.candidatePage-1)*state.pageSize,state.candidatePage*state.pageSize);for(const row of source)if(candidateEligible(row,action))state.selected[action].add(String(row.futbin_id));clearPlan();renderCandidates();}
  async function prepareNew(){try{if(!state.collection)throw new Error("尚无完整候选快照");const tags=parseTags("tagIds"),threshold=ratingThreshold(),data=await api("/api/plans/new-cards","POST",{collection_id:state.collection,upload_futbin_ids:[...state.selected.upload],tag_futbin_ids:[...state.selected.tags],recommend_futbin_ids:[...state.selected.recommend],selected_tag_ids:tags,rating_threshold:threshold});state.plan=data;$("scopeChecked").checked=false;const root=previewBase(data,"FUTBIN ID");root.append(node("p","候选查询："+data.days_new+" 天 · 低分阈值 "+data.rating_threshold+" · 数据快照摘要 "+data.snapshot_digest));if(data.direct_items?.some(item=>item.auto_image))root.append(node("p","确认后为新卡自动补图，优先取 FUT.GG 成品图，取不到时用同卡素材合成。素材不足仍照常录入，待补图名单见回执。"));if(data.low_rating_ids?.length)root.append(node("p","低于阈值，需额外核对："+data.low_rating_ids.join(", "),"warn"));const rows=(data.scope_ids||[]).map(id=>[id,(data.upload_futbin_ids||[]).includes(id)?"上架":"—",(data.tag_futbin_ids||[]).includes(id)?"添加 "+(data.selected_tag_ids||[]).join(","):"—",(data.recommend_futbin_ids||[]).includes(id)?"开启":"—",data.existing_model_map?.[id]??"新模型"]);table(root,["FUTBIN ID","上架","标签","推荐","后台模型 ID"],rows);msg("planMessage",data.blockers?.length?"只读计划已生成；阻断项需先解决。":"请逐行核对后勾选确认。",data.blockers?.length?"warn":"ok");updateConfirm();}catch(e){clearPlan(e.message);msg("planMessage",e.message,"error");}}
  function modelCriteria(){return {keyword:$("keyword").value.trim(),is_rec:$("recommendFilter").value,tag_id:$("filterTagId").value.trim(),tag_name:$("filterTagName").value.trim()};}
  async function loadModels(){if(!state.snapshot){msg("modelSummary","尚无完整后台模型快照；点击“完整读取全部模型”。");return;}const query=new URLSearchParams({snapshot_id:state.snapshot,page:String(state.modelPage),per_page:String(state.pageSize)});for(const [key,value]of Object.entries(state.filter))if(value)query.set(key,value);const serial=++state.querySerial,data=await api("/api/models?"+query);if(serial!==state.querySerial)return;state.modelResult=data;renderModels();}
  function takeModelImage(modelId, feedback) {
    state.modelSelected.clear();
    state.modelSelected.add(modelId);
    clearPlan();
    renderModelSelection();
    return window.fc27PlayersPrepareModelImage(feedback);
  }
  function renderModels() {
    const data = state.modelResult;
    if (!data) return;
    const tbody = $("modelRows");
    tbody.replaceChildren();
    for (const row of data.items) {
      const tr = node("tr"), td = node("td"), box = node("input");
      box.type = "checkbox";
      box.value = row.model_id;
      box.setAttribute("aria-label", "选择模型 " + row.model_id);
      box.onchange = () => {
        box.checked ? state.modelSelected.add(row.model_id) : state.modelSelected.delete(row.model_id);
        clearPlan();
        renderModelSelection();
      };
      td.append(box);
      const image = node("td"), feedback = node("div", "", "muted");
      feedback.id = `model-image-status-${row.model_id}`;
      const quick = button("取这张图", () => takeModelImage(row.model_id, feedback));
      quick.disabled = true;
      quick.dataset.imageQuick = "";
      quick.setAttribute("aria-label", `取这张图，模型 ${row.model_id}`);
      quick.setAttribute("aria-describedby", feedback.id);
      image.append(quick, feedback);
      tr.append(td, cell(row.model_id), cell(row.futbin_id), cell(row.title),
        cell(row.is_rec === 1 ? "已开启" : row.is_rec === 0 ? "已关闭" : "未知"),
        cell((row.tag_ids || []).map(id => id + (data.tag_catalog?.[id] ? " " + data.tag_catalog[id] : "")).join("；")),
        cell(row.status === 1 ? "上架" : row.status === 0 ? "未上架" : "未知"), image);
      tbody.append(tr);
    }
    msg("modelSummary", `当前筛选 ${data.filtered_total} / 完整读取 ${data.read_count} / 后台总数 ${data.total}`);
    msg("snapshotInfo", `快照 ${state.snapshot.slice(0, 8)} · ${data.created_at}`);
    const pages = Math.max(1, Math.ceil(data.filtered_total / state.pageSize));
    msg("pageInfo", `第 ${state.modelPage} / ${pages} 页；本页 ${data.items.length} 条`);
    $("prev").disabled = state.modelPage <= 1;
    $("next").disabled = state.modelPage >= pages;
    renderModelSelection();
  }
  function renderModelSelection() {
    const visible = new Set(state.modelResult?.filtered_model_ids || []);
    const ids = [...state.modelSelected].sort((a, b) => a - b);
    const hidden = ids.filter(id => !visible.has(id)).length;
    for (const box of $("modelRows").querySelectorAll('input[type="checkbox"]')) {
      box.checked = state.modelSelected.has(Number(box.value));
    }
    msg("selectionSummary", `已选 ${ids.length} 个模型；当前筛选外 ${hidden} 个`);
    $("selectedList").textContent = "已选模型 ID（含跨页）：\n" + ids.join(", ");
    document.dispatchEvent(new CustomEvent("fc27players:model-selection", {detail: ids}));
  }
  async function refreshModelSnapshot(){const data=await api("/api/models/refresh","POST",{});state.snapshot=data.snapshot_id;state.modelSelected.clear();clearPlan("后台快照已刷新；请重新选择模型。");state.modelPage=1;await loadModels();await status();return state.snapshot;}
  window.fc27PlayersRefreshModels=refreshModelSnapshot;
  async function startModels(current){state.snapshot=current.latest_model_snapshot?.snapshot_id||"";$("refreshModels").disabled=state.role!=="admin";$("refreshModels").onclick=async()=>{try{$("refreshModels").disabled=true;await refreshModelSnapshot();}catch(e){msg("modelSummary",e.message,"error");}finally{$("refreshModels").disabled=false;}};$("applyFilters").onclick=async()=>{state.filter=modelCriteria();state.modelPage=1;try{await loadModels();}catch(e){msg("modelSummary",e.message,"error");}};$("resetFilters").onclick=async()=>{for(const id of ["keyword","filterTagId","filterTagName"])$(id).value="";$("recommendFilter").value="";state.filter={};state.modelPage=1;try{await loadModels();}catch(e){msg("modelSummary",e.message,"error");}};$("prev").onclick=()=>{state.modelPage--;loadModels().catch(e=>msg("modelSummary",e.message,"error"));};$("next").onclick=()=>{state.modelPage++;loadModels().catch(e=>msg("modelSummary",e.message,"error"));};$("selectPage").onclick=()=>{for(const row of state.modelResult?.items||[])state.modelSelected.add(row.model_id);clearPlan();renderModels();};$("selectFiltered").onclick=()=>{for(const id of state.modelResult?.filtered_model_ids||[])state.modelSelected.add(id);clearPlan();renderModels();};$("clearSelection").onclick=()=>{state.modelSelected.clear();clearPlan();renderModels();};$("showSelected").onclick=()=>{$("selectedList").hidden=!$("selectedList").hidden;renderModelSelection();};$("modelAction").onchange=()=>{clearPlan();$("actionTagIds").disabled=!$("modelAction").value.includes("tags");};$("actionTagIds").oninput=()=>clearPlan();$("prepare").onclick=prepareModels;$("exportTxt").onclick=exportTxt;$("actionTagIds").disabled=false;if(state.snapshot&&state.auth)try{await loadModels();}catch(e){msg("modelSummary",e.message,"error");}else msg("modelSummary","后台未登录或没有完整模型快照；请登录后读取。","warn");}
  async function prepareModels(){try{if(!state.snapshot||!state.modelSelected.size)throw new Error("先完整读取并选择至少一个模型");const action=$("modelAction").value,tags=action.includes("tags")?parseTags("actionTagIds"):[],data=await api("/api/plans/existing-actions","POST",{snapshot_id:state.snapshot,selected_model_ids:[...state.modelSelected].sort((a,b)=>a-b),action,tag_ids:tags});state.plan=data;$("scopeChecked").checked=false;const root=previewBase(data,"模型");root.append(node("p","动作："+action+" · 标签："+(data.tag_ids||[]).map(id=>id+" "+(data.tag_names?.[id]||"")).join("、")+" · 实际变更 "+data.actual_change_count+" · 无变更 "+data.no_change_count));table(root,["模型 ID","FUTBIN ID","标题","写入前标签","写入后标签","写入前推荐","写入后推荐","结果"],(data.items||[]).map(item=>[item.model_id,item.futbin_id,item.title,(item.before.tag_ids||[]).join(","),(item.after.tag_ids||[]).join(","),item.before.is_rec,item.after.is_rec,item.requires_write?"待执行":"无变化"]));msg("planMessage",data.blockers?.length?"计划有阻断项；不能确认。":"已生成完整只读计划，请逐模型核对。",data.blockers?.length?"warn":"ok");updateConfirm();}catch(e){clearPlan(e.message);msg("planMessage",e.message,"error");}}
  async function exportTxt(){try{if(!state.snapshot||!state.modelSelected.size)throw new Error("请先选择模型");const response=await api("/api/models/export","POST",{snapshot_id:state.snapshot,selected_model_ids:[...state.modelSelected].sort((a,b)=>a-b)},true),blob=await response.blob(),url=URL.createObjectURL(blob),a=node("a");a.href=url;a.download="fc27_selected_futbin_ids.txt";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);msg("planMessage","已导出 "+state.modelSelected.size+" 个模型对应的 FUTBIN ID。","ok");}catch(e){msg("planMessage",e.message,"error");}}
  const jobTimeFormatter = new Intl.DateTimeFormat("sv-SE", {
    timeZone:"Asia/Shanghai", year:"numeric", month:"2-digit", day:"2-digit",
    hour:"2-digit", minute:"2-digit", second:"2-digit", hourCycle:"h23"
  });
  function jobTime(value){
    const date=new Date(value);
    return value&&!Number.isNaN(date.getTime())?jobTimeFormatter.format(date)+" 北京时间":value||"—";
  }
  const imagePrecheckErrors={
    IMAGE_UPLOAD_SIGNER_NOT_FOUND:"Admin 上传组件已下线，需要更新",
    IMAGE_UPLOAD_CONTRACT_CHANGED:"Admin 上传组件已变更，需要核对",
    IMAGE_UPLOAD_PRECHECK_FAILED:"Admin 上传前检查失败"
  };
  function setImageJobStatus(id, message, kind="muted"){
    if(state.imageJobId!==id)return;
    const summary=message+" 任务 "+id+"。";
    if($("imageResult").textContent!==summary)msg("imageResult",summary,kind);
  }
  function imageJobError(job){
    const detail=job.events?.at(-1)?.detail;
    if(job.step==="image_not_started")return imagePrecheckErrors[detail?.error_code];
    if(job.step==="image_unknown"&&detail?.error_type){
      const reasons={IMAGE_MODEL_CHANGED:"Admin 当前图片与原计划不一致",IMAGE_READBACK_INCOMPLETE:"Admin 回读的图片与本次附件不一致",IMAGE_READBACK_UNAVAILABLE:"暂时无法读取 Admin 上的图片",IMAGE_UPLOAD_REJECTED:"Admin 拒收图片",IMAGE_UPLOAD_RECEIPT_MISSING:"Admin 未返回附件回执",IMAGE_UPLOAD_RESPONSE_INVALID:"Admin 附件回执格式不符",IMAGE_UPLOAD_UNKNOWN:"Admin 上传结果未知",AdminHttpError:"Admin 请求未成功返回",StateError:"需要核对 Admin 模型与原附件"};
      const code=detail.error_code||detail.error_type;
      const upstream={unsupported_file_format:"格式不受支持",invalid_upload_signature:"上传签名验证失败",file_size_rejected:"图片超过后台体积限制"};
      const evidence=[upstream[detail.upstream_reason],detail.upstream_code].filter(value=>value!==undefined).join(" · ");
      return "图片任务已暂停："+(reasons[code]||code)+(evidence?"（"+evidence+"）":"");
    }
  }
  function renderImageJobStatus(job){
    if(state.imageJobId!==job.id)return;
    const items=job.items||[];
    const progress="已核验 "+items.filter(item=>item.status==="verified").length+" / "+items.length+" 张。";
    if(job.status==="queued")setImageJobStatus(job.id,"图片任务正在排队。"+progress);
    else if(job.status==="running")setImageJobStatus(job.id,"正在上传并核验图片。"+progress);
    else if(job.status==="completed_readback")setImageJobStatus(job.id,"图片任务已完成。"+progress,"ok");
    else setImageJobStatus(job.id,(imageJobError(job)||"图片任务已停止，请查看任务详情")+"。"+progress,
      job.status==="failed"?"error":"warn");
  }
  function jobIsRunning(job){return job.status==="queued"||job.status==="running";}
  function readJob(id){return api("/api/jobs/"+encodeURIComponent(id));}
  async function followImageJob(id){
    clearTimeout(state.imageJobPoll);
    let job;
    try{job=await readJob(id);}
    catch{
      if(state.imageJobId!==id)return;
      state.imageJobFollowing=false;
      setImageJobStatus(id,"暂时无法读取图片任务状态，请在任务进度中刷新。","warn");
      return;
    }
    if(state.imageJobId!==id)return;
    if(state.activeJobId===id)await showJob(id,false,job);
    else renderImageJobStatus(job);
    if(state.imageJobId!==id)return;
    if(jobIsRunning(job))state.imageJobPoll=setTimeout(()=>followImageJob(id),2500);
    else{
      state.imageJobFollowing=false;
      await loadJobs().catch(error=>msg("jobsList",error.message,"error"));
    }
  }
  window.fc27PlayersFollowImageJob=(id)=>{
    clearTimeout(state.jobPoll);
    state.activeJobId=id;
    state.imageJobId=id;
    state.imageJobFollowing=true;
    return followImageJob(id);
  };
  async function loadJobs(){const data=await api("/api/jobs"),root=$("jobsList");root.replaceChildren();if(!data.items?.length){root.textContent="暂无任务";return;}const history=node("details");history.append(node("summary","较早任务（"+Math.max(0,data.items.length-5)+" 条）"));for(const [index,job] of data.items.entries()){const row=node("div",undefined,"job-row");row.append(node("span",jobTime(job.created_at)),node("span",job.status),node("span","步骤 "+job.step),button("查看结果",()=>showJob(job.id).catch(e=>msg("jobsList",e.message,"error"))));(index<5?root:history).append(row);}if(data.items.length>5)root.append(history);}
  async function showJob(id, following=false, snapshot=null){
    clearTimeout(state.jobPoll);
    state.activeJobId=id;
    const serial=state.jobSerial=(state.jobSerial||0)+1;
    const job=snapshot||await readJob(id);
    if(state.jobSerial!==serial)return;
    const root=$("jobResult");
    root.hidden=false;
    root.replaceChildren(node("h3","任务 "+job.id),node("p","状态："+job.status+" · 当前步骤："+job.step+" · 更新："+jobTime(job.updated_at)));
    const imageError=imageJobError(job);
    if(imageError)root.append(node("p",imageError+"。","warn"));
    renderImageJobStatus(job);
    const phases=new Map();for(const event of job.events||[]){const fid=event.detail?.futbin_id;if(fid&&event.step.startsWith("direct_"))phases.set(fid+":"+event.step,{fid,step:event.step,status:event.status,detail:event.detail});}
    const verified=new Set((job.items||[]).filter(item=>item.status==="verified").map(item=>String(item.after?.futbin_id??item.planned?.futbin_id??"")));
    const cards=[...phases.values()].filter(row=>row.step==="direct_image");
    const missing=cards.filter(row=>row.status==="skipped").map(row=>row.fid);
    const uploaded=cards.filter(row=>row.status==="confirmed");
    const composed=uploaded.filter(row=>row.detail.fetch_events?.includes("CARD_COMPOSED_SOURCE"));
    if(uploaded.length)root.append(node("p","已上传新卡图片 "+uploaded.length+" 张，其中自动合成 "+composed.length+" 张。"));
    if(missing.length)root.append(node("p","待补图（FUTBIN ID）"+missing.join("、")+"。可在已有模型页选中后自动取图或上传本地图片。","warn"));
    const stepName=step=>step==="direct_image"?"补图上传":step==="direct_add"?"新增模型":step==="direct_shelves"?"上架":step.startsWith("direct_product_slug_")?"商品 slug":step==="direct_sync"?"同步价格":step.startsWith("direct_product_status_")?"商品启用":step.slice(7);
    const unknownText=new Map();
    for(const row of phases.values()){if(row.status!=="unknown"||verified.has(String(row.fid))||unknownText.has(row.fid))continue;const reason=row.detail?.diagnostic?.response_msg;unknownText.set(row.fid,row.fid+"（"+stepName(row.step)+(reason?"：Admin 返回“"+reason+"”":"")+"）");}
    const unknown=[...unknownText.keys()],waiting=[...new Set([...phases.values()].filter(row=>row.step==="direct_shelves"&&row.status==="accepted").map(row=>row.fid))];
    if(unknown.length)root.append(node("p","写入结果待核对（"+unknown.length+" 人）："+[...unknownText.values()].join("、")+"。请先核对原请求；系统不会重复发送已派发的请求。","warn"));
    if(waiting.length)root.append(node("p","上架请求已受理、等待读回（"+waiting.length+" 人）。接续原任务会先只读核对，不重复上架。","warn"));
    if(job.can_resume&&state.role==="admin"&&state.auth){
      const pending=state.resumePending||(state.resumePending=new Map());
      const hint=node("p",job.image_resume?"继续本批次未完成的图片。已完成的图片会跳过，已上传的附件会复用。":"继续未完成步骤；已完成的球员不会重复新增。"),message=node("p","");
      message.setAttribute("role","status");message.setAttribute("aria-live","polite");
      const resume=button(job.image_resume?"继续上传":"继续原任务",async()=>{
        if(pending.has(id))return;
        const progress={button:resume,message};pending.set(id,progress);
        resume.disabled=true;message.textContent="正在接续原任务…";
        let submitted=false;
        try{
          await api("/api/jobs/"+encodeURIComponent(id)+"/resume","POST",{confirmed:true},false,false);
          submitted=true;
          pending.delete(id);
            if(state.activeJobId===id){
              if(job.image_resume&&$("imageResult"))await window.fc27PlayersFollowImageJob(id);
              else await showJob(id);
            }
          await loadJobs();
        }catch(error){
          progress.message.textContent=(submitted?"已提交，暂未读到结果：":"未能接续：")+error.message+"。请刷新任务查看原任务状态。";
        }finally{
          pending.delete(id);
          progress.button.disabled=false;
        }
      });
      if(pending.has(id)){const progress=pending.get(id);progress.button=resume;progress.message=message;resume.disabled=true;message.textContent="正在接续原任务…";}
      root.append(hint,resume,message);
    }
    if(job.items?.length)table(root,["模型 ID","状态","写前","回读"],job.items.map(item=>[item.model_id,item.status,JSON.stringify(item.before||item.planned?.before||{}),JSON.stringify(item.after||{})]));if(job.events?.length)table(root,["时间","步骤","状态","详情"],job.events.map(event=>[jobTime(event.created_at),event.step,event.status,JSON.stringify(event.detail)]));
    if(jobIsRunning(job)&&!(state.imageJobId===id&&state.imageJobFollowing)){
      state.jobPoll=setTimeout(()=>showJob(id,true).catch(error=>{
        if(state.jobSerial===serial+1&&state.activeJobId===id)
          root.append(node("p","暂时无法刷新任务："+error.message+"。请点击刷新任务查看。","warn"));
      }),2500);
    }else if(following&&!jobIsRunning(job))await loadJobs();
  }
  async function loadTagCatalog(){try{const data=await api("/api/tags"),select=$("tagCatalog");select.replaceChildren();for(const item of data.items||[]){const option=node("option",String(item.name||"")+" ("+item.id+")");option.value=String(item.id);select.append(option);}msg("tagCatalogSummary","FC27 Players 标签 "+select.options.length+" 个；筛选标签与操作标签独立。","ok");}catch(e){msg("tagCatalogSummary",e.message,"error");}}
  function syncSelectedTags(){const selected=[...$("tagCatalog").selectedOptions].map(item=>item.value);$("actionTagIds").value=selected.join(",");clearPlan();}
  async function advancedSearch(){const fields={q:"advQ",rating_min:"advRatingMin",rating_max:"advRatingMax",position:"advPosition",league:"advLeague",club:"advClub",nation:"advNation",price_platform:"advPricePlatform",price_min:"advPriceMin",price_max:"advPriceMax",playstyle:"advPlaystyle",ps_type:"advPsType"},criteria={};for(const [key,id]of Object.entries(fields)){const value=$(id).value.trim();if(value)criteria[key]=value;}const result=$("advancedResult");result.hidden=false;$("selectAdvanced").disabled=true;try{if(!state.snapshot)throw new Error("先读取完整后台模型快照");if(!Object.keys(criteria).length)throw new Error("请至少填写一个球员库属性条件");result.textContent="正在完整读取球员库筛选结果…";const data=await api("/api/models/intersect","POST",{snapshot_id:state.snapshot,criteria});state.advanced=data;result.textContent="球员库命中 "+data.source_total+" / 完整读取 "+data.read_count+"；已建模型 "+data.matched_model_count+"；未建模型 "+data.unlisted_count+"；身份歧义卡 "+data.ambiguous_count+"。\n命中模型 ID："+data.matched_model_ids.join(", ")+(data.ambiguous_futbin_ids.length?"\n歧义 FUTBIN ID："+data.ambiguous_futbin_ids.join(", "):"");$("selectAdvanced").disabled=!data.matched_model_count;}catch(e){state.advanced=null;result.textContent="高级球员库筛选失败："+e.message+"。后台模型基础筛选仍可使用。";}}
  async function unlistPreflight(){const result=$("unlistPreview");result.hidden=false;result.replaceChildren();try{if(!state.snapshot||!state.modelSelected.size)throw new Error("先选择至少一个后台模型");const data=await api("/api/plans/unlist-preview","POST",{snapshot_id:state.snapshot,selected_model_ids:[...state.modelSelected].sort((a,b)=>a-b)});result.append(node("h3","下架只读预检 · 无写入入口"),node("p","计划 "+data.plan_id+" · 阻断："+data.blockers.join("、"),"warn"));table(result,["模型 ID","FUTBIN ID","关联商品数","商品 ID"],data.selected_model_ids.map((id,index)=>[id,data.scope_ids[index],data.product_count_by_model[id],(data.product_ids_by_model[id]||[]).join(", ")]));result.append(node("p","若另行授权，步骤："+data.steps.join(" → ")));}catch(e){result.append(node("p",e.message,"error"));}}
  function saveFilters(){try{const value=page==="new"?{days_new:$("daysNew").value,search:$("search").value,hide_low:$("hideLow").checked,threshold:$("ratingThreshold").value}:{keyword:$("keyword").value,is_rec:$("recommendFilter").value,tag_id:$("filterTagId").value,tag_name:$("filterTagName").value};localStorage.setItem("fc27players_filters_"+page,JSON.stringify(value));msg(page==="new"?"candidateSummary":"modelSummary","筛选条件已保存；选择 ID 与写入确认未保存。","ok");}catch(e){msg(page==="new"?"candidateSummary":"modelSummary","保存筛选条件失败："+e.message,"error");}}
  function restoreFilters(){try{const raw=localStorage.getItem("fc27players_filters_"+page);if(!raw)throw new Error("没有已保存的筛选条件");const value=JSON.parse(raw);if(page==="new"){$("daysNew").value=["1","3","7","14","30"].includes(value.days_new)?value.days_new:"3";$("search").value=String(value.search||"").slice(0,200);$("hideLow").checked=value.hide_low!==false;$("ratingThreshold").value=String(value.threshold||85);ratingThreshold();state.candidatePage=1;renderCandidates();msg("collectionInfo","筛选条件已恢复；选择天数需重新点击完整拉取，未恢复旧选择。","warn");}else{$("keyword").value=String(value.keyword||"").slice(0,200);$("recommendFilter").value=["","0","1"].includes(value.is_rec)?value.is_rec:"";$("filterTagId").value=String(value.tag_id||"").slice(0,20);$("filterTagName").value=String(value.tag_name||"").slice(0,200);$("applyFilters").click();}clearPlan("只恢复了筛选条件；请重新核对本次选择和动作。");}catch(e){msg(page==="new"?"candidateSummary":"modelSummary","恢复筛选条件失败："+e.message,"error");}}
  $("saveFilters").onclick=saveFilters;$("restoreFilters").onclick=restoreFilters;
  if(page==="models"){$("loadTags").onclick=loadTagCatalog;$("tagCatalog").onchange=syncSelectedTags;$("selectAllTags").onclick=()=>{for(const option of $("tagCatalog").options)option.selected=true;syncSelectedTags();};$("clearTags").onclick=()=>{for(const option of $("tagCatalog").options)option.selected=false;syncSelectedTags();};$("advancedSearch").onclick=advancedSearch;$("selectAdvanced").onclick=()=>{if(!state.advanced||state.advanced.snapshot_id!==state.snapshot){$("advancedResult").textContent="后台快照已变化，请重新生成交集。";return;}for(const id of state.advanced.matched_model_ids)state.modelSelected.add(id);clearPlan();renderModels();};$("unlistPreflight").onclick=unlistPreflight;}
  if(page==="new")$("ratingThreshold").oninput=()=>{state.candidatePage=1;clearPlan();renderCandidates();};
  bootstrap().catch(error=>msg("status",error.message,"error"));
})();
