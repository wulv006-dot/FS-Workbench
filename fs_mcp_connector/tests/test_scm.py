import hashlib
import json
import unittest
from urllib.parse import parse_qsl, urlsplit

from fs_mcp_connector.backend import Backend, BackendError
from fs_mcp_connector.catalog import Catalog, CatalogPermissionError, ValidationError
from fs_mcp_connector.portal import Principal
from fs_mcp_connector.scm import SCM


class SCMTests(unittest.TestCase):
    def setUp(self):
        self.p = Principal('buyer', 'fixture_cookie')
        self.catalog = Catalog(lambda *_: 200, scm_subjects=['buyer'])
        self.calls = []
        self.replies = []
        def transport(method, target, headers, body, limits):
            self.assertEqual(method, 'GET')
            self.assertNotIn('Cookie', headers)
            self.assertIsNone(body)
            args = dict(parse_qsl(urlsplit(target).query))
            args.update(timestamp=headers['X-Timestamp'], nonce_str=headers['X-Nonce-Str'])
            expected = '&'.join(f'{k}={args[k]}' for k in sorted(args)) + '&key=testsecret'
            self.assertEqual(headers['X-Sign'], hashlib.md5(expected.encode()).hexdigest().upper())
            self.calls.append(target)
            return 200, json.dumps({'code': 200, 'data': self.replies.pop(0)}).encode()
        self.backend = Backend(self.catalog, 'https://fs.example', scm=SCM('testkey', 'testsecret', transport))
        self.coin = {'product_name': 'FC 27 Coins', 'game_name': 'FC 27'}
        self.record = {'channel_code': 'mmoexp', 'items': [self.coin], 'id': 1}

    def query(self, name, args):
        return self.backend.query(self.p, name, args)['data']

    def test_unconfigured_catalog_does_not_register_procurement_reads(self):
        catalog = Catalog(lambda *_: 200)
        with self.assertRaises(ValidationError) as error:
            catalog.operation('scm.candidates')
        self.assertEqual(error.exception.code, 'unknown_operation')
        self.assertNotIn('fc27_scm_procurement', {
            guide['id'] for guide in catalog.list(self.p)['data_methods']['guides']
        })

    def test_denied_and_hidden(self):
        guide = self.catalog.list(self.p, module='scm-procurement')['data_methods']
        self.assertEqual(guide['guides'][0]['operations'], ['scm.comparisons', 'scm.candidates', 'scm.shipments'])
        self.assertEqual([s['id'] for s in guide['sources']], ['scm_procurement'])
        other = Principal('other', 'cookie')
        self.assertNotIn('fc27_scm_procurement', str(self.catalog.list(other)['data_methods']))
        self.assertFalse(any(r['name'].startswith('scm.') for r in self.catalog.list(other)['operations']))
        with self.assertRaises(CatalogPermissionError):
            self.backend.query(other, 'scm.candidates', {'id': 1})
        self.catalog.authorize = lambda *_: 403
        with self.assertRaises(CatalogPermissionError):
            self.query('scm.candidates', {'id': 1})
        self.assertFalse(self.calls)

    def test_lists_preserve_continuation_and_finite_range(self):
        args = {'start': '2026-11-23', 'end': '2026-11-29', 'page': 1}
        with self.assertRaises(ValidationError):
            self.query('scm.comparisons', {**args, 'end': '2027-01-29'})
        self.replies.append({'list': [dict(self.record, channel_code='other')], 'total': 51})
        self.assertEqual(self.query('scm.comparisons', args), {'rows': [], 'next_page': 2})

    def test_qualification_reasons_and_shipment_projection(self):
        self.replies.append({'comparison': self.record, 'products': [self.coin],
            'supplier_totals': [{'supplier_id': 2, 'eligible': False, 'is_awarded': False,
                                 'ineligible_reasons': ['margin'], 'trade_info': 'hidden'}]})
        self.assertEqual(self.query('scm.candidates', {'id': 1})['candidates'],
                         [{'supplier_id': 2, 'eligible': False, 'is_awarded': False, 'ineligible_reasons': ['margin']}])
        po = {'purchase_order_no': 'PO333', 'id': 7}
        self.replies.extend([{'list': [po]}, {**self.record, **po, 'out_buyer_email': 'hidden',
                             'shipments': [{'shipment_no': 'S1', 'is_final': 0, 'biz_type': 2,
                                            'items': [{**self.coin, 'quantity': 1, 'trade_info': 'hidden'}]}]}])
        result = self.query('scm.shipments', {'purchase_order_no': 'PO333'})
        self.assertNotIn('hidden', str(result))
        self.assertEqual(result['shipments'][0]['is_final'], 0)
        self.assertEqual(result['shipments'][0]['items'][0]['quantity'], 1)
        self.assertTrue(self.calls[-1].endswith('/purchase-order/7'))

    def test_scope_including_mixed_order_fails_closed(self):
        self.replies.append({'comparison': self.record, 'products': [self.coin, dict(self.coin, product_name='other')]})
        with self.assertRaises(BackendError):
            self.query('scm.candidates', {'id': 1})
        with self.assertRaises(ValidationError):
            self.query('scm.shipments', {'purchase_order_no': '../other'})

