"""Obtain a finished card or compose the same card from verified source art."""
from __future__ import annotations

import io
import re
import urllib.request
from functools import lru_cache
from http.client import HTTPException
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont, ImageOps

from 球员维护工具.admin_client import _NoRedirect
from 球员维护工具.player_database import PlayerDatabaseError
from .card_images import MAX_INPUT_BYTES, decode_image, encode_card_image
from .client_factory import player_client
from .futgg_cards import CardFetchError
from .repository import StateError

STATS = ("PAC", "SHO", "PAS", "DRI", "DEF", "PHY")
CARD_FIELDS = ("FUTBIN ID", "name", "Version", "Rating", "Position", "AlternativePositions",
               "Club", "Nation", *STATS)
ID = re.compile(r"[1-9][0-9]{0,11}")
GOLD, INK = "#f5dfa9", "#10101a"


def _download(url):
    try:
        with urllib.request.build_opener(_NoRedirect()).open(url, timeout=8) as response:
            data = response.read(MAX_INPUT_BYTES + 1)
        image = decode_image(data, "webp" if data.startswith(b"RIFF") else "png")
        low, high = image.convert("L").getextrema()
        if min(image.size) >= 96 and image.getbbox() and low != high:
            return image
    except (OSError, HTTPException, ValueError):
        pass
    raise StateError("CARD_ART_UNAVAILABLE")


def _source_card(settings, fid, player_id, resource_id):
    if settings.source_transport == "http_unverified":
        raise StateError("SOURCE_TRANSPORT_UNVERIFIED")
    try:
        row = player_client(settings).get_card(fid)
    except (PlayerDatabaseError, RuntimeError, ValueError):
        raise StateError("CARD_ART_UNAVAILABLE") from None
    if (str(row.get("futbin_id")) != fid or str(row.get("resource_id")) != resource_id
            or (player_id and str(row.get("playerid")) != player_id)):
        raise StateError("CARD_ART_MISMATCH")
    return row


def _asset(row, key):
    url = str(row.get(key) or "")
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not re.fullmatch(r"cdn[0-9]*\.futbin\.com", parsed.netloc):
        raise StateError("CARD_ART_UNAVAILABLE")
    base = "/content/fifa27/img/"
    if key == "image":
        if parsed.path not in {base + "players/" + prefix + str(row[k]) + ".png"
                               for k in ("playerid", "resource_id") for prefix in ("", "p")}:
            raise StateError("CARD_ART_MISMATCH")
    elif not re.fullmatch(base + r"cards/(?:hd/)?[A-Za-z0-9_-]+\.png", parsed.path):
        raise StateError("CARD_ART_UNAVAILABLE")
    return _download(url)


