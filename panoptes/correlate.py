"""Correlation rules + identity synthesis (SpiderFoot correlation / Maltego-style analysis).

Runs once after a search. Reads every finding across every entity and produces:
  * summary  - who this appears to be: names, locations, emails, usernames, phones, sites,
               each ranked by how many independent sources agree
  * insight  - rule hits with a severity (info / low / medium / high) and an overall exposure score
"""
from __future__ import annotations

import re
from collections import defaultdict

from panoptes.evidence import families
from panoptes.models import Entity, Finding, Report, combine_confidence

SEVERITY_POINTS = {"info": 0, "low": 3, "medium": 8, "high": 18}
RISKY_PORTS = {21: "FTP", 23: "Telnet", 445: "SMB", 3389: "RDP", 5900: "VNC", 6379: "Redis", 9200: "Elasticsearch",
               27017: "MongoDB", 11211: "Memcached", 2375: "Docker API", 5432: "PostgreSQL", 3306: "MySQL"}
NAME_TITLE = re.compile(r"(\bname\b|display name|full name|^person)", re.I)
LOCATION_TITLE = re.compile(r"location|country|city|time zone", re.I)


NAME_SHAPE = re.compile(r"^[^\W\d_][^\W\d_ .'\-]*(?:[ .'\-]+[^\W\d_]+)*$")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().strip(".,")).lower()


def _fold(s: str) -> str:
    """Accent-insensitive key: 'José' and 'Jose' are the same name typed on different keyboards."""
    import unicodedata
    s = s.replace("ð", "d").replace("Ð", "d").replace("þ", "th").replace("Þ", "th").replace("æ", "ae").replace("ø", "o")
    return "".join(c for c in unicodedata.normalize("NFKD", _norm(s)) if not unicodedata.combining(c))


def _insight(target: Entity, title: str, value: str, severity: str, conf: float = 0.9, **data) -> Finding:
    return Finding(category="insight", title=title, value=value, source="correlation", target=target,
                   confidence=conf, data={"severity": severity, **data})


def _privacy_proxy(f: Finding) -> bool:
    return bool(re.search(r"privacy|redacted|proxy|whoisguard|domains by|withheld|contact privacy|not disclosed",
                          f"{f.value} {f.data}", re.I))


