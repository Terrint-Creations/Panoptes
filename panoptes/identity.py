"""Whose page is it? Groups the pages a search found into people, and says how likely each person is the subject.

A site check proves that an account *exists*. Whether it is the subject's is another question, answered here: pages are
grouped by what they say about their owner (a shared email or picture ties strongly, a name only as far as it is
telling, a contradiction pushes apart), and each group is weighed against what you supplied and what you decided. Every
weight is a log-odds step with a reason attached, so a conclusion can be explained and nothing is dropped: pages of
somebody else stay listed, they only say so. Works on a live report and changes nothing in it."""
from __future__ import annotations

import ast
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from panoptes.evidence import page
from panoptes.knowledge import looks_like_name
from panoptes.models import Entity, Finding, Report

NAME_TITLE = re.compile(r"\bname\b", re.I)
NOT_A_NAME = re.compile(r"user ?name|nick|domain|host|file|company", re.I)
WORK_TITLE = re.compile(r"\b(employer|works? at|company|organi[sz]ation|school|university|education)\b", re.I)
BORN_TITLE = re.compile(r"\b(born|birth ?date|date of birth|birthday)\b", re.I)
NAME_KEYS = ("display_name", "real_name", "full_name", "realname", "fullname")
DATA_KEYS = {"place": ("city", "location", "lives_in", "hometown"),
             "work": ("works_at", "employer", "company", "school")}
# log-odds that two pages have one owner when they agree on ... / when they differ on it
AGREE = {"email": 6.0, "phone": 5.0, "born": 3.0, "link": 4.0, "avatar": 4.0, "work": 2.2, "place": 1.0, "name": 3.0}
DIFFER = {"born": -4.0, "place": -0.7, "work": -0.4, "name": -4.0}
JOIN = 1.0                  # evidence needed to put a page with a group
IDENTIFYING = ("name", "email", "phone", "born")    # facts that say who somebody is
CONTRADICTS = -1.2          # below this two groups are different people
MANUAL = 8.0                # your own answer outweighs anything computed
TOP, FLOOR = 0.97, 0.03
WORDS = {"email": "email", "phone": "phone number", "born": "birth date", "link": "a link between them",
         "avatar": "picture", "work": "workplace or school", "place": "place", "name": "name"}


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).casefold()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w@.+\-]+", " ", s).split()).strip(".- ")


def page_key(url: str | None) -> str | None:
    """The page as an identity: a URL with a path, or a handle's own subdomain."""
    return page(url, "account") if url and url.lower().startswith("http") else None


def handle_prior(handle: str) -> float:
    """How likely one handle is one person everywhere, before any page is read: 'kx7_marlowe' rather than 'anna'."""
    core = re.sub(r"[^a-z0-9]", "", handle.lower())
    score = 0.0 if len(core) <= 4 else 0.35 if len(core) <= 6 else 0.8 if len(core) <= 9 else 1.2
    score += 0.4 if re.search(r"\d", core) else 0.0
    score += 0.3 if re.search(r"[a-z]\d[a-z]|_.*_", handle.lower()) else 0.0
    return 1 / (1 + math.exp(-score))


@dataclass
class Page:
    key: str
    target: Entity
    title: str = ""
    url: str = ""
    facts: dict[str, dict[str, str]] = field(default_factory=dict)      # kind -> folded value -> as written

    def add(self, kind: str, value) -> None:
        v = " ".join(str(value or "").split())
        k = fold(v)
        if kind == "phone":
            k = re.sub(r"\D", "", k)[-9:]
        if k and len(k) <= 120:
            self.facts.setdefault(kind, {}).setdefault(k, v)


