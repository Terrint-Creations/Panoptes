"""Links, and the IDs websites carry.

A link to a post says more than the site it is on. Many post IDs contain the moment of posting (X, Instagram, TikTok, Discord,
LinkedIn, Bluesky, Mastodon), so the time is known even when the post is gone, and the address names the account. The idea is that
of Unfurl (https://github.com/obsidianforensics/unfurl); this is written for Panoptes.

The ID a site uses for its ads or visitor statistics belongs to whoever runs it. The same ID on two sites ties them together, and
Google publishes the legal name behind many ad accounts."""
from __future__ import annotations

import base64
import binascii
import datetime as dt
import html as htmlmod
import json
import re
import uuid
from urllib.parse import parse_qsl, unquote, urljoin, urlparse

import httpx

from panoptes.detect import normalize_domain, social_handle
from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source, elsewhere, extract_emails, patient_get

SHORT64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
TID = "234567abcdefghijklmnopqrstuvwxyz"
X, DISCORD, INSTAGRAM = 1288834974657, 1420070400000, 1314220021721        # when these sites started counting, in ms
SHORTENERS = {"bit.ly", "t.co", "tinyurl.com", "goo.gl", "ow.ly", "is.gd", "buff.ly", "lnkd.in", "fb.me", "youtu.be", "amzn.to",
              "amzn.eu", "vm.tiktok.com", "vt.tiktok.com", "cutt.ly", "rb.gy", "t.ly", "shorturl.at", "rebrand.ly", "trib.al",
              "dlvr.it", "spoti.fi", "on.soundcloud.com", "maps.app.goo.gl", "redd.it", "v.gd", "tiny.cc", "s.id", "pin.it", "a.co",
              "ebay.us", "g.co"}
# what a link can tell about where it was copied and by whom
CARRIES = {"utm_source": "campaign source", "utm_medium": "campaign medium", "utm_campaign": "campaign",
           "utm_content": "campaign content", "igsh": "Instagram sharer's token", "igshid": "Instagram sharer's token",
           "si": "sharer's token", "share_id": "share ID", "u_code": "TikTok sharer's code", "sec_user_id": "TikTok sharer's ID",
           "share_author_id": "TikTok sharer's ID", "user_id": "user ID", "fbclid": "opened from Facebook",
           "gclid": "opened from a Google ad", "tag": "affiliate tag", "ref": "referrer", "aff": "affiliate",
           "affiliate": "affiliate", "email": "email address", "mc_eid": "Mailchimp subscriber ID"}
OEMBED = {"youtube.com": "https://www.youtube.com/oembed", "youtu.be": "https://www.youtube.com/oembed",
          "tiktok.com": "https://www.tiktok.com/oembed", "vimeo.com": "https://vimeo.com/api/oembed.json",
          "soundcloud.com": "https://soundcloud.com/oembed", "flickr.com": "https://www.flickr.com/services/oembed/",
          "open.spotify.com": "https://open.spotify.com/oembed",
          "dailymotion.com": "https://www.dailymotion.com/services/oembed", "mixcloud.com": "https://app.mixcloud.com/oembed/"}
# these show a visitor a login page instead of the post
WALLED = {"x.com", "twitter.com", "instagram.com", "tiktok.com", "facebook.com", "linkedin.com", "threads.com", "threads.net",
          "t.me", "reddit.com", "bsky.app", "discord.com", "discord.gg"}
