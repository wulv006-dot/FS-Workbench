"""Deploy or roll back just the D4 notification code and its exact nginx location."""
from pathlib import Path
import fcntl
import hashlib
import importlib.util
import json
import os
import pwd
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
BASE = Path('/opt/d4-hub-live')
APP = BASE / 'app'
GATE = Path('/etc/nginx/d4-inventory.locations.conf')
PRIVATE = BASE / 'aoeah-notify'
PUBLISHER = BASE / 'release-sync-128-FAz5A5r2/deploy.py'
OLD = {
    'server.js': '81087a71d16e1bd21bcff13516d8a35a3a55f44b7408b49bf48237a398242603',
    'lib/sync.js': '76b5e1838f3bb28adb9fcdb21b3f3be15f20a343fcdb0194e1be25ec5ba7265a',
    'lib/platforms/aoeah.js': 'f3ead8739ee0a88966fe5576f193ee0b2fc02ef113cb6a8d22bbfe81d5dfd4de',
    'lib/aoeah-notice.js': None,
    'gateway': '0385f6bf48b5d37791fbc21357bc483b67c109d8ffeee4255165bc0ca3c25072'
}

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def file_for(key):
    return GATE if key == 'gateway' else APP / key

def verify(expected):
    for key, value in expected.items():
        require(pub.sha(file_for(key)) == value, 'File changed: ' + key)

def prepare(stage):
    crlf_files = []
    for key in OLD:
        if key != 'gateway' and OLD[key]:
            dest = stage / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            data = file_for(key).read_bytes()
            if b'\r\n' in data:
                require(data.count(b'\r\n') == data.count(b'\n'), 'Mixed line endings: '+key)
                crlf_files.append(dest)
                data = data.replace(b'\r\n', b'\n')
            dest.write_bytes(data)
    subprocess.run(['patch','-p1','--batch','--fuzz=0','-i',str(HERE/'hub.patch')],cwd=str(stage),check=True)
    for dest in crlf_files:
        dest.write_bytes(dest.read_bytes().replace(b'\n',b'\r\n'))
    shutil.copyfile(str(HERE/'aoeah-notice.js'), str(stage/'lib/aoeah-notice.js'))
    (stage/'gateway').write_bytes(GATE.read_bytes() + b'\n' + (HERE/'location.conf').read_bytes())
    for key in OLD:
        if key.endswith('.js'):
            subprocess.run([pub.NODE,'--check',str(stage/key)],check=True)

def provision():
    shop = pub.document(APP/'data/store.json')['meta']['platformBindings']['aoeah']['key']
    require(len(shop) == 64 and int(shop,16) >= 0, 'Invalid shop binding')
    uid = pwd.getpwnam('d4hublive').pw_uid
    if PRIVATE.exists():
        require(not PRIVATE.is_symlink() and PRIVATE.stat().st_uid == 0, 'Unexpected settings location')
        settings = pub.document(PRIVATE/'settings.json')
        saved = (PRIVATE/'operator-url.txt').read_text().strip().split('?key=')[-1]
        require(settings['shop'] == shop and digest(saved.encode()) == settings['keyHash'], 'Existing settings mismatch')
        return
    with tempfile.TemporaryDirectory(dir=str(BASE)) as temp:
        root = Path(temp) / 'notify'
        root.mkdir(mode=0o711)
        state = root/'state'
        state.mkdir(mode=0o700)
        os.chown(str(state),uid,-1)
        key = secrets.token_hex(32)
        (root/'operator-url.txt').write_text('https://47.85.224.112/d4-inventory/notify/aoeah?key='+key+'\n')
        (root/'operator-url.txt').chmod(0o600)
        settings = root/'settings.json'
        settings.write_text(json.dumps({'shop':shop,'keyHash':digest(key.encode())}))
        settings.chmod(0o400)
        os.chown(str(settings),uid,-1)
        root.chmod(0o711)
        root.rename(PRIVATE)

def replace_code(directory, expected):
    for key, value in expected.items():
        path = file_for(key)
        if value is None:
            if path.exists():
                path.rename(str(directory.parent/'withdrawn-notice.js')+'.'+str(time.time_ns()))
            continue
        data = (directory/key).read_bytes()
        require(digest(data)==value, 'Invalid release or backup: '+key)
        ref = path if path.exists() else APP/'lib/sync.js'
        pub.write_atomically(path,data,ref.stat())

def start_checked():
    subprocess.run(['nginx','-t'],check=True)
    pub.ctl('start')
    pub.health()
    subprocess.run(['systemctl','reload','nginx'],check=True)

def apply():
    verify(OLD)
    with tempfile.TemporaryDirectory(dir=str(BASE)) as temp:
        stage = Path(temp)
        prepare(stage)
        new = {k:pub.sha(stage/k) for k in OLD}
        backup = BASE/'backups'/('aoeah-notify-'+time.strftime('%Y%m%d-%H%M%S'))
        backup.mkdir(mode=0o700)
        for k, v in OLD.items():
            if v:
                copy = backup/'prior'/k
                copy.parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(str(file_for(k)),str(copy))
        (backup/'new.json').write_text(json.dumps(new))
        with pub.offline():
            try:
                verify(OLD)
            except BaseException:
                pub.ctl('start')
                raise
            try:
                provision()
                replace_code(stage,new)
                start_checked()
            except BaseException:
                if pub.active():
                    pub.ctl('stop')
                replace_code(backup/'prior',OLD)
                start_checked()
                raise
        print('backup='+str(backup))

def rollback(backup):
    require(backup.resolve()==backup and backup.parent==BASE/'backups' and backup.name.startswith('aoeah-notify-'),'Invalid backup')
    new = pub.document(backup/'new.json')
    require(set(new)==set(OLD),'Invalid manifest')
    verify(new)
    for k,v in OLD.items():
        if v: require(pub.sha(backup/'prior'/k)==v,'Backup mismatch')
    with pub.offline():
        replace_code(backup/'prior',OLD)
        start_checked()

if __name__ == '__main__':
    require(os.getuid()==0 and digest(PUBLISHER.read_bytes())=='39f508a6be4c6152bfbc41df661da87962dce43f7d21918f78ad50680700e33d','Expected 187 inventory publisher')
    spec=importlib.util.spec_from_file_location('inventory_release',str(PUBLISHER))
    pub=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pub)
    with (BASE/'.aoeah-release.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if sys.argv[1:]==['apply']: apply()
        elif len(sys.argv)==3 and sys.argv[1]=='rollback': rollback(Path(sys.argv[2]))
        else: raise SystemExit('Use apply or rollback BACKUP')
