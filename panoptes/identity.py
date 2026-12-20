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
from panoptes.models import translit
from panoptes.models import Entity, Finding, Report

NAME_TITLE = re.compile(r"\bname\b", re.I)
NOT_A_NAME = re.compile(r"user ?name|nick|domain|host|file|company", re.I)
WORK_TITLE = re.compile(r"\b(employer|works? at|company|organi[sz]ation|school|university|education)\b", re.I)
BORN_TITLE = re.compile(r"\b(born|birth ?date|date of birth|birthday)\b", re.I)
NAME_KEYS = ("display_name", "real_name", "full_name", "realname", "fullname")
DATA_KEYS = {"place": ("city", "location", "lives_in", "hometown"),
             "work": ("works_at", "employer", "company", "school")}
# log-odds that two pages have one owner when they agree on ... / when they differ on it
AGREE = {"email": 6.0, "phone": 5.0, "born": 3.0, "link": 4.0, "avatar": 4.0, "work": 2.2, "place": 1.0, "name": 3.0, "record": 4.0}
DIFFER = {"born": -4.0, "place": -0.7, "work": -0.4, "name": -4.0, "record": -4.0}
ALIAS = -1.5                # another name in another alphabet: somebody else, or a nickname beside the real name
JOIN = 1.0                  # evidence needed to put a page with a group
LOOSE = 0.5                 # a page that only shares the name it was searched by: listed with them, proving nothing
MADE_TRUST = 0.45           # a handle guessed from a name ('janedoe'): whose it is, nobody knows
INITIAL_TRUST = 0.12        # ... and a guess like 'jdoe' belongs to every Jane, John and Jakob Doe
IDENTIFYING = ("name", "email", "phone", "born")    # facts that say who somebody is
CONTRADICTS = -1.2          # below this two groups are different people
MANUAL = 8.0                # your own answer outweighs anything computed
TOP, FLOOR = 0.97, 0.03
WORDS = {"email": "email", "phone": "phone number", "born": "birth date", "link": "a link between them",
         "avatar": "picture", "work": "workplace or school", "place": "place", "name": "name",
         "first": "first name", "years": "age", "masked": "partial email", "building": "street and house number",
         "record": "Wikidata entry"}


def fold(s: str) -> str:
    from panoptes.scripts import keep_letters
    s = keep_letters(translit(str(s))).casefold()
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
        if kind == "name":
            from panoptes.names import untitled
            v = untitled(v)
        k = fold(v)
        if kind == "phone":
            k = re.sub(r"\D", "", k)[-9:]
        if kind == "place":
            from panoptes.knowledge import no_place
            if no_place(v):
                return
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
    loose: int = 0                  # pages here only because they show the same name

    @property
    def tied(self) -> int:
        """Pages actually tied together by evidence."""
        return len(self.pages) - self.loose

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


def _initial_of(a: str, b: str) -> bool:
    """'j' and 'jane': one is the other's initial."""
    return (len(a) == 1 and b.startswith(a)) or (len(b) == 1 and a.startswith(b))


def _token_same(a: str, b: str) -> bool:
    from panoptes.names import spelling
    return a == b or _initial_of(a, b) or spelling(a) == spelling(b)


# everyday short forms of first names (English and Nordic): the same person writes 'Bill' on one site and 'William'
# on another. Each group is one name.
NICKNAMES = [
    "william bill will billy liam", "robert bob rob bobby robbie", "richard rick dick rich richie",
    "james jim jimmy jamie", "john johnny jack", "jonathan jon jonny", "michael mike mikey mick",
    "thomas tom tommy", "christopher chris kit", "christian chris", "matthew matt", "andrew andy drew",
    "anthony tony", "daniel dan danny", "david dave davey", "joseph joe joey", "edward ed eddie ted ned",
    "alexander alex sasha xander", "alexandra alex sasha lexi", "benjamin ben benji", "samuel sam sammy",
    "samantha sam sammy", "nicholas nick nicky", "patrick pat paddy", "peter pete", "stephen steve stevie",
    "steven steve stevie", "timothy tim timmy", "charles charlie chuck chas", "henry harry hank",
    "elizabeth liz lizzie beth betty eliza", "katherine kate katie kathy kat", "catherine cate cathy kate",
    "margaret maggie meg peggy", "jennifer jen jenny", "rebecca becca becky", "victoria vicky tori",
    "susan sue susie", "deborah debbie deb", "patricia pat patty trish", "jessica jess jessie",
    "kristjan kiddi", "sigurdur siggi", "gudmundur gummi", "gudrun gunna", "kristinn kiddi",
    "thorsteinn steini", "einar einsi", "johann joi", "johannes joi hannes", "magnus maggi", "gunnar gunni",
    "olafur oli", "sigridur sigga", "kristin stina", "ingibjorg imba inga", "hjalmar hjalli",
    "fridrik frikki", "jakob kobbi", "arnar addi", "karl kalli", "bjarni baddi", "thordur doddi",
]
_NICK = {}
for _group in NICKNAMES:
    for _n in _group.split():
        _NICK.setdefault(_n, set()).update(_group.split())


