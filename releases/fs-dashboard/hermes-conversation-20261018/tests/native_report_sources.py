"""Source lookup order used by the offline native report integration tests."""
import os
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[4]
REFERENCE = Path(os.environ.get('FS_NATIVE_TEST_REFERENCE_ROOT', str(CHECKOUT)))

KNOWLEDGE = 'releases/fs-dashboard/knowledge-layering-20261023/source'
FC_WORKFLOW = 'releases/fs-dashboard/fc-coins-workflow-20261022/source'
REVIEW_CHANNEL = 'releases/fc-coins/fc-review-channel-20261026/source'
DATA_WORKSPACE = 'releases/fs-dashboard/hermes-data-workspace-20261018/source'
REPORT_REPAIR = 'releases/fs-dashboard/hermes-report-repair-20261019/source'

RELEASES = (
    KNOWLEDGE,
    'releases/fc-coins/fc-pricing-v3-20261026/source',
    REVIEW_CHANNEL,
    FC_WORKFLOW,
    'releases/fs-dashboard/hermes-v2-core-20261020/source',
    'releases/fs-dashboard/hermes-conversation-20261018/source',
    DATA_WORKSPACE,
    'releases/fs-dashboard/hermes-fc-pilot-20261013',
    'releases/fs-dashboard/nightly-reschedule-20261025/source',
    'releases/fs-dashboard/hermes-admin-recovery-20261020/source',
    'releases/fs-dashboard/fc-daily-20261013/source',
    'releases/fs-dashboard/traffic-hermes-20261017/source',
    'releases/fs-dashboard/management-all-sites-20261025/source',
    'mmoexp_google_data/details',
    'releases/fs-dashboard/cache-archive-retention-20261025/source',
    'releases/fs-dashboard/fc-coins-evidence-20261021/source',
    'releases/fs-dashboard/hermes-report-import-20261015/source',
    'releases/fs-dashboard/hermes-generic-data-20261018/source',
    'releases/fs-dashboard/user-analytics-20261022/source',
    REPORT_REPAIR,
    'releases/fs-dashboard/hermes-market-sources-20261015/source',
    'releases/fs-dashboard/hermes-fs-research-integration-20261015/source',
    'releases/fs-dashboard/management-november-20261103/source',
    'releases/fs-dashboard/dashboard-refresh-20261025/source',
)

CHECKOUT_PATHS = tuple(str(CHECKOUT / release) for release in RELEASES)
SEARCH_PATH = (*CHECKOUT_PATHS, *(str(REFERENCE / release) for release in RELEASES), str(REFERENCE))
