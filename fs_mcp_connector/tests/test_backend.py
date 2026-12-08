import ast
from datetime import datetime, timedelta
from graphlib import TopologicalSorter
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fs_mcp_connector.backend import Backend, BackendError
from fs_mcp_connector.catalog import Catalog, CatalogPermissionError, CatalogUnavailable, ValidationError
from fs_mcp_connector.portal import Principal


class BackendTests(unittest.TestCase):
    def test_original_reads_pool_completed_connections_and_discard_oversized_responses(self):
        peers = []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def do_GET(self):
                peers.append(self.client_address)
                self.send_response(200)
                self.send_header('Transfer-Encoding', 'chunked')
                self.end_headers()
                self.wfile.write(b'2\r\n{}\r\n0\r\n\r\n')

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            backend = Backend(Catalog(lambda *_: 200), 'https://fs.example')
            try:
                def local(_, timeout):
                    return HTTPConnection(*server.server_address, timeout=timeout)

                with patch.object(backend, '_connection', side_effect=local) as connect:
                    for _ in range(2):
                        self.assertEqual(backend._request('GET', '/', {}, None,
                            {'timeout_seconds': 5, 'response_bytes': 2}), (200, b'{}'))
                    self.assertEqual(peers[0], peers[1])
                    self.assertEqual(connect.call_count, 1)
                    with self.assertRaisesRegex(BackendError, 'upstream_response_too_large'):
                        backend._request('GET', '/', {}, None, {'timeout_seconds': 5, 'response_bytes': 1})
                    backend._request('GET', '/', {}, None, {'timeout_seconds': 5, 'response_bytes': 2})
                    self.assertEqual(connect.call_count, 2)
                    self.assertNotEqual(peers[2], peers[3])
            finally:
                backend.close()
                server.shutdown()
                thread.join()

    def test_connector_modules_have_no_circular_imports(self):
        package = Path(__file__).resolve().parents[1]
        modules = {path.stem for path in package.glob('*.py')}

        def sibling_imports(module):
            names = set()
            for node in ast.walk(ast.parse((package / (module + '.py')).read_text('utf-8'))):
                if isinstance(node, ast.Import):
                    targets = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    source = (package.name + '.' if node.level == 1 else '') + (node.module or '')
                    targets = [source.rstrip('.') + '.' + alias.name for alias in node.names]
                else:
                    continue
                for target in targets:
                    parts = target.split('.')
                    if parts[0] != package.name:
                        continue
                    if len(parts) >= 2 and parts[1] in modules:
                        names.add(parts[1])
                    elif len(parts) <= 2:
                        names.add('__init__')
            return names

        dependencies = {name: sibling_imports(name) for name in modules}
        TopologicalSorter(dependencies).prepare()

    def setUp(self):
        self.allowed = 200
        self.calls = []
        self.response = (206, b'{"status":"partial","complete":false,"next_cursor":"next"}')
        self.catalog = Catalog(lambda *args: self.allowed)
        def transport(*args):
            self.calls.append(args)
            return self.response
        self.backend = Backend(self.catalog, 'https://fs.example', transport=transport)
        self.principal = Principal('alice', 'MMOEXP_AUTH=fixture')
        today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
        self.query = {'site_id': '266', 'game_id': '1327', 'start': str(today-timedelta(days=1)),
                      'end_exclusive': str(today)}

    def test_partial_and_cursor_preserved(self):
        out = self.backend.query(self.principal, 'orders.live', self.query)
        self.assertEqual(out['status_code'], 206)
        self.assertFalse(out['data']['complete'])
        self.assertEqual(out['data']['next_cursor'], 'next')
        self.assertNotIn('MMOEXP_AUTH', json.dumps(out))
        self.assertEqual(self.calls[-1][-1]['timeout_seconds'], 20)

    def test_users_summary_continuation_uses_original_connectors_route(self):
        query_id = 'a' * 32
        pending = dict(status='pending', query_id=query_id, retryAfter=5)
        self.response = (202, json.dumps(pending).encode())
        result = self.backend.query(self.principal, 'users.summary', {'scope': 'project', 'scope_id': '456'})
        self.assertEqual((result['status_code'], result['data']), (202, pending))
        self.assertIn('action=connector_summary', self.calls[-1][1])
        self.response = (200, b'{"snapshot_id":"frozen"}')
        result = self.backend.query(self.principal, 'users.summary', {'query_id': query_id})
        self.assertEqual(result['data'], {'snapshot_id': 'frozen'})
        self.assertEqual(self.calls[-1][1], '/dashboard/users/data.json?action=connector_summary&query_id=' + query_id)

    def test_users_v4_connectors_accept_the_dashboard_series_and_cohort_population(self):
        for operation in ('users.summary', 'analytics.user_section'):
            with self.subTest(operation=operation):
                self.backend.query(self.principal, operation, {'game': 'series:FC', 'cohort_type': 'compare'})
                target = self.calls[-1][1]
                self.assertIn('game=series%3AFC', target)
                self.assertIn('cohort_type=compare', target)

    def test_fc_project_review_fixed_read_preserves_pending_and_admin_denial(self):
        operation = 'business.fc_project_review'
        args = {'profile': 'FC27', 'start': '2026-11-16', 'end': '2026-11-18'}
        self.response = (202, b'{"status":"pending","retryAfter":3,"internal":"excluded"}')
        result = self.backend.query(self.principal, operation, args)
        self.assertEqual((result['status_code'], result['data']), (202, {'status': 'pending', 'retryAfter': 3}))
        method, target, _, body, _ = self.calls[-1]
        self.assertEqual((method, body), ('GET', None))
        self.assertTrue(target.startswith('/dashboard/fs-home/range.json?'))
        self.assertIn('mode=fc-project-review', target)
        self.assertIn('profile=FC27', target)
        self.response = (403, b'{"error":"admin_required"}')
        with self.assertRaises(BackendError) as rejected:
            self.backend.query(self.principal, operation, args)
        self.assertEqual(rejected.exception.status_code, 403)
        for invalid in (dict(args, mode='summary'), dict(args, profile='MMOEXP'),
                        dict(args, start='2026-11-16 08:00'), dict(args, view='other')):
            with self.assertRaises(ValidationError):
                self.backend.query(self.principal, operation, invalid)

    def test_fc_project_review_same_order_read_keeps_aggregate_and_drops_unknown_fields(self):
        args = {'profile':'FC27','start':'2026-11-16','end':'2026-11-18','view':'same-order'}
        self.response = (200, b'{"status":"partial","totals":{"orders":723},"coverage":{"adminComplete":true},"internal":[]}')
        result = self.backend.query(self.principal,'business.fc_project_review',args)
        self.assertIn('view=same-order',self.calls[-1][1])
        self.assertEqual(result['data'], {'status':'partial','totals':{'orders':723},
                                          'coverage':{'adminComplete':True}})

    def test_full_fc_review_preserves_same_order_aggregate(self):
        args = {'profile':'FC27','start':'2026-11-16','end':'2026-11-18'}
        self.response = (200, b'{"packets":[{"sameOrder":{"status":"partial","totals":{"orders":2},"coverage":{"adminComplete":true}}}]}')
        result=self.backend.query(self.principal,'business.fc_project_review',args)
        self.assertEqual(result['data']['packets'][0]['sameOrder']['totals']['orders'],2)
        self.assertTrue(result['data']['packets'][0]['sameOrder']['coverage']['adminComplete'])

    def test_customer_email_is_post_body_only(self):
        self.backend.query(self.principal, 'orders.customer', dict(self.query, customer_email='fixture@example.test'))
        method, target, headers, body, limits = self.calls[0]
        self.assertEqual(method, 'POST')
        self.assertNotIn('?', target)
        self.assertNotIn('fixture@example.test', target)
        self.assertEqual(json.loads(body)['customer_email'], 'fixture@example.test')
        self.assertEqual(headers['Origin'], 'https://fs.example')
        self.assertEqual(limits['response_bytes'], 262144)

    def test_unknown_fields_operations_and_date_boundary(self):
        for operation, arguments in [('https://attacker.example', {}),
            ('orders.live', dict(self.query, owner='admin')),
            ('orders.live', dict(self.query, customer_email='fixture@example.test')),
            ('orders.live', dict(self.query, start='2000-01-01'))]:
            with self.subTest(operation=operation, arguments=arguments), self.assertRaises(ValidationError):
                self.backend.query(self.principal, operation, arguments)
        self.assertEqual(self.calls, [])

    def test_get_search_cannot_put_customer_email_in_url(self):
        with self.assertRaises(ValidationError):
            self.backend.query(self.principal, 'orders.live', dict(self.query, cursor='fixture@example.test'))
        self.assertEqual(self.calls, [])

    def test_authorized_customer_identifiers_are_returned_to_model(self):
        row = self.catalog.operation('users.detail')
        args = {name: 'fixture-customer' for name in row['input_schema'].get('required', [])}
        self.response = (200, b'{"email":"fixture@example.test","customer_id":"fixture-customer","orders":[]}')
        result = self.backend.query(self.principal, 'users.detail', args)
        self.assertIn('fixture@example.test', json.dumps(result))
        self.assertEqual(result['data']['customer_id'], 'fixture-customer')

    def test_generic_nested_text_removes_credentials_and_keeps_query_identifiers(self):
        self.response = (200, json.dumps({'rows': [{'email': 'fixture@example.test',
            'uid': 42, 'order_no': 'ORDER-123',
            'note': 'Authorization: Bearer SYNTHETIC_TOKEN', 'details': ['csrf=synthetic-csrf']}]}).encode())
        result = self.backend.query(self.principal, 'business.catalog', {})['data']['rows'][0]
        self.assertEqual((result['email'], result['uid'], result['order_no']),
                         ('fixture@example.test', 42, 'ORDER-123'))
        self.assertNotIn('SYNTHETIC_TOKEN', json.dumps(result))
        self.assertNotIn('synthetic-csrf', json.dumps(result))

    def test_authorized_tracking_identifiers_are_returned_to_model(self):
        self.response = (200, b'{"items":[{"email":"fixture@example.test","tracking_id":"fixture"}]}')
        result = self.backend.query(self.principal, 'customer_tracking.tracked', {})
        self.assertEqual(result['data']['items'], [{'email': 'fixture@example.test', 'tracking_id': 'fixture'}])

    def test_fixed_response_projection_excludes_unapproved_fields(self):
        self.catalog.operations['orders.live']['response_fields'] = ['rows', 'complete', 'next_cursor']
        self.response = (200, b'{"rows":[],"complete":false,"next_cursor":"next","config":{"token":"secret"}}')
        result = self.backend.query(self.principal, 'orders.live', self.query)
        self.assertEqual(result['data'], {'rows': [], 'complete': False, 'next_cursor': 'next'})
        self.response = (200, b'[]')
        with self.assertRaises(BackendError):
            self.backend.query(self.principal, 'orders.live', self.query)

    def test_published_knowledge_dispatch_never_becomes_arbitrary_http(self):
        with self.assertRaises(BackendError) as raised:
            self.backend.query(self.principal, 'knowledge.index', {})
        self.assertEqual(raised.exception.code, 'published_knowledge_not_configured')
        class Knowledge:
            def index(self, principal, **args):
                return {'subject': principal.subject, 'history': args.get('history', False)}
        self.backend.knowledge = Knowledge()
        result = self.backend.query(self.principal, 'knowledge.index', {'history': True})
        self.assertEqual(result['data'], {'subject': 'alice', 'history': True})
        for args in ({'history': 1}, {'path': '/etc/private'}, {'owner': 'administrator'}):
            with self.assertRaises(ValidationError):
                self.backend.query(self.principal, 'knowledge.index', args)
        self.assertEqual(self.calls, [])

    def test_order_identifiers_preserved_without_losing_pagination(self):
        self.response = (206, json.dumps({'rows': [{'order_id': 'fixture-order',
            'customer_email': 'fixture@example.test', 'amount': 12}],
            'query': {'customer_email': 'fixture@example.test'},
            'complete': False, 'next_cursor': 'next'}).encode())
        for operation, args in [('orders.live', self.query), ('orders.customer',
                dict(self.query, customer_email='fixture@example.test'))]:
            with self.subTest(operation=operation):
                result = self.backend.query(self.principal, operation, args)
                self.assertIn('fixture@example.test', json.dumps(result))
                self.assertEqual(result['data']['rows'], [{'order_id': 'fixture-order', 'customer_email': 'fixture@example.test', 'amount': 12}])
                self.assertFalse(result['data']['complete'])
                self.assertEqual(result['data']['next_cursor'], 'next')

    def test_error_reason_and_backoff_preserved_without_raw_body(self):
        self.response = (429, b'{"error":"source_busy","retryAfter":5,"debug":"SECRET"}')
        with self.assertRaises(BackendError) as raised:
            self.backend.query(self.principal, 'orders.live', self.query)
        self.assertEqual((raised.exception.code, raised.exception.retry_after), ('source_busy', 5))
        self.assertNotIn('SECRET', str(raised.exception))

    def test_denied_and_unavailable_not_empty_data(self):
        self.allowed = 403
        with self.assertRaises(CatalogPermissionError):
            self.backend.query(self.principal, 'orders.live', self.query)
        self.allowed = 503
        with self.assertRaises(CatalogUnavailable):
            self.catalog.list(self.principal)
        self.assertEqual(self.calls, [])

    def test_module_discovery_uses_only_requested_module_grants(self):
        knowledge_gate = self.catalog.operation('knowledge.index')['permission_path']
        self.catalog.authorize = lambda principal, path, method: 503 if path == knowledge_gate else 200

        result = self.catalog.list(self.principal, module='unified-business')
        self.assertIn('business.catalog', {row['name'] for row in result['operations']})
        self.assertEqual({row['module'] for row in result['operations']}, {'unified-business'})
        for module in (None, 'knowledge'):
            with self.subTest(module=module), self.assertRaises(CatalogUnavailable):
                self.catalog.list(self.principal, module=module)

    def test_sensitive_structured_fields_and_invalid_json_rejected(self):
        for raw, code in (
            (b'{"csrf":"private"}', 'credential_material_in_response'),
            (b'{"rows":[{"access_token":"private"}]}', 'credential_material_in_response'),
            (b'{"rows":[{"Access-Token":null}]}', 'credential_material_in_response'),
            (b'{"email":"fixture@example.test","password_hash":"private"}', 'credential_material_in_response'),
            (b'<html>login</html>', 'invalid_upstream_json'),
        ):
            self.response = (200, raw)
            with self.subTest(raw=raw), self.assertRaises(BackendError) as raised:
                self.backend.query(self.principal, 'orders.live', self.query)
            self.assertEqual((raised.exception.code, raised.exception.status_code), (code, 502))

    def test_rechecks_permission_after_read(self):
        def revoke_during_read(*args):
            self.allowed = 403
            return self.response
        self.backend.transport = revoke_during_read
        with self.assertRaises(CatalogPermissionError):
            self.backend.query(self.principal, 'orders.live', self.query)

    def test_catalog_does_not_hide_authorized_unmapped_modules(self):
        self.catalog.document['coverage'].append({'module': 'unmapped_fixture',
            'status': 'not_yet_mapped', 'operations': 0, 'permission_path': '/fixture/'})
        catalog = self.catalog.list(self.principal)
        self.assertTrue(any(x['module'] == 'unmapped_fixture' and x['status'] == 'not_yet_mapped'
                            for x in catalog['coverage']))
        self.assertNotIn('tasks.session', [x['name'] for x in catalog['operations']])

    def test_fixed_paths_schemas_and_provenance_are_reviewable(self):
        root = Path(__file__).resolve().parents[2]
        for row in self.catalog.operations.values():
            with self.subTest(operation=row['name']):
                self.assertTrue(row['path'].startswith('/'))
                self.assertNotIn('/api/api/', row['path'])
                self.assertFalse(set(row.get('fixed', {})) & set(row['input_schema']['properties']))
                self.assertEqual(row['input_schema']['additionalProperties'], False)
                for source in row['provenance']['source'].split('; '):
                    self.assertTrue((root/source).is_file(), source)

    def test_fixed_origin_requires_validated_https(self):
        for url in ('http://fs.example', 'https://fs.example/path', 'https://user:pass@fs.example'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                Backend(self.catalog, url)
