"""One resumable closeout entry. Native tools and the existing publisher execute actions."""
import argparse
import hashlib
import importlib.util
import json
import re
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

# The CLI and isolated test runner both load this file directly.
_skills_spec = importlib.util.spec_from_file_location('sync_agent_skills', Path(__file__).with_name('sync_agent_skills.py'))
_skills = importlib.util.module_from_spec(_skills_spec)
_skills_spec.loader.exec_module(_skills)
MARKDOWN_LINK = _skills.MARKDOWN_LINK

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / '.agent_runtime/knowledge-closeout/ledger.sqlite3'
NAVIGATION = 'knowledge/navigation.md'
STEPS = ('git_version', 'server_publish', 'load_readback', 'notion_sync')


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def workspace_file(root, relative):
    """Walk each component before accepting a parent segment or opening a file."""
    if relative.startswith('/') or '\\' in relative or ':' in relative or '\0' in relative:
        raise ValueError('closeout_path_boundary:' + relative)
    current = root
    for part in PurePosixPath(relative).parts:
        if part == '..':
            if current == root:
                raise ValueError('closeout_path_boundary:' + relative)
            current = current.parent
            continue
        if not part.rstrip(' .'):
            raise ValueError('closeout_path_boundary:' + relative)
        current = current / part
        try:
            info = current.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('closeout_path_boundary:' + relative)
    return current


def markdown_lines(path):
    """Ignore fenced examples when locating links and headings in the navigation."""
    fence = None
    contents = re.sub(r'<!--.*?(?:-->|$)', '', path.read_text(encoding='utf-8-sig'), flags=re.S)
    for line in contents.splitlines():
        marker = re.match(r'^ {0,3}(`{3,}|~{3,})(.*)$', line)
        if marker:
            delim, rest = marker.groups()
            if not fence:
                fence = delim
            elif delim.startswith(fence) and not rest.strip():
                fence = None
            continue
        if not fence and not line.startswith(('    ', '\t')):
            yield line


def markdown_sections(path):
    lines = list(markdown_lines(path))
    anchors, headings, pending = {}, {}, []
    level = 1
    slugs = set()
    for number, line in enumerate(lines):
        if not line.strip():
            continue
        heading = re.match(r'^ {0,3}(#{1,6})\s+(.+)', line)
        if heading:
            level = len(heading.group(1))
            title = re.sub(r'\s+#+\s*$', '', heading.group(2)).strip().lower()
            slug = re.sub(r'[^\w -]', '', title).replace(' ', '-')
            anchor, suffix = slug, 0
            while anchor in slugs:
                suffix += 1
                anchor = f'{slug}-{suffix}'
            slugs.add(anchor)
            headings[number] = level
            anchors[anchor] = (number, level)
            for name in pending:
                anchors[name] = (number, level)
        markup = re.sub(r'(`+).*?\1', '', line)
        names = re.findall(r"""<a\s+[^<>]*?\b(?:name|id)\s*=\s*["']([^"']+)["']""", markup, re.I)
        for name in names:
            anchors[name] = (number, level)
        if names and not re.sub(r'<[^>]+>', '', markup).strip():
            pending.extend(names)
        else:
            pending.clear()
    return lines, anchors, headings


def cited_passage(sections, fragment):
    lines, anchors, headings = sections
    if not fragment:
        return '\n'.join(lines)
    start, level = anchors[fragment]
    end = next((line for line, depth in headings.items() if line > start and depth <= level), len(lines))
    return '\n'.join(lines[start:end])


