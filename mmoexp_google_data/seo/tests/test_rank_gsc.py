import unittest
from mmoexp_google_data.seo.sources import path_expression


class RankGsc(unittest.TestCase):
    def test_regex_batches_are_bounded_and_keep_literals(self):
        import re
        from mmoexp_google_data.seo.rank_gsc import patterns
        terms={'special+word.'+str(i) for i in range(900)}
        groups=list(patterns(terms));self.assertGreater(len(groups),1)
        self.assertTrue(all(len(p)<4096 for p in groups));compiled=list(map(re.compile,groups))
        self.assertTrue(all(sum(bool(p.fullmatch(q)) for p in compiled)==1 for q in terms))
        self.assertFalse(any(p.fullmatch('specialwordX11') for p in compiled))

    def test_only_monitored_normalized_query_country_pairs_survive_paged_regex(self):
        from mmoexp_google_data.seo.rank_gsc import DimensionSource
        calls=[]
        def request(kind,url,body):
            calls.append(body)
            self.assertEqual(kind,'gsc'); self.assertEqual(body['dimensions'],['date','query','country'])
            self.assertEqual(body['dimensionFilterGroups'][0]['filters'][0]['expression'],path_expression('FC27'))
            keys=[('  FC   Coins ','deu'),('fc coins','fra'),('other','deu')][body['startRow']:][:body['rowLimit']]
            return dict(rows=[dict(keys=['2026-11-25',q,c],clicks=2,impressions=11,position=4) for q,c in keys])
        source=DimensionSource('gsc_query',request,dict(resource='fixture',timezone='America/Los_Angeles',page_size=2))
        rows=source.read_day('2026-11-25', {('de','fc coins')}, lambda:True)
        self.assertEqual([r['country'] for r in rows],['de']); self.assertEqual(rows[0]['query'],'fc coins')
        self.assertEqual(len(calls),2)
