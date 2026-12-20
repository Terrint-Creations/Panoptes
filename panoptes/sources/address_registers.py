"""Public address and parcel identifiers. An address record is not evidence of occupancy."""
from __future__ import annotations

import re
from urllib.parse import urlencode

from panoptes.models import Finding
from panoptes.sources.base import Source
from panoptes.sources.iceland_open import WFS, city_rows, layer_url
from panoptes.sources.public_data import bits, collect, json_get, key, link

ROAD = re.compile(r"([^\W\d_][^\W\d_.'-]*(?:[ .-][^\W\d_]+)*)\s+([1-9]\d{0,4})([a-z]?)(?:[ ,]+(.*))?", re.I)
COUNTRY = re.compile(r"(?:,\s*|\s+)(Iceland|Ísland|Norway|Norge|France|Netherlands|Nederland|"
                     r"UK|United Kingdom|USA|United States)$", re.I)
CODES = {"iceland": "IS", "island": "IS", "norway": "NO", "norge": "NO", "france": "FR",
         "netherlands": "NL", "nederland": "NL", "uk": "GB", "united kingdom": "GB",
         "usa": "US", "united states": "US"}
POSTCODE = re.compile(r"[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}", re.I)


def country_query(value):
    text = " ".join(value.strip(", ").split())
    if m := COUNTRY.search(text):
        return CODES[key(m[1])], text[:m.start()]
    from panoptes.knowledge import country_of
    if cc := country_of(text):                # the town says which country: 'Galtalind 9, 201 Kópavogi'
        return cc, text
    if POSTCODE.fullmatch(text):
        return "GB", text
    if m := ROAD.fullmatch(text):
        if key(m[1]).endswith(("gata", "stigur", "vegur", "straeti", "braut", "gardur", "bakki")) or (
                "reykjavik" in key(m[4]).split()):
            return "IS", text
    return "", text


async def hms(ctx, layer, condition):
    params = dict(service="WFS", version="2.0.0", request="GetFeature", outputFormat="application/json",
                  srsName="EPSG:4326", typeNames="public:" + layer, cql_filter=condition)
    url = WFS + "?" + urlencode(params)
    result = await ctx.once(url, lambda: json_get(ctx, WFS, params))
    return result["features"], url


