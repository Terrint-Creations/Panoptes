"""Who and what is at an address: the people directories list there, the companies registered there and, in American open data,
who owns it.

An address typed in is answered in full. For a person, the addresses the search has found are turned around the same way: a
housemate, a co-owner or a company registered at the kitchen table often says more than the next search by name."""
from __future__ import annotations

import asyncio
import html
import re

import httpx

from panoptes.models import Entity, Finding
from panoptes.names import kinship, plain
from panoptes.sources.base import API_HEADERS, Context, Source, findings_for, patient_get
from panoptes.sources.directories import COUNTRY_NAMES, READERS, look_up, same_address, street_of

MOST = 4                    # addresses of one person that are turned around
HOUSEHOLD = 5               # more people than this at one number is a block of flats, not a household


def country_at(address: str, fallback: str | None = None) -> str | None:
    from panoptes.sources.address_registers import country_query
    return country_query(address)[0] or fallback


def _town(address: str) -> tuple[str, str]:
    """(postcode, town) from the last parts of an address."""
    rest = address.partition(",")[2]
    m = re.search(r"\b(\d{3} ?\d{2}|\d{3,5})\s+([^\W\d_][^,\d]*)", rest)
    return (m[1].replace(" ", ""), m[2].strip()) if m else ("", re.sub(r"[\d]+", "", rest).strip(" ,"))


def _without_country(address: str) -> str:
    from panoptes.sources.address_registers import COUNTRY
    return COUNTRY.sub("", address).strip(" ,")


# ---- company registers that can be searched by address: each gives [(company, address, remark, link)]

async def _norway(ctx: Context, address: str) -> list[tuple]:
    post, _ = _town(address)
    if len(post) != 4:
        return []
    out = []
    for kind in ("forretningsadresse", "beliggenhetsadresse"):
        path = "enheter" if kind == "forretningsadresse" else "underenheter"
        r = await patient_get(ctx, f"https://data.brreg.no/enhetsregisteret/api/{path}", headers=API_HEADERS, timeout=25, params={
            f"{kind}.adresse": address.split(",")[0], f"{kind}.postnummer": post, "size": 500})
        if r.status_code != 200:
            continue
        for c in (r.json().get("_embedded") or {}).get(path, []):
            where = ", ".join((c.get(kind) or {}).get("adresse") or [])
            hit = next((x for x in (c.get(kind) or {}).get("adresse") or [] if same_address(x, address.split(",")[0])), None)
            if hit:
                remark = " · ".join(str(x) for x in ((c.get("organisasjonsform") or {}).get("beskrivelse"),
                                                     (c.get("naeringskode1") or {}).get("beskrivelse"), c.get("epostadresse"),
                                                     c.get("telefon") or c.get("mobil")) if x)
                out.append((c["navn"], where, remark, f"https://virksomhet.brreg.no/nb/oppslag/{path}/{c['organisasjonsnummer']}"))
    return list({plain(c[0]): c for c in reversed(out)}.values())


async def _czechia(ctx: Context, address: str) -> list[tuple]:
    address = ", ".join(x for x in (address.split(",")[0], _town(address)[1]) if x)
    r = await ctx.post("https://ares.gov.cz/ekonomicke-subjekty-v-be/rest/ekonomicke-subjekty/vyhledat", headers=API_HEADERS,
                       json={"sidlo": {"textovaAdresa": address}, "pocet": 100, "start": 0}, timeout=25)
    if r.status_code != 200:
        return []
    return [(c["obchodniJmeno"], (c.get("sidlo") or {}).get("textovaAdresa") or "", f"IČO {c.get('ico')}",
             f"https://ares.gov.cz/ekonomicke-subjekty?ico={c.get('ico')}") for c in r.json().get("ekonomickeSubjekty") or []]


