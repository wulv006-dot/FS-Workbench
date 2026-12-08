"""Exercise the proxy's actual HTTP framing with loopback-only fixtures."""
import importlib.util
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


class ProxyTests(unittest.TestCase):
    def start(self, server):
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        return server

    def test_reuses_connection_with_no_content_length_on_empty_get(self):
        calls = []

        class Upstream(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def do_GET(self):
                calls.append((self.client_address, self.headers))
                self.send_response(200)
                self.send_header('Content-Length', '2')
                self.end_headers()
                self.wfile.write(b'{}')

            def log_message(self, *args):
                pass

        upstream = self.start(ThreadingHTTPServer(('127.0.0.1', 0), Upstream))
        credentials = SimpleNamespace(load=lambda: {'key': 'fixture-key', 'secret': 'fixture-secret'})
        signing = SimpleNamespace(new_nonce=lambda: 'nonce', sign_path=lambda path: path,
                                  compute_sign=Mock(return_value='signature'))
        source = Path(__file__).resolve().parents[1] / 'source/dc_proxy.py'
        spec = importlib.util.spec_from_file_location('dc_proxy_fixture', source)
        proxy = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, dc_hmac=signing, ser_cred=credentials), \
             patch.object(sys, 'path', list(sys.path)):
            spec.loader.exec_module(proxy)
        self.assertEqual(proxy.Server.request_queue_size, 128)
        self.assertTrue(proxy.Server.daemon_threads)
        self.assertEqual(proxy.Handler.timeout, 45)
        front = self.start(proxy.Server(('127.0.0.1', 0), proxy.Handler))

        def connect(host, *, timeout, context):
            self.assertEqual(timeout, 90)
            return HTTPConnection(*upstream.server_address, timeout=1)

        with patch.object(proxy, 'HTTPSConnection', side_effect=connect) as factory:
            connection = HTTPConnection(*front.server_address, timeout=2)
            self.addCleanup(connection.close)
            connection.putrequest('POST', '/__health')
            connection.putheader('Transfer-Encoding', 'chunked')
            connection.endheaders(b'3\r\nabc\r\n0\r\nX-Trailer: drained\r\n\r\n')
            with connection.getresponse() as reply:
                self.assertEqual(reply.status, 200)
                reply.read()
            for _ in range(2):
                connection.request('GET', '/admin/goods?fixture=1', headers={'Content-Length': '0'})
                with connection.getresponse() as reply:
                    self.assertEqual((reply.status, reply.getheader('Content-Length'), reply.read()), (200, '2', b'{}'))
            factory.assert_called_once()
            pool = next(handler for handler in proxy._OPENER.handlers if isinstance(handler, proxy.PooledHTTPSHandler))
            for idle in pool._idle.values():
                for _, item in idle:
                    item.close()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], calls[1][0])
        for _, headers in calls:
            self.assertIsNone(headers.get('Content-Length'))
            self.assertIsNone(headers.get('Transfer-Encoding'))
            self.assertEqual(headers['X-Dc-Sign'], 'signature')
        self.assertEqual(signing.compute_sign.call_count, 2)
        self.assertEqual(signing.compute_sign.call_args.args[2:], ('GET', '/admin/goods?fixture=1', b'', 'fixture-secret'))
