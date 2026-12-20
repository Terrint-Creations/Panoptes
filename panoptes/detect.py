"""Figure out what kind of thing the user typed."""
from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlparse

from panoptes.models import KINDS, Entity
from panoptes.plates import FLIGHT, clean_plate, plate_countries, squeeze, vehicle_kind

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$")
BTC_RE = re.compile(r"^(?:[13][a-km-zA-HJ-NP-Z1-9]{25,34}|bc1[a-z0-9]{25,62})$")
ETH_RE = re.compile(r"^0x[a-fA-F0-9]{40}$")
B58 = "1-9A-HJ-NP-Za-km-z"
CRYPTO: list[tuple[str, re.Pattern]] = [
    ("Bitcoin", BTC_RE), ("Ethereum", ETH_RE), ("Tron", re.compile(rf"^T[{B58}]{{33}}$")),
    ("Litecoin", re.compile(rf"^(?:ltc1[a-z0-9]{{25,62}}|[LM][{B58}]{{33}})$")),
    ("Dogecoin", re.compile(rf"^D[5-9A-HJ-NP-U][{B58}]{{32}}$")),
    ("Monero", re.compile(rf"^[48][0-9AB][{B58}]{{93}}$")), ("Solana", re.compile(rf"^[{B58}]{{43,44}}$"))]
TRACKER_RE = re.compile(r"^(?:UA-\d{4,10}(?:-\d{1,4})?|G-[A-Z0-9]{10}|GTM-[A-Z0-9]{5,8}|(?:ca-)?pub-\d{10,20})$")
# 'x.com/jdoe/status/1', as people copy it without the https://
URL_PATH_RE = re.compile(r"^(?:[A-Za-z0-9\-]+\.)+[A-Za-z]{2,24}/[^\s/]\S*$")
HASH_RE = re.compile(r"^(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{40}|[a-fA-F0-9]{64})$")
CVE_RE = re.compile(r"^CVE-\d{4}-\d{4,7}$", re.I)
ASN_RE = re.compile(r"^ASN?\s?(\d{1,10})$", re.I)
VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$", re.I)
VIN_VALUES = {**{str(i): i for i in range(10)}, **dict(zip("ABCDEFGH", range(1, 9))), **dict(zip("JKLMN", range(1, 6))),
              "P": 7, "R": 9, **dict(zip("STUVWXYZ", range(2, 10)))}
VIN_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
FILE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic", ".webp", ".gif", ".pdf", ".docx", ".xlsx",
             ".pptx", ".doc", ".xls", ".odt", ".mp4", ".mov", ".mp3", ".wav")
PHONE_RE = re.compile(r"^\+?[\d\s().\-]{7,20}$")
COORD_RE = re.compile(r"^\s*(-?\d{1,2}(?:\.\d+)?)\s*[, ]\s*(-?\d{1,3}(?:\.\d+)?)\s*$")
ONION_RE = re.compile(r"^(?:https?://)?([a-z2-7]{16}|[a-z2-7]{56})\.onion(?:[/:].*)?$", re.I)
MAC_RE = re.compile(r"^[0-9A-Fa-f]{2}(?:[:\-][0-9A-Fa-f]{2}){5}$")
COMPANY_RE = re.compile(r"\b(inc|inc\.|llc|l\.l\.c\.|ltd|ltd\.|limited|gmbh|corp|corp\.|corporation|plc|s\.a\.|"
                        r"sa|ag|bv|b\.v\.|nv|llp|s\.p\.a\.|spa|ltda|s\.a\.s\.|sas|sdn bhd|pvt|pte|ооо|оао|зао|пао|ао|тов|тоо|srl|s\.r\.l\.|oy|ab|as|pty|co\.|company|holdings|group|tbk|berhad|bhd|kft|zrt|doo|d\.o\.o\.?|eood|ood|a\.ş\.?|aş|şti|jsc|pjsc|k\.k\.?)$"
                        # and the countries that put the form first
                        r"|^(ооо|оао|зао|пао|ао|тов|тоо|пат|прат|pt|ud|sia|uab|شركة|株式会社)\s+\S", re.I)

