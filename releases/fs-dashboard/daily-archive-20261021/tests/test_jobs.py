import ast
from collections import OrderedDict
from concurrent.futures import Future
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, RLock, Thread
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))
import archive_jobs as jobs
import daily_archive as archive


def functions(path,names,namespace):
    tree=ast.parse((SOURCE/path).read_text(encoding='utf-8'))
    tree.body=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
    exec(compile(tree,str(path),'exec'),namespace)
    return namespace


def range_symbols(*names, **namespace):
    path = SOURCE / 'range_api.py'
    tree = ast.parse(path.read_text(encoding='utf-8'))
    tree.body = [node for node in tree.body if
                 getattr(node, 'name', None) in names or
                 isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in names
                                                      for target in node.targets)]
    exec(compile(tree, str(path), 'exec'), namespace)
    return namespace


class Jobs(unittest.TestCase):
    def test_range_reply_logs_disconnected_client_once(self):
        namespace = range_symbols('Handler', BaseHTTPRequestHandler=BaseHTTPRequestHandler, logging=logging)
        for method, error in (('end_headers', BrokenPipeError), ('write', ConnectionResetError)):
            with self.subTest(method=method):
                connection = SimpleNamespace(send_response=Mock(), send_header=Mock(),
                                             close_connection=False, command='GET',
                                             end_headers=Mock(), wfile=SimpleNamespace(write=Mock()))
                target = connection.wfile if method == 'write' else connection
                getattr(target, method).side_effect = error()
                with self.assertLogs(level='WARNING') as log:
                    namespace['Handler'].reply(connection, 200, b'test')
                self.assertTrue(connection.close_connection)
                self.assertEqual(1, len(log.output))
                self.assertIn(error.__name__, log.output[0])

    def test_profit_worker_lrus_are_bounded_and_keep_leased_and_pending_workers(self):
        env = range_symbols('ProfitWorkers', 'RS_PROFITS', 'SHIPPING_PROFITS',
                            OrderedDict=OrderedDict, Lock=Lock, contextmanager=contextmanager)

        def build():
            return SimpleNamespace(lock=RLock(), jobs={})

        for name in ('RS_PROFITS', 'SHIPPING_PROFITS'):
            workers = env[name]
            with self.subTest(name=name), workers.lease(0, build) as leased:
                with workers.lease(1, build) as pending:
                    pending.jobs['query'] = {'finished': None}
                for key in range(2, 200):
                    with workers.lease(key, build) as worker:
                        self.assertIsNotNone(worker)
                        self.assertLessEqual(len(workers.entries), 64)
                self.assertEqual(list(workers.entries), [0, 1, *range(138, 200)])
                with workers.lease(0, build) as again:
                    self.assertIs(again, leased)
                self.assertIs(workers.entries[1], pending)
                self.assertEqual(next(reversed(workers.entries)), 0)

    def test_range_pruning_runs_periodically_without_the_request_lock(self):
        with tempfile.TemporaryDirectory() as temp:
            request_lock = RLock()
            clock = Mock(side_effect=[50, 349, 350])

            def check_lock():
                def other_request():
                    with request_lock:
                        pass
                thread = Thread(target=other_request, daemon=True)
                thread.start()
                thread.join(1)
                self.assertFalse(thread.is_alive())

            prune = Mock(side_effect=check_lock)
            env = range_symbols('publish_cache', 'NEXT_CACHE_PRUNE', CACHE=Path(temp), LOCK=request_lock,
                                CACHE_FILES_LOCK=Lock(), JOBS={}, time=SimpleNamespace(monotonic=clock),
                                os=os, hashlib=hashlib, encoded=archive.encoded,
                                logging=logging, prune_cache=prune)
            with patch.object(archive, 'complete_native', return_value=False):
                for job_id in ('a', 'b', 'c'):
                    env['publish_cache'](job_id, {'status': 'available'})
                    self.assertTrue((Path(temp) / (job_id + '.json')).is_file())
            self.assertEqual(prune.call_count, 2)

    def test_range_http11_framing_timeout_and_request_lifecycle(self):
        env = range_symbols('Handler', 'RangeHTTPServer', BaseHTTPRequestHandler=BaseHTTPRequestHandler,
                            ThreadingHTTPServer=ThreadingHTTPServer, encoded=archive.encoded, logging=logging,
                            urlsplit=urlsplit, CONVERSATION_PREFIX='/conversation',
                            CUSTOMER_TRACKING=None, USERS=None, USERS_ERROR=None)
        timeouts = []

        class Handler(env['Handler']):
            def setup(self):
                super().setup()
                timeouts.append(self.connection.gettimeout())

        with env['RangeHTTPServer'](('127.0.0.1', 0), Handler) as server:
            self.assertEqual(server.request_queue_size, 128)
            self.assertTrue(server.daemon_threads)
            thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
            thread.start()
            try:
                with closing(HTTPConnection(*server.server_address, timeout=2)) as client:
                    for _ in range(2):
                        client.request('GET', '/health')
                        response = client.getresponse()
                        self.assertEqual((response.version, response.status), (11, 200))
                        self.assertEqual(len(response.read()), int(response.getheader('Content-Length')))
                        self.assertFalse(response.will_close)
                    self.assertEqual(timeouts, [45])
                    client.request('GET', '/health', body=b'unused')
                    response = client.getresponse()
                    self.assertTrue(response.will_close)
                    self.assertTrue(response.read())
                    client.request('POST', '/health', body=b'unused')
                    response = client.getresponse()
                    self.assertEqual(response.status, 405)
                    self.assertTrue(response.will_close)
                    self.assertEqual(len(response.read()), int(response.getheader('Content-Length')))
                    client.request('HEAD', '/health')
                    response = client.getresponse()
                    self.assertEqual(response.status, 501)
                    self.assertEqual(response.read(), b'')
            finally:
                server.shutdown()
                thread.join()

    def test_active_live_orders_preserve_auth_status_and_revocation_before_source(self):
        import io

        verify = Mock()
        operation = Mock()
        cookie = 'MMOEXP_AUTH=fixture'

        def get_live_orders(query, actor, run_source):
            self.assertEqual(actor, 'verified-actor')
            try:
                return run_source(operation, 10)
            except PermissionError:
                return 403, {'error':'scope_denied'}

        env = range_symbols('Handler', BaseHTTPRequestHandler=BaseHTTPRequestHandler, urlsplit=urlsplit,
                            parse_qs=parse_qs, date=date, json=json, re=re, CONVERSATION_PREFIX='/conversation',
                            LIVE_ADMIN=SimpleNamespace(run=lambda operation, timeout: operation()),
                            verify_live_session=verify, get_live_orders=get_live_orders, private_live_body=lambda raw: {})
        for method in ('GET', 'POST'):
            with self.subTest(method=method):
                reply = Mock()
                query = '?site_id=266&game_id=1327&start=2026-10-29&end_exclusive=2026-10-30' if method == 'GET' else ''
                handler = SimpleNamespace(path='/users/live-orders'+query, reply=reply,
                    headers={'Cookie':cookie, 'X-Auth-User':'forged', 'Content-Type':'application/json',
                             'Sec-Fetch-Site':'same-origin', 'Content-Length':'2'},
                    rfile=io.BytesIO(b'{}'), connection=SimpleNamespace(settimeout=Mock()))
                dispatch = getattr(env['Handler'], 'do_'+method)
                for status, error in ((401, 'session_denied'), (403, 'session_denied'), (429, 'session_denied'),
                                      (503, 'session_unavailable')):
                    verify.return_value = (status, None)
                    dispatch(handler)
                    reply.assert_called_with(status, {'error':error})
                verify.reset_mock()
                verify.side_effect = [(200, 'verified-actor'), (403, None)]
                dispatch(handler)
                self.assertEqual([call.args for call in verify.call_args_list], [(cookie,), (cookie,)])
                operation.assert_not_called()
                reply.assert_called_with(403, {'error':'scope_denied'})
                verify.side_effect = None
        auth_path = SOURCE.parents[1] / 'tiered-data-access-20261101' / 'source' / 'admin_live_session.py'
        tree = ast.parse(auth_path.read_text(encoding='utf-8'))
        slot = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                    and any(isinstance(target, ast.Name) and target.id == '_SLOT' for target in node.targets))
        self.assertEqual(ast.unparse(slot), 'threading.BoundedSemaphore(1)')

    def test_busy_marketing_does_not_prevent_independent_business_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);marketing=dict(profile='marketing',start='2026-10-20',end='2026-10-20')
            business=dict(marketing,profile='FC27',mode='summary')
            with patch.object(jobs,'ROOT',root),patch.object(jobs,'Archive',return_value=archive.Archive(root)),patch.object(jobs,'profiles',return_value={'FC27':('FC27','FC27',1322,1327,'sports')}),patch.object(jobs,'candidates',return_value=iter([marketing,business])),patch.object(jobs,'atomic',side_effect=lambda p,v:p.write_bytes(archive.encoded(v))),patch.object(jobs,'complete_summary',return_value=True),patch.object(jobs,'read_route',side_effect=[(429,{'status':'busy'}),(200,{})]) as read:
                result=jobs.run_once(True,5)
                self.assertEqual(result['completed'],1);self.assertEqual(result['reason'],'busy')
                self.assertEqual([c.args[1] for c in read.call_args_list],[8935,8931])

    def test_gateway_failure_keeps_first_request_and_retries_with_fresh_attempt_time(self):
        from urllib.error import HTTPError
        with patch.object(jobs,'build_opener') as opener:
            opener.return_value.open.side_effect=HTTPError('http://127.0.0.1',502,'fixture',{},None)
            self.assertEqual(jobs.read_route({})[0],502)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);args=dict(profile='marketing',start='2026-10-20',end='2026-10-20')
            key=__import__('hashlib').sha256(archive.encoded({'cadence':'daily','query':args})).hexdigest()
            prior=dict(query=args,status='unavailable',requestedAt='2026-10-01T00:00:00+00:00',failures=2,retryAfter=0)
            (root/'scheduler-state.json').write_bytes(archive.encoded({key:prior}))
            with patch.object(jobs,'ROOT',root),patch.object(jobs,'Archive',return_value=archive.Archive(root)),patch.object(jobs,'profiles',return_value={}),patch.object(jobs,'candidates',return_value=iter([args])),patch.object(jobs,'atomic',side_effect=lambda p,v:p.write_bytes(archive.encoded(v))),patch.object(jobs,'read_route',return_value=(502,{'status':'unavailable'})):
                self.assertEqual(jobs.run_once(True,5)['completed'],0)
            state=__import__('json').loads((root/'scheduler-state.json').read_text())[key]
            self.assertEqual(state['requestedAt'],prior['requestedAt']);self.assertEqual(state['failures'],3)
            self.assertGreater(state['attemptStartedAt'],state['requestedAt'])

    def test_temporary_local_route_failure_is_a_deferred_read_receipt(self):
        from urllib.error import URLError
        with patch.object(jobs,'build_opener') as opener:
            opener.return_value.open.side_effect=URLError(ConnectionRefusedError('fixture'))
            code,result=jobs.read_route({'mode':'catalog'})
            self.assertEqual(code,503);self.assertEqual(result['reason'],'local_route_temporarily_unavailable')

    def test_history_cache_hit_cannot_satisfy_todays_traffic_correction(self):
        class Clock:
            fromisoformat=datetime.fromisoformat
            @staticmethod
            def now(tz):return datetime(2026,10,22,1,tzinfo=archive.TZ).astimezone(tz)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);args=dict(profile='marketing',start='2026-10-20',end='2026-10-20')
            with patch.object(jobs,'datetime',Clock),patch.object(jobs,'ROOT',root),patch.object(jobs,'Archive',return_value=archive.Archive(root)),patch.object(jobs,'profiles',return_value={}),patch.object(jobs,'candidates',side_effect=lambda *a:iter([args])),patch.object(jobs,'atomic',side_effect=lambda p,v:p.write_bytes(archive.encoded(v))),patch.object(jobs,'read_route',side_effect=[(200,{'status':'available','generatedAt':'2026-10-01T00:00:00Z'}),(503,{'status':'unavailable'})]) as read:
                self.assertEqual(jobs.run_once(False,5)['completed'],1)
                self.assertEqual(jobs.run_once(True,5)['completed'],0)
                self.assertEqual(read.call_count,2)

    def test_daily_presets_exclude_today_and_history_stops_at_september(self):
        profiles={'FC27':('FC27','FC27',1322,1327,'sports')}
        daily=list(jobs.candidates(date(2026,10,22),profiles,True))
        self.assertEqual([(r['start'],r['end']) for r in daily if r.get('mode')=='summary'],
            [('2026-10-21','2026-10-21'),('2026-10-15','2026-10-21'),('2026-09-22','2026-10-21')])
        history=list(jobs.candidates(date(2026,10,22),profiles,False))
        self.assertEqual(min(r['start'] for r in history),'2026-09-01')
        self.assertEqual(max(r['end'] for r in history),'2026-10-21')
        self.assertEqual(min(r['start'] for r in jobs.candidates(date(2027,1,22),profiles,False)),'2026-10-22')

    def test_busy_source_defers_and_persists_original_request(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);store=archive.Archive(root)
            args=dict(mode='summary',profile='FC27',start='2026-10-20',end='2026-10-20')
            def atomic(path,value):path.write_bytes(archive.encoded(value))
            with patch.object(jobs,'ROOT',root),patch.object(jobs,'Archive',return_value=store),patch.object(jobs,'profiles',return_value={'FC27':('FC27','FC27',1322,1327,'sports')}),patch.object(jobs,'candidates',return_value=iter([args])),patch.object(jobs,'atomic',side_effect=atomic),patch.object(jobs,'read_route',return_value=(429,{'status':'busy'})) as read:
                result=jobs.run_once(True,5)
                self.assertEqual(result['reason'],'busy');self.assertEqual(read.call_count,1)
                state=list(__import__('json').loads((root/'scheduler-state.json').read_text()).values())[0]
                self.assertEqual(state['query'],args);self.assertTrue(state['requestedAt'])
                self.assertGreater(state['retryAfter'],0)
                (root/'scheduler-state.json').unlink()
                with patch.object(jobs,'candidates',return_value=iter([args])),patch.object(jobs,'read_route',return_value=(200,{'status':'available','archive':{'refreshDeferred':True}})) as deferred:
                    self.assertEqual(jobs.run_once(True,5)['reason'],'busy')
                    self.assertEqual(deferred.call_count,1)

    def test_marketing_archive_returns_immediately_while_busy(self):
        from threading import RLock
        value={'status':'available','archive':{'sourceCapturedAt':'2026-10-01T00:00:00Z'}}
        future=Future()
        ns=functions('marketing_range_api.py',{'query','traffic_maturity'},dict(date=date,datetime=datetime,timedelta=timedelta,timezone=timezone,SHANGHAI=archive.TZ,
            time=__import__('time'),POOL=Mock(submit=Mock()),LOCK=RLock(),JOBS={},BUSY=future,validate=Mock(),cached=Mock(return_value=value),ttl=lambda _:86400,run=Mock(),run_links=Mock()))
        day=(datetime.now(archive.TZ).date()-timedelta(days=1)).isoformat()
        code,result=ns['query'](day,day)
        self.assertEqual(code,200);self.assertTrue(result['archive']['refreshDeferred'])
        ns['POOL'].submit.assert_not_called()
        value['archive'].pop('refreshDeferred')
        value['archive']['sourceCapturedAt']='2026-10-10T00:00:00Z'
        code,result=ns['query']('2026-10-01','2026-10-01')
        self.assertEqual(code,200);self.assertNotIn('refreshDeferred',result['archive'])
        ns['POOL'].submit.assert_not_called()

    def test_marketing_warmup_covers_five_late_days_before_fixed_business_reads(self):
        values=list(jobs.candidates(date(2026,10,22),{'FC27':()},True))
        self.assertEqual([(q['start'],q['end']) for q in values[:5]],[(f'2026-10-{day}',f'2026-10-{day}') for day in (21,20,19,18,17)])
        self.assertTrue(all(q['profile']=='marketing' for q in values[:7]))
        self.assertEqual(values[5],{'profile':'marketing','start':'2026-10-16','end':'2026-10-16'})

    def test_early_traffic_snapshot_is_not_frozen_just_because_five_days_passed(self):
        class Clock:
            @staticmethod
            def now(tz):return datetime(2026,10,22,1,tzinfo=tz)
        ns=functions('marketing_range_api.py',{'traffic_maturity'},dict(date=date,datetime=Clock,timedelta=timedelta,SHANGHAI=archive.TZ))
        Clock.fromisoformat=datetime.fromisoformat
        self.assertEqual(ns['traffic_maturity']('2026-10-20','2026-10-21T01:00:00Z'),'provisional')
        self.assertEqual(ns['traffic_maturity']('2026-10-16','2026-10-19T01:00:00Z'),'awaiting_final_recheck')
        self.assertEqual(ns['traffic_maturity']('2026-10-16','2026-10-21T17:00:00Z'),'past_correction_window')

    def test_native_profit_day_reuses_old_closed_fact_but_not_expired_business_day(self):
        from contextlib import nullcontext
        import json
        tree=ast.parse((SOURCE/'profit_queries.py').read_text())
        method=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='load')
        ns=dict(datetime=datetime,date=date,timezone=timezone,json=json,cache_guard=lambda _:nullcontext(),validate_row=Mock())
        exec(compile(ast.Module(body=[method],type_ignores=[]),'profit_queries.py','exec'),ns)
        with tempfile.TemporaryDirectory() as temp:
            from types import SimpleNamespace
            day=(datetime.now(archive.TZ).date()-timedelta(days=1)).isoformat()
            path=Path(temp);target=path/('a'*64+'.json')
            value=dict(profileKey='FC27',date=day,capturedAt=(datetime.now(timezone.utc)-timedelta(days=6)).isoformat())
            target.write_text(json.dumps(value))
            self.assertEqual(ns['load'](SimpleNamespace(cache=path,key=lambda *args:'a'*64,expected={}), 'FC27',day),value)

    def test_native_archive_preserves_query_validation_and_explicit_refresh(self):
        q={'profile':'FC27','start':'2026-10-20','end':'2026-10-20','grain':'day','baseSnapshotId':'new'}
        live=Mock(return_value=(202,{'status':'pending'}))
        ns=functions('range_api.py',{'get_range'},dict(datetime=datetime,timezone=timezone,PROFILE_MAP={'FC27':[1322]},query=Mock(return_value=q),snapshot=Mock(return_value={}),get_range_live=live))
        with patch.object(archive,'read',return_value={'archive':{'sourceCapturedAt':'2026-10-01T00:00:00+00:00'}}):
            code,result=ns['get_range']({'profile':['FC27']})
            self.assertEqual(code,200);self.assertEqual(result['query'],q);live.assert_not_called()
            self.assertEqual(ns['get_range']({'profile':['FC27'],'refresh':['true']})[0],202)
            self.assertTrue(live.call_args.kwargs['force'])
        with self.assertRaises(ValueError):ns['get_range']({'refresh':['false']})
        ns['query'].side_effect=LookupError('catalog_changed')
        with self.assertRaises(LookupError):ns['get_range']({'profile':['FC27']})


if __name__=='__main__':unittest.main()
