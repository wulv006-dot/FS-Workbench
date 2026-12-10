"""Prepare the home HTML from the observed active page and its resolved ES module.

Default (no --multigame): the FC27 read-only snapshot home from #1544, unchanged.
--multigame: the multi-game overview (G1). It stays off until the first-release
snapshots are warmed on 187 and reconciled; see docs/planning/fs-home-multigame-20261210.
"""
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
HOME_SHA = "267e6ee7db304b220c68941857b901d47890e496458864f0c12c66840fd2a36e"
SHELL_SHA = "15e8003abca30f9f61cf3222685b9ce1edc550d377055b6fcd625824fea299f1"
BUSINESS = "/var/www/dashboard/index.html"
BUSINESS_SHA = "5ec1ac5ca2204f913f27f9b68a414d72e764e9c9bb3d563ee5a4aabdf4091475"
# The multi-game switch may run before or after the #1544 home is published.
SNAPSHOT_HOME_SHA = "f628d0b9847ac5a976a3e0a3933dd3b8c6d05ce81b5e0511116594197669404a"
MULTIGAME_SOURCES = ("home-motion-games.js", "home-motion-chart.js", "home-motion-platforms.js", "home-multigame.js")
SHORTCUTS_OLD = ("const homeShortcuts=[['management','经营管理台'],['game-monitor','游戏监控台'],"
                 "['coins','FC 改价台'],['d4','RPG 改价台'],['tasks','工作任务分配台']];")
SHORTCUTS_NEW = ("const homeShortcuts=[['coins','FC 改价台'],['weekly','运营报告'],['d4','RPG 改价台'],['g2g','G2G 改价'],"
                 "['management','经营管理台'],['game-monitor','游戏监控台'],['tasks','工作任务分配台'],['unified-business','数据看板']];")
