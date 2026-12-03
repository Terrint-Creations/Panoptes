"""Case storage and its import, the identifier index, resuming, the web cache and the evidence vault."""
import asyncio
import json
import sqlite3

import httpx
import pytest

from panoptes import engine as engine_mod
from panoptes import storage, webcache
from panoptes.config import Config
from panoptes.engine import Engine
from panoptes.models import Entity, Finding, Report
from panoptes.sources.base import SearchOptions, Source, options_from

U = Entity("username", "jdoe42")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "DB", tmp_path / "memory.db")
    monkeypatch.setattr(storage, "LEGACY", tmp_path / "cases.db")
    monkeypatch.setattr(storage, "_legacy_seen", None)
    monkeypatch.setattr(webcache, "CACHE_DIR", tmp_path / "cache")
    return tmp_path


def report(*findings, target=U):
    r = Report(targets=[target])
    r.entities[target.key()] = (target, 0, None)
    for f in findings:
        r.add(f)
    return r


def account(target=U, site="x"):
    url = f"https://{site}.example/{target.value}"
    return Finding("account", site, url, "accounts", target, 0.9, url)


def mail(value, target=U, conf=0.9):
    return Finding("email", "Email", value, "github", target, conf, pivots=[Entity("email", value)])


def same(a, b):
    return json.dumps(a.to_dict(), sort_keys=True, default=str) == json.dumps(b.to_dict(), sort_keys=True, default=str)


def legacy(path, *cases):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE IF NOT EXISTS cases (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, targets TEXT, notes TEXT, "
              "created REAL, findings INTEGER, report TEXT)")
    for cid, text in cases:
        c.execute("INSERT INTO cases VALUES (?, 'old', '[]', 'n', 5.0, 1, ?)", (cid, text))
    c.commit()
    c.close()


def test_round_trip_update_and_delete():
    r = report(account(), mail("j@corp.example"))
    cid = storage.save_case(r)
    assert same(storage.load_case(cid), r) and storage.list_cases()[0]["findings"] == 2
    r.add(mail("k@corp.example"))
    assert storage.update_case(cid, r) and same(storage.load_case(cid), r)
    assert storage.delete_case(cid) and storage.load_case(cid) is None and not storage.update_case(cid, r)
    assert storage.find("email", "k@corp.example") == [] and storage.stats()["findings"] == 0


def test_old_cases_are_imported_once_and_the_old_file_is_kept(home):
    r = report(account())
    text = json.dumps(r.to_dict())
    legacy(home / "cases.db", (7, text), (9, "broken"))
    before = (home / "cases.db").read_bytes()
    assert [c["id"] for c in storage.list_cases()] == [7] and same(storage.load_case(7), r)
    assert (home / "cases.db").read_bytes() == before
    new = storage.save_case(r)
    assert new > 7
    legacy(home / "cases.db", (new, text))                 # an older Panoptes saved another case meanwhile
    ids = [c["id"] for c in storage.list_cases()]
    assert len(ids) == len(set(ids)) == 3
    storage.delete_case(7)
    assert sorted(i for (i,) in sqlite3.connect(home / "cases.db").execute("SELECT id FROM cases")) == sorted([new, 9])
    storage._legacy_seen = None
    assert 7 not in [c["id"] for c in storage.list_cases()]           # a deleted case doesn't come back


def test_identifiers_find_and_link_cases():
    a = storage.save_case(report(account(), mail("j@corp.example")))
    other = Entity("username", "someone_else")
    r = report(account(other, "y"), mail("J@corp.example", other), mail("maybe@corp.example", other, 0.3), target=other)
    b = storage.save_case(r)
    assert {x["case"] for x in storage.find("email", "j@CORP.example")} == {a, b}
    assert storage.find("page", "https://www.x.example/jdoe42/")[0]["case"] == a
    assert [(x["case"], x["kind"]) for x in storage.linked(r, b)] == [(a, "email")]
    assert storage.linked(report(mail("j@corp.example")), None)[0]["case"] == b     # same subject (a) is no link
    assert storage.identifier("phone", "+354 555 1234") == storage.identifier("phone", "00354-5551234")


