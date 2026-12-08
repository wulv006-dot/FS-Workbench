"""Offline regressions for the cloud API read path and HTTP framing."""
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import http.client
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from threading import Barrier, Event, Thread
from types import ModuleType
import unittest
from unittest.mock import patch
import uuid


SOURCE = Path(__file__).resolve().parents[1] / "source"
SUPPORT = SOURCE.parents[3] / "fc27_cloud_browser"
spec = importlib.util.spec_from_file_location("wave1_cloud_api", SOURCE / "fc27_cloud_api.py")
api = importlib.util.module_from_spec(spec)
sys.path[:0] = [str(SOURCE), str(SUPPORT)]
# The release uses the already-installed local collection module only on its own routes.
with patch.dict(sys.modules, {"local_collection": ModuleType("local_collection")}):
    spec.loader.exec_module(api)

from fc_pricing_v3.ledger import Ledger
from fc_pricing_v3.order_close import ledger_operation_status, ledger_operation_statuses


class CloudApiReadTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        for change in (patch.object(api, "ROOT", self.root),
                       patch.object(api, "_terminal_executions", set()),
                       patch.object(api, "_job_cache", {})):
            change.start()
            self.addCleanup(change.stop)

    def write(self, folder, name, value):
        path = self.root / folder / (name + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def test_health_parallel_probes_and_only_reads_to_newest_ready_run(self):
        paths = []
        for index in range(18):
            ident = str(uuid.UUID(int=index))
            path = self.write("runs", ident, dict(run_id=ident, created_at=str(index),
                                  status="failed" if index == 17 else "ready_for_quote"))
            os.utime(path, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000 + index * 100))
            paths.append(path)

        barrier = Barrier(4)
        requests = []
        def open_probe(request, *, timeout):
            url = request.full_url if hasattr(request, "full_url") else request
            requests.append((url, timeout))
            barrier.wait(timeout=4)
            payload = {"version": {"Browser": "Chrome"}, "index": {"code": 1, "data": {
                "adminInfo": {"username": "wulvapi"}}}, "health": {"ready": True},
                "json": [{"type": "page"}, {"type": "worker"}]}
            return io.BytesIO(json.dumps(payload[url.rsplit("/", 1)[1]]).encode())

        with patch.object(api.urllib.request, "urlopen", side_effect=open_probe), \
                patch.object(api, "read_json", wraps=api.read_json) as read:
            result = api.health()
        self.assertCountEqual(requests, [(url, timeout) for _, url, timeout in api.HEALTH_PROBES])
        self.assertEqual([call.args[0] for call in read.call_args_list], paths[-1:-3:-1])
        self.assertEqual((result["last_run"]["created_at"], result["last_successful_run"]), ("17", "16"))
        self.assertEqual((result["browser"], result["admin_identity"], result["order_session"], result["tab_count"]),
                         ("ok", "ok", "ok", 1))

    def test_terminal_audits_are_pruned_and_changed_audit_is_rechecked(self):
        first = self.write("executions", "first", {"status": "CONFIRMED"})
        removed = self.write("executions", "removed", {"status": "FAILED_BEFORE_WRITE"})
        self.write("executions", "legacy", {"status": "PARTIAL"})
        with patch.object(api, "read_json", wraps=api.read_json) as read:
            self.assertEqual(api._incomplete_executions(), 1)
            self.assertEqual(read.call_count, 3)
            read.reset_mock()
            self.assertEqual(api._incomplete_executions(), 1)
            self.assertEqual([call.args[0].stem for call in read.call_args_list], ["legacy"])
            removed.unlink()
            os.replace(self.write("executions", "replacement", {"status": "RUNNING"}), first)
            self.assertEqual(api._incomplete_executions(), 2)
            self.assertFalse(api._terminal_executions)

    def test_monitor_shares_single_jobs_scan_and_reuses_metadata(self):
        stamp = datetime.now(timezone.utc).isoformat()
        self.write("monitor", "storefront", {"rows": {}})
        job = self.write("jobs", "cycle", dict(job_id="cycle", kind="auto_cycle", status="ready", created_at=stamp,
                         request={"policy_revision": 1}, public_page_readback={"status": "matched"},
                         cache_refresh={"status": "refreshed"}))
        player = self.write("jobs", "player", dict(job_id="player", kind="player_sync", status="ready",
                            created_at=stamp))
        policy = dict(system_enabled=True, mode="auto", interval_minutes=60, revision=1, platforms=["PC"])
        with patch.object(api, "load_policy", return_value=policy), \
                patch.object(api, "load_player_sync_policy", return_value={"enabled": True}), \
                patch.object(api, "player_sync_gate", side_effect=lambda load_records, **_: "ready" if load_records("jobs") else "missing"), \
                patch.object(api.subprocess, "run", return_value=api.subprocess.CompletedProcess([], 0, stdout="active")), \
                patch.object(api, "health", return_value={"api": "ok"}), \
                patch.object(api.os, "scandir", wraps=os.scandir) as scan, \
                patch.object(api, "read_json", wraps=api.read_json) as read:
            view = api.monitor_view()
            self.assertEqual(view["page_readback"]["run_id"], "cycle")
            self.assertEqual(view["cache_refresh"]["status"], "refreshed")
            self.assertEqual(view["player_sync"]["last_job"]["job_id"], "player")
            self.assertEqual(view["automation"]["schedule"]["last_job_id"], "cycle")
            self.assertEqual(Counter(call.args[0] for call in scan.call_args_list)[self.root / "jobs"], 1)
            self.assertEqual(Counter(call.args[0] for call in read.call_args_list)[job], 1)
            read.reset_mock()
            api.monitor_view()
            self.assertFalse({job, player} & {call.args[0] for call in read.call_args_list})
            player.unlink()
            self.assertIsNone(api.monitor_view()["player_sync"]["last_job"])
            self.assertEqual({key[0] for key in api._job_cache}, {"cycle.json"})

    def test_probe_exception_does_not_cache_a_partial_health_response(self):
        def open_probe(request, *, timeout):
            if str(request).endswith("/health"):
                raise OSError("unavailable")
            return io.BytesIO(b"[]") if isinstance(request, str) else io.BytesIO(b"{}")

        views = api.ReadViews()
        with patch.object(api.urllib.request, "urlopen", side_effect=open_probe) as probe:
            self.assertEqual(views.read("health", api.health)["order_session"], "missing")
            self.assertEqual(views.read("health", api.health)["order_session"], "missing")
            self.assertEqual(probe.call_count, 8)

    def test_batch_reads_one_connection_with_exact_original_proof(self):
        ledger = Ledger(self.root / "v3/control.sqlite3")
        ids = [f"op-{i}" for i in range(617)]
        proof = {"reason": "order_write_confirmed_admin_price_matched"}
        with ledger.transaction() as conn:
            for i, ident in enumerate(ids[:-1]):
                ledger.put("operations", ident, dict(operation_id=ident, order_close=proof if i % 2 else None,
                           status="UNKNOWN" if i % 3 == 0 else "COMPLETED"), conn)

        batches = []
        class InstrumentedConnection(sqlite3.Connection):
            def execute(self, sql, params=()):
                if sql.startswith("SELECT id, body"):
                    batches.append(len(params))
                return super().execute(sql, params)

        real_connect = sqlite3.connect
        protected = set(ids[::2] + ids[3::7])
        with ledger.connect() as keeper:
            keeper.execute("SELECT 1 FROM metadata").fetchone()
            with patch.object(sqlite3, "connect", side_effect=lambda *args, **kwargs:
                              real_connect(*args, factory=InstrumentedConnection, **kwargs)) as connect:
                actual = ledger_operation_statuses(ids, root=self.root, require_order_admin_close=protected)
            self.assertEqual(connect.call_count, 1)
            self.assertEqual(batches, [500, 117])
            self.assertEqual(actual, {ident: ledger_operation_status(ident, root=self.root,
                require_order_admin_close=ident in protected) for ident in ids})
        self.assertIsNone(actual[ids[-1]])
        self.assertIsNone(actual["op-2"])
        self.assertEqual(actual["op-5"], "COMPLETED")


