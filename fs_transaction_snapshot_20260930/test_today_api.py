from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch
import json
import os
import tempfile
import unittest

import today_api


class TodayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        root = patch.object(today_api, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)
        today_api.load_snapshot.cache_clear()
        self.addCleanup(today_api.load_snapshot.cache_clear)
        self.attempt = self.root / 'attempt.json'
        self.attempt.write_text('{"status":"success"}')

    def publish(self, snapshot_id, amount):
        relative = Path('snapshots') / snapshot_id / 'snapshot.json'
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {'snapshotId': snapshot_id, 'generatedAt': datetime.now(timezone.utc).isoformat(),
                   'date': '2026-10-01', 'timezone': 'Asia/Shanghai', 'currency': 'USD',
                   'profiles': {'MMOEXP': {'period': {'start': '2026-10-01'}, 'primary': {'site': '全部'},
                                           'supplement': {}, 'metrics': {'revenueUsd': {'value': amount}}}}}
        raw = json.dumps(payload).encode()
        if path.exists():
            previous = path.stat()
            replacement = path.with_suffix('.tmp')
            replacement.write_bytes(raw)
            os.utime(replacement, ns=(previous.st_atime_ns, previous.st_mtime_ns))
            replacement.replace(path)
        else:
            path.write_bytes(raw)
        manifest = self.root / 'current.json'
        manifest.write_text(json.dumps({'path': relative.as_posix(), 'snapshotId': snapshot_id,
                                        'sha256': sha256(raw).hexdigest()}))
        return path

    def test_snapshot_parses_and_hashes_once_and_returns_a_fresh_response(self):
        self.publish('first', 15.25)
        with patch.object(today_api.hashlib, 'sha256', wraps=sha256) as digest, \
             patch.object(today_api.json, 'loads', wraps=json.loads) as parse:
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: today_api.today(), range(8)))
            self.assertTrue(all(result['metrics'] == {'revenueUsd': 15.25} for result in results))
            self.assertEqual(digest.call_count, 1)
            self.assertEqual(sum(isinstance(call.args[0], bytes) for call in parse.call_args_list), 1)
            results[0]['source']['site'] = 'corrupt'
            self.assertEqual(today_api.today()['source']['site'], '全部')
            self.attempt.write_text('{"status":"failure"}')
            self.assertTrue(today_api.today()['stale'])
            self.assertEqual(digest.call_count, 1)

    def test_invalidation_tracks_atomic_replacement_pointer_and_hash(self):
        path = self.publish('first', 15.25)
        self.assertEqual(today_api.today()['metrics']['revenueUsd'], 15.25)
        old = path.stat()
        self.publish('first', 16.25)
        self.assertEqual((old.st_size, old.st_mtime_ns), (path.stat().st_size, path.stat().st_mtime_ns))
        self.assertEqual(today_api.today()['metrics']['revenueUsd'], 16.25)
        self.publish('second', 17.25)
        self.assertEqual(today_api.today()['snapshotId'], 'second')
        manifest = self.root / 'current.json'
        value = json.loads(manifest.read_text())
        manifest.write_text(json.dumps(dict(value, sha256='0' * 64)))
        self.assertEqual(today_api.today()['status'], 'unavailable')
        manifest.write_text(json.dumps(value))
        self.assertEqual(today_api.today()['metrics']['revenueUsd'], 17.25)

    def test_http11_keepalive_response_length_head_and_connection_close(self):
        timeouts = []

        class Handler(today_api.Handler):
            def setup(self):
                super().setup()
                timeouts.append(self.connection.gettimeout())

        self.publish('first', 15.25)
        with today_api.TodayHTTPServer(('127.0.0.1', 0), Handler) as server:
            self.assertEqual(server.request_queue_size, 128)
            self.assertTrue(server.daemon_threads)
            thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
            thread.start()
            try:
                with closing(HTTPConnection(*server.server_address, timeout=2)) as client:
                    client.request('GET', '/today')
                    response = client.getresponse()
                    self.assertEqual((response.version, response.status, response.will_close), (11, 200, False))
                    length = len(response.read())
                    self.assertEqual(length, int(response.getheader('Content-Length')))
                    client.request('HEAD', '/today')
                    response = client.getresponse()
                    self.assertEqual((int(response.getheader('Content-Length')), response.read()), (length, b''))
                    self.assertEqual(timeouts, [45])

                    client.request('POST', '/today', body=b'unused')
                    response = client.getresponse()
                    self.assertEqual((response.status, response.getheader('Connection')), (405, 'close'))
                    self.assertEqual(len(response.read()), int(response.getheader('Content-Length')))

                    client.request('GET', '/health', body=b'unused')
                    response = client.getresponse()
                    self.assertEqual(response.getheader('Connection'), 'close')
                    self.assertTrue(json.loads(response.read())['ok'])
            finally:
                server.shutdown()
                thread.join()
