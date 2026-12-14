"""Website health check logic.

Kept free of FastAPI so it can be tested and reused on its own:

- ``normalize_url`` turns user input into a valid http(s) URL or raises ``InvalidURLError``.
- ``check_url`` fetches the URL and returns a ``CheckResult``.
- ``html_checks.analyze_html`` checks <title>, meta description and viewport.
- ``check_ssl`` reads the certificate of an https URL (expiry, issuer, validity).
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import re
import socket
import ssl
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx

from html_checks import HTMLInfo, analyze_html, extract_links, is_html

TIMEOUT_SECONDS = 10.0
MAX_REDIRECTS = 10
MAX_BODY_BYTES = 20 * 1024 * 1024  # stop reading after 20 MB
MAX_PARSE_BYTES = 2 * 1024 * 1024  # only parse the first 2 MB of HTML
MAX_LINKS = 10  # broken-link check looks at this many links at most
LINK_TIMEOUT_SECONDS = 5.0
# Many sites (and CDNs/WAFs) block or serve 403s to clients that don't look like
# a browser, so send a current desktop Chrome User-Agent and the headers a
# browser would. Override with the CHECK_USER_AGENT environment variable.
USER_AGENT = os.getenv(
    "CHECK_USER_AGENT",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
)
REQUEST_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

UNREACHABLE = "Site unreachable"

# One DNS label: letters, digits, hyphens; no leading/trailing hyphen; max 63 chars.
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$", re.IGNORECASE)

# Invisible characters that sneak in when copying URLs (zero-width spaces, BOM...).
_INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff]")
# Pairs people paste around URLs, e.g. "google.com" or <https://google.com>.
_PAIRS = {"<": ">", "(": ")", "[": "]", '"': '"', "'": "'", "`": "`", "\u201c": "\u201d", "\u2018": "\u2019"}
# Stray quotes at either end (an unclosed "google.com) are dropped too.
_QUOTES = "\"'`\u201c\u201d\u2018\u2019"


class InvalidURLError(ValueError):
    """The input can't be turned into a checkable URL."""


class UnreachableError(Exception):
    """The host doesn't resolve."""


@dataclass
class SSLInfo:
    valid: bool
    expires: str | None = None  # ISO 8601, UTC
    days_until_expiry: int | None = None
    issuer: str | None = None
    error: str | None = None


@dataclass
class BrokenLink:
    url: str
    status_code: int


@dataclass
class LinkReport:
    checked: int  # links we tried
    broken: list[BrokenLink]  # links that returned 404
    failed: int = 0  # links that couldn't be checked (timeout, DNS...)


@dataclass
class CheckResult:
    url: str
    status: str  # "up" or "down"
    status_code: int | None = None
    response_time_ms: int | None = None
    redirected: bool = False
    final_url: str | None = None
    page_size: str | None = None
    page_size_bytes: int | None = None
    is_https: bool | None = None
    ssl: SSLInfo | None = None
    html: HTMLInfo | None = None
    links: LinkReport | None = None  # only when the broken-link check is on
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _is_valid_hostname(host: str) -> bool:
    if _is_ip(host):
        return True
    if len(host) > 253 or "." not in host:
        return False
    labels = host.rstrip(".").split(".")
    # The top-level domain must not be purely numeric (rules out "1.2.3" etc.).
    return all(_LABEL.match(label) for label in labels) and not labels[-1].isdigit()


def clean_input(raw: str | None) -> str:
    """Trim whitespace, invisible characters and wrapping quotes/brackets."""
    text = _INVISIBLE.sub("", raw or "")
    previous = None
    while text != previous:  # repeat so ' "<google.com>" ' is fully unwrapped
        previous = text
        text = text.strip()
        if len(text) >= 2 and _PAIRS.get(text[0]) == text[-1]:
            text = text[1:-1]
        text = text.strip(_QUOTES)
    return text


def normalize_url(raw: str) -> str:
    """Return a full http(s) URL, adding https:// when no scheme is given."""
    cleaned = clean_input(raw)
    text = cleaned
    if not text:
        raise InvalidURLError("Please enter a URL.")
    if any(ch.isspace() for ch in text):
        raise InvalidURLError("URLs can't contain spaces.")

    if "://" not in text:
        text = "https://" + text

    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https"):
        raise InvalidURLError("Only http:// and https:// URLs are supported.")

    host = (parsed.hostname or "").lower()
    if not host or not _is_valid_hostname(host):
        raise InvalidURLError(
            f"'{cleaned}' is not a valid website address. Try something like example.com."
        )

    try:
        parsed.port  # raises ValueError on a bad port such as :99999
    except ValueError:
        raise InvalidURLError("The port number in that URL is not valid.")

    return text


# --------------------------------------------------------------------------- #
# Network safety
# --------------------------------------------------------------------------- #
async def _ensure_public_host(host: str) -> None:
    """Resolve the host and refuse private/loopback addresses.

    Stops a public deployment from being used to probe internal networks.
    Runs before the first request and before every redirect hop.
    """
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise UnreachableError(host)
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise InvalidURLError("Private or local network addresses can't be checked.")


async def _guard_request(request: httpx.Request) -> None:
    await _ensure_public_host(request.url.host)


# --------------------------------------------------------------------------- #
# SSL
# --------------------------------------------------------------------------- #
def _ssl_error_from(exc: BaseException) -> ssl.SSLError | None:
    """Find an SSL error in an exception's cause chain (httpx wraps them)."""
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, ssl.SSLError):
            return exc
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return None


def _describe_ssl_error(err: ssl.SSLError) -> str:
    if isinstance(err, ssl.SSLCertVerificationError) and err.verify_message:
        return f"Certificate not trusted: {err.verify_message}"
    return f"SSL error: {err.reason or err}"


