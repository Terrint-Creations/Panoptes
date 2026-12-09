"""Offline benchmark of the reasoning: how often is what Panoptes concludes about a subject actually right?

It invents people, the namesakes who share their handles, and the copies, wrong site-check hits and stale pages that real
searches run into. The real engine, cross-checks and profile then work on them, and every item of the profile is compared
with what is known to be true. Nothing touches the network and no real person is involved.

It measures the reasoning, not the scrapers, and its invented world is not the web: use it to compare two versions of
Panoptes. How right Panoptes is on real searches comes from your own verdicts (`panoptes calibration`)."""
from __future__ import annotations

import asyncio
import random
import re
from dataclasses import dataclass, field

from panoptes.models import Entity, Finding

FIRST = "Anna Jonas Maria Peter Laura Simon Clara Martin Elena Oscar Nora Felix Alice Victor Emma Hugo Julia Adam".split()
LAST = "Smith Keller Novak Moreau Rossi Lindqvist Barnes Costa Weber Dahl Fischer Walker Silva Meyer Holm Grant".split()
CITIES = "Oslo Lyon Porto Graz Leeds Turin Bergen Malmo Utrecht Bremen Dublin Vilnius".split()
FIRMS = "Northwind,Acme Labs,Bluefjord,Orbital Foods,Sundial Press,Kestrel Systems,Harbor Design".split(",")
SITES = ("GitHub github.com", "GitLab gitlab.com", "Mastodon mastodon.social", "Chess.com chess.com", "Lichess lichess.org",
         "Reddit reddit.com", "SoundCloud soundcloud.com", "Flickr flickr.com", "Medium medium.com", "Twitch twitch.tv",
         "Behance behance.net", "Strava strava.com", "Letterboxd letterboxd.com", "Goodreads goodreads.com")
DATABASES = ("sherlock", "maigret", "whatsmyname", "social-analyzer")
BANDS = ((0.0, 0.4), (0.4, 0.55), (0.55, 0.7), (0.7, 0.85), (0.85, 0.95), (0.95, 1.01))


@dataclass
class Person:
    name: str
    city: str
    firm: str
    email: str


@dataclass
class World:
    """One subject, the strangers around them and the pages about all of them."""
    seed: int
    subject: Person = None
    handle: str = ""
    pages: list[dict] = field(default_factory=list)     # site, url, owner (None: a wrong hit), what it shows
    truth: set[tuple[str, str]] = field(default_factory=set)

    @classmethod
    def make(cls, seed: int, hard: bool = False, lookalike: bool = False) -> "World":
        """`hard`: one rival owns as many pages as the subject, pages say less, names are shortened and people moved.
        `lookalike`: the strangers share the subject's first name or surname (two Gunnars, two Jonssons)."""
        r = random.Random(seed)
        w = cls(seed)

        def person() -> Person:
            name = f"{r.choice(FIRST)} {r.choice(LAST)}"
            return Person(name, r.choice(CITIES), r.choice(FIRMS),
                          f"{name.lower().replace(' ', '.')}{r.randint(1, 99)}@example.com")
        me = w.subject = person()
        strangers = [person() for _ in range(1 if hard else 3)]
        if lookalike:
            first, last = me.name.split()
            for i, s in enumerate(strangers):
                f, l = s.name.split()
                if i % 2 == 0:          # the same first name, another surname
                    s.name = f"{first} {l if l != last else r.choice([x for x in LAST if x != last])}"
                else:                   # the same surname, another first name
                    s.name = f"{f if f != first else r.choice([x for x in FIRST if x != first])} {last}"
        namesake = person()
        namesake.name = me.name
        w.handle = f"{me.name.split()[0][0]}{me.name.split()[1]}{r.choice(['', '', r.randint(10, 99)])}".lower()
        shared = r.choice((0.3, 0.45, 0.6) if hard else (0.05, 0.25, 0.5))            # how contested the handle is
        for site in r.sample(SITES, r.randint(6, 12)):
            label, host = site.split()
            roll = r.random()
            owner = None if roll < 0.12 else r.choice(strangers + [namesake]) if roll < 0.12 + shared else me
            stale = owner is me and r.random() < (0.35 if hard else 0.12)
            short = hard and r.random() < 0.4
            w.pages.append({"site": label, "host": host, "url": f"https://{host}/{w.handle}", "owner": owner,
                            "name": (owner.name.split()[0] if short else owner.name) if owner and r.random() < (0.4 if hard else 0.6) else "",
                            "city": (r.choice(CITIES) if stale else owner.city) if owner and r.random() < 0.4 else "",
                            "firm": owner.firm if owner and r.random() < 0.25 else "",
                            "email": owner.email if owner and r.random() < 0.2 else "",
                            "dbs": r.sample(DATABASES, r.choice((1, 1, 2, 3))),
                            "copies": r.sample(("profile-metadata", "platform-profiles", "social-pages"), r.choice((0, 0, 1, 2)))})
        w.truth = {("name", me.name.lower()), ("email", me.email), ("place", me.city.lower()), ("firm", me.firm.lower())}
        w.truth |= {("account", p["url"]) for p in w.pages if p["owner"] is me}
        return w


