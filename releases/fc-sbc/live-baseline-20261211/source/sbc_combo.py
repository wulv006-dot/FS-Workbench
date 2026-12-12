"""SBC + Coins • MMOEXP 只读快照。没有新增、改价或调度入口。"""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from urllib.parse import urlparse

import sbc_db
import sbc_models
import uploader

AREAS = {"PS": 21587, "XBOX": 21585, "PC": 21589}


def paid_prices(row, pid, aid):
    identity = dict(id=pid, site_id=266, aid=aid, gid=1327, cid=9623,
                    mid=41217957, unit="K", status=1)
    if any(str(row.get(k)) != str(v) for k, v in identity.items()):
        raise ValueError("主站金币商品身份或在售状态异常")
    more = row["more"]
    columns = [more[k] for k in ("gold", "price", "give")]
    if not all(isinstance(c, list) and c for c in columns) or len(set(map(len, columns))) != 1:
        raise ValueError("金币档位与价格、赠币未对齐")
    seen, result = set(), {}
    for k, raw, bonus in zip(*columns):
        amount = int(str(k))
        if amount in seen or amount <= 0:
            raise ValueError("金币数量无效或重复")
        seen.add(amount)
        # 只展示承诺交付量与购买量一致的实价档，不从 100K 外推或自行处理赠币。
        if str(bonus) != "0":
            continue
        try:
            price = Decimal(str(raw))
        except InvalidOperation:
            continue
        if price.is_finite() and price > 0:
            result[amount] = format(price, "f")
    return result


def renewed_stops(output):
    """按最近的自动停售与确认换期回执衔接同一模型，绝不从停售状态猜测来源。"""
    import json
    if output is None:
        return {}
    def read(name):
        path = output / name
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    last = {(op["mid"], op["pid"]): op for op in read("sbc-combo-prices.json")
            if op.get("kind") == "ordinary"}
    renewed = defaultdict(set)
    changes = read("sbc_set_id_receipts.json")
    for (mid, pid), op in last.items():
        if op["state"] != "confirmed" or op["target"] != 0:
            continue
        sid = op["sid"]
        for change in changes:
            if change["mid"] == mid and change.get("previous_set_id") == sid:
                if change["state"] != "confirmed":
                    break
                sid = change["set_id"]
        else:
            if sid != op["sid"]:
                renewed[mid, sid].add(pid)
    return dict(renewed)


def catalog_rows(models, goods, catalog, *, client=None, live_issues=(), renewed=None):
    active, retained = defaultdict(list), defaultdict(list)
    for g in goods:
        if (str(g.get("site_id")) == "266" and str(g.get("gid")) == "1327"
                and str(g.get("status")) == "1" and g.get("is_put") in (1, "1", None)):
            active[int(g["mid"])].append(g)
        elif (str(g.get("site_id")) == "266" and str(g.get("gid")) == "1327"
              and str(g.get("status")) == "0"):
            retained[int(g["mid"])].append(g)
    result = []
    for model in models:
        if sbc_models.is_combo(model):
            continue
        mid = int(model["id"])
        model_on = str(model.get("status")) == "1"
        if not model_on and mid not in active and not (live_issues and mid in retained):
            continue
        title = model["title"].strip()
        detail = model
        if client is not None and (not isinstance(model.get("more"), dict) or "extend" not in model["more"]):
            detail = sbc_models.read_model(client, mid)
            if int(detail["id"]) != mid or detail["title"].strip() != title:
                raise ValueError("模型列表与详情身份不一致")
        sid = sbc_models.model_set_id(detail) if isinstance(detail.get("more"), dict) else None
        prior = (renewed or {}).get((mid, sid), set())
        stopped = {int(g["id"]) for g in retained[mid] if int(g["aid"]) in AREAS.values()}
        inherited = model_on and bool(stopped) and stopped <= prior
        paired = sid in live_issues or inherited
        if not model_on and mid not in active and not paired:
            continue
        item = catalog.items.get(sid, {})
        deadline = catalog.deadline(sid)
        updated = sbc_db.parse_time(item.get("updated_at"), default_zone=sbc_db.BEIJING)
        url = model.get("full_url") or ""
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.netloc != "b2c-static.p2pah.cn" or not parsed.path.startswith("/images/"):
            url = ""
        issues = []
        if (not model_on and (not paired or str(model.get("status")) != "0" or active.get(mid))
                or sbc_models.manual_off(sid, title)):
            issues.append("停售状态待核对")
        if not sid or not item or not deadline or deadline <= catalog.now:
            issues.append("期次无效或已截止")
        elif uploader.sbc_listing_title_key(title) != uploader.sbc_listing_title_key(item["name"]):
            issues.append("挑战名称与期次不一致")
        elif not updated or catalog.now - updated > timedelta(hours=catalog.max_age_hours):
            issues.append("8001 数据过期")
        if not url:
            issues.append("缺商品图")
        prices, pids, statuses = {}, {}, {}
        candidates = active[mid] + (retained[mid] if paired else [])
        for platform, aid in AREAS.items():
            found = [g for g in candidates if str(g["aid"]) == str(aid)]
            if len(found) != 1:
                issues.append(platform + (" 缺在售价" if not found else " 多个在售商品"))
                continue
            g = found[0]
            try:
                price = Decimal(str(g.get("price")))
            except InvalidOperation:
                price = None
            if (not price or not price.is_finite() or price <= 0 or str(g.get("num")) != "1"
                    or str(g["cid"]) != str(model["cid"]) or not int(g.get("id") or 0)):
                issues.append(platform + " 商品或单价异常")
                continue
            if str(g["status"]) == "0" and (g.get("title") != title
                    or Decimal(str(g["unit_price"])) != price or Decimal(str(g["discount"])) != 100):
                issues.append(platform + " 留存价身份或金额异常")
                continue
            statuses[platform] = int(g["status"])
            prices[platform] = format(price, "f")
            pids[platform] = int(g["id"])
        result.append(dict(mid=mid, sid=sid, title=title, combo_name=uploader.strip_repeat_suffix(title),
                           cid=int(model["cid"]), image=url,
                           prices=prices, pids=pids, ordinary_status=statuses, model_on=model_on, renewed=inherited, issue=" · ".join(issues),
                           expires=deadline.astimezone(sbc_db.BEIJING).isoformat() if deadline else ""))
    counts = Counter(x["sid"] for x in result)
    for x in result:
        if x["sid"] and counts[x["sid"]] > 1:
            x["issue"] = "同一期次存在多个模型"
    return result