async def _britain(ctx: Context, address: str) -> list[tuple]:
    r = await patient_get(ctx, "https://find-and-update.company-information.service.gov.uk/advanced-search/get-results",
                          params={"registeredOfficeAddress": address.replace(",", "")}, timeout=30)
    if r.status_code != 200:
        return []
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, re.S):
        head = re.search(r'href="?(/company/\w+)"?[^>]*>(.*?)<span', row, re.S)
        if not head:
            continue
        items = [" ".join(html.unescape(re.sub(r"<[^>]+>", " ", x)).split()) for x in re.findall(r"<li>(.*?)</li>", row, re.S)]
        where = next((x for x in items if street_of(x) and same_address(x, address)), None)
        if where:
            state = re.search(r"font-weight-bold\">\s*([^<]+)", row)
            began = next((x.partition(" - ")[2] for x in items if "ncorporated on" in x), "")
            out.append((html.unescape(head[2]).strip(), where, " · ".join(x for x in (state and state[1].strip(), began) if x),
                        "https://find-and-update.company-information.service.gov.uk" + head[1]))
    return out


async def _france(ctx: Context, address: str) -> list[tuple]:
    r = await patient_get(ctx, "https://recherche-entreprises.api.gouv.fr/search", headers=API_HEADERS, timeout=25,
                          params={"q": address.replace(",", " "), "per_page": 25})
    if r.status_code != 200:
        return []
    out = []
    want = plain(address.split(",")[0])
    for c in r.json().get("results") or []:
        places = [(c.get("siege") or {}).get("adresse"), *(x.get("adresse") for x in c.get("matching_etablissements") or [])]
        hit = next((x for x in places if x and want in plain(x)), None)
        if hit:
            out.append((c["nom_complet"], hit, f"SIREN {c['siren']}", f"https://annuaire-entreprises.data.gouv.fr/entreprise/{c['siren']}"))
    return out


COMPANIES = {"NO": ("Brønnøysund register", _norway), "CZ": ("ARES", _czechia), "GB": ("Companies House", _britain),
             "FR": ("Annuaire des entreprises", _france)}


# ---- American open data that names the owner of an address

# state -> (title in homes.TABLES, columns of house number and street or the one column that holds both, how it is written)
OWNERS = {
    "NY": (("Home or land owned, New York State", ("parcel_address_number", "parcel_address_street"), str.title),
           ("Home or building owned, New York City", ("address",), str.upper)),
    "IL": (("Home owned, Cook County (Chicago)", ("prop_address_full",), str.upper),),
    "LA": (("Property tax payer, Baton Rouge", ("taxpayer_addr_1",), str.upper),),
    "VA": (("Home owned, Norfolk (Virginia)", ("property_street_number", "property_street_name"), str.title),),
}
STATE = re.compile(r",\s*([A-Z]{2})\b(?:\s+\d{5}(?:-\d{4})?)?\s*$")
STREET_TYPES = {"street", "st", "avenue", "ave", "road", "rd", "drive", "dr", "boulevard", "blvd", "lane", "ln", "court", "ct", "place",
                "pl", "way", "terrace", "ter", "parkway", "pkwy"}


