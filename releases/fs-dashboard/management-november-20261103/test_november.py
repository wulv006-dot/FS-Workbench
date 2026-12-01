import importlib.util,json,unittest,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'source'))
spec=importlib.util.spec_from_file_location('management_facts',ROOT/'source/management_facts.py');facts=importlib.util.module_from_spec(spec);spec.loader.exec_module(facts)

class NovemberTests(unittest.TestCase):
 def test_game_pages_name_and_month(self):
  c=json.loads((ROOT/'source/targets.json').read_text(encoding='utf8'))
  for g in c['overview']['games']:
   page=(ROOT/'source'/g['file']).read_text(encoding='utf8')
   self.assertIn('<h1 class="vh">'+g['name']+' KPI 驾驶舱</h1>',page)
   self.assertIn('11/1–11/30',page)
   self.assertNotIn('10 月',page);self.assertNotIn('10/1–10/31',page)
 def test_shipping_registration_uses_verified_order_ids(self):
  import types
  sys.modules.setdefault('rs_admin',types.SimpleNamespace(number=lambda x:float(x)))
  spec=importlib.util.spec_from_file_location('business_shipping',ROOT/'source/business_shipping.py');shipping=importlib.util.module_from_spec(spec);spec.loader.exec_module(shipping)
  from management_profiles import PROFILES
  for key,name,gid,game,group in PROFILES:
   self.assertEqual(shipping.selection({'profile':key})['gid'],str(gid))
  with self.assertRaises(ValueError):shipping.selection({'profile':'NOT_REGISTERED'})
 def test_targets_and_history(self):
  c=json.loads((ROOT/'source/targets.json').read_text(encoding='utf8'));old=json.loads((ROOT/'source/targets-2026-10.json').read_text(encoding='utf8'))
  self.assertEqual(c['period'],'2026-11');self.assertEqual(old['period'],'2026-10')
  games=c['overview']['games'];self.assertEqual(len(games),25);self.assertEqual(sum(g['tgt']['rev'] for g in games),2000680)
  self.assertEqual({grp:sum(g['tgt']['rev'] for g in games if g['grp']==grp) for grp in ('球类运营组','综合运营组','RPG运营组')},{'球类运营组':954300,'综合运营组':330500,'RPG运营组':715880})
  self.assertEqual(c['models']['COD_MW4']['sourceRow']['revenue_target_usd'],80000)
  self.assertTrue(all(g['tgt']['prof'] is None and g['tgt']['ord'] is None for g in games))
  self.assertEqual(next(g['tgt']['rev'] for g in games if g['profile']=='ODIN'),380)
  self.assertEqual(c['models']['GTA_5_6']['components'],['GTA5','GTA6'])
  self.assertTrue(all((ROOT/'source'/g['file']).is_file() for g in games))
 def test_complete_days(self):
  from datetime import date
  p=facts.periods(date(2026,11,3),'2026-11');self.assertEqual((p['observed'],p['month_days'],p['start'],p['end']),(2,30,'2026-11-01','2026-11-02'))
 def test_gta_sum_not_average(self):
  row=lambda rev,ord,prof:{'values':dict(rev=rev,ord=ord,prof=prof,new=None,mar=40,rep=90,ful=80,aov=999),'status':'available','freshness':'fresh','period':{'start':'2026-11-01','end':'2026-11-02'},'sources':{},'notes':{}}
  r=facts.aggregate_components([row(120,3,30),row(80,1,10)])
  self.assertEqual((r['values']['rev'],r['values']['ord'],r['values']['prof'],r['values']['aov']),(200,4,40,50))
  self.assertIsNone(r['values']['mar']);self.assertIsNone(r['values']['rep'])
  r=facts.aggregate_components([row(120,3,30),row(None,None,None)])
  self.assertIsNone(r['values']['rev']);self.assertIsNone(r['values']['ord'])

