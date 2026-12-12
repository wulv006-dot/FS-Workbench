"""Release payloads only. Preserve journals, manifests, scripts for rollback and business state."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import time

DAY = 86400
ASSETS = {'.py', '.js', '.css', '.html', '.mjs', '.cjs', '.png', '.jpg', '.webp', '.svg'}
APPLIED = {'applied-accepted', 'applied-awaiting-actual-http-role-acceptance',
           'applied-awaiting-real-desktop-URL-QA'}


def regular(root, path):
    return (path.is_relative_to(root) and '..' not in path.parts
            and path.resolve() == path and path.is_file() and path.stat().st_nlink == 1)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def remove_payload(root, path, info):
    # Some extracted staging trees have writable subdirectories. Don't let a
    # replaced parent redirect a privileged unlink outside the staging tree.
    if os.unlink not in os.supports_dir_fd:
        path.unlink()
        return
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
    fd = os.open(root, flags)
    try:
        for name in path.parent.relative_to(root).parts:
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        current = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        if not os.path.samestat(info, current) or current.st_ctime_ns != info.st_ctime_ns:
            raise ValueError('release file changed')
        os.unlink(path.name, dir_fd=fd)
    finally:
        os.close(fd)


def deployments(root):
    for name, folder in [('fs-navigation-20261006', 'files'),
                         ('fs-navigation-native-20261006', 'original')]:
        for journal in (root / 'var/backups' / name).glob('*/journal.json'):
            manifest = journal.with_name('approved-manifest.json')
            if not regular(root, journal) or not regular(root, manifest):
                continue
            data = json.loads(journal.read_bytes())
            if (data.get('status') not in APPLIED or digest(manifest) != data.get('approvedManifestSha256')
                    or data.get('manifest') != json.loads(manifest.read_bytes())
                    or not data.get('files') or any(not item.get('intent') or not item.get('written', True)
                                                    for item in data['files'])):
                continue
            yield journal, folder, data


def backup_files(root, records, cutoff):
    versions = defaultdict(set)
    for journal, folder, data in sorted(records, key=lambda row: (row[0].stat().st_mtime_ns, row[0]), reverse=True):
        batch = []
        for item in data['files']:
            before = item.get('beforeSha256')
            if not before:
                continue
            relative = Path(item['candidate'])
            path = journal.parent / folder / (relative.name if folder == 'original' else relative)
            if not regular(journal.parent / folder, path) or digest(path) != before:
                break
            batch.append((item['target'], before, path))
        else:
            # Keep the entire transaction if any target still needs this restore point.
            keep = any(len(versions[target]) < 2 for target, _, _ in batch)
            if keep:
                for target, before, _ in batch:
                    versions[target].add(before)
            elif max(max(p.stat().st_mtime, p.stat().st_ctime)
                     for p in [journal] + [p for _, _, p in batch]) < cutoff:
                yield from (path for _, _, path in batch if path.suffix in ASSETS)


def stage_files(root, records, cutoff):
    applied = {data['approvedManifestSha256']: data for journal, _, data in records
               if journal.stat().st_mtime < cutoff}
    for name in ('opt/fs-release-stage', 'var/lib/fs-navigation-staging'):
        base = root / name
        for manifest in base.rglob('*manifest*.json'):
            if not regular(base, manifest) or manifest.stat().st_mtime >= cutoff:
                continue
            data = applied.get(digest(manifest))
            if not data or manifest.parent == base:
                continue
            for item in data['files']:
                for parent in (manifest.parent, manifest.parent / 'candidate'):
                    path = parent / item['candidate']
                    if (path.suffix in ASSETS and regular(parent, path)
                            and digest(path) == item.get('sha256')):
                        yield path


def monitor_files(root, cutoff):
    for stage in (root / 'opt').glob('fc-ops-monitor-stage-*'):
        for receipt in stage.glob('*receipt*.json'):
            if not regular(stage, receipt) or receipt.stat().st_mtime >= cutoff:
                continue
            data = json.loads(receipt.read_bytes())
            if data.get('applied') is not True:
                continue
            hashes = dict(data.get('installed_sha256', {}))
            if isinstance(data.get('after'), str):
                hashes[Path(data['target']).name] = data['after']
            if receipt.name.startswith('monitor-upgrade-receipt'):
                manifest = receipt.with_name(receipt.name.replace('monitor-upgrade-receipt', 'hooks-monitor-manifest'))
                if regular(stage, manifest):
                    for item in json.loads(manifest.read_bytes())['files']:
                        hashes[item['name']] = item['after']
            for folder in ('source', 'candidate'):
                for path in (stage / folder).rglob('*.py'):
                    if regular(stage, path) and hashes.get(path.name) == digest(path):
                        yield path


def active_paths(root):
    references = []
    for proc in (root / 'proc').glob('[0-9]*'):
        try:
            references.append((proc / 'cmdline').read_bytes())
        except (FileNotFoundError, ProcessLookupError):
            pass
        for link in [proc / 'cwd', proc / 'exe', *(proc / 'fd').glob('*')]:
            try:
                references.append(os.fsencode(os.readlink(link)))
            except (FileNotFoundError, ProcessLookupError):
                pass
    return b'\0'.join(references)


def task_logs(root, now, apply):
    logs = root / 'opt/d4follow/logs'
    compressed = expired = 0
    refs = active_paths(root)
    for path in logs.glob('task_*.log*'):
        if not re.fullmatch(r'task_[a-f0-9]{12}\.log(?:\.gz)?', path.name):
            continue
        if not regular(logs, path) or os.fsencode(path) in refs:
            continue
        info = path.stat()
        age = now - info.st_mtime
        packed = path.suffix == '.gz'
        if age < (30 if packed else 1) * DAY:
            continue
        raw = gzip.decompress(path.read_bytes()) if packed else path.read_bytes()
        text = raw.decode('utf-8', errors='replace').rstrip()
        if (not re.search(r'✔ 任务完成，用时 [0-9.]+s$', text)
                or re.search('unknown|未闭环|待核|待确认|不确定|结果未知|待对账|未确认|需复核', text, re.I)):
            continue
        if age >= 30 * DAY:
            expired += 1
        else:
            compressed += 1
            if apply:
                archive = path.with_suffix('.log.gz')
                with archive.open('xb') as out:
                    out.write(gzip.compress(raw))
                os.utime(archive, (info.st_mtime, info.st_mtime))
                if gzip.decompress(archive.read_bytes()) != raw:
                    raise ValueError('task log archive mismatch')
        if apply and path.stat().st_ctime_ns == info.st_ctime_ns:
            path.unlink()
    return dict(group='d4', apply=apply, compressed=compressed, expired=expired)


def clean(root, group, now, apply=False):
    root = root.resolve()
    if group == 'd4':
        return task_logs(root, now, apply)
    cutoff = now - 7 * DAY
    if group == 'monitor':
        candidates = set(monitor_files(root, cutoff))
    else:
        select = {'backup': backup_files, 'stage': stage_files}
        candidates = set(select[group](root, list(deployments(root)), cutoff))
    references = active_paths(root)
    count = size = 0
    protected = {}
    for path in candidates:
        parts = path.relative_to(root).parts
        depth = 2 if group == 'monitor' else (3 if parts[0] == 'opt' else 4)
        batch = root.joinpath(*parts[:depth])
        if batch not in protected:
            stat = batch.stat()
            protected[batch] = max(stat.st_mtime, stat.st_ctime) >= cutoff or os.fsencode(batch) in references
        if protected[batch]:
            continue
        info = path.stat()
        if max(info.st_mtime, info.st_ctime) >= cutoff:
            continue
        if apply:
            remove_payload(root, path, info)
        count += 1
        size += info.st_size
    return dict(group=group, apply=apply, files=count, bytes=size)


def run(root, argv, minute):
    groups = ['stage', 'monitor', 'backup', 'd4']
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--group', choices=groups)
    args = parser.parse_args(argv)
    if 10 <= minute <= 17:
        raise RuntimeError('pricing collection window')
    selected = [args.group] if args.group else groups
    return [clean(root, group, time.time(), args.apply) for group in selected]


if __name__ == '__main__':
    import fcntl
    import sys

    with open('/var/lock/fs-navigation-release.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(json.dumps(run(Path('/'), sys.argv[1:], time.localtime().tm_min)))
