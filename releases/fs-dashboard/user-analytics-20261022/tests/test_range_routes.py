"""Run the Range HTTP handler with isolated service dependencies."""
import ast
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit


MODULE = Path(__file__).resolve().parents[1]
RANGE = MODULE.parent / 'daily-archive-20261021/source/range_api.py'
sys.path[:0] = [str(MODULE / 'source'), str(MODULE.parents[2] / 'opt/fs-access-policy')]


class RangeRoutes(unittest.TestCase):
    def setUp(self):
        # Skip module initialization, which binds production services and paths.
        tree = ast.parse(RANGE.read_text(encoding='utf-8'))
        handler = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Handler')
        context = dict(BaseHTTPRequestHandler=BaseHTTPRequestHandler, urlsplit=urlsplit,
                       encoded=lambda body: json.dumps(body).encode('utf-8'),
                       USERS=None, USERS_ERROR='', CUSTOMER_TRACKING=None, LIVE_ADMIN=None,
                       CAMPAIGN_WEEKLY=None, CAMPAIGN_RECOMMENDATIONS=None,
                       CONVERSATION_PREFIX='/hermes/conversation')
        exec(compile(ast.Module(body=[handler], type_ignores=[]), str(RANGE), 'exec'), context)
        server = HTTPServer(('127.0.0.1', 0), context['Handler'])
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.address = server.server_address

    def request(self, method, path, user=''):
        connection = HTTPConnection(*self.address, timeout=3)
        try:
            connection.request(method, path, headers={'X-Auth-User': user})
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_live_get_and_post_routes_remain_available(self):
        status, _, body = self.request('GET', '/health')
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)['ok'])
        for method, path in (('GET', '/users/live-orders'),
                             ('POST', '/internal/hermes/campaign-weekly')):
            with self.subTest(method=method, path=path):
                self.assertEqual(self.request(method, path, 'operator')[0], 503)

    def test_audience_route_returns_csv_to_an_authorized_operator(self):
        from fc_audience_archive import Archive
        from fc_audience_http import PAGE
        import rbac

        policy = rbac.default_policy()
        policy['bindings']['operator'] = {'roles': ['Viewer'], 'grants': [
            {'resources': ['fc-audience'], 'actions': ['view']}]}
        payload = 'segment,email\r\nhigh_value_seed,buyer@example.test\r\n'.encode('utf-8-sig')
        with tempfile.TemporaryDirectory() as directory:
            archive = Archive(Path(directory))
            archive.publish({'cutoff_date': '2026-12-06'}, payload)
            with patch('user_runtime.live_policy', return_value=(rbac, policy)), \
                    patch('fc_audience_archive.Archive', return_value=archive):
                self.assertEqual(self.request('GET', PAGE + 'latest.csv')[0], 401)
                status, headers, body = self.request('GET', PAGE + 'latest.csv', 'operator')
        self.assertEqual((status, body), (200, payload))
        self.assertEqual(headers['Content-Type'], 'text/csv; charset=utf-8')
        self.assertEqual(headers['Content-Disposition'], 'attachment; filename="fc-audience-2026-12-06.csv"')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(headers['Content-Length'], str(len(payload)))
