"""Weekly editorial overrides for FC coupon mail. Validation is atomic across both variants."""
import argparse
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit


WEEKLY_PATH = Path('/var/lib/fs-hermes-fc/maintenance-weekly-content.json')
KEYS = tuple(f'mid-{stage}-{state}' for stage in ('churn', 'long_churn')
             for state in ('issued', 'pending_register')) + ('reminder-register', 'reminder-expiry')
COPY_FIELDS = {'subject', 'preheader', 'intro', 'cta'}
IMAGE_HOSTS = {'mmoexp.com', 'www.mmoexp.com', 'assets.mmoexp.com'}
CAP = re.compile(r'\b(?:up\s+to\s*\$|capped\b|max\s+discount\b)', re.I)
PLACEHOLDER = re.compile(r'\{(?:coupon_percent|expiry_utc)\}')


def _object(value, allowed, location):
    if not isinstance(value, dict) or value.keys() - set(allowed):
        raise ValueError(f'invalid keys in {location}')


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise ValueError(f'invalid text in {field}')
    if CAP.search(value) or (field in ('subject', 'preheader') and '—' in value):
        raise ValueError(f'disallowed copy in {field}')


def _validate_image(image):
    _object(image, ('url', 'alt', 'width', 'height', 'caption'), 'image')
    _text(image.get('alt'), 'alt')
    if 'caption' in image:
        _text(image['caption'], 'caption')
    url = image.get('url')
    if not isinstance(url, str) or not url.isascii() or re.search(r'[\s\x00-\x1f\x7f\\<>"{}]', url):
        raise ValueError('invalid image URL')
    parts = urlsplit(url)
    if parts.scheme != 'https' or parts.netloc.lower() not in IMAGE_HOSTS or not parts.path.strip('/'):
        raise ValueError('image URL requires an approved HTTPS host and path')
    for field in ('width', 'height'):
        if type(image.get(field)) is not int or not 1 <= image[field] <= 65535:
            raise ValueError(f'invalid image {field}')


def read_weekly(path, now):
    """Return the complete validated document, or raise with the invalid field."""
    config = json.loads(Path(path).read_text('utf-8'))
    _object(config, ('week_of', 'expires_at', 'variants', 'images'), 'document')
    if not all(isinstance(config.get(key), str) for key in ('week_of', 'expires_at')):
        raise ValueError('week_of and expires_at are required ISO date strings')
    start = date.fromisoformat(config.get('week_of', ''))
    end = datetime.fromisoformat(config.get('expires_at', '').replace('Z', '+00:00'))
    if end.tzinfo is None or now >= end or now.astimezone(timezone.utc).date() < start:
        raise ValueError('weekly content is outside its active UTC dates or lacks an expiry offset')
    variants = config.get('variants', {})
    _object(variants, ('a', 'b'), 'variants')
    for variant, entries in variants.items():
        _object(entries, KEYS, variant)
        for key, copy in entries.items():
            _object(copy, COPY_FIELDS, key)
            for field, value in copy.items():
                _text(value, field)
                if re.search(r'[{}]', PLACEHOLDER.sub('', value)):
                    raise ValueError(f'invalid placeholder in {variant}.{key}.{field}')
    images = config.get('images', {})
    _object(images, ('hero', 'cards'), 'images')
    if 'hero' in images:
        _validate_image(images['hero'])
    if 'cards' in images:
        cards = images['cards']
        if not isinstance(cards, list) or not 1 <= len(cards) <= 3:
            raise ValueError('cards requires one to three images')
        for card in cards:
            _validate_image(card)
    return config


def weekly_for(key, variant, now, config=None):
    if config is None:
        try:
            config = read_weekly(WEEKLY_PATH, now or datetime.now(timezone.utc))
        except (OSError, ValueError, OverflowError, RecursionError):
            return {}, ''
    images = config.get('images', {})
    rows = []
    for image in ([images['hero']] if 'hero' in images else []) + images.get('cards', []):
        width = min(500, image['width'])
        height = max(1, round(image['height'] * width / image['width']))
        caption = escape(image.get('caption', ''))
        rows.append(
            f'<tr><td align="center" style="padding:0 0 12px;">'
            f'<img src="{escape(image["url"])}" alt="{escape(image["alt"])}" width="{width}" height="{height}" '
            f'style="display:block;width:{width}px;max-width:100%;height:auto;">'
            + (f'<p style="margin:6px 0 0;">{caption}</p>' if caption else '') + '</td></tr>')
    block = ('<tr><td><table class="weekly-images" role="presentation" cellpadding="0" cellspacing="0" '
             'border="0" width="100%">' + ''.join(rows) + '</table></td></tr>') if rows else ''
    return config.get('variants', {}).get(variant, {}).get(key, {}), block



def _preview(config, out, now):
    from maintenance_email import sample_coupon, selected_message

    out.mkdir(parents=True, exist_ok=True)
    for key in KEYS:
        reminder = key.split('-')[1] if key.startswith('reminder-') else None
        stage = 'long_lost' if key.startswith('mid-long_churn-') else 'lost'
        state = ('pending_register' if reminder == 'register' else 'issued') if reminder else key.split('-')[-1]
        # These synthetic identities exercise the same stable split as the sender.
        for customer_id in ('preview-1', 'preview-2'):
            message = selected_message('mid', stage, state, sample_coupon('mid', stage), now=now,
                                       expires_at=now + timedelta(days=2) if reminder == 'expiry' else None,
                                       reminder=reminder, customer_id=customer_id, weekly_content=config)
            (out / f"{key}-{message['variant']}.html").write_text(message['html'], 'utf-8')


def main(argv=None, *, now=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('validate').add_argument('file', type=Path)
    preview = commands.add_parser('preview')
    preview.add_argument('file', type=Path)
    preview.add_argument('--out', required=True, type=Path)
    args = parser.parse_args(argv)
    at = now or datetime.now(timezone.utc)
    try:
        config = read_weekly(args.file, at)
        if args.command == 'preview':
            _preview(config, args.out, at)
    except (OSError, ValueError, OverflowError, RecursionError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Validated week of {config['week_of']}" if args.command == 'validate' else f'12 previews in {args.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
