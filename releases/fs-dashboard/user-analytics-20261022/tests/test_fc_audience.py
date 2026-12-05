import csv
from datetime import timedelta
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'source'), str(ROOT.parent / 'customer-segments-20261124/source')]

from customer_segments import load_config
from user_contract import stamp


class AudienceCSV(unittest.TestCase):
    def test_membership_at_cutoffs_and_export_contacts(self):
        from fc_audience import build_issue

        cutoff = stamp('2026-12-07')
        orders, contacts = [], {}

        def paid(person, days_ago, amount='10', gid='1327', *, telephone='', country='GB', valid=True):
            key = str(len(orders) + 1)
            at = (cutoff - timedelta(days=days_ago + 1)).isoformat()
            orders.append(dict(order_key=key, paid_at=at, customer_id=person, gid=gid,
                               site='266', valid=valid, body=json.dumps({'amount_usd': amount})))
            contacts[key] = (person, at, person + '@example.test', telephone, country)

        paid('exact500', 40, '499.99', telephone='+442083661177')
        paid('exact500', 14, '0.01', telephone='020 8366 1177')
        paid('under500', 13, '499.99')
        paid('edge90', 90)
        paid('too_old', 91)
        paid('fc26_only', 100, gid='833')
        paid('crossed', 100, gid='833')
        paid('crossed', 7)
        paid('fc26_recent', 6, gid='833')
        paid('unpaid', 0, '900', valid=False)
        paid('revoked', 50, '500', telephone='+442083661177')
        paid('revoked', 0)
        paid('future', -1, '900')
        paid('other_game', 0, '900', gid='99')

        config, _, _ = load_config(ROOT / 'tests/fixtures/does-not-exist.json')
        metadata, payload = build_issue(orders, contacts, cutoff, config)
        self.assertTrue(payload.startswith(b'\xef\xbb\xbf'))
        reader = csv.DictReader(io.StringIO(payload.decode('utf-8-sig')))
        self.assertEqual(reader.fieldnames, ['segment', 'email', 'phone_e164', 'country',
                                             'fc27_total_usd', 'last_paid_date'])
        rows = list(reader)
        by_segment = {key: {row['email'] for row in rows if row['segment'] == key} for key in (
            'high_value_seed', 'fc27_lapsed', 'fc26_not_fc27', 'exclude_recent_buyers')}
        self.assertEqual(by_segment, {
            'high_value_seed': {'exact500@example.test', 'revoked@example.test'},
            'fc27_lapsed': {'exact500@example.test', 'edge90@example.test'},
            'fc26_not_fc27': {'fc26_only@example.test', 'fc26_recent@example.test'},
            'exclude_recent_buyers': {'fc26_recent@example.test', 'revoked@example.test'},
        })
        exact = next(row for row in rows if row['email'] == 'exact500@example.test')
        self.assertEqual(exact, dict(segment='high_value_seed', email='exact500@example.test',
                                    phone_e164='+442083661177', country='GB', fc27_total_usd='500',
                                    last_paid_date='2026-11-22'))
        self.assertTrue(all(row['phone_e164'] == '' for row in rows if row['email'] == 'revoked@example.test'))
        self.assertEqual(metadata['phone_customers'], 1)
        self.assertEqual(metadata['counts'], dict.fromkeys(by_segment, 2))

    def test_archive_keeps_eight_issues_and_does_not_overwrite_on_retry(self):
        from fc_audience_archive import Archive

        with tempfile.TemporaryDirectory() as directory:
            archive = Archive(Path(directory))
            self.assertEqual(archive.periods(), [])
            start = stamp('2026-09-06')
            dates = [(start + timedelta(weeks=week)).date().isoformat() for week in range(9)]
            for end in dates:
                self.assertTrue(archive.publish({'cutoff_date': end}, end.encode()))
            self.assertFalse(archive.publish({'cutoff_date': dates[-1]}, b'different'))
            self.assertEqual([p['cutoff_date'] for p in archive.periods()], dates[:0:-1])
            self.assertEqual(archive.download(), (dates[-1], dates[-1].encode()))
            self.assertEqual(archive.download(dates[1]), (dates[1], dates[1].encode()))
            self.assertIsNone(archive.download(dates[0]))

    def test_page_latest_and_history_require_an_explicit_account_grant(self):
        repo = ROOT.parents[2]
        sys.path.insert(0, str(repo / 'opt/fs-access-policy'))
        import rbac
        from fc_audience_http import PAGE, get

        policy = rbac.default_policy()
        policy['bindings'].update(operator={'roles': ['Viewer'], 'grants': [
            {'resources': ['fc-audience'], 'actions': ['view']}]},
            viewer={'roles': ['Viewer']}, wildcard={'roles': ['Viewer'], 'grants': [
                {'resources': ['*'], 'actions': ['view']}]})
        for path, query in ((PAGE, ''), (PAGE + 'latest.csv', ''),
                            (PAGE + 'download.csv', 'date=2026-12-06')):
            with self.subTest(path=path):
                self.assertEqual(rbac.resolve_resource(path), 'fc-audience')
                for user, status in (('', 401), ('viewer', 403), ('wildcard', 403)):
                    self.assertEqual(get(path, query, user, rbac, policy, None)[0], status)
                for user in ('operator', 'wulv'):
                    self.assertEqual(rbac.authorize(policy, user, 'GET', path), 200)
                    self.assertEqual(rbac.authorize(policy, user, 'POST', path), 403)
        from fc_audience_archive import Archive

        with tempfile.TemporaryDirectory() as directory:
            archive = Archive(Path(directory))
            payload = 'segment,email\r\nhigh_value_seed,buyer@example.test\r\n'.encode('utf-8-sig')
            archive.publish(dict(cutoff_date='2026-12-06', generated_at='2026-12-07T06:00:00+08:00',
                                 phone_customers=0, counts=dict.fromkeys(('high_value_seed', 'fc27_lapsed',
                                 'fc26_not_fc27', 'exclude_recent_buyers'), 1)), payload)
            status, page, _ = get(PAGE, '', 'operator', rbac, policy, archive)
            self.assertEqual(status, 200)
            self.assertIn(b'2026-12-07 06:00', page)
            self.assertIn(b'download.csv?date=2026-12-06', page)
            self.assertNotIn(b'buyer@example.test', page)
            self.assertEqual(get(PAGE + 'latest.csv', '', 'operator', rbac, policy, archive),
                             (200, payload, dict(content_type='text/csv; charset=utf-8', filename='fc-audience-2026-12-06.csv')))
            self.assertEqual(get(PAGE + 'download.csv', 'date=2026-11-29', 'operator', rbac, policy, archive)[0], 404)
            policy['bindings']['operator'].pop('grants')
            self.assertEqual(get(PAGE + 'latest.csv', '', 'operator', rbac, policy, archive)[0], 403)