async def _owners(ctx: Context, address: str) -> list[tuple]:
    """[(owner, address, title, year, link)] in the state's open property tables."""
    from panoptes.sources.homes import BOROUGHS, TABLES, joined
    m = STATE.search(address)
    spot = street_of(address)
    if not m or not spot or m[1] not in OWNERS:
        return []
    words = [w for w in spot[0].split()]
    core = " ".join(words[:-1] if len(words) > 1 and words[-1] in STREET_TYPES else words)
    number = spot[1].upper()
    town = plain(address.split(",")[1]).strip() if address.count(",") >= 2 else ""
    out = []
    for title, columns, case in OWNERS[m[1]]:
        table = next(t for t in TABLES if t.title == title)
        text = case(core).replace("'", "''")
        where = (f"{columns[0]} = '{number}' AND {columns[1]} like '{text}%'" if len(columns) == 2
                 else f"{columns[0]} like '{number} {text}%'")
        params = {"$where": where, "$limit": 100, **({"$order": f"{table.latest} DESC"} if table.latest else {})}
        r = await patient_get(ctx, f"https://{table.site}/resource/{table.id}.json", params=params, headers=API_HEADERS, timeout=45)
        if r.status_code != 200:
            raise ValueError(f"{table.site} answered {r.status_code}")
        for row in r.json():
            if "borough" in row:
                row["borough"] = BOROUGHS.get(row["borough"], row["borough"])
            place = joined(row, table.address)
            if town and town not in plain(place) and not ("borough" in row and town in ("new york", "new york city")):
                continue
            owner = " ".join(str(row.get(c) or "").strip() for c in table.name).strip()
            out.append((owner.title() if owner.isupper() else owner, place, title, str(row.get(table.date) or "")[:10], f"https://{table.site}/d/{table.id}"))
    return list({(o[0], o[1]): o for o in reversed(out)}.values())


# ---- what the homes there were sold for

BUILDINGS = {"D": "detached house", "S": "semi-detached house", "T": "terraced house", "F": "flat", "O": "other property"}


async def _sales(ctx: Context, address: str, cc: str) -> list[tuple]:
    """[(address, remark, date, link)] of registered sales, newest first: Iceland's purchase register, England and Wales' price
    paid data."""
    spot = street_of(address)
    if not spot:
        return []
    post, town = _town(address)
    if cc == "IS":
        from panoptes import bulk
        rows = await bulk.home_sales(ctx, int(re.match(r"\d+", spot[1])[0]), post if len(post) == 3 else "")
        out = []
        for r in rows:
            if not same_address(f"{r['address']}, {r['post']} {r['town']}", address):
                continue
            size = f"{float(r['size'].replace(',', '.')):g} m²" if re.fullmatch(r"[\d.,]+", r["size"] or "") else ""
            remark = " · ".join(x for x in (f"sold for {r['price'] / 1e6:g} million ISK", f"flat {r['flat']}" if r["flat"] else "", size,
                                            f"{r['rooms']} room{'s' if r['rooms'] != '1' else ''}" if r["rooms"] else "", f"built {r['built']}" if r["built"] else "",
                                            r["usable"]) if x)
            out.append((f"{r['address']}, {r['post']} {r['town']}", remark, r["sold"], "https://fasteignaskra.is/gogn/grunngogn-til-nidurhals/"))
        return out
    import csv
    code = re.search(r"\b[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}\b", address.upper())
    params = {"paon": spot[1].upper(), "street": spot[0], "limit": 100}
    if code:
        params["postcode"] = code[0]
    elif address.count(","):
        params["town"] = re.sub(r"\d\S*", "", address.split(",")[1]).strip()
    else:
        return []
    r = await patient_get(ctx, "https://landregistry.data.gov.uk/app/ppd/ppd_data.csv", params=params, timeout=40)
    r.raise_for_status()
    out = []
    for c in csv.reader(r.text.splitlines()):
        if len(c) < 16 or plain(c[9]) != spot[0] or c[8].lower() != spot[1]:        # the search also finds 'Twyford Abbey Road'
            continue
        remark = " · ".join(x for x in (f"sold for £{int(c[1]):,}", f"flat {c[7]}" if c[7] else "", BUILDINGS.get(c[4], ""),
                                        "new" if c[5] == "Y" else "") if x)
        out.append((", ".join(x.title() for x in (f"{c[8]} {c[9]}", c[11]) if x) + f" {c[3]}", remark, c[2], c[15]))
    return sorted(out, key=lambda x: x[2], reverse=True)


