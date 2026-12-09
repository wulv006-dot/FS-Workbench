"""Scope adapter only: all writes, locks, CAS, backups and rollback use the existing publisher."""
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import stat
from contextlib import closing, contextmanager
from functools import partial
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCOPE = 'knowledge-layering-20261023'
RELEASE = 'knowledge-layering-20261023-1'
RUNTIME = {'runtime/' + n: '/opt/fs-hermes-fc/' + n for n in
           ('business_context.py', 'controller.py', 'knowledge_catalog.py')}
PREFIX = '/var/lib/fs-hermes-fc/fs/knowledge-releases/' + RELEASE + '/'
SHARED_ADMIN_ES = 'fs-fc-admin-es-shared-20261113-r3'
FC_V61 = 'fc-v61-average-discount-20261113-r1'
CUSTOMER_LIFECYCLE = 'users-v4-maintenance-20261125-v1'
NAVIGATION_RELEASE = 'mmoexp-knowledge-navigation'
OWNER_HISTORY_RELEASE = 'fs-owner-history-20261202'
NATIVE_FILE = 'runtime/fs_native_knowledge.py'
HOST_FILE = 'runtime/conversation_knowledge.py'
POLICY_FILE = 'runtime/knowledge-load-policy.json'
FS_ROOT = '/var/lib/fs-hermes-fc/fs/'
HISTORY_TARGETS = {NATIVE_FILE: '/opt/fs-hermes-fc/fs_native_knowledge.py',
                   HOST_FILE: '/opt/fs-hermes-fc/conversation_knowledge.py',
                   POLICY_FILE: FS_ROOT + 'knowledge-load-policy.json'}
