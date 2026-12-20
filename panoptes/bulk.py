"""Public registers that can only be had whole, kept on this computer so they can be searched by owner.

Two kinds: a file an authority publishes (Canada's, Australia's and Sweden's aircraft registers), fetched at most once a
month, and Iceland's ship register, which answers for one ship at a time and is read ship by ship, gently, into an index
that any later search finishes or refreshes."""
from __future__ import annotations

import asyncio
import csv
import gzip
import html
import io
import json
import re
import sqlite3
import time
import zipfile
from urllib.parse import urljoin

import httpx

from panoptes.config import CACHE_DIR, DATA_DIR
from panoptes.names import plain

KEEP = 30 * 24 * 3600
SHIPS = DATA_DIR / "ships.db"
SHIP_NUMBERS = (*range(1, 3301), *range(5000, 8001), *range(9000, 9101))     # the numbers the register has given out
SHIP_KEEP = 60 * 24 * 3600
BATCH = 10
SHIP_FIELDS = ("shipName shipType regno region regStatus grossTonnage length manufacturer manufactionYear "
               "owners { name sharePercentage }")


# ------------------------------------------------------------------------------------------- registers published as files
def _canada(raw: bytes) -> list[dict]:
    z = zipfile.ZipFile(io.BytesIO(raw))

    def rows(name):
        with z.open(next(n for n in z.namelist() if n.lower() == name)) as f:
            yield from csv.reader(io.TextIOWrapper(f, encoding="latin-1", newline=""))
    planes = {r[0].strip(): r for r in rows("carscurr.txt") if len(r) > 31}
    out = []
    for r in rows("carsownr.txt"):
        p = planes.get(r[0].strip()) if len(r) > 11 else None
        if p:
            out.append({"reg": "C-" + r[0].strip(), "owner": r[1].strip(), "trade": r[2].strip(),
                        "address": ", ".join(x.strip() for x in (r[3], r[4], r[5], r[6], r[8], r[10]) if x.strip()),
                        "person": r[11].strip() == "Individual", "type": f"{p[3].strip()} {p[4].strip()}".strip(),
                        "serial": p[5].strip(), "built": p[31][:4], "country": "CA"})
    return out


def _australia(raw: bytes) -> list[dict]:
    out = []
    for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))):
        for role in ("reghold", "regop"):
            name = (r.get(role + "name") or "").strip()
            if name and (role == "reghold" or name != (r.get("regholdname") or "").strip()):
                out.append({"reg": "VH-" + (r.get("Mark") or "").strip(), "owner": name,
                            "role": "registered holder" if role == "reghold" else "operator",
                            "address": ", ".join(x.strip() for k in ("add1", "add2", "Suburb", "State", "Postcode", "Country")
                                                 if (x := r.get(role + k) or "").strip()),
                            "type": f"{(r.get('Manu') or '').title()} {r.get('Model') or r.get('Type') or ''}".strip(),
                            "serial": r.get("Serial"), "built": r.get("Yearmanu"), "country": "AU"})
    return out


def _sweden(raw: bytes) -> list[dict]:
    return [{"reg": r["code"], "owner": r["owner.name"].strip(), "address": r["owner.address"], "since": r["owner.since"],
             "type": r["Luftfartygstyp"], "serial": r["Tillverkningsnummer"], "built": r["Tillverkningsår"],
             "ended": r["Avregistrerad"], "country": "SE"}
            for r in csv.DictReader(io.StringIO(raw.decode("utf-8", "replace"))) if r.get("owner.name")]


FILES = {
    "CA": ("Canada's aircraft register", "https://wwwapps.tc.gc.ca/Saf-Sec-Sur/2/CCARCS-RIACC/download/ccarcsdb.zip", _canada),
    "AU": ("Australia's aircraft register", "https://services.casa.gov.au/CSV/acrftreg.csv", _australia),
    "SE": ("Sweden's aircraft register", "https://raw.githubusercontent.com/civictechsweden/oppna-luftfartygsregistret/"
                                         "master/register.csv", _sweden),
}
_READ: dict[str, list[dict]] = {}


