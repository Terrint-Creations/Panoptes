"""What a breach actually means: what leaked, where, when, and how sure that is.

Breach lookups mostly answer "this address is in a leak called X". This module turns that into an explanation, using
a catalogue of about a thousand documented breaches (Have I Been Pwned's public list merged with XposedOrNot's) that
is cached on this computer. No address is ever sent to fetch the catalogue.

Levels of certainty are kept apart, and always named:
  confirmed   the leaked record itself was seen (a leak database returned these fields for this exact identifier)
  likely      a provider says this identifier is in the breach, and the breach is documented to contain these fields.
              Not every record in a breach has every field, so this is likely rather than certain
  possible    the only link is that an account exists on a service that was breached
  unknown     a provider lists the leak, but nobody documented its contents
"""
from __future__ import annotations

import html
import json
import re
import time

import httpx

from panoptes.config import CACHE_DIR

CATALOGUE = CACHE_DIR / "breach_catalogue.json"
MAX_AGE = 3 * 86400
HIBP_URL = "https://haveibeenpwned.com/api/v3/breaches"
XON_URL = "https://api.xposedornot.com/v1/breaches"
TITLES = ("Data breach", "Breach of this site", "Possible exposure")

# Every provider's word for a kind of data -> one wording, in order of how much harm it does when leaked.
TIERS: list[tuple[str, tuple[str, ...]]] = [
    ("critical", ("passwords", "historical passwords", "security questions and answers", "password hints", "PINs",
                  "auth tokens", "encrypted keys", "mnemonic phrases", "credit cards", "credit card CVV",
                  "bank account numbers", "social security numbers", "government IDs", "passport numbers",
                  "driver's licenses", "personal health data", "health insurance information", "HIV statuses",
                  "biometric data", "browsing histories", "private messages", "email messages", "SMS messages",
                  "chat logs", "taxation records")),
    ("high", ("phone numbers", "physical addresses", "dates of birth", "latitude and longitude pairs",
              "partial credit card data", "financial transactions", "account balances", "credit scores",
              "credit status information", "loan information", "sexual orientations", "sexual preferences",
              "sexual fetishes", "religions", "ethnicities", "races", "political views", "mothers maiden names",
              "places of birth", "recovery email addresses", "vehicle identification numbers",
              "licence plates", "IMEI numbers", "payment histories", "photos", "family members' names",
              "spouses names", "address book contacts", "income levels", "net worths")),
    ("medium", ("names", "usernames", "IP addresses", "employers", "job titles", "geographic locations", "purchases",
                "social media profiles", "device information", "genders", "nationalities", "marital statuses")),
]
TIER = {w.lower(): t for t, words in TIERS for w in words}
KNOWN = [w for _t, words in TIERS for w in words]
RANK = {w.lower(): i for i, w in enumerate(KNOWN)}
WORDING = {w.lower(): w for w in KNOWN}
TIER_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}
ALIASES = {
    "password": "passwords", "passwd": "passwords", "hash": "passwords", "hashed_password": "passwords",
    "pass": "passwords", "salt": "passwords", "password_hash": "passwords", "password_salt": "passwords",
    "email": "email addresses", "emails": "email addresses", "email address": "email addresses",
    "username": "usernames", "nicknames": "usernames", "login": "usernames",
    "name": "names", "full_name": "names", "first_name": "names", "last_name": "names", "middle_name": "names",
    "phone": "phone numbers", "address": "physical addresses", "street": "physical addresses",
    "city": "geographic locations", "country": "geographic locations", "state": "geographic locations",
    "region": "geographic locations", "location": "geographic locations", "zip": "physical addresses",
    "postcode": "physical addresses", "dob": "dates of birth", "birthdate": "dates of birth",
    "date of birth": "dates of birth", "ip": "IP addresses", "ip_address": "IP addresses", "lastip": "IP addresses",
    "regip": "IP addresses", "gender": "genders", "company": "employers", "company_name": "employers",
    "ssn": "social security numbers", "social": "social media profiles", "government issued ids": "government IDs",
    "national ids": "government IDs", "government ids": "government IDs", "cc": "credit cards",
    "credit_card": "credit cards", "cvv": "credit card CVV", "vin": "vehicle identification numbers",
    "vehicle identification numbers (vins)": "vehicle identification numbers",
    "vehicle registration plates": "licence plates", "vehicle registration numbers": "licence plates",
    "nationality": "nationalities", "occupations": "job titles", "token": "auth tokens",
    "security_answer": "security questions and answers", "profile_name": "names", "domain": "website URLs",
}
NOT_DATA = {"id", "uid", "userid", "source", "created", "database_name", "_domain", "origin", "unparsed"}

