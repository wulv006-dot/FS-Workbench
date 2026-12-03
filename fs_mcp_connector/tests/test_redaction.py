import json
import unittest

from fs_mcp_connector import evolutions, g2g, sales
from fs_mcp_connector.redaction import redact
from fs_mcp_connector.accounts import project


class RedactionTests(unittest.TestCase):
    def test_business_projections_redact_nested_text_before_returning(self):
        original = 'ORDER-123 owner@example.test password=example'
        expected = 'ORDER-123 owner@example.test [凭据已移除]'
        sale = {'meta': {}, 'orders': [{'product': original}]}
        sales_page = sales.project(sale, json.dumps(sale).encode(), {'dataset': 'orders'})
        g2g_state = g2g.project({'rows': [{'title': original}]})
        evolution = evolutions.project({'config': {}, 'history': [], 'rows': [{'title': original}]})

        self.assertEqual(sales_page['rows'][0]['product'], expected)
        self.assertEqual(g2g_state['rows'][0]['title'], expected)
        self.assertEqual(evolution['rows'][0]['title'], expected)

    def test_credentials_in_free_text_are_removed_but_business_identity_is_retained(self):
        for secret in ('Authorization: Bearer SYNTHETIC_TOKEN_12345678901234567890',
                       'password: dummy123', '{"access_token":"SYNTHETIC_TOKEN"}',
                       'api_key=short-key', "'password': 'short value'", 'Authorization: Basic dXNlcjpwYXNz',
                       'Cookie: first=secret; second=another', '{"cookie":"short-secret"}',
                       '{"batoken":"short-secret"}', 'csrf=short-csrf'):
            text = '客户 owner@example.test UID 42 订单ORDER-123 '+secret
            with self.subTest(secret=secret):
                cleaned = redact(text)
                self.assertNotIn(secret, cleaned)
                self.assertNotIn(secret.split()[-1], cleaned)
                self.assertIn('owner@example.test UID 42 订单ORDER-123', cleaned)
                value = project({'entries': [{'note': text}]}, 'audit')
                self.assertEqual(value['entries'][0]['note'], cleaned)


if __name__ == '__main__':
    unittest.main()
