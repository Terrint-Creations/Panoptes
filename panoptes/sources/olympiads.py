"""Contestants of the science olympiads: mathematics, informatics and physics, every country and year.

They publish everybody who took part, by full name, and their rules say something no directory does: a contestant is in
secondary school and under twenty. So a name on the list comes with the earliest year its bearer can have been born, and
whatever happened before that year was somebody else's doing."""
from __future__ import annotations

import html
import json
import re

from panoptes.models import Entity, Finding, Report
from panoptes.sources.base import Context, patient_get
from panoptes.sources.nordic import PAGE_HEADERS
from panoptes.sources.interests import country_name
from panoptes.sources.works import _Named, same_one

IMO, IOI, IPHO = "https://www.imo-official.org", "https://stats.ioinformatics.org", "https://ipho-unofficial.org"
KATTIS = "https://open.kattis.com"
AWARDS = {"hm": "honourable mention"}
# a contestant must be younger than this on a day in early summer (each olympiad's regulations)
UNDER = {"IMO": 20, "IOI": 21, "IPhO": 20, "IChO": 20, "IOL": 20, "EGMO": 20, "EGOI": 20, "BOI": 20}
# the page each olympiad keeps about where it was held
HOSTS = {"IMO": f"{IMO}/editions/", "IOI": f"{IOI}/olympiads/", "IPhO": f"{IPHO}/timeline/", "IChO": "https://www.icho-official.org/results/results.php",
         "IOL": "https://ioling.org/results/by_year/", "EGMO": "https://www.egmo.org/egmos/", "EGOI": "https://stats.egoi.org/editions/",
         "BOI": "https://boi.cses.fi/contests.php"}
# held over the internet: the contestants stayed at home
REMOTE = {("", "2020"), ("", "2021"), ("IPhO", "2022"), ("IChO", "2022")}
SAME = {"USA": "United States", "United States of America": "United States", "Korea, Republic of": "South Korea",
        "Republic of Korea": "South Korea", "Russian Federation": "Russia", "Czechia": "Czech Republic", "Türkiye": "Turkey",
        "Viet Nam": "Vietnam", "Iran, Islamic Republic of": "Iran", "Islamic Republic of Iran": "Iran",
        "People's Republic of China": "China", "Moldova, Republic of": "Moldova", "Republic of Moldova": "Moldova"}
NOTE = "before this person can have been born"


def _plain(cell: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", cell)).split())


def _rows(page: str) -> list[list[str]]:
    return [re.findall(r"<td[^>]*>(.*?)</td>", r, re.S) for r in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S)]


def informatics(page: str) -> list[tuple[str, str, str, str]]:
    """(year, name, award, path); the year stands once for all contestants of that year."""
    out, year = [], ""
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        y = re.search(r'href="olympiads/(\d{4})"', row)
        year = y[1] if y else year
        who = re.search(r'href="(people/\d+)">(.*?)</a>', row, re.S)
        if who and year:
            last = _plain((re.findall(r"<td[^>]*>(.*?)</td>", row, re.S) or [""])[-1])
            out.append((year, _plain(who[2]), last, who[1]))
    return out


