"""National phone directories ("white pages"): where people's listed numbers and addresses are public.

In the Nordic countries almost everyone is in the public directory - name, title, street address, phone numbers,
sometimes email. Given a name (and the subject's country, from what's already known or the name's origin), this
opens the country's directories in the local browser, picks the listings with that name, opens each entry and
reads its numbers, address, title and email. Given a phone number, it looks up who the number is listed to.

A common name has many listings, so confidence follows the crowd: one listing with that exact name is very
likely the person; one of six is a lead. A listing that shows the subject's own email or phone is tied by the
cross-check like any other page.
"""
from __future__ import annotations

import json
import re
from urllib.parse import quote, urlparse

from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source

DIRECTORIES = {
    "IS": [("ja.is", "https://ja.is/?q={q}")],
    "NO": [("1881.no", "https://www.1881.no/?query={q}")],
    "SE": [("hitta.se", "https://www.hitta.se/s%C3%B6k?vad={q}"), ("eniro.se", "https://www.eniro.se/{q}/personer")],
    "DK": [("krak.dk", "https://www.krak.dk/{q}/personer")],
    "FI": [("fonecta.fi", "https://www.fonecta.fi/haku/{q}")],
    # (site, name search, reverse number search) - the number as dialled at home ('030 1234567' -> '0301234567')
    "DE": [("dasoertliche.de", "https://www.dasoertliche.de/?kw={q}&form_name=search_nat",
            "https://www.dasoertliche.de/rueckwaertssuche/?ph={q}")],
    "CA": [("canada411.ca", "https://www.canada411.ca/search/?stype=si&what={q}",
            "https://www.canada411.ca/search/?stype=re&what={q}")],
}
NATIONAL_TRUNK = {"DE": "0", "SE": "0", "FI": "0"}     # countries whose directories want the number with its trunk prefix
COUNTRY_WAIT = 120.0          # seconds to wait for the subject's country before giving up on directories
PHONE_LINE = re.compile(r"^\s*(\+?\d[\d \-]{5,16}\d)\s*$")
EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")
POSTCODE_LINE = re.compile(r"\b\d{3,5}\s+[A-ZÀ-Þ][\w\-]+")
TEXT_JS = "document.body ? document.body.innerText.slice(0, 6000) : ''"


def country_for(ctx: Context, entity: Entity) -> str | None:
    if entity.kind == "phone":
        try:
            import phonenumbers
            region = ctx.config.get("default_region") or None
            num = phonenumbers.parse(entity.value, region)
            return phonenumbers.region_code_for_number(num)
        except Exception:
            return None
    cc = ctx.knowledge.country_code() if ctx.knowledge else None
    if cc:
        return cc
    from panoptes.sources.synthesis import _name_origin
    origin = _name_origin(entity.value)
    return origin[0] if origin else None


def parse_entry(text: str, name: str, chrome: set[str] = frozenset(), shown: str = "") -> dict:
    """Numbers, emails, address and title from a listing's visible text. `chrome`: lines the directory prints on every
    page (its own address, its phone, its menus), never the person's. `shown`: the result's own text in the list of
    results, which carries the address next to the name."""
    lines = [x.strip() for x in text.splitlines() if x.strip() and x.strip() not in chrome]
    near = [x.strip() for x in shown.splitlines()[1:] if x.strip() and x.strip() not in chrome]
    lines = [x for x in near if POSTCODE_LINE.search(x)][:1] + lines
    out: dict = {"phones": [], "emails": [], "address": None, "title": None}
    first = name.split()[0].lower()
    for i, line in enumerate(lines):
        m = PHONE_LINE.match(line)
        if m and 7 <= len(re.sub(r"\D", "", m.group(1))) <= 12:
            out["phones"].append(re.sub(r"\s+", " ", m.group(1)))
        out["emails"] += [e for e in EMAIL.findall(line) if not e.lower().endswith((".png", ".jpg"))]
        if out["address"] is None and POSTCODE_LINE.search(line) and re.search(r"\d", line.split(",")[0]) \
                and len(line) <= 80:
            out["address"] = line
        if out["title"] is None and line.lower().startswith(first) and len(line) <= 120:
            rest = line[len(" ".join(name.split())):].strip(" ,-–") if line.lower().startswith(name.lower()) else ""
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            cand = rest or (nxt if nxt and not PHONE_LINE.match(nxt) and len(nxt) <= 60 and not re.search(r"\d", nxt)
                            else "")
            if cand:
                out["title"] = cand
    out["phones"] = list(dict.fromkeys(out["phones"]))[:4]
    out["emails"] = list(dict.fromkeys(e.lower() for e in out["emails"]))[:3]
    return out


BUSINESS_WORD = re.compile(r"(gmbh|\bag\b|\bkg\b|vertretung|versicherung|praxis|kanzlei|agentur|büro|buero|service|"
                           r"consult|\bltd\b|\binc\b|\bllc\b|direktion|\bshop\b|immobilien|bau\b|handel)", re.I)


