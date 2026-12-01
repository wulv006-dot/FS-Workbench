import copy
import unittest
from datetime import datetime, timedelta, timezone

from bridge import handle
from campaign_backend.core import ContractError
from campaign_backend.discount_revenue import CARNIVAL_COUPONS, FC_COUPON, read_coupon_usage, summarize_coupon_usage, coupon_record, query_window

COUPON = dict(id=1395, site_id=266, game_id=1327, param_code='carnival_202611', title='FC27 Event 10% Coupon',
              fetch_qty=16, used_qty=4, limit_qty=0, days=7)


def log(number='D1', **changes):
    base = dict(id=1, site_id=266, coupon_id=1395, status=1, member_id=501, use_time='2026-11-16 10:00:00',
                discount_amount='10.08', order_no=number, order=dict(before_discount='126.05', amount='119.52'))
    base.update(changes)
    return base


def order(number='D1', **changes):
    base = dict(order_no=number, site_id=266, pay_status=1, paytime='2026-11-16 10:05:00', amount_usd_format='$ 119.52',
                currency_code='USD', pay_money_format2=['USD', '119.52'])
    base.update(changes)
    return base


class Reader:
    """Records every read so a test can see the exact filters, like the real Admin reader would receive."""

    def __init__(self, coupon=COUPON, logs=(), orders=()):
        self.coupon, self.logs, self.orders, self.calls, self.closed = coupon, list(logs), list(orders), [], False

    def detail(self, resource, object_id):
        self.calls.append(('detail', resource, str(object_id)))
        return copy.deepcopy(self.coupon)

    def pages(self, resource, filters, **kw):
        self.calls.append((resource, filters))
        if resource == 'coupon_logs':
            return copy.deepcopy(self.logs)
        if resource == 'orders':
            wanted = set(dict((f[0], f[2]) for f in filters)['order_no'].split(','))
            rows = [o for o in self.orders if o['order_no'] in wanted]
            validate = kw.get('validate')
            assert all(validate(r) for r in rows)
            return copy.deepcopy(rows)
        raise AssertionError(resource)

    def close(self):
        self.closed = True


class CarnivalReader(Reader):
    coupon_ids = {str(cid) for ids in CARNIVAL_COUPONS.values() for cid in ids}

    def list_coupons(self):
        return [dict(self.coupon, id=int(cid), game_id=0, fetch_qty=2, used_qty=1, days='7 days')
                for cid in sorted(self.coupon_ids)]

    def detail(self, resource, object_id):
        template = super().detail(resource, object_id)
        return dict(template, id=int(object_id), game_id=0, fetch_qty=2, used_qty=1)

    def pages(self, resource, filters, **kw):
        if resource == 'coupons':
            self.calls.append((resource, filters))
            rows = self.list_coupons()
            if kw.get('validate') and not all(kw['validate'](row) for row in rows):
                raise ContractError('UPSTREAM_SCOPE_MISMATCH')
            return rows
        rows = super().pages(resource, filters, **kw)
        if resource == 'coupon_logs':
            coupon_ids = next(value for field, _operator, value in filters if field == 'coupon_id').split(',')
            return [row for row in rows if str(row['coupon_id']) in coupon_ids]
        return rows


