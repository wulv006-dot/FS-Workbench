"""Explicit boot hook for native Handler. Import does not import/start the portal."""
from contextlib import contextmanager
import json
import os
import socketserver
import stat
import threading
import time
from pathlib import Path
import types
from urllib.parse import parse_qs, urlsplit
from runtime import build, core, HERE

BATCH_SOCKET = Path('/var/lib/fs-data-connector/verify-batch.sock')
BATCH_PATH = '/verify-batch'


class Bridge:
    def __init__(self, app, adapter, portal):
        self.app, self.adapter, self.portal = app, adapter, portal

    @staticmethod
    def send(handler, code, body=b'', ctype='text/plain; charset=utf-8', headers=None):
        output = list(headers or [])
        if getattr(handler, 'close_connection', False) and not any(k.lower() == 'connection' for k, v in output):
            output.append(('Connection', 'close'))
        return handler._send(code, body, ctype, headers=output)

    def legacy_logout(self, handler):
        """Confirmation only; the sole mutating logout is Origin+CSRF API logout."""
        if handler.command in ('GET', 'HEAD'):
            return handler._redirect(core.PREFIX + '/')
        handler.close_connection = True
        # A refusal must not race closing TCP against the legitimate request
        # body. Drain only an unambiguous, bounded Content-Length; never use
        # the body for authentication or dispatch the historical logout.
        headers = getattr(handler, 'headers', {})
        lengths = headers.get_all('Content-Length', []) if hasattr(headers, 'get_all') else [headers.get('Content-Length', '0')]
        if not lengths:
            lengths = ['0']
        if headers.get('Transfer-Encoding') or len(lengths) != 1 or not str(lengths[0]).isascii() or not str(lengths[0]).isdecimal():
            return self.send(handler, 400, 'invalid framing')
        digits = str(lengths[0]).lstrip('0') or '0'
        if len(digits) > 4 or (len(digits) == 4 and digits > '4096'):
            return self.send(handler, 400, 'invalid framing')
        length = int(digits)
        if length:
            connection = handler.connection
            previous_timeout = connection.gettimeout()
            deadline = time.monotonic() + 1.0
            remaining = length
            complete = True
            try:
                while remaining:
                    budget = deadline - time.monotonic()
                    if budget <= 0:
                        raise TimeoutError('request body deadline')
                    connection.settimeout(budget)
                    chunk = handler.rfile.read1(remaining)
                    if not chunk:
                        raise ValueError('incomplete request body')
                    remaining -= len(chunk)
            except (OSError, ValueError):
                complete = False
            finally:
                connection.settimeout(previous_timeout)
            if not complete:
                return self.send(handler, 400, 'incomplete request body')
        return self.send(handler, 405, 'Use CSRF protected /__auth/access/api/logout')

    def verify(self, handler, group=''):
        try:
            cookies = self.portal.parse_cookies(handler.headers.get('Cookie', ''))
            code, headers = self.adapter.verify(cookies,
                handler.headers.get('X-Original-Method', 'GET'),
                handler.headers.get('X-Original-URI', '/'), group)
            return self.send(handler, code, 'OK' if code == 200 else 'access denied', headers=list(headers.items()))
        except Exception:
            return self.send(handler, 503, 'verification unavailable')

    def try_reg_login(self, handler, username, password, next_q):
        """门户登录页遇到「已批准注册账号」时，改用注册会话登录并下发 candidate cookie。

        门户 token（CFG["cookie"]）只承载 htpasswd/native 身份；注册账号的会话落在
        sessions 表，只有 FS_ACCESS_CANDIDATE cookie 才能被 Bridge.verify 识别。
        返回 True 表示已经发出登录响应，交回原流程时返回 None。
        """
        try:
            if not isinstance(username, str) or not username:
                return None
            with self.adapter.store.connection() as db:
                row = db.execute("SELECT id,state FROM users WHERE name_key=?",
                                 (username.casefold(),)).fetchone()
            if not row or row['state'] != 'readonly':
                return None
            token, _csrf = self.adapter.store.login(username, password)
        except Exception:
            return None
        handler._redirect(next_q, [('Set-Cookie', self.app.cookie(token))])
        return True

    @contextmanager
    def batch_listener(self, native_handler, path=BATCH_SOCKET):
        # This existing connector bind mount is root-owned and private on 187.
        # Nginx only reaches the TCP listener and cannot traverse this directory.
        try:
            directory = path.parent.lstat()
            if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
                    or directory.st_mode & 0o077):
                raise OSError('batch socket directory must be private')
            if path.is_socket():
                path.unlink()  # A systemd restart may leave the previous socket node.

            class BatchServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
                daemon_threads = True

                def get_request(self):
                    connection, address = super().get_request()
                    connection.settimeout(5)
                    return connection, address

            class BatchHandler(native_handler):
                def _route(handler):
                    return self.verify_batch(handler)

            server = BatchServer(str(path), BatchHandler)
            try:
                path.chmod(0o600)
            except OSError:
                server.server_close()
                path.unlink(missing_ok=True)
                raise
        except FileNotFoundError:
            yield  # Hosts without the connector mount retain single verification.
            return
        except OSError as exc:
            self.portal.log('batch verification socket unavailable: %s' % exc, 'error')
            yield
            return

        try:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield
            finally:
                server.shutdown()
                thread.join()
        finally:
            server.server_close()
            path.unlink(missing_ok=True)

    def verify_batch(self, handler):
        handler.close_connection = True
        if handler.path != BATCH_PATH or any(name in handler.headers for name in (
                'Forwarded', 'X-Forwarded-For', 'X-Real-IP', 'X-Original-URI', 'X-Original-Method')):
            return self.send(handler, 404, 'not found')
        if handler.command != 'POST':
            return self.send(handler, 405, 'method not allowed')
        lengths = handler.headers.get_all('Content-Length', [])
        try:
            if (handler.headers.get('Transfer-Encoding') or len(lengths) != 1
                    or not lengths[0].isascii() or not lengths[0].isdecimal()
                    or len(lengths[0]) > 6 or not 0 < int(lengths[0]) <= 131072):
                raise ValueError('invalid framing')
            length = int(lengths[0])
            body = handler.rfile.read(length)
            if len(body) != length:
                raise ValueError('incomplete verification batch')
            checks = json.loads(body)
            if not isinstance(checks, list) or not 0 < len(checks) <= 256:
                raise ValueError('invalid checks')
            for check in checks:
                if not isinstance(check, dict) or set(check) != {'method', 'uri', 'group'} or any(
                    not isinstance(value, str) or len(value) > 8192
                    or any(not 32 <= ord(char) <= 126 for char in value) for value in check.values()
                ):
                    raise ValueError('invalid check')
        except (OSError, ValueError, RecursionError):
            return self.send(handler, 400, 'invalid verification batch')

        try:
            cookies = self.portal.parse_cookies(handler.headers.get('Cookie', ''))
        except Exception:
            return self.send(handler, 503, 'verification unavailable')
        results = []
        for check in checks:
            try:
                code, headers = self.adapter.verify(cookies, check['method'], check['uri'], check['group'])
            except Exception:
                code, headers = 503, {}
            results.append({'status': code, 'headers': headers})
        return self.send(handler, 200, json.dumps(results), 'application/json; charset=utf-8')

    def route(self, handler, old_route):
        if handler.command not in ('GET', 'HEAD'):
            # Rejected legacy writes/framing must not leave unread bodies on a
            # persistent connection to be parsed as another request.
            handler.close_connection = True
        parsed = urlsplit(handler.path)
        path = parsed.path
        if path.rstrip('/') == BATCH_PATH:
            return self.send(handler, 404, 'not found')
        # Current nginx strips /__auth/, public JS URLs keep that prefix.
        # Match the actual old _route rstrip('/') normalization ONLY for legacy
        # logout. Keep the fixed static/API path matching exact and unchanged.
        if (path.rstrip('/') or '/') == '/logout':
            return self.legacy_logout(handler)
        if path == '/status' and core.COOKIE in self.portal.parse_cookies(handler.headers.get('Cookie', '')):
            return handler._redirect(core.PREFIX + '/')
        if path == '/access':
            return handler._redirect(core.PREFIX + '/')
        if not path.startswith('/access/'):
            return old_route(handler)
        static = {'/access/': ('index.html', 'text/html; charset=utf-8'),
            '/access/app.js': ('app.js', 'text/javascript; charset=utf-8'),
            '/access/base.css': ('base.css', 'text/css; charset=utf-8'),
            '/access/access.css': ('access.css', 'text/css; charset=utf-8')}
        if path in static and handler.command in ('GET', 'HEAD'):
            name, mime = static[path]
            return self.send(handler, 200, (HERE / 'web' / name).read_bytes(), mime,
                headers=[('X-Content-Type-Options', 'nosniff'), ('Content-Security-Policy',
                    "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")])
        if not path.startswith('/access/api/'):
            return self.send(handler, 404, 'not found')
        try:
            length = int(handler.headers.get('Content-Length', '0'))
            if not 0 <= length <= 4096 or handler.headers.get('Transfer-Encoding'):
                return self.send(handler, 400, 'invalid framing')
            cookies = self.portal.parse_cookies(handler.headers.get('Cookie', ''))
            code, result, headers = self.app.dispatch(handler.command,
                handler.path[len('/access'):], headers=dict(handler.headers), cookies=cookies,
                body=handler.rfile.read(length), client=handler.ip)
            output = []
            for key, value in headers.items():
                for item in value if isinstance(value, list) else [value]:
                    output.append((key, item))
            return self.send(handler, code, json.dumps(result, ensure_ascii=False),
                'application/json; charset=utf-8', headers=output)
        except Exception:
            return self.send(handler, 503, 'access service unavailable')


def install(portal, origin, *, isolated=False):
    """Reviewed caller invokes once after native config checks, before listener.

    Must run under single writer release; no production caller is delivered here.
    Freeze function references before replacing the shared read_token global.
    """
    if hasattr(portal, '_registration_bridge'):
        raise ValueError('registration boot hook already installed')
    view = types.SimpleNamespace(**portal.__dict__)
    store, adapter, app = build(portal.CFG['data_dir'], view, origin, isolated=isolated)
    bridge = Bridge(app, adapter, view)
    old_route = portal.Handler._route
    portal.Handler._route = lambda handler: bridge.route(handler, old_route)
    portal.Handler._do_verify = lambda handler, group='': bridge.verify(handler, group)
    # Defense in depth for every old _route alias or any internal direct caller;
    # the historical cookie-clear/FC logout implementation is never reachable.
    portal.Handler._do_logout = lambda handler, next_q='': bridge.legacy_logout(handler)
    portal.read_token = adapter.ledger_read_token
    portal.authenticate = store.accounts.authenticate
    portal.make_token = store.accounts.make_token
    portal.groups_of = store.accounts.groups_of
    portal._registration_bridge = bridge
    return store, adapter, app
