// Assign a distinct listing affix to each target. A shared tag can never score twice.
function coverage(actual, targets, matches) {
  const assigned = new Map();
  function place(target, seen) {
    for (let i = 0; i < actual.length; i++) {
      if (seen.has(i) || !matches(actual[i], targets[target])) continue;
      seen.add(i);
      if (!assigned.has(i) || place(assigned.get(i), seen)) {
        assigned.set(i, target);
        return true;
      }
    }
    return false;
  }
  targets.forEach((_, index) => place(index, new Set()));
  const hit = new Set(assigned.values());
  const base = targets.filter(t => !t.horadric);
  const regular = targets.filter((t,i) => !t.horadric && hit.has(i)).length;
  return {regular, total:base.length, extra:hit.size-regular, extraTotal:targets.length-base.length,
    matchedIndices:[...hit].sort((a,b)=>a-b),
    matched:targets.filter((_,i)=>hit.has(i)).map(t=>t.name), missing:targets.filter((_,i)=>!hit.has(i)).map(t=>t.name)};
}

function comparePicks(a,b,mode) {
  return b.fit.regular-a.fit.regular || b.fit.extra-a.fit.extra || (b.fit.selected||0)-(a.fit.selected||0) ||
    (mode==='ga' ? (b.ga??-1)-(a.ga??-1) || a.price-b.price : a.price-b.price || (b.ga??-1)-(a.ga??-1)) ||
    Number(a.id)-Number(b.id);
}

// Assignment across shared slots, including interchangeable rings. Each slot has a
// private blank choice. No more than N distinct candidates per slot can be needed.
function allocate(choices) {
  const n=choices.length;
  if (!n) return [];
  const resources=new Map();
  const rows=choices.map(list=>{
    const best=new Map();
    for (const p of list) {
      const resource=p.uniqueName ? 'unique:'+p.uniqueName : 'listing:'+p.id;
      if (best.has(resource)) continue;
      if (!resources.has(resource)) resources.set(resource,resources.size);
      best.set(resource,p);
      if (best.size===n) break;
    }
    return best;
  });
  const m=resources.size+n, matrix=rows.map((row,i)=>{
    const costs=Array(m).fill(1e12);
    costs[resources.size+i]=0;
    let rank=0;
    for (const [key,p] of row) {
      const full=Number(p.fit.total>0 && p.fit.regular===p.fit.total);
      costs[resources.get(key)]=-(p.fit.regular*1e8+full*1e6+p.fit.extra*1e4+1000-rank++);
    }
    return costs;
  });
  const u=Array(n+1).fill(0), v=Array(m+1).fill(0), owner=Array(m+1).fill(0), via=Array(m+1).fill(0);
  for (let i=1;i<=n;i++) {
    owner[0]=i;
    const dist=Array(m+1).fill(Infinity), used=new Set();
    let col=0;
    do {
      used.add(col);
      const row=owner[col];
      let delta=Infinity,next=0;
      for(let j=1;j<=m;j++) if(!used.has(j)){
        const cost=matrix[row-1][j-1]-u[row]-v[j];
        if(cost<dist[j]){dist[j]=cost;via[j]=col;}
        if(dist[j]<delta){delta=dist[j];next=j;}
      }
      for(let j=0;j<=m;j++) if(used.has(j)){u[owner[j]]+=delta;v[j]-=delta;}else dist[j]-=delta;
      col=next;
    } while(owner[col]);
    do {const previous=via[col];owner[col]=owner[previous];col=previous;}while(col);
  }
  const result=Array(n).fill(null);
  for(const [key,index] of resources){const i=owner[index+1]-1;if(i>=0)result[i]=rows[i].get(key)||null;}
  return result;
}

const OFFERS_PER_PAGE = 9;

// armory-stock.js
var STORE = "https://www.mmoexp.com";
var REALM = "15943";
var VALID_FOR = 9e4;
var RETRY_AFTER = 15e3;
var UNKNOWN = Object.freeze({ state: "unknown", checkedAt: 0 });
var ids = /^[1-9]\d{0,15}$/;
var same = (left, right) => String(left) === String(right);
const seasonOpensAt = Date.parse('2026-12-01T17:30:00Z');
const eligibility = { numbers: new Set(), checkedAt: 0, pending: null };
async function refreshSeasonListings() {
  if (Date.now() < seasonOpensAt || Date.now() - eligibility.checkedAt < 60000) return;
  if (!eligibility.pending) {
    eligibility.pending = (async () => {
      const response = await fetch('D4-Build-Shop.html?inventory=season16', {cache:'no-store',credentials:'omit',signal:AbortSignal.timeout(10000)});
      if (!response.ok) throw Error('Season inventory could not be checked');
      const data = await response.json();
      if (data.season !== 16 || !Array.isArray(data.numbers) || !data.numbers.every(n=>Number.isSafeInteger(n)&&n>0)) throw Error('Invalid season inventory');
      eligibility.numbers = new Set(data.numbers);
      eligibility.checkedAt = Date.now();
    })().finally(()=>{eligibility.pending=null});
  }
  return eligibility.pending;
}
function isCurrentSeasonListing(row) {
  return Date.now() >= seasonOpensAt && row?.game_area_format === 'Season 16 Softcore' &&
    String(row.aid) === '15943' && eligibility.numbers.has(Number(row.mid));
}

function identity(item) {
  if (!item) return null;
  const number = String(item.name || "").match(/#(\d+)\s*$/)?.[1];
  if (!number || !ids.test(number) || !ids.test(item.id) || !ids.test(item.cid) || ![1887, 1943, 8775, 5221].includes(Number(item.categoryId)) || !same(item.realm, REALM)) return null;
  return { id: String(item.id), number, cid: String(item.cid), category: String(item.categoryId), realm: REALM };
}
function classifyEquipmentStock(index, item) {
  const wanted = identity(item);
  if (!wanted || !Array.isArray(index?.list) || !/^\d+$/.test(String(index.total))) return { state: "unknown" };
  const total = Number(index.total);
  if (total < index.list.length) return { state: "unknown" };
  const matches = index.list.filter((row2) => same(row2?.id, wanted.id));
  if (!matches.length) return { state: total === index.list.length ? "unavailable" : "unknown" };
  if (matches.length !== 1) return { state: "unknown" };
  const row = matches[0];
  if (!isCurrentSeasonListing(row)) return {state:"unavailable"};
  if (!same(row.mid, wanted.number) || !same(row.gid, 456) || !same(row.aid, wanted.realm) || !same(row.cid, wanted.cid) || !String(row.title || "").trim().endsWith("#" + wanted.number)) return { state: "unknown" };
  if (same(row.status, 0)) return { state: "unavailable" };
  if (!same(row.status, 1) || !same(row.auto_off, 1) || row.has_sku == null || ![false, 0, "0"].includes(row.has_sku) || Object.keys(row.saleprop || {}).length) return { state: "unknown" };
  const quantity = Number(row.total);
  const group2 = Number(row.num);
  const price = Number(row.price_discount ?? row.price);
  if (!/^\d+$/.test(String(row.total)) || !Number.isSafeInteger(quantity) || !Number.isSafeInteger(group2) || group2 < 1 || !same(row.min_qty, 1) || !Number.isFinite(price) || price <= 0) return { state: "unknown" };
  return quantity >= group2 ? { state: "available", price } : { state: "unavailable" };
}
async function fetchEquipmentStock(item, signal) {
  await refreshSeasonListings();
  const ref = identity(item);
  if (!ref || location.origin !== STORE) return { state: "unknown" };
  const form = new URLSearchParams({
    site_id: "266",
    Game_id: "456",
    page: "1",
    top_cid: "2",
    aid: REALM,
    category_id: ref.category,
    keyword: ref.number,
    perpage: "12",
    level: "1",
    get_about_multi_by_cid: "1"
  });
  const response = await fetch("/ajax/goods", {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    redirect: "error",
    headers: { "X-Requested-With": "XMLHttpRequest" },
    body: form,
    signal
  });
  if (!response.ok) throw Error("Store lookup failed");
  return classifyEquipmentStock((await response.json())?.goods?.index, item);
}
function createArmoryStock({ onUpdate = () => {
}, lookup = fetchEquipmentStock, doc = document } = {}) {
  let queue = [], active = 0, generation = 0, expiryTimer;
  const cache = /* @__PURE__ */ new Map(), pending = /* @__PURE__ */ new Map(), cards = /* @__PURE__ */ new Map(), inView = /* @__PURE__ */ new Set();
  const itemKey = (item) => {
    const ref = identity(item);
    return ref ? [ref.realm, ref.category, ref.cid, ref.id, ref.number].join("/") : null;
  };
  const ttl = (result) => result.state === "unknown" ? RETRY_AFTER : VALID_FOR;
  const fresh = (key2) => {
    const result = cache.get(key2);
    return result && Date.now() < result.checkedAt + ttl(result) ? result : null;
  };
  function get(item) {
    const key2 = itemKey(item);
    if (doc.hidden || !key2) return UNKNOWN;
    return fresh(key2) || (pending.has(key2) ? { state: "checking", checkedAt: 0 } : UNKNOWN);
  }
  function paint(card, item) {
    const label = card.querySelector("[data-stock-label]");
    const result = get(item);
    card.dataset.stockState = result.state;
    if (!label) return;
    const expired = !result.checkedAt && cache.has(itemKey(item)) && result.state !== "checking";
    const labels = { available: "In stock", unavailable: "No longer available", checking: "Checking stock\u2026", unknown: expired ? "Stock check expired" : "Stock unconfirmed" };
    const time = result.checkedAt ? new Date(result.checkedAt).toLocaleTimeString(void 0, { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "";
    label.textContent = result.state === "unknown" && !doc.hidden && inView.has(card) && identity(item) ? "" : labels[result.state];
    label.title = time ? "Checked at " + time : labels[result.state];
    if (result.state === "unknown" && !doc.hidden && inView.has(card) && identity(item)) {
      const retry = doc.createElement("button");
      retry.type = "button";
      retry.className = "text-button stock-retry";
      retry.textContent = "Check stock";
      retry.onclick = () => {
        void check(item, { force: true });
      };
      label.append(" ", retry);
    }
  }
  function update(item) {
    const key2 = itemKey(item);
    for (const [card, entry] of cards) if (itemKey(entry) === key2) paint(card, entry);
    onUpdate(item, get(item));
  }
  function scheduleExpiry() {
    clearTimeout(expiryTimer);
    if (doc.hidden) return;
    let next = Infinity;
    const now = Date.now();
    for (const item of cards.values()) {
      const result = cache.get(itemKey(item));
      if (!result) continue;
      const end = result.checkedAt + ttl(result);
      if (end > now) next = Math.min(next, end);
    }
    if (next !== Infinity) expiryTimer = setTimeout(() => {
      for (const [card, item] of cards) {
        if (!fresh(itemKey(item))) {
          paint(card, item);
          onUpdate(item, get(item));
        }
      }
      scheduleExpiry();
    }, Math.max(5, next - now + 1));
  }
  function remember(key2, result) {
    cache.delete(key2);
    cache.set(key2, result);
    if (cache.size > 192) cache.delete(cache.keys().next().value);
  }
  function pump() {
    while (active < 2 && queue.length) {
      const job = queue.shift();
      if (job.generation !== generation || doc.hidden || !job.manual && ![...inView].some((card) => itemKey(cards.get(card)) === job.key)) {
        if (pending.get(job.key) === job) pending.delete(job.key);
        job.finish(UNKNOWN);
        continue;
      }
      active++;
      const timeout = setTimeout(() => job.controller.abort(), 1e4);
      Promise.resolve().then(() => lookup(job.item, job.controller.signal)).catch(() => ({ state: "unknown" })).then((answer) => {
        const current = job.generation === generation && !doc.hidden;
        const result = current ? { ...answer, checkedAt: Date.now() } : UNKNOWN;
        if (current) remember(job.key, result);
        if (pending.get(job.key) === job) pending.delete(job.key);
        if (current) {
          update(job.item);
          scheduleExpiry();
        }
        job.finish(result);
      }).finally(() => {
        clearTimeout(timeout);
        active--;
        pump();
      });
    }
  }
  function check(item, { force = false, visibleOnly = false } = {}) {
    const key2 = itemKey(item);
    if (!key2 || doc.hidden) return Promise.resolve(UNKNOWN);
    const existing = pending.get(key2);
    if (existing) {
      if (!visibleOnly) existing.manual = true;
      return existing.promise;
    }
    if (!force && fresh(key2)) return Promise.resolve(fresh(key2));
    cache.delete(key2);
    let finish;
    const promise = new Promise((resolve) => {
      finish = resolve;
    });
    const job = { item, key: key2, manual: !visibleOnly, controller: new AbortController(), generation, promise, finish };
    pending.set(key2, job);
    queue.push(job);
    update(item);
    pump();
    return promise;
  }
  function checkVisible() {
    if (doc.hidden) return;
    for (const card of [...cards.keys()].filter((n) => inView.has(n)).slice(0, OFFERS_PER_PAGE)) {
      void check(cards.get(card), { visibleOnly: true });
    }
  }
  const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!cards.has(entry.target)) continue;
      if (entry.isIntersecting) inView.add(entry.target);
      else inView.delete(entry.target);
    }
    checkVisible();
  }) : null;
  function setVisible(products, root) {
    observer?.disconnect();
    cards.clear();
    inView.clear();
    const byId = new Map(products.map((p) => [String(p.id), p]));
    for (const card of root?.querySelectorAll("[data-stock-id]") || []) {
      const item = byId.get(card.dataset.stockId);
      if (!item) continue;
      cards.set(card, item);
      if (observer) observer.observe(card);
      else inView.add(card);
      paint(card, item);
    }
    if (!observer) checkVisible();
    scheduleExpiry();
  }
  function forget() {
    generation++;
    clearTimeout(expiryTimer);
    cache.clear();
    for (const job of pending.values()) {
      job.controller.abort();
      job.finish(UNKNOWN);
    }
    pending.clear();
    queue = [];
    for (const [card, item] of cards) {
      paint(card, item);
      onUpdate(item, UNKNOWN);
    }
  }
  function visibility() {
    if (doc.hidden) forget();
    else checkVisible();
  }
  doc.addEventListener("visibilitychange", visibility);
  const pageWindow = doc.defaultView;
  pageWindow?.addEventListener("pagehide", forget);
  pageWindow?.addEventListener("pageshow", checkVisible);
  pageWindow?.addEventListener("offline", forget);
  pageWindow?.addEventListener("online", checkVisible);
  function dispose() {
    observer?.disconnect();
    cards.clear();
    inView.clear();
    forget();
    doc.removeEventListener("visibilitychange", visibility);
    pageWindow?.removeEventListener("pagehide", forget);
    pageWindow?.removeEventListener("pageshow", checkVisible);
    pageWindow?.removeEventListener("offline", forget);
    pageWindow?.removeEventListener("online", checkVisible);
  }
  function recordLivePage(items, checkedAt) {
    for (const item of items) {
      const key2 = itemKey(item);
      if (key2 && !(cache.get(key2)?.checkedAt > checkedAt)) remember(key2, { state: "available", price: item.price, checkedAt });
    }
    scheduleExpiry();
  }
  return { get, check, setVisible, dispose, recordLivePage };
}

// item-icons.js
var library = { "version": "3.2.1.73552", "source": "https://assets-ng.maxroll.gg/d4-tools/game/data.min.json", "cidTypes": { "1889": ["Amulet"], "1891": ["Ring"], "1893": ["Helm"], "1895": ["ChestArmor"], "1897": ["Gloves"], "1899": ["Legs"], "1901": ["Boots"], "1903": ["Sword", "Sword_Phase_Blade"], "1905": ["Axe", "Axe_Berserker_Axe"], "1907": ["Mace"], "1909": ["Scythe"], "1911": ["Sword2H"], "1913": ["Axe2H"], "1915": ["Mace2H"], "1917": ["Scythe2H"], "1919": ["Dagger"], "1921": ["Polearm"], "1923": ["Staff", "StaffSorcerer", "StaffDruid"], "1925": ["Wand"], "1927": ["Focus", "FocusBookOffHand"], "1929": ["Bow"], "1931": ["Crossbow2H"], "1933": ["Shield"], "1935": ["OffHandTotem"], "1945": ["Amulet"], "1947": ["Ring"], "1949": ["Helm"], "1951": ["ChestArmor"], "1953": ["Gloves"], "1955": ["Legs"], "1957": ["Boots"], "1959": ["Sword", "Sword_Phase_Blade"], "1961": ["Axe", "Axe_Berserker_Axe"], "1963": ["Mace"], "1967": ["Sword2H"], "1969": ["Axe2H"], "1971": ["Mace2H"], "1973": ["Scythe2H"], "1975": ["Dagger"], "1977": ["Polearm"], "1979": ["Staff", "StaffSorcerer", "StaffDruid"], "1981": ["Wand"], "1983": ["Focus", "FocusBookOffHand"], "1985": ["Bow"], "1987": ["Crossbow2H"], "1989": ["Shield"], "1991": ["OffHandTotem"], "3941": ["Quarterstaff"], "3943": ["Glaive"], "3945": ["Quarterstaff"], "3947": ["Glaive"], "7269": ["Flail"], "7271": ["Flail"], "8829": ["Amulet"], "8883": ["Ring"], "8885": ["Helm"], "8887": ["ChestArmor"], "8889": ["Gloves"], "8891": ["Legs"], "8893": ["Boots"], "8895": ["Sword", "Sword_Phase_Blade"], "8897": ["Axe", "Axe_Berserker_Axe"], "8899": ["Mace"], "8903": ["Sword2H"], "8905": ["Axe2H"], "8907": ["Mace2H"], "8909": ["Scythe2H"], "8911": ["Dagger"], "8913": ["Polearm"], "8915": ["Staff", "StaffSorcerer", "StaffDruid"], "8917": ["Wand"], "8919": ["Focus", "FocusBookOffHand"], "8921": ["Bow"], "8923": ["Crossbow2H"], "8925": ["Shield"], "8927": ["OffHandTotem"], "8929": ["Quarterstaff"], "8931": ["Glaive"], "8933": ["Flail"] }, "aliases": { "dom treads": "doom treads", "dm treads": "doom treads", "dom armor": "doom armor", "dm armor": "doom armor", "dm cuisses": "doom cuisses", "warlord bots": "warlord boots", "warlord bts": "warlord boots", "shamanistic hop": "shamanistic hoop", "firstborn greatsword": "firstborn great sword", "va ra": "vajra" }, "reviewed": [{ "alias": "AGUAR S EYE", "name": "Jaguar's Eye", "cid": 1889, "candidateKeys": ["Amulet_Legendary_Generic_004"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "AGUAR S GAZE", "name": "Jaguar's Gaze", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_009"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "AGUAR S RAZOR", "name": "Jaguar's Razor", "cid": 1903, "candidateKeys": ["X1_1HSword_Legendary_Rogue_15"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "JAGUAR S RAZR", "name": "Jaguar's Razor", "cid": 1903, "candidateKeys": ["X1_1HSword_Legendary_Rogue_15"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "AMBIYA", "name": "Jambiya", "cid": 1919, "candidateKeys": ["1HDagger_Legendary_Generic_001"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BONEWEAVE ARMR", "name": "Boneweave Armor", "cid": 1895, "candidateKeys": ["Chest_Legendary_Generic_050"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "B A CROSSBOW", "name": "Bo'a Crossbow", "cid": 1931, "candidateKeys": ["X2_2HCrossbow_Legendary_Generic_base10"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "DM CASQUE", "name": "Doom Casque", "cid": 1893, "candidateKeys": ["Helm_Legendary_Generic_051"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "RICHALCUM EFFIGY", "name": "Orichalcum Effigy", "cid": 1927, "candidateKeys": ["X2_1HFocus_Legendary_Generic_base10"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "DM ARMR", "name": "Doom Armor", "cid": 1895, "candidateKeys": ["Chest_Legendary_Generic_051"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "DOM ARMR", "name": "Doom Armor", "cid": 1895, "candidateKeys": ["Chest_Legendary_Generic_051"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "DOOM ARMR", "name": "Doom Armor", "cid": 1895, "candidateKeys": ["Chest_Legendary_Generic_051"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BLIVION", "name": "Oblivion", "cid": 1923, "candidateKeys": ["2HStaff_Legendary_Sorcerer_007"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "OBLIVIN", "name": "Oblivion", "cid": 1923, "candidateKeys": ["2HStaff_Legendary_Sorcerer_007"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BLOD TINGED IVORY", "name": "Blood-tinged Ivory", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_002"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BLODSUCKER", "name": "Bloodsucker", "cid": 1907, "candidateKeys": ["1HMace_Legendary_Generic_006"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "EXCEPTIONAL ARMR", "name": "Exceptional Armor", "cid": 1895, "candidateKeys": ["Chest_Legendary_Generic_Crafted044"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BSIDIAN BLADE", "name": "Obsidian Blade", "cid": 1903, "candidateKeys": ["1HSword_Legendary_Generic_001"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "RUNIC GLVES", "name": "Runic Gloves", "cid": 1897, "candidateKeys": ["Gloves_Legendary_Generic_053"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "ESTUARIAN SYMBL", "name": "Estuarian Symbol", "cid": 1889, "candidateKeys": ["Amulet_Legendary_Generic_027"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "XIPHS", "name": "Xiphos", "cid": 1903, "candidateKeys": ["X2_1HSword_Legendary_Generic_base10"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "IKS HEWER", "name": "Oikos-Hewer", "cid": 1913, "candidateKeys": ["X2_2HAxe_Legendary_Generic_base12"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "IKOS HEWER", "name": "Oikos-Hewer", "cid": 1913, "candidateKeys": ["X2_2HAxe_Legendary_Generic_base12"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "ADORNED IN BLOD", "name": "Adorned-in-blood", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_030"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "DOM CUISSES", "name": "Doom Cuisses", "cid": 1899, "candidateKeys": ["Pants_Legendary_Generic_051"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BO A CROSSBW", "name": "Bo'a Crossbow", "cid": 1931, "candidateKeys": ["X2_2HCrossbow_Legendary_Generic_base10"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BO A CRSSBW", "name": "Bo'a Crossbow", "cid": 1931, "candidateKeys": ["X2_2HCrossbow_Legendary_Generic_base10"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "ELDER SPIRIT CROSSBW", "name": "Elder Spirit Crossbow", "cid": 1931, "candidateKeys": ["X1_2HCrossbow_Legendary_Rogue_13"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "ENLACING LP", "name": "Enlacing Loop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_018"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "ENLACING LOP", "name": "Enlacing Loop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_018"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "ARCHN GREAVES", "name": "Archon Greaves", "cid": 1901, "candidateKeys": ["Boots_Legendary_Generic_056"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SKVOSIAN BUSKIN", "name": "Skovosian Buskin", "cid": 1901, "candidateKeys": ["X2_Boots_Legendary_Generic_base14", "X2_Boots_Legendary_Generic_base16_Warplans"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BLOOD STAUNCH HOP", "name": "Blood-staunch Hoop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_024"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "KIN LRD BAND", "name": "Kin-lord Band", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_029"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "MAMMALBANE BW", "name": "Mammalbane Bow", "cid": 1929, "candidateKeys": ["X1_2HBow_Legendary_Rogue_13", "Merc_Bartering_2HBow_Legendary"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SCRPION", "name": "Scorpion", "cid": 1931, "candidateKeys": ["2HCrossbow_Legendary_Generic_002"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SIEGE BW", "name": "Siege Bow", "cid": 1929, "candidateKeys": ["2HBow_Legendary_Generic_003"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "COILNECK LP", "name": "Coilneck Loop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_023"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "COILNECK LOP", "name": "Coilneck Loop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_023"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "INCHATE BAND", "name": "Inchoate Band", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_007"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "WARLRD GREATHELM", "name": "Warlord Greathelm", "cid": 1893, "candidateKeys": ["Helm_Legendary_Generic_052"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "MONSON LINE", "name": "Monsoon Line", "cid": 1889, "candidateKeys": ["Amulet_Legendary_Generic_028"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "KHAN ALI", "name": "Khanjali", "cid": 1919, "candidateKeys": ["1HDagger_Legendary_Generic_002"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "LENINE LOOP", "name": "Leonine Loop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_012"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "LIN S EYE", "name": "Lion's Eye", "cid": 1889, "candidateKeys": ["Amulet_Legendary_Generic_006"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "CIL", "name": "Coil", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_004"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SOULWATCH HOP", "name": "Soulwatch Hoop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_027"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SOULWATCH HP", "name": "Soulwatch Hoop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_027"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "MASTERCRAFT BW", "name": "Mastercraft Bow", "cid": 1929, "candidateKeys": ["X2_2HBow_Legendary_Generic_base11"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "OOP OF BALEFUL INTENT", "name": "Loop of Baleful Intent", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_013"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "RUNIC RB", "name": "Runic Orb", "cid": 1927, "candidateKeys": ["1HFocus_Legendary_Generic_004"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "PERPLEX RUND", "name": "Perplex Round", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_022"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SPECTACLE S CWL", "name": "Spectacle's Cowl", "cid": 1893, "candidateKeys": ["X2_Helm_Legendary_Generic_base14"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "ARCHON ARMR", "name": "Archon Armor", "cid": 1895, "candidateKeys": ["Chest_Legendary_Generic_056"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "BATTLE BW", "name": "Battle Bow", "cid": 1929, "candidateKeys": ["2HBow_Legendary_Generic_001"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "EXCEPTINAL GLOVES", "name": "Exceptional Gloves", "cid": 1897, "candidateKeys": ["Gloves_Legendary_Generic_Crafted044"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SPIRITOMACHY CRE", "name": "Spiritomachy Core", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_028"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "EXCEPTINAL LEGGINGS", "name": "Exceptional Leggings", "cid": 1899, "candidateKeys": ["Pants_Legendary_Generic_Crafted044"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "ADVENTURER S GLVES", "name": "Adventurer's Gloves", "cid": 1897, "candidateKeys": ["Gloves_Rare_Rogue_028_Crafted_L25", "Gloves_Legendary_Generic_Crafted028", "Gloves_Rare_Druid_028_Crafted_L25", "Gloves_Rare_Sorc_028_Crafted_L25", "Gloves_Rare_Necro_028_Crafted_L25"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SERPENT S BONE BW", "name": "Serpent's Bone Bow", "cid": 1929, "candidateKeys": ["2HBow_Legendary_Generic_005"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "NOBLE CHITN", "name": "Noble Chiton", "cid": 1899, "candidateKeys": ["X2_Pants_Legendary_Generic_base14"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "UNGLE THORN", "name": "Jungle Thorn", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_001"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "LIFEWARD LOP", "name": "Lifeward Loop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_045"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "CRSS AXE", "name": "Cross Axe", "cid": 1931, "candidateKeys": ["2HCrossbow_Legendary_Generic_004"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "SOUTHLAND LOP", "name": "Southland Loop", "cid": 1891, "candidateKeys": ["Ring_Legendary_Generic_005"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }, { "alias": "DEMOTIC LNGBW", "name": "Demotic Longbow", "cid": 1929, "candidateKeys": ["X2_2HBow_Legendary_Generic_base10"], "reason": "Reviewed missing O/J or OCR punctuation in existing title; exact official base name exists. Apply only whole phrase and matching category/type; reject multiple distinct images." }], "entries": [{ "name": "Tuskhelm of Joritz the Mighty", "key": "tuskhelm of joritz the mighty", "type": "Helm", "image": 3033665540, "variants": [null, null, 3033665540, null, null, null, null, null], "snoIds": [1489566], "sourceKeys": ["Helm_Unique_Barb_100"] }, { "name": "Ring of the Sacrilegious Soul", "key": "ring of the sacrilegious soul", "type": "Ring", "image": 3564293650, "variants": [null, null, null, null, 3564293650, null, null, null], "snoIds": [1706660], "sourceKeys": ["Ring_Unique_Necro_101"] }, { "name": "Footfalls of the Waning World", "key": "footfalls of the waning world", "type": "Boots", "image": 1762440728, "variants": [null, null, null, null, null, null, null, 1762440728], "snoIds": [2549170], "sourceKeys": ["Boots_Unique_Warlock_001"] }, { "name": "Esadora's Overflowing Cameo", "key": "esadora s overflowing cameo", "type": "Amulet", "image": 3125733840, "variants": [3125733840, null, null, null, null, null, null, null], "snoIds": [1225300], "sourceKeys": ["Amulet_Unique_Sorc_100"] }, { "name": "Tassets of the Dawning Sky", "key": "tassets of the dawning sky", "type": "Legs", "image": 1987214338, "variants": [1987214338, 2357539577, 2422474371, 1887954998, 3026555556, 2926463770, 1845409547, 4056579320], "snoIds": [1477080], "sourceKeys": ["Pants_Unique_Generic_101"] }, { "name": "March of the Stalwart Soul", "key": "march of the stalwart soul", "type": "Boots", "image": 1432825617, "variants": [null, null, null, null, null, null, 1432825617, null], "snoIds": [2439586], "sourceKeys": ["Boots_Unique_Paladin_001"] }, { "name": "Seal of the Second Trumpet", "key": "seal of the second trumpet", "type": "Ring", "image": 3468537906, "variants": [null, null, null, null, null, null, 3468537906, null], "snoIds": [2479735], "sourceKeys": ["Ring_Unique_Paladin_002"] }, { "name": "Airidah's Inexorable Will", "key": "airidah s inexorable will", "type": "Ring", "image": 4037243005, "variants": [null, 4037243005, null, null, null, null, null, null], "snoIds": [1706651], "sourceKeys": ["Ring_Unique_Druid_100"] }, { "name": "Writhing Band of Trickery", "key": "writhing band of trickery", "type": "Ring", "image": 929013031, "variants": [null, null, null, 929013031, null, null, null, null], "snoIds": [1706658], "sourceKeys": ["Ring_Unique_Rogue_100"] }, { "name": "Mantle of Mountain's Fury", "key": "mantle of mountain s fury", "type": "ChestArmor", "image": 700667026, "variants": [null, null, 700667026, null, null, null, null, null], "snoIds": [2081131], "sourceKeys": ["Chest_Unique_Barb_101"] }, { "name": "Nails of the Gore-Crowned", "key": "nails of the gore crowned", "type": "Helm", "image": 3055106807, "variants": [null, null, null, null, null, null, null, 3055106807], "snoIds": [2549162], "sourceKeys": ["Helm_Unique_Warlock_001"] }, { "name": "Hands of the Worldbreaker", "key": "hands of the worldbreaker", "type": "Gloves", "image": 3012687365, "variants": [null, null, null, null, null, null, null, 3012687365], "snoIds": [2549210], "sourceKeys": ["Gloves_Unique_Warlock_004"] }, { "name": "The Blade of Sight Aflame", "key": "the blade of sight aflame", "type": "Sword", "image": 2397813550, "variants": [null, null, null, null, null, null, null, 2397813550], "snoIds": [2559813], "sourceKeys": ["1HSword_Unique_Warlock_002"] }, { "name": "El'Druin, Sword of Justice", "key": "el druin sword of justice", "type": "Sword", "image": 2397813553, "variants": [2397813553, 2397813553, 2397813553, 2397813553, 2397813553, null, 2397813553, 2397813553], "snoIds": [2603733, 2646273], "sourceKeys": ["1HSword_Unique_Generic_002", "S14_1HSword_Unique_Generic_002"] }, { "name": "Gohr's Devastating Grips", "key": "gohr s devastating grips", "type": "Gloves", "image": 3436104238, "variants": [null, null, 3436104238, null, null, null, null, null], "snoIds": [300735], "sourceKeys": ["Gloves_Unique_Barb_001"] }, { "name": "Banished Lord's Talisman", "key": "banished lord s talisman", "type": "Amulet", "image": 2403703913, "variants": [2403703913, 2403703913, 2403703913, 2403703913, 2403703913, null, null, null], "snoIds": [1561308], "sourceKeys": ["Amulet_Unique_Generic_101"] }, { "name": "Ring of the Midnight Sun", "key": "ring of the midnight sun", "type": "Ring", "image": 1238901858, "variants": [null, null, null, null, null, 1238901858, null, null], "snoIds": [1966461], "sourceKeys": ["Ring_Unique_Spiritborn_006_x1"] }, { "name": "Lotus-Eater Quarterstaff", "key": "lotus eater quarterstaff", "type": "Quarterstaff", "image": 4054921640, "variants": [null, null, null, null, null, 4054921640, null, null], "snoIds": [2356831, 2610702], "sourceKeys": ["X2_2HQuarterstaff_Legendary_Generic_base10", "X2_2HQuarterstaff_Legendary_Generic_base13_Warplans"] }, { "name": "Dark Stalker's Medallion", "key": "dark stalker s medallion", "type": "Amulet", "image": 2403703982, "variants": [null, null, 2403703982, null, null, null, null, null], "snoIds": [2581809], "sourceKeys": ["Amulet_Unique_Barb_103_x2"] }, { "name": "The Open Eye of Gorgorra", "key": "the open eye of gorgorra", "type": "Amulet", "image": 2403703920, "variants": [null, null, 2403703920, null, null, null, null, null], "snoIds": [2581814], "sourceKeys": ["Amulet_Unique_Barb_105_x2"] }, { "name": "Greatstaff of the Crone", "key": "greatstaff of the crone", "type": "Staff", "image": 445847391, "variants": [null, 445847391, null, null, null, null, null, null], "snoIds": [354700], "sourceKeys": ["2HStaff_Unique_Druid_001"] }, { "name": "Raiment of the Infinite", "key": "raiment of the infinite", "type": "ChestArmor", "image": 3864650843, "variants": [3864650843, null, null, null, null, null, null, null], "snoIds": [418017], "sourceKeys": ["Chest_Unique_Sorc_002"] }, { "name": "Ramaladni's Magnum Opus", "key": "ramaladni s magnum opus", "type": "Sword", "image": 2397813492, "variants": [null, null, 2397813492, null, null, null, null, null], "snoIds": [1304456], "sourceKeys": ["1HSword_Unique_Barb_101"] }, { "name": "X'Fal's Corroded Signet", "key": "x fal s corroded signet", "type": "Ring", "image": 3468537876, "variants": [3468537876, 3468537876, 3468537876, 3468537876, 3468537876, 3468537876, null, 3468537876], "snoIds": [1559921], "sourceKeys": ["Ring_Unique_Generic_102"] }, { "name": "Ring of the Midday Hunt", "key": "ring of the midday hunt", "type": "Ring", "image": 3365484379, "variants": [null, null, null, null, null, 3365484379, null, null], "snoIds": [1966459], "sourceKeys": ["Ring_Unique_Spiritborn_005_x1"] }, { "name": "Protection of the Prime", "key": "protection of the prime", "type": "Legs", "image": 541970418, "variants": [null, null, null, null, null, 541970418, null, null], "snoIds": [2020163], "sourceKeys": ["Pants_Unique_Spiritborn_015_x1"] }, { "name": "Cowl of Malefic Torment", "key": "cowl of malefic torment", "type": "Helm", "image": 243620973, "variants": [null, null, null, null, null, null, null, 243620973], "snoIds": [2549212], "sourceKeys": ["Helm_Unique_Warlock_002"] }, { "name": "Vision of the Firestorm", "key": "vision of the firestorm", "type": "Helm", "image": 235533145, "variants": [235533145, null, null, null, null, null, null, null], "snoIds": [2584911], "sourceKeys": ["Helm_Unique_Sorc_102_x2"] }, { "name": "Deathmask of Nirmitruq", "key": "deathmask of nirmitruq", "type": "Helm", "image": 4279695309, "variants": [null, null, null, 4279695309, null, null, null, null], "snoIds": [455405], "sourceKeys": ["Helm_Unique_Rogue_002"] }, { "name": "Ring of Starless Skies", "key": "ring of starless skies", "type": "Ring", "image": 1903997083, "variants": [1903997083, 1903997083, 1903997083, 1903997083, 1903997083, 1903997083, 1903997083, 1903997083], "snoIds": [1306338, 2629581], "sourceKeys": ["Ring_Unique_Generic_101", "S14_Ring_Unique_Generic_104"] }, { "name": "Loop of Baleful Intent", "key": "loop of baleful intent", "type": "Ring", "image": 1903997016, "variants": [1903997016, 1903997016, 1903997016, 1903997016, 1903997016, 1903997016, 1903997016, 1903997016], "snoIds": [1309569], "sourceKeys": ["Ring_Legendary_Generic_013"] }, { "name": "Unsung Ascetic's Wraps", "key": "unsung ascetic s wraps", "type": "Gloves", "image": 3539575476, "variants": [null, 3539575476, null, null, null, null, null, null], "snoIds": [1433955], "sourceKeys": ["Gloves_Unique_Druid_100"] }, { "name": "Paingorger's Gauntlets", "key": "paingorger s gauntlets", "type": "Gloves", "image": 2820920553, "variants": [2820920553, 3191245792, 3256180586, 2721661213, 3860261771, 3760169985, 2679115762, 595318239], "snoIds": [1559325], "sourceKeys": ["Gloves_Unique_Generic_004"] }, { "name": "Ascendant Quarterstaff", "key": "ascendant quarterstaff", "type": "Quarterstaff", "image": 976614258, "variants": [null, null, null, null, null, 976614258, null, null], "snoIds": [1821211], "sourceKeys": ["X1_2HQuarterstaff_Legendary_Spiritborn_09"] }, { "name": "Sunstained\xA0War-Crozier", "key": "sunstained war crozier", "type": "Quarterstaff", "image": 518597482, "variants": [null, null, null, null, null, 518597482, null, null], "snoIds": [2024115], "sourceKeys": ["Quarterstaff_Unique_Spiritborn_001"] }, { "name": "Sanguivor, Blade of Zir", "key": "sanguivor blade of zir", "type": "Sword2H", "image": 2952066857, "variants": [null, null, null, null, 2952066857, null, null, null], "snoIds": [2081159], "sourceKeys": ["2HSword_Unique_Necro_100"] }, { "name": "Bands of Ichorous Rose", "key": "bands of ichorous rose", "type": "Gloves", "image": 1449024279, "variants": [null, null, null, 1449024279, null, null, null, null], "snoIds": [2246455], "sourceKeys": ["Gloves_Unique_Rogue_102"] }, { "name": "South Sea Quarterstaff", "key": "south sea quarterstaff", "type": "Quarterstaff", "image": 4054921642, "variants": [null, null, null, null, null, 4054921642, null, null], "snoIds": [2345668], "sourceKeys": ["X2_2HQuarterstaff_Legendary_Generic_base12"] }, { "name": "Prophetic Quarterstaff", "key": "prophetic quarterstaff", "type": "Quarterstaff", "image": 4054921641, "variants": [null, null, null, null, null, 4054921641, null, null], "snoIds": [2345671], "sourceKeys": ["X2_2HQuarterstaff_Legendary_Generic_base11"] }, { "name": "Ward of the White Dove", "key": "ward of the white dove", "type": "Shield", "image": 3988898302, "variants": [null, null, null, null, null, null, 3988898302, null], "snoIds": [2430686], "sourceKeys": ["1HShield_Unique_Paladin_003"] }, { "name": "Wreath of Auric Laurel", "key": "wreath of auric laurel", "type": "Ring", "image": 2650964171, "variants": [null, null, null, null, null, null, 2650964171, null], "snoIds": [2512051], "sourceKeys": ["Ring_Unique_Paladin_003"] }, { "name": "Anathema of the Primes", "key": "anathema of the primes", "type": "Sword2H", "image": 2952066858, "variants": [null, null, null, null, null, null, null, 2952066858], "snoIds": [2548622], "sourceKeys": ["2HSword_Unique_Warlock_001"] }, { "name": "Thrice-Woven Nightmare", "key": "thrice woven nightmare", "type": "Gloves", "image": 595318239, "variants": [null, null, null, null, null, null, null, 595318239], "snoIds": [2549208], "sourceKeys": ["Gloves_Unique_Warlock_003"] }, { "name": "Sashes of the Wretched", "key": "sashes of the wretched", "type": "Legs", "image": 3567549796, "variants": [null, null, null, null, null, null, null, 3567549796], "snoIds": [2549220], "sourceKeys": ["Pants_Unique_Warlock_002"] }, { "name": "Moloch's Beating Flame", "key": "moloch s beating flame", "type": "Amulet", "image": 1817871739, "variants": [null, null, null, null, null, null, null, 1817871739], "snoIds": [2549226], "sourceKeys": ["Amulet_Unique_Warlock_002"] }, { "name": "Sea Lord's Fine Gloves", "key": "sea lord s fine gloves", "type": "Gloves", "image": 2901584865, "variants": [null, null, null, 2901584865, null, null, null, null], "snoIds": [2580846], "sourceKeys": ["Gloves_Unique_Rogue_002_x2"] }, { "name": "The Butcher's Cleaver", "key": "the butcher s cleaver", "type": "Axe", "image": 35197506, "variants": [null, 35197506, 35197506, null, 35197506, null, 35197506, 35197506], "snoIds": [223287], "sourceKeys": ["1HAxe_Unique_Generic_001"] }, { "name": "Indecipherable Signet", "key": "indecipherable signet", "type": "Ring", "image": 1903996983, "variants": [1903996983, 1903996983, 1903996983, 1903996983, 1903996983, 1903996983, 1903996983, 1903996983], "snoIds": [592388], "sourceKeys": ["Ring_Legendary_Generic_003"] }, { "name": "Staff of Endless Rage", "key": "staff of endless rage", "type": "Staff", "image": 595234013, "variants": [595234013, null, null, null, null, null, null, null], "snoIds": [1063172], "sourceKeys": ["2HStaff_Unique_Sorc_002"] }, { "name": "Melted Heart of Selig", "key": "melted heart of selig", "type": "Amulet", "image": 2403703919, "variants": [2403703919, 2403703919, 2403703919, 2403703919, 2403703919, 2403703919, 2403703919, 2403703919], "snoIds": [1275935, 2646281], "sourceKeys": ["Amulet_Unique_Generic_100", "S14_Amulet_Unique_Generic_100"] }, { "name": "Smashing Quarterstaff", "key": "smashing quarterstaff", "type": "Quarterstaff", "image": 518597451, "variants": [null, null, null, null, null, 518597451, null, null], "snoIds": [1808127], "sourceKeys": ["X1_2HQuarterstaff_Legendary_Spiritborn_001"] }, { "name": "Elder Spirit Crossbow", "key": "elder spirit crossbow", "type": "Crossbow2H", "image": 4079385415, "variants": [null, null, null, 4079385415, null, null, null, null], "snoIds": [1814943], "sourceKeys": ["X1_2HCrossbow_Legendary_Rogue_13"] }, { "name": "Fractured Winterglass", "key": "fractured winterglass", "type": "Amulet", "image": 2403703918, "variants": [2403703918, null, null, null, null, null, null, null], "snoIds": [1862757], "sourceKeys": ["Amulet_Unique_Sorc_101"] }, { "name": "Ring of Writhing Moon", "key": "ring of writhing moon", "type": "Ring", "image": 561861532, "variants": [null, null, null, null, null, 561861532, null, null], "snoIds": [1966411], "sourceKeys": ["Ring_Unique_Spiritborn_002_x1"] }, { "name": "Gospel of the Devotee", "key": "gospel of the devotee", "type": "FocusBookOffHand", "image": 2686474331, "variants": [null, null, null, null, 2686474331, null, null, null], "snoIds": [2363567], "sourceKeys": ["1HFocus_Unique_Necro_100"] }, { "name": "Judicant's Glaivehelm", "key": "judicant s glaivehelm", "type": "Helm", "image": 3095284816, "variants": [null, null, null, null, null, null, 3095284816, null], "snoIds": [2446553], "sourceKeys": ["Helm_Unique_Paladin_002"] }, { "name": "Khamsin Steppewalkers", "key": "khamsin steppewalkers", "type": "Boots", "image": 257793376, "variants": [null, 257793376, null, null, null, null, null, null], "snoIds": [2465761], "sourceKeys": ["Boots_Unique_Druid_101"] }, { "name": "Bindings of Attrition", "key": "bindings of attrition", "type": "Legs", "image": 1459286542, "variants": [null, null, null, null, null, null, null, 1459286542], "snoIds": [2549222], "sourceKeys": ["Pants_Unique_Warlock_003"] }, { "name": "Purified Lightbringer", "key": "purified lightbringer", "type": "Mace2H", "image": 2591328109, "variants": [null, 2591328109, null, null, null, null, null, null], "snoIds": [2574434], "sourceKeys": ["2HMace_Unique_Druid_100_x2"] }, { "name": "Fist of the Iron Rose", "key": "fist of the iron rose", "type": "Gloves", "image": 3081508517, "variants": [null, null, null, 3081508517, null, null, null, null], "snoIds": [2580715], "sourceKeys": ["Gloves_Unique_Rogue_001_x2"] }, { "name": "Nomad's Longing Heart", "key": "nomad s longing heart", "type": "Amulet", "image": 2403703978, "variants": [null, null, 2403703978, null, null, null, null, null], "snoIds": [2581812], "sourceKeys": ["Amulet_Unique_Barb_104_x2"] }, { "name": "Fang of the Vipermagi", "key": "fang of the vipermagi", "type": "Dagger", "image": 2853628648, "variants": [2853628648, null, null, null, null, null, null, null], "snoIds": [2584799], "sourceKeys": ["1HDagger_Unique_Sorc_100_x2"] }, { "name": "Thundergod's Blessing", "key": "thundergod s blessing", "type": "Ring", "image": 3468537908, "variants": [3468537908, 3468537908, null, null, null, 3468537908, null, null], "snoIds": [2584899], "sourceKeys": ["Ring_Unique_Generic_104_x2"] }, { "name": "Cowl of the Nameless", "key": "cowl of the nameless", "type": "Helm", "image": 2499146167, "variants": [null, null, null, 2499146167, null, null, null, null], "snoIds": [494989], "sourceKeys": ["Helm_Unique_Rogue_001"] }, { "name": "Exceptional Leggings", "key": "exceptional leggings", "type": "Legs", "image": 1498184814, "variants": [1498184814, 1868510053, 1933444847, 1398925474, 2537526032, 2437434246, 1356380023, 3567549796], "snoIds": [545573], "sourceKeys": ["Pants_Legendary_Generic_Crafted044"] }, { "name": "Scoundrel's Leathers", "key": "scoundrel s leathers", "type": "ChestArmor", "image": 3945315155, "variants": [null, null, null, 3945315155, null, null, null, null], "snoIds": [1612292], "sourceKeys": ["Chest_Unique_Rogue_100"] }, { "name": "Ring of the Ravenous", "key": "ring of the ravenous", "type": "Ring", "image": 3468537880, "variants": [null, null, 3468537880, null, null, null, null, null], "snoIds": [1712702], "sourceKeys": ["Ring_Unique_Barb_101"] }, { "name": "Focus of the Avenged", "key": "focus of the avenged", "type": "Focus", "image": 650450041, "variants": [650450041, null, null, null, 650450041, null, null, 650450041], "snoIds": [1821146], "sourceKeys": ["X1_1HFocus_Legendary_Sorcerer_16"] }, { "name": "Band of First Breath", "key": "band of first breath", "type": "Ring", "image": 3723615896, "variants": [null, null, null, null, null, 3723615896, null, null], "snoIds": [1966414], "sourceKeys": ["Ring_Unique_Spiritborn_003_x1"] }, { "name": "Peacemonger's Signet", "key": "peacemonger s signet", "type": "Ring", "image": 2674984151, "variants": [null, null, null, null, null, 2674984151, null, null], "snoIds": [1966457], "sourceKeys": ["Ring_Unique_Spiritborn_004_x1"] }, { "name": "Gathlen's Birthright", "key": "gathlen s birthright", "type": "Helm", "image": 2094142433, "variants": [null, 2094142433, null, null, null, null, null, null], "snoIds": [2081129], "sourceKeys": ["Helm_Unique_Druid_102"] }, { "name": "Herald's Morningstar", "key": "herald s morningstar", "type": "Mace", "image": 1012726263, "variants": [null, null, null, null, null, null, 1012726263, null], "snoIds": [2420785], "sourceKeys": ["1HMace_Unique_Paladin_001"] }, { "name": "Gate of the Red Dawn", "key": "gate of the red dawn", "type": "Shield", "image": 3988898300, "variants": [null, null, null, null, null, null, 3988898300, null], "snoIds": [2420940], "sourceKeys": ["1HShield_Unique_Paladin_001"] }, { "name": "Path of the Emissary", "key": "path of the emissary", "type": "Boots", "image": 4202452917, "variants": [null, null, null, null, null, 4202452917, null, null], "snoIds": [2462030], "sourceKeys": ["Boots_Unique_Spiritborn_001"] }, { "name": "Scepter of the Three", "key": "scepter of the three", "type": "Mace2H", "image": 2591328111, "variants": [null, null, null, null, null, null, null, 2591328111], "snoIds": [2548633], "sourceKeys": ["2HMace_Unique_Warlock_001"] }, { "name": "Hellhound's Sabatons", "key": "hellhound s sabatons", "type": "Boots", "image": 1626490101, "variants": [null, null, null, null, null, null, null, 1626490101], "snoIds": [2549200], "sourceKeys": ["Boots_Unique_Warlock_002"] }, { "name": "Bridle of Tor'Baalos", "key": "bridle of tor baalos", "type": "Helm", "image": 2790172319, "variants": [null, null, null, null, null, null, null, 2790172319], "snoIds": [2549218], "sourceKeys": ["Helm_Unique_Warlock_005"] }, { "name": "Greenwalker's Signet", "key": "greenwalker s signet", "type": "Ring", "image": 3468537882, "variants": [null, 3468537882, null, null, null, null, null, null], "snoIds": [2571975], "sourceKeys": ["Ring_Unique_Druid_02_x2"] }, { "name": "Mark of the Old Wolf", "key": "mark of the old wolf", "type": "Ring", "image": 3468537848, "variants": [null, 3468537848, null, null, null, null, null, null], "snoIds": [2573106], "sourceKeys": ["Ring_Unique_Druid_05_x2"] }, { "name": "Emblem of Staalbreak", "key": "emblem of staalbreak", "type": "Amulet", "image": 2403703917, "variants": [null, null, 2403703917, null, null, null, null, null], "snoIds": [2581798], "sourceKeys": ["Amulet_Unique_Barb_102_x2"] }, { "name": "The Relentless Heart", "key": "the relentless heart", "type": "ChestArmor", "image": 2662964751, "variants": [null, null, 2662964751, null, null, null, null, null], "snoIds": [2583609], "sourceKeys": ["Chest_Unique_Barb_102_x2"] }, { "name": "Boneweave Gauntlets", "key": "boneweave gauntlets", "type": "Gloves", "image": 2820920553, "variants": [2820920553, 3191245792, 3256180586, 2721661213, 3860261771, 3760169985, 2679115762, 595318239], "snoIds": [229474], "sourceKeys": ["Gloves_Legendary_Generic_050"] }, { "name": "Sovereign Vambraces", "key": "sovereign vambraces", "type": "Gloves", "image": 1123246035, "variants": [1123246035, 1493571274, 1558506068, 1023986695, 2162587253, 2062495467, 981441244, 3192611017], "snoIds": [444431], "sourceKeys": ["Gloves_Legendary_Generic_055"] }, { "name": "Adventurer's Gloves", "key": "adventurer s gloves", "type": "Gloves", "image": 3646517891, "variants": [3646517891, 4016843130, 4081777924, 3547258551, 390891813, 1831118923, 1668209180, 2125665897], "snoIds": [459487, 459650, 459651, 459652, 495799], "sourceKeys": ["Gloves_Rare_Rogue_028_Crafted_L25", "Gloves_Legendary_Generic_Crafted028", "Gloves_Rare_Druid_028_Crafted_L25", "Gloves_Rare_Sorc_028_Crafted_L25", "Gloves_Rare_Necro_028_Crafted_L25"] }, { "name": "Blood Moon Breeches", "key": "blood moon breeches", "type": "Legs", "image": 969033734, "variants": [null, null, null, null, 969033734, null, null, null], "snoIds": [1217040], "sourceKeys": ["Pants_Unique_Necro_100"] }, { "name": "Gargoyle Greatsword", "key": "gargoyle greatsword", "type": "Sword2H", "image": 2952066821, "variants": [null, null, 2952066821, null, 2952066821, null, 2952066821, 2952066821], "snoIds": [1266966], "sourceKeys": ["2HSword_Legendary_Generic_005"] }, { "name": "Spirit Quarterstaff", "key": "spirit quarterstaff", "type": "Quarterstaff", "image": 518597453, "variants": [null, null, null, null, null, 518597453, null, null], "snoIds": [1814203], "sourceKeys": ["X1_2HQuarterstaff_Legendary_Spiritborn_04"] }, { "name": "Golden Quarterstaff", "key": "golden quarterstaff", "type": "Quarterstaff", "image": 518597455, "variants": [null, null, null, null, null, 518597455, null, null], "snoIds": [1843221], "sourceKeys": ["X1_2HQuarterstaff_Legendary_Spiritborn_06"] }, { "name": "Shroud of Khanduras", "key": "shroud of khanduras", "type": "ChestArmor", "image": 3916253585, "variants": [null, null, null, 3916253585, null, null, null, null], "snoIds": [1934437], "sourceKeys": ["Chest_Unique_Rogue_101"] }, { "name": "Strike of Stormhorn", "key": "strike of stormhorn", "type": "FocusBookOffHand", "image": 1160822940, "variants": [1160822940, null, null, null, null, null, null, null], "snoIds": [2081141], "sourceKeys": ["1HFocus_Unique_Sorc_100"] }, { "name": "Gladiator's Triumph", "key": "gladiator s triumph", "type": "Gloves", "image": 1806057588, "variants": [null, null, null, 1806057588, null, null, null, null], "snoIds": [2185046], "sourceKeys": ["Gloves_Unique_Rogue_98"] }, { "name": "Mace of King Leoric", "key": "mace of king leoric", "type": "Mace", "image": 1012726267, "variants": [null, null, null, null, 1012726267, null, null, null], "snoIds": [2469878], "sourceKeys": ["1HMace_Unique_Necro_100"] }, { "name": "Sanctis of Kethamar", "key": "sanctis of kethamar", "type": "Amulet", "image": 2403703983, "variants": [null, null, null, null, null, null, 2403703983, null], "snoIds": [2475969], "sourceKeys": ["Amulet_Unique_Paladin_002"] }, { "name": "Infernal Homunculus", "key": "infernal homunculus", "type": "Focus", "image": 2228457557, "variants": [null, null, null, null, null, null, null, 2228457557], "snoIds": [2548638], "sourceKeys": ["1HFocus_Unique_Warlock_001"] }, { "name": "Seal of the Ophanim", "key": "seal of the ophanim", "type": "Ring", "image": 2882705664, "variants": [null, null, null, null, null, null, null, 2882705664], "snoIds": [2549147], "sourceKeys": ["Ring_Unique_Warlock_004"] }, { "name": "Fractured Runestone", "key": "fractured runestone", "type": "Ring", "image": 3527117953, "variants": [null, 3527117953, null, null, null, null, null, null], "snoIds": [2572848], "sourceKeys": ["Ring_Unique_Druid_03_x2"] }, { "name": "Accord of the Wilds", "key": "accord of the wilds", "type": "Ring", "image": 1903996985, "variants": [null, 1903996985, null, null, null, null, null, null], "snoIds": [2573042], "sourceKeys": ["Ring_Unique_Druid_04_x2"] }, { "name": "Might of the Ursine", "key": "might of the ursine", "type": "Ring", "image": 1903997050, "variants": [null, 1903997050, null, null, null, null, null, null], "snoIds": [2574426], "sourceKeys": ["Ring_Unique_Druid_07_x2"] }, { "name": "Warlord Leg Plates", "key": "warlord leg plates", "type": "Legs", "image": 3864812508, "variants": [3864812508, 4235137747, 5105245, 3765553168, 609186430, 509094644, 3723007717, 1639210194], "snoIds": [421568], "sourceKeys": ["Pants_Legendary_Generic_052"] }, { "name": "Primal Breastplate", "key": "primal breastplate", "type": "ChestArmor", "image": 1987052673, "variants": [1987052673, 2357377912, 2422312706, 1887793333, 3026393891, 2926302105, 1845247882, 4056417655], "snoIds": [444426], "sourceKeys": ["Chest_Legendary_Generic_054"] }, { "name": "Adventurer's Pants", "key": "adventurer s pants", "type": "Legs", "image": 215518898, "variants": [215518898, 585844137, 650778931, 116259558, 1254860116, 3288955546, 3126045803, 3583502520], "snoIds": [459493, 459598, 459820, 459821, 495787], "sourceKeys": ["Pants_Rare_Rogue_028_Crafted_L25", "Pants_Rare_Generic_028Crafted_L25", "Pants_Rare_Druid_028_Crafted_L25", "Pants_Rare_Sorc_028_Crafted_L25", "Pants_Rare_Necro_028_Crafted_L25"] }, { "name": "Adventurer's Boots", "key": "adventurer s boots", "type": "Boots", "image": 2569426499, "variants": [2569426499, 2939751738, 3004686532, 2470167159, 3608767717, 2969834507, 2806924764, 3264381481], "snoIds": [459869, 459881, 459930, 459936, 495775], "sourceKeys": ["Boots_Rare_Rogue_028_Crafted_L23", "Boots_Rare_Generic_028Crafted_L23", "Boots_Rare_Druid_028_Crafted_L23", "Boots_Rare_Sorc_028_Crafted_L23", "Boots_Rare_Necro_028_Crafted_L23"] }, { "name": "Adventurer's Tunic", "key": "adventurer s tunic", "type": "ChestArmor", "image": 2452802707, "variants": [2452802707, 2823127946, 2888062740, 2353543367, 3492143925, 1144193115, 981283372, 1438740089], "snoIds": [459976, 459980, 459984, 459988, 495805], "sourceKeys": ["Chest_Rare_Rogue_028_Crafted_L23", "Chest_Rare_Generic_Crafted028", "Chest_Rare_Druid_028_Crafted_L23", "Chest_Rare_Sorc_028_Crafted_L23", "Chest_Rare_Necro_028_Crafted_L23"] }, { "name": "Exceptional Gloves", "key": "exceptional gloves", "type": "Gloves", "image": 634216511, "variants": [634216511, 1004541750, 1069476544, 534957171, 1673557729, 1573465943, 492411720, 2703581493], "snoIds": [545572], "sourceKeys": ["Gloves_Legendary_Generic_Crafted044"] }, { "name": "Ghoul King's Blade", "key": "ghoul king s blade", "type": "Sword", "image": 2397813486, "variants": [2397813486, 2397813486, 2397813486, 2397813486, 2397813486, null, 2397813486, 2397813486], "snoIds": [592264], "sourceKeys": ["1HSword_Legendary_Generic_003"] }, { "name": "Crystal Greatsword", "key": "crystal greatsword", "type": "Sword2H", "image": 2952066819, "variants": [null, null, 2952066819, null, 2952066819, null, 2952066819, 2952066819], "snoIds": [592310], "sourceKeys": ["2HSword_Legendary_Generic_003"] }, { "name": "Blood-tinged Ivory", "key": "blood tinged ivory", "type": "Ring", "image": 1903996982, "variants": [1903996982, 1903996982, 1903996982, 1903996982, 1903996982, 1903996982, 1903996982, 1903996982], "snoIds": [592387], "sourceKeys": ["Ring_Legendary_Generic_002"] }, { "name": "Cannibal's Chopper", "key": "cannibal s chopper", "type": "Axe2H", "image": 1644840212, "variants": [null, 1644840212, 1644840212, null, 1644840212, null, 1644840212, 1644840212], "snoIds": [1267110], "sourceKeys": ["2HAxe_Legendary_Generic_005"] }, { "name": "Serpent's Bone Bow", "key": "serpent s bone bow", "type": "Bow", "image": 3931493630, "variants": [null, null, null, 3931493630, null, null, null, null], "snoIds": [1267245], "sourceKeys": ["2HBow_Legendary_Generic_005"] }, { "name": "Lamentation Choker", "key": "lamentation choker", "type": "Amulet", "image": 3125733838, "variants": [3125733838, 3125733838, 3125733838, 3125733838, 3125733838, 3125733838, 3125733838, 3125733838], "snoIds": [1309367], "sourceKeys": ["Amulet_Legendary_Generic_011"] }, { "name": "Deathling's Eyelet", "key": "deathling s eyelet", "type": "Amulet", "image": 3125733873, "variants": [3125733873, 3125733873, 3125733873, 3125733873, 3125733873, 3125733873, 3125733873, 3125733873], "snoIds": [1309405], "sourceKeys": ["Amulet_Legendary_Generic_023"] }, { "name": "Millipedian Circle", "key": "millipedian circle", "type": "Ring", "image": 1903997017, "variants": [1903997017, 1903997017, 1903997017, 1903997017, 1903997017, 1903997017, 1903997017, 1903997017], "snoIds": [1309571], "sourceKeys": ["Ring_Legendary_Generic_014"] }, { "name": "Blood-staunch Hoop", "key": "blood staunch hoop", "type": "Ring", "image": 1903997050, "variants": [1903997050, 1903997050, 1903997050, 1903997050, 1903997050, 1903997050, 1903997050, 1903997050], "snoIds": [1309598], "sourceKeys": ["Ring_Legendary_Generic_024"] }, { "name": "Innervation Circle", "key": "innervation circle", "type": "Ring", "image": 1903997088, "variants": [1903997088, 1903997088, 1903997088, 1903997088, 1903997088, 1903997088, 1903997088, 1903997088], "snoIds": [1311636], "sourceKeys": ["Ring_Legendary_Generic_039"] }, { "name": "Sepulcher Executor", "key": "sepulcher executor", "type": "Sword2H", "image": 2952066855, "variants": [null, null, 2952066855, null, 2952066855, null, 2952066855, 2952066855], "snoIds": [1686516], "sourceKeys": ["X1_2HSword_Legendary_Necro_16"] }, { "name": "Woven Quarterstaff", "key": "woven quarterstaff", "type": "Quarterstaff", "image": 518597454, "variants": [null, null, null, null, null, 518597454, null, null], "snoIds": [1814724], "sourceKeys": ["X1_2HQuarterstaff_Legendary_Spiritborn_05"] }, { "name": "Fancy Quarterstaff", "key": "fancy quarterstaff", "type": "Quarterstaff", "image": 518597452, "variants": [null, null, null, null, null, 518597452, null, null], "snoIds": [1821898], "sourceKeys": ["X1_2HQuarterstaff_Legendary_Spiritborn_03"] }, { "name": "Shard of Verathiel", "key": "shard of verathiel", "type": "Sword", "image": 2397813522, "variants": [2397813522, 2397813522, 2397813522, 2397813522, 2397813522, null, 2397813522, 2397813522], "snoIds": [1944491], "sourceKeys": ["S05_BSK_1HSword_Unique_Generic_001"] }, { "name": "Scorn of the Earth", "key": "scorn of the earth", "type": "Boots", "image": 1965007443, "variants": [null, null, null, null, null, 1965007443, null, null], "snoIds": [1968318], "sourceKeys": ["Boots_Unique_Spiritborn_008_x1"] }, { "name": "Harmony of Ebewaka", "key": "harmony of ebewaka", "type": "Helm", "image": 2139614930, "variants": [null, null, null, null, null, 2139614930, null, null], "snoIds": [1987546], "sourceKeys": ["Helm_Unique_Spiritborn_009_x1"] }, { "name": "Balazan's Maxtlatl", "key": "balazan s maxtlatl", "type": "Legs", "image": 2779415892, "variants": [null, null, null, null, null, 2779415892, null, null], "snoIds": [2242307], "sourceKeys": ["Pants_Unique_Spiritborn_100"] }, { "name": "Noblewoman's Dowel", "key": "noblewoman s dowel", "type": "Wand", "image": 1507531495, "variants": [1507531495, null, null, null, 1507531495, null, null, null], "snoIds": [2346749, 2610688], "sourceKeys": ["X2_1HWand_Legendary_Generic_base12", "X2_1HWand_Legendary_Generic_base13_Warplans"] }, { "name": "Goat-Footed Dagger", "key": "goat footed dagger", "type": "Dagger", "image": 2094985478, "variants": [2094985478, 2094985478, null, 2094985478, 2094985478, null, null, 2094985478], "snoIds": [2353082], "sourceKeys": ["X2_1HDagger_Legendary_Generic_base11"] }, { "name": "Ironfeather Glaive", "key": "ironfeather glaive", "type": "Glaive", "image": 1819698120, "variants": [null, null, null, null, null, 1819698120, null, null], "snoIds": [2356236], "sourceKeys": ["X2_2HGlaive_Legendary_Generic_base10"] }, { "name": "Chainscourged Mail", "key": "chainscourged mail", "type": "Legs", "image": 3840023153, "variants": [null, null, 3840023153, null, null, null, null, null], "snoIds": [2478941], "sourceKeys": ["Pants_Unique_Barb_101"] }, { "name": "Mantle of the Grey", "key": "mantle of the grey", "type": "ChestArmor", "image": 4091840161, "variants": [null, null, null, null, null, null, 4091840161, null], "snoIds": [2479144], "sourceKeys": ["Chest_Unique_Paladin_001"] }, { "name": "Judgment of Auriel", "key": "judgment of auriel", "type": "Amulet", "image": 1586130241, "variants": [null, null, null, null, null, null, 1586130241, null], "snoIds": [2510762], "sourceKeys": ["Amulet_Unique_Paladin_003"] }, { "name": "The Eightfold Idol", "key": "the eightfold idol", "type": "Ring", "image": 2882705667, "variants": [null, null, null, null, null, null, null, 2882705667], "snoIds": [2549155], "sourceKeys": ["Ring_Unique_Warlock_007"] }, { "name": "Fleshwrit Carapace", "key": "fleshwrit carapace", "type": "ChestArmor", "image": 4051662152, "variants": [null, null, null, null, null, null, null, 4051662152], "snoIds": [2549164], "sourceKeys": ["Chest_Unique_Warlock_001"] }, { "name": "Gauntlets of Sheol", "key": "gauntlets of sheol", "type": "Gloves", "image": 1794839361, "variants": [null, null, null, null, null, null, null, 1794839361], "snoIds": [2549166], "sourceKeys": ["Gloves_Unique_Warlock_001"] }, { "name": "Hand of Apotheosis", "key": "hand of apotheosis", "type": "Gloves", "image": 2703581493, "variants": [null, null, null, null, null, null, null, 2703581493], "snoIds": [2549205], "sourceKeys": ["Gloves_Unique_Warlock_002"] }, { "name": "Greenwalker's Oath", "key": "greenwalker s oath", "type": "Boots", "image": 2495238850, "variants": [null, 2495238850, null, null, null, null, null, null], "snoIds": [2570935], "sourceKeys": ["Boots_Unique_Druid_01_x2"] }, { "name": "Etna's Lost Dagger", "key": "etna s lost dagger", "type": "Dagger", "image": 2853628615, "variants": [null, null, null, 2853628615, null, null, null, null], "snoIds": [2580865], "sourceKeys": ["1HDagger_Unique_Rogue_003_x2"] }, { "name": "Might of Qual-Kehk", "key": "might of qual kehk", "type": "Gloves", "image": 1541211176, "variants": [null, null, 1541211176, null, null, null, null, null], "snoIds": [2583613], "sourceKeys": ["Gloves_Unique_Barb_102_x2"] }, { "name": "Shanar's Resonance", "key": "shanar s resonance", "type": "FocusBookOffHand", "image": 3014663072, "variants": [3014663072, null, null, null, null, null, null, null], "snoIds": [2584868], "sourceKeys": ["1HFocus_Unique_Sorc_102_x2"] }, { "name": "Signet of Pelghain", "key": "signet of pelghain", "type": "Ring", "image": 3468537915, "variants": [3468537915, 3468537915, 3468537915, 3468537915, 3468537915, 3468537915, 3468537915, 3468537915], "snoIds": [2586358], "sourceKeys": ["Ring_Unique_Generic_105_x2"] }, { "name": "Raiment of the Sea", "key": "raiment of the sea", "type": "ChestArmor", "image": 3864650843, "variants": [3864650843, null, null, null, null, null, null, null], "snoIds": [2587855], "sourceKeys": ["Chest_Unique_Sorc_100_x2"] }, { "name": "Fields of Crimson", "key": "fields of crimson", "type": "Sword2H", "image": 2952066818, "variants": [null, null, 2952066818, null, null, null, null, null], "snoIds": [291609], "sourceKeys": ["2HSword_Unique_Barb_002"] }, { "name": "Warlord Gauntlets", "key": "warlord gauntlets", "type": "Gloves", "image": 3000844205, "variants": [3000844205, 3371169444, 3436104238, 2901584865, 4040185423, 3940093637, 2859039414, 775241891], "snoIds": [421532], "sourceKeys": ["Gloves_Legendary_Generic_052"] }, { "name": "Warlord Greathelm", "key": "warlord greathelm", "type": "Helm", "image": 540883685, "variants": [540883685, 911208924, 976143718, 441624345, 1580224903, 1480133117, 399078894, 2610248667], "snoIds": [421533], "sourceKeys": ["Helm_Legendary_Generic_052"] }, { "name": "Sovereign Greaves", "key": "sovereign greaves", "type": "Boots", "image": 46154643, "variants": [46154643, 416479882, 481414676, 4241862599, 1085495861, 985404075, 4199317148, 2115519625], "snoIds": [444435], "sourceKeys": ["Boots_Legendary_Generic_055"] }, { "name": "Sovereign Tassets", "key": "sovereign tassets", "type": "Legs", "image": 1987214338, "variants": [1987214338, 2357539577, 2422474371, 1887954998, 3026555556, 2926463770, 1845409547, 4056579320], "snoIds": [444458], "sourceKeys": ["Pants_Legendary_Generic_055"] }, { "name": "Adventurer's Helm", "key": "adventurer s helm", "type": "Helm", "image": 1186557371, "variants": [1186557371, 1556882610, 1621817404, 1087298031, 2225898589, 4099284099, 3936374356, 98863777], "snoIds": [459870, 459884, 459931, 459937, 495793], "sourceKeys": ["Helm_Rare_Rogue_028_Crafted_L27", "Helm_Rare_Generic_028Crafted_L27", "Helm_Rare_Druid_028_Crafted_L27", "Helm_Rare_Sorc_028_Crafted_L27", "Helm_Rare_Necro_028_Crafted_L27"] }, { "name": "Asheara's Khanjar", "key": "asheara s khanjar", "type": "Dagger", "image": 2853628590, "variants": [null, null, null, 2853628590, null, null, null, null], "snoIds": [469648], "sourceKeys": ["1HDagger_Unique_Rogue_002"] }, { "name": "Exceptional Boots", "key": "exceptional boots", "type": "Boots", "image": 3852092415, "variants": [3852092415, 4222417654, 4287352448, 3752833075, 596466337, 496374551, 3710287624, 1626490101], "snoIds": [545569], "sourceKeys": ["Boots_Legendary_Generic_Crafted044"] }, { "name": "Exceptional Armor", "key": "exceptional armor", "type": "ChestArmor", "image": 3735468623, "variants": [3735468623, 4105793862, 4170728656, 3636209283, 479842545, 379750759, 3593663832, 1509866309], "snoIds": [545570], "sourceKeys": ["Chest_Legendary_Generic_Crafted044"] }, { "name": "Primordial Fetish", "key": "primordial fetish", "type": "OffHandTotem", "image": 3003435007, "variants": [null, 3003435007, null, null, null, null, null, null], "snoIds": [592265], "sourceKeys": ["1HTotem_Legendary_Druid_002"] }, { "name": "Storm's Companion", "key": "storm s companion", "type": "Legs", "image": 1997692273, "variants": [null, 1997692273, null, null, null, null, null, null], "snoIds": [880590], "sourceKeys": ["Pants_Unique_Druid_001"] }, { "name": "Rage of Harrogath", "key": "rage of harrogath", "type": "ChestArmor", "image": 2242389054, "variants": [null, null, 2242389054, null, null, null, null, null], "snoIds": [1304378], "sourceKeys": ["Chest_Unique_Barb_100"] }, { "name": "Staff of Lam Esen", "key": "staff of lam esen", "type": "Staff", "image": 595234045, "variants": [595234045, null, null, null, null, null, null, null], "snoIds": [1306311], "sourceKeys": ["2HStaff_Unique_Sorc_100"] }, { "name": "Worshipper's Ring", "key": "worshipper s ring", "type": "Ring", "image": 1903997020, "variants": [1903997020, 1903997020, 1903997020, 1903997020, 1903997020, 1903997020, 1903997020, 1903997020], "snoIds": [1309584], "sourceKeys": ["Ring_Legendary_Generic_017"] }, { "name": "Intertwined Thorn", "key": "intertwined thorn", "type": "Ring", "image": 1903997022, "variants": [1903997022, 1903997022, 1903997022, 1903997022, 1903997022, 1903997022, 1903997022, 1903997022], "snoIds": [1309588], "sourceKeys": ["Ring_Legendary_Generic_019"] }, { "name": "Nightborne Signet", "key": "nightborne signet", "type": "Ring", "image": 1903997047, "variants": [1903997047, 1903997047, 1903997047, 1903997047, 1903997047, 1903997047, 1903997047, 1903997047], "snoIds": [1309592], "sourceKeys": ["Ring_Legendary_Generic_021"] }, { "name": "Spiritomachy Core", "key": "spiritomachy core", "type": "Ring", "image": 1903997054, "variants": [1903997054, 1903997054, 1903997054, 1903997054, 1903997054, 1903997054, 1903997054, 1903997054], "snoIds": [1311607], "sourceKeys": ["Ring_Legendary_Generic_028"] }, { "name": "Ring of Red Furor", "key": "ring of red furor", "type": "Ring", "image": 1302303719, "variants": [null, null, 1302303719, null, null, null, null, null], "snoIds": [1706602], "sourceKeys": ["Ring_Unique_Barb_100"] }, { "name": "Forestgem Halberd", "key": "forestgem halberd", "type": "Staff", "image": 595234051, "variants": [595234051, null, null, null, null, null, null, null], "snoIds": [1754039, 2132282], "sourceKeys": ["X1_2HStaff_Legendary_Sorcerer_16", "Merc_Bartering_2HStaff_Legendary_Sorc"] }, { "name": "Pitfighter's Gull", "key": "pitfighter s gull", "type": "Ring", "image": 3468537848, "variants": [null, null, null, 3468537848, null, null, null, null], "snoIds": [1758459], "sourceKeys": ["x1_Ring_Unique_Rogue_128"] }, { "name": "Sharpened Polearm", "key": "sharpened polearm", "type": "Polearm", "image": 3423790471, "variants": [null, 3423790471, 3423790471, null, null, 3423790471, null, null], "snoIds": [1814583], "sourceKeys": ["X1_2HPolearm_Legendary_Spiritborn_06"] }, { "name": "Feathered Polearm", "key": "feathered polearm", "type": "Polearm", "image": 3423790474, "variants": [null, 3423790474, 3423790474, null, null, 3423790474, null, null], "snoIds": [1837329], "sourceKeys": ["X1_2HPolearm_Legendary_Spiritborn_09"] }, { "name": "Saboteur's Signet", "key": "saboteur s signet", "type": "Ring", "image": 3468537877, "variants": [null, null, null, 3468537877, null, null, null, null], "snoIds": [1903128], "sourceKeys": ["Ring_Unique_Rogue_102"] }, { "name": "Locran's Talisman", "key": "locran s talisman", "type": "Amulet", "image": 3158687767, "variants": [3158687767, 3158687767, 3158687767, 3158687767, 3158687767, 3158687767, 3158687767, 3158687767], "snoIds": [1944508], "sourceKeys": ["S05_BSK_Amulet_Unique_Generic_001"] }, { "name": "Heir of Perdition", "key": "heir of perdition", "type": "Helm", "image": 3534216513, "variants": [3534216513, 3534216513, 3534216513, 3534216513, 3534216513, 3534216513, 3534216513, 3534216513], "snoIds": [2059799, 2646293], "sourceKeys": ["Helm_Unique_Generic_004", "S14_Helm_Unique_Generic_004"] }, { "name": "Bane of\xA0Ahjad-Den", "key": "bane of ahjad den", "type": "Gloves", "image": 3576379010, "variants": [null, null, 3576379010, null, null, null, null, null], "snoIds": [2081122], "sourceKeys": ["Gloves_Unique_Barb_101"] }, { "name": "Assassin's Stride", "key": "assassin s stride", "type": "Boots", "image": 1583765741, "variants": [null, null, null, 1583765741, null, null, null, null], "snoIds": [2081162], "sourceKeys": ["Boots_Unique_Rogue_101"] }, { "name": "Orichalcum Effigy", "key": "orichalcum effigy", "type": "Focus", "image": 1927831185, "variants": [1927831185, null, null, null, 1927831185, null, null, 1927831185], "snoIds": [2324771], "sourceKeys": ["X2_1HFocus_Legendary_Generic_base10"] }, { "name": "Seahag's Reproach", "key": "seahag s reproach", "type": "Focus", "image": 1927831187, "variants": [1927831187, null, null, null, 1927831187, null, null, 1927831187], "snoIds": [2356945, 2610676], "sourceKeys": ["X2_1HFocus_Legendary_Generic_base12", "X2_1HFocus_Legendary_Generic_base13_Warplans"] }, { "name": "Thalassic Cuirass", "key": "thalassic cuirass", "type": "ChestArmor", "image": 3280634965, "variants": [3280634965, 3650960204, 3715894998, 3181375625, 25008887, 4219884397, 3138830174, 1055032651], "snoIds": [2360471], "sourceKeys": ["X2_Chest_Legendary_Generic_base14"] }, { "name": "Kilt of\xA0Blackwing", "key": "kilt of blackwing", "type": "Legs", "image": 2331951361, "variants": [null, 2331951361, null, null, null, null, null, null], "snoIds": [2363617], "sourceKeys": ["Pants_Unique_Druid_002"] }, { "name": "Herald of Zakarum", "key": "herald of zakarum", "type": "Shield", "image": 3988898301, "variants": [null, null, null, null, null, null, 3988898301, null], "snoIds": [2472779], "sourceKeys": ["1HShield_Unique_Paladin_004"] }, { "name": "Spine of Tathamet", "key": "spine of tathamet", "type": "Mace", "image": 1012726264, "variants": [null, null, null, null, null, null, null, 1012726264], "snoIds": [2548631], "sourceKeys": ["1HMace_Unique_Warlock_001"] }, { "name": "Scourge of Duriel", "key": "scourge of duriel", "type": "Flail", "image": 1245922661, "variants": [null, null, null, null, null, null, null, 1245922661], "snoIds": [2548640], "sourceKeys": ["1HFlail_Unique_Warlock_001"] }, { "name": "Athame of the Eye", "key": "athame of the eye", "type": "Dagger", "image": 2853628623, "variants": [2853628623, 2853628623, null, 2853628623, 2853628623, null, null, 2853628623], "snoIds": [2552112], "sourceKeys": ["X2_1HDagger_Legendary_Generic_uniq18"] }, { "name": "Ifeh's Dire Totem", "key": "ifeh s dire totem", "type": "OffHandTotem", "image": 2303637104, "variants": [null, 2303637104, null, null, null, null, null, null], "snoIds": [2571318], "sourceKeys": ["1HTotem_Unique_Druid_01_x2"] }, { "name": "Fury of the Wilds", "key": "fury of the wilds", "type": "Ring", "image": 1903997022, "variants": [null, 1903997022, null, null, null, null, null, null], "snoIds": [2574414], "sourceKeys": ["Ring_Unique_Druid_06_x2"] }, { "name": "Drognan's Anguish", "key": "drognan s anguish", "type": "Ring", "image": 3468537910, "variants": [3468537910, null, null, null, null, null, null, null], "snoIds": [2586422], "sourceKeys": ["Ring_Unique_Sorc_104_x2"] }, { "name": "Penitent Greaves", "key": "penitent greaves", "type": "Boots", "image": 1923752813, "variants": [1923752813, 2294078052, 2359012846, 1824493473, 2963094031, 2863002245, 1781948022, 3993117795], "snoIds": [208264], "sourceKeys": ["Boots_Unique_Generic_001"] }, { "name": "Boneweave Treads", "key": "boneweave treads", "type": "Boots", "image": 1743829161, "variants": [1743829161, 2114154400, 2179089194, 1644569821, 2783170379, 2683078593, 1602024370, 3813194143], "snoIds": [229473], "sourceKeys": ["Boots_Legendary_Generic_050"] }, { "name": "Boneweave Faulds", "key": "boneweave faulds", "type": "Legs", "image": 3684888856, "variants": [3684888856, 4055214095, 4120148889, 3585629516, 429262778, 329170992, 3543084065, 1459286542], "snoIds": [240222], "sourceKeys": ["Pants_Legendary_Generic_050"] }, { "name": "Primal Gauntlets", "key": "primal gauntlets", "type": "Gloves", "image": 3180767857, "variants": [3180767857, 3551093096, 3616027890, 3081508517, 4220109075, 4120017289, 3038963066, 955165543], "snoIds": [444430], "sourceKeys": ["Gloves_Legendary_Generic_054"] }, { "name": "Archon Gauntlets", "key": "archon gauntlets", "type": "Gloves", "image": 3360691509, "variants": [3360691509, 3731016748, 3795951542, 3261432169, 105065431, 4973645, 3218886718, 1135089195], "snoIds": [444432], "sourceKeys": ["Gloves_Legendary_Generic_056"] }, { "name": "Eyes in the Dark", "key": "eyes in the dark", "type": "Legs", "image": 1708031346, "variants": [null, null, null, 1708031346, null, null, null, null], "snoIds": [470539], "sourceKeys": ["Pants_Unique_Rogue_004"] }, { "name": "Exceptional Helm", "key": "exceptional helm", "type": "Helm", "image": 2469223287, "variants": [2469223287, 2839548526, 2904483320, 2369963947, 3508564505, 3408472719, 2327418496, 243620973], "snoIds": [545571], "sourceKeys": ["Helm_Legendary_Generic_Crafted044"] }, { "name": "Cryptic Partizan", "key": "cryptic partizan", "type": "Polearm", "image": 3423790467, "variants": [null, 3423790467, 3423790467, null, null, 3423790467, null, null], "snoIds": [592303], "sourceKeys": ["2HPolearm_Legendary_Generic_002"] }, { "name": "Mother's Embrace", "key": "mother s embrace", "type": "Ring", "image": 3468537878, "variants": [3468537878, 3468537878, 3468537878, 3468537878, 3468537878, 3468537878, 3468537878, 3468537878], "snoIds": [1215134], "sourceKeys": ["Ring_Unique_Generic_100"] }, { "name": "Bloodless Scream", "key": "bloodless scream", "type": "Scythe2H", "image": 3890975619, "variants": [null, null, null, null, 3890975619, null, null, null], "snoIds": [1220208], "sourceKeys": ["2HScythe_Unique_Necro_100"] }, { "name": "Deathless Visage", "key": "deathless visage", "type": "Helm", "image": 1940072207, "variants": [null, null, null, null, 1940072207, null, null, null], "snoIds": [1234671], "sourceKeys": ["Helm_Unique_Necro_100"] }, { "name": "Bonescale Shield", "key": "bonescale shield", "type": "Shield", "image": 3988898265, "variants": [null, null, null, null, 3988898265, null, 3988898265, null], "snoIds": [1266855], "sourceKeys": ["1HShield_Legendary_Generic_004"] }, { "name": "Buriza-Do Kyanon", "key": "buriza do kyanon", "type": "Crossbow2H", "image": 4079385386, "variants": [null, null, null, 4079385386, null, null, null, null], "snoIds": [1267261], "sourceKeys": ["2HCrossbow_Legendary_Generic_007"] }, { "name": "Serrated  Cleaver", "key": "serrated cleaver", "type": "Axe2H", "image": 1644840211, "variants": [null, 1644840211, 1644840211, null, 1644840211, null, 1644840211, 1644840211], "snoIds": [1305064], "sourceKeys": ["2HAxe_Legendary_Generic_004"] }, { "name": "Unbending Choker", "key": "unbending choker", "type": "Amulet", "image": 3125733842, "variants": [3125733842, 3125733842, 3125733842, 3125733842, 3125733842, 3125733842, 3125733842, 3125733842], "snoIds": [1309386], "sourceKeys": ["Amulet_Legendary_Generic_015"] }, { "name": "Contracurse Ward", "key": "contracurse ward", "type": "Amulet", "image": 3125733846, "variants": [3125733846, 3125733846, 3125733846, 3125733846, 3125733846, 3125733846, 3125733846, 3125733846], "snoIds": [1309396], "sourceKeys": ["Amulet_Legendary_Generic_019"] }, { "name": "Pentaforged Seal", "key": "pentaforged seal", "type": "Amulet", "image": 3125733870, "variants": [3125733870, 3125733870, 3125733870, 3125733870, 3125733870, 3125733870, 3125733870, 3125733870], "snoIds": [1309399], "sourceKeys": ["Amulet_Legendary_Generic_020"] }, { "name": "Ur-Predator Ward", "key": "ur predator ward", "type": "Amulet", "image": 3125733874, "variants": [3125733874, 3125733874, 3125733874, 3125733874, 3125733874, 3125733874, 3125733874, 3125733874], "snoIds": [1309407], "sourceKeys": ["Amulet_Legendary_Generic_024"] }, { "name": "Estuarian Symbol", "key": "estuarian symbol", "type": "Amulet", "image": 3125733877, "variants": [3125733877, 3125733877, 3125733877, 3125733877, 3125733877, 3125733877, 3125733877, 3125733877], "snoIds": [1309413], "sourceKeys": ["Amulet_Legendary_Generic_027"] }, { "name": "Serpent's Tongue", "key": "serpent s tongue", "type": "Ring", "image": 1903997014, "variants": [1903997014, 1903997014, 1903997014, 1903997014, 1903997014, 1903997014, 1903997014, 1903997014], "snoIds": [1309565], "sourceKeys": ["Ring_Legendary_Generic_011"] }, { "name": "Adorned-in-blood", "key": "adorned in blood", "type": "Ring", "image": 1903997079, "variants": [1903997079, 1903997079, 1903997079, 1903997079, 1903997079, 1903997079, 1903997079, 1903997079], "snoIds": [1311613], "sourceKeys": ["Ring_Legendary_Generic_030"] }, { "name": "Shamanistic Hoop", "key": "shamanistic hoop", "type": "Ring", "image": 1903997082, "variants": [1903997082, 1903997082, 1903997082, 1903997082, 1903997082, 1903997082, 1903997082, 1903997082], "snoIds": [1311622], "sourceKeys": ["Ring_Legendary_Generic_033"] }, { "name": "Starfall Coronet", "key": "starfall coronet", "type": "Helm", "image": 2778329159, "variants": [2778329159, null, null, null, null, null, null, null], "snoIds": [1713218], "sourceKeys": ["Helm_Unique_Sorc_100"] }, { "name": "Devil Tooth\xA0Wand", "key": "devil tooth wand", "type": "Wand", "image": 2266174636, "variants": [2266174636, null, null, null, 2266174636, null, null, null], "snoIds": [1784159], "sourceKeys": ["X1_1HWand_Legendary_Sorcerer_15"] }, { "name": "Charming Polearm", "key": "charming polearm", "type": "Polearm", "image": 3423790498, "variants": [null, 3423790498, 3423790498, null, null, 3423790498, null, null], "snoIds": [1815314], "sourceKeys": ["X1_2HPolearm_Legendary_Spiritborn_10"] }, { "name": "Arreat's Bearing", "key": "arreat s bearing", "type": "Legs", "image": 3825087193, "variants": [null, null, 3825087193, null, null, null, null, null], "snoIds": [1901740], "sourceKeys": ["Pants_Unique_Barb_100"] }, { "name": "Wildheart Hunger", "key": "wildheart hunger", "type": "Boots", "image": 2294078052, "variants": [null, 2294078052, null, null, null, null, null, null], "snoIds": [1902139], "sourceKeys": ["Boots_Unique_Druid_100"] }, { "name": "Scoundrel's Kiss", "key": "scoundrel s kiss", "type": "Ring", "image": 3468537875, "variants": [null, null, null, 3468537875, null, null, null, null], "snoIds": [1902313], "sourceKeys": ["Ring_Unique_Rogue_101"] }, { "name": "Path of Trag'Oul", "key": "path of trag oul", "type": "Boots", "image": 2501302948, "variants": [null, null, null, null, 2501302948, null, null, null], "snoIds": [1934441], "sourceKeys": ["Boots_Unique_Necro_101"] }, { "name": "Loyalty's Mantle", "key": "loyalty s mantle", "type": "Helm", "image": 3408472719, "variants": [null, null, null, null, null, 3408472719, null, null], "snoIds": [1990382], "sourceKeys": ["Helm_Unique_Spiritborn_011_x1"] }, { "name": "Stone of Vehemen", "key": "stone of vehemen", "type": "OffHandTotem", "image": 2776908128, "variants": [null, 2776908128, null, null, null, null, null, null], "snoIds": [2043555], "sourceKeys": ["Totem_Unique_Druid_101_x1"] }, { "name": "Malefic Crescent", "key": "malefic crescent", "type": "Amulet", "image": 2403703949, "variants": [null, 2403703949, null, null, null, null, null, null], "snoIds": [2081135], "sourceKeys": ["Amulet_Unique_Druid_101"] }, { "name": "Kessime's Legacy", "key": "kessime s legacy", "type": "Legs", "image": 2785721379, "variants": [null, null, null, null, 2785721379, null, null, null], "snoIds": [2081153], "sourceKeys": ["Pants_Unique_Necro_101"] }, { "name": "Sunbird's Gorget", "key": "sunbird s gorget", "type": "Amulet", "image": 2403703953, "variants": [null, null, null, null, null, 2403703953, null, null], "snoIds": [2081193], "sourceKeys": ["Amulet_Unique_Spiritborn_100"] }, { "name": "Malachite Dagger", "key": "malachite dagger", "type": "Dagger", "image": 2094985477, "variants": [2094985477, 2094985477, null, 2094985477, 2094985477, null, null, 2094985477], "snoIds": [2264549], "sourceKeys": ["X2_1HDagger_Legendary_Generic_base10"] }, { "name": "Ceremonial Kopis", "key": "ceremonial kopis", "type": "Dagger", "image": 2094985479, "variants": [2094985479, 2094985479, null, 2094985479, 2094985479, null, null, 2094985479], "snoIds": [2349499], "sourceKeys": ["X2_1HDagger_Legendary_Generic_base12"] }, { "name": "Timeworn Conduit", "key": "timeworn conduit", "type": "Focus", "image": 1927831186, "variants": [1927831186, null, null, null, 1927831186, null, null, 1927831186], "snoIds": [2354368], "sourceKeys": ["X2_1HFocus_Legendary_Generic_base11"] }, { "name": "Skovosian Buskin", "key": "skovosian buskin", "type": "Boots", "image": 3397258757, "variants": [3397258757, 3767583996, 3832518790, 3297999417, 141632679, 41540893, 3255453966, 1171656443], "snoIds": [2360469, 2610712], "sourceKeys": ["X2_Boots_Legendary_Generic_base14", "X2_Boots_Legendary_Generic_base16_Warplans"] }, { "name": "Spectacle's Cowl", "key": "spectacle s cowl", "type": "Helm", "image": 2014389629, "variants": [2014389629, 2384714868, 2449649662, 1915130289, 3053730847, 2953639061, 1872584838, 4083754611], "snoIds": [2360475], "sourceKeys": ["X2_Helm_Legendary_Generic_base14"] }, { "name": "Ouruboric Spatha", "key": "ouruboric spatha", "type": "Sword", "image": 1639170379, "variants": [1639170379, 1639170379, 1639170379, 1639170379, 1639170379, null, 1639170379, 1639170379], "snoIds": [2361978], "sourceKeys": ["X2_1HSword_Legendary_Generic_base11"] }, { "name": "Sabre of Tsasgal", "key": "sabre of tsasgal", "type": "Sword", "image": 2397813556, "variants": [null, null, 2397813556, null, null, null, null, null], "snoIds": [2363572], "sourceKeys": ["1HSword_Unique_Barb_103"] }, { "name": "Galvanic\xA0Azurite", "key": "galvanic azurite", "type": "Ring", "image": 3468537847, "variants": [3468537847, null, null, null, null, null, null, null], "snoIds": [2363629], "sourceKeys": ["Ring_Unique_Sorc_102"] }, { "name": "Cathedral's Song", "key": "cathedral s song", "type": "Shield", "image": 3988898299, "variants": [null, null, null, null, null, null, 3988898299, null], "snoIds": [2473929], "sourceKeys": ["1HShield_Unique_Paladin_005"] }, { "name": "Hellbrand Signet", "key": "hellbrand signet", "type": "Ring", "image": 3468537844, "variants": [null, null, null, null, null, null, null, 3468537844], "snoIds": [2549153], "sourceKeys": ["Ring_Unique_Warlock_006"] }, { "name": "Ae'grom's Schism", "key": "ae grom s schism", "type": "ChestArmor", "image": 1509866309, "variants": [null, null, null, null, null, null, null, 1509866309], "snoIds": [2549203], "sourceKeys": ["Chest_Unique_Warlock_002"] }, { "name": "Rictus of Terror", "key": "rictus of terror", "type": "Helm", "image": 552726845, "variants": [null, null, null, null, null, null, null, 552726845], "snoIds": [2549216], "sourceKeys": ["Helm_Unique_Warlock_004"] }, { "name": "Antistrophic Axe", "key": "antistrophic axe", "type": "Axe", "image": 35197535, "variants": [null, 35197535, 35197535, null, 35197535, null, 35197535, 35197535], "snoIds": [2556064], "sourceKeys": ["X2_1HAxe_Legendary_Generic_uniq14"] }, { "name": "Dirge of Airidah", "key": "dirge of airidah", "type": "Ring", "image": 3468537907, "variants": [null, 3468537907, null, null, null, null, null, null], "snoIds": [2571869], "sourceKeys": ["Ring_Unique_Druid_01_x2"] }, { "name": "The Grandfather", "key": "the grandfather", "type": "Sword2H", "image": 2952066822, "variants": [null, null, 2952066822, null, 2952066822, null, 2952066822, 2952066822], "snoIds": [223271, 2646279], "sourceKeys": ["2HSword_Unique_Generic_001", "S14_2HSword_Unique_Generic_001"] }, { "name": "Boneweave Armor", "key": "boneweave armor", "type": "ChestArmor", "image": 1627205369, "variants": [1627205369, 1997530608, 2062465402, 1527946029, 2666546587, 2566454801, 1485400578, 3696570351], "snoIds": [229476], "sourceKeys": ["Chest_Legendary_Generic_050"] }, { "name": "Mad Wolf's Glee", "key": "mad wolf s glee", "type": "ChestArmor", "image": 2537301564, "variants": [null, 2537301564, null, null, null, null, null, null], "snoIds": [357812], "sourceKeys": ["Chest_Unique_Druid_002"] }, { "name": "Primal Sabatons", "key": "primal sabatons", "type": "Boots", "image": 2103676465, "variants": [2103676465, 2474001704, 2538936498, 2004417125, 3143017683, 3042925897, 1961871674, 4173041447], "snoIds": [444434], "sourceKeys": ["Boots_Legendary_Generic_054"] }, { "name": "Primal Bascinet", "key": "primal bascinet", "type": "Helm", "image": 720807337, "variants": [720807337, 1091132576, 1156067370, 621547997, 1760148555, 1660056769, 579002546, 2790172319], "snoIds": [444437], "sourceKeys": ["Helm_Legendary_Generic_054"] }, { "name": "Primal Chausses", "key": "primal chausses", "type": "Legs", "image": 4044736160, "variants": [4044736160, 120094103, 185028897, 3945476820, 789110082, 689018296, 3902931369, 1819133846], "snoIds": [444457], "sourceKeys": ["Pants_Legendary_Generic_054"] }, { "name": "Death's Defense", "key": "death s defense", "type": "Shield", "image": 3289100335, "variants": [null, null, null, null, 3289100335, null, 3289100335, null], "snoIds": [494021], "sourceKeys": ["1HShield_Rare_Necro_Crafted_39"] }, { "name": "Harlequin Crest", "key": "harlequin crest", "type": "Helm", "image": 4259099416, "variants": [4259099416, 4259099416, 4259099416, 4259099416, 4259099416, 4259099416, 4259099416, 4259099416], "snoIds": [609820, 2646291], "sourceKeys": ["Helm_Unique_Generic_002", "S14_Helm_Unique_Generic_002"] }, { "name": "Insatiable Fury", "key": "insatiable fury", "type": "ChestArmor", "image": 1997530608, "variants": [null, 1997530608, null, null, null, null, null, null], "snoIds": [873651], "sourceKeys": ["Chest_Unique_Druid_003"] }, { "name": "Hunter's Zenith", "key": "hunter s zenith", "type": "Ring", "image": 1903997113, "variants": [null, 1903997113, null, null, null, null, null, null], "snoIds": [989678], "sourceKeys": ["Ring_Unique_Druid_003"] }, { "name": "Mutilator Plate", "key": "mutilator plate", "type": "ChestArmor", "image": 3026393891, "variants": [null, null, null, null, 3026393891, null, null, null], "snoIds": [1224619], "sourceKeys": ["Chest_Unique_Necro_100"] }, { "name": "Howl from Below", "key": "howl from below", "type": "Gloves", "image": 4220109075, "variants": [null, null, null, null, 4220109075, null, null, null], "snoIds": [1227278], "sourceKeys": ["Gloves_Unique_Necro_100"] }, { "name": "Serpentine Wand", "key": "serpentine wand", "type": "Wand", "image": 2266174603, "variants": [2266174603, null, null, null, 2266174603, null, null, null], "snoIds": [1266264], "sourceKeys": ["1HWand_Legendary_Generic_005"] }, { "name": "Skull and Steel", "key": "skull and steel", "type": "Sword", "image": 2397813489, "variants": [2397813489, 2397813489, 2397813489, 2397813489, 2397813489, null, 2397813489, 2397813489], "snoIds": [1266876], "sourceKeys": ["1HSword_Legendary_Generic_006"] }, { "name": "Penitent Hammer", "key": "penitent hammer", "type": "Mace2H", "image": 2591328076, "variants": [null, 2591328076, 2591328076, null, 2591328076, null, 2591328076, 2591328076], "snoIds": [1267129], "sourceKeys": ["2HMace_Legendary_Generic_005"] }, { "name": "Grasp of Shadow", "key": "grasp of shadow", "type": "Gloves", "image": 844063043, "variants": [null, null, null, 844063043, null, null, null, null], "snoIds": [1306251], "sourceKeys": ["Gloves_Unique_Rogue_100"] }, { "name": "Royal Boneblade", "key": "royal boneblade", "type": "Sword", "image": 2397813488, "variants": [2397813488, 2397813488, 2397813488, 2397813488, 2397813488, null, 2397813488, 2397813488], "snoIds": [1307058], "sourceKeys": ["1HSword_Legendary_Generic_005"] }, { "name": "Centipede's Maw", "key": "centipede s maw", "type": "Amulet", "image": 3125733811, "variants": [3125733811, 3125733811, 3125733811, 3125733811, 3125733811, 3125733811, 3125733811, 3125733811], "snoIds": [1309347], "sourceKeys": ["Amulet_Legendary_Generic_007"] }, { "name": "Tearveil Amulet", "key": "tearveil amulet", "type": "Amulet", "image": 3125733877, "variants": [3125733877, 3125733877, 3125733877, 3125733877, 3125733877, 3125733877, 3125733877, 3125733877], "snoIds": [1309353], "sourceKeys": ["Amulet_Legendary_Generic_008"] }, { "name": "Crocodilian Eye", "key": "crocodilian eye", "type": "Amulet", "image": 3125733844, "variants": [3125733844, 3125733844, 3125733844, 3125733844, 3125733844, 3125733844, 3125733844, 3125733844], "snoIds": [1309391], "sourceKeys": ["Amulet_Legendary_Generic_017"] }, { "name": "All-Being Chain", "key": "all being chain", "type": "Amulet", "image": 3125733845, "variants": [3125733845, 3125733845, 3125733845, 3125733845, 3125733845, 3125733845, 3125733845, 3125733845], "snoIds": [1309394], "sourceKeys": ["Amulet_Legendary_Generic_018"] }, { "name": "Axolotl's Smile", "key": "axolotl s smile", "type": "Ring", "image": 1903996988, "variants": [1903996988, 1903996988, 1903996988, 1903996988, 1903996988, 1903996988, 1903996988, 1903996988], "snoIds": [1309559], "sourceKeys": ["Ring_Legendary_Generic_008"] }, { "name": "Warcouncil Band", "key": "warcouncil band", "type": "Ring", "image": 1903997018, "variants": [1903997018, 1903997018, 1903997018, 1903997018, 1903997018, 1903997018, 1903997018, 1903997018], "snoIds": [1309573], "sourceKeys": ["Ring_Legendary_Generic_015"] }, { "name": "Bathed-in-earth", "key": "bathed in earth", "type": "Ring", "image": 1903997080, "variants": [1903997080, 1903997080, 1903997080, 1903997080, 1903997080, 1903997080, 1903997080, 1903997080], "snoIds": [1311616], "sourceKeys": ["Ring_Legendary_Generic_031"] }, { "name": "Quarrier's Ring", "key": "quarrier s ring", "type": "Ring", "image": 1903997086, "variants": [1903997086, 1903997086, 1903997086, 1903997086, 1903997086, 1903997086, 1903997086, 1903997086], "snoIds": [1311632], "sourceKeys": ["Ring_Legendary_Generic_037"] }, { "name": "Greatheart Band", "key": "greatheart band", "type": "Ring", "image": 1903997120, "variants": [1903997120, 1903997120, 1903997120, 1903997120, 1903997120, 1903997120, 1903997120, 1903997120], "snoIds": [1311783], "sourceKeys": ["Ring_Legendary_Generic_048"] }, { "name": "Pareidolic Ring", "key": "pareidolic ring", "type": "Ring", "image": 1903997146, "variants": [1903997146, 1903997146, 1903997146, 1903997146, 1903997146, 1903997146, 1903997146, 1903997146], "snoIds": [1311821], "sourceKeys": ["Ring_Legendary_Generic_051"] }, { "name": "Limbic Boundary", "key": "limbic boundary", "type": "Ring", "image": 1903997148, "variants": [1903997148, 1903997148, 1903997148, 1903997148, 1903997148, 1903997148, 1903997148, 1903997148], "snoIds": [1311825, 2610725], "sourceKeys": ["Ring_Legendary_Generic_053", "Ring_Legendary_Generic_054_Warplans"] }, { "name": "Godslayer Crown", "key": "godslayer crown", "type": "Helm", "image": 360960033, "variants": [360960033, 731285272, 796220066, 261700693, 1400301251, 1300209465, 219155242, 2430325015], "snoIds": [1555195], "sourceKeys": ["Helm_Unique_Generic_003"] }, { "name": "Beastfall Boots", "key": "beastfall boots", "type": "Boots", "image": 1992899505, "variants": [null, null, null, 1992899505, null, null, null, null], "snoIds": [1704785], "sourceKeys": ["Boots_Unique_Rogue_100"] }, { "name": "Soulburst Staff", "key": "soulburst staff", "type": "Staff", "image": 595234054, "variants": [595234054, null, null, null, null, null, null, null], "snoIds": [1741463], "sourceKeys": ["X1_2HStaff_Legendary_Sorcerer_19"] }, { "name": "Jade Macuahuitl", "key": "jade macuahuitl", "type": "Sword2H", "image": 2952066854, "variants": [null, null, 2952066854, null, 2952066854, null, 2952066854, 2952066854], "snoIds": [1783998, 1894943], "sourceKeys": ["X1_2HSword_Legendary_Generic_15", "Merc_Bartering_2HSword_Legendary"] }, { "name": "Elegant Polearm", "key": "elegant polearm", "type": "Polearm", "image": 3423790470, "variants": [null, 3423790470, 3423790470, null, null, 3423790470, null, null], "snoIds": [1815270], "sourceKeys": ["X1_2HPolearm_Legendary_Spiritborn_05"] }, { "name": "Devil's Polearm", "key": "devil s polearm", "type": "Polearm", "image": 3423790502, "variants": [null, 3423790502, 3423790502, null, null, 3423790502, null, null], "snoIds": [1828575, 1894945], "sourceKeys": ["X1_2HPolearm_Legendary_Generic_14", "Merc_Bartering_2HPolearm_Legendary_Barb"] }, { "name": "Cruor's Embrace", "key": "cruor s embrace", "type": "Gloves", "image": 4180564399, "variants": [null, null, null, null, 4180564399, null, null, null], "snoIds": [1902155], "sourceKeys": ["Gloves_Unique_Necro_101"] }, { "name": "Crown of Lucion", "key": "crown of lucion", "type": "Helm", "image": 3290737662, "variants": [3290737662, 3290737662, 3290737662, 3290737662, 3290737662, 3290737662, 3290737662, 3290737662], "snoIds": [1944475], "sourceKeys": ["S05_BSK_Helm_Unique_Generic_001"] }, { "name": "Rakanoth's Wake", "key": "rakanoth s wake", "type": "Boots", "image": 1346449314, "variants": [1346449314, 1346449314, 1346449314, 1346449314, 1346449314, 1346449314, 1346449314, 1346449314], "snoIds": [1944504], "sourceKeys": ["S05_BSK_Boots_Unique_Generic_001"] }, { "name": "The Third Blade", "key": "the third blade", "type": "Sword", "image": 2397813522, "variants": [null, null, 2397813522, null, null, null, null, null], "snoIds": [1944530], "sourceKeys": ["S05_BSK_1HSword_Unique_Barbarian_001"] }, { "name": "Hail of Verglas", "key": "hail of verglas", "type": "Helm", "image": 235533145, "variants": [235533145, null, null, null, null, null, null, null], "snoIds": [2081143], "sourceKeys": ["Helm_Unique_Sorc_101"] }, { "name": "Rod of Kepeleke", "key": "rod of kepeleke", "type": "Quarterstaff", "image": 518597483, "variants": [null, null, null, null, null, 518597483, null, null], "snoIds": [2093166], "sourceKeys": ["Quarterstaff_Unique_Spiritborn_016_x1"] }, { "name": "The Hand of Naz", "key": "the hand of naz", "type": "Gloves", "image": 1763195273, "variants": [null, null, null, null, 1763195273, null, null, null], "snoIds": [2242301], "sourceKeys": ["Gloves_Unique_Necro_102"] }, { "name": "Mastercraft Bow", "key": "mastercraft bow", "type": "Bow", "image": 3172850521, "variants": [null, null, null, 3172850521, null, null, null, null], "snoIds": [2303484], "sourceKeys": ["X2_2HBow_Legendary_Generic_base11"] }, { "name": "Wyrmcurse Stave", "key": "wyrmcurse stave", "type": "Staff", "image": 4131558205, "variants": [4131558205, null, null, null, null, null, null, null], "snoIds": [2345715, 2610708], "sourceKeys": ["X2_2HStaff_Legendary_Sorcerer_base12", "X2_2HStaff_Legendary_Sorcerer_base13_Warplans"] }, { "name": "Briny-Eye Staff", "key": "briny eye staff", "type": "Staff", "image": 4131558204, "variants": [4131558204, null, null, null, null, null, null, null], "snoIds": [2345724], "sourceKeys": ["X2_2HStaff_Legendary_Sorcerer_base11"] }, { "name": "Demotic Longbow", "key": "demotic longbow", "type": "Bow", "image": 3172850520, "variants": [null, null, null, 3172850520, null, null, null, null], "snoIds": [2356542], "sourceKeys": ["X2_2HBow_Legendary_Generic_base10"] }, { "name": "Temitian Labrys", "key": "temitian labrys", "type": "Axe", "image": 3571521690, "variants": [null, 3571521690, 3571521690, null, 3571521690, null, 3571521690, 3571521690], "snoIds": [2368470], "sourceKeys": ["X2_1HAxe_Legendary_Generic_base11"] }, { "name": "Griswold's Opus", "key": "griswold s opus", "type": "Sword", "image": 2397813549, "variants": [null, null, null, null, null, null, 2397813549, null], "snoIds": [2476977], "sourceKeys": ["1HSword_Unique_Paladin_002"] }, { "name": "Litany of Sable", "key": "litany of sable", "type": "Dagger", "image": 2853628649, "variants": [null, null, null, null, null, null, null, 2853628649], "snoIds": [2548635], "sourceKeys": ["1HDagger_Unique_Warlock_001"] }, { "name": "The Fecund Seal", "key": "the fecund seal", "type": "Ring", "image": 2882705661, "variants": [null, null, null, null, null, null, null, 2882705661], "snoIds": [2549149], "sourceKeys": ["Ring_Unique_Warlock_005"] }, { "name": "Seed of Horazon", "key": "seed of horazon", "type": "Amulet", "image": 1817871734, "variants": [null, null, null, null, null, null, null, 1817871734], "snoIds": [2549159], "sourceKeys": ["Amulet_Unique_Warlock_001"] }, { "name": "Cage of Madness", "key": "cage of madness", "type": "Helm", "image": 2430325015, "variants": [null, null, null, null, null, null, null, 2430325015], "snoIds": [2549214], "sourceKeys": ["Helm_Unique_Warlock_003"] }, { "name": "Morlu Fleshward", "key": "morlu fleshward", "type": "Legs", "image": 3876655668, "variants": [null, null, null, null, null, null, null, 3876655668], "snoIds": [2549224], "sourceKeys": ["Pants_Unique_Warlock_004"] }, { "name": "The Hemat Stone", "key": "the hemat stone", "type": "Amulet", "image": 1817871736, "variants": [null, null, null, null, null, null, null, 1817871736], "snoIds": [2549230], "sourceKeys": ["Amulet_Unique_Warlock_004"] }, { "name": "Gorgon's Labrys", "key": "gorgon s labrys", "type": "Axe", "image": 3571521689, "variants": [null, 3571521689, 3571521689, null, 3571521689, null, 3571521689, 3571521689], "snoIds": [2552099], "sourceKeys": ["X2_1HAxe_Legendary_Generic_base10"] }, { "name": "Desperate March", "key": "desperate march", "type": "Boots", "image": 4061938947, "variants": [null, null, null, 4061938947, null, null, null, null], "snoIds": [2581723], "sourceKeys": ["Boots_Unique_Rogue_001_x2"] }, { "name": "Squirt's Blouse", "key": "squirt s blouse", "type": "ChestArmor", "image": 575092182, "variants": [575092182, 4205890477, 2053771383, 1594501258, 513614008, 1505552366, 190501375, 144659852], "snoIds": [2647150], "sourceKeys": ["Chest_Unique_Generic_104"] }, { "name": "Stone of Jordan", "key": "stone of jordan", "type": "Ring", "image": 735733914, "variants": [735733914, 735733914, 735733914, 735733914, 735733914, 735733914, 735733914, 735733914], "snoIds": [2647166], "sourceKeys": ["Ring_Unique_Generic_108"] }, { "name": "Doom Gauntlets", "key": "doom gauntlets", "type": "Gloves", "image": 763398731, "variants": [763398731, 1133723970, 1198658764, 664139391, 1802739949, 1702648163, 621593940, 2832763713], "snoIds": [229468], "sourceKeys": ["Gloves_Legendary_Generic_051"] }, { "name": "Boneweave Helm", "key": "boneweave helm", "type": "Helm", "image": 360960033, "variants": [360960033, 731285272, 796220066, 261700693, 1400301251, 1300209465, 219155242, 2430325015], "snoIds": [229475], "sourceKeys": ["Helm_Legendary_Generic_050"] }, { "name": "Runic Skullcap", "key": "runic skullcap", "type": "Helm", "image": 2778329159, "variants": [2778329159, 3148654398, 3213589192, 2679069819, 3817670377, 3717578591, 2636524368, 552726845], "snoIds": [424852], "sourceKeys": ["Helm_Legendary_Generic_053"] }, { "name": "Sovereign Mail", "key": "sovereign mail", "type": "ChestArmor", "image": 4224498147, "variants": [4224498147, 299856090, 364790884, 4125238807, 968872069, 868780283, 4082693356, 1998895833], "snoIds": [444428], "sourceKeys": ["Chest_Legendary_Generic_055"] }, { "name": "Archon Greaves", "key": "archon greaves", "type": "Boots", "image": 2283600117, "variants": [2283600117, 2653925356, 2718860150, 2184340777, 3322941335, 3222849549, 2141795326, 57997803], "snoIds": [444436], "sourceKeys": ["Boots_Legendary_Generic_056"] }, { "name": "Sovereign Helm", "key": "sovereign helm", "type": "Helm", "image": 2958252811, "variants": [2958252811, 3328578050, 3393512844, 2858993471, 3997594029, 3897502243, 2816448020, 732650497], "snoIds": [444439], "sourceKeys": ["Helm_Legendary_Generic_055"] }, { "name": "Runic Leggings", "key": "runic leggings", "type": "Legs", "image": 1807290686, "variants": [1807290686, 2177615925, 2242550719, 1708031346, 2846631904, 2746540118, 1665485895, 3876655668], "snoIds": [444456], "sourceKeys": ["Pants_Legendary_Generic_053"] }, { "name": "Obsidian Blade", "key": "obsidian blade", "type": "Sword", "image": 2397813484, "variants": [2397813484, 2397813484, 2397813484, 2397813484, 2397813484, null, 2397813484, 2397813484], "snoIds": [591450], "sourceKeys": ["1HSword_Legendary_Generic_001"] }, { "name": "Ancient Effigy", "key": "ancient effigy", "type": "OffHandTotem", "image": 3003435006, "variants": [null, 3003435006, null, null, null, null, null, null], "snoIds": [592165], "sourceKeys": ["1HTotem_Legendary_Druid_001"] }, { "name": "Glorious Staff", "key": "glorious staff", "type": "Staff", "image": 595234014, "variants": [595234014, null, null, null, null, null, null, null], "snoIds": [592307, 1306610], "sourceKeys": ["2HStaff_Legendary_Sorcerer_002", "2HStaff_Legendary_Sorcerer_010"] }, { "name": "Southland Loop", "key": "southland loop", "type": "Ring", "image": 1903996985, "variants": [1903996985, 1903996985, 1903996985, 1903996985, 1903996985, 1903996985, 1903996985, 1903996985], "snoIds": [592390], "sourceKeys": ["Ring_Legendary_Generic_005"] }, { "name": "Death's Pavane", "key": "death s pavane", "type": "Legs", "image": 4262749484, "variants": [null, null, null, 4262749484, null, null, null, null], "snoIds": [1219220], "sourceKeys": ["Pants_Unique_Rogue_100"] }, { "name": "Wizard's Touch", "key": "wizard s touch", "type": "Wand", "image": 2266174602, "variants": [2266174602, null, null, null, 2266174602, null, null, null], "snoIds": [1266105], "sourceKeys": ["1HWand_Legendary_Generic_004"] }, { "name": "Rattling Bones", "key": "rattling bones", "type": "Wand", "image": 2266174606, "variants": [2266174606, null, null, null, 2266174606, null, null, null], "snoIds": [1266297], "sourceKeys": ["1HWand_Legendary_Generic_008"] }, { "name": "Serpent's Bite", "key": "serpent s bite", "type": "Sword", "image": 2397813490, "variants": [2397813490, 2397813490, 2397813490, 2397813490, 2397813490, null, 2397813490, 2397813490], "snoIds": [1266883], "sourceKeys": ["1HSword_Legendary_Generic_007"] }, { "name": "Waxing Gibbous", "key": "waxing gibbous", "type": "Axe", "image": 35197504, "variants": [null, 35197504, null, null, null, null, null, null], "snoIds": [1306219], "sourceKeys": ["1HAxe_Unique_Druid_100"] }, { "name": "Iceheart Brais", "key": "iceheart brais", "type": "Legs", "image": 3864812508, "variants": [3864812508, null, null, null, null, null, null, null], "snoIds": [1306274], "sourceKeys": ["Pants_Unique_Sorc_100"] }, { "name": "Esu's Heirloom", "key": "esu s heirloom", "type": "Boots", "image": 4161198287, "variants": [4161198287, null, null, null, null, null, null, null], "snoIds": [1306302], "sourceKeys": ["Boots_Unique_Sorc_100"] }, { "name": "Unbroken Chain", "key": "unbroken chain", "type": "Amulet", "image": 3125733874, "variants": [3125733874, 3125733874, null, 3125733874, 3125733874, 3125733874, 3125733874, 3125733874], "snoIds": [1309378, 1934408], "sourceKeys": ["Amulet_Legendary_Generic_012", "Amulet_Unique_Barb_101"] }, { "name": "Dominion Chain", "key": "dominion chain", "type": "Amulet", "image": 3125733841, "variants": [3125733841, 3125733841, 3125733841, 3125733841, 3125733841, 3125733841, 3125733841, 3125733841], "snoIds": [1309383], "sourceKeys": ["Amulet_Legendary_Generic_014"] }, { "name": "Soulwatch Hoop", "key": "soulwatch hoop", "type": "Ring", "image": 1903997053, "variants": [1903997053, 1903997053, 1903997053, 1903997053, 1903997053, 1903997053, 1903997053, 1903997053], "snoIds": [1311599], "sourceKeys": ["Ring_Legendary_Generic_027"] }, { "name": "Worldknot Ring", "key": "worldknot ring", "type": "Ring", "image": 1903997114, "variants": [1903997114, 1903997114, 1903997114, 1903997114, 1903997114, 1903997114, 1903997114, 1903997114], "snoIds": [1311692], "sourceKeys": ["Ring_Legendary_Generic_042"] }, { "name": "Tibault's Will", "key": "tibault s will", "type": "Legs", "image": 3684888856, "variants": [3684888856, 4055214095, 4120148889, 3585629516, 429262778, 329170992, 3543084065, 1459286542], "snoIds": [1559419], "sourceKeys": ["Pants_Unique_Generic_102"] }, { "name": "Blood-Mad Idol", "key": "blood mad idol", "type": "Amulet", "image": 2403703979, "variants": [2403703979, 2403703979, 2403703979, 2403703979, 2403703979, 2403703979, 2403703979, 2403703979], "snoIds": [1719158], "sourceKeys": ["Amulet_Unique_Generic_102"] }, { "name": "Knockhand Club", "key": "knockhand club", "type": "Mace", "image": 1012726262, "variants": [1012726262, 1012726262, 1012726262, null, 1012726262, null, 1012726262, 1012726262], "snoIds": [1741421], "sourceKeys": ["X1_1HMace_Legendary_Druid_13"] }, { "name": "Mammalbane Bow", "key": "mammalbane bow", "type": "Bow", "image": 3931493661, "variants": [null, null, null, 3931493661, null, null, null, null], "snoIds": [1744398, 1898538], "sourceKeys": ["X1_2HBow_Legendary_Rogue_13", "Merc_Bartering_2HBow_Legendary"] }, { "name": "Jaguar's Razor", "key": "jaguar s razor", "type": "Sword", "image": 2397813521, "variants": [2397813521, 2397813521, 2397813521, 2397813521, 2397813521, null, 2397813521, 2397813521], "snoIds": [1759682], "sourceKeys": ["X1_1HSword_Legendary_Rogue_15"] }, { "name": "Nature's Teeth", "key": "nature s teeth", "type": "Dagger", "image": 2853628618, "variants": [2853628618, 2853628618, null, 2853628618, 2853628618, null, null, 2853628618], "snoIds": [1768297, 1894947], "sourceKeys": ["X1_1HDagger_Legendary_Generic_13", "Merc_Bartering_1HDagger_Legendary"] }, { "name": "Elegant Glaive", "key": "elegant glaive", "type": "Glaive", "image": 2578341233, "variants": [null, null, null, null, null, 2578341233, null, null], "snoIds": [1770100, 2111665], "sourceKeys": ["X1_2HGlaive_Legendary_Spiritborn_008", "Merc_Bartering_2HGlaive_Legendary"] }, { "name": "Jungle Cleaver", "key": "jungle cleaver", "type": "Axe2H", "image": 1644840215, "variants": [null, 1644840215, 1644840215, null, 1644840215, null, 1644840215, 1644840215], "snoIds": [1781393, 1894952], "sourceKeys": ["X1_2HAxe_Legendary_Generic_08", "Merc_Bartering_2HAxe_Legendary"] }, { "name": "Dark Elder Axe", "key": "dark elder axe", "type": "Axe2H", "image": 1644840240, "variants": [null, 1644840240, 1644840240, null, 1644840240, null, 1644840240, 1644840240], "snoIds": [1805621], "sourceKeys": ["X1_2HAxe_Legendary_Druid_10"] }, { "name": "Elder Broadaxe", "key": "elder broadaxe", "type": "Axe2H", "image": 1644840216, "variants": [null, 1644840216, 1644840216, null, 1644840216, null, 1644840216, 1644840216], "snoIds": [1805827], "sourceKeys": ["X1_2HAxe_Legendary_Barb_09"] }, { "name": "Armored Glaive", "key": "armored glaive", "type": "Glaive", "image": 2578341231, "variants": [null, null, null, null, null, 2578341231, null, null], "snoIds": [1814707], "sourceKeys": ["X1_2HGlaive_Legendary_Spiritborn_006"] }, { "name": "Golden Polearm", "key": "golden polearm", "type": "Polearm", "image": 3423790472, "variants": [null, 3423790472, 3423790472, null, null, 3423790472, null, null], "snoIds": [1814709], "sourceKeys": ["X1_2HPolearm_Legendary_Spiritborn_07"] }, { "name": "Gilded Polearm", "key": "gilded polearm", "type": "Polearm", "image": 3423790473, "variants": [null, 3423790473, 3423790473, null, null, 3423790473, null, null], "snoIds": [1815187], "sourceKeys": ["X1_2HPolearm_Legendary_Spiritborn_08"] }, { "name": "Blackwood Club", "key": "blackwood club", "type": "Mace", "image": 1012726261, "variants": [1012726261, 1012726261, 1012726261, null, 1012726261, null, 1012726261, 1012726261], "snoIds": [1830211, 1894958], "sourceKeys": ["X1_1HMace_Legendary_Generic_12", "Merc_Bartering_1HMace_Legendary"] }, { "name": "Yen's Blessing", "key": "yen s blessing", "type": "Boots", "image": 105319904, "variants": [105319904, 105319904, 105319904, 105319904, 105319904, 105319904, 105319904, 105319904], "snoIds": [1858740], "sourceKeys": ["Boots_Unique_Generic_003"] }, { "name": "Tyrael's Might", "key": "tyrael s might", "type": "ChestArmor", "image": 4048803924, "variants": [4048803924, 3384634923, 1232515829, 773245704, 3987325750, 684296812, 3664213117, 3618371594], "snoIds": [1901484, 2646285], "sourceKeys": ["Chest_Unique_Generic_127", "S14_Chest_Unique_Generic_127"] }, { "name": "Endurant Faith", "key": "endurant faith", "type": "Gloves", "image": 2466975805, "variants": [2466975805, 2466975805, 2466975805, 2466975805, 2466975805, 2466975805, 2466975805, 2466975805], "snoIds": [1944386], "sourceKeys": ["S05_BSK_Gloves_Unique_Generic_001"] }, { "name": "Sidhe Bindings", "key": "sidhe bindings", "type": "Gloves", "image": 1416456735, "variants": [1416456735, null, null, null, null, null, null, null], "snoIds": [2049847], "sourceKeys": ["Gloves_Unique_Sorc_143_x1"] }, { "name": "Brawler's Draw", "key": "brawler s draw", "type": "Bow", "image": 3172850522, "variants": [null, null, null, 3172850522, null, null, null, null], "snoIds": [2340502, 2610692], "sourceKeys": ["X2_2HBow_Legendary_Generic_base12", "X2_2HBow_Legendary_Generic_base13_Warplans"] }, { "name": "Inlaid Halberd", "key": "inlaid halberd", "type": "Polearm", "image": 2665147361, "variants": [null, 2665147361, 2665147361, null, null, 2665147361, null, null], "snoIds": [2345733], "sourceKeys": ["X2_2HPolearm_Legendary_Generic_base11"] }, { "name": "Laden War Club", "key": "laden war club", "type": "Mace2H", "image": 1832684968, "variants": [null, 1832684968, 1832684968, null, 1832684968, null, 1832684968, 1832684968], "snoIds": [2345736], "sourceKeys": ["X2_2HMace_Legendary_Generic_base12"] }, { "name": "Askari Greaves", "key": "askari greaves", "type": "Gloves", "image": 179382853, "variants": [179382853, 549708092, 614642886, 80123513, 1218724071, 3356077726, 37578062, 2248747835], "snoIds": [2360473, 2610716], "sourceKeys": ["X2_Gloves_Legendary_Generic_base14", "X2_Gloves_Legendary_Generic_base16_Warplans"] }, { "name": "Rendskull Mace", "key": "rendskull mace", "type": "Mace2H", "image": 1832684967, "variants": [null, 1832684967, 1832684967, null, 1832684967, null, 1832684967, 1832684967], "snoIds": [2385081, 2610698], "sourceKeys": ["X2_2HMace_Legendary_Generic_base11", "X2_2HMace_Legendary_Generic_base13_Warplans"] }, { "name": "Light's Rebuke", "key": "light s rebuke", "type": "Flail", "image": 1245922637, "variants": [null, null, null, null, null, null, 1245922637, null], "snoIds": [2470102], "sourceKeys": ["1HFlail_Unique_Paladin_003"] }, { "name": "Sundered Night", "key": "sundered night", "type": "Axe2H", "image": 1644840242, "variants": [null, null, null, null, null, null, 1644840242, null], "snoIds": [2478180], "sourceKeys": ["2HAxe_Unique_Paladin_001"] }, { "name": "Dirge of Odium", "key": "dirge of odium", "type": "Axe2H", "image": 1644840244, "variants": [null, null, null, null, null, null, null, 1644840244], "snoIds": [2548626], "sourceKeys": ["2HAxe_Unique_Warlock_001"] }, { "name": "Autumnal Crown", "key": "autumnal crown", "type": "Helm", "image": 3148654398, "variants": [null, 3148654398, null, null, null, null, null, null], "snoIds": [2559856], "sourceKeys": ["Helm_Unique_Druid_101_x2"] }, { "name": "Echo of Kwatli", "key": "echo of kwatli", "type": "Amulet", "image": 2403703954, "variants": [null, null, null, null, null, 2403703954, null, null], "snoIds": [2567888], "sourceKeys": ["Amulet_Unique_Spiritborn_101"] }, { "name": "Heart of Azgar", "key": "heart of azgar", "type": "ChestArmor", "image": 1645446642, "variants": [null, 1645446642, null, null, null, null, null, null], "snoIds": [2571351], "sourceKeys": ["Chest_Unique_Druid_97_x2"] }, { "name": "Cassia's Grace", "key": "cassia s grace", "type": "Bow", "image": 3931493631, "variants": [null, null, null, 3931493631, null, null, null, null], "snoIds": [2580668], "sourceKeys": ["2HBow_Unique_Rogue_002_x2"] }, { "name": "Staff of Zerae", "key": "staff of zerae", "type": "Staff", "image": 595234045, "variants": [595234045, null, null, null, null, null, null, null], "snoIds": [2585929], "sourceKeys": ["2HStaff_Unique_Sorc_101_x2"] }, { "name": "Hangman's Hand", "key": "hangman s hand", "type": "Gloves", "image": 3860261771, "variants": [null, null, null, null, 3860261771, null, null, null], "snoIds": [2587676], "sourceKeys": ["Gloves_Unique_Necro_103"] }, { "name": "The Undercrown", "key": "the undercrown", "type": "Helm", "image": 3788459071, "variants": [null, null, null, null, 3788459071, null, null, null], "snoIds": [2587965], "sourceKeys": ["Helm_Unique_Necro_101"] }, { "name": "Vengeful Sinew", "key": "vengeful sinew", "type": "ChestArmor", "image": 788948417, "variants": [null, null, null, null, 788948417, null, null, null], "snoIds": [2588765], "sourceKeys": ["Chest_Unique_Necro_101_x2"] }, { "name": "The Gloom Ward", "key": "the gloom ward", "type": "Shield", "image": 3988898264, "variants": [null, null, null, null, 3988898264, null, null, null], "snoIds": [2589377], "sourceKeys": ["1HShield_Unique_Necro_101"] }, { "name": "Diluvian Blade", "key": "diluvian blade", "type": "Sword", "image": 2397813554, "variants": [2397813554, 2397813554, 2397813554, 2397813554, 2397813554, null, 2397813554, 2397813554], "snoIds": [2602939], "sourceKeys": ["QST_Skov_DiluvianBlade_BladeReward"] }, { "name": "Leoric's Crown", "key": "leoric s crown", "type": "Helm", "image": 2590632669, "variants": [2590632669, 2590632669, 2590632669, 2590632669, 2590632669, 2590632669, 2590632669, 2590632669], "snoIds": [2647147], "sourceKeys": ["Helm_Unique_Generic_005"] }, { "name": "Arioc's Needle", "key": "arioc s needle", "type": "Polearm", "image": 3423790532, "variants": [null, 3423790532, 3423790532, null, null, 3423790532, null, null], "snoIds": [2647160], "sourceKeys": ["2HPolearm_Unique_Generic_002"] }, { "name": "Fists of Fate", "key": "fists of fate", "type": "Gloves", "image": 763398731, "variants": [763398731, 1133723970, 1198658764, 664139391, 1802739949, 1702648163, 621593940, 2832763713], "snoIds": [186283], "sourceKeys": ["Gloves_Unique_Generic_002"] }, { "name": "Ancients' Oath", "key": "ancients oath", "type": "Axe2H", "image": 1644840210, "variants": [null, null, 1644840210, null, null, null, null, null], "snoIds": [356745], "sourceKeys": ["2HAxe_Unique_Barb_001"] }, { "name": "Warlord Plate", "key": "warlord plate", "type": "ChestArmor", "image": 1807129021, "variants": [1807129021, 2177454260, 2242389054, 1707869681, 2846470239, 2746378453, 1665324230, 3876494003], "snoIds": [421527], "sourceKeys": ["Chest_Legendary_Generic_052"] }, { "name": "Warlord Boots", "key": "warlord boots", "type": "Boots", "image": 1923752813, "variants": [1923752813, 2294078052, 2359012846, 1824493473, 2963094031, 2863002245, 1781948022, 3993117795], "snoIds": [421529], "sourceKeys": ["Boots_Legendary_Generic_052"] }, { "name": "Archon Faulds", "key": "archon faulds", "type": "Legs", "image": 4224659812, "variants": [4224659812, 300017755, 364952549, 4125400472, 969033734, 868941948, 4082855021, 1999057498], "snoIds": [444460], "sourceKeys": ["Pants_Legendary_Generic_056"] }, { "name": "Skullsplitter", "key": "skullsplitter", "type": "Mace", "image": 1012726227, "variants": [1012726227, 1012726227, 1012726227, null, 1012726227, null, 1012726227, 1012726227], "snoIds": [591972], "sourceKeys": ["1HMace_Legendary_Generic_001"] }, { "name": "Serpent Stone", "key": "serpent stone", "type": "Focus", "image": 3014663069, "variants": [3014663069, null, null, null, 3014663069, null, null, 3014663069], "snoIds": [592164], "sourceKeys": ["1HFocus_Legendary_Generic_001"] }, { "name": "Torment Staff", "key": "torment staff", "type": "Staff", "image": 595234015, "variants": [595234015, null, null, null, null, null, null, null], "snoIds": [592308], "sourceKeys": ["2HStaff_Legendary_Sorcerer_003"] }, { "name": "Captive Stone", "key": "captive stone", "type": "Ring", "image": 1903996986, "variants": [1903996986, 1903996986, 1903996986, 1903996986, 1903996986, 1903996986, 1903996986, 1903996986], "snoIds": [592391], "sourceKeys": ["Ring_Legendary_Generic_006"] }, { "name": "Gorilla's Eye", "key": "gorilla s eye", "type": "Amulet", "image": 3125733806, "variants": [3125733806, 3125733806, 3125733806, 3125733806, 3125733806, 3125733806, 3125733806, 3125733806], "snoIds": [592393], "sourceKeys": ["Amulet_Legendary_Generic_002"] }, { "name": "Axolotl's Eye", "key": "axolotl s eye", "type": "Amulet", "image": 3125733807, "variants": [3125733807, 3125733807, 3125733807, 3125733807, 3125733807, 3125733807, 3125733807, 3125733807], "snoIds": [592395], "sourceKeys": ["Amulet_Legendary_Generic_003"] }, { "name": "100,000 Steps", "key": "100 000 steps", "type": "Boots", "image": 301491024, "variants": [null, null, 301491024, null, null, null, null, null], "snoIds": [1210594], "sourceKeys": ["Boots_Unique_Barb_100"] }, { "name": "Dream Catcher", "key": "dream catcher", "type": "Focus", "image": 3014663076, "variants": [3014663076, null, null, null, 3014663076, null, null, 3014663076], "snoIds": [1266840], "sourceKeys": ["1HFocus_Legendary_Generic_008"] }, { "name": "Ritual Dagger", "key": "ritual dagger", "type": "Dagger", "image": 2853628586, "variants": [2853628586, 2853628586, null, 2853628586, 2853628586, null, null, 2853628586], "snoIds": [1266972], "sourceKeys": ["1HDagger_Legendary_Generic_004"] }, { "name": "Octopian Edge", "key": "octopian edge", "type": "Axe", "image": 35197505, "variants": [null, 35197505, 35197505, null, 35197505, null, 35197505, 35197505], "snoIds": [1267102], "sourceKeys": ["1HAxe_Legendary_Generic_007"] }, { "name": "Piercing Wind", "key": "piercing wind", "type": "Crossbow2H", "image": 4079385384, "variants": [null, null, null, 4079385384, null, null, null, null], "snoIds": [1267255], "sourceKeys": ["2HCrossbow_Legendary_Generic_005"] }, { "name": "Impact Hammer", "key": "impact hammer", "type": "Mace", "image": 1012726230, "variants": [1012726230, 1012726230, 1012726230, null, 1012726230, null, 1012726230, 1012726230], "snoIds": [1305025], "sourceKeys": ["1HMace_Legendary_Generic_004"] }, { "name": "Horned Cudgel", "key": "horned cudgel", "type": "Mace2H", "image": 2591328075, "variants": [null, 2591328075, 2591328075, null, 2591328075, null, 2591328075, 2591328075], "snoIds": [1305033], "sourceKeys": ["2HMace_Legendary_Generic_004"] }, { "name": "Word of Hakan", "key": "word of hakan", "type": "Amulet", "image": 2403703946, "variants": [null, null, null, 2403703946, null, null, null, null], "snoIds": [1306259], "sourceKeys": ["Amulet_Unique_Rogue_100"] }, { "name": "Inimical Seal", "key": "inimical seal", "type": "Amulet", "image": 3125733872, "variants": [3125733872, 3125733872, 3125733872, 3125733872, 3125733872, 3125733872, 3125733872, 3125733872], "snoIds": [1309403], "sourceKeys": ["Amulet_Legendary_Generic_022"] }, { "name": "Carrion Chain", "key": "carrion chain", "type": "Amulet", "image": 3125733876, "variants": [3125733876, 3125733876, 3125733876, 3125733876, 3125733876, 3125733876, 3125733876, 3125733876], "snoIds": [1309411], "sourceKeys": ["Amulet_Legendary_Generic_026"] }, { "name": "Inchoate Band", "key": "inchoate band", "type": "Ring", "image": 1903996987, "variants": [1903996987, 1903996987, 1903996987, 1903996987, 1903996987, 1903996987, 1903996987, 1903996987], "snoIds": [1309557], "sourceKeys": ["Ring_Legendary_Generic_007"] }, { "name": "Jaguar's Gaze", "key": "jaguar s gaze", "type": "Ring", "image": 1903996989, "variants": [1903996989, 1903996989, 1903996989, 1903996989, 1903996989, 1903996989, 1903996989, 1903996989], "snoIds": [1309561], "sourceKeys": ["Ring_Legendary_Generic_009"] }, { "name": "Enlacing Loop", "key": "enlacing loop", "type": "Ring", "image": 1903997021, "variants": [1903997021, 1903997021, 1903997021, 1903997021, 1903997021, 1903997021, 1903997021, 1903997021], "snoIds": [1309586], "sourceKeys": ["Ring_Legendary_Generic_018"] }, { "name": "Trimetal Ring", "key": "trimetal ring", "type": "Ring", "image": 1903997046, "variants": [1903997046, 1903997046, 1903997046, 1903997046, 1903997046, 1903997046, 1903997046, 1903997046], "snoIds": [1309590], "sourceKeys": ["Ring_Legendary_Generic_020"] }, { "name": "Perplex Round", "key": "perplex round", "type": "Ring", "image": 1903997048, "variants": [1903997048, 1903997048, 1903997048, 1903997048, 1903997048, 1903997048, 1903997048, 1903997048], "snoIds": [1309594], "sourceKeys": ["Ring_Legendary_Generic_022"] }, { "name": "Coilneck Loop", "key": "coilneck loop", "type": "Ring", "image": 1903997049, "variants": [1903997049, 1903997049, 1903997049, 1903997049, 1903997049, 1903997049, 1903997049, 1903997049], "snoIds": [1309596], "sourceKeys": ["Ring_Legendary_Generic_023"] }, { "name": "Kin-lord Band", "key": "kin lord band", "type": "Ring", "image": 1903997055, "variants": [1903997055, 1903997055, 1903997055, 1903997055, 1903997055, 1903997055, 1903997055, 1903997055], "snoIds": [1311610], "sourceKeys": ["Ring_Legendary_Generic_029"] }, { "name": "Finger-wreath", "key": "finger wreath", "type": "Ring", "image": 1903997085, "variants": [1903997085, 1903997085, 1903997085, 1903997085, 1903997085, 1903997085, 1903997085, 1903997085], "snoIds": [1311630], "sourceKeys": ["Ring_Legendary_Generic_036"] }, { "name": "Earthend Band", "key": "earthend band", "type": "Ring", "image": 1903997115, "variants": [1903997115, 1903997115, 1903997115, 1903997115, 1903997115, 1903997115, 1903997115, 1903997115], "snoIds": [1311700], "sourceKeys": ["Ring_Legendary_Generic_043"] }, { "name": "Lifeward Loop", "key": "lifeward loop", "type": "Ring", "image": 1903997117, "variants": [1903997117, 1903997117, 1903997117, 1903997117, 1903997117, 1903997117, 1903997117, 1903997117], "snoIds": [1311773], "sourceKeys": ["Ring_Legendary_Generic_045"] }, { "name": "Vehement Halo", "key": "vehement halo", "type": "Ring", "image": 1903997145, "variants": [1903997145, 1903997145, 1903997145, 1903997145, 1903997145, 1903997145, 1903997145, 1903997145], "snoIds": [1311818], "sourceKeys": ["Ring_Legendary_Generic_050"] }, { "name": "Elder Polearm", "key": "elder polearm", "type": "Polearm", "image": 3423790503, "variants": [null, 3423790503, 3423790503, null, null, 3423790503, null, null], "snoIds": [1756285], "sourceKeys": ["X1_2HPolearm_Legendary_Generic_15"] }, { "name": "Manifold Cane", "key": "manifold cane", "type": "Staff", "image": 445847424, "variants": [null, 445847424, null, null, null, null, null, null], "snoIds": [1764754], "sourceKeys": ["X1_2HStaff_Legendary_Druid_12"] }, { "name": "Emperor's End", "key": "emperor s end", "type": "Focus", "image": 3014663104, "variants": [3014663104, null, null, null, 3014663104, null, null, 3014663104], "snoIds": [1805023, 1898544], "sourceKeys": ["X1_1HFocus_Legendary_Generic_13", "Merc_Bartering_1HFocus_Legendary"] }, { "name": "Jade Crossbow", "key": "jade crossbow", "type": "Crossbow2H", "image": 4079385414, "variants": [null, null, null, 4079385414, null, null, null, null], "snoIds": [1809574, 1898536], "sourceKeys": ["X1_2HCrossbow_Legendary_Rogue_12", "Merc_Bartering_2HCrossbow_Legendary"] }, { "name": "Golden Glaive", "key": "golden glaive", "type": "Glaive", "image": 2578341229, "variants": [null, null, null, null, null, 2578341229, null, null], "snoIds": [1829398], "sourceKeys": ["X1_2HGlaive_Legendary_Spiritborn_004"] }, { "name": "Grave Bulwark", "key": "grave bulwark", "type": "Shield", "image": 3988898296, "variants": [null, null, null, null, 3988898296, null, 3988898296, null], "snoIds": [1831759, 1898546], "sourceKeys": ["X1_1HShield_Legendary_Necro_12", "Merc_Bartering_1HShield_Legendary"] }, { "name": "Axial Conduit", "key": "axial conduit", "type": "Legs", "image": 2206693627, "variants": [2206693627, null, null, null, null, null, null, null], "snoIds": [1934445], "sourceKeys": ["Pants_Unique_Sorc_101"] }, { "name": "The Umbracrux", "key": "the umbracrux", "type": "Dagger", "image": 2853628622, "variants": [null, null, null, 2853628622, null, null, null, null], "snoIds": [1944555], "sourceKeys": ["S05_BSK_1HDagger_Unique_Rogue_001"] }, { "name": "The Mortacrux", "key": "the mortacrux", "type": "Dagger", "image": 2853628622, "variants": [null, null, null, null, 2853628622, null, null, null], "snoIds": [1944574], "sourceKeys": ["S05_BSK_1HDagger_Unique_Necro_001"] }, { "name": "Wound Drinker", "key": "wound drinker", "type": "Ring", "image": 1807489873, "variants": [null, null, null, null, null, 1807489873, null, null], "snoIds": [1966407], "sourceKeys": ["Ring_Unique_Spiritborn_001_x1"] }, { "name": "Jacinth Shell", "key": "jacinth shell", "type": "ChestArmor", "image": 3911734147, "variants": [null, null, null, null, null, 3911734147, null, null], "snoIds": [1969787], "sourceKeys": ["Chest_Unique_Spiritborn_013_x1"] }, { "name": "Shattered Vow", "key": "shattered vow", "type": "Polearm", "image": 3423790504, "variants": [null, 3423790504, 3423790504, null, null, 3423790504, null, null], "snoIds": [2059813, 2646275], "sourceKeys": ["2HPolearm_Unique_Generic_001", "S14_2HPolearm_Unique_Generic_001"] }, { "name": "Ophidian Iris", "key": "ophidian iris", "type": "Amulet", "image": 2403703981, "variants": [2403703981, null, null, null, null, null, null, null], "snoIds": [2242304], "sourceKeys": ["Amulet_Unique_Sorc_102"] }, { "name": "Funerary Mask", "key": "funerary mask", "type": "Shield", "image": 3230255156, "variants": [null, null, null, null, 3230255156, null, 3230255156, null], "snoIds": [2274683], "sourceKeys": ["X2_1HShield_Legendary_Generic_base10"] }, { "name": "Hand Ballista", "key": "hand ballista", "type": "Crossbow2H", "image": 3320742275, "variants": [null, null, null, 3320742275, null, null, null, null], "snoIds": [2345686], "sourceKeys": ["X2_2HCrossbow_Legendary_Generic_base11"] }, { "name": "Tyrant Labrys", "key": "tyrant labrys", "type": "Axe2H", "image": 886197103, "variants": [null, 886197103, 886197103, null, 886197103, null, 886197103, 886197103], "snoIds": [2345763, 2610690], "sourceKeys": ["X2_2HAxe_Legendary_Generic_base11", "X2_2HAxe_Legendary_Generic_base13_Warplans"] }, { "name": "Bo'a Crossbow", "key": "bo a crossbow", "type": "Crossbow2H", "image": 3320742274, "variants": [null, null, null, 3320742274, null, null, null, null], "snoIds": [2357059], "sourceKeys": ["X2_2HCrossbow_Legendary_Generic_base10"] }, { "name": "Oracle's Wand", "key": "oracle s wand", "type": "Wand", "image": 1507531493, "variants": [1507531493, null, null, null, 1507531493, null, null, null], "snoIds": [2362033, 2610722], "sourceKeys": ["X2_Wand_Legendary_Generic_base10", "X2_Wand_Legendary_Generic_base12_Warplans"] }, { "name": "Rotted Effigy", "key": "rotted effigy", "type": "Flail", "image": 1245922636, "variants": [null, 1245922636, 1245922636, null, 1245922636, null, 1245922636, 1245922636], "snoIds": [2396680], "sourceKeys": ["X2_1HFlail_Legendary_Generic_uniq08"] }, { "name": "Wendigo Brand", "key": "wendigo brand", "type": "Ring", "image": 3468537873, "variants": [3468537873, 3468537873, 3468537873, 3468537873, 3468537873, 3468537873, 3468537873, 3468537873], "snoIds": [2538578], "sourceKeys": ["Ring_Unique_Generic_103"] }, { "name": "Cluckonomicon", "key": "cluckonomicon", "type": "Staff", "image": 2226665850, "variants": [2226665850, 2226665850, null, null, null, null, null, null], "snoIds": [2548918], "sourceKeys": ["2HStaff_Unique_AF_001"] }, { "name": "Hecaton Chasm", "key": "hecaton chasm", "type": "Ring", "image": 2882705663, "variants": [null, null, null, null, null, null, null, 2882705663], "snoIds": [2549143], "sourceKeys": ["Ring_Unique_Warlock_003"] }, { "name": "Kabraxis' Will", "key": "kabraxis will", "type": "Legs", "image": 36024343, "variants": [null, null, null, null, null, null, null, 36024343], "snoIds": [2549168], "sourceKeys": ["Pants_Unique_Warlock_001"] }, { "name": "Protean Heart", "key": "protean heart", "type": "Amulet", "image": 2403703950, "variants": [null, null, null, null, null, 2403703950, null, null], "snoIds": [2567890], "sourceKeys": ["Amulet_Unique_Spiritborn_102"] }, { "name": "Eggcecutioner", "key": "eggcecutioner", "type": "Scythe2H", "image": 3062826230, "variants": [null, null, null, null, 3062826230, null, null, null], "snoIds": [2571332], "sourceKeys": ["2HScythe_Unique_AF_001"] }, { "name": "Coop de Gr\xE2ce", "key": "coop de gr ce", "type": "Polearm", "image": 1310402153, "variants": [null, 1310402153, 1310402153, null, null, 1310402153, null, null], "snoIds": [2572424], "sourceKeys": ["2HPolearm_Unique_AF_001"] }, { "name": "Shrouded Gift", "key": "shrouded gift", "type": "Legs", "image": 1845380358, "variants": [null, null, null, 1845380358, null, null, null, null], "snoIds": [2582107], "sourceKeys": ["Pants_Unique_Rogue_001_x2"] }, { "name": "Gift of Frost", "key": "gift of frost", "type": "Boots", "image": 1928117946, "variants": [1928117946, null, null, null, null, null, null, null], "snoIds": [2588103], "sourceKeys": ["Boots_Unique_Sorc_101_x2"] }, { "name": "Doom Cuisses", "key": "doom cuisses", "type": "Legs", "image": 1627367034, "variants": [1627367034, 1997692273, 2062627067, 1528107694, 2666708252, 2566616466, 1485562243, 3696732016], "snoIds": [240831], "sourceKeys": ["Pants_Legendary_Generic_051"] }, { "name": "Archon Armor", "key": "archon armor", "type": "ChestArmor", "image": 2166976325, "variants": [2166976325, 2537301564, 2602236358, 2067716985, 3206317543, 3106225757, 2025171534, 4236341307], "snoIds": [444427], "sourceKeys": ["Chest_Legendary_Generic_056"] }, { "name": "Runic Gloves", "key": "runic gloves", "type": "Gloves", "image": 943322383, "variants": [943322383, 1313647622, 1378582416, 844063043, 1982663601, 1882571815, 801517592, 3012687365], "snoIds": [444429], "sourceKeys": ["Gloves_Legendary_Generic_053"] }, { "name": "Runic Cleats", "key": "runic cleats", "type": "Boots", "image": 4161198287, "variants": [4161198287, 236556230, 301491024, 4061938947, 905572209, 805480423, 4019393496, 1935595973], "snoIds": [444433], "sourceKeys": ["Boots_Legendary_Generic_053"] }, { "name": "Condemnation", "key": "condemnation", "type": "Dagger", "image": 2853628588, "variants": [null, null, null, 2853628588, null, null, null, null], "snoIds": [451091], "sourceKeys": ["1HDagger_Unique_Rogue_001"] }, { "name": "Marauder Axe", "key": "marauder axe", "type": "Axe", "image": 35197500, "variants": [null, 35197500, 35197500, null, 35197500, null, 35197500, 35197500], "snoIds": [592216], "sourceKeys": ["1HAxe_Legendary_Generic_002"] }, { "name": "Molten Lotus", "key": "molten lotus", "type": "Focus", "image": 3014663070, "variants": [3014663070, null, null, null, 3014663070, null, null, 3014663070], "snoIds": [592227], "sourceKeys": ["1HFocus_Legendary_Generic_002"] }, { "name": "Dread Shield", "key": "dread shield", "type": "Shield", "image": 3988898264, "variants": [null, null, null, null, 3988898264, null, 3988898264, null], "snoIds": [592259], "sourceKeys": ["1HShield_Legendary_Generic_003"] }, { "name": "Falconer Axe", "key": "falconer axe", "type": "Axe2H", "image": 1644840209, "variants": [null, 1644840209, 1644840209, null, 1644840209, null, 1644840209, 1644840209], "snoIds": [592294], "sourceKeys": ["2HAxe_Legendary_Generic_002"] }, { "name": "Revenant Bow", "key": "revenant bow", "type": "Bow", "image": 3931493627, "variants": [null, null, null, 3931493627, null, null, null, null], "snoIds": [592296], "sourceKeys": ["2HBow_Legendary_Generic_002"] }, { "name": "Jungle Thorn", "key": "jungle thorn", "type": "Ring", "image": 1903996981, "variants": [1903996981, 1903996981, 1903996981, 1903996981, 1903996981, 1903996981, 1903996981, 1903996981], "snoIds": [592386], "sourceKeys": ["Ring_Legendary_Generic_001"] }, { "name": "Ocelot's Eye", "key": "ocelot s eye", "type": "Amulet", "image": 3125733805, "variants": [3125733805, 3125733805, 3125733805, 3125733805, 3125733805, 3125733805, 3125733805, 3125733805], "snoIds": [592392], "sourceKeys": ["Amulet_Legendary_Generic_001"] }, { "name": "Orphan Maker", "key": "orphan maker", "type": "Crossbow2H", "image": 2644322088, "variants": [null, null, null, 2644322088, null, null, null, null], "snoIds": [1206099], "sourceKeys": ["2HCrossbow_Unique_Rogue_100"] }, { "name": "Barbed Sword", "key": "barbed sword", "type": "Sword", "image": 2397813491, "variants": [2397813491, 2397813491, 2397813491, 2397813491, 2397813491, null, 2397813491, 2397813491], "snoIds": [1266907], "sourceKeys": ["1HSword_Legendary_Generic_008"] }, { "name": "Nimble Staff", "key": "nimble staff", "type": "Staff", "image": 595234016, "variants": [595234016, null, null, null, null, null, null, null], "snoIds": [1267233], "sourceKeys": ["2HStaff_Legendary_Sorcerer_004"] }, { "name": "Seer's Staff", "key": "seer s staff", "type": "Staff", "image": 595234017, "variants": [595234017, null, null, null, null, null, null, null], "snoIds": [1267235], "sourceKeys": ["2HStaff_Legendary_Sorcerer_005"] }, { "name": "Energy Staff", "key": "energy staff", "type": "Staff", "image": 595234018, "variants": [595234018, null, null, null, null, null, null, null], "snoIds": [1267237], "sourceKeys": ["2HStaff_Legendary_Sorcerer_006"] }, { "name": "Dragon Spine", "key": "dragon spine", "type": "Scythe2H", "image": 3890975621, "variants": [null, null, null, null, 3890975621, null, null, null], "snoIds": [1307037], "sourceKeys": ["2HScythe_Legendary_Generic_004"] }, { "name": "Jaguar's Eye", "key": "jaguar s eye", "type": "Amulet", "image": 3125733808, "variants": [3125733808, 3125733808, 3125733808, 3125733808, 3125733808, 3125733808, 3125733808, 3125733808], "snoIds": [1308436], "sourceKeys": ["Amulet_Legendary_Generic_004"] }, { "name": "Vulgar Chain", "key": "vulgar chain", "type": "Amulet", "image": 3125733875, "variants": [3125733875, 3125733875, 3125733875, 3125733875, 3125733875, 3125733875, 3125733875, 3125733875], "snoIds": [1309409], "sourceKeys": ["Amulet_Legendary_Generic_025"] }, { "name": "Monsoon Line", "key": "monsoon line", "type": "Amulet", "image": 3125733878, "variants": [3125733878, 3125733878, 3125733878, 3125733878, 3125733878, 3125733878, 3125733878, 3125733878], "snoIds": [1309415], "sourceKeys": ["Amulet_Legendary_Generic_028"] }, { "name": "Scarred Seal", "key": "scarred seal", "type": "Amulet", "image": 3125733903, "variants": [3125733903, 3125733903, 3125733903, 3125733903, 3125733903, 3125733903, 3125733903, 3125733903], "snoIds": [1309446], "sourceKeys": ["Amulet_Legendary_Generic_030"] }, { "name": "Leonine Loop", "key": "leonine loop", "type": "Ring", "image": 1903997015, "variants": [1903997015, 1903997015, 1903997015, 1903997015, 1903997015, 1903997015, 1903997015, 1903997015], "snoIds": [1309567], "sourceKeys": ["Ring_Legendary_Generic_012"] }, { "name": "Lidless Wall", "key": "lidless wall", "type": "Shield", "image": 3988898267, "variants": [null, null, null, null, 3988898267, null, null, null], "snoIds": [1439542], "sourceKeys": ["1HShield_Unique_Necro_100"] }, { "name": "Dolmen Stone", "key": "dolmen stone", "type": "Amulet", "image": 2403703915, "variants": [null, 2403703915, null, null, null, null, null, null], "snoIds": [1610441], "sourceKeys": ["Amulet_Unique_Druid_100"] }, { "name": "Serrated Axe", "key": "serrated axe", "type": "Axe", "image": 35197533, "variants": [null, 35197533, 35197533, null, 35197533, null, 35197533, 35197533], "snoIds": [1746818], "sourceKeys": ["X1_1HAxe_Legendary_Barb_12"] }, { "name": "Flame Glaive", "key": "flame glaive", "type": "Glaive", "image": 2578341228, "variants": [null, null, null, null, null, 2578341228, null, null], "snoIds": [1788514], "sourceKeys": ["X1_2HGlaive_Legendary_Spiritborn_009"] }, { "name": "Earthbreaker", "key": "earthbreaker", "type": "Ring", "image": 3468537882, "variants": [null, 3468537882, null, null, null, null, null, null], "snoIds": [1881284], "sourceKeys": ["Ring_Unique_Druid_101"] }, { "name": "Twin Strikes", "key": "twin strikes", "type": "Gloves", "image": 3619227779, "variants": [null, null, 3619227779, null, null, null, null, null], "snoIds": [1901746], "sourceKeys": ["Gloves_Unique_Barb_100"] }, { "name": "The Basilisk", "key": "the basilisk", "type": "Staff", "image": 1241072967, "variants": [null, 1241072967, null, null, null, null, null, null], "snoIds": [1944544], "sourceKeys": ["S05_BSK_2HStaff_Unique_Druid_001"] }, { "name": "Mj\xF6lnic Ryng", "key": "mj lnic ryng", "type": "Ring", "image": 3468537843, "variants": [null, 3468537843, null, null, null, null, null, null], "snoIds": [2016139], "sourceKeys": ["Ring_Unique_Druid_102"] }, { "name": "Rook's Dirge", "key": "rook s dirge", "type": "Mace", "image": 254083122, "variants": [254083122, 254083122, 254083122, null, 254083122, null, 254083122, 254083122], "snoIds": [2330523], "sourceKeys": ["X2_1HMace_Legendary_Generic_base11"] }, { "name": "Gastraphetes", "key": "gastraphetes", "type": "Crossbow2H", "image": 3320742276, "variants": [null, null, null, 3320742276, null, null, null, null], "snoIds": [2345679, 2610694], "sourceKeys": ["X2_2HCrossbow_Legendary_Generic_base12", "X2_2HCrossbow_Legendary_Generic_base13_Warplans"] }, { "name": "Foreign Claw", "key": "foreign claw", "type": "Scythe", "image": 2021841707, "variants": [null, null, null, null, 2021841707, null, null, null], "snoIds": [2356540], "sourceKeys": ["X2_1HScythe_Legendary_Generic_base10"] }, { "name": "Noble Chiton", "key": "noble chiton", "type": "Legs", "image": 1043351156, "variants": [1043351156, 1413676395, 1478611189, 944091816, 2082692374, 1982600588, 901546365, 3112716138], "snoIds": [2360477], "sourceKeys": ["X2_Pants_Legendary_Generic_base14"] }, { "name": "Dylithos Rod", "key": "dylithos rod", "type": "Wand", "image": 1507531494, "variants": [1507531494, null, null, null, 1507531494, null, null, null], "snoIds": [2361976], "sourceKeys": ["X2_Wand_Legendary_Generic_base11"] }, { "name": "Goregaze Axe", "key": "goregaze axe", "type": "Axe2H", "image": 886197102, "variants": [null, 886197102, 886197102, null, 886197102, null, 886197102, 886197102], "snoIds": [2379669], "sourceKeys": ["X2_2HAxe_Legendary_Generic_base10"] }, { "name": "Beastbreaker", "key": "beastbreaker", "type": "Flail", "image": 1245922629, "variants": [null, 1245922629, 1245922629, null, 1245922629, null, 1245922629, 1245922629], "snoIds": [2394970], "sourceKeys": ["X2_1HFlail_Legendary_Generic_uniq01"] }, { "name": "Chain Hammer", "key": "chain hammer", "type": "Flail", "image": 1245922632, "variants": [null, 1245922632, 1245922632, null, 1245922632, null, 1245922632, 1245922632], "snoIds": [2394977], "sourceKeys": ["X2_1HFlail_Legendary_Generic_uniq04"] }, { "name": "Skullcracker", "key": "skullcracker", "type": "Flail", "image": 1245922633, "variants": [null, 1245922633, 1245922633, null, 1245922633, null, 1245922633, 1245922633], "snoIds": [2394979, 2610674], "sourceKeys": ["X2_1HFlail_Legendary_Generic_uniq05", "X2_1HFlail_Legendary_Generic_uniq10_Warplans"] }, { "name": "Spiked Flail", "key": "spiked flail", "type": "Flail", "image": 1245922635, "variants": [null, 1245922635, 1245922635, null, 1245922635, null, 1245922635, 1245922635], "snoIds": [2394985], "sourceKeys": ["X2_1HFlail_Legendary_Generic_uniq07"] }, { "name": "Supplication", "key": "supplication", "type": "Sword", "image": 2397813551, "variants": [null, null, null, null, null, null, 2397813551, null], "snoIds": [2439786], "sourceKeys": ["1HSword_Unique_Paladin_001"] }, { "name": "Night Terror", "key": "night terror", "type": "Amulet", "image": 1817871735, "variants": [null, null, null, null, null, null, null, 1817871735], "snoIds": [2549228], "sourceKeys": ["Amulet_Unique_Warlock_003"] }, { "name": "Zeta Khopesh", "key": "zeta khopesh", "type": "Sword", "image": 2397813525, "variants": [2397813525, 2397813525, 2397813525, 2397813525, 2397813525, null, 2397813525, 2397813525], "snoIds": [2552117], "sourceKeys": ["X2_1HSword_Legendary_Generic_uniq19"] }, { "name": "Pact of Bone", "key": "pact of bone", "type": "Ring", "image": 1903997119, "variants": [null, null, null, null, 1903997119, null, null, null], "snoIds": [2587992], "sourceKeys": ["Ring_Unique_Necro_100_x2"] }, { "name": "Red Blessing", "key": "red blessing", "type": "Amulet", "image": 2403703921, "variants": [null, null, null, null, 2403703921, null, null, null], "snoIds": [2589351], "sourceKeys": ["Amulet_Unique_Necro_100_x2"] }, { "name": "Omen of Pain", "key": "omen of pain", "type": "Ring", "image": 3468537842, "variants": [null, null, null, null, 3468537842, null, null, null], "snoIds": [2592146], "sourceKeys": ["Ring_Unique_Necro_102"] }, { "name": "Great Sword", "key": "great sword", "type": "Sword2H", "image": 2193423680, "variants": [null, null, 2193423680, null, 2193423680, null, 2193423680, 2193423680], "snoIds": [143280], "sourceKeys": ["2HSword_Rare_Generic_002"] }, { "name": "The Furnace", "key": "the furnace", "type": "Mace2H", "image": 2591328138, "variants": [null, 2591328138, 2591328138, null, 2591328138, null, 2591328138, 2591328138], "snoIds": [223465, 2587122], "sourceKeys": ["2HMace_Unique_Generic_001", "twoHandMace_uniq21"] }, { "name": "Doom Treads", "key": "doom treads", "type": "Boots", "image": 3981274635, "variants": [3981274635, 56632578, 121567372, 3882015295, 725648557, 625556771, 3839469844, 1755672321], "snoIds": [229467], "sourceKeys": ["Boots_Legendary_Generic_051"] }, { "name": "Doom Casque", "key": "doom casque", "type": "Helm", "image": 2598405507, "variants": [2598405507, 2968730746, 3033665540, 2499146167, 3637746725, 3537654939, 2456600716, 372803193], "snoIds": [229469], "sourceKeys": ["Helm_Legendary_Generic_051"] }, { "name": "Flickerstep", "key": "flickerstep", "type": "Boots", "image": 2103676465, "variants": [2103676465, 2474001704, 2538936498, 2004417125, 3143017683, 3042925897, 1961871674, 4173041447], "snoIds": [291669], "sourceKeys": ["Boots_Unique_Generic_002"] }, { "name": "Fleshrender", "key": "fleshrender", "type": "Mace", "image": 1012726235, "variants": [null, 1012726235, null, null, null, null, null, null], "snoIds": [397700], "sourceKeys": ["1HMace_Unique_Druid_001"] }, { "name": "Archon Helm", "key": "archon helm", "type": "Helm", "image": 900730989, "variants": [900730989, 1271056228, 1335991022, 801471649, 1940072207, 1839980421, 758926198, 2970095971], "snoIds": [444440], "sourceKeys": ["Helm_Legendary_Generic_056"] }, { "name": "Bearded Axe", "key": "bearded axe", "type": "Axe", "image": 35197499, "variants": [null, 35197499, 35197499, null, 35197499, null, 35197499, 35197499], "snoIds": [591438], "sourceKeys": ["1HAxe_Legendary_Generic_001"] }, { "name": "Bone Shield", "key": "bone shield", "type": "Shield", "image": 3988898262, "variants": [null, null, null, null, 3988898262, null, 3988898262, null], "snoIds": [592122], "sourceKeys": ["1HShield_Legendary_Generic_001"] }, { "name": "Crag Hammer", "key": "crag hammer", "type": "Mace", "image": 1012726229, "variants": [1012726229, 1012726229, 1012726229, null, 1012726229, null, 1012726229, 1012726229], "snoIds": [592231], "sourceKeys": ["1HMace_Legendary_Generic_003"] }, { "name": "Spellbinder", "key": "spellbinder", "type": "Wand", "image": 2266174601, "variants": [2266174601, null, null, null, 2266174601, null, null, null], "snoIds": [592270], "sourceKeys": ["1HWand_Legendary_Generic_003"] }, { "name": "Doom Hammer", "key": "doom hammer", "type": "Mace2H", "image": 2591328074, "variants": [null, 2591328074, 2591328074, null, 2591328074, null, 2591328074, 2591328074], "snoIds": [592302], "sourceKeys": ["2HMace_Legendary_Generic_003"] }, { "name": "Spinal Wand", "key": "spinal wand", "type": "Wand", "image": 2266174605, "variants": [2266174605, null, null, null, 2266174605, null, null, null], "snoIds": [1266271], "sourceKeys": ["1HWand_Legendary_Generic_007"] }, { "name": "Enigma Cube", "key": "enigma cube", "type": "FocusBookOffHand", "image": 3014663073, "variants": [3014663073, null, null, null, 3014663073, null, null, 3014663073], "snoIds": [1266829], "sourceKeys": ["1HFocus_Legendary_Generic_005"] }, { "name": "Stormshield", "key": "stormshield", "type": "Shield", "image": 3988898268, "variants": [null, null, null, null, 3988898268, null, 3988898268, null], "snoIds": [1266871], "sourceKeys": ["1HShield_Legendary_Generic_007"] }, { "name": "Bloodsucker", "key": "bloodsucker", "type": "Mace", "image": 1012726232, "variants": [1012726232, 1012726232, 1012726232, null, 1012726232, null, 1012726232, 1012726232], "snoIds": [1267122], "sourceKeys": ["1HMace_Legendary_Generic_006"] }, { "name": "Wolf's Bite", "key": "wolf s bite", "type": "Mace", "image": 1012726233, "variants": [1012726233, 1012726233, 1012726233, null, 1012726233, null, 1012726233, 1012726233], "snoIds": [1267124], "sourceKeys": ["1HMace_Legendary_Generic_007"] }, { "name": "Bonebreaker", "key": "bonebreaker", "type": "Mace2H", "image": 2591328077, "variants": [null, 2591328077, 2591328077, null, 2591328077, null, 2591328077, 2591328077], "snoIds": [1267212], "sourceKeys": ["2HMace_Legendary_Generic_006"] }, { "name": "Fulmination", "key": "fulmination", "type": "Staff", "image": 595234021, "variants": [595234021, null, null, null, null, null, null, null], "snoIds": [1306608], "sourceKeys": ["2HStaff_Legendary_Sorcerer_009"] }, { "name": "Eagle's Eye", "key": "eagle s eye", "type": "Amulet", "image": 3125733809, "variants": [3125733809, 3125733809, 3125733809, 3125733809, 3125733809, 3125733809, 3125733809, 3125733809], "snoIds": [1308443], "sourceKeys": ["Amulet_Legendary_Generic_005"] }, { "name": "Amazon Band", "key": "amazon band", "type": "Ring", "image": 1903997052, "variants": [1903997052, 1903997052, 1903997052, 1903997052, 1903997052, 1903997052, 1903997052, 1903997052], "snoIds": [1311597], "sourceKeys": ["Ring_Legendary_Generic_026"] }, { "name": "Preywatcher", "key": "preywatcher", "type": "Ring", "image": 1903997084, "variants": [1903997084, 1903997084, 1903997084, 1903997084, 1903997084, 1903997084, 1903997084, 1903997084], "snoIds": [1311628], "sourceKeys": ["Ring_Legendary_Generic_035"] }, { "name": "Echo Circle", "key": "echo circle", "type": "Ring", "image": 1903997116, "variants": [1903997116, 1903997116, 1903997116, 1903997116, 1903997116, 1903997116, 1903997116, 1903997116], "snoIds": [1311705], "sourceKeys": ["Ring_Legendary_Generic_044"] }, { "name": "Clamor Core", "key": "clamor core", "type": "Ring", "image": 1903997147, "variants": [1903997147, 1903997147, 1903997147, 1903997147, 1903997147, 1903997147, 1903997147, 1903997147], "snoIds": [1311823], "sourceKeys": ["Ring_Legendary_Generic_052"] }, { "name": "Nettle Mace", "key": "nettle mace", "type": "Mace2H", "image": 2591328107, "variants": [null, 2591328107, 2591328107, null, 2591328107, null, 2591328107, 2591328107], "snoIds": [1703671, 1894950], "sourceKeys": ["X1_2HMace_Legendary_Generic_13", "Merc_Bartering_2HMace_Legendary"] }, { "name": "Jade Glaive", "key": "jade glaive", "type": "Glaive", "image": 2578341227, "variants": [null, null, null, null, null, 2578341227, null, null], "snoIds": [1821789], "sourceKeys": ["X1_2HGlaive_Legendary_Spiritborn_005"] }, { "name": "Flameweaver", "key": "flameweaver", "type": "Gloves", "image": 3169250237, "variants": [3169250237, null, null, null, null, null, null, null], "snoIds": [1895711], "sourceKeys": ["Gloves_Unique_Sorc_101"] }, { "name": "Ebonpiercer", "key": "ebonpiercer", "type": "Amulet", "image": 2403703945, "variants": [null, null, null, null, 2403703945, null, null, null], "snoIds": [1902469], "sourceKeys": ["Amulet_Unique_Necro_101"] }, { "name": "The Unmaker", "key": "the unmaker", "type": "Helm", "image": 3968382723, "variants": [null, null, null, null, 3968382723, null, null, null], "snoIds": [2053186], "sourceKeys": ["Helm_Unique_Necro_101_x1"] }, { "name": "War Javelin", "key": "war javelin", "type": "Polearm", "image": 2665147362, "variants": [null, 2665147362, 2665147362, null, null, 2665147362, null, null], "snoIds": [2345730], "sourceKeys": ["X2_2HPolearm_Legendary_Generic_base12"] }, { "name": "Oikos-Hewer", "key": "oikos hewer", "type": "Axe2H", "image": 886197104, "variants": [null, 886197104, 886197104, null, 886197104, null, 886197104, 886197104], "snoIds": [2345750], "sourceKeys": ["X2_2HAxe_Legendary_Generic_base12"] }, { "name": "Vile Censer", "key": "vile censer", "type": "Flail", "image": 1245922630, "variants": [null, 1245922630, 1245922630, null, 1245922630, null, 1245922630, 1245922630], "snoIds": [2394973], "sourceKeys": ["X2_1HFlail_Legendary_Generic_uniq02"] }, { "name": "Askari Mace", "key": "askari mace", "type": "Mace", "image": 254083123, "variants": [254083123, 254083123, 254083123, null, 254083123, null, 254083123, 254083123], "snoIds": [2397564], "sourceKeys": ["X2_1HMace_Legendary_Generic_base12"] }, { "name": "Argent Veil", "key": "argent veil", "type": "Ring", "image": 2650964165, "variants": [null, null, null, null, null, null, 2650964165, null], "snoIds": [2429563], "sourceKeys": ["Ring_Unique_Paladin_001"] }, { "name": "Sire of Sin", "key": "sire of sin", "type": "Ring", "image": 3468537879, "variants": [null, null, null, null, null, null, null, 3468537879], "snoIds": [2549136], "sourceKeys": ["Ring_Unique_Warlock_002"] }, { "name": "Eye of Baal", "key": "eye of baal", "type": "Focus", "image": 1160822940, "variants": [null, null, null, null, null, null, null, 1160822940], "snoIds": [2549232], "sourceKeys": ["1HFocus_Unique_Warlock_002"] }, { "name": "Widow's Web", "key": "widow s web", "type": "Amulet", "image": 2403703980, "variants": [null, null, null, null, null, 2403703980, null, null], "snoIds": [2567931], "sourceKeys": ["Amulet_Unique_Spiritborn_103"] }, { "name": "Misericorde", "key": "misericorde", "type": "Sword", "image": 2397813491, "variants": [null, null, null, 2397813491, null, null, null, null], "snoIds": [2580898], "sourceKeys": ["1HSword_Unique_Rogue_001_x2"] }, { "name": "The Maestro", "key": "the maestro", "type": "Dagger", "image": 2853628585, "variants": [null, null, null, 2853628585, null, null, null, null], "snoIds": [2582515], "sourceKeys": ["1HDagger_Unique_Rogue_004_x2"] }, { "name": "Molten Band", "key": "molten band", "type": "Ring", "image": 3468537940, "variants": [3468537940, null, null, null, null, null, null, null], "snoIds": [2586233], "sourceKeys": ["Ring_Unique_Sorc_103_x2"] }, { "name": "Levin Grasp", "key": "levin grasp", "type": "Gloves", "image": 1596380387, "variants": [1596380387, null, null, null, null, null, null, null], "snoIds": [2587293], "sourceKeys": ["Gloves_Unique_Sorc_102_x2"] }, { "name": "Doom Armor", "key": "doom armor", "type": "ChestArmor", "image": 3864650843, "variants": [3864650843, 4234976082, 4943580, 3765391503, 609024765, 508932979, 3722846052, 1639048529], "snoIds": [229466], "sourceKeys": ["Chest_Legendary_Generic_051"] }, { "name": "Demolisher", "key": "demolisher", "type": "Mace2H", "image": 1832684935, "variants": [null, 1832684935, 1832684935, null, 1832684935, null, 1832684935, 1832684935], "snoIds": [339141], "sourceKeys": ["2HMace_Rare_Generic_002"] }, { "name": "Hellhammer", "key": "hellhammer", "type": "Mace2H", "image": 2591328072, "variants": [null, null, 2591328072, null, null, null, null, null], "snoIds": [344413], "sourceKeys": ["2HMace_Unique_Barb_001"] }, { "name": "Azurewrath", "key": "azurewrath", "type": "Sword", "image": 2397813517, "variants": [2397813517, 2397813517, 2397813517, 2397813517, 2397813517, null, 2397813517, 2397813517], "snoIds": [359352], "sourceKeys": ["1HSword_Unique_Generic_100"] }, { "name": "Runic Mail", "key": "runic mail", "type": "ChestArmor", "image": 4044574495, "variants": [4044574495, 119932438, 184867232, 3945315155, 788948417, 688856631, 3902769704, 1818972181], "snoIds": [444425], "sourceKeys": ["Chest_Legendary_Generic_053"] }, { "name": "Demonblade", "key": "demonblade", "type": "Sword2H", "image": 2952066817, "variants": [null, null, 2952066817, null, 2952066817, null, 2952066817, 2952066817], "snoIds": [592010], "sourceKeys": ["2HSword_Legendary_Generic_001"] }, { "name": "Battle Bow", "key": "battle bow", "type": "Bow", "image": 3931493626, "variants": [null, null, null, 3931493626, null, null, null, null], "snoIds": [592029], "sourceKeys": ["2HBow_Legendary_Generic_001"] }, { "name": "Dread Mace", "key": "dread mace", "type": "Mace2H", "image": 2591328073, "variants": [null, 2591328073, 2591328073, null, 2591328073, null, 2591328073, 2591328073], "snoIds": [592300], "sourceKeys": ["2HMace_Legendary_Generic_002"] }, { "name": "Stranglers", "key": "stranglers", "type": "Gloves", "image": 1997042409, "variants": [null, null, null, 1997042409, null, null, null, null], "snoIds": [1086324], "sourceKeys": ["Gloves_Cosmetic_Rogue_161_stor"] }, { "name": "Razorplate", "key": "razorplate", "type": "ChestArmor", "image": 1987052673, "variants": [1987052673, 2357377912, 2422312706, 1887793333, 3026393891, 2926302105, 1845247882, 4056417655], "snoIds": [1215065], "sourceKeys": ["Chest_Unique_Generic_100"] }, { "name": "Jade Relic", "key": "jade relic", "type": "Focus", "image": 3014663075, "variants": [3014663075, null, null, null, 3014663075, null, null, 3014663075], "snoIds": [1266838], "sourceKeys": ["1HFocus_Legendary_Generic_007"] }, { "name": "Bone Blade", "key": "bone blade", "type": "Dagger", "image": 2853628587, "variants": [2853628587, 2853628587, null, 2853628587, 2853628587, null, null, 2853628587], "snoIds": [1266975], "sourceKeys": ["1HDagger_Legendary_Generic_005"] }, { "name": "Twin-blade", "key": "twin blade", "type": "Dagger", "image": 2853628589, "variants": [2853628589, 2853628589, null, 2853628589, 2853628589, null, null, 2853628589], "snoIds": [1266989], "sourceKeys": ["1HDagger_Legendary_Generic_007"] }, { "name": "Brilliance", "key": "brilliance", "type": "Staff", "image": 595234020, "variants": [595234020, null, null, null, null, null, null, null], "snoIds": [1306594], "sourceKeys": ["2HStaff_Legendary_Sorcerer_008"] }, { "name": "Corruption", "key": "corruption", "type": "Staff", "image": 595234047, "variants": [595234047, null, null, null, null, null, null, null], "snoIds": [1306653], "sourceKeys": ["2HStaff_Legendary_Sorcerer_012"] }, { "name": "Lich Blade", "key": "lich blade", "type": "Sword", "image": 2397813487, "variants": [2397813487, 2397813487, 2397813487, 2397813487, 2397813487, null, 2397813487, 2397813487], "snoIds": [1307053], "sourceKeys": ["1HSword_Legendary_Generic_004"] }, { "name": "Lion's Eye", "key": "lion s eye", "type": "Amulet", "image": 3125733810, "variants": [3125733810, 3125733810, 3125733810, 3125733810, 3125733810, 3125733810, 3125733810, 3125733810], "snoIds": [1309129], "sourceKeys": ["Amulet_Legendary_Generic_006"] }, { "name": "Hunt Medal", "key": "hunt medal", "type": "Amulet", "image": 3125733879, "variants": [3125733879, 3125733879, 3125733879, 3125733879, 3125733879, 3125733879, 3125733879, 3125733879], "snoIds": [1309444, 2610727], "sourceKeys": ["Amulet_Legendary_Generic_029", "Amulet_Legendary_Generic_031_Warplans"] }, { "name": "Screamseal", "key": "screamseal", "type": "Ring", "image": 1903997121, "variants": [1903997121, 1903997121, 1903997121, 1903997121, 1903997121, 1903997121, 1903997121, 1903997121], "snoIds": [1311815], "sourceKeys": ["Ring_Legendary_Generic_049"] }, { "name": "The Oculus", "key": "the oculus", "type": "Wand", "image": 2266174607, "variants": [2266174607, null, null, null, null, null, null, null], "snoIds": [1439530], "sourceKeys": ["1HWand_Unique_Sorc_101"] }, { "name": "Elder Shiv", "key": "elder shiv", "type": "Dagger", "image": 2853628619, "variants": [2853628619, 2853628619, null, 2853628619, 2853628619, null, null, 2853628619], "snoIds": [1729873], "sourceKeys": ["X1_1HDagger_Legendary_Generic_14"] }, { "name": "Black Rail", "key": "black rail", "type": "Sword", "image": 2397813520, "variants": [2397813520, 2397813520, 2397813520, 2397813520, 2397813520, null, 2397813520, 2397813520], "snoIds": [1760906, 1894954], "sourceKeys": ["X1_1HSword_Legendary_Generic_14", "Merc_Bartering_1HSword_Legendary"] }, { "name": "Elder Mace", "key": "elder mace", "type": "Mace2H", "image": 1175138188, "variants": [null, 1175138188, 1175138188, null, 1175138188, null, 1175138188, 1175138188], "snoIds": [1766948], "sourceKeys": ["X1_2HMace_Legendary_Barb_14"] }, { "name": "Vox Omnium", "key": "vox omnium", "type": "Staff", "image": 1241072967, "variants": [1241072967, null, null, null, null, null, null, null], "snoIds": [1944513], "sourceKeys": ["S05_BSK_2HStaff_Unique_Sorcerer_001"] }, { "name": "Sepazontec", "key": "sepazontec", "type": "Quarterstaff", "image": 518597450, "variants": [null, null, null, null, null, 518597450, null, null], "snoIds": [1987312], "sourceKeys": ["Quarterstaff_Unique_Spiritborn_012_x1"] }, { "name": "Gryphalanx", "key": "gryphalanx", "type": "Polearm", "image": 2665147360, "variants": [null, 2665147360, 2665147360, null, null, 2665147360, null, null], "snoIds": [2342973, 2610700], "sourceKeys": ["X2_2HPolearm_Legendary_Generic_base10", "X2_2HPolearm_Legendary_Generic_base13_Warplans"] }, { "name": "Keen Kopis", "key": "keen kopis", "type": "Sword2H", "image": 2193423712, "variants": [null, null, 2193423712, null, 2193423712, null, 2193423712, 2193423712], "snoIds": [2345778], "sourceKeys": ["X2_2HSword_Legendary_Generic_base11"] }, { "name": "Gravegoods", "key": "gravegoods", "type": "Scythe2H", "image": 3132332514, "variants": [null, null, null, null, 3132332514, null, null, null], "snoIds": [2356290], "sourceKeys": ["X2_2HScythe_Legendary_Generic_base12"] }, { "name": "Spinamikra", "key": "spinamikra", "type": "Mace", "image": 254083121, "variants": [254083121, 254083121, 254083121, null, 254083121, null, 254083121, 254083121], "snoIds": [2379662], "sourceKeys": ["X2_1HMace_Legendary_Generic_base10"] }, { "name": "Spinalonga", "key": "spinalonga", "type": "Mace2H", "image": 1832684966, "variants": [null, 1832684966, 1832684966, null, 1832684966, null, 1832684966, 1832684966], "snoIds": [2379675], "sourceKeys": ["X2_2HMace_Legendary_Generic_base10"] }, { "name": "Skinripper", "key": "skinripper", "type": "Flail", "image": 1245922634, "variants": [null, 1245922634, 1245922634, null, 1245922634, null, 1245922634, 1245922634], "snoIds": [2394981], "sourceKeys": ["X2_1HFlail_Legendary_Generic_uniq06"] }, { "name": "Red Sermon", "key": "red sermon", "type": "Sword2H", "image": 2952066882, "variants": [null, null, null, null, null, null, 2952066882, null], "snoIds": [2445950], "sourceKeys": ["2HSword_Unique_Paladin_002"] }, { "name": "Deathshead", "key": "deathshead", "type": "Mace2H", "image": 2591328111, "variants": [null, 2591328111, 2591328111, null, 2591328111, null, 2591328111, 2591328111], "snoIds": [2543710], "sourceKeys": ["X2_2HMace_Legendary_Generic_uniq17"] }, { "name": "Lurid Pact", "key": "lurid pact", "type": "Ring", "image": 2882705665, "variants": [null, null, null, null, null, null, null, 2882705665], "snoIds": [2547783], "sourceKeys": ["Ring_Unique_Warlock_001"] }, { "name": "Blood Wake", "key": "blood wake", "type": "Boots", "image": 905572209, "variants": [null, null, null, null, 905572209, null, null, null], "snoIds": [2589327], "sourceKeys": ["Boots_Unique_Necro_102"] }, { "name": "Gauntlets", "key": "gauntlets", "type": "Gloves", "image": 2073862459, "variants": [2073862459, 2676050, 1045847964, 769349359, 3797314461, 2102324563, 1464804950, 1922261667], "snoIds": [220047], "sourceKeys": ["Gloves_Magic_Generic_008"] }, { "name": "Windforce", "key": "windforce", "type": "Bow", "image": 3931493633, "variants": [null, null, null, 3931493633, null, null, null, null], "snoIds": [224074], "sourceKeys": ["2HBow_Unique_Rogue_006"] }, { "name": "Skyhunter", "key": "skyhunter", "type": "Bow", "image": 3931493629, "variants": [null, null, null, 3931493629, null, null, null, null], "snoIds": [359743], "sourceKeys": ["2HBow_Unique_Rogue_001"] }, { "name": "Bone Wand", "key": "bone wand", "type": "Wand", "image": 2266174599, "variants": [2266174599, null, null, null, 2266174599, null, null, null], "snoIds": [592006], "sourceKeys": ["1HWand_Legendary_Generic_001"] }, { "name": "Warcaster", "key": "warcaster", "type": "Crossbow2H", "image": 4079385380, "variants": [null, null, null, 4079385380, null, null, null, null], "snoIds": [592062], "sourceKeys": ["2HCrossbow_Legendary_Generic_001"] }, { "name": "War Crest", "key": "war crest", "type": "Polearm", "image": 3423790466, "variants": [null, 3423790466, 3423790466, null, null, 3423790466, null, null], "snoIds": [592071], "sourceKeys": ["2HPolearm_Legendary_Generic_001"] }, { "name": "Siege Bow", "key": "siege bow", "type": "Bow", "image": 3931493628, "variants": [null, null, null, 3931493628, null, null, null, null], "snoIds": [592297], "sourceKeys": ["2HBow_Legendary_Generic_003"] }, { "name": "Cranequin", "key": "cranequin", "type": "Crossbow2H", "image": 4079385382, "variants": [null, null, null, 4079385382, null, null, null, null], "snoIds": [592299], "sourceKeys": ["2HCrossbow_Legendary_Generic_003"] }, { "name": "Blue Rose", "key": "blue rose", "type": "Ring", "image": 3468537845, "variants": [3468537845, null, null, null, null, null, null, null], "snoIds": [1211654], "sourceKeys": ["Ring_Unique_Sorc_100"] }, { "name": "Flamescar", "key": "flamescar", "type": "Wand", "image": 2266174600, "variants": [2266174600, null, null, null, null, null, null, null], "snoIds": [1214792], "sourceKeys": ["1HWand_Unique_Sorc_100"] }, { "name": "Cross Axe", "key": "cross axe", "type": "Crossbow2H", "image": 4079385383, "variants": [null, null, null, 4079385383, null, null, null, null], "snoIds": [1267253], "sourceKeys": ["2HCrossbow_Legendary_Generic_004"] }, { "name": "Runic Orb", "key": "runic orb", "type": "Focus", "image": 3014663072, "variants": [3014663072, null, null, null, 3014663072, null, null, 3014663072], "snoIds": [1305069], "sourceKeys": ["1HFocus_Legendary_Generic_004"] }, { "name": "Lush Cuff", "key": "lush cuff", "type": "Ring", "image": 1903997051, "variants": [1903997051, 1903997051, 1903997051, 1903997051, 1903997051, 1903997051, 1903997051, 1903997051], "snoIds": [1311587], "sourceKeys": ["Ring_Legendary_Generic_025"] }, { "name": "Eaglehorn", "key": "eaglehorn", "type": "Bow", "image": 3931493632, "variants": [null, null, null, 3931493632, null, null, null, null], "snoIds": [1439538], "sourceKeys": ["2HBow_Unique_Rogue_100"] }, { "name": "Soulbrand", "key": "soulbrand", "type": "ChestArmor", "image": 4224498147, "variants": [4224498147, 299856090, 364790884, 4125238807, 968872069, 868780283, 4082693356, 1998895833], "snoIds": [1560871], "sourceKeys": ["Chest_Unique_Generic_101"] }, { "name": "Harpydory", "key": "harpydory", "type": "Staff", "image": 4131558203, "variants": [4131558203, null, null, null, null, null, null, null], "snoIds": [2379647], "sourceKeys": ["X2_2HStaff_Legendary_Sorcerer_base10"] }, { "name": "Dark Howl", "key": "dark howl", "type": "Gloves", "image": 1932781287, "variants": [null, 1932781287, null, null, null, null, null, null], "snoIds": [2570630], "sourceKeys": ["Gloves_Unique_Druid_01_x2"] }, { "name": "Onyx Soul", "key": "onyx soul", "type": "FocusBookOffHand", "image": 3014663072, "variants": [3014663072, null, null, null, null, null, null, null], "snoIds": [2586002], "sourceKeys": ["1HFocus_Unique_Sorc_103_x2"] }, { "name": "Emberfury", "key": "emberfury", "type": "Amulet", "image": 1570652872, "variants": [1570652872, null, null, null, null, null, null, null], "snoIds": [2586393], "sourceKeys": ["Amulet_Unique_Sorc_103_x2"] }, { "name": "Rimeblood", "key": "rimeblood", "type": "Gloves", "image": 3169250237, "variants": [3169250237, null, null, null, null, null, null, null], "snoIds": [2587261], "sourceKeys": ["Gloves_Unique_Sorc_103_x2"] }, { "name": "Deathgrip", "key": "deathgrip", "type": "Gloves", "image": 2466975805, "variants": [null, null, null, null, 2466975805, null, null, null], "snoIds": [2587890], "sourceKeys": ["Gloves_Unique_Necro_104"] }, { "name": "Bludgeon", "key": "bludgeon", "type": "Mace", "image": 254083089, "variants": [254083089, 254083089, 254083089, null, 254083089, null, 254083089, 254083089], "snoIds": [448052], "sourceKeys": ["1HMace_Magic_Barb_Crafted_9"] }, { "name": "Khanjali", "key": "khanjali", "type": "Dagger", "image": 2853628584, "variants": [2853628584, 2853628584, null, 2853628584, 2853628584, null, null, 2853628584], "snoIds": [592224], "sourceKeys": ["1HDagger_Legendary_Generic_002"] }, { "name": "Flammard", "key": "flammard", "type": "Sword", "image": 2397813485, "variants": [2397813485, 2397813485, 2397813485, 2397813485, 2397813485, null, 2397813485, 2397813485], "snoIds": [592263], "sourceKeys": ["1HSword_Legendary_Generic_002"] }, { "name": "Scorpion", "key": "scorpion", "type": "Crossbow2H", "image": 4079385381, "variants": [null, null, null, 4079385381, null, null, null, null], "snoIds": [592298], "sourceKeys": ["2HCrossbow_Legendary_Generic_002"] }, { "name": "Overkill", "key": "overkill", "type": "Mace2H", "image": 2591328078, "variants": [null, null, 2591328078, null, null, null, null, null], "snoIds": [1222182], "sourceKeys": ["2HMace_Unique_Barb_100"] }, { "name": "Rootfist", "key": "rootfist", "type": "Mace", "image": 1012726231, "variants": [1012726231, 1012726231, 1012726231, null, 1012726231, null, 1012726231, 1012726231], "snoIds": [1305027], "sourceKeys": ["1HMace_Legendary_Generic_005"] }, { "name": "Temerity", "key": "temerity", "type": "Legs", "image": 4044736160, "variants": [4044736160, 120094103, 185028897, 3945476820, 789110082, 689018296, 3902931369, 1819133846], "snoIds": [1306326], "sourceKeys": ["Pants_Unique_Generic_100"] }, { "name": "Oblivion", "key": "oblivion", "type": "Staff", "image": 595234019, "variants": [595234019, null, null, null, null, null, null, null], "snoIds": [1306592], "sourceKeys": ["2HStaff_Legendary_Sorcerer_007"] }, { "name": "Faussart", "key": "faussart", "type": "Glaive", "image": 1819698121, "variants": [null, null, null, null, null, 1819698121, null, null], "snoIds": [2345684], "sourceKeys": ["X2_2HGlaive_Legendary_Spiritborn_base11"] }, { "name": "Spathion", "key": "spathion", "type": "Sword2H", "image": 2193423713, "variants": [null, null, 2193423713, null, 2193423713, null, 2193423713, 2193423713], "snoIds": [2345767, 2610710], "sourceKeys": ["X2_2HSword_Legendary_Generic_base12", "X2_2HSword_Legendary_Generic_base13_Warplans"] }, { "name": "Orsivane", "key": "orsivane", "type": "Mace", "image": 1012726266, "variants": [1012726266, null, null, null, null, null, null, null], "snoIds": [2463632], "sourceKeys": ["1HMace_Unique_Sorc_100"] }, { "name": "Dawnfire", "key": "dawnfire", "type": "Gloves", "image": 1835017370, "variants": [null, null, null, null, null, null, 1835017370, null], "snoIds": [2474458], "sourceKeys": ["Gloves_Unique_Paladin_003"] }, { "name": "Sunbrand", "key": "sunbrand", "type": "Flail", "image": 1245922631, "variants": [null, null, null, null, null, null, 1245922631, null], "snoIds": [2513539], "sourceKeys": ["1HFlail_Unique_Paladin_004"] }, { "name": "Jambiya", "key": "jambiya", "type": "Dagger", "image": 2853628583, "variants": [2853628583, 2853628583, null, 2853628583, 2853628583, null, null, 2853628583], "snoIds": [591974], "sourceKeys": ["1HDagger_Legendary_Generic_001"] }, { "name": "Parashu", "key": "parashu", "type": "Axe2H", "image": 1644840208, "variants": [null, 1644840208, 1644840208, null, 1644840208, null, 1644840208, 1644840208], "snoIds": [592018], "sourceKeys": ["2HAxe_Legendary_Generic_001"] }, { "name": "Bullova", "key": "bullova", "type": "Axe", "image": 35197501, "variants": [null, 35197501, 35197501, null, 35197501, null, 35197501, 35197501], "snoIds": [592219], "sourceKeys": ["1HAxe_Legendary_Generic_003"] }, { "name": "Sagaris", "key": "sagaris", "type": "Axe", "image": 3571521691, "variants": [null, 3571521691, 3571521691, null, 3571521691, null, 3571521691, 3571521691], "snoIds": [2334151, 2610670], "sourceKeys": ["X2_1HAxe_Legendary_Generic_base12", "X2_1HAxe_Legendary_Generic_base13_Warplans"] }, { "name": "Falkata", "key": "falkata", "type": "Sword", "image": 2397813550, "variants": [2397813550, 2397813550, 2397813550, 2397813550, 2397813550, null, 2397813550, 2397813550], "snoIds": [2361970, 2611046], "sourceKeys": ["X2_1HSword_Legendary_Generic_base12", "X2_1HSword_Legendary_Generic_base13_Warplans"] }, { "name": "Arcadia", "key": "arcadia", "type": "Legs", "image": 76202352, "variants": [null, null, null, null, null, null, 76202352, null], "snoIds": [2479864], "sourceKeys": ["Pants_Unique_Paladin_002"] }, { "name": "In-Geom", "key": "in geom", "type": "Sword", "image": 2397813558, "variants": [2397813558, 2397813558, 2397813558, 2397813558, 2397813558, null, 2397813558, 2397813558], "snoIds": [2587137, 2647158], "sourceKeys": ["sword_uniq29", "1HSword_Unique_Generic_103"] }, { "name": "Stealth", "key": "stealth", "type": "ChestArmor", "image": 912326781, "variants": [912326781, 3136107668, 4179279582, 3902780977, 2635778783, 940788885, 777879142, 1235335859], "snoIds": [2661619], "sourceKeys": ["Runeword_Stealth"] }, { "name": "Hammer", "key": "hammer", "type": "Mace2H", "image": 1832684934, "variants": [null, 1832684934, 1832684934, null, 1832684934, null, 1832684934, null], "snoIds": [216114], "sourceKeys": ["Mace2H_Normal_Barb_001"] }, { "name": "Cudgel", "key": "cudgel", "type": "Mace2H", "image": 1832684934, "variants": [null, 1832684934, 1832684934, null, 1832684934, null, 1832684934, 1832684934], "snoIds": [459842], "sourceKeys": ["2HMace_Rare_Druid_Crafted_17"] }, { "name": "Reaper", "key": "reaper", "type": "Scythe", "image": 2021841677, "variants": [null, null, null, null, 2021841677, null, null, null], "snoIds": [494013], "sourceKeys": ["1HScythe_Rare_Necro_Crafted_21"] }, { "name": "Spinal", "key": "spinal", "type": "Sword2H", "image": 2952066820, "variants": [null, null, 2952066820, null, 2952066820, null, 2952066820, 2952066820], "snoIds": [1307050], "sourceKeys": ["2HSword_Legendary_Generic_004"] }, { "name": "Choker", "key": "choker", "type": "Amulet", "image": 3125733813, "variants": [3125733813, 3125733813, 3125733813, 3125733813, 3125733813, 3125733813, 3125733813, 3125733813], "snoIds": [1309356], "sourceKeys": ["Amulet_Legendary_Generic_009"] }, { "name": "Circle", "key": "circle", "type": "Ring", "image": 1903997112, "variants": [1903997112, 1903997112, 1903997112, 1903997112, 1903997112, 1903997112, 1903997112, 1903997112], "snoIds": [1311638], "sourceKeys": ["Ring_Legendary_Generic_040"] }, { "name": "Xiphos", "key": "xiphos", "type": "Sword", "image": 1639170378, "variants": [1639170378, 1639170378, 1639170378, 1639170378, 1639170378, null, 1639170378, 1639170378], "snoIds": [2275412], "sourceKeys": ["X2_1HSword_Legendary_Generic_base10"] }, { "name": "Enigma", "key": "enigma", "type": "ChestArmor", "image": 912326781, "variants": [912326781, 3136107668, 4179279582, 3902780977, 2635778783, 940788885, 777879142, 1235335859], "snoIds": [2676290], "sourceKeys": ["Runeword_Enigma"] }, { "name": "Spirit", "key": "spirit", "type": "Sword", "image": 1639170345, "variants": [1639170345, 1639170345, 1639170345, 1639170345, 1639170345, null, 1639170345, 1639170345], "snoIds": [2678632], "sourceKeys": ["Runeword_Spirit_1HSword"] }, { "name": "Spirit", "key": "spirit", "type": "Axe", "image": 3571521658, "variants": [null, 3571521658, 3571521658, null, 3571521658, null, 3571521658, 3571521658], "snoIds": [2685703], "sourceKeys": ["Runeword_Spirit_Axe"] }, { "name": "Spirit", "key": "spirit", "type": "FocusBookOffHand", "image": 2256019932, "variants": [2256019932, null, null, null, 2256019932, null, null, 2256019932], "snoIds": [2685705], "sourceKeys": ["Runeword_Spirit_FocusBookOffHand"] }, { "name": "Relic", "key": "relic", "type": "Focus", "image": 2314865143, "variants": [2314865143, null, null, null, null, null, null, 2314865143], "snoIds": [459860], "sourceKeys": ["1HFocus_Rare_Sorc_Crafted_33"] }, { "name": "Vajra", "key": "vajra", "type": "Focus", "image": 3014663071, "variants": [3014663071, null, null, null, 3014663071, null, null, 3014663071], "snoIds": [592228], "sourceKeys": ["1HFocus_Legendary_Generic_003"] }, { "name": "Aegis", "key": "aegis", "type": "Shield", "image": 3988898263, "variants": [null, null, null, null, 3988898263, null, 3988898263, null], "snoIds": [592242], "sourceKeys": ["1HShield_Legendary_Generic_002"] }, { "name": "Sparr", "key": "sparr", "type": "Scythe2H", "image": 3890975620, "variants": [null, null, null, null, 3890975620, null, null, null], "snoIds": [592306], "sourceKeys": ["2HScythe_Legendary_Generic_003"] }, { "name": "Chain", "key": "chain", "type": "Amulet", "image": 3125733837, "variants": [3125733837, 3125733837, 3125733837, 3125733837, 3125733837, 3125733837, 3125733837, 3125733837], "snoIds": [1309365], "sourceKeys": ["Amulet_Legendary_Generic_010"] }, { "name": "Elegy", "key": "elegy", "type": "Sword", "image": 2397813552, "variants": [null, null, null, null, null, null, null, 2397813552], "snoIds": [2548620], "sourceKeys": ["1HSword_Unique_Warlock_001"] }, { "name": "Sica", "key": "sica", "type": "Dagger", "image": 2853628585, "variants": [2853628585, 2853628585, null, 2853628585, 2853628585, null, null, 2853628585], "snoIds": [592225], "sourceKeys": ["1HDagger_Legendary_Generic_003"] }, { "name": "Coil", "key": "coil", "type": "Ring", "image": 1903996984, "variants": [1903996984, 1903996984, 1903996984, 1903996984, 1903996984, 1903996984, 1903996984, 1903996984], "snoIds": [592389], "sourceKeys": ["Ring_Legendary_Generic_004"] }, { "name": "Ward", "key": "ward", "type": "Amulet", "image": 3125733871, "variants": [3125733871, 3125733871, 3125733871, 3125733871, 3125733871, 3125733871, 3125733871, 3125733871], "snoIds": [1309401], "sourceKeys": ["Amulet_Legendary_Generic_021"] }, { "name": "Hoop", "key": "hoop", "type": "Ring", "image": 1903997047, "variants": [1903997047, 1903997047, 1903997047, 1903997047, 1903997047, 1903997047, 1903997047, 1903997047], "snoIds": [1311624], "sourceKeys": ["Ring_Legendary_Generic_034"] }, { "name": "Rain", "key": "rain", "type": "ChestArmor", "image": 912326781, "variants": [912326781, 3136107668, 4179279582, 3902780977, 2635778783, 940788885, 777879142, 1235335859], "snoIds": [2683409], "sourceKeys": ["Runeword_Rain"] }, { "name": "Edge", "key": "edge", "type": "Axe2H", "image": 886197069, "variants": [null, 886197069, 886197069, null, 886197069, null, 886197069, 886197069], "snoIds": [2686237], "sourceKeys": ["Runeword_Edge_Axe2H"] }, { "name": "Edge", "key": "edge", "type": "Sword2H", "image": 2193423679, "variants": [null, null, 2193423679, null, 2193423679, null, 2193423679, 2193423679], "snoIds": [2686242], "sourceKeys": ["Runeword_Edge_Sword2H"] }] };
var classes = { sorcerer: 0, druid: 1, barbarian: 2, rogue: 3, necromancer: 4, spiritborn: 5, paladin: 6, warlock: 7 };
var normalizeItemName = (s) => String(s || "").replace(/&#0?39;|&apos;|’/g, "'").replace(/&amp;/g, "&").replace(/\s*#\d+\s*$/, "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
var memo = /* @__PURE__ */ new Map();
function resolveItemIcon(p, classId) {
  if (p.id) return resolveProductIcon(p);
  const cacheKey = [classId, p.cid, p.categoryId, p.identity, p.name].join("|");
  if (memo.has(cacheKey)) return memo.get(cacheKey);
  let name = normalizeItemName(Number(p.categoryId) === 1943 ? p.identity || p.name : p.name);
  for (const a of library.reviewed.filter((a2) => String(a2.cid) === String(p.cid))) name = (" " + name + " ").replaceAll(" " + normalizeItemName(a.alias) + " ", " " + normalizeItemName(a.name) + " ").trim();
  for (const [a, b] of Object.entries(library.aliases)) name = (" " + name + " ").replaceAll(" " + a + " ", " " + b + " ").trim();
  name = (" " + name + " ").replaceAll(" dom gauntlets ", " doom gauntlets ").replaceAll(" dm gauntlets ", " doom gauntlets ").trim();
  const types = library.cidTypes[p.cid];
  const cls = classes[classId];
  let hits = library.entries.filter((e) => !["gauntlets", "gloves", "boots", "pants", "helm", "sword", "axe", "mace", "staff", "ring", "amulet", "shield", "wand", "focus", "bow"].includes(e.key) && (Number(p.categoryId) === 1943 || !e.sourceKeys.some((k) => k.startsWith("Runeword_"))) && (!types || types.includes(e.type)) && (Number(p.categoryId) === 1943 ? name === e.key : (" " + name + " ").includes(" " + e.key + " ")));
  let result = null;
  if (hits.length) {
    const length = hits[0].key.length;
    hits = hits.filter((e) => e.key.length === length);
    const hash = (e) => e.variants[cls] || e.image;
    const hashes = new Set(hits.map(hash));
    if (hashes.size === 1) {
      const e = hits[0];
      result = { name: e.name, type: e.type, variants: e.variants, hash: hash(e), src: "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/gear-icon-" + hash(e) + ".webp" };
    }
  }
  memo.set(cacheKey, result);
  return result;
}
var verifiedProductIcons = { "188030639": {"name": "ELEMENTALIST&#039;S RING #45693229", "image": "https://assets.mmoexp.com/images/202612/33b50e1d41b3da8a8d8d7889d88e6bcf3b6e6944.png", "hash": 1903997019, "cid": 1891, "categoryId": 1887, "src": "data:image/webp;base64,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"}, "170009557": { "name": "BLOOD BILING DOM TREADS #43164955", "image": "https://assets.mmoexp.com/images/202609/847821bb3af185b903080b25454a790e78202d65.png", "hash": 121567372, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1901, "categoryId": 1887 }, "170230489": { "name": "BONEWEAVE HELM OF IMMOLATION #43272239", "image": "https://assets.mmoexp.com/images/202609/45dd4bb5e9addcd60dc0ff8b3569df492e6862c8.png", "hash": 2430325015, "evidence": "Manually visually compared original listing screenshot 170230489_extra.png against all 8 standalone Maxroll variants in extra-compare-1.jpg. Matching shape/detail: spiked round metal mask and red central marking. Class-index 7 describes artwork only, not inferred item eligibility.", "cid": 5221, "categoryId": 5221 }, "180414071": { "name": "GODSLAYER CROWN #44017793", "image": "https://assets.mmoexp.com/images/202610/3f6c62beed8108e453a0098d0ef2346257ddc7ba.png", "hash": 360960033, "evidence": "Manually visually compared original listing screenshot 180414071_extra.png against all 8 standalone Maxroll variants in extra-compare-6.jpg. Matching shape/detail: horned brown-and-gold masked helm. Class-index 0 describes artwork only, not inferred item eligibility.", "cid": 1949, "categoryId": 1943 }, "184106635": { "name": "TIDAL SOVEREIGN GREAVES #44095865", "image": "https://assets.mmoexp.com/images/202610/c3f0a29e096dd1f518898abcc2aa70e4d88cc4f9.png", "hash": 481414676, "evidence": "Blind template matching, then human comparison against original full screenshot on 2026-11-19; low-margin Boneweave Treads manually confirmed, not auto-approved.", "cid": 1901, "categoryId": 1887 }, "184531457": { "name": "STEADFAST BERSERKER&#039;S WARLORD LEG PLATES #44292939", "image": "https://assets.mmoexp.com/images/202610/36835f1e164c763c4c53389a2e498b93144538df.png", "hash": 1639210194, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1899, "categoryId": 1887 }, "184580989": { "name": "ACCELERATING PRIMAL GAUNTLETS #44317981", "image": "https://assets.mmoexp.com/images/202610/325059d685bac21d90bffa6ba94ed884f237b8b1.png", "hash": 955165543, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "184663845": { "name": "ACCELERATING PRIMAL GAUNTLETS #44351649", "image": "https://assets.mmoexp.com/images/202610/8c5774a65a23d534c6efdda879c8fefe5075322d.png", "hash": 3616027890, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "184719821": { "name": "BLOOD BOILING BONEWEAVE FAULDS #44380123", "image": "https://assets.mmoexp.com/images/202610/f4e7e3b5b7a8971d2e80dac5f25fdc38cc125e75.png", "hash": 4120148889, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1899, "categoryId": 1887 }, "184719837": { "name": "BLOOD BOILING ADVENTURER&#039;S BOOTS #44380131", "image": "https://assets.mmoexp.com/images/202610/b3ade91010af6f011e013322822d442753818276.png", "hash": 3004686532, "evidence": "Blind template matching, then human comparison against original full screenshot on 2026-11-19; low-margin Boneweave Treads manually confirmed, not auto-approved.", "cid": 1901, "categoryId": 1887 }, "184719845": { "name": "STICKER THOUGHT BONEWEAVE TREADS #44380135", "image": "https://assets.mmoexp.com/images/202610/bac130f398929685e4a0999b07eb5df2da8b212a.png", "hash": 2179089194, "evidence": "Blind template matching, then human comparison against original full screenshot on 2026-11-19; low-margin Boneweave Treads manually confirmed, not auto-approved.", "cid": 1901, "categoryId": 1887 }, "184719881": { "name": "GHOSTWALKER WARLORD BOOTS #44380153", "image": "https://assets.mmoexp.com/images/202610/1c21573ad264e2af044bdd3114bedcb525ff354d.png", "hash": 2359012846, "evidence": "Blind template matching, then human comparison against original full screenshot on 2026-11-19; low-margin Boneweave Treads manually confirmed, not auto-approved.", "cid": 1901, "categoryId": 1887 }, "184719885": { "name": "APHOTIC ADVENTURER&#039;S BOOTS #44380155", "image": "https://assets.mmoexp.com/images/202610/0336f9eeba981c21fbeffbabe947ed72767caece.png", "hash": 3004686532, "evidence": "Blind template matching, then human comparison against original full screenshot on 2026-11-19; low-margin Boneweave Treads manually confirmed, not auto-approved.", "cid": 1901, "categoryId": 1887 }, "184719893": { "name": "PRIMAL SABATONS OF DOMINANCE #44380159", "image": "https://assets.mmoexp.com/images/202610/a401099a945de5d9a31e99485f0a7c750a6dde25.png", "hash": 2538936498, "evidence": "Blind template matching, then human comparison against original full screenshot on 2026-11-19; low-margin Boneweave Treads manually confirmed, not auto-approved.", "cid": 1901, "categoryId": 1887 }, "184949337": { "name": "DEMONIC RUNIC GLOVES #44468133", "image": "https://assets.mmoexp.com/images/202610/0e21905fdfba6a359e044074b0fe011afe5b3a6e.png", "hash": 3012687365, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "185092635": { "name": "ACCELERATING PRIMAL GAUNTLETS #44539009", "image": "https://assets.mmoexp.com/images/202610/89f18c708770f92dfaa47e15eff40153b4c9ab2e.png", "hash": 955165543, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "185281879": { "name": "CONCEITED BONEWEAVE GAUNTLETS #44633951", "image": "https://assets.mmoexp.com/images/202610/527253004576838abaadfaa253d3fddc94404a9e.png", "hash": 3256180586, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "185282643": { "name": "BLOOD BOILING SOVEREIGN MAIL #44634333", "image": "https://assets.mmoexp.com/images/202610/fbc60dada14f238c6cc07ef6b45f7c470606e36e.png", "hash": 364790884, "evidence": "Manually visually compared original listing screenshot 185282643_extra.png against all 8 standalone Maxroll variants in extra-compare-3.jpg. Matching shape/detail: fur-lined shoulders and circular silver chest plate. Class-index 2 describes artwork only, not inferred item eligibility.", "cid": 1895, "categoryId": 1887 }, "185502951": { "name": "APHOTIC PRIMAL BREASTPLATE #44718999", "image": "https://assets.mmoexp.com/images/202610/4db8547c41468480b4760df66fbe4e51f360861a.png", "hash": 4056417655, "evidence": "Manually visually compared original listing screenshot 185502951_extra.png against all 8 standalone Maxroll variants in extra-compare-2.jpg. Matching shape/detail: asymmetric spiked black breastplate with skull belt. Class-index 7 describes artwork only, not inferred item eligibility.", "cid": 1895, "categoryId": 1887 }, "185510351": { "name": "DOOM GAUNTLETS OF FRENZIED NSLAUGHT #44722729", "image": "https://assets.mmoexp.com/images/202610/5c0afad6066af23e184bbf2f6e7a4a781eae7074.png", "hash": 2832763713, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "185676319": { "name": "CONCEITED BONEWEAVE GAUNTLETS #44802595", "image": "https://assets.mmoexp.com/images/202610/f1b88c44e378bbacb0c7df439df6735562c4ac4c.png", "hash": 595318239, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "185763767": { "name": "BONEWEAVE GAUNTLETS F ELUSIVE MENACE #44845245", "image": "https://assets.mmoexp.com/images/202610/aa9335f667a14183f5e96e25ff00ae5bbfdddfde.png", "hash": 2820920553, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "185917319": { "name": "NEEDLEFLARE BONEWEAVE GAUNTLETS #44921461", "image": "https://assets.mmoexp.com/images/202610/a20921516648cada4f3af83869e70e174c7b47fb.jpg", "hash": 595318239, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "185952195": { "name": "TORMENTOR&#039;S SOVEREIGN VAMBRACES #44938899", "image": "https://assets.mmoexp.com/images/202610/fd6a0148d8e344d3a8807d0ab4e1d32c364970db.png", "hash": 3192611017, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "186322791": { "name": "BLOOD BOILING WARLORD GREATHELM #45070595", "image": "https://assets.mmoexp.com/images/202610/750e1af1d084f73bf1dc401237096d76205a2354.png", "hash": 2610248667, "evidence": "Manually visually compared original listing screenshot 186322791_extra.png against all 8 standalone Maxroll variants in extra-compare-0.jpg. Matching shape/detail: spiked dark face mask with circular mouth opening. Class-index 7 describes artwork only, not inferred item eligibility.", "cid": 5221, "categoryId": 5221 }, "186809869": { "name": "ELUDING ARCHON GREAVES #45293045", "image": "https://assets.mmoexp.com/images/202610/9eedabd22444b26de7a2ef1366aae0c101e97213.png", "hash": 57997803, "evidence": "Blind template matching, then human comparison against original full screenshot on 2026-11-19; low-margin Boneweave Treads manually confirmed, not auto-approved.", "cid": 1901, "categoryId": 1887 }, "186810021": { "name": "AGILE RUNIC CLEATS #45293121", "image": "https://assets.mmoexp.com/images/202610/32d65f7f5975afd67f819b95b25d04e914b2f165.png", "hash": 1935595973, "evidence": "Manually visually compared original listing screenshot 186810021_extra.png against all 8 standalone Maxroll variants in extra-compare-4.jpg. Matching shape/detail: black long boots with angular folded tops. Class-index 7 describes artwork only, not inferred item eligibility.", "cid": 1901, "categoryId": 1887 }, "187109263": { "name": "TEMERITY #45422193", "image": "https://assets.mmoexp.com/images/202611/a11b18f7008c4577d28978f50e3f2c740cbedf07.jpg", "hash": 1819133846, "evidence": "Manually visually compared original listing screenshot 187109263_extra.png against all 8 standalone Maxroll variants in extra-compare-7.jpg. Matching shape/detail: green draped skirt with bones and skull belt. Class-index 7 describes artwork only, not inferred item eligibility.", "cid": 5221, "categoryId": 5221 }, "187109619": { "name": "ARCHON GREAVES OF CAUTERIZATION #45422371", "image": "https://assets.mmoexp.com/images/202611/d884ffb6bbba35f86aa657aab7e466c35761b0ca.jpg", "hash": 57997803, "evidence": "Manually visually compared original listing screenshot 187109619_extra.png against all 8 standalone Maxroll variants in extra-compare-5.jpg. Matching shape/detail: gold knee guards and exposed claw-shaped toes. Class-index 7 describes artwork only, not inferred item eligibility.", "cid": 5221, "categoryId": 5221 }, "187322853": { "name": "PAINGORGER&#039;S GAUNTLETS #45513049", "image": "https://assets.mmoexp.com/images/202611/d4a9604ea66323fa2688f425be89c9b2c31a16fa.jpg", "imageSha256": "caab275bc7b807d2cf2e6cabab9ce2f6bab20f0214055edb7fe577a4eced9bb1", "hash": 2721661213, "evidence": "Manually compared archived listing icon to class variants; specifics.json and specific-1.jpg on 2026-11-25", "cid": 1953, "categoryId": 1943 }, "187323789": { "name": "PAINGORGER&#039;S GAUNTLETS #45513519", "image": "https://assets.mmoexp.com/images/202611/3715517f7140f4b9661271f05f02a9f885ef884c.jpg", "imageSha256": "1041d936c72d1fbe6c5028533e06a6835ea9653f5a36bc7cc3777053c53a50e6", "hash": 595318239, "evidence": "Manually compared archived listing icon to class variants; specifics.json and specific-1.jpg on 2026-11-25", "cid": 1953, "categoryId": 1943 }, "187482641": { "name": "VANQUISHING EXCEPTIONAL GLOVES #45588475", "image": "https://assets.mmoexp.com/images/202611/b3d0c55b0062c51548f1e724169a3a5077c85187.png", "hash": 2703581493, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "187482893": { "name": "STEADFAST BERSERKER&#039;S WARLORD LEG PLATES #45588601", "image": "https://assets.mmoexp.com/images/202611/6bffb7712a7b3e6c68b0df6bb47387345a724701.png", "hash": 5105245, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1899, "categoryId": 1887 }, "187482909": { "name": "EMBATTLED EXCEPTIONAL LEGGINGS #45588609", "image": "https://assets.mmoexp.com/images/202611/bc425fba35464a2b9baf9c23f01b4f0f2cb64be9.png", "hash": 1933444847, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1899, "categoryId": 1887 }, "187546043": { "name": "CREMATOR&#039;S SOVEREIGN VAMBRACES #45617133", "image": "https://assets.mmoexp.com/images/202611/72828bce4a42659b379734a0cfd0d6ff0f5d1530.png", "hash": 3192611017, "evidence": "Original supplier screenshot visually compared with independent Maxroll variants on 2026-11-19", "cid": 1897, "categoryId": 1887 }, "187566667": { "name": "GODSLAYER CROWN #45626901", "image": "https://assets.mmoexp.com/images/202611/01ea5519d1ec28f887497b8d59500c843f7d3bfd.png", "imageSha256": "88175ee110c71a589f80438cfb819b7a3159d812ccf0036293ba6967a86ba839", "hash": 2430325015, "evidence": "Manually compared archived listing icon to class variants; specifics.json and specific-1.jpg on 2026-11-25", "cid": 1949, "categoryId": 1943 }, "187567947": { "name": "TEMERITY #45628033", "image": "https://assets.mmoexp.com/images/202611/efa036eca6c45b17a8b18df3c3c374198bb89dfd.png", "imageSha256": "46559e978a6f628a6f63a402b9da5aefbe5dd4047938b2cab9593bf06b5b6d3d", "hash": 1819133846, "evidence": "Manually compared archived listing icon to class variants; specifics.json and specific-1.jpg on 2026-11-25", "cid": 1955, "categoryId": 1943 } };
var appearanceData = { "records": [["unique", "Gloves", "Fists of Fate", null, [186283], ["Gloves_Unique_Generic_002"]], ["unique", "Boots", "Penitent Greaves", null, [208264], ["Boots_Unique_Generic_001"]], ["unique", "Axe", "The Butcher's Cleaver", 35197506, [223287], ["1HAxe_Unique_Generic_001"]], ["unique", "Mace2H", "The Furnace", 2591328138, [223465], ["2HMace_Unique_Generic_001"]], ["unique", "Bow", "Windforce", 3931493633, [224074], ["2HBow_Unique_Rogue_006"]], ["legendary", "ChestArmor", "Doom Armor", null, [229466], ["Chest_Legendary_Generic_051"]], ["legendary", "Boots", "Doom Treads", null, [229467], ["Boots_Legendary_Generic_051"]], ["legendary", "Gloves", "Doom Gauntlets", null, [229468], ["Gloves_Legendary_Generic_051"]], ["legendary", "Helm", "Doom Casque", null, [229469], ["Helm_Legendary_Generic_051"]], ["legendary", "Boots", "Boneweave Treads", null, [229473], ["Boots_Legendary_Generic_050"]], ["legendary", "Gloves", "Boneweave Gauntlets", null, [229474], ["Gloves_Legendary_Generic_050"]], ["legendary", "Helm", "Boneweave Helm", null, [229475], ["Helm_Legendary_Generic_050"]], ["legendary", "ChestArmor", "Boneweave Armor", null, [229476], ["Chest_Legendary_Generic_050"]], ["legendary", "Legs", "Boneweave Faulds", null, [240222], ["Pants_Legendary_Generic_050"]], ["legendary", "Legs", "Doom Cuisses", null, [240831], ["Pants_Legendary_Generic_051"]], ["unique", "Sword2H", "Fields of Crimson", 2952066818, [291609], ["2HSword_Unique_Barb_002"]], ["unique", "Boots", "Flickerstep", null, [291669], ["Boots_Unique_Generic_002"]], ["unique", "Gloves", "Gohr's Devastating Grips", 3436104238, [300735], ["Gloves_Unique_Barb_001"]], ["unique", "Mace2H", "Hellhammer", 2591328072, [344413], ["2HMace_Unique_Barb_001"]], ["unique", "Staff", "Greatstaff of the Crone", 445847391, [354700], ["2HStaff_Unique_Druid_001"]], ["unique", "Axe2H", "Ancients' Oath", 1644840210, [356745], ["2HAxe_Unique_Barb_001"]], ["unique", "ChestArmor", "Mad Wolf's Glee", null, [357812], ["Chest_Unique_Druid_002"]], ["unique", "Sword", "Azurewrath", 2397813517, [359352], ["1HSword_Unique_Generic_100"]], ["unique", "Bow", "Skyhunter", 3931493629, [359743], ["2HBow_Unique_Rogue_001"]], ["unique", "Mace", "Fleshrender", 1012726235, [397700], ["1HMace_Unique_Druid_001"]], ["unique", "ChestArmor", "Raiment of the Infinite", null, [418017], ["Chest_Unique_Sorc_002"]], ["legendary", "ChestArmor", "Warlord Plate", null, [421527], ["Chest_Legendary_Generic_052"]], ["legendary", "Boots", "Warlord Boots", null, [421529], ["Boots_Legendary_Generic_052"]], ["legendary", "Gloves", "Warlord Gauntlets", null, [421532], ["Gloves_Legendary_Generic_052"]], ["legendary", "Helm", "Warlord Greathelm", null, [421533], ["Helm_Legendary_Generic_052"]], ["legendary", "Legs", "Warlord Leg Plates", null, [421568], ["Pants_Legendary_Generic_052"]], ["legendary", "Helm", "Runic Skullcap", null, [424852], ["Helm_Legendary_Generic_053"]], ["legendary", "ChestArmor", "Runic Mail", null, [444425], ["Chest_Legendary_Generic_053"]], ["legendary", "ChestArmor", "Primal Breastplate", null, [444426], ["Chest_Legendary_Generic_054"]], ["legendary", "ChestArmor", "Archon Armor", null, [444427], ["Chest_Legendary_Generic_056"]], ["legendary", "ChestArmor", "Sovereign Mail", null, [444428], ["Chest_Legendary_Generic_055"]], ["legendary", "Gloves", "Runic Gloves", null, [444429], ["Gloves_Legendary_Generic_053"]], ["legendary", "Gloves", "Primal Gauntlets", null, [444430], ["Gloves_Legendary_Generic_054"]], ["legendary", "Gloves", "Sovereign Vambraces", null, [444431], ["Gloves_Legendary_Generic_055"]], ["legendary", "Gloves", "Archon Gauntlets", null, [444432], ["Gloves_Legendary_Generic_056"]], ["legendary", "Boots", "Runic Cleats", null, [444433], ["Boots_Legendary_Generic_053"]], ["legendary", "Boots", "Primal Sabatons", null, [444434], ["Boots_Legendary_Generic_054"]], ["legendary", "Boots", "Sovereign Greaves", null, [444435], ["Boots_Legendary_Generic_055"]], ["legendary", "Boots", "Archon Greaves", null, [444436], ["Boots_Legendary_Generic_056"]], ["legendary", "Helm", "Primal Bascinet", null, [444437], ["Helm_Legendary_Generic_054"]], ["legendary", "Helm", "Sovereign Helm", null, [444439], ["Helm_Legendary_Generic_055"]], ["legendary", "Helm", "Archon Helm", null, [444440], ["Helm_Legendary_Generic_056"]], ["legendary", "Legs", "Runic Leggings", null, [444456], ["Pants_Legendary_Generic_053"]], ["legendary", "Legs", "Primal Chausses", null, [444457], ["Pants_Legendary_Generic_054"]], ["legendary", "Legs", "Sovereign Tassets", null, [444458], ["Pants_Legendary_Generic_055"]], ["legendary", "Legs", "Archon Faulds", null, [444460], ["Pants_Legendary_Generic_056"]], ["unique", "Dagger", "Condemnation", 2853628588, [451091], ["1HDagger_Unique_Rogue_001"]], ["unique", "Helm", "Deathmask of Nirmitruq", 4279695309, [455405], ["Helm_Unique_Rogue_002"]], ["legendary", "Gloves", "Adventurer's Gloves", null, [459650], ["Gloves_Legendary_Generic_Crafted028"]], ["unique", "Dagger", "Asheara's Khanjar", 2853628590, [469648], ["1HDagger_Unique_Rogue_002"]], ["unique", "Legs", "Eyes in the Dark", null, [470539], ["Pants_Unique_Rogue_004"]], ["unique", "Helm", "Cowl of the Nameless", 2499146167, [494989], ["Helm_Unique_Rogue_001"]], ["legendary", "Boots", "Exceptional Boots", null, [545569], ["Boots_Legendary_Generic_Crafted044"]], ["legendary", "ChestArmor", "Exceptional Armor", null, [545570], ["Chest_Legendary_Generic_Crafted044"]], ["legendary", "Helm", "Exceptional Helm", null, [545571], ["Helm_Legendary_Generic_Crafted044"]], ["legendary", "Gloves", "Exceptional Gloves", null, [545572], ["Gloves_Legendary_Generic_Crafted044"]], ["legendary", "Legs", "Exceptional Leggings", null, [545573], ["Pants_Legendary_Generic_Crafted044"]], ["legendary", "Ring", "Legendary Test Ring", 321859811, [589238], ["Ring_TestLegendary"]], ["legendary", "Amulet", "Legendary Test Amulet", 3551993179, [589239], ["Amulet_TestLegendary"]], ["legendary", "Axe", "Bearded Axe", 35197499, [591438], ["1HAxe_Legendary_Generic_001"]], ["legendary", "Sword", "Obsidian Blade", 2397813484, [591450], ["1HSword_Legendary_Generic_001"]], ["legendary", "Mace", "Skullsplitter", 1012726227, [591972], ["1HMace_Legendary_Generic_001"]], ["legendary", "Dagger", "Jambiya", 2853628583, [591974], ["1HDagger_Legendary_Generic_001"]], ["legendary", "Wand", "Bone Wand", 2266174599, [592006], ["1HWand_Legendary_Generic_001"]], ["legendary", "Sword2H", "Demonblade", 2952066817, [592010], ["2HSword_Legendary_Generic_001"]], ["legendary", "Axe2H", "Parashu", 1644840208, [592018], ["2HAxe_Legendary_Generic_001"]], ["legendary", "Bow", "Battle Bow", 3931493626, [592029], ["2HBow_Legendary_Generic_001"]], ["legendary", "Crossbow2H", "Warcaster", 4079385380, [592062], ["2HCrossbow_Legendary_Generic_001"]], ["legendary", "Polearm", "War Crest", 3423790466, [592071], ["2HPolearm_Legendary_Generic_001"]], ["legendary", "Shield", "Bone Shield", 3988898262, [592122], ["1HShield_Legendary_Generic_001"]], ["legendary", "Focus", "Serpent Stone", 3014663069, [592164], ["1HFocus_Legendary_Generic_001"]], ["legendary", "OffHandTotem", "Ancient Effigy", 3003435006, [592165], ["1HTotem_Legendary_Druid_001"]], ["legendary", "Axe", "Marauder Axe", 35197500, [592216], ["1HAxe_Legendary_Generic_002"]], ["legendary", "Axe", "Bullova", 35197501, [592219], ["1HAxe_Legendary_Generic_003"]], ["legendary", "Dagger", "Khanjali", 2853628584, [592224], ["1HDagger_Legendary_Generic_002"]], ["legendary", "Dagger", "Sica", 2853628585, [592225], ["1HDagger_Legendary_Generic_003"]], ["legendary", "Focus", "Molten Lotus", 3014663070, [592227], ["1HFocus_Legendary_Generic_002"]], ["legendary", "Focus", "Vajra", 3014663071, [592228], ["1HFocus_Legendary_Generic_003"]], ["legendary", "Mace", "Crag Hammer", 1012726229, [592231], ["1HMace_Legendary_Generic_003"]], ["legendary", "Shield", "Aegis", 3988898263, [592242], ["1HShield_Legendary_Generic_002"]], ["legendary", "Shield", "Dread Shield", 3988898264, [592259], ["1HShield_Legendary_Generic_003"]], ["legendary", "Sword", "Flammard", 2397813485, [592263], ["1HSword_Legendary_Generic_002"]], ["legendary", "Sword", "Ghoul King's Blade", 2397813486, [592264], ["1HSword_Legendary_Generic_003"]], ["legendary", "OffHandTotem", "Primordial Fetish", 3003435007, [592265], ["1HTotem_Legendary_Druid_002"]], ["legendary", "Wand", "Spellbinder", 2266174601, [592270], ["1HWand_Legendary_Generic_003"]], ["legendary", "Axe2H", "Falconer Axe", 1644840209, [592294], ["2HAxe_Legendary_Generic_002"]], ["legendary", "Bow", "Revenant Bow", 3931493627, [592296], ["2HBow_Legendary_Generic_002"]], ["legendary", "Bow", "Siege Bow", 3931493628, [592297], ["2HBow_Legendary_Generic_003"]], ["legendary", "Crossbow2H", "Scorpion", 4079385381, [592298], ["2HCrossbow_Legendary_Generic_002"]], ["legendary", "Crossbow2H", "Cranequin", 4079385382, [592299], ["2HCrossbow_Legendary_Generic_003"]], ["legendary", "Mace2H", "Dread Mace", 2591328073, [592300], ["2HMace_Legendary_Generic_002"]], ["legendary", "Mace2H", "Doom Hammer", 2591328074, [592302], ["2HMace_Legendary_Generic_003"]], ["legendary", "Polearm", "Cryptic Partizan", 3423790467, [592303], ["2HPolearm_Legendary_Generic_002"]], ["legendary", "Scythe2H", "Sparr", 3890975620, [592306], ["2HScythe_Legendary_Generic_003"]], ["legendary", "Staff", "Glorious Staff", 595234014, [592307, 1306610], ["2HStaff_Legendary_Sorcerer_002", "2HStaff_Legendary_Sorcerer_010"]], ["legendary", "Staff", "Torment Staff", 595234015, [592308], ["2HStaff_Legendary_Sorcerer_003"]], ["legendary", "Sword2H", "Crystal Greatsword", 2952066819, [592310], ["2HSword_Legendary_Generic_003"]], ["legendary", "Ring", "Jungle Thorn", 1903996981, [592386], ["Ring_Legendary_Generic_001"]], ["legendary", "Ring", "Blood-tinged Ivory", 1903996982, [592387], ["Ring_Legendary_Generic_002"]], ["legendary", "Ring", "Indecipherable Signet", 1903996983, [592388], ["Ring_Legendary_Generic_003"]], ["legendary", "Ring", "Coil", 1903996984, [592389], ["Ring_Legendary_Generic_004"]], ["legendary", "Ring", "Southland Loop", 1903996985, [592390], ["Ring_Legendary_Generic_005"]], ["legendary", "Ring", "Captive Stone", 1903996986, [592391], ["Ring_Legendary_Generic_006"]], ["legendary", "Amulet", "Ocelot's Eye", 3125733805, [592392], ["Amulet_Legendary_Generic_001"]], ["legendary", "Amulet", "Gorilla's Eye", 3125733806, [592393], ["Amulet_Legendary_Generic_002"]], ["legendary", "Amulet", "Axolotl's Eye", 3125733807, [592395], ["Amulet_Legendary_Generic_003"]], ["unique", "ChestArmor", "Insatiable Fury", null, [873651], ["Chest_Unique_Druid_003"]], ["unique", "Legs", "Storm's Companion", null, [880590], ["Pants_Unique_Druid_001"]], ["unique", "Ring", "Hunter's Zenith", 1903997113, [989678], ["Ring_Unique_Druid_003"]], ["unique", "Staff", "Staff of Endless Rage", 595234013, [1063172], ["2HStaff_Unique_Sorc_002"]], ["unique", "Crossbow2H", "Orphan Maker", 2644322088, [1206099], ["2HCrossbow_Unique_Rogue_100"]], ["unique", "Boots", "100,000 Steps", 301491024, [1210594], ["Boots_Unique_Barb_100"]], ["unique", "Ring", "Blue Rose", 3468537845, [1211654], ["Ring_Unique_Sorc_100"]], ["unique", "Wand", "Flamescar", 2266174600, [1214792], ["1HWand_Unique_Sorc_100"]], ["unique", "ChestArmor", "Razorplate", null, [1215065], ["Chest_Unique_Generic_100"]], ["unique", "Ring", "Mother's Embrace", 3468537878, [1215134], ["Ring_Unique_Generic_100"]], ["unique", "Legs", "Blood Moon Breeches", null, [1217040], ["Pants_Unique_Necro_100"]], ["unique", "Legs", "Death's Pavane", null, [1219220], ["Pants_Unique_Rogue_100"]], ["unique", "Scythe2H", "Bloodless Scream", 3890975619, [1220208], ["2HScythe_Unique_Necro_100"]], ["unique", "Mace2H", "Overkill", 2591328078, [1222182], ["2HMace_Unique_Barb_100"]], ["unique", "ChestArmor", "Mutilator Plate", null, [1224619], ["Chest_Unique_Necro_100"]], ["unique", "Amulet", "Esadora's Overflowing Cameo", 3125733840, [1225300], ["Amulet_Unique_Sorc_100"]], ["unique", "Gloves", "Howl from Below", 4220109075, [1227278], ["Gloves_Unique_Necro_100"]], ["unique", "Helm", "Deathless Visage", 1940072207, [1234671], ["Helm_Unique_Necro_100"]], ["legendary", "Wand", "Wizard's Touch", 2266174602, [1266105], ["1HWand_Legendary_Generic_004"]], ["legendary", "Wand", "Serpentine Wand", 2266174603, [1266264], ["1HWand_Legendary_Generic_005"]], ["legendary", "Wand", "Spinal Wand", 2266174605, [1266271], ["1HWand_Legendary_Generic_007"]], ["legendary", "Wand", "Rattling Bones", 2266174606, [1266297], ["1HWand_Legendary_Generic_008"]], ["legendary", "FocusBookOffHand", "Enigma Cube", 3014663073, [1266829], ["1HFocus_Legendary_Generic_005"]], ["legendary", "Focus", "Jade Relic", 3014663075, [1266838], ["1HFocus_Legendary_Generic_007"]], ["legendary", "Focus", "Dream Catcher", 3014663076, [1266840], ["1HFocus_Legendary_Generic_008"]], ["legendary", "Shield", "Bonescale Shield", 3988898265, [1266855], ["1HShield_Legendary_Generic_004"]], ["legendary", "Shield", "Stormshield", 3988898268, [1266871], ["1HShield_Legendary_Generic_007"]], ["legendary", "Sword", "Skull and Steel", 2397813489, [1266876], ["1HSword_Legendary_Generic_006"]], ["legendary", "Sword", "Serpent's Bite", 2397813490, [1266883], ["1HSword_Legendary_Generic_007"]], ["legendary", "Sword", "Barbed Sword", 2397813491, [1266907], ["1HSword_Legendary_Generic_008"]], ["legendary", "Sword2H", "Gargoyle Greatsword", 2952066821, [1266966], ["2HSword_Legendary_Generic_005"]], ["legendary", "Dagger", "Ritual Dagger", 2853628586, [1266972], ["1HDagger_Legendary_Generic_004"]], ["legendary", "Dagger", "Bone Blade", 2853628587, [1266975], ["1HDagger_Legendary_Generic_005"]], ["legendary", "Dagger", "Twin-blade", 2853628589, [1266989], ["1HDagger_Legendary_Generic_007"]], ["legendary", "Axe", "Octopian Edge", 35197505, [1267102], ["1HAxe_Legendary_Generic_007"]], ["legendary", "Axe2H", "Cannibal's Chopper", 1644840212, [1267110], ["2HAxe_Legendary_Generic_005"]], ["legendary", "Mace", "Bloodsucker", 1012726232, [1267122], ["1HMace_Legendary_Generic_006"]], ["legendary", "Mace", "Wolf's Bite", 1012726233, [1267124], ["1HMace_Legendary_Generic_007"]], ["legendary", "Mace2H", "Penitent Hammer", 2591328076, [1267129], ["2HMace_Legendary_Generic_005"]], ["legendary", "Mace2H", "Bonebreaker", 2591328077, [1267212], ["2HMace_Legendary_Generic_006"]], ["legendary", "Staff", "Nimble Staff", 595234016, [1267233], ["2HStaff_Legendary_Sorcerer_004"]], ["legendary", "Staff", "Seer's Staff", 595234017, [1267235], ["2HStaff_Legendary_Sorcerer_005"]], ["legendary", "Staff", "Energy Staff", 595234018, [1267237], ["2HStaff_Legendary_Sorcerer_006"]], ["legendary", "Bow", "Serpent's Bone Bow", 3931493630, [1267245], ["2HBow_Legendary_Generic_005"]], ["legendary", "Crossbow2H", "Cross Axe", 4079385383, [1267253], ["2HCrossbow_Legendary_Generic_004"]], ["legendary", "Crossbow2H", "Piercing Wind", 4079385384, [1267255], ["2HCrossbow_Legendary_Generic_005"]], ["legendary", "Crossbow2H", "Buriza-Do Kyanon", 4079385386, [1267261], ["2HCrossbow_Legendary_Generic_007"]], ["unique", "ChestArmor", "Rage of Harrogath", null, [1304378], ["Chest_Unique_Barb_100"]], ["unique", "Sword", "Ramaladni's Magnum Opus", 2397813492, [1304456], ["1HSword_Unique_Barb_101"]], ["legendary", "Mace", "Impact Hammer", 1012726230, [1305025], ["1HMace_Legendary_Generic_004"]], ["legendary", "Mace", "Rootfist", 1012726231, [1305027], ["1HMace_Legendary_Generic_005"]], ["legendary", "Mace2H", "Horned Cudgel", 2591328075, [1305033], ["2HMace_Legendary_Generic_004"]], ["legendary", "Axe2H", "Serrated  Cleaver", 1644840211, [1305064], ["2HAxe_Legendary_Generic_004"]], ["legendary", "Focus", "Runic Orb", 3014663072, [1305069], ["1HFocus_Legendary_Generic_004"]], ["unique", "Axe", "Waxing Gibbous", 35197504, [1306219], ["1HAxe_Unique_Druid_100"]], ["unique", "Gloves", "Grasp of Shadow", null, [1306251], ["Gloves_Unique_Rogue_100"]], ["unique", "Amulet", "Word of Hakan", 2403703946, [1306259], ["Amulet_Unique_Rogue_100"]], ["unique", "Legs", "Iceheart Brais", null, [1306274], ["Pants_Unique_Sorc_100"]], ["unique", "Boots", "Esu's Heirloom", 4161198287, [1306302], ["Boots_Unique_Sorc_100"]], ["unique", "Staff", "Staff of Lam Esen", 595234045, [1306311], ["2HStaff_Unique_Sorc_100"]], ["unique", "Legs", "Temerity", null, [1306326], ["Pants_Unique_Generic_100"]], ["legendary", "Staff", "Oblivion", 595234019, [1306592], ["2HStaff_Legendary_Sorcerer_007"]], ["legendary", "Staff", "Brilliance", 595234020, [1306594], ["2HStaff_Legendary_Sorcerer_008"]], ["legendary", "Staff", "Fulmination", 595234021, [1306608], ["2HStaff_Legendary_Sorcerer_009"]], ["legendary", "Staff", "Corruption", 595234047, [1306653], ["2HStaff_Legendary_Sorcerer_012"]], ["legendary", "Scythe2H", "Dragon Spine", 3890975621, [1307037], ["2HScythe_Legendary_Generic_004"]], ["legendary", "Sword2H", "Spinal", 2952066820, [1307050], ["2HSword_Legendary_Generic_004"]], ["legendary", "Sword", "Lich Blade", 2397813487, [1307053], ["1HSword_Legendary_Generic_004"]], ["legendary", "Sword", "Royal Boneblade", 2397813488, [1307058], ["1HSword_Legendary_Generic_005"]], ["legendary", "Amulet", "Jaguar's Eye", 3125733808, [1308436], ["Amulet_Legendary_Generic_004"]], ["legendary", "Amulet", "Eagle's Eye", 3125733809, [1308443], ["Amulet_Legendary_Generic_005"]], ["legendary", "Amulet", "Lion's Eye", 3125733810, [1309129], ["Amulet_Legendary_Generic_006"]], ["legendary", "Amulet", "Centipede's Maw", 3125733811, [1309347], ["Amulet_Legendary_Generic_007"]], ["legendary", "Amulet", "Tearveil Amulet", 3125733877, [1309353], ["Amulet_Legendary_Generic_008"]], ["legendary", "Amulet", "Choker", 3125733813, [1309356], ["Amulet_Legendary_Generic_009"]], ["legendary", "Amulet", "Chain", 3125733837, [1309365], ["Amulet_Legendary_Generic_010"]], ["legendary", "Amulet", "Lamentation Choker", 3125733838, [1309367], ["Amulet_Legendary_Generic_011"]], ["legendary", "Amulet", "Unbroken Chain", 3125733874, [1309378], ["Amulet_Legendary_Generic_012"]], ["legendary", "Amulet", "Dominion Chain", 3125733841, [1309383], ["Amulet_Legendary_Generic_014"]], ["legendary", "Amulet", "Unbending Choker", 3125733842, [1309386], ["Amulet_Legendary_Generic_015"]], ["legendary", "Amulet", "Crocodilian Eye", 3125733844, [1309391], ["Amulet_Legendary_Generic_017"]], ["legendary", "Amulet", "All-Being Chain", 3125733845, [1309394], ["Amulet_Legendary_Generic_018"]], ["legendary", "Amulet", "Contracurse Ward", 3125733846, [1309396], ["Amulet_Legendary_Generic_019"]], ["legendary", "Amulet", "Pentaforged Seal", 3125733870, [1309399], ["Amulet_Legendary_Generic_020"]], ["legendary", "Amulet", "Ward", 3125733871, [1309401], ["Amulet_Legendary_Generic_021"]], ["legendary", "Amulet", "Inimical Seal", 3125733872, [1309403], ["Amulet_Legendary_Generic_022"]], ["legendary", "Amulet", "Deathling's Eyelet", 3125733873, [1309405], ["Amulet_Legendary_Generic_023"]], ["legendary", "Amulet", "Ur-Predator Ward", 3125733874, [1309407], ["Amulet_Legendary_Generic_024"]], ["legendary", "Amulet", "Vulgar Chain", 3125733875, [1309409], ["Amulet_Legendary_Generic_025"]], ["legendary", "Amulet", "Carrion Chain", 3125733876, [1309411], ["Amulet_Legendary_Generic_026"]], ["legendary", "Amulet", "Estuarian Symbol", 3125733877, [1309413], ["Amulet_Legendary_Generic_027"]], ["legendary", "Amulet", "Monsoon Line", 3125733878, [1309415], ["Amulet_Legendary_Generic_028"]], ["legendary", "Amulet", "Hunt Medal", 3125733879, [1309444, 2610727], ["Amulet_Legendary_Generic_029", "Amulet_Legendary_Generic_031_Warplans"]], ["legendary", "Amulet", "Scarred Seal", 3125733903, [1309446], ["Amulet_Legendary_Generic_030"]], ["legendary", "Ring", "Inchoate Band", 1903996987, [1309557], ["Ring_Legendary_Generic_007"]], ["legendary", "Ring", "Axolotl's Smile", 1903996988, [1309559], ["Ring_Legendary_Generic_008"]], ["legendary", "Ring", "Jaguar's Gaze", 1903996989, [1309561], ["Ring_Legendary_Generic_009"]], ["legendary", "Ring", "Serpent's Tongue", 1903997014, [1309565], ["Ring_Legendary_Generic_011"]], ["legendary", "Ring", "Leonine Loop", 1903997015, [1309567], ["Ring_Legendary_Generic_012"]], ["legendary", "Ring", "Loop of Baleful Intent", 1903997016, [1309569], ["Ring_Legendary_Generic_013"]], ["legendary", "Ring", "Millipedian Circle", 1903997017, [1309571], ["Ring_Legendary_Generic_014"]], ["legendary", "Ring", "Warcouncil Band", 1903997018, [1309573], ["Ring_Legendary_Generic_015"]], ["legendary", "Ring", "Ring", null, [1309575, 1898519], ["Ring_Legendary_Generic_016", "Merc_Bartering_Ring_Legendary"]], ["legendary", "Ring", "Worshipper's Ring", 1903997020, [1309584], ["Ring_Legendary_Generic_017"]], ["legendary", "Ring", "Enlacing Loop", 1903997021, [1309586], ["Ring_Legendary_Generic_018"]], ["legendary", "Ring", "Intertwined Thorn", 1903997022, [1309588], ["Ring_Legendary_Generic_019"]], ["legendary", "Ring", "Trimetal Ring", 1903997046, [1309590], ["Ring_Legendary_Generic_020"]], ["legendary", "Ring", "Nightborne Signet", 1903997047, [1309592], ["Ring_Legendary_Generic_021"]], ["legendary", "Ring", "Perplex Round", 1903997048, [1309594], ["Ring_Legendary_Generic_022"]], ["legendary", "Ring", "Coilneck Loop", 1903997049, [1309596], ["Ring_Legendary_Generic_023"]], ["legendary", "Ring", "Blood-staunch Hoop", 1903997050, [1309598], ["Ring_Legendary_Generic_024"]], ["legendary", "Amulet", "Vigo's Protecting Amulet", 3125733809, [1310895], ["Amulet_Legendary_QST_Act1_Reward"]], ["legendary", "Ring", "Lush Cuff", 1903997051, [1311587], ["Ring_Legendary_Generic_025"]], ["legendary", "Ring", "Amazon Band", 1903997052, [1311597], ["Ring_Legendary_Generic_026"]], ["legendary", "Ring", "Soulwatch Hoop", 1903997053, [1311599], ["Ring_Legendary_Generic_027"]], ["legendary", "Ring", "Spiritomachy Core", 1903997054, [1311607], ["Ring_Legendary_Generic_028"]], ["legendary", "Ring", "Kin-lord Band", 1903997055, [1311610], ["Ring_Legendary_Generic_029"]], ["legendary", "Ring", "Adorned-in-blood", 1903997079, [1311613], ["Ring_Legendary_Generic_030"]], ["legendary", "Ring", "Bathed-in-earth", 1903997080, [1311616], ["Ring_Legendary_Generic_031"]], ["legendary", "Ring", "Band", 1903997081, [1311618], ["Ring_Legendary_Generic_032"]], ["legendary", "Ring", "Shamanistic Hoop", 1903997082, [1311622], ["Ring_Legendary_Generic_033"]], ["legendary", "Ring", "Hoop", 1903997047, [1311624], ["Ring_Legendary_Generic_034"]], ["legendary", "Ring", "Preywatcher", 1903997084, [1311628], ["Ring_Legendary_Generic_035"]], ["legendary", "Ring", "Finger-wreath", 1903997085, [1311630], ["Ring_Legendary_Generic_036"]], ["legendary", "Ring", "Quarrier's Ring", 1903997086, [1311632], ["Ring_Legendary_Generic_037"]], ["legendary", "Ring", "Ensorcelled Ring", null, [1311634, 1311777], ["Ring_Legendary_Generic_038", "Ring_Legendary_Generic_046"]], ["legendary", "Ring", "Innervation Circle", 1903997088, [1311636], ["Ring_Legendary_Generic_039"]], ["legendary", "Ring", "Circle", 1903997112, [1311638], ["Ring_Legendary_Generic_040"]], ["legendary", "Ring", "Worldknot Ring", 1903997114, [1311692], ["Ring_Legendary_Generic_042"]], ["legendary", "Ring", "Earthend Band", 1903997115, [1311700], ["Ring_Legendary_Generic_043"]], ["legendary", "Ring", "Echo Circle", 1903997116, [1311705], ["Ring_Legendary_Generic_044"]], ["legendary", "Ring", "Lifeward Loop", 1903997117, [1311773], ["Ring_Legendary_Generic_045"]], ["legendary", "Ring", "Greatheart Band", 1903997120, [1311783], ["Ring_Legendary_Generic_048"]], ["legendary", "Ring", "Screamseal", 1903997121, [1311815], ["Ring_Legendary_Generic_049"]], ["legendary", "Ring", "Vehement Halo", 1903997145, [1311818], ["Ring_Legendary_Generic_050"]], ["legendary", "Ring", "Pareidolic Ring", 1903997146, [1311821], ["Ring_Legendary_Generic_051"]], ["legendary", "Ring", "Clamor Core", 1903997147, [1311823], ["Ring_Legendary_Generic_052"]], ["legendary", "Ring", "Limbic Boundary", 1903997148, [1311825, 2610725], ["Ring_Legendary_Generic_053", "Ring_Legendary_Generic_054_Warplans"]], ["unique", "Gloves", "Unsung Ascetic's Wraps", 3539575476, [1433955], ["Gloves_Unique_Druid_100"]], ["unique", "Wand", "The Oculus", 2266174607, [1439530], ["1HWand_Unique_Sorc_101"]], ["unique", "Bow", "Eaglehorn", 3931493632, [1439538], ["2HBow_Unique_Rogue_100"]], ["unique", "Shield", "Lidless Wall", 3988898267, [1439542], ["1HShield_Unique_Necro_100"]], ["unique", "Legs", "Tassets of the Dawning Sky", null, [1477080], ["Pants_Unique_Generic_101"]], ["unique", "Helm", "Tuskhelm of Joritz the Mighty", 3033665540, [1489566], ["Helm_Unique_Barb_100"]], ["unique", "Helm", "Godslayer Crown", null, [1555195], ["Helm_Unique_Generic_003"]], ["unique", "Gloves", "Paingorger's Gauntlets", null, [1559325], ["Gloves_Unique_Generic_004"]], ["unique", "Legs", "Tibault's Will", null, [1559419], ["Pants_Unique_Generic_102"]], ["unique", "Ring", "X'Fal's Corroded Signet", 3468537876, [1559921], ["Ring_Unique_Generic_102"]], ["unique", "ChestArmor", "Soulbrand", null, [1560871], ["Chest_Unique_Generic_101"]], ["unique", "Amulet", "Banished Lord's Talisman", 2403703913, [1561308], ["Amulet_Unique_Generic_101"]], ["unique", "Amulet", "Dolmen Stone", 2403703915, [1610441], ["Amulet_Unique_Druid_100"]], ["unique", "ChestArmor", "Scoundrel's Leathers", null, [1612292], ["Chest_Unique_Rogue_100"]], ["legendary", "Sword2H", "Sepulcher Executor", 2952066855, [1686516], ["X1_2HSword_Legendary_Necro_16"]], ["legendary", "Mace2H", "Nettle Mace", 2591328107, [1703671, 1894950], ["X1_2HMace_Legendary_Generic_13", "Merc_Bartering_2HMace_Legendary"]], ["unique", "Boots", "Beastfall Boots", 1992899505, [1704785], ["Boots_Unique_Rogue_100"]], ["unique", "Ring", "Ring of Red Furor", 1302303719, [1706602], ["Ring_Unique_Barb_100"]], ["unique", "Ring", "Airidah's Inexorable Will", 4037243005, [1706651], ["Ring_Unique_Druid_100"]], ["unique", "Ring", "Writhing Band of Trickery", 929013031, [1706658], ["Ring_Unique_Rogue_100"]], ["unique", "Ring", "Ring of the Sacrilegious Soul", 3564293650, [1706660], ["Ring_Unique_Necro_101"]], ["unique", "Ring", "Ring of the Ravenous", 3468537880, [1712702], ["Ring_Unique_Barb_101"]], ["unique", "Helm", "Starfall Coronet", 2778329159, [1713218], ["Helm_Unique_Sorc_100"]], ["unique", "Amulet", "Blood-Mad Idol", 2403703979, [1719158], ["Amulet_Unique_Generic_102"]], ["legendary", "Dagger", "Elder Shiv", 2853628619, [1729873], ["X1_1HDagger_Legendary_Generic_14"]], ["legendary", "Mace", "Knockhand Club", 1012726262, [1741421], ["X1_1HMace_Legendary_Druid_13"]], ["legendary", "Staff", "Soulburst Staff", 595234054, [1741463], ["X1_2HStaff_Legendary_Sorcerer_19"]], ["legendary", "Bow", "Mammalbane Bow", 3931493661, [1744398, 1898538], ["X1_2HBow_Legendary_Rogue_13", "Merc_Bartering_2HBow_Legendary"]], ["legendary", "Axe", "Serrated Axe", 35197533, [1746818], ["X1_1HAxe_Legendary_Barb_12"]], ["legendary", "Staff", "Forestgem Halberd", 595234051, [1754039, 2132282], ["X1_2HStaff_Legendary_Sorcerer_16", "Merc_Bartering_2HStaff_Legendary_Sorc"]], ["legendary", "Polearm", "Elder Polearm", 3423790503, [1756285], ["X1_2HPolearm_Legendary_Generic_15"]], ["unique", "Ring", "Pitfighter's Gull", 3468537848, [1758459], ["x1_Ring_Unique_Rogue_128"]], ["legendary", "Sword", "Jaguar's Razor", 2397813521, [1759682], ["X1_1HSword_Legendary_Rogue_15"]], ["legendary", "Sword", "Black Rail", 2397813520, [1760906, 1894954], ["X1_1HSword_Legendary_Generic_14", "Merc_Bartering_1HSword_Legendary"]], ["legendary", "Staff", "Manifold Cane", 445847424, [1764754], ["X1_2HStaff_Legendary_Druid_12"]], ["legendary", "Mace2H", "Elder Mace", 1175138188, [1766948], ["X1_2HMace_Legendary_Barb_14"]], ["legendary", "Dagger", "Nature's Teeth", 2853628618, [1768297, 1894947], ["X1_1HDagger_Legendary_Generic_13", "Merc_Bartering_1HDagger_Legendary"]], ["legendary", "Glaive", "Elegant Glaive", 2578341233, [1770100, 2111665], ["X1_2HGlaive_Legendary_Spiritborn_008", "Merc_Bartering_2HGlaive_Legendary"]], ["legendary", "Axe2H", "Jungle Cleaver", 1644840215, [1781393, 1894952], ["X1_2HAxe_Legendary_Generic_08", "Merc_Bartering_2HAxe_Legendary"]], ["legendary", "Sword2H", "Jade Macuahuitl", 2952066854, [1783998, 1894943], ["X1_2HSword_Legendary_Generic_15", "Merc_Bartering_2HSword_Legendary"]], ["legendary", "Wand", "Devil Tooth\xA0Wand", 2266174636, [1784159], ["X1_1HWand_Legendary_Sorcerer_15"]], ["legendary", "Glaive", "Flame Glaive", 2578341228, [1788514], ["X1_2HGlaive_Legendary_Spiritborn_009"]], ["legendary", "Focus", "Emperor's End", 3014663104, [1805023, 1898544], ["X1_1HFocus_Legendary_Generic_13", "Merc_Bartering_1HFocus_Legendary"]], ["legendary", "Axe2H", "Dark Elder Axe", 1644840240, [1805621], ["X1_2HAxe_Legendary_Druid_10"]], ["legendary", "Axe2H", "Elder Broadaxe", 1644840216, [1805827], ["X1_2HAxe_Legendary_Barb_09"]], ["legendary", "Quarterstaff", "Smashing Quarterstaff", 518597451, [1808127], ["X1_2HQuarterstaff_Legendary_Spiritborn_001"]], ["legendary", "Crossbow2H", "Jade Crossbow", 4079385414, [1809574, 1898536], ["X1_2HCrossbow_Legendary_Rogue_12", "Merc_Bartering_2HCrossbow_Legendary"]], ["legendary", "Quarterstaff", "Spirit Quarterstaff", 518597453, [1814203], ["X1_2HQuarterstaff_Legendary_Spiritborn_04"]], ["legendary", "Polearm", "Sharpened Polearm", 3423790471, [1814583], ["X1_2HPolearm_Legendary_Spiritborn_06"]], ["legendary", "Glaive", "Armored Glaive", 2578341231, [1814707], ["X1_2HGlaive_Legendary_Spiritborn_006"]], ["legendary", "Polearm", "Golden Polearm", 3423790472, [1814709], ["X1_2HPolearm_Legendary_Spiritborn_07"]], ["legendary", "Quarterstaff", "Woven Quarterstaff", 518597454, [1814724], ["X1_2HQuarterstaff_Legendary_Spiritborn_05"]], ["legendary", "Crossbow2H", "Elder Spirit Crossbow", 4079385415, [1814943], ["X1_2HCrossbow_Legendary_Rogue_13"]], ["legendary", "Polearm", "Gilded Polearm", 3423790473, [1815187], ["X1_2HPolearm_Legendary_Spiritborn_08"]], ["legendary", "Polearm", "Elegant Polearm", 3423790470, [1815270], ["X1_2HPolearm_Legendary_Spiritborn_05"]], ["legendary", "Polearm", "Charming Polearm", 3423790498, [1815314], ["X1_2HPolearm_Legendary_Spiritborn_10"]], ["legendary", "Focus", "Focus of the Avenged", 650450041, [1821146], ["X1_1HFocus_Legendary_Sorcerer_16"]], ["legendary", "Quarterstaff", "Ascendant Quarterstaff", 976614258, [1821211], ["X1_2HQuarterstaff_Legendary_Spiritborn_09"]], ["legendary", "Glaive", "Jade Glaive", 2578341227, [1821789], ["X1_2HGlaive_Legendary_Spiritborn_005"]], ["legendary", "Quarterstaff", "Fancy Quarterstaff", 518597452, [1821898], ["X1_2HQuarterstaff_Legendary_Spiritborn_03"]], ["legendary", "Polearm", "Devil's Polearm", 3423790502, [1828575, 1894945], ["X1_2HPolearm_Legendary_Generic_14", "Merc_Bartering_2HPolearm_Legendary_Barb"]], ["legendary", "Glaive", "Golden Glaive", 2578341229, [1829398], ["X1_2HGlaive_Legendary_Spiritborn_004"]], ["legendary", "Mace", "Blackwood Club", 1012726261, [1830211, 1894958], ["X1_1HMace_Legendary_Generic_12", "Merc_Bartering_1HMace_Legendary"]], ["legendary", "Shield", "Grave Bulwark", 3988898296, [1831759, 1898546], ["X1_1HShield_Legendary_Necro_12", "Merc_Bartering_1HShield_Legendary"]], ["legendary", "Polearm", "Feathered Polearm", 3423790474, [1837329], ["X1_2HPolearm_Legendary_Spiritborn_09"]], ["legendary", "Quarterstaff", "Golden Quarterstaff", 518597455, [1843221], ["X1_2HQuarterstaff_Legendary_Spiritborn_06"]], ["unique", "Boots", "Yen's Blessing", 105319904, [1858740], ["Boots_Unique_Generic_003"]], ["unique", "Amulet", "Fractured Winterglass", 2403703918, [1862757], ["Amulet_Unique_Sorc_101"]], ["unique", "Ring", "Earthbreaker", 3468537882, [1881284], ["Ring_Unique_Druid_101"]], ["legendary", "Amulet", "Reclaimed Medallion of the Iron Wolves", 3125733870, [1894218], ["Amulet_Legendary_S04_USZ_HelltideReputation"]], ["unique", "Gloves", "Flameweaver", 3169250237, [1895711], ["Gloves_Unique_Sorc_101"]], ["legendary", "Amulet", "Amulet", 3551993179, [1898532], ["Merc_Bartering_Amulet_Legendary"]], ["unique", "Legs", "Arreat's Bearing", null, [1901740], ["Pants_Unique_Barb_100"]], ["unique", "Gloves", "Twin Strikes", 3619227779, [1901746], ["Gloves_Unique_Barb_100"]], ["unique", "Boots", "Wildheart Hunger", 2294078052, [1902139], ["Boots_Unique_Druid_100"]], ["unique", "Gloves", "Cruor's Embrace", 4180564399, [1902155], ["Gloves_Unique_Necro_101"]], ["unique", "Ring", "Scoundrel's Kiss", 3468537875, [1902313], ["Ring_Unique_Rogue_101"]], ["unique", "Amulet", "Ebonpiercer", 2403703945, [1902469], ["Amulet_Unique_Necro_101"]], ["unique", "Ring", "Saboteur's Signet", 3468537877, [1903128], ["Ring_Unique_Rogue_102"]], ["unique", "Amulet", "Unbroken Chain", 2403703916, [1934408], ["Amulet_Unique_Barb_101"]], ["unique", "ChestArmor", "Shroud of Khanduras", null, [1934437], ["Chest_Unique_Rogue_101"]], ["unique", "Boots", "Path of Trag'Oul", 2501302948, [1934441], ["Boots_Unique_Necro_101"]], ["unique", "Legs", "Axial Conduit", null, [1934445], ["Pants_Unique_Sorc_101"]], ["unique", "Gloves", "Endurant Faith", 2466975805, [1944386], ["S05_BSK_Gloves_Unique_Generic_001"]], ["unique", "Helm", "Crown of Lucion", 3290737662, [1944475], ["S05_BSK_Helm_Unique_Generic_001"]], ["unique", "Sword", "Shard of Verathiel", 2397813522, [1944491], ["S05_BSK_1HSword_Unique_Generic_001"]], ["unique", "Boots", "Rakanoth's Wake", 1346449314, [1944504], ["S05_BSK_Boots_Unique_Generic_001"]], ["unique", "Amulet", "Locran's Talisman", 3158687767, [1944508], ["S05_BSK_Amulet_Unique_Generic_001"]], ["unique", "Staff", "Vox Omnium", 1241072967, [1944513], ["S05_BSK_2HStaff_Unique_Sorcerer_001"]], ["unique", "Sword", "The Third Blade", 2397813522, [1944530], ["S05_BSK_1HSword_Unique_Barbarian_001"]], ["unique", "Staff", "The Basilisk", 1241072967, [1944544], ["S05_BSK_2HStaff_Unique_Druid_001"]], ["unique", "Dagger", "The Umbracrux", 2853628622, [1944555], ["S05_BSK_1HDagger_Unique_Rogue_001"]], ["unique", "Dagger", "The Mortacrux", 2853628622, [1944574], ["S05_BSK_1HDagger_Unique_Necro_001"]], ["unique", "Ring", "Wound Drinker", 1807489873, [1966407], ["Ring_Unique_Spiritborn_001_x1"]], ["unique", "Ring", "Ring of Writhing Moon", 561861532, [1966411], ["Ring_Unique_Spiritborn_002_x1"]], ["unique", "Ring", "Band of First Breath", 3723615896, [1966414], ["Ring_Unique_Spiritborn_003_x1"]], ["unique", "Ring", "Peacemonger's Signet", 2674984151, [1966457], ["Ring_Unique_Spiritborn_004_x1"]], ["unique", "Ring", "Ring of the Midday Hunt", 3365484379, [1966459], ["Ring_Unique_Spiritborn_005_x1"]], ["unique", "Ring", "Ring of the Midnight Sun", 1238901858, [1966461], ["Ring_Unique_Spiritborn_006_x1"]], ["unique", "Boots", "Scorn of the Earth", 1965007443, [1968318], ["Boots_Unique_Spiritborn_008_x1"]], ["unique", "ChestArmor", "Jacinth Shell", null, [1969787], ["Chest_Unique_Spiritborn_013_x1"]], ["unique", "Quarterstaff", "Sepazontec", 518597450, [1987312], ["Quarterstaff_Unique_Spiritborn_012_x1"]], ["unique", "Helm", "Harmony of Ebewaka", 2139614930, [1987546], ["Helm_Unique_Spiritborn_009_x1"]], ["unique", "Helm", "Loyalty's Mantle", 3408472719, [1990382], ["Helm_Unique_Spiritborn_011_x1"]], ["unique", "Ring", "Mj\xF6lnic Ryng", 3468537843, [2016139], ["Ring_Unique_Druid_102"]], ["unique", "Legs", "Protection of the Prime", null, [2020163], ["Pants_Unique_Spiritborn_015_x1"]], ["unique", "Quarterstaff", "Sunstained\xA0War-Crozier", 518597482, [2024115], ["Quarterstaff_Unique_Spiritborn_001"]], ["unique", "OffHandTotem", "Stone of Vehemen", 2776908128, [2043555], ["Totem_Unique_Druid_101_x1"]], ["unique", "Gloves", "Sidhe Bindings", 1416456735, [2049847], ["Gloves_Unique_Sorc_143_x1"]], ["unique", "Helm", "The Unmaker", 3968382723, [2053186], ["Helm_Unique_Necro_101_x1"]], ["unique", "Gloves", "Bane of\xA0Ahjad-Den", 3576379010, [2081122], ["Gloves_Unique_Barb_101"]], ["unique", "Helm", "Gathlen's Birthright", 2094142433, [2081129], ["Helm_Unique_Druid_102"]], ["unique", "ChestArmor", "Mantle of Mountain's Fury", null, [2081131], ["Chest_Unique_Barb_101"]], ["unique", "Amulet", "Malefic Crescent", 2403703949, [2081135], ["Amulet_Unique_Druid_101"]], ["unique", "FocusBookOffHand", "Strike of Stormhorn", 1160822940, [2081141], ["1HFocus_Unique_Sorc_100"]], ["unique", "Helm", "Hail of Verglas", 235533145, [2081143], ["Helm_Unique_Sorc_101"]], ["unique", "Legs", "Kessime's Legacy", 2785721379, [2081153], ["Pants_Unique_Necro_101"]], ["unique", "Sword2H", "Sanguivor, Blade of Zir", 2952066857, [2081159], ["2HSword_Unique_Necro_100"]], ["unique", "Boots", "Assassin's Stride", 1583765741, [2081162], ["Boots_Unique_Rogue_101"]], ["unique", "Amulet", "Sunbird's Gorget", 2403703953, [2081193], ["Amulet_Unique_Spiritborn_100"]], ["unique", "Quarterstaff", "Rod of Kepeleke", 518597483, [2093166], ["Quarterstaff_Unique_Spiritborn_016_x1"]], ["unique", "Gloves", "Gladiator's Triumph", 1806057588, [2185046], ["Gloves_Unique_Rogue_98"]], ["unique", "Gloves", "The Hand of Naz", 1763195273, [2242301], ["Gloves_Unique_Necro_102"]], ["unique", "Amulet", "Ophidian Iris", 2403703981, [2242304], ["Amulet_Unique_Sorc_102"]], ["unique", "Legs", "Balazan's Maxtlatl", 2779415892, [2242307], ["Pants_Unique_Spiritborn_100"]], ["unique", "Gloves", "Bands of Ichorous Rose", 1449024279, [2246455], ["Gloves_Unique_Rogue_102"]], ["legendary", "Dagger", "Malachite Dagger", 2094985477, [2264549], ["X2_1HDagger_Legendary_Generic_base10"]], ["legendary", "Shield", "Funerary Mask", 3230255156, [2274683], ["X2_1HShield_Legendary_Generic_base10"]], ["legendary", "Sword", "Xiphos", 1639170378, [2275412], ["X2_1HSword_Legendary_Generic_base10"]], ["legendary", "Bow", "Mastercraft Bow", 3172850521, [2303484], ["X2_2HBow_Legendary_Generic_base11"]], ["legendary", "Focus", "Orichalcum Effigy", 1927831185, [2324771], ["X2_1HFocus_Legendary_Generic_base10"]], ["legendary", "Mace", "Rook's Dirge", 254083122, [2330523], ["X2_1HMace_Legendary_Generic_base11"]], ["legendary", "Axe", "Sagaris", 3571521691, [2334151, 2610670], ["X2_1HAxe_Legendary_Generic_base12", "X2_1HAxe_Legendary_Generic_base13_Warplans"]], ["legendary", "Bow", "Brawler's Draw", 3172850522, [2340502, 2610692], ["X2_2HBow_Legendary_Generic_base12", "X2_2HBow_Legendary_Generic_base13_Warplans"]], ["legendary", "Polearm", "Gryphalanx", 2665147360, [2342973, 2610700], ["X2_2HPolearm_Legendary_Generic_base10", "X2_2HPolearm_Legendary_Generic_base13_Warplans"]], ["legendary", "Quarterstaff", "South Sea Quarterstaff", 4054921642, [2345668], ["X2_2HQuarterstaff_Legendary_Generic_base12"]], ["legendary", "Quarterstaff", "Prophetic Quarterstaff", 4054921641, [2345671], ["X2_2HQuarterstaff_Legendary_Generic_base11"]], ["legendary", "Crossbow2H", "Gastraphetes", 3320742276, [2345679, 2610694], ["X2_2HCrossbow_Legendary_Generic_base12", "X2_2HCrossbow_Legendary_Generic_base13_Warplans"]], ["legendary", "Glaive", "Faussart", 1819698121, [2345684], ["X2_2HGlaive_Legendary_Spiritborn_base11"]], ["legendary", "Crossbow2H", "Hand Ballista", 3320742275, [2345686], ["X2_2HCrossbow_Legendary_Generic_base11"]], ["legendary", "Staff", "Wyrmcurse Stave", 4131558205, [2345715, 2610708], ["X2_2HStaff_Legendary_Sorcerer_base12", "X2_2HStaff_Legendary_Sorcerer_base13_Warplans"]], ["legendary", "Staff", "Briny-Eye Staff", 4131558204, [2345724], ["X2_2HStaff_Legendary_Sorcerer_base11"]], ["legendary", "Polearm", "War Javelin", 2665147362, [2345730], ["X2_2HPolearm_Legendary_Generic_base12"]], ["legendary", "Polearm", "Inlaid Halberd", 2665147361, [2345733], ["X2_2HPolearm_Legendary_Generic_base11"]], ["legendary", "Mace2H", "Laden War Club", 1832684968, [2345736], ["X2_2HMace_Legendary_Generic_base12"]], ["legendary", "Axe2H", "Oikos-Hewer", 886197104, [2345750], ["X2_2HAxe_Legendary_Generic_base12"]], ["legendary", "Axe2H", "Tyrant Labrys", 886197103, [2345763, 2610690], ["X2_2HAxe_Legendary_Generic_base11", "X2_2HAxe_Legendary_Generic_base13_Warplans"]], ["legendary", "Sword2H", "Spathion", 2193423713, [2345767, 2610710], ["X2_2HSword_Legendary_Generic_base12", "X2_2HSword_Legendary_Generic_base13_Warplans"]], ["legendary", "Sword2H", "Keen Kopis", 2193423712, [2345778], ["X2_2HSword_Legendary_Generic_base11"]], ["legendary", "Wand", "Noblewoman's Dowel", 1507531495, [2346749, 2610688], ["X2_1HWand_Legendary_Generic_base12", "X2_1HWand_Legendary_Generic_base13_Warplans"]], ["legendary", "Dagger", "Ceremonial Kopis", 2094985479, [2349499], ["X2_1HDagger_Legendary_Generic_base12"]], ["legendary", "Dagger", "Goat-Footed Dagger", 2094985478, [2353082], ["X2_1HDagger_Legendary_Generic_base11"]], ["legendary", "Focus", "Timeworn Conduit", 1927831186, [2354368], ["X2_1HFocus_Legendary_Generic_base11"]], ["legendary", "Glaive", "Ironfeather Glaive", 1819698120, [2356236], ["X2_2HGlaive_Legendary_Generic_base10"]], ["legendary", "Scythe2H", "Gravegoods", 3132332514, [2356290], ["X2_2HScythe_Legendary_Generic_base12"]], ["legendary", "Scythe", "Foreign Claw", 2021841707, [2356540], ["X2_1HScythe_Legendary_Generic_base10"]], ["legendary", "Bow", "Demotic Longbow", 3172850520, [2356542], ["X2_2HBow_Legendary_Generic_base10"]], ["legendary", "Quarterstaff", "Lotus-Eater Quarterstaff", 4054921640, [2356831, 2610702], ["X2_2HQuarterstaff_Legendary_Generic_base10", "X2_2HQuarterstaff_Legendary_Generic_base13_Warplans"]], ["legendary", "Focus", "Seahag's Reproach", 1927831187, [2356945, 2610676], ["X2_1HFocus_Legendary_Generic_base12", "X2_1HFocus_Legendary_Generic_base13_Warplans"]], ["legendary", "Crossbow2H", "Bo'a Crossbow", 3320742274, [2357059], ["X2_2HCrossbow_Legendary_Generic_base10"]], ["legendary", "Boots", "Skovosian Buskin", null, [2360469, 2610712], ["X2_Boots_Legendary_Generic_base14", "X2_Boots_Legendary_Generic_base16_Warplans"]], ["legendary", "ChestArmor", "Thalassic Cuirass", null, [2360471], ["X2_Chest_Legendary_Generic_base14"]], ["legendary", "Gloves", "Askari Greaves", null, [2360473, 2610716], ["X2_Gloves_Legendary_Generic_base14", "X2_Gloves_Legendary_Generic_base16_Warplans"]], ["legendary", "Helm", "Spectacle's Cowl", null, [2360475], ["X2_Helm_Legendary_Generic_base14"]], ["legendary", "Legs", "Noble Chiton", null, [2360477], ["X2_Pants_Legendary_Generic_base14"]], ["legendary", "Sword", "Falkata", 2397813550, [2361970, 2611046], ["X2_1HSword_Legendary_Generic_base12", "X2_1HSword_Legendary_Generic_base13_Warplans"]], ["legendary", "Wand", "Dylithos Rod", 1507531494, [2361976], ["X2_Wand_Legendary_Generic_base11"]], ["legendary", "Sword", "Ouruboric Spatha", 1639170379, [2361978], ["X2_1HSword_Legendary_Generic_base11"]], ["legendary", "Wand", "Oracle's Wand", 1507531493, [2362033, 2610722], ["X2_Wand_Legendary_Generic_base10", "X2_Wand_Legendary_Generic_base12_Warplans"]], ["unique", "FocusBookOffHand", "Gospel of the Devotee", 2686474331, [2363567], ["1HFocus_Unique_Necro_100"]], ["unique", "Sword", "Sabre of Tsasgal", 2397813556, [2363572], ["1HSword_Unique_Barb_103"]], ["unique", "Gloves", "Hesha e Kesungi", null, [2363606, 2425824], ["Gloves_Unique_Spiritborn_100", "S10_Gloves_Unique_Spiritborn_100_Gloves"]], ["unique", "Legs", "Kilt of\xA0Blackwing", 2331951361, [2363617], ["Pants_Unique_Druid_002"]], ["unique", "Ring", "Galvanic\xA0Azurite", 3468537847, [2363629], ["Ring_Unique_Sorc_102"]], ["legendary", "Axe", "Temitian Labrys", 3571521690, [2368470], ["X2_1HAxe_Legendary_Generic_base11"]], ["legendary", "Staff", "Harpydory", 4131558203, [2379647], ["X2_2HStaff_Legendary_Sorcerer_base10"]], ["legendary", "Mace", "Spinamikra", 254083121, [2379662], ["X2_1HMace_Legendary_Generic_base10"]], ["legendary", "Axe2H", "Goregaze Axe", 886197102, [2379669], ["X2_2HAxe_Legendary_Generic_base10"]], ["legendary", "Mace2H", "Spinalonga", 1832684966, [2379675], ["X2_2HMace_Legendary_Generic_base10"]], ["legendary", "Mace2H", "Rendskull Mace", 1832684967, [2385081, 2610698], ["X2_2HMace_Legendary_Generic_base11", "X2_2HMace_Legendary_Generic_base13_Warplans"]], ["legendary", "Flail", "Beastbreaker", 1245922629, [2394970], ["X2_1HFlail_Legendary_Generic_uniq01"]], ["legendary", "Flail", "Vile Censer", 1245922630, [2394973], ["X2_1HFlail_Legendary_Generic_uniq02"]], ["legendary", "Flail", "Chain Hammer", 1245922632, [2394977], ["X2_1HFlail_Legendary_Generic_uniq04"]], ["legendary", "Flail", "Skullcracker", 1245922633, [2394979, 2610674], ["X2_1HFlail_Legendary_Generic_uniq05", "X2_1HFlail_Legendary_Generic_uniq10_Warplans"]], ["legendary", "Flail", "Skinripper", 1245922634, [2394981], ["X2_1HFlail_Legendary_Generic_uniq06"]], ["legendary", "Flail", "Spiked Flail", 1245922635, [2394985], ["X2_1HFlail_Legendary_Generic_uniq07"]], ["legendary", "Flail", "Rotted Effigy", 1245922636, [2396680], ["X2_1HFlail_Legendary_Generic_uniq08"]], ["legendary", "Mace", "Askari Mace", 254083123, [2397564], ["X2_1HMace_Legendary_Generic_base12"]], ["unique", "Mace", "Herald's Morningstar", 1012726263, [2420785], ["1HMace_Unique_Paladin_001"]], ["unique", "Shield", "Gate of the Red Dawn", 3988898300, [2420940], ["1HShield_Unique_Paladin_001"]], ["unique", "Ring", "Argent Veil", 2650964165, [2429563], ["Ring_Unique_Paladin_001"]], ["unique", "Shield", "Ward of the White Dove", 3988898302, [2430686], ["1HShield_Unique_Paladin_003"]], ["unique", "Boots", "March of the Stalwart Soul", 1432825617, [2439586], ["Boots_Unique_Paladin_001"]], ["unique", "Sword", "Supplication", 2397813551, [2439786], ["1HSword_Unique_Paladin_001"]], ["unique", "Sword2H", "Red Sermon", 2952066882, [2445950], ["2HSword_Unique_Paladin_002"]], ["unique", "Helm", "Judicant's Glaivehelm", 3095284816, [2446553], ["Helm_Unique_Paladin_002"]], ["unique", "Boots", "Path of the Emissary", 4202452917, [2462030], ["Boots_Unique_Spiritborn_001"]], ["unique", "Mace", "Orsivane", 1012726266, [2463632], ["1HMace_Unique_Sorc_100"]], ["unique", "Boots", "Khamsin Steppewalkers", 257793376, [2465761], ["Boots_Unique_Druid_101"]], ["unique", "Mace", "Mace of King Leoric", 1012726267, [2469878], ["1HMace_Unique_Necro_100"]], ["unique", "Flail", "Light's Rebuke", 1245922637, [2470102], ["1HFlail_Unique_Paladin_003"]], ["unique", "Shield", "Herald of Zakarum", 3988898301, [2472779], ["1HShield_Unique_Paladin_004"]], ["unique", "Shield", "Cathedral's Song", 3988898299, [2473929], ["1HShield_Unique_Paladin_005"]], ["unique", "Gloves", "Dawnfire", 1835017370, [2474458], ["Gloves_Unique_Paladin_003"]], ["unique", "Amulet", "Sanctis of Kethamar", 2403703983, [2475969], ["Amulet_Unique_Paladin_002"]], ["unique", "Sword", "Griswold's Opus", 2397813549, [2476977], ["1HSword_Unique_Paladin_002"]], ["unique", "Axe2H", "Sundered Night", 1644840242, [2478180], ["2HAxe_Unique_Paladin_001"]], ["unique", "Legs", "Chainscourged Mail", null, [2478941], ["Pants_Unique_Barb_101"]], ["unique", "ChestArmor", "Mantle of the Grey", null, [2479144], ["Chest_Unique_Paladin_001"]], ["unique", "Ring", "Seal of the Second Trumpet", 3468537906, [2479735], ["Ring_Unique_Paladin_002"]], ["unique", "Legs", "Arcadia", null, [2479864], ["Pants_Unique_Paladin_002"]], ["unique", "Amulet", "Judgment of Auriel", 1586130241, [2510762], ["Amulet_Unique_Paladin_003"]], ["unique", "Ring", "Wreath of Auric Laurel", 2650964171, [2512051], ["Ring_Unique_Paladin_003"]], ["unique", "Flail", "Sunbrand", 1245922631, [2513539], ["1HFlail_Unique_Paladin_004"]], ["unique", "Ring", "Wendigo Brand", 3468537873, [2538578], ["Ring_Unique_Generic_103"]], ["legendary", "Mace2H", "Deathshead", 2591328111, [2543710], ["X2_2HMace_Legendary_Generic_uniq17"]], ["unique", "Ring", "Lurid Pact", 2882705665, [2547783], ["Ring_Unique_Warlock_001"]], ["unique", "Sword", "Elegy", 2397813552, [2548620], ["1HSword_Unique_Warlock_001"]], ["unique", "Sword2H", "Anathema of the Primes", 2952066858, [2548622], ["2HSword_Unique_Warlock_001"]], ["unique", "Axe2H", "Dirge of Odium", 1644840244, [2548626], ["2HAxe_Unique_Warlock_001"]], ["unique", "Mace", "Spine of Tathamet", 1012726264, [2548631], ["1HMace_Unique_Warlock_001"]], ["unique", "Mace2H", "Scepter of the Three", 2591328111, [2548633], ["2HMace_Unique_Warlock_001"]], ["unique", "Dagger", "Litany of Sable", 2853628649, [2548635], ["1HDagger_Unique_Warlock_001"]], ["unique", "Focus", "Infernal Homunculus", 2228457557, [2548638], ["1HFocus_Unique_Warlock_001"]], ["unique", "Flail", "Scourge of Duriel", 1245922661, [2548640], ["1HFlail_Unique_Warlock_001"]], ["unique", "Staff", "Cluckonomicon", 2226665850, [2548918], ["2HStaff_Unique_AF_001"]], ["unique", "Ring", "Sire of Sin", 3468537879, [2549136], ["Ring_Unique_Warlock_002"]], ["unique", "Ring", "Hecaton Chasm", 2882705663, [2549143], ["Ring_Unique_Warlock_003"]], ["unique", "Ring", "Seal of the Ophanim", 2882705664, [2549147], ["Ring_Unique_Warlock_004"]], ["unique", "Ring", "The Fecund Seal", 2882705661, [2549149], ["Ring_Unique_Warlock_005"]], ["unique", "Ring", "Hellbrand Signet", 3468537844, [2549153], ["Ring_Unique_Warlock_006"]], ["unique", "Ring", "The Eightfold Idol", 2882705667, [2549155], ["Ring_Unique_Warlock_007"]], ["unique", "Amulet", "Seed of Horazon", 1817871734, [2549159], ["Amulet_Unique_Warlock_001"]], ["unique", "Helm", "Nails of the Gore-Crowned", 3055106807, [2549162], ["Helm_Unique_Warlock_001"]], ["unique", "ChestArmor", "Fleshwrit Carapace", null, [2549164], ["Chest_Unique_Warlock_001"]], ["unique", "Gloves", "Gauntlets of Sheol", 1794839361, [2549166], ["Gloves_Unique_Warlock_001"]], ["unique", "Legs", "Kabraxis' Will", null, [2549168], ["Pants_Unique_Warlock_001"]], ["unique", "Boots", "Footfalls of the Waning World", 1762440728, [2549170], ["Boots_Unique_Warlock_001"]], ["unique", "Boots", "Hellhound's Sabatons", 1626490101, [2549200], ["Boots_Unique_Warlock_002"]], ["unique", "ChestArmor", "Ae'grom's Schism", null, [2549203], ["Chest_Unique_Warlock_002"]], ["unique", "Gloves", "Hand of Apotheosis", 2703581493, [2549205], ["Gloves_Unique_Warlock_002"]], ["unique", "Gloves", "Thrice-Woven Nightmare", 595318239, [2549208], ["Gloves_Unique_Warlock_003"]], ["unique", "Gloves", "Hands of the Worldbreaker", null, [2549210], ["Gloves_Unique_Warlock_004"]], ["unique", "Helm", "Cowl of Malefic Torment", 243620973, [2549212], ["Helm_Unique_Warlock_002"]], ["unique", "Helm", "Cage of Madness", 2430325015, [2549214], ["Helm_Unique_Warlock_003"]], ["unique", "Helm", "Rictus of Terror", 552726845, [2549216], ["Helm_Unique_Warlock_004"]], ["unique", "Helm", "Bridle of Tor'Baalos", 2790172319, [2549218], ["Helm_Unique_Warlock_005"]], ["unique", "Legs", "Sashes of the Wretched", null, [2549220], ["Pants_Unique_Warlock_002"]], ["unique", "Legs", "Bindings of Attrition", null, [2549222], ["Pants_Unique_Warlock_003"]], ["unique", "Legs", "Morlu Fleshward", null, [2549224], ["Pants_Unique_Warlock_004"]], ["unique", "Amulet", "Moloch's Beating Flame", 1817871739, [2549226], ["Amulet_Unique_Warlock_002"]], ["unique", "Amulet", "Night Terror", 1817871735, [2549228], ["Amulet_Unique_Warlock_003"]], ["unique", "Amulet", "The Hemat Stone", 1817871736, [2549230], ["Amulet_Unique_Warlock_004"]], ["unique", "Focus", "Eye of Baal", 1160822940, [2549232], ["1HFocus_Unique_Warlock_002"]], ["legendary", "Axe", "Gorgon's Labrys", 3571521689, [2552099], ["X2_1HAxe_Legendary_Generic_base10"]], ["legendary", "Dagger", "Athame of the Eye", 2853628623, [2552112], ["X2_1HDagger_Legendary_Generic_uniq18"]], ["legendary", "Sword", "Zeta Khopesh", 2397813525, [2552117], ["X2_1HSword_Legendary_Generic_uniq19"]], ["legendary", "Axe", "Antistrophic Axe", 35197535, [2556064], ["X2_1HAxe_Legendary_Generic_uniq14"]], ["unique", "Sword", "The Blade of Sight Aflame", 2397813550, [2559813], ["1HSword_Unique_Warlock_002"]], ["unique", "Helm", "Autumnal Crown", 3148654398, [2559856], ["Helm_Unique_Druid_101_x2"]], ["unique", "Amulet", "Echo of Kwatli", 2403703954, [2567888], ["Amulet_Unique_Spiritborn_101"]], ["unique", "Amulet", "Protean Heart", 2403703950, [2567890], ["Amulet_Unique_Spiritborn_102"]], ["unique", "Amulet", "Widow's Web", 2403703980, [2567931], ["Amulet_Unique_Spiritborn_103"]], ["unique", "Gloves", "Dark Howl", 1932781287, [2570630], ["Gloves_Unique_Druid_01_x2"]], ["unique", "Boots", "Greenwalker's Oath", 2495238850, [2570935], ["Boots_Unique_Druid_01_x2"]], ["unique", "OffHandTotem", "Ifeh's Dire Totem", 2303637104, [2571318], ["1HTotem_Unique_Druid_01_x2"]], ["unique", "Scythe2H", "Eggcecutioner", 3062826230, [2571332], ["2HScythe_Unique_AF_001"]], ["unique", "ChestArmor", "Heart of Azgar", null, [2571351], ["Chest_Unique_Druid_97_x2"]], ["unique", "Ring", "Dirge of Airidah", 3468537907, [2571869], ["Ring_Unique_Druid_01_x2"]], ["unique", "Ring", "Greenwalker's Signet", 3468537882, [2571975], ["Ring_Unique_Druid_02_x2"]], ["unique", "Polearm", "Coop de Gr\xE2ce", 1310402153, [2572424], ["2HPolearm_Unique_AF_001"]], ["unique", "Ring", "Fractured Runestone", 3527117953, [2572848], ["Ring_Unique_Druid_03_x2"]], ["unique", "Ring", "Accord of the Wilds", 1903996985, [2573042], ["Ring_Unique_Druid_04_x2"]], ["unique", "Ring", "Mark of the Old Wolf", 3468537848, [2573106], ["Ring_Unique_Druid_05_x2"]], ["unique", "Ring", "Fury of the Wilds", 1903997022, [2574414], ["Ring_Unique_Druid_06_x2"]], ["unique", "Ring", "Might of the Ursine", 1903997050, [2574426], ["Ring_Unique_Druid_07_x2"]], ["unique", "Mace2H", "Purified Lightbringer", 2591328109, [2574434], ["2HMace_Unique_Druid_100_x2"]], ["unique", "Bow", "Cassia's Grace", 3931493631, [2580668], ["2HBow_Unique_Rogue_002_x2"]], ["unique", "Gloves", "Fist of the Iron Rose", 3081508517, [2580715], ["Gloves_Unique_Rogue_001_x2"]], ["unique", "Gloves", "Sea Lord's Fine Gloves", 2901584865, [2580846], ["Gloves_Unique_Rogue_002_x2"]], ["unique", "Dagger", "Etna's Lost Dagger", 2853628615, [2580865], ["1HDagger_Unique_Rogue_003_x2"]], ["unique", "Sword", "Misericorde", 2397813491, [2580898], ["1HSword_Unique_Rogue_001_x2"]], ["unique", "Boots", "Desperate March", 4061938947, [2581723], ["Boots_Unique_Rogue_001_x2"]], ["unique", "Amulet", "Emblem of Staalbreak", 2403703917, [2581798], ["Amulet_Unique_Barb_102_x2"]], ["unique", "Amulet", "Dark Stalker's Medallion", 2403703982, [2581809], ["Amulet_Unique_Barb_103_x2"]], ["unique", "Amulet", "Nomad's Longing Heart", 2403703978, [2581812], ["Amulet_Unique_Barb_104_x2"]], ["unique", "Amulet", "The Open Eye of Gorgorra", 2403703920, [2581814], ["Amulet_Unique_Barb_105_x2"]], ["unique", "Legs", "Shrouded Gift", null, [2582107], ["Pants_Unique_Rogue_001_x2"]], ["unique", "Dagger", "The Maestro", 2853628585, [2582515], ["1HDagger_Unique_Rogue_004_x2"]], ["unique", "ChestArmor", "The Relentless Heart", null, [2583609], ["Chest_Unique_Barb_102_x2"]], ["unique", "Gloves", "Might of Qual-Kehk", 1541211176, [2583613], ["Gloves_Unique_Barb_102_x2"]], ["unique", "Dagger", "Fang of the Vipermagi", 2853628648, [2584799], ["1HDagger_Unique_Sorc_100_x2"]], ["unique", "FocusBookOffHand", "Shanar's Resonance", 3014663072, [2584868], ["1HFocus_Unique_Sorc_102_x2"]], ["unique", "Ring", "Thundergod's Blessing", 3468537908, [2584899], ["Ring_Unique_Generic_104_x2"]], ["unique", "Helm", "Vision of the Firestorm", 235533145, [2584911], ["Helm_Unique_Sorc_102_x2"]], ["legendary", "Amulet", "Rathma's Amulet", 3125733808, [2584924], ["Amulet_Legendary_QST_Rathma_Reward"]], ["unique", "Staff", "Staff of Zerae", 595234045, [2585929], ["2HStaff_Unique_Sorc_101_x2"]], ["unique", "FocusBookOffHand", "Onyx Soul", 3014663072, [2586002], ["1HFocus_Unique_Sorc_103_x2"]], ["unique", "Ring", "Molten Band", 3468537940, [2586233], ["Ring_Unique_Sorc_103_x2"]], ["unique", "Ring", "Signet of Pelghain", 3468537915, [2586358], ["Ring_Unique_Generic_105_x2"]], ["unique", "Amulet", "Emberfury", 1570652872, [2586393], ["Amulet_Unique_Sorc_103_x2"]], ["unique", "Ring", "Drognan's Anguish", 3468537910, [2586422], ["Ring_Unique_Sorc_104_x2"]], ["unique", "Gloves", "Rimeblood", 3169250237, [2587261], ["Gloves_Unique_Sorc_103_x2"]], ["unique", "Gloves", "Levin Grasp", 1596380387, [2587293], ["Gloves_Unique_Sorc_102_x2"]], ["unique", "Gloves", "Hangman's Hand", 3860261771, [2587676], ["Gloves_Unique_Necro_103"]], ["unique", "ChestArmor", "Raiment of the Sea", null, [2587855], ["Chest_Unique_Sorc_100_x2"]], ["unique", "Gloves", "Deathgrip", 2466975805, [2587890], ["Gloves_Unique_Necro_104"]], ["unique", "Helm", "The Undercrown", 3788459071, [2587965], ["Helm_Unique_Necro_101"]], ["unique", "Ring", "Pact of Bone", 1903997119, [2587992], ["Ring_Unique_Necro_100_x2"]], ["unique", "Boots", "Gift of Frost", 1928117946, [2588103], ["Boots_Unique_Sorc_101_x2"]], ["unique", "ChestArmor", "Vengeful Sinew", null, [2588765], ["Chest_Unique_Necro_101_x2"]], ["unique", "Boots", "Blood Wake", 905572209, [2589327], ["Boots_Unique_Necro_102"]], ["unique", "Amulet", "Red Blessing", 2403703921, [2589351], ["Amulet_Unique_Necro_100_x2"]], ["unique", "Shield", "The Gloom Ward", 3988898264, [2589377], ["1HShield_Unique_Necro_101"]], ["unique", "Amulet", "Will of Rathma", 2403703952, [2589387], ["Amulet_Unique_Necro_102"]], ["unique", "Ring", "Omen of Pain", 3468537842, [2592146], ["Ring_Unique_Necro_102"]], ["unique", "Ring", "Ring of Starless Skies", 1903997083, [2629581], ["S14_Ring_Unique_Generic_104"]], ["unique", "Sword", "El'Druin, Sword of Justice", 2397813553, [2646273], ["S14_1HSword_Unique_Generic_002"]], ["unique", "Polearm", "Shattered Vow", 3423790504, [2646275], ["S14_2HPolearm_Unique_Generic_001"]], ["unique", "Sword2H", "The Grandfather", 2952066822, [2646279], ["S14_2HSword_Unique_Generic_001"]], ["unique", "Amulet", "Melted Heart of Selig", 2403703919, [2646281], ["S14_Amulet_Unique_Generic_100"]], ["unique", "ChestArmor", "Tyrael's Might", null, [2646285], ["S14_Chest_Unique_Generic_127"]], ["unique", "Helm", "Harlequin Crest", 4259099416, [2646291], ["S14_Helm_Unique_Generic_002"]], ["unique", "Helm", "Heir of Perdition", 3534216513, [2646293], ["S14_Helm_Unique_Generic_004"]], ["unique", "Helm", "Leoric's Crown", 2590632669, [2647147], ["Helm_Unique_Generic_005"]], ["unique", "ChestArmor", "Squirt's Blouse", null, [2647150], ["Chest_Unique_Generic_104"]], ["unique", "Gloves", "Nemesis Bracers", 2705487030, [2647154], ["Gloves_Unique_Generic_006"]], ["unique", "Axe2H", "Messerschmidt's Reaver", 1644840246, [2647156], ["2HAxe_Unique_Generic_001"]], ["unique", "Sword", "In-Geom", 2397813558, [2647158], ["1HSword_Unique_Generic_103"]], ["unique", "Polearm", "Arioc's Needle", 3423790532, [2647160], ["2HPolearm_Unique_Generic_002"]], ["unique", "Focus", "Henri's Perquisition", 2686474358, [2647162], ["1HFocus_Unique_Generic_001"]], ["unique", "Ring", "Stone of Jordan", 735733914, [2647166], ["Ring_Unique_Generic_108"]], ["unique", "ChestArmor", "Stealth", null, [2661619], ["Runeword_Stealth"]], ["unique", "ChestArmor", "Enigma", null, [2676290], ["Runeword_Enigma"]], ["unique", "Amulet", "Bell of the Bovine", 3432588865, [2677115], ["OPAL_Amulet_Unique_Generic_100"]], ["unique", "Scythe2H", "Infinity", 3132332480, [2677736], ["Runeword_Infinity_2HScythe"]], ["unique", "Helm", "Lore", null, [2678590], ["Runeword_Lore"]], ["unique", "Sword", "Spirit", 1639170345, [2678632], ["Runeword_Spirit_1HSword"]], ["unique", "ChestArmor", "Rain", null, [2683409], ["Runeword_Rain"]], ["unique", "Sword", "Call to Arms", 1639170345, [2685176], ["Runeword_CalltoArms_Sword"]], ["unique", "OffHandTotem", "Call to Arms", 2244791867, [2685189], ["Runeword_CalltoArms_OffHandTotem"]], ["unique", "FocusBookOffHand", "Ancient's Pledge", 2256019932, [2685416], ["Runeword_Ancients_Pledge_FocusBookOffHand"]], ["unique", "Axe", "Spirit", 3571521658, [2685703], ["Runeword_Spirit_Axe"]], ["unique", "FocusBookOffHand", "Spirit", 2256019932, [2685705], ["Runeword_Spirit_FocusBookOffHand"]], ["unique", "Staff", "Infinity", 4131558170, [2685831], ["Runeword_Infinity_Staff"]], ["unique", "Crossbow2H", "Infinity", 3320742241, [2685861], ["Runeword_Infinity_Crossbow2H"]], ["unique", "Mace2H", "Infinity", 1832684933, [2685863], ["Runeword_Infinity_Mace2H"]], ["unique", "Sword2H", "Infinity", 2193423679, [2685867], ["Runeword_Infinity_Sword2H"]], ["unique", "Polearm", "Infinity", 2665147329, [2685869], ["Runeword_Infinity_Polearm"]], ["unique", "Bow", "Infinity", 3172850488, [2685875], ["Runeword_Infinity_Bow"]], ["unique", "Polearm", "Insight", 2665147329, [2686143], ["Runeword_Insight_Polearm"]], ["unique", "Scythe2H", "Insight", 3132332480, [2686149], ["Runeword_Insight_Scythe2H"]], ["unique", "Axe2H", "Edge", 886197069, [2686237], ["Runeword_Edge_Axe2H"]], ["unique", "Sword2H", "Edge", 2193423679, [2686242], ["Runeword_Edge_Sword2H"]]], "prefixes": ["c red do not ship c paladin spear test", "relentless berserker s", "unyielding commander s", "steadfast berserker s", "bear clan berserker s", "resistant assailant s", "blood seal major 001", "blood seal major 002", "blood seal major 003", "blood seal minor 001", "blood seal minor 002", "blood seal minor 003", "blood seal minor 004", "blood seal major 004", "galvanized slasher s", "mired sharpshooter s", "conjuration master s", "prepared assailant s", "lightning dancer s", "starving ravager s", "breakneck bandit s", "vehement brawler s", "hellbent commander", "veteran brawler s", "toxic alchemist s", "necrotic carapace", "fell soothsayer s", "bold chieftain s", "inspiring leader", "storm splitter s", "icy alchemist s", "weapon master s", "test hit effect", "escape artist s", "blast trapper s", "ph resource cdr", "battle caster s", "sticker thought", "juggernaut oath", "dns conqueror s", "lord of blood s", "dns iron body s", "cut to the bone", "battle fervor s", "skullbreaker s", "mighty storm s", "bone breaker s", "blood getter s", "earthstriker s", "stormshifter s", "elementalist s", "tides of blood", "wanton rupture", "flamethrower s", "judgement oath", "the penitent s", "nature s reach", "nightstalker s", "stoneworker s", "bladedancer s", "seismic shift", "stormchaser s", "coldbringer s", "shadow soaked", "nighthowler s", "opportunist s", "high velocity", "flamewalker s", "gravitational", "infiltrator s", "shard of dawn", "ph thorn heal", "blood boiling", "executioner s", "lightning rod", "powershifting", "heavy hitting", "raid leader s", "irrepressible", "accelerating", "wind striker", "edgemaster s", "shadowslicer", "dust devil s", "skinwalker s", "osseous gale", "assimilation", "subterranean", "juggernaut s", "rejuvenating", "winter touch", "rip and tear", "perforator s", "angelic oath", "overwhelming", "misanthropic", "joltkeeper s", "progenitor s", "overcharged", "dire wolf s", "enshrouding", "trickster s", "snowguard s", "stormclaw s", "splintering", "luckbringer", "vanquishing", "snap frozen", "sacrificial", "storm swell", "ghostwalker", "exploiter s", "mage lord s", "needleflare", "frostbitten", "stormcrow s", "unrelenting", "bristleback", "tormentor s", "spirit bond", "firestarter", "clandestine", "zealot oath", "revelator s", "great storm", "archdruid s", "remorseless", "pyroclastic", "overheating", "grenadier s", "sunderfrost", "battle mad", "death wish", "iron blood", "windlasher", "energizing", "protecting", "flash fire", "frostblitz", "serpentine", "shepherd s", "crashstone", "snowveiled", "incendiary", "earthguard", "everliving", "cadaverous", "recharging", "rebounding", "insatiable", "vanguard s", "sanctified", "neurotoxic", "aggressive", "enfeebling", "methodical", "cremator s", "sickfoot s", "brawler s", "starlight", "conceited", "shockwave", "deadeye s", "mangler s", "ballistic", "shattered", "symbiotic", "prodigy s", "fastblood", "raw might", "bruiser s", "duelist s", "shivering", "bulwark s", "apostle s", "shifter s", "envenomed", "embattled", "malicious", "insidious", "gorefeast", "obstinate", "bane link", "nefarious", "tenderize", "impairing", "trapper s", "lingering", "vulpine s", "ferocious", "balanced", "ravenous", "vengeful", "devilish", "ranger s", "vigorous", "moonrage", "virulent", "ruthless", "raider s", "reaper s", "wildbolt", "coldclip", "menacing", "squire s", "virtuous", "crushing", "sadistic", "wyward s", "galvanic", "scornful", "blasting", "writhing", "smiting", "mangled", "charged", "rotting", "cheat s", "slaking", "glacial", "encased", "umbrous", "hulking", "requiem", "eluding", "aphotic", "undying", "jolting", "ominous", "demonic", "sapping", "stable", "craven", "hectic", "brutal", "rapid", "tidal", "agile", "zappy"], "suffixes": ["do not ship ph of judicator distant damage", "horadric seal of lengthened destruction", "horadric seal of the hunter s slaughter", "horadric seal of the liberated lupine", "horadric seal of ursine destruction", "horadric seal of the ferocious hunt", "horadric seal of ursine protection", "horadric seal of the raging storm", "horadric seal of hastened strikes", "horadric seal of the stone slayer", "horadric seal of ferocious blasts", "dns of justice faith restoration", "horadric seal of waltzing light", "horadric seal of prolonged fury", "horadric seal of earthen might", "horadric seal of fortification", "horadric seal of petrification", "horadric seal of fragmentation", "redesign of metamorphic stone", "horadric seal of deadly light", "horadric seal of the werebear", "of the relentless armsmaster", "ph of 100 dodge during evade", "of the juggernaut s covenant", "horadric seal of restoration", "dns of the supportive rally", "of the rampaging werebeast", "of the unconstrained beast", "of elemental constellation", "horadric seal of wild fury", "of the deflecting barrier", "of the unholy confederate", "dns of better retribution", "horadric seal of rapidity", "horadric seal of the wolf", "of vocalized empowerment", "ph of attack reset evade", "of debilitating darkness", "of the changeling s debt", "of overwhelming currents", "dns of zealot battlerage", "dns of righteous pursuit", "of the zealot s covenant", "of tyrael s jurisdiction", "dns of executive arbiter", "dns of the healing rally", "horadric seal of needles", "of the untarnished blaze", "ph of ensnaring current", "of the bounding conduit", "of lagera s sovereignty", "dns of aura retribution", "of the arbiter s zephyr", "horadric seal of squall", "of alchemical advantage", "of elemental attunement", "of unstable imbuements", "of debilitating toxins", "of the unbroken tether", "of the vile apothecary", "of the flaming rampage", "of bristling vengeance", "of kinetic suppression", "of herculean spectacle", "of the solitary shadow", "of incendiary fissures", "of verdant restoration", "of the light s mending", "dns of the golden nova", "of the unleashed beast", "of fiendish oppression", "of ensnared efficiency", "of grasping whirlwind", "of the dire whirlwind", "of perpetual stomping", "of the trampled earth", "of imitated imbuement", "ph of 3 evade charges", "of frenzied onslaught", "of singed extremities", "of crippling darkness", "of splintering energy", "of the malignant pact", "of the agitated winds", "of rapid ossification", "of splintering shards", "of concussive strikes", "of unnatural movement", "of recalling feathers", "of empowered feathers", "of temporal incisions", "of shattered defenses", "of delayed extinction", "of the northern guard", "dns of hearty resolve", "of pilgrim s progress", "of angelic masterwork", "of ancient efficiency", "of ancient assistance", "of encroaching wrath", "of encircling blades", "of nature s savagery", "of the ursine horror", "of uncanny treachery", "of siphoned victuals", "of the frozen tundra", "of the blurred beast", "of the prudent heart", "of cluster munitions", "of the decrepit aura", "of artful initiative", "of rallying reversal", "of compound fracture", "of natural selection", "of the orange herald", "of invigorating will", "of the rushing wilds", "of electrified claws", "of siphoning strikes", "of akarat s blessing", "dns of valor defense", "of unstoppable force", "of heavenly strength", "of natural instincts", "of the followed path", "of mending obscurity", "of ursine protection", "of lupine protection", "of the blazing demon", "of shrouding shadows", "of the iron warrior", "of ancestral echoes", "of the crowded sage", "of volatile shadows", "of engulfing flames", "of ancestral charge", "of pestilent points", "of inexorable force", "of the sacrilegious", "of shredding blades", "of poisonous clouds", "of shattering steel", "of combined strikes", "of falling feathers", "of redirected force", "of tenuous survival", "of anger management", "of elemental acuity", "of creeping cadaver", "of amplified damage", "of forward momentum", "of mind s awakening", "of bitter infection", "of impending deluge", "of celestial strife", "of lapa s scripture", "of the shapeshifter", "of natural defenses", "of diabolical armor", "of ritual synthesis", "of concussive blend", "of the demonologist", "of demonic strength", "of the sigil master", "of the fleet footed", "of berserk ripping", "of the calm breeze", "of natural balance", "of bursting venoms", "of ancestral force", "of piercing static", "of coalesced blood", "of thickened blood", "of ultimate shadow", "of shielding bones", "of tempering blows", "of frozen memories", "of the frozen wake", "of shattered stars", "of explosive verve", "of rathma s chosen", "of abundant energy", "of punishing speed", "of the great feast", "of the long shadow", "of sundered ground", "of the rabid beast", "of unyielding hits", "of inevitable fate", "of fevered mauling", "of the cursed aura", "of tenuous agility", "of simple reprisal", "of potent exchange", "of anticline burst", "of the poison sorc", "dns cc area damage", "of the indomitable", "of the golden hour", "of holy punishment", "of human ingenuity", "of fathomless dark", "of prolonged death", "of avian swiftness", "of furious impulse", "of target practice", "of the poison claw", "of death s defense", "of bountiful anger", "of limitless rage", "of voracious rage", "of cyclonic force", "of the aftershock", "of the unsatiated", "of binding embers", "of quickening fog", "of bursting bones", "of untimely death", "of hardened bones", "of the unwavering", "of elusive menace", "of the dark dance", "of resurgent life", "of the calculated", "of creeping death", "of elemental fate", "of the agile wolf", "of binding morass", "of accursed touch", "of frosty strides", "of nebulous brews", "of reactive armor", "of poppin potions", "of endless talons", "dns juggernaut cc", "of jacques fervor", "of righteous rage", "dns of discipline", "of dazzling light", "of sanctification", "of the pack alpha", "of grim prognosis", "of scorching heat", "of deeper shadows", "of avian guarding", "of the perceptive", "of endless plague", "of ill temperance", "of the relentless", "of cold judgement", "of merciless cold", "of searing impact", "of the swift wolf", "of crushing earth", "of the stone fist", "of exsanguination", "of the rapid void", "of numbing wrath", "of the protector", "of the expectant", "of giant strides", "of mending stone", "of the dark howl", "of conflagration", "of ancient flame", "of piercing cold", "of concentration", "of exposed flesh", "of shared misery", "of searing wards", "of determination", "of ignoring pain", "of spellbreaking", "of frozen terror", "of tempting fate", "of the lionheart", "of metamorphosis", "of charged flash", "of layered wards", "of apogeic furor", "of contamination", "of proselytizing", "dns of salvation", "dns thorns taunt", "of glynn s anvil", "of the judicator", "of contemplation", "dns of expiation", "of cauterization", "of the centipede", "of the unbending", "of the ferocious", "of the incarnate", "of the resilient", "of the bountiful", "of abundant rage", "of the rupturing", "of ancient haste", "of guttural yell", "of booming voice", "of prolific fury", "of the enchanter", "of petrification", "of the versatile", "of death rattles", "of sharpshooters", "of righteousness", "of the fanatical", "of chained power", "of berserk fury", "of burning rage", "of disobedience", "of arrow storms", "of frozen orbit", "of putrefaction", "of stolen vigor", "of the wildrage", "of potent blood", "of the stampede", "of the embalmer", "of the clipshot", "of focused rage", "of adaptability", "of exhilaration", "of the moonrise", "of fierce winds", "of the firebird", "of apprehension", "of forest power", "of plains power", "of interdiction", "of the fortress", "of kyle s wrath", "of the valintyr", "of barbed roses", "of the disciple", "of swift spirit", "of hale s salve", "of holy cadence", "of utmost glory", "of chastisement", "of endless fury", "of debilitation", "of rejuvenation", "of the devourer", "of entrenchment", "of the resolute", "of the spirited", "of flowing rage", "of crazed speed", "of the virtuoso", "of ancient fury", "of the mad bear", "of the werebear", "of the werewolf", "of hasty allies", "of preservation", "of spiked armor", "of ruthlessness", "of resoluteness", "of flagellation", "of inquisitions", "of the summoner", "of the wrathful", "of the infernal", "of safeguarding", "of earthquakes", "of retribution", "of retaliation", "of hewed flesh", "of transfusion", "of the tempest", "of reanimation", "of biting cold", "of lethal dusk", "of noxious ice", "of gore quills", "ph of resource", "ph of movement", "of infestation", "of death chill", "of overheating", "of fleet wings", "of hit and run", "of wolf s rain", "of watkins law", "of firm decree", "of malevolence", "of the warpath", "of the gorilla", "of superiority", "of opportunity", "of persistence", "of restoration", "of the fervent", "of the enraged", "of rearmarment", "of quick hands", "of the primary", "of the revered", "of innervation", "of arcane ward", "of wild swipes", "of the cyclone", "of fulmination", "of enchantment", "of foundations", "of coagulation", "of the gambler", "of bloodthirst", "of application", "of concussions", "of shellacking", "of devastation", "of proficiency", "of bul kathos", "of the umbral", "of inner calm", "of armageddon", "of corruption", "of efficiency", "of the damned", "of the picana", "of the barber", "ph of offense", "ph of defense", "ph of utility", "of wild claws", "of pestilence", "of true sight", "of soil power", "of deflection", "of turbulence", "of assistance", "dns thorns dd", "of dedication", "of excellence", "of mutilation", "of immolation", "of misfortune", "of affliction", "of impediment", "of the jaguar", "of the hunter", "of the seeker", "of travelling", "of the robust", "of domination", "of the brawny", "of the rugged", "of volatility", "of protection", "of revilement", "of the bloody", "of the slayer", "of the elders", "of channeling", "of refutation", "of entrapment", "of combustion", "of the ursine", "of the lupine", "of feral rage", "of companions", "of phlogiston", "of absorption", "of shattering", "of thundering", "of nimbleness", "of robustness", "of punishment", "of conviction", "of discipline", "of distortion", "of demon skin", "of the depths", "of the occult", "of subversion", "of durability", "of virtuosity", "of serration", "of the alpha", "of quicksand", "of tal rasha", "of omnipower", "of slaughter", "of sly steps", "of iron rain", "of avoidance", "of sky power", "of endurance", "of ascension", "of salvation", "of dominance", "of militance", "of authority", "of walloping", "of thrashing", "of precision", "of the eagle", "of bloodshed", "of technique", "of cruelness", "of abundance", "of abatement", "of expertise", "of intricacy", "of supremacy", "of brutality", "of the hardy", "of the burly", "of tenderize", "of arrogance", "of aftermath", "of the storm", "of the wilds", "of the raven", "of frigidity", "of frostbite", "of discharge", "of starfalls", "of the adept", "of swiftness", "of lifesteal", "of infusions", "of dexterity", "of tinkerers", "of massacres", "of intensity", "of lethality", "of attrition", "of judgement", "of mediation", "of dogmatism", "of summoning", "of the demon", "of the abyss", "of occultism", "of legend 1", "of legend 2", "of surprise", "of the void", "of movement", "of audacity", "of trickery", "of momentum", "of tenacity", "of alacrity", "of finality", "of valiance", "of exorcism", "of calamity", "of ignition", "of toxicity", "of shocking", "of the deft", "of the wolf", "of the vine", "of algidity", "of feedback", "of vitality", "of lamellar", "of clotting", "of survival", "of injuries", "of chilling", "of severing", "of deadeyes", "of deftness", "of panaceas", "of infusion", "of shrapnel", "of grenades", "of exposure", "of devotion", "of apostles", "of celerity", "of contempt", "of divinity", "of hellfire", "of darkness", "of elements", "of defense", "of utility", "of fortune", "of torment", "of synergy", "of revenge", "of loyalty", "of shelter", "of impetus", "of exploit", "of assault", "of command", "of needles", "of prowess", "of renewal", "of rampage", "of thunder", "of numbing", "of winters", "of current", "of mastery", "of warding", "of minions", "of flaying", "of spirits", "of innards", "of stygian", "of shrouds", "of shadows", "of corpses", "of reapers", "of quivers", "of cruelty", "of penance", "of orisons", "of summons", "of insight", "of alchemy", "of damage", "of anemia", "of terror", "of heresy", "of spikes", "of escape", "of warmth", "of malice", "of deluge", "of spirit", "of nature", "of embers", "of fervor", "of sparks", "of energy", "of hordes", "of ghouls", "of liches", "of graves", "of curses", "of blades", "of toxins", "of titans", "of prayer", "of purity", "of riches", "of might", "of gloom", "of decay", "of spite", "of haste", "of peril", "of scorn", "of unity", "of anger", "of earth", "of stone", "of pyres", "of gales", "of wisps", "of force", "of bones", "of shade", "of winds", "of riots", "of light", "of grace", "of chaos", "of wrath", "of glory", "of armor", "of brawn", "of lava", "of luck", "of wind", "of dusk", "of zeal"], "allowedCids": { "1887": [1889, 1891, 1893, 1895, 1897, 1899, 1901, 1903, 1905, 1907, 1909, 1911, 1913, 1915, 1917, 1919, 1921, 1923, 1925, 1927, 1929, 1931, 1933, 1935, 3941, 3943, 7271], "1943": [1945, 1947, 1949, 1951, 1953, 1955, 1957, 1959, 1961, 1963, 1967, 1969, 1971, 1973, 1975, 1977, 1979, 1981, 1983, 1985, 1987, 1989, 1991, 3945, 3947, 7269, 10207], "5221": [5221], "8775": [8829, 8883, 8885, 8887, 8889, 8891, 8893, 8895, 8897, 8899, 8903, 8905, 8907, 8909, 8911, 8913, 8915, 8917, 8919, 8921, 8923, 8925, 8927, 8929, 8931, 8933] } };
var appearanceByName = /* @__PURE__ */ new Map();
var appearanceBySno = /* @__PURE__ */ new Map();
for (const [quality, type, name, hash, snoIds, sourceKeys] of appearanceData.records) {
  const entry = { quality, type, name, hash, snoIds, sourceKeys };
  appearanceByName.set([quality, type, normalizeItemName(name)].join("|"), entry);
  for (const sno of snoIds) appearanceBySno.set(String(sno), entry);
}
var prefixes = new Set(appearanceData.prefixes);
var suffixes = new Set(appearanceData.suffixes);
var genericBases = /* @__PURE__ */ new Set(["amulet", "ring", "band", "sword", "axe", "mace", "dagger", "staff", "shield", "helm", "boots", "gloves", "pants", "wand", "focus", "bow", "crossbow", "gauntlets", "scythe"]);
var ocrUniques = new Map(Object.entries({
  "leric s crown": "Leoric's Crown",
  "leoric s crwn": "Leoric's Crown",
  "leric s crwn": "Leoric's Crown",
  "mloch s beating flame": "Moloch's Beating Flame",
  "mlch s beating flame": "Moloch's Beating Flame",
  "molch s beating flame": "Moloch's Beating Flame",
  "tuskhelm f joritz the mighty": "Tuskhelm of Joritz the Mighty",
  "ramaladni s magnum pus": "Ramaladni's Magnum Opus"
}));
function isShopEquipmentType(category, cid) {
  return appearanceData.allowedCids[category]?.includes(cid) === true;
}
function canonicalUniqueName(title) {
  const normalized = normalizeItemName(title);
  return normalizeItemName(ocrUniques.get(normalized) || normalized);
}
function baseNames(product, quality) {
  let text = normalizeItemName(product.name);
  if (!text) return [];
  if (quality === "unique") return [normalizeItemName(ocrUniques.get(text) || text)];
  for (const [alias, name] of Object.entries(library.aliases)) {
    text = (" " + text + " ").replaceAll(" " + alias + " ", " " + name + " ").trim();
  }
  for (const alias of library.reviewed) {
    if (String(alias.cid) === String(product.cid))
      text = (" " + text + " ").replaceAll(" " + normalizeItemName(alias.alias) + " ", " " + normalizeItemName(alias.name) + " ").trim();
  }
  const words = text.split(" "), candidates2 = /* @__PURE__ */ new Set([text]);
  for (let i = 1; i < words.length; i++) {
    const before = words.slice(0, i).join(" "), after = words.slice(i).join(" ");
    if (prefixes.has(before)) candidates2.add(after);
    if (suffixes.has(after) || after.startsWith("f ") && suffixes.has("of " + after.slice(2))) candidates2.add(before);
  }
  return candidates2;
}
function resolveProductIcon(product) {
  if (!product) return null;
  const verified = verifiedProductIcons[String(product.id)];
  if (verified && verified.name === product.name && verified.image === product.image && (product.categoryId == null || Number(product.categoryId) === verified.categoryId) && (product.cid == null || Number(product.cid) === verified.cid)) {
    return { src: verified.src || "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/gear-icon-" + verified.hash + ".webp", hash: verified.hash, exact: true, verified: true, evidence: "listing-photo" };
  }
  const cat = Number(product.categoryId), cid = Number(product.cid);
  const quality = cat === 1943 ? "unique" : cat === 1887 ? "legendary" : null;
  if (!quality || !appearanceData.allowedCids[cat]?.includes(cid)) return null;
  const types = library.cidTypes[cid];
  if (!types) return null;
  const hits = [];
  for (const name of baseNames(product, quality)) {
    if (quality === "legendary" && genericBases.has(name)) continue;
    for (const type of types) {
      const entry2 = appearanceByName.get([quality, type, name].join("|"));
      if (entry2) hits.push(entry2);
    }
  }
  if (quality === "unique" && product.identity) {
    const identity2 = normalizeItemName(product.identity);
    if (hits.some((e) => normalizeItemName(e.name) !== identity2) && types.some((t) => appearanceByName.has(["unique", t, identity2].join("|")))) return null;
  }
  if (product.itemSno != null) {
    const byId = appearanceBySno.get(String(product.itemSno));
    if (!byId || byId.quality !== quality || !types.includes(byId.type) || hits.length && !hits.includes(byId)) return null;
    hits.length = 0;
    hits.push(byId);
  }
  if (!hits.length || hits.some((e) => !e.hash || e.hash !== hits[0].hash)) return null;
  const entry = hits[0];
  return {
    src: "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/gear-icon-" + entry.hash + ".webp",
    hash: entry.hash,
    type: entry.type,
    name: entry.name,
    snoIds: entry.snoIds,
    sourceKeys: entry.sourceKeys,
    exact: true,
    verified: false,
    evidence: "all-gender-class-invariant"
  };
}
var resolvePanelIcon = resolveProductIcon;

// current-equipment.js
var PAGE_SIZE = 48;
var identityWords = (name) => canonicalUniqueName(name).split(" ").filter((w) => w.length > 2);
var greaterAffixProperty = [0, 5837, 5839, 5841, 5843];
function affixNameKey(value) {
  return String(value ?? "").trim().replace(/^%\s*/, "").replace(/[’‘]/g, "'").replace(/\s+/g, " ").toLowerCase();
}
function hasTargetAffix(actual, target) {
  if (target.horadric) return matchesHoradric(actual,target);
  if (target.otherIds?.includes(Number(actual.id))) return true;
  return target.id != null
    ? Number(actual.id) === target.id
    : affixNameKey(actual.name) === affixNameKey(target.name);
}
function searchForm(rule, required, page, grade) {
  const unique = rule.mode === "exact_unique";
  const titleSearch = unique && !!rule.reviewedIdentity;
  const keyword = titleSearch ? identityWords(rule.identityName).sort((a, b) => b.length - a.length)[0] : "";
  const tags = [...new Set(required.filter(a=>a.id!=null && !a.horadric && !a.otherIds?.length).map(a=>a.id))];
  if (unique && !titleSearch) tags.push(rule.identityTagId);
  return new URLSearchParams({
    site_id: "266",
    Game_id: "456",
    aid: "15943",
    top_cid: "2",
    level: "1",
    category_id: String(rule.categoryId),
    cid: String(rule.cid || ""),
    keyword: keyword || "",
    tid: tags.join(","),
    orderBy: "price asc",
    prop_ids: String(greaterAffixProperty[grade] || ""),
    page: String(page),
    perpage: String(PAGE_SIZE),
    get_about_multi_by_cid: "1"
  });
}
function currentEquipment(row, rule, required, budget, minGA, hiddenTags) {
  const cid = Number(row?.cid), cat = Number(rule.categoryId);
  if (Number(row?.top_cid) !== 2 || !isShopEquipmentType(cat, cid) || rule.cid && cid !== Number(rule.cid)) return null;
  if (rule.mode === "exact_unique" && canonicalUniqueName(row.title) !== canonicalUniqueName(rule.identityName)) return null;
  const item = { id: String(row.id), name: String(row.title || ""), categoryId: cat, cid, realm: "15943" };
  const availability = classifyEquipmentStock({ total: 1, list: [row] }, item);
  if (availability.state !== "available" || availability.price > budget) return null;
  if (!Array.isArray(row.tagList)) return null;
  const affixes = row.tagList.filter((a) => a && Number.isSafeInteger(Number(a.id)) && typeof a.name === "string" && !hiddenTags.has(Number(a.id))).map((a) => ({ id: Number(a.id), name: a.name }));
  if (!required.every((a) => affixes.some(actual => hasTargetAffix(actual,a)))) return null;
  const gaValue = row.baseprop?.["145"];
  const gaMatch = gaValue?.code === "greater_affix" && String(gaValue.name).match(/^(\d+) Greater Affix(?:es)?$/i);
  const ga = gaMatch ? Number(gaMatch[1]) : null;
  if (minGA > 0 && (ga === null || ga < minGA)) return null;
  let image = "";
  try {
    const url = new URL(row.icon_format);
    if (url.protocol === "https:" && !url.username && !url.password && (!url.port || url.port === "443") && ["assets.mmoexp.com", "b2c-static.p2pah.cn"].includes(url.hostname)) image = url.href;
  } catch {
  }
  return {
    ...item,
    identity: rule.identityName || rule.group,
    tagId: rule.identityTagId || null,
    price: availability.price,
    stock: Number(row.total),
    currency: "USD",
    image,
    ga,
    affixes
  };
}
async function currentPage({ rule, required, budget, minGA, mode, page, grade = mode === "ga" ? 4 : null, signal, identityTags: identityTags2, fetchImpl = fetch }) {
  await refreshSeasonListings();
  if (!eligibility.numbers.size) return {items:[],hasMore:false,next:null,checkedAt:Date.now()};
  const response = await fetchImpl("/ajax/goods", {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers: { "X-Requested-With": "XMLHttpRequest" },
    body: searchForm(rule, required, page, grade ?? (minGA === 4 ? 4 : null)),
    signal
  });
  if (!response.ok) throw Error("Store lookup failed");
  const index = (await response.json())?.goods?.index;
  const total = Number(index?.total), perPage = Number(index?.perpage);
  if (!Array.isArray(index?.list) || index.total == null || !Number.isSafeInteger(total) || total < index.list.length || !Number.isSafeInteger(perPage) || perPage < 1 || !index.list.length && page === 1 && total > 0) throw Error("Incomplete store response");
  const hiddenTags = new Set(identityTags2);
  for (const tag of Array.isArray(index.tag_unique) ? index.tag_unique : []) hiddenTags.add(Number(tag.id));
  const items = index.list.map((row) => currentEquipment(row, rule, required, budget, minGA, hiddenTags)).filter((item) => item && (grade === null || (grade === 0 ? (item.ga ?? 0) === 0 : item.ga === grade)));
  const morePages = index.list.length > 0 && page * perPage < total;
  const next = morePages ? { page: page + 1, grade } : grade !== null && grade > minGA ? { page: 1, grade: grade - 1 } : null;
  return { items, hasMore: !!next, next, checkedAt: Date.now() };
}

// inline-cart.js
var keyForAttempts = "d4-armory-selection-attempts-v1";
var idPattern = /^[a-f0-9-]{36}$/i;
function attemptFor(lines) {
  const signature = JSON.stringify(lines.map((l) => [l.kind, l.id, l.quantity]).sort((a, b) => a[1].localeCompare(b[1])));
  const records = JSON.parse(sessionStorage.getItem(keyForAttempts) || "{}");
  if (idPattern.test(records[signature])) return records[signature];
  const id = crypto.randomUUID();
  records[signature] = id;
  sessionStorage.setItem(keyForAttempts, JSON.stringify(records));
  return id;
}
function checkoutLines(gear, socketGroups) {
  const lines = gear.map((p) => ({
    kind: "gear",
    id: String(p.id),
    name: p.name,
    number: String(p.name).match(/#(\d+)\s*$/)?.[1] || null,
    categoryId: Number(p.categoryId),
    cid: Number(p.cid),
    quantity: 1,
    price: Number(p.price)
  }));
  const extras = /* @__PURE__ */ new Map();
  for (const group2 of socketGroups) {
    for (const { product: p, quantity } of group2.parts) {
      const id = String(p.id);
      if (extras.has(id)) extras.get(id).quantity += quantity;
      else extras.set(id, { kind: p.kind==='charm'?'gear':p.kind, id, name: p.name, number: String(p.itemNumber), categoryId: Number(p.categoryId), realm:p.realm, quantity, price: p.price, displayName: p.kind === "rune" ? p.family : p.name, image: p.image });
    }
  }
  return [...lines, ...extras.values()];
}
function makeCartPopup() {
  const dialog = document.querySelector("#cartWork");
  const title = dialog.querySelector("h2"), status = dialog.querySelector("#inlineStatus");
  const progress = dialog.querySelector("progress"), rows = dialog.querySelector("ul");
  const close = dialog.querySelector("#dismissWork"), cartLink = dialog.querySelector("#viewNativeCart");
  const accept = dialog.querySelector("#acceptPrice");
  // Count an outbound checkout navigation separately from an add-button click.
  // The native cart contains both the payment methods and the Pay Now action.
  function recordHandoff() {
    if (location.origin !== "https://www.mmoexp.com") return;
    try {
      const query = new URLSearchParams({armory: "handoff", event: crypto.randomUUID()});
      void fetch("/events/d4-build-shop.css?" + query, {
        method: "GET", keepalive: true, cache: "no-store",
        credentials: "omit", referrerPolicy: "no-referrer"
      }).catch(() => {});
    } catch { /* Checkout proceeds even if analytics is unavailable. */ }
  }
  function manualHandoff(event) {
    if (event.isTrusted && !event.defaultPrevented && !cartLink.hidden &&
        (event.type === "click" && event.button === 0 || event.type === "auxclick" && event.button === 1)) recordHandoff();
  }
  cartLink.addEventListener("click", manualHandoff);
  cartLink.addEventListener("auxclick", manualHandoff);
  let active = false, timer, resolvePrice;
  const currency = (n, digits = 2) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: digits }).format(n);
  function receiptRow(line, selection, mixed) {
    const row = document.createElement("li");
    row.className = "receipt-line";
    row.dataset.receiptSku = line.id;
    row.dataset.state = line.state;
    if (selection?.image) {
      const image = document.createElement("img");
      image.src = selection.image;
      image.alt = "";
      image.width = 32;
      image.height = 32;
      row.append(image);
    }
    const description = document.createElement("span");
    const label = selection?.displayName || line.name;
    description.textContent = label + " \xD7" + line.quantity;
    row.append(description);
    if (line.state === "confirmed") {
      if (mixed) {
        const note = document.createElement("small");
        note.textContent = "Added";
        description.append(note);
      }
      if (Number.isFinite(line.price) && line.price > 0) {
        const total = document.createElement("strong");
        const amount = line.price * line.quantity;
        total.textContent = currency(amount, amount < 0.01 ? 5 : 2);
        row.append(total);
      }
    } else {
      const detail2 = document.createElement("small");
      const labels = { pending: "Not added", already_in_cart: "Already in cart", unknown: "Check your cart" };
      detail2.textContent = line.message || labels[line.state] || line.state.replaceAll("_", " ");
      description.append(detail2);
    }
    return row;
  }
  function priceDecision(changes) {
    title.textContent = "Review price changes";
    status.textContent = "The store updated these prices.";
    rows.replaceChildren(...changes.map((line) => {
      const li = document.createElement("li");
      li.textContent = line.name + " \xD7" + line.quantity + " \xB7 " + currency(line.previousPrice, 6) + " \u2192 " + currency(line.price, 6) + " each";
      return li;
    }));
    accept.hidden = false;
    accept.focus();
    return new Promise((resolve) => {
      resolvePrice = (answer) => {
        resolvePrice = null;
        accept.hidden = true;
        rows.replaceChildren();
        if (answer) title.textContent = "Adding your items";
        resolve(answer);
      };
    });
  }
  close.onclick = () => dialog.close();
  dialog.addEventListener("close", () => {
    if (resolvePrice) resolvePrice(false);
  });
  accept.onclick = () => resolvePrice?.(true);
  return { get active() {
    return active;
  }, reopen() {
    if (!dialog.open) dialog.showModal();
  }, async run(lines) {
    if (active) {
      if (!dialog.open) dialog.showModal();
      return;
    }
    active = true;
    title.textContent = "Checking your items";
    status.textContent = "Checking live stock and prices\u2026";
    rows.replaceChildren();
    progress.value = 3;
    cartLink.hidden = true;
    accept.hidden = true;
    close.textContent = "Hide";
    if (!dialog.open) dialog.showModal();
    let ceiling = 28;
    timer = setInterval(() => {
      if (!resolvePrice && progress.value < ceiling) progress.value += Math.min(0.8, (ceiling - progress.value) * 0.055);
    }, 180);
    try {
      const selections = new Map(lines.map((line) => [line.id, line]));
      const payload = lines.map(({ displayName: displayName2, image, ...line }) => line);
      const result = await window.ArmoryStore.checkout({
        attemptId: attemptFor(lines),
        lines: payload,
        beforeFirstWrite: shoppingStatus,
        onPriceChange: priceDecision,
        onProgress({ phase, line, index, total }) {
          const fraction = Math.max(0, Math.min(1, (Number(index) || 0) / Math.max(1, Number(total) || lines.length)));
          if (phase === "adding") {
            title.textContent = "Adding your items";
            status.textContent = line?.name ? "Adding " + line.name + "\u2026" : "Updating your cart\u2026";
            progress.value = Math.max(progress.value, 35 + 55 * fraction);
            ceiling = Math.min(94, progress.value + 8);
          } else status.textContent = "Checking live stock and prices\u2026";
        }
      });
      if (result.state === "confirmed") {
        progress.value = 100;
        title.textContent = "Your cart is ready";
      } else title.textContent = result.state === "maintenance" ? "Build Shop update" : result.state === "unavailable" ? "Item unavailable" : result.state === "cancelled" ? "Changes cancelled" : "Check your selection";
      status.textContent = result.message;
      const mixed = result.lines.some((line) => line.state !== "confirmed");
      rows.replaceChildren(...result.lines.map((line) => receiptRow(line, selections.get(String(line.id)), mixed)));
      cartLink.hidden = false;
      if (result.state === "confirmed") {
        window.location.assign(cartLink.href);
        recordHandoff();
      }
      return result;
    } catch {
      title.textContent = "Cart update could not be confirmed";
      status.textContent = "Check your cart before trying again.";
      cartLink.hidden = false;
    } finally {
      active = false;
      clearInterval(timer);
      close.textContent = "Close";
      accept.hidden = true;
      if (!dialog.open) dialog.showModal();
    }
  } };
}

// equipment-matching.js
function matchesEquipment(item, rule) {
  if (!rule) return false;
  if (rule.mode === "exact_unique" && (Number(item.tagId) !== Number(rule.identityTagId) || item.identity !== rule.identityName)) return false;
  if (rule.mode === "legendary_base" && (Number(item.categoryId) !== 1887 || Number(item.cid) !== Number(rule.cid))) return false;
  return (rule.required || []).every((target) => item.affixes.some(a => hasTargetAffix(a,target)));
}

// socket-shop.js
var escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const gemCategories = {Ruby:3867,Topaz:3869,Diamond:3871,Emerald:3873,Skull:3875,Sapphire:3877,Amethyst:3879};
const runeCategories = [3957,3959];
// S16 socket pairs. Offering costs include the live 3.3.0 Que and Lac changes.
const ritualTriggers = {
  Bac: "Every 5 meters you travel grants 50 Offering.",
  Cem: "Evading grants 75 Offering.",
  Cir: "Casting 5 skills grants 300 Offering. Cir then goes dormant for 3 seconds.",
  Igni: "Igni stores 25 Offering every 0.3 seconds, up to 500. Cast a non-Basic skill to collect it.",
  Moni: "Every 2 casts of Mobility or Macabre skills grant 100 Offering.",
  Nagu: "Keep summons active for 5 seconds to gain 100 Offering per summon, counting up to 5.",
  Neo: "Spend 2 seconds in combat without losing Life to gain 200 Offering.",
  Noc: "Applying Slow or Chill grants 5 Offering. Other crowd control grants 10.",
  Poc: "Every 5% of your maximum resource you spend grants 5 Offering.",
  Tam: "Casting a non-Channeled Core skill grants 25 Offering.",
  Yax: "Drinking a Healing Potion grants 200 Offering.",
  Yul: "Casting a skill that has a cooldown grants 50 Offering.",
  Zan: "Casting an Ultimate skill grants 200 Offering."
};
const invocationEffects = {
  Ceh: "At 100 Offering, a Spirit Wolf fights for you for 8 seconds. Overflow can summon extra wolves.",
  Gar: "At 25 Offering, gain 2% Critical Strike Chance for 5 seconds. Overflow can grant multiple stacks, up to 10% total.",
  Jah: "At 350 Offering, your next Evade becomes Teleport. You blink farther, deal damage and become Unstoppable.",
  Kry: "At 300 Offering, Vortex pulls enemies together and damages them. Overflow widens its reach.",
  Lac: "At 600 Offering, Challenging Shout taunts enemies and reduces the damage you take for 3 seconds. Overflow extends the duration.",
  Mot: "At 150 Offering, gain a Dark Shroud shadow that reduces incoming damage. Overflow can grant extra shadows.",
  Ohm: "At 600 Offering, War Cry boosts your damage by 7.5% for 6 seconds. Overflow extends the buff.",
  Prid: "At 500 Offering, Dark Prison tethers enemies to the area for 3 seconds. Overflow keeps them tethered longer.",
  Qua: "At 50 Offering, gain 10% Movement Speed for 5 seconds, stacking up to 50%. Overflow extends the buff.",
  Que: "At 500 Offering, Earthen Bulwark gives you a Barrier for 3 seconds. Overflow extends the Barrier.",
  Thul: "At 250 Offering, Frost Nova freezes nearby enemies. Overflow widens the blast.",
  Tzic: "At 200 Offering, Concussive Stomp damages enemies and knocks them down. Overflow increases its damage.",
  Vex: "At 300 Offering, gain 1 rank in all skills for 10 seconds. Overflow can raise the bonus to 3 ranks.",
  Wat: "At 100 Offering, Decrepify weakens and slows enemies. Overflow extends the curse."
};
const socketRealms = {'15943':'Season 16 Softcore','15945':'Season 16 Hardcore'};
// Horadric Seal (Talisman_Seal_First), game icon 1117521573.
const horadricSealIcon = "data:image/webp;base64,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";
const charmCategory = 8797;
function charmWords(value) {
  return String(value).replace(/&(?:#0*39|#x0*27|apos|rsquo|lsquo);/gi, "'")
    .normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().replace(/['’‘]/g,'')
    .replace(/[^a-z]+/g,' ').trim();
}
function charmMatcher(names) {
  const sets = Object.entries(names || {}).map(([suffix,name]) => ({
    name, aliases:[...new Set([suffix,name].map(charmWords))].map(s=>' '+s+' ')
  }));
  return title => {
    const words=' '+charmWords(title)+' ';
    const matches=sets.filter(set=>set.aliases.some(alias=>words.includes(alias)));
    return matches.length===1 ? matches[0].name : '';
  };
}
// Query a shared word in the guide and listing names, then verify the complete set name.
function charmKeyword(set) {
  const plain=s=>s.replace(/['’]s\b/gi,'').replace(/['’]/g,'').toLowerCase().match(/[a-z]+/g)||[];
  const full=new Set(plain(set.name));
  return plain(set.suffix).filter(word=>full.has(word)).sort((a,b)=>b.length-a.length)[0] || set.suffix;
}
function socketProduct(row, realm, cid, matchCharm) {
  if (Number(row.cid)!==cid || Number(row.site_id)!==266 || Number(row.gid)!==456 ||
      String(row.aid)!==realm || row.game_area_format!==socketRealms[realm] || Number(row.status)!==1 ||
      Number(row.num)!==1 || ![0,1].includes(Number(row.auto_off)) || row.has_sku || row.has_attr ||
      Object.keys(row.saleprop||{}).length || !/^[1-9]\d*$/.test(String(row.id)) || !/^[1-9]\d*$/.test(String(row.mid))) return null;
  const name=String(row.title).trim(), price=Number(row.price_discount??row.price), minimumQuantity=Number(row.min_qty);
  const maximumQuantity=Math.min(99,Number(row.max_qty)>0?Number(row.max_qty):99,Number(row.auto_off)===1?Number(row.total):99);
  if(!Number.isFinite(price)||price<=0||!Number.isSafeInteger(minimumQuantity)||minimumQuantity<1||
     !Number.isSafeInteger(maximumQuantity)||maximumQuantity<minimumQuantity) return null;
  if(cid===charmCategory) {
    const family=matchCharm(name);
    if(!family || Number(row.auto_off)!==1 || minimumQuantity!==1 || !name.endsWith('#'+row.mid))return null;
    return {id:String(row.id),itemNumber:String(row.mid),kind:'charm',name,family,realm,season:16,
      price,minimumQuantity:1,maximumQuantity:1,image:/^https:\/\/assets\.mmoexp\.com\//.test(row.icon_format)?row.icon_format:'',listed:true,categoryId:cid};
  }
  const rune=runeCategories.includes(cid);
  const match=rune ? name.match(/^\[Runes\]\s*([a-z]+)$/i) : name.match(/^([a-z ]+?)\s+(Ruby|Topaz|Diamond|Emerald|Skull|Sapphire|Amethyst)(?:\s*\(Lv\.\s*\d+\))?$/i);
  if(!match)return null;
  const family=rune?match[1][0].toUpperCase()+match[1].slice(1).toLowerCase():Object.keys(gemCategories).find(f=>gemCategories[f]===cid && f.toLowerCase()===match[2].toLowerCase());
  if(!family)return null;
  return {id:String(row.id),itemNumber:String(row.mid),kind:rune?'rune':'gem',name,family,grade:rune?null:match[1].trim(),
    realm,season:16,price,minimumQuantity,maximumQuantity,image:/^https:\/\/assets\.mmoexp\.com\//.test(row.icon_format)?row.icon_format:'',listed:true,categoryId:cid};
}
async function readSocketCategory(realm,cid,keyword,matchCharm) {
  const found=new Map();
  for(let page=1;page<=50;page++){
    const body=new URLSearchParams({site_id:'266',Game_id:'456',top_cid:'2',level:'1',get_about_multi_by_cid:'1',aid:realm,
      category_id:String(cid),cid:String(cid),perpage:'100',page:String(page)});
    if(keyword)body.set('keyword',keyword);
    const response=await fetch('/ajax/goods',{method:'POST',credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(12000),
      headers:{'X-Requested-With':'XMLHttpRequest'},body});
    if(!response.ok)throw Error('Store unavailable');
    const index=(await response.json())?.goods?.index;
    if(!Array.isArray(index?.list)||index.total==null||!Number.isSafeInteger(Number(index.total))||Number(index.total)<0||!(Number(index.perpage)>0))throw Error('Invalid listing response');
    for(const row of index.list){const p=socketProduct(row,realm,cid,matchCharm);if(p)found.set(p.id,p);}
    if(page*Number(index.perpage)>=Number(index.total))return [...found.values()].sort((a,b)=>a.price-b.price||a.id.localeCompare(b.id));
    if(!index.list.length)throw Error('Incomplete listing response');
  }
  throw Error('Incomplete listing response');
}

function socketQuantity(value) {
  const n = Number(value);
  return Number.isFinite(n) ? Math.max(0, Math.min(99, Math.floor(n))) : 0;
}
function socketLineTotal(parts) {
  return parts.reduce((sum, p) => sum + p.product.price * p.quantity, 0);
}
function createSocketShop({ data, getContext, onChange, onViewChange, toast: toast2, money: money2 }) {
  const $2 = (s) => document.querySelector(s), esc2 = escapeHtml, carts = /* @__PURE__ */ new Map(), drafts = /* @__PURE__ */ new Map();
  const art = {"gem":{"Ruby":"https://assets.mmoexp.com/images/202409/dc435173008ba7fe9b6b48f193ff35e3a60f8319.png","Topaz":"https://assets.mmoexp.com/images/202409/98f9f3828469ccaa379ec29fba5f42a15587c0dd.png","Diamond":"https://assets.mmoexp.com/images/202409/8d6cff0dbb22bbe8a310962c21c5247dd45c0b9a.png","Emerald":"https://assets.mmoexp.com/images/202409/9f65c13edf9999a072be8d268da919484f03172f.png","Skull":"https://assets.mmoexp.com/images/202409/7f8560f79f4e60457b6542b67d8c62e0c0ae695e.png","Sapphire":"https://assets.mmoexp.com/images/202409/b0ae1cc148504d17c368711555daac82b22a1edd.png","Amethyst":"https://assets.mmoexp.com/images/202409/1de723bc904346e8e314d35d08e1cc8db957b8a9.png"},"rune":{"Tir":"https://assets.mmoexp.com/images/202609/f7438f778a6134b0aeb6d3f154172282b4679227.png","Sol":"https://assets.mmoexp.com/images/202609/adf8ba1951275205e44bdf76e9170c87f492f29e.png","Ral":"https://assets.mmoexp.com/images/202609/cb5b73e1929bd572a42eb20916e8dbbf5d5eabd9.png","Lo":"https://assets.mmoexp.com/images/202609/9dd9ac81b76234bce7a7caa77463bc008f3480e3.png","Ith":"https://assets.mmoexp.com/images/202609/44303c141d842e99fca57bb6946f018ad375514d.png","Ist":"https://assets.mmoexp.com/images/202609/ef2f0c7c784e61c065ec7df994de1cdd25a827ee.png","Ber":"https://assets.mmoexp.com/images/202609/167feadf4b56e451f5cd9675327c0c0a66abe9ba.png","Tal":"https://assets.mmoexp.com/images/202609/938be956ecf3277c24d205416c4eab93145d8d70.png","Ort":"https://assets.mmoexp.com/images/202609/9eb082c35a1268cedce2eb88be2c9853b4fcf097.png","Mal":"https://assets.mmoexp.com/images/202609/45e930e8666a627bb8e19c2ea402e450f6becccf.png","Eth":"https://assets.mmoexp.com/images/202609/d038db28dccb1910e21c3098066bb96823070c64.png","Amn":"https://assets.mmoexp.com/images/202609/14280efaa3d7ec68f29aeebb5ab8e17cadc577ff.png","Eom":"https://assets.mmoexp.com/images/202604/03df437dbe589955bf95c87e5450aa1ca3d1a9eb.png","Jah":"https://assets.mmoexp.com/images/202604/2d06951f2ea5acab2a8ea219e0545bb10b7cf3e7.png","Ohm":"https://assets.mmoexp.com/images/202604/4d402f68ec56fe3c41406b7fcbca343090b61d40.png","Vex":"https://assets.mmoexp.com/images/202604/f859703034962dbee8986b739e092ab5e693a12c.png","Yom":"https://assets.mmoexp.com/images/202604/3b74016d35acd67ec85894bcfd61f922f5134883.png","Lac":"https://assets.mmoexp.com/images/202604/4e40e7f042cdf306717bf41cf773f4fa8cdffc97.png","Mot":"https://assets.mmoexp.com/images/202604/6bc533cabffb4c8a4efe97da0936d491580273a7.png","Que":"https://assets.mmoexp.com/images/202604/2e4ccffc34c75215265418e7e80bb136f4f777c0.png","Thul":"https://assets.mmoexp.com/images/202604/62a668d048910dcfa09c6423c92844eb75ed0189.png","Wat":"https://assets.mmoexp.com/images/202604/a84beb3cf27e32158e97fce5b0f869a35ff6c7e6.png","Kel":"https://assets.mmoexp.com/images/202604/8b0700c4b81c1c4aa7486452d7215dc068416db7.png","Prid":"https://assets.mmoexp.com/images/202604/bb93d230f1edb0a0311e788619933d45c29b30f6.png","Ceh":"https://assets.mmoexp.com/images/202604/50a40807d5864d5d7e15614e390345dc5dd15ff1.png","Gar":"https://assets.mmoexp.com/images/202604/c718e1822c09997d120855a8228167606677af85.png","Kry":"https://assets.mmoexp.com/images/202604/ad650b43b2ef3abb173d24947fa19b82f7bd7533.png","Ner":"https://assets.mmoexp.com/images/202604/902ec9583b9a6677f0961746e48c326148e2a465.png","Qua":"https://assets.mmoexp.com/images/202604/065f316fe7e9b1e6d0fead127e81b5cc49070ef3.png","Teb":"https://assets.mmoexp.com/images/202604/e3f81927274943c38cbb0799980721c29a5511cd.png","Tzic":"https://assets.mmoexp.com/images/202604/71cafc9ad22564028ee0f2f99a0f21d96c7d43a3.png","Bac":"https://assets.mmoexp.com/images/202604/d6f67414f144d7b62d47840f8cb8a43fccdf6323.png","Igni":"https://assets.mmoexp.com/images/202604/1fb416b7c8c204498e63b733653383bf1d870c3e.png","Tam":"https://assets.mmoexp.com/images/202604/47292eda84a0b6a2ac43c910ff24f7c19eb2c104.png","Yul":"https://assets.mmoexp.com/images/202604/cebe66ef6397170e750134230ccf302c58bf4465.png","Nagu":"https://assets.mmoexp.com/images/202604/85bd5fe308c39630cb96d6c6d4f05bfe7234214f.png","Neo":"https://assets.mmoexp.com/images/202604/5bc6206af75320ef55ab5d380d6a63efb748b9a2.png","Noc":"https://assets.mmoexp.com/images/202604/3f92f376676fed6ea83f8623ebc2e809ff422c07.png","Poc":"https://assets.mmoexp.com/images/202604/3b557f5f590493e2aeebadf504e2bce13d84d7bc.png","Zan":"https://assets.mmoexp.com/images/202604/6c8f6043c429bab3ee5b443042467d6c579b2a91.png","Cem":"https://assets.mmoexp.com/images/202604/44b17c2d6d0a8ba9f8816c02c7b05bde71e7b0cb.png","Cir":"https://assets.mmoexp.com/images/202604/89a87cf2f75c11ee5a99a621e099221586ca36df.png","Moni":"https://assets.mmoexp.com/images/202604/8012541ec479021ace848928c31929a1a6ec598d.png","Yax":"https://assets.mmoexp.com/images/202604/5470e3ba97f3f9f98607ac5f8840ffb436de54a8.png"}};
  const runeTypes = {"Zan":"Ritual","Que":"Invocation","Igni":"Ritual","Gar":"Invocation","Lo":"Ritual","Yul":"Ritual","Lac":"Invocation","Cir":"Ritual","Vex":"Invocation","Kry":"Invocation","Moni":"Ritual","Bac":"Ritual","Jah":"Invocation","Tir":"Ritual","Mal":"Invocation","Ohm":"Invocation","Mot":"Invocation","Cem":"Ritual","Sol":"Ritual","Nagu":"Ritual","Poc":"Ritual","Thul":"Invocation","Tam":"Ritual","Teb":"Invocation","Wat":"Invocation","Ceh":"Invocation","Yom":"Invocation","Ner":"Invocation","Ber":"Ritual","Tzic":"Invocation","Ist":"Ritual","Prid":"Invocation","Neo":"Ritual"};
  for(const buildData of Object.values(data.builds)){
    for(const g of buildData.gemTotals) g.iconUrl ||= art.gem[g.family] || art.gem.Ruby;
    for(const [index,pair] of buildData.runePairs.entries()){
      pair.pairId ||= String(index+1);
      for(const r of pair.runes){
        r.iconUrl ||= art.rune[r.name] || art.rune.Cem;
        r.type ||= Object.hasOwn(ritualTriggers, r.name) ? "Ritual" : Object.hasOwn(invocationEffects, r.name) ? "Invocation" : runeTypes[r.name] || "";
      }
    }
  }
  let view = "gear";
  const context2 = () => getContext(), key2 = () => context2().key, recommendations = () => data.builds[context2().build.id];
  function current(map) {
    if (!map.has(key2())) map.set(key2(), /* @__PURE__ */ new Map());
    return map.get(key2());
  }
  const cart2 = () => current(carts), draft = () => current(drafts);
  const listingCache=new Map();
  const matchCharm=charmMatcher(data.charmSetNames);
  const listingKey=(realm,cid,keyword='')=>realm+'/'+cid+'/'+keyword;
  function listings(realm,cid,keyword=''){return listingCache.get(listingKey(realm,cid,keyword));}
  function charmOffers(set) {
    return (listings(context2().realm,charmCategory,charmKeyword(set))?.items||[]).filter(p=>p.family===set.name);
  }
  function charmSelection(set) {
    const offers=charmOffers(set), key='charm:'+set.name;
    const selected=draft().get(key) || cart2().get(key)?.parts[0]?.product.id;
    return offers.find(p=>p.id===selected) || offers[0];
  }
  function products(kind,family){
    const {realm,build}=context2();
    if(build.source.season!==16 || !socketRealms[realm])return [];
    const categories=kind==='gem'?[gemCategories[family]]:runeCategories;
    return categories.flatMap(cid=>listings(realm,cid)?.items||[]).filter(p=>p.family===family);
  }
  function repriceSelections(realm,cid,items){
    const quotes=new Map(items.map(p=>[p.id,p]));
    let activeChanged=false;
    for(const [contextKey,selection] of carts){
      if(!contextKey.startsWith(realm+':'))continue;
      for(const group of selection.values()){
        let changed=false;
        for(const part of group.parts){
          const latest=quotes.get(part.product.id);
          if(part.product.categoryId===cid && latest && latest.price!==part.product.price){
            part.product=latest;changed=true;
          }
        }
        if(changed){
          group.total=socketLineTotal(group.parts);
          if(contextKey===key2())activeChanged=true;
        }
      }
    }
    return activeChanged;
  }
  function updateSocketCards(){
    const before=document.activeElement,panel=$2('#socketPanel');
    const restore=panel.contains(before) && before.matches('input,select,button') ? before : null;
    const attrs=restore?Object.entries(restore.dataset):[];
    render2(true);
    if(attrs.length && !restore.isConnected){
      const after=[...panel.querySelectorAll('input,select,button')].find(el=>attrs.every(([k,v])=>el.dataset[k]===v));
      after?.focus({preventScroll:true});
    }
  }
  function loadListings(realm,cid,force=false,keyword=''){
    const key=listingKey(realm,cid,keyword),prior=listingCache.get(key);
    if(prior?.pending || (!force && prior && (prior.failed || Date.now()-prior.checked<30000)))return prior.ready;
    const record={items:prior?.items||[],pending:true,checked:prior?.checked||0,failed:false};
    listingCache.set(key,record);
    let cartChanged=false;
    return record.ready = readSocketCategory(realm,cid,keyword,matchCharm).then(items=>{
      if(cid===charmCategory)for(const item of items)item.keyword=keyword;
      record.items=items;cartChanged=repriceSelections(realm,cid,items);
    },()=>{
      record.items=[];record.failed=true;
    }).finally(()=>{
      record.pending=false;record.checked=Date.now();
      if(context2().realm!==realm)return;
      if(cartChanged){
        onChange();
        const status=$2('#dialog[open] #storeStatus');
        if(status){status.setAttribute('role','status');status.textContent='Prices updated to current store prices.';}
      }
      if(view!=='gear' && (!prior || prior.failed || record.failed || JSON.stringify(prior.items)!==JSON.stringify(record.items)))updateSocketCards();
    });
  }
  function checkSocketListings(b,gems){
    const realm=context2().realm;
    const categories=gems?[...new Set((b?.gemTotals||[]).map(g=>gemCategories[g.family]).filter(Boolean))]:runeCategories;
    for(const cid of categories)loadListings(realm,cid);
    const rows=categories.map(cid=>listings(realm,cid));
    return {loading:rows.some(r=>r?.pending&&!r.checked),failed:rows.some(r=>r?.failed)};
  }
  function refreshVisiblePrices(){
    if(document.hidden)return;
    const {realm}=context2(),b=recommendations(),categories=new Set();
    if(view==='gems')for(const g of b?.gemTotals||[])categories.add(gemCategories[g.family]);
    if(view==='runes')for(const cid of runeCategories)categories.add(cid);
    const charmQueries=new Set();
    if(view==='charms')for(const set of b?.charmSets||[])charmQueries.add(charmKeyword(set));
    for(const group of cart2().values())for(const {product} of group.parts){
      if(product.kind==='charm')charmQueries.add(product.keyword);
      else categories.add(product.categoryId);
    }
    for(const word of charmQueries)loadListings(realm,charmCategory,true,word);
    for(const cid of categories)if(cid)loadListings(realm,cid,true);
  }
  setInterval(refreshVisiblePrices,30000);
  document.addEventListener('visibilitychange',refreshVisiblePrices);
  window.addEventListener('focus',refreshVisiblePrices);
  $2('#socketPanel').addEventListener('click',event=>{
    if(!event.target.closest('[data-retry-sockets]'))return;
    const realm=context2().realm;
    for(const [key,r] of listingCache)if(key.startsWith(realm+'/')&&r.failed)listingCache.delete(key);
    render2(true);
  });

  const unitMoney = (n) => n < 0.01 ? new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", minimumFractionDigits: 4, maximumFractionDigits: 4 }).format(n) : money2(n);
  function gemDraft(g) {
    const id = "gem:" + g.family;
    if (!draft().has(id) || !products("gem",g.family).some(p=>p.id===draft().get(id).productId)) {
      const options = products("gem", g.family), p = options.find((p2) => p2.grade === "Grand") || options[0];
      draft().set(id, { productId: p?.id || "", quantity: draft().get(id)?.quantity ?? g.count });
    }
    return draft().get(id);
  }
  function runeDraft(pair) {
    const id = "runes:" + pair.pairId;
    if (!draft().has(id)) draft().set(id, { quantities: pair.runes.map(() => 1) });
    return draft().get(id);
  }
  function gemParts(g) {
    const d = gemDraft(g), p = products("gem", g.family).find((p2) => p2.id === d.productId);
    return p && d.quantity >= p.minimumQuantity && d.quantity <= p.maximumQuantity ? [{ product: p, quantity: d.quantity }] : [];
  }
  function runeParts(pair) {
    const d = runeDraft(pair), parts = [];
    for (let i = 0; i < pair.runes.length; i++) {
      if (!d.quantities[i]) continue;
      const p = products("rune", pair.runes[i].name)[0];
      if (!p) continue;
      if (d.quantities[i] < p.minimumQuantity || d.quantities[i] > p.maximumQuantity) return [];
      parts.push({ product: p, quantity: d.quantities[i] });
    }
    return parts;
  }
  function groups(kind = view) {
    const b = recommendations();
    if (!b) return [];
    if(kind==='charms')return (b.charmSets||[]).map(set=>{
      const product=charmSelection(set);
      return {key:'charm:'+set.name,name:set.name,placement:set.name,parts:product?[{product,quantity:1}]:[]};
    });
    return kind === "gems" ? b.gemTotals.map((g) => ({ key: "gem:" + g.family, name: g.family, parts: gemParts(g), removeRequested: gemDraft(g).quantity === 0, placement: g.slots.map((s) => s.slotLabel + " \xD7" + s.count).join(" \xB7 ") })) : b.runePairs.map((p) => ({ key: "runes:" + p.pairId, name: p.names.join(" + "), parts: runeParts(p), removeRequested: runeDraft(p).quantities.every((q) => q === 0), placement: p.slotLabel }));
  }
  const same2 = (a, b) => a && JSON.stringify(a.parts.map((p) => [p.product.id, p.quantity])) === JSON.stringify(b.parts.map((p) => [p.product.id, p.quantity]));
  function save(group2) {
    if (!group2) return false;
    if (group2.removeRequested) return cart2().delete(group2.key);
    if (!group2.parts.length) return false;
    const old = cart2().get(group2.key);
    cart2().set(group2.key, { ...group2, total: socketLineTotal(group2.parts) });
    return !same2(old, group2);
  }
  async function prepareRecommendedSockets(kind, signal) {
    const buildSockets = recommendations(), {realm} = context2();
    if(kind==='charms'){
      const sets=buildSockets?.charmSets||[];
      await Promise.all(sets.map(set=>loadListings(realm,charmCategory,true,charmKeyword(set))));
      signal.throwIfAborted();
      const remaining=groups(kind).filter(g=>!cart2().has(g.key));
      return {groups:remaining.filter(g=>g.parts.length),unavailable:remaining.filter(g=>!g.parts.length).length};
    }
    const needed = kind === 'gems' ? buildSockets?.gemTotals : buildSockets?.runePairs;
    if (!needed?.length) return {groups: [], unavailable: 0};
    const categories = kind === 'gems' ? needed.map(gem => gemCategories[gem.family]) : runeCategories;
    await Promise.all([...new Set(categories.filter(Boolean))].map(cid =>
      loadListings(realm, cid, !!listings(realm, cid)?.failed)));
    signal.throwIfAborted();
    const available = [];
    let unavailable = 0;
    for (const [i, group] of groups(kind).entries()) {
      if (cart2().has(group.key) || group.removeRequested) continue;
      const required = kind === 'gems' ? 1 : runeDraft(needed[i]).quantities.filter(qty => qty > 0).length;
      if (group.parts.length === required) available.push(group);
      else unavailable++;
    }
    return {groups: available, unavailable};
  }

  function addMissingSockets(groups) {
    let quantity = 0;
    for (const group of groups) {
      if (cart2().has(group.key) || !save(group)) continue;
      quantity += group.parts.reduce((sum, part) => sum + part.quantity, 0);
    }
    return quantity;
  }

  function buttonState(group2) {
    const saved = cart2().get(group2.key), unchanged = same2(saved, group2);
    return {
      disabled: !group2.parts.length && !(saved && group2.removeRequested) || !!unchanged,
      label: saved && group2.removeRequested ? "Remove from cart" : unchanged ? "In your cart" : saved ? "Update selection" : view === "charms" ? "Add set" : view === "gems" ? "Add gems" : "Add selected runes"
    };
  }
  function button(group2) {
    const { disabled, label } = buttonState(group2);
    return `<button class="primary" data-socket-add="${esc2(group2.key)}" ${disabled ? "disabled" : ""}>${label}</button>`;
  }
  function image(product, fallback = "") {
    return `<img src="${esc2(product?.image || fallback)}" alt="" loading="lazy" width="64" height="64">`;
  }
  function quantity(attrs, value, label) {
    return `<label class="socket-quantity"><span>Qty</span><input type="number" min="0" max="99" step="1" value="${value}" ${attrs} aria-label="${esc2(label)} quantity"></label>`;
  }
  function renderGems(b) {
    return b.gemTotals.map((g) => {
      const d = gemDraft(g), opts = products("gem", g.family), p = opts.find((x) => x.id === d.productId), group2 = groups().find((x) => x.key === "gem:" + g.family);
      if (!opts.length) return `<article class="socket-card"><header>${image(null,g.iconUrl)}<div><span class="socket-kind">GEM</span><h3>${esc2(g.family)}</h3><span class="socket-needed">${g.count} recommended</span></div></header><div class="socket-placements">${g.slots.map(s=>'<span>'+esc2(s.slotLabel)+' <b>×'+s.count+'</b></span>').join('')}</div></article>`;
      return `<article class="socket-card ${cart2().has(group2.key) ? "socket-in-cart" : ""}"><header>${image(p, g.iconUrl)}<div><span class="socket-kind">GEM</span><h3>${esc2(g.family)}</h3><span class="socket-needed">${g.count} recommended</span></div></header><div class="socket-placements">${g.slots.map((s) => `<span>${esc2(s.slotLabel)} <b>\xD7${s.count}</b></span>`).join("")}</div><div class="socket-controls"><label class="socket-grade"><span>Gem grade</span><select data-gem-grade="${esc2(g.family)}" aria-label="${esc2(g.family)} grade" ${!opts.length ? "disabled" : ""}>${opts.length ? opts.map((x) => `<option value="${x.id}" ${x.id === d.productId ? "selected" : ""}>${esc2(x.grade)} \xB7 ${unitMoney(x.price)} each</option>`).join("") : "<option>Catalog not connected</option>"}</select></label>${quantity('data-gem-qty="' + g.family + '"', d.quantity, g.family)}</div><footer><div><small>${p ? unitMoney(p.price) + " each" : "Guide recommendation"}</small><strong>${group2.parts.length ? money2(socketLineTotal(group2.parts)) : "\u2014"}</strong></div>${button(group2)}</footer></article>`;
    }).join("");
  }
  function renderRunes(b) {
    return b.runePairs.map((pair) => {
      const d = runeDraft(pair), group2 = groups().find((x) => x.key === "runes:" + pair.pairId);
      const ritual = pair.runes.find(r => Object.hasOwn(ritualTriggers, r.name));
      const invocation = pair.runes.find(r => Object.hasOwn(invocationEffects, r.name));
      const effect = ritual && invocation
        ? `<div class="rune-effect"><p><strong>${esc2(ritual.name)}</strong> · ${esc2(ritualTriggers[ritual.name])}</p><p><strong>${esc2(invocation.name)}</strong> · ${esc2(invocationEffects[invocation.name])}</p></div>`
        : "";
      if (!pair.runes.some(r=>products("rune",r.name).length)) return `<article class="socket-card rune-pair"><header><div><span class="socket-kind">${esc2(pair.slotLabel)} · RUNE PAIR</span><h3>${esc2(pair.names.join(" + "))}</h3></div><span class="pair-count">${pair.runes.length} RUNES</span></header>${effect}<div class="rune-pair-items">${pair.runes.map(r=>'<div class="rune-item">'+image(null,r.iconUrl)+'<div><strong>'+esc2(r.name)+'</strong><small>'+esc2(r.type ? r.type+' rune' : 'Rune')+'</small></div></div>').join('<span class="rune-link" aria-hidden="true">+</span>')}</div></article>`;
      return `<article class="socket-card rune-pair ${cart2().has(group2.key) ? "socket-in-cart" : ""}"><header><div><span class="socket-kind">${esc2(pair.slotLabel)} \xB7 RUNE PAIR</span><h3>${esc2(pair.names.join(" + "))}</h3></div><span class="pair-count">2 RUNES</span></header>${effect}<div class="rune-pair-items">${pair.runes.map((r, i) => {
        const p = products("rune", r.name)[0];
        return `<div class="rune-item">${image(p, r.iconUrl)}<div><strong>${esc2(r.name)}</strong><small>${esc2(r.type)} rune</small><span>${p ? unitMoney(p.price) + " each" : "Currently unavailable"}</span></div>${p ? quantity('data-rune-pair="' + pair.pairId + '" data-rune-index="' + i + '"', d.quantities[i], r.name + " in " + pair.slotLabel) : ""}</div>`;
      }).join('<span class="rune-link" aria-hidden="true">+</span>')}</div><footer><div><small>Selected runes</small><strong>${group2.parts.length ? money2(socketLineTotal(group2.parts)) : "\u2014"}</strong></div>${button(group2)}</footer></article>`;
    }).join("");
  }
  const charmPageSize=4;
  function charmPhotoButton(product) {
    const photo=originalPhotoUrl(product);
    if(!photo)return '<span class="charm-no-photo">Image unavailable</span>';
    return `<button type="button" class="charm-photo" data-charm-photo="${product.id}" aria-label="View original image for ${esc2(product.family)}, #${product.itemNumber}">
      <img src="${esc2(photo)}" alt="" loading="lazy" decoding="async"><span>View original ↗</span></button>`;
  }
  const charmPreview=$2('#charmPreview');
  let previewOrigin;
  function openCharmPhoto(product, trigger) {
    const photo=originalPhotoUrl(product);
    if(!photo)return;
    previewOrigin={trigger,scope:trigger.closest('#dialogBody')||$2('#socketPanel'),id:product.id};
    $2('#charmPreviewTitle').textContent=product.family+' · #'+product.itemNumber;
    $2('#charmPreviewBody').innerHTML=`<div class="review-photo-panel">
      <div class="review-photo-scroll"><button type="button" class="review-photo-zoom" aria-label="Enlarge original image" aria-pressed="false">
      <img data-review-src="${esc2(photo)}" src="${esc2(photo)}" alt="Original listing image, ${esc2(product.family)}, #${product.itemNumber}"></button></div>
      <p hidden class="review-photo-error" role="status">Original image unavailable.</p>
      <div class="charm-photo-tools"><button type="button" class="review-photo-size" aria-pressed="false">Enlarge image</button>
      <a href="${esc2(photo)}" target="_blank" rel="noopener">Open image in new tab ↗</a></div></div>`;
    charmPreview.showModal();
  }
  charmPreview.addEventListener('click',handleReviewPhoto);
  charmPreview.addEventListener('close',()=>{
    $2('#charmPreviewBody').replaceChildren();
    if(previewOrigin && !previewOrigin.trigger.isConnected){
      previewOrigin.scope.querySelector('[data-charm-photo="'+previewOrigin.id+'"]')?.focus({preventScroll:true});
    }
    previewOrigin=null;
  });
  document.addEventListener('click',async event=>{
    const control=event.target.closest('[data-charm-photo],[data-charm-add],[data-charm-page]');
    if(!control)return;
    const section=control.closest('[data-charm-section]');
    const set=recommendations()?.charmSets?.find(s=>s.name===section?.dataset.charmSection);
    if(control.hasAttribute('data-charm-photo')){
      const id=control.dataset.charmPhoto;
      const product=set?charmOffers(set).find(p=>p.id===id):[...cart2().values()].flatMap(g=>g.parts).find(p=>p.product.id===id)?.product;
      if(product)openCharmPhoto(product,control);
      return;
    }
    if(!set)return;
    if(control.hasAttribute('data-charm-page')){
      draft().set('charmPage:'+set.name,Number(control.dataset.charmPage));
      render2(true);
      const next=$2('#socketPanel').querySelector('[data-charm-section="'+CSS.escape(set.name)+'"]');
      next?.querySelector('[data-charm-photo], [data-charm-add]')?.focus({preventScroll:true});
      return;
    }
    const key='charm:'+set.name, id=control.dataset.charmAdd, before=key2();
    if(cart2().get(key)?.parts[0]?.product.id===id || await shoppingStatus() || key2()!==before || view!=='charms')return;
    await loadListings(context2().realm,charmCategory,false,charmKeyword(set));
    if(key2()!==before || view!=='charms')return;
    const product=charmOffers(set).find(p=>p.id===id);
    if(!product){toast2('This listing is no longer available.');return;}
    draft().set(key,id);
    save({key,name:set.name,placement:set.name,parts:[{product,quantity:1}]});
    onChange();
    render2(true);
    $2('#socketPanel').querySelector('[data-charm-add="'+id+'"]')?.focus({preventScroll:true});
    toast2('Your item list has been updated');
  });
  function renderCharms(sets) {
    const sections=sets.map(set=>{
      const word=charmKeyword(set), realm=context2().realm;
      loadListings(realm,charmCategory,false,word);
      const record=listings(realm,charmCategory,word), offers=charmOffers(set);
      const saved=cart2().get('charm:'+set.name)?.parts[0]?.product.id;
      const pageKey='charmPage:'+set.name, pages=Math.ceil(offers.length/charmPageSize);
      const page=Math.max(0,Math.min(draft().get(pageKey)||0,pages-1)), start=page*charmPageSize;
      const rows=offers.slice(start,start+charmPageSize).map(product=>{
        const added=product.id===saved;
        return `<li class="charm-listing">${charmPhotoButton(product)}
          <div class="charm-listing-info"><strong>${unitMoney(product.price)}</strong><span>#${product.itemNumber}</span></div>
          <button type="button" class="charm-buy" data-charm-add="${product.id}" aria-disabled="${added}" aria-label="${added?'In your cart':saved?'Replace with':'Add'} ${esc2(set.name)}, #${product.itemNumber}">${added?'✓ In your cart':saved?'Replace set':'Add set'}</button></li>`;
      }).join('');
      const pager=pages>1?`<div class="charm-pager"><button type="button" data-charm-page="${page-1}" aria-label="Previous ${esc2(set.name)} listings" ${page===0?'disabled':''}>Previous</button>
        <span aria-live="polite">${start+1}–${Math.min(start+charmPageSize,offers.length)} of ${offers.length}</span>
        <button type="button" data-charm-page="${page+1}" aria-label="Next ${esc2(set.name)} listings" ${page+1===pages?'disabled':''}>Next</button></div>`:'';
      const status=record.failed?'<p role="status">Could not load listings. <button type="button" class="text-button" data-retry-sockets>Try again</button></p>':
        `<p role="status">${record.pending?'Checking availability…':'No matching set in stock.'}</p>`;
      return `<section class="charm-section" data-charm-section="${esc2(set.name)}"><h3>${esc2(set.name)}</h3>${rows?`<ul class="charm-listings" aria-label="${esc2(set.name)} listings">${rows}</ul>${pager}`:status}</section>`;
    }).join('');
    $2('#socketPanel').innerHTML='<header class="panel-heading"><h2 tabindex="-1">Set Charms for your build</h2><button class="text-button" data-socket-view="gear">Back to equipment</button></header><div class="socket-panel-body charm-sections">'+sections+'</div>';
  }
  function renderSocketCards(b, gems) {
    const title = gems ? "Gems" : "Runes";
    const recommendations = gems ? b?.gemTotals : b?.runePairs;
    const feed=checkSocketListings(b,gems);
    const hasListings = gems
      ? recommendations?.some(g => products("gem", g.family).length)
      : recommendations?.some(pair => pair.runes.some(r => products("rune", r.name).length));
    let cards = "";
    if (recommendations?.length) {
      cards = gems ? renderGems(b) : renderRunes(b);
    }
    const stock = feed.failed ? '<p class="socket-notice" role="status">Some store listings could not be loaded. <button type="button" data-retry-sockets>Try again</button></p>' : feed.loading ? '<p class="socket-notice" role="status">Checking store availability…</p>' : hasListings ? "" : '<div class="empty season-empty"><h3>Coming soon</h3><p>No Season 16 '+title.toLowerCase()+' are listed here yet.</p></div>';
    const changed=hasListings && groups().some(g=>(g.parts.length || (g.removeRequested && cart2().has(g.key))) && !same2(cart2().get(g.key),g));
    const bulk=hasListings ? '<div class="socket-intro"><button type="button" class="primary" data-socket-add-all '+(changed?'':'disabled')+'>Add selected '+title.toLowerCase()+'</button></div>' : "";
    const heading = '<header class="panel-heading"><h2 tabindex="-1">'+title+' for your build</h2><button class="text-button" data-socket-view="gear">Back to equipment</button></header>';
    $2("#socketPanel").innerHTML = heading+'<div class="socket-panel-body">'+bulk+'<div class="socket-products">'+cards+'</div>'+stock+'</div>';
  }

  function render2(force = false) {
    if (!force && view !== "gear" && $2("#socketPanel").contains(document.activeElement) && document.activeElement.matches("input,select")) return;
    const b = recommendations(), gemCount = b?.gemTotals.reduce((n, g) => n + g.count, 0) || 0, runeCount = b?.runePairs.reduce((n, p) => n + p.runes.length, 0) || 0;
    const charmSets=context2().realm==='15943' ? b?.charmSets||[] : [];
    if(view==='charms'&&!charmSets.length)view='gear';
    const charmTab=charmSets.length ? `<button data-socket-view="charms" aria-pressed="${view==='charms'}"><img src="${horadricSealIcon}" alt=""><span>Set Charms <b>${charmSets.length}</b></span></button>` : '';
    const gemIcon = art.gem.Ruby, runeIcon = art.rune.Cem;
    $2("#socketNav").innerHTML = `<span class="loadout-nav-label">Complete your build</span><div class="loadout-sections" role="group" aria-label="Build shopping categories"><button data-socket-view="gear" aria-pressed="${view === "gear"}"><img src="https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-helm.png" alt=""><span>Equipment</span></button><button data-socket-view="gems" aria-pressed="${view === "gems"}"><img src="${esc2(gemIcon)}" alt=""><span>Gems <b>${gemCount}</b></span></button><button data-socket-view="runes" aria-pressed="${view === "runes"}"><img src="${esc2(runeIcon)}" alt=""><span>Runes <b>${runeCount}</b></span></button>${charmTab}</div>`;
    $2("#gearPanel").hidden = view !== "gear";
    $2("#socketPanel").hidden = view === "gear";
    if (view === "gear") return;
    if(view==='charms')renderCharms(charmSets);
    else renderSocketCards(b, view === "gems");
  }
  function show(next, notify = true) {
    view = next;
    if (notify) onViewChange();
    if (view !== "gear" && matchMedia("(max-width:760px)").matches) $2("#socketPanel").scrollIntoView({ behavior: "smooth", block: "start" });
  }
  function removePart(key3, productId) {
    const group2 = cart2().get(key3);
    if (!group2) return;
    if (!key3.startsWith("runes:")) {
      cart2().delete(key3);
      return;
    }
    const removed = group2.parts.find((part) => String(part.product.id) === productId);
    if (!removed) return;
    const pair = recommendations().runePairs.find((pair2) => "runes:" + pair2.pairId === key3);
    const index = pair?.runes.findIndex((r) => r.name === removed.product.family);
    if (index >= 0) runeDraft(pair).quantities[index] = 0;
    const parts = group2.parts.filter((part) => part !== removed);
    if (parts.length) cart2().set(key3, { ...group2, parts, total: socketLineTotal(parts) });
    else cart2().delete(key3);
  }
  document.addEventListener("click", async (e) => {
    const tab = e.target.closest("[data-socket-view]"), add2 = e.target.closest("[data-socket-add]"), all = e.target.closest("[data-socket-add-all]"), remove = e.target.closest("[data-socket-remove]");
    if (tab) {
      show(tab.dataset.socketView);
      return;
    }
    if (add2 || all) {
      const before=key2(), selectedView=view;
      if (await shoppingStatus() || key2()!==before || view!==selectedView || !(add2||all).isConnected) return;
      const selected = all ? groups() : groups().filter((g) => g.key === add2.dataset.socketAdd);
      let changed = 0;
      for (const g of selected) if (save(g)) changed++;
      render2();
      onChange();
      toast2(changed ? "Your item list has been updated" : "Your selection is already in the cart");
    }
    if (remove) {
      removePart(remove.dataset.socketRemove, remove.dataset.productId);
      render2();
      onChange();
    }
  });
  function updateDraft(e) {
    const t = e.target, b = recommendations();
    let id;
    if (t.dataset.gemGrade) {
      gemDraft(b.gemTotals.find((g2) => g2.family === t.dataset.gemGrade)).productId = t.value;
      render2(true);
      return;
    } else if (t.dataset.gemQty) {
      gemDraft(b.gemTotals.find((g2) => g2.family === t.dataset.gemQty)).quantity = socketQuantity(t.value);
      id = "gem:" + t.dataset.gemQty;
    } else if (t.dataset.runePair) {
      runeDraft(b.runePairs.find((p) => p.pairId === t.dataset.runePair)).quantities[Number(t.dataset.runeIndex)] = socketQuantity(t.value);
      id = "runes:" + t.dataset.runePair;
    } else return;
    const g = groups().find((g2) => g2.key === id), card = t.closest(".socket-card");
    card.querySelector("footer strong").textContent = g.parts.length ? money2(socketLineTotal(g.parts)) : "\u2014";
    const add2 = card.querySelector("[data-socket-add]"), state2 = buttonState(g);
    add2.disabled = state2.disabled;
    add2.textContent = state2.label;
    const pending = groups().filter((g2) => (g2.parts.length || g2.removeRequested && cart2().has(g2.key)) && !same2(cart2().get(g2.key), g2)), all = $2("[data-socket-add-all]");
    if (!all) return;
    all.disabled = !pending.length;
    all.textContent = pending.length ? "Add " + (view === "gems" ? "selected gems" : "selected runes") : "Selections in cart";
  }
  $2("#socketPanel").addEventListener("input", updateDraft);
  $2("#socketPanel").addEventListener("change", updateDraft);
  function reviewRows() {
    return [...cart2().values()].flatMap((group2) => group2.parts.map(({ product, quantity: quantity2 }) => {
      const name = product.kind === "charm" ? group2.name : product.kind === "rune" ? product.family : product.name;
      return `<div class="review-row socket-review" data-review-sku="${esc2(product.id)}">${product.kind==="charm"?charmPhotoButton(product):image(product)}<div><strong>${esc2(name)} \xD7${quantity2}</strong><small>${product.kind === "rune" ? "Rune \xB7 " : ""}${esc2(product.kind==='charm'?'Full 7 Of Set Charms':group2.placement)} \xB7 #${esc2(product.itemNumber)}</small></div><span class="review-price">${unitMoney(product.price * quantity2)}</span><button data-socket-remove="${esc2(group2.key)}" data-product-id="${esc2(product.id)}" aria-label="Remove ${esc2(name)}">Remove</button></div>`;
    })).join("");
  }
  return { prepareRecommendedSockets, addMissingSockets, render: render2, showEquipment: () => show("gear", false), get active() {
    return view !== "gear";
  }, items: () => [...cart2().values()], total: () => [...cart2().values()].reduce((n, x) => n + x.total, 0), count: () => [...cart2().values()].reduce((n, x) => n + x.parts.reduce((sum, p) => sum + p.quantity, 0), 0), reviewRows, exportItems: () => [...cart2().values()].flatMap((x) => x.parts.map((p) => ({ itemNumber: "#" + p.product.itemNumber, name: p.product.name, quantity: p.quantity, unitPrice: p.product.price, total: p.product.price * p.quantity, placement: x.placement, kind: p.product.kind, catalogCapturedAt: data.catalog.capturedAt }))) };
}

// app.js

var $ = (s) => document.querySelector(s);
var esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
var money = (n) => new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(n);
var gaIcon = '<img class="ga-icon" src="https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/greater-affix.png" width="20" height="20" alt="" aria-hidden="true">';
var gaTarget = () => '<span class="ga-target" role="img" aria-label="Greater Affix recommended by this build" title="BD target: Greater Affix">' + gaIcon + "</span>";
function gaCount(n) {
  if (n === null || !Number.isInteger(n) || n < 0) return '<span class="ga-unknown">GA unknown</span>';
  return '<span class="ga-count" role="img" aria-label="' + n + ' Greater Affixes in total" title="' + n + ' Greater Affixes in total; specific rolls unverified">' + (n === 0 ? '<span class="ga-zero">0 GA</span>' : gaIcon.repeat(Math.min(n, 4))) + (n > 4 ? "<span>\xD7 " + n + "</span>" : "") + "</span>";
}
const catalogEndpoint='D4-Build-Shop.html?catalog=season16';
const notice=document.querySelector('#catalogNotice');
const message=document.querySelector('#catalogMessage');
const retry=document.querySelector('#catalogRetry');
const updating='The Build Shop is under maintenance. Your selection is saved on this page. Please try again in a moment.';
const unavailable='We couldn’t check the Build Shop status. Your selection is saved on this page. Please try again.';
async function requestShopJSON(url){
  const response=await fetch(url,{cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(12000)});
  if(!response.ok)throw Error('Shop data unavailable');
  return response.json();
}
function showNotice(text){
  message.textContent=text;
  notice.hidden=!text;
}
let checkPending, recoveryTimer;
async function shoppingStatus(){
  if(!checkPending) checkPending=(async()=>{
    let text;
    try{
      const result=await requestShopJSON('D4-Build-Shop.html?catalogStatus=season16');
      if(typeof result.maintenance!=='boolean') throw Error('Invalid status');
      text=result.maintenance?updating:'';
    }catch{text=unavailable;}
    showNotice(text);
    const inDialog=document.querySelector('#dialogShopStatus');
    if(inDialog)inDialog.textContent=text;
    clearTimeout(recoveryTimer);
    if(text)recoveryTimer=setTimeout(()=>void shoppingStatus(),6000);
    return text;
  })().finally(()=>{checkPending=null;});
  return checkPending;
}
async function loadBuildCatalog(){
  while(true){
    try{
      const data=await requestShopJSON(catalogEndpoint);
      if(data.schema!==1||data.season!==16||!data.config?.builds?.length||!data.socketData?.builds||!data.guideTagIds)throw Error('Invalid catalog');
      showNotice(''); retry.hidden=true;
      return data;
    }catch{
      showNotice('Build guides could not be loaded. Please try again.');
      retry.hidden=false;
      await new Promise(resolve=>retry.onclick=resolve);
      retry.hidden=true;showNotice('Loading build guides…');
    }
  }
}
const {config,socketData,guideTagIds}=await loadBuildCatalog();

var snapshot = { groups: [] };
var identityTags = new Set(config.builds.flatMap((b) => b.slots.map((s) => Number(s.rule?.identityTagId)).filter(Boolean)));
var stock = createArmoryStock({ onUpdate: updateStockButton });
var cartPopup = makeCartPopup();
var initial = config.builds.find(b => b.classId === "barbarian") || config.builds[0];
var state = { classId: initial.classId, buildId: initial.id, slot: initial.slots[0].id, realm: "15943", budget: 1e4, minGA: 0, mode: $("#mode").value, groups: structuredClone(snapshot.groups), carts: /* @__PURE__ */ new Map(), ownership: /* @__PURE__ */ new Map(), live: /* @__PURE__ */ new Map(), busy: false, generation: 0, pages: {}, expanded: false, lastFailure: /* @__PURE__ */ new Set(), filters: /* @__PURE__ */ new Map(), requests: /* @__PURE__ */ new Map(), loaded: /* @__PURE__ */ new Set(), errors: /* @__PURE__ */ new Map(), catalogStatus: null };
var build = () => config.builds.find((x) => x.id === state.buildId);
var slots = () => build().slots;
var slot = () => slots().find((s) => s.id === state.slot);
var key = () => state.realm + ":" + state.buildId;
var cart = () => {
  if (!state.carts.has(key())) state.carts.set(key(), /* @__PURE__ */ new Map());
  return state.carts.get(key());
};
var owned = () => {
  if (!state.ownership.has(key())) state.ownership.set(key(), /* @__PURE__ */ new Set());
  return state.ownership.get(key());
};
var group = (s) => state.groups.find((g) => g.slotId === s?.id);

const horadricRows = [["Sescheron's Fury","Damage",null,false,"% Damage"],["Sescheron's Fury","Attack Speed",11077,false,"% Attack Speed"],["Sescheron's Fury","Damage Reduction",10891,false,"% Damage Reduction"],["Sescheron's Fury","Fury Generation",12603,true,"% Fury Generation"],["Sescheron's Fury","Maximum Fury",12605,true,"% Maximum Fury"],["Sescheron's Fury","Maximum Life",10839,false,"% Maximum Life"],["Sescheron's Fury","+1 Set count to Sescheron's Fury",12469,true,"% Set count to Sescheron's Fury"],["Berserker's Crucible","Attack Speed while Berserking",12437,false,"Attack Speed while Berserking"],["Berserker's Crucible","Elite Damage",12721,true,"% Elite Damage"],["Berserker's Crucible","Berserking duration",12719,true,"% Berserking duration"],["Berserker's Crucible","Movement Speed while Berserking",12595,true,"% Movement Speed while Berserking"],["Berserker's Crucible","Damage Reduction while Berserking",12593,true,"% Damage Reduction while Berserking"],["Berserker's Crucible","Lucky Hit: Up to a 8.5% chance to Become Berserking",12723,false,"Lucky Hit: Up to a % chance to Become Berserking"],["Berserker's Crucible","+1 Set count to Berserker's Crucible",12463,true,"% Set count to Berserker's Crucible"],["Arms of Arreat","Barrier Generation",10981,false,"% Barrier Generation"],["Arms of Arreat","Basic Skill Damage",12831,true,"% Basic Skill Damage"],["Arms of Arreat","Maximum Resolve",12589,true,"% maximum Resolve"],["Arms of Arreat","Cooldown Reduction to Weapon Mastery Skills",12591,true,"% Cooldown Reduction to Weapon Mastery Skills"],["Arms of Arreat","Weapon Mastery Skill Damage",12717,true,"% Weapon Mastery Skill Damage"],["Arms of Arreat","Vulnerable Damage",12459,false,"%Vulnerable Damage"],["Arms of Arreat","+1 Set count to Arms of Arreat",12461,true,"% Set count to Arms of Arreat"],["Bloodletter's Flow","Bleeding Damage",12725,false,"% Bleeding Damage"],["Bloodletter's Flow","Damage Reduction from Bleeding enemies",12597,true,"% Damage Reduction from Bleeding enemies"],["Bloodletter's Flow","Healing Received",10887,false,"% Healing Received"],["Bloodletter's Flow","Maximum Life",10839,false,"% Maximum Life"],["Bloodletter's Flow","Rupture Damage",12727,true,"% Rupture Damage"],["Bloodletter's Flow","Chance to Rupture enemies",12729,true,"Bloodletter's Flow % Chance to Rupture enemies"],["Bloodletter's Flow","Vulnerable Damage",12459,false,"%Vulnerable Damage"],["Bloodletter's Flow","+1 Set count to Bloodletter's Flow",12465,true,"% Set count to Bloodletter's Flow"],["Bul-Kathos' Pride","Ancient Skill Cooldown Reduction",12599,true,"% Ancient Skill Cooldown Reduction"],["Bul-Kathos' Pride","Ancient Skill Cost Reduction",12601,true,"% Ancient Skill Cost Reduction"],["Bul-Kathos' Pride","Ancient Skill Damage",12733,true,"% Ancient Skill Damage"],["Bul-Kathos' Pride","Ranks to Ancient Skills",11315,false,"% to Ancient Skills"],["Bul-Kathos' Pride","Direct Damage",12731,true,"% Direct Damage"],["Bul-Kathos' Pride","+1 Set count to Bul-Kathos' Pride",12467,true,"% Set count to Bul-Kathos' Pride"],["Storm Shepherd's Call","Nature Magic Skill Damage",12805,true,"% Nature Magic Skill Damage"],["Storm Shepherd's Call","Storm Skill Damage",12809,true,"% Storm Skill Damage"],["Storm Shepherd's Call","Lightning Damage",null,false,"Lightning Damage"],["Storm Shepherd's Call","Physical Damage",null,false,"Physical Damage"],["Storm Shepherd's Call","Maximum Spirit",12617,true,"% Maximum Spirit"],["Storm Shepherd's Call","Ranks to Cyclone Armor",11191,false,"% to Cyclone Armor"],["Storm Shepherd's Call","+1 Set count to Storm Shepherd's Call",12479,true,"% Set count to Storm Shepherd's Call"],["Song of the Old Mountain","Earth Skill Damage",12803,true,"% Earth Skill Damage"],["Song of the Old Mountain","Nature Magic Skill Damage",12805,true,"% Nature Magic Skill Damage"],["Song of the Old Mountain","Physical Damage",null,false,"Physical Damage"],["Song of the Old Mountain","Damage to Crowd Controlled enemies",null,false,"Damage to Crowd Controlled Enemies"],["Song of the Old Mountain","Damage while Healthy",12449,false,"%Damage while Healthy"],["Song of the Old Mountain","Enemies are Petrified for +3 seconds.",12807,true,"Enemies are Petrified for % seconds"],["Song of the Old Mountain","+1 Set count to Song of the Old Mountain",12477,true,"% Set count to Song of the Old Mountain"],["Might of the Den Mother","Damage Reduction",10891,false,"% Damage Reduction"],["Might of the Den Mother","Attack Speed while Berserking",12437,false,"Attack Speed while Berserking"],["Might of the Den Mother","Werebear Skill Damage",12787,true,"% Werebear Skill Damage"],["Might of the Den Mother","Damage while in Werebear form",12785,true,"% Damage while in Werebear form"],["Might of the Den Mother","Damage while Berserking",12783,false,"% Damage while Berserking"],["Might of the Den Mother","+1 Set count to Might of the Den Mother",12471,true,"% Set count to Might of the Den Mother"],["Rush of the Red Wolf Moon","Damage Reduction while Healthy",12613,true,"% Damage Reduction while Healthy"],["Rush of the Red Wolf Moon","Werewolf Skill Damage",12799,true,"% Werewolf Skill Damage"],["Rush of the Red Wolf Moon","Damage Over Time",null,false,"Damage Over Time"],["Rush of the Red Wolf Moon","Damage while in Werewolf form",12797,true,"% Damage while in Werewolf form"],["Rush of the Red Wolf Moon","Movement Speed while in Werewolf form",12615,true,"% Movement Speed while in Werewolf form"],["Rush of the Red Wolf Moon","Feral Rage triggers 3 second faster",12801,true,"Feral Rage triggers % second faster"],["Rush of the Red Wolf Moon","+1 Set count to Rush of the Red Wolf Moon",12475,true,"% Set count to Rush of the Red Wolf Moon"],["Nafain's Bestiary","Companion Skill Cooldown Reduction",12611,true,"% Companion Skill Cooldown Reduction"],["Nafain's Bestiary","Companion Skill Damage",12789,true,"% Companion Skill Damage"],["Nafain's Bestiary","Versatile Skill Damage",12791,true,"% Versatile Skill Damage"],["Nafain's Bestiary","Damage Reduction per Companion",12609,true,"% Damage Reduction per Companion"],["Nafain's Bestiary","Ravens passively attack faster",12793,true,"Ravens passively attack % faster"],["Nafain's Bestiary","Wolves gain additional charges",12795,true,"Wolves gains % additional Charges"],["Nafain's Bestiary","+1 Set count to Nafain's Bestiary",12473,true,"% Set count to Nafain's Bestiary"],["Radament's Desecration","Corpse Skill Damage",12819,true,"% Corpse Skill Damage"],["Radament's Desecration","Damage against Crowd Controlled Enemies",12821,true,"% Damage against Crowd Controlled Enemies"],["Radament's Desecration","Macabre Skill Cooldown Reduction",12679,true,"% Macabre Skill Cooldown Reduction"],["Radament's Desecration","Macabre Skill Damage",12823,true,"% Macabre Skill Damage"],["Radament's Desecration","Essence on Kill",10849,false,"% Essence On Kill"],["Radament's Desecration","Ultimate Skill Damage",12829,true,"% Ultimate Skill Damage"],["Radament's Desecration","+1 Set count to Radament's Desecration",12485,true,"% Set count to Radament's Desecration"],["Art of the Bone Weaver","Armor",10897,false,"% Armor"],["Art of the Bone Weaver","Bone Skill Cooldown Reduction",12675,true,"% Bone Skill Cooldown Reduction"],["Art of the Bone Weaver","Bone Skill Damage",12815,true,"% Bone Skill Damage"],["Art of the Bone Weaver","Core Skill Damage",12445,false,"%Core Skill Damage"],["Art of the Bone Weaver","Maximum Essence",12673,true,"% Maximum Essence"],["Art of the Bone Weaver","Movement Speed while Quintessence is active",12671,true,"% Movement Speed while Quintessence is active"],["Art of the Bone Weaver","+1 Set count to Art of the Bone Weaver",12481,true,"% Set count to Art of the Bone Weaver"],["Word of the Blood Binder","Blood Skill Cooldown Reduction",12685,true,"% Blood Skill Cooldown Reduction"],["Word of the Blood Binder","Blood Skill Damage",12827,true,"% Blood Skill Damage"],["Word of the Blood Binder","Damage while Healthy",12449,false,"%Damage while Healthy"],["Word of the Blood Binder","Fortification Generation",12683,true,"% Fortification Generation"],["Word of the Blood Binder","Life on Kill",10815,false,"% Life on Kill"],["Word of the Blood Binder","Maximum Life",10839,false,"% Maximum Life"],["Word of the Blood Binder","+1 Set count to Word of the Blood Binder",12489,true,"% Set count to Word of the Blood Binder"],["Peace of the Black Shroud","Resistance to All Elements",10889,false,"% Resistance to All Elements"],["Peace of the Black Shroud","Cold Damage",null,false,"Cold Damage"],["Peace of the Black Shroud","Damage to Crowd Controlled Enemies",null,false,"Damage to Crowd Controlled Enemies"],["Peace of the Black Shroud","Darkness Skill Cooldown Reduction",12677,true,"% Darkness Skill Cooldown Reduction"],["Peace of the Black Shroud","Darkness Skill Damage",12817,true,"% Darkness Skill Damage"],["Peace of the Black Shroud","Shadow Damage",null,false,"Shadow Damage"],["Peace of the Black Shroud","+1 Set count to Peace of the Black Shroud",12483,true,"% Set count to Peace of the Black Shroud"],["Rathma's Waking Touch","Minion Attack Speed",12681,true,"% Minion Attack Speed"],["Rathma's Waking Touch","Minion Damage",12825,true,"% Minion Damage"],["Rathma's Waking Touch","Physical Damage",null,false,"Physical Damage"],["Rathma's Waking Touch","Ranks to Skeleton Mage",11051,false,"% to Skeleton Mage"],["Rathma's Waking Touch","Ranks to Skeleton Warrior",10957,false,"% to Skeleton Warrior"],["Rathma's Waking Touch","+1 Set count to Rathma's Waking Touch",12487,true,"% Set count to Rathma's Waking Touch"],["Cathan's Righteous Will","Crowd Control Duration",null,false,"Crowd Control Duration"],["Cathan's Righteous Will","Damage to Crowd Controlled Enemies",null,false,"Damage to Crowd Controlled Enemies"],["Cathan's Righteous Will","Juggernaut Skill Cooldown Reduction",12695,true,"% Juggernaut Skill Cooldown Reduction"],["Cathan's Righteous Will","Juggernaut Skill Damage",12741,true,"% Juggernaut Skill Damage"],["Cathan's Righteous Will","Maximum Resolve Stacks",12693,false,"% Maximum Resolve Stacks"],["Cathan's Righteous Will","Thorns",10883,false,"% Thorns"],["Cathan's Righteous Will","+1 Set count to Cathan's Righteous Will",12495,true,"% Set count to Cathan's Righteous Will"],["Cathan's Dauntless Faith","Attack Speed",11077,false,"% Attack Speed"],["Cathan's Dauntless Faith","Critical Strike Chance",10865,false,"% Critical Strike Chance"],["Cathan's Dauntless Faith","Physical Damage",null,false,"Physical Damage"],["Cathan's Dauntless Faith","Damage to Weakened Enemies",12813,false,"% Damage to Weakened Enemies"],["Cathan's Dauntless Faith","Zealot Skill Cooldown Reduction",12687,true,"% Zealot Skill Cooldown Reduction"],["Cathan's Dauntless Faith","Zealot Skill Damage",12735,true,"% Zealot Skill Damage"],["Cathan's Dauntless Faith","+1 Set count to Cathan's Dauntless Faith",12491,true,"% Set count to Cathan's Dauntless Faith"],["Heaven's Radiant Fire","Damage to Judged Enemies",12747,false,"% Damage to Judged Enemies"],["Heaven's Radiant Fire","Healing Received",10887,false,"% Healing Received"],["Heaven's Radiant Fire","Holy Damage",12743,false,"% Holy Damage"],["Heaven's Radiant Fire","Judicator Skill Cooldown Reduction",12697,true,"% Judicator Skill Cooldown Reduction"],["Heaven's Radiant Fire","Judicator Skill Damage",12745,true,"% Judicator Skill Damage"],["Heaven's Radiant Fire","Maximum Life",10839,false,"% Maximum Life"],["Heaven's Radiant Fire","+1 Set count to Heaven's Radiant Fire",12497,true,"% Set count to Heaven's Radiant Fire"],["Light's Epiphany","Disciple Skill Cooldown Reduction",12699,true,"% Disciple Skill Cooldown Reduction"],["Light's Epiphany","Disciple Skill Damage",12749,true,"% Disciple Skill Damage"],["Light's Epiphany","Movement Speed",10899,false,"% Movement Speed"],["Light's Epiphany","Ultimate Skill Damage",12829,true,"% Ultimate Skill Damage"],["Light's Epiphany","Ranks to Ultimate Skills",12811,true,"% Ultimate Skills"],["Light's Epiphany","Vulnerable Damage",12459,false,"%Vulnerable Damage"],["Light's Epiphany","+1 Set count to Light's Epiphany",12499,true,"% Set count to Light's Epiphany"],["Cathan's Iron Conviction","Aura Potency",12739,true,"% Aura Potency"],["Cathan's Iron Conviction","Ranks to Aura Skills",12737,true,"% Aura Skills"],["Cathan's Iron Conviction","Ranks to Defiance Aura",11225,false,"% to Defiance Aura"],["Cathan's Iron Conviction","Faith Regeneration per Second",12689,true,"% Faith Regeneration per Second"],["Cathan's Iron Conviction","Ranks to Fanaticism Aura",11221,false,"% to Fanaticism Aura"],["Cathan's Iron Conviction","Ranks to Holy Light Aura",11223,false,"% to Holy Light Aura"],["Cathan's Iron Conviction","Maximum Faith",12691,true,"% Maximum Faith"],["Cathan's Iron Conviction","+1 Set count to Cathan's Iron Conviction",12493,true,"% Set count to Cathan's Iron Conviction"],["Nilfur's Narrow Eye","Basic Skill Damage",12831,true,"% Basic Skill Damage"],["Nilfur's Narrow Eye","Lucky Hit Chance",10867,false,"% Lucky Hit Chance"],["Nilfur's Narrow Eye","Marksman Skill Cooldown Reduction",12625,true,"% Marksman Skill Cooldown Reduction"],["Nilfur's Narrow Eye","Marksman Skill Damage",12579,true,"% Marksman Skill Damage"],["Nilfur's Narrow Eye","Ranks to Marksman Skills",12577,true,"% Marksman Skills"],["Nilfur's Narrow Eye","Movement Speed",10899,false,"% Movement Speed"],["Nilfur's Narrow Eye","+1 Set count to Nilfur's Narrow Eye",12505,true,"% Set count to Nilfur's Narrow Eye"],["Way of the Blurring Blade","Agility Skill Damage",12585,true,"% Agility Skill Damage"],["Way of the Blurring Blade","Ranks to Agility Skills",12583,true,"% Agility Skills"],["Way of the Blurring Blade","Critical Strike Damage",null,false,"Critical Strike Damage"],["Way of the Blurring Blade","Cutthroat Skill Cooldown Reduction",12629,true,"% Cutthroat Skill Cooldown Reduction"],["Way of the Blurring Blade","Cutthroat Skill Damage",12587,true,"% Cutthroat Skill Damage"],["Way of the Blurring Blade","Damage to Close Enemies",12447,false,"%Damage to Close Enemies"],["Way of the Blurring Blade","+1 Set count to Way of the Blurring Blade",12509,true,"% Set count to Way of the Blurring Blade"],["Applied Alchemy","13% Chance to Spawn Stun Grenades after Casting Non-Trap skills.",12619,true,"% to Spawn Stun Grenades after Casting Non-Trap skills"],["Applied Alchemy","Damage to Crowd Controlled Enemies",null,false,"Damage to Crowd Controlled Enemies"],["Applied Alchemy","Physical Damage",null,false,"Physical Damage"],["Applied Alchemy","Trap Skill Damage",12573,true,"% Trap Skill Damage"],["Applied Alchemy","Ranks to Trap Skills",12571,true,"% Trap Skills"],["Applied Alchemy","Vulnerable Damage",12459,false,"%Vulnerable Damage"],["Applied Alchemy","+1 Set count to Applied Alchemy",12501,true,"% Set count to Applied Alchemy"],["Spellbound Steel","Resistance to All Elements",10889,false,"% Resistance to All Elements"],["Spellbound Steel","Cold Damage",null,false,"Cold Damage"],["Spellbound Steel","Imbueable Skill Cooldown Reduction",12627,true,"% Imbueable Skill Cooldown Reduction"],["Spellbound Steel","Ranks to Imbuement Skills",12581,true,"% Imbuement Skills"],["Spellbound Steel","Poison Damage",12455,false,"%Poison Damage"],["Spellbound Steel","Shadow Damage",null,false,"Shadow Damage"],["Spellbound Steel","+1 Set count to Spellbound Steel",12507,true,"% Set count to Spellbound Steel"],["Legacy of the Sightless","Maximum Overpower Stacks",12575,true,"% Maximum Overpower Stacks"],["Legacy of the Sightless","Maximum Life",10839,false,"% Maximum Life"],["Legacy of the Sightless","Maximum Energy",12621,true,"% Maximum Energy"],["Legacy of the Sightless","Ultimate Skill Cooldown Reduction",12623,true,"% Ultimate Skill Cooldown Reduction"],["Legacy of the Sightless","Ultimate Skill Damage",12829,true,"% Ultimate Skill Damage"],["Legacy of the Sightless","Ranks to Ultimate Skills",12811,true,"% Ultimate Skills"],["Legacy of the Sightless","+1 Set count to Legacy of the Sightless",12503,true,"% Set count to Legacy of the Sightless"],["Habacalva's Cauldron","Damage over Time",null,false,"Damage Over Time"],["Habacalva's Cauldron","Fire Damage",null,false,"Fire Damage"],["Habacalva's Cauldron","Healing Received",10887,false,"% Healing Received"],["Habacalva's Cauldron","Life On Hit",10843,false,"% Life On Hit"],["Habacalva's Cauldron","Pyromancy Cooldown Reduction",12639,true,"% Pyromancy Cooldown Reduction"],["Habacalva's Cauldron","Pyromancy Skill Damage",12713,true,"% Pyromancy Skill Damage"],["Habacalva's Cauldron","+1 Set count to Habacalva's Cauldron",12515,true,"% Set count to Habacalva's Cauldron"],["Breath of the Frozen Sea","Barrier Generation",10981,false,"% Barrier Generation"],["Breath of the Frozen Sea","Chill Application",12631,true,"% Chill Application"],["Breath of the Frozen Sea","Cold Damage",null,false,"Cold Damage"],["Breath of the Frozen Sea","Damage to Crowd Controlled Enemies",null,false,"Damage to Crowd Controlled Enemies"],["Breath of the Frozen Sea","Frost Cooldown Reduction",12633,true,"% Frost Cooldown Reduction"],["Breath of the Frozen Sea","Cold Skill Damage",12709,true,"% Cold Skill Damage"],["Breath of the Frozen Sea","+1 Set count to Breath of the Frozen Sea",12511,true,"% Set count to Breath of the Frozen Sea"],["Cain's Wild Lightning","Critical Strike Chance",10865,false,"% Critical Strike Chance"],["Cain's Wild Lightning","Lightning Damage",null,false,"Lightning Damage"],["Cain's Wild Lightning","Movement Speed",10899,false,"% Movement Speed"],["Cain's Wild Lightning","Mana per Second",12635,true,"% Mana per Second"],["Cain's Wild Lightning","Shock Cooldown Reduction",12637,true,"% Shock Cooldown Reduction"],["Cain's Wild Lightning","Shock Skill Damage",12711,true,"% Shock Skill Damage"],["Cain's Wild Lightning","+1 Set count to Cain's Wild Lightning",12513,true,"% Set count to Cain's Wild Lightning"],["Tal Rasha's Threefold Way","Damage",null,false,"% Damage"],["Tal Rasha's Threefold Way","Ranks to Ball Lightning",10939,false,"% to Ball Lightning"],["Tal Rasha's Threefold Way","Ranks to Blizzard",10941,false,"% to Blizzard"],["Tal Rasha's Threefold Way","Maximum Mana",12643,true,"% Maximum Mana"],["Tal Rasha's Threefold Way","Ranks to Meteor",10945,false,"% to Meteor"],["Tal Rasha's Threefold Way","Mana when a Mastery Skill is Triggered",12641,true,"% Mana when a Mastery Skill is Triggered"],["Tal Rasha's Threefold Way","+1 Set count to Tal Rasha's Threefold Way",12517,true,"% Set count to Tal Rasha's Threefold Way"],["Tiraj's Uncanny Insight","Resistance to All Elements",10889,false,"% Resistance to All Elements"],["Tiraj's Uncanny Insight","Core Skill Damage",12445,false,"%Core Skill Damage"],["Tiraj's Uncanny Insight","Defensive Cooldown Reduction",12645,true,"% Defensive Cooldown Reduction"],["Tiraj's Uncanny Insight","Enchantment Damage",12715,false,"% Enchantment Damage"],["Tiraj's Uncanny Insight","Ranks to Familiar",11279,false,"% to Familiar"],["Tiraj's Uncanny Insight","Maximum Life",10839,false,"% Maximum Life"],["Tiraj's Uncanny Insight","+1 Set count to Tiraj's Uncanny Insight",12519,true,"% Set count to Tiraj's Uncanny Insight"],["Balazan's Bite","Centipede Damage",12551,false,"% Centipede Damage"],["Balazan's Bite","Damage Over Time",null,false,"Damage Over Time"],["Balazan's Bite","Healing Received",10887,false,"% Healing Received"],["Balazan's Bite","Poison Damage",12455,false,"%Poison Damage"],["Balazan's Bite","Enemies Poisoned for more than their remaining Life are instantly killed 3 seconds faster",12553,true,"% instant kill frequency on Enemies Poisoned for more than their remaining Life"],["Balazan's Bite","Ranks to Scourge",11219,false,"% to Scourge"],["Balazan's Bite","Damage to Weakened enemies",12813,false,"% Damage to Weakened Enemies"],["Balazan's Bite","+1 Set count to Balazan's Bite",12521,true,"% Set count to Balazan's Bite"],["Wumba's Embrace","Block Chance",12653,false,"% Block Chance"],["Wumba's Embrace","Blocked Damage Reduction",12651,true,"% Blocked Damage Reduction"],["Wumba's Embrace","Gorilla Skill Damage",12557,true,"% Gorilla Skill Damage"],["Wumba's Embrace","Maximum Resolve",12589,true,"% maximum Resolve"],["Wumba's Embrace","Thorns",10883,false,"% Thorns"],["Wumba's Embrace","Blocking has a 15% chance to pulse your Thorns",12569,true,"Blocking has % chance to pulse your Thorns"],["Wumba's Embrace","+1 Set count to Wumba's Embrace",12529,true,"% Set count to Wumba's Embrace"],["Rezoka's Rage","Dodge Chance",10901,false,"% Dodge Chance"],["Rezoka's Rage","Jaguar Skill Cast Speed",12567,true,"% Jaguar Skill Cast Speed"],["Rezoka's Rage","Jaguar Skill Critical Strike Chance",12565,true,"% Jaguar Skill Critical Strike Chance"],["Rezoka's Rage","Jaguar Skill Damage",12559,true,"% Jaguar Skill Damage"],["Rezoka's Rage","Maximum Ferocity",12563,true,"% maximum Ferocity"],["Rezoka's Rage","Prowess duration",12561,true,"% Prowess duration"],["Rezoka's Rage","+1 Set count to Rezoka's Rage",12527,true,"% Set count to Rezoka's Rage"],["Kwatli's Grace","Attacks Reduce Evade's Cooldown by 1.5 seconds",12287,false,"Attacks Reduce Evade's Cooldown by % Second"],["Kwatli's Grace","Damage Reduction while moving",12649,true,"% Damage Reduction while moving"],["Kwatli's Grace","Eagle Skill Damage",12555,true,"% Eagle Skill Damage"],["Kwatli's Grace","Lightning Damage",null,false,"Lightning Damage"],["Kwatli's Grace","Movement Speed",10899,false,"% Movement Speed"],["Kwatli's Grace","Vulnerable Damage",12459,false,"%Vulnerable Damage"],["Kwatli's Grace","+1 Set count to Kwatli's Grace",12525,true,"% Set count to Kwatli's Grace"],["Bliss of the Multitude","Centipede Damage",12551,false,"% Centipede Damage"],["Bliss of the Multitude","Eagle Skill Damage",12555,true,"% Eagle Skill Damage"],["Bliss of the Multitude","Gorilla Skill Damage",12557,true,"% Gorilla Skill Damage"],["Bliss of the Multitude","Incarnate Skill Damage",12647,true,"% Incarnate Skill Damage"],["Bliss of the Multitude","Jaguar Skill Damage",12559,true,"% Jaguar Skill Damage"],["Bliss of the Multitude","Ultimate Skill Damage",12829,true,"% Ultimate Skill Damage"],["Bliss of the Multitude","+1 Set count to Bliss of the Multitude",12523,true,"% Set count to Bliss of the Multitude"],["Fulcrum of Mefis","Attack Speed",11077,false,"% Attack Speed"],["Fulcrum of Mefis","Demonology Skill Damage",12761,true,"% Demonology Skill Damage"],["Fulcrum of Mefis","Lesser Demon Skill Damage",12763,true,"% Lesser Demon Skill Damage"],["Fulcrum of Mefis","Maximum Wrath",12657,true,"% Maximum Wrath"],["Fulcrum of Mefis","Chance to twist enemies into Lesser Demons",12765,true,"% chance to twist enemies into Lesser Demons at max Sadism"],["Fulcrum of Mefis","Ranks to Lesser Demon Skills",12759,true,"% ranks to Lesser Demon Skills"],["Fulcrum of Mefis","+1 Set count to Fulcrum of Mefis",12535,true,"% Set count to Fulcrum of Mefis"],["Flesh of Abaddon","Demonform Damage Bonus",12755,false,"% Demonform Damage Bonus"],["Flesh of Abaddon","Damage Reduction while in Demonform",12663,true,"% Damage Reduction while in Demonform"],["Flesh of Abaddon","Fire Damage",null,false,"Fire Damage"],["Flesh of Abaddon","Hellfire Skill Damage",12757,true,"% Hellfire Skill Damage"],["Flesh of Abaddon","Maximum Life",10839,false,"% Maximum Life"],["Flesh of Abaddon","Ranks to Hellfire Skills",12753,true,"% ranks to Hellfire Skills"],["Flesh of Abaddon","+1 Set count to Flesh of Abaddon",12533,true,"% Set count to Flesh of Abaddon"],["Shadow of Harash","Cooldown Reduction to Abyss Skills",12669,true,"% Cooldown Reduction to Abyss Skills"],["Shadow of Harash","Abyss Skill Damage",12781,true,"% Abyss Skill Damage"],["Shadow of Harash","Shadow Damage",null,false,"Shadow Damage"],["Shadow of Harash","Damage while in Shadowform",12779,true,"% Damage while in Shadowform"],["Shadow of Harash","Damage Reduction while in Shadowform",12667,true,"% Damage Reduction while in Shadowform"],["Shadow of Harash","Ranks to Abyss Skills",12777,true,"% ranks to Abyss Skills"],["Shadow of Harash","+1 Set count to Shadow of Harash",12539,true,"% Set count to Shadow of Harash"],["Rite of the Nameless","Occult Skill Damage",12773,true,"% Occult Skill Damage"],["Rite of the Nameless","Sigil Skill Damage",12775,true,"% Sigil Skill Damage"],["Rite of the Nameless","Ranks to Occult Skills",12767,true,"% ranks to Occult Skills"],["Rite of the Nameless","Ranks to Sigil of Chaos",12769,true,"% ranks to Sigil of Chaos"],["Rite of the Nameless","Ranks to Sigil of Subversion",12665,true,"% ranks to Sigil of Subversion"],["Rite of the Nameless","Ranks to Sigil of Summons",12771,true,"% ranks to Sigil of Summons"],["Rite of the Nameless","+1 Set count to Rite of the Nameless",12537,true,"% Set count to Rite of the Nameless"],["Chains of Horazon","Attack Speed",11077,false,"% Attack Speed"],["Chains of Horazon","Dominance Generation",12655,true,"% Dominance Generation"],["Chains of Horazon","Maximum Wrath",12657,true,"% Maximum Wrath"],["Chains of Horazon","Soul Shard Skill Damage",12751,true,"% Soul Shard Skill Damage"],["Chains of Horazon","Soul Shard Skill Cost Reduction",12661,true,"% Soul Shard Skill Cost Reduction"],["Chains of Horazon","Wrath Generation",12659,true,"% Wrath Generation"],["Chains of Horazon","+1 Set count to Chains of Horazon",12531,true,"% Set count to Chains of Horazon"],["Slaughter","Movement Speed for 4 Seconds After Killing an Elite",12173,false,"% Movement Speed for 4 Seconds After Killing an Elite"],["Slaughter","Damage to Elites",12833,true,"% Damage to Elites"],["Slaughter","Damage Reduction from Elites",12705,true,"% Damage Reduction from Elites"],["Slaughter","Bonus Experience from Elites",12703,true,"% Bonus Experience from Elites"],["Slaughter","+1 Set count to Slaughter",12547,true,"% Set count to Slaughter"],["Practiced Technique","Bonus Kill Experience ( at level 70)",12701,true,"% Bonus Kill Experience (% at level 70)"],["Practiced Technique","Gold Drop Rate",12269,false,"% Gold Drop Rate"],["Practiced Technique","Potion Capacity",11003,false,"% Potion Capacity"],["Practiced Technique","Movement Speed",10899,false,"% Movement Speed"],["Practiced Technique","+1 Set count to Practiced Technique",12545,true,"% Set count to Practiced Technique"],["Survival","All Stats",12247,false,"% All Stats"],["Survival","Armor",10897,false,"% Armor"],["Survival","Maximum Life",10839,false,"% Maximum Life"],["Survival","Maximum Resistance to All Elements",12707,true,"% Maximum Resistance to All Elements"],["Survival","+1 Set count to Survival",12549,true,"% Set count to Survival"],["Dark Pact","Non-Physical Damage",12273,false,"% Non-Physical Damage"],["Dark Pact","Lucky Hit Chance",10867,false,"% Lucky Hit Chance"],["Dark Pact","+1 Set count to Dark Pact",12541,true,"% Set count to Dark Pact"],["Mastery","Basic Skill Damage",12831,true,"% Basic Skill Damage"],["Mastery","Core Skill Damage",12445,false,"%Core Skill Damage"],["Mastery","Ranks to All Skills",11313,false,"% to All Skills"],["Mastery","+1 Set count to Mastery",12543,true,"% Set count to Mastery"],["Might of the Den Mother","Damage Reduction per stack of Stoicism",12607,true,"% Damage Reduction per stack of Stoicism"]];
// Each row describes a set, its guide wording, the active shop ID, whether
// the tag occurs only as a Horadric effect, and its English shop wording.
const horadricKey = label => affixNameKey(label).replace(/[.]+$/, '');
const horadricIndex = new Map();
for (const [set, effect, id, exclusive, shop] of horadricRows) {
  const record = {set, effect, id, exclusive, shop};
  for (const key of new Set([horadricKey(effect), horadricKey(shop)])) {
    if (!horadricIndex.has(key)) horadricIndex.set(key, []);
    horadricIndex.get(key).push(record);
  }
}
function horadricOptions(slot) {
  if (slot.rule?.mode !== 'legendary_base') return [];
  const out = [];
  for (const note of slot.processing || []) {
    if (note.kind !== 'Horadric affix' || !note.name?.trim()) continue;
    const name = note.name.trim();
    const colon = name.indexOf(':');
    const prefix = colon < 0 ? '' : name.slice(0,colon).trim();
    const scoped = prefix && horadricSets.has(horadricKey(prefix));
    const effect = scoped ? name.slice(colon+1).trim() : name;
    const pool = horadricIndex.get(horadricKey(effect)) || [];
    const rows = pool.filter(r=>r.id!==null && (!scoped || horadricKey(r.set)===horadricKey(prefix)));
    const ids = new Set(rows.map(r=>r.id));
    const allowBare = ids.size===1 && rows.every(r=>r.exclusive) &&
      (!scoped || horadricRows.every(([set,,id])=>id!==rows[0].id || horadricKey(set)===horadricKey(prefix)));
    // A shared stat cannot establish its set. Accept only a set-qualified
    // listing tag in that case. Socket set-count tags have distinct IDs.
    const qualified = new Set();
    for (const r of rows) {
      for (const alias of [r.effect,r.shop]) {
        qualified.add(horadricKey(r.set)+':'+horadricKey(alias));
      }
    }
    const count = /^\+1 set count to (.+)$/i.exec(name);
    const setName = scoped ? prefix : (count?.[1] || '');
    const displayName = count ? '+1 Set Count' : effect;
    out.push({name, displayName, setName, horadric:true, id:allowBare ? rows[0].id : null, qualified});
  }
  return out;
}
const horadricSets = new Set(horadricRows.map(row=>horadricKey(row[0])));
function matchesHoradric(actual, target) {
  if (target.id !== null && Number(actual.id)===target.id) return true;
  const label=String(actual.name||'');
  const colon=label.indexOf(':');
  return colon>=0 && target.qualified.has(horadricKey(label.slice(0,colon))+':'+horadricKey(label.slice(colon+1)));
}

// Guide wording and item-tag spellings can differ even on the same unique.
// Only the reviewed skill vocabulary is eligible for a rank match.
const skillRankTags = {
  "abyss skills": 11307,
  "advance": 11061,
  "ball lightning": 10939,
  "basic skills": 11049,
  "blessed hammer": 11147,
  "bone spirit": 10911,
  "boulder": 10921,
  "brawling skills": 10947,
  "charge": 10903,
  "command fallen": 11069,
  "companion skills": 11269,
  "core skills": 11131,
  "counterattack": 11217,
  "darkness skills": 11351,
  "defensive skills": 11205,
  "divine lance": 11151,
  "double swing": 11083,
  "dread claws": 11161,
  "firewall": 10943,
  "frost skills": 11367,
  "golem": 11211,
  "gorilla skills": 11377,
  "hydra": 11261,
  "ice armor": 11201,
  "imbuement skills": 11273,
  "imbuements skills": 11273,
  "incinerate": 11127,
  "macabre skills": 11209,
  "mastery skills": 10951,
  "meteor": 10945,
  "minion skills": 11353,
  "penetrating shot": 11107,
  "pyromancy skills": 11369,
  "rabies": 10925,
  "ravager": 10967,
  "rend": 11081,
  "shadow imbue": 11253,
  "shadow imbuement": 11253,
  "sigil of summons": 11303,
  "skeleton mage": 11051,
  "trample": 10927,
  "trap skills": 11365,
  "war cry": 10909,
  "whirlwind": 11087,
  "wolves": 11259,
  "zeal": 11153
};
const ordinaryAliases = {
  "all damage multipler": 10809,
  "all skills": 11313,
  "attacks reduce evade's cooldown": 12287,
  "critcal strike chance": 10865,
  "evade grants movement speed": 12061,
  "faith per second": 10983,
  "lucky hit: up to a 40% chance to deal fire damage": 12293,
  "vigor per second": 10959
};
const equivalentGuideTags = {
  "imbuement skills": [12581],
  "ranks to abyss skills": [12777],
  "ranks to basic skills": [12457],
  "ranks to sigil of summons": [12771]
};
const primaryStatByClass = {
  barbarian: 'Strength', paladin: 'Strength', rogue: 'Dexterity', spiritborn: 'Dexterity',
  druid: 'Willpower', warlock: 'Willpower', sorcerer: 'Intelligence', necromancer: 'Intelligence'
};
const slotClasses = new WeakMap(config.builds.flatMap(build => build.slots.map(slot => [slot, build.classId])));
function ordinaryOption(slot, name, key) {
  if (key === 'primary core stat') {
    const stat = primaryStatByClass[slotClasses.get(slot)];
    if (stat && guideTagIds[affixNameKey(stat)] != null)
      return {name, displayName:stat, id:guideTagIds[affixNameKey(stat)]};
  }
  const flay = key === 'flay' && slot.rule?.mode === 'legendary_base' && Number(slot.rule.cid) === 1899;
  const skill = key.replace(/^ranks to /, '');
  const rankId = Object.hasOwn(skillRankTags, skill) ? skillRankTags[skill] : null;
  const alias = Object.hasOwn(ordinaryAliases, key) ? ordinaryAliases[key] : null;
  const id = guideTagIds[key] ?? (flay ? 11007 : rankId ?? alias);
  const otherIds = (equivalentGuideTags[key] || []).filter(other => other !== id);
  const displayName = flay ? 'Ranks to Flay' : key === 'all damage multipler' ? 'All Damage Multiplier' :
    key === 'critcal strike chance' ? 'Critical Strike Chance' : name;
  return {name, displayName, id, otherIds};
}

const affixOptionsBySlot = new WeakMap();
function filterOptions(s) {
  if (affixOptionsBySlot.has(s)) return affixOptionsBySlot.get(s);
  const options = new Map();
  s.guideStats.forEach(name => {
    const key = affixNameKey(name);
    if (options.has(key)) return;
    options.set(key, ordinaryOption(s,name,key));
  });
  for (const target of horadricOptions(s)) options.set('horadric:'+target.name, target);
  const list = [...options.values()];
  affixOptionsBySlot.set(s,list);
  return list;
}
function selectedAffixIndices(s) { return state.filters.get(key() + ":" + s.id) ?? []; }
function selectedStats(s) {
  const options = filterOptions(s);
  const selection = selectedAffixIndices(s);
  return selection ? options.filter((_,i)=>selection.includes(i)) : [];
}
function renderAffixChoices(s, targets, options) {
  const root = $("#rules");
  const focused = root.contains(document.activeElement) ? document.activeElement : null;
  const ordinary = [], horadric = [];
  options.forEach((option, index) => {
    (option.horadric ? horadric : ordinary).push({option, index});
  });

  function groupMarkup(title, entries) {
    if (!entries.length) return '';
    const sets = new Set(entries.map(({option}) => option.setName));
    const commonSet = sets.size === 1 ? [...sets][0] : '';
    const buttons = entries.map(({option, index}) => {
      const label = option.displayName || option.name;
      const setLabel = option.setName && !commonSet ? ' · ' + option.setName : '';
      return '<label class="affix-choice"><input name="affix" type="checkbox" value="' + index + '"' +
        (targets.includes(option) ? ' checked' : '') + '><span>' + esc(label + setLabel) + '</span></label>';
    }).join('');
    const context = commonSet ? '<span class="affix-set-name">' + esc(commonSet) + '</span>' : '';
    return '<fieldset class="affix-options affix-family"><legend>' + title + context +
      '</legend>' + buttons + '</fieldset>';
  }

  const groups = groupMarkup('Ordinary affixes', ordinary) + groupMarkup('Horadric affixes', horadric);
  const hint = !targets.length ? (s.rule ? 'Optional: select your best-in-slot affixes to narrow the results.' : 'Select your best-in-slot affixes for this build.') :
    targets.length + (s.rule ? ' selected · Gear must match every selected affix.' : ' selected · Saved for this build.');
  const limit = targets.some(a => a.horadric && !a.qualified.size)
    ? ' · A selected Horadric effect has no active tag mapping.'
    : targets.some(a => a.horadric && a.id === null) ? ' · Shared effects require a listing tag that names the set.' : '';
  root.innerHTML = '<div class="stat-label"><strong>Recommended affixes</strong>' +
    '<button class="text-button" id="slotStats">Build details ↗</button></div>' +
    (groups ? '<p class="stat-note" id="filterHint">' + esc(hint + limit) + '</p>' + groups
      : '<p class="stat-note">No affixes specified for this slot.</p>');
  if (focused?.name === 'affix') root.querySelector('input[value="' + CSS.escape(focused.value) + '"]')?.focus({preventScroll:true});
  if (focused?.id === 'slotStats') root.querySelector('#slotStats')?.focus({preventScroll:true});
}

function activeRule(s) {
  return s.rule ? { ...s.rule, required: selectedStats(s) } : null;
}
function candidates(s, selected = cart()) {
  if (!s?.rule) return [];
  return (group(s)?.items || []).filter((p) => p.stock > 0 && p.price <= state.budget && (state.minGA === 0 || p.ga !== null && p.ga >= state.minGA) && matchesEquipment(p, activeRule(s)) && ![...selected.entries()].some(([id, x]) => id !== s.id && (x.id === p.id || s.rule.kind === "Unique" && x.identity === p.identity))).sort((a, b) => state.mode === "ga" ? b.ga - a.ga || a.price - b.price || a.id - b.id : a.price - b.price || b.ga - a.ga || a.id - b.id);
}
var localIcons = { "arreat's_bearing.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/arreat's_bearing.png", "barbarian.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/barbarian.png", "d4_2h_sword.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/d4_2h_sword.webp", "d4_chest_armor.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/d4_chest_armor.webp", "d4_polearm.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/d4_polearm.webp", "d4_weapon.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/d4_weapon.webp", "druid.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/druid.png", "elegy.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/elegy.webp", "greater-affix.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/greater-affix.png", "harmony_of_ebewaka.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/harmony_of_ebewaka.png", "infernal-homunculus.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/infernal-homunculus.webp", "leoric-s-crown.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/leoric-s-crown.webp", "moloch-s-beating-flame.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/moloch-s-beating-flame.webp", "necromancer.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/necromancer.png", "paladin.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/paladin.png", "ring_of_starless_skies.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/ring_of_starless_skies.png", "ring_of_the_midnight_sun.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/ring_of_the_midnight_sun.png", "rod_of_kepeleke.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/rod_of_kepeleke.png", "rogue.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/rogue.png", "slot-amulet.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-amulet.png", "slot-bludgeoning_weapon.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-bludgeoning_weapon.png", "slot-boots.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-boots.png", "slot-chest_armor.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-chest_armor.png", "slot-dual-wield_weapon_1.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-dual-wield_weapon_1.png", "slot-dual-wield_weapon_2.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-dual-wield_weapon_2.png", "slot-gloves.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-gloves.png", "slot-helm.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-helm.png", "slot-pants.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-pants.png", "slot-ring_1.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-ring_1.png", "slot-ring_2.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-ring_2.png", "slot-slashing_weapon.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-slashing_weapon.png", "sorcerer.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/sorcerer.png", "spiritborn.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/spiritborn.png", "temerity.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/temerity.png", "the-eightfold-idol.webp": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/the-eightfold-idol.webp", "tuskhelm_of_joritz_the_mighty.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/tuskhelm_of_joritz_the_mighty.png", "warlock.png": "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/warlock.png" };
const slotArtwork = {"Offhand":"data:image/png;base64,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","Ranged Weapon":"data:image/png;base64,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","Shield":"data:image/webp;base64,UklGRo4eAABXRUJQVlA4WAoAAAAQAAAAdwAAswAAQUxQSP4LAAABGbNp2+ZoJwc7ov/hmZkabHyjxhEIJO0vPkJEpK6D2LZVZZ/7vn80EsGcPGSgBD3c3bkEYCZiAiYAG7VthyTZut/vCySqu4+t7mPbG6Nj27aNWaexbdu2vfewex/b9tk2qiojIz6874/Kqo6M/Ob8jogJIP4hyxvbGTnGJiZPBgMF2wFBxBwogE1JBEZgAFUxM5uYiAjUgCgGNh0Rc4RM8JSVjJpNSsThe04BhoJhEwKw0wQEGCAmsAmZNqygOaLOMqKTgQQAppo+7BAIkWgJMmBgo8kRB7TACphDhOQNZaoCGACYuvScDZFARCEDamBXJQiC2+DhxvNswkjJKWITgQleAK5/FzHEqJEkGVRRM1PsRILDiRP8kerT/oiNp4lYqpKCMllz0TL2Aq7cOOTQAYeAGyCSMLUTiDhaYAbUPPcaNl9zZkCT672qynSACXx+hWvgwgtZ0ZNjIqtiG0RwrvqtS3CFazjxBw70GASmXYLzZ/f0GlNMWRUDRJxza45ew1XOoO8tUKvplPy/uGcd0zrFrKZHnHNrxv2g3M9QCEz6aqWhbciHG/aHji6tiNkMq/n8P2HcS6dj/36xgIhgU7kCgBF43+0Puq7rw4qQAc6fZ+Rmr+PY7CeDC/z0m7quO4irkKPRcp6xT4XZbNYfyZ5pT/n9+Kp71+pwFUPMbLMd2MmryFFFX5cXP3ZwcPCe9bqPiqxHe4ZzzlKVzGqw6ViG9BxGPwUJCBie0Wc9QC8toWLSKbHFTes6C268jes5gLoJGZD48j8Z67SRWM8DRjXaTS2wBgZpmHam0hmjxVhlNa9Qj2ZmpmogTFsA/oPxFyZinWebX8vT2UURlp/7esZfdACLAfiM0eBHHskcaAhOnU7G8bmvZ4s/8gKc0VU+cXkL/NI9mZsGmuQUnUhF/Xq26r0NbTuIsN0Lv1Ph1SUznOk0+II/Ybu1pdPs7wW2ff9fNgEsWUJse2INf8KWf+y5DfunQs1fbYlH/I5AV4OZYttruMDWf/4DT3/M6VNtw9Y/9j3GorMU/SQ857c33UuPijkbSJS8NQ8dBX3Q3SGJEcHUtuLhdyjqR+/TdNJVJGQrHu50qSwXH0rGsASKjicOrlDYB13UOtWdSDbDxoNAcR96CWBgcMroAl9Bgc/YPi1DmzCzsRxXSnTf+xnBIJkysohrKHK7SLkasqio2SjgfJkWmHRLCyTG9v59ZfrtR+KwrgKyjSHOeQq9QKxbBiM5szGs+fxSzXyyxYGP4rIx7pVS/fLjGg6XiQGHXp2w9/kUe9EtWbVgScWuyhlXyvXLTzncI8LgDb0aYfYFFHwmJqEKdTb1+WTiHJdL9uuPXy2tW1iEJHYSwfkvoeh7mEFXkRDsBDhfXy7brz9+tQAsgtoJnPPVPoW/+LA4259Hk6zoMc6JP+D4J/9EUf7sS4/hvvc+3LMEJDtGBLfi+Eecoqj6J195DA+5yGELg5N8nO85/v57Vhj9g2uP4Qk/vZdsaC3pMdZz/I0fZKksUd1N33gMz/nx7CWq5E2bL//lF153+yvm6/W8LBCHV33ENZf/4bOvBWgNLOtx13zlEzk75yP5cFivyhIkLA/f9qrrP+4fLq/mb/kuAJ/Z6OFvn8jmfv2eeV2WaDKApDPvp3nvB86P4PMGcz7nxSLEdj07nM0OmrKoJXVrp7QYjorGzDhpjHFgeP/yfTOqsjCQBQZAaIU2NNmfQCHGYb9t38cMV5aBlvUatwEcjXg2m6rGGOMwDPtCy6IsEDIgvcBsaMUEL5tAyVnXdVVBTTMrS6iDqBpCcDjEOydsNsgu9rWvqJS6bsoCdCy6JAA1R73fhJlqzpEKqLt6fs2VgrzsWzuZ0y2CiSmkugLHCQyNzg/gujqGN1PetRMThSpRibljMMu4HAHzQxOtKL3DRMRldZKhwjx6HKaSkSM55xiLcnTNPAqIgCIIJzZQgJxz4tP/pRivvm5OrwvW8ygIWzUgUk51a+YAqQLbDqpxHgqibU6Kw5sI21be/uGX7l6Im66vOhOBeaLKWzPgWRQyMcgCoK99lm2ZUtBERYeIzcmeraHV4anP/5si3GSBPM/mfPCVbg1NxJgo45q8t8ILbRammEjDF/9FAW5aA4fsDTYbKmQKpJQTJVyvJbNcLRlapmgptrnq7vSHO3frwKpV6ZaxqrKTCQA5vfND2f1MR2csV7VQ60RIDe88f68duzWs6LDlahkBPwnLqeWdH3qFHc+h6zoWK2ioMaZpOSzj++9+aaduixqHLktVDTMRmQo44E3X7NK5lCSINIBHVZmsqsjwlF16Y127hgDUGedkOs5DNf+J3TmXEirSGAmvqkzYkMDTdud/HN5cEhVPFmQ64hzOS3zBrryBJpIJkgA3KczMYqz5wd04ixLFpKFGspowYXEOX0t87m68AZUaCxIzeMe0TZGspj+8C2cFnyXXmrOqMnUBVcGevQv/FaMGAlBnnDqZFuAyUXn+9P6vqSOBoCS8gjJ5RTLwg1M7m6NECYRMSlnVMX0RxaX07Km9IatrkFxFvChmO2BmaIIXTOt/0BBJRGKMOHZSnJETpO+f0tks0gTJRGpUdTcwcBW9Pm9Kb/SoRDIxKt6L7QZYUrVT8aOm8wYzibpOayVZztnYGQHew+WzU/mEHCNKQwNZQWRnRDUl3sdTpvK/ro5igaBQJTFjh52j4gP4iWmcEyUhgZCGjGCyS6pqloaXTeN/FPHB5RRxmcxuC1gW0vdP4VydNBAMqZMqYruFac7QP2UK/01NICiRGlUnO4Y4T/Cz/9ve/6aEa2iypKQ4jJ3XbOLz/1y7rbPi8MkCScmmmQKKgxTj87f1fxIjmSAZsgpFUCXEhh/azjmqOopKpAbvTEpgKFITn7Od/0OlxmhiJmfFSgBCMlj+8DbOORfNW1RV1JxQShPgvc/cxn9H6gANJMPUioFXETnzw+N9Yl1HCQQTqTLOSTkUqN7/0eO9MVL7hkZJeFOjnKIg7k/OjfUJVF690+gNFUTKYZmc+r5n9NyLiQG1gBeKmlJP/+Vj3XKd7xadyaKrqTFKaplM3/dj5ZwWHbZcLSMgRcFMNWq4bpxbr9HqYKF+aMLM5UrLgmmIMeyPw0DcW+GEWaLKlMYghDhOP4MVy55ZX1UU1ywGYhqHgbRktaSfJaQ4mHPRwjhJtV47Z1WVaitRiimmcY4N0KhQ6DxOP6MDFhBqSmwQbRx6aYEAjRYJVaefMsYrvkWzuOideXVWJEAZvZ9x1Cj2v4/xza/g/4FiZYrLnx1Ha5M6ZU9ySoHFA5fG+b7nsrkJDi0QfMSbGPmnn1aDJUKTQEvjHL/7Jkb/jQfDIoNZBi2LiNz5Xmzxbg/UXA0+Y+rMigLuMlt9wL17D0QjUVRxVc2WZ22ErgJMrSDOuYNtPeCCB4yYRLQckv3nsfUz6zo1MTixJFaOGX+8vXs+UIwBBgoqcJ4JnrF9WunbhJkVAsfvTeHiPc5YMEhkSilUTPJ0SEgUTLBSyEs59XnbesnBj9zpD2mHdvCGUkaBbzvFBB/9uXfieLEigAP48u289usoslGfDssbtnHTXa0a5pqrRtWV5Gh828fe8DtfNdKVcCfEDJY9zLIvh5FNrIbn3vakUW7+ChGx9QyoaIcaXCFMTIjUb/zYN3zwb+498Kpuy9dEnK0XCuKQNuOxMmCYkocz7zhz2Nrdm3uf6Da+PMdliNpmxOPr7LyYUEo1wXwvfXUotnefvRuPeW26HowVC8Ct52LUeBFKaUJGFZOEyQp7xL03vOjrhG5hwAFQz8WoqXNBMHPRJegrONwD7nVf4Enfh3SLdQaZA05MKurkhIKaSZacqiFKM5jZ4sZv4c9+OWKLldWG5apKSCOVqBOKapglEAI9R/+IOxsooMIywgyocAiFNTOfTQM4oAMc0HYsgFVzpAIcBTb1OQPZOgTbkFl2yhLP0aoyKxGmAposzoK2h+2ggMO7OtZa1cn7TKnNTBRIRAw3NKiAByqoTCi4mRkJhAAEajY0WvlM4Q31CR2awQHaDm1q6lhlym+oqLnkowPLba6zOu4YDUPJouB8RpzjjtIM1CmgeBHsDgMMjGONO1izY3YSVlA4IGoSAAAQQACdASp4ALQAPjEWiUMiISEVDRUkIAMEsoULZCeJVGmQLQv1AfT7k1UvmJdF+dX0feYZzufMX9t3uzf7T9gPdV/afUA6Tj0C/2I9OP2Tv7r/2v3D7AD//8E70l7T/8f4J+Ej2z7aesFib6iNRT5d9wvzP9v+rH5M7yfj/qBexP9Z6M3z3YQAA/Q/7r/0fCa/yfQL63/8j3AP5j/U/+L/a/Yf/SeBF9m/3n7I/AB/Of67/yP77/ev2j+l/+b/9/+k/Mr2U/Sv/i/0XwCfzT+v/8j+7+1p/7vbj+0X/r9zf9av+4bYPDUYEA3/5dxVfoNZsSM66tZX23/87Cvwa7aFgyhboJ4sfmEDGDF4J47QqE+0bcRrA2LJprG1+fbPqLJLClKSCAlNIfr+4RNYYgiOS3Qn3hsOwoh6+feZmHKjwO3Qq4IGwev7NWspf4TCwrN4T46H8tyKGAnYztqwedc2oFSiT/GsGz8k9zupylNUWp2Cdr0KvcOAxx64eooegpyOP9/pfREJKRMtmYEqyDMAHQ4XDuPbI0ctNJ+c2R9Oe/O/5Yyk1+0FaEXVgIl3udNMTGCeyxbDezJriyZbo6WGgn2EHLbKyfUf8uCneyTxsvvL1G9/rbk+i63LgDmwooW2hmQKi9xMmim8QV8mUvXYCMPOnWSFK2Xv7sQDetSoLPwrPBL3+jqWAAD+/+ARoPeNjeb4wpEdoVYK8G5HtOq6pE3pTm4o12o5bMMvdSy8A1DKtjHLcz9LJWUfQgwRWbr83980JD2yZD95IyiGAU4qu2k/L3L4Q53CYJnsMGV9MQqN8O8uRXxxXvLfAleHZWl0DweyUe+D1fm2nW6wDU/mVmaDUdPNkwwRi7rhwThiqmlz5szI+fEB/CBn0TUReTQs48qrZNTG5O39xTn8GZMA0+8cfw9QVWU1t+c4ET+PSIXCYT+HMDdeua5QQjoRMP2L+8HUfesnROFD9aKNjWhis+NjngUSTg3S0ivF+X9Qxfeo/VA7o+G4qW++zpRzlCLZ94N2F24PHetsk0SzR9gsqPua88BsqQk7z2W0X3rl+ughlcw38aJ5f+LYIf+IoePjZW8ZUV3c7H55+XR8RSGwcLx3kyv62iZZD8+X+/jTVEYSvRJkhbiVI+TTWvrorUheV6SxdHkeHfa/p2Nr/DedXcM4QjdKpknMfat4QBSoZYwAIs0fohtqiaxHxOFeX98u+lns9QwBvyUCHQHvMdW67yExI1MRdxQhp7doWKw+3v+ZbYB1l4pmtqYbYV+oqC5PqbscXW+kOkurV73814a5AUX1omUYIVno3nvjf6Z8BiJ9TOv5Vwv89ElAx9NWQz70RUu/K1XpediseUAPjErElAcEDCNZKoNtrvXI8Zs+NqHc+lZq5+85r8G6EUUbif4BFgXoOYfX6VysBZtjdFteS6SwYbkhdJ9N9BvpRagm0ZiBVHz0bKE0qv/4+LXBqH1QNZdnMJbbFMvVlaaEgTX+3dd/XpvCKR743l0pya7T9QejD4g1Z4/ceri/15D1/PpI6TMJcCSGwCdHlzsOrRqSvLx+4m4BeZa9GbTpOKcfjWL/VaU2q3nkd3HBS9f8c92JEYIgQNIH5vpdGIL4mQWgRrp9JnEg9G8hCCAbNXD0qgDrU8IXzk6Q8Tfv4/WJuxejdYTFK/V7qJnVLhd1nkKw1fEuBPxSV0mNkhTtdRmUond7nNoh8Q3BmfBlPJiFBBiQVdm2dfJTfsST1Gqa6EdKBOUqUTbTy7XaXl/tEYCRiYuSg16MbkSA2ZBhE1OTnUeII3dcTP9YK6KoP3l6LEvKNMV1Fg6B8PLPbfssfR54yqyf+xiY5fPzIvGLMNKr477Ee2s6IZHQvn8d5Pdx/Brsc49AodBPH1mjKN+2bA7Tq0ieNxOWC5/3DxtJGtVx0MYE/O4/rRD82YYOhE+y8p5mWwqzYPhsx4ugzkkBqFzGhUN8IKR5VmsyfBNs20qak5R6zpLa+oyWnrn0dFZh6t00xpmgPQlwa5o6gTPnmiWK1bKYy1+4zJSbOLghfcoxXNPv3dHwrtPDpZ4saC0pPVN8sK3wBR5NWfi+XjY4x4qZr0dte0gDvxyMdFOKMCAC68GXe7uyi5gh6/44sucdtdFOYWPfLfKSJlcqUdKWgv5fN9OvD/GUBwYxj4umaa3El6vlGD1HD8fkOh+MgYsqceL1CKJ8FZKXOKnOfX/Lrj2z+znWKtjXibu0inOlVTGT6wrSNPQDp+XwlOF9YqRblvOn0YAK05wqbpMddx3TmtgYKwE80Kt/xBz6VDY/+YYYs6Q41G/2mmhxZ5LzE6Yy6JY+ggQATLM6KhvQ4mppFgJ12/kT/HiFH6gqi3/QGQldkR7aykx33I598V0+5sAtyIdbdLBN1Eg7Rc6A3XfCbh7EY7x/srkpJIxV37s+6bqeUqbsmA9bb2GI1nY6uB6w0xN4he+hhPOk3HYXbvlQwtoiNvBtNuglFjLcyR0vJt9YLbT3hrtdDcQ84IBRTv+dMNdUwKfSGEsEAVI4atlk71V5WziPBEZZroOrRd10B8CzPsPkQHXZEjpz8wYEDNcKMyW4CoIU95Q5uWoUZs5sJ3QBiYEhou11uvm6y560lXwLwU+a7mH7GEgNblVP9GMWuZ9TH47RBZBxhYRMGDIAylhuJ9Tn6n1K36uwlvYS/LyFs13aJWG5yZKAPqNSsXz/AmGg6Zlz3ou9nOzLNBhT8q3Qc4uPdyOf4mFRycuXV6Ge8LXA37l9ExQXSfxgNWnxQkfuk1AVl2Un6uqMmMhZz/3XwZNb3hvyEYG1gydstMxvaKHy0xiyiXy+vHaD+Vn96te0H7xGZ2crAQSuWP0hS/UdyCh2vOJO5Wqf1tsZsWS5ShueShYq0jr4oDX6cV94X2Y4OsPMo2VN4I9Q6UaUtJFocaPUzUDEbjgFC9UX+eeu7bDa/rXrdC6UmEG9QiS6KreyfXqfiLXQDLUxaSrknFJZqhZrSYUyAyOQlGp3kYkfpPH+k7ol/ys4+yo+k/Dc549PvcIg6vl3JLpVcI/QH3jQGR5Evl891ZwEwk6+kEWKfKohsLGrs1dJR1DafukgSqpU62g96jCeyOZyBOivyPkS7vhDFoe0WXhVUuNulXEumwMXv+ost1gnyF3g9eTK1sa/ea9tWABS/f7ULRWP/u2vioLVv7sQLJd2an9Mpui1J3oC9bGZND2m+8fNAf4KXL52cEyJ8fZlqOTnX3dLtp9aDRI5QocWnoOOlg2snkCWKU0FCVdpjXaFyMLD1gJa+tGAXP3Mb/nm/bZ0TSm+PHQ3H5uXp8T6PPX3yMqER8gCsV4Jc0PRKyHVUCecYOLL27B774BLT0KAhtpKk9mHbbsbWOEGv72PtJqPwgCUMA7fftx/PBkboN80zROHgajBqRFu5CUycP5XYjfNRdjSnF+y81ILLwWlsYJvliBdbcn5msegPCp/rAdDWXKh/ggO6IAJ1s7Oh3mnwsOIBaSO2kY8aSSa8djDtk6hNrOx2OMI3GLUbMgX1up0diJHsnN9TYTbtrjqf/S9BmNguRNF9oRPD6Mufi0KKc9zvQV8iz8obioB1p11m+jjfY9ko73HL0A2aoAnooSeXTRLK1i7ZZpVRq8QiA/Ha9bM8WDa1Ivub3GNdAVXhBDMqg9ggqh0y6bJMoOH0NNOzQWrbtUEmIXfiYAnm/OG1PHxR2ivGpPzfk0FJPf+E06c2d2xp6cSfEOVzo6pjAkdWyW2NM4EFIha3ywJr8eAMX3dmW6h5BXPoFPc7hSDjnfRuY4uy5P0BJTNy4crSBbx9XSx/X858aATWSqhnxD+vjofwByYoD4InP9Eny/u+pwMDvCHsgEk2e+Y5RQdOPw/+Cz8/FkcGs84lfn3n3M2lJxz4tRa7ttI14Q6LlNYHv8pOeHFr1mH4Pxgy/uxf2XvGppK5RZYAnyVNlYWDultv8SdJV4Hw3vGp296KpHW9Ea/0Vn9cU0A6VZL/CnxyFI0ge/QXLmUNPANUPe/F6wpHFtiA8wvzUz52QaGH29pYNaNLxANyOIS/B9/+Qbe2qJ6s8mrJ2otIHNbI3lXUo+E4aWif/n5ZRN+d3Gb6U+J5IkOScvvHEbFMu3aO0NPadir2BvKhRbtEbUOJffdsSoUx+sdLM4nMbwGCKJxw175fr5K7+Vs3bIqw3ZMeLrVKf5P3TblPhlK8PvJyrIf5YC7J3wqoh4r9PwSr9xGo33LrieopGEzCUc4hck2gmtMBvtGx9d1QPtHs3uaF31hKTrPs6rpRqIuyYjkwJ/H3WNqPodY5uJNtiZx8cwzcpjicc2ToXLse7AXjf/9GpmZh2F05bDbb4eOTWMT9n/AaT4sgJKndPK6h0poRQBjg80LEJZ86fy7R9QZlLB+iJlQyNO2vLN7VV1gUqfFNu/i8GNHv7lYgJABBTrJX2QNY12rizAEkfV8B45xQTWpHN29fL/n437Uzd7OoEWg/Ba/tyhuCI5JXEmW/9cj8WQ0VKA5HN7y+PL9FwwifVcMIIyEAVz+efx812YYOo/5UuuqOr887MdT/inSCxQpE//YVNjoVZPm7pw1dyl7q8SbLPuq4icu89xyej+sWOfE4AcA+tz4Sk1bxUifTAcJXGJuzqP4oipNrM9nZMkxZqccW9uDb5ezf6c0uKRTWGwBA2gdl8I807OdFGoujjQxVD7jxRM1G5MgLWqk1KAiwn/hu5dvpUueljxZTgje0BSJMaubRbWcvTJnKnpi5cqvSGy0ETOqXSCZ2NfKV6HJAQqkyusLU8MD2cFurbQsnWJlrk2Hji/aVhclaZWOsIUgODiOC/ODhZmk5oXUfo+t0epty/RRrFAJ6OVURrqK5EV4g6GVQtkG4zHQPw4/lUEM9TE2ZfwBH0/lkJjGUF4KL8RQHke92CDm+j2CgnSVCnq3Cy3jYeVusYCcdOHbp8NuxkUzAc11OusxqK3zJ5zfIrlq11OREuU2zmGUr5xnPGgWwLxqEsz0IIRcx7Daf3RNdDI+1Ld2dpnXKTrzTjrejj4+nNg7mjfPi2Y2ujLBLq1ZdaY6EQVzJxjPXtZGaNh3S1Pqb2rwvKPyx9qiWfXCvJYYmMLV4LERhQiAAGqM/G9SrwjOSRwdbMiYz5B2fEhX2MZdqbKoiCSvi1sloaq87De+Et36UPepjSbUqrpts7bzVF5tKfuObpsvWZBaRqwVXT3vIIXLMOJB0ty6IqrFxf9JqK19p46T3fQ7XupdoAXRrUS4IM/sthN1renY+7bb/8mmywON4fLgAzgvFd3AsRvomBfPxM40EIn4nlSrqmdCowaTMROt2A6iknIha+BByUzTa2yiBxcpceUEptj/GjPIRDhVlwJTQtD13qGWiIKH/TWZCGvSEXvEJ4s2/HHCg/BTl+LhALomPG8EQL2j5Rn3wotIZNysYWd6IMgzkA0LZoSNAcZkAQDmBzWIjDMEp+qICgI4WxjLH+HrnZYHxbsnXRZpTogUJkygqeHfX/Bh1nBkGeZiQ2pAk0xCGLE3mLsdFQTBDliFDHo5q79VOI7zuHSpwXQo1ylwfZ5szEEO9fOyIzF8rRWIX0uexT7bfL/WiLHRGZ/H3hrUkdkqCtCWAPQQ/GAPECoKU0TOpko4hSan2xzir0PxYNJMr8XQ446wsh8uzbSlZyYRDRbgDLjXcD3Ko5QWRNN6xE3mF1442Vlx/qI3GPdJwSd3LFFem65jAAXS/IdBs0+S5rfF9TQ6RlKOfIHRQ2CgcPAnP+xsGp3Q3QOWfp10bw8/19HVv38rH7rionv0Oin2Zg94Z/h9i47QMNe39isl8IMx83spQbcZFDZYGnv1E0kTDVOloYDpn+4rnGqgRM6LMgWLZFNr7UFjrn1IWpLiQQRNCNmZyqJOiH5+GoswKiz+O4O418K6W3A8yAgBkR2x4mKV0Dj6qB/Ee0kLNlYIah7QVseqCjSAZZOrbvrqNk+yGB3USCIddbAAkoPkemHyz1+aJWWL9TIPSZCQVUL4OecLn6GtCCuGZpCyd4h5MkCL6HzTDwVrys9PTtUKLI9fcQtQ7Gwy/oaTjM002iQyiB6321N0XYrgNe2zyxWsKcZ82j1rMFkAvVctHSPxdO+E/Kk0ZPyB/HA3/5+YxLAlubs654oXb0Xc8WtBgJIYRgd5AwftuZVSYzdsRkSlMFj6zkqd16zefQccVqR63OKJYvk0HI+frO+Lu4Wm93ttr5i/oMsZ8wxy/smXaxb6eqH2RloMieLMRyhIx/JDN7gqfRqr9GPgW+HglPxfFwAAAAAA"};
var imageFor = (s) => {
  const icon = (s?.rule?.mode === "exact_unique" || (!s?.rule && s?.targetName && !s.aspect)) ? resolveItemIcon({ categoryId: 1943, identity: s.targetName || s.rule.group, cid: s.rule?.cid }, state.classId) : null;
  return icon?.src || slotArtwork[s?.label] || localIcons[String(s?.icon || "").split("/").pop()] || s?.icon || "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/slot-helm.png";
};
var displayName = (s) => s?.targetName || s?.rule?.group || s?.label || "Equipment";
var weapon = (s) => ["weapon", "main", "offhand", "bludgeon", "bludgeoning", "slashing", "dual1", "dual2", "ranged"].includes(s.id);
var toastTimer;
var undoAction;
function toast(msg, undo) {
  undoAction = undo;
  $("#toast").innerHTML = esc(msg) + (undo ? '<button id="undo">Undo</button>' : "");
  $("#toast").classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("#toast").classList.remove("show"), 5e3);
}
var shortName = s => s.aspect || displayName(s);
var itemNumber = (p) => String(p.name || "").match(/#(\d+)\s*$/)?.[1] || null;
var itemLabel = (p) => itemNumber(p) ? "#" + itemNumber(p) : "Item number unavailable";
var cleanItemName = (p) => String(p.name || p.identity || "Equipment").replace(/&#0?39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/\s*#\d+\s*$/, "");
function originalPhotoUrl(p) {
  try {
    const u = new URL(p.image);
    return u.protocol === "https:" && ["assets.mmoexp.com", "b2c-static.p2pah.cn"].includes(u.hostname) && !u.username && !u.password && (!u.port || u.port === "443") ? u.href : "";
  } catch {
    return "";
  }
}
function productArt(p, s) {
  const icon = resolveProductIcon(p), photo = originalPhotoUrl(p);
  return icon ? '<img class="equipment-icon" src="' + icon.src + '" data-original="' + esc(photo) + '" alt="' + esc(cleanItemName(p)) + '" title="' + esc(cleanItemName(p)) + '" width="96" height="96" loading="lazy">' : photo ? '<img class="listing-photo" src="' + esc(photo) + '" alt="Full original photo of ' + esc(cleanItemName(p)) + '" width="96" height="96" loading="lazy"><span class="photo-label">Item photo</span>' : '<span class="missing-art">Photo unavailable</span>';
}
document.addEventListener("error", (e) => {
  const img = e.target;
  if (img instanceof HTMLImageElement && img.hasAttribute("data-review-src")) {
    const panel = img.closest(".review-photo-panel");
    panel.querySelector(".review-photo-scroll").hidden = true;
    panel.querySelector(".review-photo-size").hidden = true;
    panel.querySelector(".review-photo-error").hidden = false;
    return;
  }
  if (!(img instanceof HTMLImageElement) || img.classList.contains("original-image")) return;
  const label = document.createElement("span");
  label.className = "missing-art";
  if (img.dataset.original) {
    img.src = img.dataset.original;
    delete img.dataset.original;
    img.className = "listing-photo";
    img.alt = "Full original item photo";
    return;
  }
  label.textContent = "Photo unavailable";
  img.replaceWith(label);
}, true);
function renderSelectors() {
  $("#classes").innerHTML = config.classes.map(([id, name]) => `<label class="class-choice"><input type="radio" name="class" value="${id}" aria-label="${name}" ${id === state.classId ? "checked" : ""}><img src="https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/${id}.png" alt=""><span>${name}</span></label>`).join("");
  const active = build();
  const choices = [...new Map(config.builds.filter(b => b.classId === state.classId).map(b => [b.guideId,b])).values()];
  $("#buildSelect").innerHTML = ["Endgame","Leveling"].map(category => {
    const options = choices.filter(b => b.category === category).map(b => '<option value="'+esc(b.guideId)+'"'+(b.guideId===active.guideId?' selected':'')+'>'+esc(b.name)+'</option>').join("");
    return options ? '<optgroup label="'+category+'">'+options+'</optgroup>' : '';
  }).join("");
  const variants = config.builds.filter(b => b.guideId === active.guideId);
  $("#variantLabel").hidden = variants.length < 2;
  $("#variantSelect").innerHTML = variants.map(b => '<option value="'+esc(b.id)+'"'+(b.id===active.id?' selected':'')+'>'+esc(b.variant)+'</option>').join("");
  $("#toolbarClassImage").src = "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/" + state.classId + ".png";

}
function showcase(list) {
  const pinned = cart().get(slot().id);
  const limit = group(slot())?.shown || OFFERS_PER_PAGE;
  const visible = list.slice(0, limit);
  if (pinned) return [pinned, ...visible.filter(item=>item.id!==pinned.id)].slice(0,limit);
  return visible;
}
const addedGearIcon = "<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"m4 12 5 5L20 6\"/></svg>";
function offerCard(p, s, i, required, selected) {
  const chosen = selected.get(s.id)?.id === p.id, suggested = chosen && !!selected.get(s.id)?.fit;
  const category = Number(p.categoryId), exact = category === 1943, rare = category === 8775, icon = resolvePanelIcon(p), photo = originalPhotoUrl(p);
  const outside = chosen && !(p.stock > 0 && p.price <= state.budget && (state.minGA === 0 || p.ga !== null && p.ga >= state.minGA) && matchesEquipment(p, activeRule(s)));
  const action = chosen ? "Added to cart" : selected.has(s.id) ? "Replace item" : "Add to cart";
  const quality = exact ? "Unique" : rare ? "Ancestral Rare" : category === 1887 ? "Legendary" : category === 5221 ? "Specific Aspect" : "";
  const affixes = p.affixes || [];
  const fit = suggested ? p.fit || coverage(affixes,filterOptions(s),hasTargetAffix) : null;
  const evidence = fit ? '<details class="bis-evidence"><summary>Affix match details</summary><p>Matched: '+esc(fit.matched.join(', ')||'None')+'</p><p>Missing: '+esc(fit.missing.join(', ')||'None')+'</p></details>' : '';
  return `<article data-stock-id="${esc(p.id)}" class="offer trade-card game-card ${suggested?"bis-pick":""} ${exact ? "exact-item" : "affix-base"} ${rare ? "rare-item" : ""} ${chosen ? "in-cart" : ""}">
 ${fit?'<p class="bis-mark">Recommended · '+esc(fitLabel(fit))+'</p>':""}<div class="game-tooltip"><span class="game-frame" aria-hidden="true"></span><header class="game-item-heading">
 ${icon || photo ? '<button class="game-icon" data-detail="' + esc(p.id) + '" aria-label="View original ' + esc(cleanItemName(p)) + " item image, " + esc(itemLabel(p)) + '" title="View original item"><img src="' + esc(icon?.src || photo) + '"' + (icon && photo ? ' data-original="' + esc(photo) + '"' : "") + ' alt="' + esc(cleanItemName(p)) + '" loading="lazy">' + (icon ? "" : "<span>Item photo</span>") + "</button>" : ""}
 <h4>${esc(cleanItemName(p))}</h4><p class="game-classification">${quality} ${esc(s.label)}</p><div class="game-ga">${gaCount(p.ga)}</div><span class="item-number">${esc(itemLabel(p))}</span></header>
 <div class="game-divider" aria-hidden="true"></div>
 <ul class="game-affixes">${affixes.map((a) => '<li class="' + ((suggested?filterOptions(s):required).some(target=>hasTargetAffix(a,target)) ? "affix-match" : "") + '"><img src="https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/attributebullet-affix.webp" alt="" aria-hidden="true"><span>' + esc(a.display || a.name.replace(/^% /, "")) + "</span></li>").join("") || '<li class="no-affixes">Affix details in original image</li>'}</ul>
 </div>
 ${evidence}<div class="game-listing-meta">${outside ? '<span class="outside-filter">Outside current filters</span>' : ""}</div>
 <div class="stock-row"><small data-stock-label>Checking stock\u2026</small></div><div class="trade-card-buy"><strong class="price">${money(stock.get(p).price ?? p.price)}</strong><div class="card-actions"><button class="game-original" data-detail="${p.id}" aria-label="View original image ${esc(itemLabel(p))}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>Original</button><button class="primary" data-add="${p.id}" data-chosen="${chosen}" ${stock.get(p).state !== "available" || chosen ? "disabled" : ""}>${chosen ? addedGearIcon : "<svg viewBox=\"0 0 24 24\" aria-hidden=\"true\"><path d=\"M2.5 4h3l2.5 11h10l2.5-8H6.4\"/><circle cx=\"9\" cy=\"19\" r=\"1.4\"/><circle cx=\"17\" cy=\"19\" r=\"1.4\"/></svg>"}${action}</button></div></div></article>`;
}
function render() {
  const s = slot(), c = cart(), o = owned(), list = candidates(s, c), completed = c.size + o.size, optionCount = list.length + (c.has(s.id) && !list.some((p) => p.id === c.get(s.id).id) ? 1 : 0);
  $("#completion").textContent = completed + " / " + slots().length + " ready";
  $("#buildTitle").textContent = build().name;
  $("#buildSubtitle").textContent = build().category + " · " + build().variant;
  $("#classImage").src = "https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/" + state.classId + ".png";
  $("#slots").style.setProperty("--class-image", `url('https://mmoexp-d4-build-armory-nov16.workspace-584227.chatgpt.site/assets/${state.classId}.png')`);
  $("#slots").dataset.weapons = slots().filter(weapon).length;

  $("#slots").innerHTML = slots().map((x) => {
    const p = c.get(x.id), suggested = !!p?.fit, isOwned = o.has(x.id), status = suggested ? "Recommended" : p ? "IN CART \xB7 " + money(p.price) : isOwned ? "\u2713 Already owned" : !x.rule ? x.classification?.status === "unmapped_identity" ? "Identity not mapped" : x.classification?.status === "pending_affix_mapping" ? "Affix mapping pending" : x.classification?.status === "native_mythic_not_tradeable" ? "Obtain in game" : x.classification?.status === "runeword_requires_separate_catalog" ? "Runeword target" : x.classification?.mode === "review" ? "Type needs review" : "Guide target" : candidates(x).length ? "From " + money(candidates(x)[0].price) : !compatible() ? "Coming soon" : state.errors.has(x.id) ? "Query unavailable" : state.requests.has(x.id) ? "Checking stock\u2026" : !state.loaded.has(x.id) ? "View stock" : "No live match loaded";
    return `<button class="slot ${weapon(x) ? "weapon-slot" : ""} ${x.id === s.id && !socketShop.active ? "active" : ""} ${p ? "done" : ""} ${isOwned ? "owned" : ""} ${suggested ? "suggested" : ""}" data-slot="${x.id}" aria-label="${esc([x.label,x.aspect || x.targetName].filter(Boolean).join(", "))}${suggested ? ", in cart, recommended: " + esc(cleanItemName(p)) : p ? ", in cart" : isOwned ? ", already owned" : ""}" aria-pressed="${x.id === s.id && !socketShop.active}"><span class="slot-image">${p && (!suggested || resolveProductIcon(p)) ? productArt(p, x) : `<img src="${esc(imageFor(x))}" alt="">`}</span><span class="slot-copy"><small>${x.label}</small><strong title="${esc(p ? cleanItemName(p) : displayName(x))}">${esc(p ? cleanItemName(p) : shortName(x))}</strong><em>${status}</em></span>${isOwned ? '<span class="slot-status">\u2713</span>' : ""}</button>`;
  }).join("");
  $("#slotTitle").textContent = s.label;
  $("#owned").textContent = o.has(s.id) ? "Undo owned status" : "I own this slot";
  $("#target").innerHTML = `<div class="target-art"><img src="${esc(imageFor(s))}" alt=""></div><div><h3>${esc(displayName(s))}</h3>${s.aspect ? '<p class="aspect-target"><small>Recommended aspect</small>'+esc(s.aspect)+'</p>' : ''}</div>`;
  const targetStats = selectedStats(s), options = filterOptions(s);
  renderAffixChoices(s,targetStats,options);
  $("#offersTitle").textContent = o.has(s.id) ? "Already in your inventory" : list.length ? `${list.length} matching items loaded` : "Matching options";
  $(".offer-panel").classList.toggle("expanded", state.expanded);
  $("#products").innerHTML = o.has(s.id) ? `<div class="empty"><h3>This slot is already covered</h3><p>We will skip it when filling the rest of your loadout.</p><button id="unown">Browse upgrades instead</button></div>` : list.length || c.has(s.id) ? showcase(list).map((p, i) => offerCard(p, s, i, targetStats, c)).join("") : `<div class="empty"><h3>${s.rule ? "No live matches loaded" : "Keep this as a build target"}</h3><p>${s.rule ? "Try fewer affixes or a higher budget to see more equipment." : "The guide includes equipment and crafting goals that need a verified catalog mapping. Nothing is substituted automatically."}</p><button id="emptyStats">View target & crafting notes</button></div>`;
  $("#products").classList.toggle("no-offers", !list.length && !c.has(s.id) || o.has(s.id));
  $("#showAll").hidden = true;
  const pending = state.requests.has(s.id);
  $("#loading").hidden = !pending;
  $("#products").setAttribute("aria-busy", String(pending));
  $("#refresh").disabled = pending || !s.rule || !compatible();
  $("#refresh").textContent = pending ? "Searching\u2026" : "Search live stock \u21BB";
  $("#dataStatus").textContent = !compatible() ? "Season 16 · Inventory coming soon" : state.errors.get(s.id) || "Season 16 · Live inventory" + (pending ? " \xB7 Searching\u2026" : "");
  $("#more").hidden = !group(s)?.hasMore && optionCount <= (group(s)?.shown || OFFERS_PER_PAGE) || pending;
  $("#more").textContent = "Load more matches";
  if (!o.has(s.id) && !list.length && !c.has(s.id)) {
    const heading = pending ? "Searching for gear…" : state.errors.has(s.id) ? "Inventory unavailable" : "No matching listings loaded";
    const message = pending ? "Checking current listings." : state.errors.has(s.id) ? "Try Search live stock again." : targetStats.length ? "No loaded listing meets all selected filters. Try clearing a filter." : "No matching Season 16 gear is loaded for this slot.";
    $("#products").innerHTML = '<div class="empty season-empty" role="status"><h3>'+heading+'</h3><p>'+message+'</p></div>';
  }
  renderCart();

  socketShop.render();
  stock.setVisible(socketShop.active || o.has(s.id) ? [] : showcase(list), $("#products"));
  const loadedFilters = group(s)?.filterKey;
  if (!socketShop.active && loadedFilters !== undefined && loadedFilters !== selectedAffixIndices(s).join(",")) void loadSlot(s);
}
function previewGroup(kind, title, entries) {
  if (!entries.length) return '';
  const count = entries.reduce((sum, entry) => sum + entry.quantity, 0);
  const tiles = entries.map(entry => {
    const label = kind === 'gear' ? entry.name : entry.name + ' ×' + entry.quantity;
    const caption = kind === 'gear' ? '' : '<small aria-hidden="true">' + esc(entry.family) + '</small>';
    const quantity = kind === 'gear' ? '' : '<b>×' + entry.quantity + '</b>';
    return '<li data-preview-id="' + esc(entry.id) + '" title="' + esc(label) + '">' +
      '<span class="sr-only">' + esc(label) + '</span><span class="preview-art" aria-hidden="true">' +
      entry.art + quantity + '</span>' + caption + '</li>';
  }).join('');
  const heading = 'preview-' + kind;
  return '<div class="preview-group" data-kind="' + kind + '"><span class="preview-heading" id="' +
    heading + '">' + title + ' <b>' + count + '</b></span><ul aria-labelledby="' + heading + '">' + tiles + '</ul></div>';
}

function renderCart() {
  const items = [...cart().values()];
  const gear = items.map(item => ({
    id: item.id, name: cleanItemName(item), quantity: 1,
    art: productArt(item, slots().find(s => s.id === item.slotId))
  }));
  const sockets = new Map();
  for (const group of socketShop.items()) {
    for (const {product, quantity} of group.parts) {
      const existing = sockets.get(product.id);
      if (existing) {
        existing.quantity += quantity;
      } else {
        sockets.set(product.id, {
          id: product.id, kind: product.kind, family: product.family,
          name: product.kind === 'rune' ? product.family : product.name, quantity,
          art: product.image ? '<img src="' + esc(product.image) + '" alt="" width="32" height="32">' : ''
        });
      }
    }
  }
  const socketItems = [...sockets.values()];
  const quantity = items.length + socketShop.count();
  const total = items.reduce((sum, item) => sum + item.price, 0) + socketShop.total();
  $('#cartCount').textContent = quantity ? quantity + (quantity === 1 ? ' item selected' : ' items selected') : 'Your loadout is waiting';
  const hint = $('#cartHint');
  hint.textContent = owned().size ? owned().size + ' slots already owned' : 'Estimated total · USD';
  hint.hidden = quantity > 0 && !owned().size;
  $('.cart-total > span').textContent = quantity ? 'Est. total · USD' : 'Estimated total';
  $('#total').textContent = money(total);
  $('#cart').disabled = !quantity;
  const preview = $('#cartThumbnails');
  const markup = previewGroup('gear', 'Gear', gear) +
    previewGroup('gem', 'Gems', socketItems.filter(p => p.kind === 'gem')) +
    previewGroup('rune', 'Runes', socketItems.filter(p => p.kind === 'rune')) +
    previewGroup('charm', 'Set Charms', socketItems.filter(p => p.kind === 'charm'));
  if (markup !== previewMarkup) {
    preview.innerHTML = markup;
    previewMarkup = markup;
  }
  preview.closest('.cartbar').classList.toggle('has-preview', !!quantity);
}
let previewMarkup = '';

function activate(id, focus = false) {
  socketShop.showEquipment();
  state.slot = id;
  state.expanded = false;
  render();
  if ((!state.loaded.has(id) || Date.now() - (group(slot())?.checkedAt || 0) > 9e4) && !state.requests.has(id)) loadSlot(slot());
  if (focus && matchMedia("(max-width:800px)").matches) $(".offer-panel").scrollIntoView({ behavior: "smooth", block: "start" });
}
let selectionAttempt = 0;
async function add(button) {
  if (button.disabled) return;
  const s = slot(), id = button.dataset.add;
  const item = candidates(s).find(p => String(p.id) === id);
  if (!item || String(cart().get(s.id)?.id) === id) return;

  const attempt = ++selectionAttempt, context = key(), generation = state.generation;
  const previous = button.innerHTML;
  button.disabled = true;
  button.textContent = 'Checking…';
  button.setAttribute('aria-busy', 'true');
  let live;
  try {
    if (await shoppingStatus()) return;
    live = await stock.check(item, {force:true});
    if (live.state !== 'available') {
      toast(live.state === 'unavailable' ? 'This listing is no longer available.' : 'Stock could not be confirmed. Please check again.');
      return;
    }
    if (attempt !== selectionAttempt || generation !== state.generation || context !== key() || slot().id !== s.id) return;
    const chosen = {...item, price:live.price, slotId:s.id, slotLabel:s.label};
    cart().set(s.id, chosen);
    owned().delete(s.id);
    render();
    const detailButton = $('#dialog[open]')?.querySelector('[data-add="' + id + '"]');
    if (detailButton) {
      detailButton.disabled = true;
      detailButton.dataset.added = 'true';
      detailButton.innerHTML = addedGearIcon + 'Added to cart';
      detailButton.closest('aside').querySelector('.price').textContent = money(live.price);
    }
    const receipt = detailButton ? $('#detailReceipt') : $('#gearReceipt');
    if (receipt) receipt.textContent = cleanItemName(item) + ' added to cart.';
  } finally {
    button.removeAttribute('aria-busy');
    if (button.isConnected && button.textContent === 'Checking…') {
      button.innerHTML = previous;
      button.disabled = live && live.state !== 'available' || button.dataset.added === 'true';
    }
  }
}

function open(title, html) {
  $("#dialog").classList.remove("item-dialog", "image-zoomed");
  $("#dialogTitle").textContent = title;
  $("#dialogBody").innerHTML = '<p id="dialogShopStatus" role="status"></p>'+html;
  $("#dialogShopStatus").textContent=message.textContent;
  if (!$("#dialog").open) $("#dialog").showModal();
}
function detail(id) {
  const s = slot(), p = [...group(s)?.items || [], ...cart().values()].find((p2) => String(p2.id) === String(id));
  if (!p) return;
  const chosen = cart().get(s.id)?.id === p.id;
  open("Original item \xB7 " + itemLabel(p), `<div class="detail-grid"><div class="original-stage">${p.image ? `<button class="original-zoom" data-zoom aria-label="Enlarge original item image" aria-pressed="false"><img class="original-image" src="${esc(p.image)}" alt="Original ${esc(p.identity)} equipment screenshot"><span>Click to zoom</span></button>` : "<p>Original image unavailable.</p>"}</div><aside><h2>${esc(cleanItemName(p))}</h2><span class="ga">${gaCount(p.ga)}</span><p class="detail-note">Specific Greater Affix rolls must be checked in the original image.</p><ul>${p.affixes.map((a) => `<li>${esc(a.display || a.name.replace(/^% /, ""))}</li>`).join("")}</ul><strong class="price">${money(p.price)}</strong><button class="primary" data-add="${p.id}" data-added="${chosen}" ${chosen ? "disabled" : ""}>${chosen ? addedGearIcon + "Added to cart" : cart().has(s.id) ? "Replace this slot" : "Add to cart"}</button><span id="detailReceipt" class="sr-only" role="status"></span></aside></div>`);
  $("#dialog").classList.add("item-dialog");
}
function stats(all=false) {
  const sections=(all?slots():[slot()]).map(s=>{
    const affixes=s.guideStats.map((name,i)=>'<li>'+(s.guideAffixes[i]?.isGreaterAffix?gaTarget()+' ':'')+esc(name)+'</li>').join('');
    const notes=s.processing.map(p=>'<small><strong>'+esc(p.kind)+'</strong> · '+esc(p.name)+'</small>').join('');
    return '<section class="stats-card"><h3>'+esc(s.label)+' · '+esc(s.targetName)+'</h3>'+(s.aspect?'<p><strong>Recommended aspect</strong> · '+esc(s.aspect)+'</p>':'')+(affixes?'<ul>'+affixes+'</ul>':'')+(notes?'<div class="processing">'+notes+'</div>':'')+'</section>';
  }).join('');
  open(all?'Build targets & crafting notes':slot().label+' · Build requirements','<p>'+esc(build().name)+' · '+esc(build().variant)+' · Season 16</p><div class="stats-grid">'+sections+'</div>');
}
async function goToStore() {
  if (!compatible() && !socketShop.count()) return;
  const lines = checkoutLines([...cart().values()], socketShop.items()).sort((a, b) => Number(b.kind === "gear") - Number(a.kind === "gear") || a.id.localeCompare(b.id));
  if (!lines.length || await shoppingStatus()) return;
  $("#dialog").close();
  await cartPopup.run(lines);
}
function updateStockButton(item, result) {
  if (result.state === "unavailable") {
    let removed = false;
    for (const group of state.groups) {
      const remaining = group.items.filter(candidate => candidate.id !== item.id);
      if (remaining.length === group.items.length) continue;
      group.items = remaining;
      group.total = remaining.length;
      removed = true;
    }
    for (const selection of [cart()]) {
      if (!selection) continue;
      for (const [slotId, selected] of selection) {
        if (selected.id === item.id) { selection.delete(slotId); removed = true; }
      }
    }
    if (removed) {
      recordArmoryEvent("removed");
      queueMicrotask(render);
    }
  }
  const card = $("#products").querySelector('[data-stock-id="' + item.id + '"]');
  const button = card?.querySelector("[data-add]");
  if (button) button.disabled = button.dataset.chosen === "true" || result.state !== "available";
  if (result.state === "available" && card) card.querySelector(".trade-card-buy .price").textContent = money(result.price);
}
function reviewEquipmentRow(p) {
  const label = esc(itemLabel(p)), name = esc(cleanItemName(p));
  const photo = originalPhotoUrl(p), panelId = "review-photo-" + esc(p.slotId);
  const art = productArt(p, slots().find(s => s.id === p.slotId));
  const reference = `<div class="review-photo-reference">${art}<span><strong>${name}</strong><small>${esc(p.slotLabel)} · ${p.ga === null ? "GA unverified" : p.ga + " GA"} · ${label}</small>${photo ? "" : "<small>Original image unavailable</small>"}</span></div>`;
  const photoButton = photo ? `<button type="button" class="review-photo-trigger" aria-expanded="false" aria-controls="${panelId}">View original</button>` : "";
  const panel = photo ? `<div id="${panelId}" class="review-photo-panel" hidden>
    <div class="review-photo-scroll"><button type="button" class="review-photo-zoom" aria-pressed="false" aria-label="Enlarge original image ${label}">
      <img data-review-src="${esc(photo)}" alt="Original listing image for ${name}, ${label}">
    </button></div>
    <button type="button" class="review-photo-size" aria-pressed="false">Enlarge image</button>
    <p class="review-photo-error" role="status" hidden>Original image unavailable.</p>
  </div>` : "";
  return `<div class="review-equipment"><div class="review-row">${reference}<span class="review-price">${money(p.price)}</span><div class="review-item-actions"><button type="button" data-remove="${esc(p.slotId)}">Remove</button>${photoButton}</div></div>${panel}</div>`;
}

function handleReviewPhoto(event) {
  const trigger = event.target.closest(".review-photo-trigger");
  if (trigger) {
    const panel = document.getElementById(trigger.getAttribute("aria-controls"));
    const opening = panel.hidden;
    panel.hidden = !opening;
    trigger.setAttribute("aria-expanded", String(opening));
    trigger.textContent = opening ? "Hide original" : "View original";
    const image = panel.querySelector("img");
    if (opening && !image.hasAttribute("src")) image.src = image.dataset.reviewSrc;
    return;
  }
  const control = event.target.closest(".review-photo-zoom,.review-photo-size");
  if (!control) return;
  const panel = control.closest(".review-photo-panel"), image = panel.querySelector("img");
  if (!image.naturalWidth) return;
  const enlarged = panel.classList.toggle("enlarged");
  const label = enlarged ? "Fit full image" : "Enlarge image";
  image.style.width = enlarged ? Math.ceil(image.naturalWidth * 1.5) + "px" : "";
  const zoom = panel.querySelector(".review-photo-zoom"), size = panel.querySelector(".review-photo-size");
  zoom.setAttribute("aria-pressed", String(enlarged));
  zoom.setAttribute("aria-label", label + ": " + image.alt);
  size.setAttribute("aria-pressed", String(enlarged));
  size.textContent = label;
}
$("#dialogBody").addEventListener("click", handleReviewPhoto);
function review() {
  if (cartPopup.active) { cartPopup.reopen(); return; }
  const items = [...cart().values()];
  const extras = socketShop.items();
  const disabled = items.length || extras.length ? "" : "disabled";
  open("Review your items", `<p>${esc(build().name)} \xB7 ${esc($("#realm").selectedOptions[0].textContent)}</p>
    ${items.map(reviewEquipmentRow).join("")}
    ${socketShop.reviewRows()}
    <div class="dialog-actions"><strong>Estimated ${money(items.reduce((n, p) => n + p.price, 0) + socketShop.total())}</strong>
    <button id="export" ${disabled}>Download item list</button>
    <button id="storeCheckout" class="primary" ${disabled}>Checkout</button></div>
    <p id="storeStatus" role="status"></p>`);
  $("#storeCheckout").onclick = (event) => goToStore(event.currentTarget);
}

function toggleOwned() {
  const s = slot(), c = cart(), o = owned(), old = c.get(s.id), was = o.has(s.id), context2 = key();
  if (was) o.delete(s.id);
  else {
    o.add(s.id);
    c.delete(s.id);
  }
  render();
  toast(was ? "Slot reopened for shopping" : s.label + " marked as already owned", () => {
    was ? o.add(s.id) : o.delete(s.id);
    if (old) c.set(s.id, old);
    if (key() === context2) render();
  });
}
function compatible() {
  return state.realm === "15943" && Number(build().source.season) === 16;
}
function cancelQueries() {
  for (const r of state.requests.values()) r.controller.abort();
  state.requests.clear();
  state.generation++;
}
async function loadSlot(s, more = false) {
  if (!s.rule || !compatible() || Date.now() < seasonOpensAt) return;
  state.requests.get(s.id)?.controller.abort();
  let complete;
  const controller = new AbortController(), generation = state.generation, request = { controller, done: new Promise((resolve) => {
    complete = resolve;
  }) };
  state.requests.set(s.id, request);
  const g = group(s), required = selectedStats(s);
  g.filterKey = selectedAffixIndices(s).join(",");
  if (!more) {
    g.items = [];
    g.total = 0;
    g.page = 0;
    g.shown = OFFERS_PER_PAGE;
    g.hasMore = false;
    state.loaded.delete(s.id);
  }
  state.errors.delete(s.id);
  render();
  const kept = new Map(g.items.map((item) => [String(item.id), item]));
  let cursor = more ? g.next : { page: 1, grade: state.mode === "ga" ? 4 : null };
  const target = more ? (g.shown || OFFERS_PER_PAGE) + OFFERS_PER_PAGE : OFFERS_PER_PAGE;
  try {
    for (let batch = 0; batch < 5 && kept.size < target && cursor; batch++) {
      const data = await currentPage({
        rule: s.rule,
        required,
        budget: state.budget,
        minGA: state.minGA,
        mode: state.mode,
        ...cursor,
        identityTags,
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(12e3)])
      });
      if (generation !== state.generation || state.requests.get(s.id) !== request) return;
      recordArmoryEvent("page");
      stock.recordLivePage(data.items, data.checkedAt);
      for (const item of data.items) kept.set(item.id, item);
      cursor = data.next;
      g.items = [...kept.values()];
      g.total = kept.size;
      g.next = cursor;
      g.hasMore = !!cursor;
      g.checkedAt = data.checkedAt;
    }
    state.loaded.add(s.id);
    if (more && s.id === state.slot) {
      g.shown = (g.shown || OFFERS_PER_PAGE) + OFFERS_PER_PAGE;
      state.expanded = true;
    }
  } catch (e) {
    if (generation === state.generation && state.requests.get(s.id) === request && !controller.signal.aborted) {
      state.errors.set(s.id, "Live inventory unavailable \xB7 Retry search");
      recordArmoryEvent("error");
    }
  } finally {
    complete();
    if (generation === state.generation && state.requests.get(s.id) === request) {
      state.requests.delete(s.id);
      render();
    }
  }
}
let recommendationRun;
const MIN_PROGRESS_MS = 2000;
const paintFrame=()=>new Promise(resolve=>setTimeout(resolve,0));
function waitForProgress(deadline, signal) {
  const remaining = Math.ceil(deadline - performance.now());
  if (remaining <= 0 || signal.aborted) return;
  return new Promise(resolve => {
    function finish() {
      clearTimeout(timer);
      signal.removeEventListener('abort', finish);
      resolve();
    }
    const timer = setTimeout(finish, remaining);
    signal.addEventListener('abort', finish, {once: true});
  });
}
// Two slots, each reading at most two pages at once. Keep results in input order.
async function inPairs(items, visit) {
  let next = 0;
  let failed = false;
  const results = new Array(items.length);
  async function worker() {
    while (!failed && next < items.length) {
      const index = next++;
      try { results[index] = await visit(items[index], index); }
      catch (error) { failed = true; throw error; }
    }
  }
  const workers = await Promise.allSettled([worker(), worker()]);
  const failure = workers.find(result => result.status === 'rejected');
  if (failure) throw failure.reason;
  return results;
}

async function readSearchPages(form, signal, report) {
  async function readPage(page) {
    signal.throwIfAborted();
    const body = new URLSearchParams(form);
    body.set('page', String(page));
    const response = await fetch('/ajax/goods', {
      method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: {'X-Requested-With': 'XMLHttpRequest'}, body,
      signal: AbortSignal.any([signal, AbortSignal.timeout(15000)])
    });
    if (!response.ok) throw Error('Store lookup failed');
    const index = (await response.json())?.goods?.index;
    const size = Number(index?.perpage), total = Number(index?.total);
    if (!Array.isArray(index?.list) || index.total == null || !Number.isSafeInteger(size) ||
        size < 1 || !Number.isSafeInteger(total) || total < 0 ||
        index.list.length !== Math.min(size, Math.max(0, total - (page - 1) * size))) {
      throw Error('Incomplete store response');
    }
    return {rows: index.list.filter(isCurrentSeasonListing), pages: Math.max(1, Math.ceil(total / size))};
  }
  const first = await readPage(1);
  const total = first.pages;
  let done = 1;
  report(done, total);
  const rest = await inPairs(Array.from({length: total - 1}, (_, i) => i + 2), async page => {
    const result = await readPage(page);
    if (result.pages !== total) throw Error('Inventory changed during search');
    report(++done, total);
    return result.rows;
  });
  return first.rows.concat(...rest);
}

// Share in-flight page reads and their progress between interchangeable slots.
async function recommendationRows(rule, cache, notify, signal, countPage) {
  const unique = rule.mode === 'exact_unique';
  const spellings = unique ? [rule.identityName, ...[...ocrUniques]
    .filter(([, name]) => canonicalUniqueName(name) === canonicalUniqueName(rule.identityName))
    .map(([variant]) => variant)] : [];
  const keywords = unique ? [...new Set(spellings.map(name => normalizeItemName(name)
    .split(' ').sort((a, b) => b.length - a.length)[0]))] : [''];
  const rows = new Map();
  for (const keyword of keywords) {
    signal.throwIfAborted();
    const form = searchForm(rule, [], 1, null);
    form.set('tid', '');
    form.set('keyword', keyword);
    form.set('perpage', '100');
    const key = form.toString();
    let entry = cache.get(key);
    if (!entry) {
      entry = {listeners: new Set(), done: 0, total: 0};
      cache.set(key, entry);
      entry.ready = readSearchPages(form, signal, (done, total) => {
        entry.done = done;
        entry.total = total;
        countPage();
        for (const listener of entry.listeners) listener(done, total);
      }).catch(error => { cache.delete(key); throw error; });
    }
    entry.listeners.add(notify);
    try {
      if (entry.done) notify(entry.done, entry.total);
      for (const row of await entry.ready) rows.set(String(row.id), row);
    } finally { entry.listeners.delete(notify); }
  }
  return [...rows.values()];
}

function fitLabel(fit) {
  const parts=[];
  if(fit.total)parts.push(fit.regular+'/'+fit.total+' guide affixes');
  if(fit.extraTotal)parts.push(fit.extra+'/'+fit.extraTotal+' Horadric');
  return parts.join(' · ') || 'Exact unique';
}
async function recommend() {
  if(recommendationRun)return;
  if(!compatible()){toast('Equipment is available for Season 16 Softcore.');return;}
  const modal=$('#matchProgress'),bar=$('#matchTotal'),status=$('#matchStatus'), container=$('#slotProgress');
  const tasks=slots(), fixed=new Map(cart()), controller=new AbortController(), generation=state.generation;
  const socketSteps=[{id:'gems',label:'Gems'}, {id:'runes',label:'Runes'}];
  if(socketData.builds[state.buildId]?.charmSets?.length)socketSteps.push({id:'charms',label:'Set Charms'});
  const steps=[...tasks,...socketSteps];
  ++selectionAttempt;
  const run={controller};recommendationRun=run;
  const progress=new Map();
  container.replaceChildren();
  for(const s of steps){
    const row=document.createElement('li'),label=document.createElement('strong'),phase=document.createElement('span'),meter=document.createElement('progress');
    label.textContent=s.label;phase.textContent='Waiting';meter.max=100;meter.value=0;meter.setAttribute('aria-label',s.label);
    row.append(label,phase,meter);container.append(row);progress.set(s.id,{row,phase,meter});
  }
  let completed=0;
  function update(s,phase,ratio,done=false){
    const item=progress.get(s.id);
    item.phase.textContent=phase;
    if(ratio===null)item.meter.removeAttribute('value');else item.meter.value=ratio;
    item.row.dataset.state=done?'done':'working';
    if(done){bar.value=++completed;status.textContent=completed+' of '+steps.length+' checked';}
  }
  function finishStep(step, reason) {
    if (!modal.open || generation !== state.generation) controller.abort();
    controller.signal.throwIfAborted();
    update(step,reason,100,true);
  }
  bar.max=steps.length;bar.value=0;status.textContent='0 of '+steps.length+' checked';
  $('#recommend').disabled=true;modal.showModal();
  const startedAt=performance.now();
  const flavor=$('#matchFlavor'), pageCount=$('#matchPages');
  const lines=[
    'The forge is hot in Kyovashad.',
    'The blacksmith has a stash tab just for axes.',
    'A spare ring never hurt a Wanderer.',
    'Somewhere in Sanctuary, a Treasure Goblin is counting its gold.'
  ];
  let line=0, pagesRead=0;
  flavor.textContent=lines[0];
  pageCount.textContent='';
  const tipTimer=setInterval(()=>{
    if(!matchMedia('(prefers-reduced-motion: reduce)').matches && !document.hidden && modal.open)
      flavor.textContent=lines[++line % lines.length];
  },5500);
  function countPage(){
    if(controller.signal.aborted || !modal.open)return;
    pagesRead++;
    pageCount.textContent=pagesRead+(pagesRead===1?' page read':' pages read');
  }
  const stop=()=>controller.abort();
  modal.addEventListener('close',stop,{once:true});
  modal.addEventListener('cancel',stop,{once:true});
  const listingsBySearch=new Map();
  const fixedItems=[...fixed.values()];
  const fixedIds=new Set(fixedItems.map(p=>p.id)), fixedIdentities=new Set(fixedItems.map(p=>p.identity));
  let gearFailures=0;
  try {
    if(await shoppingStatus())return;
    await refreshSeasonListings();
    const choices=await inPairs(tasks,async s=>{
      controller.signal.throwIfAborted();
      if(generation!==state.generation){controller.abort();controller.signal.throwIfAborted();}
      let list=[], reason=fixed.has(s.id)?'Already selected':owned().has(s.id)?'Already owned':!s.rule?'No tradable guide item':'';
      if(!reason){
        try{
          const required=selectedStats(s), targets=filterOptions(s);
          update(s,'Reading listings',null);
          const rows=await recommendationRows(s.rule,listingsBySearch,(part,total)=>update(s,'Reading listings '+part+'/'+total,Math.round(30*part/total)),controller.signal,countPage);
          const mapped=new Map();
          const identityRule={...s.rule,required:[]};
          let lastPaint=performance.now();
          for(let i=0;i<rows.length;i++){
            if(i%80===0 && performance.now()-lastPaint>16){controller.signal.throwIfAborted();update(s,'Comparing '+i+' / '+rows.length,30+Math.round(65*i/rows.length));await paintFrame();lastPaint=performance.now();}
            const item=currentEquipment(rows[i],s.rule,[],state.budget,state.minGA,identityTags);
            if(!item || !matchesEquipment(item,identityRule) || fixedIds.has(item.id) || s.rule.mode==='exact_unique' && fixedIdentities.has(item.identity))continue;
            const fit=coverage(item.affixes,targets,hasTargetAffix);
            fit.selected=required.length?coverage(item.affixes,required,hasTargetAffix).matched.length:0;
            if(!fit.regular&&!fit.extra && (targets.length || s.rule.mode!=='exact_unique'))continue;
            mapped.set(item.id,{...item,fit,slotId:s.id,slotLabel:s.label,uniqueName:s.rule.mode==='exact_unique'?item.identity:null});
          }
          list=[...mapped.values()].sort((a,b)=>comparePicks(a,b,state.mode));
          reason=list.length?'Compared '+rows.length+' listings':'No verified match';
        }catch(error){if(controller.signal.aborted)throw error;gearFailures++;reason='Inventory unavailable';}
      }
      finishStep(s,reason);
      return list;
    });
    const sockets=[];
    let unavailable=0;
    for(const step of socketSteps) {
      update(step,'Checking listings',null);
      const result=await socketShop.prepareRecommendedSockets(step.id,controller.signal);
      sockets.push(...result.groups);
      unavailable+=result.unavailable;
      finishStep(step,result.unavailable ? result.unavailable+' unavailable' : 'Checked');
    }
    controller.signal.throwIfAborted();
    await waitForProgress(startedAt + MIN_PROGRESS_MS,controller.signal);
    controller.signal.throwIfAborted();
    if(!modal.open || generation!==state.generation)return;
    const picks=allocate(choices), selected=cart();
    let gearAdded=0;
    tasks.forEach((s,i)=>{
      const item=picks[i];
      if(item && !selected.has(s.id) && !owned().has(s.id)){
        stock.recordLivePage([item],Date.now());
        selected.set(s.id,item);
        state.filters.set(key()+':'+s.id,item.fit.matchedIndices);
        gearAdded++;
      }
    });
    const socketAdded=socketShop.addMissingSockets(sockets);
    const added=[];
    if(gearAdded)added.push(gearAdded+(gearAdded===1?' gear item':' gear items'));
    if(socketAdded)added.push(socketAdded+(socketAdded===1?' build accessory':' build accessories'));
    const notice=added.length ? 'Added '+added.join(' and ')+' to cart.' : 'No new items to add.';
    render();
    toast(notice+(gearFailures?' Some gear could not be checked. Try again.':'')+(unavailable?' Some recommended accessories were unavailable.':''));
  }catch(error){if(!controller.signal.aborted)toast('Could not finish the search. Please retry.');}
  finally{
    clearInterval(tipTimer);
    modal.removeEventListener('cancel',stop);
    modal.removeEventListener('close',stop);if(modal.open)modal.close();
    recommendationRun=null;$('#recommend').disabled=false;
  }
}

async function refresh(more = false) {
  const g = group(slot());
  if (more && g && (!g.hasMore || (g.shown || OFFERS_PER_PAGE) + OFFERS_PER_PAGE <= candidates(slot()).length)) {
    g.shown = (g.shown || OFFERS_PER_PAGE) + OFFERS_PER_PAGE;
    state.expanded = true;
    render();
    return;
  }
  return loadSlot(slot(), more);
}
function refreshReturningSlot() {
  if (document.hidden || socketShop.active || !compatible() || state.requests.has(slot().id)) return;
  const g = group(slot());
  if ((!g?.checkedAt && Date.now() >= seasonOpensAt) || (g?.checkedAt && Date.now() - g.checkedAt >= 9e4)) void loadSlot(slot());
}
document.addEventListener("visibilitychange", refreshReturningSlot);
window.addEventListener("pageshow", refreshReturningSlot);
function resetResults() {
  cancelQueries();
  state.expanded = false;
  state.loaded.clear();
  state.errors.clear();
  state.groups = slots().map((s) => ({ slotId: s.id, name: s.rule?.group, items: [], total: 0, hasMore: false }));
  render();
  void loadSlot(slot());
}
function context() {
  socketShop.showEquipment();
  state.slot = (slots().find((s) => s.rule) || slots()[0]).id;
  renderSelectors();
  resetResults();
}
$("#changeClass").onclick = () => {
  $("#classes input:checked").focus();
};
$("#classes").onchange = (e) => {
  state.classId = e.target.value;
  state.buildId = config.builds.find((b) => b.classId === state.classId).id;
  $("#classes").hidden = false;
  context();
};
$("#buildSelect").onchange = (e) => {
  state.buildId = config.builds.find(b=>b.guideId===e.target.value).id;
  context();
};
$("#variantSelect").onchange = e => {
  state.buildId=e.target.value;
  context();
};
$("#realm").onchange = (e) => {
  state.realm = e.target.value;
  context();
  toast("Separate cart opened for this realm.");
};
$("#budget").onchange = (e) => {
  state.budget = Number(e.target.value);
  resetResults();
};
$("#minGA").onchange = (e) => {
  state.minGA = Number(e.target.value);
  resetResults();
};
$("#mode").onchange = (e) => {
  state.mode = e.target.value;
  resetResults();
};
$("#slots").onclick = (e) => {
  const b = e.target.closest("[data-slot]");
  if (b) activate(b.dataset.slot, true);
};
$("#recommend").onclick = recommend;
$("#cart").onclick = review;
$("#refresh").onclick = () => refresh();
$("#more").onclick = () => refresh(true);
$("#owned").onclick = toggleOwned;
$("#requirements").onclick = () => stats(true);

$("#showAll").onclick = () => {
  state.expanded = !state.expanded;
  render();
};
$("#close").onclick = () => $("#dialog").close();
document.addEventListener("click", (e) => {
  const zoom = e.target.closest("[data-zoom]");
  if (zoom) {
    const expanded = $("#dialog").classList.toggle("image-zoomed");
    zoom.setAttribute("aria-pressed", String(expanded));
    zoom.setAttribute("aria-label", expanded ? "Fit original item image" : "Enlarge original item image");
    zoom.querySelector("span").textContent = expanded ? "Click to fit" : "Click to zoom";
    return;
  }
  const a = e.target.closest("[data-add]"), d = e.target.closest("[data-detail]"), r = e.target.closest("[data-remove]");
  if (a) add(a);
  if (d) detail(d.dataset.detail);
  if (r) {
    cart().delete(r.dataset.remove);
    render();
    review();
  }
  if (["slotStats", "emptyStats"].includes(e.target.id)) stats();
  if (e.target.id === "unown") toggleOwned();
  if (e.target.id === "undo" && undoAction) {
    undoAction();
    undoAction = null;
    $("#toast").classList.remove("show");
  }

  if (e.target.id === "export") {
    const data = { build: build().name, season: 16, realm: state.realm, sampleOnly: true, socketItems: socketShop.exportItems(), items: [...cart().values()].map((p) => ({ itemNumber: itemNumber(p) ? "#" + itemNumber(p) : null, name: cleanItemName(p), slot: p.slotLabel, price: p.price })) };
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
    const a2 = document.createElement("a");
    a2.href = url;
    a2.download = "d4-loadout.json";
    a2.click();
    URL.revokeObjectURL(url);
  }
});

$("#rules").onchange = (e) => {
  if (e.target.name !== "affix") return;
  const focused = e.target.value;
  state.filters.set(key() + ":" + slot().id, [...$("#rules").querySelectorAll("input:checked")].map((x) => Number(x.value)));
  state.expanded = false;
  if (slot().rule && compatible() && Date.now() >= seasonOpensAt) void loadSlot(slot());
  else render();
  $('#rules input[value="' + focused + '"]')?.focus({preventScroll:true});
};
var socketShop = createSocketShop({ data: socketData, getContext: () => ({ build: build(), realm: state.realm, key: key() }), onChange: () => {
  renderCart();
  if ($("#dialog").open && $("#dialogTitle").textContent === "Review your items") review();
}, onViewChange: render, toast, money });
// Anonymous counters for the RPG console. Batch without cookies or persistent identifiers.
const armoryCounters = new Map();
let counterTimer = 0;
function recordArmoryEvent(event) {
  armoryCounters.set(event, Math.min(999, (armoryCounters.get(event) || 0) + 1));
  if (!counterTimer) counterTimer = setTimeout(flushArmoryEvents, 15000);
}
function flushArmoryEvents() {
  clearTimeout(counterTimer);
  counterTimer = 0;
  if (!armoryCounters.size || location.origin !== "https://www.mmoexp.com") return;
  const query = new URLSearchParams({ armory: "1" });
  for (const [event, count] of armoryCounters) query.set(event, String(count));
  armoryCounters.clear();
  void fetch("/events/d4-build-shop.css?" + query, {method:"HEAD", credentials:"omit", cache:"no-store", referrerPolicy:"no-referrer", keepalive:true}).catch(() => {});
}
window.addEventListener("pagehide", flushArmoryEvents);
document.addEventListener("visibilitychange", () => { if (document.hidden) flushArmoryEvents(); });
document.addEventListener("click", event => {
  const control = event.target.closest?.("[data-slot],[data-detail],[data-add],#recommend,#storeCheckout");
  if (!event.isTrusted || !control || control.disabled) return;
  const key = control.hasAttribute("data-slot") ? "slot" : control.hasAttribute("data-detail") ? "detail" : control.hasAttribute("data-add") ? "select" : control.id === "recommend" ? "recommend" : "checkout";
  recordArmoryEvent(key);
}, true);
let recentActivity = Date.now();
let lastVisibleRefresh = 0;
for (const name of ["pointerdown","keydown","scroll"]) {
  document.addEventListener(name, () => { recentActivity = Date.now(); }, {passive:true, capture:true});
}
setInterval(() => {
  const now = Date.now();
  if (now - recentActivity > 90000 || now - lastVisibleRefresh < 90000 || document.hidden || document.querySelector("#dialog").open || state.expanded || socketShop.active) return;
  lastVisibleRefresh = now;
  refreshReturningSlot();
}, 30000);
context();

const contactDialog = document.querySelector("#contactDialog");
const contactContent = {
  feedback: ["Report a bug or share feedback", "Please email us with the build, item or issue you’d like us to review."],
  supplier: ["Apply to become a supplier", "Please email us to apply as a supplier."]
};
for (const button of document.querySelectorAll("[data-contact]")) {
  button.addEventListener("click", () => {
    const [title, message] = contactContent[button.dataset.contact];
    document.querySelector("#contactTitle").textContent = title;
    document.querySelector("#contactMessage").textContent = message;
    contactDialog.showModal();
  });
}
