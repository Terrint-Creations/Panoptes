"""Reads the pages that name the subject for what they say of them: jobs now and before, offices, memberships, schools given as headings
over a list of names, journeys and family. The search and the papers find the pages; this opens each one once and reads the sentences."""
from __future__ import annotations

import asyncio
import re
from urllib.parse import urlparse

import httpx

from panoptes.models import Entity, Finding, Report
from panoptes.reading import Said, own_words, read, school_over
from panoptes.sources.base import Context, Source

PAGES = 40                  # pages read per name
FOLLOWED = 5                # schools, employers and contests searched for together with the name
WORDS = {"job": "Works at", "office": "Office held", "member": "Member of"}


class PageFactsSource(Source):
    name = "page-facts"
    kinds = ("name", "username")
    stage = "late"
    option = "websearch"
    description = ("Reads the pages found about a person: employers now and before, offices held, boards and clubs, schools, journeys, and "
                   "statements about family, which only reach the profile when they are all but certain")

    async def search(self, entity: Entity, ctx: Context):
        if ctx.report is None or str(entity) in ctx.report.meta.get("speculative", []):
            return
        if entity.kind == "username":
            for f in self._bios(entity, ctx.report):
                yield f
            return
        country = ctx.knowledge.country_code() if ctx.knowledge else None
        forms, pages = name_forms(entity.value, country), self._pages(entity, ctx.report)
        seen: set[tuple] = set()
        told: dict[str, int] = {}                  # schools and organisations the pages name with them
        async for f in self._through(entity, ctx, pages, forms, seen):
            if f.category == "profile":
                value = str(f.data.get("organisation") or f.value)
                told[value] = told.get(value, 0) + 1
            yield f
        # A second round, with what the first one established: the name together with the school, the employer, the club or the contest
        new = []
        async for f in self._second_round(entity, ctx, told, forms, set(pages)):
            new.append(f.url)
            yield f
        async for f in self._through(entity, ctx, new, forms, seen):
            yield f

    async def _second_round(self, entity: Entity, ctx: Context, told: dict[str, int], forms: list[str], known: set[str]):
        from panoptes.names import respelled
        from panoptes.sources.websearch import web_search
        from panoptes.sources.social_direct import social_platform
        if not _central(entity, ctx):
            return
        for f in list(ctx.report.findings.values()):
            if str(f.target) == str(entity) and f.confidence >= 0.5 and not f.data.get("namesake") and (
                    f.title.startswith(("Education", "Employer", "Member of")) or f.data.get("contest")):
                value = str(f.data.get("event") or f.value).split(" \u00b7 ")[0]
                told[value] = told.get(value, 0) + 1
        known = known | {f.url for f in list(ctx.report.findings.values()) if f.url}
        for what in sorted((x for x in told if 4 < len(x) <= 60 and x.lower() not in entity.value.lower()), key=lambda x: -told[x])[:FOLLOWED]:
            query = f'"{respelled(entity.value)}" {what}'
            for res in await web_search(ctx, query):
                url = res.get("url") or ""
                if url in known or not url.startswith("http") or social_platform(url):
                    continue
                known.add(url)
                title, text = await page_words(ctx, url)
                ctx.touch()
                if any(re.search(rf"(?<!\w){re.escape(x)}(?!\w)", text) for x in forms):
                    yield Finding("web", f"Web mention (with {what})", url, self.name, entity, 0.6 if what.lower() in text.lower() else 0.5, url,
                                  sources={res.get("engine", "web")}, data={"page_title": title[:200], "snippet": str(res.get("snippet") or "")[:400], "query": query,
                                                                            "read_on_page": True})

    async def _through(self, entity: Entity, ctx: Context, pages: list[str], forms: list[str], seen: set[tuple]):
        gate = asyncio.Semaphore(8)

        async def look(url):
            async with gate:
                return url, await page_words(ctx, url)
        for fut in asyncio.as_completed([look(u) for u in pages]):
            url, (title, text) = await fut
            ctx.touch()
            if not text:
                continue
            school = school_over(text, forms)
            if school and (url, school) not in seen:
                seen.add((url, school))
                yield self._school(entity, school, url, title, text)
            said = read(text, forms)
            tied = self._tied(ctx, entity, text, url) if said else []
            for s in said:
                if (url, s.kind, s.value) not in seen:
                    seen.add((url, s.kind, s.value))
                    yield finding(self.name, entity, s, url, title, tied)

    def _pages(self, entity: Entity, report: Report) -> list[str]:
        """The addresses worth opening: every page a source says names this person, best first."""
        from panoptes.sources.social_direct import social_platform
        best: dict[str, float] = {}
        for f in list(report.findings.values()):
            if f.category not in ("web", "news") or str(f.target) != str(entity) or f.confidence < 0.4 or not (f.url or "").startswith("http"):
                continue
            host = urlparse(f.url).hostname or ""
            if social_platform(f.url) or host in ("news.google.com", "timarit.is"):
                continue
            best[f.url] = max(best.get(f.url, 0), f.confidence)
        return sorted(best, key=lambda u: -best[u])[:PAGES]

    def _tied(self, ctx: Context, entity: Entity, text: str, url: str) -> list[str]:
        """Other things known about the subject that stand on the same page: what tells them from a namesake. A fact that was itself only found
        under the name proves nothing: two pages about one namesake would vouch for each other."""
        out = [x for x in (ctx.knowledge.evidence_in(text) if ctx.knowledge else []) if not x.startswith("name ")]
        low = " ".join(text.split()).lower()
        given = [e for e, d, _ in list(ctx.report.entities.values()) if d == 0 and e.kind in ("company", "location", "email", "username", "phone", "domain")]
        out += [f"{e} (given)" for e in given if len(e.value) > 3 and re.search(rf"(?<!\w){re.escape(e.value.lower().split(',')[0])}(?!\w)", low)]
        for f in list(ctx.report.findings.values()):
            if str(f.target) != str(entity) or f.url == url or not (f.data.get("corroborated_by") or f.data.get("verdict") == "right"):
                continue
            kind = ("school" if f.title.startswith("Education") else "work" if f.title.startswith(("Works at", "Member of", "Employer", "Office held"))
                    else "born" if re.match(r"(Date of birth|Born)", f.title) else None)
            value = str(f.value).lower()
            if kind and len(value) > 5 and value in low and (said := f"{kind} '{f.value}'") not in out:
                out.append(said)
        return out[:6]

    def _school(self, entity, school, url, title, text) -> Finding:
        year = re.search(r"\b(?:19|20)\d\d\b", f"{title} {urlparse(url).path} {text[:300]}")
        return Finding("profile", "Education (school the list puts them under)", school, self.name, entity, 0.5, url,
                       data={"page_title": title[:200], "date": year[0] if year else "", "method": "name match"})

    def _bios(self, entity: Entity, report: Report) -> list[Finding]:
        """What an account says in its own words about a husband, a wife or children."""
        out = []
        for f in list(report.findings.values()):
            if f.category == "profile" and str(f.target) == str(entity) and re.search(r"\b(bio|about|description|headline)\b", f.title, re.I):
                out += [finding(self.name, entity, s, f.url, f.title, [], own=True) for s in own_words(f.value)]
        return out


