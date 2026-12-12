"""Exercise the stage-maintenance entry points with offline source adapters."""
from contextlib import closing, contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
from html import unescape
import json
import io
import logging
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import tracemalloc
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(ROOT / 'source'),
    str(ROOT.parent / 'customer-segments-20261124' / 'source'),
    str(ROOT.parent / 'user-analytics-20261022' / 'source'),
    str(ROOT.parent / 'dashboard-refresh-20261025' / 'source'),
]
from customer_segments import ConfigCommitUnknown, load_config, write_config
from customer_tracking import Store
from maintenance_sources import AdminFacts, Coverage, Facts, UserProjection
from maintenance_service import Maintenance
from tracking_controller import TrackingController
from user_contract import digest as publication_digest
from user_weekly import CONTRACT as PUBLICATION_CONTRACT, META as PUBLICATION_META
from vip_maintenance import PREFERRED, UK_US, VipMaintenance, record_event
from test_vip_maintenance import FakeSource, buyer, payment


SH = timezone(timedelta(hours=8))
INIT = datetime(2026, 10, 14, 8, tzinfo=SH)
TEMPLATE = dict(id=123, site_id=266, game_id=1327, fetch_scene=4, status=1, time_effect=2, days=7)


def order(ident='a', customer='customer-A', uid=100, address='buyer@example.net', valid=True):
    return dict(customer_id=customer, order_key='admin:266:' + ident, order_no=ident,
                paid_at='2026-10-01T12:00:00+08:00', gid='1327', valid=valid,
                amount_usd='500', pay_status='1', uid=uid, email=address, new_customer_flag='new')


class Source:
    def __init__(self):
        self.current = INIT.replace(hour=0)
        self.revision = '1'
        self.orders = [order()]
        self.identities = {}

    def token(self):
        return 'publication', self.revision

    def coupon_orders(self, numbers, token):
        assert self.token() == token
        return [row for row in self.orders if row['order_no'] in numbers]

    def read(self, now, latest=False):
        receipt = dict(publication_id='publication', cutoff=self.current.isoformat())
        return Facts(receipt, list(self.orders), [
            dict(site='266', state='complete', start='2026-10-01T00:00:00+08:00', end=self.current.isoformat())
        ], self.token(), identities=self.identities)


class Admin:
    def __init__(self):
        self.coupons = []
        self.issues = []

    def logs(self, start, stop):
        return []

    def contact_orders(self, filters, limit):
        return []

    def reminder_countries(self, orders):
        return {}

    def exceptions(self, orders):
        return list(self.issues)

    def grants(self, uid):
        result = self.coupons.pop(0) if len(self.coupons) > 1 else self.coupons[0] if self.coupons else []
        if isinstance(result, Exception):
            raise result
        return result

    def recent_grant_members(self, uids, at):
        return {str(row['member_id']) for rows in self.coupons if isinstance(rows, list)
                for row in rows if str(row['member_id']) in uids
                and at - timedelta(days=30) < datetime.fromisoformat(row['start_time']) <= at}


class Bridge:
    def __init__(self):
        self.sent = []

    def detail(self, coupon):
        return TEMPLATE.copy()

    def grant(self, coupon, email, batch):
        self.sent.append((coupon, email, batch))
        return dict(state='confirmed', member_coupon_id='345')


