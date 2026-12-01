"""Deterministic weekly positioning proposals; prices still use the original hourly writer."""
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from time import monotonic
import sys
import uuid

from .curve_strategy_v6 import ANCHORS, MARKET_ANCHOR_VERSION, margin_band_parameters, market_anchor_parameters
from .financial import fingerprint, instant
from .platforms import PLATFORMS

LOCAL = timezone(timedelta(hours=8))


def week_start(now):
    day = now.astimezone(LOCAL).date()
    return day - timedelta(days=day.weekday())


def money(value):
    if isinstance(value, bool):
        raise ValueError('weekly_amount_missing')
    value = Decimal(str(value))
    if not value.is_finite() or abs(value) > Decimal('1e12'):
        raise ValueError('weekly_amount_invalid')
    return value


def validate_week(week, start, *, strategy=False):
    days = [(start+timedelta(days=i)).isoformat() for i in range(7)]
    if (week.get('complete') is not True or week.get('start') != days[0] or week.get('end') != days[-1]
            or week.get('days') != days or not week.get('source_revision')):
        raise ValueError('weekly_days_incomplete')
    for platform in PLATFORMS:
        for row in week['platforms'][platform].values():
            if type(row['orders']) is not int or row['orders'] < 0:
                raise ValueError('weekly_order_count_invalid')
            if strategy:
                money(row['strategy_gross_cny'])
            for field in ('merchandise_usd', 'revenue_cny', 'procurement_gross_cny'):
                amount = money(row[field])
                if field != 'procurement_gross_cny' and amount < 0:
                    raise ValueError('weekly_amount_invalid')
        if set(week['platforms'][platform]) != set(ANCHORS):
            raise ValueError('weekly_bands_incomplete')


def _target_proposal(platform, before, orders, previous_orders, gross, previous_gross, revenue, market,
                     last, frozen, monday):
    margin = gross / revenue if revenue > 0 else None
    previous_delta = money(last.get('delta_t', '0'))
    freeze_until = None
    step = Decimal('.01')
    if orders < previous_orders * market * Decimal('.85'):
        delta, rule = -step, 'protect_orders'
    elif margin is not None and margin < Decimal('.28'):
        delta, rule = step, 'repair_margin'
    elif frozen:
        delta, rule = Decimal(0), 'hold'
    elif previous_delta and gross >= previous_gross * market:
        delta, rule = previous_delta, 'continue_direction'
    elif previous_delta:
        delta, rule = -previous_delta, 'revert_direction'
        freeze_until = (monday + timedelta(weeks=2)).isoformat()
    elif margin is not None:
        delta, rule = (-step if margin > Decimal('.30') else step), 'probe'
    else:
        delta, rule = Decimal(0), 'hold'
    bound = not Decimal('.28') <= before + delta <= Decimal('.35')
    if bound:
        delta, freeze_until = Decimal(0), None
    return dict(platform=platform, before_t=str(before), after_t=str(before + delta), delta_t=str(delta),
                previous_delta_t=str(previous_delta), rule=rule, t_bound_reached=bound, freeze_until=freeze_until,
                orders=int(orders), previous_orders=int(previous_orders), strategy_gross_cny=str(gross),
                previous_strategy_gross_cny=str(previous_gross), market_ratio=str(market),
                margin_ratio=str(margin) if margin is not None else None)


def _promotion_comparison_week(proposal_week, margin_band):
    guard = (margin_band or {}).get('promotion_guard')
    if not guard:
        return False
    first_day = (date.fromisoformat(proposal_week) - timedelta(weeks=2)).isoformat()
    return first_day <= guard['last_redeem_day'] and guard['start_day'] < proposal_week


def _promotion_requires_owner(proposal, margin_band):
    return (proposal.get('automatic_hold_reason') == 'promotion_comparison_week'
            or _promotion_comparison_week(proposal['week_start'], margin_band))