# The overview replaces the slogan, the yesterday cards and the pending-items card. The shell's
# yesterday nodes and refresh button stay, hidden, because its module binds them by id.
HOME_TAIL = """<section id="quick-tools" class="quick-tools" aria-labelledby="quick-tools-title"><h2 id="quick-tools-title">快捷入口</h2><div id="tools"></div></section>
<div class="legacy-shell" hidden><div class="section-heading"><h2>昨日经营</h2><button id="refresh" type="button" disabled>更新数据</button></div>
<section class="home-kpis"><article><span id="label-orders"></span><strong id="orders">—</strong></article><article><span id="label-revenueUsd"></span><strong id="revenueUsd">—</strong></article><article><span id="label-newCustomers"></span><strong id="newCustomers">—</strong></article></section>
<details id="source-details" class="source-details" hidden><summary>数据来源与更新时间</summary><p id="source-description"></p></details></div>
<p id="status" class="status" role="status">正在确认访问范围…</p>
<section class="workspace-section" aria-labelledby="workspace-title">
<div class="section-heading"><h2 id="workspace-title">全部工作区</h2><button type="button" class="workspace-toggle" data-workspace-toggle aria-expanded="false" aria-controls="workspaces" hidden>展开全部工作区</button></div>
<div id="workspaces" class="workspace-grid">
{cards}</div>
</section>
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Active page or shell has drifted at " + old[:80])
    return text.replace(old, new, 1)


def render(home, shell, multigame=False):
    allowed = (HOME_SHA, SNAPSHOT_HOME_SHA) if multigame else (HOME_SHA,)
    if digest(home) not in allowed or digest(shell) != SHELL_SHA:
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
    # P1 is already installed. Replace its three owned fragments in the pinned page.
    script = '<script type="module" data-fs-motion-home>\n'
    old_js = page.split(script, 1)[1].split("\n" + module + "\n</script>", 1)[0]
    readonly_module = once(module, "watcher.read=path=>readonly(path,'application/json','GET',homeController.signal)",
                           "const readSnapshot=watcher.read.bind(watcher);"
                           "watcher.read=()=>homeYesterdayResponse(fsPeriodPolicy().day(),readSnapshot,verify)")
    readonly_module = once(readonly_module, "if(e.status===401||e.status===403){this.current=null;",
                           "if(e.homeSourceDenied){this.current=null;this.state({phase:'denied',clear:true,message:e.message});return;}\n"
                           "   if(e.status===401||e.status===403){this.current=null;")
    if multigame:
        return render_multigame(page, script, module, readonly_module)
    page = once(page, script + old_js + "\n" + module + "\n</script>", script + js + "\n" + readonly_module + "\n</script>")
    old_css = page.split("</style></head>", 1)[0].rsplit("<style>\n", 1)[1]
    page = once(page, "<style>\n" + old_css + "</style></head>", "<style>\n" + css + "\n</style></head>")
    main = '<main id="main">\n'
    hero = '\n<section class="hero"'
    old_home = page.split(main, 1)[1].split(hero, 1)[0]
    page = once(page, main + old_home + hero, main + (NATIVE / "home-motion.html").read_text(encoding="utf-8") + hero)
    return page.encode()


def render_multigame(page, script, module, readonly_module):
    # Quick entries reuse the shell's registry and its per-tool access probes.
    shipped = once(readonly_module, SHORTCUTS_OLD, SHORTCUTS_NEW)
    js = "\n".join([(UI / "components/fs-motion.js").read_text(encoding="utf-8")] +
                   [(NATIVE / name).read_text(encoding="utf-8") for name in MULTIGAME_SOURCES])
    css = "\n".join(p.read_text(encoding="utf-8") for p in
                    (UI / "components/fs-motion.css", NATIVE / "home-multigame.css"))
    # The active module is the P1 one, or the read-only one once #1544 is published.
    active = readonly_module if ("\n" + readonly_module + "\n</script>") in page else module
    old_js = page.split(script, 1)[1].split("\n" + active + "\n</script>", 1)[0]
    page = once(page, script + old_js + "\n" + active + "\n</script>", script + js + "\n" + shipped + "\n</script>")
    old_css = page.split("</style></head>", 1)[0].rsplit("<style>\n", 1)[1]
    page = once(page, "<style>\n" + old_css + "</style></head>", "<style>\n" + css + "\n</style></head>")
    main = '<main id="main">\n'
    tail = '\n<div class="recent-row" hidden>'
    old_home = page.split(main, 1)[1].split(tail, 1)[0]
    cards = old_home.split('<div id="workspaces" class="workspace-grid">\n', 1)[1].rsplit('</div>\n</section>', 1)[0]
    page = once(page, main + old_home + tail,
                main + (NATIVE / "home-multigame.html").read_text(encoding="utf-8") + HOME_TAIL.replace("{cards}", cards) + tail)
    return page.encode()


def prepare(capture, output, multigame=False):
    html = render((capture / "active-home.html").read_bytes(), (capture / "active-shell.js").read_bytes(), multigame)
    output.mkdir(parents=True, exist_ok=False)
    (output / "candidate").mkdir()
    name = "index.html"
    (output / "candidate" / name).write_bytes(html)
    manifest = dict(schemaVersion=1, scope="traffic-source-tabs-ui-finish-20261019", releaseReady=True,
                    businessWrites=False, timersChanged=False,
                    runtimeRequired={service: {"ActiveState": "active"} for service in
                                     ("nginx.service", "fs-marketing-range.service")},
                    unchangedRequired=[{"path": SHELL, "sha256": SHELL_SHA}, {"path": BUSINESS, "sha256": BUSINESS_SHA}],
                    files=[dict(candidate=name, target=HOME, sha256=digest(html),
                                beforeSha256=digest((capture / "active-home.html").read_bytes()) if multigame else HOME_SHA)])
    (output / "targets.json").write_text(json.dumps({name: HOME}), encoding="utf-8")
    (output / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    shutil.copyfile(PUBLISHER, output / "release_ui.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--multigame", action="store_true",
                        help="build the multi-game overview instead of the FC27 snapshot home (default off)")
    args = parser.parse_args()
    prepare(args.capture, args.output, args.multigame)
