"""Release binding for the admin-only coins.pricing_parameters operation on 187."""
import argparse
from difflib import SequenceMatcher
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[4]
ADAPTER = REPO / 'docs/planning/fc27-weekly-console-20261109/deploy/preview-prices/release.py'
FROZEN = REPO / 'releases/fs-dashboard/traffic-hermes-20261017/source-tabs-20261019'
IMAGE_RELEASE = REPO / 'releases/fs-dashboard/fc-project-review/connector_release.py'
CONNECTOR = HERE.parent / 'connector'
SOURCE = 'd7b0d4d671e7ce13c806dc219bc8584f31798d54'
BASE_IMAGE = 'sha256:cf4e5abb428ac4a15b64122e9e12b09e4e70cc5a51a2895cf55b08687f495229'
BASE_CONFIG_IMAGE = 'sha256:351328b31f101affa0715ecc18f6904e24b0984970e85d76b77c14aede191b63'
BASE_TAG = 'fs-data-connector:coins-pricing-base-cf4e5abb428a'
UNIT_SHA = '85d71baf2204f8faf4dd100b5e33a88a187cbbeadd0fa37ace41da1837a9d79a'
OPERATION = 'coins.pricing_parameters'
BEFORE = {
    'range_api.py': '2e9f3e035b7db8b9bac2417fdd2bbac4d76f88fc70cc7bca951aa29c886bf741',
    'coins_pricing_parameters.py': None,
    'backend.py': '297aa080c64ef1f18d4d3a620a361a43037ec5f7b33a867e391ec53531ff7b76',
    'catalog.json': '521677800292810cc89741759358d6bc9221cf79703941d2900916c5b491b190',
}
AFTER = {
    'range_api.py': '8e7f365eeb7d02d0be0b3de9cd6d47bcd2258fa8ff5b0ce096f4df7b01eb0ba6',
    'coins_pricing_parameters.py': '7137efba793b48667f74997ef2e5649fc995a2f0cf2b5d7cc925371e6e125bfd',
    'backend.py': '7eb2b4640eec798d2228cff0aaedcc1074a8d9442919a6a562b3d53a2a45eb57',
    'catalog.json': 'f5b481070bf4bffca7781b090098e4ef4ccea5c3d525a6a1025af144c2674295',
}
RANGE = {'reader/' + name: '/opt/fs-exact-range-20261001/' + name
         for name in ('range_api.py', 'coins_pricing_parameters.py')}
PROTECTED = {
    '/var/www/dashboard/index.html': '5ec1ac5ca2204f913f27f9b68a414d72e764e9c9bb3d563ee5a4aabdf4091475',
    '/etc/systemd/system/fs-business-range.service': '87b1eafebc1a01179bb50f77e05b04364c3cb3cc784e706b9dcc0f1f87497439',
    '/opt/fc27-cloud-browser/fc_pricing_v3/scheduler.py': '74cbe993c8b02eb324a463c5cce7d82cd5703157476ba03e9a8a186bc0194498',
    '/opt/fc27-cloud-browser/fc27_cloud_api.py': '2986c6a8e08682f95aff12a0d9f131a97b140b37d5911fd45377ffa7e92dd438',
}
IMAGE_FILES = ('catalog.json', 'backend.py')
DOCKERFILE = (f'FROM {BASE_TAG}\nCOPY backend.py catalog.json /app/fs_mcp_connector/\n'
              f'LABEL org.opencontainers.image.revision="{SOURCE}" fs.previous-image="{BASE_IMAGE}"\n').encode()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(name, data, pins):
    if digest(data) != pins[name]:
        raise ValueError('release payload drift: ' + name)
    return data


def source_bytes(path):
    return path.read_bytes().replace(b'\r\n', b'\n')


