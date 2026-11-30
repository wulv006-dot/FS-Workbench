from datetime import date
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from traffic import archived_day, channel_packet, channel_windows, search_packet


class RankFixture:
    """One published snapshot with two historical dates and paginated views."""
    days = ('2026-11-22', '2026-11-29')

    def __init__(self):
        self.views = {}
        for i, day in enumerate(self.days):
            views = self.views[day] = {'manifest': dict(snapshot_id='seo-'+day, publication_date=day,
                facts_hash='fixture-'+day, data_status='available', games=['FC27'])}
            views['reino-health'] = [dict(source_date=day, latest_observation=day, status='available', valid_rate=1)]
            views['rank-overview'] = [dict(source_date=day, country='gb', device=device, visibility=values[i],
                monitored=2, valid=2) for device, values in [('mobile', (3, 5)), ('desktop', (4, 3))]]
            views['rank-keywords'] = [dict(source_date=day, keyword_id=str(j), keyword=word, group='coins-buy',
                country='gb', device=device, rank=ranks[i], effective_depth=20, state='valid',
                url=None, url_kind='none') for j, (word, device, ranks) in enumerate([
                    ('buy coins', 'mobile', (12, 8)), ('coins ps5', 'desktop', (7, None))])]
            views['competitors'] = [dict(source_date=day, device='mobile', country=None, brand=b, share=v[i])
                for b,v in [('MMOEXP',(10,20)), ('A',(40,20)), ('B',(20,33)), ('C',(20,18)), ('D',(10,9))]]

        current = self.views[self.days[1]]
        previous = self.views[self.days[0]]
        current['rank-trends'] = []
        current['rank-matrix'] = []
        for cur, old in zip(current['rank-overview'], previous['rank-overview']):
            old['valid'] = 1
            cur.update(week_change={'visibility': cur['visibility'] - old['visibility']}, week_comparable_top10=1)
            current['rank-trends'].extend([old, cur])
            current['rank-matrix'].append(dict(cur, group='coins-buy'))
        for row in list(current['rank-trends']):
            current['rank-trends'].append(dict(row, country=None))
        for cur, old in zip(current['rank-keywords'], previous['rank-keywords']):
            cur.update(previous_median=11, median_7d=9)
            for row in (old, cur):
                hit = int(0 < (row['rank'] or 0) <= 10)
                current['rank-trends'].append(dict(row, group=None, monitored=1, valid=1, best_rank=row['rank'],
                    top10=hit, week_comparable_top10=1, week_change={'top10': 1 if cur['device']=='mobile' else -1}))

        del self.views[self.days[0]]

    def get(self, ident, kind, query):
        day = ident.removeprefix('seo-')
        if day not in self.views:
            raise FileNotFoundError()
        view = self.views[day][kind]
        if kind == 'manifest':
            return view
        assert query['game'] == 'FC27'
        if kind == 'rank-trends':
            view = [r for r in view if all(r.get(k) == query.get(k) for k in ('country','group','keyword','device'))]
        offset = query['cursor']
        return dict(snapshot_id=ident, facts_hash=self.views[day]['manifest']['facts_hash'], game='FC27',
                    rows=view[offset:offset+1], next_cursor=offset+1 if offset+1 < len(view) else None)


