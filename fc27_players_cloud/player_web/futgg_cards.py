"""Read FC27 full-card artwork from FUT.GG using the two EA identities."""
from __future__ import annotations

import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.request
from http.client import HTTPException
from urllib.parse import urlencode, urljoin

from 球员维护工具.admin_client import _NoRedirect

from .card_images import MAX_INPUT_BYTES, decode_image
from .repository import StateError


PAGE_ORIGIN = "https://www.fut.gg"
ASSET_ROOT = "https://game-assets.fut.gg/cdn-cgi/image/quality=92,width=440,format=png/"
READER_ROOT = "https://r.jina.ai/"
IMAGE_RELAY = "https://images.weserv.nl/"
MAX_PAGE_BYTES = 4 * 1024 * 1024
DEFAULT_UA = "FS-Workbench/1.0"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
PROXY_TRIES = 10
PROXY_GAP_SECONDS = 0.3
STEALTH_MAX_LAUNCHES = 6
STEALTH_WINDOW_SECONDS = 1800
CHROME_CANDIDATES = ("/opt/google/chrome/chrome", "/usr/bin/google-chrome",
                     "/usr/bin/google-chrome-stable")
RETRYABLE_PROXY_REASONS = {"FUTGG_PROXY_BLOCKED", "FUTGG_PROXY_RATE_LIMITED",
                           "FUTGG_PROXY_UNAVAILABLE"}
_REQUEST_LOCK = threading.Lock()
_next_request = 0.0
_pauses: dict[str, tuple[float, str]] = {}
_stealth_budget = {"launches": 0, "since": 0.0}


class CardFetchError(StateError):
    def __init__(self, reason: str, events: tuple[str, ...]):
        super().__init__(reason)
        self.events = events


def _pause(channel: str, *, rate_limited: bool = False) -> StateError:
    if channel == "relay":
        reason = "FUTGG_RELAY_RATE_LIMITED" if rate_limited else "FUTGG_RELAY_BLOCKED"
        cooldown = "FUTGG_RELAY_PAUSED"
    else:
        reason = "FUTGG_PAUSED" if rate_limited else "FUTGG_DIRECT_BLOCKED"
        cooldown = "FUTGG_PAUSED" if rate_limited else "FUTGG_DIRECT_COOLDOWN"
    _pauses[channel] = (time.monotonic() + 60, cooldown)
    return StateError(reason)


def _blocked(channel: str, url: str, status: int | None, *, challenge: bool) -> CardFetchError:
    rate_limited = status == 429
    if channel == "proxy":
        # A rotating proxy fails on some exit IPs; the caller retries another IP.
        reason = "FUTGG_PROXY_RATE_LIMITED" if rate_limited else "FUTGG_PROXY_BLOCKED"
    else:
        reason = str(_pause(channel, rate_limited=rate_limited))
    stage = "图片 CDN" if url.startswith(ASSET_ROOT) else "球员页面" if url.startswith(PAGE_ORIGIN + "/") else "中继"
    route = {"proxy": "代理", "direct": "直连", "relay": "中继"}[channel]
    evidence = [route, stage]
    if isinstance(status, int):
        evidence.append(f"HTTP {status}")
    if challenge:
        evidence.append("站点验证页")
    return CardFetchError(reason, (" · ".join(evidence),))


def _read(opener, url: str, limit: int, mime: str, *, channel: str = "direct",
          ua: str = DEFAULT_UA) -> bytes:
    global _next_request
    with _REQUEST_LOCK:
        tick = time.monotonic()
        until, reason = _pauses.get(channel, (0.0, ""))
        if tick < until:
            raise StateError(reason)
        timeout = 4 if channel == "direct" else 12
        gap = 1
        if channel == "proxy":
            timeout, gap = 15, 0.2
        time.sleep(max(0, _next_request - tick))
        try:
            request = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": mime})
            with opener(request, timeout=timeout) as response:
                if response.headers.get("cf-mitigated", "").lower() == "challenge":
                    raise _blocked(channel, url, getattr(response, "status", None), challenge=True)
                if response.headers.get_content_type() != mime:
                    raise StateError("FUTGG_RESPONSE_FORMAT")
                data = response.read(limit + 1)
                if not 1 <= len(data) <= limit:
                    raise StateError("FUTGG_RESPONSE_SIZE")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 429) and exc.headers.get("cf-mitigated", "").lower() != "challenge":
                raise
            with exc:
                raise _blocked(channel, url, exc.code, challenge=exc.headers.get("cf-mitigated", "").lower() == "challenge") from None
        finally:
            _next_request = time.monotonic() + gap


