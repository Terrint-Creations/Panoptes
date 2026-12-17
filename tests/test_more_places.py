"""Readers for the smaller sites, registers and open records: what they keep, and that a namesake's page isn't kept."""
import asyncio

import httpx

from panoptes.models import Entity
from panoptes.sources import SOURCES, get_source
from panoptes.sources.interests import country_name
from panoptes.sources.registries import (_lv_born, _lv_name, bare, cz_people, ee_people, registered_in, same_company,
                                         sk_people)


class Resp:
    def __init__(self, data=None, text="", status=200, url="https://x/"):
        self._d, self.text, self.status_code, self.url, self.headers = data, text, status, url, {}

    def json(self):
        if self._d is None:
            raise ValueError("no json")
        return self._d


class Ctx:
    knowledge = None

    def __init__(self, pages):
        self.pages, self.asked, self.shared = pages, [], {}

    async def get(self, url, **kw):
        self.asked.append((url, kw.get("params") or {}))
        for part, answer in self.pages.items():
            if part in url:
                if isinstance(answer, Exception):
                    raise answer
                return answer if isinstance(answer, Resp) else Resp(answer)
        return Resp({}, status=404)

    async def get_json(self, url, **kw):
        return (await self.get(url, **kw)).json()

    def log(self, *a):
        pass

    progress = log


def run(source, kind, value, pages):
    ctx = Ctx(pages)

    async def go():
        return [f async for f in get_source(source).search(Entity(kind, value), ctx)]
    return asyncio.run(go()), ctx


def test_source_names_are_unique():
    names = [s.name for s in SOURCES]
    assert len(names) == len(set(names))


def test_profiles_by_handle():
    fs, _ = run("interest-profiles", "username", "janedoe", {
        "kaggle.com": {"userName": "janedoe", "displayName": "Jane Doe", "city": "Oslo", "country": "Norway",
                       "organization": "Acme", "gitHubUserName": "jdoe-code", "twitterUserName": "janedoe",
                       "linkedInUrl": "https://www.linkedin.com/in/jane-doe-123"},
        "manifold": {"username": "someoneelse", "name": "Other Person"},           # answers for another account
        "monkeytype": httpx.ConnectError("down"),                                  # one that fails doesn't stop the rest
        "fandom": {"query": {"users": [{"name": "Janedoe", "missing": ""}]}}})
    got = {f.title: f for f in fs}
    assert got["Kaggle name"].value == "Jane Doe" and got["Kaggle location"].value == "Oslo, Norway"
    assert got["Kaggle employer"].value == "Acme"
    assert [str(p) for p in got["Kaggle linked github handle"].pivots] == ["username:jdoe-code"]
    assert not got["Kaggle linked x handle"].pivots                                # the handle being searched already
    assert not any(p.kind == "username" for p in got["Kaggle linked LinkedIn profile"].pivots)
    assert {f.title for f in fs if f.category == "account"} == {"Kaggle"}


def test_package_authors_and_call_signs():
    fs, ctx = run("package-authors", "username", "janedoe", {
        "hex.pm": {"username": "janedoe", "email": "jane@example.org", "full_name": "Jane Doe", "packages": [],
                   "handles": {"GitHub": "https://github.com/jdoe-code"}},
        "nuget": {"data": [{"id": "Thing", "owners": ["someoneelse"], "authors": ["Other Person"]}]}})
    assert {f.title for f in fs if f.category == "account"} == {"Hex.pm"}
    assert any(f.category == "email" and f.value == "jane@example.org" for f in fs)
    assert not any("callook" in u for u, _ in ctx.asked)                           # not the shape of a call sign
    fs, _ = run("package-authors", "username", "W1ABC", {"callook": {
        "status": "VALID", "type": "PERSON", "name": "JANE Q DOE", "current": {"callsign": "W1ABC", "operClass": "EXTRA"},
        "address": {"line1": "", "line2": "NEWINGTON, CT 06111"}, "otherInfo": {"grantDate": "01/01/2020"}}})
    assert "Jane Q Doe" in [f.value for f in fs]


def test_country_codes():
    assert country_name("no") == "Norway" and country_name("XM") is None and country_name("") is None


