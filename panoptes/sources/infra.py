"""Deeper infrastructure intelligence: threat feeds, mail and web security posture, the services an organisation uses,
vulnerability context, and networks (AS numbers)."""
from __future__ import annotations

import asyncio
import ipaddress
import re

import dns.asyncresolver
import dns.exception
import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source, findings_for, mail_robot, patient_get


async def _records(name: str, rtype: str, timeout: float = 6) -> list[str]:
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = timeout
    try:
        answers = await resolver.resolve(name, rtype)
    except (dns.exception.DNSException, OSError, ValueError):
        return []
    if rtype == "TXT":
        return [b"".join(r.strings).decode("utf-8", "replace") for r in answers]
    return [r.to_text() for r in answers]


async def _json(ctx: Context, url: str, **kw):
    try:
        r = await patient_get(ctx, url, headers=API_HEADERS, timeout=kw.pop("timeout", 25), **kw)
        return r.json() if r.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


class ThreatFeedsSource(Source):
    name = "threat-feeds"
    kinds = ("domain", "ip", "hash")
    description = ("AlienVault OTX threat reports (malware families, campaigns) and passive DNS, plus urlscan.io verdicts "
                   "and page history")

    async def search(self, entity: Entity, ctx: Context):
        v = entity.value
        if entity.kind == "ip":
            if not ipaddress.ip_address(v).is_global:
                return
            path = f"{'IPv6' if ':' in v else 'IPv4'}/{v}"
        else:
            path = f"{'file' if entity.kind == 'hash' else 'domain'}/{v}"
        key = ctx.config.get("otx_api_key")
        head = {**API_HEADERS, **({"X-OTX-API-KEY": key} if key else {})}
        try:
            r = await ctx.get(f"https://otx.alienvault.com/api/v1/indicators/{path}/general", headers=head, timeout=30)
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            d = {}
        page = f"https://otx.alienvault.com/indicator/{path.replace('IPv4', 'ip').replace('IPv6', 'ip')}"
        pulses = (d.get("pulse_info") or {}).get("pulses") or []
        trusted = [x.get("message") for x in d.get("validation") or [] if x.get("source") in ("whitelist", "majestic", "akamai",
                                                                                               "alexa")]
        if pulses:
            fams = list(dict.fromkeys(str(m.get("display_name") if isinstance(m, dict) else m)
                                      for p in pulses for m in p.get("malware_families") or []))
            adv = list(dict.fromkeys(p.get("adversary") for p in pulses if 2 < len(p.get("adversary") or "") <= 40))
            tags = list(dict.fromkeys(t for p in pulses for t in p.get("tags") or []))
            named = fams or adv
            yield Finding(category="threat", title="Threat reports (OTX)",
                          value=f"Named in {len(pulses)} threat report(s)"
                                + (f" - malware: {', '.join(fams[:5])}" if fams else "")
                                + (f" - attributed to {', '.join(adv[:3])}" if adv else ""),
                          source=self.name, target=entity, confidence=0.45 if trusted else 0.7, url=page,
                          data={"severity": "low" if trusted else "high" if named and len(pulses) > 2 else "medium",
                                "reports": [p.get("name") for p in pulses[:10]], "tags": tags[:20],
                                "note": ("a well-known legitimate address that reports mention in passing" if trusted else
                                         "anyone can publish a report on OTX - read them before relying on this")})
        if entity.kind != "hash":
            pd = await _json(ctx, f"https://otx.alienvault.com/api/v1/indicators/{path}/passive_dns") or {}
            rows = pd.get("passive_dns") or []
            if entity.kind == "domain":
                ips: dict[str, tuple] = {}
                for x in rows:
                    if _base_match(x.get("hostname"), v) and re.fullmatch(r"[\d.]{7,15}|[0-9a-f:]{6,39}", x.get("address") or ""):
                        ips.setdefault(x["address"], (x.get("first") or "", x.get("last") or "", x.get("asn") or ""))
                for ip, (first, last, asn) in list(ips.items())[:15]:
                    yield Finding(category="network", title="Historical IP (passive DNS)", value=ip, source=self.name,
                                  target=entity, confidence=0.75, data={"first_seen": first[:10], "last_seen": last[:10],
                                                                        "network": asn})
            else:
                hosts = list(dict.fromkeys(x.get("hostname") for x in rows if x.get("hostname")))
                if hosts:
                    yield Finding(category="network", title="Hosts seen on this IP (passive DNS)",
                                  value=", ".join(hosts[:25]) + (f" and {len(hosts) - 25} more" if len(hosts) > 25 else ""),
                                  source=self.name, target=entity, confidence=0.7, data={"count": len(hosts)})
        if entity.kind == "domain":
            async for f in self._urlscan(entity, ctx):
                yield f

    async def _urlscan(self, entity: Entity, ctx: Context):
        d = await _json(ctx, "https://urlscan.io/api/v1/search/", params={"q": f"page.domain:{entity.value}", "size": 50})
        hits = [x for x in (d or {}).get("results", []) if _base_match((x.get("page") or {}).get("domain"), entity.value)]
        if not hits:
            return
        tags = {t.lower() for x in hits for t in (x.get("task") or {}).get("tags") or []}
        bad = sorted(t for t in tags if re.search(r"phish|malware|scam|malicious", t))
        pg, task = hits[0].get("page") or {}, hits[0].get("task") or {}
        yield Finding(category="archive", title="urlscan.io scans", value=f"{len(hits)} recent public scans, latest "
                      f"{(task.get('time') or '')[:10]}" + (f" - title: {pg.get('title')}" if pg.get("title") else ""),
                      url=f"https://urlscan.io/domain/{entity.value}", source=self.name, target=entity, confidence=0.9,
                      data={k: v for k, v in {"ip": pg.get("ip"), "server": pg.get("server"), "network": pg.get("asnname"),
                            "server_country": pg.get("country"), "screenshot": hits[0].get("screenshot")}.items() if v})
        if bad:
            yield Finding(category="threat", title="Tagged on urlscan.io", value=", ".join(bad[:8]), source=self.name,
                          target=entity, confidence=0.55, url=f"https://urlscan.io/domain/{entity.value}",
                          data={"severity": "medium", "note": "tags are added by whoever submitted the scan"})


