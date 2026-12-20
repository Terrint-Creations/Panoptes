"""user-scanner (https://github.com/kaifcodec/user-scanner, MIT) inside Panoptes: what a profile says on some 2,300 sites, and
which services know an email address.

Two things are left out on purpose.
  * Email: only the checks listed in EMAIL_SITES run. Each was read: it asks the site whether the address is taken. The others
    send the person a mail, try a password or fill in a real sign-up form.
  * Checks that imitate a browser's connection to get past a bot wall don't run, for emails or handles.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import functools
import importlib
import inspect
import re
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source, account_number, installed
from panoptes.sources.profiles import _Out

EMAIL_SITES = frozenset("""
adult/faproulette adult/redtube adult/superporn adult/tube8 adult/xnxx adult/xvideos adult/youporn creator/wisio crm/insightly
crm/zoho dating/happypancake dating/okcupid dating/skout dev/codecademy dev/envato dev/hackerrank dev/hackthebox dev/howtogeek
dev/huggingface dev/wix dev/wondershare dev/wordpress dev/xda entertainment/appletv entertainment/justwatch
entertainment/myanimelist fitness/fitnessblender fitness/myfitnesspal gaming/chess_com gaming/crazygames gaming/medal
hosting/neocities learning/allen learning/aslbloom learning/cakeapp learning/coursera learning/duolingo learning/quizlet
music/deezer music/gaana music/jiosaavn music/spotify news/aljazeera news/bbc news/flipboard news/foxnews news/indiatimes
other/anydo other/eventbrite other/firefox other/office365 shopping/etsy shopping/naturabuy shopping/nykaaman social/gravatar
social/instagram social/locket social/lovenudge social/mewe social/pinterest social/plurk social/x sports/marca sports/nba
sports/playtomic travel/emirates travel/komoot travel/polarsteps
""".split())
# These search by text, so the hit is whoever comes first, not the owner of the handle.
NOT_BY_HANDLE = {"learning/openalex", "learning/orcid"}
SPELLED = {"myanimelist": "MyAnimeList", "okcupid": "OkCupid", "hackerrank": "HackerRank", "hackthebox": "Hack The Box",
           "howtogeek": "How-To Geek", "huggingface": "Hugging Face", "wordpress": "WordPress", "xda": "XDA", "appletv": "Apple",
           "justwatch": "JustWatch", "myfitnesspal": "MyFitnessPal", "fitnessblender": "Fitness Blender", "chess_com": "Chess.com",
           "crazygames": "CrazyGames", "aslbloom": "ASL Bloom", "jiosaavn": "JioSaavn", "aljazeera": "Al Jazeera", "bbc": "BBC",
           "foxnews": "Fox News", "indiatimes": "Times of India", "anydo": "Any.do", "office365": "Microsoft 365", "mewe": "MeWe",
           "x": "X (Twitter)", "nba": "NBA", "paypal": "PayPal", "deviantart": "DeviantArt", "dockerhub": "Docker Hub",
           "tiktok": "TikTok", "youtube": "YouTube", "github": "GitHub", "gitlab": "GitLab", "soundcloud": "SoundCloud", "cakeapp": "Cake"}

NAMES = ("full_name", "fullname", "name", "real_name", "display_name", "displayname", "nickname", "screenname")
PLACES = ("location", "hometown", "city", "state", "country", "region")
JOINED = ("joined", "created", "created_at", "registered", "member_since", "signed_up", "joinedat", "registration",
          "registration_date", "joined_at", "signup_date", "account_created", "created_on", "registered_at")
BIOS = ("bio", "about", "description", "summary", "headline", "tagline", "motto")
WEBSITES = ("website", "blog", "websites", "webpages", "external_links", "bio_links", "links")
WORK = ("company", "occupation", "profession", "job_title", "organization", "institution", "affiliation")
SOCIALS = ("twitter", "twitter_handle", "instagram", "instagram_handle", "tiktok_handle", "youtube_handle", "linkedin",
           "linkedin_handle", "github", "github_url", "facebook", "social_links", "social", "social_profiles")
OTHER = {"gender": "gender", "sex": "gender", "age": "age", "birthday": "birthday", "birth_date": "birthday", "pronouns": "pronouns",
         "school": "education", "education": "education", "language": "language", "languages": "language", "timezone": "time zone",
         "time_zone": "time zone", "last_seen": "last active", "last_online": "last active", "last_access": "last active",
         "last_seen_at": "last active", "last_activity": "last active", "relationship_status": "relationship", "aliases": "aliases",
         "interests": "interests", "skills": "skills", "currency": "currency", "matrix": "matrix address"}
EMPTY = re.compile(r"^(none|null|unknown|n/?a|no title|not set|undefined|true|false|-|0|\[\]|\{\})?$", re.I)
WORKERS = 64


@functools.lru_cache(maxsize=2)
def modules(kind: str) -> tuple[str, ...]:
    """'category/site' for every check that may run: kind is 'user' or 'email'. Read once, without loading any of them."""
    from importlib.util import find_spec
    spec = find_spec("user_scanner")
    if spec is None or not spec.submodule_search_locations:
        return ()
    out = []
    for f in sorted((Path(list(spec.submodule_search_locations)[0]) / f"{kind}_scan").glob("*/*.py")):
        key = f"{f.parent.name}/{f.stem}"
        if f.stem == "__init__" or key in NOT_BY_HANDLE or (kind == "email" and key not in EMAIL_SITES):
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        if "impersonate" in text or "curl_cffi" in text or (kind == "user" and "extra" not in text):
            continue
        out.append(key)
    return tuple(out)


@functools.lru_cache(maxsize=8192)
def checker(kind: str, key: str):
    name = f"user_scanner.{kind}_scan.{key.replace('/', '.')}"
    mod = importlib.import_module(name)
    return next((f for n, f in vars(mod).items() if n.startswith("validate_") and getattr(f, "__module__", "") == name), None)


def said(value) -> str:
    """A profile field as text, or nothing when the site only filled it in with a placeholder."""
    v = re.sub(r"\s+", " ", str(value if value is not None else "")).strip()
    return "" if EMPTY.match(v) else v


def day(value) -> str:
    """Join dates come as text, as seconds and as milliseconds."""
    v = said(value)
    if re.fullmatch(r"\d{9,13}(\.\d+)?", v):
        n = float(v)
        return dt.datetime.fromtimestamp(n / (1000 if n > 10 ** 11 else 1), dt.timezone.utc).date().isoformat()
    return v[:10] if re.match(r"\d{4}-\d{2}-\d{2}", v) else re.sub(r"\s*\([\d,]+ days ago\)", "", v)[:60]


def title_of(key: str, url: str) -> str:
    """The name the site databases give this site, so the same account found twice is one finding."""
    stem = key.split("/")[1]
    if stem in SPELLED:
        return SPELLED[stem]
    if stem.startswith("opgg_"):
        return "op.gg " + " ".join(stem.split("_")[1:]).upper()
    host = (urlparse(url).hostname or "").removeprefix("www.")
    return _names().get(host) or (host if "_" in stem or stem[:1].isdigit() else stem.capitalize())


@functools.lru_cache(maxsize=1)
def _names() -> dict[str, str]:
    from panoptes.sources.sitedb import build_catalog
    out: dict[str, set[str]] = {}
    for s in build_catalog("full", nsfw=True):
        out.setdefault(s.key.split("/")[0], set()).add(s.name)
    return {host: next(iter(names)) for host, names in out.items() if len(names) == 1}     # op.gg has a name per region


def read(out: _Out, extra: dict, media: dict) -> None:
    """Turn a check's fields into the facts the rest of Panoptes understands."""
    x = {str(k).lower(): v for k, v in extra.items()}
    handle = out.e.value.lower()
    names = [v for k in NAMES if (v := said(x.get(k)))]
    both = " ".join(v for k in ("first_name", "last_name") if (v := said(x.get(k))))
    if " " in both:
        names.insert(0, both)
    best = next((n for n in names if " " in n and len(n) <= 60), None)
    if best:
        out.name(best)
    elif names and names[0].lower() != handle and len(names[0]) <= 60:
        out.display(names[0])
    place = said(x.get("location")) or ", ".join(dict.fromkeys(v for k in PLACES[1:] if (v := said(x.get(k)))))
    if place and len(place) <= 80:
        out.location(place, conf=0.75)
    if joined := next((d for k in JOINED if (d := day(x.get(k)))), ""):
        out.field("joined", joined, conf=0.9)
    if bio := next((v for k in BIOS if (v := said(x.get(k)))), ""):
        out.bio(bio)
    if work := next((v for k in WORK if (v := said(x.get(k)))), ""):
        out.field("works at" if said(x.get("company")) else "occupation", work, conf=0.75)
    from panoptes.sources.platforms import _link_pivots
    for k in WEBSITES + SOCIALS:
        v = said(x.get(k))
        links = re.findall(r"https?://[^\s,'\"\]})<>]+", v)
        for link in dict.fromkeys(links[:8]):
            out.field("link", link, conf=0.85, pivots=_link_pivots(link, out.e.value), url=link)
        if not links and k in SOCIALS and re.fullmatch(r"@?[\w.\-]{3,30}", v):
            out.field(f"linked {k.removesuffix('_handle').removesuffix('_url')}", v.lstrip("@"), conf=0.85,
                      pivots=[Entity("username", v.lstrip("@"))])
    email = said(x.get("email"))
    if re.fullmatch(r"[\w.+\-]+@[\w\-]+(\.[\w\-]+)+", email) and "noreply" not in email:
        out.email(email, how="shown on the profile")
    done = set()
    for k, label in OTHER.items():
        if label not in done and (v := said(x.get(k))):
            done.add(label)
            out.field(label, day(v) if label == "last active" else v, conf=0.75)
    out.avatar(next((v for v in media.values() if str(v).startswith("http")), None))


