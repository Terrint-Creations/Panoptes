"""Cooperative mode: a shared, conservative knowledge base that lets sources help each other.

Design rules (so cooperation can't snowball into nonsense):
  1. A fact is *trusted* only if the user supplied it, a single source asserts it with
     confidence >= hint_min_confidence, or two independent sources agree on it.
  2. Trusted facts never create findings by themselves. They only (a) raise the confidence of an
     existing finding that independently contains them, or (b) flag a finding that contradicts them,
     and (c) feed hints to sources (e.g. the default phone region, a person's name for alt checks).
  3. Every adjustment is written into the finding's data (`corroborated_by` / `conflicts_with`),
     so the reason is always visible, and a finding is boosted at most once per fact.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from panoptes.evidence import families, family, independent, page
from panoptes.models import Entity, Finding, Report, combine_confidence

# Sources whose links/emails are declared by the account owner themselves (not inferred).
OWNER_DECLARED = {"github", "platform-profiles", "gravatar", "link-pages", "social-profiles", "pgp-keys"}
NAME_TITLE = re.compile(r"(\bname\b|display name|full name)", re.I)
GENERIC_NAMES = {"admin", "user", "test", "unknown", "anonymous", "me", "official", "real"}


def norm_text(s: str) -> str:
    from panoptes.scripts import keep_letters
    return re.sub(r"\s+", " ", re.sub(r"[^\w@.\- ]+|_", " ", keep_letters(s or ""))).strip()


@dataclass
class Fact:
    kind: str
    value: str
    sources: set[str] = field(default_factory=set)
    confidence: float = 0.0
    user_supplied: bool = False
    lineage: set[tuple[str, str | None]] = field(default_factory=set)

    def trusted(self, threshold: float) -> bool:
        return self.user_supplied or self.confidence >= threshold or self.independent >= 2

    @property
    def independent(self) -> int:
        """Independent evidence: copies of one page, and Panoptes' own pivots, don't add up."""
        return independent(self.lineage)


class Knowledge:
    def __init__(self, threshold: float = 0.85):
        self.on_read = None             # called with each kind of fact somebody asks for
        self.threshold = threshold
        self.facts: dict[tuple[str, str], Fact] = {}

    # ------------------------------------------------------------------ learning
    def add(self, kind: str, value: str, source: str, confidence: float, user_supplied: bool = False,
            where: str | None = None) -> None:
        value = (value or "").strip()
        key = (kind, norm_text(value))
        if not key[1] or len(key[1]) > 120:
            return
        f = self.facts.setdefault(key, Fact(kind, value))
        f.sources.add(source)
        # Stricter than a finding's own lineage: one reader on two sites is one origin here. Pages under one handle
        # aren't independent proof of whose handle it is, and what is trusted decides which leads are followed.
        if family(source):
            f.lineage.add((family(source), where))
        f.confidence = max(f.confidence, confidence)
        f.user_supplied = f.user_supplied or user_supplied

    def add_entity(self, entity: Entity, user_supplied: bool = False, confidence: float = 0.7) -> None:
        """A searched identifier is a fact too - as trusted as the lead that produced it (a name worked out from a
        personal domain at 0.9 is the subject's name; a guessed handle at 0.6 isn't)."""
        self.add(entity.kind, entity.value, "user" if user_supplied else "pivot", 1.0 if user_supplied else confidence,
                 user_supplied)

    def observe(self, f: Finding) -> None:
        """Extract candidate facts from a finding. Only some will ever become trusted."""
        if f.category in ("summary", "insight", "lead"):
            return
        srcs = sorted(f.sources) or [f.source]
        where = page(f.url, f.category)
        if f.category in ("profile", "person") and NAME_TITLE.search(re.sub(r"\(.*?\)", " ", f.title)):
            if len(norm_text(f.value).split()) >= 2:
                from panoptes.names import untitled
                for s in srcs:
                    self.add("name", untitled(f.value), s, f.confidence, where=where)
        if f.category == "location" or (f.category == "profile" and "location" in f.title.lower()):
            for s in srcs if not no_place(f.value) else ():
                self.add("location", f.value, s, f.confidence * 0.9, where=where)
        owner = bool(set(srcs) & OWNER_DECLARED)
        for p in f.pivots:
            if p.kind in ("email", "domain", "username", "phone"):
                conf = f.confidence if owner else f.confidence * 0.8
                for s in srcs:
                    self.add(p.kind, p.value, s, conf, where=where)
        if f.category == "email" and "@" in f.value:
            for s in srcs:
                self.add("email", f.value, s, f.confidence, where=where)

    # ------------------------------------------------------------------ querying
    def trusted(self, kind: str) -> list[Fact]:
        if self.on_read is not None:
            self.on_read(kind)
        return [f for (k, _), f in self.facts.items() if k == kind and f.trusted(self.threshold)]

    def trusted_values(self, kind: str) -> list[str]:
        return [f.value for f in sorted(self.trusted(kind), key=lambda f: (-f.independent, -f.confidence))]

    def best_name(self) -> str | None:
        names = self.trusted_values("name")
        return names[0] if names else None

    def country_code(self) -> str | None:
        """Best early guess of the subject's country: a trusted phone, a country named in a place, a name that is clearly from
        one country (an Icelandic patronymic), a town, and last a name that only hints at one."""
        return next(iter(self.countries()), None)

    def countries(self, hints: bool = True) -> list[str]:
        """Every country something trusted ties the subject to, the surest first. Somebody called Jónsdóttir who lives in
        Copenhagen is in Iceland's registers and in Denmark's. `hints`: also one the name only hints at (a Hansen is as
        likely Norwegian as Danish, or American)."""
        from panoptes.sources.synthesis import _name_origin
        places = self.trusted_values("location")
        origins = [o for n in self.trusted_values("name") if (o := _name_origin(n))]
        found = [self.phone_country(), *(_named_country(p) for p in places), *(cc for cc, w in origins if w >= 0.6),
                 *(country_of(p) for p in places), *(cc for cc, w in origins if w < 0.6 and (hints or w >= 0.4))]
        return list(dict.fromkeys(cc for cc in found if cc))

    def phone_country(self) -> str | None:
        try:
            import phonenumbers
            for ph in self.trusted_values("phone"):
                if not ph.strip().startswith("+"):
                    continue                       # a number without a country code doesn't say which country
                num = phonenumbers.parse(ph, None)
                cc = phonenumbers.region_code_for_number(num)
                if cc:
                    return cc
        except Exception:
            pass
        return None

    def evidence_in(self, text: str, exclude_username: str | None = None,
                    exclude_value: str | None = None, from_sources: set[str] | None = None) -> list[str]:
        """Trusted facts that *independently* appear in a piece of text (bio, page title, metadata).

        A fact never corroborates the finding it came from: facts equal to `exclude_value`, or known only
        from `from_sources` (the finding's own sources), are ignored. User-supplied facts always count."""
        t = " " + norm_text(text) + " "
        own = norm_text(exclude_value or "")
        hits = []

        def independent(fact: Fact) -> bool:
            # Corroboration must come from a *different* source than the finding's own. The same value from
            # another platform (GitHub name == Mastodon name) is exactly what independent evidence looks like.
            others = families(fact.sources) - families(from_sources or ())
            if own and norm_text(fact.value) == own:
                return bool(others) or (fact.user_supplied and not from_sources)
            return fact.user_supplied or not from_sources or bool(others)

        for fact in self.trusted("name"):
            n = norm_text(fact.value)
            if len(n) >= 5 and f" {n} " in t and independent(fact):
                hits.append(f"name '{fact.value}'")
        for kind in ("email", "domain"):
            for fact in self.trusted(kind):
                v = norm_text(fact.value)
                if len(v) >= 5 and v in t and independent(fact):
                    hits.append(f"{kind} '{fact.value}'")
        raw = " " + (text or "").lower() + " "
        for fact in self.trusted("username"):
            v = fact.value.lower()
            if exclude_username and norm_text(v) == norm_text(exclude_username):
                continue
            # Only explicit references: "@handle" or ".../handle". A word in a display name is not a mention.
            if len(v) >= 4 and re.search(rf"(?:@|/){re.escape(v)}(?![a-z0-9_.\-])", raw) and independent(fact):
                hits.append(f"username '{fact.value}'")
        return hits

    def name_conflict(self, display: str) -> str | None:
        """A different person's full name: the surname differs from every trusted name's surname.

        Sharing a first or middle name ("Anna Smith" vs "Maria Anna Jones") is NOT a match -
        given names are common; surnames (and Icelandic patronymics) are what identify a person."""
        from panoptes.names import spelling, untitled
        display = untitled(display)
        known = self.user_names() or self.trusted_values("name")
        if any(_written_otherwise(display, n) for n in known):
            return None              # 'Son HeungMin(손흥민)' and 'Heung Min Son' are 손흥민
        d = norm_text(display).split()
        names = [norm_text(n).split() for n in known]
        if len(d) < 2 or not names or set(d) & GENERIC_NAMES:
            return None
        for n in names:
            if len(n) >= 2 and spelling(d[-1]) == spelling(n[-1]):
                return None          # same surname
            if len(n) >= 2 and d[:2] == n[:2]:
                return None          # same first two names ('Jane Doe Photography', 'Jane Doe Smith')
            if set(d) <= set(n):
                return None          # a shortened form of the known name
            if _extends(d, n):
                return None          # the known name and more: a middle name, patronymic or initial
        return " ".join(display.split())

    def fuller_name(self, display: str) -> str | None:
        """The trusted name that `display` extends (more parts, nothing contradicting), if any."""
        from panoptes.names import untitled
        shown = untitled(re.split(r"\s\(@", display)[0])
        if not looks_like_name(shown):
            return None                       # a job, a brand, an initial - not a fuller name
        d = norm_text(shown).split()
        # a platform that cuts names short ('Jane Doe Smi' next to 'Jane Doe Smith') shows a truncation
        for (kind, other), _fact in self.facts.items():
            o = norm_text(other).split()
            if kind == "name" and len(o) == len(d) and o[:-1] == d[:-1] and o[-1] != d[-1] and o[-1].startswith(d[-1]):
                return None
        from panoptes.names import is_quoted
        for n in self.trusted_values("name"):
            if _extends(d, norm_text(n).split()) and not is_quoted(n):
                return n
        return None

    def user_names(self) -> list[str]:
        return [f.value for (k, _), f in self.facts.items() if k == "name" and f.user_supplied]

    def name_tokens(self) -> set[str]:
        toks = set()
        for n in self.trusted_values("name"):
            toks |= set(norm_text(n).split())
        return toks


COUNTRIES = {
    "iceland": "IS", "island": "IS", "ísland": "IS", "norway": "NO", "norge": "NO", "sweden": "SE", "sverige": "SE",
    "denmark": "DK", "danmark": "DK", "finland": "FI", "suomi": "FI", "faroe islands": "FO", "greenland": "GL",
    "united kingdom": "GB", "uk": "GB", "england": "GB", "scotland": "GB", "wales": "GB", "northern ireland": "GB",
    "ireland": "IE", "united states": "US", "usa": "US", "u.s.": "US", "america": "US", "canada": "CA",
    "mexico": "MX", "brazil": "BR", "argentina": "AR", "chile": "CL", "colombia": "CO", "peru": "PE",
    "germany": "DE", "deutschland": "DE", "france": "FR", "spain": "ES", "españa": "ES", "portugal": "PT",
    "italy": "IT", "italia": "IT", "netherlands": "NL", "holland": "NL", "belgium": "BE", "switzerland": "CH",
    "austria": "AT", "poland": "PL", "polska": "PL", "czechia": "CZ", "czech republic": "CZ", "slovakia": "SK",
    "hungary": "HU", "romania": "RO", "bulgaria": "BG", "greece": "GR", "turkey": "TR", "türkiye": "TR",
    "ukraine": "UA", "russia": "RU", "estonia": "EE", "latvia": "LV", "lithuania": "LT", "croatia": "HR",
    "serbia": "RS", "slovenia": "SI", "israel": "IL", "egypt": "EG", "south africa": "ZA", "nigeria": "NG",
    "kenya": "KE", "morocco": "MA", "india": "IN", "pakistan": "PK", "bangladesh": "BD", "china": "CN",
    "japan": "JP", "south korea": "KR", "korea": "KR", "taiwan": "TW", "hong kong": "HK", "singapore": "SG",
    "malaysia": "MY", "indonesia": "ID", "philippines": "PH", "thailand": "TH", "vietnam": "VN",
    "australia": "AU", "new zealand": "NZ", "united arab emirates": "AE", "uae": "AE", "saudi arabia": "SA",
    "luxembourg": "LU", "malta": "MT", "cyprus": "CY",
}


NOT_NAME_WORDS = {
    "photographer", "photography", "photo", "photos", "studio", "studios", "official", "music", "art", "arts",
    "artist", "design", "designer", "designs", "films", "film", "media", "commercial", "stock", "tv", "channel",
    "page", "blog", "shop", "store", "productions", "production", "records", "the", "and", "by", "on", "at", "of",
    "official", "real", "team", "group", "club", "fan", "fans", "news", "gaming", "games", "games", "dev", "developer",
    "consulting", "consultant", "agency", "company", "ltd", "inc", "llc", "ehf", "gmbh", "ab", "as", "photographie",
    "fotografie", "fotografi", "foto", "ljósmyndari", "ljosmyndari", "videography", "video", "videos", "podcast",
    "coach", "coaching", "author", "writer", "dj", "mc", "mr", "mrs", "ms", "dr", "official", "account", "vlog",
}


def _written_otherwise(display: str, known: str) -> bool:
    """Could `display` be `known` in another alphabet? True for the same name, and when the two can't be told apart that way:
    a family name that agrees, or an Arabic or Hebrew name whose consonants do."""
    from panoptes.scripts import may_be_the_same
    return may_be_the_same(display, known)


def looks_like_name(text: str) -> bool:
    """A person's name: 2-5 words, letters only, no initials, none of them a job, brand or filler word.
    'Jane Mary Doe' yes; 'Jane Doe Photographer', 'Jane D.', 'Jane Doe | Studio' no."""
    from panoptes.scripts import east_asian_name
    words = re.split(r"\s+", re.sub(r"\s\(@.*$", "", text.strip()))
    if not text.isascii() and east_asian_name(words[0]) and len(words) == 1:
        return True
    if not 2 <= len(words) <= 5:
        return False
    for w in words:
        core = w.strip(".,'’-")
        if len(core) < 2 or not re.fullmatch(r"[^\W\d_]+(?:[-'’][^\W\d_]+)*", core) or core.lower() in NOT_NAME_WORDS:
            return False
    return True


_COUNTRY_NAMES = sorted(COUNTRIES.items(), key=lambda x: -len(x[0]))


_NO_PLACE = re.compile(r"""(the\s+)?(everywhere|nowhere|anywhere|somewhere|here|there|earth|planet\s+earth|world(wide)?|global|universe|multiverse|metaverse|internet|
    online|cyberspace|web|the\s+cloud|cloud|space|outer\s+space|moon|mars|heaven|hell|home|my\s+(room|house|head|bed)|your\s+\w+|in\s+your\s+.+|behind\s+you|
    remote|unknown|none|n/?a|null|void|127\.0\.0\.1|localhost|/dev/null|
    везде|нигде|весь\s+мир|мир|земля|планета\s+земля|интернет|космос|дома|скрыто|всюди|ніде|світ|
    überall|nirgendwo|welt|erde|partout|nulle\s+part|monde|terre|en\s+todas\s+partes|mundo|tierra|em\s+todo\s+lugar|terra|ovunque|mondo|
    alls\s+staðar|hvergi|jörðin|heima|internetið|överallt|jorden|överallt|overalt|verden|wszędzie|świat|ziemia|dünya|her\s+yer|
    地球|世界|宇宙|どこか|どこでも|ネット|日本のどこか|火星|全球|互联网|网络|지구|우주|어딘가|인터넷)[\s.!…~🌍🌎🌏🌐❤♥️]*""", re.I | re.X)


# 'The 27th Prime Minister of Australia': what somebody is, not where
_AN_OFFICE = re.compile(r"\b(prime minister|president|senator|minister|mayor|governor|ambassador|chancellor|founder|author|singer|actor|actress|official (page|account)|spokes\w+) (of|for|and|at)\b", re.I)


def names_office(text: str) -> bool:
    """'Mayor of Testville' written where a place is asked for."""
    return bool(_AN_OFFICE.search(text or ""))


def no_place(text: str) -> bool:
    """'Everywhere', 'Planet Earth', 'Везде', '地球': what people write when they don't say where they are."""
    return bool(_AN_OFFICE.search(text or "") or _NO_PLACE.fullmatch((text or "").strip(" .,🌍🌎🌏🌐📍✨-")))


def country_of(place: str) -> str | None:
    """ISO code of the country a place is in, when the text says so ('Reykjavik, Iceland') or its town leaves no doubt
    ('Karlavägen 68, 114 59 Stockholm')."""
    return _named_country(place) or _town_country(place)


def _named_country(place: str) -> str | None:
    t = " " + re.sub(r"[^\w.' ]+", " ", place.lower()) + " "
    for name, cc in _COUNTRY_NAMES:
        if f" {name} " in t:
            return cc
    return None


_US_STATE = re.compile(r",\s*(?:A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|"
                       r"W[AIVY])(?:\s+\d{5}(?:-\d{4})?)?\s*$")


@lru_cache(maxsize=1)
def _towns() -> dict[str, str]:
    """Town -> country, for names that leave no doubt (built from GeoNames by packaging/build_places.py)."""
    import json
    from pathlib import Path
    try:
        data = json.loads((Path(__file__).parent / "assets" / "places.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {town: cc for cc, towns in data.items() for town in towns.split("|")}


@lru_cache(maxsize=4096)
def _town_country(place: str) -> str | None:
    """'Karlavägen 68, 114 59 Stockholm' -> SE. Only the whole last part of the place counts, so a street named after a
    town says nothing."""
    from panoptes.names import plain
    if _US_STATE.search(place):
        return "US"
    part = place.rsplit(",", 1)[-1]
    words = re.findall(r"[^\W\d_]+", plain(re.sub(r"\b\w*\d\w*\b", " ", part)))
    if len(words) > 1 and len(words[-1]) == 1:
        words.pop()                              # 'København V', 'Nykøbing M': a district letter
    return _towns().get(" ".join(words)) if words else None


def _extends(longer: list[str], known: list[str]) -> bool:
    """'Jane Mary Doe' / 'Jane Doe Smith' / 'Jane Doe S.' all extend 'Jane Doe': every part of the known name is
    there, in order, and the extra parts are names or initials. That's the same person's fuller name."""
    if len(known) < 2 or len(longer) <= len(known):
        return False
    i = 0
    for w in longer:
        if i < len(known) and (w == known[i] or (len(w) == 1 and known[i].startswith(w))):
            i += 1
    return i == len(known)


def _host(url: str | None) -> str:
    from urllib.parse import urlparse
    h = (urlparse(url or "").hostname or "").lower().removeprefix("www.")
    return ".".join(h.split(".")[-2:]) if h else ""


def ambiguous_handles(report: Report) -> set[str]:
    """Usernames that clearly belong to several different people (common handles like 'anna' or 'ken').

    Signals: account profiles naming people with no name in common, or an enormous number of hits."""
    out = set()
    by_entity: dict[str, list[set[str]]] = {}
    counts: dict[str, int] = {}
    own = {w for e, d, _ in report.entities.values() if e.kind == "name" and d == 0
           for w in norm_text(e.value).split() if len(w) >= 3}
    for f in report.findings.values():
        t = str(f.target)
        if f.target.kind != "username":
            continue
        if f.category == "account":
            counts[t] = counts.get(t, 0) + 1
        title = re.sub(r"\(.*?\)", " ", f.title)
        # page titles are mostly site boilerplate; only the "Jane Doe (@jd) on X" form names a person
        titled = "display title" in title.lower() and re.match(r"^[^()@|]{2,60}\s\(@", f.value)
        if f.category == "alias" or (f.category == "profile" and (NAME_TITLE.search(title) or titled)):
            shown = re.split(r"\s\(@", f.value)[0]
            words = norm_text(shown).split()
            # Words that are part of the handle itself ('johansson' in 'kjohansson') say nothing about *which*
            # person it is - only the rest of the name tells namesakes apart.
            handle = re.sub(r"[^a-z0-9]", "", norm_text(f.target.value))
            toks = {w for w in words if len(w) >= 2 and w not in handle}
            if len(words) >= 2 and toks:
                by_entity.setdefault(t, []).append(toks)
    for t, names in by_entity.items():
        groups: list[set[str]] = []
        for n in names:
            for g in groups:
                if g & n:
                    g |= n
                    break
            else:
                groups.append(set(n))
        # One person often shows a different name or nickname per platform, so two name groups only mean
        # different people when neither is the subject's own name; three or more always do.
        subject = any(g & own for g in groups)
        if len(groups) >= 3 or (len(groups) == 2 and not subject):
            out.add(t)
    out |= {t for t, n in counts.items() if n >= 150}
    return out


def corroborated_hosts(report: Report) -> dict[str, set[str]]:
    """For each handle, the platforms whose account for it is independently tied to the subject."""
    out: dict[str, set[str]] = {}
    for f in report.findings.values():
        if f.url and f.data.get("corroborated_by"):
            out.setdefault(str(f.target), set()).add(_host(f.url))
    return out


def owned(report: Report, f: Finding, ambiguous: set[str], tied: dict | None = None) -> bool:
    """Can we trust that this finding is about the subject (for following its leads)? Going through a whole report, pass the
    same empty dict as `tied` each time: the report is then read once instead of once per finding."""
    t = str(f.target)
    if t not in ambiguous:
        return True
    if f.data.get("corroborated_by"):
        return True
    if not f.url:
        return False
    if tied is None:
        tied = {}
    if "" not in tied:
        tied.update(corroborated_hosts(report), **{"": set()})
    return _host(f.url) in tied.get(t, ())


LINKING_EVIDENCE = ("name '", "email '", "phone '", "domain '", "username '", "same face as")


def full_name_match(shown: str, wanted: str) -> bool:
    """The same name in full, middle name included: 'Helgi Páll Árnason' for 'Helgi Pall Arnason'. Three names that all
    agree are rare together, unlike a first name and a surname."""
    a, b = norm_text(shown).split(), norm_text(wanted).split()
    return len(a) >= 3 and len(b) >= 3 and all(len(x) > 1 for x in a + b) and (
        a == b or sorted(a) == sorted(b) or (a[0] == b[0] and a[-1] == b[-1] and len(set(a) & set(b)) >= 3
                                             and (set(a) <= set(b) or set(b) <= set(a))))


def confirmed_handles(report: Report) -> dict[tuple, tuple[Entity, str]]:
    """Usernames that are the subject's for certain: an account under that name shows the subject's whole name, or the
    subject's own email, phone or website. These are searched as thoroughly as what you typed."""
    own = [e.value for e, d, _ in list(report.entities.values()) if d == 0 and e.kind == "name"]
    own += [t.value for t in report.targets if t.kind == "name"]
    out: dict[tuple, tuple[Entity, str]] = {}
    wrong: set[tuple] = set()
    for f in list(report.findings.values()):
        title = re.sub(r"\(.*?\)", " ", f.title)
        shown = f.data.get("display_name") or f.data.get("matched_name") or (
            f.value if f.category == "profile" and NAME_TITLE.search(title) else "")
        if f.target.kind == "username":
            # Facebook opens 'anna.b.smith' for 'annabsmith' too: the page's own address says which handle is theirs
            if f.url and f.target.value.lower() not in f.url.lower():
                continue
            handles = [f.target]
        elif f.category == "account" and f.data.get("handle"):
            handles = [Entity("username", str(f.data["handle"]).split("@")[0])]
        else:
            continue
        if f.data.get("verdict") == "wrong":
            wrong |= {h.key() for h in handles}
            continue
        # an account number is not a name anybody goes by
        handles = [h for h in handles if len(h.value) >= 3 and not h.value.isdigit()]
        if shown and any(full_name_match(str(shown), n) for n in own):
            why = f"{title.strip()} shows the full name"
        elif f.category in ("account", "profile", "email") and any(
                "(the subject's own)" in str(x) or str(x).startswith(("email '", "phone '")) for x in f.data.get("corroborated_by") or []):
            why = f"{title.strip()} shows the subject's own contact details"
        else:
            continue
        for h in handles:
            out.setdefault(h.key(), (h, why))
    return {k: v for k, v in out.items() if k not in wrong}


RELATIVE = re.compile(r"\b(mother|father|parents?|brother|sister|siblings?|child|children|son|daughter|spouse|wife|"
                      r"husband|partner|relatives?|family)\b", re.I)


def relatives(report: Report) -> set[str]:
    """Names followed because they are the subject's family. Their pages name the subject, as a mother's page names
    her child, which ties the two people together but never makes them one."""
    own = [e.value for e, d, _ in report.entities.values() if d == 0 and e.kind == "name"]
    out = set()
    for e, d, via in report.entities.values():
        if d and e.kind == "name" and via and RELATIVE.search(str(via).rsplit("\u2192", 1)[-1]):
            if not any(norm_text(e.value) == norm_text(n) for n in own):
                out.add(str(e))
    return out


ORGANISATION = re.compile(r"\b(employer|works? at|educat\w+|school|universit\w+|studie\w+|member\w*|affiliat\w+)\b", re.I)


def employers(report: Report) -> set[str]:
    """Organisations followed because the subject works, studied or is a member there. Their address, phone and accounts
    are their own. (A company the subject owns or runs is not among these: its address is often theirs.)"""
    if any(d == 0 and e.kind == "company" for e, d, _ in list(report.entities.values())):
        return set()
    return {str(e) for e, d, via in list(report.entities.values())
            if d and e.kind == "company" and via and ORGANISATION.search(str(via).rsplit("\u2192", 1)[-1])}


def doubtful_entities(report: Report) -> set[str]:
    """Entities that can't be trusted to be the subject: guessed/low-trust pivots, or pivots whose profiles name
    a different person - unless something independently ties them to the subject.

    Typical cases: a username generated from the subject's name, a display-name alias, an alt candidate."""
    conflicted, corroborated = set(), set()
    for f in report.findings.values():
        if f.data.get("conflicts_with"):
            conflicted.add(str(f.target))
        ev = f.data.get("corroborated_by") or []
        own_contact = any("the subject's own" in str(e) for e in ev)
        if (f.category != "email" or own_contact) and any(str(e).startswith(LINKING_EVIDENCE) for e in ev):
            corroborated.add(str(f.target))
    corroborated |= {str(e) for e, _ in confirmed_handles(report).values()}
    roots = {str(e) for e, d, _ in report.entities.values() if d == 0}
    speculative = set(report.meta.get("speculative", []))
    trust = report.meta.get("trust", {})
    low_trust = {k for k, t in trust.items() if t < 0.8}
    # conflicts beat corroboration: a profile naming someone else outweighs a shared detail
    strong_conflict = {t for t in conflicted
                       if len({f.title for f in report.findings.values() if str(f.target) == t and f.data.get("conflicts_with")}) >= 2}  # two sites, not one twice
    return ((conflicted | speculative | low_trust) - corroborated - roots) | (strong_conflict - roots) | relatives(report)


def crosscheck(report: Report, kb: Knowledge) -> list[Finding]:
    """Raise confidence of findings that independently contain trusted facts; flag contradictions.

    Returns the findings that changed (already updated in place)."""
    changed = []
    for f in list(report.findings.values()):
        if f.category not in ("account", "profile", "email", "related-domain") or f.confidence >= 0.97:
            continue
        text = " ".join(str(x) for x in (f.title, f.value, f.data.get("page_title", ""), f.data.get("page_desc", ""),
                                         f.data.get("display_name", "")))
        own = f.target.value if f.target.kind == "username" else None
        hits = [h for h in kb.evidence_in(text, exclude_username=own, exclude_value=f.value,
                                          from_sources=set(f.sources) - {"cross-check"})
                if h not in f.data.get("corroborated_by", [])]
        if own:
            handle = re.sub(r"[^a-z0-9]", "", own.lower())
            # A handle generated from the name ("jane-testman") trivially "contains" the name - not evidence.
            hits = [h for h in hits if not (h.startswith("name ") and all(
                tok in handle for tok in norm_text(h[6:-1]).split()))]
        if f.target.kind != "username":
            hits = [h for h in hits if norm_text(f.target.value) not in h]
        if hits:
            f.data.setdefault("corroborated_by", []).extend(hits)
            for _ in hits[:2]:
                f.confidence = combine_confidence(f.confidence, 0.6)
            f.sources.add("cross-check")
            changed.append(f)
        display = f.data.get("display_name") or (f.value if f.category == "profile" and NAME_TITLE.search(re.sub(r"\(.*?\)", " ", f.title)) else "")
        fuller = kb.fuller_name(display) if display else None
        if fuller and "fuller name" not in " ".join(f.data.get("corroborated_by", [])):
            # 'Jane Mary Doe' on the subject's own account: the same person's fuller name - a sharper lead
            f.data.setdefault("corroborated_by", []).append(f"fuller name of '{fuller}'")
            f.confidence = combine_confidence(f.confidence, 0.5)
            if not any(p.kind == "name" for p in f.pivots):
                f.pivots = list(f.pivots) + [Entity("name", " ".join(display.split()))]
            changed.append(f)
        if display and not f.data.get("conflicts_with"):
            other = kb.name_conflict(display)
            if other:
                f.data["conflicts_with"] = f"profile name '{other}' differs from known name '{kb.best_name()}'"
                f.confidence *= 0.8
                changed.append(f)
    changed += _place_corroboration(report, kb)
    changed += _image_corroboration(report)
    changed += _shows_subject_contact(report, kb)
    changed += _namesake_listings(report, kb)
    changed += _before_birth(report)
    changed += _says_yes_to_all(report)
    _same_record(report)
    return changed


def _says_yes_to_all(report: Report) -> list[Finding]:
    """Nobody signs up as 'jane.doe', 'janedoe' and 'jane_doe' on one site: a site that has three handles guessed from one name answers yes
    to any handle. The accounts stay listed, as the weak leads they are."""
    guessed = set(report.meta.get("speculative", []))
    sites: dict[str, list[Finding]] = {}
    for f in report.findings.values():
        if f.category == "account" and str(f.target) in guessed and not f.data.get("corroborated_by") and not f.data.get("display_name"):
            sites.setdefault(f.title, []).append(f)
    out = [f for fs in sites.values() if len({f.target.value.lower() for f in fs}) >= 3 for f in fs if not f.data.get("says_yes_to_all")]
    for f in out:
        f.confidence = min(f.confidence, 0.15)
        f.data.update(says_yes_to_all=True, note="this site shows a page for every handle guessed from the name, so it proves little")
    return out


def _before_birth(report: Report) -> list[Finding]:
    """An archive's record from before the subject was born is about somebody else of the name. Often the birth year is found later than the record."""
    old = [f for f in report.findings.values() if f.data.get("archive") and not f.data.get("before_birth") and re.match(r"\d{4}", str(f.data.get("date") or ""))]
    if not old:
        return []
    from panoptes.sources.education import born_year
    born = born_year(type("Seen", (), {"report": report}))
    out = [f for f in old if born and int(str(f.data["date"])[:4]) < born]
    for f in out:
        f.confidence = min(f.confidence, 0.1)
        f.data.update(before_birth=True, note=f"from {str(f.data['date'])[:4]}, before the subject was born ({born}): somebody else of the name")
    return out


def _same_record(report: Report) -> None:
    """What ties one line of a Wikidata entry to the subject ties the whole entry: the relatives, employers and dates on it are
    as much theirs as the description that names them."""
    entries: dict[tuple, list[Finding]] = {}
    for f in report.findings.values():
        if f.data.get("wikidata") and "wikidata" in f.sources:
            entries.setdefault((str(f.target), f.data["wikidata"]), []).append(f)
    for group in entries.values():
        proof = list(dict.fromkeys(str(x) for f in group for x in f.data.get("corroborated_by") or []))
        for f in group if proof else ():
            f.data["corroborated_by"] = list(proof)


def _namesake_listings(report: Report, kb: Knowledge) -> list[Finding]:
    """Directory listings found by a shorter name, judged again once the subject's fuller name is known: 'Jane Doe
    Smith' isn't the subject 'Jane Doe Brown', even though both came up for 'Jane Doe'."""
    known = [norm_text(n).split() for n in kb.trusted_values("name")]
    changed = []
    for f in report.findings.values():
        listed = f.data.get("listed_name")
        if not listed or f.data.get("namesake"):
            continue
        s, searched = norm_text(listed).split(), norm_text(f.target.value).split()
        for k in known:
            if _extends(k, searched) and _extends(s, searched) and set(k) != set(s) and not _extends(s, k):
                # marks just this finding (not its whole entity: the searched name is still the subject's)
                f.data["namesake"] = f"listed as '{listed}', the subject is '{' '.join(k)}'"
                f.confidence = round(f.confidence * 0.4, 3)
                changed.append(f)
                break
    return changed


def _shows_subject_contact(report: Report, kb: Knowledge) -> list[Finding]:
    """Another site that lists the subject's own email or phone (a company website, a profile page) is tied to the
    subject - the same address on two sites is one of the strongest links there is."""
    own = {norm_text(v) for kind in ("email", "phone") for v in kb.trusted_values(kind)}
    if not own:
        return []
    changed = []
    for f in report.findings.values():
        if f.category not in ("email", "phone") or norm_text(f.value) not in own or norm_text(f.target.value) in own:
            continue
        note = f"email '{f.value}' (the subject's own)" if f.category == "email" else f"phone '{f.value}' (the subject's own)"
        if note in f.data.get("corroborated_by", []):
            continue
        f.data.setdefault("corroborated_by", []).append(note)
        f.sources.add("cross-check")
        changed.append(f)
    return changed


def _norm_url(u: str) -> str:
    return re.sub(r"^https?://(www\.|m\.|en\.)?", "", (u or "").lower()).split("?")[0].rstrip("/")


def _image_corroboration(report: Report) -> list[Finding]:
    """The same face (or the same, not widely published, picture) on two profiles links them. When one of them is
    already the subject's, the other - e.g. a Facebook page found only by a name match - is corroborated."""
    import ast
    accounts: dict[str, list[Finding]] = {}
    for f in report.findings.values():
        if f.category in ("account", "alt-account") and f.url:
            accounts.setdefault(_norm_url(f.url), []).append(f)
    pairs: list[tuple[str, str, str, float]] = []
    for f in report.findings.values():
        if f.category == "face-match" and f.data.get("a") and f.data.get("b"):
            pairs.append((f.data["a"], f.data["b"], "same face", 0.75))
        elif f.category == "image-link" and str(f.data.get("widely_published")).lower() != "true":
            places = f.data.get("places") or []
            if isinstance(places, str):
                try:
                    places = ast.literal_eval(places)
                except (ValueError, SyntaxError):
                    places = []
            pairs += [(a, b, "same profile picture", 0.6) for i, a in enumerate(places) for b in places[i + 1:]]
    changed = []
    guesses = set(report.meta.get("speculative", []))
    for a, b, how, weight in pairs:
        if _norm_url(a) == _norm_url(b):
            continue                      # two addresses of the same profile, not two profiles
        for x, y in ((a, b), (b, a)):
            # the anchor must be the subject's own: not a namesake match, and not an account of a guessed handle
            anchors = [g for g in accounts.get(_norm_url(y), []) if g.confidence >= 0.85
                       and "name match" not in g.title and "same persona" not in g.title
                       and str(g.target) not in guesses]
            if not anchors:
                continue
            note = f"{how} as the subject's {anchors[0].title} profile"
            for g in accounts.get(_norm_url(x), []):
                if note in g.data.get("corroborated_by", []):
                    continue
                g.data.setdefault("corroborated_by", []).append(note)
                g.confidence = combine_confidence(g.confidence, weight)
                g.sources.add("cross-check")
                changed.append(g)
    return changed


def _place_corroboration(report: Report, kb: Knowledge) -> list[Finding]:
    """An account found only because its display name matches (a possible namesake) becomes more credible when the
    place it shows agrees with where the subject is already known to be. Weaker than a shared email or handle, so it
    raises confidence but doesn't on its own make the account the subject's."""
    places = [set(t for t in norm_text(v).split() if len(t) > 3) for v in kb.trusted_values("location")]
    cc = (kb.country_code() or "").lower()
    if not places and not cc:
        return []
    locs: dict[str, list[Finding]] = {}
    for f in report.findings.values():
        if f.category == "location" and f.url:
            locs.setdefault(f.url, []).append(f)
    changed = []
    for f in list(report.findings.values()):
        if f.category != "account" or "name match" not in f.title or not f.url:
            continue
        if any(str(x).startswith("location '") for x in f.data.get("corroborated_by", [])):
            continue
        for loc in locs.get(f.url, []):
            toks = set(norm_text(loc.value).split())
            hit = next((" ".join(sorted(p)) for p in places if p and p & toks), None) or (cc if cc and cc in toks else None)
            if hit:
                f.data.setdefault("corroborated_by", []).append(f"location '{loc.value}' matches the subject's ({hit})")
                f.confidence = combine_confidence(f.confidence, 0.5)
                f.sources.add("cross-check")
                changed.append(f)
                break
    return changed
