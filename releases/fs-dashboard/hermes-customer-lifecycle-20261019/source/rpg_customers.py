"""RPG customer follow-up uses the published MMOEXP orders and a separate private journal."""
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
import hashlib
import json
import logging
from pathlib import Path
import re
import sqlite3
import threading
import time

from customer_segments import is_repeat, load_config, stage, tier
from maintenance_email import read_coupon_activity
from maintenance_review import email_key, valid_email
from maintenance_sources import UserProjection, checked_order_number
from maintenance_stages import SHANGHAI

GAMES = ('456', '552')
CONFIG = '/var/lib/fs-customer-segments/segments.json'
STAGES = ('recent', 'silent', 'lost', 'long_lost', 'unverified')
OUTCOMES = ('claimed', 'contacted', 'replied', 'closed')
CONTACT = ('contacted', 'replied')
PAGE = 25


def make_snapshot(facts, config):
    groups = {game: {} for game in GAMES}
    with facts.snapshot() as db:
        for row in facts._rows(db, games=GAMES, valid=True):
            customer = row['customer_id']
            if not customer:
                continue
            body = json.loads(row['body'])
            item = groups[row['gid']].setdefault(customer, {'id': customer, 'orders': [], 'known': Decimal(0), 'unknown': 0})
            value = body.get('amount_usd')
            if value is None:
                item['unknown'] += 1
            else:
                item['known'] += Decimal(str(value))
            item['orders'].append((row['paid_at'], checked_order_number(row, body), value))
        # Resolve only identities with at least one qualifying order.
        ids = sorted(set().union(*(group.keys() for group in groups.values())))
        emails = {}
        for offset in range(0, len(ids), 400):
            batch = ids[offset:offset+400]
            sql = 'SELECT customer_id,email FROM identities WHERE customer_id IN (' + ','.join('?' for _ in batch) + ')'
            for customer, email in db.execute(sql, batch):
                if customer in emails and emails[customer] != email:
                    raise ValueError('rpg_identity_conflict')
                emails[customer] = email
    for game, members in groups.items():
        for member in members.values():
            orders = member['orders']
            orders.sort()
            last = orders[-1][0]
            member.update(email=emails.get(member['id']), last=last, first=orders[0][0],
                          count=len(orders), amount=str(member['known']),
                          tier=tier(member['known'], game, config) or 'other',
                          stage=stage(last, facts.day, game, config,
                                      facts.covered(datetime.fromisoformat(last), facts.cutoff)))
    return groups