class TrafficTest(unittest.TestCase):
    def test_rotated_previous_snapshot_uses_only_frozen_history(self):
        from seo_week import weekly_ranks
        fixture = RankFixture()
        end = fixture.days[1]
        def get(ident, kind, query):
            self.assertEqual(ident, 'seo-' + end, 'older snapshot rotated (410)')
            return fixture.get(ident, kind, query)
        ranks = weekly_ranks(end, get)
        vis = {r['device']: r for r in ranks['visibility']}
        self.assertEqual((vis['mobile']['previous'], vis['mobile']['current'], vis['mobile']['change']), (3, 5, 2))
        self.assertEqual((vis['mobile']['previous_valid'], vis['mobile']['current_valid']), (1, 2))
        self.assertEqual([(r['keyword'],r['movement']) for r in ranks['top10_changes']],
                         [('buy coins','entered'), ('coins ps5','left')])
        self.assertEqual(ranks['keyword_medians'][0]['previous_median'], 11)
        self.assertIsNone(ranks['competitors']['mobile'][0]['change_pp'])
        self.assertEqual(ranks['competitor_samples']['mobile'], dict(previous_valid=1, current_valid=2, comparable=1, different_words=False))

    def test_no_paired_keyword_history_keeps_medians_separate_from_crossings(self):
        from seo_week import weekly_ranks
        fixture = RankFixture()
        for row in fixture.views[fixture.days[1]]['rank-trends']:
            row['week_comparable_top10'] = 0
        ranks = weekly_ranks(fixture.days[1], fixture.get)
        self.assertIsNone(ranks['top10_changes'])
        self.assertEqual(ranks['uncompared_keywords'], 2)

    def test_same_keyword_across_groups_uses_the_paired_group_history(self):
        from seo_week import weekly_ranks
        fixture = RankFixture()
        data = fixture.views[fixture.days[1]]
        for row in list(data['rank-trends']):
            if row.get('keyword') == 'buy coins':
                data['rank-trends'].append(dict(row, group='coins-buy'))
                data['rank-trends'].append(dict(row, group='other', week_change={'top10':0}))
                row.update(monitored=2, valid=2)
        data['rank-keywords'].append(dict(data['rank-keywords'][0], group='other', keyword_id='other-id'))
        ranks = weekly_ranks(fixture.days[1], fixture.get)
        self.assertIn(('buy coins','coins-buy','entered'),
                      [(r['keyword'],r['group'],r['movement']) for r in ranks['top10_changes']])
        self.assertEqual(ranks['uncompared_keywords'], 0)

    def test_null_country_is_rejected_before_rendering(self):
        from seo_week import weekly_ranks
        fixture = RankFixture()
        fixture.views[fixture.days[1]]['rank-overview'][0]['country'] = None
        with self.assertRaisesRegex(ValueError, 'country'):
            weekly_ranks(fixture.days[1], fixture.get)

    def test_non_numeric_rank_is_rejected_before_it_reaches_the_archive(self):
        from seo_week import weekly_ranks
        fixture = RankFixture()
        fixture.views[fixture.days[1]]['rank-keywords'][0]['rank'] = '8'
        with self.assertRaisesRegex(ValueError, 'rank'):
            weekly_ranks(fixture.days[1], fixture.get)

    def test_missing_or_stale_endpoints_do_not_become_zero_or_movements(self):
        from seo_week import weekly_ranks
        fixture = RankFixture()
        fixture.views[fixture.days[1]]['reino-health'][0].update(latest_observation='2026-11-26', status='partial')
        ranks = weekly_ranks(fixture.days[1], fixture.get)
        self.assertTrue(ranks['coverage']['current']['stale'])
        self.assertIsNone(ranks['coverage']['current']['failure_rate'])
        self.assertEqual(ranks['status'], 'partial')
        self.assertIsNone(ranks['visibility'])
        self.assertIsNone(ranks['top10_changes'])
        fixture.views.clear()
        self.assertEqual(weekly_ranks(fixture.days[1], fixture.get)['status'], 'unavailable')

    def test_reino_health_without_any_observation_is_stale_not_zero_failure(self):
        from seo_week import weekly_ranks
        fixture = RankFixture()
        fixture.views[fixture.days[1]]['reino-health'][0].update(latest_observation=None, valid_rate=None, status='missing')
        proof = weekly_ranks(fixture.days[1], fixture.get)['coverage']['current']
        self.assertIs(proof['stale'], True)
        self.assertIsNone(proof['failure_rate'])

    def test_broken_keyword_continuation_rejects_the_rank_section(self):
        from seo_week import weekly_ranks
        fixture = RankFixture()
        def get(ident, kind, params):
            page = fixture.get(ident, kind, params)
            if kind == 'rank-keywords' and params['cursor'] and ident.endswith(fixture.days[1]):
                page['facts_hash'] = 'different-fixture'
            return page
        with self.assertRaisesRegex(ValueError, 'page_mismatch'):
            weekly_ranks(fixture.days[1], get)

    def test_ads_uses_first_comparable_archive(self):
        day = "2026-11-09"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / (day + "_" + day)
            target.mkdir()
            period = {"start": day, "end": day}
            for label, captured in (
                ("later_same_day", "2026-11-10T22:00:00+08:00"),
                ("first", "2026-11-09T16:00:45+00:00"),
                ("before_close", "2026-11-09T23:55:00+08:00"),
                ("late_backfill", "2026-11-15T00:55:25+08:00"),
            ):
                with gzip.open(target / (label + ".json.gz"), "wt", encoding="utf-8") as stream:
                    json.dump({"sourceAt": captured, "value": dict(period, period=period)}, stream)
            self.assertEqual(archived_day(root, day)[1], "first.json.gz")

    def test_gsc_keeps_same_weekday_when_latest_date_missing(self):
        days = {"current": ["2026-11-16", "2026-11-17", "2026-11-18"],
                "previous": ["2026-11-09", "2026-11-10", "2026-11-11"]}
        metric = {"clicks": 5, "impressions": 10, "ctr": 0.5, "position": 3}
        calls = []

        class Reader:
            def request(self, source, url, body):
                calls.append(body)
                if body["dimensions"] == ["date"]:
                    return {"rows": [dict(metric, keys=[day]) for day in days["previous"] + days["current"][:2]]}
                return {"rows": [metric]} if body["dimensions"] == [] else {"rows": []}

        result = search_packet(Reader(), days)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(result["coverage"]["previous"]["compared_days"], days["previous"][:2])
        self.assertEqual(result["coverage"]["current"]["compared_days"], days["current"][:2])
        self.assertTrue(all(call["dataState"] == "final" for call in calls))
        self.assertEqual({call["endDate"] for call in calls[1:]}, {"2026-11-10", "2026-11-17"})

    def test_attribution_retention_boundary_keeps_the_in_range_days(self):
        period = {"start": "2025-11-11", "end": "2025-11-21"}
        self.assertEqual(list(channel_windows(period, date(2025, 11, 19))), [
            {"start": "2025-11-11", "end": "2025-11-18"},
            {"start": "2025-11-19", "end": "2025-11-21"},
        ])

    def test_unobserved_channel_stays_unknown(self):
        periods = {"current": {"start": "2026-11-16", "end": "2026-11-18"},
                   "previous": {"start": "2026-11-09", "end": "2026-11-11"}}

        def response(window, channel, unlinked):
            return {"status_code": 200, "response_view": {"value_complete": True},
                    "data_context": {"": {"effective_scope": dict(periods[window], gid="1327", site_id="all", status="all",
                                                               channel="all"), "coverage": {"unlinked_attribution_rows": unlinked}}},
                    "data": [{"channel": channel, "label": channel, "orders": 1, "admin_paid_usd": "1.10",
                              "order_share": 1, "conflict_orders": 0, "missing_admin_usd_orders": 0}]}

        output = channel_packet(periods, "all", {"current": response("current", "SEO", 0),
                                                  "previous": response("previous", "unknown", 1)})
        seo = next(row for row in output["channels"] if row["key"] == "SEO")
        self.assertEqual(output["status"], "partial")
        self.assertEqual(output["previous"]["sales_usd"], 1.10)
        self.assertIsNone(seo["previous"])


if __name__ == "__main__":
    unittest.main()
