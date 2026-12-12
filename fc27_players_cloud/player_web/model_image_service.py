"""Match and stage card images, then bind an explicitly confirmed plan."""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from 球员维护工具.admin_adapter import extract_futbin_id, extract_model_id
from 球员维护工具.admin_client import AdminHttpError, _NoRedirect
from 球员维护工具.player_database import PlayerDatabaseError
from 球员维护工具.selection import extract_player_futbin_id
from .card_images import IMAGE_TYPES, MAX_CARD_BYTES, MAX_INPUT_BYTES, decode_image, encode_card_image
from .card_composition import obtain_card
from .dynamic_update_service import _normalize_api_player
from .client_factory import player_client
from .futgg_cards import CardFetchError, fetch_card_image
from .media_client import ImageUploadError, ImageUploadNotStarted, edit_model_icon, upload_image
from .repository import Repository, StateError, now
from .settings import Settings

MAX_BATCH_BYTES = 128 * 1024 * 1024
MAX_FILES = 500
IMAGE_FILENAME = r"([1-9][0-9]*)\.(png|webp)"


def _save_batch(root: Path, meta: dict) -> None:
    temporary = root / (uuid.uuid4().hex + ".tmp")
    temporary.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, root / "manifest.json")


def _read_admin(read, *, retry: bool = False):
    # The retry boundary contains only a model GET, never a write.
    attempts = 3 if retry else 1
    for attempt in range(attempts):
        try:
            return read()
        except AdminHttpError as exc:
            if attempt + 1 == attempts or (exc.status is not None and not 500 <= exc.status < 600):
                raise


def _check_identity(row: Mapping[str, Any], model_id: int, futbin_id: str) -> None:
    if (extract_model_id(row) != model_id or extract_futbin_id(row) != futbin_id
            or str(row.get("gid")) != "1327" or str(row.get("cid")) != "9627"):
        raise StateError("IMAGE_MODEL_IDENTITY_CHANGED")
    if "icon" not in row:
        raise StateError("IMAGE_FIELD_UNKNOWN")


def _identity(client: Any, model_id: int, futbin_id: str, *, retry: bool = False) -> Mapping[str, Any]:
    row = _read_admin(lambda: client.get_model(model_id), retry=retry)
    _check_identity(row, model_id, futbin_id)
    return row


def _batch(settings: Settings, owner: str, batch_id: str) -> tuple[Path, dict]:
    if not re.fullmatch(r"[0-9a-f]{32}", batch_id):
        raise StateError("IMAGE_BATCH_INVALID")
    root = settings.data_root / "image_batches" / batch_id
    try:
        meta = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise StateError("IMAGE_BATCH_INVALID") from None
    if meta.get("owner") != owner or meta["expires_at"] <= now():
        raise StateError("IMAGE_BATCH_EXPIRED")
    return root, meta


