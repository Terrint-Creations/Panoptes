"""Directories that print whole records, what is at an address, and which country a town is in. Invented people only."""
import asyncio
from types import SimpleNamespace

import pytest

from panoptes import browser, bulk
from panoptes.knowledge import Knowledge, country_of
from panoptes.models import Entity, Finding, Report
from panoptes.sources import at_address, directories, whitepages
from panoptes.sources.directories import Listing, fits, same_address, street_of

CARD = """<div class="search-result-card-person"><h2><a href="https://www.merinfo.se/person/Provstad/Test-Ann-Provsson-1970/b1">{name}</a></h2>
<span title="Är kändis"></span><span>19700203-</span><a>XXXX</a><address class="not-italic">Provgatan 7 lgh 1101, 123 45 Provstad</address>
<a> 070-111 22 33 </a></div>"""
HOME = """<p><strong>Ann Provsson</strong>, 56 år, bor i en lägenhet. Ann bor tillsammans med <a>Bo Provsson</a> 58 år, <a>Cia Testman</a> 20 år
och <a>Dag Provsson</a> 18 år.</p><div>Civilstatus:</div><div>Gift</div>"""
CARS = """Senaste införskaffat: en mörkblå <strong class="x">Provbil V70</strong>. Fordonet köptes <strong class="x">2024-05-06</strong>.
<div class="font-semibold text-nd-black">Provbil V70</div> <div class="text-nd-mute">ABC12D · Mörkblå · <span class="capitalize">herrgårdsvagn</span>
· 2016</div><div><a href="https://www.merinfo.se/fordon/xyz">Visa</a></div>
<div class="font-semibold text-nd-black">Släpet</div> <div class="text-nd-mute">XYZ123 · Grå · <span class="capitalize">släp</span>
· 1999</div><div><a href="https://www.merinfo.se/fordon/abc">Visa</a></div>"""


class Ctx(SimpleNamespace):
    """Enough of a search for a source: `once` really runs its reader."""
    def __init__(self, **kw):
        super().__init__(**{"config": {}, "report": Report(targets=[]), "knowledge": Knowledge(), "shared": {}, "partial": set(), "logs": [], **kw})

    async def once(self, key, factory):
        if key not in self.shared:
            self.shared[key] = await factory()
        return self.shared[key]

    def lock(self, key):
        return asyncio.Lock()

    def log(self, message, level="info"):
        self.logs.append(message)

    def touch(self):
        pass


def run(source, entity, ctx):
    async def go():
        return [f async for f in source.search(entity, ctx)]
    return asyncio.run(go())


def test_towns_say_which_country():
    assert country_of("Karlavägen 68 lgh 1201, 114 59 Stockholm") == "SE"
    assert country_of("Galtalind 9, 201 Kópavogi") == "IS"                   # as an Icelandic address writes the town
    assert country_of("12 Main St, Springfield, IL 62701") == "US"
    assert country_of("Istedgade 40, 1650 København V") == "DK"
    assert country_of("Birmingham") is None and country_of("London Road 5") is None and country_of("the moon") is None


def test_a_person_can_belong_to_two_countries():
    from panoptes.sources.base import elsewhere
    kb = Knowledge(0.85)
    kb.add_entity(Entity("name", "Anna Testsdóttir"), confidence=0.95)
    kb.add("location", "Copenhagen", "user", 0.95)
    assert kb.countries() == ["IS", "DK"]
    ctx = SimpleNamespace(knowledge=kb)
    assert not elsewhere(ctx, "IS") and not elsewhere(ctx, "DK") and elsewhere(ctx, "US")
    weak = Knowledge(0.85)
    weak.add_entity(Entity("name", "Test Hansen"), confidence=0.95)
    assert weak.country_code() == "DK" and not elsewhere(SimpleNamespace(knowledge=weak), "NO")