def nickname_of(a: str, b: str) -> bool:
    """'bill' and 'william': two forms of one first name."""
    return a != b and b in _NICK.get(a, ())


def middle_swapped(mx: list[str], my: list[str]) -> bool:
    """Has a middle name been swapped for another? Each side shows one the other lacks: 'Helgi Páll Árnason' /
    'Helgi Jón Árnason'. A middle name added ('Helgi Páll Jón Árnason') or left out ('Helgi Árnason') is
    how people write their own names; swapping one is how two different people are named. 'P.' fits 'Páll'."""
    only_x = [m for m in mx if not any(_token_same(m, n) for n in my)]
    only_y = [n for n in my if not any(_token_same(m, n) for m in mx)]
    return bool(only_x and only_y)


def given_name_clash(names, given) -> tuple[str, str] | None:
    """A name on these pages that swaps a middle name of a name you gave, while none of their names fits yours: they
    are someone else, whatever else they share. Returns (their name, your name) or None."""
    full = [y for y in given if len(y.split()) > 2]
    if not full or any(name_evidence(x, y, []) > 0 for x in names for y in given):
        return None
    for x in names:
        for y in full:
            a, b = x.split(), y.split()
            if len(a) > 2 and _token_same(a[0], b[0]) and a[-1] == b[-1] and middle_swapped(a[1:-1], b[1:-1]):
                return x, y
    return None


def _put_together(name: str) -> set[str]:
    """'Heung Min Son', 'Heungmin Son' and 'Son Heung-min' are one name: a given name of two syllables is written in three ways,
    before or after the family name."""
    w = [x for x in re.split(r"[\s\-]+", name) if x]
    return {"".join(w[i:] + w[:i]) for i in (0, 1, len(w) - 1)} if 2 <= len(w) <= 3 else set()


def _across(a: str, b: str, made, handles) -> float | None:
    """`name_evidence` for names that aren't both in Latin letters: '岸田文雄' beside 'Fumio Kishida', '손흥민' beside itself.
    None: compare them as they stand (two Cyrillic names)."""
    from panoptes.scripts import east_asian_name, may_be_the_same, same_across
    if east_asian_name(a) and east_asian_name(b):
        x, y = a.replace(" ", ""), b.replace(" ", "")
        kana = any(re.search(r"[\u3040-\u30ff]", v) for v in (x, y))         # names with kana are as often nicknames
        return AGREE["name"] if x == y else ALIAS if kana or max(len(x), len(y)) > 4 else DIFFER["name"]
    for shown, known in ((a, b), (b, a)):
        if east_asian_name(known) and known.replace(" ", "") in shown.replace(" ", ""):
            return AGREE["name"]                                        # 'Son HeungMin 손흥민' shows both
    across = same_across(a, b)
    if across:
        # the Latin name a handle was made from is shown by anyone of that name; the other alphabet has fewer of them
        plain = re.sub(r"[^a-z]", "", a if a.isascii() else b)
        found = any(len(h) > 4 and sorted(h) == sorted(plain) for h in made)
        return 0.6 if found else AGREE["name"] - 0.5
    if across is None and may_be_the_same(a, b):
        return 0.0                                                      # 'Yuna Kim' and '김연아': the spelling can't decide it
    foreign = [not re.search(r"[a-z]", v) for v in (a, b)]
    if foreign[0] != foreign[1]:
        return DIFFER["name"] if across is False else ALIAS if len((b if foreign[0] else a).split()) > 1 else 0.0
    return None