def propose_adoption(previous, current, parameters, *, now, history=(), blocked=None, margin_band=None):
    """W is the last closed week; the proposal takes effect during this week."""
    monday = week_start(now)
    try:
        parameters = market_anchor_parameters(parameters)
        margin_band = margin_band_parameters(margin_band, parameters)
        validate_week(previous, monday-timedelta(days=14), strategy=bool(margin_band))
        validate_week(current, monday-timedelta(days=7), strategy=bool(margin_band))
    except (ValueError, KeyError, TypeError, ArithmeticError) as error:
        return dict(proposals=[], gaps=[str(error)], week_start=monday.isoformat())
    totals = lambda week, platform, field: sum((money(row[field]) for row in week['platforms'][platform].values()), Decimal(0))
    proposals = []
    expires = datetime.combine(monday + timedelta(days=3), datetime.min.time(), LOCAL).isoformat()
    field = 'delta_t' if margin_band else 'delta_p'
    hold = ({'automatic_hold_reason': 'promotion_comparison_week'}
            if _promotion_comparison_week(monday.isoformat(), margin_band) else {})
    for platform in PLATFORMS:
        others = [p for p in PLATFORMS if p != platform]
        denominator = sum(totals(previous,p,'orders') for p in others)
        if denominator <= 0:
            return dict(proposals=[], gaps=['weekly_market_comparison_unavailable'], week_start=monday.isoformat())
        market = max(Decimal('.85'), min(Decimal('1.15'), sum(totals(current,p,'orders') for p in others)/denominator))
        actions = sorted((r for r in history if r.get('platform') == platform and r.get('status') == 'CONFIRMED'
                          and field in r and r['week_start'] < monday.isoformat()), key=lambda r:r['week_start'])
        last = next((r for r in reversed(actions) if r['week_start'] == (monday-timedelta(days=7)).isoformat()), {})
        if margin_band:
            frozen = any(r.get('freeze_until') and r['freeze_until'] >= monday.isoformat() for r in actions)
            proposal = _target_proposal(platform, money(margin_band[platform]['target']),
                totals(current, platform, 'orders'), totals(previous, platform, 'orders'),
                totals(current, platform, 'strategy_gross_cny'), totals(previous, platform, 'strategy_gross_cny'),
                totals(current, platform, 'revenue_cny'), market, last, frozen, monday)
            proposal.update(procurement_gross_cny=str(totals(current, platform, 'procurement_gross_cny')),
                            previous_procurement_gross_cny=str(totals(previous, platform, 'procurement_gross_cny')))
            proposal['strategy_cost_evidence'] = {w['start']:w.get('strategy_cost_evidence', {}).get(platform, {})
                                                  for w in (previous, current)}
            proposals.append(dict(proposal, week_start=monday.isoformat(), expires_at=expires, **hold))
            continue
        frozen = {r['band'] for r in actions if r.get('freeze_until') and r['freeze_until'] > monday.isoformat()}
        unavailable = (blocked or {}).get(platform) or {}
        band, delta, freeze = 'small', Decimal(0), None
        if last and money(last['delta_p']) == Decimal('.01'):
            band = last['band']
            before, after = previous['platforms'][platform][band], current['platforms'][platform][band]
            keep = (after['orders'] >= money(before['orders'])*market*Decimal('.92')
                    and money(after['procurement_gross_cny']) >= money(before['procurement_gross_cny'])*market)
            rule = 'retain_raise' if keep else 'rollback_raise'
            if not keep:
                delta, freeze = Decimal('-.01'), (monday+timedelta(days=14)).isoformat()
        elif totals(current,platform,'orders') < totals(previous,platform,'orders')*market*Decimal('.85'):
            rule = 'recover_orders'
            available = [b for b in ANCHORS if b not in frozen and money(parameters[platform][b]['p']) >= Decimal('.02')]
            if available:
                band, delta = available[0], Decimal('-.02')
        else:
            rule = 'raise_position'
            last_raise = next((r for r in reversed(actions) if money(r['delta_p']) == Decimal('.01')), None)
            order = ['large','small'] if last_raise and last_raise['band'] == 'small' else ['small','large']
            available = [b for b in order if b not in frozen and not unavailable.get(b)
                         and money(parameters[platform][b]['p']) <= Decimal('.14')]
            if available:
                band, delta = available[0], Decimal('.01')
        before = money(parameters[platform][band]['p'])
        if not Decimal(0) <= before+delta <= Decimal('.15'):
            delta, freeze = Decimal(0), None
        revenue = totals(current,platform,'revenue_cny')
        proposals.append(dict(platform=platform, band=band, delta_p=str(delta), before_p=str(before),
            after_p=str(before+delta), rule=rule, market_ratio=str(market), freeze_until=freeze,
            week_start=monday.isoformat(), expires_at=expires,
            prior=deepcopy(previous['platforms'][platform]), current=deepcopy(current['platforms'][platform]),
            blocked=deepcopy(unavailable), frozen_bands=sorted(frozen),
            margin_ratio=str(totals(current,platform,'procurement_gross_cny')/revenue) if revenue > 0 else None))
    proposals.sort(key=lambda r:(money(r['margin_ratio']) if r['margin_ratio'] is not None else Decimal('Infinity'),r['platform']))
    return dict(proposals=proposals, gaps=[], week_start=monday.isoformat())