async def register(ctx, country: str) -> list[dict]:
    """The whole register, from this computer when it was fetched in the last month (or can't be fetched now)."""
    if country in _READ:
        return _READ[country]
    _, url, parse = FILES[country]
    path = CACHE_DIR / "registers" / f"aircraft-{country}.json.gz"
    async with ctx.lock("register " + country):
        if country in _READ:
            return _READ[country]
        fresh = path.exists() and time.time() - path.stat().st_mtime < KEEP
        if not fresh:
            try:
                r = await ctx.get(url, headers={"Accept": "*/*"}, timeout=120)
                r.raise_for_status()
                rows = await asyncio.to_thread(parse, r.content)
                if not rows:
                    raise ValueError("no rows")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(gzip.compress(json.dumps(rows, ensure_ascii=False).encode()))
                _READ[country] = rows
                return rows
            except (httpx.HTTPError, ValueError, KeyError, StopIteration, zipfile.BadZipFile):
                if not path.exists():
                    raise
        _READ[country] = json.loads(gzip.decompress(path.read_bytes()))
        return _READ[country]


# ------------------------------------------------------------------------------------------- Iceland's ships by owner
class ShipIndex:
    """Iceland's ship register, ship by ship, with every owner."""

    def __init__(self, path=None):
        path = path or SHIPS
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=20)
        self.db.executescript("PRAGMA journal_mode = WAL; CREATE TABLE IF NOT EXISTS asked (no INTEGER PRIMARY KEY, at REAL); "
                              "CREATE TABLE IF NOT EXISTS ships (no INTEGER PRIMARY KEY, name TEXT, data TEXT); "
                              "CREATE TABLE IF NOT EXISTS owners (no INTEGER, key TEXT, name TEXT, share REAL); "
                              "CREATE INDEX IF NOT EXISTS owners_key ON owners(key); "
                              "CREATE INDEX IF NOT EXISTS owners_no ON owners(no);")

    def close(self):
        self.db.close()

    def coverage(self) -> float:
        return self.db.execute("SELECT COUNT(*) FROM asked").fetchone()[0] / len(SHIP_NUMBERS)

    def due(self) -> list[int]:
        """Ships never asked about first, then those whose answer is old."""
        at = dict(self.db.execute("SELECT no, at FROM asked"))
        old = time.time() - SHIP_KEEP
        return [n for n in SHIP_NUMBERS if n not in at] + sorted((n for n, t in at.items() if t < old), key=at.get)

    def store(self, numbers: list[int], ships: list[dict]) -> None:
        with self.db:
            for n in numbers:
                self.db.execute("DELETE FROM ships WHERE no = ?", (n,))
                self.db.execute("DELETE FROM owners WHERE no = ?", (n,))
            self.db.executemany("INSERT OR REPLACE INTO asked VALUES (?, ?)", ((n, time.time()) for n in numbers))
            for s in ships:
                self.db.execute("INSERT OR REPLACE INTO ships VALUES (?, ?, ?)",
                                (s["regno"], s.get("shipName"), json.dumps(s, ensure_ascii=False)))
                self.db.executemany("INSERT INTO owners VALUES (?, ?, ?, ?)",
                                    ((s["regno"], plain(o["name"]), o["name"], o.get("sharePercentage"))
                                     for o in s.get("owners") or [] if o.get("name")))

    def owned_by(self, text: str) -> list[tuple[dict, str]]:
        """(ship, owner as written) for owners whose name contains each word of `text`."""
        words = plain(text).split()
        if not words:
            return []
        where = " AND ".join("key LIKE ? ESCAPE '\\'" for _ in words)
        rows = self.db.execute(f"SELECT s.data, o.name FROM owners o JOIN ships s ON s.no = o.no WHERE {where}",
                               ["%" + w.replace("\\", "").replace("%", "").replace("_", "\\_") + "%" for w in words])
        return [(json.loads(d), n) for d, n in rows]


async def _ask_ships(ctx, numbers: list[int]) -> list[dict]:
    q = " ".join(f'a{n}: shipRegistryShipSearch(input: {{qs: "{n}"}}) {{ ships {{ {SHIP_FIELDS} }} }}' for n in numbers)
    r = await ctx.post("https://island.is/api/graphql", json={"query": "{" + q + "}"}, headers={"Accept": "application/json"},
                       timeout=60)
    r.raise_for_status()
    d = r.json().get("data")
    if d is None:
        raise ValueError("no data")
    wanted = set(numbers)
    return [s for v in d.values() if v for s in v.get("ships") or [] if s.get("regno") in wanted]