def test_the_same_address_however_it_is_written():
    assert street_of("12 Main St, Springfield") == ("main st", "12") and street_of("1727 72 Street, Brooklyn") == ("72 street", "1727")
    assert same_address("Laugavegur 40, 101 Reykjavík", "Laugavegi 40a, 101 Reykjavík")
    assert same_address("Provgatan 7 lgh 1101, 123 45 Provstad", "Provgatan 7, 12345 Provstad")
    assert not same_address("Provgatan 7, 12345 Provstad", "Provgatan 7, 54321 Annanstad")
    assert not same_address("Bahnhofstrasse 10, 8001 Zürich", "Bahnhofstrasse 104, 8001 Zürich")
    assert not same_address("Provgatan 7a", "Provgatan 7b") and not same_address("Provgatan", "Provgatan")


def test_whose_name_fits():
    assert fits("Carl Provsson", "Nils Daniel Carl Provsson") and fits("Jane A. Testman", "Jane Ann Testman")
    assert not fits("Jane Ann Testman", "Jane Ruth Testman") and not fits("Jonas Gahr Teststad", "Jonas Pallesen Teststad")
    assert not fits("Carl Provsson", "Carl Provman")


def test_a_swedish_record():
    x = directories.merinfo_people(CARD.format(name="Eva <i>Ann</i> Provsson"))[0]
    assert (x.name, x.called, x.born, x.phones) == ("Eva Ann Provsson", "Ann", "1970-02-03", ["070-111 22 33"])
    assert x.address == "Provgatan 7 lgh 1101, 123 45 Provstad" and "public figure" in x.note
    assert directories.merinfo_home(HOME, "Ann Provsson") == ([("Bo Provsson", "58"), ("Cia Testman", "20"), ("Dag Provsson", "18")], "married")
    cars = directories.merinfo_vehicles(CARS)
    assert cars[0] == {"model": "Provbil V70", "plate": "ABC12D", "colour": "dark blue", "year": "2016", "type": "estate car",
                       "url": "https://www.merinfo.se/fordon/xyz", "bought": "2024-05-06"}
    assert cars[1]["type"] == "trailer" and "bought" not in cars[1]


def test_the_other_directories_records():
    no = directories.norwegian_people('<div class="box listing listing--person"><h2 class="listing-name"><a href="/person/oslo/x_1/?query=q">Kari Pr&#248;ve</a>'
                                      '</h2><a href="tel:004712345678">Ring</a><p class="listing-address"><span>Prøveveien 5,<span>0123 Oslo</span></span></p></div>')
    assert no == [Listing("Kari Prøve", "Prøveveien 5, 0123 Oslo", ["+4712345678"], url="https://www.1881.no/person/oslo/x_1/")]
    dk = directories.schema_people(['{"mainEntity": {"itemListElement": [{"item": {"@type": "Person", "name": "Lars Prøve", "url": "u", "telephone": "11 22 33 44",'
                                    '"address": {"streetAddress": "Prøvevej 1", "postalCode": "1000", "addressLocality": "PRØVEBY"}}}]}}', "not json"])
    assert dk[0].address == "Prøvevej 1, 1000 Prøveby" and dk[0].phones == ["11 22 33 44"]
    ch = directories.swiss_people('<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Muster, Petra (-Probe)</title><content>Muster, Petra (-Probe)\nMalerin\n'
                                  'Testweg 3\n8000 Musterstadt ZH\n*044 111 22 33</content></entry><entry><title>Muster AG</title><content>Muster AG</content></entry></feed>')
    assert ch == [Listing("Petra Muster", "Testweg 3, 8000 Musterstadt ZH", ["044 111 22 33"], title="Malerin")]


@pytest.fixture
def sweden(monkeypatch):
    """One directory in one country, answering with what the test puts in `people`."""
    people = []

    async def read(ctx, b, query):
        return list(people)

    class Browser:
        async def run(self, url, *a, **k):
            return url, CARS if url.endswith("/fordon") else HOME

    async def get(ctx):
        return Browser()
    for table in (directories.READERS, whitepages.READERS, at_address.READERS):
        monkeypatch.setitem(table, "SE", [("merinfo.se", read, True, "nap")])
    monkeypatch.setattr(browser, "available", lambda config: True)
    monkeypatch.setattr(browser, "get", get)
    return people