def _base_match(host: str | None, domain: str) -> bool:
    host = (host or "").lower().rstrip(".")
    return host == domain or host == f"www.{domain}"


DKIM = {"google": "Google Workspace", "selector1": "Microsoft 365", "selector2": "Microsoft 365", "k1": "Mailchimp",
        "k2": "Mailchimp", "k3": "Mailchimp", "s1": "SendGrid", "s2": "SendGrid", "mandrill": "Mailchimp Transactional",
        "pm": "Postmark", "zoho": "Zoho Mail", "protonmail": "Proton Mail", "fm1": "Fastmail", "mxvault": "MXVault",
        "default": "", "dkim": "", "mail": "", "smtp": "", "cm": "Campaign Monitor", "hs1": "HubSpot",
        "everlytickey1": "Everlytic", "sib": "Brevo", "mte1": "Customer.io", "ctct1": "Constant Contact",
        "klaviyo1": "Klaviyo", "zendesk1": "Zendesk", "sig1": "iCloud Mail", "resend": "Resend"}
# TXT verification tokens and SPF includes give away which outside services an organisation uses.
SERVICES = [(r"google-site-verification", "Google Search Console / Workspace"), (r"_spf\.google\.com", "Google Workspace mail"),
            (r"^MS=|spf\.protection\.outlook", "Microsoft 365"), (r"facebook-domain-verification", "Meta Business"),
            (r"apple-domain-verification", "Apple Business"), (r"atlassian-domain-verification", "Atlassian"),
            (r"docusign", "DocuSign"), (r"adobe-(idp|sign)", "Adobe"), (r"stripe-verification", "Stripe"),
            (r"slack-domain-verification", "Slack"), (r"zoom-domain-verification|ZOOM_verify", "Zoom"),
            (r"dropbox-domain-verification", "Dropbox Business"), (r"openai-domain-verification", "OpenAI"),
            (r"anthropic-domain-verification", "Anthropic"), (r"github-(challenge|verification)", "GitHub organisation"),
            (r"_globalsign|globalsign-domain", "GlobalSign certificates"), (r"amazonses", "Amazon SES"),
            (r"sendgrid\.net", "SendGrid"), (r"mailgun", "Mailgun"), (r"mcsv\.net|mandrillapp", "Mailchimp"),
            (r"hubspot", "HubSpot"), (r"zendesk", "Zendesk"), (r"salesforce|exacttarget", "Salesforce"),
            (r"freshdesk|freshemail", "Freshworks"), (r"mktomail|marketo", "Marketo"), (r"zoho", "Zoho"),
            (r"protonmail", "Proton Mail"), (r"fastmail|messagingengine", "Fastmail"), (r"mimecast", "Mimecast"),
            (r"pphosted|proofpoint", "Proofpoint"), (r"barracuda", "Barracuda"), (r"shopify", "Shopify"),
            (r"squarespace", "Squarespace"), (r"wixsite|wix\.com", "Wix"), (r"jamf", "Jamf"), (r"1password", "1Password"),
            (r"cisco-ci|webex", "Cisco Webex"), (r"teamviewer", "TeamViewer"), (r"miro-verification", "Miro"),
            (r"notion-domain-verification|notion_verify", "Notion"), (r"canva-site-verification", "Canva"),
            (r"yandex-verification", "Yandex"), (r"pinterest-site-verification", "Pinterest"),
            (r"tiktok-developers", "TikTok for developers"), (r"brevo|sendinblue", "Brevo"), (r"klaviyo", "Klaviyo"),
            (r"workplace-domain-verification", "Workplace"), (r"citrix-verification", "Citrix"),
            (r"smartsheet", "Smartsheet"), (r"keybase-site-verification", "Keybase"), (r"have-i-been-pwned", "Have I Been Pwned"),
            (r"cursor-domain-verification", "Cursor"), (r"lastpass", "LastPass"), (r"postman-domain", "Postman"),
            (r"mongodb-site", "MongoDB Atlas"), (r"twilio-domain", "Twilio"), (r"onetrust", "OneTrust")]


