"""FC27 动态球员跟库同步：跟踪版本名单、字段级差异比对、安全写回与自动重采卡图。"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from openpyxl import load_workbook

from 球员维护工具.admin_adapter import AdminAdapter, extract_futbin_id, extract_model_id
from 球员维护工具.admin_client import AdminContractError, AdminHttpError, _positive_id
from 球员维护工具.existing_model_domain import ExistingModelRow
from 球员维护工具.player_database import PlayerDatabaseError
from 球员维护工具.selection import extract_player_futbin_id
from 球员维护工具.transformer import EN_HEADERS, RAW_HEADERS, RAW_TO_EN

from .card_images import encode_card_image
from .client_factory import player_client
from .collection import collection_lock
from .direct_model_payload import ATTRIBUTE_COLUMNS, _equivalent, _missing, _number, _selected, _text, _values
from .futgg_cards import CardFetchError, fetch_dynamic_card_image
from .media_client import ImageUploadError, ImageUploadNotStarted, upload_image
from .repository import Repository, StateError, digest, now
from .settings import Settings
from .price_lock import shared_price_lock

BEIJING_TZ = timezone(timedelta(hours=8))
DEFAULT_TRACKED_VERSIONS = ["Thunderstruck"]
DYNAMIC_PREVIEW_TTL_SECONDS = 24 * 60 * 60
MAX_TRACKED_VERSIONS = 30
SYNCED_ATTRIBUTE_COLUMNS = {
    prop_name: col_name
    for prop_name, col_name in ATTRIBUTE_COLUMNS.items()
    if col_name is not None and prop_name != "Version"
}
PROTECTED_EXTEND_KEYS = ("player_id", "ps_price", "pc_price", "coefficient", "discount", "untradeable")
PROTECTED_TOP_FIELDS = ("price", "discount", "tid", "is_rec", "status", "auto_off", "is_put")


def edit_model_dynamic_attributes(client: Any, changes: Mapping[str, Any], live: Mapping[str, Any]) -> Mapping[str, Any]:
    """Submit the Admin model-only form with just the reviewed changes over the live row."""
    if set(changes) - {"title", "more", "icon"}:
        raise ValueError("动态球员 edit payload 含未授权字段")
    if str(live.get("gid")) != "1327" or str(live.get("cid")) != "9627":
        raise StateError("MODEL_IDENTITY_CHANGED")
    if not changes.get("title") or not isinstance(changes.get("more"), Mapping):
        raise ValueError("动态球员属性或标题缺失")
    ignored = {"shelf_time", "_format", "_extend", "stat_buy", "stat_cart", "stat_view", "time"}
    form = {key: value for key, value in live.items() if key not in ignored}
    form.update(changes)
    # Admin GET exposes defaults. POST reads the native edit controls for every property.
    form["more"] = deepcopy(changes["more"])
    for prop in form["more"]["baseprop"]:
        default = prop["default"]
        if prop["input_type"] == 4:
            prop.setdefault("monodromy", default["monodromy"])
        elif prop["input_type"] in (2, 3):
            prop.setdefault("base", default["checked_item"])
            prop.setdefault("custom", default["monodromy"])
        else:
            raise StateError("UNSUPPORTED_ATTRIBUTE_TYPE")
        prop["price"] = default["price"]
    if "icon" in changes:
        form["icon"] = _positive_id(changes["icon"], "模型图片附件 ID")
    form["id"] = _positive_id(live["id"], "模型 ID")
    form["_extend"] = {"gold_save_mode": "mould_only", "confirm_mould_trigger": 1}
    _assert_protected_unchanged(live, form)
    return client._request_json("POST", "/admin/goods.GoodsMould/edit", json_body=form)


def beijing_now(utc_now: datetime | None = None) -> datetime:
    current = utc_now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(BEIJING_TZ)


def default_dynamic_config(settings: Settings) -> dict[str, Any]:
    return {
        "tracked_versions": list(DEFAULT_TRACKED_VERSIONS),
        "auto_enabled": True,
        "auto_write_enabled": True,
        "auto_image_refresh": True,
        "schedule_hour": settings.dynamic_update_schedule_hour,
        "schedule_minute": settings.dynamic_update_schedule_minute,
        "revision": 0,
        "updated_at": None,
        "updated_by": None,
    }


def get_dynamic_config(settings: Settings, repository: Repository) -> dict[str, Any]:
    stored = repository.get_dynamic_update_config()
    base = default_dynamic_config(settings)
    if not stored:
        return base
    merged = {**base, **stored}
    merged["tracked_versions"] = _normalize_versions(merged.get("tracked_versions") or [])
    return merged


def _normalize_versions(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        raise StateError("DYNAMIC_VERSIONS_INVALID")
    if len(raw) > MAX_TRACKED_VERSIONS:
        raise StateError("DYNAMIC_VERSIONS_INVALID")
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw:
        if not isinstance(item, str):
            raise StateError("DYNAMIC_VERSIONS_INVALID")
        text = " ".join(item.strip().split())
        if not text or len(text) > 80:
            raise StateError("DYNAMIC_VERSIONS_INVALID")
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(text)
    return cleaned


def save_dynamic_config(
    settings: Settings,
    repository: Repository,
    actor: str,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise StateError("DYNAMIC_CONFIG_INVALID")
    allowed = {"tracked_versions", "auto_enabled", "auto_write_enabled", "auto_image_refresh", "schedule_hour", "schedule_minute"}
    if set(payload) - allowed:
        raise StateError("DYNAMIC_CONFIG_INVALID")
    current = get_dynamic_config(settings, repository)
    versions = _normalize_versions(payload["tracked_versions"]) if "tracked_versions" in payload else current["tracked_versions"]
    auto_enabled = payload.get("auto_enabled", current["auto_enabled"])
    auto_write_enabled = payload.get("auto_write_enabled", current["auto_write_enabled"])
    auto_image_refresh = payload.get("auto_image_refresh", current["auto_image_refresh"])
    schedule_hour = payload.get("schedule_hour", current["schedule_hour"])
    schedule_minute = payload.get("schedule_minute", current["schedule_minute"])
    if not all(type(flag) is bool for flag in (auto_enabled, auto_write_enabled, auto_image_refresh)):
        raise StateError("DYNAMIC_CONFIG_INVALID")
    if (type(schedule_hour) is not int or not 0 <= schedule_hour <= 23
            or type(schedule_minute) is not int or not 0 <= schedule_minute <= 59):
        raise StateError("DYNAMIC_CONFIG_INVALID")
    next_config = {
        "tracked_versions": versions,
        "auto_enabled": auto_enabled,
        "auto_write_enabled": auto_write_enabled,
        "auto_image_refresh": auto_image_refresh,
        "schedule_hour": schedule_hour,
        "schedule_minute": schedule_minute,
        "revision": int(current.get("revision") or 0) + 1,
    }
    return repository.save_dynamic_update_config(next_config, actor)


def read_coins_linkage(settings: Settings) -> dict[str, Any]:
    """只读读取 Coins 侧球员售价同步策略；未挂载或不可读时如实汇报，不编造状态。"""
    console_url = "/dashboard/fc27-coins.html"
    raw_path = settings.coins_player_sync_policy_path
    if not raw_path:
        return {
            "status": "unconfigured",
            "enabled": None,
            "revision": None,
            "updated_at": None,
            "updated_by": None,
            "console_url": console_url,
        }
    path = Path(raw_path)
    try:
        if not path.is_file():
            return {
                "status": "unavailable",
                "enabled": None,
                "revision": None,
                "updated_at": None,
                "updated_by": None,
                "console_url": console_url,
            }
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, Mapping) or type(data.get("enabled")) is not bool:
            raise ValueError("invalid policy")
        return {
            "status": "available",
            "enabled": data["enabled"],
            "revision": data.get("revision"),
            "updated_at": data.get("updated_at"),
            "updated_by": data.get("updated_by"),
            "console_url": console_url,
        }
    except (OSError, ValueError):
        return {
            "status": "unavailable",
            "enabled": None,
            "revision": None,
            "updated_at": None,
            "updated_by": None,
            "console_url": console_url,
        }


def _read_export_rows(xlsx_path: Path) -> list[dict[str, Any]]:
    wb = load_workbook(xlsx_path, read_only=True, data_only=False)
    try:
        ws = wb.worksheets[0]
        rows_iter = iter(ws.iter_rows(values_only=True))
        header_row = next(rows_iter, None)
        if not header_row:
            raise StateError("SOURCE_EXPORT_INVALID")
        headers = tuple(str(cell or "").strip() for cell in header_row)
        if headers == RAW_HEADERS:
            mapping = RAW_TO_EN
        elif headers == EN_HEADERS:
            mapping = {col: col for col in EN_HEADERS}
        else:
            raise StateError("SOURCE_EXPORT_INVALID")
        out: list[dict[str, Any]] = []
        for values in rows_iter:
            if not any(value is not None and str(value).strip() != "" for value in values):
                continue
            raw_dict = dict(zip(headers, values))
            en_row = {en_key: raw_dict.get(src_key) for src_key, en_key in mapping.items()}
            out.append(en_row)
        return out
    finally:
        wb.close()


def _normalize_api_player(item: Mapping[str, Any]) -> dict[str, Any]:
    """把 /api/players 记录整理为与 25 列一致的字段字典，供全量导出补充或纯 API 假数据使用。"""
    def join_list(val: Any) -> str:
        if isinstance(val, (list, tuple)):
            return ", ".join(str(x).strip() for x in val if str(x or "").strip())
        return str(val or "").strip()

    row: dict[str, Any] = {
        "FUTBIN ID": extract_player_futbin_id(item),
        "name": item.get("name") or item.get("common_name") or "",
        "Version": item.get("rare_type_name") or item.get("version") or item.get("Version") or "",
        "Club": item.get("club_name") if "club_name" in item else item.get("Club"),
        "League": item.get("league_name") if "league_name" in item else item.get("League"),
        "Nation": item.get("nation_name") if "nation_name" in item else item.get("Nation"),
        "AlternativePositions": item.get("pos_all") if "pos_all" in item else item.get("AlternativePositions"),
        "Position": item.get("pos_role") or item.get("position") or item.get("Position"),
        "Rating": item.get("rating") if "rating" in item else item.get("Rating"),
        "PAC": item.get("pac") if "pac" in item else item.get("PAC"),
        "SHO": item.get("sho") if "sho" in item else item.get("SHO"),
        "PAS": item.get("pas") if "pas" in item else item.get("PAS"),
        "DRI": item.get("dri") if "dri" in item else item.get("DRI"),
        "DEF": item.get("def") if "def" in item else item.get("DEF"),
        "PHY": item.get("phy") if "phy" in item else item.get("PHY"),
        "PlayStyle": join_list(item.get("playstyles")) if "playstyles" in item else item.get("PlayStyle"),
        "PlayStyle+": join_list(item.get("playstyles_plus")) if "playstyles_plus" in item else item.get("PlayStyle+"),
        "playerid": str(item.get("playerid") or "").strip(),
        "resource_id": str(item.get("resource_id") or "").strip(),
    }
    for optional_key in ("IS", "Player_Height", "Foot", "Skills", "WeakFoot"):
        if optional_key in item and item[optional_key] is not None:
            row[optional_key] = item[optional_key]
    return {key: value for key, value in row.items() if value is not None}


def _load_source_players(settings: Settings, source_client: Any = None) -> dict[str, Any]:
    """从已批准 8001 只读源加载完整球员属性 + EA 卡号，严格检测重复 FUTBIN ID。"""
    if settings.source_transport == "http_unverified":
        raise StateError("SOURCE_TRANSPORT_UNVERIFIED")
    source = source_client or player_client(settings)
    try:
        dataset = source.list_players(all=True, per_page=200)
    except (PlayerDatabaseError, RuntimeError, ValueError) as exc:
        raise StateError("PLAYER_DATABASE_UNAVAILABLE") from exc
    if dataset.total != len(dataset.items) or dataset.total > settings.max_candidates:
        raise StateError("SOURCE_PAGE_INCOMPLETE")

    by_futbin: dict[str, list[dict[str, Any]]] = defaultdict(list)
    version_counts: Counter[str] = Counter()
    version_display: dict[str, str] = {}
    for card in dataset.items:
        normalized = _normalize_api_player(card)
        fid = str(normalized.get("FUTBIN ID") or "").strip()
        if not fid:
            continue
        by_futbin[fid].append(normalized)
        ver = str(normalized.get("Version") or "").strip()
        if ver:
            vkey = ver.casefold()
            version_counts[vkey] += 1
            version_display.setdefault(vkey, ver)

    export_used = False
    if hasattr(source, "export_players") and callable(source.export_players):
        with tempfile.TemporaryDirectory(prefix="fc27-dyn-src-") as tmpdir:
            dest = Path(tmpdir) / "players.xlsx"
            try:
                source.export_players(None, dest)
                export_rows = _read_export_rows(dest)
                export_used = True
            except StateError:
                raise
            except (PlayerDatabaseError, OSError, ValueError, RuntimeError) as exc:
                raise StateError("SOURCE_EXPORT_FAILED") from exc
        export_by_fid: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in export_rows:
            fid = extract_player_futbin_id(row)
            if fid:
                export_by_fid[fid].append(row)
        for fid, matches in export_by_fid.items():
            if len(matches) == 1 and len(by_futbin.get(fid, [])) == 1:
                merged = {**by_futbin[fid][0], **{k: v for k, v in matches[0].items() if v is not None}}
                by_futbin[fid][0] = merged
            elif fid not in by_futbin:
                by_futbin[fid].extend(matches)

    available_versions = sorted(
        [{"version": version_display[vkey], "source_count": count} for vkey, count in version_counts.items()],
        key=lambda item: (-item["source_count"], item["version"].casefold()),
    )
    return {
        "by_futbin": dict(by_futbin),
        "source_total": int(dataset.total),
        "export_used": export_used,
        "available_versions": available_versions,
    }


def _extract_prop_value(prop: Mapping[str, Any]) -> Any:
    kind = int(prop.get("input_type") or 0)
    default = prop.get("default") or {}
    pvs_by_id = {str(pv.get("id")): str(pv.get("name") or "").strip() for pv in prop.get("pvs") or []}
    if kind == 4:
        val = default.get("monodromy")
        return "" if _missing(val) else str(val).strip()
    if kind == 2:
        checked = default.get("checked_item")
        if checked not in (None, "", 0, "0") and str(checked) in pvs_by_id:
            return pvs_by_id[str(checked)]
        custom = default.get("monodromy")
        if _missing(custom):
            custom = prop.get("custom")
        return "" if _missing(custom) else str(custom).strip()
    if kind == 3:
        checked = default.get("checked_item")
        if not isinstance(checked, list):
            return []
        return [pvs_by_id[str(item)] for item in checked if str(item) in pvs_by_id]
    return ""


def _values_equal(kind: int, value_type: int, current: Any, target: Any) -> bool:
    if kind == 3:
        cur_set = {str(x).strip() for x in (current or []) if str(x or "").strip()}
        tgt_set = {str(x).strip() for x in _values(target) if str(x or "").strip()}
        return cur_set == tgt_set
    if kind == 4 and value_type == 2:
        if _missing(current) and _missing(target):
            return True
        try:
            return Decimal(str(current).strip()) == Decimal(str(target).strip())
        except (InvalidOperation, ValueError):
            return str(current).strip() == str(target).strip()
    cur_text = "" if _missing(current) else str(current).strip()
    tgt_text = "" if _missing(target) else str(target).strip()
    try:
        return Decimal(cur_text) == Decimal(tgt_text)
    except (InvalidOperation, ValueError):
        return cur_text == tgt_text


def _format_display_value(value: Any) -> str:
    if isinstance(value, list):
        return ", ".join(str(x) for x in value) if value else "—"
    if _missing(value):
        return "—"
    return str(value).strip()


def _compute_next_title(live_title: str, source_row: Mapping[str, Any], version: str) -> str:
    parts = live_title.split("/")
    if len(parts) < 4:
        return live_title
    if not parts[1].strip().isdecimal():
        return live_title
    if parts[3].strip().casefold() != version.strip().casefold():
        return live_title
    new_rating = _text(source_row["Rating"]) if not _missing(source_row.get("Rating")) else parts[1].strip()
    raw_pos = _text(source_row["Position"]) if not _missing(source_row.get("Position")) else parts[2].strip()
    if "+" in parts[2]:
        new_pos = raw_pos
    else:
        new_pos = raw_pos.rstrip("+").strip() or raw_pos
    rebuilt = [parts[0], new_rating, new_pos, *parts[3:]]
    return "/".join(rebuilt)


def _extract_extend_map(row: Mapping[str, Any]) -> dict[str, Any]:
    entries = (row.get("more") or {}).get("extend") or []
    return {str(entry.get("key")): entry.get("value") for entry in entries if isinstance(entry, Mapping) and "key" in entry}


def _protected_snapshot(row: Mapping[str, Any]) -> dict[str, Any]:
    extend = _extract_extend_map(row)
    tid = row.get("tid", [])
    if isinstance(tid, str):
        tid = [part.strip() for part in tid.split(",") if part.strip()]
    elif isinstance(tid, (list, tuple)):
        tid = [str(part) for part in tid]
    return {
        "price": row.get("price"),
        "discount": row.get("discount"),
        "tid": sorted(str(x) for x in tid),
        "is_rec": row.get("is_rec"),
        "status": row.get("status"),
        "auto_off": row.get("auto_off"),
        "is_put": row.get("is_put"),
        "extend": {key: extend.get(key) for key in PROTECTED_EXTEND_KEYS if key in extend},
    }


def _assert_protected_unchanged(before_row: Mapping[str, Any], after_row: Mapping[str, Any]) -> None:
    before = _protected_snapshot(before_row)
    after = _protected_snapshot(after_row)
    for field in PROTECTED_TOP_FIELDS:
        if not _equivalent(after[field], before[field]):
            raise StateError(f"PROTECTED_FIELD_CHANGED:{field}")
    if set(before["extend"]) != set(after["extend"]):
        raise StateError("PROTECTED_FIELD_CHANGED:extend")
    for key, val in before["extend"].items():
        if _missing(val) and _missing(after["extend"].get(key)):
            continue
        if not _equivalent(after["extend"].get(key), val):
            raise StateError(f"PROTECTED_FIELD_CHANGED:extend.{key}")


def build_dynamic_model_update(
    live_model: Mapping[str, Any],
    source_row: Mapping[str, Any],
) -> dict[str, Any]:
    """对比实时后台模型与 8001 数据站行，生成最小安全更新体（仅 title 与 more.baseprop/is_score）。"""
    more = live_model.get("more")
    if not isinstance(more, Mapping) or not isinstance(more.get("baseprop"), list):
        raise StateError("MODEL_BASEPROP_MISSING")
    live_props = more["baseprop"]
    by_name = {str(prop.get("name") or ""): prop for prop in live_props if isinstance(prop, Mapping)}
    if "Version" not in by_name:
        raise StateError("MODEL_VERSION_PROP_MISSING")

    live_version = str(_extract_prop_value(by_name["Version"]) or "").strip()
    source_version = str(source_row.get("Version") or "").strip()
    if not live_version or not source_version or live_version.casefold() != source_version.casefold():
        raise StateError("VERSION_MISMATCH")

    live_title = str(live_model.get("title") or "").strip()
    title_parts = live_title.split("/")
    if len(title_parts) >= 4 and title_parts[3].strip() and title_parts[3].strip().casefold() != source_version.casefold():
        raise StateError("TITLE_VERSION_MISMATCH")

    updated_more = deepcopy(dict(more))
    updated_props = updated_more["baseprop"]
    changes: list[dict[str, Any]] = []
    full_comparison: list[dict[str, Any]] = []

    for idx, template in enumerate(updated_props):
        prop_name = str(template.get("name") or "")
        col_name = SYNCED_ATTRIBUTE_COLUMNS.get(prop_name)
        if not col_name:
            continue
        if col_name not in source_row:
            continue
        raw_target = source_row.get(col_name)
        kind = int(template.get("input_type") or 0)
        value_type = int(template.get("value_type") or 1)
        if kind != 3 and _missing(raw_target):
            continue
        current_val = _extract_prop_value(template)
        target_display = _values(raw_target) if kind == 3 else str(raw_target).strip()
        is_same = _values_equal(kind, value_type, current_val, raw_target)
        full_comparison.append({
            "field": prop_name,
            "before": _format_display_value(current_val),
            "after": _format_display_value(target_display),
            "changed": not is_same,
        })
        if is_same:
            continue

        selected, direct = _selected(template, raw_target)
        prop = deepcopy(dict(template))
        multiple = isinstance(selected, list)
        prop["default"] = {
            "checked_item": selected,
            "price": [0] * len(selected) if multiple else "0",
            "monodromy": direct,
        }
        for key in ("base", "custom", "monodromy", "index", "price"):
            prop.pop(key, None)
        if kind == 4:
            prop["monodromy"] = float(direct) if value_type == 2 else direct
            if isinstance(prop["monodromy"], float) and prop["monodromy"].is_integer():
                prop["monodromy"] = int(prop["monodromy"])
        else:
            prop["base"] = selected
            prop["custom"] = direct
        chosen = set(selected if multiple else [selected])
        for pv in prop.get("pvs") or []:
            pv["checked"] = pv.get("id") in chosen
        updated_props[idx] = prop
        changes.append({
            "field": prop_name,
            "before": _format_display_value(current_val),
            "after": _format_display_value(target_display),
        })

    # 同步 extend.is_score（若存在且 IS 变化），严格不碰价格/系数/折扣等受保护扩展项
    if "IS" in source_row and not _missing(source_row.get("IS")):
        entries = updated_more.get("extend")
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict) and entry.get("key") == "is_score":
                    new_is = _number(source_row.get("IS"), "IS")
                    if not _equivalent(entry.get("value"), new_is):
                        entry["value"] = new_is
                    break

    next_title = _compute_next_title(live_title, source_row, source_version)
    title_changed = next_title != live_title
    if title_changed:
        changes.insert(0, {"field": "title", "before": live_title, "after": next_title})

    return {
        "version": source_version,
        "live_title": live_title,
        "next_title": next_title,
        "title_changed": title_changed,
        "changes": changes,
        "full_comparison": full_comparison,
        "updated_more": updated_more,
        "has_changes": bool(changes),
    }


def _validate_dynamic_readback(
    expected_title: str,
    expected_more: Mapping[str, Any],
    expected_icon: int | None,
    before_model: Mapping[str, Any],
    after_model: Mapping[str, Any],
) -> None:
    if str(after_model.get("title") or "").strip() != expected_title.strip():
        raise StateError("DYNAMIC_READBACK_MISMATCH:title")
    if expected_icon is not None and not _equivalent(after_model.get("icon"), expected_icon):
        raise StateError("DYNAMIC_READBACK_MISMATCH:icon")
    _assert_protected_unchanged(before_model, after_model)

    actual_more = after_model.get("more")
    if not isinstance(actual_more, Mapping):
        raise StateError("DYNAMIC_READBACK_MISMATCH:more")
    actual_props = {str(p.get("name")): p for p in actual_more.get("baseprop") or [] if isinstance(p, Mapping)}
    for expected in expected_more.get("baseprop") or []:
        name = str(expected.get("name") or "")
        actual = actual_props.get(name)
        if not actual:
            raise StateError(f"DYNAMIC_READBACK_MISMATCH:{name}")
        kind = int(expected.get("input_type") or 0)
        value_type = int(expected.get("value_type") or 1)
        exp_val = _extract_prop_value(expected)
        act_val = _extract_prop_value(actual)
        if not _values_equal(kind, value_type, act_val, exp_val):
            raise StateError(f"DYNAMIC_READBACK_MISMATCH:{name}")


def _title_matches_versions(title: str, tracked_cf: set[str]) -> str | None:
    parts = [part.strip() for part in str(title or "").split("/")]
    if len(parts) >= 4 and parts[3].casefold() in tracked_cf:
        return parts[3]
    return None


def _is_listed_model(row: ExistingModelRow) -> bool:
    return row.status == 1


def prepare_dynamic_update_plan(
    settings: Settings,
    repository: Repository,
    client: Any,
    owner: str,
    *,
    tracked_versions: Sequence[str] | None = None,
    image_refresh: bool | None = None,
    selected_model_ids: Sequence[Any] | None = None,
    source_client: Any = None,
    ttl_seconds: int = DYNAMIC_PREVIEW_TTL_SECONDS,
) -> dict[str, Any]:
    """拉取 8001 数据站与后台在售模型，生成只读差异清单；有可写项时保存冻结计划。"""
    if not getattr(client, "authenticated", False):
        raise StateError("AUTH_REQUIRED")
    config = get_dynamic_config(settings, repository)
    versions = _normalize_versions(list(tracked_versions)) if tracked_versions is not None else config["tracked_versions"]
    refresh_images = config["auto_image_refresh"] if image_refresh is None else bool(image_refresh)
    if not versions:
        raise StateError("DYNAMIC_VERSIONS_EMPTY")

    source_data = _load_source_players(settings, source_client=source_client)
    by_futbin = source_data["by_futbin"]

    adapter = AdminAdapter(client, state_root=settings.data_root / "admin_state" / "shared", write_enabled=False)
    raw_models = adapter.list_all_models()
    all_models = [ExistingModelRow.from_mapping(row) for row in raw_models]
    listed_models = [row for row in all_models if _is_listed_model(row)]

    admin_futbin_counts = Counter(row.futbin_id for row in all_models if row.futbin_id)
    tracked_cf = {v.casefold() for v in versions}

    # 统计每个版本在后台的已上架模型数，方便前端版本选择器显示
    listed_version_counts: Counter[str] = Counter()
    for row in listed_models:
        matches = by_futbin.get(row.futbin_id, [])
        if len(matches) == 1:
            ver = str(matches[0].get("Version") or "").strip()
            if ver:
                listed_version_counts[ver.casefold()] += 1
    available_versions = sorted(
        [
            {**entry, "listed_model_count": listed_version_counts.get(entry["version"].casefold(), 0)}
            for entry in source_data["available_versions"]
        ],
        key=lambda item: (-item["listed_model_count"], -item["source_count"], item["version"].casefold()),
    )

    # 筛选命中的已上架模型：按 8001 跟踪版本 FUTBIN ID 命中，或按标题版本段命中（用于抓出缺 FUTBIN / 版本冲突模型）
    candidate_models: list[ExistingModelRow] = []
    seen_model_ids: set[int] = set()
    for row in listed_models:
        in_source_tracked = any(
            str(src.get("Version") or "").strip().casefold() in tracked_cf
            for src in by_futbin.get(row.futbin_id, [])
        )
        title_ver = _title_matches_versions(row.title, tracked_cf)
        if in_source_tracked or title_ver is not None:
            if row.model_id not in seen_model_ids:
                seen_model_ids.add(row.model_id)
                candidate_models.append(row)

    ready_items: list[dict[str, Any]] = []
    conflict_items: list[dict[str, Any]] = []
    unchanged_count = 0

    for row in candidate_models:
        fid = str(row.futbin_id or "").strip()
        base_entry = {
            "model_id": row.model_id,
            "futbin_id": fid,
            "title": row.title,
            "version": _title_matches_versions(row.title, tracked_cf) or "",
        }
        if not fid or not re.fullmatch(r"[1-9][0-9]*", fid):
            conflict_items.append({**base_entry, "status": "conflict", "reason": "FUTBIN_ID_MISSING"})
            continue
        if admin_futbin_counts[fid] > 1:
            conflict_items.append({**base_entry, "status": "conflict", "reason": "AMBIGUOUS_MODEL_FUTBIN_ID"})
            continue
        source_matches = by_futbin.get(fid, [])
        if not source_matches:
            conflict_items.append({**base_entry, "status": "conflict", "reason": "SOURCE_CARD_NOT_FOUND"})
            continue
        if len(source_matches) > 1:
            conflict_items.append({**base_entry, "status": "conflict", "reason": "AMBIGUOUS_SOURCE_FUTBIN_ID"})
            continue
        source_row = source_matches[0]
        base_entry["version"] = str(source_row.get("Version") or base_entry["version"]).strip()

        try:
            live_model = client.get_model(row.model_id)
        except (AdminHttpError, AdminContractError, OSError) as exc:
            conflict_items.append({**base_entry, "status": "conflict", "reason": f"ADMIN_READ_FAILED:{type(exc).__name__}"})
            continue
        if (extract_model_id(live_model) != row.model_id
                or extract_futbin_id(live_model) != fid
                or str(live_model.get("gid")) != "1327"
                or str(live_model.get("cid")) != "9627"):
            conflict_items.append({**base_entry, "status": "conflict", "reason": "MODEL_IDENTITY_CHANGED"})
            continue

        try:
            diff = build_dynamic_model_update(live_model, source_row)
        except (StateError, ValueError) as exc:
            conflict_items.append({**base_entry, "status": "conflict", "reason": str(exc)})
            continue

        if not diff["has_changes"]:
            unchanged_count += 1
            continue

        player_id = str(source_row.get("playerid") or "").strip()
        resource_id = str(source_row.get("resource_id") or "").strip()
        ea_valid = all(re.fullmatch(r"[1-9][0-9]{0,11}", v) for v in (player_id, resource_id))
        ready_items.append({
            "model_id": row.model_id,
            "futbin_id": fid,
            "version": diff["version"],
            "title_before": diff["live_title"],
            "title_after": diff["next_title"],
            "title_changed": diff["title_changed"],
            "icon_before": live_model.get("icon"),
            "changes": diff["changes"],
            "full_comparison": diff["full_comparison"],
            "image_refresh_planned": bool(refresh_images),
            "player_id": player_id if ea_valid else "",
            "resource_id": resource_id if ea_valid else "",
            "image_ready": bool(refresh_images and ea_valid),
            "image_warning": "" if (not refresh_images or ea_valid) else "EA_CARD_ID_MISSING",
            "live_digest": digest({
                "title": diff["live_title"],
                "icon": live_model.get("icon"),
                "more": live_model.get("more"),
            }),
            "source_row": source_row,
            "status": "ready",
        })

    if selected_model_ids is not None:
        if not isinstance(selected_model_ids, list) or any(type(mid) is not int or mid < 1 for mid in selected_model_ids):
            raise StateError("DYNAMIC_SELECTION_INVALID")
        chosen_set = set(selected_model_ids)
        ready_items = [item for item in ready_items if item["model_id"] in chosen_set]

    # 校验是否存在全局未决锁
    scope_ids = [item["futbin_id"] for item in ready_items]
    blockers: list[str] = []
    if scope_ids:
        legacy = repository.legacy_blocks(scope_ids)
        if legacy:
            blockers.append("LEGACY_UNRESOLVED")
        with repository.connection() as db:
            active_rows = db.execute(
                "SELECT futbin_id, execution_id FROM active_scope WHERE futbin_id IN ("
                + ",".join("?" for _ in scope_ids) + ")",
                tuple(scope_ids),
            ).fetchall()
        if active_rows:
            blockers.append("UNRESOLVED_IMPORT")

    summary = {
        "tracked_versions": versions,
        "listed_matched": len(candidate_models),
        "ready_count": len(ready_items),
        "conflict_count": len(conflict_items),
        "unchanged_count": unchanged_count,
        "image_refresh_count": sum(1 for item in ready_items if item["image_refresh_planned"]),
        "source_total": source_data["source_total"],
        "export_used": source_data["export_used"],
        "checked_at": now(),
    }

    saved_plan = None
    if ready_items:
        plan_payload = {
            "kind": "dynamic_updates",
            "config_revision": config["revision"],
            "tracked_versions": versions,
            "image_refresh": refresh_images,
            "scope_ids": scope_ids,
            "items": ready_items,
            "conflicts": conflict_items,
            "summary": summary,
            "blockers": blockers,
            "available_versions": available_versions,
        }
        saved_plan = repository.save_plan(owner, plan_payload, ttl_seconds=ttl_seconds)

    repository.audit(owner, "dynamic_update_plan_prepared", saved_plan["plan_id"] if saved_plan else "no_changes", summary)
    return {
        "plan_id": saved_plan["plan_id"] if saved_plan else None,
        "plan_digest": saved_plan["plan_digest"] if saved_plan else None,
        "expires_at": saved_plan["expires_at"] if saved_plan else None,
        "config_revision": config["revision"],
        "tracked_versions": versions,
        "image_refresh": refresh_images,
        "summary": summary,
        "items": [_public_plan_item(item) for item in ready_items],
        "conflicts": conflict_items,
        "blockers": blockers,
        "available_versions": available_versions,
    }


def _public_plan_item(item: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in item.items() if key not in {"source_row"}}


def _fetch_and_upload_image(
    settings: Settings,
    client: Any,
    execution_id: str,
    item: Mapping[str, Any],
) -> dict[str, Any]:
    """获取 FUT.GG 完整卡图、压缩为 PNG/WebP 并单次 POST 上传。"""
    if not item.get("image_refresh_planned"):
        return {"attempted": False, "status": "disabled"}
    player_id = str(item.get("player_id") or "")
    resource_id = str(item.get("resource_id") or "")
    if not player_id or not resource_id:
        return {"attempted": False, "status": "ea_id_missing", "reason": "EA_CARD_ID_MISSING"}
    try:
        raw_bytes, events = fetch_dynamic_card_image(player_id, resource_id)
        encoded, (width, height) = encode_card_image(raw_bytes, "png", settings.image_output_format)
    except (CardFetchError, StateError) as exc:
        events = exc.events if isinstance(exc, CardFetchError) else []
        return {"attempted": True, "status": "fetch_failed", "reason": str(exc), "fetch_events": events}

    staging_dir = settings.data_root / "dynamic_updates" / execution_id
    staging_dir.mkdir(parents=True, exist_ok=True)
    img_path = staging_dir / f"{item['futbin_id']}.{settings.image_output_format}"
    img_path.write_bytes(encoded)
    sha256 = hashlib.sha256(encoded).hexdigest()
    try:
        uploaded = upload_image(client, img_path)
    except ImageUploadNotStarted as exc:
        return {
            "attempted": True,
            "status": "upload_precheck_failed",
            "reason": str(exc),
            "fetch_events": events,
        }
    except ImageUploadError as exc:
        # 已发出上传 POST 但结果未知：向上抛出并锁任务，不重传
        raise ImageUploadError(str(exc), diagnostic=getattr(exc, "diagnostic", None)) from None
    return {
        "attempted": True,
        "status": "uploaded",
        "attachment_id": uploaded["attachment_id"],
        "url": uploaded.get("url") or "",
        "size": len(encoded),
        "width": width,
        "height": height,
        "sha256": sha256,
        "fetch_events": events,
    }


def execute_dynamic_update_plan(
    settings: Settings,
    repository: Repository,
    client: Any,
    execution_id: str,
    plan: Mapping[str, Any],
    should_stop: Callable[[], bool] | None = None,
    *,
    trigger: str = "manual",
    schedule_date: str | None = None,
    recheck_source: bool = False,
    recovered_images: Mapping[int, dict] | None = None,
    uploaded_only: bool = False,
) -> dict[str, Any]:
    """逐模型写回动态球员属性、标题与卡图，每条写后强制读回核验并记录回执。"""
    if not settings.can_write_dynamic_updates or (settings.data_root / "STOP_WRITES").exists():
        raise StateError("WRITE_DISABLED")
    if not getattr(client, "authenticated", False):
        raise StateError("AUTH_REQUIRED")
    if plan.get("kind") != "dynamic_updates":
        raise StateError("PLAN_BLOCKED")

    started_at = now()
    repository.set_execution(execution_id, "running", "dynamic_update_started", {
        "trigger": trigger,
        "tracked_versions": plan.get("tracked_versions") or [],
        "count": len(plan.get("items") or []),
    })

    items = list(plan.get("items") or [])
    conflicts = list(plan.get("conflicts") or [])
    receipt_items: list[dict[str, Any]] = [
        {
            "model_id": c.get("model_id"),
            "futbin_id": c.get("futbin_id"),
            "version": c.get("version"),
            "title_before": c.get("title"),
            "title_after": c.get("title"),
            "status": "skipped_conflict",
            "reason": c.get("reason") or "CONFLICT",
            "changes": [],
        }
        for c in conflicts
    ]

    verified_count = 0
    image_updated_count = 0
    no_change_count = 0
    unknown_count = 0
    failed_count = 0
    stopped = False
    image_access_error = ""
    current_source = None
    source_error = None
    if recheck_source:
        try:
            current_source = _load_source_players(settings)["by_futbin"]
        except StateError as exc:
            source_error = exc

    for item in items:
        model_id = int(item["model_id"])
        fid = str(item["futbin_id"])
        if should_stop and should_stop():
            stopped = True
            repository.set_execution_item(execution_id, model_id, "not_started")
            receipt_items.append({
                "model_id": model_id, "futbin_id": fid, "version": item.get("version"),
                "title_before": item.get("title_before"), "title_after": item.get("title_before"),
                "status": "not_started", "reason": "STOPPED", "changes": [],
            })
            continue

        # 1. 写前实时重读并校验身份与最新差异
        try:
            if source_error:
                raise source_error
            source_row = item["source_row"]
            if current_source is not None:
                matches = current_source.get(fid, [])
                reviewed_fields = set(SYNCED_ATTRIBUTE_COLUMNS.values()) | {"Version", "FUTBIN ID", "IS"}
                if item["image_refresh_planned"]:
                    reviewed_fields.update(("playerid", "resource_id"))
                if len(matches) != 1 or any(matches[0].get(k) != source_row.get(k) for k in reviewed_fields):
                    raise StateError("DYNAMIC_SOURCE_CHANGED")
            live_before = client.get_model(model_id)
            if (extract_model_id(live_before) != model_id
                    or extract_futbin_id(live_before) != fid
                    or str(live_before.get("gid")) != "1327"
                    or str(live_before.get("cid")) != "9627"):
                raise StateError("MODEL_IDENTITY_CHANGED")
            fresh_diff = build_dynamic_model_update(live_before, source_row)
            if (recheck_source and fresh_diff["has_changes"]
                    and (not _is_listed_model(ExistingModelRow.from_mapping(live_before))
                         or fresh_diff["changes"] != item["changes"] or fresh_diff["next_title"] != item["title_after"]
                         or (item["image_refresh_planned"] and live_before.get("icon") != item["icon_before"]))):
                raise StateError("DYNAMIC_MODEL_CHANGED")
        except (StateError, ValueError, AdminHttpError, AdminContractError, OSError) as exc:
            failed_count += 1
            repository.set_execution_item(execution_id, model_id, "not_started",
                                          after={"error": str(exc)})
            receipt_items.append({
                "model_id": model_id, "futbin_id": fid, "version": item.get("version"),
                "title_before": item.get("title_before"), "title_after": item.get("title_before"),
                "status": "failed", "reason": str(exc), "changes": [],
            })
            continue

        if not fresh_diff["has_changes"]:
            no_change_count += 1
            repository.set_execution_item(execution_id, model_id, "verified_no_change",
                                          before={"title": fresh_diff["live_title"], "icon": live_before.get("icon")},
                                          after={"title": fresh_diff["live_title"], "icon": live_before.get("icon")})
            receipt_items.append({
                "model_id": model_id, "futbin_id": fid, "version": fresh_diff["version"],
                "title_before": fresh_diff["live_title"], "title_after": fresh_diff["live_title"],
                "icon_before": live_before.get("icon"), "icon_after": live_before.get("icon"),
                "status": "verified_no_change", "reason": "ALREADY_UP_TO_DATE", "changes": [],
            })
            continue

        # 2. 若启用自动换图：拉取 FUT.GG 卡图 + 压缩 + 单次 POST 上传
        image_result: dict[str, Any] = {"attempted": False, "status": "disabled"}
        try:
            image_result = (recovered_images or {}).get(model_id)
            if image_result is None and uploaded_only:
                image_result = {"attempted": False, "status": "awaiting_card", "reason": "AWAITING_FULL_CARD"}
            if image_result is None and image_access_error and item.get("image_refresh_planned"):
                image_result = {"attempted": False, "status": "fetch_failed", "reason": "AWAITING_FULL_CARD", "fetch_events": [image_access_error]}
            if image_result is None:
                image_result = _fetch_and_upload_image(settings, client, execution_id, item)
                # A rotating proxy loses one exit, not the whole batch: keep trying
                # the remaining cards on fresh exits. Only cooldown/unreachable
                # channels stop the round.
                if image_result.get("reason") in {"FUTGG_DIRECT_BLOCKED", "FUTGG_PAUSED", "FUTGG_PROXY_UNAVAILABLE"}:
                    image_access_error = image_result["reason"]
        except ImageUploadError as exc:
            unknown_count += 1
            repository.set_execution_item(execution_id, model_id, "unknown",
                                          before={"title": fresh_diff["live_title"], "icon": live_before.get("icon")},
                                          after={"phase": "image_upload", "error": str(exc)})
            receipt_items.append({
                "model_id": model_id, "futbin_id": fid, "version": fresh_diff["version"],
                "title_before": fresh_diff["live_title"], "title_after": fresh_diff["next_title"],
                "icon_before": live_before.get("icon"), "icon_after": None,
                "status": "unknown", "reason": str(exc), "changes": fresh_diff["changes"],
            })
            break

        if item.get("image_refresh_planned") and image_result.get("status") != "uploaded":
            reason = str(image_result.get("reason") or image_result.get("status"))
            failed_count += 1
            repository.set_execution_item(execution_id, model_id, "not_started", after={"error": reason})
            receipt_items.append({
                "model_id": model_id, "futbin_id": fid, "version": item["version"],
                "title_before": fresh_diff["live_title"], "title_after": fresh_diff["live_title"],
                "status": "failed", "reason": reason, "changes": [], "image_result": image_result,
            })
            continue
        new_icon = image_result.get("attachment_id") if image_result.get("status") == "uploaded" else None
        edit_payload: dict[str, Any] = {
            "title": fresh_diff["next_title"],
            "more": fresh_diff["updated_more"],
        }
        if new_icon is not None:
            edit_payload["icon"] = new_icon

        before_record = {
            "title": fresh_diff["live_title"],
            "icon": live_before.get("icon"),
            "changes": fresh_diff["changes"],
        }
        repository.set_execution_item(execution_id, model_id, "dispatch_intent", before=before_record)

        # 3. 执行单次窄写并立即读回核验
        try:
            for attempt in range(31):
                with shared_price_lock() as acquired:
                    if acquired:
                        latest = client.get_model(model_id)
                        if (extract_model_id(latest) != model_id or extract_futbin_id(latest) != fid
                                or not _is_listed_model(ExistingModelRow.from_mapping(latest))
                                or latest.get("title") != live_before.get("title")
                                or latest.get("icon") != live_before.get("icon")):
                            raise StateError("DYNAMIC_MODEL_CHANGED")
                        locked_diff = build_dynamic_model_update(latest, source_row)
                        if locked_diff["changes"] != fresh_diff["changes"]:
                            raise StateError("DYNAMIC_MODEL_CHANGED")
                        edit_payload["more"] = locked_diff["updated_more"]
                        edit_model_dynamic_attributes(client, edit_payload, latest)
                        live_after = client.get_model(model_id)
                        _validate_dynamic_readback(
                            locked_diff["next_title"], locked_diff["updated_more"], new_icon, latest, live_after,
                        )
                        break
                if attempt == 30 or (should_stop and should_stop()):
                    raise StateError("PRICE_LOCK_BUSY")
                time.sleep(1)
        except (StateError, ValueError, AdminHttpError, AdminContractError, OSError) as exc:
            unknown_count += 1
            repository.set_execution_item(execution_id, model_id, "unknown",
                                          before=before_record,
                                          after={"phase": "model_edit_or_readback", "error": str(exc),
                                                 "uploaded_icon": new_icon})
            receipt_items.append({
                "model_id": model_id, "futbin_id": fid, "version": fresh_diff["version"],
                "title_before": fresh_diff["live_title"], "title_after": fresh_diff["next_title"],
                "icon_before": live_before.get("icon"), "icon_after": new_icon,
                "status": "unknown", "reason": str(exc), "changes": fresh_diff["changes"],
                "image_result": image_result,
            })
            break

        if new_icon is not None:
            staged = settings.data_root / "dynamic_updates" / execution_id / f"{fid}.{settings.image_output_format}"
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                pass  # The daily retention pass also handles staged files.
        verified_count += 1
        if new_icon is not None:
            image_updated_count += 1
        item_status = "verified" if (not item.get("image_refresh_planned") or new_icon is not None) else "verified_no_image"
        after_record = {
            "title": live_after.get("title"),
            "icon": live_after.get("icon"),
            "image_result": image_result,
        }
        repository.set_execution_item(execution_id, model_id, "verified", before=before_record, after=after_record)
        receipt_items.append({
            "model_id": model_id,
            "futbin_id": fid,
            "version": fresh_diff["version"],
            "title_before": fresh_diff["live_title"],
            "title_after": str(live_after.get("title") or fresh_diff["next_title"]),
            "icon_before": live_before.get("icon"),
            "icon_after": live_after.get("icon"),
            "status": item_status,
            "reason": "" if item_status == "verified" else str(image_result.get("reason") or image_result.get("status")),
            "changes": fresh_diff["changes"],
            "image_result": image_result,
        })

    if unknown_count > 0:
        final_status = "needs_reconcile"
        release_scope = False
    elif stopped:
        final_status = "stopped"
        release_scope = True
    elif failed_count > 0 and verified_count == 0:
        final_status = "failed"
        release_scope = True
    elif failed_count > 0:
        final_status = "partial_readback"
        release_scope = True
    else:
        final_status = "completed_readback"
        release_scope = True

    summary = {
        "scanned": int((plan.get("summary") or {}).get("listed_matched") or len(items) + len(conflicts)),
        "planned": len(items),
        "verified": verified_count,
        "image_updated": image_updated_count,
        "no_change": no_change_count,
        "skipped_conflict": len(conflicts),
        "failed": failed_count,
        "unknown": unknown_count,
        "stopped": stopped,
    }
    repository.set_execution(execution_id, final_status, "dynamic_update_finished", summary, release_scope=release_scope)
    receipt = repository.save_dynamic_update_receipt(
        trigger=trigger,
        schedule_date=schedule_date,
        actor=str(plan.get("owner") or "system"),
        status=final_status,
        tracked_versions=list(plan.get("tracked_versions") or []),
        summary=summary,
        items=receipt_items,
        execution_id=execution_id,
        created_at=started_at,
        completed_at=now(),
    )
    return receipt


def recover_rejected_update(settings: Settings, repository: Repository, client: Any,
                            receipt_id: str, *, dry_run: bool, uploaded_only: bool = False) -> dict[str, Any]:
    """Recover an explicit rejected edit on its original scope and uploaded attachments."""
    with collection_lock(settings.data_root / "locks" / "dynamic-update.lock") as acquired:
        if not acquired:
            raise StateError("DYNAMIC_UPDATE_ALREADY_RUNNING")
        receipt = repository.get_dynamic_update_receipt(receipt_id)
        execution_id = receipt["execution_id"]
        owner = receipt["actor"]
        job = repository.get_execution(execution_id, owner)
        plan = repository.get_plan(job["plan_id"], owner)
        if (job["status"] != "needs_reconcile" or plan.get("kind") != "dynamic_updates"
                or receipt["status"] != "needs_reconcile" or plan["execution_id"] != execution_id
                or plan.get("config_revision") != get_dynamic_config(settings, repository)["revision"]):
            raise StateError("DYNAMIC_RECOVERY_SCOPE_CHANGED")
        with repository.connection() as db:
            locked = {row[0] for row in db.execute("SELECT futbin_id FROM active_scope WHERE execution_id=?", (execution_id,))}
        if locked != set(plan["scope_ids"]):
            raise StateError("DYNAMIC_RECOVERY_SCOPE_CHANGED")
        entries = {row["model_id"]: row for row in receipt["items"]}
        reused = {}
        for row in job["items"]:
            mid = row["model_id"]
            result = row.get("after") or {}
            item = row["planned"]
            if row["status"] == "not_started" and result.get("error") == "DYNAMIC_SOURCE_CHANGED":
                continue
            image = (entries.get(mid) or {}).get("image_result") or {}
            if row["status"] == "verified" and image.get("status") == "uploaded":
                live = client.get_model(mid)
                if (extract_model_id(live) != mid or extract_futbin_id(live) != item["futbin_id"]
                        or str(live.get("gid")) != "1327" or str(live.get("cid")) != "9627"
                        or not image.get("attachment_id") or live.get("icon") != image["attachment_id"]
                        or result.get("icon") != image["attachment_id"] or live.get("title") != item["title_after"]
                        or build_dynamic_model_update(live, item["source_row"])["has_changes"]):
                    raise StateError(f"DYNAMIC_RECOVERY_REQUIRES_READBACK:{mid}")
                reused[mid] = image
                continue
            if (row["status"] != "unknown" or result.get("phase") != "model_edit_or_readback"
                    or "code: 0" not in str(result.get("error"))
                    or "msg=请选择游戏！" not in str(result.get("error"))
                    or image.get("status") != "uploaded" or not image.get("attachment_id")
                    or image["attachment_id"] != result.get("uploaded_icon")):
                raise StateError(f"DYNAMIC_RECOVERY_REQUIRES_READBACK:{mid}")
            live = client.get_model(mid)
            if (extract_model_id(live) != mid or extract_futbin_id(live) != item["futbin_id"]
                    or str(live.get("gid")) != "1327" or str(live.get("cid")) != "9627"
                    or live.get("icon") != item["icon_before"] or live.get("title") != item["title_before"]
                    or build_dynamic_model_update(live, item["source_row"])["changes"] != item["changes"]):
                raise StateError(f"DYNAMIC_RECOVERY_REQUIRES_READBACK:{mid}")
            reused[mid] = image
        if dry_run:
            return {"execution_id": execution_id, "models": len(job["items"]), "uploaded_images_to_reuse": len(reused)}
        plan["items"] = sorted(plan["items"], key=lambda item: item["model_id"] not in reused)
        repository.audit(owner, "dynamic_update_recovery", execution_id, {"original_receipt": receipt_id, "reused": sorted(reused)})
        return execute_dynamic_update_plan(settings, repository, client, execution_id, plan,
                                           recheck_source=True, recovered_images=reused, uploaded_only=uploaded_only)


def should_run_scheduled_update(
    settings: Settings,
    repository: Repository,
    utc_now: datetime | None = None,
) -> tuple[bool, str]:
    bj = beijing_now(utc_now)
    date_str = bj.strftime("%Y-%m-%d")
    config = get_dynamic_config(settings, repository)
    if not config["auto_enabled"] or not config["tracked_versions"]:
        return False, date_str
    if (bj.hour, bj.minute) < (int(config["schedule_hour"]), int(config["schedule_minute"])):
        return False, date_str
    if repository.has_scheduled_receipt_for_date(date_str):
        return False, date_str
    return True, date_str


def run_scheduled_dynamic_update(
    settings: Settings,
    repository: Repository,
    client: Any,
    *,
    actor: str = "system-scheduler",
    trigger: str = "scheduled",
    dry_run: bool = False,
    source_client: Any = None,
    utc_now: datetime | None = None,
) -> dict[str, Any]:
    """每日 03:00 北京时间自动执行入口（或 CLI 手动跑）；带文件锁与幂等回执。"""
    bj_date = beijing_now(utc_now).strftime("%Y-%m-%d")
    with collection_lock(settings.data_root / "locks" / "dynamic-update.lock") as acquired:
        if not acquired:
            raise StateError("DYNAMIC_UPDATE_ALREADY_RUNNING")
        config = get_dynamic_config(settings, repository)
        if not config["tracked_versions"]:
            return repository.save_dynamic_update_receipt(
                trigger=trigger,
                schedule_date=bj_date if trigger == "scheduled" else None,
                actor=actor,
                status="skipped_no_versions",
                tracked_versions=[],
                summary={"scanned": 0, "planned": 0, "verified": 0, "image_updated": 0,
                         "skipped_conflict": 0, "failed": 0, "unknown": 0},
                items=[],
            )
        plan_resp = prepare_dynamic_update_plan(
            settings, repository, client, actor,
            tracked_versions=config["tracked_versions"],
            image_refresh=config["auto_image_refresh"],
            source_client=source_client,
        )
        if not plan_resp["plan_id"]:
            conflict_items = [
                {
                    "model_id": c.get("model_id"), "futbin_id": c.get("futbin_id"),
                    "version": c.get("version"), "title_before": c.get("title"),
                    "title_after": c.get("title"), "status": "skipped_conflict",
                    "reason": c.get("reason"), "changes": [],
                }
                for c in plan_resp["conflicts"]
            ]
            return repository.save_dynamic_update_receipt(
                trigger=trigger,
                schedule_date=bj_date if trigger == "scheduled" else None,
                actor=actor,
                status="no_changes",
                tracked_versions=config["tracked_versions"],
                summary={
                    "scanned": plan_resp["summary"]["listed_matched"],
                    "planned": 0,
                    "verified": 0,
                    "image_updated": 0,
                    "skipped_conflict": len(conflict_items),
                    "failed": 0,
                    "unknown": 0,
                },
                items=conflict_items,
            )

        allow_write = (
            not dry_run
            and config["auto_write_enabled"]
            and settings.can_write_dynamic_updates
            and not (settings.data_root / "STOP_WRITES").exists()
            and not plan_resp["blockers"]
        )
        if not allow_write:
            preview_items = [
                {
                    "model_id": item["model_id"], "futbin_id": item["futbin_id"],
                    "version": item["version"], "title_before": item["title_before"],
                    "title_after": item["title_after"], "icon_before": item.get("icon_before"),
                    "icon_after": None, "status": "dry_run",
                    "reason": ",".join(plan_resp["blockers"]) if plan_resp["blockers"] else "WRITE_NOT_ENABLED",
                    "changes": item["changes"],
                }
                for item in plan_resp["items"]
            ] + [
                {
                    "model_id": c.get("model_id"), "futbin_id": c.get("futbin_id"),
                    "version": c.get("version"), "title_before": c.get("title"),
                    "title_after": c.get("title"), "status": "skipped_conflict",
                    "reason": c.get("reason"), "changes": [],
                }
                for c in plan_resp["conflicts"]
            ]
            return repository.save_dynamic_update_receipt(
                trigger=trigger,
                schedule_date=bj_date if trigger == "scheduled" else None,
                actor=actor,
                status="dry_run_only",
                tracked_versions=config["tracked_versions"],
                summary={
                    "scanned": plan_resp["summary"]["listed_matched"],
                    "planned": len(plan_resp["items"]),
                    "verified": 0,
                    "image_updated": 0,
                    "skipped_conflict": len(plan_resp["conflicts"]),
                    "failed": 0,
                    "unknown": 0,
                },
                items=preview_items,
            )

        execution_id, created = repository.confirm(
            plan_resp["plan_id"], actor, plan_resp["plan_digest"], write_enabled=True
        )
        if not created:
            raise StateError("DYNAMIC_UPDATE_ALREADY_CONFIRMED")
        stored_plan = repository.get_plan(plan_resp["plan_id"], actor)
        return execute_dynamic_update_plan(
            settings, repository, client, execution_id, stored_plan,
            trigger=trigger,
            schedule_date=bj_date if trigger == "scheduled" else None,
        )


def export_receipt_csv(receipt: Mapping[str, Any]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "receipt_id", "trigger", "created_at", "model_id", "futbin_id", "version",
        "status", "title_before", "title_after", "icon_before", "icon_after",
        "changed_fields", "reason", "image_fetch_evidence",
    ])
    for item in receipt.get("items") or []:
        changes_text = "; ".join(
            f"{c.get('field')}: {c.get('before')} -> {c.get('after')}"
            for c in (item.get("changes") or [])
        )
        writer.writerow([
            receipt.get("id", ""),
            receipt.get("trigger", ""),
            receipt.get("created_at", ""),
            item.get("model_id", ""),
            item.get("futbin_id", ""),
            item.get("version", ""),
            item.get("status", ""),
            item.get("title_before", ""),
            item.get("title_after", ""),
            item.get("icon_before", ""),
            item.get("icon_after", ""),
            changes_text,
            item.get("reason", ""),
            "; ".join(str(event) for event in (item.get("image_result") or {}).get("fetch_events", []))
            if (item.get("image_result") or {}).get("attempted") else "",
        ])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