def correlate(report: Report, mutate: bool = True) -> list[Finding]:
    """`mutate=False` is a dry run for live previews: nothing in the report is changed."""
    findings = list(report.findings.values())
    if not findings or not report.targets:
        return []
    primary = report.targets[0]
    out: list[Finding] = []

    # ------------------------------------------------------------------ identity synthesis
    names: dict[str, tuple[str, set[str]]] = {}
    locations: dict[str, tuple[str, set[str]]] = {}

    handles = {e.value.lower() for e, _, _ in report.entities.values() if e.kind == "username"}

    def vote(bucket, value, source, is_name=False):
        key = _norm(value)
        if not key or len(key) > 80:
            return
        if is_name and len(key.split()) < 2:
            return  # single tokens are handles/nicknames, not real names
        if is_name and not NAME_SHAPE.match(value.strip()):
            return  # hashtags, handles with digits, sentences - not a person's name
        key = _fold(key)
        display, srcs = bucket.get(key, (value.strip(), set()))
        if sum(ord(c) > 127 for c in value) > sum(ord(c) > 127 for c in display):
            display = value.strip()   # keep the spelling with the proper accents
        srcs.add(source)
        bucket[key] = (display, srcs)

    for e, depth, _ in report.entities.values():
        if e.kind == "name" and depth == 0:
            vote(names, e.value, "user", True)
    from panoptes.knowledge import ambiguous_handles, doubtful_entities, employers, no_place, owned
    doubtful = doubtful_entities(report)
    # guessed handles nothing has tied to the subject don't vote on who the subject is
    from panoptes.profile import unconfirmed_guesses
    excluded = doubtful | unconfirmed_guesses(report) | employers(report)
    ambiguous, tied = ambiguous_handles(report), {}
    for f in findings:
        if f.category in ("summary", "insight") or str(f.target) in excluded:
            continue
        if ambiguous and not owned(report, f, ambiguous, tied):
            continue  # a shared handle: other people's profiles don't describe the subject
        if f.category in ("profile", "person") and NAME_TITLE.search(re.sub(r"\(.*?\)", " ", f.title)):
            # one vote per *platform* ("Codewars name", "GitHub name"), not per Panoptes module
            vote(names, f.value, re.sub(r"\s*(real |display |full )?name$", "", f.title, flags=re.I) or f.source, True)
        for p in f.pivots:
            # relationship/associate pivots name *other* people - only the subject's own name fields vote
            if p.kind == "name" and f.category in ("profile", "person") and NAME_TITLE.search(re.sub(r"\(.*?\)", " ", f.title)):
                vote(names, p.value, re.sub(r"\s*(real |display |full )?name$", "", f.title, flags=re.I) or f.source, True)
        if f.category == "location" or (f.category == "profile" and LOCATION_TITLE.search(f.title)):
            if no_place(f.value) or f.category == "location" and ("GPS" in f.title or re.search(r"time ?zone", f.title, re.I)):      # 'UTC-5' isn't a place
                continue
            for s in families(f.sources):        # readers of one page have one vote between them
                vote(locations, f.value, s)

    # A name that appears on the person's own account pages (titles, bios) is corroborated by each of them.
    for key, (display, srcs) in list(names.items()):
        for f in findings:
            if f.category != "account" or str(f.target) in excluded or f.confidence < 0.6:
                continue
            page = _fold(" ".join(str(f.data.get(k, "")) for k in ("page_title", "page_desc", "display_name")))
            if key and f" {key} " in f" {page} ":
                srcs.add(f.title)                # the same page that shows the name field: one vote

    surest: dict[str, float] = {}
    for f in findings:
        if f.category in ("location", "profile"):
            k = _fold(_norm(f.value))
            surest[k] = max(surest.get(k, 0), f.confidence)

    def emit(bucket, title, limit=5):
        ranked = sorted(bucket.values(), key=lambda v: (-len(v[1]), v[0]))[:limit]
        for display, srcs in ranked:
            n = len(srcs - {"user"})
            conf = 0.99 if "user" in srcs else min(0.98, 1 - 0.45 * 0.55 ** max(0, n - 1))
            if title == "Location" and n <= 1:
                # one source says it: repeating that can't make it surer than the source was (a namesake's address, say)
                conf = min(conf, surest.get(_fold(_norm(display)), conf))
            out.append(Finding(category="summary", title=title, value=display, source="correlation", target=primary,
                               sources=set(srcs), confidence=conf, data={"independent_sources": len(srcs)},
                               pivots=[Entity("name", display)] if title == "Name" else []))
        return ranked

    top_names = emit(names, "Name")
    emit(locations, "Location")

    entities = [e for e, _, _ in report.entities.values()]
    by_kind: dict[str, set[str]] = defaultdict(set)
    for e in entities:
        by_kind[e.kind].add(e.value)
    basis: dict[tuple[str, str], float] = {}
    for f in findings:
        if str(f.target) in excluded or (ambiguous and not owned(report, f, ambiguous, tied)):
            continue
        for p in f.pivots:
            if f.category not in ("summary", "insight"):
                k = p.kind, p.value.lower()
                basis[k] = max(basis.get(k, 0.0), f.confidence)
        if f.target.kind == "ip":
            continue  # network owners' contacts, not the subject's
        for p in f.pivots:
            if p.kind in ("email", "phone") and f.confidence >= 0.6:
                by_kind[p.kind].add(p.value.lower() if p.kind == "email" else p.value)
    # Leads we couldn't tie to the subject, and infrastructure contacts (network abuse desks, registrars), aren't
    # part of who the person is.
    for k in list(by_kind):
        by_kind[k] = {v for v in by_kind[k] if f"{k}:{v}" not in excluded
                      and not (k == "email" and re.search(r"abuse|noc|hostmaster|ipmanagement|routing|registrar|"
                                                          r"domains?@|dns@|postmaster|support@|privacy|whois", v, re.I))}
    # Usernames *generated* from the name are guesses: they only describe the subject once one of their pages
    # names the subject.
    top = _fold(top_names[0][0]) if top_names else ""
    guessed = {e.value for e, _, via in report.entities.values()
               if e.kind == "username" and via and "candidate" in str(via).lower()}
    for v in list(guessed):
        pages = " ".join(_fold(" ".join(str(f.data.get(k, "")) for k in ("page_title", "page_desc", "display_name")))
                         for f in findings if f.target.kind == "username" and f.target.value == v)
        if top and f" {top} " in f" {pages} ":
            guessed.discard(v)
    by_kind["username"] = by_kind.get("username", set()) - guessed

    # Street addresses - anything already public (WHOIS, registries, profiles, photos) that names a street.
    addresses: dict[str, tuple[str, set[str]]] = {}
    street = re.compile(r"\d+\w?\s*,?\s+\S+|\S+\s+\d+\w?\b")
    for f in findings:
        if f.source in ("is-land", "address-registers") and f.category == "geo":
            continue  # A registry point verifies a place, not who lives there.
        if f.category in ("summary", "insight"):
            continue  # an earlier conclusion is not evidence for itself
        if str(f.target) in excluded or f.confidence < 0.55 or f.target.kind == "ip":
            continue  # an IP's RDAP addresses are the network operator's
        if re.search(r"abuse|noc|routing|dns|technical|billing|registrar|administrative", f.title, re.I):
            continue  # infrastructure contacts, not the subject
        if f.category == "registration" and _privacy_proxy(f):
            continue
        val = f.data.get("address") if isinstance(f.data.get("address"), str) else None
        if f.category == "address" or "address" in f.title.lower():
            val = val or f.value
        if val:
            val = re.sub(r"\s*\n\s*", ", ", val.strip())
        if val and street.search(val) and len(val) < 200:
            vote(addresses, val, f.title)
    emit(addresses, "Address")

    for kind, title in (("email", "Email"), ("username", "Username"), ("phone", "Phone"), ("domain", "Website / domain"),
                        ("crypto", "Wallet")):
        for v in sorted(by_kind.get(kind, ()))[:15]:
            searched = any(e.kind == kind and e.value.lower() == v.lower() for e in entities)
            conf = 0.9 if searched else 0.7
            if kind in ("email", "phone") and (kind, v.lower()) in basis and not any(
                    depth == 0 and e.kind == kind and e.value.lower() == v.lower() for e, depth, _ in report.entities.values()):
                conf = min(conf, basis[kind, v.lower()])           # repeating what a source said can't make it surer than the source was
            out.append(Finding(category="summary", title=title, value=v, source="correlation", target=primary,
                               confidence=conf, data={"searched": searched}))

    accounts_by_user: dict[str, int] = defaultdict(int)
    for f in findings:
        if f.category == "account" and str(f.target) not in excluded:   # namesakes' accounts aren't the subject's
            accounts_by_user[str(f.target)] += 1
    total_accounts = sum(accounts_by_user.values())
    if total_accounts:
        out.append(Finding(category="summary", title="Online accounts", value=f"{total_accounts} accounts found",
                           source="correlation", target=primary, confidence=0.9, data=dict(accounts_by_user)))

    # ------------------------------------------------------------------ rules
    if top_names and len(top_names[0][1]) >= 2:
        display, srcs = top_names[0]
        out.append(_insight(primary, "Identity corroborated", f"'{display}' confirmed by {len(srcs)} independent sources",
                            "info", sources=sorted(srcs)))
    if len(top_names) >= 3 and all(len(s) == 1 for _, s in top_names[:3]):
        out.append(_insight(primary, "Conflicting identities", "Several different names found with no corroboration - "
                            "pivots may have reached different people", "low", 0.7))

    for user, n in accounts_by_user.items():
        if n >= 10 and user.startswith("username:"):
            out.append(_insight(Entity("username", user.split(":", 1)[1]), "Username reuse",
                                f"Same username on {n} sites - accounts are easy to link", "low" if n < 40 else "medium"))

    from panoptes.breachintel import insights as breach_insights, label as breach_label
    breaches = defaultdict(list)
    for f in findings:
        if f.category == "breach" and f.title == "Data breach":
            breaches[f.target].append(breach_label(f))
    breaches_said = [f for f in findings if str(f.target) not in excluded]
    said_rows = breach_insights(breaches_said)
    for target, title, text, sev, conf in said_rows:
        out.append(_insight(target, title, text, sev, conf))
    said = {str(t) for t, title, *_ in said_rows if title.startswith("Passwords")}
    for f in findings:
        if f.category == "breach" and f.title == "Leaked data types" and "password" in f.value \
                and str(f.target) not in said:
            if f.target.kind == "email":
                out.append(_insight(f.target, "Passwords leaked", "Breach data for this email includes passwords", "high"))
            else:
                out.append(_insight(f.target, "Passwords leaked (unconfirmed)", "Leaks containing this username include "
                                    "passwords - may belong to other people using the same name", "low", 0.5))
    for target, names_ in breaches.items():
        listed = ", ".join(sorted(names_)[:8]) + ("…" if len(names_) > 8 else "")
        if target.kind == "email":
            sev = "high" if len(names_) >= 5 else "medium" if len(names_) >= 2 else "low"
            out.append(_insight(target, "Breach exposure", f"Found in {len(names_)} breaches: {listed}", sev))
        else:
            out.append(_insight(target, "Username in leaks (unconfirmed)",
                                f"{len(names_)} leaks contain this username (could be different people): {listed}", "low", 0.5))

    simple_rules = [
        (lambda f: f.category == "email" and f.title == "Commit author email",
         "Email leaked via git commits", "medium", "Public commit metadata exposes this address"),
        (lambda f: f.category == "dns" and f.title == "DMARC" and f.value.startswith("No DMARC"),
         "Domain can be spoofed", "medium", "No DMARC policy - anyone can send mail as this domain"),
        (lambda f: f.category == "email" and f.title == "Disposable address",
         "Disposable email", "low", "Throwaway address - expect little real-world linkage"),
        (lambda f: f.category == "location" and "GPS" in f.title,
         "GPS location in file", "high", "File metadata reveals precise coordinates"),
    ]
    for match, title, sev, text in simple_rules:
        for f in findings:
            if match(f):
                out.append(_insight(f.target, title, f"{text} ({f.value[:80]})", sev))

    grouped = defaultdict(list)
    for f in findings:
        grouped[(f.target, f.category, f.title)].append(f)
    for (target, cat, title), fs in grouped.items():
        if cat == "lookalike":
            continue
        if cat == "exposure" and title == "Vulnerability":
            out.append(_insight(target, "Known vulnerabilities", f"{len(fs)} CVEs associated with exposed software", "high"))
        if cat == "url" and title in ("Sensitive file", "Secret in URL"):
            out.append(_insight(target, f"Archived {title.lower()}s", f"{len(fs)} archived URLs look like {title.lower()}s",
                                "medium"))
        if cat == "person" and not any(f.source in ("link-reader", "ad-accounts") for f in fs):
            where = "this file's metadata" if target.kind == "file" else "published documents"
            out.append(_insight(target, "People in metadata",
                                f"{len({_norm(f.value) for f in fs})} names/usernames leak from {where}", "low"))
    lookalikes = defaultdict(list)
    for f in findings:
        if f.category == "lookalike":
            lookalikes[f.target].append(f)
    for target, fs in lookalikes.items():
        mail = [f.value for f in fs if f.data.get("mx")]
        out.append(_insight(target, "Lookalike domains", f"{len(fs)} registered lookalikes, {len(mail)} can receive email"
                            + (f" (e.g. {', '.join(mail[:4])})" if mail else ""), "medium" if mail else "low"))
    for f in findings:
        if f.category == "exposure" and f.title == "Open ports":
            ports = {int(p) for p in re.findall(r"\d+", f.value)}
            risky = [f"{p}/{RISKY_PORTS[p]}" for p in sorted(ports & RISKY_PORTS.keys())]
            if risky:
                out.append(_insight(f.target, "Risky services exposed", ", ".join(risky), "high"))
        if f.category == "threat" and f.data.get("severity") in ("medium", "high") and f.confidence >= 0.7:
            out.append(_insight(f.target, f"Threat intel: {f.title}", f.value, f.data["severity"]))
        if f.category == "subdomain" and f.data.get("live") is False:
            continue

    # ------------------------------------------------------------------ rules for the newer capabilities
    stealers = defaultdict(list)
    for f in findings:
        if f.category == "breach" and f.title == "Infostealer infection":
            stealers[f.target].append(f.value)
    for target, vals in stealers.items():
        email = target.kind == "email"
        out.append(_insight(target, "Infostealer infection" if email else "Infostealer infection (unconfirmed)",
                            f"{len(vals)} computer(s) infected by credential-stealing malware held this {target.kind}: "
                            f"{'; '.join(vals[:3])}", "high" if email else "low", 0.9 if email else 0.5))
    for f in findings:
        if (f.category == "image-link" and len(f.data.get("entities", [])) > 1 and not f.data.get("widely_published")
                and not set(f.data.get("entities", [])) & excluded):
            out.append(_insight(f.target, "Accounts linked by profile picture",
                                f"The same picture is used by {', '.join(f.data['entities'])}", "info"))
        if f.category == "face-match" and f.data.get("involves_target_photo"):
            out.append(_insight(f.target, "Face in photo matches a profile picture",
                                f"{f.value} (similarity {f.data.get('similarity')})", "medium",
                                f.confidence))
        if f.category == "onion" and f.data.get("severity") in ("medium", "high"):
            out.append(_insight(f.target, f"Onion service: {f.title}", f.value, f.data["severity"]))
    alts = defaultdict(list)
    for f in findings:
        if f.category == "alt-account":
            alts[f.target].append(f.data.get("alt_username", f.value))
    for target, names_ in alts.items():
        out.append(_insight(target, "Alternate accounts", f"{len(names_)} likely alt account(s): {', '.join(sorted(set(names_)))}",
                            "info"))
    dark = defaultdict(int)
    for f in findings:
        if f.category == "darkweb" and f.data.get("exact_match"):
            dark[f.target] += 1
    for target, n in dark.items():
        out.append(_insight(target, "Dark-web mentions", f"Appears on {n} indexed .onion page(s)", "medium"))
    trackers = defaultdict(set)
    for f in findings:
        if f.title.startswith("Tracking ID:") and f.target.kind in ("domain", "onion"):
            trackers[f.value].add(f.target.value)
    for tid, sites in trackers.items():
        if len(sites) > 1:
            out.append(_insight(primary, "Shared tracking ID", f"{tid} is used on {', '.join(sorted(sites))} - "
                                "likely the same owner", "medium"))
    conflicts = [f for f in findings if f.data.get("conflicts_with")]
    if conflicts:
        out.append(_insight(primary, "Possibly different people", f"{len(conflicts)} profile(s) show a different "
                            f"name than the confirmed one - review before relying on them", "low", 0.7))

    # Entities reached through a pivot whose profile names a different person: say so once, drop the rest.
    if doubtful:
        out = [i for i in out if not (i.category == "insight" and str(i.target) in doubtful)]
        for key in sorted(doubtful):
            kind, _, value = key.partition(":")
            speculative = key in set(report.meta.get("speculative", []))
            out.append(_insight(Entity(kind, value), "Unverified lead" if speculative else "Probably a different person",
                                ("A guessed identifier that nothing independently tied to the subject - its results are "
                                 "kept for review but not followed or counted") if speculative else
                                ("This pivot's profiles name someone other than the subject - its results are kept "
                                 "but not followed or counted"), "info", 0.7))

    # ------------------------------------------------------------------ email <-> username joins
    # An email registered on a service + the person's handle = the likely profile on that service (and when the
    # handle's account there was already found, the two corroborate each other).
    out += _service_joins(report, findings, excluded, ambiguous, mutate)

    # ------------------------------------------------------------------ fusions across sources
    out += _timezone_fusion(primary, findings, excluded)
    out += _birth_year(primary, findings, excluded)
    out += _associates(primary, findings, excluded)

    # ------------------------------------------------------------------ overall score
    # one contribution per kind of insight, so 10 similar hits don't max out the score
    worst: dict[str, int] = {}
    for i in out:
        if i.category == "insight" and "unconfirmed" not in i.title:
            pts = SEVERITY_POINTS.get(i.data.get("severity", "info"), 0)
            worst[i.title] = max(worst.get(i.title, 0), pts)
    score = min(100, sum(worst.values()))
    label = "high" if score >= 45 else "medium" if score >= 20 else "low"
    out.append(Finding(category="summary", title="Exposure score", value=f"{score}/100 ({label})", source="correlation",
                       target=primary, confidence=0.9, data={"score": score}))
    return out


