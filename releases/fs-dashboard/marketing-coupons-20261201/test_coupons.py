import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock
import coupon_workbench as app
from coupon_admin import Rejected, redemption

class Coupons(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.old=app.STORE
        self.addCleanup(setattr,app,'STORE',self.old)
        app.STORE=Path(temp.name)
        self.api=Mock()
        self.form=dict(name='测试模板',creator='  张三  ',scene='后台定向',businessCode='',type='percent',
            validity='relative',days=7,site='MMOEXP',siteId=266,game='不限',gameId=0,category='通用',
            minimum=10,value=90,cap=0,perUser=1,limit=0,stack=False,url='/',note='')
        self.op=dict(operation=str(uuid.uuid4()),form=self.form)

    def test_draft_ownership_version_and_idempotency(self):
        key=app.save(self.api,'chenchao',self.op)['id']
        self.assertEqual(app.save(self.api,'chenchao',self.op)['id'],key)
        body=dict(id=key,version=1,form=self.form)
        with self.assertRaises(ValueError):app.save(self.api,'wulv',body)
        app.save(self.api,'chenchao',body)
        with self.assertRaises(ValueError):app.save(self.api,'chenchao',body)
        with app.database() as db:
            row=db.execute('SELECT * FROM drafts').fetchone()
            self.assertEqual(json.loads(row['data'])['creator'],'张三')
            self.assertEqual(row['actor'],'chenchao')
        self.api.request.assert_not_called()

    def test_denied_create_preserves_draft(self):
        key=app.save(self.api,'chenchao',self.op)['id']
        self.api.listing.return_value={'list':[],'total':0}
        self.api.request.side_effect=Rejected('拒绝')
        with self.assertRaises(Rejected):app.save(self.api,'chenchao',dict(id=key,version=1,status=1),True)
        with app.database() as db:self.assertIsNone(db.execute('SELECT busy FROM drafts').fetchone()[0])

    def test_workspace_backup_dedup_and_signature(self):
        app.save(self.api,'chenchao',self.op)
        with app.database() as db:
            backup=app.coupon_backup.export(db,app.STORE,'chenchao')
            counts=app.coupon_backup.restore(db,app.STORE,'chenchao',backup)
            self.assertEqual(sum(counts.values()),0)
            with self.assertRaises(ValueError):app.coupon_backup.restore(db,app.STORE,'wulv',backup)
            backup['payload']['tables']['drafts'][0]['actor']='wulv'
            with self.assertRaises(ValueError):app.coupon_backup.restore(db,app.STORE,'chenchao',backup)

    def test_batch_timeout_does_not_send_twice(self):
        self.api.request.return_value={'row':{'id':5,'fetch_scene':4,'status':1,'site_id':266,'time_effect':2}}
        body=dict(operation=str(uuid.uuid4()),name='TEST',couponId=5,siteId=266,members=['test@example.com','TEST@example.com'])
        key=app.batch_draft(self.api,'chenchao',body)['id']
        self.api.request.side_effect=[self.api.request.return_value,TimeoutError()]
        self.assertEqual(app.grant(self.api,'chenchao',key)['batch']['state'],'unknown')
        self.assertEqual(app.grant(self.api,'chenchao',key)['batch']['state'],'unknown')
        self.assertEqual(sum('import' in call.args[0] for call in self.api.request.call_args_list),1)

    def test_async_and_independent_paid_amount(self):
        b={'name':'TEST','members':['test@example.com']}
        app.record_result(b,{'mode':'async','job_id':'12'});self.assertEqual(b['state'],'pending')
        app.record_result(b,{'rows':[{'email':'test@example.com','member_coupon_id':5}],'job_id':'12','success':1,'failed':0})
        self.assertEqual(b['state'],'done')
        r=redemption(dict(id=1,coupon_id=1,title='券',order_no='T',status=1,use_time=None,member={'usname':'t***@example.com'},
                          order={'before_discount':'10'},repurchase_count=None))
        self.assertIsNone(r['paidAmount']);self.assertIsNone(r['repeatCount']);self.assertEqual(r['memberEmail'],'')

if __name__=='__main__': unittest.main()