def _asset_path(page: bytes, card: str) -> str:
    pattern = rb"2027/futgg-player-item-card/" + card.encode("ascii") + rb"\.[a-f0-9]{64}\.webp"
    paths = set(re.findall(pattern, page))
    if len(paths) != 1:
        raise StateError("FUTGG_CARD_AMBIGUOUS" if paths else "FUTGG_CARD_NOT_FOUND")
    return paths.pop().decode("ascii")


def _page_html(opener, entry: str, player_id: str, card: str, *,
               channel: str = "direct", ua: str = DEFAULT_UA) -> bytes:
    canonical = re.compile(rf"{re.escape(PAGE_ORIGIN)}/players/{player_id}-[a-z0-9%_-]+/{card}/")
    try:
        return _read(opener, entry, MAX_PAGE_BYTES, "text/html", channel=channel, ua=ua)
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 307, 308):
            raise
        with exc:
            target = urljoin(entry, exc.headers.get("Location", ""))
            if not canonical.fullmatch(target):
                raise StateError("FUTGG_IDENTITY_MISMATCH") from None
        return _read(opener, target, MAX_PAGE_BYTES, "text/html", channel=channel, ua=ua)


def _asset_bytes(opener, path: str, *, channel: str = "direct", ua: str = DEFAULT_UA) -> bytes:
    return _read(opener, ASSET_ROOT + path, MAX_INPUT_BYTES, "image/png", channel=channel, ua=ua)


def _direct_image(opener, entry: str, player_id: str, card: str, *,
                  channel: str = "direct", ua: str = DEFAULT_UA) -> bytes:
    html = _page_html(opener, entry, player_id, card, channel=channel, ua=ua)
    return _asset_bytes(opener, _asset_path(html, card), channel=channel, ua=ua)


def _proxy_url() -> str:
    return os.environ.get("FUTGG_PROXY", "").strip()


def _proxy_opener(proxy: str):
    handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    return urllib.request.build_opener(_NoRedirect(), handler).open


def _proxy_retry(operation, prefix: tuple[str, ...]) -> bytes:
    reason = "FUTGG_PROXY_BLOCKED"
    evidence: tuple[str, ...] = (reason,)
    for attempt in range(PROXY_TRIES):
        try:
            return operation()
        except urllib.error.HTTPError as exc:
            with exc:
                if exc.code == 404:
                    raise StateError("FUTGG_CARD_NOT_FOUND") from None
                reason = f"FUTGG_PROXY_HTTP_{exc.code}"
                evidence = (reason,)
        except CardFetchError as exc:
            # Keep the stage/status evidence from _blocked for the receipt.
            reason = str(exc)
            evidence = exc.events
            if reason not in RETRYABLE_PROXY_REASONS:
                raise
        except StateError as exc:
            reason = str(exc)
            evidence = (reason,)
            if reason not in RETRYABLE_PROXY_REASONS:
                raise
        except (OSError, HTTPException):
            reason = "FUTGG_PROXY_UNAVAILABLE"
            evidence = (reason,)
        if attempt + 1 < PROXY_TRIES:
            time.sleep(PROXY_GAP_SECONDS)
    raise CardFetchError(reason, (*prefix, *evidence))


def _proxy_image(opener, entry: str, player_id: str, card: str,
                 prefix: tuple[str, ...]) -> tuple[bytes, tuple[str, ...]]:
    html = _proxy_retry(lambda: _page_html(opener, entry, player_id, card,
                                           channel="proxy", ua=BROWSER_UA), prefix)
    path = _asset_path(html, card)
    content = _proxy_retry(lambda: _asset_bytes(opener, path, channel="proxy", ua=BROWSER_UA), prefix)
    return content, (*prefix, "FUTGG_PROXY_OK")


def _header(response, name: str) -> str:
    headers = getattr(response, "headers", None)
    if not headers:
        return ""
    try:
        value = headers.get(name)
        if value:
            return str(value)
    except AttributeError:
        pass
    wanted = name.lower()
    items = getattr(headers, "items", None)
    if callable(items):
        for key, value in items():
            if str(key).lower() == wanted and value:
                return str(value)
    return ""


