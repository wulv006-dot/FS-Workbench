"""Build the customer-zone delta for the existing navigation CAS publisher."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import types

from maintenance_release import RELEASE, STATIC, bind_static_permissions


HERE = Path(__file__).resolve().parent
BASE = 'releases/fs-dashboard/channel-effects-20261021/deploy/release_navigation_base.py'
BASE_SHA = '1d070ee806caf850ffbbd4f4a884acd2d98a39b6f464f562c1fbb3548707f2de'
SCOPE = 'customer-zone-20261205'
UNIT = 'fs-business-range.service'
RUNTIME = {UNIT: {'ActiveState': 'active'}}
TARGETS = {
    **{f'source/{name}': '/opt/fs-hermes-fc/' + name for name in (
        'tracking_controller.py', 'vip_maintenance.py', 'maintenance_service.py', 'maintenance_sources.py',
        'maintenance_stages.py', 'maintenance_contact_effects.py', 'maintenance_outreach.py')},
    **{f'frontend/{name}': STATIC + '/' + name for name in ('index.html', 'page.js', 'page.css', 'phase.js')},
}
NEW_FILES = {'source/maintenance_contact_effects.py'}
NAV_REV = re.compile(rb'(/__hub/(?:hubnav|nav)\.js\?v=)([A-Za-z0-9_-]+)')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def preserve_nav_versions(active, previous, candidate):
    normalize = lambda data: NAV_REV.sub(rb'\g<1>VERSION', data)
    if normalize(active) != normalize(previous):
        raise ValueError('customer_zone_active_index_drift')
    versions = dict(NAV_REV.findall(active))
    next_bytes, count = NAV_REV.subn(lambda match: match[1] + versions[match[1]], candidate)
    if len(versions) != 2 or count != len(versions):
        raise ValueError('customer_zone_nav_version_contract')
    return next_bytes


def prepare(repo, source_commit, previous_commit, capture, stage):
    if stage.exists() or not all(re.fullmatch(r'[0-9a-f]{40}', git) for git in (source_commit, previous_commit)):
        raise ValueError('customer_zone_release_input')

    def blob(commit, path):
        return subprocess.check_output(['git', '-C', str(repo), 'cat-file', 'blob', f'{commit}:{path}'], timeout=20)

    previous = json.loads((capture / 'sha256.json').read_bytes())
    if set(previous) != set(TARGETS.values()):
        raise ValueError('customer_zone_release_targets')
    base = blob(source_commit, BASE)
    if sha(base) != BASE_SHA:
        raise ValueError('navigation_publisher_drift')
    files = []
    payloads = {}
    for name, target in TARGETS.items():
        path = f'{RELEASE}/{name}'
        data = blob(source_commit, path)
        before = previous[target]
        if name in NEW_FILES:
            if before is not None:
                raise ValueError('customer_zone_new_target_exists: ' + target)
        elif name == 'frontend/index.html':
            active = (capture / 'index.html').read_bytes()
            if sha(active) != before:
                raise ValueError('customer_zone_active_index_capture')
            data = preserve_nav_versions(active, blob(previous_commit, path), data)
        elif before != sha(blob(previous_commit, path)):
            raise ValueError('customer_zone_active_source_drift: ' + target)
        files.append(dict(candidate=name, target=target, beforeSha256=before, sha256=sha(data),
                          owner='0:0', mode='0o644'))
        payloads['candidate/' + name] = data
    manifest = dict(schemaVersion=1, scope=SCOPE, sourceCommit=source_commit, releaseReady=False,
                    businessWrites=False, timersChanged=False, runtimeRequired=RUNTIME, files=files,
                    unchangedRequired=[])
    payloads.update({'release_navigation_base.py': base,
                     'customer_zone_delta.py': blob(source_commit, f'{RELEASE}/deploy/customer_zone_delta.py'),
                     'maintenance_release.py': blob(source_commit, f'{RELEASE}/deploy/maintenance_release.py'),
                     'approved-manifest.json': (json.dumps(manifest, indent=2) + '\n').encode()})
    stage.mkdir()
    for name, data in payloads.items():
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return manifest


def publisher(stage=HERE):
    raw = (stage / 'release_navigation_base.py').read_bytes()
    if sha(raw) != BASE_SHA:
        raise ValueError('navigation_publisher_drift')
    base = types.ModuleType('customer_zone_navigation_publisher')
    base.__file__ = str(stage / 'release_navigation_base.py')
    exec(compile(raw, base.__file__, 'exec'), base.__dict__)
    base.DEEP_SCOPE, base.DEEP_TARGETS = SCOPE, TARGETS
    validation_scope = SCOPE + '-validate'
    base.expected_files = lambda manifest: set(TARGETS) if manifest.get('scope') in (SCOPE, validation_scope) else set()
    base.target_for = TARGETS.__getitem__
    original_validate = base.validate

    def validate(manifest, candidate_stage):
        if (manifest.get('scope') != SCOPE or manifest.get('timersChanged') is not False
                or manifest.get('businessWrites') is not False or manifest.get('runtimeRequired') != RUNTIME
                or not re.fullmatch(r'[a-f0-9]{40}', manifest.get('sourceCommit', ''))):
            raise ValueError('customer_zone_exact_release_scope')
        files = original_validate(dict(manifest, scope=validation_scope), candidate_stage)
        if any((row['beforeSha256'] is None) != (row['candidate'] in NEW_FILES)
               or row['owner'] != '0:0' or row['mode'] != '0o644' for row in files):
            raise ValueError('customer_zone_exact_release_files')
        return files

    def restart(manifest, admission_fence=None):
        if manifest.get('scope') != SCOPE:
            raise ValueError('customer_zone_exact_release_scope')
        subprocess.run(['systemctl', 'restart', UNIT], check=True, timeout=30)
        subprocess.run(['systemctl', 'is-active', '--quiet', UNIT], check=True, timeout=20)

    base.validate, base.restart_for = validate, restart
    bind_static_permissions(base)
    return base


if __name__ == '__main__':
    import sys

    if sys.argv[1:2] == ['prepare']:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('prepare')
        for name in ('repo', 'capture', 'stage'):
            parser.add_argument('--' + name, required=True, type=Path)
        parser.add_argument('--commit', required=True)
        parser.add_argument('--previous', required=True)
        args = parser.parse_args()
        print(json.dumps(prepare(args.repo, args.commit, args.previous, args.capture, args.stage)))
    else:
        publisher().main()