class ClosedMonthTests(unittest.TestCase):
 def test_month_rollover_uses_calendar_end_in_shanghai(self):
  from datetime import date
  for today,period,start,end in (
   (date(2026,12,1),'2026-11','2026-11-01','2026-11-30'),
   (date(2027,1,1),'2026-12','2026-12-01','2026-12-31'),
   (date(2024,3,1),'2024-02','2024-02-01','2024-02-29')):
   self.assertEqual(facts.closed_month_period(today,period),{
    'start':start,'end':end,'observed':int(end[-2:]),'month_days':int(end[-2:])})
  with self.assertRaisesRegex(ValueError,'month_not_closed'):
   facts.closed_month_period(date(2026,11,30),'2026-11')
  with self.assertRaisesRegex(ValueError,'month_not_closed'):
   facts.closed_month_period(date(2026,11,30),'2026-12')

 def test_month_uses_frozen_bindings_native_range_and_explicit_gaps(self):
  from datetime import datetime,timezone
  from unittest.mock import patch
  targets=json.loads((ROOT/'source/targets.json').read_text(encoding='utf8'))
  keys={'FC27','GTA_5_6','ODIN','COD_MW4'}
  targets['overview']['games']=[g for g in targets['overview']['games'] if g['profile'] in keys]
  targets['models']['ODIN']['components']=[]
  calls=[]
  def read(reader,profile,start,end,deadline,**kwargs):
   calls.append((profile,start,end))
   if profile=='COD_MW4':raise ValueError('source_denied')
   return {'period':{'start':start,'end':end},'values':dict.fromkeys(facts.METRICS,5),
           'sources':{},'freshness':'fresh','status':'available'}
  with patch.object(facts,'read_query',side_effect=read):
   result=facts.collect(datetime(2026,11,30,16,tzinfo=timezone.utc),targets,None,closed_month=True)
  self.assertCountEqual(calls,[(p,'2026-11-01','2026-11-30') for p in ('FC27','GTA5','GTA6','COD_MW4','MMOEXP')])
  self.assertEqual(result['contract'],'fs-management-monthly-review-v1')
  self.assertEqual(result['targetVersion'],facts.fingerprint(targets))
  self.assertEqual(result['status'],'partial')
  rows={p['profile']:p['month'] for p in result['projects']}
  self.assertEqual(rows['FC27']['values']['new'],5)
  self.assertEqual(rows['GTA_5_6']['values']['rev'],10)
  self.assertIsNone(rows['GTA_5_6']['values']['new'])
  self.assertEqual(rows['ODIN']['error'],'source_unbound')
  self.assertEqual(rows['COD_MW4']['error'],'source_denied')
  self.assertIsNone(rows['COD_MW4']['values']['rev'])

 def test_partial_secondary_retry_and_denial_drop_old_actuals(self):
  from datetime import datetime
  from unittest.mock import patch
  targets=json.loads((ROOT/'source/targets.json').read_text(encoding='utf8'))
  targets['overview']['games']=[g for g in targets['overview']['games'] if g['profile']=='FC27']
  now=datetime(2026,12,1,tzinfo=facts.SH)
  values=dict.fromkeys((*facts.METRICS,'paying'),10)
  fresh={'freshness':'fresh','status':'available','period':{'start':'2026-11-01','end':'2026-11-30'},'sources':{}}
  def read(first,prior=None):
   def source(reader,profile,*args,**kwargs):
    if profile=='MMOEXP':return dict(fresh,values=values)
    if isinstance(first,Exception):raise first
    return first
   with patch.object(facts,'read_query',side_effect=source) as query:
    res=facts.collect(now,targets,None,closed_month=True,prior_review=prior)
    return res,[c.args[1] for c in query.call_args_list]
  partial,_=read(dict(fresh,values=dict(values,paying=None)))
  self.assertEqual(partial['status'],'partial')
  final,calls=read(dict(fresh,values=values),partial)
  self.assertEqual(calls,['FC27']);self.assertEqual(final['status'],'available')
  for denial in (ValueError('source_denied'),PermissionError('denied')):
   denied,_=read(denial,partial)
   row=denied['projects'][0]['month']
   self.assertEqual(row['error'],'source_denied');self.assertIsNone(row['values']['rev'])
  denied_admin=dict(fresh,values={'rev':None,'mar':12},sources={'Admin':{'reviewExclusion':'source_denied'}})
  limited,_=read(denied_admin,partial)
  self.assertIsNone(limited['projects'][0]['month']['values']['rev'])
  self.assertEqual(limited['projects'][0]['month']['values']['mar'],12)
  self.assertTrue(facts.review_denied({'components':[denied_admin]}))

 def test_composite_and_zero_denominators_are_structurally_unavailable(self):
  model={'l1':[{'id':'new'}],'l2':[{'id':k} for k in ('aov','rep','paying','mar')],'components':['GTA5','GTA6']}
  required=facts.review_required(model)
  self.assertEqual(required,{'rev','ord','prof','aov'})
  row={'freshness':'fresh','values':dict(rev=0,ord=0,prof=None,aov=None),'components':[{'notApplicable':['prof']}]}
  self.assertTrue(facts.review_ready(row,required))
  row.pop('components')
  self.assertFalse(facts.review_ready(row,required))
  model['components']=['FC27'];required=facts.review_required(model)
  row.update(values=dict(row['values'],new=0,paying=0),notApplicable=['rep','mar','prof'])
  self.assertTrue(facts.review_ready(row,required))
  row['values']['paying']=None
  self.assertFalse(facts.review_ready(row,required))