SUPPLIER_POLICY = Path('/etc/fc27-cloud/v6-cost-suppliers.json')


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
            config = json.loads(SUPPLIER_POLICY.read_text(encoding='utf-8'))
        except FileNotFoundError:
            if SUPPLIER_POLICY.is_symlink():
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
                    external = None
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
        unknown = 0
        for row in population:
            if row['external'] is None:
                unknown += 1
            if not row['external']:
                continue
            self.time_left(480)
            verified = self.collector.list_verified_cost(row, ref, repeated)
            if verified is None:
                verified = self.collector.verified_delivery_cost(self, row, self.details)
            if not verified:
                unknown += 1
                continue
            quantity = Decimal(verified['quantity_evidence']['delivered_k'])
            total = Decimal(verified['quantity_evidence']['total_cny'])
            band = totals[segment(quantity)]
            band[0] += total
            band[1] += quantity
        self.references[key] = (totals, unknown)
        return self.references[key]

    def own_shipped_k(self, row):
        # The shared verifier caches the original detail and accepts positive-cost shipments.
        verified = self.collector.verified_delivery_cost(self, row, self.details)
        if verified:
            return Decimal(verified['quantity_evidence']['delivered_k'])
        native = row['order_delivery']
        number = self.collector.shipment_number
        gap = 'weekly_own_quantity_unverified'
        if number(native['cost_total']) != 0 or number(row['cny_per_1k']) != 0:
            raise ValueError(gap)
        detail = self.details.get(native['order_id']) or {}
        matches = [d for d in detail.get('deliveries', ()) if str(d['id']) == row['record_id']]
        if not detail.get('complete') or len(matches) != 1:
            raise ValueError(gap)
        shipment = matches[0]
        goods = [g for g in detail['goods'] if g['pid'] == shipment['pid']]
        if (len(goods) != 1 or (goods[0]['gid'], goods[0]['cid'], goods[0]['unit']) != ('1322', '1', 'K')
                or number(shipment['price']) != 0 or number(shipment['total']) != 0
                or number(native['quantity']) != number(shipment['qty'])
                or number(native['gift']) != number(shipment['gift'])):
            raise ValueError(gap)
        # A zero charge cannot disambiguate the gift. Reconcile detail quantities against
        # the completed FC product's fulfilled K and reject million-unit balancing entries.
        lines = [d for d in detail['deliveries'] if d['pid'] == shipment['pid']]
        pairs = [(number(d['qty']), number(d['gift'])) for d in lines]
        if any(None in pair for pair in pairs):
            raise ValueError(gap)
        amounts = [q + g for q, g in pairs]
        used = number(goods[0]['used'])
        quantity = number(shipment['qty']) + number(shipment['gift'])
        if (not quantity or not used or used != number(goods[0]['qty']) or used != sum(amounts)
                or (len(lines) > 1 and any(k * 1000 == used for k in amounts))):
            raise ValueError(gap)
        return quantity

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
            if row['external'] is None:
                raise ValueError('cost_supplier_identity_unverified')
            matches.append((monday, row))
        if len({r['record_id'] for _, r in matches}) != len(matches):
            raise ValueError('weekly_duplicate_delivery')
        if all(row['external'] for _, row in matches):
            return Decimal(0)

        change = Decimal(0)
        for monday, row in matches:
            if row['external']:
                continue
            quantity = self.own_shipped_k(row)
            platform = order['platform']
            band = segment(quantity)
            totals, unknown = self.external_totals(monday, platform)
            amount, volume = totals[band]
            basis = 'segment'
            if not volume and unknown:
                raise ValueError('weekly_external_segment_coverage_unverified')
            if not volume:
                amount, volume = (sum(column) for column in zip(*totals.values()))
                basis = 'platform_combined'
            if not volume:
                raise ValueError('weekly_platform_external_cost_missing')
            rates = evidence.setdefault(platform, {}).setdefault(str(monday), {})
            rates[band] = dict(basis=basis, unverified_reference_rows=unknown, external_cost_cny=str(amount), external_k=str(volume),
                               cny_per_k=str(amount / volume))
            change += quantity * amount / volume - Decimal(row['order_delivery']['cost_total'])
        return change


