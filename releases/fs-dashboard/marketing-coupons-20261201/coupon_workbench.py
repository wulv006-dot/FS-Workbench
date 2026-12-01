"""Authenticated coupon workspace for the existing marketing worker."""
import http.client
import json
import os
import re
import sqlite3
import threading
import uuid
import coupon_backup
from contextlib import closing, contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse
from coupon_admin import Admin, COUPON, GRANT, LOG, Rejected, SCENES, TYPES, TZ, moment, number, redemption, template

ROOT = Path(__file__).resolve().parent
STORE = ROOT / '_coupon_private'
LOCK = threading.RLock()
MAX_BODY = 24 * 1024 * 1024

def now():
    return datetime.now(TZ).isoformat()

def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)

@contextmanager
def database():
    STORE.mkdir(mode=0o700, exist_ok=True)
    with closing(sqlite3.connect(str(STORE/'workspace.sqlite3'),timeout=12)) as db:
        os.chmod(STORE/'workspace.sqlite3',0o600)
        db.row_factory = sqlite3.Row
        db.executescript("""
        CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY, native TEXT UNIQUE, actor TEXT NOT NULL, data TEXT NOT NULL, version INTEGER NOT NULL, busy TEXT);
        CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, actor TEXT NOT NULL, data TEXT NOT NULL, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at TEXT, actor TEXT, action TEXT, target TEXT, detail TEXT);
        """)
        with db:
            yield db

def audit(db, actor, action, target, detail):
    db.execute('INSERT INTO audit(at,actor,action,target,detail) VALUES(?,?,?,?,?)',(now(),actor,action,target,encode(detail)))

def field(value, limit, required=False):
    if not isinstance(value,str) or len(value.strip())>limit or (required and not value.strip()):
        raise ValueError('字段为空或过长')
    return value.strip()

def integer(v, maximum=2147483647, minimum=0):
    if not re.fullmatch(r'[0-9]+',str(v)) or not minimum<=int(v)<=maximum:
        raise ValueError('整数超出范围')
    return int(v)

def items(data):
    return [json.loads(row['data']) for row in data]

def validate_form(f):
    clean = {k:field(f.get(k,''),n,k in ('name','creator')) for k,n in [('name',100),('creator',50),('businessCode',100),('url',2048),('note',8000),('site',200),('game',200)]}
    if clean['url'] and not re.match(r'^(?:/(?!/)|https?://)',clean['url'],re.I):
        raise ValueError('跳转 URL 无效')
    for k,allowed in [('type',['fixed','percent']),('scene',SCENES[1:]),('category',TYPES),('validity',['absolute','relative'])]:
        if f.get(k) not in allowed: raise ValueError('选项无效：'+k)
        clean[k]=f[k]
    for k in ['minimum','value','cap']:
        v=Decimal(str(f.get(k,0)))
        if not v.is_finite() or not 0<=v<=999999999 or v!=v.quantize(Decimal('.01')): raise ValueError('金额无效')
        clean[k]=float(v)
    if clean['type']=='percent' and not 0<clean['value']<=100: raise ValueError('折后比例需在 0 到 100 之间')
    for k in ['days','limit','perUser','siteId','gameId']: clean[k]=integer(f.get(k,0))
    if clean['validity']=='relative' and not clean['days']: raise ValueError('请填写有效天数')
    for k in ('start','end'):
        value=f.get(k) if clean['validity']=='absolute' else None
        if value:
            dt=datetime.fromisoformat(value)
            if dt.tzinfo is None: raise ValueError('需要北京时间')
            clean[k]=dt.astimezone(TZ).isoformat()
        else: clean[k]=''
    if clean['validity']=='absolute' and (not clean['start'] or clean['end'] and clean['end']<=clean['start']): raise ValueError('有效期不正确')
    if type(f.get('stack')) is not bool: raise ValueError('请选择叠加方式')
    clean['stack']=f['stack']
    return clean

