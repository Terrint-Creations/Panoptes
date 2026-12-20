"""The subject profile: every finding across every searched entity, merged into one sorted dossier.

The results tree is organised by *where* something was found (username:x → accounts, email:y → breaches).
The profile is organised by *what it says about the person*: identity, contact details, places, accounts,
associates, work, photos, exposure, habits and a timeline. The same fact found through different entities
or sources becomes one item whose confidence and source list reflect all of them.

build_profile() is pure and cheap enough to run every couple of seconds while a search is still going, so
the profile grows live and then settles (re-ranks, drops what turned out to be someone else) when the
search finishes.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from panoptes.evidence import independent
from panoptes.models import Entity, Finding, Report, combine_confidence

SECTIONS: list[tuple[str, str]] = [
    ("identity", "Identity"),
    ("insights", "Insights"),
    ("contact", "Contact"),
    ("places", "Places & addresses"),
    ("social", "Social media accounts"),
    ("gaming", "Gaming accounts"),
    ("dev", "Developer & tech accounts"),
    ("accounts", "Other online accounts"),
    ("details", "Profile details"),
    ("family", "Family & marital status"),
    ("associates", "People & associates"),
    ("education", "Education, licences & certificates"),
    ("work", "Work, companies & records"),
    ("legal", "Court & police records"),
    ("media", "Photos & faces"),
    ("exposure", "Breaches & exposure"),
    ("travel", "Travel history"),
    ("activity", "Activity & habits"),
    ("timeline", "Timeline"),
    ("web", "Web mentions & news"),
    ("finance", "Crypto & finance"),
    ("vehicles", "Vehicles & flights"),
    ("infra", "Domains & infrastructure"),
    ("files", "Files & metadata"),
    ("leads", "Search leads"),
    ("unverified", "Unverified leads"),
]
SECTION_TITLES = dict(SECTIONS)

CATEGORY_SECTION = {
    "account": "accounts", "alt-account": "accounts", "alias": "identity",
    "email": "contact", "phone": "contact",
    "location": "places", "address": "places", "geo": "places",
    "associate": "associates", "relationship": "associates", "person": "associates",
    "company": "work", "record": "work",
    "image": "media", "face": "media", "face-match": "media", "image-link": "media", "image-match": "media",
    "ai": "media", "text": "media", "sun": "media", "weather": "media",
    "breach": "exposure", "exposure": "exposure", "threat": "exposure", "darkweb": "exposure", "onion": "exposure",
    "activity": "activity", "travel": "travel", "family": "family", "code": "web",
    "web": "web", "news": "web", "history": "details",
    "wallet": "finance", "vehicle": "vehicles",
    "dns": "infra", "subdomain": "infra", "related-domain": "infra", "tls": "infra", "network": "infra",
    "registration": "infra", "lookalike": "infra", "url": "infra", "archive": "infra", "software": "infra",
    "geolocation": "infra",
    "file": "files", "metadata": "files",
    "key": "details", "profile": "details",
    "lead": "leads",
}
ACCOUNT_KINDS = {
    "social": ("facebook", "instagram", "twitter", "x.com", "tiktok", "linkedin", "snapchat", "reddit", "pinterest",
               "tumblr", "vk.com", "threads", "bsky", "bluesky", "mastodon", "telegram", "t.me", "discord", "youtube",
               "quora", "medium.com", "flickr", "myspace", "ok.ru", "weibo", "whatsapp", "signal", "kik", "wechat",
               "vsco", "deviantart", "tenor", "giphy", "imgur", "9gag", "linktr", "about.me", "gravatar", "spotify",
               "soundcloud", "last.fm", "myanimelist", "anilist", "letterboxd", "goodreads", "duolingo", "strava"),
    "gaming": ("steam", "epicgames", "epic games", "xbox", "playstation", "psn", "nintendo", "roblox", "minecraft",
               "namemc", "mojang", "mcuuid", "playerdb", "chess.com", "lichess", "gog", "itch.io", "battle.net",
               "blizzard", "riot", "leagueoflegends", "valorant", "faceit", "supercell", "clash", "brawl", "fortnite",
               "osu", "speedrun", "twitch", "kick.com", "tracker", "op.gg", "fandom", "nexusmods", "curseforge",
               "geocaching", "chess", "arcaneodyssey", "hypixel", "planetminecraft", "warframe", "eve online"),
    "dev": ("github", "gitlab", "bitbucket", "codewars", "leetcode", "codeforces", "hackerrank", "hackerone",
            "stackoverflow", "stackexchange", "npm", "pypi", "crates", "docker", "codeberg", "gitea", "replit",
            "kaggle", "dev.to", "news.ycombinator", "hacker news", "keybase", "gist", "sourceforge", "codepen",
            "scratch", "pastebin", "huggingface", "producthunt", "jsfiddle", "codesandbox", "wikidot", "snippet"),
}


def _host(url: str) -> str:
    return re.sub(r"^[a-z]+://", "", (url or "").lower()).split("/")[0].split(":")[0].removeprefix("www.")


def account_kind(f: Finding) -> str:
    """social | gaming | dev | accounts - which kind of platform an account is on, judged by the site itself
    (its host name, or the platform words of the title) - never by the handle or a note in brackets."""
    host = _host(f.url or f.value)
    labels = set(host.split("."))
    title = re.sub(r"\(.*?\)|\b(likely|possible|alt|on|search|name|match|registered|with|this|email)\b", " ",
                   f.title.lower())
    words = set(re.findall(r"[a-z0-9]+", title))
    for kind in ("gaming", "dev", "social"):
        for k in ACCOUNT_KINDS[kind]:
            if "." in k:
                if k in host:
                    return kind
            elif " " in k:
                if k in title:
                    return kind
            elif k in labels or k in words or any(lbl.startswith(k) and len(k) >= 5 for lbl in labels):
                return kind
    return "accounts"


NAME_TITLE = re.compile(r"(\bname\b|display name|full name|^person)", re.I)
IDENTITY_TITLE = re.compile(r"\b(born|birth|age|gender|pronouns?|nationality|citizenship|languages?|description)\b", re.I)
WORK_TITLE = re.compile(r"\b(occupation|job|employer|employ|works? at|company|organi[sz]ation|position|affiliation|officer|appointment|professorship|"
                        r"plays for|military|office|member of|worked at)\b", re.I)
EDUCATION_TITLE = re.compile(r"\b(education|educated|schools?|university|college|studied|stud(y|ies) at|degree|doctoral|thes[ie]s|yearbook|academic|qualifications?|"
                             r"certificates?|certified|licen[cs]es?|licensed|apprentice\w*|exam)\b", re.I)
# who was arrested, charged, tried or barred - and the lists of people wanted for it
LEGAL_TITLE = re.compile(r"\b(arrest\w*|jail|prison\w*|inmates?|offenders?|convict\w*|charged with|penalty|detention|custody|courts?|judge?ments?|wanted|red notice|"
                         r"disqualified|disciplin\w*|barred|excluded from|sanction(s|ed)?|most wanted|justice department)\b", re.I)
PLACE_TITLE = re.compile(r"\b(location|country|city|region|hometown|address|lives in|time ?zone)\b", re.I)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,24}$", re.I)
NEGATIVE = re.compile(r"^\s*(not (determined|found|available|set)\b|unknown\s*$|none\s*$|no data\b|n/?a\s*$|-\s*$)", re.I)
SUMMARY_SECTION = {"Name": "identity", "Username": "identity", "Exposure score": "identity", "Time zone": "places",
                   "Location": "places", "Address": "places", "Email": "contact", "Phone": "contact",
                   "Website / domain": "contact", "Wallet": "finance", "Online accounts": "identity",
                   "Close associate": "associates"}
IDENTITY_ORDER = ["Name", "Alias / display name", "Username", "Exposure score"]

# ---------------------------------------------------------------------------- timeline
DATE_TITLE = re.compile(r"created|joined|registered|registration|member since|\bsince\b|first seen|last seen|snapshot|"
                        r"expir|updated|\bborn\b|birth|\bdate\b|taken|founded|incorporated|account age|last active|"
                        r"last online|breach|published|first archived|first commit|last commit", re.I)
DATE_KEYS = ("date", "created", "joined", "first_seen", "last_seen", "breach_date", "taken", "datetime", "snapshot",
             "first_snapshot", "last_snapshot", "registered", "published")
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"), 1)}
ISO = re.compile(r"\b((?:19|20)\d{2})[-/.](\d{1,2})(?:[-/.](\d{1,2}))?")
WORDY = re.compile(r"\b(\d{1,2})?\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*(\d{1,2})?,?\s*((?:19|20)\d{2})\b", re.I)
YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
STAMP = re.compile(r"\b[A-Z][a-z]{2} ([A-Z][a-z]{2}) (\d{1,2}) \d\d:\d\d:\d\d (?:[+-]\d{4} |[A-Z]{3,4} )?((?:19|20)\d{2})\b")       # 'Thu Oct 31 19:02:04 +0000 2013'


def parse_date(text: str, allow_year: bool = False) -> str | None:
    """Best-effort date from free text: '2021-03-04', 'Mar 4, 2021', '4 March 2021', '2019-07', or a bare year."""
    if not text:
        return None
    text = str(text)
    m = ISO.search(text)
    if m and 1 <= int(m.group(2)) <= 12:
        y, mo, d = m.group(1), int(m.group(2)), m.group(3)
        return f"{y}-{mo:02d}-{int(d):02d}" if d and 1 <= int(d) <= 31 else f"{y}-{mo:02d}"
    m = STAMP.search(text)
    if m and m.group(1).lower() in MONTHS:
        return f"{m.group(3)}-{MONTHS[m.group(1).lower()]:02d}-{int(m.group(2)):02d}"
    m = WORDY.search(text)
    if m:
        day = m.group(1) or m.group(3)
        mo = MONTHS[m.group(2).lower()[:3]]
        return f"{m.group(4)}-{mo:02d}-{int(day):02d}" if day and 1 <= int(day) <= 31 else f"{m.group(4)}-{mo:02d}"
    m = re.fullmatch(r"\s*(\d{10}(?:\.\d+)?)\s*", text)          # unix seconds
    if m:
        try:
            return time.strftime("%Y-%m-%d", time.gmtime(float(m.group(1))))
        except (OverflowError, OSError, ValueError):
            return None
    if allow_year:
        m = YEAR.search(text)
        if m and len(text) < 40:
            return m.group(1)
    return None


@dataclass
class ProfileItem:
    key: str
    section: str
    label: str
    value: str
    confidence: float
    sources: set[str] = field(default_factory=set)
    targets: set[str] = field(default_factory=set)
    url: str | None = None
    findings: list[Finding] = field(default_factory=list)
    status: str = "possible"            # confirmed | likely | possible | unverified | given | rejected
    date: str | None = None             # timeline items
    severity: str | None = None         # insights
    note: str = ""
    ownership: float | None = None      # how likely the pages behind it are the subject's own
    ownership_why: str = ""
    facts: list[tuple[str, str]] = field(default_factory=list)   # accounts: what that profile itself says

    @property
    def independent(self) -> int:
        """Independent evidence behind this item. Something that ties it to the subject is a piece of its own."""
        tied = any(f.data.get("corroborated_by") for f in self.findings)
        return independent({x for f in self.findings for x in f.lineage()}) + tied

    @property
    def is_check(self) -> bool:
        return bool(self.findings) and all(f.is_check for f in self.findings)

    @property
    def confidence_label(self) -> str:
        return "to check" if self.is_check else f"{int(self.confidence * 100)}%"

    @property
    def verdict(self) -> str | None:
        """Your own verdict on this item: right | wrong."""
        return next((f.data["verdict"] for f in self.findings if f.data.get("verdict")), None)

    @property
    def score(self) -> float:
        return self.confidence + 0.04 * min(5, max(0, self.independent - 1)) + 0.02 * min(3, len(self.targets) - 1)

    def to_dict(self) -> dict:
        return {"section": self.section, "label": self.label, "value": self.value, "confidence": round(self.confidence, 3),
                "status": self.status, **({"check": True} if self.is_check else {}), "sources": sorted(self.sources),
                "independent": self.independent, "found_via": sorted(self.targets), "url": self.url,
                **({"ownership": self.ownership, "ownership_why": self.ownership_why} if self.ownership is not None else {}),
                **({"date": self.date} if self.date else {}), **({"severity": self.severity} if self.severity else {}),
                **({"note": self.note} if self.note else {}),
                **({"facts": [{"label": a, "value": b} for a, b in self.facts]} if self.facts else {})}


@dataclass
class Section:
    key: str
    title: str
    items: list[ProfileItem]
    total: int


@dataclass
class Profile:
    sections: list[Section]
    headline: dict
    findings: int
    entities: int
    final: bool
    people: object = None               # identity.Resolution: the candidate people and their pages
    generated: float = field(default_factory=time.time)

    def section(self, key: str) -> Section | None:
        return next((s for s in self.sections if s.key == key), None)

    @property
    def item_count(self) -> int:
        return sum(s.total for s in self.sections)

    def to_dict(self) -> dict:
        return {"headline": self.headline, "people": [p.to_dict() for p in self.people.people] if self.people else [], "final": self.final, "generated": self.generated,
                "sections": [{"key": s.key, "title": s.title, "total": s.total, "items": [i.to_dict() for i in s.items]}
                             for s in self.sections]}


# ---------------------------------------------------------------------------- helpers

def _fold(s: str) -> str:
    import unicodedata
    s = re.sub(r"\s+", " ", str(s).strip().strip(".,")).lower()
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _url_key(u: str) -> str:
    u = re.sub(r"^[a-z]+://", "", (u or "").strip().lower())
    u = re.sub(r"^(www\.|m\.|mobile\.)", "", u)
    return u.split("#")[0].rstrip("/")


def _account_key(f: Finding) -> str:
    """Same platform + same handle = one account, however the URL was spelled (twitch.tv/x, twitch.tv/x/,
    m.twitch.tv/x) or whichever site database found it."""
    from panoptes.models import _base_domain
    url = f.url or f.value
    host = (re.sub(r"^[a-z]+://", "", url.lower()).split("/")[0]).split(":")[0]
    handle = f.data.get("handle") or (f.target.value if f.target.kind == "username" else None)
    if host and handle and handle.lower() in url.lower():
        return f"acct:{_base_domain(host)}:{handle.lower()}"
    segs = [x for x in re.sub(r"^[a-z]+://[^/]+", "", url.lower()).split("?")[0].split("/") if x]
    last = segs[-1].lstrip("@") if segs else ""
    if host and re.fullmatch(r"[a-z0-9_.\-]{2,40}", last) and last not in ("about", "profile", "overview", "home"):
        return f"acct:{_base_domain(host)}:{last}"
    return "acct:" + _url_key(url)


def _phone_key(v: str) -> str:
    digits = re.sub(r"\D", "", v)
    return digits[-10:] if len(digits) >= 7 else _fold(v)


def _platform(title: str) -> str:
    """'GitHub name' -> 'GitHub' (which site said it)."""
    t = re.sub(r"\s*(real |display |full |user ?)?(name|location|bio|email|website|avatar)$", "", title, flags=re.I)
    return t.strip() or title


def route(f: Finding, doubtful: set[str]) -> str:
    """Which profile section a finding belongs to."""
    cat, title = f.category, f.title
    if cat == "summary":
        return SUMMARY_SECTION.get(title, "identity")
    if cat == "insight":
        return "insights"
    if str(f.target) in doubtful or f.data.get("namesake"):
        return "unverified"
    if cat in ("account", "alt-account"):
        return account_kind(f)
    if NEGATIVE.match(f.value or ""):
        return "files" if f.target.kind == "file" else "details"     # a "nothing found" result is not a fact
    title = re.sub(r"\(.*?\)", " ", title)          # "Facebook (name match) user ID" is not a name field
    if cat in ("record", "threat", "profile") and f.target.kind in ("name", "username", "email"):
        if LEGAL_TITLE.search(title):
            return "legal"
        if cat != "threat" and EDUCATION_TITLE.search(title) and not re.search(r"\b(papers?|dataset)\b", title, re.I):
            return "education"
    if cat in ("location", "profile") and holds_office(f):
        return "work"
    if cat in ("profile", "person", "key") or cat not in CATEGORY_SECTION:
        if cat in ("profile", "key") and NAME_TITLE.search(title):
            return "identity"
        if IDENTITY_TITLE.search(title):
            return "identity"
        if WORK_TITLE.search(title):
            return "work"
        if PLACE_TITLE.search(title) and cat == "profile":
            return "places"
        if EMAIL_RE.match(f.value.strip()):
            return "contact"
    return CATEGORY_SECTION.get(cat, "details")


OFFICE_ADDRESS = re.compile(r"\b(practice|office|business|work(place)?) address", re.I)
EMPLOYER = re.compile(r"\b(employer|works? at|worked at)\b", re.I)


def holds_office(f: Finding) -> bool:
    """'The 27th Prime Minister of Testland' where a profile asks for a place: an office, not a home."""
    from panoptes.knowledge import names_office
    return bool((f.category == "location" or PLACE_TITLE.search(f.title)) and names_office(f.value))


def at_work(f: Finding) -> bool:
    """An address somebody works at: shown as their office, never as their home."""
    return bool(OFFICE_ADDRESS.search(f.title) or OFFICE_ADDRESS.search(str(f.data.get("note") or "")))


def ended(f: Finding) -> bool:
    """A job or membership the source gives an end for."""
    if f.data.get("past"):
        return True
    m = re.search(r"(?:19|20)\d\d\s*[-\u2013]\s*((?:19|20)\d\d)", str(f.data.get("years") or ""))
    last = str(f.data.get("to") or (m[1] if m else ""))[:4]
    return last.isdigit() and int(last) <= int(time.strftime("%Y")) and not (m and int(last) == int(time.strftime("%Y")))


US_STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split())


def _item_key(section: str, f: Finding) -> tuple[str, str, str]:
    """(dedup key, label, value) for a finding in a section."""
    from panoptes.sources.interests import country_name
    v = f.value.strip()
    if section in ("accounts", "social", "gaming", "dev"):
        label = re.sub(r"\s*\((user|channel|profile)\)$", "", f.title, flags=re.I)
        if f.target.kind == "email" and "/" not in re.sub(r"^[a-z]+://", "", v.lower()).rstrip("/"):
            # an email-registration hit names only the service's API host: show what it means instead
            from panoptes.models import _base_domain
            base = _base_domain(_host(v))
            return f"acct:{base}:email:{f.target.value.lower()}", label, f"registered with {f.target.value} ({base})"
        return _account_key(f), label, f.url or v
    if section == "contact":
        if EMAIL_RE.match(v):
            return "email:" + v.lower(), "Email", v.lower()
        if f.category == "phone" or f.target.kind == "phone" and f.title.lower() in ("number", "phone", "e.164"):
            if re.fullmatch(r"[+\d\s().\-]{7,}", v):
                return "phone:" + _phone_key(v), "Phone", v
        return f"{_fold(f.title)}|{_fold(v)}", f.title, v
    if section == "identity" and (f.category == "alias" or (f.category in ("profile", "key")
                                                             and NAME_TITLE.search(re.sub(r"\(.*?\)", " ", f.title)))):
        is_name = f.category != "alias" and len(v.split()) >= 2
        if f.category == "alias" and f.title.startswith(("Name in ", "Name as ", "Possible spelling")):
            return "name:" + _fold(v), f.title, v
        return "name:" + _fold(v), "Name" if is_name else "Alias / display name", v
    if section == "places" and f.category in ("location", "address") or (section == "places" and PLACE_TITLE.search(f.title)):
        label = "Address" if f.category == "address" or "address" in f.title.lower() else "Place"
        if re.search(r"time ?zone", f.title, re.I):
            label = "Time zone"
        from panoptes.knowledge import no_place
        if label == "Address" and at_work(f):
            label = "Office address"
        if label == "Place" and no_place(v):
            label = "Location as they put it"
        if re.fullmatch(r"[A-Z]{2}", v) and v not in US_STATES and label == "Place":
            v = country_name(v) or v          # "JP" and "Japan" are one place
        return f"place:{label}:{_fold(v)}", label, v
    if section == "work" and holds_office(f):
        return f"work:office|{_fold(v)}", "Office (as their profile puts it)", v
    if section == "work" and f.category == "profile" and EMPLOYER.search(re.sub(r"\(.*?\)", " ", f.title)):
        # one employer, whoever names it; a job that ended is told apart from the one they have
        label = "Past employer" if ended(f) else "Employer"
        return f"work:{label}|{_fold(str(f.data.get('organisation') or v))}", label, v
    if section == "media" and f.category in ("image", "face"):
        return "img:" + _url_key((f.url or v).split("?")[0]), f.title, v
    if section in ("exposure",) and f.category == "breach":
        from panoptes.breachintel import display
        return f"breach:{_fold(f.title)}:{_fold(v)}", f.title, display(f)
    if f.title.startswith("Listed at the same address"):          # that they are related is a guess from the name: the address is the fact
        label = f.title.split("), ")[0] + (")" if "), " in f.title else "")
        return f"{section}:{_fold(label)}|{_fold(v)}", label, v
    return f"{section}:{_fold(f.title)}|{_fold(v)}", f.title, v


def _status(item: ProfileItem) -> str:
    if item.verdict:
        return "confirmed" if item.verdict == "right" else "rejected"       # you decided; it stays listed either way
    if item.section == "unverified":
        return "unverified"
    if "user" in item.sources or item.status == "given":
        return "given"
    if item.confidence >= 0.85 and item.independent >= 2:
        return "confirmed"
    if item.confidence >= 0.7:
        return "likely"
    return "possible"


# Facts that sources record inside a finding's data rather than as findings of their own. Every one of them goes
# into the profile, so nothing a source saw is only visible by opening the raw finding.
DATA_FACTS = [
    (("display_name", "matched_name", "real_name", "full_name", "realname", "fullname"), "profile", "Display name"),
    (("location", "city", "lives_in", "hometown", "country", "region"), "location", "Location"),
    (("headline", "job_title", "occupation", "title_at_work"), "profile", "Job / headline"),
    (("works_at", "employer", "company", "organization", "organisation"), "profile", "Works at"),
    (("studied_at", "school", "education", "university"), "profile", "Education"),
    (("bio", "about", "description", "summary"), "profile", "Bio"),
    (("website", "blog", "homepage"), "profile", "Website"),
    (("created", "joined", "signup", "member_since", "created_at"), "profile", "Joined"),
    (("pronouns",), "profile", "Pronouns"),
    (("gender",), "profile", "Gender"),
]
_SKIP_FACT = re.compile(r"^(true|false|none|null|0|n/?a|-|\[\]|\{\})$", re.I)


def data_facts(f: Finding) -> list[Finding]:
    """The facts hidden in a finding's data, as findings of their own (same source, target and page)."""
    if f.confidence < 0.5 or f.category in ("summary", "insight", "lead", "web", "news", "image-match"):
        return []
    out, platform = [], _platform(re.sub(r"\s*\(.*?\)", "", f.title))
    for keys, cat, label in DATA_FACTS:
        for k in keys:
            v = f.data.get(k)
            if isinstance(v, (int, float)) and k in ("created", "joined", "signup", "created_at") and v > 10 ** 8:
                import datetime as _dt
                v = _dt.datetime.fromtimestamp(v / (1000 if v > 10 ** 11 else 1), _dt.timezone.utc).date().isoformat()
            if not isinstance(v, str):
                continue
            v = re.sub(r"\s+", " ", v).strip()
            if not v or len(v) > 600 or _SKIP_FACT.match(v) or (label == "Display name" and len(v) < 2):
                continue
            if label == "Location" and f.category == "location" or label == "Bio" and f.category == "breach":
                continue
            title = f"{platform} {label.lower()}" if platform and label not in ("Display name",) else label
            if label == "Display name":
                title = f"{platform} display name" if platform else "Display name"
            out.append(Finding(category=cat, title=title, value=v[:600], source=f.source, target=f.target,
                               confidence=round(f.confidence * 0.95, 3), url=f.url, sources=set(f.sources),
                               data={"from_finding": f.title, "from_category": f.category}))
            break
    return out


