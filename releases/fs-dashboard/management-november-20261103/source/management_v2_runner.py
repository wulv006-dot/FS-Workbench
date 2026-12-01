"""Collect once/day through the deployed FS reader; Hermes scheduling is separate.
Manual execution is an explicit operator action. Scheduled execution never catches up by day.
"""
import argparse,contextlib,fcntl,hashlib,json,os,sys,tempfile,time
from pathlib import Path
from datetime import datetime,timedelta,timezone
from management_facts import closed_month_period,collect,CONTRACT,DATA_SCOPE,SH,stable,fingerprint,review_complete
sys.path.insert(0,'/opt/fs-access-policy')
from management_config_store import load_active
ROOT=Path('/var/lib/fs-boss-workspaces/management-v2')
PUBLIC=Path('/var/lib/fs-boss-workspaces/public/management-v2.json')
STATUS=Path('/var/lib/fs-boss-workspaces/public/management.status.json')
TARGETS=Path('/opt/fs-boss-workspaces/source/management/targets.json')
FACTS_REVISION=2
def atomic(path,data,mode=0o600):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 fd,name=tempfile.mkstemp(prefix='.management-',dir=path.parent)
 try:
  with os.fdopen(fd,'w',encoding='utf-8') as f:f.write(stable(data));f.flush();os.fsync(f.fileno())
  os.chmod(name,mode);os.replace(name,path)
  d=os.open(path.parent,os.O_RDONLY)
  try:os.fsync(d)
  finally:os.close(d)
 finally:
  if os.path.exists(name):os.unlink(name)
@contextlib.contextmanager
def lock(path):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);fd=os.open(path,os.O_CREAT|os.O_RDWR,0o600)
 try:
  try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:yield False;return
  yield True
 finally:os.close(fd)
def run(*,manual=False,root=ROOT,public=PUBLIC,status=STATUS,targets=TARGETS,reader=None,clock=None,budget=14400):
 now=(clock() if clock else datetime.now(SH)).astimezone(SH);day=now.date().isoformat()
 if not manual and now.hour>=7:return {'status':'outside_nightly_window','mutations':False}
 root=Path(root);journal=root/'journal'/(day+'.json');cachefile=root/'daily-cache.json'
 with lock(root/'run.lock') as held:
  if not held:return {'status':'already_running'}
  target_data=load_active(targets);target_version=fingerprint(target_data)
  if journal.is_file():
   old=json.loads(journal.read_text('utf-8'))
   if old.get('phase')=='completed' and old.get('status')=='facts_ready':
    if old.get('dataScope')==DATA_SCOPE and old.get('targetVersion')==target_version and old.get('factsRevision')==FACTS_REVISION and not (manual and old.get('fact_status')=='partial'):return {'status':'already_completed','snapshotId':old.get('snapshotId')}
    # Manual migration/partial recheck preserves the successful original receipt verbatim.
    if not manual:return {'status':'scope_upgrade_requires_manual','mutations':False}
    history=root/'journal'/'history'/(day+'-'+hashlib.sha256(journal.read_bytes()).hexdigest()+'.json')
    if not history.exists():
     history.parent.mkdir(parents=True,exist_ok=True)
     with history.open('xb') as f:f.write(journal.read_bytes());f.flush();os.fsync(f.fileno())
   elif old.get('phase')!='completed' or old.get('status') not in ('failed',):return {'status':'original_operation_unreconciled','mutations':False}
  deadline=now.replace(hour=4,minute=30,second=0,microsecond=0) if not manual else now.replace(hour=23,minute=50,second=0,microsecond=0)
  if not manual and now>=deadline:deadline=now.replace(hour=6,minute=10,second=0,microsecond=0)
  seconds=min(budget,max(0,(deadline-now).total_seconds()))
  if seconds<=0:return {'status':'collection_deadline','mutations':False}
  record={'schema_version':2,'kind':'management','dataScope':DATA_SCOPE,'factsRevision':FACTS_REVISION,'day':day,'started_at':now.isoformat(),'targetVersion':target_version,'trigger':'manual' if manual else 'scheduled','phase':'collecting','status':'running','ai_status':'not_requested'}
  atomic(journal,record);atomic(status,record,0o644)
  try:
   cache=json.loads(cachefile.read_text('utf-8')) if cachefile.exists() else {}
   if not isinstance(cache,dict):raise ValueError('cache_contract')
   if reader is None:
    from boss_daily import read_summary
    reader=lambda path:read_summary(path,deadline=deadline)
   facts=collect(now,target_data,reader,cache=cache,deadline_seconds=seconds)
   finished=clock() if clock else datetime.now(SH)
   if finished.astimezone(SH).date().isoformat()!=day or (not manual and finished.astimezone(SH).hour>=7):raise TimeoutError('nightly_deadline_exceeded')
   facts['collectionFinishedAt']=finished.isoformat();facts['analysis']={'status':'pending','businessDate':day,'validUntil':facts['validUntil'],'source':'Hermes scheduled once after facts are ready'}
   atomic(cachefile,cache)
   frozen=root/'facts'/(facts['snapshotId']+'.json')
   if frozen.exists() and frozen.read_text('utf-8')!=stable(facts):raise ValueError('immutable_snapshot_conflict')
   if not frozen.exists():atomic(frozen,facts)
   with lock(root/'publish.lock') as publishing:
    if not publishing:raise ValueError('publication_busy')
    atomic(public,facts,0o644)
   record.update(phase='completed',status='facts_ready',fact_status=facts['status'],snapshotId=facts['snapshotId'],finished_at=finished.isoformat(),ai_status='pending_hermes',error_code=None)
  except Exception as e:
   record.update(phase='completed',status='failed',fact_status='unavailable',error_code=str(e) if isinstance(e,(ValueError,TimeoutError)) else 'collection_failed',finished_at=(clock() if clock else datetime.now(SH)).isoformat())
  atomic(journal,record);atomic(status,record,0o644)
  return {k:v for k,v in record.items() if k not in ('started_at',)}

