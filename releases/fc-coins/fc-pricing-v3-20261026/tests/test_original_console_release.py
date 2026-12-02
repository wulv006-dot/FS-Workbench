"""The exceptional release admits one original receipt with a fully unchanged unsent side."""
from contextlib import ExitStack
from pathlib import Path
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from test_curve_writer_v6 import OPERATION, goods, saved, writer
from fc_pricing_v3.financial import fingerprint

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy'))
import original_console_release as release


class OriginalConsoleAdmission(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for name in ('jobs','queue','executions','all-coin-sync','v3/operation-locks'):
            (self.root/name).mkdir(parents=True)
        curves, self.live, rows = {}, {}, {}
        before = {}
        for p in ('PS','XBOX'):
            aid_all, aid_site, aid = writer.PRODUCTS[p]
            old = dict(goods(aid_all, 0), aid=aid)
            target = dict(goods(aid_all, 0, large='105'), aid=aid)
            self.live[p,0] = target if p == 'PS' else old
            self.live[p,266] = dict(self.live[p,0], id=aid_site, site_id=266)
            before[p], curves[p] = saved(old), saved(target)
            rows[p] = dict(platform=p, operation_id=OPERATION, before_hash=fingerprint(old),
                           target_hash=fingerprint(target), projection={'status':'not_required'},
                           required_recipient_sites=['266'], catalog={'status':'pending'}, propagation={'status':'pending'})
        rows['PS']['catalog'] = dict(status='confirmed', send_intent={'operation_id':OPERATION},
                                     post_response={'response_sha256':'synthetic'})
        rows['PS']['propagation'] = dict(status='confirmed', actual_hashes={'266':fingerprint(self.live['PS',266])})
        bundle = dict(action={'curves':curves}, before_action={'curves':before},
                      curve_primary_before_hashes={'XBOX':fingerprint(self.live['XBOX',266])})
        bundle['sha256'] = fingerprint(bundle)
        selected = ['PS','XBOX']
        self.op = dict(operation_id=OPERATION, bundle=bundle, status='PARTIALLY_APPLIED', plan_id='plan',
                       revision=11, generation='epoch', resources=['base:PS','base:XBOX'],
                       dispatch_context={'selected':selected},
                       steps=[dict(kind='base', state='PARTIALLY_APPLIED', dispatched_at='time',
                                   receipt={'curve_results':rows})])
        self.audit = dict(status='PARTIAL', execution_id=OPERATION, write_protocol='fc27_curve_v6', selected=selected,
                          pricing_decision_receipt=bundle, curve_results=rows)
        self.leases = {(r,OPERATION) for r in self.op['resources']}
        for name, value in [('OPERATION_KEY', fingerprint(OPERATION)), ('RECEIPT_KEY', fingerprint([
                OPERATION,bundle['sha256'],rows['PS']['catalog']['send_intent'],rows['PS']['catalog']['post_response']]))]:
            stack.enter_context(patch.object(release, name, value))
        self.db = sqlite3.connect(self.root/'v3/control.sqlite3')
        self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE operations(id,body); CREATE TABLE resource_leases(resource,operation_id);'
                              'CREATE TABLE durable_jobs(state); CREATE TABLE plan_ownership(resource,plan_id,revision,generation);')
        self.db.executemany('INSERT INTO resource_leases VALUES (?,?)', self.leases)
        self.db.executemany('INSERT INTO plan_ownership VALUES (?,?,?,?)', [(r,'plan',11,'epoch') for r in self.op['resources']])
        self.db.execute('INSERT INTO operations VALUES (?,?)',(OPERATION,json.dumps(self.op)))
        self.db.commit()
        (self.root/'executions'/(OPERATION+'.json')).write_text(json.dumps(self.audit))
        self.fc = SimpleNamespace(ROOT=self.root, api=Mock(), tick=Mock())
        self.fc.api.health.return_value = dict(incomplete_executions=1,queue_depth=0)
        self.fc.tick.player_sync_gate.return_value = 'ready'
        self.fc.tick.read_record.side_effect = lambda path: json.loads(path.read_text())
        self.fc.tick.resolved_execution.return_value = False
        stack.enter_context(patch.dict(sys.modules, fc_shared_admin=Mock()))
        self.read = stack.enter_context(patch.object(writer, 'read_row', side_effect=lambda m,p,s:self.live[p,s]))

    def test_ordinary_locks_and_receipt_admit_only_expected_goods(self):
        proof = release.check_admission(self.fc, OPERATION)
        self.assertEqual(proof['receiptSha256'], release.RECEIPT_KEY)
        self.assertEqual([call.args[1:] for call in self.read.call_args_list],
                         [('PS',0),('PS',266),('XBOX',0),('XBOX',266)])
        self.assertEqual(proof['pricePosts'], 0)

    def test_changed_identity_receipt_or_current_row_refuses(self):
        def verify():
            return release.evidence(self.op, self.audit, self.leases, lambda p,s:self.live[p,s])
        with self.assertRaisesRegex(ValueError,'operation_changed'):
            release.check_admission(self.fc, 'different')
        self.live['XBOX',266]['keywords'] = 'changed'
        with self.assertRaisesRegex(ValueError,'price_evidence_changed'):
            verify()
        self.audit['curve_results']['PS']['catalog']['post_response'] = {}
        with self.assertRaisesRegex(ValueError,'write_receipt_changed'):
            verify()

    def test_another_unresolved_execution_blocks_but_scheduler_work_does_not(self):
        other = self.root/'executions/other.json'
        other.write_text('{}')
        with self.assertRaisesRegex(ValueError,'other_execution_unresolved'):
            release.check_admission(self.fc, OPERATION)
        other.unlink()
        self.db.execute("INSERT INTO durable_jobs VALUES ('running')")
        self.db.commit()
        self.assertEqual(release.check_admission(self.fc, OPERATION)['pricePosts'], 0)

    def test_manifest_requires_original_identity_receipt_and_exact_baseline(self):
        row = dict(candidate='source/fc_pricing_v3/ledger.py', beforeSha256=release.BASELINES['fc_pricing_v3/ledger.py'])
        manifest = dict(originalOperationId=OPERATION, originalReceiptSha256=release.RECEIPT_KEY, files=[row])
        release.validate_manifest(manifest)
        for changes in [dict(originalOperationId='another'), dict(originalReceiptSha256='different'),
                        dict(files=[dict(row,beforeSha256='different')])]:
            with self.assertRaises(ValueError):
                release.validate_manifest(dict(manifest, **changes))

    def test_another_lease_or_historical_send_intent_refuses(self):
        self.leases.add(('base:PC', 'another-operation'))
        with self.assertRaisesRegex(ValueError, 'operation_evidence_changed'):
            release.evidence(self.op, self.audit, self.leases, self.read)
        self.leases.remove(('base:PC', 'another-operation'))
        self.op['steps'][0]['receipt_history'] = [dict(receipt={'curve_results': {
            'XBOX': {'catalog': {'status':'unknown', 'send_intent': {}}, 'projection':{'status':'not_required'}}}})]
        with self.assertRaisesRegex(ValueError, 'history_changed'):
            release.evidence(self.op, self.audit, self.leases, self.read)
        self.read.assert_not_called()

    @unittest.skipUnless(os.name=='posix' and os.geteuid()==0, 'requires Linux root-owned flock')
    def test_original_lock_conflicts_with_second_holder(self):
        (self.root/'v3/operation-locks'/(release.OPERATION_KEY+'.lock')).touch()
        with release.original_lock(self.root, OPERATION):
            with self.assertRaises(BlockingIOError), release.original_lock(self.root, OPERATION):
                self.fail('second lock unexpectedly admitted')


