"""Exercise the weekly job through the real D2 projection with synthetic source snapshots."""
from contextlib import ExitStack
from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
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
import collect_p2pah_cost
import order_facts_source
from fc_pricing_v3 import runtime, weekly_ladder
from fc_pricing_v3.curve_strategy_v6 import market_anchor_parameters
from fc_pricing_v3.ledger import Ledger

MONDAY = datetime.fromisoformat('2026-11-23T01:00:00+08:00')
SITE = 'www.mmoexp.com'
PUBLICATION = 'fixture-publication'


class WeeklyCostProof(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        (self.root / 'delivery-days').mkdir()
        self.shared = {}
        self.list_rows = {}
        self.detailed = {}
        # Explicit, test-only input at D2's existing trusted caller interface.
        # The production archive reader supplies no such set.
        self.certified = {}
        for age in (14, 7):
            self.make_week(MONDAY.date() - timedelta(days=age))
        from order_delivery_index import sync
        sync(self.root)
        self.db = Ledger(self.root / 'ledger.sqlite3')
        anchors = market_anchor_parameters()
        for bands in anchors.values():
            for terms in bands.values():
                terms['p_low'] = '-.10'
        self.db.put('pricing_plans', 'plan', dict(plan_id='plan', state='ACTIVE', revision=11, actor='owner',
            resources=['base:'+p for p in ('PS','XBOX','PC')], smart_strategy_version='market-anchor-v1',
            parameters=dict(market_anchor=anchors, margin_band={p:{'target':'.31'} for p in ('PS','XBOX','PC')})))
        policy = self.root / 'policy.json'
        policy.write_text('{"own_supply_qq":["own"]}', encoding='utf8')
        stack.enter_context(patch.object(weekly_ladder, 'SUPPLIER_POLICY', policy))
        stack.enter_context(patch.object(runtime, 'ordinary_delivery_archives',
                           partial(runtime.ordinary_delivery_archives, root=self.root)))
        stack.enter_context(patch.object(runtime, 'ledger', return_value=self.db))
        stack.enter_context(patch.object(runtime, '_confirmed_cost_references', return_value={'PS':'.4'}))
        stack.enter_context(patch('fc_pricing_v3.average_discount_v6.yesterday_es_ready', return_value=True))
        stack.enter_context(patch.dict(sys.modules, shared_es_facts=SimpleNamespace(read=self.read_es),
            channel_source=SimpleNamespace(apply_cost_overrides=lambda _:dict(
                testOrders={}, sources={'accounting':{'status':'available'}})),
            hermes_pricing_bridge=SimpleNamespace(review=Mock(return_value={'phase':'completed'}))))
        self.requests = stack.enter_context(patch.object(collect_p2pah_cost, 'read_page',
            side_effect=lambda reader, number, window:dict(rows=self.list_rows[str(window['start'].date())]
                                                           if number == 1 else [], empty=number == 2)))
        stack.enter_context(patch.object(collect_p2pah_cost, 'read_detail',
            side_effect=lambda reader, ident, timeout:self.detailed[ident]))

    def make_week(self, monday):
        start = str(monday)
        days = [str(monday + timedelta(days=i)) for i in range(7)]
        scope = dict(start=start, end=days[-1], site_id='266', gid='1327')
        paid, traded = start+' 10:00:00', start+' 11:00:00'
        admins, labels, deliveries, rows = [], [], [], []
        for i, platform in enumerate(('PS','XBOX','PC')):
            ident = str(monday.day * 100 + i)
            sn = 'order-' + ident
            admins.append(dict(order_no=sn, site_id='266', site={'full_title':SITE}, gid='1327', pay_status='1',
                paytime=paid, status_format='已完成', amount_usd_format='15', amount_rmb_format='100',
                fc27_coins=dict(platform=platform, purchase_k='200', delivered_k='200',
                    regular_usd='15', observed_at=MONDAY.isoformat())))
            labels.append({'订单号':hashlib.sha256(sn.encode()).hexdigest(), '付款时间':paid,
                           '产品类型':'货币(Gold)', '折扣金额':'0'})
            self.detailed[ident] = dict(complete=True, goods=[dict(pid='9', gid='1322', cid='1', unit='K',
                                                                   qty='200', used='200')], deliveries=[])
            lots = [('100','.1','10','own'), ('100','.4','40','external')] if platform=='PS' else [
                ('200','.4','80','external')]
            for j, (quantity, price, total, supplier) in enumerate(lots):
                did = ident + str(j)
                deliveries.append(dict(delivery_id=did, genre='1', source=SITE, sn=sn, qty=quantity, gift='0',
                                       cost_unit=price, cost_total=total, trade_at=traded))
                rows.append(dict(record_id=did, order_id=ident, platform=platform, quantity=quantity, gift='0',
                    cny_per_1k=price, cost_total=total, supplier='seller ('+supplier+')', trade_at=traded))
                self.detailed[ident]['deliveries'].append(dict(id=did,pid='9',qty=quantity,gift='0',
                                                               price=price,total=total))
        for day in days:
            (self.root / 'delivery-days' / (day+'.json')).write_text(json.dumps(dict(
                contract='channel-order-deliveries-v1', complete=True, period=dict(start=day,end=day),
                generatedAt=day+'T23:59:59+08:00', rows=deliveries if day==start else [])),encoding='utf8')
        self.list_rows[start] = rows
        self.shared[start] = dict(rows=admins, dataset=dict(_private_dataset=True, revision_selection='published_pins',
            publication_id=PUBLICATION, source_revision=PUBLICATION, data_revision=1, effective_scope=scope,
            rows=labels), identity_catalog=dict(complete=True, rows=admins), coverage=dict(admin_complete=True,
            publication_id=PUBLICATION, source_revision='revision-'+start, captured_at=MONDAY.isoformat(),
            day_revisions={d:'receipt-'+d for d in days}))
        self.certified[start] = {('266', r['order_no']) for r in admins}

    def read_es(self, scope, publication_id=None):
        week = self.shared[scope['start']]
        self.assertEqual(scope, week['dataset']['effective_scope'])
        self.assertIn(publication_id, (None, PUBLICATION))
        return week

    def with_fixture_proof(self):
        project = order_facts_source.project_order_facts
        def project_with_proof(*args, scope, source_coverage, **kwargs):
            self.assertEqual(source_coverage['publication_id'], PUBLICATION)
            self.assertEqual(source_coverage['source_revision'], 'revision-'+scope['start'])
            self.assertEqual(scope, self.shared[scope['start']]['dataset']['effective_scope'])
            return project(*args, scope=scope, source_coverage=source_coverage,
                           complete_cost_orders=self.certified[scope['start']], **kwargs)
        return patch.object(order_facts_source, 'project_order_facts', project_with_proof)

    def test_d2_certified_split_shipments_reach_weekly_proposals(self):
        with self.with_fixture_proof():
            result = weekly_ladder.run(self.db, 'plan', MONDAY)
        self.assertEqual(result['status'], 'assessed')
        rows = self.db.all('ladder_proposals')
        self.assertEqual(len(rows),3)
        ps = next(r for r in rows if r['platform']=='PS')
        self.assertEqual(ps['status'],'PROPOSED')
        self.assertEqual(Decimal(ps['procurement_gross_cny']),50)
        self.assertEqual(Decimal(ps['strategy_gross_cny']),20)
        self.assertEqual(ps['rule'],'repair_margin')
        self.assertEqual(self.db.get('pricing_plans','plan')['revision'],11)
        self.assertEqual(self.db.all('operations'),[])

    def test_one_missing_certificate_blocks_the_entire_assessment(self):
        self.certified['2026-11-16'].remove(('266','order-1600'))
        with self.with_fixture_proof(), self.assertRaisesRegex(ValueError,'weekly_same_order_procurement_missing'):
            weekly_ladder.run(self.db, 'plan', MONDAY)
        self.assertEqual(self.db.all('ladder_proposals'),[])
        self.requests.assert_not_called()

    def test_real_archive_reader_without_certificate_keeps_complete_window_observed_only(self):
        with self.assertRaisesRegex(ValueError,'weekly_same_order_procurement_missing'):
            weekly_ladder.run(self.db, 'plan', MONDAY)
        self.assertEqual(self.db.all('ladder_proposals'),[])
        self.requests.assert_not_called()
