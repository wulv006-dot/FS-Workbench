"""两款试卖的操作边界。只用于管理者手工执行，不在维护台暴露写入路由。"""
from decimal import Decimal, ROUND_HALF_UP

from sbc_combo import AREAS
from uploader import build_add_payload
from workbook import SbcRow

TRIALS = {
    "245": (46029677, "3x 80+ Upgrade", 200, "2f384ba6348833733468db69d8728d3bd2b28de48a675730a0f2a741695445e0"),
    "253": (45296325, "Marquee Matchups(Non-repeatable)", 100, "e32e30ef312ca04e38f6efe2a9052f89fe4afe7f55a1b8274a13b8e664ec7f2d"),
}


def offer(data, sid):
    mid, name, k, _ = TRIALS[sid]
    rows = [r for r in data["rows"] if r["sid"] == sid]
    if data["site"] != 266 or len(rows) != 1 or rows[0]["issue"]:
        raise ValueError("试卖原商品或期次未通过核对")
    row = rows[0]
    if (row["mid"], row["cid"], row["title"]) != (mid, 9971, name):
        raise ValueError("试卖原模型不匹配")
    title = f"[SBC + {k}K Coins] {name}"
    if any(r["title"] == title for r in data.get("trials", [])):
        raise ValueError("组合已在售")
    prices = {}
    for platform in AREAS:
        amount = Decimal(row["prices"][platform]) + Decimal(data["tiers"][platform][k])
        prices[platform] = str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return dict(title=title, sid=sid, expires=row["expires"], prices=prices,
                description=f"Full completion of {name} plus {k * 1000:,} additional FC 27 Coins per purchase. "
                            "The additional coins are yours to keep after the SBC is completed.")


def payload(plan, icon, url):
    row = SbcRow(title=plan["title"], description=plan["description"], enabled=0, cid=9971,
                 extend=f"combo_issue={plan['sid']},combo_until={plan['expires']}")
    body = build_add_payload(row, gid=1327, cid=9971, top_cid=2, price=max(map(Decimal, plan["prices"].values())),
                             icon_id=icon, icon_url=url)
    body["sort"] = 1001
    return body


def verify_goods(rows, mid, plan, *, staged=False):
    # Admin 为每个平台自动生成 0 ALL 模板。只对 266 真实商品行核价和写价。
    if any(str(g["site_id"]) not in ("0", "266") for g in rows):
        raise ValueError("试卖出现其他实际站点")
    rows = [g for g in rows if str(g["site_id"]) == "266"]
    if len(rows) != len(AREAS):
        raise ValueError("试卖商品行数不符")
    result = {}
    for platform, aid in AREAS.items():
        matches = [g for g in rows if str(g["aid"]) == str(aid)]
        if len(matches) != 1:
            raise ValueError("试卖商品平台缺失或重复")
        g = matches[0]
        identity = dict(gid=1327, cid=9971, mid=mid, site_id=266, num=1, title=plan["title"])
        if (any(str(g.get(k)) != str(v) for k, v in identity.items()) or Decimal(str(g["discount"])) != 100
                or int(g["id"]) <= 0 or not staged and int(g["status"]) != 1):
            raise ValueError(f"{platform} 组合商品身份、状态或折扣不符")
        price = Decimal(str(g["price"]))
        if price != Decimal(str(g["unit_price"])) or price <= 0:
            raise ValueError(f"{platform} 单位价与售价不一致")
        if not staged and price != Decimal(plan["prices"][platform]):
            raise ValueError(f"{platform} 组合商品价格与计划不符")
        result[platform] = g
    if len({g["id"] for g in result.values()}) != 3:
        raise ValueError("重复商品")
    return result

