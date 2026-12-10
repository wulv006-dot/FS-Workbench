from contextlib import closing
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / 'source'), str(BASE.parent / 'dashboard-refresh-20261025/source')]
from fc_detail import FCDetails, atomic
from home_closed_store import location, projection_revision, publish, read
from home_snapshot import BJ, selector, signature
from home_worker import Publications


class ClosedEntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.revision = signature({'enabled': True})
        self.at = datetime(2026, 5, 9, 0, 30, tzinfo=BJ)
        self.q = dict(mode=['fc-detail'], profile=['D4'], home=['yesterday'], part=['summary'], anchor=['2026-05-09'])
        self.source = dict(supplement={'capturedAt': '2026-05-09T00:11:00+08:00'},
                           primary={'capturedAt': '2026-05-09T00:12:00+08:00'})
        self.data = dict(profile=self.source, query={'start':'2026-05-08','end':'2026-05-08',
                         'period':{'start':'2026-05-08 00:00', 'end':'2026-05-09 00:00'}},
                         sourceArchive={'version':'exact-1'})
        self.packet = dict(profile='D4', period='yesterday', part='summary', anchor='2026-05-09',
                           publishedAt=self.at.isoformat(), sourceVersion='exact-1', data=self.data,
                           revision=projection_revision(self.revision))

    def store(self, packet):
        atomic(location(self.root, packet['profile'], packet['period'], packet['part']), packet)

    def test_authenticated_handler_cold_selection_creates_no_queue_or_file(self):
        handler = FCDetails(Mock(), self.root / 'fc-detail', config={'enabled':True})
        today = datetime.now(BJ).date().isoformat()
        status, value = handler.get({**self.q,'anchor':[today]})
        self.assertEqual((status, value['status']), (200, 'not_ready'))
        handler.pool.submit.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertEqual(read(self.root,{**self.q,'anchor':['1999-01-01']},self.revision,self.at)[0],409)

    def test_cold_midnight_returns_real_prior_cutoff_and_month_start_has_no_requestable_rows(self):
        self.store(self.packet)
        status, current = read(self.root, self.q, self.revision, self.at)
        self.assertEqual((status,current['sourceCutoff'],current['stale']), (200,'2026-05-09 00:00',False))
        next_day = self.at + timedelta(days=1)
        _, retained = read(self.root,{**self.q,'anchor':['2026-05-10']},self.revision,next_day)
        self.assertTrue(retained['retained'] and retained['stale'])
        self.assertEqual(retained['data']['query']['start'],'2026-05-08')
        _, empty = read(self.root,{**self.q,'home':['month-closed'],'anchor':['2026-06-01']},
                        self.revision,datetime(2026,6,1,tzinfo=BJ))
        self.assertEqual(empty['status'],'not_ready')

    def test_current_and_original_source_withdrawal_defeat_retained_packets(self):
        old = Publications(self.root / 'fc-home')
        old.deny([selector('yesterday','main',self.at,self.revision)],self.at,'order_login_lost')
        # not_ready would let a browser keep an earlier success during a withdrawal.
        self.assertEqual(read(self.root,self.q,self.revision,self.at)[0], 403)
        self.store(self.packet)
        for at in (self.at, self.at+timedelta(days=1)):
            code, value = read(self.root,{**self.q,'anchor':[at.date().isoformat()]},self.revision,at)
            self.assertEqual((code,value['reason']), (403,'order_login_lost'))

    def test_source_recovery_survives_ordinary_week_failure_until_new_withdrawal(self):
        old = Publications(self.root/'fc-home')
        self.store(self.packet)
        keys = {period:selector(period,'main',self.at,self.revision) for period in ('week','month','yesterday')}
        def status():
            return read(self.root,self.q,self.revision,self.at)[0]
        old.deny(keys.values(),self.at,'order_login_lost')
        self.assertEqual(status(),403)
        old.publish(keys['yesterday'],self.data,self.at+timedelta(minutes=1))
        self.assertEqual(status(),200)
        old.failed(keys['week'],'source_timeout',self.at+timedelta(minutes=2))
        self.assertEqual(status(),200)
        # The directly withdrawn old week still follows its own native receipt.
        self.assertEqual(read(self.root,{**self.q,'profile':['FC27'],'home':['week'],'part':['main']},
                              self.revision,self.at)[0],403)
        old.deny(keys.values(),self.at+timedelta(minutes=3),'order_login_lost')
        self.assertEqual(status(),403)

    def test_shared_main_never_adds_rankings_from_an_earlier_capture(self):
        packet = {**self.packet,'profile':'MMOEXP','part':'main'}
        self.store(packet)
        old = Publications(self.root / 'fc-home')
        newer = {**self.data,'profile':{**self.source,'supplement':{'capturedAt':self.at.isoformat()}}}
        old.publish(selector('yesterday','main',self.at,self.revision),newer,self.at)
        _, got = read(self.root,{**self.q,'profile':['FC27'],'part':['main']},self.revision,self.at)
        self.assertEqual(got['data'],newer)
        self.assertNotIn('sourceVersion', got)

    def test_ranked_native_main_is_selected_whole_for_both_closed_periods(self):
        old = Publications(self.root / 'fc-home')
        for period, start, sales, orders, other in (
            ('yesterday', '2026-05-08', 28183.25, 899, 28183.25),
            ('week', '2026-05-02', 228089.62, 7056, 228084.18),
        ):
            with self.subTest(period=period):
                query = {**self.data['query'], 'start':start, 'period':{
                    'start':start+' 00:00', 'end':'2026-05-09 00:00'}}
                games = [dict(adminGameId=4, orders=orders-1, revenueUsd=sales-10),
                         dict(adminGameId=27, orders=1, revenueUsd=10)]
                admin = {**self.source['supplement'], 'dimensions':{'games':games},
                         'metrics':{'revenueUsd':{'value':sales}, 'orders':{'value':orders}}}
                native = {**self.data, 'query':query, 'profile':{**self.source,'supplement':admin}}
                newer = {**self.data, 'query':query, 'profile':{**self.source,'supplement':{
                    'capturedAt':self.at.isoformat(), 'dimensions':{}, 'metrics':{
                        'revenueUsd':{'value':other}, 'orders':{'value':orders-int(period=='week')}}}}}
                packet = {**self.packet, 'profile':'MMOEXP', 'part':'main', 'period':period, 'data':native}
                key = selector(period,'main',self.at,self.revision)
                old.publish(key,newer,self.at)
                q = {**self.q,'profile':['FC27'],'part':['main'],'home':[period]}
                self.store(packet)
                code, chosen = read(self.root,q,self.revision,self.at)
                self.assertEqual((code,chosen['data']), (200,native))
                self.assertEqual((chosen['sourceVersion'],chosen['sourceCutoff']), ('exact-1','2026-05-09 00:00'))
                for rows in (None, [], [{**games[0],'revenueUsd':None}], games[:1],
                             [games[0],{**games[1],'orders':0}]):
                    with self.subTest(rows=rows):
                        incomplete = {**admin,'dimensions':{'games':rows}}
                        self.store({**packet,'data':{**native,'profile':{**self.source,'supplement':incomplete}}})
                        self.assertEqual(read(self.root,q,self.revision,self.at)[1]['data'],newer)
                for change in ({'failure':'source_timeout'}, {'sourceVersion':'another-native-version'}):
                    self.store({**packet,**change})
                    self.assertEqual(read(self.root,q,self.revision,self.at)[1]['data'],newer)
                self.store(packet)
                old.deny([key],self.at,'order_login_lost')
                self.assertEqual(read(self.root,q,self.revision,self.at)[0],403)
                old.publish(key,newer,self.at)

    def test_next_day_packet_cannot_reset_a_withdrawal_and_recovery_requires_the_source(self):
        old = Publications(self.root/'fc-home')
        old.deny([selector('yesterday','main',self.at,self.revision)], self.at, 'order_login_lost')
        later = self.at+timedelta(days=1)
        q = {**self.q, 'anchor':[later.date().isoformat()]}
        key = ('D4','yesterday','summary')
        with patch('home_closed_store.build_cells', return_value=[(key,self.data,None)]):
            publish(self.root, {}, {'enabled':True}, Mock(), later, Mock(), lambda:None)
        self.assertEqual(read(self.root,q,self.revision,later)[0],403)
        # Native snapshots eventually age out. Preheating a new anchor is no authorization receipt.
        with closing(sqlite3.connect(old.path)) as db, db:
            db.execute('DELETE FROM snapshots')
        old.failed(selector('yesterday','main',later,self.revision),'collector_busy',later)
        old.publish(selector('month','goal',later,self.revision),self.data,later)
        self.assertEqual(read(self.root,q,self.revision,later)[0],403)
        old.publish(selector('yesterday','main',later,self.revision),self.data,later)
        self.assertEqual(read(self.root,q,self.revision,later)[1]['status'],'available')
        old.failed(selector('yesterday','main',later,self.revision),'source_timeout',later)
        self.assertEqual(read(self.root,q,self.revision,later)[1]['status'],'available')

    def test_week_uses_actual_source_watermarks_and_withdrawal_precedes_every_return(self):
        old = Publications(self.root/'fc-home')
        q = {**self.q,'part':['detail'],'profile':['FC27'],'home':['week']}
        key = selector('week','detail',self.at,self.revision)
        start, middle, end = '2026-05-02 00:00', '2026-05-08 00:00', '2026-05-09 00:00'
        span = dict(start=start,end=end)
        def detail(amount, hour, split=False):
            def row(lo,hi,h):
                return dict(start=lo,end=hi,readAt=f'2026-05-09T{h:02d}:00:00+08:00')
            rows = [row(start,middle,hour),row(middle,end,hour)] if split else [row(start,end,hour)]
            return {'all':dict(inputCoverage=rows,source_period=span,fc_dashboard={'totals':{'gross_profit_cny':amount}})}
        old.publish(key,detail(20,1,True),self.at)
        def get(denied=None):
            return read(self.root,q,self.revision,self.at,denied_detail=denied)
        def gross():
            return get()[1]['data']['all']['fc_dashboard']['totals']['gross_profit_cny']
        deny = Mock(return_value=True)
        self.assertEqual(get(deny)[0],403)
        deny.assert_called_with('2026-05-02','2026-05-08')
        from home_closed import detail_key
        handler = FCDetails(Mock(),self.root/'fc-detail',config={'enabled':True})
        handler.denied.add(detail_key('2026-05-08 00:00','2026-05-08 23:00',handler.config))
        with patch('home_closed_store.read',side_effect=lambda root,params,rev,**kw:read(root,params,rev,self.at,**kw)):
            self.assertEqual(handler.get(q)[0],403)
            handler.denied.clear()
            self.assertEqual(handler.get(q)[1]['status'],'available')
        handler.pool.submit.assert_not_called()
        packet = {**self.packet,'profile':'FC27','period':'week','part':'detail','data':detail(30,2)}
        self.store({**packet,'revision':'obsolete'})
        self.assertEqual(get(deny)[0],403)
        self.store(packet)
        self.assertEqual((gross(),get(deny)[0]),(30,403))
        # Reverse the actual source ages while keeping the publication clock fixed.
        old.publish(key,detail(40,3,True),self.at)
        self.assertEqual(gross(),40)
        self.store({**packet,'data':detail(40,3)})
        self.assertEqual(gross(),40)
        mixed = detail(45,4,True)
        mixed['all']['inputCoverage'][0]['readAt'] = '2026-05-09T02:00:00+08:00'
        self.store({**packet,'data':mixed})
        self.assertEqual(get()[1]['failure'],'home_detail_source_revision_conflict')
        old.deny([key],self.at,'order_login_lost')
        self.assertEqual(get()[0],403)

    def test_repeating_same_native_revision_keeps_publication_and_failure_marks_it_stale(self):
        key = ('D4','yesterday','summary')
        emit = Mock()
        with patch('home_closed_store.build_cells', return_value=[(key,self.data,None)]):
            for _ in range(2):
                publish(self.root,{}, {'enabled':True}, Mock(),self.at,emit,lambda:None)
        self.assertEqual(emit.call_count,1)
        with patch('home_closed_store.build_cells', return_value=[(key,None,'home_closed_archive_invalid')]):
            publish(self.root,{}, {'enabled':True}, Mock(),self.at,emit,lambda:None)
        _, got = read(self.root, self.q, self.revision, self.at)
        self.assertTrue(got['stale'])
        self.assertEqual(got['failure'],'home_closed_archive_invalid')


if __name__ == '__main__':
    unittest.main()
