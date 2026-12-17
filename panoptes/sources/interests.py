"""Profiles that say what somebody does with their time, and who publishes software: data science, forecasting, typing,
puzzle and board games, programming contests, music, beer, video and wikis; package registries and amateur radio.

These are small sites with unusually open profiles: people who leave their name off Instagram put their town, employer
and other handles here. Each reader asks the site's own public profile endpoint about exactly this handle."""
from __future__ import annotations

import html as htmlmod
import json
import re
from urllib.parse import quote

from panoptes.models import Entity
from panoptes.sources.base import API_HEADERS
from panoptes.sources.community import ProfileReaders, _same, _text
from panoptes.sources.profiles import _Out, _ts

HANDLE = re.compile(r"@?([A-Za-z0-9_.\-]{2,40})")


def country_name(code) -> str | None:
    """'is' -> 'Iceland'. Codes that are no country (games hand out joke flags) give nothing."""
    from panoptes.knowledge import COUNTRIES
    c = str(code or "").upper()
    return next((n.title() for n, cc in COUNTRIES.items() if cc == c and len(n) > 3), None) if len(c) == 2 else None


def linked(o: _Out, site: str, handle, u: str) -> None:
    """A handle the profile says is theirs on another site: searched too, unless it is the one being searched."""
    h = str(handle or "").strip().rstrip("/").rsplit("/", 1)[-1]
    m = HANDLE.fullmatch(h)
    if m:
        h = m.group(1)
        o.field(f"linked {site} handle", h, cat="alias", conf=0.85,
                pivots=[] if _same(h, u) else [Entity("username", h)])


def website(o: _Out, value) -> None:
    v = str(value or "").strip()
    if v.startswith("http"):
        o.field("website", v, conf=0.85, url=v)


