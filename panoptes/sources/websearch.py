"""Search engines, news and public records - what an investigator would google.

  * Web search (Bing): exact-phrase queries plus targeted dorks per target type - social profiles,
    documents, news, and government / public-sector sites (country-aware when the country is known).
  * News: Google News and GDELT (worldwide news, including local outlets).
  * Public records: Wikipedia, ORCID and OpenAlex (academics), Interpol red notices, FBI wanted list,
    US FEC political donations (name, city, employer).
Name results are name *matches*: they're scored lower and corroborated by the cooperative cross-check
when they mention something already known about the subject.
"""
from __future__ import annotations

import asyncio
import html as htmlmod
import re
import time
from urllib.parse import quote_plus, urlparse
from xml.etree import ElementTree as ET

import httpx

from panoptes.detect import social_handle
from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source, extract_emails
from panoptes.models import translit

WIKI_HEADERS = {"User-Agent": "PanoptesOSINT/0.4 (https://github.com/panoptes-osint/panoptes) python-httpx"}
GOV_SITES = {
    "": "site:gov OR site:gov.uk OR site:gouv.fr OR site:gc.ca OR site:gov.au OR site:bund.de OR site:europa.eu",
    "IS": "site:island.is OR site:stjornarradid.is OR site:althingi.is OR site:reykjavik.is OR site:gov.is",
    "GB": "site:gov.uk OR site:parliament.uk", "US": "site:gov OR site:courts.gov OR site:state.us",
    "DE": "site:bund.de OR site:bundestag.de", "FR": "site:gouv.fr", "CA": "site:gc.ca OR site:canada.ca",
    "AU": "site:gov.au", "NO": "site:regjeringen.no OR site:stortinget.no", "SE": "site:regeringen.se OR site:riksdagen.se",
    "DK": "site:ft.dk OR site:borger.dk", "FI": "site:valtioneuvosto.fi OR site:eduskunta.fi", "NL": "site:overheid.nl",
}


# the queries that matter most for a name are asked of every engine that answers, not only the first free one
ASK_EVERY = {"Web mention", "Web mention (no accents)", "Web mention (declined)", "Local web",
             "Web mention (patronymic spelled the other way)"}
PAGES_READ = 45                # result pages opened per name to see whether they name the person


async def web_search(ctx: Context, query: str) -> list[dict]:
    """Best available engine (keyed, or the first keyless one that isn't blocking) - see panoptes.search."""
    from panoptes.search import search
    return await search(ctx, query)


async def bing(ctx: Context, query: str, count: int = 30) -> list[dict]:
    """Kept for compatibility: any engine will do."""
    return await web_search(ctx, query)


COUNTRY_LANG = {"IS": "is", "NO": "no", "SE": "sv", "DK": "da", "FI": "fi", "DE": "de", "AT": "de", "FR": "fr",
                "ES": "es", "IT": "it", "PT": "pt-PT", "BR": "pt-BR", "NL": "nl", "PL": "pl", "CZ": "cs", "RU": "ru",
                "UA": "uk", "TR": "tr", "JP": "ja", "KR": "ko", "GB": "en-GB", "IE": "en-IE", "CA": "en-CA", "AU": "en-AU"}


def _ascii(s: str) -> str:
    import unicodedata
    return unicodedata.normalize("NFKD", translit(s)).encode("ascii", "ignore").decode()


def _mentions(text: str, term: str) -> bool:
    t = re.sub(r"\s+", " ", text.lower())
    return term.lower() in t


def _central(entity: Entity, ctx: Context) -> bool:
    """Worth a round of field searches: something you searched for, or a lead already tied to the subject. Every
    query costs engine patience, and namesakes' hobbies are nobody's business here."""
    if ctx.report is None:
        return True
    depth = next((d for e, d, _ in list(ctx.report.entities.values()) if e.key() == entity.key()), 0)
    return depth == 0 or ctx.report.meta.get("trust", {}).get(str(entity), 0) >= 0.8


