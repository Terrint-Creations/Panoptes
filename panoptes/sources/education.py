"""Where somebody studied, what they qualified as and what they have certificates for: degrees and schools, theses, yearbooks, research
grants and online badges. Professional licences by state are in `licences.py`.

Found by name, so each is a lead until something ties it to the subject. Every finding says what it is: having a thesis catalogued under a
name is not the same as having the degree confirmed by the university, and a name in a yearbook may be a pupil, a teacher or a guest."""
from __future__ import annotations

import asyncio
import re
from collections import Counter
from datetime import date
from html import unescape
from urllib.parse import quote
from xml.etree import ElementTree as ET

from panoptes.models import Entity, Finding
from panoptes.names import untitled
from panoptes.scripts import script_of
from panoptes.sources.base import API_HEADERS, Context, elsewhere, patient_get
from panoptes.sources.community import ProfileReaders, _text
from panoptes.sources.records import _not_us
from panoptes.sources.works import _Named, same_one

DC = "{http://purl.org/dc/elements/1.1/}"
LEVELS = {"Doctoral thesis": "doctoral", "Master thesis": "master's", "Bachelor thesis": "bachelor's"}


def turned(name: str) -> str:
    """'Testman, Jane Ann, 1956- [Verfasser]' as 'Jane Ann Testman'."""
    name = re.sub(r"\[.*?\]|\(.*?\)|,?\s*\b\d{4}\s*-.*$", "", name or "").strip(" ,")
    last, comma, first = name.partition(",")
    return " ".join((f"{first} {last}" if comma else name).split())


def born_year(ctx: Context) -> int | None:
    """The year the subject was born, when something trustworthy says so."""
    years = Counter()
    for f in (ctx.report.findings.values() if ctx.report else ()):
        if re.match(r"(born|birth ?(day|date|year)|date of birth)\b", f.title, re.I) and f.confidence >= 0.6 and (m := re.search(r"\b(19|20)\d\d\b", f.value)):
            years[int(m[0])] += 1
    return years.most_common(1)[0][0] if years else None


def years_of(start, end) -> str:
    def year(x):
        return ((x or {}).get("year") or {}).get("value") or ""
    a, b = year(start), year(end)
    return f"{a or '?'}-{b or 'now'}" if a or b else ""


