from contextlib import redirect_stdout
from datetime import datetime, timezone
from email.message import Message
import importlib.util
import io
import json
from pathlib import Path
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError, URLError

import collect_fx_browser as collector


ROOT = Path(__file__).resolve().parent
GOLDEN = (ROOT / "tests/fixtures/boc_whpj.html").read_bytes()
# Captured by running the original CDP innerText expression in Chromium on the snapshot.
BROWSER_CELLS = ["美元", "666.03", "666.03", "668.83", "668.83", "670.62", "2026/12/08", "10:24:44"]
BROWSER_FIELDS = ("6.7062", "2026/12/08")


def response(body=GOLDEN, status=200, content_type="text/html"):
    headers = Message()
    headers["Content-Type"] = content_type
    stream = io.BytesIO(body)
    stream.headers = headers
    stream.status = status
    return stream


def fake_playwright():
    class CollectorTimeoutError(Exception):
        pass

    page = Mock()
    page.goto.return_value = SimpleNamespace(status=200)
    page.evaluate.return_value = BROWSER_CELLS
    connect = Mock(return_value=SimpleNamespace(contexts=[Mock(new_page=Mock(return_value=page))]))
    api = ModuleType("playwright.sync_api")
    api.TimeoutError = CollectorTimeoutError
    context = MagicMock()
    api.sync_playwright = Mock(return_value=context)
    context.__enter__.return_value.chromium.connect_over_cdp = connect
    modules = {"playwright": ModuleType("playwright"), "playwright.sync_api": api}
    return modules, page, connect


def run_collector():
    output = io.StringIO()
    with redirect_stdout(output):
        exit_code = collector.main()
    return exit_code, json.loads(output.getvalue())


class BocHtmlTests(unittest.TestCase):
    def test_real_fixture_matches_chromium_field_bytes(self):
        fields = collector.parse_html(GOLDEN, None)
        self.assertEqual(tuple(field.encode("utf-8") for field in fields), (b"6.7062", b"2026/12/08"))

    def test_gbk_meta_charset_and_http_equiv(self):
        html = GOLDEN.decode("utf-8")
        for meta in ("<meta charset=GBK>", '<meta content="text/html; charset=gbk" http-equiv="Content-Type">'):
            with self.subTest(meta=meta):
                gbk = html.replace('<meta http-equiv="Content-Type" content="text/html; charset=utf-8" />', meta)
                self.assertEqual(collector.parse_html(gbk.encode("gbk"), None), BROWSER_FIELDS)

    def test_http_charset_takes_precedence(self):
        body = GOLDEN.replace(b"charset=utf-8", b"charset=invalid")
        self.assertEqual(collector.parse_html(body, "utf-8"), BROWSER_FIELDS)

    def test_first_exact_match_and_decimal_format(self):
        row_start = GOLDEN.index(b"<tr data-currency=")
        row_end = GOLDEN.index(b"</tr>", row_start) + len(b"</tr>")
        row = GOLDEN[row_start:row_end]
        usd_cell = "<td>美元</td>".encode("utf-8")
        nonmatch = row.replace(usd_cell, "<td>美元报价</td>".encode("utf-8"))
        first_match = row.replace(usd_cell, "<td>&nbsp; 美元  </td>".encode("utf-8"))
        first_match = first_match.replace(b"670.62", b"670.6000").replace(b"2026/12/08", b"2026.12.07")
        body = GOLDEN[:row_start] + nonmatch + first_match + GOLDEN[row_start:]
        self.assertEqual(collector.parse_html(body, None), ("6.7060", "2026-12-07"))

    def test_plain_publication_cell_keeps_its_full_text(self):
        body = GOLDEN.replace(b'<td class="pjrq">', b"<td>")
        self.assertEqual(collector.parse_html(body, None), ("6.7062", "2026/12/08 10:24:44"))


