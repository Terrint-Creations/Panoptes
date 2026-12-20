"""Names in quotation marks, names in every alphabet, registers and ID numbers around the world. Invented people only."""
import asyncio
import datetime as dt

import httpx
import pytest

from panoptes import names, scripts
from panoptes.detect import parse_target
from panoptes.idworld import luhn, world_readings
from panoptes.models import Entity, Finding, Report
from panoptes.sources import get_source, homes, justice, property as owners_of, world, worldprofiles
from panoptes.sources.synthesis import _name_origin
from panoptes.sources.works import same_person


class Ctx:
    knowledge = report = clock = None

    def __init__(self, pages=None):
        self.pages, self.asked, self.logs, self.locks, self.options, self.shared = pages or {}, [], [], {}, {}, {}

    async def get(self, url, **kw):
        self.asked.append((url, kw))
        hit = next((v for k, v in self.pages.items() if k in url or k in str(kw.get("params"))), (404, ""))
        status, body = hit if isinstance(hit, tuple) else (200, hit)
        data = {"json": body} if isinstance(body, (dict, list)) else {"content": body.encode()}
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


@pytest.fixture
def only():
    """Names in quotation marks for one test."""
    token = names.QUOTED.set(names.QUOTED.get())
    yield names.only_these
    names.QUOTED.reset(token)


# ------------------------------------------------------------------------------------------------ "that name only"
@pytest.mark.parametrize("typed, value, exact", [
    ('"Jane Testman"', "Jane Testman", True), ("“Jane Testman”", "Jane Testman", True), ("„Jane Testman“", "Jane Testman", True),
    ("«Jane Testman»", "Jane Testman", True), ("Jane Testman", "Jane Testman", False), ('"jdoe_test"', "jdoe_test", False)])
def test_quotation_marks_mean_that_name(typed, value, exact):
    e = parse_target(typed)
    assert (e.value, e.exact) == (value, exact)


def test_a_quoted_name_is_the_same_target():
    assert Entity("name", "Jane Testman", exact=True).key() == Entity("name", "Jane Testman").key()


@pytest.mark.parametrize("other", ["Jane Ann Testman", "Jane A. Testman", "Testman, Jane Ann", "JANE ANN TESTMAN"])
def test_names_in_between_are_somebody_else(only, other):
    assert not names.not_the_quoted(other)               # nothing is quoted yet
    only(["Jane Testman"])
    assert names.not_the_quoted(other)


@pytest.mark.parametrize("same", ["Jane Testman", "jane testman", "Testman, Jane", "Dr. Jane Testman", "Jané Testman"])
def test_the_quoted_name_itself_stays(only, same):
    only(["Jane Testman"])
    assert not names.not_the_quoted(same)


def test_the_engine_leaves_them_out_and_counts(only):
    from panoptes.config import Config
    from panoptes.engine import Engine, Events, SearchOptions
    only(["Jane Testman"])
    engine = Engine(Config(), SearchOptions(), Events())
    target = Entity("name", "Jane Testman", exact=True)
    report = Report(targets=[target])
    report.meta["exact_names"] = ["Jane Testman"]

    def seen(who):
        return Finding(category="record", title="Home owned", value=f"{who} · 1 Test St", source="t", target=target, confidence=0.5, data={"person": who})
    assert engine._someone_else(report, seen("Jane Ann Testman")) and not engine._someone_else(report, seen("Jane Testman"))
    engine._add(report, seen("Jane Ann Testman"))
    assert report.meta["left_out"] == 1 and not report.findings


def test_registers_respect_the_quotes(only):
    page = {"result": {"records": [{"ADV_NAME": "JANE ANN TESTMAN"}, {"ADV_NAME": "JANE TESTMAN"}]}}
    ctx = Ctx({"91d80440": page})
    people = {f.data["person"] for f in run("world-registers", "name", "Jane Testman", ctx)}
    assert people == {"Jane Ann Testman", "Jane Testman"}
    only(["Jane Testman"])
    assert {f.data["person"] for f in run("world-registers", "name", "Jane Testman", Ctx({"91d80440": page}))} == {"Jane Testman"}


# ------------------------------------------------------------------------------------------------ every alphabet
@pytest.mark.parametrize("typed, kind", [
    ("山田太郎", "name"), ("김민수", "name"), ("Иван Тестов", "name"), ("株式会社テスト", "company"), ("ООО Тест", "company"), ("PT Uji Coba Tbk", "company"),
    ("Prufa d.o.o.", "company"), ("CV Testman", "name"), ("Bo Ao", "name")])
def test_what_a_name_in_another_alphabet_is(typed, kind):
    assert parse_target(typed).kind == kind


@pytest.mark.parametrize("a, b, same", [
    ("Сергей Тестов", "Sergei Testov", True), ("Сергей Тестов", "Sergey Testov", True), ("Сергей Тестов", "Andrei Testov", False),
    ("Тестов Иван Петрович", "Иван Тестов", True), ("山田太郎", "山田 太郎", True), ("山田太郎", "山田花子", False), ("김민수", "김민지", False)])
