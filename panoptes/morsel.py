"""Morsels: whatever you know about someone, in your own words.

"Anna, climbs, around Bergen, went to NTNU, maybe annak_92, born about 1992" is read into clues. Exact identifiers
(emails, numbers, handles, links, full names) are searched like anything typed in the search box. The loose ones (a
first name, a town, a school or workplace, hobbies, an age, a half-remembered email like j***@g***.com) can't be
searched alone; they are searched together ("Anna" Bergen climbing) and every person found is scored against all of
them. What comes back is a ranked list of candidates, never one forced answer."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from panoptes.models import Entity

CUES = re.compile(r"\b(maybe|probably|perhaps|possibly|around|about|approx|lives?|living|works?|working|went to|studies|"
                  r"studied|goes to|plays?|likes?|loves?|into|from|born|aged?|years? old|named|called|handle|username|"
                  r"nickname|email|phone|number|her|his|their|she|he|they)\b", re.I)
# cue words in English and in the languages Panoptes' users most often write in (Icelandic, Norwegian/Danish,
# Swedish, German, Spanish, French)
PLACE_CUE = re.compile(r"\b(?:in|around|near|from|lives? in|living in|based in|moved to|grew up in|"
                       r"býr í|býr á|frá|ólst upp í|bor i|bor på|fra|från|wohnt in|aus|vive en|de|habite à|habite a)\s+"
                       r"([A-ZÀ-Þ][\w'’\-]+(?:[ \-][A-ZÀ-Þ][\w'’\-]+){0,2})")
SCHOOL_CUE = re.compile(r"\b(?:went to|goes to|studie[sd] at|studying at|student at|graduated from|attended|alumn\w* of|"
                        r"lærði í|lærði við|stundar nám við|nemi í|nemandi í|var í|studerer ved|studerte ved|"
                        r"studerar vid|studerade vid|studiert an|studierte an|estudia en|estudió en|étudie à|"
                        r"a étudié à)\s+"
                        r"([A-ZÀ-Þ0-9][\w&'’.\-]+(?:\s+(?:[A-ZÀ-Þ][\w&'’.\-]*|of|and|for)){0,5})")
WORK_CUE = re.compile(r"\b(?:works? (?:at|for)|working (?:at|for)|employed (?:at|by)|job at|employee of|interns? at|"
                      r"vinnur hjá|vinnur á|vinnur í|starfar hjá|arbeider i|arbeider hos|arbejder i|arbejder hos|"
                      r"jobbar på|jobbar hos|arbetar på|arbeitet bei|trabaja en|trabaja para|travaille chez|"
                      r"travaille à)\s+"
                      r"([A-ZÀ-Þ0-9][\w&'’.\-]+(?:\s+(?:[A-ZÀ-Þ][\w&'’.\-]*|of|and|for)){0,5})")
JOB_CUE = re.compile(r"\b(?:is an?|works as an?|job:?|occupation:?)\s+([a-z][a-z \-]{2,40}?)"
                     r"(?=[,.;]|$| and | who | in | at | from | near | around )", re.I)
YEAR = re.compile(r"\b(?:born(?: in)?|b\.|class of|year|fædd(?:ur)?(?: árið)?|f\.|født|född|geboren|nació en|"
                  r"née? en)\s*(?:about|around|~|circa|c\.|um|ca\.?|omkring|etwa)?\s*((?:19|20)\d\d)\b", re.I)
AGE = re.compile(r"\b(?:aged?|about|around|~)?\s*(\d{2})\s*(?:years? old|y/?o|yrs?)\b|\b(?:in (?:her|his|their) )(\d)0s\b",
                 re.I)
MASKED = re.compile(r"[\w.*+\-]*\*[\w.*+\-]*@[\w.*\-]+\.\w+|[\w.+\-]+@[\w\-]*\*[\w.*\-]*\.?\w*")
HANDLE = re.compile(r"(?:@|\b(?:handle|username|user|nick(?:name)?|gamertag|ign|tag)\s*(?:is|:)?\s*|maybe\s+)"
                    r"([A-Za-z0-9_.]{3,30})\b", re.I)
STOP = {"the", "a", "an", "and", "or", "but", "is", "was", "who", "maybe", "probably", "around", "about", "near",
        "in", "at", "from", "to", "of", "for", "with", "she", "he", "they", "her", "his", "their", "likes", "plays",
        "lives", "works", "went", "born", "age", "aged", "years", "old", "named", "called", "i", "think", "know"}
# hobbies and sports people mention, and the word to search for
HOBBIES = {
    "climb": "climbing", "boulder": "bouldering", "run": "running", "marathon": "marathon", "triathlon": "triathlon",
    "cycl": "cycling", "bike": "cycling", "swim": "swimming", "ski": "skiing", "snowboard": "snowboarding",
    "surf": "surfing", "hike": "hiking", "hiking": "hiking", "football": "football", "soccer": "football",
    "handball": "handball", "basketball": "basketball", "volleyball": "volleyball", "hockey": "hockey",
    "tennis": "tennis", "padel": "padel", "golf": "golf", "chess": "chess", "rowing": "rowing", "sail": "sailing",
    "yoga": "yoga", "crossfit": "crossfit", "lift": "weightlifting", "powerlift": "powerlifting", "box": "boxing",
    "judo": "judo", "karate": "karate", "jiu": "jiu-jitsu", "fenc": "fencing", "danc": "dance", "gymnast": "gymnastics",
    "horse": "riding", "equestrian": "riding", "photograph": "photography", "paint": "painting", "draw": "drawing",
    "guitar": "guitar", "piano": "piano", "violin": "violin", "drum": "drums", "sing": "singing", "choir": "choir",
    "band": "band", "dj": "dj", "game": "gaming", "gaming": "gaming", "esport": "esports", "speedrun": "speedrun",
    "cube": "speedcubing", "rubik": "speedcubing", "knit": "knitting", "crochet": "crochet", "bird": "birdwatching",
    "fish": "fishing", "hunt": "hunting", "cook": "cooking", "bak": "baking", "garden": "gardening", "read": "books",
    "book": "books", "film": "film", "movie": "film", "anime": "anime", "cosplay": "cosplay", "code": "programming",
    "program": "programming", "robot": "robotics", "hackathon": "hackathon", "olympiad": "olympiad", "debate": "debate",
    "theatre": "theatre", "theater": "theatre", "volunteer": "volunteering", "scout": "scouting", "dog": "dogs",
    # the same pursuits in Icelandic, Scandinavian, German, Spanish and French
    "handbolt": "handball", "handboll": "handball", "fótbolt": "football", "fotball": "football",
    "fotboll": "football", "fußball": "football", "fussball": "football", "fútbol": "football", "klatr": "climbing",
    "klätt": "climbing", "klett": "climbing", "escalad": "climbing", "skák": "chess", "sjakk": "chess",
    "schack": "chess", "schach": "chess", "ajedrez": "chess", "échecs": "chess", "hlaup": "running",
    "løping": "running", "löpning": "running", "laufen": "running", "skíð": "skiing", "hjólreið": "cycling",
    "sykl": "cycling", "cykl": "cycling", "radfahr": "cycling", "ciclis": "cycling", "sundi": "swimming",
    "svømm": "swimming", "simning": "swimming", "schwimm": "swimming", "nataci": "swimming", "körfubolt": "basketball",
    "blak": "volleyball", "golfi": "golf", "tónlist": "music", "ljósmynd": "photography", "fotograf": "photography",
    "tölvuleik": "gaming", "forritun": "programming", "programmer": "programming",
}
NOT_PLACES = {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"}


@dataclass
class Clues:
    text: str = ""
    names: list[str] = field(default_factory=list)          # full names
    first: list[str] = field(default_factory=list)          # a first name alone
    handles: list[str] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)
    masked: list[str] = field(default_factory=list)         # j***@g***.com
    phones: list[str] = field(default_factory=list)
    urls: list[str] = field(default_factory=list)
    places: list[str] = field(default_factory=list)
    schools: list[str] = field(default_factory=list)
    work: list[str] = field(default_factory=list)
    jobs: list[str] = field(default_factory=list)
    hobbies: list[str] = field(default_factory=list)
    ips: list[str] = field(default_factory=list)             # from pasted email headers: the sender's side
    domains: list[str] = field(default_factory=list)
    born: tuple[int, int] | None = None                     # earliest and latest likely birth year

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Clues":
        d = dict(d or {})
        if d.get("born"):
            d["born"] = tuple(d["born"])
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def entities(self) -> list[Entity]:
        """The exact identifiers, searched like anything typed into the search box."""
        out = ([Entity("name", n, exact=bool(re.search(rf'["“„]{re.escape(n)}["”“]', self.text))) for n in self.names] + [Entity("email", e) for e in self.emails]
               + [Entity("phone", p) for p in self.phones] + [Entity("username", h) for h in self.handles]
               + [Entity("ip", i) for i in self.ips] + [Entity("domain", d) for d in self.domains])
        for u in self.urls:
            from panoptes.detect import parse_target
            try:
                out.append(parse_target(u))
            except ValueError:
                pass
        return list({e.key(): e for e in out}.values())

    def summary(self) -> str:
        bits = [("name", self.names), ("first name", self.first), ("handle", self.handles), ("email", self.emails),
                ("partial email", self.masked), ("phone", self.phones), ("place", self.places),
                ("school", self.schools), ("work", self.work + self.jobs), ("hobby", self.hobbies),
                ("sender IP", self.ips), ("domain", self.domains)]
        out = [f"{label} {', '.join(v)}" for label, v in bits if v]
        if self.born:
            out.append(f"born {self.born[0]}–{self.born[1]}" if self.born[0] != self.born[1] else f"born {self.born[0]}")
        return " · ".join(out)

    @property
    def loose(self) -> bool:
        """Is there anything to search together beyond the exact identifiers?"""
        return bool(self.first or self.places or self.schools or self.work or self.jobs or self.hobbies or self.masked)


def is_morsel(text: str) -> bool:
    """A description rather than one identifier: several clauses, or words like 'maybe', 'lives', 'went to'.
    'Jane Mary Doe' and 'Bank of America' are not; 'Anna, climbs, around Bergen' is."""
    from panoptes.plates import NAMED_FLIGHT
    if NAMED_FLIGHT.match(text.strip()):
        return False                             # 'US Airways Flight 1549'
    t = text.strip()
    words = t.split()
    if len(words) < 3 or t.lower().startswith(("http://", "https://")):
        return False
    return len(words) >= 8 or "," in t or bool(CUES.search(t)) or bool(re.search(r"[A-Za-z]{3,}\s+\S*\d", t))


def expand(entities: list[Entity]) -> list[Entity]:
    """A description and the exact identifiers in it: each identifier is searched as if typed on its own."""
    out = list(entities)
    for e in entities:
        if e.kind == "clues":
            out += [x for x in read(e.value).entities() if x.key() not in {y.key() for y in out}]
    return out


HEADER = re.compile(r"(?i)(?:^|\s)(from|to|cc|reply-to|return-path|sender|received|message-id|x-originating-ip|"
                    r"x-sender-ip|x-mailer|subject|date|dkim-signature|authentication-results|mime-version|"
                    r"content-type|arc-[a-z\-]+|x-[a-z0-9\-]+)\s*:")


def is_headers(text: str) -> bool:
    """Pasted email headers ('Received: from … Message-ID: …'), not a description."""
    found = {m.group(1).lower() for m in HEADER.finditer(text)}
    return len(found & {"received", "message-id", "return-path", "dkim-signature", "x-originating-ip",
                        "authentication-results", "mime-version"}) >= 1 and len(found) >= 3


def read_headers(text: str) -> Clues:
    """What pasted headers say about the sender: their address and name, the addresses replies go to, the IP
    addresses mail servers recorded on the way (the earliest hop is nearest the sender), and the sending domain.
    The To and Cc lines are left out: they are usually you."""
    import ipaddress
    from panoptes.detect import EMAIL_RE
    from panoptes.knowledge import looks_like_name
    from panoptes.sources.email import FREE_PROVIDERS
    c = Clues(text=text.strip())
    marks = list(HEADER.finditer(text))
    hops: list[str] = []
    for i, m in enumerate(marks):
        name, body = m.group(1).lower(), text[m.end(): marks[i + 1].start() if i + 1 < len(marks) else len(text)]
        if name in ("from", "reply-to", "sender", "return-path"):
            for disp, addr in re.findall(r'"?([^"<>,:]{3,60}?)"?\s*<([^<>\s]+@[^<>\s]+)>', body):
                if looks_like_name(disp.strip()) and disp.strip() not in c.names:
                    c.names.append(disp.strip())
            for addr in re.findall(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+", body):
                if EMAIL_RE.match(addr) and addr.lower() not in c.emails:
                    c.emails.append(addr.lower())
        elif name in ("received", "x-originating-ip", "x-sender-ip"):
            ips = re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])", body)
            hops.append([ip for ip in ips if _public(ip, ipaddress)])
        elif name == "message-id":
            d = re.search(r"@([\w\-]+(?:\.[\w\-]+)+)", body)
            if d:
                dom = d.group(1).lower().strip(".")
                parts = dom.split(".")
                if len(parts) > 2 and parts[0] in ("mail", "smtp", "mx", "email", "out", "mta", "mailer"):
                    dom = ".".join(parts[1:])       # the sending server's name: the domain is what follows it
                c.domains.append(dom)
    # Received lines are written newest first: the last one is the hop nearest the sender
    for ips in reversed([h for h in hops if h]):
        for ip in ips:
            if ip not in c.ips:
                c.ips.append(ip)
    c.ips = c.ips[:3]
    for e in c.emails:
        dom = e.split("@")[1]
        if dom not in FREE_PROVIDERS and dom not in c.domains:
            c.domains.append(dom)
    big = set(FREE_PROVIDERS) | {"mail.gmail.com", "gmail.com", "outlook.com", "prod.outlook.com", "mx.google.com"}
    c.domains = [d for d in dict.fromkeys(c.domains) if d not in big and not d.endswith(
        (".prod.outlook.com", ".google.com", ".outlook.com", ".amazonses.com"))][:3]
    return c


def _public(ip: str, ipaddress) -> bool:
    try:
        return ipaddress.ip_address(ip).is_global
    except ValueError:
        return False


def read(text: str, year: int | None = None) -> Clues:
    if is_headers(text):
        return read_headers(text)
    import datetime as dt
    from panoptes.detect import EMAIL_RE, detect_kind
    from panoptes.phones import find as find_phones
    year = year or dt.date.today().year
    c = Clues(text=text.strip())
    t = " " + c.text + " "
    for m in MASKED.findall(t):
        c.masked.append(m.lower())
        t = t.replace(m, " ")
    for m in re.findall(r"https?://\S+", t):
        c.urls.append(m.rstrip(".,;)"))
        t = t.replace(m, " ")
    for m in re.findall(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+", t):
        if EMAIL_RE.match(m):
            c.emails.append(m.lower())
            t = t.replace(m, " ")
    for p in find_phones(t):
        if sum(ch.isdigit() for ch in p) >= 7 and not YEAR.search(p):
            c.phones.append(p)
            t = t.replace(p, " ")
    for m in HANDLE.finditer(t):
        h = m.group(1).strip(".")
        if h.lower() not in STOP and (re.search(r"[\d_.]", h) or h.islower() or m.group(0).startswith("@")):
            c.handles.append(h)
    for h in c.handles:
        t = t.replace(h, " ")                      # 'clara.runs' is a handle, not a hobby
    m = YEAR.search(t)
    if m:
        y = int(m.group(1))
        fuzzy = re.search(r"about|around|~|circa|c\.|\bum\b|\bca\.?|omkring|etwa", m.group(0), re.I)
        c.born = (y - 2, y + 2) if fuzzy else (y, y)
    else:
        m = AGE.search(t)
        if m and m.group(1):
            age = int(m.group(1))
            c.born = (year - age - 2, year - age + 1)
        elif m and m.group(2):
            dec = int(m.group(2)) * 10
            c.born = (year - dec - 9, year - dec)
    for rx, out in ((SCHOOL_CUE, c.schools), (WORK_CUE, c.work)):
        for m in rx.finditer(t):
            out.append(m.group(1).strip(" .,'"))
    for m in JOB_CUE.finditer(t):
        job = m.group(1).strip()
        if not any(w in job.split() for w in ("person", "guy", "girl", "woman", "man")):
            c.jobs.append(job)
    taken = " ".join(c.schools + c.work)
    for m in PLACE_CUE.finditer(t):
        p = m.group(1).strip()
        if p not in taken and p.split()[0] not in NOT_PLACES:
            c.places.append(p)
    # a place named without a cue: a known country
    from panoptes.knowledge import COUNTRIES
    low = " " + re.sub(r"[^\w ]", " ", t.lower()) + " "
    for name in COUNTRIES:
        if len(name) > 3 and f" {name} " in low and not any(name in p.lower() for p in c.places):
            c.places.append(name.title())
    words = re.findall(r"[A-Za-zÀ-ÿ'’\-]+", t)
    for w in words:
        lw = w.lower()
        for stem, hobby in HOBBIES.items():
            if lw.startswith(stem) and (len(stem) > 3 or lw == stem or lw in (stem + "s", stem + "ing", stem + "er",
                                                                                  stem + "ers", stem + "e", stem + "es")):
                c.hobbies.append(hobby)
    # names: runs of capitalised words that aren't places, schools, workplaces or the start of a cue
    used = " ".join(c.places + c.schools + c.work)
    for m in re.finditer(r"(?<![\w@.])([A-ZÀ-Þ][a-zà-ÿ'’\-]+(?:\s+[A-ZÀ-Þ][a-zà-ÿ'’\-]+|\s+[A-ZÀ-Þ]\.){0,3})", t):
        run = m.group(1).strip()
        parts = [p for p in run.split() if p.lower().rstrip(".") not in STOP]
        if not parts or run in used or any(run in u for u in (c.places + c.schools + c.work)) or parts[0] in NOT_PLACES:
            continue
        if any(p in used.split() for p in parts):
            continue
        if len(parts) >= 2 and detect_kind(" ".join(parts)) == "name":
            c.names.append(" ".join(parts))
        elif len(parts) == 1 and not c.first and not c.names and parts[0].lower() not in HOBBIES and m.start() < 40:
            c.first.append(parts[0])
    for k in ("names", "first", "handles", "emails", "masked", "phones", "urls", "places", "schools", "work", "jobs",
              "hobbies"):
        setattr(c, k, list(dict.fromkeys(getattr(c, k))))
    return c


def masked_match(mask: str, email: str) -> bool:
    """Does 'j***@g***.com' fit 'jane@gmail.com'? Stars stand for any letters; what is shown must be there, in order."""
    rx = "^" + "".join(".*" if ch == "*" else re.escape(ch) for ch in re.sub(r"\*+", "*", mask.lower())) + "$"
    return re.match(rx, email.lower()) is not None


def queries(c: Clues) -> list[tuple[str, str]]:
    """Searches that put the loose clues together. One clue alone is anybody; two or three together are a few people."""
    who = [f'"{n}"' for n in c.names] or [f'"{f}"' for f in c.first]
    if not who:
        return []
    out: list[tuple[str, str]] = []
    place = f'"{c.places[0]}"' if c.places else ""
    for w in who[:2]:
        for s in (c.schools + c.work)[:2]:
            out.append(("Clues: name + school/work", f'{w} "{s}" {place}'.strip()))
        for h in c.hobbies[:2]:
            out.append(("Clues: name + hobby", f"{w} {h} {place}".strip()))
        if place:
            out.append(("Clues: name + place", f"{w} {place}"))
            out.append(("Clues: profiles", f"{w} {place} (site:linkedin.com/in OR site:facebook.com OR site:instagram.com "
                                           f"OR site:strava.com)"))
        for j in c.jobs[:1]:
            out.append(("Clues: name + job", f'{w} "{j}" {place}'.strip()))
        if c.born and c.born[1] - c.born[0] <= 4 and (place or c.schools):
            out.append(("Clues: name + year", f"{w} {c.born[0] + (c.born[1] - c.born[0]) // 2} {place}".strip()))
    return list(dict.fromkeys(out))[:10]


def handle_guesses(c: Clues) -> list[str]:
    """Handles a person matching the clues might use: first name + surname initial + year ('annak92')."""
    out = []
    years = [] if not c.born else [c.born[0] + (c.born[1] - c.born[0]) // 2]
    for f in [n.split()[0] for n in c.names] + c.first:
        f = re.sub(r"[^a-z]", "", f.lower())
        for y in years[:1]:
            out += [f"{f}{y}", f"{f}{str(y)[2:]}"]
    return list(dict.fromkeys(x for x in out if len(x) >= 5))[:4]
