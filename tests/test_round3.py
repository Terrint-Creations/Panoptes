"""Name confidence, shared-handle detection, profile facts and leaked-record handling."""
from panoptes.models import Entity, Finding, Report
from panoptes.sources.leakdb import record_findings
from panoptes.sources.social_direct import name_conf


def test_name_confidence():
    assert name_conf("Jane Quinn Doe", "Jane Quinn Doe") == 0.75      # a full three-part name is rare
    assert name_conf("Doe Jane", "Jane Doe") == 0.6
    assert name_conf("Jane Q. Doe", "Jane Doe") == 0.5                # partial
    assert name_conf("Jane Quinn Doe", "Jane Quinn Doe", crowd=6) == 0.5


def _f(target, cat, title, value, conf=0.9, **data):
    return Finding(category=cat, title=title, value=value, source="t", target=target, confidence=conf, data=data)


def test_shared_handle_needs_distinct_people():
    from panoptes.knowledge import ambiguous_handles
    me, h = Entity("name", "Jane Quinn Doe"), Entity("username", "jdoe")
    r = Report(targets=[me, h])
    r.entities = {me.key(): (me, 0, None), h.key(): (h, 0, None)}
    # one person, different names per platform: not shared
    for f in (_f(h, "profile", "GitHub name", "Jane Quinn Doe"), _f(h, "alias", "Alias / display name", "Janey Q")):
        r.add(f)
    assert ambiguous_handles(r) == set()
    # three different people behind the same handle: shared (the handle's own 'doe' doesn't count)
    for f in (_f(h, "alias", "Alias / display name", "John Doe"), _f(h, "alias", "Alias / display name", "Mark Doe"),
              _f(h, "profile", "X display title", "Peter Doe (@jdoe) on X")):
        r.add(f)
    assert ambiguous_handles(r) == {"username:jdoe"}


def test_profile_shows_data_facts_and_account_cards():
    from panoptes.profile import build_profile
    u = Entity("username", "jdoe")
    r = Report(targets=[u])
    r.entities = {u.key(): (u, 0, None)}
    r.add(Finding(category="account", title="Example", value="https://example.org/jdoe", url="https://example.org/jdoe",
                  source="t", target=u, confidence=0.95, data={"display_name": "Jane Doe", "location": "Oslo"}))
    r.add(Finding(category="profile", title="Example user ID", value="12345", url="https://example.org/jdoe",
                  source="t", target=u, confidence=0.95))
    p = build_profile(r, final=True)
    places = [i.value for i in p.section("places").items]
    assert "Oslo" in places
    card = next(i for s in p.sections for i in s.items if i.url == "https://example.org/jdoe" and s.key == "accounts")
    assert ("User ID", "12345") in card.facts


def test_guessed_handles_stay_unverified():
    from panoptes.profile import build_profile
    me, guess = Entity("name", "Jane Doe"), Entity("username", "janedoe99")
    r = Report(targets=[me])
    r.entities = {me.key(): (me, 0, None), guess.key(): (guess, 1, "name:Jane Doe → Username candidate")}
    r.meta["speculative"] = [str(guess)]
    r.add(Finding(category="account", title="Example", value="https://example.org/janedoe99", source="t", target=guess,
                  confidence=0.95, url="https://example.org/janedoe99"))
    p = build_profile(r, final=True)
    assert p.section("unverified") and not p.section("accounts")


def test_leaked_records_never_expose_secrets():
    fs = record_findings("x", Entity("email", "a@b.com"), "site.com",
                         {"email": "a@b.com", "password": "hunter2", "hash": "abc", "username": "jdoe"})
    text = " ".join(f"{f.value} {f.data}" for f in fs)
    assert "hunter2" not in text and "abc" not in text.split()
    assert any(f.title == "Leaked username" and f.pivots for f in fs)