def name_evidence(a: str, b: str, handles: list[str], made: frozenset = frozenset()) -> float:
    """Two folded names: the same person's, or not?

    The first name and the surname must both agree ('Jane Doe' / 'Jane Mary Doe' / 'J. Doe' yes; 'Jane Doe' /
    'Jake Doe' or 'Jane Dove' no: sharing one part of a name is what strangers do). Middle names may be missing on one
    side but must not differ when both show them. A name the handle spells out says much less: every page found by
    searching for 'janedoe' shows a Jane Doe, whoever she is, so it can't tie two such pages together on its own."""
    if not (a.isascii() and b.isascii()):
        other = _across(a, b, made, handles)
        if other is not None:
            return other
    x, y = a.split(), b.split()
    if len(x) >= 2 and len(y) >= 2 and nickname_of(x[0], y[0]):
        # 'Bill Smith' and 'William Smith': the same name, a little less surely the same person
        return name_evidence(" ".join([y[0]] + x[1:]), b, handles, made) - 1.0
    if len(x) < 2 or len(y) < 2:
        # a single word ('Gunnar', a nickname) is shared by thousands of people
        return 0.2 if set(x) & set(y) and len((x + y)[0]) > 3 else 0.0
    first = _token_same(x[0], y[0])
    from panoptes.names import spelling
    last = spelling(x[-1]) == spelling(y[-1])
    if not (first and last):
        # 'Jane Doe' and 'Doe Jane'; a surname written first
        if set(x) == set(y) or _put_together(a) & _put_together(b):
            return AGREE["name"] - 1.0
        # 'Jane Doe Smith' and 'Jane Smith': first name and surname both there, one side has an extra surname
        if first and (y[-1] in x or x[-1] in y):
            last = True
        else:
            return DIFFER["name"]
    mx, my = x[1:-1], y[1:-1]
    if middle_swapped(mx, my):
        return -2.0                                                      # 'Jane Mary Doe' and 'Jane Ruth Doe'
    if _initial_of(x[0], y[0]):
        return 1.0                                                       # 'J. Doe' and 'Jane Doe'
    extra = 0.5 * sum(1 for m in mx for n in my if m == n)               # a shared middle name is telling
    if any(len(m) > 1 and m in my for m in mx):
        return AGREE["name"] + extra         # all three names agree: rare, however the page was found
    if any(x[-1] in h or x[0] in h for h in made):
        return 0.6 + extra       # found by searching a handle made from this very name: anyone of that name shows it
    spelled = any(x[-1] in h or x[0] in h for h in handles)
    return (1.5 if spelled else AGREE["name"]) + extra


GENERIC = {"university", "college", "school", "high", "academy", "institute", "the", "of", "and", "inc", "ltd", "llc",
           "group", "company", "co", "corp", "corporation", "gmbh", "ehf", "hf", "as", "ab", "plc", "services", "service",
           "international", "global", "team", "club", "city", "county", "state", "district", "region", "north", "south",
           "east", "west", "new", "saint", "st", "upper", "lower", "greater", "area", "metro", "former", "student",
           "self", "employed", "freelance", "freelancer", "remote", "home", "world", "earth", "internet", "online"}


def _place_tokens(v: str) -> set[str]:
    from panoptes.knowledge import COUNTRIES
    t = " " + v + " "
    for name in COUNTRIES:
        t = t.replace(f" {name} ", " ")
    return {w for w in t.split() if len(w) > 2 and w not in GENERIC}


def _country(v: str) -> str | None:
    from panoptes.knowledge import country_of
    v = v.strip()
    if re.fullmatch(r"[a-z]{2}", v):
        return v.upper()
    return country_of(v)


_ROAD = re.compile(r"^(\d{1,5}[a-z]?) ((?:[^\W\d_][\w.-]* ){1,5}?)(street|st|road|rd|avenue|ave|"
                   r"lane|ln|drive|dr|boulevard|blvd|court|ct|way|place|pl)\.?(?: |$)")
_NORDIC = re.compile(r"^([^\W\d_]+(?:gata|vegur|braut|straeti|stigur|sund|vollur|bakki|gardur|"
                     r"gatan|vagen|veien|vej|gade)) (\d{1,4}[a-z]?)(?: |$)")