def test_the_same_person_across_alphabets(a, b, same):
    assert bool(same_person(a, b)) is same


def test_how_a_name_is_written_elsewhere():
    assert scripts.latin_forms("김민수")[0] == "Minsu Kim"
    assert scripts.latin_forms("Иван Тестов") == ["Ivan Testov"]
    assert scripts.home_forms("Ivan Testov") == ["Иван Тестов"]
    assert scripts.home_forms("Ivan Testman") == [] and scripts.latin_forms("Jane Testman") == []


def test_the_other_spelling_is_followed():
    got = run("other-alphabets", "name", "Иван Тестов", Ctx())
    assert [(f.value, [p.value for p in f.pivots]) for f in got] == [("Ivan Testov", ["Ivan Testov"])]
    assert run("other-alphabets", "name", "Jane Testman", Ctx()) == []


@pytest.mark.parametrize("name, country", [("김민수", "KR"), ("דוד טסטמן", "IL"), ("Тарас Шевчук-Ївченко", "UA"), ("やまだ たろう", "JP"), ("Jane Testman", None)])
def test_an_alphabet_says_where_a_name_is_from(name, country):
    assert (_name_origin(name) or (None,))[0] == country


# ------------------------------------------------------------------------------------------------ homes in the United States
@pytest.mark.parametrize("deed, people", [
    ("TESTMAN JANE A & JOHN B", ["Jane A Testman", "John B Testman"]), ("TESTMAN,JANE", ["Jane Testman"]), ("TESTMAN JANE TRUSTEE", ["Jane Testman"]),
    ("TESTMAN JANE ETUX", ["Jane Testman"]), ("TESTMAN JANE AND PROBE RICHARD ALAN", ["Jane Testman", "Richard Alan Probe"]), ("PRUFA HOLDINGS LLC", [])])
def test_who_a_deed_names(deed, people):
    assert owners_of.owners(deed) == people


def test_a_deed_written_first_name_first():
    assert owners_of.owners("Jane Ann Testman", mixed=True) == ["Jane Ann Testman"]


def test_a_home_by_its_owner():
    row = {"OWN_NAME": "TESTMAN JANE & JOHN", "PHY_ADDR1": "12 TEST AVE", "PHY_CITY": "TESTVILLE", "PHY_ZIPCD": 32000.0, "JV": 250000, "ACT_YR_BLT": 1980,
           "OWN_ADDR1": "1 OTHER RD", "OWN_CITY": "ELSEWHERE", "OWN_STATE": "GA", "OWN_ZIPCD": 30000}
    got = run("us-property", "name", "Jane Testman", Ctx({"Florida": {"features": [{"attributes": row}]}}))
    home, post = got
    assert home.data["person"] == "Jane Testman" and home.data["owned_with"] == "John Testman" and home.data["value_usd"] == 250000
    assert home.data["location"].startswith("12 Test Ave, Testville") and home.data["location"].endswith("FL")
    assert post.category == "address" and post.value.startswith("1 Other Rd, Elsewhere, GA")


def test_one_layer_down_is_said_and_the_rest_answer():
    ctx = Ctx({"Florida": (500, ""), "Wisconsin": {"features": []}})
    assert run("us-property", "name", "Jane Testman", ctx) == []
    assert any("Florida" in a[0] and a[1] == "warning" for a in ctx.logs)


def test_dates_as_the_layers_write_them():
    assert owners_of.when(1734411600000) == "2024-12-17" and owners_of.when("6/23/1989") == "1989-06-23"
    assert owners_of.when("20250314") == "2025-03-14" and owners_of.when(None) == ""


# ------------------------------------------------------------------------------------------------ city and state tables
def test_every_table_is_named_once():
    ids = [(t.site, t.id, t.title, t.name) for t in homes.TABLES + tuple(x for _, x in homes.ABROAD) + justice.LICENCES + justice.JUSTICE]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("shown, searched, same", [
    ("Ana María Prufa Gómez", "Ana Prufa", True), ("Ana María Prufa Gómez", "Ana Prufa Gómez", True), ("Ana María Prufa Gómez", "Ana Gómez", True),
    ("Ana María Prufa Gómez", "María Prufa", False), ("Ana Prufa", "Juan Prufa", False)])
def test_two_family_names(shown, searched, same):
    assert homes.spanish_name(shown, searched) is same


def test_a_supplier_in_colombia():
    row = {"nombre": "ANA MARIA PRUFA GOMEZ", "direccion": "Calle 1 # 2-3", "municipio": "Testville", "correo": "ANA@EXAMPLE.COM", "telefono": "3005550100"}
    got = {f.category: f.value for f in run("civic-records", "name", "Ana Prufa", Ctx({"qmzu-gj57": [row]}))}
    assert got["email"] == "ana@example.com" and got["phone"] == "+57 300 5550100" and got["address"].startswith("Calle 1")


def test_an_arrest_is_not_a_conviction():
    row = {"first_name": "JANE", "last_name": "TESTMAN", "offense": "TEST", "arrest_date": "2026-01-02T00:00:00.000"}
    got = run("us-court-and-prison", "name", "Jane Testman", Ctx({"xhwt-7h2h": [row]}))
    assert "not a conviction" in got[0].data["note"]


