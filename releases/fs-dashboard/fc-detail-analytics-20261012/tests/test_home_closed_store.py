from datetime import date, datetime, timedelta
import json
from pathlib import Path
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

    def test_shared_main_never_adds_rankings_from_an_earlier_capture(self):
        packet = {**self.packet,'profile':'MMOEXP','part':'main'}
        self.store(packet)
        old = Publications(self.root / 'fc-home')
        newer = {**self.data,'profile':{**self.source,'supplement':{'capturedAt':self.at.isoformat()}}}
        old.publish(selector('yesterday','main',self.at,self.revision),newer,self.at)
        _, got = read(self.root,{**self.q,'profile':['FC27'],'part':['main']},self.revision,self.at)
        self.assertEqual(got['data'],newer)
        self.assertNotIn('sourceVersion', got)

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
