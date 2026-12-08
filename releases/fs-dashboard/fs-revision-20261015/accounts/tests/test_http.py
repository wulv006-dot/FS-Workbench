"""Real loopback HTTP requests against the isolated production dispatcher."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
from io import BytesIO
import json
import socket
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import test_accounts as fixtures
import runtime
OLD, NEW = fixtures.OLD, fixtures.NEW


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AccountsTests(methodName='runTest')
        self.fixture.setUp()
        app = self.fixture.app
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def handle_request(self):
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 4096 or self.headers.get('Transfer-Encoding'):
                    self.send_error(400); return
                cookies = dict(part.strip().split('=', 1) for part in self.headers.get('Cookie', '').split(';') if '=' in part)
                code, result, headers = app.dispatch(self.command, self.path, headers=dict(self.headers), cookies=cookies, body=self.rfile.read(length))
                data = json.dumps(result).encode()
                self.send_response(code)
                for key, values in headers.items():
                    for value in values if isinstance(values, list) else [values]:
                        self.send_header(key, value)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers(); self.wfile.write(data)
            do_GET = handle_request
            do_POST = handle_request
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        self.cookie = 'SYNTHETIC_AUTH=' + self.fixture.token
        self.conn.request('GET', '/api/bootstrap', headers={'Cookie': self.cookie})
        response = self.conn.getresponse(); bootstrap = json.loads(response.read())
        self.cookie += '; ' + response.getheader('Set-Cookie').split(';', 1)[0]
        self.csrf = bootstrap['csrf']

    def tearDown(self):
        self.conn.close(); self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.fixture.tearDown()

    def request(self, method, path, body=None, **changes):
        headers = {'Cookie': self.cookie, 'Origin': 'https://synthetic.invalid', 'Content-Type': 'application/json', 'X-CSRF-Token': self.csrf}
        headers.update(changes)
        self.conn.request(method, path, body, headers)
        response = self.conn.getresponse()
        return response.status, json.loads(response.read())

    def test_real_http_inventory_password_write_and_readback(self):
        self.assertEqual(7, len(self.request('GET', '/api/accounts')[1]['items']))
        form = self.fixture.form('native:mmoexp', new_password=NEW, confirm_password=NEW)
        code, result = self.request('POST', '/api/account-password', json.dumps(form))
        self.assertEqual(200, code); self.assertTrue(result['sessions_revoked'])
        self.assertTrue(self.fixture.store.accounts.authenticate('mmoexp', NEW))
        self.assertFalse(self.fixture.store.accounts.authenticate('mmoexp', OLD))
        self.assertEqual(1, len(self.request('GET', '/api/account-audit')[1]['items']))

    def test_real_http_csrf_origin_and_duplicate_json_rejected(self):
        form = json.dumps(self.fixture.form('native:mmoexp', new_password=NEW, confirm_password=NEW))
        self.assertEqual(403, self.request('POST', '/api/account-password', form, **{'X-CSRF-Token': 'wrong'})[0])
        self.assertEqual(403, self.request('POST', '/api/account-password', form, Origin='https://other.invalid')[0])
        duplicate = form[:-1] + ',"reason":"duplicate"}'
        self.assertEqual(400, self.request('POST', '/api/account-password', duplicate)[0])
        self.assertEqual([], self.fixture.store.accounts.audit(0))

    def test_real_http_stale_cas_is_conflict_and_one_audit_event(self):
        form = json.dumps(self.fixture.form('native:mmoexp', new_password=NEW, confirm_password=NEW))
        self.assertEqual(200, self.request('POST', '/api/account-password', form)[0])
        self.assertEqual(409, self.request('POST', '/api/account-password', form)[0])
        self.assertEqual(1, len(self.request('GET', '/api/account-audit')[1]['items']))


class PortalBridgeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.AccountsTests(methodName='runTest')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        revision = fixtures.HERE.parent
        root = revision.parents[2]
        locate = importlib.util.spec_from_file_location

        def load(name, path):
            spec = locate(name, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        with patch.object(importlib.util, 'spec_from_file_location', side_effect=lambda name, _: locate(
                name, root / 'opt/fs-access-policy/access_policy.py')):
            native = load('test_native_auth_portal', root / 'opt/auth-portal/auth_portal.py')
        native.CFG.update(self.fixture.portal.CFG)
        native.GROUPS = self.fixture.portal.GROUPS
        native._fs_policy = fixtures.policy
        bridge_module = load('test_live_portal_bridge', revision /
                             'account-release/candidate/account-runtime/portal_bridge.py')
        self.store, self.adapter, _ = bridge_module.install(native, 'https://synthetic.invalid', isolated=True)
        self.native, self.bridge = native, native._registration_bridge
        self.checks = [dict(method=method, uri='/dashboard/', group=group) for method, group in (
            ('GET', 'dashboard'), ('HEAD', 'dashboard'), ('GET', 'deploy'), ('POST', 'dashboard'))]

    def batch(self, cookie, **proxy_headers):
        data = json.dumps(self.checks).encode()
        headers = http.client.HTTPMessage()
        for key, value in {'Cookie': cookie, 'Content-Length': str(len(data)), **proxy_headers}.items():
            headers[key] = value
        handler = SimpleNamespace(path='/verify-batch', command='POST', headers=headers, rfile=BytesIO(data),
            _send=lambda code, body, ctype, headers: (code, body))
        result = self.bridge.verify_batch(handler)
        self.assertTrue(handler.close_connection)
        return result

    def test_batch_preserves_live_decisions_and_parses_cookie_once(self):
        subject = self.fixture.register()
        uid = subject.removeprefix('reg:')
        token, _ = self.store.login('newreader', OLD)
        expired, _ = self.store.new_session(uid=uid)
        with self.store.transaction() as db:
            db.execute('UPDATE sessions SET expires=0 WHERE token_hash=?', (runtime.core.digest(expired),))
        cases = [(runtime.core.COOKIE + '=' + token, [200, 200, 403, 403]),
                 (runtime.core.COOKIE + '=' + expired, [401]*4), ('invalid=1', [401]*4),
                 ('SYNTHETIC_AUTH=' + self.fixture.token, [200]*4)]
        for cookie, statuses in cases:
            self.assert_batch_parity(cookie, statuses)
        self.fixture.grants(subject, enabled=False)
        # A disabled ledger row with an existing session reaches the explicit 403 branch.
        disabled, _ = self.store.new_session(uid=uid)
        self.assert_batch_parity(runtime.core.COOKIE + '=' + disabled, [403]*4)

    def test_registered_login_emits_one_candidate_redirect(self):
        self.fixture.register()
        redirects = []
        handler = SimpleNamespace(_redirect=lambda *args: redirects.append(args))
        self.assertIsNone(self.bridge.try_reg_login(handler, 'newreader', 'wrong-password', '/dashboard/'))
        self.assertFalse(redirects)
        self.assertTrue(self.bridge.try_reg_login(handler, 'newreader', OLD, '/dashboard/'))
        self.assertEqual(len(redirects), 1)
        location, headers = redirects[0]
        self.assertEqual(location, '/dashboard/')
        name, cookie = headers[0]
        self.assertEqual(name, 'Set-Cookie')
        parsed = self.native.parse_cookies(cookie.split(';', 1)[0])
        self.assertEqual(self.adapter.verify(parsed, 'GET', '/dashboard/', 'dashboard')[0], 200)

    def assert_batch_parity(self, cookie, expected):
        cookies = self.native.parse_cookies(cookie)
        with patch.object(self.bridge.portal, 'parse_cookies', wraps=self.native.parse_cookies) as parse:
            code, raw = self.batch(cookie)
            parse.assert_called_once_with(cookie)
        self.assertEqual(code, 200)
        results = json.loads(raw)
        self.assertEqual([item['status'] for item in results], expected)
        for check, item in zip(self.checks, results):
            self.assertEqual((item['status'], item['headers']), self.adapter.verify(cookies, **check))

    def test_tcp_listener_rejects_batch_even_from_loopback_and_sets_connection_timeout(self):
        with self.native.PortalServer(('127.0.0.1', 0), self.native.Handler) as server:
            self.assertEqual(server.request_queue_size, 128)
            with socket.create_connection(server.server_address):
                conn, _ = server.get_request()
                with conn:
                    self.assertEqual(conn.gettimeout(), 45)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            conn = http.client.HTTPConnection(*server.server_address, timeout=5)
            try:
                conn.request('POST', '/verify-batch', body='[]', headers={'X-Forwarded-For': '192.0.2.1'})
                response = conn.getresponse()
                self.assertEqual(response.status, 404)
                self.assertEqual(response.getheader('Connection'), 'close')
                response.read()
            finally:
                conn.close()
                server.shutdown()
                thread.join()
        with patch.object(self.adapter, 'verify', side_effect=AssertionError('proxy reached adapter')) as verify:
            for header in ('Forwarded', 'X-Forwarded-For', 'X-Real-IP', 'X-Original-URI'):
                self.assertEqual(404, self.batch('', **{header: ''})[0])
            verify.assert_not_called()

    @unittest.skipUnless(hasattr(socket, 'AF_UNIX'), 'Unix socket requires POSIX')
    def test_batch_listener_accepts_only_private_unix_socket(self):
        path = self.fixture.root / 'verify-batch.sock'

        class UnixConnection(http.client.HTTPConnection):
            def connect(self):
                self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                self.sock.settimeout(self.timeout)
                self.sock.connect(str(path))

        with self.bridge.batch_listener(self.native.Handler, path):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            conn = UnixConnection('localhost', timeout=5)
            try:
                conn.request('POST', '/verify-batch', body=json.dumps(self.checks),
                             headers={'Cookie': 'SYNTHETIC_AUTH=' + self.fixture.token})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual([row['status'] for row in json.loads(response.read())], [200]*4)
            finally:
                conn.close()
        self.assertFalse(path.exists())

    def test_portal_file_caches_refresh_on_mtime(self):
        htpasswd = str(self.fixture.file)
        with patch.object(self.native.os, 'stat', wraps=self.native.os.stat) as stat, \
                patch.object(self.native.time, 'monotonic', return_value=10) as clock:
            matches = self.native.load_htpasswd(htpasswd)
            self.assertIs(self.native.load_htpasswd(htpasswd), matches)
            self.assertEqual(stat.call_count, 1)
            self.fixture.file.write_text('synthetic:fixture\n', encoding='utf-8')
            clock.return_value += 1
            self.assertEqual(self.native.load_htpasswd(htpasswd), {'synthetic': 'fixture'})
        template = self.fixture.root / 'template.html'
        template.write_text('first', encoding='utf-8')
        with patch.object(self.native, 'open', wraps=open, create=True) as read:
            self.assertEqual(self.native._load_tpl(template), 'first')
            self.assertEqual(self.native._load_tpl(template), 'first')
            self.assertEqual(read.call_count, 1)
            template.write_text('second', encoding='utf-8')
            self.assertEqual(self.native._load_tpl(template), 'second')


if __name__ == '__main__':
    unittest.main()