class OtherGamesTests(unittest.TestCase):
 def test_exact_disjoint_totals_only(self):
  period={'start':'2026-11-01','end':'2026-11-14'}
  def row(game,rev,ord):
   return {'adminGame':game,'period':period,'values':{'rev':rev,'ord':ord}}
  platform=row('',100.15,10)
  cod=row('1335',30.12,3)
  gta={'components':[row('711',50.03,5),row('550',20,1)]}
  self.assertEqual(facts.other_games(platform,[cod,gta])['values'],{'rev':0,'ord':1})
  for invalid in ([cod,cod], [cod,row(None,12,2)], [cod,dict(cod,adminGame='1',period={})]):
   self.assertEqual(facts.other_games(platform,invalid)['status'],'unavailable')
  self.assertEqual(facts.other_games(platform,[cod,row('711',None,5)])['values'],{'rev':None,'ord':2})
  self.assertEqual(facts.other_games(platform,[row('711',101,11)])['status'],'unavailable')

class QueryRetryTests(unittest.TestCase):
 def reply(self):
  period={'start':'2026-11-01 00:00','end':'2026-11-09 00:00'}
  metric=lambda value,unit:{'status':'available','value':value,'unit':unit}
  admin={'status':'available','normalisedScope':'all-websites','period':period,
   'filters':{'site':'','date':list(period.values()),'pay_status':1,'order_status':''},
   'metrics':{'revenueUsd':metric(2831.95,'USD'),'orders':metric(82,'orders'),'newCustomers':metric(27,'people')}}
  order={'status':'available','normalisedScope':'all-websites','period':period,'currency':'USD','metrics':{'profitMarginPct':metric(25,'percent')}}
  return {'http_status':200,'body':{'status':'available','scopeContractId':'admin-paid-order-labelled-supplement-v3-scope-repeat',
   'query':{'profile':'WOW_FOREVER','start':'2026-11-01','end':'2026-11-08','timezone':'Asia/Shanghai','period':period},
   'sources':{'Admin':{'status':'available'},'Order':{'status':'available'}},
   'profile':{'key':'WOW_FOREVER','supplement':admin,'primary':order}}}
 def call(self,replies,deadline=12,required=('rev','ord','prof')):
  self.elapsed=0;self.calls=0;self.sleeps=[]
  sequence=iter(replies)
  def reader(path):
   self.calls+=1
   self.assertIn('profile=WOW_FOREVER',path)
   return next(sequence)
  def sleep(seconds):
   self.sleeps.append(seconds);self.elapsed+=seconds
  return facts.read_query(reader,'WOW_FOREVER','2026-11-01','2026-11-08',deadline,required=required,sleep=sleep,monotonic=lambda:self.elapsed)
 def test_contract_mismatch_recovers_with_real_projection(self):
  for kind in ('source','admin'):
   with self.subTest(kind=kind):
    bad=self.reply()
    if kind=='source':bad['body']['scopeContractId']='wrong'
    else:bad['body']['profile']['supplement']['filters']['site']='MMOEXP'
    row=self.call([bad,self.reply()])
    self.assertEqual((row['values']['rev'],row['values']['ord'],row['values']['new']),(2831.95,82,27))
    self.assertEqual(self.calls,2);self.assertEqual(self.sleeps,[5])
 def test_persistent_mismatch_preserves_error_and_bounds(self):
  for error in ('source_contract_mismatch','admin_all_sites_contract_mismatch'):
   for deadline,bound,count in ((12,12,3),(1000,100,20)):
    with self.subTest(error=error,deadline=deadline):
     bad=self.reply()
     if error=='source_contract_mismatch':bad['body']['scopeContractId']='wrong'
     else:bad['body']['profile']['supplement']['filters']['site']='MMOEXP'
     with self.assertRaisesRegex(ValueError,'^'+error+'$'):self.call([bad]*count,deadline)
     self.assertEqual(self.elapsed,bound);self.assertEqual(self.calls,count)
 def test_denied_is_immediate(self):
  for code in (401,403):
   with self.subTest(code=code):
    with self.assertRaisesRegex(ValueError,'^source_denied$'):self.call([{'http_status':code}])
    self.assertEqual(self.calls,1);self.assertEqual(self.sleeps,[])
 def test_closed_capture_checks_sources_independently(self):
  from copy import deepcopy
  raw=self.reply()['body'];admin=raw['profile']['supplement'];order=raw['profile']['primary']
  period={'start':'2026-11-01 00:00','end':'2026-12-01 00:00'}
  raw['query'].update(end='2026-11-30',period=period)
  admin.update(period=period,capturedAt='2026-12-01T01:00:00+08:00')
  admin['filters']['date']=list(period.values())
  admin['metrics']['payingCustomers']={'status':'available','value':56,'unit':'people'}
  order.update(period=period,capturedAt='2026-11-30T16:01:00Z',
               filters={'start_paytime':period['start'],'end_paytime':period['end']})
  def extract(reply):
   return facts.project_summary(reply,'WOW_FOREVER','2026-11-01','2026-11-30',closed_month=True)
  self.assertEqual(extract(raw)['values']['paying'],56)
  for reason,change in (
   ('native_period_mismatch',lambda a:a['filters'].update(date=['2026-11-30 00:00',period['end']])),
   ('capture_before_close_or_unknown',lambda a:a.update(capturedAt='2026-11-30T15:59:59Z')),
   ('capture_before_close_or_unknown',lambda a:a.update(capturedAt='2026-12-01T08:00:00')),
   ('source_watermark_before_close_or_unknown',lambda a:a.update(sourceDataAsOf='2026-11-28T14:00:00Z'))):
   broken=deepcopy(raw);change(broken['profile']['supplement'])
   row=extract(broken)
   self.assertIsNone(row['values']['rev']);self.assertIsNone(row['values']['prof'])
   self.assertEqual(row['values']['mar'],25);self.assertEqual(row['sources']['Admin']['reviewExclusion'],reason)
  broken=deepcopy(raw);broken['profile']['primary']['filters']['start_paytime']='2026-11-30 00:00'
  row=extract(broken)
  self.assertEqual(row['values']['rev'],2831.95);self.assertIsNone(row['values']['mar'])
  self.assertEqual(row['sources']['Order']['reviewExclusion'],'native_period_mismatch')
  raw['profile']['primary'].update(sourceContract='order-shipping-rs-v1',filters=dict(period))
  self.assertIsNone(facts.closed_source_error('Order',raw['profile']['primary'],{},period,'RS'))
 def test_unexpected_value_error_is_immediate(self):
  from unittest.mock import patch
  with patch.object(facts,'project_summary',side_effect=ValueError('invalid_metric')):
   with self.assertRaisesRegex(ValueError,'^invalid_metric$'):self.call([self.reply()])
  self.assertEqual(self.calls,1);self.assertEqual(self.sleeps,[])
 def test_pending_recovers(self):
  row=self.call([{'http_status':202},self.reply()])
  self.assertEqual(row['values']['ord'],82);self.assertEqual(self.calls,2)
 def test_valid_partial_survives_later_mismatch(self):
  partial=self.reply();partial['body']['profile']['primary']['status']='pending'
  bad=self.reply();bad['body']['scopeContractId']='wrong'
  row=self.call([partial,bad,bad])
  self.assertEqual(row['values']['rev'],2831.95);self.assertIsNone(row['values']['prof'])
  self.assertEqual(row['status'],'partial')