def report(now, paid=None, shipping=None):
    """只接受上游已核实的组合整单和发货明细。None 表示未接入，不能作零销量。
    paid.items 的 k 为下单时每份额外金币数，不能用现有策略回算。
    """
    def unique(rows, key):
        result = {}
        for row in rows or ():
            if row["site"] != 266:
                continue
            if not row[key] or result.setdefault(row[key], row) != row:
                raise ValueError("组合订单或发货明细身份冲突")
        return result.values()

    orders = unique(paid, "order")
    lines = unique(shipping, "id")
    today = now.astimezone(sbc_db.BEIJING).replace(hour=0, minute=0, second=0, microsecond=0)
    output = {}
    for period, days in (("今日", 1), ("昨日", 2), ("近 7 天", 7), ("近 30 天", 30)):
        start = today - timedelta(days=days - 1)
        end = today if period == "昨日" else now + timedelta(microseconds=1)
        selected = [x for x in orders if start <= x["paid_at"] < end]
        shipped = [x for x in lines if start <= x["traded_at"] < end]
        metrics = dict(orders=None, usd=None, average=None, coins=None, gross=None, gaps=None)
        if paid is not None:
            sales = sum((Decimal(x["usd"]) for x in selected), Decimal(0))
            coins = sum(i["k"] * i["quantity"] for x in selected for i in x["items"])
            metrics.update(orders=len(selected), usd=format(sales, ".2f"), coins=coins)
            if selected:
                metrics["average"] = str((sales / len(selected)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        if shipping is not None:
            metrics["gaps"] = sum(x.get("cost_cny") is None or x.get("sales_cny") is None for x in shipped)
            if shipped and not metrics["gaps"]:
                gross = sum(Decimal(x["sales_cny"]) - Decimal(x["cost_cny"]) for x in shipped)
                metrics["gross"] = format(gross, ".2f")
        output[period] = metrics
    return output


def snapshot(client, models, goods, max_age_hours, *, output=None):
    """沿用主站金币商品映射与既有 Admin 身份，只读各平台指定数量的真实档位。"""
    import sys
    if "/opt/fc27-cloud-browser" not in sys.path:
        sys.path.insert(0, "/opt/fc27-cloud-browser")
    from fc_purchase_rate import PRODUCTS

    catalog = sbc_db.Catalog.fetch(trigger=False, log=lambda _: None, max_age_hours=max_age_hours)
    tiers = {}
    for platform, aid in AREAS.items():
        pid, mapped = PRODUCTS[platform]
        if aid != mapped:
            raise ValueError("平台与金币商品映射不一致")
        reply = client._json("GET", "/admin/goods.Goods/edit", params={"id": pid})
        if str(reply.get("code")) != "1":
            raise ValueError(platform + " 金币价表读取失败")
        tiers[platform] = paid_prices(reply["data"]["row"], pid, aid)
    trials, bindings = [], []
    for m in models:
        if not sbc_models.is_combo(m) or str(m.get("status")) != "1":
            continue
        live = [g for g in goods if str(g["mid"]) == str(m["id"]) and str(g["site_id"]) == "266"
                and str(g["status"]) == "1" and g.get("is_put") in (1, "1", None)]
        prices = {}
        for key, aid in AREAS.items():
            hits = [g for g in live if str(g["aid"]) == str(aid)]
            if len(hits) == 1:
                prices[key] = str(hits[0]["price"])
        trials.append(dict(title=m["title"], mid=int(m["id"]), prices=prices))
        # 已在售组合按期次锁档，兼容精简前的模型标题。
        detail = m if isinstance(m.get("more"), dict) and "extend" in m["more"] else sbc_models.read_model(client, int(m["id"]))
        try:
            sid, _ = sbc_models.expiry_key(detail)
            k = int(m["title"].split("K Coins] ", 1)[0].split("+ ")[1])
        except (ValueError, IndexError):
            continue
        bindings.append((sid, k, m))
    rows = catalog_rows(models, goods, catalog, client=client, live_issues={sid for sid, _, _ in bindings},
                        renewed=renewed_stops(output))
    for sid, k, m in bindings:
        for row in rows:
            if row["sid"] != sid:
                continue
            if ("combo_mid" in row or uploader.strip_repeat_suffix(m["title"]) != f"[SBC + {k}K Coins] " + row["combo_name"]):
                row["issue"] = "同一期次存在多个组合或组合标题不匹配"
                continue
            row.update(trial_k=k, combo_mid=int(m["id"]))
    return dict(ok=True, site=266, rows=rows, tiers=tiers, report=report(catalog.now), trials=trials,
                at=catalog.now.astimezone(sbc_db.BEIJING).isoformat(timespec="seconds"))