class Integration(unittest.TestCase):
    def test_idle_update_skips_projection_work_until_revision_changes(self):
        with patch.object(self.service, 'advance', wraps=self.service.advance) as advance:
            self.service.update()
            self.service.update()
            self.assertEqual(1, advance.call_count)
            self.source.revision = '2'
            self.service.update()
            self.assertEqual(2, advance.call_count)

    def test_effects_run_at_0510_and_once_more_for_a_late_revision_across_restart(self):
        self.now = INIT.replace(hour=5, minute=9)
        with patch.object(Maintenance, 'update_effects', autospec=True) as compute:
            self.service.run_due_effects()
            compute.assert_not_called()
            self.now += timedelta(minutes=1)
            self.service.run_due_effects()
            self.service.run_due_effects()
            self.assertEqual(1, compute.call_count)
            self.service = Maintenance(self.store, source=self.source, clock=lambda: self.now)
            self.service.run_due_effects()
            self.assertEqual(1, compute.call_count)
            self.source.revision = 'late'
            self.service.run_due_effects()
            self.source.revision = 'another'
            self.service.run_due_effects()
            self.assertEqual(2, compute.call_count)
            self.now += timedelta(days=1)
            self.service.run_due_effects()
            self.assertEqual(3, compute.call_count)

    def test_idle_weekly_sync_never_takes_write_reservation(self):
        sync = self.service.mamba_sync
        statements = []

        @contextmanager
        def traced_connection():
            with self.db() as db:
                db.set_trace_callback(statements.append)
                yield db

        with patch.object(self.service.ledger, 'connection', traced_connection):
            sync.run()
        self.assertNotIn('BEGIN IMMEDIATE', statements)

    def test_confirmation_wakes_dispatch_and_timeout_still_checks_queue(self):
        controller = TrackingController(self.path.parent/'worker', lambda user: user == 'admin', auto_start=False)
        controller.maintenance = self.service
        ledger = self.service.ledger
        ledger.save_rule('rule', 0, dict(enabled=True, priority=1, template=TEMPLATE, daily_quota=1), 'admin', INIT)
        ident = ledger.enqueue('event', 'customer', 'fixture@example.invalid', 'rule', INIT)
        ledger.commit_review(ident, dict(digest='pass', decision='pass'), 'pass', INIT)
        event = controller.phase_events['dispatch']
        payload = dict(kind='hermes_customer_tracking', action='phase_decide', ids=[ident],
                       viewer='admin', request_id='confirm', decision='confirmed')
        status, receipt = controller.post('admin', payload)
        self.assertEqual((200, [ident], 'confirmed'), (status, receipt['changed'], ledger.entry(ident)['state']))
        waits = []
        def wait(timeout):
            waits.append((timeout, event.is_set()))
            if len(waits) == 3:
                raise StopIteration
            return event.is_set()
        with patch.object(event, 'wait', wait), patch.object(self.service, 'dispatch') as dispatch:
            with self.assertRaises(StopIteration):
                controller._phase_loop('dispatch', 300, 15)
        self.assertEqual([(15, True), (300, False), (300, False)], waits)
        self.assertEqual(2, dispatch.call_count)

    def test_vip_refresh_logs_sqlite_lock_reason(self):
        with patch.object(self.vip, '_refresh', side_effect=sqlite3.OperationalError('database is locked')):
            with self.assertLogs('vip_maintenance', level='ERROR') as errors:
                self.vip.refresh()
        self.assertIn('OperationalError: database is locked', errors.output[0])

    def mid_fixture(self, customers, *, age=38, limit=31):
        from maintenance_email import MambaOutbox

        channel = self.receipt_ledger()
        channel.read = lambda: dict(mamba=dict(secret='test', from_email='a@example.invalid',
                                               from_name='Test', reply_to='b@example.invalid'))
        channel.sender = lambda *args: (200, dict(status='all_success', total_accepted_recipients=1,
                                                  batch_id='fixture-mail'))
        self.service.coupon_mail.outbox = MambaOutbox(load=lambda: channel, ledger=self.service.ledger)
        self.admin.reminder_countries = lambda orders: dict.fromkeys(orders.values(), 'SG')
        self.admin.reminder_orders = lambda *args: {}
        self.bridge.detail = lambda coupon: dict(TEMPLATE, id=coupon, mode_type=2,
                                               reduce=94 if coupon == 123 else 93,
                                               max_reduce=0,
                                               days=7 if coupon == 123 else 14)
        self.now = datetime(2026, 12, 5, 10, tzinfo=SH)
        self.source.current = self.now.replace(hour=0)
        self.source.orders = [
            dict(order(cid, cid, 100 + i, cid + '@example.invalid'), amount_usd=amount,
                 paid_at=(self.now - timedelta(days=age)).isoformat())
            for i, (cid, amount) in enumerate(customers)
        ]
        for name, stage, coupon in (('mid-lost', 'lost', 123), ('mid-long-lost', 'long_lost', 124)):
            self.service.save_rule('admin', dict(id=name, expected_version=0, tier='mid', stage=stage,
                                   customer_type=None, enabled=True, priority=0, daily_quota=50,
                                   coupon_id=coupon, alert=False, owner=None))
        if limit is not None:
            self.service.coupon_mail.save('admin', 0, True, limit, reason='fixture')
            self.service.mid.save('admin', 0, True, 'fixture')
        return self.service.mid

    def test_removing_mid_cap_updates_only_not_yet_reviewed_original_entries(self):
        self.mid_fixture([('treatment-0', '480')])
        with self.db() as db:
            key = 'mid-lost'
            old = json.loads(db.execute('SELECT body FROM maintenance_rules WHERE id=?', (key,)).fetchone()[0])
            old['template']['max_reduce'] = '12.00'
            db.execute('UPDATE maintenance_rules SET body=? WHERE id=?', (json.dumps(old), key))
        ident = self.service.ledger.enqueue('original', 'treatment-0', 'fixture@example.invalid', key, self.now)
        self.service.save_rule('admin', dict(id=key, expected_version=1, **{k:v for k,v in old.items() if k != 'template'}))
        row = self.service.ledger.entry(ident)
        self.assertEqual(('reviewing', 2, 0), (row['state'], row['rule_version'], row['rule_body']['template']['max_reduce']))
        self.assertFalse(self.bridge.sent)

    def test_mid_enrolls_only_after_live_order_check_and_keeps_later_repurchase_in_original_arm(self):
        mid = self.mid_fixture([('control-2', '490'), ('treatment-0', '480'), ('treatment-1', '470')])
        already_ordered = {'control-2@example.invalid', 'treatment-0@example.invalid'}
        live_checks = []

        def live_orders(addresses, start, stop):
            live_checks.append(set(addresses))
            blocked = already_ordered if len(addresses) > 1 else {'treatment-1@example.invalid'}
            return dict.fromkeys(addresses & blocked, int(stop.timestamp()))

        self.admin.reminder_orders = live_orders
        counts = mid.simulate(subscription=False)['days'][-1]['rows']
        row, = [row for row in counts if (row['band'], row['stage']) == ('200-499', 'lost')]
        self.assertEqual((3, 1, 1), (row['in_stage'], row['order_eligible'], row['enrollment']))
        mid.run()
        self.assertEqual([], self.bridge.sent)
        items = mid.effects('2026-12-05', 'realized')['items']
        self.assertEqual({'control': 0, 'treatment': 1},
                         {row['arm']: row['enrolled'] for row in items if row['band'] == '200-499'})
        self.assertIn({'treatment-1@example.invalid'}, live_checks)

    def test_mid_restarts_review_on_day_61_without_replacing_an_original_batch(self):
        mid = self.mid_fixture([('treatment-0', '190'), ('treatment-1', '180')], age=60)
        self.admin.coupons = [OSError('temporary Admin coupon read'), []]
        original_grant = self.bridge.grant

        def grant(coupon, email, batch):
            receipt = original_grant(coupon, email, batch)
            return dict(state='unknown') if email.startswith('treatment-1@') else receipt

        self.bridge.grant = grant
        mid.run()
        original, = self.bridge.sent
        self.assertEqual((123, 'treatment-1@example.invalid'), original[:2])
        self.source.orders[0]['amount_usd'] = '210'
        self.tick(1, run=False)
        mid.run()
        mid.run()
        self.assertEqual([original[:2], (124, 'treatment-0@example.invalid')], [row[:2] for row in self.bridge.sent])
        delivery = self.service.queue_view('delivery')['items']
        self.assertIn((original[2], 'unknown'), [(row['batch'], row['state']) for row in delivery])
        self.assertIn(('mid-lost', 'void', None), [(row['rule_id'], row['state'], row['batch']) for row in delivery])
        items = mid.effects('2026-12-06', 'realized')['items']
        self.assertEqual({'100-199': 2, '200-499': 0},
                         {row['band']: row['enrolled'] for row in items if row['arm'] == 'treatment'})

    def test_mid_deferred_review_sees_order_placed_before_day_61_rollover(self):
        mid = self.mid_fixture([('treatment-0', '190')], age=60)
        self.admin.coupons = [OSError('temporary Admin coupon read'), []]
        ordered_at = self.now + timedelta(hours=2)

        def live_orders(addresses, start, stop):
            if start <= ordered_at < stop:
                return {address: int(ordered_at.timestamp()) for address in addresses
                        if address.startswith('treatment-0@')}
            return {}

        self.admin.reminder_orders = live_orders
        mid.run()
        self.tick(1, run=False)
        mid.run()
        self.assertEqual([], self.bridge.sent)

    def test_mid_entries_left_by_stage_rollover_stay_out_of_manual_queues(self):
        from maintenance_mid import TERMS
        from maintenance_service import MID_RULE_IDS, MID_RULE_SQL

        self.assertEqual(MID_RULE_IDS, tuple(ident for ident, *_ in TERMS.values()))
        self.assertEqual(MID_RULE_SQL, '(' + ','.join(f"'{ident}'" for ident in MID_RULE_IDS) + ')')
        mid = self.mid_fixture([('treatment-0', '190')], age=60)
        self.admin.coupons = [OSError('temporary Admin coupon read'), []]
        mid.run()
        with self.service.ledger.db(write=True) as db:
            db.execute("UPDATE maintenance_entries SET state='held' WHERE rule_id='mid-lost'")
        self.tick(1, run=False)
        mid.run()
        with self.service.ledger.db() as db:
            self.assertEqual(1, db.execute("SELECT count(*) FROM maintenance_entries "
                                           "WHERE rule_id='mid-lost' AND state='held'").fetchone()[0])
        self.assertEqual([], [row for row in self.service.queue_view('review')['items']
                              if row.get('rule_id', '').startswith('mid-')])
        self.assertNotIn('held', self.service.group_view()['queue_counts'])

    def test_mid_simulation_rehearses_launch_limit_without_changing_live_limit(self):
        mid = self.mid_fixture([('treatment-0', '480')], limit=None)
        self.service.mamba_sync.adapter.audience = lambda *args, **kwargs: {}
        controller = TrackingController(self.path.parent / 'mid-simulation', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        payload = dict(kind='hermes_customer_tracking', action='phase_mid_simulate')
        _, default = self.complete_maintenance_read(controller, 'admin', payload)
        day = default['days'][-1]
        self.assertEqual((20, 120, 90),
                         (day.get('current_daily_limit'), day.get('simulated_daily_limit'), day['remaining']))
        self.assertEqual(1, sum(row['enrollment'] for row in day['rows']))
        _, updated = self.complete_maintenance_read(controller, 'admin', dict(payload, daily_limit=220))
        day = updated['days'][-1]
        self.assertEqual((20, 220, 190),
                         (day['current_daily_limit'], day['simulated_daily_limit'], day['remaining']))
        self.assertEqual(20, self.service.coupon_mail.config()['daily_limit'])
        self.assertFalse(mid.config()['enabled'])
        self.assertEqual([], self.bridge.sent)
        with self.assertRaisesRegex(ValueError, 'maintenance_mid_simulation_limit'):
            mid.simulate(daily_limit=301, subscription=False)

    def test_mid_simulation_counts_only_first_planned_enrollment_across_days(self):
        mid = self.mid_fixture([('treatment-0', '480')], age=60, limit=None)
        first = mid.simulate(subscription=False)['days'][-1]
        repeated = mid.simulate(daily_limit=220, subscription=False)['days'][-1]
        self.assertEqual(1, sum(row['enrollment'] for row in first['rows']))
        self.assertEqual(1, sum(row['enrollment'] for row in repeated['rows']))

        self.source.orders.append(dict(order('control-2', 'control-2', 201, 'control-2@example.invalid'),
                                       amount_usd='420', paid_at=(self.now - timedelta(days=30)).isoformat()))
        self.tick(1, run=False)
        preview = type(mid)(self.service).simulate(subscription=False)
        current = {(row['band'], row['stage']): row for row in preview['days'][-1]['rows']}
        long_lost = current['200-499', 'long_lost']
        lost = current['200-499', 'lost']
        self.assertEqual((1, 0), (long_lost['after_guards'], long_lost['enrollment']))
        self.assertEqual((1, 1), (lost['enrollment'], lost['control']))
        self.assertNotIn('treatment-0', json.dumps(preview))
        self.assertTrue(all('simulated_members' not in day for day in preview['days']))
        self.assertFalse(any(row['enrolled'] for row in mid.effects('2026-12-06', 'realized')['items']))

    def test_mid_cohort_uses_exact_spend_and_stage_boundaries(self):
        day = datetime(2026, 12, 5, tzinfo=SH)
        cases = [('low', '99.99', 31), ('min', '100', 31), ('upper', '499.99', 60),
                 ('high', '500', 61), ('silent', '200', 30), ('long', '200', 61)]
        rows = [dict(order(ident, ident, address=f'{ident}@example.net'),
                     amount_usd=amount, paid_at=(day-timedelta(days=days)).isoformat())
                for ident, amount, days in cases]
        config, _, _ = load_config(self.path.with_name('segments.json'))
        facts = Facts(dict(publication_id='p', cutoff=(day+timedelta(days=1)).isoformat()), rows, [
            dict(site='266', state='complete', start='2026-10-01T00:00:00+08:00',
                 end=(day+timedelta(days=1)).isoformat())], ('p', '1'))
        self.assertEqual({'high'}, set(facts.stage_cohort(day.date(), config)))
        self.assertEqual({'min': 'lost', 'upper': 'lost', 'long': 'long_lost'}, {
            cid: row['stage'] for cid, row in facts.stage_cohort(day.date(), config, include_mid=True).items()
            if row['tier'] == 'mid'})

    def test_automatic_mail_limit_saves_with_revision_actor_and_reason(self):
        from maintenance_email import MambaOutbox

        mail = self.service.coupon_mail
        ledger = self.receipt_ledger()
        mail.outbox = MambaOutbox(load=lambda: ledger)
        self.assertEqual(20, mail.config()['daily_limit'])
        saved = mail.save('admin', 0, True, 120, reason='phase 5 rollout')
        self.assertEqual((1, 120, 'admin', 'phase 5 rollout'),
                         tuple(saved[key] for key in ('revision', 'daily_limit', 'actor', 'reason')))
        with self.assertRaisesRegex(ValueError, 'maintenance_email_revision'):
            mail.save('admin', 0, True, 220, reason='stale revision')

    def test_mid_realized_counts_only_post_grant_orders_but_compares_original_arms(self):
        from maintenance_mid_effects import measure

        self.now = datetime(2026, 12, 5, 10, tzinfo=SH)
        start = self.now - timedelta(days=40)
        grant = self.now - timedelta(days=35)
        def member(customer, arm, at=None, enrolled=start):
            return dict(band='200-499', arm=arm, customer_id=customer, batch=None,
                        enrolled_at=enrolled.isoformat(), action_at=at and at.isoformat())
        members = [member('a', 'treatment', grant), member('b', 'control'),
                   member('c', 'treatment'), member('d', 'treatment', self.now, self.now)]
        self.source.current = self.now.replace(hour=0)
        self.source.orders = [dict(order(key, who, address=f'{who}@example.net'), paid_at=at.isoformat(), amount_usd='50',
                                   amount_rmb='350', status_format='已完成')
                              for key, who, at in [('early', 'a', start + timedelta(days=1)),
                                                   ('late', 'a', self.now - timedelta(days=2)),
                                                   ('held', 'c', grant)]]
        with patch('maintenance_mid_effects.audit_costs', return_value=(
                {key: {'costCny': 280} for key in ('early', 'late', 'held')}, {}, 'fixture')):
            result = measure(self.service, members, ['200-499'], self.now.date(), 'realized', self.now)
        self.assertEqual((1, '50.00', '10.00'), tuple(result['contacted'][key] for key in
                         ('returned', 'paid_usd', 'gross_usd')))
        self.assertEqual(1, result['items'][0]['window_unavailable'])
        self.assertEqual('150.00', result['items'][0]['paid_usd'])
        self.assertAlmostEqual(2/3, result['difference']['repurchase_rate_difference'])
        self.assertEqual('10.00', result['difference']['gross_usd_per_member_difference'])

    def test_mid_rules_run_automatically_with_remaining_mail_slots_and_fixed_holdout(self):
        from maintenance_email import MambaOutbox
        from maintenance_mid import assignment

        channel = self.receipt_ledger()
        requests = []
        def send(url, raw, headers):
            requests.append(json.loads(raw))
            return 200, dict(status='all_success', total_accepted_recipients=1,
                             batch_id='mamba-' + requests[-1]['request_id'])

        channel.sender = send
        channel.read = lambda: dict(mamba=dict(secret='test', from_email='a@example.invalid',
                                                from_name='Test', reply_to='b@example.invalid'))
        self.admin.reminder_countries = lambda orders: dict.fromkeys(orders.values(), 'SG')
        self.admin.reminder_orders = lambda *args: {}
        self.bridge.detail = lambda coupon: dict(TEMPLATE, id=coupon, mode_type=2, reduce=94, max_reduce=0)
        self.service.coupon_mail.outbox = MambaOutbox(load=lambda: channel, ledger=self.service.ledger)
        self.now = datetime(2026, 12, 5, 10, tzinfo=SH)
        self.source.current = self.now.replace(hour=0)
        ids = {group: [f'{group}-{i}' for i in range(80) if assignment(f'{group}-{i}') == group][:3]
               for group in ('control', 'treatment')}
        self.assertEqual(('control', 'treatment'), (assignment('control-2'), assignment('treatment-0')))
        selected = [(ids['control'][0], '490'), (ids['treatment'][0], '480'),
                    (ids['treatment'][1], '470'), (ids['treatment'][2], '120')]
        self.source.orders = [dict(order(cid, cid, 100 + i, cid + '@example.invalid'),
                                   amount_usd=spend, paid_at='2026-10-29T12:00:00+08:00')
                              for i, (cid, spend) in enumerate(selected)]
        # An earlier correction can leave a high stock event for the same last order.
        from maintenance_stages import stock_event
        cid = ids['treatment'][0]
        created = stock_event(dict(customer_id=cid, stage='lost', last_order_key='admin:266:' + cid,
                                   config_version=0, tier='high'), self.now)
        with self.db() as db:
            db.execute("INSERT INTO maintenance_events VALUES(?,?,?,?,?,'active',0)",
                       (created['id'], cid, created['last_order_key'], created['event_at'], json.dumps(created)))
        self.service.save_rule('admin', dict(id='mid-lost', expected_version=0, tier='mid', stage='lost',
                               customer_type=None, enabled=True, priority=0, daily_quota=50,
                               coupon_id=123, alert=False, owner=None))
        self.service.coupon_mail.save('admin', 0, True, 31, reason='one mid slot')
        self.tick()
        mid = self.service.mid
        self.assertFalse(mid.config()['enabled'])
        mid.run()
        self.assertEqual([], self.bridge.sent)
        mid.save('admin', 0, True, 'enable test')
        mid.run()
        mid.run()
        self.assertEqual([ids['treatment'][0] + '@example.invalid'], [row[1] for row in self.bridge.sent])
        self.assertEqual([self.bridge.sent[0][1]], [row['emails'] for row in requests])
        self.assertEqual(set('request_id campaign_id from from_name reply_to emails total subject content'.split()),
                         set(requests[0]))
        self.assertEqual([], self.service.queue_view('review')['items'])
        self.assertEqual([], self.service.queue_view('ready')['items'])
        self.assertEqual([], self.service.recommendations(20, export=True)['items'])
        self.assertEqual({'control': 1, 'treatment': 1}, {
            item['arm']: item['enrolled'] for item in mid.effects('2026-12-05', 'realized')['items']
            if item['band'] == '200-499'})
        self.assertFalse(any(item['enrolled'] for item in mid.effects('2026-12-05', 'mature')['items']))
        preview = mid.simulate(daily_limit=31, subscription=False)
        self.assertEqual(7, len(preview['days']))
        self.assertEqual(0, preview['days'][-1]['remaining'])
        # Both groups buy within 30 days, including a control who moves up to high.
        paid = (self.now + timedelta(days=1)).isoformat()
        self.source.orders.extend([
            dict(order('control-paid', ids['control'][0], 100, ids['control'][0] + '@example.invalid'),
                 paid_at=paid, amount_usd='50', amount_rmb='350', status_format='已完成'),
            dict(order('treatment-paid', ids['treatment'][0], 101, ids['treatment'][0] + '@example.invalid'),
                 paid_at=paid, amount_usd='100', amount_rmb='700', status_format='已完成'),
        ])
        self.tick(31)
        self.admin.logs = lambda *args: [dict(order_no='treatment-paid',
                                            memberCoupon={'grant_batch_no': self.bridge.sent[0][2]})]
        with patch('maintenance_mid_effects.audit_costs',
                   return_value=({'control-paid': {'costCny': 280}, 'treatment-paid': {'costCny': 490}}, {}, 'fixture')):
            mature = mid.effects('2027-01-05', 'mature')
        self.assertEqual(('100.00', '30.00'), (mature['contacted']['paid_usd'], mature['contacted']['gross_usd']))
        items = {(row['band'], row['arm']): row for row in mature['items']}
        control = items['200-499', 'control']
        treatment = items['200-499', 'treatment']
        self.assertEqual((1, 1.0, 0, '10.00'), tuple(control[key] for key in (
            'enrolled', 'repurchase_rate', 'paid_coupon_orders', 'gross_usd_per_member')))
        self.assertEqual((1, 1.0, 1, '30.00'), tuple(treatment[key] for key in (
            'enrolled', 'repurchase_rate', 'paid_coupon_orders', 'gross_usd_per_member')))
        self.assertEqual('20.00', mature['differences'][1]['realized_gross_usd_difference'])
        with patch('maintenance_mid_effects.audit_costs', return_value=({}, {}, None)):
            missing = mid.effects('2027-01-05', 'mature')['items'][-2]
        self.assertEqual((1, 0.0, None), tuple(missing[key] for key in (
            'missing_cost_orders', 'cost_coverage', 'gross_usd_per_member')))
        self.assertEqual('high', self.service.customer_view(ids['control'][0])['customer']['tier'])

        new_id = next(f'treatment-{i}' for i in range(10, 80)
                      if assignment(f'treatment-{i}') == 'treatment')
        self.source.orders.append(dict(order('next-lost', new_id, 201, 'next-lost@example.invalid'),
                                       amount_usd='130', paid_at=(self.now-timedelta(days=34)).isoformat()))
        self.tick(run=False)
        original = self.bridge.grant
        def unknown(coupon, email, batch):
            original(coupon, email, batch)
            return dict(state='unknown')
        self.bridge.grant = unknown
        mid.run()
        mid.run()
        self.assertEqual(2, len(self.bridge.sent))
        unknown_batch = self.bridge.sent[-1][2]
        unknown_row, = [row for row in self.service.queue_view('delivery')['items'] if row['batch'] == unknown_batch]
        self.assertEqual('unknown', unknown_row['state'])
        self.assertEqual(1, len(requests))
        with self.assertRaisesRegex(ValueError, 'maintenance_test_email_recipient'):
            self.service.coupon_mail.outbox.send(dict(batch=unknown_batch, email='next-lost@example.invalid'),
                                                {}, self.now, mode='test_coupon_email')

    def test_customer_email_copy_never_advertises_the_discount_cap(self):
        templates = Path(__file__).resolve().parents[1] / 'source' / 'coupon-email-templates'
        for path in sorted(templates.iterdir()):
            with self.subTest(path=path.name):
                text = path.read_text('utf-8').lower()
                self.assertNotIn('up to $', text)
                self.assertNotIn('capped at', text)
                self.assertNotIn('max discount', text)
                self.assertNotIn('coupon_cap_usd', text)

    def test_mid_templates_use_stage_percentage_and_the_coins_page(self):
        from maintenance_email import sample_coupon, selected_message

        for stage, slug, percent, cap in (('lost', 'churn', 6, 12), ('long_lost', 'long_churn', 7, 15)):
            for state in ('issued', 'pending_register'):
                with self.subTest(stage=stage, state=state):
                    result = selected_message('mid', stage, state, sample_coupon('mid', stage), now=self.now)
                    self.assertIn(f'{percent}% ', result['subject'])
                    self.assertNotIn('—', result['subject'])
                    for body in (unescape(result['html']), result['text']):
                        self.assertNotIn('up to $', body.lower())
                        self.assertNotIn(f'${cap}', re.sub(r'<[^>]+>', '', body))
                        self.assertIn('/Fc-27/Coins.html?', body)
                        self.assertIn(f'utm_medium=retention&utm_campaign=coupon_{state}_mid_{slug}_a', body)
                        self.assertIn('{{{user_defined_unsubscribe_link}}}', body)
                        if state == 'pending_register':
                            self.assertIn('Register or sign in with this email at checkout', body)

    def test_weekly_content_is_reread_and_invalid_files_fall_back_as_a_unit(self):
        from maintenance_email import SAMPLE, selected_message

        path = self.path.with_name('weekly.json')
        def message():
            with patch('maintenance_weekly_content.WEEKLY_PATH', path):
                return selected_message('mid', 'lost', 'issued', SAMPLE, now=INIT)

        fallback = message()
        self.assertNotIn('weekly-images', fallback['html'])
        image = dict(url='https://assets.mmoexp.com/cards/example.png', width=160, height=220,
                     alt='Card "A"', caption='Attack & pace')
        entry = {'mid-churn-issued': {'subject': 'This week: {coupon_percent}% off'}}
        content = dict(week_of='2026-10-12', expires_at='2026-10-19T00:00:00Z', variants={'a': entry},
                       images=dict(hero=image, cards=[image]))
        path.write_text(json.dumps(content), 'utf8')
        live = message()
        self.assertEqual('This week: 10% off', live['subject'])
        self.assertIn('weekly-images', live['html'])
        self.assertEqual(2, live['html'].count('alt="Card &quot;A&quot;"'))
        self.assertIn('Attack &amp; pace', live['html'])
        self.assertNotIn(image['url'], live['text'])
        self.assertNotIn('Attack & pace', live['text'])
        invalid_files = [dict(content, expires_at=INIT.isoformat()), dict(content, images={'cards': []}),
                         dict(content, week_of='2026-11-02'), dict(content, images={'hero': dict(image, width=False)})]
        for url in ('http://www.mmoexp.com/a', 'https://www.mmoexp.com.example.invalid/a',
                    'https://outside.invalid@www.mmoexp.com/a', 'https://outside.invalid/a'):
            invalid_files.append(dict(content, images={'cards': [dict(image, url=url)]}))
        for field, value in [('subject', 'Bad — title'), ('preheader', 'Bad — preview'), ('intro', 'Up to $10'),
                             ('cta', 'CAPPED'), ('subject', 'Max discount'), ('intro', '{coupon_cap_usd}'),
                             ('subject', '{expiry_utc.__class__}'), ('intro', '{coupon_percent:100}'),
                             ('preheader', '{{expiry_utc}}'), ('subject', 'unexpected\nsplit')]:
            invalid_files.append(dict(content, variants={'b': {'reminder-expiry': {field: value}}}))
        for invalid in invalid_files:
            with self.subTest(invalid=invalid):
                path.write_text(json.dumps(invalid), 'utf8')
                self.assertEqual(fallback, message())
        path.write_text('[', 'utf8')
        self.assertEqual(fallback, message())

    def test_weekly_cli_validates_and_previews_every_variant_and_key(self):
        from maintenance_weekly_content import main
        path = self.path.with_name('weekly.json')
        out = self.path.with_name('previews')
        config = dict(week_of='2026-10-12', expires_at='2026-10-19T00:00:00Z',
                      variants={'b': {'mid-long_churn-issued': {'cta': 'Weekly {coupon_percent}% offer'}}})
        path.write_text(json.dumps(config), 'utf8')
        with patch('sys.stdout', new_callable=io.StringIO):
            self.assertEqual(0, main(['validate', str(path)], now=INIT))
            self.assertEqual(0, main(['preview', str(path), '--out', str(out)], now=INIT))
        self.assertEqual(12, len(list(out.glob('*.html'))))
        for variant in 'ab':
            for key in ('mid-churn-issued', 'mid-long_churn-issued', 'mid-churn-pending_register',
                        'mid-long_churn-pending_register', 'reminder-register', 'reminder-expiry'):
                html = (out / f'{key}-{variant}.html').read_text('utf8')
                self.assertRegex(unescape(html), r'/Fc-27/Coins\.html\?[^"]+_' + variant + '"')
                self.assertEqual(key == 'mid-long_churn-issued' and variant == 'b', 'Weekly 7% offer' in html)
                self.assertNotIn('weekly-images', html)
                self.assertNotRegex(re.search(r'<title>(.*?)</title>', html)[1], '—')
                preheader = re.search(r'mso-hide:all;">(.*?)&#847;', html)[1]
                self.assertNotIn('—', preheader)
                self.assertNotRegex(html.lower(), r'up\s+to\s*\$|\bcapped\b|max\s+discount')
        path.write_text('{"expires_at":42}', 'utf8')
        with patch('sys.stderr', new_callable=io.StringIO):
            self.assertNotEqual(0, main(['validate', str(path)], now=INIT))

    def test_weekly_coupon_assignment_follows_customer_across_messages(self):
        from maintenance_email import SAMPLE, selected_message
        variants = set()
        for customer_id in ('sample-1', 'sample-2', 'sample-3', 'sample-4'):
            messages = [selected_message(tier, 'lost', state, SAMPLE, now=INIT, reminder=reminder,
                                         customer_id=customer_id, email=address)
                        for tier, state, reminder, address in (
                            ('mid', 'issued', None, 'first@example.invalid'),
                            ('mid', 'pending_register', None, 'second@example.invalid'),
                            ('high', 'pending_register', 'register', 'third@example.invalid'),
                            ('ultra', 'issued', 'expiry', 'fourth@example.invalid'))]
            variant = messages[0]['variant']
            variants.add(variant)
            for message in messages:
                self.assertEqual(variant, message['variant'])
                self.assertTrue(message['template'].endswith('-' + variant))
                link = next(line.split(': ', 1)[1] for line in message['text'].splitlines()
                            if ': https://www.mmoexp.com/Fc-27/Coins.html?' in line)
                self.assertEqual(2, unescape(message['html']).count(f'href="{link}"'))
                self.assertTrue(parse_qs(urlsplit(link).query)['utm_campaign'][0].endswith('_' + variant))
        self.assertEqual({'a', 'b'}, variants)
        def by_email(address):
            return selected_message('mid', 'lost', 'issued', SAMPLE, now=INIT, email=address)['variant']
        self.assertEqual(by_email(' SAMPLE@example.invalid '), by_email('sample@EXAMPLE.INVALID'))
        self.assertEqual({'a', 'b'}, {by_email(f'sample{i}@example.invalid') for i in range(12)})

    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'tracking.db'
        self.path.touch(mode=0o600)
        self.store = SimpleNamespace(db=self.db, path=self.path)
        self.vip = VipMaintenance(self.store, clock=lambda: self.now)
        self.source, self.admin, self.bridge, self.now = Source(), Admin(), Bridge(), INIT
        self.service = Maintenance(self.store, source=self.source, admin=self.admin, bridge=self.bridge,
                                   config_path=self.path.with_name('segments.json'), clock=lambda: self.now)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def complete_maintenance_read(self, controller, user, payload):
        status, accepted = controller.post(user, payload)
        self.assertEqual(202, status)
        query = dict(mode=['hermes'], structure=['customer_tracking'],
                     view=['phase_read_task'], task_id=[accepted['task_id']])
        for _ in range(400):
            status, answer = controller.get(user, query)
            if answer['state'] == 'ready':
                return status, answer['result']
            if answer['state'] == 'failed':
                raise ValueError(answer['error'])
            self.assertEqual('pending', answer['state'])
            Event().wait(0.005)
        self.fail('background maintenance read did not finish')

    def tick(self, days=0, run=True):
        self.now += timedelta(days=days)
        self.source.current += timedelta(days=days)
        self.source.revision = str(int(self.source.revision) + 1)
        if run:
            self.service.update()

    def rule(self, owner=None):
        return self.service.save_rule('admin', dict(id='first', expected_version=0, tier='high', stage='silent',
                    customer_type='new', enabled=True, priority=0, daily_quota=1, coupon_id=123, alert=True, owner=owner))

    def create(self, owner=None):
        self.rule(owner=owner)
        self.tick()
        self.assertEqual([], self.service.queue_view('review')['items'])
        self.tick(2, run=False)
        self.service.advance(self.service.facts(), {'version':0, 'stages':{'1327':[14,30,60]}, 'tiers':{}})
        return self.service.ledger.queue(('reviewing',))[0]

    def grant(self, ident):
        return dict(id=ident, member_id=100, site_id=266, status=2, grant_batch_no='manual',
                    start_time=(self.now-timedelta(hours=1)).isoformat())

    def record_coupon_for_email(self, ident, dispatched, terms, *, state='issued', country=None):
        from maintenance_ledger import batch_for, stamp

        address = ident + '@example.invalid'
        batch = batch_for(ident, 'rule', ident)
        at = stamp(dispatched)
        with self.db() as db:
            db.execute('INSERT INTO maintenance_customers VALUES(?,?)',
                       (ident, json.dumps(dict(tier='high', amount_usd='500', email=address, country=country))))
            db.execute('INSERT INTO maintenance_events VALUES(?,?,?,?,?,?,0)',
                       (ident, ident, ident, at, json.dumps(dict(tier='high', stage='silent')), 'open'))
            db.execute('INSERT INTO maintenance_entries (id,event_id,customer_id,email,rule_id,rule_version,'
                       'rule_body,state,created_at,dispatch_at,dispatch_day,batch) VALUES(?,?,?,?,?,1,?,?,?,?,?,?)',
                       (ident, ident, ident, address, 'rule', json.dumps({'template': terms}),
                        state, at, at, dispatched.date().isoformat(), batch))
        return batch

    def receipt_ledger(self):
        import maintenance_email as email

        directory = self.path.with_name('mail')
        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        patcher = patch.object(email, 'CHANNEL_DIR', directory)
        patcher.start()
        self.addCleanup(patcher.stop)
        with patch.object(email, 'CHANNEL_SOURCE', module):
            return email.channel()

    def receipt_grant(self, customer, batch, at, *, state='issued'):
        with self.db() as db:
            db.execute("""UPDATE maintenance_entries SET batch=?,dispatch_at=?,state=?
                          WHERE customer_id=?""", (batch, at.isoformat(), state, customer))

    def receipt_send(self, ledger, batch, at, *, state='accepted', address='buyer@example.net', events=(),
                     mode='maintenance_coupon'):
        provider_batch = 'mamba-' + batch
        with ledger.connect() as db:
            db.execute('INSERT INTO sends VALUES (?,?,?,?,?,?,?,?,?)',
                       (batch, 'fixture', 'mamba', address, state, provider_batch,
                        at.timestamp(), 'customer-maintenance', mode))
            db.executemany('INSERT INTO events VALUES (?,?,?,?,?)',
                           ((f'{provider_batch}-{i}', provider_batch, address, status, int(when.timestamp()))
                            for i, (status, when) in enumerate(events)))

    def recovery_mail(self):
        from maintenance_email import MambaOutbox
        self.now = datetime(2026, 12, 12, 10, tzinfo=SH)
        self.requests = []
        channel = self.receipt_ledger()
        def send(url, raw, headers):
            self.requests.append(json.loads(raw))
            return 200, dict(status='all_success', total_accepted_recipients=1,
                             batch_id='mamba-' + self.requests[-1]['request_id'])

        channel.sender = send
        channel.read = lambda: dict(mamba=dict(secret='test', from_email='a@example.invalid',
                                                from_name='Test', reply_to='b@example.invalid'))
        mail = self.service.coupon_mail
        mail.outbox = MambaOutbox(load=lambda: channel, ledger=self.service.ledger)
        mail.save('admin', 0, True, 1, 'test')
        self.terms = dict(TEMPLATE, mode_type=2, reduce=92, max_reduce=30)
        self.bridge.detail = lambda coupon: self.terms
        self.admin.reminder_expiries = lambda batches: dict.fromkeys(batches, self.now + timedelta(days=2))
        return mail, channel

    def approved_notice(self, name):
        batch = self.record_coupon_for_email(name, self.now.replace(day=1), self.terms)
        with self.db() as db:
            db.execute("INSERT INTO maintenance_transitions VALUES(?,'ready','confirmed','admin',?,'{}')",
                       (name, self.now.isoformat()))
        return batch

    def test_recovery_queue_sends_once_without_spending_daily_slots_and_respects_local_time(self):
        from maintenance_mail_recovery import enqueue, run
        mail, channel = self.recovery_mail()
        batch = self.approved_notice('active')
        self.receipt_send(channel, 'regular', self.now)
        with patch('maintenance_mail_recovery.APPROVED', self.recovery_digest()), \
                patch('maintenance_mail_recovery.countries', return_value={'active': 'US'}):
            self.assertEqual(1, enqueue(mail))
            self.assertEqual(1, enqueue(mail))
        self.now = self.now.replace(hour=16)
        run(mail)
        self.assertFalse(self.requests)
        self.now = self.now.replace(hour=23)
        run(mail)
        run(mail)
        self.assertEqual([batch], [r['request_id'] for r in self.requests])
        self.assertFalse(self.bridge.sent)
        self.assertEqual(1, mail.outbox.state(self.now)['today'])
        self.assertIn(batch, mail.outbox.state(self.now)['sent'])

    def test_recovery_queue_reissues_expired_once_after_campaign_and_waits_for_receipt(self):
        from maintenance_mail_recovery import enqueue, run
        mail, channel = self.recovery_mail()
        old = self.approved_notice('expired')
        with self.db() as db:
            db.execute('CREATE TABLE maintenance_campaign_contacts(tag,email,contacted_at)')
            db.execute('CREATE TABLE maintenance_campaigns(tag,state)')
            db.execute("INSERT INTO maintenance_campaigns VALUES('sale','sent')")
            db.execute("INSERT INTO maintenance_campaign_contacts VALUES('sale','expired@example.invalid',?)",
                       (self.now.replace(day=11, minute=11).timestamp(),))
        self.admin.reminder_expiries = lambda batches: {
            b: self.now + timedelta(days=-1 if b == old else 7) for b in batches}
        def grant(*args):
            self.bridge.sent.append(args)
            return dict(state='pending', job_id='job')
        self.bridge.grant = grant
        with patch('maintenance_mail_recovery.APPROVED', self.recovery_digest()), \
                patch('maintenance_mail_recovery.countries', return_value={'expired': 'US'}):
            enqueue(mail)
        self.now = self.now.replace(day=14, minute=30)
        run(mail)
        self.assertFalse(self.bridge.sent)
        self.now = self.now.replace(minute=51)
        run(mail)
        run(mail)
        self.assertEqual(1, len(self.bridge.sent))
        self.assertEqual(0, len(self.requests))
        replacement = self.service.ledger.queue(('dispatching',))[0]
        self.assertNotEqual(old, replacement['batch'])
        self.service.ledger.result(replacement['id'], 'dispatching', dict(state='confirmed', member_coupon_id=1), self.now)
        self.assertEqual([], list(mail.candidates(self.now, self.now.replace(day=8))))
        run(mail)
        run(mail)
        self.assertEqual([replacement['batch']], [r['request_id'] for r in self.requests])
        self.assertEqual(1, len(self.bridge.sent))
        self.assertEqual(0, mail.outbox.state(self.now)['today'])

    def test_recovery_queue_worker_protects_pending_registration_and_never_replays_unknown_grant(self):
        from maintenance_mail_recovery import enqueue
        mail, channel = self.recovery_mail()
        self.approved_notice('pending')
        with self.db() as db:
            db.execute("UPDATE maintenance_entries SET state='pending_register',job_id='job'")
        self.admin.reminder_registration = lambda row: 'pending_register'
        with patch('maintenance_mail_recovery.APPROVED', self.recovery_digest()), \
                patch('maintenance_mail_recovery.countries', return_value={'pending': 'US'}):
            enqueue(mail)
        self.assertEqual([], self.service.reminder_mail._grants('register'))
        def timeout(*args):
            self.bridge.sent.append(args)
            raise TimeoutError()
        self.bridge.grant = timeout
        with patch.dict('os.environ', FS_CUSTOMER_MAINTENANCE_DISPATCH='1'), patch.object(mail, 'run'), \
                patch.object(self.service.reminder_mail, 'run'), patch.object(self.service.mid, 'run'):
            self.service.notify_coupon_email()
            self.service.notify_coupon_email()
        self.assertEqual(1, len(self.bridge.sent))
        self.assertEqual(1, len(self.service.ledger.queue(('unknown',))))
        self.assertEqual(0, len(self.requests))

    def test_mail_worker_logs_each_step_even_when_recovery_and_coupon_notification_fail(self):
        with patch.dict('os.environ', FS_CUSTOMER_MAINTENANCE_DISPATCH='1'), \
                patch('maintenance_mail_recovery.run', side_effect=sqlite3.OperationalError('database is locked')), \
                patch.object(self.service.coupon_mail, 'run', side_effect=OSError), \
                patch.object(self.service.reminder_mail, 'run', return_value=None) as reminder, \
                patch.object(self.service.mid, 'run', return_value=None) as mid, self.assertLogs('maintenance_service') as logs:
            self.service.notify_coupon_email()
        reminder.assert_called_once_with()
        mid.assert_called_once_with(dispatch=True)
        self.assertIn('recovery failed: OperationalError: database is locked', logs.output[0])
        self.assertIn('coupon failed: OSError', logs.output[1])
        self.assertIn('reminder completed', logs.output[2])
        self.assertIn('mid completed', logs.output[3])

    def test_original_coupon_mail_and_reminders_read_the_linked_current_customer(self):
        from maintenance_email import SAMPLE
        from maintenance_mail_recovery import queue

        issued = self.record_coupon_for_email('legacy', self.now - timedelta(days=2), SAMPLE)
        pending = self.record_coupon_for_email('unregistered', self.now - timedelta(days=2), SAMPLE,
                                               state='pending_register')
        before = list(self.service.coupon_mail.candidates(self.now))
        self.assertEqual({issued, pending}, {row['batch'] for row, _, _ in before})
        with self.db() as db:
            for old, current in [('legacy', 'primary'), ('unregistered', 'primary-unregistered')]:
                body = dict(tier='high', amount_usd='500', email=f'{old.upper()}@example.invalid',
                            identity_link=dict(source_customer_ids=[old, current]))
                db.execute('UPDATE maintenance_customers SET customer_id=?, body=? WHERE customer_id=?',
                           (current, json.dumps(body, separators=(',', ':')), old))

        after = list(self.service.coupon_mail.candidates(self.now))
        self.assertEqual({(issued, 'legacy'), (pending, 'unregistered')},
                         {(row['batch'], row['customer_id']) for row, _, _ in after})
        self.assertEqual([issued], [row['batch'] for row in self.service.reminder_mail._grants('expiry')])
        self.assertEqual([pending], [row['batch'] for row in self.service.reminder_mail._grants('register')])
        with self.db() as db:
            db.execute('CREATE TABLE maintenance_recovery_20261212 (batch TEXT, fingerprint TEXT, country TEXT, '
                       'due REAL, done INTEGER)')
            db.execute("INSERT INTO maintenance_recovery_20261212 VALUES (?,'fp','US',0,0)", (issued,))
        row, = queue(self.service.ledger)
        self.assertEqual((issued, 'legacy'), (row['batch'], row['customer_id']))

    def test_mid_late_snapshot_waits_and_resumes_on_the_next_run(self):
        mid = self.mid_fixture([('control-2', '490')])
        self.admin.reminder_orders = lambda *args: {}
        current = self.source.current
        self.source.current -= timedelta(days=1)
        with self.assertLogs('maintenance_mid', level='INFO') as logs:
            result = mid.run()
        self.assertEqual('waiting_for_user_analysis', result)
        self.assertTrue(all(line.startswith('INFO:') for line in logs.output))
        self.assertIn('2026-12-04', logs.output[-1])
        self.assertIn('2026-12-05', logs.output[-1])
        self.assertEqual([], self.service.ledger.queue(('reviewing', 'issued')))
        self.source.current = current
        self.source.revision = '2'
        self.assertNotEqual('waiting_for_user_analysis', mid.run())
        self.assertEqual(1, sum(row['enrolled'] for row in mid.effects('2026-12-05', 'realized')['items']))

    def test_recovery_queue_rechecks_suppression_usage_and_identity_before_grant(self):
        from maintenance_mail_recovery import enqueue, run
        mail, channel = self.recovery_mail()
        used = self.approved_notice('used')
        for name in ('changed', 'blocked', 'recent'):
            self.approved_notice(name)
        with self.assertRaisesRegex(ValueError, 'approval_changed'):
            enqueue(mail)
        with patch('maintenance_mail_recovery.APPROVED', self.recovery_digest()), \
                patch('maintenance_mail_recovery.countries', return_value=dict.fromkeys(
                    ('used', 'changed', 'blocked', 'recent'), 'US')):
            enqueue(mail)
        with self.db() as db:
            db.execute("UPDATE maintenance_customers SET body='{}' WHERE customer_id='changed'")
        self.receipt_send(channel, 'other', self.now, address='recent@example.invalid')
        self.receipt_send(channel, 'old', self.now-timedelta(days=10), address='blocked@example.invalid',
                          events=[('bounce', self.now)])
        self.admin.logs = lambda *args: [dict(memberCoupon=dict(grant_batch_no=used))]
        self.admin.reminder_expiries = lambda batches: dict.fromkeys(batches, self.now-timedelta(days=1))
        run(mail)
        self.assertEqual(0, len(self.requests))
        self.assertEqual(0, len(self.bridge.sent))

    def recovery_digest(self):
        from maintenance_review import digest
        with self.db() as db:
            return digest(sorted([r['batch'], r['customer_id'], r['email'], r['dispatch_at'], self.terms]
                                 for r in db.execute('SELECT * FROM maintenance_entries')))

    def test_confirmed_manual_mail_history_uses_dispatch_time_only_in_the_authorized_cohort(self):
        from maintenance_contact_effects import refresh_contact_effects
        self.receipt_ledger()
        self.now = datetime(2026, 12, 12, 9, tzinfo=SH)
        self.source.current = self.now.replace(hour=0)
        first = datetime(2026, 11, 30, 10, tzinfo=SH)
        for name, days in [('before', -1), ('start', 0), ('end', 5), ('unapproved', 3), ('after', 6)]:
            at = first + timedelta(days=days)
            self.record_coupon_for_email(name, at, TEMPLATE)
            with self.db() as db:
                if name != 'unapproved':
                    db.execute("INSERT INTO maintenance_transitions VALUES(?,'ready','confirmed','admin',?,'{}')",
                               (name, at.isoformat()))
        self.source.orders = [dict(order('before-mail', 'start'), paid_at=(first - timedelta(hours=1)).isoformat()),
                              dict(order('after-mail', 'start'), paid_at=(first + timedelta(hours=1)).isoformat(),
                                   amount_usd='25', amount_rmb='175', status_format='已完成')]
        with patch('maintenance_mid_effects.audit_costs', return_value=({'after-mail': {'costCny': 70}}, {}, 'fixture')):
            refresh_contact_effects(self.service, self.service.facts(), self.now)
            refresh_contact_effects(self.service, self.service.facts(), self.now)
        effect = self.service.contact_effect_view(14, {'channel': 'email_history'})
        overall = effect['overall']
        self.assertEqual((5, 1, 1, '25.00', '15.00'), tuple(overall[k] for k in
                         ('people', 'returned', 'orders', 'paid_usd', 'gross_usd')))
        row = effect['summary']
        self.assertEqual((2, 1, '25.00', '15.00'), (row['samples'], row['returned'], row['paid_usd'], row['gross_usd']))
        self.assertEqual(0, self.service.email_funnel_view(7, {})['counts']['accepted'])
        self.assertEqual([], self.bridge.sent)

    def test_december_seventh_retry_joins_original_batch_in_effects_without_new_contact_or_send(self):
        ledger = self.receipt_ledger()
        self.create()
        self.now = datetime(2026, 12, 7, 10, tzinfo=SH)
        self.source.current = self.now.replace(hour=0)
        batch = 'FCSM_' + 'A'*32
        retry = 'FCSM_A251E7ABC93D147A65B52C4273DA1FE2'
        self.receipt_grant('customer-A', batch, self.now)
        with self.db() as db:
            db.execute("UPDATE maintenance_entries SET dispatch_day='2026-12-07' WHERE batch=?", (batch,))
        self.receipt_send(ledger, batch, self.now, state='rejected')
        sent = self.now + timedelta(hours=1)
        self.receipt_send(ledger, retry, sent, events=[('delivery', sent)])
        self.source.orders.extend([dict(order('before-retry'), paid_at=(sent - timedelta(minutes=5)).isoformat()),
                                   dict(order('after-retry'), paid_at=(sent + timedelta(hours=1)).isoformat(),
                                        amount_usd='42')])
        self.tick(8, run=False)
        self.service.update_effects()
        row = self.service.contact_effect_view(7, {'channel': 'email_auto'})['summary']
        self.assertEqual((1, 1, '42.00'), (row['samples'], row['returned'], row['paid_usd']))
        funnel = self.service.email_funnel_view(7, {})
        self.assertEqual((1, 1), (funnel['counts']['accepted'], funnel['counts']['delivered']))
        self.assertEqual([], self.bridge.sent)

    def test_automatic_mail_counts_valid_orders_after_contact_even_without_prior_order_history(self):
        ledger = self.receipt_ledger()
        self.create()
        batch = 'FCSM_' + '8'*32
        self.receipt_grant('customer-A', batch, self.now)
        self.receipt_send(ledger, batch, self.now)
        self.source.orders = [
            dict(order('first'), paid_at=(self.now + timedelta(hours=1)).isoformat(), amount_usd='25'),
            dict(order('late'), paid_at=(self.now + timedelta(days=8)).isoformat(), amount_usd='10'),
            dict(order('test'), paid_at=(self.now + timedelta(days=2)).isoformat(), test_order=True)]
        self.tick(10, run=False)
        with patch('maintenance_mid_effects.audit_costs', return_value=({}, {}, None)):
            self.service.update_effects()
        result = self.service.contact_effect_view(7, {'channel': 'email_auto'})
        row = result['summary']
        self.assertEqual((1, '35.00', 2, None), (row['returned'], row['paid_usd'], row['missing_cost_orders'], row['gross_usd']))
        self.assertEqual(0, result['mature_view']['summary']['returned'])

    def test_channels_overlap_and_later_whatsapp_is_counted_separately(self):
        store = Store(self.path.parent / 'auto-effects-store')
        self.path = store.path
        self.vip = VipMaintenance(store, clock=lambda: self.now)
        self.service = Maintenance(store, source=self.source, admin=self.admin, bridge=self.bridge,
                                   config_path=self.path.with_name('segments.json'), clock=lambda: self.now)
        self.source.orders.append(order('b', 'customer-B', 101, 'b@example.invalid'))
        ledger = self.receipt_ledger()
        self.create(owner='admin')
        controller = TrackingController(self.path.parent / 'auto-effects', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance, controller.vip = self.service, self.vip
        case = self.service.customer_view('customer-A')['case']['case_id']
        controller.post('admin', dict(kind='hermes_customer_tracking', action='phase_feedback',
                        event='contacted', customer_id='customer-A', case_id=case, channel='email',
                        contacted_at=self.now.isoformat(), request_id='5'*32))
        at = self.now + timedelta(hours=2)
        batch = 'FCSM_' + 'A'*32
        self.receipt_grant('customer-A', batch, at)
        self.receipt_send(ledger, batch, at)
        batch_b = 'FCSM_' + 'B'*32
        self.receipt_grant('customer-B', batch_b, at)
        self.receipt_send(ledger, batch_b, at, address='b@example.invalid')
        self.now = at + timedelta(hours=1)
        case_b = self.service.customer_view('customer-B')['case']['case_id']
        controller.post('admin', dict(kind='hermes_customer_tracking', action='phase_feedback',
                        event='contacted', customer_id='customer-B', case_id=case_b, channel='whatsapp',
                        contacted_at=self.now.isoformat(), request_id='6'*32))
        effect_query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_contact_effect'], days=['7'])
        funnel_query = dict(effect_query, view=['phase_email_funnel'])
        self.service.update_effects()
        self.assertEqual(0, controller.get('admin', effect_query)[1]['email_auto_whatsapp_followup'])
        immature = controller.get('admin', funnel_query)[1]
        self.assertEqual((0, 0), (immature['counts']['accepted'], immature['email_auto_whatsapp_followup']))
        weekly = controller.get('admin', dict(funnel_query, period=['week']))[1]
        self.assertEqual((2, 1), (weekly['counts']['accepted'], weekly['email_auto_whatsapp_followup']))
        paid = (at + timedelta(days=3)).isoformat()
        self.source.orders.extend([dict(order('return-a'), paid_at=paid),
                                   dict(order('return-b', 'customer-B', 101, 'b@example.invalid'), paid_at=paid)])
        self.tick(9, run=False)
        self.service.update_effects()
        result = controller.get('admin', effect_query)[1]
        self.assertEqual({'email': 1, 'email_auto': 2, 'whatsapp': 1},
                         {row['channel']: row['returned'] for row in result['items']})
        self.assertEqual(2, result['summary']['mature'])
        auto = controller.get('admin', dict(effect_query, channel=['email_auto']))[1]
        self.assertEqual(2, auto['summary']['returned'])
        self.assertEqual(1, auto['email_auto_whatsapp_followup'])
        self.assertEqual(3, len(auto['channels']))
        self.assertEqual(2, auto['summary']['measured'])
        self.assertEqual(2, auto['reach']['email_auto']['people'])
        # A rollback reader strips samples and email, then forwards remaining metadata.
        with self.db() as db:
            cached = json.loads(db.execute('SELECT body FROM maintenance_contact_outcomes WHERE days=7').fetchone()[0])
        for private in ('samples', 'email'):
            cached.pop(private)
        self.assertNotIn('customer-A', json.dumps(cached))
        self.assertNotIn('customer-A', json.dumps(auto))
        self.assertEqual(2, auto['reach']['email_auto']['coupon_people'])
        self.assertEqual(1, auto['reach']['whatsapp']['people'])
        self.assertEqual(1, auto['reach']['email']['people'])
        empty = controller.get('admin', dict(effect_query, start_week=['2026-10-26']))[1]
        self.assertEqual({}, empty['reach'])
        self.assertEqual(1, controller.get('admin', funnel_query)[1]['email_auto_whatsapp_followup'])
        self.assertEqual(2, controller.get('admin', dict(effect_query, days=['14']))[1]['summary']['observing'])

    def test_automatic_email_funnel_uses_mature_sends_unique_people_and_the_exact_coupon_batch(self):
        ledger = self.receipt_ledger()
        entry = self.create()
        at = self.now + timedelta(hours=2)
        paid = at + timedelta(hours=6)
        batch, other, rejected = ('FCSM_' + prefix*32 for prefix in ('A', 'B', 'C'))
        self.receipt_grant('customer-A', batch, at)
        with self.db() as db:
            for alternate in (other, rejected):
                db.execute("""INSERT INTO maintenance_entries
                              (id,event_id,customer_id,email,rule_id,rule_version,rule_body,state,created_at,dispatch_at,batch)
                              SELECT ?,event_id,customer_id,email,?,rule_version,rule_body,state,created_at,dispatch_at,?
                              FROM maintenance_entries WHERE id=?""", (alternate, alternate, alternate, entry['id']))
            db.executemany('INSERT INTO maintenance_transitions VALUES (?,?,?,?,?,?)',
                           [(entry['id'], 'dispatching', 'pending_register', 'fixture', self.now.isoformat(), '{}'),
                            (entry['id'], 'pending_register', 'issued', 'fixture', (at + timedelta(days=1)).isoformat(), '{}')])
        self.receipt_send(ledger, batch, at, events=[
            ('delivery', at), ('open', at + timedelta(hours=1)), ('open', at + timedelta(hours=2)),
            ('click', at + timedelta(days=1)),
        ])
        self.receipt_send(ledger, other, at, events=[
            ('delivery', at), ('open', at + timedelta(hours=1)), ('click', at + timedelta(days=8)),
        ])
        self.receipt_send(ledger, rejected, at, state='rejected')
        self.receipt_send(ledger, 'standalone', at)
        controller = TrackingController(self.path.parent / 'email-funnel', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_email_funnel'])
        previous = self.now
        self.now = at + timedelta(days=1, hours=1)
        _, weekly = controller.get('admin', dict(query, days=['7'], period=['week']))
        self.assertEqual('2026-10-12', weekly['week'])
        self.assertEqual((2, 2, 1, 2), (weekly['counts']['accepted'], weekly['counts']['delivered'],
                                        weekly['counts']['clicked'], weekly['observing']))
        self.assertEqual(1, weekly['accepted_people'])
        self.assertEqual('partial', weekly['status'])
        self.source.orders.append(dict(order('paid-with-coupon'), paid_at=paid.isoformat(), amount_usd='25.50'))
        self.admin.logs = lambda start, stop: [
            dict(order_no='paid-with-coupon', use_time=paid.isoformat(), memberCoupon={'grant_batch_no': batch})
        ] if start <= paid < stop else []
        earlier_cutoff = self.source.current
        self.source.current = self.now.replace(hour=0, minute=0)
        self.source.revision = str(int(self.source.revision) + 1)
        self.service.update_effects()
        _, weekly = controller.get('admin', dict(query, days=['7'], period=['week']))
        self.assertEqual('ready', weekly['status'])
        self.assertEqual(1, weekly['counts']['coupon_paid'])
        self.source.current, self.now = earlier_cutoff, previous
        self.tick(10, run=False)
        self.service.update_effects()
        with self.assertRaises(PermissionError):
            controller.get('guest', query)
        _, result = controller.get('admin', dict(query, days=['7']))
        self.assertEqual('ready', result['status'])
        self.assertEqual(dict(accepted=2, delivered=2, opened=1, clicked=1, pending_register=1,
                              registered=1, coupon_paid=1), result['counts'])
        self.assertEqual(0, result['coupon_paid_missing'])
        _, result = controller.get('admin', query)
        self.assertEqual(0, result['counts']['accepted'])
        self.assertEqual(2, result['observing'])
        _, outside = controller.get('admin', dict(query, days=['7'], start_week=['2026-10-19']))
        self.assertEqual(0, outside['counts']['accepted'])
        self.tick(5, run=False)
        self.service.update_effects()
        _, longer = controller.get('admin', query)
        self.assertEqual(1, longer['counts']['clicked'])

    def test_email_funnel_includes_mid_receipts_without_counting_experiment_payments_as_missing(self):
        ledger = self.receipt_ledger()
        self.create()
        at = self.now + timedelta(hours=2)
        delivered = [('delivery', at), ('open', at + timedelta(minutes=5))]
        high_batch = 'FCSM_' + 'A' * 32
        self.receipt_grant('customer-A', high_batch, at)
        self.receipt_send(ledger, high_batch, at, events=delivered)
        mid_batch = self.record_coupon_for_email('mid-fixture', at, {})
        with self.db() as db:
            db.execute('UPDATE maintenance_events SET body=? WHERE id=?',
                       (json.dumps(dict(tier='mid', origin='mid', stage='silent', config_version=0)), 'mid-fixture'))
            db.execute('UPDATE maintenance_entries SET rule_id=? WHERE id=?', ('mid-lost', 'mid-fixture'))
            db.execute('INSERT INTO maintenance_mid_enrollments VALUES(?,?,?,?,?,?,?)',
                       ('fixture', 'mid-fixture', at.isoformat(), '200-499', 'silent', 'treatment', 'mid-fixture'))
        self.receipt_send(ledger, mid_batch, at, address='mid-fixture@example.invalid', events=delivered)
        controller = TrackingController(self.path.parent / 'mid-funnel', lambda user: user == 'admin', auto_start=False)
        controller.maintenance = self.service
        query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_email_funnel'], days=['7'])

        self.tick(1, run=False)
        self.service.update_effects()
        _, weekly = controller.get('admin', dict(query, period=['week']))
        self.assertEqual((2, 2, 2), tuple(weekly['counts'][step] for step in ('accepted', 'delivered', 'opened')))
        self.assertEqual({'accepted': 1, 'delivered': 1}, weekly['mid_counts'])
        self.assertEqual((0, 1, 'ready'), (weekly['coupon_paid_missing'], weekly['coupon_paid_excluded_mid'], weekly['status']))
        _, observing = controller.get('admin', query)
        self.assertEqual((0, 2), (observing['counts']['accepted'], observing['observing']))

        self.tick(8, run=False)
        self.service.update_effects()
        _, mature = controller.get('admin', query)
        self.assertEqual((2, 2), (mature['counts']['accepted'], mature['counts']['delivered']))
        self.assertEqual({'accepted': 1, 'delivered': 1}, mature['mid_counts'])
        self.assertEqual((0, 1, 'ready'), (mature['coupon_paid_missing'], mature['coupon_paid_excluded_mid'], mature['status']))
        _, mid = controller.get('admin', dict(query, tier=['mid']))
        self.assertEqual((1, 1, 1), (mid['counts']['accepted'], mid['counts']['delivered'], mid['coupon_paid_excluded_mid']))
        _, high = controller.get('admin', dict(query, tier=['high']))
        self.assertEqual((1, 1, 0), (high['counts']['accepted'], high['counts']['delivered'], high['coupon_paid_excluded_mid']))
        effect = dict(query, view=['phase_contact_effect'], channel=['email_auto'])
        _, contacts = controller.get('admin', effect)
        self.assertEqual(['high'], [row['tier'] for row in contacts['items']])
        with self.assertRaisesRegex(ValueError, 'maintenance_contact_effect_query'):
            controller.get('admin', dict(effect, tier=['mid']))
        with patch('maintenance_email._coupon_receipt_db', side_effect=OSError):
            _, fallback = controller.get('admin', query)
            self.assertEqual(('partial', 1, None),
                             (fallback['status'], fallback['counts']['accepted'], fallback['mid_counts']))
            _, unavailable = controller.get('admin', dict(query, tier=['mid']))
            self.assertEqual(('unavailable', None), (unavailable['status'], unavailable['counts']))

    def test_daily_whatsapp_ranks_ultra_then_expiry_and_caps_across_exports(self):
        ledger = self.receipt_ledger()
        self.source.orders = [dict(order(str(i), 'c'+str(i), 100+i, f'c{i}@example.invalid'),
                                   amount_usd='5000' if i==21 else '700') for i in range(22)]
        self.rule()
        self.service.save_rule('admin', dict(id='ultra', expected_version=0, tier='ultra', stage='silent',
            customer_type='new', enabled=True, priority=0, daily_quota=1, coupon_id=123, alert=True, owner=None))
        self.tick()
        self.tick(2, run=False)
        self.service.advance(self.service.facts(), {'version':0, 'stages':{'1327':[14,30,60]}, 'tiers':{}})
        expiry = {}
        for i in range(22):
            batch = 'FCSM_' + f'{i:032X}'
            self.receipt_grant(f'c{i}',batch,self.now)
            self.receipt_send(ledger,batch,self.now,address=f'c{i}@example.invalid')
            expiry[batch] = self.now + timedelta(days=4,hours=i)
        self.now += timedelta(hours=73)
        self.admin.reminder_expiries = lambda batches: expiry
        self.admin.reminder_orders = lambda *a: {}
        def verified(rows, at):
            for row in rows:
                row.update(channel='whatsapp', phone_status='verified')
        with patch.object(self.service.outreach,'enrich',verified):
            def selected():
                return [r['customer_id'] for r in self.service.recommendations(None, export=True,
                    filters={'email_auto_filter':'whatsapp_72h'})['items']]
            ids = selected()
            self.assertEqual(20,len(ids))
            self.assertEqual(['c21','c0','c1'],ids[:3])
            self.admin.reminder_orders = lambda *a: {'c0@example.invalid':int(self.now.timestamp())}
            self.assertEqual([cid for cid in ids if cid!='c0'],selected())

    def test_whatsapp_uses_original_coupon_from_72_hours_until_expiry_and_rechecks_orders(self):
        ledger = self.receipt_ledger()
        self.create()
        batch = 'FCSM_' + 'C'*32
        at = self.now
        self.receipt_grant('customer-A', batch, at)
        self.receipt_send(ledger, batch, at, events=[('open', at)])
        self.admin.reminder_orders = lambda *a: {}
        self.admin.reminder_expiries = lambda batches: {batch: at + timedelta(days=7)}
        self.admin.contact_orders = lambda *a: [dict(order_no='a', email='buyer@example.net', site_id='266',
            gid='1327', paytime='2026-10-01T12:00:00+08:00', telephone='020 7946 0958', country_code='GB')]
        def follow():
            return self.service.recommendations(None, export=True, filters={'email_auto_filter':'whatsapp_72h'})['items']
        self.now = at + timedelta(hours=72) - timedelta(seconds=1)
        self.assertEqual([], follow())
        self.now += timedelta(seconds=1)
        row, = follow()
        self.assertEqual(('whatsapp', False, 'confirmed'), (row['channel'], row['manual_eligible'], row['coupon_status']))
        self.assertIn('coupon', row['body'])
        self.source.orders.append(dict(order('earlier-alias', 'customer-B', 101, 'BUYER@example.net'),
                                       amount_usd='1', paid_at='2026-10-01T10:00:00+08:00'))
        self.tick(run=False)
        row, = follow()
        self.assertEqual('customer-A', row['customer_id'])
        case_id = self.service.customer_view('customer-A')['case']['case_id']
        self.insert_case('a' * 32)
        self.tick(1)
        self.service.resolve_case('admin', dict(customer_id='customer-B', case_id=case_id, request_id='alias-case'))
        row, = follow()
        self.assertEqual(case_id, self.service.customer_view(row['customer_id'])['case']['case_id'])
        self.admin.reminder_orders = lambda *a: {'buyer@example.net': int(self.now.timestamp())}
        self.assertEqual([], follow())
        self.admin.reminder_orders = lambda *a: {}
        self.receipt_grant('customer-A', batch, at, state='pending_register')
        self.admin.reminder_expiries = lambda batches: {}
        self.assertEqual('pending_register', follow()[0]['coupon_status'])
        self.admin.reminder_expiries = lambda batches: dict.fromkeys(batches, at + timedelta(days=8))
        row, = follow()
        self.assertEqual('confirmed', row['coupon_status'])
        self.assertNotIn('signing up', row['body'])
        self.receipt_grant('customer-A', batch, at)
        self.now = at + timedelta(days=7)
        self.assertEqual(1, len(follow()))
        self.now = at + timedelta(days=8)
        self.assertEqual([], follow())
        self.assertFalse(self.bridge.sent)

    def test_outreach_filters_latest_automatic_email_at_the_48_hour_boundary(self):
        ledger = self.receipt_ledger()
        entry = self.create()
        controller = TrackingController(self.path.parent / 'email-outreach', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        query = dict(kind='hermes_customer_tracking', action='phase_outreach_list', limit=10)

        def outreach(**filters):
            return self.complete_maintenance_read(controller, 'admin', dict(query, **filters))[1]['items']

        older, latest = 'FCSM_' + 'D'*32, 'FCSM_' + 'E'*32
        sent_at = self.now - timedelta(hours=48)
        self.receipt_grant('customer-A', latest, sent_at)
        never, = outreach()
        self.assertEqual(dict(status='not_sent', sent_at=None), never['email_auto'])
        with self.db() as db:
            db.execute("""INSERT INTO maintenance_entries
                          (id,event_id,customer_id,email,rule_id,rule_version,rule_body,state,created_at,dispatch_at,batch)
                          SELECT ?,event_id,customer_id,email,?,rule_version,rule_body,state,created_at,dispatch_at,?
                          FROM maintenance_entries WHERE id=?""", (older, older, older, entry['id']))
        earlier = sent_at - timedelta(hours=2)
        self.receipt_send(ledger, older, earlier, events=[('click', earlier)])
        self.receipt_send(ledger, latest, sent_at)
        present = self.now
        self.now = present - timedelta(seconds=1)
        self.assertEqual([], outreach(email_auto_filter='unopened_48h'))
        self.now = present
        row, = outreach(email_auto_filter='unopened_48h')
        self.assertEqual('sent_unopened', row['email_auto']['status'])
        self.assertEqual(sent_at, datetime.fromisoformat(row['email_auto']['sent_at']))
        self.assertEqual([], outreach(email_auto_filter='clicked'))
        self.assertEqual('unopened_48h', outreach(email_auto_filter='priority')[0]['email_auto']['priority_reason'])

        with ledger.connect() as db:
            db.execute('INSERT INTO events VALUES (?,?,?,?,?)',
                       ('latest-open', 'mamba-' + latest, 'buyer@example.net', 'open', int(self.now.timestamp())))
        self.assertEqual('opened', outreach()[0]['email_auto']['status'])
        self.assertEqual([], outreach(email_auto_filter='unopened_48h'))
        with ledger.connect() as db:
            db.execute('INSERT INTO events VALUES (?,?,?,?,?)',
                       ('latest-click', 'mamba-' + latest, 'buyer@example.net', 'click', int(self.now.timestamp())))
        self.assertEqual('clicked', outreach(email_auto_filter='clicked')[0]['email_auto']['status'])
        with ledger.connect() as db:
            db.execute('INSERT INTO external_suppressions VALUES (?,?,?,?)',
                       ('buyer@example.net', 'mamba_unsubscribe', 'mamba_contact', self.now.timestamp()))
        self.assertEqual([], outreach())
        self.assertEqual([], outreach(email_auto_filter='priority'))
        self.assertEqual([], outreach(email_auto_filter='clicked'))

    def test_suppressed_mailboxes_never_enter_list_or_export_even_with_verified_whatsapp(self):
        ledger = self.receipt_ledger()
        self.create()
        self.receipt_grant('customer-A', 'FCSM_' + 'F'*32, self.now)
        self.admin.contact_orders = lambda *a: [dict(order_no='a', email='buyer@example.net', site_id='266',
            gid='1327', paytime='2026-10-01T12:00:00+08:00', telephone='020 7946 0958', country_code='GB')]
        controller = TrackingController(self.path.parent / 'suppressed-outreach', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        for reason in ('mamba_unsubscribe', 'list_unsubscribe', 'link_unsubscribe', 'spam_complaint','mamba_blacklist'):
            with ledger.connect() as db:
                db.execute('DELETE FROM external_suppressions')
                db.execute('INSERT INTO external_suppressions VALUES (?,?,?,?)',
                           ('buyer@example.net', reason, 'mamba_callback', self.now.timestamp()))
            for action in ('phase_outreach_list','phase_outreach_export'):
                query = dict(kind='hermes_customer_tracking', action=action, limit=10)
                self.assertEqual([], self.complete_maintenance_read(controller, 'admin', query)[1]['items'])
        with ledger.connect() as db:
            db.execute('DELETE FROM external_suppressions')
        request = dict(kind='hermes_customer_tracking',action='phase_stop_contact',customer_id='customer-A',sources=[],
                       expected_email='buyer@example.net')
        with patch('maintenance_email.channel',return_value=ledger):
            for _ in range(2):
                self.assertTrue(controller.post('admin',dict(request))[1]['stopped'])
        from maintenance_email import read_coupon_activity
        self.assertIn('buyer@example.net',read_coupon_activity(suppressions=True)['suppressed'])
        self.assertEqual([], self.complete_maintenance_read(controller,'admin',query)[1]['items'])

    def test_recovered_email_uses_order_at_acceptance_but_payment_matches_original_coupon(self):
        from maintenance_email import MambaOutbox

        store = Store(self.path.parent / 'recovered-effects-store')
        self.path = store.path
        self.vip = VipMaintenance(store, clock=lambda: self.now)
        self.service = Maintenance(store, source=self.source, admin=self.admin, bridge=self.bridge,
                                   config_path=self.path.with_name('segments.json'), clock=lambda: self.now)
        ledger = self.receipt_ledger()
        self.create(owner='admin')
        batch = 'FCSM_' + '8'*32
        self.receipt_grant('customer-A', batch, self.now)
        dispatched = self.now
        accepted = self.now + timedelta(hours=2)
        purchase = dict(order('before-acceptance'), paid_at=(accepted - timedelta(hours=1)).isoformat())
        invalid = dict(order('invalid-before-acceptance', valid=False), paid_at=(accepted - timedelta(minutes=30)).isoformat())
        other_game = dict(order('other-game-before-acceptance'), gid='99',
                          paid_at=(accepted - timedelta(minutes=15)).isoformat())
        self.source.orders.extend([purchase, invalid, other_game])
        with patch('maintenance_email.time', return_value=accepted.timestamp()), patch.object(
            ledger, 'read', return_value=dict(mamba=dict(secret='fixture', from_email='sender@example.invalid',
                from_name='FS', reply_to='reply@example.invalid'))
        ), patch.object(ledger, 'sender', return_value=(200, dict(
            batch_id='recovered-provider', status='all_success', total_accepted_recipients=1
        ))):
            state = MambaOutbox(lambda: ledger).send(dict(batch=batch, email='buyer@example.net'),
                dict(revision='fixture', subject='Coupon', html='Coupon'), dispatched)
        self.assertEqual('accepted', state)
        controller = TrackingController(self.path.parent / 'recovered-effect-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance, controller.vip = self.service, self.vip
        case = self.service.customer_view('customer-A')['case']['case_id']
        self.now = accepted + timedelta(hours=1)
        request = '9'*32
        status, _ = controller.post('admin', dict(kind='hermes_customer_tracking', action='phase_feedback',
            event='contacted', channel='whatsapp', customer_id='customer-A', case_id=case,
            contacted_at=self.now.isoformat(), request_id=request))
        self.assertEqual(200, status)
        with self.db() as db:
            event = json.loads(db.execute('SELECT payload FROM vip_events WHERE request_id=?', (request,)).fetchone()[0])
        self.assertEqual('admin:266:a', event['contact_snapshot']['last_order_key'])
        paid = dict(order('paid-with-original'), paid_at=(accepted + timedelta(days=3)).isoformat(), amount_usd='25.50')
        self.source.orders.append(paid)
        self.admin.logs = lambda start, end: [
            dict(order_no=paid['order_no'], use_time=paid['paid_at'], memberCoupon={'grant_batch_no': batch})
        ] if start <= datetime.fromisoformat(paid['paid_at']) < end else []
        self.tick(10, run=False)
        self.service.update_effects()
        query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_contact_effect'], days=['7'])
        result = controller.get('admin', query)[1]
        paid_by_channel = {row['channel']: row['paid_usd'] for row in result['channels']}
        self.assertEqual('25.50', paid_by_channel.get('email_auto', '0.00'))
        self.assertEqual('25.50', paid_by_channel['whatsapp'])
        self.assertEqual({'email_auto', 'whatsapp'}, set(paid_by_channel))
        self.assertEqual((1, 1, '525.50'), tuple(result['overall'][k] for k in ('people', 'returned', 'paid_usd')))
        self.assertEqual(1, result['email_auto_whatsapp_followup'])
        funnel = controller.get('admin', dict(query, view=['phase_email_funnel']))[1]
        self.assertEqual(1, funnel['counts']['coupon_paid'])

    def test_old_manual_email_and_whatsapp_snapshots_do_not_merge_distinct_purchase_cycles(self):
        store = Store(self.path.parent / 'historical-manual-contact-store')
        self.path = store.path
        self.vip = VipMaintenance(store, clock=lambda: self.now)
        self.service = Maintenance(store, source=self.source, admin=self.admin, bridge=self.bridge,
                                   config_path=self.path.with_name('segments.json'), clock=lambda: self.now)
        self.source.orders.append(order('b', 'customer-B', 101, 'b@example.invalid'))
        self.receipt_ledger()
        self.create(owner='admin')
        controller = TrackingController(self.path.parent / 'historical-manual-contact-auth',
                                        lambda user: user == 'admin', auto_start=False)
        controller.maintenance, controller.vip = self.service, self.vip
        initial = self.now
        customers = (('customer-A', 'whatsapp', 'a', 100, 'buyer@example.net'),
                     ('customer-B', 'email', 'b', 101, 'b@example.invalid'))
        for days in (0, 3):
            self.now = initial + timedelta(days=days)
            for customer, channel, key, uid, address in customers:
                if days:
                    self.source.orders.append(dict(order(key + '-repeat', customer, uid, address),
                        paid_at=(self.now - timedelta(hours=1)).isoformat(), amount_usd='50.00'))
                case = self.service.customer_view(customer)['case']['case_id']
                code, _ = controller.post('admin', dict(kind='hermes_customer_tracking', action='phase_feedback',
                    event='contacted', channel=channel, customer_id=customer, case_id=case,
                    contacted_at=self.now.isoformat(), request_id=f'{days:01x}{key * 31}'))
                self.assertEqual(200, code)
        self.now = initial
        self.tick(13, run=False)
        self.service.update_effects()
        result = self.service.contact_effect_view(7, dict(start_week='2026-10-19'))
        self.assertEqual({'whatsapp': 1, 'email': 1}, {row['channel']: row['mature'] for row in result['channels']})

    def test_unavailable_receipts_keep_last_complete_effects_and_funnel_or_wait_on_first_run(self):
        import maintenance_email as email

        with patch.object(email, 'CHANNEL_DIR', self.path.with_name('missing-mail')):
            self.service.update_effects()
            cold = self.service.contact_effect_view(7, {})
            self.assertEqual('waiting', cold['status'])
            self.assertIsNone(cold['summary'])
            self.assertTrue(cold['email_receipts_missing'])
            self.assertIsNone(self.service.email_funnel_view(7, {})['counts'])
        ledger = self.receipt_ledger()
        self.create()
        batch = 'FCSM_' + '7'*32
        at = self.now + timedelta(hours=1)
        self.receipt_grant('customer-A', batch, at)
        self.receipt_send(ledger, batch, at, events=[('delivery', at)])
        self.tick(10, run=False)
        self.service.update_effects()
        previous = self.service.contact_effect_view(7, {})
        funnel = self.service.email_funnel_view(7, {})
        self.assertEqual(1, previous['summary']['mature'])
        self.assertEqual(1, funnel['counts']['delivered'])
        self.tick(1, run=False)
        damaged = self.path.with_name('damaged-mail')
        damaged.mkdir()
        (damaged / 'tests.sqlite3').write_bytes(b'not a sqlite database')
        with patch.object(email, 'CHANNEL_DIR', damaged):
            self.service.update_effects()
            result = self.service.contact_effect_view(7, {})
            cached = self.service.email_funnel_view(7, {})
            self.assertTrue(result['email_receipts_missing'])
            self.assertEqual((previous['summary'], previous['updated_at']), (result['summary'], result['updated_at']))
            self.assertEqual('partial', cached['status'])
            self.assertTrue(cached['email_receipts_missing'])
            self.assertEqual(funnel['counts'], cached['counts'])
        self.service.update_effects()
        self.assertFalse(self.service.contact_effect_view(7, {})['email_receipts_missing'])

    def test_stock_recommendations_rank_before_limiting_and_confirm_only_displayed_ids(self):
        self.source.orders = [
            dict(order('late', 'customer-b', 101, 'b@example.net'), amount_usd='900'),
            dict(order('early', 'customer-a', 102, 'a@example.net'), amount_usd='400'),
            dict(order('same', 'customer-a', 102, 'a@example.net'),
                 amount_usd='250', paid_at='2026-10-02T01:00:00+13:00'),
            dict(order('next', 'customer-a', 102, 'a@example.net'),
                 amount_usd='250', paid_at='2026-10-02T01:00:00+08:00'),
        ]
        self.tick(20)
        self.service.save_rule('admin', dict(id='lost', expected_version=0, tier='high', stage='lost',
            customer_type='new', enabled=True, priority=0, daily_quota=50, coupon_id=123, alert=False, owner=None))
        self.service.update()
        result = self.service.recommendations(5)
        band = next(b for b in result['bands'] if (b['tier'], b['stage']) == ('high', 'lost'))
        first, second = band['items']
        self.assertEqual(2, band['pool_count'])
        self.assertEqual(['a@example.net', 'b@example.net'], [first['email'], second['email']])
        self.assertEqual((2, 74.17), (first['purchase_days'], first['score']))
        self.assertEqual(2, result['ready_count'])
        request = dict(ids=[first['id']], decision='confirmed', request_id='one-batch')
        receipt = self.service.decide_entries('admin', request)
        self.assertEqual({'changed': [first['id']], 'skipped': 0}, receipt)
        self.assertEqual(receipt, self.service.decide_entries('admin', request))
        self.assertEqual(dict(status='available', receipt=receipt),
                         self.service.decision_receipt('admin', request['request_id']))
        self.assertEqual(dict(status='unknown'), self.service.decision_receipt('another', request['request_id']))
        with self.assertRaisesRegex(ValueError, 'maintenance_request_conflict'):
            self.service.decide_entries('admin', dict(request, ids=[second['id']]))
        self.assertEqual([second['id']], [row['id'] for row in self.service.queue_view('ready')['items']])

    def test_stock_respects_rule_quota_and_band_backlog_across_daily_runs(self):
        self.source.orders = [
            dict(order(f'order-{i:02d}', f'c-{i:02d}', 100+i, f'person-{i:02d}@example.net'), amount_usd='750')
            for i in range(18)
        ]
        self.tick(20)
        self.service.save_rule('admin', dict(id='lost', expected_version=0, tier='high', stage='lost',
            customer_type='new', enabled=True, priority=0, daily_quota=6, coupon_id=123, alert=False, owner=None))
        self.service.update()
        first = self.service.queue_view('ready')['items']
        self.assertEqual(6, len(first))
        self.assertEqual([f'person-{i:02d}@example.net' for i in range(5)],
                         [item['email'] for band in self.service.recommendations(5)['bands'] for item in band['items']])
        self.service.update()
        self.assertEqual(6, len(self.service.queue_view('ready')['items']))
        self.tick(1)
        ready = self.service.queue_view('ready')['items']
        self.assertEqual(10, len(ready))
        self.assertTrue({row['id'] for row in first} <= {row['id'] for row in ready})
        removed = next(row['id'] for row in first if row['email'] == 'person-00@example.net')
        self.service.decide_entries('admin', dict(ids=[removed], decision='removed', request_id='remove-stock'))
        self.tick(1)
        ready = self.service.queue_view('ready')['items']
        self.assertEqual([f'person-{i:02d}@example.net' for i in range(1, 11)], sorted(row['email'] for row in ready))

    def stock_waiting_for_review(self, count):
        orders = [
            dict(order(f'order-{i:02d}', f'c-{i:02d}', 100+i, f'person-{i:02d}@example.net'), amount_usd='750')
            for i in range(25)
        ]
        self.source.orders = orders[:count]
        self.tick(20)
        self.service.save_rule('admin', dict(id='lost', expected_version=0, tier='high', stage='lost',
            customer_type='new', enabled=True, priority=0, daily_quota=50,
            coupon_id=123, alert=False, owner=None))
        self.service.advance(self.service.facts(), load_config(self.service.config_path)[0])
        self.assertEqual(count, len(self.service.queue_view('review')['items']))
        return orders

    def test_stock_fills_slots_behind_customers_deferred_for_recent_coupons(self):
        for deferred in (9, 10):
            with self.subTest(deferred=deferred):
                self.setUp()
                orders = self.stock_waiting_for_review(deferred)
                grants = {100+i: dict(self.grant(100+i), member_id=100+i,
                    start_time=(self.now-timedelta(days=29, hours=23)).isoformat())
                    for i in range(deferred)}
                self.admin.grants = lambda uid: [grants[int(uid)]] if int(uid) in grants else []
                self.service.update()
                review = self.service.queue_view('review')['items']
                self.assertEqual(deferred, len(review))
                self.assertEqual({('defer', 'manual_coupons')},
                                 {(row['result']['decision'], row['result']['reason']) for row in review})

                self.source.orders = orders[:deferred+6]
                recent = orders[deferred]
                grants[recent['uid']] = dict(self.grant(200), member_id=recent['uid'])
                self.admin.coupons = [list(grants.values())]
                self.tick(1, run=False)
                self.service.advance(self.service.facts(), load_config(self.service.config_path)[0])
                waiting = self.service.queue_view('review')['items']
                original = {row['id'] for row in review}
                self.assertEqual(5, sum(row['id'] not in original for row in waiting))
                self.assertTrue(original.issubset(row['id'] for row in waiting))
                self.assertNotIn(recent['customer_id'], {row['customer_id'] for row in waiting})

                self.service.update()
                ready = self.service.queue_view('ready')['items']
                self.assertEqual(deferred+5, len(ready))
                self.assertTrue(original.issubset(row['id'] for row in ready))
                self.assertEqual([], self.bridge.sent)

    def test_stock_fills_slot_behind_pending_identity_and_rechecks_original_entry(self):
        orders = self.stock_waiting_for_review(10)
        conflict = dict(order('conflict', 'conflicting-customer', 999, orders[0]['email']), amount_usd='1')
        self.source.identities['conflicting-customer'] = 'different@example.net'
        self.source.orders.append(conflict)
        self.tick()
        blocked, = self.service.queue_view('review')['items']
        self.assertEqual(('pending_identity', 'email_conflict'),
                         (blocked['identity_status'], blocked['identity_reason']))
        self.assertEqual(9, len(self.service.queue_view('ready')['items']))

        self.source.orders = orders[:15] + [conflict]
        self.tick(1)
        waiting, = self.service.queue_view('review')['items']
        self.assertEqual(blocked['id'], waiting['id'])
        self.assertGreater(waiting['identity_checked_at'], blocked['identity_checked_at'])
        ready = self.service.queue_view('ready')['items']
        self.assertEqual(10, len(ready))
        self.assertEqual([orders[10]['customer_id']], [row['customer_id'] for row in ready
                         if row['customer_id'] not in {old['customer_id'] for old in orders[:10]}])

        self.source.orders = orders[:15]
        self.source.identities.clear()
        self.tick()
        self.assertEqual([], self.service.queue_view('review')['items'])
        self.assertIn(blocked['id'], [row['id'] for row in self.service.queue_view('ready')['items']])
        self.assertEqual([], self.bridge.sent)

    def test_stock_reserves_slots_for_first_reviews_and_does_not_duplicate_them(self):
        orders = self.stock_waiting_for_review(9)
        original = {row['id'] for row in self.service.queue_view('review')['items']}
        self.source.orders = orders
        self.tick(1, run=False)
        self.service.advance(self.service.facts(), load_config(self.service.config_path)[0])
        waiting = self.service.queue_view('review')['items']
        self.assertEqual(10, len(waiting))
        self.assertTrue(original.issubset(row['id'] for row in waiting))
        self.assertEqual(10, len({row['customer_id'] for row in waiting}))
        self.assertTrue(all(row['display']['state'] == 'first_review' for row in waiting))
        self.service.update()
        self.assertEqual(10, len(self.service.queue_view('ready')['items']))
        self.assertEqual([], self.bridge.sent)

    def test_stock_waits_for_the_current_completed_shanghai_observation(self):
        self.tick(20)
        self.service.save_rule('admin', dict(id='lost', expected_version=0, tier='high', stage='lost',
            customer_type='new', enabled=True, priority=0, daily_quota=1, coupon_id=123, alert=False, owner=None))
        self.now += timedelta(days=1)
        self.service.update()
        self.assertEqual([], self.service.queue_view('ready')['items'])
        self.source.current += timedelta(days=1)
        self.tick()
        self.assertEqual(['buyer@example.net'], [row['email'] for row in self.service.queue_view('ready')['items']])

    def test_private_outreach_excludes_recent_coupon_and_contact_but_returns_unentered_stock(self):
        self.receipt_ledger()
        self.source.orders = [
            dict(order(f'order-{i:02d}', f'c-{i:02d}', 100+i, f'person-{i:02d}@example.net'), amount_usd='750')
            for i in range(4)
        ]
        self.tick(20)
        self.service.save_rule('admin', dict(id='lost', expected_version=0, tier='high', stage='lost',
            customer_type='new', enabled=True, priority=0, daily_quota=2, coupon_id=123, alert=False, owner='admin'))
        self.service.update()
        linked = self.service.customer_view('c-00')['case']['case_id']
        with self.db() as db:
            record_event(db, '1'*32, linked, 'admin', dict(event='contacted', contacted_at=self.now.isoformat()),
                         self.now.isoformat())
        self.admin.coupons = [[dict(self.grant('23'), member_id=101)]]
        controller = TrackingController(self.path.parent / 'outreach-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        query = dict(kind='hermes_customer_tracking', action='phase_outreach_export', limit=10)
        with self.assertRaises(PermissionError):
            controller.post('viewer', query)
        view_query = dict(kind='hermes_customer_tracking', action='phase_recommendations')
        with self.assertRaises(PermissionError):
            controller.post('viewer', view_query)
        with self.assertRaises(ValueError):
            self.complete_maintenance_read(controller, 'admin', dict(query, limit=5))
        with self.assertRaisesRegex(ValueError, 'maintenance_decision_ids'):
            controller.post('admin', dict(kind='hermes_customer_tracking', action='phase_decide',
                                          ids='all', decision='confirmed', request_id='explicit-only', viewer='admin'))
        for action, fields in [('phase_decide', dict(ids=['opaque-entry'], decision='confirmed')),
                               ('phase_decision_receipt', {})]:
            with self.assertRaises(PermissionError):
                controller.post('admin', dict(kind='hermes_customer_tracking', action=action,
                    request_id='different-actor', viewer='another', **fields))
        response = self.complete_maintenance_read(controller, 'admin', query)[1]
        self.assertEqual('2026-11-02', response['week'])
        self.assertEqual(['person-02@example.net', 'person-03@example.net'],
                         [row['email'] for row in response['items']])
        self.assertTrue(all(row['source'] == 'stock' and row['purchase_days'] == 1
                            and 'owner' in row and 'last_contact_date' in row for row in response['items']))
        view = self.complete_maintenance_read(controller, 'admin', view_query)[1]
        self.assertEqual(0, view['ready_count'])

    def test_private_outreach_resolves_authorized_phone_and_customer_time(self):
        self.receipt_ledger()
        self.source.orders = [dict(order(), amount_usd='750')]
        self.tick(20)
        self.service.save_rule('admin', dict(id='lost', expected_version=0, tier='high', stage='lost',
            customer_type='new', enabled=True, priority=0, daily_quota=2, coupon_id=123, alert=False, owner='admin'))
        self.service.update()
        self.admin.contact_orders = lambda filters, limit: [
            dict(order_no='a', email='buyer@example.net', site_id='266', gid='1327',
                 paytime='2026-10-01T12:00:00+08:00', telephone='020 7946 0958', country_code='GB')
        ]
        controller = TrackingController(self.path.parent / 'contact-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        request = dict(kind='hermes_customer_tracking', action='phase_outreach_export', limit=10)
        row, = self.complete_maintenance_read(controller, 'admin', request)[1]['items']
        self.assertEqual(('+442079460958', 'GB', 'whatsapp', 'none'),
                         (row['phone'], row['country'], row['channel'], row['coupon_status']))
        self.assertEqual('2026-11-03T00:00+00:00', row['local_time'])
        self.assertEqual('暂无文案', row['body'])

    def test_outreach_handles_consent_conflicting_numbers_and_local_time(self):
        self.receipt_ledger()
        self.source.orders = [order(f'order-{i}', f'c-{i}', i+100, f'person-{i}@example.net') for i in range(4)]
        self.tick(2)
        def contact_rows(filters, limit):
            self.assertEqual(('order_no', 'IN', 'order-0,order-1,order-2,order-3'), filters[-1])
            self.assertIn(('site_id', '=', '266'), filters)
            self.assertIn(('gid', '=', '1327'), filters)
            return [
                dict(order_no=f'order-{i}', email=f'person-{i}@example.net', site_id=266, gid=1327,
                     paytime='2026-10-01 12:00:00', country_code=country, telephone=number)
                for i, country, number in [(0, 'US', ''), (1, 'GB', '02079460958'), (1, 'GB', '02079460959'),
                                            (2, 'ZZ', '123'), (3, 'FR', '33612345678')]
            ]
        self.admin.contact_orders = contact_rows
        self.service.outreach.path = ROOT / 'outreach-templates.example.json'
        rows = {row['customer_id']: row for row in self.service.recommendations(None, export=True)['items']}
        self.assertEqual(('no_consent', 'email', True),
                         (rows['c-0']['phone_status'], rows['c-0']['channel'], rows['c-0']['local_time_approximate']))
        self.assertEqual('Example only: FC 27 check-in', rows['c-0']['subject'])
        self.assertEqual(('conflict', '', 'email'), (rows['c-1']['phone_status'], rows['c-1']['phone'], rows['c-1']['channel']))
        self.assertEqual(('needs_review', '123'), (rows['c-2']['phone_status'], rows['c-2']['phone']))
        self.assertEqual('+33612345678', rows['c-3']['phone'])

    def test_outreach_exact_email_fallback_retries_429_and_sanitizes_failures(self):
        self.receipt_ledger()
        self.tick(2)
        observed = []
        sensitive = '02079460958'
        capture = io.StringIO()
        handler = logging.StreamHandler(capture)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        def contact_rows(filters, limit):
            observed.append(filters[-1])
            if len(observed) == 1:
                raise HTTPError('', 429, sensitive, {}, None)
            if len(observed) == 2:
                return []
            if len(observed) == 3:
                raise OSError(sensitive)
            return [dict(email='buyer@example.net', site_id=266, gid=1327, country_code='GB',
                         telephone=sensitive, paytime='2026-10-01 12:00:00')]
        self.admin.contact_orders = contact_rows
        failed, = self.service.recommendations(None, export=True)['items']
        self.assertEqual(['order_no', 'order_no', 'email'], [field for field, *_ in observed])
        self.assertEqual(('unavailable', '', 'email'), (failed['phone_status'], failed['phone'], failed['channel']))
        self.assertNotIn(sensitive, json.dumps(failed))
        self.admin.contact_orders = lambda filters, limit: [] if filters[-1][0] == 'order_no' else contact_rows(filters, limit)
        fetched, = self.service.recommendations(None, export=True)['items']
        self.assertEqual('+442079460958', fetched['phone'])
        self.assertNotIn(sensitive, capture.getvalue())

    def test_phase_feedback_counts_unique_whatsapp_customers_today(self):
        store = Store(self.path.parent / 'contact-store')
        self.path = store.path
        self.vip = VipMaintenance(store, clock=lambda: self.now)
        self.service = Maintenance(store, source=self.source, admin=self.admin, bridge=self.bridge,
                                   config_path=self.path.with_name('segments.json'), clock=lambda: self.now)
        self.create(owner='admin')
        controller = TrackingController(self.path.parent / 'daily-contact-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance, controller.vip = self.service, self.vip
        case = self.service.customer_view('customer-A')['case']['case_id']
        request = dict(kind='hermes_customer_tracking', action='phase_feedback', event='contacted',
                       customer_id='customer-A', case_id=case, channel='whatsapp',
                       contacted_at=self.now.isoformat())
        for request_id in ('1'*32, '2'*32):
            controller.post('admin', dict(request, request_id=request_id))
        self.assertEqual('whatsapp', self.service.customer_view('customer-A')['contacts'][-1]['channel'])
        self.assertEqual(dict(count=1, limit=20), self.service.group_view()['whatsapp_today'])

    def test_contact_effect_uses_first_recorded_contact_and_mature_covered_orders(self):
        store = Store(self.path.parent / 'effect-store')
        self.path = store.path
        self.vip = VipMaintenance(store, clock=lambda: self.now)
        self.service = Maintenance(store, source=self.source, admin=self.admin, bridge=self.bridge,
                                   config_path=self.path.with_name('segments.json'), clock=lambda: self.now)
        self.receipt_ledger()
        self.source.orders.append(order('baseline', 'customer-B', 101, 'baseline@example.net'))
        self.create(owner='admin')
        controller = TrackingController(self.path.parent / 'effect-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance, controller.vip = self.service, self.vip
        case = self.service.customer_view('customer-A')['case']['case_id']
        for request_id, channel in (('3'*32, 'whatsapp'), ('4'*32, 'email')):
            controller.post('admin', dict(kind='hermes_customer_tracking', action='phase_feedback',
                            event='contacted', customer_id='customer-A', case_id=case, channel=channel,
                            contacted_at=self.now.isoformat(), request_id=request_id))
        paid = (self.now + timedelta(days=3)).isoformat()
        self.source.orders.extend([
            dict(order('return'), paid_at=paid, amount_usd='25.50', amount_rmb='178.5', status_format='已完成'),
            dict(order('cancelled', valid=False), paid_at=paid, amount_usd='200.00'),
        ])
        self.tick(9, run=False)
        with patch('maintenance_mid_effects.audit_costs', return_value=({'return': {'costCny': 140}}, {}, 'fixture')):
            self.service.update_effects()
        query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_contact_effect'])
        with self.assertRaises(PermissionError):
            controller.get('guest', query)
        code, result = controller.get('admin', dict(query, days=['7']))
        self.assertEqual(200, code)
        self.assertEqual((1, 1, '25.50'), (result['summary']['mature'], result['summary']['returned'],
                                         result['summary']['paid_usd']))
        self.assertEqual({'whatsapp','email'}, {r['channel'] for r in result['items']})
        self.assertEqual('non_random', result['summary']['baseline']['method'])
        self.assertEqual(1, result['summary']['baseline']['eligible'])
        _, immature = controller.get('admin', dict(query, days=['14']))
        self.assertEqual(1, immature['summary']['observing'])
        for row in [immature['summary'], *immature['items'], *immature['weeks'], *immature['channels']]:
            self.assertEqual((1, 1.0, '25.50', '5.50'), (row['returned'], row['return_rate'], row['paid_usd'], row['gross_usd']))
            self.assertEqual(1, row['baseline']['eligible'])
            self.assertEqual('5.50', row['gross_usd_per_member_difference'])
        self.assertIsNone(immature['mature_view']['summary']['paid_usd'])
        self.assertIsNone(immature['mature_view']['summary']['return_rate'])
        # A new cost capture or accounting correction may arrive on the same order revision.
        for cost, overrides, expected in [
                ({'return': {'costCny': 70}}, {}, '15.50'),
                ({'return': {'costCny': 70}}, {'return': {'gid': 1327, 'salesUsd': '25.50'}}, '25.50'),
                ({}, {}, None),
                ({'return': {'costCny': 140}}, {}, '5.50')]:
            with patch('maintenance_mid_effects.audit_costs', return_value=(cost, overrides, 'fixture' if cost else None)):
                self.service.update_effects()
            updated = self.service.contact_effect_view(14, {})
            self.assertEqual(expected, updated['summary']['gross_usd'])
            self.assertEqual(expected, self.service.contact_effect_view(7, {})['mature_view']['summary']['gross_usd'])


    def test_weekly_outreach_sources_deduplicate_and_keep_below_pool_customers_out_of_grants(self):
        self.receipt_ledger()
        self.source.orders.extend([
            dict(order('weekly', 'customer-B', 101, 'weekly@example.net'), amount_usd='99.99'),
            dict(order('mid-weekly', 'customer-mid', 102, 'mid-weekly@example.net'), amount_usd='350'),
        ])
        self.create()
        controller = TrackingController(self.path.parent / 'weekly-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance, controller.vip = self.service, self.vip
        self.vip.queue = lambda **kwargs: dict(items=[
            dict(email='weekly@example.net', status='queued'), dict(email='mid-weekly@example.net', status='queued')])
        request = dict(kind='hermes_customer_tracking', action='phase_outreach_list', limit=10)
        _, default = self.complete_maintenance_read(controller, 'admin', request)
        self.assertNotIn('customer-B', [row['customer_id'] for row in default['items']])
        _, combined = self.complete_maintenance_read(controller, 'admin', dict(request, sources=[UK_US, PREFERRED]))
        row, = combined['items']
        self.assertEqual('customer-B', row['customer_id'])
        self.assertEqual([PREFERRED, UK_US], row['sources'])
        self.assertFalse(row['manual_eligible'])
        query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_customer'],
                     id=['customer-B'], sources=[f'{UK_US},{PREFERRED}'])
        _, result = controller.get('admin', query)
        self.assertEqual([], result['manual_coupons'])

    def test_coupon_notification_preview_renders_each_registration_state_without_sending(self):
        controller = TrackingController(self.path.parent / 'email-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        def preview(state):
            return controller.post('admin', dict(kind='hermes_customer_tracking',
                action='phase_email_template_preview', tier='high', stage='silent', state=state))[1]
        issued = preview('issued')
        pending = preview('pending_register')
        self.assertIn('View My Coupon:', issued['text'])
        self.assertIn('Register & Claim Coupon:', pending['text'])
        self.assertIn('2026-10-21 00:00 UTC', pending['text'])
        self.assertNotEqual(issued['subject'], pending['subject'])
        self.assertIn('{{{user_defined_unsubscribe_link}}}', pending['html'])
        for message in (issued, pending):
            self.assertIn('src="https://www.mmoexp.com/events/assets/edm-7-1-mmoexp-logo-darkbg.png"', message['html'])
            self.assertIn('src="https://www.mmoexp.com/events/assets/edm-7-1-max-mascot.png"', message['html'])
        self.assertNotIn('{coupon_percent}', pending['html'])
        view = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_email_config'])
        self.assertFalse(controller.get('admin', view)[1]['enabled'])
        with self.assertRaises(PermissionError):
            controller.get('guest', view)

    def test_coupon_notification_renders_absolute_expiry_for_rolling_and_fixed_windows(self):
        from maintenance_email import SAMPLE, selected_message
        dispatched = '2026-12-01T12:00:00+08:00'
        rolling = selected_message('high', 'silent', 'issued', dict(SAMPLE,time_effect=2), dispatched)
        for surface in ('html', 'text'):
            self.assertIn('2026-12-08 04:00 UTC', rolling[surface])
            self.assertNotIn('for 7 days', rolling[surface])
        fixed = dict(mode_type=2,reduce=90,max_reduce=30,time_effect=1,end_time='2026-12-05T19:30:00+08:00')
        pending = selected_message('high', 'silent', 'pending_register', fixed, dispatched)
        for surface in ('html', 'text'):
            self.assertIn('2026-12-05 11:30 UTC', pending[surface])

    def test_all_twelve_approved_coupon_variants_render_copy_expiry_and_tracked_cta(self):
        from maintenance_email import COPY_TABLE, COUPONS, SAMPLE, SIGNUP_URL, selected_message

        table = json.loads(COPY_TABLE.read_text('utf-8'))
        subjects = set()
        for tier in ('high', 'ultra'):
            for stage, template_stage in (('silent', 'silent'), ('lost', 'churn'), ('long_lost', 'long_churn')):
                for state, url in (('issued', COUPONS), ('pending_register', SIGNUP_URL)):
                    with self.subTest(tier=tier, stage=stage, state=state):
                        copy = table[f'{tier}-{template_stage}-{state}']
                        message = selected_message(tier, stage, state, SAMPLE, now=INIT)
                        subjects.add(message['subject'])
                        terms = dict(coupon_percent='10', expiry_utc='2026-10-21 00:00 UTC')
                        self.assertEqual(copy['subject'].format(**terms), message['subject'])
                        link = next(line.split(': ', 1)[1] for line in message['text'].splitlines()
                                    if line.startswith(copy['cta'] + ': '))
                        self.assertEqual(url, link.split('?')[0])
                        self.assertEqual(2, unescape(message['html']).count(f'href="{link}"'))
                        self.assertEqual(dict(utm_source=['fs_email'], utm_medium=['retention'],
                            utm_campaign=[f'coupon_{state}_{tier}_{template_stage}']), parse_qs(urlsplit(link).query))
                        for body in (unescape(message['html']), message['text']):
                            self.assertEqual(1, body.count(copy['instructions'].format(**terms)))
                            self.assertIn(terms['expiry_utc'], body)
                            self.assertNotRegex(body, r'\{(?:coupon_\w+|expiry_utc|shop_url|coupons_url)\}')
                        self.assertIn(copy['preheader'].format(**terms), unescape(message['html']))
        self.assertEqual(12, len([key for key in table if key.startswith(('high-', 'ultra-'))]))
        self.assertGreater(len(subjects), 2)

    def test_coupon_email_button_utm_preserves_query_and_fragment_in_all_renderers(self):
        from maintenance_email import SAMPLE, selected_message

        with patch('maintenance_email.COUPONS', 'https://www.mmoexp.com/Ucenter/coupon.html?tab=active#mine'):
            message = selected_message('ultra', 'lost', 'issued', SAMPLE)
        link = next(line.split(': ', 1)[1] for line in message['text'].splitlines()
                    if line.startswith('Use My Coupon: '))
        self.assertEqual(dict(tab=['active'], utm_source=['fs_email'], utm_medium=['retention'],
                              utm_campaign=['coupon_issued_ultra_churn']), parse_qs(urlsplit(link).query))
        self.assertEqual('mine', urlsplit(link).fragment)
        self.assertEqual(2, unescape(message['html']).count(f'href="{link}"'))
        self.assertIn('&amp;utm_source=fs_email', message['html'])
        self.assertIn('{{{user_defined_unsubscribe_link}}}', message['html'])

    def test_coupon_email_uses_copy_for_the_selected_value_tier_and_stage(self):
        import maintenance_email as email

        copy = self.path.with_name('coupon-copy.json')
        copy.write_text(json.dumps({'ultra-churn-issued': dict(
            subject='{coupon_percent}% for your return', preheader='A different preview',
            intro='Save {coupon_percent}% until {expiry_utc}.',
            instructions='Use the coupon at checkout.', cta='Open & Use Coupon')}), 'utf-8')
        with patch.object(email, 'COPY_TABLE', copy, create=True):
            message = email.selected_message('ultra', 'lost', 'issued', dict(email.SAMPLE, time_effect=2),
                                             '2026-12-01T12:00:00+08:00')
        self.assertEqual('10% for your return', message['subject'])
        self.assertIn('A different preview', message['html'])
        for body in (unescape(message['html']), message['text']):
            self.assertIn('Save 10% until 2026-12-08 04:00 UTC.', body)
            self.assertIn('Use the coupon at checkout.', body)
            self.assertIn('Open & Use Coupon', body)

    def test_coupon_mail_rejects_missing_copy_and_unresolved_variables_before_transport(self):
        self.now += timedelta(hours=8)
        import maintenance_email as email

        measured = dict(available=True, recent={}, suppressed={}, sent=set(), today=0)
        outbox = SimpleNamespace(state=lambda now: measured, send=lambda *_: self.fail('unexpected email transport'))
        mail = email.CouponMail(self.service, outbox)
        mail.save('admin', 0, True, 20)
        self.record_coupon_for_email('copy-validation', self.now, dict(email.SAMPLE, time_effect=2))
        copy = self.path.with_name('coupon-copy.json')
        base = dict(subject='Coupon', preheader='Preview', intro='Intro', instructions='Instructions', cta='Open')
        with patch.object(email, 'COPY_TABLE', copy, create=True):
            for invalid in ({}, {'high-silent-issued': {key: value for key, value in base.items() if key != 'cta'}},
                            {'high-silent-issued': dict(base, intro='{unknown}')},
                            {'high-silent-issued': dict(base, intro='Up to ${coupon_cap_usd}')},
                            {'high-silent-issued': dict(base, cta='{{coupon_percent}}')}):
                with self.subTest(copy=invalid):
                    copy.write_text(json.dumps(invalid), 'utf-8')
                    self.assertEqual({'template_unavailable': 1}, mail.simulate()['counts'])
                    mail.run()

    def test_dispatched_coupon_card_labels_the_utc_expiry(self):
        from maintenance_email import SAMPLE, selected_message

        message = selected_message('high', 'silent', 'issued', dict(SAMPLE, time_effect=2),
                                   '2026-10-14T08:00:00+08:00')
        self.assertRegex(message['html'], r'Expires: <strong[^>]*><span style="white-space:nowrap;">'
                                          r'2026-10-21 00:00 UTC</span></strong>')
        self.assertIn('Expires: 2026-10-21 00:00 UTC', message['text'])
        self.assertIn('>Account Coupon</p>', message['html'])
        self.assertGreaterEqual(message['html'].count('&#847;&zwnj;&nbsp;'), 80)

    def test_pending_register_card_says_reserved_not_account_coupon(self):
        from maintenance_email import SAMPLE, selected_message

        message = selected_message('high', 'silent', 'pending_register', dict(SAMPLE, time_effect=2),
                                   '2026-10-14T08:00:00+08:00')
        self.assertIn('>Reserved Coupon</p>', message['html'])
        self.assertNotIn('Account Coupon', message['html'])
        self.assertIn('RESERVED COUPON (SIGN UP TO CLAIM)', message['text'])

    def test_coupon_notification_trips_on_exact_mamba_threshold_before_any_send(self):
        from maintenance_email import CouponMail
        metrics = dict(available=True, recent={'accepted': 200, 'bounce': 9})
        sender = SimpleNamespace(state=lambda now: metrics)
        service = CouponMail(self.service, sender)
        self.assertFalse(service.config()['enabled'])
        service.run()
        enabled = service.save('admin', 0, True, 20)
        self.assertTrue(enabled['enabled'])
        metrics['recent']['bounce'] = 10
        service.run()
        self.assertFalse(service.config()['enabled'])
        self.assertEqual('circuit_bounce', service.config()['reason'])
        metrics['recent'] = dict(accepted=1000, spam_complaint=1)
        with self.assertRaisesRegex(ValueError, 'maintenance_email_circuit_open'):
            service.save('admin', service.config()['revision'], True, 20)

    def test_reminder_circuit_recovery_reads_each_actor_and_checks_guard_and_revision(self):
        mail = self.service.reminder_mail
        recent = dict(accepted=20, bounce=3)
        mail.outbox = SimpleNamespace(state=lambda now: dict(available=True, recent=recent))
        for kind in ('register', 'expiry'):
            mail.save('mamba-circuit', kind, 0, False, reason='circuit_bounce')
        with self.assertRaisesRegex(ValueError, 'maintenance_email_circuit_open'):
            mail.save('admin', 'register', 1, True)
        recent['bounce'] = 0
        with self.assertRaisesRegex(ValueError, 'maintenance_email_revision'):
            mail.save('admin', 'register', 0, True)
        mail.save('admin', 'register', 1, True)
        settings = mail.config()
        self.assertEqual(dict(revision=2, enabled=True), settings['register'])
        self.assertEqual(dict(revision=1, enabled=False, actor='mamba-circuit', reason='circuit_bounce'),
                         settings['expiry'])

    def test_coupon_circuit_keeps_count_floor_when_rates_take_over(self):
        from maintenance_email import CouponMail

        reason = lambda accepted, **recent: CouponMail.circuit_reason(
            dict(available=True, recent=dict(accepted=accepted, **recent)))
        # 12/08 incident: one bounce at exactly 50 accepted paused every automatic coupon email.
        self.assertIsNone(reason(50, bounce=1))
        self.assertIsNone(reason(149, bounce=2))
        self.assertEqual('circuit_bounce', reason(50, bounce=3))
        self.assertIsNone(reason(97, bounce=3))  # 12/08 15:24 shape under the 5% line
        self.assertIsNone(reason(500, bounce=24))
        self.assertEqual('circuit_bounce', reason(500, bounce=25))
        self.assertEqual('circuit_complaint', reason(50, spam_complaint=1))
        self.assertIsNone(reason(2000, spam_complaint=1))
        self.assertEqual('circuit_complaint', reason(2000, spam_complaint=2))

    def test_coupon_notification_uses_counts_for_small_samples(self):
        from maintenance_email import CouponMail

        metrics = dict(available=True, recent={'accepted': 20})
        outbox = SimpleNamespace(state=lambda now: metrics)
        events = []
        mail = CouponMail(self.service, outbox, alerts=SimpleNamespace(notify=events.append))
        for status, count, reason in [('bounce', 3, 'circuit_bounce'),
                                      ('spam_complaint', 1, 'circuit_complaint')]:
            with self.subTest(status=status):
                metrics['recent'] = {'accepted': 20, 'bounce': 1}
                mail.save('admin', mail.config()['revision'], True, 20)
                mail.run()
                self.assertTrue(mail.config()['enabled'])
                metrics['recent'][status] = count
                mail.run()
                self.assertFalse(mail.config()['enabled'])
                self.assertEqual(reason, mail.config()['reason'])
        self.assertEqual(['coupon_circuit', 'coupon_circuit'], events)

    def test_coupon_notification_resumes_paused_coupons_with_two_days_remaining(self):
        from maintenance_email import CouponMail, SAMPLE

        self.now += timedelta(hours=8)
        sent = set()
        recent = {'accepted': 20}
        deliveries = []
        def send(row, message, now):
            deliveries.append(row['batch'])
            sent.add(row['batch'])
        outbox = SimpleNamespace(state=lambda now: dict(available=True, recent=recent, suppressed={}, sent=sent, today=0),
                                 send=send)
        mail = CouponMail(self.service, outbox)
        self.record_coupon_for_email('before-first-enablement', self.now - timedelta(minutes=1),
                                     dict(SAMPLE, time_effect=2))
        mail.save('admin', 0, True, 20)
        self.now += timedelta(hours=1)
        recent['bounce'] = 3
        mail.run()
        self.assertFalse(mail.config()['enabled'])
        self.now += timedelta(hours=1)
        def grant(ident, hours):
            return self.record_coupon_for_email(ident, self.now, dict(SAMPLE, time_effect=1,
                end_time=(self.now + timedelta(hours=hours)).isoformat()))
        eligible = grant('eligible', 49)
        grant('expiring', 48)
        sent.add(grant('sent-already', 60))
        used = grant('redeemed', 60)
        self.now += timedelta(hours=1)
        recent.clear()
        # Reopening or restarting must preserve the pause window and the original send key.
        mail = CouponMail(self.service, outbox)
        mail.save('admin', mail.config()['revision'], True, 20)
        with patch.object(self.admin, 'logs', return_value=[{'memberCoupon': {'grant_batch_no': used}}]) as logs:
            simulated = mail.simulate()['counts']
            mail.run()
            mail.run()
        logs.assert_called()
        self.assertEqual([eligible], deliveries)
        self.assertEqual({'issued': len(deliveries), 'already_processed': 1}, simulated)

    def test_coupon_notification_skips_backfill_when_usage_read_fails_but_sends_current_coupon(self):
        from maintenance_email import CouponMail, SAMPLE

        self.now += timedelta(hours=8)
        state = dict(available=True, recent={}, suppressed={}, sent=set(), today=0)
        delivered = []
        outbox = SimpleNamespace(state=lambda now: state, send=lambda row, *_: delivered.append(row['batch']))
        mail = CouponMail(self.service, outbox)
        mail.save('operator', 0, True, 20)
        self.now += timedelta(hours=1)
        mail.save('operator', 1, False, 20)
        self.now += timedelta(hours=1)
        terms = dict(SAMPLE, time_effect=2)
        self.record_coupon_for_email('paused', self.now, terms)
        self.now += timedelta(hours=1)
        mail.save('operator', 2, True, 20)
        current = self.record_coupon_for_email('current', self.now, terms)
        with patch.object(self.admin, 'logs', side_effect=OSError('fixture unavailable')) as logs:
            simulated = mail.simulate()['counts']
            mail.run()
        self.assertEqual(2, logs.call_count)
        self.assertEqual([current], delivered)
        self.assertEqual({'issued': len(delivered)}, simulated)

    def test_coupon_notification_checks_daily_quota_with_each_send_clock(self):
        from maintenance_email import CouponMail, SAMPLE
        self.now = self.now.replace(hour=23, minute=59, second=59)
        sent = []
        def state(now):
            return dict(available=True, recent={}, suppressed={}, sent={batch for batch, at in sent},
                        today=sum(at.date() == now.date() for _, at in sent))
        def send(row, message, now):
            sent.append((row['batch'], now))
            self.now += timedelta(seconds=2)
        outbox = SimpleNamespace(state=state, send=send)
        mail = CouponMail(self.service, outbox)
        mail.save('admin', 0, True, 2, reason='fixture budget')
        beginning = self.now
        for i in range(4):
            self.record_coupon_for_email(f'daily-{i}', beginning, SAMPLE)
        mail.run()
        self.assertEqual([beginning.date(), self.now.date(), self.now.date()], [at.date() for _, at in sent])

    def test_coupon_after_daily_limit_rechecks_all_waiting_batches_next_day(self):
        from maintenance_email import CouponMail, MambaOutbox, SAMPLE

        self.now = datetime.fromisoformat('2026-12-07T19:00:00+08:00')
        channel = self.receipt_ledger()
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        messages = []
        channel.sender = lambda _, data, __: (messages.append(json.loads(data)) or
            (200, dict(batch_id='stub', status='all_success', total_accepted_recipients=1)))
        mail = CouponMail(self.service, MambaOutbox(lambda: channel, ledger=self.service.ledger))
        mail.save('admin', 0, True, 20)
        used = self.record_coupon_for_email('daily-used', self.now, SAMPLE)
        registered = self.record_coupon_for_email('daily-registered', self.now, SAMPLE, state='pending_register')
        for i in range(20):
            self.receipt_send(channel, f'daily-{i}', self.now - timedelta(hours=1), address=f'daily-{i}@example.invalid')
        mail.run()
        self.assertEqual([], messages)

        self.now += timedelta(days=1)
        self.admin.deferred_coupon_registration = lambda row: 'confirmed'
        self.admin.reminder_expiries = lambda batches: {batch: self.now + timedelta(days=2) for batch in batches}
        with patch.object(self.admin, 'logs', return_value=[{'memberCoupon': {'grant_batch_no': used}}]) as logs:
            mail.run()
        logs.assert_called()
        message, = messages
        self.assertEqual(registered, message['request_id'])
        self.assertIn('utm_campaign=coupon_issued_high_silent', message['content'])

    def test_coupon_after_frequency_delay_skips_used_grant_and_renders_latest_registration(self):
        from maintenance_email import CouponMail, MambaOutbox, SAMPLE

        self.now = datetime.fromisoformat('2026-12-07T18:00:00+00:00')
        channel = self.receipt_ledger()
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        messages = []
        channel.sender = lambda _, data, __: (messages.append(json.loads(data)) or
            (200, dict(batch_id='stub', status='all_success', total_accepted_recipients=1)))
        mail = CouponMail(self.service, MambaOutbox(lambda: channel, ledger=self.service.ledger))
        mail.save('admin', 0, True, 20)
        used = self.record_coupon_for_email('deferred-used', self.now, SAMPLE)
        activated = self.record_coupon_for_email('deferred-activated', self.now, SAMPLE, state='pending_register')
        expired = self.record_coupon_for_email('deferred-expired', self.now, SAMPLE)
        for index, name in enumerate(('deferred-used', 'deferred-activated', 'deferred-expired')):
            self.receipt_send(channel, f'frequency-{index}', self.now - timedelta(hours=71), address=name+'@example.invalid')
        mail.run()
        self.assertEqual([], messages)

        self.now += timedelta(hours=2)
        self.admin.logs = lambda start, stop: [{'memberCoupon': {'grant_batch_no': used}}]
        self.admin.deferred_coupon_registration = lambda row: 'confirmed'
        self.admin.reminder_expiries = lambda batches: {
            batch: self.now if batch == expired else self.now + timedelta(days=2) for batch in batches}
        mail.run()
        message, = messages
        self.assertEqual((activated, 'deferred-activated@example.invalid'), (message['request_id'], message['emails']))
        self.assertIn('utm_campaign=coupon_issued_high_silent', message['content'])

    def test_coupon_waits_until_both_us_coasts_are_outside_quiet_hours(self):
        from maintenance_email import CouponMail, MambaOutbox, SAMPLE

        self.now = datetime.fromisoformat('2026-12-07T12:00:00+00:00')
        channel = self.receipt_ledger()
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        messages = []
        channel.sender = lambda _, data, __: (messages.append(json.loads(data)) or
            (200, dict(batch_id='stub', status='all_success', total_accepted_recipients=1)))
        mail = CouponMail(self.service, MambaOutbox(lambda: channel, ledger=self.service.ledger))
        mail.save('admin', 0, True, 20)
        batch = self.record_coupon_for_email('us-coupon', self.now, SAMPLE, country='US')
        self.assertEqual({'quiet_hours': 1}, mail.simulate()['counts'])
        mail.run()
        self.assertEqual([], messages)
        self.admin.reminder_expiries = lambda batches: {key: self.now + timedelta(days=2) for key in batches}
        self.now += timedelta(hours=3)
        mail.run()
        self.assertEqual([batch], [item['request_id'] for item in messages])

    def test_coupon_outbox_and_simulation_respect_external_callback_suppression(self):
        self.now += timedelta(hours=8)
        import maintenance_email as email

        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        with patch.object(email, 'CHANNEL_SOURCE', module), patch.object(email, 'CHANNEL_DIR', self.path.with_name('mail')):
            channel = email.channel()
        (Path(channel.directory) / 'mamba_callback_token').write_text('a' * 64, encoding='ascii')
        channel.callback('a' * 64, {'results': [dict(batch_id='external', email='Blocked@example.invalid',
            deliver_status='list_unsubscribe', timestamp='1791930000')]})
        channel.sender = lambda *args: self.fail('suppressed address reached transport')
        # The callback publisher can roll back independently to Channels with this interface.
        rolled_back_channel = SimpleNamespace(connect=channel.connect, read=channel.read, sender=channel.sender)
        outbox = email.MambaOutbox(lambda: rolled_back_channel)
        mail = email.CouponMail(self.service, outbox)
        mail.save('admin', 0, True, 20)
        batch = self.record_coupon_for_email('blocked', self.now, dict(email.SAMPLE, time_effect=2))
        self.assertEqual({'suppressed': 1}, mail.simulate()['counts'])
        mail.run()
        self.assertEqual(set(), outbox.state(self.now)['sent'])
        row = dict(batch=batch, email='blocked@example.invalid')
        self.assertEqual('suppressed', outbox.send(row, {}, self.now))
        self.assertEqual({'fs_unsubscribe': 0, 'mamba_unsubscribe': 1, 'mamba_blacklist': 0, 'complaint': 0, 'bounce': 0},
                         mail.receipts()['suppression_counts'])
        self.assertEqual(1, mail.receipts()['callback_daily'][0]['counts']['blocked'])
        self.assertNotIn(row['email'], json.dumps(mail.receipts()))
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        rolled_back_channel.sender = lambda *_: (200, dict(
            batch_id='after-rollback', status='all_success', total_accepted_recipients=1))
        unblocked = self.record_coupon_for_email('unblocked', self.now, dict(email.SAMPLE, time_effect=2))
        mail.run()
        self.assertEqual({unblocked}, outbox.state(self.now)['sent'])

    def test_early_complaint_retries_and_trips_circuit_after_mamba_receipt(self):
        import maintenance_email as email

        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        with patch.object(email, 'CHANNEL_SOURCE', module):
            channel = email.channel(self.path.with_name('mail'))
        (Path(channel.directory) / 'mamba_callback_token').write_text('a' * 64, encoding='ascii')
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        self.now = datetime.now(SH)
        outbox = email.MambaOutbox(lambda: channel)
        mail = email.CouponMail(self.service, outbox)
        mail.save('operator', 0, True, 20)
        request = dict(batch='FCSM_' + '4' * 32, email='fixture@example.invalid')
        callback = {'results': [dict(batch_id='mamba-batch', email=request['email'],
                                     deliver_status='spam_complaint', timestamp=str(int(self.now.timestamp())))]}
        def send(*args):
            with self.assertRaises(LookupError):
                channel.callback('a' * 64, callback)
            self.assertIn(request['email'], outbox.state(self.now)['suppressed'])
            return 200, dict(batch_id='mamba-batch', status='all_success', total_accepted_recipients=1)
        channel.sender = send
        self.assertEqual('accepted', outbox.send(request, dict(revision='fixture', subject='Coupon', html='Coupon'), self.now))
        self.assertEqual({'success': True}, channel.callback('a' * 64, callback))
        self.assertEqual(1, mail.receipts()['recent']['spam_complaint'])
        mail.run()
        self.assertEqual('circuit_complaint', mail.config()['reason'])
        self.assertFalse(mail.config()['enabled'])

    def test_coupon_receipts_use_seven_day_cohorts_and_alert_on_three_consecutive_failures(self):
        import maintenance_email as email

        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        with patch.object(email, 'CHANNEL_SOURCE', module):
            channel = email.channel(self.path.with_name('mail'))
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        (Path(channel.directory) / 'mamba_callback_token').write_text('a' * 64, encoding='ascii')
        events = []
        outbox = email.MambaOutbox(lambda: channel, alerts=SimpleNamespace(notify=events.append))
        message = dict(revision='fixture', subject='Coupon', html='<p>Coupon</p>')
        def send(number, at, code, result):
            channel.sender = lambda *args: (code, result)
            return outbox.send(dict(batch=f'FCSM_{number:032X}', email=f'fixture-{number}@example.invalid'), message, at)
        for number, age in enumerate((8, 7, 2)):
            accepted = dict(batch_id=f'fixture-{number}', status='all_success', total_accepted_recipients=1)
            self.assertEqual('accepted', send(number, self.now - timedelta(days=age), 200, accepted))
            channel.callback('a' * 64, {'results': [dict(batch_id=f'fixture-{number}', email=f'fixture-{number}@example.invalid',
                deliver_status='click', timestamp=str(int(self.now.timestamp())))]})
        state = outbox.state(self.now)
        self.assertEqual((3, 3, 2, 2), (state['total']['accepted'], state['total']['click'],
                                       state['recent']['accepted'], state['recent']['click']))
        for number, code, expected in [(3, 500, 'unknown'), (4, 422, 'rejected'), (5, 500, 'unknown')]:
            self.assertEqual(expected, send(number, self.now + timedelta(seconds=number), code, {}))
        self.assertEqual(['mamba_api_error'] * 3 + ['coupon_send_streak'], events)

    def test_automatic_mail_skips_paused_apple_domains_and_their_bounces(self):
        import maintenance_email as email

        policy = self.path.with_name('paused-domains.json')
        config_path = patch.object(email, 'PAUSED_DOMAINS_PATH', policy)
        config_path.start()
        self.addCleanup(config_path.stop)
        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        with patch.object(email, 'CHANNEL_SOURCE', module):
            channel = email.channel(self.path.with_name('mail-apple'))
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        self.now = datetime.now(SH)
        outbox = email.MambaOutbox(lambda: channel)
        mail = email.CouponMail(self.service, outbox)
        # 60 deliveries elsewhere plus 6 instant Apple bounces from before the pause.
        with channel.connect() as db:
            for number in range(66):
                apple = number < 6
                address = f'fixture-{number}@icloud.com' if apple else f'fixture-{number}@example.invalid'
                db.execute('INSERT INTO sends VALUES (?,?,?,?,?,?,?,?,?)',
                           (f'FCSM_{number:032X}', 'fixture', 'mamba', address, 'accepted', f'batch-{number}',
                            self.now.timestamp() - 60, 'customer-maintenance', email.MODE))
                db.execute('INSERT INTO events VALUES (?,?,?,?,?)', (f'event-{number}', f'batch-{number}', address,
                           'bounce' if apple else 'delivery', int(self.now.timestamp())))
        state = outbox.state(self.now)
        self.assertEqual(6, state['recent']['bounce'])
        self.assertEqual('circuit_bounce', mail.circuit_reason(dict(state, circuit_recent=state['recent'])))
        self.assertEqual((60, 0), (state['circuit_recent']['accepted'], state['circuit_recent'].get('bounce', 0)))
        self.assertIsNone(mail.circuit_reason(state))
        self.assertTrue(mail.save('operator', 0, True, 20)['enabled'])
        self.assertIn('Buyer@Me.com', state['suppressed'])
        self.assertIn('fixture-0@icloud.com', state['suppressed'])
        self.assertNotIn('buyer@gmail.com', state['suppressed'])
        calls = []
        channel.sender = lambda *args: calls.append(args) or (
            200, dict(batch_id='ok', status='all_success', total_accepted_recipients=1))
        message = dict(revision='fixture', subject='Coupon', html='<p>Coupon</p>')
        for number, address in enumerate(('buyer@mac.com', 'Buyer@iCloud.com')):
            self.assertEqual('suppressed', outbox.send(dict(batch=f'FCSM_{0xA0 + number:032X}', email=address),
                                                       message, self.now, mode=email.REMINDER_MODES['expiry']))
        self.assertEqual([], calls)
        self.assertEqual('accepted', outbox.send(dict(batch='FCSM_' + 'B' * 32, email='buyer@gmail.com'),
                                                 message, self.now))
        self.assertEqual(1, len(calls))

        # Reuse the same outbox and ledger across config edits. Individual callback
        # suppressions still apply even when their domain is resumed.
        for value, skip_apple, skip_other, accepted, bounces in (
            ('{"paused_domains":[" Example.Invalid "]}', False, True, 7, 6),
            ('{"paused_domains":[]}', False, False, 67, 6),
            ('{', True, False, 61, 0),
            ('{"paused_domains":"icloud.com"}', True, False, 61, 0),
            ('{"paused_domains":[""]}', True, False, 61, 0),
        ):
            with self.subTest(config=value):
                policy.write_text(value, 'utf-8')
                state = outbox.state(self.now)
                self.assertEqual(skip_apple, 'fresh@iCloud.com' in state['suppressed'])
                self.assertEqual(skip_other, 'fresh@example.invalid' in state['suppressed'])
                self.assertNotIn('fresh@sub.example.invalid', state['suppressed'])
                self.assertIn('fixture-0@icloud.com', state['suppressed'])
                self.assertEqual((accepted, bounces), (state['circuit_recent']['accepted'],
                                                       state['circuit_recent'].get('bounce', 0)))
                self.assertEqual('circuit_bounce' if bounces else None, mail.circuit_reason(state))
                blocked = 'fresh@Example.Invalid' if skip_other else 'fresh@me.com'
                if skip_other or skip_apple:
                    for mode in email.AUTO_MODES:
                        self.assertEqual('suppressed', outbox.send(
                            dict(batch='FCSM_' + 'D' * 32, email=blocked), message, self.now, mode=mode))
        policy.write_text('{"paused_domains":[]}', 'utf-8')
        self.assertEqual('accepted', outbox.send(dict(batch='FCSM_' + 'D' * 32, email='fresh@me.com'),
                                                 message, self.now))
        self.assertEqual(2, len(calls))

    def test_rejected_coupon_mail_keeps_masked_mamba_reason_for_the_zone(self):
        import maintenance_email as email

        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        with patch.object(email, 'CHANNEL_SOURCE', module):
            channel = email.channel(self.path.with_name('mail-reasons'))
        channel.save(dict(provider='mamba', secret='fixture-secret', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        outbox = email.MambaOutbox(lambda: channel)
        message = dict(revision='fixture', subject='Coupon', html='<p>Coupon</p>')
        cases = [(200, dict(status='fail', total_accepted_recipients=0,
                            message='fixture@example.invalid is in blacklist, key fixture-secret'), 'rejected'),
                 (429, dict(code=429, msg='Too many requests'), 'rejected'),
                 (200, dict(batch_id='ok', status='all_success', total_accepted_recipients=1), 'accepted')]
        for number, (code, body, expected) in enumerate(cases):
            channel.sender = lambda *args, code=code, body=body: (code, body)
            self.assertEqual(expected, outbox.send(dict(batch=f'FCSM_{number + 10:032X}', email='fixture@example.invalid'),
                                                   message, self.now + timedelta(seconds=number)))
        def broken(*args):
            raise OSError('timeout')
        channel.sender = broken
        self.assertEqual('unknown', outbox.send(dict(batch=f'FCSM_{20:032X}', email='other@example.invalid'),
                                                message, self.now + timedelta(seconds=9)))
        failures = outbox.state(self.now + timedelta(minutes=1))['failures']
        self.assertEqual([('unknown', None, 'transport_OSError'), ('rejected', 429, '429 / Too many requests'),
                          ('rejected', 200, 'fail / [email] is in blacklist, key [REDACTED]')],
                         [(item['state'], item['http'], item['reason']) for item in failures])
        self.assertNotIn('example.invalid', json.dumps(failures))
        self.assertNotIn('fixture-secret', json.dumps(failures))

    def test_coupon_mail_payload_matches_the_accepted_mamba_open_api_shape(self):
        import maintenance_email as email

        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        with patch.object(email, 'CHANNEL_SOURCE', module):
            channel = email.channel(self.path.with_name('mail-shape'))
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        sent = []
        channel.sender = lambda url, data, headers: (sent.append(json.loads(data)) or
                                                     (200, dict(batch_id='ok', status='all_success',
                                                                total_accepted_recipients=1)))
        outbox = email.MambaOutbox(lambda: channel)
        state = outbox.send(dict(batch=f'FCSM_{30:032X}', email='fixture@example.invalid'),
                            dict(revision='fixture', subject='Coupon', html='<p>Coupon</p>'), self.now)
        self.assertEqual('accepted', state)
        self.assertEqual({'request_id', 'campaign_id', 'from', 'from_name', 'reply_to', 'emails', 'total',
                          'subject', 'content'}, set(sent[0]))

    def test_reminder_preview_respects_age_and_expiry_boundaries(self):
        from maintenance_reminders import ReminderMail
        from maintenance_email import SAMPLE

        self.now = datetime.fromisoformat('2026-12-07T15:00:00+00:00')
        self.receipt_ledger()
        self.admin.reminder_registration = lambda row: 'pending_register'
        self.admin.reminder_orders = lambda emails, start, stop: {}
        for hour in (47, 48):
            self.record_coupon_for_email(f'register-{hour}', self.now - timedelta(hours=hour),
                                         SAMPLE, state='pending_register')
        expires = {}
        for hour in (35, 36, 48, 49):
            batch = self.record_coupon_for_email(
                f'expiry-{hour}', self.now - timedelta(days=5),
                dict(SAMPLE, time_effect=1, end_time=(self.now + timedelta(hours=hour if hour == 35 else 49)).isoformat()))
            expires[batch] = self.now + timedelta(hours=hour)
        self.admin.reminder_expiries = lambda batches: {batch: expires[batch] for batch in batches}
        reminders = ReminderMail(self.service)
        self.assertEqual(dict(revision=0, enabled=False), reminders.config()['register'])
        self.assertEqual(dict(candidates=1, too_soon=1), reminders.simulate('register')['counts'])
        self.assertEqual(dict(candidates=2, outside_expiry_window=2), reminders.simulate('expiry')['counts'])

    def test_reminder_run_rechecks_orders_usage_and_registration_before_submitting_to_mamba(self):
        from maintenance_reminders import ReminderMail
        from maintenance_email import MambaOutbox, SAMPLE

        self.now = datetime.fromisoformat('2026-12-07T15:00:00+00:00')
        channel = self.receipt_ledger()
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        deliveries = []
        channel.sender = lambda url, data, headers: (deliveries.append(json.loads(data)) or
            (200, dict(batch_id='stub', status='all_success', total_accepted_recipients=1)))
        reminders = ReminderMail(self.service, MambaOutbox(lambda: channel))
        batches = {}
        for name in ('a-ordered', 'b-used', 'c-registered', 'd-ready'):
            batches[name] = self.record_coupon_for_email(name, self.now - timedelta(days=3),
                                                        SAMPLE, state='pending_register')
        self.admin.reminder_registration = lambda row: (
            'confirmed' if row['email'].startswith('c-registered@') else 'pending_register')
        self.admin.reminder_orders = lambda emails, start, stop: (
            {'a-ordered@example.invalid': int(self.now.timestamp())} if len(emails) == 1 else {})
        self.admin.logs = lambda start, stop: [{'memberCoupon': {'grant_batch_no': batches['b-used']}}]

        reminders.run()
        self.assertEqual([], deliveries)
        reminders.save('admin', 'register', 0, True)
        with patch('maintenance_email.time', return_value=self.now.timestamp()):
            reminders.run()
        reminders.run()
        self.assertEqual(['d-ready@example.invalid'], [payload['emails'] for payload in deliveries])
        self.assertEqual({'request_id', 'campaign_id', 'from', 'from_name', 'reply_to', 'emails', 'total',
                          'subject', 'content'}, set(deliveries[0]))
        self.assertIn('utm_campaign=reminder_register_high_silent_a', deliveries[0]['content'])
        with channel.connect() as db:
            fingerprint, = db.execute('SELECT fingerprint FROM sends WHERE id=?',
                                      (deliveries[0]['request_id'],)).fetchone()
        self.assertRegex(fingerprint, r'^a-[0-9a-f]{64}$')
        self.assertEqual(1, reminders.receipts()['register']['recent']['accepted'])
        funnel = self.service.email_funnel_view(7, {}, current_week=True)
        self.assertEqual(1, funnel['by_mode']['maintenance_reminder_register']['counts']['accepted'])
        self.assertEqual(0, funnel['by_mode']['maintenance_coupon']['counts']['accepted'])

    def test_reminder_preview_and_outbox_apply_shared_frequency_caps_campaigns_and_quiet_hours(self):
        from maintenance_campaigns import SCHEMA as CAMPAIGN_SCHEMA
        from maintenance_reminders import ReminderMail
        from maintenance_email import MambaOutbox, SAMPLE

        self.now = datetime.fromisoformat('2026-12-07T15:00:00+00:00')
        channel = self.receipt_ledger()
        self.admin.reminder_registration = lambda row: 'pending_register'
        self.admin.reminder_orders = lambda emails, start, stop: {}
        for name, country in [('cooldown', None), ('at-72', None), ('cap', None), ('at-30', None),
                              ('campaign', None), ('quiet', 'JP'), ('blocked', None)]:
            self.record_coupon_for_email(name, self.now - timedelta(days=3), SAMPLE,
                                         state='pending_register', country=country)
        for recipient, hours in [('cooldown', 71), ('at-72', 72), ('cap', 100), ('cap', 150),
                                 ('cap', 250), ('cap', 500), ('at-30', 100), ('at-30', 200),
                                 ('at-30', 300), ('at-30', 720)]:
            self.receipt_send(channel, f'{recipient}-{hours}', self.now - timedelta(hours=hours),
                              address=recipient + '@example.invalid',
                              mode='maintenance_reminder_expiry' if recipient == 'cooldown' else 'maintenance_coupon')
        with self.db() as db:
            db.executescript(CAMPAIGN_SCHEMA)
            actual = (self.now - timedelta(hours=50)).isoformat()
            db.execute("INSERT INTO maintenance_campaigns VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       ('CAMP-20261205-fixture', 'fixture', 1, 'hash', actual, actual, 'mamba', 'ready',
                        'csv', 'admin', actual, 'admin', None))
            db.execute("INSERT INTO maintenance_campaign_members VALUES(?,?,?,?)",
                       ('CAMP-20261205-fixture', 'campaign', 'campaign@example.invalid', 'exported'))
            db.execute("INSERT INTO maintenance_campaign_delivery VALUES(?,1,1,NULL,NULL,'{}')",
                       ('CAMP-20261205-fixture',))
        with channel.connect() as db:
            db.execute("INSERT INTO external_suppressions VALUES(?,?,?,?)",
                       ('blocked@example.invalid', 'mamba_blacklist', 'fixture', self.now.timestamp()))

        reminders = ReminderMail(self.service)
        result = reminders.simulate('register')
        self.assertEqual(dict(candidates=2, frequency_72h=2, frequency_30d=1, quiet_hours=1, suppressed=1),
                         result['counts'])
        outbox = MambaOutbox(lambda: channel, ledger=self.service.ledger)
        self.assertEqual('frequency_72h', outbox.send(
            dict(batch='FCSM_' + 'C' * 32, email='campaign@example.invalid'), {}, self.now))

    def test_registration_reminder_uses_exact_grant_lookup_after_job_expiry(self):
        from maintenance_email import SAMPLE
        from maintenance_reminders import ReminderMail

        self.now = datetime.fromisoformat('2026-12-07T18:00:00+00:00')
        self.receipt_ledger()
        batch = self.record_coupon_for_email('expired-job', self.now - timedelta(hours=49), SAMPLE,
                                             state='pending_register')
        with self.db() as db:
            db.execute('UPDATE maintenance_entries SET job_id=? WHERE batch=?', ('fixture-expired-job', batch))

        def read(path, query):
            if path != AdminFacts.ROUTES['grants']:
                return dict(total=0, list=[])
            self.assertEqual(('site_id', '266', 'grant_batch_no', batch),
                             tuple(query[key] for key in ('search[0][field]', 'search[0][val]',
                                                         'search[1][field]', 'search[1][val]')))
            if isinstance(result, OSError):
                raise result
            return dict(total=len(result), list=result)

        self.service.admin = AdminFacts(read=read)
        mail = ReminderMail(self.service)
        with patch('maintenance_reconcile.read_job', side_effect=subprocess.CalledProcessError(1, ['node'])) as job:
            for result, expected in (
                ([], {'candidates': 1}),
                ([dict(id=1, site_id=266, grant_batch_no=batch)], {'registered': 1}),
                (OSError('fixture Admin failure'), {'recheck_unavailable': 1}),
            ):
                with self.subTest(expected=expected):
                    self.assertEqual(expected, mail.simulate('register')['counts'])
            job.assert_not_called()

            result = []
            with self.assertRaises(subprocess.CalledProcessError):
                self.service.admin.deferred_coupon_registration(
                    dict(batch=batch, job_id='fixture-expired-job', email='expired-job@example.invalid'))
            job.assert_called_once()

    def test_mamba_weekly_dry_run_counts_new_existing_and_skipped_without_writes(self):
        controller = TrackingController(self.path.parent / 'mamba-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_mamba_sync'])
        self.assertFalse(controller.get('admin', query)[1]['enabled'])
        with self.assertRaises(PermissionError):
            controller.get('guest', query)
        self.source.orders = [
            dict(order('new', 'customer-A', 100, 'new@example.net'), paid_at='2026-10-07T10:00:00+08:00'),
            dict(order('old-contact', 'customer-B', 101, 'existing@example.net'), paid_at='2026-10-09T10:00:00+08:00'),
            dict(order('already-tagged', 'customer-C', 102, 'tagged@example.net'), paid_at='2026-10-10T10:00:00+08:00'),
        ]
        from maintenance_mamba_sync import WeeklySync
        writes = []
        audience = {'existing@example.net': dict(origin='mamba-original', tags=['loyal'], subscribed=False),
                    'tagged@example.net': dict(origin='mamba-tagged', tags=['FC27-high', 'FC27-active'], subscribed=True)}
        adapter = SimpleNamespace(audience=lambda emails: audience, write=lambda *args: writes.append(args))
        sync = self.service.mamba_sync = WeeklySync(self.service, adapter)
        query_preview = dict(kind='hermes_customer_tracking', action='phase_mamba_sync_preview')
        self.assertEqual('queued', controller.post('admin', query_preview)[1]['state'])
        with patch.object(self.service, 'facts', wraps=self.service.facts) as facts:
            sync.run()
            facts.assert_called_once_with(latest=True)
        self.assertEqual([], writes)
        result = controller.get('admin', query)[1]['runs'][0]
        self.assertEqual((1, 1, 1, 0), tuple(result['counts'][key] for key in ('new','update','skip','written')))
        self.assertEqual('ready', result['state'])
        self.assertEqual('dry_run', result['mode'])

    def test_mamba_weekly_preview_scans_unsubscribed_contacts_outside_the_buyer_list(self):
        import maintenance_email as email
        from maintenance_mamba_sync import MambaAudience, WeeklySync

        self.source.orders = []
        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        directory = self.path.with_name('email')
        calls = []
        def open_page(request, timeout):
            self.assertEqual('GET', request.get_method())
            calls.append(request.get_method())
            response = {'page': 1, 'totalCount': 2, 'totalPages': 1, 'data': [
                dict(email=' Unsubscribed@Example.Invalid ', emailSubscribed=False),
                dict(email='subscribed@example.invalid', emailSubscribed=True)]}
            return io.BytesIO(json.dumps(response).encode())
        with patch.object(email, 'CHANNEL_SOURCE', module):
            channel = email.channel(directory)
            (directory / 'channels.json').write_text(json.dumps({'mamba': {'secret': 'shop_fixture'}}), 'utf-8')
            adapter = MambaAudience(directory, opener=SimpleNamespace(open=open_page))
            sync = WeeklySync(self.service, adapter)
            self.assertEqual('queued', sync.preview()['state'])
            with self.db() as db:
                db.execute("UPDATE maintenance_mamba_sync_runs SET state='ready' WHERE mode='dry_run'")
            self.assertEqual('queued', sync.preview()['state'])
            sync.run()
            self.assertEqual('ready', sync.preview()['state'])
        self.assertEqual(['GET'], calls)
        self.assertEqual('ready', sync.state()['runs'][0]['state'])
        outbox = email.MambaOutbox(lambda: channel)
        self.assertEqual({'unsubscribed@example.invalid': {'mamba_unsubscribe'}}, outbox.state(self.now)['suppressed'])
        self.assertEqual(1, email.CouponMail(self.service, outbox).receipts()['suppression_counts']['mamba_unsubscribe'])

    def test_mamba_weekly_update_leaves_unsubscribed_status_out_of_the_request(self):
        from maintenance_mamba_sync import WeeklySync
        self.source.orders = [
            dict(order('new', 'customer-A', 100, 'new@example.net'), paid_at='2026-10-07T10:00:00+08:00'),
            dict(order('existing', 'customer-B', 101, 'existing@example.net'), paid_at='2026-10-09T10:00:00+08:00'),
        ]
        writes = []
        contacts = {'existing@example.net': dict(origin='real-original', tags=['loyal'], subscribed=False)}
        def write(event):
            writes.append(event)
            return 'accepted'
        sync = WeeklySync(self.service, SimpleNamespace(audience=lambda emails: contacts, write=write))
        with self.assertRaisesRegex(ValueError, 'mamba_sync_preview_required'):
            sync.configure('admin', True, 0)
        sync.preview()
        sync.run()
        self.assertEqual([], writes)
        sync.configure('admin', True, 0)
        sync.run()
        sync.run()
        self.assertEqual(2, len(writes))
        update = next(body for body in writes if body['endpoint'] == 'customers/update')
        self.assertEqual(dict(id='real-original', tags=['loyal','FC27-high','FC27-active'], ignore_flow='Y'), update['data'])
        create = next(body for body in writes if body['endpoint'] == 'customers/create')
        self.assertTrue(all(not any('consent' in key or 'subscribed' in key for key in event['data'])
                            for event in writes))
        self.assertEqual('Y', create['data']['ignore_flow'])
        self.assertNotEqual(update['source_id'], create['source_id'])

    def test_mamba_weekly_refreshes_existing_buyer_and_preserves_other_tags(self):
        from maintenance_mamba_sync import WeeklySync
        self.now = datetime(2026, 11, 2, 8, tzinfo=SH)
        self.source.current = self.now.replace(hour=0)
        self.source.orders = [
            dict(order(), new_customer_flag='old', platform='XBOX', country='GB'),
            dict(order('refund'), valid=False, paid_at='2026-10-31T10:00:00+08:00', platform='PC', country='US'),
        ]
        writes = []
        contacts = {'buyer@example.net': dict(origin='original', subscribed=True,
                    tags=['VIP', 'CAMP-20261001-fall', 'FC27-other', 'FC27-active', 'FC27-PS', 'CTRY-US'])}
        sync = WeeklySync(self.service, SimpleNamespace(audience=lambda _: contacts,
            write=lambda event: writes.append(event) or 'accepted'))
        sync.preview()
        sync.run()
        preview = sync.state()['runs'][0]['counts']
        self.assertEqual((0, 1, 1, 1), tuple(preview[key] for key in ('new','update','upgrade','stage_change')))
        sync.configure('admin', True, 0)
        sync.run()
        event, = writes
        self.assertEqual(dict(id='original', ignore_flow='Y',
                         tags=['VIP','CAMP-20261001-fall','FC27-high','FC27-churn','FC27-XBOX','CTRY-GB']), event['data'])

    def test_mamba_weekly_exports_missing_origin_and_412_and_limits_attempts(self):
        from maintenance_mamba_sync import MambaEventRejected, WeeklySync
        self.receipt_ledger()
        self.source.orders = [dict(order(str(i), f'buyer-{i}', i, f'b{i}@example.invalid'),
                                   paid_at='2026-10-10T10:00:00+08:00') for i in range(4)]
        writes, alerts = [], []
        def write(event):
            writes.append(event)
            if len(writes) == 1:
                raise MambaEventRejected('mamba_event_not_accepted')
            return 'accepted'
        contacts = {'b0@example.invalid': dict(origin=None, subscribed=True, tags=[])}
        sync = WeeklySync(self.service, SimpleNamespace(audience=lambda _: contacts, write=write),
                          SimpleNamespace(notify=alerts.append), limit=2)
        week = sync.preview()['week']
        sync.run()
        self.assertEqual(1, sync.state()['runs'][0]['counts']['deferred'])
        self.assertEqual([], writes)
        sync.configure('admin', True, 0)
        sync.run()
        sync.run()
        self.assertEqual(2, len(writes))
        self.assertEqual(['mamba_sync_limit'], alerts)
        result = next(item for item in sync.state()['runs'] if item['mode'] == 'live')
        self.assertEqual((2, 1, 1), tuple(result['counts'][key] for key in ('manual','written','deferred')))
        self.assertEqual(1, result['exclusions']['event_412'])
        self.assertEqual(1, result['exclusions']['missing_origin_id'])
        self.assertEqual([dict(email=f'b{i}@example.invalid', tags=['FC27-high','FC27-active']) for i in (0, 1)],
                         sync.manual_export(week, 'live'))

    def test_mamba_weekly_download_rechecks_callback_and_external_suppression(self):
        from maintenance_mamba_sync import WeeklySync
        ledger = self.receipt_ledger()
        reasons = ('list_unsubscribe', 'bounce', 'spam_complaint', 'mamba_unsubscribed', 'mamba_blacklist')
        self.source.orders = [dict(order(str(i), f'buyer-{i}', i+1, f'b{i}@example.invalid'),
                                  paid_at='2026-10-10T10:00:00+08:00') for i in range(6)]
        contacts = {f'b{i}@example.invalid': dict(origin=None, subscribed=True, tags=[]) for i in range(6)}
        sync = WeeklySync(self.service, SimpleNamespace(audience=lambda _: contacts))
        week = sync.preview()['week']
        sync.run()
        self.assertEqual(6, len(sync.manual_export(week, 'dry_run')))
        with ledger.connect() as db:
            for i, reason in enumerate(reasons):
                if i < 3:
                    db.execute('INSERT INTO events VALUES (?,?,?,?,?)',
                               (f'event-{i}', 'batch', f'B{i}@example.invalid', reason, int(self.now.timestamp())))
                else:
                    db.execute('INSERT INTO external_suppressions VALUES (?,?,?,?)',
                               (f' B{i}@example.invalid ', reason, 'fixture', self.now.timestamp()))
        self.assertEqual([dict(email='b5@example.invalid', tags=['FC27-high','FC27-active'])],
                         sync.manual_export(week, 'dry_run'))
        with patch('maintenance_email._coupon_receipt_db', side_effect=OSError('fixture')):
            with self.assertRaisesRegex(LookupError, 'mamba_sync_suppression_unavailable'):
                sync.manual_export(week, 'dry_run')

    def test_mamba_weekly_preserves_ultra_tag_and_prioritizes_deferred_existing(self):
        from maintenance_mamba_sync import WeeklySync
        self.source.orders = [dict(order(str(i), f'buyer-{i}', i+1, f'b{i}@example.invalid'),
                                  amount_usd='3000', paid_at='2026-10-10T10:00:00+08:00') for i in range(3)]
        contacts = {f'b{i}@example.invalid': dict(origin=f'mamba-{i}', subscribed=True,
                    tags=['FC27-high', 'FC27-active', 'VIP']) for i in range(3)}
        writes = []
        def write(event):
            writes.append(event)
            body = event['data']
            if event['endpoint'] == 'customers/update':
                contacts['b' + body['id'][-1] + '@example.invalid']['tags'] = body['tags']
            return 'accepted'
        adapter = SimpleNamespace(audience=lambda _: contacts, write=write)
        sync = WeeklySync(self.service, adapter, limit=1)
        sync.preview()
        sync.run()
        self.assertEqual(3, sync.state()['runs'][0]['counts']['upgrade'])
        sync.configure('admin', True, 0)
        sync.run()
        self.assertEqual(['VIP','FC27-ultra','FC27-active'], writes[0]['data']['tags'])
        contacts['b1@example.invalid']['tags'] = ['VIP','FC27-ultra','FC27-active']
        self.tick(7, run=False)
        self.source.orders.append(dict(order('fresh', 'fresh', 4, 'new@example.invalid'),
                                       paid_at='2026-10-16T10:00:00+08:00'))
        WeeklySync(self.service, adapter, limit=1).run()
        self.assertEqual(['mamba-0','mamba-2'], [event['data']['id'] for event in writes])

    def test_mamba_audience_allows_less_than_half_percent_change(self):
        from maintenance_mamba_sync import MambaAudience
        adapter = MambaAudience()
        def pages(count):
            return iter([
                dict(page=1, total_count=6000, total_pages=2, data=[{}] * 5000),
                dict(page=2, total_count=count, total_pages=2, data=[{}] * (count - 5000)),
            ])
        responses = pages(6029)
        with patch.object(adapter, '_request', side_effect=responses):
            self.assertEqual({}, adapter.audience(set(), scan_suppressions=False))
        with patch.object(adapter, '_request', side_effect=pages(6030)):
            with self.assertRaisesRegex(ValueError, 'mamba_audience_coverage'):
                adapter.audience(set(), scan_suppressions=False)

    def test_mamba_weekly_carries_deferred_new_buyer_into_next_week(self):
        from maintenance_mamba_sync import WeeklySync
        self.source.orders = [dict(order(str(i), f'customer-{i}', i, f'b{i}@example.invalid'),
                                   paid_at='2026-10-10T10:00:00+08:00') for i in range(2)]
        contacts = {}
        def write(event):
            body = event['data']
            contacts[body['email']] = dict(origin=body['id'], tags=body['tags'], subscribed=True)
            return 'accepted'
        adapter = SimpleNamespace(audience=lambda _: contacts, write=write)
        sync = WeeklySync(self.service, adapter, limit=1)
        sync.preview()
        sync.run()
        sync.configure('admin', True, 0)
        sync.run()
        self.assertEqual({'b0@example.invalid'}, set(contacts))
        self.tick(7, run=False)
        restarted = WeeklySync(self.service, adapter, limit=1)
        restarted.run()
        self.assertEqual({'b0@example.invalid','b1@example.invalid'}, set(contacts))

    def test_mamba_weekly_counts_unverified_first_purchase_once_and_updates_matched_contact(self):
        from maintenance_mamba_sync import WeeklySync
        self.source.orders = [dict(order(str(i), f'customer-{i}', i, f'b{i}@example.invalid'),
                                   paid_at='2026-10-10T10:00:00+08:00', new_customer_flag=None) for i in range(2)]
        contacts = {'b0@example.invalid': dict(origin='fixture', tags=[], subscribed=True)}
        sync = WeeklySync(self.service, SimpleNamespace(audience=lambda _: contacts))
        sync.preview()
        sync.run()
        result, = sync.state()['runs']
        self.assertEqual((0, 1, 1), tuple(result['counts'][key] for key in ('new','update','skip')))
        self.assertEqual({'new_customer_unverified': 1}, result['exclusions'])

    def test_mamba_blacklist_import_is_admin_only_and_append_only(self):
        import maintenance_email as email
        directory = self.path.with_name('campaign-mail')
        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        controller = TrackingController(self.path.with_name('campaign-auth'), lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        request = dict(kind='hermes_customer_tracking', action='phase_mamba_blacklist_import',
                       csv='\ufeff邮箱,状态\r\n BLOCKED@example.invalid ,黑名单\r\n'
                           'inactive@example.invalid,不活跃\r\n')
        with patch.object(email, 'CHANNEL_DIR', directory), patch.object(email, 'CHANNEL_SOURCE', module):
            with self.assertRaises(PermissionError):
                controller.post('guest', request.copy())
            self.assertEqual((1, 1), tuple(controller.post('admin', request.copy())[1].values()))
            self.assertEqual(dict(added=0, skipped=2), controller.post('admin', request.copy())[1])
            controller.post('admin', dict(request, csv='email\r\nnext@example.invalid\r\n'))
            self.assertEqual({'blocked@example.invalid': {'mamba_blacklist'}, 'next@example.invalid': {'mamba_blacklist'}},
                             email.read_coupon_activity(suppressions=True)['suppressed'])

    def test_campaign_preview_returns_a_task_before_slow_calculation_finishes(self):
        controller = TrackingController(self.path.parent / 'campaign-task-auth',
                                        lambda user: user in ('admin', 'another-admin'), auto_start=False)
        filters = dict(tier='high', platform='PS', engaged=True)
        response = dict(count=149, excluded={}, as_of=self.source.current.isoformat(), fingerprint='fixture')
        entered, release, finished = Event(), Event(), Event()

        def preview(selection):
            self.assertEqual(filters, selection)
            entered.set()
            self.assertTrue(release.wait(30))
            finished.set()
            return response

        payload = dict(kind='hermes_customer_tracking', action='phase_campaign_preview', filters=filters)
        campaigns = SimpleNamespace(preview=preview)
        with patch.object(controller, 'phase', return_value=SimpleNamespace(campaigns=campaigns)):
            with ThreadPoolExecutor(max_workers=1) as http:
                pending = http.submit(controller.post, 'admin', payload)
                try:
                    status, accepted = pending.result(timeout=1)
                    self.assertEqual(202, status)
                    self.assertTrue(entered.wait(2))
                    self.assertFalse(finished.is_set())
                    self.assertEqual(accepted, controller.post('admin', payload)[1])
                    params = dict(mode=['hermes'], structure=['customer_tracking'],
                                  view=['phase_campaign_task'], task_id=[accepted['task_id']])
                    self.assertEqual('pending', controller.get('admin', params)[1]['state'])
                    self.assertEqual(dict(state='expired'), controller.get('another-admin', params)[1])
                finally:
                    release.set()
                controller.campaign_tasks.executor.shutdown(wait=True)
                self.assertEqual(dict(state='ready', result=response), controller.get('admin', params)[1])
                self.assertEqual(accepted, controller.post('admin', payload)[1])

    def test_changed_campaign_prepare_discards_reusable_preview(self):
        controller = TrackingController(self.path.parent / 'campaign-stale-task', lambda user: user == 'admin',
                                        auto_start=False)
        self.addCleanup(controller.campaign_tasks.executor.shutdown)
        filters = dict(tier='high', platform='PS', engaged=True)
        preview = dict(kind='hermes_customer_tracking', action='phase_campaign_preview', filters=filters)
        prepare = dict(preview, action='phase_campaign_prepare', method='csv', name='Test', slug='test',
                       planned_at='2026-12-20T18:00+08:00', fingerprint='original')

        def changed(*args):
            raise ValueError('campaign_preview_changed')

        def finish(task_id):
            params = dict(mode=['hermes'], structure=['customer_tracking'],
                          view=['phase_campaign_task'], task_id=[task_id])
            for _ in range(400):
                answer = controller.get('admin', params)[1]
                if answer['state'] != 'pending':
                    return answer
                Event().wait(0.005)
            self.fail('campaign task did not finish')

        service = SimpleNamespace(campaigns=SimpleNamespace(preview=lambda _: {'count': 149}, prepare=changed))
        with patch.object(controller, 'phase', return_value=service):
            original = controller.post('admin', preview)[1]['task_id']
            self.assertEqual('ready', finish(original)['state'])
            self.assertEqual(original, controller.post('admin', preview)[1]['task_id'])
            task = controller.post('admin', prepare)[1]['task_id']
            self.assertEqual(dict(state='failed', error='campaign_preview_changed'), finish(task))
            self.assertEqual(dict(state='expired'), finish(original))
            fresh = controller.post('admin', preview)[1]['task_id']
            self.assertNotEqual(original, fresh)
            self.assertEqual('ready', finish(fresh)['state'])

    def test_campaign_preview_does_not_rescan_coverage_per_buyer_or_read_mamba(self):
        from maintenance_campaigns import Campaigns

        class CountedIntervals(list):
            visited = 0

            def __getitem__(self, index):
                self.visited += 1
                return super().__getitem__(index)

            def __iter__(self):
                for interval in super().__iter__():
                    self.visited += 1
                    yield interval

        stop = self.source.current
        start = stop - timedelta(days=366)
        jobs = [dict(site='266', state='complete', start=(start + timedelta(days=i)).isoformat(),
                     end=(start + timedelta(days=i + 1)).isoformat()) for i in range(366)]
        orders = [dict(order(str(i), f'buyer-{i}', i, f'b{i}@example.invalid'),
                       paid_at=(stop - timedelta(days=180)).isoformat()) for i in range(30)]
        facts = Facts(dict(cutoff=stop.isoformat()), orders, reversed(jobs), self.source.token())
        facts.intervals = CountedIntervals(facts.intervals)
        with patch.object(self.service, 'facts', return_value=facts), patch.object(
                self.service.mamba_sync.adapter, 'audience', side_effect=AssertionError('preview read Mamba')) as audience:
            campaigns = Campaigns(self.service, self.service.mamba_sync.adapter,
                                  lambda **_: dict(suppressed={}, sends={}))
            result = campaigns.preview(dict(stage='long_lost', engaged=False))
            audience.assert_not_called()
        self.assertEqual(30, result['count'])
        self.assertEqual({}, result['excluded'])
        self.assertLessEqual(facts.intervals.visited, 60)

    def test_coverage_preserves_gaps_and_cutoff_across_overlapping_jobs(self):
        def at(day):
            return datetime(2026, 10, day, tzinfo=SH)

        def job(start, end, *, site='266', state='complete'):
            return dict(site=site, state=state, start=at(start).isoformat(), end=at(end).isoformat())

        facts = Coverage(dict(cutoff=at(10).isoformat()),
                         [job(7, 12), job(4, 6), job(1, 5), job(6, 7, site='999'),
                          job(6, 7, state='pending'), job(2, 3)], ('test', '1'))
        self.assertTrue(facts.covered(at(1), at(6)))
        self.assertFalse(facts.covered(at(1), at(7)))
        self.assertTrue(facts.covered(at(7), at(10)))
        self.assertFalse(facts.covered(at(7), at(11)))
        self.assertTrue(facts.covered(at(6), at(6)))
        self.assertFalse(facts.covered(at(11), at(11)))

    def test_campaign_date_filter_keeps_all_eligible_october_november_buyers(self):
        from maintenance_campaigns import Campaigns
        from maintenance_email import campaign_mail_history

        self.now = datetime(2026, 12, 11, 9, tzinfo=SH)
        self.source.current = self.now.replace(hour=0)
        self.source.orders = [
            dict(order('oct', 'oct', 1, 'oct@example.invalid'), paid_at='2026-10-01T00:00:00+08:00'),
            dict(order('nov', 'nov', 2, 'nov@example.invalid'), paid_at='2026-11-30T23:59:59+08:00'),
            dict(order('repurchase', 'nov', 2, 'nov@example.invalid'), paid_at='2026-12-06T12:00:00+08:00'),
            dict(order('dec', 'dec', 3, 'dec@example.invalid'), paid_at='2026-12-01T00:00:00+08:00'),
        ]
        campaigns = Campaigns(self.service, SimpleNamespace(audience=lambda _: {}),
                              lambda **_: dict(suppressed={}, sends={}))
        filters = dict(paid_from='2026-10-01', paid_through='2026-11-30')
        preview = campaigns.preview(filters)
        result = campaigns.prepare('admin', dict(name='Price drop', slug='price-drop', planned_at=self.now.isoformat(),
                                   filters=filters, fingerprint=preview['fingerprint'], method='csv'))
        self.assertEqual('utm_source=mamba&utm_medium=email&utm_campaign=CAMP-20261211-price-drop', result['utm_query'])
        campaigns.run()
        self.assertEqual(['nov@example.invalid', 'oct@example.invalid'],
                         [row['email'] for row in campaigns.export(result['tag'])['items']])
        self.assertEqual({'nov@example.invalid', 'oct@example.invalid'},
                         set(campaign_mail_history(self.service.ledger, self.now)))

    def test_campaign_reviews_from_actual_send_and_withholds_missing_profit(self):
        from maintenance_campaigns import Campaigns

        sent = datetime(2026, 12, 11, 9, tzinfo=SH)
        self.now, self.source.current = sent, sent.replace(hour=0)
        ga4_calls = []

        def ga4(tag, start, ends):
            ga4_calls.append((tag, start, ends))
            return {days: dict(state='ready', sessions=12, purchases=2, revenue_usd='38.00') for days in ends}

        def costs(numbers):
            self.assertNotIn('not-on-list', numbers)
            return {'first': '30'}, {}, {}, 'costs-fixture'

        suppressed = {}
        campaigns = Campaigns(self.service, SimpleNamespace(audience=lambda _: {}),
                              lambda **_: dict(suppressed=suppressed, sends={}), costs=costs, ga4=ga4)
        preview = campaigns.preview({'engaged': False})
        tag = campaigns.prepare('admin', dict(name='Price drop', slug='price-drop',
            planned_at=(sent + timedelta(hours=2)).isoformat(), filters={'engaged': False},
            fingerprint=preview['fingerprint'], method='csv'))['tag']
        campaigns.run()
        self.assertEqual(1, len(campaigns.export(tag)['items']))
        campaigns.record_sent('admin', tag, sent.isoformat(), 'fixture-campaign', 1, receipts={'delivered': 1})
        self.now = sent + timedelta(days=8)
        self.source.current, self.source.revision = self.now.replace(hour=0), '2'
        suppressed['buyer@example.net'] = {'mamba_unsubscribe'}
        for ident, when, usd, cny in [('before', sent - timedelta(seconds=1), '500', '500'),
                                      ('first', sent, '15', '100'),
                                      ('second', sent + timedelta(days=7), '20', '140'),
                                      ('last-edge', sent + timedelta(days=14), '200', '1400')]:
            self.source.orders.append(dict(order(ident), paid_at=when.isoformat(), amount_usd=usd, amount_rmb=cny,
                                           status_format='已完成', purchase_k='100'))
        self.source.orders.append(dict(order('not-on-list', 'new', 2, 'new@example.invalid'), paid_at=sent.isoformat()))
        report = campaigns.review(tag)
        seven, fourteen = report['windows']
        self.assertEqual(('ready', 'observing'), (seven['state'], fourteen['state']))
        self.assertEqual((tag, sent, {7: sent + timedelta(days=7)}), ga4_calls[-1])
        self.assertEqual((1, 1, '15.00', '70.00', '100'),
                         tuple(seven['outcomes'][k] for k in ('buyers', 'orders', 'amount_usd', 'gross_cny', 'coins_k')))
        self.assertEqual(12, seven['ga4']['sessions'])
        self.assertEqual(dict(count=None, rate=None), report['mamba']['events']['clicked'])
        campaigns.record_receipts(tag, {'clicked': 1, 'unsubscribed': 0}, link_clicks={'/Fc-27/Coins.html': 1})
        campaigns.record_sent('admin', tag, sent.isoformat(), 'fixture-campaign', 1, receipts={'delivered': 1})
        with self.assertRaisesRegex(ValueError, 'campaign_receipt_counts'):
            campaigns.record_receipts(tag, {'bounced': 2})
        receipts = campaigns.review(tag)['mamba']
        self.assertEqual(self.now.isoformat(), receipts['as_of'])
        self.assertEqual(dict(count=1, rate=1.0), receipts['events']['clicked'])
        self.assertEqual(dict(count=0, rate=0), receipts['events']['unsubscribed'])
        self.assertEqual(dict(count=1, rate=1.0), receipts['links']['/Fc-27/Coins.html'])
        self.assertEqual(dict(count=1, rate=1.0), receipts['events']['delivered'])
        self.now = sent + timedelta(days=15)
        self.source.current, self.source.revision = self.now.replace(hour=0), '3'
        seven, fourteen = campaigns.review(tag)['windows']
        self.assertEqual(('ready', 'ready'), (seven['state'], fourteen['state']))
        self.assertEqual((2, '35.00', 1, None), tuple(fourteen['outcomes'][k] for k in
                         ('orders', 'amount_usd', 'unknown_gross_orders', 'gross_cny')))

    def test_campaign_ga4_accepts_empty_reports_without_metric_headers(self):
        from maintenance_campaign_effects import ga4_reports

        start = datetime(2026, 12, 11, 9, tzinfo=SH)
        metadata = dict(timeZone='Asia/Shanghai', currencyCode='USD')
        reports = [dict(kind='analyticsData#runReport', metadata=metadata),
                   dict(kind='analyticsData#runReport', metadata=metadata, rowCount=0, rows=[])]
        reader = SimpleNamespace(request=lambda *_: dict(reports=reports))
        result = ga4_reports(reader, 'CAMP-20261211-price-drop', start,
                             {7: start + timedelta(days=7), 14: start + timedelta(days=14)})

        for days, through_date in ((7, '2026-12-18'), (14, '2026-12-25')):
            self.assertEqual(dict(state='no_rows', sessions=0, purchases=0, revenue_usd='0.00',
                                  from_date='2026-12-11', through_date=through_date,
                                  timezone='Asia/Shanghai'), result[days])

    def test_campaign_ga4_rejects_malformed_reports(self):
        from maintenance_campaign_effects import ga4_reports

        start = datetime(2026, 12, 11, 9, tzinfo=SH)
        metadata = dict(timeZone='Asia/Shanghai', currencyCode='USD')
        metrics = [dict(name=k) for k in ('sessions', 'ecommercePurchases', 'purchaseRevenue')]
        for report in (
            {},
            dict(metadata=dict(timeZone='Asia/Shanghai')),
            dict(metadata=metadata, rowCount=1),
            dict(metadata=metadata, rowCount=False),
            dict(metadata=metadata, rows=None),
            dict(metadata=metadata, metricHeaders=None),
            dict(metadata=metadata, metricHeaders=[dict(name='unexpectedMetric')]),
            dict(metadata=metadata, rowCount=1, rows=[dict(metricValues=[dict(value='1')] * 3)]),
            dict(metadata=metadata, rowCount=1, metricHeaders=metrics, rows=[{}]),
            dict(metadata=metadata, rowCount=1, metricHeaders=metrics, rows=[dict(metricValues=[])]),
        ):
            with self.subTest(report=report):
                reader = SimpleNamespace(request=lambda *_: dict(reports=[report]))
                result = ga4_reports(reader, 'CAMP-20261211-price-drop', start,
                                     {7: start + timedelta(days=7)})[7]
                self.assertEqual(('unavailable', 'GA4_INVALID_RESPONSE'),
                                 (result['state'], result.get('reason')))
                self.assertNotIn('sessions', result)

    def test_campaign_ga4_matches_both_mamba_sources_case_insensitively_and_excludes_thresholded_results(self):
        from maintenance_campaign_effects import ga4_reports

        start = datetime(2026, 12, 11, 9, tzinfo=SH)
        tag = 'CAMP-20261211-price-drop'

        def request(source, url, payload):
            self.assertEqual('ga4', source)
            self.assertTrue(url.endswith('/541418940:batchRunReports'))
            seven, fourteen = payload['requests']
            self.assertEqual([dict(startDate='2026-12-11', endDate='2026-12-18')], seven['dateRanges'])
            self.assertEqual([dict(startDate='2026-12-11', endDate='2026-12-25')], fourteen['dateRanges'])
            for report in (seven, fourteen):
                filters = {item['filter']['fieldName']: item['filter']
                           for item in report['dimensionFilter']['andGroup']['expressions']}
                self.assertEqual(dict(values=['mamba', 'mambasend'], caseSensitive=False),
                                 filters.pop('sessionManualSource').get('inListFilter'))
                self.assertEqual({'sessionManualMedium': 'email', 'sessionManualCampaignName': tag},
                                 {field: item['stringFilter']['value'] for field, item in filters.items()})
                self.assertTrue(all(item['stringFilter']['caseSensitive'] and
                                    item['stringFilter']['matchType'] == 'EXACT' for item in filters.values()))
            metrics = [dict(name=k) for k in ('sessions', 'ecommercePurchases', 'purchaseRevenue')]
            # The fixture has attributed sessions only under the historical mambasend source.
            return dict(reports=[dict(rowCount=1, metricHeaders=metrics, rows=[
                dict(metricValues=[dict(value='56'), dict(value='2'), dict(value='38.75')])],
                metadata=dict(timeZone='Asia/Shanghai', currencyCode='USD')),
                dict(metadata=dict(subjectToThresholding=True))])

        result = ga4_reports(SimpleNamespace(request=request), tag, start,
                             {7: start + timedelta(days=7), 14: start + timedelta(days=14)})
        self.assertEqual(dict(state='ready', sessions=56, purchases=2, revenue_usd='38.75',
                              from_date='2026-12-11', through_date='2026-12-18', timezone='Asia/Shanghai'), result[7])
        self.assertEqual('GA4_INCOMPLETE_REPORT', result[14]['reason'])
        self.assertNotIn('sessions', result[14])

    def test_campaign_filters_imports_records_and_reviews_exact_recipients(self):
        from maintenance_campaigns import Campaigns
        self.now = datetime(2026, 11, 2, 8, tzinfo=SH)
        self.source.current = self.now.replace(hour=0)
        self.source.orders = [
            dict(order(str(i), f'buyer-{i}', i, f'b{i}@example.invalid'),
                 paid_at='2026-10-09T12:00:00+08:00', platform=platform, country='GB' if i != 5 else 'US')
            for i, platform in enumerate(('PS', 'PS', 'PS', 'PC', 'PS', 'PS'), 0)
        ]
        writes = []
        activity = dict(suppressed={'b1@example.invalid': {'mamba_blacklist'}},
                        sends={'recent': dict(recipient='b2@example.invalid', at=self.now - timedelta(days=2), events={})})
        def audience(wanted):
            self.assertEqual({'b0@example.invalid','b4@example.invalid'}, wanted)
            return {'b0@example.invalid': dict(origin='mamba-0', tags=['VIP','FC27-high'], subscribed=True)}
        campaigns = Campaigns(self.service, SimpleNamespace(audience=audience,
                              write=lambda event: writes.append(event) or 'accepted'), lambda **_: activity)
        filters = dict(tier='high', stage='silent', platform='PS', country='GB',
                       min_days=20, max_days=30, min_spend='500', engaged=True)
        preview = campaigns.preview(filters)
        self.assertEqual(2, preview['count'])
        self.assertEqual(dict(blacklisted=1, recent_auto_email=1), preview['excluded'])
        self.assertEqual([], writes)
        send_at = self.now + timedelta(hours=1)
        tag = 'CAMP-20261102-fall'
        campaigns.prepare('admin', dict(name='Fall offer', slug='fall', planned_at=send_at.isoformat(),
                          filters=filters, fingerprint=preview['fingerprint'], method='events'))
        campaigns.run()
        campaigns.run()
        campaign, = campaigns.list()
        self.assertEqual((tag, 2, 'ready', 1, 1), tuple(campaign[key] for key in
                         ('tag','count','state','accepted','manual')))
        event, = writes
        self.assertEqual(dict(id='mamba-0', tags=['VIP','FC27-high',tag], ignore_flow='Y'), event['data'])
        self.assertEqual(dict(items=[dict(email='b4@example.invalid', tags=[tag])], filtered_count=0),
                         campaigns.export(tag))
        self.now = send_at + timedelta(days=8)
        self.source.current = self.now.replace(hour=0)
        self.source.revision = '2'
        campaigns.record_sent('admin', tag, send_at.isoformat(), 'mamba-campaign-42', 1,
                              receipts={'delivered': 1, 'clicked': 0})
        sent, = campaigns.list()
        self.assertEqual((2, 2, 1), tuple(sent[key] for key in ('count','final_count','sent_count')))
        self.assertEqual(dict(delivered=1, clicked=0), sent['receipts'])
        for i, hours, gid, amount, coupons in [(0, 1, '1327', '25.25', [{}]), (4, 2, '1327', '50', []),
                                              (1, 2, '1327', '75', []), (0, 3, '833', '80', []),
                                              (0, 168, '1327', '90', [])]:
            self.source.orders.append(dict(order(f'{i}-{hours}-{gid}', f'buyer-{i}', i, f'b{i}@example.invalid'),
                paid_at=(send_at + timedelta(hours=hours)).isoformat(), gid=gid, amount_usd=amount, coupons=coupons))
        review = campaigns.review(tag)
        self.assertEqual((2, '75.25', 1, None), tuple(review[key] for key in
                         ('orders','amount_usd','coupon_orders','utm_orders')))
        self.assertEqual('any_coupon', review['coupon_scope'])

    def test_campaign_retry_recovers_original_event_and_continues_only_pending_members(self):
        from maintenance_campaigns import Campaigns
        self.source.orders = [order(str(i), f'buyer-{i}', i+1, f'b{i}@example.invalid') for i in range(4)]
        auto_sends = {}
        activity = lambda **_: dict(suppressed={}, sends=auto_sends)
        contacts = {f'b{i}@example.invalid': dict(origin=f'original-{i}', tags=['keep'], subscribed=True)
                    for i in (0, 1, 3)}
        attempts = []
        def write(event):
            attempts.append(event)
            if len(attempts) == 2:
                raise OSError('fixture timed out')
            return 'accepted'
        adapter = SimpleNamespace(audience=lambda wanted: {key: contacts[key] for key in wanted if key in contacts},
                                  write=write)
        campaigns = Campaigns(self.service, adapter, activity)
        preview = campaigns.preview({})
        tag = campaigns.prepare('admin', dict(name='Retry', slug='retry', planned_at=self.now.isoformat(),
            filters={}, fingerprint=preview['fingerprint'], method='events'))['tag']
        campaigns.run()
        self.assertEqual('attention', campaigns.list()[0]['state'])
        self.assertEqual(2, len(attempts))
        self.assertEqual([dict(email='b2@example.invalid', tags=[tag])], campaigns.export(tag)['items'])
        original = attempts[1]
        auto_sends['prior-auto'] = dict(recipient='b1@example.invalid', at=self.now, events={})
        restarted = Campaigns(self.service, adapter, activity)
        restarted.retry_import(tag)
        restarted.run()
        self.assertEqual(original, attempts[2])
        self.assertEqual(['original-0','original-1','original-1','original-3'],
                         [event['data']['id'] for event in attempts])
        row, = restarted.list()
        self.assertEqual((3, 0, 'ready'), tuple(row[key] for key in ('accepted','unresolved','state')))

    def test_campaign_events_timeout_keeps_handoff_and_recovers_despite_recent_mail(self):
        from maintenance_campaigns import Campaigns
        from maintenance_email import campaign_mail_history

        channel = self.receipt_ledger()
        address = 'buyer@example.net'
        self.source.orders = [order()]
        contact = dict(origin='fixture', subscribed=True, tags=[])
        attempts, submitting_history = [], []

        def submit(event):
            attempts.append(event)
            submitting_history.extend(campaign_mail_history(self.service.ledger, self.now)[address])
            contact['tags'] = event['data']['tags']
            raise TimeoutError('fixture: provider applied the tag before timeout')

        campaigns = Campaigns(self.service, SimpleNamespace(audience=lambda _: {address: contact}, write=submit))
        tag = self.prepare_frequency_campaign(campaigns, 'timeout-precontact', 'events')
        started = self.now.timestamp()
        campaigns.run()
        self.assertEqual(1, campaigns.list()[0]['unresolved'])
        self.assertEqual([started], submitting_history)
        self.assertEqual([started], campaign_mail_history(self.service.ledger, self.now)[address])

        self.now += timedelta(hours=1)
        self.receipt_send(channel, 'prior-auto', self.now, address=address)
        campaigns.retry_import(tag)
        campaigns.run()
        self.assertEqual(1, len(attempts))
        self.assertEqual((1, 0, 'ready'), tuple(campaigns.list()[0][key] for key in ('accepted','unresolved','state')))
        self.assertEqual([started], campaign_mail_history(self.service.ledger, self.now)[address])

    def test_campaign_events_explicit_rejection_releases_handoff(self):
        from maintenance_campaigns import Campaigns
        from maintenance_email import campaign_mail_history
        from maintenance_mamba_sync import MambaEventRejected

        self.receipt_ledger()
        address = 'buyer@example.net'
        self.source.orders = [order()]
        def reject(event):
            raise MambaEventRejected('fixture rejection')
        campaigns = Campaigns(self.service, SimpleNamespace(
            audience=lambda _: {address: dict(origin='fixture', subscribed=True, tags=[])}, write=reject))
        self.prepare_frequency_campaign(campaigns, 'explicit-rejection', 'events')
        campaigns.run()
        self.assertEqual(1, campaigns.list()[0]['manual'])
        self.assertEqual([], campaign_mail_history(self.service.ledger, self.now)[address])

    def test_campaign_attention_send_counts_and_reviews_only_eligible_exported_members(self):
        from maintenance_campaigns import Campaigns
        self.source.orders = [order(str(i), f'buyer-{i}', i+1, f'b{i}@example.invalid') for i in range(6)]
        blocked = {}
        activity = lambda **_: dict(suppressed=blocked, sends={})
        contacts = {'b5@example.invalid': dict(origin='original-5', tags=[], subscribed=True)}
        def write(event):
            raise OSError('fixture timed out')
        campaigns = Campaigns(self.service, SimpleNamespace(audience=lambda _: contacts, write=write), activity)
        preview = campaigns.preview({})
        sent_at = self.now
        tag = campaigns.prepare('admin', dict(name='Partial', slug='partial', planned_at=sent_at.isoformat(),
            filters={}, fingerprint=preview['fingerprint'], method='events'))['tag']
        campaigns.run()
        blocked['b4@example.invalid'] = {'mamba_blacklist'}
        first_csv = campaigns.export(tag)
        self.assertEqual((4, 1), (len(first_csv['items']), first_csv['filtered_count']))
        blocked['b3@example.invalid'] = {'list_unsubscribe'}
        second_csv = campaigns.export(tag)
        self.assertEqual((3, 1), (len(second_csv['items']), second_csv['filtered_count']))
        row, = campaigns.list()
        self.assertEqual((6, 4, 1, 1), tuple(row[key] for key in ('count','final_count','excluded','unresolved')))
        campaigns.record_sent('admin', tag, sent_at.isoformat(), None, 2, coupon_id='812')
        row, = campaigns.list()
        self.assertEqual((4, 2, '812', {}), tuple(row[key] for key in ('final_count','sent_count','coupon_id','receipts')))
        blocked['b2@example.invalid'] = {'spam_complaint'}
        self.now = sent_at + timedelta(days=8)
        self.source.current = self.now.replace(hour=0)
        self.source.revision = '2'
        when = (sent_at + timedelta(hours=4)).isoformat()
        for i in range(6):
            self.source.orders.append(dict(order(f'paid-{i}', f'buyer-{i}', i+1, f'b{i}@example.invalid'),
                                           paid_at=when, amount_usd='10'))
        self.admin.logs = lambda *_: [
            dict(order_no='paid-0', use_time=when, memberCoupon=dict(coupon_id=812)),
            dict(order_no='paid-0', use_time=when, coupon_id=812),
            dict(order_no='paid-1', use_time=when, coupon_id=999),
            dict(order_no='paid-2', use_time=when, coupon_id=812),
        ]
        report = campaigns.review(tag)
        self.assertEqual((2, '20.00', 1, 'campaign_coupon'), tuple(report[key] for key in
                         ('orders','amount_usd','coupon_orders','coupon_scope')))

    def test_campaign_recovers_submitting_from_same_origin_tag_readback(self):
        from maintenance_campaigns import Campaigns
        self.source.orders = [order()]
        activity = lambda **_: dict(suppressed={}, sends={})
        contact = dict(origin='same-original', tags=['VIP'], subscribed=True)
        def interrupted(event):
            contact['tags'] = event['data']['tags']
            raise KeyboardInterrupt
        adapter = SimpleNamespace(audience=lambda _: {'buyer@example.net': contact}, write=interrupted)
        campaigns = Campaigns(self.service, adapter, activity)
        preview = campaigns.preview({})
        tag = campaigns.prepare('admin', dict(name='Readback', slug='readback', planned_at=self.now.isoformat(),
            filters={}, fingerprint=preview['fingerprint'], method='events'))['tag']
        with self.assertRaises(KeyboardInterrupt):
            campaigns.run()
        self.now += timedelta(minutes=21)
        restarted = Campaigns(self.service, adapter, activity)
        restarted.run()
        self.assertEqual('attention', restarted.list()[0]['state'])
        restarted.retry_import(tag)
        restarted.run()
        self.assertEqual((1, 0, 'ready'),
                         tuple(restarted.list()[0][key] for key in ('accepted','unresolved','state')))

    def test_campaign_reconciles_unknown_after_recording_send_without_writing_again(self):
        from maintenance_campaigns import Campaigns
        sent_at = self.now
        self.source.orders = [order()]
        contact = dict(origin='original', tags=['VIP'], subscribed=True)
        reads, writes = [], []

        def audience(wanted, *, scan_suppressions=True):
            reads.append(scan_suppressions)
            self.assertEqual({'buyer@example.net'}, wanted)
            return {'buyer@example.net': contact}

        def write(event):
            self.assertFalse(writes)
            writes.append(event['source_id'])
            contact['tags'] = event['data']['tags']
            raise OSError('fixture timed out after tagging')

        campaigns = Campaigns(self.service, SimpleNamespace(audience=audience, write=write),
                              lambda **_: dict(suppressed={}, sends={}))
        preview = campaigns.preview({})
        tag = campaigns.prepare('admin', dict(name='Unknown', slug='unknown', planned_at=sent_at.isoformat(),
            filters={}, fingerprint=preview['fingerprint'], method='events'))['tag']
        campaigns.run()
        campaigns.record_sent('admin', tag, sent_at.isoformat(), None, 1)
        self.source.orders.append(dict(order('paid'), amount_usd='25',
                                       paid_at=(sent_at + timedelta(hours=2)).isoformat()))
        self.now = sent_at + timedelta(days=8)
        self.source.current = self.now.replace(hour=0)
        self.source.revision = '2'
        before = campaigns.review(tag)
        self.assertEqual(0, before['orders'])
        contact['origin'] = 'different-origin'
        campaigns.retry_import(tag)
        campaigns.run()
        self.assertEqual(1, before['pending_members'])
        self.assertEqual(1, campaigns.review(tag)['pending_members'])
        contact['origin'] = 'original'
        campaigns.retry_import(tag)
        campaigns.run()
        self.assertEqual([True, False, False], reads)
        self.assertEqual(1, len(writes))
        entry, = campaigns.list()
        self.assertEqual((1, 1, 0), tuple(entry[key] for key in ('final_count','sent_count','unresolved')))
        report = campaigns.review(tag)
        self.assertEqual((1, '25.00', 0), tuple(report[key] for key in ('orders','amount_usd','pending_members')))

    def test_campaign_excludes_recent_reminders_from_preview_and_csv_export(self):
        from maintenance_campaigns import Campaigns
        from maintenance_email import MambaOutbox, REMINDER_MODES

        channel = self.receipt_ledger()
        channel.save(dict(provider='mamba', secret='fixture', from_email='sender@example.invalid',
                          from_name='FS', reply_to='reply@example.invalid'))
        channel.sender = lambda *_: (200, dict(batch_id='fixture', status='all_success', total_accepted_recipients=1))
        self.source.orders = [order()]
        campaigns = Campaigns(self.service, SimpleNamespace(audience=lambda _: {}))
        preview = campaigns.preview({})
        tag = campaigns.prepare('admin', dict(name='Reminder gate', slug='reminder-gate', planned_at=self.now.isoformat(),
            filters={}, fingerprint=preview['fingerprint'], method='csv'))['tag']
        campaigns.run()
        with patch('maintenance_email.time', return_value=self.now.timestamp()):
            result = MambaOutbox(lambda: channel).send(
                dict(batch='FCSM_' + '1' * 32, email='buyer@example.net'),
                dict(revision='fixture', subject='Reminder', html='<p>Reminder</p>'), self.now,
                mode=REMINDER_MODES['register'], original_batch='FCSM_' + '2' * 32)
        self.assertEqual('accepted', result)

        preview = campaigns.preview({})
        self.assertEqual((0, {'recent_auto_email': 1}), (preview['count'], preview['excluded']))
        self.assertEqual(dict(items=[], filtered_count=1), campaigns.export(tag))

    def test_campaign_frequency_rechecks_preview_events_and_export(self):
        from maintenance_campaigns import Campaigns
        from maintenance_email import REMINDER_MODES

        channel = self.receipt_ledger()
        self.source.orders = [order()]
        writes = []
        campaigns = Campaigns(self.service, SimpleNamespace(
            audience=lambda _: {'buyer@example.net': dict(origin='fixture', subscribed=True, tags=[])},
            write=writes.append))
        csv = self.prepare_frequency_campaign(campaigns, 'csv', 'csv')
        campaigns.run()
        self.prepare_frequency_campaign(campaigns, 'next-event', 'events')
        for days, state, mode in ((8, 'accepted', 'maintenance_coupon'), (13, 'sending', REMINDER_MODES['register']),
                                  (18, 'unknown', REMINDER_MODES['expiry']), (23, 'accepted', 'maintenance_coupon')):
            self.receipt_send(channel, f'frequency-{days}', self.now - timedelta(days=days), state=state, mode=mode)
        preview = campaigns.preview({})
        self.assertEqual((0, {'frequency_30d': 1}), (preview['count'], preview['excluded']))
        campaigns.run()
        self.assertEqual([], writes)
        self.assertEqual(dict(items=[], filtered_count=1), campaigns.export(csv))

    def prepare_frequency_campaign(self, campaigns, slug, method='csv'):
        preview = campaigns.preview({})
        return campaigns.prepare('admin', dict(name=slug, slug=slug, planned_at=self.now.isoformat(), filters={},
                                 fingerprint=preview['fingerprint'], method=method))['tag']

    def test_mamba_campaign_rechecks_opt_out_between_recipients(self):
        from maintenance_campaigns import Campaigns
        channel = self.receipt_ledger()
        addresses = ['first@example.invalid', 'second@example.invalid']
        self.source.orders = [order(str(i), f'buyer-{i}', i + 1, address) for i, address in enumerate(addresses)]
        submitted = []

        def write(event):
            submitted.append(event['data']['id'])
            with channel.connect() as db:
                db.execute('INSERT OR IGNORE INTO external_suppressions VALUES(?,?,?,?)',
                           (addresses[1], 'list_unsubscribe', 'manual_contact', self.now.timestamp()))

        adapter = SimpleNamespace(audience=lambda _: {a: dict(origin=a.split('@')[0], subscribed=True, tags=[])
                                                      for a in addresses}, write=write)
        campaigns = Campaigns(self.service, adapter)
        self.prepare_frequency_campaign(campaigns, 'events-stop-contact', 'events')
        campaigns.run()
        self.assertEqual(['first'], submitted)
        self.assertEqual(1, campaigns.list()[0]['excluded'])

    def test_campaign_events_recheck_new_auto_receipts_between_recipients(self):
        from maintenance_campaigns import Campaigns
        from maintenance_email import REMINDER_MODES

        channel = self.receipt_ledger()
        addresses = ['first@example.invalid', 'second@example.invalid']
        self.source.orders = [order(str(i), f'buyer-{i}', i + 1, address) for i, address in enumerate(addresses)]
        submitted = []

        def write(event):
            submitted.append(event['data']['id'])
            self.receipt_send(channel, 'in-flight', self.now, address=addresses[1], state='sending',
                              mode=REMINDER_MODES['register'])

        adapter = SimpleNamespace(audience=lambda _: {address: dict(origin=address.split('@')[0], subscribed=True, tags=[])
                                  for address in addresses}, write=write)
        campaigns = Campaigns(self.service, adapter)
        self.prepare_frequency_campaign(campaigns, 'events-shared-frequency', 'events')
        campaigns.run()
        self.assertEqual(['first'], submitted)
        self.assertEqual(1, campaigns.list()[0]['excluded'])
        from maintenance_email import campaign_mail_history
        self.assertEqual([self.now.timestamp()], campaign_mail_history(self.service.ledger, self.now)[addresses[0]])

    def test_campaign_export_reserves_once_until_void_or_send_backfill(self):
        from maintenance_campaigns import Campaigns
        from maintenance_email import MambaOutbox, campaign_mail_history

        channel = self.receipt_ledger()
        self.source.orders = [order()]
        campaigns = Campaigns(self.service, SimpleNamespace(audience=lambda _: {}))
        tag = self.prepare_frequency_campaign(campaigns, 'first')
        campaigns.run()
        duplicate = self.prepare_frequency_campaign(campaigns, 'second')
        campaigns.run()
        initial = self.now
        self.assertEqual(1, len(campaigns.export(tag)['items']))
        self.assertEqual('frequency_72h', MambaOutbox(lambda: channel, ledger=self.service.ledger).send(
            dict(batch='FCSM_' + 'E' * 32, email='buyer@example.net'), {}, self.now))
        self.now += timedelta(hours=1)
        self.assertEqual([initial.timestamp()], campaign_mail_history(self.service.ledger, self.now)['buyer@example.net'])
        self.assertEqual(1, len(campaigns.export(tag)['items']))
        self.assertEqual(dict(items=[], filtered_count=1), campaigns.export(duplicate))
        campaigns.void('admin', tag)
        tag = self.prepare_frequency_campaign(campaigns, 'final')
        campaigns.run()
        self.assertEqual(1, len(campaigns.export(tag)['items']))
        first_export = self.now
        self.now += timedelta(hours=1)
        campaigns.record_sent('admin', tag, self.now.isoformat(), None, 1)
        self.assertEqual([first_export.timestamp()], campaign_mail_history(self.service.ledger, self.now)['buyer@example.net'])
        self.assertEqual({'frequency_72h': 1}, campaigns.preview({})['excluded'])
        with self.assertRaisesRegex(ValueError, 'campaign_void_unavailable'):
            campaigns.void('admin', tag)

    def test_mamba_xlsx_export_preserves_template_and_reuses_campaign_handoff(self):
        from base64 import b64decode
        from io import BytesIO
        from openpyxl import load_workbook
        from maintenance_campaigns import Campaigns
        from maintenance_email import campaign_mail_history

        channel = self.receipt_ledger()
        addresses = ['first@example.invalid', 'second@example.invalid', 'blocked@example.invalid']
        self.source.orders = [order(str(i), f'buyer-{i}', i+1, address) for i, address in enumerate(addresses)]
        campaigns = Campaigns(self.service, SimpleNamespace(audience=lambda _: {}))
        tag = self.prepare_frequency_campaign(campaigns, 'mamba-template')
        campaigns.run()
        with channel.connect() as db:
            db.execute('INSERT INTO external_suppressions VALUES(?,?,?,?)',
                       (addresses[2], 'mamba_blacklist', 'fixture', self.now.timestamp()))
        self.receipt_send(channel, 'recent', self.now - timedelta(hours=1), address=addresses[1])
        controller = TrackingController(self.path.with_name('xlsx-auth'), lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        payload = dict(kind='hermes_customer_tracking', action='phase_campaign_export', tag=tag, format='xlsx')
        with self.assertRaises(PermissionError):
            controller.post('guest', payload)
        status, export = controller.post('admin', payload)
        self.assertEqual((200, f'{tag}-mamba.xlsx', 1, 2),
                         (status, export['filename'], export['count'], export['filtered_count']))
        workbook = load_workbook(BytesIO(b64decode(export['xlsx'])))
        self.addCleanup(workbook.close)
        self.assertEqual(['Sheet1'], workbook.sheetnames)
        sheet = workbook['Sheet1']
        self.assertEqual('说明：不要删除和修改黄色背景行，手机号码、邮箱必须填写一个。如果手机号没有国家区号，填写国家二字代码即可',
                         sheet['A1'].value)
        self.assertEqual(('First name', 'Last name', '邮箱', '手机号码(包含国家区号例：+1**********)', '国家二字代码'),
                         tuple(cell.value for cell in sheet[2]))
        self.assertEqual('A1:E1', str(sheet.merged_cells))
        self.assertEqual('FFFFFF00', sheet['C2'].fill.fgColor.rgb)
        self.assertEqual([(None, None, addresses[0], None, None)], list(sheet.values)[2:])
        exported_at = self.now.timestamp()
        self.now += timedelta(hours=1)
        self.assertEqual(dict(items=[dict(email=addresses[0], tags=[tag])], filtered_count=0),
                         campaigns.export(tag))
        self.assertEqual([exported_at], campaign_mail_history(self.service.ledger, self.now)[addresses[0]])

    def test_campaign_post_send_unsubscribe_keeps_export_history_and_excludes_orders(self):
        from maintenance_campaigns import Campaigns
        ledger = self.receipt_ledger()
        sent_at = self.now
        self.source.orders = [order()]
        campaigns = Campaigns(self.service, SimpleNamespace(audience=lambda _: {}))
        preview = campaigns.preview({})
        tag = campaigns.prepare('admin', dict(name='Export history', slug='export-history', planned_at=sent_at.isoformat(),
            filters={}, fingerprint=preview['fingerprint'], method='csv'))['tag']
        campaigns.run()
        self.assertEqual([dict(email='buyer@example.net', tags=[tag])], campaigns.export(tag)['items'])
        with ledger.connect() as db:
            db.execute('INSERT INTO external_suppressions VALUES(?,?,?,?)',
                       ('BUYER@example.net', 'list_unsubscribe', 'mamba_callback',
                        (sent_at + timedelta(hours=1)).timestamp()))
        self.now = sent_at + timedelta(days=8)
        self.source.current = self.now.replace(hour=0)
        self.source.revision = '2'
        self.source.orders.append(dict(order('paid'), amount_usd='25',
                                       paid_at=(sent_at + timedelta(hours=2)).isoformat()))
        campaigns.record_sent('admin', tag, sent_at.isoformat(), None, 1)
        entry, = campaigns.list()
        self.assertEqual((1, 1, 1, 0), tuple(entry[key] for key in ('final_count','manual','sent_count','excluded')))
        report = campaigns.review(tag)
        self.assertEqual((0, '0.00', 1), tuple(report[key] for key in ('orders','amount_usd','post_send_suppressed')))

    def test_campaign_batch_review_counts_exact_matching_payment_once(self):
        from maintenance_campaigns import coupon_orders
        start = self.now
        end = start + timedelta(days=7)
        sample = [dict(order_no='paid', use_time=start.isoformat(), memberCoupon=dict(grant_batch_no='bundle_1'))]
        orders = [dict(order_no='paid')]
        admin = SimpleNamespace(logs=lambda *_: sample * 2)
        self.assertEqual(1, coupon_orders(admin, orders, start, end, None, 'bundle_1'))
        self.assertEqual(0, coupon_orders(admin, orders, start, end, None, 'bundle_2'))
        admin.logs = lambda *_: (_ for _ in ()).throw(OSError('fixture unavailable'))
        self.assertIsNone(coupon_orders(admin, orders, start, end, None, 'bundle_1'))

    def test_mamba_weekly_marks_suppression_write_failure_and_alerts_immediately(self):
        import maintenance_email as email
        from maintenance_mamba_sync import MambaAudience, WeeklySync

        self.source.orders = []
        module = ROOT.parent / 'email-channels-20261103' / 'source' / 'email_channels.py'
        directory = self.path.with_name('email')
        events = []
        with patch.object(email, 'CHANNEL_SOURCE', module):
            email.channel(directory)
            (directory / 'channels.json').write_text(json.dumps({'mamba': {'secret': 'shop_fixture'}}), 'utf-8')
            response = dict(page=1, totalCount=1, totalPages=1,
                            data=[dict(email='contact@example.invalid', emailSubscribed=False)])
            opener = SimpleNamespace(open=lambda *_args, **_kwargs: io.BytesIO(json.dumps(response).encode()))
            sync = WeeklySync(self.service, MambaAudience(directory, opener=opener),
                              alerts=SimpleNamespace(notify=events.append))
            sync.preview()
            with patch('maintenance_mamba_sync.record_unsubscribed_contacts',
                       side_effect=sqlite3.OperationalError('fixture write failed')):
                sync.run()
        run = sync.state()['runs'][0]
        self.assertEqual(('unavailable', 'OperationalError'), (run['state'], run['reason']))
        self.assertEqual(['mamba_sync_failed'], events)

    def test_dingtalk_group_alerts_cache_tokens_and_record_delivery_outcomes(self):
        from maintenance_alerts import DingTalkAlerts
        from urllib.parse import urlsplit

        config = self.path.with_name('alert-fixture.json')
        payload = dict(enabled=False, group='游戏运营组', app_key='fixture-application', app_secret='fixture-credential',
                       robot_code='fixture-robot', open_conversation_id='fixture-group')
        token_requests = []
        deliveries = []
        now = 1791936000
        def deliver(request):
            self.assertEqual('POST', request.get_method())
            self.assertEqual('api.dingtalk.com', urlsplit(request.full_url).netloc)
            body = json.loads(request.data)
            if urlsplit(request.full_url).path == '/v1.0/oauth2/accessToken':
                token_requests.append(body)
                return dict(accessToken=f'token-{len(token_requests)}', expireIn=7200)
            self.assertEqual('/v1.0/robot/groupMessages/send', urlsplit(request.full_url).path)
            self.assertEqual(('fixture-robot', 'fixture-group', 'sampleMarkdown'),
                             (body['robotCode'], body['openConversationId'], body['msgKey']))
            token = dict((key.lower(), value) for key, value in request.header_items())['x-acs-dingtalk-access-token']
            deliveries.append((token, json.loads(body['msgParam'])))
            if len(deliveries) == 2:
                raise TimeoutError('fixture')
            return dict(processQueryKey='fixture-receipt')
        def alerts():
            return DingTalkAlerts(self.service.ledger, config, transport=deliver, clock=lambda: now)
        self.assertEqual('unconfigured', alerts().status())
        self.assertFalse(alerts().notify('coupon_circuit'))
        config.write_text(json.dumps(payload), encoding='utf-8')
        metadata = SimpleNamespace(st_uid=0, st_mode=stat.S_IFREG | 0o600)
        with patch('maintenance_alerts.os.fstat', return_value=metadata):
            self.assertEqual('unconfigured', alerts().status())
            self.assertFalse(alerts().notify('coupon_circuit'))
            config.write_text(json.dumps(dict(payload, enabled=True)), encoding='utf-8')
            metadata.st_mode = stat.S_IFREG | 0o644
            self.assertEqual('unconfigured', alerts().status())
            metadata.st_mode = stat.S_IFREG | 0o600
            self.assertEqual('configured', alerts().status())
            self.assertTrue(alerts().notify('coupon_circuit'))
            self.assertFalse(alerts().notify('coupon_circuit'))
            now += 6899
            with self.assertLogs('maintenance_alerts', level='WARNING'):
                self.assertFalse(alerts().notify('mamba_sync_unknown'))
            self.assertEqual('failed', alerts().status())
            self.assertFalse(alerts().notify('mamba_sync_unknown'))
            now += 1
            self.assertTrue(alerts().notify('mamba_api_error'))
            self.assertEqual('configured', alerts().status())
            now += 6 * 3600 - 6901
            self.assertFalse(alerts().notify('coupon_circuit'))
            now += 1
            self.assertTrue(alerts().notify('coupon_circuit'))
        self.assertEqual([dict(appKey='fixture-application', appSecret='fixture-credential')] * 3, token_requests)
        self.assertEqual(['token-1', 'token-1', 'token-2', 'token-3'], [token for token, _ in deliveries])
        self.assertIn('熔断', deliveries[0][1]['text'])
        self.assertIn('待核对', deliveries[1][1]['text'])

    def test_mamba_events_reads_production_state_and_documented_code_receipts(self):
        from maintenance_mamba_sync import MambaAudience
        directory = self.path.parent
        (directory / 'channels.json').write_text(json.dumps({'mamba': {'secret': 'shop_fixture'}}), 'utf-8')
        receipts = iter(({'state': 200, 'success': True}, {'state': 304, 'success': False},
                         {'code': 200}, {'state': 412, 'success': False}))
        opener = SimpleNamespace(open=lambda request, timeout: io.BytesIO(json.dumps(next(receipts)).encode()))
        adapter = MambaAudience(directory, opener=opener, pause=lambda seconds: None)
        event = dict(endpoint='customers/create', source_id='example', data={'ignore_flow': 'Y'})
        self.assertEqual('accepted', adapter.write(event))
        self.assertEqual('replayed', adapter.write(event))
        self.assertEqual('accepted', adapter.write(event))
        with self.assertRaisesRegex(ValueError, 'mamba_event_not_accepted'):
            adapter.write(event)

    def test_mamba_weekly_keeps_original_identity_when_provider_response_is_lost(self):
        from maintenance_mamba_sync import WeeklySync
        self.source.orders = [
            dict(order('new', 'customer-A', 100, 'new@example.net'), paid_at='2026-10-07T10:00:00+08:00'),
        ]
        attempts = []
        def disconnected(event):
            attempts.append(event['source_id'])
            raise OSError('test-disconnect')
        adapter = SimpleNamespace(audience=lambda emails: {}, write=disconnected)
        events = []
        sync = WeeklySync(self.service, adapter, alerts=SimpleNamespace(notify=events.append))
        sync.preview()
        sync.run()
        sync.configure('admin', True, 0)
        sync.run()
        sync.run()
        self.assertEqual(1, len(attempts))
        retry = WeeklySync(self.service, adapter)
        live = next(run for run in retry.state()['runs'] if run['mode'] == 'live')
        self.assertEqual('needs_review', live['state'])
        self.assertEqual([dict(source_id=attempts[0], status='unknown')], live['pending_requests'])
        self.assertIn('mamba_sync_unknown', events)

    def test_mamba_weekly_holds_existing_contact_until_original_request_is_reconciled(self):
        from maintenance_mamba_sync import WeeklySync

        self.source.orders = [order()]
        contacts = {'buyer@example.net': dict(origin='original', tags=['VIP','FC27-other'], subscribed=True)}
        attempts = []

        def write(event):
            attempts.append(event)
            if len(attempts) == 1:
                raise OSError('fixture timed out')
            return 'accepted'

        adapter = SimpleNamespace(audience=lambda _: contacts, write=write)
        sync = WeeklySync(self.service, adapter)
        week = sync.preview()['week']
        sync.run()
        sync.configure('admin', True, 0)
        sync.run()
        original, = attempts
        self.assertEqual('customers/update', original['endpoint'])
        first = next(row for row in sync.state()['runs'] if row['week'] == week and row['mode'] == 'live')
        self.assertEqual([dict(source_id=original['source_id'], status='unknown')], first['pending_requests'])

        self.tick(7, run=False)
        self.source.orders.append(dict(order('other','customer-B',101,'elsewhere@example.net'),
                                       paid_at='2026-10-13T10:00:00+08:00'))
        contacts['elsewhere@example.net'] = dict(origin='other-contact', tags=['FC27-other'], subscribed=True)
        sync.run()
        self.assertEqual(['original','other-contact'], [event['data']['id'] for event in attempts])
        next_week = next(row for row in sync.state()['runs'] if row['mode'] == 'live')
        self.assertEqual(1, next_week['exclusions']['mamba_sync_request_needs_review'])

        contacts['buyer@example.net']['tags'] = original['data']['tags']
        contacts['elsewhere@example.net']['tags'] = attempts[-1]['data']['tags']
        # Simulate the existing original-ID reconciliation recording the confirmed result.
        with self.db() as db:
            db.execute("UPDATE maintenance_mamba_sync_requests SET status='accepted' WHERE source_id=? AND status='unknown'",
                       (original['source_id'],))
        self.tick(7, run=False)
        self.source.orders.append(dict(order('larger'), amount_usd='3000', paid_at='2026-10-22T10:00:00+08:00'))
        sync.run()
        resumed = [event for event in attempts if event['data']['id'] == 'original']
        self.assertEqual(2, len(resumed))
        self.assertNotEqual(original['source_id'], resumed[-1]['source_id'])
        self.assertIn('FC27-ultra', resumed[-1]['data']['tags'])

    def test_mamba_weekly_runs_requested_preview_while_enabled(self):
        from maintenance_mamba_sync import WeeklySync
        writes = []
        adapter = SimpleNamespace(audience=lambda emails: {}, write=lambda event: writes.append(event))
        sync = WeeklySync(self.service, adapter)
        sync.preview()
        self.source.current = self.now.replace(hour=0)
        sync.run()
        sync.configure('admin', True, 0)
        self.tick(7, run=False)
        preview = sync.preview()
        sync.run()
        self.assertEqual([], writes)
        result = next(run for run in sync.state()['runs'] if run['week'] == preview['week'] and
                      run['mode'] == 'dry_run')
        self.assertEqual('ready', result['state'])

    def test_manual_grant_uses_admin_actor_and_original_batch(self):
        self.tick()
        self.bridge.detail = lambda coupon: dict(TEMPLATE, id=1539)
        self.service.save_rule('admin', dict(id='approved', expected_version=0, tier='high', stage='silent',
            customer_type='new', enabled=True, priority=0, daily_quota=1, coupon_id=1539, alert=False, owner=None))
        case = self.service.resolve_case('admin', dict(customer_id='customer-A', case_id=None, request_id='open-case'))
        with self.db() as db:
            record_event(db, '1'*32, case['case_id'], 'admin', dict(event='contacted', contacted_at=self.now.isoformat()),
                         self.now.isoformat())
        controller = TrackingController(self.path.parent / 'manual-grant-auth', lambda user: user == 'admin',
                                        auto_start=False)
        controller.maintenance = self.service
        option, = self.service.customer_view('customer-A')['manual_coupons']
        request = dict(kind='hermes_customer_tracking', action='phase_manual_grant', customer_id='customer-A',
                       coupon_id=1539, template_revision=option['template_revision'], request_id='original')
        with self.assertRaises(PermissionError):
            controller.post('viewer', request)
        result = controller.post('admin', request)[1]
        self.assertEqual('issued', result['state'])
        self.assertEqual('manual', result['source'])
        self.assertEqual('admin', result['actor'])
        self.assertRegex(result['batch'], r'^FCSM_[A-F0-9]{32}$')
        self.assertEqual(result, controller.post('admin', request)[1])
        self.assertEqual([(1539, 'buyer@example.net', result['batch'])], self.bridge.sent)

    def approved_rule(self, *, stage='silent'):
        self.bridge.detail = lambda coupon: dict(TEMPLATE, id=coupon, mode_type=2, reduce='85.00', max_reduce='80')
        return self.service.save_rule('admin', dict(id='approved', expected_version=0, tier='high', stage=stage,
            customer_type='new', enabled=True, priority=0, daily_quota=1, coupon_id=1539, alert=False, owner=None))

    def manual_request(self, customer_id, request_id):
        option, = self.service.customer_view(customer_id)['manual_coupons']
        return dict(customer_id=customer_id, coupon_id=option['id'],
                    template_revision=option['template_revision'], request_id=request_id)

    def test_manual_grant_result_states_keep_original_identity_and_quota(self):
        self.source.orders = [order(f'order-{i}', f'c-{i}', i+100, f'person-{i}@example.net') for i in range(6)]
        self.tick()
        self.approved_rule()
        cases = [
            (dict(state='confirmed', member_coupon_id='345'), 'issued', True),
            (dict(state='pending', job_id='job-original'), 'dispatching', True),
            (dict(state='pending_register'), 'pending_register', True),
            (dict(state='limit'), 'limited', False),
            (dict(state='rejected'), 'rejected', False),
            (TimeoutError(), 'unknown', True),
        ]
        for i, (reply, expected, reserved) in enumerate(cases):
            with self.subTest(expected=expected):
                def grant(coupon, email, batch):
                    self.bridge.sent.append((coupon, email, batch))
                    if isinstance(reply, Exception):
                        raise reply
                    return reply
                self.bridge.grant = grant
                customer = f'c-{i}'
                request = self.manual_request(customer, f'manual-{i}')
                result = self.service.manual_grant('admin', request)
                self.assertEqual(expected, result['state'])
                self.assertEqual(reserved, bool(self.service.ledger.active_customer(customer, self.now)))
                self.assertEqual(result, self.service.manual_grant('admin', request))
                self.assertEqual(result, self.service.manual_grant_receipt('admin', request['request_id']))
                with self.assertRaises(PermissionError):
                    self.service.manual_grant_receipt('other-admin', request['request_id'])
        self.assertEqual(6, len(self.bridge.sent))

    def test_manual_grant_transaction_shares_customer_quota_with_rule_dispatch(self):
        self.approved_rule()
        self.tick()
        self.tick(2)
        ready, = self.service.queue_view('ready')['items']
        self.service.ledger.decide(ready['id'], 'confirmed', 'admin', self.now)
        request = self.manual_request('customer-A', 'manual-vs-rule')
        barrier = Barrier(2, timeout=10)
        original_detail = self.bridge.detail
        def concurrent_detail(coupon):
            barrier.wait()
            return original_detail(coupon)
        self.bridge.detail = concurrent_detail
        with ThreadPoolExecutor(max_workers=2) as runners:
            manual = runners.submit(self.service.manual_grant, 'admin', request)
            automatic = runners.submit(self.service.dispatch)
            automatic.result(timeout=20)
            manual_result = manual.result(timeout=20)
        auto_result = self.service.ledger.entry(ready['id'])
        self.assertEqual(1, len(self.bridge.sent))
        self.assertEqual(1, [manual_result['state'], auto_result['state']].count('issued'))
        self.assertEqual(1, len(self.service.ledger.active_customer('customer-A', self.now)))

    def test_manual_quota_is_twenty_per_shanghai_day_and_separate_from_rule(self):
        self.source.orders = [order(f'order-{i:02d}', f'c-{i:02d}', i+100, f'person-{i:02d}@example.net')
                              for i in range(22)]
        self.approved_rule()
        self.tick()
        self.tick(2)
        for i in range(21):
            result = self.service.manual_grant('admin', self.manual_request(f'c-{i:02d}', f'manual-{i}'))
            if i < 20:
                self.assertEqual('issued', result['state'])
            else:
                self.assertEqual(('limited', 'manual_daily_quota', None),
                                 (result['state'], result['reason'], result['batch']))
        ready = next(row for row in self.service.ledger.queue(('ready',)) if row['customer_id'] == 'c-21')
        self.service.ledger.decide(ready['id'], 'confirmed', 'admin', self.now)
        self.service.dispatch()
        self.assertEqual('issued', self.service.ledger.entry(ready['id'])['state'])
        self.tick(1, run=False)
        next_day = self.service.manual_grant('admin', self.manual_request('c-20', 'manual-next-day'))
        self.assertEqual('issued', next_day['state'])

    def test_outreach_granted_wording_uses_actual_coupon_for_issued_and_pending_registration(self):
        self.receipt_ledger()
        self.source.orders = [order('a', 'c-a'), order('b', 'c-b', 101, 'b@example.net')]
        self.tick(20)
        self.approved_rule(stage='lost')
        self.service.update()
        self.service.outreach.path = ROOT / 'outreach-templates.example.json'
        waiting = self.service.recommendations(None, export=True)['items']
        self.assertEqual(2, len(waiting))
        self.assertEqual([False, True], sorted(item['wait_for_coupon'] for item in waiting))
        for customer, status in [('c-a', 'confirmed'), ('c-b', 'pending_register')]:
            self.bridge.grant = lambda *args: dict(state=status, member_coupon_id='345')
            self.service.manual_grant('admin', self.manual_request(customer, customer))
        self.admin.contact_orders = lambda filters, limit: [
            dict(order_no=ident, email=email, site_id=266, gid=1327, paytime='2026-10-01 12:00:00',
                 country_code='GB', telephone='02079460958')
            for ident, email in [('a', 'buyer@example.net'), ('b', 'b@example.net')]
        ]
        issued, pending = self.service.recommendations(None, export=True)['items']
        self.assertEqual(('confirmed', 'pending_register'), (issued['coupon_status'], pending['coupon_status']))
        self.assertFalse(issued['wait_for_coupon'] or pending['wait_for_coupon'])
        self.assertEqual(issued['body'], pending['body'])
        self.assertNotIn('$80', issued['body'])
        for part in ('15%', '7-day', 'https://www.mmoexp.com/Ucenter/coupon.html',
                     'https://www.mmoexp.com/Fc-27/Coins.html'):
            self.assertIn(part, issued['body'])
        self.tick(7, run=False)
        issued, pending = self.service.recommendations(None, export=True)['items']
        self.assertEqual(('confirmed', 'pending_register'), (issued['coupon_status'], pending['coupon_status']))
        self.assertEqual(('expired', 'expired'), (issued['coupon_validity'], pending['coupon_validity']))
        self.assertEqual(issued['body'], pending['body'])
        self.assertNotIn('15%', issued['body'])
        self.assertIn('Are you planning to return', issued['body'])

    def test_daily_dispatch_read_uses_shanghai_ledger_day_and_includes_all_receipted_rows(self):
        # Today is Oct 14 in Shanghai, while the same instant is still Oct 13 in UTC.
        self.now = INIT.replace(hour=0, minute=30).astimezone(timezone.utc)
        start = datetime(2026, 10, 14, tzinfo=SH)
        rule = dict(tier='high', coupon_id=123, template=dict(TEMPLATE, title='Fixture coupon', mode_type=2, reduce=88))

        def entry(ident, at, state, *, has_batch=True, job='job-1', has_time=True):
            return (ident, 'event-' + ident, ident, ident + '@example.invalid', 'first', 1, json.dumps(rule), state,
                    (start - timedelta(days=3)).isoformat(),
                    at.astimezone(timezone.utc).isoformat(timespec='microseconds') if has_time else None,
                    at.date().isoformat(), 'batch-' + ident if has_batch else None, job)

        rows = [
            entry('before', start - timedelta(microseconds=1), 'issued'),
            entry('at-midnight', start, 'issued', job=None),
            entry('receipt', start + timedelta(seconds=1), 'pending_register'),
            entry('no-batch', start, 'pending_register', has_batch=False),
            entry('no-job', start, 'pending_register', job=''),
            entry('no-time', start, 'pending_register', has_time=False),
            entry('approved', start, 'confirmed'),
            entry('in-progress', start, 'dispatching'),
            entry('denied', start, 'rejected'),
            entry('limited', start, 'limited'),
            entry('unknown', start, 'unknown'),
            entry('next-day', start + timedelta(days=1), 'issued'),
        ]
        rows.extend(entry(f'issued-{i:02}', start + timedelta(seconds=2), 'issued') for i in range(25))
        with self.db() as db:
            db.executemany('INSERT INTO maintenance_entries '
                           '(id,event_id,customer_id,email,rule_id,rule_version,rule_body,state,created_at,'
                           'dispatch_at,dispatch_day,batch,job_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', rows)
            before = list(db.iterdump())
        controller = TrackingController(self.path.parent / 'dispatch-auth', lambda user: user == 'admin', auto_start=False)
        controller.maintenance = self.service
        query = dict(kind='hermes_customer_tracking', action='phase_dispatched', day='2026-10-14')
        with self.assertRaises(PermissionError):
            controller.post('viewer', query)
        for day in (None, '20261014', '2026-02-30', '2026-10-15'):
            with self.subTest(day=day), self.assertRaisesRegex(ValueError, 'maintenance_dispatch_day'):
                controller.post('admin', dict(query, day=day))
        with self.assertRaisesRegex(ValueError, 'maintenance_request_fields'):
            controller.post('admin', dict(query, offset=20))
        with patch.object(self.service, 'facts', side_effect=AssertionError('unexpected external read')), \
             patch.object(self.bridge, 'detail', side_effect=AssertionError('unexpected template read')):
            status, result = controller.post('admin', query)
            previous = controller.post('admin', dict(query, day='2026-10-13'))[1]
            empty = controller.post('admin', dict(query, day='2026-10-12'))[1]
        self.assertEqual((200, '2026-10-14'), (status, result['day']))
        self.assertEqual(['at-midnight', 'receipt', *(f'issued-{i:02}' for i in range(25))],
                         [row['id'] for row in result['items']])
        issued, receipt = result['items'][:2]
        self.assertEqual(('2026-10-14 00:00:00+08:00', 'issued', None),
                         (issued['dispatch_at'], issued['state'], issued['job_id']))
        self.assertEqual(('receipt@example.invalid', 'pending_register', 'batch-receipt', 'job-1', 'high', 'Fixture coupon'),
                         (receipt['email'], receipt['state'], receipt['batch'], receipt['job_id'],
                          receipt['tier'], receipt['coupon_title']))
        self.assertEqual({'time_effect': 2, 'days': 7, 'mode_type': 2, 'reduce': 88}, receipt['coupon'])
        self.assertEqual(['before'], [row['id'] for row in previous['items']])
        self.assertEqual([], empty['items'])
        self.assertEqual([], self.bridge.sent)
        with self.db() as db:
            self.assertEqual(before, list(db.iterdump()))

    def test_needs_decision_lists_order_and_can_be_exported_for_followup(self):
        self.receipt_ledger()
        self.tick(20)
        self.service.save_rule('admin', dict(id='lost', expected_version=0, tier='high', stage='lost',
            customer_type='new', enabled=True, priority=0, daily_quota=1, coupon_id=123, alert=False, owner=None))
        self.admin.issues = [dict(order_key='admin:266:a', paid_at=self.source.orders[0]['paid_at'],
                                  reason='refund', refund='partial_observed', after_sales='none_observed')]
        self.service.update()
        result = self.service.recommendations(5)
        self.assertEqual((0, 1), (result['ready_count'], result['decision_count']))
        row, = result['decisions']
        self.assertEqual(['admin:266:a'], row['order_keys'])
        self.assertEqual(['exceptions'], row['result']['reasons'])
        exported, = self.service.recommendations(None, export=True)['items']
        self.assertEqual(('decision', 'needs_decision'), (exported['source'], exported['state']))
        self.service.decide_review('admin', dict(id=row['id'], request_id='needs-refund', decision='ready',
            review_digest=row['result']['digest'], reason='核对退款'))
        self.assertEqual(1, self.service.recommendations(5)['ready_count'])

    def test_recent_grant_query_checks_member_scope_and_excludes_automatic_batches(self):
        requests = []
        def read(path, query):
            requests.append((path, query))
            grants = [self.grant('8'), dict(self.grant('9'), member_id=101, grant_batch_no='FCSM_TEST'),
                      dict(self.grant('10'), member_id=102, start_time='2026-09-01T08:00:00+08:00')]
            rows = [row for row in grants if str(row['member_id']) in query['search[0][val]'].split(',')]
            return dict(total=len(rows), list=rows)
        uids = {str(i) for i in range(100, 201)}
        self.assertEqual({'100'}, AdminFacts(read).recent_grant_members(uids, self.now))
        self.assertEqual(3, len(requests))
        self.assertTrue(all(path == '/admin/user.MemberCoupon/index' and query['search[0][field]'] == 'member_id'
                            and query['search[0][operator]'] == 'IN' for path, query in requests))
        with self.assertRaisesRegex(ValueError, 'maintenance_grant_scope'):
            AdminFacts(lambda *_: dict(total=1, list=[self.grant('8')])).recent_grant_members({'555'}, self.now)

    def test_outreach_rechecks_last_order_and_does_not_attribute_shared_uid_grants(self):
        self.receipt_ledger()
        self.source.orders = [dict(order(f'old-{i}', f'c-{i}', 100, f'person-{i}@example.net'), amount_usd='750')
                              for i in range(3)]
        self.tick(20)
        self.service.save_rule('admin', dict(id='lost', expected_version=0, tier='high', stage='lost',
            customer_type='new', enabled=True, priority=0, daily_quota=1, coupon_id=123, alert=False, owner=None))
        self.service.update()
        self.admin.coupons = [[self.grant('23')]]
        self.source.orders.append(dict(order('correction', 'c-0', 100, 'person-0@example.net'),
                                       paid_at='2026-11-03T02:00:00+08:00'))
        self.tick(run=False)
        exported = self.service.recommendations(None, export=True)['items']
        self.assertEqual(['person-1@example.net', 'person-2@example.net'], [row['email'] for row in exported])
        self.assertEqual(0, self.service.recommendations(5)['ready_count'])

    def test_maintenance_dashboard_reads_stored_queue_details_and_counts(self):
        template = dict(TEMPLATE, mode_type=2, reduce='88', max_reduce='50')
        self.bridge.detail = lambda coupon: template.copy()
        entry = self.create()
        groups = self.service.group_view()
        self.assertEqual(dict(reviewing=1), groups['queue_counts'])
        self.assertEqual(0, groups['last_run']['config_version'])

        self.service.update()
        ready, = self.service.queue_view('ready')['items']
        self.assertEqual(entry['id'], ready['id'])
        self.assertEqual('high', ready['tier'])
        self.assertEqual('silent', ready['stage'])
        self.assertEqual('500.00', ready['amount_usd'])
        self.assertEqual(0, ready['unknown_amount_orders'])
        self.assertEqual({'mode_type': 2, 'reduce': '88', 'max_reduce': '50', 'time_effect': 2, 'days': 7},
                         ready['coupon'])
        self.assertNotIn('rule_body', ready)
        self.assertEqual({'ready': 1}, self.service.group_view()['queue_counts'])

    def test_recorded_dispatch_counts_as_sent_only_with_original_receipt_identity(self):
        entry = self.create()
        ident = entry['id']
        def state(value, batch, job, dispatched):
            with self.service.ledger.db(write=True) as db:
                db.execute("UPDATE maintenance_entries SET state=?,batch=?,job_id=?,dispatch_at=? WHERE id=?",
                           (value, batch, job, dispatched, ident))
        self.assertEqual('first_review', self.service.queue_view('review')['items'][0]['display']['state'])
        state('pending_register', 'batch', None, self.now.isoformat())
        self.assertEqual(0, self.service.group_view()['sent']['total'])
        state('pending_register', 'batch', 'job', self.now.isoformat())
        self.assertEqual('dispatched', self.service.queue_view('delivery')['items'][0]['display']['state'])
        self.assertEqual(dict(issued=0, dispatched=1, total=1), self.service.group_view()['sent'])
        from maintenance_reconcile import Reconciliation
        reconciliation = Reconciliation(self.store)
        reconciliation.clock = lambda: self.now
        original = self.service.ledger.entry(ident)
        with patch('maintenance_reconcile.read_job', return_value={'state': 'pending_register'}) as lookup:
            receipt = reconciliation.job_receipt(ident)
        lookup.assert_called_once_with('job', original['email'].lower(), 'batch')
        self.assertEqual(self.now.isoformat(), receipt['checked_at'])
        self.assertEqual('pending_register', receipt['state'])
        self.assertEqual(original, self.service.ledger.entry(ident))
        state('issued', 'batch', 'job', self.now.isoformat())
        self.assertEqual(dict(issued=1, dispatched=0, total=1), self.service.group_view()['sent'])

    def test_projection_links_case_variants_only_with_main_site_orders(self):
        path = self.path.with_name('customers.sqlite3')
        publication = dict(contract=PUBLICATION_CONTRACT, cadence='daily', cutoff=self.source.current.isoformat(),
                           published_at=self.now.isoformat(), captured_at=self.now.isoformat(),
                           refresh_health={}, coverage_context={}, source_status_rule_versions=[],
                           data_version='1', config=dict(sites=['266']), flag_manifests=[], jobs=[])
        publication['publication_id'] = 'uw_' + publication_digest(publication)[:32]
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO meta VALUES('revision','1');
                CREATE TABLE orders(site TEXT, customer_id TEXT, gid TEXT, paid_at TEXT);
                CREATE TABLE identities(customer_id TEXT,email TEXT);
                INSERT INTO orders VALUES('266','customer-A','1327','2026-10-01'),
                    ('999','customer-B','1327','2026-09-01');
                INSERT INTO identities VALUES('customer-A','buyer@example.net'),
                    ('customer-B',' BUYER@example.net ');
            """)
            db.execute('INSERT INTO meta VALUES (?,?)', (PUBLICATION_META, json.dumps(publication)))
        projection = UserProjection(path)
        facts = projection.read(self.now)
        self.assertFalse(facts.email_conflict('customer-A', 'buyer@example.net'))
        self.assertEqual({}, facts.identity_evidence('customer-A'))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO orders VALUES('266','customer-B','42','2026-09-01')")
            db.execute("INSERT INTO orders VALUES('266','customer-C','42','2026-09-01')")
            db.execute("INSERT INTO identities VALUES('customer-C','other@example.net')")
        facts = projection.read(self.now)
        self.assertFalse(facts.email_conflict('customer-A', 'buyer@example.net'))
        self.assertTrue(facts.email_conflict('customer-C', 'buyer@example.net'))
        self.assertEqual({'buyer@example.net': 'customer-A'}, facts.exact_customers({'BUYER@example.net'}))
        self.assertEqual({'basis': 'same_site_email_casefold', 'site': '266',
                          'source_customer_ids': ['customer-A', 'customer-B']},
                         facts.identity_evidence('customer-A'))

    def test_campaign_reads_order_dimensions_and_coupon_use_from_shared_projection(self):
        from shared_es_facts import SCHEMA
        path = self.path.with_name('customers.sqlite3')
        published = self.source.current.isoformat()
        publication = dict(contract=PUBLICATION_CONTRACT, cadence='daily', cutoff=published,
                           published_at=self.now.isoformat(), captured_at=self.now.isoformat(),
                           refresh_health={}, coverage_context={}, source_status_rule_versions=[],
                           data_version='1', config=dict(sites=['266']), flag_manifests=[], jobs=[])
        publication['publication_id'] = 'uw_' + publication_digest(publication)[:32]
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO meta VALUES('revision','1'),('shared_es_publication','active');
                CREATE TABLE orders(order_key TEXT,site TEXT,gid TEXT,paid_at TEXT,valid INTEGER,
                                    customer_id TEXT,body TEXT,revision INTEGER);
                CREATE TABLE identities(customer_id TEXT,email TEXT);
                INSERT INTO identities VALUES('buyer-a','buyer@example.invalid');
            """)
            for statement in SCHEMA:
                db.execute(statement)
            db.execute('INSERT INTO meta VALUES (?,?)', (PUBLICATION_META, json.dumps(publication)))
            db.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)', ('admin:266:1','266','1327',
                '2026-10-09T10:00:00+08:00', 1, 'buyer-a', json.dumps(dict(order_no='1', amount_usd='500')), 1))
            key = hashlib.sha256(b'1').hexdigest()
            for pin, version, country, platform, coupons in (
                    ('old','v1','US','PS',[]), ('active','v2','GB','XBOX',[dict(id='used')])):
                body = dict(order_no='1', tracking=dict(country=country, coupons=coupons),
                            fc27_coins=dict(platform=platform))
                db.execute('INSERT INTO shared_es_publication_days VALUES(?,?,?,?)',
                           (pin, '2026-10-09', version, published))
                db.execute('INSERT INTO shared_es_native VALUES(?,?,?,?,?,?)',
                           ('2026-10-09', version,'266','1327',key,json.dumps(body)))
        facts = UserProjection(path).read(self.now, latest=True)
        with patch.object(UserProjection, '_flags', side_effect=AssertionError('campaign does not need flags')):
            _, (latest,) = next(facts.customer_groups(audience_before=self.source.current, include_new_flags=False))
        self.assertEqual(('GB', 'XBOX'), (latest['country'], latest['platform']))
        start = datetime(2026, 10, 9, 0, tzinfo=SH)
        matched, = facts.campaign_orders({'buyer-a'}, start, start + timedelta(days=1))
        self.assertEqual([dict(id='used')], matched['coupons'])

    def test_true_email_conflict_is_visible_in_the_review_queue(self):
        entry = self.create()
        self.source.orders += [order('other', customer='customer-B', uid=101)]
        self.source.identities['customer-B'] = 'different@example.net'
        self.tick()
        rows = self.service.queue_view('review')['items']
        row = next(row for row in rows if row['id'] == entry['id'])
        self.assertEqual('reviewing', row['state'])
        self.assertEqual('pending_identity', row['identity_status'])
        self.assertEqual('email_conflict', row['identity_reason'])
        self.assertIn('identity_checked_at', row)

    def test_admin_refund_reads_are_batched_by_shanghai_payment_day(self):
        orders = [dict(order(str(i)), paid_at='2026-09-30T16:00:00+00:00') for i in range(51)]
        orders.append(dict(order('previous'), paid_at='2026-09-30T15:59:59+00:00'))
        calls = []
        missing = False

        def read(path, params):
            self.assertEqual(AdminFacts.ROUTES['orders'], path)
            if 'search[2][field]' not in params:
                return dict(total=0, list=[])
            fields = {params[f'search[{i}][field]']: i for i in range(3)}
            window = fields['paytime']
            self.assertEqual('RANGE', params[f'search[{window}][operator]'])
            self.assertEqual('datetime', params[f'search[{window}][render]'])
            day = params[f'search[{window}][val]'][:10]
            self.assertEqual(f'{day} 00:00:00,{day} 23:59:59', params[f'search[{window}][val]'])
            numbers = params[f"search[{fields['order_no']}][val]"].split(',')
            calls.append((day, numbers))
            rows = [dict(id=i, order_no=n, site_id=266, pay_status=1,
                         paytime=f'{day} 12:00:00', amount_usd='500',
                         status_format='已完成') for i, n in enumerate(numbers, 1)]
            if missing:
                rows.pop()
            return dict(total=len(rows), list=rows)

        admin = AdminFacts(read)
        self.assertEqual([], admin.exceptions(orders))
        self.assertEqual([('2026-09-30', 1), ('2026-10-01', 1), ('2026-10-01', 50)],
                         sorted((day, len(numbers)) for day, numbers in calls))
        self.assertEqual(['previous'], next(numbers for day, numbers in calls if day == '2026-09-30'))
        missing = True
        with self.assertRaisesRegex(ValueError, 'maintenance_admin_order_scope'):
            admin.exceptions(orders)

    def test_scopes_order_reads_and_only_a_new_fc27_payment_skips_review(self):
        self.source.orders += [
            dict(order('old-normal'), paid_at='2026-06-01T12:00:00+08:00', amount_usd='1'),
            dict(order('old-flagged', valid=False), paid_at='2026-05-01T12:00:00+08:00'),
        ]
        entry = self.create()
        self.source.orders += [dict(order('non-fc'), paid_at=self.source.current.isoformat(), gid='42')]
        checked = []
        self.admin.exceptions = lambda orders: checked.extend(row['order_no'] for row in orders) or []
        self.tick(1)
        self.assertEqual({'a', 'old-flagged'}, set(checked))
        self.assertEqual('ready', self.service.ledger.entry(entry['id'])['state'])

        self.setUp()
        entry = self.create()
        self.source.orders += [dict(order('new-fc'), paid_at=self.source.current.isoformat())]
        self.tick(1)
        row = self.service.ledger.entry(entry['id'])
        self.assertEqual('skipped', row['state'])
        self.assertEqual('paid_after_event', row['result']['reason'])

    def test_manual_review_decision_receipt_and_fresh_dispatch_evidence(self):
        for added in (None, 'refund', 'payment', 'coupon', 'remove'):
            with self.subTest(added=added):
                self.setUp()
                entry = self.create()
                original = dict(order_key='admin:266:a', paid_at=order()['paid_at'], reason='after_sales',
                                refund='partial_observed', after_sales='none_observed', refund_amount='10')
                self.admin.issues = [original]
                self.service.update()
                row = self.service.queue_view('review')['items'][0]
                self.assertEqual('needs_decision', row['state'])
                self.assertIsNone(row['ready_at'])
                self.now += timedelta(days=4)
                self.assertFalse(self.service.ledger.expire(entry['id'], self.now))
                request = dict(kind='hermes_customer_tracking', action='phase_review_decide', id=row['id'],
                               request_id='decision-1', review_digest=row['result']['digest'],
                               decision='removed' if added == 'remove' else 'ready', reason='verified refund')
                controller = TrackingController(self.path.parent / 'auth', lambda user: user == 'admin', auto_start=False)
                controller.maintenance = self.service
                with self.assertRaises(PermissionError):
                    controller.post('viewer', request)
                with self.assertRaisesRegex(ValueError, 'maintenance_review_conflict'):
                    controller.post('admin', dict(request, review_digest='a' * 64))
                self.assertTrue(controller.post('admin', request)[1]['changed'])
                self.assertTrue(controller.post('admin', request)[1]['reused'])
                with self.assertRaisesRegex(ValueError, 'maintenance_request_conflict'):
                    controller.post('admin', dict(request, reason='changed'))
                row = self.service.ledger.entry(entry['id'])
                self.assertEqual(['exceptions'], row['result']['evidence']['reasons'])
                with self.db() as db:
                    actor, details = db.execute("SELECT actor,details FROM maintenance_transitions "
                                                "WHERE entry_id=? AND prior='needs_decision'", (entry['id'],)).fetchone()
                self.assertEqual('admin', actor)
                self.assertEqual(request['reason'], json.loads(details)['reason'])
                if added == 'remove':
                    self.assertEqual('removed', row['state'])
                    continue
                self.assertEqual(self.now, datetime.fromisoformat(row['ready_at']))
                self.service.decide_entries('admin', dict(ids=[entry['id']], decision='confirmed'))
                if added == 'refund':
                    self.admin.issues = [dict(original, refund_amount='20')]
                elif added == 'payment':
                    self.source.orders += [dict(order('new'), paid_at=self.source.current.isoformat())]
                    self.tick(1, run=False)
                elif added == 'coupon':
                    self.admin.coupons = [[self.grant(22)]]
                self.service.dispatch()
                state = self.service.ledger.entry(entry['id'])['state']
                self.assertEqual({None: 'issued', 'refund': 'needs_decision',
                                  'payment': 'skipped', 'coupon': 'deferred'}[added], state)
                self.assertEqual(0 if added else 1, len(self.bridge.sent))

    def test_review_failures_back_off_and_escalate_after_six_attempts(self):
        entry = self.create()
        attempts = []

        def unavailable(orders):
            attempts.append(self.now)
            raise TimeoutError('fixture timeout')

        self.admin.exceptions = unavailable
        with self.assertLogs('maintenance_service', 'WARNING') as log:
            for _ in range(40):
                self.service.update()
                self.now += timedelta(minutes=10)
        self.assertEqual(6, len(attempts))
        self.assertEqual([10, 20, 40, 80, 160],
                         [(b-a)//timedelta(minutes=1) for a, b in zip(attempts, attempts[1:])])
        self.assertEqual(6, len(log.output))
        row = self.service.queue_view('review')['items'][0]
        self.assertEqual(entry['id'], row['id'])
        self.assertEqual('needs_decision', row['state'])
        self.assertEqual('review_retry_exhausted', row['result']['reason'])
        self.assertEqual('TimeoutError', row['result']['error_code'])
        self.assertIsNone(row['ready_at'])

    def test_usage_is_read_once_per_update_and_fresh_during_dispatch(self):
        self.source.orders += [order('b', 'customer-B', 101, 'other@example.net')]
        self.create()
        usage_reads = []
        self.admin.logs = lambda start, stop: usage_reads.append((start, stop)) or []
        self.service.update()
        self.assertEqual(2, len(self.service.queue_view('ready')['items']))
        self.assertEqual(5, len(usage_reads))  # 30 days, 7 days per Admin read.
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.service.dispatch()
        self.assertEqual(15, len(usage_reads))
        self.assertEqual(1, len(self.bridge.sent))  # One per rule per day in this fixture.

    def test_review_coupon_defers_until_next_shanghai_day_and_then_reevaluates(self):
        entry = self.create()
        self.admin.coupons = [[dict(self.grant(22),
                                    start_time=(self.now-timedelta(days=29, hours=23)).isoformat())]]
        self.service.update()
        row = self.service.ledger.entry(entry['id'])
        self.assertEqual('reviewing', row['state'])
        self.assertEqual('manual_coupons', row['result']['reason'])
        self.now += timedelta(hours=2)
        self.service.update()
        self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
        self.tick(1)
        self.assertEqual('ready', self.service.ledger.entry(entry['id'])['state'])

    def test_admin_problem_status_blocks_review_and_dispatch(self):
        for status in ('CB(资料)', '调查中', '拒付', '退款中'):
            with self.subTest(status=status):
                for dispatch in (False, True):
                    with self.subTest(dispatch=dispatch):
                        self.setUp()
                        entry = self.create()
                        native_status = '已完成'

                        def read(path, params):
                            if path == AdminFacts.ROUTES['orders']:
                                row = dict(id=1, order_no='a', site_id=266, pay_status=1,
                                           paytime='2026-10-01 12:00:00', amount_usd='500',
                                           status_format=native_status)
                                return dict(total=1, list=[row])
                            return dict(total=0, list=[])

                        self.service.admin = AdminFacts(read)
                        if dispatch:
                            self.service.update()
                            self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
                        native_status = status
                        if dispatch:
                            self.service.dispatch()
                            row = self.service.ledger.entry(entry['id'])
                            self.assertEqual('exceptions', row['result'].get('reason'))
                            self.assertEqual([], self.bridge.sent)
                        else:
                            self.service.update()
                            self.assertEqual('held', self.service.ledger.entry(entry['id'])['state'])
                            review, = self.service.ledger.reviews(entry['id'])
                            self.assertEqual(['exceptions'], review['reasons'])
                            self.assertEqual(status, review['order_exceptions'][0]['order_state'])
                            self.assertEqual('problem', review['order_exceptions'][0]['reason'])
                        finding, = self.service.admin.exceptions(self.source.orders)
                        self.assertEqual(status, finding['order_state'])
                        self.assertEqual('problem', finding['reason'])

    def admin_rows(self, *, usage=lambda: [], grants=lambda: [], status=lambda: '已完成'):
        def read(path, params):
            if path == AdminFacts.ROUTES['orders']:
                rows = [dict(id=i, order_no=number, site_id=266, pay_status=1,
                             paytime='2026-10-01 12:00:00', amount_usd='500', status_format=status())
                        for i, number in enumerate(params['search[1][val]'].split(','), 1)]
            elif path == AdminFacts.ROUTES['grants']:
                rows = grants()
            else:
                rows = usage()
            return dict(total=len(rows), list=rows)

        self.service.admin = AdminFacts(read)

    def coupon_use(self, **changes):
        return dict(dict(id=7, site_id=266, order_no='a', member_id=999, member_coupon_id=22,
                         memberCoupon=dict(id=22, grant_batch_no='manual'),
                         use_time=(self.now-timedelta(hours=1)).isoformat()), **changes)

    def test_usage_failure_with_no_uid_defers_review_and_dispatch(self):
        self.source.orders = [order(uid=None)]
        entry = self.create()
        unavailable = True

        def usage():
            if unavailable:
                raise OSError('fixture unavailable')
            return [self.coupon_use(order_no='not-in-projection')]

        self.admin_rows(usage=usage)
        self.service.update()
        self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
        unavailable = False
        self.now += timedelta(minutes=10)
        self.service.update()
        review, = self.service.ledger.reviews(entry['id'])
        self.assertEqual('pass', review['decision'])
        self.assertEqual(1, review['unattributed_coupon_logs'])
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        unavailable = True
        self.service.dispatch()
        self.assertEqual('confirmed', self.service.ledger.entry(entry['id'])['state'])
        self.assertEqual([], self.bridge.sent)

    def test_order_attributed_coupon_blocks_known_uid_and_deduplicates_same_grant(self):
        entry = self.create()
        self.admin_rows(usage=lambda: [self.coupon_use()])
        self.service.update()
        review, = self.service.ledger.reviews(entry['id'])
        self.assertEqual(['manual_coupons'], review['reasons'])
        self.assertEqual(1, review['matches']['manual_coupons'])

    def test_coupon_use_after_publication_cutoff_uses_exact_private_order_owner(self):
        entry = self.create()
        path = self.path.with_name('customer-projection.sqlite3')
        path.touch(mode=0o600)
        cutoff = self.source.current.isoformat()
        projection = UserProjection(path)
        publication = dict(contract=PUBLICATION_CONTRACT, cadence='daily', cutoff=cutoff,
                           published_at=self.now.isoformat(), captured_at=self.now.isoformat(),
                           refresh_health={}, coverage_context={}, source_status_rule_versions=[],
                           data_version='1', config=dict(sites=['266']), flag_manifests=[],
                           jobs=[dict(site='266', state='complete', start='2026-10-01T00:00:00+08:00',
                                      end=cutoff, body='{}')])
        publication['publication_id'] = 'uw_' + publication_digest(publication)[:32]
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO meta VALUES ('revision', '1');
                CREATE TABLE orders(order_key TEXT PRIMARY KEY,site TEXT,gid TEXT,customer_id TEXT,
                                    paid_at TEXT,valid INTEGER,body TEXT,revision INTEGER);
                CREATE TABLE identities(customer_id TEXT,email TEXT);
                INSERT INTO identities VALUES ('customer-A', 'buyer@example.net');
            """)
            db.execute('INSERT INTO meta VALUES (?,?)', (PUBLICATION_META, json.dumps(publication)))
            orders = [('a', order()['paid_at'], 'customer-A'),
                      ('after-cutoff', cutoff, 'customer-A'), ('unverified-order', cutoff, None)]
            for number, paid_at, customer in orders:
                body = json.dumps(dict(order_no=number, uid=100, amount_usd='500', pay_status=1))
                db.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)',
                           ('admin:266:'+number, '266', '1327', customer, paid_at, 1, body, 1))
        self.service.source = projection
        self.admin_rows(usage=lambda: [self.coupon_use(order_no='after-cutoff'),
                                      self.coupon_use(id=8, order_no='unverified-order', member_id=100)])
        with patch('user_customer_types.read_pinned_flags', return_value=({}, {})):
            self.assertEqual(['a'], [row['order_no'] for row in projection.read(self.now).customer_orders('customer-A')])
            self.service.update()
        review, = self.service.ledger.reviews(entry['id'])
        self.assertEqual(['manual_coupons'], review['reasons'])
        self.assertEqual(1, review['unattributed_coupon_logs'])

    def test_usage_and_grant_for_same_coupon_count_once_and_both_pin_evidence(self):
        entry = self.create()
        self.admin_rows(usage=lambda: [self.coupon_use()], grants=lambda: [self.grant(22)])
        self.service.update()
        review, = self.service.ledger.reviews(entry['id'])
        self.assertEqual(['manual_coupons'], review['reasons'])
        self.assertEqual(1, review['matches']['manual_coupons'])
        self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
        self.assertEqual('defer', review['decision'])

    def test_coupon_usage_visible_after_review_still_blocks_dispatch(self):
        entry = self.create()
        visible = False

        def grants():
            nonlocal visible
            visible = True
            return []

        self.admin_rows(usage=lambda: [self.coupon_use()] if visible else [], grants=grants)
        self.service.update()
        self.assertEqual('ready', self.service.ledger.entry(entry['id'])['state'])
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.service.dispatch()
        row = self.service.ledger.entry(entry['id'])
        self.assertEqual('deferred', row['state'])
        self.assertEqual('manual_coupons', row['result']['reason'])
        self.assertEqual([], self.bridge.sent)

    def test_admin_grant_visible_after_review_still_blocks_dispatch(self):
        entry = self.create()
        self.admin.coupons = [[], [self.grant(21)]]
        self.service.update()
        self.assertEqual('ready', self.service.ledger.entry(entry['id'])['state'])
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.service.dispatch()
        row = self.service.ledger.entry(entry['id'])
        self.assertEqual('deferred', row['state'])
        self.assertEqual('manual_coupons', row['result']['reason'])
        self.assertEqual([], self.bridge.sent)

    def test_grant_read_failure_stays_pending_then_late_grant_blocks_dispatch(self):
        entry = self.create()
        self.admin.coupons = [OSError('fixture unavailable')]
        self.service.update()
        self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
        self.admin.coupons = []
        self.now += timedelta(minutes=10)
        self.service.update()
        self.assertEqual('ready', self.service.ledger.entry(entry['id'])['state'])
        self.service.decide_entries('admin', dict(ids=[entry['id']], decision='confirmed'))
        self.admin.coupons = [[self.grant(22)]]
        self.service.dispatch()
        row = self.service.ledger.entry(entry['id'])
        self.assertEqual('manual_coupons', row['result']['reason'])
        self.assertEqual([], self.bridge.sent)

    def test_latest_refund_and_correction_control_dispatch(self):
        entry = self.create()
        self.service.update()
        self.service.decide_entries('admin', dict(ids=[entry['id']], decision='confirmed'))
        self.admin.issues = [dict(order_key='admin:266:a', paid_at=order()['paid_at'],
                                  refund='partial_observed', after_sales='none_observed')]
        self.service.dispatch()
        row = self.service.ledger.entry(entry['id'])
        self.assertEqual('exceptions', row['result']['reason'])
        self.assertEqual([], self.bridge.sent)
        self.source.orders = [order(valid=False)]
        self.tick(1)
        timeline = self.service.ledger.entry(entry['id'])
        self.assertEqual('void', timeline['state'])
        self.assertEqual([], self.service.group_view()['items'])

    def test_template_is_read_after_external_evidence_and_checked_at_dispatch_time(self):
        for change in ('snapshot', 'expiry'):
            with self.subTest(change=change):
                self.setUp()
                template = TEMPLATE.copy()
                if change == 'expiry':
                    template.update(time_effect=1, end_time=(self.now+timedelta(days=2, seconds=1)).isoformat())
                self.bridge.detail = lambda coupon: template.copy()
                entry = self.create()
                self.service.update()
                self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))

                def state():
                    if change == 'expiry':
                        self.now += timedelta(seconds=1)
                    else:
                        template['days'] = 21
                    return '已完成'

                self.admin_rows(status=state)
                self.service.dispatch()
                row = self.service.ledger.entry(entry['id'])
                self.assertEqual('template_changed', row['result'].get('reason'))
                self.assertEqual([], self.bridge.sent)

    def test_template_process_failure_does_not_stop_another_coupons_dispatch(self):
        for failure in (subprocess.TimeoutExpired('node', 1), subprocess.CalledProcessError(1, 'node')):
            with self.subTest(failure=type(failure).__name__):
                self.setUp()
                self.bridge.detail = lambda coupon: dict(TEMPLATE, id=coupon)
                self.source.orders.append(dict(order('b', 'customer-B', 101, 'second@example.net'),
                                               amount_usd='1000'))
                self.rule()
                self.service.save_rule('admin', dict(id='second', expected_version=0, tier='ultra', stage='silent',
                    customer_type='new', enabled=True, priority=1, daily_quota=1, coupon_id=456,
                    alert=True, owner=None))
                self.tick()
                self.tick(2)
                self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
                entries = {item['rule_id']: item['id'] for item in self.service.queue_view('delivery')['items']}

                def detail(coupon):
                    if coupon == 123:
                        raise failure
                    return dict(TEMPLATE, id=coupon)

                self.bridge.detail = detail
                self.service.dispatch()
                self.assertEqual('confirmed', self.service.ledger.entry(entries['first'])['state'])
                self.assertEqual('issued', self.service.ledger.entry(entries['second'])['state'])
                self.assertEqual([456], [item[0] for item in self.bridge.sent])

    def test_latest_projection_invalidates_event_before_daily_void_even_if_tier_still_matches(self):
        older = dict(order('older'), paid_at='2026-10-01T10:00:00+08:00')
        self.source.orders = [older, dict(order(), amount_usd='100')]
        entry = self.create()
        self.service.update()
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.source.orders = [older, order(valid=False)]
        self.tick(run=False)
        self.service.dispatch()
        row = self.service.ledger.entry(entry['id'])
        self.assertEqual('event_invalid', row['result'].get('reason'))
        self.assertEqual([], self.bridge.sent)

    def test_correction_reads_all_orders_without_ledger_write_lock_then_rechecks_projection(self):
        entry = self.create()
        self.source.orders = [order(valid=False)]
        self.tick(run=False)
        facts = self.service.facts()
        check = facts.find_orders

        def read(keys):
            with self.db() as db:
                db.execute('PRAGMA busy_timeout=0')
                db.execute('BEGIN IMMEDIATE')
            self.source.revision = '20'
            return check(keys)

        with patch.object(facts, 'find_orders', side_effect=read) as read_orders, \
                self.assertLogs('maintenance_service', level='INFO') as logs:
            self.service.update()
        read_orders.assert_called_once_with({'admin:266:a'})
        self.assertIn("observed=('publication', '20')", logs.output[-1])
        self.assertIn(f'expected={facts.token!r}', logs.output[-1])
        self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
        self.service.update()
        self.assertEqual('void', self.service.ledger.entry(entry['id'])['state'])

    def test_correction_does_not_void_an_event_changed_during_the_batch_read(self):
        entry = self.create()
        self.source.orders = [order(valid=False)]
        self.tick(run=False)
        facts = self.service.facts()
        check = facts.find_orders

        def read(keys):
            with self.db() as db:
                db.execute("UPDATE maintenance_events SET last_order_key='admin:266:replaced' WHERE id=?",
                           (entry['event_id'],))
            return check(keys)

        with patch.object(facts, 'find_orders', side_effect=read):
            self.service.update()
        with self.db() as db:
            self.assertEqual('active', db.execute('SELECT status FROM maintenance_events WHERE id=?',
                                                  (entry['event_id'],)).fetchone()[0])

    def test_dispatch_discards_failure_if_source_changes_during_template_read(self):
        for first_order in (order(valid=False), dict(order(), amount_usd='499')):
            with self.subTest(first_order=first_order):
                self.setUp()
                entry = self.create()
                self.service.update()
                self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
                self.source.orders = [first_order]
                self.tick(run=False)

                def detail(coupon):
                    self.source.orders = [order()]
                    self.tick(run=False)
                    return TEMPLATE.copy()

                self.bridge.detail = detail
                self.service.dispatch()
                self.assertEqual('confirmed', self.service.ledger.entry(entry['id'])['state'])
                self.assertEqual([], self.bridge.sent)
                self.bridge.detail = lambda coupon: TEMPLATE.copy()
                self.now += timedelta(minutes=2)
                self.service.dispatch()
                self.assertEqual('issued', self.service.ledger.entry(entry['id'])['state'])

    def test_claim_rechecks_event_status_after_template_read(self):
        entry = self.create()
        self.service.update()
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))

        def detail(coupon):
            with self.db() as db:
                db.execute("UPDATE maintenance_events SET status='void' WHERE id=?", (entry['event_id'],))
            return TEMPLATE.copy()

        self.bridge.detail = detail
        self.service.dispatch()
        self.assertEqual('event_invalid', self.service.ledger.entry(entry['id'])['result']['reason'])
        self.assertEqual([], self.bridge.sent)

    def test_configuration_change_rechecks_old_confirmation(self):
        entry = self.create()
        self.service.update()
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        config = self.service.save_config(dict(expected_version=0, stages=[14,30,60], high='600', ultra='1000'))
        self.assertEqual(1, config['version'])
        self.service.dispatch()
        self.assertEqual('tier_changed', self.service.ledger.entry(entry['id'])['result']['reason'])
        self.assertEqual([], self.bridge.sent)

    def test_config_commit_unknown_reads_back_the_original_version_without_rewriting(self):
        def committed_then_uncertain(path, config, expected):
            write_config(path, config, expected)
            raise ConfigCommitUnknown(config['version'])

        with patch('maintenance_service.write_config', side_effect=committed_then_uncertain) as writer:
            saved = self.service.save_config(dict(expected_version=0, stages=[14, 31, 60], high='500', ultra='1000'))
        self.assertEqual(1, writer.call_count)
        self.assertEqual((14, 31, 60), saved['stages'])
        self.assertEqual(1, saved['version'])

    def insert_case(self, ident, address='buyer@example.net', uid='100'):
        baseline = dict(identity=dict(emails=[address], uids=[uid]))
        with self.db() as db:
            db.execute('INSERT INTO vip_cases(id,week,opened_at,baseline) VALUES(?,?,?,?)',
                       (ident, '2026-10-05', self.now.isoformat(), json.dumps(baseline)))

    def test_review_rechecks_case_binding_with_each_projections_latest_identity(self):
        for move_during_review in (False, True):
            with self.subTest(move_during_review=move_during_review):
                self.setUp()
                entry = self.create()
                self.insert_case('a'*32, 'other@example.net', uid='101')

                def change_identity():
                    self.source.orders = [order(uid=101)]
                    self.tick(run=False)

                def exceptions(orders):
                    if move_during_review and self.source.orders[0]['uid'] == 100:
                        change_identity()
                    return []

                self.admin.exceptions = exceptions
                if not move_during_review:
                    change_identity()
                self.service.update()
                if move_during_review:
                    self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
                    self.assertEqual([], self.service.ledger.reviews(entry['id']))
                    self.now += timedelta(minutes=10)
                    self.service.update()
                self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
                self.assertEqual([], self.service.ledger.reviews(entry['id']))
                controller = TrackingController(self.path.parent / 'auth', lambda user: user == 'operator',
                                                auto_start=False)
                controller.maintenance = self.service
                query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_review'])
                status, payload = controller.get('operator', query)
                self.assertEqual(200, status)
                item, = payload['items']
                self.assertEqual('pending_identity', item['identity_status'])
                self.assertEqual('uid_case_conflict', item['identity_reason'])
                self.assertEqual(self.now, datetime.fromisoformat(item['identity_checked_at']))

                self.admin.exceptions = lambda orders: []
                self.source.orders = [order()]
                self.tick()
                self.assertEqual([], controller.get('operator', query)[1]['items'])
                query['view'] = ['phase_ready']
                item, = controller.get('operator', query)[1]['items']
                self.assertEqual(entry['id'], item['id'])
                self.assertNotIn('identity_reason', item)
                self.assertNotIn('identity_checked_at', item)

    def test_ambiguous_cases_keep_review_pending_until_admin_selection(self):
        first, second = 'a'*32, 'b'*32
        self.insert_case(first)
        self.insert_case(second)
        entry = self.create()
        self.service.update()
        self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
        view = self.service.customer_view('customer-A')
        self.assertEqual('pending_identity', view['case']['status'])
        self.assertEqual([first, second], view['matching_cases'])
        self.service.resolve_case('admin', dict(customer_id='customer-A', case_id=second, request_id='selected'))
        self.service.update()
        self.assertEqual('ready', self.service.ledger.entry(entry['id'])['state'])

    def test_case_variants_keep_pending_case_actionable_on_the_same_observation_day(self):
        self.source.orders = [order(address='Buyer@example.net')]
        case_id = 'a' * 32
        self.insert_case(case_id)
        entry = self.create()
        with self.db() as db:
            db.execute("UPDATE maintenance_cases SET case_id=NULL,status='pending_identity'")
            body = json.loads(db.execute('SELECT body FROM maintenance_customers').fetchone()[0])
            db.execute('UPDATE maintenance_customers SET body=?', (json.dumps(dict(body, email_conflict=True)),))
        self.source.orders.append(dict(order('other', 'customer-B', 401, 'buyer@example.net'), gid='42'))
        self.tick()
        view = self.service.customer_view('customer-A')
        self.assertFalse(view['customer']['email_conflict'])
        self.assertEqual(['customer-A', 'customer-B'], view['customer']['identity_link']['source_customer_ids'])
        self.assertEqual('pending_identity', view['case']['status'])
        self.assertEqual([case_id], view['matching_cases'])
        self.assertEqual('reviewing', self.service.ledger.entry(entry['id'])['state'])
        self.service.resolve_case('admin', dict(customer_id='customer-A', case_id=case_id, request_id='selected'))
        self.tick()
        self.assertEqual('ready', self.service.ledger.entry(entry['id'])['state'])

    def test_new_primary_customer_inherits_an_alias_pending_case_until_admin_confirms(self):
        self.create()
        with self.db() as db:
            case_id = db.execute('SELECT case_id FROM maintenance_cases WHERE customer_id=?',
                                 ('customer-A',)).fetchone()[0]
            db.execute("UPDATE maintenance_cases SET status='pending_identity' WHERE customer_id='customer-A'")
        self.source.orders.append(dict(order('earlier', 'customer-B', 101, 'BUYER@example.net'),
                                       paid_at='2026-10-01T10:00:00+08:00', amount_usd='1'))
        self.tick(1)
        view = self.service.customer_view('customer-B')
        self.assertEqual('pending_identity', view['case']['status'])
        self.assertEqual([case_id], view['matching_cases'])
        self.service.resolve_case('admin', dict(customer_id='customer-B', case_id=case_id, request_id='selected'))
        self.assertEqual(case_id, self.service.customer_view('customer-B')['case']['case_id'])
        with self.db() as db:
            self.assertEqual(('linked', case_id), tuple(db.execute(
                'SELECT status,case_id FROM maintenance_cases WHERE customer_id=?', ('customer-A',)).fetchone()))

    def test_new_case_conflict_after_review_prevents_dispatch_until_admin_selection(self):
        entry = self.create()
        self.service.update()
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.insert_case('a'*32)
        self.service.dispatch()
        self.assertEqual('confirmed', self.service.ledger.entry(entry['id'])['state'])
        self.assertEqual([], self.bridge.sent)
        self.assertEqual('pending_identity', self.service.customer_view('customer-A')['case']['status'])
        self.service.resolve_case('admin', dict(customer_id='customer-A', case_id='a'*32, request_id='selected'))
        self.now += timedelta(minutes=1)
        self.service.dispatch()
        self.assertEqual('issued', self.service.ledger.entry(entry['id'])['state'])

    def test_dispatch_uses_latest_customer_identity_to_check_case_conflicts(self):
        entry = self.create()
        self.service.update()
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.insert_case('a'*32, 'other@example.net', uid='101')
        self.source.orders = [order(uid=101)]
        self.tick(run=False)
        self.service.dispatch()
        self.assertEqual('confirmed', self.service.ledger.entry(entry['id'])['state'])
        self.assertEqual([], self.bridge.sent)

    def weekly_cohort(self, scope):
        source = FakeSource()
        paid_at = datetime.fromisoformat(self.source.orders[0]['paid_at'])
        member = buyer(100, payment(1, paid_at))
        member['email'] = 'BUYER@example.net'
        member['identity']['emails'] = [member['email']]
        source.entries = [member] if scope == UK_US else []
        source.preferred = [dict(member, scope=PREFERRED)] if scope == PREFERRED else []
        self.vip.source = source

    def test_weekly_refresh_reuses_open_stage_case_by_verified_email(self):
        for scope, other in ((UK_US, PREFERRED), (PREFERRED, UK_US)):
            with self.subTest(scope=scope):
                self.setUp()
                entry = self.create(owner='operator')
                stage_case = self.service.customer_view('customer-A')['case']
                self.weekly_cohort(scope)

                self.assertEqual('ready', self.vip.refresh()['scope_status'][scope])

                view = self.service.customer_view('customer-A')
                self.assertEqual([], view['matching_cases'])
                self.assertEqual(stage_case, view['case'])
                weekly_case, = self.vip.queue(scope=scope)['items']
                self.assertEqual(stage_case['case_id'], weekly_case['case_id'])
                self.assertEqual('operator', weekly_case['owner'])
                self.assertEqual([], self.vip.queue(scope=other)['items'])
                self.service.update()
                ready, = self.service.queue_view('ready')['items']
                self.assertEqual(entry['id'], ready['id'])

    def test_stage_maintenance_reuses_open_weekly_case_by_verified_email(self):
        for scope in (UK_US, PREFERRED):
            with self.subTest(scope=scope):
                self.setUp()
                self.weekly_cohort(scope)
                self.assertEqual('ready', self.vip.refresh()['scope_status'][scope])
                weekly_case, = self.vip.queue(scope=scope)['items']

                entry = self.create(owner='operator')
                self.service.update()

                view = self.service.customer_view('customer-A')
                self.assertEqual([], view['matching_cases'])
                self.assertEqual('linked', view['case']['status'])
                self.assertEqual(weekly_case['case_id'], view['case']['case_id'])
                updated, = self.vip.queue(scope=scope)['items']
                self.assertEqual(weekly_case['case_id'], updated['case_id'])
                self.assertEqual('operator', updated['owner'])
                ready, = self.service.queue_view('ready')['items']
                self.assertEqual(entry['id'], ready['id'])

    def test_new_stage_after_closed_case_opens_another_case(self):
        self.vip = VipMaintenance(Store(self.path.parent), clock=lambda: self.now)
        self.create()
        prior = self.service.customer_view('customer-A')['case']['case_id']
        self.vip.feedback('operator', dict(case_id=prior, request_id='1'*32, event='claim'))
        self.vip.feedback('operator', dict(case_id=prior, request_id='2'*32, event='close'))
        self.tick(16)
        current = self.service.customer_view('customer-A')['case']
        self.assertEqual('linked', current['status'])
        self.assertIsNotNone(current['case_id'])
        self.assertNotEqual(prior, current['case_id'])

    def test_two_orders_sharing_uid_do_not_cross_attach_cases(self):
        self.rule(owner='operator')
        with self.db() as db:
            baseline = dict(identity=dict(emails=['other@example.net'], uids=['100']))
            db.execute('INSERT INTO vip_cases(id,week,opened_at,baseline,owner) VALUES(?,?,?,?,?)',
                       ('a'*32, '2026-10-05', self.now.isoformat(), json.dumps(baseline), 'previous'))
        self.tick()
        self.tick(2)
        view = self.service.customer_view('customer-A')
        self.assertEqual('pending_identity', view['case']['status'])
        self.assertIsNone(view['case']['case_id'])
        self.assertEqual([], view['contacts'])
        with self.assertRaises(ValueError):
            self.service.resolve_case('admin', dict(customer_id='customer-A', case_id='a'*32, request_id='fault'))
        resolved = self.service.resolve_case('admin', dict(customer_id='customer-A', case_id=None, request_id='safe'))
        self.assertNotEqual('a'*32, resolved['case_id'])
        self.assertEqual('linked', self.service.customer_view('customer-A')['case']['status'])

    def test_verified_email_case_is_preserved_and_dispatch_uses_lowercase(self):
        self.source.orders = [order(address='Buyer@example.com')]
        self.insert_case('a'*32, 'buyer@example.com')
        entry = self.create()
        self.service.update()
        self.assertEqual('Buyer@example.com', entry['email'])
        view = self.service.customer_view('customer-A')
        self.assertEqual('Buyer@example.com', view['customer']['email'])
        self.assertEqual('a'*32, view['case']['case_id'])
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.service.dispatch()
        self.assertEqual('issued', self.service.ledger.entry(entry['id'])['state'])
        self.assertEqual('buyer@example.com', self.bridge.sent[0][1])

    def test_same_email_case_variants_count_as_one_customer_with_both_fc_orders(self):
        self.source.orders = [order(address='Buyer@example.com'),
                              order('b', 'customer-B', 101, 'buyer@example.com')]
        self.rule()
        self.tick()
        self.tick(2)
        customer = self.service.customer_view('customer-A')['customer']
        self.assertEqual('1000.00', customer['amount_usd'])
        self.assertEqual(['customer-A', 'customer-B'], customer['identity_link']['source_customer_ids'])
        self.assertEqual(1, sum(group['count'] for group in self.service.group_view()['groups']))

    def test_different_email_evidence_in_latest_identities_defers_existing_confirmation(self):
        self.source.orders = [order(address='Buyer@example.com')]
        entry = self.create()
        self.service.update()
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.source.orders.append(order('b', 'customer-B', 101, 'buyer@example.com'))
        self.source.identities['customer-B'] = 'different@example.net'
        self.tick(run=False)
        self.service.dispatch()
        item, = self.service.queue_view('delivery')['items']
        self.assertEqual('confirmed', item['state'])
        self.assertEqual('pending_identity', item['identity_status'])
        self.assertEqual('email_conflict', item['identity_reason'])
        self.assertEqual([], self.bridge.sent)

        self.source.orders.pop()
        self.source.identities.clear()
        self.tick(run=False)
        self.now += timedelta(minutes=2)
        self.service.dispatch()
        item, = self.service.queue_view('delivery')['items']
        self.assertEqual('issued', item['state'])
        self.assertIsNone(item.get('identity_reason'))
        self.assertEqual(1, len(self.bridge.sent))

    def test_dispatch_reaches_the_101st_item_while_earlier_identities_stay_pending(self):
        self.source.orders = [order(str(i), f'customer-{i}', 1000+i, f'buyer-{i}@example.net')
                              for i in range(101)]
        self.rule()
        self.tick()
        self.tick(2)
        for _ in range(4):
            self.service.update()
        confirmed = self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))
        self.assertEqual(101, len(confirmed['changed']))
        entries = self.service.ledger.queue(('confirmed',), limit=101)
        blocked, last = entries[:100], entries[-1]
        for i, entry in enumerate(blocked):
            self.source.orders.append(order(f'collision-{i}', f'collision-{i}', 2000+i, entry['email']))
            self.source.identities[f'collision-{i}'] = f'different-{i}@example.net'
        self.tick(run=False)

        with self.assertLogs('maintenance_service', level='WARNING'):
            self.service.dispatch()
        self.assertEqual([], self.bridge.sent)
        self.now += timedelta(minutes=2)
        with self.assertLogs('maintenance_service', level='WARNING'):
            self.service.dispatch()
        self.assertEqual('issued', self.service.ledger.entry(last['id'])['state'])
        self.assertEqual([last['email']], [item[1] for item in self.bridge.sent])
        self.assertTrue(all(self.service.ledger.entry(entry['id'])['state'] == 'confirmed' for entry in blocked))

    def test_dispatch_keeps_rule_priority_while_an_earlier_rule_waits_to_retry(self):
        self.bridge.detail = lambda coupon: dict(TEMPLATE, id=coupon)
        self.rule()
        self.service.save_rule('admin', dict(id='second', expected_version=0, tier='high', stage='silent',
            customer_type='new', enabled=True, priority=1, daily_quota=1, coupon_id=456, alert=True, owner=None))
        self.tick()
        self.tick(2)
        self.service.decide_entries('admin', dict(ids='all', decision='confirmed'))

        def detail(coupon):
            if coupon == 123:
                raise subprocess.TimeoutExpired('node', 1)
            return dict(TEMPLATE, id=coupon)

        self.bridge.detail = detail
        self.service.dispatch()
        self.now += timedelta(seconds=15)
        self.service.dispatch()
        self.assertEqual([], self.bridge.sent)
        self.bridge.detail = lambda coupon: dict(TEMPLATE, id=coupon)
        self.now += timedelta(minutes=1)
        self.service.dispatch()
        self.assertEqual([123], [item[0] for item in self.bridge.sent])
        self.service.dispatch()
        self.assertEqual([123], [item[0] for item in self.bridge.sent])

    def test_assignment_only_fills_empty_and_manual_change_uses_cas(self):
        self.rule(owner='operator')
        self.tick()
        self.tick(2)
        view = self.service.customer_view('customer-A')
        self.assertEqual('operator', view['case']['owner'])
        arguments = dict(request_id='manual-1', customer_id='customer-A', expected=None, value='admin')
        with self.assertRaises(ValueError):
            self.service.modify('admin', 'owner', arguments)
        arguments['expected'] = 'operator'
        self.assertTrue(self.service.modify('admin', 'owner', arguments)['changed'])
        self.assertTrue(self.service.modify('admin', 'owner', arguments)['reused'])
        self.assertEqual('admin', self.service.customer_view('customer-A')['case']['owner'])
        with self.assertRaises(PermissionError):
            self.service.modify(None, 'tier', dict(arguments, value='ultra'))
        self.assertTrue(self.service.modify('admin', 'tier',
            dict(request_id='tier-1', customer_id='customer-A', expected=None, value='ultra'))['changed'])
        self.assertEqual('high', self.service.customer_view('customer-A')['customer']['tier'])
        self.assertEqual(1, len(self.service.ledger.queue(('ready',))))

    def test_group_count_and_last_page_share_the_display_tier_and_identity(self):
        controller = TrackingController(self.path.parent / 'group-auth', lambda user: user == 'operator', auto_start=False)
        controller.maintenance = self.service
        with self.service.ledger.db() as db:
            for index in range(23):
                ident = f'group-{index:02d}'
                body = dict(customer_id=ident, email=f'{ident}@example.net', tier='high',
                            stage='recent', customer_type='old' if index == 22 else 'new',
                            last_order_key=ident)
                db.execute('INSERT INTO maintenance_customers VALUES (?,?)', (ident, json.dumps(body)))
            db.execute('INSERT INTO maintenance_overrides VALUES (?,?)', ('group-00', 'ultra'))
            db.execute('INSERT INTO maintenance_events VALUES (?,?,?,?,?,?,?)',
                       ('alert', 'group-21', 'group-21', self.now.isoformat(), '{}', 'active', 1))
        base = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_groups'])
        self.assertEqual(0, controller.get('operator', base)[1]['total'])
        query = dict(base, tier=['high'], stage=['recent'], customer_type=['new'])
        with self.assertRaises(PermissionError):
            controller.get('viewer', query)
        with self.assertRaises(ValueError):
            controller.get('operator', dict(query, stage=['invalid']))
        first = controller.get('operator', query)[1]
        last = controller.get('operator', dict(query, offset=['20']))[1]
        group = next(row for row in first['groups']
                     if (row['tier'], row['stage'], row['customer_type']) == ('high', 'recent', 'new'))
        self.assertEqual((21, 21, 20), (group['count'], first['total'], first['next_offset']))
        self.assertEqual(20, len(first['items']))
        self.assertEqual(21, last['total'])
        self.assertIsNone(last['next_offset'])
        self.assertEqual(['group-21@example.net'], [row['email'] for row in last['items']])
        self.assertTrue(last['items'][0]['alert'])

    def test_get_and_post_reject_callers_without_real_admin_session(self):
        controller = TrackingController(self.path.parent / 'auth', lambda user: user == 'operator', auto_start=False)
        controller.maintenance = self.service
        query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_groups'])
        for user in (None, 'viewer'):
            with self.assertRaises(PermissionError):
                controller.get(user, query)
            with self.assertRaises(PermissionError):
                controller.post(user, dict(kind='hermes_customer_tracking', action='phase_decide',
                                           ids='all', decision='confirmed'))
        self.assertEqual(200, controller.get('operator', query)[0])

    def test_user_projection_reads_published_timestamp_as_a_shanghai_history_boundary(self):
        config_source = ROOT.parent / 'user-analytics-20261022' / 'source' / 'user_config.json'
        config = json.loads(config_source.read_text('utf-8'))
        cutoff = self.now.replace(hour=0).isoformat()
        path = self.path.with_name('customers.sqlite3')
        start_values = (config['history_backfill_start'], '2025-12-31T16:00:00Z', '2026-01-01')
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO meta VALUES ('revision', '1');
                CREATE TABLE orders(order_key TEXT,site TEXT,gid TEXT,customer_id TEXT,paid_at TEXT,
                                    valid INTEGER,body TEXT,revision INTEGER);
                CREATE TABLE identities(customer_id TEXT,email TEXT);
                INSERT INTO identities VALUES ('customer-A', 'Buyer@example.net');
            """)
            for ident, paid in (('before', '2025-12-31T23:59:59+08:00'),
                                ('first', '2026-01-01T00:00:00+08:00')):
                order_body = json.dumps(dict(order_no=ident, uid=100, amount_usd='500', pay_status=1))
                db.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)',
                           ('admin:266:'+ident, '266', '1327', 'customer-A', paid, 1, order_body, 1))

        for start in start_values:
            with self.subTest(start=start):
                publication = dict(contract=PUBLICATION_CONTRACT, cadence='daily', cutoff=cutoff,
                                   published_at=self.now.isoformat(), captured_at=self.now.isoformat(),
                                   refresh_health={}, coverage_context={}, source_status_rule_versions=[],
                                   data_version='1', config=dict(config, history_backfill_start=start),
                                   jobs=[], flag_manifests=[])
                publication['publication_id'] = 'uw_' + publication_digest(publication)[:32]
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)',
                               (PUBLICATION_META, json.dumps(publication)))
                projection = UserProjection(path)
                with patch('user_customer_types.read_pinned_flags', return_value=({}, {})):
                    for latest in (False, True):
                        rows = projection.read(self.now, latest=latest).customer_orders('customer-A')
                        self.assertEqual(['first'], [row['order_no'] for row in rows])
                        self.assertEqual('Buyer@example.net', rows[0]['email'])

    def test_stage_refresh_streams_projection_and_keeps_as_of_first_purchase(self):
        path = self.path.with_name('customers.sqlite3')
        cutoff = self.source.current.isoformat()
        publication = dict(contract=PUBLICATION_CONTRACT, cadence='daily', cutoff=cutoff,
                           published_at=self.now.isoformat(), captured_at=self.now.isoformat(),
                           refresh_health={}, coverage_context={}, source_status_rule_versions=[],
                           data_version='1', config=dict(sites=['266']), flag_manifests=[],
                           jobs=[dict(site='266', state='complete', start='2026-01-01T00:00:00+08:00',
                                      end=cutoff, body='{}')])
        publication['publication_id'] = 'uw_' + publication_digest(publication)[:32]
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript('''
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
                INSERT INTO meta VALUES ('revision', '1');
                CREATE TABLE orders(order_key TEXT PRIMARY KEY,site TEXT,gid TEXT,customer_id TEXT,
                                    paid_at TEXT,valid INTEGER,body TEXT,revision INTEGER);
                CREATE TABLE identities(customer_id TEXT,email TEXT);
                INSERT INTO identities VALUES ('customer-A', 'buyer@example.net');
            ''')
            db.execute('INSERT INTO meta VALUES (?,?)', (PUBLICATION_META, json.dumps(publication)))

            def insert(number, customer, gid, paid_at, amount, *, valid=True, padding=''):
                body = json.dumps(dict(order_no=number, uid=100, amount_usd=amount, padding=padding))
                db.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)',
                           ('admin:266:' + number, '266', gid, customer, paid_at, valid, body, 1))

            date1 = '2026-10-01T12:00:00+08:00'
            insert('first', 'customer-A', '42', '2026-09-01T12:00:00+08:00', '700')
            insert('known', 'customer-A', '1327', date1, '500')
            insert('unknown', 'customer-A', '1327', date1, None)
            insert('invalid', 'customer-A', '1327', date1, '1000', valid=False)
            insert('future', 'customer-A', '1327', cutoff, '1000')
            padding = 'x' * (128 * 1024)
            for index in range(160):
                insert(f'small-{index}', f'small-{index}', '1327', date1, '1', padding=padding)

        self.service.source = UserProjection(path)
        labels = {hashlib.sha256(b'first').hexdigest(): 'old', hashlib.sha256(b'known').hexdigest(): 'new'}
        with patch('user_customer_types.read_pinned_flags', return_value=(labels, {})):
            tracemalloc.start()
            try:
                self.service.update()
                _, peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()
        customer = self.service.customer_view('customer-A')['customer']
        self.assertEqual(('high', 'old', '500.00', 1, 'admin:266:unknown'),
                         tuple(customer[key] for key in ('tier', 'customer_type', 'amount_usd',
                                                       'unknown_amount_orders', 'last_order_key')))
        self.assertEqual(1, sum(group['count'] for group in self.service.group_view()['groups']))
        self.assertLess(peak, 10 * 1024 * 1024)

        config, _, _ = load_config(self.service.config_path)
        first_pin = self.service.source.read(self.now)
        with closing(sqlite3.connect(path)) as db, db:
            db.row_factory = sqlite3.Row
            previous = dict(db.execute('SELECT * FROM orders WHERE order_key=?', ('admin:266:known',)).fetchone())
            db.execute('CREATE TABLE revisions(id INTEGER PRIMARY KEY,body TEXT)')
            db.execute('INSERT INTO revisions VALUES(?,?)', (2, json.dumps([previous])))
            db.execute("UPDATE meta SET value='2' WHERE key='revision'")
            db.execute("UPDATE orders SET revision=2,valid=0 WHERE order_key=?", (previous['order_key'],))

        with self.assertRaisesRegex(LookupError, 'maintenance_projection_changed'):
            first_pin.stage_cohort(first_pin.day, config)
        with patch('user_customer_types.read_pinned_flags', return_value=(labels, {})):
            pinned = self.service.source.read(self.now)
            self.assertEqual('high', pinned.stage_cohort(pinned.day, config)['customer-A']['tier'])
            latest = self.service.source.read(self.now, latest=True)
            self.assertEqual({'customer-A': 'admin:266:future'},
                             latest.latest_fc_order_keys({'customer-A'}, self.now))
            self.assertEqual({}, latest.stage_cohort(latest.day, config))
            recent = dict(latest.customer_groups(paid_window=(
                datetime(2026, 10, 1, tzinfo=SH), datetime(2026, 10, 2, tzinfo=SH))))
            self.assertEqual({'first', 'unknown'}, {row['order_no'] for row in recent['customer-A']})
            self.assertEqual({}, dict(latest.customer_groups(paid_window=(
                datetime(2026, 8, 1, tzinfo=SH), datetime(2026, 9, 1, tzinfo=SH)))))
            import user_version_index
            with closing(sqlite3.connect(path)) as db, db:
                db.row_factory = sqlite3.Row
                self.assertTrue(user_version_index.build_batch(db)['ready'])
            indexed = self.service.source.read(self.now)
            self.assertEqual(pinned.stage_cohort(pinned.day, config), indexed.stage_cohort(indexed.day, config))

    def test_verified_uid_query_has_no_start_time_search(self):
        request = []
        def read(path, params):
            request.append((path, params))
            return dict(total=0, list=[])
        self.assertEqual([], AdminFacts(read).grants('100'))
        self.assertEqual('/admin/user.MemberCoupon/index', request[0][0])
        self.assertEqual('member_id', request[0][1]['search[0][field]'])
        self.assertEqual('100', request[0][1]['search[0][val]'])
        self.assertNotIn('start_time', request[0][1].values())

class OutreachTemplateFile(unittest.TestCase):
    def test_manual_coupon_copy_shows_percent_and_validity_and_cannot_render_a_cap(self):
        from maintenance_outreach import load_templates, render

        templates = load_templates(ROOT / 'outreach-templates.example.json')
        coupon = dict(mode_type=2, reduce='90', days=7, max_reduce='30')
        template = templates[('high', 'churn', 'whatsapp', 'granted')]
        copy = render(template, coupon)['body']
        self.assertIn('10%', copy)
        self.assertIn('7-day', copy)
        self.assertNotIn('$', copy)
        self.assertEqual('暂无文案', render(dict(template, body='Up to ${coupon_cap_usd}'), coupon)['body'])

    def test_whatsapp_templates_with_null_subject_load(self):
        from maintenance_outreach import load_templates
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'templates.json'
            path.write_text(json.dumps({
                'version': 1,
                'placeholders': ['coupon_percent', 'coupon_cap_usd', 'coupon_valid_days', 'shop_url', 'coupons_url'],
                'templates': [{'id': 'wa', 'tier': 'high', 'stage': 'churn', 'channel': 'whatsapp', 'coupon': 'none',
                               'strategy_zh': '策略', 'subject': None, 'body': 'Hi from MMOEXP {shop_url}'}]}), 'utf-8')
            templates = load_templates(path)
        self.assertEqual(templates[('high', 'churn', 'whatsapp', 'none')]['subject'], '')

