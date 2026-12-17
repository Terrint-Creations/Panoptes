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
