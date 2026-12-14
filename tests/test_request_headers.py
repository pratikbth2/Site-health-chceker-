"""The checker must look like a browser and must only ever send GET."""

import asyncio

import httpx

import checker


def test_sends_browser_headers_and_uses_get(monkeypatch):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, html="<title>ok</title>", headers={"content-type": "text/html"})

    real_client = httpx.AsyncClient

    def client_with_mock(**kwargs):
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    async def allow_all(host):
        return None

    monkeypatch.setattr(checker.httpx, "AsyncClient", client_with_mock)
    monkeypatch.setattr(checker, "_ensure_public_host", allow_all)

    result = asyncio.run(checker.check_url("example.com"))

    assert result.status == "up"
    assert [r.method for r in seen] == ["GET"]
    ua = seen[0].headers["user-agent"]
    assert ua.startswith("Mozilla/5.0") and "Chrome/" in ua
    assert "text/html" in seen[0].headers["accept"]
    assert seen[0].headers["accept-language"]
