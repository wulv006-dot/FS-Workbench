"""Merge missing local records. Only FS-authenticated snapshots may restore provenance."""
import hashlib
import hmac
import json
import os
import uuid

def key(store):
    path=store/'backup.key'
    try:
        with path.open('rb') as f: return f.read()
    except FileNotFoundError:
        with os.fdopen(os.open(str(path),os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'wb') as f:
            secret=os.urandom(32)
            f.write(secret)
        return secret

def signature(secret,data):
    raw=json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
    return hmac.new(secret,raw,hashlib.sha256).hexdigest()

def export(db,store,actor):
    tables={}
    for name in ('drafts','batches','audit'):
        # A backup contains the operator's workspace records, including each batch's original receipt.
        rows=db.execute('SELECT * FROM '+name+' WHERE actor=? ORDER BY rowid',(actor,))
        tables[name]=[dict(row) for row in rows]
    payload={'actor':actor,'tables':tables}
    return {'kind':'fs-coupon-workspace','version':1,'payload':payload,'signature':signature(key(store),payload)}

def restore(db,store,actor,data):
    payload=data.get('payload') or {}
    if payload.get('actor')!=actor or not hmac.compare_digest(signature(key(store),payload),str(data.get('signature',''))):
        raise ValueError('备份签名或原账号不匹配')
    tables=payload['tables']
    counts={'drafts':0,'batches':0,'audit':0}
    for row in tables['drafts']:
        if db.execute('SELECT id FROM drafts WHERE id=? OR native=?',(row['id'],row['native'])).fetchone():continue
        db.execute('INSERT INTO drafts VALUES(?,?,?,?,?,?)',tuple(row[k] for k in ('id','native','actor','data','version','busy')))
        counts['drafts']+=1
    for row in tables['batches']:
        if db.execute('SELECT id FROM batches WHERE id=? OR name=?',(row['id'],row['name'])).fetchone():continue
        b=json.loads(row['data'])
        if row['state']=='draft':
            # A restored old draft could have been sent after the snapshot. Never re-arm it.
            b['state']='unknown'
        db.execute('INSERT INTO batches VALUES(?,?,?,?,?)',(row['id'],row['name'],row['actor'],json.dumps(b,ensure_ascii=False),b['state']))
        counts['batches']+=1
    for row in tables['audit']:
        vals=tuple(row[k] for k in ('at','actor','action','target','detail'))
        if db.execute('SELECT 1 FROM audit WHERE at=? AND actor=? AND action=? AND target=? AND detail=?',vals).fetchone():continue
        db.execute('INSERT INTO audit(at,actor,action,target,detail) VALUES(?,?,?,?,?)',vals)
        counts['audit']+=1
    return counts
