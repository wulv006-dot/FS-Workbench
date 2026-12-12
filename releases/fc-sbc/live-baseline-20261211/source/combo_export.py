"""Render the same local preview as the workbench with all artwork embedded."""
import base64
import json
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent


def uri(path, mime):
    return 'data:image/' + mime + ';base64,' + base64.b64encode(path.read_bytes()).decode('ascii')


def fragment():
    html = (ROOT / 'combo.html').read_text(encoding='utf-8')
    scripts = '\n'.join((ROOT / name).read_text(encoding='utf-8')
                        for name in ('combo_rules.js', 'combo_ui.js'))
    scripts = scripts.replace('__COMBO_FRAME__', uri(ROOT / 'combo-frame.webp', 'webp'))
    return html + '<script>' + scripts.replace('__COIN_ART__', uri(ROOT / 'combo-coins.webp', 'webp')) + '</script>'


def export(folder):
    data = json.loads((folder / 'snapshot.json').read_text(encoding='utf-8'))
    for row in data['rows']:
        if row['image']:
            name = Path(urlparse(row['image']).path).name
            if not name.lower().endswith('.png'):
                raise ValueError('请核对图片类型 ' + name)
            row['image'] = uri(folder / name, 'png')
    head = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
<title>MMOEXP · SBC 金币组合预览</title>
<style>
:root{color-scheme:light dark;--text:#162341;--bg:#f4f6fb;--card:white;--line:#dce3ee;--accent:#3454c8;--muted:#506380;--warn:#a04b16;--ok:#027557}
@media(prefers-color-scheme:dark){:root{--text:#f2f5ff;--bg:#0e1626;--card:#1a2539;--line:#334460;--accent:#9abaff;--muted:#b3c4de;--warn:#ffa86a;--ok:#63e1b1}}
body{background:var(--bg);margin:0 auto;padding:clamp(12px,2.5vw,42px);max-width:1430px}
</style><body><script>window.comboSnapshot="""
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    page = head + payload + '</script>' + fragment() + '</body></html>'
    (folder / 'SBC-Coins-Preview.html').write_text(page, encoding='utf-8')


if __name__ == '__main__':
    import sys
    export(Path(sys.argv[1]))
