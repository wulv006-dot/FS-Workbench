"""Real repository sources assembled offline; no production profile, service or model."""
import ast
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import sqlite3
import tempfile
import types
import unittest
from unittest.mock import patch
from contextlib import contextmanager
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[4]
SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path[:0] = [str(SOURCE), str(ROOT / 'releases/fs-dashboard/hermes-fc-pilot-20261013')]
import knowledge_catalog as kc
# Exercise the installed report assembler even when other suites imported an older snapshot.
REPORT_ASSEMBLER = ROOT / 'releases/fs-dashboard/nightly-reschedule-20261025/source/business_context.py'
spec = importlib.util.spec_from_file_location('live_report_business_context', REPORT_ASSEMBLER)
bc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bc)

BASE = 'b375b7835b7f3fdd2bbbea8470c228f4c555de79'
SHARED_REVISION = 'fs-fc-admin-es-shared-20261113-r1'
BASELINE = 'docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md'
HISTORY = 'knowledge/history/fc-business-baseline-before-aion2-20261023.md'
CURRENT_IDS = {'fc.marketing.retention-email', 'fs.orders.email_export', 'fs.data.sources', 'fs.data.currency', 'fs.customer.identity', 'fc.marketing.attribution',
               'fs.finance.procurement', 'fc.pricing.constraints', 'fs.procurement.inputs',
               'fs.pricing.parameter-identity', 'fs.product.identity', 'fs.customer.lifecycle',
               'fs.learning.methods', 'fs.project.execution', 'fc.pricing.v3',
               'fs.dashboard.shipping-profit', 'fc.reporting.methods', 'fc.reporting.data',
               'fc.reporting.report', 'fc.reporting.business', 'fc.reporting.maintenance', 'mmoexp.knowledge.navigation'}


def lf(path):
    return path.read_bytes().replace(b'\r\n', b'\n')


def catalog():
    return json.loads((ROOT / 'knowledge/index.json').read_text(encoding='utf-8'))


def assemble_real_sources(root):
    """Use a clearly synthetic publication identity solely to exercise published-only readers."""
    index = kc.validate(catalog())
    index = copy.deepcopy(index)
    prefix = 'knowledge-releases/offline-assembly-only'
    index.update(release='offline-assembly-only', release_state='published', source_commit='f'*40,
                 source_root=prefix+'/sources')
    for row in index['entries']:
        if row['source_commit'] is None:
            row['source_commit'] = 'f'*40
        if row['layer'] == 'candidate':
            continue
        data = lf(ROOT / row['source']['path'])
        if hashlib.sha256(data).hexdigest() != row['source']['sha256']:
            raise ValueError('actual_repository_source_drift:'+row['id'])
        target = root / index['source_root'] / row['source']['path']
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    path = root / prefix / 'index.json'
    path.write_text(json.dumps(index, ensure_ascii=False), encoding='utf-8')
    runtime = root / 'runtime'
    runtime.mkdir()
    (runtime / 'business_context.py').write_bytes(lf(REPORT_ASSEMBLER))
    (runtime / 'business-baseline.md').write_bytes(lf(ROOT / BASELINE))
    (runtime / 'data-archive-first.md').write_bytes(lf(ROOT / 'releases/fs-dashboard/daily-archive-20261021/skills/data-archive-first/SKILL.md'))
    (runtime / 'learning-loop.md').write_bytes(lf(ROOT / 'releases/fs-dashboard/fs-business-baseline-20261021/source/hermes/learning-loop.md'))
    skills_root = root / 'profile/skills'
    old_skills = ROOT / 'releases/fs-dashboard/hermes-data-workspace-20261018/skills'
    for name in bc.FILES:
        source = old_skills / name
        if source.is_file() and not name.startswith('reviewed-business-20261015/'):
            target = skills_root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(lf(source))
    method = ROOT / 'releases/fs-dashboard/hermes-data-workspace-20261018/method'
    manifest = json.loads((method / 'manifest.json').read_text(encoding='utf-8'))
    texts = {}
    for row in manifest['files']:
        data = lf(method / row['path'])
        if hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError('actual_method_source_drift')
        target = skills_root / 'report-html-authoring' / row['path']
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        texts[row['path']] = data.decode('utf-8')
    skills = dict(version='offline-repository-method-'+manifest['version'], sha256=hashlib.sha256(lf(method/'manifest.json')).hexdigest(),
                  text=texts['SKILL.md'], methods_text=texts['METHOD.md']+'\n'+texts['APPLICATIONS.md'],
                  governance_text=texts['ACCEPTANCE.md'], permissions=[])
    policy = dict(contract='fs-knowledge-load-policy-v1', requests={}, task_routes=dict(enabled=True, routes=[
        dict(owner='wulv', project='FS', channel='fs', task_types=['report', 'data', 'conversation'],
             catalog=prefix+'/index.json', sha256=hashlib.sha256(path.read_bytes()).hexdigest(), modules=['FS', 'FC27'],
             baseline_compatibility=dict(mode='retain_full_baseline', sha256=hashlib.sha256(lf(ROOT/BASELINE)).hexdigest()))]))
    (root / 'knowledge-load-policy.json').write_text(json.dumps(policy), encoding='utf-8')
    (root / 'knowledge-load-policy.json').chmod(0o600)
    selection = kc.task_selection(root, owner='wulv', project='FS', channel='fs', task_type='report')
    with patch.object(bc, '__file__', str(runtime/'business_context.py')):
        knowledge = bc.freeze_learning(root, skills, {}, 'daily', selection=selection, skill_root=skills_root, owner='wulv')
    return selection, knowledge


