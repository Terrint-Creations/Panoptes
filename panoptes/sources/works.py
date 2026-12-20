"""What people publish and make, and what organisations file: papers, books, music, film and TV credits, clinical
trials, nonprofit filings and research organisations.

All of these are found by name, so every result is a lead until something ties it to the subject: names must match
in full (first and last), and affiliations are kept so a match can be checked."""
from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

import httpx

from panoptes.models import Entity, Finding
from panoptes.names import spelling, untitled
from panoptes.scripts import east_asian_name, keep_letters, same_across
from panoptes.sources.base import API_HEADERS, Context, Source, extract_emails, patient_get
from panoptes.sources.exposure import strip_legal


def _fold(s: str) -> str:
    s = " ".join(re.sub(r"[^\w ]|_", " ", keep_letters(s or "")).split())
    return re.sub(r"asson\b", "ason", s)           # 'Bragasson' and 'Bragason' are one name, differently spelled


def same_person(a: str, b: str) -> bool:
    """First and last name agree in full ('Anna B. Smith' is 'Anna Smith'; 'A Smith' isn't). The same name in another
    alphabet agrees too ('Сергей Петров' is 'Sergei Petrov')."""
    if not (a.isascii() and b.isascii()):
        if east_asian_name(a) and east_asian_name(b):
            return _fold(a).replace(" ", "") == _fold(b).replace(" ", "")
        across = same_across(a, b)
        if across is not None:
            return across
    x, y = _fold(untitled(a)).split(), _fold(untitled(b)).split()
    if _cyrillic_order(x, y):
        return True
    return len(x) >= 2 and len(y) >= 2 and x[0] == y[0] and spelling(x[-1]) == spelling(y[-1]) and len(x[0]) > 1


def _cyrillic_order(x: list[str], y: list[str]) -> bool:
    """'Петров Иван Сергеевич' is 'Иван Петров': registers put the family name first."""
    if min(len(x), len(y)) < 2 or not re.match("[а-яіїєґ]", x[0]):
        return False
    small, large = sorted((x, y), key=len)
    return set(small) <= set(large)


def same_one(shown: str, name: str) -> bool:
    """`same_person`, and no middle name swapped for another."""
    from panoptes.names import other_middle
    return same_person(shown, name) and not other_middle(name, shown)


class _Named(Source):
    async def _safe(self, job, entity, ctx) -> list[Finding]:
        try:
            return (await job(entity, ctx)) or []
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, IndexError, ET.ParseError):
            return []

    async def _json(self, ctx, url, **kw):
        r = await patient_get(ctx, url, headers=API_HEADERS, timeout=25, **kw)
        return r.json() if r.status_code == 200 else {}

    def _f(self, e, cat, title, value, url, conf, pivots=(), **data):
        return Finding(category=cat, title=title, value=str(value)[:600], url=url, source=self.name, target=e,
                       confidence=conf, pivots=list(pivots),
                       data={"note": "name match", **{k: v for k, v in data.items() if v not in (None, "", [])}})

    async def search(self, entity: Entity, ctx: Context):
        jobs = [getattr(self, n) for n in dir(self) if n.startswith("_on_")]
        for fut in asyncio.as_completed([self._safe(j, entity, ctx) for j in jobs]):
            for f in await fut:
                yield f


