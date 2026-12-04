"""Gallery token pricing and the fixed, verified ALL product scope."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
from itertools import accumulate
import json

PLATFORMS = ('PS', 'XBOX', 'PC')
TOKENS = range(0, 2001, 100)
TOKEN_SETTINGS = {'cny_per_token': '0.1', 'usd_per_cny': '0.138', 'multiplier': '1.4'}
LABELS = tuple(f'{tokens} tokens' for tokens in TOKENS)
LEVELS = ','.join(LABELS)
MODELS = {'your': 45770631, 'provided': 45771463}
CATEGORIES = {'your': 10967, 'provided': 10969}
TITLES = {'your': 'Gallery | Your Coins', 'provided': 'Gallery | Coins Provided'}
AREAS = {'PS': 21587, 'XBOX': 21585, 'PC': 21589}
PRODUCTS = {
    'your': {'PS': 188199497, 'XBOX': 188199535, 'PC': 188199573},
    'provided': {'PS': 188201267, 'XBOX': 188201305, 'PC': 188201343},
}
STOREFRONT_PRODUCTS = {
    'your': {'PS': 188199499, 'XBOX': 188199537, 'PC': 188199575},
    'provided': {'PS': 188201269, 'XBOX': 188201307, 'PC': 188201345},
}

def number(value, name, minimum=0, maximum=None):
    if isinstance(value, bool):
        raise ValueError(name + '_invalid')
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(name + '_invalid') from None
    if not result.is_finite() or result < minimum or (maximum is not None and result > maximum):
        raise ValueError(name + '_invalid')
    return result

def validate(settings):
    if not isinstance(settings, dict) or set(settings) != {'enabled', 'interval_minutes', *TOKEN_SETTINGS}:
        raise ValueError('settings_invalid')
    if type(settings['enabled']) is not bool:
        raise ValueError('enabled_invalid')
    if type(settings['interval_minutes']) is not int or settings['interval_minutes'] != 60:
        raise ValueError('interval_invalid')
    result = settings.copy()
    for key in TOKEN_SETTINGS:
        decimal = number(settings[key], key, Decimal('0.000001'), 1000000)
        result[key] = format(decimal.normalize(), 'f')
    if cents(TOKENS[-1] * Decimal(result['cny_per_token']) * Decimal(result['usd_per_cny'])
             * Decimal(result['multiplier'])) == 0:
        raise ValueError('max_token_total_rounds_to_zero')
    return result

def business_hash(settings):
    config = validate(settings)
    return digest({k:v for k,v in config.items() if k not in ('enabled','interval_minutes')})

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def calculate(settings, rates):
    config = validate(settings)
    if set(rates) != set(PLATFORMS):
        raise ValueError('all_platform_rates_required')
    rates = {p:number(rates[p], 'coin_price', Decimal('0.000001'), 100) for p in PLATFORMS}
    cny_per_token = Decimal(config['cny_per_token'])
    usd_per_cny = Decimal(config['usd_per_cny'])
    multiplier = Decimal(config['multiplier'])
    totals = {package: {platform: [] for platform in PLATFORMS} for package in MODELS}
    details = []
    for tokens in TOKENS:
        token_base_usd = tokens * cny_per_token * usd_per_cny
        raw_token_price = token_base_usd * multiplier
        token_price = cents(raw_token_price)
        your = str(token_price) if tokens else '0'
        item = {'label': f'{tokens} tokens', 'tokens': tokens, 'coins_k': tokens,
                'token_base_usd': format(token_base_usd.normalize(), 'f'),
                'token_usd': your, 'platforms': {}}
        for platform in PLATFORMS:
            coins = tokens * rates[platform]
            provided = cents(raw_token_price + coins)
            totals['your'][platform].append(token_price)
            totals['provided'][platform].append(provided)
            item['platforms'][platform] = {'your': your, 'provided': str(provided) if tokens else '0',
                                           'coins_usd': format(coins, 'f')}
        details.append(item)
    increments = {kind: {platform: tier_increments(prices) for platform, prices in platforms.items()}
                  for kind, platforms in totals.items()}
    return {'prices': increments, 'details': details, 'levels': LEVELS,
            'business_hash': business_hash(config)}


def cents(value):
    return value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def tier_increments(totals):
    return ','.join(['0', *(str(current - previous) for previous, current in zip(totals, totals[1:]))])


def tier_prices(value):
    if not isinstance(value, str):
        raise ValueError('product_prices_invalid')
    prices = tuple(number(tier, 'tier_price') for tier in value.split(','))
    if len(prices) != len(LABELS) or prices[0] != 0:
        raise ValueError('product_prices_invalid')
    return prices


def tier_totals(value):
    return ','.join(str(total) for total in accumulate(tier_prices(value)))


def validate_row(row, package, platform):
    validate_product_identity(row, package, platform, site_id=0)
    more = row.get('more')
    if not isinstance(more, dict) or more.get('lv') != LEVELS or not isinstance(more.get('hour'), str):
        raise ValueError('product_levels_changed')
    hours = more['hour'].split(',')
    if len(hours) != len(LABELS):
        raise ValueError('product_hours_invalid')
    for hour in hours:
        number(hour, 'hours')
    tier_prices(more.get('lv_price'))


def validate_product_identity(row, package, platform, site_id):
    products = PRODUCTS if site_id == 0 else STOREFRONT_PRODUCTS
    expected = {'id': products[package][platform], 'mid': MODELS[package], 'gid': 1327,
                'cid': CATEGORIES[package], 'site_id': site_id, 'aid': AREAS[platform],
                'title': TITLES[package]}
    if not matches_identity(row, expected):
        raise ValueError('product_scope_changed')


def matches_identity(row, expected):
    return isinstance(row, dict) and all(str(row.get(key)) == str(value) for key, value in expected.items())

def make_payload(row, package, platform, price):
    validate_row(row, package, platform)
    tier_prices(price)
    # Native product editor submits its full form and removes null values.
    # Identity fields are required by the server; extension-only PATCH fails.
    payload = deepcopy({k:v for k,v in row.items() if not k.startswith('_') and not k.startswith('stat_') and v is not None})
    payload['more']['lv'] = LEVELS
    payload['more']['lv_price'] = price
    return payload

def generated_keywords(package, platform):
    area = {'PS': 'playstation 4 5', 'XBOX': 'xbox one x s', 'PC': 'pc platform'}[platform]
    title = TITLES[package].lower().replace('|', ' ')
    return ' '.join(dict.fromkeys(('fc 27 ' + area + ' powerleveling ' + title).split()))

def verify_saved(before, after, package, platform):
    return (protected(before)==protected(after) and
            after.get('keywords') in (before.get('keywords'),generated_keywords(package,platform)))

def protected(row):
    """Stable editable fields, including the original time array and description."""
    value = deepcopy({k:v for k,v in row.items() if not k.startswith('_') and not k.startswith('stat_')})
    value['more'].pop('lv', None)
    value['more'].pop('lv_price', None)
    # Native save generates search keywords from this fixed catalog scope.
    # verify_saved separately validates that exact deterministic value.
    value.pop('keywords',None)
    return value
