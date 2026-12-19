"""Breaches seen from the other side: of a site, of an organisation, and of the services the subject uses.

site-breaches       documented breaches of a domain or company - what was lost, when, how passwords were stored
exposure-inference  accounts found on services that were breached while the account could have existed
ransomware          organisations named on ransomware gangs' leak sites (the public index only, never the files)
"""
from __future__ import annotations

import re
from urllib.parse import quote

import httpx

from panoptes.breachintel import excluded_targets, fold, ready, when_text
from panoptes.models import Entity, Finding, _base_domain
from panoptes.sources.base import API_HEADERS, Context, Source

LEGAL = re.compile(r"(,?\s+(inc|llc|l\.l\.c|ltd|limited|gmbh|corp|corporation|plc|s\.a|sa|ag|bv|nv|srl|oy|ab|as|aps|"
                   r"ehf|hf|pty|co|company|holdings|group)\.?)+$", re.I)


def base_domain(host: str) -> str:
    return _base_domain((host or "").lower().split("://")[-1].split("/")[0].split(":")[0])


def strip_legal(name: str) -> str:
    return LEGAL.sub("", name.strip()).strip() or name


class SiteBreachSource(Source):
    name = "site-breaches"
    kinds = ("domain", "company")
    description = ("Documented breaches of this site or company (over 1,000 in the catalogue): what leaked, when, how "
                   "many accounts, how passwords were stored")

    async def search(self, entity: Entity, ctx: Context):
        cat = await ready(ctx)
        if entity.kind == "domain":
            hits = cat.at(base_domain(entity.value))
        else:
            plain = fold(strip_legal(entity.value))
            hits = [e for e in cat.entries if len(plain) >= 4 and fold(e["title"]) == plain and e.get("domain")]
        for e in hits:
            yield Finding(category="breach", title="Breach of this site", value=e["title"], source=self.name,
                          target=entity, confidence=0.95 if entity.kind == "domain" else 0.6, url=e.get("url"),
                          sources=set(e.get("in") or [self.name]),
                          data={k: v for k, v in {"date": e.get("date"), "domain": e.get("domain"),
                                "catalogue": e["name"], "accounts": e.get("records"), "reference": e.get("reference"),
                                "severity": "medium"}.items() if v})


class ExposureInferenceSource(Source):
    """Breach databases don't hold every leak, and a username can't be looked up in most of them. This says where the
    subject's data *may* also have leaked and what it would have been - always marked possible, never as found."""

    name = "exposure-inference"
    kinds = ("username", "email")
    stage = "late"
    description = ("Accounts found on services that were breached: where the subject's data may also have leaked and "
                   "what those breaches held (marked possible, never as a hit)")

    async def search(self, entity: Entity, ctx: Context):
        await ready(ctx)
        return
        yield

    async def finalize(self, ctx: Context, report) -> list[Finding]:
        cat = await ready(ctx)
        skip = excluded_targets(report)
        found = {f.data.get("catalogue") for f in report.findings.values()
                 if f.category == "breach" and f.title == "Data breach" and str(f.target) not in skip}
        checked = {"xposedornot": ctx.shared.get("xon-checked", set()), "hibp": ctx.shared.get("hibp-checked", set())}
        out: dict[tuple, Finding] = {}
        for f in list(report.findings.values()):
            if f.category != "account" or f.confidence < 0.75 or str(f.target) in skip or f.data.get("namesake") \
                    or f.data.get("conflicts_with") or f.target.kind not in ("username", "email"):
                continue
            made = str(f.data.get("created") or f.data.get("joined") or "")
            dated = made[:4].isdigit()
            for e in cat.at(base_domain(f.url or f.value)):
                key = (str(f.target), e["name"])
                if key in out or e["name"] in found or e.get("spam") or e.get("stealer") or not e.get("types"):
                    continue
                if f.target.kind == "email" and not e.get("sensitive") and \
                        any(f.target.value.lower() in checked.get(p, ()) for p in e.get("in", [])):
                    continue                    # that database was asked about this very address and said no
                if dated and e.get("date") and made[:7] > e["date"][:7]:
                    continue                    # the account didn't exist yet
                out[key] = Finding(
                    category="breach", title="Possible exposure", value=e["title"], source=self.name, target=f.target,
                    confidence=0.5 if dated or f.target.kind == "email" else 0.35, url=e.get("url"),
                    data={"date": e.get("date"), "domain": e.get("domain"), "catalogue": e["name"],
                          "accounts": e.get("records"), "account": f"an account ({f.title})",
                          "evidence": f.url or f.value,
                          "note": ("the account existed at the time of the breach" if dated else
                                   "not known whether the account existed at the time of the breach")})
        return sorted(out.values(), key=lambda f: (-f.confidence, -int(f.data.get("accounts") or 0)))[:40]


