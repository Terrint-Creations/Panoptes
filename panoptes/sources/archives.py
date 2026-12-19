"""Public archives, asked until they answer.

The Reddit archives and the Wayback Machine answer "slow down", "timeout" or "temporarily offline" now and then. Taken
for "nothing there", that made the same account turn up in one search and not in the next. Here every question is asked
again, a second archive stands in for the first, and what still didn't answer is asked once more when the rest of the
search is done (`unfinished`)."""
from __future__ import annotations

import asyncio
import datetime as dt
import html as htmlmod
import itertools
import re
from collections import Counter
from urllib.parse import urlparse

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source, extract_emails

BUSY = {408, 422, 425, 429, 500, 502, 503, 504, 520, 522, 524}
WAITS = (2, 5, 10)          # seconds before each further try
ARCTIC = "https://arctic-shift.photon-reddit.com/api"
PULLPUSH = "https://api.pullpush.io/reddit/search"
CDX = "https://web.archive.org/cdx/search/cdx"


_turn = itertools.count()


class Unanswered(Exception):
    """The archive never gave an answer: not the same thing as an answer saying there is nothing."""


async def ask(ctx: Context, url: str, waits=WAITS, timeout: float = 40, **kw) -> httpx.Response:
    host = urlparse(url).hostname or ""
    # they are run by volunteers: one question at a time, three for the Wayback Machine
    turn = next(_turn) % 3 if host == "web.archive.org" else 0
    for wait in (*waits, None):
        try:
            async with ctx.lock(f"archive:{host}:{turn}"):
                r = await ctx.get(url, headers=API_HEADERS, timeout=timeout, **kw)
            if r.status_code not in BUSY:
                return r
        except httpx.HTTPError:
            pass
        ctx.touch()
        if wait is None:
            break
        await asyncio.sleep(wait)
    raise Unanswered(host)


def unfinished(ctx: Context, source: str, entity: Entity) -> None:
    """Have the engine come back to this question once everything else is done (at most twice)."""
    tries = ctx.shared.setdefault("archive-again", Counter())
    key = (source, str(entity))
    tries[key] += 1
    if tries[key] <= 2:
        ctx.partial.add(key)


async def first_snapshot(ctx: Context, url: str) -> tuple[str, str] | None:
    """(timestamp, original URL) of the oldest good copy in the Wayback Machine. None: there is none."""
    bare = re.sub(r"^https?://", "", url).rstrip("/")
    try:
        r = await ask(ctx, CDX, params={"url": bare, "output": "json", "limit": 1, "fl": "timestamp,original",
                                        "filter": "statuscode:200"})
        rows = r.json() if r.status_code == 200 and r.text.strip() else []
        return (rows[1][0], rows[1][1]) if len(rows) > 1 else None
    except (Unanswered, ValueError):
        # the index is down: the availability service runs separately
        r = await ask(ctx, "https://archive.org/wayback/available", waits=(3,), params={"url": bare, "timestamp": "1996"})
        try:
            got = ((r.json().get("archived_snapshots") or {}).get("closest") or {})
        except ValueError:
            raise Unanswered("archive.org") from None
        if got.get("available") and str(got.get("status")) == "200":
            return got["timestamp"], re.sub(r"^https?://web\.archive\.org/web/\d+/", "", got["url"])
        return None


# ----------------------------------------------------------------------------- what people say about themselves

