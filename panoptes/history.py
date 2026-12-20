"""Earlier searches, by what was searched for.

Every saved case is in two kinds of entry. One per thing searched: each search that included 'John Williams', alone or
with something else, is united in the entry for John Williams. And one per combination: 'John Williams' together with his
phone number is an entry of its own as well. Opening a united entry merges its searches into one report; from a search
with several targets, only the part that came from this one is taken."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from panoptes import storage
from panoptes.identity import BUILDING, fold, place_relation, split_building
from panoptes.models import Entity, Report, entity_from_str
from panoptes.names import plain, respelled

# written anew for each report: in a merged one they are worked out again from the merged findings
DERIVED = {"correlation", "panoptes", "location-synthesis", "memory"}


@dataclass
class Entry:
    """One line of the history: a thing searched for, or a combination of several."""
    targets: list[Entity]
    cases: list[dict] = field(default_factory=list)         # newest first, as storage.list_cases gives them

    @property
    def group(self) -> bool:
        return len(self.targets) > 1

    @property
    def label(self) -> str:
        return " + ".join(t.value for t in self.targets)

    @property
    def kinds(self) -> str:
        return ", ".join(dict.fromkeys(t.kind for t in self.targets))

    @property
    def last(self) -> float:
        return self.cases[0]["created"] if self.cases else 0

    @property
    def key(self) -> str:
        return " + ".join(sorted(":".join(query_key(t)) for t in self.targets))

    def matches(self, text: str) -> bool:
        have = plain(" ".join([self.label, self.kinds, *(c["name"] or "" for c in self.cases), *(c["notes"] or "" for c in self.cases)]))
        return all(w in have for w in plain(text).split())


def query_key(e: Entity) -> tuple[str, str]:
    """What makes two searches the same query: the accents, the case and how a phone number is spaced don't matter."""
    if e.kind == "name":
        return "name", " ".join(re.sub(r"[^\w ]", " ", plain(respelled(e.value))).split())
    if e.kind in ("company", "clues", "location"):
        return e.kind, " ".join(plain(e.value).split())
    kind, key = storage.identifier(e.kind, e.value)
    return kind, str(key)


def _distinct(targets: list[str]) -> list[Entity]:
    """The things a search was about. One text searched as a name and as a username at once is one thing."""
    out: dict[str, Entity] = {}
    for t in targets:
        e = entity_from_str(t)
        if not e.value.strip():
            continue
        letters = re.sub(r"[\W_]", "", plain(e.value))
        text = letters if e.kind in ("name", "username", "company") and letters else ":".join(query_key(e))
        if text not in out or (e.kind == "name" and out[text].kind != "name"):
            out[text] = e
    return list(out.values())


def entries(limit: int = 100000) -> tuple[list[Entry], list[Entry]]:
    """(one entry per thing searched, one per combination), each with the latest search first."""
    single: dict[tuple, Entry] = {}
    groups: dict[frozenset, Entry] = {}
    for c in storage.list_cases(limit):                       # newest first
        things = _distinct(c["targets"])
        for e in things:
            entry = single.setdefault(query_key(e), Entry([e]))
            if not entry.cases or entry.cases[-1]["id"] != c["id"]:
                entry.cases.append(c)
        if len(things) > 1:
            groups.setdefault(frozenset(query_key(e) for e in things), Entry(things)).cases.append(c)
    return tuple(sorted(d.values(), key=lambda x: -x.last) for d in (single, groups))


def find(text: str) -> Entry | None:
    """The entry for a query as typed: 'John Williams', or several with ' + ' or ';' between them."""
    from panoptes.detect import parse_target
    parts = [p.strip() for p in re.split(r"\s\+\s|;", text) if p.strip()]
    single, groups = entries()
    try:
        want = {query_key(parse_target(p)) for p in parts}
    except ValueError:
        want = set()
    texts = {plain(p) for p in parts}
    for e in groups if len(parts) > 1 else single:
        if {query_key(t) for t in e.targets} == want or {plain(t.value) for t in e.targets} == texts:
            return e
    return None


def _part(report: Report, about: Entity) -> set[str]:
    """The entities of a search that were reached from one of its targets, that target included."""
    own = {str(e) for e, _, _ in report.entities.values() if query_key(e) == query_key(about)}
    own |= {str(t) for t in report.targets if query_key(t) == query_key(about)}
    parent = {str(e): (via or "").split(" → ")[0] for e, depth, via in report.entities.values() if depth > 0}
    grew = True
    while grew:
        more = {e for e, p in parent.items() if p in own and e not in own}
        own |= more
        grew = bool(more)
    return own


