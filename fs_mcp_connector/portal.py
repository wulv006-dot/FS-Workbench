"""Verify real FS sessions against the existing, server-configured IAM portal."""
from dataclasses import dataclass, field
import errno
import hmac
import ipaddress
import json
from urllib.parse import urlsplit

import httpx

from .http_clients import client

BATCH_SOCKET = '/var/lib/fs-data-connector/verify-batch.sock'


@dataclass(frozen=True)
class Principal:
    subject: str
    session_cookie: str = field(repr=False)


class PortalError(Exception):
    def __init__(self, status=503):
        self.status = status
        super().__init__('FS authorization unavailable' if status == 503 else 'FS access denied')


class Portal:
    def __init__(self, base_url, timeout=5, *, batch_socket=None):
        if (not isinstance(base_url, str) or not base_url or len(base_url) > 2048
                or any(ord(c) < 33 or ord(c) > 126 for c in base_url)
                or any(c in base_url for c in ('?', '#', '\\'))):
            raise ValueError('portal must be an HTTP loopback origin')
        parts = urlsplit(base_url)
        try:
            loopback = parts.hostname == 'localhost' or ipaddress.ip_address(parts.hostname).is_loopback
        except ValueError:
            loopback = False
        if (parts.scheme != 'http' or not loopback or parts.username is not None or parts.password is not None
                or parts.port == 0
                or parts.path not in ('', '/') or parts.query or parts.fragment):
            raise ValueError('portal must be an HTTP loopback origin')
        self.base_url = base_url.rstrip('/')
        self._client = client(timeout=timeout)
        self._batch_client = client(timeout=timeout, transport=httpx.HTTPTransport(uds=batch_socket)) if batch_socket else None

    def close(self):
        self._client.close()
        if self._batch_client is not None:
            self._batch_client.close()

    @staticmethod
    def _validate(cookie, resource_path, method):
        if (not isinstance(cookie, str) or not cookie or len(cookie) > 8192
                or any(ord(c) < 32 or ord(c) > 126 for c in cookie)
                or not isinstance(resource_path, str) or not resource_path.startswith('/')
                or resource_path.startswith('//') or len(resource_path) > 8192
                or any(ord(c) < 32 or ord(c) > 126 for c in resource_path)
                or '\\' in resource_path or '#' in resource_path
                or method not in ('GET', 'HEAD', 'POST')):
            raise PortalError(401)

    @staticmethod
    def _principal(status, users, cookie):
        if status != 200:
            raise PortalError(status if status in (401, 403) else 503)
        if (len(users) != 1 or not isinstance(users[0], str) or not users[0] or len(users[0]) > 128
                or any(ord(c) < 33 or ord(c) > 126 for c in users[0])):
            raise PortalError(503)
        return Principal(users[0], cookie)

    def verify(self, cookie, resource_path, method='GET'):
        self._validate(cookie, resource_path, method)
        try:
            with self._client.stream('GET', self.base_url + '/verify?group=dashboard', headers={
                    'Cookie': cookie, 'X-Original-URI': resource_path, 'X-Original-Method': method,
                    'Accept-Encoding': 'identity'}) as response:
                self._read(response, 8192)
                return self._principal(response.status_code, response.headers.get_list('X-Auth-User'), cookie)
        except (httpx.HTTPError, ValueError):
            raise PortalError(503) from None

    @staticmethod
    def _read(response, limit):
        if response.headers.get('Content-Encoding', 'identity') != 'identity':
            raise PortalError(503)
        body = bytearray()
        for chunk in response.iter_bytes(8192):
            if len(body) + len(chunk) > limit:
                raise PortalError(503)
            body.extend(chunk)
        return body

    def _batch(self, cookie, checks):
        if self._batch_client is None:
            return None
        try:
            with self._batch_client.stream('POST', 'http://localhost/verify-batch', json=checks,
                    headers={'Cookie': cookie, 'Accept-Encoding': 'identity'}) as response:
                if response.status_code in (404, 405):
                    return None
                if response.status_code != 200:
                    raise PortalError(503)
                results = json.loads(self._read(response, 262144))
            if (not isinstance(results, list) or len(results) != len(checks)
                    or any(not isinstance(item, dict) or type(item.get('status')) is not int
                           or not isinstance(item.get('headers'), dict) for item in results)):
                raise PortalError(503)
            return results
        except httpx.ConnectError as exc:
            cause = exc
            while cause is not None:
                if isinstance(cause, OSError) and cause.errno in (errno.ENOENT, errno.ECONNREFUSED):
                    return None  # Pre-batch portal or its stale socket after rollback.
                cause = cause.__cause__
            raise PortalError(503) from None
        except (httpx.HTTPError, ValueError):
            raise PortalError(503) from None

    def authorize_many(self, principal, routes):
        if not routes:
            return {}
        cookie = principal.session_cookie
        checks = []
        for path, method in routes:
            self._validate(cookie, path, method)
            checks.append({'uri': path, 'method': method, 'group': 'dashboard'})
        results = self._batch(cookie, checks)
        if results is None:
            return None  # Catalog retains the original lazy per-route checks.
        decisions = {}
        for route, item in zip(routes, results):
            try:
                current = self._principal(item['status'], [item['headers'].get('X-Auth-User')], cookie)
                decisions[route] = 200 if hmac.compare_digest(current.subject, principal.subject) else 403
            except PortalError as exc:
                decisions[route] = exc.status
        return decisions
