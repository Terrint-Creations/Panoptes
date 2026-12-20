"""Base class and runtime context shared by every source module."""
from __future__ import annotations

import asyncio
import contextvars
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, AsyncIterator
from urllib.parse import urlparse

import httpx

from panoptes.config import Config

if TYPE_CHECKING:
    from panoptes.engine import Events
    from panoptes.knowledge import Knowledge
    from panoptes.models import Entity, Finding

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
# For JSON APIs: some (rdap.org behind Cloudflare) reject a browser UA without a browser TLS fingerprint.
API_HEADERS = {"User-Agent": "panoptes-osint/0.3 (+https://github.com/)", "Accept": "application/json, application/rdap+json"}

# Archives run by volunteers: they refuse a connection now and then and are back a minute later, so one refusal must not
# make the rest of the search, or the next searches, skip them.
COMES_BACK = {"web.archive.org", "archive.org", "arctic-shift.photon-reddit.com", "api.pullpush.io"}

# Which source run the current coroutine belongs to - lets the watchdog see per-source network activity.
current_run: contextvars.ContextVar[tuple | None] = contextvars.ContextVar("panoptes_run", default=None)


@dataclass
class SearchOptions:
    depth: int = 1                      # pivot hops to follow after the initial target
    scope: str = "standard"             # username site scope: quick | standard | full
    nsfw: bool = True                   # adult sites are searched like any other
    verify: bool = True                 # re-check username hits with a random name to drop false positives
    include_disputed: bool = False      # keep account hits where databases split 50/50
    timeout: float = 15.0               # per request (also enforced as a hard wall-clock deadline)
    fast_timeout: float = 7.0           # pass 1 of bulk checks: quick answers first
    two_pass: bool = True               # re-check slow/blocked sites with the full timeout after pass 1
    concurrency: int = 96               # parallel requests for bulk sources (account discovery etc.)
    light_concurrency: int = 16         # parallel requests for every other source - each gets its own pool
    per_host: int = 4                   # politeness: parallel requests to any single host
    profile: str = "balanced"           # resource profile: feather | light | balanced | heavy | ultra (see apply_profile)
    live_interval: float = 2.0          # seconds between live profile/graph snapshots (GUI)
    image_workers: int = 6              # images downloaded/analysed in parallel
    include: set[str] | None = None     # only run these sources
    exclude: set[str] = field(default_factory=set)
    leave_out: list[str] = field(default_factory=list)   # terms typed as -"term": nothing naming them is searched or shown
    pivot_kinds: set[str] = field(default_factory=lambda: {"username", "email", "domain", "ip", "phone", "name",
                                                           "company", "vin", "plate", "aircraft", "flight", "ship"})
    pivot_min_confidence: float = 0.6
    max_entities_per_level: int = 25
    max_subdomains: int = 2000
    name_permutations: bool = False     # turn a full name into candidate usernames and search them
    active_dns: bool = True             # DNS brute force / zone transfer / lookalike resolution
    crawl_pages: int = 30               # pages the domain harvester may crawl
    correlate: bool = True              # run correlation rules + identity summary at the end
    cooperative: bool = True            # let sources share high-confidence facts and cross-verify each other
    hint_min_confidence: float = 0.85   # how sure a fact must be before other sources may use it
    faces: bool = True                  # local face detection / matching across collected images
    reverse_image: bool = True          # automated reverse image search
    alt_accounts: bool = True           # look for alternate accounts on the same platforms
    discover_sites: bool = True         # learn new sites from links on found profiles and check them too
    darkweb: bool = True                # dark-web index mentions (Ahmia) and onion scanning (with Tor)
    ai_vision: bool = True              # describe/geolocate images with Claude (needs anthropic_api_key)
    geoai: bool = True                  # visual geolocation (Picarta online, or GeoCLIP if installed)
    ocr: bool = True                    # read text in images (coordinates, street signs, usernames)
    cache: str = "on"                   # pages fetched in the last day: on | refresh (fetch again) | off
    vault: bool = True                  # keep the page each finding was read from
    time_limit: float = 0.0             # seconds the whole search may take (0: as long as it needs)
    investigate: bool = True            # ask sources again when the facts they relied on have changed since
    websearch: bool = True              # run search-engine, news and public-record queries
    idle_timeout: float = 240.0         # a source with no network activity or results this long is stopped
    source_timeout: float = 1800.0      # absolute cap per source run