def _scrapling_enabled() -> bool:
    """Use Scrapling's HTTP Fetcher when its package is available."""
    if os.environ.get("FUTGG_SCRAPLING_ENABLED", "1").strip().lower() in {"0", "false", "no", "off"}:
        return False
    try:
        from scrapling.fetchers import Fetcher  # noqa: F401
    except Exception:  # noqa: BLE001 - optional dependency
        return False
    return True


def _scrapling_get(url: str, proxy: str, accept: str, *, follow_redirects: bool = False):
    from scrapling.fetchers import Fetcher
    return Fetcher.get(url, proxy=proxy, timeout=20, follow_redirects=follow_redirects,
                       impersonate="chrome",
                       headers={"User-Agent": BROWSER_UA, "Accept": accept})


def _scrapling_page(entry: str, player_id: str, card: str, proxy: str) -> bytes:
    canonical = re.compile(rf"{re.escape(PAGE_ORIGIN)}/players/{player_id}-[a-z0-9%_-]+/{card}/")
    try:
        response = _scrapling_get(entry, proxy, "text/html")
    except Exception:  # noqa: BLE001 - network/fingerprint failure is a lost exit
        raise StateError("FUTGG_PROXY_UNAVAILABLE") from None
    status = int(getattr(response, "status", 0) or 0)
    if status in (301, 302, 307, 308):
        target = urljoin(entry, _header(response, "location"))
        if not canonical.fullmatch(target):
            raise StateError("FUTGG_IDENTITY_MISMATCH")
        try:
            response = _scrapling_get(target, proxy, "text/html")
        except Exception:  # noqa: BLE001
            raise StateError("FUTGG_PROXY_UNAVAILABLE") from None
        status = int(getattr(response, "status", 0) or 0)
    if status != 200:
        raise _blocked("proxy", entry, status, challenge=status in (403, 429))
    body = getattr(response, "body", b"") or b""
    if not 1 <= len(body) <= MAX_PAGE_BYTES:
        raise StateError("FUTGG_RESPONSE_SIZE")
    return body


def _scrapling_asset(path: str, proxy: str) -> bytes:
    url = ASSET_ROOT + path
    try:
        response = _scrapling_get(url, proxy, "image/png", follow_redirects=True)
    except Exception:  # noqa: BLE001
        raise StateError("FUTGG_PROXY_UNAVAILABLE") from None
    status = int(getattr(response, "status", 0) or 0)
    if status != 200:
        raise _blocked("proxy", url, status, challenge=status in (403, 429))
    body = getattr(response, "body", b"") or b""
    if _header(response, "content-type").split(";")[0].strip() != "image/png":
        raise StateError("FUTGG_RESPONSE_FORMAT")
    if not 1 <= len(body) <= MAX_INPUT_BYTES:
        raise StateError("FUTGG_RESPONSE_SIZE")
    return body


def _scrapling_image(entry: str, player_id: str, card: str, proxy: str,
                     prefix: tuple[str, ...]) -> tuple[bytes, tuple[str, ...]]:
    html = _proxy_retry(lambda: _scrapling_page(entry, player_id, card, proxy), prefix)
    path = _asset_path(html, card)
    content = _proxy_retry(lambda: _scrapling_asset(path, proxy), prefix)
    return content, (*prefix, "FUTGG_SCRAPLING_OK")


def _chrome_path() -> str:
    for path in CHROME_CANDIDATES:
        if os.path.exists(path):
            return path
    return shutil.which("google-chrome") or shutil.which("google-chrome-stable") or ""


def _stealth_enabled() -> bool:
    """Last resort: a real browser can clear the site's interstitial when HTTP exits cannot."""
    if os.environ.get("FUTGG_SCRAPLING_STEALTH", "1").strip().lower() in {"0", "false", "no", "off"}:
        return False
    try:
        from scrapling.fetchers import StealthyFetcher  # noqa: F401
    except Exception:  # noqa: BLE001 - optional dependency
        return False
    return bool(_chrome_path())


