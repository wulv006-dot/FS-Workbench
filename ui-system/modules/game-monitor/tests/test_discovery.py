from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(ROOT / 'ui-system/modules/game-monitor/backend'),
                str(ROOT / 'releases/fs-dashboard/news-weekly-schedule-20261016/source')]
import discovery

AT = datetime(2026, 11, 5, 8, tzinfo=timezone.utc)
RETIRED_FILES = ('intelligence.json', 'intelligence.status.json', 'game-monitor.json', 'game-monitor.status.json')


class NewsJobTests(unittest.TestCase):
    def test_publish_writes_only_news_snapshot_and_receipt(self):
        news = discovery.news
        value = dict(contract=news.CONTRACT, status='available', collected_at=AT.isoformat(),
                     stale_after='old', documents=[dict(document_id='article', title='News', summary='Original')], coverage={})
        enrich = news.enrich_zh
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in RETIRED_FILES:
                (root / name).write_bytes(b'previous')
            args = ['discovery.py', '--publish', '--root', directory]
            with patch.object(sys, 'argv', args), patch.object(discovery, 'datetime', wraps=datetime) as clock, \
                    patch.object(discovery, 'DeepSeek', side_effect=AssertionError('game discovery invoked')), \
                    patch.object(news, 'collect', return_value=value) as collect, \
                    patch.object(news, 'enrich_zh', side_effect=lambda value, **kw: enrich(
                        value, translator=lambda *args: {'status': 'failed'}, **kw)) as translate, \
                    redirect_stdout(StringIO()) as output:
                clock.now.return_value = AT
                self.assertEqual(discovery.main(), 0)
            collect.assert_called_once_with(AT)
            translate.assert_called_once()
            snapshot = json.loads((root / 'seo-news.json').read_bytes())
            self.assertEqual(snapshot['stale_after'], '2026-11-06T02:10:00+00:00')
            self.assertEqual(snapshot['translation']['status'], 'failed')
            status = json.loads((root / 'seo-news.status.json').read_bytes())
            self.assertEqual(status, dict(status='available', collected_at=AT.isoformat(),
                                          version=snapshot['version'], schema_version=1))
            self.assertEqual(json.loads(output.getvalue())['seo_news'], status)
            self.assertEqual({p.name for p in root.iterdir()}, set(RETIRED_FILES) | {'seo-news.json', 'seo-news.status.json'})
            for name in RETIRED_FILES:
                self.assertEqual((root / name).read_bytes(), b'previous')

    def test_manual_game_and_unqualified_cli_do_not_collect_or_write(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(discovery, 'DeepSeek') as search, \
                patch.object(discovery.news, 'collect') as news:
            for options in ([], ['--game', 'poe2'], ['--publish', '--game', 'poe2']):
                with self.subTest(options=options), patch.object(sys, 'argv', ['discovery.py', '--root', directory] + options), \
                        redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                    discovery.main()
                self.assertEqual(error.exception.code, 2)
            search.assert_not_called()
            news.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_news_failure_preserves_previous_success(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(discovery.news, 'collect', side_effect=OSError('source failed')):
            root = Path(directory)
            (root / 'seo-news.json').write_bytes(b'previous')
            with patch.object(sys, 'argv', ['discovery.py', '--publish', '--root', directory]), redirect_stdout(StringIO()) as output:
                self.assertEqual(discovery.main(), 1)
            status = json.loads((root / 'seo-news.status.json').read_bytes())
            self.assertEqual(status, json.loads(output.getvalue())['seo_news'])
            self.assertEqual(status['reason'], 'news_fetch_or_parse_failed')
            self.assertTrue(status['last_success_preserved'])
            self.assertEqual((root / 'seo-news.json').read_bytes(), b'previous')
            self.assertEqual({p.name for p in root.iterdir()}, {'seo-news.json', 'seo-news.status.json'})

    def test_empty_collection_preserves_news_and_skips_translation(self):
        for status in ('empty', 'partial'):
            value = dict(status=status, version='receipt', documents=[], collected_at=AT.isoformat())
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory, \
                    patch.object(discovery.news, 'collect', return_value=value), patch.object(discovery.news, 'enrich_zh') as translate:
                root = Path(directory)
                (root / 'seo-news.json').write_bytes(b'previous')
                receipt = discovery.refresh_news(root, AT)
                self.assertEqual(receipt['status'], status)
                self.assertEqual((root / 'seo-news.json').read_bytes(), b'previous')
                translate.assert_not_called()

    def test_next_refresh_follows_tuesday_friday_beijing_schedule(self):
        cases = {
            '2026-11-06T02:09:59+00:00': '2026-11-06T02:10:00+00:00',
            '2026-11-06T02:10:00+00:00': '2026-11-10T02:10:00+00:00',
            '2026-11-10T02:10:01+00:00': '2026-11-13T02:10:00+00:00',
        }
        for at, expected in cases.items():
            with self.subTest(at=at):
                self.assertEqual(discovery.next_refresh(at).isoformat(), expected)


class CampaignEvidenceClientTests(unittest.TestCase):
    def test_search_and_fetch_keep_their_public_contract(self):
        client = discovery.DeepSeek(key_reader=lambda: self.fail('unexpected credential read'))
        with patch.object(client, 'post', side_effect=[{'results': []}, {'content': 'verified'}]) as post:
            self.assertEqual(client.search('fixture'), {'results': []})
            self.assertEqual(client.fetch('https://www.example.com/news#item'), {'content': 'verified'})
            self.assertEqual(post.call_args_list[0].args, ('/v1/tools/search', {'query': 'fixture', 'count': 5}, 'search'))
            self.assertEqual(post.call_args_list[1].args, ('/v1/tools/fetch', {'url': 'https://www.example.com/news'}, 'fetch'))

    def test_invalid_queries_and_urls_are_rejected_before_a_provider_call(self):
        client = discovery.DeepSeek(key_reader=lambda: self.fail('unexpected credential read'))
        with patch.object(client, 'post') as post:
            with self.assertRaisesRegex(ValueError, 'invalid_search_query'):
                client.search('x' * 129)
            for url in ('https://127.0.0.1/x', 'https://localhost/x', 'https://fixture@www.example.com/x', 'http://www.example.com/x'):
                with self.subTest(url=url), self.assertRaises(ValueError):
                    client.fetch(url)
            post.assert_not_called()
