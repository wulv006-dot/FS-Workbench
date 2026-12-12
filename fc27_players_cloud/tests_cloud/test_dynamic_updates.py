"""Dynamic player updates: version tracking, field diff, narrow write + auto card image refresh, 03:00 scheduler."""
from __future__ import annotations

import io
import json
import os
import tempfile
import time
import unittest
from copy import deepcopy
from dataclasses import replace
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from player_web.direct_model_payload import ATTRIBUTE_COLUMNS
from player_web.dynamic_update_service import (
    edit_model_dynamic_attributes,
    export_receipt_csv,
    execute_dynamic_update_plan,
    get_dynamic_config,
    prepare_dynamic_update_plan,
    read_coins_linkage,
    run_scheduled_dynamic_update,
    save_dynamic_config,
    should_run_scheduled_update,
)
from player_web.main import App
from player_web.media_client import ImageUploadError
from player_web.repository import Repository, StateError
from player_web.settings import Settings
from player_web.retention import clean_player_history
from tests_cloud.test_feature_parity import configuration
from 球员维护工具.admin_client import AdminClient
from 球员维护工具.player_database import PlayerQueryResult


def _png_bytes(color=(120, 40, 200, 255), size=(440, 615)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGBA", size, color)
    img.putpixel((0, 0), (0, 0, 0, 0))
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_baseprop(values: dict[str, object]) -> list[dict]:
    props = []
    for index, (prop_name, col_name) in enumerate(ATTRIBUTE_COLUMNS.items()):
        kind = 3 if prop_name in ("AlternativePositions", "Playstyles", "Playstyles+") else (
            4 if prop_name in ("IS", "Skills", "WeakFoot", "Player_Height", "PAC", "SHO", "PAS", "DRI", "DEF", "PHY") else 2
        )
        raw = "normal" if col_name is None else values.get(col_name, "")
        options = [s.strip() for s in str(raw).split(",") if s.strip()] if kind == 3 else ([str(raw)] if raw != "" else [])
        extra_opts = {
            "Position": ["RM", "RM++", "RW", "RW++", "CM", "CDM", "CDM++"],
            "Rating": ["88", "89", "90", "91", "92"],
            "Playstyles+": ["Quick Step", "Technical", "Finesse Shot"],
            "Playstyles": ["Finesse Shot", "Rapid", "Technical", "Incisive Pass"],
            "AlternativePositions": ["RM", "RW", "CAM", "ST", "CM", "CDM"],
            "Version": ["Thunderstruck", "RTTK", "Gold Rare"],
        }.get(prop_name, [])
        all_names = list(dict.fromkeys([*options, *extra_opts]))
        pvs = [{"id": 70000 + index * 100 + i, "name": item, "checked": item in options} for i, item in enumerate(all_names)]
        by_name = {pv["name"]: pv["id"] for pv in pvs}
        if kind == 3:
            checked = [by_name[item] for item in options]
            default = {"checked_item": checked, "price": [0] * len(checked), "monodromy": ""}
        elif kind == 4:
            default = {"checked_item": "0", "price": "0", "monodromy": str(raw)}
        else:
            checked = by_name[options[0]] if options else ""
            default = {"checked_item": checked, "price": "0", "monodromy": ""}
        props.append({
            "id": 40000 + index,
            "name": prop_name,
            "input_type": kind,
            "value_type": 1 if prop_name == "Player_Height" or kind != 4 else 2,
            "pvs": pvs,
            "default": default,
        })
    return props


def _make_model(model_id: int, futbin_id: str, title: str, values: dict[str, object], *,
                icon: int = 16550001, status: int = 1, price: str = "199.00") -> dict:
    return {
        "id": model_id,
        "gid": 1327,
        "cid": 9627,
        "title": title,
        "icon": icon,
        "price": price,
        "discount": 100,
        "tid": [12307],
        "is_rec": 1,
        "status": status,
        "auto_off": 0,
        "is_put": 1,
        "more": {
            "baseprop": _make_baseprop(values),
            "saleprop": [],
            "skuTableSet": [],
            "extend": [
                {"key": "player_id", "value": futbin_id},
                {"key": "is_score", "value": str(values.get("IS", "21000"))},
                {"key": "ps_price", "value": "387000"},
                {"key": "pc_price", "value": "409000"},
                {"key": "coefficient", "value": "1.1"},
                {"key": "discount", "value": "90"},
                {"key": "untradeable", "value": "0"},
            ],
        },
    }


def _salah_values(**overrides) -> dict[str, object]:
    base = {
        "name": "Mohamed Salah", "Version": "Thunderstruck", "Club": "Liverpool",
        "League": "Premier League", "Nation": "Egypt", "AlternativePositions": "RM, RW",
        "Position": "RM++", "Rating": 90, "IS": 21000, "Player_Height": '175cm | 5\'9"',
        "Foot": "Left", "Skills": 4, "WeakFoot": 4,
        "PAC": 90, "SHO": 87, "PAS": 86, "DRI": 90, "DEF": 48, "PHY": 78,
        "PlayStyle": "Finesse Shot, Rapid", "PlayStyle+": "Quick Step",
    }
    base.update(overrides)
    return base


class FakeAdminBackend:
    def __init__(self, models: dict[int, dict]):
        self.authenticated = True
        self.timeout = 10
        self.models = deepcopy(models)
        self.edits: list[dict] = []
        self.tamper_price_on_edit = False

    def list_models(self, *, page=1, limit=200, search=None):
        rows = list(self.models.values())
        start = (page - 1) * limit
        return SimpleNamespace(total=len(rows), rows=tuple(deepcopy(r) for r in rows[start:start + limit]))

    def get_model(self, model_id: int):
        return deepcopy(self.models[model_id])

    def _request_json(self, method, path, *, json_body):
        payload = json_body
        assert method == "POST" and path == "/admin/goods.GoodsMould/edit"
        assert payload.get("gid") == 1327, "请选择游戏！"
        assert payload.get("cid") == 9627
        assert payload["_extend"] == {"gold_save_mode": "mould_only", "confirm_mould_trigger": 1}
        original = self.models[int(payload["id"])]
        for key in original.keys() - {"title", "more", "icon", "_extend", "_format", "shelf_time", "stat_buy", "stat_view", "stat_cart", "time"}:
            assert payload[key] == original[key]
        self.edits.append(deepcopy(payload))
        row = self.models[int(payload["id"])]
        for key in ("title", "more", "icon"):
            if key in payload:
                row[key] = deepcopy(payload[key])
        # The real edit endpoint consumes native inputs, even for unchanged properties.
        for prop in row["more"]["baseprop"]:
            default = prop["default"]
            if prop["input_type"] == 4:
                default["monodromy"] = prop.pop("monodromy", "")
            else:
                default["checked_item"] = prop.pop("base", [] if prop["input_type"] == 3 else "")
                default["monodromy"] = prop.pop("custom", "")
            default["price"] = prop.pop("price", "")
        if self.tamper_price_on_edit:
            row["price"] = "1.00"
        return {"code": 1}

    def clear_auth(self):
        self.authenticated = False


class FakePlayerSource:
    def __init__(self, items: list[dict]):
        self.items = items

    def list_players(self, filters=None, *, all=False, per_page=200, page=1):
        return PlayerQueryResult(total=len(self.items), items=tuple(self.items), page=1, per_page=per_page)


class DynamicUpdateTests(unittest.TestCase):
    def setUp(self):
        lock = patch("player_web.dynamic_update_service.shared_price_lock", side_effect=lambda: nullcontext(True))
        lock.start()
        self.addCleanup(lock.stop)

    def _config(self, root: Path, **overrides) -> Settings:
        base = configuration(root)
        return replace(
            base,
            player_db_base_url="http://139.28.18.234:8001",
            approved_public_http_source="http://139.28.18.234:8001",
            dynamic_updates_write_enabled=True,
            **overrides,
        )

    def test_denied_image_request_preserves_stage_and_response(self):
        from email.message import Message
        from urllib.error import HTTPError
        from player_web import futgg_cards as cards
        for url, code, challenge, stage, reason in (
            (cards.PAGE_ORIGIN + "/players/123/", 403, True, "球员页面", "FUTGG_PROXY_BLOCKED"),
            (cards.ASSET_ROOT + "asset", 429, False, "图片 CDN", "FUTGG_PROXY_RATE_LIMITED"),
        ):
            headers = Message()
            if challenge:
                headers["cf-mitigated"] = "challenge"
            with patch("time.sleep"), self.assertRaises(cards.CardFetchError) as raised:
                def deny(request, timeout):
                    raise HTTPError(url, code, "denied", headers, io.BytesIO(b""))
                cards._read(deny, url, 100, "image/png", channel="proxy")
            self.assertEqual(str(raised.exception), reason)
            self.assertEqual(raised.exception.events, (
                f"代理 · {stage} · HTTP {code}" + (" · 站点验证页" if challenge else ""),))

    def test_dynamic_images_retry_blocked_exits_until_one_serves(self):
        from email.message import Message
        from urllib.error import HTTPError
        from unittest.mock import Mock
        from player_web import futgg_cards

        page = futgg_cards.PAGE_ORIGIN + "/players/123/27-456/"
        asset = "2027/futgg-player-item-card/27-456." + "a" * 64 + ".webp"
        image_url = futgg_cards.ASSET_ROOT + asset

        def response(data, mime):
            resp = io.BytesIO(data)
            resp.headers = Message()
            resp.headers["Content-Type"] = mime
            return resp

        blocked = HTTPError(page, 403, "blocked", Message(), io.BytesIO(b""))
        opening = Mock(side_effect=[blocked, response(asset.encode(), "text/html"),
                                    response(_png_bytes(), "image/png")])
        with patch.dict(os.environ, {"FUTGG_PROXY": "http://proxy.test"}), \
             patch.object(futgg_cards, "_scrapling_enabled", return_value=False), \
             patch.object(futgg_cards, "_stealth_enabled", return_value=False), \
             patch.object(futgg_cards, "_proxy_opener", return_value=opening), \
             patch.object(futgg_cards, "_pauses", {}), \
             patch.object(futgg_cards.time, "sleep"):
            content, events = futgg_cards.fetch_dynamic_card_image("123", "456")
        self.assertEqual(content, _png_bytes())
        self.assertEqual(events, ("FUTGG_PROXY_OK",))
        self.assertEqual([call.args[0].full_url for call in opening.call_args_list],
                         [page, page, image_url])

    def test_dynamic_image_exhaustion_keeps_stage_evidence(self):
        from email.message import Message
        from urllib.error import HTTPError
        from unittest.mock import Mock
        from player_web import futgg_cards

        page = futgg_cards.PAGE_ORIGIN + "/players/123/27-456/"
        opening = Mock(side_effect=[
            HTTPError(page, 403, "blocked", Message(), io.BytesIO(b""))
            for _ in range(futgg_cards.PROXY_TRIES)
        ])
        with patch.dict(os.environ, {"FUTGG_PROXY": "http://proxy.test"}), \
             patch.object(futgg_cards, "_scrapling_enabled", return_value=False), \
             patch.object(futgg_cards, "_stealth_enabled", return_value=False), \
             patch.object(futgg_cards, "_proxy_opener", return_value=opening), \
             patch.object(futgg_cards, "_pauses", {}), \
             patch.object(futgg_cards.time, "sleep"):
            with self.assertRaises(futgg_cards.CardFetchError) as raised:
                futgg_cards.fetch_dynamic_card_image("123", "456")
        self.assertEqual(str(raised.exception), "FUTGG_PROXY_BLOCKED")
        self.assertEqual(raised.exception.events, ("代理 · 球员页面 · HTTP 403",))
        self.assertEqual(opening.call_count, futgg_cards.PROXY_TRIES)

    def test_dynamic_images_use_scrapling_channel_when_available(self):
        from player_web import futgg_cards

        image = _png_bytes()
        with patch.dict(os.environ, {"FUTGG_PROXY": "http://proxy.test"}), \
             patch.object(futgg_cards, "_scrapling_enabled", return_value=True), \
             patch.object(futgg_cards, "_scrapling_image",
                          return_value=(image, ("FUTGG_SCRAPLING_OK",))) as scrapling, \
             patch.object(futgg_cards, "_proxy_image") as stdlib:
            self.assertEqual(futgg_cards.fetch_dynamic_card_image("123", "456"),
                             (image, ("FUTGG_SCRAPLING_OK",)))
        scrapling.assert_called_once()
        stdlib.assert_not_called()

    def test_dynamic_images_fall_back_to_stdlib_when_scrapling_blocked(self):
        from player_web import futgg_cards

        image = _png_bytes()
        blocked = futgg_cards.CardFetchError("FUTGG_PROXY_BLOCKED", ("代理 · 球员页面 · HTTP 403",))
        with patch.dict(os.environ, {"FUTGG_PROXY": "http://proxy.test"}), \
             patch.object(futgg_cards, "_scrapling_enabled", return_value=True), \
             patch.object(futgg_cards, "_scrapling_image", side_effect=blocked), \
             patch.object(futgg_cards, "_proxy_opener", return_value="OPENER"), \
             patch.object(futgg_cards, "_proxy_image",
                          return_value=(image, ("代理 · 球员页面 · HTTP 403", "FUTGG_PROXY_OK"))) as stdlib:
            self.assertEqual(futgg_cards.fetch_dynamic_card_image("123", "456"),
                             (image, ("代理 · 球员页面 · HTTP 403", "FUTGG_PROXY_OK")))
        stdlib.assert_called_once_with(
            "OPENER", futgg_cards.PAGE_ORIGIN + "/players/123/27-456/", "123", "27-456",
            ("代理 · 球员页面 · HTTP 403",))

    def test_scrapling_page_follows_canonical_redirect(self):
        import sys as _sys
        import types
        from player_web import futgg_cards

        card = "27-456"
        entry = futgg_cards.PAGE_ORIGIN + "/players/123/27-456/"
        canonical = futgg_cards.PAGE_ORIGIN + "/players/123-enzo/27-456/"
        asset = "2027/futgg-player-item-card/27-456." + "a" * 64 + ".webp"

        class Response:
            def __init__(self, status, body=b"", headers=None):
                self.status = status
                self.body = body
                self.headers = headers or {}

        class Fetcher:
            def __init__(self, responses):
                self.responses = list(responses)
                self.calls = []

            def get(self, url, **kwargs):
                self.calls.append(url)
                return self.responses.pop(0)

        fake = Fetcher([Response(301, headers={"Location": canonical}),
                        Response(200, body=asset.encode(), headers={"Content-Type": "text/html"})])
        module = types.ModuleType("scrapling.fetchers")
        module.Fetcher = fake
        package = types.ModuleType("scrapling")
        package.fetchers = module
        with patch.dict(_sys.modules, {"scrapling": package, "scrapling.fetchers": module}):
            body = futgg_cards._scrapling_page(entry, "123", card, "http://proxy.test")
        self.assertEqual(body, asset.encode())
        self.assertEqual(fake.calls, [entry, canonical])

    def test_scrapling_page_rejects_wrong_redirect_and_asset_requires_png(self):
        import sys as _sys
        import types
        from player_web import futgg_cards

        card = "27-456"
        entry = futgg_cards.PAGE_ORIGIN + "/players/123/27-456/"

        class Response:
            def __init__(self, status, body=b"", headers=None):
                self.status = status
                self.body = body
                self.headers = headers or {}

        class Fetcher:
            def __init__(self, responses):
                self.responses = list(responses)

            def get(self, url, **kwargs):
                return self.responses.pop(0)

        wrong = Fetcher([Response(301, headers={"Location":
                         futgg_cards.PAGE_ORIGIN + "/players/999-other/27-456/"})])
        module = types.ModuleType("scrapling.fetchers")
        module.Fetcher = wrong
        package = types.ModuleType("scrapling")
        package.fetchers = module
        with patch.dict(_sys.modules, {"scrapling": package, "scrapling.fetchers": module}):
            with self.assertRaisesRegex(StateError, "FUTGG_IDENTITY_MISMATCH"):
                futgg_cards._scrapling_page(entry, "123", card, "http://proxy.test")

        png = _png_bytes()
        good = Fetcher([Response(200, body=png, headers={"Content-Type": "image/png"})])
        module.Fetcher = good
        with patch.dict(_sys.modules, {"scrapling": package, "scrapling.fetchers": module}):
            self.assertEqual(futgg_cards._scrapling_asset(
                "2027/futgg-player-item-card/27-456." + "a" * 64 + ".webp", "http://proxy.test"), png)

        blocked = Fetcher([Response(403, headers={"Content-Type": "text/html"})])
        module.Fetcher = blocked
        with patch.dict(_sys.modules, {"scrapling": package, "scrapling.fetchers": module}):
            with self.assertRaises(futgg_cards.CardFetchError) as raised:
                futgg_cards._scrapling_page(entry, "123", card, "http://proxy.test")
        self.assertEqual(str(raised.exception), "FUTGG_PROXY_BLOCKED")

    def test_dynamic_images_use_stealth_channel_after_http_exhaustion(self):
        from player_web import futgg_cards

        image = _png_bytes()
        blocked = futgg_cards.CardFetchError("FUTGG_PROXY_BLOCKED", ("代理 · 球员页面 · HTTP 403",))
        with patch.dict(os.environ, {"FUTGG_PROXY": "http://proxy.test"}), \
             patch.object(futgg_cards, "_scrapling_enabled", return_value=False), \
             patch.object(futgg_cards, "_proxy_opener", return_value="OPENER"), \
             patch.object(futgg_cards, "_proxy_image", side_effect=blocked), \
             patch.object(futgg_cards, "_stealth_enabled", return_value=True), \
             patch.object(futgg_cards, "_stealth_image",
                          return_value=(image, ("FUTGG_STEALTH_OK",))) as stealth:
            self.assertEqual(futgg_cards.fetch_dynamic_card_image("123", "456"),
                             (image, ("FUTGG_STEALTH_OK",)))
        stealth.assert_called_once_with(
            futgg_cards.PAGE_ORIGIN + "/players/123/27-456/", "123", "27-456",
            "http://proxy.test", ())

    def test_stealth_failure_keeps_every_channel_evidence(self):
        from player_web import futgg_cards

        blocked = futgg_cards.CardFetchError("FUTGG_PROXY_BLOCKED", ("代理 · 球员页面 · HTTP 403",))
        stealth_blocked = futgg_cards.CardFetchError(
            "FUTGG_STEALTH_BLOCKED", ("代理 · 球员页面 · 浏览器通道 · HTTP 403",))
        with patch.dict(os.environ, {"FUTGG_PROXY": "http://proxy.test"}), \
             patch.object(futgg_cards, "_scrapling_enabled", return_value=False), \
             patch.object(futgg_cards, "_proxy_opener", return_value="OPENER"), \
             patch.object(futgg_cards, "_proxy_image", side_effect=blocked), \
             patch.object(futgg_cards, "_stealth_enabled", return_value=True), \
             patch.object(futgg_cards, "_stealth_image", side_effect=stealth_blocked):
            with self.assertRaises(futgg_cards.CardFetchError) as raised:
                futgg_cards.fetch_dynamic_card_image("123", "456")
        self.assertEqual(str(raised.exception), "FUTGG_STEALTH_BLOCKED")
        self.assertEqual(raised.exception.events, (
            "代理 · 球员页面 · HTTP 403", "代理 · 球员页面 · 浏览器通道 · HTTP 403"))

    def test_unreachable_proxy_keeps_the_stop_signal_without_a_browser(self):
        from player_web import futgg_cards

        down = futgg_cards.CardFetchError("FUTGG_PROXY_UNAVAILABLE", ("FUTGG_PROXY_UNAVAILABLE",))
        with patch.dict(os.environ, {"FUTGG_PROXY": "http://proxy.test"}), \
             patch.object(futgg_cards, "_scrapling_enabled", return_value=False), \
             patch.object(futgg_cards, "_proxy_opener", return_value="OPENER"), \
             patch.object(futgg_cards, "_proxy_image", side_effect=down), \
             patch.object(futgg_cards, "_stealth_enabled", return_value=True), \
             patch.object(futgg_cards, "_stealth_image") as stealth:
            with self.assertRaises(futgg_cards.CardFetchError) as raised:
                futgg_cards.fetch_dynamic_card_image("123", "456")
        self.assertEqual(str(raised.exception), "FUTGG_PROXY_UNAVAILABLE")
        self.assertEqual(raised.exception.events, ("FUTGG_PROXY_UNAVAILABLE",))
        stealth.assert_not_called()

    def test_stealth_channel_can_be_disabled(self):
        from player_web import futgg_cards

        with patch.dict(os.environ, {"FUTGG_SCRAPLING_STEALTH": "0"}):
            self.assertFalse(futgg_cards._stealth_enabled())

    def test_stealth_launch_budget_caps_browser_starts_per_window(self):
        from player_web import futgg_cards

        budget = {"launches": 0, "since": time.monotonic()}
        with patch.object(futgg_cards, "_stealth_budget", budget):
            self.assertTrue(all(futgg_cards._stealth_launch()
                                for _ in range(futgg_cards.STEALTH_MAX_LAUNCHES)))
            self.assertFalse(futgg_cards._stealth_launch())
        stale = {"launches": futgg_cards.STEALTH_MAX_LAUNCHES,
                 "since": time.monotonic() - futgg_cards.STEALTH_WINDOW_SECONDS - 1}
        with patch.object(futgg_cards, "_stealth_budget", stale):
            self.assertTrue(futgg_cards._stealth_launch())

    def test_stealth_page_checks_identity_and_content_type(self):
        import sys as _sys
        import types
        from player_web import futgg_cards

        card = "27-456"
        entry = futgg_cards.PAGE_ORIGIN + "/players/123/27-456/"
        canonical = futgg_cards.PAGE_ORIGIN + "/players/123-enzo/27-456/"
        other = futgg_cards.PAGE_ORIGIN + "/players/999-other/27-456/"
        asset = "2027/futgg-player-item-card/27-456." + "a" * 64 + ".webp"

        class Response:
            def __init__(self, status, body=b"", url="", headers=None):
                self.status = status
                self.body = body
                self.url = url
                self.headers = headers or {}

        class StealthyFetcher:
            def __init__(self, responses):
                self.responses = list(responses)

            def fetch(self, url, **kwargs):
                return self.responses.pop(0)

        fake = StealthyFetcher([])
        module = types.ModuleType("scrapling.fetchers")
        module.StealthyFetcher = fake
        package = types.ModuleType("scrapling")
        package.fetchers = module
        with patch.dict(_sys.modules, {"scrapling": package, "scrapling.fetchers": module}):
            fake.responses = [Response(200, asset.encode(), canonical,
                                       {"Content-Type": "text/html; charset=utf-8"})]
            self.assertEqual(futgg_cards._stealth_page(entry, "123", card, "http://proxy.test"),
                             asset.encode())

            fake.responses = [Response(200, asset.encode(), other, {"Content-Type": "text/html"})]
            with self.assertRaisesRegex(StateError, "FUTGG_IDENTITY_MISMATCH"):
                futgg_cards._stealth_page(entry, "123", card, "http://proxy.test")

            fake.responses = [Response(200, b"<html></html>", "",
                                       {"Content-Type": "text/html"})]
            with self.assertRaisesRegex(StateError, "FUTGG_RESPONSE_FORMAT"):
                futgg_cards._stealth_asset(asset, "http://proxy.test")

            fake.responses = [Response(403, b"", "", {"Content-Type": "text/html"})]
            with self.assertRaises(futgg_cards.CardFetchError) as raised:
                futgg_cards._stealth_asset(asset, "http://proxy.test")
        self.assertEqual(str(raised.exception), "FUTGG_STEALTH_BLOCKED")
        self.assertEqual(raised.exception.events, ("代理 · 图片 CDN · 浏览器通道 · HTTP 403",))

    def test_unverified_http_source_is_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = replace(configuration(root), dynamic_updates_write_enabled=True)
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()
            backend = FakeAdminBackend({})
            with self.assertRaisesRegex(StateError, "SOURCE_TRANSPORT_UNVERIFIED"):
                prepare_dynamic_update_plan(cfg, repo, backend, "operator", source_client=FakePlayerSource([]))

    def test_export_players_called_with_filters_and_destination(self):
        from 球员维护工具.transformer import EN_HEADERS, _write_xlsx
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._config(root)
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()
            m1 = _make_model(5001, "24633", "Mohamed Salah/90/RM/Thunderstruck", _salah_values(WeakFoot=4), icon=16550001)
            backend = FakeAdminBackend({5001: m1})
            export_calls = []

            class SourceWithExport(FakePlayerSource):
                def export_players(self, filters, destination, *, overwrite=False):
                    export_calls.append((filters, Path(destination)))
                    row = {col: "" for col in EN_HEADERS}
                    row.update(_salah_values(WeakFoot=5))
                    row["FUTBIN ID"] = "24633"
                    _write_xlsx(Path(destination), [row])

            source = SourceWithExport([{
                "futbin_id": 24633, "playerid": 209331, "resource_id": 100872627, "name": "Mohamed Salah",
                "rare_type_name": "Thunderstruck", "rating": 90, "pos_role": "RM++", "pos_all": "RM, RW",
                "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                "pac": 90, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"],
            }])
            plan = prepare_dynamic_update_plan(cfg, repo, backend, "operator", source_client=source)
            self.assertEqual(len(export_calls), 1)
            self.assertIsNone(export_calls[0][0])
            self.assertEqual(plan["summary"]["export_used"], True)
            self.assertEqual(plan["summary"]["ready_count"], 1)
            self.assertEqual([c["field"] for c in plan["items"][0]["changes"]], ["WeakFoot"])

    def test_readback_blocks_if_protected_price_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._config(root)
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()
            m1 = _make_model(5001, "24633", "Mohamed Salah/90/RM/Thunderstruck", _salah_values(), icon=16550001)
            backend = FakeAdminBackend({5001: m1})
            backend.tamper_price_on_edit = True
            source = FakePlayerSource([{
                "futbin_id": 24633, "playerid": 209331, "resource_id": 100872627, "name": "Mohamed Salah",
                "rare_type_name": "Thunderstruck", "rating": 91, "pos_role": "RM++", "pos_all": "RM, RW",
                "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                "pac": 91, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"], "IS": 21000,
            }])
            plan_resp = prepare_dynamic_update_plan(cfg, repo, backend, "operator", image_refresh=False, source_client=source)
            exec_id, _ = repo.confirm(plan_resp["plan_id"], "operator", plan_resp["plan_digest"], write_enabled=True)
            stored_plan = repo.get_plan(plan_resp["plan_id"], "operator")
            receipt = execute_dynamic_update_plan(cfg, repo, backend, exec_id, stored_plan)
            self.assertEqual(receipt["status"], "needs_reconcile")
            self.assertIn("PROTECTED_FIELD_CHANGED:price", receipt["items"][0]["reason"])

    def test_admin_client_narrow_dynamic_edit_blocks_price_tags_and_status(self):
        client = AdminClient("https://admin-api.p2pah.cn")
        client._token = "fake-token"
        captured = []
        with patch.object(client, "_request_json", side_effect=lambda *a, **kw: captured.append((a, kw)) or {"code": 1}):
            edit_model_dynamic_attributes(client, {"title": "Salah/91/RW/Thunderstruck", "more": {"baseprop": []}, "icon": 9999}, {"id": 1001, "gid": 1327, "cid": 9627})
            self.assertEqual(len(captured), 1)
            self.assertEqual(captured[0][0], ("POST", "/admin/goods.GoodsMould/edit"))
            for forbidden in ({"id": 1001, "price": "1"}, {"id": 1001, "discount": 50},
                              {"id": 1001, "tid": [1]}, {"id": 1001, "is_rec": 1},
                              {"id": 1001, "status": 0}, {"id": 1001, "auto_off": 1}):
                with self.assertRaisesRegex(ValueError, "未授权字段"):
                    edit_model_dynamic_attributes(client, forbidden, {"id": 1001, "gid": 1327, "cid": 9627})

    def test_diff_write_image_refresh_and_protected_field_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._config(root)
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()

            # Model 1: Thunderstruck Salah upgraded 90 RM -> 91 RW, PAC 90->92, PlayStyle+ +Technical
            m1 = _make_model(5001, "24633", "Mohamed Salah/90/RM/Thunderstruck", _salah_values(), icon=16550001)
            # Model 2: Unchanged Thunderstruck card
            m2 = _make_model(5002, "24634", "Frenkie de Jong/91/CM/Thunderstruck", _salah_values(name="Frenkie de Jong", Rating=91, Position="CM"), icon=16550002)
            # Model 3: Version mismatch conflict (Admin says RTTK, source says Thunderstruck)
            m3 = _make_model(5003, "24635", "Conflict Card/89/RW/Thunderstruck", _salah_values(Version="RTTK"), icon=16550003)
            # Model 4: Off-shelf Thunderstruck model -> must be ignored
            m4 = _make_model(5004, "24636", "Off Shelf/90/RM/Thunderstruck", _salah_values(), icon=16550004, status=0)
            # Model 5: Missing FUTBIN ID on Thunderstruck title -> conflict
            m5 = _make_model(5005, "", "Missing Id/88/ST/Thunderstruck", _salah_values(Rating=88), icon=16550005)
            backend = FakeAdminBackend({5001: m1, 5002: m2, 5003: m3, 5004: m4, 5005: m5})

            src_items = [
                {"futbin_id": 24633, "playerid": 209331, "resource_id": 100872627, "name": "Mohamed Salah",
                 "rare_type_name": "Thunderstruck", "rating": 91, "pos_role": "RW++", "pos_all": "RM, RW",
                 "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                 "pac": 92, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                 "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step", "Technical"], "IS": 22500},
                {"futbin_id": 24634, "playerid": 228702, "resource_id": 50560350, "name": "Frenkie de Jong",
                 "rare_type_name": "Thunderstruck", "rating": 91, "pos_role": "CM", "pos_all": "RM, RW",
                 "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                 "pac": 90, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                 "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"], "IS": 21000},
                {"futbin_id": 24635, "playerid": 76687, "resource_id": 67185551, "name": "Conflict Card",
                 "rare_type_name": "Thunderstruck", "rating": 90, "pos_role": "RW", "pos_all": "RM, RW",
                 "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                 "pac": 90, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                 "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"], "IS": 21000},
                {"futbin_id": 24636, "playerid": 13743, "resource_id": 83899823, "name": "Off Shelf",
                 "rare_type_name": "Thunderstruck", "rating": 92, "pos_role": "RM", "pos_all": "RM, RW",
                 "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                 "pac": 95, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                 "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"], "IS": 23000},
            ]
            source = FakePlayerSource(src_items)

            plan_resp = prepare_dynamic_update_plan(cfg, repo, backend, "operator", source_client=source)
            self.assertEqual(plan_resp["summary"]["ready_count"], 1)
            self.assertEqual(plan_resp["summary"]["unchanged_count"], 1)
            self.assertEqual(plan_resp["summary"]["conflict_count"], 2)
            self.assertEqual(plan_resp["items"][0]["model_id"], 5001)
            self.assertEqual(plan_resp["items"][0]["title_after"], "Mohamed Salah/91/RW/Thunderstruck")
            self.assertEqual({c["reason"] for c in plan_resp["conflicts"]}, {"VERSION_MISMATCH", "FUTBIN_ID_MISSING"})

            exec_id, created = repo.confirm(plan_resp["plan_id"], "operator", plan_resp["plan_digest"], write_enabled=True)
            self.assertTrue(created)
            stored_plan = repo.get_plan(plan_resp["plan_id"], "operator")

            # The market can move between preview and commit without changing the approved player.
            frozen = deepcopy(stored_plan["items"][0]["source_row"])
            fresh = {**frozen, "PS": 18000, "PC": 25000}
            with patch("player_web.dynamic_update_service._load_source_players",
                       return_value={"by_futbin": {"24633": [fresh]}}), \
                 patch("player_web.dynamic_update_service.fetch_dynamic_card_image", return_value=(_png_bytes(), [{"channel": "proxy", "outcome": "ok"}])), \
                 patch("player_web.dynamic_update_service.upload_image", return_value={"attachment_id": 17099999, "url": "https://cdn.example/new.png"}):
                receipt = execute_dynamic_update_plan(cfg, repo, backend, exec_id, stored_plan, recheck_source=True)

            self.assertEqual(receipt["status"], "completed_readback")
            self.assertEqual(receipt["summary"]["verified"], 1)
            self.assertEqual(receipt["summary"]["image_updated"], 1)
            self.assertEqual(receipt["summary"]["skipped_conflict"], 2)
            self.assertEqual(len(backend.edits), 1)
            self.assertEqual(backend.models[5001]["title"], "Mohamed Salah/91/RW/Thunderstruck")
            self.assertEqual(backend.models[5001]["icon"], 17099999)
            # 受保护字段完全不变
            self.assertEqual(backend.models[5001]["price"], "199.00")
            self.assertEqual(backend.models[5001]["tid"], [12307])
            self.assertEqual(backend.models[5001]["is_rec"], 1)
            # 导出 CSV 校验
            csv_text = export_receipt_csv(receipt).decode("utf-8-sig")
            self.assertIn("Mohamed Salah/91/RW/Thunderstruck", csv_text)
            self.assertIn("17099999", csv_text)

    def test_lost_image_upload_stops_and_keeps_scope_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._config(root)
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()
            m1 = _make_model(5001, "24633", "Mohamed Salah/90/RM/Thunderstruck", _salah_values(), icon=16550001)
            backend = FakeAdminBackend({5001: m1})
            source = FakePlayerSource([{
                "futbin_id": 24633, "playerid": 209331, "resource_id": 100872627, "name": "Mohamed Salah",
                "rare_type_name": "Thunderstruck", "rating": 91, "pos_role": "RM++", "pos_all": "RM, RW",
                "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                "pac": 91, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"], "IS": 21000,
            }])
            plan_resp = prepare_dynamic_update_plan(cfg, repo, backend, "operator", source_client=source)
            exec_id, _ = repo.confirm(plan_resp["plan_id"], "operator", plan_resp["plan_digest"], write_enabled=True)
            stored_plan = repo.get_plan(plan_resp["plan_id"], "operator")

            with patch("player_web.dynamic_update_service.fetch_dynamic_card_image", return_value=(_png_bytes(), [])), \
                 patch("player_web.dynamic_update_service.upload_image", side_effect=ImageUploadError("IMAGE_UPLOAD_UNKNOWN")):
                receipt = execute_dynamic_update_plan(cfg, repo, backend, exec_id, stored_plan)

            self.assertEqual(receipt["status"], "needs_reconcile")
            self.assertEqual(receipt["summary"]["unknown"], 1)
            self.assertEqual(len(backend.edits), 0)
            # active_scope 锁仍然保留，防止重复盲写
            with repo.connection() as db:
                locked = db.execute("SELECT futbin_id FROM active_scope WHERE execution_id=?", (exec_id,)).fetchall()
            self.assertEqual([r["futbin_id"] for r in locked], ["24633"])

    def test_one_blocked_card_does_not_skip_the_rest_of_the_batch(self):
        from player_web.futgg_cards import CardFetchError

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._config(root)
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()
            m1 = _make_model(5001, "24633", "Mohamed Salah/90/RM/Thunderstruck", _salah_values(), icon=16550001)
            m2 = _make_model(5002, "24634", "Frenkie de Jong/90/CM/Thunderstruck",
                             _salah_values(name="Frenkie de Jong", Position="CM"), icon=16550002)
            backend = FakeAdminBackend({5001: m1, 5002: m2})
            shared = {"rare_type_name": "Thunderstruck", "club_name": "Liverpool",
                      "league_name": "Premier League", "nation_name": "Egypt",
                      "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                      "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"]}
            source = FakePlayerSource([
                {"futbin_id": 24633, "playerid": 209331, "resource_id": 100872627,
                 "name": "Mohamed Salah", "rating": 91, "pos_role": "RM++", "pos_all": "RM, RW",
                 "pac": 92, "IS": 21000, **shared},
                {"futbin_id": 24634, "playerid": 228702, "resource_id": 50560350,
                 "name": "Frenkie de Jong", "rating": 91, "pos_role": "CM", "pos_all": "RM, RW",
                 "pac": 90, "IS": 21000, **shared},
            ])
            plan_resp = prepare_dynamic_update_plan(cfg, repo, backend, "operator", source_client=source)
            self.assertEqual(plan_resp["summary"]["ready_count"], 2)
            exec_id, _ = repo.confirm(plan_resp["plan_id"], "operator", plan_resp["plan_digest"], write_enabled=True)
            stored_plan = repo.get_plan(plan_resp["plan_id"], "operator")
            attempts = []

            def fetch(player_id, resource_id):
                attempts.append((player_id, resource_id))
                if resource_id == "100872627":
                    raise CardFetchError("FUTGG_PROXY_BLOCKED",
                                         ("代理 · 球员页面 · HTTP 403 · 站点验证页",))
                return _png_bytes(), ("FUTGG_PROXY_OK",)

            with patch("player_web.card_composition._source_card", side_effect=StateError("CARD_ART_UNAVAILABLE")), \
                 patch("player_web.dynamic_update_service.fetch_dynamic_card_image", side_effect=fetch), \
                 patch("player_web.dynamic_update_service.upload_image",
                       return_value={"attachment_id": 17099999, "url": "https://cdn.example/new.png"}):
                receipt = execute_dynamic_update_plan(cfg, repo, backend, exec_id, stored_plan)

        self.assertEqual(len(attempts), 2)  # the blocked first card did not poison the second
        self.assertEqual(receipt["summary"]["failed"], 1)
        self.assertEqual(receipt["summary"]["image_updated"], 1)
        self.assertEqual(backend.models[5002]["icon"], 17099999)
        self.assertEqual(backend.models[5002]["title"], "Frenkie de Jong/91/CM/Thunderstruck")
        self.assertEqual(backend.models[5001]["icon"], 16550001)
        self.assertEqual(backend.models[5001]["title"], "Mohamed Salah/90/RM/Thunderstruck")

    def test_scheduled_0300_beijing_direct_write_and_idempotency(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._config(root)
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()

            # 02:59 Beijing (18:59 UTC previous day) -> not due
            before_due = datetime(2026, 12, 10, 18, 59, tzinfo=timezone.utc)
            due, date_str = should_run_scheduled_update(cfg, repo, utc_now=before_due)
            self.assertFalse(due)
            self.assertEqual(date_str, "2026-12-11")

            # 03:00 Beijing (19:00 UTC previous day) -> due
            at_due = datetime(2026, 12, 10, 19, 0, tzinfo=timezone.utc)
            due, date_str = should_run_scheduled_update(cfg, repo, utc_now=at_due)
            self.assertTrue(due)

            m1 = _make_model(5001, "24633", "Mohamed Salah/90/RM/Thunderstruck", _salah_values(), icon=16550001)
            backend = FakeAdminBackend({5001: m1})
            source = FakePlayerSource([{
                "futbin_id": 24633, "playerid": 209331, "resource_id": 100872627, "name": "Mohamed Salah",
                "rare_type_name": "Thunderstruck", "rating": 91, "pos_role": "RM++", "pos_all": "RM, RW",
                "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                "pac": 91, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"], "IS": 21000,
            }])
            with patch("player_web.dynamic_update_service.fetch_dynamic_card_image", return_value=(_png_bytes(), [])), \
                 patch("player_web.dynamic_update_service.upload_image", return_value={"attachment_id": 17088888, "url": "https://cdn.example/a.png"}):
                receipt = run_scheduled_dynamic_update(cfg, repo, backend, source_client=source, utc_now=at_due)

            self.assertEqual(receipt["trigger"], "scheduled")
            self.assertEqual(receipt["schedule_date"], "2026-12-11")
            self.assertEqual(receipt["status"], "completed_readback")
            self.assertEqual(backend.models[5001]["icon"], 17088888)
            # 当天已完成，再次检查不再重复触发
            due_again, _ = should_run_scheduled_update(cfg, repo, utc_now=at_due)
            self.assertFalse(due_again)

    def test_retention_keeps_active_scope_and_recent_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()
            old = time.time() - 15 * 86400
            for name in ("1" * 32, "2" * 32, "3" * 32):
                folder = root / "image_batches" / name
                folder.mkdir(parents=True)
                image = folder / "24394.png"
                image.write_bytes(b"png")
                if name != "3" * 32:
                    os.utime(image, (old, old))
                    os.utime(folder, (old, old))
            plan = repo.save_plan("operator", {"scope_ids": ["24394"], "batch_id": "1" * 32})
            job, _ = repo.confirm(plan["plan_id"], "operator", plan["plan_digest"], write_enabled=True)
            repo.set_execution(job, "needs_reconcile", "unknown")
            with repo.connection() as db:
                db.execute("UPDATE executions SET updated_at='2020-01-01'")
                db.execute("UPDATE plans SET expires_at='2020-01-01'")
            self.assertEqual(clean_player_history(root, repo, dry_run=True)["files"], 1)
            self.assertTrue((root / "image_batches" / ("2" * 32)).exists())
            self.assertEqual(clean_player_history(root, repo)["bytes"], 3)
            self.assertEqual(clean_player_history(root, repo)["files"], 0)
            self.assertTrue((root / "image_batches" / ("1" * 32)).is_dir())
            self.assertTrue((root / "image_batches" / ("3" * 32)).is_dir())
            self.assertEqual(repo.get_execution(job, "operator")["status"], "needs_reconcile")

    def test_http_routes_config_revision_guard_and_coins_linkage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy_path = root / "player-sync.json"
            policy_path.write_text(json.dumps({
                "enabled": True, "revision": 4, "updated_at": "2026-12-11T10:00:00+00:00", "updated_by": "wulv"
            }), encoding="utf-8")
            cfg = self._config(root, coins_player_sync_policy_path=str(policy_path))
            repo = Repository(root / "db/control.sqlite3")
            repo.initialize()
            app = App(cfg)
            self.addCleanup(app._pool.shutdown, wait=True)

            def call(path, headers, body=None):
                raw = json.dumps(body or {}).encode()
                env = {
                    "PATH_INFO": path, "REQUEST_METHOD": "GET" if body is None else "POST",
                    "REMOTE_ADDR": "127.0.0.1", "wsgi.input": io.BytesIO(raw),
                    "CONTENT_LENGTH": str(len(raw)), **headers,
                }
                result = {}
                def start(status, hdrs): result.update(status=status, headers=dict(hdrs))
                raw_out = b"".join(app(env, start))
                result["raw"] = raw_out
                if result["headers"].get("Content-Type", "").startswith("application/json"):
                    result["body"] = json.loads(raw_out)
                return result

            gate = {"HTTP_X_FC27_USER": "operator", "HTTP_X_FC27_ROLE": "admin"}
            page = call("/updates.html", gate)
            self.assertTrue(page["status"].startswith("200"))
            self.assertIn("动态球员更新", page["raw"].decode("utf-8"))

            boot = call("/api/bootstrap", gate)
            self.assertTrue(boot["body"]["dynamic_updates_write_enabled"])
            headers = {
                **gate,
                "HTTP_COOKIE": boot["headers"]["Set-Cookie"].split(";")[0],
                "HTTP_ORIGIN": cfg.public_origin,
                "HTTP_X_CSRF_TOKEN": boot["body"]["csrf"],
            }

            overview = call("/api/updates/overview", headers)
            self.assertEqual(overview["body"]["config"]["tracked_versions"], ["Thunderstruck"])
            self.assertTrue(overview["body"]["config"]["auto_write_enabled"])
            self.assertTrue(overview["body"]["config"]["auto_image_refresh"])
            self.assertEqual(overview["body"]["linkage"]["status"], "available")
            self.assertTrue(overview["body"]["linkage"]["enabled"])

            m1 = _make_model(5001, "24633", "Mohamed Salah/90/RM/Thunderstruck", _salah_values(), icon=16550001)
            backend = FakeAdminBackend({5001: m1})
            app._sessions["operator:" + app._browser_sid(headers)] = (backend, time.time(), time.time())
            source = FakePlayerSource([{
                "futbin_id": 24633, "playerid": 209331, "resource_id": 100872627, "name": "Mohamed Salah",
                "rare_type_name": "Thunderstruck", "rating": 91, "pos_role": "RM++", "pos_all": "RM, RW",
                "club_name": "Liverpool", "league_name": "Premier League", "nation_name": "Egypt",
                "pac": 91, "sho": 87, "pas": 86, "dri": 90, "def": 48, "phy": 78,
                "playstyles": ["Finesse Shot", "Rapid"], "playstyles_plus": ["Quick Step"], "IS": 21000,
            }])
            with patch("player_web.dynamic_update_service.player_client", return_value=source):
                planned = call("/api/updates/plan", headers, {})
                another = call("/api/updates/plan", headers, {})
            self.assertTrue(planned["status"].startswith("200"))
            plan_id = planned["body"]["plan_id"]
            plan_digest = planned["body"]["plan_digest"]
            self.assertEqual(planned["body"]["config_revision"], 0)
            app.last_activity = time.monotonic() - 700
            self.assertTrue(app.can_idle_exit(600))
            created = datetime.fromisoformat(planned["body"]["summary"]["checked_at"])
            expires = datetime.fromisoformat(planned["body"]["expires_at"])
            self.assertAlmostEqual((expires - created).total_seconds(), 86400, delta=1)
            review_at = (created + timedelta(hours=20)).isoformat()
            with patch("player_web.repository.now", return_value=review_at):
                restored = call("/api/updates/overview", headers)["body"]["latest_plan"]
                self.assertEqual(restored["plan_id"], another["body"]["plan_id"])
                self.assertNotIn("source_row", restored["items"][0])
                self.assertIsNone(repo.latest_dynamic_update_plan("other-operator"))
                with patch.object(app._pool, "submit"):
                    accepted = call(f"/api/plans/{plan_id}/confirm", headers,
                                    {"confirmed": True, "plan_digest": plan_digest})
                self.assertTrue(accepted["status"].startswith("202"), accepted)

            source.items[0]["rating"] = 92
            with patch("player_web.dynamic_update_service.player_client", return_value=source):
                receipt = execute_dynamic_update_plan(
                    cfg, repo, backend, accepted["body"]["execution_id"],
                    repo.get_plan(plan_id, "operator"), recheck_source=True,
                )
            self.assertEqual(receipt["items"][0]["reason"], "DYNAMIC_SOURCE_CHANGED")
            self.assertEqual(backend.edits, [])

            saved = call("/api/updates/config", headers, {"tracked_versions": ["Thunderstruck", "RTTF"]})
            self.assertEqual(saved["body"]["config"]["tracked_versions"], ["Thunderstruck", "RTTF"])

            stale = call(f"/api/plans/{another['body']['plan_id']}/confirm", headers,
                         {"confirmed": True, "plan_digest": another["body"]["plan_digest"]})
            self.assertEqual(stale["body"]["error"], "DYNAMIC_CONFIG_CHANGED")
            self.assertIsNone(call("/api/updates/overview", headers)["body"]["latest_plan"])
            with patch("player_web.repository.now", return_value=expires.isoformat()):
                self.assertIsNone(repo.latest_dynamic_update_plan("operator"))

            # 未配置 Coins 策略路径时如实返回 unconfigured
            self.assertEqual(read_coins_linkage(replace(cfg, coins_player_sync_policy_path=""))["status"], "unconfigured")


if __name__ == "__main__":
    unittest.main()
