import asyncio
from types import SimpleNamespace

from panoptes import browser
from panoptes.models import Entity
from panoptes.sources.base import current_run


def test_the_subject_gets_a_tab_first_and_nobody_is_left_out():
    async def go():
        q, order = browser.TabQueue(1), []
        await q.acquire()

        async def one(name, rank):
            await q.acquire(rank)
            order.append(name)
            q.release()
        jobs = []
        for name, rank in (("company", 3), ("relative", 2), ("subject", 0), ("subject again", 0)):
            jobs.append(asyncio.ensure_future(one(name, rank)))
            await asyncio.sleep(0)
        q.release()
        await asyncio.gather(*jobs)
        assert order == ["subject", "subject again", "relative", "company"] and q.free == 1
    asyncio.run(go())


def test_giving_up_never_loses_a_tab():
    async def go():
        b = browser.Browser(None, 1, SimpleNamespace(touch=lambda: None))

        async def use():
            async with b._slot():
                await asyncio.sleep(0)
        for steps in range(8):                       # cancelled at every point of the wait
            await b.slots.acquire()
            job = asyncio.ensure_future(use())
            await asyncio.sleep(0.001)
            b.slots.release()
            for _ in range(steps):
                await asyncio.sleep(0)
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)
            assert b.slots.free == 1, steps
    asyncio.run(go())


def test_rank_and_tab_count(monkeypatch):
    me, kin, firm = Entity("name", "Jana Testova"), Entity("name", "Petr Testov"), Entity("company", "Testova s.r.o.")
    report = SimpleNamespace(entities={e.key(): (e, d, None) for e, d in ((me, 0), (kin, 1), (firm, 1))})
    b = browser.Browser(None, 1, SimpleNamespace(report=report))
    got = []
    for e in (me, kin, firm):
        token = current_run.set(("web-search", str(e)))
        got.append(b._rank())
        current_run.reset(token)
    assert got == [0, 2, 3]
    monkeypatch.setattr(browser.os, "cpu_count", lambda: 16)
    monkeypatch.setattr(browser, "free_memory", lambda: 16 * 2 ** 30)
    assert (browser.tabs_for("light"), browser.tabs_for("balanced")) == (1, 6)
    monkeypatch.setattr(browser, "free_memory", lambda: 2 * 2 ** 30)
    assert browser.tabs_for("balanced") == 3
