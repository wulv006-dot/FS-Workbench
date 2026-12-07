from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
import json
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'source'), str(ROOT.parent/'customer-segments-20261124'/'source'),
                str(ROOT.parent/'user-analytics-20261022'/'source')]
from maintenance_sources import ProjectionFacts
from rpg_customers import RPGCustomers, SHANGHAI, make_snapshot
from tracking_controller import TrackingController

class Projection:
    def __init__(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
          CREATE TABLE orders(order_key,site,gid,customer_id,paid_at,valid,body,revision);
          CREATE TABLE identities(customer_id,email);
          INSERT INTO identities VALUES('a','sample@example.invalid'),('b','other@example.invalid');
        ''')
        self.now = datetime.now(SHANGHAI).replace(microsecond=0)
        day = self.now + timedelta(days=4)
        publication = dict(cutoff=day.replace(hour=0,minute=0,second=0).isoformat(),jobs=[
            dict(site='266',state='complete',start='2026-01-01T00:00:00+08:00',end=day.isoformat())])
        self.facts = ProjectionFacts(self,publication,('x','1'), self.now-timedelta(days=150),1,True)

    def order(self, n, gid, offset, amount, customer='a', valid=1, site='266'):
        self.db.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,1)',('admin:'+site+':'+n,site,gid,customer,
                        (self.now+timedelta(days=offset)).isoformat(),valid,json.dumps(dict(order_no=n,amount_usd=amount))))

class RPGTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.s=Projection(); self.addCleanup(self.s.db.close)
        self.s.order('A','456',-40,'500'); self.s.order('B','456',1,'20')
        self.s.order('C','552',-80,'1500'); self.s.order('D','456',-1,None,'b')
        self.s.order('F','1327',-2,'10000');self.s.order('G','456',-1,'9000',valid=0)
        self.s.order('H','456',-1,'9000',site='999')
        self.s.order('I','456',-1,'999',customer=None)
        self.s.order('J','456',10,'9999')
        with patch.object(self.s.facts,'snapshot', self.snapshot):
            groups=make_snapshot(self.s.facts,dict(stages={},tiers={}))
        self.app=RPGCustomers(self.tmp.name)
        self.snap=dict(facts=self.s.facts,day=self.s.facts.day.isoformat(),cutoff=self.s.facts.cutoff.isoformat(),members=groups)
        self.app.current=lambda:self.snap
    @contextmanager
    def snapshot(self):
        yield self.s.db

    def test_game_scope_and_filters(self):
        data=self.app.handle('u','rpg_list',dict(game='456'))
        self.assertEqual((data['stats']['total'],data['items'][0]['amount'],data['items'][0]['count']),(2,'520',2))
        self.assertEqual(data['items'][1]['unknown'],1)
        self.assertEqual(self.app.handle('u','rpg_list',dict(game='552',tier='ultra',q='sample'))['total'],1)
        self.assertEqual(self.app.handle('u','rpg_list',dict(game='456',stage='silent'))['total'],0)
        with self.assertRaises(ValueError): self.app.handle('u','rpg_detail',dict(game='552',id='b'))
        with self.assertRaises(ValueError): self.app.handle('u','rpg_list',dict(game='1327'))

    def test_notes_retry_stale_due_repurchase_isolation(self):
        data=dict(game='456',id='a',request='f'*32,previous=0,outcome='contacted',note='测试跟进',due=self.s.now.date().isoformat())
        result=self.app.handle('u','rpg_followup',data)
        again=self.app.handle('u','rpg_followup',data)
        self.assertEqual(len(again['notes']),1)
        self.assertEqual((result['effect']['count'],result['effect']['amount']),(1,'20'))
        self.assertEqual(self.app.handle('u','rpg_list',dict(game='456',queue='due'))['total'],1)
        self.assertEqual(self.app.handle('u','rpg_detail',dict(game='552',id='a'))['notes'],[])
        with self.assertRaises(ValueError):self.app.handle('v','rpg_followup',dict(data,request='a'*32))
        with self.assertRaises(ValueError):self.app.handle('u','rpg_followup',dict(data,note='changed'))
        self.app.handle('v','rpg_followup',dict(data,request='c'*32,previous=result['notes'][0]['seq'],outcome='closed',due=''))
        self.assertEqual(self.app.handle('u','rpg_list',dict(game='456',queue='due'))['total'],0)

    def test_controller_denies_nonadmin_before_read_or_write(self):
        ctl=TrackingController.__new__(TrackingController)
        class Gate:
            def _admin(self,user):raise PermissionError('admin_required')
        ctl.admin=Gate()
        for action in ('rpg_list','rpg_detail','rpg_followup','rpg_audience','rpg_email_export'):
            with self.assertRaises(PermissionError):ctl.post('viewer',dict(kind='hermes_customer_tracking',action=action))

    def test_coupon_audience_matches_all_pages_with_deliverable_unique_emails(self):
        game = self.snap['members']['456']
        for i in range(32):
            cid = 'extra-' + str(i)
            email = f'player{i}@example.invalid'
            game[cid] = dict(game['a'], id=cid, email=email, tier='high')
        game['extra-31']['email'] = ' PLAYER0@example.invalid '
        game['extra-30']['email'] = 'address missing'
        fields = dict(game='456', tier='high', q='extra-')
        one = self.app.handle('u','rpg_list',fields)
        two = self.app.handle('u','rpg_list',dict(fields,page=2))
        self.assertEqual((len(one['items']),len(two['items'])),(25,7))
        plan = self.app.handle('u','rpg_audience',fields)
        self.assertEqual((plan['matched'],plan['count'],plan['invalid'],plan['duplicates']),(32,30,1,1))
        self.assertEqual(plan['members'],sorted(f'player{i}@example.invalid' for i in range(30)))
        self.assertEqual(self.app.handle('u','rpg_audience',dict(fields,page=2)),plan)
        self.assertEqual(self.app.handle('u','rpg_audience',dict(fields,game='552'))['count'],0)
        self.assertEqual(self.app.handle('u','rpg_audience',dict(fields,queue='due'))['count'],0)
        self.app.error = True
        with self.assertRaisesRegex(ValueError,'publication_unavailable'):
            self.app.handle('u','rpg_audience',fields)

    def test_email_export_removes_known_suppressions_across_all_pages(self):
        people=self.snap['members']['456']
        for i in range(32):
            cid='export-'+str(i)
            people[cid]=dict(people['a'],id=cid,email=f'player{i}@example.invalid')
        people['export-29']['email']=' PLAYER0@example.invalid '
        people['export-30']['email']='invalid'
        people['export-31']['email']='no；mail@example.invalid'
        fields=dict(game='456',q='export-',page=2)
        blocked={'player3@example.invalid':{'list_unsubscribe'},'player7@example.invalid':{'bounce'}}
        with patch('rpg_customers.read_coupon_activity',return_value={'suppressed':blocked}) as read:
            result=self.app.handle('u','rpg_email_export',fields)
            read.assert_called_once_with(suppressions=True)
        self.assertEqual((result['matched'],result['count'],result['duplicates'],result['invalid'],result['suppressed']),(32,27,1,2,2))
        self.assertEqual(result['members'],sorted(f'player{i}@example.invalid' for i in range(29) if i not in (3,7)))
        self.assertEqual(result['audienceFingerprint'],self.app.handle('u','rpg_audience',fields)['fingerprint'])
        with patch('rpg_customers.read_coupon_activity',return_value=None):
            with self.assertRaisesRegex(ValueError,'suppression_unavailable'):
                self.app.handle('u','rpg_email_export',fields)
if __name__=='__main__':unittest.main()