@lru_cache(maxsize=48)
def _font(size):
    for name in ("LiberationSans-Bold.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    raise StateError("CARD_FONT_UNAVAILABLE")


def _label(draw, x, y, value, size, width, color=GOLD):
    font = _font(size)
    left, top, right, bottom = draw.textbbox((0, 0), value, font=font)
    if right - left > width:
        font = _font(max(10, int(size * width / (right - left))))
        left, top, right, bottom = draw.textbbox((0, 0), value, font=font)
        if right - left > width + 2:
            raise StateError("CARD_FIELDS_INCOMPLETE")
    draw.text((x - (left + right) / 2, y - (top + bottom) / 2), value, font=font, fill=color)


def _fields(row):
    rating, *stats = [str(row.get(k) or "").strip().removesuffix(".0") for k in ("Rating", *STATS)]
    pos = str(row.get("Position") or "").strip().upper()
    alt = row.get("AlternativePositions") or ""
    if isinstance(alt, (tuple, list)):
        alt = ",".join(map(str, alt))
    positions = [p.rstrip("+") for p in re.split(r"[,;/\s]+", str(alt).upper()) if p and p != "-"]
    others = list(dict.fromkeys(p for p in positions if p != pos.rstrip("+")))
    if (not all(re.fullmatch("[1-9][0-9]?", v) for v in [rating, *stats])
            or not re.fullmatch(r"[A-Z]{2,3}\+{0,2}", pos) or len(others) > 6
            or any(not re.fullmatch(r"[A-Z]{2,3}", p) for p in others)
            or not str(row.get("name") or "").strip() or not str(row.get("Version") or "").strip()):
        raise StateError("CARD_FIELDS_INCOMPLETE")
    return rating, pos, others, stats


def _render(row, title, original=None, portrait=None, frame=None):
    rating, pos, others, stats = _fields(row)
    signature = title.casefold().endswith("/signature")
    size = (538, 662)
    if original is not None:
        canvas = original.resize(size, Image.LANCZOS)
        # Erase the previous right-hand badge even when positions were removed.
        badge = [y for y in range(142, 365) if canvas.getpixel((515, y))[3] > 160
                 and max(canvas.getpixel((515, y))[:3]) < 45]
        if len(badge) >= 15:
            bottom = min(366, max(badge) + 10)
            canvas.paste((0, 0, 0, 0), (502, 141, 538, bottom))
            canvas.paste(INK, (450, 141, 502, bottom))
    else:
        canvas = Image.new("RGBA", size)
        draw = ImageDraw.Draw(canvas)
        draw.polygon([(35, 95), (269, 18), (503, 95), (503, 578), (269, 646), (35, 578)],
                     fill=INK, outline=GOLD, width=5)
        if frame is not None:
            canvas.alpha_composite(frame.resize(size, Image.LANCZOS))
        person = ImageOps.contain(portrait, (422, 355), Image.LANCZOS)
        canvas.alpha_composite(person, ((size[0] - person.width) // 2, 426 - person.height))
    draw = ImageDraw.Draw(canvas)
    if original is None:
        draw.rounded_rectangle((49, 410, 489, 578), 16, fill=INK, outline=GOLD, width=2)
        _label(draw, 269, 431, str(row["name"]), 30, 395)
        _label(draw, 269, 463, str(row["Version"]) + (" / Signature" if signature else ""), 22, 397, "white")
        affiliation = " · ".join(str(row[k]) for k in ("Nation", "Club") if row.get(k))
        if affiliation:
            _label(draw, 269, 561, affiliation, 17, 360)
    draw.rounded_rectangle((67, 102, 191, 224), 14, fill=INK)
    _label(draw, 129, 136, rating, 64, 112)
    _label(draw, 129, 194, pos, 32, 115)
    if others:
        end = 152 + len(others) * 34
        draw.rounded_rectangle((449, 141, 526, end), 10, fill=INK, outline=GOLD, width=2)
        for i, other in enumerate(others):
            _label(draw, 488, 163 + i * 34, other, 23, 66)
    compact = signature
    y = 489 if compact else 478
    h = 44 if compact else 68
    draw.rounded_rectangle((51, y, 487, y + h), 9, fill=INK)
    labels = ("DIV", "HAN", "KIC", "REF", "SPD", "POS") if pos.rstrip("+") == "GK" else STATS
    for i, (label, value) in enumerate(zip(labels, stats)):
        x = 94 + i * 70
        _label(draw, x, y + h * .24, label, 14 if compact else 19, 60)
        _label(draw, x, y + h * .70, value, 23 if compact else 33, 60, "white")
    buf = io.BytesIO()
    canvas.save(buf, "PNG")
    return buf.getvalue()


def _compose(settings, row, title, live, source):
    _fields(row)
    formats = live.get("_format")
    url = (formats.get("icon_format") if isinstance(formats, dict) else None) or live.get("full_url")
    if ID.fullmatch(str(live.get("icon") or "")) and re.fullmatch(r"https://b2c-static\.p2pah\.cn/images/[A-Za-z0-9_/-]+\.(png|webp)", str(url)):
        try:
            original = _download(url)
        except StateError:
            original = None
        if original and original.width >= 300 and abs(original.width / original.height - 538 / 662) < .025:
            return _render(row, title, original=original), "CARD_COMPOSED_ADMIN"
    source = source or _source_card(settings, str(row["FUTBIN ID"]), row["playerid"], row["resource_id"])
    portrait = _asset(source, "image")
    try:
        frame = _asset(source, "card_image")
    except StateError:
        frame = None
    return _render(row, title, portrait=portrait, frame=frame), "CARD_COMPOSED_SOURCE"


def obtain_card(settings, row, title, fetch, *, live=None, paused=""):
    """Return encoded bytes, dimensions, evidence and the original fetch outcome."""
    pid = str(row.get("playerid") or "")
    rid = str(row.get("resource_id") or "")
    fid = str(row.get("FUTBIN ID") or "")
    source = None
    if not ID.fullmatch(fid) or not ID.fullmatch(rid):
        raise CardFetchError("EA_CARD_ID_MISSING", ())
    if not pid:  # A candidate snapshot collected before playerid was recorded.
        try:
            source = _source_card(settings, fid, pid, rid)
            pid = str(source.get("playerid") or "")
        except StateError as exc:
            raise CardFetchError(str(exc), ()) from None
    if not ID.fullmatch(pid):
        raise CardFetchError("EA_CARD_ID_MISSING", ())
    events = ()
    try:
        if paused:
            raise CardFetchError(paused, (paused,))
        raw, events = fetch(pid, rid)
        encoded, size = encode_card_image(raw, "png", settings.image_output_format)
        return encoded, size, events, ""
    except StateError as exc:
        failure = str(exc)
        events = tuple(getattr(exc, "events", events)) or (failure,)
    try:
        content, kind = _compose(settings, {**row, "playerid": pid, "resource_id": rid}, title, live or {}, source)
        encoded, size = encode_card_image(content, "png", settings.image_output_format)
        return encoded, size, (*events, kind), failure
    except (ValueError, OSError) as exc:
        code = str(exc) if isinstance(exc, StateError) else "CARD_ART_UNAVAILABLE"
        raise CardFetchError(failure, (*events, code)) from None
