"""Prepare the P1 home HTML from the observed active page and its resolved ES module."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

UI = Path(__file__).resolve().parent
NATIVE = UI / "modules/native"
PUBLISHER = UI.parent / "releases/fs-dashboard/hermes-navigation-range-20261019/release_ui.py"
HOME = "/var/www/dashboard/fs-home/index.html"
SHELL = ("/var/lib/fs-navigation-formal-static/business-split-f7f6ebf56f04e7d9/"
         "shell-15e8003abca30f9f/homepage-shell.js")
HOME_SHA = "b0489f221ebba91413119332ff413d37c43512ef1bbae18a122ec32c8990bb46"
SHELL_SHA = "15e8003abca30f9f61cf3222685b9ce1edc550d377055b6fcd625824fea299f1"
BUSINESS = "/var/www/dashboard/index.html"
BUSINESS_SHA = "5ec1ac5ca2204f913f27f9b68a414d72e764e9c9bb3d563ee5a4aabdf4091475"
TAG = ('<script type="module" src="/dashboard/workspace-assets/'
       'workspace-native-20261006-37fe775358df/shell.js?v=ai-console-20261115"></script>')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Active page or shell has drifted at " + old[:80])
    return text.replace(old, new, 1)


def render(home, shell):
    if digest(home) != HOME_SHA or digest(shell) != SHELL_SHA:
        raise ValueError("Active home or shell digest changed. Reconcile the new inputs.")
    page, module = home.decode(), shell.decode()
    module = once(module, "const id=++epoch;\n const heading=", """const id=++epoch;
 const refreshMotionHome=mountMotionHome({signal:homeController.signal,policy:fsPeriodPolicy(),mainSite:fsMainSite,LiveSummary,halt});
 const heading=""")
    # Initial load, scheduled checks, visibility and verified manual refresh all select here.
    module = once(module, "watcher=new LiveSummary(()=>{const day=",
                  "watcher=new LiveSummary(()=>{refreshMotionHome?.();const day=")
    sources = (UI / "components/fs-motion.js", NATIVE / "home-motion-chart.js",
               NATIVE / "home-motion-platforms.js", NATIVE / "home-motion.js")
    js = "\n".join(p.read_text(encoding="utf-8") for p in sources)
    css = "\n".join(p.read_text(encoding="utf-8") for p in
                    (UI / "components/fs-motion.css", NATIVE / "home-motion.css"))
    page = once(page, TAG, '<script type="module" data-fs-motion-home>\n' + js + "\n" + module + "\n</script>")
    page = once(page, "</head>", "<style>\n" + css + "\n</style></head>")
    page = once(page, '<main id="main">', '<main id="main">\n' + (NATIVE / "home-motion.html").read_text(encoding="utf-8"))
    return page.encode()


def prepare(capture, output):
    html = render((capture / "active-home.html").read_bytes(), (capture / "active-shell.js").read_bytes())
    output.mkdir(parents=True, exist_ok=False)
    (output / "candidate").mkdir()
    name = "index.html"
    (output / "candidate" / name).write_bytes(html)
    manifest = dict(schemaVersion=1, scope="traffic-source-tabs-ui-finish-20261019", releaseReady=True,
                    businessWrites=False, timersChanged=False,
                    runtimeRequired={service: {"ActiveState": "active"} for service in
                                     ("nginx.service", "fs-marketing-range.service")},
                    unchangedRequired=[{"path": SHELL, "sha256": SHELL_SHA}, {"path": BUSINESS, "sha256": BUSINESS_SHA}],
                    files=[dict(candidate=name, target=HOME, beforeSha256=HOME_SHA, sha256=digest(html))])
    (output / "targets.json").write_text(json.dumps({name: HOME}), encoding="utf-8")
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    shutil.copyfile(PUBLISHER, output / "release_ui.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.capture, args.output)