_SUFFIX = {"st": "street", "rd": "road", "ave": "avenue", "ln": "lane", "dr": "drive",
           "blvd": "boulevard", "ct": "court", "pl": "place"}
BUILDING = 1.6
PARTIAL_BUILDING = 0.7
_UNIT = re.compile(r"^(?:apt|apartment|unit|suite|flat|floor)\.? [\w-]+(?: |$)")


def split_building(place: str) -> tuple[str, str]:
    """Split a folded address into building and locality. Leave ambiguous formats alone."""
    if not any(c.isdigit() for c in place):
        return "", place
    if m := _ROAD.match(place):
        number, street, suffix = m.groups()
        return f"{number} {street}{_SUFFIX.get(suffix, suffix)}", place[m.end():]
    if m := _NORDIC.match(place):
        return f"{m[1]} {m[2]}", place[m.end():]
    return "", place


def _same_locality(a: str, b: str) -> bool:
    if a == b:
        return True
    # One listing can omit the postal code. Two explicit codes must agree.
    if a[:1].isdigit() and b[:1].isdigit():
        return False
    return re.sub(r"^\d+ ", "", a) == re.sub(r"^\d+ ", "", b)


def place_relation(a: str, b: str) -> float | None:
    """How two places bear on one owner: the same town says something, the same country very little, different
    countries count against. None when they can't be compared ('Earth', a blank)."""
    ha, a = split_building(a)
    hb, b = split_building(b)
    ca, cb = _country(a), _country(b)
    if ha or hb:
        if ca and cb and ca != cb:
            return DIFFER["place"] - 0.2
        # A street name may recur in many towns. A postcode alone is not a town.
        a, b = _UNIT.sub("", a), _UNIT.sub("", b)
        ta, tb = ({t for t in _place_tokens(v) if not t.isdigit()} for v in (a, b))
        if ha and ha == hb:
            if ta and tb and _same_locality(a, b):
                return BUILDING
            if not a or not b:
                return PARTIAL_BUILDING
        if not a or not b:
            return None
    else:
        ta, tb = _place_tokens(a), _place_tokens(b)
    if ta & tb:
        return AGREE["place"]
    if ca and cb:
        if ca != cb:
            return DIFFER["place"] - 0.2                                 # different countries
        return 0.3 if not (ta and tb) else DIFFER["place"] + 0.2         # same country, different towns in it
    if ta and tb:
        return DIFFER["place"]                                           # two towns, country unknown
    return None


def work_relation(a: str, b: str) -> float | None:
    """'Northwind' and 'Northwind Labs' agree; 'Reykjavik University' and 'Oslo University' don't just because both
    are universities."""
    ta = {w for w in a.split() if len(w) > 1 and w not in GENERIC}
    tb = {w for w in b.split() if len(w) > 1 and w not in GENERIC}
    if not ta or not tb:
        return None
    return AGREE["work"] if ta & tb else DIFFER["work"]


def compare(a: dict, b: dict, handles: list[str], made: frozenset = frozenset()) -> tuple[float, list[str]]:
    """Log-odds that two sets of facts describe one person, with the reasons."""
    total, why = 0.0, []

    def step(kind: str, score: float, what: str):
        nonlocal total
        total += score
        if score:
            why.append(("same " if score > 0 else "different ") + WORDS[kind] + (f" ({what})" if what else ""))
    for kind in ("email", "phone", "avatar", "link", "record"):
        hit = set(a.get(kind, ())) & set(b.get(kind, ()))
        if hit:
            step(kind, AGREE[kind], "" if kind in ("avatar", "link", "record") else sorted(hit)[0])
        elif kind == "record" and a.get(kind) and b.get(kind):
            step(kind, DIFFER[kind], "")                                # two entries are two people
    if a.get("name") and b.get("name"):
        pairs = [(name_evidence(x, y, handles, made), x, y) for x in a["name"] for y in b["name"]]
        s, x, y = max(pairs)
        clash = min(pairs)
        shorter = set(clash[1].split()) <= set(x.split()) and set(clash[2].split()) <= set(y.split())
        if s > 0 and clash[0] <= -2.0 and not shorter:
            # 'Hlynur Jónsson' fits, but the fuller 'Hlynur Örn Jónsson' rules it out. A shorter form of the matching
            # name ('Helgi Árnason' beside 'Helgi Páll Árnason') rules nothing out.
            s, x, y = clash
        step("name", s, x if s > 0 else f"{x} / {y}")
    _clue_steps(a, b, step)
    _clue_steps(b, a, step)
    for kind in ("work", "born", "place"):
        if a.get(kind) and b.get(kind):
            rel = {"place": place_relation, "born": born_relation}.get(kind, work_relation)
            scored = [(r, x, y) for x in a[kind] for y in b[kind] if (r := rel(x, y)) is not None]
            if scored:
                r, x, y = max(scored)
                if kind == "place" and r in (BUILDING, PARTIAL_BUILDING):
                    detail = x if x == y else f"{x} / {y}"
                    step("building", r, detail if r == BUILDING else split_building(x)[0] + ", locality incomplete")
                elif kind == "place" and r > 0 and x != y and (split_building(x)[0] or split_building(y)[0]):
                    step(kind, r, f"locality only, {x} / {y}")
                else:
                    step(kind, r, x if r > 0 else f"{x} / {y}")
    return total, why


