"""Directories that print whole records: Sweden (Merinfo, Eniro), Norway (1881), Denmark (Krak), Finland (Fonecta) and
Switzerland (search.ch).

Every reader answers three questions with the same `Listing`: who is called this, who has this number, who is listed at this
address. Merinfo also says when somebody was born, whom they live with and which vehicles they own - Sweden's registers are
public. `whitepages.py` and `at_address.py` decide what a listing means."""
from __future__ import annotations

import html
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from urllib.parse import quote

from panoptes.names import other_middle, plain
from panoptes.sources.base import API_HEADERS, Context, patient_get

PAGE_JS = "document.documentElement.outerHTML"
LD_JS = "[...document.querySelectorAll('script[type=\"application/ld+json\"]')].map(x => x.textContent)"


@dataclass
class Listing:
    name: str
    address: str = ""
    phones: list[str] = field(default_factory=list)
    born: str = ""
    title: str = ""
    url: str = ""
    called: str = ""                       # the given name they go by, where the register marks it
    note: str = ""

    def line(self) -> str:
        return " · ".join(x for x in (self.name, self.title, self.address, *self.phones,
                                      f"born {self.born}" if self.born else "") if x)


def text_lines(page: str) -> list[str]:
    page = re.sub(r"<script.*?</script>|<style.*?</style>|<svg.*?</svg>|<!--.*?-->", "", page, flags=re.S)
    return [x for line in html.unescape(re.sub(r"<[^>]+>", "\n", page)).splitlines() if (x := " ".join(line.split()))]


