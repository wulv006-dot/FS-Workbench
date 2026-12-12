import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))

from fc_pricing_v3 import price_perception_v6
from fc_pricing_v3.price_perception_v6 import price_perception
from fc_pricing_v3.price_curve import band_price_usd

QUANTITIES = (10, 50, 80, 100, 200, 300, 500, 600, 800, 1000, 1500, 2000, 3000, 4000, 5000)


def scenario(small, large, *, small_cost='6.50', large_cost='69', small_high='10.25', large_low='90',
             target='.35'):
    tiers = [
        dict(purchase_k=str(k), promised_bonus_k=str(k * 3 // 100 if k >= 1000 else 0),
             native_price_usd=str(band_price_usd(small if k < 1000 else large, 100 if k < 1000 else 1000, k)))
        for k in QUANTITIES
    ]
    paths = [dict(path_id=band, purchase_k=str(k), regular_usd=price, net_receipt_usd=price, safe_cost_usd=cost)
             for band, k, price, cost in (('small', 100, small, small_cost), ('large', 1000, large, large_cost))]
    proof = dict(average_discount={'retained_ratio': '1'}, paths=paths,
                 baskets={'main': {'members': [dict(path_id=row['path_id'], weight='1') for row in paths]}})
    margin_band = dict(target=target, bands={'small': dict(low='1', high=small_high),
                                           'large': dict(low=large_low, high='150')})
    return tiers, proof, margin_band


class PricePerception(unittest.TestCase):
    def test_raises_small_first_for_own_bonus_adjusted_inversion(self):
        audit = price_perception(*scenario('9.90', '103.00'))
        self.assertEqual(audit['repair_anchors'], {'small': '10.00', 'large': '103.00'})
        self.assertEqual([gap['purchase_k'] for gap in audit['old_inversions']], ['1000'])
        self.assertEqual(audit['new_inversions'], [])

    def test_cuts_large_only_when_small_hits_its_ceiling_and_keeps_28_percent_floor(self):
        audit = price_perception(*scenario('9.90', '103.00', small_high='9.94', large_low='30'))
        # Small goes to its ceiling first, then large takes the smallest cut that clears it.
        self.assertEqual(audit['repair_anchors'], {'small': '9.94', 'large': '102.38'})
        self.assertEqual(audit['new_inversions'], [])
        for limits in ({'large_low': '102.50'}, {'large_cost': '73.80'}):
            with self.subTest(limits=limits):
                audit = price_perception(*scenario('9.90', '103.00', small_high='9.94', **limits))
                self.assertEqual(audit['gap'], 'inversion_unresolved')
                self.assertEqual(audit['new_anchors'], {'small': '9.94', 'large': '102.50'})
                self.assertEqual(audit['old_inversions'][0]['excess_usd_per_delivered_k'], '0.001')
                self.assertLess(Decimal(audit['new_inversions'][0]['excess_usd_per_delivered_k']),
                                Decimal('0.00012'))
                self.assertGreaterEqual(Decimal(audit['new_margins']['large']), Decimal('.28'))
                self.assertEqual(audit['rounding'], {})

    def test_partial_repair_stops_at_both_margin_limits_without_rounding(self):
        # Synthetic net costs. Raising another cent breaks 36%, cutting another breaks 28%.
        for large in ('45.27', '42.44'):
            audit = price_perception(*scenario('3.98', large, small_cost='2.585', large_cost='29.95',
                                               small_high='4.52', large_low='37.73'))
            self.assertEqual(audit['new_anchors'], dict(small='4.03', large='41.60'))
            self.assertEqual(audit['gap'], 'inversion_unresolved')
            self.assertNotIn('repair_anchors', audit)
            self.assertEqual(audit['new_tiers']['800'], '32.24')
            self.assertEqual(audit['new_tiers']['5000'], '208.00')

    def test_partial_repair_respects_locked_bands_and_exact_market_limits(self):
        inputs = scenario('9.90', '103.00')
        position = dict(market_bands={
            'small': dict(reference_package_usd={'Lootbar': '9.945'}),
            'large': dict(reference_package_usd={'Lootbar': '102.495'})},
            parameters={'small': dict(p='0', p_low='-.1'), 'large': dict(p='.1', p_low='0')})
        for locked, small, large in (((), '9.94', '102.50'), (('small',), '9.90', '102.50'),
                                     (('large',), '9.94', '103.00'), (('small', 'large'), '9.90', '103.00')):
            with self.subTest(locked=locked):
                audit = price_perception(*inputs, position=position, locked_bands=locked)
                self.assertEqual(audit['gap'], 'inversion_unresolved')
                self.assertEqual(audit['new_anchors'], dict(small=small, large=large))

    def test_in_band_bonus_inversion_does_not_justify_cutting_the_large_band(self):
        tiers, proof, margin = scenario('9.90', '103.00', small_high='9.94', large_low='102.50')
        next(row for row in tiers if row['purchase_k'] == '1500')['promised_bonus_k'] = '0'
        audit = price_perception(tiers, proof, margin)
        self.assertEqual(len(audit['old_inversions']), 2)
        self.assertEqual(audit['new_tiers'], audit['old_tiers'])
        self.assertEqual(audit['gap'], 'inversion_unresolved')

    def test_cent_rounding_of_derived_tiers_is_not_an_inversion(self):
        # 1500K = 97.29 x 1.5 = 145.935, written as 145.94: half a cent of rounding, not a price signal.
        tiers, proof, margin = scenario('10.00', '97.29', large_cost='63.40')
        self.assertEqual(next(r for r in tiers if r['purchase_k'] == '1500')['native_price_usd'], '145.94')
        audit = price_perception(tiers, proof, margin)
        self.assertEqual(audit['old_inversions'], [])
        self.assertNotIn('gap', audit)

    def test_threshold_rounding_applies_to_the_full_table(self):
        for previous, ending, small, cost in (('40.40', '39.99', '4.40', '26.15'),
                                               ('101.20', '99.99', '10.00', '65.00')):
            with self.subTest(previous=previous):
                tiers, proof, margin = scenario(small, previous, small_cost='2.86' if small == '4.40' else '6.50',
                                                large_cost=cost, large_low='30')
                even_multiples = [row for row in tiers if row['purchase_k'] != '1500']
                audit = price_perception(even_multiples, proof, margin)
                self.assertEqual(audit['new_anchors']['large'], ending)
                self.assertEqual(audit['rounding']['large']['direction'], 'down')
                # Odd tiers such as 1500K only carry cent rounding, so the full table rounds too.
                full = price_perception(tiers, proof, margin)
                self.assertEqual(full['new_anchors']['large'], ending)
                self.assertEqual(full['new_inversions'], [])

    def test_large_capped_below_target_band_still_rounds(self):
        # rev13 shape: t 35%, large held near 30% by the market ceiling.
        audit = price_perception(*scenario('4.13', '42.44', small_cost='2.68', large_cost='29.71', large_low='38'))
        self.assertEqual(audit['new_anchors']['large'], '42.49')
        self.assertEqual(audit['rounding']['large']['direction'], 'up')
        self.assertEqual(audit['new_inversions'], [])

    def test_small_threshold_rounding_stays_inside_the_target_band(self):
        # $5.04 at 34.13%: $4.99 would fall to 33.47%, below the 34% lower edge, so small holds.
        audit = price_perception(*scenario('5.04', '51.00', small_cost='3.32', large_cost='33.15', large_low='45'))
        self.assertEqual(audit['new_anchors']['small'], '5.04')
        self.assertEqual(audit['new_inversions'], [])

    def test_modes_default_off_and_follow_the_file_on_the_next_read(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'config.json'
            with patch.object(price_perception_v6, 'CONFIG', config):
                self.assertEqual(price_perception_v6.price_perception_modes(), {})
                config.write_text('{"PS":"shadow","XBOX":"off","PC":"live"}', encoding='utf-8')
                self.assertEqual(price_perception_v6.price_perception_modes(), {'PS': 'shadow', 'PC': 'live'})
                config.write_text('{"XBOX":"shadow","PS":"invalid"}', encoding='utf-8')
                self.assertEqual(price_perception_v6.price_perception_modes(), {'XBOX': 'shadow'})

    def test_threshold_has_priority_even_when_previous_price_already_ends_in_49(self):
        tiers, proof, margin = scenario('4.40', '40.49', small_cost='2.86', large_cost='26.15', large_low='38')
        tiers = [row for row in tiers if row['purchase_k'] != '1500']
        audit = price_perception(tiers, proof, margin)
        self.assertEqual(audit['new_anchors']['large'], '39.99')

    def test_shadow_preserves_write_target_and_live_reproves_the_same_proposal(self):
        from copy import deepcopy
        from fc_pricing_v3 import runtime
        from fc_pricing_v3.price_curve import IDENTITY_FIELDS, TWO_BAND_PRICE_EDIT, curve_key, read_curve
        from test_curve_writer_v6 import ALL_ID, PRIMARY_ID, goods
        from test_price_curve_v6 import EDITOR_CONTRACT
        from test_pricing_proof_v6 import fixture

        tiers, proof, margin = scenario('9.90', '103.00')
        from datetime import datetime, timezone
        margin['decision_round'] = runtime.margin_band_round(
            datetime(2026, 12, 12, 2, 44, tzinfo=timezone.utc), [9, 13], manual=True, automatic=False)
        editor = dict(EDITOR_CONTRACT, price_edit_policy=TWO_BAND_PRICE_EDIT)
        def curve(site, goods_id):
            row = goods(goods_id, site, '9.90', '103')
            row['more'] = dict(gold=[r['purchase_k'] for r in tiers], give=[r['promised_bonus_k'] for r in tiers],
                               price=[r['native_price_usd'] for r in tiers], discount=[100]*15,
                               hot=[0]*15, delivery_time=['1h']*15)
            return read_curve(row, {key: row[key] for key in IDENTITY_FIELDS}, editor)

        def inputs(candidate):
            _, baskets, evidence, domain = fixture()
            key = curve_key(candidate)
            domain['curve_key'] = evidence['curve_key'] = evidence['paths'][0]['curve_key'] = key
            price = next(t['native_price_usd'] for t in candidate['tiers'] if t['purchase_k'] == '1000')
            evidence['paths'][0].update(regular_usd=price, net_receipt_usd=price)
            return dict(baskets=baskets, evidence=evidence, domain=domain)

        current = curve(266, PRIMARY_ID)
        base = dict(primary_curve=current, all_before=curve(0, ALL_ID), editor_contract=editor,
                    price_insurance=dict(day_anchors={'small':'9.90', 'large':'103'}, market_per_100k=['10']),
                    primary_inputs={}, all_inputs={}, all_targets={},
                    temporary_cost_protection=dict(final_curve=current, final_key=curve_key(current),
                        stability={}, segments={}, preference={}, market_anchor={}, gaps=[], status='PROVEN'))
        # A non-decision round that only repairs unit_price must not pick up a business price move.
        hold = deepcopy(base)
        hold['temporary_cost_protection']['final_key'] = 'unit-price-repair'
        quiet = dict(margin, decision_round={'is_decision_round': False})
        runtime._freeze_price_perception(hold, inputs, proof, 'live', quiet, schedule_hold=False)
        self.assertFalse(hold['temporary_cost_protection']['preference']['price_perception']['would_apply_live'])
        self.assertEqual(hold['temporary_cost_protection']['final_curve'], current)
        self.assertEqual(hold['all_targets'], {})

        for mode in ('shadow', 'live'):
            entry = deepcopy(base)
            runtime._freeze_price_perception(entry, inputs, proof, mode, margin, schedule_hold=False)
            frozen = entry['temporary_cost_protection']
            audit = frozen['preference']['price_perception']
            self.assertTrue(audit['would_apply_live'], audit)
            self.assertEqual(audit['new_anchors']['small'], '10.00')
            if mode == 'shadow':
                self.assertEqual(frozen['final_curve'], current)
                self.assertEqual(entry['all_targets'], {})
            else:
                key = frozen['final_key']
                self.assertNotEqual(key, curve_key(current))
                after = entry['all_targets'][key]
                self.assertEqual(after['tiers'], frozen['final_curve']['tiers'])
                self.assertEqual(runtime._validated_curve(after, entry['all_inputs'][curve_key(after)])['status'], 'PROVEN')

        # A valid residual must also survive native compilation and both proofs.
        margin['bands']['small']['high'] = '9.94'
        margin['bands']['large']['low'] = '102.50'
        for mode, decision in (('live', True), ('shadow', True), ('live', False)):
            entry = deepcopy(base)
            policy = deepcopy(margin)
            policy['decision_round']['is_decision_round'] = decision
            runtime._freeze_price_perception(entry, inputs, proof, mode, policy, schedule_hold=False)
            frozen = entry['temporary_cost_protection']
            audit = frozen['preference']['price_perception']
            self.assertEqual(audit['gap'], 'inversion_unresolved')
            self.assertEqual(audit['would_apply_live'], decision, audit)
            if decision and mode == 'live':
                key = frozen['final_key']
                self.assertEqual(entry['all_targets'][key]['tiers'], frozen['final_curve']['tiers'])
                self.assertEqual({t['purchase_k']: Decimal(t['native_price_usd'])
                                  for t in frozen['final_curve']['tiers'] if t['purchase_k'] in ('100', '1000')},
                                 {'100': Decimal('9.94'), '1000': Decimal('102.50')})
            else:
                self.assertEqual(frozen['final_curve'], current)
                self.assertEqual(entry['all_targets'], {})

        blocked = deepcopy(base)
        blocked['price_insurance']['day_anchors']['large'] = '200'
        runtime._freeze_price_perception(blocked, inputs, proof, 'live', margin, schedule_hold=False)
        frozen = blocked['temporary_cost_protection']
        audit = frozen['preference']['price_perception']
        self.assertFalse(audit['would_apply_live'])
        self.assertIn('pricing_curve_daily_move_exceeded', audit['validation_gaps'])
        self.assertEqual(frozen['final_curve'], current)
        self.assertEqual(blocked['all_targets'], {})

        def failing_inputs(candidate):
            data = inputs(candidate)
            data['evidence']['paths'][0].update(safe_cost_usd='90', stress_cost_usd='92')
            return data

        entry = deepcopy(base)
        runtime._freeze_price_perception(entry, failing_inputs, proof, 'live', margin, schedule_hold=False)
        frozen = entry['temporary_cost_protection']
        audit = frozen['preference']['price_perception']
        self.assertFalse(audit['would_apply_live'])
        self.assertTrue(audit['validation_gaps'])
        self.assertEqual(frozen['final_curve'], current)
        self.assertEqual(entry['all_targets'], {})


if __name__ == '__main__':
    unittest.main()
