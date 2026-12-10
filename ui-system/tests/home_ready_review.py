"""Chromium review of the ready cells against the real G0-2 closed store (#1549/#1550).

Every read goes through FCDetails and home_closed_store.read; packets are written where
home_closed_store.publish writes them. HOME_READY is not touched (except one module-switch test): the shipped
ready table is what is tested.

  python ui-system/tests/home_ready_review.py                 # modules injected into the page
  HOME_CANDIDATE=<built index.html> HOME_SHOTS=<dir> python ui-system/tests/home_ready_review.py
"""
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
from home_multigame_review import GAMES, Multigame  # noqa: E402
from home_closed_store import location, projection_revision  # noqa: E402
from home_runtime import summary_projection  # noqa: E402
from home_snapshot import DETAIL_FILTERS  # noqa: E402

CANDIDATE = Path(os.environ['HOME_CANDIDATE']) if os.environ.get('HOME_CANDIDATE') else None
SHOTS = Path(os.environ['HOME_SHOTS']) if os.environ.get('HOME_SHOTS') else None
HOT = ('FC27', 'POE2', 'D4', 'AION2', 'WOW_FOREVER')
PERIOD = {'yesterday': 'yesterday', 'week': 'week', 'month': 'month-closed'}


def bounds(range_, anchor):
    end = anchor - timedelta(days=1)
    start = end if range_ == 'yesterday' else anchor - timedelta(days=7) if range_ == 'week' else anchor.replace(day=1)
    return start.isoformat(), end.isoformat()


def summary_data(profile, start, end, sales, rate, orders=42, games=None):
    cutoff = (date.fromisoformat(end) + timedelta(days=1)).isoformat() + ' 00:00'
    span = {'start': start + ' 00:00', 'end': cutoff}
    q = dict(start=start, end=end, profile=profile, grain='day', period=span,
             contractId='admin-paid-order-labelled-supplement-v3-scope-repeat')
    metric = lambda v, u: dict(value=v, unit=u, status='available')
    dims = {'channels': [{'code': 'www.mmoexp.com', 'name': 'MMOEXP', 'orders': orders - 2, 'revenueUsd': round(sales - 10, 2)},
                         {'code': 'www.iggm.com', 'name': 'IGGM', 'orders': 2, 'revenueUsd': 10.0}]}
    a = dict(status='available', period=span, currency='USD', normalisedScope='all-websites', capturedAt=cutoff,
             filters={'site': '', 'pay_status': 1}, metrics={'revenueUsd': metric(sales, 'USD'), 'orders': metric(orders, 'orders')},
             dimensions=dims)
    o = dict(status='available', period=span, currency='USD', normalisedScope='all-websites', capturedAt=cutoff,
             metrics={'profitMarginPct': metric(rate, 'percent')})
    data = summary_projection(q, a, o)
    if games is not None:  # as home_closed.archive_summary adds them for MMOEXP
        data['profile']['supplement']['dimensions']['games'] = [
            {k: row.get(k) for k in ('adminGameId', 'name', 'orders', 'revenueUsd')} for row in games]
    return data


def detail_data(range_, start, end, version, unassigned=0):
    stop = (date.fromisoformat(end) + timedelta(days=1)).isoformat() + ' 00:00'
    span = dict(start=start + ' 00:00', end=stop)
    q = dict(start=start, end=end, profile='FC27', grain='day', period=span,
             contractId='admin-paid-order-labelled-supplement-v3-scope-repeat')
    if range_ == 'yesterday':
        q.update(start=start + ' 00:00', end=end + ' 23:00', grain='hour')
    data = {}
    for k, value in {'all': 600, 'PS': 100, 'XBOX': 200, 'PC': 300}.items():
        # The `all` row never carries an assigned amount (fc_dashboard.platform_shipping_subtotal).
        shipping = dict(total_rows=300, unassigned_rows=unassigned, assigned_rows=300 - unassigned if k == 'all' else 100,
                        assigned_gross_profit_cny=None if k == 'all' else value, reason=None)
        if k == 'all' and unassigned:
            value = 918.74  # ¥318.74 more than the three platforms: shipped rows not assigned to one
        data[k] = dict(query=dict(q, platform=k, **DETAIL_FILTERS), snapshot_id=version, source_period=span,
                       contractId='fc27-detail-analytics-v1', coverage={'paid_complete': True},
                       fc_dashboard=dict(contractId='fc-dashboard-category-v1-20261106', coverage={'status': 'available'},
                                         platform_shipping=shipping, totals={'gross_profit_cny': value},
                                         trend=[{'date': start, 'gross_profit_cny': 600}]))
    return data


