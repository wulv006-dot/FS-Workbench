"""Release admission for one sealed, read-only FC console recovery."""
from contextlib import closing, contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import stat


OPERATION_KEY = 'e99a5143f65f49053e459ee65c4923396c9a45f325ed8a03c091750bb5d734eb'
RECEIPT_KEY = '7e293ebe7a55c1ad1e3dc4f168f9ebbd0cb0c1dc791ffa29ea2477fbaef22df7'
RESOURCES = {'base:PS', 'base:XBOX'}
BASELINES = {
    'automation_tick.py': '9f2f79050d03d291b05c7edf051d5f3a4163713ad1bab9ac58455881c8bc9f0c',
    'coin_all_sync_job.py': 'b2c98ad015e30a99c7366ae6d35a4aa0ea285c6cc7068672a0dc28c26a70c323',
    'fc_pricing_v3/ledger.py': 'f3c0bf50c02be96854dd01961014671e63f4b75ee4a37b60e77099079cbea08b',
    'fc_pricing_v3/runtime.py': '2a87d4e293b62d5c5ac4a2352b103e12b408047efaec974dda927cea6c73b0a0',
}


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def validate_manifest(manifest):
    if (fingerprint(manifest.get('originalOperationId')) != OPERATION_KEY
            or manifest.get('originalReceiptSha256') != RECEIPT_KEY):
        raise ValueError('original_console_operation_changed')
    for row in manifest['files']:
        name = row['candidate'].removeprefix('source/').removeprefix('hermes-copy/')
        if row['beforeSha256'] != BASELINES[name]:
            raise ValueError('original_console_baseline_changed')


@contextmanager
def original_lock(root, ident):
    import fcntl
    import os
    if fingerprint(ident) != OPERATION_KEY:
        raise ValueError('original_console_operation_changed')
    path = root/'v3/operation-locks'/(OPERATION_KEY+'.lock')
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('original_console_operation_lock_invalid')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != 0:
            raise ValueError('original_console_operation_lock_invalid')
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def evidence(op, audit, leases, live):
    from coin_all_sync_job import curve_prices_match, curve_specs_match, editable
    ident, bundle = op['operation_id'], op['bundle']
    rows = audit['curve_results']
    if (fingerprint(ident) != OPERATION_KEY or audit.get('execution_id') != ident
            or op['status'] != 'PARTIALLY_APPLIED' or set(op['resources']) != RESOURCES
            or leases != {(resource, ident) for resource in RESOURCES}
            or audit.get('status') != 'PARTIAL' or audit.get('write_protocol') != 'fc27_curve_v6'
            or audit.get('pricing_decision_receipt') != bundle
            or fingerprint({k:v for k,v in bundle.items() if k != 'sha256'}) != bundle.get('sha256')
            or op['dispatch_context']['selected'] != audit.get('selected')
            or set(audit['selected']) != {'PS', 'XBOX'} or set(rows) != {'PS', 'XBOX'}):
        raise ValueError('original_console_operation_evidence_changed')
    ps, xbox = rows['PS'], rows['XBOX']
    key = fingerprint([ident, bundle['sha256'], ps['catalog'].get('send_intent'), ps['catalog'].get('post_response')])
    if (key != RECEIPT_KEY or ps['catalog']['status'] != 'confirmed' or ps['propagation']['status'] != 'confirmed'
            or xbox['catalog'] != {'status': 'pending'} or xbox['propagation'] != {'status': 'pending'}
            or any(r['operation_id'] != ident or r['platform'] != platform
                   or r['projection'] != {'status':'not_required'} or r['required_recipient_sites'] != ['266']
                   for platform, r in rows.items())):
        raise ValueError('original_console_write_receipt_changed')
    step, = op['steps']
    prior = [step, *step.get('receipt_history', [])]
    if (step.get('kind') != 'base' or not step.get('dispatched_at')
            or step['state'] != 'PARTIALLY_APPLIED'
            or step['receipt']['curve_results'] != rows
            or any(r.get('catalog') != {'status':'pending'} or r.get('projection') != {'status':'not_required'}
                   for stage in prior for r in [((stage.get('receipt') or {}).get('curve_results') or {}).get('XBOX')]
                   if r is not None)):
        raise ValueError('original_console_history_changed')
    for platform, row in rows.items():
        for field, action in [('before_hash', 'before_action'), ('target_hash', 'action')]:
            if row[field] != fingerprint(editable(bundle[action]['curves'][platform]['native_payload'])):
                raise ValueError('original_console_frozen_hash_changed')
    expected = {
        'PS': {'0': ps['target_hash'], '266': ps['propagation']['actual_hashes']['266']},
        'XBOX': {'0': xbox['before_hash'], '266': bundle['curve_primary_before_hashes']['XBOX']},
    }
    for platform, sites in expected.items():
        target = bundle['action' if platform == 'PS' else 'before_action']['curves'][platform]['native_payload']
        for site, digest in sites.items():
            actual = live(platform, int(site))
            if (fingerprint(editable(actual)) != digest or not curve_prices_match(actual, target)
                    or not curve_specs_match(actual, target)):
                raise ValueError('original_console_price_evidence_changed:'+platform+':'+site)
    return dict(operationId=ident, receiptSha256=key, observedHashes=expected, pricePosts=0)