def navigation_review(root, changed):
    navigation = workspace_file(root, NAVIGATION)
    if not navigation.is_file():
        if NAVIGATION in changed:
            return dict(path=NAVIGATION, changed_sources=[], invalid_links=[dict(target=NAVIGATION, reason='missing_file')])
        return None
    links = {}
    quote_lines = []
    missing_quote_source = False
    for line in markdown_lines(navigation):
        quote_line = re.match(r'^ {0,3}> ?(.*)$', line)
        if quote_line:
            quote_lines.append(quote_line.group(1))
            continue
        if not line.strip():
            continue
        quote = '\n'.join(quote_lines)
        quote_lines.clear()
        found_source = False
        line = re.sub(r'(`+).*?\1', '', line)
        for match in MARKDOWN_LINK.finditer(line):
            target = next(group for group in match.groups() if group).strip('<>')
            link = urlsplit(target)
            if link.scheme in ('http', 'https', 'mailto'):
                continue
            if link.scheme or link.netloc or unquote(link.path).startswith('/'):
                raise ValueError('closeout_path_boundary:' + target)
            relative = PurePosixPath(NAVIGATION).parent / unquote(link.path)
            document = workspace_file(root, relative.as_posix()) if link.path else navigation
            links.setdefault(document.relative_to(root).as_posix(), []).append((target, unquote(link.fragment), quote))
            if document != navigation:
                found_source = True
        if quote and not found_source:
            missing_quote_source = True
    changed_sources = sorted((links.keys() & set(changed)) - {NAVIGATION})
    if NAVIGATION not in changed and not changed_sources:
        return None
    invalid_links = []
    if missing_quote_source or quote_lines:
        invalid_links.append(dict(target=NAVIGATION, reason='missing_quote_source'))
    to_validate = links if NAVIGATION in changed else changed_sources
    for name in to_validate:
        document = root / name
        sections = None
        for target, fragment, quote in links[name]:
            if not document.is_file():
                invalid_links.append(dict(target=target, reason='missing_file'))
                continue
            if fragment or quote:
                if sections is None:
                    sections = markdown_sections(document)
                if fragment and fragment not in sections[1]:
                    invalid_links.append(dict(target=target, reason='missing_anchor'))
                    continue
                if quote and quote not in cited_passage(sections, fragment):
                    invalid_links.append(dict(target=target, reason='quote_mismatch'))
    return dict(path=NAVIGATION, changed_sources=changed_sources, invalid_links=invalid_links)


def plan(root, base, paths=None):
    root = Path(root)
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    discover = paths is None
    if discover:
        tracked = subprocess.check_output(['git', 'diff', '--no-renames', '--name-only', '-z', base], cwd=root).decode().split('\0')
        new = subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard', '-z'], cwd=root).decode().split('\0')
        paths = sorted(set(tracked + new) - {''})
    catalog_raw = workspace_file(root, 'knowledge/index.json').read_bytes().replace(b'\r\n', b'\n')
    index = json.loads(catalog_raw)
    files = {}
    affected = set()
    if 'knowledge/index.json' in paths:
        old = {}
        if discover:
            prior = subprocess.run(['git', 'show', base + ':knowledge/index.json'], cwd=root, capture_output=True)
            if prior.returncode == 0:
                old = {(r['id'],r['revision']):r for r in json.loads(prior.stdout)['entries']}
            elif not any(x in prior.stderr.decode(errors='replace') for x in ('does not exist in', 'exists on disk, but not in')):
                raise ValueError('closeout_base_index_unreadable')
        for row in index['entries']:
            if old.get((row['id'],row['revision'])) != row:
                affected.add(row['id'])
        current={(r['id'],r['revision']) for r in index['entries']}
        affected.update(key[0] for key in old if key not in current)
    upstream = {}
    for row in index['entries']:
        for item in row.get('provenance', []):
            if isinstance(item, dict) and item.get('kind') == 'business_method_source':
                upstream.setdefault(item['path'], set()).add(row['id'])
    for name in paths:
        affected.update(upstream.get(name, ()))
        path = workspace_file(root, name)
        if '..' in Path(name).parts:
            raise ValueError('closeout_path_boundary')
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        for row in index['entries']:
            if name == row['source']['path']:
                affected.add(row['id'])
    rule_paths = {
        'releases/fs-dashboard/channel-effects-20261021/source/channel_mapping.json',
        'releases/fs-dashboard/channel-effects-20261021/source/channel_source.py',
        'releases/fs-dashboard/fs-business-baseline-20261021/source/coupon_channels.json',
    }
    unmapped_rule_paths = sorted((set(files) & rule_paths) - {row['source']['path'] for row in index['entries']})
    native_prefix = 'releases/fs-dashboard/hermes-server-unify-20261022/'
    native_runtime = any(x.startswith(native_prefix + 'fs_readonly/') or x in
                         {native_prefix + 'fs_native_entry.py', native_prefix + 'patch_factory.py', native_prefix + 'Dockerfile.native',
                          'releases/fs-dashboard/knowledge-layering-20261023/deploy/native_release.py'} for x in files)
    runtime = native_runtime or any(x.startswith('releases/') and Path(x).name in
                  ('business_context.py','controller.py','knowledge_catalog.py','learning_registry.py','learning_service.py','report_method.py') for x in files)
    relevant = runtime or bool(affected) or any(x.startswith(('knowledge/', 'docs/planning/knowledge-layering-20261023/', 'tools/knowledge_closeout')) for x in files)
    business = any(row['id'] in affected and row['layer'] == 'current' for row in index['entries'])
    delivery = runtime or business or 'knowledge/index.json' in files
    steps = ['git_version'] if relevant else []
    if delivery:
        steps += ['server_publish', 'load_readback']
    if relevant:
        steps += ['notion_sync']
    known_conflicts = [r['id'] for r in index['entries'] if r['status'] == 'conflict']
    result = dict(contract='fs-knowledge-closeout-v1', base=base, head=head, files=files,
                  affected_ids=sorted(affected), catalog_sha256=hashlib.sha256(catalog_raw).hexdigest(),
                  unmapped_rule_paths=unmapped_rule_paths, semantic_review_required=bool(unmapped_rule_paths or set(files).intersection(upstream)),
                  known_conflicts=known_conflicts, blocking_conflicts=sorted(set(known_conflicts) & affected),
                  business_rule_confirmation_required=business, production_confirmation_required=delivery,
                  steps=steps, requires_restart=runtime,
                  restart_scope='native_hermes_only_after_approval' if native_runtime else 'existing_scope' if runtime else 'none',
                  notion_pages=['3fc9a8a79c4e81578ed1c5fa218837ea', '3ff9a8a79c4e81bc8a4feb15aab87a5a'],
                  rollback='沿既有publisher原发布ID和前值回滚；保留DB/原任务/账本。Notion只按本变更标识修订自己管理的摘要。',
                  extra_authorities=[], maintenance='老D原凌晨任务不变，使用同一change_id去重；不覆盖人工正文。')
    review = navigation_review(root, files)
    if review is not None:
        result['navigation_review'] = review
        if review['changed_sources'] or review['invalid_links']:
            result['semantic_review_required'] = True
    result['change_id'] = 'KL-' + digest(result)[:24]
    result['notion_candidate'] = dict(change_id=result['change_id'], status='candidate_not_effective',
                                    affected_ids=result['affected_ids'], source_commit=head,
                                    summary='按实际变更/来源/版本、验证、未验证及下一步更新；不得把候选或Git合并写为生产完成。',
                                    known_conflicts=known_conflicts)
    result['plan_sha256'] = digest(result)
    return result