def read_all_sections(root, knowledge):
    source = ROOT / 'releases/fc-coins/fc-pricing-v2-20261022/source/conversation_service.py'
    function = next(x for x in ast.parse(source.read_text(encoding='utf-8')).body
                    if isinstance(x, ast.FunctionDef) and x.name == 'attach_current_learning')
    namespace = dict(re=re)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[function], type_ignores=[])), str(source), 'exec'), namespace)
    book = types.SimpleNamespace(call=lambda name, args: dict(original_tool=name))
    modules = {'report_method': types.SimpleNamespace(method_bundle=lambda _: knowledge['skills']),
               'learning_registry': types.SimpleNamespace(context=lambda _: '')}
    sections = []
    with patch.dict(sys.modules, modules):
        namespace['attach_current_learning'](book, root, knowledge)
        page = 'page:1'
        while page:
            index = book.call('fc.read_skill', dict(topic='methods', section_id=page))
            for row in index['sections']:
                sections.append(book.call('fc.read_skill', dict(topic='methods', section_id=row['section_id'])))
            page = index['next_page']
    return sections


def source_budget_probe(root, knowledge):
    before = list(sys.path)
    try:
        sys.path[:0] = [str(ROOT/p) for p in (
            'releases/fc-coins/fc-pricing-v2-20261022/source',
            'releases/fs-dashboard/fc-coins-workflow-20261022/source',
            'releases/fs-dashboard/fc-coins-evidence-20261021/source',
            'releases/fs-dashboard/user-analytics-20261022/source',
            'releases/fs-dashboard/hermes-customer-tracking-20261018/source',
            'releases/fs-dashboard/hermes-generic-data-20261018/source',
            'releases/fs-dashboard/admin-data-tools-20261018/candidate/hermes',
            'releases/fs-dashboard/hermes-data-workspace-20261018/source',
            'releases/fs-dashboard/hermes-v2-core-20261020/source')]
        with patch.dict(sys.modules):
            sources = {
                'research': 'releases/fs-dashboard/fc-coins-workflow-20261022/source/research.py',
                'strategy_tools': 'releases/fc-coins/fc-pricing-v2-20261022/source/strategy_tools.py',
                'runs_contract': 'releases/fc-coins/fc-pricing-v2-20261022/source/runs_contract.py',
                'proxy_gateway': 'releases/fs-dashboard/hermes-v2-strategy-20261021/source/proxy_gateway.py',
                'direct_provider': 'releases/fs-dashboard/hermes-v2-core-20261020/source/direct_provider.py'}
            for name, relative in sources.items():
                spec = importlib.util.spec_from_file_location(name, ROOT/relative)
                module = importlib.util.module_from_spec(spec)
                sys.modules[name] = module
                spec.loader.exec_module(module)
            probe = _source_budget_probe(root, knowledge)
            probe['source_hashes'] = {p: hashlib.sha256(lf(ROOT/p)).hexdigest() for p in sources.values()}
            return probe
    finally:
        sys.path[:] = before