class CarnivalCouponUsageTests(unittest.TestCase):
    def setUp(self):
        self.request = dict(action='coupon_usage', site_id='266', activity='mmoexp-carnival',
                            **{'from': '2026-11-19', 'to': '2026-11-19'})

    def test_revenue_uses_actual_payment_day_and_reports_unmatched_coupon_uses(self):
        logs = [log(n, coupon_id=1399, use_time='2026-11-19 14:00:00') for n in ('D1','D2','D3')]
        orders = [order('D1',gid=1327,paytime='2026-11-21 02:00:00'),
                  order('D2',gid=1327,paytime='2026-11-19 15:00:00')]
        request = dict(self.request, action='discount_revenue', **{'from':'2026-11-20','to':'2026-11-20'})
        result = handle(request, reader_factory=lambda: CarnivalReader(logs=logs, orders=orders))
        self.assertEqual(result['daily'], [dict(date='2026-11-20',paid_orders=1,paid_usd_minor=11952,refunded_orders=0)])
        self.assertEqual(result['coverage']['orders_unmatched'], 1)

    def test_groups_read_all_approved_templates_and_aggregate_refunds(self):
        ids = (1399, 1401, 1435, 1443, 1499, 1513, 1515, 1501, 1511)
        logs = [log('D%d' % cid, id=cid, coupon_id=cid, use_time='2026-11-19 14:00:00') for cid in ids]
        reader = CarnivalReader(logs=logs, orders=[order('D%d' % cid, pay_status=2 if cid==1515 else 1) for cid in ids])
        result = handle(self.request, reader_factory=lambda: reader)
        self.assertTrue(reader.closed)
        self.assertTrue(result['coverage']['complete'])
        self.assertEqual(result['activity_id'], 'mmoexp-carnival')
        counters = [(m['module'], m['issued_total'], m['paid_orders'], m['refunded_orders']) for m in result['modules']]
        self.assertEqual(counters, [('home', 2, 1, 0), ('mystery', 36, 2, 0), ('blackFriday', 62, 4, 1), ('capsule', 12, 2, 0)])
        expected = {str(cid) for ids in CARNIVAL_COUPONS.values() for cid in ids}
        self.assertEqual([name for name, *_ in reader.calls], ['coupons', 'coupon_logs', 'orders'])
        for resource, expected_filters in (('coupons', {'site_id': ('=', '266'), 'param_code': ('=', 'carnival_202611')}),
                                           ('coupon_logs', {'site_id': ('=', '266'), 'use_time': ('RANGE', '2026-11-19 08:00:00,2026-11-20 07:59:59')})):
            filters = dict((field, (operator, value)) for field, operator, value in dict(reader.calls)[resource])
            operator, coupon_ids = filters.pop('id' if resource == 'coupons' else 'coupon_id')
            self.assertEqual(operator, 'IN')
            self.assertEqual(len(coupon_ids.split(',')), 56)
            self.assertEqual(set(coupon_ids.split(',')), expected)
            self.assertEqual(filters, expected_filters)
        self.assertNotIn('D1515', repr(result))
        self.assertNotIn('member_id', repr(result))

    def test_breakdown_uses_orders_across_modules_and_keeps_unknown_games(self):
        logs = [log(f'D{cid}', id=cid, coupon_id=cid, use_time='2026-11-19 14:00:00')
                for cid in (1399, 1401, 1403, 1443, 1501)]
        orders = [order('D1399', gid=1327, game=dict(title='FC 27')),
                  order('D1401', gid='1327', pay_status=2),
                  order('D1403', gid=891, game=dict(title='Aion 2'), pay_status=0),
                  order('D1443', gid=0)]
        reader = CarnivalReader(logs=[*logs, logs[0]], orders=orders)
        result = read_coupon_usage(reader, self.request)
        self.assertEqual(result['games'], [
            dict(game_id='1327', game_name='FC 27', used_orders=2, paid_orders=2, unpaid_orders=0,
                 refunded_orders=1, paid_usd_minor=23904, discount_usd_minor=2016),
            dict(game_id='891', game_name='Aion 2', used_orders=1, paid_orders=0, unpaid_orders=1,
                 refunded_orders=0, paid_usd_minor=0, discount_usd_minor=0),
            dict(game_id=None, game_name=None, used_orders=2, paid_orders=2, unpaid_orders=0,
                 refunded_orders=0, paid_usd_minor=23904, discount_usd_minor=2016),
        ])
        for key in ('used_orders', 'paid_orders', 'unpaid_orders', 'refunded_orders', 'paid_usd_minor', 'discount_usd_minor'):
            self.assertEqual(sum(row[key] for row in result['games']), sum(row[key] for row in result['modules']))
        self.assertEqual(result['coverage']['orders_unmatched'], 1)
        self.assertEqual(sum(call[0] == 'orders' for call in reader.calls), 1)

    def test_missing_group_rows_fail_the_whole_report(self):
        class BrokenReader(CarnivalReader):
            def pages(self, resource, filters, **kw):
                if any('1501' in value for _, _, value in filters):
                    raise ContractError('INCOMPLETE_PAGES')
                return super().pages(resource, filters, **kw)

        with self.assertRaisesRegex(ContractError, 'INCOMPLETE_PAGES'):
            read_coupon_usage(BrokenReader(), self.request)

    def test_carnival_coupon_catalogue_requires_exact_scope_and_counters(self):
        class CatalogueReader(CarnivalReader):
            def __init__(self, change):
                super().__init__()
                self.change = change

            def list_coupons(self):
                rows = super().list_coupons()
                return self.change(rows)

        cases = [
            (lambda rows: rows[:-1], 'COUPON_CATALOGUE_INCOMPLETE'),
            (lambda rows: [*rows[:-1], rows[0]], 'COUPON_CATALOGUE_INCOMPLETE'),
            (lambda rows: [dict(rows[0], id=1395), *rows[1:]], 'UPSTREAM_SCOPE_MISMATCH'),
            (lambda rows: [dict(rows[0], site_id=100), *rows[1:]], 'UPSTREAM_SCOPE_MISMATCH'),
            (lambda rows: [dict(rows[0], param_code='other'), *rows[1:]], 'UPSTREAM_SCOPE_MISMATCH'),
            (lambda rows: [dict(rows[0], used_qty=None), *rows[1:]], 'COUPON_COUNTER_INVALID'),
        ]
        for change, code in cases:
            reader = CatalogueReader(change)
            with self.subTest(code=code), self.assertRaisesRegex(ContractError, code):
                read_coupon_usage(reader, self.request)
            self.assertEqual([call[0] for call in reader.calls], ['coupons'])

    def test_cross_module_order_conflicts_still_fail_before_reading_orders(self):
        logs = [log('D1', id=cid, coupon_id=cid, use_time='2026-11-19 14:00:00') for cid in (1399, 1401)]
        reader = CarnivalReader(logs=logs)
        with self.assertRaisesRegex(ContractError, 'CONFLICTING_DUPLICATE_COUPON_USE'):
            read_coupon_usage(reader, self.request)
        self.assertNotIn('orders', [call[0] for call in reader.calls])


