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
            result = home.render(page, shell.encode()).decode()
        self.assertNotIn("OLD_", result)
        self.assertIn("<style>KEEP</style>", result)
        self.assertIn('<section class="hero">KEEP</section>', result)
        self.assertNotIn(read, result)
        self.assertIn("watcher.read=()=>homeYesterdayResponse(", result)
        self.assertEqual(result.count('<section id="fs-overview"'), 1)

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
            self.assertEqual(manifest["files"][0]["beforeSha256"], "267e6ee7db304b220c68941857b901d47890e496458864f0c12c66840fd2a36e")
            protected = {row["path"]: row["sha256"] for row in manifest["unchangedRequired"]}
            self.assertEqual(protected, {home.BUSINESS: home.BUSINESS_SHA, home.SHELL: home.SHELL_SHA})
