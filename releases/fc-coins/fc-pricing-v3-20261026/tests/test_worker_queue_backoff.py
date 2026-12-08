"""Queue conflicts preserve their records and yield instead of spinning on the lock."""
import ast
from contextlib import redirect_stderr
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call
import uuid


SOURCE = Path(__file__).resolve().parents[1] / 'source'


def load_functions(filename, names, scope):
    path = SOURCE / filename
    tree = ast.parse(path.read_text(encoding='utf-8'))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), 'exec'), scope)


class StopLoop(BaseException):pass


class WorkerQueueBackoff(unittest.TestCase):
    def test_heartbeat_pulse_limits_repeated_errors_and_reports_recovery(self):
        steps = Mock()
        stop = SystemExit(17)
        steps.heartbeat.side_effect = [
            OSError('disk busy'), OSError('disk busy'), OSError('disk busy'),
            ValueError('disk busy'), ValueError('different'), None, None, stop,
        ]
        steps.monotonic.side_effect = [100, 105, 160, 165, 170]
        scope = dict(heartbeat=steps.heartbeat, time=steps, sys=sys)
        load_functions('fc27_cloud_worker.py', {'pulse'}, scope)
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
            scope['pulse']()
        self.assertIs(raised.exception, stop)
        self.assertEqual([event for event in steps.mock_calls if event[0] != 'monotonic'],
                         [call.heartbeat(), call.sleep(5)] * 7 + [call.heartbeat()])
        self.assertEqual(stderr.getvalue().splitlines(), [
            'FC worker heartbeat failed (OSError): disk busy',
            'FC worker heartbeat failed (OSError): disk busy',
            'FC worker heartbeat failed (ValueError): disk busy',
            'FC worker heartbeat failed (ValueError): different',
            'FC worker heartbeat recovered',
        ])

    def test_pulse_does_not_catch_sleep_error(self):
        failure = OSError('sleep error')
        scope = dict(heartbeat=Mock(), time=SimpleNamespace(sleep=Mock(side_effect=failure)), sys=sys)
        load_functions('fc27_cloud_worker.py', {'pulse'}, scope)
        with self.assertRaises(OSError) as raised:
            scope['pulse']()
        self.assertIs(raised.exception, failure)
        scope['heartbeat'].assert_called_once()

    def test_manual_readonly_collection_reports_infeasible_without_hiding_unknown(self):
        for reason,business in [('pricing_v3_infeasible:NO_SAFE_COMMIT_PATH',True),('UNKNOWN',False)]:
            with self.subTest(reason=reason):
                job=dict(job_id='original',kind='collect',storefront=dict(status='ok'));saved=[]
                scope=dict(threading=SimpleNamespace(Thread=Mock()),heartbeat=Mock(),time=SimpleNamespace(sleep=Mock()),subprocess=SimpleNamespace(TimeoutExpired=TimeoutError),datetime=datetime,timezone=timezone,
                    recover_running_jobs=Mock(),retry_player_followups=Mock(),claim_next_job=Mock(side_effect=[job,StopLoop()]),handle=Mock(side_effect=ValueError(reason)),save_job=lambda row:saved.append(deepcopy(row)))
                load_functions('fc27_cloud_worker.py', {'main', 'pulse'}, scope)
                with self.assertRaises(StopLoop):scope['main']()
                self.assertEqual(len(saved),1)
                if business:
                    self.assertEqual(saved[0]['status'],'ready');self.assertEqual(saved[0]['result']['status'],'INFEASIBLE');self.assertNotIn('error',saved[0])
                else:
                    self.assertEqual(saved[0]['status'],'failed');self.assertEqual(saved[0]['error'],'UNKNOWN')

    def test_queue_errors_back_off_without_claiming_or_replaying_work(self):
        for failure in ('retry_player_followups','claim_next_job'):
            with self.subTest(failure=failure):
                scope=dict(threading=SimpleNamespace(Thread=Mock()),heartbeat=Mock(),time=SimpleNamespace(sleep=Mock()),
                    recover_running_jobs=Mock(),retry_player_followups=Mock(),claim_next_job=Mock())
                scope[failure].side_effect=[ValueError('queue_claim_needs_reconcile'),StopLoop()]
                load_functions('fc27_cloud_worker.py', {'main', 'pulse'}, scope)
                with self.assertRaises(StopLoop):scope['main']()
                scope['time'].sleep.assert_called_once_with(2)
                if failure=='retry_player_followups':scope['claim_next_job'].assert_not_called()
                scope['recover_running_jobs'].assert_called_once_with()


