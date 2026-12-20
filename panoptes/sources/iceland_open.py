"""Public Icelandic registers. Search shared directories locally, once per investigation."""
from __future__ import annotations

import asyncio
import html
import re
from urllib.parse import urlencode, urlsplit

from panoptes.models import Finding
from panoptes.sources.base import Source, elsewhere, patient_get
from panoptes.sources.public_data import bits, collect, index_rows, json_get, key, link
from panoptes.sources.registries import registered_in
from panoptes.sources.works import _fold, same_one

TOUR = "https://www.ferdamalastofa.is/"
LICENCES = {
    "Travel agency": "en/licences-legislation/valid-licences/list-of-travel-agencies-1",
    "Day tour": "en/licences-legislation/valid-licences/list-of-day-tour-providers",
    "Cancelled travel agency": "is/leyfi/nidurfelld-leyfi/nidurfelld-leyfi",
    "Cancelled day tour": "is/leyfi/nidurfelld-leyfi/nidurfelld-leyfi-ferdasala-dagsferda",
}
CITY = "https://lukrgatt.reykjavik.is/server/rest/services/OpinGogn"
# Layer, searchable fields, additional columns. Do not request large geometry blobs.
LAYERS = {
    "Institution": ("Hus/Stofnanir", "HEITI,HEIMILISFANG", "VEFSLOD"),
    "Sports facility": ("Hus/Ithrottamannvirki_punktar", "HEITI,HEIMILISFANG", "PÓSTNÚMER"),
    "Named building": ("Hus/Husheiti", "TEXTSTRING", ""),
    "Public art": ("Thjonusta/Listaverk", "NAFN", "HOFUNDUR,VEFSLOD"),
    "Public garden": ("Thjonusta/Almenningsgardar", "HEITI", "SLOD"),
    "Heritage site": ("Minjar/Minjar", "SERHEITI,JORD_LOD", "BSS_NUMER,HLEKKUR,TEGUND,HLUTVERK"),
}
WFS = "https://gis.fasteignaskra.is/geoserver/wfs"


def _company(value):
    return re.sub(r" (?:ehf|hf|sf|slf|ohf)$", "", key(value))


def table_rows(text):
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", text, re.I | re.S):
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row, re.I | re.S)
        if cells:
            yield cells, [" ".join(html.unescape(re.sub("<[^>]+>", " ", cell)).split()) for cell in cells]


def first_name(name):
    # Use exactly the same spelling rules as same_one before checking middle names.
    return _fold(name).partition(" ")[0]


def _licences(text, cancelled):
    rows = []
    for cells, values in table_rows(text):
        if len(cells) != (6 if cancelled else 7):
            continue
        if cancelled:
            name, alias, _, reason, date, number = values
            address = website = ""
        else:
            number, _, name, alias, street, town, date = values
            reason = ""
            address = ", ".join(v for v in (street, town) if v)
            m = re.search(r"""href=["'](https?://[^"']+)""", cells[2], re.I)
            website = html.unescape(m[1]) if m else ""
        if not name or not re.search(r"\d", date):
            continue
        date = re.sub(r"^(\d\d)\.(\d\d)\.(\d{4})$", r"\3-\2-\1", date)
        rows.append(dict(holder=name, alias=alias, licence=number, date=date, reason=reason,
                         listed_address=address, website=website))
    if not rows:
        raise ValueError("Unrecognised licence table")

    def terms(row):
        if row["licence"]:
            yield ("licence", row["licence"].casefold())
        yield ("name", first_name(row["holder"]))
        yield ("company", _company(row["holder"]))
        for alias in re.split(r"[,;/|]", row["alias"]):
            if alias.strip():
                yield ("company", _company(alias))
        if row["website"]:
            try:
                yield ("domain", (urlsplit(row["website"]).hostname or "").removeprefix("www."))
            except ValueError:
                pass
    return index_rows(rows, terms)