class InterestProfilesSource(ProfileReaders):
    name = "interest-profiles"
    kinds = ("username",)
    description = ("Interests and skills by handle: Kaggle, CodeChef, DMOJ, Manifold, Monkeytype, TETR.IO, Online-Go, "
                   "Bandcamp, Mixcloud, Audius, ListenBrainz, Untappd, PeerTube, Fandom, Observable, Trello, HackerRank, "
                   "Misskey and Pixelfed - with the name, town, employer "
                   "and linked handles those profiles show")

    async def _on_kaggle(self, u, e, ctx):
        d = await self._json(ctx, "https://www.kaggle.com/api/i/users.ProfileService/GetProfile", params={"userName": u})
        if not d or not _same(d.get("userName"), u):
            return []
        o = _Out(self.name, e, "Kaggle", f"https://www.kaggle.com/{d['userName']}")
        o.account(created=_ts(d.get("userJoinDate")), last_active=_ts(d.get("userLastActive")),
                  followers=d.get("totalUsersFollowingMe"), tier=str(d.get("performanceTier") or "").title())
        o.name(d.get("displayName"))
        o.location(", ".join(x for x in (d.get("city"), d.get("region"), d.get("country")) if x))
        o.field("occupation", d.get("occupation"))
        o.field("employer", d.get("organization"))
        o.bio(d.get("bio"))
        o.field("pronouns", d.get("pronouns"))
        linked(o, "github", d.get("gitHubUserName"), u)
        linked(o, "x", d.get("twitterUserName"), u)
        if "linkedin.com/in/" in str(d.get("linkedInUrl") or ""):       # its slug isn't a handle used elsewhere
            o.field("linked LinkedIn profile", d["linkedInUrl"], url=d["linkedInUrl"])
        website(o, d.get("websiteUrl"))
        if d.get("totalCompetitions"):
            o.field("competitions entered", d["totalCompetitions"], conf=0.9)
        o.avatar(d.get("userAvatarUrl"))
        return o.items

    async def _on_observable(self, u, e, ctx):
        d = await self._json(ctx, f"https://api.observablehq.com/user/@{quote(u)}")
        if not d or not _same(d.get("login"), u):
            return []
        o = _Out(self.name, e, "Observable", f"https://observablehq.com/@{d['login']}")
        o.account()
        o.name(d.get("name"))
        o.bio(d.get("bio"))
        website(o, d.get("home_url"))
        o.avatar(d.get("avatar_url"))
        return o.items

    async def _on_trello(self, u, e, ctx):
        d = await self._json(ctx, f"https://trello.com/1/members/{quote(u)}",
                             params={"fields": "fullName,bio,url,username,avatarUrl"})
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Trello", d.get("url") or f"https://trello.com/u/{u}")
        o.account()
        if not _same(d.get("fullName"), u):
            o.name(d.get("fullName"))
        o.bio(d.get("bio"))
        o.avatar(d["avatarUrl"] + "/170.png" if d.get("avatarUrl") else None)
        return o.items

    async def _on_hackerrank(self, u, e, ctx):
        d = (await self._json(ctx, f"https://www.hackerrank.com/rest/contests/master/hackers/{quote(u)}/profile") or {}).get("model") or {}
        if not _same(d.get("username"), u) or d.get("deleted"):
            return []
        o = _Out(self.name, e, "HackerRank", f"https://www.hackerrank.com/profile/{d['username']}")
        o.account(created=(d.get("created_at") or "")[:10], followers=d.get("followers_count"))
        shown = d.get("name") or ""
        if "@" in shown:                     # some sign up with their address as the name
            o.email(shown)
        else:
            o.name(shown)
        o.location(d.get("country"))
        o.field("school", d.get("school"))
        o.field("employer", d.get("company"))
        o.field("job title", d.get("job_title") or d.get("jobs_headline"))
        o.bio(d.get("short_bio"))
        website(o, d.get("website"))
        if "linkedin.com/in/" in str(d.get("linkedin_url") or ""):
            o.field("linked LinkedIn profile", d["linkedin_url"], url=d["linkedin_url"])
        linked(o, "github", d.get("github_url"), u)
        if "hackerrank/assets/gravatar" not in str(d.get("avatar")):
            o.avatar(d.get("avatar"))
        return o.items

    async def _on_misskey(self, u, e, ctx):
        r = await ctx.post("https://misskey.io/api/users/show", json={"username": u}, headers=API_HEADERS, timeout=20)
        d = r.json() if r.status_code == 200 else {}
        if not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Misskey", f"https://misskey.io/@{d['username']}")
        o.account(created=(d.get("createdAt") or "")[:10], followers=d.get("followersCount"), posts=d.get("notesCount"))
        o.name(re.sub(r":\w+:", "", d.get("name") or "").strip())
        o.location(d.get("location"))
        o.bio(d.get("description"))
        o.field("birthday", d.get("birthday"))
        for x in d.get("fields") or []:
            website(o, x.get("value"))
        o.avatar(d.get("avatarUrl"))
        return o.items

    async def _on_pixelfed(self, u, e, ctx):
        d = await self._json(ctx, "https://pixelfed.social/api/v1/accounts/lookup", params={"acct": u})
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Pixelfed", d.get("url") or f"https://pixelfed.social/{u}")
        o.account(created=(d.get("created_at") or "")[:10], followers=d.get("followers_count"), posts=d.get("statuses_count"))
        if not _same(d.get("display_name"), u):
            o.name(d.get("display_name"))
        o.bio(_text(d.get("note") or ""))
        website(o, d.get("website"))
        o.avatar(d.get("avatar"))
        return o.items

    async def _on_codechef(self, u, e, ctx):
        r = await ctx.get(f"https://www.codechef.com/users/{quote(u)}", timeout=20)
        i = r.text.find("user-details-container") if r.status_code == 200 else -1
        if i < 0 or not _same(str(r.url).rstrip("/").rsplit("/", 1)[-1], u):
            return []                                   # an unknown handle is sent to the front page
        block = r.text[i:i + 12000]
        rows = {_text(k).rstrip(":").lower(): _text(v) for k, v in
                re.findall(r"<label>(.*?)</label>\s*<span[^>]*>(.*?)</span>\s*</li>", block, re.S)}
        o = _Out(self.name, e, "CodeChef", f"https://www.codechef.com/users/{u}")
        rating = re.search(r'class="rating-number"[^>]*>\s*(\d+)', r.text)
        o.account(rating=rating.group(1) if rating else None)
        name = re.search(r"<h1[^>]*>(.*?)</h1>", block, re.S)
        o.name(_text(name.group(1)) if name else None)
        o.location(rows.get("country"))
        o.field("school / employer", rows.get("institution") or rows.get("organisation"), conf=0.8)
        return o.items

    async def _on_dmoj(self, u, e, ctx):
        d = ((await self._json(ctx, f"https://dmoj.ca/api/v2/user/{quote(u)}") or {}).get("data") or {}).get("object")
        if not d:
            return []
        o = _Out(self.name, e, "DMOJ", f"https://dmoj.ca/user/{d['username']}")
        o.account(rating=d.get("rating"), problems_solved=d.get("problem_count"))
        o.bio(_text(d.get("about")))
        return o.items

    async def _on_manifold(self, u, e, ctx):
        d = await self._json(ctx, f"https://api.manifold.markets/v0/user/{quote(u)}")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Manifold", f"https://manifold.markets/{d['username']}")
        o.account(created=_ts(d.get("createdTime")), last_active=_ts(d.get("lastBetTime")))
        o.name(d.get("name"), conf=0.75)
        o.bio(d.get("bio"))
        website(o, d.get("website"))
        linked(o, "x", d.get("twitterHandle"), u)
        linked(o, "discord", d.get("discordHandle"), u)
        o.avatar(d.get("avatarUrl"))
        return o.items

    async def _on_monkeytype(self, u, e, ctx):
        d = (await self._json(ctx, f"https://api.monkeytype.com/users/{quote(u)}/profile") or {}).get("data")
        if not d or not _same(d.get("name"), u):
            return []
        o = _Out(self.name, e, "Monkeytype", f"https://monkeytype.com/profile/{d['name']}")
        o.account(created=_ts(d.get("addedAt")), tests=(d.get("typingStats") or {}).get("completedTests"))
        more = d.get("details") or {}
        o.bio(more.get("bio"))
        social = more.get("socialProfiles") or {}
        linked(o, "github", social.get("github"), u)
        linked(o, "x", social.get("twitter"), u)
        website(o, social.get("website"))
        o.field("Discord ID", d.get("discordId"), conf=0.9)
        return o.items

    async def _on_tetrio(self, u, e, ctx):
        d = (await self._json(ctx, f"https://ch.tetr.io/api/users/{quote(u.lower())}") or {}).get("data")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "TETR.IO", f"https://ch.tetr.io/u/{d['username']}")
        o.account(created=_ts(d.get("ts")), games_played=d.get("gamesplayed"))
        o.location(country_name(d.get("country")), conf=0.7)
        o.bio(d.get("bio"))
        for site, c in (d.get("connections") or {}).items():
            linked(o, site, (c or {}).get("username"), u)
        for old in (d.get("oldusernames") or [])[:6]:
            linked(o, "former", old.get("username") if isinstance(old, dict) else old, u)
        return o.items

    async def _on_online_go(self, u, e, ctx):
        rows = (await self._json(ctx, "https://online-go.com/api/v1/players/", params={"username": u}) or {}).get("results")
        me = next((x for x in rows or [] if _same(x.get("username"), u)), None)
        if not me:
            return []
        d = await self._json(ctx, f"https://online-go.com/api/v1/players/{me['id']}") or me
        o = _Out(self.name, e, "Online-Go", f"https://online-go.com/player/{me['id']}")
        o.account(created=_ts(d.get("registration_date")))
        o.name(d.get("name"))
        o.location(country_name(d.get("country")), conf=0.75)
        o.bio(_text(d.get("about")))
        website(o, d.get("website"))
        return o.items

    async def _on_bandcamp(self, u, e, ctx):
        r = await ctx.get(f"https://bandcamp.com/{quote(u)}", headers=API_HEADERS, timeout=20)
        for blob in re.findall(r'data-blob="([^"]+)"', r.text) if r.status_code == 200 else []:
            d = json.loads(htmlmod.unescape(blob)).get("fan_data")
            if not d or not _same(d.get("username"), u):
                continue
            o = _Out(self.name, e, "Bandcamp (fan)", d.get("trackpipe_url") or f"https://bandcamp.com/{u}")
            o.account(followers=d.get("followers_count"), favourite_genre=d.get("fav_genre"))
            o.name(d.get("name"))
            o.location(d.get("location"))
            o.bio(d.get("bio"))
            website(o, d.get("website_url"))
            return o.items
        return []

    async def _on_mixcloud(self, u, e, ctx):
        d = await self._json(ctx, f"https://api.mixcloud.com/{quote(u)}/")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Mixcloud", d.get("url") or f"https://www.mixcloud.com/{u}/")
        o.account(created=_ts(d.get("created_time")), followers=d.get("follower_count"), uploads=d.get("cloudcast_count"))
        o.name(d.get("name"), conf=0.75)
        o.location(", ".join(x for x in (d.get("city"), d.get("country")) if x))
        o.bio(d.get("biog"))
        return o.items

    async def _on_audius(self, u, e, ctx):
        d = (await self._json(ctx, f"https://api.audius.co/v1/users/handle/{quote(u)}",
                              params={"app_name": "panoptes"}) or {}).get("data")
        if not d or not _same(d.get("handle"), u) or d.get("is_deactivated"):
            return []
        o = _Out(self.name, e, "Audius", f"https://audius.co/{d['handle']}")
        o.account(created=_ts(d.get("created_at")), followers=d.get("follower_count"), tracks=d.get("track_count"))
        o.name(d.get("name"), conf=0.75)
        o.location(d.get("location"))
        o.bio(d.get("bio"))
        for site in ("instagram", "twitter", "tiktok"):
            linked(o, site, d.get(f"{site}_handle"), u)
        website(o, d.get("website"))
        return o.items

    async def _on_listenbrainz(self, u, e, ctx):
        n = ((await self._json(ctx, f"https://api.listenbrainz.org/1/user/{quote(u)}/listen-count") or {}).get("payload")
             or {}).get("count")
        if not n:
            return []
        o = _Out(self.name, e, "ListenBrainz", f"https://listenbrainz.org/user/{u}/")
        p = (await self._json(ctx, f"https://api.listenbrainz.org/1/user/{quote(u)}/listens", params={"count": 1})
             or {}).get("payload") or {}
        o.account(songs_logged=n, last_active=_ts(p.get("latest_listen_ts")))
        return o.items

    async def _on_untappd(self, u, e, ctx):
        r = await ctx.get(f"https://untappd.com/user/{quote(u)}", timeout=20)
        i = r.text.find('class="info"') if r.status_code == 200 else -1
        if i < 0:
            return []
        block = r.text[i:i + 4000]

        def pick(pat):
            m = re.search(pat, block, re.S)
            return _text(m.group(1)) if m else None
        if not _same(pick(r'<p class="username">(.*?)</p>'), u):
            return []
        o = _Out(self.name, e, "Untappd", f"https://untappd.com/user/{u}")
        o.account(checkins=pick(r'<span class="stat">([\d,]+)</span>'))
        o.name(pick(r"<h1>(.*?)</h1>"))
        o.location(pick(r'<p class="location">(.*?)</p>'))
        return o.items

    async def _on_peertube(self, u, e, ctx):
        rows = (await self._json(ctx, "https://sepiasearch.org/api/v1/search/video-channels",
                                 params={"search": u, "count": 10}) or {}).get("data") or []
        for c in rows:
            owner = c.get("ownerAccount") or {}
            if not (_same(c.get("name"), u) or _same(owner.get("name"), u)):
                continue
            o = _Out(self.name, e, f"PeerTube ({c.get('host')})", c["url"])
            o.account(conf=0.9, created=_ts(c.get("createdAt")), followers=c.get("followersCount"), videos=c.get("videosCount"))
            o.display(c.get("displayName"))
            o.bio(c.get("description"))
            return o.items
        return []

    async def _on_fandom(self, u, e, ctx):
        d = await self._json(ctx, "https://community.fandom.com/api.php", params={
            "action": "query", "list": "users", "ususers": u, "usprop": "registration|editcount", "format": "json"})
        me = (((d or {}).get("query") or {}).get("users") or [{}])[0]
        if not me.get("userid"):
            return []
        o = _Out(self.name, e, "Fandom", f"https://community.fandom.com/wiki/User:{quote(me['name'])}")
        o.account(created=_ts(me.get("registration")))
        props = ((await self._json(ctx, f"https://services.fandom.com/user-attribute/user/{me['userid']}") or {})
                 .get("_embedded") or {}).get("properties") or []
        a = {p.get("name"): p.get("value") for p in props if isinstance(p, dict)}
        o.name(a.get("name"), conf=0.75)
        o.location(a.get("location"))
        o.field("occupation", a.get("occupation"))
        o.bio(a.get("bio"))
        linked(o, "discord", a.get("discordHandle"), u)
        linked(o, "x", a.get("twitter"), u)
        linked(o, "facebook", a.get("fbPage"), u)
        website(o, a.get("website"))
        return o.items


