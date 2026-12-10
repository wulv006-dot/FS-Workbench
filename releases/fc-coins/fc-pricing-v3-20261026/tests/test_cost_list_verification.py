"""Offline Order HTML coverage of the V6 cost collector."""
import json
import os
import re
import runpy
import unittest
from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
from http.client import BadStatusLine
from io import BytesIO, StringIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from test_ps_six_cost import SOURCE, load
from order_http import OrderHTTP


FIXTURES = SOURCE.parents[3] / 'order_global_session_20261021' / 'fixtures'
LIST_HTML = (FIXTURES / 'real_delivery_v6.html').read_text(encoding='utf-8')
DETAIL_HTML = (FIXTURES / 'real_order_detail.html').read_text(encoding='utf-8')
LIST_HEADER, LIST_BODY = LIST_HTML.split('<tbody>', 1)
LIST_ROW = LIST_BODY.split('</tr>', 1)[0] + '</tr>'
SHANGHAI = timezone(timedelta(hours=8))
PLATFORMS = ('PS', 'XBOX', 'PC')


class CostListVerification(unittest.TestCase):
    def setUp(self):
        self.collector = load('cost_list_collector', SOURCE / 'collect_p2pah_cost.py')
        self.trade = datetime.now(SHANGHAI).replace(microsecond=0) - timedelta(minutes=5)
        self.rows = [dict(id=str(800000 + i), order=str(900000 + i), platform=platform,
                          price='.4', total='44.80', trade=self.trade - timedelta(seconds=i))
                     for i, platform in enumerate(PLATFORMS * 6)]
        self.detail_reads = []
        self.page_reads = []

    def fetch(self, path, timeout):
        route = urlsplit(path)
        if '/admin_order/' in route.path:
            order = route.path.rsplit('/', 1)[1].removesuffix('.html')
            self.detail_reads.append(order)
            shipments = {r['id']: dict(id=r['id'], qq=r.get('detail_qq', 'external'), pid='700018', qty='111', give='1',
                                       delivery_price=r['price'], delivery_amount=r['total'])
                         for r in self.rows if r['order'] == order}
            html = re.sub(r'(var orderDeliveryData = )[^;]+', lambda m: m[1] + json.dumps(shipments), DETAIL_HTML)
        else:
            query = parse_qs(route.query)
            page = int(query['page'][0])
            self.page_reads.append(page)
            start, end = (query[k][0] for k in ('start', 'end'))
            html = LIST_HEADER.replace('2026-10-28 10:22', start[:16]).replace('2026-10-28 13:22', end[:16])
            eligible = [r for r in self.rows if start <= r['trade'].strftime('%Y-%m-%d %H:%M:%S') <= end]
            visible = eligible[(page - 1) * 9:page * 9]
            for r in visible:
                html_row = (LIST_ROW.replace('700000', r['id']).replace('700001', r['order'])
                            .replace('<span>fixture</span>', '<span>供货 (' + r.get('list_qq', 'external') + ')</span>', 1)
                            .replace('▶PS', '▶' + r['platform']).replace('1.111111', r['price'])
                            .replace(' 111</span>', ' ' + r.get('quantity', '111') + '</span>')
                            .replace(' 1</span>', ' ' + r.get('gift', '1') + '</span>')
                            .replace('<span>11.11</span>', '<span>' + r['total'] + '</span>')
                            .replace('26-10-28 11:23:18', r['trade'].strftime('%y-%m-%d %H:%M:%S')))
                html += html_row
            html += '</tbody></table>'
            if visible:
                active = f'<li class="active disabled"><span>{page}</span></li>' if len(eligible) > 9 else ''
                html += f'<ul class="pagination">{active}</ul>'
            html += '</body></html>'
        return path, html.encode('utf-8')

    def offline_reader(self, fetch=None):
        init = OrderHTTP.__init__
        return patch.object(OrderHTTP, '__init__', lambda reader, **kw: init(reader, fetch or self.fetch, **kw))

    def run_round(self, references=None):
        with self.offline_reader():
            result = self.collector.collect(curve_v6=True, confirmed_costs=references)
        self.assertEqual(result['status'], 'valid')
        self.assertEqual(result['cost_protocol'], 'fc27_curve_v6')
        self.assertEqual([r['platform'] for r in result['costs']], list(PLATFORMS))
        self.assertTrue(all(r['status'] == 'valid' for r in result['costs']))
        for platform in result['costs']:
            self.assertTrue(platform['v6_delivery_samples']['window_complete'])
        return {r['record_id']: r for cost in result['costs'] for r in cost['v6_delivery_samples']['records']}

    def test_v6_list_timeout_rereads_only_the_same_absolute_page(self):
        # Four data pages, with enough qualifying rows for both bands on every platform.
        for i, row in enumerate(self.rows.copy()):
            self.rows.append(dict(row, id=str(810000 + i), order=str(910000 + i),
                                  quantity='1030', gift='30', total='412'))
        args = dict(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'))
        with patch.dict(os.environ, FC_V6_COST_DEADLINE='1000'), \
                patch('order_http.monotonic', return_value=850), \
                self.offline_reader():
            normal = self.collector.collect(**args)
        self.assertEqual(self.page_reads, [1, 2, 3, 4, 5])
        for target in (2, 5):
            for response_already_read in (False, True):
                with self.subTest(target=target, response_already_read=response_already_read):
                    requests = []
                    def fetch(path, timeout):
                        number = int(parse_qs(urlsplit(path).query)['page'][0])
                        requests.append((number, path))
                        if number == target and len(requests) == target:
                            if response_already_read:
                                self.fetch(path, timeout)
                            raise TimeoutError()
                        return self.fetch(path, timeout)

                    with patch.dict(os.environ, FC_V6_COST_DEADLINE='1000'), \
                            patch('order_http.monotonic', return_value=850), \
                            self.offline_reader(fetch):
                        actual = self.collector.collect(**args)
                    self.assertEqual([n for n, _ in requests], list(range(1, target + 1)) + list(range(target, 6)))
                    self.assertEqual(requests[target - 1], requests[target])
                    self.assertEqual([r['v6_delivery_samples']['records'] for r in actual['costs']],
                                     [r['v6_delivery_samples']['records'] for r in normal['costs']])
                    pages = actual['page_observations']
                    self.assertEqual([p['requested_page'] for p in pages], [1, 2, 3, 4, 5])
                    self.assertEqual([p.get('attempts', 1) for p in pages].count(2), 1)
                    self.assertEqual(pages[target - 1]['attempts'], 2)

    def test_retry_checks_the_real_nonempty_body_at_the_requested_url(self):
        raw = (FIXTURES / 'real_delivery_v6_page2.html').read_bytes()
        window = dict(start=datetime(2026, 10, 28, 7, 26, 50, tzinfo=SHANGHAI),
                      end=datetime(2026, 10, 28, 13, 26, 50, tzinfo=SHANGHAI), area='0',
                      list_deadline=850)
        for requested in (3, 2):
            urls = []

            @contextmanager
            def respond(request, deadline):
                urls.append(request.full_url)
                if len(urls) == 1:
                    raise TimeoutError()
                yield SimpleNamespace(headers={}, length=len(raw), read1=BytesIO(raw).read1)

            with patch.object(OrderHTTP, '_shared_transport', return_value=SimpleNamespace(open=respond)), \
                    patch('order_http.monotonic', return_value=800):
                observations = []
                reader = self.collector.V6CostOrderHTTP()
                if requested == 3:
                    with self.assertRaisesRegex(self.collector.CostPageError, 'filter_or_rows_unverified:3') as error:
                        self.collector.read_page(reader, requested, observations, window)
                    self.assertEqual(error.exception.diagnostic['attempts'], 2)
                    self.assertEqual(observations, [])
                else:
                    data = self.collector.read_page(reader, requested, observations, window)
                    self.assertEqual((len(data['rows']), observations[0]['attempts']), (7, 2))
            self.assertEqual(len(urls), 2)
            self.assertEqual(urls[0], urls[1])

    def test_nonempty_single_page_and_missing_current_page(self):
        single = (FIXTURES / 'real_delivery_v6.html').read_bytes()
        page2 = (FIXTURES / 'real_delivery_v6_page2.html').read_bytes()
        for number, raw, valid in ((1, single, True), (2, single, False),
                                   (1, page2, False), (2, page2.replace(b'active disabled', b'disabled'), False)):
            with self.subTest(number=number, valid=valid):
                reader = self.collector.V6CostOrderHTTP(lambda path, timeout: (path, raw))
                if valid:
                    self.assertTrue(reader.delivery_page({'page': number}, timeout=35).rows)
                else:
                    with self.assertRaisesRegex(self.collector.OrderReadError, 'delivery_page_unverified'):
                        reader.delivery_page({'page': number}, timeout=35)

    def test_optional_stale_reread_keeps_only_the_completed_window(self):
        original = {platform: {r['id'] for r in self.rows if r['platform'] == platform} for platform in PLATFORMS}
        for i, row in enumerate(self.rows[:9]):
            self.rows.append(dict(row, id=str(810000 + i), order=str(910000 + i),
                                  trade=row['trade'] - timedelta(hours=4)))
        urls = []

        def fetch(path, timeout):
            query = parse_qs(urlsplit(path).query)
            duration = datetime.fromisoformat(query['end'][0]) - datetime.fromisoformat(query['start'][0])
            if query['page'] == ['3'] and duration == timedelta(hours=6):
                urls.append(path)
                if len(urls) == 1:
                    raise TimeoutError()
                _, old_body = self.fetch(path.replace('page=3', 'page=2'), timeout)
                return path, old_body
            return self.fetch(path, timeout)

        with self.offline_reader(fetch), patch.dict(os.environ, FC_V6_COST_DEADLINE='1000'), \
                patch('order_http.monotonic', return_value=850):
            report = self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'))
        self.assertEqual(len(urls), 2)
        self.assertEqual(urls[0], urls[1])
        for row in report['costs']:
            samples = row['v6_delivery_samples']
            self.assertEqual(row['status'], 'valid')
            self.assertEqual(samples['segment_history_gap'], 'filter_or_rows_unverified:3')
            self.assertEqual({r['record_id'] for r in samples['records']}, original[row['platform']])

    def test_v6_list_retry_spends_remaining_budget_and_preserves_failure(self):
        for remaining, second, expected, calls in (
                (12, TimeoutError(), 'order_page_navigation_timeout:2', 2),
                (0, None, 'order_page_navigation_timeout:2', 1),
                (12, 'stale', 'filter_or_rows_unverified:2', 2),
                (12, 'transport', 'order_page_transport_error:2', 1)):
            with self.subTest(remaining=remaining, second=second):
                clock = [1000 - remaining - 35]
                timeouts = []
                def fetch(path, timeout):
                    if parse_qs(urlsplit(path).query)['page'] == ['2']:
                        timeouts.append(timeout)
                        if second == 'transport':
                            raise ConnectionResetError()
                        if len(timeouts) == 1:
                            clock[0] = 1000 - remaining
                            raise TimeoutError()
                        if second == 'stale':
                            return self.fetch(path.replace('page=2', 'page=1'), timeout)
                        raise second
                    return self.fetch(path, timeout)

                with patch.dict(os.environ, FC_V6_COST_DEADLINE='1000'), \
                        patch('order_http.monotonic', side_effect=lambda: clock[0]), \
                        self.offline_reader(fetch), \
                        self.assertRaises(self.collector.CostPageError) as error:
                    self.collector.collect(curve_v6=True)
                self.assertEqual(str(error.exception), expected)
                self.assertEqual(len(timeouts), calls)
                self.assertAlmostEqual(timeouts[0], 35, delta=.1)
                if calls == 2:
                    self.assertAlmostEqual(timeouts[1], remaining, delta=.1)
                self.assertEqual(error.exception.diagnostic.get('attempts', 1), calls)

    def test_existing_three_hour_pages_attest_zero_price_own_without_more_requests(self):
        self.rows.append(dict(self.rows[0],id='888888',order='999999',price='0',total='0',list_qq='own'))
        args=dict(curve_v6=True,confirmed_costs=dict.fromkeys(PLATFORMS,'.4'),supplier_policy=dict(own_supply_qq=['own']))
        with self.offline_reader(), \
                patch.object(self.collector,'datetime',wraps=datetime) as clock:
            clock.now.side_effect=lambda tz:(self.trade+timedelta(minutes=5)).astimezone(tz)
            report=self.collector.collect(**args)
            requests=(list(self.page_reads),list(self.detail_reads))
            self.page_reads.clear()
            self.detail_reads.clear()
            self.rows[-1]['list_qq']='other'
            external=self.collector.collect(**args)
        self.assertEqual((self.page_reads,self.detail_reads), requests)
        self.assertEqual(report['costs'],external['costs'])
        pages=[p for p in report['page_observations'] if 'weekly_supply_members' in p['observed']]
        self.assertTrue(pages)
        for page in pages:
            window=page['ps_window']
            self.assertEqual(datetime.fromisoformat(window['end'])-datetime.fromisoformat(window['start']),timedelta(hours=3))
            self.assertEqual(len(page['observed']['weekly_supply_members']),page['observed']['deliveryRowCount'])
        members=[r for p in pages for r in p['observed']['weekly_supply_members']]
        zero=next(r for r in members if r['record_id']=='888888')
        self.assertEqual(zero,dict(record_id='888888',platform='PS',trade_at=self.trade.strftime('%y-%m-%d %H:%M:%S'),
                                   supply_kind='own'))
        self.assertEqual(len({m['record_id'] for m in members}),19)
        self.assertNotIn('999999',self.detail_reads)

    def test_own_supply_majority_is_excluded_before_history_and_band_fallback(self):
        from fc_pricing_v3.cost_inputs_v6 import smooth_delivery_cost

        from test_cost_inputs_v6 import AS_OF

        self.trade = AS_OF - timedelta(minutes=5)
        for i, row in enumerate(self.rows.copy()):
            row['trade'] = self.trade - timedelta(hours=5, seconds=i)
            for offset in (100, 200):
                self.rows.append(dict(row, id=str(800000+i+offset), order=str(900000+i+offset),
                                      trade=self.trade - timedelta(hours=4 if offset == 200 else 0), price='.30', total='33.60',
                                      list_qq='own', detail_qq='own'))
        policy = dict(own_supply_qq=['own'], own_supply_supplier_id=5797)
        with self.offline_reader(), \
                patch.object(self.collector, 'datetime', wraps=datetime) as frozen:
            frozen.now.side_effect = lambda tz: AS_OF.astimezone(tz)
            report = self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'),
                                            supplier_policy=policy)
        own_orders = {r['order'] for r in self.rows if r.get('list_qq') == 'own'}
        self.assertFalse(own_orders & set(self.detail_reads))
        for source in report['costs']:
            samples = source['v6_delivery_samples']
            excluded = samples['excluded_supplier_records']
            self.assertEqual(len(excluded), 12)
            self.assertEqual({(r['platform'], r['qq'], r['reason']) for r in excluded},
                             {(source['platform'], 'own', 'own_supply')})
            cost = smooth_delivery_cost(source, source['platform'], AS_OF, '.4')
            self.assertEqual((cost['cny_per_1k'], cost['window']), ('0.4', 'latest_six'))
            self.assertEqual(cost['bands']['large']['basis'], 'combined_fallback')
            self.assertEqual(cost['bands']['large']['cny_per_1k'], '0.4')
            self.assertEqual({r['cny_per_1k'] for r in samples['records']}, {'0.4'})

        from decimal import Decimal
        from fc_pricing_v3 import runtime
        from fc_pricing_v3.average_discount_v6 import average_discount
        from test_curve_strategy_v6 import fixture
        from test_cost_inputs_v6 import CUT, attachment, fx, rows_for

        curve, _, _ = fixture()
        closed = attachment(list(rows_for([48] * 30)))
        closed['historical_orders_coverage'].update(shared_publication_id='fixture',
            shared_source_revision='fixture', paid_window_start=(CUT-timedelta(days=8)).isoformat())
        for row in closed['historical_orders']:
            row.update(single_line_unit_purchase=True, merchandise_before_discount_usd='100', actual_es_discount_usd='9')
        now = AS_OF
        cost = smooth_delivery_cost(report['costs'][0], 'PS', now, '.4')
        inputs = runtime._average_discount_proof_input(curve, 'PS', closed, closed, CUT.isoformat(), now,
            average=average_discount(closed, 'PS', CUT), route={'propagation_revision': 'fixture'},
            facts=None, fx=fx(now, cny_per_usd='8'), current_cost=cost)
        proof = runtime._validated_curve(curve, inputs)
        for path in proof['paths']:
            self.assertEqual(Decimal(path['safe_cost_usd']), Decimal(path['promised_delivered_k']) * Decimal('.05'))
        for basket in proof['baskets'].values():
            self.assertEqual(Decimal(basket['safe_cost_usd']), Decimal('51.5') * 30)

    def test_cli_loads_supplier_policy_and_fails_closed_on_invalid_list(self):
        for accounts, expected in ((['external'], 'valid'), ('external', 'missing')):
            output = StringIO()
            with self.offline_reader(), \
                    patch.dict('os.environ', FC_V6_COST_REFERENCES='{}',
                               FC_V6_SUPPLIER_POLICY=json.dumps({'own_supply_qq': accounts})), \
                    redirect_stdout(output), self.assertRaises(SystemExit):
                runpy.run_path(str(SOURCE / 'collect_p2pah_cost.py'), run_name='__main__')
            result = json.loads(output.getvalue())
            self.assertEqual(result['status'], expected)
            if expected == 'missing':
                self.assertEqual(result['reason'], 'cost_supplier_config_invalid')
            else:
                for row in result['costs']:
                    self.assertEqual(row['status'], 'missing')
                    self.assertEqual(len(row['v6_delivery_samples']['excluded_supplier_records']), 6)

    def test_unverified_supplier_rows_leave_a_cost_gap(self):
        # Identity comes from the list column only; detail QQ values are never consulted.
        for row in self.rows[::3]:
            row.update(list_qq='', detail_qq='own')
        for row in self.rows[1::3]:
            row['detail_qq'] = 'own'
        with self.offline_reader():
            report = self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'),
                                            supplier_policy={'own_supply_qq': ['own']})
        ps, xbox, pc = report['costs']
        self.assertEqual((ps['status'], ps['reason']), ('missing', 'cost_supplier_identity_unverified'))
        self.assertEqual(ps['v6_delivery_samples']['records'], [])
        self.assertEqual(len(ps['v6_delivery_samples']['excluded_supplier_records']), 6)
        self.assertEqual((xbox['status'], pc['status']), ('valid', 'valid'))
        self.assertEqual(xbox['v6_delivery_samples']['excluded_supplier_records'], [])

    def test_supplier_filter_adds_no_detail_reads(self):
        own = [dict(r, id=str(int(r['id']) + 500), order=str(int(r['order']) + 500), list_qq='own')
               for r in self.rows]
        self.rows.extend(own)
        with self.offline_reader():
            report = self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'),
                                            supplier_policy={'own_supply_qq': ['own']})
        self.assertTrue(all(cost['status'] == 'valid' for cost in report['costs']))
        own_orders = {r['order'] for r in own}
        self.assertFalse(own_orders & set(self.detail_reads))
        self.detail_reads.clear()
        self.rows = [r for r in self.rows if r['order'] not in own_orders]
        with self.offline_reader():
            self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'))
        baseline = list(self.detail_reads)
        self.detail_reads.clear()
        with self.offline_reader():
            self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'),
                                   supplier_policy={'own_supply_qq': ['own']})
        self.assertEqual(sorted(self.detail_reads), sorted(baseline))

    def test_empty_supplier_list_preserves_original_collection(self):
        clock = self.collector.datetime
        with self.offline_reader(), \
                patch.object(self.collector, 'datetime', wraps=clock) as frozen:
            frozen.now.side_effect = lambda tz: self.trade.astimezone(tz) + timedelta(minutes=5)
            args = dict(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'))
            original = self.collector.collect(**args)
            self.assertEqual(original, self.collector.collect(**args, supplier_policy={'own_supply_qq': []}))
        self.assertEqual(self.detail_reads, [])

    def test_normal_list_rows_do_not_read_details_and_keep_evidence(self):
        self.rows[0].update(price='.28', total='31.37')
        self.rows[1].update(price='.52', total='58.24')
        rows = self.run_round(dict.fromkeys(PLATFORMS, '.4'))
        self.assertEqual(self.detail_reads, [])
        self.assertEqual(self.page_reads, [1, 2, 3] * 7)
        self.assertEqual(len(rows), 18)
        self.assertEqual({r['verification'] for r in rows.values()}, {'list_fast_path'})
        self.assertEqual(rows['800000']['cny_per_1k'], '0.28')
        self.assertEqual(rows['800000']['quantity_evidence']['delivered_k'], '112')
        self.assertEqual(rows['800000']['quantity_evidence']['total_cny'], '31.37')
        self.assertIsNone(rows['800000']['quantity_evidence']['ordered_k'])
        self.assertEqual(rows['800000']['quantity_evidence']['listed_shipment_k'], '111')

    def test_list_shipped_quantity_including_gift_drives_bands_without_detail(self):
        from decimal import Decimal
        from fc_pricing_v3.cost_inputs_v6 import smooth_delivery_cost

        for i, row in enumerate(self.rows.copy()):
            quantity, price = (('1030', '.38') if i < 12 else ('4030', '.46'))
            self.rows.append(dict(row, id=str(800100 + i), order=str(900100 + i),
                                  quantity=quantity, gift='30', price=price,
                                  total=str(Decimal(price) * Decimal(quantity))))

        with self.offline_reader():
            result = self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'))

        self.assertEqual(self.detail_reads, [])
        self.assertEqual(self.page_reads, [1, 2, 3, 4, 5])
        for platform in result['costs']:
            bands = smooth_delivery_cost(platform, platform['platform'], datetime.now(timezone.utc), '.4')['bands']
            self.assertEqual(Decimal(bands['small']['cny_per_1k']), Decimal('.4'))
            self.assertEqual(Decimal(bands['large']['cny_per_1k']), Decimal('.46'))
            self.assertEqual(bands['large']['selected_count'], 6)
            self.assertEqual({row['verification'] for row in bands['large']['sample_records']}, {'list_fast_path'})
            self.assertEqual({row['quantity_evidence']['listed_shipment_k'] for row in bands['large']['sample_records']},
                             {'1030', '4030'})

    def test_optional_older_list_failure_preserves_the_qualified_recent_cost(self):
        from fc_pricing_v3.cost_inputs_v6 import smooth_delivery_cost

        read = self.collector.read_page

        def optional_window_times_out(reader, page, observations=None, window=None):
            if window['end'] - window['start'] > timedelta(hours=3):
                raise self.collector.CostPageError('order_page_navigation_timeout:1', {})
            return read(reader, page, observations, window=window)

        with patch.object(self.collector, 'read_page', side_effect=optional_window_times_out), \
                self.offline_reader():
            result = self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'))

        for row in result['costs']:
            cost = smooth_delivery_cost(row, row['platform'], datetime.now(timezone.utc), '.4')
            self.assertEqual(cost['selected_count'], 6)
            self.assertEqual(cost['bands']['large']['fallback_reason'], 'order_page_navigation_timeout:1')

    def test_unavailable_optional_older_order_detail_keeps_other_platforms_usable(self):
        from decimal import Decimal
        from fc_pricing_v3.cost_inputs_v6 import smooth_delivery_cost

        for i, row in enumerate(self.rows.copy()):
            if row['platform'] != 'PS':
                self.rows.append(dict(row, id=str(800100 + i), order=str(900100 + i),
                                      quantity='1030', gift='30', total=str(Decimal('.4') * 1030)))
        self.rows.append(dict(id='800030', order='900030', platform='PS',
                              price='.6', total='67.20', trade=self.trade - timedelta(hours=4)))

        def fetch(path, timeout):
            if urlsplit(path).path.endswith('/900030.html'):
                self.detail_reads.append('900030')
                return path, b'<html><body></body></html>'
            return self.fetch(path, timeout)

        with self.offline_reader(fetch):
            result = self.collector.collect(curve_v6=True, confirmed_costs=dict.fromkeys(PLATFORMS, '.4'))

        self.assertEqual(result['status'], 'valid')
        self.assertEqual(self.detail_reads, ['900030'])
        self.assertEqual(len(self.page_reads), 10)
        costs = {row['platform']: smooth_delivery_cost(row, row['platform'], datetime.now(timezone.utc), '.4')
                 for row in result['costs']}
        self.assertTrue(all(row['status'] == 'valid' for row in costs.values()))
        self.assertEqual(costs['PS']['bands']['large']['fallback_reason'], 'cost_order_detail_unavailable')

    def test_abnormal_rows_use_the_existing_detail_verifier(self):
        self.rows[0]['total'] = '44.82'
        self.rows[1].update(price='.27', total='30.24')
        self.rows[2].update(price='.53', total='59.36')
        self.rows[9]['order'] = self.rows[3]['order']
        rows = self.run_round(dict.fromkeys(PLATFORMS, '.4'))
        self.assertCountEqual(self.detail_reads, ['900000', '900001', '900002', '900003'])
        self.assertNotIn('800000', rows)
        for record_id in ('800001', '800002', '800003', '800009'):
            self.assertEqual(rows[record_id]['verification'], 'order_detail')
            self.assertEqual(rows[record_id]['quantity_evidence']['ordered_k'], '111')
        self.assertEqual(rows['800004']['verification'], 'list_fast_path')

    def test_cost_page_classifies_an_http_protocol_failure(self):
        def read_page(*args, **kwargs):
            raise BadStatusLine('invalid response')

        reader = SimpleNamespace(delivery_page=read_page)
        with self.assertRaisesRegex(self.collector.CostPageError, 'order_page_transport_error:1'):
            self.collector.read_page(reader, 1)

    def test_no_reference_requires_detail_for_all_platforms(self):
        for references in (None, {}):
            with self.subTest(references=references):
                self.detail_reads.clear()
                rows = self.run_round(references)
                self.assertCountEqual(self.detail_reads, [r['order'] for r in self.rows])
                self.assertEqual(len(rows), 18)
                self.assertEqual({r['verification'] for r in rows.values()}, {'order_detail'})

    def test_invalid_reference_requires_detail_for_that_platform(self):
        for reference in ('invalid', 'NaN', 'sNaN', 'Infinity', '-.4', '0'):
            with self.subTest(reference=reference):
                self.detail_reads.clear()
                rows = self.run_round({'PS': '.4', 'XBOX': reference, 'PC': '.4'})
                self.assertCountEqual(self.detail_reads, [r['order'] for r in self.rows if r['platform'] == 'XBOX'])
                self.assertEqual(rows['800000']['verification'], 'list_fast_path')
                self.assertEqual(rows['800001']['verification'], 'order_detail')

    def test_missing_platform_reference_uses_its_own_details(self):
        rows = self.run_round({'PS': '.4', 'PC': '.4'})
        self.assertCountEqual(self.detail_reads, [r['order'] for r in self.rows if r['platform'] == 'XBOX'])
        self.assertEqual(rows['800000']['verification'], 'list_fast_path')
        self.assertEqual(rows['800001']['verification'], 'order_detail')

    def test_cli_preserves_json_reference_types_with_unchecked_older_rows(self):
        for row in self.rows[12:]:
            row['trade'] -= timedelta(hours=4)
        for offset, row in enumerate(self.rows[12:15]):
            self.rows.append(dict(row, id=str(800018 + offset), order=str(900018 + offset),
                                  trade=row['trade'] - timedelta(minutes=1)))
        references = {'PS': '.40', 'XBOX': .4, 'PC': 'invalid'}
        output = StringIO()
        with self.offline_reader(), \
                patch.dict('os.environ', FC_V6_COST_REFERENCES=json.dumps(references)), \
                redirect_stdout(output), self.assertRaises(SystemExit) as exit_status:
            runpy.run_path(str(SOURCE / 'collect_p2pah_cost.py'), run_name='__main__')

        report = json.loads(output.getvalue())
        self.assertEqual((exit_status.exception.code, report['status']), (0, 'valid'), report.get('reason'))
        for platform, cost in zip(PLATFORMS, report['costs']):
            samples = cost['v6_delivery_samples']
            self.assertEqual(len(samples['records']), 6)
            scope = samples['detail_scope']
            self.assertEqual(scope['older_detail_rows_not_checked'], int(platform != 'PC'))
            if platform == 'PC':
                self.assertNotIn('qualification_reference_cny_per_k', scope)
            else:
                self.assertEqual(scope['qualification_reference_cny_per_k'], references[platform])

    def test_expanded_window_rechecks_a_recent_order_found_again_on_an_older_row(self):
        self.rows[-1]['trade'] -= timedelta(hours=4)
        self.rows[-1]['order'] = self.rows[2]['order']
        rows = self.run_round(dict.fromkeys(PLATFORMS, '.4'))
        self.assertEqual(self.page_reads, [1, 2, 3] * 7)
        self.assertEqual(self.detail_reads, [self.rows[2]['order']])
        self.assertEqual(rows['800002']['verification'], 'order_detail')
        self.assertEqual(rows['800017']['verification'], 'order_detail')
        self.assertEqual(rows['800004']['verification'], 'list_fast_path')
