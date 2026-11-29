"""More places to look.

fediverse   The same handle on the biggest Mastodon servers (each is a separate site: a handle on one says nothing
            about the others), with display name, bio, links, join date and follower counts.
proton      Whether an email address is a Proton Mail account (Proton publishes every account's public key), and
            when that key - so the account - was created.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import html as htmlmod
import re

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source

INSTANCES = ["mastodon.social", "mastodon.online", "mstdn.social", "mas.to", "mastodon.world", "hachyderm.io",
             "techhub.social", "universeodon.com", "mastodon.art", "social.vivaldi.net", "mstdn.party",
             "mastodon.scot", "toot.community", "c.im", "mastodon.uno", "piaille.fr", "troet.cafe", "mastodon.nl"]


class FediverseSource(Source):
    name = "fediverse"
    kinds = ("username",)
    description = (f"The handle on {len(INSTANCES)} of the biggest Mastodon servers: display name, bio, links, "
                   "join date, followers")

    async def search(self, entity: Entity, ctx: Context):
        u = entity.value
        if not re.fullmatch(r"[A-Za-z0-9_]{1,30}", u):
            return
        results = await asyncio.gather(*(self._lookup(inst, u, ctx) for inst in INSTANCES), return_exceptions=True)
        from panoptes.sources.platforms import _link_pivots
        for inst, a in zip(INSTANCES, results):
            if not isinstance(a, dict) or (a.get("username") or "").lower() != u.lower():
                continue
            url = a.get("url") or f"https://{inst}/@{u}"
            note = htmlmod.unescape(re.sub(r"<[^>]+>", " ", a.get("note") or "")).strip()
            fields = [f"{x.get('name')}: {htmlmod.unescape(re.sub(r'<[^>]+>', '', x.get('value') or ''))}"
                      for x in a.get("fields") or [] if x.get("name")]
            empty = not (a.get("display_name") or note or a.get("statuses_count"))
            data = {"handle": u, "instance": inst, "display_name": a.get("display_name") or None,
                    "created": (a.get("created_at") or "")[:10], "followers": a.get("followers_count"),
                    "posts": a.get("statuses_count"), "bio": note[:500] or None, "avatar": a.get("avatar")}
            yield Finding(category="account", title=f"Mastodon ({inst})", value=url, url=url, source=self.name,
                          target=entity, confidence=0.6 if empty else 0.75,
                          data={k: v for k, v in data.items() if v not in (None, "", 0)},
                          pivots=_link_pivots(" ".join([note] + fields), u))
            for fld in fields[:6]:
                yield Finding(category="profile", title=f"Mastodon ({inst}) profile field", value=fld[:300], url=url,
                              source=self.name, target=entity, confidence=0.7,
                              pivots=_link_pivots(fld, u))

    async def _lookup(self, inst: str, u: str, ctx: Context):
        try:
            r = await ctx.get(f"https://{inst}/api/v1/accounts/lookup", params={"acct": u}, headers=API_HEADERS,
                              timeout=15)
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None


class ProtonSource(Source):
    name = "proton"
    kinds = ("email",)
    description = "Whether the address is a Proton Mail account, and when it was created (from its public key)"

    async def search(self, entity: Entity, ctx: Context):
        try:
            r = await ctx.get("https://api.protonmail.ch/pks/lookup", params={"op": "index", "search": entity.value},
                              headers=API_HEADERS, timeout=20)
        except httpx.HTTPError:
            return
        if r.status_code != 200 or "pub:" not in r.text:
            return
        stamps = [int(m) for m in re.findall(r"^pub:[^:]*:\d+:\d+:(\d+):", r.text, re.M) if m.isdigit()]
        created = dt.datetime.fromtimestamp(min(stamps), dt.timezone.utc).date().isoformat() if stamps else None
        yield Finding(category="account", title="Proton Mail", value=f"{entity.value} is a Proton Mail account",
                      url="https://proton.me/mail", source=self.name, target=entity, confidence=0.95,
                      data={"created": created, "keys": len(stamps),
                            "note": "Proton publishes each account's public key; its date is when the account (or "
                                    "that key) was created"})
        if created:
            yield Finding(category="profile", title="Proton Mail account created", value=created, source=self.name,
                          target=entity, confidence=0.9)
