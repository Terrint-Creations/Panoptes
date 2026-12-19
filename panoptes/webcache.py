"""What was fetched lately, so the same page isn't asked for again.

Only anonymous GET/HEAD requests: nothing sent with a login, a session or an API key is ever stored, nor errors, bot walls
or rate-limit answers (those are worth asking again). Entries last a day, and the oldest go first when it grows too big."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import zlib
from urllib.parse import unquote, unquote_plus

import httpx

from panoptes.config import CACHE_DIR, SECRET_KEYS

TTL = 24 * 3600
DEAD_TTL = 6 * 3600        # a host that refused every connection isn't tried again for this long
MAX_BODY = 512 * 1024
MAX_TOTAL = 400 * 1024 * 1024
STATUSES = {200, 204, 301, 302, 303, 307, 308, 404, 410}
# Modules of sources whose requests depend on what they asked before (sessions, tokens) or shouldn't leave traces,
# and those asking for what is only true right now (where an aircraft is).
UNCACHED = {"flights", "social", "social_login", "leakdb", "darkweb"}
PRIVATE_HEADERS = {"authorization", "cookie", "x-api-key", "apikey", "api-key", "x-csrftoken", "hibp-api-key", "token",
                   "x-key", "auth", "x-auth-token"}
DROP = {"content-encoding", "transfer-encoding", "content-length", "set-cookie", "connection"}
SAFE_KW = {"params", "headers", "follow_redirects", "timeout", "content"}


class WebCache:
    def __init__(self, config, path=None, refresh: bool = False):
        self.refresh = refresh                         # store, but don't answer from what is stored
        self.hits = self.stored = 0
        self.secrets = [v for k in SECRET_KEYS if (v := config.get(k)) and len(v) >= 4]
        self.proxy = config.get("proxy") or ""
        self.pending: dict[str, tuple] = {}
        path = path or CACHE_DIR / "web.db"
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=5, check_same_thread=False)
        self.db.executescript("PRAGMA journal_mode = WAL; PRAGMA synchronous = OFF; PRAGMA secure_delete = ON;"
                              "CREATE TABLE IF NOT EXISTS pages (key TEXT PRIMARY KEY, at REAL, size INTEGER, head TEXT, "
                              "body BLOB) WITHOUT ROWID; CREATE TABLE IF NOT EXISTS dead (host TEXT PRIMARY KEY, at REAL); "
                              "CREATE INDEX IF NOT EXISTS pages_at ON pages(at);")
        self.prune()
        self.answered: set[str] = set()                # hosts that answered in this search
        self.refused: set[str] = set()                 # hosts that couldn't be connected to
        self.dead = set() if refresh else {h for (h,) in self.db.execute("SELECT host FROM dead")}

    def key(self, method: str, url: str, kw: dict, module: str = "") -> str | None:
        """None: this request must not be cached."""
        if method not in ("GET", "HEAD") or kw.keys() - SAFE_KW or kw.get("content") or module in UNCACHED:
            return None
        try:
            parsed = httpx.URL(url, params=kw["params"]) if kw.get("params") else httpx.URL(url)
        except (httpx.InvalidURL, TypeError, ValueError):
            return None
        full = str(parsed)
        headers = {str(k).lower(): str(v) for k, v in dict(kw.get("headers") or {}).items()}
        if headers.keys() & PRIVATE_HEADERS or parsed.userinfo or (parsed.host or "").endswith(".onion"):
            return None
        blob = json.dumps([method, full, sorted(headers.items()), kw.get("follow_redirects", True), self.proxy])
        forms = (blob, unquote(blob), unquote_plus(blob))
        if any(s in form for s in self.secrets for form in forms):
            return None
        return hashlib.sha256(blob.encode()).hexdigest()

    def get(self, key: str) -> httpx.Response | None:
        if self.refresh:
            return None
        try:
            row = self.pending.get(key) or self.db.execute("SELECT at, size, head, body FROM pages WHERE key = ?",
                                                           (key,)).fetchone()
            if not row or time.time() - row[0] > TTL:
                return None
            h = json.loads(row[2])
            r = httpx.Response(h["status"], headers=h["headers"], content=zlib.decompress(row[3]),
                               request=httpx.Request(h["method"], h["url"]))
        except (sqlite3.Error, ValueError, KeyError, zlib.error):
            return None
        if h["redirected"]:
            r.history = [httpx.Response(302, request=r.request)]
        r.extensions["fetched"] = row[0]
        self.hits += 1
        return r

    def put(self, key: str, r: httpx.Response) -> None:
        if r.status_code not in STATUSES or len(r.content) > MAX_BODY:
            return
        if r.request.method != "HEAD" and "html" in r.headers.get("content-type", ""):
            from panoptes.browser import walled
            if walled(r.status_code, r.text[:6000]):
                return
        head = json.dumps({"status": r.status_code, "method": r.request.method, "url": str(r.url),
                           "redirected": bool(r.history),
                           "headers": [(k, v) for k, v in r.headers.multi_items() if k.lower() not in DROP]})
        body = zlib.compress(r.content, 1)
        self.pending[key] = (time.time(), len(body), head, body)
        self.stored += 1
        if len(self.pending) >= 64:
            self.flush()

    def flush(self) -> None:
        rows, self.pending = [(k, *v) for k, v in self.pending.items()], {}
        try:
            with self.db:
                self.db.executemany("INSERT OR REPLACE INTO pages VALUES (?, ?, ?, ?, ?)", rows)
        except sqlite3.Error:
            pass                                       # another search is writing: this is only a cache

    def prune(self) -> None:
        try:
            with self.db:
                self.db.execute("DELETE FROM pages WHERE at < ?", (time.time() - TTL,))
                self.db.execute("DELETE FROM dead WHERE at < ?", (time.time() - DEAD_TTL,))
                total = self.db.execute("SELECT COALESCE(SUM(size), 0) FROM pages").fetchone()[0]
                if total > MAX_TOTAL:
                    cut, freed = 0.0, 0
                    for at, size in self.db.execute("SELECT at, size FROM pages ORDER BY at").fetchall():
                        cut, freed = at, freed + size
                        if freed >= total - MAX_TOTAL * 0.8:
                            break
                    self.db.execute("DELETE FROM pages WHERE at <= ?", (cut,))
        except sqlite3.Error:
            pass

    def clear(self) -> int:
        self.pending = {}
        with self.db:
            n = self.db.execute("DELETE FROM pages").rowcount
            self.db.execute("DELETE FROM dead")
        self.db.execute("VACUUM")
        return n

    def close(self) -> None:
        dead = self.refused - self.answered
        if len(self.answered) > 3 * len(dead):         # otherwise it is more likely this computer's connection
            try:
                with self.db:
                    self.db.executemany("INSERT OR REPLACE INTO dead VALUES (?, ?)", ((h, time.time()) for h in dead))
            except sqlite3.Error:
                pass
        self.flush()
        self.prune()
        self.db.close()


class Recent:
    """The last pages fetched, so that a finding can keep the page it was read from (the evidence vault)."""
    LIMIT, EACH = 64 * 1024 * 1024, 1024 * 1024
    KEEP = ("text/", "application/json", "application/xhtml", "application/xml", "image/")

    def __init__(self):
        self.pages: dict[str, tuple[float, str, str, bytes]] = {}
        self.size = 0

    @staticmethod
    def key(url: str) -> str:
        from panoptes.evidence import page
        return page(url, "account") or url

    def add(self, url: str, r: httpx.Response) -> None:
        kind = r.headers.get("content-type", "").split(";")[0].strip().lower()
        if r.request.method != "GET" or r.status_code != 200 or not kind.startswith(self.KEEP) \
                or not 0 < len(r.content) <= self.EACH:
            return
        entry = (r.extensions.get("fetched") or time.time(), str(r.url), kind, r.content)
        for k in {self.key(url), self.key(str(r.url))}:
            old = self.pages.pop(k, None)
            self.size += len(r.content) - (len(old[3]) if old else 0)
            self.pages[k] = entry
        while self.size > self.LIMIT and self.pages:
            self.size -= len(self.pages.pop(next(iter(self.pages)))[3])

    def get(self, url: str) -> tuple[float, str, str, bytes] | None:
        return self.pages.get(self.key(url))