MONTHS = {m: i for i, names in enumerate((
    "january jan januar januari janvier enero tammikuu", "february feb februar februari fevrier febrero helmikuu",
    "march mar marz mars marts marzo maaliskuu", "april apr avril abril huhtikuu", "may mai maj mayo toukokuu",
    "june jun juni juin junio kesakuu", "july jul juli juillet julio heinakuu", "august aug agust augusti aout agosto elokuu",
    "september sep sept septembre septiembre syyskuu", "october oct oktober okt octobre octubre lokakuu",
    "november nov novembre noviembre marraskuu", "december dec desember des dezember dez decembre diciembre joulukuu"), 1)
    for m in names.split()}


def birth_parts(v: str) -> tuple[int | None, int | None, int | None]:
    """(year, month, day) of a birth date in any of the ways pages write it; what it leaves open is None."""
    v = fold(v)
    if m := re.search(r"\b(1[89]\d\d|20\d\d)-(\d\d?)(?:-(\d\d?))?\b", v):
        return int(m[1]), int(m[2]) or None, int(m[3] or 0) or None
    if m := re.search(r"\b(\d\d?)[.\- ](\d\d?)[.\- ](1[89]\d\d|20\d\d)\b", v):
        a, b, year = int(m[1]), int(m[2]), int(m[3])
        if b > 12 >= a:
            return year, a, b
        # '05.03.1980' with dots or dashes is the fifth of March; '05/03/1980' (folded to spaces) could be either
        return (year, b, a) if b <= 12 and (" " not in m[0] or a > 12 or a == b) else (year, None, None)
    year = re.search(r"\b(1[89]\d\d|20\d\d)\b", v)
    month = next((MONTHS[w] for w in re.findall(r"[a-z]+", v) if w in MONTHS), None)
    day = re.search(r"\b(\d\d?)\b", v) if month else None
    return int(year[1]) if year else None, month, int(day[1]) if day and 0 < int(day[1]) < 32 else None


def born_relation(a: str, b: str) -> float | None:
    """'1980-03-05', '5 March 1980' and 'born 1980' are compared by what they say: the same day is telling, the same
    year fits, different years are different people."""
    (ya, ma, da), (yb, mb, db) = birth_parts(a), birth_parts(b)
    if ya and yb and ya != yb:
        # a bare year is often worked out from an age, and then off by one
        return -1.0 if abs(ya - yb) == 1 and not (ma and mb) else DIFFER["born"]
    if ma and mb and (ma, da or db) != (mb, db or da):
        return DIFFER["born"]
    if ya and yb:
        return AGREE["born"] if da and db else 1.5 if ma and mb else 1.0
    return 1.5 if ma and mb and da and db else 0.0 if fold(a) != fold(b) else AGREE["born"]