class CoordinatorReleaseFence(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.states = self.stack.enter_context(patch.object(release, 'service_state'))
        self.commands = self.stack.enter_context(patch.object(release.subprocess, 'run'))
        self.descriptors = self.stack.enter_context(patch.object(release, 'holds_ledger'))
        self.classifier = release.only_read_jobs
        self.jobs = self.stack.enter_context(patch.object(release, 'only_read_jobs'))
        self.stack.enter_context(patch.object(release.time, 'sleep'))
        self.live, self.down = ('active', 33), ('inactive', 0)
        self.db = Path('control.sqlite3')
        self.unit = release.UNIT

    def test_inflight_writer_finishes_before_any_group_signal(self):
        self.states.side_effect = [self.live, self.live, self.down]
        self.descriptors.side_effect = [False, False]
        self.jobs.return_value = False
        release.signal_coordinator()
        release.await_coordinator_stop(self.db, 33)
        self.assertEqual([c.args[0] for c in self.commands.call_args_list],
                         [['systemctl','kill','--kill-who=main','--signal=SIGTERM',self.unit]])
        self.assertEqual(self.jobs.call_count, 2)

    def test_job_claim_during_shutdown_is_seen_before_interrupting_read_only_work(self):
        self.states.side_effect = [self.live, self.live, self.live, self.down]
        self.descriptors.side_effect = [True, False, False]
        self.jobs.side_effect = [False, True]
        release.signal_coordinator()
        release.await_coordinator_stop(self.db, 33)
        self.assertEqual([c.args[0][1] for c in self.commands.call_args_list], ['kill','stop'])
        self.assertEqual(self.jobs.call_count, 2)

    def test_writer_timeout_never_signals_children(self):
        self.states.return_value = self.live
        self.descriptors.return_value = True
        with patch.object(release.time, 'monotonic', side_effect=[0,181]):
            with self.assertRaisesRegex(TimeoutError, 'drain_exceeded'):
                release.signal_coordinator()
                release.await_coordinator_stop(self.db, 33)
        self.assertEqual(self.commands.call_count, 1)

    def test_drain_timeout_restores_original_tree_after_writer_exits(self):
        manifest = {'files':[dict(target='/file', beforeSha256='old', sha256='new')]}
        new_pid = ('active', 34)
        self.states.side_effect = [self.live, self.live, self.live, self.down, new_pid]
        self.descriptors.return_value = True
        with patch.object(release.time, 'monotonic', side_effect=[0,181]):
            with self.assertRaisesRegex(TimeoutError, 'drain_exceeded'):
                with release.coordinator_window(manifest, self.db, lambda p:'old', rollback=False):
                    self.fail('failed drain reached file replacement')
        self.assertEqual([c.args[0][1] for c in self.commands.call_args_list], ['kill','start'])

    def test_final_stop_read_fails_then_start_is_retried_and_original_error_preserved(self):
        import subprocess
        manifest = {'files':[dict(target='/file', beforeSha256='old', sha256='new')]}
        failed = OSError('lost final stop read')
        self.states.side_effect = [self.live, self.down, failed, OSError('show unavailable'),
                                   self.down, self.down, ('active', 82)]
        self.descriptors.return_value = True
        self.commands.side_effect = [None, subprocess.TimeoutExpired('start', 30), None]
        with self.assertRaises(OSError) as caught:
            with release.coordinator_window(manifest, self.db, lambda p:'new', rollback=True):
                self.fail('rollback must preserve the version running at entry')
        self.assertIs(caught.exception, failed)
        self.assertEqual([c.args[0][1] for c in self.commands.call_args_list], ['kill','start','start'])

    def test_ambiguous_term_recovers_without_interrupting_a_replacement_pid(self):
        import subprocess
        manifest = {'files':[dict(target='/file', beforeSha256='old', sha256='new')]}
        self.states.side_effect = [self.live, self.live, self.live, ('active', 82)]
        self.descriptors.return_value = True
        failure = subprocess.TimeoutExpired('kill', 10)
        self.commands.side_effect = [failure, None]
        with patch.object(release.os,'kill') as resend, self.assertRaises(subprocess.TimeoutExpired) as caught:
            with release.coordinator_window(manifest, self.db, lambda p:'old', rollback=False):
                self.fail('delivery of initial TERM was unknown')
        self.assertIs(caught.exception, failure)
        resend.assert_called_once_with(33, release.signal.SIGTERM)
        self.assertEqual(self.commands.call_count, 1)

    def test_only_known_read_jobs_can_be_interrupted(self):
        root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        db = root/'control.sqlite3'
        conn = sqlite3.connect(db)
        self.addCleanup(conn.close)
        conn.executescript("CREATE TABLE durable_jobs(kind,state); INSERT INTO durable_jobs VALUES ('outcomes','running'),('cycle','queued');")
        # Exercise the real read-only classifier with a running and queued job.
        self.assertTrue(self.classifier(db))
        for kind in ['cycle','uk_retirement','reconcile','unknown']:
            conn.execute("UPDATE durable_jobs SET kind=? WHERE state='running'", (kind,))
            conn.commit()
            self.assertFalse(self.classifier(db))

    def test_apply_and_explicit_rollback_restart_only_after_complete_matching_tree(self):
        for rollback in [False, True]:
            with self.subTest(rollback=rollback):
                root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
                from hashlib import sha256
                digest = lambda path: sha256(path.read_bytes()).hexdigest()
                paths = [root/'first',root/'second']
                old, new = b'old', b'new'
                rows = []
                for path in paths:
                    path.write_bytes(new if rollback else old)
                    rows.append(dict(target=str(path), beforeSha256=sha256(old).hexdigest(), sha256=sha256(new).hexdigest()))
                self.states.side_effect = [self.live, self.down, self.down]
                self.commands.reset_mock()
                with patch.object(release, 'signal_coordinator'), patch.object(release, 'await_coordinator_stop') as stop:
                    with release.coordinator_window({'files':rows}, self.db, digest, rollback=rollback):
                        stop.assert_called_once_with(self.db, 33)
                        for path in paths:
                            path.write_bytes(old if rollback else new)
                            self.commands.assert_not_called()
                self.assertEqual([c.args[0][1] for c in self.commands.call_args_list], ['start','is-active'])

    def test_complete_apply_with_failed_start_enters_formal_recovery(self):
        import subprocess
        manifest = {'files':[dict(target='/file', beforeSha256='old', sha256='new')]}
        self.states.side_effect = [self.live, self.down, self.down]
        self.commands.side_effect = subprocess.CalledProcessError(1, 'systemctl start')
        with patch.object(release,'signal_coordinator'), patch.object(release,'await_coordinator_stop'), self.assertRaises(release.CoordinatorStartError):
            with release.coordinator_window(manifest, self.db, Mock(side_effect=['old','new']), rollback=False):
                pass

    def test_restored_files_resume_original_service_after_apply_error(self):
        manifest = {'files':[dict(target='/file', beforeSha256='old', sha256='new')]}
        self.states.side_effect = [self.live, self.down, self.down]
        with patch.object(release,'signal_coordinator'), patch.object(release,'await_coordinator_stop'), self.assertRaisesRegex(OSError, 'injected'):
            with release.coordinator_window(manifest, self.db, lambda p:'old', rollback=False):
                raise OSError('injected after native rollback')
        self.assertEqual([c.args[0][1] for c in self.commands.call_args_list], ['start','is-active'])

    def test_mixed_files_after_failure_keep_coordinator_stopped(self):
        self.states.side_effect = [self.live, self.down]
        manifest = {'files':[dict(target='/first', beforeSha256='old', sha256='new'),
                             dict(target='/second', beforeSha256='old', sha256='new')]}
        seen = {'first':'old','second':'old'}
        with patch.object(release,'signal_coordinator'), patch.object(release,'await_coordinator_stop'), self.assertRaisesRegex(ValueError,'mixed_or_unverified'):
            with release.coordinator_window(manifest,self.db,lambda path:seen[path.name],rollback=False):
                seen['first'] = 'new'
                raise OSError('injected rollback failure')
        self.commands.assert_not_called()


@unittest.skipUnless(sys.platform.startswith('linux'), 'requires Linux procfs and flock')
class NativeCoordinatorFence(unittest.TestCase):
    def test_open_ledger_inode_tracks_scheduler_keeper_and_writer_is_bounded(self):
        import fcntl
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder)/'control.sqlite3'
            conn = sqlite3.connect(db)
            try:
                conn.execute('CREATE TABLE durable_jobs(kind,state)')
                self.assertTrue(release.holds_ledger(os.getpid(), db))
            finally:
                conn.close()
            self.assertFalse(release.holds_ledger(os.getpid(), db))
            lock = Path(folder)/'price-writer.lock'
            with lock.open('wb') as owner, lock.open('rb') as publisher:
                fcntl.flock(owner, fcntl.LOCK_EX)
                with patch.object(release.time,'monotonic',side_effect=[0,181]):
                    with self.assertRaisesRegex(TimeoutError,'admin_writer_exceeded'):
                        release.wait_for_writer(publisher.fileno())
                fcntl.flock(owner, fcntl.LOCK_UN)
                release.wait_for_writer(publisher.fileno())