NOT_HANDLES = {"i", "p", "reel", "explore", "c", "s", "share", "groups", "watch", "orgs", "features", "topics"}
# (sites, how the path names the account, its profile page)
AUTHORS = [
    (("x.com", "twitter.com"), r"^/(\w{1,15})/status", "https://x.com/{}"),
    (("tiktok.com",), r"^/@([\w.]{2,30})/", "https://www.tiktok.com/@{}"),
    (("instagram.com",), r"^/([\w.]{1,30})/(?:p|reel|tv)/", "https://www.instagram.com/{}/"),
    (("instagram.com",), r"^/stories/([\w.]{1,30})/", "https://www.instagram.com/{}/"),
    (("threads.net", "threads.com"), r"^/@([\w.]{1,30})/post", "https://www.threads.com/@{}"),
    (("bsky.app",), r"^/profile/([\w.\-]+)/post", "https://bsky.app/profile/{}"),
    (("facebook.com",), r"^/([\w.]{5,50})/(?:posts|videos|photos)/", "https://www.facebook.com/{}"),
    (("linkedin.com",), r"^/posts/([\w\-%]{3,100}?)_", "https://www.linkedin.com/in/{}"),
    (("github.com",), r"^/([\w\-]{1,39})/[\w.\-]+", "https://github.com/{}"),
    (("gitlab.com",), r"^/([\w\-]{1,39})/[\w.\-]+", "https://gitlab.com/{}"),
    (("medium.com",), r"^/@([\w.]{1,30})/", "https://medium.com/@{}"),
    (("reddit.com", "old.reddit.com"), r"^/u(?:ser)?/([\w\-]{3,20})/", "https://www.reddit.com/user/{}"),
    (("flickr.com",), r"^/photos/([\w@\-]+)/\d", "https://www.flickr.com/people/{}"),
    (("soundcloud.com",), r"^/([\w\-]{3,30})/[\w\-]+", "https://soundcloud.com/{}"),
    (("t.me", "telegram.me"), r"^/(?:s/)?([A-Za-z]\w{4,31})/\d", "https://t.me/{}"),
]
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[17][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", re.I)
EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(\.[\w\-]+)+")


def _host(url: str) -> str:
    return re.sub(r"^(www|m|mobile)\.", "", (urlparse(url).hostname or "").lower())


def _at(ms: float) -> dt.datetime | None:
    """A moment, if it is one a post can have."""
    try:
        t = dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    now = dt.datetime.now(dt.timezone.utc)
    return t if dt.datetime(2004, 1, 1, tzinfo=dt.timezone.utc) < t < now + dt.timedelta(days=2) else None


def shown(t: dt.datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S UTC")


def _digits(text: str, alphabet: str) -> int:
    n = 0
    for c in text:
        n = n * len(alphabet) + alphabet.index(c)
    return n


def moments(url: str) -> list[tuple[str, dt.datetime]]:
    """Times hidden in a link: (what happened then, when)."""
    p = urlparse(url)
    host, path, out = _host(url), unquote(p.path), []

    def add(what: str, ms: float):
        if (t := _at(ms)) and (what, t) not in out:
            out.append((what, t))

    if host in ("x.com", "twitter.com"):
        if m := re.search(r"/status(?:es)?/(\d{12,20})", path):
            add("Posted on X", (int(m[1]) >> 22) + X)
    elif host.endswith(("discord.com", "discordapp.com", "discordapp.net")):
        ids = re.findall(r"/(\d{17,20})", path)
        if "/channels/" in path:
            for label, i in zip(("Discord server created", "Discord channel created", "Discord message sent"), ids):
                add(label, (int(i) >> 22) + DISCORD)
        elif "/attachments/" in path and ids:
            add("Discord file sent", (int(ids[-1]) >> 22) + DISCORD)
    elif host.endswith("tiktok.com"):
        if m := re.search(r"/(?:video|photo|v)/(\d{17,20})", path):
            add("Posted on TikTok", (int(m[1]) >> 32) * 1000)
    elif host in ("instagram.com", "threads.net", "threads.com"):
        if m := re.search(r"/(?:p|reel|reels|tv|post)/([\w\-]{10,12})(?:/|$)", path):
            if m[1].isascii():
                add("Posted on " + ("Instagram" if host == "instagram.com" else "Threads"),
                    (_digits(m[1][:11], SHORT64) >> 23) + INSTAGRAM)
    elif host.endswith("linkedin.com"):
        if m := re.search(r"(?:activity|share|ugcPost)[-:](\d{19})", path):
            add("Posted on LinkedIn", int(m[1]) >> 22)
    elif host == "bsky.app":
        if m := re.search(rf"/post/([{TID}]{{13}})(?:/|$)", path):
            add("Posted on Bluesky", (_digits(m[1], TID) >> 10) / 1000)
    elif m := re.search(r"/@[\w.\-]+(?:@[\w.\-]+)?/(\d{17,19})(?:/|$)", path):
        add("Posted on Mastodon", int(m[1]) >> 16)
    for u in UUID.findall(url):
        i = uuid.UUID(u)
        add("ID in the link created", (i.time - 0x01b21dd213814000) / 10000 if i.version == 1 else i.int >> 80)
    ei = dict(parse_qsl(p.query)).get("ei", "")
    if "google." in host and len(ei) >= 6:                        # the moment the search page was opened
        try:
            raw = base64.urlsafe_b64decode(ei + "=" * (-len(ei) % 4))
            add("Google search opened", int.from_bytes(raw[:4], "little") * 1000)
        except (ValueError, binascii.Error):
            pass
    return out


def author_of(url: str) -> tuple[str, str] | None:
    """(handle, profile page) of whoever posted what a link leads to, as far as the link itself says."""
    host, path = _host(url), unquote(urlparse(url).path)
    for hosts, rx, page in AUTHORS:
        if host in hosts and (m := re.match(rx, path)) and m[1].lower() not in NOT_HANDLES:
            return m[1], page.format(m[1])
    if m := re.match(r"^/@([\w.\-]+)(?:@([\w.\-]+))?/\d{15,}", path):
        return m[1], f"https://{m[2] or host}/@{m[1]}"
    return None


def page_facts(page: str) -> dict:
    """Title, author and dates as a page states them, from its metadata."""
    meta: dict[str, str] = {}
    for tag in re.findall(r"<meta\b[^>]{5,2000}>", page[:600_000], re.I):
        k = re.search(r"(?:name|property|itemprop)\s*=\s*[\"']([^\"']+)", tag, re.I)
        v = re.search(r"content\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", tag, re.I)
        if k and v and (text := htmlmod.unescape(v[1] or v[2] or "").strip()):
            meta.setdefault(k[1].lower(), text)
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)

    def first(*keys):
        return next((meta[k] for k in keys if meta.get(k)), "")
    out = {"title": first("og:title") or (re.sub(r"\s+", " ", htmlmod.unescape(title[1])).strip() if title else ""),
           "description": first("og:description", "description"),
           "author": first("author", "article:author", "parsely-author", "dc.creator"),
           "published": first("article:published_time", "datepublished", "date"),
           "modified": first("article:modified_time", "datemodified")}
    for block in re.findall(r"<script[^>]+ld\+json[^>]*>(.*?)</script>", page, re.I | re.S)[:8]:
        try:
            todo = [json.loads(block.strip())]
        except ValueError:
            continue
        while todo:
            x = todo.pop()
            if isinstance(x, list):
                todo += x[:50]
            elif isinstance(x, dict):
                todo += [v for k, v in x.items() if k == "@graph"]
                who = x.get("author") or x.get("creator")
                who = who[0] if isinstance(who, list) and who else who
                name = who.get("name") if isinstance(who, dict) else who
                if isinstance(name, str) and name and (not out["author"] or out["author"].startswith("http")):
                    out["author"] = name
                out["published"] = out["published"] or str(x.get("datePublished") or "")
                out["modified"] = out["modified"] or str(x.get("dateModified") or "")
    return out


def tracker_findings(page: str, e: Entity, source: str, url: str) -> list[Finding]:
    from panoptes.sources.darkweb import find_trackers
    return [Finding(category="web", title=f"Tracking ID: {label}", value=i, url=url, source=source, target=e, confidence=0.95,
                    pivots=[Entity("tracker", i)],
                    data={"note": "the same ID on another site usually means the same owner"})
            for label, ids in find_trackers(page).items() for i in sorted(ids)]


class LinkSource(Source):
    name = "link-reader"
    kinds = ("link",)
    description = ("A link to a post, video, invite or page: who posted it and when (read from the ID itself, also for deleted "
                   "posts), where a short link leads, what the link carries along, the page's author, dates and contacts, and "
                   "the first archived copy")

    def _f(self, e, cat, title, value, url, conf=0.9, pivots=(), **data) -> Finding:
        return Finding(category=cat, title=title, value=str(value)[:800], url=url, source=self.name, target=e, confidence=conf,
                       pivots=list(pivots), data={k: v for k, v in data.items() if v not in (None, "", [])})

    def _by(self, e, handle: str, page: str, conf=0.9, **data) -> Finding:
        h = handle.split(".bsky")[0]
        return self._f(e, "account", "Posted by", page, page, conf,
                       [Entity("username", h)] if re.fullmatch(r"[\w.\-]{2,40}", h) else [], **data)

    async def _follow(self, url: str, ctx: Context) -> list[str]:
        """Every stop of a redirecting link."""
        stops = [url]
        for _ in range(8):
            try:
                r = await ctx.get(stops[-1], follow_redirects=False, timeout=15, headers={"Accept": "text/html,*/*"})
            except httpx.HTTPError:
                break
            to = r.headers.get("location")
            if r.status_code not in (301, 302, 303, 307, 308) or not to:
                break
            to = urljoin(stops[-1], to)
            if to in stops or not to.startswith("http") or "/login" in urlparse(to).path:
                break
            stops.append(to)
        return stops

    async def search(self, entity: Entity, ctx: Context):
        url = entity.value if "://" in entity.value else "https://" + entity.value
        if normalize_domain(url) in SHORTENERS:
            stops = await self._follow(url, ctx)
            if len(stops) > 1:
                url = stops[-1]
                yield self._f(entity, "web", "Leads to", url, url, 0.97, by_way_of=" → ".join(stops[1:-1]))
        host = normalize_domain(url)
        for what, when in moments(url):
            yield self._f(entity, "activity", what, shown(when), url, 0.97, date=when.date().isoformat(),
                          note="read from the ID in the link, so it holds even if the post is gone")
        told = author_of(url)
        if told:
            yield self._by(entity, *told)
        for k, v in parse_qsl(urlparse(url).query):
            if k.lower() in CARRIES and v:
                yield self._f(entity, "web", f"In the link: {CARRIES[k.lower()]}", v, url, 0.8,
                              [Entity("email", v.lower())] if EMAIL.fullmatch(v) else [], parameter=k)
        for read in (self._discord, self._telegram, self._tweet, self._reddit, self._oembed, self._page):
            try:
                found = await read(url, host, entity, ctx)
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                found = []
            for f in found:
                yield f
        if host in SHORTENERS:
            return
        from panoptes.sources.archives import Unanswered, first_snapshot
        try:
            first = await first_snapshot(ctx, url.split("#")[0])
        except (Unanswered, httpx.HTTPError, ValueError):
            first = None
        if first:
            ts = first[0]
            yield self._f(entity, "archive", "First archived", f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}",
                          f"https://web.archive.org/web/{ts}/{first[1]}", 0.95)

    async def _discord(self, url, host, e, ctx):
        m = re.search(r"(?:discord\.gg|discord(?:app)?\.com/invite)/([\w\-]{2,32})", url)
        if not m:
            return []
        r = await ctx.get(f"https://discord.com/api/v10/invites/{m[1]}", params={"with_counts": "true"}, headers=API_HEADERS)
        if r.status_code == 404:
            return [self._f(e, "web", "Discord invite", "expired or withdrawn", url)]
        d = r.json()
        g, by, out = d.get("guild") or {}, d.get("inviter") or {}, []
        if g.get("name"):
            out.append(self._f(e, "web", "Discord server", g["name"], url, 0.97, about=g.get("description"), server_id=g.get("id"),
                               members=d.get("approximate_member_count"), online=d.get("approximate_presence_count"),
                               channel=(d.get("channel") or {}).get("name")))
            if made := _at((int(g["id"]) >> 22) + DISCORD):
                out.append(self._f(e, "activity", "Discord server created", shown(made), url, 0.97))
        if by.get("username"):
            made = _at((int(by["id"]) >> 22) + DISCORD)
            out.append(self._f(e, "account", "Invited by (Discord)", f"{by['username']} ({by['id']})", url, 0.95,
                               [Entity("username", by["username"])] if re.fullmatch(r"[\w.]{3,32}", by["username"]) else [],
                               display_name=by.get("global_name"), created=made.date().isoformat() if made else None))
        return out

    async def _telegram(self, url, host, e, ctx):
        m = re.match(r"https?://(?:t|telegram)\.me/(?:s/)?([A-Za-z]\w{4,31})/(\d+)", url)
        if not m:
            return []
        page, out = (await ctx.get(f"https://t.me/{m[1]}/{m[2]}", params={"embed": "1"})).text, []
        if t := re.search(r'<time[^>]+datetime="([^"]+)"', page):
            out.append(self._f(e, "activity", "Posted on Telegram", t[1].replace("T", " "), url, 0.97))
        for rx, label in ((r"owner_name[^>]*>(.*?)</a>", "Telegram channel"), (r"from_author[^>]*>(.*?)</span>", "Signed by"),
                          (r"forwarded_from_name[^>]*>(.*?)</", "Forwarded from"),
                          (r"message_text[^>]*>(.*?)</div>", "Text of the post")):
            x = re.search(rx, page, re.S)
            if x and (v := htmlmod.unescape(re.sub(r"<[^>]+>", " ", x[1])).strip()):
                out.append(self._f(e, "web", label, v, url, 0.9))
        return out

    async def _tweet(self, url, host, e, ctx):
        m = re.search(r"(?:x|twitter)\.com/(\w+)/status/(\d+)", url)
        if not m:
            return []
        r = await ctx.get(f"https://api.vxtwitter.com/{m[1]}/status/{m[2]}", headers=API_HEADERS)
        d = r.json() if r.status_code == 200 else {}
        who = d.get("user_screen_name")
        if not who:
            return []
        out = [self._f(e, "web", "Text of the post", d.get("text") or "(no text)", url, 0.95, likes=d.get("likes"),
                       replies=d.get("replies"), language=d.get("lang"), replying_to=d.get("replyingTo")),
               self._f(e, "profile", "Author's display name", d.get("user_name"), url, 0.9)]
        if who.lower() != m[1].lower():                          # X opens a post under any name: this is the real one
            out.append(self._by(e, who, f"https://x.com/{who}", 0.95))
        return out + [self._f(e, "image", "Picture in the post", u, u, 0.9) for u in (d.get("mediaURLs") or [])[:6]]

    async def _reddit(self, url, host, e, ctx):
        m = re.search(r"reddit\.com/(?:r/\w+/)?comments/(\w+)(?:/[^/?]*/(\w+))?", url)
        if not m:
            return []
        from panoptes.sources.archives import Unanswered, ask
        kind, i = ("comments", m[2]) if m[2] else ("posts", m[1])
        try:
            r = await ask(ctx, f"https://arctic-shift.photon-reddit.com/api/{kind}/ids", params={"ids": i})
        except Unanswered:
            return []
        rows = r.json().get("data") or []
        if not rows:
            return []
        x = rows[0]
        when = dt.datetime.fromtimestamp(x["created_utc"], dt.timezone.utc)
        out = [self._f(e, "activity", "Posted on Reddit", shown(when), url, 0.97, community=x.get("subreddit"))]
        if x.get("author") and x["author"] != "[deleted]":
            out.append(self._by(e, x["author"], f"https://www.reddit.com/user/{x['author']}", 0.95))
        if text := x.get("title") or x.get("body"):
            out.append(self._f(e, "web", "Text of the post", f"{text}\n{x.get('selftext') or ''}".strip(), url, 0.95))
        return out

    async def _oembed(self, url, host, e, ctx):
        base = OEMBED.get(host.removeprefix("m."))
        if not base:
            return []
        r = await ctx.get(base, params={"url": url, "format": "json"}, headers=API_HEADERS)
        d, out = r.json() if r.status_code == 200 else {}, []
        if d.get("title"):
            out.append(self._f(e, "web", "Title", d["title"], url, 0.95, kind=d.get("type")))
        if d.get("author_name"):
            page = d.get("author_url") or url
            handle = social_handle(page) or (page.rstrip("/").rsplit("/", 1)[-1].lstrip("@") if d.get("author_url") else "")
            out.append(self._by(e, handle, page, 0.95, display_name=d["author_name"]))
        return out

    async def _page(self, url, host, e, ctx):
        if host in WALLED:
            return []
        r = await ctx.get(url, headers={"Accept": "text/html,*/*"}, timeout=20)
        if r.status_code >= 400:
            return [self._f(e, "web", "Page", f"answers {r.status_code}", url, 0.8)]
        if "html" not in r.headers.get("content-type", "html"):
            return [self._f(e, "web", "File", r.headers.get("content-type"), url, 0.9, size=r.headers.get("content-length"),
                            changed=r.headers.get("last-modified"))]
        page = r.text[:2_000_000]
        d, out = page_facts(page), []
        if d["title"]:
            out.append(self._f(e, "web", "Page title", d["title"], url, 0.97, says=d["description"][:300]))
        who = d["author"]
        if who and not who.startswith("http") and len(who) <= 80:
            person = 2 <= len(who.split()) <= 5 and not re.search(r"\d|@|ritstjórn|editor|staff|redaktion|team|admin", who, re.I)
            out.append(self._f(e, "person", "Author", who, url, 0.85, [Entity("name", who)] if person else []))
        for k, label in (("published", "Published"), ("modified", "Last changed")):
            if d[k]:
                out.append(self._f(e, "activity", label, d[k].replace("T", " ")[:25], url, 0.85))
        from panoptes.sources.sitedb import platform_hosts
        if host not in platform_hosts():                         # on a platform these would be the platform's own
            out += [self._f(e, "email", "Email on the page", x, url, 0.7, [Entity("email", x)])
                    for x in sorted(extract_emails(page))[:12]]
            out += tracker_findings(page, e, self.name, url)
            out.append(self._f(e, "web", "Website", host, f"https://{host}", 0.95, [Entity("domain", host)]))
        return out


