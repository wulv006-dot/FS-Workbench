"""Offline closed FC detail replay through the timer, preheat and authenticated home reader."""
from datetime import datetime, timedelta
from contextlib import ExitStack, contextmanager
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from test_home_closed_store import BJ, FCDetails, publish, read, signature
from home_closed import PROFILES
from home_source import Inputs
from home_worker import run
from test_fc_dashboard import CFG, dataset, order, ship
from test_fc_detail import raw


def module(file):
    spec = importlib.util.spec_from_file_location(file.stem, file)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


class ClosedFixture(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = self.root/'fc-home'
        self.directory.mkdir()
        self.at = datetime(2026, 10, 31, 12, 26, tzinfo=BJ)
        self.revision = signature(CFG)
        self.inputs = Inputs(self.directory, self.revision)
        self.source = Mock()
        self.source.summary.return_value = {'query': {'period': {'end': '2026-10-31 12:26'}}}
        self.archive = Mock()
        self.archive.get.return_value = None
        self.definitions = {p:(p, p, 1, 1, 'sports') for p in PROFILES}

    def seed(self, pay, trade, conflict=True):
        self.pay, self.trade = pay, trade
        for day in range(1, 32):
            start = self.at.replace(day=day, hour=0, minute=0)
            stop = self.at if day == 31 else start+timedelta(days=1)
            self.inputs.update(start.date().isoformat(), stop.strftime('%Y-%m-%d %H:%M'), self.at,
                               lambda span:self.chunk(span, conflict))
        self.source.capture.side_effect = self.chunk

    def chunk(self, span, conflict=False):
        day = int(span['start'][8:10])
        pay = order(7, paytime=f'2026-10-{self.pay:02d} 09:00:00')
        rows = [pay] if day == self.pay else []
        shipped = [ship(17, sale='120', cost='79', sn='TEST7', at=f'2026-10-{self.trade:02d} 14:00:00')
                   ] if day == self.trade else []
        lookup = dict(pay, platform='XBOX' if conflict else 'PC')
        ds = dataset(rows, shipped)
        ds.update(shipping_orders=[lookup] if shipped else [], snapshot_id=f'fc-detail-{day}r{int(conflict)}',
                  as_of=(self.at+timedelta(minutes=0 if conflict else 1)).isoformat())
        ds['coverage'].update(period=span, paid_complete=True, missing_payment_time=0, missing_days=[])
        ds['shipping_coverage'].update(period=span, native_summary_reconciled=True,
              native_shipping_sales_cny=120 if shipped else 0, native_cost_cny=79 if shipped else 0,
              native_transactions=len(shipped), detail_shipping_rows=len(shipped))
        return ds

    def worker(self):
        with patch('home_worker.datetime',wraps=datetime) as clock:
            clock.now.return_value = self.at
            return run(self.directory, CFG, self.source, Mock(), self.at, lambda:None,
                       on_repaired=lambda:publish(self.root,None,CFG,None,self.at,Mock(),lambda:None))

    def preheat(self):
        publish(self.root, self.definitions, CFG, self.archive, self.at, Mock(), lambda:None)

    def home(self, period):
        q = dict(mode=['fc-detail'], profile=['FC27'], home=[period], part=['detail'], anchor=['2026-10-31'])
        with patch('home_closed_store.datetime',wraps=datetime) as clock:
            clock.now.return_value = self.at
            pool = Mock()
            result = FCDetails(pool,self.root/'fc-detail',config=CFG).get(q)
            pool.submit.assert_not_called()
            return result


class DayRepairTests(ClosedFixture):

    def test_one_day_repair(self):
        self.assert_repair(25, 25)

    def test_two_day_repair(self):
        self.assert_repair(25, 28)

    def capture_through_reader(self, span):
        """Exercise the installed reader and count its offline Admin and Order requests."""
        from fc_dashboard import collect_shipping
        from fc_detail_reader import collect
        from test_fc_dashboard import markup
        from test_home_snapshot import SOURCE

        paid = raw(7, site={'full_title':'www.mmoexp.com'}, content=markup('Coins'),
                   paytime=f'2026-10-{self.pay:02d} 09:00:00')
        def admin(path):
            self.requests.append(('Admin', span['start'][:10]))
            if 'siteList' in path:
                value = {'list':[{'id':266}]}
            elif 'categorySelect' in path:
                value = {'list':[{'id':1,'pid':0,'name':'Coins'}]}
            elif 'productSalesByEs' in path:
                value = {'total':1,'list':[{'pid':'1','gid':1327,'goods':{'id':'1','cid':'1'},'cid':'1'}]}
            else:
                params = parse_qs(urlsplit(path).query)
                filters = {v[0]:params[k.replace('[field]', '[val]')][0] for k,v in params.items() if '[field]' in k}
                rows = [dict(paid)] if 'order_no' in filters or (
                    'paytime' in filters and filters['paytime'].startswith(paid['paytime'][:10])) else []
                value = {'total':len(rows),'list':rows}
            return 200,json.dumps({'code':1,'data':value})

        def shipping(period):
            has_trade = int(period['start'][8:10]) == self.trade
            def page(path, timeout):
                self.requests.append(('Order detail page', period['start'][:10]))
                cells = ['', '17','订单发货','www.mmoexp.com','TEST7',f'2026-10-{self.trade} 14:00:00',
                         'FC27','1','','79','79','120','','','','','','','']
                row = '<tr>'+''.join(f'<td>{c}</td>' for c in cells)+'</tr>' if has_trade else ''
                body = '<table class="table-list"><thead><tr><th>商户订单号</th></tr></thead><tbody>'+row+'</tbody></table>'
                return path, body.encode()
            def totals(path, **params):
                self.requests.append(('Order native totals', period['start'][:10]))
                form = ''.join(f'<input name="{k}" value="{v}">' for k,v in params.items())
                headings = ('游戏','￥销售总额','￥采购总额','利润率','订单总数','交易总数')
                values = ('1322 | FC 27',120*has_trade,79*has_trade,'34%',int(has_trade),int(has_trade))
                return 200,(f'<form action="{path}">{form}</form><table><thead><tr>'
                            + ''.join(f'<th>{h}</th>' for h in headings)+'</tr></thead><tbody><tr>'
                            + ''.join(f'<td>{v}</td>' for v in values)+'</tr></tbody></table>')
            with patch.object(sys, 'path', [str(SOURCE.parents[3]/'order_global_session_20261021'),*sys.path]):
                from order_http import OrderHTTP
                with patch.object(OrderHTTP,'from_order_session',return_value=OrderHTTP(page)):
                    return collect_shipping(Mock(get_order=totals), period)
        with patch('fc_detail_reader.datetime',wraps=datetime) as clock:
            clock.now.return_value = self.at+timedelta(minutes=1)
            return collect(admin, {'period':span}, CFG, shipping_reader=shipping, include_current_backlog=False)

    def assert_repair(self, pay, trade):
        self.seed(pay, trade)
        self.requests = []
        self.source.capture.side_effect = self.capture_through_reader
        self.source.capture.reset_mock()
        self.preheat()
        for p in ('week', 'month-closed'):
            self.assertNotEqual(self.home(p)[1]['status'], 'available')
        started = perf_counter()
        self.worker()
        elapsed = perf_counter()-started
        spans = [call.args[0] for call in self.source.capture.call_args_list]
        expected = sorted({pay, trade})
        self.assertEqual(spans, [dict(start=f'2026-10-{d} 00:00', end=f'2026-10-{d+1} 00:00')
                                 for d in expected])
        self.assertEqual({d for _,d in self.requests}, {f'2026-10-{d}' for d in expected})
        self.assertEqual(len(self.requests), 17 if pay==trade else 36)
        print(f'FC offline repair days={len(expected)} requests={len(self.requests)} seconds={elapsed:.3f}')
        for p, count in [('week', 7), ('month-closed', 30)]:
            code, reply = self.home(p)
            self.assertEqual((code, reply['status']), (200, 'available'))
            all_view = reply['data']['all']
            self.assertEqual([(c['start'],c['end']) for c in all_view['inputCoverage']],
                             [(f'2026-10-{d:02} 00:00',f'2026-10-{d+1:02} 00:00') for d in range(31-count,31)])
            totals = all_view['fc_dashboard']['totals']
            self.assertEqual([totals[k] for k in ('orders','revenue_usd','shipping_rows','shipping_sales_cny',
                                                  'cost_cny','gross_profit_cny')], [1,20,1,120,79,41])
            self.assertEqual(reply['data']['PC']['fc_dashboard']['platform_shipping']['assigned_gross_profit_cny'], 41)
        for day in range(1,31):
            part, = self.inputs.pieces(f'2026-10-{day:02}', f'2026-10-{day:02}')
            proof = part['shipping_coverage']
            self.assertEqual((len(part['orders']), proof['native_transactions'], proof['native_shipping_sales_cny'],
                              proof['native_cost_cny']), (int(day==pay), int(day==trade), 120*(day==trade),79*(day==trade)))

    def test_conflict_across_week_boundary_withholds_both_until_repaired(self):
        self.seed(8, 28)
        self.preheat()
        self.assertEqual(self.home('week')[1]['status'], 'not_ready')
        self.worker()
        self.preheat()
        self.assertEqual(self.home('week')[1]['data']['PC']['fc_dashboard']['totals']['gross_profit_cny'], 41)
        self.assertEqual(self.source.capture.call_count, 2)

    def test_denial_on_second_date_withdraws_all_detail_without_a_partial_commit(self):
        self.seed(25, 28)
        before = self.inputs.pieces('2026-10-25','2026-10-28')
        def denied(span):
            if span['start'].startswith('2026-10-28'):
                raise PermissionError('order_login_lost')
            return self.chunk(span)
        self.source.capture.side_effect = denied
        self.worker()
        self.preheat()
        self.assertEqual(self.inputs.pieces('2026-10-25','2026-10-28'), before)
        for period in ('week', 'month-closed', 'month'):
            self.assertEqual(self.home(period)[0], 403)
        self.assertEqual(self.source.capture.call_count, 2)

    def test_legacy_week_authorization_recovery_keeps_unresolved_move_withdrawn(self):
        from home_worker import Publications
        from home_snapshot import selector
        self.seed(25,28,conflict=False)
        def absent(span):
            ds = self.chunk(span)
            ds['shipping'], ds['shipping_orders'] = [], []
            ds['shipping_coverage'].update(native_transactions=0,detail_shipping_rows=0,
                                          native_shipping_sales_cny=0,native_cost_cny=0)
            return ds
        self.inputs.update('2026-10-28','2026-10-29 00:00',self.at,absent)
        Publications(self.directory).deny([selector('week','detail',self.at,self.revision)],self.at)
        self.source.capture.side_effect = absent
        self.worker()
        self.assertEqual(self.home('week')[0],403)

    def test_failed_repairs_keep_prior_partitions(self):
        self.seed(25, 28)
        before = self.inputs.pieces('2026-10-25','2026-10-28')
        for failure in ('timeout','sale','cost','count','lost_delivery','lost_membership','still_conflicting'):
            with self.subTest(failure=failure):
                def invalid(span):
                    ds = self.chunk(span, conflict=failure=='still_conflicting')
                    if span['start'].startswith('2026-10-28'):
                        if failure=='timeout':
                            raise TimeoutError('offline')
                        if failure=='lost_delivery':
                            ds['shipping'] = []
                            ds['shipping_coverage'].update(native_shipping_sales_cny=0,native_cost_cny=0,
                                                           detail_shipping_rows=0,native_transactions=0)
                        if failure=='lost_membership':
                            ds['shipping_orders'] = []
                            ds['shipping_coverage'].update(status='partial',membership_failures=1)
                        if failure in ('sale','cost','count'):
                            field = dict(sale='native_shipping_sales_cny',cost='native_cost_cny',count='native_transactions')[failure]
                            ds['shipping_coverage'][field] += 1
                    return ds
                self.source.capture.side_effect = invalid
                self.source.capture.reset_mock()
                self.worker()
                self.preheat()
                self.assertEqual(self.source.capture.call_count, 2)
                self.assertEqual(self.inputs.pieces('2026-10-25','2026-10-28'), before)
                for period in ('week', 'month-closed'):
                    status, reply = self.home(period)
                    self.assertEqual((status,reply['status']), (200,'not_ready'))

    def test_clean_month_reuses_every_day_and_does_not_open_a_source(self):
        self.seed(25, 28, conflict=False)
        from fc_detail import atomic
        from home_closed import day_span, detail_key
        day = '2026-10-28'
        latest = self.chunk(day_span(day))
        latest.update(snapshot_id='fc-detail-separate-read',as_of=(self.at+timedelta(hours=2)).isoformat())
        atomic(self.root/'fc-detail'/(detail_key(day,day,CFG)+'.json'), latest)
        started = perf_counter()
        self.preheat()
        code, reply = self.home('month-closed')
        self.assertLess(perf_counter()-started,60)
        self.assertEqual((code,reply['status']), (200,'available'))
        self.assertEqual(len(reply['data']['all']['inputCoverage']), 30)
        self.source.capture.assert_not_called()
        self.source.summary.assert_not_called()

    def test_newer_native_id_that_disappears_on_recheck_stays_pending(self):
        from fc_detail import atomic
        from home_closed import day_span, detail_key
        self.seed(25,28,conflict=False)
        day = '2026-10-28'
        native = self.chunk(day_span(day))
        native['shipping'].append(ship(18,sale='10',cost='7',sn='TEST7',at=day+' 16:00:00'))
        native['shipping_coverage'].update(detail_shipping_rows=2,native_transactions=2,
                                          native_shipping_sales_cny=130,native_cost_cny=86)
        native['as_of'] = (self.at+timedelta(minutes=2)).isoformat()
        atomic(self.root/'fc-detail'/(detail_key(day,day,CFG)+'.json'),native)
        self.source.capture.side_effect = lambda span:dict(self.chunk(span),as_of=(self.at+timedelta(minutes=3)).isoformat())
        self.worker()
        self.preheat()
        self.assertEqual(self.source.capture.call_count,1)
        self.assertEqual(self.home('week')[1]['status'],'not_ready')
        self.assertEqual(self.home('month-closed')[1]['status'],'not_ready')

    def test_thirty_signed_days_project_three_thousand_rows_within_one_minute(self):
        from home_closed import day_span
        for day in range(1,31):
            label = f'2026-10-{day:02}'
            span = day_span(label)
            rows = [order(day*1000+i,paytime=label+' 09:00:00') for i in range(100)]
            lines = [ship(day*1000+i,sale='120',cost='79',sn=row['id'],at=label+' 14:00:00')
                     for i,row in enumerate(rows)]
            data = dataset(rows,lines)
            data['coverage'].update(period=span,paid_complete=True,missing_days=[],missing_payment_time=0)
            data['shipping_coverage'].update(period=span,native_summary_reconciled=True,native_transactions=100,
                    detail_shipping_rows=100,native_shipping_sales_cny=12000,native_cost_cny=7900)
            self.inputs.update(label,span['end'],self.at,lambda _:data)
        started = perf_counter()
        self.preheat()
        view = self.home('month-closed')[1]['data']['all']
        elapsed = perf_counter()-started
        self.assertLess(elapsed,60)
        totals = view['fc_dashboard']['totals']
        self.assertEqual((len(view['inputCoverage']),totals['orders'],totals['shipping_rows'],
                          totals['gross_profit_cny']), (30,3000,3000,123000))
        self.assertEqual([r['gross_profit_cny'] for r in view['fc_dashboard']['trend']], [4100]*30)
        self.source.capture.assert_not_called()
        self.source.summary.assert_not_called()
        print(f'FC offline clean month days=30 paid=3000 deliveries=3000 requests=0 seconds={elapsed:.3f}')

    def test_disappearance_on_rotating_closed_reread_waits_for_the_other_native_day(self):
        self.seed(25,28, conflict=False)
        def moved(span):
            ds = self.chunk(span)
            new_day = int(span['start'][8:10]) == 29
            ds['shipping'] = [ship(17,sale='120',cost='79',sn='TEST7',at='2026-10-29 14:00:00')] if new_day else []
            ds['shipping_orders'] = [order(7,paytime='2026-10-25 09:00:00')] if new_day else []
            ds['shipping_coverage'].update(native_transactions=int(new_day),detail_shipping_rows=int(new_day),
                                          native_shipping_sales_cny=120*new_day,native_cost_cny=79*new_day)
            return ds
        self.inputs.update('2026-10-28','2026-10-29 00:00',self.at,moved)
        self.preheat()
        for p in ('week','month-closed'):
            self.assertEqual(self.home(p)[1]['status'],'not_ready')
        self.source.capture.side_effect = moved
        self.worker()
        self.source.capture.assert_not_called()
        self.inputs.update('2026-10-29','2026-10-30 00:00',self.at,moved)
        self.worker()
        self.preheat()
        self.assertEqual([c.args[0]['start'] for c in self.source.capture.call_args_list],
                         ['2026-10-28 00:00','2026-10-29 00:00'])
        for p in ('week','month-closed'):
            self.assertEqual(self.home(p)[1]['data']['all']['fc_dashboard']['totals']['gross_profit_cny'],41)


class ReceiptMigrationTests(unittest.TestCase):
    def test_database_witness_without_a_receipt_file_and_unreviewed_receipt_revision(self):
        from fc_detail import atomic
        from home_closed_store import source_receipts
        from home_snapshot import selector
        from home_worker import Publications
        from test_home_snapshot import SOURCE

        migrate = module(SOURCE.parent/'home-deploy'/'closed_day_migration.py')
        at = datetime(2026,10,30,12,26,tzinfo=BJ)
        ids = [('old','old-closed'),('new','new-closed')]
        with TemporaryDirectory() as tmp, patch.object(migrate,'revisions',return_value=(CFG,ids)):
            root, candidate = (Path(tmp)/p for p in ('source','candidate'))
            store = Publications(root/'fc-home')
            keys = [selector(p,part,at,'old') for p,part in
                    [('yesterday','main'),('today','detail'),('month','goal')]]
            store.deny(keys,at,'order_login_lost')
            path, _, effective = source_receipts(root,'old')
            self.assertFalse(path.exists())
            self.assertEqual(set(effective['sources']),{'main','detail','goal'})
            report = migrate.stage(root,candidate/'fc-home',None,None)
            self.assertEqual(report['receipts'],1)
            self.assertEqual(source_receipts(candidate,'new')[1],dict(revision='new',sources=effective['sources']))
            self.assertFalse(path.exists())
            atomic(path,dict(revision='unknown',sources=effective['sources']))
            with self.assertRaisesRegex(ValueError,'source_receipt_revision_mismatch'):
                migrate.stage(root,Path(tmp)/'bad',None,None)

    def test_cross_date_withdrawals_and_recovery_survive_migration_retention_and_rollback(self):
        import sqlite3
        from contextlib import closing
        from fc_detail import atomic
        from home_closed_store import location, projection_revision, source_receipts
        from home_snapshot import selector
        from home_worker import Publications
        from test_home_snapshot import SOURCE

        migrate = module(SOURCE.parent/'home-deploy'/'closed_day_migration.py')
        anchor = datetime(2026,10,30,12,26,tzinfo=BJ)
        oldest = anchor-timedelta(days=20)
        newer = anchor-timedelta(days=7)
        next_day = anchor+timedelta(days=1)
        old, new = 'old-native', 'reviewed-native'
        ids = [(r,projection_revision(r)) for r in (old,new)]
        parts = ('main','detail','goal')
        witness = dict(main='yesterday',detail='today',goal='month')
        selectors = dict(main=('D4','summary'),detail=('FC27','detail'),goal=('FC27','summary'))

        def read_all(root, revision, when):
            return {key:read(root,dict(mode=['fc-detail'],profile=[profile],part=[part],home=['yesterday'],
                                       anchor=[when.date().isoformat()]),revision,when)
                    for key,(profile,part) in selectors.items()}

        # The manifest transition itself is exercised with original release bytes in MigrationTests.
        with TemporaryDirectory() as tmp, patch.object(migrate,'revisions',return_value=(CFG,ids)):
            for index, disk_only in enumerate(parts):
                db_only, recovered = parts[(index+1)%3], parts[(index+2)%3]
                with self.subTest(disk_only=disk_only,db_only=db_only,recovered=recovered):
                    directory = Path(tmp)/disk_only
                    source, candidate, restored = (directory/n for n in ('source','candidate','restored'))
                    store = Publications(source/'fc-home')
                    for name in (disk_only,recovered):
                        store.deny([selector(witness[name],name,oldest,old)],oldest,'order_login_lost')
                    # Persist the old source-wide withdrawals through the original writer.
                    with patch('home_closed_store.signature',return_value=old), patch('home_closed_store.build_cells',return_value=[]):
                        publish(source,{},CFG,None,oldest,Mock(),lambda:None)
                    receipt_path = source/'fc-home/closed/source-receipts.json'
                    original_receipt = receipt_path.read_bytes()
                    store.publish(selector(witness[recovered],recovered,newer,old),{'authorized':True},newer)
                    store.deny([selector(witness[db_only],db_only,newer,old)],newer,'denied')
                    with closing(sqlite3.connect(store.path)) as db:
                        self.assertEqual(db.execute('SELECT COUNT(*) FROM snapshots').fetchone()[0],2)
                    for profile,part in selectors.values():
                        packet = dict(profile=profile,period='yesterday',part=part,anchor=anchor.date().isoformat(),
                                      publishedAt=anchor.isoformat(),revision=ids[0][1],sourceVersion='fixture-original-id',
                                      data={'fixture':'last published projection'},failure='home_closed_archive_missing')
                        atomic(location(source,profile,'yesterday',part),packet)
                    before = read_all(source,old,next_day)
                    self.assertEqual(before[disk_only],(403,dict(status='denied',reason='order_login_lost')))
                    self.assertEqual(before[db_only],(403,dict(status='denied',reason='denied')))
                    self.assertEqual((before[recovered][0],before[recovered][1]['status'],
                                      before[recovered][1]['retained'],before[recovered][1]['stale']),
                                     (200,'available',True,True))
                    self.assertEqual(before[recovered][1]['publishedAt'],anchor.isoformat())
                    self.assertEqual(before[recovered][1]['sourceVersion'],'fixture-original-id')
                    facts = source_receipts(source,old)[2]['sources']
                    migrate.stage(source,candidate/'fc-home',None,None)
                    self.assertEqual(read_all(candidate,new,next_day),before)
                    staged = json.loads((candidate/'fc-home/closed/source-receipts.json').read_bytes())
                    self.assertEqual(receipt_path.read_bytes(),original_receipt)
                    self.assertEqual(read_all(source,old,next_day),before)

                    # A non-witness publication runs ordinary nine-day SQLite retention.
                    # The old packet is still within retention when these later witnesses expire.
                    expired = newer+timedelta(days=12)
                    Publications(candidate/'fc-home').publish(selector('week','main',expired,new),{},expired)
                    later = read_all(candidate,new,expired)
                    self.assertEqual((later[disk_only],later[db_only]),(before[disk_only],before[db_only]))
                    self.assertEqual((later[recovered][0],later[recovered][1]['status']), (200,'available'))
                    expired_packet = read_all(candidate,new,anchor+timedelta(days=10))
                    self.assertEqual(expired_packet[recovered][1]['status'],'not_ready')
                    self.assertEqual(expired_packet[db_only],before[db_only])
                    self.assertEqual(staged,dict(revision=new,sources=facts))
                    migrate.stage(candidate,restored/'fc-home',None,None,rollback=True)
                    self.assertEqual(read_all(restored,old,expired),later)
                    self.assertEqual(source_receipts(restored,old)[2]['sources'],facts)


class MigrationTests(ClosedFixture):
    def test_reviewed_signature_transition_preserves_old_keys_denials_and_inflight_ids(self):
        import home_closed_store
        import home_snapshot
        from home_worker import Publications
        from test_home_snapshot import SOURCE
        migrate = module(SOURCE.parent/'home-deploy'/'closed_day_migration.py')
        before, after = self.root/'old-runtime', self.root/'new-runtime'
        before.mkdir()
        after.mkdir()
        repo = SOURCE.parents[3]
        external = {'channel_cost_source.py','collector.py','primary_fields.py'}
        for name in (*migrate.NATIVE,*migrate.CLOSED,'fc_detail_config.json','fc_detail.py'):
            current = SOURCE/name
            if name == 'fc_detail_config.json':
                raw_bytes = json.dumps(CFG).encode()
            else:
                raw_bytes = current.read_bytes().replace(b'\r\n',b'\n') if current.exists() else b'# frozen support input\n'
            (after/name).write_bytes(raw_bytes)
            old = subprocess.check_output(['git','-c','safe.directory='+repo.as_posix(),'show',
                '78bd12692cfbb41484ed0db9ed12aad0b8c115a4:'+(SOURCE/name).relative_to(repo).as_posix()],
                cwd=repo) if name in migrate.REVIEWED else raw_bytes
            (before/name).write_bytes(old)
        @contextmanager
        def runtime(folder):
            with ExitStack() as stack:
                stack.enter_context(patch.object(home_snapshot,'__file__',str(folder/'home_snapshot.py')))
                stack.enter_context(patch.object(home_closed_store,'__file__',str(folder/'home_closed_store.py')))
                stack.enter_context(patch.object(home_snapshot,'Path',
                    side_effect=lambda p:folder/Path(p).name if Path(p).name in external else Path(p)))
                yield
        def all_reads(root, rev):
            keys = {'detail':('today','month','yesterday','week','month-closed'),
                    'main':('yesterday','week','month'),'goal':('month',)}
            return {(period,part):read(root,dict(mode=['fc-detail'],profile=['FC27'],home=[period],part=[part],
                        anchor=['2026-10-31']),rev,self.at) for part,periods in keys.items() for period in periods}

        old_home, old_source = module(before/'home_worker.py'), module(before/'home_source.py')
        old_closed = module(before/'home_closed.py')
        with runtime(before), patch.dict(sys.modules,home_source=old_source), patch.object(
                home_closed_store,'build_cells',old_closed.build_cells):
            old_id = signature(CFG)
            self.inputs = old_source.Inputs(self.directory,old_id)
            self.seed(25,28,conflict=False)
            old_home.run(self.directory,CFG,self.source,Mock(),self.at,lambda:None)
            self.preheat()
            original = all_reads(self.root,old_id)
            self.assertTrue(all(status==200 and r['status']=='available' for status,r in original.values()))
            self.assertEqual(len(self.inputs.watermarks()),31)
        # The original admitted FC range is completed by its own reader before cutover.
        old_detail = module(before/'fc_detail.py')
        params = dict(mode=['fc-detail'],profile=['FC27'],start=['2026-10-28'],end=['2026-10-28'])
        pool = Mock()
        # A separate range filename also proves that the home staging does not rewrite FC range receipts.
        old_service = old_detail.FCDetails(pool,self.root/'fc-detail',reader=lambda q,c:self.chunk(q['period']),config=CFG)
        self.assertEqual(old_service.get(params)[0],202)
        callback,key,q = pool.submit.call_args.args
        callback(key,q)
        pinned = self.chunk(q['period'])['snapshot_id']
        export = {**params,'snapshot_id':[pinned],'format':['csv']}
        original_range = old_service.get(export)
        self.assertEqual(original_range[0],200)
        Publications(self.directory).deny([home_snapshot.selector('month','goal',self.at,old_id)],
                                          self.at,'order_login_lost')
        with runtime(before):
            original = all_reads(self.root,old_id)
            self.assertEqual(original['month','goal'],(403,{'status':'denied','reason':'order_login_lost'}))
            self.assertEqual(sum(status==200 and r['status']=='available' for status,r in original.values()),8)
            goal_witness = home_closed_store.source_receipts(self.root,old_id)[2]['sources']['goal']
        dest_tmp = TemporaryDirectory()
        self.addCleanup(dest_tmp.cleanup)
        new_root = Path(dest_tmp.name)/'candidate'
        staged = new_root/'fc-home'
        report = migrate.stage(self.root,staged,before,after)
        self.assertEqual((report['days'],report['withheld'],report['snapshots'],report['packets']), (31,0,7,3))
        with runtime(after):
            new_id = signature(CFG)
            self.assertEqual((report['sourceRevision'],report['targetRevision']),(old_id,new_id))
            self.assertNotEqual(new_id,old_id)
            self.assertEqual(report['targetClosed'],home_closed_store.projection_revision(new_id))
            self.assertEqual(all_reads(new_root,new_id),original)
            self.assertEqual(home_closed_store.source_receipts(new_root,new_id)[1]['sources']['goal'],goal_witness)
            # First update with the new revision keeps the old rows and resumes today's cutoff.
            calls = []
            next_at = self.at+timedelta(hours=1)
            new_inputs = Inputs(staged,new_id)
            new_inputs.update('2026-10-31','2026-10-31 13:26',next_at,
                              lambda span:(calls.append(span),self.chunk(span))[1])
            self.assertEqual(calls,[{'start':'2026-10-31 12:26','end':'2026-10-31 13:26'}])
            self.assertEqual(Inputs(staged,old_id).watermarks(),self.inputs.watermarks())
            self.assertEqual(new_inputs.pieces('2026-10-01','2026-10-30'),self.inputs.pieces('2026-10-01','2026-10-30'))
            new_service = module(after/'fc_detail.py').FCDetails(pool,self.root/'fc-detail',config=CFG)
            self.assertEqual(new_service.get(export),original_range)
            pool.submit.assert_called_once()
            keys = [home_snapshot.selector(p,'detail',self.at,new_id) for p in ('today','month','week')]
            Publications(staged).deny(keys,self.at,'order_login_lost')
        restored = Path(dest_tmp.name)/'restored'
        migrate.stage(new_root,restored/'fc-home',before,after,rollback=True)
        with runtime(before):
            got = all_reads(restored,old_id)
            self.assertTrue(all(status==403 for (period,part),(status,_) in got.items() if part=='detail'))
            self.assertEqual(got['month','goal'], original['month','goal'])
            self.assertEqual(got['month','main'], original['month','main'])
        (after/'fc_detail_reader.py').write_bytes(b'other reader')
        with self.assertRaisesRegex(ValueError,'incompatible_input'):
            migrate.stage(self.root,Path(dest_tmp.name)/'bad',before,after)
