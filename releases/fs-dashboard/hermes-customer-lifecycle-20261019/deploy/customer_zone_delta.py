"""Build the customer-zone delta for the existing navigation CAS publisher."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import types

from maintenance_release import RELEASE, STATIC, bind_static_permissions


HERE = Path(__file__).resolve().parent
BASE = 'releases/fs-dashboard/channel-effects-20261021/deploy/release_navigation_base.py'
BASE_SHA = '1d070ee806caf850ffbbd4f4a884acd2d98a39b6f464f562c1fbb3548707f2de'
SCOPE = 'customer-zone-20261205'
UNIT = 'fs-business-range.service'
RUNTIME = {UNIT: {'ActiveState': 'active'}}
TARGETS = {
    **{f'source/{name}': '/opt/fs-hermes-fc/' + name for name in (
        'tracking_controller.py', 'vip_maintenance.py', 'maintenance_service.py', 'maintenance_sources.py',
        'maintenance_stages.py', 'maintenance_contact_effects.py', 'maintenance_outreach.py')},
    **{f'frontend/{name}': STATIC + '/' + name for name in ('index.html', 'page.js', 'page.css', 'phase.js')},
}
NEW_FILES = {'source/maintenance_contact_effects.py'}
EMAIL_SCOPE = 'customer-zone-email-20261205'
EMAIL_FILES = {'source/maintenance_email.py'} | {
    f'source/coupon-email-templates/{tier}-{stage}-email-{state}.{ext}'
    for tier in ('high', 'ultra') for stage in ('silent', 'churn', 'long_churn')
    for state in ('none', 'granted') for ext in ('txt', 'html')
}
EMAIL_TARGETS = {**{name: '/opt/fs-hermes-fc/' + name.removeprefix('source/') for name in EMAIL_FILES},
                 **{name: TARGETS[name] for name in ('source/tracking_controller.py', 'source/maintenance_service.py',
                                                     'frontend/index.html', 'frontend/phase.js', 'frontend/page.css')}}
FINALIZE_SCOPE = 'customer-zone-finalize-20261205'
PREVIEW_SCOPE = 'customer-zone-email-preview-20261205'
LAYOUT_SCOPE = 'customer-zone-table-layout-20261205'
RENDER_SCOPE = 'customer-zone-email-rendering-20261205'
EMAIL_WIDTH_SCOPE = 'customer-zone-email-width-20261205'
EMAIL_SIGNUP_SCOPE = 'customer-zone-email-signup-20261205'
EMAIL_ART_TARGETS = {name: target for name, target in EMAIL_TARGETS.items() if name.endswith('.html')
                     and name.startswith('source/coupon-email-templates/')}
EMAIL_RENDER_TARGETS = {name: target for name, target in EMAIL_TARGETS.items()
                        if name in EMAIL_ART_TARGETS or name.endswith('-granted.txt')
                        or name == 'source/maintenance_email.py'}
SYNC_SCOPE = 'customer-zone-sync-20261205'
SYNC_FILES = {'source/maintenance_mamba_sync.py'}
SYNC_TARGETS = {'source/maintenance_mamba_sync.py': '/opt/fs-hermes-fc/maintenance_mamba_sync.py',
                'source/maintenance_sources.py': TARGETS['source/maintenance_sources.py'],
                'source/maintenance_email.py': EMAIL_TARGETS['source/maintenance_email.py'],
                **{name: EMAIL_TARGETS[name] for name in ('source/tracking_controller.py', 'source/maintenance_service.py',
                                                        'frontend/index.html', 'frontend/phase.js')}}
RETENTION_SCOPE = 'customer-zone-retention-20261206'
MAIL_POLICY_DB = '/var/lib/fs-hermes-fc/fs/customer-tracking/tracking.db'
MAIL_ROLLBACK_REASON = 'rollback_external_suppression'
RETENTION_NEW = 'source/maintenance_alerts.py'
RETENTION_TARGETS = {**{name: SYNC_TARGETS[name] for name in (
    'source/maintenance_email.py', 'source/maintenance_mamba_sync.py', 'source/tracking_controller.py',
    'frontend/index.html', 'frontend/phase.js')},
    RETENTION_NEW: '/opt/fs-hermes-fc/maintenance_alerts.py',
    'frontend/page.css': TARGETS['frontend/page.css']}
RETENTION_EFFECTS_SCOPE = 'customer-zone-retention-effects-20261206'
COUPON_COPY = 'source/coupon-email-templates/coupon-copy.json'
RETENTION_EFFECTS_TARGETS = {
    **{name: (TARGETS | EMAIL_TARGETS)[name] for name in (
        'source/tracking_controller.py', 'source/maintenance_service.py',
        'source/maintenance_contact_effects.py', 'source/maintenance_email.py',
        'source/maintenance_outreach.py',
        'frontend/index.html', 'frontend/page.css', 'frontend/phase.js')},
    COUPON_COPY: '/opt/fs-hermes-fc/' + COUPON_COPY.removeprefix('source/'),
}
CAMPAIGN_SCOPE = 'customer-zone-retention-campaigns-20261207'
CAMPAIGN_NEW = {'source/maintenance_audience.py', 'source/maintenance_campaigns.py'}
CAMPAIGN_TARGETS = {
    **{name: (TARGETS | SYNC_TARGETS | RETENTION_TARGETS)[name] for name in (
        'source/maintenance_alerts.py', 'source/maintenance_email.py', 'source/maintenance_mamba_sync.py',
        'source/maintenance_service.py', 'source/maintenance_sources.py', 'source/tracking_controller.py',
        'source/maintenance_contact_effects.py', 'source/maintenance_outreach.py',
        'frontend/index.html', 'frontend/page.css', 'frontend/phase.js')},
    **{name: '/opt/fs-hermes-fc/' + name.removeprefix('source/') for name in CAMPAIGN_NEW},
}
CAMPAIGN_PREVIEW_HOTFIX_SCOPE = 'customer-zone-campaign-preview-hotfix-20261207'
CAMPAIGN_ASYNC_SCOPE = 'customer-zone-campaign-async-20261207'
CAMPAIGN_ASYNC_TARGETS = {
    name: CAMPAIGN_TARGETS[name] for name in (
        'source/tracking_controller.py', 'source/maintenance_campaigns.py', 'source/maintenance_service.py',
        'frontend/index.html', 'frontend/phase.js')
}
CAMPAIGN_EFFECTS_SCOPE = 'customer-zone-campaign-effects-20261211'
CAMPAIGN_EFFECTS_SOURCE = 'source/maintenance_campaign_effects.py'
CAMPAIGN_EFFECTS_TARGETS = {
    **{name: CAMPAIGN_TARGETS[name] for name in (
        'source/tracking_controller.py', 'source/maintenance_campaigns.py', 'source/maintenance_sources.py',
        'source/maintenance_audience.py', 'frontend/index.html', 'frontend/phase.js', 'frontend/page.css')},
    CAMPAIGN_EFFECTS_SOURCE: '/opt/fs-hermes-fc/maintenance_campaign_effects.py',
}
REMINDER_SCOPE = 'customer-zone-retention-reminders-20261207'
REMINDER_SOURCE = 'source/maintenance_reminders.py'
REMINDER_TARGETS = {
    **{name: RETENTION_EFFECTS_TARGETS[name] for name in (
        'source/maintenance_contact_effects.py', 'source/maintenance_email.py', 'source/maintenance_service.py',
        'source/tracking_controller.py', 'frontend/index.html', 'frontend/phase.js', 'frontend/page.css', COUPON_COPY)},
    'source/maintenance_sources.py': TARGETS['source/maintenance_sources.py'],
    'source/maintenance_campaigns.py': CAMPAIGN_TARGETS['source/maintenance_campaigns.py'],
    REMINDER_SOURCE: '/opt/fs-hermes-fc/maintenance_reminders.py',
}
MID_SCOPE = 'customer-zone-retention-mid-20261207'
MID_NEW = {'source/maintenance_mid.py', 'source/maintenance_mid_effects.py'}
MID_TARGETS = {
    **{name: REMINDER_TARGETS[name] for name in (
        'source/tracking_controller.py', 'source/maintenance_contact_effects.py', 'source/maintenance_email.py',
        'source/maintenance_reminders.py', 'source/maintenance_service.py', 'source/maintenance_sources.py',
        'frontend/index.html', 'frontend/phase.js', COUPON_COPY)},
    **{name: '/opt/fs-hermes-fc/' + name.removeprefix('source/') for name in MID_NEW | {
        'source/maintenance_ledger.py', 'source/maintenance_stages.py'}},
}
EMAIL_COPY_SCOPE = 'customer-zone-email-copy-20261207'
EMAIL_COPY_TARGETS = {
    **{name: target for name, target in EMAIL_TARGETS.items()
       if name.startswith('source/coupon-email-templates/') and '-email-granted.' in name},
    COUPON_COPY: RETENTION_EFFECTS_TARGETS[COUPON_COPY],
}
WEEKLY_SCOPE = 'customer-zone-email-weekly-20261211'
WEEKLY_SOURCE = 'source/maintenance_weekly_content.py'
WEEKLY_TARGETS = {
    **{name: target for name, target in EMAIL_COPY_TARGETS.items() if not name.endswith('.txt')},
    'source/maintenance_email.py': EMAIL_TARGETS['source/maintenance_email.py'],
    REMINDER_SOURCE: REMINDER_TARGETS[REMINDER_SOURCE],
    WEEKLY_SOURCE: '/opt/fs-hermes-fc/maintenance_weekly_content.py',
}
RANGE_CANDIDATE = 'runtime/range_api.py'
RANGE_SOURCE = 'releases/fs-dashboard/daily-archive-20261021/source/range_api.py'
RANGE_TARGET = '/opt/fs-exact-range-20261001/range_api.py'
SHARED_THEME_SCOPE = 'fs-shared-theme-20261211'
CUSTOMER_THEME_SCOPE = 'customer-zone-multihue-20261211'
UI_STATIC = '/var/lib/fs-navigation-formal-static/workspace-native-20261006-561eda9b98e2/ui/'
TOKEN_SOURCE = 'ui-system/tokens/fs-tokens.css'
PREVIOUS_TOKEN_SOURCE = 'releases/fs-dashboard/ui-system-20261015/native/assets/ui/fs-tokens.css'
CAMPAIGN_ASSETS = 'releases/fs-dashboard/campaign-analytics-20261023/app/analytics/'
MANAGEMENT_ASSETS = 'releases/fs-dashboard/management-november-20261103/source/'
# candidate -> (repository source, installed asset). The local bundles also serve
# users without dashboard asset access, so expand their token import at build time.
THEME_FILES = {
    'ui/fs-tokens.css': (TOKEN_SOURCE, UI_STATIC + 'fs-tokens.css'),
    'analytics/fs-tokens.css': (TOKEN_SOURCE, '/opt/fs-campaign-dashboard/analytics/fs-tokens.css'),
    'seo/fs-tokens.css': (TOKEN_SOURCE, '/var/lib/fs-navigation-formal-static/seo-ui-1e574026955c20b0/fs-tokens.css'),
    'fc-review/fs-tokens.css': (TOKEN_SOURCE, '/var/lib/fs-navigation-formal-static/fc-project-review-20261119-5dd53aaff318/fs-tokens.css'),
    'analytics/dashboard.css': (CAMPAIGN_ASSETS + 'dashboard.css', '/opt/fs-campaign-dashboard/analytics/dashboard.css'),
    'ui/chrome.css': ('ui-system/adapters/chrome.css',
                      '/var/www/hub/chrome.css'),
    'ui/hermes-nav.css': ('ui-system/adapters/hermes-nav.css',
                          '/var/www/hub/hermes-nav.css'),
    'ui/navigation-experience.css': ('ui-system/modules/navigation-experience/navigation-experience.css',
                                     '/var/www/hub/navigation-experience.css'),
    'ui/hubnav.css': ('ui-system/adapters/hubnav.css', UI_STATIC + 'hubnav.css'),
    'home/hubnav.css': ('ui-system/adapters/hubnav.css', '/var/www/dashboard/fs-home/hubnav.css'),
    'ui/tasks.css': ('ui-system/modules/tasks/styles.css', '/var/www/dashboard/tasks/styles.css'),
    'ui/login.html': ('ui-system/modules/login/index.html', '/opt/auth-portal/login.html'),
    'ui/account.css': ('ui-system/modules/account/base.css', '/opt/auth-portal/registration-runtime/20261007-ca6258ad/web/base.css'),
    'management/management.css': (MANAGEMENT_ASSETS + 'management.css',
        '/var/lib/fs-navigation-formal-static/management-20261103-35b15739c381/management.css'),
    'management/management-live.css': (MANAGEMENT_ASSETS + 'management-live.css',
        '/var/lib/fs-navigation-formal-static/management-home-profit-9f3ebcdd6009/management-live.css'),
}
SCHEDULE_SCOPE = 'customer-background-schedule-20261211'
SCHEDULE_TARGETS = {f'source/{name}.py': f'/opt/fs-hermes-fc/{name}.py' for name in (
    'controller', 'tracking_controller', 'maintenance_service', 'maintenance_ledger',
    'maintenance_reconcile', 'maintenance_mamba_sync', 'vip_maintenance')}

OVERALL_SCOPE = 'customer-zone-overall-20261212'
OVERALL_TARGETS = {**{name: TARGETS[name] for name in ('frontend/index.html', 'frontend/phase.js')},
                   **{f'source/{name}.py': f'/opt/fs-hermes-fc/{name}.py' for name in (
                       'maintenance_service', 'tracking_controller', 'maintenance_ledger',
                       'maintenance_mid', 'maintenance_email', 'maintenance_contact_effects', 'maintenance_campaigns')}}
IDENTITY_SCOPE = 'customer-zone-email-identity-20261212'
IDENTITY_TARGETS = {f'source/{name}.py': f'/opt/fs-hermes-fc/{name}.py' for name in (
    'maintenance_service', 'maintenance_sources', 'maintenance_ledger', 'maintenance_mid', 'vip_maintenance',
    'maintenance_mail_recovery', 'tracking_controller', 'maintenance_email', 'maintenance_reminders')}
SCOPES = {IDENTITY_SCOPE: (IDENTITY_TARGETS, set()),
          'customer-zone-alias-followup-20261212': ({
              'source/maintenance_service.py': TARGETS['source/maintenance_service.py']}, set()),
          'customer-zone-stock-slots-20261212': ({
              'source/maintenance_service.py': TARGETS['source/maintenance_service.py']}, set()),
          OVERALL_SCOPE: (OVERALL_TARGETS, set()),
          SCHEDULE_SCOPE: (SCHEDULE_TARGETS, set()),
          SHARED_THEME_SCOPE: ({name: target for name, (_, target) in THEME_FILES.items()}, set()),
          CUSTOMER_THEME_SCOPE: ({name: TARGETS[name] for name in ('frontend/index.html', 'frontend/page.css', 'frontend/phase.js')}, set()),
          SCOPE: (TARGETS, NEW_FILES), EMAIL_SCOPE: (EMAIL_TARGETS, EMAIL_FILES),
          RETENTION_SCOPE: (RETENTION_TARGETS, {RETENTION_NEW}),
          RETENTION_EFFECTS_SCOPE: (RETENTION_EFFECTS_TARGETS, {COUPON_COPY}),
          CAMPAIGN_SCOPE: (CAMPAIGN_TARGETS, CAMPAIGN_NEW),
          CAMPAIGN_ASYNC_SCOPE: (CAMPAIGN_ASYNC_TARGETS, set()),
          CAMPAIGN_EFFECTS_SCOPE: (CAMPAIGN_EFFECTS_TARGETS, {CAMPAIGN_EFFECTS_SOURCE}),
          'customer-zone-campaign-ga4-update-20261211': ({name: CAMPAIGN_EFFECTS_TARGETS[name] for name in (
              CAMPAIGN_EFFECTS_SOURCE, 'frontend/index.html', 'frontend/phase.js')}, set()),
          'customer-zone-ui-upgrade-20261211': ({name: TARGETS[name] for name in (
              'frontend/index.html', 'frontend/page.css', 'frontend/phase.js')}, set()),
          'customer-zone-mail-history-20261212': ({
              **{name: MID_TARGETS[name] for name in ('source/maintenance_contact_effects.py',
                  'source/maintenance_email.py', 'source/maintenance_service.py', REMINDER_SOURCE,
                  'frontend/index.html', 'frontend/phase.js')},
              'source/maintenance_dispatch.py': '/opt/fs-hermes-fc/maintenance_dispatch.py',
              'source/maintenance_mail_recovery.py': '/opt/fs-hermes-fc/maintenance_mail_recovery.py',
          }, {'source/maintenance_mail_recovery.py'}),
          'customer-zone-realized-effects-20261212': ({name: MID_TARGETS[name] for name in (
              'source/maintenance_contact_effects.py', 'source/maintenance_mid.py',
              'source/maintenance_mid_effects.py', 'source/maintenance_ledger.py',
              'frontend/index.html', 'frontend/phase.js')}, set()),
          'customer-zone-mid-email-funnel-20261211': ({name: TARGETS[name] for name in (
              'source/maintenance_contact_effects.py', 'source/tracking_controller.py',
              'frontend/index.html', 'frontend/phase.js')}, set()),
          'customer-zone-mail-recovery-20261209': ({name: REMINDER_TARGETS[name] for name in (
              REMINDER_SOURCE, 'frontend/index.html', 'frontend/phase.js')}, set()),
          REMINDER_SCOPE: (REMINDER_TARGETS, {REMINDER_SOURCE}),
          MID_SCOPE: (MID_TARGETS, MID_NEW),
          EMAIL_COPY_SCOPE: (EMAIL_COPY_TARGETS, set()),
          WEEKLY_SCOPE: (WEEKLY_TARGETS, {WEEKLY_SOURCE}),
          'customer-zone-email-wording-20261211': ({
              **{name: target for name, target in EMAIL_TARGETS.items()
                 if name.startswith('source/coupon-email-templates/')},
              COUPON_COPY: RETENTION_EFFECTS_TARGETS[COUPON_COPY]}, set()),
          'customer-zone-mail-domains-20261209': ({
              'source/maintenance_email.py': EMAIL_TARGETS['source/maintenance_email.py'],
              'source/maintenance_outreach.py': TARGETS['source/maintenance_outreach.py']}, set()),
          CAMPAIGN_PREVIEW_HOTFIX_SCOPE: ({
              'source/maintenance_sources.py': TARGETS['source/maintenance_sources.py'],
              RANGE_CANDIDATE: RANGE_TARGET}, set()),
          SYNC_SCOPE: (SYNC_TARGETS, SYNC_FILES),
          FINALIZE_SCOPE: ({**EMAIL_ART_TARGETS, **{name: SYNC_TARGETS[name] for name in SYNC_FILES}}, set()),
          RENDER_SCOPE: (EMAIL_RENDER_TARGETS, set()),
          EMAIL_WIDTH_SCOPE: (EMAIL_ART_TARGETS, set()),
          EMAIL_SIGNUP_SCOPE: ({'source/maintenance_email.py': EMAIL_TARGETS['source/maintenance_email.py']}, set()),
          PREVIEW_SCOPE: ({name: TARGETS[name] for name in ('frontend/index.html', 'frontend/phase.js')}, set()),
          LAYOUT_SCOPE: ({**{name: TARGETS[name] for name in ('frontend/index.html', 'frontend/page.css', 'frontend/phase.js')},
                          'frontend/reconcile.html': STATIC + '/reconcile.html'}, set())}
PROTECTED = ('/var/www/dashboard/index.html', '/etc/nginx/fs-navigation-formal-analytics-20261006.locations.conf',
             RANGE_TARGET)
NAV_REV = re.compile(rb'(/__hub/(?:hubnav|nav)\.js\?v=)([A-Za-z0-9_-]+)')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def preserve_nav_versions(active, previous, candidate):
    normalize = lambda data: NAV_REV.sub(rb'\g<1>VERSION', data)
    if normalize(active) != normalize(previous):
        raise ValueError('customer_zone_active_index_drift')
    versions = dict(NAV_REV.findall(active))
    next_bytes, count = NAV_REV.subn(lambda match: match[1] + versions[match[1]], candidate)
    if len(versions) != 2 or count != len(versions):
        raise ValueError('customer_zone_nav_version_contract')
    return next_bytes


def prepare(repo, source_commit, previous_commit, capture, stage, scope=SCOPE):
    if stage.exists() or not all(re.fullmatch(r'[0-9a-f]{40}', git) for git in (source_commit, previous_commit)):
        raise ValueError('customer_zone_release_input')

    def blob(commit, path):
        return subprocess.check_output(['git', '-C', str(repo), 'cat-file', 'blob', f'{commit}:{path}'], timeout=20)

    previous = json.loads((capture / 'sha256.json').read_bytes())
    targets, new_files = SCOPES[scope]
    protected = [path for path in PROTECTED if path not in targets.values()]
    if set(previous) != set(targets.values()) | set(protected):
        raise ValueError('customer_zone_release_targets')
    base = blob(source_commit, BASE)
    if sha(base) != BASE_SHA:
        raise ValueError('navigation_publisher_drift')
    files = []
    payloads = {}
    for name, target in targets.items():
        path = RANGE_SOURCE if name == RANGE_CANDIDATE else f'{RELEASE}/{name}'
        if scope == SHARED_THEME_SCOPE:
            path = THEME_FILES[name][0]
        elif scope == SCHEDULE_SCOPE and name == 'source/controller.py':
            path = 'releases/fs-dashboard/knowledge-layering-20261023/source/controller.py'
        data = blob(source_commit, path)
        baseline_path = path
        if scope == SHARED_THEME_SCOPE:
            if path == TOKEN_SOURCE:
                baseline_path = PREVIOUS_TOKEN_SOURCE
            elif name in ('ui/chrome.css', 'ui/hermes-nav.css'):
                archive = 'releases/fs-dashboard/hermes-navigation-range-20261019/candidate/'
                baseline_path = archive + ('hermes-chrome.css' if name == 'ui/chrome.css' else 'hermes-nav.css')
        if scope == SHARED_THEME_SCOPE and name == 'ui/login.html':
            token_import = b'@import url("../../tokens/fs-tokens.css");'
            if data.count(token_import) != 1:
                raise ValueError('shared_theme_import_drift: ' + name)
            data = data.replace(token_import, blob(source_commit, TOKEN_SOURCE))
        if scope == SHARED_THEME_SCOPE and name in ('ui/tasks.css', 'ui/account.css'):
            token_import, separator, rules = data.partition(b'\n')
            if token_import != b'@import url("/dashboard/workspace-assets/workspace-native-20261006-561eda9b98e2/ui/fs-tokens.css?v=2-20261211");' or not separator:
                raise ValueError('shared_theme_import_drift: ' + name)
            data = blob(source_commit, TOKEN_SOURCE) + rules
        before = previous[target]
        if name in new_files:
            if before is not None:
                raise ValueError('customer_zone_new_target_exists: ' + target)
        elif name == 'frontend/index.html':
            active = (capture / 'index.html').read_bytes()
            if sha(active) != before:
                raise ValueError('customer_zone_active_index_capture')
            data = preserve_nav_versions(active, blob(previous_commit, path), data)
        else:
            installed = blob(previous_commit, baseline_path)
            if scope == SHARED_THEME_SCOPE:
                if name in ('seo/fs-tokens.css', 'fc-review/fs-tokens.css'):
                    installed = installed.replace(b'\n', b'\r\n')
                elif name == 'ui/chrome.css':
                    # The installed shell stripped its wrapper's leading and trailing blank line.
                    installed = installed.removeprefix(b'\n').removesuffix(b'\n')
            if before != sha(installed):
                raise ValueError('customer_zone_active_source_drift: ' + target)
        files.append(dict(candidate=name, target=target, beforeSha256=before, sha256=sha(data),
                          owner='0:0', mode='0o644'))
        payloads['candidate/' + name] = data
    manifest = dict(schemaVersion=1, scope=scope, sourceCommit=source_commit, releaseReady=False,
                    businessWrites=False, timersChanged=False, runtimeRequired=RUNTIME, files=files,
                    unchangedRequired=[dict(path=path, sha256=previous[path]) for path in protected])
    payloads.update({'release_navigation_base.py': base,
                     'customer_zone_delta.py': blob(source_commit, f'{RELEASE}/deploy/customer_zone_delta.py'),
                     'maintenance_release.py': blob(source_commit, f'{RELEASE}/deploy/maintenance_release.py'),
                     'approved-manifest.json': (json.dumps(manifest, indent=2) + '\n').encode()})
    stage.mkdir()
    for name, data in payloads.items():
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return manifest


def disable_coupon_mail_for_rollback(database):
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    with closing(sqlite3.connect(database.as_uri() + '?mode=rw', uri=True, timeout=10)) as db, db:
        db.execute("""UPDATE maintenance_email_policy SET enabled=0,enabled_at=NULL,revision=revision+1,
                      changed_at=?,actor='publisher-rollback',reason=?
                      WHERE id=1 AND (enabled!=0 OR enabled_at IS NOT NULL OR reason IS NOT ?)""",
                   (now, MAIL_ROLLBACK_REASON, MAIL_ROLLBACK_REASON))
        state = db.execute('SELECT enabled,reason FROM maintenance_email_policy WHERE id=1').fetchone()
        if state != (0, MAIL_ROLLBACK_REASON):
            raise ValueError('customer_zone_rollback_email_policy')


def publisher(stage=HERE):
    raw = (stage / 'release_navigation_base.py').read_bytes()
    if sha(raw) != BASE_SHA:
        raise ValueError('navigation_publisher_drift')
    base = types.ModuleType('customer_zone_navigation_publisher')
    base.__file__ = str(stage / 'release_navigation_base.py')
    exec(compile(raw, base.__file__, 'exec'), base.__dict__)
    scope = json.loads((stage / 'approved-manifest.json').read_bytes())['scope']
    targets, new_files = SCOPES[scope]
    protected = set(PROTECTED).difference(targets.values())
    base.DEEP_SCOPE, base.DEEP_TARGETS = scope, targets
    validation_scope = scope + '-validate'
    base.expected_files = lambda manifest: set(targets) if manifest.get('scope') in (scope, validation_scope) else set()
    base.target_for = targets.__getitem__
    original_validate = base.validate

    def validate(manifest, candidate_stage):
        if (manifest.get('scope') != scope or manifest.get('timersChanged') is not False
                or manifest.get('businessWrites') is not False or manifest.get('runtimeRequired') != RUNTIME
                or {row['path'] for row in manifest['unchangedRequired']} != protected
                or not re.fullmatch(r'[a-f0-9]{40}', manifest.get('sourceCommit', ''))):
            raise ValueError('customer_zone_exact_release_scope')
        files = original_validate(dict(manifest, scope=validation_scope), candidate_stage)
        if any((row['beforeSha256'] is None) != (row['candidate'] in new_files)
               or row['owner'] != '0:0' or row['mode'] != '0o644' for row in files):
            raise ValueError('customer_zone_exact_release_files')
        return files

    def restart(manifest, admission_fence=None):
        if manifest.get('scope') != scope:
            raise ValueError('customer_zone_exact_release_scope')
        if scope not in (PREVIEW_SCOPE, EMAIL_WIDTH_SCOPE, LAYOUT_SCOPE, SHARED_THEME_SCOPE, CUSTOMER_THEME_SCOPE):
            subprocess.run(['systemctl', 'restart', UNIT], check=True, timeout=30)
        subprocess.run(['systemctl', 'is-active', '--quiet', UNIT], check=True, timeout=20)

    base.validate, base.restart_for = validate, restart
    if scope == RETENTION_SCOPE:
        original_rollback = base.rollback_journal

        def rollback_journal(backup, journal, root):
            if any(row.get('intent') for row in journal['files']):
                base.rollback_credentials(backup, journal, journal['approvedManifestSha256'])
                database = base.rooted(root, MAIL_POLICY_DB)
                base.no_target_link(database)
                disable_coupon_mail_for_rollback(database)
                journal['couponMailPolicy'] = dict(enabled=False, reason=MAIL_ROLLBACK_REASON)
            return original_rollback(backup, journal, root)

        base.rollback_journal = rollback_journal
    bind_static_permissions(base)
    return base


if __name__ == '__main__':
    import sys

    if sys.argv[1:2] == ['prepare']:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('prepare')
        for name in ('repo', 'capture', 'stage'):
            parser.add_argument('--' + name, required=True, type=Path)
        parser.add_argument('--commit', required=True)
        parser.add_argument('--previous', required=True)
        parser.add_argument('--scope', choices=SCOPES, default=SCOPE)
        args = parser.parse_args()
        print(json.dumps(prepare(args.repo, args.commit, args.previous, args.capture, args.stage, args.scope)))
    else:
        publisher().main()