PRIVATE_HISTORY_FIELD = 'private_business_history_entry_ids'
HISTORY_HOST_BEFORE = '51c43f9eeb9c27f686bdd576fe00755a29b6e5921826e4677fd9d81d01c776d5'
HISTORY_HOST_AFTER = '02954771ad2ae10a25fbf8738aed63dbbb245ca4ad01e15b37a9f4a72320afdb'
HISTORY_READER_BEFORE = '72291f0b1e9b62999347973f564b7fbfaebd2f2b14391b36da4b8f8b24e0bff7'
HISTORY_READER_AFTER = 'e34e387990f7ac936c73a6c6522931fafb307431eb7333ad301f81908a22e146'
# Digest of the eight approved id/revision/layer/status/canonical path/LF SHA/selector tuples.
HISTORY_FACTS_SHA = 'e0c0d22211f3677aecc6bb13068ce829ed1ac2fe982598b931b2230b5dafe2dc'
NAVIGATION_ID = 'mmoexp.knowledge.navigation'
NAVIGATION_SOURCE = 'knowledge/navigation.md'
PRICING_REFERENCE_SOURCE = 'docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md'
BASELINE_REFERENCE_SOURCE = 'docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md'
NAVIGATION_REFERENCE_SOURCES = {
    'fc.marketing.retention-email': 'knowledge/customer-tracking/RETENTION-EMAIL.md',
    'fs.customer.lifecycle': 'knowledge/customer-tracking/BUYER-ID-CANDIDATES.md',
    'fc.marketing.attribution': BASELINE_REFERENCE_SOURCE,
    'fs.product.identity': BASELINE_REFERENCE_SOURCE,
    'fc.reporting.business': 'knowledge/reporting/fc27-monthly/BUSINESS.md',
    'fs.project.execution': 'docs/ops/HOTFIX.md',
    'fs.learning.methods': BASELINE_REFERENCE_SOURCE,
    'fs.procurement.inputs': BASELINE_REFERENCE_SOURCE,
    'fc.reporting.data': 'knowledge/reporting/fc27-monthly/DATA.md',
    'fs.data.sources': BASELINE_REFERENCE_SOURCE,
    'fc.pricing.constraints': PRICING_REFERENCE_SOURCE,
    'fc.pricing.v3': PRICING_REFERENCE_SOURCE,
    'fs.pricing.parameter-identity': BASELINE_REFERENCE_SOURCE,
}
WEEKLY_PRICING_SECTION = '### 每周定位溢价修复（2026-11-17）'
NAVIGATION_REFERENCE_SECTIONS = {
    'fc.marketing.retention-email': None,
    'fs.customer.lifecycle': {'start': '## 当前取数与维护', 'end': '## 用户分析 v4'},
    'fc.marketing.attribution': {'start': '## 7. 折扣码、订单来源与流量归因', 'end': '## 8. 产品身份和查询边界'},
    'fs.product.identity': {'start': '## 8. 产品身份和查询边界', 'end': '## 9. 客户追踪与按需查证'},
    'fc.reporting.business': None,
    'fs.project.execution': None,
    'fs.learning.methods': {'start': '## 10. Hermes 的学习和决策方法', 'end': '## 11. 废弃规则清单'},
    'fs.procurement.inputs': {'start': '## 4. 履约采购、供应商与成本', 'end': '## 5. Order 统计的用途'},
    'fc.reporting.data': None,
    'fs.data.sources': {'start': '## 1. 取数原则与来源分工', 'end': '## 2. 订单详情与问题原因'},
    'fc.pricing.constraints': {'start': '## 财务、竞品和地区', 'end': WEEKLY_PRICING_SECTION},
    'fc.pricing.v3': {'start': WEEKLY_PRICING_SECTION},
    'fs.pricing.parameter-identity': {'start': '## 6. 金币价格管理：四个同名陷阱', 'end': '## 7. 折扣码、订单来源与流量归因'},
}
READINESS_SOURCE = 'releases/fc-coins/fc-pricing-v3-20261026/deploy/release_readiness.py'
# The original publisher orders candidates lexically; install the reader before switching the policy.
READER_FILE = 'runtime/context/knowledge_catalog.py'
READER_TARGET = RUNTIME['runtime/knowledge_catalog.py']
READER_ORIGINAL_SHA = 'ffd8e82a25fc2a756122418751eaeb41105da944df74b274cf3c2d974f7b33e2'
# The same reviewed context() change in either Git line-ending convention.
READER_PATCH_SHAS = {'03ea0183419316b1b5e83b487f7d898b898c1fe2f31a5034e9605f564142a53e',
                     '5bf511dd43dfdeff5f227fbc3029df6af94089f1590ece3b73a02ded587eb24b'}
BASELINE_CANDIDATE = 'runtime/business-baseline.md'
BASELINE_TARGET = '/opt/fs-hermes-fc/business-baseline.md'
BASELINE_PATCH_CONTRACT = 'fc-v61-current-baseline-patch-v1'
BASELINE_PATCH_CONTRACTS = {
    FC_V61: BASELINE_PATCH_CONTRACT,
    CUSTOMER_LIFECYCLE: 'users-maintenance-current-baseline-patch-v1',
}


def navigation_reader_patch(before, after):
    if before == after:
        return None
    if hashlib.sha256(before).hexdigest() != READER_ORIGINAL_SHA:
        raise ValueError('navigation_reader_live_predecessor_changed')
    after_sha = hashlib.sha256(after).hexdigest()
    if after_sha not in READER_PATCH_SHAS:
        raise ValueError('navigation_reader_unreviewed_change')
    return {'before_sha256': READER_ORIGINAL_SHA, 'after_sha256': after_sha}


def manager_route(policy):
    group = policy.get('task_routes', {})
    matches = [r for r in group.get('routes', []) if
               (r.get('owner'), r.get('project'), r.get('channel')) == ('wulv', 'FS', 'fs')]
    if policy.get('contract') != 'fs-knowledge-load-policy-v1' or group.get('enabled') is not True or len(matches) != 1:
        raise ValueError('navigation_manager_route_required')
    route = matches[0]
    if ('FS' not in route.get('modules', []) or set(route.get('task_types', [])) != {'report', 'data', 'conversation'}
            or not isinstance(route.get('entry_ids'), list) or not route['entry_ids']
            or len(set(route['entry_ids'])) != len(route['entry_ids'])):
        raise ValueError('navigation_manager_route_scope')
    return route


