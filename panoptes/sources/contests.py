"""More contests that publish who took part: chemistry, linguistics, the European girls' olympiads, the Baltic informatics olympiad,
WorldSkills and the science fair ISEF. With the year, the country, the result and the town it was held in."""
from __future__ import annotations

import asyncio
import csv
import io
import re

from panoptes.models import Entity
from panoptes.sources.base import Context, patient_get
from panoptes.sources.interests import country_name
from panoptes.sources.nordic import PAGE_HEADERS
from panoptes.sources.olympiads import SAME, OlympiadSource, _plain, _rows
from panoptes.sources.works import same_one

ICHO, IOL, EGMO = "https://www.icho-official.org/results", "https://ioling.org", "https://www.egmo.org"
EGOI, BOI, SKILLS = "https://stats.egoi.org", "https://boi.cses.fi", "https://api.worldskills.org/results/events"
ISEF = "https://abstracts.societyforscience.org/"
BALTIC = {"EE", "LV", "LT", "FI", "SE", "NO", "DK", "IS", "DE", "PL", "IL"}
JSON = {**PAGE_HEADERS, "Accept": "application/json"}
SCHOOL_YEARS = 20                      # at every one of these olympiads a contestant is under twenty


class ContestSource(OlympiadSource):
    """The same reading of results as the olympiads in mathematics, informatics and physics, for more contests."""
    name = "contests"
    kinds = ("name",)
    stage = "enrich"
    description = ("Contestants of the chemistry and linguistics olympiads, the European girls' olympiads in mathematics and informatics, the "
                   "Baltic olympiad in informatics, WorldSkills (vocational skills) and ISEF (science fair): year, result and where it was held")

    # the parent's own lists are its own business
    _on_maths = _on_informatics = _on_physics = _on_kattis = None

    async def search(self, entity: Entity, ctx: Context):
        if len(entity.value.split()) < 2:
            return
        jobs = [getattr(self, n) for n in dir(self) if n.startswith("_in_")]
        for fut in asyncio.as_completed([self._safe(j, entity, ctx) for j in jobs]):
            for f in await fut:
                yield f

    async def finalize(self, ctx, report):
        return []

    def _country(self, ctx: Context) -> str | None:
        cc = ctx.knowledge.country_code() if ctx.knowledge else None
        return country_name(cc) if cc else None

    async def _once(self, ctx: Context, url: str) -> str:
        return await ctx.once(f"contest page {url}", lambda: self._page(ctx, url))

    async def _in_chemistry(self, e, ctx):
        home = self._country(ctx)
        if not home:
            return []
        from urllib.parse import quote
        label = {"China": "China, People's Republic of", "South Korea": "Korea", "United States": "United States"}.get(home, home)
        url = f"{ICHO}/country_info.php?country={quote(label)}"
        hits = []
        for r in _rows(await self._once(ctx, url)):
            if len(r) >= 5 and (same_one(_plain(r[1]), e.value) or same_one(_plain(r[2]), e.value)):
                rank = _plain(r[3])
                hits.append((_plain(r[0]), _plain(r[1]), ", ".join(x for x in (_plain(r[4]).lower(), f"rank {rank}" if rank else "") if x), url))
        return self._told(e, "IChO", "International Chemistry Olympiad", [h for h in hits if h[0].isdigit()])

    async def _in_linguistics(self, e, ctx):
        home = self._country(ctx)
        page = await self._once(ctx, f"{IOL}/results/by_country/") if home else ""
        hits = []
        for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
            cells, link = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S), re.search(r'href="(/results/[A-Z]{3})"', row)
            if not link or not cells or not SAME.get(_plain(cells[0]), _plain(cells[0])).startswith(home):
                continue                                    # 'Canada Anglophone' and 'Canada Francophone' are both Canada
            for r in _rows(await self._once(ctx, IOL + link[1])):
                if len(r) >= 3 and same_one(_plain(r[2]), e.value):
                    hits.append((_plain(r[0]), _plain(r[2]), f"{_plain(r[1]).lower()} medal" if _plain(r[1]) in ("Gold", "Silver", "Bronze")
                                 else _plain(r[1]).lower(), IOL + link[1]))
        return self._told(e, "IOL", "International Linguistics Olympiad", hits)

    async def _in_girls_maths(self, e, ctx):
        """EGMO gives its whole history as one table, with the age of each contestant."""
        async def read():
            r = await patient_get(ctx, f"{EGMO}/data/people-all.csv", headers=PAGE_HEADERS, timeout=40)
            return list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig", "replace")))) if r.status_code == 200 else []
        hits, out = [], []
        for x in await ctx.once("contest egmo", read):
            who = f"{x.get('Given Name') or ''} {x.get('Family Name') or ''}".strip()
            if not same_one(who, e.value):
                continue
            year, url = str(2011 + int(x["EGMO Number"])), f"{EGMO}/people/person{x['Person Number']}/"
            role = x.get("Primary Role") or ""
            if role.startswith("Contestant"):
                said = ", ".join(v for v in (x.get("Country Name"), (x.get("Award") or "").lower(), f"rank {x['Rank']}" if x.get("Rank") else "") if v)
                hits.append((year, who, said, url))
                if (x.get("Contestant Age") or "").isdigit():
                    age = int(x["Contestant Age"])
                    out.append(self._f(e, "record", "Age (European Girls' Mathematical Olympiad)", f"{age} in {year}: born {int(year) - age - 1} or {int(year) - age}",
                                       url, 0.5, person=who, born_from=int(year) - age - 1))
            else:
                out.append(self._f(e, "record", f"{role}, European Girls' Mathematical Olympiad", " · ".join(v for v in (who, year, x.get("Country Name")) if v),
                                   url, 0.5, person=who, date=year, role=role))
        return self._told(e, "EGMO", "European Girls' Mathematical Olympiad", hits) + out

    async def _in_girls_informatics(self, e, ctx):
        hits = []
        for who in re.finditer(r'<a href="(/people/\d+/)">([^<]+)</a>', await self._once(ctx, f"{EGOI}/fame/")):
            if same_one(_plain(who[2]), e.value):
                page = await self._page(ctx, EGOI + who[1])
                for r in _rows(page):
                    if len(r) > 3 and (year := _plain(r[0])).isdigit() and len(year) == 4 and _plain(r[-1]).isdigit():
                        hits.append((year, _plain(who[2]), f"rank {_plain(r[-1])}", EGOI + who[1]))
        return self._told(e, "EGOI", "European Girls' Olympiad in Informatics", hits)

    async def _in_baltic(self, e, ctx):
        cc = ctx.knowledge.country_code() if ctx.knowledge else None
        if cc not in BALTIC:
            return []
        years = sorted(set(re.findall(r"scoreboard\.php\?(\d{4})", await self._once(ctx, f"{BOI}/results.php"))), reverse=True)
        gate = asyncio.Semaphore(4)

        async def one(y):
            async with gate:
                return y, await self._once(ctx, f"{BOI}/scoreboard.php?{y}")
        hits = []
        for got in await asyncio.gather(*map(one, years), return_exceptions=True):
            if isinstance(got, tuple):
                for r in _rows(got[1]):
                    if len(r) > 3 and same_one(_plain(r[0]), e.value):
                        medal = _plain(r[-1]).lower()
                        hits.append((got[0], _plain(r[0]), ", ".join(x for x in (_plain(r[1]), f"{medal} medal" if medal in ("gold", "silver", "bronze") else "") if x),
                                     f"{BOI}/scoreboard.php?{got[0]}"))
        return self._told(e, "BOI", "Baltic Olympiad in Informatics", hits)

    async def _in_skills(self, e, ctx):
        """WorldSkills: the world championship of trades, for people up to about 23. Two thousand entries an event, with a country each."""
        home = self._country(ctx)
        if not home:
            return []

        async def events():
            r = await patient_get(ctx, SKILLS, headers=JSON, timeout=30)
            return [x for x in r.json().get("events", []) if re.search(r"\b(19|20)\d\d\b", x["name"]) and "Ceremon" not in x["name"]]

        async def results(event):
            async def read():
                r = await patient_get(ctx, f"{SKILLS}/{event['id']}", headers=JSON, timeout=60)
                return [(f"{c.get('first_name') or ''} {c.get('last_name') or ''}".strip(), ((x.get("member") or {}).get("name") or {}).get("text") or "",
                         ((x.get("skill") or {}).get("name") or {}).get("text") or "", ((x.get("medal") or {}).get("name") or {}).get("text") or "")
                        for x in r.json().get("results", []) for c in x.get("competitors") or []]
            return event, await ctx.once(f"worldskills {event['id']}", read)
        out = []
        for got in await asyncio.gather(*map(results, await ctx.once("worldskills events", events)), return_exceptions=True):
            if not isinstance(got, tuple):
                continue
            event, people = got
            for who, member, skill, medal in people:
                if same_one(who, e.value):
                    year, place = re.search(r"\b(?:19|20)\d\d\b", event["name"])[0], re.sub(r"^WorldSkills\s+|\s*\b(19|20)\d\d\b.*$", "", event["name"])
                    out.append(self._f(e, "record", "Competitor, WorldSkills", " · ".join(x for x in (who, event["name"], skill, medal, member) if x),
                                       "https://worldskills.org/what/competitions/", 0.55 if SAME.get(member, member) == home else 0.3, person=who, date=year,
                                       occupation=skill, host=place if place != "Competition" else "", event="WorldSkills", country=member))
        return out

    async def _in_science_fair(self, e, ctx):
        """ISEF, the largest science fair for school pupils: finalists since 2014 with their project."""
        page = await self._page(ctx, ISEF)
        token = re.search(r'__RequestVerificationToken"[^>]*value="([^"]+)"', page)
        if not token:
            return []
        r = await ctx.post(ISEF, headers=PAGE_HEADERS, timeout=40, data={
            "KeywordOrPhrase": "", "FinalistLastName": e.value.split()[-1], "Category": "Any Category", "FairCountry": "Any Country", "FairState": "Any State",
            "SelectedIsefYears": "0", "IsGetAllAbstracts": "True", "__RequestVerificationToken": token[1]})
        out = []
        for row in _rows(r.text if r.status_code == 200 else ""):
            for one in re.split(r"<br\s*/?>", row[1]) if len(row) > 5 else []:
                last, _, first = _plain(one).partition(",")
                who = f"{first.strip()} {last.strip()}".strip()
                if first and same_one(who, e.value):
                    place = ", ".join(x for x in (_plain(row[5]), _plain(row[4])) if x)
                    out.append(self._f(e, "record", "Finalist, ISEF science fair", " · ".join(x for x in (who, _plain(row[0]), _plain(row[2]), _plain(row[-1]), place) if x),
                                       ISEF, 0.5, person=who, date=_plain(row[0]), country=_plain(row[4]), born_from=int(_plain(row[0])) - SCHOOL_YEARS,
                                       studying=f"secondary school in {_plain(row[0])}"))
        return out


__all__ = ["ContestSource"]
