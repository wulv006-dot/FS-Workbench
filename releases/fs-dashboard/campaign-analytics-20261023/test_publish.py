import hashlib, json, tempfile, unittest
from pathlib import Path
import publish as p
import importlib.util
from unittest.mock import patch

class Release(unittest.TestCase):
 def test_current_report_reader_requires_its_cache_in_an_incremental_release(self):
  cache='app/analytics/report-cache.mjs'
  for reader in ('coupon-usage','discount-revenue'):
   with self.subTest(reader=reader),tempfile.TemporaryDirectory() as tmp:
    stage=Path(tmp);rows=[];targets={}
    def add(name):
     target=stage/'candidate'/name
     target.parent.mkdir(parents=True,exist_ok=True)
     src=Path(__file__).parent/name
     target.write_bytes(src.read_bytes() if name.startswith('app/') else b'fixture')
     targets[name]=p.target(name)
     rows.append(dict(candidate=name,target=targets[name],sha256=p.m.digest(target),beforeSha256=None))
    for name in sorted(p.REQUIRED_SPECIAL|{'app/analytics/'+reader+'.mjs','app/analytics/statistics-retry.mjs'}):
     add(name)
    manifest=dict(schemaVersion=1,scope=p.SCOPE,targets=targets,files=rows)
    with self.assertRaisesRegex(ValueError,'report cache'):p.validate(manifest,stage)
    add(cache)
    self.assertEqual(p.validate(manifest,stage),rows)

 def test_order_lines_exact_backend_target(self):
  self.assertEqual(p.target('backend/campaign_backend/order_lines.py'),'/opt/fs-campaign-dashboard/backend/campaign_backend/order_lines.py')
  with self.assertRaises(ValueError):p.target('backend/campaign_backend/order_lines_extra.py')
 def test_weekly_backend_exact_mapping_and_existing_navigation_adapter(self):
  import runpy, sys, types
  names=['backend/bridge.py','backend/campaign_backend/weekly.py','app/analytics/weekly-bridge.mjs','app/analytics/weekly-cli.mjs']
  targets={name:p.target(name) for name in names}
  self.assertEqual(targets['backend/campaign_backend/weekly.py'],'/opt/fs-campaign-dashboard/backend/campaign_backend/weekly.py')
  self.assertEqual(targets['backend/bridge.py'],'/opt/fs-campaign-dashboard/backend/bridge.py')
  for invalid in ['backend/campaign_backend/weekly_extra.py','backend/campaign_backend/weekly.pyc','backend/campaign_backend/./weekly.py','backend/campaign_backend/x/../weekly.py','backend//campaign_backend/weekly.py']:
   with self.subTest(invalid=invalid),self.assertRaises(ValueError):p.target(invalid)
  # The existing navigation adapter takes this release's exact targets.json;
  # it does not constrain payloads to HTML or import the general runtime restart.
  with tempfile.TemporaryDirectory() as tmp:
   stage=Path(tmp);adapter=stage/'release_ui.py';adapter.write_bytes((Path(__file__).parent/'navigation/release_ui.py').read_bytes())
   (stage/'targets.json').write_text(json.dumps(targets));manifest={'scope':'traffic-source-tabs-ui-finish-20261019','files':[dict(candidate=k,target=v) for k,v in targets.items()]};(stage/'manifest.json').write_text(json.dumps(manifest))
   calls=[];ui=types.ModuleType('release_ui_finish')
   def publisher():
    self.assertEqual(ui.TARGETS,targets)
    return types.SimpleNamespace(restart_for=lambda *args:None,inspect=lambda m,s:calls.append((m,s)) or {'sourceCAS':'fixture'})
   ui.publisher=publisher
   with patch.dict(sys.modules,{'release_ui_finish':ui}),patch.object(sys,'argv',[str(adapter),'inspect']),patch('builtins.print'):
    runpy.run_path(str(adapter))
   self.assertEqual(calls,[(manifest,stage.resolve())])
 def test_google_endpoint_requires_both_reader_files(self):
  with tempfile.TemporaryDirectory() as tmp:
   stage=Path(tmp);rows=[]
   for name in sorted(p.REQUIRED_SPECIAL|{'app/analytics/production-server.mjs'}):
    f=stage/'candidate'/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text("import {makeGoogleTraffic} from './google-traffic.mjs';" if name.endswith('production-server.mjs') else 'fixture')
    rows.append(dict(candidate=name,target=p.target(name),sha256=p.m.digest(f),beforeSha256=None))
   manifest=dict(schemaVersion=1,scope=p.SCOPE,targets={r['candidate']:r['target'] for r in rows},files=rows)
   with self.assertRaisesRegex(ValueError,'exact reader closure'):p.validate(manifest,stage)
   for name in ['app/analytics/google-traffic.mjs','backend/google_traffic.py']:
    f=stage/'candidate'/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text('fixture');row=dict(candidate=name,target=p.target(name),sha256=p.m.digest(f),beforeSha256=None);rows.append(row);manifest['targets'][name]=row['target']
   self.assertEqual(p.validate(manifest,stage),rows)
 def test_retry_dependency_cannot_be_omitted_from_consumer_release(self):
  with tempfile.TemporaryDirectory() as tmp:
   stage=Path(tmp);rows=[]
   for name in sorted(p.REQUIRED_SPECIAL|{'app/analytics/server.mjs'}):
    f=stage/'candidate'/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text('fixture')
    rows.append(dict(candidate=name,target=p.target(name),sha256=p.m.digest(f),beforeSha256=None))
   manifest=dict(schemaVersion=1,scope=p.SCOPE,targets={r['candidate']:r['target'] for r in rows},files=rows)
   with self.assertRaisesRegex(ValueError,'retry dependency'):p.validate(manifest,stage)
   name='app/analytics/statistics-retry.mjs';f=stage/'candidate'/name;f.write_text('retry fixture');row=dict(candidate=name,target=p.target(name),sha256=p.m.digest(f),beforeSha256=None);rows.append(row);manifest['targets'][name]=row['target']
   self.assertEqual(p.validate(manifest,stage),rows)
 def test_statistics_calendar_exact_targets_and_paired_payload(self):
  self.assertEqual(p.target('backend/statistics_refresh.py'),'/opt/fs-campaign-dashboard/backend/statistics_refresh.py')
  self.assertEqual(p.target('fs-campaign-statistics-refresh.timer'),'/etc/systemd/system/fs-campaign-statistics-refresh.timer')
  for invalid in ['backend/statistics_refresh_extra.py','backend/./statistics_refresh.py','other-statistics.timer']:
   with self.assertRaises(ValueError):p.target(invalid)
  with tempfile.TemporaryDirectory() as tmp:
   stage=Path(tmp);rows=[]
   for name in sorted(p.REQUIRED_SPECIAL|{'fs-campaign-statistics-refresh.timer'}):
    f=stage/'candidate'/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_text('fixture')
    rows.append(dict(candidate=name,target=p.target(name),sha256=p.m.digest(f),beforeSha256=None))
   manifest=dict(schemaVersion=1,scope=p.SCOPE,targets={r['candidate']:r['target'] for r in rows},files=rows)
   with self.assertRaisesRegex(ValueError,'exact paired service'):p.validate(manifest,stage)
  timer=(Path(__file__).parent/'deploy/fs-campaign-statistics-refresh.timer').read_text()
  service=(Path(__file__).parent/'deploy/fs-campaign-statistics-refresh.service').read_text()
  for required in ['OnCalendar=*-*-* 00,08,16:00:00','Persistent=true','AccuracySec=1s','Unit=fs-campaign-statistics-refresh.service']:self.assertIn(required,timer)
  for required in ['User=root','Environment=TZ=Asia/Shanghai','TimeoutStartSec=420','KillMode=control-group','backend/statistics_refresh.py']:self.assertIn(required,service)
  with patch.object(p.Path,'exists',return_value=True),patch.object(p.subprocess,'run') as run:
   p.restart({'targets':{'fs-campaign-statistics-refresh.timer':p.target('fs-campaign-statistics-refresh.timer')},'files':[]})
  timer_calls=[c.args[0] for c in run.call_args_list if any(str(x).endswith('.timer') for x in c.args[0])]
  self.assertEqual(timer_calls,[['systemctl','enable','fs-campaign-statistics-refresh.timer'],['systemctl','start','fs-campaign-statistics-refresh.timer']])
 def test_navigation_registry_and_static_submenus_share_order(self):
  path=Path(__file__).parent/'navigation/prepare_release.py';spec=importlib.util.spec_from_file_location('activity_navigation',path);nav=importlib.util.module_from_spec(spec);spec.loader.exec_module(nav)
  original={'sections':[{'id':'analytics','ids':['data','campaign-analytics']},{'id':'sports','ids':['coins']}],'tools':[{'id':'campaign-analytics','section':'analytics'}]}
  updated=nav.update_registry(original)
  self.assertEqual([s['id'] for s in updated['sections']],['analytics','activities','sports'])
  self.assertEqual(updated['sections'][0]['ids'],['data'])
  self.assertEqual(original['sections'][0]['ids'],['data','campaign-analytics'])
  section=updated['sections'][1];tools={t['id']:dict(t,path=t.get('path','/dashboard/analytics/'),label=t.get('label','活动转化分析')) for t in updated['tools']}
  text=nav.group(section,tools)
  self.assertLess(text.index('活动转化分析'),text.index('商品编辑与预览'))
  self.assertEqual(text.count('class="hn-tool"'),2)
 def test_frozen_navigation_sources_share_registry(self):
  import re
  root=Path(__file__).parent/'navigation/source';registry=json.loads((root/'navigation.json').read_text(encoding='utf-8'))
  sections={s['id']:s for s in registry['sections']};tools={t['id']:t for t in registry['tools']}
  expected=[tools[k]['label'] for k in sections['analytics']['ids']]
  pages=list(root.glob('page-*.html'));self.assertEqual(len(pages),10)
  for page in pages:
   nav=re.search(r'<nav id="hubNav".*?</nav>',page.read_text(encoding='utf-8'),re.S)[0]
   self.assertLess(nav.index('主站活动区'),nav.index('球类工作区'))
   group=re.search(r'<section class="hn-group"><a class="hn-heading" href="/dashboard/modules/analytics/".*?</section>',nav,re.S)[0]
   self.assertEqual(re.findall(r'class="hn-tool"[^>]*>(.*?)</a>',group),expected,page.name)
 def test_runtime_unit_uses_observed_legacy_systemd_and_existing_identity(self):
  text=(Path(__file__).parent/'fs-campaign-runtime.service').read_text(encoding='utf-8')
  for required in ['User=nobody','Group=nobody','PermissionsStartOnly=true','ExecStart=/usr/local/bin/node ', 'ExecStartPre=/usr/bin/install -d -m0700 -o nobody -g nobody /var/lib/fs-campaign-runtime','ProtectSystem=full']:
   self.assertIn(required,text)
  for unsupported in ['StateDirectory=','ReadWritePaths=','ProtectSystem=strict','www-data']:
   self.assertNotIn(unsupported,text)
 def test_target_boundary(self):
  self.assertEqual(p.target('app/analytics/production-server.mjs'),'/opt/fs-campaign-dashboard/analytics/production-server.mjs')
  self.assertEqual(p.target('fs-campaign-runtime.service'),'/etc/systemd/system/fs-campaign-runtime.service')
  self.assertEqual(p.target('runtime.env'),'/etc/fs-campaign-runtime.env')
  self.assertEqual(p.target('backend/campaign_backend/coupon_draft.py'),'/opt/fs-campaign-dashboard/backend/campaign_backend/coupon_draft.py')
  self.assertEqual(p.target('backend/campaign_backend/discount_revenue.py'),'/opt/fs-campaign-dashboard/backend/campaign_backend/discount_revenue.py')
  for name in ['backend/campaign_backend/discount_revenue_extra.py','backend/campaign_backend/discount_revenue.pyc','backend/campaign_backend/./discount_revenue.py']:
   with self.assertRaises(ValueError):p.target(name)
  self.assertEqual(p.target('app/seasonal/assets/hero.jpg'),'/opt/fs-campaign-dashboard/seasonal/assets/hero.jpg')
  for path in ['app/../../etc/passwd','app/..\\etc/file.json','app//index.html','app/./index.html','secret.pem','app/data.db','other/index.html','other.service','etc/runtime.env','backend/secret.py','backend/campaign_backend/../../etc/passwd','backend/tests/test_ledger.py']:
   with self.assertRaises(ValueError):p.target(path)
 def test_payload_change_and_rollback_binding(self):
  with tempfile.TemporaryDirectory() as tmp:
   stage=Path(tmp);rows=[]
   for name in list(p.REQUIRED_SPECIAL)+['app/index.html']:
    file=stage/'candidate'/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_text('fixture')
    rows.append(dict(candidate=name,target=p.target(name),sha256=hashlib.sha256(file.read_bytes()).hexdigest(),beforeSha256=None))
   manifest=dict(schemaVersion=1,scope=p.SCOPE,targets={r['candidate']:r['target'] for r in rows},files=rows)
   self.assertEqual(len(p.validate(manifest,stage)),5)
   raw=json.dumps(manifest).encode();(stage/'approved-manifest.json').write_bytes(raw);sha=hashlib.sha256(raw).hexdigest()
   p.m.rollback_credentials(stage,dict(manifest=manifest,files=rows,approvedManifestSha256=sha),sha)
   (stage/'candidate/app/index.html').write_text('changed')
   with self.assertRaises(ValueError):p.validate(manifest,stage)
 def test_provider_exact_target_and_original_cas_without_other_backend_admission(self):
  name='backend/campaign_backend/provider.py'
  self.assertEqual(p.target(name),'/opt/fs-campaign-dashboard/'+name)
  for invalid in ['backend/campaign_backend/provider_extra.py','backend/campaign_backend/provider.pyc',
   'backend/campaign_backend/./provider.py','backend/campaign_backend/x/../provider.py',
   'backend/campaign_backend/../provider.py','backend\\campaign_backend\\provider.py',
   '/backend/campaign_backend/provider.py','backend//campaign_backend/provider.py']:
   with self.subTest(invalid=invalid),self.assertRaises(ValueError):p.target(invalid)
  with tempfile.TemporaryDirectory() as tmp:
   stage=Path(tmp)/'stage';root=Path(tmp)/'root';rows=[]
   for candidate in sorted(p.REQUIRED_SPECIAL)+[name]:
    file=stage/'candidate'/candidate;file.parent.mkdir(parents=True,exist_ok=True)
    file.write_bytes((Path(__file__).parent/name).read_bytes() if candidate==name else b'candidate fixture')
    target=p.target(candidate);before=p.m.rooted(root,target);before.parent.mkdir(parents=True,exist_ok=True);before.write_bytes(b'accepted baseline')
    rows.append(dict(candidate=candidate,target=target,sha256=p.m.digest(file),beforeSha256=p.m.digest(before)))
   guard_rows=[]
   for target in ['/opt/auth-portal/auth_portal.py','/opt/fs-access-policy/rbac.py']:
    file=p.m.rooted(root,target);file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(b'unchanged guard')
    guard_rows.append(dict(path=target,sha256=p.m.digest(file)))
   manifest=dict(schemaVersion=1,scope=p.SCOPE,releaseReady=False,targets={r['candidate']:r['target'] for r in rows},files=rows,unchangedRequired=guard_rows)
   # Only unrelated host retirement checks are mocked; real adapter validate/guards/CAS run on fixtures.
   with patch.object(p.m,'retirement'):
    self.assertEqual(p.m.inspect(manifest,stage,root)['sourceCAS'],'passed')
    p.m.rooted(root,p.target(name)).write_bytes(b'drift after review')
    with self.assertRaisesRegex(ValueError,'target baseline drift'):p.m.inspect(manifest,stage,root)
   provider=rows[-1];provider['target']='/opt/fs-campaign-dashboard/backend/other.py';manifest['targets'][name]=provider['target']
   with self.assertRaisesRegex(ValueError,'target changed'):p.validate(manifest,stage)
 def test_pinned_base_and_optional_runtime_pair(self):
  self.assertEqual(hashlib.sha256(p.base.read_bytes()).hexdigest(),p.BASE_SHA)
  with tempfile.TemporaryDirectory() as tmp:
   stage=Path(tmp);rows=[]
   for name in list(p.REQUIRED_SPECIAL)+['fs-campaign-runtime.service','runtime.env']:
    file=stage/'candidate'/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_text('fixture')
    rows.append(dict(candidate=name,target=p.target(name),sha256=hashlib.sha256(file.read_bytes()).hexdigest(),beforeSha256=None))
   manifest=dict(schemaVersion=1,scope=p.SCOPE,targets={r['candidate']:r['target'] for r in rows},files=rows)
   self.assertEqual(len(p.validate(manifest,stage)),6)
   manifest['files']=rows[:-1];manifest['targets'].pop('runtime.env')
   with self.assertRaisesRegex(ValueError,'staged together'):p.validate(manifest,stage)
 def test_restart_remains_project_scoped(self):
  with patch.object(p.subprocess,'run') as run,patch.object(p.Path,'exists',return_value=True):
   p.restart({'files':[]})
  commands=[call.args[0] for call in run.call_args_list]
  units={arg for command in commands for arg in command if arg.endswith('.service')}
  self.assertEqual(units,{'fs-campaign-dashboard.service','fs-campaign-runtime.service'})
if __name__=='__main__':unittest.main()
