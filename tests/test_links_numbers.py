"""Links, tracking IDs, ID numbers, race results, the trademark register and the account scanner. Invented people only."""
import asyncio
import json

import httpx
import pytest

from panoptes import bulk
from panoptes.detect import parse_all, parse_target
from panoptes.models import KINDS, Entity
from panoptes.sources import SOURCES, get_source
from panoptes.sources.idnumbers import readings, valid_iban
from panoptes.sources.links import author_of, moments, page_facts, tracker_findings


class Ctx:
    """Answers from a dictionary: url part -> text, JSON or (status, text)."""
    knowledge = report = clock = None

    def __init__(self, pages=None):
        self.pages, self.asked, self.logs, self.locks = pages or {}, [], [], {}
        self.options = {}

    async def get(self, url, **kw):
        self.asked.append((url, kw))
        hit = next((v for k, v in self.pages.items() if k in url), (404, ""))
        status, body = hit if isinstance(hit, tuple) else (200, hit)
        data = {"json": body} if isinstance(body, (dict, list)) else {"content": body if isinstance(body, bytes) else body.encode()}
        return httpx.Response(status, request=httpx.Request("GET", url), **data)

    post = get

    def lock(self, name):
        return self.locks.setdefault(name, asyncio.Lock())

    def log(self, *a):
        self.logs.append(a)

    def progress(self, *a):
        pass

    touch = progress


def run(source, kind, value, ctx):
    async def go():
        return [f async for f in get_source(source).search(Entity(kind, value), ctx)]
    return asyncio.run(go())


# ------------------------------------------------------------------------------------------------ what was typed
@pytest.mark.parametrize("typed, kind, value", [
    ("https://x.com/jdoe_test/status/20", "link", "https://x.com/jdoe_test/status/20"),
    ("x.com/jdoe_test/status/20", "link", "https://x.com/jdoe_test/status/20"),
    ("discord.gg/testinvite", "link", "https://discord.gg/testinvite"),
    ("https://example.com/about/us", "link", "https://example.com/about/us"),
    ("https://example.com/", "domain", "example.com"),
    ("github.com/jdoe-test", "username", "jdoe-test"),
    ("https://example.com/a.jpg", "file", "https://example.com/a.jpg"),
    ("ca-pub-1234567890123456", "tracker", "ca-pub-1234567890123456"),
    ("G-AB12CD34EF", "tracker", "G-AB12CD34EF"),
    ("G-STRING1", "username", "G-STRING1"),
    ("GB29 NWBK 6016 1331 9268 19", "iban", "GB29NWBK60161331926819"),
    ("010130-3019", "id-number", "010130-3019"),
    ("kt: 0101303019", "id-number", "0101303019"),
    ("202-555-0143", "phone", "202-555-0143"),
    ("+354 555 1234", "phone", "+354 555 1234"),
    ("jdoe/x", "username", "jdoe/x"),
    ("name: Prófa Dæmisdóttir", "name", "Prófa Dæmisdóttir"),
    ("username:jdoe_test", "username", "jdoe_test"),
    ("email: jdoe@example.com", "email", "jdoe@example.com"),
    ("website: https://example.com/", "domain", "example.com"),
])
def test_what_was_typed(typed, kind, value):
    assert parse_target(typed) == Entity(kind, value)
    assert parse_target(typed) in parse_all(typed)


def test_a_description_stays_a_description():
    assert parse_target("name: Prófa, town: Bergen, climbs").kind == "clues"


def test_a_warning_is_given_once():
    from panoptes.config import Config
    from panoptes.sources.base import Context, SearchOptions
    said = []

    class Events:
        def on_log(self, level, message):
            said.append(message)
    ctx = Context(None, Config(), SearchOptions(), Events())
    for _ in range(3):
        ctx.log("site.test answered 'too many requests'", "warning")
    ctx.log("a", "info"), ctx.log("a", "info")
    assert len(said) == 3


