"""Iceland close up, and Britain and Germany by name.

Iceland: what local papers, sports associations and special-interest sites wrote about a person (through the search each
site offers, with the name in all its declined forms), and the public registers of licensed professions. Britain: company
officers, Parliament and court judgments. Germany: politicians at every level."""
from __future__ import annotations

import asyncio
import json
import html as htmlmod
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote

from panoptes.models import Entity, Finding
from panoptes.names import declined, other_middle
from panoptes.sources.base import API_HEADERS
from panoptes.sources.nordic import _PAGES, PAGE_HEADERS, _first, _People, _text, _utf8, mentions
from panoptes.sources.works import same_person

# sites that answer WordPress' open search: host -> what it is
WORDPRESS = {"fri.is": "Icelandic athletics association", "www.golf.is": "Icelandic golf association",
             "www.karfan.is": "Karfan (basketball)", "www.sunnlenska.is": "Sunnlenska", "www.trolli.is": "Trölli",
             "www.fjardarfrettir.is": "Fjarðarfréttir", "www.lifdununa.is": "Lifðu núna",
             "www.utvarpsaga.is": "Útvarp Saga", "kopavogsbladid.is": "Kópavogsblaðið", "legstadaleit.is": "Legstaðaleit",
             "nutiminn.is": "Nútíminn", "frettin.is": "Fréttin", "www.ru.is": "Reykjavík University"}
SLOW = ("nutiminn.is",)                   # takes 20 seconds to answer: the others aren't kept waiting for it
FEEDS = {"skak.is": "Skák.is (chess)", "glatkistan.com": "Glatkistan (music history)"}
MOYA = {"www.akureyri.net": "Akureyri.net", "www.feykir.is": "Feykir"}
REGISTERS = (("getLawyers", "name licenceType", "Lawyer's licence (Iceland)", "https://island.is/logmannaskra"),
             ("getRealEstateAgents", "name location", "Estate agent's licence (Iceland)", "https://island.is/listi-yfir-fasteignasala"),
             ("getBrokers", "name", "Securities licence (Iceland)", "https://island.is/verdbrefamidlarar"),
             ("drivingLicenseTeachersV4", "name", "Driving instructor (Iceland)", "https://island.is/okukennarar"),
             ("getMasterLicences", "licences { name profession dateOfPublication }", "Master craftsman (Iceland)", "https://island.is/meistarabref"),
             ("getJourneymanLicences", "licences { name profession dateOfPublication }", "Journeyman's certificate (Iceland)", "https://island.is/sveinsbref"),
             ("getProfessionRights", "list { name profession }", "Right to work in a certified trade (Iceland)", "https://island.is/leyfi-til-starfa"),
             ("getHomestays", "registrationNumber name address manager city guests rooms", "Lets out a home (Iceland's homestay register)",
              "https://island.is/skraning-heimagistingar"),
             ("getTemporaryEventLicences", "licenceSubType year validFrom licenseHolder licenseResponsible location",
              "Event licence (Iceland)", "https://island.is/leit-i-leyfum"),
             ("getAlcoholLicences", "licenceType year validFrom licenseHolder licenseResponsible location", "Alcohol licence (Iceland)",
              "https://island.is/leit-i-leyfum"),
             ("getBurningPermits", "list { dateFrom licensee responsibleParty place type }", "Bonfire permit (Iceland)", "https://island.is/brennuleyfi"),
             ("getSyslumennAuctions", "office auctionType lotType lotName auctionDate respondent petitioners",
              "Forced sale (Iceland's district commissioners)", "https://island.is/uppbod"))
THIS_YEAR = time.localtime().tm_year
ARGUMENTS = {"getHomestays": [f"(input: {{year: {THIS_YEAR - i}}})" for i in range(2)]}
PEOPLE_FIELDS = ("name", "manager", "licenseHolder", "licenseResponsible", "responsibleParty", "licensee", "respondent")


