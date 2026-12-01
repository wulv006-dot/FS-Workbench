import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class Notify(unittest.TestCase):
    def test_missing_disabled_and_repeat_are_quiet(self):
        from mmoexp_google_data.seo.notify import dispatch
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); config=base/'notify.json'; control=base/'controls'; sent=[]
            def run(): return dispatch(base,control,config,'2026-11-30',send=lambda cfg,text:sent.append(text))
            self.assertEqual(run()['status'],'disabled');self.assertFalse(control.exists())
            config.write_text('{"enabled":false}'); config.chmod(0o600)
            self.assertEqual(run()['status'],'disabled')
            config.write_text(json.dumps(dict(enabled=True,group='test',webhook='https://oapi.dingtalk.com/robot/send?access_token=fixture',secret='fixture')))
            alerts=[dict(rule='R1',country='de',keyword='word'+str(i),keyword_id=str(i),device='desktop',before=2,after=None) for i in range(18)]
            with patch('mmoexp_google_data.seo.notify.today_alerts', return_value=alerts):
                self.assertEqual(run()['count'],15);self.assertEqual(run()['status'],'deduplicated')
            self.assertEqual(len(sent),1);self.assertEqual(sent[0].count('R1'),15);self.assertIn('/dashboard/analytics/seo/',sent[0]);self.assertNotIn('access_token',sent[0])

    def test_timer_and_secrets_are_separate_from_web_and_daily(self):
        from mmoexp_google_data.seo.prepare import units
        values=units('/fixture')
        for name,text in values.items():
            self.assertEqual('EnvironmentFile=-/etc/fs-seo/brightdata.env' in text,name=='fs-seo-daily.service')
            self.assertEqual('EnvironmentFile=-/etc/fs-seo/reino.env' in text,name in ('fs-seo-daily.service','fs-seo-reino-sync.service'))
            self.assertEqual('notify.json' in text,name=='fs-seo-notify.service')
        self.assertIn('09:30:00',values['fs-seo-notify.timer']);self.assertIn('Persistent=false',values['fs-seo-notify.timer'])

    def test_presync_unit_only_loads_reino_and_does_not_catch_up(self):
        from mmoexp_google_data.seo.prepare import units
        values = units('/fixture')
        service = values['fs-seo-reino-sync.service']
        self.assertIn('Type=oneshot', service)
        self.assertEqual([line for line in service.splitlines() if line.startswith('EnvironmentFile=')],
                         ['EnvironmentFile=-/etc/fs-seo/reino.env'])
        self.assertIn('reino_sync --config /etc/fs-seo/config.json', service)
        timer = values['fs-seo-reino-sync.timer']
        self.assertIn('02:30:00', timer)
        self.assertIn('Persistent=false', timer)