def navigation_references(entry):
    references = entry.get('source_references', {})
    if (not isinstance(references, dict) or set(references) - NAVIGATION_REFERENCE_SECTIONS.keys()
            or any(not isinstance(rev, str) or not re.fullmatch('[a-z0-9][a-z0-9_.-]{0,99}', rev)
                   for rev in references.values())):
        raise ValueError('navigation_reference_scope')
    return references


def check_navigation_references(candidate, commit, original_route, prior_rows, rows, references):
    for identity, revision in references.items():
        previous = [r for r in prior_rows if r['id'] == identity and r['layer'] == 'current']
        current = [r for r in rows if r['id'] == identity and r['layer'] == 'current']
        if (identity not in original_route['entry_ids'] or len(previous) != 1 or len(current) != 1
                or previous[0]['status'] != 'effective' or current[0]['status'] != 'effective'
                or current[0]['revision'] != revision or current[0]['modules'] != previous[0]['modules']
                or ('context_mode' in current[0]) != ('context_mode' in previous[0])
                or current[0].get('context_mode') != previous[0].get('context_mode')
                or not set(current[0]['modules']).intersection(original_route['modules'])
                or current[0]['authority'] != 'git'):
            raise ValueError('navigation_reference_grant_or_revision')
        before, after = previous[0], current[0]
        if before == after:
            continue
        if (before['revision'] == revision or identity + '@' + before['revision'] not in after['supersedes']
                or after.get('source_commit') != commit):
            raise ValueError('navigation_reference_predecessor_changed')
        source = after['source']
        prefix = 'overlay/' + revision + '/'
        canonical_path = NAVIGATION_REFERENCE_SOURCES[identity]
        paths = (prefix + canonical_path, prefix + identity + '/' + canonical_path)
        if (source.get('canonical_path') != canonical_path or source.get('path') not in paths
                or source.get('hash_basis') != 'utf8_lf' or source.get('selector') != NAVIGATION_REFERENCE_SECTIONS[identity]):
            raise ValueError('navigation_reference_git_source')
        raw = (candidate / 'artifact/sources' / source['path']).read_bytes().replace(b'\r\n', b'\n')
        if hashlib.sha256(raw).hexdigest() != source['sha256']:
            raise ValueError('navigation_reference_source_changed')


