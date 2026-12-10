"""Synthetic range replies only. Each amount identifies one profile and native interval."""
from datetime import date, datetime, timedelta
import hashlib
from pathlib import Path
import sys
import unittest
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))
import management_facts as facts

HOT = ('FC27', 'POE2', 'D4', 'AION2', 'WOW_FOREVER')
PROFILES = (*HOT, 'MMOEXP')


def amounts(profile, start, end):
    span = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    index = PROFILES.index(profile) + 1
    orders = span * index + int(end[-2:])
    revenue = (1000 if profile == 'MMOEXP' else 10 * index) + orders
    margin = -25 if profile == 'AION2' else 50
    return revenue, orders, revenue * margin / 100, margin


def replay(path):
    q = {k: v[0] for k, v in parse_qs(urlsplit(path).query).items()}
    profile, start, end = (q[k] for k in ('profile', 'start', 'end'))
    rev, orders, _, margin = amounts(profile, start, end)
    period = {'start': start + ' 00:00', 'end': (date.fromisoformat(end) + timedelta(days=1)).isoformat() + ' 00:00'}
    def metric(value, unit):
        return {'status': 'available', 'value': value, 'unit': unit}
    scope = dict(status='available', normalisedScope='all-websites', period=period)
    admin = dict(scope, filters=dict(site='', game='' if profile == 'MMOEXP' else PROFILES.index(profile) + 1,
                                     date=list(period.values()), pay_status=1, order_status=''),
                 metrics=dict(revenueUsd=metric(rev, 'USD'), orders=metric(orders, 'orders'),
                              refundAmountUsd=metric(orders / 4, 'USD')))
    order = dict(scope, currency='USD', metrics=dict(profitMarginPct=metric(margin, 'percent')))
    body = dict(status='available', scopeContractId=facts.SOURCE_CONTRACT,
                query=dict(q, period=period, timezone='Asia/Shanghai'),
                profile=dict(key=profile, supplement=admin, primary=order),
                sources={k: {'status': 'available'} for k in ('Admin', 'Order')})
    return {'http_status': 200, 'body': body}


def collect(end, reader=replay):
    targets = {'period': '2026-12', 'overview': {'games': []}, 'models': {}}
    for profile in HOT:
        targets['overview']['games'].append(dict(profile=profile, name=profile, grp='test', owner='test'))
        targets['models'][profile] = dict(l1=[dict(id='prof', val=100)], l2=[], weeks=[])
    day = date.fromisoformat(end) + timedelta(days=1)
    return facts.collect(datetime.combine(day, datetime.min.time(), facts.SH), targets, reader)


class HomeDailyFacts(unittest.TestCase):
    def test_legacy_serialization_matches_frozen_baseline(self):
        # SHA-256 of the complete serialized output at 11bce4fe with this synthetic reader.
        golden = {
            '2026-12-03': '1df4292d320a2bf5730eb96a9b94c1666586d974ad492ceba11da3c1f843c0b1',
            '2026-12-05': '8ab12a286bc748bd7c862c3cc44abd14aef5fa72b2ceb9c59dca2dc915d8148a',
            '2026-12-09': 'e407f4bbe040c0d33e5d6811687f79de1dbe05e943108a73ea0fbd5067b4f6f3',
        }
        for end, expected in golden.items():
            data = collect(end)
            actual_id = data.pop('snapshotId')
            self.assertEqual(actual_id, 'management-' + facts.fingerprint(data)[:24])
            del data['platform']
            for project in data['projects']:
                del project['last7']
                for point in project['daily']:
                    for key in ('prof', 'mar', 'profitStatus'):
                        del point[key]
            data['snapshotId'] = 'management-' + facts.fingerprint(data)[:24]
            self.assertEqual(hashlib.sha256(facts.stable(data).encode()).hexdigest(), expected)

    def test_new_source_failure_leaves_legacy_status_and_values_intact(self):
        def missing(path):
            q = parse_qs(urlsplit(path).query)
            if q['start'] == ['2026-12-03'] and q['end'] == ['2026-12-09']:
                return {'http_status': 403}
            reply = replay(path)
            del reply['body']['profile']['supplement']['metrics']['refundAmountUsd']
            if q['start'] == q['end'] == ['2026-12-04']:
                reply['body']['profile']['primary']['status'] = 'unavailable'
            return reply
        result = collect('2026-12-09', missing)
        self.assertEqual(result['status'], collect('2026-12-09')['status'])
        for scope in [*result['projects'], result['platform']]:
            self.assertEqual(scope['last7']['status'], 'unavailable')
            self.assertIsNone(scope['last7']['values']['rev'])
            self.assertEqual(scope['month']['status'], 'available')
            self.assertIsNone(scope['daily'][3]['prof'])
            self.assertIsNotNone(scope['daily'][3]['rev'])
        self.assertEqual(result['projects'][0]['daily'][3]['profitStatus'], 'unavailable')
        self.assertEqual(result['platform']['month']['refundStatus'], 'unavailable')
        self.assertIsNone(result['platform']['month']['values']['refund'])

    def test_four_values_come_from_each_whole_interval(self):
        for day in (3, 5, 9):
            end = date(2026, 12, day)
            data = collect(end.isoformat())
            scopes = {row['profile']: row for row in data['projects']}
            scopes['MMOEXP'] = data['platform']
            for profile, scope in scopes.items():
                for name, start in [('yesterday', end), ('last7', end - timedelta(days=6)), ('month', end.replace(day=1))]:
                    with self.subTest(end=end, profile=profile, period=name):
                        row = scope[name]
                        self.assertEqual(row['period'], dict(start=start.isoformat(), end=end.isoformat()))
                        expected = amounts(profile, start.isoformat(), end.isoformat())
                        self.assertEqual(tuple(row['values'][k] for k in ('rev', 'ord', 'prof', 'mar')), expected)
                        if profile == 'MMOEXP':
                            self.assertEqual(row['values']['refund'], expected[1] / 4)
                        else:
                            self.assertNotIn('refund', row['values'])
                for point in scope['daily']:
                    expected = amounts(profile, point['d'], point['d'])
                    self.assertEqual((point['rev'], point['ord'], point['prof']), expected[:3])
                    if profile != 'MMOEXP':
                        self.assertEqual(point['mar'], expected[3])


if __name__ == '__main__':
    unittest.main()
