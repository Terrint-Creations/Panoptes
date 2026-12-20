"""Schools, degrees, certificates, licences and court records. The people are invented."""
import asyncio
import csv

import pytest

from panoptes.engine import Events
from panoptes.models import Entity, Finding
from panoptes.profile import route
from panoptes.sources import education, justice
from panoptes.sources.base import Context, SearchOptions

JANE = Entity("name", "Jane Testman")


class Reply:
    def __init__(self, data=None, text="", kind="application/json"):
        self._data, self.text, self.status_code, self.headers, self.content = data, text, 200, {"content-type": kind}, text.encode()

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


def ask(monkeypatch, source, entity, answers, module=education, report=None):
    """Runs a source against canned answers, by a piece of the address."""
    async def get(ctx, url, **kw):
        return next((r for part, r in answers.items() if part in url), Reply({}))

    class Ctx(Context):
        async def get(self, url, **kw):
            return await get(self, url, **kw)

        async def post(self, url, **kw):
            return await get(self, url, **kw)
    for mod in ("panoptes.sources.works", "panoptes.sources.homes", "panoptes.sources.community", "panoptes.sources.education", "panoptes.sources.justice"):
        monkeypatch.setattr(f"{mod}.patient_get", get, raising=False)

    async def go():
        ctx = Ctx(None, {}, SearchOptions(), Events())
        ctx.report = report
        return [f async for f in source.search(entity, ctx)]
    return asyncio.run(go())


def test_a_catalogue_entry_is_turned_into_a_name():
    assert education.turned("Testman, Jane Ann, 1956- [Verfasser]") == "Jane Ann Testman"
    assert education.turned("Jane Testman") == "Jane Testman"
    assert justice.turned("TESTMAN, Jane Ann") == "Jane Ann Testman"


def test_degrees_from_orcid_say_where_what_and_when(monkeypatch):
    record = {"activities-summary": {"educations": {"affiliation-group": [{"summaries": [{"education-summary": {
        "department-name": "Physics", "role-title": "PhD", "start-date": {"year": {"value": "2001"}}, "end-date": {"year": {"value": "2005"}},
        "organization": {"name": "Testburg University", "address": {"city": "Testburg", "country": "NO"}},
        "source": {"source-client-id": {"path": "x"}, "source-name": {"value": "Testburg University"}}}}]}]}}, "person": {}}
    found = ask(monkeypatch, education.EducationSource(), JANE, {
        "/record": Reply(record), "expanded-search": Reply({"expanded-result": [{"orcid-id": "0000-0001", "given-names": "Jane", "family-names": "Testman"},
                                                                                {"orcid-id": "0000-0002", "given-names": "Janet", "family-names": "Testman"}]})})
    degree = [f for f in found if f.title == "Education (ORCID)"]
    assert len(degree) == 1 and degree[0].value == "Testburg University"
    assert degree[0].data["role"] == "PhD" and degree[0].data["years"] == "2001-2005" and degree[0].data["confirmed_by"] == "Testburg University"


def test_one_thesis_in_two_catalogues_is_one_thesis(monkeypatch):
    book = {"authors": [{"fullName": "Testman, Jane"}], "mainTitle": "On invented people", "publisher": "Testburg University", "publicationDate": "2005-06-01", "instances": []}
    found = ask(monkeypatch, education.EducationSource(), JANE, {
        "researchProducts": Reply({"results": [book]}),
        "xsearch": Reply({"xsearch": {"list": [{"creator": "Testman, Jane, 1975-", "title": "On invented people", "publisher": "Testburg", "date": "c2005."}]}})})
    theses = [f for f in found if f.title.startswith("Thesis")]
    assert len(theses) == 1 and theses[0].data["date"] == "2005"


def test_a_yearbook_counts_for_more_when_the_age_fits(monkeypatch):
    from panoptes.models import Report
    hit = {"fields": {"title": "Testburg High School Yearbook", "year": 1974, "__href__": "/details/x"}, "highlight": {"text": ["{{{Jane Testman}}}, Otto Prufer"]}}
    answer = {"page_production": Reply({"response": {"body": {"hits": {"total": 1, "hits": [hit]}}}})}
    assert ask(monkeypatch, education.EducationSource(), JANE, answer)[0].confidence == 0.3
    r = Report([JANE])
    r.add(Finding("profile", "Born", "1957-03-02", "t", JANE, 0.8))
    f = ask(monkeypatch, education.EducationSource(), JANE, answer, report=r)[0]
    assert f.confidence == 0.55 and f.data["age_then"] == 17 and "{" not in f.data["snippet"] and f.url == "https://archive.org/details/x"
    next(iter(r.findings.values())).value = "1994"
    assert ask(monkeypatch, education.EducationSource(), JANE, answer, report=r)[0].confidence == 0.22