class PackageAuthorsSource(ProfileReaders):
    name = "package-authors"
    kinds = ("username",)
    description = ("Who publishes software, and amateur radio: Hex.pm and MetaCPAN authors (name, email, town, linked "
                   "handles), RubyGems, NuGet, Arch Linux AUR, Puppet Forge, Bitbucket - and US ham radio call signs "
                   "(the public licence register)")

    async def _on_hex(self, u, e, ctx):
        d = await self._json(ctx, f"https://hex.pm/api/users/{quote(u)}")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Hex.pm", f"https://hex.pm/users/{d['username']}")
        o.account(created=_ts(d.get("inserted_at")), packages=len(d.get("packages") or []))
        o.name(d.get("full_name"))
        o.email(d.get("email"), how="shown on the Hex.pm profile")
        for site, url in (d.get("handles") or {}).items():
            if site in ("GitHub", "X.com", "Twitter", "Elixir Forum", "Bluesky"):
                linked(o, site, url, u)
        return o.items

    async def _on_metacpan(self, u, e, ctx):
        if not re.fullmatch(r"[A-Za-z]{2,9}", u):
            return []
        d = await self._json(ctx, f"https://fastapi.metacpan.org/v1/author/{u.upper()}")
        if not d or not d.get("pauseid"):
            return []
        o = _Out(self.name, e, "MetaCPAN", f"https://metacpan.org/author/{d['pauseid']}")
        o.account(releases=(d.get("release_count") or {}).get("cpan"), last_active=_ts(d.get("updated")))
        o.name(d.get("name"))
        o.location(", ".join(x for x in (d.get("city"), country_name(d.get("country")) or d.get("country")) if x))
        mails = d.get("email") or []
        for m in ([mails] if isinstance(mails, str) else mails)[:4]:
            o.email(m, how="shown on the MetaCPAN profile")
        for p in (d.get("profile") or [])[:10]:
            linked(o, p.get("name") or "other", p.get("id"), u)
        sites = d.get("website") or []
        for w in ([sites] if isinstance(sites, str) else sites)[:3]:
            website(o, w)
        return o.items

    async def _on_rubygems(self, u, e, ctx):
        d = await self._json(ctx, f"https://rubygems.org/api/v1/profiles/{quote(u)}.json")
        if not d or not _same(d.get("handle"), u):
            return []
        o = _Out(self.name, e, "RubyGems", f"https://rubygems.org/profiles/{d['handle']}")
        o.account()
        o.email(d.get("email"), how="shown on the RubyGems profile")
        return o.items

    async def _on_nuget(self, u, e, ctx):
        rows = (await self._json(ctx, "https://azuresearch-usnc.nuget.org/query", params={"q": f"owner:{u}", "take": 20})
                or {}).get("data") or []
        mine = [p for p in rows if any(_same(x, u) for x in p.get("owners") or [])]
        if not mine:
            return []
        o = _Out(self.name, e, "NuGet", f"https://www.nuget.org/profiles/{u}")
        o.account(packages=", ".join(p["id"] for p in mine[:8]))
        # the author line of a package they alone own is usually their own name
        solo = [a for p in mine if len(p["owners"]) == 1 and len(p.get("authors") or []) == 1 for a in p["authors"]]
        if solo and len(set(solo)) == 1 and len(solo[0].split()) in (2, 3):
            o.name(solo[0], conf=0.7)
        return o.items

    async def _on_aur(self, u, e, ctx):
        rows = (await self._json(ctx, f"https://aur.archlinux.org/rpc/v5/search/{quote(u)}", params={"by": "maintainer"})
                or {}).get("results") or []
        if not rows:
            return []
        o = _Out(self.name, e, "Arch Linux AUR", f"https://aur.archlinux.org/packages?SeB=m&K={quote(u)}")
        o.account(packages=", ".join(p["Name"] for p in rows[:8]), last_active=_ts(max(p.get("LastModified") or 0 for p in rows)))
        return o.items

    async def _on_puppet(self, u, e, ctx):
        d = await self._json(ctx, f"https://forgeapi.puppet.com/v3/users/{quote(u.lower())}")
        if not d or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Puppet Forge", f"https://forge.puppet.com/modules/{d['username']}")
        o.account(created=_ts(d.get("created_at")), modules=d.get("module_count"))
        o.name(d.get("display_name"), conf=0.75)
        return o.items

    async def _on_bitbucket(self, u, e, ctx):
        d = await self._json(ctx, f"https://api.bitbucket.org/2.0/workspaces/{quote(u.lower())}")
        if not d or not _same(d.get("slug"), u):
            return []
        o = _Out(self.name, e, "Bitbucket", f"https://bitbucket.org/{d['slug']}/")
        o.account(created=_ts(d.get("created_on")))
        o.name(d.get("name"), conf=0.75)
        return o.items

    async def _on_ham_radio(self, u, e, ctx):
        if not re.fullmatch(r"[AKNWaknw][A-Za-z]?\d[A-Za-z]{1,3}", u):
            return []                                                    # not the shape of a US call sign
        d = await self._json(ctx, f"https://callook.info/{u.lower()}/json")
        if not d or d.get("status") != "VALID":
            return []
        call = (d.get("current") or {}).get("callsign") or u.upper()
        o = _Out(self.name, e, "US amateur radio licence", f"https://callook.info/{call}")
        info = d.get("otherInfo") or {}
        o.account(conf=0.7, licence_class=(d.get("current") or {}).get("operClass"), granted=info.get("grantDate"),
                  expires=info.get("expiryDate"))
        if d.get("type") == "PERSON":
            o.name(str(d.get("name") or "").title(), conf=0.7)
        else:
            o.field("holder", d.get("name"), conf=0.7)
        a = d.get("address") or {}
        o.location(", ".join(x.title() if x == a.get("line1") else x for x in (a.get("line1"), a.get("line2")) if x), conf=0.65)
        return o.items
