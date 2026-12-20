"""Public Icelandic registers. Search shared directories locally, once per investigation."""
from __future__ import annotations

import asyncio
import html
import re
import time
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


class RaceResultsSource(Source):
    name = "is-races"
    kinds = ("name",)
    stage = "enrich"
    slow = True
    description = ("Results of most running, cycling and skiing races in Iceland since 2014 (timataka.net), by name: birth year, club "
                   "or home town, where and when")

    async def search(self, entity, ctx):
        from panoptes.bulk import RaceIndex, fill_races
        from panoptes.names import icelandic, listed_forms, other_middle
        cc = ctx.knowledge.country_code() if ctx.knowledge else None
        if len(entity.value.split()) < 2 or not (cc == "IS" or icelandic(entity.value, cc)):
            return
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        index = RaceIndex()
        try:
            covered, stale = index.coverage(), time.time() - index.listed() > 24 * 3600
        finally:
            index.close()
        if covered < 0.98 or stale:
            if covered < 0.98:
                ctx.log("is-races: reading Iceland's race results onto this computer, so runners can be found by name (once, a few "
                        "minutes)", "info")
            async with ctx.lock("race results"):
                covered = await fill_races(ctx, progress=lambda i, n: (ctx.touch(), ctx.progress(self.name, entity, i, n)))
        index = RaceIndex()
        people, seen = {}, set()
        try:
            for form, missing in listed_forms(entity.value):
                for r in index.named(form):
                    if same_one(r["name"], form) and not other_middle(entity.value, r["name"]) and (r["url"], r["race"], r["name"]) not in seen:
                        seen.add((r["url"], r["race"], r["name"]))
                        people.setdefault((r["born"], missing), []).append(r)
        finally:
            index.close()
        for (born, missing), races in people.items():          # one birth year, one person
            whole = not missing and max(len(r["name"].split()) for r in races) == len(entity.value.split()) > 2
            conf = 0.35 if missing else 0.65 if whole else 0.5
            if len({b for b, _ in people if b}) > 2:
                conf = min(conf, 0.4)                          # several namesakes run
            clubs = list(dict.fromkeys(r["club"] for r in races if len(r["club"]) > 1))
            note = "name match" + (f", {missing}" if missing else "")
            last, first = races[0], races[-1]
            yield Finding("record", "Race results (Iceland)", bits(
                last["name"], f"born {born}" if born else "", ", ".join(clubs[:4]),
                f"{len(races)} races, {first['held'][:4]} to {last['held'][:4]}" if len(races) > 1 else f"{last['event']}, {last['held']}"),
                self.name, entity, conf, last["url"] + "/", data={
                    "note": note, "races": "; ".join(bits(r["held"], r["event"], r["race"], r["time"], f"place {r['place']}" if r["place"] else "")
                                                     for r in races[:25])})
            if born:
                yield Finding("profile", "Birth year (Icelandic race results)", born, self.name, entity,
                              conf if len({b for b, _ in people if b}) == 1 else min(conf, 0.35), last["url"] + "/", data={"note": note})
        if 0 < covered < 0.98:
            ctx.log(f"is-races: {covered:.0%} of the race results read so far; the next search continues", "info")


RIGHTS = "https://api.hugverk.is/umbraco/api/search/"
# what -> (who can be looked up and the question that finds them, the search, the field it takes, title, page to look at)
RIGHTS_BY = {
    "trademark": ("searchtrademarkowner", "searchtrademarks", "owner", "Trademark owner (Iceland)", "https://www.hugverk.is/leit/vorumerki/"),
    "patent owner": ("searchpatentowner", "searchpatents", "owner", "Patent owner (Iceland)", "https://www.hugverk.is/leit/einkaleyfi/"),
    "inventor": ("searchpatentinventor", "searchpatents", "inventor", "Inventor (Icelandic patent)", "https://www.hugverk.is/leit/einkaleyfi/"),
    "design": ("searchdesignowner", "searchdesign", "owner", "Design owner (Iceland)", "https://www.hugverk.is/leit/honnun/"),
}


class IntellectualPropertySource(Source):
    name = "is-intellectual-property"
    kinds = ("name", "company")
    stage = "enrich"
    description = ("Iceland's trademark, patent and design register (Hugverkastofan): marks and patents by owner or inventor, with the "
                   "owner's birth date where the register holds it")

    async def search(self, entity, ctx):
        if elsewhere(ctx, "IS") or (entity.kind == "name" and len(entity.value.split()) < 2):
            return
        jobs = {k: self._read(entity, ctx, *v) for k, v in RIGHTS_BY.items() if entity.kind == "name" or k != "inventor"}
        async for f in collect(ctx, self.name, entity, jobs):
            yield f

    async def _read(self, e, ctx, who, search, field, title, page):
        r = await patient_get(ctx, RIGHTS + who, params={"name": e.value}, timeout=25)
        r.raise_for_status()
        fits = (lambda x: same_one(turned(x), e.value)) if e.kind == "name" else (lambda x: _company(x) == _company(e.value))
        names = [x for x in r.json() if isinstance(x, str) and fits(x)][:8]
        out = []
        for name in names:
            r = await ctx.post(RIGHTS + search, json={"page": 1, "textfield": "", field: [name]}, timeout=25)
            r.raise_for_status()
            for x in [y.get("document") or {} for y in r.json().get("results") or []][:25]:
                number = x.get("identifier") or x.get("applicationNumber") or x.get("hid") or ""
                what = x.get("titleUnchanged") or x.get("title") or x.get("titleIsl") or x.get("specificationText") or x.get("type") or ""
                owners = [o for o in x.get("owner") or [] if isinstance(o, dict)]
                filed = (x.get("applicationDate") or "")[:10]
                out.append(Finding("record", title, bits(what, number, f"filed {filed}" if filed > "0001" else "", x.get("detailStatus") or ""),
                                   self.name, e, 0.8 if e.kind == "company" else 0.6, page + number, data={
                                       "owners": ", ".join(o.get("ownerName", "") for o in owners),
                                       "note": f"registered to {name}" if field == "owner" else f"inventor: {name}"}))
                if e.kind != "name" or field != "owner":
                    continue
                for o in owners:                               # the register stores the owner's ID number, which holds the birth date
                    if same_one(turned(o.get("ownerName", "")), e.value):
                        from panoptes.sources.idnumbers import readings
                        born = next((n["born"] for n in readings(o.get("ownerSsn") or "") if n["type"] == "kennitala"), None)
                        if born:
                            out.append(Finding("profile", "Born (Icelandic trademark register)", born, self.name, e, 0.6, page + number,
                                               data={"note": "name match"}))
        if len({f.value for f in out if f.title.startswith("Born")}) > 1:      # namesakes own marks too
            for f in out:
                f.confidence = min(f.confidence, 0.35)
        return out


def turned(name: str) -> str:
    """'PRÓFSSON, Dæmi' the way people write it."""
    last, comma, first = name.partition(",")
    return f"{first.strip()} {last.strip()}".title() if comma and first.strip() else name
