"""Tests for the optional broken-link check (no network needed)."""

import asyncio
import unittest
from unittest import mock

import httpx

import checker
from html_checks import extract_links

PAGE = b"""
<html><body>
  <a href="/about">About</a>
  <a href="/about#team">About again (same page, other anchor)</a>
  <a href="#top">In-page anchor</a>
  <a href="mailto:hi@example.com">Mail</a>
  <a href="tel:123">Phone</a>
  <a href="javascript:void(0)">JS</a>
  <a href="https://other.example.org/page">External</a>
  <a href="missing">Relative</a>
  <a href="https://example.com/">The page itself</a>
</body></html>
"""


class TestExtractLinks(unittest.TestCase):
    def test_resolves_filters_and_dedupes(self):
        links = extract_links(PAGE, "https://example.com/")
        self.assertEqual(
            links,
            [
                "https://example.com/about",
                "https://other.example.org/page",
                "https://example.com/missing",
            ],
        )

    def test_respects_limit(self):
        body = "".join(f'<a href="/p{i}">x</a>' for i in range(30)).encode()
        self.assertEqual(len(extract_links(body, "https://example.com/", limit=10)), 10)


class TestCheckLinks(unittest.TestCase):
    def test_lists_only_404s(self):
        def handler(request):
            if request.url.path == "/missing":
                return httpx.Response(404)
            if request.url.path == "/down":
                raise httpx.ConnectError("boom", request=request)
            return httpx.Response(200)

        real_client = httpx.AsyncClient

        def mock_client(**kwargs):
            return real_client(transport=httpx.MockTransport(handler), **kwargs)

        async def allow_all(host):
            return None

        urls = ["https://example.com/ok", "https://example.com/missing", "https://example.com/down"]
        with mock.patch.object(checker.httpx, "AsyncClient", mock_client), \
             mock.patch.object(checker, "_ensure_public_host", allow_all):
            report = asyncio.run(checker.check_links(urls))

        self.assertEqual(report.checked, 3)
        self.assertEqual([(b.url, b.status_code) for b in report.broken], [("https://example.com/missing", 404)])
        self.assertEqual(report.failed, 1)


if __name__ == "__main__":
    unittest.main()