def _source_budget_probe(root, knowledge):
    """Exercise actual admission, request builder, preflight and empty local budget ledger."""
    import proxy_gateway as pg
    import direct_provider as dp
    from background import import_background, task_context
    method_source = ROOT / 'releases/fs-dashboard/hermes-data-workspace-20261018/source/report_method.py'
    method_tree = ast.parse(method_source.read_text(encoding='utf-8'))
    method_function = next(n for n in method_tree.body if isinstance(n, ast.FunctionDef) and n.name=='html_design_context')
    manifest = json.loads((ROOT/'releases/fs-dashboard/hermes-data-workspace-20261018/method/manifest.json').read_text(encoding='utf-8'))
    method_hash = next(n.value.value for n in method_tree.body if isinstance(n, ast.Assign)
                       and any(isinstance(t, ast.Name) and t.id=='HTML_DESIGN_MANIFEST_SHA256' for t in n.targets))
    namespace = dict(chunks=[], HTML_DESIGN_MANIFEST_SHA256=method_hash)
    append = next(n for n in ast.walk(method_function) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call)
                  and isinstance(n.value.func, ast.Attribute) and isinstance(n.value.func.value, ast.Name)
                  and n.value.func.value.id=='chunks' and n.value.func.attr=='append')
    for row in manifest['files']:
        namespace.update(row=row, text=lf(ROOT/'releases/fs-dashboard/hermes-data-workspace-20261018/method'/row['path']).decode())
        exec(compile(ast.fix_missing_locations(ast.Module(body=[append], type_ignores=[])), str(method_source), 'exec'), namespace)
    # Reuse the source's pure assembly expressions; production filesystem checks are not bypassed or changed.
    for name in ('instruction', 'context'):
        assignment = next(n for n in ast.walk(method_function) if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id==name for t in n.targets))
        exec(compile(ast.fix_missing_locations(ast.Module(body=[assignment], type_ignores=[])), str(method_source), 'exec'), namespace)
    design_text = namespace['context']
    background_root = ROOT/'releases/fs-dashboard/hermes-fc-pilot-20261013/assets'
    metadata = json.loads((background_root/'knowledge-derived.json').read_text(encoding='utf-8'))
    background = import_background(lf(background_root/'knowledge-derived.md').decode(), approved_sha256=metadata['sha256'],
                                   version=metadata['version'], source_reference=metadata['source_reference'])
    background_text, _ = task_context(background, knowledge['skills'])
    prompt_path = ROOT/'releases/fs-dashboard/hermes-report-method-20261017/source/skill_bundle.py'
    prompt_function = next(n for n in ast.parse(prompt_path.read_text(encoding='utf-8')).body
                           if isinstance(n, ast.FunctionDef) and n.name=='prompt')
    prompt_namespace = dict(json=json)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[prompt_function], type_ignores=[])), str(prompt_path), 'exec'), prompt_namespace)
    task_prompt = prompt_namespace['prompt'](knowledge['skills'], dict(instruction='只验证本地装配范围，不调用模型。'+design_text))
    system = background_text+'\n'+task_prompt+'\n'+knowledge['text']
    request = pg.request_body(dict(messages=[dict(role='system', content=system), dict(role='user', content='装配检查')],
                                   max_tokens=pg.MAX_HERMES_OUTPUT_TOKENS, reasoning_effort='high'), dp.MODEL)
    wire = dp.prepare_request(request, request['tools'])
    worker_path = ROOT/'releases/fs-dashboard/hermes-v2-core-20261020/source/hermes_worker.py'
    spec = importlib.util.spec_from_file_location('offline_budget_worker', worker_path)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    admission_root = root/'admissions'
    admission_root.mkdir()
    session = 'fc_'+'a'*64
    admission = dict(session_id=session, token='b'*40, model=dp.MODEL, prompt=task_prompt, reasoning_effort='high',
                     frozen_skills=knowledge['skills'], learning_text=knowledge['text'],
                     learning_receipt={k: knowledge[k] for k in ('version','identity','files','memory_path','native_skip_reason')})
    admission_raw = json.dumps(admission, ensure_ascii=False).encode()
    (admission_root/(session+'.json')).write_bytes(admission_raw)
    with patch.object(worker, 'ADMISSIONS', admission_root):
        accepted = worker.admission(session)
    @contextmanager
    def db():
        conn = sqlite3.connect(root/'budget-fixture.sqlite3')
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()
    with db() as conn:
        conn.execute('CREATE TABLE model_calls(fingerprint TEXT PRIMARY KEY,day TEXT,state TEXT,content TEXT)')
    policy = dict(id=dp.POLICY_ID, model=dp.MODEL, price_version='deepseek-direct-no-cny-invoice-or-fx-v1',
                  input_microcny=None, output_microcny=None)
    budget = pg.UnifiedBudget(db, policy, lambda: datetime.now(timezone.utc), allow_unknown_costs=True)
    bound = pg.conservative_input_bound(request)
    budget.reserve('wulv', 'offline-task', 0, request, bound, daily_limit=0)
    with db() as conn:
        reserved = conn.execute('SELECT tokens FROM hermes_reservations').fetchone()['tokens']
    return dict(admission_accepted=accepted['learning_text']==knowledge['text'], admission_bytes=len(admission_raw),
                provider_preflight_accepted=True, provider_wire_bytes=len(wire), provider_wire_limit_bytes=dp.WIRE_BYTES,
                output_tokens=json.loads(wire)['max_tokens'], configured_joint_context_tokens=pg.MAX_PROVIDER_CONTEXT_TOKENS,
                input_reservation_bound=bound, reserved_input_plus_output=reserved, system_bytes=len(system.encode()),
                worker_lf_sha256=hashlib.sha256(lf(worker_path)).hexdigest(), tool_schema_count=len(request['tools']),
                model_requests=0, live_usage_hold_or_daily_limit_or_provider_lock_checked=False,
                actual_native_base_prompt_and_business_evidence_included=False,
                scope='repository learning/method/background/tool layers; actual tokenization/provider acceptance not executed')


