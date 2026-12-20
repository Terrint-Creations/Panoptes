"""Iceland, the Nordic countries, the EU, forums and email traces: what the readers keep, with made-up people."""
import asyncio
import json

import pytest

from panoptes.models import Entity
from panoptes.sources import get_source, nordic
from panoptes.sources.forums import _fits
from panoptes.sources.nordic import _members, _ms_date, concerns, court_role, mentions
from test_more_places import Ctx as _Ctx, Resp


class Ctx(_Ctx):
    async def post(self, url, **kw):
        self.asked.append((url, kw.get("json") or {}))
        return next((a if isinstance(a, Resp) else Resp(a) for part, a in self.pages.items() if part in url), Resp({}, status=404))


class Known:
    def __init__(self, cc):
        self.cc = cc

    def country_code(self):
        return self.cc

    def countries(self, hints=True):
        return [self.cc] if self.cc else []


@pytest.fixture(autouse=True)
def _fresh():
    nordic._PAGES.clear()


def run(source, value, pages, kind="name", cc=None, only=None):
    ctx = Ctx(pages)
    ctx.knowledge = Known(cc) if cc else None

    async def go():
        s = get_source(source)
        if only:
            return await getattr(s, only)(Entity(kind, value), ctx)
        return [f async for f in s.search(Entity(kind, value), ctx)]
    return asyncio.run(go()), ctx


def test_icelandic_names_are_found_in_any_case():
    assert mentions("gegn Jóni Páli Testssyni", "Jón Testsson")
    assert mentions("Önnu Dæmisdóttur var dæmt", "Anna Dæmisdóttir")
    assert not mentions("Jón Prufuson og Páll Testsson", "Anna Testsson")
    assert mentions("krafa Birni Testssyni í hag", "Björn Testsson") and mentions("af Höllu Testsdóttur", "Halla Testsdóttir")
    assert not mentions("Jónína Testsdóttir", "Jón Testsson")


def test_court_role():
    title = "Prufa ehf. (Jón Testsson lögmaður) gegn Önnu Dæmisdóttur (Páll Sýnisson lögmaður)"
    assert court_role(title, "Anna Dæmisdóttir") == "party"
    assert court_role(title, "Jón Testsson") == "lawyer"
    assert court_role(title, "Karl Hvergison") == "named in the judgment"


def test_courts_are_labelled_and_say_how_many_there_are():
    got, _ = run("iceland", "Anna Dæmisdóttir", {"island.is/api": {"data": {"webVerdicts": {"total": 40, "items": [
        {"id": "g-1", "title": "A ehf. (X lögmaður) gegn Önnu Dæmisdóttur", "court": "Landsréttur", "caseNumber": "1/2020",
         "verdictDate": "2020-02-03T00:00:00Z", "presentings": "Um prufu."}]}}}}, only="_on_courts")
    assert got[0].title == "Court judgment, party (Landsréttur)" and got[0].data["date"] == "2020-02-03"
    assert got[0].url == "https://island.is/domar/g-1" and got[-1].value == "40 judgments"


def test_icelandic_sources_only_run_for_iceland():
    assert concerns(Ctx({}), "Anna Dæmisdóttir", {"IS"}, False)
    assert not concerns(Ctx({}), "John Smith", {"IS"}, False)
    c = Ctx({})
    c.knowledge = Known("IS")
    assert concerns(c, "John Smith", {"IS"}, False)             # foreigners live there too
    c.knowledge = Known("US")
    assert not concerns(c, "John Smith", {"NO"}, True)
    assert concerns(c, "Lars Andersson", {"SE"}, True)          # moved away, still in the records at home


def test_althingi_life_history():
    got, _ = run("iceland", "Anna Dæmisdóttir", {
        "lifshlaup": Resp(text="<lífshlaup><fjölskylda><![CDATA[Fædd 1. mars 1970.]]></fjölskylda><menntun><![CDATA[BA-próf.]]>"),
        "thingmenn/": Resp(text="<þingmaður id='7'>\n<nafn>Anna Dæmisdóttir</nafn>\n<fæðingardagur>1970-03-01</fæðingardagur>")},
        only="_on_althingi")
    said = {f.title: f.value for f in got}
    assert said["Alþingi born"] == "1970-03-01" and said["Alþingi education"] == "BA-próf."


def test_library_pages_split_namesakes_by_birth_year_and_claim_no_country():
    def doc(who, title):
        return {"pnx": {"display": {"creator": [who], "title": [title], "creationdate": ["2001"]}}}
    got, _ = run("iceland", "Anna Dæmisdóttir", {"leitir.is": {"docs": [
        doc("Anna Dæmisdóttir 1950- höfundur$$QAnna Dæmisdóttir", "Bók"), doc("Anna Dæmisdóttir 1980- höfundur$$QAnna Dæmisdóttir", "Ritgerð"),
        doc("Anna Prufudóttir 1980- höfundur$$QAnna Prufudóttir", "Annað")]}}, only="_on_library")
    assert sorted(f.value for f in got if f.title.endswith("born")) == ["1950", "1980"]
    assert len({f.url for f in got}) == 2 and not any(f.category == "location" for f in got)


def _proff(**page):
    return Resp(text='<a href="/rolle/kari-testmann/oslo/42"></a><script id="__NEXT_DATA__" type="application/json">'
                + json.dumps({"props": {"pageProps": page}}) + "</script>")


