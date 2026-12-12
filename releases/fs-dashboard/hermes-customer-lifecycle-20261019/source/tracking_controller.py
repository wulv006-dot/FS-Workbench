"""Administrator-only FS adapter for a private Admin-session read capability."""
from datetime import date, datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import stat
import threading
import time
from urllib.error import HTTPError
from uuid import uuid4

from customer_tracking import AdminService, Store, ID

KEY_FILE=Path(os.environ.get('FS_CUSTOMER_TRACKING_KEY_FILE','/var/lib/fs-hermes-fc/private/customer-tracking.key'))
SHANGHAI=timezone(timedelta(hours=8))
MAINTENANCE_ROLLBACK = False


def scan_permission_denied(job):
    return bool(job and job['state']=='failed' and job.get('reason')=='es_export_permission_denied')


def safe_client_failure(error):
    """Never persist a URL, key, email, order, or untrusted exception text."""
    if isinstance(error,HTTPError):
        return 'private_client_http_'+str(error.code) if error.code in (400,403,404,503) else 'private_client_http_unavailable'
    if isinstance(error,PermissionError) and str(error) in {
            'tracking_key_integrity','tracking_key_permissions','tracking_key_format'}:
        return 'private_client_key_unavailable'
    if isinstance(error,json.JSONDecodeError):return 'private_client_json_invalid'
    if isinstance(error,ValueError) and str(error)=='private_result_size':return 'private_client_result_size'
    if isinstance(error,TimeoutError):return 'private_client_timeout'
    if isinstance(error,OSError):return 'private_client_transport_unavailable'
    return 'private_client_unavailable'

def private_key(path=KEY_FILE):
    info=Path(path).lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size!=65:raise PermissionError('tracking_key_integrity')
    if os.name=='posix' and (info.st_uid!=os.geteuid() or info.st_mode&0o077):raise PermissionError('tracking_key_permissions')
    value=Path(path).read_text('ascii').strip()
    if not re.fullmatch('[a-f0-9]{64}',value):raise PermissionError('tracking_key_format')
    return value

