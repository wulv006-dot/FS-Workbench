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
            client=Client(dict(connect_seconds=1,response_emergency_bytes=100000),lambda:True);client.login()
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