@dataclass
class Person:
    """One candidate: the pages that seem to share an owner."""
    pages: list[Page] = field(default_factory=list)
    facts: dict[str, Counter] = field(default_factory=dict)
    written: dict[str, dict[str, str]] = field(default_factory=dict)
    probability: float = 0.0
    why: list[str] = field(default_factory=list)
    answered: str | None = None

    def take(self, p: Page) -> None:
        self.pages.append(p)
        for kind, vals in p.facts.items():
            self.facts.setdefault(kind, Counter()).update(vals.keys())
            for k, v in vals.items():
                self.written.setdefault(kind, {}).setdefault(k, v)

    def top(self, kind: str) -> str | None:
        c = self.facts.get(kind)
        return self.written[kind][min(c, key=lambda k: (-c[k], -len(k), k))] if c else None

    @property
    def label(self) -> str:
        return self.top("name") or self.top("email") or (self.pages[0].title if self.pages else "?")

    @property
    def summary(self) -> str:
        bits = [self.label] + [x for x in (self.top("place"), self.top("work")) if x]
        return ", ".join(bits)

    @property
    def keys(self) -> list[str]:
        return sorted(p.key for p in self.pages)

    def to_dict(self) -> dict:
        return {"label": self.label, "probability": round(self.probability, 3), "why": self.why,
                "facts": {k: sorted(v.values()) for k, v in self.written.items() if k != "link"},
                "pages": [{"title": p.title, "url": p.url} for p in self.pages],
                **({"your_answer": self.answered} if self.answered else {})}


@dataclass
class Resolution:
    people: list[Person] = field(default_factory=list)                   # most likely the subject first
    ownership: dict[str, float] = field(default_factory=dict)            # page -> probability it is the subject's
    reasons: dict[str, str] = field(default_factory=dict)
    blank: list[Page] = field(default_factory=list)                      # pages that say nothing about their owner

    def of(self, f: Finding) -> float | None:
        """How likely the page behind a finding is the subject's. None: not read from a page of somebody."""
        for url in (f.data.get("profile"), f.url, f.value if f.category in ("account", "alt-account") else None):
            k = page_key(url) if isinstance(url, str) else None
            if k in self.ownership:
                return self.ownership[k]
        return None

    def reason(self, f: Finding) -> str:
        for url in (f.data.get("profile"), f.url, f.value):
            k = page_key(url) if isinstance(url, str) else None
            if k in self.reasons:
                return self.reasons[k]
        return ""

    def question(self) -> Person | None:
        """The person to ask about: the answer that settles the most pages."""
        open_ = [p for p in self.people if not p.answered]
        if len(self.people) < 2 and not any(0.1 < p.probability < 0.9 for p in open_):
            return None
        best = max(open_, key=lambda p: p.probability * (1 - p.probability) * len(p.pages), default=None)
        return best if best and 0.05 < best.probability < 0.95 else None


def name_evidence(a: str, b: str, handles: list[str]) -> float:
    """Two folded names: the same person's, or not? A name the handle spells out says less: namesakes share it too."""
    x, y = a.split(), b.split()
    if len(x) < 2 or len(y) < 2:
        return 0.0 if not set(x) & set(y) else 0.5                       # a nickname or a single word proves little
    same = x == y or set(x) <= set(y) or set(y) <= set(x)
    if not same and x[-1] == y[-1] and x[0][0] == y[0][0] and 1 in (len(x[0]), len(y[0])):
        return 1.0                                                       # 'J. Doe' and 'Jane Doe'
    if not same:
        return -1.5 if x[0] == y[0] and set(x[1:]) & set(y[1:]) else DIFFER["name"]
    spelled = any(x[-1] in h or x[0] in h for h in handles)
    return (1.5 if spelled else AGREE["name"]) + 0.5 * (min(len(x), len(y)) - 2)


def _place_same(a: str, b: str) -> bool | None:
    x, y = {t for t in a.split() if len(t) > 2}, {t for t in b.split() if len(t) > 2}
    return bool(x & y) if x and y else None