def _clean(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


# ---- what is the same street, and whose name fits

HOUSE = re.compile(r"^(.*?[^\W\d_].*?)[ ,]+(\d{1,5})\s?([a-zA-Z]?)\b(.*)$")


def street_of(address: str) -> tuple[str, str] | None:
    """(street, house number) of an address in either order: 'Karlavägen 68 lgh 1201, 114 59 Stockholm' ->
    ('karlavagen', '68'), '12 Main St, Springfield' -> ('main st', '12')."""
    first = address.split(",")[0].strip()
    if m := re.match(r"^(\d{1,6}[a-zA-Z]?)\s+((?:\d+(?:st|nd|rd|th)?\s+)?[^\W\d_].*)$", first, re.I):
        return " ".join(re.findall(r"\w+", plain(m[2]))), m[1].lower()
    if m := HOUSE.match(first):
        return " ".join(re.findall(r"\w+", plain(m[1]))), (m[2] + m[3]).lower()
    return None


def same_address(a: str, b: str) -> bool:
    """The same street and number. Icelandic bends the street ('Laugavegur 40' is 'Laugavegi 40' in a directory), and a
    letter missing on one side ('40' and '40a') is the same house."""
    x, y = street_of(a), street_of(b)
    if not x or not y:
        return False
    number = lambda n: (re.match(r"\d+", n)[0], n.lstrip("0123456789"))
    (nx, lx), (ny, ly) = number(x[1]), number(y[1])
    if nx != ny or lx and ly and lx != ly:
        return False
    s, t = x[0], y[0]
    if s != t and not (len(s) > 5 and s[:-3] == t[:len(s) - 3] and abs(len(s) - len(t)) <= 2):
        return False
    post = [m[0].replace(" ", "") for v in (a, b) if (m := re.search(r"\b\d{3} ?\d{0,2}\b(?= [^\W\d_])", v.partition(",")[2]))]
    return len(post) < 2 or post[0] == post[1]


def fits(searched: str, listed: str) -> bool:
    """Is 'Nils Daniel Carl Bildt' an answer to 'Carl Bildt'? The family name and the first name have to be there, and a
    middle name that was given must not be another one."""
    s, o = plain(searched).replace("-", " ").split(), plain(listed).replace("-", " ").split()
    if len(s) < 2 or len(o) < 2 or s[-1] != o[-1] or s[0] not in o[:-1]:
        return False
    middle, theirs = s[1:-1], [w for w in o[:-1] if w != s[0]]
    if middle and theirs and not all(m in theirs or any(len(min(m, w, key=len).rstrip(".")) == 1 and m[0] == w[0] for w in theirs)
                                     for m in middle):
        return False
    return not (s[0] == o[0] and other_middle(searched, listed))


# ---- Sweden

MERINFO = "https://www.merinfo.se"


def merinfo_people(page: str) -> list[Listing]:
    out = []
    for card in page.split('search-result-card-person')[1:]:
        head = re.search(r'<a href="(https://www\.merinfo\.se/person/[^"#]+)"[^>]*>(.*?)</a>', card, re.S)
        if not head:
            continue
        born = re.search(r"\b((?:18|19|20)\d\d)(\d\d)(\d\d)-", card)
        where = re.search(r"<address[^>]*>(.*?)</address>", card, re.S)
        called = re.search(r"<i>(.*?)</i>", head[2], re.S)
        marks = [label for key, label in (("Är kändis", "marked as a public figure"),
                                          ("Innehar bolagsengagemang", "holds company roles")) if key in html.unescape(card)]
        out.append(Listing(_clean(head[2]), _clean(where[1]) if where else "",
                           list(dict.fromkeys(re.findall(r">\s*(0\d{1,3}-[\d ]{5,11}\d)\s*<", card))),
                           "-".join(born.groups()) if born else "", url=head[1],
                           called=_clean(called[1]) if called else "", note=", ".join(marks)))
    return out


def merinfo_home(page: str, name: str) -> tuple[list[tuple[str, str]], str]:
    """([(name, age) of those they live with], marital status) from a person's page."""
    lines = text_lines(page)
    told = " ".join(lines)
    housemates = []
    if m := re.search(r"bor tillsammans med (.{3,400}?) år ?\.", told):
        for part in re.split(r" år ?,| år och | och (?=[A-ZÅÄÖ])|, (?=[A-ZÅÄÖ])", m[1]):
            if p := re.match(r"\s*(.+?) (\d{1,3})(?: år)?\s*$", part):
                housemates.append((p[1].strip(), p[2]))
    status = next((lines[i + 1] for i, x in enumerate(lines[:-1]) if x == "Civilstatus:"), "")
    english = {"Gift": "married", "Ogift": "not married", "Skild": "divorced", "Änka": "widowed", "Änkling": "widowed",
               "Registrerad partner": "registered partner"}
    return [h for h in housemates if plain(h[0]) != plain(name)], english.get(status, "")


VEHICLE_WORDS = {"herrgårdsvagn": "estate car", "halvkombi": "hatchback", "sedan": "saloon", "stationsvagn": "estate car",
                 "motorcykel": "motorcycle", "släpvagn": "trailer", "släp": "trailer", "bil": "car", "husvagn": "caravan", "lastbil": "lorry", "suv": "SUV",
                 "traktor": "tractor", "terrängskoter": "snowmobile", "skåpbil": "van", "cabriolet": "convertible",
                 "coupé": "coupé", "moped": "moped", "husbil": "motorhome"}
COLOUR_WORDS = {"svart": "black", "vit": "white", "blå": "blue", "röd": "red", "grå": "grey", "grön": "green", "gul": "yellow",
                "brun": "brown", "silver": "silver", "beige": "beige", "orange": "orange", "lila": "purple"}


def _colour(word: str) -> str:
    w = word.lower()
    for prefix, english in (("mörk", "dark "), ("ljus", "light "), ("", "")):
        if w.startswith(prefix) and w[len(prefix):] in COLOUR_WORDS:
            return english + COLOUR_WORDS[w[len(prefix):]]
    return w


def merinfo_vehicles(page: str) -> list[dict]:
    """Every vehicle on a person's page: model, year, plate, colour, type, link. The newest one's purchase date too."""
    out: dict[str, dict] = {}
    for m in re.finditer(r'<div class="font-semibold[^"]*">([^<]+)</div>\s*<div class="[^"]*">\s*([A-Z]{3}\s?\d{2}[A-Z\d])\s*·\s*([^·<]*)·\s*'
                         r'<span[^>]*>([^<]*)</span>\s*·?\s*(\d{4})?.*?(?:href="(https://www\.merinfo\.se/fordon/[^"]+)")', page, re.S):
        model, plate, colour, kind, year, url = (html.unescape(x or "").strip() for x in m.groups())
        out.setdefault(plate, {"model": model, "plate": plate.replace(" ", ""), "colour": _colour(colour), "year": year,
                               "type": VEHICLE_WORDS.get(kind.lower(), kind.lower()), "url": url})
    bought = re.search(r"Senaste införskaffat:.*?<strong[^>]*>([^<]+)</strong>.*?<strong[^>]*>(\d{4}-\d\d-\d\d)</strong>", page, re.S)
    if bought:
        newest = next((v for v in out.values() if v["model"] == html.unescape(bought[1]).strip()), None)
        if newest:
            newest["bought"] = bought[2]
    return list(out.values())


async def _open(b, url: str, script: str = PAGE_JS, settle: float = 2.5):
    got = await b.run(url, script, settle=settle, timeout=30)
    return got[1] if got else None


async def merinfo(ctx: Context, b, query: str) -> list[Listing]:
    out: list[Listing] = []
    for n in range(1, 6 if street_of(query) else 2):             # a house is read to the last door, a name one page deep
        page = await _open(b, f"{MERINFO}/search?d=p&q={quote(query)}" + (f"&page={n}" if n > 1 else ""), settle=3.0)
        found = merinfo_people(page) if isinstance(page, str) else []
        new = [x for x in found if x.url not in {y.url for y in out}]
        out += new
        if len(new) < 20:
            break
    return out


# ---- the Eniro group: Krak (Denmark) and Eniro (Sweden)

def schema_people(blocks: list[str]) -> list[Listing]:
    """The people a results page lists in its schema.org block."""
    out = []
    for block in blocks or []:
        try:
            data = json.loads(block)
        except (TypeError, ValueError):
            continue
        rows = ((data.get("mainEntity") or {}).get("itemListElement") if isinstance(data, dict) else None) or []
        for row in rows:
            p = row.get("item") if isinstance(row, dict) else None
            if not isinstance(p, dict) or p.get("@type") != "Person" or not p.get("name"):
                continue
            a = p.get("address") or {}
            town = " ".join(x for x in (a.get("postalCode"), str(a.get("addressLocality") or "").title()) if x)
            phone = p.get("telephone") or []
            out.append(Listing(p["name"], ", ".join(x for x in (a.get("streetAddress"), town) if x),
                               [phone] if isinstance(phone, str) else list(phone), url=p.get("url") or ""))
    return out


def _eniro(host: str):
    async def read(ctx: Context, b, query: str) -> list[Listing]:
        blocks = await _open(b, f"https://{host}/{quote(query)}/personer", LD_JS)
        return schema_people(blocks if isinstance(blocks, list) else [])
    return read


# ---- Norway

def norwegian_people(page: str) -> list[Listing]:
    out = []
    for card in re.split(r'<div class="box listing listing--person', page)[1:]:
        head = re.search(r'<h2 class="listing-name">\s*<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', card, re.S)
        if not head:
            continue
        where = re.search(r'<p class="listing-address">(.*?)</p>', card, re.S)
        phones = [f"+{n}" for n in dict.fromkeys(re.findall(r'href="tel:00(47\d{8})"', card))]
        out.append(Listing(_clean(head[2]), _clean(where[1]) if where else "", phones,
                           url="https://www.1881.no" + html.unescape(head[1]).split("?")[0]))
    return out


async def norway(ctx: Context, b, query: str) -> list[Listing]:
    r = await patient_get(ctx, "https://www.1881.no/", params={"query": query, "type": "person"}, timeout=25)
    r.raise_for_status()
    return norwegian_people(r.text)


# ---- Finland: contact people of companies, with their direct number

def finnish_people(page: str) -> list[Listing]:
    m = re.search(r'__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    out = []
    for q in (json.loads(m[1])["props"]["pageProps"].get("dehydratedState") or {}).get("queries", []) if m else []:
        data = (q.get("state") or {}).get("data")
        for row in data.get("results") or [] if isinstance(data, dict) else []:
            if row.get("contactType") != "PERSON" or not row.get("name"):
                continue
            a = row.get("address") or {}
            town = " ".join(x for x in (a.get("postalCode"), str(a.get("postOffice") or "").title()) if x)
            out.append(Listing(row["name"], ", ".join(x for x in (a.get("streetAddress"), town) if x),
                               [p for p in (row.get("mobile"), row.get("phone")) if p],
                               title=" at ".join(x for x in (row.get("title"), row.get("companyOfficialName")) if x),
                               url=f"https://www.fonecta.fi/haku/{quote(row['name'])}", note="work address and number"))
    return out


async def finland(ctx: Context, b, query: str) -> list[Listing]:
    r = await patient_get(ctx, f"https://www.fonecta.fi/haku/{quote(query)}", timeout=25)
    r.raise_for_status()
    return finnish_people(r.text)


# ---- Switzerland (the directory's own open API)

ATOM = "{http://www.w3.org/2005/Atom}"


def swiss_people(feed: str) -> list[Listing]:
    out = []
    for e in ET.fromstring(feed).iter(ATOM + "entry"):
        title = (e.findtext(ATOM + "title") or "").strip()
        lines = [x.strip() for x in (e.findtext(ATOM + "content") or "").splitlines() if x.strip()][1:]
        last, comma, first = title.partition(",")
        if not comma:
            continue                                     # people are written 'Müller, Peter', companies as they are
        first = re.sub(r"\(.*?\)", " ", first)
        name = " ".join(f"{first} {re.sub(r'[(].*?[)]', ' ', last)}".split())
        phones = [x.lstrip("*").strip() for x in lines if re.fullmatch(r"\*?[+\d][\d ]{7,}", x)]
        town = next((i for i, x in enumerate(lines) if re.match(r"\d{4} \D", x)), None)
        address, work = "", ""
        if town is not None:
            street = lines[town - 1] if town and re.search(r"\d", lines[town - 1]) else ""
            address = ", ".join(x for x in (street, lines[town]) if x)
            work = " · ".join(lines[:town - bool(street)])
        url = next((x.get("href") for x in e.iter(ATOM + "link") if x.get("type") == "text/html" and x.get("rel") == "alternate"), "")
        out.append(Listing(name, address, phones, title=work, url=url or ""))
    return out


async def switzerland(ctx: Context, b, query: str) -> list[Listing]:
    field_ = "wo" if street_of(query) and not re.fullmatch(r"[+\d ]+", query) else "was"
    r = await patient_get(ctx, "https://tel.search.ch/api/", params={field_: query, "privat": 1, "firma": 0, "maxnum": 50},
                          headers=API_HEADERS, timeout=25)
    r.raise_for_status()
    return swiss_people(r.text)


# country -> (site, reader, needs the browser, answers: n = names, p = phone numbers, a = addresses)
READERS = {
    "SE": [("merinfo.se", merinfo, True, "na"), ("eniro.se", _eniro("www.eniro.se"), True, "npa")],
    "NO": [("1881.no", norway, False, "npa")],
    "DK": [("krak.dk", _eniro("www.krak.dk"), True, "np")],
    "FI": [("fonecta.fi", finland, False, "np")],
    "CH": [("search.ch", switzerland, False, "npa")],
}
COUNTRY_NAMES = {"SE": "Sweden", "NO": "Norway", "DK": "Denmark", "FI": "Finland", "CH": "Switzerland", "IS": "Iceland"}


async def look_up(ctx: Context, b, cc: str, query: str, what: str):
    """(site, listings) from each of a country's directories. One that fails is named in the log and skipped."""
    for site, reader, needs, answers in READERS.get(cc, ()):
        if what not in answers or needs and b is None:
            continue

        async def ask(reader=reader):
            return await reader(ctx, b, query)
        try:
            found = await ctx.once(f"directory:{site}:{plain(query)}", ask)
        except Exception as exc:
            ctx.log(f"{site}: no answer ({type(exc).__name__})", "warning")
            continue
        yield site, found