CLAIMS = {"customer data": r"(customer|client)s?['’]? (data|information|records|database|files)",
          "employee records": r"employee|personnel|\bHR\b|staff (data|records)|payroll",
          "passports and ID documents": r"passport|\bIDs? (card|scan|doc)|driver.?s? licen[cs]e|identity document",
          "social security numbers": r"\bSSNs?\b|social security",
          "financial documents": r"financ(ial|e) (data|doc|record|report|statement)|accounting|invoice|bank statement",
          "contracts and NDAs": r"contracts\b|\bNDAs?\b", "medical records": r"medical (data|record)|patient|\bPHI\b",
          "email archives": r"mailbox|\.pst\b|correspondence|email (archive|dump|message)s?", "source code": r"source code",
          "databases": r"\bSQL\b|databases?\b", "credentials": r"credential|passwords?\b",
          "engineering drawings": r"blueprint|\bCAD\b|schematic|technical drawing",
          "personal data": r"personal (data|information)|\bPII\b"}
THEFT = re.compile(r"stolen|\bleak|exfiltrat|download|\b\d+(\.\d+)? ?[GT]B\b|compromis|data breach|will be published|"
                   r"we (have|took|got|obtained)", re.I)


def claimed_data(text: str) -> list[str]:
    """Which kinds of data a gang's own statement says it took. Only read when the text talks about a theft at all:
    most entries just paste the company's 'about us' page, which says nothing about what was stolen."""
    if not THEFT.search(text or ""):
        return []
    return [k for k, rx in CLAIMS.items() if re.search(rx, text, re.I)]


def claimed_size(text: str) -> str | None:
    m = re.search(r"\b(\d+(?:[.,]\d+)?) ?([GT]B)\b", text or "", re.I)
    return f"{m.group(1)} {m.group(2).upper()} claimed" if m else None