async def fill_ships(ctx, seconds: float = 420, progress=None, path=None) -> float:
    """Read ships into the index until it is complete or the time is up: two small questions at a time. Returns how
    much of the register is in."""
    index = ShipIndex(path)
    try:
        due, end, failed = index.due(), time.monotonic() + seconds, 0
        batches = [due[i:i + BATCH] for i in range(0, len(due), BATCH)]
        for i in range(0, len(batches), 2):
            if time.monotonic() > end or failed >= 3:
                break
            some = batches[i:i + 2]
            got = await asyncio.gather(*(_ask_ships(ctx, b) for b in some), return_exceptions=True)
            for numbers, ships in zip(some, got):
                if isinstance(ships, asyncio.CancelledError):
                    raise ships
                if isinstance(ships, BaseException):
                    failed += 1
                else:
                    failed = 0
                    index.store(numbers, ships)
            if progress:
                progress(min(i + 2, len(batches)), len(batches))
        return index.coverage()
    finally:
        index.close()


# ------------------------------------------------------------------------------------------- Iceland's home sales by address
SALES_URL = ("https://frs3o1zldvgn.objectstorage.eu-frankfurt-1.oci.customer-oci.com/n/frs3o1zldvgn/b/public_data_for_download/o/"
             "kaupskra.csv")


def _build_sales(raw: bytes, path) -> None:
    """HMS's purchase register (every registered home sale since 2006) as a small database on house number and postcode."""
    fresh = path.with_suffix(".new")
    fresh.unlink(missing_ok=True)
    db = sqlite3.connect(fresh)
    try:
        db.execute("CREATE TABLE sales (post TEXT, number INTEGER, address TEXT, town TEXT, sold TEXT, price INTEGER, size TEXT, "
                   "rooms TEXT, kind TEXT, built TEXT, property TEXT, flat TEXT, usable TEXT)")
        rows = []
        for r in csv.DictReader(io.StringIO(raw.decode("latin-1")), delimiter=";"):
            address = " ".join((r.get("HEIMILISFANG") or "").split())
            number = "".join(c if c.isdigit() else " " for c in address).split()
            if number and (r.get("KAUPVERD") or "").isdigit():
                rows.append((r["POSTNR"], int(number[0]), address, " ".join(r["SVEITARFELAG"].split()), r["UTGDAG"][:10],
                             int(r["KAUPVERD"]) * 1000, r["EINFLM"], r["FJHERB"], r["TEGUND"], r["BYGGAR"], r["FASTNUM"], r["FEPILOG"],
                             "" if r.get("ONOTHAEFUR_SAMNINGUR") == "0" else "not an ordinary market sale"))
        if not rows:
            raise ValueError("no sales in the file")
        db.executemany(f"INSERT INTO sales VALUES ({','.join('?' * 13)})", rows)
        db.execute("CREATE INDEX at ON sales(number, post)")
        db.commit()
    finally:
        db.close()
    fresh.replace(path)


async def home_sales(ctx, number: int, post: str = "") -> list[dict]:
    """Registered sales at a house number (and postcode) in Iceland, newest first."""
    path = CACHE_DIR / "registers" / "home-sales-IS.db"
    async with ctx.lock("register home sales"):
        if not path.exists() or time.time() - path.stat().st_mtime > KEEP:
            try:
                r = await ctx.get(SALES_URL, headers={"Accept": "*/*"}, timeout=180, deadline=180)
                r.raise_for_status()
                path.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(_build_sales, r.content, path)
            except (httpx.HTTPError, ValueError, KeyError, sqlite3.Error, OSError):
                if not path.exists():
                    raise

    def read():
        db = sqlite3.connect(path)
        try:
            db.row_factory = sqlite3.Row
            where, args = ("number = ? AND post = ?", (number, post)) if post else ("number = ?", (number,))
            return [dict(r) for r in db.execute(f"SELECT * FROM sales WHERE {where} ORDER BY sold DESC", args)]
        finally:
            db.close()
    return await asyncio.to_thread(read)


# ------------------------------------------------------------------------------------------- Icelandic race results
RACES = DATA_DIR / "races.db"
RACE_HOME = "https://timataka.net/"
NEW_RACE = 90 * 24 * 3600            # a race this fresh can still get corrections