class Steps(Source):
    """Three sources' worth of work: `fail` breaks the second one."""
    kinds = ("username",)
    calls: list = []

    def __init__(self, name, fail=False):
        self.name, self.fail = name, fail

    async def search(self, entity, ctx):
        Steps.calls.append((self.name, entity.value))
        if self.fail:
            raise RuntimeError("down")
        yield Finding("profile", f"{self.name} fact", self.name, self.name, entity, 0.9)
        if self.name == "one" and entity.value == "jdoe42":
            yield Finding("profile", "Link", "other_handle9", self.name, entity, 0.95, pivots=[Entity("username", "other_handle9")])


def test_a_stopped_search_continues_where_it_was():
    Steps.calls = []

    class Hang(Steps):
        async def search(self, entity, ctx):
            Steps.calls.append((self.name, entity.value))
            await asyncio.sleep(60)
            yield

    async def stopped():
        e = Engine(Config({}), SearchOptions(depth=1), sources=[Steps("one"), Hang("slow"), Steps("bad", True)])
        e.autosave = True
        task = asyncio.ensure_future(e.run([U]))
        await asyncio.sleep(1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await e.wrap_up(1)
        return e.save()
    cid = asyncio.run(stopped())
    case = storage.load_case(cid)
    assert storage.list_cases()[0]["open"] and ["one", "username:jdoe42"] in case.meta["journal"]["done"]
    Steps.calls = []
    e = Engine(Config({}), options_from(case.meta["journal"]["options"]), sources=[Steps("one"), Steps("slow"), Steps("bad")])
    e.autosave, e.case_id = True, cid
    asyncio.run(e.run(list(case.targets), report=case, resume=True))
    assert e.save() == cid and not storage.list_cases()[0]["open"] and "journal" not in storage.load_case(cid).meta
    assert ("one", "jdoe42") not in Steps.calls                      # done before
    assert {("slow", "jdoe42"), ("bad", "jdoe42"), ("one", "other_handle9")} <= set(Steps.calls)
    assert {"one fact", "slow fact", "bad fact"} <= {f.title for f in storage.load_case(cid).findings.values()}


def test_a_running_search_is_saved(monkeypatch):
    monkeypatch.setattr(engine_mod, "AUTOSAVE", 0.2)

    class Slow(Steps):
        async def search(self, entity, ctx):
            yield Finding("profile", "fact", "v", self.name, entity, 0.9)
            await asyncio.sleep(1)
            assert storage.list_cases()[0]["open"]                    # what a crash would leave behind

    e = Engine(Config({}), SearchOptions(depth=0), sources=[Slow("s")])
    e.autosave = True
    r = asyncio.run(e.run([U]))
    e.save()
    assert not r.errors and len(storage.list_cases()) == 1


# ---- web cache and vault
class Page(Source):
    name, kinds = "page", ("username",)
    kw: dict = {}

    async def search(self, entity, ctx):
        r = await ctx.get(f"https://x.example/{entity.value}", **self.kw)
        yield Finding("account", "X", str(r.url), "page", entity, 0.9, str(r.url), data={"body": r.text, "redirected": bool(r.history)})


def searched(monkeypatch, handler, config=None, options=None, autosave=True, kw=None):
    sent = []

    def answer(request):
        sent.append(request)
        return handler(request)
    monkeypatch.setattr(engine_mod, "make_client", lambda c, o: httpx.AsyncClient(transport=httpx.MockTransport(answer),
                                                                                  follow_redirects=True))
    e = Engine(Config(config or {}), options or SearchOptions(depth=0), sources=[Page()])
    e.autosave = autosave
    Page.kw = kw or {}
    r = asyncio.run(e.run([U]))
    e.save() if autosave else None
    return len(sent), next(f for f in r.findings.values() if f.category == "account"), e


def html(text, status=200, **headers):
    return lambda req: httpx.Response(status, html=text, headers=headers)


def test_the_second_search_reuses_the_page_and_recheck_does_not(monkeypatch):
    n, f, _ = searched(monkeypatch, html("<p>one é</p>", **{"set-cookie": "sid=1"}))
    assert n == 1
    n, g, _ = searched(monkeypatch, html("two"))
    assert n == 0 and g.data["body"] == f.data["body"] and g.data["capture"]["sha256"] == f.data["capture"]["sha256"]
    n, g, _ = searched(monkeypatch, html("two"), options=SearchOptions(depth=0, cache="refresh"))
    assert n == 1 and g.data["body"] == "two"
    assert searched(monkeypatch, html("three"), config={"web_cache": "off"})[0] == 1
    assert "capture" not in searched(monkeypatch, html("t"), config={"evidence_vault": "off"})[1].data


def test_redirects_look_the_same_from_the_cache(monkeypatch):
    def moved(req):
        return httpx.Response(302, headers={"location": "/home"}) if req.url.path != "/home" else httpx.Response(200, html="h")
    a = searched(monkeypatch, moved)[1]
    n, b, _ = searched(monkeypatch, moved)
    assert n == 0 and a.url == b.url and b.data["redirected"]


@pytest.mark.parametrize("kw, config, status", [
    ({"headers": {"Authorization": "x"}}, {}, 200), ({"headers": {"Cookie": "a=b"}}, {}, 200),
    ({"params": {"key": "s3cret key"}}, {"serpapi_key": "s3cret key"}, 200), ({}, {}, 429), ({}, {}, 503), ({}, {}, 403)])
def test_private_and_failed_requests_are_never_stored(monkeypatch, kw, config, status, home):
    for _ in range(2):
        n, f, _ = searched(monkeypatch, html("private", status), config=config, kw=kw)
        assert n == 1 and "capture" not in f.data


def test_an_unsaved_search_leaves_nothing(monkeypatch, home):
    n, f, _ = searched(monkeypatch, html("x"), autosave=False)
    assert "capture" not in f.data and not list(home.rglob("*.db"))


def test_captures_are_verified_and_go_with_their_last_case(monkeypatch):
    _, f, e = searched(monkeypatch, html("evidence"))
    sha, cid = f.data["capture"]["sha256"], e.case_id
    case = storage.load_case(cid)
    assert storage.get_blob(sha) == b"evidence" and [x["state"] for x in storage.verify_captures(case)] == ["ok"]
    second = storage.save_case(case)
    storage.delete_case(cid)
    assert storage.get_blob(sha)
    c = sqlite3.connect(storage.DB)
    import zlib
    c.execute("UPDATE blobs SET data = ?", (zlib.compress(b"tampered"),))
    c.commit()
    c.close()
    assert [x["state"] for x in storage.verify_captures(case)] == ["altered"]
    storage.delete_case(second)
    assert storage.get_blob(sha) is None and [x["state"] for x in storage.verify_captures(case)] == ["missing"]


def test_the_cache_stays_small(tmp_path, monkeypatch):
    monkeypatch.setattr(webcache, "MAX_TOTAL", 4000)
    cache = webcache.WebCache(Config({}), tmp_path / "c.db")
    import os
    for i in range(20):
        cache.put(str(i), httpx.Response(200, content=os.urandom(500), request=httpx.Request("GET", f"https://x.example/{i}")))
        cache.pending[str(i)] = (cache.pending[str(i)][0] + i / 1000, *cache.pending[str(i)][1:])
    cache.flush()
    cache.prune()
    assert 3 <= cache.db.execute("SELECT COUNT(*) FROM pages").fetchone()[0] <= 8 and cache.get("19") and not cache.get("0")
    cache.close()


def test_extending_a_case_searches_the_target_again_but_not_the_rest():
    Steps.calls = []
    r = asyncio.run(Engine(Config({}), SearchOptions(depth=1), sources=[Steps("one")]).run([U]))
    assert {v for _, v in Steps.calls} == {"jdoe42", "other_handle9"}
    Steps.calls = []
    e = Engine(Config({}), SearchOptions(depth=0), sources=[Steps("one")])
    asyncio.run(e.run([U], report=r, via="manual pivot"))
    assert Steps.calls == [("one", "jdoe42")] and ("one", "username:other_handle9") in e._done


def test_dead_hosts_are_remembered_unless_the_connection_is_the_problem(tmp_path):
    def after(answered):
        cache = webcache.WebCache(Config({}), tmp_path / f"d{answered}.db")
        cache.answered, cache.refused = {f"h{i}" for i in range(answered)}, {"gone.example", "h0"}
        cache.close()
        return webcache.WebCache(Config({}), tmp_path / f"d{answered}.db").dead
    assert after(10) == {"gone.example"} and after(1) == set()


def test_a_dead_host_is_not_asked_again(monkeypatch):
    class Gone(Page):
        async def search(self, entity, ctx):
            ctx.cache.dead.add("x.example")
            with pytest.raises(httpx.ConnectError):
                await ctx.get("https://x.example/a")
            yield Finding("account", "X", "https://x.example/a", "page", entity, 0.9)
    monkeypatch.setitem(globals(), "Page", Gone)
    assert searched(monkeypatch, html("x"))[0] == 0
