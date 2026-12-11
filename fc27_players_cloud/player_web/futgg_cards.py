"""Read FC27 full-card artwork from FUT.GG using the two EA identities."""
from __future__ import annotations

import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin

from 球员维护工具.admin_client import _NoRedirect

from .card_images import MAX_INPUT_BYTES
from .repository import StateError


PAGE_ORIGIN = "https://www.fut.gg"
ASSET_ROOT = "https://game-assets.fut.gg/cdn-cgi/image/quality=92,width=440,format=png/"
_REQUEST_LOCK = threading.Lock()
_next_request = 0.0
_paused_until = 0.0


def _read(opener, url: str, limit: int, mime: str) -> bytes:
    global _next_request, _paused_until
    with _REQUEST_LOCK:
        tick = time.monotonic()
        if tick < _paused_until:
            raise StateError("FUTGG_PAUSED")
        time.sleep(max(0, _next_request - tick))
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "FS-Workbench/1.0", "Accept": mime})
            with opener(request, timeout=8) as response:
                if response.headers.get_content_type() != mime:
                    raise StateError("FUTGG_RESPONSE_FORMAT")
                data = response.read(limit + 1)
                if not 1 <= len(data) <= limit:
                    raise StateError("FUTGG_RESPONSE_SIZE")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                _paused_until = time.monotonic() + 60
            raise
        finally:
            _next_request = time.monotonic() + 1


def fetch_card_image(player_id: str, resource_id: str) -> bytes:
    if not all(re.fullmatch(r"[1-9][0-9]{0,11}", value) for value in (player_id, resource_id)):
        raise StateError("EA_CARD_ID_MISSING")
    card = f"27-{resource_id}"
    entry = f"{PAGE_ORIGIN}/players/{player_id}/{card}/"
    canonical = re.compile(rf"{re.escape(PAGE_ORIGIN)}/players/{player_id}-[a-z0-9%_-]+/{card}/")
    opener = urllib.request.build_opener(_NoRedirect()).open
    try:
        try:
            html = _read(opener, entry, 4 * 1024 * 1024, "text/html")
        except urllib.error.HTTPError as exc:
            if exc.code not in (301, 302, 307, 308):
                raise
            with exc:
                target = urljoin(entry, exc.headers.get("Location", ""))
                if not canonical.fullmatch(target):
                    raise StateError("FUTGG_IDENTITY_MISMATCH") from None
            html = _read(opener, target, 4 * 1024 * 1024, "text/html")
        pattern = rb"2027/futgg-player-item-card/" + card.encode("ascii") + rb"\.[a-f0-9]{64}\.webp"
        paths = set(re.findall(pattern, html))
        if len(paths) != 1:
            raise StateError("FUTGG_CARD_AMBIGUOUS" if paths else "FUTGG_CARD_NOT_FOUND")
        return _read(opener, ASSET_ROOT + paths.pop().decode("ascii"), MAX_INPUT_BYTES, "image/png")
    except urllib.error.HTTPError as exc:
        with exc:
            if exc.code == 404:
                raise StateError("FUTGG_CARD_NOT_FOUND") from None
            if exc.code in (403, 429):
                raise StateError("FUTGG_PAUSED") from None
            raise StateError("FUTGG_HTTP_ERROR") from None
    except StateError:
        raise
    except (OSError, ValueError):
        raise StateError("FUTGG_UNAVAILABLE") from None
