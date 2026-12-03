"""Publish MMOEXP news and provide the on-demand Search/Fetch client used by Hermes."""
import argparse
from datetime import datetime, timedelta, timezone
import ipaddress
import json
from pathlib import Path
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from game_intelligence import moment
import mmoexp_news as news

API = 'https://api.deepseek.com'
RESPONSE_BYTES = 10000000


def next_refresh(at):
    local = moment(at).astimezone(news.SHANGHAI)
    for offset in range(8):
        candidate = (local + timedelta(days=offset)).replace(hour=10, minute=10, second=0, microsecond=0)
        if candidate.weekday() in (1, 4) and candidate > local:
            return candidate.astimezone(timezone.utc)


def refresh_news(root, at):
    # The shared Saturday-only refresh uses the same readers and translator.
    root = Path(root)
    try:
        value = news.collect(at)
        if value['documents']:
            try:
                previous = news.read_snapshot(root)
            except (OSError, ValueError, KeyError, TypeError):
                previous = None
            value['stale_after'] = next_refresh(at).isoformat()
            value = news.enrich_zh(value, previous=previous)
            news.atomic(root / 'seo-news.json', value)
        status = {key: value[key] for key in ('status', 'collected_at', 'version')}
    except (OSError, ValueError, TypeError, ET.ParseError):
        status = dict(status='unavailable', reason='news_fetch_or_parse_failed',
                      collected_at=moment(at).isoformat(), last_success_preserved=True)
    status['schema_version'] = 1
    news.atomic(root / 'seo-news.status.json', status)
    return status


class SourceError(Exception):
    """Safe diagnostic codes only; never propagate provider bodies or credentials."""


def public_url(value):
    if not isinstance(value, str) or len(value) > 8192 or any(ord(c) < 32 for c in value):
        raise ValueError('invalid_public_url')
    p = urllib.parse.urlsplit(value)
    if p.scheme != 'https' or not p.hostname or p.username or p.password or p.port not in (None, 443):
        raise ValueError('invalid_public_url')
    host = p.hostname.rstrip('.').lower()
    if '.' not in host or host.endswith(('.local', '.localhost', '.internal')):
        raise ValueError('invalid_public_url')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return urllib.parse.urlunsplit(p._replace(fragment=''))
    raise ValueError('ip_source_not_allowed')


class DeepSeek:
    def __init__(self, key_reader=None):
        if key_reader is None:
            from direct_provider import _load_key
            key_reader = _load_key
        self.key_reader = key_reader
        self.successful_requests = {'search': 0, 'fetch': 0}

    def post(self, endpoint, body, kind):
        from direct_provider import NoRedirect
        payload = json.dumps(body, ensure_ascii=False, allow_nan=False).encode()
        request = urllib.request.Request(API + endpoint, data=payload, headers={
            'Authorization': 'Bearer ' + self.key_reader(), 'Content-Type': 'application/json'})
        try:
            with urllib.request.build_opener(NoRedirect()).open(request, timeout=120) as response:
                raw = response.read(RESPONSE_BYTES + 1)
                if len(raw) > RESPONSE_BYTES:
                    raise SourceError(kind + '_response_too_large')
                result = json.loads(raw)
        except urllib.error.HTTPError as error:
            raise SourceError(kind + '_http_' + str(error.code)) from None
        except (OSError, socket.timeout, ValueError):
            raise SourceError(kind + '_transport_or_json_error') from None
        if not isinstance(result, dict):
            raise SourceError(kind + '_invalid_response')
        return result

    def search(self, query):
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 128:
            raise ValueError('invalid_search_query')
        result = self.post('/v1/tools/search', {'query': query, 'count': 5}, 'search')
        if not isinstance(result.get('results'), list):
            raise SourceError('search_invalid_response')
        if result['results']:
            self.successful_requests['search'] += 1
        return result

    def fetch(self, url):
        result = self.post('/v1/tools/fetch', {'url': public_url(url)}, 'fetch')
        if not isinstance(result.get('content'), str) or not result['content'].strip():
            raise SourceError('fetch_empty_content')
        self.successful_requests['fetch'] += 1
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish', action='store_true', required=True, help='Refresh the MMOEXP news feed.')
    parser.add_argument('--root', type=Path, default=news.ROOT)
    args = parser.parse_args()

    status = refresh_news(args.root, datetime.now(timezone.utc))
    print(json.dumps({'status': status['status'], 'seo_news': status}, ensure_ascii=False, allow_nan=False))
    return 1 if status['status'] == 'unavailable' else 0


if __name__ == '__main__':
    sys.exit(main())
