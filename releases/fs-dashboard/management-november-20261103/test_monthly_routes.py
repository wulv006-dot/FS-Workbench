"""Exercise the shipped locations with isolated Nginx and Unix sockets on Linux."""
import http.client
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest


LOCATIONS = Path(__file__).with_name('monthly-reviews.locations.conf')
BASE = '/dashboard/management/monthly-reviews/'


class UnixHTTP(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__('localhost', timeout=3)
        self.path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


@unittest.skipUnless(os.name == 'posix' and shutil.which('nginx'), 'requires Linux Nginx')
class MonthlyRoutes(unittest.TestCase):
    def test_authority_and_month_files(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            root.chmod(0o755)
            month = root / '2026-11.json'
            month.write_text('{"month":"2026-11"}')
            month.chmod(0o644)
            locations = LOCATIONS.read_text().replace(
                '/var/lib/fs-boss-workspaces/management-v2/monthly/', work + '/'
            ).replace('http://127.0.0.1:8895/', 'http://fixture/')
            # Only the two sockets below are bound. All data and the viewer are fixtures.
            (root / 'nginx.conf').write_text('''
daemon off;
master_process off;
error_log stderr;
pid nginx.pid;
events {}
http {
    access_log off;
    upstream fixture { server unix:WORK/permission.sock; }
    server {
        listen unix:WORK/permission.sock;
        location = /management-config/api/history {
            if ($http_x_fixture_status = 403) { return 403; }
            if ($http_x_fixture_status != 200) { return 401; }
            return 200 "[]";
        }
    }
    server {
        listen unix:WORK/test.sock;
        location ^~ /dashboard/management/ { return 404; }
        LOCATIONS
    }
}
'''.replace('WORK', work).replace('LOCATIONS', locations))
            cmd = ['nginx', '-p', work + '/', '-c', str(root / 'nginx.conf')]
            subprocess.run(cmd + ['-t'], check=True, capture_output=True)
            nginx = subprocess.Popen(cmd, stderr=subprocess.PIPE)
            try:
                for _ in range(100):
                    if (root / 'test.sock').exists():
                        break
                    if nginx.poll() is not None:
                        self.fail(nginx.stderr.read().decode())
                    time.sleep(0.02)

                def request(path, status, method='GET'):
                    connection = UnixHTTP(root / 'test.sock')
                    try:
                        connection.request(method, path, headers={'X-Fixture-Status': str(status)})
                        response = connection.getresponse()
                        return response.status, response.read()
                    finally:
                        connection.close()

                self.assertEqual(request(BASE + month.name, 200), (200, month.read_bytes()))
                self.assertEqual(request(BASE + month.name, 200, 'HEAD'), (200, b''))
                for status in (401, 403):
                    self.assertEqual(request(BASE + month.name, status)[0], status)
                self.assertEqual(request(BASE + month.name, 200, 'POST')[0], 405)
                for path in (BASE, BASE + '2026-12.json', BASE + '2026-13.json',
                             BASE + 'nginx.conf', '/__management_monthly_review_access'):
                    self.assertEqual(request(path, 200)[0], 404, path)
            finally:
                nginx.terminate()
                nginx.communicate(timeout=5)


if __name__ == '__main__':
    unittest.main()