def test_every_kind_has_a_source_a_field_and_a_colour():
    from panoptes.gui.graph import ALL_CATS, COLORS
    from panoptes.health import OWN_PROBES, PROBES
    for kind in ("link", "tracker", "iban", "id-number"):
        assert kind in KINDS and kind in PROBES and kind in COLORS and kind not in ALL_CATS
        assert any(kind in s.kinds for s in SOURCES)
    assert "is-races" in OWN_PROBES


# ------------------------------------------------------------------------------------------------ links
@pytest.mark.parametrize("url, what, when", [
    ("https://x.com/a/status/1541057328923951104", "Posted on X", "2022-06-26"),
    ("https://www.tiktok.com/@a/video/7000000000000000000", "Posted on TikTok", "2021-08-24"),
    ("https://www.linkedin.com/posts/a-b_c-activity-7000000000000000000-abcd", "Posted on LinkedIn", "2022-11-20"),
    ("https://mastodon.example/@a/109348684320123456", "Posted on Mastodon", "2022-11-15"),
    ("https://example.com/f/018bcfe5-6800-7000-8000-000000000000", "ID in the link created", "2023-11-14"),
])
def test_ids_tell_the_time(url, what, when):
    assert [(w, t.date().isoformat()) for w, t in moments(url)] == [(what, when)]


def test_ids_that_are_no_time():
    assert moments("https://x.com/jack/status/20") == []
    assert moments("https://example.com/article/12345") == []
    assert moments("https://www.instagram.com/p/ÞÞÞÞÞÞÞÞÞÞÞ/") == []


def test_author_of_a_link():
    assert author_of("https://x.com/test_acc/status/123") == ("test_acc", "https://x.com/test_acc")
    assert author_of("https://mastodon.example/@tester/109348684320123456") == ("tester", "https://mastodon.example/@tester")
    assert author_of("https://www.instagram.com/p/ABCDEFGHIJK/") is None
    assert author_of("https://x.com/i/status/123") is None


def test_page_facts():
    page = ('<title>x</title><meta content="Rock &amp; roll" property="og:title"><script type="application/ld+json">'
            + json.dumps({"@graph": [{"author": {"name": "Prófa Dæmisdóttir"}, "datePublished": "2024-05-01"}]}) + "</script>")
    d = page_facts(page)
    assert (d["title"], d["author"], d["published"]) == ("Rock & roll", "Prófa Dæmisdóttir", "2024-05-01")


def test_a_page_gives_author_email_and_tracker(monkeypatch):
    from panoptes.sources import archives, sitedb

    async def none(*a, **k):
        return None
    monkeypatch.setattr(archives, "first_snapshot", none)
    monkeypatch.setattr(sitedb, "platform_hosts", lambda: set())
    page = '<meta name="author" content="Prófa Dæmisdóttir"><p>write to prof@demo-site.test</p><script>"ca-pub-1234567890123456"</script>'
    ctx = Ctx({"demo-site.test": page})
    found = run("link-reader", "link", "https://demo-site.test/post/1?utm_campaign=spring", ctx)
    pivots = {str(p) for f in found for p in f.pivots}
    assert {"name:Prófa Dæmisdóttir", "domain:demo-site.test"} <= pivots
    assert any(p.startswith("tracker:") and "1234567890123456" in p for p in pivots)
    assert any(f.title == "In the link: campaign" and f.value == "spring" for f in found)


def test_tracker_findings_lead_on():
    found = tracker_findings("gtag('config', 'UA-1234567-1')", Entity("domain", "demo.test"), "website", "https://demo.test")
    assert found and found[0].title.startswith("Tracking ID:") and found[0].pivots[0].kind == "tracker"


# ------------------------------------------------------------------------------------------------ who is paid for the ads
SELLERS = json.dumps({"sellers": [
    {"seller_id": "pub-1234567890123456", "name": "Prófa Dæmisdóttir", "domain": "www.demo-site.test", "seller_type": "PUBLISHER"},
    {"seller_id": "pub-2222222222222222", "name": "Dæmi ehf", "domain": "daemi.test"},
    {"seller_id": "pub-3333333333333333", "is_confidential": True}]}).encode()


