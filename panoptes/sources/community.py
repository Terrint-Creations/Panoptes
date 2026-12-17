"""Community platforms with public profile APIs that other sources don't read yet.

Besides what a profile says, some of these say where and how somebody spends their time: the Wikipedia languages they
edit, the places they map on OpenStreetMap, the subreddits they post in (from a public archive, so a deleted or
hidden profile still answers).
"""
from __future__ import annotations

import asyncio
import html as htmlmod
import re
import xmlrpc.client
from email.utils import getaddresses
from statistics import median
from urllib.parse import quote

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source, patient_get
from panoptes.sources.profiles import _Out, _ts

LANGS = {"en": "English", "de": "German", "fr": "French", "es": "Spanish", "it": "Italian", "pt": "Portuguese",
         "ru": "Russian", "ja": "Japanese", "zh": "Chinese", "pl": "Polish", "nl": "Dutch", "sv": "Swedish",
         "no": "Norwegian", "da": "Danish", "fi": "Finnish", "is": "Icelandic", "ar": "Arabic", "tr": "Turkish",
         "uk": "Ukrainian", "cs": "Czech", "hu": "Hungarian", "ko": "Korean", "he": "Hebrew", "fa": "Persian",
         "id": "Indonesian", "vi": "Vietnamese", "ro": "Romanian", "el": "Greek", "ca": "Catalan", "sr": "Serbian",
         "hi": "Hindi", "th": "Thai", "bg": "Bulgarian", "hr": "Croatian", "sk": "Slovak", "et": "Estonian",
         "lt": "Lithuanian", "lv": "Latvian", "sl": "Slovenian"}


def _text(s) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", str(s or "")))).strip()


def _same(a, b) -> bool:
    return str(a or "").lower() == str(b or "").lower()


class ProfileReaders(Source):
    """A source made of many small profile readers: every `_on_<site>` method is asked about the handle at once, and one
    that fails or changes its answer never stops the others."""

    async def search(self, entity: Entity, ctx: Context):
        u = entity.value.strip()
        if not re.fullmatch(r"[\w.\-]{2,40}", u):
            return
        jobs = [getattr(self, n) for n in dir(self) if n.startswith("_on_")]
        done = 0
        for fut in asyncio.as_completed([self._safe(j, u, entity, ctx) for j in jobs]):
            for f in await fut:
                yield f
            done += 1
            ctx.progress(self.name, entity, done, len(jobs))

    async def _safe(self, job, u, e, ctx) -> list[Finding]:
        try:
            return (await job(u, e, ctx)) or []
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            return []

    async def _json(self, ctx, url, accept=None, **kw):
        r = await patient_get(ctx, url, headers={**API_HEADERS, **({"Accept": accept} if accept else {})}, timeout=20, **kw)
        return r.json() if r.status_code == 200 else None


