"""A username is the subject's when its page shows their whole name; how names are written in Iceland; the new places;
the Overview; tabs and the graph card. Every person here is made up."""
import asyncio
import json
import os

import pytest

from panoptes.knowledge import confirmed_handles, full_name_match
from panoptes.models import Entity, Finding, Report
from panoptes.names import declined, named_in, shortened, written_forms
from panoptes.sources import get_source, nordic
from panoptes.sources.accounts import _random_username
from panoptes.sources.base import extract_emails
from panoptes.sources.social_direct import name_conf
from test_more_places import Resp
from test_nordic import Ctx, run

NAME = Entity("name", "Hrafnkell Ari Prufuson")


def _report(*findings):
    r = Report(targets=[NAME])
    r.entities[NAME.key()] = (NAME, 0, None)
    for f in findings:
        r.add(f)
        if f.target.key() not in r.entities:
            r.entities[f.target.key()] = (f.target, 1, f"{NAME} → test")
    return r


def _account(handle, shown, site="GitHub", target=NAME, url=None):
    url = url or f"https://{site.lower()}.com/{handle}"
    return Finding("account", f"{site} (name match)", url, "name-directory", target, 0.5, url,
                   data={"handle": handle, "matched_name": shown, "display_name": shown})


def test_the_whole_name_is_rare_and_a_first_and_last_name_are_not():
    assert full_name_match("Hrafnkell Ari Prufuson", "Hrafnkell Ari Prufuson")
    assert full_name_match("Hrafnkell Ari Prufuson", "hrafnkell ari prufuson")
    assert not full_name_match("Hrafnkell Prufuson", "Hrafnkell Ari Prufuson")      # the middle name is what's rare
    assert not full_name_match("Hrafnkell Jón Prufuson", "Hrafnkell Ari Prufuson")  # another middle name: another man
    assert name_conf("Hrafnkell Ari Prufuson", "Hrafnkell Ari Prufuson") == 0.88


def test_a_page_with_the_whole_name_confirms_its_username():
    r = _report(_account("hrafnkellp", "Hrafnkell Ari Prufuson"), _account("hprufuson", "Hrafnkell Prufuson"))
    sure = confirmed_handles(r)
    assert Entity("username", "hrafnkellp").key() in sure
    assert Entity("username", "hprufuson").key() not in sure              # two names are shared by many


def test_your_verdict_and_the_pages_own_address_win():
    wrong = _account("hrafnkellp", "Hrafnkell Ari Prufuson")
    wrong.data["verdict"] = "wrong"
    assert not confirmed_handles(_report(wrong))
    # Facebook opens a page for a spelling that isn't the person's handle: it doesn't confirm that spelling
    guess = Entity("username", "hrafnkell.a.prufuson")
    page = Finding("profile", "Facebook name", "Hrafnkell Ari Prufuson", "facebook", guess, 0.85,
                   "https://www.facebook.com/hrafnkell.prufuson", data={"display_name": "Hrafnkell Ari Prufuson"})
    assert guess.key() not in confirmed_handles(_report(page))


def test_an_account_found_by_name_is_not_doubted_twice():
    from panoptes.profile import build_profile
    gh = _account("hrafnkellp", "Hrafnkell Ari Prufuson")
    gh.confidence = 0.88
    p = build_profile(_report(gh), final=True)
    item = next(i for s in p.sections for i in s.items if "github" in i.value)
    assert item.confidence >= 0.8, item.confidence


def test_icelandic_names_in_every_case():
    assert declined("Helgi Páll Prufuson") == ["Helga Pál Prufuson", "Helga Páli Prufusyni", "Helga Páls Prufusonar"]
    assert "Guðrúnar Önnu Dæmisdóttur" in declined("Guðrún Anna Dæmisdóttir")
    assert declined("Anna Smith") == []                                   # not an Icelandic name: nothing to decline
    assert shortened("Helgi Páll Prufuson") == ["Helgi P. Prufuson", "Helgi Prufuson"]
    assert named_in("Rætt var við Helga Páli Prufusyni í gær", "Helgi Páll Prufuson")
    assert not named_in("Rætt var við Helga Prufusyni", "Helgi Páll Prufuson")
    assert [x for x, _ in written_forms("Helgi Páll Prufuson", "IS")].count("Web mention (declined)") == 3