SERVICE_PROFILES = {
    "spotify": ("Spotify", "https://open.spotify.com/user/{u}"), "twitter": ("X (Twitter)", "https://x.com/{u}"),
    "x.com": ("X (Twitter)", "https://x.com/{u}"), "instagram": ("Instagram", "https://www.instagram.com/{u}/"),
    "pinterest": ("Pinterest", "https://www.pinterest.com/{u}/"), "github": ("GitHub", "https://github.com/{u}"),
    "tiktok": ("TikTok", "https://www.tiktok.com/@{u}"), "snapchat": ("Snapchat", "https://www.snapchat.com/add/{u}"),
    "imgur": ("Imgur", "https://imgur.com/user/{u}"), "tumblr": ("Tumblr", "https://{u}.tumblr.com"),
    "duolingo": ("Duolingo", "https://www.duolingo.com/profile/{u}"), "chess": ("Chess.com", "https://www.chess.com/member/{u}"),
    "patreon": ("Patreon", "https://www.patreon.com/{u}"), "soundcloud": ("SoundCloud", "https://soundcloud.com/{u}"),
    "wattpad": ("Wattpad", "https://www.wattpad.com/user/{u}"), "strava": ("Strava", "https://www.strava.com/athletes/{u}"),
    "vsco": ("VSCO", "https://vsco.co/{u}"), "flickr": ("Flickr", "https://www.flickr.com/people/{u}"),
    "bitmoji": ("Snapchat", "https://www.snapchat.com/add/{u}"), "discord": ("Discord", ""), "amazon": ("Amazon", ""),
    "adobe": ("Adobe", ""), "office365": ("Microsoft", ""), "firefox": ("Firefox", ""),
}


