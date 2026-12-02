import datetime as dt
import json
import os
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from mmoexp_google_data.seo import reino_sync


NOW = dt.datetime.fromisoformat('2026-12-01T02:30:00+08:00')
CONFIG = {'sources': {'reino': {'enabled': True, 'game': 'FC27', 'projects': ['FC27'],
                                 'presync': {'enabled': True}}}}
DONE = dict(total=3, checked=2, alreadyDone=1, remaining=0, partial=False)
ENV = dict(REINO_EMAIL='private-email', REINO_PASSWORD='private-password',
           REINO_SUPABASE_URL='https://example.invalid', REINO_PUBLISHABLE_KEY='private-key')


class Sync(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.now = NOW
        self.responses = []
        self.countries = [dict(id='us', code='US'), dict(id='de', code='DE')]
        self.timeouts = []

    def exchange(self, conn, method, path, body, headers):
        if path.startswith('/auth/'):
            return dict(access_token='private-token', user={'id': 'user'})
        if method == 'GET':
            query = parse_qs(urlsplit(path).query)
            if path.startswith('/rest/v1/projects?'):
                self.assertEqual(query['name'], ['eq.FC27'])
                return [dict(id='p', name='FC27')]
            self.assertTrue(path.startswith('/rest/v1/project_countries?'))
            self.assertEqual(query['project_id'], ['eq.p'])
            return [country for country in self.countries
                    if query.get('archived_at') != ['is.null'] or not country.get('archived_at')]
        self.assertEqual(path, '/functions/v1/serp-rank-check')
        self.assertEqual(headers['Authorization'], 'Bearer private-token')
        self.calls.append(json.loads(body))
        self.timeouts.append(conn.sock.timeout)
        return self.responses.pop(0) if self.responses else DONE

    def run_sync(self):
        owner = self
        class Connection:
            def __init__(self, *args, **kwargs):
                self.sock = self
            def connect(self): pass
            def close(self): pass
            def fileno(self): return 1
            def settimeout(self, seconds): self.timeout = seconds
            def request(self, method, path, body=None, headers=None):
                self.value = owner.exchange(self, method, path, body, headers)
            def getresponse(self):
                value = self.value
                class Response:
                    status = value if isinstance(value, int) else 200
                    raw = json.dumps(value).encode()
                    def read1(self, size):
                        raw, self.raw = self.raw, b''
                        return raw
                    def close(self): pass
                return Response()
        with patch.dict(os.environ, ENV), patch('http.client.HTTPSConnection', Connection):
            return reino_sync.run(CONFIG, clock=lambda: self.now)

    def test_calls_each_country_in_configured_project_with_both_devices(self):
        receipt = self.run_sync()
        self.assertEqual(self.calls, [dict(projectId='p', countryId=country, keywordId=None,
                                          groupId=None, device=None, force=False) for country in ('us','de')])
        self.assertTrue(all(179 < timeout <= 180 for timeout in self.timeouts))
        self.assertEqual([c['checked'] for c in receipt['countries']], [2, 2])

    def test_archived_country_is_excluded_from_provider_calls(self):
        self.countries.insert(1, dict(id='ro', code='RO', archived_at='2026-12-01T02:30:00+08:00'))
        receipt = self.run_sync()
        self.assertEqual(receipt['status'], 'ok')
        self.assertEqual([call['countryId'] for call in self.calls], ['us', 'de'])

    def test_only_incomplete_countries_retry_up_to_three_times(self):
        self.responses = [dict(DONE, partial=True)] * 4 + [dict(DONE, remaining=1), DONE]
        receipt = self.run_sync()
        self.assertEqual([call['countryId'] for call in self.calls], ['us']*4 + ['de']*2)
        self.assertEqual([row['error'] for row in receipt['countries']], ['INCOMPLETE', None])

    def test_provider_failure_keeps_next_country_and_redacts_responses(self):
        for status in (504, 546):
            with self.subTest(status=status):
                self.responses = [status, dict(DONE, continueHint='private-provider-text')]
                receipt = self.run_sync()
                self.assertEqual([row['error'] for row in receipt['countries']], [f'HTTP_{status}', None])
                self.assertNotIn('private-', json.dumps(receipt))

    def test_stops_at_deadline_even_when_authorized_retry_is_pending(self):
        self.now = NOW.replace(hour=3, minute=14, second=59)
        original = self.exchange
        def late_response(conn, method, path, body, headers):
            value = original(conn, method, path, body, headers)
            if self.calls:
                self.now += dt.timedelta(seconds=1)
            return value
        self.exchange = late_response
        receipt = self.run_sync()
        self.assertEqual(len(self.timeouts), 1)
        self.assertGreater(self.timeouts[0], 0.9)
        self.assertLessEqual(self.timeouts[0], 1)
        self.assertEqual(receipt['error'], 'DEADLINE')
        self.assertEqual(receipt['countries'][0]['elapsed_seconds'], 1)

    def test_configured_deadline_cannot_extend_past_0315(self):
        self.now = NOW.replace(hour=3, minute=21)
        with patch.dict(CONFIG['sources']['reino']['presync'], deadline='03:30'):
            self.run_sync()
        self.assertEqual(self.calls, [])

    def test_rejects_other_function_rest_write_and_out_of_scope_project(self):
        client = reino_sync.SyncClient({}, lambda: 180)
        body = dict(projectId='other', countryId='us', keywordId=None, groupId=None, device=None, force=False)
        for path in ('/functions/v1/serp-rank-check', '/functions/v1/other', '/rest/v1/projects'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                client.request(path, body)

    def test_duplicate_catalog_entry_never_replays_an_unknown_result(self):
        self.countries.insert(1, self.countries[0])
        self.responses = [504, DONE]
        self.run_sync()
        self.assertEqual([call['countryId'] for call in self.calls], ['us', 'de'])