# ------------------------------------------------------------------------------------------------ registers worldwide
@pytest.mark.parametrize("shown, searched, same", [
    ("TEST MEI LING (JANE)", "Test Mei Ling", True), ("Mei Ling Test", "Test Mei Ling", True), ("Jane Testman", "Testman Jane", True),
    ("TEST MEI LING (JANE)", "Test Wei Ling", False), ("Jane Testmanson", "Jane Testman", False)])
def test_names_in_either_order(shown, searched, same):
    assert world.fits(shown, searched) is same


def test_hebrew_registers_only_for_hebrew_names():
    ctx = Ctx()
    run("world-registers", "name", "Jane Testman", ctx)
    assert not any("gov.il" in u for u, _ in ctx.asked) and any("data.gov.au" in u for u, _ in ctx.asked)
    ctx = Ctx({"7e86def9": {"result": {"records": [{"שם פרטי": "דנה", "שם משפחה": "טסטמן", "ישוב": "חיפה", "תאריך קבלת רישיון": "26/12/1990"}]}}})
    got = run("world-registers", "name", "דנה טסטמן", ctx)
    assert got[0].data["date"] == "1990-12-26" and not any("data.gov.au" in u for u, _ in ctx.asked)


def test_a_charity_officer_in_new_zealand():
    row = {"FirstName": "Jane ", "LastName": "Testman", "PositioninOrganisation": "Treasurer", "OfficerStatus": "Past", "PositionAppointmentDate": "2010-07-01T00:00:00Z",
           "Organisations": {"Name": "Prufa Trust", "CharityRegistrationNumber": "CC0", "StreetAddressCity": "Testville"}}
    got = run("world-registers", "name", "Jane Testman", Ctx({"charities.govt.nz": {"d": [row]}}))
    assert got[0].value == "Jane Testman · Treasurer (past) · Prufa Trust · Testville · 2010-07-01"


def test_a_candidate_in_india():
    page = ("<table><tr><td><a href=/Test2024/candidate.php?candidate_id=1 ><b>Jane</b> <b>Testman</b></a></td></tr></table></td><td>TST</td><td>TESTPUR</td>"
            "<td>Test Sabha 2024</td><td> <b> Y </b> </td></tr><tr><td><a href=/Test2024/candidate.php?candidate_id=2 >Jane Other</a></td><td>X</td><td>Y</td><td>Z</td></table></div>")
    got = run("world-registers", "name", "Jane Testman", Ctx({"myneta": page}))
    assert len(got) == 1 and got[0].data["date"] == "2024" and "not convictions" in got[0].data["note"]


def test_a_vacant_seat_is_nobody():
    row = {"公司名稱": "測試股份有限公司", "代表人姓名": "測大明", "統一編號": "00000000", "董監事名單": [{"姓名": "缺額", "職稱": "董事"}, {"姓名": "測小美", "職稱": "董事"}]}
    got = run("world-companies", "company", "測試股份有限公司", Ctx({"ronny.tw": {"data": [row]}}))
    assert {f.value for f in got if f.category == "relationship"} == {"測大明", "測小美"}


# ------------------------------------------------------------------------------------------------ profiles
def test_a_profile_in_japan_with_its_linked_accounts():
    d = {"id": "jdoe_test", "name": "Jane Testman", "location": "Testville", "github_login_name": "jdoe-gh", "twitter_screen_name": "jdoe_test", "items_count": 3}
    got = run("world-profiles", "username", "jdoe_test", Ctx({"qiita.com": d}))
    by = {f.title: f for f in got}
    assert by["Qiita name"].value == "Jane Testman" and by["Qiita linked github"].pivots == [Entity("username", "jdoe-gh")]
    assert by["Qiita linked twitter"].pivots == []


def test_a_site_that_answers_about_somebody_else_is_not_believed():
    ctx = Ctx({"qiita.com": {"id": "somebody"}, "v2ex.com": {"status": "found", "username": "somebody"}, "bgm.tv": {"username": "x"}, "wakatime": {"data": {"profile_url": "https://wakatime.com/@x"}}})
    assert run("world-profiles", "username", "jdoe_test", ctx) == []


def test_text_the_site_wrote_itself_is_not_a_bio():
    feed = "<rss><channel><title><![CDATA[jdoe]]></title><description><![CDATA[jdoe님의 블로그입니다.]]></description><generator>Naver Blog</generator></channel></rss>"
    got = run("world-profiles", "username", "jdoe_test", Ctx({"rss.blog.naver.com": feed}))
    assert [f.title for f in got] == ["Naver Blog", "Naver Blog title"]


def test_meta_tags_however_they_are_written():
    page = """<meta content='A &amp; B' property='og:title'><meta name="description" content="it's here" data-x="">"""
    assert worldprofiles.metas(page) == {"og:title": "A & B", "description": "it's here"}


# ------------------------------------------------------------------------------------------------ ID numbers. Made up, or the registers' own published examples
def digit(body, ok):
    return next(body + d for d in "0123456789" if ok(body + d))