class PrivateClient:
    def __init__(self,key_file=KEY_FILE):
        self.key_file=key_file;self.reads=None;self.lock=threading.RLock()
    def read(self,body):
        raw=json.dumps(body,ensure_ascii=False,allow_nan=False).encode()
        if len(raw)>4096:raise ValueError('private_query_size')
        key=private_key(self.key_file)
        with self.lock:
            if self.reads is None:
                from tracking_private_session import direct_reads
                self.reads=direct_reads(self.key_file)
        if not self.reads.authorized(key):raise PermissionError('tracking_key_integrity')
        value=self.reads.execute(body)
        if len(json.dumps(value,ensure_ascii=False,allow_nan=False).encode())>4*1024*1024:raise ValueError('private_result_size')
        return value

    @contextmanager
    def permission_scan_recovery(self,body):
        key=private_key(self.key_file)
        with self.lock:
            reads=self.reads
            if reads is None:
                yield lambda:None
                return
            with reads.lock:
                if not reads.authorized(key):raise PermissionError('tracking_key_integrity')
                fingerprint=hashlib.sha256(json.dumps(body,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
                job=reads.jobs.get(fingerprint)
                if job is None:
                    yield lambda:None
                    return
                if not job['future'].done() or not job.get('observed'):raise ValueError('private_scan_recovery_unobserved')
                try:result=job['future'].result()
                except Exception:raise ValueError('private_scan_recovery_not_permission_denied') from None
                if (result.get('reason')!='es_export_permission_denied' or result.get('status') not in ('unavailable','failed')
                        or result.get('stage','not_generated')!='not_generated'):
                    raise ValueError('private_scan_recovery_not_permission_denied')
                yield lambda:reads.jobs.pop(fingerprint)


def recovered_es_receipt(day,expected_sha,root):
    from es_order_structure import checked_query,_receipt_paths,_read_receipt,SERVER_LOCK
    if not isinstance(expected_sha,str) or not re.fullmatch('[a-f0-9]{64}',expected_sha):raise ValueError('scan_recovery_es_sha')
    root=Path(root)
    if any(p.is_symlink() for p in (root,*root.parents)):raise ValueError('es_cache_symlink')
    query=checked_query({'profile':'ALL','start':day,'end':day})
    with SERVER_LOCK:
        index,attempt,legacy=_receipt_paths(query,root)
        record,actual_sha=_read_receipt(index)
        if actual_sha!=expected_sha:raise ValueError('scan_recovery_es_receipt_changed')
        if any(p.exists() or p.is_symlink() for p in (attempt,legacy)):raise ValueError('scan_recovery_es_attempt_unknown')
        value=record.get('value') or {};denial=record.get('permission_denial') or {}
        original=denial.get('result') or {}
        if (record.get('last_attempt') or value.get('status')!='available' or original.get('reason')!='es_export_permission_denied'
                or original.get('stage') not in (None,'not_generated')
                or not re.fullmatch('[a-f0-9]{64}',str(denial.get('receipt_sha256','')))):
            raise ValueError('scan_recovery_es_not_rechecked')
        snapshots=value.get('snapshots')
        if not isinstance(snapshots,list) or len(snapshots)!=1 or checked_query(snapshots[0]['query'])!=query:
            raise ValueError('scan_recovery_es_query')
        projection=snapshots[0]['value'];quality=projection.get('quality') or {}
        if (value.get('kind')!='es_order_structure_bundle' or projection.get('kind')!='es_order_structure'
                or projection.get('status')!='available' or quality.get('file_set_complete') is not True
                or quality.get('parse_failures')!=0 or quality.get('failed_files')!=0
                or type(quality.get('declared_files')) is not int or quality['declared_files']!=quality.get('read_files')
                or not re.fullmatch('[a-f0-9]{64}',str(projection.get('source_version','')))):
            raise ValueError('scan_recovery_es_incomplete')
        return dict(receipt_sha256=actual_sha,query=query,original_denial_sha256=denial['receipt_sha256'],
                    source_version=projection['source_version'],captured_at=projection.get('captured_at'))

PHASE_INTERVALS = dict(reconcile=60, dispatch=300, update=600, notify_coupon_email=600,
                       sync_mamba_audience=900, update_effects=600)


CAMPAIGN_ACTIONS = {
    'phase_campaign_preview': ('preview', {'filters'}),
    'phase_campaign_prepare': ('prepare', {'name', 'slug', 'planned_at', 'filters', 'fingerprint', 'method'}),
    'phase_campaign_review': ('review', {'tag'}),
}
SLOW_READ_ACTIONS = {'phase_recommendations', 'phase_outreach_list', 'phase_outreach_export',
                     'phase_customer_search', 'phase_zone', 'phase_email_simulate', 'phase_reminder_preview',
                     'phase_mid_simulate', 'phase_mid_effects'}
CAMPAIGN_ERRORS = {'campaign_preview_changed', 'campaign_tag_exists', 'campaign_email_ledger_unavailable',
                   'campaign_paid_window', 'campaign_paid_coverage_missing'}


class MaintenanceTasks:
    """Short-lived receipts for background work, independent of the maintenance locks."""

    def __init__(self, name):
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix=name)
        self.lock = threading.Lock()
        self.tasks = {}

    def _prune(self):
        now = time.monotonic()
        self.tasks = {ident: task for ident, task in self.tasks.items() if task['expires'] > now}

    def prune(self):
        with self.lock:
            self._prune()

    @staticmethod
    def key(actor, method, fields):
        return actor, method, json.dumps(fields, sort_keys=True, separators=(',', ':'))

    def submit(self, actor, method, fields, operation):
        key = self.key(actor, method, fields)
        with self.lock:
            self._prune()
            for ident, task in self.tasks.items():
                state = task['answer']['state']
                if task['key'] == key and (state == 'pending' or (method == 'preview' and state == 'ready')):
                    return dict(task_id=ident)
            if len(self.tasks) >= 32:
                discard = next((ident for ident, task in self.tasks.items() if task['answer']['state'] != 'pending'), None)
                if discard is None:
                    return dict(state='failed', error='campaign_task_busy')
                del self.tasks[discard]
            ident = uuid4().hex
            self.tasks[ident] = dict(key=key, expires=float('inf'), answer=dict(state='pending'))
            self.executor.submit(self._run, ident, operation, time.perf_counter())
            return dict(task_id=ident)

    def discard_preview(self, actor, filters):
        key = self.key(actor, 'preview', {'filters': filters})
        with self.lock:
            self.tasks = {ident: task for ident, task in self.tasks.items()
                          if task['key'] != key or task['answer']['state'] == 'pending'}

    def _run(self, ident, operation, queued):
        started = time.perf_counter()
        try:
            answer = dict(state='ready', result=operation())
        except (ValueError, LookupError, TypeError, KeyError) as error:
            reason = str(error)
            answer = dict(state='failed', error=reason if reason in CAMPAIGN_ERRORS else 'invalid_tracking_request')
        except Exception as error:
            logging.getLogger(__name__).warning('Customer maintenance task failed (%s)', type(error).__name__)
            answer = dict(state='failed', error='campaign_task_failed')
        finished = time.perf_counter()
        if finished - queued >= 1:
            logging.getLogger(__name__).warning(
                'Customer maintenance task timing queue_ms=%.0f work_ms=%.0f',
                (started - queued) * 1000, (finished - started) * 1000)
        with self.lock:
            self.tasks[ident].update(answer=answer, expires=time.monotonic() + 60)

    def status(self, actor, ident):
        with self.lock:
            self._prune()
            task = self.tasks.get(ident)
            if task is None or task['key'][0] != actor:
                return dict(state='expired')
            return task['answer']


class TrackingController:
    def __init__(self,root,authorizer,client=None,auto_start=True,conversation=None):
        self.store=Store(root);self.admin=AdminService(self.store,authorizer)
        self.client=client or PrivateClient()
        if conversation is not None:
            from pool_reports import PoolReports
            self.reports=PoolReports(conversation,self.store)
            self.report_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='customer-reports')
            self.report_future=None
        else:self.reports=None
        from vip_maintenance import VipMaintenance
        self.vip = VipMaintenance(self.store)
        self.maintenance = None
        self._rpg_customers = None
        self._reconciliation = None
        self.phase_lock = threading.Lock()
        self.campaign_tasks = MaintenanceTasks('fs-campaign')
        self.read_tasks = MaintenanceTasks('fs-customer-read')
        self.phase_events = {op: threading.Event() for op in PHASE_INTERVALS}
        self.vip_event = threading.Event()
        if auto_start:
            for module in ('maintenance_service', 'maintenance_mid'):
                logger = logging.getLogger(module)
                if not logger.hasHandlers():
                    handler = logging.StreamHandler()
                    handler.setFormatter(logging.Formatter('%(levelname)s %(name)s %(message)s'))
                    logger.addHandler(handler)
                logger.setLevel(logging.INFO)
            operations = list(PHASE_INTERVALS)
            if MAINTENANCE_ROLLBACK:
                recovery = self.reconciliation()
                recovery.ledger.stop_dispatch(recovery.clock())
                operations = ['reconcile']
            elif os.environ.get('FS_CUSTOMER_MAINTENANCE_DISPATCH') != '1':
                operations.remove('dispatch')
            threading.Thread(target=self._vip_loop,name='fs-vip-maintenance',daemon=True).start()
            threading.Thread(target=self._daily_loop,name='fs-customer-daily',daemon=True).start()
            for index, name in enumerate(operations, 1):
                threading.Thread(target=self._phase_loop, args=(name, PHASE_INTERVALS[name], 15 * index),
                                 name='fs-customer-stage-' + name, daemon=True).start()

    def _queue_reports(self):
        # Reports are submitted only by an explicit generate_pool POST.
        return

    def active_reports(self):
        return int(self.reports is not None and self.report_future is not None and not self.report_future.done())

    def tool_read(self,user,tracking_id):
        self.admin._admin(user)
        if not isinstance(tracking_id,str) or not ID.fullmatch(tracking_id):raise ValueError('tracking_id')
        detail=self.store.detail(tracking_id)
        if detail['owner']!=user:raise PermissionError('tracking_owner_required')
        refresh_status=self._poll_history(tracking_id)
        detail=self.store.detail(tracking_id)
        if detail['history_coverage'] is None:
            return {'status':'pending' if refresh_status=='pending' else 'unavailable',
                'tracking_id':tracking_id,'refresh_status':refresh_status,'retryAfter':5 if refresh_status=='pending' else None}
        from tracking_tool import customer_snapshot
        value=customer_snapshot(detail)
        value['refresh_status']=refresh_status
        value['stale']=refresh_status in ('pending','unavailable')
        return value

    def _poll_scan(self,day):
        job=self.store.scan_job(day)
        if job is None or job['state']!='pending':return
        config=self.store.config()
        if config['version']!=job['config_version']:return
        query={'action':'scan','day':day,'config':{key:value for key,value in config.items()
            if key not in ('version','last_request_id','enabled_profiles')}}
        try:result=self.client.read(query)
        except (OSError,ValueError,PermissionError) as error:
            result={'status':'unavailable','reason':safe_client_failure(error)}
        self.store.finish_scan(day,job['config_version'],result)

    def resume_permission_scan(self,user,day,config_version,request_id,*,expected_job_sha256,es_receipt_sha256,
                               es_root=Path('/var/lib/fs-hermes-fc/fs/es-structures')):
        """Operator-only after the original ES receipt was successfully rechecked."""
        self.admin._admin(user)
        _,reused=self.store.permission_scan(day,config_version,request_id,expected_job_sha256,es_receipt_sha256)
        proof=recovered_es_receipt(day,es_receipt_sha256,es_root)
        if not reused:
            config=self.store.config()
            body={'action':'scan','day':day,'config':{k:v for k,v in config.items() if k not in ('version','last_request_id','enabled_profiles')}}
            with self.client.permission_scan_recovery(body) as discard_original_failure:
                self.store.resume_permission_scan(day,config_version,request_id,expected_job_sha256,proof,user)
                discard_original_failure()
        self._poll_scan(day)
        return self.store.scan_job(day)

    def _poll_history(self,tracking_id,max_age_seconds=900):
        detail=self.store.detail(tracking_id)
        if detail['status']!='active':return 'stopped'
        last=detail['history_observed_at']
        if last and (datetime.now(timezone.utc)-datetime.fromisoformat(last)).total_seconds()<max_age_seconds:
            return detail['history_coverage'].get('complete') and 'available' or 'partial'
        query={'action':'history','email':detail['email'],'profile':'FC27','start':None,'end':None}
        try:result=self.client.read(query)
        except (OSError,ValueError,PermissionError):
            self.store.note_history_attempt(tracking_id,'unavailable')
            return 'unavailable'
        state=result.get('status')
        if state in ('available','partial') and isinstance(result.get('orders'),list):
            self.store.observe(tracking_id,result['orders'],coverage=result.get('coverage'))
            self._queue_reports()
        state=state if state in ('available','partial','pending') else 'unavailable'
        self.store.note_history_attempt(tracking_id,state)
        return state

    def _vip_loop(self):
        from vip_maintenance import worker_error

        delay = 15 * (len(PHASE_INTERVALS) + 1)
        while True:
            self.vip_event.wait(delay)
            self.vip_event.clear()
            delay = 3600
            try:
                self.vip.refresh()
            except Exception as error:
                logging.getLogger(__name__).error('VIP refresh failed: %s', worker_error(error))

    def _daily_loop(self):
        while True:
            try:
                if datetime.now(SHANGHAI).hour>=7:
                    time.sleep(60);continue
                day=(datetime.now(SHANGHAI).date()-timedelta(days=1)).isoformat()
                config=self.store.config()
                if config['enabled']:
                    job=self.store.scan_job(day)
                    if job is None:
                        request_id=hashlib.sha256(f'auto:{day}:{config["version"]}'.encode()).hexdigest()[:32]
                        self.store.begin_scan(day,request_id)
                    elif job['state']=='failed' and not scan_permission_denied(job):
                        due=datetime.fromisoformat(job['updated_at'])+timedelta(minutes=15)
                        if datetime.now(timezone.utc)>=due:
                            request_id=hashlib.sha256(f'auto:{day}:{config["version"]}:{int(time.time()//900)}'.encode()).hexdigest()[:32]
                            self.store.begin_scan(day,request_id)
                    self._poll_scan(day)
                for pending_day in self.store.pending_scans():
                    if pending_day!=day:self._poll_scan(pending_day)
                for tracking_id in self.store.due_histories():
                    self._poll_history(tracking_id,max_age_seconds=0)
                self._queue_reports()
            except Exception:pass
            time.sleep(60)

    def get(self,user,params):
        if isinstance(params,dict) and 'stored_only' in params:
            from tracking_readonly import stored_get
            return stored_get(self,user,params)
        self.admin._admin(user)
        if not isinstance(params,dict) or params.get('mode')!=['hermes'] or params.get('structure')!=['customer_tracking'] or any(len(value)!=1 for value in params.values()):
            raise ValueError('tracking_query')
        view=params.get('view',[''])[0]
        allowed={'mode','structure','view'}
        if view.startswith('phase_'):
            if view in ('phase_campaign_task', 'phase_read_task'):
                if MAINTENANCE_ROLLBACK or set(params) != allowed | {'task_id'}:
                    raise ValueError('maintenance_query')
                tasks = self.campaign_tasks if view == 'phase_campaign_task' else self.read_tasks
                return 200, tasks.status(user, params['task_id'][0])
            if view == 'phase_zone':
                if MAINTENANCE_ROLLBACK or set(params) != allowed:
                    raise ValueError('maintenance_query')
                return 202, self._submit_read(user, view, {})
            result = self.phase_get(view, {key: value[0] for key, value in params.items() if key not in allowed})
            return 200, dict(result, viewer=user) if view in ('phase_ready', 'phase_customer') else result
        if view == 'vip_week' and set(params) <= allowed | {'week','scope'}:
            scope = params.get('scope', ['uk_us'])[0]
            if scope not in ('uk_us', 'global_preferred'):
                raise ValueError('vip_scope')
            return 200, self.vip.queue(week=params.get('week', [None])[0], actor=user, scope=scope)
        if view == 'vip_period':
            from vip_query import query
            from vip_followup import read_period
            return 200, query(read_period,
                              {key: val for key, val in params.items() if key not in allowed},
                              datetime.now(SHANGHAI))
        if view=='pool_reports':
            if set(params)!=allowed:raise ValueError('tracking_query')
            return 200,self.reports.listed(user) if self.reports else {'status':'unavailable','items':[]}
        if view=='candidates':
            allowed.add('day')
            if set(params)!=allowed:raise ValueError('tracking_query')
            day=params['day'][0]
            self.admin._admin(user)
            self._poll_scan(day)
            value=self.store.candidates(day)
            value['day']=value.pop('date')
            return 200,value
        if view in ('detail','request'):
            field='id' if view=='detail' else 'request_id'
            allowed.add(field)
            if set(params)!=allowed or not ID.fullmatch(params[field][0]):raise ValueError('tracking_query')
            if view == 'request':
                receipt = self.vip.lookup_receipt(user, params[field][0])
                if receipt is not None:
                    return 200, receipt
            value=self.admin.get(user,view,id=params[field][0])
            if view=='detail':
                value['history_status']=self._poll_history(params[field][0])
                value=self.admin.get(user,view,id=params[field][0])|{'history_status':value['history_status']}
                value['orders']=[dict(row,status=row.pop('current_status',None)) for row in value['orders']]
                for node in value['milestones']:
                    if node['state'] in ('claimed','creating','dispatch_unknown','queued'):
                        node['state']='pending'
            return 200,value
        if set(params)!=allowed:raise ValueError('tracking_query')
        return 200,self.admin.get(user,view)

    def post(self,user,body):
        self.admin._admin(user)
        if not isinstance(body,dict) or body.get('kind')!='hermes_customer_tracking':raise ValueError('tracking_kind')
        action = body.get('action')
        if action in ('rpg_list', 'rpg_detail', 'rpg_followup', 'rpg_audience', 'rpg_email_export'):
            with self.phase_lock:
                if self._rpg_customers is None:
                    from rpg_customers import RPGCustomers
                    self._rpg_customers = RPGCustomers(self.store.root)
            return 200, self._rpg_customers.handle(user, action, {
                key: value for key, value in body.items() if key not in ('kind', 'action')})
        if isinstance(action, str) and action.startswith('phase_'):
            fields = {key: value for key, value in body.items() if key not in ('kind', 'action')}
            if action in SLOW_READ_ACTIONS:
                if MAINTENANCE_ROLLBACK:
                    raise ValueError('maintenance_rollback_only')
                return 202, self._submit_read(user, action, fields)
            status = 202 if action in CAMPAIGN_ACTIONS else 200
            receipt = self.phase_post(user, action, fields)
            if action in ('phase_decide', 'phase_manual_grant', 'phase_review_decide'):
                self.phase_events['dispatch'].set()
            elif action in ('phase_mamba_sync_preview', 'phase_mamba_sync_config', 'phase_campaign_retry'):
                self.phase_events['sync_mamba_audience'].set()
            elif action in ('phase_rule', 'phase_config', 'phase_auto'):
                self.phase_events['update'].set()
            elif action in ('phase_result', 'phase_email_config', 'phase_mid_config', 'phase_reminder_config'):
                self.phase_events['notify_coupon_email'].set()
            return status, receipt
        if action in ('vip_feedback', 'vip_bulk_claim'):
            raise PermissionError('vip_history_read_only')
        if body.get('action')=='scan' and set(body)=={'kind','action','day','request_id'}:
            day=body['day'];request_id=body['request_id']
            if date.fromisoformat(day)>datetime.now(SHANGHAI).date():raise ValueError('future_scan')
            receipt=self.store.begin_scan(day,request_id)
            self._poll_scan(day)
            return 200,dict(receipt,**{'status':self.store.candidates(day)['status']})
        if body.get('action')=='generate_pool' and set(body)=={'kind','action','request_id'}:
            if self.reports is None:raise ValueError('report_service_unavailable')
            return 200,self.reports.generate(user,body['request_id'])
        value=self.admin.post(user,body)
        if body.get('action')=='track':
            value=dict(value,state='tracked',request_id=body['request_id'],
                history_status=self._poll_history(value['tracking_id']))
            self._queue_reports()
        return 200,value

    def _submit_read(self, user, action, fields):
        return self.read_tasks.submit(user, action, fields, lambda: self.phase_post(user, action, fields))

    def phase(self):
        started = time.perf_counter()
        with self.phase_lock:
            locked = time.perf_counter()
            if self.maintenance is None:
                from maintenance_service import Maintenance
                self.maintenance = Maintenance(self.store)
                self.maintenance.ledger.on_result = self._receipt_committed
            phase = self.maintenance
        finished = time.perf_counter()
        if finished - started >= 0.25:
            logging.getLogger(__name__).warning(
                'Customer maintenance timing phase_lock_wait_ms=%.0f setup_ms=%.0f',
                (locked - started) * 1000, (finished - locked) * 1000)
        return phase

    def reconciliation(self):
        with self.phase_lock:
            if self._reconciliation is None:
                from maintenance_reconcile import Reconciliation
                self._reconciliation = Reconciliation(self.store)
                self._reconciliation.ledger.on_result = self._receipt_committed
            return self._reconciliation

    def reconcile_maintenance(self):
        self.reconciliation().run()

    def _receipt_committed(self, state, new_job):
        if new_job:
            self.phase_events['reconcile'].set()
        if state in ('issued', 'pending_register'):
            self.phase_events['notify_coupon_email'].set()

    def _phase_loop(self, operation, interval, startup_delay):
        from vip_maintenance import worker_error

        event = self.phase_events[operation]
        delay = startup_delay
        while True:
            event.wait(delay)
            event.clear()
            delay = interval
            try:
                if operation == 'reconcile':
                    self.reconcile_maintenance()
                elif operation == 'update_effects':
                    self.phase().run_due_effects()
                else:
                    if operation == 'update':
                        self.campaign_tasks.prune()
                        self.read_tasks.prune()
                    getattr(self.phase(), operation)()
            except Exception as error:
                logging.getLogger(__name__).error('Customer stage %s failed: %s', operation, worker_error(error))
            if operation == 'update_effects':
                now = datetime.now(SHANGHAI)
                target = now.replace(hour=5, minute=10, second=0, microsecond=0)
                if now < target:
                    delay = (target - now).total_seconds()

    def phase_get(self, view, fields):
        if view == 'phase_job_receipt' and set(fields) == {'id'}:
            return self.reconciliation().job_receipt(fields['id'])
        if MAINTENANCE_ROLLBACK and view != 'phase_manual':
            raise ValueError('maintenance_rollback_only')
        if view in ('phase_groups', 'phase_review', 'phase_ready', 'phase_delivery', 'phase_manual'):
            group_fields = {'tier', 'stage', 'customer_type'}
            source = fields.pop('source', None) if view == 'phase_delivery' else None
            if source not in (None, 'rule', 'manual'):
                raise ValueError('maintenance_delivery_source')
            filters = set(fields) - {'offset'}
            if filters and (view != 'phase_groups' or filters != group_fields):
                raise ValueError('maintenance_query')
            offset = fields.get('offset', '0')
            if not offset.isascii() or not offset.isdecimal() or len(offset) > 8:
                raise ValueError('maintenance_offset')
            if view == 'phase_manual':
                return self.reconciliation().manual_view(int(offset))
            phase = self.phase()
            if view == 'phase_groups':
                return phase.group_view(int(offset), **{key: fields[key] for key in filters})
            return phase.queue_view(view[6:], int(offset), source=source)
        phase = self.phase()
        if view == 'phase_customer' and set(fields) <= {'id', 'sources'} and 'id' in fields:
            scopes = fields.get('sources', '').split(',') if fields.get('sources') else []
            return phase.customer_view(fields['id'], self._phase_sources(phase, scopes))
        if view == 'phase_effect' and set(fields) <= {'days'} and fields.get('days', '30') in ('7', '30', '60'):
            return phase.effect_view(int(fields.get('days', '30')))
        if view in ('phase_contact_effect', 'phase_email_funnel'):
            from maintenance_contact_effects import CHANNELS

            days = fields.pop('days', '14')
            period = fields.pop('period', 'mature') if view == 'phase_email_funnel' else 'mature'
            filters = {'tier', 'start_week', 'end_week'}
            tiers = ('high', 'ultra', 'unverified')
            if view == 'phase_contact_effect':
                filters.add('channel')
            else:
                tiers += ('mid',)
            if (set(fields) - filters or days not in ('7', '14', '30') or period not in ('mature', 'week')
                    or (period == 'week' and fields)
                    or fields.get('tier', 'high') not in tiers
                    or fields.get('channel', 'other') not in CHANNELS):
                raise ValueError('maintenance_contact_effect_query')
            for bound in ('start_week', 'end_week'):
                if bound in fields:
                    week = date.fromisoformat(fields[bound])
                    if week.isoformat() != fields[bound] or week.weekday() != 0:
                        raise ValueError('maintenance_contact_effect_week')
            if fields.get('start_week', '') > fields.get('end_week', '9999-12-31'):
                raise ValueError('maintenance_contact_effect_week')
            if view == 'phase_email_funnel':
                return phase.email_funnel_view(int(days), fields, current_week=period == 'week')
            return phase.contact_effect_view(int(days), fields)
        if fields:
            raise ValueError('maintenance_query')
        if view == 'phase_rules':
            return dict(items=phase.ledger.rules(), dispatch_enabled=os.environ.get('FS_CUSTOMER_MAINTENANCE_DISPATCH') == '1')
        if view == 'phase_config':
            return phase.config_view()
        if view == 'phase_email_config':
            alert_status = phase.coupon_mail.alerts.status()
            return dict(phase.coupon_mail.config(), alerts_configured=alert_status != 'unconfigured',
                        alerts_status=alert_status, reminders=phase.reminder_mail.config(), mid=phase.mid.config())
        if view == 'phase_email_records':
            return dict(phase.coupon_mail.receipts(), reminders=phase.reminder_mail.receipts())
        if view == 'phase_mamba_sync':
            return phase.mamba_sync.state()
        if view == 'phase_campaigns':
            return dict(items=phase.campaigns.list())
        raise ValueError('maintenance_query')

    def _phase_sources(self, phase, scopes):
        if (not isinstance(scopes, list) or len(scopes) > 2 or
                any(scope not in ('uk_us', 'global_preferred') for scope in scopes)):
            raise ValueError('maintenance_sources')
        return phase.weekly_sources(self.vip, scopes) if scopes else None

    def phase_post(self, user, action, data):
        self.admin._admin(user)
        if action == 'phase_result':
            return self.reconciliation().manual_result(user, data)
        if MAINTENANCE_ROLLBACK:
            raise ValueError('maintenance_rollback_only')
        if action in CAMPAIGN_ACTIONS:
            method, expected = CAMPAIGN_ACTIONS[action]
            if set(data) != expected:
                raise ValueError('maintenance_query')

            def work():
                self.admin._admin(user)
                campaigns = self.phase().campaigns
                if method == 'prepare':
                    try:
                        receipt = campaigns.prepare(user, data)
                        self.phase_events['sync_mamba_audience'].set()
                        return receipt
                    except ValueError as error:
                        if str(error) == 'campaign_preview_changed':
                            self.campaign_tasks.discard_preview(user, data['filters'])
                        raise
                if method == 'preview':
                    return campaigns.preview(data['filters'])
                return campaigns.review(data['tag'])

            return self.campaign_tasks.submit(user, method, data, work)
        from maintenance_service import keys, strict_id
        phase = self.phase()
        if action == 'phase_zone':
            keys(data, '')
            return phase.zone_summary()
        if action == 'phase_mamba_sync_preview':
            keys(data, '')
            return phase.mamba_sync.preview()
        if action == 'phase_mamba_sync_config':
            keys(data, 'enabled expected_revision')
            return phase.mamba_sync.configure(user, data['enabled'], data['expected_revision'])
        if action == 'phase_mamba_sync_export':
            keys(data, 'week mode')
            return dict(items=phase.mamba_sync.manual_export(data['week'], data['mode']))
        if action == 'phase_stop_contact':
            from maintenance_email import channel
            from maintenance_review import email_key, valid_email
            keys(data, 'customer_id expected_email sources')
            customer = phase.customer_view(data['customer_id'], self._phase_sources(phase, data['sources']))['customer']
            address = email_key(customer['email'])
            if customer.get('email_conflict') or not valid_email(address) or address != email_key(data['expected_email']):
                raise ValueError('maintenance_contact_identity')
            with channel().connect() as db:
                db.execute('INSERT OR IGNORE INTO external_suppressions VALUES(?,?,?,?)',
                           (address, 'list_unsubscribe', 'manual_contact', phase.clock().timestamp()))
            return dict(stopped=True)
        if action == 'phase_mamba_blacklist_import':
            from maintenance_campaigns import import_blacklist
            keys(data, 'csv')
            return import_blacklist(data['csv'])
        if action == 'phase_campaign_export':
            keys(data, 'tag format' if 'format' in data else 'tag')
            return phase.campaigns.export(**data)
        if action == 'phase_campaign_retry':
            keys(data, 'tag')
            return phase.campaigns.retry_import(data['tag'])
        if action == 'phase_campaign_void':
            keys(data, 'tag')
            return phase.campaigns.void(user, data['tag'])
        if action == 'phase_campaign_sent':
            keys(data, 'tag actual_at mamba_id sent_count coupon_id coupon_batch receipts')
            return phase.campaigns.record_sent(user, **data)
        if action == 'phase_campaign_receipts':
            keys(data, 'tag receipts link_clicks' if 'link_clicks' in data else 'tag receipts')
            return phase.campaigns.record_receipts(**data)
        if action == 'phase_email_config':
            reason = data.pop('reason', None)
            keys(data, 'expected_revision enabled daily_limit')
            return phase.coupon_mail.save(user, data['expected_revision'], data['enabled'], data['daily_limit'], reason)
        if action == 'phase_mid_config':
            keys(data, 'expected_revision enabled reason')
            return phase.mid.save(user, data['expected_revision'], data['enabled'], data['reason'])
        if action == 'phase_mid_simulate':
            keys(data, 'daily_limit' if 'daily_limit' in data else '')
            return phase.mid.simulate(**data)
        if action == 'phase_mid_effects':
            keys(data, 'as_of period')
            return phase.mid.effects(data['as_of'], data['period'])
        if action == 'phase_reminder_config':
            keys(data, 'kind_name expected_revision enabled')
            return phase.reminder_mail.save(user, data['kind_name'], data['expected_revision'], data['enabled'])
        if action == 'phase_reminder_preview':
            keys(data, 'kind_name')
            return phase.reminder_mail.simulate(data['kind_name'])
        if action == 'phase_email_simulate':
            keys(data, '')
            return phase.coupon_mail.simulate()
        if action == 'phase_email_template_preview':
            from maintenance_email import sample_coupon, selected_message
            keys(data, 'tier stage state')
            coupon = sample_coupon(data['tier'], data['stage'])
            return selected_message(data['tier'], data['stage'], data['state'], coupon, now=phase.clock())
        if action == 'phase_dispatched':
            keys(data, 'day')
            return phase.dispatched_view(data['day'])
        if action == 'phase_customer_search':
            keys(data, 'query sources')
            return phase.search(data['query'], self._phase_sources(phase, data['sources']))
        if action == 'phase_outreach_template_preview':
            return phase.outreach_template_preview(data)
        if action in ('phase_recommendations', 'phase_outreach_export', 'phase_outreach_list'):
            export = action != 'phase_recommendations'
            scopes = self._phase_sources(phase, data.pop('sources', [])) if export else None
            choices_by_filter = dict(channel=('whatsapp', 'email'), tier=('high', 'ultra', 'mid', 'unverified'),
                                     stage=('silent', 'lost', 'long_lost'),
                                     coupon_status=('none', 'confirmed', 'pending_register', 'unknown'),
                                     email_auto_filter=('unopened_48h', 'clicked', 'priority', 'whatsapp_72h'))
            filters = {key: data.pop(key) for key in choices_by_filter if export and key in data}
            if any(value not in choices_by_filter[key] for key, value in filters.items()):
                raise ValueError('maintenance_outreach_filter')
            if set(data) - {'limit'}:
                raise ValueError('maintenance_request_fields')
            limit = data.get('limit', 10 if export else 5)
            choices = (10, 20) if export else (5, 10)
            if limit != 'all' and (type(limit) is not int or limit not in choices):
                raise ValueError('maintenance_recommendation_limit')
            result = phase.recommendations(None if limit == 'all' else limit, export=export,
                                           source_rows=scopes, filters=filters)
            return result if export else dict(result, viewer=user, whatsapp_today=phase.whatsapp_today())
        if action == 'phase_rule':
            return phase.save_rule(user, data)
        if action == 'phase_manual_grant':
            return phase.manual_grant(user, data)
        if action == 'phase_manual_grant_receipt':
            keys(data, 'request_id')
            return phase.manual_grant_receipt(user, data['request_id'])
        if action == 'phase_auto':
            keys(data, 'id enabled')
            if type(data['enabled']) is not bool:
                raise ValueError('maintenance_auto_flag')
            return dict(revision=phase.ledger.set_auto(strict_id(data['id']), data['enabled'], user, phase.clock))
        if action == 'phase_config':
            return phase.save_config(data)
        if action == 'phase_decide':
            keys(data, 'ids decision request_id viewer')
            if data['viewer'] != user:
                raise PermissionError('maintenance_decision_actor')
            return phase.decide_entries(user, {key: data[key] for key in ('ids', 'decision', 'request_id')})
        if action == 'phase_decision_receipt':
            keys(data, 'request_id viewer')
            if data['viewer'] != user:
                raise PermissionError('maintenance_decision_actor')
            return phase.decision_receipt(user, data['request_id'])
        if action == 'phase_review_decide':
            return phase.decide_review(user, data)
        if action == 'phase_case':
            return phase.resolve_case(user, data, self._phase_sources(phase, data.pop('sources', [])))
        if action in ('phase_owner', 'phase_tier'):
            return phase.modify(user, action[6:], data, self._phase_sources(phase, data.pop('sources', [])))
        if action == 'phase_feedback':
            case_id = data.get('case_id')
            customer = data.pop('customer_id', None)
            view = phase.customer_view(customer, self._phase_sources(phase, data.pop('sources', [])))
            if not view['case'] or view['case']['case_id'] != case_id:
                raise ValueError('maintenance_case_mismatch')
            return self.vip.feedback(user, data, maintenance_customer=customer, maintenance_snapshot=view['customer'])
        raise ValueError('maintenance_action')
