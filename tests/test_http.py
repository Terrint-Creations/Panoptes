"""The connection layer: the same requests and cookies as one plain httpx client, spread over many pools."""
import asyncio
import subprocess
import sys

import httpx
import pytest

from panoptes.http import POOLS, SpreadTransport, client


def _spread(handler):
    made = []

    def make():
        made.append(httpx.MockTransport(handler))
        return made[-1]
    return SpreadTransport(16, make=make), made


def _answer(request):
    host = request.url.host
    if request.url.path == "/hop":
        return httpx.Response(302, headers=[("location", "/end"), ("set-cookie", "hop=1; Path=/")])
    return httpx.Response(200, text=request.headers.get("cookie", "-"), headers=[
        ("set-cookie", f"own={host}; Path=/"), ("set-cookie", "wide=1; Path=/; Domain=" + ".".join(host.split(".")[-2:]))])


def test_cookies_are_the_same_as_with_a_plain_client():
    urls = ["https://a.one.example/x", "https://a.one.example/x", "https://b.one.example/x", "https://a.one.example/hop",
            "https://two.example/x", "https://a.one.example/y"]

    async def go(c):
        async with c:
            return [sorted((await c.get(u)).text.split("; ")) for u in urls]
    spread, _ = _spread(_answer)
    mine = client(16, follow_redirects=True)
    mine._transport, mine._mounts = spread, {}
    plain = httpx.AsyncClient(transport=httpx.MockTransport(_answer), follow_redirects=True)
    got = asyncio.run(go(mine))
    assert got == asyncio.run(go(plain))
    assert got[1] == ["own=a.one.example", "wide=1"] and got[2] == ["wide=1"] and "hop=1" in got[3]


def test_a_saved_login_is_sent_as_it_is():
    async def go():
        spread, _ = _spread(_answer)
        async with httpx.AsyncClient(transport=spread) as c:
            await c.get("https://a.one.example/")
            return (await c.get("https://a.one.example/", headers={"Cookie": "login=me"})).text
    assert asyncio.run(go()) == "login=me"


def test_hosts_are_spread_and_a_host_stays_in_its_pool():
    async def go():
        spread, made = _spread(_answer)
        async with httpx.AsyncClient(transport=spread) as c:
            for i in range(300):
                await c.get(f"https://h{i}.example/")
            before = len(made)
            await c.get("https://h7.example/again")
            return before, len(made)
    before, after = asyncio.run(go())
    assert POOLS * 0.8 < before <= POOLS and after == before


def _context(handler):
    from panoptes.config import Config
    from panoptes.engine import Events
    from panoptes.sources.base import Context, SearchOptions
    return Context(httpx.AsyncClient(transport=httpx.MockTransport(handler)), Config({}), SearchOptions(), Events())


def test_a_dropped_connection_is_asked_once_more_but_nothing_is_posted_twice():
    asked = []

    def drops_first(request):
        asked.append(request.method)
        if len(asked) == 1:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return httpx.Response(200, text="here")
    assert asyncio.run(_context(drops_first).get("https://a.one.example/")).text == "here" and asked == ["GET", "GET"]
    asked.clear()
    with pytest.raises(httpx.RemoteProtocolError):
        asyncio.run(_context(drops_first).post("https://a.one.example/"))
    assert asked == ["POST"]


def test_listing_the_sources_loads_no_heavy_package():
    code = ("import sys; from panoptes.config import Config; from panoptes.sources import SOURCES; "
            "[s.available(Config({})) for s in SOURCES]; "
            "print([m for m in ('rapidocr_onnxruntime', 'onnxruntime', 'cv2', 'holehe', 'phonenumbers.geodata') if m in sys.modules])")
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "[]"


def test_a_busy_api_is_asked_again_and_a_refusal_is_not(monkeypatch):
    from panoptes.sources.base import patient_get
    waits, codes = [], [429, 429, 200]

    async def no_wait(s):
        waits.append(s)
    ctx = _context(lambda r: httpx.Response(codes.pop(0), headers={"retry-after": "2"}))
    monkeypatch.setattr("panoptes.sources.base.asyncio.sleep", no_wait)
    assert asyncio.run(patient_get(ctx, "https://api.one.example/x")).status_code == 200 and waits == [2.0, 2.0]
    codes[:] = [403, 200]
    assert asyncio.run(patient_get(ctx, "https://api.two.example/x")).status_code == 403
    codes[:] = [429, 200]
    ctx.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(codes.pop(0), headers={"retry-after": "3600"})))
    assert asyncio.run(patient_get(ctx, "https://api.three.example/x")).status_code == 429
