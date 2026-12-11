"""Read original pricing receipts; never collect prices, log in or replay writes."""
from datetime import datetime, timedelta, timezone
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import uuid

STATE = Path('/var/lib/fs-pricing-alerts')
PROFILE = Path('/var/lib/fs-hermes-fc/profile/ops-watchdog')
DB = Path('/opt/d4follow/data/iggm_follow.db')
CACHE_RECOVERY = Path('/var/lib/fs-order-session/rpg-cache-recovery-20261023.json')
RPG_PHASES = Path('/opt/d4follow/_p2pah_srv/_jobs')
CLOSED_ES_ERROR = 'fc_pricing_closed_es_error:'


def read(path, default=None):
    try:
        if path.is_symlink() or path.stat().st_size > 4*1024*1024:
            raise ValueError('bounded_regular_receipt_required')
        return json.loads(path.read_text('utf-8'))
    except FileNotFoundError:
        return default


def confirmed_no_write(row, result):
    """Only same-ID completed item receipts prove cache is unnecessary, never verified."""
    jid = row['id']
    phase = row.get('execution_phase')
    jobs = result.get('jobs')
    return (row.get('kind') == 'write' and row['status'] == 'done'
            and result.get('write_state') == 'confirmed'
            and result.get('operation_id') == jid and result.get('original_job_id') == jid
            and isinstance(phase, dict) and phase.get('job_id') == jid and phase.get('finished') is True
            and type(phase.get('write_attempts')) is int and phase['write_attempts'] == 0
            and all(type(result.get(k)) is int and result[k] == 0 for k in ('write_attempts', 'ok', 'fail'))
            and result.get('mismatch') == []
            and result.get('clearcache_ok') is None
            and isinstance(jobs, list) and bool(jobs)
            and all(isinstance(job, dict) and isinstance(job.get('ids'), list) and bool(job['ids']) for job in jobs)
            and result.get('noop', True) is True
            and result.get('clearcache_required', False) is False)


def classify_jobs(rows, baseline, retained):
    """An unrelated successful collection cannot acknowledge a price write."""
    unresolved = dict(retained)
    legacy = []
    for row in rows:
        jid = row['id']
        if not re.fullmatch(r'J[0-9]{14}(?:-[0-9]+)?', jid):
            raise ValueError('original_job_id_required')
        result = json.loads(row['result_json'] or '{}')
        if not isinstance(result, dict):
            raise ValueError('job_result_shape')
        state = result.get('write_state')
        reason = None
        if state in ('unknown', 'partial'):
            reason = state
        elif confirmed_no_write(row, result):
            if unresolved.get(jid) in ('cache_failed', 'cache_unconfirmed'):
                unresolved.pop(jid)
            continue
        elif jid in baseline and not state:
            if row['status'] == 'failed' or (result.get('clearcache_wanted') is True and result.get('clearcache_ok') is not True):
                legacy.append(jid)
                if unresolved.get(jid) in ('cache_failed', 'cache_unconfirmed'):
                    unresolved.pop(jid)
                continue
        elif jid not in baseline and result.get('clearcache_wanted') is True and result.get('clearcache_ok') is not True:
            reason = 'cache_failed' if result.get('clearcache_ok') is False else 'cache_unconfirmed'
        elif row['status'] == 'failed':
            reason = 'write_failed' if state else 'execution_unclassified'
        elif result.get('fail') or result.get('mismatch'):
            reason = 'row_verification_failed'
        elif row['status'] == 'done' and state == 'confirmed':
            if result.get('operation_id') != jid or result.get('original_job_id') != jid:
                reason = 'receipt_identity_mismatch'
            elif not result.get('clearcache_wanted') or result.get('clearcache_ok') is True:
                unresolved.pop(jid, None)
        if reason:
            unresolved[jid] = reason
    return unresolved, legacy