def FIELD_QUERIES(q: str, kind: str) -> list[tuple[str, str]]:
    """Where a person's pursuits show up, one short query per field (engines mangle long OR-lists): sport and results,
    competitions, school and research, hobbies, work, and the people around them."""
    if kind == "name":
        return [("Sports & results", f'{q} (results OR ranking OR "personal best" OR tournament OR league OR roster)'),
                ("Sports sites", f'{q} (site:worldathletics.org OR site:transfermarkt.com OR site:eliteprospects.com '
                                 f'OR site:procyclingstats.com OR site:parkrun.com OR site:strava.com)'),
                ("Competitions", f'{q} (site:chess-results.com OR site:ratings.fide.com OR site:worldcubeassociation.org '
                                 f'OR site:kaggle.com OR site:devpost.com OR site:open.kattis.com OR site:codeforces.com OR olympiad OR hackathon)'),
                ("Hackathons", f'{q} (hackathon OR site:devpost.com OR site:ethglobal.com OR site:devfolio.co OR site:unstop.com OR '
                               f'site:lablab.ai OR site:taikai.network OR site:hackster.io OR site:hackerearth.com)'),
                ("Large competitions", f'{q} (championship OR "world cup" OR "robocup" OR "first robotics" OR "science fair" OR ISEF OR ICPC OR '
                                       f'"model united nations" OR debating OR eurovision OR medal OR finalist)'),
                ("School & research", f'{q} (site:researchgate.net OR site:academia.edu OR site:orcid.org OR '
                                      f'site:scholar.google.com OR thesis OR dissertation)'),
                ("School & study", f'{q} (yearbook OR alumni OR graduated OR graduation OR scholarship OR "dean\'s list" OR valedictorian)'),
                ("Courts & police", f'{q} (court OR charged OR arrested OR convicted OR sentenced OR indicted OR lawsuit)'),
                ("Hobbies", f'{q} (site:goodreads.com OR site:letterboxd.com OR site:inaturalist.org OR '
                            f'site:boardgamegeek.com OR site:flickr.com OR site:deviantart.com)'),
                ("Work", f'{q} (site:linkedin.com/in OR site:xing.com OR site:theorg.com OR site:crunchbase.com OR '
                         f'staff OR employee OR team)'),
                ("Work before now", f'{q} (former OR formerly OR appointed OR joined OR "previously worked" OR resigned OR retired OR founder OR "managing director")'),
                ("Organisations", f'{q} ("board member" OR trustee OR treasurer OR chairman OR volunteer OR association OR foundation OR union OR "member of")'),
                ("Questions & writing", f'{q} (site:quora.com OR site:medium.com OR site:substack.com OR site:stackexchange.com OR '
                                        f'site:stackoverflow.com OR site:wattpad.com OR site:archiveofourown.org)'),
                ("Talks & podcasts", f'{q} (site:ted.com OR site:podcasts.apple.com OR site:open.spotify.com OR site:speakerdeck.com OR '
                                     f'site:slideshare.net OR speaker OR podcast OR interview)'),
                ("Races & events", f'{q} (site:athlinks.com OR site:runsignup.com OR site:my.raceresult.com OR site:timataka.net OR '
                                   f'site:meetup.com OR site:eventbrite.com OR marathon OR triathlon)'),
                ("Fundraisers, reviews & petitions", f'{q} (site:gofundme.com OR site:justgiving.com OR site:kickstarter.com OR '
                                                     f'site:indiegogo.com OR site:change.org OR site:tripadvisor.com OR site:trustpilot.com)'),
                ("Patents & books", f'{q} (site:patents.google.com OR inventor OR site:books.google.com OR site:goodreads.com/author OR '
                                    f'site:openlibrary.org OR author)'),
                ("Travels", f'{q} (travelled OR traveled OR "exchange student" OR "study abroad" OR erasmus OR expedition OR '
                            f'"volunteered in" OR "lived in" OR "moved to" OR trip)'),
                ("Boats & vehicles", f'{q} (boat OR yacht OR skipper OR "race car" OR rally OR pilot OR aircraft OR truck)'),
                ("People around them", f'{q} (obituary OR wedding OR "son of" OR "daughter of" OR married OR '
                                       f'members OR committee OR board)')]
    if kind == "username":
        return [("Competition profile", f'{q} (site:codeforces.com OR site:atcoder.jp OR site:kaggle.com OR '
                                        f'site:leetcode.com OR site:lichess.org OR site:chess.com OR site:speedrun.com)'),
                ("Hobby profile", f'{q} (site:goodreads.com OR site:letterboxd.com OR site:myanimelist.net OR '
                                  f'site:discogs.com OR site:last.fm OR site:boardgamegeek.com OR site:strava.com)'),
                ("Sports / results mention", f'{q} (results OR ranking OR tournament OR league OR team)'),
                ("Questions & forums", f'{q} (site:quora.com OR site:stackexchange.com OR site:stackoverflow.com OR site:disqus.com OR '
                                       f'site:medium.com OR site:news.ycombinator.com)')]
    if kind == "email":
        return [("Lists, rosters & results", f'{q} (members OR participants OR results OR roster OR committee OR '
                                             f'attendees)'),
                ("School & research", f'{q} (site:researchgate.net OR site:academia.edu OR site:orcid.org OR '
                                      f'filetype:pdf)')]
    return []


LEGAL_SUFFIXES = ["ehf", "hf", "Ltd", "Inc", "LLC", "GmbH", "AB", "AS", "ApS", "Oy", "BV", "SARL", "SRL", "Pty"]
# The company forms people in each country actually use - one short query each beats one long OR-query, which
# search engines quietly mangle.
COUNTRY_SUFFIXES = {"IS": ["ehf", "hf"], "NO": ["AS"], "SE": ["AB"], "DK": ["ApS"], "FI": ["Oy"], "DE": ["GmbH"],
                    "AT": ["GmbH"], "CH": ["GmbH", "AG"], "GB": ["Ltd"], "IE": ["Ltd"], "US": ["LLC", "Inc"],
                    "CA": ["Inc"], "AU": ["Pty Ltd"], "NZ": ["Ltd"], "NL": ["BV"], "BE": ["BV"], "FR": ["SARL", "SAS"],
                    "IT": ["SRL"], "ES": ["SL"], "PT": ["Lda"], "PL": ["sp. z o.o."], "EE": ["OÜ"], "LV": ["SIA"],
                    "LT": ["UAB"], "CZ": ["s.r.o."], "SK": ["s.r.o."], "IN": ["Pvt Ltd"], "SG": ["Pte Ltd"]}
COMPANY_IN_TEXT = re.compile(     # capitalised words + a legal suffix (only the suffix ignores case)
    r"(?<![\w&'’.\-])((?:[A-ZÀ-ÖØ-Þ0-9][\w&'’.\-]*\s+){1,4}"
    r"(?i:ehf|hf|slf|sf|ltd|limited|inc|llc|gmbh|ab|as|asa|aps|a/s|oy|oyj|bv|nv|sarl|sas|srl|spa|plc|pty ltd))\.?"
    r"(?=[\s,;:)|]|$)")


def companies_in(text: str, person: str) -> list[str]:
    """Company names with a legal suffix ('Acme ehf.', 'Blue Ocean Labs Ltd') in text that also names the person."""
    folded = text.lower()
    if not all(p.lower() in folded for p in person.split()[:1]) or person.split()[-1].lower() not in folded:
        return []
    out = []
    for m in COMPANY_IN_TEXT.finditer(text):
        before = text[max(0, m.start() - 24):m.start()] + m.group(1)[:12]
        if re.search(r"©|\(c\)|copyright|^\W*(19|20)\d\d\b", before, re.I) or re.match(r"\W*(19|20)\d\d\b", m.group(1)):
            continue                    # '© 2026 Example LLC': whose website it is, not who the person works with
        name = re.sub(r"\s+", " ", m.group(1)).strip(" .")
        words = name.split()
        while words and words[0].lower() in ("the", "and", "of", "in", "at", "for", "by", "with", "a", "an"):
            words = words[1:]
        if words and words[-1] in ("as", "As", "ab", "spa", "Spa", "sas"):
            continue                    # 'visited Norway as prime minister', 'Harbour Spa': words, not company forms
        if len(words) >= 2:
            out.append(" ".join(words))
    return list(dict.fromkeys(out))[:5]


