"""Opt-in, deduplicated alerts containing only predefined operational messages."""
import json
import logging
import os
from pathlib import Path
import sqlite3
import stat
from threading import Lock
from time import time
from urllib.request import Request, build_opener

from maintenance_sources import NoRedirect


CONFIG = Path('/etc/fs-hermes-fc/customer-maintenance-dingtalk.json')
OPEN_API = 'https://api.dingtalk.com/v1.0'
GROUP = '游戏运营组'
TITLE = 'FS 客户维护告警'
MESSAGES = {
    'coupon_circuit': '自动券到账邮件已熔断，请在客户维护专区查看近 7 天发送回执。',
    'coupon_send_streak': '连续 3 笔自动券到账邮件被拒绝或结果待核对，请先查原发送回执。',
    'mamba_sync_failed': 'Mamba 每周同步异常，请查看客户维护专区的同步历史。',
    'mamba_sync_unknown': 'Mamba 每周同步有提交结果待核对，请先查原同步请求。',
    'mamba_sync_limit': 'Mamba 每周同步已达到更新上限，请查看客户维护专区的延后处理人数。',
    'mamba_api_error': 'Mamba 接口请求异常，请查看自动邮件回执或每周同步记录。',
}
LOGGER = logging.getLogger(__name__)
TOKEN_LOCK = Lock()
_token_cache = None


def _request(request):
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        return json.loads(response.read(65536))


class DingTalkAlerts:
    def __init__(self, ledger, config_path=CONFIG, *, transport=_request, clock=time):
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
            if not isinstance(config, dict) or config.get('enabled') is not True or config.get('group') != GROUP:
                return None
            fields = ('app_key', 'app_secret', 'robot_code', 'open_conversation_id')
            if any(not isinstance(config.get(key), str) or not config[key].strip() for key in fields):
                return None
            return config
        except (OSError, ValueError):
            return None

    def status(self):
        if self._config() is None:
            return 'unconfigured'
        try:
            with self.ledger.db() as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='maintenance_alert_result'").fetchone():
                    result = db.execute('SELECT failed FROM maintenance_alert_result WHERE id=1').fetchone()
                    if result and result[0]:
                        return 'failed'
        except sqlite3.Error:
            LOGGER.warning('Could not read DingTalk customer-maintenance alert result')
        return 'configured'

    def _post(self, endpoint, content, token=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['x-acs-dingtalk-access-token'] = token
        request = Request(OPEN_API + endpoint, data=json.dumps(content, ensure_ascii=False).encode(), headers=headers)
        result = self.transport(request)
        if not isinstance(result, dict):
            raise ValueError('dingtalk_response_contract')
        return result

    def _access_token(self, config):
        global _token_cache
        credentials = (config['app_key'], config['app_secret'])
        with TOKEN_LOCK:
            now = self.clock()
            if _token_cache and _token_cache[0] == credentials and now < _token_cache[2]:
                return _token_cache[1]
            response = self._post('/oauth2/accessToken', dict(appKey=credentials[0], appSecret=credentials[1]))
            token, expiry = response.get('accessToken'), response.get('expireIn')
            if not isinstance(token, str) or not token.strip() or type(expiry) is not int or expiry <= 0:
                raise ValueError('dingtalk_token_contract')
            _token_cache = (credentials, token, now + expiry - 300)
            return token

    def _reserve(self, event, now):
        with self.ledger.db(write=True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS maintenance_alerts (event TEXT PRIMARY KEY, attempted_at REAL NOT NULL)')
            previous = db.execute('SELECT attempted_at FROM maintenance_alerts WHERE event=?', (event,)).fetchone()
            if previous and now - previous[0] < 6 * 3600:
                return False
            db.execute('INSERT OR REPLACE INTO maintenance_alerts VALUES(?,?)', (event, now))
            return True

    def _record_result(self, now, failed):
        with self.ledger.db(write=True) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS maintenance_alert_result (
                          id INTEGER PRIMARY KEY CHECK(id=1), attempted_at REAL NOT NULL, failed INTEGER NOT NULL)''')
            db.execute('''INSERT OR REPLACE INTO maintenance_alert_result SELECT 1,?,?
                          WHERE NOT EXISTS (SELECT 1 FROM maintenance_alert_result WHERE attempted_at>?)''',
                       (now, failed, now))

    def notify(self, event):
        config = self._config()
        if config is None:
            return False
        now = self.clock()
        try:
            if not self._reserve(event, now):
                return False
        except sqlite3.Error:
            LOGGER.warning('Could not reserve DingTalk customer-maintenance alert: %s', event)
            return False
        sent = False
        step = 'token'
        try:
            token = self._access_token(config)
            step = 'send'
            message = json.dumps(dict(title=TITLE, text=f'**{TITLE}**\n\n{MESSAGES[event]}'), ensure_ascii=False)
            result = self._post('/robot/groupMessages/send', dict(
                robotCode=config['robot_code'], openConversationId=config['open_conversation_id'],
                msgKey='sampleMarkdown', msgParam=message), token)
            receipt = result.get('processQueryKey')
            if not isinstance(receipt, str) or not receipt.strip():
                raise ValueError('dingtalk_receipt_contract')
            sent = True
        except Exception as error:
            LOGGER.warning('DingTalk customer-maintenance alert failed: %s / %s / %s',
                           event, step, type(error).__name__)
        try:
            self._record_result(now, not sent)
        except sqlite3.Error:
            LOGGER.warning('Could not record DingTalk customer-maintenance alert result: %s', event)
        return sent
