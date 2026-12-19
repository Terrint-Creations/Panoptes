"""Breach exposure, merged across Have I Been Pwned, XposedOrNot and LeakCheck.

Every provider's breach names are normalised to one canonical label, so a breach
reported by two providers shows up once with both as sources.
"""
from __future__ import annotations

import re
from urllib.parse import quote

import httpx

from panoptes.breachintel import canonical, catalogue, ready, stealer_summary
from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source


def _breach(entity: Entity, name: str, source: str, conf: float, **data) -> Finding:
    """A breach, under the name the catalogue knows it by - so three providers' spellings are one finding."""
    entry = catalogue().lookup(name, data.get("date"), data.get("domain"))
    if entry:
        data["catalogue"] = entry["name"]
    return Finding(category="breach", title="Data breach", value=entry["title"] if entry else canonical(name),
                   source=source, target=entity, confidence=conf,
                   data={k: v for k, v in data.items() if v not in (None, "", [])})


class HIBPSource(Source):
    name = "hibp"
    kinds = ("email",)
    description = "Have I Been Pwned breach exposure (needs hibp_api_key)"
    requires = ("hibp_api_key",)

    async def search(self, entity: Entity, ctx: Context):
        headers = {"hibp-api-key": ctx.config.get("hibp_api_key"), "user-agent": "panoptes-osint"}
        try:
            r = await ctx.get(f"https://haveibeenpwned.com/api/v3/breachedaccount/{quote(entity.value)}",
                              headers=headers, params={"truncateResponse": "false"})
        except httpx.HTTPError as exc:
            ctx.log(f"hibp: {exc.__class__.__name__}", "warning")
            return
        if r.status_code == 401:
            ctx.log("hibp: API key rejected", "error")
            return
        if r.status_code not in (200, 404):
            return
        ctx.shared.setdefault("hibp-checked", set()).add(entity.value.lower())
        await ready(ctx)
        for b in (r.json() if r.status_code == 200 else []):
            yield _breach(entity, b.get("Name", ""), self.name, 0.97, date=b.get("BreachDate"), domain=b.get("Domain"),
                          exposed=b.get("DataClasses"), accounts=b.get("PwnCount"))
        try:      # pastes (Pastebin and similar) that published this address
            r = await ctx.get(f"https://haveibeenpwned.com/api/v3/pasteaccount/{quote(entity.value)}", headers=headers)
            pastes = r.json() if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            pastes = []
        for p in pastes or []:
            pid, site = p.get("Id"), p.get("Source") or "paste"
            url = f"https://pastebin.com/{pid}" if site.lower() == "pastebin" and pid else None
            yield Finding(category="breach", title="Published in a paste", value=f"{site}: {p.get('Title') or pid}",
                          source=self.name, target=entity, confidence=0.95, url=url,
                          data={"date": (p.get("Date") or "")[:10], "emails_in_paste": p.get("EmailCount")})


class XposedOrNotSource(Source):
    name = "xposedornot"
    kinds = ("email",)
    description = "XposedOrNot free breach database: breach names, dates and exposed data types"

    async def search(self, entity: Entity, ctx: Context):
        try:
            r = await ctx.get("https://api.xposedornot.com/v1/breach-analytics", params={"email": entity.value},
                              headers=API_HEADERS)
            if r.status_code == 404:             # checked, and in none of their breaches
                ctx.shared.setdefault("xon-checked", set()).add(entity.value.lower())
            if r.status_code != 200:
                return
            d = r.json()
        except (httpx.HTTPError, ValueError):
            return
        ctx.shared.setdefault("xon-checked", set()).add(entity.value.lower())
        await ready(ctx)
        details = ((d.get("ExposedBreaches") or {}).get("breaches_details")) or []
        for b in details:
            yield _breach(entity, b.get("breach", ""), self.name, 0.9, date=b.get("xposed_date"),
                          domain=b.get("domain"), exposed=(b.get("xposed_data") or "").split(";"),
                          accounts=b.get("xposed_records"), password_risk=b.get("password_risk"),
                          reference=b.get("references"), industry=b.get("industry"))
        risk = (d.get("BreachMetrics") or {}).get("risk") or []
        if risk and isinstance(risk[0], dict) and risk[0].get("risk_label"):
            yield Finding(category="breach", title="Exposure risk (XposedOrNot)",
                          value=f"{risk[0]['risk_label']} (score {risk[0].get('risk_score')})", source=self.name,
                          target=entity, confidence=0.8)


