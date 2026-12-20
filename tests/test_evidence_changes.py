"""Fixed cases for address reasoning, evidence changes and repeated observations."""
from panoptes import history
from panoptes.compare import compare, to_markdown
from panoptes.identity import BUILDING, compare as weigh, fold, place_relation, resolve
from panoptes.models import Entity, Finding, Report, combine_confidence
from panoptes.profile import build_profile


TARGET = Entity("username", "test_user42")


def report(*findings):
    r = Report([TARGET])
    r.entities[TARGET.key()] = (TARGET, 0, None)
    for f in findings:
        r.add(f)
    return r


def listing(site, confidence=.8, source="reader"):
    return Finding("email", "Contact", "test@example.invalid", source, TARGET, confidence,
                   f"https://{site}.invalid/profile")


def test_evidence_change_even_without_confidence_change():
    old = report(listing("one"))
    new = report(listing("two"))
    d = compare(old, new)
    text = to_markdown(d)
    assert not d.empty and len(d.support) == 1 and not d.added and not d.gone
    assert "one.invalid" in text and "two.invalid" in text and "1 → 1" in text
    assert compare(old, report(listing("one", source="second reader"))).empty


def test_confidence_both_directions_and_unchecked():
    a, b = report(listing("one", .8)), report(listing("one", .6))
    assert "Less certain" in to_markdown(compare(a, b))
    assert "More certain" in to_markdown(compare(b, a))
    unchecked = compare(a, report())
    assert unchecked.not_checked and not unchecked.gone
    assert "test@example.invalid" in to_markdown(unchecked)


def test_multiple_new_values_do_not_imply_one_replacement():
    def bio(i):
        return Finding("profile", "Bio", f"Version {i}", "example", TARGET)
    d = compare(report(bio(0)), report(*(bio(i) for i in range(1, 203))))
    assert not d.changed and len(d.added) == 202 and len(d.gone) == 1
    assert to_markdown(d).count("Version ") == 203


def test_interrupted_source_does_not_prove_a_finding_disappeared():
    old = report(listing("one"), listing("two", source="archive"))
    new = report(Finding("profile", "Bio", "Test", "reader", TARGET))
    new.meta["journal"] = {"done": [["archive", str(TARGET)]]}
    assert compare(old, new).not_checked
    new.meta["journal"]["done"].append(["reader", str(TARGET)])
    assert compare(old, new).gone


def test_profile_merge_matches_full_recount_and_keeps_every_listing():
    from panoptes.evidence import independent
    from panoptes.profile import ProfileItem, _merge
    first = listing("one", .2)
    item = ProfileItem("contact", "contact", "Email", first.value, first.confidence, findings=[first])
    cache = {}
    for i in range(40):
        f = listing(str(i % 7), .3 + (i % 5) / 10)
        f.merge(listing(str(i % 3), .25, "other"))
        before = item.independent
        after = independent({w for g in [*item.findings, f] for w in g.lineage()})
        expected = (combine_confidence if after > before else max)(item.confidence, f.confidence)
        _merge(item, f, cache)
        assert item.confidence == expected and item.independent == after
    assert len(item.findings) == 41


def test_live_profile_refresh_sees_new_evidence():
    r = report(listing("one"))
    def count():
        return max(i.independent for i in build_profile(r).section("contact").items)
    assert count() == 1
    r.add(listing("two"))
    assert count() == 2


def test_street_matching_and_locality():
    a = fold("Prófgata 5A, 101 Testvík")
    b = fold("Profgata 5a, Testvik")
    score, why = weigh({"place": [a]}, {"place": [b]}, [])
    assert score == BUILDING and "street and house number" in why[0]
    assert place_relation(a, "profgata 55 testvik") < score
    assert place_relation(a, "profgata 5a othertown") < 0
    assert place_relation("1 sample rd. testtown", "1 sample road testtown") == score
    assert place_relation("1 sample road testtown", "2 other road elsewhere") < 0
    assert place_relation("1 sample road", "2 other road") is None
    assert place_relation("1 sample road", "1 sample road") < 1
    assert place_relation("1 sample road testtown canada", "1 sample road testtown usa") < 0


def test_account_address_explains_match_and_history_preserves_both_towns():
    address = "Testgata 7, 101 Testvík"
    url = "https://example.invalid/test_user42"
    r = report(Finding("account", "Example", url, "reader", TARGET, url=url, data={"address": address}))
    r.targets.append(Entity("location", address))
    assert any("street and house number" in w for w in resolve(r).people[0].why)
    other = report(Finding("address", "Directory", "Testgata 7, 201 Elsewhere", "directory", TARGET, .95),
                   Finding("address", "Record", address, "record", TARGET, .7))
    found = history.links(r, other)
    assert found[0].what == "the same address"
    assert "different places" in found[1].what and "Elsewhere" in found[1].value