def test_numbers_that_carry_a_birth_date():
    za = digit("000101500008", luhn)
    r = {x["country"]: x for x in world_readings(za)}["ZA"]
    assert (r["born"], r["sex"], r["note"]) == ("2000-01-01", "male", "a citizen")
    assert {x["country"]: x["born"] for x in world_readings("11010519491231002X")} == {"CN": "1949-12-31"}
    assert {x["place"] for x in world_readings("880512-14-5677")} == {"Kuala Lumpur"}
    assert world_readings("HEGG560427MVZRRL04")[0]["place"] == "Veracruz"


def test_a_wrong_check_digit_is_no_number():
    assert not world_readings("110105194912310021") and not world_readings("HEGG560427MVZRRL05") and not world_readings("12345678A")


@pytest.mark.parametrize("typed, kind", [
    ("11.222.333/0001-81", "id-number"), ("219-09-9999", "id-number"), ("cpf: 11144477735", "id-number"), ("12345678Z", "id-number"), ("555-123-4567", "phone"),
    ("020 7946 0958", "phone"), ("4111111111111111", "phone"), ("user1234", "username"), ("AB12 CDE", "plate"), ("210-1234-5678", "phone"), ("10000000146", "phone"),
    ("490154203237518", "phone"), ("1HGCM82633A004352", "vin")])
def test_a_number_is_only_taken_for_an_id_when_it_gives_itself_away(typed, kind):
    assert parse_target(typed).kind == kind


def test_a_persons_number_is_never_sent():
    ctx = Ctx()
    got = run("id-numbers", "id-number", "111.444.777-35", ctx)
    assert got and not ctx.asked


def test_a_brazilian_company():
    ctx = Ctx({"brasilapi": {"razao_social": "PRUFA SA", "municipio": "TESTVILLE", "ddd_telefone_1": "1155550100", "qsa": [{"nome_socio": "JANE TESTMAN", "identificador_de_socio": 2}]}})
    got = {f.category: f for f in run("id-numbers", "id-number", "11.222.333/0001-81", ctx)}
    assert got["company"].value == "PRUFA SA" and got["relationship"].pivots == [Entity("name", "Jane Testman")] and got["phone"].value == "+55 11 55550100"


def test_nobody_is_born_tomorrow():
    tomorrow = (dt.date.today() + dt.timedelta(days=1)).strftime("%Y%m%d")
    from panoptes.idworld import born_on
    assert born_on(int(tomorrow[:4]), int(tomorrow[4:6]), int(tomorrow[6:])) is None


def test_state_registers_give_the_address_and_mark_archives():
    page = lambda row: {"result": {"records": [row]}}
    ctx = Ctx({"25608781": page({"Licensee Name": "JANE TESTMAN", "Licence Number": 15, "Licensee Business Address": "9 SAMPLE CLOSE TESTVILLE QLD 4070",
                                 "Licence Class Type": "Builder - Open"}),
               "92549282": page({"Given names": "Jane ", "Last name": "TESTMAN", "Ship": "Goalpara", "Date of arrival": "1884-01-01T00:00:00"}),
               "23172a73": page({"First Name": "Jane", "Last Name": "Testman", "Job Title": "Teacher", "Employer": "Sample Board", "Salary Paid": "101,000.00"})})
    found = {f.title: f for f in run("world-registers", "name", "Jane Testman", ctx)}
    licence, arrived = found["Building licence, Queensland"], found["Arrived in Queensland, 1882-1938"]
    assert "Australia" in found["Address (building licence, Queensland)"].value
    assert "Goalpara" in arrived.value and arrived.confidence < licence.confidence      # an archive is more often an ancestor
    assert "Teacher" in found["Public employee, Ontario"].value


def test_a_page_read_later_is_checked_against_the_quotes(only):
    from panoptes.engine import Engine
    only(["Jane Testman"])
    e = Entity("name", "Jane Testman", exact=True)
    r, u = Report([e]), Entity("username", "janetestman")
    r.meta["exact_names"] = ["Jane Testman"]
    r.add(Finding("account", "Testsite", "https://a.example/janetestman", "accounts", u, 0.9, data={"page_title": "Jane A. Testman | Testsite"}))
    r.add(Finding("account", "Othersite", "https://b.example/janetestman", "accounts", u, 0.9, data={"page_title": "Jane Testman | Othersite"}))
    r.add(Finding("profile", "Testsite display title", "Jane Ann Testman | @janetestman", "profile-metadata", u, 0.8))
    r.add(Finding("relationship", "Child", "Jane Ann Testman", "wikidata", e, 0.8))
    Engine()._leave_out(r)
    assert sorted(f.title for f in r.findings.values()) == ["Child", "Othersite"] and r.meta["left_out"] == 2


