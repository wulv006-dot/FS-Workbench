"""MMOEXP 主站 SBC 金币组合。按原期次执行，不向页面暴露写入接口。"""
import json
from datetime import datetime, timezone

from sbc_db import parse_time
import hashlib
from html import escape
from decimal import Decimal, ROUND_HALF_UP

import sbc_models
from sbc_combo import AREAS
from uploader import build_add_payload, strip_repeat_suffix, SBC_LISTING_CIDS
from workbook import SbcRow


def offer(data, sid):
    rows = [r for r in data["rows"] if r["sid"] == sid]
    if not sid or not sid.isascii() or not sid.isdigit() or data["site"] != 266 or len(rows) != 1 or rows[0]["issue"]:
        raise ValueError("组合原商品或期次未通过核对")
    row = rows[0]
    name = strip_repeat_suffix(row["title"])
    if not name or row["cid"] not in SBC_LISTING_CIDS or not row["mid"]:
        raise ValueError("原商品身份不完整")
    ps = Decimal(row["prices"]["PS"])
    k = row.get("trial_k", 200 if ps < 2 else 100 if ps < 4 else 0)
    if not k:
        return None
    title = f"[SBC + {k}K Coins] {name}"
    prices = {}
    for platform in AREAS:
        if k not in data["tiers"][platform]:
            raise ValueError(f"{platform} 缺少 {k}K 金币实价")
        amount = Decimal(row["prices"][platform]) + Decimal(data["tiers"][platform][k])
        prices[platform] = str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return dict(title=title, sid=sid, expires=row["expires"], prices=prices, k=k, cid=row["cid"],
                source_mid=row["mid"], source_image=row.get("image"),
                description=f'<strong style="color:#c92135;font-size:18px">+{k * 1000:,} FC 27 Coins per bundle</strong>'
                            f'<br>We complete <strong>{escape(name)}</strong> for you. '
                            'You keep all the extra coins.')


def existing(client, models, plan):
    """包含停售组合，防止因改名、换档或人工关停而重复上架。"""
    found = []
    for model in models:
        if not sbc_models.is_combo(model):
            continue
        detail = model if isinstance(model.get("more"), dict) and "extend" in model["more"] else sbc_models.read_model(client, int(model["id"]))
        sid, until = sbc_models.expiry_key(detail)
        # 仅允许已关闭、已截止的旧期同名模型留档。同一期即便换档也不能重建。
        now = datetime.now(timezone.utc)
        if (sid != plan["sid"] and str(model.get("status")) == "0" and parse_time(until) <= now
                and plan.get("expires") and parse_time(plan["expires"]) > now):
            continue
        if sid == plan["sid"] or strip_repeat_suffix(model["title"]) == plan["title"]:
            found.append(int(model["id"]))
    return found


def payload(plan, icon, url):
    row = SbcRow(title=plan["title"], description=plan["description"], enabled=0, cid=plan["cid"],
                 extend=f"combo_issue={plan['sid']},combo_until={plan['expires']}")
    body = build_add_payload(row, gid=1327, cid=plan["cid"], top_cid=2, price=max(map(Decimal, plan["prices"].values())),
                             icon_id=icon, icon_url=url)
    body["sort"] = 1001
    return body


def verify_goods(rows, mid, plan, *, staged=False):
    # Admin 为每个平台自动生成 0 ALL 模板。只对 266 真实商品行核价和写价。
    if any(str(g["site_id"]) not in ("0", "266") for g in rows):
        raise ValueError("组合出现其他实际站点")
    rows = [g for g in rows if str(g["site_id"]) == "266"]
    if len(rows) != len(AREAS):
        raise ValueError("组合商品行数不符")
    result = {}
    for platform, aid in AREAS.items():
        matches = [g for g in rows if str(g["aid"]) == str(aid)]
        if len(matches) != 1:
            raise ValueError("组合商品平台缺失或重复")
        g = matches[0]
        identity = dict(gid=1327, cid=plan["cid"], mid=mid, site_id=266, num=1, title=plan["title"])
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

def publish(app, sid, image, expected, *, image_sha, resume_mid=None):
    """执行已核对的单款组合。任何中断均保留原回执，禁止自动重放。"""
    import time
    import sbc_combo

    client = app.SESSION.client
    receipt = app.OUTPUT_DIR / f"sbc-combo-{sid}.json"
    if not sid.isascii() or not sid.isdigit():
        raise ValueError("期次无效")
    if receipt.exists() and resume_mid is None:
        raise ValueError("已有操作，请先核对原回执")
    if hashlib.sha256(image.read_bytes()).hexdigest() != image_sha:
        raise ValueError("组合图片与已审核的预览不一致")
    models = app._all_models(9625)
    live = sbc_combo.snapshot(client, models, app._paged_goods(cid=9625, site_id=266),
                              app._auto_settings_load().data["sbc_db_max_age_hours"], output=app.OUTPUT_DIR)
    plan = offer(live, sid)
    if not plan or plan != expected:
        raise ValueError("组合价格变化，请重新核对当前报价")
    matches = existing(client, models, plan)
    if resume_mid is None and matches:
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
        state = json.loads(receipt.read_text(encoding="utf-8"))
        if (matches != [resume_mid] or state["mid"] != resume_mid or dict(state["plan"], prices=plan["prices"]) != plan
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
        previous_ids = {int(m["id"]) for m in models}
        perform("model", client.add_model, body)
        found = [m for m in app._all_models(9625)
                 if m["title"] == plan["title"] and int(m["id"]) not in previous_ids]
        if len(found) != 1:
            raise ValueError("新增模型未唯一读回")
        mid = int(found[0]["id"])
        note("model:found", mid=mid)

    def check_model(status):
        m = sbc_models.read_model(client, mid)
        if (any(str(m[k]) != str(body[k]) for k in ("gid", "cid", "title", "icon", "desc"))
                or int(m["status"]) != status or sbc_models.expiry_key(m) != (sid, plan["expires"])):
            raise ValueError("组合模型读回不符")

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
    # 首次与续办必须争用同一个独占文件。原操作已经开始写价后不得重入。
    receipt.with_suffix(".pricing").touch(exist_ok=False)
    latest = json.loads(receipt.read_text(encoding="utf-8"))
    if latest["events"] != state["events"] or latest["mid"] != mid or latest["events"][-1][-1] != "shelves:accepted":
        raise ValueError("原回执已变化，停止核价")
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