def check_navigation(manifest, candidate):
    before_raw = (candidate / 'artifact/originals/policy.json').read_bytes()
    original = json.loads(before_raw)
    previous = manager_route(original)
    policy_file = next(r for r in manifest['files'] if r['candidate'] == 'runtime/knowledge-load-policy.json')
    prior_index = (candidate / 'artifact/originals/root/index.json').read_bytes()
    if (hashlib.sha256(before_raw).hexdigest() != policy_file['beforeSha256'] or
            hashlib.sha256(prior_index).hexdigest() != previous['sha256']):
        raise ValueError('navigation_predecessor_cas')
    prior = json.loads(prior_index)
    index_raw = (candidate / 'artifact/index.json').read_bytes()
    index = json.loads(index_raw)
    prefix = 'knowledge-releases/' + manifest['knowledgeRelease']
    if (index.get('source_root') != prefix + '/sources' or index.get('source_commit') != manifest['sourceCommit']
            or index.get('release') != manifest['knowledgeRelease'] or index.get('release_state') != 'published'):
        raise ValueError('navigation_catalog_scope')
    entries = [r for r in index['entries'] if r['id'] == NAVIGATION_ID and r['layer'] == 'current']
    if len(entries) != 1:
        raise ValueError('navigation_current_entry_required')
    entry = entries[0]
    references = navigation_references(entry)
    editable = {NAVIGATION_ID, *references}
    if ([r for r in index['entries'] if r['layer'] != 'current' or r['id'] not in editable] !=
            [r for r in prior['entries'] if r['layer'] != 'current' or r['id'] not in editable]):
        raise ValueError('navigation_catalog_scope')
    check_navigation_references(candidate, manifest['sourceCommit'], previous, prior['entries'], index['entries'], references)
    if (entry.get('context_mode') != 'on_demand' or entry.get('status') != 'effective' or entry.get('modules') != ['FS'] or entry.get('authority') != 'git'
            or entry.get('source_commit') != manifest['sourceCommit']
            or not re.fullmatch('[a-z0-9][a-z0-9_.-]{0,99}', entry['revision'])
            or entry['source'].get('canonical_path') != NAVIGATION_SOURCE
            or entry['source']['path'] != 'overlay/' + entry['revision'] + '/' + NAVIGATION_SOURCE):
        raise ValueError('navigation_git_source_scope')
    previous['catalog'] = prefix + '/index.json'
    previous['sha256'] = hashlib.sha256(index_raw).hexdigest()
    if NAVIGATION_ID not in previous['entry_ids']:
        previous['entry_ids'].append(NAVIGATION_ID)
    if original != json.loads((candidate / 'runtime/knowledge-load-policy.json').read_bytes()):
        raise ValueError('navigation_unrelated_policy_change')


def owner_history_rows(index, ids):
    rows = [r for r in index['entries'] if r['id'] in ids]
    facts = {r['id']: [r['revision'], r['layer'], r['status'],
                       r['source'].get('canonical_path', r['source']['path']), r['source']['sha256'],
                       r['source'].get('selector')] for r in rows}
    raw = json.dumps(facts, sort_keys=True, separators=(',', ':')).encode()
    if (len(rows) != 8 or len(set(ids)) != 8 or any(r['authority'] != 'git' for r in rows)
            or hashlib.sha256(raw).hexdigest() != HISTORY_FACTS_SHA):
        raise ValueError('owner_history_public_revision_or_source_changed')
    return rows


def check_owner_history(manifest, stage):
    original = (stage / 'evidence/policy.json').read_bytes()
    policy = json.loads(original)
    manager = manager_route(policy)
    updated = json.loads((stage / 'candidate' / POLICY_FILE).read_bytes())
    added = manager_route(updated).get(PRIVATE_HISTORY_FIELD)
    if (manager.get(PRIVATE_HISTORY_FIELD, []) != [] or not isinstance(added, list)
            or len(added) != 8 or not all(isinstance(item, str) for item in added)
            or added != sorted(set(added)) or set(added).intersection(manager['entry_ids'])
            or set(added).intersection(manager.get('history_entry_ids', ()))):
        raise ValueError('owner_history_grant_scope')
    manager[PRIVATE_HISTORY_FIELD] = added
    if policy != updated:
        raise ValueError('owner_history_unrelated_policy_change')
    files = {r['candidate']: r for r in manifest['files']}
    protected = {r['path']: r['sha256'] for r in manifest['unchangedRequired']}
    index_raw = (stage / 'evidence/index.json').read_bytes()
    if (hashlib.sha256(original).hexdigest() != files[POLICY_FILE]['beforeSha256']
            or hashlib.sha256(index_raw).hexdigest() != manager['sha256']
            or protected.get(FS_ROOT + manager['catalog']) != manager['sha256']):
        raise ValueError('owner_history_snapshot_cas')
    index = json.loads(index_raw)
    if index.get('release_state') != 'published' or not index.get('source_root', '').startswith('knowledge-releases/'):
        raise ValueError('owner_history_published_index_required')
    for row in owner_history_rows(index, added):
        path = FS_ROOT + index['source_root'] + '/' + row['source']['path']
        if not set(manager['modules']).intersection(row['modules']) or path not in protected:
            raise ValueError('owner_history_source_out_of_scope')
        # The archive-cycle Git blob uses CRLF. Its approved utf8_lf content has the same full text.
        expected = {row['source']['sha256']}
        if row['id'] == 'fs.experience.archive-cycle' and row['source'].get('hash_basis') == 'utf8_lf':
            expected.add('b0c7cc04a4efbde7903567786f1a8a394598bc1325d4f97a779bf4ac322ad89e')
        if protected[path] not in expected:
            raise ValueError('owner_history_protected_source_changed:' + row['id'])
    for route in [*policy.get('requests', {}).values(), *policy['task_routes']['routes'],
                  *policy.get('native', {}).get('routes', [])]:
        if protected.get(FS_ROOT + route['catalog']) != route['sha256']:
            raise ValueError('owner_history_route_catalog_cas')