class IcelandLandSource(Source):
    name = "is-land"
    kinds = ("location", "parcel")
    description = ("Icelandic HMS address and parcel registers, registered and measured areas, "
                   "Reykjavík building districts and conservation records")

    async def search(self, entity, ctx):
        if entity.kind == "parcel":
            if not re.fullmatch(r"[1-9][0-9]{0,8}", entity.value):
                raise ValueError("Use the numeric Icelandic land number")
            land = int(entity.value)
            jobs = {"parcel": self._parcel(entity, ctx, land, .97),
                    "addresses": self._addresses(entity, ctx, land)}
            for layer in ("Hus/Husvernd", "Hus/Husflakar"):
                jobs[layer] = self._city(entity, ctx, layer, land, .95)
            async for f in collect(ctx, self.name, entity, jobs):
                yield f
            return
        cc, text = country_query(entity.value)
        m = ROAD.fullmatch(text)
        if cc != "IS" or not m:
            return
        street, number, suffix, locality = m.groups()
        # ROAD accepts only letters, spaces, dots and hyphens in the street field.
        # Directories write the street in the dative ('Laugavegi 40'), people often in the nominative ('Laugavegur 40').
        condition = f"(HEITI_NF ILIKE '{street}' OR HEITI_TGF ILIKE '{street}') AND HUSNR={int(number)}"
        postcode = re.search(r"\b\d{3}\b", locality or "")
        if postcode:
            condition += f" AND POSTNR={int(postcode[0])}"
        features, url = await hms(ctx, "Stadfangaskra", condition)
        matches = []
        for feature in features:
            p = feature["properties"]
            if key(street) not in (key(p.get("HEITI_NF")), key(p.get("HEITI_TGF"))) or str(p.get("HUSNR")) != number:
                continue
            if key(p.get("BOKST")) != key(suffix) or (postcode and str(p.get("POSTNR")) != postcode[0]):
                continue
            if "reykjavik" in key(locality).split() and p.get("SVFNR") != "0000":
                continue
            matches.append(feature)
        jobs = {}
        for feature in matches:
            p = feature["properties"]
            land = p.get("LANDNR")
            score = .95 if len(matches) == 1 and (postcode or "reykjavik" in key(locality).split()) else .6
            yield self._address(entity, feature, score, url)
            if isinstance(land, int) and land > 0 and land not in jobs:
                jobs[land] = self._parcel(entity, ctx, land, score)
                if p.get("SVFNR") == "0000":
                    for layer in ("Hus/Husvernd", "Hus/Husflakar"):
                        jobs[layer, land] = self._city(entity, ctx, layer, land, score)
        async for f in collect(ctx, self.name, entity, jobs):
            yield f

    def _address(self, e, feature, score, url):
        p = feature["properties"]
        land = p.get("LANDNR")
        number = p.get("HUSMERKING") or f"{p.get('HUSNR') or ''}{p.get('BOKST') or ''}"
        address = bits(f"{p['HEITI_NF']} {number}", p.get("POSTNR"))
        coords = (feature.get("geometry") or {}).get("coordinates") or []
        return Finding("geo", "HMS address (Iceland)", bits(address, f"Land {land}" if land else "",
                       f"Point {p['HNITNUM']}", ", ".join(map(str, coords[::-1]))), self.name, e, score, url,
                       data={"land": land, "point": p["HNITNUM"], "municipality": p.get("SVFNR"),
                             "postcode": p.get("POSTNR"), "coordinates_lon_lat": coords,
                             "note": "Address record only. Verify municipality and occupancy separately."})

    async def _addresses(self, e, ctx, land):
        features, url = await hms(ctx, "Stadfangaskra", f"LANDNR={land}")
        return [self._address(e, f, .95, url) for f in features if f["properties"].get("LANDNR") == land]

    async def _parcel(self, e, ctx, land, score):
        features, url = await hms(ctx, "Landeignaskra", f"LANDEIGN_NR={land}")
        out = []
        for feature in features:
            p = feature["properties"]
            if p.get("LANDEIGN_NR") != land:
                continue
            areas = [f"{label} {p[field]} m²" for label, field in (
                ("registered", "LANDEIGN_SKRAD_STAERD"), ("measured", "LANDEIGN_MAELD_STAERD"),
                ("part", "SKIKI_MAELD_STAERD")) if p.get(field) is not None]
            value = bits(f"Land {land}", p.get("LANDEIGN_GERD"), p.get("SKIKI_NR"), *areas, p.get("STADA_EIGN"))
            out.append(Finding("record", "HMS parcel (Iceland)", value, self.name, e, score, url, data=p))
        return out

    async def _city(self, e, ctx, path, land, score):
        heritage = path == "Hus/Husvernd"
        fields = ("HEIMILISFANG,HEITI,BYGG_AR,FLOKKUR_FRIDAD,SLOD,SKYRSLA" if heritage
                  else "STJORNSYSLUHVERFI,GRUNNSKOLAHVERFI")
        async def load():
            return [r async for r in city_rows(ctx, path, "TNRM,LANDNR,MHLNR," + fields, f"LANDNR={land}")]

        out = []
        for row in await ctx.once(f"{path}:{land}", load):
            if row["LANDNR"] != land:
                continue
            ref = layer_url(path) + "/query?" + urlencode({"objectIds": row["OBJECTID"], "outFields": "*", "f": "pjson"})
            year = row.get("BYGG_AR")
            school = row.get("GRUNNSKOLAHVERFI")
            title = "Conservation register" if heritage else "Building districts"
            value = bits(f"Land {land}", row.get("TNRM"), row.get("MHLNR"), row.get("HEIMILISFANG"),
                         row.get("HEITI"), f"built {int(year)}" if year else "", row.get("FLOKKUR_FRIDAD"),
                         row.get("STJORNSYSLUHVERFI"), f"school district {school}" if school else "")
            out.append(Finding("record", f"{title} (Reykjavík)", value, self.name, e, score,
                               link(row.get("SLOD")) or ref, data={**row, "register_url": ref}))
        return out


