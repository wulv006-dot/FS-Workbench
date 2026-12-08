import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from lib.store import Store
from modules.priceboard import PriceBoardModule


class PriceBoardPerformanceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'state.json'
        self.path.write_text(json.dumps({'panel_123': {'region': 'US'}, 'welcome_panel_msg': '456'}),
                             encoding='utf-8')
        self.store = Store(self.path)
        self.board = PriceBoardModule(None, {}, self.store)

    def test_startup_purges_legacy_panels_and_new_panels_never_write(self):
        expected = {'welcome_panel_msg': '456'}
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), expected)
        self.board.remember_panel(123, 'US', 'NORMAL')
        self.assertEqual(self.board.panel_selection('123'), {'region': 'US', 'type': 'NORMAL'})
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')), expected)

    def test_panel_ttl_and_lru_bound(self):
        with patch('modules.priceboard.time.monotonic', return_value=100) as clock:
            for i in range(500):
                self.board.remember_panel(i, 'US', 'NORMAL')
            self.assertTrue(self.board.panel_selection(0))
            self.board.remember_panel(500, 'US', 'NORMAL')
            self.assertEqual(self.board.panel_selection(1), {})
            self.assertEqual(len(self.board._panels), 500)
            self.assertTrue(self.board.panel_selection(0))
            clock.return_value = 3700
            self.assertEqual(self.board.panel_selection(0), {})

    def test_snapshot_handle_closes_on_success_and_malformed_json(self):
        for raw, expected in (('{"rows": []}', True), ('{', False)):
            with self.subTest(raw=raw):
                handle = io.StringIO(raw)
                with patch('modules.priceboard.os.path.exists', return_value=True), \
                        patch('modules.priceboard.os.path.getmtime', return_value=1), \
                        patch('modules.priceboard.open', return_value=handle):
                    self.assertEqual(self.board._load_cache(), expected)
                self.assertTrue(handle.closed)