def owner_history_idle(base, existing_idle, root):
    # The frozen admission fence calls this under the lock shared by both
    # conversation lanes, before both apply and rollback can replace a file.
    existing_idle(root)
    for name, query in (
        ('pricing-reviews/conversations.db', "SELECT 1 FROM turns WHERE state IS NULL OR state NOT IN "
                                             "('completed','failed','cancelled','interrupted') LIMIT 1"),
        ('tasks.sqlite3', "SELECT 1 FROM tasks WHERE state IS NULL OR state NOT IN "
                          "('SUCCEEDED','PARTIAL','FAILED','CANCELLED','TIMED_OUT') LIMIT 1"),
    ):
        database = base.rooted(root, FS_ROOT + name)
        base.no_target_link(database)
        with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=2)) as db:
            if db.execute(query).fetchone():
                raise ValueError('active_or_unknown_material_task')


def targets(manifest):
    if manifest.get('knowledgeRelease', '').startswith(OWNER_HISTORY_RELEASE + '-'):
        files = {r['candidate']: r for r in manifest['files']}
        commit = manifest.get('sourceCommit', '')
        if (not re.fullmatch('[a-f0-9]{40}', commit) or manifest['knowledgeRelease'] != OWNER_HISTORY_RELEASE + '-' + commit
                or manifest.get('scope') != SCOPE or manifest.get('knowledgeOnly') is not True
                or manifest.get('businessWrites') is not False or manifest.get('timersChanged') is not False
                or 'navigationReaderPatch' in manifest or 'baselinePatch' in manifest
                or len(manifest['files']) != len(HISTORY_TARGETS) or {k: v['target'] for k, v in files.items()} != HISTORY_TARGETS
                or (files[HOST_FILE]['beforeSha256'], files[HOST_FILE]['sha256']) != (HISTORY_HOST_BEFORE, HISTORY_HOST_AFTER)
                or (files[NATIVE_FILE]['beforeSha256'], files[NATIVE_FILE]['sha256']) != (HISTORY_READER_BEFORE, HISTORY_READER_AFTER)):
            raise ValueError('owner_history_exact_scope')
        return dict(HISTORY_TARGETS)
    runtime, prefix = RUNTIME, PREFIX
    baseline_contract = None
    if manifest.get('knowledgeOnly') is True:
        commit = manifest.get('sourceCommit', '')
        release = manifest.get('knowledgeRelease', '')
        if (not re.fullmatch('[a-f0-9]{40}', commit) or
                release not in ('fc-reporting-knowledge-20261105-' + commit[:8], SHARED_ADMIN_ES + '-' + commit,
                                FC_V61 + '-' + commit, CUSTOMER_LIFECYCLE + '-' + commit, NAVIGATION_RELEASE + '-' + commit) or
                manifest.get('scope') != SCOPE or manifest.get('businessWrites') is not False or
                manifest.get('timersChanged') is not False):
            raise ValueError('knowledge_only_identity_or_authority')
        runtime = {'runtime/knowledge-load-policy.json': '/var/lib/fs-hermes-fc/fs/knowledge-load-policy.json'}
        prefix = '/var/lib/fs-hermes-fc/fs/knowledge-releases/' + release + '/'
        baseline_contract = BASELINE_PATCH_CONTRACTS.get(release.removesuffix('-' + commit))
    if 'navigationReaderPatch' in manifest:
        patch = manifest['navigationReaderPatch']
        if (manifest.get('knowledgeRelease') != NAVIGATION_RELEASE + '-' + str(manifest.get('sourceCommit'))
                or not manifest.get('knowledgeOnly') or not isinstance(patch, dict)
                or set(patch) != {'before_sha256', 'after_sha256'} or patch['before_sha256'] != READER_ORIGINAL_SHA
                or patch['after_sha256'] not in READER_PATCH_SHAS):
            raise ValueError('navigation_reader_patch_binding')
        reader = [r for r in manifest['files'] if r['candidate'] == READER_FILE]
        if (len(reader) != 1 or (reader[0]['beforeSha256'], reader[0]['sha256']) !=
                (patch['before_sha256'], patch['after_sha256'])):
            raise ValueError('navigation_reader_patch_hash')
        runtime[READER_FILE] = READER_TARGET
    if 'baselinePatch' in manifest:
        if baseline_contract is None:
            raise ValueError('knowledge_baseline_patch_scope')
        patch = manifest['baselinePatch']
        if (not isinstance(patch, dict) or set(patch) != {'contract', 'before_sha256', 'after_sha256'} or
                patch['contract'] != baseline_contract):
            raise ValueError('knowledge_baseline_patch_contract')
        before, after = patch['before_sha256'], patch['after_sha256']
        if (before == after or not all(isinstance(digest, str) and re.fullmatch('[a-f0-9]{64}', digest)
                                      for digest in (before, after))):
            raise ValueError('knowledge_baseline_patch_hash')
        baseline = [row for row in manifest['files'] if row['candidate'] == BASELINE_CANDIDATE]
        if (len(baseline) != 1 or (baseline[0].get('target'), baseline[0].get('beforeSha256'),
                                   baseline[0].get('sha256')) != (BASELINE_TARGET, before, after)):
            raise ValueError('knowledge_baseline_patch_binding')
        runtime[BASELINE_CANDIDATE] = BASELINE_TARGET
    result = {r['candidate']: r['target'] for r in manifest['files']}
    if len(result) != len(manifest['files']) or not runtime.items() <= result.items():
        raise ValueError('knowledge_exact_runtime_targets')
    navigation = manifest.get('knowledgeRelease') == NAVIGATION_RELEASE + '-' + str(manifest.get('sourceCommit'))
    for name, target in result.items():
        if name in runtime:
            continue
        if navigation and (not (name in {'artifact/index.json', 'artifact/originals/root/index.json',
                                         'artifact/originals/policy.json'} or name.startswith('artifact/sources/'))
                           or any(part in ('', '.', '..') or ':' in part for part in name.split('/'))):
            raise ValueError('navigation_immutable_release_boundary')
        if not name.startswith('artifact/') or '..' in Path(name).parts or '\\' in name or target != prefix + name[len('artifact/'):]:
            raise ValueError('knowledge_immutable_release_boundary')
    if result.get('artifact/index.json') != prefix + 'index.json':
        raise ValueError('knowledge_release_index_required')
    return result


