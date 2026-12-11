import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


UI = Path(__file__).resolve().parents[1]
BRIDGE = UI.parent / "releases/fs-dashboard/traffic-hermes-20261017/source-tabs-20261019/release_ui_finish.py"


def load_module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HomeMotionManifest(unittest.TestCase):
    def test_prepares_only_the_management_home_and_preserves_the_shared_shell(self):
        home = load_module(UI / "prepare_home_motion.py")
        shell = b"captured shell"
        page = (b'<script type="module" data-fs-motion-home>\nOLD_JS\nfunction fsPeriodPolicy(){KEEP_SHELL}</script>'
                b'<style>KEEP_STYLE</style><style>\nOLD_CSS\n</style></head>'
                b'<main id="main">\nOLD_OVERVIEW<section id="quick-tools">KEEP_LINKS</section></main>')
        with patch.object(home, "HOME_SHA", home.digest(page)), patch.object(home, "SHELL_SHA", home.digest(shell)):
            result = home.render(page, shell)
            for kept in (b'KEEP_SHELL', b'KEEP_STYLE', b'KEEP_LINKS'):
                self.assertIn(kept, result)
            self.assertNotIn(b'OLD_', result)
            self.assertIn(b'/dashboard/management/config/api/view?period=', result)
            self.assertNotIn(b'homeSnapshotQuery', result)
            self.assertEqual(result.count(b'<section id="fs-overview"'), 1)
            with self.assertRaises(ValueError):
                home.render(page + b'drift', shell)
            with self.assertRaises(ValueError):
                home.render(page, shell + b'drift')

    def test_generated_manifest_is_accepted_by_the_existing_ui_publisher(self):
        home = load_module(UI / "prepare_home_motion.py")
        bridge = load_module(BRIDGE)
        with tempfile.TemporaryDirectory() as folder:
            capture = Path(folder)
            for name in ("active-home.html", "active-shell.js"):
                (capture / name).write_bytes(b"fixture")
            stage = capture / "stage"
            with patch.object(home, "render", return_value=b"<html></html>"):
                home.prepare(capture, stage)
            manifest = json.loads((stage / "manifest.json").read_text())
            bridge.TARGETS = json.loads((stage / "targets.json").read_text())
            publisher = bridge.publisher()
            files = publisher.validate(manifest, stage)
            self.assertEqual([row["target"] for row in files], [home.HOME])
            self.assertEqual(manifest["files"][0]["beforeSha256"], home.digest(b"fixture"))
            protected = {row["path"]: row["sha256"] for row in manifest["unchangedRequired"]}
            self.assertEqual(protected, {home.BUSINESS: home.BUSINESS_SHA, home.SHELL: home.SHELL_SHA})