def test_a_decoy_is_shaped_like_the_handle():
    for handle in ("hrafnkell.ari.prufuson", "hr_ari", "averyveryverylonghandlename42"):
        decoy = _random_username(handle)
        assert len(decoy) >= len(handle) and decoy != handle
        assert [i for i, c in enumerate(handle) if c in "._-"] == [i for i, c in enumerate(decoy[:len(handle)]) if c in "._-"]


def test_error_reporting_keys_are_not_addresses():
    text = "9f057df6115a4bb488c08ea12a835e6e@o418887.ingest.sentry.io x 3c1b@error-tracking.example.com hrafnkell@prufa.is"
    assert extract_emails(text) == {"hrafnkell@prufa.is"}


@pytest.fixture(autouse=True)
def _fresh():
    nordic._PAGES.clear()


def test_icelandic_papers_keep_only_pages_that_name_the_person():
    post = lambda title, body: {"link": f"https://fri.is/{len(title)}", "title": {"rendered": title},
                                "content": {"rendered": body}, "date": "2025-05-01T10:00:00"}
    got, ctx = run("iceland-local", "Helgi Páll Prufuson", {
        "fri.is/wp-json": [post("Helgi Páll Prufuson Íslandsmeistari", "Helgi Páll Prufuson vann í gær."),
                           post("Úrslit helgarinnar", "Óskum Helga Páli Prufusyni til hamingju."),
                           post("Annað mót", "Jón Dæmisson vann.")]}, only="_on_papers", cc="IS")
    titles = sorted(f.title for f in got)
    assert len(got) == 2 and all("Icelandic athletics" in t for t in titles)
    assert any(q.get("search") == '"Helga Páli Prufusyni"' for _, q in ctx.asked)       # asked in every case
    assert max(f.confidence for f in got) == 0.65


def test_icelandic_licence_registers():
    got, _ = run("iceland-local", "Helgi Páll Prufuson", {"island.is/api/graphql": {"data": {
        "getLawyers": [{"name": "Helgi Páll Prufuson", "licenceType": "Héraðsdómslögmaður"},
                       {"name": "Jón Dæmisson", "licenceType": "Hæstaréttarlögmaður"}]}}}, only="_on_licences", cc="IS")
    assert [f.value for f in got] == ["Helgi Páll Prufuson - Héraðsdómslögmaður"]


def test_british_company_officers():
    search = {"items": [{"kind": "searchresults#officer", "title": "Hrafnkell PRUFUSON", "date_of_birth": "May 1980",
                         "address_snippet": "1 Test Street, London", "links": {"self": "/officers/abc/appointments"}},
                        {"kind": "searchresults#officer", "title": "Anna SMITH", "links": {"self": "/officers/x/appointments"}}]}
    appts = {"items": [{"appointed_to": {"company_name": "PRUFU LTD"}}]}
    got, _ = run("britain", "Hrafnkell Prufuson", {"/search/officers": Resp(search, text=json.dumps(search)),
                                                  "/officers/abc": Resp(appts, text=json.dumps(appts))}, only="_on_officers")
    values = {f.title: f.value for f in got}
    assert values["Companies House born"] == "May 1980" and values["Companies House companies"] == "PRUFU LTD"


