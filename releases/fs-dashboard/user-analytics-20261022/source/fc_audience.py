"""Build a weekly FC audience CSV from the published purchase projection."""
import csv
from datetime import timedelta
from decimal import Decimal
from io import StringIO
import json
import re

from user_contract import stamp

SITE = '266'
FC26, FC27 = '833', '1327'
GAMES = (FC26, FC27)
SEGMENTS = ('high_value_seed', 'fc27_lapsed', 'fc26_not_fc27', 'exclude_recent_buyers')
FIELDS = ('segment', 'email', 'phone_e164', 'country', 'fc27_total_usd', 'last_paid_date')


def _phone_and_country(telephone, country):
    import phonenumbers

    country = country.strip().upper()
    if country == 'UK':
        country = 'GB'
    if country not in phonenumbers.SUPPORTED_REGIONS:
        country = ''
    telephone = telephone.strip()
    if not re.fullmatch(r'[+0-9().\s-]{5,64}', telephone):
        return '', country
    if telephone.startswith('00'):
        telephone = '+' + telephone[2:]
    try:
        number = phonenumbers.parse(telephone, country or None)
    except phonenumbers.NumberParseException:
        return '', country
    if not phonenumbers.is_valid_number(number):
        return '', country
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164), country


def build_issue(orders, contacts, cutoff, config):
    """Return aggregate metadata and CSV bytes for an exclusive Shanghai cutoff.

    Contacts are keyed by order key with values (customer ID, paid timestamp,
    primary email, telephone, country). An observed blank phone is authoritative.
    """
    from customer_segments import tier

    observation = cutoff.date() - timedelta(days=1)
    buyers = {}
    for order in orders:
        if (order['site'] != SITE or order['gid'] not in GAMES or not order['valid']
                or not order['customer_id']):
            continue
        paid = stamp(order['paid_at'])
        if paid >= cutoff:
            continue
        person = buyers.setdefault(order['customer_id'], dict(last=None, fc26=False, fc27_last=None, total=None))
        latest = (paid, order['order_key'])
        person['last'] = max(person['last'] or latest, latest)
        if order['gid'] == FC26:
            person['fc26'] = True
        else:
            person['fc27_last'] = max(person['fc27_last'] or paid.date(), paid.date())
            amount = json.loads(order['body']).get('amount_usd')
            if amount is not None:
                person['total'] = (person['total'] or Decimal(0)) + Decimal(amount)

    rows = {segment: [] for segment in SEGMENTS}
    with_phone = 0
    for customer_id, buyer in buyers.items():
        fc27_last = buyer['fc27_last']
        total = buyer['total']
        paid, order_key = buyer['last']
        included = (
            total is not None and tier(total, FC27, config) in ('high', 'ultra'),
            fc27_last is not None and 14 <= (observation - fc27_last).days <= 90,
            buyer['fc26'] and fc27_last is None,
            0 <= (observation - paid.date()).days < 7,
        )
        if not any(included):
            continue
        contact = contacts.get(order_key)
        if contact is None or contact[:2] != (customer_id, paid.isoformat()):
            raise ValueError('audience_contact_backfill_incomplete')
        _, _, email, telephone, country = contact
        phone, country = _phone_and_country(telephone, country)
        with_phone += bool(phone)
        # Preserve ordinary plain-text addresses while neutralizing Excel formula leaders.
        if email.startswith(('=', '+', '-', '@', '\t', '\r', '\n', '＝', '＋', '－', '＠')):
            email = "'" + email
        spend = int(total) if total is not None else (0 if fc27_last is None else '')
        for segment, matches in zip(SEGMENTS, included):
            if matches:
                rows[segment].append((email, phone, country, spend, paid.date().isoformat()))

    output = StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(FIELDS)
    for segment, members in rows.items():
        writer.writerows((segment, *member) for member in sorted(members, key=lambda member: member[0]))
    metadata = dict(cutoff_date=observation.isoformat(), phone_customers=with_phone,
                    counts={segment: len(members) for segment, members in rows.items()},
                    phone_counts={segment: sum(bool(member[1]) for member in members)
                                  for segment, members in rows.items()})
    return metadata, output.getvalue().encode('utf-8-sig')