def rpg_rows(db=DB, phases=RPG_PHASES):
    # Production RPG receipts moved to 183. Preserve local arguments for offline tests.
    if db == DB and phases == RPG_PHASES:
        raw = subprocess.check_output([
            '/usr/bin/ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
            '-o', 'ConnectTimeout=8', '-o', 'UserKnownHostsFile=/opt/rpg-migration-20261102/known_hosts',
            '-i', '/opt/rpg-migration-20261102/transfer_key', 'root@172.18.108.183',
            '/opt/d4follow/venv/bin/python /opt/rpg-migration-20261102/export_rpg_rows.py'
        ], timeout=20)
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) > 2000:
            raise ValueError('remote_rpg_receipt_coverage_invalid')
        return rows
    return _local_rpg_rows(db, phases)

def _local_rpg_rows(db=DB, phases=RPG_PHASES):
    with closing(sqlite3.connect('file:'+str(db)+'?mode=ro', uri=True, timeout=2)) as conn:
        conn.execute('PRAGMA query_only=ON')
        conn.row_factory = sqlite3.Row
        rows = conn.execute('SELECT id,kind,status,result_json FROM local_job ORDER BY id DESC LIMIT 2001').fetchall()
    if len(rows) > 2000:
        raise ValueError('job_scan_coverage_limit')
    output = [dict(row) for row in rows]
    for row in output:
        if not re.fullmatch(r'J[0-9]{14}(?:-[0-9]+)?', row['id']):
            raise ValueError('original_job_id_required')
        if row['kind'] == 'write':
            row['execution_phase'] = read(phases/(row['id']+'.execution.json'))
    return output


def reconcile_cache(unresolved, receipt):
    response = receipt.get('response') or {}
    jid = receipt.get('original_job_id')
    if (receipt.get('status') == 'verified' and receipt.get('price_requests') == 0
            and receipt.get('original_clearcache_ok') is False
            and type(receipt.get('original_backend_writes')) is int
            and receipt['original_backend_writes'] >= 0
            and response.get('http') == 200 and response.get('code') == 1
            and response.get('confirmed') is True
            and unresolved.get(jid) in ('cache_failed', 'cache_unconfirmed')):
        unresolved.pop(jid)
    return unresolved


def browser_memory(container='fc27-cloud-browser'):
    template = ('{"id":{{json .Id}},"restart_count":{{.RestartCount}},'
                '"started_at":{{json .State.StartedAt}},"running":{{.State.Running}},'
                '"oom_killed":{{.State.OOMKilled}},"limit":{{.HostConfig.Memory}}}')
    value = json.loads(subprocess.check_output(
        ['docker','inspect','--format',template,container], text=True, timeout=5))
    cid = value['id']
    if not re.fullmatch('[a-f0-9]{64}', cid):
        raise ValueError('container_identity')
    root = Path('/sys/fs/cgroup/memory/docker')/cid
    stat = dict(line.split() for line in (root/'memory.stat').read_text().splitlines())
    value.update(usage_bytes=int((root/'memory.usage_in_bytes').read_text()),
                 rss_bytes=int(stat['total_rss']), cache_bytes=int(stat['total_cache']))
    return value


