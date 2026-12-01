"""Daily paid cohorts and exact Order lookup, using synthetic source material."""
from contextlib import ExitStack
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

RELEASE = Path(__file__).resolve().parents[1]
REPO = RELEASE.parents[2]
DASHBOARD = REPO / 'releases/fs-dashboard'
sys.path[:0] = [str(RELEASE / 'source'), str(REPO / 'order_global_session_20261021'),
                str(DASHBOARD / 'dashboard-refresh-20261025/source'),
                str(DASHBOARD / 'cache-archive-retention-20261025/source')]
from fc_pricing_v3 import weekly_daily

NOW = datetime.fromisoformat('2026-11-23T01:00:00+08:00')
START = NOW.date() - timedelta(days=7)
STAMP = '2026-11-16 11:00:00'
SITE = 'www.mmoexp.com'


class DailyPaidCohort(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        policy = self.root / 'policy.json'
        policy.write_text('{"own_supply_qq":["own"],"own_supply_supplier_id":42}',encoding='utf8')
        stack.enter_context(patch.object(weekly_daily, 'SUPPLIER_POLICY', policy))
        stack.enter_context(patch.object(weekly_daily, 'COST_EVIDENCE', self.root))
        days = [str(START+timedelta(days=i)) for i in range(7)]
        self.rows = [dict(id=str(i), order_no=name, site_id='266', site={'full_title':SITE},
            gid='1327', pay_status='1', status_format='已完成', amount_usd_format='10',
            amount_rmb_format='100', paytime='2026-11-16 10:00:00', fc27_coins=dict(
                platform='PS', purchase_k='200', delivered_k='200', regular_usd='10', observed_at=NOW.isoformat()))
            for i,name in enumerate(('mixed', 'missing'))]
        dataset = dict(rows=[{'订单号':hashlib.sha256(r['order_no'].encode()).hexdigest(),
                              '产品类型':'货币(Gold)','折扣金额':'0'} for r in self.rows])
        shared = dict(rows=self.rows, dataset=dataset, identity_catalog=dict(complete=True,rows=self.rows),
            coverage=dict(publication_id='pin', source_revision='rev', admin_complete=True,
                          day_revisions=dict.fromkeys(days,'r'), captured_at=NOW.isoformat()))
        self.admin = Mock(return_value=shared)
        self.status = {(days[0],r['order_no']):dict(id=r['id'],paidAt=r['paytime'],amountUsd='10') for r in self.rows}
        self.receipts = {days[0]:dict(jobId='j',revision=1,observedAt='2026-11-16T23:59:59+08:00')}
        stack.enter_context(patch.dict(sys.modules, shared_es_facts=SimpleNamespace(read=self.admin,
            read_main_paid_status=lambda scope:(self.status,self.receipts)), channel_source=SimpleNamespace(
            apply_cost_overrides=lambda _:dict(testOrders={},sources={'accounting':{'status':'available'}}))))
        self.shipments = [dict(delivery_id=str(i), source=SITE, sn='mixed', trade_at=STAMP, genre='1',
                               game='FC 27 ▶PS',qty='100', gift='0',cost_unit=price,cost_total=total)
                          for i,price,total in ((1,'.1','10'),(2,'.4','40'))]
        self.archive = dict(rows=self.shipments,revision='delivery-rev',provenance=[],
            intervals=[('2026-11-16 00:00:00','2026-11-22 23:59:59')],covered=False)
        stack.enter_context(patch('order_delivery_index.read_evidence', return_value=self.archive))
        self.order = Mock()
        stack.enter_context(patch('order_http.OrderHTTP',return_value=self.order))
        stack.enter_context(patch('order_delivery_index.ROOT',self.root))
        self.source = weekly_daily.DailyCostSource(NOW)

    def test_missing_cost_keeps_purchase_count_and_cash_in_daily_totals(self):
        result = self.source.read_week(START)
        row = result['daily'][str(START)]['PS']['small']
        self.assertEqual(row['orders'],2)
        self.assertEqual(Decimal(row['revenue_cny']),200)
        self.assertIsNone(row['actual_cost_cny'])
        self.assertEqual(Decimal(row['known_actual_cost_cny']),50)
        self.assertEqual(len(row['gaps']),2)
        empty = result['daily'][str(START)]['XBOX']['large']
        self.assertEqual((empty['orders'],Decimal(empty['actual_cost_cny'])),(0,0))
        self.order.delivery_page.assert_not_called()

    def write_market(self, complete=True):
        import os
        first = datetime.combine(START, datetime.min.time(), NOW.tzinfo)
        for period in range(56):
            if not complete and period == 25:
                continue
            lo = first + timedelta(hours=period*3)
            hi = lo + timedelta(hours=3)
            has_rows = period == 3
            costs = []
            for platform in ('PS','XBOX','PC'):
                sample = dict(records=[],window_complete=True,excluded_supplier_records=[],own_supply_supplier_id=42,
                    detail_scope=dict(full_detail_start=lo.isoformat(),list_start=lo.isoformat(),list_end=hi.isoformat()))
                if platform=='PS' and has_rows:
                    sample['records'] = [dict(record_id='2',platform='PS',trade_at=STAMP,
                        verification='list_fast_path',quantity_evidence=dict(delivered_k='100',total_cny='40'))]
                    sample['excluded_supplier_records'] = [dict(record_id='1',platform='PS',qq='own',
                        reason='own_supply',listed_cny_per_1k='.1')]
                costs.append(dict(platform=platform,v6_delivery_samples=sample))
            counts = [2,0] if has_rows else [0]
            obs = [dict(requested_page=i+1,http_status=200,ps_window=dict(start=lo.isoformat(),end=hi.isoformat()),
                        observed=dict(game='1322',area='0',product='1',genre='1',deliveryRowCount=count))
                   for i,count in enumerate(counts)]
            checked = hi + timedelta(seconds=20)
            path = self.root / ('p2pah-cost-'+str(period)+'.json')
            path.write_text(json.dumps(dict(status='valid',cost_protocol='fc27_curve_v6',
                checked_at=checked.isoformat(),costs=costs,page_observations=obs)),encoding='utf8')
            os.utime(path,(checked.timestamp(),checked.timestamp()))

    def test_archived_split_uses_shipping_week_weighted_rate_without_order_requests(self):
        self.write_market()
        self.shipments[0]['quantity_unit'] = 'K'
        self.rows.pop()
        week = self.source.read_week(START)
        cell = week['daily'][str(START)]['PS']['small']
        self.assertEqual(Decimal(cell['actual_cost_cny']),50)
        self.assertEqual((Decimal(cell['strategy_cost_low_cny']),Decimal(cell['strategy_cost_high_cny'])),(80,80))
        evidence = next(iter(cell['strategy_cost_evidence'].values()))
        self.assertEqual(evidence['basis'],'segment')
        self.assertEqual(cell['gaps'],[])
        self.order.delivery_page.assert_not_called()

    def install_point_pages(self):
        headers = ('','ID','交货类型','订单来源','商户订单号','交易时间','游戏','数量','赠送',
                   '￥采购单价','￥采购总价','￥销售价','利润率','出货商')
        def fetch(query,timeout):
            self.assertEqual(query['sn'],'mixed')
            self.assertEqual(query['source[]'],SITE)
            self.assertEqual((query['gid'],query['cid'],query['genre']),('1322','1','1'))
            rows = tuple(dict(zip(headers,('',r['delivery_id'],'订单发货',SITE,'mixed',STAMP,'FC 27 ▶PS',
                r['qty'],r['gift'],r['cost_unit'],r['cost_total'],'','','seller (own)' if i==0 else 'seller (market)')))
                for i,r in enumerate(self.shipments)) if query['page']=='1' else ()
            return SimpleNamespace(headers=headers,rows=rows,order_ids=('123',)*len(rows),
                filters={'lot-sn':'mixed','lot-source':[SITE],'lot-start':query['start'][:16],'lot-end':query['end'][:16],'lot-game':'1322','lot-area':'0','lot-type':'1','lot-genre':'1'})
        self.order.delivery_page.side_effect = fetch

    def test_only_requested_order_is_read_and_partial_week_does_not_borrow_a_rate(self):
        self.rows.pop()
        week = self.source.read_week(START)
        cell = week['daily'][str(START)]['PS']['small']
        key = cell['gaps'][0]['key']
        self.order.delivery_page.assert_not_called()
        self.install_point_pages()
        self.order.order_detail.side_effect = AssertionError('an unproved market week cannot be repaired by a quantity query')
        result = self.source.resolve(week,key)
        result_cell = result['daily'][str(START)]['PS']['small']
        self.assertIsNone(result_cell['strategy_cost_high_cny'])
        self.assertFalse(result_cell['gaps'][0]['can_resolve'])
        self.assertEqual(self.order.delivery_page.call_count,2)
        count = self.order.delivery_page.call_count
        self.source.resolve(result,key)
        self.assertEqual(self.order.delivery_page.call_count,count)

    def test_exact_detail_can_prove_zero_cost_own_quantity_and_restore_full_strategy_amount(self):
        self.write_market()
        self.rows.pop()
        self.shipments[0].update(qty='90',gift='10',cost_total='0',cost_unit='0')
        week = self.source.read_week(START)
        row = week['daily'][str(START)]['PS']['small']
        self.install_point_pages()
        self.order.order_detail.return_value = SimpleNamespace(status='found',complete=True,
            goods=[dict(pid='g',gid='1322',cid='1',unit='K',qty='200',used='200')],
            deliveries=[dict(id=r['delivery_id'],pid='g',qty=r['qty'],gift=r['gift'],price=r['cost_unit'],
                             total=r['cost_total']) for r in self.shipments])
        fresh = self.source.resolve(week,row['gaps'][0]['key'])['daily'][str(START)]['PS']['small']
        self.assertEqual(Decimal(fresh['actual_cost_cny']),40)
        self.assertEqual((Decimal(fresh['strategy_cost_low_cny']),Decimal(fresh['strategy_cost_high_cny'])),(80,80))
        self.assertEqual(fresh['gaps'],[])
        self.assertEqual(self.order.order_detail.call_count,1)

    def test_native_admin_currency_and_missing_revenue_preserve_paid_population(self):
        self.rows[0].update(amount_rmb_format='￥ 1,200.50',amount_usd_format='$ 10.00')
        self.rows[1].update(amount_rmb_format=None)
        self.rows[1]['fc27_coins']['platform'] = 'PC'
        week = self.source.read_week(START)
        day = week['daily'][str(START)]
        self.assertEqual(Decimal(day['PS']['small']['revenue_cny']),Decimal('1200.50'))
        self.assertEqual(Decimal(day['PS']['small']['actual_cost_cny']),50)
        self.assertEqual(day['PC']['small']['orders'],1)
        self.assertIsNone(day['PC']['small']['revenue_cny'])
        self.assertEqual(day['PC']['small']['gaps'][0]['reason'],'admin_paid_cny_unavailable')
        self.assertFalse(day['PC']['small']['gaps'][0]['can_resolve'])
        self.order.delivery_page.assert_not_called()

    def test_point_lookup_budget_and_archive_read_error_keep_paid_counts(self):
        self.assertTrue(self.source.can_lookup())
        self.source.deadline=1
        with patch.object(weekly_daily,'monotonic',return_value=2):
            self.assertFalse(self.source.can_lookup())
        with patch('order_delivery_index.read_evidence',side_effect=ValueError('invalid_delivery_index_window')):
            week = self.source.read_week(START)
        row = week['daily'][str(START)]['PS']['small']
        self.assertEqual(row['orders'],2)
        self.assertIsNone(row['actual_cost_cny'])
        self.assertTrue(all(g['reason']=='delivery_evidence_unavailable' for g in row['gaps']))
        self.assertEqual(self.source.read_week(START,publication_id='pin'),week)
        self.order.delivery_page.assert_not_called()

    def test_stale_index_reads_original_day_archive_and_keeps_missing_merchandise_order(self):
        folder = self.root / 'delivery-days'
        folder.mkdir()
        day = str(START)
        archive = dict(contract='channel-order-deliveries-v1',complete=True,period=dict(start=day,end=day),
                       generatedAt='2026-11-17T00:05:00+08:00',rows=self.shipments)
        (folder/(day+'.json')).write_text(json.dumps(archive),encoding='utf8')
        self.rows[0]['fc27_coins']['regular_usd']=None
        self.rows.pop()
        with patch('order_delivery_index.read_evidence',return_value=None):
            cell = self.source.read_week(START)['daily'][day]['PS']['small']
        self.assertEqual(cell['orders'],1)
        self.assertIsNone(cell['merchandise_usd'])
        self.assertEqual(Decimal(cell['known_actual_cost_cny']),50)
        self.assertEqual(Decimal(cell['actual_cost_cny']),50)
        self.order.delivery_page.assert_not_called()

    def test_zero_cost_split_with_two_possible_k_allocations_stays_unknown(self):
        self.write_market()
        self.rows.pop()
        for r,qty,gift in zip(self.shipments,('.5','1.5'),('999.5','998.5')):
            r.update(qty=qty,gift=gift,cost_total='0',cost_unit='0')
        self.install_point_pages()
        self.order.order_detail.return_value = SimpleNamespace(status='found',complete=True,
            goods=[dict(pid='g',gid='1322',cid='1',unit='K',qty='2000',used='2000')],
            deliveries=[dict(id=r['delivery_id'],pid='g',qty=r['qty'],gift=r['gift'],price='0',total='0')
                        for r in self.shipments])
        week = self.source.read_week(START)
        key = week['daily'][str(START)]['PS']['small']['gaps'][0]['key']
        cell = self.source.resolve(week,key)['daily'][str(START)]['PS']['small']
        self.assertEqual(Decimal(cell['actual_cost_cny']),0)
        self.assertEqual(cell['strategy_cost_high_cny'],None)
        self.assertEqual(cell['gaps'][0]['reason'],'own_shipped_k_unverified')

    def test_complete_order_detail_does_not_finalize_operating_cost_of_pending_admin_order(self):
        self.rows.pop()
        self.rows[0]['status_format']='处理中'
        self.source.policy.accounts.clear()
        self.install_point_pages()
        self.order.order_detail.return_value=SimpleNamespace(status='found',complete=True,goods=[],
            deliveries=[dict(id=r['delivery_id'],total=r['cost_total']) for r in self.shipments])
        week=self.source.read_week(START)
        key=week['daily'][str(START)]['PS']['small']['gaps'][0]['key']
        row=self.source.resolve(week,key)['daily'][str(START)]['PS']['small']
        self.assertIsNone(row['actual_cost_cny'])
        self.assertEqual(Decimal(row['known_actual_cost_cny']),50)
        self.assertEqual(Decimal(row['strategy_cost_high_cny']),50)

    def test_new_members_receipt_covers_zero_own_and_weights_only_verified_same_platform(self):
        import os
        self.write_market()
        self.rows.pop()
        self.shipments[0].update(quantity_unit='K',qty='1000',cost_unit='0',cost_total='0')
        for path in self.root.glob('p2pah-cost-*.json'):
            times=(path.stat().st_atime,path.stat().st_mtime)
            data=json.loads(path.read_bytes())
            pages=data['page_observations']
            ps=data['costs'][0]['v6_delivery_samples']
            ps['excluded_supplier_records']=[]
            if ps['records']:
                ps['records'].append(dict(ps['records'][0],record_id='3',quantity_evidence=dict(delivered_k='300',total_cny='60')))
                pages[0]['observed']['deliveryRowCount']=4
            for page in pages:
                obs=page['observed']
                obs['weekly_supply_policy_revision']=self.source.policy.revision
                obs['weekly_supply_members']=[dict(record_id=ident,trade_at=STAMP,platform=platform,supply_kind=kind)
                    for ident,platform,kind in (('1','PS','own'),('2','PS','external'),('3','PS','external'),('4','PC','unknown'))
                ] if obs['deliveryRowCount'] else []
            path.write_text(json.dumps(data),encoding='utf8')
            os.utime(path,times)
        week=self.source.read_week(START)
        cell=week['daily'][str(START)]['PS']['small']
        self.assertEqual(Decimal(cell['actual_cost_cny']),40)
        self.assertEqual((Decimal(cell['strategy_cost_low_cny']),Decimal(cell['strategy_cost_high_cny'])),(290,290))
        ref=next(iter(cell['strategy_cost_evidence'].values()))
        self.assertEqual((ref['segment'],ref['basis'],ref['external_k'],ref['external_cost_cny']),
                         ('large','platform_combined','400','100'))
        self.order.delivery_page.assert_not_called()

    def test_overlapping_receipt_with_unverified_external_revokes_then_restores_only_that_platform(self):
        import os
        self.write_market()
        self.shipments[0]['quantity_unit'] = 'K'
        self.shipments.append(dict(self.shipments[0], sn='missing',delivery_id='6',game='FC 27 ▶PC'))
        self.rows[1]['fc27_coins']['platform'] = 'PC'

        def save(name,data):
            path = self.root / ('p2pah-cost-'+name+'.json')
            path.write_text(json.dumps(data),encoding='utf8')
            stamp = datetime.fromisoformat(data['checked_at']).timestamp()
            os.utime(path,(stamp,stamp))

        def margins():
            source = weekly_daily.DailyCostSource(NOW)
            day = source.read_week(START)['daily'][str(START)]
            return tuple(day[platform]['small']['strategy_cost_high_cny'] for platform in ('PS','PC'))

        path = self.root / 'p2pah-cost-3.json'
        packet = json.loads(path.read_bytes())
        ps = packet['costs'][0]['v6_delivery_samples']
        pc = packet['costs'][2]['v6_delivery_samples']
        pc['records'] = [dict(ps['records'][0],platform='PC',record_id='5')]
        pc['excluded_supplier_records'] = [dict(ps['excluded_supplier_records'][0],platform='PC',record_id='6')]
        packet['page_observations'][0]['observed']['deliveryRowCount'] = 4
        save('3',packet)
        self.assertEqual(margins(),('80','40'))

        lo='2026-11-16T10:00:00+08:00'
        hi='2026-11-16T13:00:00+08:00'
        for cost in packet['costs']:
            cost['v6_delivery_samples']['detail_scope'] = dict(full_detail_start=lo,list_start=lo,list_end=hi)
        members = [dict(record_id=i,platform=p,trade_at=STAMP,supply_kind=k) for i,p,k in
                   (('1','PS','own'),('2','PS','external'),('5','PC','external'),('6','PC','own'),('9','PS','external'))]
        for page in packet['page_observations']:
            page['ps_window'] = dict(start=lo,end=hi)
            obs = page['observed']
            obs['weekly_supply_members'] = members if page['requested_page']==1 else []
            obs['deliveryRowCount'] = len(obs['weekly_supply_members'])
            obs['weekly_supply_policy_revision'] = self.source.policy.revision
        packet['checked_at']='2026-11-16T13:00:10+08:00'
        save('overlap-partial',packet)
        self.assertEqual(margins(),(None,'40'))

        members[-1]['supply_kind'] = 'unknown'
        packet['checked_at']='2026-11-16T13:00:20+08:00'
        save('overlap-unknown',packet)
        self.assertEqual(margins(),(None,'40'))
        members[-1]['supply_kind'] = 'external'
        ps['records'].append(dict(ps['records'][0],record_id='9',
                                  quantity_evidence=dict(delivered_k='200',total_cny='200')))
        # Rechecking only 11:00–14:00 leaves the superseded 10:00–11:00 interval open.
        for cost in packet['costs']:
            cost['v6_delivery_samples']['detail_scope'] = dict(
                full_detail_start='2026-11-16T11:00:00+08:00',list_start='2026-11-16T11:00:00+08:00',
                list_end='2026-11-16T14:00:00+08:00')
        for page in packet['page_observations']:
            page['ps_window'] = dict(start='2026-11-16T11:00:00+08:00',end='2026-11-16T14:00:00+08:00')
        packet['checked_at']='2026-11-16T14:00:10+08:00'
        save('overlap-partly-verified',packet)
        self.assertEqual(margins(),(None,'40'))

        for cost in packet['costs']:
            cost['v6_delivery_samples']['detail_scope'] = dict(full_detail_start=lo,list_start=lo,list_end=hi)
        for page in packet['page_observations']:
            page['ps_window'] = dict(start=lo,end=hi)
        packet['checked_at']='2026-11-16T14:01:00+08:00'
        save('overlap-verified',packet)
        self.assertEqual(margins(),('120','40'))

        # A verified removal also removes the formerly verified amount from the weekly mean.
        members.pop()
        ps['records'].pop()
        packet['page_observations'][0]['observed']['deliveryRowCount'] = len(members)
        packet['checked_at']='2026-11-16T14:02:00+08:00'
        save('overlap-removed',packet)
        self.assertEqual(margins(),('80','40'))
        self.order.delivery_page.assert_not_called()

    def test_retry_after_invalid_paid_row_reads_full_week_once_data_is_corrected(self):
        projection = self.rows[1]['fc27_coins']
        projection['platform'] = None
        with self.assertRaisesRegex(ValueError,'weekly_paid_population_unverified'):
            self.source.read_week(START)
        projection['platform'] = 'PS'
        week = self.source.read_week(START)
        self.assertEqual(week['daily'][str(START)]['PS']['small']['orders'],2)
        self.assertEqual(self.admin.call_count,2)