def _service_key(text: str) -> str | None:
    t = text.lower()
    for k in SERVICE_PROFILES:
        if k in t:
            return k
    return None


def _service_joins(report: Report, findings: list[Finding], doubtful: set[str], ambiguous: set[str],
                   mutate: bool = True) -> list[Finding]:
    handles = [e.value for e, d, _ in report.entities.values() if e.kind == "username" and str(e) not in doubtful]
    if not handles:
        return []
    registered: dict[str, set[str]] = defaultdict(set)    # service key -> emails registered there
    for f in findings:
        if str(f.target) in doubtful:
            continue
        if f.target.kind == "email" and f.category == "account":          # holehe / email-sites registrations
            k = _service_key(f.title + " " + f.value)
            if k:
                registered[k].add(f.target.value)
        for svc in f.data.get("services", []) if f.category == "email" and f.confidence >= 0.55 else []:
            k = _service_key(svc)
            if k:
                registered[k].add(f.value)
    out: list[Finding] = []
    primary = report.targets[0]
    for k, emails in registered.items():
        label, template = SERVICE_PROFILES[k]
        holders = {f.target.value.lower() for f in findings if f.category == "account" and f.target.kind == "username"
                   and _service_key(f.title + " " + (f.url or "")) == k}
        for h in handles:
            matching = [e for e in emails if e.split("@")[0].lower() == h.lower()]
            existing = [f for f in findings if f.category == "account" and f.target.kind == "username"
                        and f.target.value.lower() == h.lower() and _service_key(f.title + " " + (f.url or "")) == k]
            if existing and not matching and len(holders) > 1:
                continue      # one email is one account: with several handles there, it doesn't say which
            if existing:
                for f in existing if mutate else ():
                    note = f"email {sorted(emails)[0]} is registered on {label}"
                    if note not in f.data.get("corroborated_by", []):
                        f.data.setdefault("corroborated_by", []).append(note)
                        f.confidence = combine_confidence(f.confidence, 0.6 if matching else 0.4)
                continue
            if template and matching:
                url = template.replace("{u}", h)
                out.append(Finding(category="account", title=f"{label} (likely - email registered there)", value=url, url=url,
                                   source="correlation", target=Entity("username", h), confidence=0.6,
                                   data={"evidence": f"{matching[0]} is registered on {label} and matches this handle",
                                         "note": "profile URL inferred - open it to confirm"}))
    return out


