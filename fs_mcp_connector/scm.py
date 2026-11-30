"""Read settled and losing FC27 Coins offers and shipment batches from GameSCM."""
from datetime import date
from functools import partial
import hashlib
import json
import re
import secrets
import stat
import time
from urllib.parse import urlencode

from .backend import Backend, BackendError
from .catalog import ValidationError


PERMISSION = '/api/fc27/cloud/monitor'
ROOT = '/open-api/v1/buyer/'
LIMITS = {'timeout_seconds': 25, 'response_bytes': 4194304, 'request_bytes': 16384}
DAY = {'type': 'string', 'pattern': '[0-9]{4}-[0-9]{2}-[0-9]{2}'}
OPS = {
    'scm.comparisons': ('按比价单创建日分页查询 MMOEXP FC27 Coins 中标及落选报价；空页也需按 next_page 续读。',
                        {'start': DAY, 'end': DAY, 'page': {'type': 'integer', 'minimum': 1, 'maximum': 100000}}),
    'scm.candidates': ('按比价 ID 查询候选资格、原因、报价币种与中标状态。',
                       {'id': {'type': 'integer', 'minimum': 1}}),
    'scm.shipments': ('按采购单号查询发货与调整批次、实际数量、金额、币种和终批状态；含跨周批次。',
                      {'purchase_order_no': {'type': 'string', 'pattern': 'PO[0-9]{1,40}'}}),
}


def operations():
    for name, (description, properties) in OPS.items():
        yield {'name': name, 'module': 'scm-procurement', 'adapter': 'scm',
               'path': PERMISSION, 'method': 'GET', 'permission_path': PERMISSION,
               'input_schema': {'type': 'object', 'properties': properties, 'required': list(properties),
                                'additionalProperties': False},
               'description': description, 'limits': LIMITS, 'fixed': {}, 'path_parameters': [],
               'provenance': {'source': 'fs_mcp_connector/scm.py', 'upstream': 'GameSCM buyer OpenAPI',
                              'scope': 'mmoexp / FC 27 Coins', 'timezone': 'Asia/Shanghai',
                              'mapping_status': 'upstream_week_reconciled_FS_production_not_verified'}}


