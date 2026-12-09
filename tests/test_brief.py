"""The brief: who, how sure, how we know, who else, what's missing and the next question."""
from panoptes.brief import brief_html, brief_text, build_brief
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile

U = Entity("username", "qz_marlowe7")


def _case(*pages, given=()):
    r = Report(targets=[U, *given])
    for e in (U, *given):
        r.entities[e.key()] = (e, 0, None)
    for site, facts in pages:
        url = f"https://{site}.example/{U.value}"
        r.add(Finding("account", site, url, "accounts", U, 0.95, url))
        for cat, title, value in facts:
            r.add(Finding(cat, f"{site} {title}", value, "platform-intel", U, 0.9, url))
    return r


def test_the_brief_says_who_how_sure_who_else_and_what_is_missing():
    anna, peter = ("profile", "name", "Anna Smith"), ("profile", "name", "Peter Novak")
    r = _case(("a", [anna, ("location", "location", "Oslo, Norway")]), ("b", [anna]), ("c", [peter]),
              given=[Entity("name", "Anna Smith")])
    b = build_brief(build_profile(r, final=True))
    assert b.who == "Anna Smith" and b.sure > 0.85 and b.words in ("very likely", "nearly certain")
    assert "2 pages agree" in "; ".join(b.because)
    assert any(label == "Place" for label, _, _ in b.facts)
    assert "an email address" in b.missing and "where they live" not in b.missing
    text, page = brief_text(b), brief_html(b)
    assert "Anna Smith" in text and "Still missing" in text and "BRIEF" in page


def test_an_empty_case_has_an_honest_brief():
    b = build_brief(build_profile(Report(targets=[U]), final=True))
    assert b.words in ("nothing yet", "given") and "Not known yet" in brief_text(b) or b.who
