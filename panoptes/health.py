"""Source health: does each source still answer? Every source is asked once about a public test target of a kind it
handles (a well-known open-source developer's handle, a public institution's email and phone, example.com), with a
time limit, and the outcome is reported: working, nothing found, failed, slow, or not set up.

Sites change their pages and APIs all the time; this shows which sources need attention before a real search runs
into them. Nothing about the user is sent anywhere."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from panoptes.models import Entity

# public test targets: people and bodies who publish these themselves
PROBES = {
    "username": "torvalds", "email": "press@nasa.gov", "phone": "+1 202 456 1111", "name": "Linus Torvalds",
    "domain": "example.com", "ip": "1.1.1.1", "company": "Mozilla Corporation", "location": "Reykjavik, Iceland",
    "crypto": "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", "cve": "CVE-2021-44228", "asn": "AS13335",
    "vin": "1HGCM82633A004352", "hash": "44d88612fea8a8f36de82e1278abb02f",
    "plate": "DK:AB12345", "aircraft": "TF-FIR", "flight": "US Airways Flight 1549", "ship": "IS:2881",
    "link": "https://x.com/jack/status/20", "tracker": "ca-pub-6605123123518520", "iban": "GB29NWBK60161331926819",
    "id-number": "010130-3019",
    "clues": "Linus, Linux kernel developer, from Helsinki, Finland, born 1969",
}
# Sources that only cover one country or one kind of member need a target they know.
OWN_PROBES = {
    "white-pages": ("name", "Katrín Jakobsdóttir"),
    "at-address": ("location", "Laugavegur 40, 101 Reykjavík"),
    "is-land": ("location", "Austurstræti 16, 101 Reykjavík"),
    "reykjavik-records": ("location", "Austurvöllur"),
    "is-tourism": ("company", "Blue Lagoon"),
    "gravatar": ("email", "beau@dentedreality.com.au"), "linkedin": ("username", "williamhgates"), "gaming": ("username", "s1mple"),
    "code-search": ("email", "torvalds@linux-foundation.org"), "github-email": ("email", "torvalds@linux-foundation.org"),
    "offshore-leaks": ("name", "Ian Cameron"), "sec-edgar": ("company", "Apple Inc."), "usaspending": ("company", "Boeing"),
    "organisation-records": ("company", "Mozilla Foundation"), "site-breaches": ("domain", "adobe.com"),
    "harvester": ("domain", "mozilla.org"), "web3-identity": ("crypto", "vitalik.eth"),
    "is-races": ("name", "Arnar Pétursson"), "is-intellectual-property": ("company", "Bónus"),
    "is-transport": ("company", "Icelandair ehf."),
    "reykjavik-races": ("name", "Willy Fink"),
    "address-registers": ("location", "Dam 1, Amsterdam, Netherlands"),
    "uk-fleet": ("ship", "GB:FR54"),
    "is-registry": ("company", "Icelandair ehf"), "no-registry": ("company", "Equinor ASA"), "dk-registry": ("company", "Novo Nordisk A/S"),
    "fi-registry": ("company", "Nokia Oyj"), "fr-registry": ("company", "Free Mobile SAS"), "cz-registry": ("company", "Avast Software s.r.o."),
    "sk-registry": ("company", "ESET, spol. s r.o."), "ee-registry": ("company", "Bolt Technology OÜ"),
    "lv-registry": ("company", "Printful Latvia SIA"), "us-open-records": ("name", "John Smith"),
    "abuse-reports": ("ip", "185.220.101.1"), "pgp-keys": ("email", "info@mailvelope.com"), "pursuits": ("name", "Fabiano Caruana"),
    "iceland": ("name", "Katrín Jakobsdóttir"), "iceland-local": ("name", "Guðni Jóhannesson"),
    "britain": ("name", "Richard Branson"), "germany": ("name", "Olaf Scholz"), "nordic-people": ("name", "Erna Solberg"),
    "europe-people": ("name", "Angela Merkel"), "forum-profiles": ("username", "codinghorror"),
    "reddit-history": ("username", "spez"), "archived-accounts": ("username", "amandapalmer"),
    "owned-vehicles": ("company", "Icelandair"), "owned-boats": ("company", "Brim hf."), "homes-and-licences": ("name", "John Smith"),
    "us-property": ("name", "John Smith"), "civic-records": ("name", "John Smith"), "world-registers": ("name", "John Smith"),
    "education": ("name", "Jennifer Doudna"), "certificates": ("username", "quincylarson"), "professional-licences": ("name", "John Smith"),
    "us-court-and-prison": ("name", "John Smith"), "watch-lists": ("name", "John Smith"),
    "broadcasts-and-print": ("name", "Jennifer Doudna"),
    "world-companies": ("company", "Atlassian Pty Ltd"), "world-profiles": ("username", "mizchi"), "other-alphabets": ("name", "Сергей Петров"),
    "science-olympiads": ("name", "Sigurður Örn Stefánsson"), "comb-names": ("name", "John Smith"), "email-traces": ("email", "lamby@debian.org"),
}
# sources that check thousands of sites: too heavy for a quick health check, run with --all
HEAVY = {"accounts", "profile-scan", "email-scan", "walled-accounts", "registrations", "site-discovery", "alt-accounts", "darkweb-search",
         "darkweb-index", "social-analyzer"}


# One common name per country. A directory that changed its pages shows up here, not as a person who isn't listed.
DIRECTORY_PROBES = {"SE": "Lars Johansson", "NO": "Kari Hansen", "DK": "Lars Hansen", "FI": "Timo Virtanen", "CH": "Peter Müller"}


async def directories(ctx, limit: float, gate) -> list["Health"]:
    """Each country's directory on its own."""
    from panoptes import browser
    from panoptes.sources.directories import READERS

    async def one(cc, site, reader, needs) -> Health:
        name = f"white-pages ({site})"
        if needs and not browser.available(ctx.config):
            return Health(name, "name", "not set up", note="needs a local browser")
        async with gate:
            t0 = time.monotonic()
            try:
                b = await browser.get(ctx) if needs else None
                n = len(await asyncio.wait_for(reader(ctx, b, DIRECTORY_PROBES[cc]), limit))
                h = Health(name, "name", "working" if n else "empty", n)
            except asyncio.TimeoutError:
                h = Health(name, "name", "failed", note=f"no answer within {int(limit)}s")
            except Exception as exc:
                h = Health(name, "name", "failed", note=f"{type(exc).__name__}: {str(exc)[:120]}")
            h.seconds = round(time.monotonic() - t0, 1)
            return h
    return list(await asyncio.gather(*(one(cc, site, reader, needs) for cc, rows in READERS.items() for site, reader, needs, _ in rows)))