def company_site(url: str, company: str) -> str | None:
    """The domain of a result that is the company's own website: its name is the domain's name."""
    from panoptes.models import _base_domain
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return None
    label = _base_domain(host).split(".")[0].replace("-", "")
    words = [w for w in re.findall(r"[a-z0-9]+", company.lower()) if w not in LEGAL_WORDS]
    joined = "".join(words)
    if len(joined) >= 4 and (label == joined or (label.startswith(joined) and len(label) - len(joined) <= 9)):
        return _base_domain(host)
    return None


LEGAL_WORDS = {"ehf", "hf", "slf", "sf", "ltd", "limited", "inc", "llc", "gmbh", "ab", "as", "asa", "aps", "oy", "bv",
               "sarl", "srl", "plc", "pty", "the", "co", "company", "corp"}


class WebSearchSource(Source):
    name = "web-search"
    slow = True
    kinds = ("username", "email", "name", "phone", "company", "vin", "plate", "aircraft", "flight", "ship")
    option = "websearch"
    description = "Search-engine queries & dorks: exact mentions, social profiles, documents, news and government sites"

    def queries(self, entity: Entity, country: str | None) -> list[tuple[str, str]]:
        from panoptes.names import respelled
        v = respelled(entity.value) if entity.kind == "name" else entity.value      # every query in the right spelling
        q = f'"{v}"'
        if entity.kind == "username":
            return [("Web mention", q), ("Social / forum mention",
                    f'{q} (site:reddit.com OR site:x.com OR site:twitter.com OR site:instagram.com OR site:tiktok.com '
                    f'OR site:youtube.com OR site:facebook.com OR site:linkedin.com OR site:discord.com OR site:steamcommunity.com)'),
                    ("Code / paste mention", f'{q} (site:github.com OR site:gitlab.com OR site:pastebin.com OR site:gist.github.com)')]
        if entity.kind == "email":
            return [("Web mention", q), ("Document mention", f"{q} (filetype:pdf OR filetype:doc OR filetype:xls OR filetype:txt)")]
        if entity.kind in ("phone", "vin"):
            return [("Web mention", q)]
        if entity.kind == "plate":
            from panoptes.plates import spellings
            forms = " OR ".join(f'"{w}"' for w in spellings(v))
            return [("Web mention", f"({forms}) (car OR vehicle OR plate OR registration OR sale OR stolen)")]
        if entity.kind == "ship":
            if re.match(r"[A-Z]{2}:", v):
                return []                      # a register's own number says nothing to a search engine
            return [("Web mention", f"{q} (ship OR boat OR yacht OR vessel OR skipper)")]
        if entity.kind == "aircraft":
            return [("Web mention", f"{q} (aircraft OR plane OR owner OR flight)")]
        if entity.kind == "flight":
            return [("Web mention", q if " " in v else f"{q} flight"),
                    ("Someone aboard", f'{q} (passenger OR passengers OR "on board" OR aboard OR "my flight" OR "flew on")')]
        gov = GOV_SITES.get(country or "", GOV_SITES[""])
        out = [("Web mention", q), ("Social profile", f"{q} (site:linkedin.com OR site:facebook.com OR site:instagram.com "
                                                      f"OR site:x.com OR site:tiktok.com)"),
               ("Government / public sector", f"{q} ({gov})"),
               ("Document", f"{q} (filetype:pdf OR filetype:doc OR filetype:docx OR filetype:xlsx)")]
        if country:
            from panoptes.sources.localpress import local_queries
            out.append(("Local web", f"{q} site:.{country.lower()}"))
            out += local_queries(q, country)
        from panoptes import scripts
        if entity.kind == "name" and scripts.script_of(v) != "latin":
            out += [("Web mention (in Latin letters)", f'"{x}"') for x in scripts.latin_forms(v)[:2]]
        elif entity.kind == "name":
            out += [("Web mention (in Cyrillic)", f'"{x}"') for x in scripts.home_forms(v, country)]
        if _ascii(v) != v and len(_ascii(v)) >= len(v) - 1:
            out.append(("Web mention (no accents)", f'"{_ascii(v)}"'))
        from panoptes.names import written_forms
        for label, form in written_forms(v, country):
            out.append((label, f'"{form}"'))
        if entity.kind == "name" and v != entity.value:
            out.append(("Web mention (as typed)", f'"{entity.value}"'))
        return out

    def deep_queries(self, entity: Entity, ctx: Context) -> list[tuple[str, str]]:
        """Extra queries when search is cheap (an API key or the local browser): the target combined with what's
        already established about the subject - a handle with the real name, a name with the home town - finds
        pages about *this* person rather than namesakes, and pages that list their contact details."""
        from panoptes.names import respelled
        v = respelled(entity.value) if entity.kind == "name" else entity.value
        q = f'"{v}"'
        out: list[tuple[str, str]] = []
        if entity.kind == "username":
            out += [("Handle mention", f'"@{v}"'),
                    ("Gaming mention", f'{q} (site:steamcommunity.com OR site:faceit.com OR site:tracker.gg OR '
                                       f'site:op.gg OR site:namemc.com OR site:speedrun.com OR site:chess.com OR site:roblox.com)'),
                    ("Document mention", f'{q} (filetype:pdf OR filetype:txt OR filetype:csv OR filetype:xls)')]
        elif entity.kind == "email":
            local, domain = v.split("@", 1) if "@" in v else (v, "")
            out += [("Social / forum mention", f'{q} (site:reddit.com OR site:x.com OR site:facebook.com OR '
                                               f'site:linkedin.com OR site:github.com OR site:youtube.com)'),
                    ("Code / paste mention", f'{q} (site:github.com OR site:gitlab.com OR site:pastebin.com)')]
            if domain:
                out.append(("Email written out", f'"{local} at {domain.split(".")[0]}"'))
        elif entity.kind == "company":
            kb = ctx.knowledge
            places = list(dict.fromkeys(p.split(",")[0].strip() for p in (kb.trusted_values("location") if kb else [])))
            out += [("Company + place", f'{q} "{p}"') for p in places[:2] if p]
        elif entity.kind == "name":
            cc = ctx.knowledge.country_code() if ctx.knowledge else None
            out += [("Companies & ventures", f'{q} {suffix}') for suffix in COUNTRY_SUFFIXES.get(cc or "", ["Ltd", "Inc"])]
            out += [("CV / résumé", f'{q} (cv OR resume OR "curriculum vitae" OR portfolio)'),
                    ("Contact details", f'{q} ("@gmail.com" OR "@outlook.com" OR "@hotmail.com" OR "@yahoo.com" OR '
                                        f'"@icloud.com" OR phone OR contact)'),
                    ("Gaming / community", f'{q} (site:steamcommunity.com OR site:discord.com OR site:twitch.tv OR '
                                           f'site:reddit.com OR site:fandom.com)')]
            out += FIELD_QUERIES(q, "name") if _central(entity, ctx) else []
        if entity.kind in ("username", "email") and _central(entity, ctx):
            out += FIELD_QUERIES(q, entity.kind)
        elif entity.kind == "phone":
            from panoptes.phones import writings
            forms = " OR ".join(f'"{w}"' for w in writings(v, ctx.knowledge.country_code() if ctx.knowledge else None)[:3])
            out += [("Clubs, teams & listings", f'({forms}) (club OR team OR coach OR association OR listing OR contact)')]
        return out

    async def search(self, entity: Entity, ctx: Context):
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return  # don't spend search-engine quota on guessed leads
        import asyncio
        from panoptes.search import capacity
        country = ctx.knowledge.country_code() if ctx.knowledge else None
        if not country and ctx.shared.get("likely-country"):
            country = ctx.shared["likely-country"]
        seen, empty = set(), 0
        unseen: list[tuple[str, str, dict]] = []             # results whose few lines don't show the name
        queries = self.queries(entity, country)
        if capacity(ctx) in ("high", "local") or self.stage == "late":
            queries += self.deep_queries(entity, ctx)

        async def one(label, query):
            from panoptes.search import search_every
            return label, query, await (search_every if label in ASK_EVERY and entity.kind == "name" else web_search)(ctx, query)

        # every query starts at once; the search layer paces each engine and spreads queries across engines
        tasks = [asyncio.ensure_future(one(label, query)) for label, query in queries]
        read_pages: list[str] = []
        found_site = False
        for fut in asyncio.as_completed(tasks):
            label, query, results = await fut
            ctx.touch()
            if entity.kind == "name":
                # snippets are often just a title: the pages themselves are read for the companies named there
                read_pages += [r["url"] for r in results[:4] if r.get("url") and _mentions(f"{r['title']} {r['url']}",
                                                                                          entity.value.split()[-1])]
            empty += not results
            if not results and label == "Web mention" and not ctx.shared.get("search-throttle-warned"):
                ctx.shared["search-throttle-warned"] = True
                from panoptes.search import capacity
                tip = ("search engines may be asking for captchas - keep captcha_help = ask in Settings > Local search"
                       if capacity(ctx) == "local" else "install Chrome, Edge or Brave for local search, or add a "
                       "brave_api_key in Settings")
                ctx.log(f"web-search: no search engine returned results for '{entity.value}' ({tip})", "warning")
            for res in results:
                url = res["url"]
                if not url or url in seen:
                    continue
                seen.add(url)
                text, partial = f"{res['title']} {res['snippet']}", False
                if entity.kind == "phone":
                    # the number on its own, in any writing of it: not inside a product code, an order number or a link ID
                    from panoptes.phones import mentions as _number_in
                    exact = _number_in(text, entity.value, country)
                elif entity.kind == "plate":
                    from panoptes.plates import spellings
                    exact = any(re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", text, re.I) for w in spellings(entity.value))
                else:
                    exact = _mentions(text, entity.value) or _mentions(url, entity.value.replace(" ", ""))
                    if not exact and entity.kind == "name":
                        from panoptes.names import named_in
                        exact = named_in(text, entity.value, country)
                        partial = exact == "partial"
                if not exact and entity.kind == "name":
                    unseen.append((label, query, res))
                if not exact:
                    continue  # engines silently drop quotes when throttled - a result without the term is noise
                handle = social_handle(url)
                piv = [Entity("username", handle)] if handle and handle.lower() != entity.value.lower() and entity.kind != "name" else []
                piv += [Entity("email", e) for e in extract_emails(text) if e != entity.value.lower()][:3]
                if entity.kind == "name":
                    for comp in companies_in(text, entity.value):
                        yield Finding(category="company", title="Company named with this person", value=comp,
                                      source=self.name, target=entity, confidence=0.5, url=url,
                                      data={"page_title": res["title"], "snippet": res["snippet"][:300]},
                                      pivots=[Entity("company", comp)])
                site = company_site(url, entity.value) if entity.kind == "company" else None
                conf_here = None
                if entity.kind == "company" and ctx.knowledge:
                    # A company name is shared all over the world: a result that matches the subject's place (named,
                    # or on that country's domain) is about this one; others are probably namesakes.
                    from panoptes.knowledge import COUNTRIES
                    cc = (ctx.knowledge.country_code() or "").lower()
                    places = [p.split(",")[0].strip().lower() for p in ctx.knowledge.trusted_values("location")]
                    places += [n for n, c in COUNTRIES.items() if c.lower() == cc]
                    host = (urlparse(url).hostname or "").lower()
                    local = (label == "Company + place" or (cc and host.endswith("." + cc))
                             or any(p and p in text.lower() for p in places))
                    if cc or places:
                        conf_here = 0.6 if local else 0.3
                        if not local:
                            site = None          # not following a namesake's website
                if site:
                    piv = piv + [Entity("domain", site)]
                    label = "Company website (likely)"
                    found_site = True
                yield Finding(category="web", title=label, value=url, url=url, source=self.name, target=entity,
                              sources={res.get("engine", "web")},
                              confidence=conf_here if conf_here is not None else 0.35 if partial else
                              (0.6 if entity.kind in ("username", "email", "phone") else 0.5) if exact else 0.35,
                              data={"page_title": res["title"], "snippet": res["snippet"][:400], "query": query,
                                    "site": urlparse(url).hostname, "date": res.get("date")},
                              pivots=piv if exact else [])
                if entity.kind == "name" and not partial and (f := self._school(entity, text, url, res["title"], country)):
                    yield f
        if unseen:
            async for f in self._read_unseen(ctx, entity, unseen, country):
                yield f
        if read_pages:
            async for f in read_for_ventures(ctx, entity, read_pages, self.name):
                yield f
        if entity.kind == "company" and not found_site:
            f = await guess_company_site(ctx, entity, self.name)
            if f:
                yield f


    async def _read_unseen(self, ctx: Context, entity: Entity, results: list[tuple[str, str, dict]], country: str | None):
        """An engine that was asked for a name and gives a page often shows other lines of it. A list of contestants, a class or a board
        names somebody far down: the page is opened, and it counts when the name is there."""
        import asyncio
        from panoptes.sources.pagefacts import page_words
        from panoptes.sources.social_direct import social_platform
        words = [w for w in (_ascii(x).lower() for x in entity.value.split()) if len(w) > 2]

        def promise(item):
            label, _q, res = item
            text, host = _ascii(f"{res['title']} {res['snippet']} {res['url']}").lower(), urlparse(res["url"]).hostname or ""
            return (label in ASK_EVERY or label.startswith("Web mention")) * 2 + sum(w in text for w in words) * 2 \
                + bool(country and host.endswith("." + country.lower()))
        ranked = sorted((x for x in results if promise(x)), key=promise, reverse=True)[:PAGES_READ]
        gate = asyncio.Semaphore(8)

        async def look(item):
            url = item[2]["url"]
            if social_platform(url):
                return item, None, "", ""                  # closed to visitors: only what the engine says of it
            async with gate:
                title, text = await page_words(ctx, url)
                ctx.touch()
            if not text:
                return item, None, "", ""
            return item, _names_them(text, entity.value, country), title, _around(text, entity.value, country)
        for fut in asyncio.as_completed([look(x) for x in ranked]):
            (label, query, res), how, title, around = await fut
            url, note = res["url"], ""
            if how is None:
                # the address or title carries part of the name, and the engine gave it for the whole name: worth a look, no more
                last = urlparse(url).path.lower() + " " + _ascii(res["title"]).lower()
                if not (label.startswith("Web mention") and social_platform(url) and any(w in last for w in (words[0], words[-1]))):
                    continue
                note = "the search engine gave this page for the name; the page itself can't be read without signing in"
            yield Finding(category="web", title=label, value=url, url=url, source=self.name, target=entity,
                          sources={res.get("engine", "web")}, confidence={"full": 0.55, "partial": 0.35}.get(how or "", 0.3),
                          data={k: v for k, v in {"page_title": title or res["title"], "snippet": around or res["snippet"][:400], "query": query,
                                                  "site": urlparse(url).hostname, "date": res.get("date"), "note": note,
                                                  "read_on_page": bool(how)}.items() if v})
            if how == "full" and (f := self._school(entity, around, url, title, country)):
                yield f

    def _school(self, entity: Entity, text: str, url: str, title: str, country: str | None) -> Finding | None:
        school = school_beside(text, entity.value, country)
        if not school:
            return None
        year = re.search(r"\b(?:19|20)\d\d\b", f"{title} {urlparse(url).path} {text[:400]}")
        return Finding(category="profile", title="Education (school named with them)", value=school, url=url, source=self.name, target=entity,
                       confidence=0.5, data={"page_title": title[:200], "snippet": text[:400], "date": year[0] if year else "", "method": "name match"})


SCHOOL_WORD = (r"(?:\w*(?:skól(?:i|inn|a|anum|ans)|skole|skola|skolan|koulu|lukio|schule|school)|college|university|universit\w+|universidad\w*|"
               r"uniwersytet\w*|politechnik\w+|gymnasium|gimnazjum|lycée|liceo|liceum|colegio|instituto?|academy|akademi\w*|polytechnic)")
# what newspapers and result lists write for the schools everybody there knows
SCHOOL_LETTERS = {"IS": {"MR": "Menntaskólinn í Reykjavík", "MH": "Menntaskólinn við Hamrahlíð", "MA": "Menntaskólinn á Akureyri",
                         "MS": "Menntaskólinn við Sund", "MK": "Menntaskólinn í Kópavogi", "ML": "Menntaskólinn að Laugarvatni",
                         "MÍ": "Menntaskólinn á Ísafirði", "ME": "Menntaskólinn á Egilsstöðum", "MB": "Menntaskóli Borgarfjarðar",
                         "VÍ": "Verslunarskóli Íslands", "FB": "Fjölbrautaskólinn í Breiðholti", "FG": "Fjölbrautaskólinn í Garðabæ",
                         "FSu": "Fjölbrautaskóli Suðurlands", "FÁ": "Fjölbrautaskólinn við Ármúla", "HR": "Háskólinn í Reykjavík", "HÍ": "Háskóli Íslands"}}


def school_beside(text: str, name: str, country: str | None = None) -> str | None:
    """The school written straight after a person's name: 'Jane Testman, Sample School' or 'Jane Testman (Sample School)'. In a list where
    the next line is somebody else's school ('Jane Testman. Other School') nothing can be told, so nothing is said."""
    from panoptes.names import respelled, written_forms
    flat = " ".join(text.split())
    forms = {name, respelled(name), _ascii(name), *(f for label, f in written_forms(name, country) if "(without" not in label)}
    letters = SCHOOL_LETTERS.get(country or "", {})
    for at in re.finditer(r"(?<!\w)(?:" + "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True) if f) + r")(?!\w)", flat, re.I):
        rest = flat[at.end():at.end() + 90]
        short = re.match(r"\s*[,(]?\s*(" + "|".join(map(re.escape, letters)) + r")(?![\w])", rest) if letters else None
        if short:
            return letters[short[1]]
        after = re.match(r"\s*(?:,|\(|\s(?:from|of|at|frá|úr|við)\s)\s*([^,.;()|0-9]{4,70})", rest)
        if not after:
            continue
        said = re.split(r"\s+(?:og|and|und|et|y|och|who|sem)\s+(?=[A-ZÞÆÖÁÉÍÓÚÝ])|\s[-–]\s", after[1])[0].strip()
        if said[:1].isupper() and len(said.split()) <= 8 and re.search(rf"(?<!\w){SCHOOL_WORD}(?!\w)", said, re.I):
            return school_name(said)
    return None


def school_name(said: str) -> str:
    """'Menntaskólanum í Reykjavík' is 'Menntaskólinn í Reykjavík'."""
    return re.sub(r"skólanum\b", "skólinn", re.sub(r"skóla\b", "skóli", said.strip()))


def page_title(page: str) -> str:
    return htmlmod.unescape(re.sub(r"\s+", " ", (re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I) or ["", ""])[1])).strip()