class _Scan(Source):
    scan = "user"

    def available(self, config):
        return (True, "") if installed("user_scanner") else (False, "pip install user-scanner")

    async def _ask(self, ctx: Context, key: str, value: str, pool: ThreadPoolExecutor):
        """(status, result): TAKEN, AVAILABLE or ERROR. A check that breaks is an error, never an answer."""
        try:
            fn = await asyncio.to_thread(checker, self.scan, key)
            if fn is None:
                return "ERROR", None
            limit = max(12.0, ctx.options.timeout * 1.5)
            job = fn(value) if inspect.iscoroutinefunction(fn) else asyncio.get_running_loop().run_in_executor(pool, fn, value)
            r = await asyncio.wait_for(job, limit)
            return r.status.name, r
        except asyncio.CancelledError:
            raise
        except Exception:            # third-party code reading pages that change
            return "ERROR", None

    async def _scan(self, entity: Entity, ctx: Context, decoy):
        """Yields (key, result) for every account. A site that also "has" a random account proves nothing and is dropped."""
        from user_scanner.core import helpers
        if proxy := ctx.config.get("proxy"):
            helpers.set_proxy_manager(proxies=[proxy])
        jobs = [k for k in await asyncio.to_thread(modules, self.scan) if ctx.options.nsfw or not k.startswith("adult/")]
        gate = asyncio.Semaphore(min(WORKERS, max(8, ctx.options.concurrency)))
        pool = ThreadPoolExecutor(WORKERS, thread_name_prefix="user-scanner")
        done = failed = 0

        async def one(key):
            async with gate:
                status, r = await self._ask(ctx, key, entity.value, pool)
                if status == "TAKEN" and (await self._ask(ctx, key, decoy(), pool))[0] == "TAKEN":
                    status = "CATCH-ALL"
                return key, status, r
        tasks = [asyncio.ensure_future(one(k)) for k in jobs]
        try:
            for fut in asyncio.as_completed(tasks):
                key, status, r = await fut
                done += 1
                failed += status == "ERROR"
                if done % 25 == 0 or done == len(jobs):
                    ctx.progress(self.name, entity, done, len(jobs))
                if status == "TAKEN":
                    yield key, r
        finally:
            for t in tasks:
                t.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
        if failed > len(jobs) / 3:
            ctx.log(f"{self.name}: {failed} of {len(jobs)} sites didn't answer", "warning")