class MailSecuritySource(Source):
    name = "mail-security"
    kinds = ("domain",)
    description = ("Mail security posture (SPF, DMARC, DKIM, MTA-STS, TLS-RPT, BIMI, DNSSEC, CAA) and the outside "
                   "services a domain's DNS gives away")

    async def search(self, entity: Entity, ctx: Context):
        d = entity.value
        base = dict(source=self.name, target=entity)
        names = [(d, "TXT"), (f"_dmarc.{d}", "TXT"), (f"_mta-sts.{d}", "TXT"), (f"_smtp._tls.{d}", "TXT"),
                 (f"default._bimi.{d}", "TXT"), (d, "CAA"), (d, "DS"), (d, "MX")]
        txt, dmarc, sts, tlsrpt, bimi, caa, ds, mx = await asyncio.gather(*(_records(n, t) for n, t in names))
        dmarc = [t for t in dmarc if t.lower().startswith("v=dmarc1")]
        spf = next((t for t in txt if t.lower().startswith("v=spf1")), "")
        if not (mx or spf or dmarc):
            return
        keys = await asyncio.gather(*(_records(f"{s}._domainkey.{d}", "TXT") for s in DKIM))
        found = [s for s, k in zip(DKIM, keys) if any(re.search(r"\bp=[A-Za-z0-9+/]{20}", t) for t in k)]
        policy = (re.search(r"\bp=(\w+)", dmarc[0]) if dmarc else None)
        policy = policy.group(1).lower() if policy else None
        weak = []
        if not spf:
            weak.append("no SPF")
        elif re.search(r"\+all|\?all", spf):
            weak.append("SPF lets anyone send")
        elif "~all" in spf:
            weak.append("SPF only soft-fails")
        if policy is None:
            weak.append("no DMARC")
        elif policy == "none":
            weak.append("DMARC only monitors (p=none)")
        if mx and not sts:
            weak.append("no MTA-STS")
        have = [n for n, x in (("SPF", spf), (f"DMARC p={policy}", policy), ("DKIM", found), ("MTA-STS", sts),
                               ("TLS-RPT", tlsrpt), ("BIMI", bimi), ("CAA", caa), ("DNSSEC", ds)) if x]
        spoof = policy in (None, "none")
        yield Finding(category="dns", title="Mail security", value=f"Has {', '.join(have) or 'nothing'}"
                      + (f". Gaps: {', '.join(weak)}" if weak else ". No gaps found"), confidence=0.9,
                      data={"spoofable": spoof, "spf": spf or None, "dkim_selectors": found,
                            "note": "DKIM keys can only be found by guessing selector names"}, **base)
        for t in dmarc:
            for addr in re.findall(r"mailto:([^\s,;!]+@[^\s,;!]+)", t)[:4]:
                own = addr.lower().endswith("@" + d) or addr.lower().endswith("." + d)
                yield Finding(category="email" if own and not mail_robot(addr) else "dns", title="DMARC report address", value=addr.lower(),
                              confidence=0.85,
                              data={"note": "where this domain's mail abuse reports go"}, **base)
        used = {DKIM[s] for s in found if DKIM[s]}
        blob = txt + [spf]
        used |= {label for rx, label in SERVICES if any(re.search(rx, t, re.I) for t in blob)}
        if used:
            yield Finding(category="software", title="Services used (from DNS)", value=", ".join(sorted(used)),
                          confidence=0.85, data={"note": "from domain-verification tokens, SPF senders and DKIM keys"}, **base)


