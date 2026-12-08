"""Legacy protected today endpoint: reads pinned cloud snapshot, never recollects."""
from copy import deepcopy
from datetime import datetime, timezone
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
import hashlib
import json
import os

ROOT = Path('/var/www/dashboard/fs-home/transactions')
SNAPSHOT_LOCK = Lock()


def file_identity(stat):
    return stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size


@lru_cache(maxsize=2)
def load_snapshot(path, identity):
    with path.open('rb') as stream:
        if file_identity(os.fstat(stream.fileno())) != identity:
            raise ValueError('snapshot_changed')
        raw = stream.read()
        if file_identity(os.fstat(stream.fileno())) != identity:
            raise ValueError('snapshot_changed')
    return hashlib.sha256(raw).hexdigest(), json.loads(raw)


def today():
    try:
        manifest = json.loads((ROOT / 'current.json').read_text())
        relative = manifest['path']
        if relative != 'snapshots/' + manifest['snapshotId'] + '/snapshot.json':
            raise ValueError('bad_path')
        path = (ROOT / relative).resolve()
        with SNAPSHOT_LOCK:
            digest, data = load_snapshot(path, file_identity(path.stat()))
        if digest != manifest['sha256']:
            raise ValueError('hash_mismatch')
        profile = data['profiles']['MMOEXP']
        attempt = json.loads((ROOT / 'attempt.json').read_text())
        stale = ((datetime.now(timezone.utc) - datetime.fromisoformat(data['generatedAt'])).total_seconds() > 7200
                 or attempt.get('status') != 'success')
        return deepcopy({'schemaVersion': 2, 'status': 'available', 'stale': stale,
                         'snapshotId': data['snapshotId'], 'date': data['date'], 'metricScope': 'ALL_WEBSITES',
                         'timezone': data['timezone'], 'currency': data['currency'], 'period': profile['period'],
                         'generatedAt': data['generatedAt'], 'source': profile['primary'], 'supplement': profile['supplement'],
                         'metrics': {k: v['value'] for k, v in profile['metrics'].items()},
                         'refreshSeconds': 7200, 'clientCheckSeconds': 60})
    except Exception:
        return {'schemaVersion': 2, 'status': 'unavailable', 'metrics': {'orders': None, 'revenueUsd': None, 'newCustomers': None}}


class TodayHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    timeout = 45

    def parse_request(self):
        if not super().parse_request():
            return False
        if (self.command not in ('GET', 'HEAD') or self.headers.get('Transfer-Encoding') is not None
                or any(length != '0' for length in self.headers.get_all('Content-Length', []))):
            self.close_connection = True
        return True

    def do_GET(self):
        if self.path == '/health':
            self.reply(200, {'ok': True, 'service': 'fs-home-readonly', 'mode': 'shared-snapshot'})
        elif self.path == '/today':
            data = today()
            self.reply(200 if data['status'] == 'available' else 503, data)
        else:
            self.reply(404, {'error': 'not_found'})

    do_HEAD = do_GET

    def do_POST(self):
        self.reply(405, {'error': 'read_only'})

    def reply(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        for name, value in [('Content-Type', 'application/json; charset=utf-8'), ('Cache-Control', 'no-store'),
                            ('Content-Length', str(len(body))), ('X-Content-Type-Options', 'nosniff')]:
            self.send_header(name, value)
        if self.close_connection and self.request_version == 'HTTP/1.1':
            self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    TodayHTTPServer(('127.0.0.1', 8930), Handler).serve_forever()