class LearningCatalog(unittest.TestCase):
    def test_candidate_identity_is_honest_and_published_still_requires_exact_commit(self):
        value = catalog()
        self.assertIsNone(value['source_commit'])
        self.assertEqual(value['base_commit'], BASE)
        kc.validate(value)
        value['release_state'] = 'published'
        with self.assertRaisesRegex(ValueError, 'source_version'):
            kc.validate(value)
        value.update(release_state='candidate', base_commit='not-a-commit')
        with self.assertRaisesRegex(ValueError, 'source_version'):
            kc.validate(value)

    def test_current_entries_cover_rules_and_reporting_and_preserve_history(self):
        entries = catalog()['entries']
        self.assertEqual(len(entries), 34)
        self.assertEqual({r['id'] for r in entries if r['layer']=='current' and r['status']=='effective'}, CURRENT_IDS)
        self.assertEqual(len({(r['id'], r['revision']) for r in entries}), len(entries))
        experience = next(r for r in entries if r['id'] == 'fc.evolutions.experience.current-state-cutover')
        self.assertEqual(experience['layer'], 'experience')
        self.assertEqual(experience['status'], 'verified')
        self.assertNotIn(experience['id'], CURRENT_IDS)
        source_case = next(r for r in entries if r['id'] == 'fc.pricing.experience.lootbar-source-availability')
        self.assertEqual((source_case['layer'], source_case['status']), ('experience', 'verified'))
        self.assertNotIn(source_case['id'], CURRENT_IDS)
        data = lf(ROOT / source_case['source']['path']).decode('utf-8')
        self.assertIn('不据此认定自动补采已上线', data)
        self.assertIn('browser_connection_timeout', data)
        self.assertIn('不据此选A/B/C赢家', data)

    def test_old_pr_archive_requires_history_selection(self):
        path = 'knowledge/index.json'
        identity = 'fs.history.old-prs-20261210'
        args = (ROOT, path, hashlib.sha256(lf(ROOT / path)).hexdigest(), ['FS'])
        self.assertEqual(kc.select(*args, [identity], preview=True)['entries'], [])
        replay = kc.select(*args, [identity], revision='2026-12-10', history=True, preview=True)
        self.assertEqual([(r['id'], r['layer'], r['status']) for r in replay['entries']],
                         [(identity, 'archive', 'archived')])

    def test_current_v6_average_contract_replaces_legacy_margin_knowledge(self):
        entries = catalog()['entries']
        self.assertFalse(any(row['status']=='retired' for row in entries))
        self.assertFalse(any(row['id']=='fc.pricing.reference-weighting' for row in entries))
        self.assertEqual(len([r for r in entries if r['id']=='fc.pricing.v3' and r['layer']=='current' and r['status']=='effective']), 1)
        margin = next(r for r in entries if r['id']=='fc.pricing.constraints')
        self.assertEqual(margin['revision'], 'fc_v61_recent_admin_refunds_20261210')
        self.assertIn('fc.pricing.constraints@fc_v61_single_goods_unit_20261128', margin['supersedes'])
        self.assertIn('fc.pricing.constraints@fc_v61_insurance_15_40_20261117', margin['supersedes'])
        self.assertEqual(margin['source']['path'],'docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md')
        self.assertIn('fc.pricing.constraints@fc27_dual20_d9_d2_platform_100k_v4',margin['supersedes'])
        self.assertIn('fc.pricing.constraints@fc_v6_d8_d2_amount_weighted_discount_v1', margin['supersedes'])

    def test_current_dashboard_uses_native_summary_and_shipping_without_loading_retired_rules(self):
        path = ROOT / 'knowledge/index.json'
        result = kc.select(ROOT, 'knowledge/index.json', hashlib.sha256(lf(path)).hexdigest(),
                           ['FS'], ['fs.dashboard.shipping-profit'], preview=True)
        self.assertEqual(result['status'], 'available_preview')
        rule = result['entries'][0]
        self.assertEqual(rule['revision'], 'native-summary-shipping-period-repeat-20261124')
        self.assertIn('fs.dashboard.shipping-profit@native-summary-shipping-20261107', rule['supersedes'])
        for required in ('北京时间昨日', '原生汇总', 'Order「统计管理→发货统计」', '不是净利润',
                         '不等待 fc-detail', '不能借全游戏总数', '权限拒绝', 'UNKNOWN', '主视图不自动请求 actual-profit',
                         '距期间首单至少 24 小时', 'Admin 原生复购率在补充指标中显示，公式未公开'):
            self.assertIn(required, rule['content'])
        historical = kc.select(ROOT, 'knowledge/index.json', hashlib.sha256(lf(path)).hexdigest(),
                               ['FS'], ['fs.dashboard.shipping-profit'], revision='shipping-profit-20261024-v1',history=True,preview=True)
        self.assertEqual(historical['entries'], [])
        self.assertEqual(catalog()['release_state'], 'candidate')

    def test_market_replay_only_selected_by_historical_revision(self):
        path = ROOT / 'knowledge/index.json'
        args = (ROOT, 'knowledge/index.json', hashlib.sha256(lf(path)).hexdigest(),
                ['FC27'], ['fc.pricing.constraints'])
        current = kc.select(*args, preview=True)['entries']
        historical = kc.select(*args, revision='legacy-market-replay-20261128',
                               history=True, preview=True)['entries']
        self.assertEqual(len(current), 1)
        self.assertEqual(len(historical), 1)
        self.assertEqual(historical[0]['layer'], 'archive')
        for marker in ('此前的三站合同', '旧 `smart-three-platform-v3`', 'region 21'):
            self.assertIn(marker, historical[0]['content'])
            self.assertNotIn(marker, current[0]['content'])
        self.assertNotIn('### 三日平均优惠与午夜归档', historical[0]['content'])

    def test_every_source_hash_and_selector_resolves_against_real_files(self):
        for row in catalog()['entries']:
            with self.subTest(id=row['id'], revision=row['revision']):
                data = lf(ROOT / row['source']['path'])
                self.assertEqual(hashlib.sha256(data).hexdigest(), row['source']['sha256'])
                self.assertTrue(kc.extract(data.decode('utf-8-sig'), row['source'].get('selector')).strip())

    def test_obsolete_rule_copies_are_not_catalog_sources(self):
        self.assertFalse(any(r['source']['path'].startswith('knowledge/history/') for r in catalog()['entries']))
        self.assertTrue(any(r['id']=='fc.history.natural-1821' for r in catalog()['entries']))

    def test_existing_contract_index_dates_do_not_invent_original_policy_effective_dates(self):
        rows = [r for r in catalog()['entries'] if r['id'] in {
            'fs.procurement.inputs', 'fs.pricing.parameter-identity', 'fs.product.identity',
            'fs.customer.lifecycle', 'fs.learning.methods', 'fs.project.execution'}]
        self.assertEqual(len(rows), 6)
        for row in rows:
            if row['id']=='fs.customer.lifecycle':
                self.assertEqual(row['effective_at'], '2026-11-25')
                self.assertEqual(row['revision'], 'fc27-maintenance-email-identity-20261212')
                self.assertIn('fs.customer.lifecycle@fc27-maintenance-stock-slots-20261212', row['supersedes'])
                self.assertIn('fs.customer.lifecycle@fc27-overall-maintenance-20261212', row['supersedes'])
                self.assertIn('fs.customer.lifecycle@buyer-candidates-20261110-v1', row['supersedes'])
            elif row['id'] == 'fs.procurement.inputs':
                self.assertEqual(row['effective_at'],'2026-11-30')
                self.assertEqual(row['revision'],'fc27-procurement-cost-20261202')
                self.assertEqual(row['knowledge_updated_at'],'2026-12-02')
                self.assertIn('fs.procurement.inputs@fc27-scm-reads-20261130', row['supersedes'])
                self.assertIn('fs.procurement.inputs@fc_v61_insurance_15_40_20261117', row['supersedes'])
            elif row['id'] == 'fs.pricing.parameter-identity':
                self.assertEqual(row['effective_at'],'2026-11-28')
                self.assertEqual(row['revision'],'fc_v61_cost_roles_receipts_20261202')
                self.assertIn('fs.pricing.parameter-identity@fc_v61_cost_roles_20261202',row['supersedes'])
                self.assertIn('fs.pricing.parameter-identity@fc_v61_bf_fixes_20261128',row['supersedes'])
                self.assertIn('2026-11-28 用户确认', row['effective_at_basis'])
            elif row['id'] == 'fs.learning.methods':
                self.assertEqual(row['effective_at'],'2026-11-18')
                self.assertEqual(row['revision'],'fs-learning-protocols-20261202')
                self.assertIn('fs.learning.methods@fc_v61_margin_band_20261118', row['supersedes'])
                self.assertIn('实际计划修订', row['effective_at_basis'])
            elif row['id'] == 'fs.project.execution':
                self.assertEqual(row['effective_at'], '2026-11-21')
                self.assertEqual(row['knowledge_updated_at'], '2026-12-02')
                self.assertIn('fs.project.execution@existing-contract-20261023', row['supersedes'])
                self.assertIn('仓库为公开仓库', lf(ROOT / row['source']['path']).decode())
            else:
                self.assertEqual(row['effective_at'], '2026-10-23')
                self.assertEqual(row['effective_at_basis'], '本知识修订截至日')
            self.assertIsNone(row['original_effective_at'])

    def test_aion2_correction_is_current_and_prior_attribution_remains_explicit_history(self):
        path = ROOT / 'knowledge/index.json'
        sha = hashlib.sha256(lf(path)).hexdigest()
        current = kc.select(ROOT, 'knowledge/index.json', sha, ['FC27'], ['fc.marketing.attribution'], preview=True)
        self.assertEqual(current['entries'][0]['revision'], 'fc27-mail-effects-20261209')
        self.assertIn('fc.marketing.attribution@fs-fc-admin-es-shared-20261113-r4', current['entries'][0]['supersedes'])
        self.assertIn('fc.marketing.attribution@fs-fc-admin-es-shared-20261113-r2', current['entries'][0]['supersedes'])
        self.assertIn('fc.marketing.attribution@fc-v3-20261026', current['entries'][0]['supersedes'])
        self.assertIn('优惠码 `Aion2` 由 TikTok 改归**分销**', current['entries'][0]['content'])
        old = kc.select(ROOT, 'knowledge/index.json', sha, ['FC27'], ['fc.marketing.attribution'],
                        revision='v15-pmax-20261022', history=True, preview=True)
        self.assertEqual(old['entries'], [])
        self.assertEqual(kc.select(ROOT, 'knowledge/index.json', sha, ['FC27'])['status'], 'not_published')

    def test_shared_definitions_are_readable_candidates_and_email_contract_is_preserved(self):
        value = catalog()
        expected = {'fs.data.sources','fs.customer.identity','fs.finance.procurement',
                    'fc.marketing.attribution','fs.learning.methods','fc.reporting.data'}
        rows = {r['id']:r for r in value['entries']}
        updated = {'fs.data.sources'}
        new = {'fc.marketing.attribution','fc.reporting.data'}
        self.assertEqual(rows['fs.data.sources']['revision'], 'fs-report-order-session-20261209')
        self.assertIn('fs.data.sources@shared-order-cost-tools-20261120', rows['fs.data.sources']['supersedes'])
        self.assertEqual(rows['fs.data.sources']['effective_at'], '2026-11-20')
        self.assertIn('fs.data.sources@20261113-v61-reporting-sources',
                      rows['fs.data.sources']['supersedes'])
        self.assertIn('fs.data.sources@fs-fc-admin-es-shared-20261113-r2',
                      rows['fs.data.sources']['supersedes'])
        self.assertEqual(rows['fc.reporting.data']['revision'], 'fc27-coin-profit-metrics-20261211')
        self.assertIn('fc.reporting.data@fc_v61_same_order_query_20261120', rows['fc.reporting.data']['supersedes'])
        self.assertIn('fc.reporting.data@fs-fc-admin-es-shared-20261113-r4',
                      rows['fc.reporting.data']['supersedes'])
        self.assertEqual({r['id'] for r in value['entries'] if r['revision']=='fc27-mail-effects-20261209'},
                         {'fc.marketing.attribution'})
        self.assertEqual({r['id'] for r in value['entries'] if r['revision']==SHARED_REVISION},expected-updated-new-{'fs.learning.methods'})
        for ident in expected:
            expected_date = {'fs.data.sources': '2026-12-09', 'fc.reporting.data': '2026-12-11',
                             'fs.learning.methods': '2026-12-02', 'fc.marketing.attribution': '2026-12-09'}.get(ident, '2026-11-13')
            self.assertEqual(rows[ident]['knowledge_updated_at'],expected_date)
            self.assertTrue(rows[ident]['supersedes'])
        mail = rows['fs.orders.email_export']
        self.assertEqual(mail['revision'],'order-email-all-games-20261118')
        self.assertIn('fs.orders.email_export@order-email-defaults-20261111',mail['supersedes'])
        self.assertEqual(mail['source']['sha256'],hashlib.sha256(lf(ROOT/'knowledge/order-email-export.md')).hexdigest())
        sha = hashlib.sha256(lf(ROOT/'knowledge/index.json')).hexdigest()
        selection = kc.select(ROOT,'knowledge/index.json',sha,['FS','FC27','reporting'],sorted(expected),preview=True)
        texts = {r['id']:r['content'] for r in selection['entries']}
        for token in ('requested/effective_scope','unsupported_filters','pay_status=1','0/0','不是30/60/90日留存'):
            self.assertIn(token,texts['fs.data.sources'])
        self.assertIn('FC 定价按实际计划协议执行', texts['fs.data.sources'])
        self.assertIn('历史标量操作按', texts['fs.data.sources'])
        self.assertNotIn('FC定价双20', texts['fs.data.sources'])
        self.assertIn('同单采购成本与跨日查询', texts['fs.data.sources'])
        self.assertIn('验证未通过订单', texts['fs.data.sources'])
        self.assertIn('跨零点先归档昨日', texts['fs.data.sources'])
        for token in ('view=same-order', 'business.summary', '最多七个已结束的北京自然日', '当前同单快查不含今天', 'products.html', 'weekly.html'):
            self.assertIn(token, texts['fs.data.sources'])
        self.assertIn('view=same-order', texts['fc.reporting.data'])
        pricing = kc.select(ROOT, 'knowledge/index.json', sha, ['FC27'], ['fc.pricing.v3'], preview=True)['entries'][0]
        self.assertEqual(pricing['revision'], 'fc_v61_partial_inversion_20261212')
        self.assertIn('fc.pricing.v3@fc_v61_perception_readback_20261209', pricing['supersedes'])
        self.assertIn('fc.pricing.v3@fc_v61_manual_execution_attribution_20261212', pricing['supersedes'])
        self.assertIn('### 倒挂部分改善', pricing['content'])
        self.assertIn('inversion_unresolved', pricing['content'])
        self.assertIn('### 手动补跑与实价归属', pricing['content'])
        self.assertIn('price_perception_modes', pricing['content'])
        self.assertIn('北京时间每小时 15 分到期', pricing['content'])
        self.assertIn('沿同一任务等待并续跑', pricing['content'])
        self.assertNotIn('看板自动读取使用原鉴权channel-effects入口mode=actual-profit', texts['fs.data.sources'])
        baseline = lf(ROOT/BASELINE).decode()
        self.assertNotIn('V6.1 新报价按第 6 节的七日实际平均优惠', baseline)
        self.assertNotIn('看板自动读取使用原鉴权channel-effects入口mode=actual-profit', baseline)
        self.assertIn('经营看板毛利：Order发货统计', baseline)
        self.assertIn('同站原单人民币收入减实际采购成本', baseline)
        self.assertNotIn('经营分析看板实际成本毛利主展示保持独立', baseline)
        self.assertNotIn('毛利仍是同网站同批付款订单逐单实际成本', baseline)
        self.assertIn('Admin全站销售额×Order同期间全站参考率', baseline)
        self.assertIn('逐单实际采购成本独立核算', baseline)
        for token in ('unknown','首访不当首购','后补不移动价格窗口','Admin已付金额非净收入'):
            self.assertIn(token,texts['fc.marketing.attribution'])
        self.assertIn('actual_cost需整单覆盖证据',texts['fs.finance.procurement'])
        self.assertIn('候选知识／V6.1报价证明',texts['fc.reporting.data'])
        self.assertIn('strategy_decisions.curve_selection',texts['fc.reporting.data'])
        self.assertEqual(kc.select(ROOT,'knowledge/index.json',sha,['FS','FC27'])['status'],'not_published')

    def test_only_explicit_navigation_can_defer_its_prompt_body(self):
        def selection(entry_id, **metadata):
            summary = 'legacy full body'
            row = dict(id=entry_id, revision='fixed', content=summary,
                       content_sha256=hashlib.sha256(summary.encode()).hexdigest(), **metadata)
            result = dict(status='available', history=False, entries=[row])
            result['selection_sha256'] = kc.digest(result)
            return result

        navigation_id = 'mmoexp.knowledge.navigation'
        self.assertIn('legacy full body', kc.context(selection(navigation_id)))
        for entry_id, mode in (('fc.pricing.v3', 'on_demand'), (navigation_id, 'unknown')):
            with self.subTest(entry=entry_id, mode=mode), self.assertRaisesRegex(ValueError, 'knowledge_context_mode'):
                kc.context(selection(entry_id, context_mode=mode))
        changed = selection(navigation_id, context_mode='on_demand')
        changed['entries'][0]['content'] = 'changed after selection'
        with self.assertRaisesRegex(ValueError, 'knowledge_selection_changed'):
            kc.context(changed)

    def test_real_baseline_methods_catalog_freeze_effective_input_budget_and_paginated_bodies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            selection, knowledge = assemble_real_sources(root)
            self.assertEqual({r['id'] for r in selection['entries']}, CURRENT_IDS)
            self.assertIn(lf(ROOT/BASELINE).decode('utf-8').strip(), knowledge['text'])
            self.assertIn('data-storytelling/SKILL.md', '\n'.join(r['path'] for r in knowledge['files']))
            self.assertIn('report-html-authoring/SKILL.md', '\n'.join(r['path'] for r in knowledge['files']))
            self.assertLessEqual(sum(row.get('bytes', 0) for row in knowledge['files']), bc.MAX_TOTAL)
            self.assertLessEqual(len(knowledge['text'].encode()), bc.MAX_CONTEXT)
            navigation = next(row for row in selection['entries'] if row['id'] == 'mmoexp.knowledge.navigation')
            self.assertEqual(navigation['context_mode'], 'on_demand')
            mentioned = set(re.findall(r'`((?:fs|fc|mmoexp)\.[a-z][a-z0-9_.-]+)`', navigation['content']))
            self.assertEqual(mentioned, CURRENT_IDS)
            pinned = {row['id']: row['revision'] for row in selection['entries']}
            for entry_id, revision in navigation['source_references'].items():
                self.assertEqual(pinned[entry_id], revision, entry_id)
            marker = 'Read fc.read_skill(topic="methods") ' + navigation['id']
            self.assertLessEqual(len(('\n' + marker).encode()), 66)
            self.assertIn(marker, knowledge['text'])
            self.assertNotIn(navigation['content'], knowledge['text'])
            for row in selection['entries']:
                if row['id'] != navigation['id']:
                    full_entry = f'<knowledge-entry id="{row["id"]}" revision="{row["revision"]}" sha256="{row["content_sha256"]}">\n'
                    self.assertIn(full_entry + row['content'] + '\n</knowledge-entry>', knowledge['text'])
            loaded = bc.loaded_learning(root, knowledge['version'])
            receipt = bc.effective_learning(loaded, [dict(role='system', content=loaded['text'])])
            self.assertEqual({row['id'] for row in receipt['knowledge_entries']}, CURRENT_IDS)
            # The selection receipt binds versions. The tool's section responses carry the on-demand body.
            bound = next(row for row in receipt['knowledge_entries'] if row['id'] == navigation['id'])
            self.assertEqual(bound, dict(id=navigation['id'], revision=navigation['revision'], sha256=navigation['content_sha256']))
            sections = read_all_sections(root, loaded)
            navigation_path = 'knowledge/' + navigation['id'] + '@' + navigation['revision']
            parts = [row for row in sections if row['path'] == navigation_path]
            self.assertEqual([row['part'] for row in parts], list(range(1, parts[0]['parts'] + 1)))
            source = lf(ROOT / navigation['source']['path'])
            self.assertEqual({row['source_sha256'] for row in parts}, {hashlib.sha256(source).hexdigest()})
            self.assertEqual(''.join(row['text'] for row in parts).encode(), source)
            for row in selection['entries']:
                path = 'knowledge/'+row['id']+'@'+row['revision']
                body = ''.join(r['text'] for r in sections if r['path']==path)
                self.assertEqual(body, row['content'])
            self.assertTrue(all(len(r['text'])<=1400 for r in sections))
            self.assertGreater(len(sections), 12)
            # This existing byte/framing reservation is not an exact tokenizer or admission gate.
            from proxy_gateway import conservative_input_bound
            bound = conservative_input_bound(dict(messages=[dict(role='system', content=loaded['text'])]))
            self.assertGreater(bound, len(loaded['text'].encode()))

    def test_current_fs_admission_and_model_preflight_accept_context_without_reducing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _, knowledge = assemble_real_sources(root)
            probe = source_budget_probe(root, knowledge)
            self.assertTrue(probe['admission_accepted'])
            self.assertTrue(probe['provider_preflight_accepted'])
            self.assertLess(probe['admission_bytes'], probe['provider_wire_limit_bytes'])
            self.assertLess(probe['provider_wire_bytes'], probe['provider_wire_limit_bytes'])
            self.assertEqual(probe['output_tokens'], 393216)
            self.assertEqual(probe['configured_joint_context_tokens'], 1048576)
            self.assertEqual(probe['reserved_input_plus_output'], probe['input_reservation_bound']+probe['output_tokens'])
            self.assertEqual(probe['worker_lf_sha256'], '27a1c87f18a621739a83c048c68f22090426f1e24bad9c13d492c8fe38561a00')


if __name__ == '__main__':
    unittest.main()

