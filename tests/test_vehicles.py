"""Number plates, aircraft, flights, and the archives that are asked until they answer: made-up cars and people."""
import asyncio

import httpx
import pytest

from panoptes.detect import detect_kind, parse_all, parse_target
from panoptes.models import KINDS, Entity
from panoptes.plates import clean_plate, plate_countries, spellings, split_plate
from panoptes.sources import SOURCES, archives, flights, get_source
from panoptes.sources.archives import stated, stated_age
from panoptes.sources.flights import aboard, linked, nearest, read_airports
from panoptes.sources.vehicles import clock, holder, iso
from test_more_places import Ctx as _Ctx, Resp


class Ctx(_Ctx):
    """Answers by URL part; a list is given out one answer at a time (the last one stays)."""
    report = None
    config: dict = {}

    def __init__(self, pages):
        super().__init__(pages)
        self.partial, self.logged, self._locks = set(), [], {}

    async def get(self, url, **kw):
        self.asked.append((url, kw.get("params") or {}))
        for part, answer in self.pages.items():
            if part in url:
                if isinstance(answer, list) and answer and isinstance(answer[0], (Resp, Exception)):
                    answer = answer.pop(0) if len(answer) > 1 else answer[0]
                if isinstance(answer, Exception):
                    raise answer
                r = answer if isinstance(answer, Resp) else Resp(answer)
                r.raise_for_status = lambda: None
                return r
        r = Resp({}, status=404)
        r.raise_for_status = lambda: None
        return r

    async def post(self, url, **kw):
        return await self.get(url, params=kw.get("json"))

    def lock(self, key):
        return self._locks.setdefault(key, asyncio.Lock())

    def touch(self):
        pass

    def log(self, message, *a):
        self.logged.append(str(message))

    def progress(self, *a):
        pass


@pytest.fixture(autouse=True)
def _quick(monkeypatch):
    real = asyncio.sleep
    monkeypatch.setattr(archives.asyncio, "sleep", lambda s: real(0))
    monkeypatch.setattr(flights, "_airports", read_airports(AIRPORTS))


AIRPORTS = ("id,ident,type,name,latitude_deg,longitude_deg,iso_country,municipality,iata_code\n"
            "1,BIKF,large_airport,Keflavik International Airport,63.985,-22.6056,IS,Reykjavík,KEF\n"
            "2,XX01,small_airport,Little Strip,63.97,-22.58,IS,Keflavik,\n"
            "3,EGLL,large_airport,London Heathrow Airport,51.4706,-0.4619,GB,London,LHR\n")


def run(source, kind, value, pages):
    ctx = Ctx(pages)

    async def go():
        return [f async for f in get_source(source).search(Entity(kind, value), ctx)]
    return asyncio.run(go()), ctx


# ------------------------------------------------------------------ reading what was typed

@pytest.mark.parametrize("text, kind", [
    ("TF-FIR", "aircraft"), ("N628TS", "aircraft"), ("G-ZBJB", "aircraft"), ("FI615", "flight"), ("US Airways Flight 1549", "flight"),
    ("AB12345", "plate"), ("AB12 CDE", "plate"), ("16-RSL-9", "plate"), ("DK:AB12345", "plate"),
    # these stay what they were
    ("ab12345", "username"), ("jdoe42", "username"), ("XxSniperxX", "username"), ("Jane Doe", "name"), ("JANE", "username"),
    ("1.1.1.1", "ip"), ("+3545551234", "phone"), ("1HGCM82633A004352", "vin")])
def test_what_was_typed(text, kind):
    assert detect_kind(text) == kind


def test_saying_what_it_is():
    assert parse_target("plate: ab 12 345") == Entity("plate", "AB12345")
    assert parse_target("flight: ba 117") == Entity("flight", "BA117") and parse_target("plane: tf-fir") == Entity("aircraft", "TF-FIR")
    both = {(e.kind, e.value) for e in parse_all("FI615")}
    assert {("flight", "FI615"), ("plate", "FI615"), ("username", "FI615")} <= both
    for kind in ("plate", "aircraft", "flight"):
        assert kind in KINDS and any(kind in s.kinds for s in SOURCES)