PROFILES = {
    # name: (bulk pool, per-source pool, per-host, parallel image jobs, watchdog multiplier, process priority,
    #        live-update interval in seconds)
    "feather":  (8, 3, 1, 1, 6.0, "idle", 6.0),
    "light":    (24, 6, 2, 2, 3.0, "below_normal", 4.0),
    "balanced": (96, 16, 4, 6, 1.0, "normal", 2.0),
    "heavy":    (192, 32, 6, 12, 1.0, "normal", 2.0),
    "ultra":    (400, 64, 10, 24, 1.0, "above_normal", 1.5),
}
PROFILE_HELP = {
    "feather": "Lighter than light: a trickle of requests at idle priority. Barely noticeable, slowest.",
    "light": "Runs in the background at low priority with fewer parallel jobs. Keep working while it scans.",
    "balanced": "The default.",
    "heavy": "More parallel requests and image jobs.",
    "ultra": "Heavier than heavy: everything at once at raised priority, for results as fast as possible. "
             "Uses a lot of CPU, memory and bandwidth.",
}


def apply_profile(options: "SearchOptions", name: str) -> "SearchOptions":
    """Resource profiles change only how much runs at once - never which checks run or their timeouts -
    so a Feather scan finds exactly what an Ultra one does, just more slowly."""
    if name not in PROFILES:
        name = "balanced"
    bulk, light, host, images, wd, _prio, live = PROFILES[name]
    options.profile = name
    options.concurrency, options.light_concurrency, options.per_host, options.image_workers = bulk, light, host, images
    options.idle_timeout = 240.0 * wd
    options.source_timeout = 1800.0 * wd
    options.live_interval = live
    return options


def options_from(saved: dict | None) -> "SearchOptions":
    """Options as a search saved them, to continue it (unknown ones, from another version, are ignored)."""
    from dataclasses import fields
    known = {f.name for f in fields(SearchOptions)}
    kw = {k: v for k, v in (saved or {}).items() if k in known}
    for k in ("include", "exclude", "pivot_kinds"):
        if isinstance(kw.get(k), list):
            kw[k] = set(kw[k])
    return SearchOptions(**kw)


def set_process_priority(name: str) -> None:
    """Feather/Light lower the process priority so the computer stays responsive; Ultra raises it."""
    import os
    import sys
    level = PROFILES.get(name, PROFILES["balanced"])[5]
    if sys.platform != "win32":
        # Absolute niceness, so repeated searches don't stack. Without root it can only be raised (lower
        # priority): going back to normal or Ultra's boost then fails quietly and the current level stays.
        target = {"idle": 19, "below_normal": 10, "normal": 0, "above_normal": -5}[level]
        try:
            if os.getpriority(os.PRIO_PROCESS, 0) != target:
                os.setpriority(os.PRIO_PROCESS, 0, target)
        except (AttributeError, OSError):
            pass
        return
    import ctypes
    cls = {"idle": 0x40, "below_normal": 0x4000, "normal": 0x20, "above_normal": 0x8000}[level]
    try:
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), cls)
    except Exception:
        pass