def test_company_roles_with_birth_date_address_and_companies():
    person = {"name": "Kari Testmann", "personId": "42", "birthDate": "1980-01-02", "numberOfRoles": 1,
              "postalAddress": {"addressLine": "Prøveveien 1", "zipCode": "0001", "postPlace": "Oslo"}}
    got, _ = run("nordic-people", "Kari Testmann", {
        "/rolle/": _proff(rolePerson={**person, "roles": [{"id": 9, "role": "Styreleder", "name": "Prøve AS"}]}),
        "proff.no/rolles": _proff(rolePersons={"businessPersons": [person, {"name": "Ola Testmann", "personId": "43"}]})},
        only="_on_proff_no")
    said = {f.title: f.value for f in got}
    assert said["Proff.no born"] == "1980-01-02"
    assert said["Address (Proff.no)"] == "Prøveveien 1, 0001 Oslo, Norway"
    assert said["Styreleder (Proff.no)"] == "Kari Testmann - Styreleder, Prøve AS"
    assert len({f.url for f in got}) == 1                       # all on one page, so one person decides them all


def test_folketing_reads_the_biography():
    bio = ("<born>01-02-1970</born><party>Prøvepartiet</party><education>Cand.test., 1995</education>"
           "<emails><email>kt@ft.example</email></emails>")
    got, _ = run("nordic-people", "Karen Testesen", {"oda.ft.dk": {"value": [{"navn": "Karen Testesen", "biografi": bio}]}},
                 only="_on_folketing")
    said = {f.title: f.value for f in got}
    assert said["Folketinget born"] == "01-02-1970" and said["Folketinget education"] == "Cand.test., 1995"
    assert said["Email (Folketinget)"] == "kt@ft.example"


def test_dates_and_member_lists():
    assert _ms_date("/Date(-279334800000+0100)/") == "1961-02-24" and _ms_date(None) == ""
    xml = "<meps><mep><fullName>Anna TEST</fullName><id>5</id><country>Malta</country></mep></meps>"
    js = json.dumps({"list": [{"fullName": "Anna TEST", "persId": "5", "countryLabel": "Malta"}]})
    for raw in (xml, js):
        assert _members(raw)[0]["id"] == "5" and _members(raw)[0]["country"] == "Malta"
    assert _members("") == []


def test_one_source_failing_does_not_stop_the_others():
    got, _ = run("europe-people", "Anna Test", {"europarl": Resp(text="<broken", status=200), "lobid": {"member": [
        {"id": "https://d-nb.info/gnd/1", "preferredName": "Test, Anna", "dateOfBirth": ["1970"],
         "placeOfActivity": [{"label": "Berlin"}]}]}})
    assert {f.value for f in got if f.title.endswith("born")} == {"1970"}


def test_forum_profiles_keep_only_the_exact_handle():
    user = {"username": "janedoe", "name": "Jane Doe", "location": "Oslo", "website": "https://jane.example",
            "created_at": "2019-01-02T00:00:00Z", "avatar_template": "/letter_avatar/janedoe/{size}/1.png"}
    got, _ = run("forum-profiles", "janedoe", {"discuss.python.org": {"user": user},
                                               "forum.arduino.cc": {"user": {**user, "username": "janedoe2"}}}, "username")
    assert {f.title for f in got} == {"Python forum", "Python forum name", "Python forum location", "Python forum website"}


def test_paper_line_with_several_addresses_gives_only_its_owner():
    assert _fits("Edda I Prufu", "edda.prufu@x.example") and not _fits("Anna Prufu", "edda.prufu@x.example")
    line = "Test Institute. Electronic address: edda.prufu@x.example; anna.prufu@x.example."
    author = [{"firstName": n, "lastName": "Prufu", "authorAffiliationDetailsList": {"authorAffiliation": [{"affiliation": line}]}}
              for n in ("Edda", "Anna")]
    got, _ = run("email-traces", "edda.prufu@x.example", {"europepmc": {"hitCount": 1, "resultList": {"result": [
        {"id": "1", "source": "MED", "title": "On tests", "authorList": {"author": author}}]}}}, "email")
    assert [f.value for f in got if f.title == "Research paper name"] == ["Edda Prufu"]


def test_hacker_news_author_who_keeps_giving_out_an_address():
    hits = [{"objectID": str(i), "author": "jd", "comment_text": "write to jane@x.example"} for i in range(3)]
    got, _ = run("email-traces", "jane@x.example", {"hn.algolia": {"hits": hits}}, "email", only="_on_hackernews")
    assert got[-1].data["username"] == "jd" and got[-1].category == "account"
    got, _ = run("email-traces", "jane@x.example", {"hn.algolia": {"hits": hits[:1]}}, "email", only="_on_hackernews")
    assert all(f.category == "web" for f in got)


def test_german_file_names_the_country_by_its_code():
    got, _ = run("europe-people", "Anna Test", {"lobid": {"member": [{
        "id": "https://d-nb.info/gnd/1", "preferredName": "Test, Anna",
        "geographicAreaCode": [{"id": "https://d-nb.info/standards/vocab/gnd/geographic-area-code#XA-IS", "label": "Island"}]}]}},
        only="_on_gnd")
    assert [f.value for f in got if f.category == "location"] == ["Iceland"]