class EducationSource(_Named):
    name = "education"
    kinds = ("name",)
    stage = "enrich"                  # by then a birth year and a country may be known
    description = ("Schools, degrees and academic career by name: ORCID records (degrees, jobs, prizes, links), theses from universities worldwide "
                   "(OpenAIRE, Germany, France, Sweden, Japan), degrees of academics in Poland, medical schools of US doctors, American research "
                   "grants (NIH, NSF) and the full text of 70,000 digitised school yearbooks")

    async def search(self, entity: Entity, ctx: Context):
        if len(entity.value.split()) >= 2 or script_of(entity.value) in ("han", "kana", "hangul"):
            seen = set()
            async for f in super().search(entity, ctx):
                work = re.sub(r"\W", "", f.data.get("work", "").lower())[:50]
                if work and work in seen:
                    continue                  # the same thesis in another library's catalogue
                if work and f.data.get("school"):
                    seen.add(work)
                yield f

    @staticmethod
    def _sure(people: int, top: float = 0.5) -> float:
        """The more people share the name in one register, the less a match says."""
        return round(top if people <= 1 else top - 0.06 if people <= 3 else top - 0.12, 3)

    # ---- what researchers say about themselves
    async def _on_orcid(self, e, ctx):
        parts = untitled(e.value).split()
        if len(parts) < 2:
            return []
        d = await self._json(ctx, "https://pub.orcid.org/v3.0/expanded-search/",
                             params={"q": f'given-names:"{parts[0]}" AND family-name:"{parts[-1]}"', "rows": 20})
        rows = [x for x in d.get("expanded-result") or [] if same_one(f"{x.get('given-names') or ''} {x.get('family-names') or ''}", e.value)]
        conf = self._sure(len(rows))
        out = []
        for got in await asyncio.gather(*(self._orcid_record(x["orcid-id"], conf, e, ctx) for x in rows[:6]), return_exceptions=True):
            out += got if isinstance(got, list) else []
        return out

    async def _orcid_record(self, oid, conf, e, ctx):
        d = await self._json(ctx, f"https://pub.orcid.org/v3.0/{oid}/record")
        url, out = f"https://orcid.org/{oid}", []
        acts, who = d.get("activities-summary") or {}, d.get("person") or {}
        for part, kind, title in (("educations", "education", "Education (ORCID)"), ("qualifications", "qualification", "Qualification (ORCID)"),
                                  ("employments", "employment", "Employer (ORCID)"), ("distinctions", "distinction", "Award (ORCID)"),
                                  ("memberships", "membership", "Member of (ORCID)")):
            for g in ((acts.get(part) or {}).get("affiliation-group") or [])[:12]:
                s = ((g.get("summaries") or [{}])[0]).get(f"{kind}-summary") or {}
                org = s.get("organization") or {}
                if not org.get("name"):
                    continue
                at = org.get("address") or {}
                where = ", ".join(x for x in (at.get("city"), at.get("region"), at.get("country")) if x)
                role = s.get("role-title")
                out.append(self._f(e, "profile", title, f"{role} - {org['name']}" if kind == "distinction" and role else org["name"], url, conf, role=role,
                                   department=s.get("department-name"), years=years_of(s.get("start-date"), s.get("end-date")), place=where, orcid=oid,
                                   confirmed_by=self._vouched(s)))
        bio = ((who.get("biography") or {}).get("content") or "").strip()
        if bio:
            out.append(self._f(e, "profile", "About them (ORCID)", bio, url, conf, orcid=oid))
        words = [k.get("content") for k in (who.get("keywords") or {}).get("keyword") or [] if k.get("content")]
        if words:
            out.append(self._f(e, "profile", "Field of work (ORCID)", ", ".join(words[:12]), url, conf, orcid=oid))
        for x in ((who.get("emails") or {}).get("email") or [])[:3]:
            if x.get("email"):
                out.append(self._f(e, "email", "Email (ORCID)", x["email"].lower(), url, conf, [Entity("email", x["email"].lower())], orcid=oid))
        for x in ((who.get("researcher-urls") or {}).get("researcher-url") or [])[:8]:
            if link := (x.get("url") or {}).get("value"):
                out.append(self._f(e, "profile", "Own link (ORCID)", link, link, conf, orcid=oid, label=x.get("url-name")))
        for x in ((who.get("other-names") or {}).get("other-name") or [])[:4]:
            if x.get("content") and x["content"].lower() != e.value.lower():
                out.append(self._f(e, "alias", "Also writes the name (ORCID)", x["content"], url, conf, orcid=oid))
        return out

    @staticmethod
    def _vouched(summary: dict) -> str | None:
        """Most people type their record in themselves; some entries come from the university."""
        src = summary.get("source") or {}
        return (src.get("source-name") or {}).get("value") if src.get("source-client-id") else None

    # ---- theses
    def _thesis(self, e, title, who, where, year, url, conf, level=None, **more):
        where, title = " ".join(str(where or "").split()), " ".join(str(title).split())
        year = (re.search(r"\d{4}", str(year or "")) or [""])[0]
        return self._f(e, "record", f"Thesis ({level})" if level else "Thesis", " · ".join(x for x in (where, title, year) if x),
                       url, conf, person=who, school=where, work=title, date=year, **more)

    async def _on_openaire(self, e, ctx):
        """Doctoral, master's and bachelor's theses from the repositories of universities all over the world."""
        async def ask(kind):
            d = await self._json(ctx, "https://api.openaire.eu/graph/v2/researchProducts",
                                 params={"authorFullName": untitled(e.value), "instanceType": kind, "pageSize": 30})
            return [(kind, x) for x in d.get("results") or []]
        parts = await asyncio.gather(*(ask(k) for k in (*LEVELS, "Thesis")), return_exceptions=True)
        found, seen = [], set()
        for kind, x in [r for part in parts if isinstance(part, list) for r in part]:
            authors = x.get("authors") or []
            if not authors or len(authors) > 3:
                continue
            who, title = turned(authors[0].get("fullName") or ""), _text(x.get("mainTitle") or "")
            key = re.sub(r"\W", "", title.lower())[:60]
            if not same_one(who, e.value) or key in seen:
                continue
            seen.add(key)
            link = next((u for i in x.get("instances") or [] for u in i.get("urls") or []), None)
            school = re.sub(r"^(Graduate Studies|Libraries)$", "", x.get("publisher") or "")
            found.append((kind, title, who, school, (x.get("publicationDate") or "")[:4], link))
        conf = self._sure(len({f[2] for f in found}), 0.45)
        return [self._thesis(e, t, w, s, y, u, conf, level=LEVELS.get(k)) for k, t, w, s, y, u in found[:20]]

    async def _on_germany(self, e, ctx):
        r = await patient_get(ctx, "https://services.dnb.de/sru/dnb", headers=API_HEADERS, timeout=25, params={
            "version": "1.1", "operation": "searchRetrieve", "query": f'per="{untitled(e.value)}" and hss=diss*', "recordSchema": "oai_dc", "maximumRecords": 10})
        out = []
        for rec in ET.fromstring(r.text).iter() if r.status_code == 200 else ():
            if not rec.tag.endswith("}dc"):
                continue
            who = turned(next((c.text or "" for c in rec.findall(DC + "creator")), ""))
            if not same_one(who, e.value):
                continue
            idn = next((i.text for i in rec.findall(DC + "identifier") if (i.text or "").isalnum()), "")
            about = next((c.text for c in rec.findall(DC + "description") if c.text and re.search(r"Diss|Univ|Hochsch", c.text)), None)
            year = rec.findtext(DC + "date")
            f = self._thesis(e, (rec.findtext(DC + "title") or "").split(" / ")[0], who, about, "" if about and re.search(r"\d{4}", about) else year,
                             f"https://d-nb.info/{idn}", 0.48, level="Germany")
            f.data["date"] = year or ""
            out.append(f)
        return out

    async def _on_france(self, e, ctx):
        """Theses defended in France, and the juries somebody sat on."""
        d = await self._json(ctx, "https://theses.fr/api/v1/personnes/recherche/", params={"q": untitled(e.value), "nombre": 10})
        out = []
        for p in d.get("personnes") or []:
            who = f"{p.get('prenom') or ''} {p.get('nom') or ''}".strip()
            if not same_one(who, e.value):
                continue
            roles = p.get("roles") or {}
            if any(re.match("auteur", k, re.I) for k in roles):
                t = await self._json(ctx, "https://theses.fr/api/v1/theses/recherche/",
                                     params={"q": f'auteursNP:"{p.get("nom")} {p.get("prenom")}"', "nombre": 5})
                for x in t.get("theses") or []:
                    if not any(a.get("ppn") == p["id"] or not a.get("ppn") and same_one(f"{a.get('prenom')} {a.get('nom')}", e.value)
                               for a in x.get("auteurs") or []):
                        continue
                    out.append(self._thesis(e, x.get("titrePrincipal"), who, x.get("etabSoutenanceN"), (x.get("dateSoutenance") or "")[-4:],
                                            f"https://theses.fr/{x['id']}", 0.5, level="France" if x.get("status") == "soutenue" else "France, in progress",
                                            subject=x.get("discipline"),
                                            adviser=", ".join(f"{a.get('prenom')} {a.get('nom')}" for a in x.get("directeurs") or [] if a.get("nom"))))
            others = {k: v for k, v in roles.items() if not re.match("auteur", k, re.I)}
            if others:
                out.append(self._f(e, "record", "Academic work on theses (France)", ", ".join(f"{k.split(' / ')[0]}: {v}" for k, v in others.items()),
                                   f"https://theses.fr/{p['id']}", 0.45, person=who, school="; ".join((p.get("etablissements") or [])[:4]),
                                   subject="; ".join((p.get("disciplines") or [])[:4])))
        return out

    async def _on_sweden(self, e, ctx):
        if elsewhere(ctx, "SE"):
            return []
        d = await self._json(ctx, "https://libris.kb.se/xsearch", params={"query": f"forf:({untitled(e.value)}) avhandling", "format": "json", "n": 10})

        def one(x):
            return x if isinstance(x, str) else (x or [""])[0]
        out = []
        for x in (d.get("xsearch") or {}).get("list") or []:
            made = one(x.get("creator"))
            if same_one(turned(made), e.value):
                born = re.search(r"\b(\d{4})-", made)
                out.append(self._thesis(e, one(x.get("title")), turned(made), one(x.get("publisher")), one(x.get("date")), x.get("identifier"), 0.48,
                                        born=born[1] if born else None, catalogue="Libris, the Swedish libraries"))
        return out

    async def _on_japan(self, e, ctx):
        if elsewhere(ctx, "JP") or script_of(e.value) not in ("han", "kana", "latin"):
            return []
        d = await self._json(ctx, "https://cir.nii.ac.jp/opensearch/dissertations", params={"creator": untitled(e.value), "format": "json", "count": 10})
        out = []
        for x in d.get("items") or []:
            who = next((w for w in x.get("dc:creator") or [] if same_one(w.replace(",", ""), e.value) or same_one(turned(w), e.value)), None)
            if who:
                out.append(self._thesis(e, x.get("title"), who.replace(", ", " "), x.get("dc:publisher"), (x.get("dc:date") or "")[:4],
                                        (x.get("link") or {}).get("@id"), 0.48, level="Japan"))
        return out

    # ---- registers of academics and doctors
    async def _on_poland(self, e, ctx):
        """Who teaches at a Polish university, with each degree, where and when it was earned, and jobs (RAD-on, the ministry's open data)."""
        parts = untitled(e.value).split()
        if elsewhere(ctx, "PL") or len(parts) < 2:
            return []
        d = await self._json(ctx, "https://radon.nauka.gov.pl/opendata/polon/employees",
                             params={"firstName": parts[0], "lastName": parts[-1], "resultNumbers": 20})
        rows = []
        for x in d.get("results") or []:
            p = x.get("personalData") or {}
            who = " ".join(v for v in (p.get("firstName"), p.get("middleName"), p.get("lastNamePrefix"), p.get("lastName")) if v)
            if same_one(who, e.value):
                rows.append((who, x))
        out, conf = [], self._sure(len(rows))
        for who, x in rows[:8]:
            url = ("https://radon.nauka.gov.pl/opendata/polon/employees?resultNumbers=20&firstName="
                   f"{quote(who.split()[0])}&lastName={quote(who.split()[-1])}")
            same = {"person": who, "radon": x.get("id"), "place": "Poland"}
            for t in x.get("professionalTitles") or []:
                out.append(self._f(e, "profile", "Education (Poland)", t.get("institutionName") or t.get("foreignInstitutionName") or t.get("professionalTitleName"),
                                   url, conf, role=t.get("professionalTitleName"), department=t.get("courseName"), years=t.get("graduationYear"), **same))
            for t in x.get("academicDegrees") or []:
                field = next((c.get("disciplineName") or c.get("fieldName") for c in t.get("degreeClassification") or []), None)
                at = t.get("grantingInstitutionName") or t.get("foreignInstitutionName")
                out.append(self._f(e, "profile", "Academic degree (Poland)", " - ".join(v for v in (t.get("academicDegreeName"), at) if v), url, conf,
                                   department=field, years=t.get("grantingYear"), **same))
            for t in (x.get("employments") or [])[:6]:
                out.append(self._f(e, "profile", "Employer (Polish universities)", t.get("employingInstitutionName"), url, conf,
                                   years=f"{(t.get('startDate') or '?')[:4]}-", department=(t.get("declaredDisciplines") or {}).get("firstDisciplineName"), **same))
        return [f for f in out if f.value and f.value != "None"]

    async def _on_us_doctors(self, e, ctx):
        """The medical school and graduation year of every doctor and therapist who treats Medicare patients, with the practice."""
        w = untitled(e.value).upper().split()
        if _not_us(ctx) or len(w) < 2:
            return []
        d = await self._json(ctx, "https://data.cms.gov/provider-data/api/1/datastore/query/mj5m-pzi6/0", params={
            "conditions[0][property]": "provider_last_name", "conditions[0][value]": w[-1], "conditions[0][operator]": "=",
            "conditions[1][property]": "provider_first_name", "conditions[1][value]": w[0], "conditions[1][operator]": "=", "limit": 60})
        people: dict[str, dict] = {}
        for r in d.get("results") or []:
            who = " ".join(x for x in (r.get("provider_first_name"), r.get("provider_middle_name"), r.get("provider_last_name")) if x).title()
            if same_one(who, e.value):
                people.setdefault(r["npi"], {**r, "who": who, "sites": []})["sites"].append(r)
        out, conf = [], self._sure(len(people), 0.46)
        for npi, r in list(people.items())[:10]:
            url = f"https://npiregistry.cms.hhs.gov/provider-view/{npi}"
            spec, school = (r.get("pri_spec") or "").capitalize(), (r.get("med_sch") or "").title()
            named = school not in ("", "Other")
            if r.get("grd_yr") or named:
                out.append(self._f(e, "profile", "Education (US doctors)", school if named else f"Graduated {r['grd_yr']} (school not named)", url, conf,
                                   person=r["who"], role=r.get("cred") or spec, years=r.get("grd_yr"), department=spec, npi=npi))
            for line, town, state, code, tel, house in {
                    (" ".join((x.get("adr_ln_1") or "").split()), x.get("citytown") or "", x.get("state") or "", (x.get("zip_code") or "")[:5],
                     x.get("telephone_number"), x.get("facility_name") or "") for x in r["sites"]}:
                if line and town:
                    out.append(self._f(e, "address", "Practice address (US doctors)", f"{line.title()}, {town.title()}, {state} {code}", url, conf,
                                       person=r["who"], phone=tel, workplace=house.title(), npi=npi))
        return out

    # ---- research money
    async def _on_nih(self, e, ctx):
        parts = untitled(e.value).split()
        if _not_us(ctx) or len(parts) < 2:
            return []
        r = await ctx.post("https://api.reporter.nih.gov/v2/projects/search", headers=API_HEADERS, timeout=25, json={
            "criteria": {"pi_names": [{"first_name": parts[0], "last_name": parts[-1]}]}, "limit": 100, "sort_field": "fiscal_year", "sort_order": "desc",
            "include_fields": ["ProjectTitle", "Organization", "PrincipalInvestigators", "FiscalYear", "AwardAmount", "ProjectDetailUrl"]})
        people: dict = {}
        for x in r.json().get("results") or []:
            for p in x.get("principal_investigators") or []:
                who = " ".join(v for v in (p.get("first_name"), p.get("middle_name"), p.get("last_name")) if v).title()
                if same_one(who, e.value):
                    people.setdefault(p.get("profile_id"), (who, []))[1].append(x)
        return [self._grant(e, "Research grants (US health institutes)", who, [((x.get("organization") or {}).get("org_name") or "").title() for x in rows],
                            [x.get("fiscal_year") for x in rows], sum(x.get("award_amount") or 0 for x in rows), rows[0].get("project_title"),
                            rows[0].get("project_detail_url"), self._sure(len(people))) for who, rows in list(people.values())[:6]]

    async def _on_nsf(self, e, ctx):
        if _not_us(ctx):
            return []
        d = await self._json(ctx, "https://api.nsf.gov/services/v1/awards.json", params={
            "pdPIName": untitled(e.value), "printFields": "id,title,piFirstName,piLastName,piEmail,awardeeName,startDate,fundsObligatedAmt", "rpp": 25})
        rows = [x for x in (d.get("response") or {}).get("award") or [] if same_one(f"{x.get('piFirstName')} {x.get('piLastName')}", e.value)]
        if not rows:
            return []
        url = f"https://www.nsf.gov/awardsearch/showAward?AWD_ID={rows[0]['id']}"
        mails = list(dict.fromkeys(x["piEmail"].lower() for x in rows if x.get("piEmail")))
        conf = self._sure(len({m.split("@")[0] for m in mails}))
        return [self._grant(e, "Research grants (US science foundation)", f"{rows[0]['piFirstName']} {rows[0]['piLastName']}", [x.get("awardeeName") for x in rows],
                            [(x.get("startDate") or "")[-4:] for x in rows], sum(float(x.get("fundsObligatedAmt") or 0) for x in rows), rows[0].get("title"), url, conf),
                *(self._f(e, "email", "Email (US science foundation)", m, url, conf, [Entity("email", m)]) for m in mails[:4])]

    def _grant(self, e, title, who, homes, years, dollars, latest, url, conf):
        homes = list(dict.fromkeys(h for h in homes if h))
        span = sorted({str(y) for y in years if y})
        value = (who, ", ".join(homes[:4]), f"{len(years)} award{'s' * (len(years) != 1)}", "-".join(dict.fromkeys((span[0], span[-1]))) if span else "",
                 f"${dollars:,.0f}" if dollars else "")
        return self._f(e, "record", title, " · ".join(x for x in value if x), url, conf, person=who, affiliation="; ".join(homes[:4]), latest=latest,
                       date=span[-1] if span else None)

    # ---- yearbooks
    async def _on_yearbooks(self, e, ctx):
        """The Internet Archive's school and college yearbooks, page by page: pupils, teachers, teams and clubs."""
        parts = untitled(e.value).replace('"', "").split()
        if script_of(e.value) != "latin" or len(parts) < 2:
            return []
        d = await self._json(ctx, "https://archive.org/services/search/beta/page_production/", params={
            "service_backend": "fts", "hits_per_page": 40,
            "user_query": f'("{" ".join(parts)}" OR "{parts[-1]}, {" ".join(parts[:-1])}") AND collection:yearbooks'})
        hits = ((d.get("response") or {}).get("body") or {}).get("hits") or {}
        born, total, out = born_year(ctx), hits.get("total") or 0, []
        for h in hits.get("hits") or []:
            f = h.get("fields") or {}
            title = str(f.get("title") or "Yearbook")
            year = f.get("year") or int((re.search(r"\b(18|19|20)\d\d\b", title) or ["0"])[0]) or None
            age = year - born if born and isinstance(year, int) else None
            # a yearbook is about people of school age that year; without a birth year it stays a lead
            conf = 0.55 if age is not None and 5 <= age <= 24 else 0.22 if age is not None or total > 15 else 0.3
            said = " … ".join(" ".join(re.sub(r"[{}]", "", unescape(t)).split()) for t in ((h.get("highlight") or {}).get("text") or [])[:2])
            link = f.get("__href__") or ""
            out.append(self._f(e, "record", "Named in a school yearbook", title if not year or str(year) in title else f"{title} ({year})",
                               f"https://archive.org{link}" if link.startswith("/") else link, conf, snippet=said[:300], date=str(year or ""),
                               school=", ".join(f.get("creator") or [])[:120], age_then=age if age is not None and 5 <= age <= 80 else None,
                               note="the name stands in this yearbook: a pupil, a teacher or somebody it writes about"))
        return sorted(out, key=lambda f: -f.confidence)[:15]