def united(entry: Entry, progress=None) -> Report | None:
    """All searches of an entry as one report. Findings that several searches made are one finding; the newest search
    decides where they differ, and what only an older one found is still there."""
    out: Report | None = None
    solid, guessed, used, trust = set(), set(), [], {}
    people: dict[str, str] = {}                              # 'Is this them?' as you last answered it
    for i, c in enumerate(entry.cases):
        if progress:
            progress(i, len(entry.cases))
        r = storage.load_case(c["id"])
        if r is None:
            continue
        if out is None:
            out = Report(targets=list(entry.targets), started=r.started, finished=r.finished)
            for t in entry.targets:
                out.entities[t.key()] = (t, 0, None)
        alone = entry.group or len(_distinct(c["targets"])) == 1
        keep = None if alone else _part(r, entry.targets[0])
        spec = set(r.meta.get("speculative", []))
        for key, (e, depth, via) in r.entities.items():
            if keep is not None and str(e) not in keep:
                continue
            (guessed if str(e) in spec else solid).add(str(e))
            if key not in out.entities and query_key(e) not in {query_key(t) for t in entry.targets}:
                out.entities[key] = (e, max(1, depth), via)
        for f in r.findings.values():
            if (keep is not None and str(f.target) not in keep) or f.source in DERIVED or f.sources <= DERIVED:
                continue
            f.target = next((t for t in entry.targets if query_key(t) == query_key(f.target)), f.target)
            ids = [*(f.data.get("found_in_cases") or []), c["id"]]
            f.data["found_in_cases"] = ids
            had = out.findings.get(f.key())
            if had is not None:
                f.data.pop("found_in_cases")
                had.data["found_in_cases"] = [*had.data.get("found_in_cases", []), *ids]
                had.timestamp = max(had.timestamp or 0, f.timestamp or 0)
                f.confidence = min(f.confidence, had.confidence)        # seen again by the same means is no new evidence
            out.add(f)
        out.started = min(out.started, r.started)
        out.finished = max(out.finished or 0, r.finished or 0) or None
        out.errors += [x for x in r.errors if x not in out.errors]
        if isinstance(r.meta.get("trust"), dict):
            trust = {**{k: v for k, v in r.meta["trust"].items() if keep is None or k in keep}, **trust}
        for verdict, keys in (r.meta.get("people") or {}).items():
            for k in keys:
                people.setdefault(k, verdict)
        used.append(c["id"])
    if out is None:
        return None
    out.meta = {"case": entry.label, "speculative": sorted(guessed - solid), "trust": trust, "united": used,
                "notes": "\n".join(dict.fromkeys(c["notes"] for c in entry.cases if c["notes"]))}
    if people:
        out.meta["people"] = {v: [k for k, said in people.items() if said == v] for v in ("right", "wrong")}
    from panoptes.correlate import correlate
    for f in correlate(out):
        out.add(f)
    return out


def when(stamp: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(stamp))


# what two people can share that says something, strongest first: (category, words for it, how much it says)
SHARED = {"phone": ("the same phone number", 0.95), "email": ("the same email address", 0.95), "crypto": ("the same wallet", 0.95),
          "account": ("the same account", 0.85), "address": ("the same address", 0.8), "vehicle": ("the same vehicle", 0.8),
          "company": ("the same company", 0.6), "domain": ("the same website", 0.6), "record": ("the same record", 0.55)}
HOUSE = re.compile(r"(?<!\w)([^\W\d]{3,}(?:[ .'-]+[^\W\d]+){0,4}\s+\d{1,4}[a-z]?)(?!\w)|(?<!\w)(\d{1,5}\s+[^\W\d]{2,}(?:[ .'-]+[^\W\d]+){0,4})", re.I)


@dataclass
class Link:
    what: str                    # "the same address"
    value: str
    strength: float
    left: str                    # how it stands on each side
    right: str


def _street(text: str) -> str:
    """Street and number of an address, as a key: 'Testgata 5, 101 Reykjavík' -> 'testgata 5'."""
    building, _ = split_building(fold(text))
    if building:
        return building
    m = HOUSE.search(text.split(",")[0])
    return " ".join(plain(m.group(0)).split()) if m else ""