def module_at(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def range_adapter():
    adapter = module_at(ADAPTER)
    adapter.TARGETS = RANGE
    adapter.ROLLBACK_BASELINES = {target: BEFORE[Path(rel).name] for rel, target in RANGE.items()}
    adapter.UNITS = ('fs-business-range.service',)
    return adapter


def image_adapter():
    adapter = module_at(IMAGE_RELEASE)
    adapter.BASE, adapter.BASE_TAG = BASE_IMAGE, BASE_TAG
    adapter.STAGE_BASE_TAG = True
    adapter.BACKUP_PREFIX = 'coins-pricing-'

    def verify_image(image_id, source_commit):
        base = adapter.image_inspect(BASE_IMAGE)
        if (source_commit != SOURCE or base['Id'] != BASE_IMAGE or
                base['Config'].get('Image') != BASE_CONFIG_IMAGE):
            raise ValueError('pricing_card_image_baseline_drift')
        # The 187 BuildKit result has an explicit empty Config.Image. Compare
        # the complete configuration, including all inherited runtime fields.
        labels = {**(base['Config']['Labels'] or {}), 'org.opencontainers.image.revision': SOURCE,
                  'fs.previous-image': BASE_IMAGE}
        expected = dict(base['Config'], Image='', Labels=labels)
        image = adapter.image_inspect(image_id)
        layers = image['RootFS']['Layers']
        if (image['Id'] != image_id or len(layers) != len(base['RootFS']['Layers']) + 1 or
                layers[:-1] != base['RootFS']['Layers'] or image['Config'] != expected):
            raise ValueError('derived_image_changed_beyond_connector_payload')

    adapter.verify_image = verify_image
    return adapter


def manifest():
    return dict(schemaVersion=1, scope=range_adapter().SCOPE, releaseReady=True,
                sourceCommit=SOURCE, businessWrites=False, timersChanged=False,
                runtimeRequired={s: {'ActiveState': 'active'} for s in ('nginx.service', 'fs-marketing-range.service')},
                unchangedRequired=[dict(path=p, sha256=h) for p, h in PROTECTED.items()],
                files=[dict(candidate=rel, target=target, beforeSha256=BEFORE[Path(rel).name],
                            sha256=AFTER[Path(rel).name]) for rel, target in RANGE.items()])


def insert_patch(live, old, new):
    before, after = old.splitlines(True), new.splitlines(True)
    for kind, i, j, a, b in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if kind == 'equal':
            continue
        if kind != 'insert':
            raise ValueError('reviewed change must be insert-only')
        left, right = b''.join(before[max(0, i-2):i]), b''.join(before[j:j+2])
        if live.count(left + right) != 1:
            raise ValueError('reviewed insertion context absent or ambiguous')
        live = live.replace(left + right, left + b''.join(after[a:b]) + right, 1)
    return live


def git_blob(commit, path):
    return subprocess.check_output(['git', 'show', commit + ':' + path], cwd=REPO)


def unit_template(raw):
    if digest(raw) != UNIT_SHA or raw.count(BASE_IMAGE.encode()) != 1:
        raise ValueError('unit baseline drift')
    return raw.replace(BASE_IMAGE.encode(), b'@IMAGE_ID@')


def prepare(stage, capture, binding_commit):
    # Prepare from a clean checkout of the release-binding commit or its merged main.
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPO, text=True).strip()
    if head != binding_commit:
        raise ValueError('binding commit differs from checkout')
    reader_source = 'releases/fs-dashboard/dashboard-refresh-20261025/source/'
    files = {}
    for name, path in [('range_api.py', reader_source + 'range_api.py'), ('backend.py', 'fs_mcp_connector/backend.py')]:
        live = checked(name, (capture / name).read_bytes(), BEFORE)
        files[name] = insert_patch(live, git_blob(SOURCE + '^', path), git_blob(SOURCE, path))
    name = 'coins_pricing_parameters.py'
    files[name] = git_blob(SOURCE, reader_source + name)
    catalog = json.loads(checked('catalog.json', (capture / 'catalog.json').read_bytes(), BEFORE))
    reviewed = json.loads(git_blob(SOURCE, 'fs_mcp_connector/catalog.json'))
    operation, = [row for row in reviewed['operations'] if row['name'] == OPERATION]
    index, = [i for i, row in enumerate(catalog['operations']) if row['name'] == 'coins.monitor']
    catalog['operations'].insert(index, operation)
    coverage, = [row for row in catalog['coverage'] if row['module'] == 'coins']
    coverage['operations'] += 1
    files['catalog.json'] = encode(catalog)
    template = unit_template((capture / 'unit.before').read_bytes())
    for name, data in files.items():
        checked(name, data, AFTER)
    stage.mkdir(mode=0o700)
    for folder in ('candidate/reader', 'image', 'publisher'):
        (stage / folder).mkdir(parents=True)
    for name, data in files.items():
        parent = 'image' if name in IMAGE_FILES else 'candidate/reader'
        (stage / parent / name).write_bytes(data)
    (stage / 'image/Dockerfile').write_bytes(DOCKERFILE)
    for name in image_adapter().PUBLISHER_FILES:
        data = template if name.endswith('.service.in') else source_bytes(CONNECTOR / name)
        (stage / 'publisher' / name).write_bytes(data)
    (stage / 'targets.json').write_bytes(encode(RANGE))
    (stage / 'manifest.json').write_bytes(encode(manifest()))
    (stage / 'binding-commit').write_text(binding_commit, encoding='ascii')
    return digest(encode(manifest()))


