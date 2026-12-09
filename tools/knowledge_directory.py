"""Build or check the offline Git knowledge directory. Run from any directory."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import posixpath
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
LOADER = 'releases/fs-dashboard/knowledge-layering-20261023/source'
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / LOADER)]
import hermes_review_archive as archive
import knowledge_catalog as catalog
import knowledge_external as external
from knowledge_closeout import MARKDOWN_LINK, markdown_lines, markdown_sections, workspace_file
from knowledge_directory_topics import MANUAL, MEMORY_QUESTIONS, QUESTIONS, SKILL_SUBJECTS

INDEX = 'knowledge/index.json'
MAIN = 'knowledge/CATALOG.md'
HISTORY = 'knowledge/CATALOG-REVIEWED.md'
REVIEWED = 'knowledge/reviewed/'
LAYERS = {
    'current': '现行条目',
    'decision': '已确认决定 · 按决定时点解释',
    'experience': '已验证经验 · 核对适用条件和反例',
    'candidate': '候选 · 仅供审核',
    'archive': '归档 · 仅供指定版本回放',
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def document_hash(root, path):
    return digest(workspace_file(root, path).read_bytes().replace(b'\r\n', b'\n'))


def link(label, path, anchor=''):
    target = posixpath.relpath(path, 'knowledge')
    # Keep Chinese filenames searchable and encode Markdown URL delimiters.
    target = ''.join(quote(char, safe='/') if char.isspace() or char in '()#%?<>' else char for char in target)
    return f'[{label}]({target}' + (f'#{anchor}' if anchor else '') + ')'


def inventory(root, sources):
    # Include proposed additions locally as well as tracked files. Ignored private files stay out.
    paths = ['knowledge', 'FC知识库', *sorted(sources)]
    raw = subprocess.check_output(
        ['git', '-c', 'safe.directory=' + str(root.resolve()), '--literal-pathspecs',
         'ls-files', '-z', '--eol', '--cached', '--others',
         '--exclude-standard', '--', *paths], cwd=root)
    files = {}
    for item in raw.decode('utf-8').split('\0'):
        if item:
            eol, name = item.split('\t', 1)
            files[name] = eol.split()[:2]
    return files


def source_link(root, row):
    source = row['source']
    path = archive.relative(source['path']).as_posix()
    if path.startswith(REVIEWED) or path in (MAIN, HISTORY, external.GUIDE, INDEX):
        raise ValueError('目录或审核归档不能作为条目原文: ' + path)
    raw = catalog.read_bound(root, path)
    if source.get('hash_basis') == 'utf8_lf':
        raw = raw.replace(b'\r\n', b'\n')
    if digest(raw) != source['sha256']:
        raise ValueError(f"条目原文哈希不符: {row['id']}@{row['revision']} {path}")
    selector = source.get('selector')
    catalog.extract(raw.decode('utf-8-sig'), selector)
    if not selector:
        return link(PurePosixPath(path).name, path)
    # Non-heading selectors (e.g. buyer identity) link to their enclosing section.
    start = selector['start']
    lines, anchors, headings = markdown_sections(root / path)
    line = next((n for n, content in enumerate(lines) if start in content), -1)
    heading = max((n for n in headings if n <= line), default=-1)
    anchor = next((slug for slug, (n, _) in anchors.items() if n == heading), '')
    return link(start.lstrip('#- '), path, anchor)


def indexed_rows(root, index, files):
    catalog.validate(index)
    rows = defaultdict(list)
    active = {}
    allowed = {layer: {status} for layer, status in catalog.ACTIVE.items()}
    allowed.update(candidate={'pending', 'candidate'}, archive={'archived', 'superseded'})
    for row in index['entries']:
        identity, revision, layer, status = (row[k] for k in ('id', 'revision', 'layer', 'status'))
        if identity not in QUESTIONS:
            raise ValueError('缺少业务问题: ' + identity)
        if status not in allowed[layer] and status != 'conflict':
            raise ValueError(f'未识别的状态组合: {identity} {layer}/{status}')
        if row['source']['path'] == 'knowledge/CANDIDATES.md' and layer not in ('candidate', 'archive'):
            raise ValueError('候选登记页只供审核和归档: ' + identity)
        if row['source']['path'] not in files:
            raise ValueError('Git 缺少条目原文: ' + row['source']['path'])
        if layer == 'current' and status == 'effective':
            if identity in active:
                raise ValueError('同一 ID 有多个现行版本: ' + identity)
            active[identity] = revision
        topic, question = QUESTIONS[identity]
        group = topic if layer == 'current' else LAYERS[layer]
        if status == 'conflict':
            group = '冲突 · 暂停引用并核对原文'
        source = source_link(root, row)
        modules = '、'.join(row['modules'])
        if row.get('context_mode') == 'on_demand':
            modules += '（按需读取）'
        rows[group].append((question, f'| {question} | `{layer}/{status}` | `{identity}@{revision}` | {modules} | {source} |'))
    conflicted = {r['id'] for r in index['entries'] if r['status'] == 'conflict'}
    if active.keys() & conflicted:
        raise ValueError('现行版本存在未解决冲突: ' + ', '.join(sorted(active.keys() & conflicted)))
    for row in index['entries']:
        for identity, revision in row.get('source_references', {}).items():
            if row['layer'] == 'current' and row['status'] == 'effective' and active.get(identity) != revision:
                raise ValueError(f"现行引用缺失或修订不符: {row['id']} -> {identity}@{revision}")
    return rows


def reviewed_rows(root, files):
    owned = set()
    groups = defaultdict(list)
    counts = Counter()
    records = sorted(n for n in files if re.fullmatch(REVIEWED + r'[a-f0-9]{64}/record\.json', n))
    for name in records:
        record = json.loads(workspace_file(root, name).read_bytes())
        folder = posixpath.dirname(name)
        request = posixpath.basename(folder)
        kind, disposition = record['kind'], record['disposition']
        if (record['contract'] != archive.CONTRACT or record['request_id'] != request
                or record['decision'] != 'approve' or record['application'] != 'completed_applied'
                or record['runtime_activation'] is not False or record['formal_rule_change'] is not False
                or kind not in ('native', 'experience', 'skill') or disposition not in ('summary_only', 'reusable')):
            raise ValueError('审核记录状态与原归档合同不符: ' + name)
        owned.add(name)
        counts['records'] += 1
        packages = record.get('packages', [])
        if (kind == 'skill') != bool(packages) or (kind == 'skill' and disposition != 'reusable'):
            raise ValueError('审核记录与冻结包不符: ' + name)
        packages_seen = set()
        assets = []
        for package in packages:
            package_path = archive.relative(package['path']).as_posix()
            if package_path in packages_seen:
                raise ValueError('重复冻结包: ' + package_path)
            packages_seen.add(package_path)
            package_files = package['files']
            prefix = f'{folder}/skills/{package_path}/'
            if type(package['exists']) is not bool or (not package['exists'] and package_files):
                raise ValueError('冻结包删除标记与文件不符: ' + prefix)
            if package['exists'] and not any(item['path'] == 'SKILL.md' for item in package_files):
                raise ValueError('冻结包缺少 SKILL.md: ' + prefix)
            counts['packages'] += 1
            version = package['sha256'][:12]
            for item in package_files:
                asset = prefix + archive.relative(item['path']).as_posix()
                if asset in owned or asset not in files:
                    raise ValueError('清单附件重复或缺失: ' + asset)
                raw = workspace_file(root, asset).read_bytes()
                # Use Git blob line endings. Some original manifests actually pin CRLF.
                if files[asset] == ['i/lf', 'w/crlf']:
                    raw = raw.replace(b'\r\n', b'\n')
                elif files[asset] == ['i/crlf', 'w/lf']:
                    raw = raw.replace(b'\n', b'\r\n')
                if digest(raw) != item['sha256']:
                    raise ValueError('冻结包附件哈希不符: ' + asset)
                if item['path'] == 'SKILL.md':
                    frontmatter = raw.replace(b'\r\n', b'\n').partition(b'\n---\n')[0]
                    match = re.search(rb'^version: *([\w.-]+) *$', frontmatter, re.M)
                    if match:
                        version = match[1].decode('ascii')
                owned.add(asset)
                counts['package_files'] += 1
            state = f'{version}，{len(package_files)} 件' if package['exists'] else '原删除记录'
            entry = link(package_path, prefix + 'SKILL.md') if package['exists'] else package_path
            assets.append(f'{entry}（{state}）')
        if kind == 'skill':
            group = '报告方法与展示' if any(p in ('report-html-authoring', 'data-storytelling') for p in packages_seen) else '业务裁定与证据核对'
            detail = ' '.join(filter(None, [SKILL_SUBJECTS.get(record['candidate_id']), '、'.join(assets)]))
        else:
            group = '经验与脱敏记忆'
            detail = MEMORY_QUESTIONS.get(record['candidate_id'])
            if disposition == 'reusable':
                note = folder + '/NOTE.md'
                if note not in files:
                    raise ValueError('Git 缺少归档方法附件: ' + note)
                note_raw = workspace_file(root, note).read_bytes().replace(b'\r\n', b'\n')
                title = next((s[2:] for s in note_raw.decode('utf-8-sig').splitlines() if s.startswith('# ')), '归档方法')
                owned.add(note)
                counts['notes'] += 1
                detail = f'{link(title, note)}（Git 附件 SHA-256 {digest(note_raw)[:12]}）'
            if not detail:
                raise ValueError('缺少脱敏审核记录的检索主题: ' + record['candidate_id'])
        ref = link(request[:12], name)
        groups[group].append(f"| {detail} | 历史 `{kind}/{disposition}` | {'、'.join(record['modules'])} | {ref} |")
    unmatched = {p for p in files if p.startswith(REVIEWED)} - owned
    if unmatched:
        raise ValueError('归档文件没有对应记录或清单: ' + ', '.join(sorted(unmatched)))
    return groups, counts


def table(lines, heading, header, rows):
    if rows:
        lines.extend(['', '## ' + heading, '', header, '|' + ' --- |' * (header.count('|') - 1), *rows])


def check_links(root, documents):
    for name, content in documents.items():
        for match in MARKDOWN_LINK.finditer(content):
            target = urlsplit(next(g for g in match.groups() if g))
            if target.scheme or target.netloc or target.query or target.path.startswith('/'):
                raise ValueError(f'目录需要仓库相对链接: {name} {target.geturl()}')
            rel = posixpath.join(posixpath.dirname(name), unquote(target.path))
            path = workspace_file(root, rel)
            if path.relative_to(root).as_posix() in documents and not target.fragment:
                continue
            if not path.is_file() or (target.fragment and unquote(target.fragment) not in markdown_sections(path)[1]):
                raise ValueError(f'无效目录链接: {name} {target.geturl()}')


def root_search_rows(root, entries):
    """One result per revision, unregistered document or historical review."""
    titles = {}
    for path in MANUAL.keys() | {r['source']['path'] for r in entries}:
        if path.endswith('.md'):
            with workspace_file(root, path).open(encoding='utf-8-sig') as source:
                titles[path] = next((s[2:].strip() for s in source.read(8192).splitlines() if s.startswith('# ')), '')

    revisions = []
    layers = list(LAYERS)
    for row in sorted(entries, key=lambda r: (layers.index(r['layer']), r['id'], r['revision'])):
        identity, layer, status = row['id'], row['layer'], row['status']
        topic, question = QUESTIONS[identity]
        path = row['source']['path']
        selector = row['source'].get('selector') or {}
        passage = selector.get('start', '').lstrip('#- ')
        scope = '冲突 · 暂停引用' if status == 'conflict' else LAYERS[layer]
        title = titles.get(path)
        fields = [f"{identity}@{row['revision']}", f'{layer}/{status}（{scope}）', topic, question, '、'.join(row['modules']),
                  title if title != passage else '', path, '选段 ' + passage if passage else '']
        revisions.append(' | '.join(filter(None, fields)))
    manuals = [' | '.join(filter(None, ['无独立 ID', kind, topic, question, use, titles.get(path), path]))
               for path, (topic, question, kind, use) in MANUAL.items()]

    # The generated history table already binds each public subject and frozen version to its manifest.
    reviews = []
    for line in catalog.read_bound(root, HISTORY).decode('utf-8-sig').splitlines():
        if line.startswith('## '):
            topic = line[3:]
        elif match := re.search(r'\((reviewed/[a-f0-9]{64}/record\.json)\) \|$', line):
            detail, kind, modules, _ = line[2:-2].split(' | ')
            path = 'knowledge/' + match[1]
            candidate = json.loads(catalog.read_bound(root, path))['candidate_id']
            detail = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', detail)
            reviews.append(' | '.join([kind.replace('`', ''), topic, detail, modules, candidate, path]))
    return [('五层索引修订', revisions), ('无独立 ID 资料', manuals), ('审核历史记录', reviews)]


def build(root):
    index = json.loads(catalog.read_bound(root, INDEX))
    sources = {r['source']['path'] for r in index['entries']}
    files = inventory(root, sources)
    rows = indexed_rows(root, index, files)
    reviewed, counts = reviewed_rows(root, files)
    manual = set(files) - sources - {MAIN, HISTORY, external.GUIDE, INDEX} - {p for p in files if p.startswith(REVIEWED)}
    if manual != MANUAL.keys():
        raise ValueError('人工资料分类须与 Git 一致: ' + ', '.join(sorted(manual ^ MANUAL.keys())))
    readme = workspace_file(root, 'knowledge/README.md')
    entry_targets = [next(g for g in m.groups() if g).strip('<>') for line in markdown_lines(readme)
                     for m in MARKDOWN_LINK.finditer(line)]
    if not any(posixpath.normpath(target) == 'CATALOG.md' for target in entry_targets):
        raise ValueError('知识入口缺少总目录链接')
    layers = Counter(row['layer'] for row in index['entries'])
    distribution = '、'.join(f'{layer} {layers[layer]}' for layer in LAYERS)
    external_count = sum(not p.startswith(('knowledge/', 'FC知识库/')) for p in sources)
    root_files = sum(p.startswith(('knowledge/', 'FC知识库/')) and p not in (MAIN, HISTORY, external.GUIDE) for p in files)
    index_link = link('五层索引', INDEX)
    history_link = link('审核历史与冻结包', HISTORY)
    lines = ['# MMOEXP 业务知识总目录', '',
             f'查今天的业务问题，先找下面四个主题中的 `current/effective` 条目，按游戏、模块、协议和时点核对原文。'
             f'查某次决定、经验、候选或旧操作，按对应状态或完整 `ID@修订` 搜索。查已审技能与记忆，到{history_link}按方法或原请求查。',
             '', '在仓库运行 `python tools/knowledge_directory.py --find "fc.pricing.constraints"`，可将关键词换成题名、'
             '业务问题、修订、方法名或审核编号。多个词用空格隔开。依次显示五层索引修订、无独立 ID 资料、审核历史和根外原件。',
             '', f'{index_link}登记 **{sum(layers.values())} 个修订**（{distribution}），指向 {len(sources)} 份原文，其中 {external_count} 份位于知识目录之外。'
             f'另收录 {len(manual)} 份无独立 ID 的资料，以及 {counts["records"]} 条审核历史。',
             '', f'**盘点范围。** `knowledge/` 和 `FC知识库/` 共有 {root_files} 个 Git 源文件（含索引和审核附件，'
             f'生成目录另计）。五层索引另直接引用 {external_count} 份根外原文。查 Aion2、D4、PoE2、NBA、MLB、Madden、'
             f'WOW 等游戏方法、公开技能和历史资料，见{link("各游戏与共用业务资料", external.GUIDE)}。',
             '', f'**Git 与生产各看什么。** Git 索引发布状态为 `{index["release_state"]}`，索引版本为 `{index["release"]}`。'
             '在获授权的 Hermes 会话先用 `fs_get_knowledge_index` 查本人可见条目，再用 `fs_read_knowledge` '
             '按模块和 ID 读固定版本的正文。历史回放还须核本人可见的历史修订。目录缺项或正文被拒时记为待核。'
             '实际问答采用情况须查同一身份的新会话、读取的正文版本、回答及其出处。业务写入另按原任务授权和操作回执核验。',
             '', '下表的原文链接指向文件或所选段落。逐条的选段起止、来源哈希、决定出处和替代关系见五层索引。']
    header = '| 业务问题 | 层 / 状态 | ID@修订 | 模块 | 原文 |'
    for topic in dict.fromkeys(t for t, _ in QUESTIONS.values()):
        table(lines, topic, header, [line for _, line in sorted(rows[topic])])
    for group in [*list(LAYERS.values())[1:], '冲突 · 暂停引用并核对原文']:
        table(lines, group, header, [line for _, line in sorted(rows[group])])
    manuals = []
    for path in sorted(manual, key=lambda p: (MANUAL[p][0], p)):
        topic, question, role, use = MANUAL[path]
        version = document_hash(root, path)[:12]
        manuals.append(f'| {topic} · {question} | {role} | {use} | `{version}` | {link(PurePosixPath(path).name, path)} |')
    table(lines, '人工入口、方法与交付说明',
          '| 业务问题 | 资料性质 | 怎样使用 | 原文 SHA-256 前 12 位（LF） | 原文 |', manuals)
    lines.extend(['', f'**审核记录。** {history_link}收录 {counts["records"]} 条脱敏记录、{counts["packages"]} 个包清单、'
                  f'{counts["package_files"]} 个包内文件及 {counts["notes"]} 份独立方法附件。按原记录核历史，不进入普通业务规则。',
                  '', '维护时运行 `python tools/knowledge_directory.py --write` 生成目录，运行 '
                  '`python tools/knowledge_directory.py --check` 核对覆盖、状态、原文和附件。'])
    history = ['# MMOEXP 审核历史与冻结包', '', f'{link("返回业务知识总目录", MAIN)}',
               '', '每行均为 Git 中的一次历史审核，原记录标记 `approve`、`completed_applied`、'
               '`formal_rule_change=false`、`runtime_activation=false`。`reusable` 表示当次允许归档方法，'
               '`summary_only` 表示仅存脱敏摘要。查现行知识和本人权限请回总目录。',
               '', '末列链接指向原 `record.json`，目录名是完整原请求 ID。包内文档、示例、脚本与样式按原 '
               '`packages[].files` 清单逐件核对。点包名可打开冻结的技能入口，附件相对于该包定位。'
               '包名后标技能版本（无版本号时为包哈希前 12 位）和文件数。']
    for group, items in sorted(reviewed.items()):
        table(history, group, '| 检索主题或冻结包 | 记录性质 | 原模块 | 原请求 / 清单 |', sorted(items))
    documents = {MAIN: '\n'.join(lines) + '\n', HISTORY: '\n'.join(history) + '\n'}
    return documents


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--write', action='store_true')
    mode.add_argument('--find', metavar='关键词', help='按题名、业务主题、ID、修订、审核编号或路径检索知识和根外原件')
    mode.add_argument('--inventory', action='store_true', help='按来源和资料性质统计根外原件')
    args = parser.parse_args()
    tracked = external.tracked_documents(ROOT)
    if args.find is not None or args.inventory:
        index = json.loads(catalog.read_bound(ROOT, INDEX))
        entries = index['entries']
        if args.inventory:
            print(f'两个知识根以外的在册资料共 {len(tracked)} 份。')
            for label, counts in zip(('来源', '资料性质'), external.counts(tracked, entries)):
                print(label)
                for key, count in sorted(counts.items()):
                    print(f'  {count:4}  {key}')
        else:
            terms = args.find.casefold().split()
            if not terms:
                parser.error('--find 需要至少一个关键词')
            print(f"Git 离线目录（索引发布状态 {index['release_state']}）")
            for group, rows in root_search_rows(ROOT, entries):
                hits = [line for line in rows if all(t in (group + ' ' + line).casefold() for t in terms)]
                print(f'{group}  {len(hits)} / {len(rows)}')
                for line in hits:
                    print(line)
            matches = external.search(tracked, entries, args.find)
            print(f'根外原件  {len(matches)} / {len(tracked)} 份匹配')
            if matches:
                print('资料性质 | 资料或路径日期 | 原文路径 | Git 暂存区版本 | 已登记的 ID@修订及状态（如有）')
            for line in matches:
                print(line)
        return
    documents = build(ROOT)
    documents[external.GUIDE] = external.guide(tracked, link, lambda path: document_hash(ROOT, path))
    check_links(ROOT, documents)
    for name, expected in documents.items():
        path = workspace_file(ROOT, name)
        if args.write:
            path.write_bytes(expected.encode('utf-8'))
        elif not path.is_file() or path.read_text(encoding='utf-8') != expected:
            raise ValueError('总目录缺失或已过期，请运行 --write: ' + name)
    print('知识总目录、审核历史与根外业务资料已' + ('生成' if args.write else '核对'))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    main()
