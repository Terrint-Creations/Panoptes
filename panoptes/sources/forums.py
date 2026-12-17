"""Where a handle or an address shows up in public communities.

`forum-profiles`: the big Discourse forums (programming languages, AI, home automation, hardware, design). They all
answer the same public profile address, and people fill in their town, employer and website there.

`email-traces`: places that publish the address itself next to who it belongs to - research papers, package
registries, bug trackers, internet standards and Hacker News."""
from __future__ import annotations

import asyncio
import re
from collections import Counter
from urllib.parse import quote

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source
from panoptes.sources.community import _same, _text
from panoptes.sources.interests import website
from panoptes.sources.profiles import _Out
from panoptes.sources.works import _fold, _Named

FORUMS = {
    "Discourse Meta": "meta.discourse.org", "Python": "discuss.python.org", "Rust": "users.rust-lang.org",
    "Rust internals": "internals.rust-lang.org", "OpenAI": "community.openai.com", "Obsidian": "forum.obsidian.md",
    "Home Assistant": "community.home-assistant.io", "Ubuntu": "discourse.ubuntu.com", "Docker": "forums.docker.com",
    "Hugging Face forum": "discuss.huggingface.co", "NixOS": "discourse.nixos.org", "Julia": "discourse.julialang.org",
    "Elixir": "elixirforum.com", "Kotlin": "discuss.kotlinlang.org", "Arduino": "forum.arduino.cc",
    "Let's Encrypt": "community.letsencrypt.org", "GNOME": "discourse.gnome.org", "PyTorch": "discuss.pytorch.org",
    "GitLab forum": "forum.gitlab.com", "Framework laptops": "community.frame.work", "Fly.io": "community.fly.io",
    "Ethereum Magicians": "ethereum-magicians.org", "Ethereum Research": "ethresear.ch",
    "Mozilla": "discourse.mozilla.org", "freeCodeCamp": "forum.freecodecamp.org", "Grafana": "community.grafana.com",
    "Blender Artists": "blenderartists.org", "Babylon.js": "forum.babylonjs.com", "three.js": "discourse.threejs.org",
    "Cursor": "forum.cursor.com", "UiPath": "forum.uipath.com", "Elastic": "discuss.elastic.co",
    "Postman": "community.postman.com", "Signal": "community.signalusers.org", "EVE Online": "forums.eveonline.com",
    "Google AI": "discuss.ai.google.dev",
}


def _fits(name: str, address: str) -> bool:
    """'Edvard I Moser' fits edvard.moser@...; 'May-Britt Moser' doesn't when the mailbox says another first name."""
    box = re.sub(r"[^a-z]+", " ", _fold(address.split("@")[0])).split()
    parts = _fold(name).split()
    if len(parts) < 2 or not box:
        return False
    first, last = parts[0], parts[-1]
    joined = "".join(box)
    if len(box) > 1 and last in box:
        rest = [b for b in box if b != last]
        return all(any(p.startswith(b) or b.startswith(p) for p in parts[:-1]) for b in rest)
    return joined in (last, first, first + last, last + first, first[0] + last, last + first[0], first + last[0])


class ForumProfilesSource(Source):
    name = "forum-profiles"
    kinds = ("username",)
    description = (f"{len(FORUMS)} large Discourse forums by handle (Python, Rust, OpenAI, Home Assistant, Arduino, Ubuntu, "
                   "Docker, Blender Artists, freeCodeCamp...): name, town, website, job title and when they joined")

    async def search(self, entity: Entity, ctx: Context):
        u = entity.value.strip().lstrip("@")
        if not re.fullmatch(r"[\w.\-]{2,60}", u):
            return
        jobs = [self._one(site, host, u, entity, ctx) for site, host in FORUMS.items()]
        for fut in asyncio.as_completed(jobs):
            for f in await fut:
                yield f

    async def _one(self, site: str, host: str, u: str, entity: Entity, ctx: Context) -> list[Finding]:
        try:
            r = await ctx.get(f"https://{host}/u/{quote(u)}.json", headers=API_HEADERS, timeout=20)
            d = (r.json() if r.status_code == 200 else {}).get("user") or {}
        except (httpx.HTTPError, ValueError, AttributeError):
            return []
        if not _same(d.get("username"), u):
            return []
        o = _Out(self.name, entity, f"{site} forum" if "forum" not in site else site, f"https://{host}/u/{d['username']}")
        o.account(created=(d.get("created_at") or "")[:10], last_active=(d.get("last_seen_at") or "")[:10],
                  posts=d.get("post_count"))
        if not _same(d.get("name"), u):
            o.name(d.get("name"))
        o.location(d.get("location"))
        o.bio(_text(d.get("bio_cooked") or d.get("bio_raw") or ""))
        o.field("title", d.get("title"), conf=0.85)
        website(o, d.get("website"))
        if d.get("avatar_template") and "letter_avatar" not in d["avatar_template"]:
            pic = d["avatar_template"].replace("{size}", "240")
            o.avatar(pic if pic.startswith("http") else f"https://{host}{pic}")
        return o.items


