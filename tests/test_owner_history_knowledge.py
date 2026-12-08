"""The owner's real reader against a published, offline catalog. No service or model calls."""
import copy
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'releases/fs-dashboard/knowledge-layering-20261023/source'),
                str(ROOT / 'releases/fs-dashboard/hermes-fc-pilot-20261013'),
                str(ROOT / 'releases/fs-dashboard/hermes-conversation-20261018/source')]
import prepare_owner_history_knowledge as history
from prepare_owner_history_knowledge import capture, overlay
import knowledge_catalog as catalog

spec = importlib.util.spec_from_file_location('owner_history_native', ROOT / capture.NATIVE_SOURCE)
native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(native)


class OwnerHistory(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.snapshot, self.fs, self.stage = (self.root / name for name in ('snapshot', 'fs', 'stage'))
        self.commit = 'a' * 40
        repo_index = json.loads((ROOT / 'knowledge/index.json').read_bytes())
        self.historical = {r['id']: copy.deepcopy(r) for r in repo_index['entries'] if r['id'] in history.HISTORY_IDS}
        self.assertEqual(set(native.OWNER_HISTORY), set(self.historical))
        self.catalog_name = 'knowledge-releases/predecessor/index.json'
        self.source_root = 'knowledge-releases/predecessor/sources'
        rows, payloads = [], {}
        self.bodies = {}
        for row in self.historical.values():
            src = row['source']
            body = (ROOT / src['path']).read_bytes().replace(b'\r\n', b'\n')
            self.bodies[row['id']] = body
            if 'lootbar' in row['id']:
                src['canonical_path'] = src['path']
                src['path'] = 'overlay/prior/' + src['path']
            payloads[self.source_root + '/' + src['path']] = body
            rows.append(row)
        # Embedded citation paths and IDs in a current page are not grants.
        cited = self.historical['fs.experience.archive-cycle']['source']['path']
        body = ('Current page. [archive](' + cited + ') fs.candidate.layering').encode()
        sample = dict(rows[0], revision='current', layer='current', status='effective', modules=['FS', 'FC27'],
                      source=dict(path='current.md', sha256=overlay.sha(body)))
        self.default_ids = ['fc.pricing.constraints', *['fs.fixture.' + str(n) for n in range(20)]]
        rows.extend(dict(sample, id=identity) for identity in self.default_ids)
        rows.append(dict(sample, id='fc.pricing.constraints', revision='legacy-market-replay-20261128', layer='archive', status='archived'))
        self.candidates = {'fs.candidate.layering', 'fc.dashboard.category'}
        rows.extend(dict(sample, id=i, layer='candidate', status='pending') for i in self.candidates)
        payloads[self.source_root + '/current.md'] = body
        self.index = dict(contract=catalog.CONTRACT, source_commit='b'*40, release_state='published', release='fixture',
                          source_root=self.source_root, entries=rows)
        payloads[self.catalog_name] = overlay.encoded(self.index)
        baseline = b'baseline fixture'
        self.manager = dict(owner='wulv', project='FS', channel='fs', task_types=['conversation', 'report', 'data'],
                            modules=['FS', 'FC27'], entry_ids=self.default_ids, catalog=self.catalog_name,
                            sha256=overlay.sha(payloads[self.catalog_name]),
                            baseline_compatibility=dict(mode='retain_full_baseline', sha256=overlay.sha(baseline)))
        self.member = dict(self.manager, owner='member', entry_ids=self.default_ids[:1])
        self.policy = dict(contract='fs-knowledge-load-policy-v1', requests={'old-report': copy.deepcopy(self.member)},
                           task_routes=dict(enabled=True, routes=[self.manager, self.member]), native=dict(routes=[]))
        overlay.write_payloads(self.fs, {**payloads, 'knowledge-load-policy.json': overlay.encoded(self.policy)})
        self.protected = {overlay.FS_RUNTIME_ROOT + n: overlay.sha(b) for n, b in payloads.items()}
        self.protected.update({overlay.BASELINE_TARGET: overlay.sha(baseline),
                               '/opt/fs-hermes-fc/conversation_knowledge.py': '51c43f9eeb9c27f686bdd576fe00755a29b6e5921826e4677fd9d81d01c776d5',
                               '/opt/fs-hermes-fc/fs_native_knowledge.py': '72291f0b1e9b62999347973f564b7fbfaebd2f2b14391b36da4b8f8b24e0bff7'})
        overlay.write_payloads(self.snapshot, {'business-baseline.md': baseline,
                               self.catalog_name: payloads[self.catalog_name], 'policy.json': overlay.encoded(self.policy)})
        self.write_preflight()
        self.adapter = native.NativeKnowledge(self.fs, receipt_root=self.root/'receipts')

    def write_preflight(self):
        info = dict(captured_at='offline', protected=self.protected, immutable_directories=[],
                    runtime={n: {'ActiveState': 'active'} for n in ('fs-business-range.service', 'fs-hermes-fc.service')})
        (self.snapshot/'preflight.json').write_bytes(overlay.encoded(info))

    @staticmethod
    def source(root, commit, name):
        raw = (root/name).read_bytes()
        if name == capture.HOST_SOURCE:
            return raw.replace(b'\r\n', b'\n')
        return raw.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n') if name == capture.NATIVE_SOURCE else raw

    def prepare(self):
        with patch.object(overlay, 'git_bytes', side_effect=self.source):
            return history.prepare(ROOT, self.snapshot, self.stage, self.commit)

    def pin(self, owner, turn, *, private_business_chat=True):
        info = dict(owner=owner, platform='api_server', session_id='session-' + owner, profile_name='profile-' + owner)
        pin = self.adapter.pin_fs_task(info, turn, authorize=lambda current, task: current == info and task == turn,
                                       private_business_chat=private_business_chat)
        return self.adapter.activate_task(info, turn, turn, pin_sha256=pin['receipt_sha256'])

    def call(self, owner, turn, tool, **args):
        return self.adapter.call(tool, args, session_id='session-' + owner, task_id=turn)

    def test_three_targets_and_pinned_full_page_history_default_and_member_boundaries(self):
        prior = self.pin('wulv', 'old')
        result = self.prepare()
        policy_raw = (self.stage/'candidate/runtime/knowledge-load-policy.json').read_bytes()
        expected = copy.deepcopy(self.policy)
        expected['task_routes']['routes'][0]['private_business_history_entry_ids'] = sorted(self.historical)
        self.assertEqual(json.loads(policy_raw), expected)
        self.assertEqual({r['candidate'] for r in result['manifest']['files']},
                         {'runtime/knowledge-load-policy.json', 'runtime/fs_native_knowledge.py', 'runtime/conversation_knowledge.py'})
        self.assertFalse(result['manifest']['releaseReady'])
        (self.fs/'knowledge-load-policy.json').write_bytes(policy_raw)
        report = catalog.report_selection(self.fs, dict(kind='hermes_report'), owner='wulv')
        self.assertEqual({r['id'] for r in report['entries']}, set(self.default_ids))
        self.assertTrue(all(identity not in catalog.context(report) for identity in self.historical))
        self.assertEqual(len(self.index['entries']), 32)
        self.assertEqual(len({r['id'] for r in self.index['entries']}), 31)
        with prior:
            old = self.call('wulv', 'old', 'fs_get_knowledge_index', history=True)
            self.assertEqual(len(old['entries']), 22)
            for identity in self.historical:
                with self.assertRaisesRegex(ValueError, 'entry_scope'):
                    self.call('wulv', 'old', 'fs_read_knowledge', modules=['FS', 'FC27'], entry_ids=[identity], history=True)
        with self.pin('wulv', 'new') as pin:
            self.assertTrue(all(i not in self.adapter.pin_prompt(pin) for i in self.historical))
            current = self.call('wulv', 'new', 'fs_get_knowledge_index')
            full = self.call('wulv', 'new', 'fs_get_knowledge_index', history=True)
            self.assertEqual(len(current['entries']), 21)
            self.assertEqual(len(full['entries']), 30)
            self.assertFalse(self.candidates.intersection(r['id'] for r in full['entries']))
            self.assertTrue(all('content' not in r for r in full['entries']))
            read = lambda **args: self.call('wulv', 'new', 'fs_read_knowledge', modules=['FS', 'FC27'], **args)
            self.assertEqual(len(read()['entries']), 21)
            for identity, row in self.historical.items():
                with self.subTest(identity=identity):
                    with self.assertRaisesRegex(ValueError, 'entry_scope'):
                        read(entry_ids=[identity])
                    listed = next(r for r in full['entries'] if r['id'] == identity and r['layer'] == row['layer'])
                    entry = read(entry_ids=[identity], revision=listed['revision'], history=True)['entries'][0]
                    self.assertEqual(entry['content'].encode(), self.bodies[identity])
                    self.assertEqual(entry['content_sha256'], row['source']['sha256'])
                    self.assertEqual(read(entry_ids=[identity], revision='another', history=True)['entries'], [])
            for outside in [*self.candidates, self.historical['fs.experience.archive-cycle']['source']['path']]:
                with self.assertRaisesRegex(ValueError, 'entry_scope'):
                    read(entry_ids=[outside], history=True)
        with self.pin('member', 'member-turn'):
            for identity in self.historical:
                with self.assertRaisesRegex(ValueError, 'entry_scope'):
                    self.call('member', 'member-turn', 'fs_read_knowledge', modules=['FS', 'FC27'], entry_ids=[identity], history=True)

    def test_host_pins_eight_only_for_the_persisted_private_business_turn(self):
        import conversation_knowledge as host
        import conversation_native

        self.manager['private_business_history_entry_ids'] = sorted(self.historical)
        (self.fs/'knowledge-load-policy.json').write_bytes(overlay.encoded(self.policy))
        store = SimpleNamespace(path=self.root/'store.db', db=contextlib.nullcontext,
                                _owned=lambda db, owner, cid: {'session_id': 'sid'})
        service = SimpleNamespace(store=store, hermes=SimpleNamespace(root=self.fs, authorizer=lambda owner: True),
                                  workspace=SimpleNamespace(root=self.root), authorized=lambda binding: True)
        environment = {'profile': self.root/'profiles'/conversation_native.sha(b'wulv')}
        reports = Mock()
        controller = SimpleNamespace(atomic=lambda path, data, *, mode: path.write_bytes(overlay.encoded(data)))
        modules = {'native_reports': reports, 'controller': controller, 'fs_native_knowledge': native}
        with patch.dict(sys.modules, modules):
            for kind, private, pricing, count in [('conversation', 1, None, 30), ('report', 0, None, 22),
                                                 ('data', 0, None, 22), ('pricing', 0, {'mode': 'daily_review'}, 22),
                                                 ('quick', 0, None, 22), ('inconsistent-pricing', 1, {'mode': 'daily_review'}, 22)]:
                with self.subTest(kind=kind):
                    binding = dict(owner='wulv', session_id='sid', conversation_id='cid', turn_id=kind)
                    # All three selections use the same production policy row. Pricing has a conversation selection.
                    reports.find.return_value = {'id': kind} if kind in ('report', 'data') else None
                    if reports.find.return_value:
                        reports.saved_selection.return_value = catalog.task_selection(
                            self.fs, owner='wulv', project='FS', channel='fs', task_type=kind)
                    service.row = Mock(return_value=dict(binding=binding, private_business_sol=private,
                                                          pricing_context=pricing, stopped=0))
                    reference = host.lock_knowledge(service, binding, environment)
                    def read(name, **args):
                        return host.host_call(service, binding, dict(binding=binding, reference=reference,
                                              operation='read', name=name, arguments=args))
                    current = read('fs_get_knowledge_index')
                    explicit = read('fs_get_knowledge_index', history=True)
                    self.assertEqual((len(current['entries']), len(explicit['entries'])), (21, count))
                    self.assertFalse(self.candidates.intersection(row['id'] for row in explicit['entries']))
                    for identity, original in self.historical.items():
                        args = dict(history=True, entry_ids=[identity], revision=original['revision'], modules=['FS', 'FC27'])
                        if kind == 'conversation':
                            self.assertEqual(read('fs_read_knowledge', **args)['entries'][0]['content_sha256'],
                                             original['source']['sha256'])
                        else:
                            with self.assertRaisesRegex(ValueError, 'entry_scope'):
                                read('fs_read_knowledge', **args)
                    with self.assertRaisesRegex(ValueError, 'tool_fields'):
                        read('fs_get_knowledge_index', history=True, private_business_chat=True)

            # Stop between checking the purpose and signing the pin must still reject the original turn.
            binding = dict(owner='wulv', session_id='sid', conversation_id='cid', turn_id='stopped')
            row = dict(binding=binding, private_business_sol=1, pricing_context=None, stopped=0)
            service.row = Mock(side_effect=[row, dict(row, stopped=1)])
            reports.find.return_value = None
            with self.assertRaisesRegex(PermissionError, 'fs_unauthorized'):
                host.lock_knowledge(service, binding, environment)

    def test_data_connector_for_same_owner_keeps_its_original_history_and_cannot_read_private_pages(self):
        from fs_mcp_connector.knowledge import KnowledgeService
        from types import SimpleNamespace
        # KnowledgeService only reads principal.subject. A stand-in keeps this test off
        # fs_mcp_connector.portal, which imports httpx (installed only for connector PRs).
        def Principal(subject, session_cookie):
            return SimpleNamespace(subject=subject, session_cookie=session_cookie)
        self.manager['history_entry_ids'] = ['fc.pricing.constraints']
        self.manager['private_business_history_entry_ids'] = sorted(self.historical)
        (self.fs/'knowledge-load-policy.json').write_bytes(overlay.encoded(self.policy))
        connector = KnowledgeService(self.fs, catalog, lambda *args: True, redact=lambda body: body)
        principal = Principal('wulv', 'MMOEXP_AUTH=fixture')
        visible = connector.index(principal, history=True)['entries']
        self.assertEqual(len(visible), 22)
        self.assertFalse(self.historical.keys() & {row['id'] for row in visible})
        legacy = connector.read(principal, 'fc.pricing.constraints', revision='legacy-market-replay-20261128', history=True)
        self.assertEqual(legacy['entry']['layer'], 'archive')
        for identity, row in self.historical.items():
            with self.subTest(identity=identity), self.assertRaisesRegex(PermissionError, 'history_scope_denied'):
                connector.read(principal, identity, revision=row['revision'], history=True)

    def test_mismatched_live_routes_and_unregistered_private_ids_refuse_new_pins(self):
        self.manager['private_business_history_entry_ids'] = sorted(self.historical)
        unchanged = copy.deepcopy(self.policy)
        for field, value in [('sha256', '0'*64), ('modules', ['FS']), ('entry_ids', self.default_ids[:1]),
                             ('profile_name', 'different'), ('owner', 'different'), ('task_types', ['data']),
                             ('private_business_history_entry_ids', [*self.historical, 'fs.candidate.layering'])]:
            changed = copy.deepcopy(unchanged)
            changed['task_routes']['routes'][0][field] = value
            with self.subTest(field=field), patch.object(catalog, 'load_policy', side_effect=[unchanged, changed]):
                with self.assertRaisesRegex(ValueError, 'private_route_changed|private_history_scope'):
                    self.pin('wulv', 'inconsistent-' + field)

    def test_revision_or_same_revision_file_conflict_rejects_grant(self):
        self.index['entries'][0]['source']['sha256'] = 'c'*64
        raw = overlay.encoded(self.index)
        (self.snapshot/self.catalog_name).write_bytes(raw)
        self.manager['sha256'] = overlay.sha(raw)
        (self.snapshot/'policy.json').write_bytes(overlay.encoded(self.policy))
        with self.assertRaisesRegex(ValueError, 'revision_or_source_changed'):
            self.prepare()
        self.assertFalse(self.stage.exists())

    def test_native_pin_checks_owner_and_whole_page_hash_on_a_new_catalog(self):
        self.manager['private_business_history_entry_ids'] = list(self.historical)
        self.member['history_entry_ids'] = list(self.historical)
        (self.fs/'knowledge-load-policy.json').write_bytes(overlay.encoded(self.policy))
        with self.assertRaisesRegex(ValueError, 'history_entry_scope'):
            self.pin('member', 'new')
        row = self.index['entries'][0]
        row['source'] = dict(path='different.md', sha256=overlay.sha(b'different body'), hash_basis='utf8_lf')
        raw = overlay.encoded(self.index)
        self.manager['sha256'] = overlay.sha(raw)
        overlay.write_payloads(self.fs, {self.catalog_name: raw, self.source_root + '/different.md': b'different body',
                                         'knowledge-load-policy.json': overlay.encoded(self.policy)})
        with self.assertRaisesRegex(ValueError, 'history_revision_scope'):
            self.pin('wulv', 'new')

    def test_changed_raw_source_blocks_even_with_matching_metadata(self):
        row = self.index['entries'][0]
        self.protected[overlay.FS_RUNTIME_ROOT + self.source_root + '/' + row['source']['path']] = 'd'*64
        self.write_preflight()
        with self.assertRaisesRegex(ValueError, 'protected_source_changed'):
            self.prepare()
        self.assertFalse(self.stage.exists())

    def test_public_pack_stages_offline_without_any_business_page(self):
        package, unpacked = self.root/'public.zip', self.root/'public'
        receipt = io.StringIO()
        def git_blob(argv, *, cwd):
            commit, name = argv[-1].split(':', 1)
            return self.source(cwd, commit, name)
        with patch.object(capture.subprocess, 'check_output', side_effect=git_blob), contextlib.redirect_stdout(receipt):
            capture.public_source_pack(ROOT, self.commit, package, owner_history=True)
        with zipfile.ZipFile(package) as archive:
            self.assertEqual(set(archive.namelist()), {*capture.HISTORY_INPUTS, 'navigation-public-files.json'})
            self.assertFalse(any(r['source']['path'] in archive.namelist() for r in self.historical.values()))
            archive.extractall(unpacked)
        trusted = json.loads(receipt.getvalue())['manifest_sha256']
        with patch.object(overlay, 'git_bytes', side_effect=AssertionError('server unexpectedly needed Git')):
            result = history.prepare(unpacked, self.snapshot, self.stage, self.commit, manifest_sha=trusted)
        self.assertEqual(len(result['manifest']['files']), 3)
        with self.assertRaisesRegex(ValueError, 'source_scope'):
            capture.verified_public_reader(unpacked, self.commit, trusted)

    def test_publisher_rejects_widened_route_and_extra_target(self):
        manifest = self.prepare()['manifest']
        publisher = overlay.pinned_module(ROOT, self.commit, capture.KNOWLEDGE_PUBLISHER, source_reader=self.source)
        path = self.stage/'candidate'/publisher.POLICY_FILE
        updated = json.loads(path.read_bytes())
        updated['task_routes']['routes'][1]['history_entry_ids'] = list(self.historical)
        path.write_bytes(overlay.encoded(updated))
        with self.assertRaisesRegex(ValueError, 'unrelated_policy_change'):
            publisher.check_owner_history(manifest, self.stage)
        manifest['files'].append(dict(manifest['files'][0], candidate='artifact/index.json'))
        with self.assertRaisesRegex(ValueError, 'exact_scope'):
            publisher.targets(manifest)