def test_certificates_with_issuer_and_expiry(monkeypatch):
    found = ask(monkeypatch, education.CertificatesSource(), Entity("username", "janetestman"), {
        "/badges": Reply({"data": [{"id": "1", "issued_at_date": "2019-01-01", "expires_at_date": "2022-01-01", "badge_template": {"name": "Cloud Tester"},
                                    "issuer": {"entities": [{"entity": {"name": "Testcorp"}}]}}]}),
        "credly.com": Reply({"data": {"first_name": "Jane", "last_name": "Testman"}})})
    cert = next(f for f in found if f.title == "Certificate (Credly)")
    assert cert.value == "Cloud Tester" and cert.data["issued_by"] == "Testcorp" and cert.data["expired"]


@pytest.mark.parametrize("title, body, stage", [
    ("Jane Testman Sentenced to Two Years", "", "about a sentence"), ("Testburg Woman Charged with Fraud", "", "about charges, not a conviction"),
    ("Testburg Woman Arrested", "", "about an arrest, not a conviction"), ("Jane Testman Pleads Guilty", "", "about a guilty plea"), ("A new office opens", "", "names them")])
def test_how_far_a_case_had_come(title, body, stage):
    assert justice.stage_of(title, body) == stage


def test_the_texas_prison_list_is_the_newest_and_says_life(monkeypatch):
    sets = {"results": [{"resource": {"id": i, "createdAt": d, "columns_field_name": ["tdcj_number"]}} for i, d in (("old1-old1", "2026-01"), ("new1-new1", "2026-11"))]}
    row = {"name": "TESTMAN,JANE ANN", "tdcj_offense": "FRAUD", "sentence_years": "5555.0", "projected_release": "5555-01-01T00:00:00.000", "sentence_date": "2001-02-03T00:00:00.000"}
    found = ask(monkeypatch, justice.CourtRecordsSource(), JANE, {"catalog/v1": Reply(sets), "new1-new1": Reply([row])})
    f = next(f for f in found if f.title == "In prison, Texas")
    assert f.data["release_expected"] == "never (life)" and f.data["sentence_years"] == "life" and "Jane Ann Testman" in f.value


def test_lists_are_read_by_name_and_keep_the_birth_date(tmp_path):
    src = justice.WatchListsSource()
    path = tmp_path / "x.csv"
    cols = "LASTNAME,FIRSTNAME,MIDNAME,BUSNAME,GENERAL,SPECIALTY,UPIN,NPI,DOB,ADDRESS,CITY,STATE,ZIP,EXCLTYPE,EXCLDATE,REINDATE,WAIVERDATE,WVRSTATE".split(",")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        w.writerow(["TESTMAN", "JANE", "A", "", "NURSE", "", "", "", "19700102", "1 MAIN ST", "TESTBURG", "NY", "1", "1128a1", "20100203", "", "", ""])
        w.writerow(["TESTMAN", "OTTO", "", "", "NURSE", "", "", "", "19700102", "", "TESTBURG", "NY", "1", "1128a1", "20100203", "", "", ""])
    found = src._excluded(path, JANE)
    assert len(found) == 1 and found[0].data["born"] == "1970-01-02" and "convicted" in found[0].data["why"]
    sdn, alt = tmp_path / "sdn.csv", tmp_path / "alt.csv"
    sdn.write_text('1,"PRUFER, Otto","individual","TEST",-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,-0- ,"DOB 02 Jan 1970; nationality Nowhere."\n', encoding="utf-8")
    alt.write_text('1,9,"aka","TESTMAN, Jane",-0- \n', encoding="utf-8")
    hit = src._treasury(sdn, alt, JANE)
    assert hit[0].data["born"] == "02 Jan 1970" and hit[0].data["listed_as"] == "Jane Testman" and hit[0].data["person"] == "Otto Prufer"


@pytest.mark.parametrize("category, title, section", [
    ("profile", "Education (ORCID)", "education"), ("record", "Thesis (doctoral)", "education"), ("record", "Trade licence, Texas", "education"),
    ("profile", "Certificate (Credly)", "education"), ("record", "In prison, Texas", "legal"), ("threat", "UN sanctions list (name match)", "legal"),
    ("record", "Disqualified company director (UK)", "legal"), ("profile", "Convicted of", "legal"), ("record", "UK court judgment, party", "legal"),
    ("record", "Paper or thesis (HAL)", "work"), ("profile", "Employer (ORCID)", "work"), ("profile", "Position held", "work"), ("record", "Police officer, New York City", "work")])