class WorkerSupersessionHeartbeat(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for name in ('jobs', 'executions', 'player-sync', 'state'):
            (self.root / name).mkdir()
        self.pid, self.cid = (str(uuid.uuid4()) for _ in range(2))
        self.job = f'jobs/{self.pid}.json'
        self.player = f'player-sync/{self.pid}.json'
        self.coin = f'executions/{self.cid}.json'
        self.receipt = f'rollback/player-reconcile-v2-{self.pid}-supersession/supersession-receipt.json'
        (self.root / self.receipt).parent.mkdir(parents=True)
        marker = dict(superseding_coin_execution_id=self.cid, player_revision=21, readback_proof_sha256='proof')
        self.write(self.job, dict(kind='player_sync', job_id=self.pid, status='superseded', supersession=marker,
                                  created_at='2026-12-08T02:00:00+01:00'))
        self.write(self.player, dict(status='superseded', supersession=marker))
        self.write(self.coin, dict(execution_id=self.cid, status='CONFIRMED', sync_confirmed=True,
                                   created_at='2026-12-08T01:30:00Z'))
        self.write('policy.json', dict(enabled=True, revision=21))
        self.receipt_data = dict(status='superseded', player_job_id=self.pid, marker=marker,
                                 after_sha256={name: self.digest(name) for name in (self.job, self.player)},
                                 basis_sha256={self.coin: self.digest(self.coin)})
        self.write(self.receipt, self.receipt_data)
        self.gate = dict(player_job_id=self.pid, coin_execution_id=self.cid,
                         after_sha256=self.receipt_data['after_sha256'])

        # Use the real validation with fixture-backed reads in place of root-only descriptor I/O.
        self.read = Mock(side_effect=lambda name: (self.root / name).read_bytes())
        scope = dict(ROOT=self.root, JOBS=self.root / 'jobs', json=json, datetime=datetime, timezone=timezone,
                     os=SimpleNamespace(scandir=os.scandir, stat=os.stat, getpid=os.getpid,
                                        chown=Mock(), chmod=Mock()), _player_sync_job_index={},
                     atomic_json=lambda path, row: self.write(path.relative_to(self.root), row),
                     supersession_bytes=self.read, supersession_receipt=lambda _: self.load(self.receipt),
                     load_player_sync_policy=lambda: self.load('policy.json'))
        load_functions('automation_tick.py', {'superseded_basis', 'latest_confirmed_coin', 'utc'}, scope)
        load_functions('fc27_cloud_worker.py', {'_job_entries', '_job_file_key', '_latest_superseded_player_job',
                                               'heartbeat'}, scope)
        self.scope = scope

    def write(self, name, row):
        (self.root / name).write_text(json.dumps(row), encoding='utf-8')

    def load(self, name):
        return json.loads((self.root / name).read_text(encoding='utf-8'))

    def digest(self, name):
        return hashlib.sha256((self.root / name).read_bytes()).hexdigest()

    def heartbeat(self):
        self.scope['heartbeat']()
        return self.load('state/worker-heartbeat.json').get('supersession_gate')

    def test_warm_heartbeat_reads_only_latest_job_and_rechecks_policy_receipt_and_hashes(self):
        older = f'jobs/{uuid.uuid4()}.json'
        self.write(older, dict(kind='player_sync', status='failed', created_at='2026-12-08T00:59:00Z'))
        historical = [f'jobs/{uuid.uuid4()}.json' for _ in range(20)]
        for name in historical:
            self.write(name, dict(kind='auto_cycle', status='ready'))
        self.assertEqual(self.heartbeat(), self.gate)
        for name in historical + [older]:
            self.assertIn(call(name), self.read.call_args_list)
        self.read.reset_mock()
        self.assertEqual(self.heartbeat(), self.gate)
        self.assertEqual([record for record in self.read.call_args_list if record.args[0].startswith('jobs/')],
                         [call(self.job), call(self.job)])

        for filename, changed in (
            ('policy.json', dict(enabled=True, revision=22)),
            (self.receipt, dict(self.receipt_data, after_sha256={self.job: 'bad-hash'})),
            (self.receipt, dict(self.receipt_data, basis_sha256={self.coin: 'bad-hash'})),
            (self.player, dict(status='superseded', supersession={})),
        ):
            with self.subTest(filename=filename, changed=changed):
                original = self.load(filename)
                self.write(filename, changed)
                self.assertIsNone(self.heartbeat())
                self.write(filename, original)
                self.assertEqual(self.heartbeat(), self.gate)

    def test_in_place_edit_changes_latest_selection_and_deleted_job_restores_gate(self):
        other = f'jobs/{uuid.uuid4()}.json'
        self.write(other, dict(kind='collect', status='ready'))
        self.assertEqual(self.heartbeat(), self.gate)
        self.write(other, dict(kind='player_sync', status='ready', created_at='2026-12-08T01:01:00Z'))
        self.assertIsNone(self.heartbeat())
        (self.root / other).unlink()
        self.assertEqual(self.heartbeat(), self.gate)
        self.assertNotIn(Path(other).name, {key[0] for key in self.scope['_player_sync_job_index']})


if __name__=='__main__':unittest.main()
