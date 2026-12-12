"""SBC 上架核对、MMOEXP 在售价巡检。只读取 Admin，按期次隔离基线。"""
from __future__ import annotations

import json
from collections import defaultdict
from decimal import Decimal

from fnmatch import fnmatchcase
import sbc_models as models
import workbook
from sbc_db import BEIJING, _int, parse_time
from uploader import normalize_title

AREAS = {21587: "PS", 21585: "Xbox", 21589: "PC"}


def prices(goods, item, key, previous, current, now):
    result = []
    for aid, platform in AREAS.items():
        found = [r for r in goods if r.live and r.aid == aid]
        coins = _int(item.get("pc_price" if platform == "PC" else "ps_price"))
        price = found[0].price if len(found) == 1 else None
        issues = []
        if not found:
            issues.append("缺在售行")
        elif len(found) > 1:
            issues.append("在售行重复")
        elif price is None or not price.is_finite() or price <= 0:
            issues.append("售价无效")
        if not coins or coins < 0:
            issues.append("缺挑战成本")
        elif not issues:
            rate = found[0].rate
            if not rate or not rate.is_finite() or rate <= 0:
                issues.append("缺金币参考价")
            elif price < rate * coins:
                issues.append("低于金币折算价")
            slot = f"{key}:{aid}"
            old = previous.get(slot, {})
            same = Decimal(old["price"]) == price if old else False
            anchor = old if same else {"price": str(price), "coins": coins, "at": now}
            if anchor["coins"] != coins and now - anchor["at"] >= 4 * 3600:
                issues.append("成本变化，售价至少 4h 未变")
            current[slot] = anchor
        alert = any(issue not in ("缺挑战成本", "缺金币参考价") for issue in issues)
        result.append({"alert": alert, "platform": platform, "coins": coins, "price": str(price) if price is not None else None,
                       "issue": "、".join(issues)})
    return result


def overview(client, catalog, all_models, goods, settings, path, *, record=False):
    previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    current = {}
    live = defaultdict(list)
    for g in goods:
        if g.live and g.site_id == 266:
            live[g.model_id].append(g)
    combo_issues = set()
    for m in all_models:
        if models.is_combo(m) and str(m.get("status")) == "1":
            rows = live.get(int(m["id"]), [])
            if len(rows) == 3 and {r.aid for r in rows} == set(AREAS):
                try:
                    detail = m if isinstance(m.get("more"), dict) else models.read_model(client, int(m["id"]))
                    combo_issues.add(models.expiry_key(detail)[0])
                except ValueError:
                    continue
    stopped_ps = {g.model_id for g in goods if g.site_id == 266 and g.aid == 21587
                  and not g.live and g.price and g.price.is_finite() and 0 < g.price < 1}
    index = {int(m["id"]): m for m in all_models if not models.is_combo(m)}
    candidates = []
    for sid, item in catalog.items.items():
        deadline = catalog.deadline(sid)
        cost = _int(item.get("ps_price")) or 0
        if deadline and deadline > catalog.now and cost > int(settings["min_coins"]):
            candidates.append(workbook.SbcRow(title=item["name"], sbc_id="gg" + sid,
                                              extend="set_id=" + sid, coins=cost))
    matches = models.match_listings(client, all_models, candidates)
    rows = []
    seen = set()
    def add(title, sid, mid, state, reason=""):
        raw = catalog.items.get(sid, {})
        end = catalog.deadline(sid)
        model = index.get(mid, {})
        stamp = parse_time(raw.get("updated_at"), default_zone=BEIJING)
        stale = not stamp or (catalog.now - stamp).total_seconds() > catalog.max_age_hours * 3600
        quotes = []
        if mid:
            seen.add(mid)
        if (state in ("live", "hold") and sid in combo_issues and mid in stopped_ps
                and mid not in live and end and end > catalog.now):
            state, reason = "hold", "仅售组合，PS 普通版低于 $1"
        elif mid and (mid in live or str(model.get("status")) == "1") and state != "renew":
            quotes = prices(live[mid], {} if stale else raw, f"{mid}:{sid}", previous, current,
                            int(catalog.now.timestamp()))
        rows.append({"title": title, "sid": sid, "mid": mid, "cid": model.get("cid"),
                     "state": state, "reason": reason, "ps": _int(raw.get("ps_price")),
                     "pc": _int(raw.get("pc_price")), "stale": stale,
                     "end": end.astimezone(BEIJING).strftime("%Y-%m-%d %H:%M") if end else "",
                     "image": bool(model.get("icon")), "player": raw.get("reward_type") == "player",
                     "quotes": quotes, "alert": any(q["alert"] for q in quotes),
                     "gap": any(q["issue"] and not q["alert"] for q in quotes)})
    for candidate in candidates:
        sid = workbook.sbc_set_id(candidate)
        match = matches.get(id(candidate))
        mid = match.mid if match else None
        state, reason = "new", "下轮采集后上架"
        if models.manual_off(sid, candidate.title):
            if mid in live or (mid and str(index[mid].get("status")) == "1"):
                state, reason = "check", "手动停售项出现销售状态，请核对"
            else:
                state, reason = "hold", "手动停售，保持现状"
        elif match and match.change:
            state, reason = "renew", f"{match.change_from or '未绑定'} → {sid}"
            if match.reopen:
                try:
                    models.check_marquee(catalog, match.change_from, sid)
                except ValueError as exc:
                    state, reason = "check", str(exc)
        elif match and not mid:
            state, reason = "check", match.message
        elif mid:
            state, reason = ("live", "") if str(index[mid].get("status")) == "1" else ("hold", "原模型已停售")
        add(candidate.title, sid, mid, state, reason)
    for mid, model in index.items():
        if mid in seen or (mid not in live and str(model.get("status")) != "1"):
            continue
        sid = models.model_set_id(model if isinstance(model.get("more"), dict)
                                  else models.read_model(client, mid))
        end = catalog.deadline(sid)
        if sid and end and end > catalog.now and str(model.get("status")) == "1":
            cost = _int(catalog.items[sid].get("ps_price"))
            reason = "低于新增门槛" if cost and cost <= int(settings["min_coins"]) else ""
            if any(fnmatchcase(normalize_title(model["title"]), normalize_title(x))
                   for x in settings["delist_protect"]):
                reason = " · ".join(filter(None, (reason, "下架保护")))
            add(model["title"], sid, mid, "live", reason)
            continue
        state = "expired" if end and end <= catalog.now else "check"
        reason = "待下架核对" if state == "expired" else ("缺 Set ID" if not sid else "不在本期候选")
        if any(fnmatchcase(normalize_title(model["title"]), normalize_title(x))
               for x in settings["delist_protect"]):
            reason += " · 下架保护"
        add(model["title"], sid, mid, state, reason)
    if record:
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(current), encoding="utf-8")
        pending.replace(path)
    return {"ok": True, "rows": rows, "at": catalog.now.astimezone(BEIJING).strftime("%m-%d %H:%M"),
            "scanned": len(catalog.items), "eligible": len(candidates),
            "gaps": sum(r["gap"] for r in rows),
            "alerts": sum(r["alert"] for r in rows), "monitored": sum(bool(r["quotes"]) for r in rows)}