def compare(a: dict, b: dict, handles: list[str]) -> tuple[float, list[str]]:
    """Log-odds that two sets of facts describe one person, with the reasons."""
    total, why = 0.0, []

    def step(kind: str, score: float, what: str):
        nonlocal total
        total += score
        if score:
            why.append(("same " if score > 0 else "different ") + WORDS[kind] + (f" ({what})" if what else ""))
    for kind in ("email", "phone", "avatar", "link"):
        hit = set(a.get(kind, ())) & set(b.get(kind, ()))
        if hit:
            step(kind, AGREE[kind], "" if kind in ("avatar", "link") else sorted(hit)[0])
    if a.get("name") and b.get("name"):
        s, x, y = max(((name_evidence(x, y, handles), x, y) for x in a["name"] for y in b["name"]))
        step("name", s, x if s > 0 else f"{x} / {y}")
    for kind in ("work", "born", "place"):
        if a.get(kind) and b.get(kind):
            same = (any(_place_same(x, y) for x in a[kind] for y in b[kind]) if kind in ("place", "work")
                    else bool(set(a[kind]) & set(b[kind])))
            step(kind, AGREE[kind] if same else DIFFER[kind],
                 sorted(a[kind])[0] if same else f"{sorted(a[kind])[0]} / {sorted(b[kind])[0]}")
    return total, why


def _pages(report: Report) -> dict[str, Page]:
    pages: dict[str, Page] = {}
    findings = [f for f in list(report.findings.values()) if f.category not in ("summary", "insight", "lead", "web", "news")]
    # A page belongs to somebody when an account was found there, or it is a profile naming its owner.
    for f in findings:
        if f.category in ("account", "alt-account"):
            k = page_key(f.url or f.value)
            if k and ("/" in k or f.target.kind == "username" and re.sub(r"\W", "", f.target.value.lower()) in
                      re.sub(r"\W", "", k.split(".")[0])):
                p = pages.setdefault(k, Page(k, f.target, f.title, f.url or f.value))
                for dk in NAME_KEYS:
                    if isinstance(f.data.get(dk), str) and looks_like_name(f.data[dk]):
                        p.add("name", f.data[dk])
                for kind, keys in DATA_KEYS.items():
                    for dk in keys:
                        if isinstance(f.data.get(dk), str):
                            p.add(kind, f.data[dk])
    for f in findings:
        k = page_key(f.data.get("profile") if isinstance(f.data.get("profile"), str) else f.url)
        if not k or f.target.kind not in ("username", "email", "name", "phone"):
            continue
        title = re.sub(r"\(.*?\)", " ", f.title)
        named = (f.category in ("profile", "person") and NAME_TITLE.search(title) and not NOT_A_NAME.search(title)
                 and looks_like_name(f.value))
        if k not in pages:
            if not (named and "/" in k and f.target.kind in ("username", "email")):
                continue
            pages[k] = Page(k, f.target, title.strip(), f.url or "")
        p = pages[k]
        if named:
            p.add("name", f.value)
        elif f.category == "email" and "@" in f.value:
            p.add("email", f.value)
        elif f.category == "phone" and sum(c.isdigit() for c in f.value) >= 7:
            p.add("phone", f.value)
        elif f.category == "location" and "gps" not in title.lower() and "time" not in title.lower():
            p.add("place", f.value)
        elif f.category == "profile" and WORK_TITLE.search(title):
            p.add("work", f.value)
        elif f.category == "profile" and BORN_TITLE.search(title):
            p.add("born", f.value)
        if f.target.kind in ("email", "phone"):
            p.add(f.target.kind, f.target.value)                         # the lookup itself ties the page to it
        for piv in f.pivots:
            if piv.kind in ("email", "phone") and f.category == "profile":
                p.add(piv.kind, piv.value)
    # Links from one page to another, and shared pictures.
    for f in findings:
        src = page_key(f.url)
        if src in pages and f.category not in ("account", "alt-account"):
            dst = page_key(f.value)
            if dst in pages and dst != src:
                for k in (src, dst):
                    pages[k].add("link", " ".join(sorted((src, dst))))
        groups = []
        if f.category == "face-match" and f.data.get("a") and f.data.get("b"):
            groups = [f.data["a"], f.data["b"]]
        elif f.category == "image-link" and str(f.data.get("widely_published")).lower() != "true":
            groups = f.data.get("places") or []
            if isinstance(groups, str):
                try:
                    groups = ast.literal_eval(groups)
                except (ValueError, SyntaxError):
                    groups = []
        ks = [k for k in (page_key(str(g)) for g in groups) if k in pages]
        if len(set(ks)) > 1:
            for k in ks:
                pages[k].add("avatar", f"picture {min(ks)}")
    return pages


