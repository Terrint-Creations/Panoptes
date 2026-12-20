"""The time limit, and going back to sources whose facts have changed."""
import asyncio
import time

import pytest

from panoptes.config import Config
from panoptes.engine import Engine
from panoptes.models import Entity, Finding, Report
from panoptes.planner import Clock, limit_seconds
from panoptes.sources.base import SearchOptions, Source

U = Entity("username", "jdoe42")


class Fake(Source):
    kinds = ("username",)

    def __init__(self, name, stage="primary", delay=0.0, finds=("x",), needs=None, pivots=()):
        self.name, self.stage, self.delay, self.finds, self.needs, self.pivots = name, stage, delay, finds, needs, pivots
        self.ran, self.saw = [], []

    async def search(self, entity, ctx):
        self.ran.append(entity.value)
        self.saw.append({f.title for f in ctx.report.findings.values()})
        if self.needs:
            known = ctx.knowledge.trusted_values(self.needs)
            for v in known:
                yield Finding("web", f"{self.name} about {v}", f"{self.name}-{v}", self.name, entity, 0.9)
            return
        await asyncio.sleep(self.delay)
        for i, x in enumerate(self.finds):
            yield Finding("profile", f"{self.name} {x}", f"{self.name}-{x}", self.name, entity, 0.95,
                          pivots=list(self.pivots) if not i else [])


def run(sources, limit=0.0, report=None, resume=False, **kw):
    e = Engine(Config({}), SearchOptions(time_limit=limit, correlate=False, **{"depth": 0, **kw}), sources=sources)
    t = time.monotonic()
    r = asyncio.run(e.run([U], report=report, resume=resume))
    return e, r, time.monotonic() - t, {f.title for f in r.findings.values()}


def test_what_the_slider_means():
    assert limit_seconds(5) == 300 and limit_seconds(35) == 2100
    assert limit_seconds(36) == limit_seconds(0) == limit_seconds(None) == 0 and limit_seconds(1) == 120
    c = Clock(300)
    assert 270 < c.left < 290 and c.wait(120) < 45 and c.admit(False) and c.admit(True)
    c.start -= 230
    assert c.admit(False) and not c.admit(True)
    c.start -= 40
    assert not c.admit(False) and c.wait(120) < 3


def test_a_search_ends_on_time_and_can_be_continued():
    quick, slow = Fake("quick"), Fake("slow", delay=60)
    e, r, took, titles = run([quick, slow], limit=4)
    assert took < 6 and "quick x" in titles and r.finished
    assert "slow on username:jdoe42" in e._missed and "journal" in r.meta
    assert any("limit was reached" in f.value for f in r.findings.values())
    slow.delay = 0
    _, r, _, titles = run([quick, slow], report=r, resume=True)
    assert quick.ran == ["jdoe42"] and "slow x" in titles and "journal" not in r.meta


def test_a_search_that_finishes_early_is_complete():
    e, r, took, _ = run([Fake("a"), Fake("b", "late")], limit=60)
    assert took < 5 and "journal" not in r.meta and not e._missed


def test_with_a_limit_slow_sources_do_not_hold_back_the_next_stage():
    sources = lambda: [Fake("quick"), Fake("slow", delay=60), Fake("enrich", "enrich"), Fake("late", "late")]
    assert {"enrich x", "late x"} <= run(sources(), limit=6)[3]


def test_a_source_that_started_early_looks_again_at_what_the_slow_one_found():
    enrich = Fake("enrich", "enrich")
    run([Fake("slow", delay=3), enrich], limit=10)
    assert len(enrich.ran) == 2 and "slow x" not in enrich.saw[0] and "slow x" in enrich.saw[1]
    enrich = Fake("enrich", "enrich")
    run([Fake("slow", delay=3, finds=()), enrich], limit=10)
    assert len(enrich.ran) == 1                          # nothing new: not asked twice


def test_without_a_limit_stages_wait():
    enrich = Fake("enrich", "enrich")
    run([Fake("slow", delay=3), enrich])
    assert len(enrich.ran) == 1 and "slow x" in enrich.saw[0]


