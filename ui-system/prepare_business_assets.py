"""Stage the split business assets through the existing authenticated UI publisher."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil


REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / 'releases/fs-dashboard/dashboard-refresh-20261025/source'
PUBLISHER = REPO / 'releases/fs-dashboard/hermes-navigation-range-20261019/release_ui.py'
FORMAL = '/etc/nginx/fs-navigation-formal-analytics-20261006.locations.conf'
BUSINESS_INDEX = '/var/www/dashboard/index.html'
STATIC = '/var/lib/fs-navigation-formal-static/'
URL = '/dashboard/workspace-assets/'
PREVIOUS_SHELLS = STATIC + 'fs-shared-ui-cache-33d3ef6e0b91/'
PREVIOUS_BUSINESS = STATIC + 'admin-es-20261113-d1aa21c5bd5f/'
SHELLS = {
    'shell.js': ('8b7908ecad30', 'business.js'),
    'home-shell.js': ('72d7ba0dbca8', 'home-business.js'),
    'legacy-shell.js': ('fd4cfd0a70aa', 'legacy-business.js'),
    'homepage-shell.js': ('37fe775358df', 'home-business.js'),
}
BUSINESS_BASE = {
    'business.js': '8262e4d7e3621bb9a839a3d8db4b79ae5039e453c2d466d3998866141e44e0f5',
    'home-business.js': '2c34ddc528ff1b4c8499e94d6714c75d6805183abe7bbf2276ed1ab212db4f31',
    'legacy-business.js': '6f8c1d02df0283b78492fe85ed4143f4d33866e6f75361f2d396e47fa72dd1e9',
}
SHARED_ASSETS = (
    'cfb27.png', 'd4.png', 'dnd.png', 'fc.png', 'mlb26.png', 'mmoexp.png',
    'nba2k27.png', 'nfl27.png', 'poe2.png', 'world.json',
)
MIME = {'.js': 'application/javascript', '.png': 'image/png', '.json': 'application/json'}
CACHE = 'private, max-age=2592000, immutable'
WORKSPACE = URL + 'workspace-native-20261006-'
AUTH = 'auth_request /__nav_formal_native_session;'
HTML_ROUTES = (
    '/dashboard/analytics/index.html',
    *(WORKSPACE + version + '/index.html' for version, _ in SHELLS.values()),
    *(WORKSPACE + version + '/business.html' for version in ('ba0a83afd594', 'fd4cfd0a70aa')),
)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def version_for(assets):
    index = {name: sha(data) for name, data in assets.items()}
    return 'business-split-' + sha(json.dumps(index, sort_keys=True).encode('ascii'))[:16]


def replace_once(raw, old, new, label):
    if raw.count(old) != 1:
        raise ValueError('Unexpected baseline: ' + label)
    return raw.replace(old, new, 1)


def update_route(conf, url, update):
    pattern = re.compile(r'^location = ' + re.escape(url) + r' \{\n.*?^\}', re.M | re.S)
    matches = list(pattern.finditer(conf))
    if len(matches) != 1 or AUTH not in matches[0][0]:
        raise ValueError('Expected exactly one protected route: ' + url)
    block = matches[0][0]
    return conf[:matches[0].start()] + update(block) + conf[matches[0].end():]


def asset_route(url, target):
    mime = MIME[Path(target).suffix]
    return f"""
