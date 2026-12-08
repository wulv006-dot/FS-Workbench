"""Read MMOEXP's public FC27 Coins 100K offer; never submits an order or price change."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
from http.cookiejar import CookieJar
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Lock
from urllib.parse import urlencode
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from urllib.response import addinfourl

sys.path.insert(0, "/opt/fs-sports-outbound")
import sports_outbound


PAGE_URL = "https://www.mmoexp.com/Fc-27/Coins.html"
GOODS_URL = "https://www.mmoexp.com/ajax/goods"
STATE_FILE = Path(os.environ.get("FC27_STOREFRONT_STATE",
                                 "/var/lib/fc27-cloud/monitor/storefront.json"))
PLATFORMS = {"ps": "PS", "xbox": "XBOX", "pc": "PC"}


class ProductPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cid = None
        self.servers = {}

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "div" and attrs.get("id") == "container":
            self.cid = attrs.get("data-cid")
        if tag == "li" and attrs.get("data-code") in PLATFORMS:
            code = attrs["data-code"]
            if code in self.servers:
                raise ValueError("platform_mapping_ambiguous")
            self.servers[code] = attrs


class HTTPSRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith('https://'):
            raise URLError('source_unavailable')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class PublicHTTPSPool(HTTPSHandler):
    def __init__(self):
        super().__init__()
        self._idle = {}
        self._lock = Lock()

    def https_open(self, req):
        if req._tunnel_host:
            return super().https_open(req)
        with self._lock:
            idle = self._idle.setdefault(req.host, [])
            connection = idle.pop() if idle else None
        if connection is None:
            connection = HTTPSConnection(req.host, timeout=req.timeout)
        try:
            if connection.sock is not None:
                connection.sock.settimeout(req.timeout)
            connection.request(req.get_method(), req.selector, req.data, dict(req.header_items()))
            with connection.getresponse() as upstream:
                limit = 2000000
                data = upstream.read(limit + 1)
                if len(data) > limit or not upstream.isclosed():
                    raise ValueError('source_unavailable')
                response = addinfourl(BytesIO(data), upstream.headers, req.full_url, upstream.status)
                response.msg = upstream.reason
            if connection.sock is not None:
                with self._lock:
                    if len(idle) < 3:
                        idle.append(connection)
                        connection = None
            return response
        finally:
            if connection is not None:
                connection.close()

    def close(self):
        for idle in self._idle.values():
            for connection in idle:
                connection.close()
        self._idle.clear()


class PublicSession:
    def __init__(self):
        self.pool = PublicHTTPSPool()
        self.opener = build_opener(self.pool, HTTPSRedirect(), HTTPCookieProcessor(CookieJar()))

    def __enter__(self):
        return self

    def __exit__(self, *errors):
        self.pool.close()

    def fetch(self, url, data, limit):
        headers = {"User-Agent": "Mozilla/5.0 (compatible; FC27-price-monitor/1.0)",
                   "Accept": "text/html,application/json", "Cache-Control": "no-cache", "Pragma": "no-cache"}
        if data is not None:
            headers.update({"Referer": PAGE_URL, "Content-Type": "application/x-www-form-urlencoded"})
        with self.opener.open(Request(url, data=data, headers=headers), timeout=18) as response:
            body = response.read(limit + 1)
        if not body or len(body) > limit:
            raise ValueError('source_unavailable')
        return body


def fetch(url, form=None, limit=2000000, session=None):
    data = urlencode(form).encode() if form is not None else None
    try:
        body = sports_outbound.fetch(url, data,
                                     {"Referer": PAGE_URL, "Content-Type": "application/x-www-form-urlencoded",
                                      "Cache-Control": "no-cache"}, timeout=18, limit=limit)
        if body is None:
            if session is None:
                with PublicSession() as direct:
                    body = direct.fetch(url, data, limit)
            else:
                body = session.fetch(url, data, limit)
    except (OSError, HTTPException):
        raise ValueError("source_unavailable") from None
    return body.decode("utf-8", "strict")


def page_mapping(html):
    if html.startswith('"'):
        try:
            html = json.loads(html)
        except (json.JSONDecodeError, TypeError):
            raise ValueError("product_page_invalid") from None
        if not isinstance(html, str):
            raise ValueError("product_page_invalid")
    if "Buy FC 27 Coins" not in html:
        raise ValueError("product_page_invalid")
    parser = ProductPage()
    parser.feed(html)
    site = re.search(r"\bconst\s+site_id\s*=\s*`([0-9]+)`", html)
    if (parser.cid != "9623" or not site or site.group(1) != "266"
            or set(parser.servers) != set(PLATFORMS)):
        raise ValueError("product_mapping_changed")
    for code, row in parser.servers.items():
        if (row.get("data-gid") != "1327" or row.get("data-sign") != "$"
                or not str(row.get("data-id", "")).isdigit()):
            raise ValueError("product_mapping_changed")
    return {"cid": parser.cid, "site_id": site.group(1),
            "servers": {code: row["data-id"] for code, row in parser.servers.items()}}


def positive(value, code):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(code) from None
    if not number.is_finite() or number <= 0:
        raise ValueError(code)
    return number


def display_evidence(item, total, product):
    """Anonymous advertised terms are separate from merchandise and paid prices."""
    raw = item.get('price_discount_format')
    result = dict(display_package_usd=None, display_price_format=raw if isinstance(raw, str) else None,
                  display_status='unknown', display_metadata=None, display_regime_key=None)
    terms = ('display_promo_title', 'display_coupon_off', 'display_discount_off', 'max_reduce')
    if not any(key in item for key in terms):
        return dict(result, display_status='legacy', display_package_usd=str(total))
    if not all(key in item for key in terms) or 'price_discount_format' not in item:
        return result
    try:
        def number(value, *, maximum=None):
            if (isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)) or
                    len(str(value)) > 32 or not re.fullmatch(r'\d+(?:\.\d{1,8})?', str(value))):
                raise ValueError('display_numeric_invalid')
            parsed = Decimal(str(value))
            if not parsed.is_finite() or parsed < 0 or maximum is not None and parsed > maximum:
                raise ValueError('display_numeric_invalid')
            return parsed
        title = item['display_promo_title']
        if (not isinstance(title, str) or len(title) > 200 or
                any(ord(char) < 32 or char in '<>' for char in title)):
            raise ValueError('display_title_invalid')
        if any(str(product.get(key)) != str(expected) for key, expected in
               (('site_id', 266), ('gid', 1327), ('cid', 9623))):
            raise ValueError('display_scope_invalid')
        coupon = number(item['display_coupon_off'], maximum=100)
        discount = number(item['display_discount_off'], maximum=100)
        cap = number(item['max_reduce'])
        if not isinstance(raw, str) or len(raw) > 32 or not re.fullmatch(r'\d+(?:\.\d{1,2})?', raw):
            raise ValueError('display_price_invalid')
        displayed = number(raw)
        if displayed > total:
            raise ValueError('display_price_invalid')
        if coupon > 0:
            # Public USD page: coupon percent applies to raw merchandise cents;
            # display_discount_off may include the product discount already in raw.
            cents = (total * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
            reduction = cents * coupon / 100
            if cap > 0:
                reduction = min(reduction, (cap * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
            expected = max(Decimal(0), (cents - reduction).quantize(Decimal('1'), rounding=ROUND_HALF_UP)) / 100
            if abs(displayed - expected) > Decimal('.01'):
                raise ValueError('display_price_formula_mismatch')
        elif displayed != total:
            return result  # No proven formula for a fixed/other reduction.
        metadata = dict(basis='anonymous_public_display', currency='USD', site_id=266, gid=1327, cid=9623,
                        title=title, coupon_off_pct=format(coupon.normalize(), 'f'),
                        discount_off_pct=format(discount.normalize(), 'f'), max_reduce_usd=format(cap.normalize(), 'f'))
        digest = hashlib.sha256(json.dumps(metadata, ensure_ascii=False, sort_keys=True,
                                          separators=(',', ':')).encode('utf-8')).hexdigest()
        return dict(result, display_package_usd=str(displayed), display_status='verified',
                    display_metadata=metadata, display_regime_key=digest)
    except (ValueError, InvalidOperation):
        return dict(result, display_status='invalid')


def offer_from_response(payload):
    try:
        goods = payload["goods"]["index"]["list"]
        if not isinstance(goods, list) or len(goods) != 1 or goods[0]["unit"] != "K":
            raise ValueError("offer_mapping_changed")
        options = goods[0]["goods_list"]
        if not isinstance(options, dict):
            raise ValueError("offer_mapping_changed")
        matches = [item for item in options.values() if str(item.get("num")) == "100"]
        if len(matches) != 1:
            raise ValueError("offer_mapping_changed")
        item = matches[0]
        total = positive(item["price_discount"], "offer_price_invalid")
        bonus = Decimal(str(item["give"]))
        if not bonus.is_finite() or bonus < 0 or bonus > 100:
            raise ValueError("offer_bonus_invalid")
        sku = str(goods[0]["id"])
        if not sku.isdigit():
            raise ValueError("offer_mapping_changed")
    except (KeyError, TypeError, AttributeError):
        raise ValueError("offer_mapping_changed") from None
    effective = (total / (Decimal("100") + bonus)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    return {"package_usd": str(total), "base_k": "100", "bonus_k": str(bonus),
            "usd_per_k": str(effective), "sku_id": sku, **display_evidence(item, total, goods[0])}


def previous_rows():
    try:
        payload = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return payload.get("rows", {}) if isinstance(payload.get("rows"), dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def atomic_json(payload):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".storefront-", dir=STATE_FILE.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o640)
        os.replace(temporary, STATE_FILE)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def collect(run_id=None):
    now = datetime.now(timezone.utc).isoformat()
    rows = {platform: dict(previous_rows().get(platform) or {}) for platform in PLATFORMS.values()}
    with PublicSession() as session:
        try:
            mapping = page_mapping(fetch(PAGE_URL, session=session))
        except (ValueError, UnicodeError, subprocess.TimeoutExpired):
            mapping = None

        def price(item):
            code, platform = item
            try:
                if mapping is None:
                    raise ValueError("product_page_unavailable")
                form = {"Game_id": "1327", "top_cid": "1", "aid": mapping["servers"][code],
                        "cid": mapping["cid"], "site_id": mapping["site_id"]}
                offer = offer_from_response(json.loads(fetch(GOODS_URL, form, 100000, session)))
                checked_at = datetime.now(timezone.utc).isoformat()
                return {"platform": platform, **offer, "status": "ok",
                        "checked_at": checked_at, "error": None,
                        "display_observed_at": checked_at if offer['display_status'] == 'verified' else None}
            except (ValueError, KeyError, TypeError, UnicodeError, subprocess.TimeoutExpired):
                return {**rows[platform], "platform": platform,
                        "status": "unavailable", "error": "source_unavailable"}

        with ThreadPoolExecutor(max_workers=3, thread_name_prefix='storefront-platform') as executor:
            rows = {row['platform']: row for row in executor.map(price, PLATFORMS.items())}
    refreshed = sum(row['status'] == 'ok' for row in rows.values())
    payload = {"source": PAGE_URL, "currency": "USD", "locale": "US/USD public page",
               "package_k": 100, "collection_run_id": run_id, "last_attempt_at": now,
               "status": "ok" if refreshed == 3 else "partial" if refreshed else "unavailable",
               "rows": rows}
    atomic_json(payload)
    return payload


if __name__ == "__main__":
    result = collect(sys.argv[1] if len(sys.argv) > 1 else None)
    print(json.dumps({"status": result["status"], "last_attempt_at": result["last_attempt_at"],
                      "refreshed_platforms": [name for name, row in result["rows"].items()
                                              if row["status"] == "ok"]}))
