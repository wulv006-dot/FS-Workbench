"""Read the public product price arrays used by the storefront range selector."""
from http.cookiejar import CookieJar
import json
import re
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, build_opener

from domain import (AREAS, CATEGORIES, LABELS, MODELS, PLATFORMS, STOREFRONT_PRODUCTS,
                    tier_prices, tier_totals, validate_product_identity)
from storage import now


BASE = 'https://www.mmoexp.com'
PATHS = {
    'your': '/Fc-27/Boosting/Gallery-your-coins.html',
    'provided': '/Fc-27/Boosting/Gallery-coins-provided.html',
}
GAMES_AJAX = '/ajax/goods'
AREA_NAMES = {'PS': 'PlayStation 4|5', 'XBOX': 'Xbox One|X|S', 'PC': 'PC Platform'}


def embedded_rows(page):
    # plConfig includes a quoted nested goods JSON object with the default platform.
    start = re.search(r'var\s+plConfig\s*=', page)
    if not start:
        raise ValueError('storefront_config_missing')
    script = page[start.end():].split('</script>', 1)[0]
    for match in re.finditer(r'"goods"\s*:\s*(?=\{)', script):
        obj, _ = json.JSONDecoder().raw_decode(script[match.end():])
        rows = obj.get('list')
        if isinstance(rows, list) and any(isinstance(row, dict) and 'goods_list' in row for row in rows):
            return rows
    raise ValueError('storefront_goods_list_missing')


def public_prices(rows, package, platform):
    expected_id = STOREFRONT_PRODUCTS[package][platform]
    matches = [row for row in rows if isinstance(row, dict) and str(row.get('id')) == str(expected_id)]
    if len(matches) != 1:
        raise ValueError(f'storefront_product_missing:{package}:{platform}')
    row, = matches
    validate_product_identity(row, package, platform, site_id=266)
    if row.get('game_area_format') != AREA_NAMES[platform]:
        raise ValueError('storefront_platform_name_changed')
    tiers = row.get('goods_list', {}).get('list')
    if not isinstance(tiers, dict) or set(tiers) != set(LABELS):
        raise ValueError('storefront_tier_mapping_changed')
    if any(not isinstance(tiers[label], dict) or tiers[label].get('lv') != label for label in LABELS):
        raise ValueError('storefront_tier_labels_changed')
    prices = ','.join(str(tiers[label].get('price')) for label in LABELS)
    tier_prices(prices)
    return prices


def collect_storefront(*, rows):
    result = []
    for package in MODELS:
        url = BASE + PATHS[package]
        opener = build_opener(HTTPCookieProcessor(CookieJar()))
        headers = {'User-Agent': 'Mozilla/5.0', 'Referer': url, 'Cache-Control': 'no-cache'}
        try:
            with opener.open(Request(url, headers=headers), timeout=15) as response:
                default = embedded_rows(response.read().decode('utf-8'))
            for platform in PLATFORMS:
                available = default
                if platform != 'PS':
                    # The same lookup the storefront uses when the visitor selects Xbox or PC.
                    data = urlencode({'site_id': 266, 'Game_id': 1327, 'top_cid': 4,
                                      'cid': CATEGORIES[package], 'aid': AREAS[platform],
                                      'perpage': 5000}).encode()
                    request = Request(BASE + GAMES_AJAX, data=data,
                                      headers={**headers, 'X-Requested-With': 'XMLHttpRequest'})
                    with opener.open(request, timeout=15) as response:
                        available = json.load(response)['goods']['index']['list']
                prices = public_prices(available, package, platform)
                admin = rows[package, platform]['more']['lv_price']
                result.append({'package': package, 'platform': platform, 'site_id': 266,
                               'product_id': STOREFRONT_PRODUCTS[package][platform],
                               'prices': prices, 'total': tier_totals(prices),
                               'source': url, 'checked_at': now(),
                               'matches_admin': tier_prices(prices) == tier_prices(admin)})
        except (OSError, TypeError, KeyError, AttributeError):
            raise ValueError(f'storefront_read_failed:{package}') from None
    return result