def _given(report: Report) -> dict[str, dict[str, str]]:
    """What is known about the subject for certain: what you typed, and findings you marked right."""
    known = Page("given", Entity("name", ""))
    kinds = {"name": "name", "email": "email", "phone": "phone", "location": "place", "company": "work"}
    for e, depth, _ in list(report.entities.values()):
        if depth == 0 and e.kind in kinds:
            known.add(kinds[e.kind], e.value)
    for e in report.targets:
        if e.kind in kinds:
            known.add(kinds[e.kind], e.value)
    for f in list(report.findings.values()):
        if f.data.get("verdict") == "right":
            if f.category in ("email", "phone", "location"):
                known.add({"location": "place"}.get(f.category, f.category), f.value)
            elif f.category == "profile" and NAME_TITLE.search(f.title) and looks_like_name(f.value):
                known.add("name", f.value)
    return known.facts


def _verdicts(report: Report) -> dict[str, str]:
    """Pages you decided about, by answering about a person or judging an account."""
    out = {}
    for f in list(report.findings.values()):
        if f.category in ("account", "alt-account") and f.data.get("verdict"):
            k = page_key(f.url or f.value)
            if k:
                out[k] = f.data["verdict"]
    answers = report.meta.get("people") or {}
    for verdict in ("right", "wrong"):
        out.update(dict.fromkeys(answers.get(verdict, ()), verdict))
    return out


def answer(report: Report, person: Person, verdict: str | None) -> None:
    """Your answer to "Is this them?": right, wrong, or None to take it back. Kept with the case."""
    answers = report.meta.setdefault("people", {"right": [], "wrong": []})
    for v in ("right", "wrong"):
        answers[v] = [k for k in answers.get(v, []) if k not in set(person.keys)]
    if verdict:
        answers[verdict] += person.keys