def _stealth_launch() -> bool:
    """A browser start costs seconds and memory, so cap launches inside a run window."""
    now = time.monotonic()
    if now - _stealth_budget["since"] > STEALTH_WINDOW_SECONDS:
        _stealth_budget["since"] = now
        _stealth_budget["launches"] = 0
    if _stealth_budget["launches"] >= STEALTH_MAX_LAUNCHES:
        return False
    _stealth_budget["launches"] += 1
    return True


def _stealth_get(url: str, proxy: str):
    from scrapling.fetchers import StealthyFetcher
    return StealthyFetcher.fetch(
        url, headless=True, real_chrome=True, solve_cloudflare=True, proxy=proxy,
        timeout=60_000, network_idle=True,
        extra_flags=["--no-sandbox", "--disable-dev-shm-usage"])


def _stealth_body(response, limit: int, mime: str, stage: str) -> bytes:
    status = int(getattr(response, "status", 0) or 0)
    if status != 200:
        raise CardFetchError("FUTGG_STEALTH_BLOCKED",
                             (f"代理 · {stage} · 浏览器通道 · HTTP {status}",))
    if _header(response, "content-type").split(";")[0].strip() != mime:
        raise StateError("FUTGG_RESPONSE_FORMAT")
    body = getattr(response, "body", b"") or b""
    if not 1 <= len(body) <= limit:
        raise StateError("FUTGG_RESPONSE_SIZE")
    return body


def _stealth_page(entry: str, player_id: str, card: str, proxy: str) -> bytes:
    canonical = re.compile(rf"{re.escape(PAGE_ORIGIN)}/players/{player_id}-[a-z0-9%_-]+/{card}/")
    try:
        response = _stealth_get(entry, proxy)
    except Exception:  # noqa: BLE001 - browser or proxy failure is a lost attempt
        raise StateError("FUTGG_STEALTH_UNAVAILABLE") from None
    if not canonical.fullmatch(str(getattr(response, "url", "") or "")):
        raise StateError("FUTGG_IDENTITY_MISMATCH")
    return _stealth_body(response, MAX_PAGE_BYTES, "text/html", "球员页面")


def _stealth_asset(path: str, proxy: str) -> bytes:
    try:
        response = _stealth_get(ASSET_ROOT + path, proxy)
    except Exception:  # noqa: BLE001
        raise StateError("FUTGG_STEALTH_UNAVAILABLE") from None
    return _stealth_body(response, MAX_INPUT_BYTES, "image/png", "图片 CDN")


def _stealth_image(entry: str, player_id: str, card: str, proxy: str,
                   prefix: tuple[str, ...]) -> tuple[bytes, tuple[str, ...]]:
    if not _stealth_launch():
        raise CardFetchError("FUTGG_STEALTH_BUDGET", (*prefix, "FUTGG_STEALTH_BUDGET"))
    html = _stealth_page(entry, player_id, card, proxy)
    path = _asset_path(html, card)
    try:
        content = _proxy_retry(lambda: _asset_bytes(_proxy_opener(proxy), path,
                                                    channel="proxy", ua=BROWSER_UA), prefix)
    except CardFetchError:
        # The page needed the browser, so the CDN may too; reuse one more launch.
        if not _stealth_launch():
            raise
        content = _stealth_asset(path, proxy)
    return content, (*prefix, "FUTGG_STEALTH_OK")


def _relay_image(opener, entry: str, card: str,
                 prefix: tuple[str, ...]) -> tuple[bytes, tuple[str, ...]]:
    step = "FUTGG_RELAY_READER"
    try:
        page = _read(opener, READER_ROOT + entry, MAX_PAGE_BYTES, "text/plain", channel="relay")
        path = _asset_path(page, card)
        step = "FUTGG_RELAY_IMAGE"
        query = urlencode({"url": f"game-assets.fut.gg/{path}", "w": 440, "output": "png"})
        content = _read(opener, IMAGE_RELAY + "?" + query, MAX_INPUT_BYTES, "image/png", channel="relay")
        try:
            with decode_image(content, "png") as image:
                if image.width > 440 or image.getextrema()[3][0] == 255:
                    raise StateError("INVALID_IMAGE")
        except StateError:
            raise StateError("FUTGG_RELAY_INVALID_IMAGE") from None
        return content, (*prefix, "FUTGG_RELAY_OK")
    except StateError as exc:
        reason = str(exc)
    except urllib.error.HTTPError as exc:
        with exc:
            reason = f"{step}_HTTP_{exc.code}"
    except (OSError, HTTPException):
        reason = f"{step}_UNAVAILABLE"
    raise CardFetchError(reason, (*prefix, reason)) from None