def test_plates():
    assert clean_plate("dk ab 12 345") == "DK:AB12345" and clean_plate("UK: ab12 cde") == "GB:AB12CDE"
    assert split_plate("US-NY:ABC1234") == ("US", "NY", "ABC1234") and split_plate("AB12345") == (None, None, "AB12345")
    assert "DK" in plate_countries("AB12345") and "IS" not in plate_countries("AB12345") and "IS" in plate_countries("AB123")
    assert {"AB12345", "AB 12 345", "AB 12345"} <= set(spellings("DK:AB12345"))


def test_dates_times_and_names():
    assert iso("09/18/2026") == "2026-09-18" and iso("11-10-2023") == "2023-10-11" and iso("20110721") == "2011-07-21" and iso(None) is None
    assert clock("0735P") == "19:35" and clock("12:05A") == "00:05" and clock("") == ""
    assert holder("TESTMAN,JANE,A") == ("name", "Jane A Testman") and holder("ACME CAB CORP")[0] == "company"


# ------------------------------------------------------------------ vehicles

DANISH = {"basic": {"regNr": "AB12345", "stelNr": "VF1TESTTESTTEST01", "maerkeTypeNavn": "TESTCAR", "modelTypeNavn": "One", "farveTypeNavn": "Sort"},
          "extended": {"insurance": {"selskab": "Test Forsikring", "status": "Aktiv", "oprettet": "22-09-2026"}},
          "inspectionData": {"rapporter": [{"firma": "Test Syn", "adresse": "Testvej 1, 9999 Testby", "synsdato": "11-10-2023", "kmstand": 358000,
                                            "synsresultat": "Godkendt", "coordinates": [56.0, 8.8]}]}}


def test_a_danish_plate_gives_the_car_and_where_it_was_inspected():
    found, _ = run("vehicle-registers", "plate", "DK:AB12345", {"tjekbil.dk": DANISH})
    car = next(f for f in found if f.title == "Vehicle (Denmark)")
    assert car.value == "TESTCAR One · black" and Entity("vin", "VF1TESTTESTTEST01") in car.pivots
    seen = next(f for f in found if f.title.startswith("Seen at an inspection"))
    assert "2023-10-11" in seen.value and "358,000 km" in seen.value and (seen.data["lat"], seen.data["lon"]) == (56.0, 8.8)


def test_a_register_that_fails_is_named():
    found, ctx = run("vehicle-registers", "plate", "DK:AB12345", {"tjekbil.dk": httpx.ConnectError("down")})
    assert not found and any("Denmark didn't answer" in m for m in ctx.logged)


def test_new_york_tickets_join_the_fine_and_the_street():
    found, _ = run("vehicle-registers", "plate", "US:ZZZ9999", {
        "nc67-uf89": [{"plate": "ZZZ9999", "state": "NY", "summons_number": "1", "issue_date": "09/18/2026", "violation_time": "01:49P",
                       "violation": "NO PARKING", "county": "Q", "fine_amount": "65"},
                      {"plate": "ZZZ9999", "state": "NJ", "summons_number": "2", "issue_date": "01/02/2025", "county": "K"}],
        "pvqr-7yc4": [{"plate_id": "ZZZ9999", "registration_state": "NY", "summons_number": "1", "house_number": "20", "street_name": "TEST AVE",
                       "vehicle_make": "FORD"}], "8wbx-tsch": [], "rhe8-mgbb": [], "wt8s-2hbx": []})
    ny = next(f for f in found if f.title == "Seen in New York City (plate from NY)")
    assert "2026-09-18 13:49" in ny.value and "20 TEST AVE, Queens" in ny.value
    assert {f.title for f in found if f.title.startswith("Tickets")} == {"Tickets in New York City (plate from NY)", "Tickets in New York City (plate from NJ)"}


TLC = [{"name": "TESTMAN,JANE,A", "dmv_license_plate_number": "T999999C", "vehicle_vin_number": "1TESTTESTTEST0001", "base_name": "TEST BASE"},
       {"name": "TESTMANN,JANET", "dmv_license_plate_number": "T888888C"}]


def test_taxi_licences_name_the_holder_and_are_found_by_name():
    found, _ = run("vehicle-registers", "plate", "US-NY:T999999C", {"8wbx-tsch": TLC[:1], "rhe8-mgbb": [], "nc67": [], "pvqr": [], "wt8s": []})
    assert any(f.category == "person" and Entity("name", "Jane A Testman") in f.pivots for f in found)
    found, _ = run("owned-vehicles", "name", "Jane Testman", {"8wbx-tsch": TLC, "rhe8-mgbb": [], "island.is": {"data": {}}})
    assert len(found) == 1 and found[0].confidence < 0.5 and "T999999C" in found[0].value


