import unittest

from mmoexp_google_data.seo.reino import observation


import datetime as dt
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from mmoexp_google_data.seo import daily, snapshot
from mmoexp_google_data.seo.store import Store

DAY = '2026-11-30'
NIGHT = dt.datetime.fromisoformat(DAY+'T03:44:00+08:00')
CONFIG = dict(projects=['FC27'], game='FC27', history_start='2026-10-30', revisit_days=3, ready_deadline='03:45', brands={})


class Fixture:
    def __init__(self, ready=True):
        self.calls = []
        self.ready = ready

    def login(self):
        pass

    def rows(self, table, **filters):
        self.calls.append((table, filters))
        if table == 'profiles':
            yield dict(sync_last_run_at=(NIGHT-dt.timedelta(days=not self.ready)).isoformat(), crawl_depth=20)
        elif table == 'projects': yield dict(id='p',name='FC27')
        elif table == 'keywords': yield dict(id='k',text='FC coins', country_id='c',group_id='g',language='de',archived_at=None,enabled=True)
        elif table == 'project_countries': yield dict(id='c',code='de')
        elif table == 'keyword_groups': yield dict(id='g',name='coins-buy')
        else:
            for day in ('2026-10-08','2026-11-29',DAY):
                yield dict(report_date=day,keyword_id='k',sampled_at=day+'T03:10:00+08:00',state='valid',mobile_state='failed',serp_items=[],mobile_serp_items=None)