def _names_them(text: str, name: str, country: str | None) -> str | None:
    """"full" or "partial" when the text names the person: as typed, without accents, declined or in the right spelling."""
    from panoptes.names import named_in
    flat = " ".join(text.split())
    if any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", b, re.I) for a, b in ((name, flat), (_ascii(name), _ascii(flat))) if a):
        return "full"
    return named_in(flat, name, country)


def _pdf_text(data: bytes) -> str:
    """The words of a document's first 60 pages; nothing when it can't be read."""
    import io
    import logging
    if len(data) > 25_000_000:
        return ""
    logging.getLogger("pypdf").setLevel(logging.ERROR)
    try:
        from pypdf import PdfReader
        return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages[:60])
    except Exception:                            # damaged and protected files raise anything at all
        return ""


def _around(text: str, name: str, country: str | None) -> str:
    """The words on a page around the first place it names the person."""
    flat, first = " ".join(text.split()), name.split()[0][:4].lower()
    for m in re.finditer(re.escape(first), flat, re.I):
        if _names_them(flat[m.start():m.start() + 90], name, country):
            return flat[max(0, m.start() - 160):m.start() + 260].strip()
    return ""


async def guess_company_site(ctx: Context, entity: Entity, source: str) -> Finding | None:
    """No search result was the company's own site: try the domains a company of that name would have (its name
    on the subject's country domain, then .com) and keep one whose page names the company."""
    import httpx
    from panoptes.sources.sitereader import page_text
    words = [w for w in re.findall(r"[a-z0-9]+", _ascii(entity.value).lower()) if w not in LEGAL_WORDS]
    if not words or len("".join(words)) < 4:
        return None
    cc = (ctx.knowledge.country_code() or "").lower() if ctx.knowledge else ""
    labels = list(dict.fromkeys(["".join(words), "-".join(words)]))
    tlds = [t for t in (cc, "com") if t]
    for tld in tlds:
        for label in labels:
            domain = f"{label}.{tld}"
            for url in (f"https://{domain}/", f"https://www.{domain}/"):
                try:
                    r = await ctx.get(url, timeout=8)
                except httpx.HTTPError:
                    continue
                if r.status_code >= 400:
                    continue
                html = r.text[:600_000]
                text = page_text(html).lower()
                if len(text) < 250:              # a JavaScript site: look at it the way a visitor would
                    from panoptes import browser
                    got = await browser.render(ctx, str(r.url), settle=2.0, timeout=20)
                    if got:
                        text = page_text(got[1]).lower()
                folded = _ascii(text)
                if all(w in folded for w in words):
                    local = bool(cc) and tld == cc
                    return Finding(category="web", title="Company website (found by its name)", value=str(r.url),
                                   url=str(r.url), source=source, target=entity, confidence=0.75 if local else 0.65,
                                   pivots=[Entity("domain", domain)],
                                   data={"how": f"{domain} is named after the company and its page names it"})
                break        # the domain answered but isn't this company: don't try its www twin
    return None


