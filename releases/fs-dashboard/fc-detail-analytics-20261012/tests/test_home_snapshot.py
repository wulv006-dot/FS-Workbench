import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path.insert(0, str(SOURCE))
from fc_detail import FCDetails
from home_day_repair_cases import DayRepairTests, ReceiptMigrationTests  # Included in the existing offline pr-fast group.

BJ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 10, 12, 25, tzinfo=BJ)


def offline_order_response(case):
    """Exercise the native Order parser against an offline transport."""
    from unittest.mock import MagicMock, Mock
    from urllib.error import HTTPError
    from order_http import OrderHTTP
    if case == 'login_form':
        return OrderHTTP(lambda path, timeout: ('https://order.p2pah.cn'+path,b'<form><input type="password" name="password"></form>'))
    if case in ('login_redirect_302','login_redirect_307'):
        pool = MagicMock()
        response = pool.get.return_value.__enter__.return_value
        response.status_code = int(case[-3:])
        response.headers = {'Location':'/login.html'}
        return OrderHTTP.from_order_session(pool)
    error = TimeoutError() if case == 'timeout' else HTTPError('offline',case,'',{},None)
    return OrderHTTP(Mock(side_effect=error))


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
             patch('home_runtime.admit',return_value=float('inf')),patch('home_runtime.range_idle'),patch('home_runtime.signal'), \
             patch('home_runtime.order_slot',nullcontext),redirect_stdout(output):
            self.assertEqual(source.capture(span),'result')
        self.assertNotIn('private_test',output.getvalue())
        events=list(map(json.loads,output.getvalue().splitlines()))
        self.assertEqual([e['page'] for e in events if e['event']=='order_page'],[1,2])
        self.assertEqual(set(events[-1]['seconds']),{'admin','order_pages','native_summary','attribution'})
        self.assertTrue(all(source.timing.seconds[key]>0 for key in events[-1]['seconds']))

    def test_native_retry_stops_at_cutoff_and_token_rotation_omits_query(self):
        import importlib.util
        import io
        from contextlib import redirect_stdout
        from unittest.mock import Mock, patch
        from home_runtime import Sources, Timings, YieldSlot, guard_transport
        spec = importlib.util.spec_from_file_location('home_sales_test',SOURCE.parents[3]/'shared_backend_session/sales_auth.py')
        sales = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,fs_order_client=Mock(),requests=Mock(),urllib3=Mock()):
            spec.loader.exec_module(sales)
        session = sales.Session.__new__(sales.Session)
        session.token = None
        session.order = Mock()
        session.admin = Mock()
        session.admin.get.side_effect = lambda *a,**kw:session.admin.send(*a,**kw)
        transport = session.admin.send
        guard_transport(session.admin)
        source = Sources.__new__(Sources)
        source.session, source.config, source.timing = session, {}, Timings()
        def collect(admin,*args,**kwargs):
            return admin('/fixture?order=synthetic-order-private')
        window = [49]
        attempts = []
        def send(*args,**kwargs):
            attempts.append(window[0])
            window[0] = 50
            raise TimeoutError('test')
        def guard():
            if window[0] >= 50: raise YieldSlot('outside_window')
            return float('inf')
        res = io.StringIO()
        with patch('fc_detail_reader.collect',collect),patch('home_runtime.signal'),patch('home_runtime.range_idle'),patch('home_runtime.admit',guard), \
             patch.object(sales.time,'sleep'),redirect_stdout(res):
            transport.side_effect = send
            with self.assertRaisesRegex(YieldSlot,'outside_window'):
                source.capture({})
            self.assertEqual(attempts,[49])
            window[0] = 30
            with patch.object(sales,'admin_token_from_service',return_value=('private-token','')), \
                 patch.object(session,'_get_admin_once',side_effect=[(401,{}),(200,{'code':1})]):
                self.assertEqual(source.capture({})[0],200)
        self.assertNotIn('synthetic-order-private',res.getvalue())
        self.assertNotIn('private-token',res.getvalue())

    def test_failed_page_records_elapsed_time_and_result(self):
        import io
        import json
        from contextlib import nullcontext, redirect_stdout
        from unittest.mock import Mock, patch
        from home_runtime import Sources, Timings
        source = Sources.__new__(Sources)
        source.session,source.config,source.timing = Mock(),{},Timings()
        now = [0.]
        def consume(admin,q,config,*,shipping_reader,**kw):
            return shipping_reader(q['period'])
        def fail(session,span,*,progress):
            now[0] += 12
            raise OSError('synthetic-private')
        out = io.StringIO()
        with patch('fc_detail_reader.collect',consume),patch('fc_dashboard.collect_shipping',fail), \
             patch('home_runtime.time.monotonic',side_effect=lambda:now[0]),patch('home_runtime.order_slot',nullcontext), \
             patch('home_runtime.signal'),patch('home_runtime.range_idle'),patch('home_runtime.admit',return_value=float('inf')),redirect_stdout(out):
            with self.assertRaises(OSError): source.capture({})
        pages = [ev for ev in map(json.loads,out.getvalue().splitlines()) if ev['event']=='order_page']
        self.assertEqual(pages,[dict(event='order_page',page=1,pages=None,outcome='failed',seconds=12.)])
        self.assertEqual(source.timing.seconds['order_pages'],12.)
        self.assertNotIn('synthetic-private',out.getvalue())

    def test_release_waits_for_old_page_and_both_queues_then_drains_worker_before_rollback(self):
        import hashlib
        import importlib.util
        import io
        import json
        from threading import RLock
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        from home_snapshot import legacy_pending
        from home_runtime import priority_watch, YieldSlot
        spec = importlib.util.spec_from_file_location('cutover',SOURCE.parent/'home-deploy/home_release.py')
        cutover = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cutover)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old,new = b'legacy fixture',b'read-only fixture'
            page = root/cutover.HOME_PAGE.as_posix().lstrip('/')
            page.parent.mkdir(parents=True)
            page.write_bytes(old)
            manifest = json.dumps(dict(files=[dict(target=cutover.HOME_PAGE.as_posix(),
                                      sha256=hashlib.sha256(new).hexdigest())])).encode()
            (root/'manifest.json').write_bytes(manifest)
            approved = hashlib.sha256(manifest).hexdigest()
            details = SimpleNamespace(lock=RLock(),jobs={'day':{'state':'pending','phase':'reading'}})
            summary = SimpleNamespace(lock=RLock(),entries={'scope':{'Admin':{'state':'pending','phase':'queued'}}})
            def health(*args,**kwargs):
                return io.BytesIO(json.dumps(dict(ok=True,homeLegacyPending=legacy_pending(details,summary))).encode())
            with patch.object(cutover,'UI_SHA',approved),patch.object(cutover,'urlopen',health), \
                 patch.object(cutover.subprocess,'run') as systemctl,patch.object(cutover,'unit_state',return_value='active'):
                with self.assertRaisesRegex(ValueError,'read_only_home_not_installed'): cutover.arm_timer(root,approved,root=root)
                page.write_bytes(new)
                with self.assertRaisesRegex(ValueError,'legacy_range_jobs'): cutover.arm_timer(root,approved,root=root)
                details.jobs.clear()
                with self.assertRaisesRegex(ValueError,'legacy_range_jobs'): cutover.arm_timer(root,approved,root=root)
                systemctl.assert_not_called()
                summary.entries.clear()
                cutover.arm_timer(root,approved,root=root)
                self.assertEqual([c.args[0][1:] for c in systemctl.call_args_list],
                                 [['enable',cutover.TIMER],['start',cutover.TIMER]])
            with patch('home_runtime.urlopen',health),patch('home_runtime.admit',return_value=float('inf')),patch('home_runtime.signal') as alarm:
                with self.assertRaisesRegex(YieldSlot,'legacy_range_busy'),priority_watch():
                    details.jobs['old-tab']={'state':'pending'}
                    alarm.signal.call_args.args[1]()
            states=iter(('inactive','activating','active','inactive'))
            with patch.object(cutover.subprocess,'run') as systemctl,patch.object(cutover,'unit_state',side_effect=states), \
                 patch.object(cutover.subprocess,'check_output',side_effect=[
                     '42 fs-home-precompute.service start waiting','','','']), \
                 patch.object(cutover.time,'sleep',side_effect=lambda _:self.assertEqual(page.read_bytes(),new)) as wait:
                cutover.disarm_timer()
                self.assertEqual(wait.call_count,3)
                self.assertEqual([c.args[0][1:] for c in systemctl.call_args_list],
                                 [['stop',cutover.TIMER],['disable',cutover.TIMER]])
            page.write_bytes(old)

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
                src['shipping_coverage'].update(period=span,native_summary_reconciled=True,
                    native_shipping_sales_cny=0,native_cost_cny=0,native_transactions=0,detail_shipping_rows=0)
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
        import json
        from unittest.mock import Mock, patch
        from home_runtime import admit, guard_transport, priority_watch, YieldSlot
        from contextlib import nullcontext
        import socket
        pricing = SOURCE.parents[3]/'releases/fc-coins/fc-pricing-v3-20261026/source'
        sys.path.insert(0,str(pricing))
        self.addCleanup(sys.path.remove,str(pricing))
        from fc_pricing_v3 import runtime, scheduler
        from fc_pricing_v3.ledger import Ledger
        from fc_pricing_v3.dispatch import CURVE_WRITE_PROTOCOL
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'pricing.db'
            at = NOW.replace(minute=26).astimezone(timezone.utc)
            ledger = Ledger(path)
            plan = dict(plan_id='plan', revision=1, state='ACTIVE', mode='smart', generation='g',
                        starts_at='2026-11-05T08:43:09+08:00',smart_started_at='2026-11-11T00:36:56+08:00',
                        smart_strategy_version='market-anchor-v1',write_protocol=CURVE_WRITE_PROTOCOL,
                        last_cycle_at='2026-12-10T11:15:00+08:00',resources=['base:PC'],resume_count=1)
            ledger.put('metadata','generation',{'id':'g'})
            ledger.put('pricing_plans','plan',plan)
            with ledger.transaction() as db:
                db.execute("INSERT INTO plan_ownership VALUES ('base:PC','plan',1,'g')")
            pool = Mock()
            transport = pool.send
            guard_transport(pool)
            lanes = {k:Mock() for k in ('collection','control','observation','outcomes')}
            with patch('home_runtime.admit',lambda:admit(at,path)),patch.object(scheduler,'ledger',return_value=ledger), \
                 patch.object(scheduler,'clock',return_value=at),patch.object(scheduler,'export_shadow_snapshot'), \
                 patch.object(runtime,'write_json'),patch('automation_policy.load_policy',return_value={'interval_minutes':60}):
                with self.assertRaisesRegex(YieldSlot,'pricing_cycle_unconfirmed'): pool.send()
                scheduler.tick(lanes,{})
                lanes['collection'].submit.assert_called_once()
                with self.assertRaisesRegex(YieldSlot,'pricing_occupied'): pool.send()
                transport.assert_not_called()
                with ledger.connect() as db:
                    job = dict(db.execute("SELECT * FROM durable_jobs WHERE kind='cycle'").fetchone())
                self.assertEqual(datetime.fromisoformat(json.loads(job['body'])['scheduled_at']), at.replace(minute=15))
                with patch.object(scheduler,'cycle',return_value={'status':'NO_PRICE_CHANGE','write_performed':False}), \
                     patch('fc_pricing_v3.weekly_ladder.run'):
                    scheduler.run_job(job)
                with ledger.transaction() as db:
                    db.execute("UPDATE durable_jobs SET state='done' WHERE kind IN ('outcomes','daily')")
                pool.send()
                transport.assert_called_once()
                ledger.enqueue('reconcile','test-due',at+timedelta(minutes=1),{})
                with self.assertRaisesRegex(YieldSlot,'pricing_occupied'): pool.send()
                with self.assertRaisesRegex(YieldSlot,'outside_window'): admit(at.replace(minute=50),path)
                with ledger.transaction() as db:
                    db.execute("UPDATE durable_jobs SET state='done' WHERE id='test-due'")
                first, second = socket.socketpair()
                # Linux uses the actual alarm interrupting recv. Windows dispatches the
                # registered callback after the same scheduler/transport events.
                alarm = patch('home_runtime.signal') if sys.platform=='win32' else nullcontext(None)
                with first, second, alarm as signals, patch('home_runtime.range_idle'):
                    first.settimeout(4)
                    def inflight():
                        second.sendall(b'x')
                        self.assertEqual(first.recv(1),b'x')
                        ledger.put('operations','original',dict(operation_id='original',status='UNKNOWN'))
                        with self.assertRaisesRegex(YieldSlot,'pricing_occupied'): admit(at,path)
                        scheduler.tick(lanes,{})
                        lanes['control'].submit.assert_called_once()
                        if signals:
                            signals.signal.call_args.args[1]()
                        first.recv(1)
                    transport.side_effect = inflight
                    with self.assertRaisesRegex(YieldSlot,'pricing_occupied'), priority_watch():
                        pool.send()

    def test_partial_platform_takeover_publishes_after_each_active_natural_cycle(self):
        import json
        from unittest.mock import Mock, patch
        from home_runtime import admit, YieldSlot
        from home_snapshot import read, signature
        from home_worker import run
        from test_fc_dashboard import CFG, dataset
        pricing = SOURCE.parents[3]/'releases/fc-coins/fc-pricing-v3-20261026/source'
        sys.path.insert(0,str(pricing))
        self.addCleanup(sys.path.remove,str(pricing))
        from fc_pricing_v3 import runtime, scheduler
        from fc_pricing_v3.dispatch import CURVE_WRITE_PROTOCOL
        from fc_pricing_v3.financial import FINANCIAL_CONTRACT_VERSION
        from fc_pricing_v3.ledger import Ledger
        source = Mock()
        def capture(span):
            ds = dataset([],[])
            ds['coverage'].update(period=span,paid_complete=True)
            ds['shipping_coverage'].update(period=span,native_summary_reconciled=True)
            return ds
        source.capture.side_effect = capture
        source.summary.side_effect = lambda p,ds,t: {'query':{'period':{'end':t.strftime('%Y-%m-%d %H:%M')}}}
        start = NOW.replace(minute=26)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'pricing.db'
            home = Path(tmp)/'home'
            ledger = Ledger(path)
            plan = dict(plan_id='old-pair',revision=1,state='ACTIVE',mode='smart',generation='g',
                        starts_at='2026-11-05T08:43:09+08:00',smart_started_at='2026-11-11T00:36:56+08:00',
                        smart_strategy_version='market-anchor-v1',write_protocol=CURVE_WRITE_PROTOCOL,
                        last_cycle_at='2026-12-10T11:15:00+08:00',resources=['base:PS','base:PC'],resume_count=1)
            ledger.put('metadata','generation',{'id':'g'})
            ledger.put('pricing_plans','old-pair',plan)
            with ledger.transaction() as db:
                db.executemany("INSERT INTO plan_ownership VALUES (?,'old-pair',1,'g')",[(r,) for r in plan['resources']])
            ledger.put('pricing_plans','plan',dict(plan,plan_id='plan',state='DRAFT',ends_at=None,resources=['base:PC'],
                       takeover_owners={'base:PC':['old-pair',1,'g']},financial_contract_version=FINANCIAL_CONTRACT_VERSION))
            ledger.activate_plan('plan',now=start)
            self.assertEqual([p['plan_id'] for p in ledger.active_plans()],['plan'])
            lanes = {k:Mock() for k in ('collection','control','observation','outcomes')}
            for delta in (1,2):
                at = start+timedelta(hours=delta)
                def build():
                    guard = lambda:admit(at,path)
                    guard()
                    with patch('home_worker.datetime') as clock:
                        clock.now.return_value = at
                        return run(home,CFG,source,Mock(),at,guard)
                with patch.object(scheduler,'ledger',return_value=ledger),patch.object(scheduler,'clock',return_value=at), \
                     patch.object(scheduler,'export_shadow_snapshot'),patch.object(runtime,'write_json'), \
                     patch('automation_policy.load_policy',return_value={'interval_minutes':60}):
                    source.reset_mock()
                    with self.assertRaises(YieldSlot): build()
                    scheduler.tick(lanes,{})
                    with self.assertRaisesRegex(YieldSlot,'pricing_occupied'): build()
                    source.capture.assert_not_called()
                    source.summary.assert_not_called()
                    with ledger.connect() as db:
                        job = dict(db.execute("SELECT * FROM durable_jobs WHERE kind='cycle' AND state='running'").fetchone())
                    self.assertEqual(json.loads(job['body'])['plan_id'],'plan')
                    with patch.object(scheduler,'cycle',return_value={'status':'NO_PRICE_CHANGE','write_performed':False}), \
                         patch('fc_pricing_v3.weekly_ladder.run'):
                        scheduler.run_job(job)
                    with ledger.transaction() as db:
                        db.execute("UPDATE durable_jobs SET state='done' WHERE kind IN ('outcomes','daily')")
                    self.assertIn('today',build())
                    status,body = read(home,dict(mode=['fc-detail'],profile=['FC27'],home=['today'],part=['detail'],
                                                 anchor=[at.date().isoformat()]),signature(CFG),at)
                    self.assertEqual((status,body['status'],body['sourceCutoff']),(200,'available',at.strftime('%Y-%m-%d %H:%M')))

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

    def test_week_rebuilds_after_interruption_and_cross_site_revision_uses_native_id(self):
        from unittest.mock import Mock, patch
        from home_runtime import YieldSlot
        from home_worker import Publications, run
        from home_snapshot import read, signature
        from test_fc_dashboard import CFG, dataset, order, ship
        at = NOW.replace(minute=26)
        changed = False
        source = Mock()
        source.summary.return_value = {'query':{'period':{'end':'2026-12-10 12:26'}}}
        def capture(span):
            row = (ship(7,sale='105',cost='80',source='www.test.com',at='2026-12-09 10:00:00')
                   if changed else ship(7,sale='100',cost='80',at='2026-12-05 10:00:00'))
            present = span['start'] <= row['trade_at'][:16] < span['end']
            ds = dataset([], [row] if present else [])
            ds['shipping_orders'] = [order(1,site=141 if changed else 266)] if present else []
            ds['coverage'].update(period=span,paid_complete=True)
            ds['shipping_coverage'].update(period=span,native_summary_reconciled=True,
                native_shipping_sales_cny=int(row['sale_total']) if present else 0,native_cost_cny=80 if present else 0,
                native_transactions=int(present),detail_shipping_rows=int(present))
            return ds
        source.capture.side_effect = capture
        old_publish = Publications.publish
        def interrupt(store,key,data,when,**kw):
            import json
            spec = json.loads(key)
            if spec['period']=='week' and spec['part']=='detail':
                raise YieldSlot('outside_window')
            old_publish(store,key,data,when,**kw)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run(root, CFG, source, Mock(), at-timedelta(days=1), lambda:None)
            changed = True
            source.capture.reset_mock()
            with patch.object(Publications,'publish',interrupt), self.assertRaises(YieldSlot):
                run(root, CFG, source, Mock(), at, lambda:None)
            week = {'start':'2026-12-03 00:00','end':'2026-12-10 00:00'}
            captures = [call.args[0] for call in source.capture.call_args_list]
            self.assertNotIn(week,captures)
            for d in (5,9):
                self.assertIn(dict(start=f'2026-12-{d:02d} 00:00',end=f'2026-12-{d+1:02d} 00:00'),captures)
            def fail_week(span):
                if span == week: raise OSError('native_range_unavailable')
                return capture(span)
            source.capture.side_effect = fail_week
            next_at = at+timedelta(hours=1)
            run(root, CFG, source, Mock(), next_at, lambda:None)
            def view(period):
                return read(root,dict(mode=['fc-detail'],profile=['FC27'],part=['detail'],home=[period],
                                      anchor=[at.date().isoformat()]),signature(CFG),next_at)[1]
            self.assertIsNone(view('week')['failure'])
            source.capture.reset_mock()
            source.capture.side_effect = capture
            next_at += timedelta(hours=1)
            run(root, CFG, source, Mock(), next_at, lambda:None)
            spans = [call.args[0] for call in source.capture.call_args_list]
            self.assertNotIn(week,spans)
            self.assertFalse(any(s['start'][:10] < s['end'][:10] and
                                 s['start'][:10] >= '2026-12-03' and s != week for s in spans))
            for period in ('week','month'):
                data = view(period)['data']
                self.assertEqual(data['all']['fc_dashboard']['totals']['gross_profit_cny'],25)
                self.assertEqual(data['PC']['fc_dashboard']['platform_shipping']['assigned_gross_profit_cny'],25)
            source.capture.reset_mock()
            run(root, CFG, source, Mock(), next_at, lambda:None)
            source.capture.assert_not_called()

    def test_native_order_403_withdraws_cached_summary_and_transient_error_keeps_cutoff(self):
        import sqlite3
        from contextlib import closing
        from unittest.mock import Mock, patch
        from home_runtime import Sources
        from home_worker import run
        from home_snapshot import read, selector, signature
        from test_fc_dashboard import CFG, dataset
        root = SOURCE.parents[3]
        paths = [root/'order_global_session_20261021',root/'fs_transaction_snapshot_20260930',
                 root/'releases/fs-dashboard/shipping-profit-20261024/source']
        for path in paths:
            sys.path.insert(0,str(path))
            self.addCleanup(sys.path.remove,str(path))
        from order_http import OrderHTTP
        upstream = Sources.__new__(Sources)
        upstream.session = Mock()
        source = Mock()
        def capture(span):
            ds = dataset([],[])
            ds['coverage'].update(period=span,paid_complete=True)
            ds['shipping_coverage'].update(period=span,native_summary_reconciled=True)
            return ds
        source.capture.side_effect = capture
        def summary(profile,dates,at):
            return {'query':{'period':{'end':at.strftime('%Y-%m-%d %H:%M')}}}
        at = NOW.replace(minute=26)
        def native(profile,dates,when):
            return upstream.order_call('', '', [dict(key='range',gid='1322',start=dates[0]+' 00:00',
                                                     end=dates[1]+' 12:26')],210)
        for case in (503,'timeout',401,403,'login_redirect_302','login_redirect_307','login_form'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp, patch('home_runtime.admit'):
                home = Path(tmp)
                source.summary.side_effect = summary
                run(home,CFG,source,Mock(),at-timedelta(minutes=1),lambda:None)
                run(home,CFG,source,Mock(),at,lambda:None)
                queries = {(period,part):dict(mode=['fc-detail'],profile=['FC27'],home=[period],part=[part],
                                              anchor=[at.date().isoformat()]) for period,part in
                           [('month','goal'),('month','main'),('week','main'),('yesterday','main')]}
                previous = {key:read(home,q,signature(CFG),at)[1] for key,q in queries.items()}
                source.summary.side_effect = native
                reader = offline_order_response(case)
                with patch.dict(sys.modules,fs_order_client=Mock()),patch.object(OrderHTTP,'from_order_session',return_value=reader):
                    run(home,CFG,source,Mock(),at+timedelta(hours=1),lambda:None)
                for (period,part), q in queries.items():
                    status,result = read(home,q,signature(CFG),at+timedelta(hours=1))
                    if case in (401,403):
                        self.assertEqual((status,result),(403,{'status':'denied'}))
                    elif str(case).startswith('login_'):
                        self.assertEqual((status,result),(403,{'status':'denied','reason':'order_login_lost'}))
                    else:
                        self.assertEqual(status,200)
                        self.assertEqual(result['sourceCutoff'],previous[period,part]['sourceCutoff'])
                        self.assertEqual(result['data'],previous[period,part]['data'])
                        if period == 'month': self.assertTrue(result['stale'])
                    if status == 403:
                        with closing(sqlite3.connect(home/'published.sqlite3')) as db:
                            row = db.execute('SELECT payload,previous FROM snapshots WHERE selector=?',
                                             (selector(period,part,at,signature(CFG)),)).fetchone()
                        self.assertEqual(row,(None,None))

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

    def test_range_archive_upgrade_preserves_first_read_and_next_worker_uses_old_partitions(self):
        import hashlib
        from contextlib import closing
        import sqlite3
        from unittest.mock import Mock, patch
        import home_snapshot, home_worker
        from home_source import Inputs
        from test_fc_dashboard import CFG, dataset
        # The installed #1544 digest includes the full live_summary.py bytes. Model the
        # release layout: development packages keep the signed files in separate directories.
        summary=(SOURCE.parents[1]/'dashboard-refresh-20261025/source/live_summary.py').read_bytes().replace(b'\r\n',b'\n')
        self.assertEqual(hashlib.sha256(summary).hexdigest(),'9e29045940c33ac2e43ee34efdd4881d1c8a6c5acea92ea4befc564f75c841c8')
        now=NOW.replace(minute=26)
        class Source:
            def __init__(self):self.days,self.summaries=[],[]
            def summary(self,profile,dates,at):
                self.summaries.append((profile,dates))
                return dict(query={'period':{'end':at.strftime('%Y-%m-%d %H:%M')}},fixture=7)
            def capture(self,span):
                self.days.append(dict(span))
                src=dataset([],[])
                src['coverage'].update(period=span,paid_complete=True)
                src['shipping_coverage'].update(period=span,native_summary_reconciled=True,
                    native_shipping_sales_cny=0,native_cost_cny=0,native_transactions=0,detail_shipping_rows=0)
                return src
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); runtime=root/'runtime';runtime.mkdir()
            for p in SOURCE.glob('*.py'):
                (runtime/p.name).write_bytes(p.read_bytes().replace(b'\r\n',b'\n'))
            (runtime/'live_summary.py').write_bytes(summary)
            home=root/'fc-home'
            reader=FCDetails(None,root/'fc-detail',config=CFG)
            def first_reads():
                periods={'detail':('today','week','month'),'main':('yesterday','week','month'),'goal':('month',)}
                return {(period,part):reader.get(dict(mode=['fc-detail'],profile=['FC27'],home=[period],
                                                       part=[part],anchor=[now.date().isoformat()]))
                        for part,names in periods.items() for period in names}
            def sealed():
                with closing(sqlite3.connect((home/'inputs.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
                    return db.execute('SELECT * FROM days WHERE day<? ORDER BY day',(now.date().isoformat(),)).fetchall()
            with patch.object(home_snapshot,'__file__',str(runtime/'home_snapshot.py')), \
                 patch.object(home_snapshot,'datetime',wraps=datetime) as reader_clock, \
                 patch('home_closed_store.datetime',wraps=datetime) as closed_clock, \
                 patch.object(home_worker,'datetime',wraps=datetime) as worker_clock:
                reader_clock.now.side_effect=closed_clock.now.side_effect=worker_clock.now.side_effect=lambda zone:now.astimezone(zone)
                source=Source()
                home_worker.run(home,CFG,source,Mock(),now,lambda:None)
                before=first_reads()
                self.assertEqual(len(before),7)
                self.assertTrue(all(code==200 and row['status']=='available' for code,row in before.values()))
                revision=home_snapshot.signature(CFG)
                old_days=sealed()
                self.assertEqual([r[0] for r in old_days],['2026-12-%02d'%d for d in range(1,10)])
                for name in ('range_api.py','daily_archive.py'):
                    (runtime/name).write_bytes((SOURCE.parents[1]/'dashboard-refresh-20261025/source'/name).read_bytes())
                (runtime/'archive_jobs.py').write_bytes((SOURCE.parents[1]/'nightly-pipeline-20261023/source/archive_jobs.py').read_bytes())
                source.days.clear();source.summaries.clear()
                self.assertEqual(home_snapshot.signature(CFG),revision)
                self.assertEqual(first_reads(),before)
                self.assertEqual((source.days,source.summaries),([],[]))
                now+=timedelta(hours=1)
                completed=home_worker.run(home,CFG,source,Mock(),now,lambda:None)
                self.assertEqual(completed,['month','today'])
                self.assertEqual(source.days,[{'start':'2026-12-10 12:26','end':'2026-12-10 13:26'}])
                self.assertEqual(len(source.summaries),2)  # The two ordinary open-month summaries.
                self.assertEqual(sealed(),old_days)
                self.assertEqual(len(Inputs(home,revision).watermarks()),10)
                self.assertTrue(all(code==200 and row['status']=='available' for code,row in first_reads().values()))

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