def load_base():
    raw = (HERE / 'release_adapter_base.py').read_bytes()
    if hashlib.sha256(raw).hexdigest() != '65794d515f78826e5a23c4c88966c603e1a46dd3c977c3dd0956bc770a581344':
        raise ValueError('existing_adapter_drift')
    spec = importlib.util.spec_from_file_location('existing_knowledge_scope_adapter', HERE / 'release_adapter_base.py')
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    manifest = json.loads((HERE / 'approved-manifest.json').read_text(encoding='utf-8'))
    mapping = targets(manifest)
    owner_history = manifest.get('knowledgeRelease', '').startswith(OWNER_HISTORY_RELEASE + '-')
    if owner_history:
        check_owner_history(manifest, HERE)
    if manifest.get('knowledgeRelease') == NAVIGATION_RELEASE + '-' + str(manifest.get('sourceCommit')):
        check_navigation(manifest, HERE / 'candidate')
    adapter.HERE, adapter.SCOPE, adapter.TARGETS = HERE, SCOPE, mapping
    adapter.NEW = frozenset(r['candidate'] for r in manifest['files'] if r['candidate'].startswith('artifact/')
                            or r['candidate'] == 'runtime/knowledge_catalog.py' and r['beforeSha256'] is None)
    base = adapter.load_base()
    if owner_history:
        base.hermes_quiescent = partial(owner_history_idle, base, base.hermes_quiescent)
    original_group = base.approved_daily_group

    def existing_shared_parent(value, root, item, info):
        # Reuse the deployed user-analytics parent contract without changing permissions.
        return original_group(value, root, item, info) or (
            value.get('scope') == SCOPE
            and item == base.rooted(root, '/var/lib/fs-hermes-fc')
            and (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode)) == (0, 9876, 0o750))

    base.approved_daily_group = existing_shared_parent
    restart = base.restart_for
    if 'navigationReaderPatch' in manifest or owner_history:
        path = HERE / 'release_readiness.py'
        source = path.read_bytes().replace(b'\r\n', b'\n')
        if hashlib.sha256(source).hexdigest() != '334b44da945d02de8f222682add3fabc7737791062dc48a8fd57f72437a8020b':
            raise ValueError('navigation_readiness_adapter_drift')
        readiness = {}
        exec(compile(source, str(path), 'exec'), readiness)
        restart = partial(readiness['restart_with_hermes_readiness'], base, restart)

    def restart_changed_code(value, admission_fence=None):
        if not any((r['candidate'] in RUNTIME or r['candidate'] in (READER_FILE, NATIVE_FILE, HOST_FILE)) and r['sha256'] != r['beforeSha256'] for r in value['files']):
            return
        if admission_fence is None:
            raise ValueError('knowledge_existing_admission_fence_required')
        admission_fence.stop_then_unlock_database()
        restart(dict(value, scope=base.HERMES_WORKER_SCOPE), admission_fence)
        restart(dict(value, scope=base.DEEP_SCOPE), admission_fence)

    base.restart_for = restart_changed_code
    if manifest.get('knowledgeOnly') is True and 'navigationReaderPatch' not in manifest and not owner_history:
        base.knowledge_original_fence = base.hermes_admission_fence

        @contextmanager
        def knowledge_fence(value, root):
            # Drain admission entry, not already-admitted ordinary cost readers.
            # PREPARING/native turns remain covered by the original DB and idle checks.
            import fcntl
            path = base.rooted(root, '/var/lib/fs-hermes-fc/fs/reader-entry.lock')
            base.no_target_link(path)
            fd, db = os.open(str(path), os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)), None
            try:
                info, current = os.fstat(fd), path.stat()
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
                        info.st_uid != os.geteuid() or info.st_mode & 0o077 or
                        (info.st_dev, info.st_ino) != (current.st_dev, current.st_ino)):
                    raise ValueError('unsafe knowledge admission entry')
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                database = base.rooted(root, '/var/lib/fs-hermes-fc/fs/tasks.sqlite3')
                base.no_target_link(database)
                db = sqlite3.connect(database.as_uri() + '?mode=rw', uri=True, timeout=0)
                db.execute('BEGIN IMMEDIATE')
                base.hermes_quiescent(root)
                yield None
            finally:
                try:
                    if db is not None:
                        try:
                            db.rollback()
                        finally:
                            db.close()
                finally:
                    os.close(fd)

        base.hermes_admission_fence = knowledge_fence
    return base


if __name__ == '__main__':
    load_base().main()