def wire(f):
    out=dict(title=f['name'],type=1,fetch_scene=SCENES.index(f['scene']),param_code=f['businessCode'],
             mode_type=1 if f['type']=='fixed' else 2,is_open=int(f['stack']),attain=f['minimum'],reduce=f['value'],
             max_reduce=f['cap'] if f['type']=='percent' else 0,limit_qty=f['limit'],repeat_qty=f['perUser'],
             time_effect=2 if f['validity']=='relative' else 1,days=f['days'],site_id=f['siteId'],game_id=f['gameId'],
             product_type=TYPES.index(f['category']),jump_url=f['url'],brief=f['note'])
    for key in ('start','end'):
        out[key+'_time']=datetime.fromisoformat(f[key]).strftime('%Y-%m-%d %H:%M:%S') if f[key] else ''
    return out

def home(admin,actor):
    native={str(r['id']):template(r) for r in admin.templates()}
    catalog={}
    for key,route,label in [('site','site.Site/siteList','full_title'),('game','site.Game/gameList','title')]:
        data=admin.request('/admin/'+route)
        catalog[key]=[dict(id=int(r['id']),name=r[label]) for r in data['list'] if r.get(label)]
    with database() as db:
        drafts=[]
        for row in db.execute('SELECT * FROM drafts ORDER BY rowid DESC'):
            f=json.loads(row['data'])
            target=native.get(row['native']) if row['native'] else f
            if target is None: continue
            target.update(creator=f['creator'],createdById=row['actor'],createdByName=row['actor'],creatorSource='manual',version=row['version'],busy=row['busy'])
            if not row['native']: drafts.append(target)
        batches=items(db.execute('SELECT data FROM batches ORDER BY rowid DESC'))
        for batch in batches:
            batch['count']=len(batch.pop('members'))
            batch.pop('results',None)
        logs=[dict(at=r['at'],actor=r['actor'],actorId=r['actor'],action=r['action'],target=r['target'],detail=r['detail']) for r in db.execute('SELECT * FROM audit ORDER BY id DESC')]
    return dict(actor={'id':actor,'name':actor},catalog=catalog,coupons=drafts+list(native.values()),batches=batches,logs=logs,redemptions=[],synced=now())

def claim_row(db,key,actor,version):
    row=db.execute('SELECT * FROM drafts WHERE id=? OR native=?',(key,key)).fetchone()
    if not row or row['actor']!=actor: raise ValueError('只能操作本人创建的模板')
    if row['busy'] or row['version']!=version: raise ValueError('模板已变化或上次提交待核对，请刷新')
    return row