class TourismSource(Source):
    name = "is-tourism"
    description = "Icelandic Tourist Board travel agency and day tour licences, trade names and cancellations"
    kinds = ("company", "domain", "name", "licence")
    country = "IS"
    stage = "enrich"

    async def search(self, entity, ctx):
        if entity.kind == "licence" and entity.value.upper().startswith(("IS.", "IS-")):
            return
        if entity.kind == "name" and elsewhere(ctx, "IS"):
            return
        if entity.kind == "domain" and not entity.value.lower().endswith(".is") and elsewhere(ctx, "IS"):
            return
        if entity.kind == "company" and registered_in(entity.value) not in (None, "IS"):
            return
        jobs = {label: self._read(entity, ctx, label, TOUR + path) for label, path in LICENCES.items()
                if entity.kind != "domain" or not label.startswith("Cancelled")}
        async for f in collect(ctx, self.name, entity, jobs):
            yield f

    async def _read(self, e, ctx, label, url):
        cancelled = label.startswith("Cancelled")

        async def load():
            r = await patient_get(ctx, url, timeout=25)
            r.raise_for_status()
            return await asyncio.to_thread(_licences, r.text, cancelled)

        index = await ctx.once(url, load)
        out = []
        if e.kind == "licence":
            query = e.value.casefold()
        elif e.kind == "domain":
            query = e.value.lower().removeprefix("www.")
        else:
            query = first_name(e.value) if e.kind == "name" else _company(e.value)
        for row in index.get((e.kind, query), ()):
            holder = row["holder"]
            if e.kind == "licence":
                match, score = "licence number", .95
            elif e.kind == "domain":
                match, score = "listed website", .85
            elif e.kind == "name":
                if registered_in(holder) or not same_one(holder, e.value):
                    continue
                match, score = "name only", .48
            elif query and query == _company(holder):
                match, score = "registered name", .9 if key(holder) == key(e.value) else .75
            elif query and query in {_company(a) for a in re.split(r"[,;/|]", row["alias"])}:
                match, score = "trade name", .65
            else:
                continue
            value = bits(holder, row["alias"], row["licence"], row["date"], row["reason"],
                         row["listed_address"], row["website"])
            out.append(Finding("record", f"{label} licence (Iceland)", value, self.name, e, score, url,
                               data={**row, "match": match, "status": "cancelled" if cancelled else "listed as valid"}))
        return out


TRANSPORT = {
    "Air operator": "handhafar-flugrekendaskirteina",
    "Approved flight training organisation": "samthykkt-thjalfunarfyrirtaeki-ato",
    "Declared flight training organisation": "en/declared-training-organisation-dto",
    "Driving school": "oekuskolar-listi",
}


def _transport(text, label):
    rows = []
    for cells, values in table_rows(text):
        if label == "Air operator" and len(values) == 5 and re.fullmatch(r"IS-\d+", values[0]):
            number, name, operations, address, phone = values
            value = bits(name, number, operations, address, phone)
        elif label == "Driving school" and len(values) == 2 and "." in values[1]:
            name, website = values
            number = ""
            value = bits(name, website)
        elif len(values) == 2 and re.fullmatch(r"IS\.(?:ATO|DTO)-\d+", values[1]):
            name, number = values
            value = bits(name, number)
        else:
            continue
        aliases = re.split(r"\s*(?:\(|/|\bDba:)\s*", name.strip(")"), flags=re.I)
        sites = re.findall(r"""href=["'](https?://[^"']+)""", " ".join(cells), re.I)
        if label == "Driving school" and not sites:
            sites = ["https://" + website]
        rows.append((aliases, number, value, sites))
    if not rows:
        raise ValueError("Unrecognised transport directory")
    return rows


class TransportSource(Source):
    name = "is-transport"
    kinds = ("company", "domain", "licence")
    country = "IS"
    description = "Icelandic air operator certificates, approved and declared flight training organisations and driving schools"

    async def search(self, entity, ctx):
        if entity.kind == "domain" and not entity.value.lower().endswith(".is") and elsewhere(ctx, "IS"):
            return
        if entity.kind == "company" and registered_in(entity.value) not in (None, "IS"):
            return
        jobs = {label: self._read(entity, ctx, label, "https://island.is/" + path) for label, path in TRANSPORT.items()
                if entity.kind != "licence" or (entity.value.upper().startswith(("IS.", "IS-")) and label != "Driving school")}
        async for f in collect(ctx, self.name, entity, jobs):
            yield f

    async def _read(self, e, ctx, label, url):
        async def load():
            r = await patient_get(ctx, url, timeout=25)
            r.raise_for_status()
            return await asyncio.to_thread(_transport, r.text, label)
        out = []
        for names, number, value, sites in await ctx.once(url, load):
            if e.kind == "licence":
                if not number or number.casefold() != e.value.casefold():
                    continue
            elif e.kind == "domain":
                host = e.value.lower().removeprefix("www.")
                if not any((urlsplit(s).hostname or "").removeprefix("www.") == host for s in sites):
                    continue
            elif not _company(e.value) or _company(e.value) not in {_company(n) for n in names}:
                continue
            out.append(Finding("record", label + " (Iceland)", value, self.name, e,
                               .95 if e.kind == "licence" else .9 if key(e.value) == key(names[0]) else .72, url,
                               data={"registered_operator": names[0], "certificate": number, "websites": sites}))
        return out


def _race(text):
    rows = []
    for _, cells in table_rows(text):
        if len(cells) != 8:
            continue
        place, elapsed, _, bib, runner, year, _, _ = cells
        if runner and bib.isdigit() and re.fullmatch(r"\d{4}", year):
            rows.append((runner, place, elapsed, bib, year))
    if not rows:
        raise ValueError("Unrecognised race results")
    return index_rows(rows, lambda row: [first_name(row[0])])