def _clue_steps(a: dict, b: dict, step) -> None:
    """What a description says (a first name, an age, a half-remembered email) against what a page shows."""
    if b.get("first") and a.get("name"):
        firsts = list(b["first"])
        fits = [n for n in a["name"] if any(_token_same(n.split()[0], f) for f in firsts)]
        step("first", 1.0 if fits else -1.5, (fits or [f"{sorted(a['name'])[0]} / {firsts[0]}"])[0])
    if b.get("years") and a.get("born"):
        lo, hi = (int(x) for x in sorted(b["years"])[0].split("-"))
        years = [int(y) for v in a["born"] for y in re.findall(r"\b(?:19|20)\d\d\b", v)]
        if years:
            off = min(0 if lo <= y <= hi else min(abs(y - lo), abs(y - hi)) for y in years)
            step("years", 2.0 if off == 0 else -0.5 if off <= 2 else -3.0, f"born {years[0]}")
    if b.get("masked") and a.get("email"):
        from panoptes.morsel import masked_match
        masks = b["masked"].values() if isinstance(b["masked"], dict) else b["masked"]    # as written: folding drops '*'
        hit = [e for e in a["email"] for m in masks if masked_match(m, e)]
        step("masked", 3.0 if hit else -1.0, hit[0] if hit else "")


def _names_clash(a: dict, b: dict, handles: list[str], made: frozenset) -> bool:
    """Does any name on one side rule out any name on the other ('Jane Mary Doe' / 'Jane Ruth Doe')? A page that only
    shares a name may join a group only if it fits every name already there."""
    return any(name_evidence(x, y, handles, made) < 0 for x in a.get("name", ()) for y in b.get("name", ()))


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
                address = f.data.get("address")
                if isinstance(address, str) and split_building(fold(address))[0]:
                    p.add("place", address)
                if f.data.get("wikidata"):           # one entry names the person and lists these accounts as theirs
                    p.add("record", f.data["wikidata"])
                    if f.target.kind == "name":
                        p.add("name", f.target.value)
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
        elif f.category == "address" and split_building(fold(f.value))[0]:
            p.add("place", f.value)
        elif f.category == "location" and "gps" not in title.lower() and "time" not in title.lower():
            p.add("place", f.value)
        elif f.category == "profile" and BORN_TITLE.search(title):
            p.add("born", f.value)
        elif f.category == "profile" and WORK_TITLE.search(title):
            p.add("work", f.value)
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
    for e in [e for e, d, _ in list(report.entities.values()) if d == 0] + list(report.targets):
        if e.kind == "phone" and e.value.strip().startswith("+"):
            country = _phone_country(e.value)        # a number you gave says which country, if nothing finer
            if country:
                known.add("place", country)
    clues = report.meta.get("clues")
    if clues:
        from panoptes.morsel import Clues
        c = Clues.from_dict(clues)
        for kind, values in (("name", c.names), ("first", c.first), ("email", c.emails), ("phone", c.phones),
                             ("place", c.places), ("work", c.schools + c.work), ("masked", c.masked)):
            for v in values:
                known.add(kind, v)
        if c.born:
            known.add("years", f"{c.born[0]}-{c.born[1]}")
    for f in list(report.findings.values()):
        if f.data.get("verdict") == "right":
            if f.category in ("email", "phone", "location", "address"):
                known.add({"location": "place", "address": "place"}.get(f.category, f.category), f.value)
            elif f.category == "profile" and NAME_TITLE.search(f.title) and looks_like_name(f.value):
                known.add("name", f.value)
    return known.facts


def _phone_country(number: str) -> str | None:
    try:
        import phonenumbers
        from panoptes.knowledge import COUNTRIES
        cc = phonenumbers.region_code_for_number(phonenumbers.parse(number, None))
    except Exception:
        return None
    return next((name for name, code in COUNTRIES.items() if code == cc), None)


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


def _trust(trust: dict, target: Entity, made: frozenset, words: frozenset = frozenset()) -> float:
    """How far a lead is the subject's own, before its pages are read."""
    t = trust.get(str(target), 0.6)
    h = re.sub(r"[^a-z0-9]", "", fold(target.value)) if target.kind == "username" else ""
    if h and h in words:
        t = min(t, MADE_TRUST)     # just a first name or a surname ('arnadottir'): half the people called that use it
    if h in made:
        # 'jdoe' / 'j.doe' / 'doej': an initial and a surname. 'janedoe': the whole name, still anybody's of that name
        initial = h[1:] in words or h[:-1] in words
        t = min(t, INITIAL_TRUST if initial else MADE_TRUST)
    return t