def test_a_fact_inside_a_finding_is_not_a_second_witness():
    from panoptes.profile import build_profile
    r = Report([Entity("name", "Jane Testman")])
    for who in ("Jane Testman", "Jane Rose Testman", "Jane Ruth Testman"):
        e = Entity("name", who)
        r.add(Finding("address", "Address (property owner)", "9 Sample Close, Testville", "us-property", e, 0.5, url="https://maps.example/parcels/1"))
        r.add(Finding("record", "Home owned, Testland", f"J Testman · 9 Sample Close, Testville", "us-property", e, 0.55, url="https://maps.example/parcels/1",
                      data={"location": "9 Sample Close, Testville"}))
    item = next(i for s in build_profile(r).sections for i in s.items if i.value == "9 Sample Close, Testville")
    assert item.confidence < 0.56


def test_japanese_and_ukrainian_names_are_read_as_such():
    assert scripts.romaji("しょういちろう") == "shoichiro" and scripts.romaji("いのうえ") == "inoue" and scripts.romaji("まつうら") == "matsuura"
    assert scripts.romaji("はっとり") == "hattori" and scripts.romaji("ゆうこ") == "yuko"
    assert scripts.latin_forms("森杏奈")[0] == "Anna Mori"
    assert scripts.latin_forms("王伟")[0] == "Wang Wei"
    assert scripts.latin_forms("Сергій Тестенко") == ["Serhii Testenko"] and scripts.latin_forms("Сергей Тестов") == ["Sergey Testov"]


def test_a_font_makers_address_is_not_the_site_owners():
    from panoptes.sources.base import code_emails, extract_emails
    page = ("<style>/* Copyright 2012 Sam Testov (sam@fonts.test), with Reserved Font Name */ a{}</style><script>/*! @license by kim@script.test */ var x='info@site.test'</script>"
            "<p>Write to jane@site.test</p>")
    assert extract_emails(page) == {"jane@site.test", "info@site.test"} and code_emails(page) == {"sam@fonts.test", "kim@script.test"}


def test_the_name_in_the_other_alphabet_is_searched_as_the_subjects_own(only):
    from panoptes.engine import Engine
    from panoptes.sources.base import SearchOptions
    e = Entity("name", "Anna Mori", exact=True)
    r = Report([e])
    r.entities[e.key()] = (e, 0, None)
    r.meta["exact_names"] = ["Anna Mori"]
    r.add(Finding("alias", "Name as written at home", "森杏奈", "wikidata", e, 0.6, pivots=[Entity("name", "森杏奈", exact=True)]))
    r.add(Finding("relationship", "Sibling", "Yuko Mori", "wikidata", e, 0.6, pivots=[Entity("name", "Yuko Mori")]))
    options = SearchOptions()
    options.pivot_kinds |= {"name"}
    follow = Engine(options=options)._next_level(r, 0)
    assert [x.value for x, _ in follow] == ["森杏奈"] and not r.meta["speculative"]
    assert "森杏奈" in r.meta["exact_names"]


def test_hong_kong_companies_by_either_name():
    row = {"Brn": "123", "Chinese_Company_Name": "測試有限公司", "English_Company_Name": "TESTMAN TRADING LIMITED", "Date_of_Incorporation": "10-11-2023",
           "Address_of_Registered_Office": "FLAT 1,, 1 TEST STREET, HONG KONG", "Company_Type": "Private company limited by shares"}
    near = dict(row, Brn="124", English_Company_Name="TESTMAN TRADING ASIA LIMITED", Chinese_Company_Name="NULL")
    got = run("world-companies", "company", "Testman Trading Ltd", Ctx({"data.cr.gov.hk": [row, near]}))
    assert [f.data["company_number"] for f in got if f.data.get("country") == "Hong Kong"] == ["123"]
    assert got[0].data["founded"] == "2023-11-10" and got[0].data["location"] == "Flat 1, 1 Test Street, Hong Kong"


def test_an_account_in_the_other_alphabet_is_no_stranger():
    from panoptes.knowledge import Knowledge
    kb = Knowledge()
    kb.add_entity(Entity("name", "손흥민"), user_supplied=True)
    for shown in ("Son HeungMin", "Heung Min Son", "SON HEUNG-MIN", "Son HeungMin(손흥민)🇰🇷"):
        assert kb.name_conflict(shown) is None, shown
    assert kb.name_conflict("Sonny Robinson") and kb.name_conflict("Jake Smith")
    kb = Knowledge()
    kb.add_entity(Entity("name", "John Smith"), user_supplied=True)
    assert kb.name_conflict("Иван Петров") and kb.name_conflict("محمد علي") and kb.name_conflict("山田 太郎")


def test_one_latin_spelling_is_searched_once(only):
    from panoptes.engine import Engine, same_letters
    assert same_letters("Son Heung-min") == same_letters("Heungmin Son") != same_letters("Sonny Robinson")
    e = Entity("name", "손흥민")
    r = Report([e])
    r.entities[e.key()] = (e, 0, None)
    for value, conf in (("Heungmin Son", 0.62), ("Son Heung-min", 0.6)):
        r.add(Finding("alias", "Name in Latin letters", value, "wikidata", e, conf, pivots=[Entity("name", value)]))
    assert len([x for x, _ in Engine()._next_level(r, 0) if x.kind == "name"]) == 1