async def read_for_ventures(ctx: Context, entity: Entity, urls: list[str], source: str):
    """Open the pages that name a person and pick out the companies named with them (and, on a page about the
    person, a phone number)."""
    import httpx
    from panoptes.sources.sitereader import page_text, phones
    seen: set[str] = set()
    for url in list(dict.fromkeys(urls))[:8]:
        try:
            r = await ctx.get(url, timeout=min(ctx.options.timeout, 12))
        except httpx.HTTPError:
            continue
        if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
            continue
        html = r.text[:1_000_000]
        text = page_text(html)
        if not _mentions(text, entity.value):
            continue
        title = (re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I) or [None, ""])[1]
        for comp in companies_in(text, entity.value):
            if comp.lower() in seen:
                continue
            seen.add(comp.lower())
            yield Finding(category="company", title="Company named with this person", value=comp, source=source,
                          target=entity, confidence=0.55, url=url, pivots=[Entity("company", comp)],
                          data={"page_title": re.sub(r"\s+", " ", title).strip()[:200]})
        if _mentions(title, entity.value):        # a page about the person: its phone number is probably theirs
            for p in sorted(phones(html, text))[:2]:
                if p not in seen:
                    seen.add(p)
                    yield Finding(category="phone", title="Phone on a page about this person", value=p, source=source,
                                  target=entity, confidence=0.5, url=url, pivots=[Entity("phone", p)])


