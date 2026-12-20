"""What pages say about a person (reading.py), and which family statements are certain enough to show (family.py)."""
import pytest

from panoptes.family import settle
from panoptes.identity import owners, resolve
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile
from panoptes.reading import own_words, read, school_over

NAME = ["Jane Testman"]
JANE = Entity("name", "Jane Testman")

MISLEADING = """Jane Testman's character is married to Bob Wrong in the series.
Jane Testman and Bob Wrong got divorced, his wife Anna Wrong said.
Jane Testman interviewed Bob Wrong, husband of Anna Wrong.
Bob Wrong, father of Anna Wrong, thanked Jane Testman.
Jane Testman's colleague Bob Wrong is married to Anna Wrong.
Jane Testman's ex-boyfriend denied everything.
"My husband Bob Wrong is great," Anna Wrong told Jane Testman.
Jane Testman's brother-in-law Bob Wrong came.
Jane Testman's godfather Bob Wrong came.
Jane Testman's stepson Bob Wrong came.
Was Jane Testman married to Bob Wrong?
Is Jane Testman married to Bob Wrong?
If Jane Testman married Bob Wrong, it would be news.
Jane Testman married Bob Wrong and Anna Wrong in a ceremony at the church.
Reverend Jane Testman married Bob Wrong to Anna Wrong on Saturday.
Jane Testman and partner Bob Wrong opened a law firm.
Jane Testman, business partner of Bob Wrong, agreed.
Jane Testman and dance partner Bob Wrong won the cup.
Jane Testman is the daughter of a miner.
Jane Testman, daughter of Testville, returned home.
Jane Testman's father Christmas outfit was a hit.
Jane Testman, son of Sam Records, released an album.
Jane Testman is married to Music Theory.
Jane Testman's husband New York Yankees fan said.
Jane Testman's partner Example Group Ltd agreed.
Jane Testman's doubles partner, Bob Wrong, was injured.
Jane Testman’s lawyer Bob Wrong, husband of Anna Wrong, spoke.
Jane Testman and Bob Wrong's wife Anna Wrong met.
Jane Testman, sister of Mercy Hospital, spoke.
Jane Testman, whose husband's boss is Bob Wrong, spoke.
Jane Testman's late-night partner, Bob Wrong, hosts.
Jane Testman with her son Bob Wrong's friend Al Wrong.
Jane Testman is single parent.
Jane Testman is engaged in politics.
Jane Testman is single-handedly running it.
Jane Testman is married with the idea."""


@pytest.mark.parametrize("line", MISLEADING.splitlines())
def test_a_sentence_about_somebody_elses_family_says_nothing(line):
    assert [x for x in read(line, NAME) if x.kind in ("family", "marital")] == []


@pytest.mark.parametrize("line, relation, who", [
    ("Jane Testman married John Example in 2012.", "spouse", "John Example"),
    ("John Example, husband of Jane Testman, spoke.", "spouse", "John Example"),
    ("Jane Testman’s husband, John Example, spoke.", "spouse", "John Example"),
    ("Jane Testman's mother, Mary Testman, spoke.", "parent", "Mary Testman"),
    ("Jane Testman's son Tom Example, 25, won.", "child", "Tom Example"),
    ("Jane Testman and her partner Sam Example live in Testville.", "partner", "Sam Example")])
def test_plain_statements_of_family_are_read(line, relation, who):
    assert [(x.role, x.value) for x in read(line, NAME) if x.kind == "family"] == [(relation, who)]


@pytest.mark.parametrize("line, kind, role, org, past", [
    ("Jane Testman, head of sales at Testco Ltd, spoke.", "job", "head of sales", "Testco Ltd", False),
    ("Jane Testman, who previously worked at Old Firm, left.", "job", "", "Old Firm", True),
    ("Jane Testman was a teacher at Sample High School until 2012.", "job", "teacher", "Sample High School", True),
    ("Testco has appointed Jane Testman as chief financial officer.", "job", "chief financial officer", "Testco", False),
    ("Jane Testman, mayor of Testville, opened the bridge.", "office", "mayor", "Testville", False),
    ("Jane Testman, treasurer of the Testville Chess Club, won.", "member", "treasurer", "Testville Chess Club", False),
    ("Jane Testman flew to New Zealand in 2021.", "trip", "2021", "New Zealand", False)])