class BocCollectorTests(unittest.TestCase):
    def assert_valid(self, result):
        code, payload = result
        self.assertEqual(code, 0)
        checked_at = datetime.fromisoformat(payload.pop("checked_at"))
        self.assertEqual(checked_at.tzinfo, timezone.utc)
        self.assertEqual(payload, dict(status="valid", cny_per_usd=BROWSER_FIELDS[0],
                                       published_at=BROWSER_FIELDS[1], url=collector.URL))

    def test_http_success_without_importing_playwright(self):
        reply = response(GOLDEN.replace(b"charset=utf-8", b"charset=invalid"),
                         content_type="text/html; charset=utf-8")
        with patch.object(collector, "build_opener") as build, patch.dict(sys.modules, {"playwright": None}):
            build.return_value.open.return_value = reply
            self.assert_valid(run_collector())
        build.return_value.open.assert_called_once_with(collector.URL, timeout=10)

    def test_transient_network_errors_can_retry_twice(self):
        with patch.object(collector, "build_opener") as build, \
                patch.object(collector, "uniform", return_value=0.2) as jitter, \
                patch.object(collector, "sleep") as sleep, \
                patch.dict(sys.modules, {"playwright": None}):
            build.return_value.open.side_effect = [URLError(ConnectionResetError()), TimeoutError(), response()]
            self.assert_valid(run_collector())
        self.assertEqual(build.return_value.open.call_count, 3)
        self.assertEqual(jitter.call_count, 2)
        self.assertEqual([call.args for call in sleep.call_args_list], [(0.2,), (0.2,)])

    def test_http_failures_fall_back_to_cdp(self):
        cases = {
            "non-200": [response(status=503)],
            "http-error": [HTTPError(collector.URL, 403, "Forbidden", {}, io.BytesIO())],
            "redirect": [HTTPError(collector.URL, 302, "Found", {}, io.BytesIO())],
            "network-timeout": [URLError(TimeoutError())] * 3,
            "tls": [URLError(ssl.SSLCertVerificationError())],
            "javascript-challenge": [response(b'<meta charset=utf-8><script>location.reload()</script>')],
            "missing-usd": [response(GOLDEN.replace("美元".encode(), "港币".encode()))],
            "invalid-charset": [response(GOLDEN.replace(b"charset=utf-8", b"charset=invalid"))],
            "invalid-number": [response(GOLDEN.replace(b"670.62", b"--"))],
            "non-finite-number": [response(GOLDEN.replace(b"670.62", b"NaN"))],
            "non-positive-number": [response(GOLDEN.replace(b"670.62", b"0"))],
            "empty-publication-date": [response(GOLDEN.replace(b"2026/12/08 10:24:44", b""))],
        }
        for name, attempts in cases.items():
            with self.subTest(name=name), patch.object(collector, "build_opener") as build, \
                    patch.object(collector, "sleep"), patch.dict(collector.os.environ, {"FC27_CDP_ENDPOINT": "http://127.0.0.1:9225"}):
                modules, page, connect = fake_playwright()
                build.return_value.open.side_effect = attempts
                with patch.dict(sys.modules, modules):
                    self.assert_valid(run_collector())
                self.assertEqual(build.return_value.open.call_count, len(attempts))
                connect.assert_called_once_with("http://127.0.0.1:9225", timeout=8000, no_defaults=True)
                page.evaluate.assert_called_once()
                page.close.assert_called_once()

    def test_exhausted_http_budget_still_returns_cdp_timeout_reason(self):
        modules, _, connect = fake_playwright()
        timeout = modules["playwright.sync_api"].TimeoutError
        connect.side_effect = timeout("BrowserType.connect_over_cdp: URL and diagnostics are private")
        with patch.object(collector, "build_opener") as build, \
                patch.object(collector, "monotonic", side_effect=[0, 10]), \
                patch.object(collector, "sleep") as sleep, patch.dict(sys.modules, modules):
            build.return_value.open.side_effect = URLError(TimeoutError())
            code, payload = run_collector()
            build.return_value.open.assert_called_once_with(collector.URL, timeout=10)
            sleep.assert_not_called()
        self.assertEqual(code, 1)
        self.assertEqual(payload, dict(status="missing", reason="browser_connection_timeout",
                                       diagnostic={"api_method": "BrowserType.connect_over_cdp"}))

        source = ROOT.parent / "releases/fc-coins/fc-pricing-v3-20261026/source/snapshot_layer.py"
        spec = importlib.util.spec_from_file_location("fx_snapshot_consumer", source)
        snapshot = importlib.util.module_from_spec(spec)
        # The application imports its released quote engine, which is outside this test's FX path.
        with patch.dict(sys.modules, {"fc27_quote_engine": SimpleNamespace(source_coverage=Mock())}):
            spec.loader.exec_module(snapshot)
        with TemporaryDirectory() as temp, patch.object(snapshot, "ROOT", Path(temp)):
            evidence = Path(temp) / "evidence"
            evidence.mkdir()

            def run_wrapper(*args, **kwargs):
                (evidence / "fx-new.failed.json").write_text(json.dumps(payload), encoding="utf-8")
                return subprocess.CompletedProcess(args, code)

            with patch.object(snapshot.subprocess, "run", side_effect=run_wrapper):
                self.assertEqual(snapshot.collect_fx(), ({"status": "missing", "reason": "fx_collector_failed"},
                                                         "BOC:browser_connection_timeout"))

    def test_wrapper_keeps_the_busy_exit_and_json(self):
        # pr-fast forbids child processes in this unit group. The shell owns exit 75.
        shell = (ROOT / "collect_fx.sh").read_text(encoding="utf-8")
        self.assertIn('flock -n 9 || { printf \'%s\\n\' \'{"status":"busy"}\'; exit 75; }', shell)


if __name__ == "__main__":
    unittest.main()