PLACE = r"([A-Z][\w'’\-]+(?:[ ,]{1,2}(?:[A-Z][\w'’\-]+|of|the))*)"
STATED = [
    ("location", "lives in (own words)", re.compile(rf"\bI(?:'m| am)? (?:currently )?(?:live|living|reside|based) in (?:the )?{PLACE}"), 0.6),
    ("location", "from (own words)", re.compile(rf"\bI(?:'m| am| come) (?:originally )?from (?:the )?{PLACE}"), 0.5),
    ("profile", "occupation (own words)", re.compile(
        r"\bI (?:work|worked) as an? ([a-z][a-z \-]{2,40}?)(?= (?:at|in|for|and|so|but|with)\b|[.,;!?\n]|$)", re.I), 0.55),
    ("profile", "employer (own words)", re.compile(r"\bI (?:currently )?work (?:at|for) (?:the )?([A-Z][\w&'’\-]+(?: [A-Z][\w&'’\-]+){0,3})"), 0.5),
    ("profile", "school (own words)", re.compile(r"\bI(?:'m| am)? (?:study|studying|go to school|a student) at (?:the )?([A-Z][\w&'’\-]+(?: (?:of |[A-Z])[\w&'’\-]+){0,4})"), 0.5),
    ("profile", "name (own words)", re.compile(r"\b[Mm]y (?:real |full )?name(?:'s| is) ([A-Z][a-zà-þ]+(?: [A-Z][\w\-]+){0,3})"), 0.55),
    ("vehicle", "drives (own words)", re.compile(
        r"\bI (?:drive|own|bought|have) an? ((?:(?:19|20)\d\d )?(?:Toyota|Honda|Ford|BMW|Audi|Mercedes|Volkswagen|VW|Volvo|Tesla|Subaru|Mazda|Nissan|"
        r"Hyundai|Kia|Skoda|Škoda|Opel|Vauxhall|Peugeot|Renault|Citroen|Citroën|Fiat|Suzuki|Mitsubishi|Lexus|Jeep|Dodge|Chevrolet|Chevy|GMC|"
        r"Porsche|Saab|Seat|Dacia|Mini|Land Rover|Range Rover|Jaguar|Polestar|MG|BYD|Yamaha|Kawasaki|Ducati|Harley)[\w \-]{0,24}?)"
        r"(?=[.,;!?\n]| (?:and|but|so|with|that|which|for|in|from|to)\b|$)", re.I), 0.5),
]
AGE = re.compile(r"\bI(?:'m| am) (\d{2})(?: ?(?:years? old|yo|y/o|yrs?)\b| ?[.,!]|$| and\b)|\bI ?\((\d{2}) ?[MF]\)|\bI ?\([MF] ?(\d{2})\)", re.I | re.M)
QUOTED = re.compile(r"^\s*(?:>|&gt;).*$", re.M)


def stated(text: str) -> list[tuple[str, str, str, float, str]]:
    """(category, title, value, confidence, sentence) for what a comment says about its writer. Quoted lines are
    somebody else's words."""
    text = htmlmod.unescape(QUOTED.sub("", text or ""))
    out = []
    for cat, title, rx, conf in STATED:
        for m in rx.finditer(text):
            out.append((cat, title, m.group(1).strip(" ,.-"), conf, _around(text, m)))
    return out


def stated_age(text: str) -> tuple[int, str] | None:
    text = htmlmod.unescape(QUOTED.sub("", text or ""))
    m = AGE.search(text)
    age = int(next(g for g in m.groups() if g)) if m else 0
    return (age, _around(text, m)) if 13 <= age <= 90 else None


def _around(text: str, m: re.Match) -> str:
    return re.sub(r"\s+", " ", text[max(0, m.start() - 60):m.end() + 80]).strip()


def _day(ts) -> str:
    return dt.datetime.fromtimestamp(float(ts), dt.timezone.utc).date().isoformat()


# ----------------------------------------------------------------------------- Reddit

