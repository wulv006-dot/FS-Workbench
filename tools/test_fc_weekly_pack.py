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
            counts = dict(grossCny=12, coveredSalesCny=30, actualCostCny=18, orders=1, pendingOrders=0,
                          coveredOrders=1, completedOrders=1, missingSalesOrders=0, missingCostOrders=0)
            return dict(profile='FC27', scope='all', period=period, status='complete',
                        totals=counts, revision='fixture-same',
                        coverage=dict(adminComplete=True, missingDays=[]),
                        daily=[dict(date=d, **counts) for d in days])
        return dict(revision='fixture-review', packets=[dict(game='FC27', scope='all', **period,
                    kpi=dict(salesUsd=18, orders=1, payingCustomers=1, newCustomers=0, profitCny=12),
                    daily=[dict(date=d, salesUsd=18, orders=1, profitCny=12) for d in days],
                    adminDimensions=dict(countries=[dict(name='US')], payments=[dict(name='PayPal')]),
                    ordersData=dict(products=[dict(name='Coins')], customerLifecycle=[dict(lifecycle='new', customers=1)],
                    coverage={k:dict(status='complete', coveredOrders=1, totalOrders=1)
                              for k in ('totals','categories','products','customerLifecycle')},
                    delivery=dict(start=str(start), end=str(end), status='partial')),
                    prices=dict(start=str(start), end=str(end), tiers=[dict(platform='PS',medianUsd=18)]), coverage=[])])
    if mode == 'summary':
        bounds = [f'{start} 00:00', f'{end + timedelta(days=1)} 00:00']
        country = query.get('country_code', '')
        metrics = {k: dict(status='available', value=v) for k, v in dict(
            revenueUsd=18*len(days), orders=len(days), refundAmountUsd=0, refundOrders=0,
            paymentSuccessRatePct=95, fulfillmentRatePct=90, payingCustomers=1,
            newCustomers=0).items()}
        admin = dict(status='available', normalisedScope='all-websites', filters=dict(
            game='1327', site='', country_code=country, pay_status=1, date=bounds),
            effective_scope=dict(game='1327', site='all', country_code=country or 'all',
                                 period=dict(zip(('start', 'end'), bounds))),
            metrics=metrics, dimensions=dict(payments=[dict(name='PayPal', orders=1)]),
            labelsVerified=True, rows=[dict(date=d+' 00:00', amount=18, orders=1) for d in days])
        return dict(profile=dict(key='FC27', supplement=admin))
    if mode == 'profit-history':
        return dict(history=dict(daily=[dict(date=d, currency='CNY', profileKey='FC27', status='available',
                    sourceContract='order-shipping-v1', scope=dict(sites='all-websites',
                    orderGameId='1322', orderProductType='-1', orderStatus='-1', orderAreaId='0'), salesCny=30, costCny=18,
                    profitCny=12) for d in days]))
    if mode == 'profit':
        counts = dict(profitCny=12, saleCny=30, costCny=18, orders=1, pendingOrders=0, coveredOrders=1,
                      completedOrders=1, missingCostOrders=0, missingRevenueOrders=0, coverageStatus='complete')
        return dict(actualContract='same-order-actual-profit-v1', currency='CNY', period=period, status='available',
                    sources=dict(orders=dict(status='complete'), cost=dict(status='partial')),
                    completeDayOnly=True, revenueBasis='admin_order_cny', denominator=counts,
                    trend=[dict(key=d, **counts) for d in days])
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

    def test_first_resume_keeps_reverified_profit_on_ssh_255(self):
        self.assertEqual(self.run_cli('--redacted'), 0)
        manifest = self.read('manifest.json')
        old = manifest['sources']['profit_week']
        old.update(status='gap', coverage='同单已核子集，旧判定', read_at='2026-12-08T10:00:00+08:00')
        (self.out/'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        original = self.read('pack.json')['profit_week']
        share = self.read('pack-redacted.json')['profit_week']['data']
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 255, b'', b'')) as ssh:
            self.assertEqual(weekly.main(['--week-start','2026-12-01','--out',str(self.out)]), 0)
        self.assertEqual(ssh.call_count, 2)
        entry = self.read('manifest.json')['sources']['profit_week']
        self.assertEqual((entry['sha256'], entry['read_at'], entry['coverage'], entry['status']),
                         (old['sha256'], old['read_at'], old['window'], 'ok'))
        self.assertIn('255', entry['last_attempt']['error'])
        self.assertEqual(self.read('pack.json')['profit_week'], original)
        self.assertEqual(self.read('pack-redacted.json')['profit_week']['data'], share)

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
        self.assertEqual([stamp for _,stamp in seen], list(range(0,1200,60)))
        self.assertEqual(clock[0], 1200)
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

    def test_review_requires_both_customer_table_and_coverage_receipts(self):
        def incomplete(q):
            body = fixture(q)
            if 'packets' in body:
                orders = body['packets'][0]['ordersData']
                if q['start'] == '2026-12-01':
                    del orders['customerLifecycle']
                else:
                    del orders['coverage']['customerLifecycle']
            return 200, body
        self.response = incomplete
        self.assertEqual(self.run_cli(), 1)
        entries = self.read('manifest.json')['sources']
        self.assertIn('customerLifecycle', entries['review_week']['coverage'])
        self.assertIn('coverage.customerLifecycle', entries['review_previous']['coverage'])

    def test_classified_orders_with_unknown_customer_count_keep_sales_and_report_gap(self):
        def no_buyer(q):
            body = fixture(q)
            if 'packets' in body:
                orders = body['packets'][0]['ordersData']
                orders['customerLifecycle'] = [dict(lifecycle='new', orders=1, salesUsd=18, customers=None)]
                orders['coverage']['customerLifecycle']['buyerKnownOrders'] = 0
            return 200, body
        self.response = no_buyer
        self.assertEqual(self.run_cli('--redacted'), 1)
        share = self.read('pack-redacted.json')
        for key in ('review_week', 'review_previous'):
            self.assertEqual(share[key]['status'], 'gap')
            self.assertIn('customerLifecycle.customers', share[key]['coverage'])
            row, = share[key]['data']['ordersData']['customerLifecycle']
            self.assertEqual((row['orders'], row['salesUsd'], row['customers']), (1, 18, None))
        def empty(q):
            body = fixture(q)
            packet, = body['packets']
            packet['kpi'].update(orders=0, salesUsd=0, payingCustomers=0, profitCny=0)
            for row in packet['daily']:
                row.update(orders=0, salesUsd=0, profitCny=0)
            packet['ordersData'].update(customerLifecycle=[], products=[])
            for item in packet['ordersData']['coverage'].values():
                item.update(totalOrders=0, coveredOrders=0)
            return 200, body
        self.response = empty
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.read('pack-redacted.json')['review_week']['data']['ordersData']['customerLifecycle'], [])

    def test_admin_keeps_period_metrics_but_lists_unverified_days_in_all_four_windows(self):
        def incomplete(q):
            body = fixture(q)
            if q['mode'] == 'summary':
                admin = body['profile']['supplement']
                if q.get('country_code'):
                    admin.update(labelsVerified=False, rows=[])
                else:
                    admin['rows'].pop(2)
            return 200, body
        self.response = incomplete
        self.assertEqual(self.run_cli('--redacted'), 1)
        entries = self.read('manifest.json')['sources']
        for key, missing in [('week','2026-12-03'), ('previous','2026-11-26')]:
            self.assertIn(missing, entries['admin_'+key]['coverage'])
            self.assertIn('labelsVerified', entries['admin_us_'+key]['coverage'])
            self.assertIn(missing, entries['admin_us_'+key]['coverage'])
            admin = self.read('pack-redacted.json')['admin_us_'+key]
            self.assertEqual(admin['status'], 'gap')
            self.assertEqual(admin['data']['metrics']['orders'], 7)

    def test_daily_profit_and_weekly_view_use_their_own_denominators(self):
        def pending(q):
            body = fixture(q)
            if q.get('view'):
                body.update(status='partial', revisions=dict(channelCost=dict(status='partial')))
                for row in [body['totals'], *body['daily']]:
                    row.update(orders=3, pendingOrders=2)
                body['totals'].update(coveredOrders=7, completedOrders=7, pendingOrders=14, orders=21,
                                      coveredSalesCny=210, actualCostCny=126, grossCny=84)
            if q['mode'] == 'profit':
                for row in body['trend']:
                    row.update(orders=2, pendingOrders=1, coverageStatus='partial')
                # A genuinely empty paid day has explicit zero amounts.
                body['trend'][0].update(orders=0, pendingOrders=0, completedOrders=0, coveredOrders=0,
                                        profitCny=0, costCny=0, saleCny=0, coverageStatus='complete')
                body['denominator'].update(orders=12, pendingOrders=6, completedOrders=6, coveredOrders=6,
                                           saleCny=180, costCny=108, profitCny=72, coverageStatus='partial')
            return 200, body
        self.response = pending
        self.assertEqual(self.run_cli('--redacted'), 1)
        entries = self.read('manifest.json')['sources']
        for key in ('same_order_week', 'same_order_previous'):
            gap = entries[key]['coverage']
            self.assertEqual(entries[key]['status'], 'gap')
            for detail in ('日期行 7/7', '已完成成本覆盖 7/7', '待完成 14', '视图 partial', '成本源 partial'):
                self.assertIn(detail, gap)
            self.assertNotIn('缺少有效日', gap)
        self.assertEqual(entries['profit_week']['status'], 'ok')
        gaps = (self.out/'gaps.md').read_text(encoding='utf-8')
        for detail in ('已完成成本覆盖 6/6', '待完成 6', '成本源 partial', '日期行 7/7'):
            self.assertIn(detail, gaps)

    def test_missing_date_missing_cost_and_unexplained_status_have_distinct_receipts(self):
        def sparse(q):
            body = fixture(q)
            if q.get('view') or q['mode'] == 'profit':
                same = bool(q.get('view'))
                rows = body['daily' if same else 'trend']
                rows.pop(1)
                rows[1]['actualCostCny' if same else 'costCny'] = None
                if same:
                    body['coverage']['missingCompletedStatusDays'] = [rows[2]['date']]
                else:
                    rows[2]['coverageStatus'] = 'partial'
            return 200, body
        self.response = sparse
        self.assertEqual(self.run_cli('--redacted'), 1)
        entries = self.read('manifest.json')['sources']
        for key in ('same_order_week','profit_week'):
            gap = entries[key]['coverage']
            for text in ('日期行 6/7', '缺日期行 2026-12-02', '金额缺失（有日行）2026-12-03'):
                self.assertIn(text, gap)
            self.assertNotIn('缺日期行 2026-12-03', gap)
        self.assertIn('完成状态缺回执 2026-12-04', entries['same_order_week']['coverage'])
        self.assertIn('覆盖状态未核（有日行）2026-12-04', entries['profit_week']['coverage'])

    def test_product_eligible_denominator_and_archived_delivery_gap(self):
        def archive(q):
            body = fixture(q)
            if 'packets' in body:
                packet, = body['packets']
                orders = packet['ordersData']
                current = q['start'] == '2026-12-01'
                orders['coverage']['products'].update(status='unavailable' if current else 'partial',
                                                      coveredOrders=0 if current else 2, totalOrders=4)
                if current:
                    orders['products'] = []
                else:
                    orders['delivery'] = dict(status='unavailable', rows=[],
                                              reason='完成发货时点和完整问题事件资料不在已读订单快照。')
                    packet['coverage'] = ['Order 交付事件抽样本次未取得，无法核验全程时长']
            return 200, body
        self.response = archive
        self.assertEqual(self.run_cli('--redacted'), 1)
        entries = self.read('manifest.json')['sources']
        for key, count in [('review_week','0/4'), ('review_previous','2/4')]:
            gap = entries[key]['coverage']
            for detail in (count, '球员卡／SBC', '单 PID', '商品实收'):
                self.assertIn(detail, gap)
        previous = entries['review_previous']['coverage']
        for detail in ('ordersData.delivery', '上游归档', '抽样未取得', '无样本行', '全程时长'):
            self.assertIn(detail, previous)
        self.assertNotIn('delivery', entries['review_week']['coverage'])

    def test_pending_only_profit_requires_matching_daily_amounts(self):
        def mismatch(q):
            body = fixture(q)
            if q['mode'] == 'profit':
                for row in body['trend']:
                    row.update(orders=2, pendingOrders=1, coverageStatus='partial')
                body['denominator'].update(orders=14, pendingOrders=7, completedOrders=7, coveredOrders=7,
                                           saleCny=212, costCny=126, profitCny=86, coverageStatus='partial')
            return 200, body
        self.response = mismatch
        self.assertEqual(self.run_cli(), 1)
        self.assertIn('逐日金额与区间不符', self.read('manifest.json')['sources']['profit_week']['coverage'])

    def test_no_eligible_products_and_available_delivery_sample_are_labelled(self):
        def empty_products(q):
            body = fixture(q)
            if 'packets' in body:
                orders = body['packets'][0]['ordersData']
                orders['products'] = []
                orders['coverage']['products'].update(status='unavailable', coveredOrders=0, totalOrders=0)
                orders['delivery']['coverage'] = dict(retained=3, timed=2)
            return 200, body
        self.response = empty_products
        self.assertEqual(self.run_cli(), 0)
        gaps = (self.out/'gaps.md').read_text(encoding='utf-8')
        previous = next(line for line in gaps.splitlines() if 'review_previous' in line)
        for detail in ('2026-11-24 至 2026-11-30', '适用球员卡／SBC 订单 0', '可计时 2/3', '样本'):
            self.assertIn(detail, previous)

    def test_unknown_category_prevents_zero_eligible_products_claim(self):
        def unknown(q):
            body = fixture(q)
            if 'packets' in body:
                orders = body['packets'][0]['ordersData']
                orders['products'] = []
                orders['coverage']['products'].update(status='unavailable', coveredOrders=0, totalOrders=0)
                orders['coverage']['categories'].update(status='unavailable', coveredOrders=0, totalOrders=1)
            return 200, body
        self.response = unknown
        self.assertEqual(self.run_cli(), 1)
        entries = self.read('manifest.json')['sources']
        for key in ('review_week','review_previous'):
            self.assertIn('已识别适用 0 单，尚有 1 单类别未知（类别已核 0/1）', entries[key]['coverage'])
        self.assertNotIn('本期适用球员卡／SBC 订单 0', (self.out/'gaps.md').read_text(encoding='utf-8'))

    def test_weekly_view_does_not_drop_pending_orders_in_a_daily_row(self):
        def inconsistent(q):
            body = fixture(q)
            if q.get('view'):
                body['daily'][0].update(pendingOrders=1, orders=2)
            return 200, body
        self.response = inconsistent
        self.assertEqual(self.run_cli(), 1)
        self.assertIn('逐日待完成数与区间不符', self.read('manifest.json')['sources']['same_order_week']['coverage'])

    def test_partial_costs_keep_covered_denominator_and_only_retry_three_sources(self):
        def incomplete(q):
            body = fixture(q)
            if q.get('view') or q['mode'] == 'profit':
                is_same = bool(q.get('view'))
                body['status'] = 'partial'
                row = body['daily' if is_same else 'trend'][2]
                totals = body['totals' if is_same else 'denominator']
                for bucket in (row,totals):
                    bucket.update(missingCostOrders=1, completedOrders=2, coveredOrders=1)
                if is_same:
                    row['grossCny'] = None
                else:
                    row['coverageStatus'] = 'partial'
            return 200, body
        self.response = incomplete
        self.assertEqual(self.run_cli('--redacted'), 1)
        share = self.read('pack-redacted.json')
        for key, day in [('same_order_week','2026-12-03'),('same_order_previous','2026-11-26'),('profit_week','2026-12-03')]:
            self.assertIn(day, share[key]['coverage'])
            totals = share[key]['data']['denominator' if key == 'profit_week' else 'totals']
            self.assertEqual((totals['coveredOrders'], totals['completedOrders'], totals['missingCostOrders']), (1,2,1))
            self.assertEqual(totals['profitCny' if key == 'profit_week' else 'grossCny'], 12)
        # A pack created by the older CLI may even say "ok" with the correct SHA.
        path = self.out/'manifest.json'
        manifest = self.read('manifest.json')
        manifest['sources']['profit_week']['status'] = 'ok'
        for key in ('same_order_week', 'same_order_previous', 'profit_week'):
            manifest['sources'][key]['read_at'] = '2026-12-08T09:00:00+08:00'
        path.write_text(json.dumps(manifest), encoding='utf-8')
        self.calls.clear()
        self.response = lambda q: (503, {})
        self.assertEqual(self.run_cli(), 1)
        retained = self.read('pack.json')['profit_week']['denominator']
        self.assertEqual((retained['profitCny'],retained['coveredOrders']), (12,1))
        self.assertIn('503', self.read('manifest.json')['sources']['profit_week']['coverage'])
        def unavailable(q):
            body = fixture(q)
            body['status'] = 'unavailable'
            is_same = bool(q.get('view'))
            totals = body['totals' if is_same else 'denominator']
            totals.update(coveredOrders=0, completedOrders=0)
            totals['grossCny' if is_same else 'profitCny'] = None
            return 200, body
        self.response = unavailable
        self.assertEqual(self.run_cli(), 1)
        entries = self.read('manifest.json')['sources']
        share = self.read('pack-redacted.json')
        for key in ('same_order_week', 'same_order_previous', 'profit_week'):
            entry = entries[key]
            self.assertEqual(entry['sha256'], manifest['sources'][key]['sha256'])
            self.assertEqual(entry['read_at'], manifest['sources'][key]['read_at'])
            self.assertEqual(entry['last_attempt']['http_status'], 200)
            self.assertIn('unavailable', entry['last_attempt']['error'])
            self.assertNotEqual(entry['last_attempt']['read_at'], entry['read_at'])
            totals = share[key]['data']['denominator' if key == 'profit_week' else 'totals']
            self.assertEqual(totals['profitCny' if key == 'profit_week' else 'grossCny'], 12)
            self.assertEqual((totals['coveredOrders'], totals['completedOrders']), (1, 2))
        self.calls.clear()
        self.response = lambda q: (200, fixture(q))
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual([q.get('view') or q['mode'] for q in self.calls], ['same-order','same-order','profit'])

    def test_redaction_uses_the_dimension_contract_of_each_table(self):
        def extra_labels(q):
            body = fixture(q)
            if 'packets' in body:
                body['packets'][0]['daily'][0]['name'] = 'Synthetic Buyer Alias'
            if q['mode'] == 'summary':
                body['profile']['supplement']['dimensions']['payments'][0]['code'] = 'SYNTH-ROW-REF'
            return 200, body
        self.response = extra_labels
        self.assertEqual(self.run_cli('--redacted'), 0)
        private = self.read('pack.json')
        self.assertEqual(private['review_week']['packets'][0]['daily'][0]['name'], 'Synthetic Buyer Alias')
        share = self.read('pack-redacted.json')
        self.assertNotIn('name', share['review_week']['data']['daily'][0])
        self.assertEqual(share['admin_week']['data']['dimensions']['payments'][0], dict(name='PayPal',orders=1))

    def test_corruption_revokes_share_records_recovery_and_protects_valid_foreign_window(self):
        root = self.out.parent
        for damaged in ('pack.json','manifest.json'):
            self.out = root/damaged.split('.')[0]
            self.assertEqual(self.run_cli('--redacted'), 0)
            files = ('manifest.json','pack.json','pack-redacted.json','gaps.md')
            before = {name:(self.out/name).read_bytes() for name in files}
            self.assertEqual(self.run_cli(start='2026-11-30'), 2)
            self.assertTrue(all((self.out/name).read_bytes() == data for name,data in before.items()))
            (self.out/damaged).write_text('{', encoding='utf-8')
            self.calls.clear()
            self.assertEqual(self.run_cli('--redacted'), 2)
            self.assertFalse(self.calls)
            self.assertFalse((self.out/'pack-redacted.json').exists())
            manifest = self.read('manifest.json')
            self.assertEqual(manifest['status'], 'partial')
            self.assertNotEqual(manifest['redaction'], 'scanned')
            self.assertIn(damaged, (self.out/'gaps.md').read_text(encoding='utf-8'))
            if damaged == 'manifest.json':
                self.assertIsNone(manifest['week'])
                self.assertEqual((self.out/'pack.json').read_bytes(),before['pack.json'])
                (self.out/'manifest.json').write_bytes(before['manifest.json'])
            self.assertEqual(self.run_cli('--redacted'), 0)
            self.assertTrue((self.out/'pack-redacted.json').is_file())

    def test_same_window_missing_schema_and_overflow_revoke_share_then_recover(self):
        root = self.out.parent
        for damaged in ('manifest.json', 'pack.json'):
            with self.subTest(damaged=damaged):
                self.out = root / damaged.split('.')[0]
                self.assertEqual(self.run_cli('--redacted'), 0)
                data = self.read(damaged)
                if damaged == 'manifest.json':
                    del data['schema']
                    content = json.dumps(data)
                else:
                    data['profit_week']['denominator']['profitCny'] = 'overflow'
                    content = json.dumps(data).replace('"overflow"', '1e999')
                (self.out/damaged).write_text(content, encoding='utf-8')
                self.calls.clear()
                self.assertEqual(self.run_cli(), 2)
                self.assertFalse(self.calls)
                manifest = self.read('manifest.json')
                self.assertEqual((manifest['status'], manifest['redaction']), ('partial', 'pending'))
                self.assertFalse((self.out/'pack-redacted.json').exists())
                self.assertEqual(manifest['recovery'], damaged)
                self.assertIn('原目录重跑', (self.out/'gaps.md').read_text(encoding='utf-8'))
                self.assertEqual(self.run_cli(), 0)
                self.assertTrue(self.calls)
                self.assertEqual(self.read('manifest.json')['redaction'], 'scanned')
                self.assertTrue((self.out/'pack-redacted.json').is_file())

    def test_late_200_after_202_deadline_is_rejected_and_io_timeouts_are_capped(self):
        clock, limits = [0], []
        def wait(seconds):
            clock[0] += seconds
            if clock[0] == 1140:  # The process resumes late, with one second left.
                clock[0] = 1199
        def slow(q):
            if q['mode'] == 'profit':
                if clock[0] < 1199:
                    return 202, {}
                clock[0] += 120  # The boundary returns despite its supplied timeout.
            return 200, fixture(q)
        def transport(argv, **kwargs):
            command = shlex.split(argv[-1])
            if clock[0] == 1199:
                self.assertIn('ConnectTimeout=1', argv)
                limits.append((float(command[command.index('-m')+1]), kwargs['timeout']))
            return self.ssh(argv, **kwargs)
        self.response = slow
        with patch('time.monotonic', side_effect=lambda: clock[0]), patch('time.sleep', side_effect=wait), patch('subprocess.run',side_effect=transport):
            self.assertEqual(weekly.main(['--week-start','2026-12-01','--out',str(self.out)]),1)
        self.assertEqual(clock[0],1319)
        self.assertEqual(limits, [(1,1)])
        entry = self.read('manifest.json')['sources']['profit_week']
        self.assertEqual(entry['http_status'], 200)
        self.assertIn('20 分钟', entry['coverage'])
        self.assertNotIn('profit_week', self.read('pack.json'))


if __name__ == '__main__':
    unittest.main()
