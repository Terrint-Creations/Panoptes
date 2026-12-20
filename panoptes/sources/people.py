"""Original Panoptes sources that fill gaps the classic tools leave open.

name-directory   A full name is the hardest starting point: every username tool needs a handle. This searches
                 the platforms whose user directories can be searched by *display name* (GitHub, Bluesky,
                 Mastodon) and reports accounts whose name matches exactly. They're leads, not facts: they
                 start with low trust and only feed the profile once something else ties them to the subject.
wikidata         Structured facts about notable people and organisations: birth date and place, citizenship,
                 occupation, employers, education, official website and the handles they use on X, Instagram,
                 GitHub, YouTube, Mastodon, TikTok, Facebook and LinkedIn.
profile-history  What a profile said before: the Wayback Machine's oldest snapshot of each found account shows
                 when it existed by, and former names, bios and emails the person has since removed.
dev-registries   Developer identities with real data behind them: crates.io (name, linked GitHub), Codeberg and
                 Gitea (full name, location, website, bio, public email, creation date).
reverse-ip       Other domains hosted on the same IP (HackerTarget): a personal server often hosts the owner's
                 other sites.
"""
from __future__ import annotations

import asyncio
import datetime
import html as htmlmod
import re
from urllib.parse import quote

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source, extract_emails, findings_for


def _fold(s: str) -> str:
    from panoptes.correlate import _fold as f
    return f(s or "")


def _ascii_name(s: str) -> str:
    import unicodedata
    s = s.replace("ð", "d").replace("Ð", "D").replace("þ", "th").replace("Þ", "Th").replace("æ", "ae")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _same_name(display: str, name: str) -> bool:
    """Exact (accent/case-insensitive) match, or the same tokens in another order ('Doe Jane')."""
    a, b = _fold(display), _fold(name)
    if not a or not b:
        return False
    return a == b or sorted(a.split()) == sorted(b.split())


# ----------------------------------------------------------------------------- name -> accounts

