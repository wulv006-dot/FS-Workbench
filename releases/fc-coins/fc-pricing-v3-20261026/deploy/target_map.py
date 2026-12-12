"""Exact FC code targets; the knowledge catalog has a separate release."""
import ast
import hashlib
import re

TARGET_COUNT = 101

# New curve modules belong to an explicit candidate scope. Merely adding a
# source file must not silently expand a historical publisher's exact targets.
CURVE_V6_SCOPE = 'fc-pricing-owned-curve-v6-20261113'
CURVE_V6_BASE = '7042edaf90647cbd51ab7df3e35f7b4341f72b3f'
CURVE_V6_MODULES = ('competitor_offers.py', 'cost_inputs_v6.py', 'cost_model.py', 'price_curve.py',
                    'pricing_proof_v6.py', 'planning_baskets_v6.py', 'curve_strategy_v6.py',
                    'order_projection_v6.py', 'native_checkout_evidence.py')
CURVE_V6_CHANGED_MODULES = (
    'adapters.py', 'api.py', 'business_source.py', 'daily.py', 'dispatch.py', 'engine.py',
    'ledger.py', 'market_registry.py', 'monitoring.py', 'observations.py', 'runtime.py', 'scheduler.py', 'selective_sources.py',
    'sources.py',
)
CURVE_V6_TOP_LEVEL = (
    'coin_all_sync_job.py', 'fc27_cloud_api.py', 'fc27_cloud_worker.py', 'price_writer.py', 'pricing_simulation.py',
    'pricing_sources.py',
    'reconcile_original.py', 'server_quote_job.py', 'snapshot_layer.py',
)
CURVE_V6_SOURCE_NAMES = frozenset(CURVE_V6_TOP_LEVEL) | {
    'fc_pricing_v3/' + name for name in CURVE_V6_CHANGED_MODULES + CURVE_V6_MODULES
}
# The ArabUT lease change ships through its existing node/control role publisher.
CURVE_V6_SEPARATE_ROLE_SOURCES = frozenset('fc_collection/' + name for name in (
    'adapters.py', 'client.py', 'contracts.py', 'public_sources.py',
))
CURVE_V6_NEW = frozenset(prefix + 'fc_pricing_v3/' + name
    for prefix in ('source/', 'source/hermes-copy/') for name in CURVE_V6_MODULES)
CURVE_AVERAGE_SCOPE = 'fc-pricing-v6-average-discount-20261113'
CURVE_AVERAGE_MODULES = ('average_discount_v6.py', 'business_source.py', 'curve_strategy_v6.py',
                         'daily.py', 'native_checkout_evidence.py', 'price_curve.py', 'pricing_proof_v6.py',
                         'runtime.py', 'selective_sources.py')
CURVE_AVERAGE_TOP_LEVEL = ('fc27_cloud_worker.py', 'server_quote_job.py', 'fc27-coins.html', 'fc-pricing-v3.js',
                           'hermes_pricing_bridge.py', 'pricing_operations.py')
CURVE_AVERAGE_TARGET_COUNT = len(CURVE_AVERAGE_TOP_LEVEL) + 2 * len(CURVE_AVERAGE_MODULES)
CURVE_AVERAGE_NEW = frozenset(prefix + 'fc_pricing_v3/average_discount_v6.py'
                              for prefix in ('source/', 'source/hermes-copy/'))
CURVE_INSURANCE_SCOPE = 'fc-pricing-v6-insurance-20261117'
CURVE_INSURANCE_TARGET_COUNT = 9
CURVE_STABILITY_SCOPE = 'fc-pricing-v6-stability-20261117'
CURVE_STABILITY_TARGET_COUNT = 8
CURVE_MARKET_SCOPE = 'fc-pricing-v6-market-anchor-20261117'
CURVE_MARKET_TARGET_COUNT = 10
CURVE_ARAB_QUOTE_SCOPE = 'fc-pricing-v6-arab-quote-20261119'
CURVE_ARAB_QUOTE_TARGET_COUNT = 2
CURVE_MARGIN_BAND_SCOPE = 'fc-pricing-v6-margin-band-20261118'
CURVE_MARGIN_BAND_TARGET_COUNT = 13
CURVE_WEEKLY_SCOPE = 'fc-pricing-v6-weekly-ladder-20261117'
CURVE_WEEKLY_TARGET_COUNT = 12
CURVE_WEEKLY_NEW = frozenset(prefix+'fc_pricing_v3/weekly_ladder.py' for prefix in ('source/', 'source/hermes-copy/'))
CURVE_STABILITY_REPOSITORY_SOURCES = {'source/collect_p2pah_cost.sh':
    'releases/fc-coins/cost-timeout-20261025/source/collect_p2pah_cost.sh'}

# The original V3 mapping must also be available from a partial V6 stage.
BASE_MODULES = (
    '__init__.py', 'adapters.py', 'admin_readback.py', 'api.py', 'business_source.py',
    'daily.py', 'demand_model.py', 'dispatch.py', 'engine.py', 'financial.py', 'history.py',
    'ledger.py', 'legacy_simulation/__init__.py', 'legacy_simulation/dual10_engine.py',
    'legacy_simulation/dual10_financial.py', 'legacy_simulation/itemd2r_parity.py',
    'legacy_simulation/weighted_80_15_5.py', 'market_registry.py', 'monitoring.py',
    'observations.py', 'order_close.py', 'region_adapter.py', 'region_source.py',
    'regional_public.py', 'runtime.py', 'scheduler.py', 'selective_sources.py',
    'shadow_worker.py', 'simulation.py', 'smart.py', 'sources.py', 'uk_retirement.py',
)