def read_week(start, now, *, publication_id=None, strategy=True, supply=None):
    """Use the existing ES/Admin population and same-order archived procurement facts."""
    from .business_source import shared_curve_attachment
    sys.path[:0] = ['/opt/fs-exact-range-20261001', '/opt/fs-hermes-fc']
    from shared_es_facts import read

    scope = dict(start=start.isoformat(), end=(start+timedelta(days=6)).isoformat(), site_id='266', gid='1327')
    shared = read(scope, **({'publication_id':publication_id} if publication_id else {}))
    coverage = shared['coverage']
    attachment = shared_curve_attachment(shared, scope, as_of=now)
    days = [(start+timedelta(days=i)).isoformat() for i in range(7)]
    if (not attachment or not attachment['historical_orders_coverage']['window_complete']
            or not set(days) <= set(coverage.get('day_revisions') or {})):
        raise ValueError('weekly_days_incomplete')
    from .runtime import ordinary_delivery_archives
    facts = ordinary_delivery_archives(scope, shared)
    costs = {hashlib.sha256(('site266:FC27:Coins:'+row['order_no']).encode()).hexdigest():row
             for row in facts['orders']}
    provenance = dict(contract='shared_paid_orders_same_order_procurement_v1', sha256=fingerprint(facts))
    admin = {hashlib.sha256(('site266:FC27:Coins:'+row['order_no']).encode()).hexdigest():row for row in shared['rows']}
    totals = {p:{b:dict(orders=0, merchandise_usd=Decimal(0), revenue_cny=Decimal(0), procurement_gross_cny=Decimal(0))
                 for b in ANCHORS} for p in PLATFORMS}
    evidence = {}
    strategy_orders = []
    seen = set()
    for row in attachment['historical_orders']:
        key, platform = row['order_key'], row['platform']
        if key in seen or platform not in PLATFORMS or not row.get('base_k'):
            raise ValueError('weekly_order_identity_or_quantity_missing')
        seen.add(key)
        actual, original = costs.get(key) or {}, admin.get(key) or {}
        if (actual.get('status') != '已完成' or actual.get('actual_cost_cny') is None
                or actual.get('cost_coverage') != 'complete'
                or not actual.get('cost_records')
                or money(actual.get('admin_paid_usd')) != money(original.get('amount_usd_format'))):
            raise ValueError('weekly_same_order_procurement_missing')
        paid, cost = money(original.get('amount_rmb_format')), money(actual['actual_cost_cny'])
        if paid < 0 or cost < 0 or money(row['base_k']) <= 0 or not start <= instant(row['paid_at']).astimezone(LOCAL).date() <= start+timedelta(days=6):
            raise ValueError('weekly_order_scope_invalid')
        band = 'small' if money(row['base_k']) < 1000 else 'large'
        target = totals[platform][band]
        target['orders'] += 1
        target['merchandise_usd'] += money(row['merchandise_before_discount_usd'])
        target['revenue_cny'] += paid
        target['procurement_gross_cny'] += paid-cost
        if strategy:
            strategy_orders.append((row, actual, target))
    # Prove the paid cohort first; an incomplete same-order week needs no supplier scan.
    if strategy:
        if supply is None:
            supply = WeeklySupply(now)
        for bands in totals.values():
            for target in bands.values():
                target['strategy_gross_cny'] = target['procurement_gross_cny']
        for row, actual, target in strategy_orders:
            target['strategy_gross_cny'] -= supply.adjustment(row, actual, evidence)
    for bands in totals.values():
        for row in bands.values():
            if strategy:
                row['strategy_gross_cny'] = str(row['strategy_gross_cny'])
            for key in ('merchandise_usd','revenue_cny','procurement_gross_cny'):row[key]=str(row[key])
    return dict(start=scope['start'], end=scope['end'], days=days, complete=True, platforms=totals,
                strategy_cost_evidence=evidence, publication_id=coverage['publication_id'], source_revision=fingerprint(dict(
                    shared=coverage['source_revision'], days=coverage['day_revisions'], procurement=provenance, strategy=evidence, totals=totals)))


