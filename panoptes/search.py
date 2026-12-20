"""Web search for every source that needs a search engine (dorks, social discovery, email/name mentions, news).

Keyed engines first (Brave Search, Google Programmable Search, SerpAPI) - they're reliable. Without a key,
Panoptes tries several keyless engines in turn. Keyless engines block automated queries quickly, so each one
has a circuit breaker: an engine that answers with a block page is rested for a while and the next one is
used. Queries are cached for the session and paced per engine, and the status of every engine is recorded so
the app can tell the investigator when search results were limited - instead of silently finding nothing.
"""
from __future__ import annotations

import asyncio
import html as htmlmod
import re
import time
from urllib.parse import parse_qs, unquote, urlparse
from xml.etree import ElementTree as ET

import httpx

BROWSER = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
BROWSER_BLOCK = re.compile(r"captcha|unusual traffic|not a robot|are you a robot|verify (that )?you are (a )?human|"
                           r"automated (queries|requests|traffic)|confirm you.re not a bot|press and hold", re.I)
BLOCK_WORDS = re.compile(r"captcha|unusual traffic|automated quer|anomaly|are you a robot|verify you are human|"
                         r"too many requests|access denied|blocked", re.I)
REST = 900.0                      # seconds a blocking engine is left alone
_breaker: dict[str, float] = {}   # engine -> time it may be used again (process-wide, survives between searches)
_last: dict[str, float] = {}
SPACING = {"duckduckgo": 2.5, "duckduckgo-lite": 2.5, "mojeek": 2.0, "startpage": 2.5, "yahoo": 2.0, "bing": 1.2}
ENGINE_HOSTS = ("duckduckgo.com", "mojeek.com", "startpage.com", "yahoo.com", "bing.com", "yimg.com", "msn.com",
                "microsoft.com", "google.", "gstatic.com", "w3.org", "schema.org", "apple.com/app", "brave.com",
                "bravesoftware.com", "yandex.", "ecosia.org", "qwant.com", "torproject.org")
# Engines opened in the local browser (no key, no monthly limit). Google and Yandex refuse headless browsers more
# often, so Google comes last; each engine has its own circuit breaker like the keyless HTTP engines.
BROWSER_ENGINES = [
    ("brave", "https://search.brave.com/search?q={q}&source=web", "search.brave.com", 3.0),
    ("duckduckgo", "https://duckduckgo.com/?q={q}&ia=web&kl=wt-wt", "duckduckgo.com", 1.5),
    ("startpage", "https://www.startpage.com/sp/search?query={q}&cat=web", "startpage.com", 3.0),
    ("bing", "https://www.bing.com/search?q={q}&setlang=en&count=30", "bing.com", 1.5),
    ("mojeek", "https://www.mojeek.com/search?q={q}", "mojeek.com", 2.0),
    ("yahoo", "https://search.yahoo.com/search?p={q}&ei=UTF-8", "yahoo.com", 2.0),
    ("qwant", "https://www.qwant.com/?q={q}&t=web", "qwant.com", 2.5),
    ("google", "https://www.google.com/search?q={q}&hl=en&num=20", "google.com", 4.0),
]
# Per engine: how many times it has asked for a captcha lately (longer rests, slower pace) - calms down with success.
_strikes: dict[str, int] = {}
_warmed: set[str] = set()
RESULTS_READY = ("document.querySelectorAll('h3, h2 a, [data-testid=result-title-a], .result a, li.b_algo a, "
                 ".results-standard a, [data-testid=webResult] a, #web a').length > 3"
                 " || /captcha|unusual traffic|not a robot|no results/i.test(document.body ? document.body.innerText : '')")


def status(ctx) -> dict:
    """{'used': {engine: n}, 'blocked': [engines], 'keyed': bool} for this search session."""
    return ctx.shared.setdefault("search-status", {"used": {}, "blocked": [], "keyed": False, "empty": 0})