# ----------------------------------------------------------------------------- time zone fusion

TZ_OFFSET = re.compile(r"UTC\s*([+-]\d{1,2})(?::?(\d{2}))?")
TZ_NAME = re.compile(r"\b((?:Africa|America|Antarctica|Asia|Atlantic|Australia|Europe|Indian|Pacific)/[A-Za-z_\-]+(?:/[A-Za-z_\-]+)?)")


def _iana_offset(name: str) -> float | None:
    try:
        import datetime as dt
        from zoneinfo import ZoneInfo
        off = dt.datetime.now(ZoneInfo(name)).utcoffset()
        return off.total_seconds() / 3600 if off is not None else None
    except Exception:  # unknown zone or no tz database on this system
        return None


def _tz_evidence(f: Finding) -> tuple[str, float, list[float]] | None:
    """(label, weight, candidate UTC offsets in hours) for a finding that says something about a time zone."""
    title = f.title.lower()
    if "utc_offset_minutes" in f.data:
        return f.title, 0.9, [f.data["utc_offset_minutes"] / 60]
    if not re.search(r"time ?zone", title):
        return None
    if f.target.kind == "ip":
        label, weight = "IP geolocation", 0.2           # often a server or VPN, not the person
    elif "calendar" in title:
        label, weight = "Google Calendar", 0.85
    elif "activity" in title or "posting" in title:
        label, weight = f.title, 0.5
    elif f.target.kind == "phone":
        label, weight = "phone number", 0.6
    elif f.target.kind == "location":
        label, weight = f"place: {f.target.value[:40]}", 0.45
    else:
        label, weight = f.title, 0.5
    offsets: list[float] = []
    m = TZ_OFFSET.search(f.value)
    if m:
        offsets.append(int(m.group(1)) + (int(m.group(2) or 0) / 60) * (1 if int(m.group(1)) >= 0 else -1))
    else:
        for name in TZ_NAME.findall(f.value)[:6]:
            off = _iana_offset(name)
            if off is not None and off not in offsets:
                offsets.append(off)
    return (label, weight, offsets) if offsets else None


