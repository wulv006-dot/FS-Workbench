"""CLI contract, with SSH replaced at the process boundary. No production requests."""
import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qsl, urlsplit

import fc_weekly_pack as weekly


def fixture(query):
    start, end = (date.fromisoformat(query[k]) for k in ('start', 'end'))
    days = [str(start + timedelta(days=i)) for i in range((end - start).days + 1)]
    period = dict(start=str(start), end=str(end))
    mode = query['mode']
    if mode == 'fc-project-review':
        if query.get('view'):
            return dict(profile='FC27', scope='all', period=period, status='complete',
                        totals=dict(grossCny=12, coveredOrders=1), revision='fixture-same',
                        coverage=dict(adminComplete=True, missingDays=[]),
                        daily=[dict(date=d) for d in days])
        return dict(revision='fixture-review', packets=[dict(game='FC27', scope='all', **period,
                    kpi=dict(salesUsd=18, orders=1, payingCustomers=1, newCustomers=0),
                    daily=[dict(date=d, salesUsd=18, orders=1) for d in days],
                    adminDimensions=dict(countries=[], payments=[]),
                    ordersData=dict(products=[dict(name='Coins')], customerLifecycle=[dict(lifecycle='new', customers=1)],
                    delivery=dict(start=str(start), end=str(end), status='partial')),
                    prices=dict(start=str(start), end=str(end), tiers=[dict(platform='PS')]), coverage=[])])
    if mode == 'summary':
        bounds = [f'{start} 00:00', f'{end + timedelta(days=1)} 00:00']
        country = query.get('country_code', '')
        metrics = {k: dict(status='available', value=v) for k, v in dict(
            revenueUsd=18, orders=1, refundAmountUsd=0, refundOrders=0,
            paymentSuccessRatePct=95, fulfillmentRatePct=90, payingCustomers=1,
            newCustomers=0).items()}
        admin = dict(status='available', normalisedScope='all-websites', filters=dict(
            game='1327', site='', country_code=country, pay_status=1, date=bounds),
            effective_scope=dict(game='1327', site='all', country_code=country or 'all',
                                 period=dict(zip(('start', 'end'), bounds))),
            metrics=metrics, dimensions=dict(payments=[dict(name='PayPal', orders=1)]))
        return dict(profile=dict(key='FC27', supplement=admin))
    if mode == 'profit-history':
        return dict(history=dict(daily=[dict(date=d, currency='CNY', profileKey='FC27', status='available',
                    sourceContract='order-shipping-v1', scope=dict(sites='all-websites',
                    orderGameId='1322', orderProductType='-1', orderStatus='-1', orderAreaId='0'), salesCny=30, costCny=18,
                    profitCny=12) for d in days]))
    if mode == 'profit':
        return dict(actualContract='same-order-actual-profit-v1', currency='CNY', period=period,
                    sources=dict(orders=dict(status='complete')), denominator=dict(profitCny=12,
                    coveredOrders=1, completedOrders=1), trend=[dict(key=d, profitCny=12) for d in days])
    if mode in ('coupon', 'code'):
        return dict(period=period, summary=dict(orders=1), breakdowns=dict(country=[], payment=[],
                    status=[]), orders=[dict(orderNo='TEST-1234567890')], page=1, pages=1, total=1)
    raise AssertionError(mode)