def save(admin,actor,b,activate=False):
    ident=field(b.get('id',''),100)
    if not ident:
        f=validate_form(b['form'])
        key='FS-'+str(uuid.UUID(b['operation']))
        with database() as db:
            old=db.execute('SELECT * FROM drafts WHERE id=?',(key,)).fetchone()
            if old:
                if old['actor']!=actor or any(json.loads(old['data']).get(k)!=v for k,v in f.items()): raise ValueError('重复请求内容不同')
                return {'id':key}
            f.update(id=key,state='draft',createdAt=now(),updatedAt=now(),currency='USD',claimed=0,used=0,backendId=None,product='不限')
            db.execute('INSERT INTO drafts VALUES(?,NULL,?,?,1,NULL)',(key,actor,encode(f)))
            audit(db,actor,'创建草稿',key,f)
        return {'id':key}
    with LOCK,database() as db:
        row=claim_row(db,ident,actor,integer(b.get('version')))
        old=json.loads(row['data']); f=dict(old)
        if not activate: f.update(validate_form(b['form']))
        key,native=row['id'],row['native']
        if not activate and not native:
            db.execute('UPDATE drafts SET data=?,version=version+1 WHERE id=?',(encode(f),key))
            audit(db,actor,'修改草稿',key,{'before':old,'after':f})
            return {'id':key}
        desired=integer(b.get('status',1),1)
        token=str(uuid.uuid4())
        db.execute('UPDATE drafts SET busy=? WHERE id=?',(token,key))
        audit(db,actor,'准备提交',key,{'operation':token,'before':old,'after':f,'status':desired})
        db.commit()
        try:
            if native:
                before=admin.request(COUPON+'edit',{'id':native})['row']
                if str(before['id'])!=native: raise ValueError('模板编号不一致')
                patch={'status':desired} if activate else {k:v for k,v in wire(f).items() if v!=wire(old)[k]}
                if patch: admin.request(COUPON+'edit',body=dict(patch,id=int(native)))
            else:
                payload=dict(wire(f),status=desired)
                before_ids={str(r['id']) for r in admin.listing(COUPON+'index',[('title','=',f['name'])])['list']}
                data=admin.request(COUPON+'add',body=payload)
                native=str(data.get('id') or (data.get('row') or {}).get('id') or '')
                if not native:
                    found=admin.listing(COUPON+'index',[('title','=',f['name'])])
                    candidates=[str(r['id']) for r in found['list'] if str(r['id']) not in before_ids and r['title']==f['name']]
                    if found['total']>100 or len(candidates)!=1: raise ValueError('新模板编号待核对')
                    native=candidates[0]
                patch=payload
            after=admin.request(COUPON+'edit',{'id':native})['row']
            if str(after['id'])!=native: raise ValueError('模板编号不一致')
            for k,v in patch.items():
                actual=after.get(k)
                if k in ('attain','reduce','max_reduce'):
                    same=Decimal(str(actual))==Decimal(str(v))
                elif k in ('start_time','end_time'): same=moment(actual)==moment(v)
                else: same=str(actual if actual is not None else '')==str(v)
                if not same: raise ValueError('后台读回字段不一致：'+k)
        except Rejected:
            db.execute('UPDATE drafts SET busy=NULL WHERE id=?',(key,))
            audit(db,actor,'后台拒绝',key,{'operation':token})
            db.commit()
            raise
        except Exception:
            audit(db,actor,'结果待核对',key,{'operation':token})
            db.commit()
            raise ValueError('后台操作结果待核对，请勿重复提交')
        f.update(backendId=native,updatedAt=now())
        db.execute('UPDATE drafts SET native=?,data=?,version=version+1,busy=NULL WHERE id=?',(native,encode(f),key))
        audit(db,actor,'模板已读回',native,{'before':old,'after':f,'status':after['status'],'operation':token})
        return {'id':native}

def batch_draft(admin,actor,b):
    key='B-'+str(uuid.UUID(b['operation']))
    members=b['members']
    if not isinstance(members,list) or not 1<=len(members)<=50000: raise ValueError('支持 1 到 50,000 个邮箱')
    members=list(dict.fromkeys(field(m,254,True).lower() for m in members))
    if any(not re.fullmatch(r'[^\s,;<>@]+@[^\s,;<>@]+\.[^\s,;<>@]+',m) for m in members): raise ValueError('邮箱格式无效')
    name=field(b['name'],100,True)
    coupon=str(integer(b['couponId'],minimum=1))
    site=integer(b['siteId'],minimum=1)
    check_grant_template(admin,coupon,site)
    with database() as db:
        rec=db.execute('SELECT data FROM batches WHERE id=?',(key,)).fetchone()
        if rec:
            saved=json.loads(rec[0])
            if (saved['name'],saved['creator'],saved['couponId'],saved['siteId'],saved['members'])!=(name,actor,coupon,site,members): raise ValueError('批次已存在')
            return {'id':key}
        owner=db.execute('SELECT data FROM drafts WHERE native=?',(coupon,)).fetchone()
        info=b.get('importInfo') or {}
        data=dict(id=key,name=name,couponId=coupon,siteId=site,members=members,site=field(b.get('site',''),200),
                  templateCreator=json.loads(owner[0])['creator'] if owner else '',creator=actor,creatorId=actor,createdAt=now(),
                  state='draft',success=None,failed=None,importInfo={'source':field(info.get('source',''),255),
                  'duplicates':integer(info.get('duplicates',0)),'invalid':integer(info.get('invalid',0))})
        data['async']=len(members)>500 or integer(info.get('rows',len(members)),50000)>500
        db.execute('INSERT INTO batches VALUES(?,?,?,?,?)',(key,name,actor,encode(data),'draft'))
        audit(db,actor,'保存待发批次',key,{'name':name,'coupon':coupon,'count':len(members)})
    return {'id':key}