class NameDirectorySource(Source):
    name = "name-directory"
    kinds = ("name",)
    description = ("Finds accounts whose display name matches a full name by searching user directories "
                   "(GitHub, Bluesky, Mastodon) - leads that start with low trust")

    async def search(self, entity: Entity, ctx: Context):
        name = entity.value.strip()
        if len(name.split()) < 2:
            return
        known = {u.lower() for u in (ctx.knowledge.trusted_values("username") if ctx.knowledge else [])}
        results = await asyncio.gather(self._github(name, ctx), self._bluesky(name, ctx), self._mastodon(name, ctx),
                                       return_exceptions=True)
        hits: list[tuple[str, str, str, dict]] = []      # (platform, handle, url, extra)
        for r in results:
            if isinstance(r, list):
                hits += r
        if not hits:
            return
        common = len(hits) > 12          # a very common name: report, but don't chase every namesake
        per_platform: dict[str, int] = {}
        for platform, handle, url, extra in hits:
            per_platform[platform] = per_platform.get(platform, 0) + 1
            if per_platform[platform] > 8:
                continue
            corroborated = handle.lower().split("@")[0].split(".")[0] in known
            from panoptes.sources.social_direct import name_conf
            shown = extra.get("matched_name") or ""
            conf = 0.9 if corroborated else name_conf(shown, name, per_platform[platform]) if shown and not common \
                else 0.35 if common else 0.5
            data = {k: v for k, v in extra.items() if v}
            if corroborated:
                data["corroborated_by"] = [f"username '{handle}' already tied to the subject"]
            yield Finding(category="account", title=f"{platform} (name match)", value=url, url=url, source=self.name,
                          target=entity, confidence=conf, data={"handle": handle, **data},
                          pivots=[] if common and not corroborated else [Entity("username", handle.split("@")[0])])

    async def _github(self, name, ctx):
        headers = dict(API_HEADERS)
        token = ctx.config.get("github_token")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        r = await ctx.get(f'https://api.github.com/search/users?q=fullname:"{quote(name)}"&per_page=15', headers=headers)
        if r.status_code != 200:
            return []
        from panoptes.sources.github import _scrape_profile
        from panoptes.sources.social_direct import same_person_name
        users = (r.json().get("items") or [])[:15]

        async def read(u):
            """The search says who matches, the profile says what name is really on it."""
            if len(users) > 6:
                return u, None
            try:
                p = await ctx.get(f"https://api.github.com/users/{u['login']}", headers=headers)
                return u, p.json() if p.status_code == 200 else await _scrape_profile(u["login"], ctx)
            except (httpx.HTTPError, ValueError):
                return u, None
        out = []
        for u, p in await asyncio.gather(*map(read, users)):
            p = p or {}
            if p.get("name") and not same_person_name(p["name"], name):
                continue
            blog = p.get("blog") or ""
            blog = "" if "@" in blog and not re.search(r"[/.]\w+/@", blog) else blog          # an address, not a website
            out.append(("GitHub", u["login"], u.get("html_url") or f"https://github.com/{u['login']}",
                        {"avatar": u.get("avatar_url"), "matched_name": p.get("name"), "display_name": p.get("name"),
                         "location": p.get("location"), "bio": p.get("bio"), "company": p.get("company"), "website": blog,
                         "created": (p.get("created_at") or "")[:10]}))
        return out

    async def _bluesky(self, name, ctx):
        r = await ctx.get("https://public.api.bsky.app/xrpc/app.bsky.actor.searchActors",
                          params={"q": name, "limit": 25}, headers=API_HEADERS)
        if r.status_code != 200:
            return []
        out = []
        for a in r.json().get("actors") or []:
            h = a.get("handle") or ""
            if h and h != "handle.invalid" and _same_name(a.get("displayName") or "", name):
                out.append(("Bluesky", h, f"https://bsky.app/profile/{h}",
                            {"matched_name": a.get("displayName"), "display_name": a.get("displayName"), "avatar": a.get("avatar"),
                             "created": (a.get("createdAt") or "")[:10], "bio": (a.get("description") or "")[:300]}))
        return out

    async def _mastodon(self, name, ctx):
        r = await ctx.get("https://mastodon.social/api/v2/search", params={"q": name, "type": "accounts", "limit": 20},
                          headers=API_HEADERS)
        if r.status_code != 200:
            return []
        out = []
        for a in r.json().get("accounts") or []:
            if _same_name(a.get("display_name") or "", name) and a.get("url"):
                acct = a.get("acct") or a.get("username")
                bio = re.sub(r"<[^>]+>", " ", a.get("note") or "")
                out.append(("Mastodon", acct, a["url"], {"matched_name": a.get("display_name"), "display_name": a.get("display_name"), "avatar": a.get("avatar"),
                                                         "created": (a.get("created_at") or "")[:10],
                                                         "bio": htmlmod.unescape(bio).strip()[:300]}))
        return out


# ----------------------------------------------------------------------------- Wikidata

WD_API = "https://www.wikidata.org/w/api.php"
# Wikimedia throttles generic bot user-agents hard; its policy asks for a tool name and a contact URL.
WD_HEADERS = {"User-Agent": "Panoptes/1.1 (https://panoptes.terrint.com; OSINT research tool) python-httpx",
              "Accept": "application/json", "Api-User-Agent": "Panoptes/1.1 (https://panoptes.terrint.com)"}