def resolve(report: Report) -> Resolution:
    pages = _pages(report)
    res = Resolution()
    if not pages:
        return res
    decided = _verdicts(report)
    handles = sorted({re.sub(r"[^a-z0-9]", "", fold(e.value)) for e, _, _ in list(report.entities.values())
                      if e.kind == "username"})
    told = sorted((p for p in pages.values() if p.facts), key=lambda p: (-sum(map(len, p.facts.values())), p.key))
    res.blank = [p for p in pages.values() if not p.facts]

    def joinable(g: Person, v: str | None) -> bool:
        have = {decided[p.key] for p in g.pages if p.key in decided}
        return not (v and have and v not in have)
    for p in told:
        v = decided.get(p.key)
        best, score = None, JOIN
        for g in res.people:
            s, _ = compare(p.facts, g.facts, handles)
            if s >= score and joinable(g, v):
                best, score = g, s
        if best is None:
            best = Person()
            res.people.append(best)
        best.take(p)
    merged = True
    while merged and len(res.people) <= 120:                              # groups that turn out to be one person
        merged = False
        for i, a in enumerate(res.people):
            for b in res.people[i + 1:]:
                va = next((decided[p.key] for p in a.pages if p.key in decided), None)
                if compare(a.facts, b.facts, handles)[0] >= JOIN and joinable(b, va):
                    for p in b.pages:
                        a.take(p)
                    res.people.remove(b)
                    merged = True
                    break
            if merged:
                break

    given = _given(report)
    roots = {e.key() for e, d, _ in list(report.entities.values()) if d == 0} | {t.key() for t in report.targets}
    trust = report.meta.get("trust", {})
    logits, priors = [], []
    for g in res.people:
        lo, why = compare(g.facts, given, handles)
        own_handle = any(p.target.key() in roots for p in g.pages)
        lo += 1.2 * math.log(len(g.pages))
        if len(g.pages) > 1:
            why.append(f"{len(g.pages)} pages agree")
        start = lo
        if own_handle:
            h = max((handle_prior(p.target.value) for p in g.pages if p.target.key() in roots and p.target.kind == "username"),
                    default=0.5)
            lo += math.log(h / (1 - h))
        else:
            t = max(trust.get(str(p.target), 0.6) for p in g.pages)      # reached through a lead: as sure as the lead
            lo += math.log(min(0.95, max(0.05, t)) / (1 - min(0.95, max(0.05, t)))) - 0.8
        priors.append(lo - start)
        votes = [decided[p.key] for p in g.pages if p.key in decided]
        if votes:
            g.answered = votes[0]
            lo += MANUAL if votes[0] == "right" else -MANUAL
            why.insert(0, "you said it is them" if votes[0] == "right" else "you said it is someone else")
        g.why = why
        logits.append(lo)
    # Who is the subject? Candidates that say who they are compete with each other and with "none of these". A group
    # that only names a place or shows a picture is nobody in particular: it isn't a rival.
    if logits:
        rivals = [any(g.facts.get(k) for k in IDENTIFYING) for g in res.people]
        top = max([0.0] + [x for x, r in zip(logits, rivals) if r])
        weights = [math.exp(max(-30, x - top)) if r else 0.0 for x, r in zip(logits, rivals)]
        total = sum(weights) + math.exp(-top)
        shares = [w / total for w in weights]
        lead = max(range(len(shares)), key=shares.__getitem__) if any(rivals) else None
        for i, g in enumerate(res.people):
            p = shares[i]
            if g.answered == "right":
                p = TOP                    # pages you confirmed are all the subject's, even if nothing connects the groups
            elif g.answered == "wrong":
                p = FLOOR
            elif lead is None:
                p = 1 / (1 + math.exp(-logits[i]))
            elif i != lead:
                alone = 0.0 if rivals[i] else (1 - shares[lead]) / (1 + math.exp(-logits[i]))
                # Not contradicted by the likely subject: perhaps simply more of their pages.
                fit, why = compare(g.facts, res.people[lead].facts, handles)
                if fit > CONTRADICTS:
                    with_lead = shares[lead] / (1 + math.exp(-(priors[i] + fit + min(0.0, logits[i] - priors[i])))) + alone
                    if with_lead > p:
                        p = with_lead
                        g.why += [f"{w} as the likely subject" for w in why]
                p = max(p, alone)
            g.probability = min(TOP, max(FLOOR, p))
        res.people.sort(key=lambda g: (-g.probability, -len(g.pages), g.label))
    for g in res.people:
        for p in g.pages:
            res.ownership[p.key] = g.probability
            res.reasons[p.key] = "; ".join(g.why) or "nothing ties it to the subject or speaks against it"
    # A page that says nothing: judged by the handle, and by how the handle's other pages turned out.
    by_target: dict[tuple, list[float]] = {}
    for g in res.people:
        for p in g.pages:
            by_target.setdefault(p.target.key(), []).append(g.probability)
    for p in res.blank:
        seen = by_target.get(p.target.key(), [])
        prior = handle_prior(p.target.value) if p.target.kind == "username" else 0.6
        if p.target.key() not in roots:
            prior *= min(1.0, trust.get(str(p.target), 0.6))
        own = (2 * prior + sum(seen)) / (2 + len(seen))
        why = f"the page says nothing about its owner; judged by the handle and its {len(seen)} other telling page(s)"
        if p.key in decided:
            own, why = (TOP, "you said it is them") if decided[p.key] == "right" else (FLOOR, "you said it is someone else")
        res.ownership[p.key] = min(TOP, max(FLOOR, own))
        res.reasons[p.key] = why
    return res
