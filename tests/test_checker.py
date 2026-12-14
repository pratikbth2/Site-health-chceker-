"""Unit tests for checker.py.

Run from the project root with:  python -m unittest -v
No internet access is needed: the unreachable-host test uses the reserved
.invalid top-level domain, which never resolves (RFC 2606).
"""

import asyncio
import unittest

import httpx

from checker import UNREACHABLE, USER_AGENT, InvalidURLError, check_url, normalize_url
from main import app


class TestInvalidURLs(unittest.TestCase):
    def test_rejects_invalid_inputs(self):
        cases = {
            "": "Please enter a URL.",
            "   ": "Please enter a URL.",
            "hello": "not a valid website address",
            "http://": "not a valid website address",
            "goo gle.com": "can't contain spaces",
            "ftp://example.com": "Only http:// and https://",
            "example.com:99999": "port number",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                with self.assertRaises(InvalidURLError) as ctx:
                    normalize_url(raw)
                self.assertIn(expected, str(ctx.exception))

    def test_api_returns_422_with_readable_message(self):
        async def post():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.post("/api/check", json={"url": "hello"})

        response = asyncio.run(post())
        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            response.json()["detail"],
            "'hello' is not a valid website address. Try something like example.com.",
        )


class TestMissingScheme(unittest.TestCase):
    def test_adds_https_when_missing(self):
        self.assertEqual(normalize_url("google.com"), "https://google.com")
        self.assertEqual(normalize_url("www.example.com/path?q=1"), "https://www.example.com/path?q=1")

    def test_keeps_existing_scheme(self):
        self.assertEqual(normalize_url("http://example.com"), "http://example.com")
        self.assertEqual(normalize_url("https://example.com"), "https://example.com")

    def test_trims_whitespace_before_validating(self):
        self.assertEqual(normalize_url("  google.com   "), "https://google.com")
        self.assertEqual(normalize_url("\tgoogle.com\n"), "https://google.com")


class TestUnreachableHost(unittest.TestCase):
    def test_unresolvable_host_reports_site_unreachable(self):
        result = asyncio.run(check_url("nonexistent-site-12345.invalid"))
        self.assertEqual(result.status, "down")
        self.assertEqual(result.error, UNREACHABLE)
        self.assertIsNone(result.status_code)
        self.assertIsNone(result.response_time_ms)


class TestUserAgent(unittest.TestCase):
    def test_user_agent_looks_like_a_browser(self):
        self.assertTrue(USER_AGENT.startswith("Mozilla/5.0"))


if __name__ == "__main__":
    unittest.main()
