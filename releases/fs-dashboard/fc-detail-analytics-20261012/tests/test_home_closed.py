import copy
from datetime import date, datetime
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / 'source'), str(BASE.parent / 'dashboard-refresh-20261025/source')]

from home_closed import archive_summary, build_cells, closed_detail, dates


class ClosedHomeTests(unittest.TestCase):
    def setUp(self):
        self.day = date(2026, 5, 9)
        self.definition = ('D4', 'game', 2, 3, 'rpg')
        span = {'start': '2026-05-08 00:00', 'end': '2026-05-09 00:00'}
        source = dict(status='available', period=span, normalisedScope='all-websites',
                      capturedAt='2026-05-09T00:01:00+08:00')
        admin = dict(source, filters=dict(game=3, date=list(span.values()), order_status='', pay_status=1, site=''),
                     dimensions=dict(channels=[dict(code='site', name='site', orders=2, revenueUsd=12.75)],
                                     games=[dict(adminGameId=3, name='game', orders=2, revenueUsd=12.75)]),
                     metrics=dict(revenueUsd=dict(value=12.75, unit='USD'), orders=dict(value=2, unit='orders')))
        order = dict(source, currency='USD', filters=dict(gid='2', tid='', status='3',
                     start_paytime=span['start'], end_paytime=span['end']),
                     metrics=dict(profitMarginPct=dict(value=-12, unit='percent')))
        self.doc = dict(status='available', consistentPeriod=True, currency='USD',
                        scopeContractId='all-websites-order-primary-admin-supplement-v1', rangeId='r1',
                        generatedAt=source['capturedAt'], archive=dict(version='v1'),
                        query=dict(profile='D4', grain='day', start='2026-05-08', end='2026-05-08',
                                   period=span, adminCohort='paid-all-status-v2'),
                        profile=dict(key='D4', period=span, supplement=admin, primary=order))

    def project(self, doc=None):
        archive = Mock()
        archive.get.return_value = self.doc if doc is None else doc
        return archive_summary(archive, self.definition, *dates('yesterday', self.day))

    def test_three_closed_windows_and_first_of_month(self):
        self.assertEqual(dates('week', self.day), ('2026-05-02', '2026-05-08'))
        self.assertEqual(dates('month-closed', self.day), ('2026-05-01', '2026-05-08'))
        self.assertIsNone(dates('month-closed', date(2026, 1, 1)))
        self.assertEqual(dates('yesterday', date(2026, 1, 1)), ('2025-12-31', '2025-12-31'))

    def test_projection_preserves_currency_rates_sources_and_excludes_actor_data(self):
        self.doc['profile']['supplement']['metrics']['private'] = dict(value='actor-specific')
        self.doc['profile']['supplement']['dimensions']['channels'][0]['private'] = 'actor-specific'
        result = self.project()
        self.assertEqual(result['sourceArchive']['version'], 'v1')
        self.assertEqual(result['profile']['supplement']['currency'], 'USD')
        self.assertEqual(result['profile']['supplement']['dimensions']['channels'][0]['revenueUsd'], 12.75)
        self.assertEqual(result['profile']['primary']['metrics']['profitMarginPct']['value'], -12)
        self.assertNotIn('actor-specific', str(result))

    def test_wrong_period_currency_or_original_filters_rejected(self):
        for side, key, value in [('primary', 'period', {}), ('supplement', 'currency', 'EUR'),
                                 ('supplement', 'normalisedScope', 'main')]:
            doc = copy.deepcopy(self.doc)
            doc['profile'][side][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.project(doc)
        self.doc['profile']['supplement']['filters']['country_code'] = 'US'
        with self.assertRaisesRegex(ValueError, 'filters'):
            self.project()

    def test_all_site_ranking_uses_rows_from_same_reply_and_only_public_aggregate_fields(self):
        self.definition = ('MMOEXP', 'all', 0, '', 'mmoexp')
        self.doc['profile']['key'] = self.doc['query']['profile'] = 'MMOEXP'
        self.doc['query'].pop('adminCohort')
        self.doc['profile']['primary']['filters'].update(gid='0', status='')
        self.doc['profile']['supplement']['filters']['game'] = ''
        self.doc['profile']['supplement']['dimensions']['games'][0]['private'] = 'field'
        result = self.project()
        self.assertEqual(result['profile']['supplement']['dimensions']['games'],
                         [dict(adminGameId=3, name='game', orders=2, revenueUsd=12.75)])

    def test_preview_keeps_missing_cells_explicit_without_creating_any_cache(self):
        from home_closed import PROFILES
        archive = Mock()
        archive.get.return_value = None
        with tempfile.TemporaryDirectory() as tmp:
            rows = list(build_cells(Path(tmp), archive, {p:(p,'name',1,1,'sports') for p in PROFILES},
                                    {}, 'revision', self.day))
            self.assertEqual(len(rows), 21)
            self.assertTrue(all(data is None and failure for _, data, failure in rows))
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_an_older_whole_range_cannot_override_newer_unsigned_native_days(self):
        single = {'as_of':'2026-05-09T02:00:00+00:00', 'coverage':{'paid_complete':True},
                  'shipping_coverage':{'native_summary_reconciled':True}}
        older = {'as_of':'2026-05-09T09:00:00+08:00'}
        with tempfile.TemporaryDirectory() as tmp, patch('home_closed.exact_detail',
                side_effect=[single, single, older]), patch('home_source.project',
                side_effect=ValueError('home_membership_revision_conflict')) as project:
            with self.assertRaisesRegex(ValueError, 'home_coverage_gap'):
                closed_detail(Path(tmp), 'week', '2026-05-07', '2026-05-08', {}, 'rev')
            project.assert_not_called()

    def test_closed_week_validates_every_known_revision_paid_cohort_and_native_shipping(self):
        from fc_detail import atomic
        from home_closed import detail_key
        from home_source import Inputs
        from test_fc_dashboard import CFG, order, ship, dataset
        first, sunday, stop = '2026-10-05', '2026-10-11', '2026-10-12 00:00'
        def source(start, cost, hour):
            raw = dataset([order(1)], [ship(1, cost=cost)])
            span = dict(start=start+' 00:00', end=stop)
            raw.update(as_of=f'2026-10-12T{hour}:00:00+08:00', snapshot_id='fixture-'+hour)
            raw['coverage'].update(period=span, paid_complete=True, missing_days=[])
            raw['shipping_coverage'].update(period=span, native_summary_reconciled=True, native_transactions=1,
                                            detail_shipping_rows=1,native_shipping_sales_cny=100,native_cost_cny=float(cost))
            return raw
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'fc-home').mkdir()
            inputs = Inputs(root/'fc-home','rev')
            inputs.update(sunday,stop,datetime.fromisoformat('2026-10-12T02:00:00+08:00'),
                          lambda _:source(sunday,'70','02'))
            whole = root/'fc-detail'/(detail_key(first,sunday,CFG)+'.json')
            def week():
                return closed_detail(root,'week',first,sunday,CFG,'rev')
            def gross(views, platform='all'):
                return views[platform]['fc_dashboard']['totals']['gross_profit_cny']
            self.assertEqual(gross(closed_detail(root,'yesterday',sunday,sunday,CFG,'rev')),30)
            atomic(whole, source(first,'80','01'))
            with self.assertRaisesRegex(ValueError,'home_coverage_gap'):
                week()
            for patch_to, fields, reason in (
                    ('coverage',dict(paid_complete=False),'home_paid_coverage_incomplete'),
                    ('coverage',dict(missing_days=[first]),'home_paid_coverage_incomplete'),
                    ('shipping_coverage',dict(native_summary_reconciled=False),'home_native_reconciliation_missing')):
                raw = source(first,'70','03')
                raw[patch_to].update(fields)
                atomic(whole,raw)
                with self.subTest(fields=fields), self.assertRaisesRegex(ValueError,reason):
                    week()
            atomic(whole,source(first,'70','03'))
            views = week()
            self.assertEqual(set(views), {'all','PS','XBOX','PC'})
            self.assertEqual((gross(views),gross(views,'PC')), (30,30))
            # A matched native total can still have unassigned deliveries (#1545).
            raw = source(first,'70','04')
            raw['shipping'] = [ship(i,cost='70') for i in range(1,20)] + [ship(20,sn='UNKNOWN')]
            raw['shipping_coverage'].update(status='partial',membership_failures=1,native_transactions=20,
                                            detail_shipping_rows=20,native_shipping_sales_cny=2000,native_cost_cny=1410)
            atomic(whole,raw)
            self.assertEqual(week()['PC']['fc_dashboard']['platform_shipping']['assigned_gross_profit_cny'],570)


if __name__ == '__main__':
    unittest.main()