def test_jobs_offices_clubs_and_journeys_are_read(line, kind, role, org, past):
    assert [(x.kind, x.role, x.value, x.past) for x in read(line, NAME)] == [(kind, role, org, past)]


@pytest.mark.parametrize("line", ["Jane Testman thanked the CEO of Wrongco.", "Jane Testman, Anna Wrong, director of Wrongco, and others.",
                                  "Jane Testman joined Anna Wrong on stage.", "Jane Testman left Testville in 2010.", "Jane Testman went to Sample School."])
def test_what_is_no_job_and_no_journey(line):
    assert read(line, NAME) == []


def test_a_list_puts_people_under_the_school_above_or_below_them():
    above = "Winners 2022:\nSample School\nAnna Roe; Bob Roe\nOak School\nJane Testman\nElm School\nCarl Roe\nThe award was given for the sixteenth time this year."
    below = "Winners:\nAnna Roe\nSample School\nJane Testman\nOak School\nCarl Roe\nElm School\nThe award was given for the sixteenth time this year."
    assert school_over(above, NAME) == "Oak School" == school_over(below, NAME)
    assert school_over("Sample School\nJane Testman\nOak School", NAME) is None            # can be read both ways


def claim(value, relation, url, tied=True, quote=None, **more):
    data = {"relation": relation, "quote": quote or f"{value} {url}", **({"also_on_page": ["work 'Testco'"]} if tied else {}), **more}
    return Finding("family", "Said to be family", value, "page-facts", JANE, 0.4, url, data=data)


def shown(*claims, name=JANE):
    r = Report(targets=[name])
    r.entities[name.key()] = (name, 0, None)
    for c in claims:
        c.target = name
        r.add(c)
    return {(f.title, f.value) for f in settle(r, resolve(r)).shown}, r


def test_one_page_is_never_enough_for_family():
    got, r = shown(claim("John Example", "spouse", "https://a.example/1"))
    assert got == set()
    p = build_profile(r, final=True)
    assert p.section("family") is None and any("left out" in i.label for i in p.section("insights").items)
    assert not any("John Example" in i.value for s in p.sections for i in s.items)


def test_family_is_shown_when_separate_sites_agree_and_the_pages_are_about_the_subject():
    two = [claim("John Example", "spouse", f"https://{x}.example/1") for x in "ab"]
    assert shown(*two)[0] == {("Spouse", "John Example"), ("Marital status", "married")}
    assert shown(*[claim("John Example", "spouse", f"https://{x}.example/1", tied=False) for x in "ab"])[0] == set()
    assert shown(*[claim("John Example", "spouse", f"https://{x}.example/1", quote="the same agency text") for x in "abc"])[0] == set()
    assert shown(*[claim("John Example", "spouse", f"https://a.example/{x}") for x in "123"])[0] == set()


def test_contradictions_leave_family_out():
    johns = [claim("John Example", "spouse", f"https://{x}.example/1") for x in "ab"]
    peters = [claim("Peter Other", "spouse", f"https://{x}.example/1") for x in "cd"]
    assert shown(*johns, *peters)[0] == set()
    helgi = Entity("name", "Dagur Helgason")
    fits = [claim("Helgi Testsson", "parent", f"https://{x}.example/1") for x in "ab"]
    doesnt = [claim("Bragi Testsson", "parent", f"https://{x}.example/1") for x in "ab"]
    assert shown(*fits, name=helgi)[0] == {("Parent", "Helgi Testsson")}
    assert shown(*doesnt, name=helgi)[0] == set()


def test_guesses_from_a_shared_surname_or_address_are_not_family():
    guess = Finding("relationship", "Same family name (register), possibly a relative", "Bob Testman", "x", JANE, 0.9, "https://a.example/b")
    broker = [Finding("relationship", f"Relative ({s})", "Bob Testman", s, JANE, 0.9, f"https://{s}.example/b") for s in ("one", "two", "three")]
    house = Finding("relationship", "Listed at the same address (register), very likely a brother", "Tom Testman", "x", JANE, 0.6, "https://a.example/c")
    got, r = shown(guess, house, *broker)
    assert got == set()
    assert [(i.label, i.value) for i in build_profile(r, final=True).section("associates").items] == [("Listed at the same address (register)", "Tom Testman")]


