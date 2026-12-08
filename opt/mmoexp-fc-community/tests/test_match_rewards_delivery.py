import json
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from match_rewards import RewardError, RewardStore, coupon_snapshot_fingerprint
from match_rewards_delivery import CouponBridge, RewardDelivery, WeeklyEmailDelivery, email_fingerprint, grant_result
from verified_prize_claim import VerifiedPrizeClaims


COUPON = dict(id=2001, fetch_scene=4, status=1, mode_type=1,
              attain="10.00", reduce="0.50", limit_qty=10, repeat_qty=1,
              site_id=266, game_id=1327)


class CouponHTTPTests(unittest.TestCase):
    def test_weekly_claim_and_reconciliation_keep_the_original_batch(self):
        row = {**COUPON, 'type': 1, 'mode_type': 2, 'time_effect': 2, 'days': 7,
               'limit_qty': 30, 'is_open': 0, 'attain': 0, 'reduce': '92', 'max_reduce': 0}
        email = 'winner@example.test'
        with tempfile.TemporaryDirectory() as folder:
            store = VerifiedPrizeClaims(Path(folder) / 'weekly.sqlite3')
            prize = store.issue('2026-W50', 'proof-001', 'discord:1234', row, 2000, now=1000)
            claim = store.redeem_email_for_player('2026-W50', 'discord:1234', email, now=1000)
            claim_id = prize['claim_id']
            batch = claim['batch_no']
            self.assertEqual(batch, 'FC27W_' + claim_id.upper())
            bridge = CouponBridge()
            delivery = WeeklyEmailDelivery(store, bridge)
            with patch.object(bridge, '_request', side_effect=[
                {'row': row}, {'mode': 'async', 'job_id': 'job-25'},
                {'batch_no': batch, 'job_id': 'job-25', 'success': 1,
                 'rows': [{'email': email, 'member_coupon_id': '81'}]},
            ]) as request:
                self.assertEqual(delivery.deliver(claim_id, email.upper())['status'], 'pending')
                self.assertEqual(delivery.deliver(claim_id, email)['status'], 'pending')
                with self.assertRaisesRegex(RewardError, 'email changed'):
                    delivery.reconcile(claim_id, 'different@example.test')
                self.assertEqual(delivery.reconcile(claim_id, email)['status'], 'confirmed')
            self.assertEqual([call.args[0] for call in request.call_args_list], [
                '/admin/market.Coupon/edit?id=2001', '/admin/market.CouponGrant/import',
                '/admin/market.CouponGrant/jobStatus?job_id=job-25'])
            payload = request.call_args_list[1].args[1]
            self.assertEqual((payload['grant_batch_no'], payload['emails']), (batch, email))

    def test_exact_loopback_calls_without_retry_or_redirect(self):
        batch = 'FC27R_' + 'A' * 32
        calls = []
        email = 'member@example.test'

        class Proxy(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send_data(self, data):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({'code': 1, 'data': data}).encode())

            def do_GET(self):
                calls.append((self.command, self.path, None))
                if self.path.startswith('/admin/market.Coupon/edit?'):
                    self.send_data({'row': dict(COUPON, private_field='do not return')})
                else:
                    self.send_data({'rows': [{'email': email, 'member_coupon_id': 3001}],
                                    'batch_no': batch, 'job_id': 'job:1', 'success': 1})

            def do_POST(self):
                calls.append((self.command, self.path, json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                if len(calls) == 2:
                    self.send_data({'mode': 'async', 'job_id': 'job:1'})
                else:
                    self.send_response(307)
                    self.send_header('Location', '/duplicate')
                    self.end_headers()

        with HTTPServer(('127.0.0.1', 0), Proxy) as proxy:
            worker = threading.Thread(target=proxy.serve_forever, daemon=True)
            worker.start()
            try:
                def loopback(host, port, timeout):
                    self.assertEqual((host, port, timeout), ('127.0.0.1', 8911, 95))
                    return HTTPConnection(host, proxy.server_port, timeout=2)

                with patch('match_rewards_delivery.HTTPConnection', side_effect=loopback):
                    bridge = CouponBridge()
                    self.assertEqual(bridge.detail(2001), COUPON)
                    self.assertEqual(bridge.grant(2001, email.upper(), batch)['job_id'], 'job:1')
                    self.assertEqual(bridge.reconcile('job:1', email, batch)['member_coupon_id'], '3001')
                    with self.assertRaises(RewardError):
                        bridge.grant(2001, email, batch)
                    with self.assertRaises(RewardError):
                        bridge.grant(2001, email, 'invalid-batch')
            finally:
                proxy.shutdown()
                worker.join()
        payload = {'site_id': 266, 'coupon_id': 2001, 'grant_batch_no': batch, 'emails': email}
        self.assertEqual(calls, [('GET', '/admin/market.Coupon/edit?id=2001', None),
                                 ('POST', '/admin/market.CouponGrant/import', payload),
                                 ('GET', '/admin/market.CouponGrant/jobStatus?job_id=job%3A1', None),
                                 ('POST', '/admin/market.CouponGrant/import', payload)])

    def test_grant_receipt_validation_preserves_original_identity(self):
        email = 'member@example.test'
        confirmed = {'rows': [{'email': email, 'member_coupon_id': '8'}], 'success': 1}
        for changes in ({'batch_no': 'different'}, {'job_id': 'different'}, {'total': 2},
                        {'success': True}, {'success': '1'}, {'not_found': 1}, {'rows': []}):
            with self.subTest(changes=changes):
                self.assertEqual(grant_result(dict(confirmed, **changes), email, 'batch', 'job')['state'], 'unknown')
        self.assertEqual(grant_result(confirmed, email, 'batch', 'job')['state'], 'confirmed')


class CouponFake:
    def __init__(self):
        self.row = dict(COUPON)
        self.grants = []
        self.jobs = []
        self.grant_result = {"state": "confirmed", "member_coupon_id": "9001"}
        self.job_result = {"state": "confirmed", "member_coupon_id": "9001"}

    def detail(self, coupon_id):
        return dict(self.row)

    def grant(self, coupon_id, email, batch_no):
        self.grants.append((coupon_id, email, batch_no))
        if isinstance(self.grant_result, Exception):
            raise self.grant_result
        return dict(self.grant_result)

    def reconcile(self, job_id, email, batch_no):
        self.jobs.append((job_id, email, batch_no))
        return dict(self.job_result)


class RewardDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = RewardStore(Path(self.tmp.name) / "reward.sqlite3")
        self.store.configure_offer("pilot", COUPON["id"],
                                   coupon_snapshot_fingerprint(COUPON), 3, 2, enabled=True)
        self.store.credit_site_points(42, "site:test-fixture-42", 3)
        self.claim = self.store.claim("pilot", 42)
        self.adapter = CouponFake()
        self.member = dict(site_id=266, member_id=42,
                           email="Owner@Example.com", email_verified=True,
                           account_active=True)
        self.delivery = RewardDelivery(self.store, lambda _: self.member, self.adapter)

    def test_sends_once_to_verified_member_and_duplicate_returns_original(self):
        first = self.delivery.deliver(self.claim["claim_id"])
        second = self.delivery.deliver(self.claim["claim_id"])
        self.assertEqual(first["status"], "confirmed")
        self.assertEqual(second["member_coupon_id"], "9001")
        self.assertEqual(self.adapter.grants,
                         [(2001, "owner@example.com", self.claim["batch_no"])])
        self.assertEqual(first["recipient_email_hash"],
                         email_fingerprint("owner@example.com"))
        self.assertNotIn("owner@example.com", repr(first))

    def test_unverified_or_mismatched_member_cannot_start_grant(self):
        for change in (dict(email_verified=False), dict(member_id=43),
                       dict(site_id=999), dict(account_active=False)):
            self.member = {**self.member, **change}
            with self.assertRaisesRegex(RewardError, "Verified MMOEXP member"):
                self.delivery.deliver(self.claim["claim_id"])
        self.assertEqual(self.adapter.grants, [])
        self.assertEqual(self.store.grant_target(self.claim["claim_id"])["status"],
                         "reserved")

    def test_coupon_scope_or_terms_change_blocks_post(self):
        self.adapter.row["game_id"] = 999
        with self.assertRaisesRegex(RewardError, "FC27 coupon"):
            self.delivery.deliver(self.claim["claim_id"])
        self.adapter.row = {**COUPON, "reduce": "1.00"}
        with self.assertRaisesRegex(RewardError, "changed"):
            self.delivery.deliver(self.claim["claim_id"])
        self.assertEqual(self.adapter.grants, [])

    def test_timeout_freezes_original_claim_and_never_reposts(self):
        self.adapter.grant_result = TimeoutError("admin response unknown")
        self.assertEqual(self.delivery.deliver(self.claim["claim_id"])["status"],
                         "unknown")
        self.delivery.deliver(self.claim["claim_id"])
        self.assertEqual(len(self.adapter.grants), 1)
        self.assertEqual(self.store.balance(42), 0)

    def test_async_result_only_checks_original_job(self):
        self.adapter.grant_result = {"state": "pending", "job_id": "job-7"}
        self.assertEqual(self.delivery.deliver(self.claim["claim_id"])["status"],
                         "pending")
        self.assertEqual(self.delivery.reconcile(self.claim["claim_id"])["status"],
                         "confirmed")
        self.assertEqual(self.adapter.jobs,
                         [("job-7", "owner@example.com", self.claim["batch_no"])])
        self.assertEqual(len(self.adapter.grants), 1)

    def test_email_change_during_async_job_stops_automatic_reconciliation(self):
        self.adapter.grant_result = {"state": "pending", "job_id": "job-7"}
        self.delivery.deliver(self.claim["claim_id"])
        self.member = {**self.member, "email": "new@example.com"}
        self.assertEqual(self.delivery.reconcile(self.claim["claim_id"])["status"],
                         "unknown")
        self.assertEqual(self.adapter.jobs, [])
        self.assertEqual(len(self.adapter.grants), 1)


if __name__ == "__main__":
    unittest.main()