@pytest.mark.parametrize("on", [True, False])
def test_a_source_is_asked_again_when_a_fact_it_used_becomes_known(on):
    asks = Fake("asks", needs="email")
    tell = [Fake(n, delay=1, pivots=[Entity("email", "j@corp.example")]) for n in ("github", "gitlab")]
    other = Fake("other", needs="phone")
    titles = run([asks, other, *tell], investigate=on)[3]
    assert ("asks about j@corp.example" in titles) is on
    assert len(asks.ran) == (2 if on else 1) and len(other.ran) == 1


def test_asking_again_ends_when_nothing_changes():
    asks = Fake("asks", needs="email")
    run([asks, Fake("github")])
    assert len(asks.ran) == 1


def test_extending_a_stopped_case_does_not_finish_it():
    quick, slow = Fake("quick"), Fake("slow", delay=60)
    _, r, _, _ = run([quick, slow], limit=4)
    extra = Entity("username", "other_one")
    e = Engine(Config({}), SearchOptions(depth=0, include={"quick"}), sources=[quick, slow])
    asyncio.run(e.run([extra], report=r, via="manual pivot"))
    assert "journal" in r.meta and r.meta["journal"]["options"]["include"] is None


def test_handles_take_turns_and_cut_ones_are_completed(monkeypatch, tmp_path):
    from panoptes.planner import Clock as C
    from panoptes.sources import accounts
    from panoptes.sources.sitedb import Probe, Rule, Site

    monkeypatch.setattr(accounts, "load_stats", lambda: {})
    monkeypatch.setattr(accounts, "save_stats", lambda s: None)
    monkeypatch.setattr(C, "turn", lambda self: 1.0)
    import panoptes.sources.accounts as acc
    sites = [type("S", (), {"key": f"s{i}", "rules": [type("R", (), {"db": "d", "applies_to": lambda s, u: True})()]})()
             for i in range(60)]
    checks = []

    class Acc(accounts.AccountsSource):
        async def _catalog(self, ctx):
            return sites

        async def _check_site(self, ctx, site, rules, username, timeout=None, fetch=None):
            checks.append((username, site.key))
            await asyncio.sleep(0.5)
            return site, None, False
    monkeypatch.setattr(acc, "likelihood", lambda s, st: 0)
    monkeypatch.setattr(acc, "_effective", lambda u, r: u)
    monkeypatch.setattr(acc, "_walled", lambda c, r: False)
    e = Engine(Config({}), SearchOptions(time_limit=60, depth=0, concurrency=8, correlate=False), sources=[Acc()])
    people = [Entity("username", f"handle{i}x") for i in range(3)]
    asyncio.run(e.run(people))
    for p in people:
        assert {k for u, k in checks if u == p.value} == {s.key for s in sites}, p
    assert len(checks) > 180 and not e._missed           # some were cut short and started over


def test_a_handle_stopped_for_another_is_noted_even_if_nobody_waits_afterwards(monkeypatch):
    from panoptes.sources import accounts

    monkeypatch.setattr(accounts, "load_stats", lambda: {})
    monkeypatch.setattr(accounts, "save_stats", lambda s: None)
    monkeypatch.setattr(accounts, "likelihood", lambda s, st: 0)
    monkeypatch.setattr(accounts, "_effective", lambda u, r: u)
    monkeypatch.setattr(accounts, "_walled", lambda c, r: False)
    rule = type("R", (), {"db": "d", "applies_to": lambda s, u: True})()
    sites = [type("S", (), {"key": f"s{i}", "rules": [rule]})() for i in range(30)]

    class Acc(accounts.AccountsSource):
        async def _catalog(self, ctx):
            return sites

        async def _check_site(self, ctx, site, rules, username, timeout=None, fetch=None):
            return site, None, False
    answers = iter([False] * 5 + [True])                # somebody waits for one moment only
    ctx = type("Ctx", (), {"options": SearchOptions(), "report": None, "shared": {}, "partial": set(), "log": lambda *a: None,
                           "progress": lambda *a: None, "lock": lambda self, k: asyncio.Lock()})()

    async def go():
        return [f async for f in Acc()._search(Entity("username", "testhandle"), ctx, lambda: next(answers, False))]
    asyncio.run(go())
    assert ctx.partial == {("accounts", "username:testhandle")}