def capacity(ctx) -> str:
    """'high' with a search API key, 'local' with the local browser (no limit, but each query takes a tab for a
    second or two), else 'low'. Sources use it to decide how many queries to spend."""
    from panoptes import browser
    if has_key(ctx.config):
        return "high"
    return "local" if browser.available(ctx.config) else "low"


def _norm(query: str) -> str:
    """Queries that differ only in accents, case or spacing get the same answer from every engine."""
    import unicodedata
    q = "".join(c for c in unicodedata.normalize("NFKD", query.lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", q.replace("ð", "d").replace("þ", "th").replace("æ", "ae").replace("ø", "o")).strip()


async def _patient_sleep(ctx, seconds: float) -> None:
    """Waiting in the queue for a search engine is not being stuck: keep the watchdog informed."""
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        await asyncio.sleep(min(left, 5))
        ctx.touch()


QUEUE_LIMIT = 240.0       # a query that would wait longer than this for any engine is answered from the HTTP engines


def has_key(cfg) -> bool:
    return bool(cfg.get("brave_api_key") or (cfg.get("google_cse_key") and cfg.get("google_cse_cx"))
                or cfg.get("serpapi_key"))


def _decode(href: str) -> str:
    """Unwrap engine redirect links (DuckDuckGo uddg=, Yahoo RU=, generic url=/u=)."""
    href = htmlmod.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    m = re.search(r"/RU=([^/]+)/R[KS]=", href)
    if m:
        return unquote(m.group(1))
    q = parse_qs(urlparse(href).query)
    if "/ck/a" in href and q.get("u", [""])[0].startswith("a1"):      # Bing: u=a1 + base64url(target)
        import base64
        raw = q["u"][0][2:]
        try:
            return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", "replace")
        except ValueError:
            return href
    for k in ("uddg", "url", "u", "q"):
        if k in q and q[k] and q[k][0].startswith("http"):
            return q[k][0]
    return href


def parse_links(page: str, engine_host: str) -> list[dict]:
    """Engine-agnostic result extraction: every outbound link with its anchor text and the text after it.

    Result markup changes all the time; outbound links don't, so this survives redesigns."""
    out, seen = [], {}
    page = re.sub(r"<(style|script|svg)\b[^>]*>.*?</\1>", " ", page, flags=re.S | re.I)
    anchors = list(re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', page, re.S | re.I))
    for i, m in enumerate(anchors):
        url = _clean(_decode(m.group(1)))
        if not url.startswith("http"):
            continue
        host = (urlparse(url).hostname or "").lower()
        if not host or engine_host in host or any(h in host for h in ENGINE_HOSTS):
            continue
        title = htmlmod.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 3 or title.lower().startswith(("http", "www.")) and len(title) > 60:
            title = title[:120]
        key = url.split("#")[0].rstrip("/")
        if key not in seen and len(title) < 2:
            continue
        end = anchors[i + 1].start() if i + 1 < len(anchors) else m.end() + 1200
        snippet = htmlmod.unescape(re.sub(r"<[^>]+>", " ", page[m.end():min(end, m.end() + 1500)]))
        snippet = re.sub(r"\s+", " ", snippet).strip()[:400]
        if key in seen:
            # engines link a result two or three times: the site's logo first, then the title, then the text under it
            first = seen[key]
            if _only_address(first["title"]) and not _only_address(title):
                first["title"], title = title[:200], first["title"]
            more = [x for x in (title, snippet) if len(x) > 2 and x not in first["title"] and x not in first["snippet"]]
            first["snippet"] = " ".join([first["snippet"], *more]).strip()[:700]
            continue
        seen[key] = {"title": title[:200], "url": url, "snippet": snippet}
        out.append(seen[key])
    return out


def _clean(url: str) -> str:
    """One page, one address: without the marks that say where a visitor came from, and 'xn--st-2ia.is' as 'stæ.is'."""
    url = re.sub(r"(?<=[?&])(?:utm_\w+|fbclid|gclid|msclkid|srsltid|_t)=[^&#]*&?", "", url)
    url = re.sub(r"[?&](?=#|$)", "", url)
    host = re.match(r"https?://([^/:?#]+)", url)
    if host and "xn--" in host[1]:
        try:
            url = url.replace(host[1], host[1].encode("ascii").decode("idna"), 1)
        except UnicodeError:
            pass
    return url


def _only_address(title: str) -> bool:
    """'example.org', 'https://example.org › news' or one word: a site's name, not a page's title."""
    words = [w for w in title.split() if not re.search(r"^https?:|^›|\w\.\w{2,}", w)]
    return len(words) < 2 or "›" in title and title.startswith("http")


async def _keyed(ctx, query: str) -> tuple[str, list[dict]] | None:
    cfg = ctx.config
    try:
        if cfg.get("brave_api_key"):
            d = await ctx.get_json("https://api.search.brave.com/res/v1/web/search", params={"q": query, "count": 20},
                                   headers={"X-Subscription-Token": cfg.get("brave_api_key"), "Accept": "application/json"})
            return "brave", [{"title": x.get("title", ""), "url": x.get("url", ""),
                              "snippet": re.sub(r"<[^>]+>", "", x.get("description", ""))}
                             for x in (d.get("web") or {}).get("results", [])]
        if cfg.get("google_cse_key") and cfg.get("google_cse_cx"):
            d = await ctx.get_json("https://www.googleapis.com/customsearch/v1",
                                   params={"key": cfg.get("google_cse_key"), "cx": cfg.get("google_cse_cx"), "q": query})
            return "google", [{"title": x.get("title", ""), "url": x.get("link", ""), "snippet": x.get("snippet", "")}
                              for x in d.get("items", [])]
        if cfg.get("serpapi_key"):
            d = await ctx.get_json("https://serpapi.com/search.json",
                                   params={"engine": "google", "q": query, "api_key": cfg.get("serpapi_key"), "num": 20})
            return "google", [{"title": x.get("title", ""), "url": x.get("link", ""), "snippet": x.get("snippet", "")}
                              for x in d.get("organic_results", [])]
    except (httpx.HTTPError, ValueError) as exc:
        ctx.log(f"search: keyed engine failed ({exc.__class__.__name__}) - trying keyless engines", "warning")
    return None


async def _ddg(ctx, query):
    r = await ctx.post("https://html.duckduckgo.com/html/", data={"q": query, "b": "", "kl": "wt-wt"},
                       headers={**BROWSER, "Referer": "https://html.duckduckgo.com/", "Origin": "https://html.duckduckgo.com"},
                       timeout=20)
    return r, "duckduckgo.com"


async def _ddg_lite(ctx, query):
    r = await ctx.get("https://lite.duckduckgo.com/lite/", params={"q": query, "kl": "wt-wt"},
                      headers={**BROWSER, "Referer": "https://lite.duckduckgo.com/"}, timeout=20)
    return r, "duckduckgo.com"


async def _mojeek(ctx, query):
    return await ctx.get("https://www.mojeek.com/search", params={"q": query}, headers=BROWSER, timeout=20), "mojeek.com"


async def _startpage(ctx, query):
    return (await ctx.get("https://www.startpage.com/sp/search", params={"query": query, "cat": "web"}, headers=BROWSER,
                          timeout=20), "startpage.com")


async def _yahoo(ctx, query):
    return await ctx.get("https://search.yahoo.com/search", params={"p": query, "ei": "UTF-8"}, headers=BROWSER,
                         timeout=20), "yahoo.com"


async def _bing_rss(ctx, query):
    return await ctx.get("https://www.bing.com/search", params={"q": query, "format": "rss", "count": 30},
                         headers=BROWSER, timeout=20), "bing.com"


KEYLESS = [("duckduckgo", _ddg), ("duckduckgo-lite", _ddg_lite), ("mojeek", _mojeek), ("startpage", _startpage),
           ("yahoo", _yahoo), ("bing", _bing_rss)]


def _parse_rss(text: str) -> list[dict]:
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    return [{"title": (i.findtext("title") or "").strip(), "url": (i.findtext("link") or "").strip(),
             "snippet": htmlmod.unescape(re.sub(r"<[^>]+>", "", i.findtext("description") or "")).strip(),
             "date": i.findtext("pubDate")} for i in root.iter("item")]


_bnext: dict[str, float] = {}     # browser engine -> monotonic time it may take its next query
WINDOW = 900.0                     # an engine's patience is counted over 15 minutes
_recent: dict[str, list[float]] = {}   # engine -> when it was last asked (wall clock), within WINDOW
_limit: dict[str, int] = {}        # engine -> queries per WINDOW it has taken without a captcha (learned)
_health_loaded = False


def _health_file():
    from panoptes.config import CACHE_DIR
    return CACHE_DIR / "search-health.json"


def _health_load() -> None:
    """What the engines taught earlier runs: who is resting, who asks for captchas, and how many queries each takes
    in a quarter of an hour. A restart shouldn't send the next query straight to the engine that just refused."""
    global _health_loaded
    if _health_loaded:
        return
    _health_loaded = True
    import json
    try:
        d = json.loads(_health_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    now, age = time.time(), time.time() - float(d.get("saved", 0))
    for k, t in (d.get("breaker") or {}).items():
        if float(t) > now:
            _breaker[k] = max(_breaker.get(k, 0), float(t))
    calm = int(age // (6 * 3600))                       # strikes fade: one every six hours
    for k, n in (d.get("strikes") or {}).items():
        if int(n) - calm > 0:
            _strikes[k] = max(_strikes.get(k, 0), int(n) - calm)
    if age < 7 * 24 * 3600:
        for k, n in (d.get("limit") or {}).items():
            _limit.setdefault(k, int(n))


def _health_save() -> None:
    import json
    try:
        f = _health_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"saved": time.time(), "breaker": {k: v for k, v in _breaker.items() if v > time.time()},
                                 "strikes": {k: v for k, v in _strikes.items() if v}, "limit": _limit}), encoding="utf-8")
    except OSError:
        pass


def _asked(name: str) -> int:
    """How many queries the engine took in the last WINDOW, counting this one."""
    now = time.time()
    _recent[name] = [t for t in _recent.get(name, []) if now - t < WINDOW] + [now]
    return len(_recent[name])


def _full(name: str) -> bool:
    """Has the engine had as many queries lately as it took before it last asked for a captcha?"""
    now = time.time()
    return name in _limit and len([t for t in _recent.get(name, []) if now - t < WINDOW]) >= _limit[name]


def _learn_block(name: str) -> None:
    n = len(_recent.get(name, []))
    _limit[name] = max(3, int(n * 0.7)) if n else max(3, _limit.get(name, 12) // 2)
    _health_save()


def _learn_success(name: str) -> None:
    if name in _limit and len(_recent.get(name, [])) >= _limit[name] - 1:
        _limit[name] += 1                                 # it took a full quarter-hour without trouble: trust it more
_chrome: dict[str, set[str]] = {}   # browser engine -> links its pages always carry (footer, apps, blog...)


def _key(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url.lower()).split("#")[0].rstrip("/")


async def _engine_chrome(b, name: str, url: str, host: str) -> set[str]:
    """The links an engine shows on *every* results page, learned once from a query nothing matches - so an
    empty result page never passes its own footer, app-store and blog links off as results."""
    if name not in _chrome:
        import random
        import string
        from urllib.parse import quote_plus
        nonsense = '"' + "".join(random.choices(string.ascii_lowercase, k=14)) + '"'
        got = await b.open(url.format(q=quote_plus(nonsense)), settle=0.4, timeout=20, wait_for=RESULTS_READY)
        _chrome[name] = {_key(x["url"]) for x in parse_links(got[1], host)} if got else set()
        _chrome[name] |= {(urlparse(x).hostname or "") for x in _chrome[name] if "/" not in x}
    return _chrome[name]


async def search_every(ctx, query: str) -> list[dict]:
    """The same question to every engine that answers, results together. Engines know different pages: a name that one
    has never seen is often on another's first page. For the one or two queries that matter most."""
    from panoptes import browser
    from panoptes.exclude import result_left_out, with_minus
    query = with_minus(query)
    cache = ctx.shared.setdefault("search-every", {})
    key = _norm(query)
    if key not in cache:
        async def ask():
            stored = _disk_get("every:" + key)
            if stored is not None:
                return stored
            if not (browser.available(ctx.config) and await browser.get(ctx)):
                return await search(ctx, query)
            _health_load()
            up = [e[0] for e in BROWSER_ENGINES if _breaker.get("browser:" + e[0], 0) <= time.time() and not _full("browser:" + e[0])]
            got = await asyncio.gather(*(_browser(ctx, query, only=name) for name in up), return_exceptions=True)
            lists = [x for x in got if isinstance(x, list)]
            out: dict[str, dict] = {}
            for i in range(max(map(len, lists), default=0)):           # best of each engine first
                for found in lists:
                    if i < len(found):
                        out.setdefault(_key(found[i]["url"]), found[i])
            results = list(out.values()) or await search(ctx, query)
            if results:
                _disk_put("every:" + key, results)
            return results
        cache[key] = asyncio.ensure_future(ask())
    while not cache[key].done():
        await asyncio.wait({cache[key]}, timeout=5)
        ctx.touch()
    return [dict(x) for x in cache[key].result() if not result_left_out(x)]


async def _browser(ctx, query: str, only: str | None = None) -> list[dict] | None:
    """Search through the local browser, spreading queries over the healthy engines so several run at once.
    None when the browser isn't available or every engine is resting."""
    from urllib.parse import quote_plus
    from panoptes import browser
    b = await browser.get(ctx)
    if b is None:
        return None
    st = status(ctx)
    tried: set[str] = set()
    while True:
        now = time.monotonic()
        _health_load()
        healthy = [e for e in BROWSER_ENGINES if _breaker.get("browser:" + e[0], 0) <= time.time() and e[0] not in tried
                   and not _full("browser:" + e[0]) and only in (None, e[0])]
        if not healthy:
            return None
        # the engine free soonest (ties: the preferred order) - queries fan out across engines in parallel
        name, url, host, spacing = min(healthy, key=lambda e: (max(0.0, _bnext.get(e[0], 0) - now),
                                                               BROWSER_ENGINES.index(e)))
        tried.add(name)
        if name not in _warmed:
            # arrive like a person: the engine's front page first (consent dialogs get accepted there), then search
            _warmed.add(name)
            home = "https://" + (urlparse(url.format(q="x")).hostname or host) + "/"
            await b.open(home, settle=1.0, timeout=15)
        spacing *= 2 ** min(_strikes.get(name, 0), 3)       # an engine that recently asked gets asked less often
        wait = _bnext.get(name, 0) - now
        if wait > (ctx.clock.wait(QUEUE_LIMIT, 0.3) if getattr(ctx, "clock", None) else QUEUE_LIMIT):
            if not st.get("queue-warned"):
                st["queue-warned"] = True
                ctx.log("local search: more queries queued than the browser can answer in a few minutes - the rest "
                        "go to the HTTP engines (a higher resource profile opens more tabs)", "warning")
            return None
        import random
        _bnext[name] = max(now, _bnext.get(name, 0)) + spacing * random.uniform(0.85, 1.6)   # human-ish rhythm
        if wait > 0:
            await _patient_sleep(ctx, wait)
        _asked("browser:" + name)
        got = await b._visit(url.format(q=quote_plus(query)), 0.4, 20, RESULTS_READY,
                             "(document.body ? document.body.innerText : '').slice(0, 4000)")
        ctx.touch()
        if got is None:
            continue
        final, page, visible = got
        chrome = await _engine_chrome(b, name, url, host)
        found = [x for x in parse_links(page, host) if _key(x["url"]) not in chrome]
        # judged on what a person would see - page scripts mention "captcha" and "blocked" all the time
        if not found and (BROWSER_BLOCK.search(visible or "") or re.search(r"captcha|/sorry/|challenge", final)):
            blocked_js = f"/{BROWSER_BLOCK.pattern}/i.test(document.body ? document.body.innerText : '')"
            passed = None if only else await b.auto_pass(url.format(q=quote_plus(query)), RESULTS_READY.split(" || ")[0], blocked_js)
            if passed:
                found = [x for x in parse_links(passed[1], host) if _key(x["url"]) not in chrome]
                if found:
                    ctx.log(f"local search: got past {name}'s human check automatically")
                    for x in found:
                        x["engine"] = f"{name} (local browser)"
                    st["used"]["local " + name] = st["used"].get("local " + name, 0) + 1
                    st["local"] = True
                    return found
            asked = st.setdefault("captcha-asked", set())
            if not only and b.can_ask and name not in asked and not st.get("captcha-unanswered"):
                asked.add(name)                  # the person is asked once per engine per search
                solved = await b.solve(url.format(q=quote_plus(query)), RESULTS_READY.split(" || ")[0],
                                       f"/{BROWSER_BLOCK.pattern}/i.test(document.body ? document.body.innerText : '')",
                                       name)
                if solved is None:
                    st["captcha-unanswered"] = True      # nobody at the screen: don't keep asking this search
                if solved:
                    found = [x for x in parse_links(solved[1], host) if _key(x["url"]) not in chrome]
                    if found:
                        for x in found:
                            x["engine"] = f"{name} (local browser)"
                        st["used"]["local " + name] = st["used"].get("local " + name, 0) + 1
                        st["local"] = True
                        return found
            _strikes[name] = _strikes.get(name, 0) + 1
            # browser captchas are rate-based: 5 minutes the first time, then 15, then 45
            _breaker["browser:" + name] = time.time() + (REST / 3) * 3 ** min(_strikes[name] - 1, 2)
            _learn_block("browser:" + name)
            if "browser:" + name not in st["blocked"]:
                st["blocked"].append("browser:" + name)
                rest = int((REST / 180) * 3 ** min(_strikes[name] - 1, 2))
                ctx.log(f"local search: {name} asked for a captcha - resting it for {rest} minutes and using the "
                        "other engines", "warning")
            continue
        if found:
            for x in found:
                x["engine"] = f"{name} (local browser)"
            st["used"]["local " + name] = st["used"].get("local " + name, 0) + 1
            st["local"] = True
            if _strikes.get(name):
                _strikes[name] = max(0, _strikes[name] - 1)      # good answers calm the pacing back down
                _health_save()
            _learn_success("browser:" + name)
            return found
        return []                       # the engine answered: there simply are no results


async def search(ctx, query: str) -> list[dict]:
    """Results for `query` from the best engine that's currently answering. Each result has title, url, snippet
    and engine. Never raises; an empty list means no engine had results (see status()).
    Terms typed as -"term" are left out of the query and of the results.

    Order: a search API key (unless local search is set to 'first') -> the local browser -> keyless HTTP engines.
    The same query asked by several sources at once runs once; the others wait for its answer."""
    from panoptes.exclude import result_left_out, with_minus
    query = with_minus(query)
    return [r for r in await _search_cached(ctx, query) if not result_left_out(r)]


async def _search_cached(ctx, query: str) -> list[dict]:
    cache = ctx.shared.setdefault("search-cache", {})
    key = _norm(query)
    if key in cache:
        return list(cache[key])
    stored = _disk_get(key)
    if stored is not None:          # asked in the last few days: no engine needs to see it again
        status(ctx).setdefault("cached", 0)
        status(ctx)["cached"] += 1
        cache[key] = stored
        return list(stored)
    inflight = ctx.shared.setdefault("search-inflight", {})
    if key not in inflight:
        inflight[key] = asyncio.ensure_future(_search(ctx, query, cache, key))
    fut = inflight[key]
    while not fut.done():                 # waiting for another source's identical query
        await asyncio.wait({fut}, timeout=5)
        ctx.touch()
    inflight.pop(key, None)
    results = list(fut.result())
    if results:
        _disk_put(key, results)
    return results


DISK_TTL = 3 * 24 * 3600        # search results are kept for three days


def _disk_path(key: str):
    import hashlib
    from panoptes.config import CACHE_DIR
    return CACHE_DIR / "search" / (hashlib.sha256(("2:" + key).encode("utf-8")).hexdigest()[:32] + ".json")


def _disk_get(key: str) -> list[dict] | None:
    """Results of the same query from a recent search. Every query not sent is one fewer chance of a captcha."""
    import json
    p = _disk_path(key)
    try:
        if time.time() - p.stat().st_mtime > DISK_TTL:
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        return d["results"] if d.get("query") == key else None
    except (OSError, ValueError, KeyError):
        return None


def _disk_put(key: str, results: list[dict]) -> None:
    import json
    p = _disk_path(key)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"query": key, "results": results[:80]}), encoding="utf-8")
    except OSError:
        pass