WD_HANDLES = {  # property -> (platform, url template, entity kind)
    "P2002": ("X / Twitter", "https://x.com/{}", "username"), "P2003": ("Instagram", "https://www.instagram.com/{}/", "username"),
    "P2037": ("GitHub", "https://github.com/{}", "username"), "P2013": ("Facebook", "https://www.facebook.com/{}", "username"),
    "P7085": ("TikTok", "https://www.tiktok.com/@{}", "username"), "P6634": ("LinkedIn", "https://www.linkedin.com/in/{}", None),
    "P2397": ("YouTube channel", "https://www.youtube.com/channel/{}", None), "P4033": ("Mastodon", None, None),
    "P2847": ("Google+", None, None), "P3984": ("Subreddit", "https://www.reddit.com/r/{}", None),
    "P4015": ("Vimeo", "https://vimeo.com/{}", "username"), "P2850": ("iTunes artist", None, None),
    "P1902": ("Spotify artist", "https://open.spotify.com/artist/{}", None), "P345": ("IMDb", "https://www.imdb.com/name/{}/", None),
}
WD_FACTS = {  # property -> (title, section hint)
    "P569": ("Born", "date"), "P570": ("Died", "date"), "P19": ("Place of birth", "place"), "P20": ("Place of death", "place"),
    "P27": ("Citizenship", "item"), "P106": ("Occupation", "item"), "P108": ("Employer", "item"), "P69": ("Educated at", "item"),
    "P21": ("Gender", "item"), "P1412": ("Languages", "item"), "P463": ("Member of", "item"), "P166": ("Award", "item"),
    "P551": ("Residence", "place"), "P26": ("Spouse", "person"), "P22": ("Father", "person"), "P25": ("Mother", "person"),
    "P3373": ("Sibling", "person"), "P40": ("Child", "person"), "P102": ("Political party", "item"),
    "P512": ("Academic degree", "item"), "P184": ("Doctoral adviser", "item"), "P803": ("Professorship", "item"), "P101": ("Field of work", "item"),
    "P39": ("Position held", "item"), "P54": ("Plays for", "item"), "P241": ("Military branch", "item"), "P410": ("Military rank", "item"),
    "P1595": ("Charged with", "item"), "P1399": ("Convicted of", "item"), "P1596": ("Penalty", "item"), "P2632": ("Place of detention", "item"),
    # organisations
    "P571": ("Founded", "date"), "P159": ("Headquarters", "place"), "P112": ("Founder", "person"),
    "P169": ("Chief executive", "person"), "P749": ("Parent organisation", "item"), "P452": ("Industry", "item"),
}


# which editions of Wikidata know a name written in this alphabet, and where a citizen's name is written in another one
WD_LANGUAGES = {"han": ("zh", "ja"), "kana": ("ja",), "hangul": ("ko",), "cyrillic": ("ru", "uk"), "greek": ("el",), "hebrew": ("he",), "arabic": ("ar", "fa"),
                "devanagari": ("hi",), "bengali": ("bn",), "tamil": ("ta",), "thai": ("th",), "georgian": ("ka",), "armenian": ("hy",)}
WD_STUDY = {"P512": "degree", "P812": "subject", "P184": "adviser"}


def wd_label(item: dict) -> str:
    """The English label, or the one Wikidata keeps for all languages ('mul'): a name that is the same everywhere has only that."""
    labels = item.get("labels") or {}
    return next((labels[k]["value"] for k in ("en", "mul") if (labels.get(k) or {}).get("value")), "")


WD_HOME = {"Q17": "ja", "Q884": "ko", "Q423": "ko", "Q148": "zh", "Q865": "zh", "Q8646": "zh", "Q159": "ru", "Q212": "uk", "Q184": "ru", "Q219": "bg", "Q232": "ru",
           "Q41": "el", "Q229": "el", "Q801": "he", "Q79": "ar", "Q851": "ar", "Q878": "ar", "Q822": "ar", "Q810": "ar", "Q1028": "ar", "Q262": "ar", "Q948": "ar",
           "Q796": "ar", "Q858": "ar", "Q794": "fa", "Q869": "th", "Q230": "ka", "Q399": "hy", "Q403": "sr", "Q221": "mk", "Q902": "bn"}