class RedditHistorySource(Source):
    name = "reddit-history"
    kinds = ("username",)
    description = ("Reddit without a login, from two public archives: the account (also when hidden or deleted), karma, "
                   "first and last activity, communities, posting hours and time zone, and what the person wrote about "
                   "themselves - where they live, age, work, school, car, email - each with the quote and a link")
    PAGES = 5               # of 100 comments

    async def search(self, entity: Entity, ctx: Context):
        u = entity.value.strip().removeprefix("u/")
        if not re.fullmatch(r"[A-Za-z0-9_\-]{3,20}", u):
            return                                   # not a possible Reddit name
        missed = False
        me = None
        try:
            r = await ask(ctx, f"{ARCTIC}/users/search", params={"author": u})
            me = next((x for x in (r.json().get("data") or []) if str(x.get("author")).lower() == u.lower()), None)
        except (Unanswered, ValueError, AttributeError):
            missed = True
        guess = bool(ctx.report) and str(entity) in ctx.report.meta.get("speculative", [])
        comments, posts = [], []
        if me or missed:
            count = (me or {}).get("_meta") or {}
            wanted = 1 if guess else self.PAGES
            for kind, rows, n in (("comments", comments, count.get("num_comments")), ("posts", posts, count.get("num_posts"))):
                if n == 0:
                    continue
                try:
                    rows += await self._written(ctx, kind, u, wanted if kind == "comments" else min(wanted, 2))
                except Unanswered:
                    missed = True
        if missed:
            ctx.log(f"reddit-history: an archive didn't answer about '{u}' - asking again at the end", "warning")
            unfinished(ctx, self.name, entity)
        if not me and not comments and not posts:
            return
        for f in self.findings(entity, me, comments, posts):
            yield f

    async def _written(self, ctx: Context, kind: str, user: str, pages: int) -> list[dict]:
        fields = "author,created_utc,subreddit,id," + ("body,link_id" if kind == "comments" else "title,selftext,url")
        out, before = [], None
        for _ in range(pages):
            params = {"author": user, "limit": 100, "sort": "desc", "fields": fields, **({"before": before} if before else {})}
            try:
                rows = (await ask(ctx, f"{ARCTIC}/{kind}/search", params=params)).json().get("data") or []
            except (Unanswered, ValueError, AttributeError):
                what = "comment" if kind == "comments" else "submission"
                r = await ask(ctx, f"{PULLPUSH}/{what}/", waits=(4,), timeout=60, params={
                    "author": user, "size": 100, "sort": "desc", **({"before": before} if before else {})})
                try:
                    rows = r.json().get("data") or []
                except (ValueError, AttributeError):
                    raise Unanswered("pullpush") from None
            rows = [x for x in rows if str(x.get("author")).lower() == user.lower() and x.get("created_utc")]
            out += rows
            if len(rows) < 100:
                break
            before = int(float(rows[-1]["created_utc"]))
        return out

    def findings(self, e: Entity, me: dict | None, comments: list[dict], posts: list[dict]) -> list[Finding]:
        from panoptes.detect import social_handle
        from panoptes.sources.profiles import _Out
        from panoptes.sources.social import activity_timezone
        m = (me or {}).get("_meta") or {}
        written = comments + posts
        who = (me or written[0])["author"]
        o = _Out(self.name, e, "Reddit", f"https://www.reddit.com/user/{who}")
        times = [float(x["created_utc"]) for x in written]
        first = [x for x in (m.get("earliest_comment_at"), m.get("earliest_post_at"), *times) if x]
        last = [x for x in (m.get("last_comment_at"), m.get("last_post_at"), *times) if x]
        o.account(conf=0.95, posts=m.get("num_posts") or len(posts), comments=m.get("num_comments") or len(comments),
                  karma=m.get("total_karma"), first_seen=_day(min(first)) if first else None,
                  last_seen=_day(max(last)) if last else None,
                  note="from a public archive, so it answers even when the profile is hidden or deleted")
        if first:
            o.field("first seen", _day(min(first)), cat="activity")
            o.field("last seen", _day(max(last)), cat="activity")
        subs = Counter(x.get("subreddit") for x in written if x.get("subreddit"))
        if subs:
            o.field("top communities", ", ".join(f"r/{s} ({n})" for s, n in subs.most_common(20)), cat="activity",
                    read=len(written))
        tz = activity_timezone([dt.datetime.fromtimestamp(t, dt.timezone.utc) for t in times])
        if tz:
            o.field("posting hours", tz[0], cat="activity", conf=0.6)
            o.items.append(Finding(category="location", title="Timezone (from Reddit activity)", value=tz[1], url=o.url,
                                   source=self.name, target=e, confidence=0.5))
        seen: set[tuple] = set()
        born: Counter = Counter()
        proof: dict[int, tuple] = {}
        for x in sorted(written, key=lambda x: -float(x["created_utc"])):
            text = x.get("body") or f"{x.get('title') or ''}\n{x.get('selftext') or ''}"
            link = (f"https://www.reddit.com/comments/{str(x['link_id']).removeprefix('t3_')}/_/{x['id']}/" if x.get("link_id")
                    else f"https://www.reddit.com/comments/{x['id']}/")
            day = _day(x["created_utc"])
            for cat, title, value, conf, quote in stated(text):
                if (title, value.lower()) not in seen:
                    seen.add((title, value.lower()))
                    o.field(title, value, cat=cat, conf=conf, url=link, quote=quote, date=day, profile=o.url)
            aged = stated_age(text)
            if aged:
                year = int(day[:4]) - aged[0]
                born[year] += 1
                proof.setdefault(year, (aged[0], aged[1], link, day))
            for mail in sorted(extract_emails(text)):
                if ("email", mail) in seen:
                    continue
                seen.add(("email", mail))
                own = re.search(r"\b(my|me|contact|reach|mail me|email me)\b", text, re.I) and not re.search(r"\b(support|info|contact|help)@", mail)
                o.field("email in a comment", mail, cat="email", conf=0.6 if own else 0.35, url=link, date=day, profile=o.url,
                        pivots=[Entity("email", mail)] if own else [])
            for mine in re.finditer(r"\bmy [\w ]{0,30}?(?:is|:|->|\()\s*\(?(https?://[^\s)\]]+)", htmlmod.unescape(text), re.I):
                handle = social_handle(mine.group(1))
                if handle and handle.lower() != who.lower() and ("link", handle.lower()) not in seen:
                    seen.add(("link", handle.lower()))
                    o.field("own link", mine.group(1), conf=0.75, url=link, date=day, pivots=[Entity("username", handle)])
        if born:
            # a stated age fits two birth years, and older comments shift it: the year most comments agree on
            year = max(born, key=lambda y: (born[y] + born.get(y - 1, 0), born[y]))
            age, quote, link, day = proof[year]
            o.field("born (from a stated age)", str(year), conf=0.55, url=link, quote=quote, date=day,
                    said=f"{age} years old on {day}", times_stated=born[year], profile=o.url)
        for x in posts[:15]:
            o.items.append(Finding(category="web", title=f"Reddit post in r/{x.get('subreddit')}", value=str(x.get("title"))[:300],
                                   url=f"https://www.reddit.com/comments/{x['id']}/", source=self.name, target=e, confidence=0.85,
                                   data={"date": _day(x["created_utc"]), "text": str(x.get("selftext") or "")[:400]}))
        return o.items