def home_countries(report: Report) -> set[str]:
    """Countries the records found under the full name put the subject in: competitions for a country, registers, schools. Two sources, or one
    that is fairly sure."""
    from panoptes.knowledge import COUNTRIES
    mine = {e.key() for e, d, _ in list(report.entities.values()) if d == 0 and e.kind == "name" and len(e.value.split()) > 1}
    seen: dict[str, dict[str, float]] = {}
    for f in list(report.findings.values()):
        if f.target.key() not in mine or f.category not in ("record", "profile") or f.data.get("namesake") or f.data.get("too_early") or f.confidence < 0.5:
            continue
        said = str(f.data.get("for_country") or f.data.get("country") or "").strip()
        cc = said.upper() if re.fullmatch(r"[A-Za-z]{2}", said) else COUNTRIES.get(said.lower())
        if cc:
            seen.setdefault(cc, {})
            seen[cc][f.source] = max(seen[cc].get(f.source, 0), f.confidence)
    return {cc for cc, by in seen.items() if len(by) > 1 or max(by.values()) >= 0.7}


def owners(report: Report) -> dict[str, float]:
    """{finding: how likely the page it is from is the subject's own}. A finding's confidence only says that the page shows it."""
    who = resolve(report)
    return {f.key(): o for f in list(report.findings.values()) if f.category in ("account", "alt-account", "profile", "location", "image", "email", "phone")
            and (o := who.of(f)) is not None}


ABROAD = -1.0             # an account reached through a lead that names another country: people move, but more often it is someone else's


