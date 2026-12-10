"""Build closed homepage summaries exclusively from verified native range archives."""
from contextlib import closing
from datetime import date, datetime, timedelta
import hashlib
import json
import sqlite3
from collections import defaultdict

from home_runtime import summary_projection

PROFILES = ('MMOEXP', 'FC27', 'D4', 'POE2', 'WOW_FOREVER', 'AION2')
PERIODS = ('yesterday', 'week', 'month-closed')


def dates(period, anchor):
    end = anchor - timedelta(days=1)
    if period == 'yesterday':
        start = end
    elif period == 'week':
        start = anchor - timedelta(days=7)
    elif period == 'month-closed':
        start = anchor.replace(day=1)
    else:
        raise ValueError('invalid_closed_period')
    return (start.isoformat(), end.isoformat()) if start <= end else None


def archive_summary(archive, definition, start, end):
    """The archive validates the exact selection, version and gzip before returning its value."""
    from daily_archive import complete_native, native_key
    from live_summary import CONTRACT

    profile, _, gid, admin_game, group = definition
    selection = dict(profile=profile, grain='day', start=start, end=end)
    doc = archive.get('native', native_key(selection, definition))
    if doc is None:
        return None
    query = doc['query']
    record = doc['profile']
    period = {'start': start + ' 00:00', 'end': (date.fromisoformat(end) + timedelta(days=1)).isoformat() + ' 00:00'}
    admin, order = record['supplement'], record['primary']
    if (not complete_native(doc) or doc.get('consistentPeriod') is not True
            or any(query.get(k) != v for k, v in selection.items()) or 'analysis' in query
            or query.get('period') != period or record.get('period') != period or record.get('key') != profile
            or any(s.get('period') != period or s.get('normalisedScope') != 'all-websites' for s in (order, admin))
            or doc.get('currency') != 'USD' or order.get('currency') != 'USD'
            or admin.get('currency', doc['currency']) != 'USD'
            or admin.get('metrics', {}).get('revenueUsd', {}).get('unit') != 'USD'):
        raise ValueError('home_closed_archive_scope')
    af, of = admin['filters'], order['filters']
    if (str(af.get('game')) != str(admin_game) or af.get('site') not in ('', '0', 0)
            or af.get('pay_status') != 1 or af.get('order_status') != ''
            or any(af.get(k) not in (None, '') for k in
                   ('country_code', 'cid', 'client', 'discount_code', 'pay_type', 'product_type'))
            or af.get('date') != [period['start'], period['end']]
            or str(of.get('gid')) != str(gid) or of.get('tid') != ''
            or of.get('status') != ('3' if group == 'rpg' else '')
            or (of.get('start_paytime'), of.get('end_paytime')) != (period['start'], period['end'])
            or group == 'rpg' and query.get('adminCohort') != 'paid-all-status-v2'):
        raise ValueError('home_closed_archive_filters')

    # Exact-range Admin rows carry the currency on the enclosing record and metric.
    result = summary_projection({**selection, 'period': period, 'contractId': CONTRACT},
                                {**admin, 'currency': doc['currency']}, order)
    if profile == 'MMOEXP':
        rows = admin.get('dimensions', {}).get('games')
        if isinstance(rows, list):
            result['profile']['supplement']['dimensions']['games'] = [
                {k: row.get(k) for k in ('adminGameId', 'name', 'orders', 'revenueUsd')} for row in rows]
    result['sourceArchive'] = dict(version=doc['archive']['version'], contract=doc['scopeContractId'],
                                   rangeId=doc['rangeId'], generatedAt=doc['generatedAt'])
    return result


def detail_key(start, end, config):
    selection = dict(contract='fc-dashboard-category-v1-20261106', start=start, end=end, config=config)
    return hashlib.sha256(json.dumps(selection, sort_keys=True).encode()).hexdigest()


def exact_detail(directory, start, end, config):
    path = directory / (detail_key(start, end, config) + '.json')
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return None


def day_span(day):
    return dict(start=day+' 00:00', end=(date.fromisoformat(day)+timedelta(days=1)).isoformat()+' 00:00')