LOOTBAR_CALLER_SCOPE='fc-lootbar-183-caller-20261111'
LOOTBAR_CALLER_NAMES=tuple('source/'+n for n in ('snapshot_layer.py','server_quote_job.py','fc27_cloud_worker.py','collect_lootbar.sh'))
LOOTBAR_CALLER_SOURCE='fc27_cloud_browser/collect_lootbar.sh'
LOOTBAR_CALLER_EXTRA={'source/collect_lootbar.sh':'/opt/fc27-cloud-browser/collect_lootbar.sh'}
LOOTBAR_CALLER_REPOSITORY_SOURCES={'source/collect_lootbar.sh':LOOTBAR_CALLER_SOURCE}
for _name in ('lootbar_server_collector.py','background.js'):
    _candidate='source/lootbar-collector/'+_name
    LOOTBAR_CALLER_EXTRA[_candidate]='/opt/fc27-cloud-browser/collector/'+_name
    LOOTBAR_CALLER_REPOSITORY_SOURCES[_candidate]='releases/ops/pricing-recovery-20261023/fc_residency/source/'+_name
    LOOTBAR_CALLER_NAMES+=(_candidate,)

CURVE_V6_COLLECTION_TARGETS = {
    **LOOTBAR_CALLER_EXTRA,
    'source/collect_competitor.sh': '/opt/fc27-cloud-browser/collect_competitor.sh',
    'source/collector/collect_competitor_browser.py': '/opt/fc27-cloud-browser/collector/collect_competitor_browser.py',
}
CURVE_V6_REPOSITORY_SOURCES = {
    **LOOTBAR_CALLER_REPOSITORY_SOURCES,
    'source/collect_competitor.sh': 'fc27_cloud_browser/collect_competitor.sh',
    'source/collector/collect_competitor_browser.py': 'fc27_cloud_browser/collect_competitor_browser.py',
}
CURVE_V6_EXECUTABLES = ('source/collect_lootbar.sh', 'source/collect_competitor.sh')
CURVE_V6_PROTECTED = (
    '/opt/fs-sports-outbound/collect_fc_u4gm.py',
    '/opt/fs-exact-range-20261001/order_facts_runtime.py',
    '/opt/fs-exact-range-20261001/order_facts_source.py',
    '/opt/fs-exact-range-20261001/order_facts.py',
    '/opt/fs-hermes-fc/shared_es_facts.py',
    '/opt/fs-hermes-fc/order_attribution.py',
)

THREE_PLATFORM_SCOPE='fc-pricing-three-platform-20261110'
THREE_PLATFORM_MODULES=('platforms.py','legacy_simulation/platform_v2_engine.py',
                        'legacy_simulation/platform_v2_financial.py')
THREE_PLATFORM_TARGET_COUNT=TARGET_COUNT+2*len(THREE_PLATFORM_MODULES)
CURVE_V6_TARGET_COUNT = (len(CURVE_V6_TOP_LEVEL) + len(CURVE_V6_COLLECTION_TARGETS)
                         + 2 * len(CURVE_V6_CHANGED_MODULES + CURVE_V6_MODULES))
MONITOR_SQLITE_CANDIDATE='source/monitor-runtime/libsqlite3.so.0'
MONITOR_SQLITE_SOURCE='/opt/auth-portal/registration-runtime-deps/sqlite-3.53.4/lib/libsqlite3.so.3.53.4'
MONITOR_SQLITE_SHA='d3d896ba27628b174c67cfc6127c92f29c97b48dc3dfe70c84c5f6c28ca4c5f8'
MONITOR_SQLITE_PROVENANCE={'candidate':MONITOR_SQLITE_CANDIDATE,'source':MONITOR_SQLITE_SOURCE,'sha256':MONITOR_SQLITE_SHA}
THREE_PLATFORM_NEW=frozenset(prefix+'fc_pricing_v3/'+name
    for prefix in ('source/','source/hermes-copy/') for name in THREE_PLATFORM_MODULES)
THREE_PLATFORM_NEW=THREE_PLATFORM_NEW|{MONITOR_SQLITE_CANDIDATE}
THREE_PLATFORM_REPOSITORY_SOURCES={
    'source/pack_bundles_server.py':'fc27_pack_bundles_20261013/src/pack_bundles_server.py',
    'source/pack_bundles.html':'fc27_pack_bundles_20261013/web/index.html',
    'source/monitor-hooks.py':'releases/fc-coins/monitor-health-20261020/source/hooks.py',
    'source/monitor-collector.py':'releases/fc-coins/prewrite-recovery-20261012/source/monitor/collector.py'}
THREE_PLATFORM_EXTRA={
    'source/pack_bundles_server.py':'/opt/fc27-pack-bundles/pack_bundles_server.py',
    'source/pack_bundles.html':'/var/www/dashboard/modules/sports/bundles/index.html',
    'source/monitor-hooks.py':'/opt/fc-ops-readonly-monitor/hooks.py',
    'source/monitor-collector.py':'/opt/fc-ops-readonly-monitor/collector.py',
    MONITOR_SQLITE_CANDIDATE:'/opt/fc-ops-readonly-monitor/runtime/sqlite-3.53.4/lib/libsqlite3.so.0'}
