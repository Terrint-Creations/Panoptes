"""People search on the big networks with a (burner) login - finding someone by *name*, not just by handle.

facebook-search   Facebook's people search, opened in the local browser with the saved Facebook login. Each result's
                  name, city, employer and school as Facebook shows them.
linkedin-search   LinkedIn's people search, the same way (saved li_at login): name, headline and location.
instagram-search  Instagram's user search API with the saved sessionid: accounts whose name matches.

All results are name matches - namesakes are real - so they start at low trust. The place, face and picture
cross-checks then lift the ones that agree with what's already known about the subject.
"""
from __future__ import annotations

import json
import re
from urllib.parse import quote, urlparse

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source
from panoptes.sources.social_direct import _block, _blocked, fold, name_conf, same_person_name

# Every link on the rendered page with its own text and the text of the smallest block around it that says more
# (the search result card): name, city, job... Works whatever the site's class names are this month.
LINKS_JS = r"""JSON.stringify(Array.from(document.querySelectorAll('a[href]')).map(a => {
  const own = (a.innerText || '').trim();
  let e = a, card = '';
  for (let i = 0; i < 9 && e.parentElement; i++) {
    e = e.parentElement;
    const t = (e.innerText || '').trim();
    if (t.length > own.length + 15) { card = t.slice(0, 600); break; }
  }
  return {href: a.href, text: own.slice(0, 160), card: card};
}).filter(x => x.text))"""

FB_RESERVED = {"search", "groups", "pages", "events", "watch", "marketplace", "gaming", "friends", "messages",
               "notifications", "settings", "help", "policies", "login", "photo", "photos", "stories", "reel", "reels",
               "hashtag", "people", "privacy", "bookmarks", "saved", "memories", "fundraisers", "ads", "business",
               "careers", "permalink.php", "story.php", "home.php", "find-friends", "pymk", "me"}
PLACE = re.compile(r"\b(?:Lives in|Lived in|From|Based in)\s+([^\n·•|]{3,60})")
WORK = re.compile(r"\b(?:Works at|Worked at|Work at)\s+([^\n·•|]{2,60})")
SCHOOL = re.compile(r"\b(?:Studied at|Studies at|Went to|Goes to)\s+([^\n·•|]{2,60})")


def _links(value) -> list[dict]:
    try:
        return json.loads(value) if isinstance(value, str) else []
    except ValueError:
        return []


def _card_lines(card: str, name: str) -> list[str]:
    lines = [re.sub(r"\s+", " ", x).strip() for x in card.splitlines()]
    return [x for x in lines if x and fold(x) != fold(name) and len(x) > 1]


class _PeopleSearch(Source):
    """Shared: run the site's people search in the local browser and turn the result cards into findings."""
    kinds = ("name",)
    site = ""
    label = ""

    def _skip(self, entity: Entity, ctx: Context) -> bool:
        return bool(ctx.report and str(entity) in ctx.report.meta.get("speculative", [])) or _blocked(ctx, self.name)

    async def _cards(self, ctx: Context, url: str, wait_for: str, login_marker: str) -> list[dict] | None:
        from panoptes import browser
        b = await browser.get(ctx)
        if b is None:
            ctx.log(f"{self.name}: needs the local browser (Settings > Local search) to run the site's people search",
                    "warning")
            _block(ctx, self.name, "local browser unavailable")
            return None
        got = await b.run(url, LINKS_JS, settle=2.0, timeout=30, wait_for=wait_for, scroll=2)
        if got is None:
            return None
        final, value = got
        if login_marker in final:
            _block(ctx, self.name, f"the saved {self.label} login was refused (expired or logged out) - "
                                   "log in again and update it in Settings")
            return None
        return _links(value)


class FacebookSearchSource(_PeopleSearch):
    name = "facebook-search"
    site = "facebook.com"
    label = "Facebook"
    requires = ("facebook_c_user", "facebook_xs")
    description = ("Facebook people search by name (with a burner login, in the local browser): every matching "
                   "profile with the city, employer and school Facebook shows")

    async def search(self, entity: Entity, ctx: Context):
        if self._skip(entity, ctx):
            return
        cards = await self._cards(ctx, f"https://www.facebook.com/search/people/?q={quote(entity.value)}",
                                  "document.querySelectorAll('[role=main] a[href*=\"facebook.com/\"]').length > 6",
                                  "/login")
        seen: set[str] = set()
        for c in cards or []:
            handle, url = self._profile(c["href"])
            if not handle or handle in seen or not same_person_name(c["text"].split("\n")[0], entity.value):
                continue
            seen.add(handle)
            card = c["card"]
            base = dict(source=self.name, target=entity, url=url)
            data = {"matched_name": c["text"].split("\n")[0], "handle": handle, "card": card[:300]}
            work, school = WORK.search(card), SCHOOL.search(card)
            if work:
                data["works_at"] = work.group(1).strip()
            if school:
                data["studied_at"] = school.group(1).strip()
            # a crowd of namesakes stays below the pivot threshold unless a cross-check lifts one of them
            crowd = sum(1 for x in cards or [] if same_person_name(x["text"].split("\n")[0], entity.value))
            yield Finding(category="account", title="Facebook (people search: name match)", value=url,
                          confidence=name_conf(data["matched_name"], entity.value, crowd),
                          pivots=[Entity("username", handle)] if not handle.isdigit() else [], data=data, **base)
            place = PLACE.search(card)
            if place:
                yield Finding(category="location", title="Facebook location (name match)", value=place.group(1).strip(),
                              confidence=0.45, **base)
            if len(seen) >= 20:
                break

    @staticmethod
    def _profile(href: str) -> tuple[str | None, str]:
        u = urlparse(href)
        if not (u.hostname or "").endswith("facebook.com"):
            return None, href
        if u.path.rstrip("/") == "/profile.php":
            m = re.search(r"(?:^|&)id=(\d+)", u.query)
            return (m.group(1), f"https://www.facebook.com/profile.php?id={m.group(1)}") if m else (None, href)
        parts = [p for p in u.path.split("/") if p]
        if len(parts) != 1 or parts[0].lower() in FB_RESERVED or not re.fullmatch(r"[A-Za-z0-9.]{3,50}", parts[0]):
            return None, href
        return parts[0], f"https://www.facebook.com/{parts[0]}"