def ann(**kw):
    return Listing(**{"name": "Ann Provsson", "address": "Provgatan 7, 123 45 Provstad", "phones": ["070-111 22 33"], "born": "1970-02-03",
                      "url": "https://www.merinfo.se/person/a", **kw})


def in_sweden(name="Ann Provsson"):
    ctx = Ctx()
    ctx.knowledge = Knowledge(0.85)
    ctx.knowledge.add("location", "Stockholm", "user", 0.95)
    return Entity("name", name), ctx


def test_a_name_gives_address_birth_date_household_and_car(sweden):
    sweden.append(ann())
    e, ctx = in_sweden()
    found = {(f.category, f.title): f for f in run(whitepages.WhitePagesSource(), e, ctx)}
    assert found[("location", "Address (merinfo.se listing)")].confidence == 0.75
    assert found[("phone", "Phone (merinfo.se listing)")].value == "+46 70 111 22 33"
    assert found[("profile", "Born (merinfo.se listing)")].value == "1970-02-03"
    cars = [f.value for f in run(whitepages.WhitePagesSource(), e, in_sweden()[1]) if f.category == "vehicle"]
    assert cars[0] == "Provbil V70 (2016) · ABC12D · dark blue · estate car · bought 2024-05-06 · owner Ann Provsson" and len(cars) == 2


def test_namesakes_stay_visible_and_a_known_birth_date_picks_one(sweden):
    sweden += [ann(url=f"https://www.merinfo.se/person/{n}", born=f"19{n}-02-03", address=f"Provgatan {n}, 123 45 Provstad")
               for n in range(60, 65)]
    e, ctx = in_sweden()
    found = run(whitepages.WhitePagesSource(), e, ctx)
    assert [f.category for f in found] == ["record"] * 5 and {f.confidence for f in found} == {0.35}      # one line each, all shown
    e, ctx = in_sweden()
    ctx.report.add(Finding("profile", "Birth date", "1962-02-03", "wikidata", e, 0.9))
    found = [f for f in run(whitepages.WhitePagesSource(), e, ctx) if f.category == "record"]
    assert found[0].data["born"] == "1962-02-03" and found[0].confidence == 0.85 and {f.confidence for f in found[1:]} == {0.25}


def test_without_a_country_every_directory_is_asked_as_a_lead(sweden, monkeypatch):
    for cc in ("NO", "DK", "FI", "CH"):
        monkeypatch.setitem(whitepages.READERS, cc, [])
    monkeypatch.setattr(whitepages, "COUNTRY_WAIT", 0)
    sweden.append(ann(name="Jane Testman", phones=["050 500 ●●●●"]))
    found = run(whitepages.WhitePagesSource(), Entity("name", "Jane Testman"), Ctx())
    assert found[0].confidence == 0.45 and "may be a namesake" in found[0].data["note"]
    assert not any(f.category == "phone" for f in found)                # a number shown in part isn't one


def test_a_number_that_is_not_on_the_record_is_not_the_answer(sweden):
    sweden.append(ann())
    assert run(whitepages.WhitePagesSource(), Entity("phone", "+46701112233"), Ctx())[0].confidence == 0.85
    assert not run(whitepages.WhitePagesSource(), Entity("phone", "+46709999999"), Ctx())


def test_who_is_at_an_address(sweden):
    sweden += [ann(), ann(name="Bo Provsson"), ann(name="Cia Testman", address="Provgatan 70, 123 45 Provstad")]
    found = run(at_address.AtAddressSource(), Entity("location", "Provgatan 7, 123 45 Provstad, Sverige"), Ctx())
    assert [f.data["listed_name"] for f in found] == ["Ann Provsson", "Bo Provsson"]
    e, ctx = in_sweden()
    ctx.report.add(Finding("location", "Address (boat register)", "Provgatan 7, 123 45 Provstad", "owned-boats", e, 0.6))
    found = run(at_address.AtAddressSource(), e, ctx)
    assert [f.value for f in found] == ["Bo Provsson"] and "same surname" in found[0].title and "owned-boats" in found[0].data["how"]