@dataclass
class Health:
    source: str
    kind: str
    status: str            # working | empty | busy | failed | slow | not set up | skipped
    findings: int = 0
    seconds: float = 0.0
    note: str = ""


async def check(names: set[str] | None = None, everything: bool = False, limit: float = 45.0,
                parallel: int = 6, progress=None) -> list[Health]:
    from panoptes.config import Config
    from panoptes.engine import Events, make_client
    from panoptes.sources import SOURCES
    from panoptes.sources.base import Context, SearchOptions, current_run
    cfg = Config.load()
    opts = SearchOptions(depth=0, scope="quick", verify=False)
    out: list[Health] = []
    gate = asyncio.Semaphore(parallel)

    async def one(s, ctx) -> Health:
        kind, target = OWN_PROBES.get(s.name) or next(((k, PROBES[k]) for k in s.kinds if k in PROBES), (None, None))
        if kind is None:
            return Health(s.name, ",".join(s.kinds), "skipped", note="no public test target for this kind")
        ok, why = s.available(cfg)
        if not ok:
            return Health(s.name, kind, "not set up", note=why)
        if s.name in HEAVY and not everything:
            return Health(s.name, kind, "skipped", note="checks thousands of sites: run with --all")
        async with gate:
            t0, n = time.monotonic(), 0
            try:
                async def run():
                    nonlocal n
                    async for _ in s.search(Entity(kind, target), ctx):
                        n += 1
                token = current_run.set((s.name, target))
                await asyncio.wait_for(run(), limit)
                current_run.reset(token)
                h = Health(s.name, kind, "working" if n else "empty", n,
                           note="" if n or s.stage == "primary" else
                           "works on what other sources found, so a test on its own may find nothing")
                if not n and (refused := ctx.turned_away.get((s.name, target))):
                    h.status, h.note = "busy", f"{', '.join(sorted(refused))} answered 'too many requests': try later"
            except asyncio.TimeoutError:
                h = Health(s.name, kind, "slow" if n else "failed", n, note=f"no answer within {int(limit)}s")
            except Exception as exc:          # a broken source is exactly what this reports
                h = Health(s.name, kind, "failed", n, note=f"{type(exc).__name__}: {str(exc)[:120]}")
            h.seconds = round(time.monotonic() - t0, 1)
        if progress:
            progress(h)
        return h

    async with make_client(cfg, opts) as client:
        from panoptes.knowledge import Knowledge
        from panoptes.models import Report
        ctx = Context(client, cfg, opts, Events())
        ctx.report, ctx.knowledge = Report(targets=[]), Knowledge()      # as in a real search, minus the history
        chosen = [s for s in SOURCES if names is None or s.name in names]
        out = list(await asyncio.gather(*(one(s, ctx) for s in chosen)))
        if any(s.name == "white-pages" for s in chosen):
            out += await directories(ctx, limit, gate)
    order = {"failed": 0, "slow": 1, "empty": 2, "busy": 3, "not set up": 4, "working": 5, "skipped": 6}
    return sorted(out, key=lambda h: (order.get(h.status, 9), h.source))
