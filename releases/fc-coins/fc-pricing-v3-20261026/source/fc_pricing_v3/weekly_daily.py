"""Paid-day FC27 ladder inputs. Read existing publications before resolving a material order."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import hashlib
import json
import re
import sqlite3
import sys
from time import monotonic

from .financial import fingerprint, instant
from .platforms import PLATFORMS

LOCAL = timezone(timedelta(hours=8))
MAIN = 'www.mmoexp.com'
SUPPLIER_POLICY = Path('/etc/fc27-cloud/v6-cost-suppliers.json')
COST_EVIDENCE = Path('/var/lib/fc27-cloud/evidence')


def number(value):
    try:
        out = Decimal(str(value).replace(',', ''))
    except (InvalidOperation, TypeError):
        return None
    return out if out.is_finite() and out >= 0 else None


def admin_money(value, symbols):
    from .business_source import amount
    pattern = rf'[{symbols}]?\s*(?:\d+|\d{{1,3}}(?:,\d{{3}})+)(?:\.\d+)?'
    return amount(value) if re.fullmatch(pattern, str(value).strip()) else None


def monday_at(stamp):
    local = instant(stamp).astimezone(LOCAL).date()
    return local - timedelta(days=local.weekday())


def band(quantity):
    return 'small' if quantity < 1000 else 'large'


def token(sn):
    return hashlib.sha256(('site266:FC27:Coins:' + sn).encode()).hexdigest()


def accounting_total(raw, witness, receipt, records, intervals, now):
    """Same paid-status witness and continuous trade coverage as the historical same-order report."""
    if not (raw.get('status_format') == '已完成' and witness and receipt and records
            and str(raw.get('id')) == witness.get('id') and raw['paytime'] == witness.get('paidAt')
            and admin_money(raw.get('amount_usd_format'), '$') is not None
            and admin_money(raw.get('amount_usd_format'), '$') == admin_money(witness.get('amountUsd'), '$')):
        return None
    observed = instant(receipt['observedAt'])
    cutoff = observed.astimezone(LOCAL).strftime('%Y-%m-%d %H:%M:%S')
    if observed > now or not any(lo <= raw['paytime'] <= cutoff <= hi for lo, hi in intervals):
        return None
    values = [number(r.get('cost_total')) for r in records]
    if None in values or any(not raw['paytime'] <= r['trade_at'] <= cutoff for r in records):
        return None
    return sum(values, Decimal(0))


def archive_quantity(record):
    qty,gift,price,cost = (number(record.get(k)) for k in ('qty','gift','cost_unit','cost_total'))
    if None in (qty,gift,price,cost):
        return None
    choices = {q for q in (qty,qty+gift) if q and abs(q*price-cost)<=Decimal('.01')}
    return choices.pop() if len(choices)==1 else None


class DailyCostSource:
    def __init__(self, now):
        for path in ('/opt/fs-exact-range-20261001','/opt/fs-hermes-fc','/opt/fs-order-session','/opt/fc27-cloud-browser'):
            if path not in sys.path:
                sys.path.append(path)
        from collect_p2pah_cost import SupplierFilter
        try:
            config = json.loads(SUPPLIER_POLICY.read_text(encoding='utf8'))
        except FileNotFoundError:
            if SUPPLIER_POLICY.is_symlink():
                raise
            config = {}
        self.policy = SupplierFilter(config)
        self.now = now
        self.windows = {}
        self.orders = {}
        self.attempted = set()
        self.markets = {}
        self.stamps = {}
        self.reader = None
        self.deadline = None
        self.captures = {}

    def read_week(self, start, publication_id=None):
        from shared_es_facts import read, read_main_paid_status
        from order_delivery_index import read_evidence
        from .business_source import shared_curve_attachment
        days = [str(start + timedelta(days=i)) for i in range(7)]
        if days[0] in self.windows:
            cached = self.windows[days[0]]
            if publication_id and publication_id != cached['publication_id']:
                raise ValueError('weekly_publication_changed')
            return self.summary(days[0])
        scope = dict(site_id='266', gid='1327', start=days[0], end=days[-1])
        shared = read(scope, **({'publication_id':publication_id} if publication_id else {}))
        coverage = shared['coverage']
        attached = shared_curve_attachment(shared, scope, as_of=self.now)
        if (not attached or not attached['historical_orders_coverage']['window_complete']
                or not set(days) <= set(coverage.get('day_revisions') or {})
                or publication_id and publication_id != coverage.get('publication_id')):
            raise ValueError('weekly_days_incomplete')
        admin = {token(row['order_no']):row for row in shared['rows']}
        items = attached['historical_orders']
        keys = {(MAIN, admin[row['order_key']]['order_no']) for row in items}
        evidence_error = None
        try:
            indexed = read_evidence(keys, as_of=self.now) if keys else None
        except (ValueError, OSError, sqlite3.Error):
            indexed = None
        if keys and not (indexed or {}).get('intervals'):
            try:
                indexed = self.archive_evidence(keys, days[0])
            except (OSError, ValueError, KeyError, TypeError):
                indexed = None
            if not indexed:
                evidence_error = 'delivery_evidence_unavailable'

        deliveries = defaultdict(list)
        stamps = dict(self.stamps)
        for record in (indexed or {}).get('rows', []):
            deliveries[record['sn']].append(record)
            stamps[str(record['delivery_id'])] = instant(record['trade_at'])
        try:
            status, receipts = read_main_paid_status(scope)
        except (ValueError, OSError, sqlite3.Error):
            status, receipts = {}, {}
            evidence_error = evidence_error or 'paid_status_witness_unavailable'

        receipt_revision = fingerprint(receipts)
        staged_orders = {}
        staged_markets = dict(self.markets)
        window = dict(days=days, publication_id=coverage['publication_id'],
            base_revision=fingerprint([coverage['source_revision'],coverage['day_revisions'],receipt_revision,
                                       (indexed or {}).get('revision')]), keys=[])
        for row in items:
            key = row['order_key']
            raw = admin[key]
            day = instant(row['paid_at']).astimezone(LOCAL).date().isoformat()
            quantity = number(row.get('base_k'))
            cash = admin_money(raw.get('amount_rmb_format'), '¥￥')
            merchandise = number(row.get('merchandise_before_discount_usd'))
            if (key in self.orders or key in staged_orders or day not in days or row['platform'] not in PLATFORMS
                    or not quantity):
                raise ValueError('weekly_paid_population_unverified')
            sn = raw['order_no']
            records = deliveries[sn]
            actual = accounting_total(raw, status.get((day,sn)), receipts.get(day), records,
                                      (indexed or {}).get('intervals', []), self.now)
            item = dict(key=key, sn=sn, raw=raw, day=day, platform=row['platform'],
                        band=band(quantity), cash=cash, merchandise=merchandise,
                        delivered_k=row.get('delivered_k'), records=records, actual=actual, source_gap=evidence_error)
            self.price(item, staged_markets, stamps)
            staged_orders[key] = item
            window['keys'].append(key)
        self.orders.update(staged_orders)
        self.windows[days[0]] = window
        self.markets, self.stamps = staged_markets, stamps
        return self.summary(days[0])

    def archive_evidence(self, keys, first_day):
        # read_evidence returns None while the current SQLite index trails the original captures.
        import order_delivery_index as index
        root = index.ROOT
        last_day = self.now.astimezone(LOCAL).date().isoformat()
        paths = [path for path in (root / 'delivery-days').glob('*.json') if first_day <= path.stem <= last_day]
        rolling = root / 'order-deliveries.json'
        if rolling.is_file():
            paths.append(rolling)
        captures = []
        for path in sorted(paths):
            if path not in self.captures:
                index.safe_path(path)
                if path.stat().st_size > index.MAX_SOURCE_BYTES:
                    raise ValueError('weekly_delivery_archive_size')
                self.captures[path] = index.parse_capture(path)
            capture = self.captures[path]
            if instant(capture[0]) <= self.now:
                captures.append(capture)
        if not captures:
            return None
        orders = {sn for _,sn in keys}
        records, spans, revisions = {}, [], []
        for seq,(observed, lo, hi, digest, rows, _) in enumerate(sorted(captures,key=lambda c:(c[0],c[3])),1):
            if digest in revisions:
                continue
            revisions.append(digest)
            spans, updates = index.bind_windows(spans,lo,hi,seq,observed)
            # A newer complete capture replaces the entire overlapping part, including removed records.
            records = {did:old for did,old in records.items() if not any(a <= old[0] <= b for a,b in updates)}
            for did,(trade,sn,body) in rows.items():
                if any(a <= trade <= b for a,b in updates):
                    records.pop(did,None)
                    if sn in orders:
                        records[did] = (trade,json.loads(body))
        windows = index._merge_trade_intervals([(a,b) for a,b,_,_ in spans])
        return dict(rows=[r for _,r in records.values()],revision=fingerprint(revisions),
                    intervals=[(index.local_second(a),index.local_second(b)) for a,b in windows])

    def price(self, item, markets, stamps):
        records = item['records']
        observed = sum((v for r in records if (v := number(r.get('cost_total'))) is not None),Decimal(0))
        item.update(observed=observed, refs=[], can_resolve=True)
        actual = item['actual']
        if not self.policy.accounts:
            complete = actual is not None or item.get('shipment_complete')
            item.update(low=observed, high=observed if complete else None,
                        reason=None if complete else item.get('source_gap') or 'same_order_cost_incomplete')
            return
        low = high = Decimal(0)
        reason = None
        can_resolve = False
        for record in records:
            ident = str(record['delivery_id'])
            week = monday_at(record['trade_at'])
            if week not in markets:
                markets[week] = ShippingMarket(week,self.now,self.policy,stamps)
            market = markets[week]
            platform = item['platform']
            cost = number(record.get('cost_total'))
            ext = market.external.get(ident)
            own = market.owned.get(ident)
            kind = record.get('supplier_kind')
            quantity = number(record.get('verified_k'))
            if ident not in market.conflicts and kind is None:
                member = market.members.get(ident)
                matched_external = ext and ext[:2] == (platform,instant(record['trade_at'])) and ext[3] == cost
                if member and member[:2] == (platform,instant(record['trade_at'])):
                    kind = member[2]
                    if kind == 'external' and matched_external:
                        quantity = ext[2]
                elif matched_external:
                    kind,quantity = 'external',ext[2]
                elif own and own==(platform,number(record.get('cost_unit'))):
                    kind = 'own'
            if kind=='external' and cost is not None:
                minimum = maximum = cost
            else:
                if quantity is None and record.get('quantity_unit')=='K':
                    quantity = archive_quantity(record)
                ref = market.rate(platform,band(quantity)) if quantity else None
                if ref:
                    item['refs'].append(ref)
                valued = (quantity * Decimal(ref['external_cost_cny']) / Decimal(ref['external_k'])
                          if ref else None)
                if kind=='own':
                    minimum = maximum = valued
                    if valued is None:
                        has_rate = bool(market.rate(platform,'small') or market.rate(platform,'large'))
                        reason = 'own_shipped_k_unverified' if not quantity and has_rate else 'shipping_week_external_rate_missing'
                        can_resolve |= quantity is None and has_rate
                else:
                    minimum = min(cost,valued) if cost is not None and valued is not None else Decimal(0)
                    maximum = max(cost,valued) if cost is not None and valued is not None else None
                    reason = 'supply_identity_unverified'
                    can_resolve = True
            low += minimum if minimum is not None else Decimal(0)
            high = high+maximum if high is not None and maximum is not None else None
        if actual is None and not item.get('shipment_complete'):
            high = None
            reason = item.get('source_gap') or 'same_order_cost_incomplete'
            can_resolve = True
        item.update(low=low,high=high,reason=reason,can_resolve=can_resolve)

    def resolve(self, week, key):
        start = week['start']
        if key not in self.windows[start]['keys']:
            raise ValueError('weekly_lookup_out_of_scope')
        item = self.orders[key]
        if item['cash'] is None or key in self.attempted or not item['can_resolve'] or not item['reason']:
            return self.summary(start)
        self.attempted.add(key)
        try:
            if self.reader is None:
                from order_http import OrderHTTP
                self.reader = OrderHTTP()
                if self.deadline is None:
                    self.deadline = monotonic() + 240
            records, complete_total = self.lookup(item)
            actual = complete_total if item['raw'].get('status_format') == '已完成' else None
            updated = dict(item,records=records,actual=actual,shipment_complete=complete_total is not None,source_gap=None)
            self.price(updated, self.markets, self.stamps)
            self.orders[key] = updated
        except (ValueError, KeyError, OSError, ArithmeticError, RuntimeError) as error:
            message = str(error)
            from collect_p2pah_cost import broker_failure
            if isinstance(error,TimeoutError):
                item['reason'] = 'weekly_point_read_timeout'
            elif broker_failure(message):
                item['reason'] = broker_failure(message)
            elif message == 'login_lost':
                item['reason'] = 'weekly_shared_order_session_unavailable'
            else:
                item['reason'] = (message if message.startswith('weekly_') else 'weekly_private_order_read_failed')
        return self.summary(start)

    def can_lookup(self):
        return self.deadline is None or monotonic() < self.deadline

    def timeout(self):
        left = self.deadline - monotonic()
        if left <= 0:
            raise ValueError('weekly_point_read_deadline')
        return min(20,left)

    def lookup(self,item):
        from collect_p2pah_cost import cost_query
        sn = item['sn']
        query = dict(cost_query(1), sn=sn, start=item['day']+' 00:00:00',
                     end=self.now.astimezone(LOCAL).strftime('%Y-%m-%d %H:%M:%S'), **{'source[]': MAIN})
        records = {}
        order_ids = set()
        for page_no in range(1,101):
            page = self.reader.delivery_page(dict(query,page=str(page_no)),timeout=self.timeout())
            selected = page.filters
            if (selected.get('lot-sn') != sn or selected.get('lot-source') not in ([MAIN],MAIN)
                    or tuple(selected.get(k) for k in ('lot-game','lot-area','lot-type','lot-genre'))!=('1322','0','1','1')
                    or selected.get('lot-start') != query['start'][:16] or selected.get('lot-end') != query['end'][:16]
                    or page.headers[1:11] != ('ID','交货类型','订单来源','商户订单号','交易时间','游戏','数量','赠送','￥采购单价','￥采购总价')
                    or '出货商' not in page.headers or len(page.order_ids)!=len(page.rows)):
                raise ValueError('weekly_point_filters_unverified')
            if not page.rows:
                break
            for raw,oid in zip(page.rows,page.order_ids):
                did = raw['ID']
                stamp = instant(raw['交易时间'].split('改')[0].strip())
                game = re.fullmatch(r'FC\s*27\s*▶\s*(PS|XBOX|PC)',raw['游戏'].strip(),re.I)
                total = number(raw['￥采购总价'])
                if (not did.isdecimal() or did in records or not oid or not oid.isdecimal()
                        or raw['商户订单号']!=sn or raw['订单来源']!=MAIN or raw['交货类型']!='订单发货'
                        or not game or game[1].upper()!=item['platform'] or total is None
                        or not instant(item['raw']['paytime']) <= stamp <= self.now):
                    raise ValueError('weekly_point_order_mismatch')
                order_ids.add(oid)
                supply = dict(record_id=did,platform=item['platform'],cny_per_1k=raw['￥采购单价'],
                              order_delivery=dict(supplier=raw['出货商']))
                external = self.policy.accepts(supply)
                kind = 'external' if external else (
                    'own' if self.policy.excluded.pop(did)['reason']=='own_supply' else 'unknown')
                records[did] = dict(delivery_id=did,cost_total=str(total),cost_unit=raw['￥采购单价'],
                    qty=raw['数量'],gift=raw['赠送'],trade_at=stamp.astimezone(LOCAL).strftime('%Y-%m-%d %H:%M:%S'),
                    supplier_kind=kind)
        else:
            raise ValueError('weekly_point_page_limit')
        if not records or len(order_ids)!=1:
            raise ValueError('weekly_point_original_order_unverified')
        for old in item['records']:
            current = records.get(str(old['delivery_id']))
            if (not current or number(current['cost_total'])!=number(old['cost_total'])
                    or instant(current['trade_at'])!=instant(old['trade_at'])):
                raise ValueError('weekly_point_archive_revision_conflict')
            if old.get('quantity_unit')=='K' and archive_quantity(old):
                current['verified_k'] = str(archive_quantity(old))
        total = sum((number(row['cost_total']) for row in records.values()),Decimal(0))
        complete = (item['actual'] is not None and total==item['actual']
                    and len(item['records'])==len(records))
        need_quantity = []
        for row in records.values():
            if row['supplier_kind']!='own' or row.get('verified_k'):
                continue
            week = monday_at(row['trade_at'])
            if week not in self.markets:
                self.markets[week] = ShippingMarket(week,self.now,self.policy,self.stamps)
            if self.markets[week].rate(item['platform'],'small') or self.markets[week].rate(item['platform'],'large'):
                need_quantity.append(row)
        if not complete or need_quantity:
            oid = order_ids.pop()
            detail = self.reader.order_detail(oid,timeout=self.timeout())
            if detail.status!='found':
                raise ValueError('weekly_point_detail_unverified')
            by_id = {str(line['id']):line for line in detail.deliveries}
            if (len(by_id)!=len(detail.deliveries) or set(by_id)!=set(records)
                    or any(number(line['total'])!=number(records[did]['cost_total']) for did,line in by_id.items())):
                raise ValueError('weekly_point_detail_revision_conflict')
            complete = detail.complete is True
            cache = {oid:dict(complete=detail.complete,goods=detail.goods,deliveries=detail.deliveries)}
            for row in need_quantity:
                k = verified_owned_k(row,oid,cache)
                if k:
                    row['verified_k'] = str(k)
        return list(records.values()), total if complete else None

    def summary(self, start):
        meta = self.windows[start]
        def cell():
            return dict(orders=0, revenue_cny=Decimal(0), merchandise_usd=Decimal(0), actual_cost_cny=Decimal(0),
                        known_actual_cost_cny=Decimal(0), strategy_cost_low_cny=Decimal(0),
                        strategy_cost_high_cny=Decimal(0), strategy_cost_evidence={}, gaps=[])
        daily = {day:{p:{b:cell() for b in ('small','large')} for p in PLATFORMS} for day in meta['days']}
        for key in meta['keys']:
            item = self.orders[key]
            row = daily[item['day']][item['platform']][item['band']]
            row['orders'] += 1
            row['known_actual_cost_cny'] += item['observed']
            for name, value in (('merchandise_usd',item['merchandise']),('revenue_cny',item['cash']),('actual_cost_cny',item['actual']),('strategy_cost_low_cny',item['low']),
                                ('strategy_cost_high_cny',item['high'])):
                if row[name] is not None:
                    row[name] = row[name]+value if value is not None else None
            for ref in item['refs']:
                row['strategy_cost_evidence'][ref['week']+'/'+ref['segment']] = ref
            if item['reason'] or item['cash'] is None:
                reason = item['reason'] if item['cash'] is not None else 'admin_paid_cny_unavailable'
                row['gaps'].append(dict(key=key,reason=reason,paid_cny=str(item['cash']) if item['cash'] is not None else None,
                    delivered_k=item['delivered_k'],strategy_cost_low_cny=str(item['low']) if item['low'] is not None else None,
                    strategy_cost_high_cny=str(item['high']) if item['high'] is not None else None,
                    can_resolve=item['cash'] is not None and item['can_resolve'] and key not in self.attempted))
        for platforms in daily.values():
            for bands in platforms.values():
                for row in bands.values():
                    for field,value in row.items():
                        if isinstance(value,Decimal):
                            row[field] = str(value)
        return dict(start=start,end=meta['days'][-1],days=meta['days'],complete=True,publication_id=meta['publication_id'],
                    source_revision=fingerprint([meta['base_revision'],daily]),daily=daily)


class ShippingMarket:
    """Reconcile immutable hourly list evidence into a closed shipping-week population."""
    def __init__(self, monday, now, policy, known_stamps):
        self.start = datetime.combine(monday,datetime.min.time(),LOCAL)
        self.stop = self.start + timedelta(days=7)
        self.external = {}
        self.owned = {}
        self.conflicts = set()
        self.members = {}
        self.bad_platforms = set()
        self.spans = defaultdict(list)
        cutoff = min(now, self.stop + timedelta(hours=4))
        packets = []
        for path in COST_EVIDENCE.glob('p2pah-cost-*.json'):
            try:
                stat = path.stat()
                if not self.start.timestamp() <= stat.st_mtime <= cutoff.timestamp()+120 or stat.st_size > 8*1024*1024:
                    continue
                data = json.loads(path.read_bytes())
                checked = instant(data['checked_at'])
                if (self.start <= checked <= cutoff and data.get('status')=='valid'
                        and data.get('cost_protocol')=='fc27_curve_v6'):
                    packets.append((checked,path.name,data))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        for _, _, data in sorted(packets,key=lambda p:(p[0],p[1])):
            try:
                self.add(data,policy,known_stamps)
            except (ValueError, KeyError, TypeError):
                # Malformed packets cannot certify a three-hour interval.
                continue
        self.complete_platforms = set()
        for platform,spans in self.spans.items():
            cursor = self.start
            for lo,hi in sorted(spans):
                if lo > cursor:
                    break
                cursor = max(cursor,hi)
            if cursor >= self.stop and platform not in self.bad_platforms:
                self.complete_platforms.add(platform)
        self.totals = defaultdict(lambda:[Decimal(0),Decimal(0)])
        for ident,(platform,stamp,k,cost) in self.external.items():
            if self.start <= stamp < self.stop and ident not in self.conflicts:
                total = self.totals[platform,band(k)]
                total[0] += cost
                total[1] += k

    def add(self, data, policy, known_stamps):
        # No interval contributes a rate until all three platforms' raw row counts match.
        samples = {c['platform']:c.get('v6_delivery_samples') or {} for c in data.get('costs',())}
        if set(samples) != set(PLATFORMS):
            return
        member_pages = [p for p in data.get('page_observations',())
                        if 'weekly_supply_members' in (p.get('observed') or {})]
        spans = {(instant(p['ps_window']['start']),instant(p['ps_window']['end'])) for p in member_pages}
        if any(hi-lo != timedelta(hours=3) for lo,hi in spans):
            return
        ext, own = {}, {}
        local_conflicts = set()
        counted = set()
        for platform,sample in samples.items():
            scope = sample.get('detail_scope') or {}
            if (sample.get('own_supply_supplier_id') != policy.supplier_id or not sample.get('window_complete')
                    or 'excluded_supplier_records' not in sample
                    or not all(scope.get(k) for k in ('full_detail_start','list_start','list_end'))):
                if member_pages:
                    # The full list still identifies every member. External rows without a verified
                    # cost in this platform will leave only this platform's capture incomplete.
                    continue
                return
            lo, hi, list_start = (instant(scope[k]) for k in ('full_detail_start','list_end','list_start'))
            if hi-lo != timedelta(hours=3) or list_start > lo:
                return
            spans.add((lo,hi))
            for record in sample.get('records',()):
                raw = record.get('quantity_evidence') or {}
                k, cost = number(raw.get('delivered_k')), number(raw.get('total_cny'))
                ident = str(record.get('record_id',''))
                if (not k or cost is None or record.get('verification') not in ('list_fast_path','order_detail')
                        or record.get('platform') != platform or not ident.isdecimal()):
                    continue
                stamp = instant(record.get('trade_at') or record.get('traded_at'))
                if not list_start <= stamp <= hi:
                    continue
                value = (platform,stamp,k,cost)
                if ident in ext or ident in own:
                    local_conflicts.add(ident)
                if not member_pages and (ident in local_conflicts or ident in self.owned or self.external.get(ident,value) != value):
                    self.conflicts.add(ident)
                    self.bad_platforms.update((platform,self.owned.get(ident,value)[0],self.external.get(ident,value)[0]))
                ext[ident] = value
                if lo <= stamp <= hi:
                    counted.add(ident)
            for record in sample['excluded_supplier_records']:
                ident = str(record.get('record_id',''))
                if record.get('reason') != 'own_supply' or record.get('qq') not in policy.accounts:
                    continue
                value = (platform,number(record.get('listed_cny_per_1k')))
                if not ident.isdecimal() or value[1] is None or record.get('platform')!=platform:
                    continue
                if ident in ext or ident in own:
                    local_conflicts.add(ident)
                if not member_pages and (ident in local_conflicts or ident in self.external or self.owned.get(ident,value)!=value):
                    self.conflicts.add(ident)
                    self.bad_platforms.update((platform,self.owned.get(ident,value)[0],self.external.get(ident,value)[0]))
                own[ident] = value
                stamp = known_stamps.get(ident)
                if list_start == lo or stamp is not None and lo <= stamp <= hi:
                    counted.add(ident)
        if len(spans)!=1:
            return
        lo,hi = spans.pop()
        if not member_pages:
            self.external.update(ext)
            self.owned.update(own)
        pages = [p for p in data.get('page_observations',()) if (p.get('ps_window') or {}).get('start')==lo.isoformat()
                 and p['ps_window'].get('end')==hi.isoformat()]
        counts = []
        for i,page in enumerate(pages,1):
            selected = page.get('observed') or {}
            count = selected.get('deliveryRowCount')
            if (page.get('http_status')!=200 or page.get('requested_page')!=i or type(count) is not int or count<0
                    or tuple(selected.get(k) for k in ('game','area','product','genre'))!=('1322','0','1','1')):
                return
            counts.append(count)
        if not counts or counts[-1] != 0 or not all(n > 0 for n in counts[:-1]):
            return
        if any('weekly_supply_members' in p['observed'] for p in pages):
            self.certify_members(pages,lo,hi,policy,ext,own,local_conflicts)
        elif sum(counts) == len(counted):
            # Older snapshots did not retain zero-price or unclassified list members.
            for ident,(platform,stamp,_,_) in self.external.items():
                if lo <= stamp <= hi and ident not in ext:
                    self.bad_platforms.add(platform)
            for platform in PLATFORMS:
                self.spans[platform].append((lo,hi + timedelta(seconds=1)))

    def replace_span(self, platform, lo, hi, verified):
        # Order windows have inclusive whole-second endpoints. Keep half-open spans internally.
        end = hi + timedelta(seconds=1)
        remainder = []
        for start, stop in self.spans[platform]:
            if stop <= lo or end <= start:
                remainder.append((start,stop))
            else:
                if start < lo:
                    remainder.append((start,lo))
                if end < stop:
                    remainder.append((end,stop))
        if verified:
            remainder.append((lo,end))
        self.spans[platform] = remainder

    def certify_members(self, pages, lo, hi, policy, ext, own, local_conflicts):
        # New receipts identify every original list row before zero-price/sample filtering.
        # An unidentified member or unverified external K only affects its own platform.
        members = {}
        residual = set()
        for page in pages:
            observed = page['observed']
            rows = observed.get('weekly_supply_members')
            if (not isinstance(rows,list) or len(rows) != observed['deliveryRowCount']
                    or observed.get('weekly_supply_policy_revision') != policy.revision):
                return
            for row in rows:
                ident = row['record_id']
                platform, stamp, kind = row['platform'],instant(row['trade_at']),row['supply_kind']
                if (not isinstance(ident,str) or not ident.isdecimal() or ident in members or platform not in PLATFORMS
                        or kind not in ('own','external','unknown') or not lo <= stamp <= hi):
                    return
                value = (platform,stamp,kind)
                if kind == 'unknown' or (kind == 'external' and (ident not in ext or ext[ident][:2] != value[:2])):
                    residual.add(platform)
                if ident in local_conflicts or (ident in own and kind != 'own'):
                    residual.add(platform)
                if ident in ext and (kind != 'external' or ext[ident][:2] != value[:2]):
                    residual.update((platform,ext[ident][0]))
                members[ident] = value

        # The latest complete list replaces the membership and quantitative proof inside
        # its range. Do not retain a deleted shipment or reuse an older cost for a new gap.
        superseded = {ident for ident,(_,stamp,_) in self.members.items() if lo <= stamp <= hi}
        superseded.update(ident for ident,(_,stamp,_,_) in self.external.items() if lo <= stamp <= hi)
        for ident in superseded | members.keys():
            self.members.pop(ident,None)
            self.external.pop(ident,None)
            self.owned.pop(ident,None)
        self.members.update(members)
        for ident,(platform,stamp,kind) in members.items():
            if kind == 'external' and ident not in local_conflicts and ident in ext and ext[ident][:2] == (platform,stamp):
                self.external[ident] = ext[ident]
        for platform in PLATFORMS:
            self.replace_span(platform, lo, hi, platform not in residual)

    def rate(self, platform, segment):
        if platform not in self.complete_platforms:
            return None
        cost,k = self.totals[platform,segment]
        basis = 'segment'
        if not k:
            cost,k = self.totals[platform,'large' if segment=='small' else 'small']
            basis = 'platform_combined'
        if not k:
            return None
        return dict(week=str(self.start.date()),platform=platform,segment=segment,basis=basis,
                    external_cost_cny=str(cost),external_k=str(k),cny_per_k=str(cost/k))


def verified_owned_k(row, order_id, cache):
    from collect_p2pah_cost import verified_delivery_cost
    record = dict(record_id=row['delivery_id'],cny_per_1k=row['cost_unit'],
                  order_delivery=dict(order_id=order_id,quantity=row['qty'],gift=row['gift'],cost_total=row['cost_total']))
    # The exact order detail was already read; this call uses its cached goods and split shipments.
    verified = verified_delivery_cost(None,record,cache)
    if verified:
        return number(verified['quantity_evidence']['delivered_k'])
    if number(row['cost_unit'])!=0 or number(row['cost_total'])!=0:
        return None
    detail = cache[order_id]
    line = next(d for d in detail['deliveries'] if str(d['id'])==row['delivery_id'])
    goods = [g for g in detail['goods'] if g['pid']==line['pid']]
    if (not detail['complete'] or len(goods)!=1 or (goods[0]['gid'],goods[0]['cid'],goods[0]['unit'])!=('1322','1','K')
            or (number(line['qty']),number(line['gift']),number(line['price']),number(line['total']))!=
               (number(row['qty']),number(row['gift']),Decimal(0),Decimal(0))):
        return None
    lots = [(number(d['qty']),number(d['gift'])) for d in detail['deliveries'] if d['pid']==line['pid']]
    if any(None in lot for lot in lots):
        return None
    quantities = [q+gift for q,gift in lots]
    used = number(goods[0]['used'])
    if (not used or used!=number(goods[0]['qty']) or sum(quantities)!=used
            or len(lots)>1 and any(q*1000==used for q in quantities)):
        return None
    # A zero charge does not distinguish quantity alone from quantity+gift, or K from M.
    # Establish the selected shipment's allocation across every reconciliation to fulfilled K.
    selected = number(line['qty']) + number(line['gift'])
    possible_other_totals = {Decimal(0)}
    target_choices = set()
    for part in detail['deliveries']:
        if part['pid'] != line['pid']:
            continue
        qty, gift = number(part['qty']), number(part['gift'])
        choices = {k for q in (qty, qty + gift) for k in (q, q * 1000) if 0 < k <= used}
        if str(part['id']) == row['delivery_id']:
            target_choices = choices
        else:
            possible_other_totals = {a + b for a in possible_other_totals for b in choices if a + b < used}
            if len(possible_other_totals) > 4096:
                return None
    matches = {q for q in target_choices if used - q in possible_other_totals}
    return selected if matches == {selected} else None
