from collections import Counter
from datetime import datetime
import unittest
from unittest.mock import patch

import fs_ip_alert as alert


def row(ts, ip='192.0.2.1', path='/.env', ua='curl/1'):
    return f'{ip} - - [{ts}] "GET {path} HTTP/1.1" 200 2 "-" "{ua}" "-"'


class IpAlertScanTests(unittest.TestCase):
    def test_fast_time_parser_matches_nginx_strptime(self):
        for value in ('08/Dec/2026:09:14:00 +0800', '08/dec/2026:01:14:00 +0000',
                      '07/Dec/2026:19:44:00 -0530', '29/Feb/2024:23:11:34 +0545',
                      '31/Apr/2026:01:14:00 +0000', '08/Bad/2026:01:14:00 +0000',
                      '08/Dec/2026:01:14:00 +0070'):
            with self.subTest(value=value):
                try:
                    expected = datetime.strptime(value[:26], '%d/%b/%Y:%H:%M:%S %z').timestamp()
                except ValueError:
                    expected = None
                self.assertEqual(alert.parse_log_time(value), expected)

    def test_ordered_log_breaks_at_cutoff_preserving_ties_and_rule_counts(self):
        cutoff = '08/Dec/2026:01:14:00 +0000'
        rows = [row(cutoff, '192.0.2.99'), row('08/Dec/2026:09:13:24 +0800'),
                'malformed line', row(cutoff), row('08/Dec/2026:09:14:01 +0800', '192.0.2.2'),
                row('07/Dec/2026:19:44:02 -0530', path='/.git', ua='curl/2')]
        # The first row represents an older segment outside the live scan.
        now = datetime.strptime(cutoff, '%d/%b/%Y:%H:%M:%S %z').timestamp() + 30
        with patch.object(alert, 'tail_lines', return_value=rows), patch.object(alert.time, 'time', return_value=now), \
                patch.object(alert, 'parse_log_time', wraps=alert.parse_log_time) as parse_time:
            live = alert.scan(30, 10)
            self.assertEqual(parse_time.call_count, 4)
            replay = alert.scan(30, 10, 'merged.log')
        key = ('R1', '192.0.2.1')
        self.assertEqual(live[key]['paths'], Counter({'/.env': 1, '/.git': 1}))
        self.assertEqual(live[key]['paths'].most_common(), [('/.env', 1), ('/.git', 1)])
        same_rules = {k: v for k, v in replay.items() if k[1] != '192.0.2.99'}
        self.assertEqual(list(live.items()), list(same_rules.items()))