def test_a_child_under_eighteen_is_named_as_the_page_says():
    got, _ = shown(*[claim("Tom Example", "child", f"https://{x}.example/1", minor=True) for x in "ab"])
    assert got == {("Child", "Tom Example (under 18, as the page says)")}


def test_own_words_count_only_on_their_own_page():
    said = own_words("Engineer. Married to Anna Example. Dad of two.")
    assert [(x.kind, x.value) for x in said] == [("family", "Anna Example"), ("marital", "married"), ("children", "two")]
    assert own_words("Not married, no kids") == []


def test_an_office_is_shown_as_an_office_and_never_as_home():
    r = Report(targets=[JANE])
    r.entities[JANE.key()] = (JANE, 0, None)
    r.add(Finding("location", "X location", "Mayor of Testville", "x", JANE, 0.8, "https://x.example/jane"))
    r.add(Finding("address", "Practice address (register)", "1 Sample Street, Testville", "y", JANE, 0.8, "https://y.example/jane"))
    p = build_profile(r, final=True)
    assert [(i.label, i.value) for i in p.section("work").items] == [("Office (as their profile puts it)", "Mayor of Testville")]
    assert [(i.label, i.value) for i in p.section("places").items] == [("Office address", "1 Sample Street, Testville")]
    assert not p.headline["place"]


def test_past_and_present_employers_are_told_apart():
    r = Report(targets=[JANE])
    r.entities[JANE.key()] = (JANE, 0, None)
    r.add(Finding("profile", "Employer (ORCID)", "Old Firm", "a", JANE, 0.8, "https://a.example/j", data={"years": "2001-2009"}))
    r.add(Finding("profile", "Employer (ORCID)", "Testco", "a", JANE, 0.8, "https://a.example/j", data={"years": "2010-now"}))
    r.add(Finding("profile", "Works at (named on a page)", "Testco \u00b7 head of sales", "b", JANE, 0.5, "https://b.example/j", data={"organisation": "Testco"}))
    got = {(i.label, i.value): sorted(i.sources) for i in build_profile(r, final=True).section("work").items}
    assert got == {("Past employer", "Old Firm"): ["a"], ("Employer", "Testco"): ["a", "b"]}


def test_contests_abroad_are_journeys_and_never_a_home():
    r = Report(targets=[JANE])
    r.entities[JANE.key()] = (JANE, 0, None)
    r.add(Finding("record", "Contestant, Sample Olympiad", "Jane Testman \u00b7 2019", "o", JANE, 0.7, "https://o.example/", data={"host": "Testville, Norway", "date": "2019", "contest": "SO"}))
    p = build_profile(r, final=True)
    assert [i.value for i in p.section("travel").items] == ["Testville, Norway \u00b7 2019 \u00b7 SO"]
    assert p.section("places") is None and not p.headline["place"]


def test_an_account_in_another_country_than_the_records_is_less_sure():
    def rated(place):
        handle, r = Entity("username", "janetest"), Report(targets=[JANE])
        r.entities[JANE.key()] = (JANE, 0, None)
        r.entities[handle.key()] = (handle, 1, "name:Jane Testman \u2192 Instagram")
        r.meta["trust"] = {str(handle): 0.9}
        r.add(Finding("record", "Contestant", "Jane Testman \u00b7 2019", "o", JANE, 0.7, "https://o.example/", data={"for_country": "IS"}))
        page = Finding("account", "X", "https://x.example/janetest", "x", handle, 0.97, "https://x.example/janetest")
        r.add(page)
        r.add(Finding("location", "X location", place, "x", handle, 0.9, "https://x.example/janetest"))
        return owners(r)[page.key()]
    assert rated("Vienna, Austria") < rated("Reykjavik, Iceland") - 0.1


def test_exports_say_how_likely_a_page_is_theirs():
    import json
    from panoptes.report import to_csv, to_json
    handle = Entity("username", "janetest")
    r = Report(targets=[handle])
    r.entities[handle.key()] = (handle, 0, None)
    r.add(Finding("account", "X", "https://x.example/janetest", "x", handle, 0.97, "https://x.example/janetest"))
    assert "ownership" in json.loads(to_json(r))["findings"][0]
    assert to_csv(r).splitlines()[0].endswith("theirs")


