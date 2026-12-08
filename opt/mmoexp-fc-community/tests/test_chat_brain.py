import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import chat_brain
import chat_service


class ChatProviderConfigTests(unittest.IsolatedAsyncioTestCase):
    async def test_chat_lookup_and_carnival_share_one_session_until_shutdown(self):
        config = {'chat_bot': {'enabled': True, 'carnival_2026_first_weekend': True,
                               'routes': {'1565922092518613064': {'channels': {'1568260661010497627': {}}}}},
                  'matchday_focus': {'model_provider': {}}}
        client = chat_service.ChatClient(config)
        session = MagicMock()
        session.close = AsyncMock()
        response = session.post.return_value.__aenter__.return_value
        response.status = 200
        response.raise_for_status = MagicMock()
        response.text = AsyncMock(return_value='{"choices":[{"message":{"content":"Hello"}}]}')
        response.json = AsyncMock(return_value={'output': []})
        with patch.object(client, 'add_commands', new_callable=AsyncMock), \
                patch.object(chat_service, 'guild_ids', return_value=()), \
                patch.object(chat_service.chat_panel, 'topic_targets', return_value=()), \
                patch.object(chat_service.aiohttp, 'ClientSession', return_value=session) as make_session, \
                patch.object(chat_service.carnival_chat, 'run', new_callable=AsyncMock) as carnival, \
                patch.object(chat_service.fut_lookup, 'reserve', return_value=True):
            await client.setup_hook()
            try:
                self.assertIs(client.focus_brain.session, session)
                self.assertEqual(await client.brain._ask(client.brain.providers[0], []), 'Hello')
                self.assertEqual(await client.brain.lookup.answer('fixture', 'TOTW', session=client.brain.session),
                                 chat_service.fut_lookup.NO_FACT)
                self.assertEqual([c.kwargs['timeout'].total for c in session.post.call_args_list], [12, 24])
                self.assertIs(carnival.call_args.args[-1], session)
                make_session.assert_called_once()
            finally:
                await client.close()
        session.close.assert_awaited_once()

    def test_offline_validation_does_not_read_provider_credentials(self):
        config = {'fallbacks': [{}]}
        with patch.object(os, 'environ') as environment:
            self.assertIs(chat_brain.validate_chat_config(config), config)
            environment.get.assert_not_called()
        self.assertEqual(config, {'fallbacks': [{}]})

    async def test_service_uses_defaults_and_fallback_overrides(self):
        config = {'chat_bot': {
            'enabled': True,
            'allow_message_content': True,
            'routes': {'1565922092518613064': {'channels': {'1568260661010497627': {}}}},
            'fallbacks': [{
                'api_key_env': 'LOCAL_FALLBACK', 'model': 'local-model',
                'base_url': 'https://provider.invalid/v1/', 'timeout_seconds': 4,
                'temperature': 0, 'max_tokens': 32, 'disable_thinking': False,
            }],
        }}
        with patch.dict(os.environ, {'DISCORD_CHAT_BOT_TOKEN': 'fixture'}, clear=True):
            self.assertIs(chat_service.validate_config(config), config['chat_bot'])
            os.environ['LOCAL_FALLBACK'] = 'fixture'
            client = chat_service.build_client(config)
        self.addAsyncCleanup(client.close)
        primary, fallback = client.brain.providers
        self.assertEqual((primary.label, primary.model, primary.base_url, primary.api_key_env, primary.timeout),
                         ('primary', chat_brain.DEFAULT_MODEL, chat_brain.ARK_BASE_URL, 'ARK_API_KEY', 12.0))
        self.assertFalse(primary.ready)
        self.assertEqual(primary.payload([]), {
            'model': chat_brain.DEFAULT_MODEL, 'messages': [], 'max_tokens': 120,
            'temperature': 0.8, 'thinking': {'type': 'disabled'},
        })
        self.assertEqual((fallback.label, fallback.base_url, fallback.timeout),
                         ('fallback1', 'https://provider.invalid/v1', 4.0))
        self.assertTrue(fallback.ready)
        self.assertEqual(fallback.payload([]), {
            'model': 'local-model', 'messages': [], 'max_tokens': 32, 'temperature': 0.0,
        })

    def test_invalid_providers_fail_before_credentials_are_read(self):
        invalid_fields = [
            ({'api_key_env': False}, 'api_key_env'), ({'model': '  '}, 'model'),
            ({'base_url': 12}, 'base_url'), ({'timeout_seconds': 0}, 'timeout'),
            ({'temperature': 3}, 'temperature'), ({'max_tokens': 15}, 'max_tokens'),
        ]
        with patch.object(os, 'environ') as environment:
            for validate in (chat_brain.validate_chat_config, chat_brain.ChatBrain):
                for block, field in invalid_fields:
                    for config, label in ((block, 'primary'), ({'fallbacks': [block]}, 'fallback')):
                        with self.subTest(entry=validate.__name__, field=field, label=label):
                            with self.assertRaises(ValueError) as error:
                                validate(config)
                            self.assertEqual(str(error.exception), f'Invalid chat {label} {field}.')
            environment.get.assert_not_called()
