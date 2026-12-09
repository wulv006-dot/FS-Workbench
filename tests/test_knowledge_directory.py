import json
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import knowledge_directory as directory
import pr_fast


class KnowledgeDirectoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.files = {}
        self.index = dict(contract=directory.catalog.CONTRACT, release='test', release_state='candidate',
                          source_commit=None, base_commit='a' * 40, entries=[])
        self.put('docs/rule.md', b'# Rule\n## Current\nCurrent text\n## Old\nOld text\n')
        self.identity = 'fc.pricing.constraints'
        source = dict(path='docs/rule.md', hash_basis='utf8_lf',
                      sha256=directory.digest((self.root / 'docs/rule.md').read_bytes()))
        self.row = dict(id=self.identity, revision='new', layer='current', status='effective', authority='git',
                        modules=['FC27'], owner='fixture', provenance=['fixture'], supersedes=[],
                        effective_at='2026-01-01', source=dict(source, selector=dict(start='## Current', end='## Old')))
        self.old = dict(self.row, layer='archive', status='archived', revision='old',
                        source=dict(source, selector=dict(start='## Old')))
        self.index['entries'] = [self.row, self.old]

    def put(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.files[name] = []

    def render(self):
        self.put(directory.INDEX, json.dumps(self.index).encode())
        self.put('knowledge/README.md', b'[Directory](./CATALOG.md)')
        manual = {'knowledge/README.md': ('主题', '问题', '导航', '读原文')}
        with patch.object(directory, 'inventory', return_value=self.files), patch.object(directory, 'MANUAL', manual):
            return directory.build(self.root)

    def test_every_committed_index_revision_has_its_own_state_and_exact_source_link(self):
        index = json.loads((ROOT / directory.INDEX).read_bytes())
        expected = [(r['id'] + '@' + r['revision'], r['layer'] + '/' + r['status'], r['source']['path'])
                    for r in index['entries']]
        doc = (ROOT / directory.MAIN).read_text(encoding='utf-8')
        actual = [(identity, state, posixpath.normpath(posixpath.join('knowledge', unquote(link.split('#')[0]))))
                  for state, identity, link in re.findall(r'^\| [^|\n]+ \| `([^`]+/[^`]+)` \| `([^`]+@[^`]+)` \| [^|\n]+ \| \[[^]]+\]\(([^)]+)\) \|$', doc, re.M)]
        self.assertCountEqual(expected, actual)
        history = (ROOT / directory.HISTORY).read_text(encoding='utf-8')
        manifests = list((ROOT / directory.REVIEWED).glob('*/record.json'))
        reviewed_hits = dict(directory.root_search_rows(ROOT, index['entries']))['审核历史记录']
        self.assertCountEqual([line.rsplit(' | ', 1)[-1] for line in reviewed_hits],
                              [p.relative_to(ROOT).as_posix() for p in manifests])
        for p in manifests:
            self.assertEqual(1, history.count('(' + p.relative_to(ROOT / 'knowledge').as_posix() + ')'))

    def test_current_and_archive_same_id_link_to_different_passages_and_candidate_stays_separate(self):
        self.index['entries'].append(dict(self.row, layer='candidate', status='pending', revision='todo'))
        doc = self.render()[directory.MAIN]
        ordinary, candidate = doc.split('## 候选 ·')
        self.assertIn('fc.pricing.constraints@new`', ordinary)
        self.assertIn('../docs/rule.md#current)', ordinary)
        self.assertNotIn('fc.pricing.constraints@todo', ordinary)
        self.assertNotIn('fc.pricing.constraints@old', ordinary)
        self.assertIn('candidate/pending', candidate)
        self.assertIn('../docs/rule.md#old)', candidate.split('## 归档 ·')[1])

    def cli(self, *args):
        output = StringIO()
        with patch.object(sys, 'argv', ['knowledge_directory', *args]), redirect_stdout(output):
            directory.main()
        return output.getvalue()

    def test_find_prints_utf8_even_with_cp936_stdio(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / 'tools/knowledge_directory.py'), '--find', 'fs.customer.lifecycle'],
            cwd=ROOT, env={**os.environ, 'PYTHONIOENCODING': 'cp936'}, capture_output=True, check=True)
        self.assertIn('五层索引修订', result.stdout.decode('utf-8'))

    def test_find_prefers_revisions_and_preserves_source_sections_and_inventory_scope(self):
        self.index['entries'] = [self.old, dict(self.row, layer='candidate', status='pending', revision='draft'), self.row]
        self.put(directory.INDEX, json.dumps(self.index).encode())
        self.put(directory.HISTORY, b'# History\n')
        self.put('knowledge/note.md', b'# Procurement notes\n')
        manual = {'knowledge/note.md': ('采购', '方法', '取数说明', '核适用条件')}
        with patch.object(directory, 'ROOT', self.root), patch.object(directory, 'MANUAL', manual), \
                patch.object(directory.external, 'tracked_documents', return_value={'docs/rule.md': 'c' * 40}):
            output = self.cli('--find', self.identity)
            revisions, external = output.split('根外原件  1 / 1')
            hits = [s for s in revisions.splitlines() if s.startswith(self.identity)]
            self.assertEqual([s.split('（')[0] for s in hits], [
                self.identity + '@new | current/effective', self.identity + '@draft | candidate/pending',
                self.identity + '@old | archive/archived'])
            self.assertIn('docs/rule.md | 选段 Current', hits[0])
            self.assertIn('docs/rule.md | 选段 Old', hits[2])
            self.assertIn('五层索引原文', external)
            self.assertIn('五层索引修订  1 / 3', self.cli('--find', 'Rule 金币定价 @old'))
            self.assertIn('无独立 ID | 取数说明', self.cli('--find', 'procurement NOTES'))
            self.assertIn('两个知识根以外的在册资料共 1 份', self.cli('--inventory'))

    def test_find_reviewed_method_and_request_return_the_historical_manifest(self):
        manifest = next((ROOT / directory.REVIEWED).glob('*/skills/data-storytelling/SKILL.md')).parents[2] / 'record.json'
        record = json.loads(manifest.read_bytes())
        path = manifest.relative_to(ROOT).as_posix()
        with patch.object(directory.external, 'tracked_documents', return_value={}):
            for query in ['reviewed data-storytelling', record['request_id'], record['request_id'][:12], record['candidate_id']]:
                with self.subTest(query=query):
                    output = self.cli('--find', query)
                    before, history = output.split('审核历史记录  ')
                    self.assertNotIn(path, before)
                    self.assertIn('历史 skill/reusable', history)
                    self.assertIn(path, history)

    def test_all_layers_validate_their_hash_selector_and_layer_status(self):
        for field, value, error in [('sha256', '0' * 64, '哈希'), ('selector', {'start': 'absent'}, 'section_conflict')]:
            with self.subTest(field=field), patch.dict(self.old['source'], {field: value}):
                with self.assertRaisesRegex(ValueError, error):
                    self.render()
        with patch.dict(self.old, status='effective'), self.assertRaisesRegex(ValueError, '状态组合'):
            self.render()
        with patch.dict(self.old, layer='current', status='effective'), self.assertRaisesRegex(ValueError, '多个现行'):
            self.render()

    def test_index_cannot_promote_reviewed_material_or_use_directory_as_authority(self):
        for name in [directory.REVIEWED + 'a' * 64 + '/skills/pkg/SKILL.md', directory.MAIN,
                     directory.HISTORY, 'knowledge/CANDIDATES.md']:
            with self.subTest(name=name):
                with patch.dict(self.files, {name: []}), patch.dict(self.row['source'], path=name):
                    with self.assertRaisesRegex(ValueError, '不能作为|只供审核'):
                        directory.indexed_rows(self.root, self.index, self.files)

    def test_archived_proposal_can_link_back_to_its_candidate_register(self):
        name = 'knowledge/CANDIDATES.md'
        self.put(name, b'# Register\n## Old\nArchived proposal\n')
        self.old['source'].update(path=name, sha256=directory.digest((self.root / name).read_bytes()))
        self.assertIn('CANDIDATES.md#old', self.render()[directory.MAIN].split('## 归档 ·')[1])

    def test_new_manual_entry_or_missing_link_fails(self):
        for name in ('FC知识库/new.md', 'knowledge/new.md'):
            with patch.dict(self.files, {name: []}), self.assertRaisesRegex(ValueError, '人工资料分类'):
                self.render()
        for target in ('../docs/missing.md', '../docs/rule.md#absent'):
            with self.assertRaisesRegex(ValueError, '无效目录链接'):
                directory.check_links(self.root, {directory.MAIN: f'[原文]({target})'})

    def test_archive_uses_its_manifest_and_keeps_summary_only_records_out_of_runtime(self):
        request = 'a' * 64
        prefix = directory.REVIEWED + request
        name = prefix + '/record.json'
        asset = prefix + '/skills/pkg/SKILL.md'
        raw = b'# original\n'
        self.put(asset, raw.replace(b'\n', b'\r\n'))
        self.files[asset] = ['i/lf', 'w/crlf']
        package = dict(path='pkg', exists=True, sha256='a' * 64,
                       files=[dict(path='SKILL.md', sha256=directory.digest(raw))])
        record = dict(contract=directory.archive.CONTRACT, request_id=request, candidate_id='skill:fixture',
                      kind='skill', disposition='reusable', packages=[package], modules=['FS'], decision='approve',
                      application='completed_applied', formal_rule_change=False, runtime_activation=False)
        self.put(name, json.dumps(record).encode())
        doc = self.render()
        self.assertNotIn(request, doc[directory.MAIN])
        self.assertIn(f'{request}/record.json)', doc[directory.HISTORY])
        for key in ('runtime_activation', 'formal_rule_change'):
            self.put(name, json.dumps(dict(record, **{key: True})).encode())
            with self.assertRaisesRegex(ValueError, '审核记录状态'):
                self.render()
        self.put(name, json.dumps(record).encode())
        self.files[asset] = ['i/crlf', 'w/crlf']
        with self.assertRaisesRegex(ValueError, '附件哈希'):
            self.render()
        self.files[asset] = ['i/lf', 'w/crlf']
        with patch.dict(self.files, {prefix + '/skills/pkg/extra.css': []}), self.assertRaisesRegex(ValueError, '没有对应'):
            self.render()
        self.files.pop(asset)
        with self.assertRaisesRegex(ValueError, '清单附件重复或缺失'):
            self.render()
        native = dict(record, kind='native', disposition='summary_only', candidate_id='native:4e79b302',
                      packages=[], summary='PRIVATE ORIGINAL SHOULD NEVER BE COPIED')
        self.put(name, json.dumps(native).encode())
        doc = self.render()
        self.assertNotIn(native['summary'], str(doc))
        self.assertIn('历史 `native/summary_only`', doc[directory.HISTORY])

    def test_pr_fast_triggers_for_external_sources_and_both_roots(self):
        self.put(directory.INDEX, json.dumps(self.index).encode())
        for name in ('docs/rule.md', 'knowledge/reviewed/a/record.json', 'FC知识库/new.md'):
            self.assertTrue(pr_fast.knowledge_directory_affected(self.root, [name]))
        self.assertFalse(pr_fast.knowledge_directory_affected(self.root, ['docs/unrelated.md']))
        self.assertIn('knowledge-directory', pr_fast.select(['tools/knowledge_directory_topics.py']))


if __name__ == '__main__':
    unittest.main()
