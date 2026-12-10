import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path.insert(0, str(SOURCE))
sys.path.append(str(Path(__file__).resolve().parent/'fixtures'))
import daily_archive as archive


class Store(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / 'private'
        self.today = date(2026, 10, 21)
        self.store = archive.Archive(self.root, lambda: self.today)
        self.store.safe(True)
        (self.root/'policy.json').write_text(json.dumps({'retentionBasis':'business_date'}))
        self.query = dict(profile='FC27', start='2026-10-20', end='2026-10-20', contractId='one')

    def test_exact_contract_checksum_source_time_and_compression(self):
        value = dict(generatedAt='2026-10-21T01:00:00+08:00', records=['fictional'] * 10000)
        version = self.store.put('summary', self.query, value)
        got = self.store.get('summary', self.query)
        self.assertEqual(got['generatedAt'], value['generatedAt'])
        self.assertEqual(got['archive']['version'], version)
        self.assertEqual(got['archive']['sourceCapturedAt'], '2026-10-20T17:00:00+00:00')
        self.assertIsNone(self.store.get('summary', dict(self.query, contractId='two')))
        path = next(self.root.rglob('*.gz'))
        self.assertLess(path.stat().st_size, len(archive.encoded(value)) / 10)
        path.write_bytes(b'corrupt')
        self.assertIsNone(self.store.get('summary', self.query))

    def test_payload_cache_reuses_verified_payload_and_detects_file_changes(self):
        value = {'records': [{'amount': 17.25}]}
        self.store.put('summary', self.query, value)
        path = next(self.root.rglob('*.gz'))
        with patch.object(archive.gzip, 'open', wraps=archive.gzip.open) as gunzip, \
             patch.object(archive.hashlib, 'sha256', wraps=archive.hashlib.sha256) as sha256:
            first = self.store.get('summary', self.query)
            self.assertEqual((gunzip.call_count, sha256.call_count), (1, 1))
            first['records'][0]['amount'] = 999
            another = archive.Archive(self.root, lambda: self.today)
            self.assertEqual(another.get('summary', self.query)['records'], value['records'])
            self.assertEqual((gunzip.call_count, sha256.call_count), (1, 1))

            info = path.stat()
            os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))
            self.assertEqual(another.get('summary', self.query)['records'], value['records'])
            self.assertEqual((gunzip.call_count, sha256.call_count), (2, 2))

            info = path.stat()
            replacement = path.with_suffix('.tmp')
            replacement.write_bytes(archive.gzip.compress(b'unverified payload', mtime=0))
            os.utime(replacement, ns=(info.st_atime_ns, info.st_mtime_ns))
            replacement.replace(path)
            self.assertIsNone(another.get('summary', self.query))
            self.assertEqual((gunzip.call_count, sha256.call_count), (3, 3))

    def test_catalog_schema_initialized_once_and_recreated_if_database_removed(self):
        statements = []
        connect = archive.sqlite3.connect

        def traced(*args, **kwargs):
            connection = connect(*args, **kwargs)
            connection.set_trace_callback(statements.append)
            return connection

        with patch.object(archive.sqlite3, 'connect', side_effect=traced), \
             patch.object(archive.os, 'chmod', wraps=archive.os.chmod) as chmod:
            for amount in range(2):
                archive.Archive(self.root, lambda: self.today).put('summary', self.query, {'amount': amount})
            self.assertEqual(sum('CREATE TABLE IF NOT EXISTS versions' in stmt for stmt in statements), 1)
            chmod.assert_called_once()
            (self.root / 'catalog.sqlite3').unlink()
            self.store.put('summary', self.query, {'amount': 2})
            self.assertEqual(sum('CREATE TABLE IF NOT EXISTS versions' in stmt for stmt in statements), 2)
            self.assertEqual(chmod.call_count, 2)
        self.assertEqual(self.store.get('summary', self.query)['amount'], 2)

    def test_today_hourly_and_outside_retention_do_not_enter_archives(self):
        for change in (dict(start='2026-10-21', end='2026-10-21'),dict(grain='hour'),dict(start='2025-10-20')):
            q = dict(self.query, **change)
            self.assertIsNone(self.store.put('summary', q, {}))
        self.assertFalse(list(self.root.rglob('*.gz')))

    def test_late_old_capture_cannot_replace_new_source(self):
        self.store.put('native', self.query, {'generatedAt':'2026-10-21T02:00:00Z','orders':5})
        self.store.put('native', self.query, {'generatedAt':'2026-10-21T01:00:00Z','orders':2})
        self.assertEqual(self.store.get('native', self.query)['orders'], 5)

    def test_calendar_month_retention_only_cleans_managed_objects(self):
        self.assertEqual(archive.cutoff(date(2026,5,31)), date(2026,2,28))
        self.assertEqual(archive.cutoff(date(2028,5,31)), date(2028,2,29))
        self.store.put('summary',dict(self.query,start='2026-08-20',end='2026-08-20'),{})
        self.store.put('summary',self.query,{})
        unrelated=self.root/'report.json';unrelated.write_text('retained')
        self.today=date(2027,9,2)
        self.assertEqual(self.store.prune()['objects'],1)
        self.assertEqual(len(list(self.root.rglob('*.gz'))),2)
        self.store.prune(False)
        self.assertEqual(len(list(self.root.rglob('*.gz'))),1)
        self.assertEqual(unrelated.read_text(),'retained')

    def test_one_year_boundary_leap_day_and_three_month_backfill_are_separate(self):
        self.assertEqual(archive.retention_cutoff(date(2028,2,29)),date(2027,2,28))
        self.assertEqual(archive.retention_cutoff(date(2027,3,31)),date(2026,3,31))
        self.assertEqual(archive.cutoff(date(2028,5,31)),date(2028,2,29))
        boundary=dict(self.query,start='2025-10-21',end='2025-10-21')
        self.assertIsNotNone(self.store.put('summary',boundary,{}))
        self.assertEqual(self.store.get('summary',boundary)['archive']['retentionMonths'],12)
        self.assertIsNone(self.store.put('summary',dict(boundary,start='2025-10-20',end='2025-10-20'),{}))
        self.assertEqual(self.store.prune()['objects'],0)
        self.today=date(2026,10,22)
        self.assertIsNone(self.store.get('summary',boundary))
        self.assertEqual(self.store.prune()['objects'],1)

    def test_real_history_candidates_keep_three_month_limit(self):
        import ast
        path=Path(__file__).resolve().parents[4]/'releases/fs-dashboard/nightly-pipeline-20261023/source/archive_jobs.py'
        node=next(n for n in ast.parse(path.read_text(encoding='utf-8')).body if isinstance(n,ast.FunctionDef) and n.name=='candidates')
        namespace=dict(date=date,timedelta=timedelta,cutoff=archive.cutoff)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(path),'exec'),namespace)
        today=date(2027,5,31)
        values=list(namespace['candidates'](today,{'FC27':None},False))
        self.assertEqual(min(v['start'] for v in values),'2027-02-28')
        self.assertEqual(max(v['end'] for v in values),'2027-05-30')
        self.assertTrue(all(v['start']==v['end'] for v in values))

    def test_private_path_cannot_follow_a_link(self):
        if os.name != 'posix': return  # Symlink creation needs a separate Windows privilege.
        link=Path(self.temp.name)/'link';link.symlink_to(self.root,target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'archive_symlink'):archive.Archive(link).get('summary',self.query)

    def test_incomplete_closed_label_is_not_full_day_evidence(self):
        q=dict(self.query,period={'start':'2026-10-20 00:00','end':'2026-10-20 03:18'})
        value=dict(status='available',query=q,profile={'primary':{'status':'available'},'supplement':{'status':'available'}})
        self.assertFalse(archive.complete_native(value))

    def test_catalog_rebinding_preserves_frozen_source_identity(self):
        q=dict(self.query,grain='day',baseSnapshotId='new')
        value={'rangeId':'source-range','baseSnapshotId':'old','resultSha256':'old-sha','archive':{},'orders':3}
        result=archive.rebind_native(value,q)
        self.assertEqual(result['archive']['sourceBaseSnapshotId'],'old')
        self.assertEqual(result['archive']['sourceResultSha256'],'old-sha')
        self.assertEqual(result['baseSnapshotId'],'new');self.assertEqual(result['orders'],3)
        self.assertNotEqual(archive.native_key(q,['FC27',1322]),archive.native_key(q,['FC27',999]))

    def test_old_business_date_is_not_extended_by_recent_collection(self):
        q=dict(self.query,start='2025-10-20',end='2025-10-20')
        self.assertIsNone(self.store.put('summary',q,dict(generatedAt='2026-10-21T01:00:00Z')))
        self.assertIsNone(self.store.get('summary',q))
        first=self.store.put('summary',self.query,dict(generatedAt='2026-10-21T01:00:00Z'))
        self.assertEqual(first,self.store.put('summary',self.query,dict(generatedAt='2026-10-21T01:00:00Z')))
        self.assertEqual(len(list(self.root.rglob('*.gz'))),1)

    def test_rpg_paid_native_key_preserves_old_archive_and_non_rpg_identity(self):
        rpg=('AION2','Aion 2',826,891,'rpg')
        q=dict(self.query,profile='AION2',grain='day')
        paid=archive.native_key(q,rpg);legacy={k:v for k,v in paid.items() if k!='adminCohort'}
        self.assertEqual(paid['contract'],'native-closed-v2')
        self.assertEqual(paid['adminCohort'],'paid-all-status-v2')
        self.store.put('native',legacy,{'orders':181})
        self.assertIsNone(self.store.get('native',paid))
        self.store.put('native',paid,{'orders':186})
        self.assertEqual(self.store.get('native',legacy)['orders'],181)
        self.assertEqual(self.store.get('native',paid)['orders'],186)
        sports=('FC27','FC27',1322,1327,'sports')
        key=archive.native_key(dict(q,profile='FC27'),sports)
        expected={k:q[k] for k in ('start','end','grain')};expected.update(profile='FC27',contract='native-closed-v2',profileDefinition=archive.hashlib.sha256(archive.encoded(sports)).hexdigest())
        self.assertEqual(key,expected)

    def test_completed_only_native_capture_cannot_seed_current_paid_archive(self):
        q=dict(self.query,profile='AION2',period=dict(start='2026-10-20 00:00',end='2026-10-21 00:00'))
        value=dict(status='available',query=q,scopeContractId='all-websites-order-primary-admin-supplement-v1',profile=dict(primary=dict(status='available'),supplement=dict(status='available',filters=dict(order_status='101'))))
        self.assertFalse(archive.complete_native(value))
        value['profile']['supplement']['filters']['order_status']=''
        self.assertTrue(archive.complete_native(value))

    def test_actual_seed_preserves_181_and_only_imports_proved_paid_186(self):
        import ast,copy
        script=Path(__file__).resolve().parents[4]/'releases/fs-dashboard/nightly-pipeline-20261023/source/archive_jobs.py'
        function=next(n for n in ast.parse(script.read_text(encoding='utf-8')).body if isinstance(n,ast.FunctionDef) and n.name=='import_existing')
        rpg=('AION2','Aion 2',826,891,'rpg')
        q=dict(self.query,profile='AION2',grain='day',period=dict(start='2026-10-20 00:00',end='2026-10-21 00:00'))
        old=dict(status='available',scopeContractId='all-websites-order-primary-admin-supplement-v1',query=q,orders=181,profile=dict(primary=dict(status='available',filters=dict(gid=826)),supplement=dict(status='available',filters=dict(order_status='101',pay_status=1))))
        selector={k:v for k,v in q.items() if k!='period'}
        legacy={k:v for k,v in archive.native_key(selector,rpg).items() if k!='adminCohort'}
        original=self.store.put('native',legacy,old)
        missing=copy.deepcopy(old);missing['profile']['supplement']['filters']={}
        paid=copy.deepcopy(old);paid.update(orders=186);paid['query']['adminCohort']='paid-all-status-v2';paid['profile']['supplement']['filters']['order_status']=''
        inputs=self.root/'seed-input';inputs.mkdir()
        for name,value in [('old',old),('missing-proof',missing),('paid',paid)]:
            (inputs/(name+'.json')).write_text(json.dumps(value),encoding='utf-8')
        namespace=dict(Path=lambda path:inputs if str(path)=='/var/lib/fs-business-ranges' else self.root/'empty',json=json,profiles=lambda:{'AION2':rpg},complete_native=archive.complete_native,native_key=archive.native_key)
        exec(compile(ast.Module(body=[function],type_ignores=[]),'actual-archive-seed','exec'),namespace)
        result=namespace['import_existing'](self.store)
        self.assertEqual(result['native'],1)
        self.assertEqual(self.store.get('native',legacy)['archive']['version'],original)
        self.assertEqual(self.store.get('native',legacy)['orders'],181)
        key=archive.native_key(paid['query'],rpg)
        self.assertEqual(self.store.get('native',key)['orders'],186)
        paid['profile']['supplement']['filters']={}
        self.assertFalse(archive.complete_native(paid))