def fetch_dynamic_card_image(player_id: str, resource_id: str) -> tuple[bytes, tuple[str, ...]]:
    """Use the configured collection route from the first request in a player update.

    The proxy rotates its exit IP on every request, so a blocked exit is only a
    lost attempt; retry the page and image across exits before failing the card.
    When every HTTP exit is challenged, one real browser clears the site's
    interstitial instead of dropping the card.
    """
    if not all(re.fullmatch(r"[1-9][0-9]{0,11}", value) for value in (player_id, resource_id)):
        raise StateError("EA_CARD_ID_MISSING")
    card = f"27-{resource_id}"
    entry = f"{PAGE_ORIGIN}/players/{player_id}/{card}/"
    proxy = _proxy_url()
    if proxy:
        prefix: tuple[str, ...] = ()
        if _scrapling_enabled():
            try:
                return _scrapling_image(entry, player_id, card, proxy, prefix)
            except CardFetchError as exc:
                prefix = exc.events
            except StateError as exc:
                prefix = (str(exc),)
        try:
            return _proxy_image(_proxy_opener(proxy), entry, player_id, card, prefix)
        except CardFetchError as exc:
            # A dead proxy also breaks the browser; keep FUTGG_PROXY_UNAVAILABLE
            # so the caller stops the round instead of retrying every card.
            if str(exc) == "FUTGG_PROXY_UNAVAILABLE" or not _stealth_enabled():
                raise
            try:
                return _stealth_image(entry, player_id, card, proxy, ())
            except CardFetchError as stealth_exc:
                raise CardFetchError(str(stealth_exc), (*exc.events, *stealth_exc.events)) from None
            except StateError as stealth_exc:
                raise CardFetchError(str(stealth_exc), (*exc.events, str(stealth_exc))) from None
    opener = urllib.request.build_opener(_NoRedirect()).open
    try:
        data = _direct_image(opener, entry, player_id, card, channel="direct")
    except urllib.error.HTTPError as exc:
        with exc:
            raise StateError("FUTGG_CARD_NOT_FOUND" if exc.code == 404 else f"FUTGG_HTTP_{exc.code}") from None
    except (OSError, HTTPException):
        raise StateError("FUTGG_DIRECT_UNAVAILABLE") from None
    return data, ("FUTGG_DIRECT_OK",)


def fetch_card_image(player_id: str, resource_id: str) -> tuple[bytes, tuple[str, ...]]:
    if not all(re.fullmatch(r"[1-9][0-9]{0,11}", value) for value in (player_id, resource_id)):
        raise StateError("EA_CARD_ID_MISSING")
    card = f"27-{resource_id}"
    entry = f"{PAGE_ORIGIN}/players/{player_id}/{card}/"
    opener = urllib.request.build_opener(_NoRedirect()).open
    try:
        return _direct_image(opener, entry, player_id, card), ("FUTGG_DIRECT_OK",)
    except urllib.error.HTTPError as exc:
        with exc:
            raise StateError("FUTGG_CARD_NOT_FOUND" if exc.code == 404 else "FUTGG_HTTP_ERROR") from None
    except StateError as exc:
        direct_reason = str(exc)
        if direct_reason not in ("FUTGG_DIRECT_BLOCKED", "FUTGG_DIRECT_COOLDOWN"):
            raise
    except (OSError, HTTPException):
        direct_reason = "FUTGG_UNAVAILABLE"
    events: tuple[str, ...] = (direct_reason,)
    proxy_reason = direct_reason
    proxy = _proxy_url()
    if proxy:
        try:
            return _proxy_image(_proxy_opener(proxy), entry, player_id, card, events)
        except CardFetchError as exc:
            events = exc.events
            proxy_reason = str(exc)
    if os.environ.get("FUTGG_RELAY_ENABLED", "1").strip().lower() in {"0", "false", "no", "off"}:
        if len(events) > 1:
            raise CardFetchError(proxy_reason, events)
        raise StateError(proxy_reason)
    return _relay_image(opener, entry, card, events)
