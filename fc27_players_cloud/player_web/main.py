"""单进程 WSGI 工作台。仅从本机反代进入，门禁身份由可信 Nginx 覆写。"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit
from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server
from socketserver import ThreadingMixIn

from 球员维护工具.admin_adapter import AdminAdapter, build_existing_model_map
from 球员维护工具.admin_client import AdminAuthError
from 球员维护工具.existing_model_domain import normalize_model_rows

from .client_factory import admin_client
from .collection import collect_only, collection_lock
from .existing_action_service import execute_existing_action, prepare_existing_action, prepare_unlist_preview
from .model_service import export_selected_futbin_ids, intersect_database_properties, query_models, refresh_models
from .new_card_service import (execute_confirmed_plan, prepare_plan,
                               verify_manual_new_card_scope, verify_source_policy)
from .repository import Repository, StateError, now
from .settings import Settings
from .shared_session import shared_client
from .direct_model_import import _bound_plan
from .card_images import IMAGE_TYPES, MAX_INPUT_BYTES
from .model_image_service import (IMAGE_FILENAME, create_auto_batch, create_batch, preview_image,
                                  stage_auto_image, stage_image, prepare_image_plan,
                                  verify_image_plan, execute_image_plan, image_resume_items)
from .dynamic_update_service import (
    export_receipt_csv,
    execute_dynamic_update_plan,
    get_dynamic_config,
    prepare_dynamic_update_plan,
    read_coins_linkage,
    run_scheduled_dynamic_update,
    save_dynamic_config,
    should_run_scheduled_update,
)


STATE_MAX_ENTRIES = 1024
STATE_SWEEP_INTERVAL = 300
SESSION_LIFETIME = 28800
SESSION_IDLE_TIMEOUT = 1800
CHALLENGE_INTERVAL = 15
MODEL_MAP_TTL = 60


class ThreadingServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    request_queue_size = 128

    def service_actions(self) -> None:
        self.get_app()._sweep_state()

    def __init__(self, *args, **kwargs):
        self.active_requests = 0
        self.activity_lock = threading.Lock()
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        with self.activity_lock:
            self.active_requests += 1
        try:
            super().process_request(request, client_address)
        except BaseException:
            with self.activity_lock:
                self.active_requests -= 1
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            with self.activity_lock:
                self.active_requests -= 1


class QuietHandler(WSGIRequestHandler):
    timeout = 45

    def log_message(self, *args: Any) -> None:
        # 不记录 URL、Cookie、认证字段或请求体。
        return


class App:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.repository = Repository(settings.data_root / "db" / "control.sqlite3")
        # 缺库即拒绝启动，避免丢失未决账本后自动形成空状态。
        with self.repository.connection() as db:
            if db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] != "1":
                raise StateError("状态库 schema 不兼容")
            feature = db.execute("SELECT value FROM meta WHERE key='feature_parity_schema'").fetchone()
            if not feature or feature[0] != "2":
                raise StateError("功能对齐状态库未迁移；拒绝启动")
        self.repository.interrupted_jobs()
        self._csrf = OrderedDict()
        self._preauth = OrderedDict()
        self._sessions = OrderedDict()
        self._last_challenge = OrderedDict()
        self._state_lock = threading.RLock()
        self._image_stage_lock = threading.Lock()
        self._next_state_sweep = time.monotonic() + STATE_SWEEP_INTERVAL
        self._model_maps = {}
        self._model_map_lock = threading.Lock()
        self._model_map_generation = 0
        self._writer_lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fc27-players-writer")
        self._stops: dict[str, threading.Event] = {}
        self.last_activity = time.monotonic()
        self._scheduler_stop = threading.Event()
        self._scheduler_thread: threading.Thread | None = None
        if settings.dynamic_update_scheduler_enabled and settings.shared_backend_session:
            self._scheduler_thread = threading.Thread(
                target=self._scheduler_loop,
                name="fc27-players-dynamic-scheduler",
                daemon=True,
            )
            self._scheduler_thread.start()

    def stop_scheduler(self) -> None:
        self._scheduler_stop.set()
        if self._scheduler_thread and self._scheduler_thread.is_alive():
            self._scheduler_thread.join(timeout=2)

    def _scheduler_loop(self) -> None:
        while not self._scheduler_stop.wait(60):
            try:
                due, _ = should_run_scheduled_update(self.settings, self.repository)
                if not due:
                    continue
                with self._writer_lock:
                    due_again, _ = should_run_scheduled_update(self.settings, self.repository)
                    if not due_again:
                        continue
                    client = shared_client(self.settings)
                    run_scheduled_dynamic_update(self.settings, self.repository, client)
                    self._invalidate_model_maps()
            except Exception:
                # 定时调度单轮异常不影响服务常驻，下一轮继续核查。
                continue

    def can_idle_exit(self, idle_seconds: int) -> bool:
        if time.monotonic() - self.last_activity < idle_seconds:
            return False
        with self.repository.connection() as db:
            active = db.execute("SELECT 1 FROM executions WHERE status IN ('queued','running','waiting_price_lock') LIMIT 1").fetchone()
            preview = db.execute(
                "SELECT 1 FROM plans p WHERE p.status='ready' AND p.expires_at>? AND NOT EXISTS ("
                "SELECT 1 FROM audit a WHERE a.event='dynamic_update_plan_prepared' AND a.object_id=p.id"
                ") LIMIT 1", (now(),),
            ).fetchone()
        return not active and not preview

    @staticmethod
    def _json(start: Callable[..., Any], status: str, payload: Any,
              extra_headers: list[tuple[str, str]] | None = None) -> list[bytes]:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        start(status, [("Content-Type", "application/json; charset=utf-8"),
                       ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                       ("X-Content-Type-Options", "nosniff")] + (extra_headers or []))
        return [body]

    @staticmethod
    def _browser_sid(env: dict[str, Any]) -> str:
        match = re.search(r"(?:^|;\s*)FC27PLAYER_SID=([A-Za-z0-9_-]{32,64})(?:;|$)",
                          str(env.get("HTTP_COOKIE") or ""))
        return match.group(1) if match else ""

    @staticmethod
    def _bytes(start: Callable[..., Any], status: str, body: bytes, mime: str,
               extra_headers: list[tuple[str, str]] | None = None) -> list[bytes]:
        start(status, [("Content-Type", mime), ("Content-Length", str(len(body))),
                       ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff")]
              + (extra_headers or []))
        return [body]

    def _put_state(self, mapping, key, value):
        mapping[key] = value
        mapping.move_to_end(key)
        if len(mapping) > STATE_MAX_ENTRIES:
            expired, _ = mapping.popitem(last=False)
            if mapping is self._csrf:
                self._forget_browser(expired)
            elif mapping is self._sessions:
                self._model_maps.pop(expired, None)

    def _forget_browser(self, key):
        self._csrf.pop(key, None)
        self._preauth.pop(key, None)
        self._sessions.pop(key, None)
        self._last_challenge.pop(key, None)
        self._model_maps.pop(key, None)

    @staticmethod
    def _session_expired(entry, now):
        _, created, last = entry
        return now - created > SESSION_LIFETIME or now - last > SESSION_IDLE_TIMEOUT

    def _sweep_state(self):
        clock = time.monotonic()
        if clock < self._next_state_sweep:
            return
        with self._state_lock:
            self._next_state_sweep = clock + STATE_SWEEP_INTERVAL
            now = time.time()
            for key, (_, touched) in list(self._csrf.items()):
                if now - touched > SESSION_LIFETIME:
                    self._forget_browser(key)
            for key, entry in list(self._sessions.items()):
                if self._session_expired(entry, now):
                    self._sessions.pop(key)
                    self._model_maps.pop(key, None)
            for key, entry in list(self._preauth.items()):
                if now > entry[4]:
                    self._preauth.pop(key)
            for key, last in list(self._last_challenge.items()):
                if now - last >= CHALLENGE_INTERVAL:
                    self._last_challenge.pop(key)

    def _csrf_token(self, key):
        entry = self._csrf.get(key)
        if entry is not None:
            token, touched = entry
            now = time.time()
            if now - touched <= SESSION_LIFETIME:
                self._put_state(self._csrf, key, (token, now))
                return token
            self._forget_browser(key)
        return None

    def _session(self, owner: str) -> Any | None:
        with self._state_lock:
            entry = self._sessions.get(owner)
            if not entry:
                return None
            if self._session_expired(entry, time.time()):
                self._sessions.pop(owner, None)
                self._model_maps.pop(owner, None)
                return None
            return entry[0]

    def _set_session(self, key, client):
        previous = self._sessions.pop(key, None)
        if previous:
            previous[0].clear_auth()
        self._model_maps.pop(key, None)
        now = time.time()
        csrf = secrets.token_urlsafe(32)
        self._put_state(self._sessions, key, (client, now, now))
        self._put_state(self._csrf, key, (csrf, now))
        return csrf

    def _candidate_model_map(self, key, client):
        with self._model_map_lock:
            with self._state_lock:
                cached = self._model_maps.get(key)
                if cached and cached[1] is client and cached[0] > time.monotonic():
                    return cached[2]
                generation = self._model_map_generation
            adapter = AdminAdapter(client, state_root=self.settings.data_root / "admin_state" / "shared")
            model_map = build_existing_model_map(adapter.list_all_models())
            with self._state_lock:
                if generation != self._model_map_generation or self._session(key) is not client:
                    return None
                self._model_maps[key] = (time.monotonic() + MODEL_MAP_TTL, client, model_map)
            return model_map

    def _invalidate_model_maps(self):
        with self._state_lock:
            self._model_map_generation += 1
            self._model_maps.clear()

    def _post_guard(self, env: dict[str, Any], session_key: str, role: str) -> None:
        if role != "admin":
            raise PermissionError("ROLE_REQUIRED")
        if not self.settings.public_origin:
            raise PermissionError("PUBLIC_ORIGIN_REQUIRED")
        origin = env.get("HTTP_ORIGIN") or ""
        if origin != self.settings.public_origin:
            raise PermissionError("ORIGIN_MISMATCH")
        with self._state_lock:
            if not secrets.compare_digest(env.get("HTTP_X_CSRF_TOKEN") or "", self._csrf_token(session_key) or "\x00"):
                raise PermissionError("CSRF_INVALID")
            if self._session(session_key) is not None:
                client, created, _ = self._sessions[session_key]
                self._put_state(self._sessions, session_key, (client, created, time.time()))

    @staticmethod
    def _body(env: dict[str, Any]) -> dict[str, Any]:
        length = int(env.get("CONTENT_LENGTH") or 0)
        if length < 0 or length > 524288:
            raise StateError("REQUEST_TOO_LARGE")
        raw = env["wsgi.input"].read(length)
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise StateError("INVALID_BODY")
        return value

    @staticmethod
    def _plan_preview(plan: dict[str, Any]) -> dict[str, Any]:
        result = {key: value for key, value in plan.items() if key not in {"artifact_path"}}
        if plan.get("kind") == "model_images":
            result["items"] = [{key: value for key, value in item.items() if key != "artifact_path"}
                               for item in plan.get("items") or []]
        elif plan.get("kind") == "dynamic_updates":
            result["items"] = [{key: value for key, value in item.items() if key != "source_row"}
                               for item in plan.get("items") or []]
        return result

    def __call__(self, env: dict[str, Any], start: Callable[..., Any]) -> list[bytes]:
        path = env.get("PATH_INFO") or "/"
        method = env.get("REQUEST_METHOD") or "GET"
        if path == "/healthz":
            return self._json(start, "200 OK", {"status": "ok"})
        if env.get("REMOTE_ADDR") not in {"127.0.0.1", "::1"}:
            return self._json(start, "403 Forbidden", {"error": "TRUSTED_PROXY_REQUIRED"})
        owner = str(env.get("HTTP_X_FC27_USER") or "").strip()
        role = str(env.get("HTTP_X_FC27_ROLE") or "").strip()
        if not owner or role not in {"admin", "readonly"}:
            return self._json(start, "403 Forbidden", {"error": "GATE_REQUIRED"})
        self.last_activity = time.monotonic()
        sid = self._browser_sid(env)
        session_key = owner + ":" + sid if sid else ""
        if path != "/api/bootstrap" and path not in {"/", "/index.html", "/models.html", "/updates.html", "/app.css", "/app.js", "/images.js", "/updates.js"}:
            with self._state_lock:
                known_session = bool(session_key and self._csrf_token(session_key))
            if not known_session:
                return self._json(start, "403 Forbidden", {"error": "BROWSER_SESSION_REQUIRED"})
        try:
            if method == "GET" and path in {"/", "/index.html", "/models.html", "/updates.html", "/app.css", "/app.js", "/images.js", "/updates.js"}:
                filename = "index.html" if path == "/" else path.lstrip("/")
                mime = ("text/html; charset=utf-8" if filename.endswith(".html") else
                        "text/css; charset=utf-8" if filename.endswith(".css") else
                        "application/javascript; charset=utf-8")
                body = (Path(__file__).parent / "static" / filename).read_bytes()
                return self._bytes(start, "200 OK", body, mime)
            if method == "GET" and path == "/api/bootstrap":
                with self._state_lock:
                    cookie_headers: list[tuple[str, str]] = []
                    csrf = self._csrf_token(session_key)
                    if not csrf:
                        sid = secrets.token_urlsafe(32)
                        session_key = owner + ":" + sid
                        cookie_headers = [("Set-Cookie", "FC27PLAYER_SID=" + sid + "; Path=" +
                                           self.settings.root_path + "/; Secure; HttpOnly; SameSite=Strict")]
                        csrf = secrets.token_urlsafe(32)
                        self._put_state(self._csrf, session_key, (csrf, time.time()))
                return self._json(start, "200 OK", {
                    "owner": owner, "role": role, "csrf": csrf, "root_path": self.settings.root_path,
                    "shared_backend_session": self.settings.shared_backend_session,
                    "backend_authenticated": self._session(session_key) is not None,
                    "write_enabled": self.settings.write_enabled,
                    "new_card_write_enabled": self.settings.new_card_write_enabled,
                    "model_image_write_enabled": self.settings.model_image_write_enabled,
                    "existing_recommend_write_enabled": self.settings.existing_action_write_enabled("recommend_enable"),
                    "existing_add_tags_write_enabled": self.settings.existing_action_write_enabled("add_tags"),
                    "dynamic_updates_write_enabled": self.settings.can_write_dynamic_updates,
                }, cookie_headers)
            if method == "GET" and path == "/api/status":
                return self._json(start, "200 OK", {
                    "latest_collection": self.repository.latest_collection(),
                    "last_successful_collection": self.repository.last_successful_collection(),
                    "latest_model_snapshot": self.repository.latest_model_snapshot(owner),
                    "jobs": self.repository.status_counts(),
                    "collector_enabled": self.settings.collector_enabled,
                    "write_enabled": self.settings.write_enabled,
                    "new_card_write_enabled": self.settings.new_card_write_enabled,
                    "model_image_write_enabled": self.settings.model_image_write_enabled,
                    "existing_recommend_write_enabled": self.settings.existing_action_write_enabled("recommend_enable"),
                    "existing_add_tags_write_enabled": self.settings.existing_action_write_enabled("add_tags"),
                    "dynamic_updates_write_enabled": self.settings.can_write_dynamic_updates,
                    "source_transport": self.settings.source_transport,
                    "source_freshness": "unknown",
                    "backend_authenticated": self._session(session_key) is not None,
                })
            if method == "GET" and path == "/api/updates/overview":
                config = get_dynamic_config(self.settings, self.repository)
                plan = self.repository.latest_dynamic_update_plan(owner) if role == "admin" else None
                if plan and plan.get("config_revision") != config["revision"]:
                    plan = None
                return self._json(start, "200 OK", {
                    "config": config,
                    "latest_plan": self._plan_preview(plan) if plan else None,
                    "linkage": read_coins_linkage(self.settings),
                    "receipts": self.repository.list_dynamic_update_receipts(limit=20),
                    "dynamic_updates_write_enabled": self.settings.can_write_dynamic_updates,
                    "scheduler_enabled": self.settings.dynamic_update_scheduler_enabled,
                })
            if method == "GET" and path == "/api/updates/receipts":
                return self._json(start, "200 OK", {
                    "items": self.repository.list_dynamic_update_receipts(limit=30),
                })
            receipt_csv = re.fullmatch(r"/api/updates/receipts/([0-9a-f]{32})/export\.csv", path)
            if method == "GET" and receipt_csv:
                receipt = self.repository.get_dynamic_update_receipt(receipt_csv[1])
                content = export_receipt_csv(receipt)
                return self._bytes(
                    start, "200 OK", content, "text/csv; charset=utf-8",
                    [("Content-Disposition", f'attachment; filename="fc27_dynamic_update_{receipt_csv[1][:8]}.csv"')],
                )
            receipt_detail = re.fullmatch(r"/api/updates/receipts/([0-9a-f]{32})", path)
            if method == "GET" and receipt_detail:
                return self._json(start, "200 OK", self.repository.get_dynamic_update_receipt(receipt_detail[1]))
            if method == "GET" and path == "/api/candidates":
                query = parse_qs(env.get("QUERY_STRING") or "")
                collection_id = (query.get("collection_id") or [None])[0]
                if not collection_id:
                    latest = self.repository.last_successful_collection()
                    collection_id = latest["id"] if latest else None
                rows = self.repository.candidates(collection_id)
                collection = self.repository.get_collection(collection_id) if collection_id else None
                model_map: dict[str, int] | None = None
                client = self._session(session_key)
                if client is not None:
                    try:
                        model_map = self._candidate_model_map(session_key, client)
                    except Exception:
                        model_map = None
                safe_rows = []
                for row in rows:
                    item = dict(row)
                    key = str(item["futbin_id"])
                    item["backend_status"] = ("backend_unchecked" if model_map is None
                                              else "existing" if key in model_map else "new")
                    if model_map is not None and key in model_map:
                        item["model_id"] = model_map[key]
                    safe_rows.append(item)
                return self._json(start, "200 OK", {"items": safe_rows, "total": len(safe_rows),
                                                     "collection": collection})
            if method == "GET" and path == "/api/models":
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                query = parse_qs(env.get("QUERY_STRING") or "")
                snapshot_id = (query.get("snapshot_id") or [""])[0]
                if not snapshot_id:
                    latest = self.repository.latest_model_snapshot(owner)
                    snapshot_id = latest["snapshot_id"] if latest else ""
                if not snapshot_id:
                    raise StateError("MODEL_SNAPSHOT_REQUIRED")
                criteria = {key: query[key][0] for key in ("is_rec", "tag_id", "tag_name", "keyword", "status")
                            if key in query and query[key][0] != ""}
                return self._json(start, "200 OK", query_models(
                    self.repository, owner, snapshot_id, criteria,
                    page=int((query.get("page") or ["1"])[0]),
                    per_page=int((query.get("per_page") or ["20"])[0]),
                ))
            if method == "GET" and path == "/api/tags":
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                rows = client.list_tags(gid=1327, cid=9627)
                return self._json(start, "200 OK", {"items": [
                    {"id": row.get("id"), "name": row.get("name")} for row in rows
                ]})
            if method == "GET" and path.startswith("/api/auth/challenge/") and path.endswith("/image"):
                challenge_id = path.split("/")[4]
                with self._state_lock:
                    entry = self._preauth.get(session_key)
                if not entry or entry[0] != challenge_id or time.time() > entry[4]:
                    raise StateError("CHALLENGE_EXPIRED")
                return self._bytes(start, "200 OK", entry[2], entry[3])
            if method == "GET" and path.startswith("/api/plans/"):
                return self._json(start, "200 OK", self._plan_preview(
                    self.repository.get_plan(path.rsplit("/", 1)[-1], owner)
                ))
            if method == "GET" and path.startswith("/api/jobs/"):
                job = self.repository.get_execution(path.rsplit("/", 1)[-1], owner)
                resumable = image_resume = False
                try:
                    plan = self.repository.get_plan(job["plan_id"], owner)
                    if plan.get("kind") == "model_images":
                        if (job["status"] == "needs_reconcile" and self.settings.model_image_write_enabled
                                and not (self.settings.data_root / "STOP_WRITES").exists()):
                            image_resume_items(job, plan)
                            resumable = image_resume = True
                    else:
                        _bound_plan(self.repository, job["id"], self._direct_resume_plan(job))
                        resumable = job["status"] in {"waiting_price_lock", "needs_reconcile", "partial_readback"}
                except (StateError, OSError, ValueError, KeyError):
                    pass
                events = [{**event, "detail": {key: value for key, value in event["detail"].items()
                                               if key != "direct_plan"}} for event in job["events"]]
                return self._json(start, "200 OK", {**job, "events": events, "can_resume": resumable, "image_resume": image_resume})
            if method == "GET" and path == "/api/jobs":
                return self._json(start, "200 OK", {"items": self.repository.list_executions(owner)})
            preview = re.fullmatch(r"/api/image-batches/([0-9a-f]{32})/preview/([1-9][0-9]*)", path)
            if method == "GET" and preview:
                if role != "admin":
                    raise PermissionError("ROLE_REQUIRED")
                if self._session(session_key) is None:
                    raise StateError("AUTH_REQUIRED")
                content, mime = preview_image(self.settings, owner, preview[1], int(preview[2]))
                return self._bytes(start, "200 OK", content, mime)
            if method != "POST":
                return self._json(start, "404 Not Found", {"error": "NOT_FOUND"})
            self._post_guard(env, session_key, role)
            if path == "/api/collections":
                body = self._body(env)
                if set(body) - {"days_new"}:
                    raise StateError("查询参数不在白名单")
                days = body.get("days_new", self.settings.lookback_days)
                return self._json(start, "200 OK", collect_only(self.settings, self.repository,
                                                                  days_new=days))
            if path == "/api/models/refresh":
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                self._invalidate_model_maps()
                return self._json(start, "200 OK", refresh_models(
                    self.settings, self.repository, client, owner))
            if path == "/api/models/intersect":
                if self._session(session_key) is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                return self._json(start, "200 OK", intersect_database_properties(
                    self.settings, self.repository, owner, str(body.get("snapshot_id") or ""),
                    body.get("criteria") or {},
                ))
            if path == "/api/models/export":
                if self._session(session_key) is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                content = export_selected_futbin_ids(
                    self.repository, owner, str(body.get("snapshot_id") or ""),
                    body.get("selected_model_ids") or [],
                )
                self.repository.audit(owner, "futbin_txt_export", str(body.get("snapshot_id") or ""),
                                      {"count": len(content.splitlines())})
                return self._bytes(start, "200 OK", content, "text/plain; charset=utf-8",
                                   [("Content-Disposition", 'attachment; filename="fc27_selected_futbin_ids.txt"')])
            if path == "/api/auth/shared":
                if not self.settings.shared_backend_session:
                    raise StateError("FS_SHARED_SESSION_DISABLED")
                client = shared_client(self.settings)
                with self._state_lock:
                    csrf = self._set_session(session_key, client)
                self.repository.audit(owner, "backend_login", "", {"status": "success", "method": "fs_shared"})
                return self._json(start, "200 OK", {"authenticated": True, "csrf": csrf})
            if path in {"/api/auth/challenge", "/api/auth/login"} and self.settings.shared_backend_session:
                raise StateError("USE_FS_SHARED_SESSION")
            if path == "/api/auth/challenge":
                with self._state_lock:
                    if time.time() - self._last_challenge.get(session_key, 0) < CHALLENGE_INTERVAL:
                        raise StateError("CHALLENGE_RATE_LIMITED")
                    self._put_state(self._last_challenge, session_key, time.time())
                client = admin_client(self.settings)
                client.get_login_config()
                challenge_id = secrets.token_urlsafe(16)
                image, mime = client.fetch_captcha_response(challenge_id)
                with self._state_lock:
                    self._put_state(self._preauth, session_key, (challenge_id, client, image, mime, time.time() + 300))
                return self._json(start, "200 OK", {"challenge_id": challenge_id,
                                                     "image_url": "/api/auth/challenge/" + challenge_id + "/image"})
            if path == "/api/auth/login":
                body = self._body(env)
                with self._state_lock:
                    entry = self._preauth.pop(session_key, None)
                if not entry or time.time() > entry[4] or body.get("challenge_id") != entry[0]:
                    raise StateError("CHALLENGE_EXPIRED")
                client = entry[1]
                client.login(str(body.get("username") or ""), str(body.get("password") or ""),
                             str(body.get("captcha") or ""), entry[0], keep=False)
                try:
                    client.verify_identity()
                except Exception:
                    client.clear_auth()
                    raise
                with self._state_lock:
                    csrf = self._set_session(session_key, client)
                self.repository.audit(owner, "backend_login", "", {"status": "success"})
                return self._json(start, "200 OK", {"authenticated": True, "csrf": csrf})
            if path == "/api/auth/logout":
                with self._state_lock:
                    old = self._sessions.pop(session_key, None)
                    self._model_maps.pop(session_key, None)
                    if old:
                        old[0].clear_auth()
                self.repository.audit(owner, "backend_logout", "", {})
                return self._json(start, "200 OK", {"authenticated": False})
            if path == "/api/image-batches" or path.startswith("/api/image-batches/"):
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                if path == "/api/image-batches":
                    body = self._body(env)
                    return self._json(start, "200 OK", create_batch(
                        self.settings, self.repository, client, owner,
                        str(body.get("snapshot_id") or ""), body.get("files"), body.get("overwrite", False)))
                if path == "/api/image-batches/auto":
                    body = self._body(env)
                    return self._json(start, "200 OK", create_auto_batch(
                        self.settings, self.repository, client, owner, str(body.get("snapshot_id") or ""),
                        body.get("selected_model_ids"), body.get("overwrite", False)))
                auto = re.fullmatch(r"/api/image-batches/([0-9a-f]{32})/auto/([1-9][0-9]*)", path)
                if auto:
                    with self._image_stage_lock:
                        result = stage_auto_image(self.settings, client, owner, auto[1], int(auto[2]))
                    return self._json(start, "200 OK", result)
                match = re.fullmatch(r"/api/image-batches/([0-9a-f]{32})/files/(" + IMAGE_FILENAME + ")", path, re.I)
                if not match:
                    raise StateError("IMAGE_BATCH_INVALID")
                length = int(env.get("CONTENT_LENGTH") or 0)
                if not 1 <= length <= MAX_INPUT_BYTES or env.get("CONTENT_TYPE", "").split(";", 1)[0] != IMAGE_TYPES[match[4].lower()]:
                    raise StateError("INVALID_IMAGE")
                content = env["wsgi.input"].read(length)
                with self._image_stage_lock:
                    staged = stage_image(self.settings, owner, match[1], match[2], content)
                return self._json(start, "200 OK", staged)
            if path == "/api/updates/config":
                body = self._body(env)
                saved = save_dynamic_config(self.settings, self.repository, owner, body)
                return self._json(start, "200 OK", {"config": saved})
            if path == "/api/updates/plan":
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                if set(body) - {"tracked_versions", "image_refresh", "selected_model_ids"}:
                    raise StateError("DYNAMIC_CONFIG_INVALID")
                result = prepare_dynamic_update_plan(
                    self.settings, self.repository, client, owner,
                    tracked_versions=body.get("tracked_versions"),
                    image_refresh=body.get("image_refresh"),
                    selected_model_ids=body.get("selected_model_ids"),
                )
                return self._json(start, "200 OK", result)
            if path == "/api/plans/model-images":
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                return self._json(start, "200 OK", self._plan_preview(prepare_image_plan(
                    self.settings, self.repository, client, owner, str(body.get("batch_id") or ""))))
            if path == "/api/plans/new-cards":
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                plan = prepare_plan(
                    self.settings, self.repository, client, owner,
                    str(body.get("collection_id") or ""),
                    body.get("upload_futbin_ids") or [], body.get("tag_futbin_ids") or [],
                    body.get("recommend_futbin_ids") or [], body.get("selected_tag_ids") or [],
                    rating_threshold=body.get("rating_threshold", 85),
                )
                return self._json(start, "200 OK", self._plan_preview(plan))
            if path == "/api/plans/existing-actions":
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                plan = prepare_existing_action(
                    self.settings, self.repository, client, owner,
                    str(body.get("snapshot_id") or ""), body.get("selected_model_ids") or [],
                    str(body.get("action") or ""), body.get("tag_ids") or [],
                )
                return self._json(start, "200 OK", self._plan_preview(plan))
            if path == "/api/plans/unlist-preview":
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                plan = prepare_unlist_preview(
                    self.settings, self.repository, client, owner,
                    str(body.get("snapshot_id") or ""), body.get("selected_model_ids") or [],
                )
                return self._json(start, "200 OK", self._plan_preview(plan))
            if path.startswith("/api/plans/") and path.endswith("/confirm"):
                if (self.settings.data_root / "STOP_WRITES").exists():
                    raise StateError("WRITE_DISABLED")
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                if body.get("confirmed") is not True:
                    raise StateError("EXPLICIT_CONFIRMATION_REQUIRED")
                plan_id = path.split("/")[3]
                plan = self.repository.get_plan(plan_id, owner)
                can_write = self.settings.write_enabled
                if plan.get("kind") == "existing_action":
                    can_write = self.settings.existing_action_write_enabled(plan.get("action"))
                elif plan.get("kind") == "new_cards":
                    can_write = self.settings.new_card_write_enabled
                    if can_write:
                        verify_source_policy(self.settings, plan)
                        verify_manual_new_card_scope(self.settings, plan)
                elif plan.get("kind") == "model_images":
                    can_write = self.settings.model_image_write_enabled
                    if can_write and not plan.get("execution_id"):
                        verify_image_plan(self.settings, client, plan)
                elif plan.get("kind") == "dynamic_updates":
                    can_write = self.settings.can_write_dynamic_updates
                    if get_dynamic_config(self.settings, self.repository)["revision"] != plan.get("config_revision"):
                        raise StateError("DYNAMIC_CONFIG_CHANGED")
                execution_id, created = self.repository.confirm(
                    plan_id, owner, str(body.get("plan_digest") or ""),
                    write_enabled=can_write,
                )
                if created:
                    plan = self.repository.get_plan(plan_id, owner)
                    stop = threading.Event()
                    with self._state_lock:
                        self._stops[execution_id] = stop
                    self._pool.submit(self._run_job, client, execution_id, plan, stop)
                return self._json(start, "202 Accepted", {"execution_id": execution_id,
                                                           "status": "queued" if created else "existing"})
            if path.startswith("/api/jobs/") and path.endswith("/resume"):
                if (not (self.settings.new_card_write_enabled or self.settings.model_image_write_enabled)
                        or (self.settings.data_root / "STOP_WRITES").exists()):
                    raise StateError("WRITE_DISABLED")
                client = self._session(session_key)
                if client is None:
                    raise StateError("AUTH_REQUIRED")
                body = self._body(env)
                if set(body) != {"confirmed"} or body.get("confirmed") is not True:
                    raise StateError("EXPLICIT_CONFIRMATION_REQUIRED")
                execution_id = path.split("/")[3]
                job = self.repository.get_execution(execution_id, owner)
                with self._state_lock:
                    if execution_id in self._stops:
                        return self._json(start, "202 Accepted", {"execution_id": execution_id, "status": "existing"})
                plan = self.repository.get_plan(job["plan_id"], owner)
                image_resume = plan.get("kind") == "model_images"
                if image_resume:
                    if not self.settings.model_image_write_enabled:
                        raise StateError("WRITE_DISABLED")
                    if job["status"] != "needs_reconcile":
                        raise StateError("IMAGE_JOB_NOT_RESUMABLE")
                    image_resume_items(job, plan)
                else:
                    if not self.settings.new_card_write_enabled:
                        raise StateError("WRITE_DISABLED")
                    if job["status"] not in {"waiting_price_lock", "needs_reconcile", "partial_readback"}:
                        raise StateError("DIRECT_JOB_NOT_RESUMABLE")
                    plan = self._direct_resume_plan(job)
                    verify_source_policy(self.settings, plan)
                    verify_manual_new_card_scope(self.settings, plan)
                    _bound_plan(self.repository, execution_id, plan)
                resume_step = "image_resume" if image_resume else "direct_resume"
                with self._state_lock:
                    if execution_id in self._stops:
                        return self._json(start, "202 Accepted", {"execution_id": execution_id, "status": "existing"})
                    if image_resume and self.repository.get_execution(execution_id, owner) != job:
                        return self._json(start, "202 Accepted", {"execution_id": execution_id, "status": "existing"})
                    stop = threading.Event()
                    self._stops[execution_id] = stop
                    queued = False
                    try:
                        self.repository.set_execution(execution_id, "queued", resume_step + "_queued", {"same_execution": True})
                        queued = True
                        self._pool.submit(self._run_job, client, execution_id, plan, stop, image_resume)
                    except Exception as exc:
                        self._stops.pop(execution_id, None)
                        if queued:
                            self.repository.set_execution(execution_id, "needs_reconcile", resume_step + "_not_started",
                                                          {"dispatch_started": False, "error_type": type(exc).__name__})
                        raise
                return self._json(start, "202 Accepted", {"execution_id": execution_id, "status": "queued"})
            if path.startswith("/api/jobs/") and path.endswith("/stop"):
                execution_id = path.split("/")[3]
                self.repository.get_execution(execution_id, owner)
                with self._state_lock:
                    stop = self._stops.get(execution_id)
                    if stop:
                        stop.set()
                self.repository.audit(owner, "stop_requested", execution_id, {})
                return self._json(start, "200 OK", {"stop_requested": True})
            return self._json(start, "404 Not Found", {"error": "NOT_FOUND"})
        except PermissionError as exc:
            return self._json(start, "403 Forbidden", {"error": str(exc)})
        except AdminAuthError:
            return self._json(start, "409 Conflict", {"error": "BACKEND_AUTH_UNAVAILABLE"})
        except (StateError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            code = str(exc)
            # 不把任意异常文本、上游响应或用户输入返回给浏览器。
            known = {"WRITE_DISABLED", "PLAN_BLOCKED", "PLAN_STALE", "AUTH_REQUIRED",
                     "FS_SHARED_SESSION_DISABLED", "USE_FS_SHARED_SESSION",
                     "CHALLENGE_EXPIRED", "CHALLENGE_RATE_LIMITED", "COLLECTOR_DISABLED",
                     "UNRESOLVED_IMPORT", "LEGACY_UNRESOLVED", "EXPLICIT_CONFIRMATION_REQUIRED",
                     "MODEL_SNAPSHOT_REQUIRED", "INVALID_DAYS_NEW", "SOURCE_PAGE_INCOMPLETE",
                     "SOURCE_PAGE_DRIFT", "EMPTY_TAG_SET", "SOURCE_TRANSPORT_UNVERIFIED",
                     "SOURCE_CONFIG_CHANGED", "NEW_CARD_SCOPE_REQUIRED", "DIRECT_PLAN_REQUIRED",
                     "DIRECT_JOB_NOT_RESUMABLE", "DIRECT_BUSINESS_DEFAULTS_REQUIRED",
                     "DIRECT_MIGRATION_PROOF_REQUIRED", "DIRECT_ORIGIN_CHANGED", "DIRECT_PLAN_CHANGED"}
            known |= {"IMAGE_BATCH_INVALID", "IMAGE_BATCH_EXPIRED", "IMAGE_BATCH_TOO_LARGE",
                      "IMAGE_DUPLICATE_FILENAME", "IMAGE_FILE_CHANGED", "IMAGE_MODEL_CHANGED",
                      "IMAGE_MODEL_IDENTITY_CHANGED", "IMAGE_FIELD_UNKNOWN", "IMAGE_NO_MATCHES",
                      "IMAGE_JOB_NOT_RESUMABLE", "INVALID_IMAGE", "IMAGE_OUTPUT_TOO_LARGE", "IMAGE_ENCODER_UNAVAILABLE"}
            known |= {"DYNAMIC_CONFIG_INVALID", "DYNAMIC_CONFIG_CHANGED", "DYNAMIC_VERSIONS_INVALID", "DYNAMIC_VERSIONS_EMPTY",
                      "DYNAMIC_SELECTION_INVALID", "DYNAMIC_RECEIPT_NOT_FOUND", "DYNAMIC_UPDATE_ALREADY_RUNNING",
                      "PLAYER_DATABASE_UNAVAILABLE", "SOURCE_EXPORT_FAILED", "SOURCE_EXPORT_INVALID"}
            return self._json(start, "409 Conflict", {"error": code if code in known else type(exc).__name__})
        except Exception as exc:
            return self._json(start, "502 Bad Gateway", {"error": "OPERATION_FAILED",
                                                          "error_type": type(exc).__name__})

    def _direct_resume_plan(self, job: dict[str, Any]) -> dict[str, Any]:
        plan = self.repository.get_plan(job["plan_id"], job["owner"])
        if plan.get("kind") != "new_cards":
            raise StateError("DIRECT_PLAN_REQUIRED")
        if plan.get("import_mode") == "direct_json_v1":
            return plan
        for event in reversed(job["events"]):
            if event["step"] == "direct_plan_migration" and event["detail"].get("root_controlled") is True:
                derived = event["detail"].get("direct_plan")
                if isinstance(derived, dict) and derived.get("import_mode") == "direct_json_v1":
                    return derived
        raise StateError("DIRECT_PLAN_REQUIRED")

    def _run_job(self, client: Any, execution_id: str, plan: dict[str, Any], stop: threading.Event,
                 image_resume: bool = False) -> None:
        with self._writer_lock:
            try:
                if stop.is_set() and not image_resume and plan.get("import_mode") != "direct_json_v1":
                    self.repository.set_execution(execution_id, "stopped", "not_started", release_scope=True)
                    return
                lease_deadline = time.time() + 1800
                should_stop = lambda: stop.is_set() or time.time() > lease_deadline or (
                    self.settings.data_root / "STOP_WRITES").exists()
                if plan.get("kind") == "existing_action":
                    execute_existing_action(self.settings, self.repository, client,
                                            execution_id, plan, should_stop)
                elif plan.get("kind") == "new_cards":
                    execute_confirmed_plan(self.settings, self.repository, client,
                                           execution_id, plan, should_stop)
                elif plan.get("kind") == "model_images":
                    execute_image_plan(self.settings, self.repository, client,
                                       execution_id, plan, should_stop, resume=image_resume)
                elif plan.get("kind") == "dynamic_updates":
                    execute_dynamic_update_plan(self.settings, self.repository, client,
                                                execution_id, plan, should_stop, trigger="manual",
                                                recheck_source=True)
                else:
                    raise StateError("PLAN_BLOCKED")
            except Exception:
                # 写前核验也可能失败；所有未知结果保留范围锁且不自动重试。
                try:
                    current = self.repository.get_execution(execution_id, str(plan["owner"]))
                    if current["status"] in {"queued", "running"}:
                        self.repository.set_execution(execution_id, "needs_reconcile", "unknown",
                                                      {"error_type": "execution_failed"})
                except Exception:
                    pass
            finally:
                with self._state_lock:
                    self._stops.pop(execution_id, None)
                    self._invalidate_model_maps()


def serve() -> None:
    import os
    settings = Settings.from_env()
    host = os.environ.get("LISTEN_HOST", "127.0.0.1")
    port = int(os.environ.get("LISTEN_PORT", "8901"))
    idle_seconds = int(os.environ.get("IDLE_STOP_SECONDS", "0"))
    if idle_seconds and idle_seconds < 60:
        raise ValueError("IDLE_STOP_SECONDS must be zero or at least 60")
    with collection_lock(settings.data_root / "locks" / "api-instance.lock") as acquired:
        if not acquired:
            raise StateError("第二个 Players API 实例被拒绝")
        app = App(settings)
        with make_server(host, port, app, server_class=ThreadingServer, handler_class=QuietHandler) as server:
            server.timeout = 5
            while True:
                server.handle_request()
                with server.activity_lock:
                    if idle_seconds and not server.active_requests and app.can_idle_exit(idle_seconds):
                        break
        app.stop_scheduler()
        app._pool.shutdown(wait=True)


if __name__ == "__main__":
    serve()
