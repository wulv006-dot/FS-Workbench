"""Read the same Bank of China USD/CNY field as the existing workbench."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.message import Message
from html.parser import HTMLParser
from http.client import HTTPException, IncompleteRead
import json
import os
from random import uniform
import re
import socket
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, build_opener

URL = "https://www.bankofchina.com/sourcedb/whpj/"
HTTP_TIMEOUT = 10
HTML_SPACE = re.compile(r"[\t\n\f\r ]+")
JS_TRIM = "\t\n\v\f\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
BOC_DATE_REWRITE = re.compile(
    r'getElementsByClassName\("pjrq"\);.*?pjrq2\.substr\(0,10\);'
    r'.*?pjrq2\.replace\(/\[\.\]/g,"-"\);.*?pjrq1\[i\]\.innerHTML = pjrq2',
    re.DOTALL,
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class MetaCharset(HTMLParser):
    charset = None

    def handle_starttag(self, tag, attrs):
        if tag != "meta" or self.charset:
            return
        attrs = dict(attrs)
        self.charset = attrs.get("charset")
        if not self.charset and (attrs.get("http-equiv") or "").lower() == "content-type":
            content_type = Message()
            content_type["Content-Type"] = attrs.get("content") or ""
            self.charset = content_type.get_content_charset()


def decode_html(body, charset):
    if not charset:
        meta = MetaCharset()
        # HTML charset declarations are ASCII, even on the GBK variant.
        meta.feed(body[:1024].decode("ascii", errors="replace"))
        charset = meta.charset
    if not charset:
        raise ValueError("fx_charset_missing")
    return body.decode(charset)


@dataclass
class Cell:
    text: str = ""
    classes: str = ""
    markup: bool = False

    def inner_text(self):
        return HTML_SPACE.sub(" ", self.text).strip(JS_TRIM)


class FxTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.row = None
        self.cell = None
        self.usd = None
        self.in_script = False
        self.rewrites_date = False

    def finish_row(self):
        if self.usd is None and self.row and self.row[0].inner_text() == "美元":
            self.usd = self.row
        self.row = self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.in_script = True
        if tag == "tr":
            self.finish_row()
            self.row = []
        elif tag == "td" and self.row is not None:
            self.cell = Cell(classes=dict(attrs).get("class") or "")
            self.row.append(self.cell)
        elif tag == "th":
            self.cell = None
        elif self.cell is not None:
            self.cell.markup = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False
        if tag in ("tr", "table"):
            self.finish_row()
        elif tag == "td":
            self.cell = None

    def handle_data(self, data):
        if self.in_script:
            self.rewrites_date |= bool(BOC_DATE_REWRITE.search(data))
        elif self.cell is not None:
            self.cell.text += data


def parse_html(body, charset):
    table = FxTable()
    table.feed(decode_html(body, charset))
    table.close()
    if not table.usd or len(table.usd) < 7:
        raise ValueError("fx_row_missing")
    if any(table.usd[index].markup for index in (0, 5, 6)):
        raise ValueError("fx_cell_markup")
    cells = [cell.inner_text() for cell in table.usd]
    date = table.usd[6]
    if table.rewrites_date and "pjrq" in date.classes.split():
        # BOC rewrites innerHTML before the CDP path reads the date's innerText.
        cells[6] = date.text[:10].replace(".", "-").strip(JS_TRIM)
    return validate_cells(cells)


def validate_cells(cells):
    try:
        rate = Decimal(cells[5]) / Decimal(100)
    except (InvalidOperation, TypeError):
        raise ValueError("fx_value_invalid") from None
    if not rate.is_finite() or rate <= 0 or not cells[6]:
        raise ValueError("fx_value_invalid")
    return str(rate), cells[6]


def collect_http():
    opener = build_opener(NoRedirect())
    # Share one HTTP window across attempts so a slow source leaves time for CDP.
    deadline = monotonic() + HTTP_TIMEOUT
    timeout = HTTP_TIMEOUT
    for attempt in range(3):
        try:
            with opener.open(URL, timeout=timeout) as response:
                if response.status != 200:
                    raise ValueError("fx_page_unavailable")
                return parse_html(response.read(), response.headers.get_content_charset())
        except HTTPError as exc:
            exc.close()
            raise ValueError("fx_page_unavailable") from None
        except (OSError, HTTPException) as exc:
            cause = exc.reason if isinstance(exc, URLError) else exc
            transient = isinstance(cause, (TimeoutError, ConnectionError, IncompleteRead)) or (
                isinstance(cause, socket.gaierror) and cause.errno == socket.EAI_AGAIN
            )
            if not transient or attempt == 2:
                raise
            delay = uniform(0.1, 0.3)
            if monotonic() + delay >= deadline:
                raise
            sleep(delay)
            timeout = deadline - monotonic()
            if timeout <= 0:
                raise


def timeout_diagnostic(exc):
    # Inspect only the API name; never emit exception text, URLs or page content.
    methods = ("BrowserType.connect_over_cdp", "BrowserContext.new_page",
               "Page.goto", "Page.evaluate", "Locator.click", "Page.close")
    method = next((name for name in methods if str(exc).startswith(name + ":")), None)
    codes = {"BrowserType.connect_over_cdp": "browser_connection_timeout",
             "BrowserContext.new_page": "page_create_timeout", "Page.goto": "page_navigation_timeout",
             "Page.evaluate": "page_read_timeout", "Locator.click": "platform_click_timeout",
             "Page.close": "page_close_timeout"}
    return codes.get(method, "collection_timeout"), {"api_method": method or "unrecorded"}


def collect_browser(sync_playwright):
    with sync_playwright() as playwright:
        browser = playwright.chromium.connect_over_cdp(
            os.environ.get("FC27_CDP_ENDPOINT", "http://127.0.0.1:9225"),
            timeout=8000, no_defaults=True)
        if len(browser.contexts) != 1:
            raise ValueError("browser_context_ambiguous")
        page = browser.contexts[0].new_page()
        try:
            response = page.goto(URL, wait_until="domcontentloaded", timeout=35000)
            if response is None or response.status != 200:
                raise ValueError("fx_page_unavailable")
            cells = None
            for _ in range(20):
                cells = page.evaluate("""() => {
                  const row=[...document.querySelectorAll('tr')].find(tr=>tr.querySelector('td')?.innerText.trim()==='美元');
                  return row?[...row.querySelectorAll('td')].map(e=>e.innerText.trim()):null;
                }""")
                if cells and len(cells) >= 7:
                    break
                page.wait_for_timeout(500)
            if not cells or len(cells) < 7:
                raise ValueError("fx_row_missing")
            return validate_cells(cells)
        finally:
            page.close()


def missing(reason, diagnostic):
    print(json.dumps({"status": "missing", "reason": reason[:60], "diagnostic": diagnostic}))
    return 1


def main():
    try:
        rate, published_at = collect_http()
    except (OSError, HTTPException, ValueError, LookupError, ArithmeticError):
        try:
            from playwright.sync_api import sync_playwright, TimeoutError as CollectorTimeoutError

            try:
                rate, published_at = collect_browser(sync_playwright)
            except CollectorTimeoutError as exc:
                return missing(*timeout_diagnostic(exc))
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            return missing(reason, {})

    print(json.dumps({"status": "valid", "cny_per_usd": rate,
                      "published_at": published_at,
                      "checked_at": datetime.now(timezone.utc).isoformat(),
                      "url": URL}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