def _facts(report: Report) -> dict[tuple[str, str], dict[str, tuple[str, float, str]]]:
    """Index shared facts by kind and key, then by address variant where relevant."""
    out = {}

    def put(kind, key, value, conf, title):
        if not key:
            return
        entries = out.setdefault((kind, key), {})
        # Keep each locality. The strongest listing may be for the street in another town.
        variant = fold(value) if kind == "address" else ""
        if variant not in entries or conf > entries[variant][1]:
            entries[variant] = (value, conf, title)
    for f in report.findings.values():
        if f.category in ("lead", "insight", "summary", "web", "breach", "bio"):
            continue
        where = f"{f.title} ({', '.join(sorted(f.sources))})"
        for p in [*f.pivots, *([Entity(f.category, f.value)] if f.category in ("phone", "email", "crypto", "domain", "company") else [])]:
            if p.kind in SHARED:
                put(p.kind, query_key(p)[1], p.value, f.confidence, where)
        if f.category == "account" and f.url:
            put("account", storage.identifier("account", f.url)[1], f.url, f.confidence, where)
        for text in (f.value if f.category in ("address", "location", "relationship") else "", f.data.get("address")):
            if isinstance(text, str) and text:
                for piece in text.split(" · "):
                    put("address", _street(piece), piece, f.confidence, where)
    return out


def links(left: Report, right: Report) -> list[Link]:
    """Everything two searches have in common that could tie their subjects together, strongest first."""
    a, b = _facts(left), _facts(right)
    out = []
    for key in sorted(a.keys() & b.keys()):
        for x, (value, ca, wa) in a[key].items():
            for y, (other, cb, wb) in b[key].items():
                what, says = SHARED[key[0]]
                shown = value
                if key[0] == "address":
                    if x != y:
                        shown = f"{value} / {other}"
                    if split_building(x)[0] and split_building(y)[0]:
                        score = place_relation(x, y)
                        if score == BUILDING and x != y:
                            what = "same street, number and locality"
                        elif score != BUILDING:
                            conflict = score is not None and score < 0
                            what = "same street and number, different places" if conflict else "same street and number, check locality"
                            says = 0.1 if conflict else 0.4
                    elif x != y:
                        what, says = "similar addresses, check locality", 0.4
                out.append(Link(what, shown, round(says * min(1, ca + 0.1) * min(1, cb + 0.1), 2), wa, wb))
    for one, other, flip in ((left, right, False), (right, left, True)):
        for t in other.targets:
            if t.kind != "name" or len(plain(t.value).split()) < 2:
                continue
            want = re.compile(r"(?<!\w)" + re.escape(" ".join(plain(respelled(t.value)).split())) + r"(?!\w)")
            for f in one.findings.values():
                if f.category in ("lead", "insight", "summary") or not want.search(plain(respelled(f.value))):
                    continue
                here, there = f"{f.title} ({', '.join(sorted(f.sources))})", "searched for by this name"
                strong = 0.9 if f.category == "relationship" else 0.6
                out.append(Link("one names the other", f.value[:160], round(strong * f.confidence, 2),
                                *((there, here) if flip else (here, there))))
    names = [next((t.value for t in r.targets if t.kind == "name"), None) for r in (left, right)]
    if all(names):
        from panoptes.names import kinship
        kin = kinship(*names)
        if kin:
            out.append(Link("the names suggest kinship", kin, 0.35, names[0], names[1]))
    seen, best = set(), []
    for x in sorted(out, key=lambda x: -x.strength):
        if (x.what, x.value) not in seen:
            seen.add((x.what, x.value))
            best.append(x)
    return best


def links_text(a: Entry, b: Entry, found: list[Link]) -> str:
    """The links as Markdown."""
    from panoptes.brief import sure_words
    lines = [f"## {a.label} and {b.label}", ""]
    if not found:
        return "\n".join([*lines, "Nothing found in these searches ties the two together. Searching both again at a greater depth "
                                  "may bring up more to compare."])
    lines.append(f"{len(found)} thing{'s' * (len(found) != 1)} in common, strongest first.\n")
    for x in found:
        lines += [f"- **{x.what[0].upper()}{x.what[1:]}: {x.value}** ({sure_words(x.strength)}, {x.strength:.0%})",
                  f"  - {a.label}: {x.left}", f"  - {b.label}: {x.right}"]
    return "\n".join(lines)