def journeys(findings: list[Finding]) -> list[Finding]:
    """Where the subject has been, read out of what was found: the town a contest they took part in was held in, and dated photos with
    coordinates. Never a sign of where they live."""
    out = []
    for f in findings:
        place = f.data.get("host")
        if isinstance(place, str) and place and f.category == "record":
            year = str(f.data.get("date") or "")[:4]
            what = f.data.get("contest") or f.data.get("event") or f.title
            out.append(Finding("travel", "Took part in a contest held there", " \u00b7 ".join(x for x in (place, year, what) if x), f.source, f.target,
                               round(f.confidence * 0.95, 3), f.url, sources=set(f.sources), data={"date": year, "from_finding": f.title}))
    for f in findings:                         # a home with dates from a record: somewhere they lived, not where they live
        if f.category == "location" and f.title == "Residence" and (f.data.get("from") or f.data.get("to")):
            span = "–".join(str(f.data.get(k) or "")[:4] for k in ("from", "to")).strip("–")
            out.append(Finding("travel", "Lived there", f"{f.value} · {span}", f.source, f.target, f.confidence, f.url, sources=set(f.sources),
                               data={"date": str(f.data.get("to") or f.data.get("from") or "")[:10], "from_finding": f.title}))
    taken = {str(f.target): d for f in findings if f.target.kind == "file" and re.search(r"taken|original date|datetime", f.title, re.I) and (d := parse_date(f.value))}
    for f in findings:
        if f.category == "location" and f.title.endswith("GPS coordinates") and str(f.target) in taken:
            when = taken[str(f.target)]
            out.append(Finding("travel", "Photo taken there", f"{f.value} \u00b7 {when}", f.source, f.target, f.confidence, f.url, sources=set(f.sources),
                               data={"date": when, "from_finding": f.title}))
    return out


