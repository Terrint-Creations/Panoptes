"""The replay lists identifiers in the order they were reached, with what led there."""
from panoptes.models import Entity, Finding, Report
from panoptes.replay import replay, replay_text


def test_replay_order_and_reasons():
    a, b, c = Entity("username", "jdoe_test"), Entity("email", "jdoe@example.org"), Entity("name", "Jane Doe")
    r = Report(targets=[a])
    r.entities[a.key()] = (a, 0, None)
    r.entities[b.key()] = (b, 1, "username:jdoe_test → Email on profile")
    r.entities[c.key()] = (c, 1, "username:jdoe_test → Display name")
    f1 = Finding("account", "Site", "https://site.example/jdoe_test", "accounts", a, 0.9)
    f1.timestamp = 100.0
    f2 = Finding("profile", "Gravatar name", "Jane Doe", "gravatar", b, 0.8)
    f2.timestamp = 107.5
    r.add(f1)
    r.add(f2)
    steps = replay(r)
    assert [s.entity for s in steps] == ["username:jdoe_test", "email:jdoe@example.org", "name:Jane Doe"]
    assert steps[1].seconds == 7.5 and steps[2].total == 0
    text = replay_text(r)
    assert "you gave it" in text and "from username:jdoe_test → Email on profile" in text
    assert replay_text(Report(targets=[])).startswith("Nothing to replay")
