"""Capture published knowledge inputs for --mmoexp-navigation into private staging on 187."""
import argparse
import ast
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from hashlib import sha256
import re
import zipfile

FS = Path('/var/lib/fs-hermes-fc/fs')
RUNTIME = Path('/opt/fs-hermes-fc')
BASELINE = RUNTIME / 'business-baseline.md'
BASE_PUBLISHER = 'releases/fs-dashboard/channel-effects-20261021/deploy/release_navigation_base.py'
NATIVE_SOURCE = 'releases/fs-dashboard/hermes-server-unify-20261022/fs_readonly/knowledge.py'
HOST_SOURCE = 'releases/fs-dashboard/hermes-conversation-20261018/source/conversation_knowledge.py'
KNOWLEDGE_PUBLISHER = 'releases/fs-dashboard/knowledge-layering-20261023/deploy/release.py'
HISTORY_INPUTS = ('tools/prepare_owner_history_knowledge.py', 'tools/prepare_order_email_knowledge.py',
                 'tools/capture_mmoexp_navigation_snapshot.py', 'knowledge/index.json', NATIVE_SOURCE, HOST_SOURCE,
                 KNOWLEDGE_PUBLISHER, 'releases/fs-dashboard/fs-business-baseline-20261021/deploy/release.py',
                 BASE_PUBLISHER, 'releases/fc-coins/fc-pricing-v3-20261026/deploy/release_readiness.py')
PUBLIC_INPUTS = (
    'knowledge/customer-tracking/BUYER-ID-CANDIDATES.md', 'knowledge/reporting/fc27-monthly/BUSINESS.md',
    'tools/prepare_order_email_knowledge.py', 'tools/capture_mmoexp_navigation_snapshot.py',
    'knowledge/navigation.md', 'knowledge/index.json', 'knowledge/reporting/fc27-monthly/DATA.md',
    'docs/planning/fs-fc-admin-es-20261112/HERMES-V61-CONTRACT.md',
    'docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md', 'docs/ops/HOTFIX.md',
    'releases/fs-dashboard/knowledge-layering-20261023/source/knowledge_catalog.py',
    'releases/fs-dashboard/knowledge-layering-20261023/deploy/release.py',
    'releases/fs-dashboard/fs-business-baseline-20261021/deploy/release.py', BASE_PUBLISHER,
    'releases/fc-coins/fc-pricing-v3-20261026/deploy/release_readiness.py')



def publisher_protection(publisher):
    raw = publisher.read_bytes()
    if sha256(raw).hexdigest() != '1d070ee806caf850ffbbd4f4a884acd2d98a39b6f464f562c1fbb3548707f2de':
        raise ValueError('original_navigation_publisher_required')
    source = ast.parse(raw)
    targets = next(node.value for node in source.body if isinstance(node, ast.Assign)
                   and any(getattr(t, 'id', None) == 'HERMES_TARGETS' for t in node.targets))
    paths = {Path(name) for name in ast.literal_eval(targets).values()}
    paths.update(Path('/opt/fs-exact-range-20261001') / name for name in
                 ('boss_insights.py','fc_deep_model.py','fc_daily.py','fc_daily_model.py','fc_detail.py',
                  'fc_detail_model.py','fc_detail_reader.py','fc_detail_config.json','fc_deep_sources.py','summary_bridge.py'))
    paths.update(map(Path, ('/var/www/dashboard/index.html', '/var/www/dashboard/fs-home/index.html',
                            '/var/www/dashboard/fs-home/navigation.js', '/opt/fs-access-policy/access_policy.py')))
    return paths


