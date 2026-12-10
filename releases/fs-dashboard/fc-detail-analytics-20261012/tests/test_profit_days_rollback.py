from contextlib import nullcontext
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_home_profit_days import BASE, BJ, Publications, selector, signature

sys.path.insert(0, str(BASE/'home-deploy'))
import profit_days_release as package
import profit_days_rollback as guard


class ProtectedRollback(unittest.TestCase):
    def test_original_journal_requires_verified_clear_state_across_restart(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            runtime = root/package.RUNTIME.strip('/')
            runtime.mkdir(parents=True)
            config = runtime/'fc_detail_config.json'
            shutil.copyfile(BASE/'source'/config.name, config)
            base = root/'var/lib/fs-business-ranges'
            pub = Publications(base/'fc-home')
            (base/'fc-home/worker.lock').touch()
            cache = base/'profit-days'
            cache.mkdir(mode=0o700)
            marker = cache/('a'*64+'.json')
            prior = {name:('fixture original '+name).encode() for name in package.BEFORE}
            with patch.dict(package.BEFORE, {name:sha256(data).hexdigest() for name,data in prior.items()}):
                for name, data in prior.items():
                    (runtime/name).write_bytes(data)
                stage = root/'stage'
                package.prepare(stage)
                release = package.release()
                # Only the host's external service manager and publisher admission are isolated.
                release.guards = release.retirement = lambda *args: None
                release.locks = release.live_lock = lambda *args: nullcontext()
                if os.name != 'posix':
                    release.directory_sync = lambda *_: None
                raw = (stage/'approved-manifest.json').read_bytes()
                approval = sha256(raw).hexdigest()
                result = release.apply(json.loads(raw),stage,approval,raw,'nav-20261210T120000Z',root)
                backup = Path(result['backup'])
                def rollback():
                    return release.rollback(backup, approval, root)
                def journal():
                    return json.loads((backup/'journal.json').read_bytes())
                installed = (runtime/package.READER).read_bytes()
                with patch.object(guard,'range_pid',return_value=101), patch.object(guard,'restart_range') as restart:
                    with self.assertRaisesRegex(ValueError, 'source_unverified'):
                        rollback()
                    rev = signature(json.loads(config.read_bytes()))
                    now = datetime.now(BJ)
                    main = selector('yesterday','main',now,rev)
                    pub.publish(main,{},now)
                    pub.publish(selector('month','goal',now,rev),{},now)
                    pub.deny([main],now)
                    marker.write_text(json.dumps(dict(status='conflicting_shipping_observation',
                                                      profileKey='FC27',date='2026-12-01')))
                    with self.assertRaisesRegex(ValueError, 'source_withdrawn'):
                        rollback()
                    pub.publish(main,{},now)
                    with self.assertRaisesRegex(ValueError, 'day_in_review'):
                        rollback()
                    self.assertEqual((runtime/package.READER).read_bytes(), installed)
                    restart.assert_not_called()
                    self.assertEqual(journal()['profitHistoryRollback']['status'], 'blocked')
                    marker.write_text(json.dumps(dict(status='available')))
                    restart.side_effect = [RuntimeError('unverified restart'), 102]
                    with self.assertRaisesRegex(RuntimeError, 'unverified restart'):
                        rollback()
                    self.assertEqual((runtime/package.READER).read_bytes(), installed)
                    self.assertEqual(journal()['profitHistoryRollback']['recovery'], 'protected_runtime_restored')
                    def withdrawal_during_restart(previous):
                        if previous is not None:
                            pub.deny([main],now)
                            return 102
                        return 103
                    restart.side_effect = withdrawal_during_restart
                    with self.assertRaisesRegex(ValueError, 'source_withdrawn'):
                        rollback()
                    self.assertEqual((runtime/package.READER).read_bytes(), installed)
                    self.assertEqual(journal()['profitHistoryRollback']['recoveryPid'], 103)
                    pub.publish(main,{},now)
                    restart.side_effect = [103]
                    self.assertEqual(rollback()['status'], 'rolled-back')
                    proof = journal()['profitHistoryRollback']
                    self.assertEqual((proof['status'],proof['beforePid'],proof['afterPid']), ('allowed',101,103))
                    self.assertEqual(proof['before'], proof['after'])
                    self.assertEqual((runtime/package.READER).read_bytes(), prior[package.READER])