class PublishedWorksSource(_Named):
    name = "published-works"
    kinds = ("name",)
    description = ("Works by a person of this name: papers with affiliation (Crossref, PubMed), books (Open Library), "
                   "music (MusicBrainz), film/TV (TVmaze), podcasts (Apple), clinical trials they lead, and researcher "
                   "profiles with jobs, degrees and linked handles (Open Science Framework, DataCite, HAL)")

    async def search(self, entity: Entity, ctx: Context):
        if len(entity.value.split()) >= 2:
            async for f in super().search(entity, ctx):
                yield f

    async def _on_osf(self, e, ctx):
        """Open Science Framework: researchers fill in their jobs, degrees, websites and other handles."""
        parts = e.value.split()
        d = await self._json(ctx, "https://api.osf.io/v2/users/",
                             params={"filter[given_name]": parts[0], "filter[family_name]": parts[-1]})
        out = []
        for row in (d.get("data") or [])[:8]:
            a = row.get("attributes") or {}
            if not same_person(a.get("full_name", ""), e.value):
                continue
            url = (row.get("links") or {}).get("html") or f"https://osf.io/{row['id']}/"
            jobs, schools = a.get("employment") or [], a.get("education") or []
            out.append(self._f(e, "account", "Open Science Framework (name match)", url, url, 0.55,
                               display_name=a["full_name"], created=(a.get("date_registered") or "")[:10],
                               timezone=a.get("timezone") if a.get("timezone") != "Etc/UTC" else None))
            for title, rows, role in (("Employer (OSF)", jobs, "title"), ("Education (OSF)", schools, "degree")):
                for j in rows[:6]:
                    if not j.get("institution"):
                        continue
                    years = f"{j.get('startYear') or '?'}-{'now' if j.get('ongoing') else j.get('endYear') or '?'}"
                    out.append(self._f(e, "profile", title, j["institution"], url, 0.5, role=j.get(role),
                                       department=j.get("department"), years=years if years != "?-?" else None))
            social = a.get("social") or {}
            for site in ("github", "twitter"):
                h = social.get(site)
                h = str((h[0] if isinstance(h, list) and h else h) or "").strip().lstrip("@").rsplit("/", 1)[-1]
                if re.fullmatch(r"[\w.\-]{2,40}", h):
                    out.append(self._f(e, "alias", f"OSF linked {site} handle", h, url, 0.5, [Entity("username", h)]))
            for w in (social.get("profileWebsites") or [])[:3]:
                if str(w).startswith("http"):
                    out.append(self._f(e, "profile", "OSF website", w, w, 0.5))
            orcid = ((a.get("external_identity") or {}).get("ORCID") or {}).get("id")
            if orcid:
                out.append(self._f(e, "profile", "ORCID iD", orcid, f"https://orcid.org/{orcid}", 0.55))
        return out

    async def _on_datacite(self, e, ctx):
        """Datasets, software and theses, with the affiliation their authors gave."""
        parts = e.value.replace('"', "").split()
        d = await self._json(ctx, "https://api.datacite.org/dois", params={
            "query": f'creators.familyName:"{parts[-1]}" AND creators.givenName:"{parts[0]}"', "page[size]": 20})
        out, seen = [], set()
        for row in d.get("data") or []:
            a = row.get("attributes") or {}
            me = next((c for c in a.get("creators") or [] if same_person(
                f"{c.get('givenName') or ''} {c.get('familyName') or ''}", e.value)), None)
            title = next((t.get("title") for t in a.get("titles") or [] if t.get("title")), None)
            if not me or not title or title.lower() in seen:
                continue
            seen.add(title.lower())
            where = [x.get("name") if isinstance(x, dict) else x for x in me.get("affiliation") or []]
            out.append(self._f(e, "record", "Dataset, software or thesis (DataCite)", re.sub(r"<[^>]+>", "", title).strip(), f"https://doi.org/{a['doi']}",
                               0.45, year=a.get("publicationYear"), publisher=a.get("publisher"),
                               affiliation=", ".join(x for x in where if x)))
        return out[:10]

    async def _on_hal(self, e, ctx):
        """France's open archive: papers and theses with the laboratory."""
        name = e.value.replace('"', "")
        d = await self._json(ctx, "https://api.archives-ouvertes.fr/search/", params={
            "q": f'authFullName_t:"{name}"', "fl": "title_s,uri_s,producedDateY_i,labStructName_s,authFullName_s",
            "rows": 10, "wt": "json"})
        out = []
        for w in (d.get("response") or {}).get("docs") or []:
            if w.get("title_s") and any(same_person(x, e.value) for x in w.get("authFullName_s") or []):
                out.append(self._f(e, "record", "Paper or thesis (HAL)", w["title_s"][0], w.get("uri_s"), 0.45,
                                   year=w.get("producedDateY_i"), laboratories=(w.get("labStructName_s") or [])[:3]))
        return out

    async def _on_podcasts(self, e, ctx):
        r = await ctx.get("https://itunes.apple.com/search", params={"term": e.value, "entity": "podcast",
                                                                     "attribute": "artistTerm", "limit": 25}, timeout=25)
        out = []
        for p in (r.json().get("results") or []) if r.status_code == 200 else []:
            if any(same_person(x, e.value) for x in re.split(r",|&| and | with ", p.get("artistName") or "")):
                out.append(self._f(e, "record", "Podcast (Apple Podcasts)", p["collectionName"], p.get("collectionViewUrl"),
                                   0.45, genre=p.get("primaryGenreName"), last_episode=(p.get("releaseDate") or "")[:10],
                                   episodes=p.get("trackCount"), feed=p.get("feedUrl")))
        return out[:6]

    async def _on_crossref(self, e, ctx):
        d = await self._json(ctx, "https://api.crossref.org/works", params={
            "query.author": e.value, "rows": 20, "select": "title,author,DOI,published,container-title"})
        out, orcids = [], set()
        for w in (d.get("message") or {}).get("items", []):
            for a in w.get("author") or []:
                if not same_person(f"{a.get('given', '')} {a.get('family', '')}", e.value):
                    continue
                aff = [x.get("name") for x in a.get("affiliation") or [] if x.get("name")]
                year = ((w.get("published") or {}).get("date-parts") or [[None]])[0][0]
                out.append(self._f(e, "record", "Publication (Crossref)", f"{(w.get('title') or ['?'])[0]}"
                                   + (f" ({year})" if year else ""), f"https://doi.org/{w.get('DOI')}", 0.45,
                                   affiliation="; ".join(aff) or None, journal=(w.get("container-title") or [None])[0],
                                   date=str(year) if year else None))
                if a.get("ORCID") and a["ORCID"] not in orcids:
                    orcids.add(a["ORCID"])
                    out.append(self._f(e, "record", "ORCID (from a publication)", a["ORCID"].split("/")[-1],
                                       a["ORCID"].replace("http:", "https:"), 0.5))
        return out[:12]

    async def _on_pubmed(self, e, ctx):
        base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
        d = await self._json(ctx, f"{base}/esearch.fcgi", params={
            "db": "pubmed", "term": f"{e.value}[Full Author Name]", "retmode": "json", "retmax": 10})
        ids = (d.get("esearchresult") or {}).get("idlist") or []
        if not ids:
            return []
        r = await ctx.get(f"{base}/efetch.fcgi", params={"db": "pubmed", "id": ",".join(ids), "retmode": "xml"}, timeout=30)
        if "<!ENTITY" in r.text[:5000]:
            return []
        out, mails = [], set()
        for art in ET.fromstring(r.content).iter("PubmedArticle"):
            pmid = art.findtext(".//PMID")
            for a in art.iter("Author"):
                if not same_person(f"{a.findtext('ForeName') or ''} {a.findtext('LastName') or ''}", e.value):
                    continue
                aff = "; ".join(x.text or "" for x in a.iter("Affiliation"))
                title = "".join(next(art.iter("ArticleTitle")).itertext())
                out.append(self._f(e, "record", "Publication (PubMed)", title, f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                                   0.45, affiliation=aff[:300]))
                family = _fold(a.findtext("LastName") or "").replace(" ", "")
                for m in extract_emails(aff):
                    if m not in mails and family and family in _fold(m.split("@")[0]).replace(" ", ""):
                        mails.add(m)
                        out.append(self._f(e, "email", "Author contact email (PubMed)", m,
                                           f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", 0.5, [Entity("email", m)]))
        return out

    async def _on_openlibrary(self, e, ctx):
        d = await self._json(ctx, "https://openlibrary.org/search/authors.json", params={"q": e.value})
        return [self._f(e, "record", "Author (Open Library)", f"{x['name']} - {x.get('work_count', 0)} book(s)"
                        + (f", best known for '{x['top_work']}'" if x.get("top_work") else ""),
                        f"https://openlibrary.org/authors/{x.get('key')}", 0.45, born=x.get("birth_date"),
                        died=x.get("death_date"), subjects=(x.get("top_subjects") or [])[:6])
                for x in d.get("docs", [])[:10] if same_person(x.get("name", ""), e.value)][:3]

    async def _on_musicbrainz(self, e, ctx):
        d = await self._json(ctx, "https://musicbrainz.org/ws/2/artist", params={
            "query": f'artist:"{e.value}"', "fmt": "json", "limit": 5})
        out = []
        for a in d.get("artists", []):
            if _fold(a.get("name", "")) != _fold(e.value):
                continue
            span = a.get("life-span") or {}
            bits = [a["name"], a.get("type"), (a.get("area") or {}).get("name"), a.get("disambiguation")]
            out.append(self._f(e, "record", "Music artist (MusicBrainz)", " - ".join(b for b in bits if b),
                               f"https://musicbrainz.org/artist/{a['id']}", 0.45, born=span.get("begin"),
                               gender=a.get("gender"), from_place=(a.get("begin-area") or {}).get("name")))
        return out[:3]

    async def _on_tvmaze(self, e, ctx):
        r = await ctx.get("https://api.tvmaze.com/search/people", params={"q": e.value}, headers=API_HEADERS, timeout=20)
        out = []
        for x in r.json() if r.status_code == 200 else []:
            p = x.get("person") or {}
            if _fold(p.get("name", "")) == _fold(e.value):
                out.append(self._f(e, "record", "Film/TV person (TVmaze)", " - ".join(
                    b for b in (p["name"], (p.get("country") or {}).get("name")) if b), p.get("url"), 0.45,
                    born=p.get("birthday"), image=(p.get("image") or {}).get("medium")))
        return out[:2]

    async def _on_trials(self, e, ctx):
        d = await self._json(ctx, "https://clinicaltrials.gov/api/v2/studies", params={
            "query.term": f'AREA[OverallOfficialName]"{e.value}"', "pageSize": 5})
        out = []
        for s in d.get("studies", []):
            p = s.get("protocolSection") or {}
            ident = p.get("identificationModule") or {}
            for o in (p.get("contactsLocationsModule") or {}).get("overallOfficials") or []:
                if same_person(re.sub(r",.*", "", o.get("name", "")), e.value):
                    out.append(self._f(e, "record", "Clinical trial lead", f"{ident.get('briefTitle')} - "
                                       f"{o.get('role', '').replace('_', ' ').lower()}",
                                       f"https://clinicaltrials.gov/study/{ident.get('nctId')}", 0.45,
                                       affiliation=o.get("affiliation")))
        return out


class OrganisationRecordsSource(_Named):
    name = "organisation-records"
    kinds = ("company",)
    description = "US nonprofits with revenue and filings (ProPublica) and research organisations worldwide (ROR)"

    async def _on_nonprofit(self, e, ctx):
        d = await self._json(ctx, "https://projects.propublica.org/nonprofits/api/v2/search.json", params={"q": e.value})
        out = []
        for o in d.get("organizations", [])[:10]:
            if _fold(strip_legal(o.get("name", ""))) != _fold(strip_legal(e.value)):
                continue
            url = f"https://projects.propublica.org/nonprofits/organizations/{o['ein']}"
            detail = await self._json(ctx, f"https://projects.propublica.org/nonprofits/api/v2/organizations/{o['ein']}.json")
            org = detail.get("organization") or {}
            place = ", ".join(x for x in (org.get("address"), o.get("city"), o.get("state"), org.get("zipcode")) if x)
            out.append(self._f(e, "company", "US nonprofit", f"{o['name']} (EIN {o.get('strein')}) - {place}", url, 0.5,
                               assets=org.get("asset_amount"), income=org.get("income_amount"),
                               tax_exempt_since=org.get("ruling_date"), filings=len(detail.get("filings_with_data") or [])))
        return out[:3]

    async def _on_ror(self, e, ctx):
        d = await self._json(ctx, "https://api.ror.org/v2/organizations", params={"query": e.value})
        out = []
        for o in d.get("items", [])[:10]:
            names = [n.get("value", "") for n in o.get("names") or []]
            if _fold(strip_legal(e.value)) not in {_fold(strip_legal(n)) for n in names}:
                continue
            loc = ((o.get("locations") or [{}])[0].get("geonames_details") or {})
            links = [x.get("value") for x in o.get("links") or [] if x.get("type") == "website"]
            doms = [x.lower() for x in o.get("domains") or []][:2]
            out.append(self._f(e, "company", "Research organisation (ROR)", " - ".join(x for x in (
                next((n["value"] for n in o["names"] if "ror_display" in (n.get("types") or [])), e.value), ", ".join(y for y in (loc.get("name"), loc.get("country_name")) if y)) if x),
                o.get("id"), 0.55, [Entity("domain", x) for x in doms], established=o.get("established"),
                website=links[0] if links else None, relations=[x.get("label") for x in o.get("relationships") or []][:8]))
        return out[:2]


class EmailFootprintSource(Source):
    name = "email-footprint"
    kinds = ("email",)
    description = "Uploads to the Internet Archive, papers listing the address as contact (PubMed), and a Libravatar picture"

    async def search(self, entity: Entity, ctx: Context):
        base = dict(source=self.name, target=entity)
        email = entity.value.lower()

        async def get(url, **kw):
            try:
                return await ctx.get(url, headers=API_HEADERS, timeout=25, **kw)
            except httpx.HTTPError:
                return None
        import hashlib
        digest = hashlib.sha256(email.encode()).hexdigest()
        ia, pub, libra = await asyncio.gather(
            get("https://archive.org/advancedsearch.php", params=[
                ("q", f'uploader:"{email}"'), ("fl[]", "identifier"), ("fl[]", "title"), ("fl[]", "creator"),
                ("fl[]", "addeddate"), ("rows", "10"), ("output", "json")]),
            get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi", params={
                "db": "pubmed", "term": f'"{email}"[Affiliation]', "retmode": "json", "retmax": 5}),
            get(f"https://seccdn.libravatar.org/avatar/{digest}", params={"d": "404", "s": "256"}))
        try:
            res = (ia.json().get("response") or {}) if ia is not None and ia.status_code == 200 else {}
        except ValueError:
            res = {}
        for d in res.get("docs", []):
            yield Finding(category="web", title="Internet Archive upload", value=d.get("title") or d["identifier"],
                          url=f"https://archive.org/details/{quote(d['identifier'])}", confidence=0.95,
                          data={"creator": d.get("creator"), "date": (d.get("addeddate") or "")[:10],
                                "uploads_total": res.get("numFound")}, **base)
        try:
            found = (pub.json().get("esearchresult") or {}) if pub is not None and pub.status_code == 200 else {}
        except ValueError:
            found = {}
        # A term PubMed doesn't know is dropped and everything matches: only trust a small, unwarned result.
        if found.get("idlist") and not found.get("errorlist") and not found.get("warninglist") \
                and int(found.get("count") or 0) <= 200:
            for pmid in found["idlist"]:
                yield Finding(category="record", title="Contact address on a paper (PubMed)", value=f"PubMed {pmid}",
                              url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", confidence=0.85, **base)
        if libra is not None and libra.status_code == 200 and libra.headers.get("content-type", "").startswith("image/"):
            yield Finding(category="image", title="Libravatar picture", value=str(libra.url), url=str(libra.url),
                          confidence=0.9, **base)