def kin_in(cc: str | None, subject: str, other: str) -> str | None:
    """What the names suggest. Only in Iceland does '-son' name a parent: two Johanssons in Sweden share a surname."""
    if cc == "IS":
        return kinship(subject, other)
    same = plain(subject).split()[-1:] == plain(other).split()[-1:] and plain(subject) != plain(other)
    return "possibly a relative (same surname)" if same else None


class AtAddressSource(Source):
    name = "at-address"
    kinds = ("location", "name")
    stage = "late"
    slow = True
    description = ("Who and what is at an address: the people directories list there (Iceland, Sweden, Norway, Switzerland), "
                   "companies registered there (Iceland, Norway, Britain, France, Czechia) and owners in American open data. A person's "
                   "found addresses are turned around the same way")

    async def search(self, entity: Entity, ctx: Context):
        if entity.kind == "location":
            address = _without_country(entity.value)
            if street_of(address):
                async for f in self._at(ctx, entity, address, country_at(entity.value), 0.9, None):
                    yield f
            return
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        seen: list[str] = []
        home = ctx.knowledge.country_code() if ctx.knowledge else None
        from panoptes.knowledge import relatives
        # a relative's findings are scored as another person's, so theirs are read from a lower mark
        least = 0.25 if ctx.report and str(entity) in relatives(ctx.report) else 0.4
        places = [f for f in findings_for(ctx, entity) if f.category in ("location", "address") and f.confidence >= least
                  and street_of(f.value) and re.search(r",\s*\S", f.value)]
        for f in sorted(places, key=lambda f: -f.confidence):
            if len(seen) >= MOST:
                break
            address = _without_country(f.value)
            if any(same_address(address, x) for x in seen):
                continue
            seen.append(address)
            async for found in self._at(ctx, entity, address, country_at(f.value, home), f.confidence, f):
                yield found

    async def _at(self, ctx: Context, e: Entity, address: str, cc: str | None, sure: float, why: Finding | None):
        readers = [self._owned] if cc == "US" else [self._people, self._companies, *([self._sold] if cc in ("IS", "GB") else [])]
        for fut in asyncio.as_completed([read(ctx, e, address, cc, sure, why) for read in readers]):
            try:
                found = await fut
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
                ctx.log(f"{self.name}: part of the search at {address} failed ({type(exc).__name__})", "warning")
                ctx.partial.add((self.name, str(e)))
                continue
            for f in found:
                yield f

    async def _people(self, ctx, e, address, cc, sure, why) -> list[Finding]:
        from panoptes import browser
        if cc != "IS" and cc not in READERS:
            return []
        b = await browser.get(ctx) if browser.available(ctx.config) else None
        street, (_, town) = address.split(",")[0].strip(), _town(address)
        street = re.sub(r"\s+(?:lgh|apt|leil\.?)\s+\w+$", "", street, flags=re.I)
        people: dict[str, tuple] = {}              # name -> (site, link, line, born, phones)
        shops: dict[str, tuple] = {}
        if cc == "IS":
            people, shops = await self._iceland(ctx, b, address)
        else:
            async for site, found in look_up(ctx, b, cc, f"{street} {town}".strip(), "a"):
                for x in found:
                    if same_address(x.address, address):
                        people.setdefault(plain(x.name), (x.name, site, x.url, x.line(), x.born))
        return self._told(e, address, cc, sure, why, people, shops)

    async def _iceland(self, ctx, b, address):
        from panoptes.sources.whitepages import DIRECTORIES, WhitePagesSource
        people, shops = {}, {}
        if b is None:
            return people, shops
        site, template = DIRECTORIES["IS"][0][:2]
        for name, url, lines, business in await WhitePagesSource.listed_at(ctx, b, template, address):
            (shops if business else people).setdefault(plain(name), (name, site, url, " · ".join(dict.fromkeys(lines)), ""))
        return people, shops

    def _told(self, e, address, cc, sure, why, people, shops) -> list[Finding]:
        subject = e.value if e.kind == "name" else ""
        others = [p for k, p in people.items() if not subject or k != plain(subject)]
        crowd = len(others)
        out = []
        for name, site, url, line, born in others:
            kin = kin_in(cc, subject, name) if subject else None
            if not subject:
                title, conf = f"Listed at this address ({site})", 0.85
            else:
                title = f"Listed at the same address ({site})" + (f", {kin}" if kin else "")
                conf = ((0.6 if kin else 0.5) if crowd <= HOUSEHOLD else 0.45 if kin else 0.25) * min(1, sure + 0.25)
            data = {"address": address, "listed_name": name, "people_at_this_address": crowd, "country": COUNTRY_NAMES.get(cc, cc),
                    **({"kinship": kin} if kin else {}), **({"born": born} if born else {}),
                    **({"how": f"the address comes from {why.source}: {why.title}"} if why else {})}
            out.append(Finding("relationship", title, line if not subject else name, self.name, e, round(conf, 3), url, data=data))
        out += self._shops(e, address, sure, why, [(n, line, "", url) for n, _s, url, line, _b in shops.values()], "directory", crowd)
        return out

    async def _companies(self, ctx, e, address, cc, sure, why) -> list[Finding]:
        if cc not in COMPANIES:
            return []
        register, reader = COMPANIES[cc]
        found = await ctx.once(f"companies-at:{cc}:{plain(address)}", lambda: reader(ctx, address))
        return self._shops(e, address, sure, why, found, register)

    def _shops(self, e, address, sure, why, found, register, residents: int = 0) -> list[Finding]:
        """Companies at an address. A few at a person's home are likely theirs; a hundred is an office block."""
        out = []
        for name, where, remark, url in found:
            own = e.kind == "name"
            conf = 0.85 if not own else (0.45 if len(found) <= 3 and residents <= HOUSEHOLD else 0.2) * min(1, sure + 0.25)
            value = " · ".join(x for x in (name, where if name not in where else where.replace(name, "").strip(" ·"), remark) if x)
            out.append(Finding("company" if not own else "record", f"Company at {'the same' if own else 'this'} address ({register})", value,
                               self.name, e, round(conf, 3), url, data={
                                   "registered": name, "address": address, "companies_at_this_address": len(found),
                                   **({"how": f"the address comes from {why.source}: {why.title}",
                                       "note": "registered at an address the search found, not proof of a tie"} if why else {})}))
        return out

    async def _sold(self, ctx, e, address, cc, sure, why) -> list[Finding]:
        found = await ctx.once(f"sales-at:{plain(address)}", lambda: _sales(ctx, address, cc))
        conf = 0.9 if e.kind == "location" else round(0.5 * min(1, sure + 0.25), 3)
        shown = found if e.kind == "location" else found[:5]
        return [Finding("record", "Home sale at this address", " · ".join((place, remark, date)), self.name, e, conf, url,
                        data={"address": place, "date": date, "sales_at_this_address": len(found),
                              **({"how": f"the address comes from {why.source}: {why.title}"} if why else {})})
                for place, remark, date, url in shown]

    async def _owned(self, ctx, e, address, cc, sure, why) -> list[Finding]:
        out = []
        for owner, place, title, year, url in await ctx.once(f"owners-at:{plain(address)}", lambda: _owners(ctx, address)):
            if not owner or e.kind == "name" and plain(owner) == plain(e.value):
                continue
            kin = kin_in(cc, e.value, owner) if e.kind == "name" else None
            conf = 0.85 if e.kind == "location" else (0.5 if kin else 0.35) * min(1, sure + 0.25)
            out.append(Finding("relationship", ("Owner of this address" if e.kind == "location" else "Also owns or owned the address")
                               + (f", {kin}" if kin else ""), " · ".join(x for x in (owner, place, year) if x), self.name, e, round(conf, 3), url,
                               data={"listed_name": owner, "address": place, "register": title, "date": year, **({"kinship": kin} if kin else {})}))
        return out
