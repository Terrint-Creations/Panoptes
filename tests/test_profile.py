"""Offline tests for the merged subject profile, correlation fusions and live snapshots."""
import asyncio

from panoptes.correlate import correlate
from panoptes.engine import Engine, Events
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile, parse_date, profile_text
from panoptes.sources.base import PROFILES, SearchOptions, Source, apply_profile

U = Entity("username", "jdoe")
E = Entity("email", "jane@example.com")


def F(cat, title, value, target=U, conf=0.9, source="src", url=None, **data):
    return Finding(category=cat, title=title, value=value, source=source, target=target, confidence=conf, url=url,
                   data=data)


def case() -> Report:
    r = Report(targets=[U])
    r.entities[U.key()] = (U, 0, None)
    r.entities[E.key()] = (E, 1, "username:jdoe → GitHub email")
    for f in [
        F("account", "GitHub", "https://github.com/jdoe", url="https://github.com/jdoe", source="accounts"),
        F("account", "GitHub", "https://www.github.com/jdoe/", url="https://www.github.com/jdoe/", source="github"),
        F("profile", "GitHub name", "Jane Doe", source="github"),
        F("profile", "GitLab name", "Jane Doe", source="platform-profiles"),
        F("email", "Commit author email", "jane@example.com", source="github"),
        F("email", "Gravatar email", "Jane@Example.com", target=E, source="gravatar"),
        F("location", "GitHub location", "Oslo, Norway", source="github"),
        F("profile", "Chess.com joined", "2016-04-02", source="platform-profiles"),
        F("breach", "Data breach", "Adobe", target=E, source="xposedornot", date="2013-10-04"),
        F("activity", "Commit time zone", "UTC+01:00 (6 commits)", source="github", utc_offset_minutes=60),
        F("profile", "Calendar time zone", "Europe/Oslo", target=E, source="google"),
        F("associate", "Frequently mentions on X", "@pal (4x)", source="x-twitter", conf=0.55),
        F("associate", "Tagged / mentioned on Instagram", "@pal (2x)", source="instagram", conf=0.55),
        F("lead", "Search", "https://bing.com/?q=jdoe", source="name-leads", conf=0.3),
    ]:
        r.add(f)
    return r


def test_parse_date():
    assert parse_date("2021-03-04T10:00:00Z") == "2021-03-04"
    assert parse_date("Joined Mar 4, 2021") == "2021-03-04"
    assert parse_date("4 March 2021") == "2021-03-04"
    assert parse_date("2019-07") == "2019-07"
    assert parse_date("in 1990", allow_year=True) == "1990"
    assert parse_date("nothing here") is None


def test_profile_merges_across_entities_and_sources():
    p = build_profile(case())
    accounts = p.section("dev")
    assert accounts.total == 1                       # two URL spellings, two sources → one account
    acct = accounts.items[0]
    assert acct.sources == {"accounts", "github"} and acct.status == "possible"   # one page, and a common handle
    emails = [i for i in p.section("contact").items if i.label == "Email"]
    assert len(emails) == 1 and emails[0].targets == {"username:jdoe", "email:jane@example.com"}
    assert p.headline["name"] == "Jane Doe"
    assert p.headline["place"] == "Oslo, Norway"
    names = [i for i in p.section("identity").items if i.label == "Name"]
    assert names and len(names[0].sources) >= 2
    assert p.section("identity").items[0].label in ("Name", "Username")


def test_profile_timeline_and_order():
    p = build_profile(case())
    dates = [i.date for i in p.section("timeline").items]
    assert dates == sorted(dates) and "2013-10-04" in dates and "2016-04-02" in dates
    keys = [s.key for s in p.sections]
    assert keys.index("identity") < keys.index("dev") < keys.index("leads")
    assert "Jane Doe" in profile_text(p)


def test_fusions():
    out = correlate(case(), mutate=False)
    tz = [f for f in out if f.title == "Time zone"]
    assert tz and tz[0].data["utc_offset_hours"] in (1.0, 2.0)
    assoc = [f for f in out if f.title == "Close associate"]
    assert assoc and assoc[0].value.startswith("@pal") and assoc[0].pivots == [Entity("username", "pal")]


def test_dry_run_changes_nothing():
    r = case()
    before = {k: (f.confidence, dict(f.data)) for k, f in r.findings.items()}
    correlate(r, mutate=False)
    build_profile(r)
    assert before == {k: (f.confidence, dict(f.data)) for k, f in r.findings.items()}


def test_unverified_entities_go_to_their_own_section():
    r = case()
    lead = Entity("username", "jdoe_guess")
    r.entities[lead.key()] = (lead, 1, "username:jdoe → Username candidate")
    r.meta["speculative"] = [str(lead)]
    r.add(F("account", "Reddit", "https://reddit.com/u/jdoe_guess", target=lead, url="https://reddit.com/u/jdoe_guess"))
    p = build_profile(r)
    assert all("jdoe_guess" not in i.value for s in p.sections if s.key != "unverified" for i in s.items)
    assert any("jdoe_guess" in i.value for i in p.section("unverified").items)


def test_resource_profiles():
    for name in ("feather", "light", "balanced", "heavy", "ultra"):
        o = apply_profile(SearchOptions(), name)
        assert o.profile == name
    f, u = apply_profile(SearchOptions(), "feather"), apply_profile(SearchOptions(), "ultra")
    assert f.concurrency < 24 and f.per_host == 1 and u.concurrency > 192 and u.light_concurrency > 32
    assert list(PROFILES) == ["feather", "light", "balanced", "heavy", "ultra"]
    assert apply_profile(SearchOptions(), "bogus").profile == "balanced"


class _Fake(Source):
    name, kinds = "fake", ("username",)

    async def search(self, entity, ctx):
        for i in range(3):
            await asyncio.sleep(0.05)
            yield F("account", f"Site{i}", f"https://site{i}.test/{entity.value}", target=entity,
                    url=f"https://site{i}.test/{entity.value}")


class _Sink(Events):
    wants_snapshots = True

    def __init__(self):
        self.snaps = []

    def on_snapshot(self, s):
        self.snaps.append(s)


def test_engine_emits_live_and_final_snapshots():
    sink = _Sink()
    opts = SearchOptions(depth=0, live_interval=0.05)
    rep = asyncio.run(Engine(options=opts, events=sink, sources=[_Fake()]).run([U]))
    assert sink.snaps and sink.snaps[-1].final
    assert sum(s.total for s in sink.snaps[-1].profile.sections if s.key in ("social", "gaming", "dev", "accounts")) == 3
    assert len(rep.findings) >= 3