def countries_in(items) -> list[str]:
    """The countries in a travel history, most visits first: 'Lund, Sweden · 2024' is Sweden."""
    from panoptes.knowledge import COUNTRIES, country_of
    from panoptes.sources.interests import country_name
    count: dict[str, int] = {}
    for i in items:
        place = i.value.split(" · ")[0]
        if (code := country_of(place)) and (name := country_name(code) or next((n.title() for n, c in COUNTRIES.items() if c == code), "")):
            count[name] = count.get(name, 0) + 1
    return sorted(count, key=lambda n: (-count[n], n))


def unconfirmed_guesses(report: Report) -> set[str]:
    """Guessed identifiers (handles made from a name, aliases, likely emails...) that nothing has tied to the
    subject yet. What's found about them is shown under Unverified leads, not as facts about the person."""
    spec = set(report.meta.get("speculative", []))
    from panoptes.knowledge import relatives
    family = relatives(report)
    if not spec:
        return family
    from panoptes.knowledge import confirmed_handles
    trust = report.meta.get("trust", {})
    sure = {str(e) for e, _ in confirmed_handles(report).values()}
    tied = sure | {str(f.target) for f in report.findings.values() if f.data.get("corroborated_by")}
    return {e for e in spec if e not in tied and trust.get(e, 0) < 0.8} | family