location = {url} {{
    if ($request_method !~ ^(GET|HEAD)$) {{ return 405; }}
    {AUTH}
    error_page 401 = @auth_login;
    alias {target};
    disable_symlinks on;
    types {{ }}
    default_type {mime};
    expires off;
    add_header Cache-Control "{CACHE}";
}}
"""


def no_store(block, url):
    return replace_once(block, '    expires -1;', '    expires off;\n'
                        '    add_header Cache-Control "no-store" always;', url)


def switch_module(raw, name, url):
    text = raw.decode('utf8')
    if name == 'shell.js':
        anchor = "const moduleURL=new URL(state.mode+'.js',"
        replacement = "const moduleURL=new URL(state.mode==='business'?'" + url + "':state.mode+'.js',"
        text = replace_once(text, anchor, replacement, name)
        text = replace_once(text, "  if(state.mode==='business')moduleURL.searchParams.set('v','order-shipping-profit-20261030');\n",
                            '', name)
    else:
        anchor = "new URL(state.mode+'.js'+(retried?'?retry=1':''),base)"
        replacement = ("new URL((state.mode==='business'?'" + url +
                       "':state.mode+'.js')+(retried?'?retry=1':''),base)")
        text = replace_once(text, anchor, replacement, name)
    return text.encode('utf8')


def prepare(capture, output, business_index_sha256):
    """Stage from the formal include, four active shells and the business index digest."""
    capture, output = Path(capture), Path(output)
    if output.exists():
        raise FileExistsError('New stage required')
    if not re.fullmatch(r'[a-f0-9]{64}', business_index_sha256):
        raise ValueError('Expected SHA-256 of ' + BUSINESS_INDEX)
    assets = {name: (SOURCE / name).read_bytes().replace(b'\r\n', b'\n') for name in BUSINESS_BASE}
    assets.update({f'business-assets/{name}': (SOURCE / 'business-assets' / name).read_bytes()
                   for name in SHARED_ASSETS})
    assets['business-assets/world.json'] = assets['business-assets/world.json'].replace(b'\r\n', b'\n')
    release = version_for(assets)
    root_url, root_path = URL + release + '/', STATIC + release + '/'
    conf_before = (capture / 'formal.conf').read_bytes()
    conf = conf_before.decode('utf8')
    if f'location = {root_url}' in conf:
        raise ValueError('Business asset routes already exist for ' + release)

    protected = [{'path': PREVIOUS_BUSINESS + name, 'sha256': digest}
                 for name, digest in BUSINESS_BASE.items()]
    protected.append({'path': BUSINESS_INDEX, 'sha256': business_index_sha256})
    payloads = {name: (root_path + name, None, data) for name, data in assets.items()}
    for name, (route_version, module) in SHELLS.items():
        previous = (capture / name).read_bytes()
        old_alias = PREVIOUS_SHELLS + name
        protected.append({'path': old_alias, 'sha256': sha(previous)})
        shell = switch_module(previous, name, root_url + module)
        shell_path = root_path + 'shell-' + sha(shell)[:16] + '/' + name
        payloads[name] = (shell_path, None, shell)
        route = WORKSPACE + route_version + '/shell.js'
        conf = update_route(conf, route, lambda block: replace_once(
            block, f'alias {old_alias};', f'alias {shell_path};', route))
    for route in HTML_ROUTES:
        conf = update_route(conf, route, lambda block: no_store(block, route))
    conf += ''.join(asset_route(root_url + name, root_path + name) for name in sorted(assets))
    payloads['zz-formal.conf'] = (FORMAL, sha(conf_before), conf.encode('utf8'))

    output.mkdir(parents=True)
    files = []
    for name, (target, before, raw) in payloads.items():
        path = output / 'candidate' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        files.append(dict(candidate=name, target=target, beforeSha256=before, sha256=sha(raw)))
    manifest = dict(schemaVersion=1, scope='traffic-source-tabs-ui-finish-20261019', releaseReady=True,
                    businessWrites=False, timersChanged=False,
                    runtimeRequired={'nginx.service': {'ActiveState': 'active'},
                                     'fs-marketing-range.service': {'ActiveState': 'active'}},
                    unchangedRequired=protected, files=files)
    manifest_bytes = (json.dumps(manifest, indent=2) + '\n').encode('utf8')
    (output / 'manifest.json').write_bytes(manifest_bytes)
    (output / 'targets.json').write_text(json.dumps({r['candidate']: r['target'] for r in files},
                                                   indent=2) + '\n', encoding='utf8')
    shutil.copyfile(PUBLISHER, output / 'release_ui.py')
    return {'release': release, 'assetURL': root_url, 'files': len(files), 'manifestSha256': sha(manifest_bytes)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--business-index-sha256', required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.capture, args.output, args.business_index_sha256), indent=2))
