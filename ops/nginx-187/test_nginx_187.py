from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parent
PORTS = {
    'auth_portal_8895': 8895,
    'fs_business_range_8931': 8931,
    'fs_today_api_8930': 8930,
    'fc27_cloud_api': 8879,
    'bot_console_8936': 8936,
    'taskboard_8932': 8932,
    'mlb_online_8897': 8897,
}


def config(path):
    return re.sub(r'(?m)#.*$', '', path.read_text(encoding='utf8'))


class Nginx187Contract(unittest.TestCase):
    def test_only_reviewed_upstreams_with_15s_idle_and_bounded_pools(self):
        raw = config(ROOT / 'upstreams-keepalive.conf')
        blocks = re.findall(r'upstream\s+(\w+)\s*\{([^{}]+)\}', raw)
        self.assertCountEqual([name for name, _ in blocks], PORTS.keys())
        self.assertFalse(re.sub(r'upstream\s+\w+\s*\{[^{}]+\}', '', raw).strip())
        for name, body in blocks:
            with self.subTest(upstream=name):
                self.assertEqual(re.findall(r'\bserver\s+([^;]+);', body), [f'127.0.0.1:{PORTS[name]}'])
                pool = re.findall(r'\bkeepalive\s+(\d+)\s*;', body)
                self.assertEqual(len(pool), 1)
                self.assertTrue(0 < int(pool[0]) <= 16)
                timeout = re.findall(r'\bkeepalive_timeout\s+(\d+)s\s*;', body)
                self.assertEqual(timeout, ['15'])
                self.assertLess(int(timeout[0]), 45)

    def test_delivery_and_proxy_directives(self):
        expected = {
            'delivery-tuning.conf': ['tcp_nopush on', 'tcp_nodelay on', 'ssl_buffer_size 4k',
                                     'open_file_cache max=4096 inactive=60s'],
            'worker-limits.conf': ['worker_rlimit_nofile 65535'],
            'worker-connections.conf': ['worker_connections 4096'],
            'proxy-keepalive.conf': ['proxy_http_version 1.1', 'proxy_set_header Connection ""'],
        }
        for name, directives in expected.items():
            with self.subTest(config=name):
                self.assertEqual(config(ROOT / name).strip().splitlines(), [d+';' for d in directives])

    def test_private_responses_have_no_proxy_cache_or_immutable_policy(self):
        # Cache policy remains with the authenticated static publisher. In
        # particular, the shared delivery settings cover HTML and JSON as well.
        for path in ROOT.rglob('*.conf'):
            with self.subTest(config=path.name):
                raw = config(path)
                self.assertNotRegex(raw, r'\bproxy_cache(?:_\w+)?\s+')
                self.assertNotRegex(raw, r'(?i)\bimmutable\b')

    def test_batch_verify_is_blocked_at_the_exact_location(self):
        raw = config(ROOT / 'deny-auth-batch.locations.conf').strip()
        self.assertRegex(raw, r'\Alocation\s+=\s+/__auth/verify-batch\s*\{\s*return\s+404;\s*\}\Z')

    def test_centos_7_sysctls(self):
        # These are the five Linux 3.10 tunables reviewed for this change.
        raw = config(ROOT / '99-fs-187-sockets.conf')
        rows = [tuple(field.strip() for field in line.split('=', 1))
                for line in raw.splitlines() if line.strip()]
        self.assertCountEqual(rows, {
            ('net.core.somaxconn', '4096'),
            ('net.ipv4.tcp_max_syn_backlog', '4096'),
            ('net.ipv4.tcp_tw_reuse', '1'),
            ('net.ipv4.tcp_fin_timeout', '15'),
            ('net.ipv4.ip_local_port_range', '10240 65535'),
        })


if __name__ == '__main__':
    unittest.main()
