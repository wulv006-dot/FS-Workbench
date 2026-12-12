"""MMOEXP 在售 SBC 金币组合的定时维护，沿用单款上架和原期次回执。"""
import hashlib
import json
import tempfile
import time
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, build_opener

import sbc_combo
import sbc_models
import sbc_trial
from uploader import strip_repeat_suffix


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download(url):
    source = urlparse(url)
    if (source.scheme != "https" or source.netloc != "b2c-static.p2pah.cn"
            or not source.path.startswith("/images/")):
        raise ValueError("原商品图片地址异常")
    with build_opener(_NoRedirect()).open(url, timeout=15) as response:
        raw = response.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("原商品图超过 8 MB")
    return raw


def render(url, path):
    from io import BytesIO
    from PIL import Image

    with Image.open(BytesIO(download(url))) as src:
        if src.width * src.height > 16000000 or min(src.size) < 32:
            raise ValueError("原商品图片尺寸异常")
        art = src.convert("RGBA")
        bounds = art.getbbox()
        if not bounds or min(bounds[2]-bounds[0], bounds[3]-bounds[1]) < 32:
            raise ValueError("原商品图缺少有效内容")
        art = art.crop(bounds)
        scale = min(690 / art.width, 796 / art.height)
        art = art.resize((round(art.width * scale), round(art.height * scale)), Image.Resampling.LANCZOS)
    with Image.open(Path(__file__).with_name("combo-frame.webp")) as frame:
        canvas = frame.convert("RGBA")
    canvas.alpha_composite(art, (360 - art.width // 2, 417 - art.height // 2))
    with Image.open(Path(__file__).with_name("combo-coins.webp")) as coins:
        canvas.alpha_composite(coins.convert("RGBA").resize((452, 226), Image.Resampling.LANCZOS), (531, 426))
    canvas.convert("RGB").save(path, "PNG")


def _check_price(client, op, expected):
    g = client.get_goods(op["pid"])
    identity = dict(id=op["pid"], mid=op["mid"], gid=1327, cid=op["cid"], aid=op["aid"],
                    title=op["title"], status=1, site_id=266, num=1)
    if (any(str(g.get(k)) != str(v) for k, v in identity.items())
            or g.get("is_put") not in (1, "1", None) or Decimal(str(g["discount"])) != 100
            or any(Decimal(str(g[key])) != Decimal(expected) for key in ("unit_price", "price"))):
        raise ValueError(f"商品 {op['pid']} 身份、状态或价格不符，核对原操作 {op['id']}")


def _changes(app, row, plan, receipt):
    mid = row["combo_mid"]
    old = receipt["plan"]
    if (receipt["events"][-1][-1] != "verified" or receipt["mid"] != mid
            or old["sid"] != plan["sid"] or strip_repeat_suffix(old["title"]) != plan["title"]
            or old.get("source_mid", row["mid"]) != row["mid"] or old["expires"] != plan["expires"]):
        raise ValueError("原上架回执和当前组合不一致")
    model = sbc_models.read_model(app.SESSION.client, mid)
    if (int(model["id"]) != mid or model["title"] != plan["title"] or int(model["status"]) != 1
            or sbc_models.expiry_key(model) != (plan["sid"], plan["expires"])):
        raise ValueError("组合期次或在售状态变化")
    goods = sbc_trial.verify_goods(app._paged_goods(mid=mid), mid, plan, staged=True)
    changes = []
    for platform, g in goods.items():
        pid = int(g["id"])
        if (pid != receipt["goods"][platform] or str(g["status"]) != "1"
                or g.get("is_put") not in (1, "1", None)):
            raise ValueError(f"{platform} 商品已更换或停售")
        target = plan["prices"][platform]
        if Decimal(str(g["price"])) != Decimal(target):
            changes.append(dict(id=str(time.time_ns()), sid=plan["sid"], mid=mid, pid=pid,
                                title=plan["title"], cid=plan["cid"], aid=sbc_combo.AREAS[platform],
                                previous=str(g["price"]), target=target, state="unknown"))
    return changes


def _verify_ordinary(client, op, status, *, check_price=False):
    g = client.get_goods(op["pid"])
    identity = dict(id=op["pid"], mid=op["mid"], gid=1327, cid=op["cid"], aid=op["aid"],
                    title=op["title"], status=status, site_id=266, num=1)
    if (any(str(g.get(k)) != str(v) for k, v in identity.items())
            or check_price and Decimal(str(g["price"])) != Decimal(op["price"])):
        raise ValueError(f"普通版商品 {op['pid']} 身份、状态或价格不符，核对操作 {op['id']}")


def _visibility(client, row, plan, ops, journal, result, dry_run):
    # 只操作主站已有商品。组合已核验后才允许停止单卖，不切换跨站模型。
    target = int(Decimal(row["prices"]["PS"]) >= 1)
    statuses = row["ordinary_status"]
    if not target:
        result["combo_only"] += 1
    if not row["model_on"]:
        if target:
            raise ValueError("普通版共享模型已关闭，需核对跨站恢复范围")
        return
    platforms = [p for p in sbc_combo.AREAS if statuses[p] != target]
    if not platforms:
        return
    source = sbc_models.read_model(client, row["mid"])
    if (int(source["id"]) != row["mid"] or int(source["status"]) != 1
            or source["title"] != row["title"] or sbc_models.model_set_id(source) != plan["sid"]):
        raise ValueError("普通版模型或期次变化")
    pending = []
    for p, aid in sbc_combo.AREAS.items():
        op = dict(kind="ordinary", id=str(time.time_ns()), mid=row["mid"], pid=row["pids"][p],
                  cid=row["cid"], title=row["title"], aid=aid, price=row["prices"][p], sid=row["sid"],
                  previous=statuses[p], target=target, state="unknown")
        _verify_ordinary(client, op, statuses[p], check_price=True)
        if p in platforms:
            if target and not row.get("renewed"):
                last = next((old for old in reversed(ops) if old.get("kind") == "ordinary"
                             and old["sid"] == op["sid"] and old["pid"] == op["pid"]), None)
                if not last or last["target"] != 0 or last["state"] != "confirmed":
                    raise ValueError("普通版没有本期自动停售记录，保留手动停售")
            pending.append(op)
    for op in pending:
        if not dry_run:
            ops.append(op)
            sbc_models.write_receipts(journal, ops)
            reply = client._json("POST", "/admin/goods.Goods/edit",
                                 json_body={"id": op["pid"], "status": target})
            if str(reply.get("code")) != "1":
                raise ValueError(f"普通版商品 {op['pid']} 没有成功回执")
            # Admin 接受状态写入后，商品详情可能短暂返回旧状态。只重读，不重发。
            for attempt in range(3):
                try:
                    _verify_ordinary(client, op, target)
                    break
                except ValueError:
                    if attempt == 2:
                        raise
                    time.sleep(1)
            op["state"] = "confirmed"
            sbc_models.write_receipts(journal, ops)
        result["ordinary_on" if target else "ordinary_off"] += 1


def run(app, *, discover, dry_run=False):
    client = app.SESSION.client
    journal = app.OUTPUT_DIR / "sbc-combo-prices.json"
    ops = json.loads(journal.read_text(encoding="utf-8")) if journal.exists() else []
    result = dict(ok=True, checked=0, changed=0, created=0, held=0, unmatched=[], errors=[],
                  combo_only=0, ordinary_on=0, ordinary_off=0)
    try:
        for op in ops:
            if op["state"] == "confirmed":
                continue
            if op.get("kind") == "ordinary":
                _verify_ordinary(client, op, op["target"])
            else:
                _check_price(client, op, op["target"])
            if not dry_run:
                op["state"] = "confirmed"
                sbc_models.write_receipts(journal, ops)
    except Exception as exc:
        return dict(result, ok=False, errors=[f"上次写入未确认，暂停写入：{exc}"])

    models = app._all_models(9625)
    data = sbc_combo.snapshot(client, models, app._paged_goods(cid=9625, site_id=266),
                              app._auto_settings_load().data["sbc_db_max_age_hours"], output=app.OUTPUT_DIR)
    matched = {r.get("combo_mid") for r in data["rows"]}
    result["unmatched"] = [t["mid"] for t in data["trials"] if t["mid"] not in matched]
    for row in data["rows"]:
        sid = row["sid"]
        try:
            if row["issue"]:
                raise ValueError(row["issue"])
            if row.get("renewed") and "combo_mid" not in row and Decimal(row["prices"]["PS"]) >= 1:
                _visibility(client, row, row, ops, journal, result, dry_run)
            if "combo_mid" not in row and not discover:
                continue
            plan = sbc_trial.offer(data, sid)
            if not plan:
                continue
            path = app.OUTPUT_DIR / f"sbc-combo-{sid}.json"
            if "combo_mid" not in row:
                if path.exists():
                    if json.loads(path.read_text(encoding="utf-8"))["events"][-1][-1] != "verified":
                        raise ValueError("原上架回执未确认")
                    result["held"] += 1
                    continue
                if sbc_trial.existing(client, models, plan):
                    result["held"] += 1
                    continue
                if not dry_run:
                    with tempfile.TemporaryDirectory() as tmp:
                        image = Path(tmp) / f"sbc-{sid}.png"
                        render(plan["source_image"], image)
                        sbc_trial.publish(app, sid, image, plan,
                                          image_sha=hashlib.sha256(image.read_bytes()).hexdigest())
                result["created"] += 1
                if Decimal(row["prices"]["PS"]) < 1:
                    _visibility(client, row, plan, ops, journal, result, dry_run)
                continue
            changes = _changes(app, row, plan, json.loads(path.read_text(encoding="utf-8")))
            result["checked"] += 1
            for op in changes:
                if not dry_run:
                    _check_price(client, op, op["previous"])
                    ops.append(op)
                    sbc_models.write_receipts(journal, ops)
                    reply = client.edit_goods_price(op["pid"], unit_price=op["target"])
                    if str(reply.get("code")) != "1":
                        raise ValueError(f"商品 {op['pid']} 未取得成功回执")
                    _check_price(client, op, op["target"])
                    op["state"] = "confirmed"
                    sbc_models.write_receipts(journal, ops)
                result["changed"] += 1
            _visibility(client, row, plan, ops, journal, result, dry_run)
        except Exception as exc:
            result["ok"] = False
            result["errors"].append(f"Set {sid}：{exc}")
            if ops and ops[-1]["state"] != "confirmed":
                break
    return result