HEADERS = {"strict-transport-security": "HSTS", "content-security-policy": "CSP", "x-frame-options": "X-Frame-Options",
           "x-content-type-options": "X-Content-Type-Options", "referrer-policy": "Referrer-Policy",
           "permissions-policy": "Permissions-Policy"}


class WebSecuritySource(Source):
    name = "web-security"
    kinds = ("domain",)
    description = "Web security posture: security headers, cookie flags, HTTPS redirect, version leaks, security.txt contact"

    async def search(self, entity: Entity, ctx: Context):
        base = dict(source=self.name, target=entity)
        try:
            r = await ctx.get(f"https://{entity.value}/", timeout=20)
        except httpx.HTTPError:
            return
        h = r.headers
        have = [lbl for k, lbl in HEADERS.items() if k in h]
        if "X-Frame-Options" not in have and "frame-ancestors" in h.get("content-security-policy", ""):
            have.append("X-Frame-Options")
        missing = [lbl for lbl in HEADERS.values() if lbl not in have]
        issues = []
        for c in h.get_list("set-cookie"):
            name, low = c.split("=", 1)[0], c.lower()
            lacks = [f for f in ("secure", "httponly") if f not in low]
            if lacks and re.search(r"sess|auth|token|sid\b|login", name, re.I):
                issues.append(f"cookie '{name}' lacks {' and '.join(lacks)}")
        for k in ("server", "x-powered-by", "x-aspnet-version", "x-generator"):
            if re.search(r"\d+\.\d", h.get(k, "")):
                issues.append(f"{k} reveals {h[k]}")
        try:
            plain = await ctx.get(f"http://{entity.value}/", timeout=15, follow_redirects=False)
            if plain.status_code == 200:
                issues.append("plain http:// isn't redirected to https://")
        except httpx.HTTPError:
            pass
        grade = "ABCDEF"[min(5, len(missing) // 2 + len(issues))]
        yield Finding(category="exposure", title="Web security posture",
                      value=f"Grade {grade}: {len(have)} of {len(HEADERS)} security headers"
                            + (f"; missing {', '.join(missing)}" if missing else "")
                            + (f"; {'; '.join(issues[:5])}" if issues else ""),
                      confidence=0.85, url=str(r.url), data={"issues": issues, "missing": missing,
                                                             "note": "Panoptes' own simple grade"}, **base)


async def _kev(ctx: Context) -> dict[str, dict]:
    d = await _json(ctx, "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json", timeout=40)
    return {v.get("cveID"): v for v in (d or {}).get("vulnerabilities", [])}


async def _epss(ctx: Context, cves: list[str]) -> dict[str, float]:
    out: dict[str, float] = {}
    for i in range(0, len(cves), 50):
        d = await _json(ctx, "https://api.first.org/data/v1/epss", params={"cve": ",".join(cves[i:i + 50])})
        for x in (d or {}).get("data", []):
            try:
                out[x["cve"]] = float(x["epss"])
            except (KeyError, ValueError):
                continue
    return out


async def cve_record(ctx: Context, cve: str) -> dict:
    """Title, description, score and affected products of one CVE."""
    d = await _json(ctx, f"https://cve.circl.lu/api/cve/{cve}")
    cna = ((d or {}).get("containers") or {}).get("cna") or {}
    boxes = [cna, *(((d or {}).get("containers") or {}).get("adp") or [])]
    score = None
    for box in boxes:
        for m in box.get("metrics") or []:
            for k, v in m.items():
                if k.startswith("cvss") and isinstance(v, dict) and v.get("baseScore") is not None:
                    score = score or (v["baseScore"], (v.get("baseSeverity") or "").lower())
    desc = next((x.get("value") for x in cna.get("descriptions") or [] if str(x.get("lang", "")).startswith("en")), "")
    affected = list(dict.fromkeys(" ".join(x for x in (a.get("vendor"), a.get("product")) if x and x != "n/a")
                                  for a in cna.get("affected") or []))
    return {"title": cna.get("title") or "", "description": re.sub(r"\s+", " ", desc or ""), "score": score,
            "affected": [a for a in affected if a], "published": (((d or {}).get("cveMetadata") or {}).get("datePublished") or "")[:10]}


class VulnIntelSource(Source):
    name = "vuln-intel"
    kinds = ("ip", "cve")
    stage = "enrich"
    description = ("Vulnerability context: which CVEs are being exploited (CISA KEV), how likely exploitation is (EPSS), "
                   "score and affected products")

    async def search(self, entity: Entity, ctx: Context):
        if entity.kind == "cve":
            cves = [entity.value.upper()]
        else:
            cves = sorted({f.value for f in findings_for(ctx, entity, "exposure") if f.title == "Vulnerability"})
        if not cves:
            return
        kev, epss = await asyncio.gather(ctx.once("cisa-kev", lambda: _kev(ctx)), _epss(ctx, cves))
        ranked = sorted(cves, key=lambda c: (c not in kev, -epss.get(c, 0)))
        worth = ranked if entity.kind == "cve" else [c for c in ranked if c in kev or epss.get(c, 0) >= 0.1][:10]
        details = await asyncio.gather(*(cve_record(ctx, c) for c in worth))
        for c, d in zip(worth, details):
            used, p, score = kev.get(c), epss.get(c), d["score"]
            bits = [d["title"] or (used or {}).get("vulnerabilityName") or d["description"][:140],
                    f"CVSS {score[0]} {score[1]}".strip() if score else None,
                    "known to be exploited in attacks" if used else None,
                    "used by ransomware" if (used or {}).get("knownRansomwareCampaignUse") == "Known" else None,
                    f"{p * 100:.0f}% chance of exploitation in the next 30 days" if p is not None else None]
            sev = "high" if used or (p or 0) >= 0.5 or (score and score[0] >= 9) else "medium"
            yield Finding(category="exposure", title="Vulnerability detail", value=f"{c}: " + " · ".join(b for b in bits if b),
                          url=f"https://nvd.nist.gov/vuln/detail/{c}", source=self.name, target=entity,
                          confidence=0.95 if entity.kind == "cve" else 0.6,
                          data={"severity": sev, "affected": d["affected"][:10], "published": d["published"],
                                "description": d["description"][:800], "fix": (used or {}).get("requiredAction"),
                                **({} if entity.kind == "cve" else
                                   {"note": "inferred from the software version Shodan saw, not tested"})})
        if entity.kind == "ip" and len(cves) > 1:
            yield Finding(category="exposure", title="Vulnerability overview",
                          value=f"{len(cves)} possible CVEs: {sum(c in kev for c in cves)} known to be exploited, "
                                f"{sum(epss.get(c, 0) >= 0.5 for c in cves)} very likely to be", source=self.name,
                          target=entity, confidence=0.6, data={"note": "inferred from software versions, not tested"})


class ASNSource(Source):
    name = "asn"
    kinds = ("asn",)
    description = "Networks: who runs an AS number, its size, peers, abuse contact, registered prefixes and public contacts"

    async def search(self, entity: Entity, ctx: Context):
        n = re.sub(r"\D", "", entity.value)
        if not n:
            return
        ripe = "https://stat.ripe.net/data"
        over, pref, peers, abuse, pdb = await asyncio.gather(
            _json(ctx, f"{ripe}/as-overview/data.json", params={"resource": f"AS{n}"}),
            _json(ctx, f"{ripe}/announced-prefixes/data.json", params={"resource": f"AS{n}"}),
            _json(ctx, f"{ripe}/asn-neighbours/data.json", params={"resource": f"AS{n}"}),
            _json(ctx, f"{ripe}/abuse-contact-finder/data.json", params={"resource": f"AS{n}"}),
            _json(ctx, "https://www.peeringdb.com/api/net", params={"asn": n}))
        base = dict(source=self.name, target=entity, url=f"https://bgp.he.net/AS{n}")
        holder = ((over or {}).get("data") or {}).get("holder")
        if holder:
            yield Finding(category="network", title="AS holder", value=holder, confidence=0.97, **base)
        prefixes = [p.get("prefix") for p in ((pref or {}).get("data") or {}).get("prefixes", []) if p.get("prefix")]
        if prefixes:
            v4 = [p for p in prefixes if ":" not in p]
            size = sum(ipaddress.ip_network(p, strict=False).num_addresses for p in
                       {str(x) for x in ipaddress.collapse_addresses(ipaddress.ip_network(p, strict=False) for p in v4)})
            yield Finding(category="network", title="Announced prefixes",
                          value=f"{len(v4)} IPv4 ({size:,} addresses) and {len(prefixes) - len(v4)} IPv6: "
                                + ", ".join(prefixes[:20]) + ("…" if len(prefixes) > 20 else ""), confidence=0.97,
                          data={"prefixes": prefixes[:500]}, **base)
        near = ((peers or {}).get("data") or {}).get("neighbours") or []
        up = [f"AS{x['asn']}" for x in sorted(near, key=lambda x: -(x.get("power") or 0)) if x.get("type") == "left"]
        if up:
            yield Finding(category="network", title="Upstream networks", value=", ".join(up[:10]), confidence=0.85, **base)
        for a in ((abuse or {}).get("data") or {}).get("abuse_contacts", [])[:3]:
            yield Finding(category="network", title="Abuse contact", value=a, confidence=0.95, **base)
        for x in (pdb or {}).get("data", [])[:1]:
            url = f"https://www.peeringdb.com/net/{x.get('id')}"
            bits = [x.get("name"), x.get("info_type"), x.get("info_scope"), x.get("info_traffic")]
            yield Finding(category="company", title="Network operator (PeeringDB)", value=" · ".join(b for b in bits if b),
                          confidence=0.95, **{**base, "url": url})
            site = re.sub(r"^https?://(www\.)?", "", x.get("website") or "").split("/")[0]
            if site:
                yield Finding(category="profile", title="Network website", value=site, confidence=0.9,
                              pivots=[Entity("domain", site.lower())], **{**base, "url": url})
