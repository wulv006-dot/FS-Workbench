"""Temporary customer data and a native run bound to the original operator."""
import importlib.util
from pathlib import Path
import sys
from unittest.mock import patch

from native_host_fixture import NativeHost, SOURCE

HERE = Path(__file__).resolve().parent
DASHBOARD = HERE.parents[1]
USERS = DASHBOARD / 'user-analytics-20261022'
sys.path[:0] = [
    str(HERE), str(SOURCE), str(USERS / 'source'),
    str(DASHBOARD / 'tiered-data-access-20261101/source'),
    str(DASHBOARD / 'hermes-v2-core-20261020/source'),
    str(DASHBOARD / 'knowledge-layering-20261023/source'),
    str(DASHBOARD / 'customer-segments-20261124/source'),
]
spec = importlib.util.spec_from_file_location('native_user_real_a2_fixture', USERS / 'tests/test_a2_query_context.py')
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)


class NativeUserFixture:
    make = fixtures.A2Context.make
    load = fixtures.A2Context.load

    def setUp(self):
        fixtures.A2Context.setUp(self)
        self.addCleanup(fixtures.A2Context.tearDown, self)
        host = NativeHost()
        modules = patch.dict(sys.modules, host.modules)
        modules.start()
        self.addCleanup(modules.stop)
        self.conversation, _ = host.fixture(Path(self.temp.name) / 'chat')
        self.conversation.hermes.authorizer = lambda owner: owner == 'operator' and self.host_allowed
        self.conversation_id = self.conversation.store.create('operator')['conversation_id']
        self.binding = self.bind('operator', self.conversation_id, 'native_actor_request')
        self.original.authorizer = lambda owner, query, private: self.source_allowed and owner == 'operator'

        pilot_path = DASHBOARD / 'hermes-fc-pilot-20261013/pilot.py'
        spec = importlib.util.spec_from_file_location('pilot', pilot_path)
        pilot = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pilot)
        sys.modules['pilot'] = pilot

    def bind(self, owner, cid, request):
        from conversation_native import canonical
        store = self.conversation.store
        text = 'Synthetic customer question'
        turn = store.reserve_turn(owner, cid, text, request, native=True)
        binding = dict(
            owner=owner, conversation_id=cid, turn_id=turn['turn_id'], request_id=request,
            session_id=turn['session_id'], lease='a' * 32, run_id='run_' + 'b' * 32,
        )
        store.bind_task(owner, cid, turn['turn_id'], turn['turn_id'], binding['lease'])
        store.bind_run(owner, cid, turn['turn_id'], binding['run_id'])
        body = {'input': text, 'session_id': turn['session_id']}
        with store.db() as db:
            db.execute(
                'INSERT INTO native_conversation_runs(turn_id,binding,body,idempotency_key,fingerprint,schemas,stopped) '
                'VALUES(?,?,?,?,?,NULL,0)',
                (turn['turn_id'], canonical(binding), canonical(body), request, 'c' * 64),
            )
        return binding

    def call(self, name, args, binding=None):
        bound = self.binding if binding is None else binding
        return self.conversation.native.host_tool(
            bound, 'fs.native.user_data', {'binding': bound, 'name': name, 'arguments': args},
        )
