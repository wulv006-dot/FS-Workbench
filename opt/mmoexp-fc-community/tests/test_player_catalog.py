import unittest
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, patch

from player_catalog import PlayerCatalog


def model(mid=101, title='Erling Haaland/91/ST++/Gold Non Rare'):
    return {'id': mid, 'gid': 1327, 'cid': 9627, 'status': 1, 'is_put': 1,
            'title': title, 'more': {'extend': [{'key': 'player_id', 'value': '1'}]}}


def goods(mid=101, aid=21587):
    return {'id': 201, 'mid': mid, 'gid': 1327, 'cid': 9627, 'aid': aid,
            'site_id': 266, 'title': model(mid)['title'], 'status': 1, 'num': 1,
            'sku_switch': 0, 'attr_switch': 1, 'auto_off': 0, 'total': 0, 'price': '4.40501',
            'unit_price': '4.40501', 'discount': 100,
            'more': {'saleprop': [], 'skuTableSet': []}}


class Client:
    def __init__(self):
        self.models = [model(), model(102, 'Erling Haaland/91/ST++/Gold Non Rare/Signature')]
        self.row = goods()
        self.calls = []

    def category_tree(self, **kwargs):
        return [{'id': 9627}]

    def list_models(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(rows=self.models[:kwargs['limit']], total=len(self.models))

    def list_tags(self, **kwargs):
        return [{'id': 12, 'name': 'Popular', 'gid': 1327, 'cate_id': ['9627'], 'status': 1},
                {'id': 13, 'name': 'Disabled', 'gid': 1327, 'cate_id': ['9627'], 'status': 0}]

    def get_model(self, mid):
        return {'data': {'row': next(r for r in self.models if r['id'] == mid)}}

    def list_goods(self, **kwargs):
        return SimpleNamespace(rows=[self.row], total=1)

    def get_goods(self, goods_id):
        return dict(self.row)


class PlayerCatalogTests(unittest.TestCase):
    def setUp(self):
        self.client = Client()
        self.catalog = PlayerCatalog(self.client)

    def test_options_fan_out_and_warm_quote_reads_only_its_live_goods(self):
        scope = {201: goods(aid=21587), 202: dict(goods(aid=21585), id=202),
                 203: dict(goods(aid=21589), id=203)}
        started = Barrier(3, timeout=2)

        def detail(goods_id):
            started.wait()
            return scope[goods_id]

        self.client.list_goods = Mock(return_value=SimpleNamespace(rows=list(scope.values()), total=3))
        self.client.get_model = Mock(wraps=self.client.get_model)
        self.client.category_tree = Mock(wraps=self.client.category_tree)
        self.client.get_goods = detail
        self.assertEqual([row['id'] for row in self.catalog.options('players:101')], ['201', '202', '203'])
        self.client.get_goods = Mock(side_effect=scope.__getitem__)
        quote = self.catalog.quote('players:101', '203')
        self.assertEqual((quote['amount'], quote['option_label']), ('4.41', 'PC'))
        self.client.get_goods.assert_called_once_with(203)
        self.client.list_goods.assert_called_once()
        self.client.get_model.assert_called_once()
        self.client.category_tree.assert_called_once()

    def test_bounded_search_keeps_variants_and_separate_futbin_id(self):
        result = self.catalog.search('Haaland', limit=2)
        self.assertEqual([x['id'] for x in result['items']], ['players:101', 'players:102'])
        self.assertEqual(result['items'][0]['rating'], 91)
        self.assertEqual(result['items'][1]['card_type'], 'Signature')
        self.assertEqual(result['items'][0]['futbin_player_id'], '1')
        self.assertEqual(self.client.calls[0]['limit'], 2)
        for query in ('', 'x', '%a', 'a_b', 'a' * 81, 'a\nb'):
            with self.subTest(query=query), self.assertRaises(ValueError):
                self.catalog.search(query)
        with self.assertRaises(ValueError):
            self.catalog.search('Haaland', limit=26)

    def test_featured_consumes_explicit_ids_and_rejects_wrong_category(self):
        result = self.catalog.featured([102, 101])
        self.assertEqual([x['id'] for x in result], ['players:102', 'players:101'])
        self.client.models[0]['cid'] = 9625
        with patch('quote_catalog.time.monotonic', return_value=float('inf')), self.assertRaises(ValueError):
            self.catalog.featured([101])
        with self.assertRaises(ValueError):
            self.catalog.featured([101, 101])

    def test_live_contract_allows_unlisted_models_and_uses_sale_price(self):
        self.assertEqual(self.catalog.options('players:101'), [{'id': '201', 'label': 'PlayStation 5'}])
        self.assertEqual(self.catalog.quote('players:101', '201')['amount'], '4.41')
        catalog = PlayerCatalog(self.client, verified_prices={101: [21587]})
        self.assertEqual(catalog.options('players:101'), [{'id': '201', 'label': 'PlayStation 5'}])
        self.assertEqual(catalog.quote('players:101', '201')['amount'], '4.41')
        self.client.row['price'] = self.client.row['unit_price'] = '5.1'
        self.assertEqual(catalog.quote('players:101', '201')['amount'], '5.10')

    def test_platform_quote_uses_one_live_goods_read_and_rejects_bad_mapping(self):
        calls = []
        original = self.client.get_goods
        def counted(goods_id):
            calls.append(goods_id)
            return original(goods_id)
        self.client.get_goods = counted
        self.assertEqual(self.catalog.quote_for_platform('players:101', 'PlayStation 5')['amount'], '4.41')
        self.assertEqual(calls, [201])
        self.client.row['price'] = self.client.row['unit_price'] = '6.22'
        self.assertEqual(self.catalog.quote_for_platform('players:101', 'PlayStation 5')['amount'], '6.22')
        for platform in ('PC', 'wrong'):
            with self.assertRaises(ValueError):
                self.catalog.quote_for_platform('players:101', platform)
        self.client.list_goods = lambda **kwargs: SimpleNamespace(rows=[goods(), dict(goods(), id=202)], total=2)
        with patch('quote_catalog.time.monotonic', return_value=float('inf')), self.assertRaises(ValueError):
            self.catalog.quote_for_platform('players:101', 'PlayStation 5')
        self.client.list_goods = lambda **kwargs: SimpleNamespace(rows=[goods()], total=2)
        with patch('quote_catalog.time.monotonic', return_value=float('inf')), self.assertRaises(ValueError):
            self.catalog.quote_for_platform('players:101', 'PlayStation 5')
        self.client.list_goods = lambda **kwargs: SimpleNamespace(rows=[goods()], total=1)
        self.client.row['mid'] = 102
        with self.assertRaises(ValueError):
            self.catalog.quote_for_platform('players:101', 'PlayStation 5')

    def test_quote_rejects_unverified_or_complex_goods(self):
        catalog = PlayerCatalog(self.client, verified_prices={101: [21587]})
        for change in ({'aid': 99999}, {'site_id': 0}, {'mid': 102}, {'status': 0},
                       {'sku_switch': 1}, {'attr_switch': 0}, {'num': 2},
                       {'price': 'NaN'}, {'price': '1'},
                       {'more': {'saleprop': [{'price': 1}], 'skuTableSet': []}},
                       {'more': {}}, {'title': 'different'}):
            original = self.client.row
            self.client.row = {**original, **change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                catalog.quote('players:101', '201')
            self.client.row = original

    def test_live_mapping_rejects_duplicate_incomplete_and_wrong_version(self):
        for rows, total in (([goods(), dict(goods(), id=202)], 2), ([goods()], 2)):
            self.client.list_goods = lambda **kwargs: SimpleNamespace(rows=rows, total=total)
            with patch('quote_catalog.time.monotonic', return_value=float('inf')), self.assertRaises(ValueError):
                self.catalog.quote('players:101', '201')
        self.client.list_goods = lambda **kwargs: SimpleNamespace(rows=[goods()], total=1)
        self.client.row['title'] += '/Signature'
        with self.assertRaises(ValueError):
            self.catalog.quote('players:101', '201')

    def test_quote_uses_one_validated_detail_and_rejects_a_later_platform_switch(self):
        original = self.client.get_goods
        calls = []
        def changing(goods_id):
            row = original(goods_id)
            if calls:
                row['aid'] = 21589
            calls.append(goods_id)
            return row
        self.client.get_goods = changing
        self.assertEqual(self.catalog.quote('players:101', '201')['amount'], '4.41')
        self.assertEqual(calls, [201])
        with self.assertRaises(ValueError):
            self.catalog.quote('players:101', '201')

    def test_live_goods_inspection_exposes_actual_mapping_without_approving_price(self):
        result = self.catalog.inspect_goods('players:101')
        ps = next(row for row in result['platforms'] if row['aid'] == 21587)
        self.assertEqual(ps['goods_id'], 201)
        self.assertEqual(ps['sale_price'], '4.41')
        self.assertTrue(ps['available'])
        self.assertFalse(ps['verified'])
        self.assertTrue(ps['quote_enabled'])
        self.assertEqual(self.catalog.verified_prices, {})
        self.assertEqual(len(self.catalog.options('players:101')), 1)
        self.assertTrue(all(row['reason'] == 'missing' for row in result['platforms'] if row['aid'] != 21587))
        self.client.row['status'] = 0
        ps = next(row for row in self.catalog.inspect_goods('players:101')['platforms'] if row['aid'] == 21587)
        self.assertFalse(ps['available'])
        self.assertIsNone(ps['sale_price'])
        self.client.row['mid'] = 102
        ps = next(row for row in self.catalog.inspect_goods('players:101')['platforms'] if row['aid'] == 21587)
        self.assertIsNone(ps['goods_id'])
        self.assertFalse(ps['available'])

    def test_stock_contract_distinguishes_unlimited_from_auto_off_stock(self):
        catalog = PlayerCatalog(self.client, verified_prices={101: [21587]})
        # Live contract: auto_off=0 / total=0 is not an out-of-stock product.
        self.assertEqual(catalog.quote('players:101', '201')['amount'], '4.41')
        self.client.row.update(auto_off=1, total='1')
        self.assertEqual(catalog.quote('players:101', '201')['amount'], '4.41')
        for change in ({'total': 0}, {'total': '-1'}, {'total': 'NaN'}, {'total': True},
                       {'auto_off': 2}, {'auto_off': None}, {'total': None}):
            original = self.client.row
            self.client.row = {**original, **change}
            with self.subTest(change=change), self.assertRaises(ValueError):
                catalog.quote('players:101', '201')
            self.client.row = original
        for key in ('total', 'auto_off'):
            original = self.client.row
            self.client.row = {k: v for k, v in original.items() if k != key}
            with self.subTest(key=key), self.assertRaises(ValueError):
                catalog.quote('players:101', '201')
            self.client.row = original
        self.client.models[0]['status'] = 0
        with patch('quote_catalog.time.monotonic', return_value=float('inf')), self.assertRaises(ValueError):
            catalog.quote('players:101', '201')

    def test_tag_browsing_is_configured_and_filters_one_bounded_page(self):
        self.client.models[0]['tid'] = ['12']
        self.client.models[1]['tid'] = ['13']
        catalog = PlayerCatalog(self.client, tag_client=self.client, allowed_tag_ids=[12, 13])
        self.assertEqual(catalog.tags(), [{'id': '12', 'name': 'Popular'}])
        result = catalog.browse_tag(12, limit=2)
        self.assertEqual([item['id'] for item in result['items']], ['players:101'])
        with self.assertRaises(ValueError):
            catalog.browse_tag(13)


    def test_recommended_uses_admin_flag_and_keeps_raw_page_cursor(self):
        self.client.models[0]['is_rec'] = 0
        self.client.models[1]['is_rec'] = '1'
        result = self.catalog.recommended(limit=1)
        self.assertEqual(result['items'], [])
        self.assertTrue(result['has_more'])
        result = self.catalog.recommended(limit=2)
        self.assertEqual([r['id'] for r in result['items']], ['players:102'])
        self.client.models[1]['status'] = 0
        self.assertEqual(self.catalog.recommended(limit=2)['items'], [])

    def test_tag_ids_can_use_the_existing_comma_separated_contract(self):
        self.client.models[0]['tid'] = '12,13'
        catalog = PlayerCatalog(self.client, tag_client=self.client, allowed_tag_ids=[12])
        self.assertEqual(catalog.browse_tag(12)['items'][0]['id'], 'players:101')


if __name__ == '__main__':
    unittest.main()
