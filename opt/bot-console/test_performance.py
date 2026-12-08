import gzip
import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from test_fc_console import console
from lucky_proxy import console_css


class ConsolePerformance(unittest.TestCase):
    def test_module_executes_once_until_file_changes(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'news_feed.py'
            path.write_text('value = 1\n')
            old = path.stat()
            loaded = []
            execute = console.FreshSourceLoader.exec_module

            def count(loader, module):
                loaded.append(module)
                execute(loader, module)

            with patch.object(console, 'FC_NEWS_CODE', path), patch.object(console.FreshSourceLoader, 'exec_module', count):
                with ThreadPoolExecutor(8) as pool:
                    modules = list(pool.map(lambda _: console.fc_news_module(), range(16)))
                self.assertEqual(len(set(modules)), 1)
                self.assertEqual(modules[0].value, 1)
                path.write_text('value = 2\n')
                os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns + 500_000))
                self.assertEqual(console.fc_news_module().value, 2)
                self.assertEqual(len(loaded), 2)

    def test_singleflight_and_lru(self):
        with console._CACHE_LOCK:
            console._CACHE.clear()
        started = threading.Event()
        release = threading.Event()
        barrier = threading.Barrier(8)
        calls = []
        value = object()

        def compute():
            calls.append(1)
            started.set()
            self.assertTrue(release.wait(3))
            return value

        def get():
            barrier.wait(3)
            return console.cached('concurrent-test', 60, compute)

        with ThreadPoolExecutor(8) as pool:
            jobs = [pool.submit(get) for _ in range(8)]
            self.assertTrue(started.wait(3))
            self.assertEqual(console.cached('other-key', 60, lambda: 7), 7)
            release.set()
            self.assertTrue(all(f.result(timeout=3) is value for f in jobs))
        self.assertEqual(calls, [1])
        for i in range(126):
            console.cached(str(i), 60, lambda: i)
        console.cached('concurrent-test', 60, self.fail)
        console.cached('extra', 60, lambda: 0)
        self.assertEqual(len(console._CACHE), 128)
        self.assertNotIn('other-key', console._CACHE)

    def test_failed_audit_response_does_not_fill_the_cache(self):
        key = 'ban-audit-retry'
        error = {'ok': False, 'error': 'upstream unavailable'}
        success = {'ok': True, 'items': []}
        self.assertIs(console.cached(key, 90, lambda: error, cache_failures=False), error)
        self.assertIs(console.cached(key, 90, lambda: success, cache_failures=False), success)
        self.assertIs(console.cached(key, 90, self.fail, cache_failures=False), success)

    def test_console_css_reads_only_when_source_changes(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'index.html'
            path.write_text('<style>p{}</style>')
            self.assertEqual(console_css(path), b'p{}')
            with patch.object(Path, 'read_text', side_effect=AssertionError('cache miss')):
                self.assertEqual(console_css(path), b'p{}')
            path.write_text('<style>div{}</style>')
            self.assertEqual(console_css(path), b'div{}')

    def test_http_static_and_regex_batch(self):
        with console.ConsoleServer(('127.0.0.1', 0), console.Handler) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(thread.join, 3)
            self.addCleanup(httpd.shutdown)
            with tempfile.TemporaryDirectory() as root:
                config = Path(root) / 'config.json'
                config.write_text('{}')
                conn = HTTPConnection('127.0.0.1', httpd.server_port, timeout=5)
                self.addCleanup(conn.close)
                conn.request('GET', '/fc27.html', headers={'Accept-Encoding': 'gzip'})
                response = conn.getresponse()
                data = response.read()
                self.assertEqual(len(data), int(response.getheader('Content-Length')))
                self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                self.assertIn(b'<html', gzip.decompress(data).lower())
                socket = conn.sock
                conn.request('GET', '/fc27.html', headers={'If-None-Match': response.getheader('ETag')})
                response = conn.getresponse()
                self.assertEqual((response.status, response.read()), (304, b''))
                self.assertIs(conn.sock, socket)

                headers = {'Origin': 'http://localhost', 'Host': 'localhost',
                           'X-Requested-With': 'XMLHttpRequest', 'X-Auth-User': 'fixture'}
                names = ['MMOEXP2026'] * 500
                with patch.object(console, 'bot_paths', return_value={'config': config}), patch.object(
                    console, '_compile_brands', wraps=console._compile_brands
                ) as compile_brands:
                    conn.request('POST', '/api/guard/test', json.dumps({'names': names}), headers)
                    response = conn.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(len(json.loads(response.read())['results']), 500)
                    compile_brands.assert_called_once()
