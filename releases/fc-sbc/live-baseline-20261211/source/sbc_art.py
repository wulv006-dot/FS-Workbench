"""按奖励的 EA 资源 ID 获取同一张球员卡。只在上架候选或单卡预览时读取球员库。"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import sbc_index
import workbook
from sbc_db import Catalog
from uploader import icon_stem, icon_extensions, normalize_title


def reward_id(item):
    if item.get("reward_type") != "player":
        return None
    link = urlsplit(str(item.get("reward_img") or ""))
    match = re.fullmatch(r"/content/fifa27/img/players/p?([1-9]\d*)\.png", link.path)
    if match and link.scheme == "https" and re.fullmatch(r"cdn\d*\.futbin\.com", link.netloc):
        return match[1]


def reward_card(item, players):
    rid = reward_id(item)
    if not rid:
        return None
    hits = [p for p in players if str(p.get("resource_id")) == rid]
    if len(hits) != 1:
        return None
    card = hits[0]
    def version(value):
        return "".join(str(value or "").casefold().split()).replace("premierleague", "pl")
    if (not all(re.fullmatch("[1-9][0-9]*", str(card.get(k))) for k in ("playerid", "futbin_id", "rating"))
            or str(card["rating"]) != str(item.get("reward_rating"))
            or not version(item.get("reward_version"))
            or version(card.get("rare_type_name")) != version(item.get("reward_version"))):
        return None
    return card


def player_rows():
    data = json.loads(sbc_index._request(sbc_index.BASE + "/api/players?all=true&per_page=200"))
    rows = data["items"]
    if not rows or len(rows) != int(data["total"]):
        raise ValueError("8001 球员库不完整")
    return rows


def render(card):
    # 187 的两套服务共用已部署的球员图模块，不读取球员服务的会话或配置。
    root = "/opt/fc27-player-tool/current"
    if root not in sys.path and Path(root).is_dir():
        sys.path.append(root)
    from player_web import card_composition as art
    from player_web.futgg_cards import fetch_card_image
    try:
        raw, events = fetch_card_image(str(card["playerid"]), str(card["resource_id"]))
        data, size = art.encode_card_image(raw, "png", "png")
        return data, size, "成品图 · " + events[-1]
    except (art.StateError, OSError, ValueError):
        row = {key: card.get(key.lower()) for key in art.STATS}
        row.update(name=card.get("common_name") or card["name"], Rating=card["rating"],
                   Position=card["position"], AlternativePositions=card.get("pos_all"),
                   Nation=card.get("nation_name"), Club=card.get("club_name"), Version=card["rare_type_name"])
        raw, _ = art._compose(None, row, row["name"], {}, card)
        data, size = art.encode_card_image(raw, "png", "png")
        return data, size, "8001 同卡合成"


def prepare(rows, icon_dir, raw_dir, max_age, log):
    candidates = [r for r in rows if r.selected and workbook.sbc_set_id(r)
                  and (not r.icon_path or not r.icon_path.is_file()
                       or any((raw_dir / (icon_stem(r) + ext)).is_file() for ext in icon_extensions()))]
    if not candidates:
        return
    try:
        catalog = Catalog.fetch(trigger=False, log=log, max_age_hours=max_age)
        players = None
        for row in candidates:
            sid = workbook.sbc_set_id(row)
            item = catalog.items.get(sid, {})
            if not reward_id(item) or normalize_title(item["name"]) != normalize_title(row.title):
                continue
            if players is None:
                players = player_rows()
            card = reward_card(item, players)
            if not card:
                log(f"SBC {sid} 奖励身份未确认，使用原图源")
                continue
            try:
                icon_dir.mkdir(parents=True, exist_ok=True)
                target = icon_dir / f"{icon_stem(row)}.png"
                data, size, source = render(card)
                pending = target.with_suffix(".tmp")
                pending.write_bytes(data)
                pending.replace(target)
                row.icon_path = target
                log(f"SBC {sid} · {source} · {size[0]}×{size[1]}")
            except Exception as exc:
                log(f"SBC {sid} 高清卡图不可用（{type(exc).__name__}），使用原图源")
    except Exception as exc:
        log(f"SBC 奖励资料不可用（{type(exc).__name__}），使用原图源")
