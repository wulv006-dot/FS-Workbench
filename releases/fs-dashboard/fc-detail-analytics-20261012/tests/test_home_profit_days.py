from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from threading import Event
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / 'source'), str(BASE.parent / 'dashboard-refresh-20261025/source'),
                str(BASE.parent / 'management-november-20261103/source'),
                str(BASE.parent / 'shipping-profit-20261024/source'),
                str(BASE.parent / 'fs-revision-20261015/cleanup/candidate')]
from business_shipping import filters, project
from daily_archive import Archive, SCHEDULER_SCOPE
from live_summary import CONTRACT
from profit_queries import ProfitQueries
from home_closed import PROFILES
from home_snapshot import BJ, selector, signature
from home_worker import Publications


class ClosedProfitDays(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.today = datetime.now(timezone(timedelta(hours=8))).date()
        self.day = (self.today - timedelta(days=1)).isoformat()
        self.store = Archive(self.root / 'archive', lambda: self.today)
        self.cache = self.root / 'profit-days'
        self.profiles = {'D4': ('D4', 'D4', 456, 456, 'rpg')}
        self.selector = dict(profile='D4', grain='day', start=self.day, end=self.day,
                             profit_site='all', profit_category='-1', profit_basis='shipping',
                             profit_source='order-shipping-v1', admin_site='all', contractId=CONTRACT,
                             authorization_scope=SCHEDULER_SCOPE)
        self.period = dict(start=self.day+' 00:00', end=self.today.isoformat()+' 00:00')
        self.reader = ProfitQueries(self.profiles, None, Mock(), None, self.cache)
        self.reader.expected['D4'] = dict(sites='all-websites', gid='456', tid='-1',
                                          status='-1', aid='0', delivery='shipping')

    def archive(self, rows, *, selector=None, change=None, stamp=None):
        selector = selector or self.selector
        q = dict(selector, period=self.period)
        shipping = project(dict(filters=filters(q), headers=['游戏','￥销售总额','￥采购总额','利润率','订单总数','交易总数'],
                                rows=rows), q)
        stamp = shipping['capturedAt'] = stamp or shipping['capturedAt']
        shipping['stale'] = False
        value = dict(status='available', stale=False, query=q, generatedAt=stamp,
                     profile=dict(key='D4', period=self.period, shipping=shipping),
                     sources=dict(Shipping=dict(status='available', stale=False, capturedAt=stamp)))
        if change:
            change(value)
        self.store.put('summary', selector, value)

    def test_ordinary_history_reads_verified_closed_shipping_without_queueing(self):
        from home_profit_days import warm_day
        self.archive([['456 | D4', '18', '21', '-16.67%', '2', '3']])
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'published')
        code, response = self.reader.get(self.selector, 'catalog', self.today)
        self.assertEqual((code, response['status'], response['missingDays']), (200, 'available', []))
        row, = response['history']['daily']
        self.assertEqual((row['date'], row['profitCny'], row['orders'], row['period']),
                         (self.day, -3, 2, self.period))
        self.reader.pool.submit.assert_not_called()

    def test_confirmed_empty_day_and_absent_day_remain_distinct(self):
        from home_profit_days import warm_day
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'archive_missing')
        self.assertFalse(self.cache.exists())
        self.archive([])
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'published')
        _, response = self.reader.get(self.selector, 'catalog', self.today)
        row, = response['history']['daily']
        self.assertEqual((row['salesCny'], row['profitCny'], row['orders'], row['profitMarginPct']),
                         (0, 0, 0, None))

    def test_ordinary_shipping_obeys_current_source_withdrawal_and_recovery(self):
        from home_profit_days import warm_day
        self.archive([])
        warm_day(self.store, self.reader, 'D4', self.day)
        pub = Publications(self.root / 'fc-home')
        rev = signature(json.loads((BASE/'source/fc_detail_config.json').read_bytes()))
        now = datetime.now(BJ)
        main = selector('yesterday', 'main', now, rev)
        goal = selector('month', 'goal', now, rev)
        pub.publish(main, {}, now)
        self.assertEqual(self.reader.get(self.selector, 'catalog', self.today)[1]['cachedDays'], 1)
        pub.deny([goal], now)
        self.assertEqual(self.reader.get(self.selector, 'catalog', self.today)[0], 200)
        pub.deny([main], now)
        code, response = self.reader.get(self.selector, 'catalog', self.today)
        self.assertEqual((code, response['status']), (403, 'denied'))
        self.assertNotIn('history', response)
        self.reader.pool.submit.assert_not_called()
        pub.publish(goal, {}, now)
        self.assertEqual(self.reader.get(self.selector, 'catalog', self.today)[0], 403)
        pub.publish(main, {}, now)
        code, response = self.reader.get(self.selector, 'catalog', self.today)
        self.assertEqual((code, response['status'], response['cachedDays']), (200, 'available', 1))

    def test_uses_only_exact_nightly_selection_and_never_exposes_personal_fields(self):
        from home_profit_days import warm_day
        for selector in (dict(self.selector, authorization_scope='another-reader'),
                         dict(self.selector, profit_site='main', admin_site='266')):
            self.archive([], selector=selector)
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'archive_missing')
        self.archive([], change=lambda value: value['profile'].update(supplement={'private':'personal'}))
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'published')
        _, response = self.reader.get(self.selector, 'catalog', self.today)
        self.assertNotIn('personal', str(response))

    def test_retains_newer_day_and_rejects_conflicting_same_time(self):
        from home_profit_days import warm_day
        self.archive([])
        warm_day(self.store, self.reader, 'D4', self.day)
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'retained')
        old = self.reader.load('D4', self.day)
        self.reader.save(dict(old, orders=3))
        with self.assertRaisesRegex(ValueError, 'conflicting_shipping_observation'):
            warm_day(self.store, self.reader, 'D4', self.day)
        stamp = datetime.now(timezone.utc).isoformat()
        self.reader.save(dict(old, orders=4, capturedAt=stamp, latestAttemptAt=stamp))
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'retained')
        self.assertEqual(self.reader.load('D4', self.day)['orders'], 4)

    def test_same_time_disagreement_withholds_only_that_day_until_newer_observation(self):
        from home_profit_days import warm_day
        stamp = datetime.now(timezone.utc) - timedelta(seconds=5)
        self.archive([['456 | D4','100','75','25%', '2','3']], stamp=stamp.isoformat())
        warm_day(self.store, self.reader, 'D4', self.day)
        earlier = (self.today - timedelta(days=2)).isoformat()
        row = self.reader.load('D4', self.day)
        self.reader.save(dict(row, date=earlier, period=dict(start=earlier+' 00:00', end=self.day+' 00:00')))
        self.archive([['456 | D4','100','55','45%', '4','5']], stamp=stamp.isoformat())
        with self.assertRaisesRegex(ValueError, 'conflicting_shipping_observation'):
            warm_day(self.store, self.reader, 'D4', self.day)
        query = dict(self.selector, start=earlier)
        code, response = self.reader.get(query, 'catalog', self.today)
        self.assertEqual((code, response['status'], response['missingDays']), (200, 'partial', [self.day]))
        self.assertEqual(response['reviewDays'], [self.day])
        self.assertEqual(response['lastError'], 'conflicting_shipping_observation')
        self.assertEqual([(r['date'], r['profitCny']) for r in response['history']['daily']], [(earlier, 25)])
        self.reader.pool.submit.assert_not_called()
        self.archive([['456 | D4','100','55','45%', '4','5']], stamp=(stamp+timedelta(seconds=1)).isoformat())
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'published')
        _, response = self.reader.get(query, 'catalog', self.today)
        self.assertEqual((response['status'], response['missingDays']), ('available', []))
        self.assertEqual([r['profitCny'] for r in response['history']['daily']], [25, 45])

    def test_late_on_demand_completion_and_newer_on_demand_revision(self):
        import profit_queries
        from home_profit_days import warm_day
        stamp = datetime.now(timezone.utc) - timedelta(seconds=5)
        self.archive([['456 | D4','100','75','25%', '2','3']], stamp=stamp.isoformat())
        older = self.store.get('summary', self.selector)['profile']['shipping']
        observed, finish = Event(), Event()
        normalise = profit_queries.normalise
        def pause_after_observation(raw, expected):
            row = normalise(raw, expected)
            observed.set()
            if not finish.wait(10):
                raise TimeoutError('writer did not resume')
            return row
        def current():
            _, response = self.reader.get(self.selector, 'read', self.today)
            row, = response['history']['daily']
            return (row['profitCny'], row['orders'], row['transactions'], row['capturedAt'])
        def writer(pool, value):
            worker = ProfitQueries(self.profiles, lambda *args: {self.day:value}, pool, self.root, self.cache)
            worker.expected = self.reader.expected
            return worker
        with ThreadPoolExecutor(1) as pool, patch.object(profit_queries, 'normalise', pause_after_observation):
            try:
                self.assertEqual(writer(pool, older).get(self.selector, 'old', self.today)[1]['status'], 'pending')
                self.assertTrue(observed.wait(5))
                newer = (stamp + timedelta(seconds=1)).isoformat()
                self.archive([['456 | D4','100','55','45%', '4','5']], stamp=newer)
                warm_day(self.store, self.reader, 'D4', self.day)
                self.assertEqual(current(), (45, 4, 5, newer))
            finally:
                finish.set()
        self.assertEqual(current(), (45, 4, 5, newer))
        latest = (stamp + timedelta(seconds=2)).isoformat()
        self.archive([['456 | D4','100','50','50%', '6','7']], stamp=latest)
        latest_raw = self.store.get('summary', self.selector)['profile']['shipping']
        with ThreadPoolExecutor(1) as pool:
            writer(pool, latest_raw).get(dict(self.selector, refresh=True), 'new', self.today)
        self.assertEqual(current(), (50, 6, 7, latest))
        self.archive([['456 | D4','100','75','25%', '2','3']], stamp=stamp.isoformat())
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'retained')
        self.assertEqual(current(), (50, 6, 7, latest))
        stale = dict(self.reader.load('D4', self.day), capturedAt=stamp.isoformat(),
                     latestAttemptAt=stamp.isoformat(), costCny=75, profitCny=25, profitMarginPct=25,
                     orders=2, transactions=3)
        self.reader.save(stale)
        self.assertEqual(current(), (50, 6, 7, latest))

    def test_existing_valid_day_survives_an_absent_archive(self):
        from home_profit_days import warm_day
        self.archive([])
        warm_day(self.store, self.reader, 'D4', self.day)
        empty = Archive(self.root/'empty', lambda: self.today)
        self.assertEqual(warm_day(empty, self.reader, 'D4', self.day), 'retained')

    def test_prewarm_does_not_evict_an_unrelated_day_when_the_shared_cache_is_full(self):
        from home_profit_days import warm_day
        self.archive([])
        self.cache.mkdir()
        for i in range(8192):
            (self.cache / (f'{i:064x}'+'.json')).touch()
        self.assertEqual(warm_day(self.store, self.reader, 'D4', self.day), 'cache_full')
        self.assertEqual(len(list(self.cache.glob('*.json'))), 8192)
        self.assertTrue((self.cache / ('0'*64+'.json')).is_file())

    def test_full_ordinary_cache_preserves_dispute_until_strictly_newer_observation(self):
        import os
        from home_profit_days import warm_day
        stamp = datetime.now(timezone.utc) - timedelta(seconds=5)
        self.archive([['456 | D4','100','75','25%', '2','3']], stamp=stamp.isoformat())
        warm_day(self.store, self.reader, 'D4', self.day)
        row = self.reader.load('D4', self.day)
        self.archive([['456 | D4','100','55','45%', '4','5']], stamp=stamp.isoformat())
        with self.assertRaisesRegex(ValueError, 'conflicting_shipping_observation'):
            warm_day(self.store, self.reader, 'D4', self.day)
        marker = self.cache/(self.reader.key('D4', self.day)+'.json')
        os.utime(marker, (1,1))
        for i in range(8191):
            (self.cache/(f'{i:064x}.json')).write_text('{}')
        other = (self.today-timedelta(days=2)).isoformat()
        self.reader.save(dict(row, date=other, period=dict(start=other+' 00:00', end=self.day+' 00:00')))
        self.assertEqual(len(list(self.cache.glob('*.json'))), 8192)
        with self.assertRaisesRegex(ValueError, 'conflicting_shipping_observation'):
            warm_day(self.store, self.reader, 'D4', self.day)
        _, response = self.reader.get(dict(self.selector, start=other), 'control', self.today)
        self.assertEqual(response['reviewDays'], [self.day])
        self.assertEqual([(r['date'],r['profitCny']) for r in response['history']['daily']], [(other,25)])
        self.reader.pool.submit.assert_not_called()
        self.archive([['456 | D4','100','55','45%', '4','5']], stamp=(stamp+timedelta(seconds=1)).isoformat())
        self.assertEqual(warm_day(self.store,self.reader,'D4',self.day), 'published')
        self.assertEqual(self.reader.get(self.selector,'resolved',self.today)[1]['history']['daily'][0]['profitCny'],45)

    def test_mismatched_units_and_denied_shipping_do_not_become_zero(self):
        from home_profit_days import warm_day
        for change in (lambda v: v['profile']['shipping']['metrics']['profitCny'].update(unit='USD'),
                       lambda v: v['sources']['Shipping'].update(status='denied'),
                       lambda v: v['profile']['shipping']['filters'].update(gid='552')):
            with self.subTest(change=change):
                self.archive([], change=change)
                with self.assertRaises(ValueError):
                    warm_day(self.store, self.reader, 'D4', self.day)
                self.assertFalse(self.cache.exists())

    def test_withdrawn_source_and_first_day_publish_no_rows(self):
        from home_profit_days import warm_month
        self.archive([])
        definitions = {p:(p,p,0,0,'rpg') for p in PROFILES}
        result = warm_month(self.store, definitions, self.cache, self.today, lambda _: True)
        self.assertEqual({gap['profile'] for gap in result['gaps']}, set(PROFILES))
        self.assertEqual(result['counts'], {})
        result = warm_month(self.store, definitions, self.cache, self.today.replace(day=1), lambda _: False)
        self.assertEqual(result, {'counts':{}, 'gaps':[]})
        self.assertFalse(self.cache.exists())