class CorrelatedSearchSource(WebSearchSource):
    """Runs after the accounts are in: the target searched *together with* what's now established about the
    subject. A handle next to the real name, or a name next to the home town, finds pages about this person
    instead of namesakes - often pages nobody would think to look for."""
    name = "web-correlate"
    kinds = ("username", "name", "email")
    stage = "late"
    description = ("Search-engine queries combining what's established: handle + real name, name + handle, "
                   "name + home town, email + name")

    def queries(self, entity: Entity, country: str | None) -> list[tuple[str, str]]:
        return []

    def deep_queries(self, entity: Entity, ctx: Context) -> list[tuple[str, str]]:
        return self.combos(entity, ctx)

    def combos(self, entity: Entity, ctx: Context) -> list[tuple[str, str]]:
        from panoptes.names import respelled
        v = respelled(entity.value) if entity.kind == "name" else entity.value
        q = f'"{v}"'
        kb = ctx.knowledge
        if kb is None:
            return []
        names = [n for n in kb.trusted_values("name") if n.lower() != v.lower() and len(n.split()) >= 2][:2]
        users = [u for u in kb.trusted_values("username") if u.lower() != v.lower() and len(u) >= 4][:3]
        places = list(dict.fromkeys(p.split(",")[0].strip() for p in kb.trusted_values("location")))[:2]
        out: list[tuple[str, str]] = []
        if entity.kind == "username":
            out += [("Handle + real name", f'{q} "{n}"') for n in names]
        elif entity.kind == "name":
            out += [("Name + username", f'{q} "{u}"') for u in users]
            out += [("Name + place", f'{q} "{p}"') for p in places if len(p) > 2 and p.lower() not in v.lower()]
        elif entity.kind == "email":
            out += [("Email + real name", f'{q} "{n}"') for n in names[:1]]
        from panoptes.search import capacity
        return out if capacity(ctx) in ("high", "local") else out[:2]

    async def search(self, entity: Entity, ctx: Context):
        if not self.combos(entity, ctx):
            return
        async for f in super().search(entity, ctx):
            yield f