def _sources(w: World) -> list:
    from panoptes.sources.base import Source

    class Accounts(Source):
        name, kinds = "accounts", ("username",)

        async def search(self, entity, ctx):
            for p in w.pages if entity.value.lower() == w.handle else ():
                n = len(p["dbs"])
                yield Finding("account", p["site"], p["url"], "accounts", entity, 0.9 + 0.1 * (1 - 0.5 ** (n - 1)), p["url"],
                              sources=set(p["dbs"]), data={"display_name": p["name"]} if p["name"] else {})

    class Pages(Source):
        name, kinds, stage = "platform-intel", ("username",), "enrich"

        async def search(self, entity, ctx):
            for p in w.pages if entity.value.lower() == w.handle else ():
                for reader in ["platform-intel", *p["copies"]]:          # several readers of one and the same page
                    base = dict(source=reader, target=entity, url=p["url"], confidence=0.8)
                    if p["name"]:
                        yield Finding("profile", f"{p['site']} name", p["name"], pivots=[Entity("name", p["name"])], **base)
                    if p["city"]:
                        yield Finding("location", f"{p['site']} location", p["city"], **base)
                    if p["firm"]:
                        yield Finding("profile", f"{p['site']} employer", p["firm"], **base)
                    if p["email"]:
                        yield Finding("email", f"{p['site']} email", p["email"],
                                      pivots=[Entity("email", p["email"])], **base)

    class Mail(Source):
        name, kinds = "gravatar", ("email",)

        async def search(self, entity, ctx):
            owner = next((p["owner"] for p in w.pages if p["owner"] and p["owner"].email == entity.value), None)
            owner = w.subject if entity.value == w.subject.email else owner
            if owner:
                yield Finding("profile", "Gravatar name", owner.name, "gravatar", entity, 0.9,
                              f"https://gravatar.com/{entity.value}", pivots=[Entity("name", owner.name)])

    return [Accounts(), Pages(), Mail()]


def _judge(w: World, item) -> bool | None:
    """Is a profile item right about the subject? None: not something the world has an answer to."""
    v = item.value.strip()
    if item.status == "given" or item.section in ("insights", "timeline", "leads", "unverified"):
        return None
    if item.section in ("social", "gaming", "dev", "accounts"):
        return ("account", item.url or v) in w.truth
    if item.label in ("Name", "Alias / display name"):
        # a first name is right about the subject as far as it goes
        return ("name", v.lower()) in w.truth or v.lower() == w.subject.name.split()[0].lower()
    if "@" in v and item.section == "contact":
        return ("email", v.lower()) in w.truth
    if item.section == "places" and item.label == "Place":
        return ("place", v.lower()) in w.truth
    if re.search(r"employer", item.label, re.I):
        return ("firm", v.lower()) in w.truth
    return None


