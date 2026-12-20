"""Who somebody's family is, and whether they are married: shown only when it is all but certain.

A wrong spouse or child does harm, so one page saying so is never enough. A statement counts when a person says it on a page that is
theirs, when an entry already tied to them records it, or when several sites that don't copy each other name the same relative and at
least one of them is clearly about this person. Two different wives, or a father whose name doesn't fit the patronymic, and nothing is
shown. Shared surnames and shared addresses are never family. What falls short stays in the list of findings, and the profile says how
many statements were left out."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from panoptes.models import Entity, Finding, Report, _base_domain

OWN = 0.85                    # how sure a page must be the subject's own
SURE = 0.85                   # and how sure an entry in a register or an encyclopedia must be about them
TITLES = {"spouse": "spouse", "father": "parent", "mother": "parent", "sibling": "sibling", "child": "child"}
LABEL = {"spouse": "Spouse", "partner": "Partner", "parent": "Parent", "child": "Child", "sibling": "Sibling", "children": "Children", "marital": "Marital status"}
KIN = re.compile(r"\b(relatives?|possibly a relative|likely parent|same family name|marital status|family \(own words\)|married,)", re.I)


@dataclass
class Claim:
    relation: str
    value: str
    finding: Finding
    past: bool = False
    minor: bool = False
    own: bool = False            # said by the subject, on their own page
    recorded: bool = False       # an entry about the subject, already tied to them
    tied: bool = False           # the page also holds something else known about the subject


@dataclass
class Settled:
    shown: list[Finding] = field(default_factory=list)
    left_out: int = 0


def is_claim(f: Finding) -> bool:
    """Does this finding say something about the subject's family or marriage?"""
    if f.category == "family":
        return True
    title = re.sub(r"\s*\(Wikidata\)", "", f.title).strip().lower()
    return f.category in ("relationship", "profile", "person", "record") and (title in TITLES or bool(KIN.search(f.title)) and "address" not in title)


def _claim(f: Finding, who) -> Claim | None:
    own = (who.of(f) or 0) >= OWN if who is not None else False
    if f.category == "family":
        d = f.data
        return Claim(d.get("relation") or "marital", f.value, f, bool(d.get("past")), bool(d.get("minor")), own and bool(d.get("own_words")), False,
                     bool(d.get("also_on_page")))
    title = re.sub(r"\s*\(Wikidata\)", "", f.title).strip().lower()
    if title in TITLES:
        return Claim(TITLES[title], f.value, f, bool(f.data.get("to")), recorded=f.confidence >= SURE)
    if title.startswith("marital status"):
        return Claim("marital", f.value, f, recorded=f.confidence >= SURE)
    if title.startswith("family (own words)"):
        word = f.value.lower()
        return Claim("marital", "married", f, own=own) if re.search(r"\b(husband|wife)\b", word) and "ex-" not in word else None
    if title.startswith("relative (") and " " in f.value.strip():
        return Claim("relative", f.value, f)
    return None                          # a shared surname or address: no statement at all


def _site(f: Finding) -> str:
    return _base_domain(urlparse(f.url or "").hostname or "") or f.source


def _same(a: str, b: str) -> bool:
    """'Anna Prófsdóttir' and 'Önnu Prófsdóttur', or with and without a middle name."""
    from panoptes.names import plain, spelling
    if a.startswith("@") or b.startswith("@"):
        return a.lower() == b.lower()
    x, y = [spelling(w) for w in plain(a).replace(".", "").split()], [spelling(w) for w in plain(b).replace(".", "").split()]
    if not x or not y:
        return False

    def word(p, q):
        return p == q or min(len(p), len(q)) > 3 and abs(len(p) - len(q)) <= 2 and p[:max(3, min(len(p), len(q)) - 2)] == q[:max(3, min(len(p), len(q)) - 2)]
    first = word(x[0], y[0]) or len(x[0]) > 3 and len(x[0]) == len(y[0]) and x[0][1:-1] == y[0][1:-1] and {x[0][0], y[0][0]} == {"a", "o"}
    return first and word(x[-1], y[-1])


def _quote(f: Finding) -> str:
    return re.sub(r"\W+", " ", str(f.data.get("quote") or "").lower()).strip()[:90]


def _sites(claims: list[Claim]) -> int:
    """How many sites say it in words of their own: one agency text on five sites is one."""
    sites, quotes, n = set(), set(), 0
    for c in claims:
        s, q = _site(c.finding), _quote(c.finding)
        if s in sites or q and q in quotes:
            continue
        sites.add(s)
        quotes.add(q)
        n += 1
    return n


def _enough(claims: list[Claim], distinctive: bool) -> float:
    """How sure a relation is, 0 when it isn't sure enough."""
    if any(c.own for c in claims):
        return 0.93
    if any(c.recorded for c in claims):
        return 0.92
    said = [c for c in claims if c.relation != "relative"]
    n, tied = _sites(claims), any(c.tied for c in said)
    if said and n >= 2 and tied and (distinctive or sum(c.tied for c in said) >= 2):
        return min(0.96, 0.86 + 0.04 * n)
    if said and n >= 3 and distinctive:
        return 0.9
    return 0.0