def expire(db, now):
    with db.transaction() as conn:
        for row in conn.execute('SELECT id,body FROM ladder_proposals'):
            value = json.loads(row['body'])
            if value['status'] == 'PROPOSED' and instant(value['expires_at']) <= now:
                db.put('ladder_proposals', row['id'], dict(value,status='EXPIRED',expired_at=now.isoformat()),conn)


def confirm_adoption(db, ident, actor, expected_revision, now, *, automatic=False):
    if type(expected_revision) is not int:raise ValueError('pricing_plan_revision_changed')
    expire(db,now)
    proposal = db.get('ladder_proposals',ident)
    if not proposal:
        raise ValueError('weekly_proposal_missing')
    if proposal['status'] == 'CONFIRMED':
        if proposal['confirmed_by'] != actor:raise ValueError('weekly_confirmation_conflict')
        return proposal
    plan = db.get('pricing_plans',proposal['plan_id'])
    if not plan or plan.get('smart_strategy_version') != MARKET_ANCHOR_VERSION:
        raise ValueError('weekly_market_plan_required')
    control = db.get('metadata','weekly-ladder-control:'+plan['plan_id']) or {}
    if automatic:
        if actor != 'system-weekly-ladder' or not control.get('automatic') or instant(control['eligible_after']) > now:
            raise PermissionError('weekly_automatic_not_authorized')
    elif actor != plan.get('actor'):
        raise PermissionError('weekly_plan_owner_required')
    plan_parameters = plan.get('parameters') or {}
    parameters = market_anchor_parameters(plan_parameters.get('market_anchor'))
    margin_band = plan_parameters.get('margin_band')
    if automatic and _promotion_requires_owner(proposal, margin_band):
        raise PermissionError('weekly_promotion_owner_confirmation_required')
    if bool(margin_band) != ('delta_t' in proposal):
        raise ValueError('weekly_proposal_expired_or_parameters_changed')
    platform = proposal['platform']
    revision = dict(strategy_version=MARKET_ANCHOR_VERSION, market_anchor=parameters)
    if margin_band:
        revision['margin_band'] = dict(margin_band, **{platform: {'target': proposal['after_t']}})
    else:
        parameters[platform][proposal['band']]['p'] = proposal['after_p']

    def check(conn,current,at):
        value = db.get('ladder_proposals',ident,conn)
        actual = current.get('parameters') or {}
        actual_margin = actual.get('margin_band')
        if bool(actual_margin) != bool(margin_band):
            raise ValueError('weekly_proposal_expired_or_parameters_changed')
        if margin_band:
            actual_value, expected = actual_margin[platform]['target'], value['before_t']
        else:
            anchors = market_anchor_parameters(actual.get('market_anchor'))
            actual_value, expected = anchors[platform][value['band']]['p'], value['before_p']
        if (value['status'] != 'PROPOSED' or instant(value['expires_at']) <= at
                or money(actual_value) != money(expected)):
            raise ValueError('weekly_proposal_expired_or_parameters_changed')
        value.update(status='CONFIRMED',confirmed_by=actor,confirmed_at=at.isoformat(),
                     confirmed_revision=expected_revision+1)
        db.put('ladder_proposals',ident,value,conn)
        return dict(weekly_proposal=ident,evidence_hash=value['evidence_hash'])
    if money(proposal['delta_t' if margin_band else 'delta_p']) == 0:
        with db.transaction() as conn:
            current = db.get('pricing_plans',plan['plan_id'],conn)
            if current['revision'] != expected_revision:raise ValueError('pricing_plan_revision_changed')
            db.owns(current,current['resources'],conn)
            check(conn,current,now)
            value=db.get('ladder_proposals',ident,conn)
            value['confirmed_revision']=expected_revision
            db.put('ladder_proposals',ident,value,conn)
    else:
        db.activate_curve_plan(plan['plan_id'],expected_revision,actor,ident,check,
            strategy_revision=revision)
    return db.get('ladder_proposals',ident)


