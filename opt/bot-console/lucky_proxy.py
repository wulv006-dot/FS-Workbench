"""Narrow extension of the existing admin-only bot console; no credential output."""
import http.client
import json
import socket
import threading
from pathlib import Path

class UnixConnection(http.client.HTTPConnection):
    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect('/run/mmoexp-lucky-loot/control.sock')

_CSS_LOCK = threading.Lock()
_CSS = None


def console_css(path):
    global _CSS
    with _CSS_LOCK:
        st = path.stat()
        key = (path, st.st_mtime_ns, st.st_size)
        if _CSS is None or _CSS[0] != key:
            source = path.read_text(encoding='utf8')
            _CSS = (key, source.split('<style>', 1)[1].split('</style>', 1)[0].encode('utf8'))
        return _CSS[1]


def handle(handler,method,path,query):
    static={'/giveaway.html':'giveaway.html','/giveaway.js':'giveaway.js','/giveaway.css':'giveaway.css'}
    if path in static:
        if handler._require_admin():handler._serve_static(static[path])
        return True
    if path=='/console.css':
        if handler._require_admin():
            handler._static_response(console_css(Path(__file__).parent/'static/index.html'), 'text/css; charset=utf-8')
        return True
    if not path.startswith('/api/loot/'):return False
    if not handler._require_admin():return True
    allowed={'GET':{'status','meta','coupon','metrics'},'POST':{'history-delete','history-restore','connect','save','schedule','cancel','reconcile','manual','recipient','preview','refresh-card','update-time','discount-check','rename'}}
    action=path.removeprefix('/api/loot/')
    if action not in allowed.get(method,set()):
        handler._json(404,{'ok':False,'error':'未知抽奖操作'});return True
    if method=='POST' and not handler._check_csrf():return True
    target='/'+action
    if action=='coupon':
        value=(query.get('id') or [''])[0]
        if not value.isdigit():handler._json(400,{'ok':False,'error':'券编号无效'});return True
        target+='?id='+value
    try:
        body=json.dumps(handler._read_body(),ensure_ascii=False).encode('utf8') if method=='POST' else None
        conn=UnixConnection('localhost',timeout=110)
        try:
            headers={'Content-Type':'application/json'}
            if action=='status' and handler.headers.get('If-None-Match'):
                headers['If-None-Match']=handler.headers['If-None-Match']
            conn.request(method,target,body,headers)
            response=conn.getresponse()
            etag=response.getheader('ETag') if action=='status' else None
            if etag and response.status in (200,304):
                extra=[('ETag',etag),('Cache-Control','private, no-cache')]
                if response.status==304:
                    handler.send_response(304)
                    for key,value in extra:
                        handler.send_header(key,value)
                    handler.end_headers()
                else:
                    raw=response.read(2000000)
                    json.loads(raw)  # Reject a truncated response before forwarding it.
                    handler._send(200,raw,'application/json; charset=utf-8',extra)
                return True
            raw=response.read(2000000)
            handler._json(response.status,json.loads(raw))
        finally:conn.close()
    except Exception:
        handler._json(503,{'ok':False,'error':'抽奖服务暂不可用，请检查独立服务状态'})
    return True