def test_sections(category, title, section):
    assert route(Finding(category, title, "x", "t", JANE, 0.5), set()) == section


def test_icelandic_health_staff_by_name_with_birth_date():
    from panoptes.sources.localpress import IcelandLocalSource
    table = "".join(f"<tr><td>{n}</td><td>{b}</td><td>{j}</td><td>{d}</td><td>-</td></tr>" for n, b, j, d in (
        ("Prófa Ýr Prufudóttir", "02.01.1970", "Hjúkrunarfræðingur", "03.04.1995"), ("Prófa Ýr Prufudóttir", "02.01.1970", "Ljósmóðir", "05.06.1999"),
        ("Prófa Ósk Prufudóttir", "07.08.1980", "Læknir", "01.01.2010")))

    class Ctx:
        async def get(self, url, **kw):
            return Reply(text=f"<table>{table}</table>", kind="text/html")
    found = asyncio.run(IcelandLocalSource()._on_health_staff(Entity("name", "Prófa Ýr Prufudóttir"), Ctx()))
    assert [f.data["occupation"] for f in found if f.category == "record"] == ["Hjúkrunarfræðingur", "Ljósmóðir"]
    assert [f.value for f in found if f.title.startswith("Born")] == ["1970-01-02"]


def test_a_newspaper_from_before_the_birth_is_about_somebody_else():
    from panoptes.sources.library import LibrarySource
    weigh = LibrarySource._weigh
    assert weigh(1931, 1970, 5, 0.4) == (0.12, {"note": "from 1931, before the subject was born (1970): somebody else of the name"})
    assert weigh(1995, 1970, 5, 0.4) == (0.5, {"age_then": 25})
    assert weigh(1931, None, 5, 0.4)[0] == 0.22 and weigh(2015, None, 5, 0.4)[0] == 0.4 and weigh(2015, None, 5000, 0.4)[0] == 0.28


def test_one_programme_kept_twice_is_shown_once(monkeypatch):
    from panoptes.sources import library
    hit = lambda title, text: {"fields": {"title": title, "date": "2020-01-02T00:00:00Z", "year": 2020, "__href__": "/details/x"}, "highlight": {"text": [text]}}
    rows = [hit("Test Hour : TESTTV : January 2, 2020 1pm", "then {{{jane testman}}} said"), hit("Test Hour : TESTTV : January 2, 2020 5pm", "then {{{jane testman}}} said")]
    monkeypatch.setattr(library, "patient_get", lambda ctx, url, **kw: _later(Reply(
        {"response": {"body": {"hits": {"total": 2, "hits": rows if kw["params"].get("service_backend") == "tvs" else []}}}})))
    found = ask(monkeypatch, library.LibrarySource(), JANE, {})
    assert [f.title for f in found] == ["Named on television (subtitles)"] and found[0].data["snippet"] == "then jane testman said"


async def _later(x):
    return x


def test_one_leak_is_one_witness_and_a_summary_is_none():
    from panoptes.correlate import correlate
    from panoptes.models import Report
    from panoptes.profile import build_profile
    r = Report(targets=[Entity("name", "Jane Testman")])
    r.entities = {"name:Jane Testman": (Entity("name", "Jane Testman"), 0, None), "username:jane.testman": (Entity("username", "jane.testman"), 1, "x")}
    mail = Entity("email", "jane.testman@example.org")
    for title, source, target, conf in (("Email made of this name (leak)", "comb-names", "name:Jane Testman", 0.4),
                                        ("Email using this handle (leak)", "comb-username", "username:jane.testman", 0.6)):
        kind, value = target.split(":")
        r.add(Finding("email", title, mail.value, source, Entity(kind, value), confidence=conf, pivots=[mail]))
    correlate(r)
    item = next(i for s in build_profile(r).sections if s.key == "contact" for i in s.items if i.value == mail.value)
    assert item.confidence == 0.6 and item.status == "possible" and item.independent == 1


def test_mailboxes_for_machines_are_not_contacts():
    from panoptes.sources.base import mail_robot
    assert all(map(mail_robot, ("dmarcreports@example.org", "dmarc_agg@example.org", "rua@example.org", "postmaster@example.org")))
    assert not any(map(mail_robot, ("jane@example.org", "ruth@example.org", "re@example.org")))