def _merge(item: ProfileItem, f: Finding, lineages: dict, conf: float | None = None) -> None:
    conf = f.confidence if conf is None else conf
    # Each build owns its items and its cache. Never reuse evidence across live snapshots.
    key = (item.section, item.key)
    if key not in lineages:
        seen = {x for g in item.findings for x in g.lineage()}
        lineages[key] = seen, independent(seen)
    seen, before = lineages[key]
    size = len(seen)
    seen.update(f.lineage())
    after = independent(seen) if len(seen) != size else before
    lineages[key] = seen, after
    # An entry that began as Panoptes' own summary has no witness yet: the first finding is its basis, not a second opinion.
    new = after > before > 0
    item.confidence = combine_confidence(item.confidence, conf) if new else max(item.confidence, conf)
    item.sources |= f.sources
    item.targets.add(str(f.target))
    item.findings.append(f)
    if not item.url and f.url:
        item.url = f.url
    if f.category in ("account", "alt-account") and f.title and (
            not item.label or ("(" in item.label and "(" not in f.title and "alt" not in f.title.lower())):
        item.label = f.title          # prefer the plain platform name over "(name match)" / "(likely …)"


def _timeline(findings: list[Finding], doubtful: set[str]) -> list[ProfileItem]:
    events: dict[tuple, ProfileItem] = {}
    lineages = {}
    for f in findings:
        if f.category in ("summary", "insight", "lead") or str(f.target) in doubtful or f.confidence < 0.45:
            continue
        date = None
        if DATE_TITLE.search(f.title):
            date = parse_date(f.value, allow_year=bool(re.search(r"born|birth|founded|since|year", f.title, re.I)))
        if not date:
            for k in DATE_KEYS:
                if k in f.data and f.data[k]:
                    date = parse_date(str(f.data[k]))
                    if date:
                        break
        if not date or not ("1900" <= date[:4] <= time.strftime("%Y")):
            continue
        what = f.title if DATE_TITLE.search(f.title) else f"{f.title}: {f.value[:80]}"
        if f.category == "vehicle":
            what = f"{f.title}: {f.value.removeprefix(date).strip(' ·')[:110]}"
        if f.category == "breach" and f.title == "Data breach":
            what = f"Data breach: {f.value[:80]}"
            lost = (f.data.get("leaked") or []) + (f.data.get("likely_leaked") or [])
            if lost:
                what += f" ({'' if f.data.get('leaked') else 'likely '}leaked {', '.join(lost[:5])})"
        elif f.category == "breach" and f.title in ("Breach of this site", "Ransomware leak-site claim"):
            what = f"{f.title}: {f.value[:80]}"
        key = (date, _fold(what))
        item = events.get(key)
        if item is None:
            events[key] = ProfileItem(key=f"time:{date}:{_fold(what)}", section="timeline", label=date, value=what,
                                      confidence=f.confidence, sources=set(f.sources), targets={str(f.target)},
                                      url=f.url, findings=[f], date=date)
        else:
            _merge(item, f, lineages)
    return sorted(events.values(), key=lambda i: (i.date, i.value))


