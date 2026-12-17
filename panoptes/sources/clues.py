"""Searching a description: the loose clues put together.

A first name, a town and a hobby are each shared by thousands; together they are a handful of people. The pages
found this way name candidates (in their titles: "Anna Kvalheim - Bergen | LinkedIn") and show handles in their
links. Each candidate is followed as an uncertain lead, and the identity resolver scores every person found against
all the clues, so what comes back is a ranked list, not one forced answer."""
from __future__ import annotations

import asyncio
import re

from panoptes.detect import social_handle
from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source

TITLE_NAME = re.compile(r"^\s*([A-ZÀ-Þ][\w'’\-]+(?:\s+(?:[A-ZÀ-Þ][\w'’\-]+|[A-ZÀ-Þ]\.)){1,3})\s*(?:[-–|(·,:]|$)")


def candidate_name(title: str, clues) -> str | None:
    """The person a result's title names, if it fits the clues' name ('Anna Kvalheim - Bergen | LinkedIn')."""
    from panoptes.identity import _token_same, fold, name_evidence
    m = TITLE_NAME.match(title or "")
    if not m:
        return None
    name = m.group(1).strip()
    f = fold(name).split()
    if len(f) < 2:
        return None
    if clues.names:
        return name if any(name_evidence(fold(n), fold(name), []) > 0 for n in clues.names) else None
    if clues.first:
        return name if any(_token_same(f[0], fold(x)) and len(fold(x)) > 1 for x in clues.first) else None
    return None


# pages that show nothing without a login, or only search pages: not worth reading for clues
UNREADABLE = ("facebook.com", "instagram.com", "linkedin.com", "x.com", "twitter.com", "tiktok.com", "google.",
              "bing.com", "duckduckgo.com", "youtube.com", "pinterest.")


def quotes(text: str, who: str, clues) -> dict[str, str]:
    """Which clues a page says about this person, each with the words around it as the quote. A clue counts only
    near the person's surname: a page about a town and a person who once visited it isn't evidence."""
    from panoptes.identity import fold
    values = [(v, v) for v in clues.places + clues.schools + clues.work + clues.hobbies + clues.jobs]
    if clues.born:
        values += [(str(y), f"born {y}") for y in range(clues.born[0], clues.born[1] + 1)]
    found: dict[str, str] = {}
    # as written first, so the quote is the page's own words; then without accents ('Tromso' for 'Tromsø')
    for t, f in ((" ".join(text.split()), lambda x: x), (fold(text), fold)):
        last = f(who.split()[-1])
        spots = [m.start() for m in re.finditer(rf"\b{re.escape(last)}\b", t, re.I)][:40]
        for value, label in values:
            if label in found:
                continue
            for m in re.finditer(rf"\b{re.escape(f(value))}\b", t, re.I):
                if any(abs(m.start() - s) < 300 for s in spots):
                    a, b = max(0, m.start() - 120), min(len(t), m.end() + 120)
                    found[label] = "…" + t[a:b].strip() + "…"
                    break
    return found


class ClueSearchSource(Source):
    name = "clue-search"
    kinds = ("clues",)
    description = ("Reads a description ('Anna, climbs, around Bergen, went to NTNU') into clues and searches them "
                   "together; everyone found is scored against every clue")

    async def search(self, entity: Entity, ctx: Context):
        from panoptes.morsel import handle_guesses, queries, read
        from panoptes.sources.websearch import web_search
        c = read(entity.value)
        if ctx.report is not None:
            ctx.report.meta["clues"] = c.to_dict()           # the resolver scores every person against these
        base = dict(source=self.name, target=entity)
        yield Finding(category="summary", title="Clues read from your description", value=c.summary() or "nothing",
                      confidence=1.0, data={"clues": c.to_dict()}, **base)
        for h in handle_guesses(c):
            yield Finding(category="lead", title="Handle guessed from the clues", value=h, confidence=0.3,
                          pivots=[Entity("username", h)], **base)
        if not c.loose:
            return
        qs = queries(c)
        results = await asyncio.gather(*(web_search(ctx, q) for _, q in qs))
        seen_urls, named, pages = set(), {}, {}
        for (label, q), res in zip(qs, results):
            ctx.touch()
            for r in res[:10]:
                url = r.get("url")
                if not url or url in seen_urls:
                    continue
                seen_urls.add(url)
                text = f"{r.get('title', '')} {r.get('snippet', '')}".lower()
                hits = [x for x in c.places + c.schools + c.work + c.hobbies + c.jobs if x.lower() in text]
                who = candidate_name(r.get("title", ""), c)
                handle = social_handle(url)
                pivots = []
                if who:
                    named[who] = named.get(who, 0) + 1 + len(hits)
                    pages.setdefault(who, []).append(url)
                    pivots.append(Entity("name", who))
                    if ctx.report is not None:          # what the clue search saw beside this name, for the resolver
                        seen = ctx.report.meta.setdefault("clue_hits", {}).setdefault(who, [])
                        seen += [h for h in hits if h not in seen]
                if handle and (who or hits):
                    pivots.append(Entity("username", handle))
                conf = min(0.6, 0.3 + 0.1 * len(hits) + (0.1 if who else 0))
                yield Finding(category="web", title=label, value=url, url=url, confidence=conf, pivots=pivots,
                              sources={r.get("engine", "web")},
                              data={"page_title": r.get("title", ""), "snippet": (r.get("snippet") or "")[:400],
                                    "query": q, "clues_matched": hits, **({"candidate": who} if who else {})}, **base)
        # Read the pages behind the leading candidates: a snippet shows a line, the page may say the town, the club
        # or the birth year beside their name. What it says is quoted, and counts for them in the resolver.
        top = [w for w, _ in sorted(named.items(), key=lambda x: -x[1])[:5]]
        jobs = [(w, u) for w in top for u in [u for u in pages.get(w, []) if not any(x in u for x in UNREADABLE)][:2]]

        async def read_page(url):
            try:
                kw = {}
                if re.search(r"\.(wikipedia|wikimedia|wiktionary|wikiquote)\.org/", url):
                    from panoptes.sources.people import WD_HEADERS     # Wikimedia asks tools to say who they are
                    kw["headers"] = {**WD_HEADERS, "Accept": "text/html"}
                r = await ctx.get(url, timeout=12, **kw)
                if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
                    return ""
                from panoptes.sources.sitereader import page_text
                return page_text(r.text[:600_000])
            except Exception:                 # a page that won't load is simply not read
                return ""
        texts = await asyncio.gather(*(read_page(u) for _, u in jobs))
        for (who, url), text in zip(jobs, texts):
            ctx.touch()
            said = quotes(text, who, c) if text else {}
            if not said:
                continue
            if ctx.report is not None:
                seen = ctx.report.meta.setdefault("clue_hits", {}).setdefault(who, [])
                new = [k for k in said if k not in seen]
                seen += new
                named[who] = named.get(who, 0) + len(new)
            yield Finding(category="web", title=f"Page read: what it says about {who}", value=url, url=url,
                          confidence=min(0.7, 0.4 + 0.1 * len(said)), pivots=[Entity("name", who)],
                          data={"candidate": who, "clues_matched": list(said), "quotes": said}, **base)
        # the best-supported candidates (named on several pages, or with clues around them) are followed; the
        # rest are listed for you to judge
        for i, (who, score) in enumerate(sorted(named.items(), key=lambda x: -x[1])[:8]):
            yield Finding(category="lead", title="Candidate from the clues", value=who,
                          confidence=0.6 if i < 5 else 0.4,
                          pivots=[Entity("name", who)], data={"score": score}, **base)