def reject(db, ident, actor, now):
    expire(db,now)
    with db.transaction() as conn:
        row=db.get('ladder_proposals',ident,conn)
        plan=db.get('pricing_plans',row['plan_id'],conn) if row else None
        if not plan or actor != plan.get('actor'):raise PermissionError('weekly_plan_owner_required')
        if row['status']=='REJECTED' and row.get('rejected_by')==actor:return row
        if row['status']!='PROPOSED':raise ValueError('weekly_proposal_not_pending')
        return db.put('ladder_proposals',ident,dict(row,status='REJECTED',rejected_by=actor,rejected_at=now.isoformat()),conn)


def set_automatic(db, plan_id, actor, enabled, expected_revision, now):
    if type(enabled) is not bool:raise ValueError('weekly_automatic_invalid')
    if type(expected_revision) is not int:raise ValueError('pricing_plan_revision_changed')
    with db.transaction() as conn:
        plan=db.get('pricing_plans',plan_id,conn)
        control=db.get('metadata','weekly-ladder-control:'+plan_id,conn)
        if not plan or actor != plan.get('actor'):raise PermissionError('weekly_plan_owner_required')
        if plan['revision']!=expected_revision:raise ValueError('pricing_plan_revision_changed')
        db.owns(plan,plan['resources'],conn)
        if not control or enabled and now < instant(control['eligible_after']):
            raise ValueError('weekly_four_manual_weeks_required')
        return db.put('metadata','weekly-ladder-control:'+plan_id,
                      dict(control,automatic=enabled,actor=actor,updated_at=now.isoformat()),conn)


