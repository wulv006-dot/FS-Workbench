import hashlib
import os
import json
from pathlib import Path
import sys
import tempfile
import unittest

OPS = Path(__file__).resolve().parent
sys.path.insert(0, str(OPS.parents[1] / 'mmoexp_google_data/deployment'))
import server_publish_module as marketing


class Retention(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()

    def test_all_cleanup_groups_keep_fc_original_evidence(self):
        import release_retention as cleanup
        import time
        files = []
        for name in ('executions/original.json', 'requests/original.json', 'v3/control.sqlite3',
                     'v3/authorizations/original.json', 'state/price-writer.lock'):
            path = self.root / 'var/lib/fc27-cloud' / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'original')
            files.append(path)
        for group in ('stage', 'monitor', 'backup', 'd4'):
            cleanup.clean(self.root, group, time.time() + 90 * cleanup.DAY, apply=True)
        for path in files:
            self.assertEqual(path.read_bytes(), b'original')

    def test_marketing_keeps_current_two_previous_and_unrecognized_data(self):
        releases = self.root / 'releases'
        versions = []
        for day in range(1, 6):
            version = releases / f'2026100{day}T000000-abcdabcd'
            version.mkdir(parents=True)
            for name in marketing.FILES:
                (version / name).write_bytes(b'export')
            versions.append(version)
        (versions[1] / 'observation.json').write_bytes(b'hold')
        (self.root / 'current').symlink_to(versions[4], target_is_directory=True)
        marketing.prune_releases(self.root)
        self.assertEqual(set(releases.iterdir()), set(versions[1:]))
        (self.root / 'current').unlink()
        (self.root / 'current').symlink_to(versions[1], target_is_directory=True)
        marketing.prune_releases(self.root)
        self.assertTrue(versions[1].is_dir())

    def deployment(self, index, target='/opt/app.py', status='applied-awaiting-actual-http-role-acceptance'):
        backup = self.root / 'var/backups/fs-navigation-20261006' / f'nav-2026100{index}T000000Z'
        payload = backup / 'files/source/app.py'
        payload.parent.mkdir(parents=True)
        payload.write_bytes(f'old {index}'.encode())
        item = dict(candidate='source/app.py', target=target, written=True, intent=True,
                    beforeSha256=hashlib.sha256(payload.read_bytes()).hexdigest(),
                    sha256=hashlib.sha256(b'published').hexdigest())
        manifest = dict(files=[item], releaseReady=True)
        raw = json.dumps(manifest).encode()
        (backup / 'approved-manifest.json').write_bytes(raw)
        (backup / 'journal.json').write_text(json.dumps(dict(
            manifest=manifest, files=[item], status=status,
            approvedManifestSha256=hashlib.sha256(raw).hexdigest())))
        return payload

    def test_only_superseded_backups_expire_per_target_and_keep_journals(self):
        import release_retention as cleanup
        old, second, latest = [self.deployment(i) for i in range(1, 4)]
        other = self.deployment(4, '/opt/other.py')
        unknown = self.deployment(5, status='UNKNOWN')
        future = 2100000000
        cleanup.clean(self.root, 'backup', now=future)
        self.assertTrue(old.exists())
        cleanup.clean(self.root, 'backup', now=future, apply=True)
        self.assertFalse(old.exists())
        for kept in (other, second, latest, unknown, old.parents[2] / 'journal.json'):
            self.assertTrue(kept.exists())

    def test_stage_requires_matching_applied_manifest_age_and_file_hash(self):
        import release_retention as cleanup
        backup = self.deployment(1)
        stage = self.root / 'opt/fs-release-stage/pr10'
        payload = stage / 'candidate/source/app.py'
        payload.parent.mkdir(parents=True)
        payload.write_bytes(b'published')
        proof = stage / 'observation.json'
        proof.write_bytes(b'keep')
        manifest = stage / 'approved-manifest.json'
        manifest.write_bytes(b'{}')
        cleanup.clean(self.root, 'stage', 2100000000, True)
        self.assertTrue(payload.exists())
        manifest.write_bytes((backup.parents[2] / manifest.name).read_bytes())
        cleanup.clean(self.root, 'stage', payload.stat().st_mtime + 86400, True)
        self.assertTrue(payload.exists())
        payload.write_bytes(b'unknown')
        cleanup.clean(self.root, 'stage', 2100000000, True)
        self.assertTrue(payload.exists())
        payload.write_bytes(b'published')
        cleanup.clean(self.root, 'stage', 2100000000, True)
        self.assertFalse(payload.exists())
        for kept in (proof, backup, manifest):
            self.assertTrue(kept.exists())

    def test_monitor_removes_only_receipted_code_leaving_alerts_and_evidence(self):
        import release_retention as cleanup
        stage = self.root / 'opt/fc-ops-monitor-stage-health-20261020'
        code = stage / 'source/hooks.py'
        code.parent.mkdir(parents=True)
        code.write_bytes(b'hooks')
        receipt = stage / 'receipt.json'
        proof = stage / 'source/alert.json'
        proof.write_bytes(b'keep')
        data = dict(target='/opt/fc-ops-readonly-monitor/hooks.py',
                    after=hashlib.sha256(b'hooks').hexdigest(), applied=False)
        receipt.write_text(json.dumps(data))
        cleanup.clean(self.root, 'monitor', 2100000000, True)
        self.assertTrue(code.exists())
        receipt.write_text(json.dumps(dict(data, applied=True)))
        cleanup.clean(self.root, 'monitor', 2100000000, True)
        self.assertFalse(code.exists())
        self.assertTrue(receipt.exists() and proof.exists())

    def test_defaults_leave_user_protection_dates_and_other_docker_keys_intact(self):
        import retention_config
        daemon = {'insecure-registries': ['example.invalid'], 'log-opts': {'labels': 'app'}}
        self.assertEqual(retention_config.updated('docker', daemon),
                         {'insecure-registries': ['example.invalid'],
                          'log-opts': {'labels': 'app', 'max-size': '10m', 'max-file': '3'}})
        policy = dict(enabled=False, protected_dates=['2026-10-23', '2026-10-29'], keep_verified=2)
        users = dict(backup_retention=policy, other=1)
        self.assertEqual(retention_config.updated('users', users), dict(
            backup_retention=dict(enabled=True, protected_dates=['2026-10-23', '2026-10-29'], keep_verified=2),
            other=1))

    def test_partial_retirement_cannot_break_one_of_two_remaining_rollbacks(self):
        import release_retention as cleanup
        first = self.deployment(1)
        self.deployment(2)
        self.deployment(3)
        backup = first.parents[2]
        data = json.loads((backup / 'journal.json').read_bytes())
        other = first.with_name('other.py')
        other.write_bytes(b'unique')
        data['files'].append(dict(candidate='source/other.py', target='/opt/other.py', intent=True, written=True,
                                  beforeSha256=hashlib.sha256(b'unique').hexdigest()))
        data['manifest']['files'] = data['files']
        raw = json.dumps(data['manifest']).encode()
        (backup / 'approved-manifest.json').write_bytes(raw)
        data['approvedManifestSha256'] = hashlib.sha256(raw).hexdigest()
        (backup / 'journal.json').write_text(json.dumps(data))
        os.utime(backup / 'journal.json', (1500000000, 1500000000))
        cleanup.clean(self.root, 'backup', 2100000000, True)
        self.assertTrue(first.is_file() and other.is_file())

    def test_d4_daily_rotation_and_low_priority_staging_schedule(self):
        rotation = (OPS / 'd4follow.logrotate').read_text().split()
        for word in ('/opt/d4follow/logs/host_load.log', 'daily', 'compress', 'missingok', 'notifempty'):
            self.assertIn(word, rotation)
        self.assertEqual(rotation[rotation.index('rotate') + 1], '30')
        self.assertEqual(rotation[rotation.index('maxage') + 1], '30')
        self.assertNotIn('copytruncate', rotation)
        service = (OPS / 'fs-release-retention.service').read_text()
        for setting in ('Nice=19', 'IOSchedulingClass=idle', '--apply'):
            self.assertIn(setting, service)
        self.assertIn('03:47:00', (OPS / 'fs-release-retention.timer').read_text())

    def test_command_is_preview_by_default_and_excludes_pricing_peak(self):
        import release_retention as cleanup
        with self.assertRaisesRegex(RuntimeError, 'pricing'):
            cleanup.run(self.root, ['--apply'], minute=14)
        result = cleanup.run(self.root, [], minute=47)
        self.assertEqual([r['group'] for r in result], ['stage', 'monitor', 'backup', 'd4'])
        self.assertTrue(all(not r['apply'] for r in result))

    def test_marketing_retains_previous_program_for_seven_days_after_upgrade(self):
        releases = self.root / 'releases'
        for day in range(1, 6):
            version = releases / f'2026100{day}T000000-abcdabcd'
            version.mkdir(parents=True)
            for name in marketing.FILES:
                (version / name).write_bytes(b'v1' if day == 1 else b'v2')
        (self.root / 'current').symlink_to(version, target_is_directory=True)
        marketing.prune_releases(self.root)
        self.assertTrue((releases / '20261001T000000-abcdabcd').exists())

    def test_recent_batch_and_running_stage_are_excluded(self):
        import release_retention as cleanup
        backup = self.deployment(1)
        stage = self.root / 'opt/fs-release-stage/pr10'
        payload = stage / 'candidate/source/app.py'
        payload.parent.mkdir(parents=True)
        payload.write_bytes(b'published')
        manifest = stage / 'approved-manifest.json'
        manifest.write_bytes((backup.parents[2] / manifest.name).read_bytes())
        proc = self.root / 'proc/123'
        proc.mkdir(parents=True)
        (proc / 'cmdline').write_bytes(b'python\0' + str(stage / 'publish.py').encode() + b'\0')
        cleanup.clean(self.root, 'stage', 2100000000, True)
        self.assertTrue(payload.exists())
        (proc / 'cmdline').unlink()
        (proc / 'cwd').symlink_to(stage, target_is_directory=True)
        cleanup.clean(self.root, 'stage', 2100000000, True)
        self.assertTrue(payload.exists())

    def test_completed_d4_task_logs_compress_then_expire_but_uncertain_logs_stay(self):
        import gzip
        import release_retention as cleanup
        logs = self.root / 'opt/d4follow/logs'
        logs.mkdir(parents=True)
        closed = logs / 'task_123456abcdef.log'
        unknown = logs / 'task_123456abcdee.log'
        partial = logs / 'task_123456abcded.log'
        closed.write_bytes('[00:01:00] ✔ 任务完成，用时 1.0s\n'.encode())
        unknown.write_bytes(b'UNKNOWN\n' + closed.read_bytes())
        partial.write_bytes(b'running')
        stamp = closed.stat().st_mtime
        cleanup.clean(self.root, 'd4', stamp + 2 * 86400, True)
        archive = logs / (closed.name + '.gz')
        self.assertEqual(gzip.decompress(archive.read_bytes()), '[00:01:00] ✔ 任务完成，用时 1.0s\n'.encode())
        self.assertFalse(closed.exists())
        cleanup.clean(self.root, 'd4', stamp + 31 * 86400, True)
        self.assertFalse(archive.exists())
        self.assertTrue(unknown.exists() and partial.exists())

    def test_an_incomplete_newer_backup_cannot_displace_a_good_one(self):
        import release_retention as cleanup
        first, second, third = [self.deployment(i) for i in range(1, 4)]
        data = json.loads((third.parents[2] / 'journal.json').read_bytes())
        data['files'][0]['written'] = False
        (third.parents[2] / 'journal.json').write_text(json.dumps(data))
        cleanup.clean(self.root, 'backup', 2100000000, True)
        self.assertTrue(first.exists() and second.exists())