def snapshot(guard_paths, *, owner_history=False, refresh_member_routes=False):
    # The deployed reader already enforces no links, regular files, size and stable bytes.
    sys.path.insert(0, str(RUNTIME))
    import knowledge_catalog as catalog

    policy_raw = catalog.read_bound(FS, 'knowledge-load-policy.json')
    policy = json.loads(policy_raw)
    managers = [r for r in policy['task_routes']['routes']
                if (r.get('owner'), r.get('project'), r.get('channel')) == ('wulv', 'FS', 'fs')]
    if policy['task_routes'].get('enabled') is not True or len(managers) != 1:
        raise ValueError('enabled_manager_route_required')
    manager_catalog = managers[0]['catalog']
    data = {'policy.json': policy_raw, 'business-baseline.md': catalog.read_bound(RUNTIME, BASELINE.name)}
    protected = {str(BASELINE): sha256(data['business-baseline.md']).hexdigest()}
    if owner_history or refresh_member_routes:
        guard_paths = guard_paths | {RUNTIME / 'fs_native_knowledge.py', RUNTIME / 'conversation_knowledge.py'}
    routes = [*policy.get('requests', {}).values(), *policy['task_routes']['routes'],
              *policy.get('native', {}).get('routes', [])]
    for route in routes:
        name = route['catalog']
        if not name.startswith('knowledge-releases/'):
            raise ValueError('catalog_outside_immutable_releases')
        if name not in data:
            data[name] = catalog.read_bound(FS, name)
            index = catalog.validate(json.loads(data[name]))
            source_root = index['source_root']
            if index['release_state'] != 'published' or not source_root.startswith('knowledge-releases/'):
                raise ValueError('published_source_tree_required')
            for row in index['entries']:
                if row['layer'] == 'candidate':
                    continue
                path = source_root + '/' + row['source']['path']
                absolute = str(FS / path)
                retain_source = refresh_member_routes or name == manager_catalog
                if path in data:
                    body = data[path]
                elif absolute not in protected or retain_source:
                    body = catalog.read_bound(FS, path)
                    protected[absolute] = sha256(body).hexdigest()
                else:
                    continue
                if name == manager_catalog and (owner_history or refresh_member_routes):
                    source = row['source']
                    normalized = body.replace(b'\r\n', b'\n') if source.get('hash_basis') == 'utf8_lf' else body
                    if sha256(normalized).hexdigest() != source['sha256']:
                        scope = 'owner_history' if owner_history else 'member_retained_manager'
                        raise ValueError(scope + '_live_source_changed:' + row['id'])
                if retain_source and not owner_history:
                    data[path] = body
            protected[str(FS / name)] = sha256(data[name]).hexdigest()
        if protected[str(FS / name)] != route['sha256']:
            raise ValueError('live_route_catalog_changed')
    for f in guard_paths | {RUNTIME / 'knowledge_catalog.py', RUNTIME / 'business_context.py'}:
        raw = catalog.read_bound(f.parent, f.name)
        protected[str(f)] = sha256(raw).hexdigest()
        if f == RUNTIME / 'knowledge_catalog.py':
            data['knowledge_catalog.py'] = raw
    units = ('fs-hermes-fc.service', 'fs-business-range.service')
    runtime = {}
    for unit in units:
        state = subprocess.check_output(['systemctl', 'show', unit, '-p', 'ActiveState'], text=True).strip()
        if state != 'ActiveState=active':
            raise ValueError('knowledge_service_state_changed:' + unit)
        runtime[unit] = {'ActiveState': 'active'}
    if catalog.read_bound(FS, 'knowledge-load-policy.json') != policy_raw:
        raise ValueError('live_policy_changed_during_capture')
    info = dict(captured_at=datetime.now(timezone.utc).isoformat(), protected=protected, runtime=runtime,
                immutable_directories=sorted(p.name for p in (FS/'knowledge-releases').iterdir() if p.is_dir()))
    data['preflight.json'] = json.dumps(info, indent=2).encode('utf-8')
    return data


def public_inputs(index_bytes, refresh_member_routes):
    from prepare_order_email_knowledge import relative
    entries = json.loads(index_bytes)['entries']
    current = [r for r in entries if r['layer'] == 'current' and r['status'] == 'effective']
    if refresh_member_routes:
        extra = {str(relative(r['source']['path'])) for r in current}
    else:
        extra = {'knowledge/customer-tracking/RETENTION-EMAIL.md' for r in current
                 if r['id'] == 'mmoexp.knowledge.navigation'
                 and 'fc.marketing.retention-email' in r.get('source_references', {})}
    return sorted(set(PUBLIC_INPUTS) | extra)