class AddressRegistersSource(Source):
    name = "address-registers"
    kinds = ("location",)
    description = ("National address and parcel references in Norway, France and the Netherlands, "
                   "UK postcode districts and US Census geographies. Include the country.")

    async def search(self, entity, ctx):
        cc, text = country_query(entity.value)
        if not re.search(r"\d", text):
            return
        if cc == "GB" and POSTCODE.fullmatch(text):
            url = "https://api.postcodes.io/postcodes/" + text.replace(" ", "").upper()
            p = (await json_get(ctx, url, {}))["result"]
            if key(p["postcode"]).replace(" ", "") == key(text).replace(" ", ""):
                yield Finding("geo", "Postcodes.io (UK)", bits(p["postcode"], p.get("admin_ward"),
                              p.get("admin_district"), p.get("parliamentary_constituency"), p.get("region"),
                              p.get("country")), self.name, entity, .95, url, data=p)
            return
        if cc == "NO":
            url = "https://ws.geonorge.no/adresser/v1/sok"
            params = {"sok": text.replace(",", " "), "treffPerSide": 100}
            data = await json_get(ctx, url, params)
            rows = data["adresser"]
            for i in range(1, (data["metadata"]["totaltAntallTreff"] + 99) // 100):
                rows.extend((await json_get(ctx, url, {**params, "side": i}))["adresser"])
            for p in rows:
                address = p["adressetekst"]
                if not address_match(text, address, p["poststed"], p["postnummer"], p["kommunenavn"]):
                    continue
                value = bits(address, p["postnummer"], p["poststed"], p["kommunenavn"],
                             f"{p['kommunenummer']}-{p['gardsnummer']}/{p['bruksnummer']}", p["adresseid"])
                yield Finding("geo", "Kartverket address and parcel (Norway)", value, self.name, entity,
                              .92 if len(rows) == 1 else .65, url + "?" + urlencode(params), data=p)
        elif cc == "FR":
            url = "https://data.geopf.fr/geocodage/search"
            params = {"q": text, "limit": 20, "index": "address"}
            for hit in (await json_get(ctx, url, params))["features"]:
                p = hit["properties"]
                if p.get("type") != "housenumber" or not address_match(text, p["name"], p["city"], p["postcode"]):
                    continue
                yield Finding("geo", "National address database (France)", bits(p["label"], p.get("district"),
                              p.get("banId") or p["id"]), self.name, entity, .9 if key(p["city"]) in key(text) else .6,
                              url + "?" + urlencode(params), data={**p, "geometry": hit.get("geometry")})
        elif cc == "NL":
            url = "https://api.pdok.nl/bzk/locatieserver/search/v3_1/free"
            params = {"q": text, "fq": "type:adres", "rows": 50}
            for p in (await json_get(ctx, url, params))["response"]["docs"]:
                address = f"{p.get('straatnaam')} {p.get('huis_nlt')}"
                if not address_match(text, address, p.get("woonplaatsnaam", ""), p.get("postcode", "")):
                    continue
                yield Finding("geo", "BAG address and parcels (Netherlands)", bits(p["weergavenaam"],
                              p.get("nummeraanduiding_id"), *(p.get("gekoppeld_perceel") or [])),
                              self.name, entity, .9 if p.get("woonplaatsnaam") and key(p["woonplaatsnaam"]) in key(text) else .6,
                              url + "?" + urlencode(params), data=p)
        elif cc == "US":
            url = "https://geocoding.geo.census.gov/geocoder/geographies/onelineaddress"
            params = dict(address=text, benchmark="Public_AR_Current", vintage="Current_Current", format="json")
            for p in (await json_get(ctx, url, params))["result"]["addressMatches"]:
                if key(p["matchedAddress"]).split()[:1] != key(text).split()[:1]:
                    continue
                areas = [row["NAME"] for rows in p["geographies"].values() for row in rows if row.get("NAME")]
                yield Finding("geo", "US Census address range", bits(p["matchedAddress"], *areas), self.name,
                              entity, .65, url + "?" + urlencode(params),
                              data={**p, "note": "Interpolated street range. Building existence is unverified."})


def address_match(query, address, town, postcode, municipality=""):
    """Require the complete house number, including letters, and any supplied locality."""
    for place in (town, municipality, ""):
        for code in (postcode, ""):
            if key(query) == key(f"{address} {code} {place}"):
                return True
    return False
