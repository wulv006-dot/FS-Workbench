"""Read-only adapters for the user analysis publication and existing Admin proxy."""
from bisect import bisect_right
from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import cached_property
from itertools import chain
import hashlib
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, build_opener

from customer_segments import tier
from maintenance_ledger import marks
from maintenance_review import coupon_time, email_key, member_id
from maintenance_stages import GID, SHANGHAI, cohort, day_end, day_start, latest_fc_order_keys, mid_band, payment


DB_PATH = Path('/var/lib/fs-user-analytics/customers.sqlite3')
HISTORY = date(2026, 1, 1)
SITE = '266'
ROW_BATCH = 128


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class AdminFacts:
    """Only the three read routes used by maintenance. All response pages are checked."""
    ROUTES = {
        'grants': '/admin/user.MemberCoupon/index',
        'usage': '/admin/user.MemberCouponLog/index',
        'orders': '/admin/order.Order/index',
    }

    def __init__(self, read=None):
        self.read = read or self._read
        self.contact_read = read or self._contact_read

    @staticmethod
    def _read(path, query, *, port=8911, timeout=25):
        opener = build_opener(NoRedirect())
        url = f'http://127.0.0.1:{port}' + path + '?' + urlencode(query)
        with opener.open(url, timeout=timeout) as response:
            body = response.read(4 * 1024 * 1024 + 1)
        if len(body) > 4 * 1024 * 1024:
            raise ValueError('maintenance_admin_response_budget')
        value = json.loads(body)
        if isinstance(value, dict) and str(value.get('code')) == '429':
            raise HTTPError('', 429, 'maintenance_admin_rate_limited', {}, None)
        if not isinstance(value, dict) or value.get('code') != 1 or not isinstance(value.get('data'), dict):
            raise ValueError('maintenance_admin_read_failed')
        return value['data']

    @staticmethod
    def _contact_read(path, query):
        try:
            return AdminFacts._read(path, query, port=8912, timeout=2)
        except HTTPError as error:
            if error.code not in (500, 502, 503, 504):
                raise
        except (URLError, TimeoutError):
            pass
        return AdminFacts._read(path, query, port=8911, timeout=2)

    @staticmethod
    def _params(filters, limit):
        params = {'limit': limit, 'order': 'id,desc'}
        for index, (field, op, value, *render) in enumerate(filters):
            if render:
                params[f'search[{index}][render]'] = render[0]
            for name, item in (('field', field), ('operator', op), ('val', value)):
                params[f'search[{index}][{name}]'] = item
        return params

    def contact_orders(self, filters, limit):
        payload = self.contact_read(self.ROUTES['orders'], dict(self._params(filters, limit), page=1))
        rows, total = payload.get('list'), payload.get('total')
        if (not isinstance(rows, list) or str(total) != str(len(rows)) or len(rows) > limit
                or any(not isinstance(row, dict) for row in rows)):
            raise ValueError('maintenance_contact_read_incomplete')
        return rows

    def reminder_orders(self, addresses, start, stop):
        """Latest new order per mailbox on MMOEXP, including unpaid orders."""
        latest = {}
        lower, upper = int(start.timestamp()), int(stop.timestamp())
        for group in batches(addresses):
            for row in self.pages('orders', [('site_id', '=', SITE), ('email', 'IN', ','.join(group)),
                                             ('timestamp', 'RANGE', f'{lower},{upper}')]):
                address, created = email_key(row.get('email')), int(row['timestamp'])
                if str(row.get('site_id')) != SITE or address not in group or not lower <= created <= upper:
                    raise ValueError('maintenance_reminder_order_scope')
                latest[address] = max(latest.get(address, 0), created)
        return latest

    def reminder_countries(self, last_orders):
        countries = {}
        for group in batches(last_orders):
            for row in self.pages('orders', [('site_id', '=', SITE), ('order_no', 'IN', ','.join(group))]):
                number, address = str(row.get('order_no')), email_key(row.get('email'))
                if str(row.get('site_id')) != SITE or number not in group or last_orders[number] != address:
                    raise ValueError('maintenance_reminder_country_scope')
                countries[address] = row.get('country_code')
        return countries

    def reminder_registration(self, row):
        """Read registration status for a pending ledger batch."""
        grants = self.pages('grants', [('site_id', '=', SITE), ('grant_batch_no', '=', row['batch'])])
        if any(str(grant.get('site_id')) != SITE or grant.get('grant_batch_no') != row['batch']
               for grant in grants):
            raise ValueError('maintenance_reminder_grant_scope')
        return 'confirmed' if grants else 'pending_register'

    def deferred_coupon_registration(self, row):
        from maintenance_reconcile import read_job

        if self.reminder_registration(row) == 'confirmed':
            return 'confirmed'
        if row['job_id']:
            return read_job(row['job_id'], email_key(row['email']), row['batch'])['state']
        return 'unknown'

    def reminder_expiries(self, grant_batches):
        expiries = {}
        for group in batches(grant_batches):
            for row in self.pages('grants', [('site_id', '=', SITE), ('grant_batch_no', 'IN', ','.join(group))]):
                batch = row.get('grant_batch_no')
                if str(row.get('site_id')) != SITE or batch not in group or batch in expiries:
                    raise ValueError('maintenance_reminder_grant_scope')
                expiries[batch] = coupon_time(row.get('end_time'))
        return expiries

    def pages(self, kind, filters):
        params = self._params(filters, 100)
        previous_total, found = None, {}
        for page in range(1, 201):
            payload = self.read(self.ROUTES[kind], dict(params, page=page))
            if not isinstance(payload, dict):
                raise ValueError('maintenance_admin_read_failed')
            rows, total = payload.get('list'), payload.get('total')
            if isinstance(total, str) and total.isascii() and total.isdecimal():
                total = int(total)
            if (type(total) is not int or not 0 <= total <= 20000 or not isinstance(rows, list)
                    or len(rows) > params['limit'] or previous_total not in (None, total)):
                raise ValueError('maintenance_admin_pagination')
            previous_total = total
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError('maintenance_admin_read_failed')
                ident = member_id(row.get('id'))
                if not ident or ident in found:
                    raise ValueError('maintenance_admin_duplicate')
                found[ident] = row
            if len(found) == total:
                return list(found.values())
            if not rows or len(found) > total:
                break
        raise ValueError('maintenance_admin_incomplete')

    def grants(self, uid):
        return self.pages('grants', [('member_id', '=', uid)])

    def recent_grant_members(self, uids, at):
        """Read bounded sets of uniquely mapped member IDs using the existing grant source."""
        members = set()
        cutoff = at - timedelta(days=30)
        uids = sorted(uids)
        for offset in range(0, len(uids), 50):
            batch = set(uids[offset:offset+50])
            for row in self.pages('grants', [('member_id', 'IN', ','.join(sorted(batch)))]):
                uid = member_id(row.get('member_id'))
                if uid not in batch:
                    raise ValueError('maintenance_grant_scope')
                if str(row.get('site_id')) != SITE or str(row.get('grant_batch_no') or '').startswith('FCSM_'):
                    continue
                if cutoff < coupon_time(row.get('start_time')) <= at:
                    members.add(uid)
        return members

    def logs(self, start, stop):
        source_time = lambda at: at.astimezone(SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')
        bound = source_time(start) + ',' + source_time(stop)
        rows = self.pages('usage', [('site_id', '=', SITE), ('use_time', 'RANGE', bound)])
        if any(str(row.get('site_id')) != SITE for row in rows):
            raise ValueError('maintenance_coupon_log_site')
        return [row for row in rows if start < coupon_time(row.get('use_time')) <= stop]

    def exceptions(self, orders):
        """Refresh actual refund and issue evidence from the exact local order numbers."""
        from vip_followup import project_order
        by_day = {}
        for row in orders:
            if row.get('test_order'):
                continue
            number = row.get('order_no')
            if not number or ',' in number:
                raise ValueError('maintenance_admin_order_number')
            paid = payment(row)
            by_day.setdefault(paid.date(), {})[number] = row
        findings = []
        for day, wanted in sorted(by_day.items()):
            window = f'{day} 00:00:00,{day} 23:59:59'
            numbers = sorted(wanted)
            for offset in range(0, len(numbers), 50):
                batch = numbers[offset:offset + 50]
                rows = self.pages('orders', [('site_id', '=', SITE), ('order_no', 'IN', ','.join(batch)),
                                             ('paytime', 'RANGE', window, 'datetime')])
                if ({row.get('order_no') for row in rows} != set(batch) or len(rows) != len(batch)
                        or any(str(row.get('site_id')) != SITE for row in rows)):
                    raise ValueError('maintenance_admin_order_scope')
                for row in rows:
                    view = project_order(row)
                    if coupon_time(view['paidAtShanghai']).astimezone(SHANGHAI).date() != day:
                        raise ValueError('maintenance_admin_order_scope')
                    if view['afterSales'] == 'unknown' or view['refundStatus'] == 'unknown':
                        raise ValueError('maintenance_admin_order_state_unknown')
                    reason = order_exception(view)
                    if reason:
                        local = wanted[row['order_no']]
                        findings.append(dict(order_key=local['order_key'], paid_at=local['paid_at'],
                                             reason=reason,
                                             after_sales=view['afterSales'], refund=view['refundStatus'],
                                             refund_amount=view['sourceRefundAmount'], pay_status=view['payStatus'],
                                             order_state=view['orderState']))
        return findings


def order_exception(view):
    from vip_followup import preferred_disposition
    # Completed refunds are ordinary exceptions. A severe disposition still wins.
    if preferred_disposition(dict(view, observedRefund=False)) == 'problem':
        return 'problem'
    refund_amount = view['sourceRefundAmount']
    if view['observedRefund'] or view['afterSales'] == 'after_sales' or (
            refund_amount is not None and Decimal(refund_amount) > 0):
        return 'after_sales'
    return None


def locally_flagged_order(row):
    if not row['valid']:
        return True
    if not row.get('status_format') and not row.get('source_refund_amount'):
        return False
    from vip_followup import project_order
    view = project_order(dict(row, id=None, paytime=row['paid_at']))
    return bool(order_exception(view))


class ProjectionChanged(LookupError):
    def __init__(self, expected, observed):
        super().__init__('maintenance_projection_changed')
        self.expected = expected
        self.observed = observed


class EmailIdentities:
    """Main-site association over immutable user-analysis IDs."""

    def __init__(self, records):
        self.addresses = {}
        self.owners = {}
        self.duplicates = {}
        self.raw_emails = {}
        for customer, address in records:
            if key := email_key(address):
                if self.addresses.setdefault(customer, key) != key:
                    self.addresses[customer] = None
                owner = self.owners.setdefault(key, customer)
                if owner != customer:
                    self.duplicates.setdefault(key, {owner}).add(customer)
                self.raw_emails.setdefault(customer, address.strip())
        self.primary = {}
        self.groups = {}

    def merge(self, first_fc):
        for key, owners in self.duplicates.items():
            if any(self.addresses[owner] != key for owner in owners):
                continue
            primary = min(owners, key=lambda owner: (owner not in first_fc, first_fc.get(owner, ''), owner))
            self.groups[primary] = tuple(sorted(owners))
            self.primary.update(dict.fromkeys(owners, primary))

    def canonical(self, customer):
        return self.primary.get(customer, customer)

    def members(self, customer):
        return self.groups.get(self.canonical(customer), (customer,))

    def conflict(self, customer, address):
        key = email_key(address)
        if not key:
            return False
        if self.addresses.get(customer, key) != key:
            return True
        if owners := self.duplicates.get(key):
            return customer not in owners or customer not in self.primary
        return self.owners.get(key, customer) != customer

    def exact(self, addresses):
        result = {}
        for address in addresses:
            key = email_key(address)
            owner = self.owners.get(key)
            if owner and not self.conflict(owner, key):
                result[key] = self.canonical(owner)
        return result

    def order(self, row, customer=None):
        source = row.get('customer_id')
        owner = customer if customer is not None else self.canonical(source)
        if owner == source:
            return row
        return {**dict(row), 'customer_id': owner}


class Coverage:
    def __init__(self, publication, jobs, token):
        self.publication = publication
        self.cutoff = coupon_time(publication['cutoff'])
        self.day = self.cutoff.date() - timedelta(days=1)
        self.token = token
        # A publication can contain hundreds of adjacent or overlapping jobs.
        intervals = sorted((coupon_time(job['start']), coupon_time(job['end']))
                           for job in jobs if job['site'] == SITE and job['state'] == 'complete')
        self.intervals = []
        for left, right in intervals:
            if self.intervals and left <= self.intervals[-1][1]:
                previous_left, previous_right = self.intervals[-1]
                self.intervals[-1] = (previous_left, max(previous_right, right))
            else:
                self.intervals.append((left, right))
        self._interval_starts = tuple(left for left, _ in self.intervals)

    def covered_snapshot(self, start, end):
        return self.covered(start, min(end, self.cutoff))

    def covered(self, start, end):
        if end > self.cutoff:
            return False
        if start >= end:
            return True
        index = bisect_right(self._interval_starts, start) - 1
        return index >= 0 and self.intervals[index][1] >= end


    def canonical_customer(self, customer):
        return self.identities.canonical(customer)

    def identity_ids(self, customer):
        return self.identities.members(customer)

    def identity_evidence(self, customer):
        owners = self.identity_ids(customer)
        return (dict(basis='same_site_email_casefold', site=SITE, source_customer_ids=list(owners))
                if len(owners) > 1 else {})

    def email_conflict(self, customer, address):
        return self.identities.conflict(customer, address)

    def exact_customers(self, addresses):
        return self.identities.exact(addresses)

    def with_identity_evidence(self, customers):
        for customer, row in customers.items():
            if evidence := self.identity_evidence(customer):
                row['identity_link'] = evidence
        return customers

    def historical_orders(self, customers, orders):
        requested = defaultdict(list)
        for customer in sorted(customers):
            requested[self.canonical_customer(customer)].append(customer)
        for row in orders:
            aliases = requested.get(row['customer_id'])
            if aliases:
                yield from (self.identities.order(row, customer) for customer in aliases)
            else:
                yield row


class Facts(Coverage):
    def __init__(self, publication, orders, jobs, token, uid_pairs=(), identities=None):
        super().__init__(publication, jobs, token)
        orders = [row for row in orders if str(row.get('site', SITE)) == SITE]
        first_fc = {}
        records = list((identities or {}).items())
        for row in orders:
            if customer := row.get('customer_id'):
                records.append((customer, row.get('email')))
                if str(row['gid']) == GID:
                    paid = row['paid_at']
                    first_fc[customer] = min(first_fc.get(customer, paid), paid)
        self.identities = EmailIdentities(records)
        self.identities.merge(first_fc)
        self.orders = [self.identities.order(row) for row in orders]
        self.customers = defaultdict(list)
        self.by_order = {row['order_key']: row for row in orders}
        self.uid_customers = defaultdict(set)
        for row in self.orders:
            customer = row.get('customer_id')
            if customer:
                self.customers[customer].append(row)
                uid = member_id(row.get('uid'))
                if uid:
                    self.uid_customers[uid].add(customer)
        for pair in uid_pairs:
            uid = member_id(pair[1])
            if uid:
                self.uid_customers[uid].add(self.canonical_customer(pair[0]))

    def find_order(self, key):
        return self.by_order.get(key)

    def find_orders(self, keys):
        return {key: self.by_order[key] for key in keys if key in self.by_order}

    def customer_orders(self, customer):
        rows = self.customers.get(self.canonical_customer(customer), ())
        return [self.identities.order(row, customer) for row in rows]

    def latest_fc_order_keys(self, customers, at):
        return latest_fc_order_keys(row for customer in customers for row in self.customer_orders(customer)
                                    if row['valid'] and str(row['gid']) == GID and payment(row) <= at)

    def stage_cohort(self, day, config, *, include_mid=False):
        return self.with_identity_evidence(cohort(
            self.orders, day, config, self.covered_snapshot if include_mid else self.covered, include_mid=include_mid))

    def customer_groups(self, *, paid_window=None, audience_before=None, include_new_flags=True):
        if paid_window is None:
            return self.customers.items()
        start, end = paid_window
        return ((customer, orders) for customer, orders in self.customers.items()
                if any(row['valid'] and str(row['gid']) == GID and start <= payment(row) < end
                       for row in orders))

    def effect_orders(self, customers, numbers):
        owners = {self.canonical_customer(customer) for customer in customers}
        rows = (row for row in self.orders if row.get('customer_id') in owners or row.get('order_no') in numbers)
        return self.historical_orders(customers, rows)

    def campaign_orders(self, customers, start, end):
        return (row for row in self.effect_orders(customers, ()) if start <= payment(row) < end)



def batches(values):
    values = sorted(values)
    for offset in range(0, len(values), ROW_BATCH):
        yield values[offset:offset + ROW_BATCH]


def checked_order_number(row, body):
    number = body.get('order_no')
    if not isinstance(number, str) or row['order_key'] != 'admin:' + SITE + ':' + number:
        raise ValueError('maintenance_projection_order_identity')
    return number


class ProjectionFacts(Coverage):
    # Keep the receipt and version pin, and reopen a read snapshot for each
    # bounded read. A changed projection forces the caller to retry with a fresh pin.
    def __init__(self, source, publication, token, lower, target, indexed):
        super().__init__(publication, publication['jobs'], token)
        self.source = source
        self.lower = lower
        self.target = target
        self.current = int(token[1])
        self.indexed = indexed
        self._uid_owners = None

    @contextmanager
    def snapshot(self):
        with self.source.db() as db:
            observed = self.source._token(db)
            if observed != self.token:
                raise ProjectionChanged(self.token, observed)
            yield db

    def _rows(self, db, *, start=None, end=None, customers=None, keys=None, fc=False, valid=False,
              columns=None, history_only=False, games=None):
        from user_version_index import COLUMNS
        upper = min(end, self.cutoff).isoformat() if end else self.cutoff.isoformat()
        lower = max(start, self.lower).isoformat() if start else self.lower.isoformat()
        filters = ['site=?', 'paid_at>=?', 'paid_at<?']
        args = [SITE, lower, upper]
        for field, values in (('customer_id', customers), ('order_key', keys)):
            if values is not None:
                filters.append(f'{field} IN ({marks(values)})')
                args.extend(values)
        if valid:
            filters.append('valid=1')
        if fc:
            filters.append('gid=?')
            args.append(GID)
        if games:
            filters.append(f'gid IN ({marks(games)})')
            args.extend(games)
        suffix = ' AND ' + ' AND '.join(filters)
        fields = columns or COLUMNS

        if self.target < self.current and not self.indexed:
            needed = self.current - self.target
            if needed > 40:
                raise LookupError('maintenance_projection_waiting_for_revisions')
            count = db.execute('SELECT count(*) FROM revisions WHERE id>? AND id<=?',
                               (self.target, self.current)).fetchone()[0]
            if count != needed:
                raise LookupError('maintenance_projection_incomplete')

        if not history_only:
            yield from db.execute(f'SELECT {fields} FROM orders WHERE revision<=?' + suffix, (self.target, *args))
        if self.target == self.current:
            return
        if self.indexed:
            yield from db.execute(f'SELECT {fields} FROM user_order_versions WHERE revision<=? AND superseded>?' +
                                  suffix, (self.target, self.target, *args))
            return

        # The earliest superseding revision contains the version at the pin.
        # Record its key before applying any date, status or customer filters.
        restored = set()
        for (body,) in db.execute('SELECT body FROM revisions WHERE id>? AND id<=? ORDER BY id',
                                  (self.target, self.current)):
            for row in revision_orders(body):
                key = row['order_key']
                if key in restored or row['site'] != SITE or row['revision'] > self.target:
                    continue
                if keys is not None and key not in keys:
                    continue
                restored.add(key)
                if (lower <= row['paid_at'] < upper and (not fc or str(row['gid']) == GID)
                        and (not games or str(row['gid']) in games)
                        and (not valid or row['valid'] == 1)
                        and (customers is None or row['customer_id'] in customers)):
                    yield row

    @cached_property
    def identities(self):
        with self.snapshot() as db:
            return self._load_emails(db)

    def _load_emails(self, db):
        if 'identities' in self.__dict__:
            return self.identities
        query = '''SELECT i.customer_id,i.email FROM identities i
                   WHERE EXISTS (SELECT 1 FROM orders o WHERE o.customer_id=i.customer_id AND o.site=?)'''
        identities = EmailIdentities(db.execute(query, (SITE,)))
        collided = {owner for owners in identities.duplicates.values() for owner in owners}
        first_fc = {}
        for batch in batches(collided):
            first_fc.update(db.execute(
                'SELECT customer_id, min(paid_at) FROM orders WHERE site=? AND gid=? '
                f'AND customer_id IN ({marks(batch)}) GROUP BY customer_id', (SITE, GID, *batch)))
        identities.merge(first_fc)
        self.__dict__['identities'] = identities
        return identities

    @cached_property
    def order_flags(self):
        try:
            return self.source._flags(self.publication, self.lower)
        except (OSError, LookupError, ValueError):
            return {}

    def _details(self, db, *, flags, **filters):
        identities = self._load_emails(db)
        for row in self._rows(db, **filters):
            body = json.loads(row['body'])
            number = checked_order_number(row, body)
            order = dict(row)
            del order['body']
            order.update(order_no=number, uid=body.get('uid'), email=identities.raw_emails.get(row['customer_id']),
                         amount_usd=body.get('amount_usd'), amount_rmb=body.get('amount_rmb'), pay_status=body.get('pay_status'),
                         test_order=bool(body.get('test_order')),
                         status_format=body.get('status_format'),
                         source_refund_amount=body.get('source_refund_amount'),
                         new_customer_flag=flags.get(hashlib.sha256(number.encode()).hexdigest()))
            yield identities.order(order)

    def _audience_details(self, db, rows):
        """Join the pinned shared ES native order by Shanghai day and exact order identity."""
        rows = list(rows)
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='shared_es_native'").fetchone():
            return rows
        groups = {(row['paid_at'][:10], hashlib.sha256(row['order_no'].encode()).hexdigest()): row
                  for row in rows if str(row['gid']) == GID}
        has_supplement = db.execute("SELECT 1 FROM sqlite_master WHERE name='shared_es_fc27_projection'").fetchone()
        for batch in batches(groups):
            wanted = 'SELECT ? AS day, ? AS order_hash' + ' UNION ALL SELECT ?, ?' * (len(batch) - 1)
            supplement = """LEFT JOIN meta pin ON pin.key='shared_es_fc27_projection:' || d.publication_id
                LEFT JOIN shared_es_fc27_projection p ON p.revision=pin.value AND p.day=n.day
                  AND p.day_revision=n.revision AND p.order_hash=n.order_hash""" if has_supplement else ''
            projection = 'p.body' if has_supplement else 'NULL'
            query = f"""SELECT n.day,n.order_hash,n.body,{projection}
                FROM ({wanted}) w
                CROSS JOIN meta active ON active.key='shared_es_publication'
                CROSS JOIN shared_es_publication_days d ON d.publication_id=active.value AND d.day=w.day
                CROSS JOIN shared_es_native n ON n.day=d.day AND n.revision=d.revision
                    AND n.order_hash=w.order_hash AND n.site=? AND n.gid=?
                {supplement}"""
            args = [value for key in batch for value in key]
            for day, key, encoded, platform in db.execute(query, (*args, SITE, GID)):
                order = groups[(day, key)]
                native = json.loads(encoded)
                if native.get('order_no') != order['order_no']:
                    raise ValueError('maintenance_audience_order_identity')
                tracking = native.get('tracking') or {}
                coins = native.get('fc27_coins') or (json.loads(platform) if platform else {})
                order.update(country=tracking.get('country') or native.get('country_code') or native.get('country'),
                             platform=coins.get('platform'), purchase_k=coins.get('purchase_k'),
                             coupons=tracking.get('coupons'))
        return rows

    def find_order(self, key):
        return self.find_orders((key,)).get(key)

    def find_orders(self, keys):
        result = {}
        with self.snapshot() as db:
            for batch in batches(keys):
                for row in self._rows(db, keys=batch, columns='order_key,customer_id,gid,valid,body'):
                    checked_order_number(row, json.loads(row['body']))
                    result[row['order_key']] = {key: row[key] for key in ('order_key', 'customer_id', 'gid', 'valid')}
        return result

    def _order_customer_batches(self, customers):
        return batches({ident for customer in customers for ident in self.identity_ids(customer)})

    def customer_orders(self, customer):
        flags = self.order_flags
        with self.snapshot() as db:
            return [self.identities.order(row, customer)
                    for batch in self._order_customer_batches((customer,))
                    for row in self._details(db, customers=batch, flags=flags)]

    def latest_fc_order_keys(self, customers, at):
        if self.target != self.current:
            raise LookupError('maintenance_current_orders_required')
        # The observation cutoff still governs scoring. A settled order already
        # visible in the current revision can veto outreach before the next day.
        with self.snapshot() as db:
            orders = latest_fc_order_keys(
                self.identities.order(dict(row)) for batch in self._order_customer_batches(customers) for row in db.execute(
                    'SELECT customer_id,order_key,paid_at FROM orders '
                    f'WHERE site=? AND gid=? AND valid=1 AND customer_id IN ({marks(batch)})', (SITE, GID, *batch))
                if payment(row) <= at)
        return {customer: orders[owner] for customer in customers
                if (owner := self.canonical_customer(customer)) in orders}

    def stage_cohort(self, day, config, *, include_mid=False):
        end = day_end(day)
        totals = defaultdict(Decimal)
        identities = self.identities
        with self.snapshot() as db:
            for row in self._rows(db, end=end, fc=True, valid=True,
                                  columns='order_key,customer_id,paid_at,body'):
                customer = identities.canonical(row['customer_id'])
                if not customer or payment(row) >= end:
                    continue
                body = json.loads(row['body'])
                checked_order_number(row, body)
                amount = body.get('amount_usd')
                totals[customer] += Decimal(str(amount)) if amount is not None else 0
        candidates = [customer for customer, total in totals.items()
                      if tier(total, GID, config) is not None or (include_mid and mid_band(total))]
        result = {}
        if candidates:
            # Reading pinned ES files can take time. Keep it outside the SQLite snapshot.
            flags = self.order_flags
            with self.snapshot() as db:
                for batch in batches(candidates):
                    # Customer type uses the earliest valid main-site payment
                    # across games. Other non-FC orders need no body or flags.
                    first = {}
                    raw_batches = list(self._order_customer_batches(batch))
                    for raw in raw_batches:
                        for row in self._rows(db, end=end, customers=raw, valid=True,
                                              columns='customer_id,order_key,paid_at,gid'):
                            paid = payment(row)
                            customer = identities.canonical(row['customer_id'])
                            rank = (paid, row['order_key'])
                            if paid < end and (customer not in first or rank < first[customer][0]):
                                first[customer] = (rank, row['gid'])
                    non_fc = [key for (_, key), gid in first.values() if str(gid) != GID]
                    fc_orders = (row for raw in raw_batches
                                 for row in self._details(db, end=end, customers=raw, fc=True, valid=True, flags=flags))
                    first_orders = self._details(db, end=end, keys=non_fc, valid=True,
                                                 flags=flags) if non_fc else ()
                    covered = self.covered_snapshot if include_mid else self.covered
                    result.update(cohort(chain(fc_orders, first_orders), day, config, covered,
                                         include_mid=include_mid))
        return self.with_identity_evidence(result)

    def customer_groups(self, *, paid_window=None, audience_before=None, include_new_flags=True):
        if paid_window is not None:
            start, end = paid_window
            flags = self.order_flags
            with self.snapshot() as db:
                customers = {self.canonical_customer(row['customer_id']) for row in self._rows(
                    db, start=start, end=end, fc=True, valid=True, columns='customer_id')
                    if row['customer_id']}
                for batch in batches(customers):
                    grouped = defaultdict(list)
                    for raw in self._order_customer_batches(batch):
                        for row in self._details(db, end=end, customers=raw, valid=True, flags=flags):
                            grouped[row['customer_id']].append(row)
                    yield from grouped.items()
            return
        with self.snapshot() as db:
            customers = {self.canonical_customer(row['customer_id']) for row in self._rows(db, end=audience_before, fc=True,
                         valid=True, columns='customer_id')
                         if row['customer_id']}
        flags = self.order_flags if customers and include_new_flags else {}
        for batch in batches(customers):
            grouped = defaultdict(list)
            with self.snapshot() as db:
                for raw in self._order_customer_batches(batch):
                    for row in self._details(db, end=audience_before, customers=raw, valid=True, flags=flags):
                        grouped[row['customer_id']].append(row)
                if audience_before:
                    latest = (max((row for row in rows if str(row['gid']) == GID),
                                  key=lambda row: (payment(row), row['order_key'])) for rows in grouped.values())
                    self._audience_details(db, latest)
            yield from grouped.items()

    def effect_orders(self, customers, numbers):
        owners = {self.canonical_customer(customer) for customer in customers}
        with self.snapshot() as db:
            for batch in self._order_customer_batches(owners):
                yield from self.historical_orders(customers, self._details(db, customers=batch, flags={}))
            for batch in batches({'admin:' + SITE + ':' + number for number in numbers}):
                for row in self._details(db, keys=batch, flags={}):
                    if row['customer_id'] not in owners:
                        yield row

    def campaign_orders(self, customers, start, end):
        with self.snapshot() as db:
            for batch in self._order_customer_batches(customers):
                rows = self._details(db, start=start, end=end, customers=batch, fc=True, valid=True, flags={})
                yield from self.historical_orders(customers, self._audience_details(db, rows))

    @property
    def uid_customers(self):
        if self._uid_owners is None:
            owners = defaultdict(set)
            with self.snapshot() as db:
                identities = self._load_emails(db)
                current = db.execute('SELECT customer_id,site,body FROM orders WHERE customer_id IS NOT NULL')
                for row in current:
                    uid = member_id(json.loads(row['body']).get('uid'))
                    if uid:
                        customer = row['customer_id']
                        owners[uid].add(identities.canonical(customer) if row['site'] == SITE else customer)
                for row in self._rows(db, history_only=True, columns='customer_id,body'):
                    uid = member_id(json.loads(row['body']).get('uid'))
                    if uid and row['customer_id']:
                        owners[uid].add(identities.canonical(row['customer_id']))
            self._uid_owners = owners
        return self._uid_owners


def revision_orders(body):
    # Revisions are canonical JSON arrays. Decode one prior row at a time.
    decoder = json.JSONDecoder()
    offset = 0

    def skip_space():
        nonlocal offset
        while offset < len(body) and body[offset] in ' \\t\\r\\n':
            offset += 1

    skip_space()
    if not body.startswith('[', offset):
        raise ValueError('maintenance_projection_revision_body')
    offset += 1
    skip_space()
    if body[offset:offset + 1] != ']':
        while True:
            row, offset = decoder.raw_decode(body, offset)
            yield row
            skip_space()
            if body[offset:offset + 1] == ']':
                break
            if body[offset:offset + 1] != ',':
                raise ValueError('maintenance_projection_revision_body')
            offset += 1
            skip_space()
    if body[offset + 1:].strip():
        raise ValueError('maintenance_projection_revision_body')


class UserProjection:
    def __init__(self, path=DB_PATH):
        self.path = Path(path)
        self.flag_pin = None
        self.flags = {}

    @contextmanager
    def db(self):
        from user_store import safe
        safe(self.path)
        if not self.path.is_file():
            raise LookupError('maintenance_user_store_unavailable')
        with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            yield db

    @staticmethod
    def receipt(db):
        from user_weekly import META, checked
        row = db.execute('SELECT value FROM meta WHERE key=?', (META,)).fetchone()
        if not row:
            raise LookupError('maintenance_waiting_for_publication')
        if len(row[0].encode()) > 4 * 1024 * 1024:
            raise ValueError('maintenance_publication_budget')
        return checked(json.loads(row[0]))

    def _token(self, db):
        receipt = self.receipt(db)
        revision = db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]
        return receipt['publication_id'], revision

    def token(self):
        with self.db() as db:
            return self._token(db)

    def coupon_orders(self, numbers, token):
        """Resolve usage-log orders against the current private projection, outside the daily window."""
        keys = {'admin:' + SITE + ':' + number: number for number in numbers}
        if not keys:
            return []
        order_keys = list(keys)
        with self.db() as db:
            if self._token(db) != token:
                raise LookupError('maintenance_coupon_projection_changed')
            owners = []
            for offset in range(0, len(order_keys), 500):
                batch = order_keys[offset:offset + 500]
                placeholders = ','.join('?' for _ in batch)
                rows = db.execute('SELECT order_key,customer_id FROM orders WHERE site=? '
                                  f'AND order_key IN ({placeholders})', (SITE, *batch))
                owners.extend(dict(order_no=keys[row['order_key']], customer_id=row['customer_id'])
                              for row in rows)
        return owners

    def _flags(self, publication, start):
        from user_customer_types import read_pinned_flags
        pin = publication['publication_id']
        if pin != self.flag_pin:
            flags = {}
            cutoff = coupon_time(publication['cutoff'])
            cursor = start
            while cursor < cutoff:
                next_month = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
                end = min(next_month, cutoff)
                labels, _ = read_pinned_flags(dict(start=cursor.isoformat(), end_exclusive=end.isoformat()),
                                              publication['flag_manifests'])
                for key, label in labels.items():
                    flags[key] = label if key not in flags or flags[key] == label else 'conflict'
                cursor = end
            self.flag_pin, self.flags = pin, flags
        return self.flags

    def read(self, now, *, latest=False):
        from user_version_index import ready
        with self.db() as db:
            publication = self.receipt(db)
            cutoff = coupon_time(publication['cutoff'])
            if cutoff > now:
                raise ValueError('maintenance_publication_future')
            current = db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]
            revision = int(current)
            history = publication['config'].get('history_backfill_start', HISTORY.isoformat())
            lower = day_start(coupon_time(history).astimezone(SHANGHAI).date())
            target = revision if latest else int(publication['data_version'])
            if target > revision:
                raise ValueError('maintenance_publication_future_version')
            return ProjectionFacts(self, publication, (publication['publication_id'], current),
                                   lower, target, ready(db, revision))