class ConfigPreservationTests(unittest.TestCase):
 def collect(self,components,**config):
  from datetime import datetime
  from unittest.mock import patch
  targets=json.loads((ROOT/'source/targets.json').read_text(encoding='utf8'))
  targets['overview']['games']=[g for g in targets['overview']['games'] if g['profile']=='WOW_FOREVER']
  targets['models']['WOW_FOREVER'].update(components=components,**config)
  self.row={'values':dict.fromkeys(facts.METRICS,10),'status':'available','freshness':'fresh','period':{'start':'2026-11-01','end':'2026-11-01'},'sources':{'Admin':{'status':'available'}},'notes':{'original':True}}
  with patch.object(facts,'read_query',return_value=self.row) as query:
   result=facts.collect(datetime(2026,11,2,tzinfo=facts.SH),targets,None)
  self.profiles=[call.args[1] for call in query.call_args_list]
  return result['projects'][0]
 def test_unbound_does_not_query_profile(self):
  result=self.collect([])
  self.assertEqual(result['month']['error'],'source_unbound')
  self.assertNotIn('WOW_FOREVER',self.profiles)
 def test_self_binding_reads_source_without_recursion(self):
  result=self.collect(['WOW_FOREVER'])
  self.assertIs(result['month'],self.row)
  self.assertIn('WOW_FOREVER',self.profiles)
 def test_single_source_preserves_original_fields(self):
  result=self.collect(['GTA5'])
  self.assertIs(result['month'],self.row)
  self.assertNotIn('WOW_FOREVER',self.profiles)
 def test_binding_key_and_disabled_forecast(self):
  result=self.collect(['GTA5'],bindingKey='binding-test',forecast_enabled=False)
  self.assertEqual(result['bindingKey'],'binding-test')
  self.assertTrue(all(value is None for value in result['forecast'].values()))

if __name__=='__main__':unittest.main()
