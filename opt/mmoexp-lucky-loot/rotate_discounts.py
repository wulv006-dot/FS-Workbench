"""Four-code weekly rotation via the existing authenticated merchant proxy. No grants."""
import datetime,fcntl,json,os,pathlib,time,urllib.request
BASE='http://127.0.0.1:8911/admin/market.Discount/'
ROOT=pathlib.Path(os.environ.get('LOOT_DATA','/var/lib/mmoexp-lucky-loot'))
TZ=datetime.timezone(datetime.timedelta(hours=8));WEEK=604800
FIELDS=['type','code','attain','discount','site_id','gid','exclude_gids','aid','cid','timestart','timeend','timestamp','use','repeat_qty','uid','status']
def slot(config,now):
 anchor=int(config['anchor']);n=max(0,int((now-anchor)//WEEK));return n,n%4,anchor+n*WEEK,anchor+(n+1)*WEEK
def request(p,body=None):
 req=urllib.request.Request(BASE+p,data=json.dumps(body).encode() if body is not None else None,headers={'Content-Type':'application/json'})
 with urllib.request.urlopen(req,timeout=30) as r:d=json.load(r)
 if d.get('code')!=1:raise RuntimeError('Native discount request not confirmed')
 return d.get('data')
def stamp(value):
 if isinstance(value,(int,float)) or str(value).isdigit():return int(value)
 return int(datetime.datetime.strptime(value,'%Y-%m-%d %H:%M:%S').replace(tzinfo=TZ).timestamp())
def date(value):return datetime.datetime.fromtimestamp(value,TZ).strftime('%Y-%m-%d %H:%M:%S')
def write(path,data):
 temp=path.with_suffix('.tmp');temp.write_text(json.dumps(data,indent=2));os.chmod(temp,0o600);temp.replace(path)
def run():
 cfgfile=ROOT/'rotation.json'
 if not cfgfile.exists():return
 config=json.loads(cfgfile.read_text())
 if not config.get('enabled'):return
 with open(ROOT/'rotation.lock','a') as lock:
  fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  now=int(time.time());n,index,start,end=slot(config,now)
  window=config.get('test_window')
  if window and not window.get('restored'):
   if now<int(window['end']):
    if int(window['end'])-int(window['start'])>1800 or window['id']!=config['codes'][3]['id']:raise RuntimeError('Invalid temporary test scope')
    n='test-'+str(window['start']);index=3;start=int(window['start']);end=int(window['end'])
   else:
    item=config['codes'][3];row=request('edit?id='+str(item['id']))['row'];old=window['before']
    if row['code']!=item['code'] or float(row['discount'])!=92:raise RuntimeError('Test restore baseline drift')
    wanted={'status':0,'timestart':old['timestart'],'timeend':old['timeend']}
    if int(row['status'])!=0 or stamp(row['timestart'])!=stamp(wanted['timestart']) or stamp(row['timeend'])!=stamp(wanted['timeend']):
     journal=ROOT/('rotation-test-restore-'+str(window['start'])+'.json');change=json.loads(journal.read_text()) if journal.exists() else {'before':row,'target':wanted}
     if change.get('attempted'):raise RuntimeError('Restore outcome requires reconciliation')
     change['attempted']=True;write(journal,change);payload={k:row[k] for k in FIELDS if k in row};payload.update(wanted)
     try:request('edit?id='+str(item['id']),payload)
     except Exception:pass
     check=request('edit?id='+str(item['id']))['row']
     if int(check['status'])!=0 or stamp(check['timestart'])!=stamp(wanted['timestart']) or stamp(check['timeend'])!=stamp(wanted['timeend']):raise RuntimeError('Test restore not confirmed')
     change['confirmed']=True;write(journal,change)
    window['restored']=True;write(cfgfile,config)
  statusfile=ROOT/'rotation-status.json'
  previous=json.loads(statusfile.read_text()) if statusfile.exists() else {}
  if previous.get('week')==n and previous.get('ok') and now-previous.get('verified_at',0)<900:return
  result={'ok':False,'week':n,'index':index,'start':start,'end':end,'verified_at':now,'active_id':config['codes'][index]['id'],'active_code':config['codes'][index]['code']}
  try:
   # Disable other codes before enabling this week. Native end times enforce expiry during outages.
   order=[i for i in range(4) if i!=index]+[index]
   for i in order:
    item=config['codes'][i];row=request('edit?id='+str(item['id']))['row']
    if row['code']!=item['code'] or float(row['discount'])!=92 or int(row['site_id'])!=266 or int(row['uid'])!=0 or float(row['attain'])!=0 or set(map(str,row['gid']))!={'0'}:raise RuntimeError('Discount baseline drift; manual review required')
    target_status=int(i==index)
    desired=target_status==int(row['status']) and (i!=index or (stamp(row['timestart'])==start and stamp(row['timeend'])==end))
    if desired:continue
    journal=ROOT/('rotation-change-'+str(n)+('-after-test-'+str(window['start']) if window and window.get('restored') else '')+'-'+str(item['id'])+'.json')
    payload={k:row[k] for k in FIELDS if k in row};payload['status']=target_status
    if i==index:payload['timestart']=date(start);payload['timeend']=date(end)
    change=json.loads(journal.read_text()) if journal.exists() else {'id':item['id'],'before':row,'target':payload,'at':now}
    if change.get('attempted'):raise RuntimeError('Prior edit outcome needs reconciliation; no blind retry')
    change['attempted']=True;write(journal,change)
    try:request('edit?id='+str(item['id']),payload)
    except Exception:pass # Only the following read-back can confirm success.
    check=request('edit?id='+str(item['id']))['row']
    if int(check['status'])!=target_status or (i==index and (stamp(check['timestart'])!=start or stamp(check['timeend'])!=end)):raise RuntimeError('Edit read-back mismatch; no blind retry')
    change['confirmed']=True;write(journal,change)
   result['ok']=True
  except Exception as e:result['error']=str(e);write(statusfile,result);raise
  write(statusfile,result)
if __name__=='__main__':run()