class WikidataSource(Source):
    name = "wikidata"
    kinds = ("name", "company")
    description = ("Wikidata: birth date/place, citizenship, occupation, employers, education, family, official "
                   "website and verified social handles of notable people and organisations")

    async def _api(self, ctx: Context, params: dict) -> dict | None:
        """One Wikidata API call, politely: one at a time, a retry after a 429, and no crash on an error page."""
        async with ctx.lock("wikidata"):
            for attempt in range(3):
                try:
                    r = await ctx.get(WD_API, params={**params, "format": "json", "maxlag": 5}, headers=WD_HEADERS,
                                      timeout=25)
                except httpx.HTTPError as exc:
                    if attempt == 2:
                        ctx.log(f"wikidata: unreachable ({exc.__class__.__name__})", "warning")
                        return None
                    await asyncio.sleep(2 + attempt * 3)
                    continue
                if r.status_code == 429 or "too many requests" in r.text[:300].lower():
                    wait = min(30, int(r.headers.get("retry-after") or 5 * (attempt + 1)))
                    ctx.log(f"wikidata: rate-limited, waiting {wait}s", "debug")
                    await asyncio.sleep(wait)
                    continue
                try:
                    return r.json()
                except ValueError:
                    return None
        ctx.log("wikidata: still rate-limited after retries - skipped", "warning")
        return None

    async def search(self, entity: Entity, ctx: Context):
        names = list(dict.fromkeys([entity.value, _ascii_name(entity.value)]))
        cands: list[str] = []
        from panoptes.scripts import latin_forms, script_of
        from panoptes.sources.phone import username_candidates
        script = script_of(entity.value)
        tongues = WD_LANGUAGES.get(script, ("en",))
        for n, lang in [(n, lang) for lang in tongues for n in (names if lang == "en" else names[:1])]:
            r = await self._api(ctx, {"action": "wbsearchentities", "search": n, "language": lang, "uselang": lang, "type": "item",
                                      "limit": 7})
            for c in (r or {}).get("search") or []:
                shown = [c.get("label", ""), (c.get("match") or {}).get("text", ""), *(c.get("aliases") or [])]
                if any(_same_name(a, entity.value) for a in shown) and c["id"] not in cands:
                    cands.append(c["id"])
        if not cands:
            return
        d = await self._api(ctx, {"action": "wbgetentities", "ids": "|".join(cands[:5]),
                                  "props": "claims|descriptions|labels|sitelinks/urls",
                                  "languages": "|".join(["en", "mul"] + sorted({x for v in WD_LANGUAGES.values() for x in v} | set(WD_HOME.values()))),
                                  "sitefilter": "enwiki"})
        if not d:
            return
        want_human = entity.kind == "name"
        items = []
        from panoptes.names import is_quoted, not_the_quoted
        for qid, it in (d.get("entities") or {}).items():
            called = [v.get("value", "") for v in it.get("labels", {}).values()]
            if is_quoted(entity.value) and any(map(not_the_quoted, called)) and not any(_same_name(x, entity.value) for x in called):
                continue            # "George Bush" in quotation marks isn't George W. Bush, though he is listed under both
            kinds = {c["mainsnak"].get("datavalue", {}).get("value", {}).get("id")
                     for c in it.get("claims", {}).get("P31", []) if c.get("mainsnak", {}).get("datavalue")}
            if want_human == ("Q5" in kinds):
                items.append((qid, it))
        if not items:
            return
        known_handles = {u.lower() for u in (ctx.knowledge.trusted_values("username") if ctx.knowledge else [])}
        known_domains = {u.lower() for u in (ctx.knowledge.trusted_values("domain") if ctx.knowledge else [])}
        ambiguous = len(items) > 1
        for qid, it in items[:3]:
            # what Wikidata keeps only to say that it is wrong isn't a fact
            claims = {p: [c for c in cs if c.get("rank") != "deprecated"] for p, cs in it.get("claims", {}).items()}
            handles = {p: [self._str(c) for c in claims.get(p, []) if self._str(c)] for p in WD_HANDLES}
            sites = [self._str(c) for c in claims.get("P856", []) if self._str(c)]
            tie = ({h.lower() for v in handles.values() for h in v} & known_handles) or (
                {re.sub(r"^https?://(www\.)?", "", s).split("/")[0].lower() for s in sites} & known_domains)
            base = 0.9 if tie else 0.45 if ambiguous else 0.6
            url = f"https://www.wikidata.org/wiki/{qid}"
            extra = {"wikidata": qid}
            if tie:
                extra["corroborated_by"] = [f"username '{sorted(tie)[0]}' is listed on Wikidata"]
            desc = (it.get("descriptions", {}).get("en") or {}).get("value")
            label = wd_label(it) or entity.value
            yield Finding(category="profile", title="Wikidata description", value=f"{label}: {desc}" if desc else label,
                          url=url, source=self.name, target=entity, confidence=base, data=extra)
            if want_human:
                for f in self._other_names(entity, it, url, base, extra):
                    yield f
                    if f.title == "Name in Latin letters" and f.pivots and not latin_forms(entity.value):
                        # handles are always in Latin letters, and a Hindi or Arabic name can't be spelled out without this entry
                        for cand in username_candidates(f.value)[:5]:
                            yield Finding(category="lead", title="Username candidate", value=cand, source=self.name, target=entity, confidence=0.65,
                                          pivots=[Entity("username", cand)])
            wiki = (it.get("sitelinks", {}).get("enwiki") or {}).get("url")
            if wiki:
                yield Finding(category="web", title="Wikipedia article", value=wiki, url=wiki, source=self.name,
                              target=entity, confidence=base)
            ids = sorted({c["mainsnak"]["datavalue"]["value"]["id"] for p, (_, hint) in WD_FACTS.items()
                          for c in claims.get(p, []) if hint in ("place", "item", "person")
                          and c.get("mainsnak", {}).get("datavalue", {}).get("type") == "wikibase-entityid"})
            ids += [v for c in claims.get("P69", []) for p in WD_STUDY for v in self._qualified(c, p)]
            labels = await self._labels(list(dict.fromkeys(ids))[:200], ctx)
            for p, (title, hint) in WD_FACTS.items():
                for c in claims.get(p, [])[:60]:
                    dv = c.get("mainsnak", {}).get("datavalue") or {}
                    if hint == "date" and dv.get("type") == "time":
                        t = dv["value"]["time"].lstrip("+")
                        prec = dv["value"].get("precision", 11)
                        val = t[:10] if prec >= 11 else t[:7] if prec == 10 else t[:4]
                        yield Finding(category="profile", title=title, value=val, url=url, source=self.name,
                                      target=entity, confidence=base, data={**extra, "date": val})
                    elif dv.get("type") == "wikibase-entityid":
                        v = labels.get(dv["value"]["id"])
                        if not v:
                            continue
                        cat = {"place": "location", "person": "relationship"}.get(hint, "profile")
                        piv = ([Entity("location", v)] if hint == "place" else
                               [Entity("name", v)] if hint == "person" and len(v.split()) >= 2 else
                               [Entity("company", v)] if p in ("P108", "P749") else [])
                        when = self._period(c)
                        if p == "P69":
                            when |= {key: ", ".join(x) for q, key in WD_STUDY.items() if (x := [labels[v] for v in self._qualified(c, q) if labels.get(v)])}
                        # a former home is still a home, only not the one they have now
                        past = p in ("P551", "P108", "P26", "P159") and when.get("to")
                        yield Finding(category=cat, title=title, value=v, url=url, source=self.name, target=entity,
                                      confidence=round(base * 0.8, 3) if past else base, data={**extra, **when}, pivots=piv if base >= 0.6 else [])
            for p, vals in handles.items():
                platform, tmpl, kind = WD_HANDLES[p]
                for v in vals[:3]:
                    link = tmpl.format(v) if tmpl else None
                    yield Finding(category="account" if link else "profile", title=f"{platform} (Wikidata)",
                                  value=link or v, url=link, source=self.name, target=entity, confidence=base,
                                  data={**extra, "handle": v},
                                  pivots=[Entity(kind, v)] if kind and base >= 0.6 else [])
            for s in sites[:3]:
                from panoptes.detect import normalize_domain
                yield Finding(category="profile", title="Official website", value=s, url=s, source=self.name,
                              target=entity, confidence=base, data=extra,
                              pivots=[Entity("domain", normalize_domain(s))] if base >= 0.6 else [])
            for c in claims.get("P18", [])[:1]:
                f = self._str(c)
                if f:
                    img = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(f.replace(' ', '_'))}?width=400"
                    yield Finding(category="image", title="Wikidata photo", value=img, url=img, source=self.name,
                                  target=entity, confidence=base, data=extra)

    def _other_names(self, e: Entity, it: dict, url: str, conf: float, extra: dict) -> list[Finding]:
        """The same person's name in the other alphabet, as they write it: '岸田文雄' and 'Fumio Kishida'."""
        from panoptes.scripts import east_asian_name, script_of
        labels = {k: v.get("value", "") for k, v in it.get("labels", {}).items()}
        claims = it.get("claims", {})
        if script_of(e.value) != "latin":
            found = [("Name in Latin letters", wd_label(it))]
        else:
            own = [((c.get("mainsnak", {}).get("datavalue") or {}).get("value") or {}).get("text", "") for c in claims.get("P1559", [])]
            lands = [((c.get("mainsnak", {}).get("datavalue") or {}).get("value") or {}).get("id") for c in claims.get("P27", [])]
            found = [("Name as written at home", x) for x in own + [labels.get(WD_HOME.get(q, ""), "") for q in lands]]
            found.sort(key=lambda x: " " in x[1] and east_asian_name(x[1]))       # '岸田文雄' before '岸田 文雄', which is the same
        out = []
        for title, name in found:
            name = re.sub(r"\s*[(（].*?[)）]", "", name).strip()
            if name and (script_of(name) == "latin") != (script_of(e.value) == "latin") and name.replace(" ", "") not in [f.value.replace(" ", "") for f in out] \
                    and not (e.exact and not east_asian_name(name) and len(name.split()) != len(e.value.split())):
                out.append(Finding(category="alias", title=title, value=name, url=url, source=self.name, target=e, confidence=max(conf, 0.5),
                                   data=dict(extra), pivots=[Entity("name", name, exact=e.exact)] if conf >= 0.6 else []))
        return out[:2]

    @staticmethod
    def _qualified(claim: dict, prop: str) -> list[str]:
        """What an entry says about itself: which degree, in which subject."""
        return [v["id"] for q in (claim.get("qualifiers") or {}).get(prop, []) if isinstance(v := (q.get("datavalue") or {}).get("value"), dict) and v.get("id")]

    @staticmethod
    def _period(claim: dict) -> dict:
        """When a home, a job or a marriage began and ended."""
        out = {}
        for prop, key in (("P580", "from"), ("P582", "to"), ("P585", "date")):
            for q in (claim.get("qualifiers") or {}).get(prop, [])[:1]:
                t = ((q.get("datavalue") or {}).get("value") or {})
                if t.get("time"):
                    n = {11: 10, 10: 7}.get(t.get("precision", 11), 4)
                    out[key] = t["time"].lstrip("+")[:n]
        return out

    @staticmethod
    def _str(claim) -> str | None:
        dv = claim.get("mainsnak", {}).get("datavalue") or {}
        return dv.get("value") if dv.get("type") == "string" else None

    async def _labels(self, ids: list[str], ctx: Context) -> dict[str, str]:
        if not ids:
            return {}
        out = {}
        for i in range(0, len(ids), 50):                 # as many as Wikidata answers at once
            d = await self._api(ctx, {"action": "wbgetentities", "ids": "|".join(ids[i:i + 50]), "props": "labels", "languages": "en|mul"})
            out |= {k: wd_label(v) for k, v in ((d or {}).get("entities") or {}).items() if wd_label(v)}
        return out