COMPANYISH = re.compile(r"\b(inc|llc|ltd|limited|gmbh|corp|corporation|plc|s\.?a|s\.?r\.?l|ehf|hf|as|ab|oy|aps|b\.?v|pty|co|company|"
                        r"media|group|studio|solutions|services|digital|technologies|network|publishing|entertainment|e\.?u)\b\.?", re.I)
WORLDWIDE = {"IO", "ME", "TV", "CO", "AI", "EU", "FM", "GG", "TO", "CC"}         # two letters, but no country


class AdAccountSource(Source):
    name = "ad-accounts"
    kinds = ("tracker", "domain", "name", "company")
    description = ("Who is paid for a website's ads: Google's public list of 279,000 ad accounts by legal name and website, "
                   "searched by account number, website, person or company; and other sites using the same tracking ID")

    def _f(self, e, cat, title, value, url, conf, pivots=(), **data) -> Finding:
        return Finding(category=cat, title=title, value=value, url=url, source=self.name, target=e, confidence=conf,
                       pivots=list(pivots), data={k: v for k, v in data.items() if v})

    async def search(self, entity: Entity, ctx: Context):
        from panoptes.bulk import CACHE_DIR, SELLERS_URL, ad_sellers
        v = entity.value.strip()
        if ctx.clock and entity.kind == "name" and not (CACHE_DIR / "registers" / "ad-sellers.db").exists():
            return                                            # a search in a hurry doesn't start with a 107 MB download
        if entity.kind == "tracker":
            if m := re.search(r"pub-\d{10,20}", v):
                for s in await ad_sellers(ctx, id=m[0]):
                    yield self._owner(entity, s, 0.95)
                    if s["domain"]:
                        yield self._f(entity, "web", "Website of the ad account", s["domain"], "https://" + s["domain"], 0.95,
                                      [Entity("domain", s["domain"])])
            async for f in self._same_id(v, entity, ctx):
                yield f
            return
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        if entity.kind == "domain":
            from panoptes.sources.sitedb import platform_hosts
            if v.lower() not in platform_hosts():
                for s in (await ad_sellers(ctx, domain=v.lower().removeprefix("www.")))[:5]:
                    yield self._owner(entity, s, 0.9)
            return
        from panoptes.sources.works import same_one
        person = entity.kind == "name"
        if person and len(v.split()) < 2:
            return
        rows = await ad_sellers(ctx, **{entity.kind: v})
        if person:
            rows = [s for s in rows if same_one(s["name"], v) or s["name"].lower().split()[::-1] == v.lower().split()]
        for s in rows[:40]:
            conf = 0.7 if not person else 0.5 if len(s["name"].split()) > 2 else 0.4
            if not s["domain"]:
                yield self._f(entity, "record", "Google ad account", f"{s['name']} ({s['id']})", SELLERS_URL, conf * 0.8,
                              note="paid for ads on a website or app; the list doesn't say which")
                continue
            cc = s["domain"].rsplit(".", 1)[-1].upper()
            if person and len(cc) == 2 and cc not in WORLDWIDE and elsewhere(ctx, cc):
                conf *= 0.5
            yield self._f(entity, "web", "Website run under this name (Google ads)", s["domain"], "https://" + s["domain"], conf,
                          [Entity("domain", s["domain"])] if conf >= 0.5 else [], account=s["id"], registered_name=s["name"],
                          note="name match: the list doesn't say where the account holder lives" if person else "")

    def _owner(self, e: Entity, s: dict, conf: float) -> Finding:
        from panoptes.bulk import SELLERS_URL
        firm = bool(COMPANYISH.search(s["name"])) or not 2 <= len(s["name"].split()) <= 5
        who = Entity("company" if firm else "name", s["name"])
        return self._f(e, "company" if firm else "person", "Paid for the site's ads", s["name"], SELLERS_URL, conf,
                       [who] if len(s["name"]) > 3 else [], account=s["id"])

    async def _same_id(self, v: str, e: Entity, ctx: Context):
        """Other websites that carry the ID, from HackerTarget's index."""
        q = re.sub(r"^(UA-\d+)-\d+$", r"\1", v).removeprefix("ca-")
        try:
            r = await patient_get(ctx, "https://api.hackertarget.com/analyticslookup/", params={"q": q}, timeout=25)
        except httpx.HTTPError:
            return
        if "API count exceeded" in r.text:
            ctx.log("ad-accounts: HackerTarget's free lookups for today are used up", "warning")
            return
        hosts = [re.split(r"[,\t]", line)[0].strip().lower() for line in r.text.splitlines()]
        hosts = list(dict.fromkeys(h for h in hosts if re.fullmatch(r"[\w.\-]+\.[a-z]{2,}", h)))
        many = len(hosts) > 15                                 # an agency's or a network's ID: listed, but not each searched
        for h in hosts[:500]:
            yield self._f(e, "related-domain", "Same tracking ID", h, f"https://{h}", 0.6 if many else 0.85,
                          [] if many else [Entity("domain", h)], note=f"one of {len(hosts)} sites: more likely a web agency's ID than one "
                          "owner's" if many else "usually the same owner, or the same web agency")