class OlympiadSource(_Named):
    name = "science-olympiads"
    kinds = ("name",)
    stage = "enrich"                     # the results are kept by country
    description = ("Contestants of the International Olympiads in mathematics, informatics and physics, by country: year, rank, "
                   "award, and the earliest year they can have been born; and each country's best programmers on Kattis, with their university")

    async def search(self, entity: Entity, ctx: Context):
        if len(entity.value.split()) < 2:
            return
        async for f in super().search(entity, ctx):
            yield f

    async def _code(self, ctx: Context, site: str, page: str, pattern: str, swapped: bool = False) -> str | None:
        """The site's own three letters for the subject's country, from its list of countries."""
        name = country_name(ctx.knowledge.country_code()) if ctx.knowledge and ctx.knowledge.country_code() else None
        if not name:
            return None

        async def read():
            r = await patient_get(ctx, page, headers=PAGE_HEADERS, timeout=30)
            return {SAME.get(n := _plain(label), n).lower(): code for code, label in (
                x[::-1] if swapped else x for x in re.findall(pattern, r.text, re.S))}
        codes = await ctx.once(f"olympiad countries {site}", read)
        return codes.get(SAME.get(name, name).lower())

    async def _page(self, ctx: Context, url: str) -> str:
        r = await patient_get(ctx, url, headers=PAGE_HEADERS, timeout=40)
        return r.text if r.status_code == 200 else ""

    async def _held_in(self, ctx: Context, short: str, hits) -> dict[str, str]:
        """{year: 'Town, Country'} for the years a contestant took part."""
        if not hits or short not in HOSTS:
            return {}
        try:
            table = host_towns(await ctx.once(f"olympiad hosts {short}", lambda: self._page(ctx, HOSTS[short])))
        except Exception:                                    # where it was is an extra: the contest itself is already found
            return {}
        return {h[0]: table[h[0]] for h in hits if h[0] in table and ("", h[0]) not in REMOTE and (short, h[0]) not in REMOTE}

    async def _safe(self, job, entity, ctx) -> list[Finding]:
        out = await super()._safe(job, entity, ctx)
        for f in out:
            if f.data.get("contest") and ctx.knowledge and (cc := ctx.knowledge.country_code()):
                f.data["for_country"] = cc
        for short in {f.data["contest"] for f in out if f.data.get("contest")}:
            mine = [f for f in out if f.data.get("contest") == short]
            towns = await self._held_in(ctx, short, [(str(f.data.get("date")),) for f in mine])
            for f in mine:
                if town := towns.get(str(f.data.get("date"))):
                    f.data["host"] = town
        return out

    def _told(self, e: Entity, short: str, title: str, hits: list[tuple[str, str, str, str]]) -> list[Finding]:
        """`hits`: (year, name as listed, what is said about the result, link)."""
        out = []
        for year, who, said, url in hits:
            whole = len(who.split()) >= 3 and len(e.value.split()) >= 3
            out.append(self._f(e, "record", f"Contestant, {title}", " · ".join(x for x in (who, year, said) if x), url,
                               0.7 if whole else 0.5, person=who, date=year, studying=f"secondary school in {year}", contest=short, event=title))
        if hits:
            last = max(hits)                  # the last contest says the most: still young enough then
            born = int(last[0]) - UNDER[short]
            out.append(self._f(e, "record", "Age (from the olympiad's rules)", f"born {born} or later: in secondary school and under "
                               f"{UNDER[short]} in {last[0]}", last[3], out[0].confidence, born_from=born, person=last[1]))
        return out

    async def _on_maths(self, e, ctx):
        code = await self._code(ctx, "imo", f"{IMO}/countries/", r'href="/countries/([A-Z]{2,4})/"[^>]*data-table__country-cell.*?country-full">(.*?)</span>')
        if not code:
            return []
        m = re.search(r"data-results-individual-country-contestants>(.*?)</script>", await self._page(
            ctx, f"{IMO}/results/individual/country/{code}/"), re.S)
        hits = []
        for c in json.loads(m[1]) if m else []:
            who = f"{c.get('name') or ''} {c.get('surname') or ''}".strip()
            if not c.get("isAnonymous") and same_one(who, e.value):
                award = AWARDS.get(c.get("award"), f"{c['award']} medal" if c.get("award") else "")
                hits.append((str(c["year"]), who, ", ".join(x for x in (award, f"rank {c['rank']}" if c.get("rank") else "") if x),
                             f"{IMO}/results/individual/country/{code}/"))
        return self._told(e, "IMO", "International Mathematical Olympiad", hits)

    async def _on_informatics(self, e, ctx):
        code = await self._code(ctx, "ioi", f"{IOI}/countries/", r'href="members/([A-Z]{3})">(.*?)</a>')
        if not code:
            return []
        return self._told(e, "IOI", "International Olympiad in Informatics", [
            (y, who, award, f"{IOI}/{path}") for y, who, award, path in informatics(await self._page(ctx, f"{IOI}/results/{code}"))
            if same_one(who, e.value)])

    async def _on_physics(self, e, ctx):
        code = await self._code(ctx, "ipho", f"{IPHO}/countries/", r'<td><a href="([A-Z]{3})/\.">([^<]{4,})</a>')
        if not code:
            return []
        url = f"{IPHO}/countries/{code}/individual"
        hits = [(_plain(r[0]), _plain(r[1]), _plain(r[3]), url) for r in _rows(await self._page(ctx, url)) if len(r) > 3]
        return self._told(e, "IPhO", "International Physics Olympiad", [h for h in hits if h[0].isdigit() and same_one(h[1], e.value)])

    async def _on_kattis(self, e, ctx):
        """Kattis, where universities and contests set programming problems: the hundred best of each country, with school or employer. Only the
        ranking is read: the site's rules close the users' own pages to tools."""
        code = await self._code(ctx, "kattis", f"{KATTIS}/ranklist/countries", r'"text":\s*"([^"]+)",\s*"url":\s*"\\?/countries\\?/([A-Z]{3})"', swapped=True)
        if not code:
            return []
        url, out = f"{KATTIS}/countries/{code}", []
        for row in _rows(await self._page(ctx, url)):
            who = re.search(r'href="(/users/[^"]+)" title="([^"]+)"', " ".join(row))
            if who and same_one(name := _plain(who[2]), e.value):
                place = country_name(ctx.knowledge.country_code())
                out.append(self._f(e, "record", "Competitive programmer (Kattis)", " · ".join(x for x in (
                    name, _plain(row[3]) if len(row) > 3 else "", f"{_plain(row[4])} points" if len(row) > 4 else "",
                    f"no. {_plain(row[0])} in {place}") if x), KATTIS + who[1], 0.55, person=name, affiliation=_plain(row[3]) if len(row) > 3 else "", country=place))
        return out

    async def finalize(self, ctx: Context, report: Report) -> list[Finding]:
        mark_too_early(report)
        return []


