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
        seen_urls, named = set(), {}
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
        # the best-supported candidates (named on several pages, or with clues around them) are followed; the
        # rest are listed for you to judge
        for i, (who, score) in enumerate(sorted(named.items(), key=lambda x: -x[1])[:8]):
            yield Finding(category="lead", title="Candidate from the clues", value=who,
                          confidence=0.6 if i < 5 else 0.4,
                          pivots=[Entity("name", who)], data={"score": score}, **base)