# ---------------------------------------------------------------------------- build

def build_profile(report: Report | None, final: bool | None = None) -> Profile:
    """Merge everything in `report` into one profile. Safe to call on a live report (it changes nothing)."""
    if report is None:
        return Profile(sections=[], headline={}, findings=0, entities=0, final=bool(final))
    from panoptes.correlate import correlate
    from panoptes.knowledge import doubtful_entities, employers
    findings = [f for f in list(report.findings.values()) if f.category not in ("summary", "insight")]
    from panoptes.family import is_claim, settle
    from panoptes.identity import resolve
    who = resolve(report)
    kin = settle(report, who)                     # family: only what is all but certain; the rest stays in the findings
    findings = [f for f in findings if not is_claim(f)]
    findings += [x for f in findings for x in data_facts(f)] + journeys(findings)
    doubtful = doubtful_entities(report) | unconfirmed_guesses(report)
    organisations = employers(report)
    try:
        synthesized = correlate(report, mutate=False)
    except Exception:            # a live preview must never break on a half-built report
        synthesized = [f for f in report.findings.values() if f.category in ("summary", "insight")]

    buckets: dict[str, dict[str, ProfileItem]] = {k: {} for k, _ in SECTIONS}
    lineages = {}

    def add(section: str, key: str, label: str, value: str, f: Finding, status: str | None = None,
            conf: float | None = None):
        b = buckets[section]
        item = b.get(key)
        if item is None:
            b[key] = item = ProfileItem(key=key, section=section, label=label, value=value,
                                        confidence=f.confidence if conf is None else conf,
                                        sources=set(f.sources), targets={str(f.target)}, url=f.url, findings=[f])
            if status:
                item.status = status
        else:
            _merge(item, f, lineages, conf)
        return item

    # Given identifiers (what the investigator typed) anchor the profile.
    for ent, depth, _ in list(report.entities.values()):
        if depth != 0 or ent.kind in ("file",):
            continue
        sec = {"email": "contact", "phone": "contact", "location": "places", "company": "work", "crypto": "finance",
               "parcel": "places", "licence": "work", "tracker": "infra", "iban": "finance",
               "domain": "contact", "ip": "infra", "onion": "exposure", "cve": "exposure", "hash": "files", "asn": "infra",
               "vin": "vehicles", "plate": "vehicles", "aircraft": "vehicles", "flight": "vehicles", "ship": "vehicles", "bssid": "infra"}.get(ent.kind, "identity")
        label = {"name": "Name", "username": "Username", "email": "Email", "phone": "Phone", "domain": "Website / domain",
                 "location": "Place", "company": "Company", "cve": "Vulnerability", "asn": "Network (AS)", "vin": "Vehicle (VIN)",
                 "plate": "Number plate", "aircraft": "Aircraft", "flight": "Flight", "ship": "Ship",
                 "parcel": "Land number", "licence": "Licence number", "link": "Link", "tracker": "Tracking ID", "iban": "IBAN",
                 "id-number": "ID number",
                 "hash": "File hash"}.get(ent.kind, ent.kind.capitalize())
        key = {"email": f"email:{ent.value.lower()}", "phone": f"phone:{_phone_key(ent.value)}",
               "name": f"name:{_fold(ent.value)}", "location": f"place:Place:{_fold(ent.value)}"}.get(
            ent.kind, f"{sec}:{_fold(label)}|{_fold(ent.value)}")
        f = Finding(category="summary", title=label, value=ent.value, source="user", target=ent, confidence=0.99)
        add(sec, key, label, ent.value, f, status="given")

    # Names Panoptes worked out and trusts (from a personal domain, an address, a profile) are the subject's too.
    trust = report.meta.get("trust", {})
    from panoptes.engine import _truncated
    from panoptes.knowledge import looks_like_name
    all_names = {e.value for e, _d, _v in report.entities.values() if e.kind == "name"}
    all_names |= {re.split(r"\s\(@", f.value)[0] for f in findings if f.category in ("alias", "profile")
                  and "name" in f.title.lower() + " display title"}
    for ent, depth, via in list(report.entities.values()):
        if ent.kind != "name" or depth == 0 or str(ent) in doubtful or trust.get(str(ent), 0) < 0.8 \
                or not looks_like_name(ent.value) or _truncated(ent.value, all_names):
            continue
        f = Finding(category="summary", title="Name", value=ent.value, source="pivot", target=ent,
                    confidence=trust[str(ent)], data={"via": via})
        item = add("identity", "name:" + _fold(ent.value), "Name", ent.value, f)
        item.note = item.note or f"worked out from {str(via).split(' → ')[-1]}"

    for f in synthesized:
        sec = route(f, doubtful)
        if f.category == "insight":
            # the same insight about several entities ("Unverified lead" × 8) is one item that names them all
            item = add("insights", f"ins:{_fold(f.title)}|{_fold(f.value[:80])}", f.title, f.value, f)
            item.severity = f.data.get("severity", "info")
            if len(item.targets) > 1:
                item.note = f"applies to {len(item.targets)}: {', '.join(sorted(item.targets)[:8])}"
                item.label = f"{f.title} ({len(item.targets)})"
            continue
        label = f.title
        if f.title == "Name":
            key = "name:" + _fold(f.value)
        elif f.title == "Email":
            key = "email:" + f.value.lower()
        elif f.title == "Phone":
            key = "phone:" + _phone_key(f.value)
        elif f.title in ("Location", "Address"):
            key, label = f"place:{'Address' if f.title == 'Address' else 'Place'}:{_fold(f.value)}", (
                "Address" if f.title == "Address" else "Place")
        elif f.title == "Time zone":
            key = "place:Time zone:best"
        else:
            key = f"{sec}:{_fold(f.title)}|{_fold(f.value)}"
        item = add(sec, key, label, f.value, f)
        item.confidence = max(item.confidence, f.confidence)
        if f.title in ("Name", "Location", "Address", "Close associate"):
            item.note = f"{len(f.sources - {'correlation'})} independent source(s)"

    # Only names that correlation actually voted for are "Name"; any other display name is an alias.
    voted = {_fold(f.value) for f in synthesized if f.category == "summary" and f.title == "Name"}
    voted |= {_fold(e.value) for e, d, _ in list(report.entities.values()) if e.kind == "name" and d == 0}
    for f in findings:
        sec = route(f, doubtful)
        key, label, value = _item_key(sec, f)
        if label == "Name" and key[5:] not in voted:
            label = "Alias / display name"
        if sec == "unverified":
            key = f"unv:{f.target}:{key}"
            label = f"{f.title}  ({f.target})"
        elif str(f.target) in organisations and sec in ("identity", "contact", "places", "social", "gaming", "dev", "accounts", "details",
                                                        "vehicles", "finance", "infra"):
            sec, key, label = "work", f"org:{f.target}:{key}", f"{f.target.value}: {f.title}"     # the employer's, not the person's
        add(sec, key, label, value, f)

    for f in kin.shown:
        item = add("family", f"family:{_fold(f.title)}|{_fold(f.value)}", f.title, f.value, f)
        item.note = str(f.data.get("note") or "")
    if kin.left_out:
        note = Finding("insight", "Family statements left out", f"{kin.left_out} statement(s) about family or marriage aren't certain enough for the "
                       "profile. They are in the list of findings.", "family", report.targets[0] if report.targets else Entity("name", ""), 0.9)
        add("insights", "ins:family", note.title, note.value, note).severity = "info"

    _apply_ownership(buckets, who)
    timeline = _timeline(findings, doubtful)
    _account_cards(buckets, findings)

    sections: list[Section] = []
    for key, title in SECTIONS:
        if key == "timeline":
            items = timeline
        else:
            items = list(buckets[key].values())
        for it in items:
            if it.status != "given":
                it.status = _status(it)
        if key == "identity":
            items.sort(key=lambda i: (IDENTITY_ORDER.index(i.label) if i.label in IDENTITY_ORDER else len(IDENTITY_ORDER),
                                      i.status != "given", -i.score, i.value.lower()))
        elif key == "insights":
            sev = {"high": 0, "medium": 1, "low": 2, "info": 3}
            items.sort(key=lambda i: (sev.get(i.severity or "info", 9), -i.confidence, i.label))
        elif key == "travel":
            items.sort(key=lambda i: (max((str(f.data.get("date") or "") for f in i.findings), default=""), i.confidence), reverse=True)
            if (lands := countries_in(items)) and len(items) > 1:
                items.insert(0, ProfileItem("travel:countries", "travel", "Countries", ", ".join(lands), max(i.confidence for i in items),
                                            {s for i in items for s in i.sources}, note=f"from the {len(items)} entries below"))
        elif key == "vehicles":                                   # what it is, then where it was, newest first
            when = lambda i: max((str(f.data.get("date") or "") for f in i.findings), default="")
            items.sort(key=lambda i: (-i.score, i.label.lower(), i.value.lower()))
            items.sort(key=when, reverse=True)
            items.sort(key=lambda i: (i.status != "given", bool(when(i))))
        elif key != "timeline":
            items.sort(key=lambda i: (i.status != "given", -i.score, i.label.lower(), i.value.lower()))
        if items:
            sections.append(Section(key, title, items, len(items)))

    # Headline: the one-glance answer to "who is this?"
    def top(sec_key: str, label: str | None = None, sure: float = 0.0) -> str | None:
        s = next((s for s in sections if s.key == sec_key), None)
        if not s:
            return None
        it = next((i for i in s.items if (label is None or i.label == label) and i.confidence >= sure), None)
        return it.value if it else None
    accounts = sum(s.total for s in sections if s.key in ("social", "gaming", "dev", "accounts"))
    registry = _registry_title(report)
    thing = registry or _thing(report)
    if thing:
        first = ("places", "work") if registry else ("vehicles",)
        sections.sort(key=lambda s: s.key not in first)
    headline = {
        "name": thing or top("identity", "Name"),
        "thing": thing,
        "place": top("places", "Place", 0.45) or top("places", "Address", 0.45),       # under the name: not a namesake's
        "time_zone": (top("places", "Time zone", 0.3) or "").split(" - ")[0] or None,
        "accounts": accounts,
        "emails": sum(1 for s in sections if s.key == "contact" for i in s.items if i.label == "Email"),
        "phones": sum(1 for s in sections if s.key == "contact" for i in s.items if i.label == "Phone"),
        "exposure": top("identity", "Exposure score"),
        "confirmed": sum(1 for s in sections if s.key not in ("timeline", "leads", "unverified")
                         for i in s.items if i.status == "confirmed"),
    }
    return Profile(sections=sections, headline=headline, findings=len(report.findings), entities=len(report.entities),
                   final=bool(report.finished) if final is None else final, people=who)