def verify_day(day, parts):
    from fc_dashboard import SHIPPING_MEMBERSHIP_CONTRACT, reconcile_shipping

    full = day_span(day)
    cursor = full['start']
    for part in parts:
        cov, proof = part['coverage'], part['shipping_coverage']
        span = cov['period']
        if (span['start'] != cursor or not cursor < span['end'] <= full['end']
                or proof.get('period') != span):
            raise ValueError('home_coverage_gap')
        cursor = span['end']
        if cov.get('paid_complete') is not True or cov.get('missing_days') or cov.get('missing_payment_time'):
            raise ValueError('home_paid_coverage_incomplete')
        if proof.get('membership_contract') != SHIPPING_MEMBERSHIP_CONTRACT:
            raise ValueError('home_closed_membership_unverified')
        rows = part['shipping']
        money = reconcile_shipping(rows, proof.get('native_shipping_sales_cny'), proof.get('native_cost_cny'))
        if (not money['native_summary_reconciled'] or proof.get('native_summary_reconciled') is not True
                or proof.get('native_transactions') != len(rows) or proof.get('detail_shipping_rows') != len(rows)):
            raise ValueError('home_native_reconciliation_missing')
        for rows, field, identity in ((part['orders'], 'paid_at', 'id'), (rows, 'trade_at', 'delivery_id')):
            for row in rows:
                try:
                    stamp = datetime.fromisoformat(row[field])
                except (KeyError, TypeError, ValueError):
                    raise ValueError('home_closed_identity_unlocated') from None
                if (not row.get(identity) or stamp.utcoffset() not in (None,timedelta(hours=8))
                        or not span['start'] <= stamp.isoformat(' ',timespec='minutes')[:16] < span['end']):
                    raise ValueError('home_closed_identity_unlocated')
    if cursor != full['end']:
        raise ValueError('home_coverage_gap')


def day_conflicts(chunks, selected, moves=(), require=(), rechecked=False):
    """Trace contradictions touching the selection through both payment and delivery witnesses."""
    from home_source import MEMBERSHIP_FIELDS

    def membership(row):
        return tuple(row.get(k) for k in MEMBERSHIP_FIELDS) + ((row.get('paid_at') or '')[:10],)

    affected, disputed = set(), set()
    paid, deliveries = defaultdict(list), defaultdict(list)
    buyers, lookups = defaultdict(list), defaultdict(list)
    for day, parts in chunks.items():
        for part in parts:
            for row in part['orders']:
                paid[str(row['site_id']), row['id']].append(day)
                buyers[row.get('site'), row['id']].append((membership(row), day))
            members = defaultdict(list)
            for row in part['shipping_orders']:
                members[row.get('site'), row['id']].append(row)
            for row in part['shipping']:
                deliveries[str(row['delivery_id'])].append(day)
                key = row['source'], row['sn']
                group = members[key]
                lookups[key].append((membership(group[0]) if len(group) == 1 else None, day))
    for index in (paid, deliveries):
        for days in index.values():
            if len(days) > 1 and not selected.isdisjoint(days):
                affected.update(days)
    for old_day, kind, site, identity in moves:
        found = set(paid[site,identity] if kind == 'paid' else deliveries[identity])
        sides = found | {old_day}
        if not selected.isdisjoint(sides):
            if not found or rechecked and not sides.issubset(selected):
                raise ValueError('home_closed_identity_unlocated')
            if not rechecked:
                affected.update(sides)
    for key in require:
        if (not lookups[key] or any(value is None or value[-1] not in selected for value, _ in lookups[key])):
            raise ValueError('home_closed_membership_unresolved')
    for key, witnesses in lookups.items():
        # A stable unassigned delivery remains unassigned even if its merchant
        # number also occurs in the paid cohort. Only the native index proves ownership.
        if any(value is not None for value, _ in witnesses):
            witnesses = witnesses + buyers.get(key, [])
        if len({value for value, _ in witnesses}) <= 1:
            continue
        days = {day for _, day in witnesses}
        days.update(value[-1] for value, _ in witnesses if value is not None)
        if not selected.isdisjoint(days):
            affected.update(days)
            disputed.add(key)
    if not affected.issubset(chunks):
        raise ValueError('home_closed_identity_unlocated')
    return affected, disputed


class DayRepair:
    """One guarded worker pass shares its attempted dates across the two closed windows."""
    def __init__(self, inputs, at, capture, guard, on_repaired):
        self.inputs, self.at, self.capture = inputs, at, capture
        self.guard, self.on_repaired, self.attempted = guard, on_repaired, set()