def test_ad_accounts(tmp_path, monkeypatch):
    monkeypatch.setattr(bulk, "CACHE_DIR", tmp_path)
    ctx = Ctx({"sellers.json": SELLERS, "analyticslookup": "one.test,x\ntwo.test,x\n"})
    found = run("ad-accounts", "tracker", "ca-pub-1234567890123456", ctx)
    assert [f.value for f in found] == ["Prófa Dæmisdóttir", "demo-site.test", "one.test", "two.test"]
    assert found[0].pivots == [Entity("name", "Prófa Dæmisdóttir")]
    assert [f.value for f in run("ad-accounts", "name", "Prófa Dæmisdóttir", ctx)] == ["demo-site.test"]
    assert [f.value for f in run("ad-accounts", "company", "Dæmi ehf", ctx)] == ["daemi.test"]
    assert run("ad-accounts", "domain", "daemi.test", ctx)[0].pivots == [Entity("company", "Dæmi ehf")]
    assert sum("sellers.json" in u for u, _ in ctx.asked) == 1           # fetched once


def test_an_agencys_id_is_listed_but_not_followed(tmp_path, monkeypatch):
    monkeypatch.setattr(bulk, "CACHE_DIR", tmp_path)
    ctx = Ctx({"analyticslookup": "\n".join(f"site{i}.test,x" for i in range(40))})
    found = run("ad-accounts", "tracker", "UA-1234567-1", ctx)
    assert len(found) == 40 and not any(f.pivots for f in found)


# ------------------------------------------------------------------------------------------------ ID and account numbers
def test_id_numbers():
    def said(n):
        return {(x["country"], x["born"], x["sex"]) for x in readings(n) if x["checked"]}
    assert said("010130-3019") == {("IS", "1930-01-01", "")}
    assert said("811218-9876") == {("SE", "1981-12-18", "male")}
    assert said("131052-308T") == {("FI", "1952-10-13", "female")}
    assert ("PL", "1944-05-14", "male") in said("44051401359")
    assert said("010130-3018") == set()                                  # a typing mistake


def test_id_numbers_stay_on_this_computer():
    ctx = Ctx()
    found = run("id-numbers", "id-number", "010130-3019", ctx)
    assert any(f.value == "1930-01-01" for f in found) and not ctx.asked
    for s in SOURCES:
        assert "id-number" not in s.kinds or s.name == "id-numbers"
        assert "iban" not in s.kinds or s.name == "id-numbers"


def test_iban():
    assert valid_iban("GB29 NWBK 6016 1331 9268 19") and not valid_iban("GB29 NWBK 6016 1331 9268 18")
    found = run("id-numbers", "iban", "GB29NWBK60161331926819", Ctx())
    assert found[0].value == "NatWest, Britain"
    # the example from the Icelandic banks' own description of the format
    found = run("id-numbers", "iban", "IS140159260076545510730339", Ctx())
    assert found[0].value == "Landsbankinn, Iceland" and found[1].pivots == [Entity("id-number", "551073-0339")]


# ------------------------------------------------------------------------------------------------ Icelandic races
FRONT = '<title>TÍMATAKA: Prófhlaup</title><a href="/profhlaup2024/">x</a> 04.05.2024 <a href="urslit/?race=1&amp;cat=overall">a</a><a href="urslit/?race=1&amp;cat=m">b</a>'
LIST = ("<h2>10 km</h2><table><tr><th>Rank</th><th>Name</th><th>Year</th><th>Club</th><th>Time</th></tr>"
        "<tr><td>1</td><td>Dæmi Prófsson</td><td>1990</td><td>Prófklúbbur</td><td>35:00</td></tr>"
        "<tr><td>2</td><td>Dæmi Tilbúinn Prófsson</td><td>1971</td><td></td><td>36:00</td></tr></table>")


