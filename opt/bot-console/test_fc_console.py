import importlib.util
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock
from http.client import HTTPConnection
from pathlib import Path


ROOT = Path(__file__).resolve().parent
TEMP = tempfile.TemporaryDirectory()
os.environ['BOTCONSOLE_DATA'] = str(Path(TEMP.name) / 'data')
spec = importlib.util.spec_from_file_location('console_candidate', ROOT / 'server.py')
console = importlib.util.module_from_spec(spec)
spec.loader.exec_module(console)


class FCConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = console.ThreadingHTTPServer(('127.0.0.1', 0), console.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        TEMP.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'config.json'
        self.config = {'guild_id': 1565922092518613064, 'staff_user_ids': ['123456789012345678'],
                       'database': 'var/community.sqlite3', 'quote_socket': '/run/example.sock',
                       'quote_relay': {'guild_id': 1041923524601851914,
                                       'channels': {'1301379787696377926': 'sbc'}}}
        self.path.write_text(json.dumps(self.config), encoding='utf-8')
        console.FC_CONFIG = self.path
        console.FC_STATIC_MARKER = Path(self.tmp.name) / 'quote-static-panel.json'
        repository_source = ROOT.parent / 'mmoexp-fc-community' / 'news_feed.py'
        console.FC_NEWS_CODE = (repository_source if repository_source.is_file() else
                                ROOT.parent.parent / 'mmoexp-fc-pilot' / 'news_feed.py')
        console.FC_NEWS_DB = Path(self.tmp.name) / 'news.sqlite3'
        self.original_run = console._run
        console._run = lambda *args, **kwargs: (0, 'ActiveState=active\nSubState=running\nMainPID=42\n', '')
        self.addCleanup(setattr, console, '_run', self.original_run)

    def request(self, method, path, data=None, user='operator', role='admin', csrf=True):
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        headers = {'X-Auth-User': user, 'X-Auth-Role': role}
        body = None
        if data is not None:
            body = json.dumps(data).encode()
            headers['Content-Type'] = 'application/json'
            if csrf:
                headers['X-Requested-With'] = 'XMLHttpRequest'
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        result = json.loads(response.read())
        status = response.status
        conn.close()
        return status, result

    def test_dispatch_plan_loads_real_pure_module_and_never_creates_state(self):
        source = ROOT.parent / 'mmoexp-fc-community'
        if not source.exists():
            source = ROOT.parent.parent / 'mmoexp-fc-pilot'
        for name in ('player_config.py', 'player_publish.py'):
            (self.path.parent / name).write_bytes((source / name).read_bytes())
        panel = dict(enabled=True, guild_id=1041923524601851914, channel_id=1568610700463710278,
                     featured_model_ids=[101], allowed_tag_ids=[], verified_prices={})
        plan = console.fc_player_dispatch_plan(panel, [{'model_id': 101, 'title': 'Player/90/ST/Gold', 'model_available': True}], 'official')
        self.assertIn('plan --target official', plan['text'])
        self.assertEqual(plan['items'][0]['model_id'], 101)
        self.assertFalse((self.path.parent / 'var').exists())

    def test_player_dispatch_plan_is_saved_revision_only_admin_read(self):
        self.config['player_panel'] = {'featured_model_ids': [101], 'enabled': True}
        self.path.write_text(json.dumps(self.config))
        revision = console.hashlib.sha256(self.path.read_bytes()).hexdigest()
        provider = Mock()
        provider.player_manage_selection.return_value = [{'model_id': 101, 'title': 'Saved player'}]
        plan = {'target': 'official', 'items': [{'title': 'Saved player'}], 'text': 'Read saved list'}
        route = '/api/fc/player/dispatch-plan?target=official&revision=' + revision
        before = self.path.read_bytes()
        with patch.object(console, 'fc_player_bridge', return_value=provider), patch.object(console, 'fc_player_dispatch_plan', return_value=plan) as build:
            self.assertEqual(self.request('GET', route, user='')[0], 401)
            self.assertEqual(self.request('GET', route, role='readonly')[0], 403)
            self.assertEqual(self.request('GET', route.replace('official', 'other'))[0], 400)
            self.assertEqual(self.request('GET', route + '&target=test')[0], 400)
            self.assertEqual(self.request('GET', route.replace(revision, '0'*64))[0], 409)
            build.assert_not_called()
            status, result = self.request('GET', route)
            self.assertEqual(status, 200)
            self.assertEqual(result['plan'], plan)
            build.assert_called_once_with(self.config['player_panel'], provider.player_manage_selection.return_value, 'official')
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(provider.mock_calls, [unittest.mock.call.player_manage_selection()])
            def changed():
                self.path.write_text(json.dumps(dict(self.config, changed=True)))
                return []
            provider.player_manage_selection.side_effect = changed
            self.assertEqual(self.request('GET', route)[0], 409)

    def test_player_save_is_revision_checked_and_preserves_route_and_verified_prices(self):
        source = ROOT.parent / 'mmoexp-fc-community' / 'player_config.py'
        if not source.exists():
            source = ROOT.parent.parent / 'mmoexp-fc-pilot' / 'player_config.py'
        (self.path.parent / 'player_config.py').write_bytes(source.read_bytes())
        player = dict(enabled=True, guild_id=1565922092518613064, channel_id=1568610700463710278,
                      featured_model_ids=[101], allowed_tag_ids=[], verified_prices={'101': [21587]})
        self.config['player_panel'] = player
        self.path.write_text(json.dumps(self.config))
        status, before = self.request('GET', '/api/fc/player/config')
        self.assertEqual(status, 200)
        self.assertEqual(before['player_panel']['guild_id'], str(player['guild_id']))
        edit = dict(enabled=True, featured_model_ids=[102, 101], allowed_tag_ids=[],
                    easysbc=dict(template='card', selection='featured', tag_match='any', mappings=[
                        dict(model_id=101, easysbc_id='50524153', easysbc_role_id='44', easysbc_url='')]))
        body = dict(player_panel=edit, revision=before['revision'], restart=False)
        self.assertEqual(self.request('POST', '/api/fc/player/config', body, role='readonly')[0], 403)
        self.assertEqual(self.request('POST', '/api/fc/player/config', body, csrf=False)[0], 403)
        invalid = dict(body, player_panel=dict(edit, featured_model_ids=[101, 101]))
        self.assertEqual(self.request('POST', '/api/fc/player/config', invalid)[0], 400)
        invalid = dict(body, player_panel=dict(edit, verified_prices={'102': [21589]}))
        self.assertEqual(self.request('POST', '/api/fc/player/config', invalid)[0], 400)
        self.assertEqual(self.request('POST', '/api/fc/player/config', body)[0], 200)
        result = json.loads(self.path.read_text())
        self.assertEqual(result['player_panel'], dict(player, **edit))
        self.assertEqual(result['quote_relay'], self.config['quote_relay'])
        self.assertEqual(self.request('POST', '/api/fc/player/config', body)[0], 409)

    def test_player_lookup_requires_login_and_only_calls_fixed_read_methods(self):
        provider = Mock()
        provider.player_manage_search.return_value = {'items': [{'model_id': 101, 'title': 'Player'}], 'page': 1, 'has_more': False}
        provider.player_manage_selection.return_value = [{'model_id': 101}]
        provider.player_manage_tags.return_value = [{'id': '12', 'name': 'Popular'}]
        provider.player_manage_inspect.return_value = {'model_id': 101, 'platforms': []}
        provider.player_manage_match.return_value = {'status': 'unavailable', 'candidates': []}
        with patch.object(console, 'fc_player_bridge', return_value=provider):
            self.assertEqual(self.request('GET', '/api/fc/player/search?q=Haaland', user='')[0], 401)
            provider.player_manage_search.assert_not_called()
            status, result = self.request('GET', '/api/fc/player/search?q=Haaland&page=1', role='readonly')
            self.assertEqual(status, 200)
            self.assertEqual(result['items'][0]['model_id'], 101)
            provider.player_manage_search.assert_called_once_with('Haaland', 1)
            for suffix in ('?q=%25abc', '?q=a', '?q=Haaland&page=0', '?q=Haaland&path=/admin', '?q=x&q=y'):
                self.assertEqual(self.request('GET', '/api/fc/player/search'+suffix)[0], 400)
            self.assertEqual(self.request('GET', '/api/fc/player/tags')[1]['items'][0]['name'], 'Popular')
            self.assertEqual(self.request('GET', '/api/fc/player/selection')[0], 200)
            self.assertEqual(self.request('GET', '/api/fc/player/inspect?model_id=101')[0], 200)
            provider.player_manage_inspect.assert_called_once_with('101')
            self.assertEqual(self.request('GET', '/api/fc/player/match?model_id=101')[0], 200)
            provider.player_manage_match.assert_called_once_with('101')
            self.assertEqual(self.request('GET', '/api/fc/player/match?model_id=101&url=https://example.com')[0], 400)
            self.assertEqual(self.request('GET', '/api/fc/player/inspect?model_id=0')[0], 400)
            self.assertEqual(self.request('GET', '/api/fc/player/inspect?model_id=101&site_id=1')[0], 400)
            self.assertEqual(self.request('GET', '/api/fc/player/tags?gid=1')[0], 400)
            provider.player_manage_search.side_effect = RuntimeError('sensitive backend message')
            status, result = self.request('GET', '/api/fc/player/search?q=Haaland')
            self.assertEqual(status, 503)
            self.assertNotIn('sensitive', json.dumps(result))
            self.assertTrue(console.FC_PLAYER_READS.acquire(blocking=False))
            console.FC_PLAYER_READS.release()

    def test_routes_save_and_disable_without_overwriting_unrelated_config(self):
        status, before = self.request('GET', '/api/fc/config')
        self.assertEqual(status, 200)
        self.assertEqual(before['routes']['sbc'], '1301379787696377926')
        routes = dict(before['routes'], sbc='', packs='1568610700463710278',
                      coins='1501757710381748254')
        status, saved = self.request('POST', '/api/fc/config', {'routes': routes, 'revision': before['revision']})
        self.assertEqual(status, 200)
        current = json.loads(self.path.read_text())
        self.assertEqual(current['quote_relay']['channels'], {'1568610700463710278': 'packs'})
        self.assertEqual(current['quote_static']['channels'], {'1501757710381748254': 'coins'})
        for key in ('guild_id', 'staff_user_ids', 'database', 'quote_socket'):
            self.assertEqual(current[key], self.config[key])
        self.assertTrue((console.CFG['data_dir'] / 'backups' / saved['backup']).is_file())

    def test_rejects_unauthorized_invalid_and_stale_updates(self):
        _, before = self.request('GET', '/api/fc/config')
        body = {'routes': before['routes'], 'revision': before['revision']}
        self.assertEqual(self.request('POST', '/api/fc/config', body, role='readonly')[0], 403)
        self.assertEqual(self.request('POST', '/api/fc/config', body, csrf=False)[0], 403)
        self.assertEqual(self.request('GET', '/api/fc/config', user='')[0], 401)
        bad = dict(body, routes=dict(before['routes'], packs='not-a-channel'))
        self.assertEqual(self.request('POST', '/api/fc/config', bad)[0], 400)
        bad = dict(body, routes=dict(before['routes'], packs=before['routes']['sbc']))
        self.assertEqual(self.request('POST', '/api/fc/config', bad)[0], 400)
        self.path.write_text(json.dumps(dict(self.config, unrelated='changed')))
        self.assertEqual(self.request('POST', '/api/fc/config', body)[0], 409)
        self.assertEqual(json.loads(self.path.read_text())['unrelated'], 'changed')

    def test_disabled_all_removes_both_route_blocks(self):
        _, before = self.request('GET', '/api/fc/config')
        routes = {kind: '' for kind in before['routes']}
        self.assertEqual(self.request('POST', '/api/fc/config',
                                      {'routes': routes, 'revision': before['revision']})[0], 200)
        current = json.loads(self.path.read_text())
        self.assertNotIn('quote_relay', current)
        self.assertNotIn('quote_static', current)

    def test_logs_are_admin_only_and_never_return_unrecognized_text(self):
        console._run = lambda *args, **kwargs: (0, '\n'.join([
            'Quote relay sent: 1568610700463710278', 'Quote relay send failed: OSError',
            'News collection failed: HTTPError', 'News publication failed: TimeoutError',
            'Club panels need manual reconciliation.', 'Club panel setup failed: Forbidden',
            'News collection failed: HTTPError https://private.example/token',
            'Authorization: Bot synthetic-secret', 'mail: private@example.com']), '')
        self.assertEqual(self.request('GET', '/api/fc/logs', role='readonly')[0], 403)
        status, data = self.request('GET', '/api/fc/logs')
        self.assertEqual(status, 200)
        self.assertIn('Quote relay sent:', data['text'])
        self.assertIn('Quote relay send failed: OSError', data['text'])
        self.assertIn('News collection failed: HTTPError', data['text'])
        self.assertIn('News publication failed: TimeoutError', data['text'])
        self.assertIn('Club panels need manual reconciliation.', data['text'])
        self.assertNotIn('private.example', data['text'])
        self.assertNotIn('synthetic-secret', data['text'])
        self.assertNotIn('private@example.com', data['text'])

    def test_restart_failure_is_reported_after_config_is_saved(self):
        calls = []
        def run(command, **kwargs):
            calls.append(command)
            if command[:2] == ['systemctl', 'restart']:
                return 1, '', 'failure'
            return 0, 'ActiveState=failed\n', ''
        console._run = run
        _, before = self.request('GET', '/api/fc/config')
        routes = dict(before['routes'], packs='1568610700463710278')
        status, data = self.request('POST', '/api/fc/config',
                                    {'routes': routes, 'revision': before['revision'], 'restart': True})
        self.assertEqual(status, 200)
        self.assertIs(data['restarted'], False)
        self.assertIn(['systemctl', 'restart', 'mmoexp-fc-community'], calls)
        self.assertEqual(json.loads(self.path.read_text())['quote_relay']['channels']
                         ['1568610700463710278'], 'packs')

    def test_audit_failure_prevents_config_write(self):
        _, before = self.request('GET', '/api/fc/config')
        original = console.AUDIT_LOG
        console.AUDIT_LOG = Path(self.tmp.name) / 'missing' / 'audit.log'
        self.addCleanup(setattr, console, 'AUDIT_LOG', original)
        routes = dict(before['routes'], packs='1568610700463710278')
        status, _ = self.request('POST', '/api/fc/config', {'routes': routes, 'revision': before['revision']})
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(self.path.read_text()), self.config)

    def test_independent_page_is_served(self):
        conn = HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        conn.request('GET', '/fc27.html')
        response = conn.getresponse()
        html = response.read().decode('utf-8')
        self.assertEqual(response.status, 200)
        self.assertIn('<h1>MMOEXP FC Assistant</h1>', html)
        self.assertIn('精选 Player', html)
        self.assertIn('id="chat-form"', html)
        conn.close()

    def test_chat_config_keeps_the_existing_admin_and_revision_checks(self):
        self.path.write_text(json.dumps({'chat_bot': {'enabled': False}, 'other': 'keep'}), encoding='utf-8')
        endpoint = '/api/fc/chat/config'
        with patch.object(console, 'CHAT_CONFIG', self.path), patch.object(console, '_run') as run:
            status, current = self.request('GET', endpoint, role='viewer')
            self.assertEqual(status, 200)
            self.assertFalse(current['can_write'])
            change = {'chat_bot': {'enabled': True}, 'revision': current['revision'], 'restart': False}
            self.assertEqual(self.request('POST', endpoint, change, role='viewer')[0], 403)
            self.assertEqual(self.request('POST', endpoint, change, csrf=False)[0], 403)
            self.assertEqual(self.request('POST', endpoint, dict(change, revision='0' * 64))[0], 409)
            self.assertEqual(self.request('POST', endpoint, change)[0], 200)
            self.assertEqual(json.loads(self.path.read_text(encoding='utf-8')),
                             {'chat_bot': {'enabled': True}, 'other': 'keep'})
            run.assert_not_called()

    def test_static_channel_change_requires_existing_panel_reconciliation(self):
        console.FC_STATIC_MARKER.write_text(json.dumps({'guild_id': 1041923524601851914,
            'channel_id': 1501757710381748254, 'message_id': 1568645119320522927}))
        _, before = self.request('GET', '/api/fc/config')
        routes = dict(before['routes'], coins='1568610224502345758')
        status, _ = self.request('POST', '/api/fc/config', {'routes': routes, 'revision': before['revision']})
        self.assertEqual(status, 409)
        self.assertEqual(json.loads(self.path.read_text()), self.config)

    def test_robot_management_has_separate_fc_link_and_keeps_existing_card(self):
        html = (ROOT / 'dashboard/modules/bots/index.html').read_text(encoding='utf-8')
        self.assertEqual(html.count('data-tool="bot-console"'), 1)
        self.assertEqual(html.count('data-tool="fc27-console"'), 1)
        self.assertIn('href="/bots/fc27.html" data-tool="fc27-console"', html)
        self.assertIn('href="/bots/" data-tool="bot-console"', html)

    def test_news_config_preserves_other_fields_and_enforces_revision_admin_csrf(self):
        _, before = self.request('GET', '/api/fc/news/config')
        self.assertIsNone(before['news_publish'])
        news = {'guild_id': console.FC_GUILD, 'channel_id': '123456789012345678',
                'enabled': True, 'poll_seconds': 900}
        body = {'news_publish': news, 'revision': before['revision'], 'restart': False}
        self.assertEqual(self.request('POST', '/api/fc/news/config', body, role='readonly')[0], 403)
        self.assertEqual(self.request('POST', '/api/fc/news/config', body, csrf=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/fc/news/config', dict(body, news_publish=dict(news, poll_seconds=1)))[0], 400)
        status, result = self.request('POST', '/api/fc/news/config', body)
        self.assertEqual(status, 200)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved.pop('news_publish'), news)
        self.assertEqual(saved, self.config)
        self.assertTrue((console.CFG['data_dir'] / 'backups' / result['backup']).is_file())
        self.assertEqual(self.request('POST', '/api/fc/news/config', body)[0], 409)

    def test_ea_news_switch_roundtrip_and_invalid_type(self):
        _, before = self.request('GET', '/api/fc/news/config')
        news = {'guild_id': console.FC_GUILD, 'channel_id': '123456789012345678',
                'enabled': True, 'ea_enabled': False, 'poll_seconds': 21600}
        body = {'news_publish': news, 'revision': before['revision'], 'restart': False}
        self.assertEqual(self.request('POST', '/api/fc/news/config',
            dict(body, news_publish=dict(news, ea_enabled='false')))[0], 400)
        self.assertEqual(self.request('POST', '/api/fc/news/config', body)[0], 200)
        _, saved = self.request('GET', '/api/fc/news/config')
        self.assertFalse(saved['news_publish']['ea_enabled'])
        self.assertTrue(saved['news_publish']['enabled'])

    def test_manual_mmoexp_event_api_enqueues_without_auto_or_ea(self):
        self.config['news_publish'] = {'guild_id': console.FC_GUILD, 'channel_id': '123456789012345678',
                                     'enabled': False, 'ea_enabled': False, 'poll_seconds': 21600}
        self.path.write_text(json.dumps(self.config), encoding='utf-8')
        module = console.fc_news_module()
        module.NewsStore(console.FC_NEWS_DB)
        _, cfg = self.request('GET', '/api/fc/news/config')
        body = dict(url='https://www.mmoexp.com/events/Sbc-Companions.html', title='Mbappe POTM',
                    summary='YOUR SBC STAR.', revision=cfg['revision'])
        for _ in range(2):
            self.assertEqual(self.request('POST', '/api/fc/news/article', body)[0], 200)
        self.assertEqual(len(module.NewsStore(console.FC_NEWS_DB).items()), 2)
        status, result = self.request('POST', '/api/fc/news/article', dict(body, url='https://evil.example/events/test.html'))
        self.assertEqual(status, 400)
        self.assertIn('链接', result['error'])

    def test_browser_news_guild_id_preserves_snowflake_precision(self):
        _, before = self.request('GET', '/api/fc/news/config')
        news = {'guild_id': str(console.FC_GUILD), 'channel_id': '123456789012345678',
                'enabled': True, 'ea_enabled': False, 'poll_seconds': 21600}
        body = {'news_publish': news, 'revision': before['revision'], 'restart': False}
        for invalid in (str(console.FC_GUILD + 1), int(float(console.FC_GUILD)), None):
            self.assertEqual(self.request('POST', '/api/fc/news/config',
                dict(body, news_publish=dict(news, guild_id=invalid)))[0], 400)
        self.assertEqual(self.request('POST', '/api/fc/news/config', body)[0], 200)
        saved = json.loads(self.path.read_text())['news_publish']
        self.assertEqual(saved['guild_id'], console.FC_GUILD)
        self.assertIs(type(saved['guild_id']), int)
        self.assertFalse(saved['ea_enabled'])

    def test_news_x_submissions_are_independent_and_reads_do_not_recover_sends(self):
        module = console.fc_news_module()
        store = module.NewsStore(console.FC_NEWS_DB)
        self.config['news_publish'] = {'guild_id': console.FC_GUILD, 'channel_id': '123456789012345678',
                                     'enabled': True, 'poll_seconds': 900}
        self.path.write_text(json.dumps(self.config), encoding='utf-8')
        _, cfg = self.request('GET', '/api/fc/news/config')
        body = {'url': 'https://twitter.com/FutSheriff/status/123?s=20', 'summary': '@everyone selected', 'revision': cfg['revision']}
        self.assertEqual(self.request('POST', '/api/fc/news/x', body, role='readonly')[0], 403)
        self.assertEqual(self.request('POST', '/api/fc/news/x', body, csrf=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/fc/news/x', dict(body, url='https://127.0.0.1/private'))[0], 400)
        status, item = self.request('POST', '/api/fc/news/x', body)
        self.assertEqual(status, 200)
        self.assertEqual(item['url'], 'https://x.com/FutSheriff/status/123')
        repeated = self.request('POST', '/api/fc/news/x', body)[1]
        self.assertNotEqual(repeated['id'], item['id'])
        store.claim('123456789012345678')
        _, items = self.request('GET', '/api/fc/news/items', role='readonly')
        self.assertEqual(len(items['manual']), 2)
        first = next(row for row in items['manual'] if row['id'] == item['id'])
        self.assertEqual(first['status'], 'sending')
        self.assertNotIn('actor', first)
        third = self.request('POST', '/api/fc/news/x', body)[1]
        self.assertNotIn(third['id'], (item['id'], repeated['id']))
        self.assertEqual(third['status'], 'pending')

    def test_news_enqueue_requires_enabled_config_and_bot_initialized_database(self):
        _, cfg = self.request('GET', '/api/fc/news/config')
        body = {'url': 'https://x.com/test/status/123', 'summary': '', 'revision': cfg['revision']}
        self.assertEqual(self.request('POST', '/api/fc/news/x', body)[0], 400)
        self.config['news_publish'] = {'guild_id': console.FC_GUILD, 'channel_id': '123456789012345678',
                                     'enabled': True, 'poll_seconds': 900}
        self.path.write_text(json.dumps(self.config), encoding='utf-8')
        _, cfg = self.request('GET', '/api/fc/news/config')
        self.assertEqual(self.request('POST', '/api/fc/news/x', dict(body, revision=cfg['revision']))[0], 409)
        self.assertFalse(console.FC_NEWS_DB.exists())

    def test_news_collector_config_roundtrip_preserves_six_hours_and_unrelated_fields(self):
        _, before = self.request('GET', '/api/fc/news/config')
        for collector in ('187', '183', 'auto'):
            news = {'guild_id': console.FC_GUILD, 'channel_id': '123456789012345678',
                    'enabled': True, 'poll_seconds': 21600, 'collector': collector}
            body = {'news_publish': news, 'revision': before['revision'], 'restart': False}
            status, _ = self.request('POST', '/api/fc/news/config', body)
            self.assertEqual(status, 200)
            _, before = self.request('GET', '/api/fc/news/config')
            self.assertEqual(before['news_publish'], news)
        current = json.loads(self.path.read_text())
        self.assertEqual(current['quote_relay'], self.config['quote_relay'])
        self.assertEqual(current['staff_user_ids'], self.config['staff_user_ids'])
        bad = dict(body, revision=before['revision'], news_publish=dict(news, collector='other-host'))
        self.assertEqual(self.request('POST', '/api/fc/news/config', bad)[0], 400)
        current['news_publish'].pop('collector')
        self.path.write_text(json.dumps(current))
        self.assertEqual(self.request('GET', '/api/fc/news/config')[1]['news_publish']['collector'], '187')

    def test_article_manual_repeats_when_automatic_disabled_and_keeps_actor(self):
        module = console.fc_news_module()
        store = module.NewsStore(console.FC_NEWS_DB)
        self.config['news_publish'] = {'guild_id': console.FC_GUILD, 'channel_id': '123456789012345678',
                                     'enabled': False, 'poll_seconds': 21600, 'collector': '187'}
        self.path.write_text(json.dumps(self.config))
        _, cfg = self.request('GET', '/api/fc/news/config')
        body = {'url': 'https://www.mmoexp.com/News/fc-27-test-article.html', 'title': 'Test news',
                'summary': 'A short manual summary', 'revision': cfg['revision']}
        self.assertEqual(self.request('POST', '/api/fc/news/article', body, role='readonly')[0], 403)
        self.assertEqual(self.request('POST', '/api/fc/news/article', body, csrf=False)[0], 403)
        self.assertEqual(self.request('POST', '/api/fc/news/article', dict(body, revision='0'*64))[0], 409)
        self.assertEqual(self.request('POST', '/api/fc/news/article', dict(body, url='https://127.0.0.1/private'))[0], 400)
        with patch('urllib.request.urlopen', side_effect=AssertionError('Manual entry must not fetch arbitrary URLs')):
            first_status, first = self.request('POST', '/api/fc/news/article', body)
            second_status, second = self.request('POST', '/api/fc/news/article', body)
        self.assertEqual((first_status, second_status), (200, 200))
        self.assertNotEqual(first['id'], second['id'])
        self.assertEqual(len(store.items()), 2)
        self.assertTrue(all(item['actor'] == 'operator' for item in store.items()))
        x = {'url': 'https://x.com/test/status/123', 'summary': '', 'revision': cfg['revision']}
        self.assertEqual(self.request('POST', '/api/fc/news/x', x)[0], 200)

    def test_news_record_groups_are_bounded_hide_baseline_and_report_source_failure(self):
        module = console.fc_news_module()
        store = module.NewsStore(console.FC_NEWS_DB)
        with store.db() as db, db:
            for index in range(12):
                status = 'baseline' if index == 11 else 'published' if index < 8 else 'pending'
                db.execute('INSERT INTO news_items(external_id,kind,title,summary,url,cover_url,source,published_date,published_at,created_at,actor,status,delivery_mode,last_seen_at,completed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    ('auto:%s'%index, 'ea' if index%2 else 'mmoexp', 'Auto %s'%index, 'Summary',
                     'https://www.mmoexp.com/News/fc-27-test-%s.html'%index, '', 'Official source',
                     'Nov 8, 2026', 100+index, 200+index, 'official-source', status, 'auto', 300+index, 400+index))
            for index in range(9):
                cur = db.execute('INSERT INTO news_items(external_id,kind,title,summary,url,cover_url,source,published_date,created_at,actor,status,delivery_mode) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                    ('manual:%s'%index, 'x', 'Manual %s'%index, '', 'https://x.com/test/status/123', '', 'X', '',
                     500+index, 'operator', 'pending', 'manual'))
                if index < 7:
                    db.execute("UPDATE news_items SET status='published',completed_at=? WHERE id=?", (1000+index, cur.lastrowid))
                elif index == 8:
                    db.execute("UPDATE news_items SET status='uncertain',completed_at=?,error_code='TimeoutError' WHERE id=?", (1000+index, cur.lastrowid))
            meta = {'last_attempt_at': '2000', 'last_poll_at': '1900', 'last_poll_error': 'all_sources_failed',
                    'collector_status': json.dumps({'ea': {'ok': False, 'error': 'source_unavailable', 'checked_at': 2000,
                        'attempts': [{'collector': '183', 'ok': False, 'error': 'remote_unavailable', 'elapsed_ms': 10}],
                        'raw_token': 'synthetic-private-secret'}})}
            for key, value in meta.items():
                db.execute('INSERT OR REPLACE INTO news_meta(key,value) VALUES(?,?)', (key, value))
        status, data = self.request('GET', '/api/fc/news/items', role='readonly')
        self.assertEqual(status, 200)
        self.assertEqual(len(data['collected']), 6)
        self.assertTrue(all(row['kind'] in ('ea', 'mmoexp') for row in data['collected']))
        self.assertEqual([row['title'] for row in data['collected']], ['Auto %s'%index for index in (10,9,8,7,6,5)])
        self.assertEqual(len(data['published']), 6)
        self.assertEqual([row['completed_at'] for row in data['published']], list(range(1006,1000,-1)))
        self.assertEqual(len(data['manual']), 6)
        self.assertEqual(data['pending'][0]['title'], 'Manual 7')
        self.assertEqual([row['title'] for row in data['pending'][1:]], ['Auto 9', 'Auto 10', 'Auto 8'])
        self.assertEqual(data['collected'][0]['last_seen_at'], 310)
        self.assertEqual(data['failed'][0]['status'], 'uncertain')
        self.assertFalse(any(row['status'] == 'baseline' for key in ('collected','pending','published','failed','manual') for row in data[key]))
        self.assertEqual(data['collection']['last_attempt_at'], 2000)
        self.assertEqual(data['collection']['last_success_at'], 1900)
        self.assertEqual(data['collection']['last_error_code'], 'all_sources_failed')
        self.assertEqual(data['collection']['sources']['ea']['attempts'][0]['collector'], '183')
        self.assertNotIn('synthetic-private-secret', json.dumps(data))
        self.assertNotIn('actor', data['collected'][0])

    def test_news_center_has_separate_tabs_hour_controls_and_manual_repeat_copy(self):
        html = (ROOT / 'static/fc27.html').read_text(encoding='utf-8')
        for text in ('新闻中心', '采集设置', '新闻记录', '手动发布', '最近采集 6 条', '最近发布 6 条', '每轮最多发布 6 条',
                     '同一链接可重复', 'id="news-hours"', 'value="183"', 'value="auto"', 'id="player-panel"'):
            self.assertIn(text, html)
        self.assertNotIn('检查间隔（秒', html)
        self.assertNotIn('历史基线', html)
        self.assertNotIn('北京时间', html)
        self.assertNotIn("timeZone:'Asia/Shanghai'", html)

    def test_chat_save_validates_runtime_contract_and_returns_updated_revision(self):
        chat_cfg_path = Path(self.tmp.name) / 'chat-config.json'
        source = ROOT.parent / 'mmoexp-fc-community' / 'chat_panel.py'
        (chat_cfg_path.parent / 'chat_panel.py').write_bytes(source.read_bytes())
        initial = {
            'chat_bot': {
                'enabled': True,
                'routes': {
                    '1565922092518613064': {
                        'channels': {'1568610700463710278': 'general'},
                        'keywords': ['fc27'],
                    }
                },
                'per_user_seconds': 60,
                'per_channel_per_minute': 6,
                'daily_budget': 400,
                'topic_channels': ['1568610700463710278'],
                'topic_hour': 20,
                'sticker_chance': 0.2,
                'surprise': {
                    'enabled': False,
                    'trigger': '!drop',
                    'codes': ['FC27SAVE'],
                    'texts': ['Lucky drop!'],
                    'daily_limit': 3,
                    'cooldown_seconds': 600,
                },
            }
        }
        chat_cfg_path.write_text(json.dumps(initial), encoding='utf-8')
        with patch.object(console, 'CHAT_CONFIG', chat_cfg_path):
            status, before = self.request('GET', '/api/fc/chat/config')
            self.assertEqual(status, 200)
            rev1 = before['revision']

            # Invalid payloads rejected by both console & chat_panel runtime contract (400, file untouched)
            before_bytes = chat_cfg_path.read_bytes()
            for bad_patch in (
                {'surprise': {'enabled': True, 'codes': ['AB']}},
                {'surprise': {'enabled': True, 'trigger': '!' + 'x' * 16}},
                {'surprise': {'enabled': True, 'trigger': '!bad trigger'}},
                {'topic_channels': ['123456789012345']},
                {'topic_channels': ['012345678901234567']},
            ):
                st, _ = self.request('POST', '/api/fc/chat/config',
                                     {'chat_bot': bad_patch, 'revision': rev1, 'restart': False})
                self.assertEqual(st, 400, f'Expected 400 for {bad_patch}')
            self.assertEqual(chat_cfg_path.read_bytes(), before_bytes)

            # Valid save returns updated revision matching persisted SHA-256
            st1, res1 = self.request('POST', '/api/fc/chat/config', {
                'chat_bot': {'daily_budget': 500, 'surprise': {'enabled': True, 'codes': ['FC27WIN'], 'trigger': '!loot'}},
                'revision': rev1,
                'restart': False,
            })
            self.assertEqual(st1, 200)
            rev2 = res1.get('revision')
            self.assertTrue(rev2 and rev2 != rev1)
            self.assertEqual(rev2, console.hashlib.sha256(chat_cfg_path.read_bytes()).hexdigest())

            # Stale revision returns 409; consecutive save with returned revision succeeds (200)
            st_stale, _ = self.request('POST', '/api/fc/chat/config', {
                'chat_bot': {'daily_budget': 600}, 'revision': rev1, 'restart': False,
            })
            self.assertEqual(st_stale, 409)
            st2, res2 = self.request('POST', '/api/fc/chat/config', {
                'chat_bot': {'daily_budget': 600}, 'revision': rev2, 'restart': False,
            })
            self.assertEqual(st2, 200)
            self.assertNotEqual(res2.get('revision'), rev2)
            self.assertEqual(json.loads(chat_cfg_path.read_text(encoding='utf-8'))['chat_bot']['daily_budget'], 600)
