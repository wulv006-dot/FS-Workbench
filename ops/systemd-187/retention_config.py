"""Render a candidate from the live file without copying site-specific values into Git."""
import argparse
import json
from pathlib import Path


def updated(kind, current):
    if kind == 'docker':
        if current.get('log-driver', 'json-file') != 'json-file':
            raise ValueError('expected json-file')
        return {**current, 'log-opts': {**current.get('log-opts', {}), 'max-size': '10m', 'max-file': '3'}}
    policy = current['backup_retention']
    if kind != 'users' or policy['keep_verified'] != 2 or not isinstance(policy['protected_dates'], list):
        raise ValueError('unexpected recovery policy')
    return {**current, 'backup_retention': dict(policy, enabled=True)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('kind', choices=['docker', 'users'])
    parser.add_argument('source', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    config = updated(args.kind, json.loads(args.source.read_bytes()))
    with args.candidate.open('x', encoding='utf-8') as out:
        json.dump(config, out, indent=2, ensure_ascii=False)
        out.write('\n')