class Closed(Multigame):
    """The multi-game fixture with packets in the real closed store and an optional built candidate."""
    def __init__(self, browser, directory):
        super().__init__(browser, directory)
        self.cells = None  # the shipped HOME_READY, untouched

    def serve(self, route):
        if CANDIDATE and route.request.url.split('?')[0].endswith('/dashboard/fs-home/'):
            return route.fulfill(content_type='text/html; charset=utf-8', body=CANDIDATE.read_text('utf-8'))
        return super().serve(route)

    def visit(self, query=''):
        if not CANDIDATE:
            return super().visit(query)
        self.page.goto('https://home.test/dashboard/fs-home/' + query)

    def packet(self, profile, range_, part, data, anchor=None, version='v1'):
        anchor = anchor or self.at.date()
        period = PERIOD[range_]
        file = location(self.root.parent, profile, period, part)
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(dict(profile=profile, period=period, part=part, revision=projection_revision(self.revision),
                                        anchor=anchor.isoformat(), sourceVersion=version,
                                        publishedAt=(self.at - timedelta(minutes=8)).isoformat(), data=data, failure=None)))
        return file

    def publish_all(self, anchor=None, skip=(), no_games=(), unassigned=0):
        anchor = anchor or self.at.date()
        for r in PERIOD:
            lo, hi = bounds(r, anchor)
            self.packet('MMOEXP', r, 'main', summary_data('MMOEXP', lo, hi, 74550.0, 19.99, 1000,
                                                          None if r in no_games else GAMES), anchor)
            for i, g in enumerate(HOT):
                if (g, r) not in skip:
                    self.packet(g, r, 'summary', summary_data(g, lo, hi, 1000.0 * (i + 1), 30.0 + i), anchor)
            if ('FC27-detail', r) not in skip:
                self.packet('FC27', r, 'detail', detail_data(r, lo, hi, 'd-' + r, unassigned if r == 'week' else 0), anchor)