def _fmt_offset(h: float) -> str:
    sign = "+" if h >= 0 else "-"
    h = abs(h)
    return f"UTC{sign}{int(h):02d}:{int(round((h - int(h)) * 60)):02d}"


def _timezone_fusion(primary: Entity, findings: list[Finding], doubtful: set[str]) -> list[Finding]:
    """Every signal about when/where the person lives in time - git commit offsets, calendar settings, posting
    hours, phone numbering plans, places - voted together into one estimate."""
    votes: dict[float, list[tuple[str, float]]] = defaultdict(list)
    seen_labels: set[tuple[str, float]] = set()
    for f in findings:
        if f.category in ("summary", "insight") or str(f.target) in doubtful or f.confidence < 0.45:
            continue
        ev = _tz_evidence(f)
        if not ev:
            continue
        label, weight, offsets = ev
        share = weight / len(offsets)          # a number valid in 4 US zones says less about each
        for off in offsets:
            key = round(off * 2) / 2
            if (label, key) in seen_labels:
                continue
            seen_labels.add((label, key))
            votes[key].append((label, share * f.confidence))
    if not votes:
        return []

    def strength(items):
        p = 1.0
        for _, w in items:
            p *= 1 - min(0.95, w)
        return 1 - p
    # Neighbouring offsets (DST, ±1h activity estimates) support each other a little.
    scored = {k: strength(v) + 0.25 * sum(strength(votes.get(k + d, [])) for d in (-1, 1)) for k, v in votes.items()}
    best = max(scored, key=scored.get)
    agreeing = votes[best]
    conf = min(0.95, strength(agreeing))
    if conf < 0.35:
        return []
    labels = sorted({lbl for lbl, _ in agreeing})
    out = [Finding(category="summary", title="Time zone", value=f"{_fmt_offset(best)} - from {', '.join(labels)}",
                   source="correlation", target=primary, confidence=round(conf, 3), sources=set(labels) or {"correlation"},
                   data={"utc_offset_hours": best, "evidence": {_fmt_offset(k): sorted({l for l, _ in v}) for k, v in votes.items()}})]
    strong_other = [k for k, v in votes.items() if abs(k - best) >= 3 and strength(v) >= 0.6]
    if strong_other and conf >= 0.6:
        other = max(strong_other, key=lambda k: strength(votes[k]))
        out.append(_insight(primary, "Time zone mismatch",
                            f"Most signals put the subject at {_fmt_offset(best)}, but "
                            f"{', '.join(sorted({l for l, _ in votes[other]}))} point to {_fmt_offset(other)} - "
                            "travel, relocation, a VPN, or a different person", "info", 0.6))
    return out