class CompletedRangeRollback(Exception):
    """The original publisher verified this journal under its release lock."""


def track_range_rollback(base):
    original_restore, original_restart = base.rollback_journal, base.restart_for
    pending = None

    def restore(backup, journal, root):
        nonlocal pending
        if journal['status'] == 'rolled-back':
            if journal.get('pricingRangeRollbackActivated'):
                raise CompletedRangeRollback()
            # A crash can leave files restored but restart unconfirmed. Only
            # resume that restart while every restored baseline is still live.
            if any(base.digest(base.rooted(root, r['target'])) != r['beforeSha256'] for r in journal['files']):
                raise ValueError('unconfirmed_rollback_baseline_drift')
        original_restore(backup, journal, root)
        pending = backup, journal

    def restart(manifest, fence=None):
        original_restart(manifest, fence)
        if pending is not None:
            backup, journal = pending
            journal['pricingRangeRollbackActivated'] = True
            base.journal_write(backup, journal)

    base.rollback_journal, base.restart_for = restore, restart


def range_action(action, stage, approval=None, release_id=None):
    adapter = range_adapter()
    if action == 'inflight':
        return adapter.observations()
    raw = (stage / 'manifest.json').read_bytes()
    if raw != encode(manifest()):
        raise ValueError('range manifest drift')
    base = adapter.load(stage)
    if action == 'inspect':
        return dict(publisher=base.inspect(json.loads(raw), stage), inflight=adapter.observations())
    if digest(raw) != approval or not re.fullmatch(r'nav-[0-9]{8}T[0-9]{6}Z', release_id or ''):
        raise ValueError('exact manifest SHA and release ID required')
    track_range_rollback(base)
    if action == 'range-apply':
        return base.apply(json.loads(raw), stage, approval, raw, release_id)
    backup = Path('/var/backups/fs-navigation-20261006') / release_id
    try:
        return base.rollback(backup, approval)
    except CompletedRangeRollback:
        return dict(status='already-rolled-back', backup=str(backup))


def connector(stage):
    adapter = image_adapter()
    for name in adapter.PUBLISHER_FILES:
        raw = (stage / 'publisher' / name).read_bytes()
        if name.endswith('.service.in'):
            if unit_template(raw.replace(b'@IMAGE_ID@', BASE_IMAGE.encode())) != raw:
                raise ValueError('publisher unit drift')
        elif raw != source_bytes(CONNECTOR / name):
            raise ValueError('existing connector publisher drift: ' + name)
    binding = adapter.commit_id((stage / 'binding-commit').read_text(encoding='ascii'))
    return adapter, adapter.updater(stage, dict(source_commit=SOURCE, merged_commit=binding))


def image_payload(image_id, pins):
    paths = {'/app/fs_mcp_connector/' + name: pins[name] for name in IMAGE_FILES}
    output = subprocess.check_output(['docker', 'run', '--rm', '--read-only', '--network=none', '--entrypoint',
                                      'sha256sum', image_id, *paths], text=True)
    actual = {path: sha for sha, path in (line.split() for line in output.splitlines())}
    if actual != paths:
        raise ValueError('connector image files drift')


def connector_container(base):
    ids = base.run(['docker', 'ps', '-aq', '--filter', 'name=^/fs-data-connector$']).splitlines()
    if len(ids) > 1:
        raise ValueError('connector_container_ambiguous')
    if ids:
        running, = json.loads(base.run(['docker', 'inspect', ids[0]]))
        return running['Image'], running['State']['Running']
    unit = base.run(['systemctl', 'show', 'fs-data-connector.service', '--no-pager', '-p', 'ActiveState'])
    if unit.strip() not in ('ActiveState=failed', 'ActiveState=inactive'):
        raise ValueError('missing_container_requires_stopped_or_failed_unit')
    return None, False