def test_a_wikidata_entry_is_tied_to_the_subject_as_a_whole():
    from panoptes.knowledge import Knowledge, crosscheck
    e = Entity("name", "Jane Testman")
    r = Report([e])
    r.entities[e.key()] = (e, 0, None)
    r.add(Finding("profile", "Wikidata description", "Jane Testman: a chess player", "wikidata", e, 0.6, data={"wikidata": "Q1"}))
    r.add(Finding("relationship", "Sibling", "Otto Testman", "wikidata", e, 0.6, data={"wikidata": "Q1"}, pivots=[Entity("name", "Otto Testman")]))
    r.add(Finding("relationship", "Sibling", "Olga Testman", "wikidata", e, 0.6, data={"wikidata": "Q2"}, pivots=[Entity("name", "Olga Testman")]))
    kb = Knowledge()
    kb.add_entity(e, user_supplied=True)
    crosscheck(r, kb)
    tied = {f.value: bool(f.data.get("corroborated_by")) for f in r.findings.values()}
    assert tied["Otto Testman"] and not tied["Olga Testman"]


def test_one_person_in_two_alphabets_is_one_person():
    from panoptes.identity import fold, name_evidence, resolve
    def n(a, b):
        return name_evidence(fold(a), fold(b), [])
    assert all(n(*x) >= 2 for x in (("손흥민", "Son HeungMin"), ("손흥민", "Heung min son"), ("岸田文雄", "Fumio Kishida"), ("Павел Дуров", "Pavel Durov"),
                                    ("Son Heung-min", "Heung Min Son"), ("岸田文雄", "岸田 文雄")))
    assert all(n(*x) < 0 for x in (("손흥민", "Jake Smith"), ("손흥민", "김연아"), ("Павел Дуров", "John Smith"), ("岸田文雄", "Taro Yamada")))
    assert n("김연아", "Yuna Kim") == 0                                # the spelling can't decide it
    e = Entity("name", "Anna Mori")
    r = Report([e])
    r.entities[e.key()] = (e, 0, None)
    for host in ("instagram.com/annamori", "x.com/amori_official", "facebook.com/morianna.page"):
        r.add(Finding("account", "Account (Wikidata)", f"https://{host}", "wikidata", e, 0.9, url=f"https://{host}", data={"wikidata": "Q77"}))
    x = Entity("username", "amori_official")
    r.entities[x.key()] = (x, 1, "name:Anna Mori → X / Twitter (Wikidata)")
    r.add(Finding("profile", "X display name", "森杏奈", "x-twitter", x, 0.9, url="https://x.com/amori_official"))
    found = resolve(r)
    assert len(found.people) == 1 and found.people[0].probability > 0.9


def test_handles_come_from_the_latin_form_of_a_name():
    from panoptes.sources.phone import username_candidates
    assert username_candidates("Son Heung-min")[0] == username_candidates("Heungmin Son")[0] == "heungminson"
    assert username_candidates("Anne-Marie Smith")[0] == "annemariesmith"
    e = Entity("name", "손흥민")
    ctx = Ctx()
    ctx.options, ctx.report = __import__("types").SimpleNamespace(name_permutations=False), Report([e])
    ctx.report.entities[e.key()] = (e, 0, None)
    got = list(run("name-usernames", "name", "손흥민", ctx))
    assert got[0].value == "heungminson" and got[0].confidence == 0.65


def test_wikidata_names_kept_for_all_languages():
    from panoptes.sources.people import wd_label
    assert wd_label({"labels": {"mul": {"value": "Jane Testman"}}}) == "Jane Testman"
    assert wd_label({"labels": {"mul": {"value": "Jane T."}, "en": {"value": "Jane Testman"}}}) == "Jane Testman" and wd_label({}) == ""


def test_an_office_is_no_place():
    from panoptes.knowledge import no_place
    assert no_place("The 27th Prime Minister of Australia.") and not no_place("President Street, Testville") and not no_place("Governors Island, New York")


def test_everywhere_is_no_place():
    from panoptes.knowledge import no_place
    for x in ("Везде", "everywhere", "Planet Earth 🌍", "The Internet", "地球", "in your walls", "127.0.0.1", "Überall"):
        assert no_place(x), x
    for x in ("Saint Petersburg", "Home, Pennsylvania", "Mars, PA", "Moon Township", "地球市", "Reykjavík", "Earth, Texas", "Cloud County, Kansas"):
        assert not no_place(x), x
    e = Entity("username", "kx7")
    r = Report([e])
    r.entities[e.key()] = (e, 0, None)
    r.add(Finding("location", "X location", "Везде", "x-twitter", e, 0.9))
    from panoptes.profile import build_profile
    items = [i for s in build_profile(r).sections for i in s.items if i.value == "Везде"]
    assert items and items[0].label == "Location as they put it"          # shown, but not as where they live


