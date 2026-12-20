"""Direct, no-login lookups on the platforms people actually use, plus search-engine social discovery.

facebook          A username's public Facebook page answers a real browser with the person's name and user ID.
                  For a full name, the common vanity forms (first.last, firstlast, first.middle.last) are tried and
                  only kept when the page shows exactly that name.
linkedin          Public LinkedIn profiles carry structured data: name, city, job titles, employers, schools,
                  photo and the About text. Same username / name-slug approach as Facebook.
steam             Steam's community search matches persona names and real names and returns the real name and
                  location people put on their profile.
email-identity    Services that turn an email straight into a username and name (Duolingo).
social-discovery  Search-engine queries restricted to social networks, so a name, handle or email finds the
                  Facebook / LinkedIn / Instagram / TikTok / X ... profiles that mention it - no login needed.

Everything found from a *name* is a name match: namesakes are real, so those accounts start with low trust
and only feed the profile once something independent ties them to the subject.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html as htmlmod
import json
import re
import time
import unicodedata
from urllib.parse import quote, urlparse

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source

NAV = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9", "Sec-Fetch-Dest": "document", "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none", "Sec-Fetch-User": "?1", "Upgrade-Insecure-Requests": "1",
    "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24"', "sec-ch-ua-mobile": "?0", "sec-ch-ua-platform": '"Windows"',
}


def fold(s: str) -> str:
    s = (s or "").replace("ð", "d").replace("Ð", "d").replace("þ", "th").replace("Þ", "th").replace("æ", "ae")
    s = s.replace("ø", "o").replace("ß", "ss")
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s.lower())).strip()


def same_person_name(shown: str, name: str) -> bool:
    """'Jane Q. Doe' matches 'Jane Doe'; 'Doe Jane' matches too. Every token of the shorter must be in the longer
    and first + last must both be present."""
    a, b = (re.sub(r"asson\b", "ason", fold(x)).split() for x in (shown, name))
    if len(a) < 2 or len(b) < 2:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return all(t in long_ for t in short) and b[0] in a and b[-1] in a


def name_conf(shown: str, name: str, crowd: int = 1) -> float:
    """How likely an account showing `shown` is the person called `name`.

    The exact full name is strong evidence when the name is long (three or more parts are rare together) and when
    few accounts carry it; a partial match ('Jane Doe' for 'Jane Q. Doe') or a crowd of namesakes is weaker."""
    a, b = sorted(fold(shown).split()), sorted(fold(name).split())
    if a == b:
        conf = 0.88 if len(b) >= 3 else 0.6
    else:
        conf = 0.5
    if crowd > 3:
        conf = min(conf, 0.5)
    elif crowd > 1:
        conf -= 0.05
    return conf


def name_parts(name: str) -> tuple[str, list[str], str] | None:
    toks = [t for t in re.sub(r"[^a-z\s]", "", fold(name)).split() if t]
    if len(toks) < 2:
        return None
    return toks[0], toks[1:-1], toks[-1]


def slugs(name: str, sep: str) -> list[str]:
    """The vanity URLs people most often get on Facebook (sep='.') and LinkedIn (sep='-')."""
    parts = name_parts(name)
    if not parts:
        return []
    first, middle, last = parts
    out = [f"{first}{sep}{last}", f"{first}{last}"]
    if middle:
        out += [f"{first}{sep}{sep.join(middle)}{sep}{last}", f"{first}{sep}{middle[0]}{sep}{last}",
                f"{first}{''.join(middle)}{last}", f"{first}{sep}{middle[0][0]}{sep}{last}"]
    out.append(f"{first[0]}{last}")
    return list(dict.fromkeys(out))


def _meta(page: str, prop: str) -> str | None:
    m = re.search(rf'<meta[^>]+(?:property|name)=["\']{re.escape(prop)}["\'][^>]*content=["\']([^"\']*)', page, re.I)
    if not m:
        m = re.search(rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']{re.escape(prop)}["\']', page, re.I)
    return htmlmod.unescape(m.group(1)).strip() if m else None


def _blocked(ctx: Context, key: str) -> bool:
    return ctx.shared.get(f"blocked:{key}", False)


def _block(ctx: Context, key: str, why: str) -> None:
    if not ctx.shared.get(f"blocked:{key}"):
        ctx.shared[f"blocked:{key}"] = True
        ctx.log(f"{key}: {why} - skipping further {key} lookups this search", "warning")


# ----------------------------------------------------------------------------- Facebook

TOPCARD_JS = r"""(() => { const m = document.querySelector('main') || document.body; if (!m) return null;
  const h1 = m.querySelector('h1'); const sec = (h1 && h1.closest('section')) || m;
  const about = Array.from(m.querySelectorAll('section')).find(s => /^\s*(About|Intro)\b/.test(s.innerText || ''));
  return JSON.stringify({title: document.title, name: h1 ? h1.innerText.trim() : '',
                         top: (sec.innerText || '').slice(0, 2000), about: about ? about.innerText.slice(0, 1500) : '',
                         intro: (m.innerText || '').slice(0, 5000)}); })()"""


async def rendered(ctx: Context, url: str) -> dict | None:
    """A profile page opened in the local browser (with the site's saved login, if any): title, h1 name, the top
    card's text, the About section and the first screen of text. None when the browser isn't available."""
    from panoptes import browser
    b = await browser.get(ctx)
    if b is None:
        return None
    got = await b.run(url, TOPCARD_JS, settle=2.0, timeout=30, wait_for="document.querySelector('h1')")
    if not got or not isinstance(got[1], str):
        return None
    try:
        d = json.loads(got[1])
    except ValueError:
        return None
    d["final"] = got[0]
    return d


def _logged_in(site_url: str) -> bool:
    from panoptes.sessions import cookie_for
    return bool(cookie_for(site_url))


INTRO = [("lives in", re.compile(r"\b(?:Lives in|Based in)\s+([^\n·•|]{3,60})")),
         ("from", re.compile(r"\bFrom\s+([A-Z][^\n·•|]{2,60})")),
         ("works at", re.compile(r"\b(?:Works at|Worked at|Work at)\s+([^\n·•|]{2,60})")),
         ("studied at", re.compile(r"\b(?:Studied at|Studies at|Went to|Goes to)\s+([^\n·•|]{2,60})"))]


FB_GENERIC = {"facebook", "log in to facebook", "log into facebook", "content not found", "error", "facebook log in or sign up",
              "page not found", "this content isn't available right now"}


class FacebookSource(Source):
    name = "facebook"
    kinds = ("username", "name")
    description = ("Facebook without a login: a username's public page (real name, user ID, photo), and the usual "
                   "vanity URLs for a full name, kept only when the page shows exactly that name")

    async def search(self, entity: Entity, ctx: Context):
        if entity.kind == "username":
            if not re.fullmatch(r"[A-Za-z0-9.]{3,50}", entity.value):
                return          # Facebook usernames: letters, digits and dots
            f = await self._page(entity.value, ctx)
            if f:
                for x in self._findings(entity, f, name_match=False):
                    yield x
            return
        for slug in slugs(entity.value, ".")[:6]:
            if _blocked(ctx, "facebook") and not ctx.shared.get("facebook-browser"):
                return
            f = await self._page(slug, ctx)
            if f and same_person_name(f["name"], entity.value):
                for x in self._findings(entity, f, name_match=True):
                    yield x

    async def _page(self, user: str, ctx: Context) -> dict | None:
        url = f"https://www.facebook.com/{user}"
        if ctx.shared.get("facebook-browser") or (_logged_in(url) and await self._browser_ok(ctx)):
            return await self._browser_page(user, ctx)
        try:
            r = await ctx.get(url, headers=NAV, timeout=20)
        except httpx.HTTPError:
            return None
        page = r.text[:2_000_000]
        if r.status_code in (400, 429) and "Error" in page[:3000]:
            if await self._browser_ok(ctx):
                ctx.shared["facebook-browser"] = True      # a real browser is still answered
                ctx.log("facebook: plain requests refused - continuing in the local browser")
                return await self._browser_page(user, ctx)
            _block(ctx, "facebook", "Facebook refused anonymous requests")
            return None
        if r.status_code != 200:
            return None
        title = _meta(page, "og:title") or (re.search(r"<title>([^<]*)", page) or [None, ""])[1]
        title = htmlmod.unescape(title or "").strip()
        if not title or title.lower() in FB_GENERIC or "log in" in title.lower():
            return None
        uid = re.search(r'"userID":"(\d{3,})"', page) or re.search(r'"profile_owner":\{"id":"(\d+)"', page) \
            or re.search(r'fb://profile/(\d+)', page)
        canonical = re.search(r'<link rel="canonical" href="(https://www\.facebook\.com/[^"?]+)', page)
        return {"user": user, "name": title, "id": uid.group(1) if uid else None,
                "url": canonical.group(1) if canonical else f"https://www.facebook.com/{user}",
                "image": _meta(page, "og:image"), "desc": _meta(page, "og:description") or ""}

    async def _browser_ok(self, ctx: Context) -> bool:
        from panoptes import browser
        return browser.available(ctx.config) and await browser.get(ctx) is not None

    async def _browser_page(self, user: str, ctx: Context) -> dict | None:
        d = await rendered(ctx, f"https://www.facebook.com/{user}")
        if not d or "/login" in d["final"]:
            return None
        title = re.sub(r"\s*\|\s*Facebook\s*$", "", re.sub(r"^\(\d+\)\s*", "", d.get("title") or "")).strip()
        name = d.get("name") or title
        if not name or name.lower() in FB_GENERIC or "log in" in name.lower():
            return None
        intro = {}
        for label, rx in INTRO:
            m = rx.search(d.get("intro") or "")
            if m:
                intro[label] = m.group(1).strip()
        m = re.search(r"facebook\.com/(?:profile\.php\?id=(\d+)|([A-Za-z0-9.]{3,50}))", d["final"])
        return {"user": user, "name": name.split("\n")[0], "id": m.group(1) if m and m.group(1) else None,
                "url": d["final"].split("?")[0] if m and m.group(2) else d["final"], "image": None, "desc": "",
                "intro": intro}

    def _findings(self, entity: Entity, f: dict, name_match: bool):
        from panoptes.sources.profiles import _Out
        o = _Out(self.name, entity, "Facebook (name match)" if name_match else "Facebook", f["url"])
        o.account(conf=name_conf(f["name"], entity.value) if name_match else 0.93, facebook_id=f["id"],
                  matched_name=f["name"] if name_match else None,
                  handle=f["user"])
        if not name_match:
            o.name(f["name"], conf=0.85)
        if f["id"]:
            o.field("user ID", f["id"], conf=0.95)
        if f["image"] and "scontent" in f["image"]:
            o.avatar(f["image"])
        desc = re.sub(r"\s+", " ", f["desc"])
        if desc and fold(desc) != fold(f["name"]) and not re.search(r"is on facebook\. join facebook|log in", desc, re.I):
            o.field("about", desc[:400], conf=0.7)
        intro = f.get("intro") or {}
        weight = 0.45 if name_match else 0.75
        for label in ("lives in", "from"):
            if intro.get(label):
                o.location(intro[label], conf=weight)
        if intro.get("works at"):
            o.field("works at", intro["works at"], cat="company", conf=weight,
                    pivots=[] if name_match else [Entity("company", intro["works at"])])
        if intro.get("studied at"):
            o.field("education", intro["studied at"], conf=weight)
        items = o.items
        if name_match:
            # the handle as the page itself writes it ('annab.smith'), not the spelling that was tried
            own = re.search(r"facebook\.com/([A-Za-z0-9.]{3,50})/?$", f["url"])
            handle = own.group(1) if own and own.group(1) != "profile.php" else f["user"]
            for x in items:
                if x.category == "account":
                    x.data["handle"] = handle
                x.pivots = [Entity("username", handle)] if x.category == "account" else x.pivots
        return items


# ----------------------------------------------------------------------------- LinkedIn

class LinkedInSource(Source):
    name = "linkedin"
    kinds = ("username", "name")
    description = ("LinkedIn public profiles without a login: name, city, job titles, employers, schools, photo and "
                   "About text (username, and the usual name-based profile URLs)")

    async def search(self, entity: Entity, ctx: Context):
        if entity.kind == "username":
            if not re.fullmatch(r"[A-Za-z0-9\-]{3,100}", entity.value):
                return
            p = await self._profile(entity.value.lower(), ctx)
            if p:
                for x in self._findings(entity, p, name_match=False):
                    yield x
            return
        for slug in slugs(entity.value, "-")[:6]:
            if _blocked(ctx, "linkedin"):
                return
            p = await self._profile(slug, ctx)
            if p and same_person_name(p.get("name", ""), entity.value):
                for x in self._findings(entity, p, name_match=True):
                    yield x

    async def _profile(self, slug: str, ctx: Context) -> dict | None:
        try:
            r = await ctx.get(f"https://www.linkedin.com/in/{slug}", headers=NAV, timeout=20)
        except httpx.HTTPError:
            return None
        walled = r.status_code in (999, 429) or "authwall" in str(r.url)
        if walled and _logged_in("https://www.linkedin.com/"):
            return await self._browser_profile(slug, ctx)      # the saved login sees past the wall
        if r.status_code == 999 or r.status_code == 429:
            _block(ctx, "linkedin", "LinkedIn is rate-limiting anonymous profile views (a LinkedIn login in "
                                    "Settings lets Panoptes continue)")
            return None
        if r.status_code != 200 or "/in/" not in str(r.url) or "authwall" in str(r.url):
            return None
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', r.text, re.S):
            try:
                d = json.loads(block)
            except ValueError:
                continue
            for x in d.get("@graph", [d]) if isinstance(d, dict) else []:
                if isinstance(x, dict) and x.get("@type") == "Person" and x.get("name"):
                    x["_url"] = f"https://www.linkedin.com/in/{slug}"
                    x["_slug"] = slug
                    return x
        return None

    async def _browser_profile(self, slug: str, ctx: Context) -> dict | None:
        """A logged-in profile, read off the rendered page: name, headline, location and About."""
        url = f"https://www.linkedin.com/in/{slug}"
        d = await rendered(ctx, url)
        if not d or "authwall" in d["final"] or "/login" in d["final"] or not d.get("name"):
            return None
        lines = [re.sub(r"\s+", " ", x).strip() for x in (d.get("top") or "").splitlines()]
        lines = [x for x in lines if x and x != d["name"] and not re.fullmatch(
            r"\(?(he|she|they)/\w+\)?|·?\s*(1st|2nd|3rd\+?)|Contact info|Message|Connect|Follow|More|Open to|"
            r".*\d+\+? (connections|followers).*|Verified", x, re.I)]
        headline = next((x for x in lines if len(x) >= 8), "")
        top = d.get("top") or ""
        loc = re.search(r"\n([^\n]{3,80})\n\s*(?:·\s*)?Contact info", top)
        about = re.sub(r"^\s*About\s*", "", d.get("about") or "").strip()
        p = {"name": d["name"].split("\n")[0], "jobTitle": [headline] if headline else [],
             "address": {"addressLocality": loc.group(1).strip()} if loc else {}, "_url": url, "_slug": slug}
        if about:
            p["description"] = about[:1200]
        return p

    def _findings(self, entity: Entity, p: dict, name_match: bool):
        from panoptes.sources.profiles import _Out
        o = _Out(self.name, entity, "LinkedIn (name match)" if name_match else "LinkedIn", p["_url"])
        o.account(conf=name_conf(p["name"], entity.value) if name_match else 0.8,
                  matched_name=p["name"] if name_match else None, handle=p["_slug"])
        if not name_match:
            o.name(p["name"], conf=0.85)
        addr = p.get("address") or {}
        if isinstance(addr, dict) and addr.get("addressLocality"):
            o.location(addr["addressLocality"], conf=0.8)
        titles = p.get("jobTitle") or []
        for t in (titles if isinstance(titles, list) else [titles])[:4]:
            o.field("job title", t, cat="profile", conf=0.8)
        for w in (p.get("worksFor") or [])[:5]:
            if isinstance(w, dict) and w.get("name"):
                o.field("employer", w["name"], cat="company", conf=0.8, pivots=[Entity("company", w["name"])],
                        url=w.get("url"))
        for s in (p.get("alumniOf") or [])[:5]:
            if isinstance(s, dict) and s.get("name"):
                o.field("education", s["name"], conf=0.8, url=s.get("url"))
        if p.get("description"):
            o.bio(p["description"])
        img = p.get("image")
        if isinstance(img, dict):
            o.avatar(img.get("contentUrl"))
        items = o.items
        if name_match:
            for x in items:
                if x.category == "account":
                    x.pivots = [Entity("username", p["_slug"])]
                elif x.category == "company":
                    x.pivots = []          # don't chase a namesake's employer
        return items


# ----------------------------------------------------------------------------- Steam

class SteamSource(Source):
    name = "steam"
    slow = True
    kinds = ("username", "name")
    description = "Steam community search: profiles by persona name or real name, with real name, location and avatar"

    async def search(self, entity: Entity, ctx: Context):
        rows = await self._search(entity, ctx)
        target = fold(entity.value)
        from panoptes.sources.profiles import _Out
        if entity.kind == "username":
            exact = [r for r in rows if r["vanity"] and r["vanity"].lower() == entity.value.lower()]
            persona = [r for r in rows if r not in exact and fold(r["persona"]) == target]
            if len(persona) > 3:
                # A popular persona name: many different people. Report the count, list only the exact profile.
                yield Finding(category="profile", title="Steam persona name", source=self.name, target=entity,
                              value=f"{len(persona)}+ Steam users use the persona name '{entity.value}'",
                              url=f"https://steamcommunity.com/search/users/#text={quote(entity.value)}", confidence=0.5)
                rows = exact
        for row in rows:
            persona, real, vanity = fold(row["persona"]), row["real"], row["vanity"]
            if entity.kind == "username":
                exact_url = vanity and vanity.lower() == entity.value.lower()
                if not exact_url and persona != target:
                    continue
                # persona names aren't unique, but an exact one that few others use is very likely the same person
                conf = 0.93 if exact_url else 0.75 if len(rows) <= 2 else 0.6
                label = "Steam" if exact_url else "Steam (same persona name)"
            else:
                if not real or not same_person_name(real, entity.value):
                    continue
                conf, label = name_conf(real, entity.value, len(rows)), "Steam (name match)"
            o = _Out(self.name, entity, label, row["url"])
            o.account(conf=conf, persona=row["persona"], handle=vanity)
            if real and entity.kind == "username" and conf > 0.9:
                o.name(real, conf=0.8)
            if row["location"]:
                o.location(row["location"], conf=0.7 if conf > 0.9 else 0.5)
            o.avatar(row["avatar"])
            for x in o.items:
                if x.category == "account" and entity.kind == "name" and vanity:
                    x.pivots = [Entity("username", vanity)]
                yield x
            if conf > 0.9:
                async for x in self._xml(row["url"], entity, ctx):
                    yield x

    async def _search(self, entity: Entity, ctx: Context) -> list[dict]:
        import secrets
        text = entity.value
        # a session id of this search's own: one fixed id shared by every copy of Panoptes was counted as one visitor
        sid = ctx.shared.setdefault("steam-sid", secrets.token_hex(12))
        rows = []
        for page in (1, 2):
            d = None
            async with ctx.lock("steam-search"):           # one question at a time, a few seconds apart
                for wait in (12, 120):
                    if ctx.shared.get("steam-next", 0) - time.monotonic() > 15:
                        break                              # it asked for a longer pause: the engine comes back later
                    await asyncio.sleep(max(0.0, ctx.shared.get("steam-next", 0) - time.monotonic()))
                    try:
                        r = await ctx.get("https://steamcommunity.com/search/SearchCommunityAjax",
                                          params={"text": text, "filter": "users", "sessionid": sid, "steamid_user": "false",
                                                  "page": page}, headers={"Cookie": f"sessionid={sid}", **API_HEADERS}, timeout=20)
                        d = r.json()
                    except (httpx.HTTPError, ValueError):
                        d = None
                    ctx.touch()
                    ctx.shared["steam-next"] = time.monotonic() + (3 if isinstance(d, dict) else wait)
                    if isinstance(d, dict):
                        break                              # "null" (429) is Steam asking for a pause
            if not isinstance(d, dict):
                from panoptes.sources.archives import unfinished
                unfinished(ctx, self.name, entity)         # no answer isn't "nobody": the engine comes back to it
                if not ctx.shared.get("steam-told"):
                    ctx.shared["steam-told"] = True
                    ctx.log("steam: Steam is answering 'too many requests' - asking again at the end of the search", "warning")
                break
            h = d.get("html") or ""
            for row in re.findall(r'<div class="search_row".*?(?=<div class="search_row"|\Z)', h, re.S):
                url = re.search(r'href="(https://steamcommunity\.com/(?:id|profiles)/[^"/]+)', row)
                persona = re.search(r'class="searchPersonaName"[^>]*>([^<]*)</a>', row)
                if not url or not persona:
                    continue
                info = re.search(r'searchPersonaName"[^>]*>[^<]*</a>(.*?)</div>', row, re.S)
                lines = [htmlmod.unescape(re.sub(r"<[^>]+>", "", x)).replace("\xa0", " ").strip()
                         for x in (info.group(1).split("<br />") if info else [])]
                lines = [x for x in lines if x]
                avatar = re.search(r'<img src="([^"]+)"', row)
                vanity = re.search(r"/id/([^/\"]+)", url.group(1))
                rows.append({"url": url.group(1), "persona": htmlmod.unescape(persona.group(1)).strip(),
                             "real": lines[0] if lines else "", "location": lines[1] if len(lines) > 1 else "",
                             "avatar": avatar.group(1).replace("_medium", "_full") if avatar else None,
                             "vanity": vanity.group(1) if vanity else None})
            if int(d.get("search_result_count") or 0) <= page * 20:
                break
        return rows

    async def _xml(self, url: str, entity: Entity, ctx: Context):
        try:
            r = await ctx.get(url + "/?xml=1", headers=API_HEADERS, timeout=20)
        except httpx.HTTPError:
            return
        t = r.text
        g = lambda tag: (re.search(rf"<{tag}><!\[CDATA\[(.*?)\]\]></{tag}>", t, re.S) or
                         re.search(rf"<{tag}>([^<]*)</{tag}>", t) or [None, None])[1]
        since, summary, sid = g("memberSince"), g("summary"), g("steamID64")
        base = dict(source=self.name, target=entity, url=url)
        if sid:
            yield Finding(category="profile", title="Steam ID", value=sid, confidence=0.95, **base)
        if since:
            yield Finding(category="profile", title="Steam member since", value=since, confidence=0.9, **base)
        if summary:
            s = htmlmod.unescape(re.sub(r"<[^>]+>", " ", summary)).strip()
            if len(s) > 3 and "No information given" not in s:
                from panoptes.sources.platforms import _link_pivots
                yield Finding(category="profile", title="Steam bio", value=s[:600], confidence=0.8,
                              pivots=_link_pivots(s, entity.value), **base)


# ----------------------------------------------------------------------------- email -> identity

class EmailIdentitySource(Source):
    name = "email-identity"
    kinds = ("email",)
    description = "Services that resolve an email straight to a username and name (Duolingo)"

    async def search(self, entity: Entity, ctx: Context):
        try:
            r = await ctx.get("https://www.duolingo.com/2017-06-30/users", headers=API_HEADERS, timeout=20,
                              params={"email": entity.value,
                                      "fields": "users{id,username,name,picture,creationDate,learningLanguage,courses}"})
            users = r.json().get("users") or [] if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            users = []
        for u in users[:3]:
            un = u.get("username")
            if not un:
                continue
            url = f"https://www.duolingo.com/profile/{un}"
            yield Finding(category="account", title="Duolingo (registered with this email)", value=url, url=url,
                          source=self.name, target=entity, confidence=0.97, pivots=[Entity("username", un)],
                          data={"username": un, "display_name": u.get("name"), "duolingo_id": u.get("id")})
            if u.get("name") and u["name"].lower() != un.lower():
                yield Finding(category="profile", title="Duolingo name", value=u["name"], url=url, source=self.name,
                              target=entity, confidence=0.85, data={"display_name": u["name"]},
                              pivots=[Entity("name", u["name"])] if len(u["name"].split()) >= 2 else [])
            if u.get("creationDate"):
                d = dt.datetime.fromtimestamp(u["creationDate"], dt.timezone.utc).date().isoformat()
                yield Finding(category="profile", title="Duolingo joined", value=d, url=url, source=self.name,
                              target=entity, confidence=0.95)
            pic = u.get("picture")
            if pic and "default" not in pic:
                img = ("https:" + pic if pic.startswith("//") else pic) + "/xlarge"
                yield Finding(category="image", title="Duolingo avatar", value=img, url=img, source=self.name,
                              target=entity, confidence=0.9, data={"profile": url})


# ----------------------------------------------------------------------------- search-engine social discovery

SOCIAL_HOSTS = {
    "facebook.com": "Facebook", "linkedin.com": "LinkedIn", "instagram.com": "Instagram", "tiktok.com": "TikTok",
    "x.com": "X (Twitter)", "twitter.com": "X (Twitter)", "youtube.com": "YouTube", "reddit.com": "Reddit",
    "pinterest.com": "Pinterest", "github.com": "GitHub", "medium.com": "Medium", "soundcloud.com": "SoundCloud",
    "twitch.tv": "Twitch", "steamcommunity.com": "Steam", "threads.net": "Threads", "bsky.app": "Bluesky",
    "vk.com": "VK", "snapchat.com": "Snapchat", "tumblr.com": "Tumblr", "flickr.com": "Flickr",
    "spotify.com": "Spotify", "strava.com": "Strava", "about.me": "about.me", "linktr.ee": "Linktree",
    "behance.net": "Behance", "dribbble.com": "Dribbble", "quora.com": "Quora", "researchgate.net": "ResearchGate",
}
SOCIAL_GROUPS = [
    ("facebook.com", "instagram.com", "linkedin.com/in"),
    ("tiktok.com", "x.com", "twitter.com", "threads.net", "youtube.com"),
    ("reddit.com", "pinterest.com", "github.com", "steamcommunity.com", "twitch.tv", "soundcloud.com", "medium.com"),
]
# With plenty of search capacity (an API key or the local browser) every platform gets its own query: engines
# return far more per-site results that way than for one long OR-query.
SOCIAL_SITES = ["facebook.com", "instagram.com", "linkedin.com/in", "tiktok.com", "x.com", "youtube.com",
                "reddit.com", "pinterest.com", "threads.net", "github.com", "steamcommunity.com", "twitch.tv",
                "soundcloud.com", "medium.com", "bsky.app", "tumblr.com", "vk.com", "snapchat.com", "linktr.ee",
                "spotify.com", "strava.com", "quora.com"]
NOT_PROFILE = re.compile(r"/(posts?|status|photo|photos|watch|video|p|reel|reels|events?|groups?|hashtag|explore|"
                         r"search|share|story|pulse|jobs|company|school|feed|comments|r/[^/]+/comments|popular|tags?|"
                         r"topics?|discover|trending|locations|directory|public-profile|pub/dir|people|music|"
                         r"playlist|shorts|clip|clips|t)(/|$|\?)", re.I)


PROFILE_PREFIX = {"in", "user", "users", "u", "c", "channel", "id", "profiles", "profile", "people", "add"}


def profile_shaped(url: str) -> bool:
    """A profile URL is the site plus a handle (/name, /@name, /in/name, /user/name...). Posts, videos, pins and
    articles have deeper paths - they mention a person, they aren't the person's account."""
    where = urlparse(url)
    parts = [p for p in where.path.split("/") if p]
    if re.fullmatch(r"(?!www\.|m\.)[\w-]+\.(medium|tumblr|substack|wordpress|blogspot)\.com", (where.hostname or "").lower()):
        return not parts                  # 'anna.medium.com' is Anna's; what is under it are her articles, about anybody
    if (where.hostname or "").lower().endswith("medium.com") and parts and not parts[0].startswith("@"):
        return False
    if len(parts) == 1:
        return not NOT_PROFILE.search("/" + parts[0] + "/")
    return len(parts) == 2 and parts[0].lower() in PROFILE_PREFIX


def social_platform(url: str) -> str | None:
    host = (urlparse(url).hostname or "").lower().removeprefix("www.").removeprefix("m.")
    for h, label in SOCIAL_HOSTS.items():
        if host == h or host.endswith("." + h):
            return label
    return None


class SocialDiscoverySource(Source):
    name = "social-discovery"
    slow = True
    kinds = ("name", "username", "email")
    option = "websearch"
    description = ("Search engines restricted to social networks (Facebook, Instagram, LinkedIn, TikTok, X, YouTube, "
                   "Reddit, Steam…): finds the profiles that show a name, handle or email - no login needed")

    async def search(self, entity: Entity, ctx: Context):
        from panoptes.search import search as web
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        from panoptes.search import capacity
        from panoptes.names import respelled
        v = respelled(entity.value.strip()) if entity.kind == "name" else entity.value.strip()
        seen: set[str] = set()
        # The plain quoted query comes first: for an uncommon name, engines often return nothing for `site:`
        # queries but list the person's social profiles at the top of the plain results. Web search runs the
        # same query, so it's answered from the session cache.
        queries = [f'"{v}"']
        cap = capacity(ctx)
        if cap == "high":
            queries += [f'"{v}" site:{s}' for s in SOCIAL_SITES]
        elif cap == "local":
            # the networks most people are on get their own query; the rest share two grouped ones
            queries += [f'"{v}" site:{s}' for s in SOCIAL_SITES[:8]]
            rest = SOCIAL_SITES[8:]
            for group in (rest[:7], rest[7:]):
                queries.append('"%s" (%s)' % (v, " OR ".join(f"site:{s}" for s in group)))
        else:
            queries += ['"%s" (%s)' % (v, " OR ".join(f"site:{s}" for s in group)) for group in SOCIAL_GROUPS]
        from panoptes.search import search_every
        tasks = [asyncio.ensure_future((search_every if q == queries[0] and entity.kind == "name" else web)(ctx, q))
                 for q in queries]
        try:
            batches = asyncio.as_completed(tasks)
            for i, batch in enumerate(batches):
                results = await batch
                ctx.progress(self.name, entity, i + 1, len(queries))
                for f in self._results(entity, v, results, seen):
                    yield f
        finally:
            for t in tasks:
                t.cancel()

    def _results(self, entity: Entity, v: str, results: list[dict], seen: set[str]):
        from panoptes.detect import social_handle
        for res in results:
            url = res.get("url", "")
            platform = social_platform(url)
            if not platform or NOT_PROFILE.search(urlparse(url).path) or not profile_shaped(url):
                continue
            key = re.sub(r"^https?://(www\.|m\.)?", "", url.lower()).split("?")[0].rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            text = f"{res.get('title', '')} {res.get('snippet', '')}"
            handle = social_handle(url)
            if entity.kind == "name":
                if not same_person_name(re.split(r"\s[|\-–·•(@]\s?", res.get("title", ""))[0], v) and \
                        not same_person_name(" ".join(fold(text).split()[:12]), v):
                    continue
                shown = re.split(r"\s[|\-–·•(@]\s?", res.get("title", ""))[0]
                conf, title = name_conf(shown, v) - 0.05, f"{platform} (search: name match)"
            elif entity.kind == "username":
                if not handle or handle.lower() != v.lower():
                    continue
                conf, title = 0.85, f"{platform} (search)"
            else:
                if v.lower() not in text.lower():
                    continue
                conf, title = 0.75, f"{platform} (shows this email)"
            clean = url.split("?")[0]
            yield Finding(category="account", title=title, value=clean, url=clean, source=self.name,
                          target=entity, confidence=conf, sources={self.name, res.get("engine", "web")},
                          data={"page_title": res.get("title", "")[:200], "snippet": res.get("snippet", "")[:300],
                                "handle": handle},
                          pivots=[Entity("username", handle)] if handle and entity.kind != "username" else [])


# ----------------------------------------------------------------------------- gaming

class GamingSource(Source):
    name = "gaming"
    kinds = ("username",)
    description = ("Gaming identities: FACEIT (country, time zone, linked Steam account), speedrun.com (location, "
                   "linked Twitch/YouTube/X), Epic Games via Fortnite-API (with a free fortnite_api_key)")

    async def search(self, entity: Entity, ctx: Context):
        u = entity.value
        if not re.fullmatch(r"[\w.\-]{2,32}", u):
            return
        for res in await asyncio.gather(self._faceit(u, entity, ctx), self._speedrun(u, entity, ctx),
                                        self._epic(u, entity, ctx), return_exceptions=True):
            if isinstance(res, list):
                for f in res:
                    yield f

    async def _faceit(self, u, entity, ctx):
        from panoptes.sources.profiles import _Out
        r = await ctx.get(f"https://www.faceit.com/api/users/v1/nicknames/{quote(u)}", headers=API_HEADERS, timeout=20)
        if r.status_code != 200:
            return []
        p = r.json().get("payload") or {}
        if (p.get("nickname") or "").lower() != u.lower():
            return []
        o = _Out(self.name, entity, "FACEIT", f"https://www.faceit.com/en/players/{p['nickname']}")
        o.account(created=(p.get("created_at") or "")[:10], faceit_id=p.get("id"))
        if p.get("country"):
            o.field("country", p["country"].upper(), cat="location", conf=0.8,
                    pivots=[Entity("location", p["country"].upper())])
        if p.get("timezone") not in (None, ""):
            try:
                off = float(p["timezone"])
                o.field("time zone", f"UTC{off:+g}", cat="activity", conf=0.75, utc_offset_minutes=int(off * 60))
            except ValueError:
                pass
        steam = (p.get("platforms") or {}).get("steam") or {}
        if steam.get("id64"):
            url = f"https://steamcommunity.com/profiles/{steam['id64']}"
            o.field("linked Steam account", url, conf=0.95, url=url, steam_nickname=steam.get("nickname"))
        for game, g in (p.get("games") or {}).items():
            if isinstance(g, dict) and g.get("game_name"):
                o.field(f"{game} in-game name", g["game_name"], conf=0.85,
                        region=g.get("region"), elo=g.get("faceit_elo"))
        if p.get("created_at"):
            o.field("joined", p["created_at"][:10], conf=0.95)
        o.avatar(p.get("avatar"))
        return o.items

    async def _speedrun(self, u, entity, ctx):
        from panoptes.sources.profiles import _Out
        r = await ctx.get("https://www.speedrun.com/api/v1/users", params={"lookup": u}, headers=API_HEADERS, timeout=20)
        data = (r.json().get("data") or []) if r.status_code == 200 else []
        if not data:
            return []
        d = data[0]
        o = _Out(self.name, entity, "speedrun.com", d.get("weblink") or f"https://www.speedrun.com/users/{u}")
        o.account(created=(d.get("signup") or "")[:10])
        loc = (d.get("location") or {}).get("country") or {}
        names = loc.get("names") or {}
        if names.get("international"):
            o.location(names["international"], conf=0.75)
        for k in ("twitch", "youtube", "twitter"):
            link = (d.get(k) or {}).get("uri")
            if link:
                from panoptes.detect import social_handle
                h = social_handle(link)
                o.field(f"{k} link", link, conf=0.9, url=link, pivots=[Entity("username", h)] if h else [])
        if d.get("signup"):
            o.field("joined", d["signup"][:10], conf=0.95)
        return o.items

    async def _epic(self, u, entity, ctx):
        key = ctx.config.get("fortnite_api_key")
        if not key:
            return []
        from panoptes.sources.profiles import _Out
        out = []
        for acct_type in ("epic", "psn", "xbl"):
            r = await ctx.get("https://fortnite-api.com/v2/stats/br/v2", params={"name": u, "accountType": acct_type},
                              headers={"Authorization": key, **API_HEADERS}, timeout=20)
            if r.status_code != 200:
                continue
            a = (r.json().get("data") or {}).get("account") or {}
            if not a.get("name"):
                continue
            label = {"epic": "Epic Games", "psn": "PlayStation (via Fortnite)", "xbl": "Xbox (via Fortnite)"}[acct_type]
            o = _Out(self.name, entity, label, f"https://fortnitetracker.com/profile/all/{quote(a['name'])}")
            o.account(epic_account_id=a.get("id"), handle=a["name"])
            if a.get("id"):
                o.field("Epic account ID", a["id"], conf=0.95)
            out += o.items
        return out


# ----------------------------------------------------------------------------- reading found social pages

FB_STOP = re.compile(r"^(photos|see all( photos)?|posts|reels|friends|about|mentions|reviews|followers|following|"
                     r"information about page insights data|privacy|log in|forgot account\?)$", re.I)
def _phone_plausible(line: str) -> bool:
    from panoptes.phones import plausible
    return plausible(line, before="phone: ")      # a line of its own in a page's contact box


PHONE_ONLY = re.compile(r"^\+?[\d][\d \-()]{5,18}\d$")
EMAIL_ONLY = re.compile(r"^[\w.+\-]+@[\w\-]+(\.[\w\-]+)+$")
SITE_ONLY = re.compile(r"^(https?://)?([\w\-]+\.)+[a-z]{2,24}(/\S*)?$", re.I)


def facebook_intro(text: str) -> dict:
    """What a Facebook profile or Page shows a logged-out visitor: name, the Intro block (description, category,
    place, phone, email, website) and follower counts."""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    out: dict = {"name": None, "phones": [], "emails": [], "sites": [], "place": None, "category": None,
                 "about": None, "followers": None}
    for line in lines[:6]:
        if line.lower() not in ("log in", "forgot account?", "more") and not out["name"]:
            out["name"] = line
    m = re.search(r"([\d.,]+[KM]?)\s+followers", text)
    out["followers"] = m.group(1) if m else None
    start = next((i for i, x in enumerate(lines) if x.lower() == "intro"), None)
    block = lines[start + 1:start + 16] if start is not None else []
    for line in block:
        if FB_STOP.match(line):
            break
        if PHONE_ONLY.match(line) and 7 <= len(re.sub(r"\D", "", line)) <= 15 and _phone_plausible(line):
            out["phones"].append(line)
        elif EMAIL_ONLY.match(line):
            out["emails"].append(line.lower())
        elif SITE_ONLY.match(line) and "facebook" not in line.lower():
            out["sites"].append(line)
        elif line.startswith(("Page ·", "Page·")):
            out["category"] = line.split("·", 1)[1].strip()
        elif re.match(r"^(Lives in|From|Based in)\s+", line):
            out["place"] = out["place"] or re.sub(r"^(Lives in|From|Based in)\s+", "", line)
        elif re.match(r"^[A-ZÀ-Þ][\w'’\-. ]+,\s*[A-ZÀ-Þ][\w'’\-. ]+$", line) and len(line) <= 60 and not out["place"]:
            out["place"] = line
        elif not out["about"] and len(line.split()) >= 4:
            out["about"] = line
    return out


class SocialPageReaderSource(Source):
    """Opens the Facebook profiles and Pages a search turned up (in web results, social discovery, linked
    profiles) and reads what a logged-out visitor sees - for a business Page that's often the phone, email,
    website and city. Plain requests only get the page title; the local browser gets the page."""

    name = "social-pages"
    kinds = ("email", "name", "username", "domain", "company", "phone")
    stage = "late"
    description = ("Reads the Facebook profiles and Pages a search found (via the local browser): the Intro's "
                   "phone, email, website, city, category and followers, as a logged-out visitor sees them")
    max_pages = 4

    async def search(self, entity: Entity, ctx: Context):
        from panoptes import browser
        from panoptes.sources.base import findings_for
        if not browser.available(ctx.config):
            return
        urls: dict[str, None] = {}
        for f in findings_for(ctx, entity):
            for u in (f.url, f.value):
                if isinstance(u, str) and re.match(r"https?://(www\.|m\.|[a-z]{2}-[a-z]{2}\.)?facebook\.com/", u):
                    clean = self._clean(u)
                    if clean:
                        urls[clean] = None
        done = ctx.shared.setdefault("social-pages-read", set())
        todo = [u for u in urls if u not in done][: self.max_pages]
        if not todo:
            return
        b = await browser.get(ctx)
        if b is None:
            return
        for url in todo:
            done.add(url)
            got = await b.run(url, "document.body ? document.body.innerText.slice(0, 8000) : ''", settle=2.5,
                              timeout=30)
            if not got or not isinstance(got[1], str) or "/login" in got[0]:
                continue
            final, text = got
            info = facebook_intro(text)
            if not info["name"] or info["name"].lower().startswith(("facebook", "log in")):
                continue
            if not (info["phones"] or info["emails"] or info["sites"] or info["category"] or info["place"]):
                continue            # nothing public on it: reading it adds no evidence either way
            from panoptes.sources.whitepages import international
            cc = ctx.knowledge.country_code() if ctx.knowledge else None
            info["phones"] = [international(p, cc) for p in info["phones"]]
            base = dict(source=self.name, target=entity, url=final.split("?")[0])
            kind = "Facebook Page" if info["category"] else "Facebook"
            yield Finding(category="account", title=f"{kind} (page read)", value=final.split("?")[0], confidence=0.6,
                          data={k: v for k, v in {"display_name": info["name"], "category": info["category"],
                                                  "followers": info["followers"], "about": info["about"]}.items() if v},
                          **base)
            for p in info["phones"]:
                yield Finding(category="phone", title=f"Phone ({kind})", value=p, confidence=0.75,
                              pivots=[Entity("phone", p)], **base)
            for e in info["emails"]:
                yield Finding(category="email", title=f"Email ({kind})", value=e, confidence=0.8,
                              pivots=[Entity("email", e)], **base)
            for site in info["sites"]:
                host = re.sub(r"^https?://", "", site).split("/")[0].removeprefix("www.")
                from panoptes.detect import social_handle
                handle = social_handle(site)
                yield Finding(category="profile", title=f"Website ({kind})", value=site, confidence=0.8,
                              pivots=[Entity("username", handle) if handle else Entity("domain", host)], **base)
            if info["place"]:
                yield Finding(category="location", title=f"Place ({kind})", value=info["place"], confidence=0.7, **base)
            if info["category"]:
                yield Finding(category="profile", title=f"{kind} category", value=info["category"], confidence=0.8,
                              **base)

    @staticmethod
    def _clean(url: str) -> str | None:
        """A profile or Page address (not a post, photo, video or search)."""
        from panoptes.sources.social_login import FB_RESERVED
        u = urlparse(url)
        parts = [p for p in u.path.split("/") if p]
        if not parts or parts[0].lower() in FB_RESERVED or NOT_PROFILE.search(u.path):
            return None
        if parts[0] == "profile.php":
            m = re.search(r"id=(\d+)", u.query)
            return f"https://www.facebook.com/profile.php?id={m.group(1)}" if m else None
        if parts[0] in ("p", "people") and len(parts) >= 2:
            return "https://www.facebook.com/" + "/".join(parts[:3]) + "/"
        if len(parts) <= 2 and parts[0] not in ("public", "pages", "groups", "events"):
            return f"https://www.facebook.com/{parts[0]}/"
        return None
