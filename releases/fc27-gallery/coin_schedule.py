"""Read the existing FC V6 ledger before queuing Gallery's hourly task."""
from contextlib import closing
from datetime import timedelta, timezone
import json
import sqlite3
from pathlib import Path


COIN_LEDGER = Path('/var/lib/fc27-cloud/v3/control.sqlite3')


def ready_coin_slot(at, last_slot, ledger=COIN_LEDGER):
    slot = at.astimezone(timezone.utc).replace(minute=15, second=0, microsecond=0)
    if at < slot + timedelta(minutes=5) or last_slot == slot.isoformat():
        return None
    prefix_seconds = str(int(slot.timestamp()))
    try:
        with closing(sqlite3.connect(ledger.as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
            active = []
            for plan_id, body in db.execute('SELECT id,body FROM pricing_plans'):
                plan = json.loads(body)
                if plan.get('state') == 'ACTIVE' and plan.get('write_protocol') == 'fc27_curve_v6':
                    active.append((plan_id, plan['revision']))
            if len(active) != 1:
                return None
            plan_id, revision = active[0]
            prefix = f'cycle:{plan_id}:{prefix_seconds}:r'
            for job_id, state, raw in db.execute(
                "SELECT id,state,body FROM durable_jobs WHERE kind='cycle' AND id>=? AND id<?",
                (prefix, prefix[:-1] + 's'),
            ):
                job = json.loads(raw)
                if (job_id[len(prefix):].isdigit() and state == 'done' and job.get('plan_id') == plan_id
                        and not job.get('manual_requested') and job.get('revision') == revision
                        and job.get('scheduled_at') == slot.isoformat()
                        and job.get('result', {}).get('status') in ('confirmed', 'NO_PRICE_CHANGE')):
                    return slot.isoformat()
    except (sqlite3.Error, TypeError, ValueError, KeyError):
        return None
    return None
