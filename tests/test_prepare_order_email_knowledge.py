"""Isolated offline overlay tests; no network, publisher execution or Git writes."""
import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import sys
from unittest import mock
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('email_overlay', ROOT / 'tools/prepare_order_email_knowledge.py')
builder = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builder)
COMMIT = 'a' * 40
PRICING_SOURCE = 'docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md'
PARAMETER_SOURCE = 'docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md'
WEEKLY_HEADING = '### 每周定位溢价修复（2026-11-17）'
PRICING_SECTIONS = {
    'fc.pricing.constraints': {'start': '## 财务、竞品和地区', 'end': WEEKLY_HEADING},
    'fc.pricing.v3': {'start': WEEKLY_HEADING},
    'fs.pricing.parameter-identity': {'start': '## 6. 金币价格管理：四个同名陷阱', 'end': '## 7. 折扣码、订单来源与流量归因'},
}


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def row(identity, revision, path, data, layer='current', status='effective'):
    return dict(id=identity, revision=revision, layer=layer, status=status, modules=['FS'],
                owner='fixture', effective_at='2026-11-11', authority='git', source_commit='a' * 40,
                supersedes=[], provenance=[{'kind': 'fixture'}],
                source=dict(path=path, sha256=builder.sha(data), hash_basis='utf8_lf'))


