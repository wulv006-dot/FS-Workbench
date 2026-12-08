import unittest
import socketserver
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from quote_bridge import SocketProvider, dispatch, make_server


class ConcurrentQuoteBridge(unittest.TestCase):
    @unittest.skipUnless(hasattr(socketserver, 'ThreadingUnixStreamServer'), 'Unix socket fixture requires AF_UNIX')
    def test_slow_quote_socket_does_not_queue_an_independent_request(self):
        entered, release = Event(), Event()

        class Provider:
            def catalog(self, kind):
                if kind == 'packs':
                    entered.set()
                    release.wait(3)
                return kind

        with TemporaryDirectory(prefix='fc-quote-offline-') as folder:
            path = str(Path(folder) / 'quote.sock')
            with make_server(Provider(), path) as server, ThreadPoolExecutor(2) as pool:
                worker = Thread(target=server.serve_forever, daemon=True)
                worker.start()
                client = SocketProvider(path)
                try:
                    slow = pool.submit(client.catalog, 'packs')
                    self.assertTrue(entered.wait(2))
                    self.assertEqual(pool.submit(client.catalog, 'coins').result(2), 'coins')
                    self.assertFalse(slow.done())
                finally:
                    release.set()
                    server.shutdown()
                    worker.join(2)
                self.assertEqual(slow.result(2), 'packs')


class Provider:
    def catalog(self, kind):
        return [{'id': '12', 'title': kind}]

    def quote(self, product, option):
        return {'title': product, 'option_label': option}

    def quote_for_platform(self, product, platform):
        return {'title': product, 'option_label': platform}


class BridgeTests(unittest.TestCase):
    def test_only_fixed_read_operations(self):
        p = Provider()
        self.assertEqual(dispatch(p, {'action': 'catalog', 'args': ['packs']})[0]['id'], '12')
        for request in [ {'action': 'edit_goods_price', 'args': []},
                         {'action': 'catalog', 'args': ['customers']},
                         {'action': 'quote', 'args': ['../admin', '2']},
                         {'action': 'quote', 'args': ['1', '2'], 'path': '/admin/users'},
                         {'action': 'quote', 'args': ['1']} ]:
            with self.assertRaises(ValueError):
                dispatch(p, request)

    def test_identifier_pair_preserved(self):
        self.assertEqual(dispatch(Provider(), {'action': 'quote', 'args': ['packs:12', '34']}),
                         {'title': 'packs:12', 'option_label': '34'})
        self.assertEqual(dispatch(Provider(), {'action': 'quote_for_platform',
                                                'args': ['players:12', 'PC']})['option_label'], 'PC')
        for product, platform in (('packs:12', 'PC'), ('players:0', 'PC'),
                                  ('players:12', 'Unknown'), ('../admin', 'PC')):
            with self.assertRaises(ValueError):
                dispatch(Provider(), {'action': 'quote_for_platform', 'args': [product, platform]})

    def test_new_category_identifiers_are_allowed_but_arbitrary_paths_remain_blocked(self):
        p = Provider()
        for product in ('evolutions:42', 'boosting:9711', 'coins:100', 'players:123'):
            with self.subTest(product=product):
                self.assertEqual(dispatch(p, {'action': 'quote', 'args': [product, '21589']})['title'], product)
        for product in ('coins:0', 'coins:100:extra', 'coins:../../etc'):
            with self.assertRaises(ValueError):
                dispatch(p, {'action': 'quote', 'args': [product, '21589']})
