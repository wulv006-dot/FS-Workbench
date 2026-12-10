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
    def test_management_switch_round_trips_the_original_entry_and_scripts(self):
        home = load_module(UI / "prepare_home_motion.py")
        native = home.NATIVE
        read = lambda name: (native / name).read_text(encoding="utf-8")
        shell = read("shell.js").encode()
        _, module = home.snapshot_modules(shell)
        module = module.replace(home.SHORTCUTS_OLD, home.SHORTCUTS_NEW)
        old = '\n'.join(read(name) for name in home.MULTIGAME_SOURCES)
        tags = '\n'.join(f'<script src="/dashboard/workspace-assets/workspace-native-20261006-ba0a83afd594/{name}" defer></script>'
                         for name in ('metrics.js', 'snapshot-client.js'))
        page = (tags + '<style>' + read('home-multigame.css') + '</style>' + read('g1/home-multigame.html') +
                '<script type="module">\n' + old + '\n' + module + '\n</script>').encode()
        with patch.object(home, "G1_SHA", home.digest(page)), patch.object(home, "SHELL_SHA", home.digest(shell)):
            on = home.render(page, shell, True)
            self.assertNotIn(b'HOME_READY', on)
            self.assertNotIn(b'homeSnapshotQuery', on)
            self.assertNotIn(b'class LiveSummary', on)
            self.assertIn(b'/dashboard/management/config/api/view?period=', on)
            self.assertEqual(home.render(on, shell, False), page)
            self.assertEqual(home.render(on, shell, True), on)
            self.assertEqual(home.render(page, shell, False), page)
            with self.assertRaises(ValueError):
                home.render(on + b'drift', shell, False)

    def test_replaces_only_the_deployed_home_fragments(self):
        home = load_module(UI / "prepare_home_motion.py")
        read = "watcher.read=path=>readonly(path,'application/json','GET',homeController.signal)"
        shell = ("if(e.status===401||e.status===403){this.current=null;}\nconst id=++epoch;\n const heading=0;\n"
                 "watcher=new LiveSummary(()=>{const day=0;});"+read)
        shipped = shell.replace(" const heading=", " const refreshMotionHome=mountMotionHome({signal:homeController.signal,policy:fsPeriodPolicy(),mainSite:fsMainSite,LiveSummary,halt});\n const heading=")
        shipped = shipped.replace("()=>{const day=", "()=>{refreshMotionHome?.();const day=")
        page = ('<head><style>KEEP</style><style>\nOLD_STYLE\n</style></head>'
                '<main id="main">\n<section>OLD_HOME</section>\n\n<section class="hero">KEEP</section></main>'
                '<script type="module" data-fs-motion-home>\nOLD_JS\n' + shipped + '\n</script>').encode()
        with patch.object(home, "HOME_SHA", home.digest(page)), patch.object(home, "SHELL_SHA", home.digest(shell.encode())):
            result = home.render_legacy(page, shell.encode()).decode()
        self.assertNotIn("OLD_", result)
        self.assertIn("<style>KEEP</style>", result)
        self.assertIn('<section class="hero">KEEP</section>', result)
        self.assertNotIn(read, result)
        self.assertIn("watcher.read=()=>homeYesterdayResponse(", result)
        self.assertEqual(result.count('<section id="fs-overview"'), 1)

    def test_multigame_switch_is_off_by_default_and_replaces_the_whole_overview(self):
        home = load_module(UI / "prepare_home_motion.py")
        read = "watcher.read=path=>readonly(path,'application/json','GET',homeController.signal)"
        shell = ("if(e.status===401||e.status===403){this.current=null;}\nconst id=++epoch;\n const heading=0;\n" +
                 home.SHORTCUTS_OLD + "\nwatcher=new LiveSummary(()=>{const day=0;});" + read)
        shipped = shell.replace(" const heading=", " const refreshMotionHome=mountMotionHome({signal:homeController.signal,policy:fsPeriodPolicy(),mainSite:fsMainSite,LiveSummary,halt});\n const heading=")
        shipped = shipped.replace("()=>{const day=", "()=>{refreshMotionHome?.();const day=")
        page = ('<head><style>KEEP</style><style>\nOLD_STYLE\n</style></head>'
                '<main id="main">\n<section>OLD_HOME</section>\n\n<section class="hero">OLD_HERO</section>\n<section class="workspace-section">'
                '<div id="workspaces" class="workspace-grid">\n<a class="card">KEEP_CARD</a>\n</div>\n</section>'
                '\n<div class="recent-row" hidden>KEEP_RECENT</div></main>'
                '<script type="module" data-fs-motion-home>\nOLD_JS\n' + shipped + '\n</script>').encode()
        with patch.object(home, "HOME_SHA", home.digest(page)), patch.object(home, "SHELL_SHA", home.digest(shell.encode())):
            default = home.render_legacy(page, shell.encode()).decode()
            multigame = home.render_legacy(page, shell.encode(), multigame=True).decode()
            # The switch also accepts the page after #1544 is published, so it can be turned on later.
            published = default.encode()
            with patch.object(home, "SNAPSHOT_HOME_SHA", home.digest(published)):
                later = home.render_legacy(published, shell.encode(), multigame=True).decode()
        # Off: exactly the #1544 snapshot home, no multi-game code.
        self.assertNotIn("homeParseView", default)
        self.assertIn("function homeMonthlyEstimate", default)
        self.assertIn(home.SHORTCUTS_OLD, default)
        # On: the multi-game overview, read-only watcher and the new quick entries.
        for result in (multigame, later):
            self.assertNotIn("OLD_", result)
            self.assertNotIn("function homeMonthlyEstimate", result)
            self.assertIn("function homeParseView", result)
            self.assertIn("watcher.read=()=>homeYesterdayResponse(", result)
            self.assertNotIn(read, result)
            self.assertIn(home.SHORTCUTS_NEW, result)
            self.assertNotIn(home.SHORTCUTS_OLD, result)
            self.assertNotIn('class="hero"', result)
            self.assertIn('<a class="card">KEEP_CARD</a>', result)
            self.assertIn('<div class="recent-row" hidden>KEEP_RECENT</div>', result)
            self.assertEqual(result.count('<section id="fs-overview"'), 1)
            self.assertEqual(result.count('id="refresh"'), 1)
            self.assertEqual(result.count('id="workspaces"'), 1)
            self.assertEqual(result.count('data-fs-motion-home'), 1)
            self.assertNotIn('data-range="today"', result)
        self.assertEqual(multigame, later)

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
