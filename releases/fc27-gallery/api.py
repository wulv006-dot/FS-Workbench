"""Local-only HTTP API and persistent scheduler for the cloud Gallery tool."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import fcntl
import json
from pathlib import Path
import subprocess
import threading
import time
from urllib.parse import urlparse
import uuid
from coin_schedule import ready_coin_slot
from domain import validate, business_hash, TOKEN_SETTINGS
from storage import ROOT, atomic, read, now

APP = Path(__file__).resolve().parent
LOCK = threading.RLock()
WRITERS = {'chenchao','wulv','DY'}

def config():
    return read(ROOT/'settings.json')
def jobs():
    return sorted([read(p) for p in (ROOT/'jobs').glob('*.json')], key=lambda j:j['created_at'], reverse=True)
def blocked():
    return any(j['status'] in ('uncertain','dispatching','running') for j in jobs())


def outstanding_settings_request(cfg, tasks):
    request = cfg.get('settings_request', {})
    return (request.get('scope') and request.get('revision') == cfg['revision']
            and not any(job['id'] == request['id'] for job in tasks))


def queue(kind, actor, request_id, revision, scope='auto', coin_slot=None):
    request_id = str(uuid.UUID(request_id))
    path = ROOT/'jobs'/(request_id+'.json')
    previous = read(path)
    if previous:
        if previous['actor'] != actor or previous['kind'] != kind:
            raise ValueError('request_id_conflict')
        return previous
    cfg = config()
    if type(revision) is not int or cfg['revision'] != revision:
        raise ValueError('settings_changed_refresh')
    tasks = jobs()
    if outstanding_settings_request(cfg, tasks) and request_id != cfg['settings_request']['id'] and kind != 'reconcile':
        raise ValueError('settings_request_pending')
    if (blocked() and kind!='reconcile') or any(j['status'] in ('queued','running') for j in tasks):
        raise ValueError('task_busy_or_needs_reconcile')
    job = {'id':request_id,'kind':kind,'actor':actor,'revision':revision,'settings':cfg['settings'],
           'scope':scope,'created_at':now(),'status':'queued'}
    if coin_slot:
        job['coin_slot'] = coin_slot
    atomic(path, job)
    return job

def schedule():
    while True:
        job = None
        try:
            with LOCK:
                cfg = config()
                tasks = jobs()
                pending = [j for j in reversed(tasks) if j['status']=='queued']
                if not pending and not blocked():
                    if outstanding_settings_request(cfg, tasks):
                        request = cfg['settings_request']
                        pending = [queue('apply', cfg['actor'], request['id'], cfg['revision'], request['scope'])]
                    elif cfg['settings']['enabled']:
                        last = next((j['coin_slot'] for j in tasks if 'coin_slot' in j), None)
                        slot = ready_coin_slot(datetime.now(timezone.utc), last)
                        if slot:
                            pending = [queue('apply', 'scheduler', str(uuid.uuid4()), cfg['revision'], coin_slot=slot)]
                job = pending[0] if pending and (not blocked() or pending[0]['kind']=='reconcile') else None
                if job:
                    if job.get('coin_slot') and (not cfg['settings']['enabled']
                            or ready_coin_slot(datetime.now(timezone.utc), None) != job['coin_slot']):
                        job.update(status='failed', error='coin_schedule_slot_expired', finished_at=now())
                        atomic(ROOT/'jobs'/(job['id']+'.json'), job)
                        job = None
                        continue
                    job['status'] = 'running'
                    atomic(ROOT/'jobs'/(job['id']+'.json'), job)
                    state = read(ROOT/'schedule.json', {})
                    state.update(last_start_epoch=time.time(), last_start_at=now())
                    if job.get('coin_slot'):
                        state['last_coin_slot'] = job['coin_slot']
                    atomic(ROOT/'schedule.json', state)
            if job:
                # Serialize with the existing Coins/Players writer on the host.
                with open('/var/lib/fc27-cloud/state/price-writer.lock','a') as lock:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        with LOCK:
                            job['status'] = 'queued'
                            atomic(ROOT/'jobs'/(job['id']+'.json'),job)
                        time.sleep(5)
                        continue
                    result = subprocess.run([str(APP/'run_task.sh'),job['id']],capture_output=True,timeout=300)
                with LOCK:
                    final = read(ROOT/'jobs'/(job['id']+'.json'))
                    if final['status']=='running':
                        final.update(status='uncertain',error='worker_interrupted',finished_at=now())
                        atomic(ROOT/'jobs'/(job['id']+'.json'),final)
                    if final['status'] in ('failed','uncertain'):
                        cfg = config()
                        cfg['settings']['enabled'] = False
                        cfg['revision'] += 1
                        cfg['pause_reason'] = final.get('error','task_failed')
                        atomic(ROOT/'settings.json', cfg)
        except Exception:
            with LOCK:
                if job:
                    final = read(ROOT/'jobs'/(job['id']+'.json'))
                    if final and final['status']=='running':
                        final.update(status='uncertain',error='worker_interrupted',finished_at=now())
                        atomic(ROOT/'jobs'/(job['id']+'.json'),final)
                cfg = config()
                cfg['settings']['enabled'] = False
                cfg['revision'] += 1
                cfg['pause_reason'] = 'scheduler_failed_check_log'
                atomic(ROOT/'settings.json',cfg)
        time.sleep(2)

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def respond(self, status, value):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def actor(self):
        return self.headers.get('X-Authenticated-User','').strip()
    def do_GET(self):
        if not self.actor():
            self.respond(401, {'error':'authentication_required'})
            return
        path = urlparse(self.path).path
        if path in ('/','/index.html','/app.js'):
            name = 'app.js' if path=='/app.js' else 'index.html'
            body = (APP/name).read_bytes()
            self.send_response(200)
            self.send_header('Content-Type','application/javascript; charset=utf-8' if name.endswith('.js') else 'text/html; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.send_header('Content-Length',str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == '/api/state':
            with LOCK:
                recent = jobs()[:30]
                for job in recent:
                    job.pop('settings',None)
                self.respond(200, {'config':config(),'latest':read(ROOT/'latest.json'),
                                   'jobs':recent, 'blocked':blocked(),'writer':self.actor() in WRITERS,
                                   'server_time':now(),'schedule':read(ROOT/'schedule.json',{})})
            return
        self.respond(404, {'error':'not_found'})
    def do_POST(self):
        if self.actor() not in WRITERS:
            self.respond(403, {'error':'write_role_required'})
            return
        origin = self.headers.get('Origin')
        if self.headers.get('X-Forwarded-Proto') != 'https' or (origin and urlparse(origin).netloc != self.headers.get('Host')):
            self.respond(403, {'error':'https_same_origin_required'})
            return
        try:
            length = int(self.headers.get('Content-Length','0'))
            if not 0 < length <= 32000 or self.headers.get('Content-Type','').split(';')[0] != 'application/json':
                raise ValueError('json_body_required')
            data = json.loads(self.rfile.read(length))
            path = urlparse(self.path).path
            with LOCK:
                if path=='/api/settings':
                    if set(data) != {'settings','expected_revision','request_id'}:
                        raise ValueError('settings_request_invalid')
                    # Idempotency must precede revision validation.
                    request_id = str(uuid.UUID(data['request_id']))
                    settings = validate(data['settings'])
                    existing = read(ROOT/'jobs'/(request_id+'.json'))
                    if existing:
                        if existing['actor'] != self.actor() or existing['kind'] != 'apply' or existing['settings'] != settings:
                            raise ValueError('request_id_conflict')
                        self.respond(200, {'config':config(),'job':existing})
                        return
                    cfg = config()
                    previous = cfg.get('settings_request', {})
                    if previous.get('id') == request_id:
                        if (cfg['actor'] != self.actor() or cfg['settings'] != settings
                                or cfg['revision'] != previous['revision']):
                            raise ValueError('request_id_conflict')
                        job = queue('apply', self.actor(), request_id, cfg['revision'], previous['scope']) if previous['scope'] else None
                        self.respond(200, {'config': cfg, 'job': job})
                        return
                    if type(data['expected_revision']) is not int or data['expected_revision'] != cfg['revision']:
                        raise ValueError('settings_changed_refresh')
                    tasks = jobs()
                    busy = blocked() or any(j['status']=='queued' for j in tasks) or outstanding_settings_request(cfg, tasks)
                    # Emergency stop is permitted during an in-flight job, finishes current task.
                    only_stop = settings=={**cfg['settings'],'enabled':False}
                    if busy and not only_stop:
                        raise ValueError('task_busy_or_needs_reconcile')
                    if blocked() and settings['enabled']:
                        raise ValueError('needs_reconcile')
                    changed = business_hash(settings) != business_hash(cfg['settings'])
                    scope = None if busy or only_stop else ('full' if changed else 'auto')
                    cfg.update(settings=settings,revision=cfg['revision']+1,updated_at=now(),actor=self.actor(),pause_reason=None)
                    cfg['settings_request'] = {'id': request_id, 'revision': cfg['revision'], 'scope': scope}
                    atomic(ROOT/'settings.json',cfg)
                    # Saving business parameters automatically applies both packages.
                    job = queue('apply', self.actor(), request_id, cfg['revision'], scope) if scope else None
                    self.respond(200, {'config':cfg,'job':job})
                    return
                if path in ('/api/preview','/api/apply','/api/reconcile'):
                    if set(data) != {'request_id','expected_revision','scope'} or data['scope'] not in ('auto','full'):
                        raise ValueError('task_request_invalid')
                    job = queue(path.rsplit('/',1)[1],self.actor(),data['request_id'],data['expected_revision'],data['scope'])
                    self.respond(202, {'job':job})
                    return
                self.respond(404, {'error':'not_found'})
        except (ValueError,TypeError,KeyError):
            self.respond(409, {'error':'request_invalid_or_state_changed','message':'参数有误、任务正在运行或状态已更新，请刷新后核对。'})
        except OSError:
            self.respond(503, {'error':'storage_unavailable'})

def main():
    (ROOT/'jobs').mkdir(parents=True,exist_ok=True)
    seed = json.loads((APP/'seed.json').read_text(encoding='utf-8'))
    cfg = config()
    if not cfg:
        atomic(ROOT/'settings.json', {'revision':1,'settings':validate(seed['settings']),
                                      'source':seed['source'],'updated_at':now(),'actor':'installation'})
    elif set(cfg['settings']) == {'enabled', 'interval_minutes', 'margin_percent', 'cny_per_usd', 'tiers'}:
        cfg.update(revision=cfg['revision'] + 1, settings=validate(seed['settings']), source=seed['source'],
                   updated_at=now(), actor='gallery_token_migration', pause_reason=None)
        atomic(ROOT/'settings.json', cfg)
    else:
        validate(cfg['settings'])
    # A host/API restart cannot silently replay any in-flight writes.
    for job in jobs():
        if job['status'] == 'queued' and not TOKEN_SETTINGS.keys() <= job.get('settings', {}).keys():
            job.update(status='failed', error='legacy_gallery_scope_retired', finished_at=now())
            atomic(ROOT/'jobs'/(job['id']+'.json'), job)
        if job['status']=='running':
            job.update(status='uncertain',error='service_restarted_reconcile_required')
            atomic(ROOT/'jobs'/(job['id']+'.json'),job)
    threading.Thread(target=schedule,daemon=True).start()
    ThreadingHTTPServer(('127.0.0.1',8902),Handler).serve_forever()

if __name__=='__main__':
    main()