class LinkedInSearchSource(_PeopleSearch):
    name = "linkedin-search"
    site = "linkedin.com"
    label = "LinkedIn"
    requires = ("linkedin_li_at",)
    description = ("LinkedIn people search by name (with a burner login, in the local browser): matching profiles "
                   "with headline and location")

    async def search(self, entity: Entity, ctx: Context):
        if self._skip(entity, ctx):
            return
        cards = await self._cards(ctx, f"https://www.linkedin.com/search/results/people/?keywords={quote(entity.value)}",
                                  "document.querySelectorAll('a[href*=\"/in/\"]').length > 3", "authwall")
        seen: set[str] = set()
        for c in cards or []:
            m = re.search(r"linkedin\.com/in/([^/?#]+)", c["href"])
            if not m:
                continue
            slug = m.group(1)
            shown = re.sub(r"^View\s+|['’]s?\s+profile.*$", "", c["text"].split("\n")[0]).strip()
            if slug in seen or not same_person_name(shown, entity.value):
                continue
            seen.add(slug)
            url = f"https://www.linkedin.com/in/{slug}"
            lines = [x for x in _card_lines(c["card"], shown)
                     if not re.fullmatch(r"(•\s*)?(1st|2nd|3rd\+?|\d+(st|nd|rd|th))(\s*degree.*)?|Connect|Follow|Message|"
                                         r"View .*profile|Status is .*|.*mutual connections?", x, re.I)]
            headline = lines[0] if lines else ""
            location = lines[1] if len(lines) > 1 and len(lines[1]) < 60 else ""
            base = dict(source=self.name, target=entity, url=url)
            crowd = sum(1 for x in cards or [] if "/in/" in x["href"] and same_person_name(
                re.sub(r"^View\s+|['’]s?\s+profile.*$", "", x["text"].split("\n")[0]).strip(), entity.value))
            yield Finding(category="account", title="LinkedIn (people search: name match)", value=url,
                          confidence=name_conf(shown, entity.value, crowd),
                          pivots=[Entity("username", slug)], data={"matched_name": shown, "handle": slug,
                                                                   "headline": headline[:200]}, **base)
            if location:
                yield Finding(category="location", title="LinkedIn location (name match)", value=location,
                              confidence=0.45, **base)
            if len(seen) >= 20:
                break


class InstagramSearchSource(Source):
    name = "instagram-search"
    kinds = ("name",)
    requires = ("instagram_sessionid",)
    description = "Instagram user search by name (with a burner sessionid): accounts whose name matches"

    async def search(self, entity: Entity, ctx: Context):
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        try:
            r = await ctx.get("https://www.instagram.com/web/search/topsearch/",
                              params={"context": "blended", "query": entity.value, "include_reel": "false"},
                              headers={"X-IG-App-ID": "936619743392459", "X-Requested-With": "XMLHttpRequest",
                                       "Cookie": f"sessionid={ctx.config.get('instagram_sessionid')}",
                                       "Referer": "https://www.instagram.com/"}, timeout=20)
            users = r.json().get("users") or [] if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            users = []
        for item in users[:40]:
            u = item.get("user") or {}
            un, full = u.get("username"), u.get("full_name") or ""
            if not un or not same_person_name(full, entity.value):
                continue
            url = f"https://www.instagram.com/{un}/"
            yield Finding(category="account", title="Instagram (user search: name match)", value=url, url=url,
                          source=self.name, target=entity, pivots=[Entity("username", un)],
                          confidence=name_conf(full, entity.value, sum(
                              1 for i in users if same_person_name((i.get("user") or {}).get("full_name") or "",
                                                                   entity.value))),
                          data={"matched_name": full, "handle": un, "instagram_id": u.get("pk") or u.get("id"),
                                "verified": u.get("is_verified"), "private": u.get("is_private")})
