"""Temporarily finish the configured Reino projects before the independent FS daily read."""
import argparse
import datetime as dt
import json
import re
from pathlib import Path

from .contracts import BUSINESS_TZ
from .reino import Client, ReinoHTTPError


CHECK_PATH = '/functions/v1/serp-rank-check'
COUNTS = ('total', 'checked', 'alreadyDone', 'remaining')


def check_body(project, country):
    return dict(projectId=project, countryId=country, groupId=None, keywordId=None,
                device=None, force=False)


class SyncClient(Client):
    request_timeout = 180

    def __init__(self, limits, remaining):
        super().__init__(limits, lambda: True, remaining)
        self.countries = set()

    def _idle_timeout(self, connect):
        return self.request_timeout

    def request(self, path, body=None):
        if path == CHECK_PATH and isinstance(body, dict):
            pair = (body.get('projectId'), body.get('countryId'))
            if pair not in self.countries or body != check_body(*pair) or body['force'] is not False:
                raise ValueError('REINO_SCOPE')
            return self._send(path, body)
        return super().request(path, body)

    def catalog(self, projects):
        for name in projects:
            project, = self.rows('projects', name='eq.' + name)
            if project['name'] != name or not project['id']:
                raise ValueError('REINO_SCOPE')
            found = False
            for country in self.rows('project_countries', project_id='eq.' + project['id'], archived_at='is.null', order='id'):
                if not country['id'] or not re.fullmatch(r'[A-Za-z]{2}', country['code']):
                    raise ValueError('REINO_SCOPE')
                found = True
                pair = (project['id'], country['id'])
                if pair in self.countries:
                    continue
                self.countries.add(pair)
                yield project['id'], country
            if not found:
                raise ValueError('REINO_EMPTY_CATALOG')


def error_code(exc):
    if isinstance(exc, ReinoHTTPError):
        return f'HTTP_{exc.status}'
    if isinstance(exc, TimeoutError):
        return 'TIMEOUT'
    if isinstance(exc, PermissionError):
        return 'AUTH'
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return 'INVALID_DATA'
    return 'REQUEST_FAILED'


def sync_country(client, project, country_id, row):
    for attempt in range(1, 5):
        row['attempts'] = attempt
        data = client.request(CHECK_PATH, check_body(project, country_id))
        if (any(type(data.get(key)) is not int or data[key] < 0 for key in COUNTS)
                or type(data.get('partial')) is not bool):
            raise ValueError('REINO_SCHEMA')
        row.update({key: data[key] for key in COUNTS})
        if not data['partial'] and not data['remaining']:
            break
    else:
        row['error'] = 'INCOMPLETE'


def run(config, clock=lambda: dt.datetime.now(BUSINESS_TZ)):
    cfg = config.get('sources', {}).get('reino', {})
    settings = cfg.get('presync', {})
    receipt = dict(status='disabled', countries=[])
    if cfg.get('enabled') is not True or settings.get('enabled') is not True:
        return receipt
    if cfg.get('game') != 'FC27' or not isinstance(cfg['projects'], list) or not cfg['projects']:
        raise ValueError('REINO_SCOPE')
    # Hard ceiling: never write to Reino at or after 03:15 Beijing, whatever the config says (03:20 daily batch).
    end = min(dt.time.fromisoformat(settings.get('deadline', '03:15')), dt.time(3, 15))
    cutoff = dt.datetime.combine(clock().astimezone(BUSINESS_TZ).date(), end, BUSINESS_TZ)

    def remaining():
        seconds = (cutoff - clock()).total_seconds()
        if seconds <= 0:
            raise TimeoutError('REINO_DEADLINE')
        return seconds

    client = SyncClient(config.get('http', {'connect_seconds': 15, 'response_emergency_bytes': 1048576}), remaining)
    receipt['status'] = 'ok'
    try:
        client.login()
        for project, country in client.catalog(cfg['projects']):
            remaining()
            row = dict(country=country['code'], elapsed_seconds=0, error=None, **dict.fromkeys(COUNTS))
            receipt['countries'].append(row)
            started = clock()
            try:
                sync_country(client, project, country['id'], row)
            except Exception as exc:
                row['error'] = error_code(exc)
            finally:
                row['elapsed_seconds'] = round((clock() - started).total_seconds(), 3)
            if row['error']:
                receipt['status'] = 'failed'
            remaining()
    except Exception as exc:
        receipt.update(status='failed', error='DEADLINE' if clock() >= cutoff else error_code(exc))
    finally:
        client.token = None
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    args = parser.parse_args()
    try:
        receipt = run(json.loads(args.config.read_text(encoding='utf-8')))
    except Exception:
        receipt = dict(status='failed', countries=[], error='CONFIG')
    print(json.dumps(receipt))
    return int(receipt['status'] == 'failed')


if __name__ == '__main__':
    raise SystemExit(main())
