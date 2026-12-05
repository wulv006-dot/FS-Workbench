"""Read-only portal page and CSV downloads for the FC audience archive."""
from datetime import date
from html import escape
from urllib.parse import parse_qs

from fc_audience import SEGMENTS

PAGE = '/dashboard/users/fc-audience/'
LATEST = PAGE + 'latest.csv'
DOWNLOAD = PAGE + 'download.csv'
PATHS = (PAGE, LATEST, DOWNLOAD)
LABELS = ('FC27 高价值客户', 'FC27 14–90 天未购', '买过 FC26、未购 FC27', 'FC 近 7 天买家（排除）')
ASSETS = '/dashboard/workspace-assets/workspace-native-20261006-561eda9b98e2/ui/'


def _page(periods):
    content = '<p>首期周名单尚未生成。每周一 06:00（上海时间）更新。</p>'
    if periods:
        headers = ''.join(f'<th scope="col">{escape(label)}</th>' for label in LABELS)
        rows = []
        for period in periods:
            cutoff = escape(period['cutoff_date'])
            generated = escape(period['generated_at'][:16].replace('T', ' '))
            counts = ''.join(f'<td>{period["counts"][segment]:,}</td>' for segment in SEGMENTS)
            rows.append(f'<tr><th scope="row">{cutoff}</th><td>{generated}</td>{counts}'
                        f'<td>{period["phone_customers"]:,}</td><td><a href="{DOWNLOAD}?date={cutoff}" '
                        f'aria-label="下载截止 {cutoff} 的名单">下载 CSV</a></td></tr>')
        content = (f'<p><a class="fs-btn fs-btn--primary" href="{LATEST}">下载最新一期 CSV</a></p>'
                   '<div class="fs-table-scroll" tabindex="0" role="region" aria-labelledby="editions">'
                   '<table><caption id="editions">最近 8 期周名单（上海时间）</caption><thead><tr>'
                   f'<th scope="col">数据截止日</th><th scope="col">生成时间</th>{headers}'
                   '<th scope="col">有手机号人数（去重）</th><th scope="col">下载</th></tr></thead>'
                   f'<tbody>{"".join(rows)}</tbody></table></div>')
    return f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<title>FC 广告周名单 · FS</title>
<link rel="stylesheet" href="{ASSETS}fs-tokens.css">
<link rel="stylesheet" href="{ASSETS}fs-ui.css">
<script src="{ASSETS}fs-theme.js"></script>
<script defer src="/__hub/hubnav.js"></script>
<style>
main {{ max-width: 80rem; margin-inline: auto; padding: 1.5rem; }}
table {{ border-collapse: collapse; width: 100%; }}
caption {{ text-align: start; padding-block: .75rem; }}
th, td {{ padding: .75rem; text-align: start; white-space: nowrap; border-block-end: 1px solid var(--fs-line); }}
a {{ color: var(--fs-brand); }}
</style>
</head>
<body class="fs-ui-page">
<main>
<p><a href="/dashboard/users/">返回用户分析</a></p>
<h1>FC 广告周名单</h1>
{content}
</main>
</body>
</html>'''.encode('utf-8')


def get(path, query, user, rbac, policy, archive):
    if not user:
        return 401, {'error': 'login_required'}, {}
    if policy is None or rbac.authorize(policy, user, 'GET', path) != 200:
        return 403, {'error': 'audience_access_denied'}, {}
    if path not in PATHS:
        return 404, {'error': 'not_found'}, {}
    if path == DOWNLOAD:
        try:
            params = parse_qs(query, strict_parsing=True, max_num_fields=1)
            cutoff, = params['date']
            if len(cutoff) != 10 or date.fromisoformat(cutoff).isoformat() != cutoff:
                raise ValueError('invalid_cutoff_date')
        except (KeyError, ValueError):
            return 422, {'error': 'invalid_cutoff_date'}, {}
    elif query:
        return 422, {'error': 'invalid_audience_query'}, {}
    else:
        cutoff = None
    if path == PAGE:
        return 200, _page(archive.periods()), {'content_type': 'text/html; charset=utf-8'}
    edition = archive.download(cutoff)
    if edition is None:
        return 404, {'error': 'audience_edition_not_found'}, {}
    cutoff, payload = edition
    return 200, payload, {'content_type': 'text/csv; charset=utf-8', 'filename': f'fc-audience-{cutoff}.csv'}