class NewsSource(Source):
    name = "news"
    slow = True
    kinds = ("name", "company")
    option = "websearch"
    description = "News coverage: Google News and GDELT worldwide news index"

    async def search(self, entity: Entity, ctx: Context):
        if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
            return
        q = f'"{entity.value}"'
        seen = set()
        country = (ctx.knowledge.country_code() if ctx.knowledge else None) or ctx.shared.get("likely-country")
        editions = [("en-US", "US", "US:en")]
        if country and country != "US":
            lang = COUNTRY_LANG.get(country, "en")
            editions.insert(0, (f"{lang}", country, f"{country}:{lang}"))   # local press first
        from panoptes.names import named_in, respelled
        right = respelled(entity.value) if entity.kind == "name" else entity.value
        q = f'"{right}"'
        variants = list(dict.fromkeys([right, _ascii(right), entity.value]))
        for hl, gl, ceid in editions:
            for v in variants:
                try:
                    r = await ctx.get("https://news.google.com/rss/search", params={"q": f'"{v}"', "hl": hl, "gl": gl, "ceid": ceid})
                    root = ET.fromstring(r.text)
                except (httpx.HTTPError, ET.ParseError):
                    continue
                for item in list(root.iter("item"))[:25]:
                    link, title = item.findtext("link"), item.findtext("title") or ""
                    text = title + (item.findtext("description") or "")
                    if link and link not in seen and (
                            _mentions(text, entity.value) or _mentions(_ascii(text), _ascii(entity.value))
                            or entity.kind == "name" and named_in(text, entity.value, country)):
                        seen.add(link)
                        yield Finding(category="news", title=f"News: {item.findtext('source') or 'article'}", value=title[:300],
                                      url=link, source=self.name, target=entity, confidence=0.55,
                                      data={"date": item.findtext("pubDate"), "engine": f"Google News ({gl})",
                                            "note": "name match - confirm it's the same person"})
        async with ctx.lock("gdelt"):  # GDELT allows one request every 5 seconds
            try:
                r = await ctx.get("https://api.gdeltproject.org/api/v2/doc/doc", headers=API_HEADERS,
                                  params={"query": q, "mode": "artlist", "format": "json", "maxrecords": 30, "sort": "datedesc"})
                arts = r.json().get("articles", []) if r.status_code == 200 else []
            except (httpx.HTTPError, ValueError):
                arts = []
            await asyncio.sleep(5.2)
        for a in arts:
            if a.get("url") in seen:
                continue
            seen.add(a.get("url"))
            yield Finding(category="news", title=f"News: {a.get('domain')}", value=a.get("title", "")[:300], url=a.get("url"),
                          source=self.name, target=entity, confidence=0.5,
                          data={"date": a.get("seendate"), "language": a.get("language"), "country": a.get("sourcecountry"),
                                "engine": "GDELT", "note": "name match - confirm it's the same person"})