THREE_PLATFORM_NAMES=tuple(prefix+'fc_pricing_v3/'+name
    for prefix in ('source/','source/hermes-copy/') for name in (
        'adapters.py','api.py','business_source.py','daily.py','engine.py','financial.py','ledger.py',
        'legacy_simulation/__init__.py','monitoring.py','order_close.py','runtime.py','scheduler.py',
        'selective_sources.py','simulation.py','smart.py','sources.py','uk_retirement.py',
        *THREE_PLATFORM_MODULES))
THREE_PLATFORM_NAMES+=tuple('source/'+name for name in ('automation_policy.py','coin_all_sync_job.py',
    'fc-pricing-v3.js','fc27-coins.html','fc27_cloud_worker.py','player_sync_job.py','pricing_sources.py','pricing_simulation.py','read_only_status.py','probe_worker.py','reconcile_original.py'))
THREE_PLATFORM_NAMES+=tuple(THREE_PLATFORM_EXTRA)

COUPON_DISPLAY_SCOPE='fc-pricing-v3-coupon-display-20261109'
COUPON_DISPLAY_SOURCE='fc27_cloud_browser/storefront_monitor.py'
COUPON_DISPLAY_EXTRA={'source/storefront_monitor.py':'/opt/fc27-cloud-browser/storefront_monitor.py'}
COUPON_DISPLAY_NAMES=('source/storefront_monitor.py',)+tuple(prefix+'fc_pricing_v3/'+name
    for prefix in ('source/','source/hermes-copy/') for name in ('smart.py','runtime.py'))
COUPON_DISPLAY_PROTECTED=('/opt/fc27-cloud-browser/local_collection.py',
    '/opt/fs-fc-control/code/manifest.json','/opt/fs-fc-control/code/fc_collection/public_sources.py',
    '/opt/fs-fc-control/code/fc_collection/client.py')

DAILY_SUMMARY_SCOPE='fc-pricing-v3-daily-summary-v2-20261109'
DAILY_SUMMARY_NAMES=('source/hermes_pricing_bridge.py','source/conversation_http.py','source/pricing_operations.py',
                     'source/fc_pricing_v3/api.py','source/hermes-copy/fc_pricing_v3/api.py')

DAILY_REPAIR_SCOPE='fc-pricing-v3-daily-repair-20261109'
DAILY_REPAIR_NAMES=('source/hermes_pricing_bridge.py','source/fc_pricing_v3/daily.py','source/hermes-copy/fc_pricing_v3/daily.py')

COLLECTION_SCOPE='fc-pricing-v3-collection-routing-20261102'
COLLECTION_NAMES=('source/fc_pricing_v3/sources.py','source/hermes-copy/fc_pricing_v3/sources.py','source/server_quote_job.py')

REPAIR_SCOPE='fc-pricing-v3-quote-tool-repair-20261107'
REPAIR_NAMES=('source/server_quote_job.py','source/pricing_operations.py',
              'source/fc_pricing_v3/api.py','source/hermes-copy/fc_pricing_v3/api.py')

QUOTE_FRAGMENT_SCOPE='fc-pricing-v3-quote-fragment-20261108'
QUOTE_FRAGMENT_NAMES=('source/fc27_cloud_api.py','source/pricing_operations.py')

QUOTE_PREVIEW_SCOPE='fc-pricing-v3-quote-preview-20261108'
QUOTE_PREVIEW_NAMES=QUOTE_FRAGMENT_NAMES+('source/repricing_logic.js',)

BIDIRECTIONAL_SCOPE='fc-pricing-smart-bidirectional-20261107'
BIDIRECTIONAL_NAMES=tuple(prefix+'fc_pricing_v3/'+name for prefix in ('source/','source/hermes-copy/') for name in (
    'api.py','business_source.py','daily.py','engine.py','ledger.py','market_registry.py','observations.py',
    'runtime.py','scheduler.py','selective_sources.py','smart.py'))
BIDIRECTIONAL_NAMES+=('source/fc27_cloud_worker.py','source/fc-pricing-v3.js','source/pricing_simulation.py')

DELTA_SCOPE='fc-pricing-v3-smart-decision-20261105'
DELTA_NAMES=tuple(prefix+'fc_pricing_v3/'+name for prefix in ('source/','source/hermes-copy/') for name in (
    'api.py','business_source.py','demand_model.py','engine.py','ledger.py','runtime.py','scheduler.py','selective_sources.py','smart.py'))
DELTA_NAMES+=('source/fc27-coins.html','source/fc-pricing-v3.js','source/pricing_simulation.py')
DELTA_NEW=frozenset(prefix+'fc_pricing_v3/smart.py' for prefix in ('source/','source/hermes-copy/'))
SHADOW_SCOPE = 'fc-pricing-v3-sqlite-shadow-20261026'
SHADOW_NAMES = tuple(prefix + 'fc_pricing_v3/' + name for prefix in ('source/', 'source/hermes-copy/')
                     for name in ('ledger.py', 'scheduler.py', 'simulation.py', 'shadow_worker.py'))
SHADOW_NAMES += ('source/hermes_pricing_bridge.py',)


OPERATING_SCOPE='fc-pricing-v3-daily-program-20261026'
OPERATING_NAMES=tuple('source/'+name for name in (
    'automation_policy.py','fc27_cloud_worker.py','hermes_pricing_bridge.py','pricing_operations.py',
    'server_quote_job.py','snapshot_layer.py','conversation_service.py','conversation_http.py',
    'fc27-coins.html','fc-pricing-v3.js','systemd/fc-pricing-v3-shadow.service'))
