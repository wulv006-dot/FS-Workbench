import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location('closeout_under_test', ROOT / 'tools/knowledge_closeout.py')
co = importlib.util.module_from_spec(spec)
spec.loader.exec_module(co)


class Closeout(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'knowledge').mkdir()
        (self.root / 'knowledge/index.json').write_text(json.dumps({'entries': []}), encoding='utf-8')
        self.runtime = 'releases/fs-dashboard/knowledge-layering-20261023/source/knowledge_catalog.py'
        p = self.root / self.runtime
        p.parent.mkdir(parents=True)
        p.write_text('offline fixture', encoding='utf-8')
        with patch.object(co.subprocess, 'check_output', return_value='a'*40):
            self.plan = co.plan(self.root, 'b'*40, [self.runtime])
        self.db = co.connect(self.root / 'ledger.sqlite3')
        self.addCleanup(self.db.close)
        self.id = co.register(self.db, self.plan)
        self.approval = dict(source='direct_user', message_reference='offline-simulation-one-user-confirmation',
                             plan_sha256=self.plan['plan_sha256'], actions=self.plan['steps'], extra_authorities=[])

    def done(self, name, readback):
        step = co.next_step(self.db, self.id)
        operation = co.begin(self.db, self.id, name)
        receipt = dict(status='completed', operation_id=operation, readback=readback,
                       scope_verified=True, evidence='offline-fixture-readback')
        co.record(self.db, self.id, name, receipt)
        return receipt

    def test_one_confirmation_finishes_whole_scope_and_second_run_is_noop(self):
        self.assertFalse(co.next_step(self.db, self.id)['mutation_allowed'])
        co.approve(self.db, self.id, self.approval)
        native_calls = []
        original = '# 人工内容\n\n[旧链接](https://example.invalid/kept)'
        page = original
        for name in self.plan['steps']:
            co.verify_workspace(self.db, self.id, self.root)
            native_calls.append(name)
            if name == 'notion_sync':
                candidate = co.notion_candidate(page, 'fixed-version link; no production strategy change', self.id)
                page = candidate['content']
                self.assertIn(original, page)
                self.assertFalse(co.notion_candidate(page, 'fixed-version link; no production strategy change', self.id)['changed'])
            self.done(name, {'operation': self.id + ':' + name, 'verified': True})
        self.assertEqual(native_calls, ['git_version', 'server_publish', 'load_readback', 'notion_sync'])
        self.assertEqual(co.next_step(self.db, self.id)['state'], 'completed')
        self.assertEqual(co.register(self.db, self.plan), self.id)
        self.assertEqual(co.next_step(self.db, self.id)['state'], 'completed')

    def test_changed_business_source_identifies_the_current_methods_for_review(self):
        sources = {
            'releases/d4-build-console/reconcile.py': {'fs.product.identity', 'fc.reporting.business'},
            'releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py': {'fc.marketing.attribution'},
            'releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_mid.py': {'fs.customer.lifecycle'},
            'releases/fc-coins/fc-pricing-v3-20261026/source/fc_pricing_v3/ledger.py': {'fc.pricing.v3', 'fc.reporting.business'},
        }
        for path, expected in sources.items():
            with self.subTest(path=path):
                self.assertTrue((ROOT / path).is_file())
                with patch.object(co.subprocess, 'check_output', return_value='a'*40):
                    plan = co.plan(ROOT, 'b'*40, [path])
                self.assertEqual(set(plan['affected_ids']), expected)
                self.assertTrue(plan['semantic_review_required'])

    def test_unknown_write_reconciles_original_id_without_second_publish(self):
        co.approve(self.db, self.id, self.approval)
        self.done('git_version', {'commit': 'c'*40})
        op = co.begin(self.db, self.id, 'server_publish')
        co.record(self.db, self.id, 'server_publish', dict(status='unknown', operation_id=op))
        self.assertFalse(co.next_step(self.db, self.id)['mutation_allowed'])
        with self.assertRaises(PermissionError):
            co.begin(self.db, self.id, 'server_publish')
        co.record(self.db, self.id, 'server_publish', dict(status='completed', operation_id=op,
                  readback={'original_release_id': op, 'previous_version_retained': True}, evidence='original-publisher-receipt', scope_verified=True))
        self.assertEqual(co.next_step(self.db, self.id)['name'], 'load_readback')

    def test_retry_before_write_keeps_same_approval_and_operation(self):
        co.approve(self.db, self.id, self.approval)
        op = co.begin(self.db, self.id, 'git_version')
        with self.assertRaisesRegex(ValueError, 'cannot_retry'):
            co.record(self.db, self.id, 'git_version', dict(status='retryable', operation_id=op))
        co.record(self.db, self.id, 'git_version', dict(status='retryable', operation_id=op, no_write_proven=True))
        self.assertEqual(co.begin(self.db, self.id, 'git_version'), op)

    def test_permission_scope_and_changed_files_stop(self):
        bad = dict(self.approval, extra_authorities=['new_credentials'])
        with self.assertRaises(PermissionError):
            co.approve(self.db, self.id, bad)
        co.approve(self.db, self.id, self.approval)
        (self.root / self.runtime).write_text('unapproved later change', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'scope_changed'):
            co.verify_workspace(self.db, self.id, self.root)
        op = co.begin(self.db, self.id, 'git_version')
        co.record(self.db, self.id, 'git_version', dict(status='denied', operation_id=op))
        self.assertEqual(co.next_step(self.db, self.id)['next_action'], 'reconcile_original_operation')

    def test_documents_do_not_schedule_restart_and_noop_other_changes(self):
        (self.root / 'knowledge/note.md').write_text('candidate', encoding='utf-8')
        with patch.object(co.subprocess, 'check_output', return_value='a'*40):
            doc = co.plan(self.root, 'b'*40, ['knowledge/note.md'])
            unrelated = co.plan(self.root, 'b'*40, [])
        self.assertFalse(doc['requires_restart'])
        self.assertEqual(doc['steps'], ['git_version', 'notion_sync'])
        self.assertEqual(unrelated['steps'], [])

    def test_native_plugin_change_requires_production_confirmation_and_isolated_restart_plan(self):
        name='releases/fs-dashboard/hermes-server-unify-20261022/fs_readonly/knowledge.py'
        p=self.root/name;p.parent.mkdir(parents=True);p.write_text('offline adapter')
        with patch.object(co.subprocess,'check_output',return_value='a'*40):
            value=co.plan(self.root,'b'*40,[name])
        self.assertTrue(value['production_confirmation_required'])
        self.assertFalse(value['business_rule_confirmation_required'])
        self.assertEqual(value['restart_scope'],'native_hermes_only_after_approval')
        self.assertEqual(value['notion_candidate']['status'],'candidate_not_effective')

    def test_unmapped_channel_rules_report_semantic_review_without_new_steps(self):
        names = ['releases/fs-dashboard/channel-effects-20261021/source/channel_mapping.json',
                 'releases/fs-dashboard/channel-effects-20261021/source/channel_source.py',
                 'releases/fs-dashboard/fs-business-baseline-20261021/source/coupon_channels.json']
        for name in names:
            with self.subTest(path=name), patch.object(co.subprocess, 'check_output', return_value='a'*40):
                value = co.plan(self.root, 'b'*40, [name])
                self.assertEqual(value['unmapped_rule_paths'], [name])
                self.assertTrue(value['semantic_review_required'])
                self.assertEqual(value['affected_ids'], [])
                self.assertEqual(value['steps'], [])
                self.assertFalse(value['business_rule_confirmation_required'])
                self.assertFalse(value['production_confirmation_required'])
                self.assertFalse(value['requires_restart'])

    def test_registered_channel_rule_has_no_unmapped_warning(self):
        name = 'releases/fs-dashboard/channel-effects-20261021/source/channel_mapping.json'
        (self.root / 'knowledge/index.json').write_text(json.dumps({'entries': [dict(
            id='channel.mapping', revision='test', layer='current', status='effective', source={'path': name})]}), encoding='utf-8')
        with patch.object(co.subprocess, 'check_output', return_value='a'*40):
            value = co.plan(self.root, 'b'*40, [name])
        self.assertEqual(value['unmapped_rule_paths'], [])
        self.assertFalse(value['semantic_review_required'])
        self.assertEqual(value['affected_ids'], ['channel.mapping'])
        self.assertEqual(value['steps'], ['git_version', 'server_publish', 'load_readback', 'notion_sync'])

    def test_unrelated_file_in_channel_module_has_no_semantic_warning(self):
        name = 'releases/fs-dashboard/channel-effects-20261021/source/README.md'
        with patch.object(co.subprocess, 'check_output', return_value='a'*40):
            value = co.plan(self.root, 'b'*40, [name])
        self.assertEqual(value['unmapped_rule_paths'], [])
        self.assertFalse(value['semantic_review_required'])
        self.assertEqual(value['affected_ids'], [])
        self.assertEqual(value['steps'], [])

    def test_navigation_changed_source_reports_review_without_expanding_scope(self):
        source = self.root / 'docs' / 'contract.md'
        source.parent.mkdir()
        source.write_text('## Reviewed rule\n<a name="explicit"></a>\n', encoding='utf-8')
        navigation = self.root / co.NAVIGATION
        navigation.write_text(
            '[rule](../docs/contract.md#reviewed-rule) and [also](../docs/contract.md#explicit)\n'
            + '[same page](#local)\n## Local\n', encoding='utf-8')
        with patch.object(co.subprocess, 'check_output', return_value='a'*40):
            value = co.plan(self.root, 'HEAD', ['docs/contract.md'])
            unrelated = co.plan(self.root, 'HEAD', ['docs/other.md'])
        self.assertEqual(value['navigation_review'], dict(
            path=co.NAVIGATION, changed_sources=['docs/contract.md'], invalid_links=[]))
        self.assertTrue(value['semantic_review_required'])
        self.assertFalse(value['business_rule_confirmation_required'])
        self.assertFalse(value['production_confirmation_required'])
        self.assertEqual(value['steps'], [])
        self.assertEqual(value['affected_ids'], [])
        self.assertNotIn('navigation_review', unrelated)
        self.assertNotIn('navigation_review', self.plan)  # Historical workspace without a navigator.

    def test_navigation_link_readback_reports_missing_files_and_anchors(self):
        name = 'knowledge/report data.md'
        source = self.root / name
        source.write_text('## Sales review\n## Sales review\n<a class="loc" id="explicit"></a>\n`<a id="example-only"></a>`\n<!-- ## Example only -->\n'
                          + '```md\n## Example only\n```\n', encoding='utf-8')
        (self.root / co.NAVIGATION).write_text(
            '[ok](report%20data.md#sales-review-1) and [alias](<report data.md#explicit>)\n'
            + '[broken](report%20data.md#example-only)\n[missing](gone.md)\n'
            + '`[not a link](ignored.md)`\n~~~md\n[example](ignored.md)\n~~~\n',
            encoding='utf-8')
        with patch.object(co.subprocess, 'check_output', return_value='a'*40):
            all_links = co.plan(self.root, 'HEAD', [co.NAVIGATION])['navigation_review']
            changed = co.plan(self.root, 'HEAD', [name])['navigation_review']
            deleted = co.plan(self.root, 'HEAD', ['knowledge/gone.md'])['navigation_review']
        bad_anchor = dict(target='report%20data.md#example-only', reason='missing_anchor')
        missing = dict(target='gone.md', reason='missing_file')
        self.assertEqual(all_links['invalid_links'], [bad_anchor, missing])
        self.assertEqual(changed['invalid_links'], [bad_anchor])
        self.assertEqual(deleted, dict(path=co.NAVIGATION, changed_sources=['knowledge/gone.md'], invalid_links=[missing]))

    def test_navigation_reports_a_changed_verbatim_quote_with_a_still_valid_anchor(self):
        source = self.root / 'knowledge' / 'rule.md'
        target = 'rule.md#receipt'
        quote = 'Use the `original` ID.\nKeep its receipt.'
        source.write_text('## Receipt\n\n' + quote, encoding='utf-8')
        (self.root / co.NAVIGATION).write_text(
            '> Use the `original` ID.\n> Keep its receipt.\n\n[Source](' + target + ')', encoding='utf-8')
        with patch.object(co.subprocess, 'check_output', return_value='a'*40):
            valid = co.plan(self.root, 'HEAD', [co.NAVIGATION])['navigation_review']
            source.write_text('<a name="receipt"></a>\n\n## Current evidence\n'
                              + quote.replace('receipt.', 'receipt!') + '\n\n## Archive\n' + quote, encoding='utf-8')
            drift = co.plan(self.root, 'HEAD', ['knowledge/rule.md'])['navigation_review']
        self.assertEqual(valid['invalid_links'], [])
        self.assertEqual(drift['changed_sources'], ['knowledge/rule.md'])
        self.assertEqual(drift['invalid_links'], [dict(target=target, reason='quote_mismatch')])

    def test_navigation_requires_an_external_document_for_each_quote(self):
        for ending in ('', 'ordinary text', '[self](#title)'):
            with self.subTest(ending=ending):
                (self.root / co.NAVIGATION).write_text('# Title\n> Evidence.\n\n' + ending, encoding='utf-8')
                result = co.navigation_review(self.root, [co.NAVIGATION])
                self.assertIn(dict(target=co.NAVIGATION, reason='missing_quote_source'), result['invalid_links'])

    def test_navigation_rejects_paths_outside_the_workspace(self):
        for target in ('../../outside.md', '%2e%2e/%2e%2e/outside.md', '/outside.md',
                       'file:///outside.md', '//host/share', 'C:/outside.md', '..%20/..%20/outside.md'):
            with self.subTest(target=target), patch.object(co.subprocess, 'check_output', return_value='a'*40):
                (self.root / co.NAVIGATION).write_text('[bad](' + target + ')', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'closeout_path_boundary'):
                    co.plan(self.root, 'HEAD', [co.NAVIGATION])

    def test_navigation_rejects_symlinks_including_a_directory_before_parent_segment(self):
        linked = self.root / 'alias'
        try:
            linked.symlink_to(self.root / 'knowledge', target_is_directory=True)
        except OSError as error:
            if os.name != 'nt' or getattr(error, 'winerror', None) != 1314:
                raise
            import _winapi
            _winapi.CreateJunction(str(self.root / 'knowledge'), str(linked))
        for target in ('../alias/index.json', '../alias/../knowledge/index.json'):
            with self.subTest(target=target), patch.object(co.subprocess, 'check_output', return_value='a'*40):
                (self.root / co.NAVIGATION).write_text('[bad](' + target + ')', encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'closeout_path_boundary'):
                    co.plan(self.root, 'HEAD', [co.NAVIGATION])

    def test_notion_preserves_manual_links_and_rejects_conflicting_same_marker(self):
        original = '人工段落\n[关键链接](https://example.invalid/reference)'
        once = co.notion_candidate(original, 'approved summary', self.id)['content']
        self.assertTrue(once.endswith(original))
        with self.assertRaisesRegex(ValueError, 'managed_block_conflict'):
            co.notion_candidate(once, 'different summary', self.id)

    def test_accepted_write_without_readback_is_not_completion(self):
        co.approve(self.db, self.id, self.approval)
        op = co.begin(self.db, self.id, 'git_version')
        with self.assertRaisesRegex(ValueError, 'readback_required'):
            co.record(self.db, self.id, 'git_version', dict(status='completed', operation_id=op))