class Collection(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.store=Store(self.tmp.name)

    def test_resource_admission_recovers_in_same_nightly_run(self):
        from mmoexp_google_data.seo.reino import ReinoSource

        class Provider(Fixture):
            logins = 0

            def login(self):
                self.logins += 1

            def rows(self, table, **filters):
                for row in super().rows(table, **filters):
                    if table == 'rank_observations':
                        row = dict(row, mobile_state='valid', mobile_serp_items=[])
                    yield row

        provider = Provider()
        clock = [NIGHT]
        waits = []
        ready = NIGHT + dt.timedelta(seconds=60)

        def sleep(seconds):
            waits.append(seconds)
            clock[0] += dt.timedelta(seconds=seconds)

        job = ReinoSource(CONFIG, {}, clock=lambda: clock[0], sleep=sleep, client=provider)
        job.collect(self.store, DAY, lambda: clock[0] >= ready)
        with self.store.db() as db:
            row = db.execute('SELECT status,error FROM coverage WHERE source_date=?', (DAY,)).fetchone()
        self.assertEqual(tuple(row), ('available', None))
        self.assertEqual(waits, [30, 30])
        self.assertEqual(provider.logins, 1)

    def test_resource_admission_retry_stops_at_collection_deadline(self):
        from mmoexp_google_data.seo.reino import ReinoSource

        provider = Fixture()
        clock = [NIGHT]
        waits = []

        def sleep(seconds):
            waits.append(seconds)
            clock[0] += dt.timedelta(seconds=seconds)

        job = ReinoSource(CONFIG, {}, clock=lambda: clock[0], sleep=sleep, client=provider)
        job.collect(self.store, DAY, lambda: False, deadline=NIGHT + dt.timedelta(seconds=45))
        with self.store.db() as db:
            row = db.execute('SELECT status,error FROM coverage WHERE source_date=?', (DAY,)).fetchone()
        self.assertEqual(tuple(row), ('failed', 'REINO_RESOURCE_DEFERRED'))
        self.assertEqual(waits, [30, 15])
        self.assertEqual(provider.calls, [])


    def test_ready_deadline_keeps_history_and_next_run_revisits_three_days(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        clock=[NIGHT]; waits=[]
        def sleep(seconds):
            waits.append(seconds); clock[0]+=dt.timedelta(seconds=seconds)
        provider=Fixture(False)
        job=ReinoSource(CONFIG,{},clock=lambda:clock[0],sleep=sleep,client=provider)
        job.collect(self.store, DAY, lambda: True)
        with self.store.db() as db:
            self.assertEqual([r[0] for r in db.execute('SELECT source_date FROM facts')], ['2026-11-29'])
            self.assertEqual(db.execute('SELECT status FROM coverage WHERE source_date=?',(DAY,)).fetchone()[0], 'partial')
        self.assertEqual(waits,[60])
        provider.ready=True
        job.collect(self.store, DAY, lambda: True)
        starts=[params['report_date'] for table,params in provider.calls if table=='rank_observations']
        self.assertEqual(starts,['gte.2026-10-30','gte.2026-11-26'])

    def test_ingests_postgres_sampled_at_with_two_fractional_digits(self):
        from mmoexp_google_data.seo.reino import ReinoSource

        class TrimmedFraction(Fixture):
            def rows(self, table, **filters):
                for row in super().rows(table, **filters):
                    if table == 'rank_observations' and row['report_date'] == DAY:
                        row = dict(row, sampled_at='2026-11-29T18:33:38.36+00:00',
                                   mobile_state='valid', mobile_serp_items=[])
                    yield row

        job = ReinoSource(CONFIG, {}, clock=lambda: NIGHT, client=TrimmedFraction())
        job.collect(self.store, DAY, lambda: True)
        with self.store.db() as db:
            status, error = db.execute('SELECT status,error FROM coverage WHERE source_date=?', (DAY,)).fetchone()
            self.assertEqual((status, error), ('available', None))
            raw, = db.execute('SELECT payload FROM facts WHERE source_date=?', (DAY,)).fetchone()
        row = json.loads(raw)
        self.assertEqual(row['sampled_at'], '2026-11-29T18:33:38.360000+00:00')
        self.assertEqual([row[d]['state'] for d in ('desktop', 'mobile')], ['valid', 'valid'])

    def test_partial_reread_updates_returned_word_without_erasing_the_other(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        class Pair(Fixture):
            partial=False
            def rows(self,table,**filters):
                for row in super().rows(table,**filters):
                    if table=='keywords': yield dict(row,id='b',text='second')
                    if table=='rank_observations' and row['report_date']==DAY:
                        if not self.partial: yield dict(row,keyword_id='b')
                        else: row=dict(row,state='failed')
                    yield row
        provider=Pair(); job=ReinoSource(CONFIG,{},clock=lambda:NIGHT,client=provider)
        job.collect(self.store,DAY,lambda:True); provider.partial=True
        job.collect(self.store,DAY,lambda:True)
        with self.store.db() as db:
            words={k:json.loads(raw)['desktop']['state'] for k,raw in db.execute("SELECT row_key,payload FROM facts WHERE source='reino' AND source_date=?",(DAY,))}
            status=db.execute("SELECT status FROM coverage WHERE source='reino' AND source_date=?",(DAY,)).fetchone()[0]
        self.assertEqual(words,{'k':'failed','b':'valid'}); self.assertEqual(status,'partial')

    def test_incomplete_day_is_revisited_even_after_later_days_arrive(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        class Late(Fixture):
            def rows(self,table,**filters):
                for row in super().rows(table,**filters):
                    if table=='profiles': row=dict(row,sync_last_run_at=clock[0].isoformat())
                    if table=='keywords': yield dict(row,id='b',text='second')
                    if table=='rank_observations' and row['report_date']==DAY and clock[0]!=NIGHT:
                        row=dict(row,report_date=clock[0].date().isoformat(),sampled_at=clock[0].isoformat()); yield dict(row,keyword_id='b')
                    yield row
        clock=[NIGHT]; provider=Late(); job=ReinoSource(CONFIG,{},clock=lambda:clock[0],client=provider)
        for n in (0,5,6):
            clock[0]=NIGHT+dt.timedelta(days=n);job.collect(self.store,clock[0].date().isoformat(),lambda:True)
        begins=[f['report_date'][4:] for t,f in provider.calls if t=='rank_observations']
        self.assertLessEqual(begins[-1],DAY)

    def test_interrupted_after_ingest_then_not_ready_keeps_real_row_without_placeholder(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        from test_daily_snapshot import Source
        provider=Fixture(); clock=lambda:NIGHT+dt.timedelta(minutes=1)
        job=ReinoSource(CONFIG,{},clock=clock,client=provider)
        with patch.object(snapshot,'build',side_effect=RuntimeError('interrupted before publication')),self.assertRaises(RuntimeError):
            daily.run_daily(self.store,[Source(),job],clock=clock)
        provider.ready=False
        receipt=daily.run_daily(self.store,[Source(),job],clock=clock); ident=receipt['snapshot_id']
        words=snapshot.read(self.store.root,ident,'rank-keywords','FC27')['rows']
        self.assertEqual([(r['keyword_id'],r['state']) for r in words],[('k','valid'),('k','failed')])
        health=snapshot.read(self.store.root,ident,'reino-health','FC27')['rows'][0]
        self.assertEqual(health['status'],'partial'); self.assertEqual(health['missing_words'],[])

    def test_replayed_sample_is_partial_and_cannot_trigger_a_rank_or_path_alert(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        from test_daily_snapshot import Source
        class Replay(Fixture):
            def rows(self,table,**filters):
                if table!='rank_observations': yield from super().rows(table,**filters); return
                for n in range(14):
                    day=(NIGHT.date()-dt.timedelta(days=13-n)).isoformat()
                    rank=2 if n<7 else 9 if n<12 else 12
                    items=[dict(rankGroup=rank,rank=rank,domain='mmoexp.com',url='https://mmoexp.com/'+('old' if n<12 else 'new'))]
                    stamp=dt.datetime.fromisoformat(day+'T00:05:00+08:00').astimezone(dt.timezone.utc)
                    if n==13: stamp-=dt.timedelta(days=1)
                    yield dict(report_date=day,keyword_id='k',sampled_at=stamp.isoformat(),state='valid',mobile_state='valid',serp_items=items,mobile_serp_items=items)
        job=ReinoSource(CONFIG,{},clock=lambda:NIGHT,client=Replay()); receipt=daily.run_daily(self.store,[Source(),job],clock=lambda:NIGHT)
        def rows(kind): return snapshot.read(self.store.root,receipt['snapshot_id'],kind,'FC27')['rows']
        self.assertEqual({r['state'] for r in rows('rank-keywords')},{'stale'})
        self.assertEqual(rows('reino-health')[0]['status'],'partial')
        self.assertFalse({'R1','R2','R3'} & {r['rule'] for r in rows('alerts')})
        with self.store.db() as db:
            yesterday=db.execute("SELECT payload FROM facts WHERE source='reino' AND source_date='2026-11-29'").fetchone()[0]
        self.assertEqual(json.loads(yesterday)['desktop']['state'],'valid')  # UTC date is 11-28.

    def test_stale_replay_never_overwrites_a_fresh_saved_fact(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        class Fresh(Fixture):
            replay=False
            def rows(self,table,**filters):
                for row in super().rows(table,**filters):
                    if table=='rank_observations' and row['report_date']==DAY:
                        items=[dict(rankGroup=3,rank=3,domain='mmoexp.com',url='https://mmoexp.com/fc')]
                        row=dict(row,serp_items=items,mobile_state='valid',mobile_serp_items=items)
                        if self.replay: row['sampled_at']='2026-11-29T03:10:00+08:00'
                    yield row
        provider=Fresh(); job=ReinoSource(CONFIG,{},clock=lambda:NIGHT,client=provider)
        job.collect(self.store,DAY,lambda:True); provider.replay=True
        job.collect(self.store,DAY,lambda:True)
        with self.store.db() as db:
            saved=json.loads(db.execute("SELECT payload FROM facts WHERE source='reino' AND source_date=?",(DAY,)).fetchone()[0])
        self.assertEqual((saved['desktop']['state'],saved['desktop']['rank'],saved['mobile']['state']),('valid',3,'valid'))

    def test_today_with_only_stale_samples_raises_r5(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        from test_daily_snapshot import Source
        class OnlyStale(Fixture):
            def rows(self,table,**filters):
                for row in super().rows(table,**filters):
                    if table=='rank_observations' and row['report_date']==DAY:
                        row=dict(row,sampled_at='2026-11-29T03:10:00+08:00',mobile_state='valid',mobile_serp_items=[])
                    yield row
        job=ReinoSource(CONFIG,{},clock=lambda:NIGHT,client=OnlyStale())
        receipt=daily.run_daily(self.store,[Source(),job],clock=lambda:NIGHT)
        rules=[r['rule'] for r in snapshot.read(self.store.root,receipt['snapshot_id'],'alerts','FC27')['rows']]
        self.assertIn('R5',rules)

    def test_reino_failures_do_not_prevent_publication_or_disclose_diagnostics(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        from test_daily_snapshot import Source
        for n, failure in enumerate([None,PermissionError('fixture-private-401'),TimeoutError('fixture-private-timeout'),KeyError('fixture-private-schema')]):
            with self.subTest(failure=type(failure).__name__), patch.dict('os.environ', {}, clear=True):
                night=NIGHT+dt.timedelta(days=n); job=ReinoSource(CONFIG,{},clock=lambda:night)
                if failure:
                    def deny(): raise failure
                    job.client=Fixture(); job.client.login=deny
                report=(night.date()-dt.timedelta(days=2)).isoformat()  # This date is closed in both source zones.
                for src,metrics in [('admin',dict(admin_customer_price_usd='2.00')),('ga4',dict(sessions='3',engagedSessions='1',ecommercePurchases='1')),('orders',dict(order_ref='o',line_ref='1',paid=True,attribution='A',revenue_usd='2.00'))]:
                    self.store.ingest_page(src,'FC27',report,dict(rows=[dict(key='fixture',metrics=metrics)],next_cursor=None,source_timezone='Asia/Shanghai',status='available',quality={}),night.isoformat())
                receipt=daily.run_daily(self.store,[Source(),job],clock=lambda:night)
                metrics=next(r['metrics'] for r in snapshot.read(self.store.root,receipt['snapshot_id'],'history','FC27')['rows'] if r['source_date']==report)
                self.assertTrue(all(metrics[s] is not None for s in ('gsc','ga4','admin','orders')))
                self.assertEqual(receipt['status'],'published')
                with self.store.db() as db:
                    row=db.execute("SELECT status,error FROM coverage WHERE source='reino' AND source_date=?",(night.date().isoformat(),)).fetchone()
                self.assertEqual(row['status'],'failed'); self.assertNotIn('fixture-private',str(row['error']))
                self.assertNotIn('fixture-private',json.dumps(receipt))
                self.assertNotIn(b'fixture-private',(Path(self.tmp.name)/'snapshots'/(receipt['snapshot_id']+'.sqlite')).read_bytes())


class Transport(unittest.TestCase):
    def test_login_timeout_and_body_reads_cannot_consume_publication_margin(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        from unittest.mock import MagicMock
        from test_daily_snapshot import Source
        clock=[NIGHT.replace(hour=6,minute=19,second=58)]
        env=dict(REINO_SUPABASE_URL='https://fixture.invalid',REINO_PUBLISHABLE_KEY='fixture',REINO_EMAIL='reader',REINO_PASSWORD='test')
        conn=MagicMock();response=conn.getresponse.return_value;response.status=200
        def read(size):
            clock[0]+=dt.timedelta(seconds=2)
            return b'{}'
        response.read1.side_effect=read
        with tempfile.TemporaryDirectory() as tmp,patch.dict('os.environ',env,clear=True),patch('http.client.HTTPSConnection',return_value=conn) as create:
            store=Store(tmp);job=ReinoSource(CONFIG,dict(connect_seconds=15,idle_seconds=90,response_emergency_bytes=65536),clock=lambda:clock[0])
            receipt=daily.run_daily(store,[Source(),job],clock=lambda:clock[0],finish_margin_seconds=600)
            self.assertEqual(receipt['status'],'published');self.assertEqual(create.call_count,1)
            self.assertLessEqual(create.call_args.kwargs['timeout'],2)
            self.assertEqual(response.read1.call_count,1)
            self.assertEqual(snapshot.read(store.root,receipt['snapshot_id'],'reino-health','FC27')['rows'][0]['status'],'failed')

    def test_blocked_header_does_not_hold_batch_until_socket_returns(self):
        from mmoexp_google_data.seo.reino import Client
        from threading import Event
        from time import monotonic
        from unittest.mock import MagicMock
        release=Event(); entered=Event(); closed=Event(); conn=MagicMock()
        def headers():
            entered.set(); release.wait(5); raise TimeoutError('fixture-header')
        conn.getresponse.side_effect=headers; conn.close.side_effect=closed.set
        with patch.dict('os.environ',{'REINO_SUPABASE_URL':'https://fixture.invalid'}),patch('http.client.HTTPSConnection',return_value=conn):
            cutoff=monotonic()+.5
            def remaining():
                seconds=cutoff-monotonic()
                if seconds<=0: raise TimeoutError('REINO_DEADLINE')
                return seconds
            client=Client(dict(connect_seconds=15,idle_seconds=90),lambda:True,remaining)
            try:
                with self.assertRaisesRegex(TimeoutError,'REINO_DEADLINE'):
                    list(client.rows('projects',name='eq.FC27'))
                self.assertTrue(entered.is_set());self.assertFalse(closed.is_set())
                self.assertTrue(all(0<call.args[0]<=.5 for call in conn.sock.settimeout.call_args_list))
            finally:
                release.set(); self.assertTrue(closed.wait(2))

    def test_readiness_sleep_clamps_to_collection_deadline_before_profile_recheck(self):
        from mmoexp_google_data.seo.reino import ReinoSource
        from test_daily_snapshot import Source
        clock=[NIGHT]; waits=[]; provider=Fixture(False)
        def sleep(seconds): waits.append(seconds);clock[0]+=dt.timedelta(seconds=seconds)
        job=ReinoSource(CONFIG,{},clock=lambda:clock[0],sleep=sleep,client=provider)
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp); cutoff=NIGHT+dt.timedelta(seconds=5)
            margin=(NIGHT.replace(hour=6,minute=30)-cutoff).total_seconds()
            result=daily.run_daily(store,[Source(),job],clock=lambda:clock[0],finish_margin_seconds=margin)
            self.assertEqual(result['status'],'published');self.assertEqual(waits,[5])
            self.assertEqual([t for t,_ in provider.calls],['profiles'])

    def test_fixture_http_only_uses_login_and_whitelisted_reads_with_stable_pages(self):
        from urllib.parse import urlsplit,parse_qs
        from mmoexp_google_data.seo.reino import Client
        from unittest.mock import MagicMock
        env={'REINO_SUPABASE_URL':'https://fixture.invalid','REINO_PUBLISHABLE_KEY':'fixture-key','REINO_EMAIL':'fixture@example.invalid','REINO_PASSWORD':'fixture-password'}
        calls=[]; response=MagicMock();response.status=200;conn=MagicMock();conn.getresponse.return_value=response
        def send(method,path,body,headers):
            calls.append((method,path));query=parse_qs(urlsplit(path).query)
            if method=='POST': data=dict(access_token='fixture-token',user=dict(id='reader'))
            else:
                self.assertEqual(headers['Authorization'],'Bearer fixture-token');self.assertIsNone(body)
                data=[{}]*1000 if query['offset']==['0'] else [{}]
            response.read1.side_effect=[json.dumps(data).encode(),b'']
        conn.request.side_effect=send
        with patch.dict('os.environ',env,clear=True),patch('http.client.HTTPSConnection',return_value=conn):
            client=Client(dict(connect_seconds=1,response_emergency_bytes=100000),lambda:True,lambda:30);client.login()
            self.assertEqual(len(list(client.rows('rank_observations',order='report_date,keyword_id'))),1001)
        self.assertEqual(calls[0],('POST','/auth/v1/token?grant_type=password'))
        self.assertEqual([(method,urlsplit(path).path) for method,path in calls[1:]],[('GET','/rest/v1/rank_observations')]*2)
        self.assertIn('limit=1000',calls[-1][1]);self.assertIn('offset=1000',calls[-1][1])

    def test_successful_auth_material_never_reaches_receipt_snapshot_csv_or_logs(self):
        from contextlib import redirect_stdout,redirect_stderr
        from io import StringIO
        from urllib.parse import urlsplit
        from unittest.mock import MagicMock
        from test_daily_snapshot import Source
        from mmoexp_google_data.seo.reino import ReinoSource
        from mmoexp_google_data.seo.api import Service
        from mmoexp_google_data.seo.ai_policy import Actor
        secrets=['fixture-key-94','fixture-reader@example.invalid','fixture-password-72','fixture-token-37','fixture-refresh-12']
        env=dict(zip(('REINO_PUBLISHABLE_KEY','REINO_EMAIL','REINO_PASSWORD'),secrets));env['REINO_SUPABASE_URL']='https://fixture.invalid'
        conn=MagicMock();response=MagicMock();response.status=200;conn.getresponse.return_value=response
        def respond(method,path,body,headers):
            table=urlsplit(path).path.split('/')[-1]
            data=(dict(access_token=secrets[3],refresh_token=secrets[4],user=dict(id='u',email=secrets[1])) if method=='POST'
                  else [dict(r,private_field=secrets[3]) for r in Fixture().rows(table)])
            response.read1.side_effect=[json.dumps(data).encode(),b'']
        conn.request.side_effect=respond
        with tempfile.TemporaryDirectory() as tmp,patch.dict('os.environ',env,clear=True),patch('http.client.HTTPSConnection',return_value=conn):
            store=Store(tmp); log=StringIO()
            with redirect_stdout(log),redirect_stderr(log):
                receipt=daily.run_daily(store,[Source(),ReinoSource(CONFIG,dict(connect_seconds=1,response_emergency_bytes=65536),clock=lambda:NIGHT)],clock=lambda:NIGHT)
            ident=receipt['snapshot_id'];actor=Actor('reader',['FC27'],False,False)
            csv=''.join(Service(tmp,None).export_ranks(ident,'FC27',actor));self.assertIn('FC coins',csv)
            outputs=[log.getvalue().encode(),json.dumps(receipt).encode(),csv.encode()]+[f.read_bytes() for f in Path(tmp).rglob('*') if f.is_file()]
            self.assertFalse(any(secret.encode() in output for secret in secrets for output in outputs))

    def test_retention_preserves_400_rank_days_only(self):
        from mmoexp_google_data.seo.retention import cleanup_owned_data
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp); today=dt.date.fromisoformat(DAY)
            with store.db() as db:
                for source in ('reino','gsc'):
                    for age in (34,35,399,400):
                        db.execute('INSERT INTO facts VALUES (?,?,?,?,?)',(source,'FC27',(today-dt.timedelta(days=age)).isoformat(),str(age),'{}'))
            cleanup_owned_data(store,today)
            with store.db() as db:
                self.assertEqual({(r[0],r[1]) for r in db.execute('SELECT source,row_key FROM facts')},{('reino','34'),('reino','35'),('reino','399'),('gsc','34')})


class Observation(unittest.TestCase):
    def test_organic_rank_actual_depth_brand_and_url_quality(self):
        items = [dict(rankGroup=i, rank=i+2, domain=domain, url='https://'+domain+path)
                 for i, (domain,path) in enumerate([
                     ('shop.u7buyut.com','/p'), ('www.mmoexp.com','/Home/FC 27'),
                     ('u7buy.com','/'), ('www.fresh.co.uk','/a'), ('notmmoexp.com','/')], 1)]
        raw = dict(state='valid', rank=99, hit_url='unused', serp_items=items,
                   mobile_state='valid', mobile_serp_items=[dict(items[1],url='https://www.mmoexp.com/')])
        brands = {'U7BUY':['u7buyut.com','u7buy.com'], 'MMOEXP':['mmoexp.com']}
        desktop = observation(raw, 'desktop', brands)
        self.assertEqual((desktop['rank'], desktop['rank_abs'], desktop['effective_depth'], desktop['url_kind']), (2,4,5,'breadcrumb'))
        self.assertEqual([(x['brand'], x['rank']) for x in desktop['competitors']], [('U7BUY',1), ('fresh.co.uk',4), ('notmmoexp.com',5)])
        self.assertEqual(observation(raw,'mobile',brands)['url_kind'], 'root_only')
        self.assertIsNone(observation(dict(raw,serp_items=items[-1:]),'desktop',brands)['rank'])
        self.assertIsNone(observation(dict(raw,state='failed'),'desktop',brands)['rank'])