OPERATING_NAMES+=tuple(prefix+'fc_pricing_v3/'+name for prefix in ('source/','source/hermes-copy/') for name in (
    '__init__.py','api.py','business_source.py','ledger.py','monitoring.py','observations.py','regional_public.py',
    'runtime.py','scheduler.py','shadow_worker.py','simulation.py','sources.py','selective_sources.py','daily.py'))
OPERATING_NEW=frozenset(prefix+'fc_pricing_v3/'+name for prefix in ('source/','source/hermes-copy/') for name in ('selective_sources.py','daily.py'))


def targets(source):
    rows = {}
    for name in ('collect_p2pah_cost.py', 'automation_policy.py', 'automation_tick.py', 'clear_cache_after_write.py',
                 'clear_cache_after_write.sh', 'coin_all_sync_job.py', 'execute_price.sh',
                 'fc27_cloud_api.py', 'fc27_cloud_worker.py', 'fc27_quote_engine.py',
                 'hermes_pricing_bridge.py', 'itemd2r_reader.py', 'player_sync_job.py', 'price_writer.py', 'pricing_state.py',
                 'pricing_v2.py', 'pricing_sources.py', 'reconcile_original.py', 'reconcile_price.sh',
                 'repricing_logic.js', 'restore_price.sh', 'sync_players.sh', 'server_quote_job.py', 'snapshot_layer.py'):
        rows[name] = '/opt/fc27-cloud-browser/' + name
    rows['fc_shared_admin.py'] = '/opt/fc27-cloud-browser/fc_shared_admin.py'
    for name in ('pricing_operations.py', 'pricing_simulation.py', 'strategy_tools.py'):
        rows[name] = '/opt/fs-hermes-fc/' + name
    rows['conversation_service.py'] = '/opt/fs-hermes-fc/conversation_service.py'
    rows['conversation_http.py'] = '/opt/fs-exact-range-20261001/conversation_http.py'
    for name in ('probe_worker.py', 'read_only_status.py'):
        rows[name] = '/opt/fc-ops-readonly-monitor/' + name
    for name in ('fc27-coins.html', 'fc27-quote-cloud.js', 'fc-pricing-v3.js'):
        rows[name] = '/var/www/dashboard/' + name
    for name in ('fc-pricing-v3.service', 'fc-pricing-v3-shadow.service'):
        rows['systemd/' + name] = '/etc/systemd/system/' + name
    rows.update(module_targets(BASE_MODULES))
    return rows


def three_platform_targets(source):
    return {**targets(source), **module_targets(THREE_PLATFORM_MODULES)}


def curve_v6_targets(source):
    current = targets(source)
    return {
        **{name: current[name] for name in CURVE_V6_TOP_LEVEL},
        **module_targets(CURVE_V6_CHANGED_MODULES + CURVE_V6_MODULES),
        **{name.removeprefix('source/'): path for name, path in CURVE_V6_COLLECTION_TARGETS.items()},
    }


def module_targets(modules):
    rows = {}
    for name in modules:
        relative = 'fc_pricing_v3/' + name
        rows[relative] = '/opt/fc27-cloud-browser/' + relative
        rows['hermes-copy/' + relative] = '/opt/fs-hermes-fc/' + relative
    return rows


def curve_average_targets(source):
    current = targets(source)
    return {**{name:current[name] for name in CURVE_AVERAGE_TOP_LEVEL},
            **module_targets(CURVE_AVERAGE_MODULES)}


def curve_insurance_targets(source):
    return {'coin_all_sync_job.py': targets(source)['coin_all_sync_job.py'],
            **module_targets(('average_discount_v6.py', 'cost_inputs_v6.py', 'pricing_proof_v6.py', 'runtime.py'))}


def curve_weekly_targets(source):
    current=targets(source)
    return {**{name:current[name] for name in ('fc27-coins.html','fc-pricing-v3.js')},
            **module_targets(('api.py','ledger.py','runtime.py','scheduler.py','weekly_ladder.py'))}


def curve_arab_quote_targets(source):
    return module_targets(('market_registry.py',))


ORDER_COST_CHANNEL_REPOSITORY = 'releases/fs-dashboard/dashboard-refresh-20261025/source/channel_source.py'
HOURLY_COST_CHANNEL_BASE = '807cfd5369eb2a2ccf7f06e8e4238dffa9e6251d'
OUTCOMES_MEMORY_CHANNEL_BASE = '3d607b1689481ea15d79dbcd3e8014d2b7b1508e'
ORDER_COST_CHANNEL_OVERLAY = {
    'candidate': 'source/channel_source.py',
    'target': '/opt/fs-hermes-fc/channel_source.py',
    'beforeSha256': '94c5a99edced5c27cd235fd587a8bd7eac86e740597f62063b7449b00f58cb4b',
}
HOURLY_COST_CHANNEL_OVERLAY = dict(ORDER_COST_CHANNEL_OVERLAY,
    beforeSha256='d1263f5e74d5b9a845f1d98258025a9758865a362419dea7d969e76c9872981c')
OUTCOMES_MEMORY_CHANNEL_OVERLAY = dict(ORDER_COST_CHANNEL_OVERLAY,
    beforeSha256='f2193d627a3f08afd14f030e8c8a35d6899c0e9b65cf47f48c6d64abc5d80993')