def restart_acceptance_verified(lifecycle, memory, now):
    """A prior startup's readback cannot acknowledge a later restart event."""
    try:
        event_id = lifecycle.get('event_id')
        if str(uuid.UUID(event_id)) != event_id or lifecycle.get('action') != 'restart':
            return False
        if lifecycle.get('state') not in ('verified', 'verified_after_unknown', 'verified_after_readonly_reconciliation'):
            return False
        if memory.get('running') is not True:
            return False
        at = lifecycle['at']
        if type(at) not in (int, float):
            return False
        def parse_time(value):
            # Docker emits nanoseconds; the deployed Python ISO parser accepts microseconds.
            value = re.sub(r'(\d{2}:\d{2}:\d{2}\.\d{6})\d+(?=Z|[+-]\d{2}:\d{2}$)', r'\1', value)
            return datetime.fromisoformat(value.replace('Z', '+00:00'))

        started = parse_time(memory['started_at'])
        lower = max(datetime.fromtimestamp(at, timezone.utc), started)

        def current_time(value):
            checked = parse_time(value)
            return checked.utcoffset() is not None and lower <= checked <= now

        release = lifecycle.get('idle_release') or {}
        if (release.get('event_id') == event_id and release.get('container_id') == memory['id']
                and release.get('started_at') == memory['started_at']
                and current_time(lifecycle.get('idle_release_verified_at', ''))):
            return True
        container = lifecycle.get('reconciled_container', {})
        if (container.get('id') != memory['id'] or container.get('started_at') != memory['started_at']
                or container.get('running') is not True):
            return False
        sha = lifecycle.get('startup_source_sha256', '')
        if not re.fullmatch('[a-f0-9]{64}', sha):
            return False
        readback = lifecycle.get('readback') or {}
        cookies = lifecycle.get('after_cookies') or {}
        startup_readback = (readback.get('startup_sha256') == sha and readback.get('owned_idle') is True
                            and type(readback.get('global_workers')) is int and readback['global_workers'] == 0)
        startup_cookies = (cookies.get('logged_in') is True
                           and type(cookies.get('lootbar_blob_workers')) is int and cookies['lootbar_blob_workers'] == 0
                           and type(cookies.get('cookie_count')) is int and cookies['cookie_count'] > 0)
        return ((startup_readback and current_time(lifecycle.get('reconciled_at', '')))
                or (startup_cookies and current_time(lifecycle.get('verified_at', ''))))
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return False


def collect(now, previous, baseline, raw, rows, memory, cache_receipt=None, lifecycle=None, extra_issues=()):
    issues = []
    legacy_codes = set(previous.get('legacy_issue_codes', []))
    for issue in raw.get('issues', []):
        if issue.get('level') != 'critical':
            continue
        code = issue['code']
        legacy_codes.add(code)
        prefix = 'rpg_pricing_' if code.startswith(('rpg_', 'd4_', 'poe2_', 'aion2_')) else 'fc_pricing_'
        issues.append(prefix+code)
    for code in extra_issues:
        if not code.startswith('coin_') and code != 'business_write_unresolved':
            raise ValueError('pricing_extra_code_required')
        legacy_codes.add(code)
        issues.append('fc_pricing_'+code)
    if raw.get('status') == 'unverified':
        issues.append('pricing_monitor_fc_probe_unverified')
    for operation in raw.get('unknown_operations') or []:
        import uuid
        if str(uuid.UUID(operation['operation_id'])) != operation['operation_id']:
            raise ValueError('original_operation_id_required')
        issues.append('fc_pricing_unresolved:'+operation['operation_id'])
    unresolved, legacy = classify_jobs(rows, baseline, previous.get('rpg_unresolved', {}))
    reconcile_cache(unresolved, cache_receipt or {})
    receipt_details = {}
    for row in rows:
        if row['id'] in unresolved:
            result = json.loads(row['result_json'] or '{}')
            receipt_details[row['id']] = {key: result.get(key) for key in ('write_state', 'write_attempts')}
            receipt_details[row['id']]['status'] = row['status']
    issues += ['rpg_pricing_'+reason+':'+jid for jid,reason in sorted(unresolved.items())]
    if not memory['running']:
        issues.append('fc_pricing_browser_stopped')
    if memory['usage_bytes'] >= 1536*1024*1024:
        issues.append('fc_pricing_browser_memory_high')
    lifecycle = lifecycle or {}
    if lifecycle.get('transport_failed_at') is not None:
        issues.append('fc_pricing_actual_browser_connection_failed')
    if lifecycle.get('state') == 'unknown':
        issues.append('fc_pricing_browser_recovery_unknown:'+str(lifecycle.get('event_id')))
    planned_verified = restart_acceptance_verified(lifecycle, memory, now)
    old_memory = previous.get('memory', {})
    restart = old_memory and (memory['restart_count'] > old_memory.get('restart_count', 0)
                             or memory['started_at'] != old_memory.get('started_at'))
    # A restart is an event even when the browser is healthy again at observation time.
    recovery_event = previous.get('browser_restart_event')
    if restart:
        recovery_event = {'started_at':memory['started_at'], 'restart_count':memory['restart_count'],
                          'oom_killed':memory['oom_killed'], 'observed_at':now.isoformat()}
    if recovery_event:
        recovery_event = dict(recovery_event, planned_startup_acceptance_verified=bool(
            planned_verified and recovery_event['started_at'] == memory['started_at']))
    if recovery_event and not recovery_event.get('planned_startup_acceptance_verified') and (now-datetime.fromisoformat(recovery_event['observed_at'])).total_seconds() < 600:
        issues.append('fc_pricing_browser_restarted:'+recovery_event['started_at'])
    return dict(exported_at=now.isoformat(), issues=sorted(set(issues)),
                legacy_issue_codes=sorted(legacy_codes),
                rpg_unresolved=unresolved, rpg_receipt_details=receipt_details, legacy_unclassified=legacy,
                memory=memory, browser_restart_event=recovery_event,
                fc_job=raw.get('coin', {}).get('job', {}),
                source_scope='original_jobs_and_receipts_only')


