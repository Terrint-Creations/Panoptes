"""Flights and aircraft: where one is now, its latest flight, the route of a flight number, who owns the aircraft, and who
was aboard as far as that has been published.

Airlines' passenger lists aren't public anywhere. What is public: the registered owner and operator of an aircraft, and
the people named in published accounts of a flight (accidents and other well-known ones)."""
from __future__ import annotations

import asyncio
import csv
import datetime as dt
import io
import math
import re
import time

import httpx

from panoptes.config import CACHE_DIR
from panoptes.models import Entity, Finding
from panoptes.plates import FLIGHT, NAMED_FLIGHT, REGISTRATION
from panoptes.sources.base import API_HEADERS, Context, Source, patient_get

AIRPORTS = "https://davidmegginson.github.io/ourairports-data/airports.csv"
DB = "https://api.adsbdb.com/v0"
OPENSKY = "https://opensky-network.org/api"
WIKI = "https://en.wikipedia.org/w/api.php"
ABOARD = re.compile(r"passenger|crew|victim|occupant|aboard|on board|casualt|fatalit|notable|hijack|people", re.I)
ORGANISATION = re.compile(r"\b(llc|inc|ltd|limited|corp|co|plc|dac|gmbh|ehf|hf|ohf|slf|sf|ses|trust\w*|trustee|bank|lines?|air\w*|"
                          r"aviation|jets?|leasing|private|group|club|force|navy|army|company|partners|holdings?|services?)\b|"
                          r"félag|klúbb|flug|gæsl|skól", re.I)
ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, IndexError)
_airports: list[tuple] | None = None


async def _json(ctx: Context, url: str, **kw):
    r = await patient_get(ctx, url, headers=API_HEADERS, timeout=30, **kw)
    if r.status_code == 404:
        return {}
    r.raise_for_status()
    return r.json()


async def icelandic(ctx: Context, term: str) -> list[dict]:
    """Iceland's aircraft register, by registration or owner."""
    from panoptes.sources.vehicles import graphql
    d = await graphql(ctx, "query($i:AircraftRegistryAllAircraftsInput!){aircraftRegistryAllAircrafts(input:$i){totalCount "
                      "aircrafts{identifiers type serialNumber productionYear operator{name address city} "
                      "owners{name address city postcode}}}}", {"i": {"pageNumber": 1, "pageSize": 100, "searchTerm": term}})
    return (d.get("aircraftRegistryAllAircrafts") or {}).get("aircrafts") or []


def read_airports(text: str) -> list[tuple]:
    rank = {"large_airport": 0, "medium_airport": 1, "small_airport": 2}
    return [(float(r["latitude_deg"]), float(r["longitude_deg"]), r["name"], r.get("iata_code") or r["ident"],
             r.get("municipality") or "", r.get("iso_country") or "", rank[r["type"]], r["ident"])
            for r in csv.DictReader(io.StringIO(text)) if r.get("type") in rank]


async def airports(ctx: Context) -> list[tuple]:
    """The world's airports (OurAirports, public domain), kept for three months."""
    global _airports
    async with ctx.lock("airports"):
        if _airports is None:
            f = CACHE_DIR / "airports.csv"
            if not f.exists() or time.time() - f.stat().st_mtime > 90 * 86400:
                try:
                    r = await ctx.get(AIRPORTS, headers=API_HEADERS, timeout=90)
                    if r.status_code == 200:
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_text(r.text, encoding="utf-8")
                except httpx.HTTPError:
                    pass
            if not f.exists():
                return []                          # positions are still given, only without the airport's name
            _airports = await asyncio.to_thread(read_airports, f.read_text(encoding="utf-8"))
    return _airports


def km(a: float, b: float, c: float, d: float) -> float:
    p, q = math.radians(a), math.radians(c)
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(d - b) / 2) ** 2
    return 12742 * math.asin(math.sqrt(min(1, h)))