class InfostealerSource(Source):
    name = "hudsonrock"
    kinds = ("email", "username", "domain", "ip")
    description = ("Hudson Rock Cavalier: computers infected by info-stealer malware that held this email/username or "
                   "used this IP address, and how many of a domain's employees and users were infected")

    async def search(self, entity: Entity, ctx: Context):
        if entity.kind == "domain":
            async for f in self._domain(entity, ctx):
                yield f
            return
        kind = entity.kind
        try:
            r = await ctx.get(f"https://cavalier.hudsonrock.com/api/json/v2/osint-tools/search-by-{kind}",
                              params={kind: entity.value}, headers=API_HEADERS)
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        conf = 0.9 if kind == "email" else 0.6         # an IP address changes hands as a username does
        for s in d.get("stealers") or []:
            when = (s.get("date_compromised") or "")[:10]
            yield Finding(category="breach", title="Infostealer infection",
                          value=f"{when} - {s.get('operating_system') or 'unknown OS'}"
                                + (f" ({s.get('stealer_family')})" if s.get("stealer_family") else ""),
                          source=self.name, target=entity, confidence=conf,
                          url="https://www.hudsonrock.com/free-tools",
                          data={k: s.get(k) for k in ("computer_name", "malware_path", "antiviruses", "top_logins",
                                                       "total_user_services", "total_corporate_services") if s.get(k)}
                               | {"severity": "high", "date": when, "summary": stealer_summary(s)})


async def _hudson_domain(self, entity: Entity, ctx: Context):
    try:
        r = await ctx.get("https://cavalier.hudsonrock.com/api/json/v2/osint-tools/search-by-domain",
                          params={"domain": entity.value}, headers=API_HEADERS)
        d = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError):
        return
    from panoptes.sources.exposure import hudson_domain
    f = hudson_domain(entity, d, self.name)
    if f:
        yield f

InfostealerSource._domain = _hudson_domain


class CombSource(Source):
    """The 'Compilation of Many Breaches' - only reports that credentials exist. Passwords are never read out."""

    name = "comb"
    kinds = ("email",)
    description = "Checks the COMB credential compilation for this exact email (count only - passwords are not stored)"

    async def search(self, entity: Entity, ctx: Context):
        email = entity.value.lower()
        try:
            r = await ctx.get("https://api.proxynova.com/comb", params={"query": email, "start": 0, "limit": 50},
                              headers=API_HEADERS)
            lines = r.json().get("lines", []) if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return
        exact = sum(1 for line in lines if line.split(":", 1)[0].strip().lower() == email)
        if exact:
            yield Finding(category="breach", title="Data breach", value="COMB (Compilation of Many Breaches)",
                          source=self.name, target=entity, confidence=0.85,
                          data={"credential_pairs": exact, "leaked_fields": ["email", "password"],
                                "note": "passwords withheld by Panoptes"})


class LeakCheckSource(Source):
    name = "leakcheck"
    kinds = ("email", "username", "phone")
    description = "LeakCheck public API: which leaks contain the email, username or phone number and what fields leaked"

    async def search(self, entity: Entity, ctx: Context):
        value = re.sub(r"\D", "", entity.value) if entity.kind == "phone" else entity.value
        if entity.kind == "phone" and len(value) < 10:
            return                     # without the country code it is several people's number
        try:
            r = await ctx.get("https://leakcheck.io/api/public", params={"check": value}, headers=API_HEADERS)
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        if not d.get("success") or not d.get("found"):
            return
        conf = {"email": 0.85, "phone": 0.75}.get(entity.kind, 0.6)   # usernames collide between people
        await ready(ctx)
        fields = sorted(d.get("fields") or [])
        leaks = d.get("sources") or []
        for src in leaks:
            yield _breach(entity, src.get("name", ""), self.name, conf, date=src.get("date"), provider_fields=fields)
        if fields:
            yield Finding(category="breach", title="Leaked data types", value=", ".join(fields),
                          source=self.name, target=entity, confidence=conf,
                          data={"total_records": d.get("found"),
                                "summary": f"every kind of data in the {len(leaks)} leak(s) LeakCheck lists, taken "
                                           "together; it doesn't say which leak held which"})


