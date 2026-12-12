"""Validate a fresh template, reserve once, then invoke the existing coupon writer."""
import json
from pathlib import Path
import subprocess

from maintenance_ledger import CLAIMABLE
from maintenance_review import coupon_time, valid_email


CALL_TIMEOUT = 105
BRIDGE = Path(__file__).resolve().with_name('maintenance_coupon_bridge.cjs')


def invoke(action, **payload):
    result = subprocess.run(['node', str(BRIDGE)], input=json.dumps(dict(action=action, **payload)).encode(),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=CALL_TIMEOUT, check=True)
    value = json.loads(result.stdout)
    if not isinstance(value, dict):
        raise ValueError('maintenance_coupon_bridge_result')
    return value


class Bridge:
    def detail(self, coupon):
        return invoke('detail', coupon_id=coupon)

    def grant(self, coupon, email, batch):
        return invoke('grant', coupon_id=coupon, email=email, batch=batch)


def checked_template(template, coupon, at):
    exact = dict(id=str(coupon), site_id='266', game_id='1327', fetch_scene='4', status='1')
    if not isinstance(template, dict) or any(str(template.get(key)) != val for key, val in exact.items()):
        raise ValueError('maintenance_coupon_template_scope')
    mode = str(template.get('time_effect'))
    if mode == '1':
        if coupon_time(template.get('end_time')) <= at:
            raise ValueError('maintenance_coupon_template_expired')
    elif mode != '2' or not str(template.get('days', '')).isdecimal() or int(template['days']) < 1:
        raise ValueError('maintenance_coupon_template_validity')
    return template


class Dispatcher:
    def __init__(self, ledger, bridge, prepare_recheck, clock):
        self.ledger = ledger
        self.bridge = bridge
        self.prepare_recheck = prepare_recheck
        self.clock = clock

    def once(self, ident):
        row = self.ledger.entry(ident)
        if not row or row['state'] not in CLAIMABLE:
            return
        snapshot = row['rule_body']['template']
        coupon = snapshot['id']
        recheck = self.prepare_recheck(row, self.clock())
        template = self.bridge.detail(coupon)

        def validate(fresh, at):
            try:
                if checked_template(template, coupon, at) != snapshot:
                    return 'template_changed'
            except ValueError:
                return 'template_changed'
            if not valid_email(fresh['email']):
                return 'recipient_changed'
            return None

        claimed = self.ledger.claim(ident, self.clock, recheck, validate=validate)
        if claimed is None:
            return
        self.submit(claimed)

    def submit(self, claimed):
        coupon = claimed['rule_body']['template']['id']
        # The local reservation and original batch must be durable before this call.
        try:
            receipt = self.bridge.grant(coupon, claimed['email'].lower(), claimed['batch'])
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            receipt = dict(state='unknown', error_code=type(error).__name__)
        actor = claimed['rule_body'].get('manual_actor', 'system-maintenance-dispatch')
        self.ledger.result(claimed['id'], 'dispatching', receipt, self.clock(), actor)
