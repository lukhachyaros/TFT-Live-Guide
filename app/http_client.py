"""Polite async HTTP client with per-host rate limiting, retries, and anti-bot guards."""

from __future__ import annotations

import asyncio
import email.utils
import logging
import os
import random
import time
from typing import Any
from urllib.parse import urlparse

import httpx

log = logging.getLogger("tft.http")

DEFAULT_USER_AGENT = "TFT-Live-Guide/2.0 (+local-analytics)"

_CAPTCHA_MARKERS = (
    "cf-turnstile",
    "challenges.cloudflare.com",
    "g-recaptcha",
    "hcaptcha",
    "verify you are human",
    "attention required! | cloudflare",
    "just a moment...",
    "altcha",
)


class HttpClientError(RuntimeError):
    """Base error raised by PoliteHttpClient."""


class CaptchaBlockedError(HttpClientError):
    """Raised immediately when an upstream response presents a CAPTCHA or anti-bot gate."""


class UpstreamHttpError(HttpClientError):
    """Raised when an upstream request fails after exhausting retries or returns 4xx."""

    def __init__(self, message: str, status_code: int | None = None, url: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.url = url


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        seconds = float(text)
        return max(0.0, min(seconds, 60.0))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(text)
        delta = dt.timestamp() - time.time()
        return max(0.0, min(delta, 60.0))
    except (TypeError, ValueError, OverflowError):
        return None


def _looks_like_captcha(response: httpx.Response) -> bool:
    if response.status_code not in (403, 429, 503):
        return False
    ct = response.headers.get("content-type", "").lower()
    if "html" not in ct and "text" not in ct:
        return False
    snippet = response.text[:8192].lower()
    return any(marker in snippet for marker in _CAPTCHA_MARKERS)


def _force_ipv4_enabled() -> bool:
    raw = os.getenv("HTTP_FORCE_IPV4", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def make_async_transport() -> httpx.AsyncHTTPTransport:
    """Create an async httpx transport preferring IPv4 (avoids IPv6 stalls to DDragon)."""
    if _force_ipv4_enabled():
        return httpx.AsyncHTTPTransport(local_address="0.0.0.0")
    return httpx.AsyncHTTPTransport()


def make_sync_transport() -> httpx.HTTPTransport:
    """Create a sync httpx transport preferring IPv4 (avoids IPv6 stalls to DDragon)."""
    if _force_ipv4_enabled():
        return httpx.HTTPTransport(local_address="0.0.0.0")
    return httpx.HTTPTransport()


class PoliteHttpClient:
    """Async HTTP client enforcing explicit User-Agent, per-host rate limits, and backoff."""

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        min_interval: float | None = None,
        timeout: float | None = None,
        max_retries: int = 3,
        backoff_base: float = 0.75,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.user_agent = (
            user_agent
            or os.getenv("USER_AGENT")
            or DEFAULT_USER_AGENT
        )
        self.min_interval = (
            float(min_interval)
            if min_interval is not None
            else float(os.getenv("RATE_LIMIT_SECONDS", "1.0"))
        )
        self.timeout = (
            float(timeout)
            if timeout is not None
            else float(os.getenv("SOURCE_TIMEOUT_SECONDS", "15.0"))
        )
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = max(0.1, float(backoff_base))

        effective_transport = transport if transport is not None else make_async_transport()
        self._client = httpx.AsyncClient(
            headers={
                "User-Agent": self.user_agent,
                "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
                "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
            },
            timeout=httpx.Timeout(self.timeout),
            follow_redirects=True,
            transport=effective_transport,
        )
        self._host_locks: dict[str, asyncio.Lock] = {}
        self._last_request_at: dict[str, float] = {}

    async def __aenter__(self) -> PoliteHttpClient:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    def _lock_for(self, host: str) -> asyncio.Lock:
        lock = self._host_locks.get(host)
        if lock is None:
            lock = asyncio.Lock()
            self._host_locks[host] = lock
        return lock

    async def _wait_rate_limit(self, host: str) -> None:
        if self.min_interval <= 0:
            return
        lock = self._lock_for(host)
        async with lock:
            now = time.monotonic()
            last = self._last_request_at.get(host)
            if last is not None:
                remaining = self.min_interval - (now - last)
                if remaining > 0:
                    await asyncio.sleep(remaining)
            self._last_request_at[host] = time.monotonic()

    def _backoff_delay(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return min(retry_after + random.uniform(0.05, 0.25), 60.0)
        base = self.backoff_base * (2 ** attempt)
        jitter = random.uniform(0.0, 0.35 * base)
        return min(base + jitter, 30.0)

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        """Perform a polite GET request with per-host rate limiting and exponential backoff."""
        host = urlparse(url).netloc.lower()
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            await self._wait_rate_limit(host)
            try:
                response = await self._client.get(url, **kwargs)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    raise UpstreamHttpError(
                        f"Network/timeout error fetching {url}: {exc}",
                        url=url,
                    ) from exc
                delay = self._backoff_delay(attempt)
                log.warning(
                    "HTTP %s transient error (%s), retry %d/%d in %.2fs",
                    url,
                    exc,
                    attempt + 1,
                    self.max_retries,
                    delay,
                )
                await asyncio.sleep(delay)
                continue

            if _looks_like_captcha(response):
                raise CaptchaBlockedError(
                    f"Anti-bot/CAPTCHA gate encountered at {url} (HTTP {response.status_code})"
                )

            if response.status_code == 429 or 500 <= response.status_code < 600:
                if attempt >= self.max_retries:
                    raise UpstreamHttpError(
                        f"HTTP {response.status_code} from {url} after {self.max_retries} retries",
                        status_code=response.status_code,
                        url=url,
                    )
                retry_after = _parse_retry_after(response.headers.get("Retry-After"))
                delay = self._backoff_delay(attempt, retry_after=retry_after)
                log.warning(
                    "HTTP %d from %s, retry %d/%d in %.2fs",
                    response.status_code,
                    url,
                    attempt + 1,
                    self.max_retries,
                    delay,
                )
                await asyncio.sleep(delay)
                continue

            if response.status_code >= 400:
                raise UpstreamHttpError(
                    f"HTTP {response.status_code} from {url}",
                    status_code=response.status_code,
                    url=url,
                )

            return response

        raise UpstreamHttpError(f"Failed to fetch {url}: {last_exc}", url=url)

    async def get_json(self, url: str, **kwargs: Any) -> Any:
        response = await self.get(url, **kwargs)
        try:
            return response.json()
        except ValueError as exc:
            raise UpstreamHttpError(f"Invalid JSON from {url}: {exc}", status_code=response.status_code, url=url) from exc

    async def get_text(self, url: str, **kwargs: Any) -> str:
        response = await self.get(url, **kwargs)
        return response.text
