"""Prepare a private, offline copy of FC home state for the reviewed signature transition."""
import argparse
from contextlib import closing
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'source'))
from fc_detail import atomic
from home_closed import closed_detail, dates
from home_closed_store import source_receipts
from home_snapshot import SCOPE

# Exact #1544 signature input order, including the three modules installed outside the range directory.
NATIVE = ('fc_detail_reader.py','fc_detail_model.py','fc_dashboard.py','home_source.py','home_snapshot.py',
          'home_worker.py','home_runtime.py','live_summary.py','summary_bridge.py','admin_summary.py',
          'range_primary_reader.py','channel_cost_source.py','collector.py','primary_fields.py','supplement_fields.py')
CLOSED = ('home_closed.py','home_closed_store.py')
G1_STORE = '295d535b036bff3028895ee4c7ef14e17e9c532f2b7064153c39d7a7b7a099fa'
REVIEWED = {
    'home_source.py': ('118139e06ff233d6253a9a221bfba33137f001b0887b8b565fb204fdcebd9a3c',
                       '38ef9032282274377ef89728e5a93bd74eb9d73382f02fdf8b05574e30530394'),
    'home_worker.py': ('448fae438865b9a18cd3c053a290542c7120abf2c72a7a5a2d24ad8c5e56050d',
                       'fbd44b0550257c0397b3f1c8a820afadae9cc17d768254cff331b31f6a2b120b'),
    'home_closed.py': ('e61c2fdbfb9a558ad8c5390df9d8144c2b87d616d3d909ec94db0b5a183e0dcc',
                       '616f14b6f0d462cf8541f002a06c619e7341e8e4f869b39b3a2c222224325415'),
}


def revisions(before, after):
    bundles = []
    for directory in (before, after):
        bundles.append({name:(directory/name).read_bytes() for name in
                        (*NATIVE, *CLOSED, 'fc_detail_config.json','fc_detail.py')})
    if hashlib.sha256(bundles[0]['home_closed_store.py']).hexdigest() != G1_STORE:
        raise ValueError('g1_closed_store_required')
    for name, raw in bundles[0].items():
        pair = (raw, bundles[1][name])
        if name in REVIEWED:
            if tuple(hashlib.sha256(v).hexdigest() for v in pair) != REVIEWED[name]:
                raise ValueError('unreviewed_transition: '+name)
        elif pair[0] != pair[1]:
            raise ValueError('incompatible_input: '+name)
    config = json.loads(bundles[0]['fc_detail_config.json'])
    ids = []
    for bundle in bundles:
        digest = hashlib.sha256(json.dumps(config, sort_keys=True).encode())
        for name in NATIVE:
            digest.update(name.encode())
            digest.update(bundle[name])
        native = digest.hexdigest()
        digest = hashlib.sha256(native.encode())
        for name in CLOSED:
            digest.update(bundle[name])
        ids.append((native, digest.hexdigest()))
    return config, ids


def stage(source, output, before, after, rollback=False):
    config, ids = revisions(before, after)
    (old, old_closed), (new, new_closed) = reversed(ids) if rollback else ids
    home = source/'fc-home'
    if not home.is_dir() or output.resolve().is_relative_to(source.resolve()):
        raise ValueError('separate_staging_directory_required')
    receipt_file, saved, effective = source_receipts(source, old)
    if receipt_file.exists() and saved.get('revision') != old:
        raise ValueError('source_receipt_revision_mismatch')
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    counts = dict(days=0, snapshots=0, packets=0, withheld=0, receipts=0)
    # All reads use a quiesced consistent copy. A failed staging directory is discarded whole.
    for name in ('inputs.sqlite3','published.sqlite3'):
        path = home/name
        if not path.is_file():
            continue
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as src, \
                closing(sqlite3.connect(output/name)) as db, db:
            src.backup(db)
            if name == 'inputs.sqlite3':
                if rollback and db.execute("SELECT 1 FROM sqlite_master WHERE name='unresolved_moves'").fetchone():
                    if db.execute('SELECT 1 FROM unresolved_moves WHERE revision=? LIMIT 1',(old,)).fetchone():
                        raise ValueError('unresolved_moves_require_reconciliation_before_rollback')
                db.execute('DELETE FROM days WHERE revision=?', (new,))
                rows = db.execute('INSERT INTO days SELECT day,?,cutoff,full_at,pieces FROM days WHERE revision=?',
                                  (new,old))
                counts['days'] = rows.rowcount
                continue
            db.row_factory = sqlite3.Row
            for row in db.execute('SELECT selector FROM snapshots').fetchall():
                spec = json.loads(row['selector'])
                if spec.get('scope') == SCOPE and spec.get('revision') == new:
                    db.execute('DELETE FROM snapshots WHERE selector=?',(row['selector'],))
            for row in src.execute('SELECT selector,payload,published,previous,previous_at,failure,touched,inputs FROM snapshots'):
                key, payload, stamp, previous, prev_at, reason, touched, inputs = row
                spec = json.loads(key)
                if spec.get('scope') != SCOPE or spec.get('revision') != old:
                    continue
                if spec.get('period') == 'week' and spec.get('part') == 'detail' and payload is not None:
                    proof = replay(source, 'week', spec['start'], spec['end'], config, old)
                    if not matches(proof, previous):
                        previous, prev_at = None, None
                    if not matches(proof, payload):
                        payload, stamp, inputs = previous, prev_at, None
                        reason = reason or 'home_closed_revision_pending'
                        counts['withheld'] += 1
                spec['revision'] = new
                db.execute('INSERT INTO snapshots(selector,payload,published,previous,previous_at,failure,touched,inputs) '
                           'VALUES(?,?,?,?,?,?,?,?)',(json.dumps(spec,sort_keys=True,separators=(',',':')),
                           payload,stamp,previous,prev_at,reason,touched,inputs))
                counts['snapshots'] += 1
    if saved or effective['sources']:
        # Pin the original witness state before ordinary SQLite retention expires it.
        atomic(output/'closed'/receipt_file.name, {**saved, **effective, 'revision':new})
        counts['receipts'] += 1
    for path in (home/'closed').glob('*.json'):
        if path == receipt_file:
            continue
        packet = json.loads(path.read_bytes())
        if packet.get('revision') != old_closed:
            counts['withheld'] += 1
            continue
        period = packet['period']
        if packet['part'] == 'detail' and period in ('week','month-closed'):
            bounds = dates(period,date.fromisoformat(packet['anchor']))
            proof = replay(source,period,*bounds,config,old) if bounds else None
            if proof != packet['data'] or not proof:
                counts['withheld'] += 1
                continue
        packet['revision'] = new_closed
        counts['packets'] += 1
        atomic(output/'closed'/path.name, packet)
    if not any(counts[k] for k in ('days','snapshots','packets','receipts')):
        raise ValueError('no_matching_source_revision')
    return dict(sourceRevision=old, targetRevision=new, sourceClosed=old_closed, targetClosed=new_closed, **counts)


def replay(source, period, start, end, config, revision):
    try:
        return closed_detail(source,period,start,end,config,revision)
    except (KeyError, TypeError, ValueError):
        return None


def matches(proof, encoded):
    try:
        return proof is not None and encoded is not None and proof == json.loads(encoded)
    except ValueError:
        return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source','output','before','after'):
        parser.add_argument('--'+name, required=True, type=Path)
    parser.add_argument('--rollback', action='store_true')
    print(json.dumps(stage(**vars(parser.parse_args())), indent=2))