class EmailTracesSource(_Named):
    name = "email-traces"
    kinds = ("email",)
    description = ("Where an email address is printed in public: research papers with the author and workplace (Europe PMC), "
                   "npm packages, Debian packages, Red Hat and KDE bug reports, internet standards (IETF) "
                   "and Hacker News posts")

    def _f(self, e, cat, title, value, url, conf, pivots=(), **data):
        data.setdefault("note", "shows this address")
        return super()._f(e, cat, title, value, url, conf, pivots, **data)

    def _owner(self, e, site, name, url, conf=0.85) -> list[Finding]:
        name = " ".join((name or "").split())
        if len(name.split()) < 2 or "@" in name:
            return []
        return [self._f(e, "profile", f"{site} name", name, url, conf, [Entity("name", name)])]

    async def _on_papers(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "https://www.ebi.ac.uk/europepmc/webservices/rest/search", params={
            "query": f'"{e.value}"', "format": "json", "resultType": "core", "pageSize": "25"})
        out, named = [], set()
        for p in (d.get("resultList") or {}).get("result") or []:
            url = f"https://europepmc.org/article/{p.get('source')}/{p.get('id')}"
            out.append(self._f(e, "record", "Research paper showing this address", p.get("title") or "", url, 0.75,
                               authors=p.get("authorString"), year=p.get("pubYear"), doi=p.get("doi"),
                               journal=((p.get("journalInfo") or {}).get("journal") or {}).get("title")))
            rows = []
            for a in (p.get("authorList") or {}).get("author") or []:
                for w in (a.get("authorAffiliationDetailsList") or {}).get("authorAffiliation") or []:
                    place = w.get("affiliation") or ""
                    if e.value.lower() in place.lower():
                        rows.append((f"{a.get('firstName') or ''} {a.get('lastName') or ''}".strip(), place))
            # one line can carry the addresses of several authors: then the mailbox itself says whose it is
            mine = [x for x in rows if _fits(x[0], e.value)] or (rows if len({n for n, _ in rows}) == 1 else [])
            for name, place in mine:
                if name in named:
                    continue
                named.add(name)
                out += self._owner(e, "Research paper", name, url, 0.8)
                work = re.sub(r"[;,.\s]*(Electronic address:)?\s*\S+@\S+", "", place).strip()
                out.append(self._f(e, "profile", "Research paper affiliation", work, url, 0.8, person=name,
                                   year=p.get("pubYear")))
            if rows and not mine:
                out[-1].data["one_of_these_authors"] = [n for n, _ in rows]
        if (d.get("hitCount") or 0) > 25:
            out.append(self._f(e, "lead", "All papers showing this address", f"{d['hitCount']} papers",
                               f"https://europepmc.org/search?query={quote(chr(34) + e.value + chr(34))}", 0.6))
        return out

    async def _on_npm(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "https://registry.npmjs.org/-/v1/search", params={"text": e.value, "size": "50"})
        out, seen = [], set()
        for x in d.get("objects") or []:
            p = x.get("package") or {}
            for m in [p.get("publisher") or {}] + (p.get("maintainers") or []):
                if (m.get("email") or "").lower() != e.value.lower():
                    continue
                if m.get("username") and m["username"] not in seen:
                    seen.add(m["username"])
                    url = f"https://www.npmjs.com/~{m['username']}"
                    out.append(self._f(e, "account", "npm account", url, url, 0.95, [Entity("username", m["username"])],
                                       username=m["username"], note="the registry lists this address for the account"))
                out.append(self._f(e, "record", "npm package", f"{p.get('name')}: {p.get('description') or ''}",
                                   f"https://www.npmjs.com/package/{p.get('name')}", 0.9))
                break
        return out

    async def _on_debian(self, e: Entity, ctx) -> list[Finding]:
        url = f"https://qa.debian.org/developer.php?login={quote(e.value)}"
        r = await ctx.get(url, headers=API_HEADERS, timeout=25)
        m = re.search(r"<title>DDPO:\s*(.*?)\s*--", r.text) if r.status_code == 200 else None
        name = _text(m.group(1)) if m else ""
        packages = list(dict.fromkeys(re.findall(r'href="https?://tracker\.debian\.org/(?:pkg/)?([a-z0-9.+\-]+)"', r.text))) if m else []
        if not packages:                     # the page exists for any address; only packages show it is a maintainer's
            return []
        return [self._f(e, "account", "Debian maintainer", url, url, 0.9, display_name=name, packages=packages[:40])] + \
            self._owner(e, "Debian", name, url, 0.9)

    async def _on_ietf(self, e: Entity, ctx) -> list[Finding]:
        base = "https://datatracker.ietf.org"
        d = await self._json(ctx, f"{base}/api/v1/person/email/", params={"address": e.value, "format": "json"})
        out = []
        for row in d.get("objects") or []:
            p = await self._json(ctx, base + row["person"], params={"format": "json"}) if row.get("person") else {}
            url = f"{base}/person/{quote(e.value)}"
            out.append(self._f(e, "account", "IETF (internet standards)", url, url, 0.9, display_name=p.get("name"),
                               seen_in=row.get("origin")))
            out += self._owner(e, "IETF", p.get("name"), url, 0.9)
            if p.get("biography"):
                out.append(self._f(e, "profile", "IETF biography", _text(p["biography"]), url, 0.9))
        return out

    async def _bugs(self, e, ctx, site, base) -> list[Finding]:
        d = await self._json(ctx, f"{base}/rest/bug", params={
            "creator": e.value, "limit": "20", "include_fields": "id,summary,creation_time,creator_detail"})
        rows, out = d.get("bugs") or [], []
        for b in rows:
            out.append(self._f(e, "record", f"Bug report by this address ({site})", b.get("summary") or f"bug {b.get('id')}",
                               f"{base}/show_bug.cgi?id={b.get('id')}", 0.85, date=(b.get("creation_time") or "")[:10]))
        if rows:
            out += self._owner(e, site, (rows[0].get("creator_detail") or {}).get("real_name"), out[0].url)
        return out

    async def _on_redhat(self, e, ctx):
        return await self._bugs(e, ctx, "Red Hat Bugzilla", "https://bugzilla.redhat.com")

    async def _on_kde(self, e, ctx):
        return await self._bugs(e, ctx, "KDE bug tracker", "https://bugs.kde.org")

    async def _on_hackernews(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "https://hn.algolia.com/api/v1/search", params={
            "query": f'"{e.value}"', "typoTolerance": "false", "advancedSyntax": "true", "hitsPerPage": "30"})
        out = []
        for h in d.get("hits") or []:
            said = _text(h.get("comment_text") or h.get("story_text") or h.get("title") or "")
            at = said.lower().find(e.value.lower())
            if at < 0:
                continue
            out.append(self._f(e, "web", "Hacker News post showing this address", said[max(0, at - 160):at + 200],
                               f"https://news.ycombinator.com/item?id={h.get('objectID')}", 0.7, author=h.get("author"),
                               date=(h.get("created_at") or "")[:10], note=f"posted by {h.get('author')}, who may be "
                               "the owner of the address or somebody quoting it"))
        # somebody who keeps giving out an address as their own is its owner; one post could be a quote
        authors = Counter(f.data.get("author") for f in out)
        for author, n in authors.most_common(1):
            if author and n >= 3 and n > len(out) / 2:
                url = f"https://news.ycombinator.com/user?id={author}"
                out.append(self._f(e, "account", "Hacker News (gives out this address)", url, url, 0.75,
                                   [Entity("username", author)], username=author, posts_with_address=n))
        return out
