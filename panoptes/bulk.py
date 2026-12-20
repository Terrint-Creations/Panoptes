"""Public registers that can only be had whole, kept on this computer so they can be searched by owner.

Two kinds: a file an authority publishes (Canada's, Australia's and Sweden's aircraft registers), fetched at most once a
month, and Iceland's ship register, which answers for one ship at a time and is read ship by ship, gently, into an index
that any later search finishes or refreshes."""
from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import sqlite3
import time
import zipfile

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
