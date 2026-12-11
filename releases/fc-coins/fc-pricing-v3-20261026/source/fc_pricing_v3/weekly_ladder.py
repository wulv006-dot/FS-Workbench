"""Deterministic weekly positioning proposals; prices still use the original hourly writer."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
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
    if strategy and 'daily' in week:
        if set(week['daily']) != set(days):
            raise ValueError('weekly_days_incomplete')
        for day in days:
            for platform in PLATFORMS:
                bands = week['daily'][day][platform]
                if set(bands) != set(ANCHORS):
                    raise ValueError('weekly_bands_incomplete')
                for row in bands.values():
                    if type(row['orders']) is not int or row['orders'] < 0 or (row['revenue_cny'] is not None and money(row['revenue_cny']) < 0):
                        raise ValueError('weekly_paid_cohort_invalid')
                    low, high = row['strategy_cost_low_cny'], row['strategy_cost_high_cny']
                    for val in (row['actual_cost_cny'], low, high):
                        if val is not None and money(val) < 0:
                            raise ValueError('weekly_cost_bounds_invalid')
                    if low is not None and high is not None and money(low) > money(high):
                        raise ValueError('weekly_cost_bounds_invalid')
        return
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


def _target_outcomes(before, orders, previous_orders, low, high, previous_low, previous_high,
                     revenue, market, previous_delta, frozen, monday):
    """Enumerate feasible decisions over both gross intervals, including the threshold itself."""
    step = Decimal('.01')
    possibilities = []
    if orders < previous_orders * market * Decimal('.85'):
        possibilities.append((-step, 'protect_orders'))
    else:
        repair = revenue * Decimal('.28')
        if revenue > 0 and low < repair:
            possibilities.append((step, 'repair_margin'))
        if revenue == 0 or high >= repair:
            remaining_low = max(low, repair) if revenue > 0 else low
            if frozen:
                possibilities.append((Decimal(0), 'hold'))
            elif previous_delta:
                if high >= previous_low * market:
                    possibilities.append((previous_delta, 'continue_direction'))
                if remaining_low < previous_high * market:
                    possibilities.append((-previous_delta, 'revert_direction'))
            elif revenue > 0:
                if remaining_low <= revenue * Decimal('.30'):
                    possibilities.append((step, 'probe'))
                if high > revenue * Decimal('.30'):
                    possibilities.append((-step, 'probe'))
            else:
                possibilities.append((Decimal(0), 'hold'))
    outcomes = []
    for delta, rule in possibilities:
        bound = not Decimal('.28') <= before + delta <= Decimal('.35')
        freeze = (monday + timedelta(weeks=2)).isoformat() if rule == 'revert_direction' and not bound else None
        outcomes.append((Decimal(0) if bound else delta, rule, freeze, bound))
    return outcomes


def _daily_totals(week, platform):
    rows = [row for day in week['days'] for row in week['daily'][day][platform].values()]
    def total(field):
        return sum(money(r[field]) for r in rows) if all(r[field] is not None for r in rows) else None
    revenue = total('revenue_cny')
    cost_high, cost_low = total('strategy_cost_high_cny'), total('strategy_cost_low_cny')
    actual = total('actual_cost_cny')
    return dict(orders=sum(r['orders'] for r in rows), revenue=revenue,
                actual=revenue-actual if revenue is not None and actual is not None else None,
                low=revenue-cost_high if revenue is not None and cost_high is not None else Decimal('-Infinity'),
                high=revenue-cost_low if revenue is not None and cost_low is not None else Decimal('Infinity'),
                gaps=[g for r in rows for g in r['gaps']])


def _daily_evidence(week, platform):
    days = {}
    for day in week['days']:
        bands = {}
        for name, row in week['daily'][day][platform].items():
            if not row['orders']:
                continue
            bands[name] = {key:row[key] for key in ('orders','revenue_cny','actual_cost_cny','known_actual_cost_cny',
                            'strategy_cost_low_cny','strategy_cost_high_cny')}
            bands[name]['gap_reasons'] = sorted({g['reason'] for g in row['gaps']})
            if row.get('strategy_cost_evidence'):
                bands[name]['strategy_cost_evidence'] = row['strategy_cost_evidence']
        if bands:
            days[day] = bands
    return dict(start=week['start'], revision=week['source_revision'], days=days)


def _daily_target(previous, current, platform, before, market, last, frozen, monday, resolve, can_lookup):
    weeks = [previous, current]
    summaries = [_daily_totals(w, platform) for w in weeks]
    prev_delta = money(last.get('delta_t', '0'))
    attempted = set()
    relevant = (1, 0) if prev_delta and not frozen else (1,)
    initial_gaps = sum(len(v['gaps']) for v in summaries)
    skip_unbounded = set()
    gap_reason = 'weekly_cost_direction_unresolved'
    def possible(prior, present):
        states = (False, True) if frozen is None else (frozen,)
        return [outcome for state in states for outcome in _target_outcomes(
            before, present['orders'], prior['orders'], present['low'], present['high'],
            prior['low'], prior['high'], present['revenue'], market, prev_delta, state, monday)]
    while True:
        prior, present = summaries
        if market is None or (present['revenue'] is None and
                              present['orders'] >= prior['orders'] * market * Decimal('.85')):
            gap_reason = 'weekly_market_comparison_unavailable' if market is None else 'weekly_paid_revenue_unavailable'
            outcomes, actions, certain = [], set(), False
            break
        outcomes = possible(prior, present)
        actions = {delta for delta, _, _, _ in outcomes}
        certain = len(actions) == 1
        if certain or resolve is None:
            break
        if can_lookup is not None and not can_lookup():
            gap_reason = 'weekly_targeted_lookup_unavailable'
            break
        candidates = []
        for index in relevant:
            row = summaries[index]
            if row['revenue'] is None:
                continue
            gaps = row['gaps']
            if any(g['strategy_cost_high_cny'] is None and (not g['can_resolve'] or index in skip_unbounded
                   or (index, g['key']) in attempted) for g in gaps):
                bounded = [g for g in gaps if g['can_resolve'] and (index, g['key']) not in attempted
                           and None not in (g['strategy_cost_high_cny'], g['strategy_cost_low_cny'])]
                swing = sum(money(g['strategy_cost_high_cny']) - money(g['strategy_cost_low_cny']) for g in bounded)
                narrowed = list(summaries)
                narrowed[index] = dict(row, high=row['high'] - swing)
                # Even resolving every finite candidate at maximum cost cannot remove
                # an action while an independent open cost keeps gross unbounded below.
                if {d for d, _, _, _ in possible(*narrowed)} == actions:
                    gaps = [g for g in gaps if g['strategy_cost_high_cny'] is None]
            for gap in gaps:
                key = gap['key']
                if not gap.get('can_resolve') or (index, key) in attempted:
                    continue
                low, high = gap.get('strategy_cost_low_cny'), gap.get('strategy_cost_high_cny')
                if index in skip_unbounded and high is None:
                    continue
                if low is not None and high is not None and money(low) == money(high):
                    continue
                width = money(high)-money(low) if high is not None and low is not None else Decimal('Infinity')
                candidates.append((width, money(gap['paid_cny']) if gap.get('paid_cny') is not None else Decimal(0), index, key))
        if not candidates:
            if frozen is None:
                gap_reason = 'weekly_prior_freeze_unresolved'
            break
        _, _, index, key = max(candidates)
        attempted.add((index, key))
        updated = resolve(weeks[index], key)
        weeks[index] = updated
        narrowed = _daily_totals(updated, platform)
        unresolved = next((g for g in narrowed['gaps'] if g['key'] == key), None)
        if unresolved and unresolved['strategy_cost_high_cny'] is None:
            # This exact order still lacks an upper bound after the targeted read.
            # Leave the open tail visible; a successful read may leave other
            # individually resolvable orders and must not suppress their lookup.
            skip_unbounded.add(index)
        summaries[index] = narrowed
    rules = {v[1] for v in outcomes}
    rule = next(iter(rules)) if len(rules) == 1 else 'stable_direction'
    delta = next(iter(actions)) if certain else Decimal(0)
    freezes = {v[2] for v in outcomes} if certain else set()
    freeze = next(iter(freezes)) if len(freezes) == 1 else None
    possible_freeze = next((day for day in freezes if day), None) if len(freezes) > 1 else None
    def amount(v):
        return str(v) if v is not None and v.is_finite() else None
    def exact(row):
        return row['low'] if row['low'] == row['high'] else None
    gross = exact(present)
    return dict(platform=platform, before_t=str(before), after_t=str(before+delta), delta_t=str(delta),
                previous_delta_t=str(prev_delta), rule=rule if certain else 'hold_cost_uncertain',
                decision_basis='daily_strategy_bounds', t_bound_reached=bool(outcomes) and all(v[3] for v in outcomes),
                freeze_until=freeze, possible_freeze_until=possible_freeze, orders=present['orders'], previous_orders=prior['orders'],
                strategy_gross_bounds_cny=[amount(present[k]) for k in ('low','high')],
                previous_strategy_gross_bounds_cny=[amount(prior[k]) for k in ('low','high')],
                strategy_gross_cny=amount(gross), previous_strategy_gross_cny=amount(exact(prior)),
                procurement_gross_cny=amount(present['actual']), previous_procurement_gross_cny=amount(prior['actual']),
                margin_ratio=amount(gross/present['revenue']) if gross is not None and present['revenue'] else None,
                market_ratio=str(market) if market is not None else None, detail_requests=len(attempted),
                initial_gap_orders=initial_gaps, gap_orders=sum(len(row['gaps']) for row in summaries),
                daily_evidence=[_daily_evidence(w, platform) for w in weeks],
                gap_reason=None if certain else gap_reason)


def _target_proposal(platform, before, orders, previous_orders, gross, previous_gross, revenue, market,
                     last, frozen, monday):
    margin = gross / revenue if revenue > 0 else None
    previous_delta = money(last.get('delta_t', '0'))
    outcome, = _target_outcomes(before, orders, previous_orders, gross, gross, previous_gross,
                                previous_gross, revenue, market, previous_delta, frozen, monday)
    delta, rule, freeze_until, bound = outcome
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


def propose_adoption(previous, current, parameters, *, now, history=(), blocked=None, margin_band=None, resolve=None, can_lookup=None):
    """W is the last closed week; the proposal takes effect during this week."""
    monday = week_start(now)
    try:
        parameters = market_anchor_parameters(parameters)
        margin_band = margin_band_parameters(margin_band, parameters)
        daily = bool(margin_band) and 'daily' in current
        if bool(margin_band) and (daily != ('daily' in previous) or
                daily and (not current.get('publication_id') or current['publication_id'] != previous.get('publication_id'))):
            raise ValueError('weekly_comparison_publication_mismatch')
        validate_week(previous, monday-timedelta(days=14), strategy=bool(margin_band))
        validate_week(current, monday-timedelta(days=7), strategy=bool(margin_band))
    except (ValueError, KeyError, TypeError, ArithmeticError) as error:
        return dict(proposals=[], gaps=[str(error)], week_start=monday.isoformat())
    def totals(week, platform, field):
        bands = [week['daily'][day][platform] for day in week['days']] if 'daily' in week else [week['platforms'][platform]]
        return sum((money(row[field]) for group in bands for row in group.values()), Decimal(0))
    proposals = []
    expires = datetime.combine(monday + timedelta(days=3), datetime.min.time(), LOCAL).isoformat()
    field = 'delta_t' if margin_band else 'delta_p'
    hold = ({'automatic_hold_reason': 'promotion_comparison_week'}
            if _promotion_comparison_week(monday.isoformat(), margin_band) else {})
    for platform in PLATFORMS:
        others = [p for p in PLATFORMS if p != platform]
        denominator = sum(totals(previous,p,'orders') for p in others)
        if denominator <= 0 and not daily:
            return dict(proposals=[], gaps=['weekly_market_comparison_unavailable'], week_start=monday.isoformat())
        market = max(Decimal('.85'), min(Decimal('1.15'), sum(totals(current,p,'orders') for p in others)/denominator)) if denominator else None
        actions = sorted((r for r in history if r.get('platform') == platform and r.get('status') == 'CONFIRMED'
                          and field in r and r['week_start'] < monday.isoformat()), key=lambda r:r['week_start'])
        last = next((r for r in reversed(actions) if r['week_start'] == (monday-timedelta(days=7)).isoformat()), {})
        if margin_band:
            frozen = any(r.get('freeze_until') and r['freeze_until'] >= monday.isoformat() for r in actions)
            if daily:
                if not frozen and any((r.get('possible_freeze_until') or '') >= monday.isoformat() for r in actions):
                    frozen = None
                proposal = _daily_target(previous, current, platform, money(margin_band[platform]['target']),
                                         market, last, frozen, monday, resolve, can_lookup)
                proposals.append(dict(proposal, week_start=monday.isoformat(), expires_at=expires, **hold))
                continue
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


def read_week(start, now, *, publication_id=None, strategy=True, source=None):
    """Use the existing ES/Admin population and same-order archived procurement facts."""
    if strategy:
        if source is None:
            from .weekly_daily import DailyCostSource
            source = DailyCostSource(now)
        return source.read_week(start, publication_id=publication_id)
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
    for bands in totals.values():
        for row in bands.values():
            for key in ('merchandise_usd','revenue_cny','procurement_gross_cny'):row[key]=str(row[key])
    return dict(start=scope['start'], end=scope['end'], days=days, complete=True, platforms=totals,
                publication_id=coverage['publication_id'], source_revision=fingerprint(dict(
                    shared=coverage['source_revision'], days=coverage['day_revisions'], procurement=provenance)))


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
    es_status = 'ready' if yesterday_es_ready(now) else 'waiting_for_yesterday_es'
    observation = dict(status=es_status, local_date=monday.isoformat(), plan_id=plan_id,
                       revision=plan['revision'])
    if db.get('metadata', 'weekly-ladder-es') != observation:
        db.put('metadata', 'weekly-ladder-es', observation)
    if es_status == 'waiting_for_yesterday_es':
        return dict(status=es_status)
    key='weekly-ladder-control:'+plan_id
    control=db.get('metadata',key)
    ids=[str(uuid.uuid5(uuid.NAMESPACE_URL,'fc-weekly-ladder:'+monday.isoformat()+':'+p)) for p in PLATFORMS]
    existing=[db.get('ladder_proposals',ident) for ident in ids]
    if not all(existing):
        parameters = plan.get('parameters') or {}
        margin_band = parameters.get('margin_band')
        source = None
        if margin_band:
            from .weekly_daily import DailyCostSource
            source = DailyCostSource(now)
        options = dict(strategy=bool(margin_band), source=source)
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
                                    margin_band=margin_band, resolve=source.resolve if source else None,
                                    can_lookup=source.can_lookup if source else None)
        if assessment['gaps']:raise ValueError('weekly_assessment_incomplete:'+','.join(assessment['gaps']))
        with db.transaction() as conn:
            latest=db.get('pricing_plans',plan_id,conn)
            if latest['revision']!=plan['revision']:raise ValueError('pricing_plan_revision_changed')
            for proposal in assessment['proposals']:
                ident=ids[PLATFORMS.index(proposal['platform'])]
                if not db.get('ladder_proposals',ident,conn):
                    row=dict(proposal,proposal_id=ident,plan_id=plan_id,plan_revision=plan['revision'],status='PROPOSED',
                        created_at=now.isoformat(),source_revisions=[e['revision'] for e in proposal['daily_evidence']]
                            if 'daily_evidence' in proposal else [previous['source_revision'],current['source_revision']])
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