class CloudApiHttpTest(unittest.TestCase):
    def test_singleflight_expiry_and_failed_payloads(self):
        cache = api.ReadViews()
        joined = Event()
        entered = Event()
        calls = []
        class ObservedFuture(Future):
            def result(self):
                joined.set()
                return super().result(timeout=4)

        def load():
            calls.append(len(calls) + 1)
            entered.set()
            self.assertTrue(joined.wait(4))
            return calls[-1]

        with patch.object(api, "Future", ObservedFuture), ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(cache.read, "health", load)
            self.assertTrue(entered.wait(4))
            second = workers.submit(cache.read, "health", load)
            self.assertEqual([first.result(4), second.result(4)], [1, 1])
        self.assertEqual(cache.read("health", load), 1)
        self.assertEqual(calls, [1])
        with patch.object(api.time, "monotonic", return_value=cache.values["health"][0] + 0.01):
            self.assertEqual(cache.read("health", load), 2)

        def partial():
            api._skip_read_cache()
            return "partial"

        def failed():
            raise OSError("denied")

        self.assertEqual(cache.read("monitor", partial), "partial")
        with self.assertRaises(OSError):
            cache.read("monitor", failed)
        self.assertEqual(cache.read("monitor", lambda: "recovered"), "recovered")

    def test_http11_keepalive_head_and_invalidation_on_post(self):
        timeouts = []
        class Handler(api.Handler):
            def setup(self):
                super().setup()
                timeouts.append(self.connection.gettimeout())

        count = Counter()
        def health():
            count["health"] += 1
            return {"status": "正常", "version": count["health"]}

        with api.CloudHTTPServer(("127.0.0.1", 0), Handler) as server, patch.object(api, "health", health), \
                patch.object(api, "monitor_view", return_value={"generated_at": "synthetic"}) as monitor, \
                patch.object(api, "player_sync_view", return_value={"enabled": True}), \
                patch.object(api, "save_player_sync_policy", return_value={"enabled": True}) as save:
            self.assertEqual(server.request_queue_size, 128)
            self.assertTrue(server.daemon_threads)
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
            thread.start()
            try:
                with closing(http.client.HTTPConnection(*server.server_address, timeout=4)) as conn:
                    def request(method, path="/health", body=None, actor="wulv"):
                        conn.request(method, path, body=body, headers={"X-Authenticated-User": actor,
                            "X-Forwarded-Proto": "https", "Content-Type": "application/json"})
                        reply = conn.getresponse()
                        return reply, reply.read()

                    reply, body = request("GET")
                    self.assertEqual(reply.version, 11)
                    self.assertEqual(int(reply.getheader("Content-Length")), len(body))
                    first_socket = conn.sock
                    self.assertEqual(request("GET")[1], body)
                    self.assertIs(conn.sock, first_socket)
                    self.assertEqual(count["health"], 1)
                    self.assertEqual(request("HEAD")[1], b"")
                    self.assertIs(conn.sock, first_socket)
                    request("GET", "/monitor")
                    request("GET", "/monitor")
                    self.assertEqual(monitor.call_count, 1)

                    reply, _ = request("POST", "/player-sync", b'{"enabled":true,"expected_revision":4}')
                    self.assertEqual(reply.status, 200)
                    save.assert_called_once_with(True, "wulv", 4)
                    self.assertEqual(json.loads(request("GET")[1])["version"], 3)
                    request("GET", "/monitor")
                    self.assertEqual(monitor.call_count, 2)

                    # The rejected POST returns before reading its payload.
                    reply, _ = request("POST", body=b"unused", actor="")
                    self.assertEqual(reply.status, 401)
                    self.assertEqual(reply.getheader("Connection"), "close")
                    self.assertIsNone(conn.sock)
                    self.assertEqual(json.loads(request("GET")[1])["version"], 4)
                    request("GET", "/monitor")
                    self.assertEqual(monitor.call_count, 3)
                self.assertTrue(timeouts)
                self.assertEqual(set(timeouts), {45.0})
            finally:
                server.shutdown()
                thread.join(4)

    def test_pre_mutation_load_cannot_repopulate_the_cache(self):
        cache = api.ReadViews()
        started, finish = Event(), Event()
        def stale():
            started.set()
            self.assertTrue(finish.wait(4))
            return "before"

        with ThreadPoolExecutor(max_workers=1) as workers:
            request = workers.submit(cache.read, "monitor", stale)
            self.assertTrue(started.wait(4))
            cache.mutation(1)
            self.assertEqual(cache.read("monitor", lambda: "during"), "during")
            cache.mutation(-1)
            self.assertEqual(cache.read("monitor", lambda: "after"), "after")
            finish.set()
            self.assertEqual(request.result(4), "before")
        self.assertEqual(cache.read("monitor", lambda: "would reload"), "after")
