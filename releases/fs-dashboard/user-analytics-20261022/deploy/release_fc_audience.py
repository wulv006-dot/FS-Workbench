"""Stage the FC audience delta and use the existing navigation CAS publisher."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import types

HERE = Path(__file__).resolve().parent
MODULE = 'releases/fs-dashboard/user-analytics-20261022'
BASE = 'releases/fs-dashboard/channel-effects-20261021/deploy/release_navigation_base.py'
BASE_SHA = '1d070ee806caf850ffbbd4f4a884acd2d98a39b6f464f562c1fbb3548707f2de'
SCOPE = 'fs-fc-audience-20261205'
ROUTES = '/etc/nginx/fs-navigation-formal-analytics-20261006.locations.conf'
RUNTIME = {unit: {'ActiveState': 'active'} for unit in (
    'fs-business-range.service', 'auth-portal.service', 'fs-user-analytics.timer')}
PROTECTED = ('/var/www/dashboard/index.html', '/opt/fs-hermes-fc/user_source.py',
             '/opt/fs-hermes-fc/user_config.json', '/opt/fs-hermes-fc/customer_segments.py',
             '/etc/systemd/system/fs-user-analytics.timer')
SOURCES = {
    **{f'source/{name}': (f'{MODULE}/source/{name}', '/opt/fs-hermes-fc/' + name)
       for name in ('user_store.py', 'fc_audience.py', 'fc_audience_contacts.py',
                    'fc_audience_archive.py', 'fc_audience_http.py')},
    **{f'units/{name}': (f'{MODULE}/deploy/{name}', '/etc/systemd/system/' + name)
       for name in ('fs-fc-audience.service', 'fs-fc-audience.timer')},
    'integration/range_api.py': ('releases/fs-dashboard/daily-archive-20261021/source/range_api.py',
                                 '/opt/fs-exact-range-20261001/range_api.py'),
    'integration/rbac.py': ('opt/fs-access-policy/rbac.py', '/opt/fs-access-policy/rbac.py'),
    'ui/index.html': (f'{MODULE}/ui/index.html',
                      '/var/lib/fs-navigation-formal-static/user-analytics-20261022-v1/index.html'),
    'nginx/audience.conf': (f'{MODULE}/deploy/fc-audience.locations.conf', ROUTES),
}
TARGETS = {name: target for name, (_, target) in SOURCES.items()}
NEW = frozenset(name for name in TARGETS if name.startswith(('source/fc_audience', 'units/')))
ACTIVE_BASELINE_SHA256 = {
    'integration/range_api.py': 'acded378e7e8218c3e206df3fdbda7e3535ea8f68305e090f41c5dfa9ff4ac3d',
    'ui/index.html': 'e8a052586c8e8223df5a97555efad4e6cef40c6f75ac03b3d7bd6b6494fd0d24',
}


def sha(payload):
    return hashlib.sha256(payload).hexdigest()


def prepare(repo, commit, previous, capture, stage):
    if stage.exists() or any(not re.fullmatch(r'[a-f0-9]{40}', value) for value in (commit, previous)):
        raise ValueError('new_stage_and_exact_commits_required')

    def blob(revision, path):
        return subprocess.check_output(['git', '-C', str(repo), 'cat-file', 'blob', f'{revision}:{path}'], timeout=20)

    before = json.loads((capture / 'sha256.json').read_bytes())
    if set(before) != set(TARGETS.values()) | set(PROTECTED):
        raise ValueError('audience_capture_targets')
    for target in set(before) - {TARGETS[name] for name in NEW}:
        if not re.fullmatch(r'[a-f0-9]{64}', before[target] or ''):
            raise ValueError('audience_existing_target_hash_required: ' + target)
    active_routes = (capture / 'navigation.conf').read_bytes()
    if sha(active_routes) != before[ROUTES] or b'/dashboard/users/fc-audience/' in active_routes:
        raise ValueError('audience_route_baseline_changed')
    base = blob(commit, BASE)
    if sha(base) != BASE_SHA:
        raise ValueError('navigation_publisher_drift')
    rows, files = [], {}
    for name, (source, target) in SOURCES.items():
        candidate = blob(commit, source)
        if target == ROUTES:
            candidate = active_routes.rstrip(b'\r\n') + b'\n\n' + candidate
        elif name in NEW:
            if before[target] is not None:
                raise ValueError('audience_new_target_exists: ' + target)
        else:
            previous_sha = sha(blob(previous, source))
            if name in ACTIVE_BASELINE_SHA256 and previous_sha != ACTIVE_BASELINE_SHA256[name]:
                raise ValueError('audience_previous_baseline_mismatch: ' + target)
            if before[target] != previous_sha:
                raise ValueError('audience_active_source_drift: ' + target)
        files['candidate/' + name] = candidate
        rows.append(dict(candidate=name, target=target, sha256=sha(candidate), beforeSha256=before[target],
                         owner='0:0', mode='0o644'))
    manifest = dict(schemaVersion=1, scope=SCOPE, sourceCommit=commit, releaseReady=False,
                    businessWrites=False, timersChanged=True, runtimeRequired=RUNTIME, files=rows,
                    unchangedRequired=[dict(path=path, sha256=before[path]) for path in PROTECTED])
    files.update({'release_fc_audience.py': blob(commit, f'{MODULE}/deploy/release_fc_audience.py'),
                  'release_navigation_base.py': base,
                  'fc-audience-requirements.txt': blob(commit, f'{MODULE}/deploy/fc-audience-requirements.txt'),
                  'approved-manifest.json': (json.dumps(manifest, indent=2) + '\n').encode()})
    stage.mkdir(parents=True)
    for name, payload in files.items():
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    return manifest


def publisher(stage=HERE):
    raw = (stage / 'release_navigation_base.py').read_bytes()
    if sha(raw) != BASE_SHA:
        raise ValueError('navigation_publisher_drift')
    base = types.ModuleType('fc_audience_navigation_publisher')
    base.__file__ = str(stage / 'release_navigation_base.py')
    exec(compile(raw, base.__file__, 'exec'), base.__dict__)
    base.DEEP_SCOPE, base.DEEP_TARGETS = SCOPE, TARGETS
    validation_scope = SCOPE + '-validate'
    # Rollback re-reads the approved manifest, whose scope is the real release scope.
    base.expected_files = lambda manifest: set(TARGETS) if manifest.get('scope') in (SCOPE, validation_scope) else set()
    base.target_for = TARGETS.__getitem__
    original_validate, original_restart = base.validate, base.restart_for

    def validate(manifest, candidate_stage):
        if (manifest.get('scope') != SCOPE or manifest.get('timersChanged') is not True
                or manifest.get('businessWrites') is not False or manifest.get('runtimeRequired') != RUNTIME
                or not re.fullmatch(r'[a-f0-9]{40}', manifest.get('sourceCommit', ''))
                or {row['path'] for row in manifest['unchangedRequired']} != set(PROTECTED)):
            raise ValueError('audience_exact_release_scope_required')
        files = original_validate(dict(manifest, scope=validation_scope), candidate_stage)
        for row in files:
            if ((row.get('beforeSha256') is None) != (row['candidate'] in NEW)
                    or row.get('owner') != '0:0' or row.get('mode') != '0o644'):
                raise ValueError('audience_release_file_contract')
        return files

    def restart(manifest, admission_fence=None):
        if manifest.get('scope') != SCOPE:
            raise ValueError('audience_exact_release_scope_required')
        subprocess.run(['nginx', '-t'], check=True, timeout=20)
        subprocess.run(['systemctl', 'daemon-reload'], check=True, timeout=20)
        subprocess.run(['systemctl', 'restart', 'auth-portal.service'], check=True, timeout=30)
        subprocess.run(['systemctl', 'is-active', '--quiet', 'auth-portal.service'], check=True, timeout=20)
        original_restart(manifest, admission_fence)
        subprocess.run(['systemctl', 'reload', 'nginx'], check=True, timeout=20)

    base.validate, base.restart_for = validate, restart
    return base


if __name__ == '__main__':
    if sys.argv[1:2] == ['prepare']:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('prepare')
        for key in ('repo', 'capture', 'stage'):
            parser.add_argument('--' + key, required=True, type=Path)
        parser.add_argument('--commit', required=True)
        parser.add_argument('--previous', required=True,
                            help='exact active-source baseline commit documented in FC-AUDIENCE.md')
        args = parser.parse_args()
        print(json.dumps(prepare(args.repo, args.commit, args.previous, args.capture, args.stage)))
    else:
        publisher().main()