class WeeklyCLI(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name) / 'pack'
        self.calls = []
        self.response = lambda q: (200, fixture(q))
        # Monday in Beijing, while UTC is still Sunday. CI can run on any date.
        class Monday(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026,12,13,20,tzinfo=timezone.utc).astimezone(tz)
        for target in (weekly, weekly.review):
            clock = patch.object(target, 'datetime', Monday)
            clock.start()
            self.addCleanup(clock.stop)

    def ssh(self, argv, **kwargs):
        self.assertIn('fs-187', argv)
        command = shlex.split(argv[-1])
        if command[0] == 'cat':
            return subprocess.CompletedProcess(argv, 0, b'{"PS":"off","XBOX":"off","PC":"off"}', b'')
        self.assertEqual(command[0], 'curl')
        self.assertIn('X-Auth-User: wulv', command)
        url = urlsplit(command[-1])
        self.assertEqual((url.hostname, url.port), ('127.0.0.1', 8931))
        query = dict(parse_qsl(url.query))
        self.calls.append(query)
        code, value = self.response(query)
        raw = json.dumps(value).encode() + f'\n{code}'.encode()
        return subprocess.CompletedProcess(argv, 0, raw, b'')

    def run_cli(self, *extra, start='2026-12-01'):
        with patch('subprocess.run', side_effect=self.ssh):
            return weekly.main(['--week-start', start, '--out', str(self.out), *extra])

    def read(self, name):
        return json.loads((self.out / name).read_text(encoding='utf-8'))

    def test_explicit_window_keeps_original_required_sources_and_hashes(self):
        self.assertEqual(self.run_cli(), 0)
        manifest = self.read('manifest.json')
        self.assertEqual(manifest['week'], dict(start='2026-12-01', end='2026-12-07'))
        self.assertEqual(manifest['status'], 'complete_with_gaps')
        expected = {'review_week', 'review_previous', 'same_order_week', 'same_order_previous',
                    'admin_week', 'admin_previous', 'admin_us_week', 'admin_us_previous',
                    'profit_week', 'shipping_week', 'shipping_mtd'}
        self.assertEqual({k for k,v in manifest['sources'].items() if v['required']}, expected)
        raw = self.read('pack.json')
        for key in expected:
            source = manifest['sources'][key]
            self.assertEqual(source['http_status'], 200)
            encoded = json.dumps(raw[key], ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode()
            self.assertEqual(source['sha256'], hashlib.sha256(encoded).hexdigest())
        self.assertEqual(raw['admin_us_week']['profile']['supplement']['filters']['country_code'], 'US')
        self.assertFalse((self.out / 'pack-redacted.json').exists())

    def test_200_missing_required_metrics_and_dates_is_partial_with_raw_evidence(self):
        def missing(q):
            body = fixture(q)
            if q['mode'] == 'profit-history':
                body['history']['daily'].pop(2)
            if q.get('country_code') == 'US':
                body['profile']['supplement']['metrics']['paymentSuccessRatePct']['value'] = None
            return 200, body
        self.response = missing
        self.assertNotEqual(self.run_cli(), 0)
        manifest = self.read('manifest.json')
        self.assertEqual(manifest['status'], 'partial')
        self.assertIsNone(self.read('pack.json')['admin_us_week']['profile']['supplement']['metrics']['paymentSuccessRatePct']['value'])
        gaps = (self.out/'gaps.md').read_text(encoding='utf-8')
        for item in ('shipping_week', '2026-12-03', 'admin_us_week', 'paymentSuccessRatePct'):
            self.assertIn(item, gaps)

    def test_resume_reuses_only_verified_success_in_the_original_window(self):
        def fail_us(q):
            if q.get('country_code') == 'US':
                return 503, {}
            return 200, fixture(q)
        self.response = fail_us
        self.assertNotEqual(self.run_cli(), 0)
        self.assertNotIn('admin_us_week', self.read('pack.json'))
        first = self.read('manifest.json')['sources']['admin_week']
        self.calls.clear()
        self.response = lambda q: (200, fixture(q))
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(all(q['country_code'] == 'US' for q in self.calls))
        self.assertEqual(first, self.read('manifest.json')['sources']['admin_week'])
        raw = self.read('pack.json')
        raw['profit_week']['denominator']['profitCny'] = -10
        (self.out/'pack.json').write_text(json.dumps(raw), encoding='utf-8')
        self.calls.clear()
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual([q['mode'] for q in self.calls], ['profit'])
        before = (self.out/'manifest.json').read_bytes()
        self.calls.clear()
        self.assertNotEqual(self.run_cli(start='2026-11-30'), 0)
        self.assertFalse(self.calls)
        self.assertEqual((self.out/'manifest.json').read_bytes(), before)

    def test_redacted_keeps_aggregates_drops_identities_and_scans_before_publish(self):
        def private(q):
            body = fixture(q)
            if q['mode'] == 'summary':
                admin = body['profile']['supplement']
                admin['dimensions']['payments'][0].update(uid='u-AB', email='fixture@example.invalid',
                    orderNo='TEST-1234567890', ip='2001:db8::1', qq='Q-12', customer_id='c22')
                admin['dimensions']['buyers'] = [dict(name='private buyer', value=12)]
            return 200, body
        self.response = private
        self.assertEqual(self.run_cli('--redacted'), 0)
        text = (self.out/'pack-redacted.json').read_text(encoding='utf-8')
        for private_value in ('u-AB', 'fixture@', 'TEST-1234567890', '2001:db8', 'Q-12', 'private buyer', 'c22'):
            self.assertNotIn(private_value, text)
        for value in ('PayPal','profitCny','newCustomers','customerLifecycle','paymentSuccessRatePct','2026-12-07'):
            self.assertIn(value, text)
        def contaminated(q):
            _, body = private(q)
            if q['mode'] == 'summary':
                body['profile']['supplement']['dimensions']['payments'][0]['name'] = 'FIFA123456789012'
            return 200, body
        self.response = contaminated
        raw = self.read('pack.json')
        del raw['admin_week']
        (self.out/'pack.json').write_text(json.dumps(raw), encoding='utf-8')
        self.assertNotEqual(self.run_cli('--redacted'), 0)
        self.assertFalse((self.out/'pack-redacted.json').exists())
        self.assertIn('扫描', (self.out/'gaps.md').read_text(encoding='utf-8'))

    def test_ssh_outage_is_partial_without_fabricated_data(self):
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 255, b'', b'private stderr')) as ssh:
            self.assertNotEqual(weekly.main(['--week-start','2026-12-01','--out',str(self.out)]), 0)
        self.assertGreaterEqual(ssh.call_count, 2)
        self.assertEqual(self.read('pack.json'), {})
        self.assertEqual(self.read('manifest.json')['status'], 'partial')
        gaps = (self.out/'gaps.md').read_text(encoding='utf-8')
        self.assertIn('SSH', gaps)
        self.assertNotIn('private stderr', gaps)

    def test_authorization_failure_stops_immediately_without_retry(self):
        for code in (401,403):
            with self.subTest(code=code):
                self.calls.clear()
                self.response = lambda q: (code, {})
                self.assertNotEqual(self.run_cli(), 0)
                self.assertEqual(len(self.calls), 1)
                entry = self.read('manifest.json')['sources']['review_week']
                self.assertEqual(entry['http_status'], code)
                self.assertIn('授权失败', entry['coverage'])

    def test_pending_polls_identical_request_every_minute_with_deadline(self):
        clock = [0]
        seen = []
        def wait(seconds):
            clock[0] += seconds
        def pending(q):
            if q['mode'] == 'profit':
                seen.append((q.copy(), clock[0]))
                return 202, {}
            return 200, fixture(q)
        self.response = pending
        with patch('time.monotonic', side_effect=lambda: clock[0]), patch('time.sleep', side_effect=wait):
            self.assertNotEqual(self.run_cli(), 0)
        self.assertEqual([stamp for _,stamp in seen], list(range(0,1201,60)))
        self.assertTrue(all(q == seen[0][0] for q,_ in seen))
        self.assertIn('20 分钟', self.read('manifest.json')['sources']['profit_week']['coverage'])

    def test_default_beijing_week_and_separate_v3_month_to_date(self):
        with patch('subprocess.run', side_effect=self.ssh):
            self.assertEqual(weekly.main(['--out',str(self.out)]), 0)
        self.assertEqual(self.read('manifest.json')['week'], dict(start='2026-12-07', end='2026-12-13'))
        self.out = self.out.parent / 'v3'
        self.assertEqual(self.run_cli(start='2026-11-30'), 0)
        entries = self.read('manifest.json')['sources']
        self.assertEqual(entries['review_week']['window'], dict(start='2026-11-30',end='2026-12-06'))
        self.assertEqual(entries['shipping_mtd']['window'], dict(start='2026-12-01',end='2026-12-06'))

    def test_business_scope_wrong_currency_and_unavailable_delivery_are_required_gaps(self):
        def wrong(q):
            body = fixture(q)
            if q['mode'] == 'profit-history':
                body['history']['daily'][0]['currency'] = 'USD'
            if q['mode'] == 'fc-project-review' and 'view' not in q:
                body['packets'][0]['ordersData']['delivery']['status'] = 'unavailable'
            return 200, body
        self.response = wrong
        self.assertNotEqual(self.run_cli(), 0)
        sources = self.read('manifest.json')['sources']
        self.assertEqual(sources['shipping_mtd']['status'], 'gap')
        self.assertIn('delivery', sources['review_week']['coverage'])

    def test_202_then_transient_http_error_then_success_keeps_same_query(self):
        replies = [202, 503, 200]
        queries = []
        def transient(q):
            if q['mode'] == 'profit':
                code = replies.pop(0)
                queries.append(q)
                return code, fixture(q) if code == 200 else {}
            return 200, fixture(q)
        self.response = transient
        with patch('time.sleep'), patch('time.monotonic', return_value=0):
            self.assertEqual(self.run_cli(), 0)
        self.assertEqual(queries, [queries[0]] * 3)
        self.assertEqual(self.read('manifest.json')['sources']['profit_week']['http_status'], 200)

    def test_invalid_200_json_persists_status_and_retries_once(self):
        def invalid(argv, **kwargs):
            value = self.ssh(argv, **kwargs)
            if 'mode=profit&' in argv[-1] or 'mode=profit\'' in argv[-1]:
                return subprocess.CompletedProcess(argv, 0, b'not-json\n200', b'')
            return value
        with patch('subprocess.run', side_effect=invalid):
            self.assertNotEqual(weekly.main(['--week-start','2026-12-01','--out',str(self.out)]),0)
        self.assertEqual(sum(q['mode']=='profit' for q in self.calls), 2)
        self.assertEqual(self.read('manifest.json')['sources']['profit_week']['http_status'], 200)


if __name__ == '__main__':
    unittest.main()
