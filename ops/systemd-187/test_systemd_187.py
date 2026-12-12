"""Static contracts for the 187 systemd 219 release sources."""

import configparser
from decimal import Decimal
from pathlib import Path
import re
import unittest


INVENTORY = Path(__file__).resolve().parent
ROOT = INVENTORY.parents[1]

# Restart defaults inherited from the base units observed on 187 (seconds).
P0_DROP_INS = {
    "nginx.service.d/90-p0-shield.conf": "0.1",
    "auth-portal.service.d/90-p0-shield.conf": "3",
    "fc27-cloud-api.service.d/90-p0-shield.conf": "3",
    "fc27-cloud-worker.service.d/90-p0-shield.conf": "5",
    "dc-proxy-fs.service.d/90-p0-shield.conf": "3",
    "dc-proxy.service.d/90-p0-shield.conf": "3",
}
P0_SERVICES = (
    "releases/fc-coins/fc-pricing-v3-20261026/source/systemd/fc-pricing-v3.service",
    "order_global_session_20261021/fs-order-session.service",
)
CORE_GUARD = "fs-business-range.service.d/90-core-guard.conf"
PERIPHERAL_DROP_INS = {
    "mmoexp-community.service.d/90-peripheral-limits.conf": ("768M", "30%"),
    "iggm-web.service.d/90-peripheral-limits.conf": ("256M", "30%"),
    "nba-reprice.service.d/90-peripheral-limits.conf": ("256M", "30%"),
    "mlb-online.service.d/90-peripheral-limits.conf": ("256M", "30%"),
}
PERIPHERAL_SERVICES = {
    "opt/mmoexp-fc-community/deploy/mmoexp-fc-community.service": ("256M", "25%"),
    "opt/mmoexp-lucky-loot/mmoexp-lucky-loot.service": ("320M", "30%"),
    "opt/mmoexp-guardbot/mmoexp-guardbot.service": ("512M", "15%"),
    "opt/wowforever-bot/deploy/wowforever-bot.service": ("192M", "20%"),
    "opt/wowforever-bot/deploy/wowforever-goldsync.service": ("128M", "20%"),
    "mmoexp_google_data/deployment/mmoexp-marketing-daily.service": ("512M", "50%"),
}


