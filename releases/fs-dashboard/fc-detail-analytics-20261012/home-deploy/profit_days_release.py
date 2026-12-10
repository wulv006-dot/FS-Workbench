"""Stage the profit-day prewarm for the existing homepage service and release journal."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys

from home_release import BASE, BUSINESS, HERE, RUNTIME, SERVICE, publisher
from profit_days_rollback import install_guard

WORKER = 'home_profit_days.py'
DROP_IN = '56-profit-days.conf'
READER = 'profit_queries.py'
CLEANUP = 'fs_cleanup.py'
TARGETS = {name: RUNTIME + name for name in (WORKER, READER, CLEANUP)}
TARGETS[DROP_IN] = '/etc/systemd/system/' + SERVICE + '.d/' + DROP_IN
BEFORE = {READER: '9b043ed25d165d859bbc1728bc5ceb24cb6432b37387d1de3f6771e1c6dfe805',
          CLEANUP: '4c36e90998cdb9bd79aeeefe1bdda12b1ced345c255b6e990a3ea440126d637b'}
PROTECTED = {'/var/www/dashboard/index.html': BUSINESS,
             '/etc/systemd/system/' + SERVICE: '734e10eb0e808db463cda9b471780d7987c515e967f8260eca90cf548c1c2437'}
SCOPE = 'fs-closed-profit-days-20261210'


def release():
    pub = publisher(scope=SCOPE, targets=TARGETS, before=BEFORE, timers_changed=False)
    install_guard(pub, RUNTIME, READER)
    return pub


def prepare(output):
    output.mkdir(parents=True, exist_ok=False)
    candidate = output / 'candidate'
    candidate.mkdir()
    files = []
    releases = HERE.parent.parent
    for name, source in ((WORKER, HERE.parent/'source'/WORKER),
                         (READER, releases/'shipping-profit-20261024/source'/READER),
                         (CLEANUP, releases/'fs-revision-20261015/cleanup/candidate'/CLEANUP), (DROP_IN, HERE/DROP_IN)):
        body = source.read_bytes().replace(b'\r\n', b'\n')
        (candidate / name).write_bytes(body)
        files.append(dict(candidate=name, target=TARGETS[name], beforeSha256=BEFORE.get(name),
                          sha256=hashlib.sha256(body).hexdigest()))
    manifest = dict(schemaVersion=1, scope=SCOPE, files=files, releaseReady=True, businessWrites=False,
                    timersChanged=False, unchangedRequired=[dict(path=p, sha256=h) for p,h in PROTECTED.items()])
    release().validate(manifest, output)
    (output/'approved-manifest.json').write_bytes((json.dumps(manifest, indent=2)+'\n').encode())
    for source in (BASE, HERE/'home_release.py', HERE/'profit_days_rollback.py', Path(__file__)):
        shutil.copyfile(source, output/source.name)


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
