from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))
import coins_pricing_parameters as card


class PricingParameterTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / 'control.sqlite3'
        self.switch = self.db.with_name('switch.json')
        self.switch.write_text('{"PS":"shadow","PC":"off","XBOX":"live"}')
        self.now = datetime.fromisoformat('2026-12-09T03:00:00+00:00')
        platforms = ('PS', 'PC', 'XBOX')
        resources = ['base:' + platform for platform in platforms]
        bands = dict(small=dict(p='.09', u='0', p_low='-.06'), large=dict(p='.14', u='.03', p_low='-.10'))
        guard = dict(start_day='2026-11-19', last_redeem_day='2026-12-03', max_absorb='.032')
        self.plan = dict(plan_id='current', revision=4, generation='gen', state='ACTIVE',
                         write_protocol='fc27_curve_v6', smart_strategy_version='market-anchor-v1', resources=resources,
                         actor='original-owner', created_at='2026-10-01T01:00:00+00:00',
                         starts_at='2026-10-01T01:00:00+00:00', ends_at=None,
                         parameters=dict(market_anchor={p:bands for p in platforms}, margin_band={
                             'PS':{'target':'.30'}, 'PC':{'target':'.31'}, 'XBOX':{'target':'.32'},
                             'schedule_hours':[2, 11], 'promotion_guard':guard}))
        self.receipt = dict(after=self.plan, actor='reviser', snapshot_id='proposal')
        self.proposal = dict(plan_id='current', proposal_id='proposal', platform='PC', week_start='2026-12-07',
                             status='CONFIRMED', rule='raise_target', created_at='2026-12-07T00:30:00+08:00',
                             confirmed_revision=4, confirmed_by='reviser', confirmed_at='2026-12-08T02:30:00+08:00')
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('CREATE TABLE plan_ownership(resource, plan_id, revision, generation)')
            db.executemany('INSERT INTO plan_ownership VALUES (?, ?, ?, ?)', [(r,'current',4,'gen') for r in resources])
            for table in ('pricing_plans', 'metadata', 'ladder_proposals', 'durable_jobs'):
                db.execute('CREATE TABLE ' + table + ' (id TEXT PRIMARY KEY, body TEXT)')
            db.execute('INSERT INTO pricing_plans VALUES (?,?)', ('current', json.dumps(self.plan)))
            db.execute('INSERT INTO pricing_plans VALUES (?,?)', ('retired', '{"state":"RETIRED"}'))
            db.execute('INSERT INTO metadata VALUES (?,?)', ('curve-strategy-revision:current:3', json.dumps(self.receipt)))
            db.execute('INSERT INTO metadata VALUES (?,?)', ('weekly-ladder-control:current', '{"automatic":true}'))
            db.execute('INSERT INTO metadata VALUES (?,?)', ('generation', '{"id":"gen"}'))
            db.execute('INSERT INTO ladder_proposals VALUES (?,?)', ('proposal', json.dumps(self.proposal)))
            db.commit()

    def read(self, actor='manager'):
        return card.get({'mode':['coins-pricing-parameters']}, actor, lambda who: who == 'manager',
                        database=self.db, switches=self.switch, now=self.now)

    def test_card_reads_owned_revision_and_effective_terms_in_one_readonly_transaction(self):
        original = self.db.read_bytes()
        connections, statements = [], []
        connect = sqlite3.connect
        def observe(database, **kwargs):
            self.assertEqual(database, self.db.as_uri() + '?mode=ro')
            self.assertIs(kwargs['uri'], True)
            db = connect(database, **kwargs)
            connections.append(database)
            db.set_trace_callback(statements.append)
            return db
        with patch.object(sqlite3, 'connect', side_effect=observe):
            status, result = self.read()
        self.assertEqual(status, 200, result)
        self.assertEqual(result['plan_id'], 'current')
        self.assertEqual(result['revision'], 4)
        self.assertEqual(result['revised_by'], 'reviser')
        self.assertEqual(result['revised_at'], self.proposal['confirmed_at'])
        self.assertEqual(result['read_at'], self.now.isoformat())
        self.assertEqual({p:v['t'] for p,v in result['platforms'].items()}, {'PS':'.30','PC':'.31','XBOX':'.32'})
        pc = result['platforms']['PC']
        self.assertEqual(pc['small'], {'p':'.09', 'u':'0', 'p_low':'-.06'})
        self.assertEqual(pc['large'], {'p':'.14', 'u':'.03', 'p_low':'-.10'})
        self.assertEqual(pc['schedule_hours'], [2,11])
        self.assertEqual(pc['promotion_guard'], {'start_day':'2026-11-19','last_redeem_day':'2026-12-03','max_absorb':'.032'})
        self.assertTrue(result['weekly_ladder']['automatic'])
        self.assertEqual(result['weekly_ladder']['next_evaluation_at'], '2026-12-14T00:15:00+08:00')
        self.assertEqual(result['weekly_ladder']['last_action'][0]['status'], 'CONFIRMED')
        self.assertEqual(result['price_perception']['platforms'], {'PS':'shadow','PC':'off','XBOX':'live'})
        self.assertEqual(result['price_perception']['mtime'], datetime.fromtimestamp(self.switch.stat().st_mtime, timezone.utc).isoformat())
        self.assertEqual(self.db.read_bytes(), original)
        self.assertEqual(len(connections), 1)
        self.assertIn('BEGIN', statements)
        self.assertTrue(all(sql.split()[0] in ('BEGIN','SELECT') for sql in statements), statements)

    def test_missing_switch_is_unknown_and_invalid_switch_is_visible(self):
        self.switch.unlink()
        status, result = self.read()
        self.assertEqual(status, 200)
        self.assertEqual(result['price_perception'], {'mtime':None, 'platforms':dict.fromkeys(('PS','PC','XBOX'), 'unknown')})
        self.switch.write_text('{"PS":')
        self.assertEqual(self.read(), (503, {'error':'pricing_switch_invalid'}))

    def test_denied_before_io_and_missing_database_is_never_created(self):
        self.db.unlink()
        self.assertEqual(self.read('member'), (403, {'error':'admin_required'}))
        self.assertEqual(self.read(), (503, {'error':'pricing_database_unavailable'}))
        self.assertFalse(self.db.exists())

    def test_malformed_plan_and_partial_ownership_do_not_return_a_card(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE plan_ownership SET revision=3 WHERE resource='base:PC'")
            db.commit()
            self.assertEqual(self.read(), (503, {'error':'three_platform_owner_unavailable'}))
            db.execute("UPDATE plan_ownership SET revision=4")
            db.execute("UPDATE pricing_plans SET body='{' WHERE id='current'")
            db.commit()
        self.assertEqual(self.read(), (503, {'error':'pricing_source_invalid'}))

    def test_manual_revision_time_without_receipt_timestamp_is_unknown(self):
        self.receipt['snapshot_id'] = 'collection-snapshot'
        del self.plan['parameters']['margin_band']['promotion_guard']['max_absorb']
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('UPDATE metadata SET body=? WHERE id=?', (json.dumps(self.receipt), 'curve-strategy-revision:current:3'))
            db.execute('UPDATE pricing_plans SET body=? WHERE id=?', (json.dumps(self.plan), 'current'))
            db.commit()
        status, result = self.read()
        self.assertEqual(status, 200)
        self.assertIsNone(result['revised_at'])
        self.assertEqual(result['revised_by'], 'reviser')
        self.assertEqual(result['platforms']['PS']['promotion_guard']['max_absorb'], '0.045')

    def test_owned_rows_from_retired_or_missing_generation_are_unavailable(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("UPDATE metadata SET body=? WHERE id='generation'", ('{"id":"replacement"}',))
            db.commit()
            self.assertEqual(self.read(), (503, {'error':'pricing_generation_retired'}))
            db.execute("DELETE FROM metadata WHERE id='generation'")
            db.commit()
            self.assertEqual(self.read(), (503, {'error':'pricing_generation_unavailable'}))

    def test_current_plan_must_be_inside_its_effective_window(self):
        with closing(sqlite3.connect(self.db)) as db:
            for start, end, status in (
                    ('2026-12-09T11:00:01+08:00', None, 503),
                    ('2026-12-09T11:00:00+08:00', '2026-12-09T11:00:01+08:00', 200),
                    ('2026-10-01T00:00:00+00:00', '2026-12-09T11:00:00+08:00', 503)):
                plan = dict(self.plan, starts_at=start, ends_at=end)
                db.execute('UPDATE pricing_plans SET body=? WHERE id=?', (json.dumps(plan), 'current'))
                db.commit()
                with self.subTest(start=start, end=end):
                    self.assertEqual(self.read()[0], status)