class LeakLookupSource(Source):
    """Leak-Lookup's free key answers with the names of the breaches; nothing of the records is kept."""

    name = "leak-lookup"
    kinds = ("email", "username", "phone", "ip", "domain")
    description = "Leak-Lookup: which of its several thousand breaches hold this email, username, phone, IP address or domain"
    requires = ("leaklookup_api_key",)
    TYPES = {"email": "email_address", "username": "username", "phone": "phone", "ip": "ipaddress", "domain": "domain"}

    async def search(self, entity: Entity, ctx: Context):
        value = re.sub(r"\D", "", entity.value) if entity.kind == "phone" else entity.value
        try:
            r = await ctx.post("https://leak-lookup.com/api/search", headers=API_HEADERS, timeout=40, data={
                "key": ctx.config.get("leaklookup_api_key"), "type": self.TYPES[entity.kind], "query": value})
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        if str(d.get("error")).lower() == "true":
            if "KEY" in str(d.get("message")).upper():
                ctx.log("leak-lookup: API key rejected", "error")
            return
        found = d.get("message")
        await ready(ctx)
        for name, rows in (found.items() if isinstance(found, dict) else []):
            fields = sorted({k for x in rows or [] if isinstance(x, dict) for k in x})
            yield _breach(entity, re.sub(r"\.(sql|txt|csv)$", "", name), self.name, {"email": 0.85, "phone": 0.75}.get(entity.kind, 0.6),
                          provider_fields=fields)


class BreachDirectorySource(Source):
    name = "breachdirectory"
    kinds = ("email", "username", "phone")
    description = "BreachDirectory: breaches holding this email, username or phone number (passwords never read)"
    requires = ("breachdirectory_api_key",)

    async def search(self, entity: Entity, ctx: Context):
        value = re.sub(r"\D", "", entity.value) if entity.kind == "phone" else entity.value
        host = "breachdirectory.p.rapidapi.com"
        try:
            r = await ctx.get(f"https://{host}/", params={"func": "auto", "term": value}, timeout=40, headers={
                **API_HEADERS, "X-RapidAPI-Key": ctx.config.get("breachdirectory_api_key"), "X-RapidAPI-Host": host})
            if r.status_code in (401, 403):
                ctx.log("breachdirectory: API key rejected", "error")
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        await ready(ctx)
        counts: dict[str, int] = {}
        for row in d.get("result") or []:
            for s in (row.get("sources") if isinstance(row.get("sources"), list) else [row.get("sources")]) if isinstance(row, dict) else []:
                if s:
                    counts[str(s)] = counts.get(str(s), 0) + 1
        for name, n in counts.items():
            yield _breach(entity, name, self.name, {"email": 0.85, "phone": 0.75}.get(entity.kind, 0.6), records=n)


class CombNameSource(Source):
    """Somebody known only by name often has the name as an address: leaked addresses whose user part is the whole name
    are where a search from a name alone finds its first email. Only addresses are read, never what stands beside them."""

    name = "comb-names"
    kinds = ("name",)
    description = "Email addresses in breach compilations made of this person's full name (passwords never read)"

    async def search(self, entity: Entity, ctx: Context):
        from panoptes.names import middle_patronymic, plain, respelled
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        words = [re.sub(r"[^a-z]", "", w) for w in plain(respelled(entity.value)).split()]
        words = [w for w in words if w]
        if len(words) < 2 or len(words[0]) < 2 or len(words[-1]) < 3:
            return
        pairs = [(words[0], words[-1])]
        mid = middle_patronymic(respelled(entity.value))
        if mid:
            pairs.append((words[0], plain(mid)))
        asked = list(dict.fromkeys(f"{a}{sep}{b}" for a, b in pairs for sep in (".", "", "_")))
        asked += [f"{b}.{a}" for a, b in pairs[:1]]
        found: dict[str, str] = {}
        for q in asked:
            try:
                r = await ctx.get("https://api.proxynova.com/comb", params={"query": q + "@", "start": 0, "limit": 100},
                                  headers=API_HEADERS, timeout=30)
                lines = r.json().get("lines", []) if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                continue
            for line in lines:
                email = line.split(":", 1)[0].strip().lower()
                if email.count("@") == 1 and re.fullmatch(re.escape(q) + r"\d{0,4}", email.split("@")[0]):
                    found.setdefault(email, q)
        crowd = len(found)
        cc = (ctx.knowledge.country_code() if ctx.knowledge else None) or ""
        for email, q in sorted(found.items()):
            home = cc and email.endswith("." + cc.lower())
            conf = 0.5 if crowd <= 2 else 0.4 if crowd <= 8 else 0.25
            yield Finding(category="email", title="Email made of this name (leak)", value=email, source=self.name, target=entity,
                          confidence=min(0.6, conf + (0.1 if home else 0)), pivots=[Entity("email", email)] if crowd <= 3 else [],
                          data={"leak": "COMB", "addresses_with_this_name": crowd, "note": "name match - passwords withheld by Panoptes",
                                "how": f"the leaked address's user part is '{q}'"})