class ReykjavikRaceSource(Source):
    name = "reykjavik-races"
    kinds = ("name",)
    stage = "enrich"
    description = "Published provisional Reykjavík Marathon, half marathon and 10 km results, matched by name"

    async def search(self, entity, ctx):
        if len(entity.value.split()) < 2 or elsewhere(ctx, "IS"):
            return
        jobs = {label: self._read(entity, ctx, label, f"https://results.marathon.is/{km}km_en.php")
                for label, km in (("Marathon", 42), ("Half marathon", 21), ("10 km", 10))}
        async for f in collect(ctx, self.name, entity, jobs):
            yield f

    async def _read(self, e, ctx, label, url):
        async def load():
            r = await patient_get(ctx, url, timeout=25)
            r.raise_for_status()
            return await asyncio.to_thread(_race, r.text)
        index = await ctx.once(url, load)
        out = []
        for runner, place, elapsed, bib, year in index.get(first_name(e.value), ()):
            if same_one(runner, e.value):
                value = bits(runner, f"bib {bib}", f"place {place}" if place else "", elapsed, f"listed year of birth {year}")
                out.append(Finding("record", f"{label} (Reykjavík, provisional)", value, self.name, e, .45, url,
                                   data={"runner": runner, "bib": bib, "time": elapsed, "rank": place,
                                         "note": "Name match only. The page does not specify a race year or residence."}))
        return out


def layer_url(path):
    return CITY + path + "/MapServer/" + ("1" if path == "Hus/Husheiti" else "0")


async def city_rows(ctx, path, fields, where="1=1"):
    url = layer_url(path) + "/query"
    params = dict(where=where, outFields="OBJECTID," + fields, f="json", returnGeometry="false",
                  orderByFields="OBJECTID", resultRecordCount=2000)
    seen = set()
    while True:
        result = await json_get(ctx, url, {**params, "resultOffset": len(seen)})
        start = len(seen)
        for feature in result["features"]:
            row = feature["attributes"]
            if row["OBJECTID"] not in seen:
                seen.add(row["OBJECTID"])
                yield row
        if not result.get("exceededTransferLimit"):
            break
        if len(seen) == start:
            raise ValueError("City catalogue returned the same page twice")


class ReykjavikSource(Source):
    name = "reykjavik-records"
    description = "Reykjavík institutions, sports facilities, building names, public art, parks and heritage records"
    kinds = ("location", "company", "name")
    country = "IS"
    stage = "enrich"

    async def search(self, entity, ctx):
        if elsewhere(ctx, "IS") and not re.search(r"reykjav[ií]k|iceland|ísland", entity.value, re.I):
            return
        query = key(re.sub(r"(?:[, ]+(?:\d{3} )?(?:reykjav[ií]k|iceland|ísland))+$", "", entity.value, flags=re.I))
        if len(query) < 3 or query in {"reykjavik", "iceland", "island"}:
            return
        jobs = {}
        for label in LAYERS:
            if entity.kind == "name" and label != "Public art":
                continue
            if entity.kind == "company" and label not in ("Institution", "Sports facility"):
                continue
            if re.search(r"\s\d+[a-z]?$", query) and label not in ("Institution", "Sports facility", "Heritage site"):
                continue
            jobs[label] = self._read(entity, ctx, label, query)
        async for f in collect(ctx, self.name, entity, jobs):
            yield f

    async def _read(self, e, ctx, label, query):
        path, names, extra = LAYERS[label]
        url = layer_url(path)

        async def load():
            rows = [r async for r in city_rows(ctx, path, ",".join(filter(None, [names, extra])))]
            index = await asyncio.to_thread(index_rows, rows, lambda r: (key(r.get(k)) for k in names.split(",")))
            return rows, index

        out = []
        rows, index = await ctx.once(url, load)
        for row in (rows if e.kind == "name" else index.get(query, ())):
            if e.kind == "name" and not same_one(row.get("HOFUNDUR") or "", e.value):
                continue
            ref = url + "/query?" + urlencode({"objectIds": row["OBJECTID"], "outFields": "*", "f": "pjson"})
            page = link(row.get("VEFSLOD") or row.get("SLOD") or row.get("HLEKKUR"))
            value = bits(*(row.get(k) for k in names.split(",")), row.get("HOFUNDUR"), row.get("PÓSTNÚMER"),
                         row.get("BSS_NUMER"), row.get("TEGUND"), row.get("HLUTVERK"))
            out.append(Finding("record", f"{label} (Reykjavík)", value, self.name, e,
                               .48 if e.kind == "name" else .85, page or ref, data={**row, "register_url": ref}))
        return out