@dataclass
class Result:
    worlds: int = 0
    pairs: list[tuple[float, bool]] = field(default_factory=list)              # (confidence, right)
    by_status: dict[str, list[bool]] = field(default_factory=dict)
    facts: int = 0
    found: int = 0                                                             # true facts the profile shows
    followed: int = 0
    followed_wrong: int = 0
    trusted_wrong: int = 0                                                     # ... and not labelled unverified

    def precision(self, status: str) -> float | None:
        v = self.by_status.get(status)
        return sum(v) / len(v) if v else None

    def wrong(self, status: str) -> int:
        return sum(not x for x in self.by_status.get(status, ()))

    def to_dict(self) -> dict:
        return {"worlds": self.worlds, "items": len(self.pairs), "brier": round(brier(self.pairs), 4),
                "calibration_error": round(calibration_error(self.pairs), 4),
                "recall": round(self.found / max(1, self.facts), 4),
                "statuses": {s: {"items": len(v), "right": sum(v)} for s, v in sorted(self.by_status.items())},
                "leads_followed": self.followed, "wrong_leads_followed": self.followed_wrong,
                "wrong_leads_trusted": self.trusted_wrong, "bands": bands(self.pairs)}


# ------------------------------------------------------------------------------------------- calibration maths
def bands(pairs: list[tuple[float, bool]]) -> list[dict]:
    out = []
    for lo, hi in BANDS:
        got = [(c, ok) for c, ok in pairs if lo <= c < hi]
        if got:
            out.append({"from": lo, "to": min(hi, 1.0), "items": len(got), "said": round(sum(c for c, _ in got) / len(got), 3),
                        "right": round(sum(ok for _, ok in got) / len(got), 3)})
    return out


def brier(pairs: list[tuple[float, bool]]) -> float:
    """Mean squared gap between the confidence and the truth: 0 is perfect, 0.25 is a coin toss."""
    return sum((c - ok) ** 2 for c, ok in pairs) / len(pairs) if pairs else 0.0


def calibration_error(pairs: list[tuple[float, bool]]) -> float:
    """How far off the stated confidence is on average: 0.1 means '80%' is really 70% or 90%."""
    return sum(b["items"] * abs(b["said"] - b["right"]) for b in bands(pairs)) / len(pairs) if pairs else 0.0


async def _run(worlds: int, seed: int, hard: bool = False, answers: int = 0, lookalike: bool = False) -> Result:
    from panoptes.config import Config
    from panoptes.engine import Engine
    from panoptes.identity import answer, resolve
    from panoptes.profile import build_profile
    from panoptes.sources.base import SearchOptions
    res = Result()
    for i in range(worlds):
        w = World.make(seed * 10_000 + i, hard, lookalike)
        targets = [Entity("username", w.handle)]
        if i % 2:
            targets.append(Entity("name", w.subject.name))
        report = await Engine(Config({}), SearchOptions(depth=2), sources=_sources(w)).run(targets)
        res.worlds += 1
        for _ in range(answers):                    # the investigator answers "Is this them?" truthfully
            asked = resolve(report).question()
            if asked is None:
                break
            owners = [p["owner"] for p in w.pages if any(x.url == p["url"] for x in asked.pages)]
            answer(report, asked, "right" if owners.count(w.subject) * 2 > len(owners) else "wrong")
        shown = set()
        for sec in build_profile(report, final=True).sections:
            for it in sec.items:
                ok = _judge(w, it)
                if ok is None:
                    continue
                res.pairs.append((it.confidence, ok))
                res.by_status.setdefault(it.status, []).append(ok)
                if ok:
                    shown.add((it.section in ("social", "gaming", "dev", "accounts"), (it.url if "http" in (it.url or "") and
                              it.section in ("social", "gaming", "dev", "accounts") else it.value).lower()))
        visible = {("account", p["url"]) for p in w.pages if p["owner"] is w.subject}
        for p in w.pages:
            if p["owner"] is w.subject:
                visible |= {(k, p[f].lower()) for k, f in (("name", "name"), ("place", "city"), ("firm", "firm"),
                                                           ("email", "email")) if p[f]}
        visible &= w.truth
        given = {t.value.lower() for t in targets}
        visible = {v for v in visible if v[1] not in given}
        res.facts += len(visible)
        res.found += sum((k == "account", v.lower()) in shown for k, v in visible)
        for e, depth, _ in report.entities.values():
            if depth:
                res.followed += 1
                wrong = e.value.lower() not in (w.subject.name.lower(), w.subject.email, w.handle)
                res.followed_wrong += wrong
                res.trusted_wrong += wrong and str(e) not in report.meta.get("speculative", [])
    return res