def test_fifteen_minutes_is_a_preset():
    from panoptes.planner import PRESETS
    assert [m for _, m in PRESETS] == [2, 5, 10, 15, 20, 35, 0]


def test_host_towns_are_written_one_way():
    from panoptes.sources.olympiads import host_towns
    page = ("<tr><td>2024</td><td>Sweden (Lund)</td></tr><tr><td>2025</hd><td>Espoo, Finland</td><td>24 April</td></tr>")
    assert host_towns(page) == {"2024": "Lund, Sweden", "2025": "Espoo, Finland"}


def test_the_page_reader_reads_a_page_and_follows_what_it_says(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from panoptes.sources import pagefacts
    pages = {"https://a.example/1": "Jane Testman, head of sales at Testco Ltd, spoke.", "https://b.example/2": "Jane Testman was a nurse at Sample Hospital. Testco Ltd"}

    async def words(ctx, url):
        return "Title", pages[url]
    asked = []

    async def search(ctx, query, **kw):
        asked.append(query)
        return [{"title": "t", "url": "https://b.example/2", "snippet": ""}]
    monkeypatch.setattr(pagefacts, "page_words", words)
    monkeypatch.setattr("panoptes.sources.websearch.web_search", search)
    r = Report(targets=[JANE])
    r.entities[JANE.key()] = (JANE, 0, None)
    r.add(Finding("web", "Web mention", "https://a.example/1", "websearch", JANE, 0.55, "https://a.example/1"))
    ctx = SimpleNamespace(report=r, knowledge=None, touch=lambda: None)

    async def go():
        return [f async for f in pagefacts.PageFactsSource().search(JANE, ctx)]
    got = [(f.title, f.value) for f in asyncio.run(go())]
    assert ("Works at (named on a page)", "Testco Ltd \u00b7 head of sales") in got
    assert ("Worked at (named on a page)", "Sample Hospital \u00b7 nurse") in got
    assert asked == ['"Jane Testman" Testco Ltd']


@pytest.mark.parametrize("text, place, how", [
    ("Jane Testman visited Japan in 2019.", "Japan", "visited"),
    ("Jane Testman grew up in Canada.", "Canada", "lived"),
    ("Jane Testman, who competed in Lund, Sweden in 2024, won.", "Lund, Sweden", "competed"),
    ("Jane Testman was an exchange student in Germany in 2015.", "Germany", "studied"),
])
def test_where_a_page_says_they_have_been(text, place, how):
    got = [x for x in read(text, NAME) if x.kind == "trip"]
    assert [(x.value, x.how) for x in got] == [(place, how)]


@pytest.mark.parametrize("text", ["Jane Testman visited the Museum of Modern Art.", "Jane Testman never visited France.",
                                  "Jane Testman competed in the 100m final.", "Bob Wrong visited Japan with friends.",
                                  "Jane Testman played in Norway in 2018."])
def test_not_a_journey(text):
    assert not [x for x in read(text, NAME) if x.kind == "trip"]


def test_a_list_of_countries_is_several_journeys():
    got = [x.value for x in read("Jane Testman visited Japan, Korea and China.", NAME) if x.kind == "trip"]
    assert got == ["Japan", "Korea", "China"]


def test_travel_history_lists_the_countries_and_past_homes():
    from panoptes.profile import journeys
    r = Report(targets=[JANE])
    home = Finding("location", "Residence", "Oslo", "wikidata", JANE, 0.9, "https://wd.example/1", data={"from": "2010-01-01", "to": "2014-06-01"})
    trips = [Finding("travel", "Competed there (World Cube Association)", f"{p} · {d}", "pursuits", JANE, 0.9, f"https://wca.example/{i}", data={"date": d})
             for i, (p, d) in enumerate((("Lund, Sweden", "2024-03-01"), ("Malmö, Sweden", "2023-03-01"), ("Shanghai, China", "2022-07-01")))]
    assert [f.value for f in journeys([home])] == ["Oslo · 2010–2014"]
    for f in [home, *trips]:
        r.add(f)
    travel = build_profile(r, final=True).section("travel").items
    assert travel[0].label == "Countries" and travel[0].value.startswith("Sweden, ")
    assert {"Oslo · 2010–2014", "Lund, Sweden · 2024-03-01"} <= {i.value for i in travel}