class PublicRecordsSource(Source):
    name = "public-records"
    kinds = ("name",)
    option = "websearch"
    description = "Wikipedia, ORCID, OpenAlex and Semantic Scholar (academic), Interpol red notices, FBI wanted, US FEC political donations"

    async def search(self, entity: Entity, ctx: Context):
        name = entity.value
        parts = name.split()
        jobs = [self._wikipedia(name, entity, ctx), self._orcid(parts, entity, ctx), self._openalex(name, entity, ctx),
                self._semantic_scholar(name, entity, ctx), self._interpol(parts, entity, ctx), self._fbi(name, entity, ctx), self._fec(name, entity, ctx)]
        for fut in asyncio.as_completed(jobs):
            try:
                for f in await fut:
                    yield f
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                continue

    def _f(self, entity, category, title, value, url, conf, **data):
        return Finding(category=category, title=title, value=str(value)[:600], url=url, source=self.name, target=entity,
                       confidence=conf, data={k: v for k, v in data.items() if v not in (None, "", [])})

    async def _wikipedia(self, name, e, ctx):
        r = await ctx.get("https://en.wikipedia.org/w/api.php", headers=WIKI_HEADERS, params={
            "action": "query", "list": "search", "srsearch": f'"{name}"', "format": "json", "srlimit": 5})
        out = []
        for hit in r.json().get("query", {}).get("search", []):
            exact = hit["title"].lower() == name.lower()
            snippet = htmlmod.unescape(re.sub(r"<[^>]+>", "", hit.get("snippet", "")))
            out.append(self._f(e, "record", "Wikipedia article" if exact else "Wikipedia mention", hit["title"],
                               f"https://en.wikipedia.org/wiki/{quote_plus(hit['title'].replace(' ', '_'))}",
                               0.7 if exact else 0.45, snippet=snippet))
        return out

    async def _orcid(self, parts, e, ctx):
        if len(parts) < 2:
            return []
        r = await ctx.get("https://pub.orcid.org/v3.0/expanded-search/", headers={**API_HEADERS, "Accept": "application/json"},
                          params={"q": f"given-names:{parts[0]} AND family-name:{parts[-1]}", "rows": 5})
        out = []
        for x in r.json().get("expanded-result") or []:
            inst = ", ".join(x.get("institution-name") or [])
            out.append(self._f(e, "record", "ORCID researcher", f"{x.get('given-names')} {x.get('family-names')}"
                               + (f" - {inst}" if inst else ""), f"https://orcid.org/{x['orcid-id']}", 0.5,
                               emails=x.get("email"), note="name match"))
        return out

    async def _openalex(self, name, e, ctx):
        r = await ctx.get("https://api.openalex.org/authors", params={"search": name, "per-page": 5}, headers=API_HEADERS)
        out = []
        for a in r.json().get("results", []):
            if a.get("display_name", "").lower() != name.lower():
                continue
            inst = ", ".join(i.get("display_name", "") for i in (a.get("last_known_institutions") or [])[:2])
            out.append(self._f(e, "record", "Academic author (OpenAlex)", f"{a['display_name']} - {a.get('works_count')} works"
                               + (f", {inst}" if inst else ""), a.get("id"), 0.5, note="name match"))
        return out

    async def _semantic_scholar(self, name, e, ctx):
        """Authors of papers in every field. Only the whole name, accents aside: 'A. Testman' may be anybody."""
        from panoptes.exclude import plain
        r = await ctx.get("https://api.semanticscholar.org/graph/v1/author/search", headers=API_HEADERS,
                          params={"query": name, "fields": "name,affiliations,paperCount,url,homepage", "limit": 10})
        if r.status_code != 200:
            return []
        out = []
        for a in r.json().get("data") or []:
            if plain(a.get("name") or "") != plain(name) or not a.get("paperCount"):
                continue
            inst = ", ".join((a.get("affiliations") or [])[:2])
            out.append(self._f(e, "record", "Academic author (Semantic Scholar)", f"{a['name']} - {a['paperCount']} paper(s)"
                               + (f", {inst}" if inst else ""), a.get("url"), 0.5, homepage=a.get("homepage"), note="name match"))
        return out

    async def _interpol(self, parts, e, ctx):
        if len(parts) < 2:
            return []
        r = await ctx.get("https://ws-public.interpol.int/notices/v1/red", headers=API_HEADERS,
                          params={"forename": parts[0], "name": parts[-1], "resultPerPage": 20})
        out = []
        for n in r.json().get("_embedded", {}).get("notices", []):
            full = f"{n.get('forename', '')} {n.get('name', '')}".strip()
            out.append(self._f(e, "threat", "Interpol red notice (name match)", f"{full} - born {n.get('date_of_birth')}, "
                               f"{', '.join(n.get('nationalities') or [])}", n.get("_links", {}).get("self", {}).get("href"),
                               0.6, severity="high", note="name match only - compare birth date and nationality"))
        return out

    async def _fbi(self, name, e, ctx):
        r = await ctx.get("https://api.fbi.gov/wanted/v1/list", params={"title": name, "pageSize": 10}, headers=API_HEADERS)
        out = []
        for it in r.json().get("items", []):
            if name.lower() in (it.get("title") or "").lower():
                out.append(self._f(e, "threat", "FBI wanted list (name match)", it.get("title"), it.get("url"), 0.6,
                                   severity="high", subjects=it.get("subjects")))
        return out

    async def _fec(self, name, e, ctx):
        parts = name.split()
        if len(parts) < 2:
            return []
        r = await ctx.get("https://api.open.fec.gov/v1/schedules/schedule_a/", headers=API_HEADERS, params={
            "api_key": "DEMO_KEY", "contributor_name": f"{parts[-1]}, {parts[0]}", "per_page": 10, "sort": "-contribution_receipt_date"})
        out = []
        for x in r.json().get("results", []):
            loc = ", ".join(p for p in (x.get("contributor_city"), x.get("contributor_state")) if p)
            out.append(self._f(e, "record", "US political donation (FEC)",
                               f"{x.get('contributor_name')} → {x.get('committee', {}).get('name', '?')} "
                               f"${x.get('contribution_receipt_amount')} ({(x.get('contribution_receipt_date') or '')[:10]})",
                               "https://www.fec.gov/data/receipts/individual-contributions/", 0.5,
                               location=loc, employer=x.get("contributor_employer"), occupation=x.get("contributor_occupation"),
                               note="name match - location/employer help confirm"))
        return out
