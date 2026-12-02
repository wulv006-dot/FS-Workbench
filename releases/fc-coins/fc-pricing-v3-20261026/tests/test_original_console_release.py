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

    def test_another_unresolved_execution_or_running_job_blocks(self):
        other = self.root/'executions/other.json'
        other.write_text('{}')
        with self.assertRaisesRegex(ValueError,'other_execution_unresolved'):
            release.check_admission(self.fc, OPERATION)
        other.unlink()
        self.db.execute("INSERT INTO durable_jobs VALUES ('running')")
        self.db.commit()
        with self.assertRaisesRegex(ValueError,'coordinator_busy'):
            release.check_admission(self.fc, OPERATION)
        self.read.assert_not_called()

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
