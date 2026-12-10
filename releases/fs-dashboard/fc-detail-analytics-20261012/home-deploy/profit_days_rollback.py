"""Check the existing Shipping access state before replacing the protected Range reader."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen


@contextmanager
def access_window(root, runtime):
    import fcntl
    sys.path.insert(0, str(runtime))
    try:
        from fs_cleanup import cache_guard, checked_path
        base = root/'var/lib/fs-business-ranges'
        with checked_path(base/'fc-home/worker.lock').open('rb') as worker:
            fcntl.flock(worker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with cache_guard(base/'profit-days', blocking=False):
                yield base
    finally:
        sys.path.remove(str(runtime))


def verified_access(base, runtime):
    from home_closed_store import source_receipts
    from home_snapshot import signature

    db = base/'fc-home/published.sqlite3'
    saved = base/'fc-home/closed/source-receipts.json'
    if db.is_symlink() or not db.is_file() or saved.is_symlink():
        raise ValueError('legacy_rollback_source_unverified')
    if saved.exists() and not isinstance(json.loads(saved.read_bytes())['sources'], dict):
        raise ValueError('legacy_rollback_source_unverified')
    revision = signature(json.loads((runtime/'fc_detail_config.json').read_bytes()))
    receipts = source_receipts(base, revision)[2]['sources']
    for source in ('main','goal'):
        witness = receipts.get(source, {})
        if witness.get('denied'):
            raise ValueError('legacy_rollback_source_withdrawn: '+source)
        if not witness.get('at') or not witness.get('end') or witness.get('denied', False) is not None:
            raise ValueError('legacy_rollback_source_unverified: '+source)
    # A missing or unreadable directory is not evidence of zero disputed days.
    for path in (base/'profit-days').iterdir():
        if path.suffix == '.json':
            if path.is_symlink() or not path.is_file():
                raise ValueError('legacy_rollback_unverified_day')
            data = json.loads(path.read_bytes())
            if data['status'] == 'conflicting_shipping_observation':
                raise ValueError('legacy_rollback_day_in_review: '+data['profileKey']+' '+data['date'])
            if data['status'] not in ('available','not_provided'):
                raise ValueError('legacy_rollback_unverified_day')
    return dict(revision=revision, main=receipts['main'], goal=receipts['goal'], reviewDays=0)


def range_pid():
    value = subprocess.check_output(['systemctl','show','-p','MainPID','fs-business-range.service'],
                                    text=True, timeout=10)
    pid = int(value.strip().partition('MainPID=')[2])
    if pid <= 1:
        raise RuntimeError('range_process_unverified')
    return pid


def restart_range(previous_pid):
    subprocess.run(['systemctl','daemon-reload'], check=True, timeout=30)
    subprocess.run(['systemctl','restart','fs-business-range.service'], check=True, timeout=120)
    for _ in range(30):
        try:
            with urlopen('http://127.0.0.1:8931/health', timeout=1) as response:
                health = json.load(response)
            pid = range_pid()
            if pid != previous_pid and health.get('service') == 'fs-business-range' and health.get('ok') is True:
                return pid
        except (URLError, TimeoutError):
            pass
        time.sleep(.2)
    raise RuntimeError('restarted_range_unverified')


def install_guard(pub, runtime_path, reader):
    restore = pub.rollback_journal

    def guarded(backup, journal, root):
        pub.rollback_credentials(backup, journal, journal['approvedManifestSha256'])
        reader_row = next(row for row in journal['files'] if row['candidate'] == reader)
        if not reader_row.get('intent'):
            return restore(backup, journal, root)
        runtime = root/runtime_path.strip('/')
        receipt = {}
        try:
            with access_window(root, runtime) as base:
                receipt['before'] = verified_access(base, runtime)
                receipt['beforePid'] = range_pid()
                receipt['beforeReaderSha'] = pub.digest(runtime/reader)
                prior = deepcopy(journal)
                installed = []
                for row in journal['files']:
                    path = pub.rooted(root, row['target'])
                    if row.get('intent') and pub.digest(path) == row['sha256']:
                        data = path.read_bytes()
                        if hashlib.sha256(data).hexdigest() != row['sha256']:
                            raise ValueError('rollback_candidate_changed: '+row['target'])
                        installed.append((row, data, path.stat().st_mode & 0o777))
                starting_legacy = False
                try:
                    restore(backup, journal, root)
                    starting_legacy = True
                    receipt['afterPid'] = restart_range(receipt['beforePid'])
                    receipt['afterReaderSha'] = pub.digest(runtime/reader)
                    if receipt['afterReaderSha'] != reader_row['beforeSha256']:
                        raise ValueError('legacy_rollback_reader_unverified')
                    receipt['after'] = verified_access(base, runtime)
                    if receipt['before'] != receipt['after']:
                        raise ValueError('legacy_rollback_access_changed')
                except Exception:
                    # Undo only replacements made by this attempt, including partial journal restores.
                    pending = []
                    for row, data, mode in installed:
                        path = pub.rooted(root, row['target'])
                        observed = pub.digest(path)
                        if observed == row['sha256']:
                            continue
                        if observed != row['beforeSha256']:
                            receipt['recovery'] = 'target_drift'
                            raise ValueError('rollback_recovery_target_drift: '+row['target'])
                        pending.append((path, data, mode))
                    for path, data, mode in pending:
                        pub.atomic(path, data, mode)
                    journal.clear()
                    journal.update(prior)
                    pub.journal_write(backup, journal)
                    if pending or starting_legacy:
                        receipt['recovery'] = 'restart_unverified'
                        receipt['recoveryPid'] = restart_range(None)
                        receipt['recovery'] = 'protected_runtime_restored'
                    raise
        except Exception as exc:
            receipt.update(status='blocked', reason=str(exc))
            raise
        else:
            receipt['status'] = 'allowed'
        finally:
            journal['profitHistoryRollback'] = receipt
            pub.journal_write(backup, journal)

    pub.rollback_journal = guarded