class Context:
    """Everything a source needs while running: HTTP client, config, options, event sink."""

    def __init__(self, client: httpx.AsyncClient, config: Config, options: SearchOptions, events: "Events"):
        self.client = client
        self.config = config
        self.options = options
        self.events = events
        self.cache = None               # webcache.WebCache, when on
        self.recent = None              # webcache.Recent, when pages are kept as evidence
        self.modules: dict[str, str] = {}   # source name -> the module it is in
        self.requests = 0               # really sent
        self.clock = None               # planner.Clock, when the search has a time limit
        self._warned: set[str] = set()
        self.turned_away: dict[tuple, set[str]] = {}    # run -> sites that answered "too many requests" last
        self.partial: set[tuple] = set()    # (source, entity) that stopped early to let others have a turn
        self.heavy: set[str] = set()     # source names that get the big pool
        self._pools: dict[tuple, asyncio.Semaphore] = {}
        self._bulk = asyncio.Semaphore(options.concurrency + 32)  # total in-flight for all bulk sources combined
        self.shared: dict = {}
        self.report = None              # the live Report; enrichers read earlier findings from it
        self.knowledge: "Knowledge | None" = None
        self.activity: dict[tuple, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._hosts: dict[str, asyncio.Semaphore] = {}
        self._down: dict[str, list] = {}   # host -> [consecutive connect failures, skip-until time]

    async def once(self, key: str, factory):
        """Run `factory()` once per search session and share its result across sources."""
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key not in self.shared:
                self.shared[key] = await factory()
            return self.shared[key]

    def lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

    def touch(self) -> None:
        run = current_run.get()
        if run is not None:
            self.activity[run] = time.monotonic()

    def progress(self, source: str, entity: "Entity", done: int, total: int) -> None:
        self.touch()
        self.events.on_progress(source, entity, done, total)

    def log(self, message: str, level: str = "info") -> None:
        if level == "warning":                        # the same warning about every handle tried says nothing new
            if message in self._warned:
                return
            self._warned.add(message)
        self.events.on_log(level, message)

    def _host_sem(self, url: str) -> asyncio.Semaphore:
        host = (urlparse(url).hostname or "").lower()
        sem = self._hosts.get(host)
        if sem is None:
            sem = self._hosts[host] = asyncio.Semaphore(self.options.per_host)
        return sem

    def _pool(self) -> asyncio.Semaphore:
        """Each source run gets its own connection budget, so a bulk source checking 11,000 sites can
        never starve GitHub, breach lookups etc. (that starvation used to get them killed as 'idle')."""
        run = current_run.get() or ("_", "_")
        pool = self._pools.get(run)
        if pool is None:
            size = self.options.concurrency if run[0] in self.heavy else self.options.light_concurrency
            pool = self._pools[run] = asyncio.Semaphore(size)
        return pool

    async def request(self, method: str, url: str, *, deadline: float | None = None, **kw) -> httpx.Response:
        """HTTP request with a per-source cap, a per-host cap and a hard wall-clock deadline.

        httpx's own timeout applies per network operation, so a server trickling bytes can hold a
        request open indefinitely; the deadline guarantees every request ends."""
        timeout = kw.get("timeout", self.options.timeout)
        if isinstance(timeout, httpx.Timeout):
            timeout = timeout.read or self.options.timeout
        limit = deadline or (float(timeout) * 1.6 + 3)
        from panoptes.sessions import cookie_for
        cookie = cookie_for(url)
        if cookie:  # a saved site login: only ever sent to that site
            headers = dict(kw.get("headers") or {})
            if not any(h.lower() == "cookie" for h in headers):
                headers["Cookie"] = cookie
                kw["headers"] = headers
        run = current_run.get()
        method = method.upper()
        ckey = None
        if self.cache is not None and not cookie:
            ckey = self.cache.key(method, url, kw, self.modules.get(run[0], "") if run else "")
        if ckey:
            r = self.cache.get(ckey)
            if r is not None:
                self.touch()
                if self.recent is not None:
                    self.recent.add(url, r)
                await asyncio.sleep(0)               # an answer from disk must not starve everything else
                return r
        bulk = self._bulk if run and run[0] in self.heavy else _NULL
        host = (urlparse(url).hostname or "").lower()
        down = self._down.get(host)
        if down and down[1] > time.monotonic() and host not in COMES_BACK:
            # A host that refused or never answered the connection several times in a row is skipped for a few
            # minutes instead of costing a full connect timeout on every request (thousands, for bulk checks).
            raise httpx.ConnectError(f"{host} is unreachable (skipped for now)")
        if self.cache is not None and host in self.cache.dead and host not in COMES_BACK:
            raise httpx.ConnectError(f"{host} was unreachable in the last hours (skipped)")
        async with self._pool(), bulk, self._host_sem(url):
            if getattr(self.client, "is_closed", False):
                raise asyncio.CancelledError       # the search is over: a question still waiting in line ends quietly
            try:
                self.requests += 1
                try:
                    r = await asyncio.wait_for(self.client.request(method, url, **kw), limit)
                except (httpx.RemoteProtocolError, httpx.ReadError):
                    if method != "GET":
                        raise
                    # the server hung up without an answer, usually on a connection kept open: ask once more
                    r = await asyncio.wait_for(self.client.request(method, url, **kw), limit)
                self._down.pop(host, None)
                if run is not None:
                    if r.status_code == 429:
                        self.turned_away.setdefault(run, set()).add(host)
                    elif run in self.turned_away:
                        self.turned_away[run].discard(host)
                if self.cache is not None:
                    self.cache.answered.add(host)
                if ckey:
                    self.cache.put(ckey, r)
                    if self.recent is not None:          # like the cache: never a page fetched with a login or a key
                        self.recent.add(url, r)
                return r
            except RuntimeError:
                if getattr(self.client, "is_closed", False):
                    raise asyncio.CancelledError from None       # the search ended while this was being asked again
                raise
            except asyncio.TimeoutError:
                raise httpx.ReadTimeout(f"hard deadline of {limit:.0f}s exceeded for {url}") from None
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if self.cache is not None and isinstance(exc, httpx.ConnectError):
                    self.cache.refused.add(host)
                d = self._down.setdefault(host, [0, 0.0])
                d[0] += 1
                if d[0] >= 3:
                    d[1] = time.monotonic() + 180
                raise
            finally:
                self.touch()

    async def get(self, url: str, **kw) -> httpx.Response:
        return await self.request("GET", url, **kw)

    async def post(self, url: str, **kw) -> httpx.Response:
        return await self.request("POST", url, **kw)

    async def get_json(self, url: str, **kw):
        r = await self.get(url, **kw)
        r.raise_for_status()
        return r.json()


class _Null:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


_NULL = _Null()


def elsewhere(ctx: "Context", country: str) -> bool:
    """True when the subject is known to be in another country than a country-specific registry covers - a name
    match in the US federal spending records says little about someone in Iceland."""
    known = ctx.knowledge.countries(hints=False) if ctx.knowledge else []
    return bool(known) and country.upper() not in known


def account_number(ctx: "Context", entity: "Entity") -> bool:
    """A long number reached through a lead ('100044249523017', a Facebook account): the platform it belongs to knows
    it, but on any other site the same number is somebody else. A number you typed yourself is searched everywhere."""
    if not (entity.value.isdigit() and len(entity.value) >= 9) or ctx.report is None:
        return False
    return not any(d == 0 and e.key() == entity.key() for e, d, _ in ctx.report.entities.values())


async def patient_get(ctx: "Context", url: str, **kw) -> httpx.Response:
    """GET from an open API. One that answers "too many requests" is asked again after the wait it wants, one question
    at a time: several names looked up at once must not mean that some of them quietly find nothing."""
    r = await ctx.get(url, **kw)
    for attempt in range(3):
        if r.status_code != 429:
            break
        wait = r.headers.get("retry-after", "")
        wait = float(wait) if wait.isdigit() else 1.5 * (attempt + 1)
        if wait > 20:
            break
        async with ctx.lock("wait:" + (urlparse(url).hostname or "")):
            await asyncio.sleep(wait)
            r = await ctx.get(url, **kw)
    return r


def findings_for(ctx: "Context", entity: "Entity", category: str | None = None) -> list:
    if ctx.report is None:
        return []
    return [f for f in list(ctx.report.findings.values())
            if f.target.key() == entity.key() and (category is None or f.category == category)]


class Source:
    """A data source. Subclasses yield Findings for entities of the kinds they support.

    stage: "primary" sources run first and in parallel; "enrich" sources run after them and read
    their findings; "late" sources run after enrichment (cross-checks, alt accounts, images)."""

    name: str = ""
    kinds: tuple[str, ...] = ()
    stage: str = "primary"
    description: str = ""
    requires: tuple[str, ...] = ()      # config keys that must ALL be set for this source to run
    option: str | None = None           # SearchOptions flag that must be true for this source to run
    heavy: bool = False                 # bulk source (thousands of requests) - gets the large connection pool
    slow: bool = False                  # waits its turn at search engines or the Tor network: later stages start beside it
    country: str | None = None          # a national registry: only that country's people and companies

    def available(self, config: Config) -> tuple[bool, str]:
        missing = [k for k in self.requires if not config.get(k)]
        if missing:
            return False, f"needs config key: {', '.join(missing)}"
        return True, ""

    async def search(self, entity: "Entity", ctx: Context) -> AsyncIterator["Finding"]:
        raise NotImplementedError
        yield  # pragma: no cover


def installed(package: str) -> bool:
    """Is an optional package there? Looks for it without loading it: the OCR engine alone takes seconds to load."""
    from importlib.util import find_spec
    try:
        return find_spec(package) is not None
    except (ImportError, ValueError):
        return False


EMAIL_IN_TEXT = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}")
IGNORED_EMAIL_PARTS = ("example.", "@sentry", "noreply", "no-reply", "@email.com", "wixpress",
                       ".png", ".jpg", ".gif", ".svg", ".webp", "@2x", "u003e", "users.noreply.github.com")