def publish(app, sid, image, expected, *, resume_mid=None):
    """执行已核对的单款试卖。任何中断均保留原回执，禁止自动重放。"""
    import hashlib
    import time
    import sbc_combo
    import sbc_models

    client = app.SESSION.client
    receipt = app.OUTPUT_DIR / f"sbc-combo-{sid}.json"
    if receipt.exists() and resume_mid is None:
        raise ValueError("已有操作，请先核对原回执")
    if hashlib.sha256(image.read_bytes()).hexdigest() != TRIALS[sid][3]:
        raise ValueError("组合图片与已审核的预览不一致")
    models = app._all_models(9625)
    live = sbc_combo.snapshot(client, models, app._paged_goods(cid=9625, site_id=266),
                              app._auto_settings_load().data["sbc_db_max_age_hours"])
    plan = offer(live, sid)
    if plan["prices"] != expected:
        raise ValueError("试卖价格变化，请重新核对当前报价")
    if resume_mid is None and any(m["title"] == plan["title"] for m in models):
        raise ValueError("该组合已经存在，不能重复创建")
    state = {"plan": plan, "events": []}

    def note(step, **fields):
        state.update(fields)
        state["events"].append([int(time.time()), step])
        sbc_models.write_receipts(receipt, state)

    def perform(name, action, *args, **kwargs):
        note(name + ":pending")
        result = action(*args, **kwargs)
        if str(result.get("code")) != "1":
            raise ValueError(name + " 没有成功回执")
        note(name + ":accepted")

    if resume_mid is not None:
        import json
        state = json.loads(receipt.read_text(encoding="utf-8"))
        matches = [int(m["id"]) for m in models if m["title"] == plan["title"]]
        if (matches != [resume_mid] or state["mid"] != resume_mid or dict(state["plan"], prices=expected) != plan
                or state["events"][-1][-1] != "shelves:accepted" or "goods" in state):
            raise ValueError("原回执或模型不符合继续核价条件")
        state["initial_prices"] = state["plan"]["prices"]
        state["plan"] = plan
        mid = resume_mid
        body = payload(plan, state["icon"], "")
    else:
        receipt.touch(exist_ok=False)
        note("image:pending")
        info = client.upload_image(str(image))
        icon = int(info["id"])
        if icon <= 0:
            raise ValueError("缺少附件 ID")
        note("image:accepted", icon=icon)
        body = payload(plan, icon, info.get("url") or info.get("full_url") or "")
        perform("model", client.add_model, body)
        found = [m for m in app._all_models(9625) if m["title"] == plan["title"]]
        if len(found) != 1:
            raise ValueError("新增模型未唯一读回")
        mid = int(found[0]["id"])
        note("model:found", mid=mid)

    def check_model(status):
        m = sbc_models.read_model(client, mid)
        if (any(str(m[k]) != str(body[k]) for k in ("gid", "cid", "title", "icon", "desc"))
                or int(m["status"]) != status or sbc_models.expiry_key(m) != (sid, plan["expires"])):
            raise ValueError("试卖模型读回不符")

    check_model(0)
    if resume_mid is None:
        if app._paged_goods(mid=mid):
            raise ValueError("新模型已有商品，请核对")
        perform("shelves", client.shelves, model_ids=[mid], site_ids=[266], aids=list(AREAS.values()),
                num=1, stock=0, duration=0, open_watermark=0)
    for _ in range(24):
        rows = app._paged_goods(mid=mid)
        if sum(str(g["site_id"]) == "266" for g in rows) >= len(AREAS):
            break
        time.sleep(5)
    staged = verify_goods(rows, mid, plan, staged=True)
    if resume_mid is not None:
        # 即使两个操作员同时读到同一份回执，也只有一人可以进入改价阶段。
        receipt.with_suffix(".resume").touch(exist_ok=False)
    note("shelves:found", goods={p: int(g["id"]) for p, g in staged.items()})
    check_model(0)
    for platform, g in staged.items():
        target = plan["prices"][platform]
        gid = int(g["id"])
        if Decimal(str(g["price"])) != Decimal(target):
            perform(platform, client.edit_goods_price, gid, unit_price=target)
    # 确认精确行身份及金额，再开放销售。
    def check_prices(staging):
        current = verify_goods(app._paged_goods(mid=mid), mid, plan, staged=staging)
        for p, g in current.items():
            if int(g["id"]) != state["goods"][p] or Decimal(str(g["price"])) != Decimal(plan["prices"][p]):
                raise ValueError(p + " 价格或商品身份变动")

    check_prices(True)
    check_model(0)
    perform("enable", client.edit_model_status, mid, 1)
    check_model(1)
    check_prices(False)
    note("verified")
    return state