def _hourly_cost_refresh_parts(source):
    start, end = b'\ndef enrich(', b'\ndef shared_view('
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError('hourly_cost_channel_boundary_changed')
    prefix, refresh = source.split(start)
    refresh, suffix = refresh.split(end)
    return prefix, start + refresh, end + suffix


def hourly_cost_channel_overlay(live, updated, *, repository_before=None, overlay=HOURLY_COST_CHANNEL_OVERLAY):
    """Replace just the verified channel refresh function in the live source."""
    if hashlib.sha256(live).hexdigest() != overlay['beforeSha256']:
        raise ValueError('hourly_cost_channel_baseline_changed')
    prefix, refresh, suffix = _hourly_cost_refresh_parts(live)
    repo_prefix, new_refresh, repo_suffix = _hourly_cost_refresh_parts(updated)
    if repository_before is not None:
        old_prefix, old_refresh, old_suffix = _hourly_cost_refresh_parts(repository_before)
        if old_refresh != refresh:
            raise ValueError('hourly_cost_refresh_function_drift')
        if (old_prefix, old_suffix) != (repo_prefix, repo_suffix):
            raise ValueError('hourly_cost_change_outside_refresh')
    if new_refresh == refresh:
        raise ValueError('hourly_cost_refresh_change_missing')
    return prefix + new_refresh + suffix


ORDER_COST_FC_BASELINES = {
    'source/collect_p2pah_cost.py': '7c60ad5d4dc517b7e6c6b9a93cf6e8fba2f5ef0f2df9fed96411b94335ae351e',
    'source/fc_pricing_v3/business_source.py': 'f1b86fc89b947425b84eba2d7cdcd4ac9f316cf83b2f4e1b6da8a2082773eef5',
    'source/hermes-copy/fc_pricing_v3/business_source.py': 'f1b86fc89b947425b84eba2d7cdcd4ac9f316cf83b2f4e1b6da8a2082773eef5',
}
ORDER_HTTP_COST_REPOSITORY_SOURCES = {
    'source/order_http.py': 'order_global_session_20261021/order_http.py',
    'source/collect_p2pah_cost.py':
        'releases/fc-coins/fc-pricing-v3-20261026/source/collect_p2pah_cost.py',
    'source/collect_p2pah_cost.sh': CURVE_STABILITY_REPOSITORY_SOURCES['source/collect_p2pah_cost.sh'],
}
# Live CAS pins. The candidate reader digest comes from the staged Git blob.
ORDER_HTTP_COST_BASELINES = {
    'source/order_http.py': '4bc456a1146df3934b071c694607f2692424fb9ff8c2724cf5912247ab564256',
    'source/collect_p2pah_cost.py': 'ffff1ea5ee7e5218c47f9a91b451c8f47862bb02c029ed4c8f732e18aae810f8',
    'source/collect_p2pah_cost.sh': '3ed23e6e88b27247164559e06d5884fd3fda57aeb086e9442970ff9da04e65cd',
}

ORDER_COST_CHANNEL_INSERT = (b"        if data.get('include_cost_delivery_rows') is True:\n"
                             b"            data['cost_delivery_rows'] = deliveries\n")


def order_cost_channel_overlay(source):
    if hashlib.sha256(source).hexdigest() != ORDER_COST_CHANNEL_OVERLAY['beforeSha256']:
        raise ValueError('order_cost_channel_baseline_drift')
    anchor = b"        data['sources']['cost'] = cost_info\n"
    if source.count(anchor) != 1 or ORDER_COST_CHANNEL_INSERT in source:
        raise ValueError('order_cost_channel_anchor_drift')
    return source.replace(anchor, anchor + ORDER_COST_CHANNEL_INSERT, 1)


MARKET_PACKAGE_BROWSER_FILES = ('collect_lootbar.sh', 'collect_competitor.sh', 'collector/collect_competitor_browser.py')
MARKET_HERMES_MODULES = ('research.py', 'fs_evidence.py')
MARKET_PACKAGE_REPOSITORY_SOURCES = {
    **CURVE_V6_REPOSITORY_SOURCES,
    **{'source/' + name: 'releases/fs-dashboard/fc-coins-workflow-20261022/source/' + name
       for name in MARKET_HERMES_MODULES},
}
OBSERVER_RETIREMENT_REPOSITORY_SOURCES = {
    'source/research.py': 'releases/fs-dashboard/fc-coins-workflow-20261022/source/research.py',
    'source/market_snapshot.py': 'releases/fs-dashboard/hermes-market-sources-20261015/source/market_snapshot.py',
}
OBSERVER_CACHE_CONTROL_FILES = ('manifest.json', 'fc_collection/package_routes.py', 'fc_collection/package_relay.py')
OBSERVER_CONTROL_FILES = {
    'observer-cache': OBSERVER_CACHE_CONTROL_FILES,
    'observer-status': (*OBSERVER_CACHE_CONTROL_FILES, 'fc_collection/client.py'),
    'observer-retirement': (*OBSERVER_CACHE_CONTROL_FILES, 'fc_collection/contracts.py',
                            'fc_collection/package_reader.py', 'fc_collection/public_sources.py'),
}
WEEKLY_DAILY_TARGETS = {'source/' + name: path for name, path in module_targets(('weekly_daily.py',)).items()}
WEEKLY_LADDER_NAMES = frozenset('source/' + name for name in module_targets(('weekly_ladder.py',)))


