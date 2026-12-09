import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[4]
spec=importlib.util.spec_from_file_location('prepare_release',ROOT/'tools/prepare_knowledge_release.py')
prepare=importlib.util.module_from_spec(spec)
spec.loader.exec_module(prepare)
spec=importlib.util.spec_from_file_location('release_scope',Path(__file__).resolve().parents[1]/'deploy/release.py')
scope=importlib.util.module_from_spec(spec)
spec.loader.exec_module(scope)


class Release(unittest.TestCase):
    def test_market_overlay_retains_only_the_exact_current_git_baseline_without_rewriting_old_provenance(self):
        spec = importlib.util.spec_from_file_location('market_overlay', ROOT/'tools/prepare_order_email_knowledge.py')
        overlay = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(overlay)
        with tempfile.TemporaryDirectory() as folder:
            snapshot = Path(folder)
            current = b'current baseline\n'
            (snapshot/'business-baseline.md').write_bytes(current)
            digest = hashlib.sha256(current).hexdigest()
            info = dict(immutable_directories=[], protected={overlay.BASELINE_TARGET:digest},
                        runtime={name:{'ActiveState':'active'} for name in ('fs-hermes-fc.service','fs-business-range.service')})
            (snapshot/'preflight.json').write_text(json.dumps(info))
            original = dict(contract='fc-current-baseline-patch-v1', runtime_source=overlay.BASELINE_SOURCE,
                            after_sha256='a'*64, before_sha256='b'*64, canonical_sha256='c'*64)
            def git(root, commit, name):
                return json.dumps(original).encode() if name.endswith('.json') else current
            with patch.object(overlay, 'git_bytes', side_effect=git):
                with self.assertRaisesRegex(ValueError, 'provenance_invalid'):
                    overlay.shared_preflight(ROOT, snapshot, 'd'*40, 'new')
                _, proof = overlay.shared_preflight(ROOT, snapshot, 'd'*40, 'new', revision=overlay.FC_V61_MARKET_ANCHOR_REVISION)
                self.assertEqual(proof['after_sha256'], original['after_sha256'])
                self.assertEqual(proof['retained_source_sha256'], digest)
                (snapshot/'business-baseline.md').write_bytes(b'drift')
                info['protected'][overlay.BASELINE_TARGET] = hashlib.sha256(b'drift').hexdigest()
                (snapshot/'preflight.json').write_text(json.dumps(info))
                with self.assertRaisesRegex(ValueError, 'provenance_invalid'):
                    overlay.shared_preflight(ROOT, snapshot, 'd'*40, 'new', revision=overlay.FC_V61_MARKET_ANCHOR_REVISION)

    def test_knowledge_only_scope_admits_policy_and_new_immutable_documents_only(self):
        release='fc-reporting-knowledge-20261105-'+('a'*8)
        prefix='/var/lib/fs-hermes-fc/fs/knowledge-releases/'+release+'/'
        value=dict(scope=scope.SCOPE,knowledgeOnly=True,knowledgeRelease=release,sourceCommit='a'*40,
            businessWrites=False,timersChanged=False,files=[
                dict(candidate='runtime/knowledge-load-policy.json',target='/var/lib/fs-hermes-fc/fs/knowledge-load-policy.json'),
                dict(candidate='artifact/index.json',target=prefix+'index.json'),
                dict(candidate='artifact/sources/knowledge/reporting/fc27-monthly/DATA.md',target=prefix+'sources/knowledge/reporting/fc27-monthly/DATA.md')])
        self.assertEqual(len(scope.targets(value)),3)
        for name,target in [('runtime/controller.py','/opt/fs-hermes-fc/controller.py'),
                            ('runtime/business-baseline.md','/opt/fs-hermes-fc/business-baseline.md'),
                            ('artifact/../escape',prefix+'../escape'),
                            ('artifact/other','/etc/systemd/system/fs-hermes-desktop.service')]:
            bad=copy.deepcopy(value);bad['files'].append(dict(candidate=name,target=target))
            with self.assertRaises(ValueError):scope.targets(bad)
        for key,wrong in [('sourceCommit','b'*40),('businessWrites',True),('timersChanged',True)]:
            bad=copy.deepcopy(value);bad[key]=wrong
            with self.assertRaises(ValueError):scope.targets(bad)

    def test_knowledge_only_scope_has_no_service_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)/'stage'
            with patch.object(prepare,'git_bytes',side_effect=lambda root,name:(root/name).read_bytes()):
                value=prepare.prepare(ROOT,stage,'a'*40)
            manifest=value['manifest'];release='fc-reporting-knowledge-20261105-'+('a'*8)
            manifest.update(knowledgeOnly=True,knowledgeRelease=release)
            manifest['files']=[r for r in manifest['files'] if r['candidate'].startswith('artifact/')]
            for row in manifest['files']:row['target']=row['target'].replace(scope.RELEASE,release)
            manifest['files'].append(dict(candidate='runtime/knowledge-load-policy.json',target='/var/lib/fs-hermes-fc/fs/knowledge-load-policy.json',sha256='c'*64,beforeSha256='b'*64,owner='0:0',mode='0o644'))
            (stage/'approved-manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
            with patch.object(scope,'HERE',stage):publisher=scope.load_base()
            with patch('subprocess.run',side_effect=AssertionError('service operation forbidden')):
                publisher.restart_for(manifest)

    def test_shared_admin_es_identity_binds_full_commit_and_cannot_write_baseline(self):
        commit = 'a' * 40
        release = scope.SHARED_ADMIN_ES + '-' + commit
        prefix = '/var/lib/fs-hermes-fc/fs/knowledge-releases/' + release + '/'
        value = dict(scope=scope.SCOPE, knowledgeOnly=True, knowledgeRelease=release, sourceCommit=commit,
                     businessWrites=False, timersChanged=False, files=[
                         dict(candidate='runtime/knowledge-load-policy.json',
                              target='/var/lib/fs-hermes-fc/fs/knowledge-load-policy.json'),
                         dict(candidate='artifact/index.json', target=prefix + 'index.json')])
        self.assertEqual(len(scope.targets(value)), 2)
        for wrong in (release[:-1], scope.SHARED_ADMIN_ES + '-' + 'b' * 40):
            with self.assertRaisesRegex(ValueError, 'knowledge_only_identity_or_authority'):
                scope.targets(dict(value, knowledgeRelease=wrong))
        with self.assertRaisesRegex(ValueError, 'knowledge_immutable_release_boundary'):
            scope.targets(dict(value, files=value['files'] + [
                dict(candidate='runtime/business-baseline.md', target='/opt/fs-hermes-fc/business-baseline.md')]))

    def test_fc_v61_baseline_patch_is_bound_to_existing_target_and_both_hashes(self):
        commit = 'a' * 40
        release = scope.FC_V61 + '-' + commit
        prefix = '/var/lib/fs-hermes-fc/fs/knowledge-releases/' + release + '/'
        row = dict(candidate=scope.BASELINE_CANDIDATE, target=scope.BASELINE_TARGET,
                   beforeSha256='b' * 64, sha256='c' * 64)
        marker = dict(contract=scope.BASELINE_PATCH_CONTRACT, before_sha256='b' * 64, after_sha256='c' * 64)
        value = dict(scope=scope.SCOPE, knowledgeOnly=True, knowledgeRelease=release, sourceCommit=commit,
                     businessWrites=False, timersChanged=False, baselinePatch=marker, files=[
                         dict(candidate='runtime/knowledge-load-policy.json',
                              target='/var/lib/fs-hermes-fc/fs/knowledge-load-policy.json'),
                         dict(candidate='artifact/index.json', target=prefix + 'index.json'), row])
        self.assertEqual(scope.targets(value)[scope.BASELINE_CANDIDATE], scope.BASELINE_TARGET)
        without_marker = dict(value)
        del without_marker['baselinePatch']
        with self.assertRaisesRegex(ValueError, 'knowledge_immutable_release_boundary'):
            scope.targets(without_marker)
        self.assertEqual(len(scope.targets(dict(without_marker, files=value['files'][:2]))), 2)
        for variant, reason in (
            (dict(value, knowledgeOnly=False), 'scope'),
            (dict(value, knowledgeRelease=scope.SHARED_ADMIN_ES + '-' + commit), 'scope'),
            (dict(value, baselinePatch=None), 'contract'),
            (dict(value, baselinePatch=dict(marker, extra=True)), 'contract'),
            (dict(value, baselinePatch=dict(marker, before_sha256='c' * 64)), 'hash'),
            (dict(value, baselinePatch=dict(marker, before_sha256=42)), 'hash'),
            (dict(value, files=value['files'][:2]), 'binding'),
            (dict(value, files=value['files'] + [row]), 'binding'),
            (dict(value, files=value['files'][:2] + [dict(row, target='/opt/fs-hermes-fc/controller.py')]), 'binding'),
            (dict(value, files=value['files'][:2] + [dict(row, beforeSha256=None)]), 'binding'),
            (dict(value, files=value['files'][:2] + [dict(row, sha256='d' * 64)]), 'binding'),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, 'knowledge_baseline_patch_' + reason):
                scope.targets(variant)

    def test_existing_publisher_used_and_immutable_package_can_be_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            stage=Path(tmp)/'stage'
            with patch.object(prepare,'git_bytes',side_effect=lambda root,name:(root/name).read_bytes()):
                value=prepare.prepare(ROOT,stage,'a'*40)
            self.assertFalse(value['manifest']['releaseReady'])
            manifest=value['manifest']
            self.assertFalse(manifest['businessWrites'])
            self.assertFalse(manifest['timersChanged'])
            adapter=(stage/'release_adapter_base.py').read_bytes()
            self.assertEqual(hashlib.sha256(adapter).hexdigest(),'65794d515f78826e5a23c4c88966c603e1a46dd3c977c3dd0956bc770a581344')
            self.assertEqual(hashlib.sha256((stage/'release_navigation_base.py').read_bytes()).hexdigest(),'1d070ee806caf850ffbbd4f4a884acd2d98a39b6f464f562c1fbb3548707f2de')
            import types
            original=types.ModuleType('offline_original_publisher')
            exec(compile((stage/'release_navigation_base.py').read_text(),str(stage/'release_navigation_base.py'),'exec'),original.__dict__)
            protected=set(original.HERMES_TARGETS.values()) | {'/opt/fs-exact-range-20261001/'+n for n in ('boss_insights.py','fc_deep_model.py','fc_daily.py','fc_daily_model.py','fc_detail.py','fc_detail_model.py','fc_detail_reader.py','fc_detail_config.json','fc_deep_sources.py','summary_bridge.py')}
            protected.update(['/var/www/dashboard/index.html','/var/www/dashboard/fs-home/index.html','/var/www/dashboard/fs-home/navigation.js','/opt/fs-access-policy/access_policy.py'])
            protected-=set(scope.targets(manifest).values())
            manifest['unchangedRequired']=[dict(path=p,sha256='f'*64) for p in sorted(protected)]
            manifest['runtimeRequired']={n:{'ActiveState':'active'} for n in ('fs-hermes-fc.service','fs-business-range.service')}
            manifest['imageId']='sha256:8251bc53f66565fa9aaf2dea3292ec2ae91db7f3eb57c44f5804ebf6b6853544'
            for row in manifest['files']:
                if row['candidate'] in ('runtime/controller.py','runtime/business_context.py'):
                    row['beforeSha256']='a'*64
            (stage/'approved-manifest.json').write_text(json.dumps(manifest),encoding='utf-8')
            with patch.object(scope,'HERE',stage):
                publisher=scope.load_base()
            self.assertEqual(len(publisher.validate(manifest,stage)),len(manifest['files']))
            from types import SimpleNamespace
            parent=Path('/var/lib/fs-hermes-fc')
            info=SimpleNamespace(st_uid=0,st_gid=9876,st_mode=0o40750)
            self.assertTrue(publisher.approved_daily_group(manifest,Path('/'),parent,info))
            self.assertFalse(publisher.approved_daily_group(manifest,Path('/'),parent/'profile',info))
            self.assertFalse(publisher.approved_daily_group(dict(manifest,scope='other'),Path('/'),parent,info))
            for wrong in (dict(st_uid=9876),dict(st_gid=9875),dict(st_mode=0o40775),dict(st_mode=0o42750)):
                values=vars(info).copy();values.update(wrong)
                self.assertFalse(publisher.approved_daily_group(manifest,Path('/'),parent,SimpleNamespace(**values)))
            docs_only=copy.deepcopy(manifest)
            for row in docs_only['files']:
                if row['candidate'] in scope.RUNTIME:
                    row['beforeSha256']=row['sha256']
            (stage/'approved-manifest.json').write_text(json.dumps(docs_only),encoding='utf-8')
            with patch.object(scope,'HERE',stage):
                existing=scope.load_base()
            self.assertEqual(len(existing.validate(docs_only,stage)),len(docs_only['files']))
            with patch('subprocess.run') as service:
                publisher.restart_for(docs_only)
                service.assert_not_called()
            fs=Path(tmp)/'fs'
            import shutil
            shutil.copytree(stage/'candidate/artifact',fs/'knowledge-releases'/scope.RELEASE)
            from knowledge_catalog import select
            p=fs/'knowledge-releases'/scope.RELEASE/'index.json'
            value=select(fs,'knowledge-releases/'+scope.RELEASE+'/index.json',hashlib.sha256(p.read_bytes()).hexdigest(),['FC27'],['fc.marketing.attribution'])
            self.assertIn('归FC项目',value['entries'][0]['content'])
            with self.assertRaisesRegex(ValueError,'already_exists'):
                prepare.prepare(ROOT,stage,'a'*40)

    def test_scope_cannot_touch_pricing_teaching_policy_or_schedule(self):
        rows=[dict(candidate=n,target=p) for n,p in scope.RUNTIME.items()]
        rows.append(dict(candidate='artifact/index.json',target=scope.PREFIX+'index.json'))
        value={'files':rows}
        scope.targets(value)
        for target in ('/opt/fs-hermes-fc/business-baseline.md','/var/lib/fs-hermes-fc/fs/nightly-schedule.json','/var/lib/fs-hermes-fc/fs/knowledge-load-policy.json','/etc/systemd/system/anything.timer'):
            bad=copy.deepcopy(value)
            bad['files'].append(dict(candidate='artifact/escape',target=target))
            with self.assertRaisesRegex(ValueError,'boundary'):
                scope.targets(bad)


class RouteRefresh(unittest.TestCase):
    def setUp(self):
        # Reuse the deployed-policy/canonical-Git seam exercised by the previous releases.
        spec = importlib.util.spec_from_file_location('overlay_fixture', ROOT / 'tests/test_prepare_order_email_knowledge.py')
        self.fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.fixture)
        self.env = self.fixture.OverlayTest()
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.builder = self.fixture.builder
        self.templates = [self.fixture.row(identity, 'main-v2', path, body) for identity, path, body in
                          [('fs.data.sources', 'data.md', b'new data'), ('fc.pricing.v3', 'fc.md', b'new pricing')]]
        self.nav = self.env.navigation_snapshot(self.templates, {'data.md': b'new data', 'fc.md': b'new pricing'})
        preflight = self.env.snapshot / 'preflight.json'
        info = json.loads(preflight.read_bytes())
        for reader in (scope.HOST_FILE, scope.NATIVE_FILE):
            info['protected'][scope.HISTORY_TARGETS[reader]] = self.builder.sha(b'original reader')
        preflight.write_bytes(self.builder.encoded(info))
        policy = self.env.policy
        manager, member = policy['task_routes']['routes']
        policy['task_routes']['routes'] = [manager] + [
            dict(member, owner='member-' + str(i), channel='feishu',
                 entry_ids=['fs.data.sources'] if i == 0 else member['entry_ids']) for i in range(6)]
        self.manager_raw = json.dumps(manager, separators=(', ', ' : ')).encode()
        self.policy_raw = json.dumps(policy).encode().replace(json.dumps(manager).encode(), self.manager_raw)
        (self.env.snapshot / 'policy.json').write_bytes(self.policy_raw)

    def members(self):
        return self.builder.prepare(ROOT, self.env.snapshot, self.env.output, self.fixture.COMMIT,
                                    refresh_member_routes=True)

    def test_members_keep_original_scope_and_select_commit_revisions(self):
        self.templates[0]['modules'].append('marketing')
        self.templates[0]['context_mode'] = 'on_demand'
        result = self.members()
        self.assertEqual(result['release'], scope.FC_V61 + '-' + self.fixture.COMMIT)
        manifest = result['manifest']
        self.assertEqual([r['candidate'] for r in manifest['files'] if r['candidate'].startswith('runtime/')],
                         [scope.POLICY_FILE])
        staged = self.env.output / 'candidate'
        policy_bytes = (staged / scope.POLICY_FILE).read_bytes()
        self.assertIn(self.manager_raw, policy_bytes)
        policy = json.loads(policy_bytes)
        before = self.env.policy
        self.assertEqual(policy['task_routes']['routes'][0], before['task_routes']['routes'][0])
        self.assertEqual(policy['requests'], before['requests'])
        for new, old in zip([*policy['native']['routes'], *policy['task_routes']['routes'][1:]],
                            [*before['native']['routes'], *before['task_routes']['routes'][1:]]):
            self.assertEqual(dict(new, catalog=old['catalog'], sha256=old['sha256']), old)
            selected = old.get('entry_ids', ['fs.data.sources', 'fc.pricing.v3'])
            path = new['catalog'].split(result['release'] + '/')[1]
            raw = (staged / 'artifact' / path).read_bytes()
            self.assertEqual(self.builder.sha(raw), new['sha256'])
            prior_rows = {r['id']: r for r in self.env.old[old['catalog']][0]['entries'] if r['layer'] == 'current'}
            for row in json.loads(raw)['entries']:
                if row['layer'] == 'current':
                    self.assertEqual(row['modules'], prior_rows[row['id']]['modules'])
                    self.assertEqual(row.get('context_mode'), prior_rows[row['id']].get('context_mode'))
            self.assertEqual({r['id']: r['revision'] for r in json.loads(raw)['entries'] if r['layer'] == 'current'},
                             dict.fromkeys(selected, 'main-v2'))
        protected = {r['path']: r['sha256'] for r in manifest['unchangedRequired']}
        manager = before['task_routes']['routes'][0]
        self.assertEqual(protected[scope.FS_ROOT + manager['catalog']], manager['sha256'])
        self.assertIn(scope.BASELINE_TARGET, protected)
        self.assertIn(scope.READER_TARGET, protected)

    def grant_fixture(self):
        identity = 'fc.marketing.retention-email'
        path = 'knowledge/customer-tracking/RETENTION-EMAIL.md'
        self.templates.append(self.fixture.row(identity, 'retention-v1', path, b'approved email rules'))
        self.nav['source_references'] = {identity: 'retention-v1'}
        original = self.builder.git_bytes

        def git(root, commit, name):
            if name == path:
                return b'approved email rules'
            return original(root, commit, name)

        stub = patch.object(self.builder, 'git_bytes', side_effect=git)
        stub.start()
        self.addCleanup(stub.stop)
        return identity

    def test_navigation_requires_explicit_grant_and_only_changes_manager(self):
        identity = self.grant_fixture()
        with self.assertRaisesRegex(ValueError, 'grant'):
            self.env.prepare_navigation()
        with self.assertRaisesRegex(ValueError, 'grant'):
            self.builder.prepare(ROOT, self.env.snapshot, self.env.output, self.fixture.COMMIT,
                                 mmoexp_navigation=True, granted_entry_ids=['fs.data.sources'])
        result = self.builder.prepare(ROOT, self.env.snapshot, self.env.output, self.fixture.COMMIT,
                                      mmoexp_navigation=True, granted_entry_ids=[identity])
        self.assertEqual(result['manifest']['grantedEntryIds'], [identity])
        policy = json.loads((self.env.output / 'candidate' / scope.POLICY_FILE).read_bytes())
        self.assertEqual(policy['task_routes']['routes'][0]['entry_ids'],
                         self.env.policy['task_routes']['routes'][0]['entry_ids'] + [scope.NAVIGATION_ID, identity])
        self.assertEqual(policy['native'], self.env.policy['native'])
        self.assertEqual(policy['task_routes']['routes'][1:], self.env.policy['task_routes']['routes'][1:])
        self.assertEqual(policy['requests'], self.env.policy['requests'])

    def test_member_public_pack_is_sufficient_without_git_on_the_publish_host(self):
        import contextlib
        import io
        import zipfile
        with patch.object(sys, 'path', [str(ROOT / 'tools'), *sys.path]):
            import capture_mmoexp_navigation_snapshot as capture
            package = self.env.base / 'member.zip'
            unpacked = self.env.base / 'public'

            def blob(argv, *, cwd):
                commit, name = argv[-1].split(':', 1)
                return self.builder.git_bytes(cwd, commit, name)

            receipt = io.StringIO()
            with patch.object(capture.subprocess, 'check_output', side_effect=blob), contextlib.redirect_stdout(receipt):
                capture.public_source_pack(ROOT, self.fixture.COMMIT, package, refresh_member_routes=True)
            with zipfile.ZipFile(package) as archive:
                archive.extractall(unpacked)
            with patch.object(self.builder, 'git_bytes', side_effect=AssertionError('Git on publish host')):
                result = self.builder.prepare(unpacked, self.env.snapshot, self.env.output, self.fixture.COMMIT,
                                              refresh_member_routes=True,
                                              offline_navigation_source_sha=json.loads(receipt.getvalue())['manifest_sha256'])
            self.assertEqual(result['catalog_count'], 3)

    def test_member_stage_rejects_other_policy_changes_and_missing_guards(self):
        result = self.members()
        stage = self.env.output / 'candidate'
        path = stage / scope.POLICY_FILE
        original = path.read_bytes()
        changed = json.loads(original)
        changed['task_routes']['routes'][0]['entry_ids'].append('fc.marketing.retention-email')
        path.write_bytes(json.dumps(changed).encode())
        with self.assertRaisesRegex(ValueError, 'member_unrelated_policy_change'):
            scope.check_member_refresh(result['manifest'], stage)
        path.write_bytes(original)
        result['manifest']['unchangedRequired'] = []
        with self.assertRaisesRegex(ValueError, 'member_protected'):
            scope.check_member_refresh(result['manifest'], stage)

    def test_missing_main_current_rejects_whole_member_release(self):
        self.templates[0]['layer'] = 'archive'
        with self.assertRaisesRegex(ValueError, 'canonical_current_required:fs.data.sources'):
            self.members()
        self.assertFalse(self.env.output.exists())

    def test_serial_publications_use_fresh_snapshot_independent_ids_and_immutable_trees(self):
        import contextlib
        import shutil
        catalog = self.builder.pinned_module(ROOT, self.fixture.COMMIT, self.builder.MODULE + '/source/knowledge_catalog.py')
        identity = self.grant_fixture()
        root = self.env.base / '187'
        fs = root / scope.FS_ROOT.lstrip('/')
        runtime = root / 'opt/fs-hermes-fc'
        shutil.copytree(self.env.snapshot / 'knowledge-releases', fs / 'knowledge-releases')
        self.fixture.write(fs / 'knowledge-load-policy.json', self.policy_raw)
        for name in ('business-baseline.md', 'knowledge_catalog.py'):
            self.fixture.write(runtime / name, (self.env.snapshot / name).read_bytes())
        with patch.object(sys, 'path', [str(ROOT / 'tools'), *sys.path]):
            import capture_mmoexp_navigation_snapshot as capture
        guards = {root / path.as_posix().lstrip('/') for path in capture.publisher_protection(ROOT / capture.BASE_PUBLISHER)}
        for path in guards | {runtime / 'business_context.py', runtime / 'fs_native_knowledge.py', runtime / 'conversation_knowledge.py'}:
            if not path.exists():
                self.fixture.write(path, b'original reader')

        def capture_stage(name, member):
            snap = self.env.base / name
            with patch.multiple(capture, FS=fs, RUNTIME=runtime, BASELINE=runtime / 'business-baseline.md'), \
                    patch.dict(sys.modules, knowledge_catalog=catalog), patch.object(sys, 'path', list(sys.path)), \
                    patch.object(capture.subprocess, 'check_output', return_value='ActiveState=active'):
                data = capture.snapshot(guards, refresh_member_routes=member)
            # The test host mirrors 187 below a temp root. Restore the manifest's absolute production names.
            info = json.loads(data['preflight.json'])
            info['protected'] = {'/' + Path(p).relative_to(root).as_posix(): h for p, h in info['protected'].items()}
            data['preflight.json'] = self.builder.encoded(info)
            self.builder.write_payloads(snap, data)
            return snap

        def prepare_stage(stage_name, snap, member):
            stage = self.env.base / stage_name
            manifest = self.builder.prepare(ROOT, snap, stage, self.fixture.COMMIT, refresh_member_routes=member,
                                            mmoexp_navigation=not member, granted_entry_ids=[] if member else [identity])['manifest']
            manifest['releaseReady'] = True
            raw = self.builder.encoded(manifest)
            (stage / 'approved-manifest.json').write_bytes(raw)
            spec = importlib.util.spec_from_file_location('staged_publisher', stage / 'release.py')
            adapter = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(adapter)
            base = adapter.load_base()
            # The real publisher validates the manifest, CAS, files and journal. Only host OS/services are modeled.
            def protected(value, target_root, **kwargs):
                for row in value['unchangedRequired']:
                    if base.digest(base.rooted(target_root, row['path'])) != row['sha256']:
                        raise ValueError('protected source drift')
            base.guards = protected
            base.retirement = lambda *_: None
            base.directory_sync = lambda *_: None
            for fence in ('locks', 'live_lock', 'model_release_lock', 'hermes_admission_fence'):
                setattr(base, fence, lambda *_: contextlib.nullcontext())
            return base, manifest, stage, self.builder.sha(raw), raw

        nav_snap = capture_stage('nav-snapshot', False)
        stale = prepare_stage('stale', capture_stage('stale-snapshot', True), True)
        nav, manifest, stage, approval, raw = prepare_stage('nav', nav_snap, False)
        nav_id, member_id = 'nav-20261209T010000Z', 'nav-20261209T010001Z'
        self.assertEqual(nav.inspect(manifest, stage, root)['grantedEntryIds'], [identity])
        first = nav.apply(manifest, stage, approval, raw, nav_id, root)
        manager_policy = (fs / 'knowledge-load-policy.json').read_bytes()
        nav_dir = fs / 'knowledge-releases' / manifest['knowledgeRelease']
        first_files = {p: p.read_bytes() for p in nav_dir.rglob('*') if p.is_file()}
        old_base, old_manifest, old_stage, old_approval, old_raw = stale
        with self.assertRaisesRegex(ValueError, 'target baseline drift'):
            old_base.apply(old_manifest, old_stage, old_approval, old_raw, member_id, root)
        fresh = capture_stage('member-snapshot', True)
        member, second_manifest, second_stage, second_approval, second_raw = prepare_stage('members', fresh, True)
        manager = json.loads(manager_policy)['task_routes']['routes'][0]
        manager_index = json.loads((fs / manager['catalog']).read_bytes())
        retention = next(row for row in manager_index['entries'] if row['id'] == identity)
        relative = manager_index['source_root'] + '/' + retention['source']['path']
        body_path = fs / relative
        original_body = body_path.read_bytes()
        drift = original_body + b'changed outside publisher'
        body_path.write_bytes(drift)

        def live_files():
            return {p.relative_to(root): self.builder.sha(p.read_bytes()) if p.is_file() else None
                    for p in root.rglob('*')}

        drifted_state = live_files()
        with self.assertRaisesRegex(ValueError, 'source_changed:' + identity):
            capture_stage('drifted-snapshot', True)
        self.assertFalse((self.env.base / 'drifted-snapshot').exists())
        # Older captures may honestly pin already-corrupted bytes, or omit the retained source guard.
        (fresh / relative).write_bytes(drift)
        preflight_path = fresh / 'preflight.json'
        preflight = json.loads(preflight_path.read_bytes())
        guard = scope.FS_ROOT + relative
        preflight['protected'][guard] = self.builder.sha(drift)
        preflight_path.write_bytes(self.builder.encoded(preflight))
        with self.assertRaisesRegex(ValueError, 'snapshot_source_changed:' + identity):
            prepare_stage('invalid-member-plan', fresh, True)
        (fresh / relative).write_bytes(original_body)
        del preflight['protected'][guard]
        preflight_path.write_bytes(self.builder.encoded(preflight))
        with self.assertRaisesRegex(ValueError, 'source_cas_invalid'):
            prepare_stage('invalid-member-plan', fresh, True)
        self.assertFalse((self.env.base / 'invalid-member-plan').exists())
        # A previously captured valid plan must still reject a subsequent live change under the publisher lock.
        with self.assertRaisesRegex(ValueError, 'protected source drift'):
            member.apply(second_manifest, second_stage, second_approval, second_raw, member_id, root)
        self.assertEqual(live_files(), drifted_state)
        body_path.write_bytes(original_body)
        member_dir = fs / 'knowledge-releases' / second_manifest['knowledgeRelease']
        member_dir.mkdir()
        with self.assertRaisesRegex(ValueError, 'immutable_release_already_exists'):
            member.inspect(second_manifest, second_stage, root)
        member_dir.rmdir()
        second = member.apply(second_manifest, second_stage, second_approval, second_raw, member_id, root)
        self.assertEqual((Path(first['backup']).name, Path(second['backup']).name), (nav_id, member_id))
        self.assertTrue((member_dir / 'index.json').is_file())
        self.assertEqual(first_files, {p: p.read_bytes() for p in nav_dir.rglob('*') if p.is_file()})
        policy = json.loads((fs / 'knowledge-load-policy.json').read_bytes())
        manager, *members = policy['task_routes']['routes']
        for route in [manager, *members, *policy['native']['routes']]:
            readback = catalog.select(fs, route['catalog'], route['sha256'], route['modules'], route.get('entry_ids'))
            self.assertEqual(readback['status'], 'available')
            self.assertEqual(readback['source_commit'], self.fixture.COMMIT)
            self.assertEqual(identity in {r['id'] for r in readback['entries']}, route is manager)
        self.assertEqual((Path(second['backup']) / 'files' / scope.POLICY_FILE).read_bytes(), manager_policy)
        self.assertEqual((Path(first['backup']) / 'files' / scope.POLICY_FILE).read_bytes(), self.policy_raw)
        member.rollback(Path(second['backup']), second_approval, root)
        self.assertEqual((fs / 'knowledge-load-policy.json').read_bytes(), manager_policy)
        nav.rollback(Path(first['backup']), approval, root)
        self.assertEqual((fs / 'knowledge-load-policy.json').read_bytes(), self.policy_raw)

    def test_member_source_drift_rejected(self):
        self.templates[0]['source']['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'canonical_source_changed:fs.data.sources'):
            self.members()
        self.assertFalse(self.env.output.exists())

    def test_member_snapshot_source_drift_rejected(self):
        (self.env.snapshot / 'knowledge-releases/old-2/sources/baseline.md').write_bytes(b'drift')
        with self.assertRaisesRegex(ValueError, 'knowledge_source_changed'):
            self.members()
        self.assertFalse(self.env.output.exists())

    def test_existing_immutable_member_directory_rejected(self):
        path = self.env.snapshot / 'preflight.json'
        info = json.loads(path.read_bytes())
        info['immutable_directories'].append(scope.FC_V61 + '-' + self.fixture.COMMIT)
        path.write_bytes(self.builder.encoded(info))
        with self.assertRaisesRegex(ValueError, 'release_already_exists'):
            self.members()
        self.assertFalse(self.env.output.exists())