def review_month(month,*,root=ROOT,reader=None,clock=None,budget=1800):
 now=(clock() if clock else datetime.now(SH)).astimezone(SH)
 period=closed_month_period(now.date(),month)
 root=Path(root);path=root/'monthly'/(month+'.json')
 with lock(root/'monthly.lock') as held:
  if not held:return {'status':'already_running','period':month}
  prior=None
  if path.is_file():
   bundle=json.loads(path.read_text(encoding='utf-8'))
   config=bundle['config'];prior=bundle['facts']
   if (config.get('period')!=month or prior.get('contract')!='fs-management-monthly-review-v1'
       or prior.get('targetPeriod')!=month or prior.get('period')!=period
       or prior.get('dataScope')!=DATA_SCOPE or prior.get('targetVersion')!=fingerprint(config)):
    raise ValueError('stored_review_mismatch')
   if prior.get('status')=='available' and review_complete(config,prior['projects'],prior.get('platform')):
    return {'status':'already_completed','period':month,'snapshotId':prior['snapshotId']}
  else:
   # Only the explicitly published version for this calendar month is a target source.
   config=load_active(month=month)
   if config.get('period')!=month:raise ValueError('review_target_period_mismatch')
  if reader is None:
   from boss_daily import read_summary
   deadline=now+timedelta(seconds=budget)
   reader=lambda path:read_summary(path,deadline=deadline)
  facts=collect(now,config,reader,closed_month=True,prior_review=prior,deadline_seconds=budget)
  try:path.parent.mkdir(mode=0o755)
  except FileExistsError:pass
  else:path.parent.chmod(0o755)
  atomic(path,{'config':config,'facts':facts},0o644)
  return {'status':facts['status'],'period':month,'snapshotId':facts['snapshotId']}

def main():
 p=argparse.ArgumentParser();mode=p.add_mutually_exclusive_group()
 mode.add_argument('--manual',action='store_true');mode.add_argument('--review-month',metavar='YYYY-MM')
 p.add_argument('--budget',type=int,default=14400);a=p.parse_args()
 if not 60<=a.budget<=21600:raise SystemExit('budget must be 60..21600 seconds')
 if a.review_month:
  print(stable(review_month(a.review_month,budget=a.budget)));return
 started=time.monotonic()
 result=run(manual=a.manual,budget=a.budget)
 if not a.manual and result['status'] in ('facts_ready','already_completed'):
  # Current publication has completed. Use only the remaining nightly budget for the previous month.
  now=datetime.now(SH);previous=now.date().replace(day=1)-timedelta(days=1)
  remaining=min(1800,int(a.budget-(time.monotonic()-started)),int((now.replace(hour=6,minute=10,second=0,microsecond=0)-now).total_seconds()))
  if remaining>=60:
   try:result['monthlyReview']=review_month(previous.strftime('%Y-%m'),budget=remaining)
   except Exception as error:
    print('Monthly review '+previous.strftime('%Y-%m')+' failed: '+str(error),file=sys.stderr)
    result['monthlyReview']={'period':previous.strftime('%Y-%m'),'status':'failed'}
 print(stable(result))
if __name__=='__main__':main()
