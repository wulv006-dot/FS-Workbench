import json
import io
import os
import sqlite3
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from string import ascii_lowercase
from threading import Barrier
from urllib.parse import parse_qs
from unittest.mock import patch
from types import ModuleType, SimpleNamespace
import email_channels as m

class ChannelsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = os.path.join(temp.name, '_email_private')
        module_path = patch.object(m, '__file__', os.path.join(temp.name, 'email_channels.py'))
        module_path.start()
        self.addCleanup(module_path.stop)
        self.calls=[]
        self.result=(200,{"result":True,"statusCode":200,"info":{"emailIdList":["message1"]}})
        def send(*args):
            self.calls.append(args)
            if isinstance(self.result,Exception): raise self.result
            return self.result
        self.service=m.Channels(self.directory,send)
        for p in m.PROVIDERS:
            self.service.save(dict(provider=p,region="us",api_user="test",secret="PRIVATE_TEST_KEY",from_email="sender@example.com",from_name="FS",reply_to="reply@example.com",test_email="test@example.com"))
    def request(self,p="aurora",mode="send",id="unique_request_0001"):
        return dict(provider=p,mode=mode,request_id=id,confirm=True)
    def test_secret_never_returned_and_blank_keeps(self):
        self.assertNotIn("PRIVATE_TEST_KEY",json.dumps(self.service.public()))
        self.service.save(dict(provider="aurora",secret="",region="sg"))
        self.assertEqual(self.service.read()["aurora"]["secret"],"PRIVATE_TEST_KEY")
    def test_aurora_payload_and_durable_idempotence(self):
        result=self.service.test(self.request(),"admin")
        self.assertEqual(result["state"],"accepted")
        url,data,headers=self.calls[0]
        self.assertEqual(url,"https://api-us.aurorasendcloud.com/api/mail/send")
        self.assertEqual(parse_qs(data.decode())["to"],["test@example.com"])
        again=m.Channels(self.directory,lambda *a:self.fail("duplicate send"))
        self.assertTrue(again.test(self.request(),"admin")["replayed"])
    def test_timeout_blocks_new_id(self):
        self.result=TimeoutError("PRIVATE_TEST_KEY")
        self.assertEqual(self.service.test(self.request(),"admin")["state"],"unknown")
        with self.assertRaises(m.Invalid):self.service.test(self.request(id="unique_request_0002"),"admin")
        self.assertEqual(len(self.calls),1)
        self.assertNotIn("PRIVATE_TEST_KEY",json.dumps(self.service.records()))
    def test_mamba_documented_camel_case_batch(self):
        self.result=(200,{"status":"all_success","batchId":"batch1","total_accepted_recipients":1})
        self.assertEqual(self.service.test(self.request("mamba"),"admin")["state"],"accepted")
        payload=json.loads(self.calls[0][1])
        self.assertEqual(payload["total"],1)
        self.assertEqual(payload["emails"],"test@example.com")
        self.assertNotIn("biz_param",payload)
    def test_mamba_partial_not_success(self):
        self.result=(200,{"status":"part_success","batch_id":"b","total_accepted_recipients":1})
        self.assertEqual(self.service.test(self.request("mamba"),"admin")["state"],"unknown")
    def test_callback_missing_error_is_visible_without_secret(self):
        self.result=(200,{'status':'fail','batchId':'batch1','message':'CallBackUrl is null, please concat system manager','total_accepted_recipients':None})
        self.assertEqual(self.service.test(self.request('mamba'),'admin')['state'],'rejected')
        self.assertIn('CallBackUrl',self.service.records()['records'][0]['message'])
    def test_error_redaction(self):
        self.result=(400,{'message':'error PRIVATE_TEST_KEY'})
        self.service.test(self.request('mamba'),'admin')
        self.assertNotIn('PRIVATE_TEST_KEY',json.dumps(self.service.records()))
    def test_callback_auth_dedup_and_matching(self):
        self.result=(200,{'status':'all_success','batchId':'batch1','total_accepted_recipients':1})
        self.service.test(self.request('mamba'),'admin')
        token='a'*64
        with open(os.path.join(self.directory,'mamba_callback_token'),'w') as stream: stream.write(token)
        body={'results':[{'batch_id':'batch1','email':'test@example.com','deliver_status':'delivery','timestamp':'1793690000'}]}
        with self.assertRaises(PermissionError): self.service.callback('b'*64,body)
        self.service.callback(token,body);self.service.callback(token,body)
        with self.service.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],1)
        self.assertEqual(self.service.records()['records'][0]['delivery_event'],'delivery')
        body['results'][0]['email']='wrong@example.invalid'
        with self.assertRaises(LookupError):self.service.callback(token,body)

    def http_callback(self, body, *, token='a' * 64, method='POST', headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        replies = []
        handler = SimpleNamespace(path='/api/email/callback/mamba/' + token, command=method,
            headers={'Content-Type': 'application/json', 'Content-Length': str(len(data)), **(headers or {})},
            rfile=io.BytesIO(data), wfile=io.BytesIO(), send_response=replies.append,
            send_header=lambda *args: None, end_headers=lambda: None)
        self.assertTrue(m.handle(handler))
        return replies[0], json.loads(handler.wfile.getvalue())

    def test_http_rejections_count_once_by_reason_and_keep_legacy_daily_totals(self):
        with open(os.path.join(self.directory, 'mamba_callback_token'), 'w') as stream:
            stream.write('a' * 64)
        self.result = (200, dict(status='all_success', batchId='known', total_accepted_recipients=1))
        self.service.test(self.request('mamba'), 'admin')
        row = dict(batch_id='known', email='test@example.com', deliver_status='open', timestamp=1)
        cases = [
            ('405_method', {}, dict(method='GET')),
            ('403_token', {}, dict(token='b' * 64)),
            ('400_length', {}, dict(headers={'Content-Length': 'invalid'})),
            ('400_content_type', {}, dict(headers={'Content-Type': 'text/plain'})),
            ('400_json', b'bad-json', {}),
            ('400_results', {'results': []}, {}),
            ('400_event', {'results': [None]}, {}),
            ('400_batch', {'results': [dict(row, batch_id=None)]}, {}),
            ('400_mailbox', {'results': [dict(row, email='bad')]}, {}),
            ('400_status', {'results': [dict(row, deliver_status=None)]}, {}),
            ('400_timestamp', {'results': [dict(row, timestamp='bad')]}, {}),
            ('503_recipient_mismatch', {'results': [dict(row, email='other@example.invalid')]}, {}),
        ]
        for code, body, options in cases:
            with self.subTest(code=code):
                self.assertEqual((int(code[:3]), {'success': False}), self.http_callback(body, **options))
        today = self.service.records()['callback_daily'][0]
        self.assertEqual(len(cases), today['counts']['rejected'])
        self.assertEqual({code: 1 for code, _, _ in cases},
                         {code: n for code, n in today['details'].items() if code[0].isdigit()})
        self.assertEqual(1, today['details']['unclassified_results'])
        self.assertEqual({'status_null': 1},
                         {k: n for k, n in today['details'].items() if k.startswith('status_')})
        self.assertEqual({}, self.ignored_status_values())

    def known_callback_row(self):
        with open(os.path.join(self.directory, 'mamba_callback_token'), 'w') as stream:
            stream.write('a' * 64)
        self.result = (200, dict(status='all_success', batchId='known', total_accepted_recipients=1))
        self.service.test(self.request('mamba'), 'admin')
        return dict(batch_id='known', email='test@example.com', timestamp=1)

    def test_http_first_status_failure_counts_one_class_per_request(self):
        row = self.known_callback_row()
        for fields in ({}, {'deliver_status': None}, {'deliver_status': ''},
                       {'deliver_status': []}, {'deliver_status': 'future'}):
            body = {'results': [dict(row, **fields), dict(row, deliver_status=None)]}
            self.assertEqual((400, {'success': False}), self.http_callback(body))
        today = self.service.records()['callback_daily'][0]
        self.assertEqual(5, today['counts']['rejected'])
        self.assertEqual({'400_status': 5, 'no_suppression_event': 5, 'status_missing': 1,
                          'status_null': 2, 'status_empty': 1, 'status_non_string': 1}, today['details'])
        self.assertEqual({}, self.ignored_status_values())

    def post_status(self, row, value):
        return self.http_callback({'results': [dict(row, deliver_status=value)]})

    def test_unknown_status_is_acknowledged_without_any_business_receipt(self):
        row = self.known_callback_row()
        self.assertEqual((200, {'success': True}), self.post_status(row, 'initial_open'))
        self.assertEqual((200, {'success': True}), self.post_status(dict(row, batch_id='external'), 'future'))
        day = self.service.records()['callback_daily'][0]
        self.assertEqual(dict(accepted=0, ignored=2, rejected=0, blocked=0), day['counts'])
        self.assertEqual({'no_suppression_event': 2, 'status_ignored': 2}, day['details'])
        self.assertEqual({'initial_open': 1, 'future': 1}, self.ignored_status_values())
        with self.service.connect() as db:
            self.assertEqual([], db.execute('SELECT status FROM events').fetchall())
            self.assertEqual([], db.execute('SELECT reason FROM external_suppressions').fetchall())
            self.assertEqual(0, db.execute('SELECT COALESCE(SUM(requests),0) FROM mamba_callback_status_value_daily').fetchone()[0])

    def test_mixed_unknown_and_suppressions_acknowledged_in_either_order(self):
        row = self.known_callback_row()
        reasons = ('bounce', 'spam_complaint', 'list_unsubscribe', 'link_unsubscribe')
        for batch in (row['batch_id'], 'external'):
            unknown = dict(row, batch_id=batch, deliver_status='initial_open')
            if batch == 'external':
                unknown['email'] = 'external-' + row['email']
            for reason in reasons:
                with self.subTest(batch=batch, reason=reason):
                    suppression = dict(unknown, deliver_status=reason)
                    for rows in ([unknown, suppression], [suppression, unknown]):
                        self.assertEqual((200, {'success': True}), self.http_callback({'results': rows}))
        with self.service.connect() as db:
            self.assertEqual(dict.fromkeys(reasons, 1), dict(db.execute(
                'SELECT status,COUNT(*) FROM events GROUP BY status')))
            self.assertEqual(dict.fromkeys(reasons, 2), dict(db.execute(
                'SELECT reason,COUNT(*) FROM external_suppressions GROUP BY reason')))
        self.assertEqual({'initial_open': 16}, self.ignored_status_values())
        day = self.service.records()['callback_daily'][0]
        self.assertEqual(dict(accepted=8, blocked=8, ignored=0, rejected=0), day['counts'])
        self.assertEqual({'has_suppression_event': 16, 'has_bounce': 4, 'has_complaint': 4,
                          'has_unsubscribe': 8, 'status_ignored': 16}, day['details'])

    def ignored_status_values(self):
        with self.service.connect() as db:
            return dict(db.execute('SELECT value, SUM(requests) FROM mamba_callback_ignored_status_value_daily GROUP BY value'))

    def test_http_unknown_values_allow_only_full_ascii_and_keep_other_distinct(self):
        row = self.known_callback_row()
        valid = ['a', '_', 'other', 'a_b', 'z' * 32]
        invalid = ['z' * 33, 'a\n', 'x1', 'A', 'é', ' ', 'a/b', '\ud800']
        for value in valid + invalid:
            self.assertEqual((200, {'success': True}), self.post_status(row, value))
        counts = self.ignored_status_values()
        self.assertEqual({**dict.fromkeys(valid, 1), '': len(invalid)}, counts)
        self.assertEqual(sum(counts.values()), self.service.records()['callback_daily'][0]['details']['status_ignored'])

    def test_ignored_values_share_legacy_quota_and_count_each_bucket_once_per_request(self):
        row = self.known_callback_row()
        with self.service.connect() as db:
            db.executemany('INSERT INTO mamba_callback_status_value_daily VALUES(?,?,1)',
                           [(value, '2026-12-08') for value in ascii_lowercase[:19]])
        statuses = ['future', 'another', 'a', 'a', 'future', 'unretained', 'UPPER']
        self.assertEqual((200, {'success': True}), self.http_callback(
            {'results': [dict(row, deliver_status=status) for status in statuses]}))
        self.assertEqual({'future': 1, 'a': 1, '': 1}, self.ignored_status_values())
        with self.service.connect() as db:
            self.assertEqual(19, db.execute('SELECT SUM(requests) FROM mamba_callback_status_value_daily').fetchone()[0])
        day = self.service.records()['callback_daily'][0]
        self.assertEqual(1, day['counts']['ignored'])
        self.assertEqual(1, day['details']['status_ignored'])

    def test_rollback_to_1537_keeps_twenty_status_values_on_the_same_ledger(self):
        repo = Path(__file__).resolve().parents[4]
        filename = Path(__file__).with_name('email_channels.py').resolve().relative_to(repo).as_posix()
        deployed = 'f178fc157b92c551f30a62d3f66138df9a965252'
        source = subprocess.check_output(['git', '-c', 'safe.directory=' + repo.as_posix(), '-C', str(repo),
                                          'cat-file', 'blob', deployed + ':' + filename])
        legacy = ModuleType('email_channels_1537')
        legacy.__file__ = m.__file__  # Both HTTP handlers open the same temporary SQLite ledger.
        exec(compile(source, filename, 'exec'), legacy.__dict__)
        row = self.known_callback_row()

        def retained_count():
            with self.service.connect() as db:
                return db.execute("""SELECT COUNT(*) FROM (
                    SELECT value FROM mamba_callback_status_value_daily WHERE value > ''
                    UNION SELECT value FROM mamba_callback_ignored_status_value_daily WHERE value > '')""").fetchone()[0]

        with patch.object(m, 'handle', legacy.handle):
            for status in ascii_lowercase[:19]:
                self.assertEqual(400, self.post_status(row, status)[0])
        self.assertEqual(19, retained_count())
        self.assertEqual(200, self.http_callback({'results': [dict(row, deliver_status='bounce'),
                                                              dict(row, deliver_status='initial_open')]})[0])
        self.assertEqual(20, retained_count())
        with self.service.connect() as db:
            self.assertEqual((0,), db.execute(
                "SELECT requests FROM mamba_callback_status_value_daily WHERE value='initial_open'").fetchone())
            self.assertEqual(19, db.execute('SELECT SUM(requests) FROM mamba_callback_status_value_daily').fetchone()[0])
        with patch.object(m, 'handle', legacy.handle):
            self.assertEqual(400, self.post_status(row, 'rollback_new')[0])
            self.assertEqual(400, self.post_status(row, 'initial_open')[0])
        self.assertEqual(20, retained_count())
        self.assertEqual(200, self.post_status(row, 'after_upgrade')[0])
        self.assertEqual(20, retained_count())
        self.assertEqual({'initial_open': 1, '': 1}, self.ignored_status_values())
        with self.service.connect() as db:
            self.assertEqual({**dict.fromkeys(ascii_lowercase[:19], 1), '': 1, 'initial_open': 1},
                             dict(db.execute('SELECT value,SUM(requests) FROM mamba_callback_status_value_daily GROUP BY value')))
            self.assertEqual([('bounce',)], db.execute('SELECT status FROM events').fetchall())
            self.assertEqual([('bounce',)], db.execute('SELECT reason FROM external_suppressions').fetchall())
        self.assertEqual(dict(accepted=1, ignored=1, blocked=0, rejected=21),
                         self.service.records()['callback_daily'][0]['counts'])

    def test_http_status_value_cap_is_shared_across_days_and_concurrent_writers(self):
        row = self.known_callback_row()
        with patch.object(m, 'datetime') as clock:
            clock.now.return_value = datetime(2026, 12, 9)
            for value in ascii_lowercase[:19]:
                self.assertEqual(200, self.post_status(row, value)[0])
            clock.now.return_value = datetime(2026, 12, 10)
            start = Barrier(2)

            def compete(value):
                start.wait(timeout=10)
                return self.post_status(row, value)[0]

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual([200, 200], list(pool.map(compete, ['t', 'u'])))
            self.assertEqual(200, self.post_status(row, 'a')[0])
        counts = self.ignored_status_values()
        self.assertEqual(20, len(set(counts) - {''}))
        self.assertEqual(1, counts[''])
        self.assertEqual(2, counts['a'])
        self.assertEqual(1, counts.get('t', 0) + counts.get('u', 0))
        rows = self.service.records()['callback_daily']
        self.assertEqual([('2026-12-10', 3), ('2026-12-09', 19)],
                         [(r['day'], r['details']['status_ignored']) for r in rows])
        with self.service.connect() as db:
            self.assertEqual([('2026-12-10', 3), ('2026-12-09', 19)], db.execute(
                'SELECT day,SUM(requests) FROM mamba_callback_ignored_status_value_daily GROUP BY day ORDER BY day DESC').fetchall())

    def test_http_status_ledger_failure_rolls_back_all_acknowledgement_counts(self):
        row = self.known_callback_row()
        with self.service.connect() as db:
            db.execute("""CREATE TRIGGER fail_class BEFORE INSERT ON mamba_callback_detail_daily
                          WHEN NEW.code='status_ignored' BEGIN SELECT RAISE(ABORT, 'fixture'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'fixture'):
            self.post_status(row, 'future')
        with self.service.connect() as db:
            self.assertEqual([], db.execute('SELECT requests FROM mamba_callback_daily').fetchall())
            self.assertEqual([('no_suppression_event', 1)], db.execute(
                'SELECT code,requests FROM mamba_callback_detail_daily').fetchall())
        self.assertEqual({}, self.ignored_status_values())

    def test_http_documented_statuses_and_validation_order(self):
        row = self.known_callback_row()
        supported = ('delivery', 'open', 'click', 'delay', 'bounce', 'spam_complaint',
                     'list_unsubscribe', 'link_unsubscribe')
        self.assertEqual((200, {'success': True}), self.http_callback(
            {'results': [dict(row, deliver_status=status) for status in supported]}))
        unknown = dict(row, deliver_status='future')
        for changed, expected in (({'timestamp': None}, 400), ({'email': 'other@example.invalid'}, 200),
                                  ({'batch_id': 'external'}, 200)):
            self.assertEqual(expected, self.http_callback({'results': [dict(unknown, **changed)]})[0])
        self.assertEqual(403, self.http_callback({'results': [unknown]}, token='b' * 64)[0])
        self.assertEqual({'future': 2}, self.ignored_status_values())
        external = dict(row, batch_id='external', email='external@example.invalid', deliver_status='bounce')
        self.assertEqual(400, self.http_callback({'results': [dict(row, deliver_status='open'),
                                                              unknown, external, row]})[0])
        day = self.service.records()['callback_daily'][0]
        self.assertEqual(dict(accepted=1, ignored=2, blocked=0, rejected=3), day['counts'])
        self.assertEqual(1, day['details']['400_timestamp'])
        self.assertEqual(1, day['details']['400_status'])
        self.assertEqual(1, day['details']['status_missing'])
        self.assertEqual(2, day['details']['status_ignored'])
        self.assertEqual({'future': 2}, self.ignored_status_values())
        with self.service.connect() as db:
            self.assertEqual(set(supported), {r[0] for r in db.execute('SELECT status FROM events')})
            self.assertEqual(5, db.execute('SELECT COUNT(*) FROM external_suppressions').fetchone()[0])

    def test_external_callback_acknowledges_open_without_storing_and_blocks_unsubscribe(self):
        token = 'a' * 64
        with open(os.path.join(self.directory, 'mamba_callback_token'), 'w') as stream:
            stream.write(token)

        def callback(status, token_used=token):
            body = {'results': [{'batch_id': 'outside-fs', 'email': ' Leave@Example.Invalid ',
                                 'deliver_status': status, 'timestamp': '1793690000'}]}
            return self.http_callback(body, token=token_used)

        def send(*args):
            self.assertEqual((503, {'success': False}), callback('spam_complaint'))
            self.assertEqual((200, {'success': True}), callback('future_status'))
            return 200, {'status': 'all_success', 'batch_id': 'fs-batch', 'total_accepted_recipients': 1}

        self.service.save(dict(provider='mamba', region='us', from_email='sender@example.invalid',
                               from_name='FS', reply_to='reply@example.invalid', test_email='leave@example.invalid'))
        self.service.sender = send
        self.assertEqual('accepted', self.service.test(self.request('mamba'), 'admin')['state'])
        self.assertEqual((200, {'success': True}), callback('open'))
        self.assertEqual((200, {'success': True}), callback('future_status'))
        self.assertEqual((200, {'success': True}), callback('link_unsubscribe'))
        self.assertEqual((200, {'success': True}), callback('link_unsubscribe'))
        self.assertEqual((403, {'success': False}), callback('bounce', 'b' * 64))
        with self.service.connect() as db:
            self.assertEqual([], db.execute('SELECT * FROM events').fetchall())
            self.assertEqual([('leave@example.invalid', 'link_unsubscribe', 'mamba_callback'),
                              ('leave@example.invalid', 'spam_complaint', 'mamba_callback')], db.execute(
                'SELECT email,reason,source FROM external_suppressions ORDER BY reason').fetchall())
        self.assertEqual(dict(accepted=0, ignored=3, blocked=2, rejected=2),
                         self.service.records()['callback_daily'][0]['counts'])
        details = self.service.records()['callback_daily'][0]['details']
        self.assertEqual({'403_token': 1, '503_receipt_pending': 1, 'has_complaint': 1,
                          'has_unsubscribe': 2, 'has_suppression_event': 3, 'no_suppression_event': 3,
                          'status_ignored': 2}, details)
        self.assertEqual({'future_status': 2}, self.ignored_status_values())

    def test_callback_invalid_event_rolls_back(self):
        self.result=(200,{'status':'all_success','batchId':'batch1','total_accepted_recipients':1})
        self.service.test(self.request('mamba'),'admin')
        with open(os.path.join(self.directory,'mamba_callback_token'),'w') as stream: stream.write('a'*64)
        body={'results':[{'batch_id':'batch1','email':'test@example.com','deliver_status':'delivery','timestamp':'1793690000'},{}]}
        with self.assertRaises(m.Invalid):self.service.callback('a'*64,body)
        with self.service.connect() as db:self.assertEqual(db.execute('SELECT count(*) FROM events').fetchone()[0],0)
    def test_mixed_callback_commits_valid_suppressions_and_retains_reconciliation_errors(self):
        token = 'a' * 64
        with open(os.path.join(self.directory, 'mamba_callback_token'), 'w') as stream:
            stream.write(token)
        self.result = (200, dict(status='all_success', batchId='batch1', total_accepted_recipients=1))
        self.service.test(self.request('mamba'), 'admin')
        known = dict(batch_id='batch1', email='test@example.com', deliver_status='bounce', timestamp='1793690000')
        external = dict(known, batch_id='external', email='Leave@example.invalid', deliver_status='list_unsubscribe')
        invalid = dict(known, email='bad@example.invalid', timestamp='invalid')
        with self.assertRaises(PermissionError):
            self.service.callback('b' * 64, {'results': [dict(known, email='unauthorized@example.invalid')]})
        for _ in range(2):
            with self.assertRaises(m.Invalid):
                self.service.callback(token, {'results': [invalid, external, known]})
        with self.service.connect() as db:
            self.assertEqual([('leave@example.invalid', 'list_unsubscribe'), ('test@example.com', 'bounce')],
                             db.execute('SELECT email,reason FROM external_suppressions ORDER BY email').fetchall())
            self.assertEqual([], db.execute('SELECT status FROM events').fetchall())
        for _ in range(2):
            self.assertEqual({'success': True}, self.service.callback(token, {'results': [external, known]}))
        self.assertEqual('bounce', self.service.records()['records'][0]['delivery_event'])
        with self.service.connect() as db:
            self.assertEqual(1, db.execute('SELECT COUNT(*) FROM events').fetchone()[0])

    def test_validate_not_delivered(self):
        self.assertEqual(self.service.test(self.request(mode="validate"),"admin")["state"],"validated")
        self.assertEqual(parse_qs(self.calls[0][1].decode())["sandboxMode"],["validate"])
        with self.assertRaises(m.Invalid):self.service.test(self.request("mamba",mode="validate"),"admin")
    def test_duplicate_provider_reply_is_unknown(self):
        self.result=(200,{"result":False,"statusCode":40000})
        self.assertEqual(self.service.test(self.request(),"admin")["state"],"unknown")
    def test_invalid_region_and_multiple_recipients(self):
        for body in [dict(provider="aurora",region="http://localhost"),dict(provider="mamba",test_email="one@example.com,two@example.com")]:
            with self.assertRaises(m.Invalid):self.service.save(body)
    def test_requires_confirm(self):
        body=self.request();body["confirm"]=False
        with self.assertRaises(m.Invalid):self.service.test(body,"admin")
        self.assertEqual(self.calls,[])
    def test_live_role_and_csrf(self):
        conn=unittest.mock.MagicMock();response=conn.getresponse.return_value;response.status=200
        response.getheader.side_effect=lambda key:{"X-Auth-Role":"readonly","X-Auth-User":"reader"}.get(key)
        with patch.object(m.http.client,"HTTPConnection",return_value=conn):
            self.assertIsNone(m.authorize({},"GET","/api/email/config"))
            response.getheader.side_effect=lambda key:{"X-Auth-Role":"admin","X-Auth-User":"admin"}.get(key)
            self.assertIsNone(m.authorize({},"POST","/api/email/config"))
            self.assertIsNone(m.authorize({"X-FS-Email-Request":"1","Origin":"https://evil.example","Host":"fs.example"},"POST","/api/email/config"))
            self.assertEqual(m.authorize({"X-FS-Email-Request":"1","Origin":"https://fs.example","Host":"fs.example"},"POST","/api/email/config"),"admin")

if __name__=="__main__":unittest.main()
