from __future__ import annotations

import hashlib
import io
import json
import tempfile
import time
import unittest
import urllib.error
from dataclasses import replace
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from player_web.card_images import decode_image
from player_web.main import App
from player_web.futgg_cards import fetch_card_image
from player_web.media_client import ImageUploadNotStarted, upload_image, edit_model_icon
from player_web.model_image_service import (create_batch, stage_image, prepare_image_plan,
                                            verify_image_plan, execute_image_plan, image_resume_items)
from player_web.model_service import refresh_models
from player_web.repository import Repository, StateError
from tests_cloud.test_feature_parity import Backend, configuration
from 球员维护工具.admin_client import AdminContractError, AdminHttpError


def png():
    buffer = io.BytesIO()
    Image.new('RGBA', (24, 32), (30, 60, 90, 200)).save(buffer, format='PNG')
    return buffer.getvalue()


class ModelImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.settings = replace(configuration(self.root), player_db_base_url='https://isolated.invalid',
                                manual_model_images_enabled=True, image_output_format='webp')
        self.repo = Repository(self.root / 'db/control.sqlite3')
        self.repo.initialize()
        self.backend = Backend(3)
        for row in self.backend.rows.values():
            row['icon'] = 0
        self.backend.rows[300001]['icon'] = 99
        self.content = png()
        self.snapshot = refresh_models(self.settings, self.repo, self.backend, 'operator')['snapshot_id']

    def tearDown(self):
        self.temp.cleanup()

    def file(self, name='400000.png'):
        return {'name': name, 'size': len(self.content), 'sha256': hashlib.sha256(self.content).hexdigest()}

    def batch(self, names=('400000.png',), overwrite=False):
        return create_batch(self.settings, self.repo, self.backend, 'operator', self.snapshot,
                            [self.file(name) for name in names], overwrite)

    def plan(self, names=('400000.png',), overwrite=False):
        batch = self.batch(names, overwrite)
        for item in batch['items']:
            if item['status'] == 'matched':
                stage_image(self.settings, 'operator', batch['batch_id'], item['name'], self.content)
        return prepare_image_plan(self.settings, self.repo, self.backend, 'operator', batch['batch_id'])

    def execution(self, plan):
        return self.repo.confirm(plan['plan_id'], 'operator', plan['plan_digest'], write_enabled=True)[0]

    def bind(self, client, model_id, attachment_id):
        self.backend.writes.append({'id': model_id, 'icon': attachment_id})
        self.backend.rows[model_id]['icon'] = attachment_id

    def test_match_skip_existing_and_unmatched_not_in_execution(self):
        batch = self.batch(('400000.png', '400001.png', '999999.png', '../400002.png', 'Player.png'))
        self.assertEqual([x['status'] for x in batch['items']],
                         ['matched', 'existing_image_skipped', 'unmatched', 'invalid_filename', 'invalid_filename'])
        self.assertEqual(self.backend.writes, [])
        self.assertEqual(self.plan()['scope_ids'], ['400000'])

    def test_explicit_overwrite_freezes_old_icon(self):
        plan = self.plan(('400001.png',), overwrite=True)
        self.assertEqual(plan['items'][0]['before'], {'icon': 99})
        self.assertTrue(plan['overwrite'])

    def test_folder_png_plan_stages_transparent_webp_with_the_final_digest(self):
        plan = self.plan()
        item = plan['items'][0]
        artifact = Path(item['artifact_path'])
        self.assertEqual(artifact.name, '400000.webp')
        self.assertEqual(item['sha256'], hashlib.sha256(artifact.read_bytes()).hexdigest())
        self.assertLessEqual(artifact.stat().st_size, 60_000)
        with Image.open(artifact) as image:
            self.assertEqual(image.format, 'WEBP')
            self.assertEqual(image.size, (24, 32))
            self.assertEqual(image.convert('RGBA').getpixel((12, 16))[3], 200)
        self.assertEqual(self.backend.writes, [])

    def test_folder_webp_is_accepted_when_admin_output_uses_compact_png(self):
        output = io.BytesIO()
        with Image.open(io.BytesIO(self.content)) as image:
            image.save(output, 'WEBP', lossless=True)
        self.content = output.getvalue()
        self.settings = replace(self.settings, image_output_format='png')
        plan = self.plan(('400000.webp',))
        item = plan['items'][0]
        artifact = Path(item['artifact_path'])
        self.assertEqual(artifact.name, '400000.png')
        self.assertEqual(item['sha256'], hashlib.sha256(artifact.read_bytes()).hexdigest())
        self.assertLessEqual(artifact.stat().st_size, 60_000)
        with Image.open(artifact) as image:
            self.assertEqual(image.format, 'PNG')
            self.assertEqual(image.convert('RGBA').getpixel((12, 16))[3], 200)

    def test_auto_plan_only_fetches_a_unique_ea_card_for_eligible_selected_models(self):
        from player_web.model_image_service import create_auto_batch, stage_auto_image

        source = SimpleNamespace(list_players=lambda **kwargs: SimpleNamespace(total=4, items=[
            {'futbin_id': 400000, 'resource_id': 117649843, 'playerid': 209331},
            {'futbin_id': 400001, 'resource_id': 231747, 'playerid': 231747},
            {'futbin_id': 400002, 'resource_id': 83899823, 'playerid': 13743},
            {'futbin_id': 400002, 'resource_id': 83899824, 'playerid': 13743},
        ]))
        fetch = unittest.mock.Mock(return_value=(self.content, ('FUTGG_DIRECT_OK',)))
        with patch('player_web.model_image_service.player_client', return_value=source), \
             patch('player_web.model_image_service.fetch_card_image', fetch):
            batch = create_auto_batch(self.settings, self.repo, self.backend, 'operator', self.snapshot,
                                      [300000, 300001, 300002])
            rows = [stage_auto_image(self.settings, self.backend, 'operator', batch['batch_id'], model)
                    for model in (300000, 300001, 300002)]
        self.assertEqual([row['status'] for row in rows], ['matched', 'existing_image_skipped', 'ambiguous_card'])
        fetch.assert_called_once_with('209331', '117649843')
        plan = prepare_image_plan(self.settings, self.repo, self.backend, 'operator', batch['batch_id'])
        self.assertEqual(plan['scope_ids'], ['400000'])
        self.assertEqual(plan['items'][0]['resource_id'], '117649843')
        self.assertEqual(self.backend.writes, [])

    def test_blocked_direct_fetch_stages_relay_png_and_records_both_outcomes(self):
        from player_web.model_image_service import create_auto_batch, preview_image, stage_auto_image

        self.settings = replace(self.settings, image_output_format='png')
        source = SimpleNamespace(list_players=lambda **kwargs: SimpleNamespace(total=1, items=[
            {'futbin_id': 400000, 'resource_id': 117649843, 'playerid': 209331},
        ]))
        page = 'https://www.fut.gg/players/209331/27-117649843/'
        asset = '2027/futgg-player-item-card/27-117649843.' + 'a' * 64 + '.webp'
        blocked = urllib.error.HTTPError(page, 403, 'blocked', {'cf-mitigated': 'challenge'}, io.BytesIO())
        response = FutggCardsTests.response
        opening = unittest.mock.Mock(side_effect=[blocked, response(asset.encode(), 'text/plain'),
                                                   response(self.content, 'image/png')])
        with patch('player_web.model_image_service.player_client', return_value=source), \
             patch('player_web.futgg_cards.urllib.request.build_opener', return_value=SimpleNamespace(open=opening)), \
             patch('player_web.futgg_cards._pauses', {}), \
             patch('player_web.futgg_cards.time.sleep'):
            batch = create_auto_batch(self.settings, self.repo, self.backend, 'operator', self.snapshot, [300000])
            row = stage_auto_image(self.settings, self.backend, 'operator', batch['batch_id'], 300000)
        self.assertEqual(row['status'], 'matched', row)
        plan = prepare_image_plan(self.settings, self.repo, self.backend, 'operator', batch['batch_id'])
        self.assertEqual(plan['items'][0]['fetch_events'], ['FUTGG_DIRECT_BLOCKED', 'FUTGG_RELAY_OK'])
        content, mime = preview_image(self.settings, 'operator', batch['batch_id'], 300000)
        self.assertEqual(mime, 'image/png')
        self.assertLessEqual(len(content), 60_000)
        with Image.open(io.BytesIO(content)) as image:
            self.assertEqual(image.convert('RGBA').getextrema()[3], (200, 200))
        self.assertEqual(self.backend.writes, [])


    @staticmethod
    def card():
        return {"FUTBIN ID": "400000", "playerid": "123", "resource_id": "456", "name": "Example",
                "Rating": 90, "Position": "CM++", "AlternativePositions": "CM, CDM, RM", "Version": "Cup",
                "PAC": 81, "SHO": 83, "PAS": 88, "DRI": 90, "DEF": 70, "PHY": 78}

    def test_dynamic_composition_continues_with_original_even_when_route_paused(self):
        from player_web.dynamic_update_service import _fetch_and_upload_image
        from player_web.futgg_cards import CardFetchError
        item = dict(source_row=self.card(), futbin_id="400000", image_refresh_planned=True,
                    title_after="Example/90/CM++/Cup/Signature")
        live = {"icon": 19, "_format": {"icon_format": "https://b2c-static.p2pah.cn/images/a.png"}}
        original = Image.new("RGBA", (538, 662), "navy")
        with patch("player_web.dynamic_update_service.fetch_dynamic_card_image",
                   side_effect=CardFetchError("FUTGG_PROXY_UNAVAILABLE", ("proxy",))) as fetch, \
             patch("player_web.card_composition._download", return_value=original), \
             patch("player_web.dynamic_update_service.upload_image", return_value={"attachment_id": 42}) as upload:
            for paused in ("", "FUTGG_PROXY_UNAVAILABLE"):
                result = _fetch_and_upload_image(self.settings, self.backend, "run", item, live, paused)
                self.assertEqual(result["attachment_id"], 42)
                self.assertEqual(result["fetch_events"][-1], "CARD_COMPOSED_ADMIN")
                self.assertEqual(result["fetch_failure"], "FUTGG_PROXY_UNAVAILABLE")
                self.assertLessEqual(result["size"], 100000)
        fetch.assert_called_once_with("123", "456")
        self.assertEqual(upload.call_count, 2)

    def test_selected_missing_icon_previews_composed_card_without_writes(self):
        from player_web.model_image_service import create_auto_batch, stage_auto_image
        card = {**self.card(), "futbin_id": 400000, "image": "https://cdn3.futbin.com/content/fifa27/img/players/p456.png"}
        db = SimpleNamespace(list_players=lambda **kw: SimpleNamespace(items=[card], total=1),
                             get_card=lambda fid: card)
        with patch("player_web.model_image_service.player_client", return_value=db), \
             patch("player_web.card_composition.player_client", return_value=db), \
             patch("player_web.model_image_service.fetch_card_image", return_value=(b"invalid", ())), \
             patch("player_web.card_composition._download", return_value=Image.new("RGBA", (300, 350), "blue")):
            batch = create_auto_batch(self.settings, self.repo, self.backend, "operator", self.snapshot, [300000])
            row = stage_auto_image(self.settings, self.backend, "operator", batch["batch_id"], 300000)
            self.assertEqual(row["status"], "matched", row)
            self.assertEqual(row["fetch_events"][-1], "CARD_COMPOSED_SOURCE")
            self.assertTrue(prepare_image_plan(self.settings, self.repo, self.backend, "operator", batch["batch_id"]))
        self.assertFalse(self.backend.writes)

    def new_item(self):
        plan = self.repo.save_plan("operator", {"scope_ids": ["400000"], "kind": "new_cards"})
        item = {"futbin_id": "400000", "payload": {"icon": 0, "title": "Example/90/CM++/Cup",
                "_format": {"icon_format": ""}}, "source_sha256": "abc", "auto_image": self.card()}
        return self.execution(plan), item

    def test_new_card_composes_and_reuses_upload_without_mutating_plan(self):
        from player_web.direct_model_import import _with_card
        execution, item = self.new_item()
        art = {**item["auto_image"], "futbin_id": 400000,
               "image": "https://cdn3.futbin.com/content/fifa27/img/players/p456.png"}
        with patch("player_web.direct_model_import.fetch_dynamic_card_image",
                   side_effect=StateError("FUTGG_CARD_NOT_FOUND")) as fetch, \
             patch("player_web.card_composition._source_card", return_value=art), \
             patch("player_web.card_composition._download", return_value=Image.new("RGBA", (300, 350), "blue")), \
             patch("player_web.direct_model_import.upload_image", return_value={"attachment_id": 12345}) as upload:
            for _ in range(2):
                result = _with_card(self.settings, self.repo, self.backend, execution, item, None)
                self.assertEqual(result["payload"]["icon"], 12345)
                self.assertEqual(item["payload"]["icon"], 0)
        fetch.assert_called_once_with("123", "456")
        upload.assert_called_once()
        self.assertFalse(upload.call_args.args[1].exists())
        event = self.repo.get_execution(execution, "operator")["events"][-1]
        self.assertEqual(event["detail"]["fetch_events"][-1], "CARD_COMPOSED_SOURCE")

    def test_new_card_mismatched_art_is_skipped_not_bound(self):
        from player_web.direct_model_import import _with_card
        execution, item = self.new_item()
        with patch("player_web.direct_model_import.fetch_dynamic_card_image", side_effect=StateError("FUTGG_HTTP_ERROR")), \
             patch("player_web.card_composition.player_client") as db, \
             patch("player_web.direct_model_import.upload_image") as upload:
            db.return_value.get_card.return_value = {"futbin_id": 400000, "resource_id": 457, "playerid": 123}
            self.assertIs(_with_card(self.settings, self.repo, self.backend, execution, item, None), item)
            upload.assert_not_called()
        event = self.repo.get_execution(execution, "operator")["events"][-1]
        self.assertEqual(event["status"], "skipped")
        self.assertIn("CARD_ART_MISMATCH", event["detail"]["fetch_events"])

    def test_new_card_uploaded_unknown_does_not_replay_or_compose(self):
        from player_web.direct_model_import import _with_card
        from player_web.media_client import ImageUploadError
        execution, item = self.new_item()
        with patch("player_web.direct_model_import.fetch_dynamic_card_image", return_value=(png(), ())) as fetch, \
             patch("player_web.card_composition._compose") as compose, \
             patch("player_web.direct_model_import.upload_image", side_effect=ImageUploadError("IMAGE_UPLOAD_UNKNOWN")) as upload:
            for _ in range(2):
                with self.assertRaisesRegex(StateError, "IMAGE_UPLOAD_UNKNOWN"):
                    _with_card(self.settings, self.repo, self.backend, execution, item, None)
        compose.assert_not_called()
        fetch.assert_called_once()
        upload.assert_called_once()

    def test_duplicate_basename_and_case_duplicate_rejected(self):
        for names in [('400000.png', '400000.png'), ('400000.png', '400000.PNG'), ('400000.png', '400000.webp')]:
            with self.assertRaisesRegex(StateError, 'IMAGE_DUPLICATE_FILENAME'):
                self.batch(names)

    def test_duplicate_futbin_models_never_bound(self):
        self.backend.rows[300002]['futbin_id'] = '400000'
        self.snapshot = refresh_models(self.settings, self.repo, self.backend, 'operator')['snapshot_id']
        self.assertEqual(self.batch()['items'][0]['status'], 'ambiguous_model')

    def test_foreign_owner_and_expired_batch_cannot_stage(self):
        batch = self.batch()
        with self.assertRaisesRegex(StateError, 'IMAGE_BATCH_EXPIRED'):
            stage_image(self.settings, 'someone', batch['batch_id'], '400000.png', self.content)
        path = self.root / 'image_batches' / batch['batch_id'] / 'manifest.json'
        batch['expires_at'] = '2000-01-01T00:00:00+00:00'
        path.write_text(json.dumps(batch))
        with self.assertRaisesRegex(StateError, 'IMAGE_BATCH_EXPIRED'):
            stage_image(self.settings, 'operator', batch['batch_id'], '400000.png', self.content)

    def test_content_hash_png_format_and_staging_idempotency(self):
        batch = self.batch()
        args = (self.settings, 'operator', batch['batch_id'], '400000.png')
        with self.assertRaisesRegex(StateError, 'IMAGE_FILE_CHANGED'):
            stage_image(*args, self.content + b'x')
        self.assertEqual(stage_image(*args, self.content), stage_image(*args, self.content))
        for content in (b'not png', self.content[:30], self.content + b'x' * 2097152):
            with self.assertRaisesRegex(StateError, 'INVALID_IMAGE'):
                decode_image(content, 'png')

    def test_artifact_tamper_and_live_model_change_block_before_upload(self):
        plan = self.plan()
        self.backend.rows[300000]['icon'] = 111
        with self.assertRaisesRegex(StateError, 'IMAGE_MODEL_CHANGED'):
            verify_image_plan(self.settings, self.backend, plan)
        self.backend.rows[300000]['icon'] = 0
        self.backend.rows[300000]['cid'] = 5
        with self.assertRaisesRegex(StateError, 'IMAGE_MODEL_IDENTITY_CHANGED'):
            verify_image_plan(self.settings, self.backend, plan)
        self.backend.rows[300000]['cid'] = 9627
        Path(plan['items'][0]['artifact_path']).write_bytes(png() + b'x')
        with self.assertRaisesRegex(StateError, 'IMAGE_FILE_CHANGED'):
            verify_image_plan(self.settings, self.backend, plan)

    def test_success_changes_only_icons_and_reads_each_model_back(self):
        plan = self.plan(('400000.png', '400002.png'))
        job = self.execution(plan)
        old = {key: dict(row) for key, row in self.backend.rows.items()}
        with patch('player_web.model_image_service.upload_image', return_value={'attachment_id': 777, 'url': ''}) as upload, \
             patch('player_web.model_image_service.edit_model_icon', side_effect=self.bind):
            execute_image_plan(self.settings, self.repo, self.backend, job, plan)
        self.assertEqual(upload.call_count, 2)
        result = self.repo.get_execution(job, 'operator')
        self.assertEqual(result['status'], 'completed_readback')
        self.assertEqual([item['status'] for item in result['items']], ['verified', 'verified'])
        for key, row in self.backend.rows.items():
            self.assertEqual({k:v for k,v in row.items() if k != 'icon'}, {k:v for k,v in old[key].items() if k != 'icon'})
        with self.repo.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM active_scope').fetchone()[0], 0)

    def test_transient_model_reads_after_upload_do_not_repeat_writes(self):
        plan = self.plan()
        job = self.execution(plan)
        get_model = self.backend.get_model
        failures = iter((AdminHttpError('timed out'), AdminHttpError('HTTP 503', status=503)))

        def read_model(model_id):
            if upload.called:
                failure = next(failures, None)
                if failure is not None:
                    raise failure
            return get_model(model_id)

        with patch('player_web.model_image_service.upload_image', return_value={'attachment_id': 777, 'url': ''}) as upload, \
             patch('player_web.model_image_service.edit_model_icon', side_effect=self.bind) as edit, \
             patch.object(self.backend, 'get_model', side_effect=read_model):
            execute_image_plan(self.settings, self.repo, self.backend, job, plan)
        upload.assert_called_once()
        edit.assert_called_once_with(self.backend, 300000, 777)
        result = self.repo.get_execution(job, 'operator')
        self.assertEqual(result['status'], 'completed_readback')
        self.assertEqual(result['items'][0]['after']['icon'], 777)

    def test_lost_upload_response_stops_batch_and_keeps_scope_no_retry(self):
        plan = self.plan(('400000.png', '400002.png'))
        job = self.execution(plan)
        with patch('player_web.model_image_service.upload_image', side_effect=AdminContractError('IMAGE_UPLOAD_UNKNOWN')) as upload, \
             patch('player_web.model_image_service.edit_model_icon') as edit:
            with self.assertRaises(AdminContractError):
                execute_image_plan(self.settings, self.repo, self.backend, job, plan)
            upload.assert_called_once()
            edit.assert_not_called()
        result = self.repo.get_execution(job, 'operator')
        self.assertEqual(result['status'], 'needs_reconcile')
        self.assertEqual([item['status'] for item in result['items']], ['unknown', 'planned'])
        with self.assertRaisesRegex(StateError, 'IMAGE_JOB_NOT_RESUMABLE'):
            image_resume_items(result, self.repo.get_plan(plan['plan_id'], 'operator'))
        with self.repo.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM active_scope').fetchone()[0], 2)

    def test_pre_dispatch_failure_releases_scope_without_claiming_upload(self):
        plan = self.plan(('400000.png', '400002.png'))
        job = self.execution(plan)
        with patch('player_web.model_image_service.upload_image', side_effect=ImageUploadNotStarted('IMAGE_UPLOAD_PRECHECK_FAILED')), \
             patch('player_web.model_image_service.edit_model_icon') as edit:
            with self.assertRaises(ImageUploadNotStarted):
                execute_image_plan(self.settings, self.repo, self.backend, job, plan)
            edit.assert_not_called()
        result = self.repo.get_execution(job, 'operator')
        self.assertEqual((result['status'], result['step']), ('failed', 'image_not_started'))
        self.assertEqual([item['status'] for item in result['items']], ['not_started', 'planned'])
        with self.repo.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM active_scope').fetchone()[0], 0)

    def test_readback_failure_preserves_attachment_id_and_does_not_repeat(self):
        plan = self.plan()
        job = self.execution(plan)
        with patch('player_web.model_image_service.upload_image', return_value={'attachment_id': 777, 'url': ''}) as upload, \
             patch('player_web.model_image_service.edit_model_icon') as edit:
            with self.assertRaisesRegex(StateError, 'IMAGE_READBACK_INCOMPLETE'):
                execute_image_plan(self.settings, self.repo, self.backend, job, plan)
            upload.assert_called_once()
            edit.assert_called_once()
        result = self.repo.get_execution(job, 'operator')
        self.assertEqual(result['items'][0]['after']['attachment_id'], 777)
        self.assertEqual(result['status'], 'needs_reconcile')

        self.backend.rows[300000]['icon'] = 777
        self.repo.set_execution(job, 'queued', 'image_resume_queued')
        frozen = self.repo.get_plan(plan['plan_id'], 'operator')
        with patch('player_web.model_image_service.upload_image') as upload, \
             patch('player_web.model_image_service.edit_model_icon') as edit:
            execute_image_plan(self.settings, self.repo, self.backend, job, frozen, resume=True)
            upload.assert_not_called()
            edit.assert_not_called()
        self.assertEqual(self.repo.get_execution(job, 'operator')['status'], 'completed_readback')

    def test_resume_recognizes_attachment_already_bound_without_edit_intent(self):
        plan = self.plan()
        job = self.execution(plan)
        get_model = self.backend.get_model

        def read_model(model_id):
            if upload.called:
                raise AdminHttpError('timed out')
            return get_model(model_id)

        with patch('player_web.model_image_service.upload_image', return_value={'attachment_id': 777, 'url': ''}) as upload, \
             patch('player_web.model_image_service.edit_model_icon') as edit, \
             patch.object(self.backend, 'get_model', side_effect=read_model):
            with self.assertRaises(AdminHttpError):
                execute_image_plan(self.settings, self.repo, self.backend, job, plan)
            edit.assert_not_called()

        self.backend.rows[300000]['icon'] = 321
        self.repo.set_execution(job, 'queued', 'image_resume_queued')
        frozen = self.repo.get_plan(plan['plan_id'], 'operator')
        with patch('player_web.model_image_service.upload_image') as upload, \
             patch('player_web.model_image_service.edit_model_icon') as edit:
            with self.assertRaisesRegex(StateError, 'IMAGE_MODEL_CHANGED'):
                execute_image_plan(self.settings, self.repo, self.backend, job, frozen, resume=True)
            upload.assert_not_called()
            edit.assert_not_called()
        stopped = self.repo.get_execution(job, 'operator')
        self.assertEqual(stopped['events'][-1]['detail']['error_code'], 'IMAGE_MODEL_CHANGED')

        self.backend.rows[300000]['icon'] = '777'
        self.repo.set_execution(job, 'queued', 'image_resume_queued')
        frozen = self.repo.get_plan(plan['plan_id'], 'operator')
        with patch('player_web.model_image_service.upload_image') as upload, \
             patch('player_web.model_image_service.edit_model_icon') as edit:
            execute_image_plan(self.settings, self.repo, self.backend, job, frozen, resume=True)
            upload.assert_not_called()
            edit.assert_not_called()
        result = self.repo.get_execution(job, 'operator')
        self.assertEqual(result['status'], 'completed_readback')
        self.assertEqual(result['items'][0]['after']['icon'], '777')

    def test_resume_reconciles_unstarted_model_only_when_existing_webp_bytes_match(self):
        plan = self.plan()
        job = self.execution(plan)
        frozen = self.repo.get_plan(plan['plan_id'], 'operator')
        staged = Path(plan['items'][0]['artifact_path']).read_bytes()
        url = 'https://b2c-static.p2pah.cn/images/202611/example.webp'
        self.backend.rows[300000].update(icon=777, full_url=url)
        for content in (b'different image', staged):
            self.repo.set_execution(job, 'queued', 'image_resume_queued')
            with patch('player_web.model_image_service.urllib.request.build_opener') as opener, \
                 patch('player_web.model_image_service.upload_image') as upload, \
                 patch('player_web.model_image_service.edit_model_icon') as edit:
                opener.return_value.open.return_value = io.BytesIO(content)
                if content == staged:
                    execute_image_plan(self.settings, self.repo, self.backend, job, frozen, resume=True)
                else:
                    with self.assertRaisesRegex(StateError, 'IMAGE_MODEL_CHANGED'):
                        execute_image_plan(self.settings, self.repo, self.backend, job, frozen, resume=True)
                opener.return_value.open.assert_called_once_with(url, timeout=12)
                upload.assert_not_called()
                edit.assert_not_called()
        result = self.repo.get_execution(job, 'operator')
        self.assertEqual(result['status'], 'completed_readback')
        self.assertTrue(result['items'][0]['after']['matched_existing'])
        self.assertEqual(result['items'][0]['after']['icon'], 777)

    def test_resume_after_last_item_was_verified_needs_no_upstream_call(self):
        plan = self.plan()
        job = self.execution(plan)
        set_execution = self.repo.set_execution

        def interrupt_before_finish(execution_id, status, *args, **kwargs):
            if status == 'completed_readback':
                raise SystemExit()
            return set_execution(execution_id, status, *args, **kwargs)

        with patch.object(self.repo, 'set_execution', side_effect=interrupt_before_finish), \
             patch('player_web.model_image_service.upload_image', return_value={'attachment_id': 777, 'url': ''}), \
             patch('player_web.model_image_service.edit_model_icon', side_effect=self.bind):
            with self.assertRaises(SystemExit):
                execute_image_plan(self.settings, self.repo, self.backend, job, plan)
        self.repo.interrupted_jobs()
        self.repo.set_execution(job, 'queued', 'image_resume_queued')
        frozen = self.repo.get_plan(plan['plan_id'], 'operator')
        execute_image_plan(self.settings, self.repo, object(), job, frozen, resume=True)
        self.assertEqual(self.repo.get_execution(job, 'operator')['status'], 'completed_readback')

    def test_stop_during_model_read_after_upload_preserves_attachment(self):
        plan = self.plan()
        job = self.execution(plan)
        get_model = self.backend.get_model
        stopped = False

        def read_model(model_id):
            nonlocal stopped
            if upload.called and not stopped:
                stopped = True
                raise AdminHttpError('timed out')
            return get_model(model_id)

        with patch('player_web.model_image_service.upload_image', return_value={'attachment_id': 777, 'url': ''}) as upload, \
             patch('player_web.model_image_service.edit_model_icon') as edit, \
             patch.object(self.backend, 'get_model', side_effect=read_model):
            with self.assertRaisesRegex(StateError, 'IMAGE_STOPPED_AFTER_UPLOAD'):
                execute_image_plan(self.settings, self.repo, self.backend, job, plan, lambda: stopped)
            upload.assert_called_once()
            edit.assert_not_called()
        result = self.repo.get_execution(job, 'operator')
        self.assertEqual(result['status'], 'needs_reconcile')
        self.assertEqual(result['items'][0]['after']['attachment_id'], 777)

    def test_write_switch_and_stop_before_upload(self):
        plan = self.plan()
        job = self.execution(plan)
        with patch('player_web.model_image_service.upload_image') as upload:
            with self.assertRaisesRegex(StateError, 'WRITE_DISABLED'):
                execute_image_plan(replace(self.settings, manual_model_images_enabled=False), self.repo, self.backend, job, plan)
            execute_image_plan(self.settings, self.repo, self.backend, job, plan, lambda: True)
            upload.assert_not_called()
        self.assertEqual(self.repo.get_execution(job, 'operator')['status'], 'stopped')
        self.assertFalse(self.settings.write_enabled)
        self.assertFalse(self.settings.new_card_write_enabled)
        self.assertTrue(self.settings.model_image_write_enabled)

    def test_http_scope_confirmation_auth_csrf_and_no_duplicate_dispatch(self):
        app = App(self.settings)
        app._pool.shutdown(wait=True)
        def call(path, data=None, headers=None, raw=None):
            body = raw if raw is not None else json.dumps(data or {}).encode()
            env = {'PATH_INFO': path, 'REQUEST_METHOD': 'POST' if data is not None or raw is not None else 'GET',
                   'REMOTE_ADDR':'127.0.0.1', 'wsgi.input':io.BytesIO(body), 'CONTENT_LENGTH':str(len(body)),
                   'CONTENT_TYPE':'image/png' if raw is not None else 'application/json', **(headers or {})}
            response = {}
            def start(status, values):
                response.update(status=status, headers=dict(values))
            content = b''.join(app(env, start))
            response['body'] = json.loads(content) if response['headers']['Content-Type'].startswith('application/json') else content
            return response
        gate = {'HTTP_X_FC27_USER':'operator', 'HTTP_X_FC27_ROLE':'admin'}
        boot = call('/api/bootstrap', headers=gate)
        headers = {**gate, 'HTTP_COOKIE':boot['headers']['Set-Cookie'].split(';')[0],
                   'HTTP_ORIGIN':self.settings.public_origin, 'HTTP_X_CSRF_TOKEN':boot['body']['csrf']}
        self.assertTrue(boot['body']['model_image_write_enabled'])
        self.assertFalse(boot['body']['write_enabled'])
        self.assertEqual(call('/api/image-batches', {}, headers)['body']['error'], 'AUTH_REQUIRED')
        app._sessions['operator:' + app._browser_sid(headers)] = (self.backend, time.time(), time.time())
        payload = {'snapshot_id':self.snapshot, 'files':[self.file()]}
        self.assertEqual(call('/api/image-batches', payload, {**headers, 'HTTP_X_CSRF_TOKEN':'bad'})['body']['error'], 'CSRF_INVALID')
        self.assertEqual(call('/api/image-batches', payload, {**headers, 'HTTP_X_FC27_ROLE':'readonly'})['body']['error'], 'ROLE_REQUIRED')
        batch = call('/api/image-batches', payload, headers)['body']
        staged = call('/api/image-batches/' + batch['batch_id'] + '/files/400000.png', headers=headers, raw=self.content)
        self.assertTrue(staged['body']['staged'])
        preview_path = '/api/image-batches/' + batch['batch_id'] + '/preview/300000'
        self.assertEqual(call(preview_path, headers={**headers, 'HTTP_X_FC27_ROLE':'readonly'})['body']['error'], 'ROLE_REQUIRED')
        image_preview = call(preview_path, headers=headers)
        self.assertEqual(image_preview['headers']['Content-Type'], 'image/webp')
        self.assertEqual(hashlib.sha256(image_preview['body']).hexdigest(), staged['body']['sha256'])
        plan = call('/api/plans/model-images', {'batch_id':batch['batch_id']}, headers)['body']
        self.assertNotIn('artifact_path', plan['items'][0])
        with patch.object(app._pool, 'submit') as submit:
            path = '/api/plans/' + plan['plan_id'] + '/confirm'
            self.assertEqual(call(path, {'confirmed':False, 'plan_digest':plan['plan_digest']}, headers)['body']['error'], 'EXPLICIT_CONFIRMATION_REQUIRED')
            accepted = call(path, {'confirmed':True, 'plan_digest':plan['plan_digest']}, headers)
            self.assertTrue(accepted['status'].startswith('202'))
            self.assertEqual(call(path, {'confirmed':True, 'plan_digest':plan['plan_digest']}, headers)['body']['status'], 'existing')
            submit.assert_called_once()
        app._sessions.clear()


