"""Combined account discovery.

One engine, one deduplicated site catalog (Sherlock + WhatsMyName + Maigret + social-analyzer +
sites Panoptes learned), every database's detection rule applied to each response, majority vote,
then a false-positive check that re-runs every hit with a random username.

Speed without losing coverage:
  * sites are checked most-likely-first (sites that produced verified hits in past searches, then
    sites several databases agree on, then by popularity), so the first hits arrive in seconds;
  * pass 1 uses a short timeout; pass 2 re-checks only the slow/blocked sites with the full timeout;
  * catch-all sites (that "find" any random name) are remembered and skipped from then on;
  * sites that never answer are learned too: within a search, a site that stayed unreachable for one username
    gets no slow second pass for the next ones; across searches, a site unreachable three searches running is
    rested (re-tried every few searches so it can come back), unless the scope is "full".
"""
from __future__ import annotations

import asyncio
import re
import json
import random
import string
import time
from urllib.parse import quote, urlparse

import httpx

from panoptes.config import CACHE_DIR
from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source, account_number
from panoptes.sources.sitedb import U, Probe, Rule, Site, build_catalog, site_key, update_databases

_catalog_cache: dict[tuple, list[Site]] = {}
STATS_FILE = CACHE_DIR / "site_stats.json"


GUESS_SITES = 300      # sites checked for a guessed (speculative) handle
WALL_SITES = 12        # bot-walled sites re-checked through the local browser, per username


def _random_username(like: str = "") -> str:
    """A name nobody has, shaped like the one that was found: sites that answer oddly to a dot or to 25 letters do so for
    any name of that shape, and only a decoy of the same shape shows it."""
    name = "zq" + "".join(random.choices(string.ascii_lowercase + string.digits, k=max(11, len(like) - 2)))
    for i, c in enumerate(like):
        if c in "._-" and 0 < i < len(name) - 1:
            name = name[:i] + c + name[i + 1:]
    return name


def _same_start(username: str) -> str | None:
    """'jane.zq4k...' for 'jane.testman': many sites cut a username at the dot and show the page of whoever is called 'jane'. A decoy that is
    random from its first letter never finds that out."""
    start, dot, rest = username.partition(".")
    return f"{start}.zq{''.join(random.choices(string.ascii_lowercase + string.digits, k=max(9, len(rest) - 2)))}" if dot and start and rest else None


def _effective(username: str, rule: Rule) -> str:
    for ch in rule.strip_chars:
        username = username.replace(ch, "")
    return username


# ----------------------------------------------------------------------------- learned site statistics

