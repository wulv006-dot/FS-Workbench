"""Prepare only the live marketing files whose verified bases match this release."""
import hashlib
import json
import shutil
import sys
from pathlib import Path

HERE=Path(__file__).resolve().parent
SCOPE='marketing-coupons-20261201'
TARGETS={name:'/opt/marketing-worker/'+('web/' if name.endswith('.html') else '')+name for name in
         ('market_worker.py','marketing.html','coupon-workbench.html','coupon_admin.py','coupon_workbench.py','coupon_backup.py')}
BASES={'market_worker.py':'6ee767c115f2c6959536d3901e4ea510febd85e1bb814a0a0596357755ad0019',
       'marketing.html':'044ed8727bbb844a619abb280e5b7c6add9fa650c4b63ad6c038a0f8632d7e17'}

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def change(name,text):
    if name=='marketing.html':
        anchor='<button class="tab" data-tab="push">Web Push</button>'
        if text.count(anchor)!=1: raise ValueError('Marketing tabs changed')
        return text.replace(anchor,anchor+'\n<a class="tab" style="text-decoration:none" href="coupons/">优惠券工作台</a>').replace("if(t.disabled)return;","if(t.disabled||!t.dataset.tab)return;")
    for command in ['GET','POST']:
        anchor='    def do_'+command+'(self):\n'
        if text.count(anchor)!=1:raise ValueError('Marketing worker changed')
        text=text.replace(anchor,anchor+'        if self.path.split("?", 1)[0] == "/coupons/" or self.path.startswith("/api/coupons/"):\n            from coupon_workbench import handle\n            return handle(self)\n')
    return text

def prepare(baseline,dest,previous=None):
    dest.mkdir(exist_ok=False,parents=True)
    candidate=dest/'candidate'
    candidate.mkdir()
    files=[]
    for name,target in TARGETS.items():
        before=BASES.get(name)
        if name in BASES:
            raw=(baseline/name).read_bytes()
            if digest(raw)!=BASES[name]:raise ValueError('Live baseline changed: '+name)
            crlf=b'\r\n' in raw
            text=change(name,raw.decode('utf-8').replace('\r\n','\n'))
            raw=(text.replace('\n','\r\n') if crlf else text).encode()
        else:raw=(HERE/name).read_bytes()
        if previous and (previous/'candidate'/name).exists():
            original=(previous/'candidate'/name).read_bytes()
            before=digest(original)
        (candidate/name).write_bytes(raw)
        files.append(dict(candidate=name,target=target,beforeSha256=before,sha256=digest(raw)))
    manifest={'scope':SCOPE,'schemaVersion':1,'releaseReady':True,'businessWrites':False,'timersChanged':False,
              'files':files,'unchangedRequired':[{'path':'/var/www/dashboard/index.html','sha256':'5ec1ac5ca2204f913f27f9b68a414d72e764e9c9bb3d563ee5a4aabdf4091475'}],'runtimeRequired':{'nginx.service':{'ActiveState':'active'},'fs-marketing-range.service':{'ActiveState':'active'}}}
    (dest/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    for name in ('prepare.py','publish.py'): shutil.copyfile(HERE/name,dest/name)

if __name__=='__main__': prepare(Path(sys.argv[1]),Path(sys.argv[2]),Path(sys.argv[3]) if len(sys.argv)>3 else None)