class CertificatesSource(ProfileReaders):
    name = "certificates"
    kinds = ("username",)
    description = "Certificates and badges shown on public profiles by username: Credly (IT, cloud, project management and other exams) and freeCodeCamp"

    def _found(self, e, cat, title, value, url, conf, pivots=(), **data):
        return Finding(category=cat, title=title, value=str(value)[:400], url=url, source=self.name, target=e, confidence=conf, pivots=list(pivots),
                       data={k: v for k, v in data.items() if v not in (None, "", [], False)})

    async def _on_credly(self, u, e, ctx):
        url = f"https://www.credly.com/users/{u.lower()}"
        who = ((await self._json(ctx, url, accept="application/json")) or {}).get("data") or {}
        name = " ".join(x for x in (who.get("first_name"), who.get("middle_name"), who.get("last_name")) if x)
        if not name:
            return []
        out = [self._found(e, "account", "Credly", url, url, 0.8, display_name=name, handle=u.lower(), bio=who.get("bio"), image=who.get("photo_url"))]
        for key, title in (("current_position_name", "Job title (Credly)"), ("current_organization_name", "Employer (Credly)")):
            if who.get(key):
                out.append(self._found(e, "profile", title, who[key], url, 0.75))
        d = (await self._json(ctx, url + "/badges", accept="application/json")) or {}
        for b in (d.get("data") or [])[:40]:
            t = b.get("badge_template") or {}
            by = ", ".join(x["entity"]["name"] for x in (b.get("issuer") or {}).get("entities") or [] if (x.get("entity") or {}).get("name"))
            over = b.get("expires_at_date")
            if t.get("name"):
                out.append(self._found(e, "profile", "Certificate (Credly)", t["name"], f"https://www.credly.com/badges/{b['id']}", 0.8, issued_by=by,
                                       date=b.get("issued_at_date"), valid_until=over, expired=bool(over and over < date.today().isoformat()),
                                       issued_to=b.get("issued_to")))
        return out

    async def _on_freecodecamp(self, u, e, ctx):
        d = await self._json(ctx, "https://api.freecodecamp.org/users/get-public-profile", params={"username": u.lower()})
        p = next(iter((((d or {}).get("entities") or {}).get("user") or {}).values()), None)
        if not p:
            return []
        from panoptes.detect import social_handle
        from panoptes.knowledge import no_place
        url = f"https://www.freecodecamp.org/{u.lower()}"
        out = [self._found(e, "account", "freeCodeCamp", url, url, 0.8, display_name=p.get("name"), handle=u.lower(), bio=p.get("about"),
                           joined=(p.get("joinDate") or "")[:10], points=p.get("points"))]
        if p.get("location"):
            out.append(self._found(e, "location", "freeCodeCamp location", p["location"], url, 0.65,
                                   [] if no_place(p["location"]) else [Entity("location", p["location"])]))
        for k, v in p.items():
            if v is True and (m := re.match(r"is(\w+?)(Cert\w*)$", k)):
                out.append(self._found(e, "profile", "Certificate (freeCodeCamp)", re.sub(r"(?<=[a-z])(?=[A-Z0-9])", " ", m[1]), url, 0.78, issued_by="freeCodeCamp"))
        for k in ("githubProfile", "linkedin", "twitter", "website"):
            link = p.get(k)
            if isinstance(link, str) and link.startswith("http"):
                h = social_handle(link)
                out.append(self._found(e, "profile", f"Own link (freeCodeCamp {k.replace('Profile', '')})", link, link, 0.75, pivots=[Entity("username", h)] if h else []))
        return out