def business_listing(shown: str, searched: str) -> bool:
    """'Allianz Hauptvertretung Thomas Schmidt' for 'Thomas Schmidt': a company's entry, not the person's. A person's
    entry carries the name and at most two more names or a title ('Dr.', middle names, a second surname)."""
    from panoptes.sources.social_direct import fold
    wanted = fold(searched).split()
    extra = [w for w in shown.split() if fold(w) and fold(w) not in wanted]
    named = all(w[:1].isupper() or w.lower().rstrip(".") in ("dr", "prof", "von", "van", "de", "u") for w in extra)
    return len(extra) > 2 or not named or bool(BUSINESS_WORD.search(shown))


def local_number(number: str, cc: str | None) -> str:
    """The number the way the country's directory wants it typed."""
    try:
        import phonenumbers
        n = phonenumbers.parse(number, (cc or "").upper() or None)
        return NATIONAL_TRUNK.get((cc or "").upper(), "") + str(n.national_number)
    except Exception:
        return re.sub(r"[^\d]", "", number)[-8:]


def international(number: str, cc: str | None) -> str:
    """'861 6000' listed in Iceland -> '+354 861 6000', so the number can be followed further."""
    try:
        import phonenumbers
        n = phonenumbers.parse(number, (cc or "").upper() or None)
        if phonenumbers.is_possible_number(n):
            return phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.INTERNATIONAL)
    except Exception:
        pass
    return number