class RaceIndex:
    """Everyone in the published results of timataka.net, which times most running, cycling and skiing races in Iceland."""

    def __init__(self, path=None):
        path = path or RACES
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=20)
        self.db.executescript(
            "PRAGMA journal_mode = WAL; CREATE TABLE IF NOT EXISTS events (url TEXT PRIMARY KEY, at REAL, title TEXT, held TEXT); "
            "CREATE TABLE IF NOT EXISTS listed (url TEXT PRIMARY KEY, at REAL); "
            "CREATE TABLE IF NOT EXISTS runners (url TEXT, race TEXT, key TEXT, name TEXT, born TEXT, club TEXT, place TEXT, time TEXT); "
            "CREATE INDEX IF NOT EXISTS runners_key ON runners(key); CREATE INDEX IF NOT EXISTS runners_url ON runners(url);")

    def close(self):
        self.db.close()

    def listed(self) -> float:
        return self.db.execute("SELECT COALESCE(MAX(at), 0) FROM listed").fetchone()[0]

    def add_events(self, urls: list[str]) -> None:
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO listed VALUES (?, ?)", ((u, time.time()) for u in urls))

    def due(self) -> list[str]:
        """Races never read, newest first, then recent ones that may have been corrected."""
        read = {u: (at, held) for u, at, held in self.db.execute("SELECT url, at, held FROM events")}
        new = [u for (u,) in self.db.execute("SELECT url FROM listed ORDER BY url") if u not in read]
        now = time.time()
        recent = time.strftime("%Y-%m-%d", time.gmtime(now - NEW_RACE))
        again = [u for u, (at, held) in read.items() if held and held > recent and now - at > 7 * 24 * 3600]
        return sorted(new, key=lambda u: (re.findall(r"20\d\d", u) or ["0"])[-1], reverse=True) + again

    def coverage(self) -> float:
        total = self.db.execute("SELECT COUNT(*) FROM listed").fetchone()[0]
        read = self.db.execute("SELECT COUNT(*) FROM events WHERE url IN (SELECT url FROM listed)").fetchone()[0]
        return read / total if total else 0.0

    def store(self, url: str, title: str, held: str, rows: list[tuple]) -> None:
        with self.db:
            self.db.execute("DELETE FROM runners WHERE url = ?", (url,))
            self.db.execute("INSERT OR REPLACE INTO events VALUES (?, ?, ?, ?)", (url, time.time(), title, held))
            self.db.executemany("INSERT INTO runners VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                ((url, race, plain(name), name, born, club, place, took) for race, place, name, born, club, took in rows))

    def settle(self) -> int:
        """Old pages give an age. Some events count it a year off, all runners alike: measured on the runners whose year of birth
        another event states, and put right."""
        rows = self.db.execute("SELECT r.key, r.born, r.url, length(e.held) FROM runners r JOIN events e ON e.url = r.url "
                               "WHERE r.born <> '' AND length(r.key) > 14").fetchall()
        stated: dict[str, set[int]] = {}
        for key, born, _, dated in rows:
            if dated > 4:
                stated.setdefault(key, set()).add(int(born))
        off: dict[str, list[int]] = {}
        for key, born, url, dated in rows:
            if dated <= 4 and len(stated.get(key, ())) == 1:
                off.setdefault(url, []).append(int(born) - min(stated[key]))
        moved = 0
        with self.db:
            for url, gaps in off.items():
                usual = max(set(gaps), key=gaps.count)
                if usual and len(gaps) >= 10 and gaps.count(usual) >= 0.7 * len(gaps):
                    self.db.execute("UPDATE runners SET born = CAST(born AS INTEGER) - ? WHERE url = ? AND born <> ''", (usual, url))
                    moved += 1
        return moved

    def named(self, name: str) -> list[dict]:
        """Results of everyone whose first and last name fit, newest first."""
        w = [x.replace("%", "").replace("_", "") for x in plain(name).split()]
        if len(w) < 2 or not w[0] or not w[-1]:
            return []
        rows = self.db.execute("SELECT r.name, r.born, r.club, r.place, r.time, r.race, e.title, e.held, e.url FROM runners r "
                               "JOIN events e ON e.url = r.url WHERE r.key > ? AND r.key < ? AND r.key LIKE ? ORDER BY e.held DESC",
                               (w[0] + " ", w[0] + "!", f"{w[0]} %{w[-1]}"))
        return [dict(zip(("name", "born", "club", "place", "time", "race", "event", "held", "url"), r)) for r in rows]


def _strip(cell: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", cell))).strip()


RACE_COLUMNS = {"rank": {"rank", "#", "place"}, "name": {"name", "nafn", "members", "contestants"}, "age": {"age"},
                "year": {"year", "yob", "f.ár"}, "club": {"club", "félag"},
                "time": {"time", "total time", "best run", "final", "lokatími"}}


def race_rows(page: str, held: str = "") -> list[tuple]:
    """(place, name, birth year, club, time) for every runner in a results page. The columns differ from race to race."""
    out = []
    for table in re.findall(r"<table.*?</table>", page, re.S | re.I):
        head = [_strip(x).lower() for x in re.findall(r"<th[^>]*>(.*?)</th>", table, re.S | re.I)]
        if not RACE_COLUMNS["name"] & set(head) or not (RACE_COLUMNS["rank"] | RACE_COLUMNS["time"]) & set(head):
            continue
        at = {k: next(i for i, h in enumerate(head) if h in names) for k, names in RACE_COLUMNS.items() if names & set(head)}
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S | re.I):
            cells = [_strip(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
            if len(cells) <= at["name"]:
                continue
            got = {k: cells[i] if i < len(cells) else "" for k, i in at.items()}
            born = got["year"] if re.fullmatch(r"(?:19|20)\d\d", got.get("year", "")) else ""
            if not born and re.fullmatch(r"[1-9]\d?", got.get("age", "")) and held[:4].isdigit():
                born = str(int(held[:4]) - int(got["age"]))            # races count age by the year of birth
            team = [_strip(x) for x in re.split(r"<br\s*/?>", re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)[at["name"]])]
            for who in team:                                           # a relay lists its members in one cell
                if len(who.split()) >= 2:
                    out.append((got.get("rank", ""), who, born if len(team) < 3 else "", got.get("club", ""), got.get("time", "")))
    return out


def _race_pages(page: str) -> list[list[str]]:
    """The pages to read for each race: the one with everybody, or men and women, or every category."""
    races: dict[str, list[str]] = {}
    for h in re.findall(r'href="([^"]*\?race=[^"]*)"', page):
        h = h.replace("&amp;", "&").strip()
        if "raslisti" not in h:
            h += "" if "cat=" in h else "&cat=overall"         # until 2016 the link led to a choice of categories
            races.setdefault(re.search(r"race=(\w*)", h)[1], []).append(h)
    out = []
    for _, pages in sorted(races.items()):
        pages = list(dict.fromkeys(pages))
        out.append([h for h in pages if "cat=overall" in h][:1]
                   or [h for h in pages if "age_from" not in h and "division" not in h] or pages)
    return out


async def _read_race(ctx, url: str) -> tuple[str, str, list[tuple]]:
    r = await ctx.get(url + "/", headers={"Accept": "text/html"}, timeout=30, follow_redirects=True)
    if r.status_code in (404, 410):
        return "", "", []
    r.raise_for_status()
    title = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S)
    title = re.sub(r"^\s*TÍMATAKA:\s*", "", _strip(title[1])) if title else url.rsplit("/", 1)[-1]
    day = re.search(r"\b(\d{1,2})\.(\d{1,2})\.(20\d\d)\b", _strip(r.text))
    held = f"{day[3]}-{int(day[2]):02d}-{int(day[1]):02d}" if day else (re.findall(r"20\d\d", url) or [""])[-1]
    races, at = _race_pages(r.text), str(r.url)
    old = re.search(r'href="([^"]*/urslit/)"', r.text)
    if not races and old:                                      # in older races the results have a front page of their own
        r = await ctx.get(urljoin(at, old[1]), headers={"Accept": "text/html"}, timeout=30, follow_redirects=True)
        r.raise_for_status()
        races, at = _race_pages(r.text), str(r.url)
    rows, seen = [], set()
    for pages in races:
        for h in pages:
            p = await ctx.get(urljoin(at, h), headers={"Accept": "text/html"}, timeout=40, follow_redirects=True)
            if p.status_code == 500:                           # one broken list doesn't cost the event's other races
                continue
            p.raise_for_status()
            what = re.search(r"<h2[^>]*>(.*?)</h2>", p.text, re.S)
            for x in race_rows(p.text, held):
                row = (_strip(what[1])[:60] if what else "", *x)
                if (h.split("&")[0], x[1], x[2]) not in seen:          # somebody can be in two categories of one race
                    seen.add((h.split("&")[0], x[1], x[2]))
                    rows.append(row)
    return title[:120], held, rows


async def fill_races(ctx, seconds: float = 240, progress=None, path=None) -> float:
    """Read races into the index, three at a time, until it is complete or the time is up. The next search continues."""
    index = RaceIndex(path)
    try:
        if time.time() - index.listed() > 24 * 3600:
            r = await ctx.get(RACE_HOME, headers={"Accept": "text/html"}, timeout=40)
            r.raise_for_status()
            urls = {re.sub(r"/urslit$", "", u.rstrip("/")) for u in
                    re.findall(r'href="https?://(?:www\.)?timataka\.net/([\w\-]+/?(?:urslit/?)?)"', r.text)}
            index.add_events([RACE_HOME + u for u in sorted(urls) if re.search(r"\d", u)])
        due, end, failed = index.due(), time.monotonic() + seconds, 0
        for i in range(0, len(due), 3):
            if time.monotonic() > end or failed >= 6:
                break
            some = due[i:i + 3]
            got = await asyncio.gather(*(_read_race(ctx, u) for u in some), return_exceptions=True)
            for u, x in zip(some, got):
                if isinstance(x, asyncio.CancelledError):
                    raise x
                failed = failed + 1 if isinstance(x, BaseException) else 0
                if not isinstance(x, BaseException):
                    index.store(u, *x)
            if progress:
                progress(min(i + 3, len(due)), len(due))
        if due:
            index.settle()
        return index.coverage()
    finally:
        index.close()


# ------------------------------------------------------------------------------------------- who is paid for a website's ads
SELLERS_URL = "https://storage.googleapis.com/adx-rtb-dictionaries/sellers.json"


def _build_sellers(raw: bytes, path) -> None:
    """Google's sellers.json: the legal name behind each ad account, and its website. Two thirds keep theirs confidential."""
    fresh = path.with_suffix(".new")
    fresh.unlink(missing_ok=True)
    db = sqlite3.connect(fresh)

    def rows():
        for m in re.finditer(rb'\{[^{}]*"seller_id"[^{}]*\}', raw):
            if b'"name"' in m[0] and (s := json.loads(m[0])).get("name"):
                yield s["seller_id"], s["name"].strip(), plain(s["name"]).strip(), (s.get("domain") or "").lower().removeprefix("www.")
    try:
        db.execute("CREATE TABLE sellers (id TEXT PRIMARY KEY, name TEXT, key TEXT, domain TEXT)")
        db.executemany("INSERT OR REPLACE INTO sellers VALUES (?, ?, ?, ?)", rows())
        if not db.execute("SELECT COUNT(*) FROM sellers").fetchone()[0]:
            raise ValueError("no names in the file")
        db.execute("CREATE INDEX by_key ON sellers(key)")
        db.execute("CREATE INDEX by_domain ON sellers(domain)")
        db.commit()
    finally:
        db.close()
    fresh.replace(path)


async def ad_sellers(ctx, *, id: str = "", domain: str = "", name: str = "", company: str = "") -> list[dict]:
    """Ad accounts by number, website, person or company. The list (107 MB) is fetched once a month and kept as a small database."""
    path = CACHE_DIR / "registers" / "ad-sellers.db"
    async with ctx.lock("register ad sellers"):
        if not path.exists() or time.time() - path.stat().st_mtime > KEEP:
            try:
                ctx.log("ad-accounts: fetching Google's public list of ad accounts (107 MB, once a month)", "info")
                r = await ctx.get(SELLERS_URL, headers={"Accept": "*/*"}, timeout=240, deadline=240)
                r.raise_for_status()
                path.parent.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(_build_sellers, r.content, path)
            except (httpx.HTTPError, ValueError, KeyError, sqlite3.Error, OSError):
                if not path.exists():
                    raise

    def like(text: str) -> str:
        return text.replace("%", "").replace("_", "")

    def read():
        if id:
            where, args = "id = ?", (id,)
        elif domain:
            where, args = "domain = ?", (domain,)
        elif company:
            where, args = "key = ? OR key LIKE ?", (plain(company), like(plain(company)) + " %")
        else:
            w = like(plain(name)).split()
            if len(w) < 2:
                return []
            where, args = "key LIKE ? OR key = ?", (f"{w[0]} %{w[-1]}", f"{w[-1]} {w[0]}")
        db = sqlite3.connect(path)
        try:
            return [dict(zip(("id", "name", "domain"), r))
                    for r in db.execute(f"SELECT id, name, domain FROM sellers WHERE {where} LIMIT 200", args)]
        finally:
            db.close()
    return await asyncio.to_thread(read)