class RansomwareSource(Source):
    name = "ransomware"
    kinds = ("domain", "company")
    description = ("Ransomware.live and RansomLook: whether a ransomware group claims to have stolen this organisation's data, which "
                   "group, when, and what it says it took")

    async def search(self, entity: Entity, ctx: Context):
        term = base_domain(entity.value) if entity.kind == "domain" else strip_legal(entity.value)
        if len(term) < 4:
            return
        try:
            r = await ctx.get(f"https://api.ransomware.live/v2/searchvictims/{quote(term)}", headers=API_HEADERS,
                              timeout=30)
            victims = r.json() if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return
        try:                  # a second watcher of the same leak sites: each misses some the other has
            r = await ctx.get("https://www.ransomlook.io/api/search", params={"q": term}, headers=API_HEADERS, timeout=30)
            victims = (victims if isinstance(victims, list) else []) + [
                {"victim": p.get("post_title"), "discovered": p.get("discovered"), "group": p.get("group_name"),
                 "description": p.get("description")} for p in ((r.json() if r.status_code == 200 else {}).get("posts") or [])]
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
        seen = set()
        for v in victims if isinstance(victims, list) else []:
            site, name = base_domain(v.get("domain")), v.get("victim") or ""
            if entity.kind == "domain":
                if term not in (site, base_domain(name) if "." in name else ""):
                    continue
            elif fold(strip_legal(name)) != fold(term):
                continue
            when = (v.get("attackdate") or v.get("discovered") or "")[:10]
            group = v.get("group") or "unknown group"
            if (group, when[:7]) in seen:
                continue
            seen.add((group, when[:7]))
            about = " ".join((v.get("description") or "").split())
            taken = claimed_data(about)
            size = v.get("data_size") or claimed_size(about)
            bits = [when_text(when), f"where: the '{group}' ransomware group's leak site",
                    f"claims to have taken: {', '.join(taken)}" if taken else "what was taken isn't stated",
                    str(size) if size else None, "claimed by criminals, not independently verified"]
            page = str(v.get("url") or "")
            yield Finding(category="breach", title="Ransomware leak-site claim", value=f"{name or term} - {group}",
                          source=self.name, target=entity, confidence=0.85 if entity.kind == "domain" else 0.55,
                          url=page if page.startswith("https://www.ransomware.live/") else None,
                          data={k: x for k, x in {"date": when, "group": group, "claimed_data": taken,
                                "data_size": size, "country": v.get("country"), "industry": v.get("activity"),
                                "group_statement": about[:500], "severity": "high",
                                "summary": " · ".join(b for b in bits if b)}.items() if x})


def hudson_domain(entity: Entity, d: dict, source: str) -> Finding | None:
    """Hudson Rock's domain report as one explained finding: which logins were stolen, from whom, by what."""
    emp, users = d.get("employees") or 0, d.get("users") or 0
    if not (emp or users):
        return None
    urls = d.get("data") if isinstance(d.get("data"), dict) else {}

    def top(items, key, n=10):
        return [f"{x.get(key)} ({x.get('occurrence')})" for x in (items or [])[:n]
                if isinstance(x, dict) and x.get(key) and "•" not in str(x.get(key))]

    def plain(items, n):
        return ", ".join(x.rsplit(" (", 1)[0] for x in items[:n])
    staff, clients = top(urls.get("employees_urls"), "url"), top(urls.get("clients_urls"), "url")
    third = top(d.get("thirdPartyDomains"), "domain")
    pw = d.get("employeePasswords") if isinstance(d.get("employeePasswords"), dict) else {}
    families = d.get("stealerFamilies") if isinstance(d.get("stealerFamilies"), dict) else {}
    ranked = sorted(((v, k) for k, v in families.items() if isinstance(v, int)
                     and k not in ("total", "UNKNOWN", "Generic Stealer")), reverse=True)
    weak = sum((pw.get(k) or {}).get("qty", 0) for k in ("too_weak", "weak"))
    last = when_text((d.get("last_employee_compromised") or d.get("last_user_compromised") or "")[:10])
    bits = [f"likely stolen: usernames and passwords for {plain(staff or clients, 4)}" if staff or clients
            else "likely stolen: usernames and passwords saved for this site",
            "where: the infected computers of its staff and users, not a hack of the site itself",
            f"staff computers also held logins to {plain(third, 5)}" if third else None,
            f"most recent: {last}" if last else None]
    return Finding(category="breach", title="Infostealer exposure (domain)",
                   value=f"{emp} employee and {users} user computer(s) infected with info-stealer malware held "
                         f"{entity.value} logins", source=source, target=entity, confidence=0.85,
                   url="https://www.hudsonrock.com/free-tools",
                   data={k: v for k, v in {"severity": "high" if emp else "medium",
                         "summary": " · ".join(b for b in bits if b), "staff_logins_stolen_for": staff,
                         "user_logins_stolen_for": clients, "third_party_logins": third,
                         "malware": [k for _v, k in ranked[:5]],
                         "weak_staff_passwords": f"{weak} of {pw.get('totalPass')}" if weak else None,
                         "last_employee": d.get("last_employee_compromised"),
                         "last_user": d.get("last_user_compromised")}.items() if v not in (None, "", [])})
