"""Re-project contiguous native inputs; snapshots contain only the homepage fields."""
from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import json
import sqlite3
from collections import defaultdict

from fc_detail_model import aggregate, deduplicate

MEMBERSHIP_FIELDS = ('site_id','site_group','platform','platform_status','category','category_status')

def row_ids(parts):
    keys = set()
    for part in parts:
        keys.update(('paid', str(row['site_id']), row['id']) for row in part['orders'])
        keys.update(('trade', '', str(row['delivery_id'])) for row in part['shipping'])
    return keys


def changed_facts(before, after, cutoff):
    def index(parts):
        facts, membership = {}, {}
        for p in parts:
            known = defaultdict(list)
            for r in p['shipping_orders']:
                known[(r.get('site'),r['id'])].append(tuple(r.get(k) for k in MEMBERSHIP_FIELDS))
            for r in p['orders']:
                if r['paid_at'][:16].replace('T', ' ') < cutoff:
                    facts[('paid', r.get('site_id'), r['id'])] = r
            for r in p['shipping']:
                if r['trade_at'][:16] < cutoff:
                    facts[('shipped', str(r['delivery_id']))] = r
                    key = r['source'], r['sn']
                    membership[key] = sorted(known[key],key=repr)
        return facts, membership
    (old, old_members), (new, new_members) = index(before), index(after)
    return dict(late=len(new.keys()-old.keys()), removed=len(old.keys()-new.keys()),
                revised=sum(old[k] != new[k] for k in old.keys() & new.keys()),
                membership_revised=sum(old_members[k] != new_members[k] for k in old_members.keys() & new_members.keys()))


class Inputs:
    """Private date partitions. A complete reread replaces the whole revision, including removals."""
    def __init__(self, directory, revision):
        self.revision = revision
        self.path = directory / 'inputs.sqlite3'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS days(day TEXT NOT NULL, revision TEXT NOT NULL, '
                       'cutoff TEXT NOT NULL, full_at REAL NOT NULL, pieces TEXT NOT NULL, '
                       'PRIMARY KEY(day,revision))')
            db.execute('CREATE TABLE IF NOT EXISTS unresolved_moves(revision TEXT, day TEXT, kind TEXT, '
                       'site TEXT, identity TEXT, PRIMARY KEY(revision,day,kind,site,identity))')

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
        chunk = input_piece(new)
        result = [chunk] if full else [*parts,chunk]
        changes = changed_facts(parts, result, prior[0]) if full and prior else {}
        with closing(sqlite3.connect(self.path)) as db, db:
            if closed and changes.get('removed'):
                db.executemany('INSERT OR IGNORE INTO unresolved_moves VALUES(?,?,?,?,?)',
                               ((self.revision,day,*key) for key in row_ids(parts)-row_ids(result)))
            db.execute('INSERT OR REPLACE INTO days VALUES(?,?,?,?,?)', (
                day,self.revision,cutoff,at.timestamp() if full else prior[1],json.dumps(result,allow_nan=False)))
            oldest = (at.date()-timedelta(days=38)).isoformat()
            db.execute('DELETE FROM days WHERE day < ?', (oldest,))
            db.execute('DELETE FROM unresolved_moves WHERE day < ?', (oldest,))
        return changes

    def remember_observed(self, day, identities):
        if identities:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.executemany('INSERT OR IGNORE INTO unresolved_moves VALUES(?,?,?,?,?)',
                               ((self.revision,day,'seen_'+kind,site,identity) for kind,site,identity in identities))

    def replace_closed(self, repaired, at):
        """Publish the verified repair vector together, including both ends of a moved delivery."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executemany('INSERT OR REPLACE INTO days VALUES(?,?,?,?,?)', (
                (day, self.revision, piece['coverage']['period']['end'],
                 max(at.timestamp(), datetime.fromisoformat(piece['as_of']).timestamp()),
                 json.dumps([piece], allow_nan=False)) for day, piece in repaired.items()))
            db.executemany('DELETE FROM unresolved_moves WHERE revision=? AND day=?',
                           ((self.revision,day) for day in repaired))


def input_piece(new):
    # Backlog and page observations are not homepage inputs. The resolved trade cohort is.
    chunk = {k:new[k] for k in ('orders','shipping','shipping_orders','as_of','snapshot_id','shipping_coverage')}
    chunk['coverage'] = {k:new['coverage'][k] for k in ('period','paid_complete','missing_days','missing_payment_time')
                         if k in new['coverage']}
    return chunk


def project(pieces, query, config):
    period = query['period']
    cursor = period['start']
    proofs = []
    orders, shipping = [], []
    members, membership_proof = {}, {}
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
        source_members = defaultdict(list)
        for row in data['shipping_orders']:
            source_members[(row.get('site'),row['id'])].append(row)
        # A lookup from another payment day cannot silently resolve a missing or
        # ambiguous delivery membership. Conflicting native evidence needs one exact-range read.
        for key in {(r['source'],r['sn']) for r in data['shipping']}:
            group = source_members[key]
            proof_key = tuple(group[0].get(k) for k in MEMBERSHIP_FIELDS) if len(group)==1 else None
            if key in membership_proof and membership_proof[key] != proof_key:
                raise ValueError('home_membership_revision_conflict')
            members[key],membership_proof[key] = group,proof_key
        shipping.extend(data['shipping'])
    if not pieces or cursor != period['end']:
        raise ValueError('home_coverage_gap')
    if not all(p.get('native_summary_reconciled') is True for p in proofs):
        raise ValueError('home_native_reconciliation_missing')
    # Disjoint trade windows cannot contain the same delivery twice. Movement between
    # two source revisions must be repaired from the affected native windows.
    identities = [str(r['delivery_id']) for r in shipping]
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
    contracts = {p.get('membership_contract') for p in proofs}
    if len(contracts) == 1 and None not in contracts:
        evidence['membership_contract'] = contracts.pop()
    if any(p.get('membership_read_failed') or p.get('reason') == 'shipping_membership_failed' for p in proofs):
        evidence['membership_read_failed'] = True
    unique_orders = deduplicate(orders)
    if len(unique_orders) != len(orders):
        raise ValueError('home_paid_revision_conflict')
    dataset = dict(orders=unique_orders, backlog=[], shipping_orders=[row for group in members.values() for row in group], shipping=shipping,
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
                               fc_dashboard=dict({k:dashboard[k] for k in
                                                  ('contractId','totals','coverage','platform_shipping') if k in dashboard}, trend=[
                                                     {k:row[k] for k in ('date','gross_profit_cny')}
                                                     for row in dashboard['trend']]))
    return views