def test_the_date_format_x_uses_is_read():
    from panoptes.profile import parse_date
    assert parse_date("Thu Oct 31 19:02:04 +0000 2013") == "2013-10-31"


def test_a_program_is_not_an_author_and_a_headline_is_not_an_address():
    from panoptes.sources.files import metadata_findings
    from panoptes.sources.sitereader import ADDRESS, HEADLINE
    got = metadata_findings({"meta": {"Author": "Jane Testman", "Creator": "CorelDRAW X6"}}, Entity("domain", "example.org"), "harvester", None)
    assert {f.title: f.category for f in got} == {"Author": "person", "Creator": "software"}
    assert HEADLINE.search("Jane on Radio 4 - Start The Week") and ADDRESS[0].match("Testgata 12 - Reykjavík") and not HEADLINE.search("Testgata 12 - Reykjavík")


def test_quoted_code_is_not_a_link_page():
    from panoptes.sources.social import is_link_page
    assert not is_link_page("// arguments in regs[0..7]. https://example.org/x") and is_link_page("https://linktr.ee/testhandle")


def test_a_link_page_with_one_broken_link_still_gives_the_others(monkeypatch):
    from panoptes.sources import social
    page = type("R", (), {"status_code": 200, "text": '<a href="http://[0..7]/x"></a><a href="https://example.org/jane">x</a>'})()

    class Ctx:
        shared = {}

        async def get(self, url, **kw):
            return page
    link = Finding("account", "Linktree", "https://linktr.ee/testhandle", "accounts", Entity("username", "testhandle"), 0.9, "https://linktr.ee/testhandle")
    monkeypatch.setattr(social, "findings_for", lambda ctx, e, *a: [link])
    cls = next(c for c in vars(social).values() if getattr(c, "name", "") == "link-pages")

    async def go():
        return [f async for f in cls().search(Entity("username", "testhandle"), Ctx())]
    assert [f.value for f in asyncio.run(go())] == ["https://example.org/jane"]


def test_every_form_of_an_icelandic_name_is_asked_at_once():
    from panoptes.names import only_these
    from panoptes.sources import nordic
    asked, together = [], []

    class Paper(nordic._People):
        name = "paper"
        countries = {"IS"}
        unknown = True

        async def _on_paper(self, e, ctx):
            asked.append(e.value)
            await asyncio.sleep(0.05)
            together.append(len(asked))
            return [self._f(e, "news", "Paper", e.value, None, 0.5, person=e.value)]
    ctx = type("C", (), {"knowledge": None})()

    async def go(name):
        return [f async for f in Paper().search(Entity("name", name), ctx)]
    found = {f.value: f for f in asyncio.run(go("Dagur Bragasson Testowski"))}
    assert set(found) == {"Dagur Bragasson Testowski", "Dagur Bragason Testowski", "Dagur Bragason", "Dagur Testowski"} and together[0] == 4
    assert found["Dagur Bragason"].confidence < found["Dagur Bragason Testowski"].confidence == 0.5
    assert all(f.target.value == "Dagur Bragasson Testowski" for f in found.values())
    try:
        only_these(["Dagur Bragasson Testowski"])
        assert {f.value for f in asyncio.run(go("Dagur Bragasson Testowski"))} == {"Dagur Bragasson Testowski", "Dagur Bragason Testowski"}
    finally:
        only_these([])


def test_kattis_ranking_gives_the_university(monkeypatch):
    from panoptes.sources import olympiads
    pages = {"ranklist/countries": '"text": "Testland", "url": "\\/countries\\/TST" } , {', "countries/TST":
             '<tr><td>7</td><td><a href="/users/jane" title="Jane Testman">Jane Testman</a></td><td></td><td>Sample University</td><td>1,234.5</td></tr>'}

    async def get(ctx, url, **kw):
        return type("R", (), {"status_code": 200, "text": next(v for k, v in pages.items() if url.endswith(k))})()
    monkeypatch.setattr(olympiads, "patient_get", get)
    monkeypatch.setattr(olympiads, "country_name", lambda cc: "Testland")

    class Ctx:
        knowledge = type("K", (), {"country_code": lambda self: "TS"})()

        async def once(self, key, make):
            return await make()
    found = asyncio.run(olympiads.OlympiadSource()._on_kattis(JANE, Ctx()))
    assert [f.value for f in found] == ["Jane Testman · Sample University · 1,234.5 points · no. 7 in Testland"]
