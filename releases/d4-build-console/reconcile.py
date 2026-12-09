"""Read-only reconciliation for the current S16 Softcore equipment market."""
import argparse
import datetime as dt
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import html
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.parse
import urllib.request

CST = dt.timezone(dt.timedelta(hours=8))
SCOPE = [('site_id', '=', '266'), ('gid', '=', '456')]
GEAR = SCOPE + [('aid', '=', '15943'), ('top_cid', '=', '2')]
CATEGORIES = {cid: cat for cat, cids in json.loads(
    Path(__file__).with_name('gear-categories.json').read_text()).items() for cid in cids}
FORMAT = '%Y-%m-%d %H:%M:%S'
ORDER_REALM = '[season 16 softcore]'
S16_OPEN = 1796146200  # 2026-12-02 01:30 Asia/Shanghai
MODEL_FLOOR = 45691797  # Last model recorded at the season opening
CLOSED = {'已退款','已取消','已关闭'}
MAX_CHECKS = 24
SALE_WINDOW_HOURS = 3
SLOTS = re.compile(r'(?:(?:unique|legendary|ancestral|mythic|rare|magic|two[- ]handed|one[- ]handed|2h|1h) )*(?:helm(?:et)?|chest armou?r|gloves?|pants|legs?|boots?|amulet|ring|sword|greatsword|axe|mace|dagger|wand|focus|bow|crossbow|staff|scythe|polearm|shield|totem|glaive|quarterstaff|flail)s?',re.I)

def stamp(epoch):
    return dt.datetime.fromtimestamp(epoch, CST).strftime(FORMAT)

def epoch(value):
    return int(dt.datetime.strptime(value, FORMAT).replace(tzinfo=CST).timestamp())