def verify_workspace(db, change_id, root):
    value = json.loads(db.execute('SELECT plan FROM runs WHERE id=?', (change_id,)).fetchone()[0])
    for name, expected in value['files'].items():
        path = workspace_file(Path(root), name)
        if (hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None) != expected:
            raise ValueError('closeout_scope_changed:' + name)
    current = hashlib.sha256(workspace_file(Path(root), 'knowledge/index.json').read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    if current != value['catalog_sha256']:
        raise ValueError('closeout_catalog_changed')


def connect(path=DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,plan TEXT NOT NULL,approval TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS steps(run TEXT,name TEXT,state TEXT NOT NULL,operation_id TEXT NOT NULL,receipt TEXT,PRIMARY KEY(run,name))')
    return db


def register(db, value):
    if digest({k: v for k, v in value.items() if k != 'plan_sha256'}) != value['plan_sha256']:
        raise ValueError('closeout_plan_changed')
    old = db.execute('SELECT plan FROM runs WHERE id=?', (value['change_id'],)).fetchone()
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False)
    if old and old[0] != encoded:
        raise ValueError('closeout_id_conflict')
    with db:
        db.execute('INSERT OR IGNORE INTO runs VALUES(?,?,NULL)', (value['change_id'], encoded))
        for step in value['steps']:
            db.execute('INSERT OR IGNORE INTO steps VALUES(?,?,\'pending\',?,NULL)', (value['change_id'], step, value['change_id'] + ':' + step))
    return value['change_id']


def approve(db, change_id, approval):
    """The calling Codex must establish direct human authorization; files do not grant it."""
    value = json.loads(db.execute('SELECT plan FROM runs WHERE id=?', (change_id,)).fetchone()[0])
    if approval.get('plan_sha256') != value['plan_sha256'] or approval.get('source') != 'direct_user' or not approval.get('message_reference'):
        raise PermissionError('direct_exact_scope_approval_required')
    if value.get('blocking_conflicts'):
        raise ValueError('resolve_affected_knowledge_conflict_before_approval')
    if value.get('navigation_review', {}).get('invalid_links'):
        raise ValueError('resolve_navigation_sources_before_approval')
    if set(approval.get('actions', [])) - set(value['steps']) or approval.get('extra_authorities'):
        raise PermissionError('approval_scope_expansion')
    current = db.execute('SELECT approval FROM runs WHERE id=?', (change_id,)).fetchone()[0]
    text = json.dumps(approval, sort_keys=True, ensure_ascii=False)
    if current and current != text:
        raise PermissionError('approval_changed_reconcile_scope')
    with db:
        db.execute('UPDATE runs SET approval=? WHERE id=?', (text, change_id))


def next_step(db, change_id):
    row = db.execute('SELECT plan,approval FROM runs WHERE id=?', (change_id,)).fetchone()
    value = json.loads(row[0])
    approval = json.loads(row[1]) if row[1] else None
    for name in value['steps']:
        step = dict(db.execute('SELECT * FROM steps WHERE run=? AND name=?', (change_id, name)).fetchone())
        if step['state'] == 'completed':
            continue
        if step['state'] in ('inflight', 'unknown', 'denied', 'failed'):
            return dict(step, next_action='reconcile_original_operation', mutation_allowed=False)
        if not approval or name not in approval['actions']:
            return dict(step, next_action='await_scope_confirmation', mutation_allowed=False)
        return dict(step, next_action='execute_existing_tool_then_readback', mutation_allowed=True,
                    plan_sha256=value['plan_sha256'], catalog_sha256=value['catalog_sha256'])
    return {'state': 'completed', 'change_id': change_id, 'mutation_allowed': False}


def begin(db, change_id, name):
    step = next_step(db, change_id)
    if step.get('name') != name or not step['mutation_allowed']:
        raise PermissionError('closeout_not_admitted')
    with db:
        n = db.execute("UPDATE steps SET state='inflight' WHERE run=? AND name=? AND state IN ('pending','retryable')", (change_id, name)).rowcount
        if n != 1:
            raise ValueError('closeout_concurrent_attempt')
    return step['operation_id']


def notion_candidate(original, summary, change_id):
    start, end = '## 知识同步｜' + change_id, '变更记录结束：' + change_id
    block = start + '\n\n' + summary.strip() + '\n\n' + end
    if start in original or end in original:
        if original.count(start) != 1 or original.count(end) != 1 or block not in original:
            raise ValueError('notion_managed_block_conflict')
        return {'changed': False, 'content': original}
    return {'changed': True, 'content': block + '\n\n' + original}


def record(db, change_id, name, receipt):
    old = db.execute('SELECT * FROM steps WHERE run=? AND name=?', (change_id, name)).fetchone()
    if old is None or receipt.get('operation_id') != old['operation_id']:
        raise ValueError('original_operation_required')
    status = receipt.get('status')
    if status not in ('completed', 'retryable', 'unknown', 'denied', 'failed'):
        raise ValueError('closeout_receipt_status')
    if status == 'completed' and not (receipt.get('readback') and receipt.get('evidence') and receipt.get('scope_verified') is True):
        raise ValueError('closeout_readback_required')
    if status == 'retryable' and receipt.get('no_write_proven') is not True:
        raise ValueError('closeout_unknown_cannot_retry')
    encoded = json.dumps(receipt, sort_keys=True, ensure_ascii=False)
    if old['state'] == 'completed':
        if old['receipt'] != encoded:
            raise ValueError('closeout_completed_receipt_conflict')
        return
    if old['state'] not in ('inflight', 'unknown', 'denied', 'failed'):
        raise ValueError('closeout_receipt_without_original_attempt')
    with db:
        db.execute('UPDATE steps SET state=?,receipt=? WHERE run=? AND name=?', (status, encoded, change_id, name))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['plan', 'approve', 'next', 'begin', 'record'])
    p.add_argument('--base')
    p.add_argument('--change-id')
    p.add_argument('--step', choices=STEPS)
    p.add_argument('--file')
    p.add_argument('--ledger', type=Path, default=DB)
    a = p.parse_args()
    with connect(a.ledger) as db:
        if a.action == 'plan':
            base = a.base or subprocess.check_output(['git', 'merge-base', 'HEAD', 'origin/main'], cwd=ROOT, text=True).strip()
            result = plan(ROOT, base)
            source = ROOT / 'releases/fs-dashboard/knowledge-layering-20261023/source'
            sys.path.insert(0, str(source))
            from knowledge_catalog import select
            index = json.loads((ROOT / 'knowledge/index.json').read_text(encoding='utf-8'))
            effective_ids = [r['id'] for r in index['entries'] if r['layer']=='current' and r['status']=='effective']
            check = select(ROOT, 'knowledge/index.json', result['catalog_sha256'], ['FS', 'FC27', 'reporting', 'marketing'], effective_ids, preview=True)
            if check['status'] != 'available_preview':
                raise ValueError('closeout_knowledge_conflict:' + str(check))
            subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s',
                            'releases/fs-dashboard/knowledge-layering-20261023/tests', '-v'], cwd=ROOT, check=True)
            register(db, result)
        elif a.action == 'approve':
            approve(db, a.change_id, json.loads(Path(a.file).read_text(encoding='utf-8')))
            result = next_step(db, a.change_id)
        elif a.action == 'begin':
            verify_workspace(db, a.change_id, ROOT)
            result = {'operation_id': begin(db, a.change_id, a.step)}
        elif a.action == 'record':
            record(db, a.change_id, a.step, json.loads(Path(a.file).read_text(encoding='utf-8')))
            result = next_step(db, a.change_id)
        else:
            result = next_step(db, a.change_id)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    main()
