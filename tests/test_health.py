"""The source health check reports each source's state without stopping at a broken one."""
import asyncio

from panoptes import health
from panoptes.models import Finding
from panoptes.sources.base import Source


class Good(Source):
    name, kinds = "t-good", ("username",)

    async def search(self, entity, ctx):
        yield Finding("account", "x", "https://x.example/" + entity.value, self.name, entity, 0.9)


class Broken(Source):
    name, kinds = "t-broken", ("email",)

    async def search(self, entity, ctx):
        raise RuntimeError("layout changed")
        yield


class Quiet(Source):
    name, kinds = "t-quiet", ("name",)

    async def search(self, entity, ctx):
        return
        yield


def test_health_check(monkeypatch):
    import panoptes.sources as S
    monkeypatch.setattr(S, "SOURCES", [Good(), Broken(), Quiet()])
    got = {h.source: h for h in asyncio.run(health.check())}
    assert got["t-good"].status == "working" and got["t-good"].findings == 1
    assert got["t-broken"].status == "failed" and "layout changed" in got["t-broken"].note
    assert got["t-quiet"].status == "empty"
    assert [h.source for h in asyncio.run(health.check())][0] == "t-broken"      # problems first
