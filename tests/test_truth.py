"""Lineage, verdicts, calibration, and: everything found is shown."""
import pytest

from panoptes import benchmark
from panoptes.calibration import mark, measure
from panoptes.evidence import independent
from panoptes.identity import resolve
from panoptes.knowledge import Knowledge
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile
from panoptes.report import to_html, to_markdown
from panoptes.sources.base import SearchOptions

U = Entity("username", "jdoe42")


def F(source, url=None, cat="profile", title="Name", value="Jane Doe", conf=0.8, **kw):
    return Finding(cat, title, value, source, U, conf, url, **kw)


def report(*findings):
    r = Report(targets=[U])
    r.entities[U.key()] = (U, 0, None)
    for f in findings:
        r.add(f)
    return r


def test_independent_is_a_matching():
    assert independent([]) == 0
    assert independent([("a", "p"), ("b", "p")]) == 1                    # two origins, one page
    assert independent([("a", "p"), ("a", "q")]) == 1                    # one origin, two pages
    assert independent([("a", "p"), ("a", "q"), ("b", "p")]) == 2
    assert independent([("a", None), ("b", None)]) == 2


def test_copies_of_one_page_count_once():
    f = F("platform-intel", "https://github.com/jdoe42")
    f.merge(F("profile-metadata", "https://www.github.com/jdoe42/"))
    assert f.independent == 1 and f.confidence == 0.8 and f.sources == {"platform-intel", "profile-metadata"}
    f.merge(F("platform-intel", "https://gitlab.com/jdoe42"))
    assert f.independent == 2 and f.confidence == pytest.approx(0.96)
    f.merge(F("platform-intel", "https://gitlab.com/jdoe42"))            # reported again: nothing new
    assert f.confidence == pytest.approx(0.96) and len(f.evidence) == 3
    f.sources.add("cross-check")
    assert f.independent == 2


def test_site_databases_are_one_origin_and_the_rest_survive_saving():
    f = F("accounts", "https://x.example/jdoe42", "account", "X", "https://x.example/jdoe42", sources={"sherlock", "maigret"})
    f.merge(F("platform-intel", "https://gitlab.com/jdoe42", "account", "X", "https://x.example/jdoe42"))
    assert f.independent == 2
    back = Finding.from_dict(f.to_dict())
    assert back.independent == 2 and back.all_evidence() == f.all_evidence()
    old = f.to_dict()
    old.pop("evidence")                                                  # a case saved before 1.5
    assert Finding.from_dict(old).independent == 1


def test_a_followed_lead_is_not_a_second_source():
    kb = Knowledge()
    kb.add("email", "jane@example.com", "github", 0.6)
    kb.add_entity(Entity("email", "jane@example.com"), confidence=0.6)
    assert not kb.trusted("email")
    kb.add("email", "jane@example.com", "pgp-keys", 0.6)
    assert kb.trusted("email")


def test_links_to_open_are_checks_and_still_listed():
    link = F("name-leads", "https://s.example/?q=jdoe42", "lead", "Web", "https://s.example/?q=jdoe42", 0.5)
    guess = F("name-usernames", None, "lead", "Username candidate", "janed", pivots=[Entity("username", "janed")])
    assert (link.kind, link.confidence_label) == ("check", "to check") and guess.kind == "candidate"
    items = build_profile(report(link, guess)).section("leads").items
    assert len(items) == 2 and any(i.is_check for i in items)


def test_nothing_found_is_cut_off():
    r = report(*[F("s", f"https://site{i}.example/a", "record", "Record", f"record {i} " + "x" * 700) for i in range(600)])
    p = build_profile(r)
    assert sum(len(s.items) for s in p.sections) == sum(s.total for s in p.sections) >= 600
    for text in (to_html(r), to_markdown(r)):
        assert all(f"record {i} " in text for i in range(600)) and "x" * 700 in text
    assert "<details>" not in to_html(r)
    assert SearchOptions().nsfw


def test_verdicts_stay_visible_and_are_measured_once():
    a, b = F("github", "https://github.com/jdoe42", conf=0.8), F("github", None, "email", "Email", "j@example.com", 0.9)
    r = report(a, b)
    assert mark(r, [a], "wrong") == 1 and mark(r, [b], "right") == 1
    assert a.confidence == 0.8                                            # a verdict never edits what it measures
    items = {i.value: i.status for s in build_profile(r).sections for i in s.items}
    assert items["Jane Doe"] == "rejected" and items["j@example.com"] == "confirmed"
    again = Report.from_dict(r.to_dict())
    c = measure([again, r])
    # what was stated: the fact (80%) times the page being the subject's
    stated = round(0.8 * resolve(report(F("github", "https://github.com/jdoe42"))).people[0].probability, 3)
    assert sorted(c.pairs) == [(stated, False), (0.9, True)] and c.cases == 1
    mark(r, [a], None)
    assert len(measure([r]).pairs) == 1
    with pytest.raises(ValueError):
        mark(r, [a], "maybe")


def test_a_fact_inside_a_finding_can_be_judged():
    r = report(F("accounts", "https://x.example/jdoe42", "account", "X", "https://x.example/jdoe42", data={"city": "Oslo"}))
    item = next(i for i in build_profile(r).section("places").items if i.value == "Oslo")
    mark(r, item.findings, "wrong")
    r = Report.from_dict(r.to_dict())
    assert next(i for i in build_profile(r).section("places").items if i.value == "Oslo").status == "rejected"


def test_benchmark_floor():
    """1.4.0 scored 66% on 'confirmed' and followed 40% wrong leads here: never slide back."""
    res = benchmark.run(40, seed=1)
    assert res.precision("confirmed") >= 0.72
    assert res.trusted_wrong / max(1, res.followed) <= 0.30
    assert res.found / res.facts >= 0.99