class CommunityProfilesSource(ProfileReaders):
    name = "community-profiles"
    kinds = ("username",)
    description = ("Profiles and activity on Reddit (public archive), Wikipedia, OpenStreetMap, Stack Overflow, Hugging "
                   "Face, Kick, Freelancer, iNaturalist, Launchpad, Lemmy, Liberapay, SourceForge, Lobsters, Kitsu, "
                   "Modrinth, Open Library, Scratch, Imgur, PyPI and Hypothesis")

    async def _on_reddit(self, u, e, ctx):
        base = "https://arctic-shift.photon-reddit.com/api/users"
        d = ((await self._json(ctx, f"{base}/search", params={"author": u}) or {}).get("data") or [])
        me = next((x for x in d if _same(x.get("author"), u)), None)
        if not me:
            return []
        m = me.get("_meta") or {}
        o = _Out(self.name, e, "Reddit", f"https://www.reddit.com/user/{me['author']}")
        first = [x for x in (m.get("earliest_comment_at"), m.get("earliest_post_at")) if x]
        last = [x for x in (m.get("last_comment_at"), m.get("last_post_at")) if x]
        o.account(conf=0.95, posts=m.get("num_posts"), comments=m.get("num_comments"), karma=m.get("total_karma"),
                  first_seen=_ts(min(first)) if first else None, last_seen=_ts(max(last)) if last else None,
                  note="from a public archive, so it answers even when the profile is hidden or deleted")
        if first:
            o.field("first seen", _ts(min(first)), cat="activity")
        if last:
            o.field("last seen", _ts(max(last)), cat="activity")
        subs = (await self._json(ctx, f"{base}/interactions/subreddits", params={"author": u, "limit": 15}) or {}).get("data")
        if subs:
            o.field("top communities", ", ".join(f"r/{s['subreddit']} ({s['count']})" for s in subs[:15]), cat="activity")
        return o.items

    async def _on_wikimedia(self, u, e, ctx):
        d = await self._json(ctx, "https://en.wikipedia.org/w/api.php", params={
            "action": "query", "meta": "globaluserinfo", "guiuser": u, "guiprop": "merged|editcount", "format": "json"})
        g = ((d or {}).get("query") or {}).get("globaluserinfo") or {}
        if "missing" in g or not g.get("name"):
            return []
        edits = sorted(((w.get("editcount") or 0, w.get("wiki") or "") for w in g.get("merged") or []), reverse=True)
        active = [(n, w) for n, w in edits if n > 0]
        o = _Out(self.name, e, "Wikipedia", f"https://meta.wikimedia.org/wiki/Special:CentralAuth/{quote(g['name'])}")
        o.account(conf=0.9 if active else 0.6, edits=g.get("editcount"), created=(g.get("registration") or "")[:10],
                  home_wiki=g.get("home"))
        wikis = [(n, w.removesuffix("wiki")) for n, w in active if w.removesuffix("wiki") in LANGS]
        if wikis and sum(n for n, _ in wikis) >= 10:
            o.field("languages edited", ", ".join(f"{LANGS[w]} ({n})" for n, w in wikis[:6]), conf=0.7)
        home = (g.get("home") or "").removesuffix("wiki")
        if home in LANGS and home != "en":
            o.field("home language", LANGS[home], conf=0.65)
        if g.get("registration"):
            o.field("joined", g["registration"][:10])
        return o.items

    async def _on_osm(self, u, e, ctx):
        d = await self._json(ctx, "https://api.openstreetmap.org/api/0.6/changesets.json", params={"display_name": u})
        sets = (d or {}).get("changesets") or []
        if not sets:
            return []
        o = _Out(self.name, e, "OpenStreetMap", f"https://www.openstreetmap.org/user/{quote(u)}")
        o.account(conf=0.95, recent_changesets=len(sets), last_seen=max(s.get("created_at", "") for s in sets)[:10])
        # People map where they live: the middle of their small edits is a strong hint. Big boxes are bulk edits.
        small = [s for s in sets if s.get("min_lat") is not None
                 and s["max_lat"] - s["min_lat"] < 0.3 and s["max_lon"] - s["min_lon"] < 0.5]
        if len(small) >= 5:
            lat = median((s["min_lat"] + s["max_lat"]) / 2 for s in small)
            lon = median((s["min_lon"] + s["max_lon"]) / 2 for s in small)
            near = sum(1 for s in small if abs((s["min_lat"] + s["max_lat"]) / 2 - lat) < 0.5
                       and abs((s["min_lon"] + s["max_lon"]) / 2 - lon) < 0.8)
            if near / len(small) >= 0.5:
                o.field("map edits centre on", f"{lat:.3f}, {lon:.3f}", cat="location", conf=0.65,
                        url=f"https://www.openstreetmap.org/#map=12/{lat:.4f}/{lon:.4f}",
                        note=f"{near} of the last {len(small)} local map edits are around this point")
        return o.items

    async def _on_stackoverflow(self, u, e, ctx):
        d = await self._json(ctx, "https://api.stackexchange.com/2.3/users", params={
            "inname": u, "site": "stackoverflow", "pagesize": 10, "sort": "reputation"})
        out = []
        for x in [x for x in (d or {}).get("items", []) if _same(x.get("display_name"), u)][:2]:
            o = _Out(self.name, e, "Stack Overflow", x.get("link"))
            o.account(conf=0.65, reputation=x.get("reputation"), created=_ts(x.get("creation_date")),
                      last_seen=_ts(x.get("last_access_date")), note="display names there aren't unique")
            o.location(x.get("location"), conf=0.6)
            if x.get("website_url"):
                o.field("website", x["website_url"], conf=0.6)
            o.avatar(x.get("profile_image"))
            out += o.items
        return out

    async def _on_huggingface(self, u, e, ctx):
        d = await self._json(ctx, f"https://huggingface.co/api/users/{u}/overview")
        if not d or d.get("error") or not d.get("avatarUrl"):
            return []
        o = _Out(self.name, e, "Hugging Face", f"https://huggingface.co/{u}")
        o.account(models=d.get("numModels"), datasets=d.get("numDatasets"), spaces=d.get("numSpaces"),
                  followers=d.get("numFollowers"), created=(d.get("createdAt") or "")[:10])
        o.name(d.get("fullname"))
        o.bio(d.get("details"))
        for org in (d.get("orgs") or [])[:6]:
            o.field("organisation", org.get("fullname") or org.get("name"), conf=0.75)
        return o.items

    async def _on_kick(self, u, e, ctx):
        d = await self._json(ctx, f"https://kick.com/api/v2/channels/{u}")
        me = (d or {}).get("user") or {}
        if not me:
            return []
        o = _Out(self.name, e, "Kick", f"https://kick.com/{d.get('slug') or u}")
        o.account(followers=d.get("followers_count") or d.get("followersCount"))
        o.bio(me.get("bio"))
        o.location(", ".join(x for x in (me.get("city"), me.get("state"), me.get("country")) if x))
        for k in ("instagram", "twitter", "youtube", "tiktok", "facebook", "discord"):
            if me.get(k):
                raw = str(me[k]).strip().rstrip("/")
                h = "" if "channel/" in raw else raw.split("/")[-1].lstrip("@")
                o.field(k, me[k], conf=0.85,
                        pivots=[Entity("username", h)] if re.fullmatch(r"[\w.\-]{3,30}", h) and k != "discord" else [])
        o.avatar(me.get("profile_pic"))
        return o.items

    async def _on_freelancer(self, u, e, ctx):
        d = await self._json(ctx, "https://www.freelancer.com/api/users/0.1/users/",
                             params={"usernames[]": u, "compact": "true"})
        users = (((d or {}).get("result") or {}).get("users") or {})
        me = next((x for x in users.values() if _same(x.get("username"), u)), None)
        if not me:
            return []
        o = _Out(self.name, e, "Freelancer", f"https://www.freelancer.com/u/{me['username']}")
        o.account(created=_ts(me.get("registration_date")), closed=me.get("closed") or None)
        if not me.get("closed"):
            o.name(me.get("public_name") or me.get("display_name"))
            loc = me.get("location") or {}
            o.location(", ".join(x for x in (loc.get("city"), (loc.get("country") or {}).get("name")) if x))
            o.field("headline", me.get("tagline"))
        return o.items

    async def _on_inaturalist(self, u, e, ctx):
        d = await self._json(ctx, "https://api.inaturalist.org/v1/users/autocomplete", params={"q": u, "per_page": 5})
        me = next((x for x in (d or {}).get("results", []) if _same(x.get("login"), u)), None)
        if not me:
            return []
        o = _Out(self.name, e, "iNaturalist", f"https://www.inaturalist.org/people/{me['login']}")
        o.account(observations=me.get("observations_count"), created=(me.get("created_at") or "")[:10])
        o.name(me.get("name"))
        if me.get("orcid"):
            o.field("ORCID", me["orcid"], url=me["orcid"])
        o.avatar(me.get("icon_url") or me.get("icon"))
        if (me.get("observations_count") or 0) >= 10:
            # the places someone records wildlife are public on every observation
            obs = await self._json(ctx, "https://api.inaturalist.org/v1/observations",
                                   params={"user_login": me["login"], "per_page": 60, "order_by": "created_at"})
            places: dict[str, int] = {}
            for x in (obs or {}).get("results", []):
                p = ", ".join(w.strip() for w in (x.get("place_guess") or "").split(",")[-2:] if not re.search(r"\d", w))
                if p:
                    places[p] = places.get(p, 0) + 1
            if places:
                best, n = max(places.items(), key=lambda kv: kv[1])
                if n >= 8:
                    o.field("observations mostly in", best, cat="location", conf=0.6,
                            note=f"{n} of the latest {sum(places.values())} observations")
        return o.items

    async def _on_launchpad(self, u, e, ctx):
        d = await self._json(ctx, f"https://api.launchpad.net/1.0/~{quote(u.lower())}")
        if not d or d.get("is_team"):
            return []
        o = _Out(self.name, e, "Launchpad", d.get("web_link") or f"https://launchpad.net/~{u}")
        o.account(created=(d.get("date_created") or "")[:10], karma=d.get("karma"))
        o.name(d.get("display_name"))
        if d.get("time_zone") not in (None, "", "UTC"):
            o.field("time zone", d["time_zone"], conf=0.8)
        o.bio(d.get("description"))
        return o.items

    async def _on_lemmy(self, u, e, ctx):
        out = []
        for inst in ("lemmy.world", "lemmy.ml", "sh.itjust.works", "feddit.org"):
            try:
                d = await self._json(ctx, f"https://{inst}/api/v3/user", params={"username": u})
            except (httpx.HTTPError, ValueError):
                continue
            p = ((d or {}).get("person_view") or {}).get("person") or {}
            if not _same(p.get("name"), u) or not p.get("local", True):
                continue                            # another server's user, seen through this one
            counts = (d["person_view"].get("counts") or {})
            o = _Out(self.name, e, f"Lemmy ({inst})", p.get("actor_id") or f"https://{inst}/u/{u}")
            o.account(conf=0.75, created=(p.get("published") or "")[:10], posts=counts.get("post_count"),
                      comments=counts.get("comment_count"))
            o.display(p.get("display_name"))
            o.bio(p.get("bio"))
            o.avatar(p.get("avatar"))
            out += o.items
        return out

    async def _on_liberapay(self, u, e, ctx):
        d = await self._json(ctx, f"https://liberapay.com/{u}/public.json")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Liberapay", f"https://liberapay.com/{d['username']}")
        o.account(patrons=d.get("npatrons"))
        o.name(d.get("display_name"))
        for site, accts in (d.get("elsewhere") or {}).items():
            for a in (accts if isinstance(accts, list) else [accts]):
                h = (a or {}).get("user_name")
                if h:
                    o.field(f"linked {site}", h, conf=0.95, note="proven by the owner on Liberapay",
                            pivots=[Entity("username", h)] if re.fullmatch(r"[\w.\-]{3,39}", h) else [])
        o.avatar(d.get("avatar"))
        return o.items

    async def _on_sourceforge(self, u, e, ctx):
        d = await self._json(ctx, f"https://sourceforge.net/rest/u/{quote(u.lower())}/profile")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "SourceForge", f"https://sourceforge.net/u/{u}/profile/")
        o.account(created=(d.get("joined") or "")[:10], projects=len(d.get("projects") or []))
        o.name(d.get("name"))
        loc = d.get("localization") or {}
        o.location(", ".join(x for x in (loc.get("city"), loc.get("country")) if x))
        for w in (d.get("webpages") or [])[:5]:
            o.field("website", w)
        for s in d.get("socialnetworks") or []:
            o.field(f"linked {s.get('socialnetwork')}", s.get("accounturl"), conf=0.9)
        return o.items

    async def _on_lobsters(self, u, e, ctx):
        d = await self._json(ctx, f"https://lobste.rs/~{u}.json")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Lobsters", f"https://lobste.rs/~{d['username']}")
        o.account(created=(d.get("created_at") or "")[:10], karma=d.get("karma"))
        o.bio(_text(d.get("about")))
        for k in ("github_username", "twitter_username"):
            if d.get(k):
                o.field(f"linked {k.split('_')[0]}", d[k], conf=0.95, pivots=[Entity("username", d[k])])
        return o.items

    async def _on_kitsu(self, u, e, ctx):
        d = await self._json(ctx, "https://kitsu.io/api/edge/users", accept="application/vnd.api+json", params={"filter[slug]": u.lower()})
        rows = (d or {}).get("data") or []
        a = rows[0].get("attributes") if rows else None
        if not a or not _same(a.get("slug"), u):
            return []
        o = _Out(self.name, e, "Kitsu", f"https://kitsu.app/users/{a['slug']}")
        o.account(created=(a.get("createdAt") or "")[:10], followers=a.get("followersCount"))
        o.location(a.get("location"))
        o.bio(a.get("about"))
        o.field("birthday", a.get("birthday"))
        for old in (a.get("pastNames") or [])[:6]:
            o.field("former username", old, conf=0.85,
                    pivots=[Entity("username", old)] if re.fullmatch(r"[\w.\-]{4,30}", old) else [])
        return o.items

    async def _on_modrinth(self, u, e, ctx):
        d = await self._json(ctx, f"https://api.modrinth.com/v2/user/{u}")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Modrinth", f"https://modrinth.com/user/{d['username']}")
        o.account(created=(d.get("created") or "")[:10], role=d.get("role"))
        o.display(d.get("name"))
        o.bio(d.get("bio"))
        o.avatar(d.get("avatar_url"))
        return o.items

    async def _on_openlibrary(self, u, e, ctx):
        d = await self._json(ctx, f"https://openlibrary.org/people/{u}.json")
        if not d or not d.get("displayname"):
            return []
        o = _Out(self.name, e, "Open Library", f"https://openlibrary.org/people/{u}")
        o.account(created=((d.get("created") or {}).get("value") or "")[:10])
        o.name(d["displayname"], conf=0.75)
        return o.items

    async def _on_scratch(self, u, e, ctx):
        d = await self._json(ctx, f"https://api.scratch.mit.edu/users/{u}")
        if not d or not _same(d.get("username"), u):
            return []
        p = d.get("profile") or {}
        o = _Out(self.name, e, "Scratch", f"https://scratch.mit.edu/users/{d['username']}/")
        o.account(created=((d.get("history") or {}).get("joined") or "")[:10])
        o.location(p.get("country"), conf=0.6)
        o.bio(p.get("bio"))
        return o.items

    async def _on_imgur(self, u, e, ctx):
        # the public client id Imgur's own web pages use
        d = await self._json(ctx, f"https://api.imgur.com/account/v1/accounts/{u}", params={"client_id": "546c25a59c58ad7"})
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Imgur", f"https://imgur.com/user/{d['username']}")
        o.account(created=(d.get("created_at") or "")[:10], reputation=d.get("reputation_count"))
        o.bio(d.get("bio"))
        return o.items

    async def _on_pypi(self, u, e, ctx):
        """PyPI's own API: the profile pages sit behind a bot check, the API doesn't, and the packages name their author."""
        r = await ctx.post("https://pypi.org/pypi", content=xmlrpc.client.dumps((u,), "user_packages"),
                           headers={"User-Agent": API_HEADERS["User-Agent"], "Content-Type": "text/xml"}, timeout=20)
        if r.status_code != 200:
            return []
        try:
            (rows,), _ = xmlrpc.client.loads(r.content)
        except (xmlrpc.client.Error, SyntaxError):      # a fault (rate limit) or not XML
            return []
        except Exception:                               # expat's own error type
            return []
        owned = [p for role, p in rows if role == "Owner"]
        if not rows:
            return []
        names = [p for _role, p in rows]
        o = _Out(self.name, e, "PyPI", f"https://pypi.org/user/{quote(u)}/")
        o.account(conf=0.95, packages=len(names))
        o.field("packages", ", ".join(names[:25]) + (f" and {len(names) - 25} more" if len(names) > 25 else ""),
                conf=0.95, cat="activity")
        # Only packages with no other owner say whose name and address the metadata carries.
        infos = await asyncio.gather(*(self._json(ctx, f"https://pypi.org/pypi/{quote(p)}/json") for p in owned[:8]),
                                     return_exceptions=True)
        people: dict[tuple[str, str], int] = {}
        for d in infos:
            if not isinstance(d, dict):
                continue
            roles = ((d.get("ownership") or {}).get("roles")) or []
            if [x.get("user", "").lower() for x in roles] != [u.lower()]:
                continue
            i = d.get("info") or {}
            found = [(n or i.get("author") or "", a) for n, a in getaddresses([i.get("author_email") or ""]) if "@" in a]
            for who in ([found[0]] if len(found) == 1 else [] if found else [(i.get("author") or "", "")]):
                people[who] = people.get(who, 0) + 1
        seen = set()
        for (name, mail), n in sorted(people.items(), key=lambda x: -x[1])[:3]:
            note = f"author on {n} package(s) only this account owns"
            conf = 0.85 if n > 1 else 0.7
            if re.fullmatch(r"[^\W\d_][\w.'\-]+( [\w.'\-]+){1,3}", name.strip()) and name.lower() not in seen:
                seen.add(name.lower())
                o.field("name", name.strip(), conf=conf, note=note, display_name=name.strip(),
                        pivots=[Entity("name", name.strip())])
            if mail and mail.lower() not in seen and "noreply" not in mail.lower():
                seen.add(mail.lower())
                o.field("author email", mail.lower(), conf=conf, cat="email", note=note,
                        pivots=[Entity("email", mail.lower())])
        return o.items

    async def _on_hypothesis(self, u, e, ctx):
        d = await self._json(ctx, "https://api.hypothes.is/api/search", params={"user": f"acct:{u}@hypothes.is", "limit": 20})
        rows = (d or {}).get("rows") or []
        if not rows:
            return []
        o = _Out(self.name, e, "Hypothesis", f"https://hypothes.is/users/{u}")
        o.account(annotations=d.get("total"), last_seen=(rows[0].get("updated") or "")[:10])
        o.name((rows[0].get("user_info") or {}).get("display_name"))
        hosts = list(dict.fromkeys(re.sub(r"^https?://(www\.)?", "", x.get("uri") or "").split("/")[0] for x in rows))
        o.field("reads and annotates", ", ".join(h for h in hosts[:10] if h), cat="activity")
        return o.items
