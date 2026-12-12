from decimal import Decimal
from datetime import datetime, timezone
from itertools import accumulate
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from domain import calculate, tier_totals, validate, validate_row


SETTINGS = {
    'enabled': False,
    'interval_minutes': 60,
    'cny_per_token': '0.1',
    'usd_per_cny': '0.138',
    'multiplier': '1.4',
}
RATES = {'PS': '0.0572', 'XBOX': '0.0567', 'PC': '0.0753'}
LEVELS = ','.join(f'{tokens} tokens' for tokens in range(0, 2001, 100))


class GalleryQuoteTests(unittest.TestCase):
    def test_default_token_prices_match_the_business_table(self):
        quote = calculate(SETTINGS, RATES)
        expected = {
            0: '0', 100: '1.93', 200: '3.86', 300: '5.80', 400: '7.73',
            500: '9.66', 1000: '19.32', 1300: '25.12', 1500: '28.98', 2000: '38.64',
        }
        for prices in quote['prices']['your'].values():
            tiers = list(accumulate(map(Decimal, prices.split(','))))
            self.assertEqual(len(tiers), 21)
            self.assertEqual({tokens: tiers[tokens // 100] for tokens in expected},
                             {tokens: Decimal(price) for tokens, price in expected.items()})
            self.assertEqual(prices.split(',')[:5], ['0', '1.93', '1.93', '1.94', '1.93'])
        self.assertEqual(quote['details'][1]['token_base_usd'], '1.38')

    def test_bundle_prices_include_one_k_per_token_and_round_half_up(self):
        quote = calculate(SETTINGS, RATES)
        self.assertEqual(quote['details'][5]['coins_k'], 500)
        self.assertEqual(quote['details'][5]['platforms']['PS']['coins_usd'], '28.6000')
        ps_prices = quote['prices']['provided']['PS'].split(',')
        self.assertEqual(ps_prices[:5], ['0', '7.65', '7.65', '7.66', '7.65'])
        self.assertEqual(sum(map(Decimal, ps_prices[:6])), Decimal('38.26'))
        self.assertEqual(sum(map(Decimal, ps_prices)), Decimal('153.04'))
        self.assertEqual(sum(map(Decimal, ps_prices[6:])), Decimal('114.78'))
        self.assertEqual(quote['details'][20]['platforms']['PS']['provided'], '153.04')
        for platform in RATES:
            for package in ('provided', 'your'):
                increments = list(map(Decimal, quote['prices'][package][platform].split(',')))
                totals = [Decimal(row['platforms'][platform][package]) for row in quote['details']]
                for start in range(20):
                    for end in range(start + 1, 21):
                        self.assertEqual(sum(increments[start + 1:end + 1]), totals[end] - totals[start])
        # At 100 tokens the exact sum ends in 0.005.
        rounded = calculate({**SETTINGS, 'cny_per_token': '0.00005',
                             'usd_per_cny': '1', 'multiplier': '1'},
                            {**RATES, 'PS': '0.0001'})
        self.assertEqual(rounded['prices']['provided']['PS'].split(',')[1], '0.02')
        # Round the unrounded token-plus-coins total exactly once.
        half_cent = calculate(SETTINGS, {**RATES, 'PS': '0.05725'})
        self.assertEqual(half_cent['prices']['provided']['PS'].split(',')[1], '7.66')
        tiny_token = calculate({**SETTINGS, 'cny_per_token': '0.00005',
                                'usd_per_cny': '1', 'multiplier': '1'},
                               {**RATES, 'PS': '0.00005'})
        self.assertEqual(tiny_token['prices']['provided']['PS'].split(',')[1], '0.01')

    def test_token_settings_and_all_three_fresh_rates_are_required(self):
        for key, value in [('cny_per_token', 0), ('usd_per_cny', 'NaN'), ('multiplier', True)]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key + '_invalid'):
                validate({**SETTINGS, key: value})
        with self.assertRaisesRegex(ValueError, 'all_platform_rates_required'):
            calculate(SETTINGS, {'PS': '0.0572', 'PC': '0.0753'})

    def test_admin_row_must_be_the_fixed_all_product_and_have_nonnegative_incremental_tiers(self):
        row = {'id': 188201267, 'mid': 45771463, 'gid': 1327, 'cid': 10969,
               'site_id': 0, 'aid': 21587, 'title': 'Gallery | Coins Provided',
               'more': {'lv': LEVELS, 'lv_price': ','.join(map(str, range(21))),
                        'hour': ','.join(['0'] * 21)}}
        validate_row(row, 'provided', 'PS')
        for key, value in [('id', 178871951), ('mid', 43126323), ('gid', 1), ('cid', 10199),
                           ('site_id', 266), ('aid', 21589), ('title', 'Other product')]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'product_scope_changed'):
                validate_row({**row, key: value}, 'provided', 'PS')
        irregular = {**row['more'], 'lv_price': '0,2,1,' + ','.join(['2'] * 18)}
        validate_row({**row, 'more': irregular}, 'provided', 'PS')
        for invalid in ('0,1', '1,' + ','.join(['2'] * 20), '0,-1,' + ','.join(['2'] * 19)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_row({**row, 'more': {**row['more'], 'lv_price': invalid}}, 'provided', 'PS')


class FakeAdmin:
    def __init__(self):
        self.calls = []
        self.token = None
        self.cache_responses = []
        self.rows = {}
        for platform, aid, coin, your, provided in (
            ('PS', 21587, 163329309, 188199497, 188201267),
            ('XBOX', 21585, 163329275, 188199535, 188201305),
            ('PC', 21589, 163329343, 188199573, 188201343),
        ):
            self.rows[coin] = dict(id=coin, gid=1327, cid=9623, mid=41217957, site_id=0,
                                  aid=aid, title='coins', unit_price=RATES[platform])
            for name, product, model, category in (
                ('Your Coins', your, 45770631, 10967),
                ('Coins Provided', provided, 45771463, 10969),
            ):
                increments = calculate(SETTINGS, RATES)['prices']['your'][platform]
                self.rows[product] = dict(id=product, gid=1327, cid=category, mid=model, site_id=0,
                                         aid=aid, title='Gallery | ' + name,
                                         more={'lv': LEVELS, 'lv_price': increments, 'hour': ','.join(['0'] * 21)})

    def ensure(self):
        return True

    def request(self, path, *, data, token):
        url = urlsplit(path)
        self.calls.append((url.path, parse_qs(url.query), data))
        if url.path == '/admin/index/index':
            result = {'adminInfo': {'username': 'chenchaoapi'}}
        elif url.path == '/admin/goods.GoodsMould/edit':
            mid = int(parse_qs(url.query)['id'][0])
            result = {'row': next({k: v for k, v in row.items() if k not in ('id', 'mid')} | {'id': mid}
                                  for row in self.rows.values() if row['mid'] == mid)}
        elif url.path == '/admin/goods.Goods/edit':
            product = int(parse_qs(url.query)['id'][0])
            if product not in self.rows:
                return 503, b'{"code":0}'
            if data is not None:
                self.rows[product] = data
            result = {'row': self.rows[product]}
        elif url.path == '/admin/tools.Caches/clear':
            if self.cache_responses:
                return self.cache_responses.pop(0)
            result = {}
        else:
            raise AssertionError(path)
        return 200, json.dumps({'code': 1, 'data': result})


def offline_storefront(*, rows):
    raise ValueError('storefront_read_failed:your')


def matching_storefront(*, rows):
    return [
        {'package': package, 'platform': platform, 'product_id': row['id'] + 2,
         'prices': row['more']['lv_price'], 'total': tier_totals(row['more']['lv_price']),
         'matches_admin': True}
        for (package, platform), row in rows.items()
    ]


class CoinScheduleTests(unittest.TestCase):
    def test_only_current_successful_natural_slot_can_release_gallery(self):
        from coin_schedule import ready_coin_slot

        clock = datetime(2026, 12, 4, 6, 20, tzinfo=timezone.utc)
        slot = '2026-12-04T06:15:00+00:00'
        job_id = 'cycle:plan:1796364900:r0'
        with TemporaryDirectory() as root:
            ledger = Path(root, 'ledger.sqlite3')
            db = sqlite3.connect(ledger)
            db.execute('CREATE TABLE pricing_plans (id, body)')
            db.execute('CREATE TABLE durable_jobs (id, kind, state, body)')
            db.execute('INSERT INTO pricing_plans VALUES (?, ?)', ('plan', json.dumps({
                'state': 'ACTIVE', 'write_protocol': 'fc27_curve_v6', 'revision': 12,
            })))
            def receipt(state, status, manual=False, original_id=job_id):
                db.execute('DELETE FROM durable_jobs')
                db.execute('INSERT INTO durable_jobs VALUES (?, ?, ?, ?)', (original_id, 'cycle', state, json.dumps({
                    'plan_id': 'plan', 'revision': 12, 'scheduled_at': slot,
                    'manual_requested': manual, 'result': {'status': status},
                })))
                db.commit()
            for condition in [('running', 'confirmed'), ('done', 'UNKNOWN'), ('done', 'confirmed', True)]:
                receipt(*condition)
                self.assertIsNone(ready_coin_slot(clock, None, ledger))
            receipt('done', 'NO_PRICE_CHANGE')
            self.assertIsNone(ready_coin_slot(clock.replace(minute=19), None, ledger))
            self.assertEqual(ready_coin_slot(clock, None, ledger), slot)
            self.assertIsNone(ready_coin_slot(clock, slot, ledger))
            receipt('done', 'no_price_change', original_id='cycle:plan:1796361300:r0')
            self.assertEqual(ready_coin_slot(clock, None, ledger), slot)
            db.close()


class StorefrontTests(unittest.TestCase):
    def test_embedded_goods_list_uses_266_price_increments_and_fixed_identity(self):
        from storefront import embedded_rows, public_prices

        row = {'id': 188201269, 'mid': 45771463, 'gid': 1327, 'cid': 10969, 'site_id': 266,
               'aid': 21587, 'title': 'Gallery | Coins Provided', 'game_area_format': 'PlayStation 4|5'}
        row['goods_list'] = {'list': {
            label: {'lv': label, 'price': '0' if label == '0 tokens' else '7.65', 'price_discount': 1}
            for label in reversed(LEVELS.split(','))
        }}
        page = '<script>var plConfig = {game: ' + json.dumps({'goods': {'list': [row]}}) + '};</script>'
        self.assertEqual(public_prices(embedded_rows(page), 'provided', 'PS'), ','.join(['0'] + ['7.65'] * 20))
        row['site_id'] = 0
        with self.assertRaisesRegex(ValueError, 'product_scope_changed'):
            public_prices([row], 'provided', 'PS')


class GalleryRunTests(unittest.TestCase):
    def test_one_missing_or_misidentified_rate_aborts_before_gallery_access(self):
        from runner import run_task

        for missing in (True, False):
            admin = FakeAdmin()
            if missing:
                del admin.rows[163329275]
            else:
                admin.rows[163329275]['aid'] = 21589
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'coin_rate_XBOX'):
                run_task({'kind': 'apply', 'settings': SETTINGS}, admin)
            self.assertTrue(all(data is None for _, _, data in admin.calls))
            self.assertTrue(all(int(p['id'][0]) in (163329309, 163329275, 163329343)
                                for _, p, _ in admin.calls if 'id' in p))

    def test_apply_writes_only_changed_new_all_products_and_clears_cache_once(self):
        from runner import run_task

        admin = FakeAdmin()
        with TemporaryDirectory() as root, patch('runner.ROOT', Path(root)):
            job = {'id': 'test', 'kind': 'apply', 'revision': 1, 'settings': SETTINGS}
            run_task(job, admin, storefront_reader=offline_storefront)
            writes = [(path, params) for path, params, data in admin.calls if data is not None]
            self.assertEqual([int(params['id'][0]) for path, params in writes
                              if path == '/admin/goods.Goods/edit'],
                             [188201267, 188201305, 188201343])
            self.assertEqual(writes[-1], ('/admin/tools.Caches/clear', {'server': ['1']}))
            self.assertEqual(len(writes), 4)
            self.assertTrue(all(int(params['id'][0]) in {*admin.rows, 45770631, 45771463}
                                for _, params, _ in admin.calls if 'id' in params))
            self.assertEqual(job['status'], 'confirmed')
            admin.calls.clear()
            second = {**job, 'id': 'repeat'}
            run_task(second, admin, storefront_reader=matching_storefront)
            self.assertTrue(all(data is None for _, _, data in admin.calls))
            self.assertEqual(second['status'], 'confirmed')

    def test_cache_rate_limit_retries_without_replaying_price_writes(self):
        from runner import run_task
        from storage import read

        admin = FakeAdmin()
        admin.cache_responses = [(200, json.dumps({'code': 0, 'msg': '操作过于频繁'}).encode())]
        with TemporaryDirectory() as root, patch('runner.ROOT', Path(root)), patch('time.sleep') as sleep:
            job = {'id': 'apply', 'kind': 'apply', 'revision': 1, 'settings': SETTINGS}
            run_task(job, admin, storefront_reader=offline_storefront)
            saved = read(Path(root, 'jobs', 'apply.json'))

        self.assertEqual(saved['status'], 'confirmed')
        self.assertEqual(saved['cache_status'], 'cleared')
        self.assertEqual(saved['cache_attempts'], ['cache_rate_limited', 'cleared'])
        self.assertEqual([path for path, _, data in admin.calls if data is not None],
                         ['/admin/goods.Goods/edit'] * 3 + ['/admin/tools.Caches/clear'] * 2)
        sleep.assert_called_once_with(31)

    def test_exhausted_cache_retries_leave_confirmed_prices_and_retry_on_unchanged_run(self):
        from runner import run_task
        from storage import read

        admin = FakeAdmin()
        admin.cache_responses = [(200, b'{"code":0}')] * 3
        with TemporaryDirectory() as root, patch('runner.ROOT', Path(root)), patch('time.sleep') as sleep:
            root = Path(root)
            original_path = root/'jobs'/'apply.json'

            def check_persisted_confirmation(_delay):
                saved = read(original_path)
                self.assertEqual(saved['status'], 'confirmed')
                self.assertEqual(saved['cache_status'], 'cache_clear_pending')

            sleep.side_effect = check_persisted_confirmation
            job = {'id': 'apply', 'kind': 'apply', 'revision': 1, 'settings': SETTINGS}
            run_task(job, admin, storefront_reader=offline_storefront)
            saved = read(original_path)
            self.assertEqual(saved['status'], 'confirmed')
            self.assertEqual(saved['cache_status'], 'cache_clear_pending')
            self.assertEqual(saved['cache_attempts'], ['backend_request_rejected'] * 3)
            self.assertTrue(read(root/'applied.json')['cache_clear_pending'])
            self.assertEqual([args[0] for args, _ in sleep.call_args_list], [31, 60])

            admin.calls.clear()
            next_job = {'id': 'natural', 'kind': 'apply', 'revision': 1, 'settings': SETTINGS,
                        'coin_slot': '2026-12-12T02:15:00+00:00'}
            run_task(next_job, admin, storefront_reader=offline_storefront)
            self.assertEqual([path for path, _, data in admin.calls if data is not None],
                             ['/admin/tools.Caches/clear'])
            self.assertEqual(next_job['status'], 'confirmed')
            self.assertEqual(next_job['cache_status'], 'cleared')
            self.assertFalse(read(root/'applied.json')['cache_clear_pending'])

    def test_reconcile_checks_every_admin_target_and_never_replays_a_write(self):
        from runner import run_task
        from storage import atomic, read

        admin = FakeAdmin()
        with TemporaryDirectory() as root, patch('runner.ROOT', Path(root)):
            prior = {'id': 'original', 'kind': 'apply', 'revision': 1, 'settings': SETTINGS}
            run_task(prior, admin, storefront_reader=matching_storefront)
            path = Path(root, 'jobs', 'original.json')
            prior.update(status='uncertain', error='storefront_read_failed:your')
            atomic(path, prior)
            admin.calls.clear()
            check = {'id': 'check', 'kind': 'reconcile'}
            row = admin.rows[188201267]
            target = row['more']['lv_price']
            row['more']['lv_price'] = prior['view']['plan'][3]['before']
            with self.assertRaisesRegex(ValueError, 'reconcile_price'):
                run_task(check, admin, storefront_reader=offline_storefront)
            self.assertEqual(read(path)['status'], 'uncertain')
            row['more']['lv_price'] = target
            run_task(check, admin, storefront_reader=offline_storefront)
            self.assertEqual(read(path)['status'], 'confirmed')
            self.assertEqual(len(read(path)['reconciliation']), 6)
            self.assertEqual(check['status'], 'confirmed_reconciled')
            self.assertTrue(all(data is None for _, _, data in admin.calls))

    def test_preview_can_quote_using_admin_when_storefront_is_offline(self):
        from runner import run_task

        with TemporaryDirectory() as root, patch('runner.ROOT', Path(root)):
            job = {'id': 'preview', 'kind': 'preview', 'revision': 1, 'settings': SETTINGS}
            run_task(job, FakeAdmin(), storefront_reader=offline_storefront)
            self.assertEqual(job['status'], 'previewed')
            self.assertEqual(len(job['view']['plan']), 6)
            self.assertEqual(job['view']['storefront'], [])

    def test_failed_admin_readback_leaves_dispatched_write_uncertain(self):
        from runner import run_task

        class UnreadableAfterWrite(FakeAdmin):
            def request(self, path, *, data, token):
                if data is None and any(payload is not None for _, _, payload in self.calls):
                    return 503, b'{"code":0}'
                return super().request(path, data=data, token=token)

        with TemporaryDirectory() as root, patch('runner.ROOT', Path(root)):
            job = {'id': 'apply', 'kind': 'apply', 'revision': 1, 'settings': SETTINGS}
            with self.assertRaisesRegex(ValueError, 'write_uncertain_do_not_replay'):
                run_task(job, UnreadableAfterWrite(), storefront_reader=offline_storefront)
            self.assertEqual(job['steps'][-1]['status'], 'uncertain')
            self.assertEqual(job['steps'][-1]['reason'], 'backend_request_rejected')

    def test_write_readback_retries_only_reads_and_records_mismatch_prices(self):
        from runner import run_task
        from storage import read

        product = 188201267
        route = '/admin/goods.Goods/edit'

        class StaleReadback(FakeAdmin):
            def __init__(self, stale_reads):
                super().__init__()
                self.old_prices = self.rows[product]['more']['lv_price']
                self.stale_reads = stale_reads
                self.written = False

            def request(self, path, *, data, token):
                status, body = super().request(path, data=data, token=token)
                url = urlsplit(path)
                if url.path == route and parse_qs(url.query).get('id') == [str(product)]:
                    if data is not None:
                        self.written = True
                    elif self.written and self.stale_reads:
                        self.stale_reads -= 1
                        result = json.loads(body)
                        result['data']['row']['more']['lv_price'] = self.old_prices
                        return status, json.dumps(result).encode()
                return status, body

        for stale_reads in (2, 3):
            with (self.subTest(stale_reads=stale_reads), TemporaryDirectory() as root,
                  patch('runner.ROOT', Path(root)), patch('time.sleep') as sleep):
                admin = StaleReadback(stale_reads)
                job = {'id': 'apply', 'kind': 'apply', 'revision': 1, 'settings': SETTINGS}
                if stale_reads == 2:
                    run_task(job, admin, storefront_reader=offline_storefront)
                    self.assertEqual(job['status'], 'confirmed')
                else:
                    with self.assertRaisesRegex(ValueError, 'write_uncertain_do_not_replay'):
                        run_task(job, admin, storefront_reader=offline_storefront)
                    self.assertEqual(job['steps'][-1]['status'], 'uncertain')
                    self.assertEqual(job['steps'][-1]['reason'], 'write_readback_mismatch')
                    self.assertFalse(any(path == '/admin/tools.Caches/clear' for path, _, _ in admin.calls))
                saved = read(Path(root, 'jobs', 'apply.json'))
                step = next(x for x in saved['steps'] if x['product_id'] == product)
                self.assertEqual([x['prices'] for x in step['readback_mismatches']],
                                 [admin.old_prices.split(',')] * stale_reads)
                self.assertEqual([args[0] for args, _ in sleep.call_args_list], [5, 5])
                writes = [payload for path, query, payload in admin.calls
                          if path == route and query.get('id') == [str(product)] and payload is not None]
                self.assertEqual(len(writes), 1)

    def test_preview_reports_incremental_and_storefront_totals_without_admin_writes(self):
        from runner import run_task

        admin = FakeAdmin()
        admin.rows[188199497]['more']['lv_price'] = (
            '0,1.93,3.86,5.80,7.73,9.66,11.59,13.52,15.46,17.39,19.32,21.25,23.18,'
            '25.12,27.05,28.98,30.91,32.84,34.78,36.71,38.64'
        )
        with TemporaryDirectory() as root, patch('runner.ROOT', Path(root)):
            job = {'id': 'preview', 'kind': 'preview', 'revision': 1, 'settings': SETTINGS}
            run_task(job, admin, storefront_reader=matching_storefront)
        ps_your = next(row for row in job['view']['plan'] if row['product_id'] == 188199497)
        self.assertEqual(ps_your['before'].split(',')[5], '9.66')
        self.assertEqual(ps_your['before_total'].split(',')[5], '28.98')
        self.assertEqual(ps_your['after_total'].split(',')[5], '9.66')
        self.assertTrue(ps_your['changed'])
        self.assertTrue(all(data is None for _, _, data in admin.calls))


if __name__ == '__main__':
    unittest.main()