# ----------------------------------------------------------------------------- birth year

BORN_TITLE = re.compile(r"\b(born|birth|b-year|year of birth|date of birth|dob|age)\b", re.I)


def _year_of(f: Finding) -> int | None:
    """The birth year a finding states: 'born 1990', '1990-04', '14 Apr 1990', or an age with the date it was read."""
    import datetime as dt
    text = str(f.value)
    if re.search(r"\bage\b", f.title, re.I) and not re.search(r"account age", f.title, re.I):
        m = re.fullmatch(r"\s*(\d{1,3})\s*(?:years?)?\s*", text)
        if m and 10 <= int(m.group(1)) <= 110:
            return dt.date.today().year - int(m.group(1))
        return None
    years = [int(y) for y in re.findall(r"\b(19\d\d|20[0-2]\d)\b", text)]
    return years[0] if len(years) == 1 or len(set(years)) == 1 else None


def _birth_year(primary: Entity, findings: list[Finding], doubtful: set[str]) -> list[Finding]:
    """Every source that states a birth year - theses, sport federations, company registers, parliaments, people
    directories, leaked records - voted into one. Years one apart agree (a birth year read from an age is off by one
    half the time); sources that point far elsewhere are named, because they may be about someone else."""
    import datetime as dt
    votes: dict[int, dict[str, float]] = defaultdict(dict)
    for f in findings:
        if f.category in ("summary", "insight") or str(f.target) in doubtful or f.confidence < 0.4:
            continue
        if not BORN_TITLE.search(f.title) or re.search(r"account|created|joined|registered", f.title, re.I):
            continue
        y = _year_of(f)
        if not y or not 1900 <= y <= dt.date.today().year - 5:
            continue
        label = re.sub(r"\s*\b(born|birth year|birth date|date of birth|b-year|year of birth|age)\b.*$", "", f.title,
                       flags=re.I).strip(" ,:-") or f.source
        votes[y][label] = max(votes[y].get(label, 0.0), f.confidence)
    if not votes:
        return []

    def support(year):
        near = {**votes.get(year - 1, {}), **votes.get(year + 1, {})}
        return sum(votes[year].values()) + 0.5 * sum(near.values())
    best = max(votes, key=lambda y: (support(y), len(votes[y])))
    agree = {**votes[best], **votes.get(best - 1, {}), **votes.get(best + 1, {})}
    p = 1.0
    for w in agree.values():
        p *= 1 - min(0.9, w)
    conf = round(min(0.95, 1 - p), 3)
    age = dt.date.today().year - best
    value = f"{best} (about {age - 1}-{age} years old) - from {', '.join(sorted(agree))}"
    out = [Finding(category="summary", title="Born", value=value, source="correlation", target=primary,
                   confidence=conf, sources=set(agree) or {"correlation"},
                   data={"year": best, "evidence": {str(y): sorted(v) for y, v in sorted(votes.items())}})]
    other = {y: v for y, v in votes.items() if abs(y - best) > 1}
    if other:
        out.append(_insight(primary, "Birth years disagree",
                            f"Most sources give {best}; " + "; ".join(f"{', '.join(sorted(v))} give{'' if len(v) > 1 else 's'} {y}"
                                                                     for y, v in sorted(other.items()))
                            + " - possibly about someone else of the same name", "info", 0.6))
    return out


