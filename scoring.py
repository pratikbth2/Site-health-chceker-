"""Overall health score (0-100) for a CheckResult.

Points per category (max 100):

| Category       | Max | Rule                                                        |
|----------------|-----|-------------------------------------------------------------|
| Availability   | 30  | HTTP status below 400                                       |
| SSL            | 20  | 20 valid HTTPS, 10 if it expires within 14 days, 0 otherwise |
| Response time  | 20  | <500 ms 20, <1 s 15, <2 s 10, <4 s 5, slower 0              |
| SEO tags       | 15  | 5 each for title, meta description, meta viewport           |
| Page size      | 15  | <500 KB 15, <1 MB 12, <2 MB 8, <5 MB 4, larger 0            |

An unreachable site scores 0. If the site answers with an error (status 400+),
speed, SEO tags and page size score 0 too, because they'd only describe the
error page; SSL is still scored.
"""

from __future__ import annotations

from dataclasses import dataclass

from checker import CheckResult

MAX_POINTS = {"availability": 30, "ssl": 20, "response_time": 20, "seo": 15, "page_size": 15}

# (upper bound, points) pairs, checked in order.
_SPEED_STEPS = [(500, 20), (1000, 15), (2000, 10), (4000, 5)]
_SIZE_STEPS = [(500 * 1024, 15), (1024 * 1024, 12), (2 * 1024 * 1024, 8), (5 * 1024 * 1024, 4)]
SSL_EXPIRY_WARNING_DAYS = 14


@dataclass
class Score:
    score: int
    breakdown: dict[str, int]
    explanation: str


def _stepped(value: int, steps: list[tuple[int, int]]) -> int:
    for limit, points in steps:
        if value < limit:
            return points
    return 0


def _availability(r: CheckResult) -> int:
    return MAX_POINTS["availability"] if r.status_code is not None and r.status_code < 400 else 0


def _ssl(r: CheckResult) -> int:
    if not r.is_https or r.ssl is None or not r.ssl.valid:
        return 0
    days = r.ssl.days_until_expiry
    if days is not None and days < SSL_EXPIRY_WARNING_DAYS:
        return MAX_POINTS["ssl"] // 2
    return MAX_POINTS["ssl"]


def _seo(r: CheckResult) -> int:
    if r.html is None:
        return 0
    tags = (r.html.title, r.html.meta_description, r.html.meta_viewport)
    return sum(5 for tag in tags if tag.present)


def calculate_score(r: CheckResult) -> Score:
    if r.status_code is None:  # unreachable
        breakdown = {k: 0 for k in MAX_POINTS}
        return Score(0, breakdown, "0/100: the site could not be reached, so nothing else was scored.")

    page_ok = r.status_code < 400
    breakdown = {
        "availability": _availability(r),
        "ssl": _ssl(r),
        "response_time": _stepped(r.response_time_ms or 0, _SPEED_STEPS) if page_ok else 0,
        "seo": _seo(r) if page_ok else 0,
        "page_size": _stepped(r.page_size_bytes or 0, _SIZE_STEPS) if page_ok else 0,
    }
    total = sum(breakdown.values())
    labels = {"availability": "uptime", "ssl": "SSL", "response_time": "speed",
              "seo": "SEO tags", "page_size": "size"}
    parts = ", ".join(f"{labels[k]} {v}/{MAX_POINTS[k]}" for k, v in breakdown.items())
    note = "" if page_ok else f" (HTTP {r.status_code}: page metrics not scored)"
    return Score(total, breakdown, f"{total}/100 = {parts}{note}.")