def init(db):
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS feeds(name TEXT PRIMARY KEY, cursor INTEGER, until_ts INTEGER, page INTEGER, status TEXT);
    CREATE TABLE IF NOT EXISTS items(mid TEXT PRIMARY KEY, listed INTEGER DEFAULT 0, paid INTEGER DEFAULT 0,
      sold INTEGER DEFAULT 0, checked INTEGER DEFAULT 0, due INTEGER DEFAULT 0, backend TEXT DEFAULT '',
      result TEXT DEFAULT '', first_diff INTEGER DEFAULT 0, hits INTEGER DEFAULT 0, retries INTEGER DEFAULT 0,
      evidence INTEGER DEFAULT 0, queued INTEGER DEFAULT 1, watched INTEGER DEFAULT 0, off_seen INTEGER DEFAULT 0);
    CREATE TABLE IF NOT EXISTS open_orders(oid TEXT PRIMARY KEY, paid INTEGER, due INTEGER);
    CREATE INDEX IF NOT EXISTS work ON items(queued,due);
    CREATE TABLE IF NOT EXISTS history(mid TEXT, source TEXT, event INTEGER, observed INTEGER,
      PRIMARY KEY(mid,source,event));
    CREATE TABLE IF NOT EXISTS monitor_start(ts INTEGER);
    CREATE TABLE IF NOT EXISTS listing_sales(oid TEXT,mid TEXT,paid INTEGER,state TEXT,checked INTEGER,
      PRIMARY KEY(oid,mid));
    CREATE INDEX IF NOT EXISTS listing_sales_match ON listing_sales(mid,paid);
    CREATE TABLE IF NOT EXISTS listing_sale_amounts(
      oid TEXT, mid TEXT, usd_cents INTEGER, PRIMARY KEY(oid,mid));
    """)

def remember(db, mid, source, ts):
    assert source in ('listed','paid','sold')
    db.execute('INSERT OR IGNORE INTO items(mid) VALUES(?)',(mid,))
    db.execute(f'UPDATE items SET {source}=?,queued=1,due=0 WHERE mid=? AND {source}<?',(ts,mid,ts))

def equipment_lines(row):
    body = html.unescape(re.sub(r'<[^>]+>', ' ', row['content']))
    parts = re.split(r'(\[(?:Season\s+\d+|Eternal)[^\]]*\])', body, flags=re.I)
    for realm, lines in zip(parts[1::2],parts[2::2]):
        if realm.casefold() == ORDER_REALM:
            for line in lines.split('☑')[1:]:
                match=re.search(r'^\s*([^#]{1,70}?)\s+-\s+.{1,240}?#([1-9]\d{4,12})\s*[x×]\s*\d+\s*=',line,re.I|re.S)
                if match and int(match[2])>MODEL_FLOOR and SLOTS.fullmatch(' '.join(match[1].split())):
                    yield match[2], line[match.end():].strip()

def order_numbers(row):
    return (mid for mid,_ in equipment_lines(row))

def line_amounts(row, lines):
    # Each value after '=' is already extended for quantity, in the order currency.
    # No order-level fees, discounts or loyalty credits are allocated to a listing.
    unknown = dict.fromkeys(mid for mid, _ in lines)
    sign = row.get('currency_sign')
    try:
        rate = Decimal(str(row.get('rate')))
        refund = Decimal(str(row.get('return_money')))
        if (not isinstance(sign,str) or not sign.strip() or not rate.is_finite() or rate <= 0
                or not re.fullmatch('[A-Z]{3}', str(row.get('currency_code')))
                or (row['currency_code']=='USD' and rate!=1) or refund!=0):
            return unknown
        symbol=unicodedata.normalize('NFKC',sign.strip())
        pattern = re.compile(re.escape(symbol)+r'\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,6})?)\s*,?\s*')
        totals = {}
        for mid, tail in lines:
            match = pattern.fullmatch(unicodedata.normalize('NFKC',tail))
            if not match:
                totals[mid] = None
            elif totals.get(mid, 0) is not None:
                totals[mid] = totals.get(mid, 0) + Decimal(match[1].replace(',',''))
        return {mid: None if value is None else int((value * 100 / rate).quantize(Decimal(1), rounding=ROUND_HALF_UP))
                for mid,value in totals.items()}
    except (ValueError, InvalidOperation, OverflowError):
        return unknown

def gear(row):
    realm = row.get('game_area_format') or (row.get('gameArea') or {}).get('title')
    return (realm=='Season 16 Softcore' and int(row['mid'])>MODEL_FLOOR
            and int(row['cid']) in CATEGORIES and str(row.get('auto_off'))=='1'
            and str(row.get('title','')).rstrip().endswith('#'+str(row['mid'])))

def save_sale(db, row, now):
    oid = str(row['id'])
    db.execute('DELETE FROM listing_sale_amounts WHERE oid=?',(oid,))
    db.execute('DELETE FROM listing_sales WHERE oid=?',(oid,))
    db.execute('DELETE FROM open_orders WHERE oid=?',(oid,))
    if str(row['pay_status'])!='1' or row.get('status_format') in CLOSED: return
    paid = epoch(row['paytime'])
    if paid<S16_OPEN: return
    lines=list(equipment_lines(row))
    mids={mid for mid,_ in lines}
    if not mids: return
    complete=row.get('status_format')=='已完成'
    if complete:
        db.executemany('INSERT INTO listing_sale_amounts VALUES(?,?,?)',
                       [(oid,mid,amount) for mid,amount in line_amounts(row,lines).items()])
    for mid in mids:
        remember(db,mid,'paid',paid)
        if complete: remember(db,mid,'sold',paid)
    if not complete:
        db.execute('INSERT INTO open_orders VALUES(?,?,?)',(oid,paid,now+600))
    db.executemany('INSERT INTO listing_sales VALUES(?,?,?,?,?)',
                   [(oid,mid,paid,row.get('status_format') or '',now) for mid in mids])

def sale_summary(db, api, state_file, now, status):
    state = json.loads(state_file.read_text(encoding='utf8'))
    if not state.get('cartStarted'): return None
    db.execute('CREATE TEMP TABLE cart_gear(mid TEXT,added INTEGER,PRIMARY KEY(mid,added))')
    receipts = ((ref.split('/g')[1],ts) for ref,ts in state['receipts'].items() if '/g' in ref)
    db.executemany('INSERT OR IGNORE INTO cart_gear VALUES(?,?)',receipts)
    matched = f"""FROM listing_sales s LEFT JOIN listing_sale_amounts a ON a.oid=s.oid AND a.mid=s.mid WHERE EXISTS
          (SELECT 1 FROM cart_gear c WHERE c.mid=s.mid AND c.added<s.paid AND c.added>=s.paid-{SALE_WINDOW_HOURS * 3600})"""
    due = [r[0] for r in db.execute('SELECT s.oid '+matched+
           " AND s.checked < ? - CASE WHEN s.state='已完成' THEN 86400 ELSE 600 END GROUP BY s.oid ORDER BY min(s.checked) LIMIT 20",(now,))]
    # Pre-existing completed listings have no amount record. Fetch a bounded batch
    # together with the usual status refresh, including recently checked orders.
    backfill = db.execute('SELECT DISTINCT s.oid '+matched+
                          " AND s.state='已完成' AND a.oid IS NULL ORDER BY s.oid LIMIT 80")
    due = sorted(set(due).union(r[0] for r in backfill))
    if due and api:
        rows,total=page(api,'orders',SCOPE+[('id','IN',','.join(due))],1,100)
        if {str(r['id']) for r in rows}!=set(due): raise ValueError('incomplete sales check')
        for r in rows: save_sale(db,r,now)
    cutoff=now-38*86400
    db.execute('DELETE FROM listing_sale_amounts WHERE oid IN (SELECT oid FROM listing_sales WHERE paid<?)',(cutoff,))
    db.execute('DELETE FROM listing_sales WHERE paid<?',(cutoff,))
    daily={}
    for paid,complete,cents,missing in db.execute(
            "SELECT s.paid,max(s.state='已完成'),sum(a.usd_cents),count(*)-count(a.usd_cents) "+
            matched+" GROUP BY s.oid,s.paid"):
        day=stamp(paid)[:10]
        row=daily.setdefault(day,{'paid':0,'complete':0,'gearUsdCents':0,'amountPending':0})
        row['paid']+=1
        row['complete']+=int(complete)
        if complete:
            row['gearUsdCents']+=cents or 0
            row['amountPending']+=missing
    feed=db.execute("SELECT cursor-1,status FROM feeds WHERE name='orders'").fetchone()
    return dict(days=daily,gearAmountUnit='usd_cents',windowHours=SALE_WINDOW_HOURS,started=state['cartStarted'],through=feed[0] if feed else None,
                healthy=bool(feed and feed[1]=='ok' and now-feed[0]<720 and 'orders' not in status and 'admin' not in status))

def page(api, kind, filters, number, limit, order='id,asc'):
    from campaign_backend.adapters import LIST_ROUTES, search
    data = api._get(LIST_ROUTES[kind], page=number, limit=limit, order=order, **search(filters))
    rows, total = data['list'], int(data['total'])
    if not isinstance(rows,list) or total < 0 or len(rows)!=min(limit,max(0,total-(number-1)*limit)):
        raise ValueError('incomplete page')
    if len({str(row['id']) for row in rows}) != len(rows): raise ValueError('duplicate rows')
    for row in rows:
        for field,value in (('site_id','266'),('gid','456')):
            if str(row[field])!=value: raise ValueError('wrong site or game')
        if kind=='goods' and (str(row['aid'])!='15943' or str(row['top_cid'])!='2'):
            raise ValueError('wrong equipment scope')
    return rows,total

def ingest(db, api, kind, now):
    initial = S16_OPEN
    db.execute("INSERT OR IGNORE INTO feeds VALUES(?,?,0,1,'pending')",(kind,initial))
    db.commit()
    for _ in range(2):
        row=db.execute('SELECT * FROM feeds WHERE name=?',(kind,)).fetchone()
        # Re-read the minute around the last boundary. Duplicate events are idempotent.
        start=max(S16_OPEN,row['cursor']-60)
        end=row['until_ts'] or min(row['cursor']+(86400 if kind=='orders' else 1800),now-45)
        if end<start: return
        field='paytime' if kind=='orders' else 'shelf_time'
        filters=(SCOPE+[('pay_status','=','1')] if kind=='orders' else GEAR)
        filters=filters+[(field,'RANGE',stamp(start)+','+stamp(end))]
        rows,total=page(api,kind,filters,row['page'],80)
        with db:
            for r in rows:
                ts=epoch(r[field]) if kind=='orders' else int(r[field])
                if not start<=ts<=end: raise ValueError('time filter mismatch')
                if kind=='orders':
                    if str(r['pay_status'])!='1': raise ValueError('payment filter mismatch')
                    save_sale(db,r,now)
                elif gear(r):
                    remember(db,str(r['mid']),'listed',ts)
            if row['page']*80 < total:
                db.execute("UPDATE feeds SET until_ts=?, page=page+1,status='ok' WHERE name=?",(end,kind))
            else:
                db.execute("UPDATE feeds SET cursor=?,until_ts=0,page=1,status='ok' WHERE name=?",(end+1,kind))
                if end>=now-45: return

def admin_state(row):
    if str(row['status'])=='0': return 'off'
    if str(row['status'])!='1': return 'unknown'
    total,num=int(row['total']),int(row['num'])
    if total<0 or num<1 or str(row['min_qty'])!='1': return 'unknown'
    return 'on' if total>=num else 'off'

def store_state(index, row):
    rows,total=index['list'],int(index['total'])
    if not isinstance(rows,list) or total<len(rows): return 'unknown'
    found=[r for r in rows if str(r.get('id'))==str(row['id'])]
    if not found: return 'off' if len(rows)==total else 'unknown'
    if len(found)!=1: return 'unknown'
    r=found[0]
    if any(str(r.get(k))!=str(row[k]) for k in ('id','mid','gid','aid','cid','top_cid')) or not gear(r):
        return 'unknown'
    if str(r.get('status'))=='0': return 'off'
    if r.get('has_sku') not in (False,0,'0') or r.get('saleprop') or float(r.get('price_discount') or r.get('price') or 0)<=0: return 'unknown'
    return admin_state(r)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args): return None

def public_index(mid,category):
    fields=dict(site_id='266',Game_id='456',aid='15943',top_cid='2',level='1',
        category_id=category,keyword=str(mid),page='1',perpage='12',get_about_multi_by_cid='1')
    req=urllib.request.Request('https://www.mmoexp.com/ajax/goods',urllib.parse.urlencode(fields).encode(),
        headers={'User-Agent':'Mozilla/5.0','X-Requested-With':'XMLHttpRequest','Referer':'https://www.mmoexp.com/events/D4-Build-Shop.html'})
    with urllib.request.build_opener(NoRedirect()).open(req,timeout=7) as response:
        data=response.read(1024*1024+1)
        if len(data)>1024*1024: raise ValueError('oversize response')
        return json.loads(data)['goods']['index']

def order_only(mid,budget):
    # Deleted backend rows can still have an exact paid order. Search all supported
    # shelf categories before accepting absence. Never infer stock from HTTP errors.
    categories=sorted(set(CATEGORIES.values()))
    if budget<len(categories): return 'unknown',0
    used=0
    for category in categories:
        used+=1
        try:
            index=public_index(mid,category);rows=index['list']
            if not isinstance(rows,list) or int(index['total'])!=len(rows):return 'unknown',used
            matches=[r for r in rows if str(r.get('mid'))==mid]
            if len(matches)>1:return 'unknown',used
            if matches:
                r=matches[0]
                if (not gear(r) or str(r['gid'])!='456' or str(r['aid'])!='15943'
                    or str(r['top_cid'])!='2' or CATEGORIES[int(r['cid'])]!=category):return 'unknown',used
                state=store_state(index,r)
                if state!='off':return state,used
        except (ValueError,KeyError,TypeError,OSError):return 'unknown',used
        time.sleep(1)
    return 'off',used

def work(db,now):
    # Reserve room both for incoming changes and for older tracked listings.
    picks={}
    def add(query,limit):
        for r in db.execute(query+' LIMIT ?',(now,limit)):
            picks[r['mid']]=r
    add('SELECT * FROM items WHERE due<=? AND queued=1 ORDER BY (paid>0) DESC,due,listed',15)
    add('SELECT * FROM items WHERE due<=? AND hits>0 ORDER BY due',5)
    add('SELECT * FROM items WHERE due<=? AND queued=0 AND hits=0 ORDER BY due',4)
    add('SELECT * FROM items WHERE due<=? ORDER BY queued DESC,(paid>0) DESC,due,listed',MAX_CHECKS)
    return list(picks.values())[:MAX_CHECKS]

def observe(db,item,r,store,now,absent=False):
    backend=admin_state(r) if r else 'off' if absent else 'unknown'
    listed=int(r.get('shelf_time') or 0) if r else 0
    sold=item['sold'] and item['sold']>=listed
    off_seen=item['off_seen']
    if backend=='on': off_seen=0
    if backend=='off' and item['backend']=='on' and not off_seen: off_seen=now
    if backend!='unknown':
        db.execute('UPDATE items SET backend=?,off_seen=? WHERE mid=?',(backend,off_seen,item['mid']))
    if 'unknown' in (backend,store):
        retries=item['retries']+1
        db.execute('UPDATE items SET checked=?,result=CASE WHEN hits=0 THEN ? ELSE result END,retries=?,due=? WHERE mid=?',
                   (now,'unknown',retries,now+min(3600,300*retries),item['mid']))
        return
    result=('sold_visible' if sold and store=='on' else 'off_visible' if backend=='off' and store=='on'
            else 'on_missing' if backend=='on' and store=='off' else 'match')
    same=result==item['result']
    hits=(item['hits']+1 if same else 1) if result!='match' else 0
    first=(item['first_diff'] if same else now) if hits else 0
    if not hits:
        if off_seen and store=='off':
            db.execute('INSERT OR IGNORE INTO history VALUES(?,?,?,?)',(item['mid'],'下架（从巡检发现起）',off_seen,now))
        if item['sold'] and store=='off' and sold:
            db.execute('INSERT OR IGNORE INTO history VALUES(?,?,?,?)',(item['mid'],'成交',item['sold'],now))
        elif item['listed'] and backend=='on' and store=='on' and listed==item['listed']:
            db.execute('INSERT OR IGNORE INTO history VALUES(?,?,?,?)',(item['mid'],'上架',listed,now))
    due=now+(300 if hits else 3600 if backend=='on' else 86400)
    db.execute('UPDATE items SET checked=?,due=?,queued=0,backend=?,result=?,hits=?,first_diff=?,retries=0,evidence=? WHERE mid=?',
               (now,due,backend,result,hits,first,now,item['mid']))

def check_items(db,api,now):
    batch=work(db,now)
    if not batch: return 0,False
    wanted={x['mid'] for x in batch}
    rows,total=page(api,'goods',GEAR+[('mid','IN',','.join(sorted(wanted)))],1,80)
    if total!=len(rows) or any(str(r['mid']) not in wanted for r in rows): raise ValueError('batch filter mismatch')
    by_mid={}
    for r in rows: by_mid.setdefault(str(r['mid']),[]).append(r)
    count=0
    failures=0
    for item in batch:
        if count>=MAX_CHECKS:break
        choices=by_mid.get(item['mid'],[])
        r=choices[0] if len(choices)==1 else None
        if r and not gear(r):
            # A changed identity is inconclusive. Keep earlier evidence for review.
            r=None
        store='unknown'
        if r:
            try: store=store_state(public_index(r['mid'],CATEGORIES[int(r['cid'])]),r)
            except (ValueError,KeyError,TypeError,OSError): pass
            count+=1
            failures=failures+1 if store=='unknown' else 0
            time.sleep(1)
        elif not choices:
            store,used=order_only(item['mid'],MAX_CHECKS-count)
            if not used:break
            count+=used
            failures=failures+1 if store=='unknown' else 0
        with db: observe(db,item,r,store,int(time.time()),absent=not choices)
        if failures>=3: return count,True
    return count,False

def watch_listings(db,api,now):
    # Compare a small rotating batch by ID; only changed rows need a storefront lookup.
    batch=db.execute("""SELECT mid,backend,listed FROM items WHERE queued=0 AND hits=0
        AND watched<? AND backend='on' ORDER BY watched,mid LIMIT 60""",(now-300,)).fetchall()
    if not batch: return
    wanted={r['mid'] for r in batch}
    rows,total=page(api,'goods',GEAR+[('mid','IN',','.join(sorted(wanted)))],1,80)
    if total!=len(rows) or any(str(r['mid']) not in wanted for r in rows): raise ValueError('watch filter mismatch')
    states={}
    for r in rows: states.setdefault(str(r['mid']),[]).append(r)
    with db:
        for item in batch:
            matches=states.get(item['mid'],[])
            r=matches[0] if len(matches)==1 else None
            changed=(not r or not gear(r) or admin_state(r)!=item['backend'])
            db.execute('UPDATE items SET watched=?,queued=CASE WHEN ? THEN 1 ELSE queued END,due=CASE WHEN ? THEN 0 ELSE due END WHERE mid=?',
                       (now,changed,changed,item['mid']))
            if r and gear(r) and item['listed']: remember(db,item['mid'],'listed',int(r.get('shelf_time') or 0))

def follow_orders(db,api,now):
    ids=[r[0] for r in db.execute('SELECT oid FROM open_orders WHERE due<=? ORDER BY due LIMIT 20',(now,))]
    if not ids:return
    rows,total=page(api,'orders',SCOPE+[('id','IN',','.join(ids))],1,20)
    if {str(r['id']) for r in rows}!=set(ids):raise ValueError('order filter mismatch')
    with db:
        for r in rows:
            save_sale(db,r,now)

def report(db,now,status,calls):
    rows=db.execute("""SELECT mid,result,hits,first_diff,evidence,retries FROM items WHERE hits>0
       ORDER BY (result IN ('sold_visible','off_visible')) DESC,hits>=2 DESC,first_diff LIMIT 50""")
    sql=lambda q:db.execute(q).fetchone()[0]
    started=sql('SELECT min(ts) FROM monitor_start') or now
    return dict(season=16,updated=now,status=status,requests=calls,tracked=sql('SELECT count(*) FROM items'),
        pending=sql('SELECT count(*) FROM items WHERE queued=1'),unknown=sql('SELECT count(*) FROM items WHERE retries>0'),
        alerts=sql('SELECT count(*) FROM items WHERE hits>=2'),suspect=sql('SELECT count(*) FROM items WHERE hits=1'),
        feeds=[dict(r) for r in db.execute("SELECT name,cursor-1 AS through,status FROM feeds WHERE name!='seed' ORDER BY name")],
        differences=[dict(r) for r in rows],openOrders=sql('SELECT count(*) FROM open_orders'),
        started=started,recent=[dict(r) for r in db.execute('SELECT mid,source,event,observed FROM history ORDER BY observed DESC,mid LIMIT 12')],
        latency=[dict(r) for r in db.execute(
        'SELECT source,count(*) AS n,round(avg(observed-event)) AS avg,max(observed-event) AS maximum FROM history WHERE observed>=? AND event>=? GROUP BY source',(now-86400,started))])

def export_s16(db, api, now, output):
    rows=db.execute('SELECT mid FROM items WHERE listed BETWEEN ? AND ? AND CAST(mid AS INTEGER)>?',
                    (S16_OPEN,now,MODEL_FLOOR))
    numbers=sorted(int(row[0]) for row in rows)
    if not numbers: raise ValueError('empty seasonal equipment list')
    target=output.with_name('s16-listings.json')
    tmp=target.with_suffix('.new')
    tmp.write_text(json.dumps({'season':16,'updated':now,'numbers':numbers},separators=(',',':')),encoding='utf-8')
    tmp.chmod(0o644)
    os.replace(tmp,target)

def run(root,output):
    import fcntl
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (root/'reconcile.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: return
        sys.path.insert(0,'/opt/fs-campaign-dashboard/backend')
        from campaign_backend.adapters import AdminRead
        db=sqlite3.connect((root/'reconcile-s16.sqlite').resolve().as_uri()+'?mode=rw',uri=True); init(db)
        if db.execute('SELECT mid FROM s16_boundary WHERE singleton=1').fetchone()[0]!=MODEL_FLOOR:
            raise ValueError('unverified opening boundary')
        now=int(time.time()); status=[]; calls=0; api=None; sales=None
        with db: db.execute('INSERT INTO monitor_start SELECT ? WHERE NOT EXISTS (SELECT 1 FROM monitor_start)',(now,))
        try:
            api=AdminRead.from_shared_session()
            for kind in ('orders','goods'):
                try: ingest(db,api,kind,now)
                except Exception:
                    db.rollback()
                    with db: db.execute("UPDATE feeds SET status='error' WHERE name=?",(kind,))
                    status.append(kind)
            try:follow_orders(db,api,now)
            except Exception:db.rollback();status.append('orders')
            try: watch_listings(db,api,now)
            except Exception: db.rollback();status.append('watch')
            try:
                calls,interrupted=check_items(db,api,now)
                if interrupted: status.append('compare')
            except Exception: db.rollback();status.append('compare')
        except Exception: status.append('admin')
        finally:
            try:
                with db: sales=sale_summary(db,api,root/'state-s16.json',int(time.time()),status)
            except Exception: status.append('sales')
            try: export_s16(db,api,int(time.time()),output)
            except Exception: status.append('S16 eligibility')
            if api: api.close()
        with db:
            db.execute('DELETE FROM history WHERE observed<?',(now-30*86400,))
            db.execute("DELETE FROM items WHERE backend='off' AND result='match' AND max(listed,paid)<?",(now-7*86400,))
        payload=report(db,int(time.time()),status,calls); payload['sales']=sales; db.close()
        tmp=output.with_suffix('.new'); tmp.write_text(json.dumps(payload,ensure_ascii=False),encoding='utf8')
        tmp.chmod(0o644);os.replace(tmp,output)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--state',type=Path,default=Path('/var/lib/d4-build-console'))
    parser.add_argument('--report',type=Path,default=Path('/var/www/dashboard/modules/arpg/d4-build/inventory.json'))
    options=parser.parse_args()
    run(options.state,options.report)