# ----------------------------------------------------------------------------- Wayback history of profiles

META = re.compile(r'<meta[^>]+(?:name|property)=["\'](?:og:description|description|og:title)["\'][^>]*content=["\']([^"\']{3,400})',
                  re.I)


class ProfileHistorySource(Source):
    name = "profile-history"
    kinds = ("username",)
    stage = "late"
    description = ("Wayback Machine history of every found account: when it first existed, and former names, bios "
                   "and emails that have since been removed")

    async def search(self, entity: Entity, ctx: Context):
        accounts = sorted((f for f in findings_for(ctx, entity, "account") if f.confidence >= 0.75 and f.url),
                          key=lambda f: -f.confidence)[:14]
        if not accounts:
            return
        from panoptes.sources.archives import Unanswered, unfinished
        sem = asyncio.Semaphore(4)
        missed = []

        async def one(f: Finding):
            async with sem:
                try:
                    return f, await self._history(f.url, ctx)
                except Unanswered:
                    missed.append(f)
                    return f, None
                except (httpx.HTTPError, ValueError, IndexError, KeyError):
                    return f, None
        done = 0
        for fut in asyncio.as_completed([one(f) for f in accounts]):
            f, hist = await fut
            done += 1
            ctx.progress(self.name, entity, done, len(accounts))
            if not hist:
                continue
            ts, snap, text = hist
            date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}"
            site = f.title
            yield Finding(category="history", title=f"{site} first archived", value=date, url=snap, source=self.name,
                          target=entity, confidence=0.9, data={"profile": f.url, "date": date})
            # Only an old snapshot can show what the person has since changed - a recent one is just today's page.
            if not text or ts[:8] > (datetime.date.today() - datetime.timedelta(days=365)).strftime("%Y%m%d"):
                continue
            current = _fold(" ".join(str(f.data.get(k, "")) for k in ("page_title", "page_desc", "display_name")))
            metas = [htmlmod.unescape(t).strip() for t in META.findall(text)]
            title = re.search(r"<title[^>]*>([^<]{2,200})</title>", text, re.I)
            old = next((m for m in metas if len(m) > 15), None) or (htmlmod.unescape(title.group(1)).strip() if title else "")
            folded = _fold(old)
            generic = re.search(r"\b(sign in|log in|sign up|discover|join .* today|page not found|the world's|"
                                r"welcome to)\b", folded)
            if current and folded and folded not in current and current not in folded and not generic:
                yield Finding(category="history", title=f"{site} former profile text ({date})", value=old[:400],
                              url=snap, source=self.name, target=entity, confidence=0.7,
                              data={"profile": f.url, "date": date, "current": current[:200]})
            host = (re.sub(r"^https?://", "", f.url).split("/")[0]).lower().removeprefix("www.")
            # "@user@host" is a fediverse handle, not an email address.
            handles = {m.lower() for m in re.findall(r"@([\w.\-]+@[\w.\-]+)", text)}
            for em in sorted(e for e in extract_emails(text) if e not in handles and not e.endswith("@" + host))[:3]:
                yield Finding(category="email", title=f"Email in archived {site} profile", value=em, url=snap,
                              source=self.name, target=entity, confidence=0.6, pivots=[Entity("email", em)],
                              data={"date": date, "note": "seen on an old snapshot of the profile page"})
        if missed:
            unfinished(ctx, self.name, entity)              # the archive is down: asked again at the end

    async def _history(self, url: str, ctx: Context):
        from panoptes.sources.archives import Unanswered, ask, first_snapshot
        got = await first_snapshot(ctx, url)
        if not got:
            return None
        ts, original = got
        snap = f"https://web.archive.org/web/{ts}/{original}"
        try:
            page = await ask(ctx, f"https://web.archive.org/web/{ts}id_/{original}", waits=(4,))
            text = page.text[:400_000] if page.status_code == 200 else ""
        except Unanswered:
            text = ""
        return ts, snap, text


