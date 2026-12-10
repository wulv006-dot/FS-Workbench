"""Prepare or apply this exact 187 payload through the existing FC release journal."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import time
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
SCOPE = 'fs-home-precompute-20261210'
RUNTIME = '/opt/fs-exact-range-20261001/'
UNITS = ('fs-home-precompute.service', 'fs-home-precompute.timer')
NAMES = ('fc_detail.py','fc_detail_reader.py','fc_dashboard.py','home_snapshot.py','home_runtime.py','home_source.py','home_worker.py')
TARGETS = {**{n:RUNTIME+n for n in (*NAMES,'range_api.py')}, **{n:'/etc/systemd/system/'+n for n in UNITS}}
BEFORE = {'fc_detail.py':'7874e6ca9bf3dfa75328e789367d38d61ee3ca13f0c17cb3dab12d51efb595a2',
          'range_api.py':'8e7f365eeb7d02d0be0b3de9cd6d47bcd2258fa8ff5b0ce096f4df7b01eb0ba6',
          'fc_detail_reader.py':'f7934cbe19c405ccda41088d192001114910916649d9d355504e8e0030808211',
          'fc_dashboard.py':'a0ff7f4f5cd7c8e26cad7c8a10e9ed1b6de32fb598921ab4be6467d2df4a743f'}
BUSINESS = '5ec1ac5ca2204f913f27f9b68a414d72e764e9c9bb3d563ee5a4aabdf4091475'
BASE = HERE.parent / 'deploy/release_navigation.py'
TIMER = 'fs-home-precompute.timer'
SERVICE = 'fs-home-precompute.service'
HOME_PAGE = Path('/var/www/dashboard/fs-home/index.html')
UI_SHA = '39711cee2b2be1dc59fda215a789dbdbc350b6a5dea7bef879c8b0bf4da25ebb'


def publisher(*, scope=SCOPE, targets=TARGETS, before=BEFORE, timers_changed=True):
    path = HERE/'release_navigation.py' if (HERE/'release_navigation.py').is_file() else BASE
    spec = importlib.util.spec_from_file_location('fc_existing_release',path)
    base = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(base)
    base.expected_files = lambda m: set(targets) if m.get('scope') == scope else set()
    base.target_for = targets.__getitem__
    validate = base.validate
    def exact(m, stage):
        if (m.get('scope') != scope or m.get('businessWrites') is not False or m.get('timersChanged') is not timers_changed
                or any(r['beforeSha256'] != before.get(r['candidate']) for r in m['files'])):
            raise ValueError('wrong_home_release_scope_or_baseline')
        return validate(m,stage)
    base.validate = exact
    collector_lock = base.live_lock
    base.live_lock = lambda manifest, root: collector_lock({'scope':base.DETAIL_SCOPE},root)
    return base


def range_health(active):
    payload = active.read_bytes()
    if hashlib.sha256(payload).hexdigest() != BEFORE['range_api.py']:
        raise ValueError('range_runtime_baseline_changed')
    before = b"  if uri.path=='/health':self.reply(200,{'ok':True,'service':'fs-business-range'"
    after = (b"  if uri.path=='/health':\n   from home_snapshot import legacy_pending\n"
             b"   self.reply(200,{'ok':True,'homeLegacyPending':legacy_pending(FC_DETAIL,SUMMARY),'service':'fs-business-range'")
    if payload.count(before) != 1:
        raise ValueError('range_health_route_changed')
    result = payload.replace(before,after)
    compile(result,'range_api.py','exec')
    return result


def prepare(output, active_range):
    health = range_health(active_range)
    output.mkdir(parents=True,exist_ok=False)
    candidate = output/'candidate'
    candidate.mkdir()
    files=[]
    for name,target in TARGETS.items():
        src = HERE/name if name in UNITS else HERE.parent/'source'/name
        payload = health if name=='range_api.py' else src.read_bytes().replace(b'\r\n',b'\n')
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


def unit_state(unit):
    value = subprocess.check_output(['systemctl','show','-p','ActiveState',unit],text=True).strip()
    return value.partition('=')[2]


def arm_timer(ui_stage, approved, *, root=Path('/')):
    manifest = (ui_stage/'manifest.json').read_bytes()
    if hashlib.sha256(manifest).hexdigest() != approved or approved != UI_SHA:
        raise ValueError('ui_manifest_mismatch')
    files = json.loads(manifest)['files']
    installed = root/HOME_PAGE.as_posix().lstrip('/')
    if (len(files) != 1 or files[0]['target'] != HOME_PAGE.as_posix()
            or hashlib.sha256(installed.read_bytes()).hexdigest() != files[0]['sha256']):
        raise ValueError('read_only_home_not_installed')
    with urlopen('http://127.0.0.1:8931/health',timeout=2) as response:
        health = json.load(response)
    if health.get('ok') is not True or health.get('homeLegacyPending') is not False:
        raise ValueError('wait_for_legacy_range_jobs')
    subprocess.run(['systemctl','enable',TIMER],check=True)
    subprocess.run(['systemctl','start',TIMER],check=True)
    if unit_state(TIMER) != 'active':
        raise RuntimeError('timer_activation_unconfirmed')


def disarm_timer():
    subprocess.run(['systemctl','stop',TIMER],check=True)
    subprocess.run(['systemctl','disable',TIMER],check=True)
    if unit_state(TIMER) != 'inactive':
        raise RuntimeError('timer_stop_unconfirmed')
    deadline = time.monotonic()+30*60
    while True:
        # An already enqueued start can still be waiting on a dependency with ActiveState=inactive.
        jobs = subprocess.check_output(['systemctl','list-jobs','--no-legend','--no-pager'],text=True)
        queued = any(len(fields)>1 and fields[1]==SERVICE for fields in map(str.split,jobs.splitlines()))
        if not queued and unit_state(SERVICE) in ('inactive','failed'):
            return
        if time.monotonic() >= deadline:
            raise RuntimeError('worker_still_active_keep_read_only_home')
        time.sleep(1)


if __name__ == '__main__':
    import sys
    if sys.argv[1:2] == ['prepare']:
        parser=argparse.ArgumentParser()
        parser.add_argument('prepare')
        parser.add_argument('output',type=Path)
        parser.add_argument('--active-range',type=Path,required=True)
        args=parser.parse_args()
        prepare(args.output,args.active_range)
    elif sys.argv[1:2] == ['arm-timer']:
        parser=argparse.ArgumentParser()
        parser.add_argument('command')
        parser.add_argument('ui_stage',type=Path)
        parser.add_argument('approved_ui_manifest_sha')
        args=parser.parse_args()
        arm_timer(args.ui_stage,args.approved_ui_manifest_sha)
    elif sys.argv[1:] == ['disarm-timer']:
        disarm_timer()
    elif sys.argv[1:2] in (['inspect'],['apply'],['rollback']):
        publisher().main()
    else:
        raise SystemExit('prepare OUTPUT --active-range FILE | inspect | apply | arm-timer UI_STAGE UI_SHA | disarm-timer | rollback')
