import contextlib
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pricing_release as release


def cli(*args):
    with patch.object(sys, 'argv', ['pricing_release.py', *map(str, args)]), patch('builtins.print'):
        release.main()


class PricingRelease(unittest.TestCase):
    def test_only_reviewed_buildkit_config_image_transition_is_accepted(self):
        adapter = release.image_adapter()
        source = 'd7b0d4d671e7ce13c806dc219bc8584f31798d54'
        parent = 'sha256:cf4e5abb428ac4a15b64122e9e12b09e4e70cc5a51a2895cf55b08687f495229'
        old_field = 'sha256:351328b31f101affa0715ecc18f6904e24b0984970e85d76b77c14aede191b63'
        candidate_id = 'sha256:dd051c46b2a959826a5b349a292919ff5d89f88cef18fef1c9f9332687c33f17'
        last_parent = 'sha256:563b715f7d8c65fe45c64897a35575a967fda131883a227ea3306891981b44e8'
        added = 'sha256:c0b226282440e31bb8e60abf1af773a256120db47d2c3b78bf23ffbffdf2290d'
        base = dict(Id=parent, Config=dict(Image=old_field, User='', Labels={'retained': 'yes'}),
                    RootFS=dict(Layers=[last_parent]))
        candidate = deepcopy(base)
        candidate['Id'] = candidate_id
        candidate['Config']['Image'] = ''
        candidate['Config']['Labels'].update({'org.opencontainers.image.revision': source, 'fs.previous-image': parent})
        candidate['RootFS']['Layers'].append(added)

        def verify(old, new, revision=source):
            with patch.object(adapter, 'image_inspect', side_effect={parent: old, candidate_id: new}.__getitem__):
                adapter.verify_image(candidate_id, revision)

        verify(base, candidate)
        cases = [
            ('old', 'Id', 'wrong-parent'), ('new', 'Id', 'wrong-candidate'),
            ('old', 'Config.Image', ''), ('new', 'Config.Image', old_field),
            ('new', 'Config.Image', 'sha256:1e71dfa9e9e4b86d301dbc77658490509241378ba165a4f22f82dedd464c3a10'),
            ('new', 'Config.User', 'other'), ('new', 'Config.Labels', {}),
            ('new', 'RootFS.Layers', [added]), ('new', 'RootFS.Layers', [last_parent, added, added]),
        ]
        for side, field, value in cases:
            with self.subTest(side=side, field=field, value=value):
                old, new = deepcopy(base), deepcopy(candidate)
                obj = old if side == 'old' else new
                keys = field.split('.')
                for key in keys[:-1]:
                    obj = obj[key]
                obj[keys[-1]] = value
                with self.assertRaises(ValueError):
                    verify(old, new)
        del candidate['Config']['Image']
        with self.assertRaises(ValueError):
            verify(base, candidate)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.stage = self.root / 'stage'
        self.stage.mkdir()
        self.range = release.range_adapter()
        # Load the same frozen publisher bytes on Windows and on Linux.
        self.range.PUBLISHER = self.root / 'publisher'
        self.range.PUBLISHER.mkdir()
        for name in self.range.PINS:
            (self.range.PUBLISHER / name).write_bytes(release.source_bytes(release.FROZEN / name))
        (self.stage / 'targets.json').write_text(json.dumps(self.range.TARGETS))
        self.base = self.range.load(self.stage)

    def test_approved_targets_and_runtime(self):
        manifest = release.manifest()
        self.assertEqual(tuple(self.range.UNITS), ('fs-business-range.service',))
        self.assertEqual(self.range.ROLLBACK_BASELINES, {r['target']: r['beforeSha256'] for r in manifest['files']})
        self.assertEqual(len(self.range.TARGETS), 2)
        self.assertEqual(len(manifest['unchangedRequired']), 4)
        self.assertFalse(manifest['businessWrites'])
        self.assertFalse(manifest['timersChanged'])
        (self.stage / 'targets.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'targets'):
            self.range.load(self.stage)
        with patch.object(self.range, 'observations', return_value={'blocks_release': True}):
            # Create the exact existing Hermes SQLite schema used by original quiescence.
            import sqlite3
            dbfile = self.root / 'var/lib/fs-hermes-fc/fs/tasks.sqlite3'
            dbfile.parent.mkdir(parents=True)
            with contextlib.closing(sqlite3.connect(str(dbfile))) as db:
                db.execute('create table requests(state text)')
                db.execute('create table tasks(state text)')
            with self.assertRaisesRegex(ValueError, 'shared_model_or_task_active'):
                self.base.hermes_quiescent(self.root)
        with self.assertRaisesRegex(ValueError, 'fence'):
            self.base.restart_for(manifest)

    def test_publisher_validates_payload_and_journal_then_restores_two_files(self):
        manifest = release.manifest()
        backup = self.root / 'backup'
        backup.mkdir()
        old = b'previous reader'
        self.range.ROLLBACK_BASELINES = dict(self.range.ROLLBACK_BASELINES)
        for i, row in enumerate(manifest['files']):
            candidate = b'fixture-' + str(i).encode()
            row['sha256'] = release.digest(candidate)
            if row['beforeSha256'] is not None:
                row['beforeSha256'] = release.digest(old)
                saved = backup / 'files' / row['candidate']
                saved.parent.mkdir(parents=True)
                saved.write_bytes(old)
            self.range.ROLLBACK_BASELINES[row['target']] = row['beforeSha256']
            staged = self.stage / 'candidate' / row['candidate']
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(candidate)
            live = self.root / row['target'].lstrip('/')
            live.parent.mkdir(parents=True, exist_ok=True)
            live.write_bytes(candidate)
        self.base.validate(manifest, self.stage)
        raw = release.encode(manifest)
        (backup / 'approved-manifest.json').write_bytes(raw)
        journal = dict(manifest=manifest, approvedManifestSha256=release.digest(raw),
                       files=[dict(r, intent=True, written=True, beforeMode=0o644) for r in manifest['files']])
        reader, new = [self.root / r['target'].lstrip('/') for r in manifest['files']]
        new.write_bytes(b'drift')
        with self.assertRaisesRegex(ValueError, 'drift'):
            self.base.rollback_journal(backup, journal, self.root)
        self.assertEqual(reader.read_bytes(), b'fixture-0')
        new.write_bytes(b'fixture-1')
        sync = patch.object(self.base, 'directory_sync') if os.name == 'nt' else contextlib.nullcontext()
        with sync:
            self.base.rollback_journal(backup, journal, self.root)
        self.assertEqual(reader.read_bytes(), old)
        self.assertFalse(new.exists())
        self.assertEqual(journal['status'], 'rolled-back')

    def test_drift_and_unit_baseline(self):
        with self.assertRaisesRegex(ValueError, 'range_api.py'):
            release.checked('range_api.py', b'drift', release.BEFORE)
        with self.assertRaisesRegex(ValueError, 'unit'):
            release.unit_template(b'wrong unit')
        with self.assertRaisesRegex(ValueError, 'absent'):
            release.insert_patch(b'absent', b'one\ntwo\nthree\n', b'one\nadded\ntwo\nthree\n')

    def test_range_replay_after_later_apply_does_not_change_files_journals_or_process(self):
        manifest = release.manifest()
        app = self.base
        for row in manifest['files']:
            staged = self.stage / 'candidate' / row['candidate']
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(b'new-' + staged.name.encode())
            row['sha256'] = release.digest(staged.read_bytes())
            live = self.root / row['target'].lstrip('/')
            live.parent.mkdir(parents=True, exist_ok=True)
            if row['beforeSha256']:
                live.write_bytes(b'old')
                row['beforeSha256'] = release.digest(b'old')
        self.range.ROLLBACK_BASELINES = {r['target']: r['beforeSha256'] for r in manifest['files']}
        raw = release.encode(manifest)
        (self.stage / 'manifest.json').write_bytes(raw)
        approval = release.digest(raw)
        def load(_):
            # Each CLI invocation loads a fresh publisher. Keep the real apply and rollback
            # and redirect only their host root and process boundaries to the fixture.
            other = self.range.load(self.stage)
            for attr in ('guards', 'retirement', 'locks', 'restart_for', 'directory_sync'):
                setattr(other, attr, getattr(app, attr))
            apply, rollback = other.apply, other.rollback
            other.apply = lambda *args: apply(*args, root=self.root)
            other.rollback = lambda backup, sha: rollback(self.root / backup.as_posix().lstrip('/'), sha, self.root)
            return other
        from types import SimpleNamespace
        a, b = 'nav-20261209T100001Z', 'nav-20261209T100002Z'
        with contextlib.ExitStack() as stack:
            for mock in (patch.object(app, 'guards'), patch.object(app, 'retirement'),
                         patch.object(app, 'locks', return_value=contextlib.nullcontext()),
                         patch.object(release, 'range_adapter', return_value=SimpleNamespace(load=load)),
                         patch.object(release, 'manifest', return_value=manifest)):
                stack.enter_context(mock)
            restart = stack.enter_context(patch.object(app, 'restart_for'))
            if os.name == 'nt':
                stack.enter_context(patch.object(app, 'directory_sync'))
            for action, rid in [('range-apply', a), ('range-rollback', a), ('range-apply', b)]:
                cli(action, self.stage, approval, rid)
            backups = self.root / 'var/backups/fs-navigation-20261006'
            before = [(backups / rid / 'journal.json').read_bytes() for rid in (a, b)]
            cli('range-rollback', self.stage, approval, a)
            self.assertEqual(restart.call_count, 3)
            self.assertEqual(before, [(backups / rid / 'journal.json').read_bytes() for rid in (a, b)])
            for row in manifest['files']:
                self.assertEqual(release.digest((self.root / row['target'].lstrip('/')).read_bytes()), row['sha256'])

    def test_connector_loads_existing_updater_and_rolls_back_only_its_unit(self):
        image = 'sha256:' + 'a' * 64
        template = release.source_bytes(release.CONNECTOR / 'fs-data-connector.service.in')
        before = template.replace(b'@IMAGE_ID@', release.BASE_IMAGE.encode())
        (self.stage / 'publisher').mkdir()
        for name in release.image_adapter().PUBLISHER_FILES:
            (self.stage / 'publisher' / name).write_bytes(release.source_bytes(release.CONNECTOR / name))
        (self.stage / 'binding-commit').write_text('b' * 40)
        (self.stage / 'built-image').write_text(image)
        unit = self.root / 'live-unit'
        with patch.object(release, 'UNIT_SHA', release.digest(before)):
            adapter, updater = release.connector(self.stage)
            self.assertEqual(updater.OLD_IMAGE, release.BASE_IMAGE)
            self.assertEqual(updater.REVISION, release.SOURCE)
            self.assertEqual(updater.BACKUP.name, 'coins-pricing-' + release.SOURCE[:12])
            after = updater.image_unit(before, image)
            self.assertEqual(after.replace(image.encode(), release.BASE_IMAGE.encode()), before)
            updater.BACKUP = self.root / 'backup'
            updater.BACKUP.mkdir()
            (updater.BACKUP / 'unit.before').write_bytes(before)
            receipt = dict(unit_before_sha256=release.digest(before), unit_after_sha256=release.digest(after),
                           image_before=release.BASE_IMAGE, image_after=image, source_commit=updater.REVISION,
                           merged_commit=updater.MERGED_COMMIT, status='failed_reconcile_same_update')
            (updater.BACKUP / 'receipt.json').write_bytes(release.encode(receipt))
            calls = []
            running = [release.BASE_IMAGE]
            fail_reload = [False]
            def run(command):
                calls.append(command)
                if command[:2] == ['docker', 'ps']:
                    return 'connector-id'
                if command[:3] == ['docker', 'image', 'inspect']:
                    return json.dumps([{'Id': image, 'Config': {'Labels': {
                        'org.opencontainers.image.revision': release.SOURCE, 'fs.previous-image': release.BASE_IMAGE}}}])
                if command[:2] == ['docker', 'inspect']:
                    return json.dumps([{'Image': running[0], 'State': {'Running': True}}])
                if command == ['systemctl', 'daemon-reload'] and fail_reload[0]:
                    raise RuntimeError('simulated daemon-reload failure')
                if command[:2] == ['systemctl', 'restart']:
                    running[0] = release.BASE_IMAGE if unit.read_bytes() == before else image
                return ''
            with contextlib.ExitStack() as stack:
                for mocked in (
                    patch.object(release, 'connector', return_value=(adapter, updater)),
                    patch.object(adapter, 'verify_image'), patch.object(release, 'image_payload'),
                    patch.object(updater.base, 'UNIT', unit),
                    patch.object(updater.base, 'locks', return_value=contextlib.nullcontext()),
                    patch.object(updater.base, 'run', side_effect=run),
                    patch.object(updater, 'verify_public', return_value={}), patch('builtins.print'),
                ):
                    stack.enter_context(mocked)
                if os.name == 'nt':
                    stack.enter_context(patch.object(updater.base, 'atomic', side_effect=lambda p, raw, mode: p.write_bytes(raw)))
                unit.write_bytes(after + b'drift')
                with self.assertRaisesRegex(ValueError, 'drift'):
                    cli('image-rollback', self.stage)
                self.assertEqual(calls, [])
                updater.BACKUP = self.root / 'failed-apply-backup'
                unit.write_bytes(before)
                fail_reload[0] = True
                with self.assertRaisesRegex(RuntimeError, 'daemon-reload'):
                    cli('image-apply', self.stage)
                self.assertEqual(unit.read_bytes(), after)
                self.assertEqual(running[0], release.BASE_IMAGE)
                self.assertEqual(json.loads((updater.BACKUP / 'receipt.json').read_bytes())['status'],
                                 'failed_reconcile_same_update')
                fail_reload[0] = False
                cli('image-rollback', self.stage)
                self.assertEqual(unit.read_bytes(), before)
                self.assertEqual([cmd for cmd in calls if 'restart' in cmd],
                                 [['systemctl', 'restart', 'fs-data-connector.service']])
                self.assertEqual(json.loads((updater.BACKUP / 'receipt.json').read_bytes())['status'],
                                 'rolled_back_oauth_preserved')
                (updater.BACKUP / 'receipt.json').write_bytes(release.encode(receipt))
                unit.write_bytes(after)
                running[0] = 'sha256:' + 'c' * 64
                with self.assertRaisesRegex(ValueError, 'drift'):
                    cli('image-rollback', self.stage)
                self.assertEqual(unit.read_bytes(), after)
                running[0] = image
                fail_reload[0] = True
                with self.assertRaisesRegex(RuntimeError, 'daemon-reload'):
                    cli('image-rollback', self.stage)
                self.assertEqual(unit.read_bytes(), before)
                self.assertEqual(running[0], image)
                fail_reload[0] = False
                cli('image-rollback', self.stage)
                self.assertEqual(running[0], release.BASE_IMAGE)
                old_calls = list(calls)
                cli('image-rollback', self.stage)
                self.assertFalse(any(cmd[0] == 'systemctl' for cmd in calls[len(old_calls):]))


if __name__ == '__main__':
    unittest.main()
