import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path.insert(0, str(SOURCE))
from fc_detail import FCDetails

BJ = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 10, 12, 25, tzinfo=BJ)


class HomeSnapshotTests(unittest.TestCase):
    def test_failed_refresh_preserves_exact_period_but_denial_withholds_previous(self):
        from home_snapshot import read, selector
        from home_worker import Publications
        params = dict(mode=['fc-detail'], profile=['FC27'], home=['month'], anchor=['2026-12-10'], part=['goal'])
        with tempfile.TemporaryDirectory() as directory:
            store = Publications(Path(directory))
            key = selector('month', 'goal', NOW, 'revisionA')
            store.publish(key, {'profit': 12.35}, NOW)
            store.publish(key, {'profit': 12.36}, NOW + timedelta(minutes=1))
            store.failed(key, 'source_failed', NOW)
            result = read(directory, params, 'revisionA', NOW + timedelta(hours=2))[1]
            self.assertEqual(result['data'], {'profit': 12.36})
            self.assertTrue(result['stale'])
            self.assertEqual(read(directory, params, 'revisionB', NOW)[1]['status'], 'not_ready')
            tomorrow = NOW + timedelta(days=1)
            self.assertEqual(read(directory, params, 'revisionA', tomorrow)[0], 409)
            store.failed(key, 'denied', NOW)
            self.assertEqual(read(directory, params, 'revisionA', NOW)[0], 403)

    def test_cold_home_reads_never_submit_work_or_create_files(self):
        import home_snapshot as home
        with tempfile.TemporaryDirectory() as directory:
            service = FCDetails(None, Path(directory) / 'fc-detail')
            day = datetime.now(BJ).date().isoformat()
            params = dict(mode=['fc-detail'], profile=['FC27'], home=['today'], anchor=[day], part=['detail'])
            with ThreadPoolExecutor(8) as readers:
                results = list(readers.map(service.get, [params] * 32))
            self.assertEqual({(s, d['status']) for s, d in results}, {(200, 'not_ready')})
            self.assertEqual(list(Path(directory).iterdir()), [])
            self.assertEqual(home.periods(NOW)['week'], ('2026-12-03', '2026-12-09'))