@unittest.skipUnless(os.name == 'posix', 'Store uses POSIX private file modes')
class AudienceProjection(unittest.TestCase):
    def test_contact_capture_and_correction_stay_out_of_user_analysis(self):
        from fc_audience import build_issue
        from fc_audience_archive import Archive, run
        from fc_audience_contacts import read_contacts
        from user_http import get
        from user_query import Service
        from user_store import Store
        from user_weekly import publication_value, write_publication

        cutoff = stamp('2026-12-07')
        monday = stamp('2026-12-07T06:00:00')
        with tempfile.TemporaryDirectory() as directory:
            config = json.loads((ROOT / 'source/user_config.json').read_text(encoding='utf-8'))
            store = Store(Path(directory) / 'private', b'x' * 32, config)
            archive = Archive(Path(directory))
            row = dict(id='1', order_no='test-1', paytime='2026-12-06T21:30:00', email='buyer@example.test',
                       gid='1327', site_id='266', pay_status=1, status='11', amount_usd_format='500',
                       telephone='020 8366 1177', country_code='GB')
            original = store.replace_window('266', '2026-01-01', '2026-12-07', [row], '2026-12-07')
            self.assertEqual(run(store, archive, monday - timedelta(seconds=1))['status'], 'not_scheduled')
            with self.assertRaisesRegex(ValueError, 'audience_waiting_for_daily_publication'):
                run(store, archive, monday)
            release = publication_value(config, store.coverage(), dict(data_version=original['data_version'], coverage={}),
                                        cutoff, [], monday.isoformat(), 'daily')
            write_publication(store, release, None)
            result = run(store, archive, monday, segment_config=Path(directory) / 'segments.json')
            self.assertEqual((result['status'], result['cutoff_date'], result['data_version']),
                             ('published', '2026-12-06', original['data_version']))
            self.assertIn(b'+442083661177', archive.download()[1])
            self.assertEqual(run(store, archive, monday)['status'], 'reused')
            orders = store.read_at(original['data_version'], '2026-12-06', '2026-12-07')
            segment_config, _, _ = load_config(Path(directory) / 'segments.json')
            _, csv_bytes = build_issue(orders, read_contacts(store, '2026-12-01', cutoff), cutoff, segment_config)
            self.assertIn(b'+442083661177', csv_bytes)
            service = Service(store, lambda *_: True, clock=lambda: cutoff)
            snapshot = service.v4.query({'start': '2026-12-01'}, 'operator')
            params = dict(snapshot_id=[snapshot['snapshot_id']], customer_id=[orders[0]['customer_id']])
            status, body = get(service, '/users/private', dict(params, action=['detail']), 'operator')
            self.assertEqual(status, 200)
            self.assertEqual(len(body['orders']), 1)
            for action in ('detail', 'connector_detail'):
                status, body = get(service, '/users/private', dict(params, action=[action]), 'operator')
                self.assertEqual(status, 200)
                self.assertNotIn('telephone', json.dumps(body))
                self.assertNotIn('8366', json.dumps(body))
            _, projected, _ = store.read()
            self.assertNotIn('telephone', projected[0]['body'])
            self.assertNotIn('country_code', projected[0]['body'])
            self.assertNotIn('8366', orders[0]['body'])
            correction = dict(row)
            del correction['telephone']
            corrected = store.correct_orders('266', {'1': 'admin:266:test-1'}, [correction], '2026-12-07')
            self.assertEqual(corrected['data_version'], original['data_version'])
            _, csv_bytes = build_issue(orders, read_contacts(store, '2026-12-01', cutoff), cutoff, segment_config)
            self.assertIn(b'buyer@example.test,,GB,500,2026-12-06', csv_bytes)

class ReleaseAdapter(unittest.TestCase):
    def test_rollback_accepts_the_real_release_scope(self):
        import shutil
        sys.path.insert(0, str(ROOT / 'deploy'))
        import release_fc_audience as release

        repo = ROOT.parents[2]
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            shutil.copyfile(repo / release.BASE, stage / 'release_navigation_base.py')
            base = release.publisher(stage)
            self.assertEqual(base.expected_files({'scope': release.SCOPE}), set(release.TARGETS))
            self.assertEqual(base.expected_files({'scope': release.SCOPE + '-validate'}), set(release.TARGETS))
            self.assertEqual(base.expected_files({'scope': 'other-release'}), set())