def check_grant_template(admin,coupon,site):
    r=admin.request(COUPON+'edit',{'id':coupon})['row']
    if str(r['id'])!=coupon or int(r['fetch_scene'])!=4 or int(r['status'])!=1 or int(r['site_id']) not in (0,site):
        raise ValueError('定向模板已停用或站点不符')
    if int(r['time_effect'])==1:
        at=now()
        if (r.get('start_time') and moment(r['start_time'])>at) or (r.get('end_time') and moment(r['end_time'])<at): raise ValueError('模板不在有效期内')

def record_result(b,data):
    if str(data.get('batch_no') or b['name'])!=b['name'] or (b.get('job') and str(data.get('job_id') or b['job'])!=b['job']):
        raise ValueError('后台回执与批次不符')
    job=data.get('job_id') or b.get('job')
    if job: b['job']=str(job)
    if job and (data.get('status') in ('pending','running','processing','queued') or (data.get('mode')=='async' and not data.get('status'))):
        b['state']='pending'
        return
    rows=data.get('rows')
    if not isinstance(rows,list) or {str(r.get('email','')).lower() for r in rows}!=set(b['members']) or len(rows)!=len(b['members']):
        b['state']='report' if job and data.get('status') in ('completed','done','success','finished') else 'unknown'
        return
    b['results']=[{'member':r['email'],'reason':str(r.get('message') or r.get('reason') or r.get('status') or ('已到账' if r.get('member_coupon_id') else '后台未提供明细状态'))} for r in rows]
    success=integer(data['success'],len(rows))
    b.update(state='done',completedAt=now(),success=success,failed=data.get('failed'),pendingRegister=data.get('pending_register'),skipped=data.get('skipped_limit'))

def grant(admin,actor,key,poll=False):
    with LOCK,database() as db:
        row=db.execute('SELECT * FROM batches WHERE id=?',(key,)).fetchone()
        if not row: raise ValueError('批次不存在')
        b=json.loads(row['data'])
        if poll:
            if not b.get('job') or b['state'] not in ('pending','unknown','report'): return {'batch':b}
            data=admin.request(GRANT+'jobStatus',{'job_id':b['job']})
            record_result(b,data)
        else:
            if b['state']!='draft': return {'batch':b}
            check_grant_template(admin,b['couponId'],b['siteId'])
            b.update(state='unknown',executedBy=actor,executedAt=now())
            updated=db.execute('UPDATE batches SET data=?,state=? WHERE id=? AND state=?',(encode(b),'unknown',key,'draft'))
            if updated.rowcount!=1: raise ValueError('批次已被提交，请刷新核对')
            audit(db,actor,'提交发券',key,{'name':b['name'],'count':len(b['members'])})
            db.commit()
            try:
                data=admin.request(GRANT+'import',body={'site_id':b['siteId'],'coupon_id':int(b['couponId']),'grant_batch_no':b['name'],'emails':'\n'.join(b['members'])})
                record_result(b,data)
            except Rejected: b['state']='denied'
            except Exception: b['state']='unknown'
        db.execute('UPDATE batches SET data=?,state=? WHERE id=?',(encode(b),b['state'],key))
        audit(db,actor,'发券回执',key,{'state':b['state'],'job':b.get('job'),'success':b.get('success')})
        return {'batch':b}

