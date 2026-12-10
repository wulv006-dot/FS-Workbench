"""Warm ordinary profit-history from the nightly publisher's closed Shipping aggregates."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path

from business_shipping import filters
from daily_archive import SCHEDULER_SCOPE, capture_time, summary_key
from fs_cleanup import cache_guard
from home_closed import PROFILES
from live_summary import CONTRACT
from profit_daily import normalise, validate_row
from profit_queries import ProfitQueries


def warm_day(archive, reader, profile, day):
    selector = dict(profile=profile, start=day, end=day, grain='day', contractId=CONTRACT,
                    profit_source='order-shipping-v1', profit_site='all', profit_category='-1',
                    profit_basis='shipping', admin_site='all', authorization_scope=SCHEDULER_SCOPE)
    value = archive.get('summary', selector)
    if value is None:
        return 'retained' if reader.load(profile, day) is not None else 'archive_missing'
    period = dict(start=day+' 00:00', end=(date.fromisoformat(day)+timedelta(days=1)).isoformat()+' 00:00')
    record = value['profile']
    raw, receipt = record['shipping'], value['sources']['Shipping']
    if (summary_key(value['query']) != selector or record['key'] != profile
            or value['query']['period'] != period or record['period'] != period
            or value['status'] != 'available' or value['stale'] is not False
            or raw['profileKey'] != profile or raw['system'] != 'order.p2pah.cn'
            or raw['timeBasis'] != '交易时间' or raw['filters'] != filters(dict(selector, period=period))
            or any(source['status'] != 'available' or source['stale'] is not False for source in (receipt, raw))
            or capture_time(raw['capturedAt']) != capture_time(receipt['capturedAt'])
            or capture_time(raw['capturedAt']) > datetime.now(timezone.utc)):
        raise ValueError('closed_shipping_source_mismatch')
    for field in ('shippingSalesCny', 'shippingCostCny', 'profitCny', 'profitMarginPct'):
        metric = raw['metrics'][field]
        status = 'not_applicable' if field == 'profitMarginPct' and metric['value'] is None else 'available'
        if metric['status'] != status or metric['unit'] != ('percent' if field == 'profitMarginPct' else 'CNY'):
            raise ValueError('closed_shipping_metric_mismatch')
    row = normalise(dict(raw, date=day), reader.expected)
    validate_row(row, reader.expected)
    # The ordinary reader and on-demand writer use this same reentrant lock and exact key.
    reader.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    with cache_guard(reader.cache, blocking=False):
        current = reader.load(profile, day)
        if current:
            existing, incoming = capture_time(current['capturedAt']), capture_time(row['capturedAt'])
            if existing == incoming and any(current[k] != row[k] for k in
                    ('salesCny','costCny','profitCny','profitMarginPct','orders','transactions')):
                raise ValueError('conflicting_shipping_observation')
            if existing >= incoming:
                return 'retained'
        # ProfitQueries.save retains 8192 files. Background warming must never evict another selection.
        target = reader.cache / (reader.key(profile, day) + '.json')
        if sum(1 for _ in reader.cache.glob('*.json')) + int(not target.exists()) > 8192:
            return 'cache_full'
        reader.save(row)
    return 'published'


def warm_month(archive, definitions, cache, anchor, denied):
    reader = ProfitQueries(definitions, None, None, None, cache)
    counts, gaps = {}, []
    for profile in PROFILES:
        if denied(profile):
            gaps.append(dict(profile=profile, reason='source_denied'))
            continue
        reader.expected[profile] = dict(sites='all-websites', gid=str(definitions[profile][2]), tid='-1',
                                        status='-1', aid='0', delivery='shipping')
        for n in range(1, anchor.day):
            day = anchor.replace(day=n).isoformat()
            try:
                outcome = warm_day(archive, reader, profile, day)
            except (ValueError, KeyError, TypeError) as exc:
                gaps.append(dict(profile=profile, day=day, reason=str(exc)))
                continue
            counts[outcome] = counts.get(outcome, 0) + 1
            if outcome in ('archive_missing', 'cache_full'):
                gaps.append(dict(profile=profile, day=day, reason=outcome))
    return dict(counts=counts, gaps=gaps)


def main():
    import fcntl
    from cache_retention import maintenance_reader
    from collector import PROFILES as definitions
    from daily_archive import Archive
    from home_closed_store import source_receipts
    from home_runtime import YieldSlot, priority_watch
    from home_snapshot import BJ, signature

    root = Path('/var/lib/fs-business-ranges')
    config = json.loads(Path(__file__).with_name('fc_detail_config.json').read_bytes())
    if not config['enabled']:
        return
    try:
        with priority_watch(), (root/'fc-home'/'worker.lock').open('a+b') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with maintenance_reader(create=False):
                sources = source_receipts(root, signature(config))[2]['sources']
                def denied(profile):
                    return sources.get('goal' if profile == 'FC27' else 'main', {}).get('denied')
                report = warm_month(Archive(), {p[0]:p for p in definitions}, root/'profit-days',
                                    datetime.now(BJ).date(), denied)
        print(json.dumps(report))
    except (BlockingIOError, YieldSlot) as exc:
        print(json.dumps(dict(status='deferred', reason=str(exc))))


if __name__ == '__main__':
    main()
