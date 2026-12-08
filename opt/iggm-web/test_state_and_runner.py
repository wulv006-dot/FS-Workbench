import importlib
import queue
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import db
import runner


class DrainQueue(queue.Queue):
    """End the normally infinite worker after it consumes the test jobs."""
    def get(self):
        try:
            return super().get(block=False)
        except queue.Empty:
            raise SystemExit from None


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.use_patch(db, DATA_DIR=folder.name, DB_PATH=str(self.path / "test.db"),
                       EXPORT_DIR=str(self.path / "exports"))
        self.use_patch(runner, _tasks={}, _q=DrainQueue(), _state_version=0)
        start = patch.object(runner, "_ensure_worker")
        start.start()
        self.addCleanup(start.stop)
        self.app = importlib.import_module("app")
        self.use_patch(self.app, ACCESS_CODE="", _state_version=None)
        db.init_db()
        self.client = self.app.app.test_client()

    def use_patch(self, module, **values):
        p = patch.multiple(module, **values)
        p.start()
        self.addCleanup(p.stop)

    def submit(self):
        return runner.submit("https://www.iggm.com/example", ["category"], site="iggm")

    def test_worker_marks_interrupted_task_and_runs_next_one(self):
        first, second = self.submit(), self.submit()
        original = runner._sync

        def sync(task):
            if task["id"] == first and task["status"] == "running":
                raise OSError("transient write failure")
            original(task)

        with patch.object(runner, "_sync", side_effect=sync), \
             patch.object(runner.sites, "scrape", return_value=[{"title": "fixture"}]), \
             patch.object(runner.time, "sleep") as sleep, \
             self.assertLogs("runner", level="ERROR") as logs:
            with self.assertRaises(SystemExit):
                runner._worker()
        self.assertEqual(runner._q.unfinished_tasks, 0)
        self.assertIn("transient write failure", "\n".join(logs.output))
        sleep.assert_called_once()
        self.assertEqual(db.get_task(first)["status"], "failed")
        self.assertEqual(db.get_task(second)["status"], "done")
        self.assertEqual(db.get_task(second)["rows"], 1)

    def test_finished_cache_is_bounded_and_old_exports_survive_restart(self):
        csv_path = Path(db.EXPORT_DIR) / "saved.csv"
        csv_path.write_bytes(b"title\nfixture\n")
        active = self.submit()
        finished = []
        for _ in range(52):
            tid = self.submit()
            with runner._task_lock:
                runner._finish(runner._tasks[tid], status="done", file=csv_path.name, rows=1)
            finished.append(tid)
        self.assertEqual(set(runner._tasks), {active, *finished[-50:]})
        self.assertEqual(runner.get(finished[0])["file"], csv_path.name)
        self.assert_csv_routes(finished[0])
        with patch.object(runner, "_tasks", {}):
            self.assert_csv_routes(finished[-1])

    def assert_csv_routes(self, task_id):
        preview = self.client.get(f"/api/preview/{task_id}")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.json["rows"], [["fixture"]])
        response = self.client.get(f"/download/{task_id}")
        try:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data, b"title\nfixture\n")
        finally:
            response.close()

    def test_state_payload_is_reused_and_invalidated_by_task_mutations(self):
        with patch.object(db, "list_tasks", wraps=db.list_tasks) as history:
            first = self.client.get("/api/state")
            etag = first.headers["ETag"]
            self.assertEqual(first.headers["Cache-Control"], "private, no-cache")
            unchanged = self.client.get("/api/state", headers={"If-None-Match": "W/" + etag})
            self.assertEqual((unchanged.status_code, unchanged.data), (304, b""))
            self.assertEqual(self.client.get("/api/state").data, first.data)
            self.assertEqual(history.call_count, 1)

            tid = self.submit()
            changed = self.client.get("/api/state", headers={"If-None-Match": etag})
            self.assertEqual(changed.status_code, 200)
            self.assertNotEqual(changed.headers["ETag"], etag)
            self.assertEqual(changed.json["active"][0]["id"], tid)
            self.assertEqual(changed.json["queue_len"], 1)
            self.assertTrue(runner.cancel(tid)[0])
            cancelled = self.client.get("/api/state", headers={
                "If-None-Match": changed.headers["ETag"]})
            self.assertEqual(cancelled.status_code, 200)
            self.assertEqual(cancelled.json["queue_len"], 0)
            self.assertEqual(cancelled.json["history"][0]["status"], "cancelled")
            self.assertEqual(history.call_count, 3)

    def test_init_enables_wal_with_connection_local_settings(self):
        conn = db.connect()
        try:
            self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 1)
            self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 5000)
        finally:
            conn.close()