class Systemd187Contracts(unittest.TestCase):
    def config(self, path):
        # systemd allows repeated list directives such as Environment.
        parser = configparser.ConfigParser(interpolation=None, delimiters=("=",), strict=False)
        parser.optionxform = str
        with path.open(encoding="utf-8") as unit:
            parser.read_file(unit)
        for section in parser.values():
            self.assertFalse(
                {"MemoryMax", "StartLimitIntervalSec"} & section.keys(),
                f"{path} uses a directive unsupported by systemd 219",
            )
        return parser

    def service(self, path):
        parser = self.config(path)
        if path.is_relative_to(INVENTORY) and path.suffix == '.conf':
            self.assertEqual(parser.sections(), ["Service"])
        return parser["Service"]

    def assert_p0_shield(self, service, inherited_restart=None):
        self.assertEqual(service.get("OOMScoreAdjust"), "-900")
        self.assertFalse(service.get("CPUQuota"))
        self.assertLessEqual(int(service.get("Nice", "0")), 0)
        delay = service.get("RestartSec", inherited_restart)
        self.assertIsNotNone(delay)
        duration = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(ms|s)?", delay)
        self.assertIsNotNone(duration, f"Unrecognized RestartSec: {delay}")
        seconds = Decimal(duration[1]) / (1000 if duration[2] == "ms" else 1)
        if seconds < 5:
            self.assertEqual(service.get("StartLimitInterval"), "0")

    def test_readonly_monitor_timer_replaces_five_minute_interval(self):
        lines = (INVENTORY / 'fc-ops-readonly-monitor.timer.d/interval.conf').read_text().splitlines()
        self.assertEqual([line for line in lines if line.startswith('On')],
                         ['OnUnitActiveSec=', 'OnBootSec=2min', 'OnUnitActiveSec=150min'])

    def test_drop_in_inventory_matches_187_scope(self):
        expected = {*P0_DROP_INS, CORE_GUARD, *PERIPHERAL_DROP_INS,
                    'fs-release-retention.service', 'fs-release-retention.timer',
                    'zram-2g.service', 'journald-300m.conf', 'fc-ops-readonly-monitor.timer.d/interval.conf'}
        actual = {
            path.relative_to(INVENTORY).as_posix()
            for path in INVENTORY.rglob("*")
            if path.is_file() and path.suffix in {".conf", ".service", ".timer"}
        }
        self.assertEqual(actual, expected)

    def test_zram_uses_kernel_310_sysfs_and_gates_swap_on_p0_readback(self):
        unit = self.config(INVENTORY / 'zram-2g.service')
        self.assertEqual(unit['Install']['WantedBy'], 'multi-user.target')
        service = unit['Service']
        self.assertEqual(service['Type'], 'oneshot')
        self.assertEqual(service['RemainAfterExit'], 'yes')
        self.assertEqual(service['ExecStart'], '/bin/bash /usr/local/sbin/fs-zram-setup.sh start')
        self.assertEqual(service['ExecStop'], '/bin/bash /usr/local/sbin/fs-zram-setup.sh stop')
        script = (INVENTORY / 'zram-setup.sh').read_text(encoding='utf-8')
        self.assertNotIn('zramctl', script)
        for text in ('/sys/block/zram0', '$sysfs/disksize', '$sysfs/reset', 'size=2147483648',
                     'modprobe zram', 'mkswap "$device"', 'swapon -p 100', 'swapoff "$device"',
                     '/memory.swappiness', "printf '0\\n'", 'memory.swappiness=0', 'vm.swappiness=10'):
            self.assertIn(text, script)
        for unit in (*[path.split('.d/')[0] for path in P0_DROP_INS],
                     *[Path(path).name for path in P0_SERVICES], 'fc27-cloud-browser'):
            self.assertIn(unit, script)
        self.assertLess(script.index('protect_pid "$unit"'), script.index('swapon -p 100'))

    def test_journald_cap_and_retention(self):
        journal = self.config(INVENTORY / 'journald-300m.conf')
        self.assertEqual(journal.sections(), ['Journal'])
        self.assertEqual(dict(journal['Journal']), {'SystemMaxUse': '300M', 'MaxRetentionSec': '14day'})

    def test_p0_drop_ins(self):
        required = {
            "nginx.service.d/90-p0-shield.conf": {
                "Restart": "always",
                "RestartSec": "2",
                "LimitNOFILE": "65535",
            },
            "auth-portal.service.d/90-p0-shield.conf": {
                "CPUQuota": "",
                "MemoryAccounting": "true",
                "MemoryLimit": "256M",
            },
        }
        for name, inherited_restart in P0_DROP_INS.items():
            with self.subTest(path=name):
                service = self.service(INVENTORY / name)
                self.assert_p0_shield(service, inherited_restart)
                unit_settings = required.get(name, {})
                self.assertLessEqual(
                    service.keys(),
                    {"OOMScoreAdjust", "StartLimitInterval"} | unit_settings.keys(),
                )
                for key, value in unit_settings.items():
                    self.assertEqual(service.get(key), value, key)

    def test_tracked_p0_services(self):
        for name in P0_SERVICES:
            with self.subTest(path=name):
                service = self.service(ROOT / name)
                self.assert_p0_shield(service)
                if Path(name).name == "fs-order-session.service":
                    self.assertEqual(service.get("RestartSec"), "15")

    def test_dashboard_core_guard(self):
        service = self.service(INVENTORY / CORE_GUARD)
        self.assertEqual(service.keys(), {"MemoryAccounting", "MemoryLimit", "OOMScoreAdjust"})
        self.assertEqual(service.get("MemoryAccounting"), "true")
        self.assertEqual(service.get("OOMScoreAdjust"), "100")
        size = re.fullmatch(r"(\d+)\s*([KMGT]?)", service.get("MemoryLimit", ""))
        self.assertIsNotNone(size)
        limit_bytes = int(size[1]) * 1024 ** (" KMGT".index(size[2] or " "))
        self.assertGreaterEqual(limit_bytes, 3 * 1024 ** 3)

    def test_peripheral_limits(self):
        candidates = {INVENTORY / name: limits for name, limits in PERIPHERAL_DROP_INS.items()}
        candidates.update({ROOT / name: limits for name, limits in PERIPHERAL_SERVICES.items()})
        for path, (memory_limit, cpu_quota) in candidates.items():
            with self.subTest(path=path.relative_to(ROOT)):
                service = self.service(path)
                expected = {
                    "MemoryAccounting": "true",
                    "MemoryLimit": memory_limit,
                    "CPUAccounting": "true",
                    "CPUQuota": cpu_quota,
                    "OOMScoreAdjust": "500",
                    "Nice": "10",
                }
                for key, value in expected.items():
                    self.assertEqual(service.get(key), value, key)
                if path.is_relative_to(INVENTORY):
                    self.assertEqual(service.keys(), expected.keys())
                if path.name == "mmoexp-marketing-daily.service":
                    self.assertEqual(service.get("TimeoutStartSec"), "30min")


if __name__ == "__main__":
    unittest.main()