def resolve(report: Report) -> Resolution:
    pages = _pages(report)
    res = Resolution()
    if not pages:
        return res
    decided = _verdicts(report)
    handles = sorted({re.sub(r"[^a-z0-9]", "", fold(e.value)) for e, _, _ in list(report.entities.values())
                      if e.kind == "username"})
    words = frozenset(w for e, _, _ in list(report.entities.values()) if e.kind == "name"
                      for w in fold(e.value).split() if len(w) > 2)
    made = frozenset(re.sub(r"[^a-z0-9]", "", fold(e.value)) for e, d, via in list(report.entities.values())
                     if e.kind == "username" and d > 0 and str(via or "").startswith("name:") and "(Wikidata)" not in str(via))
    # pages that say something besides a name and a picture first: they show how many people of that name there are
    told = sorted((p for p in pages.values() if p.facts), key=lambda p: (
        not set(p.facts) - {"name", "avatar", "link"}, -sum(map(len, p.facts.values())), p.key))
    res.blank = [p for p in pages.values() if not p.facts]

    given = _given(report)
    gnames = list(given.get("name", ()))

    def side(facts: dict) -> str | None:
        """'swap' for pages whose name swaps a middle name you gave, 'fit' for pages whose name fits yours."""
        names = facts.get("name", ())
        if not names or not any(len(y.split()) > 2 for y in gnames):
            return None
        if given_name_clash(names, gnames):
            return "swap"
        return "fit" if any(name_evidence(x, y, []) > 0 for x in names for y in gnames) else None

    def apart(a: dict, b: dict) -> bool:
        # 'Helgi Jón Árnason' shares 'Jón' with 'Helgi Páll Jón Árnason', but when you said 'Helgi Páll
        # Árnason' the first is someone else and must not lend his pages to the second
        return {side(a), side(b)} == {"swap", "fit"}

    def joinable(g: Person, v: str | None, facts: dict | None = None) -> bool:
        have = {decided[p.key] for p in g.pages if p.key in decided}
        return not (v and have and v not in have) and not (facts is not None and apart(facts, g.facts))
    for p in told:
        v = decided.get(p.key)
        best, score = None, LOOSE
        for g in res.people:
            s, why = compare(p.facts, g.facts, handles, made)
            if s < score or not joinable(g, v, p.facts):
                continue
            # Evidence enough (people move, so a different town alone doesn't part them) - or only the same name, which
            # lists the page with them as long as nothing at all speaks against it.
            loose_ok = (set(p.facts.get("name", ())) <= set(g.facts.get("name", ()))
                        and not any(w.startswith("different") for w in why)
                        and not _names_clash(p.facts, g.facts, handles, made))
            if (s >= JOIN or loose_ok) and (best is None or s > score or len(g.pages) > len(best.pages)):
                best, score = g, s          # as good a fit with two people of that name: the better-known one
        if best is None:
            best = Person()
            res.people.append(best)
        elif score < JOIN:
            best.loose += 1
        best.take(p)
    merged = True
    while merged and len(res.people) <= 120:                              # groups that turn out to be one person
        merged = False
        for i, a in enumerate(res.people):
            for b in res.people[i + 1:]:
                va = next((decided[p.key] for p in a.pages if p.key in decided), None)
                if compare(a.facts, b.facts, handles, made)[0] >= JOIN and joinable(b, va, a.facts):
                    for p in b.pages:
                        a.take(p)
                    res.people.remove(b)
                    merged = True
                    break
            if merged:
                break

    roots = {e.key() for e, d, _ in list(report.entities.values()) if d == 0} | {t.key() for t in report.targets}
    trust = report.meta.get("trust", {})
    from panoptes.knowledge import confirmed_handles
    sure = {str(e) for e, _ in confirmed_handles(report).values()}
    made -= {re.sub(r"[^a-z0-9]", "", fold(s.split(":", 1)[1])) for s in sure}
    trust = {**trust, **{s: max(0.9, trust.get(s, 0)) for s in sure}}
    logits, priors = [], []
    home = set() if given.get("place") else home_countries(report)
    for g in res.people:
        lo, why = compare(g.facts, given, handles, made)
        swapped = given_name_clash(g.facts.get("name", ()), given.get("name", ()))
        if swapped:       # you gave a middle name and theirs is a different one: someone else, shown but never offered
            lo -= 12.0
            why = [w for w in why if not w.startswith("different name")]
            why.insert(0,f"a different middle name from the name you gave ({swapped[0]} / {swapped[1]})")
        own_handle =any(p.target.key() in roots for p in g.pages)
        hits = sorted({h for p in g.pages if p.target.kind == "name"
                       for h in report.meta.get("clue_hits", {}).get(p.target.value, [])})
        if hits:      # a search of your clues found this name beside them (a snippet, not their page: worth less)
            lo += 0.6 * len(hits)
            why.append(f"found beside your clues ({', '.join(hits)})")
        lo += 1.2 * math.log(max(1, g.tied))
        if g.tied > 1:
            why.append(f"{g.tied} pages agree")
        if g.loose:
            why.append(f"{g.loose + 1 if g.tied == 1 else g.loose} page(s) only share the name: "
                       f"they may be different people called that")
        start = lo
        if own_handle:
            h = max((handle_prior(p.target.value) for p in g.pages if p.target.key() in roots and p.target.kind == "username"),
                    default=0.5)
            lo += math.log(h / (1 - h))
        else:
            t = max(_trust(trust, p.target, made, words) for p in g.pages)      # reached through a lead: as sure as the lead
            lo += math.log(min(0.95, max(0.05, t)) / (1 - min(0.95, max(0.05, t)))) - 0.8
        priors.append(lo - start)
        there = {c for v in g.written.get("place", {}).values() if (c := _country(v))}
        if home and there and not there & home and not own_handle and not any(g.facts.get(k) for k in ("record", "email", "phone")):
            lo += ABROAD
            why.append(f"the page gives another country ({', '.join(sorted(there))}) than the records found under the name ({', '.join(sorted(home))})")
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
                fit, why = compare(g.facts, res.people[lead].facts, handles, made)
                if fit > CONTRADICTS:
                    with_lead = shares[lead] / (1 + math.exp(-(priors[i] + fit + min(0.0, logits[i] - priors[i])))) + alone
                    if with_lead > p:
                        p = with_lead
                        g.why += [f"{w} as the likely subject" for w in why]
                p = max(p, alone)
            g.probability = min(TOP, max(FLOOR, p))
            unexplained = not any(w.startswith(("different", "a different", "you said")) for w in g.why)
            if g.probability < 0.2 and unexplained and lead is not None and i != lead:
                g.why.append(f"less supported than {res.people[lead].label}, the likely subject")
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
            prior *= min(1.0, _trust(trust, p.target, made, words))
        own = (2 * prior + sum(seen)) / (2 + len(seen))
        why = f"the page says nothing about its owner; judged by the handle and its {len(seen)} other telling page(s)"
        if p.key in decided:
            own, why = (TOP, "you said it is them") if decided[p.key] == "right" else (FLOOR, "you said it is someone else")
        res.ownership[p.key] = min(TOP, max(FLOOR, own))
        res.reasons[p.key] = why
    return res
