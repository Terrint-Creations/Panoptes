"""Reads a website the way a person would, for what it says about its owner.

A personal or small-business site is often the best source there is: the owner's name, what they do, where they
are, the companies and projects they run, a phone number, their social profiles. That information sits on the
About and Contact pages more than the homepage, and many modern sites (portfolio builders, React apps) show no
text at all without JavaScript.

So this source finds the live site (bare domain or www, https or http), renders it in the local browser when the
plain HTML is an empty shell, follows the About / Contact / Team / Impressum links (in several languages), and
extracts:
  * self-descriptions - "I'm a photographer based in Reykjavik", "I run Acme Studio", "founder of X";
  * phone numbers (tel: links and labelled numbers), emails, linked social profiles;
  * schema.org Person / Organization data and the copyright holder.
Ventures become company leads, social links become username leads, phones and emails become pivots.
"""
from __future__ import annotations

import html as htmlmod
import json
import re
from urllib.parse import urljoin, urlparse

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source, extract_emails

ABOUT_WORDS = re.compile(r"\b(about|about[- ]?(me|us)|bio|biography|who[- ]?we[- ]?are|team|staff|crew|people|"
                         r"starfsf[oó]lk|contact|kontakt|impressum|"
                         r"imprint|om[- ]?(oss|mig|os)?|um[- ]?(okkur|mig)|uber[- ]?uns|über[- ]?uns|a[- ]?propos|"
                         r"qui[- ]?sommes|chi[- ]?siamo|sobre[- ]?(mi|nosotros)|quienes[- ]?somos|over[- ]?ons|"
                         r"tietoa|yhteystiedot|hafa[- ]?samband)\b", re.I)
OCCUPATION = re.compile(r"\bI(?:\s+am|['’´]m)\s+an?\s+((?:[A-Za-z\-]+\s+){0,5}?[A-Za-z\-]+?)"
                        r"(?=\s+(?:based|living|located|working|from|in|at|and|with|who)\b|\s*[.,;!\n])", re.I)
PLACE = re.compile(r"\b(?:based|living|located|situated)\s+in\s+((?:[A-Z][\w'’\-]+)(?:[ ,]+[A-Z][\w'’\-]+){0,3})")
# "I run the biggest studio in town, Acme Studio" / "founder of Acme" / "I own Acme Ltd"
VENTURE = re.compile(
    r"\b(?:I|[Ww]e)\s+(?:run|own|founded|co-?founded|started|manage|direct|operate)\s+(?:the\s+|a\s+|an\s+)?"
    r"(?:[a-z][\w'’\-]*\s+){0,12}?(?:[a-z][\w'’\-]*,\s*)?"
    r"([A-Z][\w&'’\-]*(?:\s+(?:[A-Z][\w&'’\-]*|&|of|and))*)"
    r"|\b(?:founder|co-?founder|owner|ceo|director|partner|head)\s+(?:of|at)\s+"
    r"([A-Z][\w&'’\-]*(?:\s+(?:[A-Z][\w&'’\-]*|&|of|and))*)")
PHONE_LABEL = re.compile(r"(?:phone|tel(?:ephone)?|mobile|mob|cell|gsm|sími|simi|telefon|téléphone|telefono|puh|"
                         r"handy|whatsapp)\.?\s*[:\-]?\s*(\+?\(?\d[\d\s\-().]{5,17}\d)", re.I)
# Footer-style postal addresses: "Main Street 15 · Springfield", "Storgata 5, 0155 Oslo", "221 Baker St, London"
ADDRESS = [re.compile(r"^([A-ZÀ-Þ][\w'’.\- ]{2,40}?\s\d{1,4}[a-zA-Z]?)\s*[·,|–-]\s*(\d{3,6}\s+)?([A-ZÀ-Þ][\w'’\- ]{2,30})$"),
           re.compile(r"^(\d{1,5}\s+[A-Z][\w.\- ]{2,40}?\b(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Lane|Ln|Dr|Drive|Way|"
                      r"Court|Ct|Place|Pl|Square|Sq)\.?)\s*,\s*([A-Z][\w .\-]{2,40})$")]
HEADLINE = re.compile(r"\b(on|at|with|the|and|vs|part|episode|chapter|radio|channel|season|volume|top|day|week|must|how|why)\b", re.I)
COPYRIGHT = re.compile(r"(?:©|&copy;|\(c\)|copyright)\s*(?:\d{4}\s*[-–]?\s*\d{0,4})?\s*([A-Z][\w'’\-]+(?:\s+[A-Z][\w'’\-]+){0,3})")
BOILERPLATE = re.compile(r"outdated browser|upgrade your browser|enable javascript|javascript is (disabled|required)|"
                         r"\bcookies?\b|privacy policy|all rights reserved|skip to (main )?content", re.I)
NOT_VENTURE = {"I", "We", "The", "This", "Iceland", "England", "Europe", "America", "Instagram", "Facebook", "Google"}


