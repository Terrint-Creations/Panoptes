"""Leak databases that return the leaked *records*, not just breach names: DeHashed, Snusbase, LeakCheck Pro and
Intelligence X (each with its own key), plus COMB lookups by username.

A record ties identifiers together - the email next to a username, a real name, a phone number, an address, an
IP - which is often the only place those links exist. Every field becomes a finding with the breach as its
evidence, and identifiers become pivots. Passwords and hashes are never shown or stored: Panoptes only notes that
one leaked.

Records found by a username, name or phone (rather than an exact email) can belong to someone else who used the
same value, so they start at low trust.
"""
from __future__ import annotations

import asyncio
import re

import httpx

from panoptes.breachintel import canonical, catalogue, ready
from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source

# record field -> (finding title, category, pivot kind)
FIELDS = {
    "email": ("Leaked email", "email", "email"),
    "username": ("Leaked username", "profile", "username"),
    "name": ("Leaked name", "profile", "name"), "full_name": ("Leaked name", "profile", "name"),
    "first_name": ("Leaked first name", "profile", None), "last_name": ("Leaked last name", "profile", None),
    "phone": ("Leaked phone", "phone", "phone"), "address": ("Leaked address", "location", None),
    "city": ("Leaked city", "location", None), "country": ("Leaked country", "location", None),
    "zip": ("Leaked postcode", "location", None), "dob": ("Leaked date of birth", "profile", None),
    "birthdate": ("Leaked date of birth", "profile", None), "gender": ("Leaked gender", "profile", None),
    "ip_address": ("Leaked IP address", "network", "ip"), "lastip": ("Leaked IP address", "network", "ip"),
    "ip": ("Leaked IP address", "network", "ip"), "regip": ("Leaked IP address", "network", "ip"),
    "company": ("Leaked employer", "company", None), "social": ("Leaked social handle", "profile", None),
    "domain": ("Leaked website", "profile", None),
}
SECRET = re.compile(r"pass|hash|salt|secret|token|ssn|card|cvv|security_answer", re.I)
QUERY_TRUST = {"email": 0.85, "phone": 0.6, "username": 0.5, "name": 0.4, "ip": 0.5, "domain": 0.5}


def _values(v) -> list[str]:
    if v is None:
        return []
    items = v if isinstance(v, list) else [v]
    return [str(x).strip() for x in items if str(x).strip() and str(x).strip().lower() not in ("null", "none", "0")]


def record_findings(source: str, entity: Entity, db: str, record: dict, date: str | None = None) -> list[Finding]:
    """One leaked record -> a breach finding plus one finding per personal field (never secrets)."""
    trust = QUERY_TRUST.get(entity.kind, 0.5)
    entry = catalogue().lookup(db, date) if db else None
    label = entry["title"] if entry else canonical(db or "unknown leak")
    secrets = sorted({k for k, v in record.items() if SECRET.search(k) and _values(v)})
    leaked = [k for k in record if _values(record[k]) and (k.lower() in FIELDS or k in secrets)]
    out = [Finding(category="breach", title="Data breach", value=label, source=source, target=entity,
                   confidence=trust, data={k: v for k, v in {"date": date, "secrets_leaked": secrets,
                                                             "catalogue": entry["name"] if entry else None,
                                                             "leaked_fields": leaked,
                                                             "note": "passwords/hashes withheld by Panoptes" if secrets else None,
                                                             "severity": "high" if secrets else None}.items() if v})]
    own = entity.value.lower()
    for key, raw in record.items():
        spec = FIELDS.get(key.lower())
        if not spec or SECRET.search(key):
            continue
        title, cat, pivot = spec
        for value in _values(raw)[:3]:
            if value.lower() == own or len(value) > 300:
                continue
            piv = []
            if pivot == "email" and "@" in value:
                piv = [Entity("email", value.lower())]
            elif pivot == "username" and re.fullmatch(r"[\w.\-]{3,40}", value):
                piv = [Entity("username", value)]
            elif pivot == "phone" and len(re.sub(r"\D", "", value)) >= 7:
                piv = [Entity("phone", value)]
            elif pivot == "ip" and re.fullmatch(r"[\d.]{7,15}|[0-9a-f:]{6,39}", value, re.I):
                piv = [Entity("ip", value)]
            elif pivot == "name" and len(value.split()) >= 2:
                piv = [Entity("name", value)]
            out.append(Finding(category=cat, title=title, value=value, source=source, target=entity, confidence=trust,
                               pivots=piv, data={"leak": label, **({"date": date} if date else {})}))
    return out


def _cap(findings: list[Finding], limit: int = 400) -> list[Finding]:
    return findings[:limit]


class DeHashedSource(Source):
    name = "dehashed"
    kinds = ("email", "username", "phone", "name", "ip", "domain")
    requires = ("dehashed_api_key",)
    description = ("DeHashed leaked records: the names, usernames, phones, addresses and IPs stored next to an email, "
                   "username, phone, name, IP or domain (passwords withheld)")
    FIELD = {"email": "email", "username": "username", "phone": "phone", "name": "name", "ip": "ip_address",
             "domain": "domain"}

    async def search(self, entity: Entity, ctx: Context):
        q = f'{self.FIELD[entity.kind]}:"{entity.value}"'
        try:
            r = await ctx.post("https://api.dehashed.com/v2/search", timeout=40,
                               json={"query": q, "page": 1, "size": 200, "de_dupe": True},
                               headers={"Dehashed-Api-Key": ctx.config.get("dehashed_api_key"), **API_HEADERS,
                                        "Content-Type": "application/json"})
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        if r.status_code in (401, 403):
            ctx.log("dehashed: API key rejected (or no credit left)", "warning")
        await ready(ctx)
        out = []
        for rec in d.get("entries") or []:
            out += record_findings(self.name, entity, rec.get("database_name") or "", rec)
        for f in _cap(out):
            yield f


