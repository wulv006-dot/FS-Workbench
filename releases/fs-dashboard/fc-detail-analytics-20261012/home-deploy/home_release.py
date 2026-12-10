"""Prepare or apply this exact 187 payload through the existing FC release journal."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
SCOPE = 'fs-home-precompute-20261210'
RUNTIME = '/opt/fs-exact-range-20261001/'
UNITS = ('fs-home-precompute.service', 'fs-home-precompute.timer')
NAMES = ('fc_detail.py','fc_detail_reader.py','fc_dashboard.py','home_snapshot.py','home_runtime.py','home_source.py','home_worker.py')
TARGETS = {**{n:RUNTIME+n for n in NAMES}, **{n:'/etc/systemd/system/'+n for n in UNITS}}
BEFORE = {'fc_detail.py':'7874e6ca9bf3dfa75328e789367d38d61ee3ca13f0c17cb3dab12d51efb595a2',
          'fc_detail_reader.py':'f7934cbe19c405ccda41088d192001114910916649d9d355504e8e0030808211',
          'fc_dashboard.py':'a0ff7f4f5cd7c8e26cad7c8a10e9ed1b6de32fb598921ab4be6467d2df4a743f'}
BUSINESS = '5ec1ac5ca2204f913f27f9b68a414d72e764e9c9bb3d563ee5a4aabdf4091475'
BASE = HERE.parent / 'deploy/release_navigation.py'


def publisher():
    path = HERE/'release_navigation.py' if (HERE/'release_navigation.py').is_file() else BASE
    spec = importlib.util.spec_from_file_location('fc_existing_release',path)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    base.expected_files = lambda m: set(TARGETS) if m.get('scope') == SCOPE else set()
    base.target_for = TARGETS.__getitem__
    validate = base.validate
    def exact(m, stage):
        if (m.get('scope') != SCOPE or m.get('businessWrites') is not False or m.get('timersChanged') is not True
                or any(r['beforeSha256'] != BEFORE.get(r['candidate']) for r in m['files'])):
            raise ValueError('wrong_home_release_scope_or_baseline')
        return validate(m,stage)
    base.validate = exact
    collector_lock = base.live_lock
    base.live_lock = lambda manifest, root: collector_lock({'scope':base.DETAIL_SCOPE},root)
    return base


def prepare(output):
    output.mkdir(parents=True,exist_ok=False)
    candidate = output/'candidate'
    candidate.mkdir()
    files=[]
    for name,target in TARGETS.items():
        src = HERE/name if name in UNITS else HERE.parent/'source'/name
        payload = src.read_bytes().replace(b'\r\n',b'\n')
        (candidate/name).write_bytes(payload)
        files.append(dict(candidate=name,target=target,beforeSha256=BEFORE.get(name),sha256=hashlib.sha256(payload).hexdigest()))
    m = dict(schemaVersion=1,scope=SCOPE,businessWrites=False,timersChanged=True,releaseReady=True,files=files,
             runtimeRequired={u:{'ActiveState':'active'} for u in ('fs-business-range.service','fs-order-session.service')},
             unchangedRequired=[{'path':'/var/www/dashboard/index.html','sha256':BUSINESS},
                                {'path':RUNTIME+'fc_detail_model.py',
                                 'sha256':'9fc7fcfc924951d159725ac71fabe688d483bbe3f8175025746fb1d27f3c7386'}])
    publisher().validate(m,output)
    (output/'approved-manifest.json').write_bytes((json.dumps(m,indent=2)+'\n').encode('utf-8'))
    shutil.copyfile(BASE,output/'release_navigation.py')
    shutil.copyfile(__file__,output/'home_release.py')


if __name__ == '__main__':
    import sys
    if sys.argv[1:2] == ['prepare']:
        parser=argparse.ArgumentParser()
        parser.add_argument('prepare')
        parser.add_argument('output',type=Path)
        prepare(parser.parse_args().output)
    elif sys.argv[1:2] in (['inspect'],['apply'],['rollback']):
        publisher().main()
    else:
        raise SystemExit('prepare OUTPUT | inspect | apply | rollback')