def public_source_pack(root, commit, output, *, owner_history=False, refresh_member_routes=False):
    if not re.fullmatch('[a-f0-9]{40}', commit or ''):
        raise ValueError('full_merged_commit_required')
    def blob(name):
        return subprocess.check_output(['git', 'show', commit + ':' + name], cwd=root)

    index = blob('knowledge/index.json')
    inputs = HISTORY_INPUTS if owner_history else public_inputs(index, refresh_member_routes)
    files = {name: index if name == 'knowledge/index.json' else blob(name) for name in inputs}
    if owner_history:
        from prepare_owner_history_knowledge import public_rows
        from prepare_order_email_knowledge import git_bytes, pinned_module
        publisher = pinned_module(root, commit, KNOWLEDGE_PUBLISHER)
        for row in public_rows(publisher, json.loads(files['knowledge/index.json'])):
            src = row['source']
            content = git_bytes(root, commit, src['path']).replace(b'\r\n', b'\n')
            if sha256(content).hexdigest() != src['sha256']:
                raise ValueError('owner_history_git_source_changed:' + row['id'])
    manifest = json.dumps(dict(commit=commit, files={name: sha256(body).hexdigest() for name, body in files.items()}),
                          sort_keys=True).encode()
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as package:
        package.writestr('navigation-public-files.json', manifest)
        for name, body in files.items():
            package.writestr(name, body)
    print(json.dumps(dict(commit=commit, files=len(files), bytes=output.stat().st_size,
                          sha256=sha256(output.read_bytes()).hexdigest(), manifest_sha256=sha256(manifest).hexdigest())))


def verified_public_reader(root, commit, manifest_sha, *, owner_history=False, refresh_member_routes=False):
    from prepare_order_email_knowledge import bound
    raw = bound(root, 'navigation-public-files.json').read_bytes()
    if sha256(raw).hexdigest() != manifest_sha:
        raise ValueError('navigation_public_manifest_changed')
    manifest = json.loads(raw)
    inputs = HISTORY_INPUTS if owner_history else public_inputs(bound(root, 'knowledge/index.json').read_bytes(), refresh_member_routes)
    if manifest.get('commit') != commit or set(manifest['files']) != set(inputs):
        raise ValueError('navigation_public_source_scope')
    def read(request_root, requested_commit, name):
        if request_root != root or requested_commit != commit or name not in inputs:
            raise ValueError('navigation_public_source_scope')
        body = bound(root, name).read_bytes()
        if sha256(body).hexdigest() != manifest['files'][name]:
            raise ValueError('navigation_public_file_changed:' + name)
        return body
    for name in inputs:
        read(root, commit, name)
    return read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output', type=Path, help='New snapshot directory in private staging on 187')
    mode.add_argument('--public-source-pack', type=Path, help='Export the allowlisted public files and pinned hashes from local Git')
    parser.add_argument('--commit', help='Full merged Git commit for --public-source-pack')
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument('--refresh-member-routes', action='store_true', help='Capture member sources or export current Git sources')
    scope.add_argument('--owner-history', action='store_true', help='Capture policy and hashes only or export the owner history reader pack')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.public_source_pack:
        public_source_pack(root, args.commit, args.public_source_pack, owner_history=args.owner_history,
                           refresh_member_routes=args.refresh_member_routes)
        return
    if args.commit:
        parser.error('--commit is only used with --public-source-pack')
    output = args.output.absolute()
    if FS == output or FS in output.resolve().parents or not output.parent.is_dir():
        raise ValueError('choose_existing_staging_parent_outside_live_tree')
    os.umask(0o077)
    data = snapshot(publisher_protection(root / BASE_PUBLISHER), owner_history=args.owner_history,
                    refresh_member_routes=args.refresh_member_routes)
    output.mkdir(mode=0o700)
    for relative, body in data.items():
        path = output / relative
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_bytes(body)
    print(json.dumps(dict(files=len(data), policy_sha256=sha256(data['policy.json']).hexdigest())))


if __name__ == '__main__':
    main()
