"""Offline verification for the customer-maintenance delta builder."""
from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import stat
from types import SimpleNamespace
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[2]
sys.path.insert(0, str(ROOT / 'deploy'))
import maintenance_release as release
import customer_zone_delta as delta


def exercise_rollback_runtime(root):
    from tracking_controller import TrackingController
    from maintenance_ledger import Ledger
    import maintenance_reconcile

    now = datetime.now(timezone.utc)
    root.mkdir(mode=0o700)
    user = 'admin'
    initial = TrackingController(root, lambda user: user == 'admin', auto_start=False)
    ledger = Ledger(initial.store.db)
    ledger.save_rule('rule', 0, dict(enabled=True, priority=0, daily_quota=4, template={'id': 123}), user, now)
    ledger.set_auto('rule', True, user, now)
    expected = {}
    for name in ('job', 'unknown', 'register', 'unsent'):
        ident = ledger.enqueue(name, name, name + '@example.net', 'rule', now)
        ledger.commit_review(ident, dict(decision='pass', digest=name), name, now)
        ledger.decide(ident, 'confirmed', user, now)
        if name != 'unsent':
            row = ledger.claim(ident, now)
            receipt = {'job': {'state':'pending', 'job_id':'original-job'},
                       'unknown': {'state':'unknown'},
                       'register': {'state':'pending_register'}}[name]
            ledger.result(ident, 'dispatching', receipt, now)
            expected[name] = (ident, row['batch'])
        else:
            expected[name] = (ident, None)
    with patch.dict(os.environ, {'FS_CUSTOMER_MAINTENANCE_DISPATCH':'1'}), patch('threading.Thread') as thread:
        controller = TrackingController(root, lambda user: user == 'admin')
    phase_loops = {call.kwargs['args'][0] for call in thread.call_args_list if 'args' in call.kwargs}
    assert phase_loops == {'reconcile'}, phase_loops
    assert ledger.entry(expected['unsent'][0])['state'] == 'void'
    rule, = ledger.rules()
    assert not rule['enabled'] and not rule['auto_enabled']

    def lookup(job, email, batch):
        assert (job, email, batch) == ('original-job', 'job@example.net', expected['job'][1])
        return {'state':'confirmed', 'member_coupon_id':'222'}

    with patch.object(maintenance_reconcile, 'read_job', lookup):
        ident = expected['job'][0]
        before = ledger.entry(ident)
        query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_job_receipt'], id=[ident])
        code, receipt = controller.get(user, query)
        assert code == 200 and receipt['state'] == 'confirmed' and receipt['checked_at']
        assert ledger.entry(ident) == before
        controller.reconcile_maintenance()
    assert ledger.entry(expected['job'][0])['state'] == 'issued'

    query = dict(mode=['hermes'], structure=['customer_tracking'], view=['phase_manual'])
    code, result = controller.get(user, query)
    assert code == 200 and {row['id'] for row in result['items']} == {expected[k][0] for k in ('unknown', 'register')}
    for kind in ('unknown', 'register'):
        ident, batch = expected[kind]
        payload = dict(kind='hermes_customer_tracking', action='phase_result', id=ident,
                       batch=batch, state='manually_closed', evidence='checked original batch')
        for action in (lambda: controller.post('viewer', payload), lambda: controller.get('viewer', query)):
            try:
                action()
            except PermissionError:
                pass
            else:
                raise AssertionError('non-admin admitted')
        assert controller.post(user, payload) == (200, {'changed': True})
        assert ledger.entry(ident)['state'] == 'manually_closed'
    try:
        controller.post(user, dict(kind='hermes_customer_tracking', action='phase_rule'))
    except ValueError:
        pass
    else:
        raise AssertionError('phase rule write enabled during rollback')
    assert 'maintenance_dispatch' not in sys.modules
    assert 'maintenance_service' not in sys.modules