def load_stats() -> dict:
    try:
        return json.loads(STATS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_stats(stats: dict) -> None:
    STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATS_FILE.write_text(json.dumps(stats), encoding="utf-8")


def likelihood(site: Site, stats: dict) -> tuple:
    """Sort key: most likely to produce a real hit first."""
    st = stats.get(site.key, {})
    hit_rate = st.get("hits", 0) / max(1, st.get("checks", 0))
    return (-hit_rate, -len(site.dbs), site.rank or 10 ** 9, site.name.lower())


# ----------------------------------------------------------------------------- fetching

LOGIN_WALL = re.compile(r"/(?:login|signin|sign-in|log-in|authwall|checkpoint|accounts/login|uas/login|auth/)|"
                        r"[?&](?:next|redirect_uri|return_to)=")


async def _fetch(ctx: Context, probe: Probe, username: str, timeout: float) -> tuple[int, str, bool] | None:
    url = probe.url.replace(U, quote(username, safe="@._-+~"))
    body = None
    if probe.body is not None:
        body = probe.body.replace(U, json.dumps(username)[1:-1])
    headers = dict(probe.headers)
    try:
        r = await ctx.request(probe.method, url, content=body, headers=headers or None,
                              follow_redirects=probe.follow, timeout=timeout)
        if not probe.follow and 300 <= r.status_code < 400:
            # Redirects that only normalise the URL (https, trailing slash, www) aren't "not found".
            loc = r.headers.get("location", "")
            if loc and site_key(str(r.url.join(loc))) == site_key(url):
                r = await ctx.request(probe.method, url, content=body, headers=headers or None,
                                      follow_redirects=True, timeout=timeout)
                return r.status_code, _text(r, probe), False
        redirected = bool(r.history) and site_key(str(r.url)) != site_key(url)
        final = str(r.url).lower() + " " + r.headers.get("location", "").lower()
        if probe.method != "HEAD":
            from panoptes.browser import walled
            if walled(r.status_code, r.text[:6000]):
                ctx.shared.setdefault("walled-probes", set()).add(probe)
                return None              # a bot wall says nothing about the account: inconclusive
        if r.status_code in (401, 999) or LOGIN_WALL.search(final):
            from panoptes.sessions import cookie_for
            if not cookie_for(url):
                ctx.shared.setdefault("login-walled", set()).add(urlparse(url).hostname or url)
        return r.status_code, _text(r, probe), redirected or (not probe.follow and 300 <= r.status_code < 400)
    except (httpx.HTTPError, ValueError, UnicodeError):
        return None


def _text(r: httpx.Response, probe: Probe) -> str:
    if probe.method == "HEAD":
        return ""
    try:
        return r.text
    except Exception:
        return r.content.decode("utf-8", "replace")


def _walled(ctx: Context, rules: list[Rule]) -> bool:
    walls = ctx.shared.get("walled-probes")
    return bool(walls) and any(r.probe in walls for r in rules)


async def _fetch_browser(ctx: Context, probe: Probe, username: str, timeout: float) -> tuple[int, str, bool] | None:
    """The same check through the local browser, for sites that put a bot wall in front of plain requests."""
    if probe.method != "GET" or probe.body is not None:
        return None
    from panoptes import browser
    url = probe.url.replace(U, quote(username, safe="@._-+~"))
    got = await browser.through_wall(ctx, url, budget_key="wall-accounts", budget=80, timeout=16)
    if not got:
        return None
    status, final, page = got
    return status, page, site_key(final) != site_key(url)


async def _run_rules(ctx: Context, rules: list[Rule], username: str,
                     timeout: float | None = None, fetch=None) -> list[tuple[Rule, bool | None, int | None]]:
    """Evaluate each rule, issuing one request per distinct (probe, username)."""
    timeout = timeout or ctx.options.timeout
    fetch = fetch or _fetch
    responses: dict[tuple, asyncio.Task] = {}
    for rule in rules:
        key = (rule.probe, _effective(username, rule))
        if key not in responses:
            responses[key] = asyncio.ensure_future(fetch(ctx, rule.probe, key[1], timeout))
    await asyncio.gather(*responses.values())
    out = []
    for rule in rules:
        resp = responses[(rule.probe, _effective(username, rule))].result()
        if resp is None:
            out.append((rule, None, None))
        else:
            status, body, redirected = resp
            out.append((rule, rule.evaluate(status, body, redirected, _effective(username, rule)), status))
    return out


def _tally(results) -> tuple[int, int]:
    votes = [v for _, v, _ in results if v is not None]
    yes = sum(1 for v in votes if v)
    return yes, len(votes)


class AccountsSource(Source):
    name = "accounts"
    kinds = ("username",)
    heavy = True
    description = ("Combined account search across the Sherlock, WhatsMyName, Maigret and social-analyzer site "
                   "databases plus learned sites: cross-database voting, false-positive checks, likely-first ordering "
                   "and a fast pass followed by a thorough pass")

    async def _catalog(self, ctx: Context) -> list[Site]:
        async def prepare():
            await update_databases(ctx.client, log=lambda m: ctx.log(m))
            from panoptes.sources.sitedb import discovered_file
            mtime = discovered_file().stat().st_mtime if discovered_file().exists() else 0
            key = (ctx.options.scope, ctx.options.nsfw, mtime)
            if key not in _catalog_cache:
                _catalog_cache.clear()
                _catalog_cache[key] = await asyncio.to_thread(build_catalog, *key[:2])
            return _catalog_cache[key]
        return await ctx.once("account-catalog", prepare)

    async def _check_site(self, ctx: Context, site: Site, rules: list[Rule], username: str,
                          timeout: float | None = None, fetch=None):
        """Returns (site, finding | None, inconclusive: bool)."""
        results = await _run_rules(ctx, rules, username, timeout, fetch)
        yes, total = _tally(results)
        # Case-insensitivity: many sites only know the lowercase handle.
        if yes == 0 and username != username.lower():
            lower = await _run_rules(ctx, rules, username.lower(), timeout, fetch)
            if _tally(lower)[0]:
                results, username = lower, username.lower()
                yes, total = _tally(results)
        if yes == 0:
            return site, None, total == 0

        verified = None
        if ctx.options.verify:
            positive = [r for r, v, _ in results if v]
            checkable = [r for r in positive if r.applies_to(_random_username(username))]
            if checkable:
                decoy_results = []
                for _ in range(2):  # an unreachable decoy check is retried once rather than trusted
                    decoy_results = await _run_rules(ctx, checkable, _random_username(username), timeout, fetch)
                    if any(v is not None for _, v, _ in decoy_results):
                        break
                unreliable = {id(r) for r, v, _ in decoy_results if v}
                if unreliable:
                    # One database's rule being fooled doesn't make the whole site catch-all: only that rule is
                    # remembered as weak. The site is a catch-all only when *every* checkable rule was fooled.
                    weak = ctx.shared.setdefault("weak-rules", {}).setdefault(site.key, set())
                    weak.update(r.db for r in checkable if id(r) in unreliable)
                    if len(unreliable) == len(rules):
                        ctx.shared.setdefault("catch-all", set()).add(site.key)
                results = [(r, None if id(r) in unreliable else v, s) for r, v, s in results]
                yes, total = _tally(results)
                verified = any(v is not None for _, v, _ in decoy_results)
                if yes == 0:
                    return site, None, False
                alike = _same_start(username)
                left = [r for r, v, _ in results if v and alike and "." not in r.strip_chars and r.applies_to(alike)]
                if left:
                    cut = {id(r) for r, v, _ in await _run_rules(ctx, left, alike, timeout, fetch) if v}
                    results = [(r, None if id(r) in cut else v, s) for r, v, s in results]
                    yes, total = _tally(results)
                    if yes == 0:
                        return site, None, False         # the page is that of the part before the dot: another username

        no = total - yes
        if yes < no or (yes == no and not ctx.options.include_disputed):
            return site, None, False
        # The exact handle exists on the site. Verified (the site rejects a random name) that's very likely the same
        # person's handle: 0.9 from one database, rising as more databases agree; split votes pull it down.
        base = {True: 0.9, None: 0.8, False: 0.6}[verified]   # None: no random-name check possible for this rule
        confidence = base + (1 - base) * (1 - 0.5 ** (yes - 1))
        confidence *= 0.75 + 0.25 * (yes / total)
        profile = site.profile_url.replace(U, quote(username, safe="@._-+~"))
        statuses = sorted({s for _, _, s in results if s is not None})
        finding = Finding(
            category="account", title=site.name, value=profile, url=profile,
            source="accounts", target=Entity("username", username), confidence=confidence,
            sources={r.db for r, v, _ in results if v},
            data={"votes": f"{yes}/{total}", "databases": sorted(site.dbs), "tags": sorted(site.tags),
                  "verified": bool(verified), "disputed": yes == no, "http_status": statuses},
        )
        return site, finding, False

    async def search(self, entity: Entity, ctx: Context):
        """Handles take turns: the subject's real handles two at a time, guessed ones one at a time behind them -
        thousands of checks for seven handles at once only slows every one of them down."""
        if account_number(ctx, entity):
            return
        guessed = bool(ctx.report and str(entity) in ctx.report.meta.get("speculative", []))
        lanes = ctx.shared.setdefault("account-lanes", {"real": asyncio.Semaphore(2), "guess": asyncio.Semaphore(1)})
        kind = "guess" if guessed else "real"
        lane = lanes[kind]
        waiting = ctx.shared.setdefault("account-waiting", {"real": 0, "guess": 0})
        waiting[kind] += 1
        while True:
            try:
                await asyncio.wait_for(lane.acquire(), 5)
                waiting[kind] -= 1
                break
            except asyncio.CancelledError:
                waiting[kind] -= 1
                raise
            except asyncio.TimeoutError:
                ctx.touch()                 # waiting for a turn isn't being stuck
        try:
            turn = ctx.clock.turn() if ctx.clock else 0.0
            began = time.monotonic()
            # with a time limit: one handle's long tail of sites doesn't use up the time of the handles behind it
            over = (lambda: waiting[kind] > 0 and time.monotonic() - began > turn) if ctx.clock else (lambda: False)
            async for f in self._search(entity, ctx, over):
                yield f
        finally:
            lane.release()

    async def _search(self, entity: Entity, ctx: Context, over=lambda: False):
        sites = await self._catalog(ctx)
        if not sites:
            ctx.log("No site databases available - run `panoptes update` with internet access", "error")
            return
        username = entity.value
        stats = load_stats()
        skipped_catchall = 0
        rested: list[str] = []
        jobs = []
        thorough_scope = ctx.options.scope == "full"
        for site in sorted(sites, key=lambda s: likelihood(s, stats)):
            st = stats.get(site.key, {})
            if st.get("catch_all_strikes", 0) >= 2:
                skipped_catchall += 1
                continue
            if not thorough_scope and st.get("dead", 0) >= 3 and (st.get("rested", 0) + 1) % 6:
                rested.append(site.key)     # every 6th search it's tried again, so a site that recovers comes back
                continue
            weak = set(st.get("weak_dbs", ()))
            rules = [r for r in site.rules if (r.applies_to(_effective(username, r))
                     or r.applies_to(_effective(username.lower(), r)))]
            rules = [r for r in rules if r.db not in weak] or rules   # never drop a site's last rules
            if rules:
                jobs.append((site, rules))
        guessed = bool(ctx.report and str(entity) in ctx.report.meta.get("speculative", []))
        cap = GUESS_SITES if ctx.options.scope != "full" else GUESS_SITES * 3
        if guessed and len(jobs) > cap:
            # A guessed handle (made from a name, an alias...) is checked on the sites most likely to have it, in
            # one fast pass. A hit there makes it a real lead; the long tail is for handles known to be the subject's.
            ctx.log(f"accounts: '{username}' is a guessed handle - checking the {cap} most likely sites only")
            jobs = jobs[:cap]
        rules_by_key = {s.key: r for s, r in jobs}
        two_pass = ctx.options.two_pass and ctx.options.fast_timeout < ctx.options.timeout and not guessed
        first_timeout = ctx.options.fast_timeout if two_pass or guessed else ctx.options.timeout
        total, done, found = len(jobs), 0, 0
        ctx.log(f"accounts: checking '{username}' on {total} sites, most likely first "
                f"({sum(len(r) for _, r in jobs)} rules from {len({r.db for _, rs in jobs for r in rs})} databases"
                + (f"; {skipped_catchall} known catch-all sites skipped" if skipped_catchall else "")
                + (f"; {len(rested)} sites that haven't answered lately rested" if rested else "") + ")")
        ctx.progress(self.name, entity, 0, total)
        hits: set[str] = set()
        retry: list[tuple[Site, list[Rule]]] = []
        unanswered: set[str] = set()
        checked: set[str] = set()
        dead_now = ctx.shared.setdefault("dead-sites", set())   # unreachable for an earlier username this search
        started = time.monotonic()
        cut = False                      # stopped for another handle. Noted when it happens: asked afterwards, nobody may be waiting any more

        async def run_pass(batch, timeout, label, fetch=None):
            """A fixed pool of workers takes the sites most-likely-first and checks each one completely - the
            hit, then its random-name verification - before taking the next. (Queueing every site at once put
            each hit's verification behind thousands of other checks, so the first account showed up only when
            the whole pass was nearly done.)"""
            nonlocal done, found, cut
            order = list(batch)
            out: asyncio.Queue = asyncio.Queue()
            width = max(8, min(len(order), ctx.options.concurrency))
            position = 0

            async def worker():
                nonlocal position, cut
                while position < len(order):
                    if cut or over():
                        cut = True
                        break
                    s, r = order[position]
                    position += 1
                    try:
                        res = await self._check_site(ctx, s, r, username, timeout, fetch)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        res = (s, None, True)
                    await out.put(res)
                await out.put(None)

            tasks = [asyncio.ensure_future(worker()) for _ in range(width)]
            try:
                idle = 0
                while idle < width:
                    res = await out.get()
                    if res is None:
                        idle += 1
                        continue
                    site, finding, inconclusive = res
                    done += 1
                    checked.add(site.key)
                    if done % 25 == 0 or done == total:
                        ctx.progress(self.name, entity, done, total)
                    if finding:
                        found += 1
                        hits.add(site.key)
                        finding.data["pass"] = label
                        yield finding
                    elif inconclusive and _walled(ctx, rules_by_key[site.key]):
                        pass             # a bot wall isn't a dead site: the browser pass takes it
                    elif inconclusive and label == "fast" and site.key not in dead_now:
                        retry.append((site, rules_by_key[site.key]))
                    elif inconclusive and label != "browser":
                        unanswered.add(site.key)
                        if label != "fast":
                            dead_now.add(site.key)
            finally:
                for t in tasks:
                    t.cancel()

        async for f in run_pass(jobs, first_timeout, "fast" if two_pass or guessed else "full"):
            yield f
        ctx.log(f"accounts: pass 1 done in {time.monotonic() - started:.0f}s - {found} accounts; "
                f"{len(retry)} slow/blocked sites" + (" will be re-checked with a longer timeout" if two_pass else ""))
        if not two_pass:
            dead_now.update(unanswered)
        if not cut and two_pass and retry:
            total += len(retry)
            async for f in run_pass(retry, ctx.options.timeout, "thorough"):
                yield f
            ctx.log(f"accounts: pass 2 done - {found} accounts total for '{username}'")
        if cut:
            ctx.partial.add((self.name, str(entity)))
            ctx.log(f"accounts: '{username}' checked on {len(checked)} of {len(jobs)} sites - other handles get their "
                    "turn now, the rest follows if there's time")

        # Sites that answered with a bot wall: handed to walled-accounts, which checks them through the local
        # browser while the next stage already runs.
        rewall = [(s, r) for s, r in jobs if _walled(ctx, r) and s.key not in hits][:WALL_SITES]
        if rewall and not guessed:
            ctx.shared[f"walled-jobs:{username.lower()}"] = rewall

        walled = sorted(ctx.shared.get("login-walled", set()))
        if walled and not ctx.shared.get("login-walled-reported"):
            ctx.shared["login-walled-reported"] = True
            yield Finding(category="lead", title="Sites that hid profiles behind a login", value=", ".join(walled[:30])
                          + (f" (+{len(walled) - 30} more)" if len(walled) > 30 else ""), source=self.name,
                          target=entity, confidence=0.9,
                          data={"sites": walled, "how_to_fix": "Settings > Logins & sessions: paste a burner account's "
                                "browser cookie for these sites (or `panoptes login add <site> <cookie>`) and search again"})

        # Learn: which sites produce hits, and which ones "find" everybody.
        catch_all = ctx.shared.get("catch-all", set())
        weak_rules = ctx.shared.get("weak-rules", {})
        async with ctx.lock("site-stats"):
            stats = load_stats()
            for key in rested:
                st = stats.setdefault(key, {"hits": 0, "checks": 0})
                st["rested"] = st.get("rested", 0) + 1
            for site, _ in jobs:
                if site.key not in checked:
                    continue
                st = stats.setdefault(site.key, {"hits": 0, "checks": 0})
                st["checks"] += 1
                st["hits"] += site.key in hits
                if site.key in catch_all:   # needs two separate searches before the site is skipped
                    st["catch_all_strikes"] = st.get("catch_all_strikes", 0) + 1
                elif site.key in hits:
                    st["catch_all_strikes"] = 0   # a clean, verified hit clears earlier strikes
                st["dead"] = st.get("dead", 0) + 1 if site.key in unanswered else 0
                if weak_rules.get(site.key):
                    st["weak_dbs"] = sorted(set(st.get("weak_dbs", ())) | weak_rules[site.key])
            save_stats(stats)
        if catch_all:
            ctx.log(f"accounts: {len(catch_all)} site(s) accepted a random username on every rule (e.g. "
                    f"{sorted(catch_all)[0]}) - skipped from now on if it happens again")


class WalledAccountsSource(AccountsSource):
    """Account checks that hit a bot wall (Cloudflare and the like), done again in the local browser."""

    name = "walled-accounts"
    slow = True
    kinds = ("username",)
    stage = "enrich"
    heavy = False
    description = ("Re-checks sites that put a bot wall (Cloudflare, DDoS-Guard...) in front of the account check, "
                   "through the local browser")

    async def search(self, entity: Entity, ctx: Context):
        jobs = ctx.shared.pop(f"walled-jobs:{entity.value.lower()}", None)
        if not jobs:
            return
        from panoptes import browser
        if not browser.available(ctx.config) or await browser.get(ctx) is None:
            return
        ctx.log(f"walled-accounts: {len(jobs)} site(s) put a bot wall in front of '{entity.value}' - checking them "
                "through the local browser")
        tasks = [asyncio.ensure_future(self._check_site(ctx, s, r, entity.value, ctx.options.timeout, _fetch_browser))
                 for s, r in jobs]
        try:
            for i, fut in enumerate(asyncio.as_completed(tasks)):
                site, finding, _ = await fut
                ctx.progress(self.name, entity, i + 1, len(tasks))
                if finding:
                    finding.source = "accounts"
                    finding.data["checked_via"] = "local browser (bot wall)"
                    yield finding
        finally:
            for t in tasks:
                t.cancel()
