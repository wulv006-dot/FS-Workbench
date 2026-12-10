from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from interaction_stats import BOTS, OFFICIAL_GUILD, SHANGHAI, InteractionStats, daily_report


class InteractionStatsTests(unittest.TestCase):
    def test_distinct_clicks_count_and_members_deduplicate_across_bots(self):
        with TemporaryDirectory() as temp:
            state = Path(temp)
            (state / 'actor.key').write_bytes(b'x' * 32)
            for bot in BOTS:
                (state / bot).mkdir()
            fc = InteractionStats('assistant', [99], state)
            chat = InteractionStats('chat', [99], state)
            fc.start()
            chat.start()
            now = datetime.now(SHANGHAI)
            user = SimpleNamespace(id=55, bot=False)
            another = SimpleNamespace(id=56, bot=False)

            def event(id, code, payload, guild=OFFICIAL_GUILD, actor=user):
                return SimpleNamespace(id=id, type=SimpleNamespace(value=code), data=payload,
                                       guild_id=guild, user=actor, created_at=now)

            btn = event(1, 3, {'component_type': 2})
            fc.interaction(btn)
            fc.interaction(btn)
            fc.interaction(event(2, 3, {'component_type': 2}))
            fc.interaction(event(3, 3, {'component_type': 3}))  # select menu
            fc.interaction(event(4, 2, {'type': 2}))  # user context menu
            fc.interaction(event(5, 2, {'type': 1}, guild=7))
            fc.interaction(event(6, 2, {'type': 1}, actor=SimpleNamespace(id=99, bot=False)))
            fc.interaction(event(7, 3, {'component_type': 2}, actor=SimpleNamespace(id=8, bot=True)))
            chat.interaction(event(8, 2, {'type': 1}))
            message = SimpleNamespace(id=9, guild=SimpleNamespace(id=OFFICIAL_GUILD),
                                      author=another, created_at=now)
            chat.chat(message)
            chat.chat(message)
            report = daily_report(now.date(), state)
            self.assertEqual(report['bots']['assistant']['buttons'], 2)
            self.assertEqual(report['bots']['assistant']['unique_users'], 1)
            self.assertEqual(report['bots']['chat']['slash_commands'], 1)
            self.assertEqual(report['bots']['chat']['chat_calls'], 1)
            self.assertEqual(report['bots']['chat']['unique_users'], 2)
            self.assertEqual(report['combined']['unique_users'], 2)
            self.assertEqual(report['combined']['total'], 4)
            self.assertEqual(report['combined']['coverage'], 'partial_day')
            yesterday = now.date() - timedelta(days=1)
            self.assertEqual(daily_report(yesterday, state)['combined']['coverage'], 'unavailable')

    def test_shanghai_boundary_and_missing_store(self):
        with TemporaryDirectory() as temp:
            state = Path(temp)
            (state / 'actor.key').write_bytes(b'y' * 32)
            (state / 'assistant').mkdir()
            fc = InteractionStats('assistant', state=state)
            fc.start()
            today = datetime.now(SHANGHAI).date()
            midnight = datetime(today.year, today.month, today.day, tzinfo=SHANGHAI)
            utc = midnight.astimezone(timezone.utc)
            btn = SimpleNamespace(id=1, type=SimpleNamespace(value=3), data={'component_type': 2},
                                  guild_id=OFFICIAL_GUILD, user=SimpleNamespace(id=9, bot=False),
                                  created_at=utc)
            fc.interaction(btn)
            report = daily_report(today, state)
            self.assertEqual(report['bots']['assistant']['buttons'], 1)
            self.assertEqual(report['bots']['chat']['coverage'], 'unavailable')
            self.assertEqual(report['combined']['coverage'], 'unavailable')
