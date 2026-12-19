"""Number plates, aircraft registrations and flight numbers: which country's shape a plate has, and how to write it."""
from __future__ import annotations

import re

COUNTRIES = {"IS": "Iceland", "DK": "Denmark", "NL": "Netherlands", "IL": "Israel", "NO": "Norway", "GB": "Great Britain",
             "US": "United States"}
SHAPES = {
    "IS": re.compile(r"[A-Z]{2}[A-Z0-9]\d{2}"),
    "DK": re.compile(r"[A-Z]{2}\d{4,5}"),
    "NL": re.compile(r"(?=.*[A-Z])(?=.*\d)(?:[A-Z]{1,3}|\d{1,3}){3}"),
    "IL": re.compile(r"\d{7,8}"),
    "NO": re.compile(r"[A-Z]{2}\d{4,5}"),
    "GB": re.compile(r"[A-Z]{2}\d{2}[A-Z]{3}|[A-Z]\d{1,3}[A-Z]{3}|[A-Z]{3}\d{1,3}[A-Z]"),
    "US": re.compile(r"(?=.*\d)[A-Z0-9]{5,8}"),
}
PREFIX = re.compile(r"^(US-[A-Z]{2}|IS|DK|NL|IL|NO|GB|UK|US)\s*[: ]\s*(?=[A-Z0-9][A-Z0-9 \-]{1,9}$)")
# a nationality mark followed by a hyphen, the American N-numbers, and the Japanese and Korean ones
REGISTRATION = re.compile(r"^(?:(?:[A-Z]{1,2}|[A-Z]\d|\d[A-Z])-[A-Z0-9]{3,5}|"
                          r"N[1-9](?:\d{0,4}|\d{0,3}[A-HJ-NP-Z]|\d{0,2}[A-HJ-NP-Z]{2})|JA\d{3}[A-Z0-9]|HL\d{4})$")
FLIGHT = re.compile(r"^([A-Z]{3}|[A-Z]\d|\d[A-Z]|[A-Z]{2}) ?0*([1-9]\d{0,3})([A-Z]{0,2})$")
NAMED_FLIGHT = re.compile(r"^([A-Za-zÀ-ž][\w .&'’\-]{2,40}?) flight (?:no\.? ?)?0*(\d{1,4})$", re.I)
# airlines whose two letters make 'FI615' a flight rather than a number plate of the same shape
AIRLINES = set("FI OG AA AC AF AI AM AS AT AV AY AZ BA BG BR BT CA CI CM CX CZ DL DY EI EK ET EY FR FZ GA GF HA HU IB JL JU "
               "KE KL KM KQ LA LG LH LO LS LX LY MH MS MU NH NK NZ OK OS OU OZ PC PK PR QF QR RC RJ RO SA SK SN SQ SU SV TG "
               "TK TO TP UA UX VN VS VY WF WN WS WY B6 F9 G3 G4 U2 W6 WK XY 5J 6E 9W D8".split())


def squeeze(v: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", v.upper())


def clean_plate(v: str) -> str:
    """'dk ab 12 345' -> 'DK:AB12345', 'ab-12-345' -> 'AB12345'."""
    v = " ".join(v.upper().split())
    m = PREFIX.match(v)
    if m and len(squeeze(v[m.end():])) >= (2 if ":" in v else 4):
        return f"{m.group(1).replace('UK', 'GB')}:{squeeze(v[m.end():])}"
    return squeeze(v)


def split_plate(v: str) -> tuple[str | None, str | None, str]:
    """(country, US state, plate); the first two only when they were given."""
    head, _, plate = clean_plate(v).rpartition(":")
    cc, _, state = head.partition("-")
    return cc or None, state or None, plate


def plate_countries(plate: str) -> list[str]:
    """Countries with a register Panoptes can read, whose plates have this shape."""
    return [cc for cc, rx in SHAPES.items() if rx.fullmatch(plate) and (cc != "NL" or len(plate) == 6)]


def spellings(v: str) -> list[str]:
    """The ways a plate is written: as one word, and in its usual groups."""
    _, _, p = split_plate(v)
    out = [p]
    groups = re.findall(r"[A-Z]+|\d+", p)
    if len(groups) > 1:
        out += [" ".join(groups), "-".join(groups)]
    if re.fullmatch(r"[A-Z]{2}\d{5}", p):
        out.append(f"{p[:2]} {p[2:4]} {p[4:]}")
    if re.fullmatch(r"[A-Z]{2}\d{2}[A-Z]{3}", p):
        out.append(f"{p[:4]} {p[4:]}")
    if re.fullmatch(r"[A-Z]{2}[A-Z0-9]\d{2}", p):
        out.append(f"{p[:2]} {p[2:]}")
    return list(dict.fromkeys(out))


def vehicle_kind(v: str) -> str | None:
    """plate / aircraft / flight when the text has that shape. Only capitals count: in small letters it is a username."""
    v = v.strip()
    if NAMED_FLIGHT.match(v):
        return "flight"
    if v != v.upper() or not re.search(r"[\d-]", v):
        return None
    if re.fullmatch(r"(?:[A-Z]{1,2}|\d[A-Z]|[A-Z]\d)-[A-Z0-9]{3,5}|N[1-9]\d{1,3}[A-Z]{1,2}", v) and REGISTRATION.match(v):
        return "aircraft"
    m = FLIGHT.match(v)
    if m and m.group(1) in AIRLINES and len(m.group(2)) >= 2 and not m.group(3):
        return "flight"
    if PREFIX.match(v) and ":" in v:
        return "plate"
    if re.fullmatch(r"[A-Z]{2} ?[A-Z0-9]\d{2}|[A-Z]{2} ?\d{2} ?\d{3}|[A-Z]{2}\d{2} ?[A-Z]{3}", v):
        return "plate"
    if re.fullmatch(r"(?:[A-Z]{1,3}|\d{1,3})(?:-(?:[A-Z]{1,3}|\d{1,3})){2}", v) and "NL" in plate_countries(squeeze(v)):
        return "plate"                       # 16-RSL-9
    return None