def run(db, plan_id, now):
    """Called after an original natural job completes; never create a timer or a price operation."""
    expire(db,now)
    plan=db.get('pricing_plans',plan_id)
    if not plan or plan['state']!='ACTIVE' or plan.get('smart_strategy_version')!=MARKET_ANCHOR_VERSION:
        return dict(status='inactive')
    if not {'base:'+p for p in PLATFORMS} <= set(plan['resources']):
        return dict(status='three_platform_owner_required')
    monday=week_start(now)
    if now.astimezone(LOCAL).weekday()!=0:return dict(status='not_monday')
    from .average_discount_v6 import yesterday_es_ready
    if not yesterday_es_ready(now):return dict(status='waiting_for_yesterday_es')
    key='weekly-ladder-control:'+plan_id
    control=db.get('metadata',key)
    ids=[str(uuid.uuid5(uuid.NAMESPACE_URL,'fc-weekly-ladder:'+monday.isoformat()+':'+p)) for p in PLATFORMS]
    existing=[db.get('ladder_proposals',ident) for ident in ids]
    if not all(existing):
        parameters = plan.get('parameters') or {}
        margin_band = parameters.get('margin_band')
        supply = WeeklySupply(now) if margin_band else None
        options = dict(strategy=bool(margin_band), supply=supply)
        current=read_week(monday-timedelta(days=7),now,**options)
        previous=read_week(monday-timedelta(days=14),now,publication_id=current['publication_id'],**options)
        blocked = {}
        if not margin_band:
            snapshot=db.get('metadata','latest_snapshot:'+plan_id) or {}
            decision=db.get('strategy_decisions',snapshot.get('snapshot_id')) or {}
            selections={r['platform']:r.get('selection') or {} for r in decision.get('curve') or []}
            for p in PLATFORMS:
                selected=selections.get(p) or {}
                position=selected.get('market_anchor') or {}
                if selected.get('source')!='market_anchor' or not (position.get('market_bands') or position.get('reference_usd_per_100k')):
                    raise ValueError('weekly_current_position_unverified')
                terms=position['parameters']
                blocked[p]={b:[] for b in ANCHORS}
                for band in ANCHORS:
                    market_band=(position.get('market_bands') or {}).get(band, {})
                    prices=market_band.get('reference_package_usd', position.get('reference_usd_per_100k', {}))
                    if market_band.get('fallback')=='floor_only' or position.get('floor_only'):
                        blocked[p][band].append('market_quotes_missing')
                    if 'U7Buy' in prices and 'Lootbar' in prices and money(prices['Lootbar'])*(1+money(terms[band]['p'])) >= money(prices['U7Buy'])*(1+money(terms[band]['u'])):
                        blocked[p][band].append('u7_cap')
                    if band in ((selected.get('cost_protection') or {}).get('segments') or {}):blocked[p][band].append('financial_floor')
        assessment=propose_adoption(previous,current,parameters.get('market_anchor'),
                                    now=now,history=db.all('ladder_proposals'),blocked=blocked,
                                    margin_band=margin_band)
        if assessment['gaps']:raise ValueError('weekly_assessment_incomplete:'+','.join(assessment['gaps']))
        with db.transaction() as conn:
            latest=db.get('pricing_plans',plan_id,conn)
            if latest['revision']!=plan['revision']:raise ValueError('pricing_plan_revision_changed')
            for proposal in assessment['proposals']:
                ident=ids[PLATFORMS.index(proposal['platform'])]
                if not db.get('ladder_proposals',ident,conn):
                    row=dict(proposal,proposal_id=ident,plan_id=plan_id,plan_revision=plan['revision'],status='PROPOSED',
                        created_at=now.isoformat(),source_revisions=[previous['source_revision'],current['source_revision']])
                    row['evidence_hash']=fingerprint(row)
                    db.put('ladder_proposals',ident,row,conn)
        for ident in ids:db.incident('weekly_ladder_proposal','daily_effect_review',[db.get('ladder_proposals',ident)['platform']],error='proposal:'+ident)
    if not control:
        control=dict(automatic=False,started_week=monday.isoformat(),
                     eligible_after=datetime.combine(monday+timedelta(days=28),datetime.min.time(),LOCAL).isoformat())
        db.put('metadata',key,control)
    margin_band = (plan.get('parameters') or {}).get('margin_band')
    for ident in ids:
        proposal=db.get('ladder_proposals',ident)
        if (control.get('automatic') and proposal['status']=='PROPOSED'
                and not _promotion_requires_owner(proposal, margin_band)):
            confirm_adoption(db,ident,'system-weekly-ladder',db.get('pricing_plans',plan_id)['revision'],now,automatic=True)
    notification_key='weekly-ladder-notification:'+monday.isoformat()
    notification=db.get('metadata',notification_key)
    if not notification:
        run_id=str(uuid.uuid5(uuid.NAMESPACE_URL,notification_key))
        notification=dict(run_id=run_id,quote=dict(run_id=run_id,daily_report=dict(
            report_kind='weekly_ladder_proposals',local_date=monday.isoformat(),weekly_ladder=ordered_proposals([db.get('ladder_proposals',i) for i in ids])),
            result=dict(decision_receipt=dict(sha256=fingerprint(ids)))))
        db.put('metadata',notification_key,notification)
    if (notification.get('receipt') or {}).get('phase') not in ('completed','failed','timeout','unknown'):
        import hermes_pricing_bridge as bridge
        receipt=bridge.review(dict(job_id=notification['run_id'],actor=plan['actor']),notification['quote'],mode='daily_review',wait_seconds=0)
        db.put('metadata',notification_key,dict(notification,receipt=receipt))
    return dict(status='assessed',proposal_ids=ids)


def ordered_proposals(rows):
    return sorted(rows,key=lambda r:(r['week_start'], -money(r['margin_ratio'])
                  if r.get('margin_ratio') is not None else Decimal('-Infinity'),r['platform']),reverse=True)


def state(db):
    plan=db.active_plan() or {}
    return dict(plan_id=plan.get('plan_id'),owner=plan.get('actor'),
                control=db.get('metadata','weekly-ladder-control:'+plan.get('plan_id','')) or {'automatic':False},
                proposals=ordered_proposals(r for r in db.all('ladder_proposals') if r['plan_id']==plan.get('plan_id'))[:12])
