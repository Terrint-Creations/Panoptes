"""What a name alone leads to: ships, aircraft, lorries, homes, relatives and breaches. Every person here is made up."""
import asyncio
import json

import pytest

from panoptes import bulk
from panoptes.detect import parse_target
from panoptes.models import Entity
from panoptes.names import (icelandic_patronymic, kinship, listed_forms, middle_patronymic, names_parent, other_middle, respelled)
from panoptes.sources import boats, get_source, homes
from panoptes.sources.email import identity_from_address
from test_more_places import Resp
from test_vehicles import Ctx


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(bulk, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(bulk, "SHIPS", tmp_path / "ships.db")
    monkeypatch.setattr(bulk, "SHIP_NUMBERS", (1, 2, 3))
    monkeypatch.setattr(bulk, "_READ", {})


def run(name, entity, ctx):
    async def go():
        return [f async for f in get_source(name).search(entity, ctx)]
    return asyncio.run(go())


# ------------------------------------------------------------------------------------------------ names
def test_a_patronymic_before_a_family_name():
    assert middle_patronymic("Jakob Bragason Nowak") == "Bragason"
    assert middle_patronymic("Jakob Nowak") is None
    assert icelandic_patronymic("Bragason") and not icelandic_patronymic("Thomason")
    assert respelled("Jakob Bragasson") == "Jakob Bragason"


def test_the_ways_such_a_name_is_listed():
    forms = listed_forms("Jakob Bragason Nowak")
    assert forms[0] == ("Jakob Bragason Nowak", "") and {"Jakob Bragason", "Jakob Nowak"} <= {f for f, _ in forms}
    assert all(missing for f, missing in forms[1:])


def test_the_patronymic_names_the_parent():
    assert names_parent("Bragason", "Bragi Testsson") and not names_parent("Bragason", "Helgi Testsson")
    assert kinship("Jakob Bragason Nowak", "Eva Bragadóttir Nowak").startswith("very likely")


def test_middle_initials_agree_also_for_thorn():
    assert not other_middle("Helgi Þór Testsson", "Helgi Þ. Testsson")
    assert not other_middle("Helgi Thor Testsson", "Helgi Þór Testsson")
    assert other_middle("Helgi Þór Testsson", "Helgi Jón Testsson")


def test_a_shortened_name_in_an_address_is_no_rival():
    out = identity_from_address("jane.testm", "gmail.com", {"source": "email", "target": Entity("email", "jane.testm@gmail.com")},
                                ["Jane Testman"])
    assert not any(p.kind == "name" for f in out for p in f.pivots)
    out = identity_from_address("mary.other", "gmail.com", {"source": "email", "target": Entity("email", "mary.other@gmail.com")},
                                ["Jane Testman"])
    assert any(p == Entity("name", "Mary Other") for f in out for p in f.pivots)


# ------------------------------------------------------------------------------------------------ boats
SHIPS = [{"regno": 1, "shipName": "Prófun", "shipType": "Skemmtibátur -> SEGLSKIP", "region": "Testvík", "regStatus": "Á aðalskipaskrá",
          "length": 9.1, "owners": [{"name": "Jakob Bragason Nowak", "sharePercentage": 50}, {"name": "Eva Testsdóttir", "sharePercentage": 50}]},
         {"regno": 2, "shipName": "Annað", "shipType": "FISKISKIP", "owners": [{"name": "Prufuútgerð ehf."}]}]


class Once(Ctx):
    async def once(self, key, factory):
        return {}


class Ships(Ctx):
    knowledge = None

    async def post(self, url, **kw):
        q = kw["json"]["query"]
        r = Resp({"data": {f"a{s['regno']}": {"ships": [s]} for s in SHIPS if f"a{s['regno']}:" in q}})
        r.raise_for_status = lambda: None
        return r


def test_the_ship_index_is_read_once_and_searched_by_owner():
    ctx = Ships({})
    assert asyncio.run(bulk.fill_ships(ctx)) == 1
    index = bulk.ShipIndex()
    assert index.due() == [] and [s["regno"] for s, _ in index.owned_by("eva testsdottir")] == [1]
    index.close()


def test_a_boat_from_its_owners_name():
    asyncio.run(bulk.fill_ships(Ships({})))
    got = [f for f in run("owned-boats", Entity("name", "Jakob Bragason Nowak"), Ctx({})) if "Iceland" in f.title]
    assert len(got) == 1 and "Prófun" in got[0].value and "sailing boat" in got[0].value
    assert got[0].pivots == [Entity("ship", "IS:1")]
    company = [f for f in run("owned-boats", Entity("company", "Prufuútgerð"), Ctx({})) if "Iceland" in f.title]
    assert len(company) == 1
    assert not [f for f in run("owned-boats", Entity("name", "Jakob Helgason Nowak"), Ctx({})) if "Iceland" in f.title]


def test_ship_targets():
    assert parse_target("ship:Prófun") == Entity("ship", "Prófun") and parse_target("boat:IS:1").kind == "ship"
    assert boats.ship_type("Skemmtibátur -> SEGLSKIP") == "sailing boat"


# ------------------------------------------------------------------------------------------------ aircraft and lorries
def test_aircraft_registers_by_owner(monkeypatch):
    rows = [{"reg": "C-TEST", "owner": "Jane Testman", "address": "1 Test St, Testville", "type": "Cessna 172", "built": "1975"},
            {"reg": "C-GONE", "owner": "Jane Testman", "address": "1 Test St, Testville", "ended": "2001-01-01"},
            {"reg": "C-ELSE", "owner": "John Testman"}]

    async def register(ctx, cc):
        return rows if cc == "CA" else []
    monkeypatch.setattr(bulk, "register", register)
    got = run("owned-vehicles", Entity("name", "Jane Testman"), Ctx({"resource": [], "graphql": {"data": {}}}))
    titles = {f.title: f for f in got}
    assert "C-TEST" in titles["Aircraft owned (Canada)"].value and "C-GONE" in titles["Aircraft formerly owned (Canada)"].value
    assert [f.value for f in got if f.category == "address"] == ["1 Test St, Testville"]
    assert not any("C-ELSE" in f.value for f in got)


def test_australia_gives_holder_and_operator():
    raw = ("Mark,Manu,Type,Model,Serial,Yearmanu,regholdname,regholdadd1,regholdSuburb,regopname\n"
           "TST,CESSNA,172,172N,1,1975,Jane Testman,1 Test St,Testville,Prufa Pty Ltd\n").encode()
    rows = bulk._australia(raw)
    assert [(r["owner"], r["role"]) for r in rows] == [("Jane Testman", "registered holder"), ("Prufa Pty Ltd", "operator")]


def test_the_carrier_census_gives_address_and_phone():
    row = {"legal_name": "JANE TESTMAN", "phy_street": "1 TEST RD", "phy_city": "TESTVILLE", "phy_state": "TX", "phone": "5555550100",
           "truck_units": "2", "dot_number": "1", "email_address": "JANE@EXAMPLE.COM"}
    got = run("owned-vehicles", Entity("name", "Jane Testman"), Ctx({"az4n-8mr2": [row], "graphql": {"data": {}}}))
    by = {f.category: f.value for f in got}
    assert by["address"] == "1 Test Rd, Testville, TX" and by["phone"] == "+1 555-555-0100" and by["email"] == "jane@example.com"


# ------------------------------------------------------------------------------------------------ homes
def test_homes_by_owner():
    row = {"primary_owner_first_name": "JANE", "primary_owner_last_name": "TESTMAN", "parcel_address_number": "12",
           "parcel_address_street": "TEST", "parcel_address_suff": "AVE", "municipality_name": "TESTVILLE", "roll_year": "2024"}
    ctx = Ctx({"7vem-aaz7": [row]})
    got = run("homes-and-licences", Entity("name", "Jane Testman"), ctx)
    assert any(f.category == "address" and f.value.startswith("12 Test Ave") for f in got)


def test_how_a_table_writes_names():
    last = homes.Table("x", "y", "T", ("owner",), "last")
    assert homes.written(last, {"owner": "TESTMAN, JANE ANN & JOHN"}) == "Jane Ann Testman"
    assert "TESTMAN, JANE%" in homes.clause(last, ["JANE", "TESTMAN"])


# ------------------------------------------------------------------------------------------------ breaches
def test_addresses_made_of_the_name_never_the_password():
    lines = {"lines": ["jane.testman@example.com:secret1", "jane.testman7@example.org:secret2", "jane.testmanson@example.com:x"]}
    got = run("comb-names", Entity("name", "Jane Testman"), Ctx({"comb": lines}))
    assert {f.value for f in got} == {"jane.testman@example.com", "jane.testman7@example.org"}
    assert "secret" not in json.dumps([f.to_dict() for f in got])


def test_a_phone_number_in_breaches():
    ctx = Once({"leakcheck": {"success": True, "found": 1, "fields": ["phone"], "sources": [{"name": "Testleak", "date": "2020-01"}]}})
    got = run("leakcheck", Entity("phone", "+354 555 0100"), ctx)
    assert any("Testleak" in f.value for f in got) and ctx.asked[0][1]["check"] == "3545550100"


def test_a_second_watcher_of_ransom_sites():
    posts = {"posts": [{"post_title": "Prufa", "discovered": "2025-06-02 14:32:08", "description": "x", "group_name": "testgroup"}]}
    got = run("ransomware", Entity("company", "Prufa"), Ctx({"ransomlook": posts}))
    assert [f.value for f in got] == ["Prufa - testgroup"]


# ------------------------------------------------------------------------------------------------ olympiads
def test_an_olympiad_gives_the_earliest_birth_year_and_rules_out_older_namesakes():
    from types import SimpleNamespace
    from panoptes.models import Finding, Report
    from panoptes.sources.olympiads import mark_too_early
    who = Entity("name", "Jakob Bragason Nowak")
    people = [{"year": "2025", "name": "Jakob", "surname": "Bragason Nowak", "award": "hm", "rank": 7},
              {"year": "2025", "name": "Jakob", "surname": "Helgason Nowak", "award": None, "rank": 8}]
    ctx = Once({"imo-official.org/results": Resp(text=f"<script data-results-individual-country-"
                f"contestants>{json.dumps(people)}</script>")})
    ctx.knowledge = SimpleNamespace(country_code=lambda: "IS", countries=lambda hints=True: ["IS"])

    async def once(key, factory):
        return {"iceland": "ISL"}
    ctx.once = once
    got = run("science-olympiads", who, ctx)
    assert [f.value for f in got if f.title.startswith("Contestant")] == ["Jakob Bragason Nowak · 2025 · honourable mention, rank 7"]
    r = Report(targets=[who])
    for f in got:
        r.add(f)
    old = Finding("record", "Certificate", "Jakob Bragason - 1969-06-14", "x", who, 0.39)
    new = Finding("record", "Licence", "Jakob Bragason - 2024-06-14", "x", who, 0.39)
    r.add(old), r.add(new)
    assert mark_too_early(r) == 1 and old.confidence == 0.1 and "namesake" in old.data["note"] and new.confidence == 0.39


def test_the_brief_names_unconfirmed_leads():
    from panoptes.brief import brief_text, build_brief
    from panoptes.models import Finding, Report
    from panoptes.profile import build_profile
    who = Entity("name", "Jane Testman")
    r = Report(targets=[who])
    r.entities[who.key()] = (who, 0, None)
    r.add(Finding("location", "Address", "5 Test Street, Testville", "x", who, 0.4))
    assert build_profile(r, final=True).headline["place"] is None          # a lead, not the answer
    assert "5 Test Street, Testville [40%]" in brief_text(build_brief(build_profile(r, final=True)))
