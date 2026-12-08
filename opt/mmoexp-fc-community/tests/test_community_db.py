from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from community_db import connect
from community import CommunityStore
from match_rewards import RewardStore
from news_feed import NewsStore
from quote_relay import RelayStore


class CommunityDatabaseTests(unittest.TestCase):
    def test_wal_migrates_existing_files_and_settings_survive_new_connections(self):
        constructors = (lambda path: CommunityStore(path, []), RewardStore, NewsStore,
                        lambda path: RelayStore(path, {1: 'sbc'}, 1))
        with tempfile.TemporaryDirectory() as directory:
            for i, construct in enumerate(constructors):
                with self.subTest(store=i):
                    path = Path(directory) / f'{i}.sqlite3'
                    with closing(sqlite3.connect(path)) as original, original:
                        original.execute('CREATE TABLE prior (n INTEGER)')
                        original.execute('INSERT INTO prior VALUES (42)')
                    construct(path)
                    with closing(connect(path)) as writer, closing(connect(path)) as reader:
                        self.assertEqual(writer.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
                        self.assertEqual(writer.execute('PRAGMA synchronous').fetchone()[0], 1)
                        self.assertEqual(writer.execute('PRAGMA busy_timeout').fetchone()[0], 5000)
                        writer.execute('BEGIN IMMEDIATE')
                        writer.execute('UPDATE prior SET n=43')
                        self.assertEqual(reader.execute('SELECT n FROM prior').fetchone()[0], 42)
                        writer.commit()
                        self.assertEqual(reader.execute('SELECT n FROM prior').fetchone()[0], 43)