def owner_price_review(root=Path('/var/lib/fc27-cloud')):
    paths=list((root/'quotes').glob('*.json'))
    if not paths:return [],{}
    value=json.loads(max(paths,key=lambda p:p.stat().st_mtime).read_text('utf-8'))
    if value.get('result',{}).get('decision_receipt',{}).get('position_policy_version')!='fc-owner-position-20261026-v1':return [],{}
    codes=[];details={}
    for row in value['result']['rows']:
        platform=row['platform'];review=row.get('margin_review') or {};details[platform]=review
        if review.get('level') in ('warning','urgent'):codes.append('coin_margin_review_'+review['level']+'_'+platform)
        if row.get('auto_blocked_reason') in ('pricing_position_floor_conflict','pricing_position_peer_missing'):
            codes.append('coin_'+row['auto_blocked_reason']+'_'+platform)
    return codes,dict(run_id=value['run_id'],quote_created_at=value['created_at'],basis='current_100k_estimate_not_actual_cohort_profit',platforms=details)


def closed_es_incidents(now, previous, missing_days, receipt_reason, *, waiting=False):
    day = now.astimezone(timezone(timedelta(hours=8)))
    yesterday = (day.date() - timedelta(days=1)).isoformat()
    by_day = {item['day']: item['code'] for item in previous.get('closed_es_incidents', [])}
    missing = {old for old in by_day if missing_days(old, old)}
    if waiting:
        missing.update(missing_days((day.date() - timedelta(days=3)).isoformat(), yesterday))
    elif day.hour >= 1:
        missing.update(missing_days(yesterday, yesterday))
    pending = []
    for missing_day in sorted(missing):
        reason = receipt_reason(missing_day)
        if not isinstance(reason, str) or not re.fullmatch(r'(?:es_|existing_auth_)[a-z_]{1,90}', reason):
            reason = 'shared_es_yesterday_archive_pending'
        # Keep the incident identity once observed, including while a retry changes its receipt.
        code = by_day.get(missing_day) or f'{CLOSED_ES_ERROR}{missing_day}:{reason}'
        pending.append(dict(day=missing_day, level='error', reason=reason, code=code))
    return pending


def waiting_for_shared_es(now, root=Path('/var/lib/fc27-cloud')):
    if not read(root/'config/v3-control.json', {}).get('enabled'):
        return False
    policy = read(root/'config/automation.json', {})
    if not policy.get('system_enabled') or policy.get('mode') != 'auto':
        return False
    from fc_pricing_v3.ledger import fully_owned_plans

    with closing(sqlite3.connect('file:'+str(root/'v3/control.sqlite3')+'?mode=ro', uri=True, timeout=2)) as db:
        db.execute('PRAGMA query_only=ON')
        plans = [p for p in fully_owned_plans(db) if p['state']=='ACTIVE' and p.get('write_protocol')=='fc27_curve_v6']
        active = {(p['plan_id'], p['revision']) for p in plans}
        row = db.execute("SELECT body FROM metadata WHERE id='weekly-ladder-es'").fetchone()
        if row:
            weekly = json.loads(row[0])
            if (weekly.get('status') == 'waiting_for_yesterday_es'
                    and weekly.get('local_date') == now.astimezone(timezone(timedelta(hours=8))).date().isoformat()
                    and (weekly.get('plan_id'), weekly.get('revision')) in active):
                return True
        for (raw,) in db.execute("SELECT body FROM durable_jobs WHERE kind='cycle' AND state IN ('queued','running')"):
            body = json.loads(raw)
            if (body.get('plan_id'), body.get('revision')) in active and body.get('deferred_reason')=='waiting_for_yesterday_es':
                return True
    return False


