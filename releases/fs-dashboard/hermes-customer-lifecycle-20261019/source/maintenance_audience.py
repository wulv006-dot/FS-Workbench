"""FC27 buyer attributes shared by weekly tags and campaign selection."""
from datetime import timedelta
from decimal import Decimal
import re

from customer_segments import stage, tier
from maintenance_review import email_key, valid_email
from maintenance_stages import GID, day_start, payment


PLATFORMS = ('PS', 'XBOX', 'PC')
COUNTRY = re.compile(r'[A-Z]{2}')
STAGE_TAGS = dict(recent='FC27-active', silent='FC27-silent',
                  lost='FC27-churn', long_lost='FC27-longchurn')
VALUE_RANK = {'FC27-other': 0, 'FC27-high': 1, 'FC27-ultra': 2}
VALUE_TAGS = set(VALUE_RANK)
FIXED_TAGS = VALUE_TAGS | set(STAGE_TAGS.values()) | {'FC27-' + name for name in PLATFORMS}


def managed_tag(name):
    return name in FIXED_TAGS or (name.startswith('CTRY-') and COUNTRY.fullmatch(name[5:]) is not None)


def buyers(facts, day, config, excluded, *, first=None, paid_window=None):
    stop = day_start(day + timedelta(days=1))
    start = day_start(first) if first else None
    for ident, orders in facts.customer_groups(audience_before=stop, include_new_flags=first is not None):
        paid = [row for row in orders if row['valid'] and payment(row) < stop]
        fc = [row for row in paid if str(row['gid']) == GID]
        if not fc or (paid_window and not any(paid_window[0] <= payment(row) < paid_window[1] for row in fc)):
            continue
        order_key = lambda row: (payment(row), row['order_key'])
        last = max(fc, key=order_key)
        initial = min(paid, key=order_key) if start else last
        first_this_week = start is not None and str(initial['gid']) == GID and payment(initial) >= start
        verified_new = initial.get('new_customer_flag') == 'new'
        address = email_key(last.get('email'))
        if not valid_email(address) or facts.email_conflict(ident, address):
            excluded['identity_unverified'] += 1
            continue
        amount = sum((Decimal(str(row['amount_usd'])) for row in fc if row['amount_usd'] is not None), Decimal(0))
        last_paid = payment(last)
        phase = stage(last_paid, day, GID, config,
                      facts.covered(day_start(last_paid.date() + timedelta(days=1)), stop))
        platform = last.get('platform')
        country = str(last.get('country') or '').strip().upper()
        yield dict(id=ident, email=address, new=first_this_week and verified_new,
                   new_unverified=first_this_week and not verified_new, initial_key=initial['order_key'],
                   created=int(payment(initial).timestamp()),
                   tier=tier(amount, GID, config) or 'other', stage=phase, amount=amount,
                   updated=last_paid, days=(day - last_paid.date()).days,
                   platform=platform if platform in PLATFORMS else None,
                   country=country if COUNTRY.fullmatch(country) else None)


def target_tags(buyer):
    return ['FC27-' + buyer['tier'], STAGE_TAGS[buyer['stage']],
            *(['FC27-' + buyer['platform']] if buyer['platform'] else []),
            *(['CTRY-' + buyer['country']] if buyer['country'] else [])]
