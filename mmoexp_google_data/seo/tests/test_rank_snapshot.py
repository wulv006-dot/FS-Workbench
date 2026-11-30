import datetime as dt
import tempfile
import unittest
from mmoexp_google_data.seo import snapshot
from mmoexp_google_data.seo.contracts import make_daily_context
from mmoexp_google_data.seo.store import Store


class RankSnapshot(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.store=Store(tmp.name)
        self.ctx=make_daily_context(dt.datetime.fromisoformat('2026-11-30T03:30:00+08:00'))

    def seed(self, day, key, rank, *, state='valid', path='/base', group='coins-core', depth=20):
        device=dict(state=state,rank=rank,rank_abs=rank,url='https://www.mmoexp.com'+path if rank else None,
                    url_kind='exact' if rank else 'none',effective_depth=depth,
                    competitors=[dict(brand='New.com',domain='new.com',rank=2,rank_abs=2,known=False)])
        self.fact('reino',day,key, dict(key=key,keyword=key,country='de',group=group,keyword_archived=False,desktop=device,mobile=device))

    def fact(self,source,day,key,payload):
        import json
        with self.store.db() as db:
            db.execute('INSERT INTO facts VALUES (?,?,?,?,?)',(source,'FC27',day,key,json.dumps(payload)))

    def freeze(self):
        file,self.meta=snapshot.build(self.store,self.ctx,['reino']); snapshot.publish_once(self.store.root,file,self.meta)

    def read(self,kind,**kw):
        return snapshot.read(self.store.root,self.meta['snapshot_id'],kind,'FC27',**kw)['rows']

    def test_weighted_visibility_and_competition_use_only_valid_words_and_same_country(self):
        day=self.ctx.publication_date
        self.seed(day,'a',1); self.seed(day,'b',None); self.seed(day,'c',None,state='failed')
        self.fact('gsc_query','2026-11-25','a',dict(query='a',country='de',metrics={'impressions':'3'}))
        self.fact('gsc_query','2026-11-25','other',dict(query='a',country='fr',metrics={'impressions':'100'}))
        self.freeze(); row=self.read('rank-matrix',device='desktop')[0]
        self.assertEqual([row[k] for k in ('monitored','valid','failed','top3','top10','top20','visibility')],[3,2,1,1,1,1,21])
        shares={r['brand']:r['share'] for r in self.read('competitors',device='desktop',country='de')}
        self.assertAlmostEqual(shares['MMOEXP'],100*21/36,places=3)
        brand=next(r for r in self.read('competitors',country='de',device='desktop') if r['brand']=='MMOEXP')
        self.assertAlmostEqual(brand['share_top3'],100*21/36,places=3); self.assertEqual(brand['share_top10'],brand['share_top3'])
        self.assertEqual([r['rule'] for r in self.read('alerts')],['R4'])
        trend=self.read('rank-trends',country='de',device='desktop',window=30)
        self.assertEqual(len(trend),30); self.assertIsNone(trend[-2]['visibility']);self.assertEqual(trend[-1]['visibility'],21)

    def test_weekly_top10_compares_only_matched_measurable_words(self):
        old,now='2026-11-23','2026-11-30'
        self.seed(old,'stable',6);self.seed(now,'stable',5)
        self.seed(old,'failed-now',2);self.seed(now,'failed-now',None,state='failed')
        self.seed(old,'archived',1);self.seed(now,'new',12)
        self.seed(old,'shallow',3,group='small');self.seed(now,'shallow',None,group='small',depth=5)
        self.freeze();rows={r['group']:r for r in self.read('rank-matrix',device='mobile')}
        self.assertEqual(rows['coins-core']['week_change']['top10'],0)
        self.assertEqual(rows['coins-core']['week_comparable_top10'],1)
        self.assertIsNone(rows['small']['week_change']['top10'])

    def test_rules_require_valid_comparable_evidence(self):
        for i in range(14):
            day=(dt.date(2026,11,17)+dt.timedelta(days=i)).isoformat()
            self.seed(day,'fallen',4 if i<11 else None,state='failed' if i==12 else 'valid')
            self.seed(day,'shift',2 if i<7 else 6,path='/new' if i>=12 else '/base')
            self.seed(day,'stable',1)
            self.seed(day,'shallow',4 if i<12 else None,depth=5)
        self.freeze(); alerts=self.read('alerts')
        self.assertEqual([(r['rule'],r['keyword'],r['device']) for r in alerts],
                         [('R1','fallen','desktop'),('R1','fallen','mobile'),('R2','shift','desktop'),('R2','shift','mobile'),('R3','shift','desktop')])
        self.assertEqual(self.read('rank-keywords',keyword='shift',device='mobile')[0]['median_change'],4)

    def test_two_different_deviating_paths_still_trigger_r3(self):
        for n,path in enumerate(['/base']*7+['/promo','/landing']):
            day=(dt.date(2026,11,22)+dt.timedelta(days=n)).isoformat()
            self.seed(day,'both',1,path=path); self.seed(day,'once',1,path='/base' if n==7 else path)
        self.freeze(); rules=[a for a in self.read('alerts') if a['rule']=='R3']
        self.assertEqual([(a['keyword'],a['before'],a['after'],a['evidence_dates'][-2:]) for a in rules],
                         [('both','/base',['/promo','/landing'],['2026-11-29','2026-11-30'])])

    def test_new_endpoints_use_same_permission_filters_paging_and_safe_csv(self):
        from mmoexp_google_data.seo.web import Application, PREFIX
        from fs_mcp_connector.catalog import Catalog
        self.seed('2026-11-30','=fixture',1); self.freeze()
        app=Application(self.store.root,self.store.root,lambda cookie,m,p:(200,'fixture') if cookie else (401,None))
        url=PREFIX+'snapshots/'+self.meta['snapshot_id']+'/'
        endpoints=('rank-overview','rank-matrix','rank-keywords','rank-trends','competitors','alerts','reino-health')
        catalog=Catalog(lambda *a: True)
        for ep in endpoints:
            path=url+ep+'?game=FC27'; self.assertEqual(app.handle('GET',path,{},b'')[0],401)
            self.assertEqual(app.handle('GET',path,{'Cookie':'fixture'},b'')[0],200)
            self.assertTrue(catalog.operation('seo.'+ep.replace('-','_'))['path'].endswith('/'+ep))
        status,page=app.handle('GET',url+'rank-keywords?game=FC27&country=de&keyword=fix&limit=1',{'Cookie':'fixture'},b'')
        self.assertEqual(page['next_cursor'],1)
        status,doc=app.handle('GET',url+'export.csv?game=FC27&view=rank-keywords',{'Cookie':'fixture'},b'')
        self.assertEqual(status,200);self.assertIn('rank_abs',doc.text);self.assertIn("'=fixture",doc.text)

    def test_unexpected_rank_schema_in_working_history_cannot_break_base_freeze(self):
        self.fact('reino','2026-11-29','bad',dict(keyword=['fixture-private-diagnostic']))
        self.fact('gsc','2026-11-26','total',dict(metrics=dict(clicks='3',impressions='5',position='1')))
        self.freeze(); self.assertEqual(self.read('reino-health')[0]['status'],'failed')
        rows=self.read('history');self.assertEqual(next(r for r in rows if r['source_date']=='2026-11-26')['metrics']['gsc']['clicks'],'3')

    def test_projection_integrity_error_rolls_back_rank_rows_not_base_sources(self):
        day='2026-11-26'
        for key in ('de','DE'):
            self.fact('gsc_country',day,key,dict(country='de',metrics=dict(clicks='1',impressions='2')))
        base={'gsc':dict(clicks='1',impressions='2',position='2'),'ga4':dict(sessions='2',engagedSessions='1',ecommercePurchases='1'),
              'orders':dict(order_ref='o',line_ref='1',paid=True,attribution='A',revenue_usd='2'),'admin':dict(admin_customer_price_usd='2')}
        for src,metrics in base.items(): self.fact(src,day,'total',dict(metrics=metrics))
        self.freeze(); self.assertEqual(self.read('reino-health')[0]['status'],'failed')
        row=next(r for r in self.read('history') if r['source_date']==day)
        self.assertTrue(all(row['metrics'][src] is not None for src in base))
        self.assertTrue(all(r['clicks'] is None for r in self.read('rank-trends',country='de')))

    def test_no_today_is_stale_not_a_drop(self):
        self.seed('2026-11-29','a',2);self.freeze()
        self.assertEqual([r['rule'] for r in self.read('alerts')],['R5'])
