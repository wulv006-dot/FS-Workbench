"""FC27 USD price rules on the native two-band, cent-rounded price table."""
import json
from decimal import Decimal, ROUND_FLOOR, ROUND_CEILING
from itertools import chain
from pathlib import Path

from .average_discount_v6 import CENT, band_margin
from .price_curve import COIN_BAND_ANCHORS, band_price_usd, coin_quantity_band

CONFIG = Path('/etc/fc27-cloud/v6-price-perception.json')
PLATFORMS = ('PS', 'XBOX', 'PC')
LIMIT = Decimal('.015')
LARGE_MARGIN_FLOOR = Decimal('.28')
THRESHOLDS = (500, *range(1000, 11000, 1000), 15000, 20000)


def price_perception_modes():
    """Read once per collection, so a file change applies to the next round."""
    try:
        config = json.loads(CONFIG.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(config, dict):
        return {}
    return {p: config[p] for p in PLATFORMS if config.get(p) in ('shadow', 'live')}


def _band_prices(tiers, band, price, old_price):
    if price == old_price:
        return tiers
    quantity = COIN_BAND_ANCHORS[band]
    return [dict(row, native_price_usd=str(band_price_usd(price, quantity, row['purchase_k']))) for row in tiers]


def _band_exact_prices(tiers):
    """Price each tier from its band anchor before cent rounding.

    The native writer derives every tier from the 100K and 1000K anchors and rounds
    each one to the cent. That rounding moves a derived tier by at most half a cent,
    which can make it look a fraction of a cent per K dearer than its neighbour. No
    customer sees that, so it is not an inversion. Compare the exact band prices
    instead: a real inversion (bulk dearer per delivered K) still shows up with zero
    tolerance.
    """
    anchors = {}
    for row in tiers:
        band = coin_quantity_band(row['purchase_k'])
        if Decimal(row['purchase_k']) == Decimal(COIN_BAND_ANCHORS[band]):
            anchors[band] = Decimal(row['native_price_usd'])

    def exact(row):
        band = coin_quantity_band(row['purchase_k'])
        if band not in anchors:
            return Decimal(row['native_price_usd'])
        return anchors[band] * Decimal(row['purchase_k']) / Decimal(COIN_BAND_ANCHORS[band])
    return exact


def price_inversions(tiers):
    """Cross-multiply exact band prices against the actual delivered K (own bonus only)."""
    rows = sorted(tiers, key=lambda row: Decimal(row['purchase_k']))
    exact = _band_exact_prices(rows)
    gaps = []
    for before, after in zip(rows, rows[1:]):
        before_k, after_k = (Decimal(row['purchase_k']) + Decimal(row['promised_bonus_k'])
                             for row in (before, after))
        before_price, after_price = (exact(row) for row in (before, after))
        difference = after_price * before_k - before_price * after_k
        if difference > 0:
            gaps.append(dict(previous_k=before['purchase_k'], purchase_k=after['purchase_k'],
                             excess_usd_per_delivered_k=str(difference / (before_k * after_k))))
    return gaps


def _cent_prices(start, stop, *, down=False):
    first = int((start / CENT).to_integral_value(rounding=ROUND_FLOOR if down else ROUND_CEILING))
    last = int((stop / CENT).to_integral_value(rounding=ROUND_CEILING if down else ROUND_FLOOR))
    step = -1 if down else 1
    return (n * CENT for n in range(first, last + step, step) if n > 0)


def smaller_boundary_gap(before, after):
    """Only the same, strictly smaller small-to-large inversion is admissible."""
    if len(before) != 1 or len(after) != 1:
        return False
    old, new = before[0], after[0]
    return (old['previous_k'] == new['previous_k'] and old['purchase_k'] == new['purchase_k']
            and coin_quantity_band(old['previous_k']) == 'small'
            and coin_quantity_band(old['purchase_k']) == 'large'
            and Decimal(new['excess_usd_per_delivered_k']) < Decimal(old['excess_usd_per_delivered_k']))


def _repair_inversion(prices, table, proof, bounds, upper_margin, retained, locked):
    small, large = prices['small'], prices['large']
    high = bounds['small'][1]
    low = bounds['large'][0]
    small_steps = (_cent_prices(small + CENT, high) if high is not None and 'small' not in locked else ())
    small_candidates = []
    # Keep the large anchor while the smallest possible raise can solve the inversion.
    for price in chain((small,), small_steps):
        small_table = table('small', price)
        if price != small:
            margin = band_margin(proof, 'small', retained=retained, anchor_price=price)
            if margin is None or margin > upper_margin:
                break
        if price_inversions(small_table):
            continue
        small_candidates.append((price, small_table))
        if not price_inversions(small_table + table('large', large)):
            return dict(small=price, large=large)
    if not small_candidates:
        return None
    # Cut the large anchor by the least amount that works with the available
    # small-side headroom, then keep the smallest raise needed at that price.
    large_steps = (_cent_prices(large - CENT, low, down=True) if low is not None and 'large' not in locked else ())
    lowest = large
    for price in large_steps:
        margin = band_margin(proof, 'large', anchor_price=price)
        if margin is None or margin < LARGE_MARGIN_FLOOR:
            break
        large_table = table('large', price)
        if not price_inversions(small_candidates[-1][1] + large_table):
            minimum = next(small for small, rows in small_candidates if not price_inversions(rows + large_table))
            return dict(small=minimum, large=price)
        lowest = price
    # At fixed bonuses the cross-band gap decreases monotonically in both
    # search directions. Preserve locked anchors and never round a residual.
    best = dict(small=small_candidates[-1][0], large=lowest)
    for band, value in best.items():
        lo, hi = bounds[band]
        if value != prices[band] and (lo is None or hi is None or not lo <= value <= hi):
            return None
    return best


def _legal_ending(cents):
    if cents < 1000:
        return cents % 10 == 9
    if cents < 10000:
        return cents % 50 == 49
    return cents % 100 == 99


def _rounding_choices(price, band, proof, bounds, limits, retained):
    lo, hi = bounds[band]
    if lo is None or hi is None:
        return [price], 'market_corridor_unavailable'
    cents = int(price / CENT)
    threshold = next((n for n in THRESHOLDS if 0 < cents - n < n * LIMIT), None)
    if threshold is None and _legal_ending(cents):
        return [price], None
    preferred = (threshold - 1 if threshold else
                 next(n for n in range(cents + 1, cents + 101) if _legal_ending(n)))
    if threshold is None and preferred > cents * (1 + LIMIT):
        return [price], 'rounding_move_limit'

    first = max(1, int((lo / CENT).to_integral_value(rounding=ROUND_CEILING)))
    last = min(int(hi / CENT), int(cents * (1 + LIMIT)))
    # Only a just-crossed threshold rounds down; every other ending rounds up, never
    # giving margin away for looks.
    options = sorted((n for n in range(first, last + 1) if _legal_ending(n)
                      and (n < cents if threshold else n > cents)),
                     key=lambda n: (abs(n - preferred), n))
    choices = []
    for value in options:
        candidate = value * CENT
        if lo <= candidate <= hi:
            margin = band_margin(proof, band, retained=retained, anchor_price=candidate)
            if band == 'large' and candidate < price:
                actual = band_margin(proof, band, anchor_price=candidate)
                if actual is None or actual < LARGE_MARGIN_FLOOR:
                    continue
            if margin is not None and limits[0] <= margin <= limits[1]:
                choices.append(candidate)
    return choices + [price], None if choices else 'no_legal_ending_in_corridor'


def price_perception(tiers, proof, margin_band, *, position=None, locked_bands=(), round_endings=True):
    """Return proposed tier prices and numeric evidence, without authorizing a write."""
    by_band = {band: [row for row in tiers if coin_quantity_band(row['purchase_k']) == band]
               for band in COIN_BAND_ANCHORS}
    anchors = {band: next(Decimal(row['native_price_usd']) for row in by_band[band] if row['purchase_k'] == k)
               for band, k in COIN_BAND_ANCHORS.items()}

    def table(band, price):
        return _band_prices(by_band[band], band, price, anchors[band])

    def tables(prices):
        return table('small', prices['small']) + table('large', prices['large'])

    target = Decimal(margin_band['target'])
    limits = target - CENT, target + CENT
    guard = margin_band.get('promotion_guard') or {}
    retained = (1 - Decimal(guard['business_discount']) if guard.get('active')
                and guard.get('business_discount') is not None else None)
    bounds = {band: tuple(Decimal(value) if value is not None else None for value in (row['low'], row['high']))
              for band, row in margin_band['bands'].items()}
    if position:
        for band, row in position['market_bands'].items():
            quotes = row['reference_package_usd']
            if 'Lootbar' not in quotes:
                continue
            terms = position['parameters'][band]
            lootbar = Decimal(quotes['Lootbar'])
            high = lootbar * (1 + Decimal(terms['p']))
            if 'U7Buy' in quotes:
                high = min(high, Decimal(quotes['U7Buy']) * (1 + Decimal(terms['u'])))
            # The legacy anchors round to the nearest cent. New changes must
            # stay on the allowed side of the exact market boundaries.
            bounds[band] = lootbar * (1 + Decimal(terms['p_low'])), high
    old_inversions = price_inversions(tiers)
    repaired = (_repair_inversion(anchors, table, proof, bounds, limits[1], retained, locked_bands)
                if old_inversions else anchors)
    rounding = {}
    prices = anchors.copy()
    if repaired is not None and old_inversions:
        remaining = price_inversions(tables(repaired))
        if remaining:
            if smaller_boundary_gap(old_inversions, remaining):
                prices = repaired
            repaired = None
    if repaired is not None and round_endings:
        def rounding_limits(band, price):
            # A band priced below the target band (large capped by the market) may round
            # within one point of where it sits; the 28% large floor and market corridor
            # still apply. The upper limit never goes past the target band.
            if band != 'large':
                return limits
            margin = band_margin(proof, band, retained=retained, anchor_price=price)
            if margin is None or margin >= limits[0]:
                return limits
            return margin - CENT, limits[1]

        choices = {band: (_rounding_choices(price, band, proof, bounds, rounding_limits(band, price), retained)
                          if band not in locked_bands else ([price], 'legacy_price_protection'))
                   for band, price in repaired.items()}
        admissible = {band: [price for price in options if not price_inversions(table(band, price))]
                      for band, (options, _) in choices.items()}
        pairs = ((small, large) for small in admissible['small'] for large in admissible['large'])
        # Prefer rounding both anchors, then retain one or both if rounding reintroduces an inversion.
        for small, large in sorted(pairs, key=lambda pair: (pair[0] == repaired['small']) + (pair[1] == repaired['large'])):
            prices = dict(small=small, large=large)
            if not price_inversions(tables(prices)):
                break
        for band, value in prices.items():
            old = repaired[band]
            gap = choices[band][1]
            if value == old and len(choices[band][0]) > 1:
                gap = 'rounding_would_invert'
            rounding[band] = dict(direction='up' if value > old else 'down' if value < old else 'unchanged', gap=gap)
    elif repaired is not None:
        prices = repaired
        rounding = {band: dict(direction='unchanged', gap='rounded_candidate_failed_proof') for band in anchors}
    old_margins = {band: band_margin(proof, band) for band in anchors}
    new_margins = {band: band_margin(proof, band, anchor_price=value) if value != anchors[band] else old_margins[band]
                   for band, value in prices.items()}

    def strings(values):
        return {key: str(value) if value is not None else None for key, value in values.items()}

    result = dict(old_anchors={band: format(value, '.2f') for band, value in anchors.items()},
                  new_anchors={band: format(value, '.2f') for band, value in prices.items()}, rounding=rounding,
                  old_tiers={row['purchase_k']: format(Decimal(row['native_price_usd']), '.2f') for row in tiers},
                  new_tiers={row['purchase_k']: format(Decimal(row['native_price_usd']), '.2f') for row in tables(prices)},
                  old_margins=strings(old_margins), new_margins=strings(new_margins),
                  old_inversions=old_inversions, new_inversions=price_inversions(tables(prices)))
    if repaired is None:
        result['gap'] = 'inversion_unresolved'
    else:
        result['repair_anchors'] = {band: format(value, '.2f') for band, value in repaired.items()}
    return result