def rollback_image(updater, image_id):
    base = updater.base
    with base.locks():
        receipt = json.loads((updater.BACKUP / 'receipt.json').read_bytes())
        before = (updater.BACKUP / 'unit.before').read_bytes()
        unit_template(before)
        after = updater.image_unit(before, image_id)
        identity = dict(image_before=BASE_IMAGE, image_after=image_id,
                        source_commit=updater.REVISION, merged_commit=updater.MERGED_COMMIT,
                        unit_before_sha256=digest(before), unit_after_sha256=digest(after))
        if any(receipt.get(k) != v for k, v in identity.items()):
            raise ValueError('connector rollback receipt drift')
        live = base.UNIT.read_bytes()
        if live not in (before, after):
            raise ValueError('connector unit drift')
        image, running = connector_container(base)
        if image not in (None, BASE_IMAGE, image_id):
            raise ValueError('running_image_drift')
        if receipt['status'] == 'rolled_back_oauth_preserved':
            if live != before or (image, running) != (BASE_IMAGE, True):
                raise ValueError('completed_rollback_drift')
            return 'already_rolled_back'
        if receipt['status'] not in ('prepared', 'updated_anonymous_entry_verified',
                                     'failed_reconcile_same_update', 'rolling_back'):
            raise ValueError('unexpected_rollback_receipt_state')
        if receipt['status'] == 'updated_anonymous_entry_verified' and (live != after or image == BASE_IMAGE):
            raise ValueError('verified_connector_update_drift')
        if live == before and image == image_id and receipt['status'] != 'rolling_back':
            raise ValueError('rollback_intent_required_for_restored_unit')
        receipt['status'] = 'rolling_back'
        updater.write_receipt(receipt)
        if live != before:
            base.atomic(base.UNIT, before, 0o644)
        base.run(['systemctl', 'daemon-reload'])
        base.run(['systemctl', 'restart', 'fs-data-connector.service'])
        receipt['rollback_smoke'] = updater.verify_public()
        if base.UNIT.read_bytes() != before or connector_container(base) != (BASE_IMAGE, True):
            raise ValueError('restored_connector_readback_failed')
        receipt['status'] = 'rolled_back_oauth_preserved'
        updater.write_receipt(receipt)
        return 'rolled_back'


def image_action(action, stage):
    adapter, updater = connector(stage)
    record = stage / 'built-image'
    if action == 'build':
        image = stage / 'image'
        if {p.name for p in image.iterdir()} != {*IMAGE_FILES, 'Dockerfile'} or (image / 'Dockerfile').read_bytes() != DOCKERFILE:
            raise ValueError('Docker build context drift')
        for name in IMAGE_FILES:
            checked(name, (image / name).read_bytes(), AFTER)
        image_payload(BASE_IMAGE, BEFORE)
        image_id = adapter.build(stage, SOURCE)
        image_payload(image_id, AFTER)
        with record.open('x', encoding='ascii') as stream:
            stream.write(image_id)
        return image_id
    image_id = record.read_text(encoding='ascii')
    if not re.fullmatch(r'sha256:[a-f0-9]{64}', image_id):
        raise ValueError('local reviewed build ID required')
    adapter.verify_image(image_id, SOURCE)
    image_payload(BASE_IMAGE, BEFORE)
    image_payload(image_id, AFTER)
    if action == 'image-rollback':
        return rollback_image(updater, image_id)
    if action == 'image-check':
        before, after = updater.check(image_id)
        return dict(unit_before=digest(before), unit_after=digest(after), image=image_id)
    updater.apply(image_id)
    return 'applied'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest='action', required=True)
    for action in ('prepare', 'inspect', 'inflight', 'range-apply', 'range-rollback', 'build',
                   'image-check', 'image-apply', 'image-rollback'):
        cmd = actions.add_parser(action)
        cmd.add_argument('stage', type=Path)
        if action == 'prepare':
            cmd.add_argument('capture', type=Path)
            cmd.add_argument('binding_commit')
        if action in ('range-apply', 'range-rollback'):
            cmd.add_argument('approval')
            cmd.add_argument('release_id')
    args = parser.parse_args()
    if args.action == 'prepare':
        result = prepare(args.stage, args.capture, args.binding_commit)
    elif args.action in ('inspect', 'inflight', 'range-apply', 'range-rollback'):
        result = range_action(args.action, args.stage, getattr(args, 'approval', None), getattr(args, 'release_id', None))
    else:
        result = image_action(args.action, args.stage)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