def page_text(html: str) -> str:
    html = re.sub(r"<(script|style|noscript|template)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    text = htmlmod.unescape(re.sub(r"<(br|/p|/div|/h\d|/li)[^>]*>", "\n", html, flags=re.I))
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def describe(text: str) -> list[tuple[str, str, str]]:
    """(title, value, category) facts from a page's own words about its owner."""
    out: list[tuple[str, str, str]] = []
    for m in OCCUPATION.finditer(text):
        occ = m.group(1).strip(" -")
        if 2 <= len(occ) <= 60 and not re.match(r"(big|huge|great|lot|bit|little)\b", occ, re.I):
            family = re.match(r"(proud\s+)?(husband|wife|father|mother|dad|mom|mum|parent|son|daughter|grand\w+)(?!\w)",
                              occ, re.I)
            out.append(("Family (own words)" if family else "Occupation (own words)", occ, "profile"))
    for m in PLACE.finditer(text):
        out.append(("Based in (own words)", m.group(1).strip(" ,"), "location"))
    for m in VENTURE.finditer(text):
        name = (m.group(1) or m.group(2) or "").strip(" &,")
        name = re.sub(r"\s+(of|and|&)$", "", name)
        if name and name not in NOT_VENTURE and 2 <= len(name) <= 60:
            out.append(("Runs / founded (own words)", name, "company"))
    return list(dict.fromkeys(out))


def phones(html: str, text: str, region: str | None = None) -> set[str]:
    """Numbers a page gives as phone numbers: tel: links, and numbers after a 'Phone:' label that the numbering plan
    allows. A bare number in running text is a product code, an order number or a date as often as a phone."""
    from panoptes import phones as ph
    found = {re.sub(r"[^\d+]", "", t) for t in re.findall(r'href=["\']tel:([^"\']+)', html, re.I)
             if ph.valid(t, region, lenient=True)}
    found |= {re.sub(r"[^\d+]", "", m) for m in ph.find(text, region, labelled_only=True)}
    found = {p for p in found if 7 <= len(p.lstrip("+")) <= 15}
    # the same number with and without its country code is one number: keep the fuller form
    return {p for p in found if not any(q != p and q.endswith(p.lstrip("+")) for q in found)}


def schema_people(html: str) -> list[dict]:
    out = []
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            d = json.loads(block)
        except ValueError:
            continue
        stack = d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []
        for x in stack:
            if isinstance(x, dict) and x.get("@type") in ("Person", "Organization", "LocalBusiness", "ProfessionalService"):
                out.append(x)
    return out


class SiteReaderSource(Source):
    name = "site-reader"
    kinds = ("domain",)
    description = ("Reads a domain's website like a person would (rendering JavaScript sites, following About and "
                   "Contact pages): the owner's own words about who they are, what they do, where, and what they "
                   "run; phones, emails, social profiles and schema.org data")
    max_pages = 5

    async def search(self, entity: Entity, ctx: Context):
        # runs on guessed domains too: a few page loads, and a site listing the subject's own email or phone is
        # how a guess gets tied to them (until then its findings stay under Unverified leads)
        domain = entity.value.lower().removeprefix("www.")
        home = await self._find_live(ctx, domain)
        if not home:
            return
        url, html = home
        pages = [(url, html)]
        for link in self._about_links(url, html)[: self.max_pages - 1]:
            got = await self._page(ctx, link)
            if got:
                pages.append(got)
        seen: set[tuple[str, str]] = set()
        own_host = urlparse(url).hostname or domain
        for page_url, page in pages:
            text = page_text(page)
            base = dict(source=self.name, target=entity, url=page_url)
            for title, value, cat in describe(text):
                if (title, value.lower()) in seen:
                    continue
                seen.add((title, value.lower()))
                pivots = [Entity("company", value)] if cat == "company" else []
                # the owner's own words on their own site: as good as a profile field
                yield Finding(category=cat, title=title, value=value,
                              confidence={"company": 0.9, "location": 0.95}.get(cat, 0.8),
                              pivots=pivots,
                              data={"page": page_url}, **base)
            for p in sorted(phones(page, text)):
                if ("phone", p) not in seen:
                    seen.add(("phone", p))
                    yield Finding(category="phone", title="Phone on website", value=p, confidence=0.8,
                                  pivots=[Entity("phone", p)], **base)
            for email in sorted(extract_emails(page)):
                if ("email", email) not in seen:
                    seen.add(("email", email))
                    yield Finding(category="email", title="Email on website", value=email, confidence=0.85,
                                  pivots=[Entity("email", email)], **base)
            for person in schema_people(page):
                for f in self._schema(person, base):
                    if (f.title, f.value.lower()) not in seen:
                        seen.add((f.title, f.value.lower()))
                        yield f
            m = COPYRIGHT.search(text)
            if m and ("copyright", m.group(1).lower()) not in seen and m.group(1).lower() not in own_host:
                seen.add(("copyright", m.group(1).lower()))
                yield Finding(category="profile", title="Copyright holder", value=m.group(1), confidence=0.6, **base)
            for line in text.splitlines():
                line = line.strip()
                if 8 <= len(line) <= 70:
                    for rx in ADDRESS:
                        m = rx.match(line)
                        if m and not m.group(2) and HEADLINE.search(line) and rx is ADDRESS[0]:
                            continue                     # 'Jane on Radio 4 - Start The Week': a headline with a number in it
                        if m and ("address", line.lower()) not in seen:
                            seen.add(("address", line.lower()))
                            yield Finding(category="location", title="Address on website", value=line,
                                          confidence=0.75, **base)
            about = page_url != url and len(text) > 120
            if about and ("bio", page_url) not in seen:
                seen.add(("bio", page_url))
                body = "\n".join(x for x in text.splitlines() if len(x.split()) >= 4 and not BOILERPLATE.search(x))[:900]
                if body:
                    yield Finding(category="profile", title="About page (own words)", value=body, confidence=0.8,
                                  **base)
            from panoptes.detect import social_handle
            for link in sorted(set(re.findall(r'href=["\'](https?://[^"\']+)', page))):
                h = social_handle(link)
                if h and re.search(r"\.(php|html?|aspx?)$", h):
                    h = None             # facebook.com/profile.php?id=... - a page, not a handle
                if h and ("social", link.lower()) not in seen:
                    seen.add(("social", link.lower()))
                    yield Finding(category="profile", title="Linked social profile", value=link.split("?")[0],
                                  confidence=0.85, pivots=[Entity("username", h)], **{**base, "url": link})

    async def _find_live(self, ctx: Context, domain: str) -> tuple[str, str] | None:
        """The site as a visitor finds it: the bare domain often has no web server while www does."""
        for host in (domain, f"www.{domain}"):
            for scheme in ("https", "http"):
                got = await self._page(ctx, f"{scheme}://{host}/")
                if got:
                    return got
        return None

    async def _page(self, ctx: Context, url: str) -> tuple[str, str] | None:
        try:
            r = await ctx.get(url, timeout=min(ctx.options.timeout, 15))
        except httpx.HTTPError:
            return None
        if r.status_code >= 400:
            from panoptes.browser import walled
            if not walled(r.status_code, r.text[:6000]):
                return None
        html = r.text[:1_500_000]
        final = str(r.url)
        if len(page_text(html)) < 250 or r.status_code >= 400:
            # an empty shell filled in by JavaScript (or a bot wall): render it like a browser would
            from panoptes import browser
            got = await browser.render(ctx, final, settle=2.5, timeout=25)
            if got and len(page_text(got[1])) > len(page_text(html)):
                final, html = got
        return final, html

    @staticmethod
    def _about_links(url: str, html: str) -> list[str]:
        host = urlparse(url).hostname
        out = []
        for href, label in re.findall(r'<a\b[^>]*href=["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
            full = urljoin(url, href)
            if urlparse(full).hostname != host or full.rstrip("/") == url.rstrip("/"):
                continue
            words = f"{urlparse(full).path} {re.sub(r'<[^>]+>', ' ', label)}"
            if ABOUT_WORDS.search(words.replace("/", " ")):
                out.append(full.split("#")[0])
        return list(dict.fromkeys(out))

    def _schema(self, x: dict, base: dict) -> list[Finding]:
        out = []
        kind = x.get("@type")
        if x.get("name"):
            out.append(Finding(category="profile" if kind == "Person" else "company",
                               title="Name (site data)" if kind == "Person" else "Organisation (site data)",
                               value=str(x["name"])[:120], confidence=0.85,
                               pivots=[Entity("name", str(x["name"]))] if kind == "Person" and len(str(x["name"]).split()) >= 2
                               else [Entity("company", str(x["name"]))] if kind != "Person" else [], **base))
        if x.get("jobTitle"):
            out.append(Finding(category="profile", title="Job title (site data)", value=str(x["jobTitle"])[:120],
                               confidence=0.85, **base))
        if x.get("telephone"):
            out.append(Finding(category="phone", title="Phone (site data)", value=str(x["telephone"]), confidence=0.85,
                               pivots=[Entity("phone", str(x["telephone"]))], **base))
        addr = x.get("address")
        if isinstance(addr, dict):
            a = ", ".join(str(addr[k]) for k in ("streetAddress", "postalCode", "addressLocality", "addressCountry")
                          if addr.get(k) and isinstance(addr[k], str))
            if a:
                out.append(Finding(category="location", title="Address (site data)", value=a, confidence=0.85, **base))
        for link in x.get("sameAs") or []:
            if isinstance(link, str):
                out.append(Finding(category="profile", title="Linked profile (site data)", value=link, confidence=0.85,
                                   **{**base, "url": link}))
        return out
