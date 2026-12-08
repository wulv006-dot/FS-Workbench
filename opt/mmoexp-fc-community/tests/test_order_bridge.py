"""Linux UDS concurrency without a production transport or Order login."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import order_bridge


class OrderBridgeTests(unittest.TestCase):
    def test_parallel_readers_saturate_at_limit_and_slots_recover(self):
        with tempfile.TemporaryDirectory(prefix='fc-order-offline-') as directory, ExitStack() as cleanup:
            path = str(Path(directory) / 'order.sock')
            reached = threading.Semaphore(0)
            release = threading.Event()

            def read(number):
                reached.release()
                if not release.wait(5):
                    raise TimeoutError()
                return {'number': number}

            order_server = order_bridge.OrderServer
            servers = []

            def capture(*args):
                server = order_server(*args)
                servers.append(server)
                return server

            with patch.object(order_bridge, 'SOCKET', path), patch.object(order_bridge, 'OrderServer', capture):
                worker = threading.Thread(target=order_bridge.serve, args=(read, os.getuid()), daemon=True)
                worker.start()
                def stop():
                    release.set()
                    if servers:
                        servers[0].shutdown()
                    worker.join(6)
                cleanup.callback(stop)
                deadline = time.monotonic() + 5
                while not Path(path).is_socket() and time.monotonic() < deadline:
                    time.sleep(0.01)

                def request():
                    sock = cleanup.enter_context(socket.socket(socket.AF_UNIX))
                    sock.settimeout(5)
                    sock.connect(path)
                    sock.sendall(b'{"action":"lookup","args":["D123456789012345678"]}\n')
                    return cleanup.enter_context(sock.makefile('rb'))

                accepted = [request() for _ in range(order_bridge.MAX_REQUESTS)]
                for _ in accepted:
                    self.assertTrue(reached.acquire(timeout=5))
                self.assertEqual(json.loads(request().readline()), {'ok': False})
                release.set()
                for response in accepted:
                    self.assertEqual(json.loads(response.readline()),
                                     {'ok': True, 'data': {'number': 'D123456789012345678'}})
                self.assertTrue(json.loads(request().readline())['ok'])
