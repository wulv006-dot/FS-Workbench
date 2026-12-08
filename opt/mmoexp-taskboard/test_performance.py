import gzip
import json
import tempfile
import threading
from unittest.mock import Mock
import unittest
from contextlib import closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import LifoQueue
from unittest.mock import patch

import green_plan
import taskboard_server as board


class BoardPerformance(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        cfg = patch.dict(board.CFG, data_dir=self.root, db=self.root / 'board.db', max_events=5)
        cfg.start()
        self.addCleanup(cfg.stop)
        with closing(board.db_connect()) as conn, conn:
            conn.executescript(board.SCHEMA)
            for i in range(3):
                conn.execute("INSERT INTO tasks(project,dept,horizon,title,created_at,updated_at) VALUES(?,?,?,?,?,?)",
                             ('FC27', 'test', 'short', str(i), '2026-01-01', '2026-01-01'))
                conn.execute("INSERT INTO checks(task_id,idx,text) VALUES(?,0,?)", (i + 1, 'fixture'))

    def test_checks_batched_and_details_preserved(self):
        with closing(board.db_connect()) as conn:
            queries = []
            conn.set_trace_callback(queries.append)
            payload = board.board_json(conn, board.Ctx('fixture', 'admin'))
            check_queries = [sql for sql in queries if 'FROM checks' in sql]
            self.assertEqual(check_queries, ['SELECT * FROM checks ORDER BY task_id, idx'])
            self.assertEqual([t['checks'][0]['text'] for t in payload['tasks']], ['fixture'] * 3)
            detail = board.task_json(conn, board.load_task(conn, 1), board.Ctx('fixture', 'admin'))
            self.assertEqual(detail['checks'], payload['tasks'][0]['checks'])

    def test_events_trim_in_batches_per_task(self):
        ctx = board.Ctx('fixture', 'admin')
        with closing(board.db_connect()) as conn, conn:
            for _ in range(25):
                board.record(conn, ctx, 1, 'fixture')
                board.record(conn, ctx, 2, 'fixture')
            for task_id in (1, 2):
                count = conn.execute('SELECT COUNT(*) FROM task_events WHERE task_id=?', (task_id,)).fetchone()[0]
                self.assertEqual(count, 5)

    def test_board_revalidates_after_auth_and_after_mutations(self):
        calls = []

        class Verify(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            log_message = Mock()

            def do_GET(self):
                cookie = self.headers.get('Cookie')
                calls.append((self.path, self.client_address[1], cookie,
                              self.headers.get('X-Original-URI'), self.headers.get('X-Original-Method')))
                self.send_response(200 if cookie == 'session=fixture' else 401)
                self.send_header('X-Auth-User', 'fixture')
                self.send_header('X-Auth-Role', 'admin')
                self.send_header('Content-Length', '0')
                self.end_headers()

        portal = ThreadingHTTPServer(('127.0.0.1', 0), Verify)
        server = board.TaskboardServer(('127.0.0.1', 0), board.Handler)
        for service in (portal, server):
            thread = threading.Thread(target=service.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(service.server_close)
            self.addCleanup(thread.join, 3)
            self.addCleanup(service.shutdown)
        pool = LifoQueue(8)
        self.addCleanup(lambda: pool.get_nowait().close() if not pool.empty() else None)
        redirect = lambda host, port, timeout: HTTPConnection(host, portal.server_port, timeout=timeout)
        with patch.object(board.http.client, 'HTTPConnection', redirect), patch.object(
            board, '_VERIFY_POOL', pool
        ), patch.object(board, '_registration_member', return_value=('admin', True), create=True), closing(
            HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        ) as client:
            def get(path='/api/board', **headers):
                client.request('GET', path, headers={'Cookie': 'session=fixture', **headers})
                response = client.getresponse()
                return response, response.read()

            response, data = get(**{'Accept-Encoding': 'gzip'})
            etag = response.getheader('ETag')
            self.assertEqual(response.status, 200)
            self.assertEqual(response.getheader('Cache-Control'), 'private, no-cache')
            self.assertEqual(len(data), int(response.getheader('Content-Length')))
            self.assertFalse(json.loads(gzip.decompress(data))['tasks'][0]['checks'][0]['done'])
            response, data = get(**{'If-None-Match': etag})
            self.assertEqual((response.status, data), (304, b''))
            response, _ = get(Cookie='', **{'If-None-Match': etag})
            self.assertEqual(response.status, 401)
            board.op_check(board.Ctx('fixture', 'admin'), 1, 0, True)
            response, data = get(**{'If-None-Match': etag})
            self.assertEqual(response.status, 200)
            self.assertNotEqual(response.getheader('ETag'), etag)
            self.assertTrue(json.loads(data)['tasks'][0]['checks'][0]['done'])

            for path, cache in (('/app.js', 'private, no-cache'), ('/', 'no-store')):
                response, data = get(path, **{'Accept-Encoding': 'gzip'})
                self.assertEqual(response.getheader('Cache-Control'), cache)
                self.assertTrue(gzip.decompress(data))
                response, data = get(path, **{'If-None-Match': response.getheader('ETag')})
                self.assertEqual((response.status, data), (304, b''))

        self.assertEqual(len(calls), 8)
        self.assertEqual(len({call[1] for call in calls}), 1)
        self.assertEqual(calls[2][0:1] + calls[2][2:], ('/verify', '', '/dashboard/tasks/api/board', 'GET'))

    def test_green_plan_caches_invalidate_on_replacement_and_ttl(self):
        seed = self.root / 'seed.json'
        source = self.root / 'probe.json'
        specs = (('weekly', 'fixture', str(source), None, None),)
        seed.write_text('{"title":"first","tasks":[]}')
        source.write_text('{"generationInvocation":"first"}')
        with patch.multiple(green_plan, SEED=seed, _PROBE_SPECS=specs, _ATTEMPT=self.root / 'absent',
                            _SEED_CACHE=None, _PROBE_CACHE=None), patch.object(green_plan.time, 'monotonic', return_value=10) as clock:
            first = green_plan.read_seed()
            info = green_plan.probes()
            self.assertIn('first', info[0]['detail'])
            info[0]['detail'] = 'modified'
            with patch.object(Path, 'read_text', side_effect=AssertionError('cache miss')):
                self.assertIs(green_plan.read_seed(), first)
                self.assertIn('first', green_plan.probes()[0]['detail'])
            seed.write_text('{"title":"second","tasks":[]}')
            source.write_text('{"generationInvocation":"second"}')
            self.assertEqual(green_plan.read_seed()['title'], 'second')
            self.assertIn('second', green_plan.probes()[0]['detail'])
            clock.return_value = 40
            with patch.object(green_plan, '_read_probes', wraps=green_plan._read_probes) as read:
                green_plan.probes()
                read.assert_called_once()