def configured_scm(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None, ()
    if not stat.S_ISREG(mode) or mode & 0o077:
        raise ValueError('scm_config_requires_private_file')
    config = json.loads(path.read_bytes())
    names = config['subjects']
    if not isinstance(names, list) or not names or not all(isinstance(n, str) and n.strip() == n and n for n in names):
        raise ValueError('scm_subjects_required')
    if not all(isinstance(config.get(k), str) and re.fullmatch(r'[A-Za-z0-9_-]{12,256}', config[k])
               for k in ('app_key', 'app_secret')):
        raise ValueError('invalid_scm_key_format')
    return SCM(config['app_key'], config['app_secret']), names


def fields(row, names):
    # Project flat business fields only, even if an upstream field changes type.
    return {name: row[name] for name in names.split() if name in row
            and (row[name] is None or type(row[name]) in (str, int, float, bool))}


def coin_order(row, items):
    return row.get('channel_code') == 'mmoexp' and bool(items) and all(
        item.get('game_name') == 'FC 27' and item.get('product_name') == 'FC 27 Coins' for item in items)


class SCM:
    def __init__(self, key, secret, transport=None):
        self.key, self.secret = key, secret
        self.transport = transport or partial(Backend.request_origin, 'https://api.gamescm.com')

    def get(self, path, params=None):
        params = params or {}
        timestamp = str(int(time.time()))
        nonce = secrets.token_hex(12)
        signed = dict(params, timestamp=timestamp, nonce_str=nonce)
        canonical = '&'.join(f'{k}={signed[k]}' for k in sorted(signed)) + '&key=' + self.secret
        signature = hashlib.md5(canonical.encode()).hexdigest().upper()
        headers = {'Accept': 'application/json', 'Accept-Encoding': 'identity', 'X-App-Key': self.key,
                   'X-Timestamp': timestamp, 'X-Nonce-Str': nonce, 'X-Sign': signature}
        target = ROOT + path + ('?' + urlencode(params) if params else '')
        status, raw = self.transport('GET', target, headers, None, LIMITS)
        if status != 200:
            raise BackendError('scm_http_rejected', status if 400 <= status <= 599 else 502)
        try:
            envelope = json.loads(raw)
            if envelope['code'] != 200:
                raise BackendError('scm_query_rejected', 502)
            if not isinstance(envelope['data'], dict):
                raise ValueError()
            return envelope['data']
        except (KeyError, TypeError, ValueError):
            raise BackendError('scm_invalid_response', 502) from None

    def comparisons(self, start, end, page):
        try:
            span = (date.fromisoformat(end) - date.fromisoformat(start)).days
        except ValueError:
            raise ValidationError('invalid_date') from None
        if not 0 <= span < 31:
            raise ValidationError('invalid_date_range')
        size = 50
        upstream = self.get('comparison/list', {'created_at_start': start+' 00:00:00',
                            'created_at_end': end+' 23:59:59', 'page': page, 'page_size': size})
        rows = []
        for record in upstream['list']:
            if not coin_order(record, record['items']):
                continue
            if not start <= record['created_at'][:10] <= end:
                raise BackendError('scm_date_filter_mismatch', 502)
            row = fields(record, 'id comparison_no status created_at comparison_time awarded_supplier_id')
            row['base_currency'] = (record.get('inquiry') or {}).get('base_currency')
            row['purchase_order_nos'] = [n for n in record['purchase_order_nos'] or [] if isinstance(n, str)]
            row['offers'] = [fields(i, 'quotation_id supplier_id platform_name quantity base_total_price is_awarded')
                             for i in record['items']]
            rows.append(row)
        return {'rows': rows, 'next_page': page+1 if page*size < upstream['total'] else None}

    def candidates(self, id):
        detail = self.get('comparison/'+str(id))
        if detail['comparison']['id'] != id or not coin_order(detail['comparison'], detail['products']):
            raise BackendError('scm_record_outside_scope', 404)
        candidates = []
        for supplier in detail['supplier_totals']:
            candidate = fields(supplier, 'supplier_id quotation_id eligible is_awarded total_amount supplier_currency supplier_total_amount')
            candidate['ineligible_reasons'] = [s for s in supplier['ineligible_reasons'] or [] if isinstance(s, str)]
            candidates.append(candidate)
        return {'id': id, 'base_currency': fields(detail.get('order_info') or {}, 'base_currency').get('base_currency'),
                'sales_currency': detail.get('sales_currency'), 'candidates': candidates}

    def shipments(self, purchase_order_no):
        index = self.get('purchase-order/list', {'purchase_order_no': purchase_order_no, 'page': 1, 'page_size': 50})
        matches = [p for p in index['list'] if p.get('purchase_order_no') == purchase_order_no]
        if len(matches) != 1:
            raise BackendError('scm_purchase_order_not_resolved', 404)
        record = self.get('purchase-order/'+str(int(matches[0]['id'])))
        if record['purchase_order_no'] != purchase_order_no or not coin_order(record, record['items']):
            raise BackendError('scm_record_outside_scope', 404)
        batches = []
        for shipment in record['shipments']:
            row = fields(shipment, 'shipment_no biz_type supplier_id currency ship_time ship_start_time is_final')
            row['items'] = [fields(i, 'product_name external_product_code quantity total_price')
                            for i in shipment['items'] if i['product_name'] == 'FC 27 Coins']
            batches.append(row)
        return {'purchase_order_no': purchase_order_no, 'shipments': batches}

    def query(self, name, arguments):
        return {'scm.comparisons': self.comparisons, 'scm.candidates': self.candidates,
                'scm.shipments': self.shipments}[name](**arguments)

