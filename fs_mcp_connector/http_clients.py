"""Pooled HTTP for requests that supply a different FS cookie on each call."""
from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx


class _RejectCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False


def client(*, timeout, transport=None):
    return httpx.Client(transport=transport, follow_redirects=False, trust_env=False,
                        timeout=timeout, cookies=CookieJar(policy=_RejectCookies()))