class Consumers(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        patcher=patch.object(archive,'ROOT',self.root/'archive');patcher.start();self.addCleanup(patcher.stop)
        day=(datetime.now(archive.TZ).date()-timedelta(days=1)).isoformat()
        self.args=dict(profile='FC27',start=day,end=day)

    def test_inflight_native_range_drains_once_and_new_reader_returns_same_disk_receipt(self):
        import ast
        import hashlib
        import re
        from contextlib import nullcontext
        from threading import RLock
        path = SOURCE / 'range_api.py'
        names = {'get_range', 'get_range_live', 'publish_cache'}
        functions = [fn for fn in ast.parse(path.read_text(encoding='utf-8')).body
                     if isinstance(fn, ast.FunctionDef) and fn.name in names]
        program = compile(ast.Module(body=functions, type_ignores=[]), str(path), 'exec')
        query = dict(self.args, grain='hour', baseSnapshotId='fixture-catalog', period={})
        pool = Mock()
        def reader():
            scope = dict(CACHE=self.root, JOBS={}, STARTS=[], LOCK=RLock(), POOL=pool,
                         snapshot=lambda: {'snapshotId':'fixture-catalog'}, query=lambda params, catalog:query,
                         PROFILE_MAP={'FC27':('FC27','FC 27',1322,1327,'sports')},
                         encoded=archive.encoded, hashlib=hashlib, maintenance_admission=nullcontext,
                         os=os, time=time, json=json, re=re, datetime=datetime, timezone=timezone)
            exec(program, scope)
            def capture(q, jobid):
                scope['publish_cache'](jobid, dict(status='available', rangeId=jobid, query=q,
                        generatedAt=datetime.now(timezone.utc).isoformat(), fixtureOrders=3))
            scope['capture'] = capture
            return scope['get_range']
        params = {k:[v] for k,v in self.args.items()}
        old = reader()
        code, pending = old(params)
        self.assertEqual(code, 202)
        self.assertEqual(old(params), (202, pending))
        callback, q, jobid = pool.submit.call_args.args
        self.assertEqual(jobid, pending['rangeId'])
        callback(q, jobid)
        code, ready = old(params)
        self.assertEqual((code,ready['rangeId'],ready['fixtureOrders']), (200,jobid,3))
        self.assertEqual(reader()(params), (200,ready))
        pool.submit.assert_called_once()

    def test_summary_capture_persists_and_new_process_cache_uses_no_source(self):
        from live_summary import SummaryCache,query
        profiles={'FC27':('FC27','FC 27',1322,1327,'sports')}
        q=query({k:[v] for k,v in dict(self.args,mode='summary').items()},profiles)
        def reader(q):
            return dict(status='available',period=q['period'],capturedAt=datetime.now(timezone.utc).isoformat(),currency='USD',system='fixture',orders=3,revenueUsd=30,metrics={},dimensions={})
        old=SummaryCache(reader,reader,profiles)
        old.get(q);old.close()
        got=archive.read('summary',archive.summary_key(q))
        self.assertIsNotNone(got)
        source=Mock(side_effect=AssertionError('unexpected upstream'))
        new=SummaryCache(source,source,profiles)
        try:
            got['archive']['sourceCapturedAt']='2026-10-01T00:00:00+00:00'
            with patch.object(archive,'read',return_value=got):code,result=new.get(q)
            self.assertEqual(code,200);self.assertEqual(result['profile']['primary']['orders'],3)
            self.assertEqual(result['origin'],'dated-archive');source.assert_not_called()
        finally:new.close()

    def test_disabled_native_source_is_not_opened_by_archive(self):
        from source_snapshots import SnapshotStore
        reader=Mock(return_value={'status':'available','authoritative_fields':{'orders':{'value':3}}})
        store=SnapshotStore(self.root/'source-snapshots')
        valid=lambda value:value.get('status')=='available'
        store.get('native-statistics',self.args,reader,valid)
        reader.reset_mock()
        result=store.get('native-statistics',self.args,reader,valid)
        self.assertIn('archive',result);reader.assert_not_called()
        with self.assertRaises(PermissionError):store.get('native-statistics',self.args,reader,valid,enabled=False)
        reader.assert_not_called()

    def test_current_queue_and_price_sources_retain_existing_live_path(self):
        from source_snapshots import SnapshotStore
        with patch.object(archive,'read',side_effect=AssertionError('must not archive live queue/price')):
            source=SnapshotStore(self.root/'source-snapshots')
            for family in ('paid-detail','native-loss'):
                source.get(family,self.args,lambda:{'status':'available'},lambda value:False)

    def test_daily_financial_derivation_does_not_sum_people_or_rates(self):
        from live_summary import query
        profiles={'FC27':('FC27','FC27',1322,1327,'sports')}
        second=date.fromisoformat(self.args['end']);first=(second-timedelta(days=1)).isoformat()
        for day,orders,revenue in [(first,2,20),(self.args['end'],3,45)]:
            q=query({k:[v] for k,v in dict(self.args,start=day,end=day,mode='summary').items()},profiles)
            source=dict(status='available',period=q['period'],capturedAt=datetime.now(timezone.utc).isoformat(),system='fixture',currency='USD',normalisedScope='same',metrics={k:dict(value=v,status='available') for k,v in [('orders',orders),('revenueUsd',revenue),('pureSalesUsd',revenue),('newCustomers',5),('repeatRatePct',50),('profitMarginPct',20)]})
            source.update(admin_repeat_rate_raw='50%',native_repeat_rate={'value':50},local_repeat_rate={'value':50},effective_scope={'period':q['period']})
            value=dict(status='available',stale=False,query=q,profile=dict(primary=source,supplement=source,period=q['period']),generatedAt=source['capturedAt'],sources={k:dict(status='available',stale=False,capturedAt=source['capturedAt']) for k in ('Admin','Order')})
            archive.save('summary',archive.summary_key(q),value)
        selector=dict(archive.summary_key(q),start=first)
        result=archive.derive_summary(selector)
        self.assertEqual(result['profile']['supplement']['revenueUsd'],65)
        for field in ('admin_repeat_rate_raw','native_repeat_rate','local_repeat_rate','effective_scope'):
            self.assertNotIn(field,result['profile']['supplement'])
        self.assertEqual(result['profile']['supplement']['orders'],5)
        self.assertEqual(result['profile']['metrics']['orders']['value'],5)
        self.assertIsNone(result['profile']['supplement']['metrics']['newCustomers']['value'])
        self.assertIsNone(result['profile']['primary']['metrics']['profitMarginPct']['value'])
        self.assertEqual(result['archive']['days'],2);self.assertTrue(result['stale'])
        self.assertFalse(archive.complete_summary(result))
        self.assertIsNone(archive.derive_summary(dict(selector,start=(second-timedelta(days=2)).isoformat())))


class WholeSiteSummary(unittest.TestCase):
    def setUp(self):
        from live_summary import query
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = archive.Archive(Path(self.tmp.name)/'store', lambda: date(2026, 12, 9))
        self.day = '2026-12-07'
        params = {k: [v] for k,v in dict(mode='summary',profile='MMOEXP',start=self.day,end=self.day).items()}
        profiles = {'MMOEXP': ('MMOEXP','aggregate',0,'','mmoexp')}
        self.a, self.b = [query(params,profiles,datetime(2026,12,9,tzinfo=archive.TZ),
                                authorization_scope='actor:'+archive.hashlib.sha256(s).hexdigest())
                          for s in (b'wulv',b'fixture-two')]

    def payload(self, q, hour):
        from live_summary import key_of
        stamp = f'2026-12-08T{hour:02}:00:00+00:00'
        common = dict(status='available',period=q['period'],capturedAt=stamp)
        def metric(value,unit): return dict(value=value,unit=unit,status='available')
        scope = dict(site='all',game='all',country_code='all',period=q['period'])
        admin = dict(common,currency='USD',system='admin.p2pah.cn',endpoint='/admin/order.Order/orderStaticsDetailByEs',
                     requested_scope=scope,effective_scope=scope,normalisedScope='all-websites',
                     filters=dict(site='',game='',country_code='',order_status='',pay_status=1,time_unit=1,
                                  client='',pay_type='',cid='',discount_code='',product_type='',date=list(q['period'].values())),
                     metrics=dict(orders=metric(hour,'orders'),revenueUsd=metric(hour*3,'USD')))
        order = dict(common,currency='USD',orders=hour,revenueUsd=hour*3,metrics={'profitMarginPct':metric(-3.5,'percent')},system='order.p2pah.cn',endpoint='/stats/admin_order/index.html',normalisedScope='all-websites',
                     filters=dict(gid='0',status='',tid='',start_paytime=q['period']['start'],end_paytime=q['period']['end']))
        import business_shipping
        shipping = dict(common,currency='CNY',metrics=dict(profitCny=metric(-1,'CNY'),shippingCostCny=metric(4,'CNY'),shippingSalesCny=metric(3,'CNY')),system='order.p2pah.cn',endpoint=business_shipping.ENDPOINT,sourceContract='order-shipping-v1',
                        normalisedScope='www.mmoexp.com',filters=business_shipping.filters(q),
                        shippingSelection=business_shipping.selection(q))
        return dict(schemaVersion=1,query=q,rangeId=key_of(q),status='available',stale=False,generatedAt=stamp,
                    origin='live-cache',scopeContractId=q['contractId'],consistentPeriod=True,timezone='Asia/Shanghai',
                    profile=dict(key='MMOEXP',period=q['period'],primary=order,supplement=admin,shipping=shipping),
                    sources={s:dict(status='available',stale=False,capturedAt=stamp) for s in ('Order','Admin','Shipping')})

    def test_preview_then_publish_rebinds_legacy_readers_before_scoped_cleanup(self):
        ka,kb=map(archive.summary_key,(self.a,self.b))
        old=self.store.put('summary',ka,self.payload(self.a,1))
        middle=self.store.put('summary',ka,self.payload(self.a,2))
        newest=self.store.put('summary',kb,self.payload(self.b,5))
        excluded=self.store.put('native',ka,{'note':'native'})
        before=sorted(self.store.root.rglob('*.gz'))
        plan=self.store.reconcile_summary(self.day)
        self.assertEqual((plan['candidate'],plan['cleanable']),(newest,[]))
        self.assertEqual(sorted(self.store.root.rglob('*.gz')),before)
        published=self.store.reconcile_summary(self.day,publish=True)
        for k in (ka,kb):
            self.assertEqual(self.store.get('summary',k)['archive']['version'],published['canonical'])
        plan=self.store.reconcile_summary(self.day)
        self.assertEqual(set(plan['cleanable']),{old,middle,newest})
        self.store.reconcile_summary(self.day,clean=plan['canonical'])
        self.assertEqual(self.store.reconcile_summary(self.day)['cleanable'],[])
        self.assertEqual({p.name.split('.')[0] for p in self.store.root.rglob('*.gz')},{published['canonical'],excluded})

    def test_missing_corrupt_mixed_source_and_other_families_are_preserved(self):
        self.assertIsNone(self.store.prepare_summary(archive.summary_key(self.a)))
        ka,kb=map(archive.summary_key,(self.a,self.b))
        old=self.store.put('summary',ka,self.payload(self.a,1))
        broken=self.store.put('summary',ka,self.payload(self.a,3))
        self.store.put('summary',kb,self.payload(self.b,2))
        next(self.store.root.rglob(broken+'.json.gz')).write_bytes(b'invalid gzip')
        plan=self.store.reconcile_summary(self.day,publish=True)
        self.assertTrue(plan['blocked'])
        self.assertIsNone(plan['canonical'])
        self.assertTrue(list(self.store.root.rglob(old+'.json.gz')))
        self.assertIsNone(self.store.get('summary',ka))
        self.assertIsNotNone(self.store.get('summary',kb))

    def test_nightly_entry_publishes_once_and_reuses_without_a_second_range_request(self):
        import importlib.util
        from contextlib import ExitStack
        from live_summary import query
        job_file=SOURCE.parents[1]/'nightly-pipeline-20261023/source/archive_jobs.py'
        spec=importlib.util.spec_from_file_location('fixture_nightly_archive',job_file)
        jobs=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(jobs)
        now=datetime(2026,12,9,tzinfo=archive.TZ)
        profiles={'MMOEXP':('MMOEXP','aggregate',0,'','mmoexp')}
        params=dict(mode='summary',profile='MMOEXP',start=self.day,end=self.day)
        actor='actor:'+archive.hashlib.sha256(jobs.ARCHIVE_ACTOR.encode()).hexdigest()
        q=query({k:[v] for k,v in params.items()},profiles,now,authorization_scope=actor)
        captured=self.payload(q,4)
        with ExitStack() as stack:
            clock=stack.enter_context(patch.object(jobs,'datetime',wraps=datetime))
            clock.now.side_effect=lambda zone:now.astimezone(zone)
            for name,mock in dict(ROOT=self.store.root,Archive=lambda:self.store,profiles=lambda:profiles,
                                  candidates=lambda *args:[params],atomic=lambda path,data:path.write_bytes(archive.encoded(data))).items():
                stack.enter_context(patch.object(jobs,name,mock))
            read=stack.enter_context(patch.object(jobs,'read_route',return_value=(200,captured)))
            self.assertEqual(jobs.run_once(True,5)['completed'],1)
            self.assertEqual(jobs.run_once(False,5)['reused'],1)
            read.assert_called_once()
        got=self.store.get_summary(archive.summary_key(self.b))
        self.assertEqual(got['profile']['supplement']['metrics']['orders']['value'],4)
        self.assertEqual(len(list(self.store.root.rglob('*.gz'))),1)

    def test_source_denial_on_refresh_prevents_other_reader_replay(self):
        from live_summary import SummaryCache
        ka=archive.summary_key(self.a)
        self.store.publish_summary(ka,self.payload(self.a,1))
        denied=Mock(side_effect=PermissionError('native_denied'))
        cache=archive.RangeSummary(SummaryCache(denied,denied,{'MMOEXP':('MMOEXP','aggregate',0,'','mmoexp')},shipping_read=denied))
        with patch.object(archive,'Archive',return_value=self.store), \
             patch.object(self.store,'record_native_denial',side_effect=OSError('archive unavailable')):
            cache.get(dict(self.a,refresh=True))
            cache.close()
            with patch.object(self.store,'get_summary',side_effect=AssertionError('denied cache replay')):
                code,result=cache.get(self.b)
            self.assertEqual((code,result['error']),(403,'source_permission_denied'))

    def test_corrupt_canonical_gets_no_older_fallback_and_can_recover_from_native(self):
        ka=archive.summary_key(self.a)
        first=self.store.publish_summary(ka,self.payload(self.a,1))
        path=next(self.store.root.rglob(first+'.json.gz'))
        path.write_bytes(b'corrupt')
        self.assertIsNone(self.store.get_summary(ka))
        self.assertIsNone(self.store.prepare_summary(ka))
        self.assertEqual(self.store.reconcile_summary(self.day)['cleanable'],[])
        rebuilt=self.payload(self.a,2)
        after=datetime.now(timezone.utc).isoformat()
        rebuilt['generatedAt']=after
        for name,field in (('Admin','supplement'),('Order','primary'),('Shipping','shipping')):
            rebuilt['sources'][name]['capturedAt']=rebuilt['profile'][field]['capturedAt']=after
        version=self.store.publish_summary(ka,rebuilt)
        self.assertEqual(self.store.get_summary(ka)['archive']['version'],version)
        self.assertTrue(path.exists())

    def test_both_denied_cadences_recover_through_authorized_native_route_after_restart(self):
        f=self.route_and_jobs()
        f.denied=True
        ka=archive.summary_key(self.a)
        self.store.publish_summary(ka,self.payload(self.a,1))
        self.assertEqual(f.route(f.jobs.ARCHIVE_ACTOR,refresh='true')[0],403)
        f.cache=f.restart()
        code,body=f.route(f.jobs.ARCHIVE_ACTOR)
        self.assertEqual(code,403)
        self.assertNotIn('profile',body)
        for daily in (True,False):self.assertEqual(f.jobs.run_once(daily,5)['completed'],0)
        calls=f.read.call_count
        for daily in (True,False):self.assertEqual(f.jobs.run_once(daily,5)['completed'],0)
        self.assertEqual(f.read.call_count,calls)
        f.now+=timedelta(minutes=11)
        f.denied=False
        f.hour=6
        before=len(f.sources)
        self.assertEqual(f.jobs.run_once(True,5)['completed'],1)
        self.assertEqual(f.read.call_args.args[0]['refresh'],'true')
        calls=f.read.call_count
        self.assertEqual(f.jobs.run_once(False,5)['reused'],1)
        self.assertEqual(f.read.call_count,calls)
        self.assertCountEqual(f.sources[before:],['supplement','primary','shipping'])
        self.assertEqual(self.store.get_summary(archive.summary_key(self.b))['profile']['supplement']['metrics']['orders']['value'],6)

    def route_and_jobs(self):
        """Exercise the authenticated selector, cache, and scheduler against this private archive."""
        import ast,importlib.util
        from contextlib import ExitStack
        from types import SimpleNamespace
        from live_summary import SummaryCache,query
        import live_summary
        path=SOURCE.parents[1]/'nightly-pipeline-20261023/source/archive_jobs.py'
        spec=importlib.util.spec_from_file_location('fixture_refresh_jobs',path)
        jobs=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(jobs)
        profiles={'MMOEXP':('MMOEXP','aggregate',0,'','mmoexp')}
        f=SimpleNamespace(jobs=jobs,hour=2,denied=False,now=datetime(2026,12,9,8,tzinfo=timezone.utc),sources=[])
        params=dict(profile='MMOEXP',mode='summary',start=self.day,end=self.day)
        stack=ExitStack()
        self.addCleanup(stack.close)
        for module in (archive,live_summary,jobs):
            clock=stack.enter_context(patch.object(module,'datetime',wraps=datetime))
            clock.now.side_effect=lambda zone:f.now.astimezone(zone)
        timer=stack.enter_context(patch.object(jobs,'time',wraps=time))
        timer.time.side_effect=lambda:f.now.timestamp()
        stack.enter_context(patch.object(archive,'Archive',return_value=self.store))
        for name,val in dict(ROOT=self.store.root,Archive=lambda:self.store,profiles=lambda:profiles,candidates=lambda *a:[params],
                             atomic=lambda p,v:p.write_bytes(archive.encoded(v))).items():
            stack.enter_context(patch.object(jobs,name,val))
        def native(field,q):
            f.sources.append(field)
            if f.denied:raise PermissionError('fixture_native_denied')
            record=self.payload(q,f.hour)['profile'][field]
            record['capturedAt']=f.now.isoformat()
            return record
        class Pool:
            def submit(self,fn,*args):fn(*args)
        def service(wrap=True):
            cache=SummaryCache(lambda q:native('supplement',q),lambda q:native('primary',q),profiles,
                               shipping_read=lambda q:native('shipping',q),clock=lambda:f.now.timestamp())
            cache.close()
            cache.pools={name:Pool() for name in cache.readers}
            return archive.RangeSummary(cache) if wrap else cache
        f.cache=service()
        tree=ast.parse((SOURCE/'range_api.py').read_text(encoding='utf-8'))
        route=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='get_range')
        env=dict(hashlib=archive.hashlib,PROFILE_MAP=profiles,summary_query=query,USERS=None)
        exec(compile(ast.Module(body=[route],type_ignores=[]),'actual-range-route','exec'),env)
        def get(p,actor):
            env['SUMMARY']=f.cache
            return env['get_range']({k:[v] for k,v in p.items()},summary_actor=actor)
        f.route=lambda actor,**extra:get(dict(params,**extra),actor)
        f.read=stack.enter_context(patch.object(jobs,'read_route',side_effect=lambda p,*args,**kw:get(p,jobs.ARCHIVE_ACTOR)))
        f.restart=service
        return f

    def test_management_same_reader_keeps_closed_day_projection_across_cutover(self):
        import importlib.util
        from urllib.parse import parse_qs, urlsplit
        directory = SOURCE.parents[1] / 'management-november-20261103/source'
        spec = importlib.util.spec_from_file_location('fixture_management_facts', directory/'management_facts.py')
        facts = importlib.util.module_from_spec(spec)
        with patch.object(sys, 'path', [str(directory),*sys.path]):
            spec.loader.exec_module(facts)
        f = self.route_and_jobs()
        selector = archive.summary_key(self.b)
        self.store.put('summary', selector, self.payload(self.b, 4))
        def read(path):
            url = urlsplit(path)
            self.assertEqual(url.path, '/dashboard/fs-home/range.json')
            params = {k:v[0] for k,v in parse_qs(url.query).items()}
            code, body = f.route('fixture-two', **params)
            self.assertEqual(body['query']['authorization_scope'], selector['authorization_scope'])
            return dict(http_status=code, body=body)
        def projection():
            return facts.read_query(read, 'MMOEXP', self.day, self.day, time.monotonic()+1,
                                    sleep=Mock(side_effect=AssertionError('unexpected retry')))
        before = projection()
        self.assertEqual((before['status'],before['values']['ord'],before['values']['rev']), ('available',4,12))
        self.store.reconcile_summary(self.day, publish=True)
        self.assertEqual(projection(), before)
        self.assertEqual(f.sources, [])

    def test_range_adapter_keeps_pending_source_reads_and_range_id(self):
        f=self.route_and_jobs()
        native=f.restart(False)
        queued=[]
        class Queue:
            def submit(self,fn,*args):queued.append((fn,args))
        native.pools={name:Queue() for name in native.readers}
        f.cache=native
        code,pending=f.route('fixture-two')
        self.assertEqual((code,len(queued)),(202,3))
        f.cache=archive.RangeSummary(native)
        self.assertIs(f.cache.pools,native.pools)
        self.assertIs(f.cache.entries,native.entries)
        code,again=f.route('fixture-two')
        self.assertEqual((code,again['rangeId'],len(queued)),(202,pending['rangeId'],3))
        for fn,args in queued:fn(*args)
        code,ready=f.route('fixture-two')
        self.assertEqual((code,ready['rangeId'],len(f.sources),len(queued)),(200,pending['rangeId'],3,3))

    def test_refresh_survives_restart_and_natural_writer_publishes_without_source_request(self):
        f=self.route_and_jobs()
        ka=archive.summary_key(self.a)
        old=self.store.publish_summary(ka,self.payload(self.a,1))
        code,new=f.route('fixture-two',refresh='true')
        self.assertEqual((code,new['profile']['supplement']['metrics']['orders']['value']),(200,2))
        self.assertEqual(self.store.get_summary(ka)['archive']['version'],old)
        f.cache=f.restart()
        for actor in ('fixture-two','fixture-another'):
            code,ordinary=f.route(actor)
            self.assertEqual((code,ordinary['profile']['supplement']['metrics']['orders']['value']),(200,2))
            self.assertEqual(ordinary['query']['authorization_scope'],'actor:'+archive.hashlib.sha256(actor.encode()).hexdigest())
        self.assertEqual(f.jobs.run_once(False,5)['reused'],1)
        self.assertNotEqual(self.store.get_summary(ka)['archive']['version'],old)
        self.assertEqual(len(list(self.store.root.rglob('*.gz'))),1)
        self.assertEqual((f.read.call_count,len(f.sources)),(0,3))

    def test_reader_spanning_refresh_publication_observes_the_correction(self):
        f=self.route_and_jobs()
        ka=archive.summary_key(self.a)
        self.store.publish_summary(ka,self.payload(self.a,1))
        f.route('fixture-two',refresh='true')
        read=self.store.refreshed_summary
        def publish_before_handoff_lookup(selector,current):
            self.store.publish_refreshes(time.monotonic()+5,set())
            return read(selector,current)
        with patch.object(self.store,'refreshed_summary',side_effect=publish_before_handoff_lookup):
            code,body=f.route('fixture-another')
        self.assertEqual((code,body['profile']['supplement']['metrics']['orders']['value']),(200,2))
        self.assertEqual(len(f.sources),3)

    def test_same_time_conflicting_refreshes_wait_for_newer_native_evidence(self):
        ka=archive.summary_key(self.a)
        old=self.store.publish_summary(ka,self.payload(self.a,1))
        self.store.stage_refresh(ka,self.payload(self.a,2))
        other=self.payload(self.b,2)
        other['profile']['supplement']['metrics']['orders']['value']=9
        self.store.stage_refresh(archive.summary_key(self.b),other)
        self.store.publish_refreshes(time.monotonic()+5,set())
        self.assertEqual(self.store.refreshed_summary(ka,self.store.get_summary(ka))['archive']['version'],old)
        self.store.stage_refresh(ka,self.payload(self.a,3))
        self.store.publish_refreshes(time.monotonic()+5,set())
        self.assertNotEqual(self.store.get_summary(ka)['archive']['version'],old)

    def test_damaged_or_denied_refresh_handoff_preserves_current_version(self):
        from contextlib import closing
        f=self.route_and_jobs()
        ka=archive.summary_key(self.a)
        old=self.store.publish_summary(ka,self.payload(self.a,1))
        f.route('fixture-two',refresh='true')
        with closing(self.store.database(True)) as db,db:
            db.execute('UPDATE summary_refresh SET body=? WHERE day=?',(b'damaged',self.day))
        self.assertEqual(f.route('fixture-another')[1]['profile']['supplement']['metrics']['orders']['value'],1)
        self.assertEqual(f.jobs.run_once(False,5)['reused'],1)
        self.assertEqual(self.store.get_summary(ka)['archive']['version'],old)
        f.now+=timedelta(minutes=1)
        f.route('fixture-two',refresh='true')
        self.store.record_native_denial(self.day,observed=f.now)
        f.denied=True
        f.cache=f.restart()
        self.assertEqual(f.route('fixture-another')[0],403)
        self.assertEqual(f.jobs.run_once(True,5)['completed'],0)
        self.assertEqual(self.store.get('summary',archive.whole_site_key(self.day))['archive']['version'],old)

    def test_corrupt_archive_with_older_warm_cache_requests_new_sources_after_backoff(self):
        f=self.route_and_jobs()
        ka=archive.summary_key(self.a)
        code,warm=f.route(f.jobs.ARCHIVE_ACTOR,refresh='true')
        self.assertEqual(code,200)
        f.now+=timedelta(minutes=1)
        old=self.store.publish_summary(ka,warm)
        damaged=next(self.store.root.rglob(old+'.json.gz'))
        damaged.write_bytes(b'corrupt archive evidence')
        first=f.jobs.run_once(False,5)
        self.assertTrue(first['missing'][0]['retryable'])
        self.assertEqual(f.jobs.run_once(False,5)['completed'],0)
        self.assertEqual((f.read.call_count,len(f.sources)),(1,3))
        f.hour=7
        f.now+=timedelta(minutes=11)
        self.assertEqual(f.jobs.run_once(False,5)['completed'],1)
        self.assertEqual(f.read.call_args.args[0].get('refresh'),'true')
        self.assertEqual(self.store.get_summary(ka)['profile']['supplement']['metrics']['orders']['value'],7)
        self.assertEqual((len(f.sources),damaged.read_bytes()),(6,b'corrupt archive evidence'))

    def test_reauthorized_new_day_with_only_filtered_archives_publishes_canonical(self):
        ka=archive.summary_key(self.a)
        self.store.put('summary',dict(ka,admin_site='266'),{'filtered':True})
        observed=datetime(2026,12,8,1,tzinfo=timezone.utc)
        self.store.record_native_denial(self.day,observed=observed)
        self.store.publish_summary(ka,self.payload(self.a,3))
        self.assertIsNotNone(self.store.get_summary(archive.summary_key(self.b)))

    def test_denial_keeps_newest_observation_per_scope(self):
        observed=datetime(2026,12,8,1,tzinfo=timezone.utc)
        for minutes in (1,5,3,5):
            self.store.record_native_denial(self.day,observed=observed+timedelta(minutes=minutes))
        self.assertEqual(self.store.native_denial(self.day),observed+timedelta(minutes=5))

    def test_competing_writers_and_stale_cleanup_preview(self):
        from concurrent.futures import ThreadPoolExecutor
        ka=archive.summary_key(self.a)
        self.store.put('summary',ka,self.payload(self.a,1))
        plan=self.store.reconcile_summary(self.day,publish=True)
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures=[pool.submit(self.store.publish_summary,ka,self.payload(self.a,h)) for h in (3,5,4)]
            for f in futures: f.result()
        got=self.store.get_summary(ka)
        self.assertEqual(got['profile']['supplement']['metrics']['orders']['value'],5)
        with self.assertRaisesRegex(ValueError,'preview_changed'):
            self.store.reconcile_summary(self.day,clean=plan['canonical'])
        self.store.reconcile_summary(self.day,clean=got['archive']['version'])
        self.assertEqual(len(list(self.store.root.rglob('*.gz'))),1)

    def test_no_eligible_archive_never_seeds_or_cleans_filtered_family(self):
        k=dict(archive.summary_key(self.a),country_code='GB')
        self.store.put('summary',k,{'unrelated':True})
        preview=self.store.reconcile_summary(self.day,publish=True)
        self.assertEqual((preview['canonical'],preview['cleanable']),(None,[]))
        self.assertTrue(self.store.get('summary',k)['unrelated'])

    def test_filtered_and_private_projections_never_become_shared_candidates(self):
        ka=archive.summary_key(self.a)
        for q in (dict(ka,admin_site='266'),dict(ka,profit_site='all'),dict(ka,country_code='GB'),
                  dict(ka,profit_basis='shipping'),dict(ka,profile='FC27'),dict(ka,payment='card'),
                  dict(ka,grain='hour'),dict(ka,end='2026-12-08'),dict(ka,authorization_scope='internal-service')):
            with self.subTest(q=q),self.assertRaises(ValueError):
                self.store.publish_summary(q,self.payload(self.a,1))
        bad=self.payload(self.a,1)
        bad['profile']['supplement']['local_repeat_rate']={'value':47,'publication_id':'reader-only'}
        self.store.put('summary',ka,bad)
        plan=self.store.reconcile_summary(self.day,publish=True)
        self.assertTrue(plan['blocked'])
        self.assertIsNone(self.store.get_summary(archive.summary_key(self.b)))

    def test_legacy_cutover_is_explicit_and_scheduler_alias_keeps_range_derivation(self):
        ka,kb=map(archive.summary_key,(self.a,self.b))
        self.store.put('summary',kb,self.payload(self.b,4))
        self.assertIsNone(self.store.prepare_summary(ka))
        self.store.publish_summary(ka,self.payload(self.a,3))
        self.assertIsNone(self.store.reconcile_summary(self.day)['canonical'])
        self.assertEqual(self.store.get('summary',kb)['profile']['supplement']['metrics']['orders']['value'],4)
        # Also cover a migrated day on which the scheduler never had a legacy pointer.
        plan=self.store.reconcile_summary(self.day,publish=True)
        from contextlib import closing
        with closing(self.store.database(True)) as db, db:
            db.execute('DELETE FROM latest WHERE key=?',(self.store.identity('summary',ka),))
        self.assertEqual(self.store.prepare_summary(ka)['archive']['version'],plan['canonical'])
        self.assertEqual(self.store.get('summary',ka)['archive']['version'],plan['canonical'])
        with self.assertRaises(ValueError):self.store.prepare_summary(kb)

    def test_conflicting_retired_revision_and_incomplete_metrics_cannot_be_cleaned(self):
        ka=archive.summary_key(self.a)
        original=self.payload(self.a,1)
        self.store.put('summary',ka,original)
        conflict=self.payload(self.a,1)
        conflict['profile']['supplement']['metrics']['orders']['value']=12
        self.store.put('summary',ka,conflict)
        self.store.put('summary',ka,self.payload(self.a,4))
        self.assertTrue(self.store.reconcile_summary(self.day,publish=True)['blocked'])
        for source,name in (('supplement','orders'),('supplement','revenueUsd'),('primary','profitMarginPct'),
                            ('shipping','profitCny'),('shipping','shippingSalesCny'),('shipping','shippingCostCny')):
            incomplete=self.payload(self.a,6)
            incomplete['profile'][source]['metrics'].pop(name)
            with self.subTest(name=name),self.assertRaises(ValueError):
                self.store.publish_summary(ka,incomplete)

    def test_rereads_changed_pointer_and_recovers_retirement_after_committed_write(self):
        ka=archive.summary_key(self.a)
        first=self.store.publish_summary(ka,self.payload(self.a,1))
        old_read=self.store._object
        def switch_during_read(row):
            if row['version']==first:
                with patch.object(self.store,'_object',side_effect=old_read):
                    self.store.publish_summary(ka,self.payload(self.a,3))
            return old_read(row)
        with patch.object(self.store,'_object',side_effect=switch_during_read):
            got=self.store.get_summary(ka)
        self.assertEqual(got['profile']['supplement']['metrics']['orders']['value'],3)
        with patch.object(self.store,'_finish_summary_cleanup',side_effect=OSError('interrupted after commit')):
            with self.assertRaises(OSError):self.store.publish_summary(ka,self.payload(self.a,5))
        self.store.publish_summary(ka,self.payload(self.a,5))
        self.assertEqual(len(list(self.store.root.rglob('*.gz'))),1)

    def test_metric_units_missing_and_real_zero_are_distinct(self):
        ka=archive.summary_key(self.a)
        current=self.store.publish_summary(ka,self.payload(self.a,1))
        for source,metric,change in (
                ('supplement','orders',{'value':True}),('supplement','revenueUsd',{'unit':'CNY'}),
                ('primary','profitMarginPct',{'status':'not_provided','value':None}),
                ('shipping','shippingSalesCny',{'status':'unavailable','value':None})):
            incomplete=self.payload(self.a,4)
            incomplete['profile'][source]['metrics'][metric].update(change)
            with self.subTest(metric=metric),self.assertRaises(ValueError):
                self.store.publish_summary(ka,incomplete)
            self.assertEqual(self.store.get_summary(ka)['archive']['version'],current)
        empty=self.payload(self.a,5)
        p=empty['profile']
        for field in ('orders','revenueUsd'):p['supplement']['metrics'][field]['value']=0
        p['primary'].update(orders=0,revenueUsd=0)
        p['primary']['metrics']['profitMarginPct'].update(status='not_applicable',value=None)
        for metric in p['shipping']['metrics'].values():metric['value']=0
        self.store.publish_summary(ka,empty)
        self.assertEqual(self.store.get_summary(ka)['profile']['shipping']['metrics']['profitCny']['value'],0)

    def test_dangling_actor_pointer_keeps_original_bytes(self):
        from contextlib import closing
        ka,kb=map(archive.summary_key,(self.a,self.b))
        self.store.put('summary',ka,self.payload(self.a,1))
        self.store.put('summary',kb,self.payload(self.b,2))
        with closing(self.store.database(True)) as db, db:
            db.execute('UPDATE latest SET version=? WHERE key=?',('f'*64,self.store.identity('summary',ka)))
        plan=self.store.reconcile_summary(self.day,publish=True)
        self.assertTrue(plan['blocked'])
        self.assertIsNone(plan['canonical'])
        self.assertEqual((len(list(self.store.root.rglob('*.gz'))),plan['cleanable']),(2,[]))
        with self.assertRaisesRegex(ValueError,'head_unconfirmed'):
            self.store.publish_summary(ka,self.payload(self.a,4))
        self.assertTrue(self.store.reconcile_summary(self.day)['blocked'])

    def test_authorized_range_derives_complete_shared_days_without_reader_writes(self):
        from live_summary import SummaryCache
        import copy
        for day in ('2026-12-06',self.day):
            q=copy.deepcopy(self.a)
            q.update(start=day,end=day,period=dict(start=day+' 00:00',end=(date.fromisoformat(day)+timedelta(days=1)).isoformat()+' 00:00'))
            self.store.publish_summary(archive.summary_key(q),self.payload(q,2))
        readq=dict(self.b,start='2026-12-06',period=dict(start='2026-12-06 00:00',end='2026-12-08 00:00'))
        cache=SummaryCache(Mock(),Mock(),{})
        self.addCleanup(cache.close)
        with patch.object(archive,'Archive',return_value=self.store),patch.object(cache,'get_live',return_value=(202,{'status':'pending'})):
            code,body=cache.get(readq)
            self.assertEqual((code,body['archive']['read'],body['archive']['days']),(200,'derived_daily_financials',2))
            self.assertEqual(body['query']['authorization_scope'],self.b['authorization_scope'])
            self.assertEqual(cache.get(dict(readq,admin_site='266'))[0],202)
        self.assertIsNone(self.store.get('summary',archive.summary_key(self.b)))

    def test_proven_other_key_with_a_corrupt_latest_cannot_block_target(self):
        ka=archive.summary_key(self.a)
        self.store.put('summary',ka,self.payload(self.a,1))
        other=dict(ka,admin_site='266')
        self.store.put('summary',other,dict(generatedAt='2026-12-08T03:00:00Z'))
        broken=self.store.put('summary',other,dict(generatedAt='2026-12-08T04:00:00Z'))
        path=next(self.store.root.rglob(broken+'.json.gz'))
        path.write_bytes(b'damaged')
        self.assertTrue(self.store.reconcile_summary(self.day,publish=True)['canonical'])
        self.assertTrue(path.exists())

    def test_incomparable_source_clocks_protect_all_generations(self):
        ka,kb=map(archive.summary_key,(self.a,self.b))
        self.store.put('summary',ka,self.payload(self.a,3))
        other=self.payload(self.b,5)
        stamp=self.payload(self.b,2)['generatedAt']
        other['profile']['shipping']['capturedAt']=other['sources']['Shipping']['capturedAt']=stamp
        self.store.put('summary',kb,other)
        plan=self.store.reconcile_summary(self.day,publish=True)
        self.assertTrue(plan['blocked'])
        self.assertEqual(len(list(self.store.root.rglob('*.gz'))),2)

    def test_authenticated_route_reads_shared_copy_and_keeps_local_projection_per_reader(self):
        import ast
        from threading import RLock
        from live_summary import SummaryCache,query
        ka=archive.summary_key(self.a)
        self.store.publish_summary(ka,self.payload(self.a,6))
        tree=ast.parse((SOURCE/'range_api.py').read_text(encoding='utf-8'))
        route=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='get_range')
        cache=archive.RangeSummary(SummaryCache(Mock(),Mock(),{'MMOEXP':('MMOEXP','aggregate',0,'','mmoexp')}))
        self.addCleanup(cache.close)
        service=Mock()
        env=dict(hashlib=archive.hashlib,SUMMARY=cache,PROFILE_MAP=cache.profiles,
                 summary_query=lambda params,profiles,**kw:query(params,profiles,datetime(2026,12,9,tzinfo=archive.TZ),**kw),
                 USERS=service,LOCAL_REPEAT_CACHE={},LOCAL_REPEAT_LOCK=RLock())
        exec(compile(ast.Module(body=[route],type_ignores=[]),'actual-range-route','exec'),env)
        params={k:[v] for k,v in dict(mode='summary',profile='MMOEXP',start=self.day,end=self.day).items()}
        instant=datetime(2026,12,9,tzinfo=archive.TZ)
        with patch.object(archive,'Archive',return_value=self.store), patch.object(archive,'datetime',wraps=datetime) as clock, \
             patch.object(cache,'get_live',side_effect=AssertionError('unexpected source read')):
            clock.now.return_value=instant
            for actor in ('fixture-one','fixture-two'):
                code,body=env['get_range'](params,summary_actor=actor)
                self.assertEqual((code,body['profile']['supplement']['local_repeat_rate']['reason']),(200,'main_site_required'))
                self.assertEqual(body['query']['authorization_scope'],'actor:'+archive.hashlib.sha256(actor.encode()).hexdigest())
            with self.assertRaises(ValueError):
                env['get_range'](dict(params,authorization_scope=[archive.SUMMARY_WRITER]),summary_actor='fixture-one')
            archive.save('summary',ka,self.payload(self.a,7))
            self.assertEqual(self.store.get('summary',ka)['profile']['supplement']['metrics']['orders']['value'],6)

    def test_newest_three_source_capture_is_replayed_under_each_reader_identity(self):
        from live_summary import key_of
        for hour in (2,4,3):
            self.store.publish_summary(archive.summary_key(self.a),self.payload(self.a,hour))
        for q in (self.a,self.b):
            got = self.store.get_summary(archive.summary_key(q))
            self.assertEqual(got['profile']['supplement']['metrics']['orders']['value'],4)
            self.assertEqual((got['query'],got['rangeId']),(q,key_of(q)))
        self.assertIsNone(self.store.get_summary(archive.summary_key(dict(self.b,admin_site='266'))))
        self.assertEqual(len(list(self.store.root.rglob('*.gz'))),1)


if __name__=='__main__':unittest.main()
