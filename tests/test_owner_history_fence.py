"""Exercise the owner-history publisher against the two durable conversation lanes."""
from contextlib import closing, ExitStack, nullcontext
import hashlib
import importlib.util
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

import test_owner_history_knowledge as history_fixture


class OwnerHistoryFence(unittest.TestCase):
    def setUp(self):
        fixture = history_fixture.OwnerHistory()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.root = fixture.root / 'host'
        self.stage = fixture.stage
        self.manifest = fixture.prepare()['manifest']
        self.manifest['releaseReady'] = True
        self.raw = json.dumps(self.manifest).encode()
        self.approved_sha = hashlib.sha256(self.raw).hexdigest()
        (self.stage / 'approved-manifest.json').write_bytes(self.raw)
        spec = importlib.util.spec_from_file_location('staged_knowledge_publisher', self.stage / 'release.py')
        publisher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(publisher)
        self.base = publisher.load_base()
        for name, tables in (
            ('conversations/conversations.db', ('turns',)),
            ('pricing-reviews/conversations.db', ('turns',)),
            ('tasks.sqlite3', ('tasks', 'requests', 'learning_events')),
            ('customer-tracking/tracking.db', ('scan_jobs', 'milestones')),
        ):
            path = self.database(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(path)) as db:
                for table in tables:
                    db.execute('CREATE TABLE ' + table + ' (state TEXT)')
                db.commit()

    def database(self, name):
        return self.root / 'var/lib/fs-hermes-fc/fs' / name

    def test_active_turns_unknown_dispatch_and_tasks_refuse_until_finished(self):
        for name, table, states in (
            ('conversations/conversations.db', 'turns', ('running', 'dispatch_unknown')),
            ('pricing-reviews/conversations.db', 'turns',
             ('preparing', 'dispatch_unknown', 'queued', 'running', 'stopping', 'unexpected', None)),
            ('tasks.sqlite3', 'tasks', ('QUEUED', 'DISPATCH_UNKNOWN', 'RUNNING', 'VALIDATING', 'NEEDS_RECONCILE', 'unknown', None)),
        ):
            with closing(sqlite3.connect(self.database(name))) as db:
                for state in states:
                    with self.subTest(store=name, state=state):
                        db.execute('INSERT INTO ' + table + ' VALUES (?)', (state,))
                        db.commit()
                        with self.assertRaisesRegex(ValueError, 'active_'):
                            self.base.hermes_quiescent(self.root)
                        self.assertEqual(db.execute('SELECT state FROM ' + table).fetchall(), [(state,)])
                        db.execute('DELETE FROM ' + table)
                        db.commit()
        with closing(sqlite3.connect(self.database('pricing-reviews/conversations.db'))) as db:
            db.executemany('INSERT INTO turns VALUES (?)',
                           [(state,) for state in ('completed', 'cancelled', 'failed', 'interrupted')])
            db.commit()
        self.base.hermes_quiescent(self.root)

    def test_material_cancel_requires_the_worker_to_acknowledge(self):
        from pilot import TaskStore, TERMINAL
        path = self.database('tasks.sqlite3')
        with closing(sqlite3.connect(path)) as db:
            # Replace the one-column test table with the real task state machine's schema.
            db.execute('DROP TABLE tasks')
        store = TaskStore(path)
        task = store.create('wulv', dict(period={'start': '2026-10-05', 'end_exclusive': '2026-10-12',
                                                 'timezone': 'Asia/Shanghai'}, snapshot_id='snapshot',
                                         template_version='template', knowledge_version='knowledge', budget_policy_id='budget'))
        store.reserve_dispatch(task['id'], task['owner'], 'lease')
        task = store.change(store.get(task['id'], task['owner']), 'RUNNING')
        for state in ('RUNNING', 'CANCEL_REQUESTED'):
            with self.subTest(state=state):
                if state == 'CANCEL_REQUESTED':
                    task = store.change(task, state)
                with self.assertRaisesRegex(ValueError, 'active_or_unknown_material_task'):
                    self.base.hermes_quiescent(self.root)
        task = store.change(task, 'CANCELLED')
        self.assertEqual(task['state'], 'CANCELLED')
        self.base.hermes_quiescent(self.root)
        with store.db() as db:
            for state in TERMINAL:
                with self.subTest(terminal=state):
                    db.execute('UPDATE tasks SET state=? WHERE id=?', (state, task['id']))
                    db.commit()
                    self.base.hermes_quiescent(self.root)

    def test_missing_store_or_unknown_schema_refuses_without_creating_it(self):
        path = self.database('pricing-reviews/conversations.db')
        path.unlink()
        with self.assertRaises(sqlite3.OperationalError):
            self.base.hermes_quiescent(self.root)
        self.assertFalse(path.exists())
        with closing(sqlite3.connect(path)) as db:
            db.execute('CREATE TABLE other (state TEXT)')
        with self.assertRaisesRegex(sqlite3.OperationalError, 'no such table'):
            self.base.hermes_quiescent(self.root)

    def test_apply_and_rollback_both_use_the_original_admission_fence_before_replacement(self):
        with closing(sqlite3.connect(self.database('pricing-reviews/conversations.db'))) as db:
            db.execute("INSERT INTO turns VALUES ('running')")
            db.commit()
        backup = self.root / 'old-operation'
        backup.mkdir()
        (backup / 'journal.json').write_text(json.dumps({'manifest': self.manifest}), encoding='utf-8')
        self.assertEqual(self.base.hermes_admission_fence.__name__, 'hermes_admission_fence')
        with ExitStack() as stack:
            # Leave the kernel lock and SQLite BEGIN IMMEDIATE in place on the Linux CI runner.
            # Windows uses the same frozen apply/rollback entry points and real SQLite idle queries.
            if os.name == 'nt':
                stack.enter_context(patch.object(self.base, 'HermesAdmissionFence', side_effect=self.base.hermes_quiescent))
            for name in ('locks', 'live_lock'):
                stack.enter_context(patch.object(self.base, name, side_effect=lambda *args: nullcontext()))
            stack.enter_context(patch.object(self.base, 'validate', return_value=self.manifest['files']))
            stack.enter_context(patch.object(self.base, 'rollback_credentials'))
            write = stack.enter_context(patch.object(self.base, 'atomic', side_effect=AssertionError('unexpected write')))
            restart = stack.enter_context(patch.object(self.base, 'restart_for', side_effect=AssertionError('unexpected restart')))
            with self.assertRaisesRegex(ValueError, 'active_or_unknown_material_task'):
                self.base.apply(self.manifest, self.stage, self.approved_sha, self.raw, 'nav-20261202T000000Z', self.root)
            with self.assertRaisesRegex(ValueError, 'active_or_unknown_material_task'):
                self.base.rollback(backup, self.approved_sha, self.root)
            write.assert_not_called()
            restart.assert_not_called()

        if os.name == 'posix':
            from cache_retention import maintenance_reader
            fs_root = self.database('tasks.sqlite3').parent
            with closing(sqlite3.connect(self.database('pricing-reviews/conversations.db'))) as db:
                db.execute("UPDATE turns SET state='completed'")
                db.commit()
            # A new conversation cannot slip in after the idle read. A turn already
            # entering admission wins the lock and the publisher must defer.
            with self.base.hermes_admission_fence(self.manifest, self.root):
                with self.assertRaises(BlockingIOError), maintenance_reader(fs_root, session=True):
                    self.fail('turn entered during release')
            with maintenance_reader(fs_root, session=True):
                with self.assertRaises(BlockingIOError), self.base.hermes_admission_fence(self.manifest, self.root):
                    self.fail('release entered during admission')