class OverlayTest(unittest.TestCase):
    def setUp(self):
        def pinned_fixture(root, commit, name):
            self.assertEqual(commit, COMMIT)
            return (Path(root) / name).read_bytes()
        patch = mock.patch.object(builder, 'git_bytes', side_effect=pinned_fixture)
        patch.start()
        self.addCleanup(patch.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.snapshot, self.output = self.base / 'snapshot', self.base / 'stage'
        self.old = {}
        task, native = [], []
        for n in range(3):
            prefix = 'knowledge-releases/old-' + str(n)
            sources = prefix + '/sources'
            baseline = ('old baseline ' + str(n) + '\r\n').encode()
            fc = ('independent FC revision ' + str(n)).encode()
            entries = [row('fs.data.sources', 'old-' + str(n), 'baseline.md', baseline.replace(b'\r\n', b'\n')),
                       row('fc.pricing.v3', 'live-fc-' + str(n), 'fc.md', fc),
                       row('fs.data.sources', 'history-' + str(n), 'baseline.md', baseline.replace(b'\r\n', b'\n'), 'archive', 'superseded')]
            index = dict(contract='fs-knowledge-index-v1', release='old-' + str(n), release_state='published',
                         source_commit='a' * 40, source_root=sources, entries=entries)
            raw = builder.encoded(index)
            name = prefix + '/index.json'
            write(self.snapshot / name, raw)
            write(self.snapshot / sources / 'baseline.md', baseline)
            write(self.snapshot / sources / 'fc.md', fc)
            write(self.snapshot / sources / 'unreferenced.txt', b'keep me exactly\r\n')
            self.old[name] = (copy.deepcopy(index), raw)
            route = dict(catalog=name, sha256=builder.sha(raw), modules=['FS'], owner='fixture-' + str(n),
                         baseline_compatibility={'mode': 'retain_full_baseline', 'sha256': 'b' * 64},
                         reviewed_skills={'source': 'approved_current'}, history_entry_ids=['fs.data.sources'])
            if n == 2:
                route.update(platform='desktop', profile_name='default', session_ids=['original-session'])
                native.append(route)
            else:
                route.update(entry_ids=['fs.data.sources', 'fc.pricing.v3'], channel='fs', project='FS',
                             task_types=['conversation'], thread_id=None)
                task.append(route)
        self.policy = dict(contract='fs-knowledge-load-policy-v1', requests={},
                           task_routes={'enabled': True, 'routes': task},
                           native={'enabled': True, 'routes': native, 'readonly_sessions': {'unchanged': ['binding']}})
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))

    def prepare(self):
        return builder.prepare(ROOT, self.snapshot, self.output, COMMIT)

    def navigation_snapshot(self, reference_rows=(), public_sources=None, navigation_entry=None):
        identity = 'mmoexp.knowledge.navigation'
        path = 'knowledge/navigation.md'
        content = (ROOT / path).read_bytes() if navigation_entry else b'Public navigation for approved knowledge methods.\n'
        template = navigation_entry or row(identity, 'mmoexp-navigation-fc-pricing-v1', path, content)
        template['context_mode'] = 'on_demand'
        original_reader = builder.git_bytes
        def git_source(root, commit, name):
            if name == 'knowledge/index.json':
                return builder.encoded({'entries': [template, *reference_rows]})
            if name == path:
                return content
            if public_sources and name in public_sources:
                return public_sources[name]
            return original_reader(root, commit, name)
        patch = mock.patch.object(builder, 'git_bytes', side_effect=git_source)
        patch.start()
        self.addCleanup(patch.stop)
        manager = self.policy['task_routes']['routes'][0]
        manager.update(owner='wulv', task_types=['report', 'data', 'conversation'])
        baseline = b'original business baseline'
        write(self.snapshot / 'business-baseline.md', baseline)
        for route in builder.routes(self.policy):
            route['baseline_compatibility']['sha256'] = builder.sha(baseline)
        self.policy['requests']['shared-catalog'] = copy.deepcopy(manager)
        raw = builder.encoded(self.policy)
        write(self.snapshot / 'policy.json', raw)
        protected = {builder.FS_RUNTIME_ROOT + f.relative_to(self.snapshot).as_posix(): builder.sha(f.read_bytes())
                     for f in (self.snapshot / 'knowledge-releases').rglob('*') if f.is_file()}
        protected[builder.BASELINE_TARGET] = builder.sha(baseline)
        reader = (ROOT / builder.MODULE / 'source/knowledge_catalog.py').read_bytes()
        write(self.snapshot / 'knowledge_catalog.py', reader)
        protected['/opt/fs-hermes-fc/knowledge_catalog.py'] = builder.sha(reader)
        info = dict(captured_at='2026-12-01', protected=protected, immutable_directories=[],
                    runtime={u: {'ActiveState': 'active'} for u in ('fs-hermes-fc.service','fs-business-range.service')})
        write(self.snapshot / 'preflight.json', builder.encoded(info))
        return template

    def prepare_navigation(self):
        return builder.prepare(ROOT, self.snapshot, self.output, COMMIT, mmoexp_navigation=True)

    def pricing_navigation_snapshot(self, *, current_v3=None, reserve_path=False, v3_status='effective', missing_heading=False):
        manager = self.policy['task_routes']['routes'][0]
        manager['entry_ids'].extend(['fc.pricing.constraints', 'fs.pricing.parameter-identity'])
        manager['modules'].append('FC27')
        prior = json.loads((self.snapshot / manager['catalog']).read_bytes())
        sources = self.snapshot / prior['source_root']
        revision = 'pricing-fixture-v2'
        contract = ('Fixture preamble.\n## 财务、竞品和地区\nConstraints fixture.\n\n'
                    + WEEKLY_HEADING + '\nWeekly fixture.\n').encode()
        parameters = PRICING_SECTIONS['fs.pricing.parameter-identity']
        public = {PRICING_SOURCE: contract if not missing_heading else b'Fixture without sections.',
                  PARAMETER_SOURCE: (parameters['start'] + '\nParameter fixture.\n' + parameters['end'] + '\n').encode()}
        templates = []
        for identity, selector in PRICING_SECTIONS.items():
            parameter = identity == 'fs.pricing.parameter-identity'
            path = PARAMETER_SOURCE if parameter else PRICING_SOURCE
            template = row(identity, revision, path, public[path])
            template['modules'] = ['FS', 'FC27'] if parameter else ['FC27']
            template['source']['selector'] = selector.copy()
            template['supersedes'] = [identity + '@prior-fixture']
            templates.append(template)
            data = b'Old fixture.'
            is_current = identity == 'fc.pricing.v3' and current_v3 is not None
            if is_current:
                data = current_v3
            old = row(identity, revision if is_current else 'prior-fixture', identity + '.md', data)
            if identity == 'fc.pricing.v3':
                old['status'] = v3_status
            old.update(modules=['FS', 'FC27'] if parameter else ['FC27', 'local-fixture'],
                       owner='fixture-owner', local_note='retain')
            write(sources / old['source']['path'], data)
            previous = next((r for r in prior['entries'] if r['id'] == identity), None)
            if previous is None:
                prior['entries'].append(old)
            else:
                prior['entries'][prior['entries'].index(previous)] = old
        if reserve_path:
            path = 'overlay/' + revision + '/' + PRICING_SOURCE
            data = b'Source belonging to an archived fixture.'
            prior['entries'].append(row('fc.pricing.v3', 'archived-fixture', path, data, 'archive', 'superseded'))
            write(sources / path, data)
        raw = builder.encoded(prior)
        write(self.snapshot / manager['catalog'], raw)
        manager['sha256'] = builder.sha(raw)
        nav = self.navigation_snapshot(templates, public)
        nav['source_references'] = {r['id']: r['revision'] for r in templates}
        return nav, templates, prior

    def test_navigation_updates_authorized_references_from_shared_and_separate_git_sources(self):
        nav, templates, prior = self.pricing_navigation_snapshot()
        # The reader in the snapshot uses the default inline context for the parameter entry.
        next(r for r in templates if r['id'] == 'fs.pricing.parameter-identity')['context_mode'] = 'on_demand'
        manager = self.policy['task_routes']['routes'][0]
        result = self.prepare_navigation()
        stage = self.output / 'candidate'
        index = json.loads((stage / 'artifact/index.json').read_bytes())
        by_id = {r['id']: r for r in index['entries'] if r['layer'] == 'current'}
        self.assertEqual(by_id[nav['id']]['source_references'], nav['source_references'])
        self.assertEqual(by_id['fc.pricing.constraints']['source']['path'], by_id['fc.pricing.v3']['source']['path'])
        self.assertEqual(by_id['fs.pricing.parameter-identity']['source']['canonical_path'], PARAMETER_SOURCE)
        self.assertNotIn('context_mode', by_id['fs.pricing.parameter-identity'])
        catalog = builder.pinned_module(ROOT, COMMIT, builder.MODULE + '/source/knowledge_catalog.py')
        selected_lines = {'fc.pricing.v3': 'Weekly fixture.', 'fc.pricing.constraints': 'Constraints fixture.',
                          'fs.pricing.parameter-identity': 'Parameter fixture.'}
        for identity, selector in PRICING_SECTIONS.items():
            updated = by_id[identity]
            self.assertEqual(updated['revision'], nav['source_references'][identity])
            self.assertEqual(updated['source_commit'], COMMIT)
            self.assertEqual(updated['source']['selector'], selector)
            previous = next(r for r in prior['entries'] if r['id'] == identity and r['layer'] == 'current')
            self.assertEqual(updated['modules'], previous['modules'])
            self.assertEqual(updated['owner'], 'fixture-owner')
            self.assertEqual(updated['local_note'], 'retain')
            data = (stage / 'artifact/sources' / updated['source']['path']).read_bytes()
            self.assertEqual(builder.sha(data), updated['source']['sha256'])
            expected = selector['start'] + '\n' + selected_lines[identity]
            self.assertEqual(catalog.extract(data.decode(), selector), expected)
            self.assertFalse((stage / 'artifact/sources' / (identity + '.md')).exists())
            self.assertEqual((self.snapshot / prior['source_root'] / (identity + '.md')).read_bytes(), b'Old fixture.')
        self.assertEqual(json.loads((stage / 'artifact/originals/root/index.json').read_bytes()), prior)
        self.assertEqual([r for r in index['entries'] if r['id'] not in {*PRICING_SECTIONS, nav['id']}],
                         [r for r in prior['entries'] if r['id'] not in PRICING_SECTIONS])
        policy = json.loads((stage / 'runtime/knowledge-load-policy.json').read_bytes())
        updated_manager = policy['task_routes']['routes'][0]
        expected = copy.deepcopy(self.policy)
        expected['task_routes']['routes'][0].update(catalog=updated_manager['catalog'], sha256=updated_manager['sha256'],
                                                     entry_ids=[*manager['entry_ids'], nav['id']])
        self.assertEqual(policy, expected)
        self.assertFalse(result['manifest']['businessWrites'])

    def test_reporting_navigation_publishes_the_complete_data_method_including_final_newline(self):
        identity = 'fc.reporting.data'
        source = 'knowledge/reporting/fc27-monthly/DATA.md'
        data = b'First report section.\n\nLast report section.\n'
        template = row(identity, 'new-report', source, data)
        template['supersedes'] = [identity + '@old-report']
        manager = self.policy['task_routes']['routes'][0]
        manager['entry_ids'].append(identity)
        prior = json.loads((self.snapshot / manager['catalog']).read_bytes())
        previous = b'Earlier report method.\n'
        prior['entries'].append(row(identity, 'old-report', 'report.md', previous))
        write(self.snapshot / prior['source_root'] / 'report.md', previous)
        raw = builder.encoded(prior)
        write(self.snapshot / manager['catalog'], raw)
        manager['sha256'] = builder.sha(raw)
        nav = self.navigation_snapshot([template], {source: data})
        nav['source_references'] = {identity: template['revision']}
        self.prepare_navigation()
        artifact = self.output / 'candidate/artifact'
        published = json.loads((artifact / 'index.json').read_bytes())
        method = next(r for r in published['entries'] if r['id'] == identity)
        self.assertEqual(method['revision'], 'new-report')
        self.assertNotIn('selector', method['source'])
        self.assertEqual((artifact / 'sources' / method['source']['path']).read_bytes(), data)

    def test_navigation_retains_a_current_reference_exactly_and_preserves_a_colliding_historical_source(self):
        content = (WEEKLY_HEADING + '\nWeekly fixture.').encode()
        _, _, prior = self.pricing_navigation_snapshot(current_v3=content, reserve_path=True)
        self.prepare_navigation()
        stage = self.output / 'candidate/artifact'
        index = json.loads((stage / 'index.json').read_bytes())
        self.assertEqual([r for r in index['entries'] if r['id'] == 'fc.pricing.v3'],
                         [r for r in prior['entries'] if r['id'] == 'fc.pricing.v3'])
        for old in (r for r in prior['entries'] if r['id'] == 'fc.pricing.v3'):
            path = old['source']['path']
            self.assertEqual((stage / 'sources' / path).read_bytes(), (self.snapshot / prior['source_root'] / path).read_bytes())
        changed = next(r for r in index['entries'] if r['id'] == 'fc.pricing.constraints')
        self.assertEqual(changed['source']['path'], 'overlay/' + changed['revision'] + '/' + changed['id'] + '/' + PRICING_SOURCE)

    def test_business_navigation_updates_only_pinned_entries_on_the_existing_manager_route(self):
        rows = json.loads((ROOT / 'knowledge/index.json').read_bytes())['entries']
        current = {r['id']: r for r in rows if r['layer'] == 'current' and r['status'] == 'effective'}
        nav = current['mmoexp.knowledge.navigation']
        references = nav['source_references']
        manager = self.policy['task_routes']['routes'][0]
        manager['modules'] = ['FS', 'FC27']
        prior = json.loads((self.snapshot / manager['catalog']).read_bytes())
        catalog = builder.pinned_module(ROOT, COMMIT, builder.MODULE + '/source/knowledge_catalog.py')
        prior['entries'] = []
        originals = {}
        for identity, entry in current.items():
            source = entry['source']
            canonical = (ROOT / source['path']).read_text(encoding='utf-8')
            body = catalog.extract(canonical, source.get('selector')).encode()
            revision = entry['revision']
            if (identity in references or identity == nav['id']) and entry['supersedes']:
                revision = entry['supersedes'][-1].split('@')[1]
                body = ('Previous text for ' + identity).encode()
            elif identity in {'fs.finance.procurement', 'fs.customer.identity', 'fc.marketing.attribution'}:
                body += b'\n'
            original = row(identity, revision, identity + '.md', body)
            original.update(owner='original-owner', modules=entry['modules'])
            if 'context_mode' in entry:
                original['context_mode'] = entry['context_mode']
            prior['entries'].append(original)
            write(self.snapshot / prior['source_root'] / original['source']['path'], body)
            originals[identity] = body
        raw = builder.encoded(prior)
        manager['sha256'] = builder.sha(raw)
        write(self.snapshot / manager['catalog'], raw)
        self.navigation_snapshot([current[identity] for identity in references], navigation_entry=nav)
        manager['entry_ids'] = list(current)
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        self.prepare_navigation()
        artifact = self.output / 'candidate/artifact'
        updated = {r['id']: r for r in json.loads((artifact / 'index.json').read_bytes())['entries']}
        self.assertEqual(set(updated), set(current))
        for old in prior['entries']:
            identity = old['id']
            new = updated[identity]
            if identity in references or identity == nav['id']:
                self.assertEqual(new['revision'], current[identity]['revision'])
                if identity in references:
                    self.assertEqual((new['owner'], new['modules']), (old['owner'], old['modules']))
            else:
                self.assertEqual(new, old)
                self.assertEqual((artifact / 'sources' / new['source']['path']).read_bytes(), originals[identity])
        after = json.loads((self.output / 'candidate/runtime/knowledge-load-policy.json').read_bytes())
        self.assertEqual(after['task_routes']['routes'][0]['entry_ids'], manager['entry_ids'])
        self.assertEqual(after['requests'], self.policy['requests'])
        self.assertEqual(after['native'], self.policy['native'])

    def test_navigation_rejects_conflicting_git_rows_and_incorrect_reference_pins_sources_or_selectors(self):
        nav, templates, _ = self.pricing_navigation_snapshot()
        original = copy.deepcopy(templates[0])
        identity = original['id']
        templates.append(dict(original, revision='other-revision'))
        with self.assertRaisesRegex(ValueError, 'canonical_current_required'):
            self.prepare_navigation()
        templates.pop()
        for change, error in (
            ({'revision': 'different-pin'}, 'navigation_reference_git_source'),
            ({'source': dict(original['source'], path='other.md')}, 'navigation_reference_git_source'),
            ({'source': dict(original['source'], selector=PRICING_SECTIONS['fc.pricing.v3'])}, 'navigation_reference_git_source'),
            ({'source': dict(original['source'], sha256='c' * 64)}, 'canonical_source_changed'),
            ({'supersedes': [identity + '@wrong-predecessor']}, 'navigation_reference_predecessor_changed'),
        ):
            with self.subTest(change=change):
                templates[0] = dict(original, **change)
                with self.assertRaisesRegex(ValueError, error):
                    self.prepare_navigation()
        templates[0] = original
        nav['source_references']['fs.customer.identity'] = 'test-revision'
        with self.assertRaisesRegex(ValueError, 'navigation_reference_scope'):
            self.prepare_navigation()

    def test_navigation_requires_existing_effective_grant_for_each_reference(self):
        self.pricing_navigation_snapshot()
        manager = self.policy['task_routes']['routes'][0]
        manager['entry_ids'].remove('fc.pricing.constraints')
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        with self.assertRaisesRegex(ValueError, 'navigation_reference_grant_required'):
            self.prepare_navigation()
        manager['entry_ids'].append('fc.pricing.constraints')
        manager['modules'].remove('FC27')
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        with self.assertRaisesRegex(ValueError, 'navigation_reference_current_selection_required'):
            self.prepare_navigation()

    def test_navigation_refuses_different_selected_text_at_the_same_reference_revision(self):
        self.pricing_navigation_snapshot(current_v3=(WEEKLY_HEADING + '\nDifferent fixture.').encode())
        with self.assertRaisesRegex(ValueError, 'navigation_reference_new_revision_required:fc.pricing.v3'):
            self.prepare_navigation()

    def test_navigation_requires_unique_section_even_when_full_git_sha_matches(self):
        self.pricing_navigation_snapshot(missing_heading=True)
        with self.assertRaisesRegex(ValueError, 'knowledge_section_conflict'):
            self.prepare_navigation()

    def test_navigation_rejects_granted_reference_without_an_effective_current_row(self):
        self.pricing_navigation_snapshot(v3_status='superseded')
        with self.assertRaisesRegex(ValueError, 'navigation_reference_current_selection_required'):
            self.prepare_navigation()

    def test_navigation_offline_builder_resolves_references_from_the_verified_public_pack(self):
        nav, _, _ = self.pricing_navigation_snapshot()
        with mock.patch.object(sys, 'path', [str(ROOT/'tools'), *sys.path]):
            import capture_mmoexp_navigation_snapshot as capture
            package, root = self.base / 'public.zip', self.base / 'public'

            def fixture_blob(argv, *, cwd):
                commit, name = argv[2].split(':', 1)
                return builder.git_bytes(cwd, commit, name)

            receipt = io.StringIO()
            with contextlib.redirect_stdout(receipt), mock.patch.object(capture.subprocess, 'check_output', side_effect=fixture_blob):
                capture.public_source_pack(ROOT, COMMIT, package)
            with zipfile.ZipFile(package) as archive:
                archive.extractall(root)
            with mock.patch.object(builder, 'git_bytes', side_effect=AssertionError('offline_stage_used_git')):
                builder.prepare(root, self.snapshot, self.output, COMMIT, mmoexp_navigation=True,
                                offline_navigation_source_sha=json.loads(receipt.getvalue())['manifest_sha256'])
        index = json.loads((self.output / 'candidate/artifact/index.json').read_bytes())
        self.assertEqual({r['id']: r['revision'] for r in index['entries'] if r['id'] in PRICING_SECTIONS},
                         nav['source_references'])

    def test_navigation_copies_only_owner_catalog_and_pins_others_even_if_they_shared_it(self):
        template = self.navigation_snapshot()
        old_route = self.policy['task_routes']['routes'][0]
        result = self.prepare_navigation()
        self.assertEqual(result['catalog_count'], 1)
        stage = self.output / 'candidate'
        policy = json.loads((stage / 'runtime/knowledge-load-policy.json').read_bytes())
        updated = policy['task_routes']['routes'][0]
        self.assertEqual(updated['entry_ids'], old_route['entry_ids'] + [template['id']])
        self.assertNotEqual(updated['catalog'], old_route['catalog'])
        self.assertEqual(policy['native'], self.policy['native'])
        self.assertEqual(policy['requests'], self.policy['requests'])
        self.assertEqual(policy['task_routes']['routes'][1:], self.policy['task_routes']['routes'][1:])
        index = json.loads((stage / 'artifact/index.json').read_bytes())
        self.assertEqual(index['entries'][:-1], self.old[old_route['catalog']][0]['entries'])
        nav = index['entries'][-1]
        body = (stage / 'artifact/sources' / nav['source']['path']).read_bytes()
        self.assertEqual(builder.sha(body), template['source']['sha256'])
        manifest = result['manifest']
        checks = {r['path']:r['sha256'] for r in manifest['unchangedRequired']}
        self.assertEqual(checks[builder.FS_RUNTIME_ROOT + old_route['catalog']], old_route['sha256'])
        policy_item = next(r for r in manifest['files'] if r['candidate'].startswith('runtime/'))
        self.assertEqual(policy_item['beforeSha256'], builder.sha((self.snapshot/'policy.json').read_bytes()))
        # Editing a second route or an original entry after preparing the stage is rejected by the publisher.
        publisher = builder.pinned_module(ROOT, COMMIT, builder.MODULE + '/deploy/release.py')
        policy['native']['routes'][0]['catalog'] = updated['catalog']
        write(stage/'runtime/knowledge-load-policy.json', builder.encoded(policy))
        with self.assertRaisesRegex(ValueError, 'unrelated_policy_change'):
            publisher.check_navigation(manifest, stage)
        index['entries'][0]['revision'] = 'tampered'
        write(stage/'artifact/index.json', builder.encoded(index))
        with self.assertRaisesRegex(ValueError, 'catalog_scope'):
            publisher.check_navigation(manifest, stage)

    def test_navigation_reader_patch_is_cas_bound_first_and_rolls_back_with_original_fence(self):
        self.navigation_snapshot()
        reviewed = (self.snapshot/'knowledge_catalog.py').read_bytes().replace(b'\r\n', b'\n')
        start, end = reviewed.index(b'    parts = []', reviewed.index(b'def context(value):')), reviewed.index(b'\n\n\ndef load_policy(root):')
        old_return = (
            b"    return header + '\\n'.join(\n"
            b"        '<knowledge-entry id=\"' + r['id'] + '\" revision=\"' + r['revision'] + '\" sha256=\"' + r['content_sha256'] + '\">\\n'\n"
            b"        + r['content'] + '\\n</knowledge-entry>' for r in value['entries'])")
        original = (reviewed[:start] + old_return + reviewed[end:]).replace(b'\n', b'\r\n')
        self.assertEqual(builder.sha(original), 'ffd8e82a25fc2a756122418751eaeb41105da944df74b274cf3c2d974f7b33e2')
        write(self.snapshot / 'knowledge_catalog.py', original)
        info = json.loads((self.snapshot/'preflight.json').read_bytes())
        target = '/opt/fs-hermes-fc/knowledge_catalog.py'
        info['protected'][target] = builder.sha(original)
        write(self.snapshot/'preflight.json', builder.encoded(info))
        manifest = self.prepare_navigation()['manifest']
        patch = manifest['navigationReaderPatch']
        self.assertEqual(patch['before_sha256'], builder.sha(original))
        self.assertNotIn(target, [r['path'] for r in manifest['unchangedRequired']])
        targets = [r for r in manifest['files'] if r['candidate'].startswith('runtime/')]
        self.assertEqual([r['target'] for r in targets], [target, builder.FS_RUNTIME_ROOT + 'knowledge-load-policy.json'])
        self.assertEqual(targets[0]['sha256'], patch['after_sha256'])
        publisher = builder.pinned_module(ROOT, COMMIT, builder.MODULE + '/deploy/release.py')
        with self.assertRaisesRegex(ValueError, 'predecessor_changed'):
            publisher.navigation_reader_patch(original + b' ', b'unreviewed')
        with self.assertRaisesRegex(ValueError, 'unreviewed_change'):
            publisher.navigation_reader_patch(original, b'unreviewed')
        write(self.output/'approved-manifest.json', builder.encoded(manifest))
        with mock.patch.object(publisher, 'HERE', self.output):
            base = publisher.load_base()
        self.assertEqual(base.hermes_admission_fence.__name__, 'hermes_admission_fence')
        with self.assertRaisesRegex(ValueError, 'admission_fence_required'):
            base.restart_for(manifest)

        # Both services can begin listening after the frozen publisher's first 50 probes.
        fence = mock.Mock(root=self.base)
        write(self.base / 'run/fs-hermes-fc/api-key', b'fixture-key')
        probes = {}
        def late_listener(request, timeout):
            url = request if isinstance(request, str) else request.full_url
            probes[url] = probes.get(url, 0) + 1
            if probes[url] <= 50:
                raise ConnectionRefusedError('fixture: listener still starting')
            if url.endswith('/v1/capabilities'):
                self.assertEqual(request.get_header('Authorization'), 'Bearer fixture-key')
                return io.BytesIO(b'{"tools":[]}')
            self.assertEqual(url, 'http://127.0.0.1:8931/health')
            return io.BytesIO(b'{"ok":true}')
        with mock.patch('subprocess.run', return_value=mock.Mock(returncode=0)) as run, \
                mock.patch('urllib.request.urlopen', side_effect=late_listener), mock.patch('time.sleep'):
            base.restart_for(manifest, fence)
        fence.stop_then_unlock_database.assert_called_once_with()
        self.assertEqual([call.args[0][2] for call in run.call_args_list if call.args[0][1] == 'restart'],
                         ['fs-hermes-fc.service', 'fs-business-range.service'])
        write(self.output / 'release_readiness.py', b'raise RuntimeError("unexpected helper")')
        with mock.patch.object(publisher, 'HERE', self.output), self.assertRaisesRegex(ValueError, 'readiness_adapter_drift'):
            publisher.load_base()

    def test_offline_navigation_export_pins_git_blobs_and_rejects_stage_edits(self):
        with mock.patch.object(sys, 'path', [str(ROOT/'tools'), *sys.path]):
            import capture_mmoexp_navigation_snapshot as capture
            package = self.base/'public.zip'
            output = self.base/'export'
            receipt = io.StringIO()
            def git_blob(argv, *, cwd):
                self.assertEqual(argv[:2], ['git','show'])
                self.assertEqual(cwd, ROOT)
                commit, name = argv[2].split(':', 1)
                self.assertEqual(commit, COMMIT)
                self.assertIn(name, capture.PUBLIC_INPUTS)
                if name == 'knowledge/index.json':
                    return b'{"entries":[]}'
                return ('public fixture ' + name).encode()
            with contextlib.redirect_stdout(receipt), mock.patch.object(capture.subprocess, 'check_output', side_effect=git_blob):
                capture.public_source_pack(ROOT, COMMIT, package)
            proof = json.loads(receipt.getvalue())
            self.assertEqual(proof['sha256'], builder.sha(package.read_bytes()))
            with zipfile.ZipFile(package) as archive:
                self.assertEqual(set(archive.namelist()), set(capture.PUBLIC_INPUTS) | {'navigation-public-files.json'})
                archive.extractall(output)
            read = capture.verified_public_reader(output, COMMIT, proof['manifest_sha256'])
            self.assertEqual(read(output, COMMIT, 'knowledge/navigation.md'), b'public fixture knowledge/navigation.md')
            self.assertEqual(read(output, COMMIT, PRICING_SOURCE), ('public fixture ' + PRICING_SOURCE).encode())
            self.assertEqual(read(output, COMMIT, PARAMETER_SOURCE), ('public fixture ' + PARAMETER_SOURCE).encode())
            with self.assertRaisesRegex(ValueError, 'source_scope'):
                read(output, COMMIT, '../other')
            write(output/'knowledge/navigation.md', b'changed')
            with self.assertRaisesRegex(ValueError, 'public_file_changed'):
                read(output, COMMIT, 'knowledge/navigation.md')
            with self.assertRaisesRegex(ValueError, 'manifest_changed'):
                capture.verified_public_reader(output, COMMIT, 'b'*64)

    def test_navigation_rejects_unscoped_path_and_nonowner_widening(self):
        template = self.navigation_snapshot()
        template['source']['path'] = 'knowledge/private.md'
        with self.assertRaisesRegex(ValueError, 'navigation_git_source_scope'):
            self.prepare_navigation()
        template['source']['path'] = 'knowledge/navigation.md'
        template['revision'] = '../escape'
        with self.assertRaisesRegex(ValueError, 'navigation_git_source_scope'):
            self.prepare_navigation()
        template['revision'] = 'valid-v1'
        self.policy['task_routes']['routes'][1]['entry_ids'].append(template['id'])
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        with self.assertRaisesRegex(ValueError, 'navigation_nonmanager_grant'):
            self.prepare_navigation()

    def test_navigation_rejects_stale_nonowner_catalog_and_public_text_hash(self):
        template = self.navigation_snapshot()
        template['source']['sha256'] = 'c' * 64
        with self.assertRaisesRegex(ValueError, 'canonical_source_changed'):
            self.prepare_navigation()
        other = self.snapshot / self.policy['native']['routes'][0]['catalog']
        other.write_bytes(other.read_bytes() + b' ')
        with self.assertRaisesRegex(ValueError, 'navigation_route_catalog_cas'):
            self.prepare_navigation()

    def test_email_only_refresh_keeps_route_ids_live_entries_and_baseline(self):
        catalog_name = next(iter(self.old))
        index, _ = self.old[catalog_name]
        email = b'old published email policy'
        index['entries'].append(row(builder.EMAIL, 'old-email', 'email.md', email))
        write(self.snapshot / index['source_root'] / 'email.md', email)
        raw = builder.encoded(index)
        write(self.snapshot / catalog_name, raw)
        route = self.policy['task_routes']['routes'][0]
        route['entry_ids'].append(builder.EMAIL)
        route['sha256'] = builder.sha(raw)
        policy_raw = builder.encoded(self.policy)
        write(self.snapshot / 'policy.json', policy_raw)
        baseline = b'live production baseline'
        write(self.snapshot / 'business-baseline.md', baseline)
        for route in builder.routes(self.policy):
            route['baseline_compatibility']['sha256'] = builder.sha(baseline)
        policy_raw = builder.encoded(self.policy)
        write(self.snapshot / 'policy.json', policy_raw)
        protected = {builder.FS_RUNTIME_ROOT + p.relative_to(self.snapshot).as_posix(): builder.sha(p.read_bytes())
                     for p in (self.snapshot / 'knowledge-releases').rglob('*') if p.is_file()}
        protected[builder.BASELINE_TARGET] = builder.sha(baseline)
        write(self.snapshot / 'preflight.json', builder.encoded(dict(captured_at='2026-11-18', protected=protected,
              immutable_directories=[], runtime={u: {'ActiveState': 'active'} for u in
                  ('fs-hermes-fc.service', 'fs-business-range.service')})))
        manifest = builder.prepare(ROOT, self.snapshot, self.output, COMMIT, email_only=True)['manifest']
        runtime = [r for r in manifest['files'] if r['candidate'].startswith('runtime/')]
        self.assertEqual(len(runtime), 1)
        self.assertEqual(runtime[0]['beforeSha256'], builder.sha(policy_raw))
        final = json.loads((self.output / 'candidate' / runtime[0]['candidate']).read_bytes())
        self.assertEqual([r.get('entry_ids') for r in builder.routes(final)],
                         [r.get('entry_ids') for r in builder.routes(self.policy)])
        updated = json.loads((self.output / 'candidate/artifact/index.json').read_bytes())
        self.assertEqual([r for r in updated['entries'] if r['id'] != builder.EMAIL],
                         [r for r in index['entries'] if r['id'] != builder.EMAIL])
        email_row = next(r for r in updated['entries'] if r['id'] == builder.EMAIL)
        self.assertIn(builder.EMAIL + '@old-email', email_row['supersedes'])

    def test_customer_lifecycle_updates_the_existing_entry_and_binds_the_baseline(self):
        identity = builder.CUSTOMER_LIFECYCLE
        name = next(iter(self.old))
        index = copy.deepcopy(self.old[name][0])
        before = b'old complete baseline'
        after = b'current complete baseline'
        old_text = b'old customer lifecycle'
        new_text = b'new customer lifecycle'
        index['entries'].append(row(identity, 'old-customer', 'customer.md', old_text))
        raw = builder.encoded(index)
        write(self.snapshot / name, raw)
        write(self.snapshot / index['source_root'] / 'customer.md', old_text)
        task = self.policy['task_routes']['routes'][0]
        task['entry_ids'].append(identity)
        task['sha256'] = builder.sha(raw)
        for route in builder.routes(self.policy):
            route['baseline_compatibility']['sha256'] = builder.sha(before)
        policy_raw = builder.encoded(self.policy)
        write(self.snapshot / 'policy.json', policy_raw)
        write(self.snapshot / 'business-baseline.md', before)
        protected = {builder.FS_RUNTIME_ROOT + p.relative_to(self.snapshot).as_posix(): builder.sha(p.read_bytes())
                     for p in (self.snapshot / 'knowledge-releases').rglob('*') if p.is_file()}
        protected[builder.BASELINE_TARGET] = builder.sha(before)
        write(self.snapshot / 'preflight.json', builder.encoded(dict(captured_at='2026-11-25', protected=protected,
            immutable_directories=[], runtime={u: {'ActiveState': 'active'}
                for u in ('fs-hermes-fc.service', 'fs-business-range.service')})))

        template = row(identity, builder.CUSTOMER_LIFECYCLE_REVISION, 'customer.md', new_text)
        template['supersedes'] = [identity + '@old-customer']
        canonical = dict(entries=[template])
        paths = {
            'knowledge/index.json': builder.encoded(canonical),
            builder.BASELINE_SOURCE: after,
            builder.BASELINE_SOURCE.replace('.md', '.provenance.json'): builder.encoded(dict(
                contract='fc-current-baseline-patch-v1', runtime_source=builder.BASELINE_SOURCE,
                before_sha256=builder.sha(before), after_sha256=builder.sha(after), canonical_sha256='a' * 64)),
            'customer.md': new_text,
        }
        git_bytes = builder.git_bytes

        def resolve(root, commit, file):
            return paths[file] if file in paths else git_bytes(root, commit, file)

        with mock.patch.object(builder, 'git_bytes', side_effect=resolve):
            result = builder.prepare(ROOT, self.snapshot, self.output, COMMIT, customer_lifecycle=True)
        manifest = result['manifest']
        self.assertEqual(manifest['baselinePatch']['contract'], builder.CUSTOMER_BASELINE_PATCH)
        self.assertEqual(manifest['baselinePatch']['before_sha256'], builder.sha(before))
        self.assertFalse(manifest['releaseReady'])

        candidate = self.output / 'candidate'
        final = json.loads((candidate / 'runtime/knowledge-load-policy.json').read_bytes())
        for original, updated in zip(builder.routes(self.policy), builder.routes(final)):
            self.assertEqual(original.get('entry_ids'), updated.get('entry_ids'))
            self.assertEqual(updated['baseline_compatibility']['sha256'], builder.sha(after))
        installed = json.loads((candidate / 'artifact/index.json').read_bytes())
        updated = next(r for r in installed['entries'] if r['id'] == identity)
        self.assertEqual(updated['revision'], builder.CUSTOMER_LIFECYCLE_REVISION)
        self.assertIn(identity + '@old-customer', updated['supersedes'])
        self.assertEqual([r for r in installed['entries'] if r['id'] != identity], index['entries'][:-1])
        native = json.loads((candidate / 'artifact/catalog-2/index.json').read_bytes())
        self.assertFalse(any(r['id'] == identity for r in native['entries']))

        template['supersedes'] = []
        paths['knowledge/index.json'] = builder.encoded(canonical)
        with mock.patch.object(builder, 'git_bytes', side_effect=resolve):
            with self.assertRaisesRegex(ValueError, 'customer_lifecycle_predecessor_changed'):
                builder.prepare(ROOT, self.snapshot, self.base / 'invalid-predecessor', COMMIT,
                                customer_lifecycle=True)

    def test_independent_catalogs_preserved_and_selected(self):
        result = self.prepare()
        self.assertEqual(result['catalog_count'], 3)
        manifest = result['manifest']
        self.assertFalse(manifest['releaseReady'])
        self.assertTrue(manifest['knowledgeOnly'])
        self.assertFalse(manifest['businessWrites'])
        self.assertFalse(manifest['timersChanged'])
        runtime = [r for r in manifest['files'] if r['candidate'].startswith('runtime/')]
        self.assertEqual([r['candidate'] for r in runtime], ['runtime/knowledge-load-policy.json'])
        self.assertTrue(all(r['beforeSha256'] is None for r in manifest['files']))
        policy = json.loads((self.output / 'candidate/runtime/knowledge-load-policy.json').read_bytes())
        self.assertEqual(policy['native']['readonly_sessions'], self.policy['native']['readonly_sessions'])
        module = builder.pinned_module(ROOT, COMMIT, builder.MODULE + '/source/knowledge_catalog.py')
        for before, after in zip(builder.routes(self.policy), builder.routes(policy)):
            before_other = {k: v for k, v in before.items() if k not in ('catalog', 'sha256', 'entry_ids')}
            self.assertEqual(before_other, {k: v for k, v in after.items() if k not in ('catalog', 'sha256', 'entry_ids')})
            if 'entry_ids' in before:
                self.assertEqual(after['entry_ids'], before['entry_ids'] + [builder.EMAIL])
            selected = module.select(self.output / 'validation-fs-root', after['catalog'], after['sha256'], after['modules'], after.get('entry_ids'))
            self.assertEqual(selected['status'], 'available')
            index = json.loads((self.output / 'validation-fs-root' / after['catalog']).read_bytes())
            old, raw = self.old[before['catalog']]
            self.assertEqual([r for r in index['entries'] if r['id'] == 'fc.pricing.v3'], [old['entries'][1]])
            self.assertIn(old['entries'][2], index['entries'])
            tree = self.output / 'validation-fs-root' / index['source_root']
            self.assertEqual((tree / 'baseline.md').read_bytes(), (self.snapshot / old['source_root'] / 'baseline.md').read_bytes())
            self.assertEqual((tree / 'unreferenced.txt').read_bytes(), b'keep me exactly\r\n')
            for r in index['entries']:
                if r['id'] in builder.OVERLAYS and r['layer'] == 'current':
                    self.assertTrue(r['source']['path'].startswith('overlay/'))
                    self.assertEqual((tree / r['source']['path']).read_bytes(), builder.git_bytes(ROOT, COMMIT, r['source']['canonical_path']))
            self.assertIn(raw, [p.read_bytes() for p in (self.output / 'candidate/artifact/originals').rglob('index.json')])
        for r in manifest['files']:
            self.assertEqual(builder.sha((self.output / 'candidate' / r['candidate']).read_bytes()), r['sha256'])
        self.assertEqual((self.output / 'release.py').read_bytes(), builder.git_bytes(ROOT, COMMIT, builder.MODULE + '/deploy/release.py'))

    def test_missing_candidate_retained_without_becoming_current(self):
        name = next(iter(self.old))
        index = copy.deepcopy(self.old[name][0])
        index['entries'].append(row('fs.optional.candidate', 'draft', 'missing.md', b'draft', 'candidate', 'proposed'))
        raw = builder.encoded(index)
        write(self.snapshot / name, raw)
        self.policy['task_routes']['routes'][0]['sha256'] = builder.sha(raw)
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        self.prepare()
        current = json.loads((self.output / 'candidate/artifact/index.json').read_bytes())
        self.assertIn(index['entries'][-1], current['entries'])
        self.assertFalse((self.output / 'candidate/artifact/sources/missing.md').exists())

    def test_catalog_drift_rejected(self):
        name = next(iter(self.old))
        write(self.snapshot / name, b'{}')
        with self.assertRaisesRegex(ValueError, 'snapshot_catalog_changed'):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_source_drift_rejected(self):
        old = next(iter(self.old.values()))[0]
        write(self.snapshot / old['source_root'] / 'fc.md', b'wrong')
        with self.assertRaisesRegex(ValueError, 'snapshot_source_changed'):
            self.prepare()

    def test_path_escape_rejected(self):
        self.policy['task_routes']['routes'][0]['catalog'] = '../escape.json'
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        with self.assertRaisesRegex(ValueError, 'unsafe_snapshot_path'):
            self.prepare()

    def test_full_commit_and_existing_output_required(self):
        with self.assertRaisesRegex(ValueError, 'full_source_commit_required'):
            builder.prepare(ROOT, self.snapshot, self.output, 'HEAD')
        self.output.mkdir()
        with self.assertRaisesRegex(ValueError, 'stage_already_exists'):
            self.prepare()

    def test_repeated_catalog_and_request_bindings(self):
        request = copy.deepcopy(self.policy['task_routes']['routes'][0])
        self.policy['requests']['original-request'] = request
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        self.assertEqual(self.prepare()['catalog_count'], 3)
        policy = json.loads((self.output / 'candidate/runtime/knowledge-load-policy.json').read_bytes())
        self.assertEqual(policy['requests']['original-request']['owner'], request['owner'])
        self.assertEqual(policy['requests']['original-request']['catalog'], policy['task_routes']['routes'][0]['catalog'])

    def test_repeated_catalog_hash_conflict_rejected(self):
        request = copy.deepcopy(self.policy['task_routes']['routes'][0])
        request['sha256'] = '0' * 64
        self.policy['requests']['original-request'] = request
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        with self.assertRaisesRegex(ValueError, 'snapshot_catalog_changed|snapshot_catalog_hash_conflict'):
            self.prepare()


class SharedAdminESOverlayTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.snapshot = Path(temp.name) / 'snapshot'
        self.output = Path(temp.name) / 'stage'
        self.git = {}
        for revision in (builder.SHARED_BASE_COMMIT, COMMIT):
            release = builder.SHARED_BASE_RELEASE if revision == builder.SHARED_BASE_COMMIT else builder.SHARED_ADMIN_ES
            entries = []
            for identity in builder.SHARED_OVERLAYS:
                path = 'canonical/' + identity + '.md'
                data = b'## Anchor\n\n'
                if revision == COMMIT:
                    data += b'D5 shared method.\n\n'
                data += b'Common context.\n\nCanonical method.\n'
                item = row(identity, release, path, data)
                item['knowledge_updated_at'] = '2026-11-13'
                entries.append(item)
                self.git[revision, path] = data
            self.git[revision, 'knowledge/index.json'] = builder.encoded(dict(
                contract='fs-knowledge-index-v1', release=release, release_state='candidate',
                source_commit=None, base_commit=builder.SHARED_BASE_COMMIT, entries=entries))
        baseline = b'Actual active FC rules.\n'
        baseline_digest = builder.sha(baseline)
        write(self.snapshot / 'business-baseline.md', baseline)
        self.git[COMMIT, builder.BASELINE_SOURCE] = baseline
        self.git[COMMIT, builder.BASELINE_SOURCE.replace('.md', '.provenance.json')] = builder.encoded(dict(
            contract='fc-current-baseline-patch-v1', runtime_source=builder.BASELINE_SOURCE,
            after_sha256=baseline_digest, canonical_sha256='b' * 64))
        self.info = dict(captured_at='2026-11-13T05:05:52Z', protected={builder.BASELINE_TARGET: baseline_digest},
                         immutable_directories=[], runtime={n: {'ActiveState': 'active'} for n in
                                                          ('fs-hermes-fc.service', 'fs-business-range.service')})
        routes = []
        for number in range(2):
            prefix = f'knowledge-releases/live-{number}'
            catalog_path = prefix + '/index.json'
            entries = []
            shared = builder.SHARED_OVERLAYS if number == 0 else builder.SHARED_OVERLAYS[:-1]
            current_r2 = (*shared, 'fs.data.sources')
            for identity in (*current_r2, 'fs.learning.methods', 'fc.pricing.v3', builder.EMAIL):
                revision = builder.SHARED_BASE_RELEASE if identity in current_r2 else f'live-{number}'
                prefix_path = 'overlay/' + revision + '/' if identity in current_r2 else 'entries/'
                path = prefix_path + identity + '.md'
                data = (f'## Anchor\n\nCommon context.\n\nOriginal live wording {number}.\n').encode()
                item = row(identity, revision, path, data)
                item['unrelated_metadata'] = number
                entries.append(item)
                self.put_snapshot(prefix + '/sources/' + path, data)
            self.put_snapshot(catalog_path, builder.encoded(dict(
                contract='fs-knowledge-index-v1', release=f'live-{number}', release_state='published',
                source_commit=COMMIT, source_root=prefix + '/sources', entries=entries)))
            routes.append(dict(catalog=catalog_path, sha256=self.info['protected'][builder.FS_RUNTIME_ROOT + catalog_path],
                               owner='original-owner', modules=['FS'],
                               entry_ids=[e['id'] for e in entries],
                               baseline_compatibility={'mode': 'retain_full_baseline', 'sha256': baseline_digest}))
        self.policy = dict(contract='fs-knowledge-load-policy-v1', requests={'first': routes[0]},
                           task_routes={'routes': [routes[1]]})
        self.write_preflight()
        patch = mock.patch.object(builder, 'git_bytes', side_effect=self.git_blob)
        patch.start()
        self.addCleanup(patch.stop)

    def git_blob(self, root, commit, name):
        if (commit, name) in self.git:
            return self.git[commit, name]
        return (Path(root) / name).read_bytes()

    def put_snapshot(self, name, data):
        write(self.snapshot / name, data)
        self.info['protected'][builder.FS_RUNTIME_ROOT + name] = builder.sha(data)

    def write_preflight(self):
        write(self.snapshot / 'policy.json', builder.encoded(self.policy))
        write(self.snapshot / 'preflight.json', builder.encoded(self.info))

    def prepare(self):
        return builder.prepare(ROOT, self.snapshot, self.output, COMMIT, shared_admin_es=True)

    def test_fc_v61_replaces_only_existing_ids_and_preserves_route_scope(self):
        templates=[]
        for identity in builder.FC_V61_OVERLAYS:
            path='canonical/'+identity+'.md'
            data=b'V6 average discount and native ALL propagation.\n'
            self.git[COMMIT,path]=data
            templates.append(row(identity,'fc_v6_d8_d2_amount_weighted_discount_v1',path,data))
        self.git[COMMIT,'knowledge/index.json']=builder.encoded(dict(
            contract='fs-knowledge-index-v1',release=builder.FC_V61,release_state='candidate',
            source_commit=None,entries=templates))
        first=self.policy['requests']['first']
        index=json.loads((self.snapshot/first['catalog']).read_bytes())
        data=b'Legacy margin scope.\n'
        item=row('fc.pricing.constraints','legacy-v4','entries/margin.md',data)
        index['entries'].append(item)
        self.put_snapshot(index['source_root']+'/entries/margin.md',data)
        self.put_snapshot(first['catalog'],builder.encoded(index))
        first['sha256']=self.info['protected'][builder.FS_RUNTIME_ROOT+first['catalog']]
        first['entry_ids'].append(item['id'])
        self.write_preflight()
        before=copy.deepcopy(list(builder.routes(self.policy)))
        result=builder.prepare(ROOT,self.snapshot,self.output,COMMIT,fc_v61=True)
        after=list(builder.routes(json.loads((self.output/'candidate/runtime/knowledge-load-policy.json').read_bytes())))
        self.assertEqual(result['release'],builder.FC_V61+'-'+COMMIT)
        for old,new in zip(before,after):
            self.assertEqual(old['entry_ids'],new['entry_ids'])
            self.assertEqual(old['owner'],new['owner'])
            slot=new['catalog'].split(result['release']+'/',1)[1]
            published=json.loads((self.output/'candidate/artifact'/slot).read_bytes())
            entries={r['id']:r for r in published['entries']}
            self.assertEqual(set(entries),set(old['entry_ids']))
            self.assertEqual(entries['fc.pricing.v3']['revision'],'fc_v6_d8_d2_amount_weighted_discount_v1')
            self.assertEqual(entries['fs.learning.methods']['unrelated_metadata'],
                             0 if old is before[0] else 1)
        self.assertEqual((self.output/'candidate/artifact/originals/policy.json').read_bytes(),
                         (self.snapshot/'policy.json').read_bytes())

    def set_fc_v61_candidate(self, revisions, data):
        path = 'canonical/HERMES-V61-CONTRACT.md'
        self.git[COMMIT, path] = data
        entries = [row(identity, revision, path, data)
                   for identity, revision in zip(builder.FC_V61_OVERLAYS, revisions)]
        if revisions == (builder.FC_V61_100K_MARKET_REVISION,) * 2:
            entries.append(row(builder.FC_V61_PARAMETER_ID, revisions[0], path, data))
            entries.append(row(builder.FC_V61_LEARNING_ID, revisions[0], path, data))
        if revisions in ((builder.FC_V61_WEEKLY_REVISION,) * 2, (builder.FC_V61_INSURANCE_REVISION,) * 2):
            entries.append(row(builder.FC_V61_PARAMETER_ID, revisions[0], path, data))
            entries.append(row('fs.procurement.inputs', revisions[0], path, data))
        margin_band_scope = builder.FC_V61_MARGIN_BAND_SCOPES.get(revisions[0])
        if margin_band_scope:
            entries = [row(identity, revisions[0], path, data) for identity in margin_band_scope[0]]
            if revisions[0] == builder.FC_V61_HOURLY_REVISION:
                entries.append(row('fc.pricing.v3', builder.FC_V61_MARGIN_BAND_REVISION, path, data))
        self.git[COMMIT, 'knowledge/index.json'] = builder.encoded(dict(
            contract='fs-knowledge-index-v1', release=builder.FC_V61, release_state='candidate',
            source_commit=None, entries=entries))
        return path

    def test_fc_v61_two_band_replaces_previous_rules_and_keeps_their_artifact(self):
        self.assert_fc_revision_migration('fc_v6_d8_d2_amount_weighted_discount_v1',
                                          'fc_v61_native_all_two_band_20261113')

    def test_fc_v61_100k_market_keeps_previous_two_band_artifact(self):
        self.assert_fc_revision_migration('fc_v61_native_all_two_band_20261113',
                                          'fc_v61_100k_market_two_band_20261113')

    def test_fc_v61_admin_only_updates_pricing_and_retains_prior_market_contract(self):
        self.assert_fc_revision_migration(builder.FC_V61_100K_MARKET_REVISION,
                                          'fc_v61_admin_only_two_band_20261113')

    def test_fc_v61_baseline_patch_preserves_original_and_updates_only_existing_binding(self):
        self.assert_fc_revision_migration('fc_v61_native_all_two_band_20261113',
                                          'fc_v61_100k_market_two_band_20261113', baseline_patch=True)

    def test_weekly_closeout_updates_four_existing_ids_and_baseline_without_expanding_routes(self):
        self.assert_fc_revision_migration(builder.FC_V61_MARKET_ANCHOR_REVISION,
                                          builder.FC_V61_WEEKLY_REVISION, baseline_patch=True)

    def test_insurance_limits_replace_previous_active_revision_and_preserve_routes(self):
        self.assert_fc_revision_migration(builder.FC_V61_WEEKLY_REVISION,
                                          builder.FC_V61_INSURANCE_REVISION, baseline_patch=True)

    def test_margin_band_updates_existing_pricing_learning_and_reporting_ids(self):
        self.assert_fc_revision_migration(builder.FC_V61_INSURANCE_REVISION,
                                          builder.FC_V61_MARGIN_BAND_REVISION, baseline_patch=True)

    def test_market_predecessor_reconciliation_requires_exact_previous_transaction_and_current_bytes(self):
        baseline = builder.BASELINE_TARGET
        policy = builder.FS_RUNTIME_ROOT + 'knowledge-load-policy.json'
        index = builder.FS_RUNTIME_ROOT + 'knowledge-releases/prior/index.json'
        rows = [dict(target=path, sha256=sha) for path, sha in ((baseline,'installed'), (policy,'policy'), (index,'catalog'))]
        manifest = dict(files=rows, baselinePatch=dict(before_sha256='previous', after_sha256='installed'))
        raw = builder.encoded(manifest)
        digest = builder.sha(raw)
        journal = dict(approvedManifestSha256=digest, manifest=manifest,
                       status='applied-awaiting-actual-http-role-acceptance', files=[dict(r,written=True) for r in rows])
        previous = self.snapshot / 'previous-release'
        write(previous / 'approved-manifest.json', raw)
        write(previous / 'journal.json', builder.encoded(journal))
        info = dict(protected={baseline:'installed', index:'catalog'})
        proof = dict(before_sha256='installed', previous_provenance=manifest['baselinePatch'])
        def reconcile(policy_hash='policy'):
            return builder.reconcile_preceding_market_release(self.snapshot, info, policy_hash, proof)
        with self.assertRaisesRegex(ValueError, 'market_predecessor_manifest_changed'):
            reconcile()
        with mock.patch.object(builder, 'MARKET_PREDECESSOR_MANIFEST_SHA', digest):
            self.assertEqual(reconcile(), dict(mode='retain_full_baseline', sha256='previous'))
            with self.assertRaisesRegex(ValueError, 'market_predecessor_target_drift'):
                reconcile('changed')
            info['protected'][index] = 'drift'
            with self.assertRaisesRegex(ValueError, 'market_predecessor_target_drift'):
                reconcile()
            info['protected'][index] = 'catalog'
            journal['files'][0]['written'] = False
            write(previous / 'journal.json', builder.encoded(journal))
            with self.assertRaisesRegex(ValueError, 'market_predecessor_target_drift'):
                reconcile()

    def test_baseline_identity_patch_keeps_all_existing_entries_and_route_selections(self):
        self.set_fc_v61_candidate((builder.FC_V61_MARKET_PACKAGES_REVISION,) * 2, b'FC package rules.\n')
        before = self.git[COMMIT, builder.BASELINE_SOURCE]
        candidate = before + b'\n' + builder.FC_BASELINE_IDENTITY_LINE
        self.git[COMMIT, builder.BASELINE_SOURCE] = candidate
        proof_path = builder.BASELINE_SOURCE.replace('.md', '.provenance.json')
        proof = json.loads(self.git[COMMIT, proof_path])
        proof.update(before_sha256=builder.sha(before), after_sha256=builder.sha(candidate))
        self.git[COMMIT, proof_path] = builder.encoded(proof)
        result = builder.prepare(ROOT, self.snapshot, self.output, COMMIT, fc_baseline_identity=True)
        self.assertEqual(result['manifest']['baselinePatch']['after_sha256'], builder.sha(candidate))
        self.assertEqual(json.loads((self.output / 'retained-baseline-provenance.json').read_bytes())['overlays'], [])
        for r in builder.routes(json.loads((self.output / 'candidate/runtime/knowledge-load-policy.json').read_bytes())):
            if 'baseline_compatibility' in r:
                self.assertEqual(r['baseline_compatibility']['sha256'], builder.sha(candidate))
        extra = candidate + b'Changed unrelated rule.\n'
        self.git[COMMIT, builder.BASELINE_SOURCE] = extra
        self.git[COMMIT, proof_path] = builder.encoded(dict(proof, after_sha256=builder.sha(extra)))
        with self.assertRaisesRegex(ValueError, 'fc_baseline_identity_content_changed'):
            builder.prepare(ROOT, self.snapshot, self.output.with_name('drift'), COMMIT, fc_baseline_identity=True)

    def test_observation_receipts_update_four_knowledge_ids_and_direct_baseline(self):
        self.assert_fc_revision_migration(builder.FC_V61_MARKET_PACKAGES_REVISION,
                                          builder.FC_V61_OBSERVATION_RECEIPTS_REVISION, baseline_patch=True)

    def test_package_sources_update_pricing_reporting_and_direct_baseline(self):
        self.assert_fc_revision_migration(builder.FC_V61_CARNIVAL_REVISION,
                                          builder.FC_V61_MARKET_PACKAGES_REVISION, baseline_patch=True)

    def test_hourly_margin_band_updates_only_constraints_and_parameter_identity(self):
        self.assert_fc_revision_migration(builder.FC_V61_MARGIN_BAND_REVISION,
                                          builder.FC_V61_HOURLY_REVISION, baseline_patch=True)

    def test_carnival_updates_only_constraints_and_preserves_the_live_baseline(self):
        self.assert_fc_revision_migration(builder.FC_V61_HOURLY_REVISION,
                                          builder.FC_V61_CARNIVAL_REVISION)

    def test_cost_list_updates_only_constraints_and_preserves_live_wording(self):
        self.assert_fc_revision_migration(
            'fc_v61_u4gm_only_observation_20261125',
            'fc_v61_cost_list_verification_20261125',
            constraints_only_base='961e43083f5580658070bf34dff82cfe7a4d3b8f')

    def test_margin_band_refuses_to_overwrite_newer_live_reporting(self):
        self.assert_fc_revision_migration(builder.FC_V61_INSURANCE_REVISION,
                                          builder.FC_V61_MARGIN_BAND_REVISION, drift_reporting=True)

    def assert_fc_revision_migration(self, old_revision, new_revision, baseline_patch=False, drift_reporting=False,
                                     *, constraints_only_base=None):
        old_data = b'Original amount-weighted discount and ALL propagation.\n'
        new_data = b'Two native price bands and main catalogue readback.\n'
        carnival = new_revision == builder.FC_V61_CARNIVAL_REVISION
        if carnival:
            old_data = b'Live-only paragraph.\n\nMargin-band rules.\n\nExisting after paragraph.\n'
            new_data = old_data.replace(b'Margin-band rules.\n\n',
                                        b'Margin-band rules.\n\nUse margin_band.promotion_guard.\n\n')
        canonical_path = self.set_fc_v61_candidate((new_revision, new_revision), new_data)
        overlay_ids = set(builder.FC_V61_OVERLAYS)
        if new_revision == builder.FC_V61_100K_MARKET_REVISION:
            overlay_ids.update((builder.FC_V61_PARAMETER_ID, builder.FC_V61_LEARNING_ID))
        if new_revision in (builder.FC_V61_WEEKLY_REVISION, builder.FC_V61_INSURANCE_REVISION):
            overlay_ids.update((builder.FC_V61_PARAMETER_ID, 'fs.procurement.inputs'))
        margin_band_scope = builder.FC_V61_MARGIN_BAND_SCOPES.get(new_revision)
        if constraints_only_base:
            overlay_ids = {'fc.pricing.constraints'}
            self.set_fc_v61_candidate((new_revision, old_revision), new_data)
            self.git[constraints_only_base, canonical_path] = old_data
            self.git[constraints_only_base, 'knowledge/index.json'] = builder.encoded(dict(
                entries=[row('fc.pricing.constraints', old_revision, canonical_path, old_data)]))
        if margin_band_scope:
            ids, base = margin_band_scope
            overlay_ids = set(ids)
            prior = old_data.replace(b'Live-only paragraph.', b'Unrelated Git-only paragraph.') if carnival else old_data
            if carnival:
                new_data = new_data.replace(b'Live-only paragraph.', b'Unrelated Git-only paragraph.')
                self.set_fc_v61_candidate((new_revision, new_revision), new_data)
            self.git[base, canonical_path] = prior
            self.git[base, 'knowledge/index.json'] = builder.encoded(dict(
                entries=[row(identity, old_revision, canonical_path, prior) for identity in sorted(overlay_ids)]))
        old_path = 'overlay/' + canonical_path
        before = list(builder.routes(self.policy))
        for number, route in enumerate(before):
            index = json.loads((self.snapshot / route['catalog']).read_bytes())
            entries = index['entries']
            previous = next(r for r in entries if r['id'] == 'fc.pricing.v3')
            entries[entries.index(previous)] = row(previous['id'], old_revision, old_path, old_data)
            if builder.FC_V61_LEARNING_ID in overlay_ids:
                previous = next(r for r in entries if r['id'] == builder.FC_V61_LEARNING_ID)
                entries[entries.index(previous)] = row(previous['id'], old_revision, old_path, old_data)
            if number == 0:
                identity = 'fc.pricing.constraints'
                if constraints_only_base or new_revision == builder.FC_V61_OBSERVATION_RECEIPTS_REVISION:
                    live_path = 'entries/original-live-constraint.md'
                    live_data = old_data + b'\nLive-only working rule.\n'
                    self.put_snapshot(index['source_root'] + '/' + live_path, live_data)
                    entries.append(row(identity, old_revision, live_path, live_data))
                else:
                    entries.append(row(identity, old_revision, old_path, old_data))
                route['entry_ids'].append(identity)
                if builder.FC_V61_PARAMETER_ID in overlay_ids:
                    identity = builder.FC_V61_PARAMETER_ID
                    entries.append(row(identity, old_revision, old_path, old_data))
                    route['entry_ids'].append(identity)
                if 'fs.procurement.inputs' in overlay_ids:
                    identity = 'fs.procurement.inputs'
                    entries.append(row(identity, old_revision, old_path, old_data))
                    route['entry_ids'].append(identity)
                if 'fc.reporting.business' in overlay_ids:
                    for identity in sorted(overlay_ids & {'fc.reporting.business', 'fc.reporting.data'}):
                        rev = 'newer-reporting' if drift_reporting else old_revision
                        updated = row(identity, rev, old_path, old_data)
                        if identity in route['entry_ids']:
                            position = next(i for i, r in enumerate(entries) if r['id'] == identity)
                            entries[position] = updated
                        else:
                            entries.append(updated)
                            route['entry_ids'].append(identity)
            self.put_snapshot(index['source_root'] + '/' + old_path, old_data)
            self.put_snapshot(route['catalog'], builder.encoded(index))
            route['sha256'] = self.info['protected'][builder.FS_RUNTIME_ROOT + route['catalog']]
        self.write_preflight()
        if baseline_patch:
            candidate = b'Current V6 rules; legacy scalar receipts retain their old protocol.\n'
            self.git[COMMIT, builder.BASELINE_SOURCE] = candidate
            proof_path = builder.BASELINE_SOURCE.replace('.md', '.provenance.json')
            proof = json.loads(self.git[COMMIT, proof_path])
            proof.update(before_sha256=proof['after_sha256'], after_sha256=builder.sha(candidate))
            self.git[COMMIT, proof_path] = builder.encoded(proof)
            del self.policy['task_routes']['routes'][0]['baseline_compatibility']
            self.write_preflight()
            before = copy.deepcopy(list(builder.routes(self.policy)))

        if drift_reporting:
            with self.assertRaisesRegex(ValueError, 'margin_band_live_entry_changed:fc.reporting'):
                builder.prepare(ROOT, self.snapshot, self.output, COMMIT, fc_v61=True)
            self.assertFalse(self.output.exists())
            return
        result = builder.prepare(ROOT, self.snapshot, self.output, COMMIT, fc_v61=True)
        self.assertEqual(result['release'], builder.FC_V61 + '-' + COMMIT)
        self.assertFalse(result['manifest']['releaseReady'])
        policy = json.loads((self.output / 'candidate/runtime/knowledge-load-policy.json').read_bytes())
        if baseline_patch:
            manifest = result['manifest']
            self.assertEqual(manifest['baselinePatch']['before_sha256'], proof['before_sha256'])
            self.assertEqual((self.output/'candidate/runtime/business-baseline.md').read_bytes(), candidate)
            self.assertEqual((self.output/'candidate/artifact/originals/business-baseline.md').read_bytes(),
                             (self.snapshot/'business-baseline.md').read_bytes())
            self.assertNotIn(builder.BASELINE_TARGET, [r['path'] for r in manifest['unchangedRequired']])
        for old, new in zip(before, builder.routes(policy)):
            expected = copy.deepcopy(old)
            if baseline_patch and 'baseline_compatibility' in expected:
                expected['baseline_compatibility']['sha256'] = proof['after_sha256']
            self.assertEqual({k: v for k, v in expected.items() if k not in ('catalog', 'sha256')},
                             {k: v for k, v in new.items() if k not in ('catalog', 'sha256')})
            slot = new['catalog'].split(result['release'] + '/', 1)[1]
            artifact = self.output / 'candidate/artifact'
            index = json.loads((artifact / slot).read_bytes())
            sources = artifact / index['source_root'].split(result['release'] + '/', 1)[1]
            self.assertEqual((sources / old_path).read_bytes(), old_data)
            if constraints_only_base:
                prior_index = json.loads((self.snapshot / old['catalog']).read_bytes())
                before_entries = [r for r in prior_index['entries'] if r['id'] not in overlay_ids]
                self.assertEqual([r for r in index['entries'] if r['id'] not in overlay_ids], before_entries)
                self.assertNotIn('baselinePatch', result['manifest'])
            if constraints_only_base or new_revision in (builder.FC_V61_HOURLY_REVISION, builder.FC_V61_CARNIVAL_REVISION):
                method = next(r for r in index['entries'] if r['id'] == 'fc.pricing.v3')
                self.assertEqual(method['revision'], old_revision)
                self.assertEqual(method['source']['path'], old_path)
            selected = {r['id']: r for r in index['entries'] if r['id'] in overlay_ids}
            self.assertEqual(set(selected), set(old['entry_ids']) & overlay_ids)
            for identity, item in selected.items():
                self.assertEqual(item['revision'], new_revision)
                self.assertIn(identity + '@' + old_revision, item['supersedes'])
                self.assertEqual(item['source']['canonical_path'], canonical_path)
                expected_data = new_data.replace(b'Unrelated Git-only paragraph.', b'Live-only paragraph.') if carnival else new_data
                if (constraints_only_base or new_revision == builder.FC_V61_OBSERVATION_RECEIPTS_REVISION) \
                        and identity == 'fc.pricing.constraints':
                    expected_data += b'\nLive-only working rule.\n'
                    final_body = (sources / item['source']['path']).read_bytes()
                    self.assertEqual(final_body.count(b'Live-only working rule.'), 1)
                    self.assertEqual(final_body.count(new_data.strip()), 1)
                self.assertEqual(item['source']['sha256'], builder.sha(expected_data))
                self.assertNotEqual(item['source']['path'], old_path)
                self.assertEqual((sources / item['source']['path']).read_bytes(), expected_data)

    def test_fc_v61_rejects_mixed_or_unregistered_revisions(self):
        old_revision = 'fc_v6_d8_d2_amount_weighted_discount_v1'
        new_revision = 'fc_v61_native_all_two_band_20261113'
        for revisions in ((old_revision, new_revision), ('unregistered', 'unregistered')):
            with self.subTest(revisions=revisions):
                self.set_fc_v61_candidate(revisions, b'Candidate.\n')
                with self.assertRaisesRegex(ValueError, 'exact_fc_v61_revision_required'):
                    builder.prepare(ROOT, self.snapshot, self.output, COMMIT, fc_v61=True)
                self.assertFalse(self.output.exists())

    def add_reporting_candidate(self):
        prior_commit = 'c51bb4f494523f19e6979cf5c85565dac94a4257'
        revisions = {
            'fc.reporting.business': ('20261110-three-platform-100k', '20261113-v61-reporting-business'),
            'fc.reporting.data': ('fs-fc-admin-es-shared-20261113-r4', '20261113-v61-reporting-data'),
            'fc.reporting.methods': ('20261105-2', '20261113-v61-reporting-entry'),
            'fs.data.sources': ('fs-fc-admin-es-shared-20261113-r2', '20261113-v61-reporting-sources'),
        }
        first = self.policy['requests']['first']
        second = self.policy['task_routes']['routes'][0]
        index = json.loads((self.snapshot / first['catalog']).read_bytes())
        other = json.loads((self.snapshot / second['catalog']).read_bytes())
        index['entries'] = [item for item in index['entries'] if item['id'] not in revisions]
        first['entry_ids'] = [identity for identity in first['entry_ids'] if identity not in revisions]
        prior, current = [], []
        for identity, (old_revision, revision) in revisions.items():
            path = 'canonical/' + identity + '.md'
            old_data, new_data = b'Original report source.\n', b'V6 report source.\n'
            selector = None
            if identity == 'fs.data.sources':
                selector = dict(start='## Selected', end='## End')
                old_data = b'## Selected\n\n' + old_data
                new_data = b'## Selected\n\n' + new_data
            self.git[prior_commit, path] = old_data
            self.git[COMMIT, path] = new_data
            prior.append(row(identity, old_revision, path, old_data))
            item = row(identity, revision, path, new_data)
            if selector:
                for commit, template, section in ((prior_commit, prior[-1], old_data), (COMMIT, item, new_data)):
                    full = b'Unrelated shared rules.\n\n' + section + b'\n## End\n'
                    self.git[commit, path] = full
                    template['source'].update(selector=selector, sha256=builder.sha(full))
            item['supersedes'] = [identity + '@' + old_revision]
            current.append(item)
            saved_path = 'entries/' + identity + '.md'
            saved = dict(row(identity, old_revision, saved_path, old_data), unrelated_metadata='original')
            index['entries'].append(saved)
            self.put_snapshot(index['source_root'] + '/' + saved_path, old_data)
            first['entry_ids'].append(identity)
            if selector:
                other['entries'] = [entry for entry in other['entries'] if entry['id'] != identity] + [copy.deepcopy(saved)]
                self.put_snapshot(other['source_root'] + '/' + saved_path, old_data)
        self.git[prior_commit, 'knowledge/index.json'] = builder.encoded({'entries': prior})
        self.git[COMMIT, 'knowledge/index.json'] = builder.encoded(dict(
            contract='fs-knowledge-index-v1', release=builder.FC_V61, release_state='candidate',
            source_commit=None, entries=current))
        self.put_snapshot(first['catalog'], builder.encoded(index))
        first['sha256'] = self.info['protected'][builder.FS_RUNTIME_ROOT + first['catalog']]
        self.put_snapshot(second['catalog'], builder.encoded(other))
        second['sha256'] = self.info['protected'][builder.FS_RUNTIME_ROOT + second['catalog']]
        self.write_preflight()
        return revisions, index

    def test_fc_v61_reporting_changes_three_reports_and_shared_source_section(self):
        revisions, original = self.add_reporting_candidate()
        result = builder.prepare(ROOT, self.snapshot, self.output, COMMIT, fc_v61_reporting=True)
        manifest = result['manifest']
        self.assertFalse(manifest['releaseReady'])
        self.assertNotIn('baselinePatch', manifest)
        self.assertEqual([r['candidate'] for r in manifest['files'] if r['candidate'].startswith('runtime/')],
                         ['runtime/knowledge-load-policy.json'])
        artifact = self.output / 'candidate/artifact'
        catalog = json.loads((artifact / 'index.json').read_bytes())
        self.assertEqual([item['id'] for item in catalog['entries']], [item['id'] for item in original['entries']])
        for before, after in zip(original['entries'], catalog['entries']):
            identity = before['id']
            if identity not in revisions:
                self.assertEqual(after, before)
                continue
            self.assertEqual(after['revision'], revisions[identity][1])
            self.assertEqual(after['unrelated_metadata'], 'original')
            heading = b'## Selected\n\n' if identity == 'fs.data.sources' else b''
            self.assertEqual((artifact / 'sources' / before['source']['path']).read_bytes(), heading + b'Original report source.\n')
            self.assertEqual((artifact / 'sources' / after['source']['path']).read_bytes(), heading + b'V6 report source.\n')
            self.assertNotIn('selector', after['source'])
        second = json.loads((artifact / 'catalog-1/index.json').read_bytes())
        second_entries = {item['id']: item for item in second['entries']}
        self.assertEqual(set(revisions) & set(second_entries), {'fs.data.sources'})
        self.assertEqual(second_entries['fs.data.sources']['revision'], revisions['fs.data.sources'][1])

    def test_fc_v61_reporting_refuses_unreviewed_live_content_even_at_the_expected_revision(self):
        _, original = self.add_reporting_candidate()
        route = self.policy['requests']['first']
        item = next(row for row in original['entries'] if row['id'] == 'fc.reporting.data')
        data = b'Extra active report guidance.\n'
        item['source']['sha256'] = builder.sha(data)
        self.put_snapshot(original['source_root'] + '/' + item['source']['path'], data)
        self.put_snapshot(route['catalog'], builder.encoded(original))
        route['sha256'] = self.info['protected'][builder.FS_RUNTIME_ROOT + route['catalog']]
        self.write_preflight()
        with self.assertRaisesRegex(ValueError, 'fc_v61_reporting_snapshot_source_changed:fc.reporting.data'):
            builder.prepare(ROOT, self.snapshot, self.output, COMMIT, fc_v61_reporting=True)
        self.assertFalse(self.output.exists())

    def test_only_existing_shared_sections_overlay_and_live_baseline_stays_bound(self):
        value = self.prepare()
        manifest = value['manifest']
        self.assertFalse(manifest['releaseReady'])
        self.assertEqual(value['release'], builder.SHARED_ADMIN_ES + '-' + COMMIT)
        self.assertIn(dict(path=builder.BASELINE_TARGET, sha256=self.info['protected'][builder.BASELINE_TARGET]),
                      manifest['unchangedRequired'])
        runtime = [r for r in manifest['files'] if r['candidate'].startswith('runtime/')]
        self.assertEqual([r['candidate'] for r in runtime], ['runtime/knowledge-load-policy.json'])
        self.assertEqual(runtime[0]['beforeSha256'], builder.sha((self.snapshot / 'policy.json').read_bytes()))
        self.assertTrue(all(r['beforeSha256'] is None for r in manifest['files'] if r not in runtime))
        staged = self.output / 'candidate'
        policy = json.loads((staged / 'runtime/knowledge-load-policy.json').read_bytes())
        for number, (before, after) in enumerate(zip(builder.routes(self.policy), builder.routes(policy))):
            self.assertEqual({k: v for k, v in before.items() if k not in ('catalog', 'sha256')},
                             {k: v for k, v in after.items() if k not in ('catalog', 'sha256')})
            index = json.loads((staged / 'artifact' / '/'.join(after['catalog'].split('/')[2:])).read_bytes())
            old = json.loads((self.snapshot / before['catalog']).read_bytes())
            self.assertEqual([item['id'] for item in index['entries']], [item['id'] for item in old['entries']])
            for previous, item in zip(old['entries'], index['entries']):
                identity = item['id']
                if identity not in {'fc.marketing.attribution', 'fc.reporting.data'}:
                    self.assertEqual(item, previous)
                    if identity == 'fs.data.sources':
                        self.assertEqual(item['revision'], 'fs-fc-admin-es-shared-20261113-r2')
                    continue
                self.assertEqual(item['revision'], builder.SHARED_ADMIN_ES)
                self.assertEqual(item['unrelated_metadata'], number)
                self.assertEqual(item['modules'], previous['modules'])
                source = '/'.join(index['source_root'].split('/')[2:])
                self.assertNotEqual(item['source']['path'], previous['source']['path'])
                self.assertEqual((staged / 'artifact' / source / previous['source']['path']).read_bytes(),
                                 f'## Anchor\n\nCommon context.\n\nOriginal live wording {number}.\n'.encode())
                self.assertEqual((staged / 'artifact' / source / item['source']['path']).read_bytes(),
                                 f'## Anchor\n\nD5 shared method.\n\nCommon context.\n\nOriginal live wording {number}.\n'.encode())
            self.assertEqual('fc.reporting.data' in [r['id'] for r in index['entries']], number == 0)
        proof = json.loads((self.output / 'retained-baseline-provenance.json').read_bytes())
        self.assertEqual(proof['retained_sha256'], proof['existing_provenance']['after_sha256'])
        self.assertEqual([item['id'] for item in proof['overlays']],
                         ['fc.marketing.attribution', 'fc.reporting.data', 'fc.marketing.attribution'])
        self.assertEqual({item['previous_revision'] for item in proof['overlays']},
                         {'fs-fc-admin-es-shared-20261113-r2'})

    def test_missing_merge_context_refuses_candidate(self):
        name = self.policy['requests']['first']['catalog']
        index = json.loads((self.snapshot / name).read_bytes())
        row = index['entries'][0]
        data = b'Diverged live context.\n'
        row['source']['sha256'] = builder.sha(data)
        self.put_snapshot(index['source_root'] + '/' + row['source']['path'], data)
        self.put_snapshot(name, builder.encoded(index))
        self.policy['requests']['first']['sha256'] = self.info['protected'][builder.FS_RUNTIME_ROOT + name]
        self.write_preflight()
        with self.assertRaisesRegex(ValueError, 'shared_admin_es_snapshot_merge_conflict:fc.marketing.attribution'):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_affected_live_entry_must_be_at_r2(self):
        route = self.policy['requests']['first']
        name = route['catalog']
        index = json.loads((self.snapshot / name).read_bytes())
        index['entries'][0]['revision'] = 'fs-fc-admin-es-shared-20261113-r1'
        self.put_snapshot(name, builder.encoded(index))
        route['sha256'] = self.info['protected'][builder.FS_RUNTIME_ROOT + name]
        self.write_preflight()
        with self.assertRaisesRegex(ValueError, 'shared_admin_es_snapshot_revision_invalid:fc.marketing.attribution'):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_live_baseline_provenance_and_policy_binding_must_match(self):
        self.policy['requests']['first']['baseline_compatibility']['sha256'] = '0' * 64
        self.write_preflight()
        with self.assertRaisesRegex(ValueError, 'shared_admin_es_baseline_binding_drift'):
            self.prepare()
        write(self.snapshot / 'business-baseline.md', b'Different active FC rules.\n')
        with self.assertRaisesRegex(ValueError, 'shared_admin_es_retained_baseline_provenance_invalid'):
            self.prepare()
        self.assertFalse(self.output.exists())


if __name__ == '__main__':
    unittest.main()