class ReadyReview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='chrome', headless=True)
        expect.set_options(timeout=5000)
        if SHOTS:
            SHOTS.mkdir(parents=True, exist_ok=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def fixture(self):
        folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        f = Closed(self.browser, folder.name)
        self.addCleanup(f.page.close)
        f.page.set_viewport_size({'width': 1440, 'height': 1100})
        return f

    def shot(self, f, name):
        if SHOTS:
            f.page.screenshot(path=str(SHOTS / (name + '.png')), full_page=True)

    def cards(self, f):
        return [c.get_attribute('aria-label') for c in f.page.locator('.metrics article strong').all()]

    def test_every_published_cell_shows_numbers_and_none_waits(self):
        f = self.fixture()
        f.publish_all()
        f.visit('?game=ALL&range=yesterday')
        checked = []
        for i, game in enumerate(('ALL',) + HOT):
            f.page.locator('[data-game-seg] [data-range="%s"]' % game).click()
            for r in PERIOD:
                f.page.locator('[data-range="%s"]' % r).click()
                sales = '$74,550.00' if game == 'ALL' else '$%s.00' % format(1000 * i, ',')
                expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', sales)
                cards = self.cards(f)
                self.assertNotIn('—', cards, (game, r, cards))
                self.assertNotIn('接入中', f.page.locator('.metrics').text_content(), (game, r))
                expect(f.page.locator('[data-capsule-text]')).to_contain_text('收口至 12-30')
                if game == 'ALL':
                    expect(f.page.locator('[data-rank-rows] .bar-row')).to_have_count(6)
                    expect(f.page.locator('[data-rank-rows] .bar-row').first).to_contain_text('$30,000.00')
                elif game == 'FC27':
                    expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
                    self.assertNotIn('接入中', f.page.locator('[data-chart-status]').text_content())
                    expect(f.page.locator('[data-chart-period]')).to_contain_text(
                        '按小时统计' if r == 'yesterday' else '按发货日统计')
                else:
                    expect(f.page.locator('[data-rank-rows] .bar-row')).to_have_count(2)
                if r == 'month' and game != 'ALL':
                    # Single-game ring reads the same closed month summary as the cards.
                    expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', cards[2])
                checked.append((game, r, cards))
                self.shot(f, '%02d-%s-%s' % (len(checked), game, r))
        print('\n'.join('%-12s %-9s %s' % (g, r, ' | '.join(c)) for g, r, c in checked))
        self.assertEqual(len(checked), 18)
        self.assertEqual(f.errors, [])
        self.assertFalse(f.forbidden)

    def test_fc27_month_shows_preparing_until_the_complete_month_arrives(self):
        f = self.fixture()
        f.publish_all(skip={('FC27', 'month'), ('FC27-detail', 'month')})
        # An earlier day's package (half the month, 12-01..12-28) exists: never shown for FC27.
        lo, hi = bounds('month', date(2026, 12, 29))
        f.packet('FC27', 'month', 'summary', summary_data('FC27', lo, hi, 777.0, 30.0), anchor=date(2026, 12, 29))
        f.packet('FC27', 'month', 'detail', detail_data('month', lo, hi, 'old'), anchor=date(2026, 12, 29))
        f.visit('?game=FC27&range=month')
        expect(f.page.locator('[data-capsule-text]')).to_have_text('数据准备中')
        self.assertEqual(self.cards(f), ['—', '—', '—', '—'])
        expect(f.page.locator('.metrics article small').first).to_contain_text('数据准备中')
        expect(f.page.locator('[data-chart-status]')).to_contain_text('数据准备中')
        expect(f.page.locator('[data-retry-fc]')).to_be_hidden()
        self.assertEqual(f.page.locator('[data-hint-text]').text_content().count('数据准备中'), 1)
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '—')
        expect(f.page.locator('[data-goal-status]')).to_contain_text('数据准备中')
        self.assertNotIn('$777.00', f.page.content())
        self.assertNotIn('接入中', f.page.locator('.metrics').text_content())
        self.shot(f, '19-FC27-month-preparing')
        # The ring on another FC27 range also says 准备中, not an old month figure.
        f.page.locator('[data-range="week"]').click()
        expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', '$1,000.00')
        expect(f.page.locator('[data-goal-status]')).to_contain_text('数据准备中')
        # Tomorrow morning the complete package is published: it shows without a code change.
        lo, hi = bounds('month', f.at.date())
        f.packet('FC27', 'month', 'summary', summary_data('FC27', lo, hi, 1000.0, 30.0), version='full')
        f.packet('FC27', 'month', 'detail', detail_data('month', lo, hi, 'full'), version='full')
        f.page.locator('[data-range="month"]').click()
        f.page.evaluate('refreshHome()') if not CANDIDATE else f.page.locator('[data-refresh]').click()
        expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', '$1,000.00')
        expect(f.page.locator('[data-capsule-text]')).to_have_text('收口至 12-30')
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$300.00')
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
        self.shot(f, '20-FC27-month-arrived')
        self.assertEqual(f.errors, [])

    def test_valid_and_missing_packets_side_by_side(self):
        f = self.fixture()
        f.publish_all(skip={('D4', 'week')})
        f.visit('?game=D4&range=yesterday')
        expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', '$3,000.00')
        self.shot(f, '21-D4-yesterday-valid')
        f.page.locator('[data-range="week"]').click()
        expect(f.page.locator('.metrics article small').first).to_contain_text('本区间快照尚未生成')
        self.assertEqual(self.cards(f), ['—', '—', '—', '—'])
        self.assertNotIn('接入中', f.page.locator('.metrics').text_content())
        expect(f.page.locator('[data-capsule-text]')).to_have_text('等待收口')
        self.shot(f, '22-D4-week-missing')
        # Other games keep the retention rule: an earlier day's month package shows, marked stale.
        f.page.locator('[data-range="month"]').click()
        expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', '$3,000.00')
        self.assertEqual(f.errors, [])

    def test_all_site_ranking_without_games_is_preparing_and_nothing_else(self):
        for games in (True, False):
            f = self.fixture()
            f.publish_all(no_games=() if games else ('yesterday', 'week'))
            f.visit('?game=ALL&range=yesterday')
            for r in ('yesterday', 'week'):
                f.page.locator('[data-range="%s"]' % r).click()
                expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', '$74,550.00')
                self.assertNotIn('—', self.cards(f), (games, r))
                rows = f.page.locator('[data-rank-rows] .bar-row')
                if games:
                    expect(rows).to_have_count(6)
                    expect(rows.first).to_contain_text('$30,000.00 · 40.2%')
                    expect(f.page.locator('[data-rank-status]')).not_to_contain_text('数据准备中')
                else:
                    expect(f.page.locator('[data-rank-status]')).to_contain_text('数据准备中')
                    expect(rows).to_have_count(0)
                    self.assertNotIn('暂无成交', f.page.locator('.rank').text_content())
                    expect(f.page.locator('[data-capsule-text]')).to_have_text('收口至 12-30')
                # Ring and progress board are untouched (management overview).
                expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$268,822.04')
                expect(f.page.locator('[data-board-rows] li').first).to_be_visible()
                self.shot(f, '%s-ALL-%s-%s' % ('23' if games else '25', r, 'games' if games else 'no-games'))
            # 本月 ranking: the month package carries games and is drawn from it.
            f.page.locator('[data-range="month"]').click()
            expect(f.page.locator('[data-rank-rows] .bar-row')).to_have_count(6)
            expect(f.page.locator('[data-rank-explain]')).to_contain_text('同一次读取的全站销售额')
            if games:
                self.shot(f, '27-ALL-month-ranking')
            self.assertEqual(f.errors, [])

    @unittest.skipIf(CANDIDATE, 'the built page keeps HOME_READY in module scope; covered with injected modules')
    def test_module_switch_marks_one_module_preparing(self):
        f = self.fixture()
        f.publish_all()
        f.visit('?game=ALL&range=week')
        expect(f.page.locator('[data-rank-rows] .bar-row')).to_have_count(6)
        # The lead can switch a single module; the others keep their figures.
        f.page.evaluate("HOME_READY.set('ALL|week|ranking', 'preparing'); HOME_READY.set('ALL|month|board', 'preparing')")
        f.page.locator('[data-range="yesterday"]').click()
        f.page.locator('[data-range="week"]').click()
        expect(f.page.locator('[data-rank-status]')).to_contain_text('数据准备中')
        expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', '$74,550.00')
        f.page.locator('[data-refresh]').click() if CANDIDATE else f.page.evaluate('refreshHome()')
        expect(f.page.locator('[data-board-status]')).to_contain_text('数据准备中')
        expect(f.page.locator('[data-board-rows] li')).to_have_count(0)
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$268,822.04')
        f.page.evaluate("HOME_READY.set('FC27|week|trend', 'preparing'); HOME_READY.set('FC27|month|goal', 'preparing')")
        f.page.locator('[data-game-seg] [data-range="FC27"]').click()
        expect(f.page.locator('[data-chart-status]')).to_contain_text('数据准备中')
        expect(f.page.locator('[data-goal-status]')).to_contain_text('数据准备中')
        expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', '$1,000.00')
        self.shot(f, '28-module-switch-FC27-week')
        self.assertEqual(f.errors, [])

    def test_fc_week_unassigned_rows_leave_the_full_amount_blank_with_a_note(self):
        f = self.fixture()
        f.publish_all(unassigned=2)
        f.visit('?game=FC27&range=week')
        expect(f.page.locator('[data-platform-status]')).to_contain_text('平台毛利有值 3/3')
        expect(f.page.locator('[data-platform-gap]')).to_contain_text('另有 2 行发货未归属')
        values = f.page.locator('[data-platform-rows] .platform-row:not([hidden]) strong')
        self.assertEqual([v.get_attribute('aria-label') for v in values.all()], ['¥100.00', '¥200.00', '¥300.00'])
        self.assertNotIn('318.74', f.page.locator('.platform').text_content())
        self.shot(f, '29-FC27-week-unassigned')
        self.assertEqual(f.errors, [])

    def test_ring_survives_a_range_switch_during_the_shared_month_read(self):
        # Codex #1553: the cards' month request is aborted by the switch; the ring reads again.
        f = self.fixture()
        f.publish_all()
        f.delay[('month-closed', 'summary', 'D4')] = 800
        f.visit('?game=D4&range=month')
        f.page.wait_for_timeout(150)
        f.page.locator('[data-range="week"]').click()
        expect(f.page.locator('.metrics article strong').first).to_have_attribute('aria-label', '$3,000.00')
        expect(f.page.locator('[data-goal-actual]')).to_have_attribute('aria-label', '$960.00', timeout=8000)
        self.assertNotIn('暂时没读到', f.page.locator('[data-goal-status]').text_content())
        self.assertEqual(f.errors, [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
