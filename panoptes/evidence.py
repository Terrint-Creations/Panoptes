"""Evidence and its lineage: who said something, and where they read it.

Four site databases that checked one page, or two readers of one profile, are one piece of evidence told several times.
Evidence only counts as independent when both the origin (the database, service or crawler family) and the page
differ. Panoptes' own conclusions (cross-checks, correlation, followed leads) are never evidence for themselves."""
from __future__ import annotations

import re
from dataclasses import dataclass

# Panoptes' own bookkeeping: shows in the source list, proves nothing.
DERIVED = {"correlation", "cross-check", "pivot", "summary", "?", ""}
# Different names for one origin.
FAMILIES = {
    **dict.fromkeys(("accounts", "sherlock", "maigret", "whatsmyname", "social-analyzer", "discovered", "walled-accounts",
                     "site-discovery"), "site-check"),
    **dict.fromkeys(("rdap", "rdap-ip"), "rdap"),
    **dict.fromkeys(("comb", "comb-username", "comb-names"), "comb"),
    **dict.fromkeys(("leakcheck", "leakcheck-pro"), "leakcheck"),
    **dict.fromkeys(("profile-metadata", "platform-profiles", "platform-intel", "social-pages"), "page-reader"),
}
# Findings read off a page, where the page is what matters. Others (DNS, networks, breaches) point at a viewer or portal.
PAGE_CATEGORIES = {"account", "alt-account", "profile", "alias", "email", "phone", "location", "person", "social", "image"}
VIEWERS = re.compile(r"(^|\.)(google\.[a-z.]+|bing\.com|openstreetmap\.org|duckduckgo\.com|yandex\.[a-z.]+)$")


@dataclass(frozen=True)
class Evidence:
    source: str
    url: str | None = None
    confidence: float = 0.0

    def to_dict(self) -> dict:
        return {"source": self.source, "url": self.url, "confidence": round(self.confidence, 3)}


def family(source: str) -> str:
    """The origin behind a source's name ('bing (local browser)' is bing)."""
    s = re.sub(r"\s*\(.*?\)$", "", source or "").strip().lower()
    return "" if s in DERIVED else FAMILIES.get(s, s)


def families(sources) -> set[str]:
    return {x for x in map(family, sources) if x}


def page(url: str | None, category: str) -> str | None:
    if not url or category not in PAGE_CATEGORIES:
        return None
    u = re.sub(r"^[a-z]+://(www\.|m\.|mobile\.)?", "", url.strip().lower()).split("#")[0].rstrip("/")
    return None if VIEWERS.search(u.split("/")[0]) else u


def witness(source: str, url: str | None, category: str) -> tuple[str, str | None] | None:
    """(origin, page) of a piece of evidence. For a page that was read, the site is the witness, whichever tool read
    it: two readers of one profile are one witness, one reader of two sites is two."""
    fam = family(source)
    if not fam or category in ("summary", "insight"):      # conclusions rest on findings, they aren't more evidence
        return None
    pg = page(url, category)
    return (f"site:{pg.split('/')[0]}", pg) if pg else (fam, None)


def independent(pairs) -> int:
    """How many independent pieces are in (family, page) pairs: the most that can be picked so that no two share a
    family or a page. Without a page the family stands for itself."""
    if isinstance(pairs, (set, list, tuple, frozenset)) and len(pairs) <= 1:
        return int(bool(pairs and next(iter(pairs))[0]))
    graph: dict[str, set[str]] = {}
    for fam, pg in pairs:
        if fam:
            graph.setdefault(fam, set()).add(pg or f"family:{fam}")
    taken: dict[str, str] = {}

    def place(fam: str, tried: set[str]) -> bool:
        for pg in graph[fam]:
            if pg not in tried:
                tried.add(pg)
                if pg not in taken or place(taken[pg], tried):
                    taken[pg] = fam
                    return True
        return False
    return sum(place(fam, set()) for fam in sorted(graph))
