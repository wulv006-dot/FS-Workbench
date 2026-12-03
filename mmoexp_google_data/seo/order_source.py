"""Project already authorized private D2 facts into the existing nightly snapshot.

The injected reader must reuse selected shared facts; this module has no export,
credential, network or background-task capability. It never joins GA4 sessions.
"""
import datetime as dt
import hashlib
import json
from decimal import Decimal, InvalidOperation

from .contracts import game, GAME_IDS, SITE_ID
from .metrics import RECORDED_CHANNELS, RECORDED_ORDER_CONTRACT as CONTRACT
from .sources import SourceError


class OrderSource:
    name = 'orders'
    timezone = 'Asia/Shanghai'

    def __init__(self, read):
        self.read = read

    def pages(self, scope, day, cursor=0):
        game(scope)
        dt.date.fromisoformat(day)
        if cursor:
            raise SourceError('ORDER_FACTS_CURSOR_INVALID')
        value = self.read(scope, day)
        if value is None:
            raise SourceError('ORDER_FACTS_UNAVAILABLE')
        expected = dict(start=day, end=day, site_id=SITE_ID, gid=GAME_IDS[scope])
        source = value.get('source_coverage') or {}
        if (value.get('private') is not True or any(value.get('input_scope', {}).get(k) != v for k,v in expected.items())
                or source.get('admin_date_basis') != 'paytime'):
            raise SourceError('ORDER_FACTS_SCOPE_MISMATCH')
        rows = {}
        for row in value['orders']:
            if (row.get('site_id') != SITE_ID or row.get('gid') != GAME_IDS[scope]
                    or not str(row.get('paid_at') or '').startswith(day+' ')
                    or not row.get('order_no')):
                raise SourceError('ORDER_FACTS_MEMBER_SCOPE_MISMATCH')
            identity = hashlib.sha256(json.dumps([row['site_id'], row['order_no']],
                ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
            revenue = row.get('admin_paid_usd')
            if revenue is not None:
                try:
                    amount = Decimal(str(revenue))
                except InvalidOperation:
                    raise SourceError('ORDER_FACTS_AMOUNT_INVALID') from None
                if not amount.is_finite():
                    raise SourceError('ORDER_FACTS_AMOUNT_INVALID')
                revenue = str(amount)
            fact = dict(contract=CONTRACT, order_ref=identity, channel=row['channel'], revenue_usd=revenue)
            if identity in rows and rows[identity] != fact:
                raise SourceError('ORDER_FACTS_REVISION_CONFLICT')
            rows[identity] = fact
        complete = source.get('admin_complete') is True and not value.get('coverage', {}).get('unlinked_admin_rows')
        if not rows and not complete:
            raise SourceError('ORDER_FACTS_EMPTY_PARTIAL')
        attribution = source.get('attribution') or {}
        quality = dict(contract=CONTRACT, expected_total=len(rows), pagination_complete=True,
            admin_complete=complete, requested_scope=expected, payment_basis='admin_native_paid_selection',
            date_basis='paytime', currency='USD', revenue_basis='admin_paid_amount_not_net', fee_coverage='unknown',
            attribution_basis='admin_recorded_channel', source_revision=source.get('source_revision'),
            attribution_source_revision=attribution.get('source_revision'), data_revision=attribution.get('data_revision'),
            attribution_status=attribution.get('status', 'unavailable'),
            attribution_source_scope=attribution.get('effective_scope'),
            members_digest=hashlib.sha256('\n'.join(sorted(rows)).encode()).hexdigest(),
            attribution_complete=complete and all(r['channel'] in RECORDED_CHANNELS for r in rows.values()),
            order_session_link='unavailable')
        yield dict(rows=[dict(key=k, metrics=v) for k,v in sorted(rows.items())], next_cursor=None,
            source_timezone=self.timezone, status='available' if complete else 'partial', quality=quality)
