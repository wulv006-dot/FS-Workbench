"""Value owned FC deliveries at the verified external rate for their Shanghai shipping week."""
from collections import Counter
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys
from time import monotonic

from .financial import instant

LOCAL = timezone(timedelta(hours=8))
POLICY = Path('/etc/fc27-cloud/v6-cost-suppliers.json')


def shipping_week(stamp):
    day = instant(stamp).astimezone(LOCAL).date()
    return day - timedelta(days=day.weekday())


def segment(quantity):
    return 'small' if quantity < 1000 else 'large'


class WeeklySupply:
    """One assessment shares its source snapshots, detail reads and time limit across both paid weeks."""

    def __init__(self, now):
        for path in ('/opt/fs-order-session', '/opt/fc27-cloud-browser'):
            if path not in sys.path:
                sys.path.append(path)
        import collect_p2pah_cost as collector

        self.collector = collector
        try:
            config = json.loads(POLICY.read_text(encoding='utf-8'))
        except FileNotFoundError:
            if POLICY.is_symlink():
                raise
            config = {}
        self.policy = collector.SupplierFilter(config)
        self.now = now
        self.reader = collector.OrderHTTP()
        self.weeks = {}
        self.references = {}
        self.details = {}
        self.confirmed = None
        self.deadline = monotonic() + 480

    def time_left(self, timeout):
        left = self.deadline - monotonic()
        if left <= 0:
            raise ValueError('weekly_delivery_read_deadline')
        return min(timeout, left)

    def delivery_page(self, query, *, timeout):
        return self.reader.delivery_page(query, timeout=self.time_left(timeout))

    def order_detail(self, order_id, *, timeout):
        return self.reader.order_detail(order_id, timeout=self.time_left(timeout))

    def deliveries(self, monday):
        if monday in self.weeks:
            return self.weeks[monday]
        start = datetime.combine(monday, time.min, LOCAL)
        next_week = start + timedelta(days=7)
        end = min(next_week, self.now.astimezone(LOCAL))
        window = dict(start=start, end=end, area='0', check_supplier=True)
        rows = {}
        for page in range(1, 2001):
            data = self.collector.read_page(self, page, window=window)
            if not data['rows']:
                if not data['empty']:
                    raise ValueError('weekly_delivery_tail_unverified')
                self.weeks[monday] = rows
                return rows
            for raw in data['rows']:
                ident = str(raw['record_id'])
                stamp = instant(raw['trade_at'].split('改')[0].strip())
                if next_week <= stamp < next_week + timedelta(minutes=1) and end == next_week:
                    continue
                if not ident.isdecimal() or ident in rows or not start <= stamp <= end:
                    raise ValueError('weekly_delivery_scope_conflict')
                native = dict(order_id=raw['order_id'], quantity=raw['quantity'], gift=raw['gift'],
                              cost_total=raw['cost_total'], supplier=raw.get('supplier'))
                record = dict(record_id=ident, platform=raw['platform'], cny_per_1k=raw['cny_per_1k'],
                              order_delivery=native)
                external = self.policy.accepts(record)
                if not external and self.policy.excluded.pop(ident)['reason'] != 'own_supply':
                    raise ValueError('cost_supplier_identity_unverified')
                native.pop('supplier')
                rows[ident] = dict(record, external=external, trade_at=stamp)
        raise ValueError('weekly_delivery_page_limit')

    def external_totals(self, monday, platform):
        key = (monday, platform)
        if key in self.references:
            return self.references[key]
        if monday + timedelta(days=7) > self.now.astimezone(LOCAL).date():
            raise ValueError('weekly_external_shipping_week_open')
        if self.confirmed is None:
            from .runtime import _confirmed_cost_references, ledger
            self.confirmed = _confirmed_cost_references(ledger())
        ref = self.collector.positive_reference(self.confirmed.get(platform))
        population = [r for r in self.deliveries(monday).values() if r['platform'] == platform]
        order_counts = Counter(r['order_delivery']['order_id'] for r in population)
        repeated = {ident for ident, count in order_counts.items() if count > 1}
        totals = {b: [Decimal(0), Decimal(0)] for b in ('small', 'large')}
        for row in population:
            if not row['external']:
                continue
            self.time_left(480)
            verified = self.collector.list_verified_cost(row, ref, repeated)
            if verified is None:
                verified = self.collector.verified_delivery_cost(self, row, self.details)
            if not verified:
                raise ValueError('weekly_external_quantity_unverified')
            quantity = Decimal(verified['quantity_evidence']['delivered_k'])
            total = Decimal(verified['quantity_evidence']['total_cny'])
            band = totals[segment(quantity)]
            band[0] += total
            band[1] += quantity
        self.references[key] = totals
        return totals

    def adjustment(self, order, actual, evidence):
        if not self.policy.accounts:
            return Decimal(0)
        matches = []
        for cost in actual['cost_records']:
            monday = shipping_week(cost['trade_at'])
            row = self.deliveries(monday).get(str(cost['cost_record_id']))
            if (not row or row['platform'] != order['platform'] or row['trade_at'] != instant(cost['trade_at'])
                    or self.collector.shipment_number(row['order_delivery']['cost_total']) != Decimal(cost['cost_cny'])):
                raise ValueError('weekly_same_order_delivery_mismatch')
            matches.append((monday, row))
        if len({r['record_id'] for _, r in matches}) != len(matches):
            raise ValueError('weekly_duplicate_delivery')
        if all(row['external'] for _, row in matches):
            return Decimal(0)

        quantities = self.shipped_quantities(matches, order.get('delivered_k'))
        change = Decimal(0)
        for (monday, row), quantity in zip(matches, quantities):
            if row['external']:
                continue
            platform = order['platform']
            band = segment(quantity)
            totals = self.external_totals(monday, platform)
            amount, volume = totals[band]
            basis = 'segment'
            if not volume:
                amount, volume = (sum(column) for column in zip(*totals.values()))
                basis = 'platform_combined'
            if not volume:
                raise ValueError('weekly_platform_external_cost_missing')
            rates = evidence.setdefault(platform, {}).setdefault(str(monday), {})
            rates[band] = dict(basis=basis, external_cost_cny=str(amount), external_k=str(volume),
                               cny_per_k=str(amount / volume))
            change += quantity * amount / volume - Decimal(row['order_delivery']['cost_total'])
        return change

    def shipped_quantities(self, matches, delivered_k):
        choices = []
        for _, row in matches:
            native = row['order_delivery']
            qty, gift, price, total = (self.collector.shipment_number(v) for v in
                (native['quantity'], native['gift'], row['cny_per_1k'], native['cost_total']))
            if None in (qty, gift, price, total):
                raise ValueError('weekly_own_quantity_unverified')
            # Depending on its version the list either includes the gift in qty or itemizes it.
            valid = [amount for amount in (qty, qty + gift) if amount > 0
                     and abs(amount * price - total) <= Decimal('.01')]
            if not valid:
                raise ValueError('weekly_own_quantity_unverified')
            choices.append({amount * scale for amount in valid for scale in (1, 1000)})
        # Only accept an unambiguous per-delivery allocation against the independent fulfilled K.
        expected = self.collector.shipment_number(delivered_k)
        if not expected:
            raise ValueError('weekly_own_quantity_unverified')
        while True:
            minimum = sum(min(values) for values in choices)
            maximum = sum(max(values) for values in choices)
            if not minimum <= expected <= maximum:
                break
            if minimum == expected:
                return [min(values) for values in choices]
            if maximum == expected:
                return [max(values) for values in choices]
            narrowed = []
            for values in choices:
                others_min, others_max = minimum - min(values), maximum - max(values)
                narrowed.append({q for q in values if others_min <= expected - q <= others_max})
            if not all(narrowed) or narrowed == choices:
                break
            choices = narrowed
        raise ValueError('weekly_own_quantity_unverified')
