"""What belongs to the person, and what to a platform or an employer."""
from panoptes.config import Config
from panoptes.engine import Engine, Events
from panoptes.knowledge import employers
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile
from panoptes.sources.base import SearchOptions
from panoptes.sources.websearch import companies_in

ME = Entity("name", "Jana Testova")


def _report(*findings, entities=()):
    r = Report([ME])
    r.entities[ME.key()] = (ME, 0, None)
    for e, via in entities:
        r.entities[e.key()] = (e, 1, via)
    for f in findings:
        r.add(f)
    return r


def test_a_platform_is_not_somebodys_own_website(monkeypatch):
    from panoptes.sources import sitedb
    monkeypatch.setattr(sitedb, "load_raw", lambda db: None)            # a fresh install: nothing downloaded yet
    sitedb._platform_hosts.cache_clear()
    def site(host, target=ME):
        return Finding(category="profile", title="Website (Facebook Page)", value=host, source="social-pages", target=target,
                       confidence=0.92, url="https://example.org/" + host, pivots=[Entity("domain", host)])
    r = _report(site("twitter.com"), site("blogspot.com"), site("jana-testova.example"), site("janatestova.blogspot.com"))
    got = {e.value for e, _ in Engine(Config({}), SearchOptions(), Events())._next_level(r, 0)}
    assert got == {"jana-testova.example", "janatestova.blogspot.com"}
    sitedb._platform_hosts.cache_clear()


def test_an_employers_address_is_not_the_persons():
    work, own = Entity("company", "Testova University"), Entity("company", "Testova Boats ehf")
    r = _report(*[Finding(category="location", title="Registered address", value=a, source="gleif", target=t, confidence=0.9,
                          url="https://example.org/" + a[:4], data={"address": a})
                  for t, a in ((work, "Campus Road 20, Geneva"), (own, "Harbour Street 5, Oslo"))],
                entities=((work, "name:Jana Testova \u2192 Employer"), (own, "name:Jana Testova \u2192 Director of")))
    assert employers(r) == {str(work)}
    p = build_profile(r)
    by = {s.key: s.items for s in p.sections}
    assert not any("Campus Road" in i.value for i in by["places"]) and any("Harbour Street" in i.value for i in by["places"])
    assert any(i.label == "Testova University: Registered address" for i in by["work"])          # still shown, as theirs


def test_words_are_not_company_forms():
    assert companies_in("Jana Testova visited Norway as prime minister", "Jana Testova") == []
    assert companies_in("Jana Testova runs Testova Fisk AS in Bergen", "Jana Testova") == ["Testova Fisk AS"]


def test_no_answer_from_steam_is_asked_again(monkeypatch):
    import asyncio
    import contextlib
    from types import SimpleNamespace
    from panoptes.sources import social_direct

    async def get(url, **kw):
        return SimpleNamespace(json=lambda: None)

    async def nap(_):
        pass

    @contextlib.asynccontextmanager
    async def lock(_):
        yield
    monkeypatch.setattr(social_direct.asyncio, "sleep", nap)
    ctx = SimpleNamespace(get=get, shared={}, partial=set(), lock=lock, touch=lambda: None, log=lambda *a: None)

    async def go():
        return [f async for f in social_direct.SteamSource().search(ME, ctx)]
    assert asyncio.run(go()) == [] and ctx.partial == {("steam", str(ME))}