def weekly_daily_prerequisites(names, source_manifest):
    # Older exact scopes update the caller but cannot install the sibling module.
    # Bind each installed sibling to the same Git revision as its staged caller.
    required = {}
    for caller in WEEKLY_LADDER_NAMES.intersection(names):
        sibling = caller.replace('weekly_ladder.py', 'weekly_daily.py')
        if sibling in names:
            continue
        digest = source_manifest.get('weeklyDailySha256')
        if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
            raise ValueError('weekly_daily_git_dependency_required')
        required[WEEKLY_DAILY_TARGETS[sibling]] = digest
    return required


WEEKLY_SUPPLY_BASELINES = {
    **dict.fromkeys(WEEKLY_DAILY_TARGETS),
    'source/collect_p2pah_cost.py': 'f8823702d115d2dae103432e325a2de1b07978f6809c8f44d966cff900dfd111',
    **{'source/' + name: '426bc4535a5fda25773d24c616f9e5e5817fd12d453fec4960eb50d59a6d1f89'
       for name in module_targets(('weekly_ladder.py',))},
    'source/fc-pricing-v3.js': 'a83161115e3edb5f715329e13cd1097bf15a0278acbf9e772cec3896a0d89d83',
}
PRICE_PERCEPTION_MODULE = 'price_perception_v6.py'
PRICE_PERCEPTION_NEW = frozenset('source/' + name for name in module_targets((PRICE_PERCEPTION_MODULE,)))

CURVE_RECOVERY_TARGETS = {
    'manual-decision': {
        'fc27_cloud_api.py': '/opt/fc27-cloud-browser/fc27_cloud_api.py',
        'fc-pricing-v3.js': '/var/www/dashboard/fc-pricing-v3.js',
        **{'fc_pricing_v3/' + name: '/opt/fc27-cloud-browser/fc_pricing_v3/' + name
           for name in ('api.py', 'ledger.py', 'runtime.py', 'scheduler.py')},
    },
    'price-perception': module_targets((PRICE_PERCEPTION_MODULE, 'runtime.py')),
    # Update the existing decision engine only. Hermes has a separate runtime baseline.
    'inversion-repair': {
        'fc_pricing_v3/' + name: '/opt/fc27-cloud-browser/fc_pricing_v3/' + name
        for name in (PRICE_PERCEPTION_MODULE, 'runtime.py')
    },
    'original-console': {
        **module_targets(('ledger.py', 'runtime.py')),
        'coin_all_sync_job.py': '/opt/fc27-cloud-browser/coin_all_sync_job.py',
        'automation_tick.py': '/opt/fc27-cloud-browser/automation_tick.py',
    },
    'weekly-supply': {
        **module_targets(('weekly_ladder.py', 'weekly_daily.py')),
        'collect_p2pah_cost.py': '/opt/fc27-cloud-browser/collect_p2pah_cost.py',
        'fc-pricing-v3.js': '/var/www/dashboard/fc-pricing-v3.js',
    },
    'observer-cache': {
        'control-role/' + name: '/opt/fs-fc-control/code/' + name for name in OBSERVER_CONTROL_FILES['observer-cache']
    },
    'observer-status': {
        **{'control-role/' + name: '/opt/fs-fc-control/code/' + name for name in OBSERVER_CONTROL_FILES['observer-status']},
        **{name: '/var/www/dashboard/' + name for name in ('fc-pricing-v3.js', 'fc27-coins.html')},
        **module_targets(('api.py', 'observations.py')),
    },
    'observer-retirement': {
        **{'control-role/' + name: '/opt/fs-fc-control/code/' + name
           for name in OBSERVER_CONTROL_FILES['observer-retirement']},
        **{name: '/var/www/dashboard/' + name for name in ('fc-pricing-v3.js','fc27-coins.html')},
        'fc27_cloud_api.py': '/opt/fc27-cloud-browser/fc27_cloud_api.py',
        'research.py': '/opt/fs-hermes-fc/research.py',
        'market_snapshot.py': '/opt/fs-hermes-fc/market_snapshot.py',
        **module_targets(('api.py', 'competitor_offers.py', 'observations.py', 'selective_sources.py')),
    },
    'market-packages': {
        **{name: '/opt/fs-hermes-fc/' + name for name in MARKET_HERMES_MODULES},
        **{name: '/opt/fc27-cloud-browser/' + name for name in
           ('snapshot_layer.py', 'fc27_cloud_worker.py', 'coin_all_sync_job.py', *MARKET_PACKAGE_BROWSER_FILES)},
        'fc-pricing-v3.js': '/var/www/dashboard/fc-pricing-v3.js',
        'fc27-coins.html': '/var/www/dashboard/fc27-coins.html',
        **module_targets(('api.py', 'competitor_offers.py', 'curve_strategy_v6.py', 'observations.py', 'runtime.py',
                          'selective_sources.py', 'sources.py', 'weekly_ladder.py'))},

    'order-cost': {
        'collect_p2pah_cost.py': '/opt/fc27-cloud-browser/collect_p2pah_cost.py',
        'channel_source.py': ORDER_COST_CHANNEL_OVERLAY['target'],
        **module_targets(('business_source.py',)),
    },
    'order-http-cost': {
        'order_http.py': '/opt/fs-order-session/order_http.py',
        'collect_p2pah_cost.py': '/opt/fc27-cloud-browser/collect_p2pah_cost.py',
        'collect_p2pah_cost.sh': '/opt/fc27-cloud-browser/collect_p2pah_cost.sh',
    },
    'live-order-cost': {
        'collect_p2pah_cost.py': '/opt/fc27-cloud-browser/collect_p2pah_cost.py',
        'snapshot_layer.py': '/opt/fc27-cloud-browser/snapshot_layer.py',
    },
    'shared-order': {
        'collect_p2pah_cost.py': '/opt/fc27-cloud-browser/collect_p2pah_cost.py',
        'snapshot_layer.py': '/opt/fc27-cloud-browser/snapshot_layer.py',
        **module_targets(('business_source.py', 'runtime.py', 'average_discount_v6.py')),
    },
    'round-latency': {
        'fc27_cloud_worker.py': '/opt/fc27-cloud-browser/fc27_cloud_worker.py',
        'snapshot_layer.py': '/opt/fc27-cloud-browser/snapshot_layer.py',
        'collect_p2pah_cost.py': '/opt/fc27-cloud-browser/collect_p2pah_cost.py',
        **module_targets(('business_source.py', 'runtime.py', 'planning_baskets_v6.py')),
    },
    'recent-orders': module_targets(('business_source.py', 'planning_baskets_v6.py', 'runtime.py')),
    'catalogue-inputs': module_targets(('runtime.py',)),
    'hourly-order-cost': {'channel_source.py': HOURLY_COST_CHANNEL_OVERLAY['target'],
                          **module_targets(('scheduler.py', 'business_source.py', 'ledger.py'))},
    'cycle-recovery': {
        'snapshot_layer.py': '/opt/fc27-cloud-browser/snapshot_layer.py',
        **module_targets(('scheduler.py',)),
    },
    'targeted-price-reads': {
        'coin_all_sync_job.py': '/opt/fc27-cloud-browser/coin_all_sync_job.py',
        **module_targets(('business_source.py', 'daily.py')),
    },
    'unit-price-sync': {
        'coin_all_sync_job.py': '/opt/fc27-cloud-browser/coin_all_sync_job.py',
        **module_targets(('curve_strategy_v6.py', 'price_curve.py', 'runtime.py')),
    },
    'bf-cost-guard': {
        'collect_p2pah_cost.py': '/opt/fc27-cloud-browser/collect_p2pah_cost.py',
        **{name: '/var/www/dashboard/' + name for name in ('fc-pricing-v3.js', 'fc27-coins.html')},
        **module_targets(('api.py', 'average_discount_v6.py', 'cost_inputs_v6.py',
                          'curve_strategy_v6.py', 'runtime.py')),
    },
    'bf-fixes': {
        'coin_all_sync_job.py': '/opt/fc27-cloud-browser/coin_all_sync_job.py',
        **{name: '/var/www/dashboard/' + name for name in ('fc-pricing-v3.js', 'fc27-coins.html')},
        **module_targets(('api.py', 'average_discount_v6.py', 'curve_strategy_v6.py', 'price_curve.py', 'runtime.py')),
    },
    'outcomes': module_targets(('business_source.py', 'daily.py')),
    'outcomes-memory': {
        'channel_source.py': OUTCOMES_MEMORY_CHANNEL_OVERLAY['target'],
        'systemd/fc-pricing-v3.service': '/etc/systemd/system/fc-pricing-v3.service',
        **module_targets(('business_source.py', 'daily.py')),
    },
    'cost-incidents': module_targets(('cost_inputs_v6.py', 'ledger.py', 'runtime.py', 'scheduler.py')),
    'shared-evidence': {
        **module_targets(('api.py', 'pricing_proof_v6.py', 'runtime.py')),
        'fc_pricing_v3/business_source.py': '/opt/fc27-cloud-browser/fc_pricing_v3/business_source.py',
    },
}
CURVE_RECOVERY_TARGETS['own-supply-cost'] = CURVE_RECOVERY_TARGETS['order-http-cost']
CURVE_RECOVERY_TARGETS['order-list-retry'] = {
    name: CURVE_RECOVERY_TARGETS['order-http-cost'][name]
    for name in ('collect_p2pah_cost.py', 'collect_p2pah_cost.sh')}