def test_aircraft_in_a_persons_name():
    plane = {"identifiers": "TF-TST", "type": "Test Cub", "productionYear": 1950, "operator": {},
             "owners": [{"name": "Anna Björk Testsdóttir", "address": "Prófgata 1", "postcode": "999", "city": "Prófvík"}, {"name": "Jón Prófsson"}]}
    pages = {"island.is": {"data": {"aircraftRegistryAllAircrafts": {"aircrafts": [plane]}}}, "cityofnewyork": []}
    found, _ = run("owned-vehicles", "name", "Anna Testsdóttir", pages)
    assert Entity("aircraft", "TF-TST") in found[0].pivots and found[0].data["co_owners"] == ["Jón Prófsson"]
    assert any(f.category == "address" and "Prófgata 1" in f.value for f in found)
    assert not run("owned-vehicles", "name", "Anna Annarsdóttir", pages)[0]


# ------------------------------------------------------------------ flights

def test_the_big_airport_wins_over_the_strip_beside_it():
    table = read_airports(AIRPORTS)
    assert nearest(table, 63.972, -22.585).startswith("Keflavik International Airport (KEF)") and nearest(table, 0, 0) is None


def test_a_flight_number_gives_route_position_and_aircraft():
    place = lambda n, c, la, lo: {"name": n, "iata_code": c, "municipality": "X", "country_name": "Y", "latitude": la, "longitude": lo}
    found, _ = run("flight", "flight", "FI999", {
        "adsbdb.com/v0/callsign": {"response": {"flightroute": {"callsign_icao": "ICE999", "airline": {"name": "Icelandair", "iata": "FI", "icao": "ICE"},
                                                                "origin": place("Keflavik", "KEF", 64, -22.6), "destination": place("Heathrow", "LHR", 51.5, -0.5)}}},
        "adsb.lol/v2/callsign/ICE999": {"ac": [{"hex": "4cc000", "flight": "ICE999  ", "r": "TF-TST", "alt_baro": 34000, "lat": 60.0, "lon": -10.0, "gs": 450}]},
        "opensky": {"callsign": "ICE999", "path": [[1.7e9, 63.98, -22.6, 0, 0, True], [1.7e9 + 900, 63.0, -20.0, 9000, 0, False]]}})
    by = {f.title: f for f in found}
    assert "Keflavik (KEF)" in by["Route"].value and Entity("aircraft", "TF-TST") in by["Where it is now"].pivots
    assert "from Keflavik International Airport (KEF)" in by["Latest flight"].value and "last seen at 63.000" in by["Latest flight"].value


def test_the_second_network_is_asked_when_the_first_is_down():
    found, _ = run("aircraft", "aircraft", "G-TEST", {"api.adsb.lol": httpx.ConnectError("down"), "opendata.adsb.fi": {
        "ac": [{"hex": "400000", "r": "G-TEST", "alt_baro": "ground", "lat": 51.47, "lon": -0.46}]}})
    assert any("on the ground" in f.value and "Heathrow" in f.value and f.data["positions_from"] == "adsb.fi" for f in found)


def test_who_was_aboard_and_who_is_only_mentioned():
    text = "Passenger [[Jane Testman]] called home.<ref>x</ref> President [[Bob Example|Example]] praised the crew."
    got = dict(linked(text))
    assert got["Jane Testman"].startswith("Passenger Jane Testman") and "Example praised" in got["Bob Example"]
    assert aboard("Jane Testman", got["Jane Testman"], [], "12") and not aboard("Bob Example", got["Bob Example"], ["Living people"], "12")
    assert aboard("Ann Other", "x", ["Testair Flight 12 victims"], "12") and not aboard("Ann Other", "Passenger Ann Other", ["Testair Flight 13 victims"], "12")


# ------------------------------------------------------------------ archives

REDDIT = {"data": [{"author": "jdoe_test", "id": "x", "_meta": {"num_posts": 0, "num_comments": 2, "earliest_comment_at": 1.4e9, "last_comment_at": 1.6e9,
                                                                 "total_karma": 10}}]}
