import json
import tempfile
import unittest
from pathlib import Path

from mmoexp_google_data.seo.web import Application, PREFIX


class ActionConsole(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.control = self.root / 'controls'
        self.headers = {'Host':'fs.example','Origin':'https://fs.example','Content-Type':'application/json','Cookie':'editor'}
        self.action = dict(date='2026-11-02',country='de',group='coins-buy',keyword='',page='/Fc-27/Coins.html',action_type='调整标题',note='夹具',owner='SEO')
        self.app = self.open_app()

    def open_app(self):
        def verify(cookie, method, path):
            if cookie == 'editor' or (cookie == 'reader' and method == 'GET'):
                return 200, cookie
            return 403, None
        return Application(self.root, self.control, verify)

    def register(self, action=None, revision=0, **headers):
        return self.app.handle('PATCH', PREFIX+'actions',dict(self.headers,**headers),json.dumps(dict(action=action or self.action, expected_revision=revision)).encode())

    def test_broken_previous_snapshot_is_isolated_to_configured_action_effects(self):
        import datetime as dt
        from mmoexp_google_data.seo import snapshot
        from mmoexp_google_data.seo.contracts import make_daily_context
        from mmoexp_google_data.seo.store import Store

        work = Store(self.root / 'data')
        (work.root / 'current.json').write_text('{broken', encoding='utf-8')
        context = make_daily_context(dt.datetime.fromisoformat('2026-11-16T03:30:00+08:00'))
        for control, expected in ((self.control, 'unavailable'), (None, 'not_configured')):
            with self.subTest(control=control):
                _, manifest = snapshot.build(work, context, control_root=control)
                self.assertEqual(manifest['action_effects_status'], expected)

    def test_milestones_use_matched_words_exclude_other_actions_and_freeze_clicks(self):
        import datetime as dt
        from mmoexp_google_data.seo import snapshot
        from mmoexp_google_data.seo.store import Store
        from mmoexp_google_data.seo.contracts import make_daily_context
        work=Store(self.root)
        action_id=self.register()[1]['row']['id']; self.register(dict(self.action,group='',keyword='other action'),1)
        with work.db() as db:
            start=dt.date(2026,11,2)
            for i in range(-7,28):
                day=(start+dt.timedelta(days=i)).isoformat()
                for key,group,before,mid,after in [('treated','coins-buy',10,6,14),('control','base',5,3,7),('other action','base',5,18,1)]:
                    rank=before if i<0 else mid if i<14 else after
                    d=dict(state='valid',rank=rank,rank_abs=rank,url_kind='none',effective_depth=20,competitors=[])
                    # Desktop has only two treatment follow-up days at D+14, then exactly three at D+28.
                    enough=i in (-3,-2,-1,7,8,21,22,23) or (key=='control' and i==9)
                    desktop=d if enough else dict(d,state='failed',rank=None)
                    db.execute('INSERT INTO facts VALUES (?,?,?,?,?)',('reino','FC27',day,key,json.dumps(dict(country='de',group=group,keyword=key,keyword_archived=False,mobile=d,desktop=desktop))))
                db.execute('INSERT INTO facts VALUES (?,?,?,?,?)',('gsc_country','FC27',day,'de',json.dumps(dict(country='de',metrics=dict(clicks=1 if i<0 else 3,impressions=30)))))
        def publish(day):
            ctx=make_daily_context(dt.datetime.fromisoformat(day+'T03:30:00+08:00'))
            f,m=snapshot.build(work,ctx,['reino'],control_root=self.control); snapshot.publish_once(work.root,f,m)
            rows=snapshot.read(work.root,m['snapshot_id'],'action-effects','FC27')['rows']
            return { (r['days'],r['device']):r for r in rows if r['action_id']==action_id }
        self.assertFalse(publish('2026-11-15'))
        first=publish('2026-11-16'); self.assertNotIn((28,'mobile'),first)
        self.assertEqual(first[14,'mobile']['difference'],-2); self.assertEqual(first[14,'mobile']['verdict'],'有效')
        self.assertEqual(first[14,'mobile']['click_change'],14); self.assertIsNone(first[14,'desktop']['verdict'])
        later=publish('2026-11-30'); self.assertEqual(later[28,'mobile']['difference'],2); self.assertEqual(later[28,'mobile']['verdict'],'变差')
        self.assertEqual(first[14,'desktop']['status'],'insufficient_data')
        self.assertEqual(first[14,'desktop']['valid_days'],{'treated':[3,2],'control':[3,3]})
        self.assertEqual(later[28,'desktop']['verdict'],'变差')
        self.assertEqual(later[28,'mobile']['click_change'],14); self.assertEqual(later[14,'mobile'],first[14,'mobile'])

        # A temporary control-store outage cannot erase the only retained copy of mature evidence.
        (self.control/'rank-actions.db').rename(self.control/'saved.db')
        (self.control/'rank-actions.db').write_bytes(b'broken fixture')
        failed=publish('2026-12-01');self.assertEqual(failed[28,'mobile'],later[28,'mobile'])
        self.assertEqual(snapshot.current(work.root)['action_effects_status'],'unavailable')

        # Recreated ledger also starts at revision 1; a different action must not inherit the verdict.
        (self.control/'rank-actions.db').unlink()
        receipt=self.register(dict(self.action,group='no-such-group'))[1]
        self.assertEqual(receipt['revision'],1); self.assertNotEqual(receipt['row']['id'],action_id)
        action_id=receipt['row']['id']
        self.assertIsNone(publish('2026-12-02')[14,'mobile']['verdict'])

    def test_date_bounds_at_write_and_bad_historical_action_isolated(self):
        import datetime as dt
        import sqlite3
        from contextlib import closing
        from mmoexp_google_data.seo import snapshot
        from mmoexp_google_data.seo.contracts import make_daily_context
        from mmoexp_google_data.seo.store import Store
        for date in ('0001-01-01','9999-12-31'):
            self.assertEqual(self.register(dict(self.action,date=date))[0],422)
        good=self.register()[1]['row']['id']
        # A pre-validation ledger can contain an uncomputable date.
        with closing(sqlite3.connect(self.control/'rank-actions.db')) as db, db:
            db.execute('INSERT INTO actions VALUES (?,?,?,?)',(2,json.dumps(dict(self.action,id='legacy-bad',date='0001-01-01')),'editor','fixture'))
            db.execute('INSERT INTO actions VALUES (?,?,?,?)',(3,'{bad json','editor','older fixture'))
        work=Store(self.root/'data');ctx=make_daily_context(dt.datetime.fromisoformat('2026-11-16T03:30:00+08:00'))
        f,m=snapshot.build(work,ctx,['reino'],control_root=self.control);snapshot.publish_once(work.root,f,m)
        rows=snapshot.read(work.root,m['snapshot_id'],'action-effects','FC27')['rows']
        self.assertEqual(m['action_effects_status'],'partial')
        self.assertEqual([(r['action_id'],r['status']) for r in rows if r['action_id']=='legacy-bad'],[('legacy-bad','unavailable')])
        self.assertEqual({r['device'] for r in rows if r['action_id']==good},{'desktop','mobile'})

    def test_verified_backup_restores_unmatured_action_in_separate_control_directory(self):
        from mmoexp_google_data.seo.retention import backup_verified,restore_backup
        from mmoexp_google_data.seo.store import Store
        receipt=self.register()[1]  # No snapshot yet: recovery cannot depend on action-effects.
        backup=backup_verified(Store(self.root/'data'),control_root=self.control)
        self.register(dict(self.action,note='after backup'),1)
        recovered=restore_backup(backup['path'],self.root/'isolated')
        app=Application(recovered.root,recovered.root/'control',lambda *args:(200,'editor'))
        status,data=app.handle('GET',PREFIX+'actions',self.headers,b'')
        self.assertEqual((status,data['revision'],data['rows']),(200,1,[receipt['row']]))
        self.assertEqual(app.handle('PATCH',PREFIX+'actions',self.headers,json.dumps(dict(action=self.action,expected_revision=1)).encode())[0],200)

    def test_malformed_ledger_row_does_not_fail_the_nightly_backup(self):
        import sqlite3
        from contextlib import closing
        from mmoexp_google_data.seo.retention import backup_verified
        from mmoexp_google_data.seo.store import Store
        self.register()
        with closing(sqlite3.connect(self.control/'rank-actions.db')) as db, db:
            db.execute('INSERT INTO actions VALUES (?,?,?,?)',(2,'{bad json','editor','older fixture'))
        backup=backup_verified(Store(self.root/'data'),control_root=self.control)
        self.assertTrue(backup['verified'])
        with closing(sqlite3.connect(str(Path(backup['path'])/'rank-actions.db'))) as db:
            self.assertEqual(db.execute('SELECT MAX(id) FROM actions').fetchone()[0],2)

    def test_first_stale_submission_leaves_readable_empty_ledger(self):
        self.assertEqual(self.register(revision=3)[0],409)
        status,data=self.open_app().handle('GET',PREFIX+'actions',self.headers,b'')
        self.assertEqual(status,200); self.assertEqual((data['revision'],data['rows']),(0,[]))
        self.assertEqual(self.register()[0],200)

    def test_invalid_scope_or_ambiguous_target_does_not_change_revision(self):
        for changes in [dict(group='',keyword=''),dict(keyword='word'),dict(country='xyz'),dict(owner=''),dict(date='tomorrow')]:
            self.assertEqual(self.register(dict(self.action,**changes))[0],422)
        self.assertEqual(self.register()[0],200)

    def test_editor_registers_once_viewer_reads_after_restart(self):
        self.assertEqual(self.register()[0],200)
        self.assertEqual(self.register()[0],409)
        for override in (dict(Cookie='reader'),dict(Origin='https://other.example')):
            self.assertEqual(self.register(revision=1,**override)[0],403)
        status, ledger=self.open_app().handle('GET',PREFIX+'actions',{'Cookie':'reader'},b'')
        self.assertEqual((status,ledger['can_manage'],ledger['revision']),(200,False,1))
        self.assertEqual([(r['owner'],r['actor'],r['country']) for r in ledger['rows']],[('SEO','editor','de')])
