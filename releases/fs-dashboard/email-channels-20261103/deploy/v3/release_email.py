"""Scoped adapter for the existing frozen publisher; retains locks/CAS/journal/rollback."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import types

HERE = Path(__file__).resolve().parent
BASE = Path('/opt/fs-release-stage/traffic-source-tabs-20261019-v3')
SCOPE = 'email-channels-20261103-v3'
CALLBACK_SCOPE = 'email-channels-callback-20261206'
TARGETS = {'market_worker.py':'/opt/marketing-worker/market_worker.py',
           'email_channels.py':'/opt/marketing-worker/email_channels.py',
           'marketing.html':'/opt/marketing-worker/web/marketing.html',
           'iggm-web.conf':'/etc/nginx/conf.d/iggm-web.conf'}
CALLBACK_FILE = 'email_channels.py'
CALLBACK_PROTECTED = {path for name, path in TARGETS.items() if name != CALLBACK_FILE}
CALLBACK_PROTECTED.add('/var/www/dashboard/index.html')

def publisher(scope=SCOPE):
    if scope not in (SCOPE, CALLBACK_SCOPE):
        raise ValueError('unknown email scope')
    callback_only = scope == CALLBACK_SCOPE
    targets = {CALLBACK_FILE: TARGETS[CALLBACK_FILE]} if callback_only else TARGETS
    source = BASE / 'release_source_tabs.py'
    module = types.ModuleType('email_existing_publisher')
    module.__file__ = str(source)
    exec(compile(source.read_bytes(),str(source),'exec'),module.__dict__)
    module.SCOPE = scope
    module.TARGETS = targets
    pub = module.publisher()
    pub.locks = pub.ui_only_locks
    original_guards = pub.guards
    original_validate = pub.validate
    def validate(manifest, stage):
        files = original_validate(manifest, stage)
        if callback_only and (
            {row['path'] for row in manifest['unchangedRequired']} != CALLBACK_PROTECTED
            or not re.fullmatch(r'[a-f0-9]{40}', manifest.get('sourceCommit', ''))
            or files[0]['beforeSha256'] is None
        ):
            raise ValueError('email callback release boundary')
        return files
    def guards(manifest,root,reader_stopped=False):
        original_guards(manifest,root,reader_stopped)
        subprocess.run(['systemctl','is-active','--quiet','marketing-worker.service'],check=True)
    def restart(manifest,fence=None):
        if manifest['scope'] != scope:
            raise ValueError('email scope only')
        sources = [TARGETS[CALLBACK_FILE]]
        if not callback_only:
            subprocess.run(['nginx','-t'],check=True)
            sources = [TARGETS['market_worker.py'], *(path for path in sources if Path(path).exists())]
        subprocess.run(['/opt/python39/bin/python3.9','-m','py_compile']+sources,check=True)
        subprocess.run(['systemctl','restart','marketing-worker.service'],check=True)
        if not callback_only:
            subprocess.run(['systemctl','reload','nginx.service'],check=True)
        subprocess.run(['systemctl','is-active','--quiet','marketing-worker.service'],check=True)
    pub.guards = guards
    pub.validate = validate
    pub.restart_for = restart
    return pub

if __name__ == '__main__':
    raw=(HERE/'manifest.json').read_bytes()
    manifest=json.loads(raw)
    pub=publisher(manifest['scope'])
    action=sys.argv[1]
    if action=='inspect': result=pub.inspect(manifest,HERE)
    elif action=='apply': result=pub.apply(manifest,HERE,sys.argv[2],raw,sys.argv[3])
    elif action=='rollback': result=pub.rollback(Path(sys.argv[2]),sys.argv[3])
    else: raise ValueError('unknown action')
    print(json.dumps(result))