def test_researcher_profile_keeps_only_the_same_name():
    person = {"full_name": "Jane A. Doe", "social": {"github": "jdoe", "twitter": ["@janedoe"], "profileWebsites": []},
              "employment": [{"institution": "University of Oslo", "title": "Professor", "startYear": "2010", "ongoing": True}],
              "education": [{"institution": "NTNU", "degree": "PhD", "endYear": "2008"}], "timezone": "Europe/Oslo",
              "external_identity": {"ORCID": {"id": "0000-0001-0000-0000"}}}
    fs, _ = run("published-works", "name", "Jane Doe", {"api.osf.io": {"data": [
        {"id": "ab1", "attributes": person, "links": {"html": "https://osf.io/ab1/"}},
        {"id": "ab2", "attributes": {"full_name": "Janet Doe"}}]}})
    got = {f.title: f for f in fs}
    assert got["Employer (OSF)"].value == "University of Oslo" and got["Employer (OSF)"].data["years"] == "2010-now"
    assert got["Education (OSF)"].value == "NTNU"
    assert str(got["OSF linked twitter handle"].pivots[0]) == "username:janedoe"
    assert not any("ab2" in (f.url or "") for f in fs)


def test_sport_results():
    csv = ("Name,Age,Country,State,Date,MeetName,MeetTown,MeetCountry\nJane Doe #1,30.5,USA,NC,2020-01-02,Open,Boise,USA\n"
           "Jane Doe #1,31,USA,NC,2021-03-04,Nationals,Reno,USA\n")
    olympic = """<table><tr><td>1</td><td><a href="/athletes/7">Jane Doe</a></td><td>NOR</td><td>Olympics</td><td>SWM</td>
        <td>2004</td></tr><tr><td>2</td><td><a href="/athletes/8">Janet Dole</a></td><td>USA</td><td>Olympics</td>
        <td>ATH</td><td>2008</td></tr></table>"""
    fs, _ = run("pursuits", "name", "Jane Doe", {
        "liftercsv/janedoe1": Resp(text=csv),
        "openpowerlifting.org/u/janedoe1": Resp(text='<h1>Jane Doe #1<a href="https://instagram.com/janelifts/">x</a></h1>'),
        "openpowerlifting.org/u/janedoe": Resp(text='<a href="/u/janedoe1">1</a>'),
        "olympedia": Resp(text=olympic),
        "uschess": {"items": [{"id": "1", "firstName": "Jane", "lastName": "Doe", "stateRep": "ME",
                               "ratings": [{"ratingSystem": "R", "rating": 1500}]}]}})
    pages = {f.url for f in fs if f.category == "account"}
    assert pages == {"https://www.openpowerlifting.org/u/janedoe1", "https://www.olympedia.org/athletes/7",
                     "https://ratings.uschess.org/player/1"}
    values = {f.title: f.value for f in fs}
    assert values["OpenPowerlifting age"] == "31 in 2021" and values["OpenPowerlifting linked instagram handle"] == "janelifts"
    assert values["Olympedia sport"] == "Swimming" and values["US Chess rating"] == "regular 1500"


def test_legal_forms_of_the_new_registers():
    assert registered_in("Acme s.r.o.") == registered_in("Acme, spol. s r.o.") == registered_in("Acme a.s.") == "CZ"
    assert registered_in("Acme OÜ") == "EE" and registered_in("SIA Acme") == registered_in("Acme SIA") == "LV"
    assert bare("ESET, spol. s r.o.") == "ESET" and same_company('SIA "Acme"', "Acme SIA")
    assert registered_in("Acme A/S") == "DK" and registered_in("Costas") is None


def test_czech_directors_current_before_former():
    def member(first, last, born, gone=None):
        return {"fyzickaOsoba": {"jmeno": first, "prijmeni": last, "datumNarozeni": born,
                                 "adresa": {"nazevObce": "Praha", "nazevStatu": "Česká republika"}}, "datumVymazu": gone}
    rows = cz_people({"statutarniOrgany": [{"clenoveOrganu": [
        member("JAN", "NOVÁK", "1970-01-02", "2010-05-05"), member("JANA", "NOVÁKOVÁ", "1980-03-04", "2012-01-01"),
        member("JANA", "NOVÁKOVÁ", "1980-03-04")]}]})
    assert [(r["name"], r["role"], r["born"]) for r in rows] == [
        ("Jana Nováková", "director", "1980-03-04"), ("Jan Novák", "former director", "1970-01-02")]


