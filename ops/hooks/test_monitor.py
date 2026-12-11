"""Isolated synthetic checks: no production services or real notifications."""
import ast, json, os, tempfile, unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from collector import atomic, collect_bounded, persist
from delivery import deliver, load_config, send
from hooks_notifier import deliver_bot, format_message
from report import report, reader_health, unverified

def value(status='healthy'):
    return {'captured_at':datetime.now(timezone.utc).isoformat(), 'status':status,
            'issues':[] if status=='healthy' else [{'level':'critical','code':'synthetic_fault'}]}
def save(root,status):persist(root,collect_bounded(lambda:value(status),lambda _:None))
def config():
    return {'approved':True,'activated_at':'2020-01-01T00:00:00+00:00',
            'heartbeat_url':'https://hc-ping.com/00000000-0000-0000-0000-000000000001',
            'business_url':'https://hc-ping.com/00000000-0000-0000-0000-000000000002'}

class CriticalAlertTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.marker = self.root / 'bot'
        self.marker.touch()
        self.calls = []
        self.at = datetime.now(timezone.utc) - timedelta(minutes=30)
        self.activated_at = config()['activated_at']

    def scan(self, *critical, warnings=()):
        issues = [{'level':'critical','code':code} for code in critical]
        issues += [{'level':'warning','code':code} for code in warnings]
        status = 'critical' if critical else 'warning' if warnings else 'healthy'
        return self.save_report({'status':status, 'issues':issues})

    def save_report(self, report):
        self.at += timedelta(minutes=1)
        persist(self.root, report | {'finished_at':self.at.isoformat()}, bot_alerts=True)
        return self.deliver()

    def deliver(self):
        return deliver_bot(self.root, self.marker, lambda _, event:self.calls.append(event),
                           lambda _:{'activated_at':self.activated_at})

    def test_warning_changes_do_not_send_or_repeat_critical_alert(self):
        self.scan(warnings=('gallery_automation_disabled',))
        self.assertEqual(self.calls, [])
        self.scan('gallery_task_unconfirmed', warnings=('gallery_automation_disabled',))
        self.scan('gallery_task_unconfirmed', warnings=('coin_v3_public_observation_pending',))
        self.scan('gallery_task_unconfirmed')
        self.assertEqual([[item['code'] for item in event['issues']] for event in self.calls],
                         [['gallery_task_unconfirmed']])

    def test_grouped_new_codes_and_recovery_after_two_absences(self):
        gallery = 'gallery_task_unconfirmed'
        worker = 'worker_unhealthy_or_unknown'
        self.scan(gallery, worker, gallery)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual([item['code'] for item in self.calls[0]['issues']], [gallery, worker])
        self.scan(gallery)
        self.scan(gallery, worker)
        self.scan(gallery)
        self.assertEqual(len(self.calls), 1)
        self.scan(gallery, warnings=('gallery_automation_disabled',))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[1]['kind'], 'recovery')
        self.assertIn('已恢复：' + worker, format_message(self.calls[1]))
        self.assertNotIn(gallery, format_message(self.calls[1]))
        self.scan(gallery, worker)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual([item['code'] for item in self.calls[2]['issues']], [worker])

    def test_failed_or_inconclusive_round_does_not_confirm_recovery(self):
        from probe_worker import main as probe

        code = 'gallery_task_unconfirmed'
        self.scan(code)
        self.scan()
        with patch('probe_worker.fc_report', side_effect=TimeoutError), \
                patch('probe_worker.rpg_probe', return_value={'issues':[]}):
            failed = probe()
        self.save_report(failed)
        self.save_report(failed)
        self.scan(warnings=(code,))
        self.scan()
        self.assertFalse(any(code in event['recovered_codes'] for event in self.calls))
        self.scan()
        self.assertEqual(self.calls[-1]['recovered_codes'], [code])

    def test_same_round_combines_new_and_recovered_codes(self):
        gallery = 'gallery_task_unconfirmed'
        worker = 'worker_unhealthy_or_unknown'
        self.scan(gallery)
        self.scan()
        self.scan(worker)
        self.assertEqual(len(self.calls), 2)
        self.assertEqual([item['code'] for item in self.calls[1]['issues']], [worker])
        self.assertEqual(self.calls[1]['recovered_codes'], [gallery])
        self.assertIn('已恢复：' + gallery, format_message(self.calls[1]))

    def test_rpg_state_outage_does_not_confirm_task_recovery(self):
        from probe_worker import main as probe

        rpg_task = 'rpg_task_failed:poe2:collect:123456abcdef'
        gallery = 'gallery_task_unconfirmed'
        self.scan(rpg_task, gallery)
        with patch('probe_worker.fc_report', side_effect=lambda:{'status':'healthy','issues':[]}), \
                patch('probe_worker.state', return_value='active'), \
                patch('probe_worker.urllib.request.build_opener', side_effect=TimeoutError):
            for _ in range(2):
                self.save_report(probe())
        self.assertEqual(self.calls[-1]['recovered_codes'], [gallery])
        self.scan()
        self.scan()
        self.assertIn(rpg_task, self.calls[-1]['recovered_codes'])

    def test_first_live_scan_seeds_existing_installation_and_ignores_old_outbox(self):
        legacy = 'worker_unhealthy_or_unknown'
        gallery = 'gallery_task_unconfirmed'
        persist(self.root, {'status':'critical','issues':[{'level':'critical','code':legacy}],
                            'finished_at':self.at.isoformat()})
        old = next((self.root/'outbox').glob('*.json'))
        original = old.read_bytes()
        self.scan(gallery)
        self.scan(gallery)
        self.assertEqual(self.calls, [])
        self.assertEqual(old.read_bytes(), original)
        self.scan(gallery, legacy)
        self.assertEqual([item['code'] for item in self.calls[0]['issues']], [legacy])

    def test_pre_activation_event_retained(self):
        self.activated_at = datetime.now(timezone.utc).isoformat()
        self.scan('gallery_task_unconfirmed')
        self.assertEqual(self.calls, [])
        event = next((self.root/'outbox'/'critical').glob('*.json'))
        self.assertEqual(json.loads(event.read_text())['delivery_state'], 'retained_pre_activation')

    def test_interrupted_outbox_write_resumes_original_event_once(self):
        def interrupted(path, data):
            if path.parent.name == 'critical':
                raise OSError('synthetic_disk_failure')
            atomic(path, data)

        code = 'gallery_task_unconfirmed'
        with patch('collector.atomic', interrupted):
            with self.assertRaises(OSError):
                self.scan(code)
        self.scan(code, warnings=('gallery_automation_disabled',))
        self.scan(code)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual([item['code'] for item in self.calls[0]['issues']], [code])

class MonitorTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        isolated=patch('delivery.BOT_CONFIG',Path(directory.name)/'no-production-bot.json')
        isolated.start();self.addCleanup(isolated.stop)

    def test_bounded_confirmation_and_transient(self):
        sleeps=[]; result=collect_bounded(lambda:value('critical'),sleeps.append)
        self.assertEqual((len(result['observations']),sleeps),(3,[10,10]))
        values=iter([value('critical'),value()]); result=collect_bounded(lambda:next(values),lambda _:None)
        self.assertEqual(result['status'],'healthy'); self.assertEqual(result['observations'][0]['status'],'critical')

    def test_failure_overrides_old_healthy(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); save(root,'healthy')
            persist(root,collect_bounded(lambda:unverified('TimeoutExpired'),lambda _:None))
            self.assertEqual(json.loads((root/'latest.json').read_text())['status'],'unverified')

    def test_dedupe_recovery_recurrence(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name)
            for status in ['critical','critical','healthy','healthy','critical']:save(root,status)
            events=[json.loads(p.read_text()) for p in (root/'outbox').glob('*.json')]
            self.assertEqual(len(events),3); self.assertEqual(sum(e['kind']=='recovery' for e in events),1)
            self.assertTrue(all(e['delivery_state']=='pending' for e in events))

    def test_crash_before_latest_does_not_duplicate(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); save(root,'healthy'); original=atomic
            def crash(path,data):
                if path.name=='latest.json':raise OSError('synthetic_disk_failure')
                original(path,data)
            with patch('collector.atomic',crash):
                with self.assertRaises(OSError):save(root,'critical')
            save(root,'critical'); self.assertEqual(len(list((root/'outbox').glob('*.json'))),1)

    def test_heartbeat_stale_future_missing_invalid(self):
        now=datetime.now(timezone.utc)
        for age in [901,-61]:
            self.assertEqual(reader_health({'status':'healthy','finished_at':(now-timedelta(seconds=age)).isoformat()},now),
                             'monitor_stale_or_clock_invalid')
        self.assertEqual(reader_health({},now),'monitor_unavailable')
        self.assertEqual(reader_health({'status':'bogus','finished_at':now.isoformat()},now),'monitor_unavailable')

    def test_service_failure(self):
        self.assertEqual(report(value(),{'issues':[]},{'api':'inactive'},{})['status'],'critical')

    def test_player_request_acceptance_without_samples(self):
        evidence={'coin':{'result':'confirmed','player_expected':True,'player_job_id':'p'},
                  'all':{'status':'confirmed','execution_id':'c','steps':[
                      {'platform':p,'status':'confirmed'} for p in ['PS','XBOX','PC']]},
                  'player':{'status':'confirmed','coin_execution_id':'c','category_response':'accepted',
                            'price_verification':'disabled'}}
        self.assertEqual(report(value(),{'issues':[]},{},evidence)['status'],'healthy')
        evidence['player']['category_response']='unknown'
        self.assertEqual(report(value(),{'issues':[]},{},evidence)['status'],'critical')
        evidence['player']['request_price_check_waived']=True
        self.assertEqual(report(value(),{'issues':[]},{},evidence)['status'],'healthy')

    def test_missing_all_and_player_still_fail_nochange_passes(self):
        result=report(value(),{'issues':[]},{},{'coin':{'result':'confirmed','player_expected':True}})
        self.assertEqual({i['code'] for i in result['issues']},
                         {'latest_coin_all_proof_unverified','player_dispatch_unverified'})
        self.assertEqual(report(value(),{'issues':[]},{},
                                {'coin':{'result':'no_price_change','player_expected':False}})['status'],'healthy')

    def test_no_player_price_readback_and_python39_syntax(self):
        for name in ['probe_worker.py','read_only_status.py','report.py']:
            text=(Path(__file__).parent/name).read_text(encoding='utf-8')
            self.assertNotIn('sample_readback',text); self.assertNotIn('sample_verified_count',text)
            ast.parse(text,feature_version=(3,9))

    def test_no_config_zero_outbound(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); save(root,'healthy'); calls=[]
            self.assertEqual(deliver(root,root/'absent',calls.append)['state'],'not_configured')
            self.assertEqual(calls,[])

    def test_ordered_delivery_dedupe_and_recovery(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); marker=root/'marker'; marker.touch(); calls=[]
            save(root,'critical'); save(root,'critical'); save(root,'healthy')
            result=deliver(root,marker,calls.append,lambda _:config())
            self.assertEqual(len(result['accepted_event_ids']),2)
            self.assertEqual(calls,[config()['heartbeat_url'],config()['business_url']+'/fail',
                                    config()['business_url'],config()['business_url']])
            again=deliver(root,marker,calls.append,lambda _:config())
            self.assertEqual(again['accepted_event_ids'],[]); self.assertFalse(again['delivered'])

    def test_delivery_failure_pending_retry_recovers(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); marker=root/'marker'; marker.touch(); save(root,'critical')
            def fail(url):
                if url.endswith('/fail'):raise TimeoutError('secret_endpoint_must_not_be_logged')
            result=deliver(root,marker,fail,lambda _:config()); self.assertEqual(result['state'],'unconfirmed')
            self.assertNotIn('secret_endpoint',json.dumps(result))
            event=json.loads(next((root/'outbox').glob('*.json')).read_text())
            self.assertEqual((event['delivery_state'],event['attempt_count']),('pending',1))
            self.assertEqual(deliver(root,marker,lambda _:None,lambda _:config())['state'],'accepted')

    def test_old_history_retained_not_replayed(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); marker=root/'marker'; marker.touch(); save(root,'critical'); save(root,'healthy')
            cfg=config(); cfg['activated_at']=datetime.now(timezone.utc).isoformat(); calls=[]
            result=deliver(root,marker,calls.append,lambda _:cfg)
            self.assertEqual(len(calls),2); self.assertEqual(result['accepted_event_ids'],[])
            self.assertTrue(all(json.loads(p.read_text())['delivery_state']=='retained_pre_activation'
                                for p in (root/'outbox').glob('*.json')))

    def test_stale_snapshot_cannot_ping_healthy(self):
        with tempfile.TemporaryDirectory() as name:
            root=Path(name); marker=root/'marker'; marker.touch(); save(root,'healthy'); calls=[]
            saved=json.loads((root/'latest.json').read_text()); saved['finished_at']='2020-01-01T00:00:00+00:00'
            atomic(root/'latest.json',saved)
            self.assertEqual((deliver(root,marker,calls.append,lambda _:config())['state'],calls),('unconfirmed',[]))

    @unittest.skipUnless(os.name=='posix','Linux owner/mode check, verified on target Linux')
    def test_private_config_approval_endpoint_validation(self):
        with tempfile.TemporaryDirectory() as name:
            path=Path(name)/'private'; atomic(path,config()); path.chmod(0o600)
            self.assertEqual(load_config(path),config())
            for delta in [{'approved':False},{'business_url':config()['heartbeat_url']},
                          {'heartbeat_url':'https://example.com/token'}, {'activated_at':'2020-01-01T00:00:00'}]:
                atomic(path,config()|delta); path.chmod(0o600)
                with self.assertRaises(ValueError):load_config(path)

    def test_http200_without_exact_ok_rejected_empty_body(self):
        class Response:
            status=200
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,_):return b'OK (not found)'
        class Opener:
            def open(inner,req,timeout):
                self.assertEqual(req.data,b''); self.assertEqual(timeout,8); return Response()
        with patch('delivery.build_opener',return_value=Opener()):
            with self.assertRaises(ValueError):send(config()['heartbeat_url'])

if __name__=='__main__':unittest.main()
