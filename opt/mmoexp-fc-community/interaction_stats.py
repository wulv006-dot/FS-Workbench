"""Count human Discord interactions and expose daily aggregates to the FC patrol."""
import argparse
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import hmac
import json
import logging
from pathlib import Path
import sqlite3


OFFICIAL_GUILD = 1041923524601851914
SHANGHAI = timezone(timedelta(hours=8))
STATE = Path('/opt/mmoexp-fc-community/var/engagement')
BOTS = ('assistant', 'chat')
KINDS = ('buttons', 'slash_commands', 'chat_calls')
LOG = logging.getLogger(__name__)


class InteractionStats:
    def __init__(self, bot, excluded_users=(), state=STATE):
        self.path = state / bot / 'events.sqlite3'
        self.key_path = state / 'actor.key'
        self.excluded = {int(user) for user in excluded_users}
        self.key = None
        self.pruned_day = None

    def _connect(self):
        return sqlite3.connect(self.path, timeout=0.2)

    def start(self):
        if self.key is not None:
            return
        try:
            key = self.key_path.read_bytes()
            if len(key) != 32:
                raise ValueError('unexpected statistics key size')
            with closing(self._connect()) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS events ('
                           'event BLOB PRIMARY KEY, day TEXT, kind TEXT, actor BLOB)')
                db.execute('CREATE INDEX IF NOT EXISTS events_day ON events(day)')
                db.execute('CREATE TABLE IF NOT EXISTS coverage ('
                           'id INTEGER PRIMARY KEY CHECK(id=1), started_at TEXT)')
                db.execute('INSERT OR IGNORE INTO coverage VALUES (1,?)',
                           (datetime.now(SHANGHAI).isoformat(timespec='seconds'),))
            self.key = key
        except (OSError, ValueError, sqlite3.Error) as exc:
            LOG.warning('Discord interaction statistics unavailable: %s', type(exc).__name__)

    def interaction(self, event):
        if self.key is None:
            return
        payload = event.data or {}
        if event.type.value == 3 and payload.get('component_type') == 2:
            kind = 'buttons'
        elif event.type.value == 2 and payload.get('type') == 1:
            kind = 'slash_commands'
        else:
            return
        self._record(kind, event.guild_id, event.user, event.id, event.created_at)

    def chat(self, message):
        if self.key is not None and message.guild is not None:
            self._record('chat_calls', message.guild.id, message.author, message.id,
                         message.created_at)

    def _record(self, kind, guild, user, event, created_at):
        if guild != OFFICIAL_GUILD or user.bot or user.id in self.excluded:
            return
        day = created_at.astimezone(SHANGHAI).date().isoformat()
        actor = hmac.digest(self.key, f'actor:{day}:{user.id}'.encode(), 'sha256')
        event_key = hmac.digest(self.key, f'event:{kind}:{event}'.encode(), 'sha256')
        today = datetime.now(SHANGHAI).date()
        try:
            with closing(self._connect()) as db, db:
                if self.pruned_day != today:
                    db.execute('DELETE FROM events WHERE day < ?',
                               ((today - timedelta(days=30)).isoformat(),))
                db.execute('INSERT OR IGNORE INTO events VALUES (?,?,?,?)',
                           (event_key, day, kind, actor))
            self.pruned_day = today
        except sqlite3.Error as exc:
            LOG.warning('Discord interaction statistics write failed: %s', type(exc).__name__)


def daily_report(day, state=STATE):
    result = {'date': day.isoformat(), 'timezone': 'Asia/Shanghai', 'bots': {}}
    combined, all_users = Counter(), set()
    today = datetime.now(SHANGHAI).date()
    for bot in BOTS:
        uri = (state / bot / 'events.sqlite3').resolve().as_uri() + '?mode=ro'
        try:
            with closing(sqlite3.connect(uri, uri=True)) as db:
                started_at = db.execute('SELECT started_at FROM coverage WHERE id=1').fetchone()[0]
                start = datetime.fromisoformat(started_at)
                if day > today or day < max(start.date(), today - timedelta(days=30)):
                    result['bots'][bot] = {'coverage': 'unavailable', 'started_at': started_at}
                    continue
                rows = db.execute('SELECT kind, actor FROM events WHERE day=?', (day.isoformat(),))
                counts, users = Counter(), set()
                for kind, actor in rows:
                    counts[kind] += 1
                    users.add(actor)
        except (sqlite3.Error, TypeError):
            result['bots'][bot] = {'coverage': 'unavailable'}
            continue
        coverage = 'partial_day' if start.date() == day or day == today else 'since_midnight'
        result['bots'][bot] = dict(metrics(counts, users), coverage=coverage, started_at=started_at)
        combined.update(counts)
        all_users.update(users)
    available = [row['coverage'] for row in result['bots'].values()]
    if 'unavailable' in available:
        result['combined'] = {'coverage': 'unavailable'}
    else:
        coverage = 'partial_day' if 'partial_day' in available else 'since_midnight'
        result['combined'] = dict(metrics(combined, all_users), coverage=coverage)
    return result


def metrics(counts, users):
    return {**{kind: counts[kind] for kind in KINDS},
            'total': sum(counts.values()), 'unique_users': len(users)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--date', type=date.fromisoformat, required=True)
    args = parser.parse_args()
    print(json.dumps(daily_report(args.date), sort_keys=True))
