import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

import pr_fast


MAIL = 'releases/fs-dashboard/hermes-customer-lifecycle-20261019/source/maintenance_email.py'
ATTRIBUTION = 'fc.marketing.attribution'
BASELINE = 'docs/planning/fs-business-baseline-20261021/BUSINESS-BASELINE.md'
RETENTION = 'fc.marketing.retention-email'
RETENTION_DOC = 'knowledge/customer-tracking/RETENTION-EMAIL.md'
LIFECYCLE = 'fs.customer.lifecycle'
PRICING = 'fc.pricing.constraints'
INDEX = 'knowledge/index.json'
BOUNCE = 'bounce_limit = max(3, accepted / 20)\n'


class VolatileKnowledgeTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name)
        self.git('init', '-q')
        self.write(MAIL, BOUNCE)
        self.write(BASELINE, 'Email policy\n')
        self.entries = [dict(id=ATTRIBUTION, revision='v1', layer='current', status='effective',
                             source={'path': BASELINE})]
        self.index()
        self.base = self.commit('base')

    def git(self, *args):
        return subprocess.check_output(
            ['git', '-c', 'user.name=Offline QA', '-c', 'user.email=qa@example.test',
             '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null',
             '-c', 'core.autocrlf=false', *args], cwd=self.repo, text=True, timeout=10).strip()

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())

    def index(self):
        self.write(INDEX, json.dumps({'entries': self.entries}))

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD')

    def check(self, message='change'):
        head = self.commit(message)
        pr_fast.check_volatile_knowledge_sync(self.repo, self.base, head)

    def test_changed_bounce_limit_requires_knowledge(self):
        self.write(MAIL, BOUNCE.replace('/ 20', '/ 25'))
        with self.assertRaisesRegex(RuntimeError, 'bounce_limit.*fc.marketing.attribution'):
            self.check()

    def test_requires_both_source_and_new_revision_of_matching_id(self):
        self.write(MAIL, BOUNCE.replace('/ 20', '/ 25'))
        self.entries.append(dict(self.entries[0], id='other.entry', revision='v2'))
        self.index()
        self.write(BASELINE, 'Updated policy\n')
        with self.assertRaisesRegex(RuntimeError, ATTRIBUTION):
            self.check('only source plus another id')
        self.entries[0]['revision'] = 'v2'
        self.index()
        self.write(BASELINE, 'Email policy\n')
        with self.assertRaisesRegex(RuntimeError, ATTRIBUTION):
            self.check('only matching revision')
        self.write(BASELINE, 'Updated policy\n')
        self.check('both source and matching revision')

    def test_comments_on_and_beside_registered_line(self):
        self.write(MAIL, '# bounce_limit = 0\n' + BOUNCE.rstrip() + '  # edited\nother = 1\n')
        self.check('only change comments on threshold plus unrelated code')
        self.write(MAIL, '# bounce_limit = 0\nother = 1\n')
        with self.assertRaisesRegex(RuntimeError, 'bounce_limit'):
            self.check('remove the threshold')

    def test_waiver_requires_reason_on_same_line_and_prints_it(self):
        self.write(MAIL, BOUNCE.replace('/ 20', '/ 25'))
        with self.assertRaisesRegex(RuntimeError, 'bounce_limit'):
            self.check('change\n\nvolatile-sync: n/a   \nnext paragraph')
        self.write(MAIL, BOUNCE.replace('/ 20', '/ 24'))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.check('experiment volatile-sync: n/a offline threshold experiment')
        self.assertIn('volatile-sync: n/a offline threshold experiment', output.getvalue())

    def test_new_email_entry_takes_over_including_its_first_pr(self):
        self.write(MAIL, BOUNCE.replace('/ 20', '/ 25'))
        self.entries.append(dict(self.entries[0], id=RETENTION, source={'path': RETENTION_DOC}))
        self.entries[0]['revision'] = 'v2'
        self.index()
        self.write(BASELINE, 'Legacy entry now links to retention email\n')
        with self.assertRaisesRegex(RuntimeError, RETENTION):
            self.check('old source cannot satisfy new target')
        self.write(RETENTION_DOC, 'New retention email policy\n')
        self.check('introduce new source and revision')
        self.base = self.git('rev-parse', 'HEAD')
        self.write(MAIL, BOUNCE)
        self.entries.pop()
        self.entries[0]['revision'] = 'v3'
        self.index()
        self.write(BASELINE, 'Another legacy update\n')
        with self.assertRaisesRegex(RuntimeError, RETENTION):
            self.check('removing new entry cannot reactivate old target')

    def test_superseded_revision_cannot_be_reused_as_a_bump(self):
        self.entries[0]['supersedes'] = [ATTRIBUTION + '@previous']
        self.index()
        self.base = self.commit('known revision history')
        self.write(MAIL, BOUNCE.replace('/ 20', '/ 25'))
        self.write(BASELINE, 'Changed policy\n')
        self.entries[0]['revision'] = 'previous'
        self.index()
        with self.assertRaisesRegex(RuntimeError, ATTRIBUTION):
            self.check('reuse prior published revision')

    def test_frequency_30d_checks_the_history_read_before_counting(self):
        self.entries.append(dict(self.entries[0], id=RETENTION, source={'path': RETENTION_DOC}))
        self.index()
        self.write(RETENTION_DOC, 'Frequency policy\n')
        windows = [
            'params = (*AUTO_MODES, (now - timedelta(days=30)).timestamp())',
            'params = ((now - timedelta(days=30)).timestamp(), skip_tag, skip_tag)',
            "floor = (now - timedelta(days=30)).astimezone(SHANGHAI).strftime('%Y-%m-%d')",
        ]
        source = '\n'.join(windows) + '\n'
        self.write(MAIL, source)
        self.base = self.commit('actual automatic and campaign history query lines')
        for window in windows:
            with self.subTest(window=window):
                self.write(MAIL, source.replace(window, window.replace('days=30', 'days=28')))
                with self.assertRaisesRegex(RuntimeError, 'frequency_30d.*' + RETENTION):
                    self.check('omit the accepted email from day 29')

    def test_unmerged_base_changes_and_waiver_do_not_count_as_pr_evidence(self):
        self.write(BASELINE, 'Updated on main\n')
        self.entries[0]['revision'] = 'v2'
        self.index()
        tip = self.commit('volatile-sync: n/a experiment on main')
        self.git('checkout', '-q', '--detach', self.base)
        self.base = tip
        self.write(MAIL, BOUNCE.replace('/ 20', '/ 25'))
        with self.assertRaisesRegex(RuntimeError, ATTRIBUTION):
            self.check('only threshold on PR')

    def test_all_registered_parameter_families_report_their_entry(self):
        self.write(MAIL, BOUNCE + (
            'complaint_limit = max(1, accepted / 1000)\n'
            'PAUSED_MAIL_DOMAINS = frozenset()\n'
            "PAUSED_DOMAINS_PATH = Path('/var/lib/fs-hermes-fc/maintenance-paused-domains.json')\n"
            'DEFAULT_PAUSED_DOMAINS = frozenset()\n'
            'if any(cutoff - 72 * 3600 < at for at in times): pass\n'
            'if sum(cutoff - 30 * 86400 < at for at in times) >= 4: pass\n'
            "db.execute('INSERT OR IGNORE INTO maintenance_email_policy VALUES(1,0,0,20,NULL,NULL,NULL,NULL)')\n"))
        self.write(MAIL.replace('maintenance_email', 'maintenance_mid'),
                   "TERMS = {'lost': ('mid-lost', 94, 12, 7), 'long_lost': ('mid-long-lost', 93, 15, 14)}\n")
        self.write(MAIL.replace('maintenance_email', 'maintenance_service'), "coupon = body['coupon_id']\n")
        pricing = 'releases/fc-coins/fc-pricing-v3-20261026/source/fc_pricing_v3/'
        self.write(pricing + 'curve_strategy_v6.py',
                   "hours = value.get('schedule_hours', [2, 6, 9, 13, 17, 21])\n"
                   "DEFAULT_PROMOTION_MAX_ABSORB = Decimal('.045')\n"
                   "if not target.is_finite() or not Decimal('.28') <= target <= Decimal('.35'): pass\n")
        self.write(pricing + 'weekly_ladder.py', "bound = not Decimal('.28') <= before + delta <= Decimal('.35')\n")
        with self.assertRaises(RuntimeError) as failure:
            self.check('exercise first registry')
        for identity, parameters in (
                (ATTRIBUTION, ['complaint_limit', 'PAUSED_MAIL_DOMAINS', 'PAUSED_DOMAINS_PATH', 'DEFAULT_PAUSED_DOMAINS']),
                (LIFECYCLE, ['frequency_72h', 'frequency_30d', 'daily_limit', 'mid_coupon_id', 'mid_coupon_days']),
                (PRICING, ['margin_band.schedule_hours', 'margin_band.max_absorb', 'margin_band.target', 'weekly_ladder.target'])):
            for parameter in parameters:
                with self.subTest(parameter=parameter):
                    self.assertIn(f'改了 {parameter}，请同步 {identity}', str(failure.exception))
