"""Grade Gallery formula and the fixed, verified ALL product scope."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import json

PLATFORMS = ('PS', 'XBOX', 'PC')
LABELS = ('500 Tokens', '750 Tokens', '1000 Tokens', '1250 Tokens', 'Lv10')
LEVELS = '0,' + ','.join(LABELS)
MODELS = {'your': 43939543, 'provided': 43937727}
TITLES = {'your': 'Your Coins | Losses At Your Own Risk', 'provided': 'Coins Provided | Losses Included'}
AREAS = {'PS': 21587, 'XBOX': 21585, 'PC': 21589}
PRODUCTS = {'your': {'PS': 178875815, 'XBOX': 178875851, 'PC': 178875887},
            'provided': {'PS': 178871951, 'XBOX': 178871987, 'PC': 178872023}}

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
    if not isinstance(settings, dict) or set(settings) != {'enabled','interval_minutes','margin_percent','cny_per_usd','tiers'}:
        raise ValueError('settings_invalid')
    if type(settings['enabled']) is not bool:
        raise ValueError('enabled_invalid')
    if type(settings['interval_minutes']) is not int or not 1 <= settings['interval_minutes'] <= 1440:
        raise ValueError('interval_invalid')
    result = deepcopy(settings)
    result['margin_percent'] = str(number(settings['margin_percent'], 'margin', 0, 95))
    result['cny_per_usd'] = str(number(settings['cny_per_usd'], 'fx', Decimal('0.1'), 100))
    tiers = settings['tiers']
    if not isinstance(tiers, list) or len(tiers) != len(LABELS):
        raise ValueError('tiers_invalid')
    for index, row in enumerate(tiers):
        if not isinstance(row, dict) or set(row) != {'label','cost_cny','coins_k','bonus_min_k','bonus_max_k'} or row['label'] != LABELS[index]:
            raise ValueError('tier_mapping_invalid')
        for key in ('cost_cny','coins_k','bonus_min_k','bonus_max_k'):
            result['tiers'][index][key] = str(number(row[key], key, Decimal('0.01') if key == 'cost_cny' else 0, 1000000))
        if number(row['bonus_min_k'], 'bonus') > number(row['bonus_max_k'], 'bonus'):
            raise ValueError('bonus_range_invalid')
    # The backend calculates a range price from cumulative tier prices.
    for key in ('cost_cny','coins_k'):
        values = [number(row[key], key) for row in tiers]
        if values != sorted(values):
            raise ValueError('cumulative_tiers_must_increase')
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
    margin = number(config['margin_percent'], 'margin') / 100
    fx = number(config['cny_per_usd'], 'fx')
    output = {'your': {}, 'provided': {}}
    details = []
    for row in config['tiers']:
        service = number(row['cost_cny'], 'cost') / fx / (1-margin)
        item = {'label':row['label'], 'service_usd':str(service), 'platforms':{}}
        for platform in PLATFORMS:
            coins = number(row['coins_k'], 'coins') * rates[platform]
            # Round final prices, not intermediate service/coin amounts.
            your = str(service.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
            provided = str((service + coins).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
            output['your'].setdefault(platform, ['0']).append(your)
            output['provided'].setdefault(platform, ['0']).append(provided)
            item['platforms'][platform] = {'your':your, 'provided':provided, 'coins_usd':str(coins)}
        details.append(item)
    for package in output:
        for platform, prices in output[package].items():
            if [Decimal(x) for x in prices] != sorted(Decimal(x) for x in prices):
                raise ValueError('cumulative_prices_must_increase')
            output[package][platform] = ','.join(prices)
    return {'prices':output, 'details':details, 'levels':LEVELS, 'business_hash':business_hash(config)}

def validate_row(row, package, platform):
    expected = {'id':PRODUCTS[package][platform], 'mid':MODELS[package], 'gid':1327,
                'cid':10199, 'site_id':0, 'aid':AREAS[platform]}
    if any(str(row.get(key)) != str(value) for key,value in expected.items()) or row.get('title') != TITLES[package]:
        raise ValueError('product_scope_changed')
    more = row.get('more')
    if not isinstance(more, dict) or more.get('lv') != LEVELS or not isinstance(more.get('hour'), str):
        raise ValueError('product_levels_changed')
    hours = more['hour'].split(',')
    if len(hours) != 6 or any(number(x, 'hours') < 0 for x in hours):
        raise ValueError('product_hours_invalid')
    prices = more.get('lv_price','').split(',')
    if len(prices) != 6 or number(prices[0], 'initial_price') != 0:
        raise ValueError('product_prices_invalid')
    for price in prices:
        number(price, 'price')

def make_payload(row, package, platform, price):
    validate_row(row, package, platform)
    # Native product editor submits its full form and removes null values.
    # Identity fields are required by the server; extension-only PATCH fails.
    payload = deepcopy({k:v for k,v in row.items() if not k.startswith('_') and not k.startswith('stat_') and v is not None})
    payload['more']['lv'] = LEVELS
    payload['more']['lv_price'] = price
    return payload

def generated_keywords(package, platform):
    area = {'PS':'playstation 5','XBOX':'xbox series x s','PC':'pc platform'}[platform]
    title = TITLES[package].lower().replace('|', ' ')
    return ' '.join(dict.fromkeys(('fc 27 '+area+' powerleveling grade gallery '+title).split()))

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