def repair_days(chunks, affected, disputed, repair, newer, moves):
    from home_source import input_piece, row_ids
    if repair is None:
        raise ValueError('home_closed_revision_pending')
    if affected & repair.attempted:
        raise ValueError('home_closed_revision_pending')
    repair.attempted.update(affected)
    repaired = {}
    for day in sorted(affected):
        repair.guard()
        piece = input_piece(repair.capture(day_span(day)))
        observed = datetime.fromisoformat(piece['as_of'])
        previous = max(datetime.fromisoformat(p['as_of']) for p in chunks[day])
        if (observed < previous or observed == previous and chunks[day] != [piece]
                or day in newer and observed <= datetime.fromisoformat(newer[day]['as_of'])):
            raise ValueError('home_closed_revision_pending')
        repaired[day] = piece
        verify_day(day, [piece])
    candidate = {**chunks, **{day:[piece] for day, piece in repaired.items()}}
    still_affected, _ = day_conflicts(candidate, affected, moves, require=disputed, rechecked=True)
    if still_affected:
        raise ValueError('home_closed_revision_pending')
    # A lost identity could have moved to a third date. Its removal alone is
    # insufficient evidence to republish either affected window.
    previously_seen = row_ids(p for day in affected for p in chunks[day]) | row_ids(newer.values())
    if previously_seen - row_ids(repaired.values()):
        raise ValueError('home_closed_identity_unlocated')
    repair.guard()
    repair.inputs.replace_closed(repaired, repair.at)
    if repair.on_repaired:
        repair.on_repaired()
    return candidate


def closed_detail(root, period, start, end, config, revision, *, repair=None, check_only=False):
    """Read signed partitions. Only the guarded worker may replace a contradictory day vector."""
    from home_snapshot import DETAIL_FILTERS
    from home_source import input_piece, project

    stop = (date.fromisoformat(end) + timedelta(days=1)).isoformat() + ' 00:00'
    span = {'start': start + ' 00:00', 'end': stop}
    q = dict(mode='fc-detail', profile='FC27', start=start, end=end, period=span, grain='day', **DETAIL_FILTERS)
    if period == 'yesterday':
        q.update(start=start + ' 00:00', end=end + ' 23:00', grain='hour')
    path = repair.inputs.path if repair else root / 'fc-home' / 'inputs.sqlite3'
    chunks = {}
    moves = []
    # The other end of a moved identity can lie outside the selected week.
    # Limit witnesses to the same retained revision and completely captured days.
    first = start if period == 'yesterday' else (date.fromisoformat(end)-timedelta(days=37)).isoformat()
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            db.execute('BEGIN')
            if period != 'yesterday' and db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='unresolved_moves'").fetchone():
                moves = db.execute('SELECT day,kind,site,identity FROM unresolved_moves '
                                   'WHERE revision=? AND day BETWEEN ? AND ?', (revision,first,end)).fetchall()
            for day, cutoff, pieces in db.execute(
                    'SELECT day,cutoff,pieces FROM days WHERE revision=? AND day BETWEEN ? AND ? ORDER BY day',
                    (revision, first, end)):
                if day >= start or cutoff == day_span(day)['end']:
                    chunks[day] = (cutoff, json.loads(pieces))
    pieces = []
    latest = None
    gap = False
    signed = {}
    newer_days = {}
    day, last = date.fromisoformat(start), date.fromisoformat(end)
    while day <= last:
        current = day.isoformat()
        day += timedelta(days=1)
        cutoff, daily = chunks.get(current, (None, []))
        native = exact_detail(root / 'fc-detail', current, current, config)
        stamps = [datetime.fromisoformat(p['as_of']) for p in daily]
        if native:
            native_stamp = datetime.fromisoformat(native['as_of'])
            stamps.append(native_stamp)
        if native and native_stamp == max(stamps) and period == 'yesterday':
            daily = [native]
        elif cutoff != day.isoformat() + ' 00:00':
            gap = True
        if stamps:
            latest = max(stamps) if latest is None else max(latest, *stamps)
        pieces.extend(daily)
        if daily:
            signed[current] = daily
            if period != 'yesterday' and native and native_stamp >= max(datetime.fromisoformat(p['as_of']) for p in daily):
                # The independent FC range key has no homepage signature. It can
                # corroborate signed facts even when its capture ID or backlog differs.
                facts = input_piece(native)
                if len(daily) != 1 or any(facts[k] != daily[0].get(k) for k in facts if k not in ('snapshot_id','as_of')):
                    newer_days[current] = native

    def verified(parts):
        for piece in parts:
            coverage = piece['coverage']
            if (coverage.get('paid_complete') is not True or coverage.get('missing_days')
                    or coverage.get('missing_payment_time')):
                raise ValueError('home_paid_coverage_incomplete')
            if piece['shipping_coverage'].get('native_summary_reconciled') is not True:
                raise ValueError('home_native_reconciliation_missing')
        return project(parts, q, config)

    if period != 'yesterday':
        witnesses = {day:parts for day, (_,parts) in chunks.items()}
        if not gap:
            for day, daily in signed.items():
                verify_day(day, daily)
        observations = dict(witnesses)
        for day, native in newer_days.items():
            verify_day(day, [native])
            observations[day] = [*witnesses[day], native]
        affected, disputed = day_conflicts(observations, set(signed), moves)
        affected.update(newer_days)
        if affected:
            if gap:
                raise ValueError('home_closed_revision_pending')
            for day in affected - signed.keys():
                verify_day(day, witnesses[day])
            witnesses = repair_days(witnesses, affected, disputed, repair, newer_days, moves)
        if not gap:
            if check_only:
                return
            return verified([p for day in signed for p in witnesses[day]])
    try:
        if gap:
            raise ValueError('home_coverage_gap')
        return verified(pieces)
    except ValueError as exc:
        if str(exc) not in ('home_coverage_gap', 'home_delivery_revision_conflict', 'home_paid_revision_conflict',
                            'home_membership_revision_conflict', 'home_paid_coverage_incomplete',
                            'home_native_reconciliation_missing'):
            raise
        native = exact_detail(root / 'fc-detail', start, end, config)
        if native is None or latest is not None and datetime.fromisoformat(native['as_of']) < latest:
            raise
        if period != 'yesterday' and day_conflicts({start:[native]}, {start})[0]:
            raise ValueError('home_closed_revision_pending')
        return verified([native])