# Compilations: not one hacked site but many, so there is no single place it leaked from.
COMPILATION = re.compile(r"\b(comb|combo ?lists?|collection[- ]?#?\d|anti ?public|exploit\.?in|stealer ?logs?|redline|"
                         r"naz\.?api|compilation|credential stuffing|2844 ?breaches|telegram combolists|ulp|"
                         r"unknown leak)\b", re.I)
STEALER = re.compile(r"stealer|redline|naz\.?api|raccoon|lumma|vidar|\bulp\b", re.I)
MONTHS = ("", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")

_catalogue: "Catalogue | None" = None


def fold(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def canonical(name: str) -> str:
    n = re.sub(r"\.(com|net|org|io|co|ru|de|fr|uk|me|tv|gg)$", "", (name or "").strip(), flags=re.I)
    n = re.sub(r"[-_ ]+(scraped|speculated|dump|leak|breach)$", "", n, flags=re.I)
    return n[:1].upper() + n[1:] if n else name


def data_type(raw: str) -> str | None:
    """One provider's label for a kind of data, in the common wording ('Date of birth', 'dob' -> 'dates of birth')."""
    s = re.sub(r"\s+", " ", str(raw or "")).strip()
    low = s.lower()
    if not low or low in NOT_DATA:
        return None
    if low in ALIASES:
        return ALIASES[low]
    if low in WORDING:
        return WORDING[low]
    return s if s[:2].isupper() else s[:1].lower() + s[1:]


def data_types(raw) -> list[str]:
    """De-duplicated, most harmful first."""
    if isinstance(raw, str):
        raw = raw.split(";")
    out = list(dict.fromkeys(t for t in (data_type(x) for x in raw or []) if t))
    return sorted(out, key=lambda t: (RANK.get(t.lower(), 500), t.lower() == "email addresses"))


def tier(types) -> str:
    return min((TIER.get(t.lower(), "low") for t in types), key=TIER_ORDER.get, default="low")


def severity(types) -> str:
    return {"critical": "high", "high": "medium", "medium": "low", "low": "low"}[tier(types)]


def when_text(date: str | None) -> str | None:
    """'2012-05-05' -> 'May 2012'; '2016' -> '2016'."""
    m = re.match(r"(\d{4})(?:-(\d{1,2}))?", str(date or ""))
    if not m:
        return None
    month = int(m.group(2) or 0)
    return f"{MONTHS[month]} {m.group(1)}" if 1 <= month <= 12 else m.group(1)


def _months(date: str | None) -> tuple[int, bool] | None:
    m = re.match(r"(\d{4})(?:-(\d{1,2}))?", str(date or ""))
    return (int(m.group(1)) * 12 + int(m.group(2) or 6), bool(m.group(2))) if m else None


def gap(a: str | None, b: str | None) -> int | None:
    """Months between two dates (None when either is unknown)."""
    x, y = _months(a), _months(b)
    if not x or not y:
        return None
    d = abs(x[0] - y[0])
    return d if x[1] and y[1] else max(0, d - 6)      # a bare year is anywhere in that year


def people(n) -> str | None:
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    for size, unit in ((10 ** 9, " billion"), (10 ** 6, " million")):
        if n >= size:
            return f"{n / size:.1f}".removesuffix(".0") + unit
    return f"{n:,}"


def password_storage(description: str, risk: str | None = None) -> str | None:
    """How the leaked passwords were stored, which decides whether they can be read."""
    d = description or ""
    # "hints in plain text" and "cracked back to plain text" aren't passwords stored in plain text
    if re.search(r"(plain[- ]?text|clear[- ]?text|unencrypted|unhashed) (\w+ )?passwords?\b(?! hint)|"
                 r"passwords?\b(?! hint)(?:(?! hint|back |hash|encrypt|crypt|convert|resol|crack)[^.]){0,45}?"
                 r"\b(in|as) (plain|clear)[- ]?text", d, re.I):
        return "in plain text"
    m = re.search(r"\b(bcrypt|argon2\w*|scrypt|PBKDF2)\b", d, re.I)
    if m:
        return f"hashed with {m.group(1).lower()}, slow to crack"
    m = re.search(r"((?:un)?salted\s+)?\b(MD5|SHA-?1|SHA-?256|SHA-?512|DES|3DES|phpass)\b", d, re.I)
    if m and re.search(r"password", d, re.I):
        salt = (m.group(1) or "").strip().lower()
        if re.search(r"no salt|without (a )?salt|not salted", d, re.I):
            salt = "unsalted"
        algo = re.sub(r"^SHA(?=\d)", "SHA-", m.group(2).upper())
        return f"{salt + ' ' if salt else ''}{algo}" + (", crackable" if algo in ("MD5", "SHA-1", "DES") else " hashes")
    return {"plaintext": "in plain text", "plaintextpassword": "in plain text",
            "easytocrack": "weakly hashed, crackable", "hardtocrack": "strongly hashed"}.get((risk or "").lower())


def _plain(description: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", "", description or ""))
    return re.sub(r"\s+", " ", text).strip()


class Catalogue:
    """Documented breaches, findable by name (any spelling) or by the domain they came from."""

    def __init__(self, entries: list[dict]):
        self.entries = entries
        self.names: dict[str, list[dict]] = {}
        self.domains: dict[str, list[dict]] = {}
        self.ids = {e["name"]: e for e in entries}
        for e in entries:
            spellings = [e["name"], e["title"], canonical(e["name"]), *e.get("aka", [])]
            for n in {fold(x) for x in spellings} - {""}:
                self.names.setdefault(n, []).append(e)
            if e.get("domain"):
                self.domains.setdefault(e["domain"], []).append(e)

    def lookup(self, name: str, date: str | None = None, domain: str | None = None) -> dict | None:
        """The documented breach a provider means by this name. Sites get breached more than once, so the date
        decides between them; a breach years apart from the one named is a different breach and is refused."""
        raw = (name or "").strip().lower()
        if raw in ("", "unknown leak"):
            return None
        by_name = self.names.get(fold(name)) or self.names.get(fold(canonical(name))) or []
        host = (domain or (raw if re.fullmatch(r"[a-z0-9\-]+(\.[a-z0-9\-]+)+", raw) else "")).lower().removeprefix("www.")
        if not by_name or host:
            pool = list({id(e): e for e in by_name + self.domains.get(host, [])}.values())
        else:
            pool = list(by_name)
        if not pool:
            return None
        scored = [(g, e) for e in pool for g in [gap(date, e.get("date"))] if g is not None]
        if scored:
            g, best = min(scored, key=lambda x: (x[0], x[1] not in by_name))
            if g <= 24:
                return best
            # Dumps are often dated when they surfaced: an exact name with only one such breach still fits.
            return by_name[0] if len(by_name) == 1 and len(pool) == 1 and g <= 72 else None
        if len(by_name) == 1:
            return by_name[0]
        return pool[0] if len(pool) == 1 else None

    def at(self, domain: str) -> list[dict]:
        hits = self.domains.get((domain or "").lower().removeprefix("www."), [])
        return sorted(hits, key=lambda e: e.get("date") or "")

    def search(self, text: str) -> list[dict]:
        t = fold(text)
        hits = [e for e in self.entries if t and (t in fold(e["title"]) or t in fold(e["name"])
                                                  or t in fold(e.get("domain") or ""))]
        return sorted(hits, key=lambda e: (fold(e["title"]) != t, -(e.get("records") or 0)))


def build(hibp: list[dict], xon: list[dict]) -> list[dict]:
    """Merge both public lists into one entry per breach."""
    out: list[dict] = []
    for b in hibp:
        if b.get("IsFabricated") or b.get("IsRetired"):
            continue
        desc = _plain(b.get("Description"))
        out.append({"name": b.get("Name") or "", "title": html.unescape(b.get("Title") or b.get("Name") or ""),
                    "domain": (b.get("Domain") or "").lower(), "date": b.get("BreachDate"),
                    "records": b.get("PwnCount"), "types": data_types(b.get("DataClasses")), "about": desc,
                    "passwords": password_storage(desc), "verified": bool(b.get("IsVerified")),
                    "sensitive": bool(b.get("IsSensitive")), "spam": bool(b.get("IsSpamList")),
                    "stealer": bool(b.get("IsStealerLog")), "in": ["hibp"], "reference": b.get("DisclosureUrl"),
                    "url": f"https://haveibeenpwned.com/Breach/{b.get('Name')}"})
    cat = Catalogue(out)
    for b in xon:
        name, date = b.get("breachID") or "", (b.get("breachedDate") or "")[:10]
        domain = (b.get("domain") or "").lower()
        desc, types = _plain(b.get("exposureDescription")), data_types(b.get("exposedData"))
        pw = password_storage(desc, b.get("passwordRisk"))
        pool = cat.names.get(fold(name), []) + (cat.domains.get(domain, []) if domain else [])
        same = next((e for e in pool if (gap(e.get("date"), date) or 0) <= 14), None)
        if same:
            same["types"] = data_types(same["types"] + types)
            same["passwords"] = same["passwords"] or pw
            same["industry"] = b.get("industry")
            same["in"] = sorted(set(same["in"]) | {"xposedornot"})
            same.setdefault("aka", []).append(name)
            continue
        out.append({"name": name, "title": name, "domain": domain, "date": date, "records": b.get("exposedRecords"),
                    "types": types, "about": desc, "passwords": pw, "verified": bool(b.get("verified")),
                    "sensitive": bool(b.get("sensitive")), "spam": False, "in": ["xposedornot"],
                    "stealer": b.get("breachType") == "StealerLogs", "industry": b.get("industry"),
                    "reference": b.get("referenceURL") or None, "url": f"https://xposedornot.com/breach/{name}"})
    return out


def use(entries: list[dict]) -> Catalogue:
    global _catalogue
    _catalogue = Catalogue(entries)
    return _catalogue


def catalogue() -> Catalogue:
    """The catalogue in memory, or the copy on disk however old (empty until the first search that needs it)."""
    if _catalogue is None:
        try:
            use(json.loads(CATALOGUE.read_text(encoding="utf-8"))["entries"])
        except (OSError, ValueError, KeyError, TypeError):
            use([])
    return _catalogue


async def _refresh(ctx) -> Catalogue:
    try:
        saved = json.loads(CATALOGUE.read_text(encoding="utf-8")).get("saved", 0)
    except (OSError, ValueError, AttributeError):
        saved = 0
    if time.time() - saved < MAX_AGE and catalogue().entries:
        return catalogue()
    from panoptes.sources.base import API_HEADERS
    got: dict[str, list] = {"hibp": [], "xon": []}
    for key, url, pick in (("hibp", HIBP_URL, lambda d: d), ("xon", XON_URL, lambda d: d.get("exposedBreaches"))):
        try:
            r = await ctx.get(url, headers=API_HEADERS, timeout=40)
            got[key] = (pick(r.json()) or []) if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError, AttributeError):
            ctx.log(f"breach catalogue: the {key} list is unavailable", "warning")
    full = bool(got["hibp"] and got["xon"])
    if full or not catalogue().entries:              # never replace a full catalogue with half of one
        entries = build(got["hibp"], got["xon"])
        if entries:
            use(entries)
        if full:                                     # a half-fetched list is kept for this session only
            try:
                CATALOGUE.parent.mkdir(parents=True, exist_ok=True)
                tmp = CATALOGUE.with_suffix(".tmp")
                tmp.write_text(json.dumps({"saved": time.time(), "entries": entries}, ensure_ascii=False),
                               encoding="utf-8")
                tmp.replace(CATALOGUE)
            except OSError:
                pass
    return catalogue()


async def ready(ctx) -> Catalogue:
    """Make sure the catalogue is loaded (downloaded at most every few days; shared by every source)."""
    return await ctx.once("breach-catalogue", lambda: _refresh(ctx))


# ------------------------------------------------------------------------------------------- explaining a finding

KEPT = ("title", "domain", "date", "records", "types", "passwords", "about", "url", "industry", "verified", "stealer", "spam")


def explain(f, cat: Catalogue | None = None) -> None:
    """Work out what leaked, where and when for a breach finding, and write it into its data. Cheap and repeatable:
    it runs again whenever another provider's report is merged in."""
    if f.category != "breach" or f.title not in TITLES:
        return
    d = f.data
    cat = catalogue() if cat is None else cat
    entry = cat.ids.get(d.get("catalogue")) or cat.lookup(f.value, d.get("date"), d.get("domain")) or {}
    if entry:                                   # kept, so a saved case still explains itself without the catalogue
        d["documented"] = {k: entry[k] for k in KEPT if entry.get(k)} | {"about": (entry.get("about") or "")[:900]}
    elif not cat.entries and isinstance(d.get("documented"), dict):
        entry = d["documented"]
    confirmed = data_types(list(d.get("leaked_fields") or []) + list(d.get("secrets_leaked") or []))
    documented = data_types(list(d.get("exposed") or []) + list(entry.get("types") or []))
    likely = [t for t in documented if t not in confirmed]
    stealer = bool(entry.get("stealer")) or bool(STEALER.search(f.value))
    many = stealer or bool(COMPILATION.search(f.value)) or bool(entry.get("spam"))
    if not confirmed and not likely:
        if stealer:
            likely = data_types(["email", "password", "website logins"])
        elif COMPILATION.search(f.value) and fold(f.value) != "unknownleak":
            likely = data_types(["email", "password"])
    place = d.get("domain") or entry.get("domain")
    if stealer:
        where = "computers infected with password-stealing malware (logins saved in their browsers)"
    elif many:
        where = "a compilation of many older leaks (the original sites aren't named)"
    else:
        name = entry.get("title") or f.value
        where = f"{name} ({place})" if place and place.lower() != name.lower() else name
    when = when_text(d.get("date")) or when_text(entry.get("date"))
    better = when_text(entry.get("date"))
    if better and when and when.isdigit() and better.endswith(when):
        when = better                                # a provider's bare year, made precise by the catalogue
    everything = confirmed + likely
    passwords = (entry.get("passwords") or password_storage("", d.get("password_risk"))) if "passwords" in everything \
        else None
    possible = [] if everything else data_types(d.get("provider_fields"))
    for k in ("leaked", "likely_leaked", "possibly_leaked", "where", "when", "passwords_were", "about"):
        d.pop(k, None)
    inferred = f.title == "Possible exposure"
    if confirmed:
        d["leaked"] = confirmed
    if likely:
        d["possibly_leaked" if inferred else "likely_leaked"] = likely
    if possible:
        d["possibly_leaked"] = possible
    d["where"] = where
    if when:
        d["when"] = when
    if passwords:
        d["passwords_were"] = passwords
    if entry.get("about"):
        d["about"] = entry["about"][:900]
    if entry.get("records"):
        d.setdefault("accounts", entry["records"])
    if entry.get("industry"):
        d.setdefault("industry", entry["industry"])
    if entry and not entry.get("verified"):
        d["unverified_breach"] = True
    if entry.get("date"):
        d.setdefault("date", entry["date"])
    d["certainty"] = "possible" if inferred else "confirmed" if confirmed else "likely" if likely else "unknown"
    if everything and not inferred and severity(everything) != "low":
        d["severity"] = severity(everything)
    if not f.url and entry.get("url"):
        f.url = entry["url"]
    d["summary"] = _summary(f, confirmed, likely, possible, when, place, passwords, many, where)


def listed(types: list[str], passwords: str | None = None, n: int = 12) -> str:
    shown = [f"{t} ({passwords})" if t == "passwords" and passwords else t for t in types[:n]]
    return ", ".join(shown) + (f" and {len(types) - n} more" if len(types) > n else "")


def _summary(f, confirmed, likely, possible, when, place, passwords, many, where) -> str:
    head = ", ".join(x for x in (place if not many else None, when) if x)
    parts = [head] if head else []
    if many:
        parts.append(f"from {where}")
    if f.title == "Possible exposure":
        parts.append(f"this service was breached and {f.data.get('account') or 'an account'} exists there; the breach "
                     f"held: {listed(likely, passwords)}")
    elif f.title == "Breach of this site":
        parts.append(f"leaked its users' {listed(likely, passwords)}" if likely else "contents not documented")
    else:
        if confirmed:
            parts.append(f"leaked: {listed(confirmed, passwords)}")
        if likely:
            parts.append(f"{'also likely' if confirmed else 'likely leaked'}: {listed(likely, passwords)}")
        if not confirmed and not likely:
            parts.append("which data leaked isn't documented" + (
                f" (all leaks listing this {f.target.kind}, taken together, hold {listed(possible)})" if possible else ""))
    n = people(f.data.get("accounts"))
    if n:
        parts.append(f"{n} accounts affected")
    if f.data.get("unverified_breach"):
        parts.append("the breach itself is unverified")
    return " · ".join(parts)


def display(f) -> str:
    """A finding's value for people to read: breaches say what leaked and where."""
    s = f.data.get("summary") if f.category == "breach" else None
    return f"{f.value} - {s}" if isinstance(s, str) and s else f.value


# ------------------------------------------------------------------------------------------- the whole case

def excluded_targets(report) -> set[str]:
    """Identifiers that may be somebody else's: guessed handles and pivots whose profiles name another person."""
    from panoptes.knowledge import doubtful_entities
    from panoptes.profile import unconfirmed_guesses
    return doubtful_entities(report) | unconfirmed_guesses(report)


CERTAINTY_ORDER = {"confirmed": 0, "likely": 1, "unknown": 2, "possible": 3}


def rows(report) -> list[dict]:
    """One row per breach for reports and the app: where, when, what, how sure, who says so."""
    doubtful = excluded_targets(report)
    out = []
    for f in list(report.findings.values()):
        if f.category != "breach":
            continue
        d = f.data
        explained = f.title in TITLES
        types = (d.get("leaked") or []) + (d.get("likely_leaked") or [])
        out.append({
            "target": str(f.target), "title": f.title, "breach": f.value, "where": d.get("where") or "",
            "when": d.get("when") or when_text(d.get("date")) or "",
            "confirmed": d.get("leaked") or [], "likely": d.get("likely_leaked") or [],
            "possible": d.get("possibly_leaked") or [], "passwords": d.get("passwords_were") or "",
            "accounts": people(d.get("accounts")) or "", "about": d.get("about") or "",
            "certainty": d.get("certainty") or "reported",
            "note": (d.get("summary") or "") if not explained else (d.get("note") or ""),
            "severity": severity(types) if types else d.get("severity") or "info",
            "sources": sorted(f.sources), "confidence": f.confidence, "url": f.url,
            "doubtful": str(f.target) in doubtful, "finding": f})
    sev = {"high": 0, "medium": 1, "low": 2, "info": 3}
    out.sort(key=lambda r: (r["doubtful"], r["title"] == "Possible exposure", r["title"] not in TITLES,
                            CERTAINTY_ORDER.get(r["certainty"], 4), sev.get(r["severity"], 4), r["breach"].lower()))
    return out


def by_type(findings) -> dict[str, list]:
    """kind of data -> the breaches (findings) it leaked or likely leaked in."""
    out: dict[str, list] = {}
    for f in findings:
        for t in (f.data.get("leaked") or []) + (f.data.get("likely_leaked") or []):
            out.setdefault(t, []).append(f)
    return dict(sorted(out.items(), key=lambda kv: (RANK.get(kv[0].lower(), 500), -len(kv[1]))))


def label(f) -> str:
    y = str(f.data.get("date") or "")[:4]
    return f"{f.value} ({y})" if y.isdigit() and y not in f.value else f.value


def insights(findings) -> list[tuple]:
    """(target, title, text, severity, confidence) statements about what leaked, for the correlation step."""
    out = []
    per: dict = {}
    for f in findings:
        if f.category == "breach" and f.title == "Data breach":
            per.setdefault(f.target, []).append(f)
    for target, fs in per.items():
        exact = target.kind in ("email", "phone")
        what = by_type(fs)
        lines = []
        for t, hits in what.items():
            if t == "email addresses" and target.kind == "email":
                continue
            hits = sorted(hits, key=lambda f: str(f.data.get("date") or ""), reverse=True)
            lines.append(f"{t}: " + ", ".join(label(f) for f in hits[:4])
                         + (f" and {len(hits) - 4} more" if len(hits) > 4 else ""))
        if lines:
            sure = any(f.data.get("leaked") for f in fs)
            text = ("Confirmed or likely leaked" if sure else "Likely leaked") \
                + ("" if exact else " (could be different people using the same value)") + " - " + "; ".join(lines[:9]) \
                + (f"; and {len(lines) - 9} more kinds of data" if len(lines) > 9 else "")
            out.append((target, "What was leaked" if exact else "What was leaked (unconfirmed)", text,
                        severity(what) if exact else "low", 0.9 if exact else 0.5))
        unknown = [f for f in fs if f.data.get("certainty") == "unknown"]
        if unknown and exact:
            out.append((target, "Leaks with undocumented contents",
                        f"{len(unknown)} leak(s) list this {target.kind}, but what they held isn't documented: "
                        + ", ".join(label(f) for f in unknown[:8]) + ("…" if len(unknown) > 8 else ""), "info", 0.8))
        readable = [f for f in fs if "passwords" in (f.data.get("leaked") or []) + (f.data.get("likely_leaked") or [])
                    and not re.search(r"slow to crack|strongly", f.data.get("passwords_were") or "")]
        if readable and exact:
            names = ", ".join(label(f) for f in readable[:6])
            out.append((target, "Passwords to consider compromised",
                        f"Passwords from {names}{' and others' if len(readable) > 6 else ''} may be readable or "
                        "crackable. Whoever owns this account should change them, and change them anywhere else the "
                        "same password was used.", "high", 0.85))
    return out


def stealer_summary(s: dict) -> str:
    """Plain words for one info-stealer infection record."""
    user, corp = s.get("total_user_services") or 0, s.get("total_corporate_services") or 0
    stolen = (f"saved logins for {user + corp} service(s)" + (f", {corp} of them corporate" if corp else "")
              if user or corp else "the browser's saved logins")
    when = when_text((s.get("date_compromised") or "")[:10])
    return " · ".join(x for x in (
        when,
        f"where: a computer infected with {s.get('stealer_family') or 'password-stealing malware'}"
        + (f", {s['operating_system']}" if s.get("operating_system") else ""),
        f"likely stolen: {stolen}; such malware usually also takes cookies and autofill data") if x)
