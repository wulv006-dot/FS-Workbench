"""Stage the G0-2 reader and local preheat through the existing 187 publisher."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

from home_release import BASE, BUSINESS, HERE, RUNTIME, SERVICE, publisher

SCOPE = 'fs-home-closed-20261210'
TARGETS = {name: RUNTIME + name for name in ('fc_detail.py', 'home_closed.py', 'home_closed_store.py')}
TARGETS[SERVICE] = '/etc/systemd/system/' + SERVICE
BEFORE = {'fc_detail.py': '3a2606bdb33540de13855bb543f001d62443de17413eb8d4278c361031b9881b',
          SERVICE: '93b565efbfa193be93a666f412deae5e668f844f7e84870ee8325c70ee26aa77'}
PROTECTED = {'/var/www/dashboard/index.html': BUSINESS,
             '/var/www/dashboard/fs-home/index.html': 'f628d0b9847ac5a976a3e0a3933dd3b8c6d05ce81b5e0511116594197669404a',
             RUNTIME + 'home_worker.py': '448fae438865b9a18cd3c053a290542c7120abf2c72a7a5a2d24ad8c5e56050d',
             RUNTIME + 'home_runtime.py': 'c42b3837d71686ffb05b04fb789df564e2ca96dfcbf00052ef1990c22c5f01af'}


def release():
    return publisher(scope=SCOPE, targets=TARGETS, before=BEFORE, timers_changed=False)


def prepare(output):
    output.mkdir(parents=True, exist_ok=False)
    directory = output / 'candidate'
    directory.mkdir()
    files = []
    for name, target in TARGETS.items():
        src = HERE / name if name == SERVICE else HERE.parent / 'source' / name
        raw = src.read_bytes().replace(b'\r\n', b'\n')
        if name == SERVICE:
            if hashlib.sha256(raw).hexdigest() != BEFORE[SERVICE]:
                raise ValueError('home_unit_baseline_changed')
            start = b'ExecStart=/opt/python39/bin/python3 -B /opt/fs-exact-range-20261001/home_worker.py'
            if raw.count(start) != 1:
                raise ValueError('home_worker_entry_changed')
            precompute = b'ExecStartPre=-/opt/python39/bin/python3 -B /opt/fs-exact-range-20261001/home_closed_store.py'
            raw = raw.replace(start, precompute + b'\n' + start)
        (directory / name).write_bytes(raw)
        files.append(dict(candidate=name, target=target, sha256=hashlib.sha256(raw).hexdigest(),
                          beforeSha256=BEFORE.get(name)))
    manifest = dict(schemaVersion=1, scope=SCOPE, businessWrites=False, timersChanged=False, releaseReady=True,
                    files=files, runtimeRequired={'fs-business-range.service':{'ActiveState':'active'}},
                    unchangedRequired=[dict(path=p,sha256=sha) for p,sha in PROTECTED.items()])
    release().validate(manifest, output)
    (output / 'approved-manifest.json').write_bytes((json.dumps(manifest, indent=2) + '\n').encode('utf-8'))
    shutil.copyfile(BASE, output / 'release_navigation.py')
    for name in ('home_release.py', 'home_closed_release.py'):
        shutil.copyfile(HERE / name, output / name)


if __name__ == '__main__':
    if sys.argv[1:2] == ['prepare']:
        parser = argparse.ArgumentParser()
        parser.add_argument('prepare')
        parser.add_argument('output', type=Path)
        prepare(parser.parse_args().output)
    elif sys.argv[1:2] in (['inspect'], ['apply'], ['rollback']):
        release().main()
    else:
        raise SystemExit('prepare OUTPUT | inspect | apply | rollback')
