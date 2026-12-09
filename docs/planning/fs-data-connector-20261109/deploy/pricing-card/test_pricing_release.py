import contextlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pricing_release as release


class PricingRelease(unittest.TestCase):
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
                           image_before=release.BASE_IMAGE, image_after=image)
            (updater.BACKUP / 'receipt.json').write_bytes(release.encode(receipt))
            calls = []
            def run(command):
                calls.append(command)
                if command[:2] == ['docker', 'ps']:
                    return 'connector-id'
                if command[:2] == ['docker', 'inspect']:
                    return json.dumps([{'Image': image}])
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
                    release.image_action('image-rollback', self.stage)
                self.assertEqual(calls, [])
                unit.write_bytes(after)
                release.image_action('image-rollback', self.stage)
                self.assertEqual(unit.read_bytes(), before)
                self.assertEqual([cmd for cmd in calls if 'restart' in cmd],
                                 [['systemctl', 'restart', 'fs-data-connector.service']])
                self.assertEqual(json.loads((updater.BACKUP / 'receipt.json').read_bytes())['status'],
                                 'rolled_back_oauth_preserved')


if __name__ == '__main__':
    unittest.main()