# ----------------------------------------------------------------------------- associates

def _associates(primary: Entity, findings: list[Finding], doubtful: set[str]) -> list[Finding]:
    """People the subject interacts with on more than one platform are their real circle - one-platform mentions
    are noise. Also the people named next to the subject in company and power-network records."""
    seen: dict[str, dict] = {}
    for f in findings:
        if f.category not in ("associate", "relationship") or str(f.target) in doubtful or f.confidence < 0.4:
            continue
        raw = re.sub(r"\s*\(\d+x\)\s*$", "", f.value).strip()
        if f.title == "LittleSis profile" or _fold(raw.split(" - ")[0]) == _fold(f.target.value):
            continue                                # the subject's own entry
        if f.category == "relationship":
            raw = raw.split(" - ")[0].strip()
        key = raw.lstrip("@").lower()
        if not key or len(key) > 80:
            continue
        platform = re.sub(r"^(frequently mentions on|tagged / mentioned on)\s+", "", f.title, flags=re.I)
        d = seen.setdefault(key, {"display": raw, "platforms": set(), "targets": set(), "handle": raw.startswith("@"),
                                  "conf": 0.0, "url": f.url})
        d["platforms"].add(platform)
        d["targets"].add(str(f.target))
        d["conf"] = max(d["conf"], f.confidence)
    out = []
    ranked = sorted(seen.values(), key=lambda d: (-len(d["platforms"]), -d["conf"], d["display"]))
    for d in ranked[:12]:
        n = len(d["platforms"])
        if n < 2:
            continue
        piv = [Entity("username", d["display"].lstrip("@"))] if d["handle"] else []
        out.append(Finding(category="summary", title="Close associate", value=f"{d['display']} - on {', '.join(sorted(d['platforms']))}",
                           source="correlation", target=primary, url=d["url"], confidence=min(0.9, 0.55 + 0.12 * n),
                           sources=set(d["platforms"]), pivots=piv, data={"platforms": sorted(d["platforms"])}))
    return out
