"""Weekly business epochs: invented facts, actual SQLite, no live Admin or services."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE/'source'), str(BASE.parent/'customer-segments-20261124/source')]
from user_contract import checked_query, stamp
from user_query import Service
from user_store import Store
from user_http import get
import user_weekly as weekly
import user_customer_types as types
import user_jobs as jobs
import shared_es_facts as facts

FRIDAY = stamp('2026-10-30T21:18:00+08:00')
MONDAY = stamp('2026-11-02T04:18:00+08:00')
OLD = stamp('2026-10-26')


def row(n, day='2026-10-21', paid='1'):
    return dict(id=n, order_no='weekly-fixture-'+str(n), paytime=day, email='p%s@example.test'%n,
                uid=0, gid='1327', site_id='266', pay_status=paid, status='11')


class Dates(unittest.TestCase):
    def test_calendar_review_uses_current_and_previous_two_months(self):
        for cutoff, expected in [('2027-01-25', '2026-11-01'), ('2028-03-27', '2028-01-01'),
                                 ('2026-08-31', '2026-06-01'), ('2026-11-02', '2026-09-01')]:
            self.assertEqual(weekly.calendar_review_start(stamp(cutoff)), stamp(expected))

    def test_monday_and_shared_timer_window_use_beijing_time(self):
        self.assertEqual(weekly.monday(stamp('2026-11-01T23:59:59+08:00')), OLD)
        self.assertEqual(weekly.monday(MONDAY), stamp('2026-11-02'))
        for time, expected in [('04:17', False), ('04:18', True), ('04:48', True), ('05:00', False)]:
            self.assertEqual(weekly.window(stamp('2026-11-02T'+time+':00+08:00')), expected)

    def test_weekly_cutoff_rejects_newer_end_and_does_not_drift_current_observation(self):
        config = json.loads((BASE/'source/user_config.json').read_text('utf-8'))
        config['weekly_data_cutoff'] = OLD.isoformat()
        query = checked_query(dict(start='2026-10-19'), config, FRIDAY)
        self.assertEqual(query['end_exclusive'], OLD.isoformat())
        current = checked_query(dict(start='2026-10-19', end_exclusive=OLD.isoformat(), state_basis='current'), config, FRIDAY)
        self.assertEqual(stamp(current['as_of']).date().isoformat(), '2026-10-25')
        with self.assertRaisesRegex(ValueError, 'period_after_published_data'):
            checked_query(dict(start='2026-10-19', end_exclusive='2026-10-30', state_basis='period_end'), config, FRIDAY)



class WeeklyFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.config = json.loads((BASE/'source/user_config.json').read_text('utf-8'))
        self.config.update(snapshot_storage='recipe-v1', update_cadence='weekly-v1')
        self.store = Store(Path(self.tmp.name)/'private', b'x'*32, self.config)
        self.rows = [row(1), row(2, '2026-10-24')]
        self.store.replace_window('266', '2026-01-01', '2026-10-30', self.rows, FRIDAY.isoformat())
        self.flags = {hashlib.sha256(r['order_no'].encode()).hexdigest(): 'new' for r in self.rows}
        self.flag_info = dict(status='complete', source='fixture ES', sourceVersion='fixture-v1', files=1)
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(types, 'read_pinned_flags', side_effect=lambda *a, **k: (dict(self.flags), dict(self.flag_info))))
        self.stack.enter_context(patch.object(types, 'manifest_inventory', return_value=[]))
        legacy = Service(self.store, lambda *_: True, clock=lambda: OLD,
                         customer_type_reader=lambda q: (dict(self.flags), dict(self.flag_info)), weekly_publication=False)
        public = legacy.query(dict(start='2026-10-19'), 'admin')
        self.publication = weekly.from_snapshot(self.store, public['snapshot_id'], OLD, [], FRIDAY.isoformat())
        weekly.write_publication(self.store, self.publication, None)
        weekly.record_state(self.store, dict(contract='fs-users-weekly-work-v1', cutoff=OLD.isoformat(), phase='complete'))
        self.allowed = True
        self.service = Service(self.store, lambda u, q, p: self.allowed and (u == 'admin' or u == 'reader' and not p), clock=lambda: FRIDAY)
        self.addCleanup(lambda: self.service.private_cache_timer.cancel() if self.service.private_cache_timer else None)



class BuyerEvidence(WeeklyFixture):
    def evidence(self, buyer='buyer-opaque-A'):
        return {hashlib.sha256(r['order_no'].encode()).hexdigest(): dict(buyer_id=buyer, uid='registered-9', status='verified') for r in self.rows}

    def enrich(self, values=None):
        return self.store.enrich_order_identities('2026-10-19', '2026-10-26', self.evidence() if values is None else values, 'a'*64)

    def test_exact_order_identity_is_private_versioned_and_idempotent(self):
        before=self.store.orders_at(self.publication['data_version'], self.store.find_email(self.rows[0]['email'], ['266']).pop())
        result=self.enrich()
        self.assertEqual(result['changed_rows'], 2)
        self.assertNotIn('buyer-opaque-A', json.dumps(result))
        self.assertEqual(self.enrich()['changed_rows'], 0)
        with self.store.db() as db:
            after=[dict(r) for r in db.execute('SELECT * FROM orders ORDER BY order_key')]
        self.assertEqual(json.loads(after[0]['body'])['es_identity']['buyer_id'], 'buyer-opaque-A')
        self.assertNotEqual(after[0]['customer_id'], after[1]['customer_id'])
        self.assertNotIn('es_identity', json.loads(before[0]['body']))
        old=self.store.orders_at(self.publication['data_version'], before[0]['customer_id'])
        self.assertEqual(old,before)

    def test_regular_refresh_preserves_es_evidence_and_original_identity(self):
        self.enrich()
        self.store.replace_window('266','2026-10-19','2026-10-26', self.rows, MONDAY.isoformat())
        with self.store.db() as db:
            body=json.loads(db.execute('SELECT body FROM orders ORDER BY order_key LIMIT 1').fetchone()[0])
        self.assertEqual(body['es_identity']['buyer_id'],'buyer-opaque-A')

    def test_ambiguous_order_number_across_sites_does_not_join(self):
        with self.store.db() as db:
            row=dict(db.execute('SELECT * FROM orders ORDER BY order_key LIMIT 1').fetchone())
            db.execute('INSERT INTO orders VALUES(?,?,?,?,?,?,?,?)', ('admin:999:'+self.rows[0]['order_no'],'999',row['gid'],row['customer_id'],row['paid_at'],row['valid'],row['body'],row['revision']))
        result=self.enrich()
        self.assertEqual(result['ambiguous_rows'],2)
        self.assertEqual(result['changed_rows'],1)

    def test_conflicting_buyer_replaces_evidence_with_explicit_conflict(self):
        self.enrich()
        result=self.enrich(self.evidence('buyer-opaque-B'))
        self.assertEqual(result['conflict_rows'],2)
        with self.store.db() as db:
            body=json.loads(db.execute('SELECT body FROM orders LIMIT 1').fetchone()[0])
        self.assertEqual(body['es_identity']['status'],'conflict')
        self.assertEqual(body['es_identity']['buyer_id'],'buyer-opaque-A')
        self.assertEqual(body['es_identity']['candidate_buyer_id'],'buyer-opaque-B')


class PublishedQueries(WeeklyFixture):
    def test_default_previous_complete_week_and_daily_start_choice(self):
        value = self.service.query({}, 'admin')
        self.assertEqual(value['query']['start'], '2026-10-19T00:00:00+08:00')
        self.assertEqual(value['query']['end_exclusive'], OLD.isoformat())
        self.assertEqual(value['observation_date'], '2026-10-25')
        chosen = self.service.query(dict(start='2026-10-22'), 'admin')
        self.assertEqual(chosen['metrics']['purchasers']['value'], 1)
        self.assertEqual(chosen['weekly_update']['data_through'], '2026-10-25')

    def test_clock_and_unpublished_fact_changes_do_not_change_week(self):
        before = self.service.query({}, 'admin')
        self.store.replace_window('266', '2026-01-01', '2026-10-30', [row(1, paid='2'), *self.rows[1:], row(3, '2026-10-23')], FRIDAY.isoformat())
        self.service.clock = lambda: stamp('2026-11-01T23:59:59+08:00'); self.service.cache.clear()
        after = self.service.query({}, 'admin')
        self.assertEqual(after, before)
        self.assertEqual(self.service.members(dict(snapshot_id=before['snapshot_id'], group='purchasers'), 'admin')['total'], 2)

    def test_cache_hit_does_not_replay_or_parse_exports_again(self):
        with patch.object(self.store, 'read_at', wraps=self.store.read_at) as replay, patch.object(types, 'read_pinned_flags', return_value=(self.flags, self.flag_info)) as flags:
            a = self.service.query({}, 'admin'); b = self.service.query({}, 'admin')
            self.assertEqual(a, b); self.assertEqual(replay.call_count, 1); self.assertEqual(flags.call_count, 1)

    def test_temporary_pinned_export_failure_recovers_without_clearing_week_cache(self):
        with patch.object(types, 'read_pinned_flags', side_effect=OSError('fixture temporary read failure')) as reader:
            failed = self.service.query({}, 'admin')
            self.assertEqual(failed['customer_type_source']['status'], 'unavailable')
            self.assertEqual(reader.call_count, 1)
        self.assertEqual(len(self.service.cache), 0)
        with patch.object(types, 'read_pinned_flags', return_value=(self.flags, self.flag_info)) as reader:
            recovered = self.service.query({}, 'admin')
            self.assertEqual(recovered['customer_type_source']['status'], 'complete')
            self.assertEqual(self.service.query({}, 'admin'), recovered)
            self.assertEqual(reader.call_count, 1)
        self.assertNotEqual(recovered['snapshot_id'], failed['snapshot_id'])
        self.assertEqual(self.service.query(dict(snapshot_id=failed['snapshot_id']), 'admin'), failed)

    def test_partial_pinned_export_is_rechecked_until_complete(self):
        partial = dict(self.flag_info, status='partial')
        with patch.object(types, 'read_pinned_flags', side_effect=[({}, partial), (self.flags, self.flag_info)]) as reader:
            self.assertEqual(self.service.query({}, 'admin')['customer_type_source']['status'], 'partial')
            self.assertEqual(self.service.query({}, 'admin')['customer_type_source']['status'], 'complete')
            self.assertEqual(reader.call_count, 2)

    def test_permission_rechecked_before_warm_cache_or_fact_replay(self):
        self.service.query({}, 'admin'); self.allowed = False
        with patch.object(self.store, 'read_at', wraps=self.store.read_at) as replay:
            with self.assertRaises(PermissionError):self.service.query({}, 'admin')
            replay.assert_not_called()

    def test_all_history_current_state_is_frozen_to_same_observation_date(self):
        value = self.service.query(dict(start='2026-10-01', end_exclusive=OLD.isoformat(), state_basis='current'), 'admin')
        self.assertEqual(value['observation_date'], '2026-10-25')
        self.service.clock = lambda: stamp('2026-11-01')
        self.assertEqual(self.service.query(dict(start='2026-10-01', end_exclusive=OLD.isoformat(), state_basis='current'), 'admin'), value)

    def test_old_snapshot_id_bypasses_new_week_date_defaults(self):
        old = Service(self.store, lambda *_: True, clock=lambda: FRIDAY, weekly_publication=False).query(dict(start='2026-10-01'), 'admin')
        self.assertEqual(self.service.query(dict(snapshot_id=old['snapshot_id']), 'admin'), old)

    def test_failed_cycle_catalog_exposes_gap_without_replacing_success(self):
        weekly.record_state(self.store, dict(contract='fs-users-weekly-work-v1', cutoff='2026-11-02T00:00:00+08:00', phase='windows', error='fixture_failure', retryable=False))
        info = self.service.catalog('admin')['weekly_update']
        self.assertEqual(info['data_through'], '2026-10-25'); self.assertFalse(info['pending']['retryable'])
        from user_tools import invoke
        value = invoke(self.service, 'admin', {})
        self.assertEqual(value['weekly_refresh_status']['error'], 'fixture_failure')
        self.assertEqual(value['weekly_update']['data_through'], '2026-10-25')

    def test_publication_corruption_and_stale_cas_refuse(self):
        with self.assertRaisesRegex(ValueError, 'weekly_publication_cas'):
            weekly.write_publication(self.store, self.publication, None)
        changed = deepcopy(self.publication); changed['data_version'] = '99999'
        with self.store.db() as db:db.execute('UPDATE meta SET value=? WHERE key=?', (json.dumps(changed), weekly.META))
        with self.assertRaisesRegex(ValueError, 'weekly_publication_integrity'):self.service.query({}, 'admin')


class Worker(WeeklyFixture):
    def setUp(self):
        super().setUp(); self.synced = []
        self.manual_backup = jobs.backup
        self.automatic_copy = self.stack.enter_context(patch.object(jobs, 'backup', side_effect=AssertionError('automatic full backup is retired')))
        def sync(store, site, start, end):
            self.synced.append((site, start, end))
            store.replace_window(site, start, end, [], MONDAY.isoformat())
            return dict(status='complete')
        self.sync = self.stack.enter_context(patch.object(jobs, 'synchronize_day', side_effect=sync))
        self.targeted = self.stack.enter_context(patch.object(jobs, 'targeted_refresh', return_value=dict(status='complete')))
        self.real_ensure_period = types.ensure_period
        self.ensure = self.stack.enter_context(patch.object(types, 'ensure_period', return_value=dict(status='complete')))
        self.compact = self.stack.enter_context(patch.object(types, 'compact_after_publication', create=True,
            side_effect=lambda *a,**k:dict(plan_sha256='c'*64,applied=bool(k.get('apply')),removed_manifests=1,removed_files=1)))
        self.stack.enter_context(patch.object(types, 'read_pinned_identities', return_value=({},dict(status='complete',sourceVersion='a'*64))))

    def wake(self, now=MONDAY, **kwargs):
        return weekly.wake(self.store.root, lambda: self.store, now, clock=lambda: 0, **kwargs)

    def test_daily_publication_advances_non_monday_and_reuses_same_day(self):
        now=stamp('2026-10-31T04:18:00+08:00')
        with patch.object(Service, 'query', side_effect=AssertionError('legacy calculation must not run')):
            value=self.wake(now,cadence='daily')
        self.assertEqual(value['status'],'complete')
        published=weekly.stored_publication(self.store)
        self.assertEqual(published['cutoff'],'2026-10-31T00:00:00+08:00')
        self.assertEqual(published['data_version'], self.store.revision())
        self.assertEqual(published['captured_at'], MONDAY.isoformat())
        self.assertEqual(published['coverage_context']['backfill_target_start'], self.config['history_backfill_start'])
        self.addCleanup(self.service.v4.jobs.pool.shutdown)
        with patch('user_query_v4.SEGMENTS_PATH', str(self.store.root/'segments.json')):
            status, summary = self.service.v4.get({}, 'admin')
        self.assertEqual(status, 200)
        self.assertEqual(summary['publication_id'], published['publication_id'])
        self.assertEqual(summary['data_version'], published['data_version'])
        self.assertEqual(weekly.public_info(published)['cadence'],'daily')
        self.assertEqual(weekly.public_info(published)['next_planned_update'],'2026-11-01T04:18:00+08:00')
        self.assertEqual([a for _,a,_ in self.synced if a>=OLD.isoformat()],['2026-10-30T00:00:00+08:00'])
        count=self.sync.call_count
        self.assertEqual(self.wake(now,cadence='daily')['status'],'reused')
        self.assertEqual(self.sync.call_count,count)
        self.assertEqual(weekly.checked(self.publication),self.publication)
        self.automatic_copy.assert_not_called()

    def test_daily_gap_before_later_complete_day_is_repaired(self):
        self.store.failed_window('266','2026-10-27','2026-10-28','fixture_failure')
        with self.store.db() as db:
            db.execute("DELETE FROM jobs WHERE site='266'")
        self.store.replace_window('266','2026-01-01','2026-10-27',[],FRIDAY.isoformat())
        self.store.replace_window('266','2026-10-28','2026-10-30',[],FRIDAY.isoformat())
        self.assertEqual(self.wake(stamp('2026-10-31T04:18:00+08:00'),cadence='daily')['status'],'complete')
        self.assertIn(('266','2026-10-27T00:00:00+08:00','2026-10-28T00:00:00+08:00'),self.synced)

    def test_daily_failed_day_keeps_previous_publication(self):
        self.sync.side_effect=TimeoutError('fixture source timeout')
        self.assertEqual(self.wake(stamp('2026-10-31T04:18:00+08:00'),cadence='daily')['status'],'deferred')
        self.assertEqual(weekly.stored_publication(self.store),self.publication)

    def test_daily_tick_resumes_flags_after_failed_es_export_is_repaired(self):
        now = stamp('2026-10-31T04:18:00+08:00')
        source_reason = 'es_export_manifest_invalid'
        self.ensure.side_effect = self.real_ensure_period
        es = SimpleNamespace(archived_dataset=Mock(side_effect=OSError('shared_archive_not_in_fixture')))
        with patch.dict(sys.modules, es_order_structure=es), \
                patch('shared_es_facts.fc_pricing_missing_days', return_value=[]), \
                patch.object(types, 'read_flags', return_value=({}, dict(status='partial'))) as read, \
                patch.object(types, 'closed_period_bundle',
                             return_value=dict(status='unavailable', reason=source_reason, retryable=False)) as export:
            first = self.wake(now, cadence='daily', shared_es=True)
            self.assertEqual(first['status'], 'deferred')
            failed = weekly.small_state(self.store.root)
            self.assertEqual(failed['phase'], 'flags')
            self.assertTrue(failed['retryable'])
            self.assertEqual(failed['source_reason'], source_reason)
            self.assertEqual(weekly.stored_publication(self.store), self.publication)
            synced = list(self.synced)

            read.return_value = ({}, dict(status='complete'))
            export.reset_mock()
            second = self.wake(now + timedelta(minutes=15), cadence='daily', shared_es=True)
            self.assertEqual(second['status'], 'complete')
            self.assertEqual(weekly.stored_publication(self.store)['cutoff'], failed['cutoff'])
            self.assertEqual(self.synced, synced)
            export.assert_not_called()

    def test_daily_tick_recovers_blocked_flags_from_archive_without_retrying_history(self):
        now = stamp('2026-10-31T04:18:00+08:00')
        self.ensure.side_effect = self.real_ensure_period
        with self.store.db() as db:
            facts.retain_pending(db, self.publication, '2026-10-19', '2026-10-26', '2026-10-19')
        history = facts.pending_publications(self.store)[0]
        facts.record_pending_error(self.store, history, dict(error='KeyError', retryable=False))
        history = facts.pending_publications(self.store)[0]

        with patch.object(facts, 'fc_pricing_missing_days', return_value=[]), \
                patch.object(types, 'read_flags', return_value=({}, dict(status='partial'))) as read, \
                patch.object(types, 'closed_period_bundle', return_value=dict(
                    status='unavailable', reason='es_response_contract')) as export, \
                patch.object(facts, 'complete_pending') as retry, \
                patch.object(facts, 'refresh_discounts_due') as discounts:
            first = self.wake(now, cadence='daily', shared_es=True)
            self.assertEqual(first['status'], 'requires_reconciliation')
            failed = weekly.small_state(self.store.root)
            self.assertEqual(failed['phase'], 'flags')
            self.assertFalse(failed['retryable'])
            self.assertEqual(failed['base_publication'], self.publication['publication_id'])
            self.assertEqual(weekly.stored_publication(self.store), self.publication)
            synced = list(self.synced)
            export.reset_mock()

            self.flag_info['status'] = 'partial'
            waiting = self.wake(now + timedelta(minutes=15), cadence='daily', shared_es=True)
            self.assertEqual(waiting['status'], 'requires_reconciliation')
            self.assertEqual(weekly.small_state(self.store.root), failed)

            read.return_value = ({}, dict(status='complete'))
            self.flag_info['status'] = 'complete'
            resumed = self.wake(stamp('2026-11-01T04:18:00+08:00'), cadence='daily', shared_es=True)
            self.assertEqual(resumed['status'], 'complete')
            self.assertEqual(weekly.small_state(self.store.root)['phase'], 'complete')
            published = weekly.stored_publication(self.store)
            self.assertEqual(published['cutoff'], failed['cutoff'])
            self.assertNotEqual(published['publication_id'], self.publication['publication_id'])
            self.assertEqual([item['pin']['publication_id'] for item in facts.pending_publications(self.store)],
                             [published['publication_id'], history['pin']['publication_id']])
            self.assertEqual(facts.pending_publications(self.store)[1], history)
            self.assertEqual(self.synced, synced)
            export.assert_not_called()
            retry.assert_not_called()
            discounts.assert_not_called()

    def test_daytime_recovery_is_bound_to_each_publication_and_never_exports(self):
        morning = stamp('2026-10-31T04:18:00+08:00')
        today = stamp('2026-11-01T10:00:00+08:00')
        self.wake(morning - timedelta(days=1), cadence='daily')
        base = weekly.stored_publication(self.store)['publication_id']
        options = dict(cadence='daily', shared_es=True)
        with patch.object(facts, 'fc_pricing_missing_days', return_value=[]), \
                patch.object(weekly, 'retry_shared_es') as retry, \
                patch.object(weekly, 'publish_yesterday_es') as export:
            self.ensure.side_effect = types.CustomerTypeSourceContractError('es_response_contract')
            self.assertEqual(self.wake(morning, **options)['status'], 'requires_reconciliation')
            original = weekly.small_state(self.store.root)
            self.ensure.reset_mock()
            self.assertEqual(self.wake(today, **options)['status'], 'requires_reconciliation')
            first = (base, original['cutoff'])
            self.assertEqual(self.wake(today, recover=first, force=True, **options)['status'], 'requires_reconciliation')
            with patch.object(facts, 'fc_pricing_missing_days', return_value=['2026-10-31']):
                self.assertEqual(self.wake(today, recover=first, **options)['status'], 'requires_reconciliation')
            self.assertEqual(weekly.small_state(self.store.root), original)
            self.assertEqual(self.wake(today, recover=first, **options)['status'], 'complete')
            published = weekly.stored_publication(self.store)
            self.assertEqual(published['cutoff'], '2026-10-31T00:00:00+08:00')
            self.assertEqual(self.wake(today, recover=first, **options)['status'], 'requires_reconciliation')
            second = (published['publication_id'], '2026-11-01T00:00:00+08:00')
            with patch.object(jobs, 'synchronize_day', return_value=dict(status='deferred')):
                self.assertEqual(self.wake(today, recover=second, **options)['reason'], 'existing_source_busy')
            self.assertEqual(weekly.small_state(self.store.root)['phase'], 'windows')
            self.assertEqual(self.wake(today, recover=second, **options)['status'], 'complete')
            self.assertEqual(weekly.stored_publication(self.store)['cutoff'], second[1])
            self.assertEqual(weekly.small_state(self.store.root)['phase'], 'complete')
            self.ensure.assert_not_called()
            retry.assert_not_called()
            export.assert_not_called()

    def test_daily_tick_keeps_es_permission_denial_for_reconciliation(self):
        now = stamp('2026-10-31T04:18:00+08:00')
        source_reason = 'es_export_permission_denied'
        self.ensure.side_effect = self.real_ensure_period
        with patch.object(types, 'read_flags', return_value=({}, dict(status='partial'))) as read, \
                patch.object(types, 'closed_period_bundle',
                             return_value=dict(status='unavailable', reason=source_reason, retryable=False)):
            first = self.wake(now, cadence='daily')
            self.assertEqual(first['status'], 'requires_reconciliation')
            failed = weekly.small_state(self.store.root)
            self.assertEqual(failed['error'], 'weekly_customer_type_source_contract')
            self.assertEqual(failed['source_reason'], source_reason)
            self.assertFalse(failed['retryable'])

            read.reset_mock()
            second = self.wake(now + timedelta(minutes=15), cadence='daily')
            self.assertEqual(second['status'], 'requires_reconciliation')
            self.assertEqual(weekly.stored_publication(self.store), self.publication)
            read.assert_not_called()

    def test_tick_recheck_resumes_blocked_facts_before_prewarm_in_the_recovery_window(self):
        from contextlib import redirect_stdout
        from io import StringIO
        now = stamp('2026-10-31T04:18:00+08:00')
        with patch('shared_es_facts.fc_pricing_missing_days', return_value=[]), \
                patch('shared_es_facts.complete_pending', return_value=None) as retry, \
                patch('shared_es_facts.refresh_discounts_due', return_value={}):
            self.ensure.side_effect = ValueError('weekly_customer_type_source_contract')
            blocked = self.wake(now, cadence='daily', shared_es=True)
            self.assertEqual(blocked['status'], 'requires_reconciliation')
            self.ensure.side_effect = None
            def prewarm(budget, *, recheck):
                self.assertTrue(recheck)
                retry.assert_called_once()
                self.assertEqual(weekly.stored_publication(self.store)['cutoff'], blocked['cutoff'])
                return dict(status='ready')
            with patch.object(jobs, 'ROOT', self.store.root), patch.object(jobs, 'load_store', return_value=self.store), \
                    patch.object(jobs, 'datetime') as clock, patch.object(jobs, 'prewarm_published_users', side_effect=prewarm) as warm, \
                    patch.object(sys, 'argv', ['user_jobs.py', 'tick', '--recheck']), redirect_stdout(StringIO()) as out:
                clock.now.return_value = now
                jobs.main()
            self.assertEqual(json.loads(out.getvalue().splitlines()[0])['status'], 'complete')
            warm.assert_called_once()

    def test_daily_publication_rejects_private_identity_in_source_receipt(self):
        receipt = self.store.root / 'history-backfill.json'
        receipt.write_text(json.dumps({'source_rows': {'email': 'private@example.test'}}), encoding='utf-8')
        result = self.wake(stamp('2026-10-31T04:18:00+08:00'), cadence='daily')
        self.assertEqual(result['reason'], 'private_identity_in_aggregate')
        self.assertEqual(weekly.stored_publication(self.store), self.publication)

    def test_daily_finishes_original_weekly_work_before_next_day(self):
        original = self.sync.side_effect
        self.sync.side_effect = TimeoutError('fixture source timeout')
        self.assertEqual(self.wake()['status'], 'deferred')
        state = weekly.small_state(self.store.root)
        self.sync.side_effect = original
        tuesday = stamp('2026-11-03T04:18:00+08:00')
        self.assertEqual(self.wake(tuesday, cadence='daily')['status'], 'complete')
        completed = weekly.stored_publication(self.store)
        self.assertEqual(completed['cutoff'], state['cutoff'])
        self.assertEqual(completed['cadence'], 'weekly')
        self.assertEqual(self.wake(stamp('2026-11-03T04:33:00+08:00'), cadence='daily')['status'], 'complete')
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'], '2026-11-03T00:00:00+08:00')
        self.assertEqual(weekly.stored_publication(self.store)['cadence'], 'daily')

    def test_daily_monday_reviews_exact_calendar_months_without_old_rotation_or_targeted(self):
        with patch.object(Service, 'query', side_effect=AssertionError('legacy calculation must not run')):
            self.assertEqual(self.wake(cadence='daily')['status'], 'complete')
        self.assertEqual(len(self.synced), 62)
        self.assertEqual(min(a for _,a,_ in self.synced), '2026-09-01T00:00:00+08:00')
        self.assertEqual(max(b for _,_,b in self.synced), '2026-11-02T00:00:00+08:00')
        self.assertTrue(all(stamp(b)-stamp(a)==weekly.timedelta(days=1) for _,a,b in self.synced))
        self.targeted.assert_not_called()
        self.assertEqual(self.compact.call_count,2)
        self.assertTrue(self.compact.call_args.kwargs['apply'])
        self.assertEqual(self.ensure.call_args.args[:2],('2026-09-01T00:00:00+08:00','2026-11-02T00:00:00+08:00'))
        self.assertEqual(self.ensure.call_args.kwargs['fresh_after'],MONDAY.isoformat())
        self.assertTrue(self.ensure.call_args.kwargs['cycle_id'].startswith('ur_'))

    def test_weekly_review_failure_does_not_block_daily_and_completion_never_regresses(self):
        original=self.sync.side_effect
        def failed_review(store,site,start,end):
            if start=='2026-09-02T00:00:00+08:00':raise TimeoutError('fixture review failure')
            return original(store,site,start,end)
        self.sync.side_effect=failed_review
        self.assertEqual(self.wake(cadence='daily')['status'],'deferred')
        self.compact.assert_not_called()
        cycle=weekly.small_state(self.store.root)
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'],'2026-11-02T00:00:00+08:00')
        for date in ('2026-11-03','2026-11-04'):
            self.assertEqual(self.wake(stamp(date+'T04:18:00+08:00'),cadence='daily')['status'],'deferred')
            state=weekly.small_state(self.store.root)
            self.assertEqual(state['cutoff'],cycle['cutoff'])
            self.assertEqual(state['started_at'],cycle['started_at'])
            self.assertEqual(state['next_days'],cycle['next_days'])
            self.assertEqual(weekly.stored_publication(self.store)['cutoff'],stamp(date).isoformat())
        count=sum(a=='2026-11-03T00:00:00+08:00' for _,a,_ in self.synced)
        self.wake(stamp('2026-11-04T04:33:00+08:00'),cadence='daily')
        self.assertEqual(sum(a=='2026-11-03T00:00:00+08:00' for _,a,_ in self.synced),count)
        self.sync.side_effect=original
        final=self.wake(stamp('2026-11-04T04:48:00+08:00'),cadence='daily')
        self.assertEqual(final['status'],'complete')
        self.assertEqual(final['cutoff'],'2026-11-04T00:00:00+08:00')
        self.assertEqual(final['review_cutoff'],cycle['cutoff'])
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'],'2026-11-04T00:00:00+08:00')
        self.assertEqual(weekly.small_state(self.store.root)['cutoff'],cycle['cutoff'])
        self.targeted.assert_not_called()

    def test_permanent_review_error_stops_old_retry_but_allows_new_daily_facts(self):
        original=self.sync.side_effect
        attempts=[]
        def failed_review(store,site,start,end):
            attempts.append(start)
            if start=='2026-09-02T00:00:00+08:00':raise ValueError('unmapped_order_status')
            return original(store,site,start,end)
        self.sync.side_effect=failed_review
        self.assertEqual(self.wake(cadence='daily')['status'],'requires_reconciliation')
        self.assertEqual(attempts.count('2026-09-02T00:00:00+08:00'),1)
        self.assertEqual(self.wake(stamp('2026-11-03T04:18:00+08:00'),cadence='daily')['status'],'requires_reconciliation')
        self.assertEqual(attempts.count('2026-09-02T00:00:00+08:00'),1)
        published=weekly.stored_publication(self.store)
        self.assertEqual(published['cutoff'],'2026-11-03T00:00:00+08:00')
        self.assertIn('review_pending',weekly.public_info(published))
        self.assertEqual(weekly.small_state(self.store.root)['error'],'unmapped_order_status')
        self.compact.assert_not_called()

    def test_cleanup_failure_resumes_same_plan_after_next_day_publication(self):
        def interrupted(*args,**kwargs):
            if kwargs.get('apply'):raise OSError('fixture partial unlink')
            return dict(plan_sha256='c'*64)
        self.compact.side_effect=interrupted
        self.assertEqual(self.wake(cadence='daily')['status'],'deferred')
        pending=weekly.small_state(self.store.root)
        self.assertEqual(pending['phase'],'backup')
        self.assertEqual(pending['cleanup_plan_sha256'],'c'*64)
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'],'2026-11-02T00:00:00+08:00')
        self.assertEqual(self.wake(stamp('2026-11-03T04:18:00+08:00'),cadence='daily')['status'],'deferred')
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'],'2026-11-03T00:00:00+08:00')
        self.assertNotIn('review_pending',weekly.stored_publication(self.store))
        self.assertEqual(weekly.small_state(self.store.root)['cleanup_plan_sha256'],'c'*64)
        self.compact.side_effect=lambda *a,**k:dict(plan_sha256='c'*64,applied=bool(k.get('apply')),removed_manifests=1,removed_files=1)
        self.assertEqual(self.wake(stamp('2026-11-03T04:33:00+08:00'),cadence='daily')['status'],'complete')
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'],'2026-11-03T00:00:00+08:00')
        self.assertEqual(weekly.small_state(self.store.root)['cleanup']['status'],'complete')

    def test_permanent_cleanup_error_does_not_retry_or_block_new_daily_data(self):
        self.compact.side_effect=PermissionError('fixture cleanup denied')
        self.assertEqual(self.wake(cadence='daily')['status'],'requires_reconciliation')
        calls=self.compact.call_count
        self.assertEqual(self.wake(stamp('2026-11-03T04:18:00+08:00'),cadence='daily')['status'],'requires_reconciliation')
        self.assertEqual(self.compact.call_count,calls)
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'],'2026-11-03T00:00:00+08:00')

    def test_real_compactor_reconciles_partial_delete_after_next_daily_publication(self):
        sys.path.insert(0,str(BASE.parent/'cache-archive-retention-20261025/tests'))
        from test_monthly_archive import module, archived
        archive=Path(self.tmp.name)/'es';archive.mkdir(mode=0o700)
        actual=module()
        month,month_hash=archived(archive,b'month','2026-10-01','2026-10-31')
        day,day_hash=archived(archive,b'day','2026-10-08','2026-10-08')
        def compact(store,expected_publication_id,apply=False,expected_plan_sha256=None):
            def refs():
                ident=weekly.stored_publication(store)['publication_id']
                self.assertEqual(ident,expected_publication_id)
                return dict(complete=True,publication_id=ident,manifests=[month],file_hashes=[],inflight=[])
            return actual['compact_archive'](archive,refs,apply,expected_plan_sha256)
        self.compact.side_effect=compact
        original=Path.unlink
        def interrupt(path,*args,**kwargs):
            if path==archive/(day_hash+'.xlsx'):raise OSError('fixture interrupted unlink')
            return original(path,*args,**kwargs)
        with patch.object(Path,'unlink',interrupt):
            self.assertEqual(self.wake(cadence='daily')['status'],'deferred')
        original_plan=weekly.small_state(self.store.root)['cleanup_plan_sha256']
        self.assertFalse((archive/day).exists())
        self.assertTrue((archive/(day_hash+'.xlsx')).exists())
        self.assertEqual(self.wake(stamp('2026-11-03T04:18:00+08:00'),cadence='daily')['status'],'complete')
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'],'2026-11-03T00:00:00+08:00')
        receipt=json.loads((archive/'.compaction.receipt').read_text('utf-8'))
        self.assertEqual(receipt['status'],'complete')
        self.assertEqual(receipt['plan']['resume_from'],original_plan)
        self.assertFalse((archive/(day_hash+'.xlsx')).exists())
        self.assertTrue((archive/(month_hash+'.xlsx')).exists())

    def test_daily_priority_partial_flags_does_not_publish_or_advance_review(self):
        self.ensure.return_value=dict(status='pending')
        self.assertEqual(self.wake(cadence='daily')['status'],'deferred')
        self.assertEqual(weekly.stored_publication(self.store),self.publication)
        state=weekly.small_state(self.store.root)
        self.assertEqual(state['next_days'],{'266':'2026-09-01T00:00:00+08:00'})
        self.assertTrue(all(a>=OLD.isoformat() for _,a,_ in self.synced))

    def test_gap_older_than_review_window_keeps_fixed_baseline_after_daily_publication(self):
        state=dict(contract='fs-users-weekly-work-v1',cadence='daily',review_policy=weekly.REVIEW_POLICY,
                   review_start='2026-09-01T00:00:00+08:00',cutoff='2026-11-02T00:00:00+08:00',
                   start='2026-06-01T00:00:00+08:00',initial_published_cutoff='2026-06-01T00:00:00+08:00',
                   started_at=MONDAY.isoformat(),phase='flags',next_days={'266':'2026-11-02T00:00:00+08:00'},
                   historical_done=[],backfill_done=[],targeted_done=[],base_publication=self.publication['publication_id'])
        weekly.record_state(self.store,state)
        self.ensure.side_effect=lambda *a,**k:dict(status='pending' if k.get('fresh_after') else 'complete')
        for date in ('2026-11-02','2026-11-03'):
            result=self.wake(stamp(date+'T04:18:00+08:00'),cadence='daily')
            self.assertEqual(result['status'],'deferred')
            self.assertEqual(result['reason'],'weekly_customer_type_pending')
            saved=weekly.small_state(self.store.root)
            self.assertEqual(saved['initial_published_cutoff'],'2026-06-01T00:00:00+08:00')
            self.assertEqual(saved['start'],state['start'])
            self.assertEqual(weekly.stored_publication(self.store)['cutoff'],stamp(date).isoformat())

    def test_daily_only_collects_new_or_missing_days_without_old_order_reads(self):
        self.assertEqual(self.wake(stamp('2026-10-31T04:18:00+08:00'), cadence='daily')['status'], 'complete')
        self.assertEqual(self.synced, [('266','2026-10-30T00:00:00+08:00','2026-10-31T00:00:00+08:00')])
        self.targeted.assert_not_called()

    def test_new_policy_preserves_first_missing_historical_day(self):
        with self.store.db() as db:
            db.execute("DELETE FROM jobs WHERE site='266'")
        self.store.replace_window('266','2026-01-03','2026-10-30',[],FRIDAY.isoformat())
        self.assertEqual(self.wake(stamp('2026-10-31T04:18:00+08:00'),cadence='daily')['status'],'complete')
        self.assertIn(('266','2026-01-02T00:00:00+08:00','2026-01-03T00:00:00+08:00'),self.synced)
        self.assertEqual(len(self.synced),2)
        self.targeted.assert_not_called()

    def test_calendar_review_can_cover_ninety_one_days_and_resume_failed_day(self):
        cutoff=stamp('2027-05-31')  # Monday: Mar 31 + Apr 30 + May 30 = 91 days.
        published=dict(self.publication,cutoff='2027-05-30T00:00:00+08:00')
        state=dict(contract='fs-users-weekly-work-v1',cadence='daily',review_policy='calendar-months-v1',
                   review_start='2027-03-01T00:00:00+08:00',cutoff=cutoff.isoformat(),start='2027-03-01T00:00:00+08:00',
                   started_at='2027-05-31T04:18:00+08:00',phase='windows',next_days={'266':'2027-03-01T00:00:00+08:00'},
                   historical_done=[],backfill_done=[],targeted_done=[],base_publication=self.publication['publication_id'])
        original=self.sync.side_effect
        def sync(store,site,start,end):
            if start=='2027-04-15T00:00:00+08:00':raise TimeoutError('fixture retry')
            result=original(store,site,start,end)
            store.replace_window(site,start,end,[],'2027-05-31T04:18:00+08:00')
            return result
        self.sync.side_effect=sync
        with self.assertRaises(TimeoutError):
            weekly.run(self.store,state,published,stamp('2027-05-31T04:18:00+08:00'),lambda:0)
        self.assertEqual(state['next_days']['266'],'2027-04-15T00:00:00+08:00')
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'],cutoff.isoformat())
        self.sync.side_effect=lambda store,site,start,end: original(store,site,start,end)
        self.ensure.return_value=dict(status='pending')
        self.assertEqual(weekly.run(self.store,state,weekly.stored_publication(self.store),stamp('2027-05-31T04:33:00+08:00'),lambda:0)['status'],'deferred')
        self.assertEqual(len(self.synced),91)
        self.assertEqual(max(b for _,_,b in self.synced),cutoff.isoformat())
        self.targeted.assert_not_called()

    def test_daily_pending_flags_prevents_publication_and_checks_last_seven_days(self):
        self.ensure.return_value = dict(status='pending')
        self.assertEqual(self.wake(stamp('2026-10-31T04:18:00+08:00'), cadence='daily')['status'], 'deferred')
        self.assertEqual(weekly.stored_publication(self.store), self.publication)
        self.assertEqual(self.ensure.call_args.args[:2], ('2026-10-24T00:00:00+08:00', '2026-10-31T00:00:00+08:00'))

    def test_weekday_idle_does_not_open_store_collect_compute_or_backup(self):
        loader = Mock(side_effect=AssertionError('weekday opened store'))
        value = weekly.wake(self.store.root, loader, FRIDAY)
        self.assertEqual(value['reason'], 'weekly_idle'); loader.assert_not_called(); self.sync.assert_not_called()

    def test_success_enumerates_all_seven_days_without_automatic_backup_then_reuses(self):
        value = self.wake(); self.assertEqual(value['status'], 'complete')
        week = [(a, b) for _, a, b in self.synced if a >= OLD.isoformat()]
        self.assertEqual(len(week), 7); self.assertEqual(week[0][0], OLD.isoformat()); self.assertEqual(week[-1][1], '2026-11-02T00:00:00+08:00')
        self.targeted.assert_called_once(); self.ensure.assert_called_once()
        folder = self.store.root/'backups/2026-11-02'
        self.assertFalse(folder.exists())
        self.assertFalse(value['automatic_backup'])
        self.assertEqual(weekly.small_state(self.store.root)['backup_policy'], 'on_demand_only')
        count = self.sync.call_count
        with patch.object(jobs, 'backup', side_effect=AssertionError('duplicate backup')):
            self.assertEqual(self.wake(stamp('2026-11-02T04:33:00+08:00'))['status'], 'reused')
        self.assertEqual(self.sync.call_count, count)

    def test_failed_day_keeps_old_publication_and_resume_reconciles_committed_day(self):
        original = self.sync.side_effect
        def interrupted(*args):
            result = original(*args)
            if len(self.synced) == 2:raise TimeoutError('fixture interruption after commit')
            return result
        self.sync.side_effect = interrupted
        self.assertEqual(self.wake()['status'], 'deferred')
        self.assertEqual(weekly.stored_publication(self.store), self.publication)
        committed = self.synced[1]
        self.sync.side_effect = original
        self.assertEqual(self.wake(stamp('2026-11-02T04:33:00+08:00'))['status'], 'complete')
        self.assertEqual(self.synced.count(committed), 1)

    def test_contract_failure_does_not_automatically_retry(self):
        self.sync.side_effect = ValueError('source_order_sort_or_identity')
        self.assertEqual(self.wake()['status'], 'requires_reconciliation')
        count = self.sync.call_count; self.wake(stamp('2026-11-02T04:33:00+08:00'))
        self.assertEqual(self.sync.call_count, count)

    def test_partial_targeted_read_keeps_previous_week_and_missing_records(self):
        self.targeted.return_value = dict(status='partial', requested_rows=2, returned_rows=1, missing_rows=1)
        self.assertEqual(self.wake()['status'], 'requires_reconciliation')
        self.assertEqual(weekly.stored_publication(self.store), self.publication)
        self.assertFalse(weekly.small_state(self.store.root)['retryable'])








    def test_failed_legacy_backup_no_longer_blocks_published_week(self):
        state = dict(contract='fs-users-weekly-work-v1', cutoff=OLD.isoformat(), phase='backup',
                     error='weekly_backup_cycle_requires_reconciliation', retryable=False)
        weekly.record_state(self.store, state)
        value = self.wake(FRIDAY)
        self.assertEqual(value['status'], 'complete')
        self.assertEqual(value['source_calls'], 0)
        current = weekly.small_state(self.store.root)
        self.assertEqual(current['retired_backup_error'], state['error'])
        self.assertNotIn('retryable', current)
        self.sync.assert_not_called(); self.automatic_copy.assert_not_called()

    def test_legacy_partial_files_are_preserved_and_do_not_block_new_week(self):
        folder = self.store.root/'backups/2026-11-02'; folder.mkdir(parents=True, mode=0o700)
        data = b'unknown fixture evidence'; (folder/'customers.sqlite3').write_bytes(data)
        self.assertEqual(self.wake()['status'], 'complete')
        self.assertEqual((folder/'customers.sqlite3').read_bytes(), data)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['customers.sqlite3'])
        self.automatic_copy.assert_not_called()

    def test_missing_work_after_committed_publication_never_duplicates_backup(self):
        self.wake(); (self.store.root/weekly.WORK).unlink()
        self.sync.reset_mock()
        self.assertEqual(self.wake(FRIDAY.replace(day=3, month=11))['status'], 'complete')
        self.sync.assert_not_called(); self.automatic_copy.assert_not_called()
        self.assertFalse((self.store.root/'backups').exists())

    def test_mismatched_legacy_backup_checkpoint_is_not_marked_complete(self):
        state = dict(contract='fs-users-weekly-work-v1', cutoff='2026-11-02T00:00:00+08:00', phase='backup', retryable=False)
        weekly.record_state(self.store, state)
        value = self.wake(FRIDAY)
        self.assertEqual(value['status'], 'requires_reconciliation')
        self.assertEqual(value['reason'], 'weekly_publication_checkpoint_mismatch')
        self.assertEqual(weekly.small_state(self.store.root), state)
        self.sync.assert_not_called(); self.automatic_copy.assert_not_called()

    def test_completed_old_week_does_not_reserve_current_backup_date(self):
        self.wake()
        self.assertEqual(self.wake(stamp('2026-11-09T04:18:00+08:00'))['status'], 'complete')
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'], '2026-11-09T00:00:00+08:00')
        self.assertFalse((self.store.root/'backups').exists())
        self.automatic_copy.assert_not_called()

    def test_manual_consistent_backup_is_still_an_explicit_operation(self):
        receipt = self.manual_backup(self.store, MONDAY)
        self.assertEqual(receipt['recovery']['status'], 'passed')
        self.assertTrue((self.store.root/'backups/2026-11-02/manifest.json').is_file())
        self.assertEqual(self.wake()['status'], 'complete')
        self.assertEqual(sorted(p.name for p in (self.store.root/'backups').iterdir()), ['2026-11-02'])
        self.automatic_copy.assert_not_called()

    def test_legacy_backup_is_retired_outside_collection_window(self):
        weekly.record_state(self.store, dict(contract='fs-users-weekly-work-v1', cutoff=OLD.isoformat(), phase='backup'))
        value = self.wake(stamp('2026-11-01T20:30:00+08:00'))
        self.assertEqual(value['status'], 'complete')
        self.assertEqual(value['source_calls'], 0)
        self.sync.assert_not_called(); self.targeted.assert_not_called(); self.ensure.assert_not_called()
        self.automatic_copy.assert_not_called()

    def test_cross_week_resume_finishes_original_cycle_before_new_one(self):
        self.sync.side_effect = TimeoutError('fixture network timeout')
        self.wake(); self.assertEqual(weekly.small_state(self.store.root)['cutoff'], '2026-11-02T00:00:00+08:00')
        def recovered(store, site, start, end):
            store.replace_window(site, start, end, [], '2026-11-09T04:18:00+08:00'); return dict(status='complete')
        self.sync.side_effect = recovered
        self.assertEqual(self.wake(stamp('2026-11-09T04:18:00+08:00'))['cutoff'], '2026-11-02T00:00:00+08:00')

    def test_first_adoption_freezes_existing_daily_recipe_without_new_backup(self):
        with self.store.db() as db:db.execute('DELETE FROM meta WHERE key=?', (weekly.META,))
        (self.store.root/weekly.WORK).unlink()
        legacy = Service(self.store, lambda *_: True, clock=lambda: FRIDAY, weekly_publication=False)
        value = legacy.query(dict(start='2026-10-01', end_exclusive='2026-10-30', state_basis='period_end'), 'admin')
        jobs.atomic(self.store.root/'daily-state.json', dict(snapshot_id=value['snapshot_id'], executed_at=FRIDAY.isoformat()))
        with patch.object(jobs, 'backup', side_effect=AssertionError('adoption backup')):
            self.assertEqual(self.wake(FRIDAY)['reason'], 'weekly_outside_window')
        self.assertEqual(weekly.stored_publication(self.store)['cutoff'], OLD.isoformat())
        self.sync.assert_not_called()

    def test_time_budget_preserves_checkpoint_and_old_view_until_resume(self):
        calls = [0]
        def clock():
            calls[0] += 1
            return 0 if calls[0] == 1 else 400
        value = weekly.wake(self.store.root, lambda:self.store, MONDAY, clock=clock)
        self.assertEqual(value['status'], 'continuing'); self.assertEqual(len(self.synced), 1)
        self.assertEqual(weekly.stored_publication(self.store), self.publication)
        first = self.synced[0]
        self.assertEqual(self.wake(stamp('2026-11-02T04:33:00+08:00'))['status'], 'complete')
        self.assertEqual(self.synced.count(first), 1)

    def test_publication_commit_without_checkpoint_completes_without_recollection_or_copy(self):
        self.wake()
        state = weekly.small_state(self.store.root); state['phase']='publish'; weekly.record_state(self.store,state)
        with patch.object(jobs,'synchronize_day',side_effect=AssertionError('recollection after committed publication')):
            self.assertEqual(self.wake(stamp('2026-11-02T04:33:00+08:00'))['status'], 'complete')

    def test_first_installation_collects_before_publishing_any_zero(self):
        store = Store(Path(self.tmp.name)/'empty', b'y'*32, self.config)
        self.assertIsNone(weekly.stored_publication(store))
        self.assertEqual(weekly.wake(store.root, lambda:store, MONDAY, clock=lambda:0)['status'], 'complete')
        self.assertEqual(weekly.stored_publication(store)['cutoff'], '2026-11-02T00:00:00+08:00')


class FlagPeriods(unittest.TestCase):
    def test_daily_flags_reuse_previous_six_days_and_export_only_missing_day(self):
        export = Mock(return_value=dict(status='pending'))
        def reader(query):
            return {}, dict(status='partial' if query['start'] == '2026-11-01' else 'complete')
        with patch.object(types, 'read_flags', side_effect=reader), patch.object(types, 'closed_period_bundle', export):
            value = types.ensure_period('2026-10-26', '2026-11-02', MONDAY, daily=True)
        self.assertEqual(value['status'], 'pending')
        export.assert_called_once()
        self.assertEqual(export.call_args.args[0]['start'], '2026-11-01')
        self.assertEqual(export.call_args.args[0]['end'], '2026-11-01')

    def test_cross_month_ensures_both_portions_then_reuses(self):
        periods = []
        def reader(query):
            periods.append(query); return {}, dict(status='complete')
        with patch.object(types, 'read_flags', side_effect=reader):
            value = types.ensure_period('2026-10-26', '2026-11-02', MONDAY)
        self.assertEqual(value['status'], 'complete')
        self.assertEqual([v['end_exclusive'] for v in periods], ['2026-11-01T00:00:00+08:00', '2026-11-02T00:00:00+08:00'])

    def test_missing_month_uses_existing_export_and_reports_pending(self):
        export = Mock(return_value=dict(status='pending'))
        with patch.object(types, 'read_flags', return_value=({}, dict(status='partial'))), patch.object(types, 'closed_period_bundle', export):
            value = types.ensure_period('2026-10-26', '2026-11-02', MONDAY)
        self.assertEqual(value['status'], 'pending')
        self.assertEqual(export.call_args.args[0]['end'], '2026-10-31')

    def test_explicit_export_contract_errors_keep_the_source_reason(self):
        with patch.object(types, 'read_flags', return_value=({}, dict(status='partial'))), \
                patch.object(types, 'closed_period_bundle') as export:
            for reason in ('permission_denied', 'es_response_contract'):
                with self.subTest(reason=reason):
                    export.return_value = dict(status='failed', reason=reason)
                    with self.assertRaisesRegex(ValueError, 'weekly_customer_type_source_contract') as raised:
                        types.ensure_period('2026-10-26', '2026-11-02', MONDAY)
                    self.assertEqual(raised.exception.source_reason, reason)

    def test_uninitialized_week_is_unavailable_not_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            config = json.loads((BASE/'source/user_config.json').read_text('utf-8')); config['update_cadence']='weekly-v1'
            store = Store(Path(directory)/'private', b'x'*32, config)
            status, value = get(Service(store, lambda *_: True), '/users', {}, 'admin')
            self.assertEqual(status, 503); self.assertEqual(value['error'], 'weekly_initial_publication_pending')


class PinnedFlags(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)/'archive'; self.root.mkdir(mode=0o700)
        self.order = ' pinned-fixture-order '
        self.order_hash = hashlib.sha256(self.order.encode()).hexdigest()
        from types import SimpleNamespace
        def parse(files):
            return [row for data in files for row in json.loads(data)], [hashlib.sha256(data).hexdigest() for data in files], 0
        es = SimpleNamespace(MAX_FILE=32*1024*1024, archive_access=lambda root:nullcontext(),
                             excel_path=lambda root, ident:root/(ident+'.xlsx'), parse_files=parse,
                             make_dataset=Mock(side_effect=AssertionError('full dataset projection is unnecessary for flags')),
                             archived_dataset=Mock(side_effect=AssertionError('newest export must not be selected')),
                             COLUMNS=dict(time='time', order='order', new_customer='new'))
        self.patch = patch.dict(sys.modules, {'es_order_structure':es}); self.patch.start(); self.addCleanup(self.patch.stop)
        self.es = es
        self.add_manifest('\u662f', '2026-11-01T02:00:00+08:00')
        self.inventory = types.manifest_inventory(self.root)

    def add_manifest(self, label, captured, declared=1, extras=None, extra_rows=()):
        raw = json.dumps([dict(order=self.order, time='2026-10-21', new=label, **(extras or {})), *extra_rows]).encode()
        ident = hashlib.sha256(raw).hexdigest(); path = self.root/(ident+'.xlsx'); path.write_bytes(raw); path.chmod(0o600)
        value = dict(query=dict(profile='ALL', start='2026-10-01', end='2026-10-31'), captured_at=captured,
                     file_sha256=[ident], file_set=dict(declared_files=declared, failed_files=0))
        raw = json.dumps(value).encode(); name = hashlib.sha256(raw).hexdigest()+'.json'
        path = self.root/name; path.write_bytes(raw); path.chmod(0o600)
        return path

    def test_identity_fields_are_read_only_from_verified_private_raw_rows(self):
        self.add_manifest('是', '2026-11-02T02:00:00+08:00', extras=dict(buyer_id='opaque-buyer-X', uid='0'))
        query=dict(start='2026-10-19',end_exclusive='2026-10-26')
        identities, info=types.read_pinned_identities(query,types.manifest_inventory(self.root),self.root)
        key=hashlib.sha256(self.order.encode()).hexdigest()
        self.assertEqual(identities[key],dict(buyer_id='opaque-buyer-X',uid=None,status='verified'))
        self.assertEqual(info['status'],'complete')
        flags,public=types.read_pinned_flags(query,types.manifest_inventory(self.root),self.root)
        self.assertNotIn('opaque-buyer-X',json.dumps([flags,public]))

    def test_later_export_does_not_change_frozen_customer_types(self):
        self.add_manifest('\u5426', '2026-11-02T02:00:00+08:00')
        query = dict(start='2026-10-19', end_exclusive='2026-10-26')
        flags, info = types.read_pinned_flags(query, self.inventory, self.root)
        self.assertEqual(flags, {self.order_hash: 'new'}); self.assertEqual(info['status'], 'complete')
        fresh, _ = types.read_pinned_flags(query, types.manifest_inventory(self.root), self.root)
        self.assertEqual(fresh, {self.order_hash: 'old'}); self.es.archived_dataset.assert_not_called()

    def test_distinct_raw_labels_still_conflict_but_outside_period_rows_do_not(self):
        self.add_manifest('是', '2026-11-02T02:00:00+08:00', extra_rows=[
            dict(order=self.order, time='2026/10/22 12:00:00', new='否'),
            dict(order='outside', time='2026/10/26 00:00:00', new='是'),
        ])
        query = dict(start='2026-10-19', end_exclusive='2026-10-26')
        flags, info = types.read_pinned_flags(query, types.manifest_inventory(self.root), self.root)
        self.assertEqual(flags, {self.order_hash: 'conflict'})
        self.assertEqual(info['status'], 'complete')
        self.es.make_dataset.assert_not_called()

    def test_manifest_or_workbook_corruption_refuses(self):
        name = self.inventory[0]['name']; path = self.root/name; original = path.read_bytes()
        path.write_bytes(original+b' ')
        with self.assertRaisesRegex(ValueError, 'manifest_changed'):
            types.read_pinned_flags(dict(start='2026-10-19', end_exclusive='2026-10-26'), self.inventory, self.root)
        path.write_bytes(original)
        workbook = next(self.root.glob('*.xlsx')); workbook.write_bytes(b'changed fixture')
        with self.assertRaisesRegex(ValueError, 'file_changed'):
            types.read_pinned_flags(dict(start='2026-10-19', end_exclusive='2026-10-26'), self.inventory, self.root)

    def test_incomplete_file_set_remains_partial_and_path_escape_refuses(self):
        self.add_manifest('\u662f', '2026-11-03T02:00:00+08:00', declared=2)
        _, info = types.read_pinned_flags(dict(start='2026-10-19', end_exclusive='2026-10-26'), types.manifest_inventory(self.root), self.root)
        self.assertEqual(info['status'], 'partial')
        with self.assertRaisesRegex(ValueError, 'frozen_customer_type_manifest'):
            types.read_pinned_flags(dict(start='2026-10-19', end_exclusive='2026-10-26'), [dict(name='../private.json', sha256='a'*64)], self.root)


if __name__ == '__main__':
    unittest.main()