def require_idle_coordinator(root):
    with closing(sqlite3.connect((root/'v3/control.sqlite3').as_uri()+'?mode=ro', uri=True)) as db:
        if db.execute("SELECT 1 FROM durable_jobs WHERE state='running' LIMIT 1").fetchone():
            raise ValueError('original_console_coordinator_busy')


def check_admission(fc, ident):
    """Caller holds both original release locks, the FC writer locks and the operation lock."""
    from fc_pricing_v3.order_close import ledger_operation_status
    from fc_shared_admin import SessionManager, read_private_config
    from coin_all_sync_job import read_row
    tick, root = fc.tick, fc.ROOT
    if fingerprint(ident) != OPERATION_KEY:
        raise ValueError('original_console_operation_changed')
    health = fc.api.health()
    if health.get('incomplete_executions') != 1 or health.get('queue_depth') != 0:
        raise ValueError('original_console_other_work_active')
    for name in ('queue','jobs','executions','all-coin-sync'):
        folder = root/name
        if not folder.is_dir() or folder.is_symlink():
            raise ValueError('original_console_evidence_directory_invalid')
    if (any((root/'queue').glob('*.json')) or tick.player_sync_gate() != 'ready'
            or any(tick.read_record(p).get('status') == 'running' for p in (root/'jobs').glob('*.json'))):
        raise ValueError('original_console_other_work_active')
    for p in (root/'executions').glob('*.json'):
        if p.is_symlink() or (p.stem != ident and not tick.resolved_execution(tick.read_record(p))):
            raise ValueError('original_console_other_execution_unresolved')
    for p in (root/'all-coin-sync').glob('*.json'):
        item = tick.read_record(p)
        if p.is_symlink() or item.get('execution_id') != p.stem:
            raise ValueError('original_console_all_evidence_invalid')
        if item.get('status') == 'confirmed':
            continue
        historical = tick.read_record(root/'executions'/p.name)
        if (item.get('status') != 'needs_reconcile'
                or any(s.get('status') not in ('pending','confirmed') for s in item.get('steps', []))
                or historical.get('execution_id') != p.stem or historical.get('sync_confirmed') is not True
                or historical.get('status') not in ('ORDER_ADMIN_CONFIRMED','PUBLIC_CONFIRMED')
                or not tick.resolved_execution(historical)
                or ledger_operation_status(p.stem, root=root, require_order_admin_close=True) != 'COMPLETED'):
            raise ValueError('original_console_other_all_unresolved')
    with closing(sqlite3.connect((root/'v3/control.sqlite3').as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        if db.execute("SELECT 1 FROM durable_jobs WHERE state='running' LIMIT 1").fetchone():
            raise ValueError('original_console_coordinator_busy')
        leases = set(db.execute('SELECT resource,operation_id FROM resource_leases'))
        row = db.execute('SELECT body FROM operations WHERE id=?',(ident,)).fetchone()
        if not row:
            raise ValueError('original_console_operation_missing')
        op = json.loads(row[0])
        owners = set(db.execute("SELECT resource,plan_id,revision,generation FROM plan_ownership "
                                "WHERE resource IN ('base:PS','base:XBOX')"))
        if owners != {(r, op['plan_id'], op['revision'], op['generation']) for r in RESOURCES}:
            raise ValueError('original_console_ownership_changed')
    manager = SessionManager(read_private_config())
    proof = evidence(op, tick.read_record(root/'executions'/(ident+'.json')), leases,
                     lambda platform, site: read_row(manager, platform, site))
    print(json.dumps({'original_console_release_admission': proof}), flush=True)
    return proof