def nearest(table: list[tuple], lat: float, lon: float, within: float = 15) -> str | None:
    """The airport at a point. A bigger one a little further away wins: small airfields surround large airports."""
    near = [(d + 4 * a[6], a) for a in table if abs(a[0] - lat) < 0.5 and abs(a[1] - lon) < 2
            and (d := km(lat, lon, a[0], a[1])) <= within]
    if not near:
        return None
    a = min(near)[1]
    town = f", {a[4]}" if a[4] and a[4].split()[0].lower() not in a[2].lower() else ""
    return f"{a[2]} ({a[3]}){town}, {a[5]}"


def utc(ts) -> str:
    return dt.datetime.fromtimestamp(float(ts), dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


class _Air(Source):
    def _v(self, e, title, value, url=None, conf=0.9, pivots=(), cat="vehicle", **data) -> Finding:
        return Finding(category=cat, title=title, value=str(value)[:700], url=url, source=self.name, target=e, confidence=conf,
                       pivots=list(pivots), data={k: v for k, v in data.items() if v not in (None, "", [], {})})

    async def _try(self, ctx: Context, what: str, job) -> list[Finding]:
        try:
            return await job or []
        except ERRORS as exc:
            ctx.log(f"{self.name}: {what} didn't answer ({exc.__class__.__name__})", "warning")
            return []

    async def _live(self, e: Entity, ctx: Context, by: str, value: str) -> list[Finding]:
        """Position the aircraft itself reported in the last minute, from two networks of volunteers' receivers."""
        failed = None
        for site, url in (("adsb.lol", f"https://api.adsb.lol/v2/{by}/{value}"),
                          ("adsb.fi", f"https://opendata.adsb.fi/api/v2/{'registration' if by == 'reg' else by}/{value}")):
            try:
                rows = [a for a in (await _json(ctx, url)).get("ac") or [] if a.get("lat") is not None]
            except ERRORS as exc:
                failed = exc
                continue
            if rows:
                table = await airports(ctx)
                return [self._position(e, a, table, site) for a in rows]
        if failed:
            raise failed
        return []

    def _position(self, e: Entity, a: dict, table: list[tuple], site: str) -> Finding:
        cs, reg, height = (a.get("flight") or "").strip(), a.get("r"), a.get("alt_baro")
        ground, number = height == "ground", isinstance(height, (int, float))
        at = nearest(table, a["lat"], a["lon"]) if ground or (number and height < 3000) else None
        piv = [Entity("aircraft", reg)] if reg and e.kind == "flight" else []
        piv += [Entity("flight", cs)] if FLIGHT.match(cs) and e.kind == "aircraft" else []
        value = " · ".join(x for x in (
            " ".join(x for x in (cs, f"({reg})" if reg and reg != cs else "") if x),
            "on the ground" if ground else f"{height:,} ft" if number else "", f"at {at}" if at else "",
            f"{a['gs']:.0f} knots, heading {a.get('track') or 0:.0f}°" if a.get("gs") and not ground else "",
            f"{a['lat']:.4f}, {a['lon']:.4f}", utc(time.time() - float(a.get("seen_pos") or 0))) if x)
        return self._v(e, "Where it is now", value, f"https://globe.adsb.lol/?icao={a.get('hex')}", 0.95, piv, lat=a["lat"],
                       lon=a["lon"], squawk=a.get("squawk"), aircraft_type=a.get("desc") or a.get("t"), mode_s=a.get("hex"),
                       emergency=a.get("emergency") if a.get("emergency") != "none" else None, positions_from=site)

    async def _track(self, e: Entity, ctx: Context, hexid: str) -> list[Finding]:
        """The latest flight: where it took off, and where it landed or is heading."""
        d = await _json(ctx, f"{OPENSKY}/tracks/all", params={"icao24": hexid.lower(), "time": 0})
        path = [p for p in d.get("path") or [] if p[1] is not None and p[2] is not None]
        if len(path) < 2:
            return []
        table, last = await airports(ctx), path[-1]
        low = lambda p: bool(p[5]) or (p[3] or 0) < 1500
        start = nearest(table, path[0][1], path[0][2]) if low(path[0]) or (len(path) > 2 and low(path[2])) else None
        end = nearest(table, last[1], last[2]) if low(last) else None
        cs = (d.get("callsign") or "").strip()
        piv = [Entity("flight", cs)] if FLIGHT.match(cs) and e.kind == "aircraft" else []
        every = max(1, len(path) // 25)
        return [self._v(e, "Latest flight", " · ".join(x for x in (
            cs, f"from {start}" if start else f"first seen at {path[0][1]:.3f}, {path[0][2]:.3f}", utc(path[0][0]),
            f"to {end}" if end else f"last seen at {last[1]:.3f}, {last[2]:.3f}", utc(last[0])) if x),
            f"https://globe.adsb.lol/?icao={hexid.lower()}", 0.9, piv, callsign=cs, lat=last[1], lon=last[2],
            path=[f"{utc(p[0])[11:16]} {p[1]:.2f}, {p[2]:.2f} at {int((p[3] or 0) * 3.281):,} ft" for p in path[::every]])]


class AircraftSource(_Air):
    name = "aircraft"
    kinds = ("aircraft",)
    description = ("An aircraft by registration (TF-ICE, N628TS) or Mode S code: type, registered owner and operator (with "
                   "address in Iceland), picture, where it is now, its latest flight from airport to airport, and a month of "
                   "flights with a free OpenSky login")

    async def search(self, entity: Entity, ctx: Context):
        v = entity.value.upper().strip()
        is_hex = bool(re.fullmatch(r"[0-9A-F]{6}", v)) and not REGISTRATION.match(v)
        about = {}
        try:
            about = ((await _json(ctx, f"{DB}/aircraft/{v}")).get("response") or {})
            about = about.get("aircraft") or {} if isinstance(about, dict) else {}
        except ERRORS:
            ctx.log("aircraft: adsbdb.com didn't answer", "warning")
        hexid, reg = about.get("mode_s") or (v if is_hex else ""), about.get("registration") or ("" if is_hex else v)
        if not about:
            try:
                if not hexid:
                    r = await patient_get(ctx, "https://hexdb.io/reg-hex", params={"reg": reg}, headers=API_HEADERS, timeout=20)
                    hexid = r.text.strip() if re.fullmatch(r"\s*[0-9A-Fa-f]{6}\s*", r.text) else ""
                h = await _json(ctx, f"https://hexdb.io/api/v1/aircraft/{hexid}") if hexid else {}
                if h.get("Registration"):
                    reg = h["Registration"]
                    about = {"manufacturer": h.get("Manufacturer"), "type": h.get("Type"), "registered_owner": h.get("RegisteredOwners")}
            except ERRORS:
                ctx.log("aircraft: hexdb.io didn't answer", "warning")
        if about:
            yield self._v(entity, "Aircraft", " · ".join(x for x in (
                reg, f"{about.get('manufacturer') or ''} {about.get('type') or ''}".strip(), about.get("registered_owner_country_name")) if x),
                f"https://globe.adsb.lol/?icao={hexid.lower()}" if hexid else None, 0.95, mode_s=hexid, type_code=about.get("icao_type"))
            who = about.get("registered_owner")
            if who:
                kind = "company" if ORGANISATION.search(who) or not 2 <= len(who.split()) <= 4 else "name"
                yield self._v(entity, "Registered owner or operator", who,
                              f"https://registry.faa.gov/AircraftInquiry/Search/NNumberResult?NNumberTxt={reg}" if re.match(r"N\d", reg) else None,
                              0.8, [Entity(kind, who)], cat="person" if kind == "name" else "company",
                              note="a trust or holding company often stands in for the person behind it" if reg.startswith("N") else None)
        jobs = {"live positions": self._live(entity, ctx, "hex" if hexid else "reg", hexid or reg)}
        if reg:
            jobs["planespotters.net"] = self._picture(entity, ctx, reg)
        if hexid:
            jobs["OpenSky"] = self._track(entity, ctx, hexid)
            if ctx.config.get("opensky_client_id") and ctx.config.get("opensky_client_secret"):
                jobs["OpenSky's history"] = self._history(entity, ctx, hexid)
        if reg.startswith("TF-"):
            jobs["Iceland's aircraft register"] = self._iceland(entity, ctx, reg)
        for i, fut in enumerate(asyncio.as_completed([self._try(ctx, k, j) for k, j in jobs.items()])):
            for f in await fut:
                yield f
            ctx.progress(self.name, entity, i + 1, len(jobs))

    async def _iceland(self, e, ctx, reg):
        out, url = [], "https://island.is/loftfaraskra"
        for a in await icelandic(ctx, reg):
            if a.get("identifiers") != reg:
                continue
            out.append(self._v(e, "Aircraft (Iceland's register)", " · ".join(str(x) for x in (
                reg, a.get("type"), a.get("productionYear")) if x), url, 0.97, serial_number=a.get("serialNumber")))
            people = [("Registered owner", o) for o in a.get("owners") or []] + [("Operator", a.get("operator") or {})]
            for title, o in people:
                name = (o.get("name") or "").strip()
                if not name:
                    continue
                person = bool(re.search(r"(son|dóttir|bur)$", name)) or (len(name.split()) > 1 and not ORGANISATION.search(name))
                out.append(self._v(e, title, name, url, 0.95, [Entity("name" if person else "company", name)],
                                   cat="person" if person else "company",
                                   address=", ".join(str(o[k]) for k in ("address", "postcode", "city") if o.get(k))))
        return out

    async def _picture(self, e, ctx, reg):
        d = await _json(ctx, f"https://api.planespotters.net/pub/photos/reg/{reg}")
        p = next(iter(d.get("photos") or []), {})
        src = (p.get("thumbnail_large") or p.get("thumbnail") or {}).get("src")
        return [self._v(e, "Picture of the aircraft", src, p.get("link"), 0.9, cat="image", photographer=p.get("photographer"),
                        note="from planespotters.net")] if src else []

    async def _history(self, e, ctx, hexid):
        r = await ctx.post("https://auth.opensky-network.org/auth/realms/opensky-network/protocol/openid-connect/token", timeout=30,
                           data={"grant_type": "client_credentials", "client_id": ctx.config.get("opensky_client_id"),
                                 "client_secret": ctx.config.get("opensky_client_secret")})
        token = r.json().get("access_token") if r.status_code == 200 else None
        if not token:
            ctx.log("aircraft: OpenSky didn't accept the client id and secret in Settings", "warning")
            return []
        names = {a[7]: f"{a[2]} ({a[3]})" for a in await airports(ctx)}
        now, out = int(time.time()), []
        for i in range(15):                               # a month, two days at a time (the most it gives per question)
            end = now - i * 2 * 86400
            r = await ctx.get(f"{OPENSKY}/flights/aircraft", timeout=40,
                              params={"icao24": hexid.lower(), "begin": end - 2 * 86400, "end": end},
                              headers={**API_HEADERS, "Authorization": f"Bearer {token}"})
            for x in r.json() if r.status_code == 200 else []:
                a, b = (names.get(x.get(k)) or x.get(k) or "unknown" for k in ("estDepartureAirport", "estArrivalAirport"))
                cs = (x.get("callsign") or "").strip()
                out.append(self._v(e, "Past flight", f"{utc(x['firstSeen'])} {a} → {b} {utc(x['lastSeen'])}" + (f" · {cs}" if cs else ""),
                                   None, 0.9, date=utc(x["firstSeen"])[:10], callsign=cs))
        return out


class FlightSource(_Air):
    name = "flight"
    kinds = ("flight",)
    description = ("A flight by number (FI615, ICE615) or name ('US Airways Flight 1549'): airline and route, where it is now "
                   "and which aircraft flies it, and - for flights that have been written about - what happened and the people "
                   "named as aboard. Airlines' passenger lists are not public")

    async def search(self, entity: Entity, ctx: Context):
        named = NAMED_FLIGHT.match(entity.value.strip())
        m = None if named else FLIGHT.match(entity.value.upper().replace(" ", ""))
        if not named and not m:
            ctx.log(f"flight: '{entity.value}' isn't a flight number (FI615, ICE615, US Airways Flight 1549)", "warning")
            return
        airline, number = (named.group(1), named.group(2)) if named else ("", m.group(2))
        if m:
            async for f in self._number(entity, ctx, m):
                if f.title == "Airline":
                    airline = f.data["airline"]
                yield f
        if airline:
            for f in await self._try(ctx, "Wikipedia", self._written_about(entity, ctx, airline, str(int(number)))):
                yield f

    async def _number(self, entity: Entity, ctx: Context, m: re.Match):
        code, number, suffix = m.groups()
        callsign, route, info = f"{code}{number}{suffix}", {}, {}
        try:
            d = (await _json(ctx, f"{DB}/callsign/{callsign}")).get("response")
            route = (d.get("flightroute") or {}) if isinstance(d, dict) else {}
            info = route.get("airline") or {}
            if not info:
                d = (await _json(ctx, f"{DB}/airline/{code}")).get("response")
                info = d[0] if isinstance(d, list) and d else {}
        except ERRORS:
            ctx.log("flight: adsbdb.com didn't answer, so the route is unknown", "warning")
        flown_as = route.get("callsign_icao") or (f"{info['icao']}{number}{suffix}" if info.get("icao") else callsign)
        if info.get("name"):
            yield self._v(entity, "Airline", f"{info['name']} ({info.get('iata') or '-'}/{info.get('icao') or '-'}), {info.get('country') or ''}",
                          None, 0.9, cat="company", radio_call=info.get("callsign"), airline=info["name"])
        if route.get("origin") and route.get("destination"):
            a, b = route["origin"], route["destination"]
            say = lambda x: f"{x['name']} ({x.get('iata_code') or x.get('icao_code')}), {x.get('municipality')}, {x.get('country_name')}"
            yield self._v(entity, "Route", f"{say(a)} → {say(b)}", f"https://www.flightaware.com/live/flight/{flown_as}", 0.85,
                          distance_km=round(km(a["latitude"], a["longitude"], b["latitude"], b["longitude"])),
                          note="the usual route of this number; the flight on a given day can differ")
        now = await self._try(ctx, "live positions", self._live(entity, ctx, "callsign", flown_as))
        for f in now:
            yield f
            if f.data.get("mode_s"):
                for t in await self._try(ctx, "OpenSky", self._track(entity, ctx, f.data["mode_s"])):
                    yield t
        if not now:
            ctx.log(f"flight: {flown_as} isn't in the air within reach of a receiver right now")

    async def _wiki(self, ctx: Context, **params) -> dict:
        return await _json(ctx, WIKI, params={**params, "format": "json", "redirects": 1})

    async def _written_about(self, e: Entity, ctx: Context, airline: str, number: str) -> list[Finding]:
        d = await self._wiki(ctx, action="query", list="search", srlimit=10, srsearch=f'intitle:"Flight {number}" {airline}')
        word = re.sub(r"\W", "", airline.split()[0].lower())
        titles = [x["title"] for x in (d.get("query") or {}).get("search") or []
                  if re.search(rf"\bFlight 0*{number}\b", x["title"], re.I) and word in re.sub(r"[^\w ]", "", x["title"].lower())]
        out = []
        for title in titles[:3]:
            url = "https://en.wikipedia.org/wiki/" + title.replace(" ", "_")
            d = await self._wiki(ctx, action="query", prop="extracts", exintro=1, explaintext=1, titles=title)
            intro = next(iter((d.get("query") or {}).get("pages", {}).values()), {}).get("extract") or ""
            out.append(self._v(e, "Written about", f"{title}: {' '.join(intro.split())[:500]}", url, 0.9, cat="record"))
            d = await self._wiki(ctx, action="parse", page=title, prop="sections")
            named: dict[str, tuple[str, str]] = {}
            wanted = [{"index": "0", "line": "Introduction"}] + [s for s in (d.get("parse") or {}).get("sections") or []
                      if ABOARD.search(s.get("line") or "") and str(s.get("index")).isdigit()]
            for s in wanted[:6]:
                d = await self._wiki(ctx, action="parse", page=title, section=s["index"], prop="wikitext")
                for link, quote in linked(((d.get("parse") or {}).get("wikitext") or {}).get("*") or ""):
                    named.setdefault(link, (quote, s["line"]))
            people = await self._people(ctx, list(named))
            for who, (quote, section) in named.items():
                if who not in people:
                    continue
                name = re.sub(r" \([^)]*\)$", "", who)
                on = aboard(name, quote, people[who], number)
                out.append(self._v(e, "Aboard this flight" if on else "Named in the account of the flight", name, url, 0.85 if on else 0.4,
                                   [Entity("name", name)] if on and " " in name else [], cat="person", quote=quote, section=section, why=on,
                                   page="https://en.wikipedia.org/wiki/" + who.replace(" ", "_")))
        return out

    async def _people(self, ctx: Context, titles: list[str]) -> dict[str, list[str]]:
        """The pages that are about a person (by their birth, death or 'living people' category), with their categories."""
        out: dict[str, list[str]] = {}
        for i in range(0, len(titles), 15):
            q = (await self._wiki(ctx, action="query", prop="categories", cllimit=500, titles="|".join(titles[i:i + 15]))).get("query") or {}
            asked = {t: t for t in titles[i:i + 15]}
            for step in ("normalized", "redirects"):
                moved = {x["from"]: x["to"] for x in q.get(step) or []}
                asked = {t: moved.get(now, now) for t, now in asked.items()}
            cats = {p["title"]: [c["title"].removeprefix("Category:") for c in p.get("categories") or []]
                    for p in (q.get("pages") or {}).values()}
            out |= {t: cats[now] for t, now in asked.items()
                    if any(re.fullmatch(r"\d{4}s? (births|deaths)|Living people", c) for c in cats.get(now, []))}
        return out


def aboard(name: str, quote: str, categories: list[str], number: str) -> str | None:
    """Why someone in an article counts as having been on the flight: their own page is filed under it, or the sentence
    says so. None: they are only mentioned (a president's reaction, an investigator)."""
    flights = [c for c in categories if re.search(r"\bFlight \d+", c)]
    if any(re.search(rf"\bFlight 0*{number}\b", c) for c in flights):
        return "their own article is filed under this flight"
    other = re.search(r"\bFlight ?(\d+)\b", quote)
    if flights or (other and other.group(1) != number):
        return None                                # on another flight
    filed = next((c for c in categories if re.search(r"(victims|survivors) of aviation (accidents|incidents)|killed in aviation", c, re.I)), None)
    if filed:
        return f"their own article is filed under '{filed}'"
    last = re.escape(name.split()[-1])
    said = re.search(rf"\b(passengers?|captain|pilots?|first officer|flight engineer|flight attendant|co-?pilot|survivors?),? (?:[\w.,'\"\-]+ ){{0,5}}{last}\b|"
                     rf"\b{last}\b[^.]{{0,60}}\b(from (?:row|seat)|was (?:a passenger|aboard|on board|the (?:captain|pilot|first officer))|seated in)\b|"
                     rf"\b{last} \((?:pilot|captain|hijacker)\)", quote, re.I)
    return f"the article says so: '{said.group(0)}'" if said else None


def linked(wikitext: str) -> list[tuple[str, str]]:
    """(linked page, the sentence it stands in) for every link in a piece of an article."""
    text = re.sub(r"<ref[^>/]*/>|<ref.*?</ref>|<!--.*?-->", "", wikitext, flags=re.S)
    plain = lambda s: " ".join(re.sub(r"'{2,}|\[\[(?:[^\]|]*\|)?|\]\]|\{\{[^{}]*\}\}|^[*#:]+", "", s).split())
    out = []
    for line in re.split(r"\n|(?<=[a-z\])\"]\.) (?=[A-Z\[])", text):
        for m in re.finditer(r"\[\[([^\]|#:]+)(?:\|[^\]]*)?\]\]", line):
            title = m.group(1).strip().replace("_", " ")
            out.append((title[:1].upper() + title[1:], plain(line)[:300]))
    return out
