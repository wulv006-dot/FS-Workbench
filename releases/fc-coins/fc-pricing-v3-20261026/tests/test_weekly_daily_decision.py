"""Two published paid weeks through the daily cost reader and weekly target decision."""
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
import hashlib
import unittest
from unittest.mock import patch

import test_weekly_cost_proof as evidence
from fc_pricing_v3.curve_strategy_v6 import market_anchor_parameters
from fc_pricing_v3.weekly_ladder import propose_adoption, read_week


class DailyWeeklyDecision(unittest.TestCase):
    def test_split_shipment_drives_ps_target_while_small_xbox_gap_needs_no_lookup(self):
        data = evidence.DailyPaidCohort()
        self.addCleanup(data.doCleanups)
        data.setUp()
        data.write_market()
        data.shipments[0]['quantity_unit'] = 'K'
        # Current PS is a single 200K order: 100K owned for ¥10, 100K purchased for ¥40.
        # The other platform has one paid ¥1 order whose procurement is still unknown.
        recent = data.admin.return_value
        small_order = data.rows[1]
        small_order['fc27_coins'].update(platform='XBOX', regular_usd='.14')
        small_order.update(amount_rmb_format='1', amount_usd_format='.14')
        data.status[str(evidence.START), small_order['order_no']]['amountUsd'] = '.14'

        prior_start = evidence.START - timedelta(weeks=1)
        prior = deepcopy(recent)
        prior_rows = []
        prior_labels = []
        for i, platform in enumerate(('PS', 'XBOX', 'XBOX')):
            row = deepcopy(small_order)
            name = 'prior-' + str(i)
            row.update(id=str(10+i), order_no=name, paytime=str(prior_start)+' 10:00:00')
            row['fc27_coins']['platform'] = platform
            prior_rows.append(row)
            prior_labels.append(dict(recent['dataset']['rows'][0], 订单号=hashlib.sha256(name.encode()).hexdigest()))
        prior['rows'] = prior['identity_catalog']['rows'] = prior_rows
        prior['dataset']['rows'] = prior_labels
        prior['coverage'].update(source_revision='prior-revision',day_revisions={
            str(prior_start+timedelta(days=i)):'prior-receipt' for i in range(7)})
        publications = {str(evidence.START):recent, str(prior_start):prior}
        data.admin.side_effect = lambda scope, **kwargs: publications[scope['start']]
        windows = dict(data.archive, rows=[], revision='prior-shipping', intervals=[
            (str(prior_start)+' 00:00:00', str(evidence.START)+' 00:00:00')])
        def shipments(keys, *, as_of):
            return data.archive if (evidence.SITE, 'mixed') in keys else windows
        with patch('order_delivery_index.read_evidence', side_effect=shipments):
            current = read_week(evidence.START, evidence.NOW, source=data.source)
            previous = read_week(prior_start, evidence.NOW, publication_id=current['publication_id'], source=data.source)
        self.assertEqual(data.admin.call_args_list[1].kwargs, {'publication_id':'pin'})

        terms = market_anchor_parameters()
        for bands in terms.values():
            for segment in bands.values():
                segment['p_low'] = '-.10'
        proposals = propose_adoption(previous, current, terms, now=evidence.NOW,
            margin_band={p:{'target':'.31'} for p in terms}, resolve=data.source.resolve,
            can_lookup=data.source.can_lookup)
        self.assertEqual(proposals['gaps'], [])
        rows = {row['platform']:row for row in proposals['proposals']}
        ps = rows['PS']
        self.assertEqual(ps['orders'], 1)
        self.assertEqual(Decimal(ps['procurement_gross_cny']), 50)
        self.assertEqual(Decimal(ps['strategy_gross_cny']), 20)
        self.assertEqual((ps['rule'], Decimal(ps['after_t'])), ('repair_margin', Decimal('.32')))

        gap = current['daily'][str(evidence.START)]['XBOX']['small']['gaps']
        self.assertEqual([(Decimal(g['paid_cny']), g['can_resolve']) for g in gap], [(Decimal('1'), True)])
        xbox = rows['XBOX']
        self.assertEqual((xbox['previous_orders'], xbox['orders']), (2, 1))
        self.assertEqual((xbox['rule'], Decimal(xbox['after_t'])), ('protect_orders', Decimal('.30')))
        self.assertIsNone(xbox['procurement_gross_cny'])
        self.assertTrue(all(row['detail_requests'] == 0 for row in rows.values()))
        data.order.delivery_page.assert_not_called()
        data.order.order_detail.assert_not_called()