def test_race_pages_old_and_new():
    old = ("<table><tr><th>#</th><th>Nafn</th><th>Age</th><th>Final</th></tr><tr><td>1</td><td>Dæmi Prófsson</td><td>24</td><td>40:00</td></tr></table>")
    assert bulk.race_rows(LIST)[0] == ("1", "Dæmi Prófsson", "1990", "Prófklúbbur", "35:00")
    assert bulk.race_rows(old, "2014") == [("1", "Dæmi Prófsson", "1990", "", "40:00")]
    team = "<table><tr><th>Rank</th><th>Members</th><th>Time</th></tr><tr><td>1</td><td>Dæmi Prófsson<br>Prófa Dæmisdóttir</td><td>1:00</td></tr></table>"
    assert [r[1] for r in bulk.race_rows(team)] == ["Dæmi Prófsson", "Prófa Dæmisdóttir"]
    assert bulk._race_pages('<a href="?race=1">x</a><a href="?race=2&cat=m">x</a><a href="?race=2&cat=m&age_from=1">x</a>') == [
        ["?race=1&cat=overall"], ["?race=2&cat=m"]]


def test_race_results_by_name(tmp_path, monkeypatch):
    monkeypatch.setattr(bulk, "RACES", tmp_path / "races.db")
    home = '<a href="https://timataka.net/profhlaup2024/">Prófhlaup</a>'
    ctx = Ctx({"urslit": LIST, "profhlaup2024": FRONT, "timataka.net": home})
    found = run("is-races", "name", "Dæmi Prófsson", ctx)
    lines = [f for f in found if f.title == "Race results (Iceland)"]
    assert lines[0].value == "Dæmi Prófsson · born 1990 · Prófklúbbur · Prófhlaup, 2024-05-04"
    assert len(lines) == 2                                                # both namesakes, one line each
    years = [f for f in found if f.title.startswith("Birth year")]
    assert {f.value for f in years} == {"1990", "1971"} and all(f.confidence < 0.4 for f in years)      # too open to vote
    other = run("is-races", "name", "Dæmi Annar Prófsson", ctx)
    assert all("Tilbúinn" not in f.value for f in other)                  # another middle name is another person


def test_ages_counted_a_year_off_are_put_right(tmp_path):
    index = bulk.RaceIndex(tmp_path / "r.db")
    people = [(f"Prófmaður Númer {i:02d}son", 1960 + i) for i in range(12)]
    index.store("new", "Nýtt", "2024-05-04", [("", "1", n, str(y), "", "") for n, y in people])
    index.store("old", "Gamalt", "2015", [("", "1", n, str(y + 1), "", "") for n, y in people])
    assert index.settle() == 1 and index.settle() == 0
    assert {r["born"] for r in index.named("Prófmaður 03son")} == {"1963"}
    index.close()


# ------------------------------------------------------------------------------------------------ trademarks and patents
def test_trademark_owner_and_birth_date():
    mark = {"titleUnchanged": "PRÓFMERKI", "identifier": "V0000001", "applicationDate": "2020-01-02T00:00:00", "detailStatus": "Skráð",
            "owner": [{"ownerName": "PRÓFSSON, Dæmi", "ownerSsn": "0101303019"}]}
    ctx = Ctx({"searchtrademarkowner": ["PRÓFSSON, Dæmi", "Allt Annar Maður"], "searchtrademarks": {"results": [{"document": mark}]},
               "searchpatentowner": [], "searchpatentinventor": [], "searchdesignowner": []})
    found = run("is-intellectual-property", "name", "Dæmi Prófsson", ctx)
    assert [f.value for f in found] == ["PRÓFMERKI · V0000001 · filed 2020-01-02 · Skráð", "1930-01-01"]
    assert "0101303019" not in json.dumps([f.data for f in found])


# ------------------------------------------------------------------------------------------------ user-scanner
def test_account_scanner_leaves_out_what_it_must():
    pytest.importorskip("user_scanner")
    from importlib.util import find_spec
    from pathlib import Path

    from panoptes.sources import userscan
    home = Path(next(iter(find_spec("user_scanner").submodule_search_locations)))
    for kind, folder in (("user", "user_scan"), ("email", "email_scan")):
        assert len(userscan.modules(kind)) > 40
        for m in userscan.modules(kind):
            text = (home / folder / f"{m}.py").read_text(encoding="utf8")
            assert "impersonate" not in text and "curl_cffi" not in text
    assert {"profile-scan", "email-scan"} <= {s.name for s in SOURCES}
