"""The identity resolver: grouping, contradictions, answers, and nothing hidden."""
from panoptes import benchmark
from panoptes.identity import answer, fold, handle_prior, name_evidence, resolve
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile
from panoptes.report import people_html, to_html

U = Entity("username", "qz_marlowe7")


def case(*pages, given=()):
    r = Report(targets=[U, *given])
    for e in (U, *given):
        r.entities[e.key()] = (e, 0, None)
    for site, facts in pages:
        url = f"https://{site}.example/{U.value}"
        r.add(Finding("account", site, url, "accounts", U, 0.95, url))
        for cat, title, value in facts:
            r.add(Finding(cat, f"{site} {title}", value, "platform-intel", U, 0.9, url))
    return r


ANNA, OSLO = ("profile", "name", "Anna Smith"), ("location", "location", "Oslo, Norway")
PETER = ("profile", "name", "Peter Novak")


def own(r, site):
    return resolve(r).ownership[f"{site}.example/{U.value}"]


def test_two_people_on_one_handle_are_told_apart_and_both_shown():
    r = case(("a", [ANNA, OSLO]), ("b", [ANNA]), ("c", [PETER]), ("d", []), given=[Entity("name", "Anna Smith")])
    who = resolve(r)
    assert [p.label for p in who.people] == ["Anna Smith", "Peter Novak"] and len(who.blank) == 1
    assert own(r, "a") == own(r, "b") > 0.9 and own(r, "c") < 0.1 < own(r, "d")
    values = {i.value for s in build_profile(r).sections for i in s.items}
    assert {"Anna Smith", "Peter Novak", "https://c.example/qz_marlowe7"} <= values
    assert "Peter Novak" in people_html(who) and "Peter Novak" in to_html(r)


def test_hard_identifiers_join_what_names_do_not():
    mail = ("email", "email", "am@example.com")
    r = case(("a", [ANNA, mail]), ("b", [("profile", "name", "Annie Smith"), mail]))
    assert len(resolve(r).people) == 1
    r = case(("a", [ANNA]), ("b", [PETER]))
    assert len(resolve(r).people) == 2


def test_answers_settle_it_survive_saving_and_can_be_undone():
    r = case(("a", [ANNA]), ("b", [PETER]))
    q = resolve(r).question()
    assert q is not None
    answer(r, next(p for p in resolve(r).people if p.label == "Peter Novak"), "right")
    r = Report.from_dict(r.to_dict())
    assert own(r, "b") > 0.9 and own(r, "a") < 0.2
    person = next(p for p in resolve(r).people if p.label == "Peter Novak")
    assert person.answered == "right"
    answer(r, person, None)
    assert abs(own(r, "a") - own(r, "b")) < 0.01


def test_judging_an_account_settles_its_page():
    r = case(("a", [ANNA]), ("b", []))
    for f in r.findings.values():
        if f.title == "b":
            f.data["verdict"] = "wrong"
    assert own(r, "b") < 0.05


def test_names():
    assert name_evidence("anna smith", "anna smith", []) > name_evidence("anna smith", "anna smith", ["asmith"]) > 0
    assert name_evidence("anna smith", "anna maria smith", []) > 0 > name_evidence("anna smith", "peter novak", [])
    assert name_evidence("j doe", "jane doe", []) > 0
    assert fold("Анна Смирнова") == "анна смирнова" and fold("Jané") == "jane"   # every script counts
    assert handle_prior("qz_marlowe7") > handle_prior("anna")


def test_resolving_changes_nothing():
    r = case(("a", [ANNA]), ("b", [PETER]))
    before = r.to_dict()
    build_profile(r)
    assert r.to_dict() == before


def test_empty():
    assert resolve(Report(targets=[U])).people == []


def test_benchmark_floor():
    res = benchmark.run(40, seed=21)
    assert benchmark.calibration_error(res.pairs) <= 0.12
    assert res.precision("confirmed") >= 0.88 and res.found / res.facts >= 0.99
    hard, asked = benchmark.run(30, 22, hard=True), benchmark.run(30, 22, hard=True, answers=1)
    assert benchmark.brier(asked.pairs) < benchmark.brier(hard.pairs)


def test_answer_links_carry_the_page():
    from urllib.parse import parse_qs, urlparse
    import re
    who = resolve(case(("a", [ANNA]), ("b", [PETER])))
    links = re.findall(r"href='(panoptes://person[^']+)'", people_html(who, links=True))
    assert links and all({"key", "answer"} <= set(parse_qs(urlparse(x).query)) for x in links)


def test_a_page_with_only_a_place_is_not_a_rival():
    r = case(("a", [ANNA, OSLO]), ("b", [("location", "location", "Bergen")]), given=[Entity("name", "Anna Smith")])
    assert own(r, "a") > 0.8 and 0.3 < own(r, "b") < 0.9          # people move; nothing says it is somebody else
    r = case(("a", [("location", "location", "Oslo")]), ("b", [("location", "location", "Porto")]))
    assert own(r, "a") > 0.4 and own(r, "b") > 0.4
