"""Read FC27 full-card artwork from FUT.GG using the two EA identities."""
from __future__ import annotations

import os
import re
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
_REQUEST_LOCK = threading.Lock()
_next_request = 0.0
_pauses: dict[str, tuple[float, str]] = {}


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


def _read(opener, url: str, limit: int, mime: str, *, channel: str = "direct") -> bytes:
    global _next_request
    with _REQUEST_LOCK:
        tick = time.monotonic()
        until, reason = _pauses.get(channel, (0.0, ""))
        if tick < until:
            raise StateError(reason)
        time.sleep(max(0, _next_request - tick))
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "FS-Workbench/1.0", "Accept": mime})
            with opener(request, timeout=4 if channel == "direct" else 12) as response:
                if response.headers.get("cf-mitigated", "").lower() == "challenge":
                    raise _pause(channel)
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
                raise _pause(channel, rate_limited=exc.code == 429) from None
        finally:
            _next_request = time.monotonic() + 1


def _asset_path(page: bytes, card: str) -> str:
    pattern = rb"2027/futgg-player-item-card/" + card.encode("ascii") + rb"\.[a-f0-9]{64}\.webp"
    paths = set(re.findall(pattern, page))
    if len(paths) != 1:
        raise StateError("FUTGG_CARD_AMBIGUOUS" if paths else "FUTGG_CARD_NOT_FOUND")
    return paths.pop().decode("ascii")


def _direct_image(opener, entry: str, player_id: str, card: str) -> bytes:
    canonical = re.compile(rf"{re.escape(PAGE_ORIGIN)}/players/{player_id}-[a-z0-9%_-]+/{card}/")
    try:
        html = _read(opener, entry, MAX_PAGE_BYTES, "text/html")
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 307, 308):
            raise
        with exc:
            target = urljoin(entry, exc.headers.get("Location", ""))
            if not canonical.fullmatch(target):
                raise StateError("FUTGG_IDENTITY_MISMATCH") from None
        html = _read(opener, target, MAX_PAGE_BYTES, "text/html")
    return _read(opener, ASSET_ROOT + _asset_path(html, card), MAX_INPUT_BYTES, "image/png")


def _relay_image(opener, entry: str, card: str, direct_reason: str) -> tuple[bytes, tuple[str, ...]]:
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
        return content, (direct_reason, "FUTGG_RELAY_OK")
    except StateError as exc:
        reason = str(exc)
    except urllib.error.HTTPError as exc:
        with exc:
            reason = f"{step}_HTTP_{exc.code}"
    except (OSError, HTTPException):
        reason = f"{step}_UNAVAILABLE"
    raise CardFetchError(reason, (direct_reason, reason)) from None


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
    if os.environ.get("FUTGG_RELAY_ENABLED", "1").strip().lower() in {"0", "false", "no", "off"}:
        raise StateError(direct_reason)
    return _relay_image(opener, entry, card, direct_reason)