def test_a_title_is_no_part_of_the_name():
    from panoptes.identity import resolve
    from panoptes.knowledge import Knowledge
    from panoptes.names import untitled
    for shown, name in (("Sen. Jane Testman", "Jane Testman"), ("Dr. Jane Testman, PhD", "Jane Testman"), ("Prof. Dr. Hans Testmann", "Hans Testmann"),
                        ("Jane Testman GIFs", "Jane Testman"), ("Jane Testman's Closet", "Jane Testman"), ("Dean Testman", "Dean Testman"),
                        ("Major Testman", "Major Testman"), ("Minh Anh Do", "Minh Anh Do")):
        assert untitled(shown) == name
    kb = Knowledge()
    kb.add_entity(Entity("name", "Jane Testman"), user_supplied=True)
    assert kb.name_conflict("Sen. Jane Testman") is None and kb.name_conflict("Sen. Otto Prufer")
    e, u = Entity("name", "Jane Testman"), Entity("username", "janetestman")
    r = Report([e])
    r.entities[e.key()], r.entities[u.key()] = (e, 0, None), (u, 1, "name:Jane Testman → Username candidate")
    for host, shown in (("x.com", "Sen. Jane Testman"), ("bsky.app/profile", "Senator Jane Testman"), ("instagram.com", "Jane Testman")):
        r.add(Finding("account", host, f"https://{host}/janetestman", "accounts", u, 0.9, url=f"https://{host}/janetestman", data={"display_name": shown}))
    assert len(resolve(r).people) == 1


def test_an_article_is_not_the_account_of_whom_it_is_about():
    from panoptes.sources.social_direct import profile_shaped
    assert profile_shaped("https://medium.com/@jtestman") and profile_shaped("https://jtestman.medium.com/")
    assert not profile_shaped("https://otto.medium.com/jane-testmans-best-quotes-bbfb8e655974")
    assert not profile_shaped("https://medium.com/jane-testmans-best-quotes-bbfb8e655974")


def test_example_addresses_are_nobodys():
    from panoptes.sources.base import extract_emails
    assert extract_emails("example@website.com your.name@company.com jane@testman.org info@site.is") == {"jane@testman.org", "info@site.is"}


def test_an_archive_record_from_before_the_birth_is_marked_once_the_year_is_known():
    from panoptes.knowledge import Knowledge, crosscheck
    from panoptes.models import Finding, Report
    ctx = Ctx({"1a61e5ab": {"result": {"records": [{"Given names": "Jane", "Last name": "TESTMAN", "Year": 1867}]}}})
    record = {f.title: f for f in run("world-registers", "name", "Jane Testman", ctx)}["Prisoner, Brisbane Gaol 1850-1901"]
    r, kb = Report(targets=[Entity("name", "Jane Testman")]), Knowledge(0.85)
    r.add(record)
    crosscheck(r, kb)
    assert record.confidence == 0.25 and record.data["date"] == "1867"
    r.add(Finding("profile", "Born", "1970-02-03", "wikidata", Entity("name", "Jane Testman"), 0.9))
    crosscheck(r, kb)
    assert record.confidence == 0.1 and "before the subject was born (1970)" in record.data["note"]


def test_a_site_with_every_guessed_handle_proves_nothing_but_stays_listed():
    from panoptes.knowledge import Knowledge, crosscheck
    from panoptes.models import Finding, Report
    r = Report(targets=[Entity("name", "Jane Testman")])
    handles = ["janetestman", "jane.testman", "jane_testman"]
    r.meta["speculative"] = [f"username:{h}" for h in handles]
    for h in handles:
        r.add(Finding("account", "Yes Site", f"https://yes.example/{h}", "accounts", Entity("username", h), 0.45, f"https://yes.example/{h}"))
    r.add(Finding("account", "Real Site", "https://real.example/jane.testman", "accounts", Entity("username", "jane.testman"), 0.45))
    crosscheck(r, Knowledge(0.85))
    by = {f.value: f for f in r.findings.values()}
    assert len(by) == 4 and by["https://real.example/jane.testman"].confidence == 0.45
    assert all(by[f"https://yes.example/{h}"].confidence == 0.15 for h in handles)


def test_one_letter_too_many_in_a_patronymic_is_the_same_person_also_in_quotes():
    from panoptes.identity import name_evidence
    from panoptes.names import listed_forms, not_the_quoted, only_these, other_middle
    from panoptes.sources.works import same_one
    pairs = (("Dagur Bragasson Testowski", "Dagur Bragason Testowski"), ("Dagur Sturlasson Testowski", "Dagur Sturlason Testowski"),
             ("Dagur Sigurðson", "Dagur Sigurðsson"), ("Dagur Tómason", "Dagur Tómasson"))
    try:
        for quotes in (False, True):
            for typed, right in pairs:
                only_these([typed] if quotes else [])
                assert same_one(right, typed) and not other_middle(typed, right) and not not_the_quoted(right), (typed, quotes)
                assert right in [f for f, _ in listed_forms(typed)], (typed, quotes)
                assert name_evidence(typed.lower(), right.lower(), []) > 0
        only_these(["Dagur Bragasson Testowski"])
        assert not_the_quoted("Dagur Jónsson Testowski") and other_middle("Dagur Bragasson Testowski", "Dagur Jónsson Testowski")
        only_these([])
        assert [f for f, _ in listed_forms("Jane Jackson")] == ["Jane Jackson"]        # no Icelander: nothing to put right
        assert not same_one("Dagur Jónsson", "Dagur Jensson")
    finally:
        only_these([])


