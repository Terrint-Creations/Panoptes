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
from panoptes.sources.directories import COUNTRY_NAMES, MERINFO, READERS, Listing, fits, look_up, merinfo_home, merinfo_vehicles

DIRECTORIES = {
    "IS": [("ja.is", "https://ja.is/?q={q}")],
    # (site, name search, reverse number search) - the number as dialled at home ('030 1234567' -> '0301234567')
    "DE": [("dasoertliche.de", "https://www.dasoertliche.de/?kw={q}&form_name=search_nat",
            "https://www.dasoertliche.de/rueckwaertssuche/?ph={q}")],
    "CA": [("canada411.ca", "https://www.canada411.ca/search/?stype=si&what={q}",
            "https://www.canada411.ca/search/?stype=re&what={q}")],
}
NATIONAL_TRUNK = {"DE": "0", "SE": "0", "FI": "0", "CH": "0"}     # countries whose directories want the number with its trunk prefix
COUNTRY_WAIT = 90.0           # seconds to wait for the subject's country before giving up on directories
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
    description = ("National directories (Iceland ja.is, Sweden Merinfo and Eniro, Norway 1881, Denmark Krak, Finland Fonecta, "
                   "Switzerland search.ch, Germany Das Örtliche, Canada 411): a person's listed numbers, address, title and email, in "
                   "Sweden also birth date, household and the vehicles they own - or who a number belongs to")

    async def search(self, entity: Entity, ctx: Context):
        import asyncio
        import time
        cc = country_for(ctx, entity)
        # the country often becomes known a little later (the subject's own site, a phone, a profile): wait for it
        # rather than give up on the directory that would have the answer
        end = time.monotonic() + COUNTRY_WAIT
        while not cc and entity.kind == "name" and time.monotonic() < end:
            await asyncio.sleep(5)
            ctx.touch()
            cc = country_for(ctx, entity)
        if entity.kind == "name" and ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        known = [cc.upper()] if cc else []
        if entity.kind == "name" and ctx.knowledge:
            from panoptes.sources.synthesis import _name_origin
            sure = ctx.knowledge.countries(hints=False)
            origin = _name_origin(entity.value)
            # a name that only hints at a country ('Hansen') is asked about everywhere
            known = sure or ([] if origin and origin[1] < 0.4 else known)
        # nothing says where the person lives: every directory that can be asked directly, as weaker leads
        for code in known or (list(READERS) if entity.kind == "name" else []):
            async for f in self._records(ctx, entity, code, bool(known)) if code in READERS else self._pages(ctx, entity, code):
                yield f

    async def _pages(self, ctx: Context, entity: Entity, cc: str):
        """The directories that have to be read page by page."""
        from panoptes import browser
        dirs = DIRECTORIES.get(cc)
        if not dirs or not browser.available(ctx.config):
            return
        b = await browser.get(ctx)
        if b is None:
            return
        if entity.kind == "name":
            from panoptes.names import listed_forms
            forms = listed_forms(entity.value)
        else:
            forms = [(local_number(entity.value, cc), "")]
        for site, template, *reverse in dirs:
            chrome = await self._chrome(ctx, b, template)
            if entity.kind == "phone" and reverse:
                template = reverse[0]
            listed = False
            for form, missing in forms:
                if missing and listed:
                    break                   # found under the whole name: a shorter form would only add namesakes
                async for f in self._look(ctx, b, entity, site, template, form, missing, cc, chrome):
                    listed = True
                    yield f
            if entity.kind == "name":
                for f in await self._same_family(ctx, b, entity, site, template, chrome, cc):
                    yield f

    async def _records(self, ctx: Context, entity: Entity, cc: str, known: bool):
        """Directories that print whole records (`directories.py`): everyone with the name, or whoever has the number."""
        from panoptes import browser
        from panoptes.names import plain
        b = await browser.get(ctx) if browser.available(ctx.config) else None
        phone = entity.kind == "phone"
        query = local_number(entity.value, cc) if phone else entity.value
        most = 0                         # one directory may list one of them, another all three: the fuller one is right
        async for site, found in look_up(ctx, b, cc, query, "p" if phone else "n"):
            if phone:
                last = re.sub(r"\D", "", entity.value)[-8:]
                mine = [x for x in found if any(re.sub(r"\D", "", p)[-8:] == last for p in x.phones)]
            else:
                mine = [x for x in found if fits(entity.value, x.name) and not self._other_fuller_name(ctx, x.name, entity.value)]
                # somebody who goes by another of their names, or whose first name is another, is the less likely one
                first = plain(entity.value).split()[0]
                by_it = [x for x in mine if plain(x.called or x.name).split()[0] == first]
                mine = by_it + [x for x in mine if x not in by_it]
                mine, tied = self._tied(ctx, entity, mine)
            for i, x in enumerate(mine):
                if phone:
                    conf, crowd = 0.85 if len(mine) == 1 else 0.6, len(mine)
                elif x in tied:
                    conf, crowd = 0.85 if len(tied) == 1 else 0.6, len(tied)
                else:
                    crowd = most = max(most, len(mine))
                    conf = 0.25 if tied else 0.75 if crowd == 1 else 0.55 if crowd <= 3 else 0.35
                    if not known:
                        conf *= 0.6
                    if x not in by_it:
                        conf *= 0.8
                async for f in self._listing(ctx, b, entity, site, cc, x, round(conf, 3), crowd, known, i):
                    yield f

    @staticmethod
    def _tied(ctx: Context, entity: Entity, people: list[Listing]) -> tuple[list[Listing], list[Listing]]:
        """Those whose birth date, number or town is already known to be the subject's, put first."""
        from panoptes.identity import BORN_TITLE
        from panoptes.names import plain
        from panoptes.sources.base import findings_for
        if not ctx.knowledge:
            return people, []
        born = {m[0] for f in findings_for(ctx, entity, "profile") if BORN_TITLE.search(f.title) and f.confidence >= 0.6
                and f.source != "white-pages" and (m := re.search(r"\d{4}-\d\d-\d\d", f.value))}
        if same := [x for x in people if x.born in born]:
            return same + [x for x in people if x not in same], same
        phones = {re.sub(r"\D", "", p)[-8:] for p in ctx.knowledge.trusted_values("phone")}
        towns = {w for v in ctx.knowledge.trusted_values("location") for w in re.findall(r"[^\W\d_]{4,}", plain(v))}
        towns -= {plain(n) for n in COUNTRY_NAMES.values()}
        tied = [x for x in people if any(re.sub(r"\D", "", p)[-8:] in phones for p in x.phones)]
        tied = tied or [x for x in people if towns & set(re.findall(r"\w+", plain(x.address.rpartition(",")[2])))]
        return tied + [x for x in people if x not in tied], tied

    async def _listing(self, ctx: Context, b, entity: Entity, site: str, cc: str, x: Listing, conf: float, crowd: int,
                       known: bool, rank: int):
        """What one record says. In a crowd of namesakes it stays one line each; for a few, every fact is its own finding."""
        phones = [international(p, cc) for p in x.phones if re.fullmatch(r"[+\d \-()/]+", p)]      # not '050 500 ●●●●'
        country = COUNTRY_NAMES.get(cc, cc)
        note = "; ".join(n for n in (x.note, "" if known or entity.kind == "phone" else
                                     f"nothing says the person lives in {country}: may be a namesake") if n)
        base = dict(source=self.name, target=entity, url=x.url)
        data = {"listed_name": x.name, "country": country, **({"note": note} if note else {})}
        yield Finding(category="record", title=f"Directory listing ({site})", value=x.line(), confidence=conf,
                      data={**data, "listings_with_this_name": crowd, "phones": phones, **({"born": x.born} if x.born else {}),
                            **({"address": x.address} if x.address else {})},
                      pivots=[Entity("name", x.name)] if entity.kind == "phone" else [], **base)
        if crowd > 3:
            return
        follow = entity.kind == "name" and crowd == 1
        for p in phones:
            yield Finding(category="phone", title=f"Phone ({site} listing)", value=p, confidence=conf,
                          pivots=[Entity("phone", p)] if follow else [], data=dict(data), **base)
        if x.address:
            yield Finding(category="location", title=f"Address ({site} listing)", value=x.address, confidence=conf, data=dict(data), **base)
        if x.title:
            yield Finding(category="profile", title=f"Title / occupation ({site} listing)", value=x.title, confidence=conf,
                          data=dict(data), **base)
        if x.born:
            yield Finding(category="profile", title=f"Born ({site} listing)", value=x.born, confidence=conf, data=dict(data), **base)
        if x.url.startswith(MERINFO) and b is not None and rank < 3:
            async for f in self._swedish_details(b, x, conf, data, base):
                yield f

    async def _swedish_details(self, b, x: Listing, conf: float, data: dict, base: dict):
        """Who they live with and what they drive: both are public in Sweden."""
        from panoptes.sources.directories import PAGE_JS
        page = await b.run(x.url, PAGE_JS, settle=2.0, timeout=30)
        if page and isinstance(page[1], str):
            family, status = merinfo_home(page[1], x.name)
            for name, age in family:
                yield Finding(category="relationship", title="Lives with (merinfo.se)", value=f"{name}, {age}",
                              confidence=round(conf * 0.9, 3), data={**data, "listed_name": name, "address": x.address}, **base)
            if status:
                yield Finding(category="profile", title="Marital status (merinfo.se)", value=status, confidence=conf, data=dict(data), **base)
        page = await b.run(x.url + "/fordon", PAGE_JS, settle=2.0, timeout=30)
        for v in merinfo_vehicles(page[1]) if page and isinstance(page[1], str) else []:
            told = " · ".join(str(y) for y in (f"{v['model']} ({v['year']})" if v["year"] else v["model"], v["plate"], v["colour"], v["type"],
                                               f"bought {v['bought']}" if v.get("bought") else "", f"owner {x.name}") if y)
            yield Finding(category="vehicle", title="Owns a vehicle (Sweden)", value=told, confidence=conf, source=base["source"],
                          target=base["target"], url=v["url"] or x.url + "/fordon", data={**data, **v, "owner": x.name})

    async def _look(self, ctx: Context, b, entity: Entity, site: str, template: str, q: str, missing: str, cc: str | None,
                    chrome: set[str]):
        """What the directory lists under one way of writing the name (or under a number)."""
        from panoptes.names import other_middle
        from panoptes.sources.social_direct import same_person_name
        from panoptes.sources.social_login import LINKS_JS
        for _ in (1,):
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
                if entity.kind == "name" and business_listing(shown, q):
                    continue                # a business listing that mentions the name, not a person's entry
                if entity.kind == "name" and (not same_person_name(shown, q)
                                              or self._other_fuller_name(ctx, shown, q)
                                              or other_middle(entity.value, shown)):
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
                    if missing:
                        f.confidence = round(f.confidence * 0.6, 3)
                        if f.category == "record":        # the facts of the listing keep their titles: other steps read them
                            f.title += f", {missing}"
                        f.data["note"] = f"listed as {shown}, {missing} - may be a namesake"
                    yield f
                address = next((f.value for f in found if f.category == "location"), None)
                if entity.kind == "name" and address and crowd <= 2 and not missing:
                    for f in await self._household(ctx, b, entity, site, template, address, shown, url, chrome):
                        yield f

    async def _same_family(self, ctx: Context, b, entity: Entity, site: str, template: str, chrome: set[str],
                           cc: str | None) -> list[Finding]:
        """Where family names are rare (Iceland), everyone the directory lists under the same one is likely family. A
        parent the patronymic names is opened too: their address and phone are where the subject may live or be reached."""
        from panoptes.names import kinship, patronym, plain
        from panoptes.sources.social_login import LINKS_JS
        parts = entity.value.split()
        if cc != "IS" or len(parts) < 2 or patronym(parts[-1]) or len(parts[-1]) < 4:
            return []
        done = ctx.shared.setdefault("family-asked", set())
        if (site, plain(parts[-1])) in done:
            return []
        done.add((site, plain(parts[-1])))
        got = await b.run(template.format(q=quote(parts[-1])), LINKS_JS, settle=2.5, timeout=30)
        try:
            links = json.loads(got[1]) if got and isinstance(got[1], str) else []
        except ValueError:
            links = []
        people: dict[str, tuple[str, str]] = {}
        for link in links:
            lines = [x.strip() for x in link["text"].split("\n") if x.strip()]
            if not lines or (urlparse(link["href"]).hostname or "") != (urlparse(got[0]).hostname or ""):
                continue
            words = plain(lines[0]).split()
            if len(words) >= 2 and words[-1] == plain(parts[-1]) and words != plain(entity.value).split() \
                    and not business_listing(lines[0], lines[0]):
                where = next((x for x in lines[1:] if POSTCODE_LINE.search(x)), "")
                people.setdefault(lines[0], (link["href"].split("#")[0], where))
        out, crowd = [], len(people)
        for name, (url, where) in list(people.items())[:40]:
            kin = kinship(entity.value, name)
            near = bool(kin) and kin.startswith("very likely")
            extra: dict = {"address": where} if where else {}
            if near:
                page = await b.run(url, TEXT_JS, settle=2.0, timeout=25)
                if page and isinstance(page[1], str):
                    info = parse_entry(page[1], name, chrome, where)
                    extra = {"address": info["address"] or where, "phones": [international(p, cc) for p in info["phones"]],
                             "emails": info["emails"]}
            conf = 0.7 if near else 0.5 if crowd <= 8 else 0.35
            told = " · ".join(str(x) for x in (name, extra.get("address"), *(extra.get("phones") or [])) if x)
            out.append(Finding(category="relationship", title=f"Same family name ({site}), {kin or 'possibly a relative'}",
                               value=told, url=url, source=self.name, target=entity, confidence=conf,
                               data={"listed_name": name, "people_with_this_family_name": crowd,
                                     **{k: v for k, v in extra.items() if v}, **({"kinship": kin} if kin else {})}))
        out += await self._parents_home(ctx, b, entity, site, template, people, cc)
        return out

    async def _parents_home(self, ctx: Context, b, entity: Entity, site: str, template: str,
                            family: dict[str, tuple[str, str]], cc: str | None) -> list[Finding]:
        """Two separate clues that meet: the patronymic says what a parent is called, the family name says who the other
        one's relatives are. Somebody with that first name at a relative's address is probably the parent, and the
        address the home the subject grew up in."""
        from panoptes.names import middle_patronymic, names_parent, respelled
        mid = middle_patronymic(respelled(entity.value))
        if not mid:
            return []
        out = []
        for address in list(dict.fromkeys(a for _, a in family.values() if a))[:8]:
            for name, href, lines in await self._at_address(ctx, b, template, address):
                if not names_parent(mid, name):
                    continue
                relatives = [n for n, (_, a) in family.items() if a == address]
                base = dict(url=href, source=self.name, target=entity)
                why = f"{mid} names the parent; {', '.join(relatives)} is listed at the same address"
                out += [Finding(category="relationship", title=f"Likely parent ({site}), named by the patronymic and living "
                                f"with {relatives[0]}", value=f"{name} · {address}", confidence=0.75,
                                data={"listed_name": name, "address": address, "how": why, "kinship": "likely a parent"}, **base),
                        Finding(category="location", title=f"Likely family home ({site})", value=address, confidence=0.6,
                                data={"how": why, "listed_name": name}, **base)]
        return out

    async def _at_address(self, ctx: Context, b, template: str, address: str) -> list[tuple[str, str, list[str]]]:
        """(name, link, lines) of everybody a directory lists in one street and number."""
        return [(name, href, lines) for name, href, lines, business in await self.listed_at(ctx, b, template, address) if not business]

    @staticmethod
    async def listed_at(ctx: Context, b, template: str, address: str) -> list[tuple[str, str, list[str], bool]]:
        """(name, link, lines, is it a business) of everything a directory lists in one street and number."""
        from panoptes.names import patronym
        from panoptes.sources.directories import same_address
        from panoptes.sources.social_login import LINKS_JS
        street = address.split(",")[0].strip()

        async def read():
            got = await b.run(template.format(q=quote(street)), LINKS_JS, settle=2.5, timeout=30)
            try:
                links = json.loads(got[1]) if got and isinstance(got[1], str) else []
            except ValueError:
                links = []
            out = []
            for link in links:
                lines = [x.strip() for x in link["text"].split("\n") if x.strip()]
                if lines and any(same_address(x, address) for x in lines[1:]):
                    words = lines[0].split()
                    person = len(words) >= 2 and not business_listing(lines[0], lines[0]) and (
                        bool(patronym(words[-1])) or urlparse(link["href"]).path.startswith("/e/"))
                    out.append((lines[0], link["href"].split("#")[0], lines, not person))
            return out
        return await ctx.once(f"at-address:{template}:{address.lower()}", read)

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