def test_overview_shows_cards_pictures_and_everything_on_request():
    from panoptes.gui.overview import Overview
    from panoptes.profile import build_profile
    u = Entity("username", "hrafnkellp")
    fs = [Finding("account", f"Site{i}", f"https://site{i}.example/hrafnkellp", "t", u, 0.9,
                  f"https://site{i}.example/hrafnkellp", data={"avatar": f"https://img.example/{i}.png"}) for i in range(30)]
    r = _report(*fs)
    p = build_profile(r, final=True)
    page = Overview(lambda url, size: f"<img src='{url}'>", set()).page(p)
    assert "https://img.example/0.png" in page and "Show all" in page
    full = Overview(lambda url, size: "", {"accounts", "pictures"}).page(p)
    assert all(f"site{i}.example" in full for i in range(30))
    assert "#a371f7" in page                                              # given: purple


def test_tab_arrows_sit_at_each_end(qt):
    from PySide6.QtWidgets import QLabel
    from panoptes.gui.tabs import EdgeTabs
    t = EdgeTabs()
    for i in range(9):
        t.addTab(QLabel(str(i)), f"A long tab name {i}")
    t.resize(300, 200)
    t.show()
    qt.processEvents()
    assert t.back.isVisible() and t.back.x() == 0 and t.forth.geometry().right() == t.width() - 1
    t.setCurrentIndex(8)
    qt.processEvents()
    assert t._first > 0 and t.forth.isEnabled() is False


def test_graph_card_goes_to_its_item(qt):
    from PySide6.QtCore import QUrl
    from panoptes.gui.graph import GraphPanel
    g = GraphPanel(lambda kind: [])
    f = Finding("account", "Site", "https://site.example/hrafnkellp", "t", NAME, 0.9, "https://site.example/hrafnkellp",
                data={"website": "see https://blog.example/hrafnkell for more"})
    went, opened = [], []
    g.show_item.connect(went.append)
    g.open_url.connect(lambda u, w: opened.append(u))
    g._show_info({"finding": f, "entity": None, "id": "x", "group": "account", "label": "Site"})
    assert "https://blog.example/hrafnkell" in g.info.toHtml()               # links in the card can be followed
    g._card_link(QUrl("panoptes://item"))
    g._card_link(QUrl("https://blog.example/hrafnkell"))
    assert went == [f] and opened == ["https://blog.example/hrafnkell"]


@pytest.fixture(scope="module")
def qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def test_directory_own_address_is_not_the_persons():
    from panoptes.sources.whitepages import parse_entry
    page = "Anna Prufudóttir\nkennari\n555 1234\nKort\nAðalgata 8, 108 Reykjavík\nSækja appið"
    chrome = {"Aðalgata 8, 108 Reykjavík", "Sækja appið", "Kort"}
    assert parse_entry(page, "Anna Prufudóttir")["address"] == "Aðalgata 8, 108 Reykjavík"   # what went wrong before
    assert parse_entry(page, "Anna Prufudóttir", chrome)["address"] is None
    got = parse_entry(page, "Anna Prufudóttir", chrome, "Anna Prufudóttir\n\nTestgata 3, 220 Hafnarfirði")
    assert got["address"] == "Testgata 3, 220 Hafnarfirði" and got["phones"] == ["555 1234"]


def test_time_presets_choose_by_value():
    from types import SimpleNamespace as N
    from panoptes.planner import Clock, Costs
    c = Costs()
    c.table = {"fast|name": {"seconds": 3, "findings": 4, "hit": 0.8, "runs": 10},
               "slow|name": {"seconds": 200, "findings": 1, "hit": 0.5, "runs": 10},
               "rare|name": {"seconds": 40, "findings": 0.1, "hit": 0.02, "runs": 10}}
    srcs = [N(name=n) for n in ("slow", "rare", "new", "fast")]
    keep, drop = c.choose(srcs, "name", Clock(120))
    assert [s.name for s in keep] == ["fast", "new"] and {s.name for s, _ in drop} == {"slow", "rare"}
    keep, drop = c.choose(srcs, "name", Clock(35 * 60))
    assert {s.name for s in keep} == {"fast", "slow", "rare", "new"} and not drop