def _read_certificate(host: str, port: int) -> SSLInfo:
    """Open a verified TLS connection and read the certificate (blocking)."""
    context = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=TIMEOUT_SECONDS) as sock:
            with context.wrap_socket(sock, server_hostname=host) as tls:
                cert = tls.getpeercert()
    except ssl.SSLError as exc:
        return SSLInfo(valid=False, error=_describe_ssl_error(exc))
    except OSError as exc:
        return SSLInfo(valid=False, error=f"Could not read certificate: {exc.strerror or exc}")

    expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), tz=timezone.utc)
    issuer = dict(item[0] for item in cert.get("issuer", ()))
    return SSLInfo(
        valid=True,
        expires=expires.isoformat(),
        days_until_expiry=(expires - datetime.now(timezone.utc)).days,
        issuer=issuer.get("organizationName") or issuer.get("commonName"),
    )


async def check_ssl(url: str) -> SSLInfo | None:
    """SSL details for an https URL, or None for plain http."""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return None
    return await asyncio.to_thread(_read_certificate, parsed.hostname, parsed.port or 443)


# --------------------------------------------------------------------------- #
# Checking
# --------------------------------------------------------------------------- #
def format_size(num_bytes: int) -> str:
    if num_bytes >= 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.2f} MB"
    return f"{num_bytes / 1024:.2f} KB"


@dataclass
class _Fetched:
    response: httpx.Response
    size: int  # bytes over the wire (compressed size if the server compressed)
    body: bytes  # decoded body, first MAX_PARSE_BYTES only
    elapsed_ms: int


async def _fetch(url: str, verify: bool = True) -> _Fetched:
    """GET the URL following redirects, measuring time and size.

    Always a GET, never HEAD: many servers answer HEAD with 405 or different
    headers, and the body is needed for page size and the SEO checks anyway.
    """
    async with httpx.AsyncClient(
        verify=verify,
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        timeout=TIMEOUT_SECONDS,
        headers=REQUEST_HEADERS,
        event_hooks={"request": [_guard_request]},
    ) as client:
        start = time.perf_counter()
        async with client.stream("GET", url) as response:
            keep_body = is_html(response.headers.get("content-type"))
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if keep_body and len(body) < MAX_PARSE_BYTES:
                    body.extend(chunk[: MAX_PARSE_BYTES - len(body)])
                if response.num_bytes_downloaded >= MAX_BODY_BYTES:
                    break
            size = response.num_bytes_downloaded
        elapsed_ms = round((time.perf_counter() - start) * 1000)
    return _Fetched(response, size, bytes(body), elapsed_ms)


async def _link_status(client: httpx.AsyncClient, url: str) -> int | None:
    """Status code for one link (GET, body not downloaded), or None on failure."""
    try:
        async with client.stream("GET", url) as response:
            return response.status_code
    except (UnreachableError, InvalidURLError, httpx.HTTPError):
        return None


async def check_links(urls: list[str]) -> LinkReport:
    """Check links concurrently and report the ones that return 404."""
    async with httpx.AsyncClient(
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        timeout=LINK_TIMEOUT_SECONDS,
        headers=REQUEST_HEADERS,
        event_hooks={"request": [_guard_request]},
    ) as client:
        statuses = await asyncio.gather(*(_link_status(client, u) for u in urls))
    return LinkReport(
        checked=len(urls),
        broken=[BrokenLink(u, s) for u, s in zip(urls, statuses) if s == 404],
        failed=sum(s is None for s in statuses),
    )


async def check_url(raw_url: str, check_broken_links: bool = False) -> CheckResult:
    """Validate and check a URL. Raises InvalidURLError for bad input.

    With check_broken_links, up to MAX_LINKS links on the page are also
    checked for 404s. Off by default to keep normal checks fast.
    """
    url = normalize_url(raw_url)
    ssl_failure: str | None = None

    try:
        try:
            fetched = await _fetch(url)
        except httpx.HTTPError as exc:
            ssl_err = _ssl_error_from(exc)
            if ssl_err is None:
                raise
            # The site answers but its certificate is bad (expired, self-signed,
            # wrong host...). Fetch again without verification so we can still
            # report status and timing, and flag the SSL problem.
            ssl_failure = _describe_ssl_error(ssl_err)
            fetched = await _fetch(url, verify=False)
    except InvalidURLError:
        raise
    except (UnreachableError, httpx.HTTPError):
        # DNS failure, refused connection, timeout, too many redirects...
        return CheckResult(url=url, status="down", error=UNREACHABLE)

    response = fetched.response
    final_url = str(response.url)
    is_https = response.url.scheme == "https"
    if not is_https:
        ssl_info = None
    elif ssl_failure:
        ssl_info = SSLInfo(valid=False, error=ssl_failure)
    else:
        ssl_info = await check_ssl(final_url)

    html_info = None
    if fetched.body:
        try:
            html_info = analyze_html(fetched.body)
        except Exception:  # malformed markup must never break the check
            html_info = None

    link_report = None
    if check_broken_links:
        links = []
        if fetched.body:
            try:
                links = extract_links(fetched.body, final_url, MAX_LINKS)
            except Exception:
                links = []
        link_report = await check_links(links) if links else LinkReport(checked=0, broken=[])

    return CheckResult(
        url=url,
        status="up" if response.status_code < 400 else "down",
        status_code=response.status_code,
        response_time_ms=fetched.elapsed_ms,
        redirected=bool(response.history),
        final_url=final_url,
        page_size=format_size(fetched.size),
        page_size_bytes=fetched.size,
        is_https=is_https,
        ssl=ssl_info,
        html=html_info,
        links=link_report,
    )
