"""One optional morning digest. No provider credentials or collection code here."""
import argparse
import base64
import datetime as dt
import hashlib
import hmac
import http.client
import json
import os
import re
import sqlite3
import stat
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode,urlsplit

from .contracts import BUSINESS_TZ
from . import snapshot

PAGE='https://47.85.224.112/dashboard/analytics/seo/'


def today_alerts(root,today):
    meta=snapshot.current(root)
    if not meta or meta['publication_date']!=today: return []
    # One send per day, so the frozen R1..R5 sorted first page is sufficient.
    return snapshot.read(root,meta['snapshot_id'],'alerts','FC27',limit=15)['rows']


def send_bot(config,text):
    stamp=str(int(time.time()*1000)); secret=config['secret'].encode()
    sign=base64.b64encode(hmac.new(secret,stamp.encode()+b'\n'+secret,hashlib.sha256).digest()).decode()
    path=urlsplit(config['webhook']); target=path.path+'?'+path.query+'&'+urlencode(dict(timestamp=stamp,sign=sign))
    conn=http.client.HTTPSConnection('oapi.dingtalk.com',timeout=8)
    try:
        body={'msgtype':'markdown','markdown':{'title':'FC27 排名提醒','text':text},'at':{'isAtAll':False}}
        conn.request('POST',target,json.dumps(body).encode(),{'Content-Type':'application/json'})
        response=conn.getresponse(); data=json.loads(response.read(8192))
        if response.status!=200 or type(data.get('errcode')) is not int: raise ValueError('BOT_UNKNOWN')
        if data['errcode']!=0: raise Rejected()
    finally: conn.close()


class Rejected(Exception): pass


def load(path):
    try: mode=path.lstat()
    except FileNotFoundError: return None
    if not stat.S_ISREG(mode.st_mode) or (os.name!='nt' and (mode.st_uid!=os.geteuid() or stat.S_IMODE(mode.st_mode)!=0o600)):
        raise ValueError('NOTIFY_PRIVATE_CONFIG_REQUIRED')
    config=json.loads(path.read_text(encoding='utf-8'))
    if config.get('enabled') is not True: return None
    if (not config.get('group') or not config.get('secret') or
        not re.fullmatch(r'https://oapi\.dingtalk\.com/robot/send\?access_token=[a-zA-Z0-9_-]+',config.get('webhook',''))):
        raise ValueError('NOTIFY_CONFIG_INVALID')
    return config


def clean(text):
    text=' '.join(str(text if text is not None else '—').split())[:100]
    return re.sub(r'([\\`*_{}\[\]()<>!#@|])',r'\\\1',text)


def dispatch(root,control,config_path,today,send=send_bot):
    config=load(Path(config_path))
    if not config: return dict(status='disabled')
    alerts=sorted(today_alerts(root,today),key=lambda a:(a['rule'],a.get('keyword_id') or '',a.get('device') or ''))[:15]
    if not alerts: return dict(status='no_alerts')
    lines=['### FC27 排名提醒 · '+today]
    for a in alerts:
        values=[a.get(k) for k in ('rule','country','keyword','device') if a.get(k)]
        lines.append('- '+' · '.join(map(clean,values))+'：'+clean(a['before'])+' → '+clean(a['after']))
    lines.append('[查看 FS 告警证据，交 SEO 负责人核查]('+PAGE+')')
    directory=Path(control); directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    with closing(sqlite3.connect(str(directory/'rank-notify.db'))) as db:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS deliveries(day TEXT,rule TEXT,word TEXT,device TEXT,status TEXT,PRIMARY KEY(day,rule,word,device))')
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM deliveries WHERE day=? AND status IN ('sending','sent','unknown')",(today,)).fetchone():
                return dict(status='deduplicated')
            db.executemany('INSERT OR REPLACE INTO deliveries VALUES (?,?,?,?,?)',[(today,a['rule'],a.get('keyword_id') or '',a.get('device') or '','sending') for a in alerts])
        # A timeout/crash may follow a successful send. Never blindly replay it.
        try: send(config,'\n\n'.join(lines)); status='sent'
        except Rejected: status='rejected'
        except Exception: status='unknown'
        with db: db.execute("UPDATE deliveries SET status=? WHERE day=? AND status='sending'",(status,today))
        return dict(status=status,count=len(alerts))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config',required=True);parser.add_argument('--notify-config',required=True)
    args=parser.parse_args()
    try:
        config=json.loads(Path(args.config).read_text(encoding='utf-8'))
        result=dispatch(config['data_root'],config['control_root'],args.notify_config,dt.datetime.now(BUSINESS_TZ).date().isoformat())
    except Exception: result=dict(status='unavailable')
    print(json.dumps(result)); return int(result['status'] in ('unknown','rejected','unavailable'))


if __name__=='__main__': raise SystemExit(main())
