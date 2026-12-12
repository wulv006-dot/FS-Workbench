import json
from pathlib import Path
import sys
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'source'))

from fc_pricing_v3 import api, runtime, scheduler
from fc_pricing_v3.competitor_offers import POLICY


class ManualCurveCycle(TestCase):
    def setUp(self):
        from test_curve_runtime_v6 import CurveRuntime
        from test_margin_band_v6 import MarginBandWeekly

        fixture = CurveRuntime()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.addCleanup(fixture.tearDown)
        fixture.prepare()
        self.db = fixture.db
        self.now = datetime(2026, 12, 12, 2, 44, tzinfo=timezone.utc)
        self.plan = self.db.active_plan()
        self.plan.update(mode='smart', write_protocol='fc27_curve_v6', smart_strategy_version='market-anchor-v1',
                         resources=['base:PS'], parameters=dict(MarginBandWeekly().config(), competitor_policy=POLICY))
        self.db.put('pricing_plans', 'plan', self.plan)
        from contextlib import ExitStack
        stack = ExitStack()
        self.addCleanup(stack.close)
        for module in (api, scheduler):
            stack.enter_context(patch.object(module, 'ledger', return_value=self.db))
            stack.enter_context(patch.object(module, 'clock', side_effect=lambda: self.now))
        stack.enter_context(patch.object(scheduler, 'ROOT', fixture.root))
        stack.enter_context(patch.object(scheduler, 'yesterday_es_ready', return_value=True))
        stack.enter_context(patch('automation_policy.load_policy', return_value=dict(
            system_enabled=True, mode='auto', revision=7, interval_minutes=60)))
        self.jobs = []
        fixture.worker.save_job = lambda job: (fixture.root/'jobs'/(job['job_id']+'.json')).write_text(json.dumps(job))

        def collect(job):
            self.jobs.append(job)
            run = job['job_id']
            result = runtime.calculate_curve_cycle(self.db, dict(run_id=run), self.plan, job['request'], self.now)
            (fixture.root/'quotes'/(run+'.json')).write_text(json.dumps(dict(result=result)))
            return dict(run_id=run)
        fixture.worker.collect_quote = collect

    def submit(self, key='first', **options):
        return api.post('execute', dict(request_key=key, plan_id='plan', **options), 'wulv')

    def run_cycle(self, receipt):
        with self.db.connect() as conn:
            job = dict(conn.execute('SELECT * FROM durable_jobs WHERE id=?', (receipt['job_key'],)).fetchone())
        scheduler.run_job(job)
        with self.db.connect() as conn:
            return json.loads(conn.execute('SELECT body FROM durable_jobs WHERE id=?', (job['id'],)).fetchone()[0])

    def test_plan_changed_during_collection_cannot_dispatch_a_new_revision(self):
        from unittest.mock import Mock
        import fc27_cloud_worker as worker

        def changed(job):
            run = job['job_id']
            result = dict(status='READY', decision_receipt=dict(plan_id='plan', revision=5))
            (runtime.ROOT/'quotes'/(run+'.json')).write_text(json.dumps(dict(result=result)))
            return dict(run_id=run)
        worker.collect_quote = changed
        with patch.object(scheduler, 'execute_run', Mock(return_value=dict(status='UNKNOWN'))) as send:
            body = self.run_cycle(self.submit())
        send.assert_not_called()
        self.assertEqual(body['result']['status'], 'superseded')

    def test_slow_manual_keeps_collection_lane_and_preserves_quarter_past_job(self):
        from concurrent.futures import Future
        from unittest.mock import Mock

        self.now = self.now.replace(hour=3, minute=9)
        started = (self.now - timedelta(days=1)).isoformat()
        self.plan.update(starts_at=started, smart_started_at=started)
        self.db.put('pricing_plans', 'plan', self.plan)
        manual = self.submit()
        collection = Mock()
        executors = {lane: Mock() for lane in ('control', 'observation', 'outcomes')}
        executors['collection'] = collection
        running = {}
        pending = Future()
        collection.submit.return_value = pending
        with patch.object(scheduler, 'export_shadow_snapshot'), patch.object(runtime, 'write_json'):
            scheduler.tick(executors, running)
            self.assertEqual(collection.submit.call_args.args[1]['id'], manual['job_key'])
            self.now += timedelta(minutes=6)
            scheduler.tick(executors, running)
            collection.submit.assert_called_once()
            expected = 'cycle:plan:' + str(int(self.now.timestamp())) + ':r0'
            with self.db.connect() as conn:
                self.assertEqual(conn.execute('SELECT state FROM durable_jobs WHERE id=?', (expected,)).fetchone()[0], 'queued')
                conn.execute("UPDATE durable_jobs SET state='done' WHERE id=?", (manual['job_key'],))
            pending.set_result(None)
            self.now += timedelta(minutes=4)
            scheduler.tick(executors, running)
            self.assertEqual(collection.submit.call_args.args[1]['id'], expected)

    def test_conflicts_rejected_at_submission_and_if_queue_crosses_window(self):
        accepted = self.submit()
        self.now = self.now.replace(hour=3, minute=10)
        for minute in (10, 15, 17):
            self.now = self.now.replace(minute=minute)
            with self.assertRaisesRegex(ValueError, 'pricing_natural_cycle_window'):
                self.submit('conflict')
            self.assertEqual(self.submit(), accepted)
        self.assertEqual(self.run_cycle(accepted)['result']['status'], 'pricing_natural_cycle_window')
        self.assertFalse(self.jobs)
        self.now = self.now.replace(minute=18)
        self.db.enqueue('cycle', 'natural', self.now, dict(plan_id='plan', revision=4))
        with self.db.connect() as conn:
            conn.execute("UPDATE durable_jobs SET state='running' WHERE id='natural'")
        with self.assertRaisesRegex(ValueError, 'pricing_natural_cycle_busy'):
            self.submit('conflict')

    def test_manual_requires_an_actor_and_rejects_unrecognized_execution_options(self):
        with self.assertRaisesRegex(ValueError, 'pricing_manual_actor_required'):
            api.post('execute', dict(request_key='blank', plan_id='plan'), '')
        with self.assertRaisesRegex(ValueError, 'pricing_execute_fields_invalid'):
            self.submit('override', explicit_prices={'PS': '0.01'})

    def test_slot_dedup_tracks_revision_and_never_returns_another_operators_job(self):
        accepted = self.submit()
        with self.assertRaisesRegex(ValueError, 'pricing_manual_slot_taken'):
            api.post('execute', dict(request_key='second', plan_id='plan'), 'other')
        self.assertIsNone(api.manual_execution_progress(self.db, [], actor='other'))
        self.assertTrue(self.submit('duplicate')['deduplicated'])
        self.plan['revision'] += 1
        with self.db.transaction() as conn:
            self.db.put('pricing_plans', 'plan', self.plan, conn)
            conn.execute('UPDATE plan_ownership SET revision=5')
        self.assertEqual(self.run_cycle(accepted)['result']['status'], 'superseded')
        self.assertFalse(self.jobs)
        self.assertNotEqual(self.submit('updated')['job_key'], accepted['job_key'])

    def test_different_keys_share_one_manual_job_per_natural_interval(self):
        accepted = self.submit()
        self.assertEqual(self.submit('again')['job_key'], accepted['job_key'])
        self.run_cycle(accepted)
        self.now += timedelta(minutes=20)
        self.assertEqual(self.submit('third')['status'], 'done')
        self.now += timedelta(minutes=16)
        self.assertEqual(self.submit('again')['job_key'], accepted['job_key'])
        self.assertNotEqual(self.submit('next')['job_key'], accepted['job_key'])
        with self.assertRaisesRegex(ValueError, 'pricing_execute_payload_conflict'):
            self.submit('again', observe_only=True)

    def test_observe_cannot_authorize_or_consume_the_formal_slot(self):
        with self.assertRaisesRegex(ValueError, 'pricing_observe_only_invalid'):
            self.submit('bad', observe_only='false')
        observe = self.submit('look', observe_only=True)
        body = self.run_cycle(observe)
        self.assertEqual(body['result']['status'], 'PROOF_INCOMPLETE')
        self.assertEqual(api.manual_execution_progress(self.db, [])['phase'], 'observe_only')
        job, = self.jobs
        record = self.db.get('strategy_decisions', job['job_id'])
        self.assertTrue(record['observe_only'])
        self.assertFalse(record['curve_selection']['PS']['margin_band']['decision_round']['is_decision_round'])
        self.assertNotEqual(self.submit()['job_key'], observe['job_key'])
        self.assertEqual(self.db.all('operations'), [])

    def test_manual_waits_for_yesterdays_shared_export_before_collection(self):
        accepted = self.submit()
        with patch.object(scheduler, 'yesterday_es_ready', return_value=False):
            body = self.run_cycle(accepted)
        self.assertEqual(body['deferred_reason'], scheduler.WAITING_FOR_ES)
        self.assertFalse(self.jobs)
        self.assertEqual(self.submit()['job_key'], accepted['job_key'])

    def test_midnight_hold_ends_after_refresh_even_without_a_scheduled_midnight_slot(self):
        at = self.now.replace(hour=16)
        for minute, expected in ((9, False), (18, True), (44, True)):
            with self.subTest(minute=minute):
                decision = runtime.margin_band_round(at.replace(minute=minute), [2, 6, 9, 13, 17, 21],
                                                     manual=True, automatic=False)
                self.assertEqual(decision['is_decision_round'], expected)
        self.assertFalse(runtime.margin_band_round(at, [2, 6])['is_decision_round'])
        self.assertFalse(runtime.margin_band_round(at - timedelta(hours=1), [2, 6], manual=True,
                                                  evaluated_at=at.replace(minute=4))['is_decision_round'])

    def test_manual_cost_history_is_available_without_consuming_the_scheduled_decision(self):
        self.now = self.now.replace(hour=5)
        self.run_cycle(self.submit())
        history = runtime._margin_band_history(self.db, 'plan')['PS']
        self.assertEqual(len(history), 1)
        self.assertTrue(runtime.margin_band_round(self.now, [13], history)['is_decision_round'])

    def test_manual_decides_outside_schedule_but_missing_proof_still_blocks(self):
        body = self.run_cycle(self.submit())
        self.assertEqual(body['result']['status'], 'PROOF_INCOMPLETE', body)
        job, = self.jobs
        record = self.db.get('strategy_decisions', job['job_id'])
        decision = record['curve_selection']['PS']['margin_band']['decision_round']
        self.assertTrue(decision['is_decision_round'])
        self.assertFalse(decision['retry'])
        self.assertEqual(record['trigger'], 'manual')
        self.assertFalse(record['automatic_curve_round'])
        self.assertEqual(job['actor'], 'wulv')
        self.assertNotIn('last_cycle_at', self.db.active_plan())
        self.assertEqual(self.db.all('operations'), [])
