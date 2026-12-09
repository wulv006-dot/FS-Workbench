"""Integration regression for the actual directory command and its output bytes."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class KnowledgeDirectoryCliTests(unittest.TestCase):
    def test_find_prints_utf8_even_with_cp936_stdio(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / 'tools/knowledge_directory.py'), '--find', 'fs.customer.lifecycle'],
            cwd=ROOT, env={**os.environ, 'PYTHONIOENCODING': 'cp936'}, capture_output=True, check=True)
        self.assertIn('五层索引修订', result.stdout.decode('utf-8'))


if __name__ == '__main__':
    unittest.main()