class SnusbaseSource(Source):
    name = "snusbase"
    kinds = ("email", "username", "name", "ip", "domain")
    requires = ("snusbase_api_key",)
    description = "Snusbase leaked records by email, username, name, IP or domain (passwords withheld)"
    TYPE = {"email": "email", "username": "username", "name": "name", "ip": "lastip", "domain": "_domain"}

    async def search(self, entity: Entity, ctx: Context):
        try:
            r = await ctx.post("https://api.snusbase.com/data/search", timeout=40,
                               json={"terms": [entity.value], "types": [self.TYPE[entity.kind]], "wildcard": False},
                               headers={"Auth": ctx.config.get("snusbase_api_key"), "Content-Type": "application/json",
                                        **API_HEADERS})
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        await ready(ctx)
        out = []
        for db, rows in (d.get("results") or {}).items():
            for rec in rows or []:
                out += record_findings(self.name, entity, db, rec)
        for f in _cap(out):
            yield f


class LeakCheckProSource(Source):
    name = "leakcheck-pro"
    kinds = ("email", "username", "phone", "domain")
    requires = ("leakcheck_api_key",)
    description = "LeakCheck Pro: full leaked records (name, username, phone, address, IP, birth date) per breach"

    async def search(self, entity: Entity, ctx: Context):
        kind = {"email": "email", "username": "username", "phone": "phone", "domain": "domain"}[entity.kind]
        try:
            r = await ctx.get(f"https://leakcheck.io/api/v2/query/{entity.value}", params={"type": kind, "limit": 1000},
                              headers={"X-API-Key": ctx.config.get("leakcheck_api_key"), **API_HEADERS}, timeout=40)
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        await ready(ctx)
        out = []
        for rec in d.get("result") or []:
            src = rec.get("source") or {}
            rec = {k: v for k, v in rec.items() if k not in ("source", "fields")}
            out += record_findings(self.name, entity, src.get("name") or "", rec, src.get("breach_date"))
        for f in _cap(out):
            yield f


class IntelXSource(Source):
    name = "intelx"
    kinds = ("email", "username", "phone", "domain", "ip", "name")
    requires = ("intelx_api_key",)
    description = "Intelligence X: leaks, pastes and dark-web documents mentioning the target (free API key works)"

    async def search(self, entity: Entity, ctx: Context):
        key = ctx.config.get("intelx_api_key")
        base = (ctx.config.get("intelx_api_url") or "https://free.intelx.io").rstrip("/")
        headers = {"x-key": key, **API_HEADERS}
        try:
            r = await ctx.post(f"{base}/intelligent/search", headers=headers, timeout=30,
                               json={"term": entity.value, "maxresults": 60, "media": 0, "sort": 2, "terminate": []})
            sid = r.json().get("id") if r.status_code == 200 else None
            if not sid:
                if r.status_code in (401, 402, 403):
                    ctx.log("intelx: API key rejected or out of credit", "warning")
                return
            records = []
            for _ in range(8):
                await asyncio.sleep(1.5)
                r = await ctx.get(f"{base}/intelligent/search/result", params={"id": sid, "limit": 60}, headers=headers)
                d = r.json() if r.status_code == 200 else {}
                records += d.get("records") or []
                if d.get("status") in (1, 2):
                    break
        except (httpx.HTTPError, ValueError):
            return
        trust = QUERY_TRUST.get(entity.kind, 0.5)
        seen = set()
        for rec in records:
            name, bucket = rec.get("name") or "", rec.get("bucket") or ""
            if (name, bucket) in seen:
                continue
            seen.add((name, bucket))
            kind = "Paste" if "paste" in bucket else "Leak" if "leak" in bucket else "Dark-web page" if "darknet" in bucket \
                else "Document"
            yield Finding(category="breach" if kind == "Leak" else "darkweb" if kind == "Dark-web page" else "web",
                          title=f"{kind} mentioning the target (Intelligence X)", value=name[:200] or bucket,
                          source=self.name, target=entity, confidence=trust,
                          url=f"https://intelx.io/?did={rec.get('systemid')}" if rec.get("systemid") else None,
                          data={"bucket": bucket, "date": (rec.get("date") or "")[:10], "size": rec.get("size")})


class CombUsernameSource(Source):
    """Email addresses in the COMB compilation whose user part is this exact handle: jdoe42 -> jdoe42@...

    Finds addresses nobody listed - but a handle can be shared, so they start as low-trust leads. Only the
    addresses are read; the passwords next to them are never stored."""

    name = "comb-username"
    kinds = ("username",)
    description = "Email addresses in breach compilations that use this exact handle (passwords never read)"

    async def search(self, entity: Entity, ctx: Context):
        handle = entity.value.lower()
        if len(handle) < 4:
            return
        try:
            r = await ctx.get("https://api.proxynova.com/comb", params={"query": handle, "start": 0, "limit": 100},
                              headers=API_HEADERS, timeout=30)
            lines = r.json().get("lines", []) if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return
        emails = {}
        for line in lines:
            email = line.split(":", 1)[0].strip().lower()
            if "@" in email and email.split("@")[0] == handle:
                emails[email] = emails.get(email, 0) + 1
        crowd = len(emails)
        for email, n in sorted(emails.items()):
            yield Finding(category="email", title="Email using this handle (leak)", value=email, source=self.name,
                          target=entity, confidence=0.6 if crowd <= 3 else 0.45, pivots=[Entity("email", email)],
                          data={"leak": "COMB", "credential_pairs": n, "note": "passwords withheld by Panoptes",
                                "how": "the leaked address's user part is exactly this handle"})