# host -> regex capturing the handle from the URL path
SOCIAL_PROFILE_PATTERNS: dict[str, re.Pattern] = {
    "github.com": re.compile(r"^/([A-Za-z0-9\-]{1,39})/?$"),
    "twitter.com": re.compile(r"^/([A-Za-z0-9_]{1,15})/?$"),
    "x.com": re.compile(r"^/([A-Za-z0-9_]{1,15})/?$"),
    "instagram.com": re.compile(r"^/([A-Za-z0-9_.]{1,30})/?$"),
    "tiktok.com": re.compile(r"^/@([A-Za-z0-9_.]{1,30})/?$"),
    "reddit.com": re.compile(r"^/(?:u|user)/([A-Za-z0-9_\-]{3,20})/?$"),
    "youtube.com": re.compile(r"^/@([A-Za-z0-9_.\-]{3,30})/?$"),
    "twitch.tv": re.compile(r"^/([A-Za-z0-9_]{3,25})/?$"),
    "gitlab.com": re.compile(r"^/([A-Za-z0-9_.\-]{2,255})/?$"),
    "medium.com": re.compile(r"^/@([A-Za-z0-9_.]{1,30})/?$"),
    "keybase.io": re.compile(r"^/([A-Za-z0-9_]{2,16})/?$"),
    "facebook.com": re.compile(r"^/([A-Za-z0-9.]{5,50})/?$"),
    "linkedin.com": re.compile(r"^/in/([A-Za-z0-9\-_%]{3,100})/?$"),
    "t.me": re.compile(r"^/([A-Za-z0-9_]{5,32})/?$"),
    "revolut.me": re.compile(r"^/([A-Za-z0-9_.\-]{2,40})/?$"),
    "paypal.me": re.compile(r"^/([A-Za-z0-9_.\-]{2,40})/?$"),
    "cash.app": re.compile(r"^/\$([A-Za-z0-9_.\-]{1,30})/?$"),
    "venmo.com": re.compile(r"^/(?:u/)?([A-Za-z0-9_.\-]{2,40})/?$"),
    "ko-fi.com": re.compile(r"^/([A-Za-z0-9_]{2,40})/?$"),
    "buymeacoffee.com": re.compile(r"^/([A-Za-z0-9_]{2,40})/?$"),
    "pinterest.com": re.compile(r"^/([A-Za-z0-9_]{3,30})/?$"),
    "open.spotify.com": re.compile(r"^/user/([A-Za-z0-9_.\-]{2,40})/?$"),
    "steamcommunity.com": re.compile(r"^/id/([A-Za-z0-9_\-]{2,32})/?$"),
    "soundcloud.com": re.compile(r"^/([A-Za-z0-9_\-]{3,30})/?$"),
    "linktr.ee": re.compile(r"^/([A-Za-z0-9_.]{2,40})/?$"),
    "threads.com": re.compile(r"^/@([A-Za-z0-9_.]{1,30})/?$"),
    "threads.net": re.compile(r"^/@([A-Za-z0-9_.]{1,30})/?$"),
    "bsky.app": re.compile(r"^/profile/([A-Za-z0-9_.\-]{3,60})/?$"),
    "kick.com": re.compile(r"^/([A-Za-z0-9_]{3,25})/?$"),
    "snapchat.com": re.compile(r"^/(?:add/|@)([A-Za-z0-9_.\-]{3,15})/?$"),
}
RESERVED_PATHS = {"login", "signup", "about", "home", "explore", "search", "settings", "help",
                  "share", "intent", "i", "hashtag", "watch", "p", "sharer", "dialog", "privacy",
                  "terms", "pages", "groups", "events", "orgs", "features", "pricing"}


