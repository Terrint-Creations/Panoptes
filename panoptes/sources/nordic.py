"""People in Iceland, the other Nordic countries and the EU, looked up by name in what those countries publish:
court judgments, parliaments, company roles, newspaper archives, national libraries and research registers.

Iceland comes first. Its records decline names ('Jón Jónsson' is judged 'gegn Jóni Jónssyni'), so names are compared
by stem. Every result is somebody of that name: pages carry the birth year, address or job the register shows, and
the identity resolver decides who is the subject, as for any other page."""
from __future__ import annotations

import asyncio
import datetime as dt
import html as _html
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, USER_AGENT, Context
from panoptes.sources.pursuits import PursuitsSource
from panoptes.sources.works import _fold, _Named, same_person

PAGE_HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "is,nb,sv,da,en;q=0.7"}
NORDIC = {"NO", "SE", "DK", "FI", "IS", "FO", "GL", "AX"}
EUROPE = NORDIC | {"AT", "BE", "BG", "HR", "CY", "CZ", "EE", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU",
                   "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "CH", "LI", "GB", "UK"}


def _text(s: str | None) -> str:
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", _html.unescape(s or ""))).split())


def _first(pattern: str, text: str) -> str:
    m = re.search(pattern, text, re.S)
    return m.group(1) if m else ""


def _join(*parts, sep: str = ", ") -> str:
    return sep.join(str(x) for x in parts if x)


def concerns(ctx: Context, name: str, countries: set[str], unknown: bool) -> bool:
    """Is it worth asking these countries? Yes when the subject is known to be there or the name comes from there;
    `unknown` says what to do when neither is known."""
    from panoptes.sources.synthesis import _name_origin
    cc = ctx.knowledge.countries() if ctx.knowledge else []
    origin = _name_origin(name)
    if countries & set(cc) or (origin and origin[0] in countries):
        return True
    return unknown and not cc


# Names whose vowel changes when declined: 'Birni' is 'Björn', 'Agli' is 'Egill'
SHIFTED = {"birni": "bjarn", "erni": "arn", "agli": "egill", "agils": "egill", "katli": "ketill", "katils": "ketill"}


def _stems(text: str) -> list[str]:
    # a and ö are one sound here: 'Önnu' is 'Anna', 'Höllu' is 'Halla'
    return [SHIFTED.get(w, w) for w in _fold(re.sub("[öÖ]", "a", text or "")).split()]


def _same_stem(a: str, b: str) -> bool:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n >= max(3, min(len(a), len(b)) - 3) and abs(len(a) - len(b)) <= 2


def mentions(text: str, name: str) -> bool:
    """The first and last name follow each other in `text` in any case: 'Jóni Ásgeiri Jóhannessyni'. At most two
    other names may stand between them."""
    want, words = _stems(name), _stems(text)
    if len(want) < 2:
        return False
    for i, w in enumerate(words):
        if _same_stem(w, want[0]):
            for j in range(i + 1, min(i + 4, len(words))):
                if _same_stem(words[j], want[-1]):
                    return True
    return False


def court_role(title: str, name: str) -> str:
    """Party, lawyer or only named in the text? Titles read 'A (B lögmaður) gegn C (D lögmaður)'."""
    if any(mentions(p, name) for p in re.split(r"\([^()]*\)|,|;", title)):
        return "party"
    if any(mentions(p, name) for p in re.findall(r"\(([^()]*)\)", title)):
        return "lawyer"
    return "named in the judgment"


_PAGES: dict[str, str] = {}


def _utf8(r) -> str:
    raw = getattr(r, "content", None)
    return raw.decode("utf-8", "replace") if raw else r.text


async def _once(ctx, url: str) -> str:
    """A member list is the same for everyone: fetched once per run of the app, however many people are looked up."""
    if url not in _PAGES:
        r = await ctx.get(url, headers=PAGE_HEADERS, timeout=40)
        if r.status_code != 200:
            return ""
        _PAGES[url] = _utf8(r)
    return _PAGES[url]


class _People(_Named):
    kinds = ("name",)
    stage = "enrich"          # the subject's country is usually known by then
    countries: set[str] = set()
    unknown = False
    _page = PursuitsSource._page

    async def search(self, entity: Entity, ctx: Context):
        if len(entity.value.split()) < 2 or not concerns(ctx, entity.value, self.countries, self.unknown):
            return
        if "IS" not in self.countries:
            async for f in super().search(entity, ctx):
                yield f
            return
        # 'Jakob Bragason Nowak' is also written 'Jakob Bragason' and 'Jakob Nowak', and papers pick either
        from panoptes.names import listed_forms, other_middle
        forms = listed_forms(entity.value)
        found: asyncio.Queue = asyncio.Queue()
        ask = super().search

        async def look(form, missing, first):
            """The forms are asked side by side: one after the other, a search with a time limit never got to the last ones."""
            try:
                async for f in ask(entity if first else Entity("name", form), ctx):
                    await found.put((f, form, missing, first))
            finally:
                found.put_nowait(None)
        jobs = [asyncio.ensure_future(look(form, missing, not i)) for i, (form, missing) in enumerate(forms)]
        left = len(jobs)
        try:
            while left:
                got = await found.get()
                if got is None:
                    left -= 1
                    continue
                f, form, missing, first = got
                if first:
                    yield f
                    continue
                shown = next((f.data[k] for k in ("listed_name", "person", "name") if isinstance(f.data.get(k), str)), "")
                if shown and other_middle(entity.value, shown):
                    continue
                f.target = entity
                if missing:
                    f.confidence = round(f.confidence * 0.65, 3)
                    f.data["note"] = f"named as {form}, {missing} - may be a namesake"
                yield f
            for j in jobs:
                j.result()                         # a failure is reported, as it was when the forms were asked in turn
        finally:
            for j in jobs:
                j.cancel()

    def _mail(self, e, site, mail, url, name) -> Finding:
        return self._f(e, "email", f"Email ({site})", mail, url, 0.5, [Entity("email", mail)], listed_name=name)

    def _works(self, e, site, url, rows) -> list[Finding]:
        """One page per person in a library catalogue: (creator 'Last, First, 1968-', title, year) rows grouped. A book
        on a shelf there says nothing about where its author lives, so no country is claimed."""
        people: dict[tuple, list] = {}
        for who, title, when in rows:
            for one in who if isinstance(who, list) else [who or ""]:
                m = re.match(r"([^,]+),\s*([^,\d]+?)(?:,?\s*(\d{4})\b.*)?$", one.strip())
                name = f"{m.group(2)} {m.group(1)}" if m else one
                if same_person(name, e.value) and title:
                    when = when[0] if isinstance(when, list) and when else when
                    people.setdefault((name, (m.group(3) if m else "") or ""), []).append(
                        _text(title) + (f" ({when})" if when else ""))
        out = []
        for (name, born), works in people.items():
            works = list(dict.fromkeys(works))
            out += self._page(e, site, url + (f"#{born}" if born else ""), name, conf=0.45, born=born,
                              works=f"{len(works)}: " + "; ".join(works))
        return out


class IcelandSource(_People):
    name = "iceland"
    country = "IS"
    countries = {"IS"}
    description = ("Iceland by name: court judgments (all three court levels), members of Alþingi with their life "
                   "history and registered interests, newspapers and magazines (Tímarit.is), Morgunblaðið's archive "
                   "with obituaries, and the national library catalogue")

    async def _on_courts(self, e: Entity, ctx) -> list[Finding]:
        query = ("query WebVerdicts($input: WebVerdictsInput!){ webVerdicts(input:$input){ total items { id title court "
                 "caseNumber verdictDate presentings } } }")
        out, total, seen = [], 0, set()
        for page in range(1, 6):
            r = await ctx.post("https://island.is/api/graphql", headers=API_HEADERS, timeout=40, json={
                "query": query, "variables": {"input": {"searchTerm": f'"{e.value}"', "page": page}}})
            got = ((r.json().get("data") or {}).get("webVerdicts") or {}) if r.status_code == 200 else {}
            total = got.get("total") or total
            items = [x for x in got.get("items") or [] if x["id"] not in seen]
            for x in items:
                seen.add(x["id"])
                title = _text(x.get("title"))
                role = court_role(title, e.value)
                out.append(self._f(e, "record", f"Court judgment, {role} ({x.get('court')})",
                                   f"{x.get('caseNumber')}: {title}", f"https://island.is/domar/{x['id']}",
                                   {"party": 0.6, "lawyer": 0.55}.get(role, 0.4), date=(x.get("verdictDate") or "")[:10],
                                   role=role, about=_text(x.get("presentings"))[:400]))
            if not items or len(seen) >= total:
                break
        if total > len(seen):
            out.append(self._f(e, "lead", "All court judgments with this name", f"{total} judgments",
                               f"https://island.is/domar?q={quote(chr(34) + e.value + chr(34))}", 0.4))
        return out

    async def _on_althingi(self, e: Entity, ctx) -> list[Finding]:
        base = "https://www.althingi.is/altext/xml/thingmenn"
        page = await _once(ctx, base + "/")
        out = []
        for nr, name, born in re.findall(
                r"<þingmaður id='(\d+)'>\s*<nafn>(.*?)</nafn>\s*(?:<fæðingardagur>(.*?)</)?", page):
            if not same_person(name, e.value):
                continue
            r = await ctx.get(f"{base}/thingmadur/lifshlaup/?nr={nr}", headers=PAGE_HEADERS, timeout=25)
            life = {k: _text(v) for k, v in re.findall(r"<(\w+)><!\[CDATA\[(.*?)\]\]>", _utf8(r), re.S)}
            out += self._page(e, "Alþingi", f"https://www.althingi.is/altext/cv/?nfaerslunr={nr}", name, conf=0.6,
                              place="Iceland", born=born, family=life.get("fjölskylda"), education=life.get("menntun"),
                              career=life.get("starfsferill"), positions=life.get("félagsmál"),
                              parliament=life.get("þingmennska"), writings=life.get("ritstörf"))
            out.append(self._f(e, "record", "Alþingi: registered interests", name,
                               f"https://www.althingi.is/altext/hagsmunir/?faerslunr={nr}", 0.55))
        return out

    async def _on_timarit(self, e: Entity, ctx) -> list[Finding]:
        link = f"https://timarit.is/search?q={quote(chr(34) + e.value + chr(34))}"
        r = await ctx.get(link, headers=PAGE_HEADERS, timeout=40)
        if r.status_code != 200:
            return []
        out = []
        for item in r.text.split('<div class="box-item')[1:]:
            page, title = _first(r'href="(/page/\d+)', item), _text(_first(r"<h4>(.*?)</h4>", item))
            issue = _text(_first(r'<p class="resultline1">(.*?)</p>', item))
            said = _text(_first(r'<p class="resultline1">.*?</p>\s*<p>(.*?)</p>', item))
            if page and title:
                out.append(self._f(e, "news", f"Tímarit.is: {title}", said or title, "https://timarit.is" + page, 0.4,
                                   issue=issue))
        total = _first(r'paginationSummary">[^<]*?af\s*([\d.,]+)', r.text)
        if total and out:
            out.append(self._f(e, "lead", "All newspaper pages with this name (Tímarit.is)", f"{total} pages", link, 0.4))
        return out

    async def _on_mbl(self, e: Entity, ctx) -> list[Finding]:
        link = f"https://www.mbl.is/greinasafn/leit/?qs={quote(chr(34) + e.value + chr(34))}"
        r = await ctx.get(link, headers=PAGE_HEADERS, timeout=30)
        out = []
        for item in (r.text.split('<div class="grein-teaser')[1:] if r.status_code == 200 else []):
            head = re.search(r'<h3><a href="(/greinasafn/grein/\d+/)[^"]*">(.*?)</a>', item, re.S)
            if not head:
                continue
            when = [x.strip() for x in _text(_first(r'<div class="dags">(.*?)</div>', item)).split("|")]
            section, title = when[1] if len(when) > 1 else "", _text(head.group(2))
            named = mentions(title, e.value)
            obituary = named and "minning" in section.lower()
            out.append(self._f(e, "news", "Obituary (Morgunblaðið)" if obituary else
                               f"Morgunblaðið: {section or 'article'}", title, "https://www.mbl.is" + head.group(1),
                               0.5 if named else 0.4, date=when[0], section=section,
                               extract=_text(_first(r'<div class="fptext">(.*?)</div>', item))[:400]))
        return out

    async def _on_library(self, e: Entity, ctx) -> list[Finding]:
        """Books, articles, theses and recordings by the person; the catalogue tells namesakes apart by birth year."""
        d = await self._json(ctx, "https://leitir.is/primaws/rest/pub/pnxs", params={
            "q": f"creator,exact,{e.value}", "vid": "354ILC_NETWORK:10000_UNION", "tab": "Everything", "limit": "50",
            "scope": "MyInst_and_CI", "lang": "is", "offset": "0", "inst": "354ILC_NETWORK"})
        rows = []
        for doc in d.get("docs") or []:
            show = (doc.get("pnx") or {}).get("display") or {}
            for who in (show.get("creator") or []) + (show.get("contributor") or []):
                # 'Guðni Th. Jóhannesson 1968- höfundur$$QGuðni Th. Jóhannesson'
                shown, _, plain = who.partition("$$Q")
                born = _first(r"\b(1[789]\d\d|20\d\d)-", shown)
                name = plain.split("$$")[0] or re.split(r"\s\d{4}-", shown)[0]
                name = " ".join(reversed([x.strip() for x in name.split(",", 1)]))
                last = name.split()[-1:] or [""]
                rows.append((f"{last[0]}, {' '.join(name.split()[:-1])}" + (f", {born}" if born else ""),
                             (show.get("title") or [""])[0], show.get("creationdate")))
        return self._works(e, "Icelandic library catalogue", "https://leitir.is/discovery/search?query="
                           f"creator,exact,{quote(e.value)}&vid=354ILC_NETWORK:10000_UNION", rows)


class NordicSource(_People):
    name = "nordic-people"
    countries = NORDIC
    unknown = True
    description = ("Norway, Sweden, Denmark and Finland by name: company roles with birth date and address (Proff, "
                   "Allabolag), members of the four parliaments with family, education and career, Norwegian "
                   "researchers, and the Swedish and Norwegian national libraries")

    @staticmethod
    def _next(r) -> dict:
        raw = _first(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text) if r.status_code == 200 else ""
        return json.loads(raw)["props"]["pageProps"] if raw else {}

    async def _roles(self, e: Entity, ctx, site: str, country: str, base: str, search: str, kind: str) -> list[Finding]:
        r = await ctx.get(f"{base}/{search}?q={quote(e.value)}", headers=PAGE_HEADERS, timeout=45)
        hits = [p for p in (self._next(r).get("rolePersons") or {}).get("businessPersons") or []
                if same_person(p.get("name", ""), e.value)]
        links = {pid: path for path, pid in re.findall(rf'href="(/{kind}/[^"?]+/(\d+))"', r.text)}
        out = []
        conf = 0.6 if len(hits) == 1 else 0.5 if len(hits) < 4 else 0.4
        for n, p in enumerate(hits):
            path = links.get(str(p.get("personId")))
            url = base + (path or f"/{search}?q={quote(p['name'])}#{p.get('personId')}")
            roles = []
            if path and n < 5:             # the person's own page names the companies
                d = self._next(await ctx.get(base + path, headers=PAGE_HEADERS, timeout=45)).get("rolePerson") or {}
                p = {**p, **{k: v for k, v in d.items() if v}}
                roles = [x for x in d.get("roles") or [] if x.get("name")]
            a = p.get("postalAddress") or {}
            town = a.get("postPlace") or ""
            out += self._page(e, site, url, p["name"], conf=conf, place=_join(town, country),
                              born=p.get("birthDate") or "", number_of_roles=p.get("numberOfRoles"))
            if a.get("addressLine"):
                street = _join(a["addressLine"], _join(a.get("zipCode"), town, sep=" "), country)
                out.append(self._f(e, "location", f"Address ({site})", street, url, conf, listed_name=p["name"]))
            for x in roles:
                role = x.get("role") or "Role"
                out.append(self._f(e, "relationship", f"{role} ({site})", f"{p['name']} - {role}, {x['name']}", url,
                                   conf, person=p["name"], company=x["name"], company_number=x.get("id"),
                                   status=x.get("status")))
        return out

    async def _on_proff_no(self, e, ctx):
        return await self._roles(e, ctx, "Proff.no", "Norway", "https://www.proff.no", "rolles%C3%B8k", "rolle")

    async def _on_proff_dk(self, e, ctx):
        return await self._roles(e, ctx, "Proff.dk", "Denmark", "https://www.proff.dk", "rolles%C3%B8g", "rolle")

    async def _on_allabolag(self, e, ctx):
        return await self._roles(e, ctx, "Allabolag", "Sweden", "https://www.allabolag.se", "befattningshavare", "befattning")

    async def _on_storting(self, e: Entity, ctx) -> list[Finding]:
        """Norway: members of every Storting the open data covers."""
        base = "https://data.stortinget.no/eksport"
        periods = json.loads(await _once(ctx, f"{base}/stortingsperioder?format=json") or "{}")
        ids = [p["id"] for p in periods.get("stortingsperioder_liste") or []]
        lists = await asyncio.gather(*(_once(ctx, f"{base}/representanter?stortingsperiodeid={i}&format=json") for i in ids))
        found: dict[str, dict] = {}
        for period, raw in zip(ids, lists):
            for m in (json.loads(raw).get("representanter_liste") or []) if raw else []:
                name = f"{m.get('fornavn')} {m.get('etternavn')}"
                if same_person(name, e.value):
                    found.setdefault(m["id"], {"name": name, "m": m, "periods": []})["periods"].append(period)
        out = []
        for pid, x in found.items():
            m = x["m"]
            out += self._page(e, "Stortinget", "https://www.stortinget.no/no/Representanter-og-komiteer/Representantene/"
                              f"Representant/?perid={quote(pid)}", x["name"], conf=0.55, place="Norway",
                              born=_ms_date(m.get("foedselsdato")), party=(m.get("parti") or {}).get("navn"),
                              constituency=(m.get("fylke") or {}).get("navn"), periods=", ".join(sorted(x["periods"])))
        return out

    async def _on_riksdag(self, e: Entity, ctx) -> list[Finding]:
        parts = e.value.split()
        d = await self._json(ctx, "https://data.riksdagen.se/personlista/", params={
            "fnamn": parts[0], "enamn": parts[-1], "utformat": "json", "rdlstatus": "samtliga"})
        rows = (d.get("personlista") or {}).get("person") or []
        out = []
        for p in rows if isinstance(rows, list) else [rows]:
            name = f"{p.get('tilltalsnamn')} {p.get('efternamn')}"
            if not same_person(name, e.value):
                continue
            bio = {}
            got = (p.get("personuppgift") or {}).get("uppgift") or []
            for u in got if isinstance(got, list) else [got]:
                said = u.get("uppgift")
                said = " ".join(x for x in said if isinstance(x, str)) if isinstance(said, list) else said
                if said and u.get("typ") != "bilder":
                    bio[u.get("kod", "")] = _text(said)
            url = f"https://www.riksdagen.se/sv/ledamoter-och-partier/ledamot/_{p.get('sourceid')}/"
            out += self._page(e, "Sveriges riksdag", url, name, conf=0.55, place="Sweden", born=p.get("fodd_ar") or "",
                              party=p.get("parti"), constituency=p.get("valkrets"), parents=bio.get("Föräldrar"),
                              education=bio.get("Utbildning"), career=bio.get("Anställningar"),
                              offices=bio.get("Uppdrag inom riksdag och regering"), website=bio.get("Webbsida"))
            mail = bio.get("Officiell e-postadress", "").replace("[på]", "@").replace(" ", "")
            if "@" in mail:
                out.append(self._mail(e, "Sveriges riksdag", mail, url, name))
        return out

    async def _on_folketing(self, e: Entity, ctx) -> list[Finding]:
        parts = e.value.replace("'", "''").split()
        d = await self._json(ctx, "https://oda.ft.dk/api/Akt%C3%B8r", params={
            "$filter": f"typeid eq 5 and startswith(fornavn,'{parts[0]}') and endswith(efternavn,'{parts[-1]}')",
            "$format": "json"})
        out = []
        for p in d.get("value") or []:
            name = p.get("navn") or ""
            if not same_person(name, e.value):
                continue
            x = p.get("biografi") or ""
            url = f"https://www.ft.dk/da/search?as=1&q={quote(name)}&msf=MF"
            out += self._page(e, "Folketinget", url, name, conf=0.55, place="Denmark", born=_text(_first("<born>(.*?)</born>", x)),
                              party=_text(_first("<party>(.*?)</party>", x)),
                              occupation=_text(_first("<profession>(.*?)</profession>", x)),
                              about=_text(_first("<memberData>(.*?)</memberData>", x)),
                              education="; ".join(_text(v) for v in re.findall(r"<education>(.*?)</education>", x, re.S)),
                              career="; ".join(_text(v) for v in re.findall(r"<(?:occupation|minister)>(.*?)</", x, re.S)))
            for mail in dict.fromkeys(re.findall(r"<email>\s*([^<\s]+@[^<\s]+)\s*</email>", x)):
                out.append(self._mail(e, "Folketinget", mail, url, name))
        return out

    async def _on_eduskunta(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "https://avoindata.eduskunta.fi/api/v1/tables/MemberOfParliament/rows", params={
            "columnName": "lastname", "columnValue": e.value.split()[-1], "page": "0", "perPage": "100"})
        out = []
        for row in d.get("rowData") or []:
            p = dict(zip(d.get("columnNames") or [], row))
            name = f"{p.get('firstname')} {p.get('lastname')}"
            if not same_person(name, e.value):
                continue
            x = ET.fromstring(p.get("XmlDataEn") or p.get("XmlDataFi") or p.get("XmlDataSv") or "<x/>")

            def one(*paths):
                return " ".join(filter(None, (_text(x.findtext(q)) for q in paths)))

            def rows(tag, *fields):
                return "; ".join(filter(None, (" ".join(filter(None, (_text(k.findtext(q)) for q in fields)))
                                               for k in x.iter(tag))))
            full = one("EtunimetNimi", "SukuNimi") or name
            url = f"https://www.eduskunta.fi/EN/kansanedustajat/Pages/{p['personId']}.aspx"
            out += self._page(e, "Eduskunta", url, full, conf=0.55, place=_join(one("NykyinenKotikunta"), "Finland"),
                              born=one("SyntymaPvm", "SyntymaPaikka"), occupation=one("Ammatti"),
                              education=rows("Koulutus", "Nimi", "Oppilaitos", "Vuosi"), career=rows("Tyo", "Nimi", "AikaJakso"),
                              website=one("KotiSivu"))
            if "@" in one("SahkoPosti"):
                out.append(self._mail(e, "Eduskunta", one("SahkoPosti"), url, full))
        return out

    async def _on_nva(self, e: Entity, ctx) -> list[Finding]:
        """Norwegian researchers: positions, awards and ORCID from the national research archive."""
        d = await self._json(ctx, "https://api.nva.unit.no/cristin/person", params={"name": e.value, "results": "10"})
        out = []
        for p in d.get("hits") or []:
            names = {n.get("type"): n.get("value") for n in p.get("names") or []}
            name = f"{names.get('FirstName')} {names.get('LastName')}"
            if not same_person(name, e.value):
                continue
            ids = {i.get("type"): i.get("value") for i in p.get("identifiers") or []}
            jobs = []
            for a in (p.get("affiliations") or [])[:4]:
                org = (await self._json(ctx, a["organization"])).get("labels") or {} if a.get("organization") else {}
                role = (a.get("role") or {}).get("labels") or {}
                said = _join(role.get("en") or role.get("nb"), org.get("en") or org.get("nb"))
                if said:
                    jobs.append(said + ("" if a.get("active") else " (former)"))
            out += self._page(e, "Norwegian research archive",
                              f"https://nva.sikt.no/research-profile/{quote(p.get('id') or '', safe='')}", name,
                              conf=0.5, place="Norway", positions="; ".join(jobs), orcid=ids.get("ORCID"),
                              awards="; ".join(f"{w.get('name')} ({w.get('year')})" for w in p.get("awards") or []))
        return out

    async def _on_libris(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "http://libris.kb.se/xsearch", params={
            "format": "json", "n": "50", "query": f'forf:("{e.value}")'})
        return self._works(e, "Swedish national library",
                           f"http://libris.kb.se/hitlist?q=forf:%22{quote(e.value)}%22",
                           [(x.get("creator"), x.get("title"), x.get("date")) for x in (d.get("xsearch") or {}).get("list") or []])

    async def _on_nb(self, e: Entity, ctx) -> list[Finding]:
        parts = e.value.split()
        d = await self._json(ctx, "https://api.nb.no/catalog/v1/items", params={
            "q": f'namecreators:"{parts[-1]}, {" ".join(parts[:-1])}"', "size": "50"})
        rows = []
        for x in (d.get("_embedded") or {}).get("items") or []:
            m = x.get("metadata") or {}
            rows.append((m.get("creators") or [], m.get("title"), (m.get("originInfo") or {}).get("issued")))
        return self._works(e, "Norwegian national library",
                           f"https://www.nb.no/search?q=%22{quote(e.value)}%22", rows)


def _ms_date(s: str | None) -> str:
    """'/Date(-279334800000+0100)/' -> '1961-02-24'."""
    m = re.search(r"Date\((-?\d+)([+-]\d{2})?", s or "")
    if not m:
        return ""
    when = dt.datetime(1970, 1, 1) + dt.timedelta(milliseconds=int(m.group(1)), hours=int(m.group(2) or 0))
    return when.date().isoformat() if when.year > 1850 else ""


class EuropeSource(_People):
    name = "europe-people"
    countries = EUROPE
    unknown = True
    description = ("The EU by name: members of the European Parliament past and present, the German-speaking "
                   "countries' authority file (birth, places, occupations), French doctoral theses, and EU-funded "
                   "research projects (CORDIS)")

    async def _on_europarl(self, e: Entity, ctx) -> list[Finding]:
        base = "https://www.europarl.europa.eu/meps/en"
        now, past = await asyncio.gather(_once(ctx, f"{base}/full-list/xml"), _once(ctx, f"{base}/directory/xml?letter=&leg="))
        out, seen = [], set()
        for raw, when in ((now, "current"), (past, "former")):
            for m in _members(raw):
                name = m["name"].title()
                if m["id"] in seen or not same_person(name, e.value):
                    continue
                seen.add(m["id"])
                out += self._page(e, "European Parliament", f"{base}/{m['id']}", name, conf=0.55, place=m["country"],
                                  member=when, group=m["group"], party=m["party"])
        return out

    async def _on_gnd(self, e: Entity, ctx) -> list[Finding]:
        parts = e.value.split()
        d = await self._json(ctx, "https://lobid.org/gnd/search", params={
            "q": f'preferredName:"{parts[-1]}, {parts[0]}" OR variantName:"{parts[-1]}, {parts[0]}"',
            "filter": "type:DifferentiatedPerson", "size": "20", "format": "json"})

        def said(p, key):
            return ", ".join(x.get("label") or x.get("id", "") if isinstance(x, dict) else str(x) for x in p.get(key) or [])
        out = []
        for p in d.get("member") or []:
            names = [" ".join(reversed([s.strip() for s in n.split(",", 1)]))
                     for n in [p.get("preferredName") or ""] + (p.get("variantName") or [])]
            name = next((n for n in names if same_person(n, e.value)), None)
            if name:
                out += self._page(e, "German authority file", p["id"], name, conf=0.45,
                                  place=_join(said(p, "placeOfActivity"), _land(p)),
                                  born=_join(said(p, "dateOfBirth"), said(p, "placeOfBirth")), died=said(p, "dateOfDeath"),
                                  occupation=said(p, "professionOrOccupation"), affiliation=said(p, "affiliation"),
                                  website=said(p, "homepage"), about=said(p, "biographicalOrHistoricalInformation"))
        return out

    async def _on_theses(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "https://theses.fr/api/v1/personnes/recherche/",
                             params={"q": e.value, "debut": "0", "nombre": "10"})
        out = []
        for p in d.get("personnes") or []:
            name = f"{p.get('prenom')} {p.get('nom')}"
            if same_person(name, e.value):
                out += self._page(e, "French theses", f"https://theses.fr/{p.get('id')}", name, conf=0.45, place="France",
                                  fields=", ".join(p.get("disciplines") or []),
                                  universities=", ".join(p.get("etablissements") or []),
                                  roles=", ".join(f"{k} {v}" for k, v in (p.get("roles") or {}).items()))
        return out

    async def _on_cordis(self, e: Entity, ctx) -> list[Finding]:
        name = e.value.replace("'", " ")
        d = await self._json(ctx, "https://cordis.europa.eu/search/en", params={
            "q": f"contenttype='project' AND '{name}'", "format": "json", "p": "1", "num": "10"})
        out = []
        for p in (d.get("content") or {}).get("hits") or []:
            p = p.get("source") or {}
            if p.get("title") and mentions(json.dumps(p, ensure_ascii=False), e.value):
                out.append(self._f(e, "record", "EU research project (CORDIS)", _text(p["title"]),
                                   f"https://cordis.europa.eu/project/id/{p.get('id') or p.get('rcn')}", 0.45,
                                   acronym=p.get("acronym"), started=p.get("startDate"), ended=p.get("endDate")))
        return out


def _land(p: dict) -> str:
    """The country from the file's code ('...#XA-IS' -> 'Iceland'), since its labels are in German."""
    from panoptes.sources.interests import country_name
    codes = [str(x.get("id", "")).rsplit("-", 1)[-1] for x in p.get("geographicAreaCode") or [] if isinstance(x, dict)]
    return ", ".join(filter(None, map(country_name, codes)))


def _members(raw: str) -> list[dict]:
    """The Parliament answers in JSON or XML; both hold the same fields."""
    if not raw:
        return []
    if raw.lstrip().startswith("{"):
        return [{"id": m.get("persId"), "name": m.get("fullName") or "", "country": m.get("countryLabel") or "",
                 "group": m.get("politicalGroupLabel"), "party": m.get("nationalPoliticalGroupLabel")}
                for m in json.loads(raw).get("list") or []]
    return [{"id": m.findtext("id"), "name": m.findtext("fullName") or "", "country": m.findtext("country") or "",
             "group": m.findtext("politicalGroup"), "party": m.findtext("nationalPoliticalGroup")}
            for m in ET.fromstring(raw).iter("mep")]
