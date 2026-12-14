"""Optional Google PageSpeed Insights speed score.

Needs a free API key in the PAGESPEED_API_KEY environment variable: requests
without a key share Google's global quota and are almost always rejected.
Without a key the feature reports itself as unavailable instead of failing.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field

import httpx

API_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
TIMEOUT_SECONDS = 60.0  # Lighthouse runs on Google's side and can take 10-30 s

# Lighthouse audit id -> label shown in the UI
METRICS = {
    "first-contentful-paint": "First Contentful Paint",
    "largest-contentful-paint": "Largest Contentful Paint",
    "total-blocking-time": "Total Blocking Time",
    "cumulative-layout-shift": "Cumulative Layout Shift",
    "speed-index": "Speed Index",
}


@dataclass
class PageSpeedResult:
    available: bool
    score: int | None = None  # 0-100 Lighthouse performance score
    strategy: str = "mobile"
    metrics: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def api_key() -> str | None:
    return os.getenv("PAGESPEED_API_KEY") or None


def is_enabled() -> bool:
    return api_key() is not None


def parse_response(data: dict, strategy: str) -> PageSpeedResult:
    lighthouse = data.get("lighthouseResult") or {}
    raw_score = (lighthouse.get("categories", {}).get("performance") or {}).get("score")
    audits = lighthouse.get("audits", {})
    metrics = {
        label: audits[audit_id]["displayValue"]
        for audit_id, label in METRICS.items()
        if audits.get(audit_id, {}).get("displayValue")
    }
    if raw_score is None:
        return PageSpeedResult(available=True, strategy=strategy, metrics=metrics,
                               error="PageSpeed returned no performance score.")
    return PageSpeedResult(available=True, score=round(raw_score * 100), strategy=strategy, metrics=metrics)


def _error_message(response: httpx.Response) -> str:
    if response.status_code == 429:
        return "PageSpeed quota exceeded. Try again later."
    try:
        message = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        message = f"HTTP {response.status_code}"
    return f"PageSpeed could not test this page: {message}"


async def run_pagespeed(url: str, strategy: str = "mobile") -> PageSpeedResult:
    key = api_key()
    if key is None:
        return PageSpeedResult(available=False, strategy=strategy,
                               error="PageSpeed is not configured (set PAGESPEED_API_KEY).")

    params = {"url": url, "strategy": strategy, "category": "performance", "key": key}
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
            response = await client.get(API_URL, params=params)
    except httpx.TimeoutException:
        return PageSpeedResult(available=True, strategy=strategy, error="PageSpeed timed out.")
    except httpx.HTTPError:
        return PageSpeedResult(available=True, strategy=strategy, error="Could not reach PageSpeed.")

    if response.status_code != 200:
        return PageSpeedResult(available=True, strategy=strategy, error=_error_message(response))
    return parse_response(response.json(), strategy)
