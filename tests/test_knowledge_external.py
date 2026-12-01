import posixpath
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import knowledge_directory as directory
import knowledge_external as external
import pr_fast


class ExternalLibraryTests(unittest.TestCase):
    def test_git_inventory_uses_versioned_paths_and_keeps_the_two_roots_separate(self):
        blob = 'c' * 40
        names = ['knowledge/CATALOG.md', 'FC知识库/README.md', 'docs/planning/含 空格.md',
                 '.claude/skills/example/SKILL.md', external.AION_REPORT]
        stream = ''.join(f'100644 {blob} 0\t{p}\0' for p in names).encode()
        with patch.object(external.subprocess, 'check_output', return_value=stream) as git:
            documents = external.tracked_documents(ROOT)
        args = git.call_args.args[0]
        self.assertIn('--stage', args)
        self.assertNotIn('--others', args)
        self.assertEqual(set(args[args.index('--') + 1:]), {':(icase)*.md', external.AION_REPORT})
        self.assertEqual(documents, dict.fromkeys(names[2:], blob))
        with patch.object(external.subprocess, 'check_output', return_value=stream.replace(b' 0\t', b' 2\t')):
            with self.assertRaisesRegex(ValueError, 'Git 冲突'):
                external.tracked_documents(ROOT)

    def test_all_documents_are_counted_and_new_unreviewed_material_stays_searchable(self):
        names = ['docs/planning/new-game-20300102/notes.md', '.agents/skills/sample/references/checks.md',
                 '.claude/skills/sample/SKILL.md', 'candidates/new-game/README.md',
                 'releases/new-game/skills/examples/SKILL.md', 'docs/planning/new-game-20300102/ACCEPTANCE.md']
        docs = dict.fromkeys(names, 'd' * 40)
        by_root, by_kind = external.counts(docs, [])
        self.assertEqual(by_root['docs/planning'], 2)
        self.assertEqual(sum(by_root.values()), len(names))
        self.assertEqual(sum(by_kind.values()), len(names))
        self.assertEqual(len(by_kind), len(names))
        self.assertIn('用途与时点待核', external.search(docs, [], '2030-01-02 notes')[0])
        for query, path in [('候选 new-game', names[3]), ('技能镜像', names[2]),
                            ('历史资料 examples', names[4]), ('交付档案', names[5])]:
            self.assertIn(path, external.search(docs, [], query)[0])
        self.assertEqual(external.search(docs, [], '没有这个主题'), [])

    def test_search_preserves_each_index_revision_even_on_a_shared_external_file(self):
        docs = {'docs/planning/pricing/CONTRACT.md': '8' * 40}
        refs = [dict(source={'path': next(iter(docs))}, id='fc.pricing.constraints', revision=rev,
                     layer=layer, status=status) for rev, layer, status in
                [('v1', 'archive', 'archived'), ('v2', 'current', 'effective')]]
        results = external.search(docs, refs, 'archive/archived 定价')
        self.assertEqual(len(results), 1)
        self.assertIn('fc.pricing.constraints@v1 archive/archived', results[0])
        self.assertIn('fc.pricing.constraints@v2 current/effective', results[0])
        self.assertIn('逐修订查状态', results[0])

    def test_game_questions_link_to_methods_and_technical_records_are_lookup_only(self):
        docs = dict.fromkeys(set(external.route_map()) | set(external.LOOKUPS), 'e' * 40)
        guide = external.guide(docs, directory.link, docs.__getitem__)
        for game in ('Aion2', 'D4', 'PoE2', 'NBA', 'MLB', 'Madden', 'WOW', 'RS'):
            self.assertIn('| ' + game + ' |', guide)
            self.assertTrue(external.search(docs, [], game))
        for path in external.LOOKUPS:
            self.assertNotIn('](' + posixpath.relpath(path, 'knowledge'), guide)
        self.assertIn(external.AION_REPORT, external.search(docs, [], 'Aion2 三源')[0])
        self.assertIn('原始回查', external.search(docs, [], 'Madden 采集')[0])
        self.assertIn('原始回查', external.search(docs, [], 'MLB 可行性')[0])
        self.assertIn('历史决定与候选并存', guide)
        docs.pop(external.TEAM)
        with self.assertRaisesRegex(ValueError, '缺少 Git 原件'):
            external.guide(docs, directory.link, docs.__getitem__)

    def test_guards_watch_curated_game_methods_and_historical_html(self):
        for path in (external.TEAM, external.AION_REPORT, 'docs/collaboration/NBA-OWNERS-DECISION.md'):
            self.assertTrue(pr_fast.knowledge_directory_affected(ROOT, [path]))
        self.assertEqual(pr_fast.select(['tools/knowledge_external.py']), ['knowledge-directory'])
        with self.assertRaisesRegex(ValueError, '不能作为条目原文'):
            directory.source_link(ROOT, {'source': {'path': external.GUIDE}})


if __name__ == '__main__':
    unittest.main()
