"""Build the management facts homepage from its verified deployed page and shell."""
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
HOME_SHA = "d78b081456149c87b737e9c59d10219dc511ec4707725877a16b2f8c6b98e696"
SHELL_SHA = "15e8003abca30f9f61cf3222685b9ce1edc550d377055b6fcd625824fea299f1"
BUSINESS = "/var/www/dashboard/index.html"
BUSINESS_SHA = "5ec1ac5ca2204f913f27f9b68a414d72e764e9c9bb3d563ee5a4aabdf4091475"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def render(home, shell):
    if digest(home) != HOME_SHA or digest(shell) != SHELL_SHA:
        raise ValueError("Active management home or shell digest changed.")

    # The capture owns the auth/navigation shell. Replace only the three inline homepage fragments.
    page = home.decode("utf-8")
    for start, end, sources in (
        ('<script type="module" data-fs-motion-home>\n', '\nfunction fsPeriodPolicy(){',
         (UI / "components/fs-motion.js", NATIVE / "home-motion-games.js",
          NATIVE / "home-motion-chart.js", NATIVE / "home-multigame.js")),
        ("</style><style>\n", "\n</style></head>",
         (UI / "components/fs-motion.css", NATIVE / "home-multigame.css", NATIVE / "home-management.css")),
        ('<main id="main">\n', '<section id="quick-tools"', (NATIVE / "home-multigame.html",)),
    ):
        first = page.index(start) + len(start)
        last = page.index(end, first)
        page = page[:first] + "\n".join(path.read_text(encoding="utf-8") for path in sources) + page[last:]
    return page.encode("utf-8")


def prepare(capture, output):
    active = (capture / "active-home.html").read_bytes()
    html = render(active, (capture / "active-shell.js").read_bytes())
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
                                beforeSha256=digest(active))])
    (output / "targets.json").write_text(json.dumps({name: HOME}), encoding="utf-8")
    (output / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    shutil.copyfile(PUBLISHER, output / "release_ui.py")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    prepare(args.capture, args.output)