def _central(entity: Entity, ctx: Context) -> bool:
    from panoptes.sources.websearch import _central as central
    return central(entity, ctx)


def name_forms(name: str, country: str | None) -> list[str]:
    from panoptes.names import respelled, written_forms
    from panoptes.sources.websearch import _ascii
    return [name, respelled(name), _ascii(name), *(f for label, f in written_forms(name, country) if "(without" not in label)]


async def page_words(ctx: Context, url: str) -> tuple[str, str]:
    """(title, text) of a page or PDF, opened once per search."""
    from panoptes.sources.sitereader import page_text
    from panoptes.sources.websearch import _pdf_text, page_title

    async def fetch():
        try:
            r = await ctx.get(url, timeout=min(ctx.options.timeout, 12))
        except (httpx.HTTPError, ValueError):
            return "", ""
        kind = r.headers.get("content-type", "html")
        if r.status_code != 200 or "html" not in kind and "pdf" not in kind:
            return "", ""
        if "pdf" in kind:
            return "", await asyncio.to_thread(_pdf_text, r.content)
        page = r.text[:1_500_000]
        return page_title(page), page_text(page)[:400_000]
    return await ctx.once(f"page words {url}", fetch)


def finding(source: str, entity: Entity, s: Said, url: str | None, title: str, tied: list[str], own: bool = False) -> Finding:
    data = {"quote": s.quote, "page_title": title[:200], "method": "name match", "role": s.role, "also_on_page": tied, "past": s.past, "own_words": own}
    data = {k: v for k, v in data.items() if v}
    conf = 0.6 if tied else 0.5
    if s.kind in ("family", "marital", "children"):
        relation = s.role if s.kind == "family" else s.kind
        return Finding("family", f"Said to be family ({relation})" if s.kind == "family" else "Family statement", s.value, source, entity, 0.4, url,
                       data={**data, "relation": relation, "minor": s.minor, "note": "one statement: shown in the profile only when others bear it out"})
    if s.kind == "trip" and s.how:
        title = {"visited": "Visited (named on a page)", "lived": "Lived there (named on a page)", "studied": "Studied there (named on a page)",
                 "competed": "Competed there (named on a page)"}[s.how]
        return Finding("travel", title, f"{s.value}{f' · {s.role}' if s.role else ''}", source, entity, conf, url,
                       data={**data, "date": s.role, "role": "", "how": s.how, "past": s.past})
    if s.kind == "trip":
        return Finding("travel", "Journey (named on a page)", f"{s.value}{f' · {s.role}' if s.role else ''}", source, entity, conf, url, data={**data, "date": s.role, "role": ""})
    label = "Worked at" if s.past and s.kind == "job" else ("Former office" if s.past else WORDS[s.kind]) if s.kind != "job" else WORDS["job"]
    return Finding("profile", f"{label} (named on a page)", f"{s.value} · {s.role}" if s.role else s.value, source, entity, conf, url, data={**data, "organisation": s.value})


__all__ = ["PageFactsSource", "finding", "page_words"]