def build_cells(root, archive, definitions, config, revision, anchor):
    """The full preheat includes summary definitions. A day repair republishes its two FC detail cells."""
    for period in PERIODS if definitions is not None else ('week','month-closed'):
        bounds = dates(period, anchor)
        if bounds is None:
            continue
        for profile in PROFILES if definitions is not None else ():
            part = 'main' if profile == 'MMOEXP' else 'summary'
            try:
                data = archive_summary(archive, definitions[profile], *bounds)
                failure = None if data is not None else 'home_closed_archive_missing'
            except (KeyError, TypeError, ValueError) as exc:
                data, failure = None, str(exc) if str(exc).startswith('home_') else 'home_closed_archive_invalid'
            yield (profile, period, part), data, failure
        try:
            detail = closed_detail(root, period, *bounds, config, revision)
            yield ('FC27', period, 'detail'), detail, None
        except (KeyError, TypeError, ValueError, sqlite3.Error) as exc:
            yield ('FC27', period, 'detail'), None, (
                str(exc) if str(exc).startswith('home_') else 'home_closed_input_invalid')


def preview(root, archive, definitions, config, revision, anchor):
    """Operator readback. Print only keys, native versions and coverage."""
    from time import monotonic
    started = monotonic()
    rows = []
    for (profile, period, part), data, failure in build_cells(root, archive, definitions, config, revision, anchor):
        row = dict(profile=profile, period=period, part=part, start=dates(period, anchor)[0],
                   end=dates(period, anchor)[1], failure=failure)
        if data and part == 'detail':
            row.update(version=data['all']['snapshot_id'], platforms={
                p: dict(points=len(v['fc_dashboard']['trend']),
                        grossAvailable=v['fc_dashboard']['totals'].get('gross_profit_cny') is not None)
                for p, v in data.items()})
        elif data:
            row.update(version=data['sourceArchive']['version'], sourceTimes=data['sources'])
        rows.append(row)
    return dict(anchor=anchor.isoformat(), cells=rows, seconds=round(monotonic()-started, 3), upstreamRequests=0)


if __name__ == '__main__':
    import argparse
    from pathlib import Path
    from collector import PROFILES as DEFINITIONS
    from daily_archive import Archive
    from home_snapshot import BJ, signature

    cli = argparse.ArgumentParser(description='Inspect the closed homepage projections using only existing data.')
    cli.add_argument('--anchor', type=date.fromisoformat, default=datetime.now(BJ).date())
    args = cli.parse_args()
    config = json.loads(Path(__file__).with_name('fc_detail_config.json').read_bytes())
    print(json.dumps(preview(Path('/var/lib/fs-business-ranges'), Archive(), {d[0]: d for d in DEFINITIONS},
                             config, signature(config), args.anchor), ensure_ascii=False))
