import builtins
import http.client
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import mlb_coins_rate as rates
import mlb_server as server


class DatabaseTests(unittest.TestCase):
    def test_db_closes_and_commits_or_rolls_back(self):
        with tempfile.TemporaryDirectory() as root, patch.object(server, "HERE", root):
            with patch.object(server, "WB_WORKDIR", str(Path(root) / "wb")), \
                 patch.object(server, "RATE_DIR", str(Path(root) / "rates")):
                server.init_db()
            with server.db() as conn:
                self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 1)
                conn.execute("INSERT INTO kv(k,v) VALUES('committed','yes')")
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")
            with self.assertRaisesRegex(ValueError, "failure"):
                with server.db() as failed_conn:
                    failed_conn.execute("INSERT INTO kv(k,v) VALUES('rolled_back','no')")
                    raise ValueError("failure")
            with self.assertRaises(sqlite3.ProgrammingError):
                failed_conn.execute("SELECT 1")
            with server.db() as conn:
                self.assertEqual([tuple(r) for r in conn.execute("SELECT k,v FROM kv")],
                                 [("committed", "yes")])


class HTTPTests(unittest.TestCase):
    def test_http11_serves_bounded_file_reads_and_closes_post(self):
        class RecordingHandler(server.Handler):
            def log_message(self, *_args):
                pass

        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "files" / "fixture.zip"
            path.parent.mkdir()
            payload = bytes(range(256)) * 800
            path.write_bytes(payload)
            reads = []

            class BoundedFile:
                def __enter__(self):
                    self.stream = builtins.open(path, "rb")
                    return self

                def __exit__(self, *_args):
                    self.stream.close()

                def fileno(self):
                    return self.stream.fileno()

                def read(self, size):
                    reads.append(size)
                    if not 0 < size <= 65536:
                        raise AssertionError(f"Unbounded file read: {size}")
                    return self.stream.read(size)

            args = SimpleNamespace(root=root, no_auth=True)
            with patch.object(server, "ARGS", args), \
                 patch.object(server, "open", return_value=BoundedFile(), create=True), \
                 server.Server(("127.0.0.1", 0), RecordingHandler) as httpd:
                self.assertEqual(httpd.request_queue_size, 128)
                self.assertTrue(httpd.daemon_threads)
                self.assertEqual(RecordingHandler.timeout, 45)
                worker = threading.Thread(target=httpd.serve_forever, daemon=True)
                worker.start()
                client = http.client.HTTPConnection(*httpd.server_address, timeout=3)
                try:
                    client.request("HEAD", "/files/fixture.zip")
                    response = client.getresponse()
                    self.assertEqual((response.status, response.version), (200, 11))
                    self.assertEqual(response.getheader("Content-Length"), str(len(payload)))
                    self.assertEqual(response.read(), b"")
                    self.assertEqual(reads, [])
                    connection = client.sock
                    client.request("GET", "/files/fixture.zip")
                    response = client.getresponse()
                    self.assertEqual(response.getheader("Content-Length"), str(len(payload)))
                    self.assertEqual(response.read(), payload)
                    self.assertGreater(len(reads), 1)
                    self.assertIs(client.sock, connection)
                    client.request("GET", "/favicon.ico")
                    response = client.getresponse()
                    self.assertEqual(response.status, 204)
                    self.assertEqual(response.read(), b"")
                    client.request("POST", "/unmapped", body="{}", headers={"Content-Length": "2"})
                    response = client.getresponse()
                    self.assertEqual(response.getheader("Connection"), "close")
                    response.read()
                    self.assertIsNone(client.sock)
                finally:
                    client.close()
                    httpd.shutdown()
                    worker.join(timeout=3)


class RateTests(unittest.TestCase):
    def test_concurrent_forced_requests_join_one_subprocess(self):
        subprocess_started = threading.Event()
        follower_waiting = threading.Event()
        allow_subprocess = threading.Event()

        class ObservedFuture(Future):
            def result(self):
                follower_waiting.set()
                return super().result(timeout=3)

        def fake_run(*_args, **_kwargs):
            subprocess_started.set()
            if not allow_subprocess.wait(3):
                raise AssertionError("Follower did not join refresh")
            return SimpleNamespace(stdout=b'{"ok":true,"formula":"synthetic"}', returncode=0)

        with tempfile.TemporaryDirectory() as root:
            fixture = Path(root) / "fixture"
            fixture.touch()
            config = rates.cfg({"coins_rate": {"enabled": True, "script": str(fixture),
                                                "cred": str(fixture), "cache_dir": root}})
            with patch.object(rates.subprocess, "run", side_effect=fake_run) as spawn, \
                 patch.object(rates, "Future", ObservedFuture), \
                 patch.object(rates, "_CACHE", {"at": 0, "data": None}), \
                 patch.object(rates, "_NEG", {"at": 0, "data": None}), \
                 ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(rates.get, config, force=True)
                self.assertTrue(subprocess_started.wait(3))
                second = pool.submit(rates.get, config, force=True)
                self.assertTrue(follower_waiting.wait(3))
                allow_subprocess.set()
                self.assertTrue(first.result(timeout=3)["ok"])
                self.assertEqual(first.result(), second.result(timeout=3))
                self.assertEqual(spawn.call_count, 1)
                self.assertTrue(rates.get(config)["cached"])
                self.assertTrue(rates.get(config, force=True)["ok"])
                self.assertEqual(spawn.call_count, 2)