def test_a_result_keeps_its_title_when_the_first_link_is_only_the_logo():
    from panoptes.search import parse_links
    page = ('<a href="https://news.example/a"><style>.x{height:1px}</style><img>news.example</a>'
            '<a href="https://news.example/a"><h2>Young writers honoured by the city</h2></a><p>Among them Jane Testman of Sample School</p>'
            '<a href="https://tb-manual.torproject.org/security-settings/#safest">safest</a>')
    got = parse_links(page, "engine.example")
    assert [(x["title"], "Jane Testman" in x["snippet"]) for x in got] == [("Young writers honoured by the city", True)]


def test_a_page_the_engine_gives_is_opened_when_its_preview_does_not_show_the_name(monkeypatch):
    import asyncio
    from panoptes.sources import websearch as w
    pages = {"https://school.example/results": "<title>Contest 2023</title><p>1. Anna Sample</p><p>7. Dagur Bragason Testowski</p>",
             "https://other.example/": "<title>Testowski furniture</title><p>Chairs</p>"}
    asked = []

    async def engine(ctx, query):
        asked.append(query)
        return [{"title": "Contest", "url": u, "snippet": "results"} for u in pages] + [
            {"title": "instagram.com", "url": "https://www.instagram.com/dagur_bt/", "snippet": ""}]
    monkeypatch.setattr(w, "web_search", engine)
    monkeypatch.setattr("panoptes.search.search_every", engine)
    monkeypatch.setattr("panoptes.search.capacity", lambda ctx: "low")

    class Ctx:
        report = knowledge = None
        shared = {"likely-country": "IS"}
        options = type("O", (), {"timeout": 5})()

        def touch(self):
            pass

        async def once(self, key, factory):
            return await factory()

        def log(self, *a):
            pass

        async def get(self, url, **kw):
            return type("R", (), {"status_code": 200, "headers": {"content-type": "text/html"}, "text": pages.get(url, "")})()

    async def go():
        return {f.value: f async for f in w.WebSearchSource().search(Entity("name", "Dagur Bragasson Testowski"), Ctx()) if f.category == "web"}
    found = asyncio.run(go())
    assert found["https://school.example/results"].confidence == 0.55 and "Dagur Bragason" in found["https://school.example/results"].data["snippet"]
    assert "https://other.example/" not in found and found["https://www.instagram.com/dagur_bt/"].confidence == 0.3
    assert any(q.startswith('"Dagur Bragason Testowski" site:.is') for q in asked)      # every query in the right spelling


def test_a_school_written_beside_the_name_is_theirs_and_the_next_one_in_a_list_is_not():
    from panoptes.sources.websearch import school_beside
    jane, dagur = "Jane Testman", "Dagur Bragasson Testowski"
    assert school_beside("3. Jane Testman, Sample High School. 4. Anna Sample, Other School", jane) == "Sample High School"
    assert school_beside("Jane Testman (University of Testland) and Anna", jane) == "University of Testland"
    assert school_beside("Hlíðaskóli. Jane Testman . Other School. Anna Sample", jane) is None
    assert school_beside("Jane Testman, Anna Sample, Other School", jane) is None
    assert school_beside("Dagur Bragason Testowski , Menntaskólanum í Reykjavík. 7. Anna", dagur, "IS") == "Menntaskólinn í Reykjavík"
    assert school_beside("14. Dagur Bragason Testowski MR 15. Anna", dagur, "IS") == "Menntaskólinn í Reykjavík"
    assert school_beside("14. Jane Testman MR 15. Anna", jane) is None


def test_one_page_has_one_address():
    from panoptes.search import _clean
    assert _clean("https://news.example/a/?_t=178.5&utm_source=x") == "https://news.example/a/"
    assert _clean("https://news.example/a?id=4&fbclid=abc") == "https://news.example/a?id=4"
    assert _clean("https://xn--st-2ia.is/b") == "https://stæ.is/b"


def test_a_site_that_cuts_the_username_at_the_dot_shows_somebody_else():
    import asyncio
    from panoptes.sources.accounts import AccountsSource
    from panoptes.sources.sitedb import Probe, Rule
    rule = Rule("db", Probe("https://site.example/{username}"), exists_codes=frozenset({200}))
    site = type("S", (), {
        "name": "Site", "key": "site", "dbs": {"db"}, "tags": set(), "profile_url": "https://site.example/u"})()

    def check(there, name):
        async def fetch(ctx, probe, username, timeout):
            return (200 if there(username) else 404), "", False
        ctx = type("C", (), {"options": type("O", (), {"timeout": 5, "verify": True, "include_disputed": False})(), "shared": {}})()
        return asyncio.run(AccountsSource()._check_site(ctx, site, [rule], name, fetch=fetch))[1]
    assert check(lambda u: u.split(".")[0] == "jane", "jane.testman") is None
    assert check(lambda u: u == "jane.testman", "jane.testman") is not None
    assert check(lambda u: u == "jane", "jane") is not None
