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

    def test_milestones_use_matched_words_exclude_other_actions_and_freeze_clicks(self):
        import datetime as dt
        from mmoexp_google_data.seo import snapshot
        from mmoexp_google_data.seo.store import Store
        from mmoexp_google_data.seo.contracts import make_daily_context
        work=Store(self.root)
        self.register(); self.register(dict(self.action,group='',keyword='other action'),1)
        with work.db() as db:
            start=dt.date(2026,11,2)
            for i in range(-7,28):
                day=(start+dt.timedelta(days=i)).isoformat()
                for key,group,before,mid,after in [('treated','coins-buy',10,6,14),('control','base',5,3,7),('other action','base',5,18,1)]:
                    rank=before if i<0 else mid if i<14 else after
                    d=dict(state='valid',rank=rank,rank_abs=rank,url_kind='none',effective_depth=20,competitors=[])
                    bad=dict(d,state='failed',rank=None)
                    db.execute('INSERT INTO facts VALUES (?,?,?,?,?)',('reino','FC27',day,key,json.dumps(dict(country='de',group=group,keyword=key,keyword_archived=False,mobile=d,desktop=bad))))
                db.execute('INSERT INTO facts VALUES (?,?,?,?,?)',('gsc_country','FC27',day,'de',json.dumps(dict(country='de',metrics=dict(clicks=1 if i<0 else 3,impressions=30)))))
        def publish(day):
            ctx=make_daily_context(dt.datetime.fromisoformat(day+'T03:30:00+08:00'))
            f,m=snapshot.build(work,ctx,['reino'],control_root=self.control); snapshot.publish_once(work.root,f,m)
            rows=snapshot.read(work.root,m['snapshot_id'],'action-effects','FC27')['rows']
            return { (r['days'],r['device']):r for r in rows if r['action_id']==1 }
        self.assertFalse(publish('2026-11-15'))
        first=publish('2026-11-16'); self.assertNotIn((28,'mobile'),first)
        self.assertEqual(first[14,'mobile']['difference'],-2); self.assertEqual(first[14,'mobile']['verdict'],'有效')
        self.assertEqual(first[14,'mobile']['click_change'],14); self.assertIsNone(first[14,'desktop']['verdict'])
        later=publish('2026-11-30'); self.assertEqual(later[28,'mobile']['difference'],2); self.assertEqual(later[28,'mobile']['verdict'],'变差')
        self.assertEqual(later[28,'mobile']['click_change'],14); self.assertEqual(later[14,'mobile'],first[14,'mobile'])

        # A temporary control-store outage cannot erase the only retained copy of mature evidence.
        (self.control/'rank-actions.db').rename(self.control/'saved.db')
        (self.control/'rank-actions.db').write_bytes(b'broken fixture')
        failed=publish('2026-12-01');self.assertEqual(failed[28,'mobile'],later[28,'mobile'])
        self.assertEqual(snapshot.current(work.root)['action_effects_status'],'unavailable')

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