class RPGCustomers:
    def __init__(self, root):
        self.path = Path(root) / 'rpg-followups.sqlite3'
        with closing(self.connect()) as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS notes(
                    seq INTEGER PRIMARY KEY, request TEXT NOT NULL UNIQUE, game TEXT NOT NULL,
                    customer TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL, outcome TEXT NOT NULL,
                    note TEXT NOT NULL, due TEXT NOT NULL, previous INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS customer_notes ON notes(game,customer,seq);
            ''')
        self.lock = threading.Lock()
        self.refreshing = False
        self.last_check = 0
        self.snapshot = None
        self.error = False

    def connect(self):
        db = sqlite3.connect(self.path, timeout=8)
        db.row_factory = sqlite3.Row
        return db

    def refresh(self):
        try:
            facts = UserProjection().read(datetime.now(SHANGHAI))
            config, version, _ = load_config(Path(CONFIG))
            key = (facts.publication['publication_id'], version)
            if self.snapshot is None or self.snapshot['key'] != key:
                members = make_snapshot(facts, config)
                self.snapshot = dict(key=key, members=members, day=facts.day.isoformat(),
                                     cutoff=facts.cutoff.isoformat(), facts=facts)
            self.error = False
        except Exception:
            logging.getLogger(__name__).exception('RPG customer publication unavailable')
            self.error = True
        finally:
            with self.lock:
                self.refreshing = False
                self.last_check = time.monotonic()

    def current(self):
        with self.lock:
            interval = 15 if self.error else 90
            if not self.refreshing and (not self.last_check or time.monotonic()-self.last_check >= interval):
                self.refreshing = True
                threading.Thread(target=self.refresh, daemon=True, name='rpg-customers-read').start()
            return self.snapshot

    def handle(self, user, action, data):
        game = data.get('game')
        if game not in GAMES:
            raise ValueError('rpg_game')
        snap = self.current()
        if snap is None:
            return dict(state='error' if self.error else 'loading')
        if action in ('rpg_list', 'rpg_audience', 'rpg_email_export'):
            result = self.listing(game, data, snap, audience=action != 'rpg_list')
            if action == 'rpg_email_export':
                activity = read_coupon_activity(suppressions=True)
                if activity is None:
                    raise ValueError('rpg_email_suppression_unavailable')
                members = []
                suppressed = 0
                for address in result['members']:
                    if not valid_email(address) or not address.isprintable():
                        result['invalid'] += 1
                    elif email_key(address) in activity['suppressed']:
                        suppressed += 1
                    else:
                        members.append(address)
                result = dict(members=members, count=len(members), invalid=result['invalid'],
                              duplicates=result['duplicates'], suppressed=suppressed, matched=result['matched'],
                              audienceFingerprint=result['fingerprint'])
        else:
            member = snap['members'][game].get(data.get('id'))
            if member is None:
                raise ValueError('rpg_customer_unavailable')
            if action == 'rpg_followup':
                self.save(user, game, member['id'], data)
            elif set(data) != {'game','id'}:
                raise ValueError('rpg_detail_fields')
            result = self.detail(game, member, snap)
        return dict(result, state='ready', day=snap['day'], stale=self.error)

    def listing(self, game, data, snap, *, audience=False):
        if set(data) - {'game','q','stage','tier','queue','page'}:
            raise ValueError('rpg_list_fields')
        query = data.get('q', '')
        segment, value, queue = (data.get(k, '') for k in ('stage','tier','queue'))
        page = data.get('page', 1)
        if (not isinstance(query, str) or len(query)>160 or type(page) is not int or not 1<=page<=100000
                or segment not in ('', *STAGES) or value not in ('','high','ultra','other')
                or queue not in ('','due','open','contacted','repurchased')):
            raise ValueError('rpg_filters')
        today = datetime.now(SHANGHAI).date().isoformat()
        with closing(self.connect()) as db:
            last = {r['customer']: r for r in db.execute('''
                SELECT n.* FROM notes n JOIN (SELECT customer,max(seq) seq FROM notes WHERE game=? GROUP BY customer) t
                ON n.seq=t.seq''',(game,))}
            contacts = dict(db.execute("SELECT customer,min(at) FROM notes WHERE game=? AND outcome IN ('contacted','replied') GROUP BY customer",(game,)))
        stats = dict(total=0,due=0,contacted=0,repurchased=0)
        results = []
        query = query.strip().casefold()
        for cid, m in snap['members'][game].items():
            note = last.get(cid)
            due = note['due'] if note else ''
            open_case = bool(note and note['outcome'] != 'closed')
            is_due = bool(open_case and due and due <= today)
            contacted = contacts.get(cid)
            returned = bool(contacted and m['last'] > contacted and is_repeat(m['first'], m['last']))
            stats['total'] += 1
            stats['due'] += is_due
            stats['contacted'] += bool(contacted)
            stats['repurchased'] += returned
            if (segment and segment != m['stage'] or value and value != m['tier']
                    or queue and not {'due':is_due, 'open':open_case, 'contacted':contacted, 'repurchased':returned}[queue]
                    or query and query not in (m['email'] or '').casefold() and query not in cid.casefold()):
                continue
            results.append((not is_due, due or '9999', -m['known'], cid))
        results.sort()
        total = len(results)
        if audience:
            if self.error:
                raise ValueError('rpg_publication_unavailable')
            members = set()
            invalid = duplicates = 0
            for *_, cid in results:
                address = (snap['members'][game][cid]['email'] or '').strip().lower()
                if len(address) > 254 or not re.fullmatch(r'[^\s,;<>@]+@[^\s,;<>@]+\.[^\s,;<>@]+', address):
                    invalid += 1
                elif address in members:
                    duplicates += 1
                else:
                    members.add(address)
            addresses = sorted(members)
            fingerprint = hashlib.sha256('\n'.join(addresses).encode()).hexdigest()
            return dict(members=addresses, count=len(addresses), matched=total, invalid=invalid,
                        duplicates=duplicates, fingerprint=fingerprint, businessDay=today)
        page = min(page, max(1, (total+PAGE-1)//PAGE))
        items = []
        for *_, cid in results[(page-1)*PAGE:page*PAGE]:
            m = snap['members'][game][cid]
            row = {k:m[k] for k in ('id','email','stage','tier','amount','unknown','count','last')}
            n = last.get(cid)
            items.append(dict(row, outcome=n['outcome'] if n else '', due=n['due'] if n else '', owner=n['actor'] if n else ''))
        return dict(items=items, stats=stats, total=total, page=page, pages=max(1,(total+PAGE-1)//PAGE))

    def detail(self, game, member, snap):
        with closing(self.connect()) as db:
            notes = [dict(r) for r in db.execute('SELECT seq,actor,at,outcome,note,due FROM notes WHERE game=? AND customer=? ORDER BY seq DESC',(game,member['id']))]
        contact = next((n['at'] for n in reversed(notes) if n['outcome'] in CONTACT), None)
        repurchases = [o for o in member['orders'] if contact and o[0] > contact and is_repeat(member['first'],o[0])]
        covered = bool(contact and contact < snap['cutoff'] and snap['facts'].covered(datetime.fromisoformat(contact), datetime.fromisoformat(snap['cutoff'])))
        effect = dict(contact=contact, count=len(repurchases), covered=covered,
                      amount=str(sum((Decimal(str(o[2])) for o in repurchases if o[2] is not None), Decimal(0))),
                      unknown=sum(o[2] is None for o in repurchases))
        public = {k:member[k] for k in ('id','email','stage','tier','amount','count','unknown','first','last')}
        return dict(customer=public, notes=notes, orders=member['orders'][-20:][::-1], effect=effect)

    def save(self, user, game, customer, data):
        if set(data) != {'game','id','request','previous','outcome','note','due'}:
            raise ValueError('rpg_note_fields')
        request, previous, outcome, note, due = (data[k] for k in ('request','previous','outcome','note','due'))
        if (not isinstance(request,str) or not re.fullmatch('[0-9a-f]{32}',request)
                or type(previous) is not int or previous < 0 or outcome not in OUTCOMES
                or not isinstance(note,str) or not 1 <= len(note.strip()) <= 1000 or not isinstance(due,str)
                or due and (date.fromisoformat(due).isoformat() != due or outcome == 'closed')):
            raise ValueError('rpg_note_invalid')
        args = (game,customer,user,outcome,note.strip(),due,previous)
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT game,customer,actor,outcome,note,due,previous FROM notes WHERE request=?',(request,)).fetchone()
            if old:
                if tuple(old) != args:
                    raise ValueError('rpg_request_conflict')
                return
            head = db.execute('SELECT coalesce(max(seq),0) FROM notes WHERE game=? AND customer=?',(game,customer)).fetchone()[0]
            if head != previous:
                raise ValueError('rpg_note_changed')
            db.execute('INSERT INTO notes(game,customer,actor,outcome,note,due,previous,request,at) VALUES(?,?,?,?,?,?,?,?,?)',
                       (*args,request,datetime.now(SHANGHAI).isoformat(timespec='seconds')))
