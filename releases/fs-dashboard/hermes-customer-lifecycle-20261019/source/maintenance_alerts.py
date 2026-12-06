"""Opt-in, deduplicated alerts containing only predefined operational messages."""
from base64 import b64encode
import hmac
import json
import logging
import os
from pathlib import Path
import sqlite3
import stat
from time import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, build_opener

from maintenance_sources import NoRedirect


CONFIG = Path('/etc/fs-hermes-fc/customer-maintenance-dingtalk.json')
MESSAGES = {
    'coupon_circuit': '自动券到账邮件已熔断，请在客户维护专区查看近 7 天发送回执。',
    'coupon_send_streak': '连续 3 笔自动券到账邮件被拒绝或结果待核对，请先查原发送回执。',
    'mamba_sync_failed': 'Mamba 每周同步异常，请查看客户维护专区的同步历史。',
    'mamba_sync_unknown': 'Mamba 每周同步有提交结果待核对，请先查原同步请求。',
    'mamba_api_error': 'Mamba 接口请求异常，请查看自动邮件回执或每周同步记录。',
}
LOGGER = logging.getLogger(__name__)


def _deliver(request):
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        result = json.loads(response.read(65536))
    return isinstance(result, dict) and type(result.get('errcode')) is int and result['errcode'] == 0


class DingTalkAlerts:
    def __init__(self, ledger, config_path=CONFIG, *, transport=_deliver, clock=time):
        self.ledger = ledger
        self.config_path = config_path
        self.transport = transport
        self.clock = clock

    def _config(self):
        try:
            with self.config_path.open(encoding='utf-8') as config_file:
                metadata = os.fstat(config_file.fileno())
                if metadata.st_uid != 0 or not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600:
                    return None
                config = json.load(config_file)
            if not isinstance(config, dict) or config.get('enabled') is not True:
                return None
            webhook, secret = config['webhook_url'], config['signing_secret']
            if not isinstance(webhook, str) or not isinstance(secret, str) or not secret.strip():
                return None
            url = urlsplit(webhook)
            query = parse_qsl(url.query)
            if ((url.scheme, url.netloc, url.path) != ('https', 'oapi.dingtalk.com', '/robot/send')
                    or len(query) != 1 or query[0][0] != 'access_token'):
                return None
            return url, query, secret
        except (OSError, ValueError, KeyError):
            return None

    def configured(self):
        return self._config() is not None

    def _reserve(self, event, now):
        with self.ledger.db(write=True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS maintenance_alerts (event TEXT PRIMARY KEY, attempted_at REAL NOT NULL)')
            previous = db.execute('SELECT attempted_at FROM maintenance_alerts WHERE event=?', (event,)).fetchone()
            if previous and now - previous[0] < 6 * 3600:
                return False
            db.execute('INSERT OR REPLACE INTO maintenance_alerts VALUES(?,?)', (event, now))
            return True

    def notify(self, event):
        config = self._config()
        if config is None:
            return False
        url, query, secret = config
        try:
            now = self.clock()
            if not self._reserve(event, now):
                return False
            timestamp = str(int(now * 1000))
            signature = b64encode(hmac.digest(secret.encode(), f'{timestamp}\n{secret}'.encode(), 'sha256')).decode()
            signed = urlunsplit(url._replace(query=urlencode([*query, ('timestamp', timestamp), ('sign', signature)])))
            payload = dict(msgtype='text', text={'content': '【FS 客户维护告警】' + MESSAGES[event]})
            request = Request(signed, data=json.dumps(payload, ensure_ascii=False).encode(),
                              headers={'Content-Type': 'application/json'})
            if self.transport(request):
                return True
        except (OSError, ValueError, sqlite3.Error):
            pass
        LOGGER.warning('DingTalk customer-maintenance alert failed: %s', event)
        return False