VEHICLE_KINDS = ("plate", "vin", "aircraft", "flight", "ship")
THINGS = VEHICLE_KINDS + ("link", "tracker", "iban", "id-number")


def _registry_title(report: Report) -> str | None:
    labels = {"parcel": "Land", "licence": "Licence", "location": ""}
    if not report.targets or any(t.kind not in labels for t in report.targets):
        return None
    if all(t.kind == "location" for t in report.targets) and not any(
            f.source in ("is-land", "reykjavik-records", "address-registers", "at-address") for f in list(report.findings.values())):
        return None
    return ", ".join(f"{labels[e.kind]} {e.value}".strip() for e in report.targets[:3])


def _thing(report: Report) -> str | None:
    """A search for a vehicle, a link or a number has its own headline."""
    asked = [e for e, d, _ in list(report.entities.values()) if d == 0]
    if not asked or any(e.kind not in THINGS for e in asked):
        return None
    mine = {e.key() for e in asked}
    best = next((f for title in ("Vehicle (", "Aircraft", "Route", "Written about", "Vehicle make", "Page title", "Title", "Text of the post",
                               "Discord server", "Posted by", "Paid for the site's ads", "Bank account", "ID number")
                 for f in list(report.findings.values()) if f.title.startswith(title) and f.target.key() in mine), None)
    names = ", ".join(e.value for e in asked[:3])
    what = best.value.removeprefix(names).strip(" ·:") if best else ""
    return f"{names} - {what[:90].rsplit(' · ', 1)[0] if len(what) > 90 else what}" if what else names