def run(worlds: int = 200, seed: int = 1, hard: bool = False, answers: int = 0, lookalike: bool = False) -> Result:
    import random as _random
    state = _random.getstate()
    try:
        return asyncio.run(_run(worlds, seed, hard, answers, lookalike))
    finally:
        _random.setstate(state)


# ----------------------------------------------------------------------------- vague descriptions (Morsels)

async def _run_vague(worlds: int, seed: int, clues: int = 3) -> tuple[int, int, int]:
    """A description with a first name and `clues` of: town, workplace, birth year, hobby. Six people share the first
    name; a search of the clues finds all of them (as engines do), and each one's page says what it says. How often
    is the subject among the top three candidates, and top one? Returns (worlds, in top 3, top 1)."""
    from panoptes.config import Config
    from panoptes.engine import Engine
    from panoptes.identity import resolve
    from panoptes.sources import clues as clue_mod
    from panoptes.sources.base import SearchOptions, Source
    hobbies = ["climbing", "chess", "running", "photography", "tennis", "cycling"]
    top3 = top1 = 0
    for i in range(worlds):
        r = random.Random(seed * 10_000 + i)
        first = r.choice(FIRST)
        lasts = r.sample(LAST, 6)
        people = [{"name": f"{first} {last}", "city": r.choice(CITIES), "firm": r.choice(FIRMS),
                   "born": r.randint(1970, 2004), "hobby": r.choice(hobbies)} for last in lasts]
        me = people[0]
        kinds = r.sample(["city", "firm", "born", "hobby"], clues)
        said = {"city": f"lives in {me['city']}", "firm": f"works at {me['firm']}", "born": f"born {me['born']}",
                "hobby": f"likes {me['hobby']}"}
        text = ", ".join([first] + [said[k] for k in kinds])
        order = people[:]
        r.shuffle(order)

        async def fake_search(ctx, query, order=order):
            return [{"title": f"{p['name']} - {p['city']} | Profile", "url": f"https://profiles.example/{p['name'].replace(' ', '-').lower()}",
                     "snippet": f"{p['name']} · {p['city']} · {p['hobby']}", "engine": "test"} for p in order]

        class Pages(Source):
            name, kinds = "pages", ("name",)

            async def search(self, entity, ctx, people=people, rnd=r):
                p = next((x for x in people if x["name"] == entity.value), None)
                if p is None:
                    return
                url = f"https://social.example/{p['name'].replace(' ', '').lower()}"
                yield Finding("account", "Social", url, self.name, entity, 0.9, url, data={"display_name": p["name"]})
                for cat, title, value in (("location", "Social location", p["city"]), ("profile", "Social employer", p["firm"]),
                                          ("profile", "Social born", str(p["born"]))):
                    if rnd.random() < 0.7:                # pages don't say everything
                        yield Finding(cat, title, value, self.name, entity, 0.85, url)

        import panoptes.sources.websearch as ws
        saved = ws.web_search
        ws.web_search = fake_search
        try:
            report = await Engine(Config({}), SearchOptions(depth=1),
                                  sources=[clue_mod.ClueSearchSource(), Pages()]).run([Entity("clues", text)])
        finally:
            ws.web_search = saved
        ranked = [p.label for p in resolve(report).people if p.label]
        top3 += me["name"] in ranked[:3]
        top1 += bool(ranked) and ranked[0] == me["name"]
    return worlds, top3, top1


def run_vague(worlds: int = 100, seed: int = 1, clues: int = 3) -> tuple[int, int, int]:
    return asyncio.run(_run_vague(worlds, seed, clues))
