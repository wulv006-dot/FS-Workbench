import importlib.util,json,sys,tempfile,unittest,hashlib
from pathlib import Path

SOURCE=Path(__file__).parent/'source'
sys.path[:0]=[str(SOURCE/'hermes'),str(SOURCE),str(Path(__file__).parent/'fixtures')]
from coupon_channels import classify,retained,mapping
from price_ending import package_ending
import es_order_structure as es


class BaselineTests(unittest.TestCase):
    def test_mapping_source(self):
        codes,version=mapping()
        self.assertEqual(len(codes),373)
        self.assertEqual(classify({'折扣码':' TOMYJOHN '})[:2],('分销','matched'))
        self.assertEqual(classify({'折扣码':'tomyjohn'})[:2],('有码未映射','unmatched'))
        self.assertEqual(classify({'折扣码':''})[:2],('无码','no_code'))
        self.assertEqual(classify({'_has_discount_code':False})[:2],('码字段未保留','not_retained'))
        self.assertEqual(classify({'_coupon_mapping_version':'old'})[:2],('码字段未保留','not_retained'))

    def test_private_classification_drops_codes(self):
        row={v:'' for v in es.COLUMNS.values()}
        row.update({'订单号':'D_SYNTHETIC','折扣码':'TOMYJOHN','付款时间':'2026/10/20 12:00:00','游戏':'FC 27','订单状态':'已完成','是否新客户':'否','折扣金额':'0','订单金额（美元）':'10','订单来源':'original-source'})
        dataset=es.make_dataset([row,row],['a'*64],0,1,0)
        safe=dataset['rows'][0]
        self.assertNotIn('折扣码',safe)
        self.assertNotIn('TOMYJOHN',json.dumps(dataset))
        self.assertEqual(safe['订单来源'],'original-source')
        self.assertEqual(classify(safe)[:2],('分销','matched'))
        args=dict(profile='FC27',start='2026-10-20',end='2026-10-20',group_by='discount_channel')
        value=es.aggregate_rows(dataset['rows'],dataset['hashes'],0,args,1,0)
        self.assertEqual(value['discount_totals']['orders'],1)
        self.assertEqual(value['discount_totals']['discount_amount_usd'],'0')
        self.assertEqual(value['groups'][0]['label'],'分销')
        self.assertFalse(value['quality']['coupon_channel_is_site'])
        self.assertEqual(value['quality']['coupon_coverage']['matched'],1)
        self.assertNotIn('TOMYJOHN',json.dumps(value))

    def test_raw_and_private_projection_agree(self):
        rows=[]
        for i,(code,discount) in enumerate([('22cor','1'),('','0'),('not-a-mapped-code',''),('1','-2')]):
            row={v:'' for v in es.COLUMNS.values()}
            row.update({'订单号':str(i),'付款时间':'2026/10/20 12:00:00','游戏':'FC 27','折扣码':code,'折扣金额':discount,'订单金额（美元）':'10','订单状态':'已完成'})
            rows.append(row)
        args=dict(profile='FC27',start='2026-10-20',end='2026-10-20',group_by='discount_channel')
        private=es.make_dataset(rows,['b'*64],0,1,0)
        a=es.aggregate_rows(rows,['b'*64],0,args,1,0)
        b=es.aggregate_rows(private['rows'],['b'*64],0,args,1,0)
        self.assertEqual(a['groups'],b['groups'])
        self.assertEqual(a['discount_totals']['discount_amount_usd'],'-1')
        self.assertEqual(a['discount_totals']['unknown_discount_orders'],1)
        self.assertEqual(sum(g['orders'] for g in a['groups']),4)

    def test_channel_query_reads_original_archive_without_network(self):
        from unittest.mock import patch
        row={v:'' for v in es.COLUMNS.values()}
        row.update({'订单号':'test-order','付款时间':'2026/10/20 12:00:00','游戏':'FC 27','折扣码':'22cor','折扣金额':'1','订单金额（美元）':'10'})
        dataset=es.make_dataset([row],['d'*64],0,1,0)
        dataset['captured_at']='2026-10-20T23:00:00+00:00'
        query=dict(profile='FC27',start='2026-10-20',end='2026-10-20',group_by='discount_channel')
        with patch.object(es,'archived_dataset',return_value=dataset),patch.object(es,'_server_bundle',side_effect=AssertionError('network source must not run')):
            result=es.server_bundle(query)
        self.assertEqual(result['snapshots'][0]['value']['groups'][0]['label'],'KOL')
        self.assertEqual(result['snapshots'][0]['value']['captured_at'],dataset['captured_at'])
        self.assertIn('aggregated_at',result['snapshots'][0]['value']['quality'])
        with patch.object(es,'archived_dataset',return_value=dict(dataset,captured_at=None)):
            self.assertIsNone(es.server_bundle(query)['snapshots'][0]['value']['captured_at'])
        with patch.object(es,'archived_dataset',return_value=None),patch.object(es,'_server_bundle',side_effect=AssertionError('network source must not run')):
            self.assertEqual(es.server_bundle(query)['reason'],'coupon_period_export_unavailable')

    def test_exact_navigation_change_keeps_auth_and_old_assets(self):
        from unittest.mock import patch
        sys.path.insert(0,str(Path(__file__).parent/'deploy'))
        import navigation_patch as nav
        routes={'/dashboard/data-tools/index.html':'workspace-native-20261006-afff372192a3/tools-index.html','/dashboard/data-tools/page.js':'workspace-native-20261006-afff372192a3/page.js','/dashboard/fs-home/hermes/customer-tracking/page.js':'workspace-native-20261006-346f59eea565/page.js','/dashboard/workspace-assets/workspace-native-20261006-afff372192a3/page.js':'workspace-native-20261006-afff372192a3/page.js'}
        raw=b'\n'.join(('location = '+uri+' {\n    alias /var/lib/fs-navigation-formal-static/'+p+';\n}').encode() for uri,p in routes.items())
        raw+=b'\nlocation = /dashboard/workspace-assets/workspace-native-20261006-916087de9ef6/data-workspace.js {\n    if ($request_method !~ ^(GET|HEAD)$) { return 405; }\n    auth_request /__nav_formal_native_session;\n    alias /var/lib/fs-navigation-formal-static/workspace-native-20261006-916087de9ef6/data-workspace.js;\n}\n'
        with patch.object(nav,'BEFORE',hashlib.sha256(raw).hexdigest()):
            new=nav.candidate(raw,'workspace-native-20261006-4f4a56f7a335')
            self.assertEqual(new.count(b'auth_request /__nav_formal_native_session;'),2)
            self.assertEqual(new.count(b'{'),new.count(b'}'))
            self.assertIn(b'workspace-native-20261006-916087de9ef6/data-workspace.js',new)
            self.assertEqual(new.count(b'alias /var/lib/fs-navigation-formal-static/workspace-native-20261006-afff372192a3/page.js;'),1)
            with self.assertRaises(ValueError):nav.candidate(raw+b'changed','workspace-native-20261006-4f4a56f7a335')

    def test_package_ending_boundaries_and_margin(self):
        for p in ('10.00','10.09'):
            self.assertEqual(package_ending(p,'8','10')['package_usd'],'9.99')
        for p,c in (('10.10','8'),('9.99','8'),('0.01','0.005')):
            self.assertEqual(package_ending(p,c,'10')['package_usd'],p)
        self.assertEqual(package_ending('10.00','9','10')['reason'],'margin_floor')
        self.assertEqual(package_ending('10.00','8.991','10')['reason'],'applied')
        self.assertEqual(package_ending('10.09','9','10')['package_usd'],'10.09')
        self.assertEqual(package_ending('100.80','80','10')['package_usd'],'99.99')
        for p,c in (('100.99','80'),('199.99','100')):
            ending=package_ending(p,c,'10')
            self.assertEqual(ending['package_usd'],p)
            self.assertEqual(ending['reduction_usd'],'0.00')
            self.assertEqual(ending['reason'],'already_99')
        # Actual 26 and engine baseline 25 are comparisons, not the extra-tail budget basis.
        main=package_ending('24.02','21.60','10')
        self.assertEqual(main['allowed_reduction_usd'],'0.02')
        self.assertEqual(main['package_usd'],'24.02')
        self.assertEqual(main['reason'],'margin_floor')
        for args in [('NaN','8','10'),('10','-1','10'),('10','0','10'),('10','8','100')]:
            with self.assertRaises(ValueError):package_ending(*args)

    def test_release_manifest_cannot_expand_targets_or_writes(self):
        import copy
        sys.path.insert(0,str(Path(__file__).parent/'deploy'))
        import release
        manifest={'scope':release.SCOPE,'businessWrites':False,'timersChanged':False,
            'files':[dict(candidate=k,target=v,beforeSha256=None if k in release.NEW else 'a'*64,owner='0:0',mode='0o644') for k,v in release.TARGETS.items()]}
        release.checked_manifest(manifest)
        for key,value in [('businessWrites',True),('timersChanged',True)]:
            bad=copy.deepcopy(manifest);bad[key]=value
            with self.assertRaises(ValueError):release.checked_manifest(bad)
        bad=copy.deepcopy(manifest);bad['files'][0]['target']='/etc/other'
        with self.assertRaises(ValueError):release.checked_manifest(bad)

    def test_business_input_replaces_stale_business_memories(self):
        import business_context as bc
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);skills=root/'profile/skills';skills.mkdir(parents=True)
            (root/'profile/memories').mkdir()
            (root/'desktop-business-context.md').write_text('STALE-DESKTOP-COST-RULE',encoding='utf-8')
            (root/'profile/memories/MEMORY.md').write_text('STALE-MEMORY-COST-RULE',encoding='utf-8')
            (root/'profile/memories/USER.md').write_text('USER-PREFERENCE-KEPT',encoding='utf-8')
            text,_,files=bc.learning_bundle(root,skills)
            self.assertNotIn('STALE-DESKTOP-COST-RULE',text)
            self.assertNotIn('STALE-MEMORY-COST-RULE',text)
            self.assertIn('USER-PREFERENCE-KEPT',text)
            current = text.split('### FC27 Coins V6.1 候选价格与生效确认', 1)[1].split('\n### ', 1)[0]
            for rule in ('低于 1000K 和 1000K 及以上', 'Lootbar、U7Buy 按同平台 100K、1000K 普通售价比较', 'U4GM 仅作观察',
                         'D-3 至 D-1', 'Admin 优惠前商品金额', '18% 组合采购毛利率底线',
                         '未启用 `margin_band` 时用 25% 作经营比较', 'MMOEXP 主站（site 266）完整价表一致',
                         'market-anchor-v1', '列表按实发量（含赠送）归段加权', '详情按购买量归段、拆单按当笔量加权',
                         'PS/Xbox 31%、PC 34%', '每小时仍核零线', '策略毛利额和订单量评估 t',
                         '自产按发货周同平台同段外采均价估值', '均用真实三日优惠与分段成本',
                         '前四周逐项由吴律确认', '缺实际成本不补零或用预测代替'):
                self.assertIn(rule, current)
            for old_rule in ('双20', 'D-9', 'D-8 至 D-2', '至少20%', '公开读回后才', 'IGGM'):
                self.assertNotIn(old_rule, current)
            scalar = text.split('## FC27 旧标量协议', 1)[1].split('2026-10-29 归档', 1)[0]
            for old_rule in ('business-baseline-fc-three-platform-100k-20261110',
                             'D-9 至 D-2', '双20', '至少20%', '未迁移'):
                self.assertIn(old_rule, scalar)
            self.assertIn('按计划协议读取规则', text)
            self.assertIn('原 ID／CAS／UNKNOWN', text)
            self.assertIn('excluded_refunded',text)
            self.assertIn('这一投影不改写原生经营总盘',text)
            self.assertIn('/admin/order.Order/index',text)
            self.assertIn('下单时间查询范围不能超过一个月',text)
            self.assertIn('限制仅有上述逐笔端点的证据',text)
            self.assertIn('cohort_paid_scope',text)
            self.assertIn('/admin/orderes/orderlog',text)
            self.assertIn('/admin/market/discount',text)
            self.assertIn('不是实际折扣让利额',text)
            self.assertNotIn('全Coins优惠结构用于各套餐条件估算',text)
            self.assertNotIn('预算公式中的 `P` 统一指 `P1`',text)
            self.assertEqual(files[-1]['path'],'runtime/business-baseline.md')
            baseline = (SOURCE/'hermes'/'business-baseline.md').read_bytes()
            self.assertEqual(files[-1]['sha256'], hashlib.sha256(baseline).hexdigest())


if __name__=='__main__':unittest.main()
