#!/opt/python39/bin/python3.9
# -*- coding: utf-8 -*-
"""数据中台 HMAC 本地签名代理（dc-proxy）
=========================================
监听 127.0.0.1:8899，把 `<base>/admin/...` 转发到 https://admin-api.p2pah.cn，
自动补齐 X-Dc-Key / X-Dc-Secret / X-Dc-Timestamp / X-Dc-Nonce / X-Dc-Sign 五件套，
同时剥掉 batoken 和 Cookie（HMAC 验签后身份由 Key 绑定，不需要登录态）。

为什么用代理而不是逐模块改签名
------------------------------
线上有 12 个调用点，混用 curl / urllib / Node / Playwright 四种写法。
代理只需各模块改一行 base URL（语言无关），签名逻辑只有这一份，改错了也只有一个地方。
回滚同样是一行：把 base URL 改回 https://admin-api.p2pah.cn。

登录接口怎么处理
----------------
各模块原有的 `/admin/index/login` + 验证码流程在 2FA 之后必然失败。
代理直接合成一个成功响应，让模块照常继续走 —— 它随后发出的 batoken 会被剥掉，
真正生效的是 HMAC 签名。这样不必改任何模块的业务流程代码。

启动
----
    /opt/python39/bin/python3.9 /opt/p2pah-dc/dc_proxy.py
环境变量：DC_PROXY_PORT（默认 8899）、DC_UPSTREAM（默认 https://admin-api.p2pah.cn）
"""
from __future__ import annotations

from collections import defaultdict, deque
from http.client import HTTPSConnection
from io import BytesIO
import json
import os
import ssl
import sys
from threading import Lock
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.response import addinfourl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dc_hmac as D          # noqa: E402  复用 sign_path / compute_sign / new_nonce
import ser_cred              # noqa: E402  从加密保险箱取 Key/Secret

UPSTREAM = os.environ.get("DC_UPSTREAM", "https://admin-api.p2pah.cn")
_UP = urllib.parse.urlsplit(UPSTREAM)
UP_HOST = _UP.hostname or "admin-api.p2pah.cn"
UP_PORT = _UP.port or 443
UP_PREFIX = _UP.path.rstrip("/")
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = int(os.environ.get("DC_PROXY_PORT", "8911"))

# 这些请求头不往上游传：连接类 + 认证类（认证由 HMAC 取代）
DROP_REQ_HEADERS = {
    "host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "content-length",
    "cookie", "batoken", "authorization", "referer", "accept-encoding",
    "x-dc-key", "x-dc-secret", "x-dc-timestamp", "x-dc-nonce", "x-dc-sign",
}
DROP_RESP_HEADERS = {"connection", "keep-alive", "transfer-encoding",
                     "content-length", "content-encoding"}

# 这些路径不转发，直接合成成功响应（2FA 后真实登录必然失败）
FAKE_LOGIN_PATHS = {"/admin/index/login", "/admin/login", "/api/common/refreshToken"}
FAKE_CAPTCHA_PATHS = {"/api/common/captcha"}

_CRED = ser_cred.load()
KEY, SECRET = _CRED.get("key", ""), _CRED.get("secret", "")
BASE_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://admin.p2pah.cn",
    "Referer": "https://admin.p2pah.cn/",
    "server": "true",
    "think-lang": "zh-cn",
}
_SSL = ssl.create_default_context()


class PooledHTTPSHandler(urllib.request.HTTPSHandler):
    """Lease one socket per in-flight request and retain idle HTTPS sockets."""

    def __init__(self):
        super().__init__(context=_SSL)
        self._idle = defaultdict(deque)
        self._lock = Lock()

    def https_open(self, req):
        with self._lock:
            idle = self._idle[req.host]
            while idle and idle[0][0] <= time.monotonic():
                idle.popleft()[1].close()
            connection = idle.pop()[1] if idle else None
        if connection is None:
            connection = HTTPSConnection(req.host, timeout=req.timeout, context=_SSL)
        try:
            if connection.sock is not None:
                connection.sock.settimeout(req.timeout)
            connection.request(req.get_method(), req.selector, body=req.data, headers=dict(req.header_items()))
            with connection.getresponse() as upstream:
                response = addinfourl(BytesIO(upstream.read()), upstream.headers, req.full_url, upstream.status)
                response.msg = upstream.reason
            if connection.sock is not None:
                with self._lock:
                    if len(idle) < 16:
                        idle.append((time.monotonic() + 30, connection))
                        connection = None
            return response
        finally:
            if connection is not None:
                connection.close()


_OPENER = urllib.request.build_opener(
    PooledHTTPSHandler(),
    urllib.request.ProxyHandler({}),   # 强制直连，绕开系统代理
)

