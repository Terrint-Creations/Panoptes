"""Birth dates in different writings, the subject's family, and numbers that are no handles."""
import pytest

from panoptes.identity import birth_parts, born_relation, resolve
from panoptes.knowledge import doubtful_entities, relatives
from panoptes.models import Entity, Finding, Report
from panoptes.profile import unconfirmed_guesses
from panoptes.sources.websearch import companies_in


@pytest.mark.parametrize("text,parts", [
    ("1980-03-05", (1980, 3, 5)), ("1980-03-05, Testvík", (1980, 3, 5)), ("05.03.1980", (1980, 3, 5)),
    ("5 March 1980", (1980, 3, 5)), ("March 5, 1980", (1980, 3, 5)), ("5. mars 1980", (1980, 3, 5)), ("1980", (1980, None, None)),
    ("05/03/1980", (1980, None, None)), ("25/03/1980", (1980, 3, 25)), ("03/25/1980", (1980, 3, 25)), ("unknown", (None, None, None)),
])
def test_birth_dates_as_pages_write_them(text, parts):
    assert birth_parts(text) == parts


def test_birth_dates_compared_by_what_they_say():
    assert born_relation("1980-03-05", "5 March 1980") == 3.0
    assert 0 < born_relation("1980", "1980-03-05") < 3
    assert born_relation("1980-03-05", "1980-04-05") < -3 and born_relation("1980", "2002-03-06") < -3
    assert -2 < born_relation("1980", "1981") < 0


def _page(r, t, url, born, title):
    r.add(Finding(category="account", title=title, value=url, url=url, source=title, target=t, confidence=0.5, data={"display_name": t.value}))
    r.add(Finding(category="profile", title=f"{title} born", value=born, url=url, source=title, target=t, confidence=0.5))


def test_same_name_and_birth_date_is_one_person_and_another_year_is_not():
    t = Entity("name", "Anna Testsdóttir")
    r = Report(targets=[t])
    r.entities[t.key()] = (t, 0, None)
    _page(r, t, "https://parliament.example/1", "1980-03-05", "Parliament")
    _page(r, t, "https://library.example/1", "1980", "Library")
    _page(r, t, "https://authority.example/1", "5 March 1980, Testvík", "Authority")
    _page(r, t, "https://company.example/company/9", "2002-03-06", "Company roles")
    groups = sorted((sorted(p.key.split(".")[0] for p in g.pages) for g in resolve(r).people), key=len)
    assert groups == [["company"], ["authority", "library", "parliament"]]


def test_a_mother_is_not_the_subject_although_her_page_names_them():
    t, mother = Entity("name", "Anna Testsdóttir"), Entity("name", "Edda Prufudóttir")
    r = Report(targets=[t])
    r.entities[t.key()] = (t, 0, None)
    r.entities[mother.key()] = (mother, 1, f"{t} → Mother")
    r.add(Finding(category="profile", title="Died", value="2011", source="wikidata", target=mother, confidence=0.6,
                  data={"corroborated_by": ["name 'Anna Testsdóttir'"]}))
    assert relatives(r) == {str(mother)} and str(mother) in doubtful_entities(r) and str(mother) in unconfirmed_guesses(r)


def test_a_copyright_line_names_no_employer():
    assert companies_in("Anna Testsdóttir talks. © 2026 Example Video LLC", "Anna Testsdóttir") == []
    assert companies_in("Anna Testsdóttir runs Example Video LLC", "Anna Testsdóttir")


def test_an_account_number_is_only_read_by_its_own_platform():
    from types import SimpleNamespace as N
    from panoptes.sources.base import account_number
    t, number, typed = Entity("name", "Anna Testsdóttir"), Entity("username", "100099999999999"), Entity("username", "200099999999999")
    r = Report(targets=[t, typed])
    r.entities.update({t.key(): (t, 0, None), typed.key(): (typed, 0, None), number.key(): (number, 1, "x")})
    assert account_number(N(report=r), number) and not account_number(N(report=r), typed)
    assert not account_number(N(report=r), Entity("username", "anna1990"))


def test_language_copies_of_a_learned_site_are_one_site(monkeypatch):
    from panoptes.sources import sitedb
    assert sitedb.language_copy("de.example.com/{u}") == "example.com/{u}" and sitedb.language_copy("pt-br.example.com/{u}")
    assert sitedb.language_copy("example.com/{u}") is None and sitedb.language_copy("vk.com/{u}") is None
    monkeypatch.setattr(sitedb, "load_raw", lambda db: None)
    monkeypatch.setattr(sitedb, "load_discovered", lambda: {f"https://{h}/{{U}}": {"name": h, "seen": 1}
                                                            for h in ("de.example.com", "fr.example.com", "other.example")})
    keys = [s.key for s in sitedb.build_catalog("full", True)]
    assert sum("example.com/" in k and k.count(".") == 2 and "{u}" in k.lower() and k.endswith("example.com/{u}") for k in keys) == 1