# ----------------------------------------------------------------------------- developer registries

class DevRegistriesSource(Source):
    name = "dev-registries"
    kinds = ("username",)
    description = "Developer identities: crates.io, Codeberg and Gitea profiles (full name, location, website, bio, email, created)"

    async def search(self, entity: Entity, ctx: Context):
        from panoptes.sources.profiles import _Out
        u = entity.value
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,40}", u):
            return

        async def crates():
            r = await ctx.get(f"https://crates.io/api/v1/users/{u}", headers=API_HEADERS)
            if r.status_code != 200:
                return []
            d = r.json().get("user") or {}
            o = _Out(self.name, entity, "crates.io", f"https://crates.io/users/{u}")
            o.account(created=(d.get("created_at") or "")[:10])
            o.name(d.get("name"))
            o.avatar(d.get("avatar"))
            if d.get("url"):
                o.field("linked account", d["url"], conf=0.95, pivots=[Entity("username", d["url"].rstrip("/").split("/")[-1])])
            if d.get("created_at"):
                o.field("joined", d["created_at"][:10], conf=0.95)
            return o.items

        async def gitea(host: str, label: str):
            r = await ctx.get(f"https://{host}/api/v1/users/{u}", headers=API_HEADERS)
            if r.status_code != 200:
                return []
            d = r.json()
            if (d.get("login") or "").lower() != u.lower():
                return []
            o = _Out(self.name, entity, label, d.get("html_url") or f"https://{host}/{u}")
            o.account(created=(d.get("created") or "")[:10])
            o.name(d.get("full_name"))
            o.location(d.get("location"))
            o.bio(d.get("description"))
            o.avatar(d.get("avatar_url"))
            if d.get("website"):
                o.field("website", d["website"], conf=0.9)
            em = d.get("email") or ""
            if em and "noreply" not in em:
                o.email(em, how=f"{label} public profile")
            if d.get("created"):
                o.field("joined", d["created"][:10], conf=0.95)
            return o.items

        jobs = [crates(), gitea("codeberg.org", "Codeberg"), gitea("gitea.com", "Gitea")]
        for res in await asyncio.gather(*jobs, return_exceptions=True):
            if isinstance(res, list):
                for f in res:
                    yield f