class WhitePagesSource(Source):
    name = "white-pages"
    kinds = ("name", "phone")
    description = ("National phone directories (Iceland ja.is, Norway 1881, Sweden hitta.se/Eniro, Denmark Krak, "
                   "Finland Fonecta, Germany Das Örtliche, Canada 411): a person's listed numbers, address, title and email, "
                   "and the others listed at the same address - or who a number belongs to")

    async def search(self, entity: Entity, ctx: Context):
        import asyncio
        import time
        from panoptes import browser
        cc = country_for(ctx, entity)
        # the country often becomes known a little later (the subject's own site, a phone, a profile): wait for it
        # rather than give up on the directory that would have the answer
        end = time.monotonic() + COUNTRY_WAIT
        while not cc and entity.kind == "name" and time.monotonic() < end:
            await asyncio.sleep(5)
            ctx.touch()
            cc = country_for(ctx, entity)
        dirs = DIRECTORIES.get((cc or "").upper())
        if not dirs or not browser.available(ctx.config):
            return
        if entity.kind == "name" and ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        b = await browser.get(ctx)
        if b is None:
            return
        from panoptes.sources.social_direct import same_person_name
        from panoptes.sources.social_login import LINKS_JS
        q = entity.value if entity.kind == "name" else local_number(entity.value, cc)
        for site, template, *reverse in dirs:
            chrome = await self._chrome(ctx, b, template)
            if entity.kind == "phone" and reverse:
                template = reverse[0]
            got = await b.run(template.format(q=quote(q)), LINKS_JS, settle=2.5, timeout=30)
            if not got:
                continue
            try:
                links = json.loads(got[1]) if isinstance(got[1], str) else []
            except ValueError:
                links = []
            host = urlparse(got[0]).hostname or site
            entries: dict[str, str] = {}
            texts: dict[str, str] = {}
            for link in links:
                shown = link["text"].split("\n")[0].strip()
                href = link["href"].split("#")[0].rstrip("/")
                if (urlparse(link["href"]).hostname or "") != host or href == got[0].split("#")[0].rstrip("/"):
                    continue                # another site, or a link back to the results page itself
                if entity.kind == "name" and business_listing(shown, entity.value):
                    continue                # a business listing that mentions the name, not a person's entry
                if entity.kind == "name" and (not same_person_name(shown, entity.value)
                                              or self._other_fuller_name(ctx, shown, entity.value)):
                    continue
                if entity.kind == "phone" and not (len(shown.split()) >= 2 and shown[:1].isupper()):
                    continue
                entries.setdefault(link["href"].split("#")[0], shown)
                texts.setdefault(link["href"].split("#")[0], link["text"])
            crowd = len(entries)
            for url, shown in list(entries.items())[:3]:
                page = await b.run(url, TEXT_JS, settle=2.0, timeout=25)
                if not page or not isinstance(page[1], str):
                    continue
                found = self._findings(entity, site, url, shown, page[1], crowd, cc, chrome, texts.get(url, ""))
                for f in found:
                    yield f
                address = next((f.value for f in found if f.category == "location"), None)
                if entity.kind == "name" and address and crowd <= 2:
                    for f in await self._household(ctx, b, entity, site, template, address, shown, url, chrome):
                        yield f

    @staticmethod
    def _other_fuller_name(ctx: Context, shown: str, searched: str) -> bool:
        """'Jane Doe Smith' when the subject is known as 'Jane Doe Brown': both extend the searched 'Jane Doe', but
        differently - a namesake."""
        from panoptes.knowledge import _extends, norm_text
        s, n = norm_text(shown).split(), norm_text(searched).split()
        if not _extends(s, n) or not ctx.knowledge:
            return False
        for known in ctx.knowledge.trusted_values("name"):
            k = norm_text(known).split()
            if _extends(k, n) and set(k) != set(s) and not _extends(s, k):
                return True
        return False

    async def _household(self, ctx: Context, b, entity: Entity, site: str, template: str, address: str, shown: str,
                         own: str, chrome: set[str]) -> list[Finding]:
        """Everyone the directory lists at the person's address: family and housemates. What the names alone suggest
        (a parent, child or sibling by the patronymic, a shared surname) is said, never more."""
        from panoptes.names import kinship
        from panoptes.sources.social_login import LINKS_JS
        done = ctx.shared.setdefault("household-asked", set())
        if (site, address.lower()) in done:
            return []
        done.add((site, address.lower()))
        street = address.split(",")[0].strip()
        got = await b.run(template.format(q=quote(street)), LINKS_JS, settle=2.5, timeout=30)
        try:
            links = json.loads(got[1]) if got and isinstance(got[1], str) else []
        except ValueError:
            links = []
        people: dict[str, str] = {}
        for link in links:
            lines = [x.strip() for x in link["text"].split("\n") if x.strip()]
            href = link["href"].split("#")[0]
            if not lines or href == own.split("#")[0] or not any(street.lower() == x.split(",")[0].strip().lower()
                                                                  for x in lines[1:]):
                continue
            name = lines[0]
            if len(name.split()) >= 2 and name.lower() != shown.lower() and not business_listing(name, name):
                people.setdefault(name, href)
        crowd = len(people)
        out = []
        for name, href in list(people.items())[:30]:
            kin = kinship(shown, name)
            # a house with two or three listed is a household; a block of flats is mostly neighbours
            conf = (0.55 if kin else 0.45) if crowd <= 4 else (0.45 if kin else 0.25)
            out.append(Finding(category="relationship", title=f"Listed at the same address ({site})" + (f", {kin}" if kin else ""), value=name,
                               url=href, source=self.name, target=entity, confidence=conf,
                               data={"address": address, "people_at_this_address": crowd,
                                     **({"kinship": kin} if kin else {})}))
        return out

    @staticmethod
    async def _chrome(ctx: Context, b, template: str) -> set[str]:
        """The lines a directory shows on its front page - its own address, phone and menus - learned once a run."""
        home = "https://" + urlparse(template).hostname + "/"
        cache = ctx.shared.setdefault("directory-chrome", {})
        if home not in cache:
            got = await b.run(home, TEXT_JS, settle=2.0, timeout=25)
            cache[home] = {x.strip() for x in (got[1] if got and isinstance(got[1], str) else "").splitlines() if x.strip()}
        return cache[home]

    def _findings(self, entity: Entity, site: str, url: str, shown: str, text: str, crowd: int,
                  cc: str | None = None, chrome: set[str] = frozenset(), listed_text: str = "") -> list[Finding]:
        info = parse_entry(text, shown, chrome, listed_text)
        info["phones"] = [international(p, cc) for p in info["phones"]]
        if entity.kind == "phone" and not any(re.sub(r"\D", "", p)[-7:] in re.sub(r"\D", "", entity.value)
                                              for p in info["phones"]):
            return []                      # the entry must actually list the number we looked up
        conf = 0.8 if crowd == 1 else 0.6 if crowd <= 3 else 0.45
        base = dict(source=self.name, target=entity, url=url)
        listed = {"listed_name": shown}
        summary = " · ".join(x for x in (shown, info["title"], info["address"]) if x)
        out = [Finding(category="record", title=f"Directory listing ({site})", value=summary, confidence=conf,
                       data={"listings_with_this_name": crowd, "phones": info["phones"], "emails": info["emails"],
                             **listed},
                       pivots=[Entity("name", shown)] if entity.kind == "phone" and len(shown.split()) >= 2 else [],
                       **base)]
        for p in info["phones"]:
            out.append(Finding(category="phone", title=f"Phone ({site} listing)", value=p, confidence=conf,
                               pivots=[Entity("phone", p)] if entity.kind == "name" else [], data=dict(listed), **base))
        for e in info["emails"]:
            out.append(Finding(category="email", title=f"Email ({site} listing)", value=e, confidence=conf,
                               pivots=[Entity("email", e)], data=dict(listed), **base))
        if info["address"]:
            out.append(Finding(category="location", title=f"Address ({site} listing)", value=info["address"],
                               confidence=conf, data=dict(listed), **base))
        if info["title"]:
            out.append(Finding(category="profile", title=f"Title / occupation ({site} listing)", value=info["title"],
                               confidence=conf, data=dict(listed), **base))
        return out