def logs_page(admin,b):
    f=b.get('filters') or {}
    filters=[]
    for key,fieldname,op in [('order','order_no','LIKE'),('title','title','LIKE'),('batch','memberCoupon.grant_batch_no','LIKE'),('memberCoupon','member_coupon_id','='),('member','member.usname','LIKE'),('coupon','coupon_id','='),('site','site_id','=')]:
        if f.get(key):
            val=field(str(f[key]),150,True)
            if key in ('coupon','memberCoupon','site'): val=str(integer(val))
            filters.append((fieldname,op,val))
    if f.get('creator'):
        with database() as db:
            ids=[r['native'] for r in db.execute('SELECT native,data FROM drafts WHERE native IS NOT NULL') if json.loads(r['data'])['creator']==f['creator']]
        if not ids: return {'rows':[],'total':0}
        filters.append(('coupon_id','IN',','.join(ids)))
    if f.get('payment'):
        filters.append(('status','=',{'已支付':1,'未支付':0}[f['payment']]))
    if f.get('start') or f.get('end'):
        start=datetime.fromisoformat(f.get('start') or '1970-01-01');end=datetime.fromisoformat(f.get('end') or '2099-12-31T23:59:59')
        if end<start: raise ValueError('起止时间错误')
        filters.append(('use_time','RANGE',start.strftime('%Y-%m-%d %H:%M:%S')+','+end.strftime('%Y-%m-%d %H:%M:%S')))
    page=integer(b.get('page',1),50000,1); size=integer(b.get('size',10),500,1)
    data=admin.listing(LOG+'index',filters,page,size)
    rows=[redemption(r) for r in data['list']]
    for row,raw in zip(rows,data['list']):
        # Refuse a broad result if an upstream filter is silently ignored.
        for key,actual in [('order',row['order']),('title',row['name']),('batch',row['batchId']),('member',row['member'])]:
            if f.get(key) and str(f[key]).casefold() not in str(actual or '').casefold(): raise ValueError('后台未按筛选返回，请缩小条件')
        for key,actual in [('coupon',row['couponId']),('memberCoupon',row['memberCouponId']),('site',raw['site_id']),('payment',row['paymentStatus'])]:
            if f.get(key) and str(f[key])!=str(actual): raise ValueError('后台未按筛选返回')
        if f.get('creator') and row['couponId'] not in ids: raise ValueError('后台未按创建人筛选')
        if (f.get('start') or f.get('end')) and not start<=datetime.fromisoformat(row['usedAt']).replace(tzinfo=None)<=end: raise ValueError('后台未按时段筛选')
    return {'rows':rows,'total':int(data['total'])}

def authorize(h):
    path=urlparse(h.path).path
    conn=http.client.HTTPConnection('127.0.0.1',8895,timeout=5)
    try:
        conn.request('GET','/verify?group=dashboard',headers={'Cookie':h.headers.get('Cookie',''),'X-Original-Method':h.command,'X-Original-URI':'/dashboard/modules/marketing'+path})
        r=conn.getresponse();r.read()
        actor=r.getheader('X-Auth-User')
        if r.status!=200 or r.getheader('X-Auth-Role')!='admin' or not actor: return None
        if h.command=='POST':
            origin=h.headers.get('Origin')
            if h.headers.get('X-FS-Coupon-Request')!='1' or h.headers.get('Sec-Fetch-Site')=='cross-site' or (origin and urlparse(origin).netloc!=h.headers.get('Host')): return None
        return actor
    finally: conn.close()

