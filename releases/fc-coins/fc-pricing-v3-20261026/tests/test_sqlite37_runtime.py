"""Exercise mutable V3 rows on the server's SQLite 3.7 SQL subset."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path.insert(0, str(SOURCE))
from fc_pricing_v3.ledger import Ledger, operations_index_ready


class Sqlite37RuntimeTest(unittest.TestCase):
    def test_legacy_operations_upgrade_and_atomic_projection(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'control.sqlite3'
            legacy = {'status': 'UNKNOWN', 'plan_id': 'old-plan', 'bundle': {'write_protocol': 'fc27_curve_v6'}}
            with closing(sqlite3.connect(str(path))) as conn, conn:
                conn.execute('CREATE TABLE operations(id TEXT PRIMARY KEY, body TEXT NOT NULL)')
                conn.execute('INSERT INTO operations(id,body) VALUES (?,?)', ('legacy', json.dumps(legacy)))
                self.assertFalse(operations_index_ready(conn))

            db = Ledger(path)
            with db.connect() as conn:
                self.assertTrue(operations_index_ready(conn))
                self.assertEqual(conn.execute('PRAGMA journal_mode').fetchone()[0], 'wal')
                self.assertEqual(tuple(conn.execute(
                    'SELECT rowid,status,plan_id,write_protocol,completed_at FROM operations').fetchone()),
                    (1, 'UNKNOWN', 'old-plan', 'fc27_curve_v6', None))
                indexes = {row[1] for row in conn.execute('PRAGMA index_list(operations)')}
                self.assertTrue({'idx_operations_status', 'idx_operations_protocol_completed'} <= indexes)
                self.assertEqual([row[2] for row in conn.execute('PRAGMA index_info(idx_durable_jobs_state_due_kind)')],
                                 ['state', 'due_at', 'kind'])
            self.assertEqual(db.get('operations', 'legacy'), legacy)

            completed = dict(legacy, status='COMPLETED', plan_id='live-plan', bundle={},
                             completed_at='2026-12-08T00:00:00+00:00')
            with db.transaction() as conn:
                db.put('operations', 'legacy', completed, conn)
                db.put('operations', 'new', dict(legacy, status='PREPARED'), conn)
                for raw, status, plan_id, protocol, completed_at in conn.execute(
                        'SELECT body,status,plan_id,write_protocol,completed_at FROM operations'):
                    payload = json.loads(raw)
                    self.assertEqual((status, plan_id, protocol, completed_at),
                                     (payload['status'], payload['plan_id'], payload['bundle'].get('write_protocol'),
                                      payload.get('completed_at')))
                self.assertEqual(conn.execute("SELECT rowid FROM operations WHERE id='legacy'").fetchone()[0], 1)
                conn.execute('INSERT INTO operations(id,body) VALUES (?,?)', ('old-writer', json.dumps(legacy)))
                self.assertFalse(operations_index_ready(conn))

            db = Ledger(path)
            with db.connect() as conn:
                self.assertTrue(operations_index_ready(conn))
                self.assertEqual(conn.execute("SELECT status FROM operations WHERE id='old-writer'").fetchone()[0],
                                 'UNKNOWN')
            self.assertEqual(db.get('operations', 'legacy'), completed)

    def test_generation_plan_assignment_and_rowid_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            db = Ledger(Path(temporary) / 'control.sqlite3')
            db.activate_generation('test-generation', [])
            db.put('metadata', 'sample', {'value': 1})
            with db.connect() as conn:
                before = conn.execute("SELECT rowid FROM metadata WHERE id='sample'").fetchone()[0]
            db.put('metadata', 'sample', {'value': 2})
            with db.connect() as conn:
                after = conn.execute("SELECT rowid FROM metadata WHERE id='sample'").fetchone()[0]
            self.assertEqual(before, after)
            self.assertEqual(db.get('metadata', 'sample')['value'], 2)
            plan = db.create_plan('daily', ['base:console'],
                                  {'base_prices': {'console': '8', 'pc': '8'}, 'region_coefficients': {}},
                                  daily_budget='9')
            active = db.activate_plan(plan['plan_id'])
            self.assertEqual(active['state'], 'ACTIVE')
            candidates = [{'action': {'base_prices': {'console': '8', 'pc': '8'},
                                      'region_coefficients': {}},
                           'score': {'objective': '1', 'revenue': '1'}, 'control': True}]
            first = db.assignment(active, candidates)
            self.assertEqual(db.assignment(active, candidates)['assignment_id'], first['assignment_id'])


if __name__ == '__main__':
    unittest.main()
