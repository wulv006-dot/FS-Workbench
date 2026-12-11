import importlib.util
from pathlib import Path
import unittest
from urllib.parse import quote

MODULE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('game_monitor_build', MODULE / 'build.py')
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)

RADAR = 'https://game-radar-54300.app.workbuddy.host/新游数据.html'


class BuildTests(unittest.TestCase):
    def test_only_the_approved_https_share_is_accepted(self):
        invalid = (
            '', RADAR, RADAR + '?sharecode=', RADAR + '?sharecode=A&sharecode=B',
            RADAR + '?sharecode=A&next=B', RADAR + '?sharecode=A#other',
            RADAR + '?sharecode=A%22B', RADAR + '?sharecode=测试',
            RADAR.replace('https:', 'http:') + '?sharecode=TEST',
            RADAR.replace('workbuddy.host', 'workbuddy.host.example') + '?sharecode=TEST',
            RADAR.replace('https://', 'https://other@') + '?sharecode=TEST',
            RADAR.replace('新游数据', '其他页面') + '?sharecode=TEST',
        )
        for url in invalid:
            with self.subTest(url=url), self.assertRaises(ValueError):
                build.build(url)

    def test_plain_and_encoded_paths_build_one_standalone_radar(self):
        for page in (RADAR, quote(RADAR, safe=':/')):
            url = page + '?sharecode=TEST'
            with self.subTest(page=page):
                html = build.build(url).decode('utf-8')
                self.assertEqual(html.count(url), 1)
                self.assertIn('id="radar-source" href="' + url + '"', html)
                self.assertIn('id="radar-content"', html)
                for retired in ('FS 情报', 'intelligence.json', 'seo-news.json', 'daily.json', '?view=fs',
                                'FSMonitorSources', 'FS_MONITOR_CATALOG'):
                    self.assertNotIn(retired, html)
                for dependency in ('__RADAR_URL__', '<script src=', '<link rel="stylesheet"', '@import'):
                    self.assertNotIn(dependency, html)


if __name__ == '__main__':
    unittest.main()
