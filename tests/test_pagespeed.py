"""Tests for the optional PageSpeed Insights integration (no network needed)."""

import asyncio
import os
import unittest
from unittest import mock

import httpx

import pagespeed

SAMPLE = {
    "lighthouseResult": {
        "categories": {"performance": {"score": 0.87}},
        "audits": {
            "first-contentful-paint": {"displayValue": "1.2 s"},
            "largest-contentful-paint": {"displayValue": "2.4 s"},
            "total-blocking-time": {"displayValue": "90 ms"},
            "cumulative-layout-shift": {"displayValue": "0.02"},
            "speed-index": {"displayValue": "1.9 s"},
        },
    }
}


def run_with_mock(handler):
    real_client = httpx.AsyncClient

    def mock_client(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    with mock.patch.object(pagespeed.httpx, "AsyncClient", mock_client):
        return asyncio.run(pagespeed.run_pagespeed("https://example.com"))


class TestPageSpeed(unittest.TestCase):
    def test_without_key_is_unavailable_and_makes_no_request(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(pagespeed.is_enabled())
            result = run_with_mock(lambda request: self.fail("no request expected"))
        self.assertFalse(result.available)
        self.assertIsNone(result.score)
        self.assertIn("PAGESPEED_API_KEY", result.error)

    def test_parses_score_and_metrics(self):
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json=SAMPLE)

        with mock.patch.dict(os.environ, {"PAGESPEED_API_KEY": "test-key"}):
            result = run_with_mock(handler)
        self.assertEqual(result.score, 87)
        self.assertEqual(result.metrics["Largest Contentful Paint"], "2.4 s")
        self.assertEqual(seen[0].url.params["url"], "https://example.com")
        self.assertEqual(seen[0].url.params["key"], "test-key")

    def test_quota_error_is_reported_not_raised(self):
        with mock.patch.dict(os.environ, {"PAGESPEED_API_KEY": "test-key"}):
            result = run_with_mock(lambda request: httpx.Response(429, json={"error": {"message": "Quota"}}))
        self.assertIsNone(result.score)
        self.assertIn("quota", result.error.lower())


if __name__ == "__main__":
    unittest.main()
