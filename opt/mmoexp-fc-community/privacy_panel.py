"""Self-service privacy notice and deletion for the FC community bot.

Implements the team standard v1.0 section 06: a private `/privacy` notice and a
`/privacy-delete` flow that is bound to the requesting Discord account, uses a
random single-use code valid for ten minutes, and only removes data held by
this one application.
"""

import secrets
import sqlite3
import time
from pathlib import Path

POLICY_URL_EN = 'https://mmoexp-bot-privacy.workspace-584227.chatgpt.site/community.html'
POLICY_URL_ZH = 'https://mmoexp-bot-privacy.workspace-584227.chatgpt.site/community-zh.html'
CONTACT_URL = 'https://www.mmoexp.com/Contact.html'
CONFIRM_TTL_SECONDS = 600
CONFIRM_LENGTH = 8

# Columns that carry a Discord account identifier. Deletion is limited to these
# so a row keyed by something else (a message id, a channel id) is never
# destroyed by mistake.
ID_COLUMNS = frozenset(('user_id', 'author_id', 'member_id', 'discord_user_id',
                        'owner_id', 'requested_by', 'submitted_by'))


def notice_fields(app_id):
    """Text blocks for the private notice. Kept as data so tests can assert it."""
    return [
        ('本机器人', 'MMOEXP FC Assistant · Application ID {}'.format(app_id)),
        ('处理的数据', '闲聊回复：显示名与消息正文，仅在进程内存中保留最近 10 轮，重启即清除。\n'
                     '订单查询：你主动提交的订单号或邮箱，用于返回状态。\n'
                     '防刷计数：你的 Discord 用户 ID 与时间戳。'),
        ('AI 处理方', '回复由第三方大模型生成（火山方舟 Ark 为主，DeepSeek 为备用），'
                     '仅发送当前消息与最近几轮对话。'),
        ('保存期限', '内存数据随重启清除；其余记录按统一政策最长 30 天。'),
        ('删除范围', '仅限本机器人（Application ID {}）保存的你的资料，'
                     '不涉及其他机器人或 Discord 平台自身的数据。'.format(app_id)),
        ('政策', '{}'.format(POLICY_URL_ZH)),
        ('人工联系', '{} （无需加入服务器）'.format(CONTACT_URL)),
        ('提示', '任何情况下都不需要提供密码、登录令牌或验证码。'),
    ]


class DeleteConfirmations:
    """Random, single-use, account-bound confirmation codes with a TTL."""

    def __init__(self, ttl=CONFIRM_TTL_SECONDS, clock=None, length=CONFIRM_LENGTH):
        self.ttl = ttl
        self.clock = clock or time.monotonic
        self.length = length
        self.pending = {}

    def _key(self, app_id, guild_id, user_id):
        return (str(app_id), str(guild_id), str(user_id))

    def issue(self, app_id, guild_id, user_id):
        code = secrets.token_hex(self.length // 2).upper()[:self.length]
        self._expire()
        self.pending[self._key(app_id, guild_id, user_id)] = (code, self.clock() + self.ttl)
        return code

    def consume(self, app_id, guild_id, user_id, code):
        """Return True only for the exact account that asked, once.

        A wrong guess does not burn the pending code, so a typo is recoverable
        inside the ten minute window.
        """
        self._expire()
        key = self._key(app_id, guild_id, user_id)
        entry = self.pending.get(key)
        if entry is None:
            return False
        expected, expires = entry
        if self.clock() > expires:
            del self.pending[key]
            return False
        if not secrets.compare_digest(expected, str(code or '').strip().upper()):
            return False
        del self.pending[key]
        return True

    def has_pending(self, app_id, guild_id, user_id):
        self._expire()
        return self._key(app_id, guild_id, user_id) in self.pending

    def _expire(self):
        now = self.clock()
        for key in [k for k, (_, expires) in self.pending.items() if now > expires]:
            self.pending.pop(key, None)


def discover_databases(directory):
    """Every SQLite file this application keeps next to its main database."""
    root = Path(directory)
    if not root.exists():
        return []
    return sorted(str(path) for path in root.glob('*.sqlite3'))


def _quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def delete_user_rows(db_paths, user_id, connect=None):
    """Delete this account's rows from every recognised table.

    Returns a report dict; a failure in one file never hides the others, and the
    caller must report the run as incomplete when any error is present.
    """
    connect = connect or sqlite3.connect
    target = str(user_id)
    report = {'files': {}, 'removed': 0, 'errors': []}
    for path in db_paths:
        per_file = {}
        if not Path(path).is_file():
            report['errors'].append('{}: missing'.format(Path(path).name))
            continue
        try:
            db = connect(path)
        except sqlite3.Error as exc:
            report['errors'].append('{}: {}'.format(Path(path).name, type(exc).__name__))
            continue
        try:
            tables = [row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            for table in tables:
                columns = [row[1] for row in db.execute('PRAGMA table_info({})'.format(_quote(table)))]
                for column in columns:
                    if column.lower() not in ID_COLUMNS:
                        continue
                    cursor = db.execute(
                        'DELETE FROM {} WHERE {} = ?'.format(_quote(table), _quote(column)), (target,))
                    if cursor.rowcount:
                        per_file['{}.{}'.format(table, column)] = cursor.rowcount
                        report['removed'] += cursor.rowcount
            db.commit()
        except sqlite3.Error as exc:
            report['errors'].append('{}: {}'.format(Path(path).name, type(exc).__name__))
            try:
                db.rollback()
            except sqlite3.Error:
                pass
        finally:
            try:
                db.close()
            except sqlite3.Error:
                pass
        if per_file:
            report['files'][Path(path).name] = per_file
    return report


def summary_lines(report):
    """Human-readable lines for the private reply."""
    if report['removed']:
        lines = ['已删除 {} 条与你账号关联的记录：'.format(report['removed'])]
        for name, tables in sorted(report['files'].items()):
            detail = ', '.join('{}={}'.format(table, count) for table, count in sorted(tables.items()))
            lines.append('· {} — {}'.format(name, detail))
    else:
        lines = ['没有找到与本账号关联的持久化记录（闲聊上下文只在内存中，重启即清除）。']
    if report['errors']:
        lines.append('')
        lines.append('以下位置未能完成，已记为未完成：')
        lines.extend('· ' + error for error in report['errors'])
    return lines