def test_kinship_from_names():
    from panoptes.names import kinship, patronym
    assert patronym("Haraldsson") == "haralds" and patronym("Jakobsdóttir") == "jakobs" and patronym("Smith") is None
    assert kinship("Anna Jakobsdóttir", "Jakob Þór Guðmundsson").startswith("possibly a parent")
    assert kinship("Anna Jakobsdóttir", "Birna Jakobsdóttir").startswith("possibly a sibling")
    assert kinship("Jón Sigurðsson", "Sigurður Pálsson").startswith("possibly a parent")
    assert kinship("Anna Jakobsdóttir", "Sól Gísladóttir") is None
    assert kinship("John Smith", "Mary Smith").startswith("possibly a relative")
    assert kinship("John Smith", "John Smith") is None


def test_skemman_authors_with_birth_year():
    import asyncio
    from panoptes.models import Entity
    from panoptes.sources.localpress import IcelandLocalSource
    page = ('<tr class="tc0"><td headers="t1" >5.5.2015</td><td headers="t2" ><a href="/handle/1946/1">Ritgerð&#x20;um'
            '&#x20;fugla</a></td><td headers="t3" >Anna&#x20;Prufudóttir&#x20;1991-; Jón&#x20;Annar&#x20;1980-</td></tr>'
            '<tr class="tc1"><td headers="t1" >1.1.2010</td><td headers="t2" ><a href="/handle/1946/2">Önnur</a></td>'
            '<td headers="t3" >Prufudóttir,&#x20;Anna,&#x20;1975-</td></tr>')

    class R:
        status_code, content, text = 200, page.encode(), page

    class Ctx:
        async def get(self, *a, **k):
            return R()
    got = asyncio.run(IcelandLocalSource()._on_theses(Entity("name", "Anna Prufudóttir"), Ctx()))
    born = sorted(f.value for f in got if f.title.endswith("born"))
    assert born == ["1975", "1991"]
    assert any(f.value == "Ritgerð um fugla" for f in got)


def test_birth_year_verdict():
    from panoptes.correlate import _birth_year
    from panoptes.models import Entity, Finding
    e = Entity("name", "Anna Prufudóttir")
    f = lambda t, v, c=0.5: Finding(category="profile", title=t, value=v, source="x", target=e, confidence=c)
    got = _birth_year(e, [f("Skemman (thesis) born", "1990", 0.55), f("Companies House born", "1990-04"),
                          f("FIDE born", "1991"), f("GitHub created", "2015", 0.9), f("Olympedia born", "1952")], set())
    assert got[0].title == "Born" and got[0].value.startswith("1990") and got[0].data["year"] == 1990
    assert "Olympedia gives 1952" in got[1].value
    assert _birth_year(e, [f("GitHub created", "2015", 0.9)], set()) == []


def test_a_source_is_judged_by_the_person_not_by_the_guesses(tmp_path, monkeypatch):
    from types import SimpleNamespace as N
    from panoptes.planner import Clock, Costs
    monkeypatch.setattr(Costs, "_own", staticmethod(lambda: tmp_path / "costs.json"))
    c = Costs()
    c.table = {}
    for _ in range(30):         # news finds a page full about the person, and nothing about the relatives and guesses
        c.learn([("news", "name", 17.0, 18, "name:Jane Doe", True)] + [("news", "name", 17.0, 0, f"name:Guess {i}", False) for i in range(9)])
    assert c.get("news", "name", True)["hit"] == 1 and c.get("news", "name", True)["runs"] == 30
    news = [N(name="news")]
    assert c.choose(news, "name", Clock(300), True)[0] == news and c.choose(news, "name", Clock(120), True)[0] == news
    assert not c.choose(news, "name", Clock(300))[0]               # for a guess it is left out when time is short
    c.learn([("pages", "name", 20.0, 5, "name:Jane Doe", True), ("pages", "name", 1.0, 0, "name:Jane Doe", True)])
    assert c.get("pages", "name", True) == {"seconds": 20.0, "findings": 5, "hit": 1.0, "runs": 1}     # asked again, nothing new: one run