def _fits_patronymic(names: list[str], parents: list[str]) -> bool:
    """One of the parents of 'Jón Helgason' is called Helgi. Nothing to check for anybody without a patronymic."""
    from panoptes.names import _genitives, icelandic_patronymic, patronym, plain, spelling
    own = {plain(p) for n in names for w in n.split()[1:] if icelandic_patronymic(w) and (p := patronym(w))}
    if not own:
        return True
    own |= {re.sub(r"s$", "", p) for p in own}
    had = {plain(g) for p in parents for g in _genitives(p.split()[0])} | {spelling(plain(p.split()[0])) for p in parents}
    return any(o == h or re.sub(r"s$", "", h) == o for o in own for h in had)


def settle(report: Report, who=None) -> Settled:
    """The family facts that are certain enough for the profile, and how many statements aren't."""
    res = Settled()
    found = [f for f in list(report.findings.values()) if is_claim(f)]
    claims = [c for f in found if (c := _claim(f, who)) is not None]
    roots = [e.value for e, d, _ in list(report.entities.values()) if d == 0 and e.kind == "name"] + [t.value for t in report.targets if t.kind == "name"]
    trust = report.meta.get("trust", {})
    mine = {str(e) for e, d, _ in list(report.entities.values()) if d == 0 or trust.get(str(e), 0) >= OWN}
    claims = [c for c in claims if not mine or str(c.finding.target) in mine]
    names = roots or [e.value for e, d, _ in list(report.entities.values()) if e.kind == "name" and trust.get(str(e), 0) >= OWN]
    distinctive = any(len(n.split()) >= 3 for n in names)
    groups: list[list[Claim]] = []
    for c in claims:
        for g in groups:
            if (g[0].relation == c.relation or "relative" in (g[0].relation, c.relation)) and _same(g[0].value, c.value):
                g.append(c)
                break
        else:
            groups.append([c])
    for g in groups:                                          # the relation is what the statements call it, not 'relative'
        g.sort(key=lambda c: c.relation == "relative")
    certain = [(g, _enough(g, distinctive)) for g in groups if g[0].relation != "relative"]
    sure = [(g, p) for g, p in certain if p]
    # one spouse or partner at a time, and the parents' names have to fit
    now = [g for g, _ in certain if g[0].relation in ("spouse", "partner") and not any(c.past for c in g)]
    best = max(now, key=_sites, default=None)
    rivals = [g for g in now if g is not best and (_enough(g, distinctive) or _sites(g) * 2 >= _sites(best))]
    if rivals and not any(c.own for c in best):
        sure = [(g, p) for g, p in sure if g not in now]
    elif best is not None:
        sure = [(g, p) for g, p in sure if g not in now or g is best]
    parents = [g[0].value for g, _ in sure if g[0].relation == "parent"]
    if len(parents) > 2 or parents and not _fits_patronymic(names, parents):
        sure = [(g, p) for g, p in sure if g[0].relation != "parent"]
    status = {g[0].value for g, _ in sure if g[0].relation == "marital"}
    if len(status) > 1:
        sure = [(g, p) for g, p in sure if g[0].relation != "marital"]
        status = set()
    target = next((e for e, d, _ in list(report.entities.values()) if d == 0), report.targets[0] if report.targets else Entity("name", ""))
    used = 0
    for g, p in sure:
        c = g[0]
        past, minor = any(x.past for x in g), any(x.minor for x in g)
        # shown as the pages say it: what is public about somebody is best seen in full, also by the person themselves
        value = max((x.value for x in g), key=len) + (" (under 18, as the page says)" if minor and c.relation == "child" else "")
        label = ("Former " + LABEL[c.relation].lower()) if past and c.relation in ("spouse", "partner") else LABEL.get(c.relation, c.relation)
        why = ("their own words" if any(x.own for x in g) else "an entry about them" if any(x.recorded for x in g) else f"{_sites(g)} separate sites say so")
        res.shown.append(Finding("family", label, value, "family", target, p, c.finding.url, sources={s for x in g for s in x.finding.sources},
                                 data={"note": why, "relation": c.relation, "settled": True, "said_on": sorted({_site(x.finding) for x in g})[:6]}))
        used += len(g)
    if not any(f.title == "Marital status" for f in res.shown):
        wed = next((f for f in res.shown if f.title == "Spouse"), None)
        if wed and not (status - {"married"}):
            res.shown.append(Finding("family", "Marital status", "married", "family", target, wed.confidence, wed.url, sources=set(wed.sources),
                                     data={"note": "follows from the spouse above", "relation": "marital", "settled": True}))
    res.left_out = len(found) - used
    return res


__all__ = ["Claim", "Settled", "is_claim", "settle"]