class MediaContractTests(unittest.TestCase):
    def test_missing_picture_is_distinct_from_a_redacted_upstream_rejection(self):
        script = b'const UPLOAD_AUTH_SECRET="synthetic-test-material";'
        responses = (
            ({'data': {}}, 'IMAGE_UPLOAD_RECEIPT_MISSING', {}),
            ({'upload': {'picture': {'code': 415, 'msg': 'unsupported image type; token=synthetic-secret'}}},
             'IMAGE_UPLOAD_REJECTED', {'upstream_code': 415, 'upstream_reason': 'unsupported_file_format'}),
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '400000.png'
            path.write_bytes(png())
            for response, error, diagnostic in responses:
                opening = unittest.mock.Mock(side_effect=[io.BytesIO(script), io.BytesIO(json.dumps(response).encode())])
                with self.subTest(error=error), \
                     patch('player_web.media_client.AUTH_MODULE_SHA', hashlib.sha256(script).hexdigest()), \
                     patch('player_web.media_client.urllib.request.build_opener', return_value=SimpleNamespace(open=opening)):
                    with self.assertRaisesRegex(AdminContractError, error) as caught:
                        upload_image(SimpleNamespace(authenticated=True, timeout=3), path)
                    self.assertEqual(caught.exception.diagnostic or {}, diagnostic)
                    self.assertEqual([call.args[0].get_method() for call in opening.call_args_list], ['GET', 'POST'])

    def test_get_failure_is_definitely_not_dispatched(self):
        import urllib.error
        response = io.BytesIO(b'not found')
        opening = unittest.mock.Mock(side_effect=urllib.error.HTTPError('https://example.test/module.js', 404, 'missing', {}, response))
        with patch('player_web.media_client.urllib.request.build_opener', return_value=SimpleNamespace(open=opening)):
            with self.assertRaisesRegex(ImageUploadNotStarted, 'IMAGE_UPLOAD_SIGNER_NOT_FOUND'):
                upload_image(SimpleNamespace(authenticated=True, timeout=3), Path('unused.png'))
        self.assertEqual(opening.call_count, 1)
        self.assertEqual(opening.call_args.args[0].get_method(), 'GET')
        self.assertTrue(response.closed)

    def test_changed_signer_is_not_dispatched(self):
        opening = unittest.mock.Mock(return_value=io.BytesIO(b'changed module'))
        with patch('player_web.media_client.urllib.request.build_opener', return_value=SimpleNamespace(open=opening)):
            with self.assertRaisesRegex(ImageUploadNotStarted, 'IMAGE_UPLOAD_CONTRACT_CHANGED'):
                upload_image(SimpleNamespace(authenticated=True, timeout=3), Path('unused.png'))
        self.assertEqual(opening.call_count, 1)

    def test_post_timeout_remains_unknown_and_is_not_retried(self):
        script = b'const UPLOAD_AUTH_SECRET="synthetic-test-material";'
        opening = unittest.mock.Mock(side_effect=[io.BytesIO(script), TimeoutError()])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'400000.png'
            path.write_bytes(png())
            with patch('player_web.media_client.AUTH_MODULE_SHA', hashlib.sha256(script).hexdigest()), \
                 patch('player_web.media_client.urllib.request.build_opener', return_value=SimpleNamespace(open=opening)):
                with self.assertRaisesRegex(AdminContractError, 'IMAGE_UPLOAD_UNKNOWN') as caught:
                    upload_image(SimpleNamespace(authenticated=True, timeout=3), path)
                self.assertNotIsInstance(caught.exception, ImageUploadNotStarted)
        self.assertEqual([call.args[0].get_method() for call in opening.call_args_list], ['GET', 'POST'])

    def test_upload_one_post_with_official_signature_and_attachment_id(self):
        import urllib.error
        material = 'synthetic-test-material'
        script = ('const UPLOAD_AUTH_SECRET=' + json.dumps(material) + ';').encode()
        current_module = 'https://admin.p2pah.cn/assets/uploadAuth-016d2418.js'
        retired_module = 'https://admin.p2pah.cn/assets/uploadAuth-fd8deac1.js'
        fixed_time = 1793980000.125
        expected_timestamp = 1793980000125
        response = {'upload':{'picture':{'code':200,'file':{'id':778,'full_url':'https://example.test/778.png'}}}}
        calls = []
        def opening(request, timeout):
            calls.append(request)
            if request.get_method() == 'GET':
                if request.full_url == retired_module:
                    raise urllib.error.HTTPError(retired_module, 404, 'missing', {}, io.BytesIO(b'not found'))
                self.assertEqual(request.full_url, current_module)
                return io.BytesIO(script)
            self.assertEqual(request.get_method(), 'POST')
            self.assertEqual(request.full_url, 'https://b2c-api.p2pah.cn/upload/file')
            return io.BytesIO(json.dumps(response).encode())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '400000.png'
            image = png()
            path.write_bytes(image)
            with patch('player_web.media_client.AUTH_MODULE_SHA', hashlib.sha256(script).hexdigest()), \
                 patch('player_web.media_client.time.time', return_value=fixed_time), \
                 patch('player_web.media_client.urllib.request.build_opener', return_value=SimpleNamespace(open=opening)):
                result = upload_image(SimpleNamespace(authenticated=True, timeout=3), path)
        self.assertEqual(result['attachment_id'], 778)
        self.assertEqual([request.get_method() for request in calls], ['GET', 'POST'])
        self.assertFalse(any(name.lower() == 'ba-token' for name in calls[-1].headers))
        fields = {'token': hashlib.md5((str(expected_timestamp) + material).encode()).hexdigest(),
                  'timestamp': expected_timestamp, 'id': 0, 'view': 1, 'type': 0, 'watermark': 0}
        # Inspect synthetic signing values only in memory; assertion failures never dump the multipart.
        for name, value in fields.items():
            part = ('name="' + name + '"\r\n\r\n' + str(value) + '\r\n').encode()
            self.assertTrue(part in calls[-1].data, 'multipart field mismatch: ' + name)
        self.assertTrue(b'name="file"; filename="400000.png"' in calls[-1].data,
                        'multipart file identity mismatch')
        self.assertTrue(image in calls[-1].data, 'multipart PNG bytes changed')
        self.assertFalse(material.encode() in calls[-1].data, 'signing material must not be uploaded')

    def test_icon_write_uses_narrow_official_model_field(self):
        calls = []
        client = SimpleNamespace(_edit_fields=lambda *args, **kwargs: calls.append((args,kwargs)))
        edit_model_icon(client, 123, 778)
        self.assertEqual(calls[0][0], ('/admin/goods.GoodsMould/edit', {'id':123, 'icon':778}))
        self.assertEqual(calls[0][1]['allowed_fields'], {'icon'})


class FutggCardsTests(unittest.TestCase):
    page = 'https://www.fut.gg/players/209331/27-117649843/'
    asset = '2027/futgg-player-item-card/27-117649843.' + 'a' * 64 + '.webp'

    def setUp(self):
        self.tick = 10.0
        self.opening = unittest.mock.Mock()
        patches = (
            patch('player_web.futgg_cards.urllib.request.build_opener', return_value=SimpleNamespace(open=self.opening)),
            patch('player_web.futgg_cards._pauses', {}),
            patch('player_web.futgg_cards._next_request', 0.0),
            patch('player_web.futgg_cards.time.monotonic', side_effect=lambda: self.tick),
            patch('player_web.futgg_cards.time.sleep', side_effect=self.advance),
            patch.dict('os.environ', FUTGG_RELAY_ENABLED='1'),
        )
        for fixture in patches:
            fixture.start()
            self.addCleanup(fixture.stop)

    def advance(self, seconds):
        self.tick += seconds

    def fetch(self):
        return fetch_card_image('209331', '117649843')

    @staticmethod
    def response(data, mime):
        response = io.BytesIO(data)
        response.headers = Message()
        response.headers['Content-Type'] = mime
        return response

    def test_exact_card_uses_canonical_page_and_full_card_cdn(self):
        canonical = '/players/209331-mohamed-salah/27-117649843/'
        card = self.asset
        other = '2027/futgg-player-item-card/27-209331.' + 'b' * 64 + '.webp'
        portrait = card.replace('futgg-player-item-card', 'player-item')
        html = self.response(f'{other} {card} {portrait} {card}'.encode(), 'text/html')
        image = self.response(png(), 'image/png')
        redirect = urllib.error.HTTPError(self.page, 301, 'moved', {'Location': canonical}, io.BytesIO())
        self.opening.side_effect = [redirect, html, image]
        self.assertEqual(self.fetch(), (png(), ('FUTGG_DIRECT_OK',)))
        self.assertEqual([call.args[0].full_url for call in self.opening.call_args_list], [
            self.page, 'https://www.fut.gg' + canonical,
            'https://game-assets.fut.gg/cdn-cgi/image/quality=92,width=440,format=png/' + card,
        ])
        self.assertTrue(all(call.args[0].get_method() == 'GET' for call in self.opening.call_args_list))

    def test_wrong_card_redirect_and_ambiguous_card_assets_are_skipped(self):
        wrong_target = '/players/209331-mohamed-salah/27-209331/'
        assets = b' '.join(b'2027/futgg-player-item-card/27-117649843.' + letter * 64 + b'.webp'
                           for letter in (b'a', b'b'))
        for first, error in ((urllib.error.HTTPError('https://www.fut.gg', 301, 'moved',
                                                    {'Location': wrong_target}, io.BytesIO()), 'FUTGG_IDENTITY_MISMATCH'),
                             (self.response(assets, 'text/html'), 'FUTGG_CARD_AMBIGUOUS')):
            with self.subTest(error=error):
                self.opening.reset_mock(side_effect=True)
                self.opening.side_effect = [first]
                with self.assertRaisesRegex(StateError, error):
                    self.fetch()
                self.opening.assert_called_once()

    def test_relay_reader_rate_limit_keeps_both_outcomes_and_pauses_each_channel(self):
        from urllib.parse import parse_qs, urlsplit
        from player_web.futgg_cards import CardFetchError

        reader = 'https://r.jina.ai/' + self.page
        challenge = self.response(b'challenge', 'text/html')
        challenge.headers['cf-mitigated'] = 'challenge'
        limited = urllib.error.HTTPError(reader, 429, 'rate limited', {}, io.BytesIO())
        responses = iter([challenge, limited, self.response(self.asset.encode(), 'text/plain'),
                          self.response(png(), 'image/png')])
        calls = []

        def open_at(request, **kwargs):
            calls.append((self.tick, request.full_url, kwargs['timeout']))
            response = next(responses)
            if isinstance(response, Exception):
                raise response
            return response

        self.opening.side_effect = open_at
        with self.assertRaisesRegex(CardFetchError, '^FUTGG_RELAY_RATE_LIMITED$') as first:
            self.fetch()
        self.assertEqual(first.exception.events, ('FUTGG_DIRECT_BLOCKED', 'FUTGG_RELAY_RATE_LIMITED'))
        with self.assertRaisesRegex(CardFetchError, '^FUTGG_RELAY_PAUSED$') as second:
            self.fetch()
        self.assertEqual(second.exception.events, ('FUTGG_DIRECT_COOLDOWN', 'FUTGG_RELAY_PAUSED'))
        self.assertEqual(calls, [(10.0, self.page, 4), (11.0, reader, 12)])

        # A different fetch can start after the pauses expire.
        self.advance(61)
        self.opening.side_effect = [TimeoutError(), self.response(self.asset.encode(), 'text/plain'),
                                    self.response(png(), 'image/png')]
        self.assertEqual(self.fetch(), (png(), ('FUTGG_UNAVAILABLE', 'FUTGG_RELAY_OK')))
        self.assertEqual(self.tick, 74.0)
        relay = urlsplit(self.opening.call_args.args[0].full_url)
        self.assertEqual((relay.scheme, relay.netloc, relay.path), ('https', 'images.weserv.nl', '/'))
        self.assertEqual(parse_qs(relay.query), {'url': ['game-assets.fut.gg/' + self.asset],
                                                'w': ['440'], 'output': ['png']})

    def test_relay_rejects_invalid_opaque_and_oversized_png(self):
        from player_web.futgg_cards import CardFetchError

        def encode(size, color):
            buffer = io.BytesIO()
            Image.new('RGBA', size, color).save(buffer, format='PNG')
            return buffer.getvalue()

        for content in (b'<html>error</html>', encode((24, 32), (30, 60, 90, 255)),
                        encode((441, 600), (30, 60, 90, 200))):
            with self.subTest(content_size=len(content)):
                self.opening.side_effect = [TimeoutError(), self.response(self.asset.encode(), 'text/plain'),
                                            self.response(content, 'image/png')]
                with self.assertRaisesRegex(CardFetchError, '^FUTGG_RELAY_INVALID_IMAGE$'):
                    self.fetch()

    def test_relay_can_be_disabled_and_direct_429_pauses_without_relay(self):
        with patch.dict('os.environ', FUTGG_RELAY_ENABLED='0'):
            self.opening.side_effect = [TimeoutError()]
            with self.assertRaisesRegex(StateError, '^FUTGG_UNAVAILABLE$'):
                self.fetch()
            self.opening.assert_called_once()
        self.opening.reset_mock(side_effect=True)
        self.opening.side_effect = [urllib.error.HTTPError(self.page, 429, 'rate limited', {}, io.BytesIO())]
        for _ in range(2):
            with self.assertRaisesRegex(StateError, '^FUTGG_PAUSED$'):
                self.fetch()
        self.opening.assert_called_once()

    @staticmethod
    def blocked():
        return urllib.error.HTTPError(FutggCardsTests.page, 403, 'blocked', {}, io.BytesIO())

    def test_proxy_channel_retries_blocked_exits_until_one_serves_the_card(self):
        html = self.response(('lead ' + self.asset + ' trail').encode(), 'text/html')
        image = self.response(png(), 'image/png')
        with patch.dict('os.environ', FUTGG_PROXY='http://user:pass@proxy.example:7065'):
            self.opening.side_effect = [self.blocked(), self.blocked(), html, image]
            self.assertEqual(self.fetch(), (png(), ('FUTGG_DIRECT_BLOCKED', 'FUTGG_PROXY_OK')))
        self.assertEqual([call.args[0].full_url for call in self.opening.call_args_list], [
            self.page, self.page, self.page,
            'https://game-assets.fut.gg/cdn-cgi/image/quality=92,width=440,format=png/' + self.asset,
        ])

    def test_proxy_exhaustion_reports_every_channel_when_relay_disabled(self):
        from player_web.futgg_cards import CardFetchError, PROXY_TRIES

        with patch.dict('os.environ', FUTGG_PROXY='http://user:pass@proxy.example:7065',
                        FUTGG_RELAY_ENABLED='0'):
            self.opening.side_effect = [self.blocked() for _ in range(1 + PROXY_TRIES)]
            with self.assertRaisesRegex(CardFetchError, '^FUTGG_PROXY_BLOCKED$') as caught:
                self.fetch()
        self.assertEqual(caught.exception.events, ('FUTGG_DIRECT_BLOCKED', '代理 · 球员页面 · HTTP 403'))
        self.assertEqual(self.opening.call_count, 1 + PROXY_TRIES)

    def test_proxy_missing_card_is_final_and_never_reaches_relay(self):
        with patch.dict('os.environ', FUTGG_PROXY='http://user:pass@proxy.example:7065'):
            self.opening.side_effect = [self.blocked(), self.response(b'nothing here', 'text/html')]
            with self.assertRaisesRegex(StateError, '^FUTGG_CARD_NOT_FOUND$'):
                self.fetch()
        self.assertEqual(self.opening.call_count, 2)


if __name__ == '__main__':
    unittest.main()
