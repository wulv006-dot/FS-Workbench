"""Private contact enrichment for the FC27 outreach list."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
import json
from pathlib import Path
import re
from string import Formatter
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from maintenance_review import coupon_time, email_key
from maintenance_stages import GID, SHANGHAI


TEMPLATE_PATH = Path('/var/lib/fs-hermes-fc/maintenance-outreach-templates.json')
SHOP = 'https://www.mmoexp.com/Fc-27/Coins.html'
COUPONS = 'https://www.mmoexp.com/Ucenter/coupon.html'
PLACEHOLDERS = {'coupon_percent', 'coupon_valid_days', 'shop_url', 'coupons_url'}
STAGES = {'silent': 'silent', 'lost': 'churn', 'long_lost': 'long_churn'}
# Calling codes, simple trunk prefixes and lengths from libphonenumber.
# Country zones are from IANA tzdb, with a primary zone selected for multi-zone countries.
COUNTRIES = json.loads(Path(__file__).with_name('maintenance_contact_countries.json').read_text('utf-8'))
UNAVAILABLE = ('', '', 'unavailable')
CONTACT_ERRORS = (OSError, HTTPException, ValueError, TypeError, KeyError)


def e164(raw, plan):
    compact = re.sub(r'[\s().-]', '', raw)
    if compact.startswith('00'):
        compact = '+' + compact[2:]
    if compact.startswith('+'):
        return compact if re.fullmatch(r'\+[1-9][0-9]{6,14}', compact) else None
    if not plan or not re.fullmatch(r'[0-9]+', compact):
        return None
    code, trunk, lengths = plan
    if code == '1':
        lengths = (10,)
    if trunk and compact.startswith(trunk) and len(compact) - len(trunk) in lengths:
        compact = compact[len(trunk):]
    elif compact.startswith(code) and len(compact) - len(code) in lengths:
        if len(compact) in lengths:
            return None
        compact = compact[len(code):]
    result = '+' + code + compact
    return result if len(compact) in lengths and 8 <= len(result) <= 16 else None


def contact(rows):
    countries, numbers = set(), {}
    for row in rows:
        country = str(row.get('country_code') or '').strip().upper()
        if re.fullmatch('[A-Z]{2}', country):
            countries.add(country)
        telephone = str(row.get('telephone') or '').strip()
        if telephone:
            plan = COUNTRIES.get(country, (None, '', False))[0]
            normalized = e164(telephone, plan)
            raw = ''.join(char for char in telephone if char.isprintable())[:80]
            numbers[normalized or raw] = not normalized
    country = next(iter(countries)) if len(countries) == 1 else ''
    if len(numbers) > 1:
        return '', country, 'conflict'
    if not numbers:
        return '', country, 'no_consent'
    number, needs_review = next(iter(numbers.items()))
    return number, country, 'needs_review' if needs_review else 'verified'


def checked_rows(rows, start, stop):
    for row in rows:
        if (str(row.get('site_id')) != '266' or str(row.get('gid')) != GID
                or not start <= coupon_time(row['paytime']) < stop):
            raise ValueError('maintenance_contact_scope')
    return rows


def order_number(row):
    prefix = 'admin:266:'
    key = row['last_order_key']
    if key.startswith(prefix):
        number = key[len(prefix):]
        if number and ',' not in number:
            return number
    return None


def window(day):
    # Keep Admin's paytime search within the established 28-day query window.
    start = day - timedelta(days=day.toordinal() % 28)
    stop = start + timedelta(days=28)
    return tuple(coupon_time(value.isoformat()) for value in (start, stop))


def filters(start, stop, field, op, value):
    inclusive = stop - timedelta(seconds=1)
    paytime = ','.join(dt.strftime('%Y-%m-%d %H:%M:%S') for dt in (start, inclusive))
    return [('site_id', '=', '266'), ('gid', '=', GID), ('paytime', 'RANGE', paytime, 'datetime'),
            (field, op, value)]


def coupon_validity(terms, dispatch_at, at):
    try:
        mode = str(terms.get('time_effect'))
        if mode == '1':
            end = coupon_time(terms['end_time'])
            start = terms.get('start_time')
            if start and coupon_time(start) > at:
                return 'not_started'
        elif mode == '2':
            days = int(terms['days'])
            if days < 1:
                return 'unverified'
            end = coupon_time(dispatch_at) + timedelta(days=days)
        else:
            return 'unverified'
        return 'active' if at < end else 'expired'
    except (KeyError, TypeError, ValueError, OverflowError):
        return 'unverified'


class Outreach:
    def __init__(self, read, path=TEMPLATE_PATH, *, pause=sleep):
        self.read = read
        self.path = path
        self.pause = pause
        self.lock = Lock()
        self.cache = {}
        self.backoff_until = 0

    def _read(self, start, stop, field, op, value, limit, deadline):
        if monotonic() >= deadline or monotonic() < self.backoff_until:
            return None
        query = filters(start, stop, field, op, value)
        try:
            for attempt in range(2):
                try:
                    return checked_rows(self.read(query, limit), start, stop)
                except HTTPError as error:
                    if error.code != 429 or attempt:
                        raise
                    self.pause(1)
                    if monotonic() >= deadline:
                        raise
        except CONTACT_ERRORS as error:
            if isinstance(error, HTTPError) and error.code == 429:
                self.backoff_until = monotonic() + 60
        return None

    def enrich(self, rows, at):
        deadline = monotonic() + 16
        templates = load_templates(self.path)
        contacts = {}
        pending = defaultdict(list)
        cache_key = lambda row: (row['customer_id'], row['last_order_key'], email_key(row['email']))
        with self.lock:
            self.cache = {key: value for key, value in self.cache.items() if value[0] > at}
            for row in rows:
                key = cache_key(row)
                cached = self.cache.get(key)
                if cached:
                    contacts[key] = cached[1]
                else:
                    pending[window(coupon_time(row['last_paid_at']).astimezone(SHANGHAI).date())].append(row)
            for (start, stop), group in pending.items():
                exact = [row for row in group if order_number(row)]
                fallback = [row for row in group if not order_number(row)]
                for offset in range(0, len(exact), 10):
                    batch = exact[offset:offset + 10]
                    expected = {order_number(row): row for row in batch}
                    result = self._read(start, stop, 'order_no', 'IN', ','.join(expected), 30, deadline)
                    if result is None or any(row.get('order_no') not in expected or
                            email_key(row.get('email')) != email_key(expected[row['order_no']]['email'])
                            for row in result):
                        continue
                    by_order = defaultdict(list)
                    for row in result:
                        by_order[row['order_no']].append(row)
                    for number, row in expected.items():
                        if number in by_order:
                            contacts[cache_key(row)] = contact(by_order[number])
                        else:
                            fallback.append(row)
                for row in fallback:
                    address = email_key(row['email'])
                    result = self._read(start, stop, 'email', '=', address, 30, deadline)
                    if result is not None and all(email_key(order.get('email')) == address for order in result):
                        contacts[cache_key(row)] = contact(result) if result else UNAVAILABLE
            for key, result in contacts.items():
                if result != UNAVAILABLE and key not in self.cache:
                    self.cache[key] = (at + timedelta(minutes=10), result)
        for row in rows:
            phone, country, phone_status = contacts.get(cache_key(row), UNAVAILABLE)
            _, zone, approximate = COUNTRIES.get(country, (None, '', False))
            local_time = None
            if zone:
                try:
                    local_time = at.astimezone(ZoneInfo(zone)).isoformat(timespec='minutes')
                except ZoneInfoNotFoundError:
                    pass
            mail = row.get('email_auto')
            channel = ('whatsapp' if phone_status == 'verified' else
                       'email' if mail and mail['status'] not in ('unsubscribed', 'blacklisted', 'bounced', 'complained')
                       else 'unavailable')
            choice = 'granted' if row['coupon_validity'] == 'active' else 'none'
            wording = (dict(strategy_zh='', subject='', body='') if channel == 'unavailable' else
                       render(templates.get((row['tier'], STAGES.get(row['stage']), channel, choice)),
                              row['contact_coupon']))
            row.update(phone=phone, country=country, phone_status=phone_status, local_time=local_time,
                       local_time_approximate=bool(local_time and approximate), channel=channel, **wording)


def load_templates(path):
    try:
        body = json.loads(path.read_text('utf-8'))
        # The v1 declaration lets operators install the revised copy before the code rollout.
        versions = {1: PLACEHOLDERS | {'coupon_cap_usd'}, 2: PLACEHOLDERS}
        if sorted(body['placeholders']) != sorted(versions[body['version']]):
            return {}
        templates = {}
        for item in body['templates']:
            # WhatsApp copy has no subject; authors may write null instead of "".
            if item.get('subject') is None:
                item = dict(item, subject='')
            key = tuple(item[name] for name in ('tier', 'stage', 'channel', 'coupon'))
            fields = ('id', 'strategy_zh', 'subject', 'body')
            if (all(isinstance(value, str) for value in key)
                    and all(isinstance(item.get(name), str) for name in fields) and item['body']):
                if key in templates:
                    return {}
                templates[key] = item
        return templates
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def numeric(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def render(template, coupon):
    missing = dict(strategy_zh='', subject='', body='暂无文案')
    if not template:
        return missing
    prices = dict(shop_url=SHOP, coupons_url=COUPONS)
    reduce = numeric(coupon.get('reduce'))
    if str(coupon.get('mode_type')) == '2' and reduce is not None and 0 < reduce < 100:
        prices['coupon_percent'] = format((100 - reduce).normalize(), 'f')
    days = numeric(coupon.get('days'))
    if days is not None and days > 0:
        prices['coupon_valid_days'] = format(days.normalize(), 'f')
    try:
        result = {}
        for field in ('strategy_zh', 'subject', 'body'):
            content = template[field]
            for _, token, spec, conversion in Formatter().parse(content):
                if token is not None and (token not in prices or spec or conversion):
                    return missing
            result[field] = content.format_map(prices)
        return result
    except ValueError:
        return missing
