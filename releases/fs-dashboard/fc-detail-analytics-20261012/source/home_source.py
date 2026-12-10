"""Re-project contiguous native inputs; snapshots contain only the homepage fields."""
from contextlib import closing
from datetime import date, timedelta
import hashlib
import json
import sqlite3

from fc_detail_model import aggregate, deduplicate


def changed_facts(before, after, cutoff):
    def index(parts):
        facts = {}
        for p in parts:
            for r in p['orders']:
                if r['paid_at'][:16].replace('T', ' ') < cutoff:
                    facts[('paid', r.get('site_id'), r['id'])] = r
            for r in p['shipping']:
                if r['trade_at'][:16] < cutoff:
                    facts[('shipped', r['source'], r['delivery_id'])] = r
        return facts
    old, new = index(before), index(after)
    return dict(late=len(new.keys()-old.keys()), removed=len(old.keys()-new.keys()),
                revised=sum(old[k] != new[k] for k in old.keys() & new.keys()))


class Inputs:
    """Private date partitions. A complete reread replaces the whole revision, including removals."""
    def __init__(self, directory, revision):
        self.revision = revision
        self.path = directory / 'inputs.sqlite3'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS days(day TEXT NOT NULL, revision TEXT NOT NULL, '
                       'cutoff TEXT NOT NULL, full_at REAL NOT NULL, pieces TEXT NOT NULL, '
                       'PRIMARY KEY(day,revision))')

    def watermarks(self):
        with closing(sqlite3.connect(self.path)) as db:
            return {day:(cutoff, stamp) for day, cutoff, stamp in db.execute(
                'SELECT day,cutoff,full_at FROM days WHERE revision=?', (self.revision,))}

    def pieces(self, start, end):
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute('SELECT pieces FROM days WHERE revision=? AND day BETWEEN ? AND ? ORDER BY day',
                              (self.revision, start, end))
            return [p for (parts,) in rows for p in json.loads(parts)]

    def update(self, day, cutoff, at, capture):
        prior = self.watermarks().get(day)
        closed = cutoff[:10] != day
        elapsed = at.timestamp() - prior[1] if prior else 0
        # Native pay/trade times are selection cursors. Neither source publishes a revision cursor.
        # Re-read open days every six hours and on closure; rotate closed dates for later corrections.
        full = not prior or closed or elapsed >= 6 * 3600
        start = day+' 00:00' if full else prior[0]
        if start >= cutoff:
            return {}
        parts = self.pieces(day, day)
        span = {'start':start, 'end':cutoff}
        new = capture(span)
        proof = new['shipping_coverage']
        if (new['coverage']['period'] != span or proof.get('period') != span
                or new['coverage'].get('missing_days') or proof.get('native_summary_reconciled') is not True):
            raise ValueError('home_incomplete_source')
        # Backlog and page observations are not homepage inputs. The resolved trade cohort is.
        chunk = {k:new[k] for k in ('orders','shipping','shipping_orders','as_of','snapshot_id','shipping_coverage')}
        chunk['coverage'] = {k:new['coverage'][k] for k in ('period','paid_complete','missing_days','missing_payment_time')
                             if k in new['coverage']}
        result = [chunk] if full else [*parts,chunk]
        changes = changed_facts(parts, result, prior[0]) if full and prior else {}
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR REPLACE INTO days VALUES(?,?,?,?,?)', (
                day,self.revision,cutoff,at.timestamp() if full else prior[1],json.dumps(result,allow_nan=False)))
            db.execute('DELETE FROM days WHERE revision != ? OR day < ?',
                       (self.revision,(at.date()-timedelta(days=38)).isoformat()))
        return changes


def project(pieces, query, config):
    period = query['period']
    cursor = period['start']
    proofs = []
    orders, members, shipping = [], [], []
    dates, missing = [], []
    for data in pieces:
        cov, proof = data['coverage'], data['shipping_coverage']
        span = cov['period']
        if span['start'] != cursor or span['end'] <= cursor or proof.get('period') != span:
            raise ValueError('home_coverage_gap')
        cursor = span['end']
        proofs.append(proof)
        dates.append({'start':span['start'], 'end':cursor, 'readAt':data['as_of']})
        missing.extend(cov.get('missing_days', []))
        orders.extend(data['orders'])
        members.extend(data['shipping_orders'])
        shipping.extend(data['shipping'])
    if not pieces or cursor != period['end']:
        raise ValueError('home_coverage_gap')
    if not all(p.get('native_summary_reconciled') is True for p in proofs):
        raise ValueError('home_native_reconciliation_missing')
    # Disjoint trade windows cannot contain the same delivery twice. Movement between
    # two source revisions must be repaired from the affected native windows.
    identities = [(r['source'], r['delivery_id']) for r in shipping]
    if len(set(identities)) != len(identities):
        raise ValueError('home_delivery_revision_conflict')
    complete = all(p.get('status') == 'available' for p in proofs)
    paid_complete = all(p['coverage'].get('paid_complete') is True for p in pieces)
    revision = hashlib.sha256('|'.join(p['snapshot_id'] for p in pieces).encode()).hexdigest()[:24]
    coverage = dict(period=period, paid_complete=paid_complete, missing_days=sorted(set(missing)),
                    missing_payment_time=sum(p['coverage'].get('missing_payment_time', 0) for p in pieces),
                    backlog_status='unavailable')
    evidence = dict(period=period, status='available' if complete else 'partial',
                    native_summary_reconciled=True, reconciliation_status='matched',
                    membership_status='available' if complete else 'partial',
                    membership_failures=sum(p.get('membership_failures', 0) for p in proofs))
    dataset = dict(orders=deduplicate(orders), backlog=[], shipping_orders=deduplicate(members), shipping=shipping,
                   coverage=coverage, shipping_coverage=evidence, data_status='available' if complete and paid_complete else 'partial',
                   as_of=max(p['as_of'] for p in pieces), snapshot_id='fc-detail-'+revision)
    views = {}
    for platform in ('all', 'PS', 'XBOX', 'PC'):
        q = {**query, 'platform':platform}
        result = aggregate(dataset, q, config)
        dashboard = result['fc_dashboard']
        views[platform] = dict(contractId=result['contractId'], query=q, snapshot_id=dataset['snapshot_id'],
                               source_period=period, inputCoverage=dates, coverage=coverage,
                               dimensions={'platform':result['dimensions']['platform']},
                               fc_dashboard=dict(contractId=dashboard['contractId'], totals=dashboard['totals'],
                                                 coverage=dashboard['coverage'], trend=[
                                                     {k:row[k] for k in ('date','gross_profit_cny')}
                                                     for row in dashboard['trend']]))
    return views