def _iso(day: str) -> str:
    m = re.fullmatch(r"(\d\d)\.(\d\d)\.(\d{4})", day)
    return f"{m[3]}-{m[2]}-{m[1]}" if m else ""


class IcelandLocalSource(_People):
    name = "iceland-local"
    country = "IS"
    countries = {"IS"}
    description = ("Iceland close up, by name in every declined form: local papers, Reykjavík University's news and Heimildin, Nútíminn and Fréttin, university theses with the author's birth year (Skemman), research (Opin vísindi), the athletics, golf, "
                   "basketball and chess sites, music history, graves, upcoming court hearings, forced sales, homes let to guests "
                   "with their address, certified tradespeople, and the registers of lawyers, estate agents, brokers, "
                   "driving instructors and everybody licensed to work in health care, with date of birth")

    def _hit(self, e, site, title, url, text, when="") -> Finding | None:
        """Kept only when the page really names the person, in whatever case."""
        title, text = _text(title), _text(text)
        if not url or not mentions(f"{title} {text}", e.value):
            return None
        at = next((m.start() for m in re.finditer(re.escape(e.value.split()[0][:4]), text, re.I)
                   if mentions(text[m.start():m.start() + 80], e.value)), 0)
        # the whole name, in any case: all its parts in a row
        whole = len(e.value.split()) > 2 and any(f.lower() in f"{title} {text}".lower() for f in [e.value, *declined(e.value)])
        return self._f(e, "news", f"{site}: {title}"[:160], text[max(0, at - 120):at + 280].strip() or title, url,
                       0.65 if whole else 0.5 if mentions(title, e.value) else 0.42, date=(when or "")[:10])

    async def _each(self, ask, sites) -> list[Finding]:
        """Every site at once; one that fails takes nothing from the others."""
        got = await asyncio.gather(*(ask(h, label) for h, label in sites.items()), return_exceptions=True)
        return [f for part in got if isinstance(part, list) for f in part if f]

    async def _on_papers(self, e: Entity, ctx) -> list[Finding]:
        return await self._papers(e, ctx, {h: x for h, x in WORDPRESS.items() if h not in SLOW})

    async def _on_slow_papers(self, e: Entity, ctx) -> list[Finding]:
        return await self._papers(e, ctx, {h: WORDPRESS[h] for h in SLOW})

    async def _papers(self, e: Entity, ctx, papers: dict[str, str]) -> list[Finding]:
        forms = [e.value, *declined(e.value)]

        async def ask(host, label):
            out, seen = [], set()
            # two of a paper's forms at a time: one slow paper used to hold back all the others
            gate = asyncio.Semaphore(2)

            async def page(form):
                async with gate:
                    return await ctx.get(f"https://{host}/wp-json/wp/v2/posts", headers=PAGE_HEADERS, timeout=30, params={
                        "search": f'"{form}"', "per_page": "20", "_fields": "link,title,date,content"})
            for r in await asyncio.gather(*map(page, forms), return_exceptions=True):
                if isinstance(r, BaseException):
                    continue                    # the other forms still count
                for x in (r.json() if r.status_code == 200 else []):
                    if x["link"] not in seen:
                        seen.add(x["link"])
                        out.append(self._hit(e, label, x["title"]["rendered"], x["link"], x["content"]["rendered"], x["date"]))
            return out
        return await self._each(ask, papers)

    async def _on_feeds(self, e: Entity, ctx) -> list[Finding]:
        async def ask(host, label):
            r = await ctx.get(f"https://{host}/", params={"s": e.value, "feed": "rss2"}, headers=PAGE_HEADERS, timeout=30)
            if r.status_code != 200 or "<item>" not in _utf8(r):
                return []
            body = "{http://purl.org/rss/1.0/modules/content/}encoded"
            return [self._hit(e, label, i.findtext("title"), i.findtext("link"),
                              i.findtext(body) or i.findtext("description"), i.findtext("pubDate"))
                    for i in ET.fromstring(_utf8(r).encode("utf-8")).iter("item")]
        return await self._each(ask, FEEDS)

    async def _on_moya(self, e: Entity, ctx) -> list[Finding]:
        async def ask(host, label):
            r = await ctx.get(f"https://{host}/is/leit", params={"q": e.value}, headers=PAGE_HEADERS, timeout=30)
            out = []
            for item in _utf8(r).split("<article>")[1:] if r.status_code == 200 else []:
                link = re.search(r'<div class="title"><a href="([^"]+)"[^>]*>(.*?)</a>', item, re.S)
                if link:
                    out.append(self._hit(e, label, link.group(2), f"https://{host}{link.group(1)}",
                                         _first(r'<div class="content">(.*?)</div>', item)))
            return out
        return await self._each(ask, MOYA)

    async def _on_heimildin(self, e: Entity, ctx) -> list[Finding]:
        r = await ctx.get("https://heimildin.is/leit/", params={"q": e.value}, headers=PAGE_HEADERS, timeout=30)
        out = []
        for item in _utf8(r).split("<article")[1:] if r.status_code == 200 else []:
            link = _first(r'<a href="(/[^"]+)"><div class="article-item__headlines"', item)
            out.append(self._hit(e, "Heimildin", _first(r"<h2[^>]*>(.*?)</h2>", item), link and "https://heimildin.is" + link,
                                 _first(r"</time>(.*?)</div>", item).replace("\xad", ""), _first(r'datetime="([^"]+)"', item)))
        return [f for f in out if f]

    async def _on_theses(self, e: Entity, ctx) -> list[Finding]:
        """Skemman: every Icelandic university's theses, each author listed with their birth year ('Anna Jónsdóttir
        1991-'), the school and the date. Kept only when the person is an author."""
        r = await ctx.get("https://skemman.is/simple-search", headers=PAGE_HEADERS, timeout=30,
                          params={"query": f'"{e.value}"', "rpp": "50"})
        out = []
        for date, link, title, who in re.findall(
                r'<td headers="t1" >([^<]*)</td><td headers="t2" ><a href="(/handle/[^"]+)">(.*?)</a></td>'
                r'<td headers="t3" >(.*?)</td>', _utf8(r) if r.status_code == 200 else "", re.S):
            for author in htmlmod.unescape(who).split(";"):
                m = re.match(r"\s*(.+?)[,\s]+(\d{4})-", author)
                name = (m.group(1) if m else author).strip().strip(",")
                if "," in name:                                    # 'Garofalo, Mirko'
                    last, first = [x.strip() for x in name.split(",", 1)]
                    name = f"{first} {last}"
                if not same_person(name, e.value):
                    continue
                born = m.group(2) if m else ""
                out += self._page(e, "Skemman (thesis)", "https://skemman.is" + link, name, conf=0.55 if born else 0.5,
                                  place="Iceland", born=born, thesis=_text(htmlmod.unescape(title)),
                                  accepted=date.strip())
        return out

    async def _on_research(self, e: Entity, ctx) -> list[Finding]:
        """Opin vísindi: research by the University of Iceland and its partners, with each work's authors."""
        d = await self._json(ctx, "https://opinvisindi.is/server/api/discover/search/objects",
                             params={"query": f'"{e.value}"', "size": "40"})
        out = []
        for x in ((d.get("_embedded") or {}).get("searchResult") or {}).get("_embedded", {}).get("objects", []):
            o = x["_embedded"]["indexableObject"]
            meta = o.get("metadata") or {}
            authors = [a["value"] for k in ("dc.contributor.author", "dc.creator") for a in meta.get(k, [])]
            names = [" ".join(reversed([y.strip() for y in a.split(",", 1)])) if "," in a else a for a in authors]
            if not any(same_person(n, e.value) for n in names):
                continue
            when = (meta.get("dc.date.issued") or [{}])[0].get("value", "")
            out.append(self._f(e, "record", f"Opin vísindi: {o.get('name', '')}"[:160], "; ".join(names)[:300],
                               f"https://opinvisindi.is/handle/{o.get('handle')}", 0.5, date=when[:10],
                               affiliation=", ".join(a["value"] for a in meta.get("dc.contributor.department", []))[:200]
                               or None))
        return out

    async def _on_licences(self, e: Entity, ctx) -> list[Finding]:
        """Registers everybody may look up: each is one list, fetched once however many people are searched."""
        async def ask(field, wanted, label, link):
            key = "island.is " + field
            if key not in _PAGES:
                rows = []
                for args in ARGUMENTS.get(field, [""]):
                    r = await ctx.post("https://island.is/api/graphql", headers=API_HEADERS, timeout=60,
                                   json={"query": f"query Register {{ {field}{args} {{ {wanted} }} }}"})
                    got = (r.json().get("data") or {}).get(field) if r.status_code == 200 else None
                    rows += (next((v for v in got.values() if isinstance(v, list)), []) if isinstance(got, dict) else got) or []
                if not rows:
                    return []
                _PAGES[key] = json.dumps(rows)
            out = []
            for p in json.loads(_PAGES[key]):
                # a homestay's own name is the house, not a person
                who = next((p[k] for k in PEOPLE_FIELDS if p.get(k) and not (k == "name" and "manager" in p)
                            and any(same_person(x.strip(), e.value) for x in re.split(r",| og |;", p[k]))), None)
                if who and not other_middle(e.value, who):
                    out += self._register(e, p, " ".join(who.split()), label, link)
            return out
        got = await asyncio.gather(*(ask(*x) for x in REGISTERS), return_exceptions=True)
        return [f for part in got if isinstance(part, list) for f in part]

    async def _on_health_staff(self, e: Entity, ctx) -> list[Finding]:
        """The Directorate of Health's register: every doctor, nurse, midwife, pharmacist, psychologist and the rest of some thirty professions with a valid
        licence, with date of birth and the day it was granted."""
        words = e.value.split()
        link = f"https://vefkerfi.landlaeknir.is/apex/f?p=2600:5::Leita:::P5_NAFN:{quote(f'{words[0]} {words[-1]}')}"
        r = await ctx.get(link, headers=PAGE_HEADERS, timeout=30)
        rows: dict[tuple, list] = {}
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", _utf8(r) if r.status_code == 200 else "", re.S):
            cell = [_text(htmlmod.unescape(x)) for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            at = next((i for i, x in enumerate(cell) if re.fullmatch(r"\d\d\.\d\d\.\d{4}", x)), 0)
            if at and len(cell) > at + 2 and same_person(cell[at - 1], e.value) and not other_middle(e.value, cell[at - 1]):
                rows.setdefault((cell[at - 1], _iso(cell[at])), []).append((cell[at + 1], _iso(cell[at + 2])))
        out = []
        full = len(words) > 2
        for (who, born), licences in rows.items():
            conf = 0.65 if full and len(who.split()) > 2 else 0.6 if len(rows) == 1 else 0.5
            for job, since in licences:
                out.append(self._f(e, "record", "Health professional's licence (Iceland)", " - ".join(x for x in (who, job, since) if x), link, conf, place="Iceland",
                                   born=born, occupation=job, date=since))
            out.append(self._f(e, "profile", "Born (Iceland's register of health staff)", born, link, conf, person=who, date=born, place="Iceland"))
        return out

    def _register(self, e: Entity, p: dict, who: str, label: str, link: str) -> list[Finding]:
        """One row of a public register: what it says about the person, and the address when it is a home."""
        when = str(p.get("dateOfPublication") or p.get("validFrom") or p.get("dateFrom") or "")[:10]
        spot = p.get("address") or p.get("lotName") or p.get("place") or p.get("location")
        town = ", ".join(x.strip() for x in (spot or "", p.get("city") or "") if x and x.strip())
        what = " - ".join(str(x).strip() for x in (p.get("profession") or p.get("licenceType") or p.get("licenceSubType") or p.get("type")
                                                  or p.get("lotType"), town, when) if x)
        conf = 0.65 if len(e.value.split()) > 2 and len(who.split()) > 2 else 0.6
        out = [self._f(e, "record", label, " - ".join(x for x in (who, what) if x), link, conf, place=town, date=when,
                       occupation=p.get("profession") or (label.split(" (")[0] if label.startswith(("Lawyer", "Estate", "Sec", "Driving")) else None),
                       petitioners=p.get("petitioners"), registration=p.get("registrationNumber"))]
        if p.get("address") and p.get("manager"):
            out.append(self._f(e, "address", "Address of a home they let out (Iceland's homestay register)", town, link, conf - 0.1, owner=who))
        return out

    async def _on_hearings(self, e: Entity, ctx) -> list[Finding]:
        """The courts' diary: cases about to be heard, with the parties and their lawyers."""
        key = "island.is hearings"
        if key not in _PAGES:
            rows, total = [], 1
            for page in range(1, 40):
                r = await ctx.post("https://island.is/api/graphql", headers=API_HEADERS, timeout=40, json={
                    "query": f"{{ webCourtAgendas(input: {{page: {page}}}) {{ total items {{ title caseNumber dateFrom court type }} }} }}"})
                d = (r.json().get("data") or {}).get("webCourtAgendas") or {} if r.status_code == 200 else {}
                rows += d.get("items") or []
                total = d.get("total") or 0
                if not d.get("items") or len(rows) >= total:
                    break
            if not rows:
                return []
            _PAGES[key] = json.dumps(rows)
        out = []
        for x in json.loads(_PAGES[key]):
            title = " ".join((x.get("title") or "").split())
            if mentions(title, e.value):
                role = court_role(re.sub(r"(Stefnend\w+|Stefnd\w+|Ákærandi|Ákærð\w+)\s*:", ",", title), e.value)
                out.append(self._f(e, "record", f"Court hearing, {role} (Iceland)", f"{x.get('caseNumber')}: {title}", "https://island.is/domstolar",
                                   0.5 if role == "party" else 0.45, court=x.get("court"), date=(x.get("dateFrom") or "")[:10], kind_of_hearing=x.get("type")))
        return out


class BritainSource(_People):
    name = "britain"
    country = "GB"
    countries = {"GB", "UK"}
    description = ("Britain by name, without a key: company officers with birth month, address and their companies "
                   "(Companies House), members of Parliament and the Lords, and court judgments")

    async def _on_officers(self, e: Entity, ctx) -> list[Finding]:
        base = "https://find-and-update.company-information.service.gov.uk"

        async def data(url, **kw):
            r = await ctx.get(url, headers={**PAGE_HEADERS, "Accept": "application/json"}, timeout=30, **kw)
            return r.json() if r.status_code == 200 and r.text[:1] == "{" else {}
        d = await data(f"{base}/search/officers", params={"q": e.value})
        rows = [(base + x["links"]["self"], x["title"].title(), x.get("date_of_birth") or "", x.get("address_snippet"))
                for x in d.get("items") or [] if x.get("kind") == "searchresults#officer" and same_person(x["title"], e.value)]

        async def one(url, shown, born, address):
            d = await data(url)
            firms = [(x.get("appointed_to") or {}).get("company_name") for x in d.get("items") or []]
            return self._page(e, "Companies House", url, shown, conf=0.5, place="United Kingdom", born=born,
                              address=address, companies="; ".join(dict.fromkeys(x for x in firms if x)))
        got = await asyncio.gather(*(one(*x) for x in rows[:10]), return_exceptions=True)
        return [f for part in got if isinstance(part, list) for f in part]

    async def _on_parliament(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "https://members-api.parliament.uk/api/Members/Search", params={"Name": e.value, "take": "10"})
        out = []
        for x in d.get("items") or []:
            m = x["value"]
            if same_person(re.sub(r"^(Sir|Dame|Lord|Baroness|Mr|Mrs|Ms|Miss|Dr)\s+", "", m["nameDisplayAs"]), e.value):
                seat = m.get("latestHouseMembership") or {}
                out += self._page(e, "UK Parliament", f"https://members.parliament.uk/member/{m['id']}/contact",
                                  m["nameDisplayAs"], conf=0.6, place="United Kingdom",
                                  party=(m.get("latestParty") or {}).get("name"), seat=seat.get("membershipFrom"),
                                  member_since=(seat.get("membershipStartDate") or "")[:10])
        return out

    async def _on_judgments(self, e: Entity, ctx) -> list[Finding]:
        r = await ctx.get("https://caselaw.nationalarchives.gov.uk/atom.xml", params={"query": f'"{e.value}"'},
                          headers=PAGE_HEADERS, timeout=30)
        ns = {"a": "http://www.w3.org/2005/Atom"}
        out = []
        for x in (ET.fromstring(r.content).findall("a:entry", ns) if r.status_code == 200 else [])[:20]:
            title = _text(x.findtext("a:title", "", ns))
            party = e.value.lower() in title.lower()
            out.append(self._f(e, "record", "UK court judgment, " + ("party" if party else "named in the judgment"), title,
                               x.find("a:link", ns).get("href"), 0.55 if party else 0.35,
                               court=x.findtext("a:author/a:name", "", ns), date=x.findtext("a:published", "", ns)[:10]))
        return out


class GermanySource(_People):
    name = "germany"
    country = "DE"
    countries = {"DE"}
    description = "German politicians and candidates at every level, with birth year, occupation and education"

    async def _on_politicians(self, e: Entity, ctx) -> list[Finding]:
        parts = e.value.split()
        d = await self._json(ctx, "https://www.abgeordnetenwatch.de/api/v2/politicians",
                             params={"first_name": parts[0], "last_name": parts[-1]})
        out = []
        for p in d.get("data") or []:
            out += self._page(e, "Abgeordnetenwatch", p["abgeordnetenwatch_url"], p["label"], conf=0.55, place="Germany",
                              born=str(p.get("year_of_birth") or ""), party=(p.get("party") or {}).get("label"),
                              occupation=p.get("occupation"), education=p.get("education"), residence=p.get("residence"))
        return out


def local_queries(q: str, country: str | None) -> list[tuple[str, str]]:
    """What a search engine is asked about a person in this country: its news sites, its sport, its schools and clubs."""
    return [(label, f"{q} ({' OR '.join('site:' + s for s in sites.split())})") for label, sites in PLACES.get(country or "", [])]


PLACES = {
    "IS": [("Icelandic news", "visir.is ruv.is dv.is mbl.is vb.is"),
           ("Icelandic sport & results", "timataka.net hlaup.is ksi.is kki.is hsi.is"),
           ("Icelandic schools & science", "hi.is ru.is unak.is skemman.is hugvis.is"),
           ("Icelandic local news", "vf.is skessuhorn.is bb.is austurfrett.is kaffid.is")],
    "NO": [("Norwegian news", "nrk.no vg.no dagbladet.no aftenposten.no nettavisen.no"),
           ("Norwegian sport & results", "fotball.no skiforbundet.no minidrett.no kondis.no")],
    "SE": [("Swedish news", "svt.se aftonbladet.se expressen.se dn.se svd.se"),
           ("Swedish sport & results", "svenskfotboll.se friidrott.se laget.se svenskalag.se")],
    "DK": [("Danish news", "dr.dk tv2.dk jp.dk bt.dk ekstrabladet.dk"),
           ("Danish sport & results", "dbu.dk badmintonplayer.dk haandbold.dk sportstiming.dk")],
    "GB": [("British news", "bbc.co.uk theguardian.com dailymail.co.uk telegraph.co.uk independent.co.uk"),
           ("British sport & results", "thepowerof10.info parkrun.org.uk thefa.com play-cricket.com")],
    "DE": [("German news", "spiegel.de bild.de welt.de faz.net sueddeutsche.de"),
           ("German sport & results", "fussball.de dfb.de ladv.de tischtennis.de")],
}
