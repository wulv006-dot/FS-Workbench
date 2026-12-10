import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path.insert(0, str(SOURCE))
from fc_detail import FCDetails

BJ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 10, 12, 25, tzinfo=BJ)


class HomeSnapshotTests(unittest.TestCase):
    def test_native_source_timing_separates_pages_summary_and_attribution_without_rows(self):
        import io
        import json
        from contextlib import nullcontext, redirect_stdout
        from unittest.mock import Mock, patch
        from home_runtime import Sources, Timings
        source=Sources.__new__(Sources)
        source.config={}
        source.timing=Timings()
        source.session=Mock()
        source.session.get_admin.return_value=(200,{'private':'private_test_row'})
        source.session.get_order.return_value=(200,'private_test_row')
        span={'start':'2026-12-10 00:00','end':'2026-12-10 12:26'}
        def reader(admin,q,config,*,shipping_reader,include_current_backlog):
            self.assertFalse(include_current_backlog)
            admin('/private_test_url')
            shipping_reader(q['period'])
            admin('/private_test_url')
            return 'result'
        def shipping(session,span,*,progress):
            for page in (1,2): progress(page,2)
            session.get_order('/private_test_url')
            return {}
        output=io.StringIO()
        with patch('home_runtime.time.monotonic',side_effect=range(32)), \
             patch('fc_detail_reader.collect',reader),patch('fc_dashboard.collect_shipping',shipping), \
             patch('home_runtime.admit'),patch('home_runtime.order_slot',nullcontext),redirect_stdout(output):
            self.assertEqual(source.capture(span),'result')
        self.assertNotIn('private_test',output.getvalue())
        events=list(map(json.loads,output.getvalue().splitlines()))
        self.assertEqual([e['page'] for e in events if e['event']=='order_page'],[1,2])
        self.assertEqual(set(events[-1]['seconds']),{'admin','order_pages','native_summary','attribution'})
        self.assertTrue(all(source.timing.seconds[key]>0 for key in events[-1]['seconds']))

    def test_worker_builds_three_ranges_and_readers_observe_only_whole_versions(self):
        import threading
        from home_worker import run
        from home_snapshot import read, signature
        from test_fc_dashboard import CFG, dataset
        class FakeSource:
            def summary(self, profile, dates, at):
                return dict(profile=profile, dates=dates, query={'period':{'end':at.strftime('%Y-%m-%d %H:%M')}})
            def capture(self, span):
                src = dataset([], [])
                src['coverage'].update(period=span,paid_complete=True)
                src['shipping_coverage'].update(period=span,native_summary_reconciled=True)
                return src
        class Timing:
            def log(self,*args,**kwargs):
                pass
        at = datetime.now(BJ).replace(hour=12, minute=26)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            def get():
                return read(root, dict(mode=['fc-detail'], profile=['FC27'], home=['month'],
                            anchor=[at.date().isoformat()], part=['detail']),signature(CFG),at)[1]
            ready=threading.Event()
            def probe():
                ready.set()
                return [get() for i in range(50)]
            with ThreadPoolExecutor(4) as pool:
                futures=[pool.submit(probe) for _ in range(4)]
                ready.wait(2)
                self.assertEqual(run(root,CFG,FakeSource(),Timing(),at,lambda:None), ['month','today','week'])
            seen=[v for future in futures for v in future.result()] + [get()]
            self.assertTrue(all(v['status']=='not_ready' or set(v['data'])=={'all','PS','XBOX','PC'} for v in seen))
            self.assertEqual(seen[-1]['data']['all']['source_period']['end'],at.strftime('%Y-%m-%d %H:%M'))

    def test_pricing_running_or_due_yields_before_source_admission(self):
        import sqlite3
        from home_runtime import admit, YieldSlot
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'pricing.db'
            db=sqlite3.connect(path)
            db.executescript('CREATE TABLE durable_jobs(state,due_at); CREATE TABLE resource_leases(resource);')
            at=NOW.replace(minute=26)
            admit(at,path)
            db.execute("INSERT INTO durable_jobs VALUES('queued',?)",((at+timedelta(minutes=1)).astimezone(timezone.utc).isoformat(),))
            db.commit()
            with self.assertRaisesRegex(YieldSlot,'pricing_occupied'): admit(at,path)
            with self.assertRaisesRegex(YieldSlot,'outside_window'): admit(at.replace(minute=15),path)
            db.close()

    def test_open_day_resume_and_authoritative_repair_distinguish_late_rows(self):
        from home_source import Inputs
        from test_fc_dashboard import dataset, order, ship
        day = '2026-10-11'
        at = datetime(2026,10,11,12,25,tzinfo=BJ)
        def capture(span):
            src = dataset([], [])
            src['coverage'].update(period=span, paid_complete=True)
            src['shipping_coverage'].update(period=span, native_summary_reconciled=True)
            if span['start'].endswith('00:00'):
                src['orders'] = [order(1)]
                src['shipping'] = [ship(1,at=day+' 09:00:00')]
                src['shipping_orders'] = [order(1)]
                if span['end'].endswith('19:25'):
                    src['orders'].append(order(2))
                    src['shipping'][0]['sale_total']='200'
                    src['shipping_orders'][0]['platform']='XBOX'
            return src
        with tempfile.TemporaryDirectory() as directory:
            inputs=Inputs(Path(directory),'A')
            inputs.update(day,day+' 12:25',at,capture)
            inputs.update(day,day+' 13:25',at+timedelta(hours=1),capture)
            chunks=inputs.pieces(day,day)
            self.assertEqual([x['coverage']['period']['start'] for x in chunks],[day+' 00:00',day+' 12:25'])
            changes=inputs.update(day,day+' 19:25',at+timedelta(hours=7),capture)
            self.assertEqual((changes['late'],changes['revised'],changes['removed']),(1,1,0))
            self.assertEqual(changes['membership_revised'],1)
            self.assertEqual(len(inputs.pieces(day,day)),1)

    def test_closed_and_incremental_inputs_use_native_projection_and_refuse_gaps(self):
        from home_source import project
        from test_fc_dashboard import CFG, order, ship, dataset
        from fc_dashboard import SHIPPING_MEMBERSHIP_CONTRACT
        from fc_detail_model import aggregate
        from home_snapshot import DETAIL_FILTERS
        from unittest.mock import patch
        spans = [('2026-10-11 00:00','2026-10-12 00:00'), ('2026-10-12 00:00','2026-10-12 12:31')]
        rows = [order(1), order(2, paytime='2026-10-12 09:00:00')]
        shipments = [ship(1), ship(2,'900','450','TEST2',at='2026-10-12 10:00:00')]
        pieces = []
        contract = SHIPPING_MEMBERSHIP_CONTRACT
        for i, (lo, hi) in enumerate(spans):
            src = dataset([rows[i]], [shipments[i]])
            src['coverage'].update(period={'start':lo,'end':hi}, paid_complete=True)
            src['shipping_coverage'].update(native_summary_reconciled=True, period=src['coverage']['period'],
                                            membership_contract=contract)
            pieces.append(src)
        when = {'start':spans[0][0], 'end':spans[-1][1]}
        q = dict(mode='fc-detail', profile='FC27', start='2026-10-11', end='2026-10-12', grain='day',
                 platform='all', period=when, **DETAIL_FILTERS)
        expected = dataset(rows, shipments)
        expected['coverage'].update(period=when, paid_complete=True)
        expected['shipping_coverage'].update(native_summary_reconciled=True, period=when,membership_contract=contract)
        with patch('home_source.aggregate',wraps=aggregate) as native_aggregate:
            result = project(pieces, q, CFG)
            self.assertEqual(native_aggregate.call_args.args[0]['shipping_coverage']['membership_contract'],
                             contract)
            del pieces[-1]['shipping_coverage']['membership_contract']
            unverified = project(pieces,q,CFG)
            self.assertNotIn('membership_contract',native_aggregate.call_args.args[0]['shipping_coverage'])
        for platform in ('PS','XBOX','PC'):
            dashboard=unverified[platform]['fc_dashboard']
            self.assertEqual(dashboard['platform_shipping']['reason'],'shipping_membership_unverified')
            self.assertIsNone(dashboard['platform_shipping']['assigned_gross_profit_cny'])
            self.assertIsNone(dashboard['totals']['gross_margin_pct'])
            self.assertIsNone(dashboard['totals']['gross_profit_cny'])
            self.assertEqual(dashboard['totals']['revenue_usd'],result[platform]['fc_dashboard']['totals']['revenue_usd'])
        self.assertEqual(unverified['all']['fc_dashboard']['totals'],result['all']['fc_dashboard']['totals'])
        self.assertIsNotNone(result['PC']['fc_dashboard']['platform_shipping']['assigned_gross_profit_cny'])
        for platform, detail in result.items():
            native = aggregate(expected, {**q,'platform':platform}, CFG)['fc_dashboard']
            self.assertEqual(detail['fc_dashboard']['totals'], native['totals'])
            self.assertEqual(detail['fc_dashboard'].get('platform_shipping'),native.get('platform_shipping'))
            self.assertEqual([r['gross_profit_cny'] for r in detail['fc_dashboard']['trend']],
                             [r['gross_profit_cny'] for r in native['trend']])
            self.assertNotIn('orders', detail)
        self.assertEqual(result['all']['fc_dashboard']['totals']['gross_margin_pct'], 47)
        with self.assertRaisesRegex(ValueError,'coverage_gap'):
            project(pieces[:1], q, CFG)
        pieces[1]['shipping'].append(pieces[0]['shipping'][0])
        with self.assertRaisesRegex(ValueError,'home_membership_revision_conflict'):
            project(pieces, q, CFG)
        pieces[1]['shipping_orders'].extend(pieces[0]['shipping_orders'])
        with self.assertRaisesRegex(ValueError,'home_delivery_revision_conflict'):
            project(pieces, q, CFG)
        pieces[1]['shipping'].pop()
        pieces[1]['orders'].append(pieces[0]['orders'][0])
        with self.assertRaisesRegex(ValueError,'home_paid_revision_conflict'):
            project(pieces,q,CFG)

    def test_failed_refresh_preserves_exact_period_but_denial_withholds_previous(self):
        from home_snapshot import read, selector
        from home_worker import Publications
        params = dict(mode=['fc-detail'], profile=['FC27'], home=['month'], anchor=['2026-12-10'], part=['goal'])
        with tempfile.TemporaryDirectory() as directory:
            store = Publications(Path(directory))
            key = selector('month', 'goal', NOW, 'revisionA')
            store.publish(key, {'profit': 12.35}, NOW)
            store.publish(key, {'profit': 12.36}, NOW + timedelta(minutes=1))
            store.failed(key, 'source_failed', NOW)
            result = read(directory, params, 'revisionA', NOW + timedelta(hours=2))[1]
            self.assertEqual(result['data'], {'profit': 12.36})
            self.assertTrue(result['stale'])
            self.assertEqual(read(directory, params, 'revisionB', NOW)[1]['status'], 'not_ready')
            tomorrow = NOW + timedelta(days=1)
            self.assertEqual(read(directory, params, 'revisionA', tomorrow)[0], 409)
            store.failed(key, 'denied', NOW)
            self.assertEqual(read(directory, params, 'revisionA', NOW)[0], 403)

    def test_corrupt_latest_payload_reads_previous_timestamp_and_cannot_cross_scope(self):
        from contextlib import closing
        import sqlite3
        from home_snapshot import read, selector
        from home_worker import Publications
        with tempfile.TemporaryDirectory() as temp:
            db=Publications(Path(temp))
            key=selector('week','main',NOW,'A')
            db.publish(key, {'orders':15}, NOW)
            db.publish(key, {'orders':16}, NOW+timedelta(minutes=1))
            with closing(sqlite3.connect(db.path)) as conn, conn:
                conn.execute('UPDATE snapshots SET payload=? WHERE selector=?', ('{',key))
            q=dict(mode=['fc-detail'],profile=['FC27'],home=['week'],part=['main'],anchor=['2026-12-10'])
            value=read(temp,q,'A',NOW+timedelta(hours=1))[1]
            self.assertEqual((value['data'],value['ageSeconds'],value['stale']),({'orders':15},3600,True))
            for invalid in ({**q,'refresh':['true']},{**q,'profile':['POE2']},{**q,'platform':['PC']}):
                with self.assertRaisesRegex(ValueError,'invalid_home_selection'): read(temp,invalid,'A',NOW)

    def test_stale_open_cutoff_and_new_publication_have_distinct_ages(self):
        from home_snapshot import selector, read
        from home_worker import Publications
        with tempfile.TemporaryDirectory() as directory:
            store=Publications(Path(directory))
            params=dict(mode=['fc-detail'],profile=['FC27'],home=['month'],part=['goal'],anchor=['2026-12-10'])
            payload={'query':{'period':{'end':'2026-12-10 11:05'}}}
            store.publish(selector('month','goal',NOW,'A'),payload,NOW-timedelta(minutes=5))
            value=read(directory,params,'A',NOW)[1]
            self.assertEqual((value['sourceAgeSeconds'],value['ageSeconds'],value['stale']),(4800,300,True))
            source=NOW-timedelta(minutes=90)
            data={'all':{'source_period':{'end':source.strftime('%Y-%m-%d %H:%M')}}}
            store.publish(selector('today','detail',NOW,'A'),data,NOW)
            hourly={**params,'home':['today'],'part':['detail']}
            self.assertFalse(read(directory,hourly,'A',NOW)[1]['stale'])
            self.assertTrue(read(directory,hourly,'A',NOW+timedelta(milliseconds=1))[1]['stale'])

    def test_cold_home_reads_never_submit_work_or_create_files(self):
        import home_snapshot as home
        with tempfile.TemporaryDirectory() as directory:
            service = FCDetails(None, Path(directory) / 'fc-detail')
            day = datetime.now(BJ).date().isoformat()
            params = dict(mode=['fc-detail'], profile=['FC27'], home=['today'], anchor=[day], part=['detail'])
            with ThreadPoolExecutor(8) as readers:
                results = list(readers.map(service.get, [params] * 32))
            self.assertEqual({(s, d['status']) for s, d in results}, {(200, 'not_ready')})
            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertEqual(home.periods(NOW)['week'], ('2026-12-03', '2026-12-09'))