ORDER_COST_SOURCES_BY_RELEASE = {
    'order-http-cost': ORDER_HTTP_COST_REPOSITORY_SOURCES,
    'own-supply-cost': ORDER_HTTP_COST_REPOSITORY_SOURCES,
    'order-list-retry': CURVE_STABILITY_REPOSITORY_SOURCES,
}
# Live hashes after nav-20261201T024309Z (#1427); the list-only follow-up replaces the collector only.
OWN_SUPPLY_COST_BASELINES = {
    'source/order_http.py': '1fddd39095fe7615411e92951428da29dd041c4d5290cb40702059e87b16d392',
    'source/collect_p2pah_cost.py': '2ae36577b4e73cfd9d7facc77c785dc516c43bf2b316ab780a5b69d7d99be1d7',
    'source/collect_p2pah_cost.sh': '22cbc9b578afe74a028703dc771944d43abb08f3a4b269068b3134febab5cb40',
}
CURVE_RECOVERY_SCOPES = {name: 'fc-pricing-v6-recovery-' + name + '-20261119'
                         for name in CURVE_RECOVERY_TARGETS}
CURVE_RECOVERY_SCOPES['outcomes-memory'] = 'fc-pricing-outcomes-memory-20261202'
CURVE_RECOVERY_SCOPES['original-console'] = 'fc-pricing-original-console-recovery-20261202'
CURVE_RECOVERY_SCOPES['weekly-supply'] = 'fc-pricing-weekly-supply-20261201'
CURVE_RECOVERY_SCOPES['own-supply-cost'] = 'fc-pricing-v6-own-supply-cost-20261201'
CURVE_RECOVERY_SCOPES['order-list-retry'] = 'fc-pricing-v6-order-list-retry-20261210'
CURVE_RECOVERY_SCOPES['market-packages'] = 'fc-pricing-v6-market-packages-20261124'
CURVE_RECOVERY_SCOPES['observer-status'] = 'fc-pricing-v6-observer-status-20261124'
CURVE_RECOVERY_SCOPES['observer-cache'] = 'fc-pricing-v6-observer-cache-20261124'
CURVE_RECOVERY_SCOPES['observer-retirement'] = 'fc-pricing-v6-observer-retirement-20261125'
CURVE_RECOVERY_SCOPES['order-http-cost'] = 'fc-pricing-v6-order-http-cost-20261125'
CURVE_RECOVERY_SCOPES['bf-cost-guard'] = 'fc-pricing-v6-bf-cost-guard-20261127'
CURVE_RECOVERY_SCOPES['bf-fixes'] = 'fc-pricing-v6-bf-fixes-20261128'
CURVE_RECOVERY_SCOPES['unit-price-sync'] = 'fc-pricing-v6-unit-price-sync-20261125'
CURVE_RECOVERY_SCOPES['shared-evidence'] = 'fc-pricing-v6-recovery-shared-evidence-20261120'
CURVE_RECOVERY_SCOPES['manual-decision'] = 'fc-pricing-v6-manual-decision-20261212'
CURVE_RECOVERY_SCOPES['price-perception'] = 'fc-pricing-v6-price-perception-20261208'
CURVE_RECOVERY_SCOPES['inversion-repair'] = 'fc-pricing-v6-inversion-repair-20261212'
ORDER_COST_BASELINES_BY_SCOPE = {
    CURVE_RECOVERY_SCOPES['order-http-cost']: ORDER_HTTP_COST_BASELINES,
    CURVE_RECOVERY_SCOPES['own-supply-cost']: OWN_SUPPLY_COST_BASELINES,
    CURVE_RECOVERY_SCOPES['order-list-retry']: {
        'source/collect_p2pah_cost.py': 'cc69af402b1632576e25bdfb67cf46358dfdae0e989bcbac942b29242d909b20',
        'source/collect_p2pah_cost.sh': OWN_SUPPLY_COST_BASELINES['source/collect_p2pah_cost.sh'],
    },
}