async def _search(ctx, query: str, cache: dict, ckey: str) -> list[dict]:
    from panoptes import browser
    st = status(ctx)
    local = browser.mode(ctx.config)
    if local == "first" or (local == "auto" and not has_key(ctx.config)):
        found = await _browser(ctx, query)
        if found is not None:
            cache[ckey] = found
            return found
    keyed = await _keyed(ctx, query)
    if keyed is None and local == "auto" and has_key(ctx.config):
        found = await _browser(ctx, query)        # the API failed or ran out of quota
        if found is not None:
            cache[ckey] = found
            return found
    if keyed is not None:
        st["keyed"] = True
        engine, results = keyed
        st["used"][engine] = st["used"].get(engine, 0) + 1
        for r in results:
            r["engine"] = engine
        cache[ckey] = results
        return results
    results: list[dict] = []
    _health_load()
    for name, fn in KEYLESS:
        if _breaker.get(name, 0) > time.time() or _full(name):
            continue
        lock = ctx.lock(f"search-{name}")
        while True:                       # queueing behind other searches isn't idleness
            try:
                await asyncio.wait_for(lock.acquire(), 10)
                break
            except asyncio.TimeoutError:
                ctx.touch()
        try:
            wait = SPACING.get(name, 2.0) - (time.monotonic() - _last.get(name, 0))
            if wait > 0:
                await asyncio.sleep(wait)
            _asked(name)
            try:
                r, host = await fn(ctx, query)
            except httpx.HTTPError:
                _last[name] = time.monotonic()
                continue
            _last[name] = time.monotonic()
        finally:
            lock.release()
        text = r.text or ""
        found = _parse_rss(text) if name == "bing" else parse_links(text, host)
        blocked = r.status_code in (202, 403, 429, 503) or (not found and BLOCK_WORDS.search(text[:20000] or ""))
        if blocked:
            _breaker[name] = time.time() + REST
            _learn_block(name)
            if name not in st["blocked"]:
                st["blocked"].append(name)
                ctx.log(f"search: {name} is blocking automated queries - resting it for {int(REST / 60)} minutes",
                        "warning")
            continue
        if found:
            _learn_success(name)
            results = found
            for x in results:
                x["engine"] = name
            st["used"][name] = st["used"].get(name, 0) + 1
            break
    if not results:
        st["empty"] += 1
    cache[ckey] = results
    return results


def limited_note(ctx) -> str | None:
    """A human explanation when search results were limited this session, else None."""
    st = ctx.shared.get("search-status")
    if not st or st.get("keyed") or (st.get("local") and st["used"]):
        return None
    if st["blocked"] and not st["used"]:
        return ("Every keyless search engine blocked Panoptes' automated queries, so web, news and social-profile "
                "discovery found nothing. Install Chrome, Edge or Brave so Panoptes can search through a local browser "
                "(no key, no monthly limit), or add a free Brave Search API key (Settings).")
    if st["blocked"]:
        return (f"Some search engines blocked automated queries ({', '.join(st['blocked'])}); results came from "
                f"{', '.join(st['used'])}. A free Brave Search API key makes web search reliable.")
    return None