def _apply_ownership(buckets: dict[str, dict[str, ProfileItem]], who) -> None:
    """What a page shows is only as sure as the page being the subject's: existence and ownership multiply."""
    for sec, items in buckets.items():
        if sec in ("insights", "unverified", "leads", "family"):
            continue
        for it in items.values():
            real = [f for f in it.findings if f.kind != "conclusion"]
            owned = [(f, o) for f in real if (o := who.of(f)) is not None]
            if not owned or it.status == "given":
                continue
            free = [f.confidence for f in real if who.of(f) is None and f.category != "breach"]
            f, best = max(owned, key=lambda x: x[1])
            it.ownership = round(best, 3)
            it.ownership_why = who.reason(f)
            # An account found by name does exist: what is uncertain is whose it is, and that is the ownership. Its
            # 'might be a namesake' score must not be counted a second time.
            exists = 0.97 if any("name match" in x.title and x.category == "account" and not x.data.get("namesake")
                                 for x in real) else it.confidence
            it.confidence = round(max([exists * best, *free]), 3)


FACT_SECTIONS = ("details", "identity", "places", "work", "education", "media", "activity")


def _account_cards(buckets: dict[str, dict[str, ProfileItem]], findings: list[Finding]) -> None:
    """Each account lists what its own profile page says (name, user ID, place, bio, picture, join date...): the
    same facts stay in their sections too, but here they read as one card per account."""
    by_page: dict[str, list[Finding]] = {}
    for f in findings:
        if f.url and f.category not in ("account", "alt-account", "lead", "web", "news", "image-match"):
            by_page.setdefault(_url_key(f.url), []).append(f)
            prof = f.data.get("profile")
            if isinstance(prof, str) and prof.startswith("http"):
                by_page.setdefault(_url_key(prof), []).append(f)
    for sec in ("social", "gaming", "dev", "accounts"):
        for item in buckets[sec].values():
            seen, facts = set(), []
            pages = {_url_key(u) for u in [item.url] + [f.url for f in item.findings] if u}
            for page in pages:
                for f in by_page.get(page, []):
                    label = re.sub(r"\s*\(.*?\)", "", f.title)
                    plat = _platform(re.sub(r"\s*\(.*?\)", "", item.label))
                    if plat and label.lower().startswith(plat.lower() + " "):
                        label = label[len(plat) + 1:]
                    key = (label.lower(), f.value.lower()[:200])
                    if key in seen or not f.value:
                        continue
                    seen.add(key)
                    facts.append((label[:1].upper() + label[1:], f.value[:300]))
            item.facts = facts[:25]


def profile_text(profile: Profile, limit: int = 12) -> str:
    """Plain-text dossier (CLI, logs)."""
    h = profile.headline
    lines = [f"PROFILE{'' if profile.final else ' (live)'}: {h.get('name') or 'unknown name'}"
             + (f" · {h['place']}" if h.get("place") else "")]
    for s in profile.sections:
        lines.append(f"\n{s.title} ({s.total})")
        for it in s.items[:limit]:
            lines.append(f"  {it.label}: {it.value}  [{it.confidence_label} {it.status}; {', '.join(sorted(it.sources))[:60]}]")
        if s.total > limit:
            lines.append(f"  … {s.total - limit} more")
    return "\n".join(lines)


__all__ = ["build_profile", "profile_text", "Profile", "ProfileItem", "Section", "SECTIONS", "parse_date", "route"]