# what a form shows as an example: 'example@website.com', 'your.name@company.com'
FILLER = re.compile(r"^(example|sample|your[._-]?(name|email|mail|address)?|you|name|email|user(name)?|someone|somebody|first[._-]?(name)?[._-]?last[._-]?(name)?|"
                    r"john[._-]?doe|jane[._-]?doe|abc|xyz|test)@(website|domain|yourdomain|your-?domain|company|yourcompany|your-?company|example|site|mysite|"
                    r"yoursite|mail|email|address|business|host|server|abc|xyz|test)\.[a-z.]{2,6}$")

# an error-reporting key in a page's scripts ('9f05...6e@o418887.ingest.sentry.io'), not anybody's address
TRACKER = re.compile(r"^[0-9a-f]{24,}@|@(?:[\w-]+\.)*(?:ingest|error-tracking)\.")


# The licence notes of fonts and scripts built into a page ('Copyright 2012 Jane Testman (jane@fonts.example), with Reserved Font
# Name...') name whoever made those, not whoever has the site.
STYLES = re.compile(r"<style\b.*?</style>", re.S | re.I)
LICENCE_NOTE = re.compile(r"/\*(?:(?!\*/).)*?(?:copyright|licen[cs]e|\(c\)|@author|reserved font)(?:(?!\*/).)*\*/", re.S | re.I)


def code_emails(html: str) -> set[str]:
    """Addresses that stand only in a page's styles or in the licence notes of its scripts."""
    hidden = " ".join(STYLES.findall(html or "") + LICENCE_NOTE.findall(html or ""))
    return extract_emails(hidden, plain=True) - extract_emails(html) if "@" in hidden else set()


def mail_robot(address: str) -> bool:
    """A mailbox that only machines write to (reports about forged mail), not a way to reach anybody."""
    return bool(re.match(r"(re[+-])?[\w.+-]*(dmarc|tls-?rpt)|(rua|ruf|postmaster|mailer-daemon|no-?reply)\b", address.lower().split("@")[0]))


def extract_emails(text: str, plain: bool = False) -> set[str]:
    out = set()
    text = text or ""
    if not plain and "<" in text:
        text = LICENCE_NOTE.sub(" ", STYLES.sub(" ", text))
    for m in EMAIL_IN_TEXT.findall(text):
        low = m.lower().strip(".")
        if not any(bad in low for bad in IGNORED_EMAIL_PARTS) and not TRACKER.search(low) and not FILLER.match(low):
            out.add(low)
    return out