COMMENTS = {"data": [
    {"author": "jdoe_test", "created_utc": 1577836800, "subreddit": "test", "id": "a1", "link_id": "t3_p1",
     "body": "> I live in Paris\nI live in Testville. I'm 30 years old and I drive a 2015 Toyota Corolla."}]}


def test_reddit_is_asked_again_until_it_answers():
    busy = Resp({"data": None, "error": "Timeout. Maybe slow down a bit"}, status=422)
    found, ctx = run("reddit-history", "username", "jdoe_test", {"users/search": [busy, httpx.ReadTimeout("slow"), Resp(REDDIT)],
                                                                 "comments/search": [busy, Resp(COMMENTS)]})
    by = {f.title: f for f in found}
    assert by["Reddit"].data["first_seen"] == "2014-05-13" and by["Reddit first seen"].value == "2014-05-13"
    assert by["Reddit lives in (own words)"].value == "Testville" and "p1/_/a1" in by["Reddit lives in (own words)"].url
    assert by["Reddit born (from a stated age)"].value == "1990" and "Toyota Corolla" in by["Reddit drives (own words)"].value
    assert not ctx.partial


def test_the_second_archive_stands_in_and_silence_is_not_an_answer():
    down = Resp({}, status=503)
    found, ctx = run("reddit-history", "username", "jdoe_test", {"arctic-shift": down, "pullpush.io/reddit/search/comment": COMMENTS,
                                                                 "pullpush.io/reddit/search/submission": {"data": []}})
    assert any(f.category == "account" for f in found) and ctx.partial == {("reddit-history", "username:jdoe_test")}
    found, ctx = run("reddit-history", "username", "jdoe_test", {"users/search": {"data": []}})
    assert not found and not ctx.partial                        # an answer: no such account


def test_what_people_say_about_themselves():
    assert [v for _, t, v, *_ in stated("I work as a software engineer at Example Corp.") if t.startswith("occupation")] == ["software engineer"]
    assert not stated("My friend lives in Testville. He drives a Toyota.") and not stated("&gt; I live in Testville")
    assert stated_age("I'm 36, and tired")[0] == 36 and stated_age("I'm 100% sure") is None and stated_age("I'm 10 minutes away") is None


def test_the_first_copy_comes_from_the_second_service_when_the_index_is_down():
    ctx = Ctx({"cdx/search": Resp(text="<html>Temporarily Offline", status=503), "wayback/available": {"archived_snapshots": {"closest": {
        "status": "200", "available": True, "timestamp": "20150303183907", "url": "http://web.archive.org/web/20150303183907/https://x.example/jdoe"}}}})
    assert asyncio.run(archives.first_snapshot(ctx, "https://x.example/jdoe")) == ("20150303183907", "https://x.example/jdoe")
    with pytest.raises(archives.Unanswered):
        asyncio.run(archives.first_snapshot(Ctx({"archive.org": Resp(status=503)}), "https://x.example/jdoe"))


def test_a_fiverr_seller_is_found_through_a_stored_service():
    rows = [["timestamp", "original"], ["20230305121411", "https://www.fiverr.com/jdoetest/paint-your-miniatures"],
            ["20230305121411", "https://www.fiverr.com/jdoetest99"]]
    found, _ = run("archived-accounts", "username", "jdoetest", {"cdx/search": Resp(rows, text="x")})
    assert any(f.title == "Fiverr" and f.value.endswith("/jdoetest") for f in found)
    assert [f.value for f in found if f.title == "Fiverr service offered"] == ["paint your miniatures"]


# ------------------------------------------------------------------ the overview of a car

def test_a_car_is_not_a_person_with_facts_missing():
    from panoptes.brief import brief_text, build_brief
    from panoptes.models import Report
    from panoptes.profile import build_profile
    found, _ = run("vehicle-registers", "plate", "DK:AB12345", {"tjekbil.dk": DANISH})
    target = Entity("plate", "DK:AB12345")
    report = Report(targets=[target])
    report.entities[target.key()] = (target, 0, None)
    for f in found:
        report.findings[f.key()] = f
    p = build_profile(report, final=True)
    assert p.headline["name"] == "DK:AB12345 - TESTCAR One · black" and p.sections[0].key == "vehicles"
    text = brief_text(build_brief(p))
    assert "Still missing" not in text and "358,000 km" in text