def curve_margin_band_targets(source):
    return {'fc-pricing-v3.js': targets(source)['fc-pricing-v3.js'],
            **module_targets(('api.py', 'average_discount_v6.py', 'curve_strategy_v6.py',
                              'ledger.py', 'runtime.py', 'weekly_ladder.py'))}


def curve_market_targets(source):
    return module_targets(('api.py', 'curve_strategy_v6.py', 'ledger.py', 'platforms.py', 'runtime.py'))


def curve_stability_targets(source):
    return {'collect_p2pah_cost.py': targets(source)['collect_p2pah_cost.py'],
            'collect_p2pah_cost.sh': '/opt/fc27-cloud-browser/collect_p2pah_cost.sh',
            'snapshot_layer.py': targets(source)['snapshot_layer.py'],
            'server_quote_job.py': targets(source)['server_quote_job.py'],
            **module_targets(('cost_inputs_v6.py', 'runtime.py'))}


def require_curve_scope_for_imports(name, payload):
    if not name.endswith('.py'):
        return
    # Include local imports inside functions. A stage may import successfully
    # at startup while still failing later on an enabled quote or writer path.
    modules = {filename.removesuffix('.py') for filename in CURVE_V6_MODULES} | {'weekly_ladder'}
    # These symbols live in existing files that have to move with V6 callers.
    curve_symbols = {
        'ledger': {'confirmed_curve_window'},
        'dispatch': {'CURVE_WRITE_PROTOCOL', 'write_protocol', 'validate_curve_send'},
        'coin_all_sync_job': {'curve_admin_manager', 'curve_catalog_plan', 'curve_result',
                             'curve_writer_capabilities', 'reconcile_curve_catalog'},
    }
    watched = modules | set().union(*curve_symbols.values())
    if not any(symbol.encode('ascii') in payload for symbol in watched):
        return
    for node in ast.walk(ast.parse(payload, filename=name)):
        if isinstance(node, ast.ImportFrom):
            aliases = {alias.name for alias in node.names}
            module = node.module or ''
            if module == 'fc_pricing_v3' or (node.level == 1 and not module):
                missing = modules.intersection(aliases)
            elif module == 'coin_all_sync_job' or module.startswith('fc_pricing_v3.') or (
                    node.level == 1 and '/fc_pricing_v3/' in '/' + name):
                module = module.removeprefix('fc_pricing_v3.')
                missing = {module} if module in modules else curve_symbols.get(module, set()).intersection(aliases)
            else:
                missing = set()
        elif isinstance(node, ast.Import):
            missing = modules.intersection(alias.name.removeprefix('fc_pricing_v3.') for alias in node.names
                                           if alias.name.startswith('fc_pricing_v3.'))
        else:
            continue
        if missing:
            raise ValueError('curve_v6_scope_required:' + name + ':' + ','.join(sorted(missing)))


CURVE_REVIEW_SCOPE = 'fc-pricing-v6-closeout-review-20261117'
CURVE_REVIEW_TARGET_COUNT = 4


def curve_review_targets(source):
    return module_targets(('monitoring.py', 'weekly_ladder.py'))
