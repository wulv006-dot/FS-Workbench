"""Offline verification of the worker's actual public readback code."""
import ast
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


class PublicReadbackSchedule(unittest.TestCase):
    def test_refresh_is_after_wait_and_total_budget_reaches_80_seconds(self):
        source = Path(__file__).resolve().parents[1] / 'source/fc27_cloud_worker.py'
        tree = ast.parse(source.read_text(encoding='utf-8'))
        selected = [node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name in ('verify_public_page', '_public_page_match')
                    or isinstance(node, ast.Assign) and any(isinstance(target, ast.Name)
                    and target.id == 'PUBLIC_READBACK_DELAYS' for target in node.targets)]

        for propagation, attempts, expected_waits in ((5, 2, [5]), (80, 6, [5, 10, 15, 20, 30]),
                                                        (81, None, [5, 10, 15, 20, 30])):
            with self.subTest(propagation=propagation), TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'quotes').mkdir()
                (root / 'monitor').mkdir()
                quote = {'result': {'rows': [{'platform': 'PC', 'target_page_usd': '9'}]}}
                (root / 'quotes/fixture.json').write_text(json.dumps(quote), encoding='utf-8')
                waits, refresh_at = [], []

                def refresh(job):
                    clock = sum(waits)
                    refresh_at.append(clock)
                    row = {'status': 'ok', 'package_usd': '9' if clock >= propagation else '8'}
                    state = {'status': 'ok', 'collection_run_id': job['job_id'], 'last_attempt_at': str(clock),
                             'rows': {'PC': row}}
                    (root / 'monitor/storefront.json').write_text(json.dumps(state), encoding='utf-8')
                    return {'status': 'ok'}

                job = {'job_id': 'fixture', 'result': {'platforms': ['PC']}}
                refresh(job)
                scope = dict(ROOT=root, json=json, Decimal=Decimal, time=SimpleNamespace(sleep=waits.append),
                             refresh_storefront=refresh, save_job=Mock())
                exec(compile(ast.Module(body=selected, type_ignores=[]), str(source), 'exec'), scope)
                result = scope['verify_public_page'](job)
                self.assertEqual(waits, expected_waits)
                self.assertEqual(refresh_at, [sum(waits[:index]) for index in range(len(waits) + 1)])
                self.assertEqual(scope['save_job'].call_count, len(waits))
                if attempts is None:
                    self.assertEqual(result, {'status': 'unconfirmed', 'reason': 'public_page_readback_unconfirmed'})
                else:
                    self.assertEqual(result, {'status': 'verified', 'platforms': ['PC'], 'attempts': attempts,
                                              'checked_at': str(propagation)})
