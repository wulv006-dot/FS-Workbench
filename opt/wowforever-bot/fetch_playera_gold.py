# -*- coding: utf-8 -*-
"""【跑在 187】从 PlayerA 商品详情接口拉全部 SKU 真实单价 → 看板快照。

数据链路（单向，只读，不碰任何改价逻辑）
-------------------------------------
playera.com 商品 P1793930011505
        │  GET /api/product/product/detail?id=…&shopId=…
        │  → data.skuList 里 32 条 SKU，每条自带 skuValue 维度 + skuPrice
        ↓
187 fetch_playera_gold.py ── 归一化 → state/gold_prices.json
        ↓
bot priceboard 检测 mtime 变化 → 原位刷新看板（也支持按钮即时刷新）

为什么不再点页面（2026-11-09 实测结论）
------------------------------------
价格必须选到 **server（服务器类型）** 那一层才准：
  未选 sku 时接口给的是兜底价 1.685232（实际只有 Asia/Alliance/PVP 是这个价）；
  选到 server 后接口带 `skuId`，返回的才是真实单价。
四层维度：region → Faction → server → Quantity。
  · Quantity（5G~80G）**不影响单价**，只影响总价 → 不单独抓。
  · server 的取值是服务器类型：Normal / PVP / Roleplay / Roleplay-PVP。
  · Asia 在 skuValue 里带隐藏子区 hidden:region92 / region94，价格完全相同 → 合并去重。

口径：skuPrice 单位 **USD / 1 Gold**，与看板原口径一致，不做换算。
"""
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request

PRODUCT_ID = "2118522133435383808"
SHOP_ID = "2109873668471783424"
PRODUCT_URL = "https://www.playera.com/product/P1793930011505"
DETAIL_API = ("https://www.playera.com/api/product/product/detail"
              "?id=%s&shopId=%s" % (PRODUCT_ID, SHOP_ID))
AVAIL_API = ("https://www.playera.com/api/product/product/getProductAvailability"
             "?id=%s&shopId=%s" % (PRODUCT_ID, SHOP_ID))
OUT = "/opt/wowforever-bot/state/gold_prices.json"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

REGION_MAP = {"US": "US", "EU": "EU", "KR": "KR", "Asia": "ASIA"}
TYPE_MAP = {"Normal": "NORMAL", "PVP": "PVP", "Roleplay": "RP",
            "Roleplay-PVP": "RP_PVP"}
FACTION_MAP = {"Alliance": "A", "Horde": "H"}


def _get_json(url, timeout=30):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Referer": PRODUCT_URL,
    })
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    return json.loads(raw)


def parse_sku_value(s):
    """'platform:All|region:US|Faction:Alliance|server:Normal' → dict。"""
    out = {}
    for part in (s or "").split("|"):
        if ":" not in part:
            continue
        k, v = part.split(":", 1)
        out[k.strip().lower()] = v.strip()
    return out


def fetch_skus():
    d = _get_json(DETAIL_API)
    if d.get("code") != 0:
        raise RuntimeError("detail api code=%s message=%s"
                           % (d.get("code"), d.get("message")))
    data = d.get("data") or {}
    skus = data.get("skuList") or []
    if not skus:
        raise RuntimeError("skuList 为空")

    rows = []
    seen = set()
    for s in skus:
        kv = parse_sku_value(s.get("skuValue"))
        region = REGION_MAP.get(kv.get("region") or "")
        tkey = TYPE_MAP.get(kv.get("server") or "")
        fac = FACTION_MAP.get(kv.get("faction") or "")
        if not (region and tkey and fac):
            continue
        price = s.get("skuPrice")
        try:
            price = float(price)
        except (TypeError, ValueError):
            continue
        if price <= 0 or price > 1000:
            continue
        key = (region, tkey, fac)
        if key in seen:          # Asia 的 hidden:region92/94 同价，只留一条
            continue
        seen.add(key)
        rows.append({
            "id": str(s.get("skuId") or ""),
            "name": "%s · %s · %s" % (region, tkey, fac),
            "key": str(s.get("skuSn") or ""),
            "region": region,
            "type": tkey,
            "faction": fac,
            "b2c": round(price, 6),
            "current_b2c": round(price, 6),
            "cost": s.get("costPrice"),
            "avg_cny_per_g": None,
            "action": "hold",
        })
    if not rows:
        raise RuntimeError("没有任何可用 SKU 行")
    return rows, data


def fetch_coupon():
    """有可用优惠券就带出名字，失败不影响主流程。"""
    try:
        d = _get_json(AVAIL_API, timeout=15)
        for p in ((d.get("data") or {}).get("promotion") or []):
            if p.get("isAvailable") == 1:
                name = p.get("promotionName") or (p.get("data") or {}).get("couponName")
                if name:
                    return str(name)
    except Exception:                                            # noqa: BLE001
        pass
    return None


def build_payload():
    """返回 (ok, payload_or_error)。供定时器和看板刷新按钮共用。"""
    try:
        rows, data = fetch_skus()
    except (urllib.error.URLError, ValueError, RuntimeError, OSError) as e:
        return False, str(e)

    now = int(time.time())
    payload = {
        "rows": rows,
        "fetched_at": now,
        "ledger_ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)),
        "ledger": "playera",
        "source": "playera",
        "playera": {
            "product_id": PRODUCT_ID,
            "shop_id": SHOP_ID,
            "product_url": PRODUCT_URL,
            "sku_count": len(data.get("skuList") or []),
            "rows": len(rows),
            "coupon": fetch_coupon(),
        },
    }
    return True, payload


def write_atomic(path, payload):
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    fd, tmp = tempfile.mkstemp(dir=d or ".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp, path)


def main():
    ok, res = build_payload()
    if not ok:
        print("[playera] 拉取失败：%s" % res, file=sys.stderr)
        return 1
    write_atomic(OUT, res)
    cheapest = min(res["rows"], key=lambda r: r["b2c"])
    print("[playera] OK %d 行（SKU %d 条）最低 %s/%s/%s = %s/G"
          % (len(res["rows"]), res["playera"]["sku_count"],
             cheapest["region"], cheapest["type"], cheapest["faction"],
             cheapest["b2c"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
