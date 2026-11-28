"""Perform one HTTP check and report what was observed (classification happens in classify.py)."""
import asyncio
import os
import time
from http.cookiejar import DefaultCookiePolicy
from urllib.parse import urlsplit

import httpx

from .classify import Observation, needs_get_fallback

TIMEOUT_SECONDS = 10  # per request
# Whole check (HEAD, GET fallback and every redirect) must finish well inside the 30 s lease, so
# the result is saved while this worker still owns the resource. The worker passes lease - 10 s.
DEADLINE_SECONDS = 20
USER_AGENT = "EduPulse-monitor/1.0 (+course resource availability checks)"
MAX_REDIRECTS = 5


class RejectCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request) -> bool:
        # Never share credentials set by a response with another check.
        return False


def new_client(*, authenticated: bool = False) -> httpx.AsyncClient:
    client = httpx.AsyncClient(
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        timeout=TIMEOUT_SECONDS,
        headers={"User-Agent": USER_AGENT},
        trust_env=not authenticated,
    )
    if authenticated:
        client.cookies.jar.set_policy(RejectCookies())
    return client


def _origin(url: httpx.URL) -> tuple[str, str, int | None]:
    # Include the port so redirects to another service never inherit the bearer token.
    return url.scheme, url.host, url.port


async def _request(
    client: httpx.AsyncClient, method: str, url: str, api_token: str | None
) -> tuple[int, str, int]:
    # Stream so a GET on a large file (a dataset) stops after the headers.
    started = time.perf_counter()
    if api_token is None:
        async with client.stream(method, url) as response:
            return response.status_code, str(response.url), round((time.perf_counter() - started) * 1000)

    target = httpx.URL(url)
    headers = {"Authorization": f"Bearer {api_token}"}
    for hop in range(MAX_REDIRECTS + 1):
        async with client.stream(method, target, headers=headers, follow_redirects=False) as response:
            redirect = response.next_request
            if redirect is None:
                return response.status_code, str(response.url), round((time.perf_counter() - started) * 1000)
        if hop == MAX_REDIRECTS:
            raise httpx.TooManyRedirects("Authenticated check exceeded redirect limit")
        next_url = redirect.url
        if next_url.userinfo or (next_url.scheme != "https" and _origin(next_url) != _origin(target)):
            raise httpx.InvalidURL("Unsafe authenticated check redirect")
        if _origin(next_url) != _origin(target):
            headers = {}
        method, target = redirect.method, next_url


async def check(
    client: httpx.AsyncClient, url: str, deadline_seconds: float = DEADLINE_SECONDS, *, api_token: str | None = None
) -> Observation:
    # Send credentials over HTTPS, with a local exception for the Compose fixture.
    target = urlsplit(url) if api_token is not None else None
    if target is not None and target.scheme != "https" and not (
        os.getenv("EDUPULSE_LOCAL_TESTING") == "1"
        and target.scheme == "http" and target.netloc == "fake-site:8000"
    ):
        return Observation(url, error="insecure_credential_url")
    try:
        async with asyncio.timeout(deadline_seconds):
            return await _check(client, url, api_token)
    except TimeoutError:
        # Each request may be under its own timeout while the sum is not (5 redirects + GET retry).
        return Observation(url, error="deadline_exceeded")


async def _check(client: httpx.AsyncClient, url: str, api_token: str | None) -> Observation:
    try:
        status, final_url, latency_ms = await _request(client, "HEAD", url, api_token)
        if needs_get_fallback(status):
            status, final_url, latency_ms = await _request(client, "GET", url, api_token)
        return Observation(url, status=status, final_url=final_url, latency_ms=latency_ms)
    except httpx.TimeoutException:
        error = "timeout"
    except httpx.TooManyRedirects:
        error = "too_many_redirects"
    except httpx.ConnectError:
        error = "connect_error"
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        error = type(exc).__name__
    return Observation(url, error=error)
