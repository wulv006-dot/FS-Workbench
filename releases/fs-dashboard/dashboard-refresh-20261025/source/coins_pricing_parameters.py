"""Administrator view of the existing FC27 plan. No pricing runtime imports or jobs."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3

DATABASE = Path('/var/lib/fc27-cloud/v3/control.sqlite3')
SWITCHES = Path('/etc/fc27-cloud/v6-price-perception.json')
PLATFORMS = ('PS', 'XBOX', 'PC')
BEIJING = timezone(timedelta(hours=8))
# curve_strategy_v6.DEFAULT_PROMOTION_MAX_ABSORB when the optional override is absent.
DEFAULT_MAX_ABSORB = '0.045'


class PricingSourceError(ValueError):
    """A safe error code for a missing or inconsistent source."""


def current_plan(db, now):
    owners = {r: (ident, revision, generation) for r, ident, revision, generation in
              db.execute('SELECT resource, plan_id, revision, generation FROM plan_ownership')}
    owner = owners.get('base:PS')
    if not owner or any(owners.get('base:' + p) != owner for p in PLATFORMS):
        raise PricingSourceError('three_platform_owner_unavailable')
    row = db.execute('SELECT body FROM pricing_plans WHERE id=?', (owner[0],)).fetchone()
    if not row:
        raise PricingSourceError('owned_plan_missing')
    plan = json.loads(row[0])
    generation = metadata(db, 'generation').get('id')
    if not isinstance(generation, str) or not generation:
        raise PricingSourceError('pricing_generation_unavailable')
    if plan['generation'] != generation:
        raise PricingSourceError('pricing_generation_retired')
    if datetime.fromisoformat(plan['starts_at']) > now:
        raise PricingSourceError('pricing_plan_not_started')
    if plan['ends_at'] is not None and datetime.fromisoformat(plan['ends_at']) <= now:
        raise PricingSourceError('pricing_plan_expired')
    resources = set(plan['resources'])
    if ((plan['plan_id'], plan['revision'], plan['generation']) != owner or
            plan['state'] != 'ACTIVE' or plan['write_protocol'] != 'fc27_curve_v6' or
            plan['smart_strategy_version'] != 'market-anchor-v1' or
            not {'base:' + p for p in PLATFORMS} <= resources or
            any(owners.get(resource) != owner for resource in resources)):
        raise PricingSourceError('owned_plan_inconsistent')
    return plan


def metadata(db, key):
    row = db.execute('SELECT body FROM metadata WHERE id=?', (key,)).fetchone()
    if row is None:
        return {}
    value = json.loads(row[0])
    if not isinstance(value, dict):
        raise ValueError('invalid_metadata')
    return value


def platform_terms(plan):
    params = plan['parameters']
    band = params['margin_band']
    guard = band.get('promotion_guard')
    if guard is not None:
        guard = dict(start_day=guard['start_day'], last_redeem_day=guard['last_redeem_day'],
                     max_absorb=guard.get('max_absorb', DEFAULT_MAX_ABSORB))
    result = {}
    for platform in PLATFORMS:
        terms = params['market_anchor'][platform]
        segments = {size: {k: terms[size][k] for k in ('p', 'u', 'p_low')} for size in ('small', 'large')}
        result[platform] = dict(segments, t=band[platform]['target'],
                                schedule_hours=band['schedule_hours'], promotion_guard=guard)
    return result


def weekly_ladder(db, plan, now, receipt):
    control = metadata(db, 'weekly-ladder-control:' + plan['plan_id'])
    automatic = control['automatic'] if control else False  # weekly_ladder.state before first assessment
    if type(automatic) is not bool:
        raise ValueError('invalid_ladder_control')
    local = now.astimezone(BEIJING)
    monday = (local - timedelta(days=local.weekday())).replace(hour=0, minute=15, second=0, microsecond=0)
    assessed, latest, last_time = set(), [], None
    revised_at = receipt.get('revised_at') or plan.get('revised_at')
    for raw, in db.execute('SELECT body FROM ladder_proposals'):
        action = json.loads(raw)
        if action['plan_id'] != plan['plan_id']:
            continue
        status = action['status']
        stamp = action[{'PROPOSED':'created_at', 'CONFIRMED':'confirmed_at',
                        'REJECTED':'rejected_at', 'EXPIRED':'expired_at'}[status]]
        at = datetime.fromisoformat(stamp)
        if at.utcoffset() is None:
            raise ValueError('invalid_ladder_timestamp')
        if (status == 'CONFIRMED' and receipt.get('snapshot_id') == action['proposal_id']
                and action['confirmed_revision'] == plan['revision']):
            revised_at = stamp
        if action['week_start'] == monday.date().isoformat():
            assessed.add(action['platform'])
        if last_time is None or at > last_time:
            latest, last_time = [], at
        if at == last_time:
            latest.append({k: action[k] for k in ('platform','status','rule','proposal_id')} | {'at':stamp})
    if local.weekday() != 0 or assessed == set(PLATFORMS):
        slot = monday + timedelta(days=7)
    else:
        slot = local.replace(minute=15, second=0, microsecond=0)
        if slot < local:
            slot += timedelta(hours=1)
        if slot.weekday() != 0:
            slot = monday + timedelta(days=7)
    return dict(automatic=automatic, next_evaluation_at=slot.isoformat(),
                next_evaluation_basis='scheduled_natural_slot_after_completion_and_es_ready',
                last_action=sorted(latest, key=lambda item: item['platform'])), revised_at


def price_perception(path):
    with path.open('rb') as handle:
        modes = json.load(handle)
        mtime = datetime.fromtimestamp(os.fstat(handle.fileno()).st_mtime, timezone.utc).isoformat()
    if not isinstance(modes, dict) or any(v not in ('off', 'shadow', 'live') for v in modes.values()):
        raise ValueError('invalid_switch_modes')
    return dict(platforms={p:modes.get(p, 'unknown') for p in PLATFORMS}, mtime=mtime)


def read_plan(database, now):
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=0)) as db:
        db.execute('BEGIN')  # One deferred read snapshot for ownership, receipt and ladder.
        plan = current_plan(db, now)
        ident, revision = plan['plan_id'], plan['revision']
        receipt = metadata(db, f'curve-strategy-revision:{ident}:{revision - 1}')
        if receipt and (receipt['after']['plan_id'], receipt['after']['revision']) != (ident, revision):
            raise PricingSourceError('revision_receipt_mismatch')
        ladder, revised_at = weekly_ladder(db, plan, now, receipt)
        platforms = platform_terms(plan)
    return dict(plan_id=ident, revision=revision, revised_at=revised_at,
                revised_by=receipt.get('actor') or plan.get('revised_by'),
                platforms=platforms, weekly_ladder=ladder)


def get(params, actor, authorizer, *, database=DATABASE, switches=SWITCHES, now=None):
    if authorizer(actor) is not True:
        return 403, {'error':'admin_required'}
    if params != {'mode':['coins-pricing-parameters']}:
        return 422, {'error':'invalid_pricing_parameters_request'}
    now = now or datetime.now(timezone.utc)
    try:
        result = read_plan(database, now)
    except sqlite3.Error:
        return 503, {'error':'pricing_database_unavailable'}
    except PricingSourceError as exc:
        return 503, {'error':str(exc)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return 503, {'error':'pricing_source_invalid'}
    try:
        modes = price_perception(switches)
    except FileNotFoundError:
        modes = dict(platforms=dict.fromkeys(PLATFORMS, 'unknown'), mtime=None)
    except OSError:
        return 503, {'error':'pricing_switch_unreadable'}
    except (ValueError, TypeError):
        return 503, {'error':'pricing_switch_invalid'}
    return 200, dict(result, price_perception=modes, read_at=now.isoformat())