def host_towns(page: str) -> dict[str, str]:
    """{year: 'Town, Country'} from the list of editions of any of the olympiads."""
    out = {}
    for y, town in re.findall(r"EGMO (\d{4})</a>\s*</strong>\s*,\s*([^<(]+)", page) + re.findall(r"IChO \d+, (\d{4}), ([^<\n]+)", html.unescape(page)):
        out.setdefault(y, _plain(town))
    out = {y: re.sub(r"^(?:The )?([^(,]+?) \(([^)]+)\)$", r"\2, \1", town) for y, town in out.items()}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        cells = [_plain(re.sub(r'<span[^>]*(?:country-iso|display: none)[^>]*>.*?</span>', "", c, flags=re.S)) for c in re.findall(r"<td[^>]*>(.*?)</[th]d>", row, re.S)]
        at = next((i for i, c in enumerate(cells[:3]) if re.fullmatch(r"(19|20)\d\d", c)), None)
        if at is None:
            continue
        words = [c for c in cells[at + 1:] if re.match(r"[^\W\d_]", c) and not re.search(r"\d|^(See|website|view)\b", c)]
        if len(words) > 1 and "," not in words[0]:
            words = [f"{words[1]}, {words[0]}"]              # country first, then the town
        if words:
            out.setdefault(cells[at], re.sub(r"^(?:The )?([^(,]+?) \(([^)]+)\)$", r"\2, \1", words[0]))     # 'Sweden (Lund)'
    return out


def mark_too_early(report: Report) -> int:
    """Records and articles from before the subject can have been born are about a namesake: they stay, and say so. Only
    under the name as it was searched, and only when that name was on an olympiad's list in full."""
    bound = {}
    for f in report.findings.values():
        if f.data.get("born_from") and f.confidence >= 0.65:
            bound[str(f.target)] = max(f.data["born_from"], bound.get(str(f.target), 0))
    n = 0
    for f in report.findings.values():
        born = bound.get(str(f.target))
        if not born or f.category not in ("news", "record", "web", "profile") or NOTE in str(f.data.get("note")):
            continue
        said = f"{f.data.get('date') or ''} {f.title if f.category == 'news' else ''} {f.value if f.category == 'record' else ''}"
        years = [int(y) for y in re.findall(r"(?<!\d)(1[89]\d\d|20\d\d)(?!\d)", said)]
        if years and max(years) < born:
            f.confidence = round(min(f.confidence, 0.1), 3)
            f.data["note"] = f"from {max(years)}, {NOTE} ({born} or later): a namesake"
            n += 1
    return n
