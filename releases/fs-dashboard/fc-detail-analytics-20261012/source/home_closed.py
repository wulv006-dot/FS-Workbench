"""Build closed homepage summaries exclusively from verified native range archives."""
from contextlib import closing
from datetime import date, datetime, timedelta
import hashlib
import json
import sqlite3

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


def closed_detail(root, period, start, end, config, revision):
    """Prefer fully reread date partitions. A conflicting vector needs a reconciled exact range."""
    from home_snapshot import DETAIL_FILTERS
    from home_source import project

    stop = (date.fromisoformat(end) + timedelta(days=1)).isoformat() + ' 00:00'
    span = {'start': start + ' 00:00', 'end': stop}
    q = dict(mode='fc-detail', profile='FC27', start=start, end=end, period=span, grain='day', **DETAIL_FILTERS)
    if period == 'yesterday':
        q.update(start=start + ' 00:00', end=end + ' 23:00', grain='hour')
    path = root / 'fc-home' / 'inputs.sqlite3'
    chunks = {}
    if path.is_file():
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            for day, cutoff, pieces in db.execute(
                    'SELECT day,cutoff,pieces FROM days WHERE revision=? AND day BETWEEN ? AND ? ORDER BY day',
                    (revision, start, end)):
                chunks[day] = (cutoff, json.loads(pieces))
    pieces = []
    latest = None
    gap = False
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
        if native and native_stamp == max(stamps):
            daily = [native]
        elif cutoff != day.isoformat() + ' 00:00':
            gap = True
        if stamps:
            latest = max(stamps) if latest is None else max(latest, *stamps)
        pieces.extend(daily)

    def verified(parts):
        for piece in parts:
            coverage = piece['coverage']
            if (coverage.get('paid_complete') is not True or coverage.get('missing_days')
                    or coverage.get('missing_payment_time')):
                raise ValueError('home_paid_coverage_incomplete')
            if piece['shipping_coverage'].get('native_summary_reconciled') is not True:
                raise ValueError('home_native_reconciliation_missing')
        return project(parts, q, config)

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
        return verified([native])


def build_cells(root, archive, definitions, config, revision, anchor):
    """Produce aggregates and explicit gaps, with a shared version for all four FC views."""
    for period in PERIODS:
        bounds = dates(period, anchor)
        if bounds is None:
            continue
        for profile in PROFILES:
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
