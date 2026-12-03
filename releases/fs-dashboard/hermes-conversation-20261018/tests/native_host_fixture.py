"""Local conversation host with synthetic grants, admission capture and real storage."""
from contextlib import contextmanager
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import threading
import types
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path.insert(0, str(SOURCE))
# Native dispatch loads the persisted report selection when it locks knowledge.
sys.path.append(str(SOURCE.parents[1] / 'knowledge-layering-20261023/source'))


class NativeHost:
    def __init__(self):
        self.admissions = []

        @contextmanager
        def guard(_):
            yield True

        def atomic(path, value, **kwargs):
            if set(value) == {'reference'}:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value), encoding='utf-8')
            else:
                self.admissions.append(json.loads(json.dumps(value)))

        def reject_book(*args, **kwargs):
            raise AssertionError('native must not build FC book')

        def reject_gateway(*args, **kwargs):
            raise AssertionError('FC gateway')

        controller = types.ModuleType('controller')
        controller.NoRedirect = object
        controller.admission_guard = guard
        controller.atomic = atomic
        evidence = types.ModuleType('fs_evidence')
        evidence.build_book = reject_book
        inprocess = types.ModuleType('fs_inprocess')
        inprocess.gateway = reject_gateway
        inprocess.spending_hold = lambda *args, **kwargs: False
        inprocess.active_model_tasks = lambda tasks: []
        inprocess.native_gateway = lambda daily, scope, **kwargs: types.SimpleNamespace(scope=scope)
        pilot = types.ModuleType('pilot')
        pilot.encoded = json.dumps
        pilot.digest = lambda value: hashlib.sha256(json.dumps(value).encode()).hexdigest()
        pilot.SHANGHAI = None
        self.modules = {
            'controller': controller,
            'fs_evidence': evidence,
            'fs_inprocess': inprocess,
            'pilot': pilot,
        }

        core = str(SOURCE.parents[1] / 'hermes-v2-core-20261020/source')
        sys.path[:] = [core, *(entry for entry in sys.path if entry != core)]
        path = SOURCE.parents[2] / 'fc-coins/fc-pricing-v3-20261026/source/conversation_service.py'
        with patch.dict(sys.modules, self.modules):
            spec = importlib.util.spec_from_file_location('native_active_service', path)
            self.active = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.active)

    def fixture(self, root, real_tasks=None):
        self.admissions = []

        class Grants:
            def mint(self, *args, **kwargs):
                return 's' * 43

            def revoke(self, *args):
                pass

        def reject_task(*args):
            raise AssertionError('FC task created')

        tasks = real_tasks or types.SimpleNamespace(create=reject_task)
        root = Path(root)
        hermes = types.SimpleNamespace(
            root=root / 'host', authorizer=lambda owner: owner == 'alice',
            tasks=tasks, daily=None, grants=Grants(), lock=threading.RLock(),
            tokens={}, books={}, gateways={},
        )
        service = self.active.ConversationService(hermes, root / 'store', root / 'run', pricing_only=False)
        service.pool.shutdown(wait=True)
        service.pricing_pool.shutdown(wait=True)
        if service.pricing is not None:
            service.pricing.pool.shutdown(wait=True)
        if real_tasks is None:
            service.hermes.tasks.db = service.store.db
        service.pool = types.SimpleNamespace(submit=lambda *args: None)
        service._monitor = lambda *args: None
        cid = service.store.create('alice')['conversation_id']
        return service, cid