def test_companies_at_a_home_and_in_an_office_block(monkeypatch):
    rows = [("Prøve AS", "Prøveveien 5", "Aksjeselskap", "u")]

    async def reader(ctx, address):
        return rows
    monkeypatch.setitem(at_address.COMPANIES, "NO", ("Brønnøysund register", reader))
    monkeypatch.setattr(browser, "available", lambda config: False)
    monkeypatch.setitem(at_address.READERS, "NO", [])
    e = Entity("name", "Kari Prøve")

    def companies():
        ctx = Ctx()
        ctx.report.add(Finding("location", "Address (1881.no listing)", "Prøveveien 5, 0123 Oslo", "white-pages", e, 0.75))
        return run(at_address.AtAddressSource(), e, ctx)
    assert companies()[0].confidence == 0.45 and companies()[0].category == "record"
    rows *= 20
    assert {f.confidence for f in companies()} == {0.2}


def test_icelandic_home_sales(tmp_path, monkeypatch):
    monkeypatch.setattr(bulk, "CACHE_DIR", tmp_path)
    raw = ("FAERSLUNUMER;FASTNUM;HEIMILISFANG;POSTNR;SVEITARFELAG;UTGDAG;KAUPVERD;BYGGAR;FEPILOG;EINFLM;FJHERB;TEGUND;ONOTHAEFUR_SAMNINGUR\n"
           "1;2;Prófunarvegur 40A;101;Reykjavíkurborg  ;2020-01-02 00:00:00.0;50000;1990;010101;80,5;3;Fjölbýli;0\n"
           "2;3;Prófunarvegur 40;200;Kópavogsbær  ;2021-01-02 00:00:00.0;60000;1990;010101;90;1;Fjölbýli;1\n").encode("latin-1")
    asked = []

    async def get(url, **kw):
        asked.append(url)
        return SimpleNamespace(content=raw, raise_for_status=lambda: None)
    ctx = Ctx(get=get)
    sales = asyncio.run(at_address._sales(ctx, "Prófunarvegi 40, 101 Reykjavík", "IS"))
    assert len(sales) == 1 and sales[0][1] == "sold for 50 million ISK · flat 010101 · 80.5 m² · 3 rooms · built 1990" and sales[0][2] == "2020-01-02"
    assert "not an ordinary market sale" in asyncio.run(at_address._sales(ctx, "Prófunarvegur 40, 200 Kópavogur", "IS"))[0][1]
    assert len(asked) == 1                                                       # fetched once, then read from this computer


def test_british_home_sales_are_of_that_very_street():
    row = '"id","{}","2020-07-03","AB1 2CD","T","N","F","","14","{}","","TESTTOWN","","","A","link"\n'

    async def get(url, **kw):
        return SimpleNamespace(status_code=200, text=row.format(477500, "TESTER ROAD") + row.format(1, "OLD TESTER ROAD"), raise_for_status=lambda: None, headers={})
    sales = asyncio.run(at_address._sales(Ctx(get=get), "14 Tester Road, Testtown", "GB"))
    assert [s[1] for s in sales] == ["sold for £477,500 · terraced house"]


def test_an_address_needs_no_prefix():
    from panoptes.detect import detect_kind, parse_all, parse_target
    for v in ("Laugavegur 40", "Galtalind 9, 201 Kópavogi", "Karlavägen 68, 114 59 Stockholm", "14 Abbey Road, London", "100 13th St, Wilmette, IL 60091"):
        assert detect_kind(v) == "location" and parse_all(v) == [parse_target(v)] == [Entity("location", v)]
    for v in ("Anna 25, Oslo", "Jane Doe 42", "jdoe 1992, Oslo", "Anna, climbs, around Bergen, born about 1992"):
        assert detect_kind(v) == "clues"
    assert detect_kind("AB 12345") == "plate" and detect_kind("Area 51") != "location"