# ----------------------------------------------------------------------------- profiles behind a wall

# sites that turn automated visitors away, whose page for an unknown name is an error (so a stored page means an account)
BEHIND_A_WALL = {
    "Etsy": "etsy.com/people/{u}", "Patreon": "patreon.com/{u}", "Behance": "behance.net/{u}",
    "Dribbble": "dribbble.com/{u}", "Freelancer": "freelancer.com/u/{u}", "DeviantArt": "deviantart.com/{u}",
    "Ko-fi": "ko-fi.com/{u}", "Product Hunt": "producthunt.com/@{u}", "AngelList": "angel.co/u/{u}", "Xing": "xing.com/profile/{u}",
    "Kickstarter": "kickstarter.com/profile/{u}", "ResearchGate": "researchgate.net/profile/{u}", "Couchsurfing": "couchsurfing.com/people/{u}",
}
NOT_A_PROFILE = re.compile(r"\b(page not found|not available|404|log ?in|sign ?in|sign ?up|just a moment|access denied|are you a human)\b", re.I)


class ArchivedAccountsSource(Source):
    name = "archived-accounts"
    slow = True
    kinds = ("username",)
    stage = "enrich"
    description = ("Accounts on sites that turn automated visitors away (Fiverr, Etsy, Patreon, Behance, Dribbble, "
                   "Freelancer...), found through the Wayback Machine's stored copy of the profile; for Fiverr also "
                   "through stored copies of the services they sell, and search engines")

    async def search(self, entity: Entity, ctx: Context):
        u = entity.value.strip()
        if not re.fullmatch(r"[\w.\-]{3,40}", u) or (ctx.report and str(entity) in ctx.report.meta.get("speculative", [])):
            return
        jobs = [self._fiverr(u, entity, ctx), *(self._one(site, t.format(u=u), u, entity, ctx) for site, t in BEHIND_A_WALL.items())]
        missed = False
        for i, fut in enumerate(asyncio.as_completed(jobs)):
            try:
                found = await fut
            except (Unanswered, ValueError):
                missed, found = True, []
            ctx.progress(self.name, entity, i + 1, len(jobs))
            for f in found:
                yield f
        if missed:
            unfinished(ctx, self.name, entity)

    async def _fiverr(self, u: str, e: Entity, ctx: Context) -> list[Finding]:
        """Every stored page under the name counts: often only a service ('gig') was saved, not the profile."""
        from panoptes.sources.websearch import web_search
        url = f"https://www.fiverr.com/{u}"
        own = lambda link: (at := urlparse(link)).hostname in ("fiverr.com", "www.fiverr.com") and \
            at.path.strip("/").split("/")[0].lower() == u.lower()
        missed, rows = None, []
        try:
            r = await ask(ctx, CDX, params={"url": f"fiverr.com/{u}", "matchType": "prefix", "output": "json", "limit": 300,
                                            "fl": "timestamp,original", "collapse": "urlkey", "filter": "statuscode:200"})
            rows = [x for x in (r.json() if r.status_code == 200 and r.text.strip() else [])[1:] if own(x[1])]
        except (Unanswered, ValueError) as exc:
            missed = exc
        gigs: dict[str, tuple[str, str]] = {}
        for ts, link in rows:
            parts = urlparse(link).path.strip("/").split("/")
            if len(parts) == 2 and "-" in parts[1]:
                gigs.setdefault(parts[1], (f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}", f"https://web.archive.org/web/{ts}/{link}"))
        hit = None
        if not rows:
            hit = next((x for x in await web_search(ctx, f'site:fiverr.com "{u}"') or [] if own(x.get("url") or "")), None)
        if not rows and not hit:
            if missed:
                raise Unanswered("archive.org")
            return []
        first = min((ts for ts, _ in rows), default="")
        base = dict(source=self.name, target=e)
        out = [Finding(category="account", title="Fiverr", value=url, url=url, confidence=0.85, **base, data={k: v for k, v in {
            "first_archived": f"{first[:4]}-{first[4:6]}-{first[6:8]}" if first else None, "services": len(gigs) or None,
            "page_title": (hit or {}).get("title"), "page_desc": ((hit or {}).get("snippet") or "")[:300] or None,
            "found_via": "the Wayback Machine" if rows else "a search engine"}.items() if v})]
        out += [Finding(category="profile", title="Fiverr service offered", value=slug.replace("-", " "), url=copy, confidence=0.8, **base,
                        data={"archived": day, "profile": url}) for slug, (day, copy) in gigs.items()]
        return out

    async def _one(self, site: str, where: str, u: str, e: Entity, ctx: Context) -> list[Finding]:
        got = await first_snapshot(ctx, where)
        if not got:
            return []
        ts, original = got
        r = await ask(ctx, f"https://web.archive.org/web/{ts}id_/{original}", waits=(4,))
        title = re.search(r"<title[^>]*>([^<]{2,300})</title>", r.text[:300_000], re.I) if r.status_code == 200 else None
        title = htmlmod.unescape(title.group(1)).strip() if title else ""
        if not title or NOT_A_PROFILE.search(title) or (u.lower() not in title.lower() and u.lower() not in r.text[:300_000].lower()):
            return []
        day = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
        return [Finding(category="account", title=site, value=f"https://www.{where}", url=f"https://www.{where}", source=self.name,
                       target=e, confidence=0.75, data={
                           "page_title": title[:200], "first_archived": day, "archived_copy": f"https://web.archive.org/web/{ts}/{original}",
                           "note": "the site turns automated visitors away; the archived page shows the account existed on that date"})]
