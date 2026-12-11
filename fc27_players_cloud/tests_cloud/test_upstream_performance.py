"""Offline Players request, browser state and Admin transport contracts."""
import io
import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, patch

from player_web import main
from player_web.repository import Repository
from tests_cloud.test_feature_parity import configuration
from 球员维护工具.admin_client import AdminAuthError, AdminClient, AdminContractError


class PlayersPerformance(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = configuration(Path(folder.name))
        Repository(self.config.data_root / 'db/control.sqlite3').initialize()
        self.app = main.App(self.config)
        self.addCleanup(self.app._pool.shutdown)
        self.gate = {'HTTP_X_FC27_USER': 'operator', 'HTTP_X_FC27_ROLE': 'admin'}

    def call(self, path, headers=None, method='GET'):
        env = {'PATH_INFO': path, 'REQUEST_METHOD': method, 'REMOTE_ADDR': '127.0.0.1',
               'wsgi.input': io.BytesIO(b'{}'), 'CONTENT_LENGTH': '2', **(headers or self.gate)}
        result = {}

        def start(status, headers):
            result.update(status=status, headers=dict(headers))

        result['body'] = json.loads(b''.join(self.app(env, start)))
        return result

    def test_candidates_cache_expiry_refresh_and_write_completion(self):
        boot = self.call('/api/bootstrap')
        headers = {**self.gate, 'HTTP_COOKIE': boot['headers']['Set-Cookie'].split(';')[0],
                   'HTTP_ORIGIN': self.config.public_origin, 'HTTP_X_CSRF_TOKEN': boot['body']['csrf']}
        key = 'operator:' + self.app._browser_sid(headers)
        client = Mock()
        self.app._sessions[key] = (client, time.time(), time.time())
        with patch.object(self.app.repository, 'candidates', return_value=[{'futbin_id': 77}]), \
             patch.object(main, 'AdminAdapter') as adapter, \
             patch.object(main, 'build_existing_model_map', return_value={'77': 123}) as build, \
             patch.object(main, 'refresh_models', return_value={}) as refresh, \
             patch.object(main, 'execute_confirmed_plan') as execute, \
             patch.object(main.time, 'monotonic', return_value=100) as clock:
            for instant in (100, 159):
                clock.return_value = instant
                self.assertEqual(self.call('/api/candidates', headers)['body']['items'][0]['model_id'], 123)
            adapter.return_value.list_all_models.assert_called_once()
            build.assert_called_once()
            clock.return_value = 160
            self.call('/api/candidates', headers)
            self.assertEqual(build.call_count, 2)
            self.assertEqual(self.call('/api/models/refresh', headers, 'POST')['status'], '200 OK')
            refresh.assert_called_once()
            self.call('/api/candidates', headers)
            self.assertEqual(build.call_count, 3)
            self.app._run_job(client, 'fake-job', {'kind': 'new_cards', 'owner': 'operator'}, Event())
            execute.assert_called_once()
            self.call('/api/candidates', headers)
            self.assertEqual(build.call_count, 4)

    def test_idle_exit_respects_live_previews_and_queued_executions(self):
        app = self.app
        app.last_activity = time.monotonic() - 120
        self.assertTrue(app.can_idle_exit(60))
        plan = app.repository.save_plan('operator', {'scope_ids': [1]})
        self.assertFalse(app.can_idle_exit(60))
        execution, _ = app.repository.confirm(plan['plan_id'], 'operator', plan['plan_digest'],
                                              write_enabled=True)
        self.assertFalse(app.can_idle_exit(60))
        app.repository.set_execution(execution, 'completed', 'fixture')
        self.assertTrue(app.can_idle_exit(60))

    def test_release_manifest_tracks_runtime_direct_import_and_image_ui(self):
        root = Path(__file__).resolve().parents[1]
        manifest = json.loads((root / 'source_manifest.json').read_bytes())
        self.assertEqual(manifest['version'], (root / 'VERSION').read_text().strip())
        self.assertIn('player_web/direct_model_import.py', manifest['files'])
        self.assertIn('player_web/direct_model_payload.py', manifest['files'])
        self.assertIn('player_web/static/images.js', manifest['files'])
        self.assertIn('player_web/card_images.py', manifest['files'])
        self.assertIn('player_web/futgg_cards.py', manifest['files'])
        for name, digest in manifest['files'].items():
            with self.subTest(name=name):
                self.assertEqual(hashlib.sha256((root / name).read_bytes()).hexdigest(), digest)

    def test_state_caps_expiry_and_server_timeout(self):
        app = self.app
        now = time.time()
        state = ((app._csrf, ('csrf', now - main.SESSION_LIFETIME - 1)),
                 (app._sessions, (Mock(), now - 1, now - main.SESSION_IDLE_TIMEOUT - 1)),
                 (app._preauth, ('challenge', Mock(), b'', 'image/png', now - 1)),
                 (app._last_challenge, now - main.CHALLENGE_INTERVAL - 1))
        with patch.object(main, 'STATE_MAX_ENTRIES', 2):
            for index, (mapping, value) in enumerate(state):
                for key in ('old', 'expired1', 'expired2'):
                    app._put_state(mapping, f'{index}-{key}', value)
                self.assertEqual(list(mapping), [f'{index}-expired1', f'{index}-expired2'])
        app._next_state_sweep = 0
        app._csrf['active'] = ('csrf', now)
        app._sweep_state()
        self.assertEqual(list(app._csrf), ['active'])
        self.assertFalse(app._sessions or app._preauth or app._last_challenge)
        self.assertGreater(app._next_state_sweep, time.monotonic() + 290)
        self.assertEqual(main.ThreadingServer.request_queue_size, 128)
        self.assertEqual(main.QuietHandler.timeout, 45)


class AdminTransport(unittest.TestCase):
    def test_connection_reuse_redirect_and_path_whitelist(self):
        requests = []

        class Fixture(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def do_GET(self):
                requests.append((self.client_address, self.path))
                body = b'{"code":1,"data":{}}'
                if len(requests) > 2:
                    self.send_response(302)
                    self.send_header('Location', '/unapproved')
                    body = b''
                else:
                    self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = AdminClient(f'http://127.0.0.1:{server.server_port}', get_retries=0)
                client._token = 'fixture'
                client.verify_identity()
                client.verify_identity()
                with self.assertRaisesRegex(AdminAuthError, 'HTTP 302'):
                    client.verify_identity()
                with self.assertRaises(AdminContractError):
                    client._request_bytes('GET', '/unapproved')
            finally:
                server.shutdown()
                thread.join(2)
        self.assertEqual(len(requests), 3)
        self.assertEqual(len(set(requests)), 1)
