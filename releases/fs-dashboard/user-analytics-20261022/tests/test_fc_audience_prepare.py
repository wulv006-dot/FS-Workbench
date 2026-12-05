"""Exercise prepare against real Git blobs and a synthetic capture."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


MODULE = Path(__file__).resolve().parents[1]
REPO = MODULE.parents[2]
BASELINE = '0546de91bf4793b3882e235f70fe7a4b801902de'
ORIGINAL_RELEASE = 'eee46346e956437b2be812b058431ad9c42423fd'
BASELINE_SHA256 = {
    'integration/range_api.py': 'acded378e7e8218c3e206df3fdbda7e3535ea8f68305e090f41c5dfa9ff4ac3d',
    'ui/index.html': 'e8a052586c8e8223df5a97555efad4e6cef40c6f75ac03b3d7bd6b6494fd0d24',
    'source/user_store.py': 'f2389b9b20fc28865a62af37d63e929ff10babdca36fa9876ac6e41a01b6db1f',
    'integration/rbac.py': 'bca4b437a9a5e6d4115de05cb01801e5af491861521df1b6b3846c0146dc40d5',
}
sys.path.insert(0, str(MODULE / 'deploy'))
import release_fc_audience as release


def git(*args):
    return subprocess.check_output(['git', '-C', str(REPO), *args], timeout=20)


class AudiencePrepare(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.capture = Path(work.name) / 'capture'
        self.capture.mkdir()
        self.stage = Path(work.name) / 'stage'
        self.routes = b'location = /dashboard/users/ { return 200; }\n'
        (self.capture / 'navigation.conf').write_bytes(self.routes)

    def write_capture(self, source_hashes):
        before = dict.fromkeys(release.PROTECTED, 'a' * 64)
        for name, (source, target) in release.SOURCES.items():
            if name in release.NEW:
                before[target] = None
            elif target == release.ROUTES:
                before[target] = release.sha(self.routes)
            else:
                before[target] = source_hashes[name]
        (self.capture / 'sha256.json').write_text(json.dumps(before), encoding='utf-8')

    def test_prepare_requires_the_active_baseline_even_if_capture_matches_another_commit(self):
        self.write_capture({name: release.sha(git('cat-file', 'blob', f'{ORIGINAL_RELEASE}:{source}'))
                            for name, (source, target) in release.SOURCES.items()
                            if name not in release.NEW and target != release.ROUTES})
        with self.assertRaisesRegex(ValueError, '^audience_previous_baseline_mismatch: '):
            release.prepare(REPO, ORIGINAL_RELEASE, ORIGINAL_RELEASE, self.capture, self.stage)
        self.assertFalse(self.stage.exists())

    def test_prepare_stages_a_candidate_from_the_exact_active_baseline(self):
        self.write_capture(BASELINE_SHA256)
        head = git('rev-parse', 'HEAD').decode().strip()
        manifest = release.prepare(REPO, head, BASELINE, self.capture, self.stage)
        self.assertEqual(manifest['sourceCommit'], head)
        self.assertFalse(manifest['releaseReady'])
        files = {row['candidate']: row for row in manifest['files']}
        for name, digest in BASELINE_SHA256.items():
            with self.subTest(name=name):
                self.assertEqual(files[name]['beforeSha256'], digest)
                candidate = (self.stage / 'candidate' / name).read_bytes()
                self.assertEqual(files[name]['sha256'], release.sha(candidate))
        for name in ('integration/range_api.py', 'ui/index.html'):
            self.assertIn(b'/dashboard/users/fc-audience/', (self.stage / 'candidate' / name).read_bytes())
        merged_routes = (self.stage / 'candidate/nginx/audience.conf').read_bytes()
        self.assertTrue(merged_routes.startswith(self.routes))
        self.assertIn(b'/dashboard/users/fc-audience/', merged_routes)


if __name__ == '__main__':
    unittest.main()