class MaintenanceRelease(unittest.TestCase):
    def test_email_identity_scope_only_replaces_existing_programs(self):
        targets, new_files = delta.SCOPES['customer-zone-email-identity-20261212']
        self.assertEqual({f'source/{name}.py': f'/opt/fs-hermes-fc/{name}.py' for name in (
            'maintenance_service', 'maintenance_sources', 'maintenance_ledger', 'maintenance_mid',
            'vip_maintenance', 'maintenance_mail_recovery', 'tracking_controller', 'maintenance_email',
            'maintenance_reminders')}, targets)
        self.assertFalse(new_files)

    def test_stock_slot_scope_only_replaces_the_existing_maintenance_program(self):
        targets, new_files = delta.SCOPES['customer-zone-stock-slots-20261212']
        self.assertEqual({'source/maintenance_service.py': '/opt/fs-hermes-fc/maintenance_service.py'}, targets)
        self.assertFalse(new_files)

    def test_alias_followup_scope_only_replaces_the_existing_maintenance_program(self):
        targets, new_files = delta.SCOPES['customer-zone-alias-followup-20261212']
        self.assertEqual({'source/maintenance_service.py': '/opt/fs-hermes-fc/maintenance_service.py'}, targets)
        self.assertFalse(new_files)

    def test_campaign_ga4_update_requires_three_installed_files(self):
        targets, new_files = delta.SCOPES['customer-zone-campaign-ga4-update-20261211']
        self.assertEqual({
            'source/maintenance_campaign_effects.py': '/opt/fs-hermes-fc/maintenance_campaign_effects.py',
            'frontend/index.html': release.STATIC + '/index.html',
            'frontend/phase.js': release.STATIC + '/phase.js',
        }, targets)
        self.assertEqual(set(), new_files)
        self.assertEqual({'source/maintenance_campaign_effects.py'}, delta.SCOPES[delta.CAMPAIGN_EFFECTS_SCOPE][1])

    def test_multihue_scopes_are_static_only(self):
        shared, new = delta.SCOPES['fs-shared-theme-20261211']
        root = '/var/lib/fs-navigation-formal-static/'
        self.assertEqual({
            root + 'workspace-native-20261006-561eda9b98e2/ui/fs-tokens.css',
            '/opt/fs-campaign-dashboard/analytics/fs-tokens.css',
            root + 'seo-ui-1e574026955c20b0/fs-tokens.css',
            root + 'fc-project-review-20261119-5dd53aaff318/fs-tokens.css',
            '/opt/fs-campaign-dashboard/analytics/dashboard.css',
            '/var/www/hub/hermes-nav.css',
            '/var/www/hub/chrome.css',
            '/var/www/hub/navigation-experience.css',
            '/var/www/dashboard/fs-home/hubnav.css',
            root + 'workspace-native-20261006-561eda9b98e2/ui/hubnav.css',
            '/var/www/dashboard/tasks/styles.css',
            '/opt/auth-portal/login.html',
            '/opt/auth-portal/registration-runtime/20261007-ca6258ad/web/base.css',
            root + 'management-20261103-35b15739c381/management.css',
            root + 'management-home-profit-9f3ebcdd6009/management-live.css',
        }, set(shared.values()))
        self.assertFalse(new)
        customer, new = delta.SCOPES['customer-zone-multihue-20261211']
        self.assertEqual({release.STATIC + '/' + name for name in ('index.html', 'page.css', 'phase.js')},
                         set(customer.values()))
        self.assertFalse(new)

    def test_background_schedule_scope_contains_only_seven_existing_python_files(self):
        targets, new_files = delta.SCOPES['customer-background-schedule-20261211']
        names = ('controller', 'tracking_controller', 'maintenance_service', 'maintenance_ledger',
                 'maintenance_reconcile', 'maintenance_mamba_sync', 'vip_maintenance')
        self.assertEqual({f'source/{name}.py': f'/opt/fs-hermes-fc/{name}.py' for name in names}, targets)
        self.assertFalse(new_files)

    def test_ui_upgrade_scope_updates_only_three_frontend_files(self):
        targets, new_files = delta.SCOPES['customer-zone-ui-upgrade-20261211']
        self.assertEqual({
            'frontend/index.html': release.STATIC + '/index.html',
            'frontend/page.css': release.STATIC + '/page.css',
            'frontend/phase.js': release.STATIC + '/phase.js',
        }, targets)
        self.assertEqual(set(), new_files)

    def test_email_wording_scope_updates_only_existing_templates_and_copy(self):
        targets, new_files = delta.SCOPES['customer-zone-email-wording-20261211']
        self.assertEqual(25, len(targets))
        self.assertEqual('/opt/fs-hermes-fc/coupon-email-templates/coupon-copy.json', targets[delta.COUPON_COPY])
        self.assertTrue(all(name.startswith('source/coupon-email-templates/') for name in targets))
        self.assertEqual(set(), new_files)

    def test_mail_history_adds_only_the_bounded_recovery_worker(self):
        targets, new_files = delta.SCOPES['customer-zone-mail-history-20261212']
        self.assertEqual({'frontend/index.html', 'frontend/phase.js', 'source/maintenance_contact_effects.py',
                          'source/maintenance_email.py', 'source/maintenance_reminders.py', 'source/maintenance_service.py',
                          'source/maintenance_dispatch.py', 'source/maintenance_mail_recovery.py'}, set(targets))
        self.assertEqual({'source/maintenance_mail_recovery.py'}, new_files)

    def test_realized_effects_scope_only_replaces_existing_program_files(self):
        targets, new_files = delta.SCOPES['customer-zone-realized-effects-20261212']
        self.assertEqual({'frontend/index.html', 'frontend/phase.js', 'source/maintenance_contact_effects.py',
                          'source/maintenance_mid.py', 'source/maintenance_mid_effects.py',
                          'source/maintenance_ledger.py'}, set(targets))
        self.assertFalse(new_files)

    def test_mid_email_funnel_scope_updates_only_existing_funnel_files(self):
        targets, new_files = delta.SCOPES['customer-zone-mid-email-funnel-20261211']
        self.assertEqual({
            'source/maintenance_contact_effects.py': '/opt/fs-hermes-fc/maintenance_contact_effects.py',
            'source/tracking_controller.py': '/opt/fs-hermes-fc/tracking_controller.py',
            'frontend/index.html': release.STATIC + '/index.html',
            'frontend/phase.js': release.STATIC + '/phase.js',
        }, targets)
        self.assertEqual(set(), new_files)

    def test_campaign_preview_hotfix_stages_only_two_existing_sources(self):
        source_commit, previous_commit = '1' * 40, '2' * 40
        scope = 'customer-zone-campaign-preview-hotfix-20261207'
        range_source = 'releases/fs-dashboard/daily-archive-20261021/source/range_api.py'
        range_target = '/opt/fs-exact-range-20261001/range_api.py'
        customer_source = release.RELEASE + '/source/maintenance_sources.py'
        customer_target = '/opt/fs-hermes-fc/maintenance_sources.py'
        active = {range_target: delta.sha(b'old range'), customer_target: delta.sha(b'old customer'),
                  **{path: '3' * 64 for path in delta.PROTECTED if path != range_target}}
        blobs = {
            f'{previous_commit}:{range_source}': b'old range',
            f'{previous_commit}:{customer_source}': b'old customer',
            f'{source_commit}:{range_source}': b'new range',
            f'{source_commit}:{customer_source}': b'new customer',
        }

        def read_blob(args, **kwargs):
            revision, path = args[-1].split(':')
            addr = args[-1]
            if addr in blobs:
                return blobs[addr]
            self.assertEqual(source_commit, revision)
            return (REPO / path).read_bytes()

        with TemporaryDirectory() as directory, patch.object(delta.subprocess, 'check_output', side_effect=read_blob):
            capture = Path(directory)
            (capture / 'sha256.json').write_text(json.dumps(active), encoding='utf-8')
            stage = capture / 'stage'
            manifest = delta.prepare(REPO, source_commit, previous_commit, capture, stage, scope)
            self.assertEqual({range_target, customer_target}, {row['target'] for row in manifest['files']})
            self.assertEqual(set(active) - {range_target, customer_target},
                             {row['path'] for row in manifest['unchangedRequired']})
            self.assertEqual(manifest['files'], delta.publisher(stage).validate(manifest, stage))
            active[range_target] = '4' * 64
            (capture / 'sha256.json').write_text(json.dumps(active), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'customer_zone_active_source_drift.*range_api'):
                delta.prepare(REPO, source_commit, previous_commit, capture, capture / 'drift', scope)

    def test_retention_rollback_disables_coupon_mail_before_restoring_source(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            stage = root / 'stage'
            backup = root / 'backup'
            stage.mkdir()
            backup.mkdir()
            frozen = (REPO / delta.BASE).read_bytes()
            (stage / 'release_navigation_base.py').write_bytes(frozen)
            database = root / 'var/lib/fs-hermes-fc/fs/customer-tracking/tracking.db'
            database.parent.mkdir(parents=True)
            with closing(sqlite3.connect(database)) as db, db:
                db.execute('CREATE TABLE maintenance_email_policy (id,revision,enabled,daily_limit,changed_at,actor,reason,enabled_at)')
                db.execute("INSERT INTO maintenance_email_policy VALUES(1,3,1,20,'fixture','operator',NULL,'fixture')")

            old, new = b'previous source', b'active source'
            targets, added = delta.SCOPES[delta.RETENTION_SCOPE]
            changed = 'source/maintenance_email.py'
            files = []
            for name, target in targets.items():
                path = root / target.lstrip('/')
                if name not in added:
                    saved = backup / 'files' / name
                    saved.parent.mkdir(parents=True, exist_ok=True)
                    saved.write_bytes(old)
                if name == changed:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(new)
                files.append(dict(candidate=name, target=target, beforeSha256=None if name in added else delta.sha(old),
                                  sha256=delta.sha(new)))
            manifest = dict(scope=delta.RETENTION_SCOPE, schemaVersion=1, files=files)
            raw = json.dumps(manifest).encode()
            (stage / 'approved-manifest.json').write_bytes(raw)
            (backup / 'approved-manifest.json').write_bytes(raw)
            journal = dict(manifest=manifest, approvedManifestSha256=delta.sha(raw),
                           files=[dict(row, intent=row['candidate'] == changed, beforeMode=0o644) for row in files])
            pub = delta.publisher(stage)
            restored = root / targets[changed].lstrip('/')
            def write(path, data, mode):
                if path == restored:
                    with closing(sqlite3.connect(database)) as db:
                        state = db.execute('SELECT enabled,reason,enabled_at,revision FROM maintenance_email_policy').fetchone()
                    self.assertEqual((0, 'rollback_external_suppression', None, 4), state)
                path.write_bytes(data)
            with patch.object(pub, 'atomic', side_effect=write):
                pub.rollback_journal(backup, journal, root)
            self.assertEqual(old, restored.read_bytes())
            self.assertEqual(dict(enabled=False, reason='rollback_external_suppression'), journal['couponMailPolicy'])

    def test_old_path_redirects_and_every_new_static_route_retains_actual_guard(self):
        fixture = 'unrelated\n'
        for route, file in (('', 'index.html'), ('page.js', 'tracking-page.js'), ('page.css', 'page.css')):
            fixture += ('location = ' + release.OLD + route + ' {\n'
                        + '    ' + release.GUARD + '\n    alias /var/www/example/' + file + ';\n}\n')
        result = release.replace_routes(fixture)
        self.assertIn('location = ' + release.OLD + ' { return 302 ' + release.NEW + '; }', result)
        self.assertIn(release.NEW + 'reconcile/', result)
        self.assertIn(release.STATIC + '/phase.js', result)
        self.assertEqual(7, result.count(release.GUARD))
        self.assertIn('unrelated', result)
        with self.assertRaises(ValueError):
            release.replace_routes(fixture.replace(release.GUARD, ''))

    def test_live_tracking_rewrite_uses_guarded_html_location(self):
        entry = (f'location = {release.OLD} {{\n    {release.GUARD}\n'
                 f'    rewrite ^ {release.OLD}index.html last;\n}}\n')
        current = entry
        for name in ('index.html', 'page.js', 'page.css'):
            current += (f'location = {release.OLD}{name} {{\n    {release.GUARD}\n'
                        f'    alias /active/{name};\n}}\n')
        forward = release.replace_routes(current)
        self.assertIn(f'location = {release.OLD}index.html {{ return 302 {release.NEW}; }}', forward)
        recovery = release.replace_routes(current, reconcile_only=True)
        self.assertTrue(recovery.startswith(current.rstrip() + '\n\n'))

        for config, directory, asset in (
            (forward, '/dashboard/customers/', 'index.html'),
            (forward, '/dashboard/customers/reconcile/', 'reconcile.html'),
            (recovery, '/dashboard/customers/reconcile/', 'reconcile.html'),
        ):
            with self.subTest(directory=directory, rollback=config is recovery):
                entry = config.split(f'location = {directory} {{\n', 1)[1].split('\n}', 1)[0]
                self.assertIn(f'rewrite ^ {directory}index.html last;', entry)
                self.assertNotIn('alias ', entry)
                page = config.split(f'location = {directory}index.html {{\n', 1)[1].split('\n}', 1)[0]
                self.assertIn(release.GUARD, page)
                self.assertIn(f'alias {release.STATIC}/{asset};', page)
        with self.assertRaises(ValueError):
            release.replace_routes(current.replace(release.GUARD + '\n    alias /active/index.html;',
                                                   'alias /active/index.html;'))

    @unittest.skipUnless(os.name == 'posix', 'checks POSIX directory and file modes')
    def test_static_writer_overrides_private_umask_for_exact_nginx_assets(self):
        def atomic(path, data, mode=0o644):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(mode)

        def no_target_link(path):
            if path.exists() and not path.is_file():
                raise ValueError('target is not a regular file')

        publisher = SimpleNamespace(atomic=atomic, no_target_link=no_target_link)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / release.STATIC.lstrip('/') / 'index.html'
            target.parent.parent.mkdir(parents=True)
            release.bind_static_permissions(publisher, root)
            before = os.umask(0o077)
            try:
                publisher.atomic(target, b'page')
                unrelated = root / 'backup' / 'journal.json'
                publisher.atomic(unrelated, b'{}', 0o600)
            finally:
                os.umask(before)
            self.assertEqual(stat.S_IMODE(target.parent.stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o644)
            self.assertEqual(stat.S_IMODE(unrelated.parent.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(unrelated.stat().st_mode), 0o600)

    def test_rollback_candidate_keeps_only_the_manual_and_reconcile_surfaces(self):
        routes = ''
        for name in ('', 'page.js', 'page.css'):
            routes += (f'location = {release.OLD}{name} {{\n'
                       f'    {release.GUARD}\n    alias /old/{name or "index.html"};\n}}\n')
        current = json.loads((REPO / release.CONNECTOR).read_bytes())
        prior_catalog = dict(current, operations=[
            dict(row, permission_path=release.OLD) if row['name'].startswith('customer_tracking.') else row
            for row in current['operations'] if not row['name'].startswith('customer_tracking.stage_')
        ])
        for guide in prior_catalog['data_methods']['guides']:
            guide['operations'] = [name for name in guide['operations'] if not name.startswith('customer_tracking.stage_')]
        registry = json.dumps(dict(sections=[
            dict(id='analytics', ids=['user-analytics']), dict(id='brain', ids=['customer-tracking'], intro=''),
        ], tools=[dict(id='customer-tracking', section='brain', path=release.OLD)]))
        active = dict(routes=routes, registry=registry, hubnav='const BUILTIN=' + registry + ';',
                      nav='const registry=' + registry + ';',
                      iam='("/dashboard/fs-home/brain", "/dashboard/fs-home/hermes",',
                      catalog=json.dumps(prior_catalog))
        with TemporaryDirectory() as root:
            root = Path(root)
            baseline, output, composed = (root / name for name in ('baseline', 'out', 'composed'))
            baseline.mkdir()
            composed.mkdir()
            prior = dict.fromkeys(release.TARGETS.values())
            for name, value in active.items():
                raw = value.encode()
                (baseline / name).write_bytes(raw)
                prior[release.ACTIVE[name]] = release.sha(raw)
            (baseline / 'sha256.json').write_text(json.dumps(prior), encoding='utf-8')

            def read_blob(args):
                return (REPO / args[-1].split(':', 1)[1]).read_bytes()

            with patch.object(release.subprocess, 'check_output', side_effect=read_blob):
                forward = release.prepare(REPO, baseline, output, '1'*40)
            rollback = json.loads((output / 'rollback-manifest.json').read_bytes())
            forward_shas = {row['target']: row['sha256'] for row in forward['files']}
            rollback_rows = {row['target']: row for row in rollback['files']}
            for row in rollback['files']:
                self.assertEqual(forward_shas[row['target']], row['beforeSha256'])
                self.assertEqual(row['sha256'], release.sha((output / row['candidate']).read_bytes()))
            rolled_routes = (output / rollback_rows[release.NGINX]['candidate']).read_text('utf-8')
            self.assertIn(routes, rolled_routes)
            self.assertNotIn('return 302', rolled_routes)
            for suffix in ('reconcile/', 'phase.js', 'page.css'):
                self.assertIn('location = ' + release.NEW + suffix, rolled_routes)
            self.assertEqual(6, rolled_routes.count(release.GUARD))
            self.assertIn(release.ACTIVE['iam'], rollback_rows)
            restored_registry = (output / rollback_rows[release.ACTIVE['registry']]['candidate']).read_text('utf-8')
            self.assertEqual(registry, restored_registry)
            page = (output / rollback_rows[release.STATIC + '/reconcile.html']['candidate']).read_text('utf-8')
            self.assertIn('href="' + release.OLD + '"', page)

            for manifest in (forward, rollback):
                for row in manifest['files']:
                    if row['target'].startswith('/opt/fs-hermes-fc/'):
                        (composed / Path(row['target']).name).write_bytes((output / row['candidate']).read_bytes())
            with patch.object(sys, 'path', [str(composed), str(ROOT / 'source'), *sys.path]), patch.dict(sys.modules):
                for name in ('tracking_controller', 'vip_maintenance', 'maintenance_ledger', 'maintenance_review',
                             'maintenance_reconcile', 'maintenance_service', 'maintenance_dispatch'):
                    sys.modules.pop(name, None)
                exercise_rollback_runtime(root / 'db')

    def test_republication_accepts_only_the_preserved_manual_routes_and_iam_mapping(self):
        old_routes = ''.join(
            f'location = {release.OLD}{suffix} {{\n'
            f'    {release.GUARD}\n    alias /active/{suffix or "index.html"};\n}}\n'
            for suffix in ('', 'page.js', 'page.css')
        )
        retained_routes = release.replace_routes(old_routes, reconcile_only=True)
        iam = '("/dashboard/fs-home/brain", "/dashboard/fs-home/hermes", "/other",)'
        retained_iam = release.patch_iam(iam)

        with self.subTest('routes'):
            self.assertEqual(release.replace_routes(old_routes), release.replace_routes(retained_routes))
            self.assertEqual(retained_routes, release.replace_routes(retained_routes, reconcile_only=True))
            drifted = retained_routes.replace('/reconcile.html;', '/unexpected.html;')
            with self.assertRaisesRegex(ValueError, 'existing_customer_route'):
                release.replace_routes(drifted)
        with self.subTest('iam'):
            self.assertEqual(retained_iam, release.patch_iam(retained_iam))
            with self.assertRaisesRegex(ValueError, 'prior_tracking_iam'):
                release.patch_iam(iam + '\nother = "/dashboard/customers"')

    def test_the_shared_module_is_not_a_publication_payload(self):
        self.assertFalse(any('customer_segments.py' in target for target in release.TARGETS.values()))

    def test_current_repository_navigation_and_catalog_stay_in_scope(self):
        registry = json.loads((REPO / 'ui-system/modules/native/navigation.json').read_bytes())
        groups = {row['id']: row['ids'] for row in registry['sections']}
        self.assertNotIn('customer-tracking', groups['brain'])
        adjacent = groups['analytics'].index('user-analytics')
        self.assertEqual('customer-tracking', groups['analytics'][adjacent+1])
        for name in ('hubnav.live.js', 'nav.live.js'):
            script = (REPO / release.NAV / name).read_text('utf-8')
            self.assertIn(release.NEW, script)
            self.assertNotIn(release.OLD, script)
        doc = json.loads((REPO / release.CONNECTOR).read_bytes())
        operations = [r for r in doc['operations'] if r['name'].startswith('customer_tracking.')]
        self.assertTrue(all(r['method']=='GET' and r['permission_path']==release.NEW for r in operations))
        new = next(r for r in operations if r['name']=='customer_tracking.stage_groups')
        self.assertEqual('phase_groups', new['fixed']['view'])
