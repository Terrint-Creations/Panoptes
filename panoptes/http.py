"""The connection layer under every request.

A username search talks to thousands of hosts at once. httpx keeps all connections in one pool and, each time a
request starts or ends, compares every waiting request with every open connection; it also copies every cookie of every
site for each request. With thousands of hosts that took more time than the network did, and nothing else could run
meanwhile. Here hosts are spread over many small pools and cookies are kept per site. What is sent is the same."""
from __future__ import annotations

import ssl
from functools import lru_cache
from http.cookiejar import DefaultCookiePolicy
from urllib.request import getproxies
from zlib import crc32

import httpx

POOLS = 64


@lru_cache(maxsize=1)
def ssl_context() -> ssl.SSLContext:
    """Reading the certificate list takes a sixth of a second: done once, shared by every client."""
    return httpx.create_ssl_context()


def _site(host: str) -> str:
    """'www.example.co.uk' -> 'co.uk'. A cookie is never valid for less than two labels, so hosts that could share
    one always land in the same jar; the jar itself decides who gets which."""
    return ".".join(host.lower().rsplit(".", 2)[-2:])


class SpreadTransport(httpx.AsyncBaseTransport):
    def __init__(self, concurrency: int, proxy: str | None = None, make=None):
        limits = httpx.Limits(max_connections=max(16, concurrency), max_keepalive_connections=4)
        self._make = make or (lambda: httpx.AsyncHTTPTransport(verify=ssl_context(), limits=limits, proxy=proxy))
        self._pools: dict[int, httpx.AsyncBaseTransport] = {}
        self._jars: dict[str, httpx.Cookies] = {}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        site = _site(host)
        jar = self._jars.get(site)
        if jar is not None and "cookie" not in request.headers:     # a saved login's own cookie goes out untouched
            jar.set_cookie_header(request)
        n = crc32(host.encode()) % POOLS
        pool = self._pools.get(n)
        if pool is None:
            pool = self._pools[n] = self._make()
        response = await pool.handle_async_request(request)
        if "set-cookie" in response.headers:
            response.request = request
            self._jars.setdefault(site, httpx.Cookies()).extract_cookies(response)
        return response

    async def aclose(self) -> None:
        pools, self._pools = list(self._pools.values()), {}
        for p in pools:
            await p.aclose()


def client(concurrency: int, proxy: str | None = None, **kw) -> httpx.AsyncClient:
    if not proxy and getproxies():
        # the system's own proxy settings have rules per address, which httpx applies itself
        limits = httpx.Limits(max_connections=concurrency * 4, max_keepalive_connections=concurrency)
        return httpx.AsyncClient(limits=limits, verify=ssl_context(), **kw)
    c = httpx.AsyncClient(transport=SpreadTransport(concurrency, proxy), **kw)
    c.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))       # the transport keeps them
    return c
