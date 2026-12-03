"""Shared in-process campaign fixtures for the Hermes test suites."""
from contextlib import contextmanager
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = next(parent for parent in HERE.parents if (parent / 'AGENTS.md').exists())
sys.path.insert(0, str(HERE / 'source'))

# test_core may already have installed the same pilot module for the aggregate suite.
if 'pilot' not in sys.modules:
    pilot_path = ROOT / 'releases/fs-dashboard/hermes-fc-pilot-20261013/pilot.py'
    spec = importlib.util.spec_from_file_location('pilot', pilot_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules['pilot'] = module
    spec.loader.exec_module(module)
from pilot import TaskStore


@contextmanager
def guard(*args):
    yield True


def pool_input(core_count=9):
    core_names = ['core'] + [f'core{index}' for index in range(2, 10)]
    player_names = list('abcdefghijklmnopqr')
    catalog = []
    for index, name in enumerate(core_names + player_names):
        catalog.append({
            'key': f'fc-{name}-ps',
            'title': name,
            'product_ref': {
                'site_id': '266', 'game_id': '1327',
                'goods_id': str(100 + index), 'model_id': str(200 + index),
            },
            'platform': {'code': 'ps', 'attribute_id': '21587'},
            'available': False,
            'binding_state': 'unknown',
        })
    cores = [f'fc-{name}-ps' for name in core_names[:core_count]]
    players = [f'fc-{name}-ps' for name in player_names]
    return {
        'source_revision': '7',
        'sbc_update': {
            'id': 'weekly-source', 'observed_at': '2026-11-15T04:00:00+00:00',
            'expires_at': None, 'context': 'Fresh pools', 'sources': [],
        },
        'catalog': catalog,
        'pages': [
            {'page_id': 'fc27-weekly', 'product_keys': players[:3]},
            {'page_id': 'fc27-trio', 'product_keys': players[3:9]},
            {'page_id': 'fc27-sbc', 'product_keys': cores + players, 'core_product_keys': cores},
        ],
        'rules': {'version': 'fc27_weekly_selection_v1', 'scout_top_keys': players[:3]},
    }


def selection(value):
    rows = []
    for key in value['rules']['scout_top_keys']:
        rows.append({
            'page_id': 'fc27-weekly', 'product_key': key, 'core_product_key': None,
            'reason': 'Popular order', 'evidence_indices': [],
        })
    for key in ('fc-d-ps', 'fc-e-ps', 'fc-f-ps'):
        rows.append({
            'page_id': 'fc27-trio', 'product_key': key, 'core_product_key': None,
            'reason': 'Grounded trio', 'evidence_indices': [0],
        })
    sbc = next(page for page in value['pages'] if page['page_id'] == 'fc27-sbc')
    cores = sbc['core_product_keys']
    players = [key for key in sbc['product_keys'] if key not in cores]
    for index, core in enumerate(cores):
        start = 2 * index
        for key in players[start:start + 2]:
            rows.append({
                'page_id': 'fc27-sbc', 'product_key': key, 'core_product_key': core,
                'reason': 'Companion', 'evidence_indices': [],
            })
    return {
        'model': 'gpt-6.2-sol',
        'source_revision': value['source_revision'],
        'sbc_update_id': value['sbc_update']['id'],
        'recommendations': rows,
    }
