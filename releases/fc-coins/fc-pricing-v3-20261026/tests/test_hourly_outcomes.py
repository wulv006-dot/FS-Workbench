from copy import deepcopy
from contextlib import redirect_stderr
from datetime import timedelta
import hashlib
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import ModuleType
import unittest
from unittest.mock import MagicMock, patch

import test_business_source
from fc_pricing_v3 import business_source as source, daily, runtime
from fc_pricing_v3.ledger import Ledger


class HourlyOutcomesTest(unittest.TestCase):
    def fixture(self):
        now,order,window=test_business_source.BusinessSourceTest().window_fixture()
        order.update(id='1',status_format='已完成',email='private@example.invalid')
        return now,order,window

    def test_incremental_payment_queries_keep_old_sample_and_backfill_original_cost(self):
        now,order,window=self.fixture()
        reads=[]
        def pages(session,path,filters,limit=100):
            if 'CouponLog' in path:return []
            span=next(f[2] for f in filters if f[0]=='paytime');reads.append(span)
            lower,upper=span.split(',')
            return [order] if lower<=order['paytime']<=upper else []
        accounting={order['order_no']:[dict(status='已完成',costCny=None,saleCny='60',salesUsd='8.68',
                         paidAt=order['paytime'],customerType='新客')]}
        with patch.object(source,'hourly_accounting',return_value={'archived':accounting,'cost_source':{}}),patch.dict('sys.modules',{'channel_source':MagicMock()}):
            first=source.incremental_window_context(None,pages,[window],now,{})
            self.assertEqual(len(first['online']['actual_outcomes']),1)
            self.assertIsNone(first['online']['actual_outcomes'][0]['actual_contribution_usd'])
            accounting[order['order_no']][0]['costCny']='42'
            later=source.incremental_window_context(None,pages,[window],now+timedelta(hours=1),first['state'])
        actual=later['online']['actual_outcomes']
        self.assertEqual(len(actual),1)
        self.assertEqual(actual[0]['actual_contribution_usd'],'2.604')
        self.assertEqual(actual[0]['price_window_id'],'op')
        self.assertEqual(actual[0]['order_key'],first['online']['actual_outcomes'][0]['order_key'])
        overlap = (now-timedelta(minutes=1)).astimezone(source.TZ).strftime('%Y-%m-%d %H:%M:%S')
        self.assertTrue(any(lo <= overlap <= hi for lo, hi in (span.split(',') for span in reads[1:])))
        self.assertNotIn('private@example.invalid',json.dumps(later))
        self.assertNotIn(order['order_no'],json.dumps(later['online']))

    def test_completed_orders_are_rechecked_and_refund_replaces_prior_outcome(self):
        now,order,window=self.fixture()
        def pages(session,path,filters,limit=100):
            if 'CouponLog' in path:return []
            lower,upper=next(f[2] for f in filters if f[0]=='paytime').split(',')
            return [order] if lower<=order['paytime']<=upper else []
        with patch.object(source,'hourly_accounting',return_value={'archived':{},'cost_source':{}}),patch.dict('sys.modules',{'channel_source':MagicMock()}):
            first=source.incremental_window_context(None,pages,[window],now,{})
            order.update(status='111',status_format='已退款')
            later=source.incremental_window_context(None,pages,[window],now+timedelta(hours=1),first['state'])
        self.assertEqual(later['online']['actual_outcomes'],[])
        self.assertEqual(later['online']['learning_coverage']['gap_events'][0]['reason'],'refund_or_unpaid')

    def test_source_failure_does_not_advance_mutable_input_state(self):
        now,order,window=self.fixture()
        prior={'cursor_at':(now-timedelta(hours=1)).isoformat(),'rows':{'1':order},'coupon_logs':{},'rechecked_days':{}}
        snapshot=deepcopy(prior)
        with self.assertRaisesRegex(ValueError,'page_failed'):
            source.incremental_window_context(None,MagicMock(side_effect=ValueError('page_failed')),[window],now,prior)
        self.assertEqual(prior,snapshot)

    def test_hourly_admin_failure_logs_only_source_http_status_and_safe_reason(self):
        now, order, window = self.fixture()
        session = MagicMock()
        session.get_admin.return_value = 502, {'message':'hidden payload'}
        events = []
        def pages(downstream, path, filters, limit=200):
            if path.endswith('Order/index'):
                return [order]
            downstream.get_admin(path)
            raise ValueError('admin_page_failed')
        with self.assertRaisesRegex(ValueError, '^admin_page_failed$'):
            source.incremental_window_context(session, pages, [window], now, {},
                progress=lambda stage, event, **details: events.append((stage, event, details)))
        self.assertEqual(events[-1], ('admin_paging','failed',dict(source='coupons', reason='admin_page_failed', http_status=502)))
        session.get_admin.assert_called_once()

        stderr = StringIO()
        reports = (
            dict(stage='admin_paging',event='failed',source='coupons',reason='admin_page_failed',
                 http_status=502,order_no='private order',request='private request'),
            dict(stage='admin_paging',event='failed',source='orders',reason='private reason',http_status=403),
        )
        with redirect_stderr(stderr):
            daily.forward_hourly_timings('\n'.join(daily.HOURLY_TIMING_PREFIX+json.dumps(record) for record in reports))
        self.assertEqual(json.loads(stderr.getvalue().removeprefix(daily.HOURLY_TIMING_PREFIX)),
                         dict(stage='admin_paging',event='failed',source='coupons',reason='admin_page_failed',http_status=502))

    def test_overlapping_admin_paid_ranges_page_only_once(self):
        now, order, window = self.fixture()
        reads = []
        coupon_reads = []
        def pages(session, path, filters, limit=200):
            if 'CouponLog' in path:
                coupon_reads.append((filters,limit))
                return []
            reads.append((filters,limit))
            return [order]
        events = []
        with patch.object(source, 'hourly_accounting', return_value=dict(archived={}, cost_source={})) as accounting, \
                patch.object(source, 'shared_customer_flags', return_value=({}, {})), \
                patch.object(source, 'monotonic', side_effect=(0, 0, 1.25, 4.5, 5, 6, 7, 8, 9, 10)):
            result = source.incremental_window_context(None, pages, [window], now, {},
                use_shared_customer_flags=True,
                progress=lambda stage, event, **details: events.append((stage, event, details)))
        accounting.assert_called_once()
        self.assertEqual(accounting.call_args.kwargs['lock_deadline'], 185)
        self.assertEqual(len(reads), 1)
        order_filters,limit = reads[0]
        self.assertEqual(order_filters[:2], [('site_id','=','266'),('gid','=','1327')])
        self.assertEqual(order_filters[2][:2], ('paytime','RANGE'))
        self.assertEqual(limit,1000)
        self.assertEqual(coupon_reads, [([('site_id','=','266'),('order_no','IN',order['order_no'])],200)])
        self.assertEqual(len(result['online']['actual_outcomes']), 1)
        self.assertEqual([event[:2] for event in events],
                         [(stage, event) for stage in ('admin_paging', 'order_cost', 'es', 'binding')
                          for event in ('start', 'done')])
        self.assertEqual(events[1][2], dict(elapsed_seconds=4.5, order_seconds=1.25, coupon_seconds=3.25,
                                           order_reads=1, coupon_reads=1))

    def test_cost_cache_reuse_requires_fixed_cutoff_and_full_start_day(self):
        dashboard = Path(__file__).resolve().parents[3] / 'fs-dashboard/dashboard-refresh-20261025/source'
        now, _, window = self.fixture()
        start = source._window_instant(window['opened_at'])
        first = start.astimezone(source.TZ).date().isoformat()
        last = now.astimezone(source.TZ).date().isoformat()
        cutoff = (now.astimezone(source.TZ)-timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M')
        earlier = (now.astimezone(source.TZ)-timedelta(minutes=2)).strftime('%Y-%m-%d %H:%M')
        valid_period = dict(start=first, end=last, until=cutoff)
        for period, generated, covered in (
            (valid_period, now.isoformat(), True),
            (dict(valid_period, until=earlier), now.isoformat(), False),
            (dict(valid_period, since=first+' 01:00'), now.isoformat(), False),
            (dict(start=first, end=last), now.isoformat(), False),
            (dict(valid_period, until='not a cutoff'), now.isoformat(), False),
            (dict(valid_period, end=None), now.isoformat(), False),
            (dict(valid_period, end='2099-01-01'), now.isoformat(), False),
            (valid_period, (now-timedelta(minutes=2)).isoformat(), False),
            (valid_period, now.replace(tzinfo=None).isoformat(), False),
            (valid_period, '2099-01-01T00:00:00+00:00', False),
        ):
            with self.subTest(period=period, generated=generated):
                channel = MagicMock()
                channel.normalize.return_value = []
                channel.load_costs.return_value = ([], dict(status='partial', period=period, generatedAt=generated))
                with patch.object(sys, 'path', [str(dashboard), *sys.path]), \
                        patch.dict('sys.modules', {'channel_source':channel}):
                    result = source.hourly_accounting([], {}, start, now, start)
                self.assertEqual(channel.enrich.call_count, 0 if covered else 1)
                self.assertEqual(result['cost_cursor_at'], now.isoformat() if covered else None)
                self.assertEqual(result['cost_source']['status'], 'partial')
                self.assertEqual(result['cost_cache_reused'], covered)

    def test_curve_reuses_old_trade_archives_and_refreshes_recent_deliveries_for_old_paid_order(self):
        dashboard = Path(__file__).resolve().parents[3] / 'fs-dashboard/dashboard-refresh-20261025/source'
        now, order, window = self.fixture()
        start = source._window_instant(window['opened_at'])
        now += timedelta(days=3)
        first = start.astimezone(source.TZ).date().isoformat()
        today = now.astimezone(source.TZ).date().isoformat()
        yesterday = (now.astimezone(source.TZ)-timedelta(days=1)).date().isoformat()
        archive_days = [first, (start.astimezone(source.TZ)+timedelta(days=1)).date().isoformat()]
        def delivery(ident, day, cost):
            return dict(delivery_id=ident, sn=order['order_no'], source='www.mmoexp.com', genre=1,
                        trade_at=day+' 10:00:00', cost_total=cost, sale_total=cost)
        old, fresh = delivery('1', first, '40'), delivery('2', today, '10')
        retained = delivery('3', first, '41')
        future = dict(delivery('1', today, '999'), trade_at=today+' 23:59:59')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archives = root/'delivery-days'
            archives.mkdir()
            for day in archive_days:
                captured = (source.datetime.fromisoformat(day).replace(tzinfo=source.TZ)+timedelta(days=1)).isoformat()
                (archives/(day+'.json')).write_text(json.dumps(dict(contract='channel-order-deliveries-v1', complete=True,
                    period=dict(start=day, end=day), generatedAt=captured, rows=[old] if day == first else [])), encoding='utf-8')
            channel = MagicMock(ROOT=root)
            channel.normalize.return_value = []
            stale = dict(status='partial')
            current = dict(status='partial', generatedAt=now.isoformat(), period=dict(start=yesterday, end=today,
                until=(now.astimezone(source.TZ)-timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M')))
            def enrich(data):
                data['sources']['cost'] = current
                channel.load_costs.return_value = ([retained, fresh, future], current)
            channel.enrich.side_effect = enrich
            with patch.object(sys, 'path', [str(dashboard), *sys.path]), patch.dict('sys.modules', {'channel_source':channel}):
                for mode, expected_start, missing in ((True, yesterday, []), (False, first, []), (True, yesterday, [first])):
                    with self.subTest(mode=mode, expected_start=expected_start, missing=missing):
                        channel.load_costs.return_value = ([], stale)
                        seen = []
                        def refresh(data):
                            seen.append(data['period']['start'])
                            enrich(data)
                        channel.enrich.side_effect = refresh
                        requested = now-timedelta(days=1) if mode and not missing else start
                        result = source.hourly_accounting([order], {}, start, now, requested, reuse_closed_days=mode)
                        self.assertEqual(seen, [expected_start])
                        if expected_start == yesterday:
                            deliveries = channel.normalize.call_args.args[4]
                            from channel_effects import delivery_index
                            self.assertEqual({row['delivery_id'] for row in deliveries}, {'2', '3'} if missing else {'1', '2'})
                            self.assertEqual(delivery_index(deliveries)[order['order_no']]['costCny'],
                                             51.0 if missing else 50.0)
                            self.assertEqual(result['cost_cursor_at'], None if missing else now.isoformat())
                            self.assertEqual(result['cost_source']['missing_closed_trade_days'], missing)
                        if not mode:
                            (archives/(first+'.json')).write_text('invalid JSON', encoding='utf-8')
                (archives/(first+'.json')).write_text(json.dumps(dict(
                    contract='channel-order-deliveries-v1', complete=True, period=dict(start=first, end=first),
                    generatedAt=(start+timedelta(days=1)).isoformat(), rows=[old])), encoding='utf-8')
                midnight = source.datetime.fromisoformat(today).replace(tzinfo=source.TZ)
                channel.load_costs.return_value = ([retained], dict(status='partial', generatedAt=midnight.isoformat(),
                    period=dict(start=yesterday, end=yesterday, until=yesterday+' 23:59')))
                channel.enrich.reset_mock()
                at_midnight = source.hourly_accounting([order], {}, start, midnight, midnight-timedelta(days=1),
                    reuse_closed_days=True)
                channel.enrich.assert_not_called()
                self.assertEqual(at_midnight['cost_cursor_at'], midnight.isoformat())

    def test_hourly_cost_reads_only_the_requested_orders_on_a_complete_index(self):
        dashboard = Path(__file__).resolve().parents[3] / 'fs-dashboard/dashboard-refresh-20261025/source'
        now, order, window = self.fixture()
        start = source._window_instant(window['opened_at'])
        lo = start.astimezone(source.TZ).strftime('%Y-%m-%d 00:00:00')
        hi = (now.astimezone(source.TZ)-timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M:59')
        witness = dict(source='www.mmoexp.com', since=lo, until=hi, capturedAt=now.isoformat(), revision='a')
        receipt = dict(status='available', revision='cost-a', rows=[], generatedAt=now.isoformat(), windows=[witness])
        with tempfile.TemporaryDirectory() as folder:
            channel = MagicMock(ROOT=Path(folder))
            channel.normalize.return_value = []
            with patch.object(sys, 'path', [str(dashboard), *sys.path]), patch.dict('sys.modules', {'channel_source':channel}), \
                    patch('order_delivery_index.read_orders',return_value=receipt) as read:
                result = source.hourly_accounting([order], {}, start, now, start, reuse_closed_days=True)
            self.assertEqual(read.call_args.args[0], [('www.mmoexp.com',order['order_no'])])
            with patch.object(sys, 'path', [str(dashboard), *sys.path]), patch.dict('sys.modules', {'channel_source':channel}):
                with self.assertRaisesRegex(ValueError, 'invalid_delivery_order_key'):
                    source.hourly_accounting([dict(order, order_no='')], {}, start, now, start, reuse_closed_days=True)
            channel.enrich.assert_not_called()
            channel.load_costs.assert_not_called()
            self.assertEqual(result['cost_source']['revision'], 'cost-a')
            self.assertEqual(result['cost_cursor_at'], now.isoformat())

    def test_hourly_cost_gap_uses_native_fallback_and_keeps_cursor_pending(self):
        dashboard = Path(__file__).resolve().parents[3] / 'fs-dashboard/dashboard-refresh-20261025/source'
        now, order, window = self.fixture()
        start = source._window_instant(window['opened_at'])
        day = start.astimezone(source.TZ).date().isoformat()
        until = (now.astimezone(source.TZ)-timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M:59')
        witness = dict(source='www.mmoexp.com', capturedAt=now.isoformat())
        prefix = dict(witness, since=day+' 00:00:00', until=day+' 00:00:59', revision='prefix')
        tail = dict(witness, since=day+' 00:01:01', until=until, revision='tail')
        receipt = dict(status='available', revision='cost-a', rows=[], windows=[prefix, tail])
        with tempfile.TemporaryDirectory() as folder:
            channel = MagicMock(ROOT=Path(folder))
            channel.normalize.return_value = []
            channel.load_costs.return_value = ([], dict(status='unavailable'))
            with patch.object(sys, 'path', [str(dashboard), *sys.path]), patch.dict('sys.modules', {'channel_source':channel}), \
                    patch('order_delivery_index.read_orders', return_value=receipt):
                result = source.hourly_accounting([order], {}, start, now, start, reuse_closed_days=True)
        channel.load_costs.assert_called_once()
        channel.enrich.assert_called_once()
        self.assertFalse(result['cost_cache_reused'])
        self.assertIsNone(result['cost_cursor_at'])

    def test_hourly_refresh_reloads_both_corrected_prefix_and_new_tail_at_one_revision(self):
        dashboard = Path(__file__).resolve().parents[3] / 'fs-dashboard/dashboard-refresh-20261025/source'
        now, order, window = self.fixture()
        start = source._window_instant(window['opened_at'])
        since = start.astimezone(source.TZ).strftime('%Y-%m-%d 00:00:00')
        until = (now.astimezone(source.TZ)-timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M:59')
        proof = dict(source='www.mmoexp.com', since=since, until=until, capturedAt=now.isoformat(), revision='tail')
        corrected = dict(delivery_id='1', sn=order['order_no'], cost_total='21')
        new = dict(delivery_id='2', sn=order['order_no'], cost_total='12')
        fresh = dict(status='available', revision='corrected-tail', rows=[corrected, new], windows=[proof])
        with tempfile.TemporaryDirectory() as folder:
            channel = MagicMock(ROOT=Path(folder))
            channel.normalize.return_value = []
            channel.load_costs.return_value = ([dict(corrected, cost_total='19')], dict(status='unavailable'))
            with patch.object(sys, 'path', [str(dashboard), *sys.path]), patch.dict('sys.modules', {'channel_source':channel}), \
                    patch('order_delivery_index.read_orders', side_effect=[dict(status='unavailable'), fresh]):
                result = source.hourly_accounting([order], {}, start, now, start, reuse_closed_days=True)
            channel.enrich.assert_called_once()
            channel.load_costs.assert_called_once()
            self.assertEqual(channel.normalize.call_args.args[4], [corrected, new])
            self.assertEqual(result['cost_source']['revision'], 'corrected-tail')
            self.assertFalse(result['cost_cache_reused'])
            self.assertEqual(result['cost_cursor_at'], now.isoformat())

    def test_hourly_outcomes_use_the_rows_from_the_successful_native_cost_refresh(self):
        dashboard = Path(__file__).resolve().parents[3] / 'fs-dashboard/dashboard-refresh-20261025/source'
        now, order, window = self.fixture()
        start = source._window_instant(window['opened_at'])
        now += timedelta(days=3)
        local = now.astimezone(source.TZ)
        recent = (local-timedelta(days=1)).date().isoformat()
        today = local.date().isoformat()
        cutoff = (local-timedelta(minutes=1)).strftime('%Y-%m-%d %H:%M')
        row = dict(delivery_id='1', sn=order['order_no'], source='www.mmoexp.com', genre=1,
                   trade_at=today+' 10:00:00', cost_total='42', sale_total='60')
        refreshed = dict(status='partial', generatedAt=now.isoformat(), period=dict(start=recent, end=today, until=cutoff))
        later = dict(refreshed, generatedAt=(now+timedelta(seconds=1)).isoformat())
        older_index = ModuleType('order_delivery_index')
        older_index.MAIN_SITE = 'www.mmoexp.com'
        older_index.read_orders = MagicMock()
        for installed_index in (None, older_index):
            with self.subTest(installed_index=installed_index):
                with tempfile.TemporaryDirectory() as folder:
                    channel = MagicMock(ROOT=Path(folder))
                    channel.normalize.return_value = []
                    channel.load_costs.side_effect = [([], dict(status='unavailable')), ([dict(row, cost_total='99')], later)]
                    def enrich(data):
                        data['sources']['cost'] = refreshed
                        if data.get('include_cost_delivery_rows') is True:
                            data['cost_delivery_rows'] = [row]
                        return data
                    channel.enrich.side_effect = enrich
                    with patch.object(sys, 'path', [str(dashboard), *sys.path]), \
                            patch.dict('sys.modules', {'channel_source':channel, 'order_delivery_index':installed_index}):
                        result = source.hourly_accounting([order], {}, start, now, now-timedelta(days=1), reuse_closed_days=True)
                self.assertEqual(channel.load_costs.call_count, 1)
                self.assertEqual(channel.normalize.call_args.args[4], [row])
                self.assertEqual(result['cost_source']['generatedAt'], refreshed['generatedAt'])
        older_index.read_orders.assert_not_called()

    def test_saved_orders_get_same_order_pinned_es_flags_without_recollecting_membership(self):
        now, order, window = self.fixture()
        closed = order['paytime'][:10]
        second = dict(order, id='2', order_no='second', email='another@example.invalid')
        third = dict(order, id='3', order_no='third', email='third@example.invalid')
        fourth = dict(order, id='4', order_no='fourth', email='fourth@example.invalid')
        orders = [order, second, third, fourth]
        def pages(session, path, filters, limit=100):
            if 'CouponLog' in path:
                return []
            lower, upper = next(f[2] for f in filters if f[0]=='paytime').split(',')
            return [row for row in orders if lower <= row['paytime'] <= upper]
        archived = {r['order_no']: [dict(status='已完成', costCny='42', saleCny='60', salesUsd='8.68',
                    paidAt=order['paytime'], customerType='老客')] for r in orders}
        archived[order['order_no']][0]['customerType'] = '新老客未提供'
        with patch.object(source, 'hourly_accounting', return_value={'archived': archived, 'cost_source': {}}):
            prior = source.incremental_window_context(None, pages, [window], now, {})

        es = MagicMock()
        es.latest_publication.return_value = dict(publication_id='se_test', cutoff=(now.astimezone(source.TZ).date() + timedelta(days=1)).isoformat())
        es.read.return_value = dict(status='available', coverage=dict(publication_id='se_test', data_revision='7', day_revisions={closed:'d1'}),
                                    rows=[], dataset={}, identity_catalog={})
        projector = MagicMock()
        projector.project_order_facts.return_value = dict(orders=[
            dict(site_id='266', gid='1327', paid_at=order['paytime'], order_no=order['order_no'], pinned_customer_flag='是'),
            dict(site_id='266', gid='1327', paid_at=order['paytime'], order_no='second', pinned_customer_flag_conflict=True),
            dict(site_id='320', gid='1327', paid_at=order['paytime'], order_no='third', pinned_customer_flag='是'),
        ])
        with patch.dict('sys.modules', {'shared_es_facts': es, 'order_facts_source': projector}), \
                patch.object(source, 'hourly_accounting', return_value={'archived': archived, 'cost_source': {}}):
            later = source.incremental_window_context(None, pages, [window], now, prior['state'], use_shared_customer_flags=True)
        def order_key(row):
            return hashlib.sha256(('FC27:266:' + row['order_no']).encode()).hexdigest()
        old = {r['order_key']: r for r in prior['online']['actual_outcomes']}
        updated = {r['order_key']: r for r in later['online']['actual_outcomes']}
        self.assertEqual([updated[order_key(r)]['new_customer'] for r in orders], [True, None, False, False])
        self.assertEqual({k: {n: v for n, v in r.items() if n != 'new_customer'} for k, r in old.items()},
                         {k: {n: v for n, v in r.items() if n != 'new_customer'} for k, r in updated.items()})
        proof = later['online']['learning_coverage']['customer_coverage']['shared_es']
        self.assertEqual(proof['publication_id'], 'se_test')
        self.assertEqual(proof['day_revisions'], {closed:'d1'})
        self.assertEqual(proof['flag_conflicts'], 1)
        es.read.assert_called_once_with(dict(start=closed, end=closed, site_id='266', gid='1327'), publication_id='se_test')
        self.assertNotIn('another@example.invalid', json.dumps(later))

    def test_hourly_failure_preserves_last_success_context_and_private_cursor(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Ledger(Path(folder)/'test.db')
            p=dict(plan_id='p',revision=1,mode='smart',state='ACTIVE',smart_strategy_version='smart-bidirectional-v2',
                   starts_at='2026-10-26T00:00:00+00:00',smart_started_at='2026-10-26T00:00:00+00:00')
            db.put('pricing_plans','p',p)
            db.put('metadata','daily_online_context',{'actual_outcomes':[{'order_key':'old'}]})
            _,_,window=self.fixture();db.put('actual_price_windows','op',window)
            with patch.object(runtime,'ledger',return_value=db),patch.object(daily.subprocess,'run',return_value=MagicMock(returncode=1)):
                with self.assertRaisesRegex(ValueError,'hourly_outcome_collection_failed'):
                    daily.run_hourly({'plan_id':'p','revision':1})
            self.assertEqual(db.get('metadata','daily_online_context'),{'actual_outcomes':[{'order_key':'old'}]})

    def test_hourly_timeout_preserves_safe_stages_and_existing_deadline(self):
        _, _, window = self.fixture()
        with tempfile.TemporaryDirectory() as folder:
            db = Ledger(Path(folder)/'test.db')
            db.put('pricing_plans', 'p', dict(plan_id='p', revision=1, state='ACTIVE',
                starts_at=window['opened_at'], write_protocol=daily.CURVE_WRITE_PROTOCOL))
            db.put('actual_price_windows', 'op', window)
            def timeout(command, **kwargs):
                self.assertEqual(kwargs['timeout'], 600)
                raise daily.subprocess.TimeoutExpired(command, kwargs['timeout'], stderr=(
                    b'private traceback\nFC27 hourly timing {"stage":"admin_paging","event":"done",'
                    b'"elapsed_seconds":4.5,"order_seconds":1.25,"coupon_seconds":3.25,"order_no":"private order"}\n'
                    b'FC27 hourly timing {"stage":"admin_paging","event":"done",'
                    b'"order_seconds":-1,"coupon_seconds":"private value"}\n'
                    b'FC27 hourly timing {"stage":"order_cost","event":"start",'
                    b'"requested_start":"2026-11-19","covered_until":"private text","cookie":"private value"}\n'
                    b'FC27 hourly timing {"stage":"order_cost_native","event":"start",'
                    b'"native_refresh_start":"2026-11-18","closed_trade_days":7,"cookie":"private value"}\n'))
            stderr = StringIO()
            with patch.object(runtime, 'ledger', return_value=db), \
                    patch.object(daily.subprocess, 'run', side_effect=timeout), redirect_stderr(stderr):
                with self.assertRaises(daily.subprocess.TimeoutExpired):
                    daily.run_hourly({'plan_id':'p','revision':1})
            lines = stderr.getvalue().splitlines()
            self.assertTrue(all(line.startswith(daily.HOURLY_TIMING_PREFIX) for line in lines))
            self.assertEqual([json.loads(line.removeprefix(daily.HOURLY_TIMING_PREFIX)) for line in lines], [
                dict(stage='admin_paging', event='done', elapsed_seconds=4.5, order_seconds=1.25, coupon_seconds=3.25),
                dict(stage='admin_paging', event='done'),
                dict(stage='order_cost', event='start', requested_start='2026-11-19'),
                dict(stage='order_cost_native', event='start', native_refresh_start='2026-11-18', closed_trade_days=7),
            ])

    def test_success_persists_full_context_and_source_together_without_model(self):
        from fc_pricing_v3.smart import policy_suffix
        now,_,window=self.fixture()
        p=dict(plan_id='p',revision=1,mode='smart',state='ACTIVE',smart_strategy_version='smart-bidirectional-v2',
               starts_at=window['opened_at'],smart_started_at=window['opened_at'])
        online={'actual_outcomes':[{'order_key':'old'},{'order_key':'new'}],
                'learning_coverage':{'query_complete':True,'observed_at':now.isoformat(),'gap_events':[]}}
        result={'state':{'cursor_at':now.isoformat()},'online':online}
        with tempfile.TemporaryDirectory() as folder:
            db=Ledger(Path(folder)/'test.db');db.put('pricing_plans','p',p);db.put('actual_price_windows','op',window)
            def slow_collection(command,**kwargs):
                self.assertFalse(json.loads(kwargs['input'])['use_shared_customer_flags'])
                if kwargs['timeout']<300:
                    raise __import__('subprocess').TimeoutExpired(command,kwargs['timeout'])
                return MagicMock(returncode=0,stdout=json.dumps(result))
            with patch.object(runtime,'ledger',return_value=db),patch.object(daily.subprocess,'run',side_effect=slow_collection):
                receipt=daily.run_hourly({'plan_id':'p','revision':1})
            self.assertEqual(receipt['outcomes'],2)
            self.assertFalse(receipt['model_called'])
            self.assertFalse(receipt['price_write_performed'])
            self.assertEqual(db.get('metadata','smart-outcome-source:'+policy_suffix(p)),result['state'])
            self.assertEqual(db.get('metadata','daily_online_context')['actual_outcomes'],online['actual_outcomes'])

    def test_curve_daily_and_sprint_share_original_hourly_runner_and_keep_legacy_context(self):
        from fc_pricing_v3.dispatch import CURVE_WRITE_PROTOCOL
        from fc_pricing_v3.smart import policy_suffix

        now, _, window = self.fixture()
        online = {'actual_outcomes': [{'order_key': 'curve-order'}],
                  'learning_coverage': {'query_complete': True, 'observed_at': now.isoformat(), 'gap_events': []}}
        outcome = {'state': {'cursor_at': now.isoformat()}, 'online': online}
        for mode in ('daily', 'revenue_sprint'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                db = Ledger(Path(folder)/'test.db')
                plan = dict(plan_id='p', revision=1, mode=mode, state='ACTIVE', starts_at=window['opened_at'],
                            write_protocol=CURVE_WRITE_PROTOCOL)
                db.put('pricing_plans', 'p', plan)
                db.put('actual_price_windows', 'op', dict(window, origin='observed_native_curve_window'))
                legacy = {'actual_outcomes': [{'order_key': 'legacy-order'}]}
                db.put('metadata', 'daily_online_context', legacy)
                with patch.object(runtime, 'ledger', return_value=db), \
                        patch.object(daily.subprocess, 'run', return_value=MagicMock(returncode=0, stdout=json.dumps(outcome))) as read:
                    receipt = daily.run_hourly({'plan_id': 'p', 'revision': 1})
                self.assertEqual(receipt['status'], 'updated')
                request = json.loads(read.call_args.kwargs['input'])
                self.assertEqual(request['action'], 'hourly_outcomes')
                self.assertTrue(request['use_shared_customer_flags'])
                self.assertEqual(db.get('metadata', 'curve-outcome-source:'+policy_suffix(plan)), outcome['state'])
                self.assertEqual(db.get('metadata', 'curve-online-context:p')['actual_outcomes'], online['actual_outcomes'])
                self.assertEqual(db.get('metadata', 'daily_online_context'), legacy)

    def test_daily_profit_uses_independent_platform_label(self):
        import test_daily_profit
        fixture=test_daily_profit.DailyProfit();fixture.setUp()
        fixture.ops[0]['bundle']['smart_assignment']={'label':'MIXED','group_labels':{'PS':'B','XBOX':'A','PC':'C'}}
        console=daily.profit_summary(fixture.online,fixture.windows,fixture.ops,'2026-11-06','p')
        pc=daily.profit_summary(fixture.online,fixture.windows,fixture.ops,'2026-11-07','p')
        self.assertEqual(console['review_day']['groups'][0]['label'],'B')
        self.assertEqual(pc['review_day']['groups'][0]['label'],'C')

    def test_cost_feed_failure_keeps_cost_cursor_for_retry(self):
        now,order,window=self.fixture()
        prior={'cursor_at':(now-timedelta(hours=1)).isoformat(),'cost_cursor_at':window['opened_at'],
               'rows':{},'coupon_logs':{},'rechecked_days':{}}
        with patch.object(source,'hourly_accounting',return_value={'archived':{},'cost_source':{'status':'unavailable'}}) as accounting:
            result=source.incremental_window_context(None,MagicMock(return_value=[]),[window],now,prior)
        self.assertEqual(result['state']['cost_cursor_at'],prior['cost_cursor_at'])
        self.assertEqual(result['state']['cursor_at'],now.isoformat())
        self.assertEqual(result['online']['learning_coverage']['cost_source']['status'],'unavailable')

    def test_historical_zero_order_days_still_receive_unbiased_rechecks(self):
        now,_,window=self.fixture()
        later=now+timedelta(days=2)
        prior={'cursor_at':(later-timedelta(hours=1)).isoformat(),'rows':{},'coupon_logs':{},'rechecked_days':{}}
        pages=MagicMock(return_value=[])
        with patch.object(source,'hourly_accounting',return_value={'archived':{},'cost_source':{}}):
            result=source.incremental_window_context(None,pages,[window],later,prior)
        self.assertIn('2026-10-26',result['online']['learning_coverage']['historical_recheck_days'])

    def test_three_day_late_historical_trade_cost_is_read_again(self):
        now,order,window=self.fixture()
        late=now+timedelta(days=3)
        order.pop('email');order['customer_key']=hashlib.sha256(b'private@example.invalid').hexdigest()
        prior={'cursor_at':(late-timedelta(hours=1)).isoformat(),'cost_cursor_at':(late-timedelta(hours=1)).isoformat(),
               'rows':{'1':order},'coupon_logs':{},'rechecked_days':{'2026-10-26':late.isoformat()},
               'pending_cost_days':['2026-10-26']}
        def accounting(rows,logs,start,at,cost_since):
            cost='42' if cost_since<=now else None
            return {'archived':{order['order_no']:[dict(status='已完成',costCny=cost,saleCny='60',salesUsd='8.68',
                     paidAt=order['paytime'],customerType='新客')]},'cost_source':{}}
        with patch.object(source,'hourly_accounting',side_effect=accounting):
            result=source.incremental_window_context(None,MagicMock(return_value=[]),[window],late,prior)
        self.assertEqual(result['online']['actual_outcomes'][0]['actual_contribution_usd'],'2.604')
        self.assertEqual(result['state']['pending_cost_days'],[])

    def test_run_hourly_preserves_subprocess_returncode_for_scheduler_job_body(self):
        import tempfile
        from types import SimpleNamespace
        from fc_pricing_v3 import ledger, runtime
        now, _, window = self.fixture()
        with tempfile.TemporaryDirectory() as folder:
            db = ledger.Ledger(Path(folder) / 'control.sqlite3')
            plan = dict(plan_id='p', revision=11, state='ACTIVE', write_protocol='fc27_curve_v6',
                        smart_strategy_version='market-anchor-v1',
                        smart_started_at=(now - timedelta(hours=2)).isoformat())
            db.put('pricing_plans', 'p', plan)
            db.put('actual_price_windows', 'w1', window)
            killed = SimpleNamespace(returncode=-9, stdout='', stderr='')
            with patch.object(runtime, 'ledger', return_value=db), \
                 patch.object(runtime, 'clock', return_value=now), \
                 patch.object(daily.subprocess, 'run', return_value=killed):
                with self.assertRaises(ValueError) as raised:
                    daily.run_hourly(dict(plan_id='p', revision=11))
        self.assertEqual(str(raised.exception), 'pricing_hourly_outcome_collection_failed')
        self.assertEqual(getattr(raised.exception, 'returncode', None), -9)

    def test_hourly_accounting_background_early_return_reloads_costs_after_releasing_initial_rows(self):
        from types import SimpleNamespace
        now, order, _ = self.fixture()
        start = now - timedelta(hours=2)
        delivery = dict(delivery_id='901', source='www.mmoexp.com', sn=order['order_no'], genre=1,
                        trade_at='2026-10-26 12:30:00', game='FC 27 ▶PS', qty='100', gift='0',
                        cost_unit='0.40', cost_total='40.00', sale_total='60.00')
        stale_cost = dict(status='partial', source='Order 逐条订单发货记录',
                          generatedAt=(now - timedelta(hours=2)).isoformat(),
                          period=dict(start='2026-10-26', end='2026-10-26', until='2026-10-26 12:00'))
        channel = MagicMock()
        channel.ROOT = Path('/nonexistent')
        channel.load_costs.side_effect = [([delivery], dict(stale_cost)), ([delivery], dict(stale_cost))]
        channel.enrich.side_effect = lambda data, **kw: data['sources']['cost'].update(status='unavailable') or data
        channel.normalize.side_effect = lambda rows, *a: [dict(orderNo=r['order_no'], deliveries=a[3]) for r in rows]
        channel.apply_cost_overrides.side_effect = lambda data: data.update(costOverrides={}, testOrders={})
        effects = SimpleNamespace(accounting_row=lambda row, *a, **kw: dict(deliveries=len(row['deliveries'])))
        cache = SimpleNamespace(delivery_bounds=lambda p: (p['start'] + ' 00:00:00', p['until'] + ':59'))
        with patch.dict('sys.modules', {'channel_source': channel, 'channel_effects': effects,
                                        'channel_cache': cache, 'order_delivery_index': None}):
            result = source.hourly_accounting([order], {}, start, now, start,
                                              reuse_closed_days=False, lock_deadline=999999999.0)
        self.assertEqual(channel.load_costs.call_count, 2)
        self.assertEqual(result['archived'][order['order_no']][0]['deliveries'], 1)


if __name__=='__main__':unittest.main()