class ProfileScanSource(_Scan):
    name = "profile-scan"
    kinds = ("username",)
    heavy = True
    description = ("Reads the profile itself on about 2,300 sites and forums (user-scanner): real name, place, bio, join date, "
                   "links, age and gender where shown")

    async def search(self, entity: Entity, ctx: Context):
        u = entity.value
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{2,40}", u) or account_number(ctx, entity):
            return
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return                     # a guessed handle gets the account check first
        await asyncio.to_thread(_names)
        async for key, r in self._scan(entity, ctx, lambda: "q" + secrets.token_hex(6)):
            url = r.url or ""
            if not url.startswith("http"):
                continue
            out = _Out(self.name, entity, title_of(key, url), url)
            out.account(conf=0.9, category=key.split("/")[0])
            read(out, r.extra, r.media)
            for f in out.items:
                yield f


class EmailScanSource(_Scan):
    name = "email-scan"
    kinds = ("email",)
    scan = "email"
    description = ("Which of about 65 services know this email address (user-scanner). Only checks that never send the person "
                   "anything, try a password or open an account")

    async def search(self, entity: Entity, ctx: Context):
        async for key, r in self._scan(entity, ctx, lambda: f"q{secrets.token_hex(7)}@gmail.com"):
            url = r.url or f"https://{key.split('/')[1]}.com"
            host = "cakeapp.com" if key == "learning/cakeapp" else (urlparse(url).hostname or url).removeprefix("www.")
            yield Finding(category="account", title=title_of(key, url), value=host, url=f"https://{host}", source=self.name,
                          target=entity, confidence=0.88, data={"category": key.split("/")[0]})
            out = _Out(self.name, entity, title_of(key, url), f"https://{host}")
            if phone := said(r.extra.get("phone")):
                yield Finding(category="phone", title=f"{out.p} phone (partly hidden)", value=phone, url=out.url, source=self.name,
                              target=entity, confidence=0.8)
            read(out, {k: v for k, v in r.extra.items() if k not in ("phone", "login_method")}, r.media)
            for f in out.items:
                yield f