def handle(h):
    def send(status,data,kind='application/json; charset=utf-8',attachment=None):
        raw=data if isinstance(data,bytes) else encode(data).encode()
        h.send_response(status)
        for k,v in [('Content-Type',kind),('Content-Length',str(len(raw))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff')]: h.send_header(k,v)
        if attachment: h.send_header('Content-Disposition','attachment; filename="'+attachment+'"')
        h.end_headers();h.wfile.write(raw)
    try:
        path=urlparse(h.path).path
        actor=authorize(h)
        if not actor: return send(403,{'error':'请使用 FS 营销管理员账号登录'})
        if h.command=='GET':
            if path=='/coupons/': return send(200,(ROOT/'web/coupon-workbench.html').read_bytes(),'text/html; charset=utf-8')
            if path=='/api/coupons/home': return send(200,home(Admin(actor),actor))
            return send(404,{'error':'接口不存在'})
        length=integer(h.headers.get('Content-Length','0'),MAX_BODY)
        if h.headers.get_content_type()!='application/json': return send(415,{'error':'需要 JSON 请求'})
        b=json.loads(h.rfile.read(length)); admin=Admin(actor)
        action=path.split('/')[-1]
        if action=='save': result=save(admin,actor,b)
        elif action=='activate': result=save(admin,actor,b,True)
        elif action=='batch': result=batch_draft(admin,actor,b)
        elif action in ('run','poll'): result=grant(admin,actor,field(b['id'],100,True),action=='poll')
        elif action=='redemptions': result=logs_page(admin,b)
        elif action=='report':
            with database() as db:
                row=db.execute('SELECT data FROM batches WHERE id=?',(field(b['id'],100,True),)).fetchone()
                if not row: raise ValueError('批次不存在')
                job=json.loads(row['data']).get('job')
            if not job: raise ValueError('此批次没有后台任务编号')
            raw,kind,name=admin.report(job)
            return send(200,raw,kind,name)
        elif action=='code':
            code=field(b['code'],100,True)
            result={'duplicate':any(str(r['id'])!=str(b.get('id')) and r.get('param_code')==code for r in admin.templates())}
            with database() as db:
                result['duplicate'] |= any(f.get('businessCode')==code and f['id']!=b.get('id') for f in items(db.execute('SELECT data FROM drafts WHERE native IS NULL')))
        elif action=='repurchases':
            d=admin.request(LOG+'repurchaseOrders',{'id':integer(b['id'],minimum=1)})
            if not isinstance(d.get('list'),list): raise ValueError('后台未返回明细')
            result={'rows':[dict(order=r['order_no'],paidAmount=number(r.get('amount')),paidAt=moment(r.get('paytime')),paymentStatus=r.get('status_title')) for r in d['list']]}
        elif action=='backup':
            with LOCK,database() as db:
                result=coupon_backup.export(db,STORE,actor)
        elif action=='restore':
            value=b['backup']
            if value.get('version')!=1: raise ValueError('备份结构无效')
            if value.get('kind')=='fs-coupon-workspace':
                with LOCK,database() as db:
                    counts=coupon_backup.restore(db,STORE,actor,value)
                    audit(db,actor,'恢复工作台备份','工作台',counts)
                return send(200,{'count':sum(counts.values()),'counts':counts})
            rows=value.get('drafts') if value.get('kind')=='fs-coupon-drafts' else value.get('coupons')
            if not isinstance(rows,list) or len(rows)>2000: raise ValueError('草稿备份过大或无效')
            selected=[r for r in rows if r.get('state')=='draft' and not r.get('backendId')]
            for r in selected:
                if 'siteId' not in r:
                    r['siteId']={'全部站点':0,'www.mmoexp.com':266}[r['site']]
                    r['gameId']={'不限':0,'':0,'FC 27':1327}[r['game']]
                validate_form(r)
            with LOCK,database() as db:
                count=0
                for r in selected:
                    oldkey=field(r['id'],100,True)
                    key=oldkey if re.fullmatch(r'FS-[a-f0-9-]{36}',oldkey) else 'FS-'+str(uuid.uuid5(uuid.NAMESPACE_OID,actor+'|'+oldkey))
                    if db.execute('SELECT 1 FROM drafts WHERE id=?',(key,)).fetchone():continue
                    f=validate_form(r);f.update(id=key,state='draft',createdAt=now(),updatedAt=now(),currency='USD',claimed=0,used=0,backendId=None,product='不限')
                    db.execute('INSERT INTO drafts VALUES(?,NULL,?,?,1,NULL)',(key,actor,encode(f)));count+=1
                audit(db,actor,'导入草稿','工作台',{'count':count})
                result={'count':count}
        else: return send(404,{'error':'接口不存在'})
        return send(200,result)
    except Rejected as e: return send(403,{'error':str(e)})
    except sqlite3.IntegrityError: return send(409,{'error':'该批次或操作编号已存在，请刷新核对'})
    except (ValueError,TypeError,KeyError,ArithmeticError) as e: return send(400,{'error':str(e)[:240]})
    except Exception: return send(502,{'error':'后台未返回可核验结果，请刷新后核对原记录'})