FAKE_LOGIN_BODY = {
    "code": 1, "msg": "ok",
    "data": {
        "token": "dc-hmac-proxy", "batoken": "dc-hmac-proxy", "refresh_token": "",
        "user": {"id": 0, "username": "chenchaoapi", "nickname": "chenchaoapi"},
        "user_info": {"id": 0, "username": "chenchaoapi", "nickname": "chenchaoapi"},
        "menus": [], "sites": [],
    },
}
FAKE_CAPTCHA_BODY = {"code": 1, "msg": "ok", "data": {"captcha_id": "dc-hmac-proxy", "captcha": "0000"}}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "dc-proxy/1.0"
    timeout = 45

    # ------------------------------------------------------------ 工具
    def log_message(self, fmt, *args):
        # 只记方法 + 路径 + 状态，绝不记 header/body（里面有 Secret）
        sys.stdout.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), fmt % args))
        sys.stdout.flush()

    def _read_body(self) -> bytes:
        encoding = self.headers.get_all("Transfer-Encoding", [])
        lengths = self.headers.get_all("Content-Length", [])
        if encoding:
            if lengths or len(encoding) != 1 or encoding[0].strip().lower() != "chunked":
                raise ValueError("unsupported request framing")
            parts = []
            while True:
                line = self.rfile.readline(65537)
                if not line.endswith(b"\r\n") or len(line) > 65536:
                    raise ValueError("invalid chunk header")
                n = int(line[:-2].split(b";", 1)[0], 16)
                if n < 0:
                    raise ValueError("invalid chunk size")
                if n == 0:
                    while True:
                        trailer = self.rfile.readline(65537)
                        if trailer == b"\r\n":
                            return b"".join(parts)
                        if not trailer.endswith(b"\r\n") or len(trailer) > 65536:
                            raise ValueError("invalid chunk trailer")
                chunk = self.rfile.read(n)
                if len(chunk) != n or self.rfile.read(2) != b"\r\n":
                    raise ValueError("incomplete chunk")
                parts.append(chunk)
        if not lengths:
            return b""
        if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit():
            raise ValueError("invalid content length")
        n = int(lengths[0])
        body = self.rfile.read(n)
        if len(body) != n:
            raise ValueError("incomplete request body")
        return body

    def _send(self, status: int, body: bytes, ctype: str = "application/json; charset=utf-8"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, status: int, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    # ------------------------------------------------------------ 分发
    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def _handle(self, method: str):
        path = self.path
        bare = path.split("?", 1)[0]
        try:
            if method == "GET":
                body = b""
                if self.headers.get_all("Content-Length", []) not in ([], ["0"]) or "Transfer-Encoding" in self.headers:
                    self.close_connection = True
            else:
                body = self._read_body()
        except (ValueError, OSError, OverflowError):
            self.send_error(400, "Invalid request body")
            return

        if bare == "/__health":
            self._send_json(200, {"ok": True, "upstream": UPSTREAM,
                                  "key_len": len(KEY), "sign_path_sample": D.sign_path(path)})
            return

        if bare in FAKE_LOGIN_PATHS:
            self.log_message("%s %s -> 200 (fake login)", method, bare)
            self._send_json(200, FAKE_LOGIN_BODY)
            return
        if bare in FAKE_CAPTCHA_PATHS:
            self.log_message("%s %s -> 200 (fake captcha)", method, bare)
            self._send_json(200, FAKE_CAPTCHA_BODY)
            return

        ts = str(int(time.time()))
        nonce = D.new_nonce()
        spath = D.sign_path(path)
        sign = D.compute_sign(ts, nonce, method, spath, body, SECRET)

        # ⚠️ 浏览器头必须优先：客户端（curl / Node / urllib）自带的
        # `User-Agent: curl/7.x`、`Accept: */*` 一旦覆盖上去，Cloudflare 直接 403。
        # 所以只放行 Content-Type 这类业务头，UA/Accept/Origin/Referer/server 一律用我们的。
        reserved = {k.lower() for k in BASE_HEADERS} | DROP_REQ_HEADERS
        headers = dict(BASE_HEADERS)
        for k, v in self.headers.items():
            if k.lower() in reserved:
                continue
            headers[k] = v
        headers["X-Dc-Key"] = KEY
        headers["X-Dc-Secret"] = SECRET
        headers["X-Dc-Timestamp"] = ts
        headers["X-Dc-Nonce"] = nonce
        headers["X-Dc-Sign"] = sign
        if body:
            headers.setdefault("Content-Type", "application/json")

        url = UPSTREAM.rstrip("/") + UP_PREFIX + path
        # None keeps empty GET unframed. Cloudflare rejects Content-Length: 0 on GET.
        req = urllib.request.Request(url, data=(body if body else None),
                                     headers=headers, method=method)
        try:
            with _OPENER.open(req, timeout=90) as r:
                status = r.status
                raw = r.read()
                rhdrs = list(r.headers.items())
        except urllib.error.HTTPError as e:
            status = e.code
            raw = e.read()
            rhdrs = list(e.headers.items())
        except Exception as e:
            self.log_message("%s %s -> 502 (%s)", method, bare, type(e).__name__)
            self._send_json(502, {"code": 0, "msg": "dc-proxy upstream error: %s" % e})
            return

        self.send_response_only(status)
        for k, v in rhdrs:
            if k.lower() in DROP_RESP_HEADERS:
                continue
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.log_message("%s %s [%s] -> %d (%dB)", method, bare, spath, status, len(raw))


class Server(ThreadingHTTPServer):
    request_queue_size = 128
    daemon_threads = True


def main() -> int:
    if not (KEY and SECRET):
        print("凭据为空，拒绝启动。先跑 ser_cred.py check", file=sys.stderr)
        return 1
    srv = Server((LISTEN_HOST, LISTEN_PORT), Handler)
    print("dc-proxy listening on http://%s:%d  ->  %s (key_len=%d)"
          % (LISTEN_HOST, LISTEN_PORT, UPSTREAM, len(KEY)))
    sys.stdout.flush()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