class CouponUsageTests(unittest.TestCase):
    def setUp(self):
        self.request = dict(action='coupon_usage', site_id='266', activity='fc27-season2', game='all', **{'from': '2026-11-16', 'to': '2026-11-16'})
        self.start, self.end, _ = query_window(self.request)
        self.coupon = coupon_record(COUPON)

    def summary(self, logs, orders):
        return summarize_coupon_usage(self.coupon, logs, orders, self.start, self.end)

    def test_only_the_approved_coupon_is_read(self):
        self.assertEqual(self.coupon['issued_total'], 16)
        self.assertEqual(self.coupon['used_total'], 4)
        for changes in [dict(id=1396), dict(site_id=0), dict(game_id=891), dict(param_code='other')]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ContractError, 'ACTIVITY_COUPON_IDENTITY_MISMATCH'):
                coupon_record(dict(COUPON, **changes))
        for key in ('fetch_qty', 'used_qty'):
            with self.subTest(key=key), self.assertRaisesRegex(ContractError, 'COUPON_COUNTER_INVALID'):
                coupon_record(dict(COUPON, **{key: -1}))

    def test_use_joins_the_paid_order_and_converts(self):
        value = self.summary([log('D1'), log('D2', id=2, member_id=502, discount_amount='5.00', order=dict(before_discount='60.00', amount='55.50')),
                              log('D3', id=3, member_id=502, use_time='2026-11-16 12:00:00')],
                             [order('D1'), order('D2', amount_usd_format='$ 55.50', pay_money_format2=['USD', '55.50']), order('D3', pay_status=0)])
        self.assertEqual(value['totals'], dict(used_orders=3, paid_orders=2, refunded_orders=0, unpaid_orders=1, paid_usd_minor=17502,
                                               discount_usd_minor=1508, repurchase_orders=0, repurchase_usd_minor=0, unique_buyers=2))
        self.assertEqual(value['conversion']['claim_to_use'], 0.25)
        self.assertEqual(value['conversion']['claim_to_use_scope'], 'cumulative')
        self.assertEqual(value['conversion']['paid_per_use'], round(2 / 3, 6))
        self.assertEqual(value['conversion']['issued_in_window'], 'not_available')
        self.assertEqual(value['daily'], [dict(date='2026-11-16', used_orders=3, paid_orders=2, paid_usd_minor=17502)])
        self.assertTrue(value['coverage']['complete'])

    def test_refunded_stays_paid_and_unpaid_is_never_revenue(self):
        value = self.summary([log('D1'), log('D2', id=2)], [order('D1', pay_status='2'), order('D2', pay_status=0)])
        self.assertEqual((value['totals']['paid_orders'], value['totals']['refunded_orders'], value['totals']['unpaid_orders']), (1, 1, 1))
        self.assertEqual(value['totals']['paid_usd_minor'], 11952)

    def test_no_issuance_means_no_rate_and_no_use_means_no_ratio(self):
        coupon = coupon_record(dict(COUPON, fetch_qty=0, used_qty=0))
        value = summarize_coupon_usage(coupon, [], [], self.start, self.end)
        self.assertIsNone(value['conversion']['claim_to_use'])
        self.assertIsNone(value['conversion']['paid_per_use'])
        self.assertEqual(value['totals']['used_orders'], 0)
        self.assertEqual(value['daily'], [])

    def test_duplicates_collapse_and_conflicts_fail_closed(self):
        self.assertEqual(self.summary([log('D1'), log('D1')], [order('D1')])['totals']['used_orders'], 1)
        with self.assertRaisesRegex(ContractError, 'CONFLICTING_DUPLICATE_COUPON_USE'):
            self.summary([log('D1'), log('D1', discount_amount='99.00')], [order('D1')])
        with self.assertRaisesRegex(ContractError, 'CONFLICTING_DUPLICATE_ORDER'):
            self.summary([log('D1')], [order('D1'), order('D1', pay_status=0)])

    def test_scope_state_time_and_missing_order_fail_closed(self):
        cases = [(log(site_id=0), 'COUPON_LOG_SCOPE_MISMATCH'), (log(coupon_id=1241), 'COUPON_LOG_SCOPE_MISMATCH'),
                 (log(status=2), 'COUPON_LOG_STATE_UNKNOWN'), (log(status='x'), 'COUPON_LOG_STATE_UNKNOWN'), (log(use_time='2026-11-17 08:00:00'), 'COUPON_USE_TIME_SCOPE_MISMATCH'),
                 (log(use_time='2026-11-16 07:59:59'), 'COUPON_USE_TIME_SCOPE_MISMATCH'), (log(use_time='bad'), 'COUPON_USE_TIME_SCOPE_MISMATCH')]
        for row, code in cases:
            with self.subTest(code=code, row=row), self.assertRaisesRegex(ContractError, code):
                self.summary([row], [order('D1')])
        with self.assertRaisesRegex(ContractError, 'PAYMENT_STATE_UNKNOWN'):
            self.summary([log('D1')], [order('D1', pay_status=7)])

    def test_a_logged_order_missing_from_admin_falls_back_to_the_log_status_and_amount(self):
        value = self.summary([log('D9'), log('D8', id=2, status=0)], [])
        self.assertEqual((value['totals']['used_orders'], value['totals']['paid_orders'], value['totals']['unpaid_orders']), (2, 1, 1))
        self.assertEqual(value['totals']['paid_usd_minor'], 11952)
        self.assertEqual(value['totals']['discount_usd_minor'], 1008)
        self.assertEqual((value['coverage']['orders_unmatched'], value['coverage']['amounts_from_log']), (2, 1))
        with self.assertRaisesRegex(ContractError, 'COUPON_LOG_AMOUNT_INVALID'):
            self.summary([log('D9', order=dict(amount='?'))], [])

    def test_unpaid_log_with_a_paid_order_counts_as_paid_and_refund_comes_from_the_order(self):
        value = self.summary([log('D1', status=0)], [order('D1', pay_status=2)])
        self.assertEqual((value['totals']['paid_orders'], value['totals']['refunded_orders'], value['totals']['unpaid_orders']), (1, 1, 0))

    def test_repurchase_is_admin_90_day_figures_of_paid_uses_only(self):
        value = self.summary([log('D1', repurchase_count=2, repurchase_amount='35.17'),
                              log('D2', id=2, repurchase_count=1, repurchase_amount='22.60', status=0)],
                             [order('D1'), order('D2', pay_status=0)])
        self.assertEqual((value['totals']['repurchase_orders'], value['totals']['repurchase_usd_minor']), (2, 3517))
        none = self.summary([log('D1', repurchase_count=0, repurchase_amount='0.00')], [order('D1')])
        self.assertEqual((none['totals']['repurchase_orders'], none['totals']['repurchase_usd_minor']), (0, 0))

    def test_log_amounts_are_used_only_when_they_match_the_order(self):
        value = self.summary([log('D1', order=dict(before_discount='126.05', amount='1.00'))], [order('D1')])
        self.assertEqual(value['totals']['discount_usd_minor'], 0)
        self.assertEqual(value['totals']['paid_usd_minor'], 11952)

    def test_read_asks_for_exact_coupon_window_and_batches_orders(self):
        logs = [log('D%d' % i, id=i) for i in range(1, 86)]
        reader = Reader(logs=logs, orders=[order('D%d' % i) for i in range(1, 86)])
        value = read_coupon_usage(reader, self.request)
        self.assertEqual(value['totals']['used_orders'], 85)
        kinds = [c[0] for c in reader.calls]
        self.assertEqual(kinds[:2], ['detail', 'coupon_logs'])
        self.assertEqual(kinds.count('orders'), 3)  # 85 orders in chunks of 40
        filters = dict((f[0], (f[1], f[2])) for f in reader.calls[1][1])
        self.assertEqual(filters['coupon_id'], ('=', FC_COUPON['id']))
        self.assertEqual(filters['use_time'], ('RANGE', '2026-11-16 08:00:00,2026-11-17 07:59:59'))

    def test_window_over_28_days_is_split(self):
        request = dict(self.request, **{'from': '2026-10-02', 'to': '2026-11-01'})
        reader = Reader()
        read_coupon_usage(reader, request)
        self.assertEqual([c[0] for c in reader.calls].count('coupon_logs'), 2)

    def test_other_activity_and_bad_windows_are_rejected(self):
        for request in [dict(self.request, activity='mmoexp-seasonal'), dict(self.request, **{'to': '2027-01-01'}), dict(self.request, site_id='267')]:
            with self.subTest(request=request), self.assertRaises(ContractError):
                read_coupon_usage(Reader(), request)

    def test_bridge_action_reads_through_the_factory_and_closes(self):
        reader = Reader(logs=[log('D1')], orders=[order('D1')])
        value = handle(self.request, reader_factory=lambda: reader)
        self.assertEqual(value['totals']['paid_orders'], 1)
        self.assertTrue(reader.closed)
        self.assertNotIn('D1', str(value))
        self.assertNotIn('member_id', str(value))



class FcCouponCompletionTests(unittest.TestCase):
    def test_only_admin_completed_orders_count(self):
        request = dict(action='coupon_usage', site_id='266', activity='fc27-season2',
                       **{'from': '2026-11-16', 'to': '2026-11-16'})
        reader = Reader(logs=[log(), log('D2'), log('D3'), log('D4')],
                        orders=[order(status_format='已完成'), order('D2', status_format='待发货'),
                                order('D3', pay_status=2, status_format='已完成')])
        result = read_coupon_usage(reader, request)
        self.assertEqual(result['totals']['paid_orders'], 4)
        self.assertEqual(result['completed'], dict(orders=1, usd_minor=11952, unknown_orders=1))


if __name__ == '__main__':
    unittest.main()