def social_handle(url: str) -> str | None:
    """Return the username if `url` is a profile link on a known social platform."""
    try:
        parsed = urlparse(url if "://" in url else f"https://{url}")
    except ValueError:
        return None
    host = (parsed.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    pattern = SOCIAL_PROFILE_PATTERNS.get(host)
    if not pattern:
        return None
    m = pattern.match(parsed.path or "/")
    if m and m.group(1).lower() not in RESERVED_PATHS:
        return m.group(1)
    return None


def wallet_chain(v: str) -> str | None:
    """Which blockchain an address belongs to, by its format (the letter mix keeps long plain words out)."""
    for chain, rx in CRYPTO:
        if rx.match(v) and (chain in ("Bitcoin", "Ethereum") or v.startswith("ltc1") or (
                re.search(r"\d", v) and re.search(r"[a-z]", v) and re.search(r"[A-Z]", v))):
            return chain
    return None


def valid_vin(v: str) -> bool:
    """A vehicle identification number whose check digit works out - so no 17-character username is taken for one."""
    v = v.upper()
    if not VIN_RE.match(v) or not re.search(r"\d", v) or not re.search(r"[A-Z]", v):
        return False
    total = sum(VIN_VALUES[c] * w for c, w in zip(v, VIN_WEIGHTS)) % 11
    return v[8] == ("X" if total == 10 else str(total))


def is_street_address(value: str) -> bool:
    """'Laugavegur 40', 'Bogstadveien 40, 0366 Oslo', '12 Main St, Springfield, IL 62701'. 'Anna 25, Oslo' isn't one: it needs
    a word that means street, or a postcode with a town."""
    v = value.strip()
    if not re.search(r"\d", v) or not 6 <= len(v) <= 120 or v.count(",") > 4:
        return False
    from panoptes.identity import fold, split_building
    from panoptes.knowledge import country_of
    from panoptes.sources.directories import street_of
    if not street_of(v):
        return False
    first, _, rest = v.partition(",")
    if split_building(fold(first))[0] and len(first.split()) <= 6:
        return True
    return bool(re.match(r"\s*(\d{3} ?\d{2}|\d{3,5}) +[^\W\d_]{2,}|.*\b[A-Z]{2} \d{5}\b", rest)) and country_of(rest) is not None


def detect_kind(value: str) -> str:
    v = value.strip().strip('"')
    if plain := said_plainly(v):
        return plain.kind
    if said := SAID.match(v):
        return SAID_KIND.get(said[1].lower(), "plate")
    if is_street_address(v):
        return "location"
    if TRACKER_RE.match(v):
        return "tracker"
    if number_kind(v):
        return number_kind(v)
    from panoptes.morsel import is_morsel
    if is_morsel(v) and not os.path.isfile(v):
        return "clues"
    if os.path.isfile(v) and ("/" in v or "\\" in v or v.lower().endswith(FILE_EXTS)):
        return "file"
    if ONION_RE.match(v):
        return "onion"
    if MAC_RE.match(v):
        return "bssid"
    m = COORD_RE.match(v)
    if m and abs(float(m.group(1))) <= 90 and abs(float(m.group(2))) <= 180 and "." in v:
        return "location"
    if EMAIL_RE.match(v):
        return "email"
    if CVE_RE.match(v):
        return "cve"
    if ASN_RE.match(v):
        return "asn"
    if HASH_RE.match(v):
        return "hash"
    if wallet_chain(v) or re.fullmatch(r"[a-z0-9\-]{3,}(\.[a-z0-9\-]+)*\.eth", v, re.I):
        return "crypto"
    if valid_vin(v):
        return "vin"
    if vehicle_kind(v):
        return vehicle_kind(v)
    try:
        ipaddress.ip_address(v)
        return "ip"
    except ValueError:
        pass
    if PHONE_RE.match(v) and sum(c.isdigit() for c in v) >= 7:
        return "phone"
    if v.lower().startswith(("http://", "https://")):
        if urlparse(v).path.lower().endswith(FILE_EXTS):
            return "file"
        return "url"
    if URL_PATH_RE.match(v) and not v.lower().endswith(FILE_EXTS):
        return "url"
    if DOMAIN_RE.match(v):
        return "domain"
    from panoptes import scripts
    if not v.isascii() and scripts.COMPANY.search(v):
        return "company"
    if " " in v:
        return "company" if COMPANY_RE.search(v) else "name"
    if not v.isascii() and scripts.east_asian_name(v):
        return "name"                                         # '山田太郎', '김민수': written without a space
    return "username"


def number_kind(v: str) -> str | None:
    """A bank account number or a national ID number, when its check digits say so."""
    from panoptes.sources.idnumbers import readings, valid_iban
    if valid_iban(v):
        return "iban"
    # only with its dash: without one it could as well be a phone number
    if len(v) > 24 or sum(c.isdigit() for c in v) < 5:
        return None
    if re.fullmatch(r"\d{6,8}[-+A-FU-Y]\w{4,5}", v) and any(x["checked"] and "plain" not in x for x in readings(v)):
        return "id-number"
    from panoptes.idworld import world_readings
    if any(x["plain"] for x in world_readings(v)):              # the rest of the world: written the way that country writes it
        return "id-number"
    return None


class InputError(ValueError):
    """Input that can't be what it looks like (a broken email). `suggestions` are what was probably meant."""

    def __init__(self, message: str, suggestions: list[str] | None = None):
        super().__init__(message)
        self.suggestions = suggestions or []


def clean_input(value: str) -> str:
    """Undo the wrappers copying adds: 'mailto:', <angle brackets>, quotes, 'name [at] site [dot] com',
    spaces around the @."""
    v = value.strip().strip('"\'').strip()
    v = re.sub(r"^mailto:", "", v, flags=re.I)
    if v.startswith("<") and v.endswith(">"):
        v = v[1:-1].strip()
    v = re.sub(r"\s*[\[(]\s*at\s*[\])]\s*", "@", v, flags=re.I)
    v = re.sub(r"\s*[\[(]\s*dot\s*[\])]\s*", ".", v, flags=re.I)
    if re.fullmatch(r"[^\s@]+\s*@\s*[^\s@]+\.[^\s@]+", v):
        v = re.sub(r"\s*@\s*", "@", v)
    return v.rstrip(".,;:")


def _broken_email(v: str) -> InputError | None:
    """An address that can't be one - searched as a username it would only find unrelated accounts."""
    if v.startswith("@") or " " in v.strip():
        return None                          # @handle, or a name
    parts = v.split("@")
    if len(parts) > 2 and all(parts):
        first, last = parts[0], parts[-1]
        ideas = [f"{first}@{last}"]
        for middle in parts[1:-1]:
            if "." in middle:
                ideas.append(f"{first}@{middle}")
            else:
                ideas.append(f"{first}@{middle}.{last.split('.', 1)[-1]}" if "." in last else f"{first}@{middle}.com")
        return InputError(f"'{v}' has {len(parts) - 1} @ signs, so it isn't an email address.", list(dict.fromkeys(ideas)))
    if len(parts) == 2 and all(parts) and "." not in parts[1] and re.fullmatch(r"[\w.+\-]+", parts[0]) \
            and re.fullmatch(r"[\w\-]+", parts[1]):
        return InputError(f"'{v}' is missing the end of the address (.com, .is, ...).",
                          [f"{v}.com", f"{parts[0]}@gmail.com"])
    return None


def clean_flight(v: str) -> str:
    return " ".join(v.split()) if re.search(r"\bflight\b", v, re.I) else re.sub(r"[\s\-]", "", v.upper())


# 'plate: AB 12 345' says outright what it is
SAID = re.compile(r"^\s*(plate|car|licen[cs]e plate|number plate|vin|aircraft|plane|tail|flight|ship|boat|yacht|vessel|"
                  r"address|location|place|company|parcel|landnr|licen[cs]e|link|url|tracker|tracking id|iban|"
                  r"kennitala|kt|id number|id-number|personnummer|cpr|ssn|cpf|cnpj|curp|rut|cuit|cuil|dni|nie|codice fiscale|nric|mykad|nik|ktp|"
                  r"cnic|aadhaar|pan|egn|cnp|jmbg|pesel|tckn|national id)\s*:\s*(\S.*)$", re.I)
SAID_KIND = {"vin": "vin", "aircraft": "aircraft", "plane": "aircraft", "tail": "aircraft", "flight": "flight",
             "address": "location", "location": "location", "place": "location", "company": "company",
             "link": "link", "url": "link", "tracker": "tracker", "tracking id": "tracker", "iban": "iban",
             **dict.fromkeys(("kennitala", "kt", "id number", "id-number", "personnummer", "cpr", "ssn", "cpf", "cnpj", "curp", "rut", "cuit", "cuil",
                              "dni", "nie", "codice fiscale", "nric", "mykad", "nik", "ktp", "cnic", "aadhaar", "pan", "egn", "cnp", "jmbg", "pesel", "tckn",
                              "national id"), "id-number"),
             "parcel": "parcel", "landnr": "parcel", "licence": "licence", "license": "licence",
             **dict.fromkeys(("ship", "boat", "yacht", "vessel"), "ship")}

# 'name: Jane Doe'. Only for one short answer: 'name: Anna, town: Bergen' is a description
SAID_PLAIN = re.compile(r"^\s*(name|full name|person|username|user|handle|e-?mail|phone|tel|mobile|domain|website)\s*:\s*(https?://\S+|[^,;:\n]+?)\s*$",
                        re.I)
PLAIN_KIND = {"name": "name", "full name": "name", "person": "name", "username": "username", "user": "username", "handle": "username",
              "email": "email", "e-mail": "email", "phone": "phone", "tel": "phone", "mobile": "phone", "domain": "domain",
              "website": "domain"}


def said_plainly(value: str) -> Entity | None:
    m = SAID_PLAIN.match(value)
    return parse_target(m[2], PLAIN_KIND[m[1].lower()]) if m else None


CLEAN = {"iban": lambda v: re.sub(r"[\s\-]", "", v).upper(),
         "plate": clean_plate, "aircraft": lambda v: v.upper().replace(" ", ""), "flight": clean_flight, "cve": str.upper, "vin": str.upper, "hash": str.lower,
         "asn": lambda v: "AS" + re.sub(r"\D", "", v)}


def parse_target(value: str, kind: str | None = None) -> Entity:
    """Turn raw user input into an Entity, auto-detecting the kind if not given. A name in quotation marks means that name
    and no other."""
    from panoptes.names import quoted
    inner = quoted(value)
    if inner and kind in (None, "auto", "name"):
        e = parse_target(inner, kind)
        return Entity("name", e.value, exact=True) if e.kind == "name" else e
    from panoptes.morsel import is_morsel
    said = SAID.match(value) if kind in (None, "auto") else None
    if kind in (None, "auto") and (plain := said_plainly(value)):
        return plain
    if said:
        return parse_target(said.group(2), SAID_KIND.get(said.group(1).lower(), "plate"))
    if kind in (None, "auto") and is_street_address(value):
        return Entity("location", " ".join(value.split()))
    if kind in (None, "auto") and (number := number_kind(value.strip())):
        return Entity(number, CLEAN.get(number, str)(value.strip()))
    if kind == "clues" or (kind in (None, "auto") and is_morsel(value)):
        return Entity("clues", " ".join(value.split()))       # a description: read as clues, not cleaned as an ID
    v = clean_input(value)
    if not kind or kind == "auto" or kind == "email":
        broken = _broken_email(v)
        if broken:
            raise broken
    if kind and kind != "auto":
        if kind not in KINDS:
            raise ValueError(f"Unknown target type '{kind}'. Choose from: {', '.join(KINDS)}")
        if kind == "domain":
            v = normalize_domain(v)
        elif kind in CLEAN:
            v = CLEAN[kind](v)
        return Entity(kind, v.lstrip("@") if kind == "username" else v)
    detected = detect_kind(v)
    if detected == "onion":
        return Entity("onion", ONION_RE.match(v).group(1).lower() + ".onion")
    if detected == "bssid":
        return Entity("bssid", v.replace("-", ":").upper())
    if detected in CLEAN:
        return Entity(detected, CLEAN[detected](v))
    if detected == "url":
        handle = social_handle(v)
        if handle:
            return Entity("username", handle)
        v = v if "://" in v else "https://" + v
        if urlparse(v).path.strip("/") or urlparse(v).query:
            return Entity("link", v)                          # a post or a page, not the whole site
        return Entity("domain", normalize_domain(v))
    if detected == "domain":
        return Entity("domain", normalize_domain(v))
    if detected == "username":
        return Entity("username", v.lstrip("@"))
    return Entity(detected, v)


def normalize_domain(value: str) -> str:
    v = value.strip().lower()
    if "://" in v:
        v = urlparse(v).hostname or v
    v = v.split("/")[0].split(":")[0].rstrip(".")
    return v.removeprefix("www.")


def parse_all(value: str) -> list[Entity]:
    """Target type 'all': every plausible reading of the input (a handle, a person's name, the detected type…)."""
    from panoptes.names import quoted
    if (inner := quoted(value)) and detect_kind(inner) == "name":
        return [parse_target(value)]                          # in quotation marks: a name, and no guess around it
    from panoptes.morsel import expand, is_morsel
    if SAID.match(value) or said_plainly(value) or is_street_address(value) or number_kind(value.strip()):
        return [parse_target(value)]
    if is_morsel(value):
        return expand([Entity("clues", " ".join(value.split()))])
    v = clean_input(value)
    broken = _broken_email(v)
    if broken:
        raise broken
    out: list[Entity] = []
    try:
        out.append(parse_target(v))
    except ValueError:
        pass
    kind = detect_kind(v)
    if " " in v:
        out.append(Entity("name", " ".join(w if w[:1].isupper() else w.capitalize() for w in v.split())))
        handle = re.sub(r"[^A-Za-z0-9_.]", "", v)
        if 3 <= len(handle) <= 30:
            out.append(Entity("username", handle))
        out.append(Entity("company", v))
    elif kind == "email":
        from panoptes.sources.email import FREE_PROVIDERS, GENERIC_LOCALPARTS, _owner_label
        local, domain = v.split("@")[0], v.split("@")[1].lower()
        owner = _owner_label(local, domain)
        if owner:
            out.append(Entity("username", owner))      # jane@janedoe.com: the handle is janedoe, not 'jane'
        elif local.lower() not in GENERIC_LOCALPARTS:
            out.append(Entity("username", local))
        if domain not in FREE_PROVIDERS:
            out.append(Entity("domain", domain))
    elif kind in ("plate", "flight", "aircraft") and " flight " not in v.lower():
        if FLIGHT.match(v.upper()):
            out.append(Entity("flight", clean_flight(v)))
        if plate_countries(squeeze(v)):
            out.append(Entity("plate", clean_plate(v)))
        if re.fullmatch(r"[A-Za-z0-9_.\-]{2,40}", v):
            out.append(Entity("username", v))
    elif kind == "username" and re.fullmatch(r"[A-Za-z0-9_.\-]{2,40}", v):
        out.append(Entity("username", v.lstrip("@")))
    seen, res = set(), []
    for e in out:
        if e.key() not in seen:
            seen.add(e.key())
            res.append(e)
    return res