def main():
    import fcntl
    sys.path.insert(0, '/opt/fc-ops-readonly-monitor')
    from collector import atomic, probe
    sys.path.insert(0, '/opt/fs-hermes-ops')
    from common import assess
    sys.path.append('/opt/fs-hermes-fc')
    STATE.mkdir(mode=0o700, exist_ok=True)
    with (STATE/'lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        now = datetime.now(timezone.utc)
        previous = read(STATE/'latest.json', {})
        baseline = read(STATE/'legacy-baseline.json')
        if baseline is None:
            raise ValueError('reviewed_legacy_baseline_required')
        try:
            raw = probe()
            raw_codes = {item['code'] for item in raw.get('issues', [])}
            extras = [code for code in assess(raw, now) if code not in raw_codes
                      and (code.startswith('coin_') or code == 'business_write_unresolved')]
            review_codes,review_details=owner_price_review()
            extras+=review_codes
            value = collect(now, previous, baseline['job_ids'], raw, rpg_rows(), browser_memory(), read(CACHE_RECOVERY, {}),
                            read(Path('/var/lib/fc27-cloud/state/browser-lifecycle.json'), {}), extras)
            value['owner_price_review']=review_details
        except Exception as error:
            value = dict(previous, exported_at=now.isoformat(),
                         issues=sorted(set(previous.get('issues', []) + ['pricing_monitor_read_failed:'+type(error).__name__])))
        try:
            waiting = waiting_for_shared_es(now)
            value['closed_es_wait_verified'] = True
        except (OSError, ValueError, TypeError, KeyError, ImportError, sqlite3.Error):
            waiting = False
            value['closed_es_wait_verified'] = False
        try:
            from shared_es_facts import fc_pricing_missing_days
            from user_customer_types import closed_period_receipt_reason
            es_incidents = closed_es_incidents(now, previous, fc_pricing_missing_days,
                                               closed_period_receipt_reason, waiting=waiting)
        except (OSError, ValueError, TypeError, KeyError, ImportError, sqlite3.Error):
            es_incidents = previous.get('closed_es_incidents', [])
            value['issues'].append('pricing_monitor_read_failed:closed_es')
        value['closed_es_incidents'] = es_incidents
        value['issues'] = sorted({code for code in value['issues'] if not code.startswith(CLOSED_ES_ERROR)}
                                 | {item['code'] for item in es_incidents})
        atomic(STATE/'latest.json', value)
        # Original IDs and per-minute samples retain both healthy and failed natural cycles.
        sample = now.strftime('%Y%m%dT%H%M')
        atomic(STATE/'samples'/(sample+'.json'), value)
        for old in sorted((STATE/'samples').glob('*.json'))[:-20160]:
            old.unlink()
        atomic(PROFILE/'pricing-snapshot.json', value)
        result = subprocess.run(['docker','exec','-u','0','fs-hermes-desktop','/opt/hermes/.venv/bin/python','-B',
                                 '/profile/scripts/fs-ops-watchdog/watch.py','pricing-check'],
                                capture_output=True, text=True, timeout=35)
        atomic(STATE/'last-delivery.json', {'checked_at':now.isoformat(), 'exit_code':result.returncode,
                                          'result':result.stdout[-1200:], 'stderr_type':bool(result.stderr)})
        if result.returncode:
            raise RuntimeError('original_notification_needs_reconciliation')


if __name__ == '__main__':
    main()