def test_slovak_people():
    rows = sk_people({"stakeholders": [{"personName": {"givenNames": ["Ján"], "familyNames": ["Kováč"]}, "validTo": "2015-01-01"}],
                      "statutoryBodies": [{"personName": {"givenNames": ["Eva"], "familyNames": ["Kováčová"]}}]})
    assert [(r["name"], r["role"]) for r in rows] == [("Eva Kováčová", "director"), ("Ján Kováč", "former partner")]


def test_estonian_page_gives_the_birth_date_but_not_the_personal_code():
    page = """<table><tr><td>Mari Tamm</td><td>48903040000</td><td>Management board member</td><td>01.02.2013</td></tr>
        <tr><td>Mari Tamm</td><td>48903040000</td><td>Estonia</td><td>Control through other means</td></tr>
        <tr><td>John Smith</td><td>05.06.1970</td><td>United Kingdom</td><td>Direct ownership</td></tr>
        <tr><td>Acme OÜ 2</td><td>14166520</td><td>Sole ownership</td></tr></table>"""
    rows = ee_people(page)
    assert rows == [{"name": "Mari Tamm", "role": "board member and beneficial owner", "born": "1989-03-04"},
                    {"name": "John Smith", "role": "beneficial owner", "born": "1970-06-05"}]


def test_latvian_officers():
    assert _lv_name({"name": "Bērziņš Jānis"}) == "Jānis Bērziņš"
    assert _lv_born({"latvian_identity_number_masked": "050389-*****"}) == "1989-03-05"
    assert _lv_born({"latvian_identity_number_masked": "329999-*****"}) is None     # newer codes hold no date
    assert _lv_born({"birth_date": "1990-01-02T00:00:00"}) == "1990-01-02"


def test_us_open_records_are_leads_under_the_same_name():
    fs, ctx = run("us-open-records", "name", "Jane O'Doe", {
        "data.ny.gov": [{"chairman_name": "JANE M O'DOE", "current_entity_name": "ACME INC", "chairman_city": "ALBANY",
                         "chairman_state": "NY", "dos_id": "1"}, {"chairman_name": "JANET O'DOE", "current_entity_name": "X"}],
        "data.wa.gov": [{"firstname": "Jane", "lastname": "O'Doe", "credentialtype": "Registered Nurse License", "birthyear": "1962"}],
        "data.cityofnewyork.us": [{"fiscal_year": y, "agency_name": "PARKS", "first_name": "JANE", "last_name": "O'DOE",
                                   "title_description": "GARDENER", "agency_start_date": "2013-02-04T00:00:00.000"}
                                  for y in ("2023", "2025")]})
    assert len(fs) == 3 and all(f.confidence < 0.5 for f in fs)
    by = {f.title: f for f in fs}
    assert by["Chief executive of a New York company (register)"].data["location"] == "Albany, NY"
    assert by["Health licence, Washington State"].data["born"] == "1962"
    assert by["Works for New York City"].data["year"] == "2025"                    # one job, its latest year
    assert all("O''DOE" in q["$where"] for _, q in ctx.asked)                       # the apostrophe is escaped


def test_abuse_reports():
    fs, _ = run("abuse-reports", "ip", "185.220.101.1", {
        "stopforumspam": {"ip": {"appears": 1, "frequency": 85, "lastseen": "2026-01-02 03:04:05"}},
        "isc.sans.edu": {"ip": {"attacks": None, "threatfeeds": {"torexit": {"lastseen": "2026-01-01"}}, "asabusecontact": "a@example.org"}}})
    assert [f.title for f in fs] == ["Reported for forum spam", "On threat lists (SANS ISC)", "Abuse contact"]
    assert run("abuse-reports", "ip", "192.168.1.1", {})[0] == []
    assert run("abuse-reports", "email", "jane@example.org", {"stopforumspam": {"email": {"appears": 0}}})[0] == []