def _new_batch(settings: Settings, repo: Repository, owner: str, snapshot: dict, items: list,
               overwrite: bool, source: str) -> dict:
    batch_id = uuid.uuid4().hex
    root = settings.data_root / "image_batches" / batch_id
    root.mkdir(parents=True, exist_ok=False)
    meta = {"batch_id": batch_id, "owner": owner, "snapshot_id": snapshot["snapshot_id"],
            "snapshot_digest": snapshot["snapshot_digest"], "overwrite": overwrite, "source": source,
            "created_at": now(), "expires_at": (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat(timespec="seconds"),
            "items": items}
    _save_batch(root, meta)
    repo.audit(owner, "image_batch_matched", batch_id,
               {"count": len(items), "source": source, "overwrite": overwrite})
    return meta


def _has_icon(icon: Any) -> bool:
    return str(icon or "") not in {"", "0"}


def create_batch(settings: Settings, repo: Repository, client: Any, owner: str,
                 snapshot_id: str, files: Any, overwrite: bool = False) -> dict:
    if not getattr(client, "authenticated", False):
        raise StateError("AUTH_REQUIRED")
    snapshot = repo.model_snapshot(snapshot_id, owner)
    if not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES or not isinstance(overwrite, bool):
        raise StateError("IMAGE_BATCH_INVALID")
    mapping: dict[str, list[dict]] = {}
    for row in repo.model_rows(snapshot_id, owner):
        mapping.setdefault(str(row["futbin_id"]), []).append(row)
    names = [str(item.get("name") or "") for item in files if isinstance(item, dict)]
    identities = [("futbin", name.split(".", 1)[0]) if re.fullmatch(IMAGE_FILENAME, name, re.I) else ("name", name.lower())
                  for name in names]
    if len(names) != len(files) or len(set(identities)) != len(names):
        raise StateError("IMAGE_DUPLICATE_FILENAME")
    items, total_size = [], 0
    for file in files:
        name = str(file.get("name") or "")
        item = {"name": name[:200], "status": "invalid_filename"}
        match = re.fullmatch(IMAGE_FILENAME, name, re.IGNORECASE)
        if not match:
            items.append(item)
            continue
        futbin_id = match.group(1)
        size, digest = file.get("size"), str(file.get("sha256") or "")
        if type(size) is not int or not 1 <= size <= MAX_INPUT_BYTES or not re.fullmatch(r"[0-9a-f]{64}", digest):
            item["status"] = "invalid_file"
            items.append(item)
            continue
        total_size += size
        item.update(futbin_id=futbin_id, size=size, sha256=digest)
        models = mapping.get(futbin_id, [])
        if len(models) != 1:
            item["status"] = "unmatched" if not models else "ambiguous_model"
        else:
            cached = models[0]
            model_id = int(cached["model_id"])
            live = _identity(client, model_id, futbin_id)
            icon = live["icon"]
            item.update(model_id=model_id, title=str(cached.get("title") or ""), before={"icon": icon})
            item["status"] = "existing_image_skipped" if _has_icon(icon) and not overwrite else "matched"
        items.append(item)
    if total_size > MAX_BATCH_BYTES:
        raise StateError("IMAGE_BATCH_TOO_LARGE")
    return _new_batch(settings, repo, owner, snapshot, items, overwrite, "folder")


def create_auto_batch(settings: Settings, repo: Repository, client: Any, owner: str,
                      snapshot_id: str, model_ids: Any, overwrite: bool = False) -> dict:
    if not getattr(client, "authenticated", False):
        raise StateError("AUTH_REQUIRED")
    if (not isinstance(model_ids, list) or not 1 <= len(model_ids) <= MAX_FILES or type(overwrite) is not bool
            or any(type(model) is not int or model < 1 for model in model_ids)
            or len(set(model_ids)) != len(model_ids)):
        raise StateError("IMAGE_BATCH_INVALID")
    snapshot = repo.model_snapshot(snapshot_id, owner)
    all_models = repo.model_rows(snapshot_id, owner)
    by_model = {row["model_id"]: row for row in all_models}
    if not set(model_ids) <= by_model.keys():
        raise StateError("IMAGE_MODEL_IDENTITY_CHANGED")
    by_futbin = Counter(str(row.get("futbin_id") or "") for row in all_models)
    items, candidates = [], []
    for model_id in model_ids:
        cached = by_model[model_id]
        fid = str(cached.get("futbin_id") or "")
        item = {"model_id": model_id, "futbin_id": fid, "name": f"{fid}.{settings.image_output_format}" if fid else "",
                "title": str(cached.get("title") or ""), "status": "unmatched_card"}
        items.append(item)
        if not re.fullmatch(r"[1-9][0-9]*", fid):
            item["reason"] = "FUTBIN_ID_MISSING"
        elif by_futbin[fid] != 1:
            item["status"] = "ambiguous_model"
        else:
            candidates.append(item)
    eligible = []
    for offset in range(0, len(candidates), 50):
        group = candidates[offset:offset + 50]
        try:
            rows = _read_model_rows(client, group)
        except (AdminHttpError, StateError):
            rows = {}
        for item in group:
            model_id = item["model_id"]
            try:
                live = rows.get(model_id) or _identity(client, model_id, item["futbin_id"])
            except (AdminHttpError, StateError) as exc:
                item.update(status="invalid_model", reason=str(exc) if isinstance(exc, StateError) else "ADMIN_READ_FAILED")
                continue
            icon = live["icon"]
            item["before"] = {"icon": icon}
            if _has_icon(icon) and not overwrite:
                item["status"] = "existing_image_skipped"
            else:
                eligible.append(item)
    if eligible:
        _resolve_auto_cards(settings, eligible)
    return _new_batch(settings, repo, owner, snapshot, items, overwrite, "futgg")


def _resolve_auto_cards(settings: Settings, eligible: list[dict]) -> None:
    wanted = {item["futbin_id"] for item in eligible}
    cards = defaultdict(list)
    try:
        if settings.source_transport == "http_unverified":
            raise StateError("SOURCE_TRANSPORT_UNVERIFIED")
        dataset = player_client(settings).list_players(all=True, per_page=200)
        if dataset.total != len(dataset.items) or dataset.total > settings.max_candidates:
            raise StateError("SOURCE_PAGE_INCOMPLETE")
        for card in dataset.items:
            fid = extract_player_futbin_id(card)
            if fid in wanted:
                cards[fid].append(card)
    except (PlayerDatabaseError, RuntimeError, ValueError) as exc:
        reason = str(exc) if isinstance(exc, StateError) else "PLAYER_DATABASE_UNAVAILABLE"
        for item in eligible:
            item.update(status="source_failed", reason=reason)
        return
    for item in eligible:
        matches = cards[item["futbin_id"]]
        if not matches:
            item["reason"] = "CARD_ID_NOT_FOUND"
        elif len(matches) > 1:
            item["status"] = "ambiguous_card"
        else:
            player_id = str(matches[0].get("playerid") or "")
            resource_id = str(matches[0].get("resource_id") or "")
            if all(re.fullmatch(r"[1-9][0-9]{0,11}", value) for value in (player_id, resource_id)):
                item.update(status="pending_download", player_id=player_id, resource_id=resource_id,
                            card=_normalize_api_player(matches[0]))
            else:
                item["reason"] = "EA_CARD_ID_MISSING"


def stage_auto_image(settings: Settings, client: Any, owner: str, batch_id: str, model_id: int) -> dict:
    if not getattr(client, "authenticated", False):
        raise StateError("AUTH_REQUIRED")
    root, batch = _batch(settings, owner, batch_id)
    item = next((row for row in batch["items"] if row["model_id"] == model_id), None) if batch.get("source") == "futgg" else None
    if item is None:
        raise StateError("IMAGE_BATCH_INVALID")
    if item["status"] != "pending_download":
        return item
    try:
        live = {}
        if _has_icon(item["before"]["icon"]):
            live = _identity(client, model_id, item["futbin_id"])
            if live["icon"] != item["before"]["icon"]:
                raise StateError("IMAGE_MODEL_CHANGED")
        card = item.get("card") or {"FUTBIN ID": item["futbin_id"], "playerid": item["player_id"],
                                    "resource_id": item["resource_id"]}
        content, size, events, _ = obtain_card(settings, card, item["title"], fetch_card_image, live=live)
        item["fetch_events"] = events
        artifact = _store_encoded(root, item, content, size, settings.image_output_format)
        item.update(status="matched", artifact=artifact)
    except CardFetchError as exc:
        item.update(status="source_failed", reason=str(exc), fetch_events=exc.events)
    except StateError as exc:
        item.update(status="source_failed", reason=str(exc))
    _save_batch(root, batch)
    return item


def _store_image(root: Path, item: dict, content: bytes, extension: str, output_format: str) -> dict:
    encoded, (width, height) = encode_card_image(content, extension, output_format)
    return _store_encoded(root, item, encoded, (width, height), output_format)


def _store_encoded(root, item, encoded, size, output_format):
    width, height = size
    stored_name = item["futbin_id"] + "." + output_format
    path = root / stored_name
    with path.open("wb") as handle:
        handle.write(encoded)
    return {"stored_name": stored_name, "sha256": hashlib.sha256(encoded).hexdigest(),
            "size": len(encoded), "width": width, "height": height}


def _artifact_bytes(path: Path, digest: str, *, processed: bool) -> bytes:
    extension = path.suffix.lower().lstrip(".")
    limit = MAX_CARD_BYTES if processed else MAX_INPUT_BYTES
    if path.is_symlink() or not path.is_file() or not 1 <= path.stat().st_size <= limit:
        raise StateError("IMAGE_FILE_CHANGED")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != digest:
        raise StateError("IMAGE_FILE_CHANGED")
    with decode_image(content, extension) as image:
        if processed and image.width > 440:
            raise StateError("INVALID_IMAGE")
    return content


def stage_image(settings: Settings, owner: str, batch_id: str, name: str, content: bytes) -> dict:
    root, meta = _batch(settings, owner, batch_id)
    item = next((row for row in meta["items"] if row["name"] == name and row["status"] == "matched"), None)
    if not item or len(content) != item["size"] or hashlib.sha256(content).hexdigest() != item["sha256"]:
        raise StateError("IMAGE_FILE_CHANGED")
    artifact = item.get("artifact")
    if artifact:
        _artifact_bytes(root / artifact["stored_name"], artifact["sha256"], processed=True)
    else:
        try:
            artifact = _store_image(root, item, content, name.rsplit(".", 1)[-1].lower(), settings.image_output_format)
        except StateError as exc:
            item.update(status="invalid_file", reason=str(exc))
            _save_batch(root, meta)
            raise
        item["artifact"] = artifact
        _save_batch(root, meta)
    return {"staged": True, "name": name, **artifact}


def _image_digest_field(artifact: Path) -> str:
    return "png_sha256" if artifact.suffix == ".png" else "webp_sha256"


def preview_image(settings: Settings, owner: str, batch_id: str, model_id: int) -> tuple[bytes, str]:
    root, batch = _batch(settings, owner, batch_id)
    item = next((row for row in batch["items"] if row.get("model_id") == model_id and row["status"] == "matched"), None)
    if not item or not item.get("artifact"):
        raise StateError("IMAGE_FILE_CHANGED")
    artifact = item["artifact"]
    path = root / artifact["stored_name"]
    return _artifact_bytes(path, artifact["sha256"], processed=True), IMAGE_TYPES[path.suffix[1:]]


def prepare_image_plan(settings: Settings, repo: Repository, client: Any, owner: str, batch_id: str) -> dict:
    if not getattr(client, "authenticated", False):
        raise StateError("AUTH_REQUIRED")
    root, batch = _batch(settings, owner, batch_id)
    repo.model_snapshot(batch["snapshot_id"], owner)
    if any(row["status"] == "pending_download" for row in batch["items"]):
        raise StateError("IMAGE_FILE_CHANGED")
    matched = [row for row in batch["items"] if row["status"] == "matched"]
    items = []
    rows = _read_model_rows(client, matched) if batch.get("source") == "futgg" else {}
    for row in matched:
        staged = row.get("artifact", row)
        if "stored_name" not in staged:
            raise StateError("IMAGE_FILE_CHANGED")
        artifact = root / staged["stored_name"]
        digest = staged["sha256"]
        _artifact_bytes(artifact, digest, processed="artifact" in row)
        live = rows.get(row["model_id"]) or _identity(client, row["model_id"], row["futbin_id"])
        if live["icon"] != row["before"]["icon"]:
            raise StateError("IMAGE_MODEL_CHANGED")
        items.append({**row, **staged, "artifact_path": str(artifact),
                      "after": {_image_digest_field(artifact): digest}})
    if not items:
        raise StateError("IMAGE_NO_MATCHES")
    ids = [item["futbin_id"] for item in items]
    if len(set(ids)) != len(ids):
        raise StateError("IMAGE_DUPLICATE_FILENAME")
    blockers = ["LEGACY_UNRESOLVED"] if repo.legacy_blocks(ids) else []
    return repo.save_plan(owner, {"kind": "model_images", "batch_id": batch_id,
                                "scope_ids": ids, "items": items, "blockers": blockers,
                                "overwrite": batch["overwrite"], "actions": ["set_model_icon"]})


def _read_model_rows(client: Any, items: list[dict]) -> dict[int, Mapping[str, Any]]:
    rows = {}
    for offset in range(0, len(items), 50):
        selected = items[offset:offset + 50]
        ids = {item["model_id"] for item in selected}
        search = [{"field": "id", "operator": "IN", "val": ",".join(map(str, sorted(ids)))}]
        page = _read_admin(lambda: client.list_models(page=1, limit=len(ids), search=search), retry=True)
        found = {extract_model_id(row): row for row in page.rows}
        if page.total != len(ids) or len(page.rows) != len(ids) or found.keys() != ids:
            raise StateError("IMAGE_MODEL_IDENTITY_CHANGED")
        for item in selected:
            model = item["model_id"]
            _check_identity(found[model], model, item["futbin_id"])
        rows.update(found)
    return rows


def _matches_existing_image(url: Any, artifact: Path, digest: str, *, processed: bool) -> bool:
    if not isinstance(url, str) or not re.fullmatch(
            r"https://b2c-static\.p2pah\.cn/images/[A-Za-z0-9_/-]+" + re.escape(artifact.suffix), url):
        return False
    limit = MAX_CARD_BYTES if processed else MAX_INPUT_BYTES
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(url, timeout=12) as response:
            data = response.read(limit + 1)
    except (OSError, ValueError):
        raise StateError("IMAGE_READBACK_UNAVAILABLE") from None
    return len(data) <= limit and hashlib.sha256(data).hexdigest() == digest


def verify_image_plan(settings: Settings, client: Any, plan: Mapping[str, Any], *, retry: bool = False,
                      reconcile: bool = False) -> dict[int, dict]:
    if plan.get("kind") != "model_images" or plan.get("gid") != 1327 or plan.get("cid") != 9627 or plan.get("blockers"):
        raise StateError("PLAN_BLOCKED")
    items = plan.get("items") or []
    if not items or {item["futbin_id"] for item in items} != set(plan["scope_ids"]):
        raise StateError("IMAGE_BATCH_INVALID")
    root = (settings.data_root / "image_batches" / str(plan["batch_id"])).resolve()
    current = _read_model_rows(client, items) if reconcile else {}
    already_matches = {}
    for item in items:
        path = Path(item["artifact_path"])
        if path.resolve().parent != root:
            raise StateError("IMAGE_FILE_CHANGED")
        processed = "artifact" in item
        _artifact_bytes(path, item["sha256"], processed=processed)
        model = item["model_id"]
        live = current[model] if reconcile else _identity(client, model, item["futbin_id"], retry=retry)
        icon, url = live["icon"], live.get("full_url")
        if (reconcile and re.fullmatch(r"[1-9][0-9]*", str(icon))
                and _matches_existing_image(url, path, item["sha256"], processed=processed)):
            already_matches[model] = {"attachment_id": int(icon), "url": url, "matched_existing": True}
        else:
            before = item["before"]["icon"]
            if icon != before and (not reconcile or str(icon) != str(before)):
                raise StateError("IMAGE_MODEL_CHANGED")
    if already_matches:
        confirmed = _read_model_rows(client, [item for item in items if item["model_id"] in already_matches])
        for model, receipt in already_matches.items():
            row = confirmed[model]
            if str(row["icon"]) != str(receipt["attachment_id"]) or row.get("full_url") != receipt["url"]:
                raise StateError("IMAGE_MODEL_CHANGED")
    return already_matches


def image_resume_items(job: Mapping[str, Any], plan: Mapping[str, Any]) -> dict[int, tuple[dict | None, bool]]:
    """Only replay work whose dispatch state can be established from the original ledger."""
    if (plan.get("kind") != "model_images" or plan.get("gid") != 1327 or plan.get("cid") != 9627
            or plan.get("blockers") or plan.get("execution_id") != job["id"]
            or plan.get("plan_id") != job["plan_id"] or plan.get("owner") != job["owner"]):
        raise StateError("IMAGE_JOB_NOT_RESUMABLE")
    planned = {item["model_id"]: item for item in plan["items"]}
    if (not planned or {item["model_id"] for item in job["items"]} != planned.keys()
            or {item["futbin_id"] for item in planned.values()} != set(plan["scope_ids"])):
        raise StateError("IMAGE_JOB_NOT_RESUMABLE")
    uploads, not_started, edits, receipts = set(), set(), {}, {}
    for event in job["events"]:
        detail = event["detail"]
        model = detail.get("model_id")
        if event["step"] == "image_upload_intent":
            uploads.add(model)
            not_started.discard(model)
            receipts.pop(model, None)
        elif event["step"] == "model_action" and event["status"] == "not_started":
            not_started.add(model)
        elif event["step"] == "image_attachment_readback":
            receipts[model] = detail.get("attachment_id")
        elif event["step"] == "image_edit_intent":
            edits[model] = detail.get("attachment_id")
    pending = {}
    for row in job["items"]:
        model = row["model_id"]
        if row["planned"] != planned[model]:
            raise StateError("IMAGE_JOB_NOT_RESUMABLE")
        if row["status"] == "verified":
            continue
        after = row["after"] or {}
        attachment = after.get("attachment_id")
        if (row["status"] in {"dispatch_intent", "unknown"} and type(attachment) is int
                and attachment > 0 and model in uploads and receipts.get(model) == attachment
                and (model not in edits or edits[model] == attachment)):
            pending[model] = ({"attachment_id": attachment, "url": after.get("url", "")}, model in edits)
        elif (model not in edits and model not in receipts and not attachment
              and ((row["status"] in {"planned", "unknown"} and model not in uploads)
                   or (row["status"] == "not_started" and model in not_started))):
            pending[model] = (None, False)
        else:
            raise StateError("IMAGE_JOB_NOT_RESUMABLE")
    return pending


def execute_image_plan(settings: Settings, repo: Repository, client: Any,
                       execution_id: str, plan: Mapping[str, Any], should_stop: Any = None,
                       *, resume: bool = False) -> None:
    if not settings.model_image_write_enabled:
        raise StateError("WRITE_DISABLED")
    current_id = None
    uploaded = None
    already_matches = {}

    def pause_before_upload() -> bool:
        if should_stop and should_stop():
            status = "needs_reconcile" if resume else "stopped"
            repo.set_execution(execution_id, status, "image_not_started", release_scope=not resume)
            return True
        return False

    try:
        if resume:
            if pause_before_upload():
                return
            job = repo.get_execution(execution_id, plan["owner"])
            if (job["status"], job["step"]) != ("queued", "image_resume_queued"):
                raise StateError("IMAGE_JOB_NOT_RESUMABLE")
            pending = image_resume_items(job, plan)
            with repo.connection() as db:
                locked = {row[0] for row in db.execute("SELECT futbin_id FROM active_scope WHERE execution_id=?", (execution_id,))}
            if locked != set(plan["scope_ids"]):
                raise StateError("IMAGE_JOB_NOT_RESUMABLE")
            repo.set_execution(execution_id, "running", "image_existing_readback")
            unchecked = [item for item in plan["items"]
                         if item["model_id"] in pending and pending[item["model_id"]][0] is None]
            if unchecked:
                already_matches = verify_image_plan(settings, client, {**plan, "items": unchecked,
                    "scope_ids": [item["futbin_id"] for item in unchecked]}, reconcile=True)
        else:
            verify_image_plan(settings, client, plan, retry=True)
            pending = {item["model_id"]: (None, False) for item in plan["items"]}
        for item in plan["items"]:
            model_id = item["model_id"]
            if model_id not in pending:
                continue
            if pause_before_upload():
                return
            current_id = model_id
            artifact = Path(item["artifact_path"])
            digest_field = _image_digest_field(artifact)
            uploaded, edit_sent = pending[model_id]
            if model_id in already_matches:
                receipt = already_matches[model_id]
                repo.set_execution_item(execution_id, model_id, "verified", before=item["before"],
                    after={**receipt, "icon": receipt["attachment_id"], digest_field: item["sha256"]})
                continue
            if uploaded is None:
                live = _identity(client, current_id, item["futbin_id"], retry=True)
                if live["icon"] != item["before"]["icon"]:
                    raise StateError("IMAGE_MODEL_CHANGED")
                if pause_before_upload():
                    return
                repo.set_execution(execution_id, "running", "image_upload_intent", {"model_id": current_id, "sha256": item["sha256"]})
                uploaded = upload_image(client, artifact)
                repo.set_execution_item(execution_id, current_id, "dispatch_intent", before=item["before"], after=uploaded)
                repo.set_execution(execution_id, "running", "image_attachment_readback", {"model_id": current_id, **uploaded})
            if not edit_sent and should_stop and should_stop():
                raise StateError("IMAGE_STOPPED_AFTER_UPLOAD")
            readback = _identity(client, current_id, item["futbin_id"], retry=True)
            if not edit_sent and str(readback["icon"]) != str(uploaded["attachment_id"]):
                if readback["icon"] != item["before"]["icon"]:
                    raise StateError("IMAGE_MODEL_CHANGED")
                if should_stop and should_stop():
                    raise StateError("IMAGE_STOPPED_AFTER_UPLOAD")
                repo.set_execution(execution_id, "running", "image_edit_intent", {"model_id": current_id, **uploaded})
                edit_model_icon(client, current_id, uploaded["attachment_id"])
                readback = _identity(client, current_id, item["futbin_id"], retry=True)
            if str(readback["icon"]) != str(uploaded["attachment_id"]):
                raise StateError("IMAGE_READBACK_INCOMPLETE")
            repo.set_execution_item(execution_id, current_id, "verified", before=item["before"],
                                    after={"icon": readback["icon"], digest_field: item["sha256"], **uploaded})
        repo.set_execution(execution_id, "completed_readback", "done", {"images_verified": len(plan["items"])}, release_scope=True)
    except ImageUploadNotStarted as exc:
        if current_id is not None:
            repo.set_execution_item(execution_id, current_id, "not_started", after={"error_code": str(exc)})
        status = "needs_reconcile" if resume else "failed"
        repo.set_execution(execution_id, status, "image_not_started", {"error_code": str(exc)}, release_scope=not resume)
        raise
    except Exception as exc:
        detail = {"error_type": type(exc).__name__}
        if isinstance(exc, ImageUploadError):
            detail.update(error_code=str(exc), **(exc.diagnostic or {}))
        elif isinstance(exc, StateError) and re.fullmatch(r"IMAGE_[A-Z_]+", str(exc)):
            detail["error_code"] = str(exc)
        if current_id is not None:
            repo.set_execution_item(execution_id, current_id, "unknown", after={**(uploaded or {}), **detail})
        repo.set_execution(execution_id, "needs_reconcile", "image_unknown", detail)
        raise