# ----------------------------------------------------------------------------- reverse IP

class ReverseIPSource(Source):
    name = "reverse-ip"
    kinds = ("ip",)
    description = "Other domains hosted on the same IP address (HackerTarget) - a personal server often hosts the owner's other sites"

    async def search(self, entity: Entity, ctx: Context):
        if ":" in entity.value:          # IPv4 only
            return
        r = await ctx.get("https://api.hackertarget.com/reverseiplookup/", params={"q": entity.value}, headers=API_HEADERS)
        text = r.text.strip()
        if r.status_code != 200 or not text or "error" in text.lower() or "api count" in text.lower():
            if "api count" in text.lower():
                ctx.log("reverse-ip: HackerTarget's free daily limit is used up", "warning")
            return
        domains = sorted({d.strip().lower().removeprefix("www.") for d in text.splitlines()
                          if re.fullmatch(r"[a-z0-9.\-]+\.[a-z]{2,}", d.strip().lower())})
        if not domains:
            return
        shared = len(domains) > 25
        yield Finding(category="network", title="Domains on this IP", value=f"{len(domains)} domain(s)"
                      + (" - shared hosting" if shared else ""), source=self.name, target=entity, confidence=0.85,
                      data={"domains": domains[:200]})
        if shared:
            return
        for d in domains:
            yield Finding(category="related-domain", title="Co-hosted domain", value=d, url=f"https://{d}",
                          source=self.name, target=entity, confidence=0.65 if len(domains) <= 5 else 0.5,
                          pivots=[Entity("domain", d)])
